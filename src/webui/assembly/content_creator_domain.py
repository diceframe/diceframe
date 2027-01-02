"""Content & Creator domain assembly for DiceFrame's WebUI runtime.

Owns assembly of adventures, worlds, lorebooks, rules, modules, character cards,
content import/export/review/recovery, and Creator project/worker stores.
"""

from __future__ import annotations

import base64
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.adventures import AdventureResolver
from src.content_modules.projection import ContentProjectionService
from src.creator import CreatorProjectStore
from src.creator.worker_jobs import WorkerJobStore
from src.engine import persistence
from src.generation_limits import DEFAULT_TEXT_GEN_MAX_TOKENS
from src.rulesets.builtin import (
    build_default_ruleset_registry,
    default_adventure_runtime_requirement,
    default_module_runtime_requirement,
)
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui import content_sources, rule_loading
from src.webui.services import (
    adventure_rewards,
    adventure_runtime,
    adventures,
    character_cards,
    content_pack_maps,
    creator_playtest,
    generation,
    knowledge,
    lorebook_usage,
    lorebooks,
    map_backgrounds,
    modules,
    plugins,
    rules,
    ruleset_advancement,
    ruleset_builder,
    ruleset_characters,
    tavern,
    worlds,
)
from src.webui.services._common import _parse_game_key
from src.webui.services.adventure_materialization import materialize_world_seed
from src.webui.services.content_metadata_recovery import (
    MetadataRecoveryDependencies,
    MetadataRecoveryService,
)
from src.webui.services.content_recovery import (
    ContentRecoveryDependencies,
    ContentRecoveryService,
)
from src.webui.services.content_text_review import (
    ContentReviewDependencies,
    ContentTextReview,
)
from src.webui.services.game_lorebooks import (
    GameLorebookDependencies,
    GameLorebookService,
)
from src.webui.services.module_forks import ModuleForkDependencies, ModuleForks
from src.webui.services.module_resources import ModuleResourceDependencies, ModuleResources

logger = logging.getLogger("trpg")


@dataclass(frozen=True)
class ContentCreatorDomainDependencies:
    """Explicit dependencies required to assemble the content & creator domain."""

    data_dir: Path
    registry: Any
    lorebook: Any
    rules_dir: Path
    worlds_dir: Path
    adventures_dir: Path | None = None
    builtin_adventures_dir: Path | None = None
    ruleset_registry: RulesetRuntimeRegistry | None = None
    handler: Any = None
    plugin_host: Any = None
    llm_client: Any = None
    character_gen_max_tokens: int = 4096
    text_gen_max_tokens: int = DEFAULT_TEXT_GEN_MAX_TOKENS
    load_rule_by_id: Callable[[str, str], Any] | None = None
    load_rule_for_game: Callable[[Any], Any] | None = None
    load_runtime_for_game: Callable[[Any], Any] | None = None
    llm_configuration_error: Callable[[str], dict[str, Any] | None] | None = None
    get_game_instance: Callable[[str], Any] | None = None
    list_games: Callable[[], dict[str, Any]] | None = None
    module_content_sources: Callable[[], Any] | None = None
    sync_plugin_adventure_sources: Callable[[], None] | None = None
    queue_adventure_reward_intents: (
        Callable[[Any, list[dict[str, Any]]], list[dict[str, Any]]] | None
    ) = None
    validate_portrait: Callable[[Any], Any] | None = None
    plugin_host_dependencies: plugins.PluginHostDependencies | None = None
    avatars: Any = None
    scene_images: Any = None
    generated_images: Any = None
    content_map_dependencies: content_pack_maps.ContentMapDependencies | None = None
    update_world: Callable[..., Any] | None = None
    update_character_card: Callable[..., Any] | None = None
    get_world_definition: Callable[..., Any] | None = None
    save_lorebook_entry: Callable[..., Any] | None = None
    list_lorebooks: Callable[..., Any] | None = None
    rebuild_lorebook_index: Callable[[str], None] | None = None
    creator_package_checker: Callable[[bytes], list[str]] | None = None
    # Lazy getters for instance-owned, replaceable dependencies. ``WebAPI``
    # rewires many of these attributes after construction (tests and hot reload),
    # so closures must resolve them at call time instead of capturing the value.
    get_adventure_resolver: Callable[[], AdventureResolver] | None = None
    get_character_card_dependencies: (
        Callable[[], character_cards.CharacterCardDependencies] | None
    ) = None
    get_world_dependencies: Callable[[], worlds.WorldDependencies] | None = None
    get_lorebook_dependencies: Callable[[], lorebooks.LorebookDependencies] | None = None
    get_plugin_host: Callable[[], Any] | None = None


