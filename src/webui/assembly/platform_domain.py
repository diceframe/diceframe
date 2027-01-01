"""Platform domain assembly for DiceFrame's WebUI runtime.

Owns assembly of platform infrastructure (public content, legal, announcements,
system, tunnel, hub, LLM connection check), plugin host & bot bridges, media /
voice / ASR / TTS / image-generation services, and the assistant agent runtime.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.application_actions import ActionRegistry
from src.assistant_agent_limits import DEFAULT_TASK_MAX_TOKENS
from src.engine.participant_view import resolve_viewer
from src.generation_limits import DEFAULT_TEXT_GEN_MAX_TOKENS
from src.runtime_diagnostics import assistant_runtime_log_context
from src.webui.services import (
    announcements,
    asr,
    assistant,
    avatars,
    bot_access,
    bot_extensions,
    content,
    content_pack_maps,
    generated_images,
    generation,
    hub,
    legal,
    map_backgrounds,
    plugins,
    scene_images,
    speech,
    standing_portraits,
    system,
    tunnel,
)
from src.webui.services._common import _parse_game_key
from src.webui.services.assistant_agent import AgentDependencies, AgentRuntime
from src.webui.services.assistant_agent_application import (
    AgentApplicationDependencies,
    application_tools,
)
from src.webui.services.assistant_adventure_tools import (
    AdventureQueryToolDependencies, adventure_query_tools,
)
from src.webui.services.assistant_authoring import AuthoringDependencies, authoring_tools
from src.webui.services.assistant_content import AgentContentDependencies, AgentContentTools
from src.webui.services.assistant_foundry_tools import FoundryToolDependencies, foundry_tools
from src.webui.services.assistant_game_lorebook_tools import game_lorebook_tools
from src.webui.services.assistant_gameplay_tools import (
    GameplayToolDependencies,
    gameplay_tools,
)
from src.webui.services.assistant_library_tools import (
    LibraryToolCallbacks,
    build_library_actions,
)
from src.webui.services.assistant_plugin_tools import PluginActionDependencies, plugin_tools
from src.webui.services.assistant_recovery_tools import recovery_tools
from src.webui.services.assistant_ruleset_tools import (
    RulesetToolDependencies,
    ruleset_domain,
    ruleset_source_name,
)
from src.webui.services.assistant_tactical_scene_tools import (
    TacticalSceneToolDependencies,
    tactical_scene_tools,
)
from src.webui.services.assistant_world_tools import WorldToolDependencies, world_tools

logger = logging.getLogger("trpg")


def _unregistered_save_mentions(save_dir: Path, asset_id: str, registered_dirs: set[Path]) -> bool:
    """True when a save the registry did not load may reference ``asset_id``."""

    if not save_dir.exists():
        return False
    for entry in save_dir.iterdir():
        if not entry.is_dir() or entry in registered_dirs:
            continue
        for name in ("state.json", "state.backup.json", "chatlog.jsonl"):
            state = entry / name
            if state.is_file() and asset_id in state.read_text(encoding="utf-8", errors="replace"):
                return True
    return False


def _default_standing_portrait_is_referenced(
    registry: Any,
    read_cards_strict: Callable[[], Any] | None,
    asset_id: str,
) -> bool:
    """Refuse asset deletion while any persisted/live character uses it."""

    def contains(value: Any) -> bool:
        if isinstance(value, dict):
            if value.get("kind") == "upload" and str(value.get("asset_id") or "") == asset_id:
                return True
            return any(contains(item) for item in value.values())
        if isinstance(value, list):
            return any(contains(item) for item in value)
        return False

    registered_dirs: set[Path] = set()
    try:
        for instance in registry.list_all():
            registered_dirs.add(registry.save_package_state_path(instance.game_key).parent)
            if contains(instance.to_dict()) or contains(list(instance.log)):
                return True
        if _unregistered_save_mentions(registry.save_dir, asset_id, registered_dirs):
            return True
        cards = read_cards_strict() if read_cards_strict is not None else []
    except Exception:
        logger.exception(
            "Standing portrait reference scan failed; refusing to delete: %s",
            asset_id,
        )
        return True
    return contains(cards)


def voice_profile_exists(speech_service: Any, voice_id: str) -> bool:
    """True when the personal voice profile still exists (GAL P8)."""

    if speech_service is None:
        return True  # 无法校验时不省略：合成端仍会 fail closed 报错。
    return any(
        str(item.get("id") or "") == voice_id
        for item in speech_service.editable_voice_profiles()
    )


@dataclass(frozen=True)
class PlatformDomainDependencies:
    """Explicit dependencies required to assemble the platform domain."""

    data_dir: Path
    registry: Any
    config_state: Callable[[], dict[str, Any]]
    save_config: Callable[[], None]
    llm_client: Any = None
    get_llm_client: Callable[[], Any] | None = None
    llm_configuration_error: Callable[[str], dict[str, Any] | None] | None = None
    plugin_host: Any = None
    hub_client: Any = None
    speech_service: Any = None
    asr_service: Any = None
    imagegen_service: Any = None
    content_cache_dir: Path | None = None
    content_mirrors: Any | None = None
    text_gen_max_tokens: int = DEFAULT_TEXT_GEN_MAX_TOKENS
    get_game_instance: Callable[[str], Any] | None = None
    load_world_template: Callable[[str, str], dict[str, Any] | None] | None = None
    get_rule_template: Callable[[str, str], dict[str, Any]] | None = None
    update_map_background: Callable[..., Any] | None = None
    read_character_cards_strict: Callable[[], Any] | None = None
    standing_portrait_is_referenced: Callable[[str], bool] | None = None
    list_plugins: Callable[[], dict[str, Any]] | None = None
    plugin_asset_path: Callable[[str, str], Any] | None = None
    # Lazy getters for instance-owned, replaceable dependencies; closures must
    # not capture the value at assembly time.
    get_plugin_host: Callable[[], Any] | None = None
    get_avatar_file: Callable[[str], Any] | None = None
    get_generated_image_file: Callable[[str], Any] | None = None


@dataclass(frozen=True)
class PlatformDomainBundle:
    """Typed service/dependency bundle owned by the platform domain."""

    content: content.PublicContentService
    legal: legal.LegalService
    avatars: avatars.AvatarService
    standing_portraits: standing_portraits.StandingPortraitService
    scene_images: scene_images.SceneImageService
    map_backgrounds: map_backgrounds.MapBackgroundService
    content_map_dependencies: content_pack_maps.ContentMapDependencies
    bot_access: bot_access.BotAccessService
    bot_extensions: bot_extensions.BotExtensionService
    plugin_host_dependencies: plugins.PluginHostDependencies
    assistant_dependencies: assistant.AssistantDependencies
    connection_dependencies: generation.ConnectionDependencies
    tunnel_dependencies: tunnel.TunnelDependencies
    hub_service: hub.HubService
    web_speech: speech.WebSpeechService
    web_asr: asr.WebAsrService
    system: system.SystemService
    announcements: announcements.AnnouncementService
    generated_images: generated_images.GeneratedImageService


def assemble_platform_domain(deps: PlatformDomainDependencies) -> PlatformDomainBundle:
    """Assemble platform, media, voice, plugin-host, bot, and hub services."""

    get_game_instance = deps.get_game_instance or (
        lambda game_key: deps.registry.get(_parse_game_key(game_key))
    )
    get_llm = deps.get_llm_client or (lambda: deps.llm_client)
    llm_config_error = deps.llm_configuration_error or (lambda _language="zh-CN": None)
    get_plugin_host = deps.get_plugin_host or (lambda: deps.plugin_host)

    plugin_host_deps = plugins.PluginHostDependencies(plugin_host=deps.plugin_host)
    list_plugins = deps.list_plugins or (lambda: plugins.list_plugins(plugin_host_deps))
    plugin_asset_path = deps.plugin_asset_path or (
        lambda plugin_id, relative_path: plugins.plugin_asset_path(
            plugin_host_deps, plugin_id, relative_path,
        )
    )

    public_content = content.PublicContentService(
        deps.content_cache_dir,
        mirror_manager=deps.content_mirrors,
    )
    legal_service = legal.LegalService(
        legal.LegalDependencies(
            fetch_public_json=public_content.fetch_json,
            fetch_public_text=public_content.fetch_text,
        )
    )

    avatars_service = avatars.AvatarService(deps.data_dir / "avatars")

    def _is_standing_portrait_referenced(asset_id: str) -> bool:
        if deps.standing_portrait_is_referenced is not None:
            return deps.standing_portrait_is_referenced(asset_id)
        return _default_standing_portrait_is_referenced(
            deps.registry,
            deps.read_character_cards_strict,
            asset_id,
        )

    standing_portraits_service = standing_portraits.StandingPortraitService(
        deps.data_dir / "standing-portraits",
        is_referenced=_is_standing_portrait_referenced,
    )

    generated_images_service: generated_images.GeneratedImageService
    get_avatar_file = deps.get_avatar_file or (
        lambda asset_id: avatars_service.file(asset_id)
    )
    get_generated_image_file = deps.get_generated_image_file or (
        lambda asset_id: generated_images_service.image_file(asset_id)
    )

    scene_images_service = scene_images.SceneImageService(
        scene_images.SceneImageDependencies(
            images_dir=deps.data_dir / "scene-images",
            load_world_template=deps.load_world_template or (lambda _wid, _lang="": None),
            get_rule_template=deps.get_rule_template or (lambda _rid, _lang="": {}),
            generated_image_file=lambda asset_id: get_generated_image_file(asset_id),
            plugin_asset_path=plugin_asset_path,
        )
    )
    def _resolve_plugin_map_background(map_id: str) -> tuple[str, str] | None:
        from src.webui.map_domain.presentation import public_map_definition
        from src.webui.map_domain.selection import select_plugin_map

        host = get_plugin_host()
        if host is None:
            return None
        assets = host.list_map_assets("")
        definition = select_plugin_map(assets.get("maps", []), map_id)
        if not definition:
            return None
        plugin_id = str(definition.get("plugin_id") or "")
        runtimes = getattr(host, "plugins", {})
        runtime = runtimes.get(plugin_id) if isinstance(runtimes, dict) else None
        if runtime is None or str(getattr(runtime, "status", "") or "") in {"disabled", "failed"}:
            return None
        if isinstance(getattr(runtime, "config", None), dict) and not runtime.config.get("enabled"):
            return None
        public = public_map_definition(definition, assets)
        background = (public or {}).get("background")
        if not isinstance(background, dict) or not background.get("path"):
            return None
        return str(background.get("plugin_id") or plugin_id), str(background["path"])

    map_backgrounds_service = map_backgrounds.MapBackgroundService(
        deps.data_dir / "map-backgrounds",
        lambda asset_id: get_generated_image_file(asset_id),
        resolve_plugin_map_background=_resolve_plugin_map_background,
        plugin_asset_path=plugin_asset_path,
    )
    content_map_deps = content_pack_maps.ContentMapDependencies(
        resolve_background_file=map_backgrounds_service.resolve_file,
    )

    generated_images_service = generated_images.GeneratedImageService(
        generated_images.GeneratedImageDependencies(
            imagegen=deps.imagegen_service,
            get_instance=get_game_instance,
            save_instance=deps.registry.save,
            update_map_background=deps.update_map_background or (lambda *_a, **_kw: {"ok": False}),
            avatar_file=lambda asset_id: get_avatar_file(asset_id),
            llm_client=deps.llm_client,
        )
    )

    bot_access_service = bot_access.BotAccessService(
        bot_access.BotAccessDependencies(
            registry=deps.registry,
            parse_game_key=_parse_game_key,
        )
    )
    bot_extensions_service = bot_extensions.BotExtensionService(
        bot_extensions.BotExtensionDependencies(plugin_host=deps.plugin_host)
    )

    assistant_deps = assistant.AssistantDependencies(
        list_plugins=list_plugins,
        llm_configuration_error=llm_config_error,
        llm_client=deps.llm_client,
        data_dir=deps.data_dir,
        text_gen_max_tokens=deps.text_gen_max_tokens,
    )
    connection_deps = generation.ConnectionDependencies(
        llm_client=deps.llm_client,
        config_state=lambda: deps.config_state() or {},
    )
    tunnel_deps = tunnel.TunnelDependencies(
        config_state=deps.config_state,
        save_config=deps.save_config,
        list_plugins=list_plugins,
    )
    hub_service = hub.HubService(
        hub.HubDependencies(
            client=deps.hub_client,
            plugin_host=deps.plugin_host,
            config_state=deps.config_state,
            save_config=deps.save_config,
            current_legal_documents=legal_service.current_documents,
            legal_bundle_version=legal.bundle_version,
            legal_acceptance_payload=legal.acceptance_payload,
            legal_accepted=legal.accepted,
            record_legal_acceptance=legal.record_acceptance,
        )
    )
    web_speech_service = speech.WebSpeechService(
        speech.SpeechDependencies(
            backend=deps.speech_service,
            plugin_host=deps.plugin_host,
            get_instance=deps.registry.get,
            parse_game_key=_parse_game_key,
        )
    )
    web_asr_service = asr.WebAsrService(
        asr.AsrDependencies(
            backend=deps.asr_service,
            get_instance=deps.registry.get,
            parse_game_key=_parse_game_key,
        )
    )
    system_service = system.SystemService(
        system.SystemDependencies(
            data_dir=deps.data_dir,
            config_state=lambda: deps.config_state() or {},
            proxy_url=lambda: str(getattr(get_llm(), "proxy_url", "") or ""),
            mirrors=lambda: getattr(get_plugin_host(), "mirrors", None),
        )
    )
    announcements_service = announcements.AnnouncementService(
        announcements.AnnouncementDependencies(
            fetch_public_text=public_content.fetch_text,
            disk_cache_age=public_content.disk_cache_age,
        )
    )

    return PlatformDomainBundle(
        content=public_content,
        legal=legal_service,
        avatars=avatars_service,
        standing_portraits=standing_portraits_service,
        scene_images=scene_images_service,
        map_backgrounds=map_backgrounds_service,
        content_map_dependencies=content_map_deps,
        bot_access=bot_access_service,
        bot_extensions=bot_extensions_service,
        plugin_host_dependencies=plugin_host_deps,
        assistant_dependencies=assistant_deps,
        connection_dependencies=connection_deps,
        tunnel_dependencies=tunnel_deps,
        hub_service=hub_service,
        web_speech=web_speech_service,
        web_asr=web_asr_service,
        system=system_service,
        announcements=announcements_service,
        generated_images=generated_images_service,
    )


@dataclass(frozen=True)
class AssistantAgentAssemblyDependencies:
    """Explicit callbacks used to assemble the assistant agent and action registry."""

    data_dir: Path
    lorebook: Any
    save_instance: Callable[[Any], None]
    get_llm_client: Callable[[], Any]
    llm_configuration_error: Callable[[str], dict[str, Any] | None]
    get_game_instance: Callable[[str], Any]
    game_detail: Callable[..., Any]
    create_game: Callable[..., Any]
    set_player_control: Callable[..., Any]
    submit_action: Callable[..., Any]
    generate_text: Callable[..., Any]
    review_content_text: Callable[..., Any]
    commit_content_text: Callable[..., Any]
    generate_rule: Callable[..., Any]
    generate_generated_image: Callable[..., Any]
    list_worlds: Callable[..., Any]
    list_world_templates: Callable[..., Any]
    clone_world_from_template: Callable[..., Any]
    update_world: Callable[..., Any]
    list_lorebooks: Callable[..., Any]
    list_lorebook_bindings: Callable[..., Any]
    create_lorebook: Callable[..., Any]
    update_lorebook: Callable[..., Any]
    export_lorebook: Callable[..., Any]
    preview_lorebook_import: Callable[..., Any]
    commit_lorebook_plan: Callable[..., Any]
    list_lorebook_entries: Callable[..., Any]
    save_lorebook_entry: Callable[..., Any]
    list_adventures: Callable[..., Any]
    copy_adventure: Callable[..., Any]
    adventure_detail: Callable[..., Any]
    list_character_cards: Callable[..., Any]
    update_character_card: Callable[..., Any]
    list_rules: Callable[..., Any]
    get_rule_template: Callable[..., Any]
    list_games: Callable[..., Any]
    list_plugins: Callable[..., Any]
    list_plugin_tools: Callable[..., Any]
    invoke_plugin_tool: Callable[..., Any]
    update_plugin_config: Callable[..., Any]
    creator_projects: Any
    creator_worker_jobs: Any
    run_creator_worker: Callable[..., Any]
    build_creator_project: Callable[..., Any]
    content_recovery: Any
    metadata_recovery: Any
    game_lorebooks: Any
    world_snapshot: Callable[[str], Any]
    card_snapshot: Callable[[str], Any]
    game_adventure_projection: Callable[..., Any]
    ruleset_submit_intent: Callable[..., Any]
    run_story: Any
    resource_recovery: Any
    ruleset_rest_submit_live: Callable[..., Any]
    ruleset_rest_decide: Callable[..., Any]
    game_preferences: Callable[..., Any]
    update_game_preferences: Callable[..., Any]
    ruleset_available_actions: Callable[..., Any]
    create_manual_roll_request: Callable[..., Any]
    ruleset_check_options: Callable[..., Any]
    tactical_scene_read: Callable[..., Any]
    tactical_scene_apply: Callable[..., Any]
    foundry_import_preview: Callable[..., Any]
    foundry_import_commit: Callable[..., Any]
    ruleset_condition_catalog: Callable[..., Any]
    agent_ruleset_runtime_ids: Callable[[], tuple[str, ...]]
    ruleset_agent_tools: Callable[[RulesetToolDependencies, str], tuple[Any, ...]]
    visible_ruleset_domains: Callable[[str, dict[str, Any]], frozenset[str]]
    max_tokens: int = 4096
    task_max_tokens: int = DEFAULT_TASK_MAX_TOKENS
    get_fold_llm_client: Callable[[], Any] | None = None
    resolve_adventure_bundle: Callable[[Any], Any] | None = None


@dataclass(frozen=True)
class AssistantAgentBundle:
    """Typed output of assistant agent assembly."""

    application_actions: ActionRegistry
    ruleset_agent_sources: dict[str, str]
    ruleset_agent_domains: dict[str, str]
    assistant_agent: AgentRuntime


def assemble_assistant_agent(deps: AssistantAgentAssemblyDependencies) -> AssistantAgentBundle:
    """Assemble the live ActionRegistry, dynamic sources, and AgentRuntime."""

    agent_content = AgentContentTools(
        AgentContentDependencies(
            generate_text=deps.generate_text,
            review_content=deps.review_content_text,
            commit_content=deps.commit_content_text,
        )
    )
    agent_tools = application_tools(
        AgentApplicationDependencies(
            catalogs={
                "worlds": deps.list_worlds,
                "world_templates": deps.list_world_templates,
                "lorebooks": lambda: deps.list_lorebooks(include_all=True),
                "adventures": deps.list_adventures,
                "characters": deps.list_character_cards,
                "rules": deps.list_rules,
                "games": deps.list_games,
                "plugins": deps.list_plugins,
                "plugin_tools": deps.list_plugin_tools,
            },
            get_game=deps.get_game_instance,
            read_game=deps.game_detail,
            create_game=deps.create_game,
            content=agent_content,
            set_player_control=deps.set_player_control,
            submit_action=deps.submit_action,
            generate_rule=deps.generate_rule,
            generate_image=deps.generate_generated_image,
            invoke_plugin_tool=deps.invoke_plugin_tool,
            update_plugin=deps.update_plugin_config,
            runtime_logs=lambda: assistant_runtime_log_context(deps.data_dir),
            creator_projects=deps.creator_projects,
            worker_jobs=deps.creator_worker_jobs,
            run_creator_worker=deps.run_creator_worker,
            build_creator_project=deps.build_creator_project,
        )
    )

    def agent_game_players(game_key: str, owner: str) -> dict[str, Any]:
        instance = deps.get_game_instance(game_key)
        if instance is None:
            raise ValueError("Game does not exist")
        viewer = resolve_viewer(
            instance, user_id=owner, owner_authenticated=True, player_preview=False,
        )
        if not viewer.is_gm:
            raise PermissionError("GM access required")
        return {"players": {uid: {} for uid in instance.players}}

    agent_tools += authoring_tools(
        AuthoringDependencies(
            list_worlds=deps.list_worlds,
            update_world=deps.update_world,
            list_book_entries=deps.list_lorebook_entries,
            save_book_entry=deps.save_lorebook_entry,
            list_cards=deps.list_character_cards,
            update_card=deps.update_character_card,
            adventure_detail=deps.adventure_detail,
            get_rule=deps.get_rule_template,
            write_entries_with_recovery=deps.content_recovery.write_entries,
            write_book_visibility_with_recovery=deps.content_recovery.write_book_visibility,
            preview_book_visibility_with_recovery=deps.content_recovery.preview_book_visibility,
            book_snapshot=deps.lorebook.snapshot_lorebook,
            book_visibility_receipt=deps.content_recovery.read_book_visibility_receipt,
            write_world_with_recovery=deps.metadata_recovery.write_world,
            write_card_with_recovery=deps.metadata_recovery.write_card,
            world_snapshot=deps.world_snapshot,
            card_snapshot=deps.card_snapshot,
            game_players=agent_game_players,
        )
    )
    agent_tools += recovery_tools(deps.content_recovery)
    agent_tools += game_lorebook_tools(deps.game_lorebooks)
    agent_tools += gameplay_tools(
        GameplayToolDependencies(
            get_game=deps.get_game_instance,
            viewer_for=lambda instance, owner: resolve_viewer(
                instance, user_id=owner, owner_authenticated=True, player_preview=False,
            ),
            adventure_projection=lambda instance, viewer: deps.game_adventure_projection(
                instance.game_key, viewer_is_gm=viewer.is_gm, viewer_uid=viewer.uid,
            ),
            adventure_command=lambda instance, body, uid, gm: deps.ruleset_submit_intent(
                instance.game_key, uid, gm, body,
            ),
            run_story=deps.run_story,
            recovery=deps.resource_recovery,
            rest=deps.ruleset_rest_submit_live,
            rest_decide=deps.ruleset_rest_decide,
            room_preferences=deps.game_preferences,
            set_room_preferences=deps.update_game_preferences,
            available_ruleset_actions=deps.ruleset_available_actions,
            submit_ruleset_intent=deps.ruleset_submit_intent,
            create_manual_roll=deps.create_manual_roll_request,
            check_options=deps.ruleset_check_options,
        )
    )
    agent_tools += world_tools(
        WorldToolDependencies(
            get_game=deps.get_game_instance,
            viewer_for=lambda instance, owner: resolve_viewer(
                instance, user_id=owner, owner_authenticated=True, player_preview=False,
            ),
            save_instance=deps.save_instance,
        )
    )
    agent_tools += adventure_query_tools(
        AdventureQueryToolDependencies(
            get_game=deps.get_game_instance,
            lorebook=deps.lorebook,
            resolve_adventure=deps.resolve_adventure_bundle,
        )
    )
    agent_tools += build_library_actions(
        LibraryToolCallbacks(
            list_worlds=deps.list_world_templates,
            clone_world=deps.clone_world_from_template,
            list_lorebooks=lambda: deps.list_lorebooks(include_all=True),
            read_lorebook=deps.lorebook.get_lorebook,
            list_lorebook_bindings=deps.list_lorebook_bindings,
            create_lorebook=deps.create_lorebook,
            update_lorebook=deps.update_lorebook,
            export_lorebook=deps.export_lorebook,
            preview_lorebook_import=deps.preview_lorebook_import,
            commit_lorebook_plan=deps.commit_lorebook_plan,
            list_adventures=deps.list_adventures,
            copy_adventure=deps.copy_adventure,
            adventure_detail=deps.adventure_detail,
        )
    )
    agent_tools += tactical_scene_tools(
        TacticalSceneToolDependencies(
            get_game=deps.get_game_instance,
            viewer_for=lambda instance, owner: resolve_viewer(
                instance, user_id=owner, owner_authenticated=True, player_preview=False,
            ),
            read_tactical_scene=lambda game_key, viewer, scene_id=None: deps.tactical_scene_read(
                game_key, viewer, scene_id,
            ),
            apply_op=lambda game_key, viewer, op, expected_revision: deps.tactical_scene_apply(
                game_key, viewer, op, expected_revision=expected_revision,
            ),
        )
    )
    agent_tools += foundry_tools(
        FoundryToolDependencies(
            get_game=deps.get_game_instance,
            viewer_for=lambda instance, owner: resolve_viewer(
                instance, user_id=owner, owner_authenticated=True, player_preview=False,
            ),
            preview=lambda game_key, viewer, scene, source_version: deps.foundry_import_preview(
                game_key, viewer, scene, source_version=source_version,
            ),
            commit=lambda game_key, viewer, plan, **options: deps.foundry_import_commit(
                game_key, viewer, plan, **options,
            ),
        )
    )

    application_actions = ActionRegistry(agent_tools)
    plugin_action_dependencies = PluginActionDependencies(
        list_tools=deps.list_plugin_tools,
        invoke=deps.invoke_plugin_tool,
    )
    application_actions.register_source(
        "plugins", lambda: plugin_tools(plugin_action_dependencies),
    )

    ruleset_tool_dependencies = RulesetToolDependencies(
        get_game=deps.get_game_instance,
        viewer_for=lambda instance, owner: resolve_viewer(
            instance, user_id=owner, owner_authenticated=True, player_preview=False,
        ),
        submit_ruleset_intent=deps.ruleset_submit_intent,
        condition_catalog=deps.ruleset_condition_catalog,
    )
    ruleset_agent_sources: dict[str, str] = {}
    ruleset_agent_domains: dict[str, str] = {}
    for runtime_id in deps.agent_ruleset_runtime_ids():
        source_name = ruleset_source_name(runtime_id)
        ruleset_agent_sources[source_name] = runtime_id
        ruleset_agent_domains[runtime_id] = ruleset_domain(runtime_id)
        application_actions.register_source(
            source_name,
            lambda runtime_id=runtime_id: deps.ruleset_agent_tools(
                ruleset_tool_dependencies, runtime_id,
            ),
        )

    assistant_agent = AgentRuntime(
        AgentDependencies(
            llm_client=deps.get_llm_client,
            configuration_error=deps.llm_configuration_error,
            tools=(),
            registry=application_actions,
            storage_dir=deps.data_dir / "assistant_agent",
            answer=assistant.offline_answer,
            knowledge=assistant.agent_knowledge,
            review_content=agent_content.review,
            max_tokens=deps.max_tokens,
            task_max_tokens=deps.task_max_tokens,
            creator_projects=deps.creator_projects,
            ruleset_scope=deps.visible_ruleset_domains,
            fold_llm_client=deps.get_fold_llm_client,
        )
    )

    return AssistantAgentBundle(
        application_actions=application_actions,
        ruleset_agent_sources=ruleset_agent_sources,
        ruleset_agent_domains=ruleset_agent_domains,
        assistant_agent=assistant_agent,
    )