@dataclass(frozen=True)
class ContentCreatorDomainBundle:
    """Typed service/dependency bundle owned by the content & creator domain."""

    creator_projects: CreatorProjectStore
    creator_worker_jobs: WorkerJobStore
    builtin_adventures_dir: Path
    adventure_resolver: AdventureResolver
    adventure_source_registry: Any
    adventure_loader: AdventureResolver
    character_cards_path: Path
    ruleset_character_dependencies: ruleset_characters.RulesetCharacterDependencies
    character_card_dependencies: character_cards.CharacterCardDependencies
    card_advancement_dependencies: ruleset_advancement.CardAdvancementDependencies
    tavern_import: tavern.TavernImportService
    module_dependencies: modules.ModuleDependencies
    adventure_runtime_dependencies: adventure_runtime.AdventureRuntimeDependencies
    world_dependencies: worlds.WorldDependencies
    plugin_content_dependencies: plugins.PluginContentDependencies
    plugin_lifecycle_dependencies: plugins.PluginLifecycleDependencies
    plugin_export_dependencies: plugins.PluginExportDependencies
    adventure_dependencies: adventures.AdventureDependencies
    lorebook_dependencies: lorebooks.LorebookDependencies
    lorebook_usage_dependencies: lorebook_usage.LorebookUsageDependencies
    content_text_review: ContentTextReview
    module_resources_service: ModuleResources
    module_forks_service: ModuleForks
    generation_dependencies: generation.GenerationDependencies
    rule_dependencies: rules.RuleDependencies
    ruleset_builder_dependencies: ruleset_builder.RulesetBuilderDependencies
    lore_preview: knowledge.LorePreviewService
    game_lorebooks: GameLorebookService
    metadata_recovery: MetadataRecoveryService
    content_recovery: ContentRecoveryService


def _module_composition_provider(plugin_host: Any, ruleset_registry: Any) -> Callable[..., Any]:
    from src.rulesets.dnd2024.content.catalog import (
        core_catalog_sources, core_spell_catalog_source, validate_composed_catalog_records,
    )
    from src.webui.services.module_composition import ModuleCompositionContext, build_composition_provider
    default_rt = str(default_module_runtime_requirement().get("id") or "")

    def provider(manifest: dict[str, Any], directory: Path | None) -> tuple[list[str], dict[str, Any]]:
        installed = tuple(getattr(plugin_host, "plugins", {}).values()) if plugin_host is not None else ()
        ctx = ModuleCompositionContext(
            installed_plugins=installed, ruleset_registry=ruleset_registry,
            core_sources_provider=(
                (lambda rt: [*core_catalog_sources(), core_spell_catalog_source()] if rt == default_rt else ())
            ),
            post_validate_provider=lambda rt: validate_composed_catalog_records if rt == default_rt else None,
            default_runtime_requirement=default_module_runtime_requirement,
        )
        return build_composition_provider(ctx)(manifest, directory)
    return provider


def _global_scope_runtimes(plugin_host: Any) -> tuple[Any, ...]:
    if plugin_host is None:
        return ()
    scoped = getattr(plugin_host, "global_scope_plugins", None)
    if callable(scoped):
        return tuple(scoped())
    return tuple(getattr(plugin_host, "plugins", {}).values())


def _composed_core_sources_provider(plugin_host: Any, ruleset_registry: Any) -> Callable[[Any], list[Any]]:
    from src.rulesets.dnd2024.content.catalog import core_catalog_sources
    from src.webui.content_scope import instance_scope_runtimes

    def provider(instance: Any) -> list[Any]:
        scoped = instance_scope_runtimes(plugin_host, instance)
        if scoped is not None:
            # Explicit game: strict L5b composition over ONLY its own packages.
            core = content_sources.build_composed_dnd_sources(
                scoped, ruleset_registry=ruleset_registry, raise_on_composition_failure=True,
            )[1]
        else:
            runtimes = _global_scope_runtimes(plugin_host)
            core = content_sources.composed_catalog_sources(runtimes, ruleset_registry=ruleset_registry)[1]
        return list(core) if core is not None else list(core_catalog_sources())
    return provider


def _attach_composed_core_sources(registry: Any, provider: Any) -> None:
    for rt_id in registry.runtime_ids():
        setter = getattr(registry.get(rt_id), "set_composed_core_sources", None)
        if callable(setter):
            setter(provider)


def _spell_bundle_provider(plugin_host: Any, ruleset_registry: Any) -> Any:
    from src.rulesets.dnd2024.content.composed_bundle import make_dnd_bundle_provider

    def _instance_runtimes(instance: Any) -> Any:
        # C02 builder context or C04 explicit GameInstance: scope composition
        # to the allowed/selected packages; legacy instances keep global view.
        # C05: missing/disabled selected packages or protected_invalid raise.
        from src.webui.content_scope import instance_scope_runtimes

        return instance_scope_runtimes(plugin_host, instance)

    return make_dnd_bundle_provider(
        lambda: _global_scope_runtimes(plugin_host),
        lambda runtimes, *, ruleset_registry=None: content_sources.build_composed_dnd_sources(
            runtimes, ruleset_registry=ruleset_registry, raise_on_composition_failure=True,
        ),
        ruleset_registry,
        instance_runtimes_provider=_instance_runtimes,
    )


def _attach_spell_bundle_provider(registry: Any, provider: Any) -> None:
    for rt_id in registry.runtime_ids():
        setter = getattr(registry.get(rt_id), "set_spell_bundle_provider", None)
        if callable(setter):
            setter(provider)


def _resolve_runtime_adventure_binding(
    get_adventure_resolver: Callable[[], Any],
    load_rule_for_game: Callable[[Any], Any] | None,
    load_runtime_for_game: Callable[[Any], Any] | None,
    instance: Any,
) -> Any:
    """Fail-closed binding drift and rule/runtime compatibility check for graph runtime."""

    from src.adventures.compatibility import compatibility_reasons
    from src.adventures.resolver import binding_matches

    binding = dict(getattr(instance, "adventure_binding", None) or {})
    resolution = get_adventure_resolver().resolve_binding(
        binding, str(getattr(instance, "language", "") or ""),
    )
    world_id = str(getattr(instance, "world_id", "") or "")
    if not binding_matches(binding, resolution.binding(world_id)):
        raise adventure_runtime.AdventureRuntimeError("bound adventure package is missing or has changed")
    rule_id = str(getattr(instance, "rule_id", "") or "").strip()
    if not rule_id and callable(load_rule_for_game):
        try:
            rule_obj = load_rule_for_game(instance)
            rule_id = str(
                getattr(rule_obj, "rule_id", "") or getattr(rule_obj, "id", "") or "",
            ).strip()
        except Exception:  # noqa: BLE001 - unresolved rule keeps existing empty-rule semantics
            rule_id = ""
    try:
        runtime = load_runtime_for_game(instance) if callable(load_runtime_for_game) else None
    except Exception:  # noqa: BLE001 - runtime failure surfaces as ruleset_runtime_unavailable
        runtime = None
    reasons = compatibility_reasons(resolution.bundle.manifest, runtime, world_id, rule_id)
    if runtime is None:
        # A not-yet-loaded ruleset runtime cannot prove incompatibility: scene,
        # tactical and road-scene consumers resolve bindings without one, and a
        # real graph-runtime consumer fails naturally when it needs its runtime.
        reasons = [r for r in reasons if r != "ruleset_runtime_unavailable"]
    if reasons:
        raise adventure_runtime.AdventureRuntimeError(
            "adventure package is incompatible: " + ", ".join(reasons),
        )
    return resolution


def assemble_content_creator_domain(
    deps: ContentCreatorDomainDependencies,
) -> ContentCreatorDomainBundle:
    """Assemble content, module, adventure, lorebook, card, and creator services."""

    ruleset_registry = (
        deps.ruleset_registry
        or getattr(deps.handler, "ruleset_registry", None)
        or build_default_ruleset_registry()
    )
    get_plugin_host = deps.get_plugin_host or (lambda: deps.plugin_host)
    load_rule_by_id = deps.load_rule_by_id or (
        lambda rule_id, language="": rule_loading.load_rule_by_id(
            deps.rules_dir, get_plugin_host(), rule_id, language,
        )
    )
    load_world_template = lambda world_id, language="": rule_loading.load_world_template(
        deps.worlds_dir, get_plugin_host(), world_id, language,
    )
    load_rule_for_game = deps.load_rule_for_game or (
        lambda instance: rule_loading.load_rule_for_game(
            instance, deps.worlds_dir, load_world_template, load_rule_by_id,
        )
    )
    load_runtime_for_game = deps.load_runtime_for_game or (
        lambda instance: rule_loading.load_runtime_for_game(
            instance, load_rule_for_game, ruleset_registry,
        )
    )
    get_game_instance = deps.get_game_instance or (
        lambda game_key: deps.registry.get(_parse_game_key(game_key))
    )
    llm_config_error = deps.llm_configuration_error or (lambda _language="zh-CN": None)

    builtin_adventures_dir = (
        deps.builtin_adventures_dir
        or (Path(__file__).resolve().parents[3] / "templates" / "adventures")
    ).resolve()
    adventure_resolver = AdventureResolver.from_directories(
        builtin_adventures_dir,
        (
            deps.adventures_dir
            if deps.adventures_dir is not None
            and deps.adventures_dir.resolve() != builtin_adventures_dir
            else None
        ),
        explicit_source=lambda kind, source_id: creator_playtest.snapshot_source(
            deps.data_dir, kind, source_id,
        ),
    )
    adventure_source_registry = adventure_resolver.registry
    get_adventure_resolver = deps.get_adventure_resolver or (lambda: adventure_resolver)
    ruleset_registry.set_adventure_resolver(adventure_resolver)
    if deps.module_content_sources is not None:
        ruleset_registry.set_module_content_sources(deps.module_content_sources)
    handler_registry = getattr(deps.handler, "ruleset_registry", None)
    core_sources_provider = _composed_core_sources_provider(deps.plugin_host, ruleset_registry)
    _attach_composed_core_sources(ruleset_registry, core_sources_provider)
    spell_provider = _spell_bundle_provider(deps.plugin_host, ruleset_registry)
    _attach_spell_bundle_provider(ruleset_registry, spell_provider)
    if handler_registry is not None and handler_registry is not ruleset_registry:
        handler_registry.set_adventure_resolver(adventure_resolver)
        if deps.module_content_sources is not None:
            handler_registry.set_module_content_sources(deps.module_content_sources)
        _attach_composed_core_sources(handler_registry, core_sources_provider)
        _attach_spell_bundle_provider(handler_registry, spell_provider)

    lorebook_deps = lorebooks.LorebookDependencies(
        lorebook=deps.lorebook,
        get_instance=lambda key: (
            deps.registry.get(_parse_game_key(key))
            if deps.registry is not None and key
            else None
        ),
        get_lore_retriever=lambda: getattr(deps.handler, "lore_retriever", None),
    )
    get_lorebook_dependencies = deps.get_lorebook_dependencies or (lambda: lorebook_deps)
    lorebook_usage_deps = lorebook_usage.LorebookUsageDependencies(
        lorebook=deps.lorebook,
        get_instance=lambda key: (
            deps.registry.get(_parse_game_key(key))
            if deps.registry is not None and key
            else None
        ),
    )

    world_deps = worlds.WorldDependencies(
        lorebook=deps.lorebook,
        worlds_dir=deps.worlds_dir,
        plugin_host=deps.plugin_host,
        llm_client=deps.llm_client,
        character_gen_max_tokens=deps.character_gen_max_tokens,
        invalidate_lorebook_index=(
            deps.handler.invalidate_matcher_for_world
            if deps.handler is not None
            else None
        ),
        list_instances=deps.registry.list_all,
        content_projection=getattr(deps.handler, "content_projection", None),
    )
    get_world_dependencies = deps.get_world_dependencies or (lambda: world_deps)

    rebuild_lorebook_index = deps.rebuild_lorebook_index or (
        lambda world_id: worlds.rebuild_lorebook_index(get_world_dependencies(), world_id)
    )

    character_cards_path = deps.data_dir / "character_cards.json"
    character_card_deps: character_cards.CharacterCardDependencies
    get_character_card_dependencies = deps.get_character_card_dependencies or (
        lambda: character_card_deps
    )

    ruleset_character_deps = ruleset_characters.RulesetCharacterDependencies(
        get_instance=deps.registry.get,
        parse_game_key=_parse_game_key,
        save_instance=deps.registry.save,
        load_rule_by_id=load_rule_by_id,
        load_rule_for_game=load_rule_for_game,
        ruleset_registry=ruleset_registry,
        read_cards=lambda: character_cards._read_cards(get_character_card_dependencies()),
        write_cards=lambda cards: character_cards._write_cards(
            get_character_card_dependencies(), cards,
        ),
        validate_portrait=deps.validate_portrait or (lambda portrait: portrait),
    )
    character_card_deps = character_cards.CharacterCardDependencies(
        cards_path=character_cards_path,
        ruleset_card_metadata=lambda card: ruleset_characters.runtime_metadata_for_card(
            ruleset_character_deps, card,
        ),
        normalize_ruleset_card=lambda card: ruleset_characters.normalize_character_card_blueprint(
            ruleset_character_deps, card,
        ),
        is_ruleset_card=lambda card: ruleset_characters.card_has_rules_aware_lifecycle(
            ruleset_character_deps, card,
        ),
        lorebook=deps.lorebook,
        rebuild_lorebook_index=rebuild_lorebook_index,
        resolve_avatar_file=lambda asset_id: avatar_file(asset_id),
        save_avatar_upload=lambda file_data, file_name="": save_avatar_upload(file_data, file_name),
    )
    card_advancement_deps = ruleset_advancement.CardAdvancementDependencies(
        read_cards=lambda: character_cards._read_cards(get_character_card_dependencies()),
        write_cards=lambda cards: character_cards._write_cards(
            get_character_card_dependencies(), cards,
        ),
        load_rule_by_id=load_rule_by_id,
        runtime_for_card=lambda card: ruleset_characters.runtime_for_card(
            ruleset_character_deps, card,
        ),
        lock=lambda: character_cards.library_lock(character_card_deps),
    )

    tavern_import_service = tavern.TavernImportService(
        tavern.TavernImportDependencies(
            lorebook=deps.lorebook,
            get_instance=deps.registry.get,
            parse_game_key=_parse_game_key,
            rebuild_lorebook_index=rebuild_lorebook_index,
        )
    )

    plugin_host_deps = deps.plugin_host_dependencies or plugins.PluginHostDependencies(
        plugin_host=deps.plugin_host,
    )
    module_deps = modules.ModuleDependencies(
        plugin_host=deps.plugin_host,
        adventure_registry=adventure_source_registry,
        lorebook_store=deps.lorebook,
        ruleset_registry=ruleset_registry,
        list_instances=deps.registry.list_all,
        list_save_metadata=lambda: persistence.scan_save_metadata(deps.registry),
        refresh_adventure_sources=deps.sync_plugin_adventure_sources or (lambda: None),
        default_runtime_requirement=default_module_runtime_requirement,
        list_marketplace_plugins=(
            deps.plugin_host.marketplace_plugins if deps.plugin_host is not None else None
        ),
        composition_provider=_module_composition_provider(deps.plugin_host, ruleset_registry),
    )

    def _default_creator_package_checker(payload: bytes) -> list[str]:
        errors: list[str] = []

        def collect(directory: Any, manifest: dict[str, Any]) -> None:
            try:
                modules.validate_module_directory(
                    module_deps, directory, manifest, require_content_pack=False,
                )
            except ValueError as exc:
                errors.append(str(exc))

        plugin_host = get_plugin_host()
        if plugin_host is None:
            return errors
        try:
            plugin_host.validate_package(payload, collect)
        except ValueError as exc:
            errors.append(str(exc))
        return errors

    creator_projects = CreatorProjectStore(
        deps.data_dir / "creator-projects.json",
        package_checker=deps.creator_package_checker or _default_creator_package_checker,
    )
    creator_worker_jobs = WorkerJobStore(deps.data_dir / "creator-worker-jobs.json")
    recovered = creator_worker_jobs.recover_expired()
    if recovered:
        logger.warning(
            "Recovered %d orphaned Creator worker receipt(s) as interrupted",
            len(recovered),
        )

    queue_rewards = (
        deps.queue_adventure_reward_intents
        or adventure_rewards.queue_adventure_reward_intents
    )

    def materialize_scene_background(source: Path) -> dict[str, str] | None:
        backgrounds_dir = deps.data_dir / "map-backgrounds"
        try:
            raw = source.read_bytes()
        except OSError:
            return None
        saved = map_backgrounds.save_map_background_upload(
            backgrounds_dir, base64.b64encode(raw).decode("ascii"), source.name,
        )
        if not saved.get("ok") or not isinstance(saved.get("map_background"), dict):
            return None
        asset_id = str(saved["map_background"].get("asset_id") or "")
        if not asset_id or map_backgrounds.map_background_file(backgrounds_dir, asset_id) is None:
            return None
        return {
            "asset_id": asset_id,
            "digest": asset_id,
            "source_path": f"map-backgrounds/{asset_id}.webp",
            "mime": "image/webp",
        }

    adventure_runtime_deps = adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda instance: _resolve_runtime_adventure_binding(
            get_adventure_resolver, load_rule_for_game, load_runtime_for_game, instance,
        ),
        materialize_world_seed=materialize_world_seed,
        rules_evaluator=lambda instance: rule_loading.adventure_runtime_adapter(
            load_runtime_for_game, instance, "adventure_rules_evaluator",
        ),
        reward_converter=lambda instance: rule_loading.adventure_runtime_adapter(
            load_runtime_for_game, instance, "adventure_reward_converter",
        ),
        queue_reward_intents=queue_rewards,
        milestone_hook=lambda instance: rule_loading.adventure_runtime_adapter(
            load_runtime_for_game, instance, "adventure_milestone_hook",
        ),
        save_instance=deps.registry.save,
        materialize_scene_background=materialize_scene_background,
    )

    avatar_file = (
        (lambda asset_id: deps.avatars.file(asset_id))
        if deps.avatars is not None
        else (lambda _asset_id: None)
    )
    save_avatar_upload = (
        (lambda file_data, file_name: deps.avatars.save_upload(file_data, file_name))
        if deps.avatars is not None
        else (lambda _file_data, _file_name: {"ok": False})
    )
    preview_avatar_upload = (
        deps.avatars.preview_upload
        if deps.avatars is not None
        else (lambda *_a, **_kw: {"ok": False})
    )
    generated_image_file = (
        (lambda asset_id: deps.generated_images.image_file(asset_id))
        if deps.generated_images is not None
        else (lambda _asset_id: None)
    )
    package_scene_image = (
        (lambda reference, files: deps.scene_images.package(reference, files))
        if deps.scene_images is not None
        else (lambda _reference, _files: None)
    )
    save_scene_upload = (
        deps.scene_images.save_upload
        if deps.scene_images is not None
        else (lambda *_a, **_kw: {"ok": False})
    )
    preview_scene_upload = (
        deps.scene_images.preview_upload
        if deps.scene_images is not None
        else (lambda *_a, **_kw: {"ok": False})
    )
    package_content_map = (
        (
            lambda *args, **kwargs: content_pack_maps.package_content_map(
                deps.content_map_dependencies, *args, **kwargs,
            )
        )
        if deps.content_map_dependencies is not None
        else (lambda *_args, **_kwargs: None)
    )

    plugin_content_deps = plugins.PluginContentDependencies(
        plugin_host=deps.plugin_host,
        store=plugins.PluginContentStoreDependencies(
            lorebook=deps.lorebook,
            list_games=deps.registry.list_all,
            list_character_cards=lambda: character_cards.list_character_cards(
                get_character_card_dependencies(),
            ),
            save_character_card=lambda card: character_cards.save_character_card(
                get_character_card_dependencies(), card,
            ),
            delete_character_card=lambda card_id: character_cards.delete_character_card(
                get_character_card_dependencies(), card_id,
            ),
            save_entry=lambda entry: worlds.save_entry(get_world_dependencies(), entry),
            save_book_entry=lambda book_id, entry: lorebooks.save_lorebook_entry(
                get_lorebook_dependencies(), book_id, entry,
            ),
        ),
        portraits=plugins.PluginPortraitDependencies(
            plugin_asset_path=lambda plugin_id, relative_path: plugins.plugin_asset_path(
                plugin_host_deps, plugin_id, relative_path,
            ),
            avatar_file=avatar_file,
            generated_image_file=generated_image_file,
            save_avatar_upload=save_avatar_upload,
        ),
    )
    plugin_lifecycle_deps = plugins.PluginLifecycleDependencies(
        plugin_host=deps.plugin_host,
        content=plugin_content_deps,
    )
    plugin_export_deps = plugins.PluginExportDependencies(
        plugin_host=deps.plugin_host,
        lorebook=deps.lorebook,
        rules_dir=deps.rules_dir,
        list_character_cards=lambda: character_cards.list_character_cards(
            get_character_card_dependencies(),
        ),
        media=plugins.PluginExportMediaDependencies(
            package_scene_image=package_scene_image,
            package_content_map=package_content_map,
            avatar_file=avatar_file,
            generated_image_file=generated_image_file,
            plugin_asset_path=lambda plugin_id, relative_path: plugins.plugin_asset_path(
                plugin_host_deps, plugin_id, relative_path,
            ),
        ),
        adventure_resolver=adventure_resolver,
    )

    adventure_deps = adventures.AdventureDependencies(
        adventure_loader=adventure_resolver,
        adventure_registry=adventure_source_registry,
        adventure_resolver=adventure_resolver,
        list_instances=deps.registry.list_all,
        list_save_metadata=lambda: persistence.scan_save_metadata(deps.registry),
        load_rule_by_id=load_rule_by_id,
        ruleset_registry=ruleset_registry,
        default_runtime_requirement=default_adventure_runtime_requirement,
        builtin_adventures_dir=builtin_adventures_dir,
    )

    content_text_review = ContentTextReview(
        ContentReviewDependencies(
            world_deps,
            lorebook_deps,
            character_card_deps,
            adventure_deps,
            deps.data_dir / "content-import-receipts",
        )
    )
    module_resources_service = ModuleResources(
        ModuleResourceDependencies(module_deps, lorebook_deps),
    )
    module_forks_service = ModuleForks(
        ModuleForkDependencies(
            module_resources_service,
            world_deps,
            lorebook_deps,
            character_card_deps,
            adventure_deps,
            save_avatar_upload,
            save_scene_upload,
            preview_avatar_upload,
            preview_scene_upload,
        )
    )

    generation_deps = generation.GenerationDependencies(
        llm_client=deps.llm_client,
        llm_configuration_error=llm_config_error,
        worlds_dir=deps.worlds_dir,
        lorebook_store=deps.lorebook,
        rules_dir=deps.rules_dir,
        registry=deps.registry,
        parse_game_key=_parse_game_key,
        get_instance=deps.registry.get,
        load_rule_by_id=load_rule_by_id,
        load_rule_for_game=load_rule_for_game,
        character_gen_max_tokens=deps.character_gen_max_tokens,
        text_gen_max_tokens=deps.text_gen_max_tokens,
    )
    rule_deps = rules.RuleDependencies(
        rules_dir=deps.rules_dir,
        ruleset_registry=ruleset_registry,
        plugin_host=deps.plugin_host,
        has_games_using_rule=lambda rule_id: any(
            instance.rule_id == rule_id for instance in deps.registry.list_all()
        ),
    )
    ruleset_builder_deps = ruleset_builder.RulesetBuilderDependencies(
        load_rule=load_rule_by_id,
        ruleset_registry=ruleset_registry,
    )
    lore_preview_service = knowledge.LorePreviewService(
        knowledge.LorePreviewDependencies(
            lorebook=deps.lorebook,
            get_instance=deps.registry.get,
            parse_game_key=_parse_game_key,
            content_projection=ContentProjectionService(deps.lorebook),
        )
    )

    list_lorebooks = deps.list_lorebooks or (
        lambda include_all=False: lorebooks.list_lorebooks(
            get_lorebook_dependencies(), "", "", include_all=include_all,
        )
    )
    game_lorebooks = GameLorebookService(
        GameLorebookDependencies(
            store=deps.lorebook,
            get_game=get_game_instance,
            list_books=lambda: list_lorebooks(include_all=True),
            save_instance=deps.registry.save,
        )
    )

    world_snapshot = lambda identity: worlds.authoring_recovery_snapshot(
        get_world_dependencies(), identity,
    )
    card_snapshot = lambda identity: character_cards.authoring_recovery_snapshot(
        get_character_card_dependencies(), identity,
    )
    update_world = deps.update_world or (
        lambda world_id, **fields: worlds.update_world(
            get_world_dependencies(), world_id, **fields,
        )
    )
    update_card = deps.update_character_card or (
        lambda card_id, updates: character_cards.update_character_card(
            get_character_card_dependencies(), card_id, updates,
        )
    )
    get_world_definition = deps.get_world_definition or (
        lambda world_id: worlds.get_world_definition(get_world_dependencies(), world_id)
    )
    save_lorebook_entry = deps.save_lorebook_entry or (
        lambda book_id, entry: lorebooks.save_lorebook_entry(
            get_lorebook_dependencies(), book_id, entry,
        )
    )
    list_games = deps.list_games or (lambda: {"games": []})

    metadata_recovery = MetadataRecoveryService(
        MetadataRecoveryDependencies(
            store=deps.lorebook,
            world_snapshot=world_snapshot,
            world_update=lambda identity, patch: update_world(
                identity, **{**world_snapshot(identity)["fields"], **patch},
            ),
            card_snapshot=card_snapshot,
            card_update=update_card,
        )
    )
    content_recovery = ContentRecoveryService(
        ContentRecoveryDependencies(
            store=deps.lorebook,
            list_games=list_games,
            get_game=get_game_instance,
            world_definition=get_world_definition,
            save_entry=save_lorebook_entry,
        ),
        metadata=metadata_recovery,
    )

    return ContentCreatorDomainBundle(
        creator_projects=creator_projects,
        creator_worker_jobs=creator_worker_jobs,
        builtin_adventures_dir=builtin_adventures_dir,
        adventure_resolver=adventure_resolver,
        adventure_source_registry=adventure_source_registry,
        adventure_loader=adventure_resolver,
        character_cards_path=character_cards_path,
        ruleset_character_dependencies=ruleset_character_deps,
        character_card_dependencies=character_card_deps,
        card_advancement_dependencies=card_advancement_deps,
        tavern_import=tavern_import_service,
        module_dependencies=module_deps,
        adventure_runtime_dependencies=adventure_runtime_deps,
        world_dependencies=world_deps,
        plugin_content_dependencies=plugin_content_deps,
        plugin_lifecycle_dependencies=plugin_lifecycle_deps,
        plugin_export_dependencies=plugin_export_deps,
        adventure_dependencies=adventure_deps,
        lorebook_dependencies=lorebook_deps,
        lorebook_usage_dependencies=lorebook_usage_deps,
        content_text_review=content_text_review,
        module_resources_service=module_resources_service,
        module_forks_service=module_forks_service,
        generation_dependencies=generation_deps,
        rule_dependencies=rule_deps,
        ruleset_builder_dependencies=ruleset_builder_deps,
        lore_preview=lore_preview_service,
        game_lorebooks=game_lorebooks,
        metadata_recovery=metadata_recovery,
        content_recovery=content_recovery,
    )
