"""Game domain assembly for DiceFrame's WebUI runtime.

Owns assembly of game lifecycle, queries, turns, ruleset gameplay, characters,
manual rolls, tactical scenes, maps, hosted combat, storytelling, and GM tools.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.adventures.scene_context import AdventureSceneContext
from src.commands.hosted_combat import HostedCombatScheduler
from src.engine.module_state import ModuleStateError
from src.engine.modules import ruleset_runtime
from src.engine.modules.module_selection import inspect_selection
from src.content_modules.module_selection import SelectionRevisionStore
from src.game_preferences import validate_preferences
from src.game_profiles.service import ProfileDependencies, ProfileService
from src.gameplays.builtin import DEFAULT_GAMEPLAYS
from src.rulesets.builtin import build_default_ruleset_registry, default_module_runtime_requirement
from src.rulesets.contracts import CurrentSceneRuntime
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui import game_lifecycle_context, rule_loading
import src.webui.rest_plans as rest_plans
from src.webui.assembly.ai_exploration import (
    ai_exploration_options,
    submit_ai_exploration_intent,
)
from src.webui.services import (
    adventure_runtime,
    adventures,
    character_cards,
    characters,
    check_reveals,
    encounter_map as encounter_map_service,
    foundry_import as foundry_import_service,
    game_controls,
    game_lifecycle,
    game_master,
    game_media,
    game_packages,
    game_preview as game_preview_service,
    game_queries,
    kp_questions,
    logs,
    manual_rolls,
    maps,
    memory as memory_service,
    module_selection_creation,
    plugins,
    ruleset_advancement,
    ruleset_gameplay,
    ruleset_rest,
    ruleset_ritual,
    seat_tokens,
    storytelling,
    table_speech,
    tactical_scene_ops as tactical_scene_ops_service,
    tactical_scene_read as tactical_scene_read_service,
    turns,
)
from src.webui.services._common import _parse_game_key
from src.webui.services.ai_seats import (
    AISeatDependencies, AISeatRuntime, AISeatService, apply_created_ai_seats,
)
from src.webui.services.check_decisions import (
    CheckDecisionDependencies,
    CheckDecisionService,
)
from src.webui.services.check_modes import CheckModeDependencies, CheckModeService
from src.webui.services.game_preferences import (
    GamePreferenceDependencies,
    GamePreferenceService,
)
from src.plugin_host.portrait_refs import materialize_plugin_portrait_asset
from src.webui.services.resource_recovery import RecoveryDependencies, RecoveryService
from src.webui.services.run_story import RunStoryDependencies, RunStoryService


@dataclass(frozen=True)
class GameDomainDependencies:
    """Explicit dependencies required to assemble the game domain."""

    registry: Any
    lorebook: Any
    memory: Any
    rules_dir: Path
    worlds_dir: Path
    ruleset_registry: RulesetRuntimeRegistry | None = None
    handler: Any = None
    llm_client: Any = None
    get_llm_client: Callable[[], Any] | None = None
    plugin_host: Any = None
    config_state: Callable[[], dict[str, Any]] | None = None
    has_config_state: bool = False
    load_world_template: Callable[[str, str], dict[str, Any] | None] | None = None
    load_rule_by_id: Callable[[str, str], Any] | None = None
    load_rule_for_game: Callable[[Any], Any] | None = None
    load_runtime_for_game: Callable[[Any], Any] | None = None
    resolve_ruleset_check: Callable[..., Any] | None = None
    llm_configuration_error: Callable[[str], dict[str, Any] | None] | None = None
    get_game_instance: Callable[[str], Any] | None = None
    avatar_file: Callable[[str], Any] | None = None
    save_avatar_upload: Callable[[str, str], dict[str, Any]] | None = None
    generated_image_file: Callable[[str], Any] | None = None
    standing_portrait_file: Callable[[str], Any] | None = None
    map_background_file: Callable[[str], Any] | None = None
    resolve_scene_image_file: Callable[..., Any] | None = None
    resolve_map_background_file: Callable[..., Any] | None = None
    save_scene_image_upload: Callable[..., Any] | None = None
    save_map_background_upload: Callable[..., Any] | None = None
    resolve_default_scene_image: Callable[..., Any] | None = None
    list_default_scene_images: Callable[..., Any] | None = None
    materialize_scene_image: Callable[..., Any] | None = None
    validate_map_background_selection: Callable[..., Any] | None = None
    voice_profile_exists: Callable[[str], bool] | None = None
    character_card_dependencies: character_cards.CharacterCardDependencies | None = None
    adventure_runtime_dependencies: adventure_runtime.AdventureRuntimeDependencies | None = None
    adventure_dependencies: adventures.AdventureDependencies | None = None
    plugin_content_dependencies: plugins.PluginContentDependencies | None = None
    sync_plugin_adventure_sources: Callable[[], None] | None = None
    bind_carried_game: Callable[[Any], Any] | None = None
    prepare_adventure_draft: Callable[[Any], Any] | None = None
    refresh_game_lorebook_index: Callable[[str], None] | None = None
    drain_economy_outbox: Callable[[Any], Any] | None = None
    resolve_broadcast: Callable[[], Any] | None = None
    resolve_pending_dice: Callable[..., Any] | None = None
    roll_for_game: Callable[..., Any] | None = None
    resolve_luck_decision: Callable[..., Any] | None = None
    decline_pending_luck: Callable[..., Any] | None = None
    economy_auto_reward_settings: Callable[..., Any] | None = None
    resolve_reward: Callable[..., Any] | None = None
    settle_adventure_completion: Callable[..., Any] | None = None
    create_player: Callable[..., Any] | None = None
    cleanup_orphan_game_templates: Callable[..., Any] | None = None
    # Lazy getters for instance-owned, replaceable dependencies. ``WebAPI``
    # exposes these as live attributes (tests and hot reload replace them after
    # construction), so closures must resolve them at call time.
    get_adventure_dependencies: Callable[[], Any] | None = None
    get_adventure_runtime_dependencies: Callable[[], Any] | None = None
    get_character_card_dependencies: Callable[[], Any] | None = None
    get_character_dependencies: Callable[[], Any] | None = None
    get_plugin_host: Callable[[], Any] | None = None
    get_turn_dependencies: Callable[[], Any] | None = None
    get_ruleset_gameplay_dependencies: Callable[[], Any] | None = None


@dataclass(frozen=True)
class GameDomainBundle:
    """Typed service/dependency bundle owned by the game domain."""

    ai_seat_runtime: AISeatRuntime
    ai_seats: AISeatService
    check_decisions: CheckDecisionService
    game_preferences: GamePreferenceService
    resource_recovery: RecoveryService
    run_story: RunStoryService
    check_modes: CheckModeService
    game_query_dependencies: game_queries.GameQueryDependencies
    tactical_scene_read_dependencies: tactical_scene_read_service.TacticalSceneReadDependencies
    tactical_scene_ops_dependencies: tactical_scene_ops_service.TacticalSceneOpDependencies
    encounter_map_dependencies: encounter_map_service.EncounterMapDependencies
    foundry_import_dependencies: foundry_import_service.FoundryImportDependencies
    character_dependencies: characters.CharacterDependencies
    storytelling: storytelling.StorytellingService
    ruleset_advancement_dependencies: ruleset_advancement.RulesetAdvancementDependencies
    live_advancement_dependencies: ruleset_advancement.LiveAdvancementDependencies
    ruleset_rest_dependencies: ruleset_rest.RulesetRestDependencies
    live_ruleset_rest_dependencies: ruleset_rest.LiveRulesetRestDependencies
    live_ruleset_ritual_dependencies: ruleset_ritual.LiveRulesetRitualDependencies
    memory_service: memory_service.MemoryService
    game_logs: logs.GameLogService
    game_packages: game_packages.GamePackageService
    game_controls: game_controls.GameControlService
    manual_rolls: manual_rolls.ManualRollService
    profile_games: ProfileService
    check_reveals: check_reveals.CheckRevealService
    seat_tokens: seat_tokens.SeatTokenService
    game_master: game_master.GameMasterService
    game_media: game_media.GameMediaService
    kp_questions: kp_questions.KPQuestionService
    table_speech: table_speech.TableSpeechService
    scene_context_provider: Callable[..., dict[str, Any]]
    ruleset_gameplay_dependencies: ruleset_gameplay.RulesetGameplayDependencies
    hosted_combat_scheduler: HostedCombatScheduler | None
    turn_dependencies: turns.TurnDependencies
    map_dependencies: maps.MapDependencies
    game_lifecycle: game_lifecycle.GameLifecycleService
    # 时间推进之后的域侧总反应：角色侧到期语义先落账，冒险门禁再评估。
    # 旅行、休息、仪式、回合推进、资源恢复都从这一个钩子走，谁也不必自己
    # 记着"推进完还要结算角色"。
    after_time_step: Callable[[Any], Any]
    # 营地走完就承载一次长休的规划器：旅行服务只负责写回，不认识「长休」。
    plan_camp_rests: Callable[..., dict[str, Any]]
    explicit_selection: Any = None


def _plugin_portrait_materializer(
    deps: GameDomainDependencies,
    get_plugin_host: Callable[[], Any],
) -> Callable[[str, str], dict[str, Any] | None]:
    """Bind declared plugin images into the local avatar store on write edges."""

    def _materialize(plugin_id: str, relative_path: str) -> dict[str, Any] | None:
        host = get_plugin_host()
        if host is None:
            return None
        runtimes = getattr(host, "plugins", {})
        runtime = runtimes.get(plugin_id) if isinstance(runtimes, dict) else None
        if runtime is not None and (
            str(getattr(runtime, "status", "") or "") in {"disabled", "failed"}
            or (
                isinstance(getattr(runtime, "config", None), dict)
                and runtime.config.get("enabled") is False
            )
        ):
            return None
        portraits = (
            deps.plugin_content_dependencies.portraits
            if deps.plugin_content_dependencies is not None
            else None
        )
        if portraits is not None:
            plugin_asset_path = portraits.plugin_asset_path
        else:
            def plugin_asset_path(pid: str, rel: str) -> Any:
                return host.public_asset_path(pid, rel)

        save_avatar_upload = deps.save_avatar_upload or (
            portraits.save_avatar_upload if portraits is not None else None
        )
        if save_avatar_upload is None:
            return None
        return materialize_plugin_portrait_asset(
            plugin_id,
            relative_path,
            plugin_asset_path=plugin_asset_path,
            save_avatar_upload=save_avatar_upload,
        )

    return _materialize


def _build_mechanics_hook_service(get_plugin_host: Callable[[], Any]):
    """Lazy sandbox mechanics hook service for gameplay (None when host disabled)."""

    host = get_plugin_host()
    if host is None:
        return None
    from src.plugin_host.mechanics import MechanicsCatalog, MechanicsHookService
    from src.webui.content_scope import allowed_plugin_ids_for_instance

    cache: dict[str, Any] = {"revision": None, "global": None, "all": None}

    def _refresh() -> None:
        # Rebuild only when discovery/config changed; caches hold immutable
        # read-only package entries only — never per-game private state.
        revision = getattr(host, "mechanics_revision", None)
        if revision is None or cache["global"] is None or cache["revision"] != revision:
            cache["global"] = MechanicsCatalog.from_host(host)
            try:
                all_sources = host.mechanics_sources(include_explicit_only=True)
            except TypeError:
                all_sources = host.mechanics_sources()
            cache["all"] = MechanicsCatalog.from_sources(all_sources)
            cache["revision"] = revision

    def global_catalog() -> Any:
        _refresh()
        return cache["global"]

    def scoped_catalog(instance: Any) -> Any:
        allowed = allowed_plugin_ids_for_instance(instance)
        _refresh()
        if allowed is None:
            return cache["global"]
        return cache["all"].subset(allowed)

    return MechanicsHookService(global_catalog, scoped_catalog=scoped_catalog)


def _mechanics_runtime_binding(runtime_id: str):
    """Resolve the ruleset-owned mechanics binding lazily (only core:dnd2024 today)."""

    if runtime_id != "core:dnd2024":
        return None
    from src.rulesets.dnd2024.mechanics_binding import Dnd2024MechanicsBinding

    return Dnd2024MechanicsBinding()


def map_assets_for_instance(assets: Any, scoped: Any = None, instance: Any = None) -> Any:
    """Scope contributed map assets to the instance's selected package closure."""

    if not isinstance(assets, dict):
        return assets
    status = inspect_selection(instance) if instance is not None else {}
    mode = status.get("mode")
    selected = set(status.get("selected_ids") or ())
    if mode in {"explicit", "protected_invalid"}:
        def keep(row: dict[str, Any]) -> bool:
            pid = str(row.get("plugin_id") or "")
            return (not pid or pid in selected) if mode == "explicit" else not pid
        return {
            key: [row for row in (rows or []) if isinstance(row, dict) and keep(row)]
            for key, rows in assets.items()
        }
    if callable(scoped):
        return {
            key: [
                row for row in (rows or [])
                if scoped(str(row.get("plugin_id") or "")) == "global"
            ]
            for key, rows in assets.items()
        }
    return assets


def wilderness_geometry_for(
    instance: Any, terrain: str, occurrence_id: str, locale: str,
    *, get_runtime: Callable[[Any], Any],
) -> dict[str, Any] | None:
    """Ruleset geometry for one encounter, or ``None`` when it has no map.

    This is the only place that may know dnd2024 ships its maps inside a ruleset
    bundle: the encounter-map service is generic, so it receives the answer as a
    callable instead of importing a concrete ruleset.  The sequence rows ->
    variant -> geometry stays on the ruleset side (``wilderness_geometry``), so
    narrowing by terrain cannot drift away from hashing the variant.

    ``get_runtime`` is a parameter rather than a closure of convenience: it is
    the one seam this function needs from the application, and passing it in
    keeps the function testable without assembling a whole WebAPI.
    """

    from src.rulesets.dnd2024.maps.tactical_map import wilderness_geometry

    runtime = get_runtime(instance)
    load_bundle = getattr(runtime, "load_bundle", None)
    if not callable(load_bundle):
        return None
    language = str(locale or getattr(instance, "language", "") or "")
    bundle = load_bundle(language)
    return wilderness_geometry(bundle, terrain=terrain, occurrence_id=occurrence_id)


def assemble_game_domain(deps: GameDomainDependencies) -> GameDomainBundle:
    """Assemble game lifecycle, query, turn, ruleset gameplay, and character services."""

    handler = deps.handler
    ruleset_registry = (
        deps.ruleset_registry
        or getattr(handler, "ruleset_registry", None)
        or build_default_ruleset_registry()
    )
    get_config_state = deps.config_state or (lambda: {})
    get_llm = deps.get_llm_client or (lambda: deps.llm_client)
    llm_config_error = deps.llm_configuration_error or (lambda _language="zh-CN": None)
    get_game_instance = deps.get_game_instance or (
        lambda game_key: deps.registry.get(_parse_game_key(game_key))
    )
    get_adventure_dependencies = deps.get_adventure_dependencies or (
        lambda: deps.adventure_dependencies
    )
    get_adventure_runtime_dependencies = deps.get_adventure_runtime_dependencies or (
        lambda: deps.adventure_runtime_dependencies
    )
    get_character_card_dependencies = deps.get_character_card_dependencies or (
        lambda: deps.character_card_dependencies
    )
    get_plugin_host = deps.get_plugin_host or (lambda: deps.plugin_host)

    load_world_template = deps.load_world_template or (
        lambda world_id, language="": rule_loading.load_world_template(
            deps.worlds_dir, get_plugin_host(), world_id, language,
        )
    )
    load_rule_by_id = deps.load_rule_by_id or (
        lambda rule_id, language="": rule_loading.load_rule_by_id(
            deps.rules_dir, get_plugin_host(), rule_id, language,
        )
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
    resolve_ruleset_check = deps.resolve_ruleset_check or (
        lambda instance, uid, check: rule_loading.resolve_ruleset_check(
            load_runtime_for_game, instance, uid, check,
        )
    )

    game_defaults = lambda: validate_preferences((get_config_state() or {}).get("game_defaults", {}))

    turn_deps: turns.TurnDependencies
    character_deps: characters.CharacterDependencies
    ruleset_gameplay_deps: ruleset_gameplay.RulesetGameplayDependencies
    scene_context_provider: Callable[..., dict[str, Any]]
    get_character_dependencies = deps.get_character_dependencies or (
        lambda: character_deps
    )
    get_turn_dependencies = deps.get_turn_dependencies or (lambda: turn_deps)
    get_ruleset_gameplay_dependencies = deps.get_ruleset_gameplay_dependencies or (
        lambda: ruleset_gameplay_deps
    )

    def _advance_adventure_world(instance: Any) -> Any:
        runtime_deps = get_adventure_runtime_dependencies()
        if runtime_deps is None:
            return None
        return adventure_runtime.advance_adventure_world(runtime_deps, instance)

    def _settle_due_character_time(instance: Any) -> Any:
        """角色侧的时间语义：时钟走过某刻时，谁该醒来。

        `advance_world_time` 结算的是世界（facts / scheduled_events / processes），
        它够不到角色 sheet；这一层补那条腿。只对 dnd2024 生效——别的 ruleset
        没有这套到期语义，硬塞会造出一个没人认领的字段。
        """

        runtime = load_runtime_for_game(instance)
        if getattr(runtime, "runtime_id", "") != "core:dnd2024":
            return None
        # 延迟导入：组装层不该因为存在 dnd2024 就把它的模块拉进每次启动路径。
        from src.engine.world_state import clock_to_minutes, world_clock
        from src.rulesets.dnd2024.resting.character_time import settle_character_time

        target = clock_to_minutes(world_clock(getattr(instance, "world_state", None)))
        return settle_character_time(instance, target)

    def _settle_due_rest_plans(instance: Any) -> Any:
        """到点的角色级休息计划：时钟跨过各自的 ends_tick 就在此刻结算。"""

        # 没有计划时不为每次时间推进去解析规则；没有模块状态容器的实例
        # （旧存档/测试替身）也按「没有计划」处理，不让时间钩子因此失败。
        try:
            open_plans = rest_plans.has_open_plans(instance)
        except ModuleStateError:
            return []
        if not open_plans:
            return []
        runtime = load_runtime_for_game(instance)
        if runtime is None:
            return []
        return rest_plans.settle_due_rest_plans(
            instance, runtime=runtime, rule=load_rule_for_game(instance),
        )

    def _after_time_step(instance: Any) -> Any:
        """时间推进之后的域侧总反应。

        顺序是刻意的：角色先落账，门禁再评估——门禁可能读「队伍是否还有意识」
        这种条件，先评估会看到一分钟前的状态。
        """

        _settle_due_character_time(instance)
        _settle_due_rest_plans(instance)
        return _advance_adventure_world(instance)

    def _plan_camp_rests(
        runtime: Any, sheets: dict[str, Any], leg: Any, operation_prefix: str,
        *, start_minute: int | None = None, instance: Any = None,
    ) -> dict[str, Any]:
        """营地走完就承载一次长休：把「营地是时间」换成「谁恢复」。

        只对 dnd2024 生效：别的 ruleset 没有「营地 = 16 小时、含 8 小时长休」
        这套数据，硬塞进去等于替它编规则。返回空计划是**答案**，不是缺省值。
        """

        if getattr(runtime, "runtime_id", "") != "core:dnd2024":
            return {"camps": [], "sheets": {}, "settled": [], "skipped": [], "events": []}
        # 延迟导入：理由同 ``_settle_due_character_time``。
        from src.rulesets.dnd2024.resting.journey_camps import plan_leg_camps

        return plan_leg_camps(
            runtime, sheets, leg, operation_prefix, start_minute=start_minute,
            instance=instance,
        )

    ai_seat_runtime = AISeatRuntime(config_state=get_config_state)
    ai_seats = AISeatService(
        AISeatDependencies(
            get_instance=lambda game_key: deps.registry.get(_parse_game_key(game_key)),
            save_instance=deps.registry.save,
            resume=lambda game_key, uid: turns.resume_after_control_change(
                get_turn_dependencies(), game_key, seat_uid=uid,
            ),
        ),
        ai_seat_runtime,
    )
    if handler is not None and deps.has_config_state:
        handler.ai_seat_runtime = ai_seat_runtime

    check_decisions = CheckDecisionService(
        CheckDecisionDependencies(
            get_instance=get_game_instance,
            save_instance=deps.registry.save,
        )
    )
    game_preferences = GamePreferenceService(
        GamePreferenceDependencies(
            get_instance=get_game_instance,
            save_instance=deps.registry.save,
            load_rule=load_rule_for_game,
            get_runtime=load_runtime_for_game,
            get_defaults=game_defaults,
        )
    )
    resource_recovery = RecoveryService(
        RecoveryDependencies(
            get_instance=get_game_instance,
            save_instance=deps.registry.save,
            load_rule=load_rule_for_game,
            advance_adventure_world=_after_time_step,
        )
    )
    run_story = RunStoryService(
        RunStoryDependencies(
            get_instance=get_game_instance,
            save_instance=deps.registry.save,
            load_rule=load_rule_for_game,
            get_runtime=load_runtime_for_game,
            get_llm=get_llm,
            register_instance=deps.registry.register,
            project_scene=lambda instance, **options: scene_context_provider(instance, **options),
            bind_carried_game=deps.bind_carried_game or (lambda _candidate: None),
            prepare_adventure_draft=deps.prepare_adventure_draft or (lambda draft: draft),
        )
    )
    if callable(getattr(handler, "set_game_defaults_provider", None)):
        handler.set_game_defaults_provider(game_defaults)

    check_modes = CheckModeService(
        CheckModeDependencies(
            get_instance=lambda key: deps.registry.get(_parse_game_key(key)),
            save_instance=deps.registry.save,
            load_rule=load_rule_for_game,
            rulesets=ruleset_registry,
        )
    )

    legacy_world_loader = getattr(handler, "_load_world_template", None)
    game_query_deps = game_queries.GameQueryDependencies(
        list_instances=deps.registry.list_all,
        get_instance=deps.registry.get,
        parse_game_key=_parse_game_key,
        load_world_template=(
            legacy_world_loader if callable(legacy_world_loader) else None
        ),
        load_rule_for_game=load_rule_for_game,
        ruleset_registry=ruleset_registry,
    )

    tactical_scene_read_deps = tactical_scene_read_service.TacticalSceneReadDependencies(
        get_instance=get_game_instance,
    )
    tactical_scene_ops_deps = tactical_scene_ops_service.TacticalSceneOpDependencies(
        get_instance=get_game_instance,
        save_instance=deps.registry.save,
    )

    def _wilderness_map(
        instance: Any, terrain: str, occurrence_id: str, locale: str,
    ) -> dict[str, Any] | None:
        return wilderness_geometry_for(
            instance, terrain, occurrence_id, locale,
            get_runtime=load_runtime_for_game,
        )

    def _encounter_request(instance: Any) -> dict[str, Any] | None:
        """The pending wilderness encounter, or ``None``.

        Read from the ruleset slot rather than through a combat view: this scene
        is what the fight starts *from*, so the fight does not exist yet.
        """

        state = ruleset_runtime.read_state(instance)
        request = state.get("encounter_request") if isinstance(state, dict) else None
        return request if isinstance(request, dict) else None

    encounter_map_deps = encounter_map_service.EncounterMapDependencies(
        get_instance=get_game_instance,
        save_instance=deps.registry.save,
        wilderness_map=_wilderness_map,
        encounter_request=_encounter_request,
    )
    foundry_import_deps = foundry_import_service.FoundryImportDependencies(
        get_instance=get_game_instance,
        save_instance=deps.registry.save,
    )

    avatar_file = deps.avatar_file or (lambda _asset_id: None)
    generated_image_file = deps.generated_image_file or (lambda _asset_id: None)
    standing_portrait_file = deps.standing_portrait_file or (lambda _asset_id: None)
    map_background_file = deps.map_background_file or (lambda _asset_id: None)

    def _save_character_card(character: Any) -> Any:
        card_deps = get_character_card_dependencies()
        if card_deps is None:
            return {"ok": False}
        result = character_cards.save_character_card(card_deps, character, from_game=True)
        if isinstance(result, dict) and result.get("ok") and result.get("created"):
            saved = result.get("card") if isinstance(result.get("card"), dict) else {}
            game_lifecycle_context.record_captured_card(str(saved.get("id") or ""))
        return result

    character_deps = characters.CharacterDependencies(
        games=characters.CharacterGameDependencies(
            get_instance=deps.registry.get,
            parse_game_key=_parse_game_key,
            save_instance=deps.registry.save,
        ),
        rules=characters.CharacterRuleDependencies(
            rules_dir=deps.rules_dir,
            load_rule_by_id=load_rule_by_id,
            load_rule_for_game=load_rule_for_game,
            ruleset_registry=ruleset_registry,
        ),
        assets=characters.CharacterAssetDependencies(
            lorebook=deps.lorebook,
            load_world_template=load_world_template,
            avatar_file=avatar_file,
            generated_image_file=generated_image_file,
            content_projection=getattr(handler, "content_projection", None),
            standing_portrait_file=standing_portrait_file,
            materialize_plugin_portrait=_plugin_portrait_materializer(deps, get_plugin_host),
        ),
        voice_profile_exists=deps.voice_profile_exists or (lambda _voice: True),
        save_character_card=_save_character_card,
        apply_economy_effects=(
            handler.commit_deferred_economy_effects
            if handler is not None
            and callable(getattr(handler, "commit_deferred_economy_effects", None))
            else None
        ),
        schedule_economy_scene_image=(
            handler.schedule_deferred_economy_scene_image
            if handler is not None
            and callable(getattr(handler, "schedule_deferred_economy_scene_image", None))
            else None
        ),
        apply_economy_memory=(
            deps.memory.apply_economy_delta if deps.memory is not None else None
        ),
        reverse_economy_memory=(
            deps.memory.reverse_economy_delta if deps.memory is not None else None
        ),
    )

    storytelling_service = storytelling.StorytellingService(
        storytelling.StorytellingDependencies(
            parse_game_key=_parse_game_key,
            get_instance=deps.registry.get,
            save_instance=deps.registry.save,
            validate_portrait=lambda portrait: characters.validate_character_portrait(
                get_character_dependencies().assets, portrait,
            ),
        )
    )

    ruleset_advancement_deps = ruleset_advancement.RulesetAdvancementDependencies(
        load_rule_by_id=load_rule_by_id,
        ruleset_registry=ruleset_registry,
    )
    live_advancement_deps = ruleset_advancement.LiveAdvancementDependencies(
        get_instance=deps.registry.get,
        parse_game_key=_parse_game_key,
        save_instance=deps.registry.save,
        load_rule_for_game=load_rule_for_game,
        ruleset_registry=ruleset_registry,
    )
    ruleset_rest_deps = ruleset_rest.RulesetRestDependencies(
        load_rule_by_id=load_rule_by_id,
        ruleset_registry=ruleset_registry,
    )
    live_ruleset_rest_deps = ruleset_rest.LiveRulesetRestDependencies(
        get_instance=deps.registry.get,
        parse_game_key=_parse_game_key,
        save_instance=deps.registry.save,
        load_rule_for_game=load_rule_for_game,
        ruleset_registry=ruleset_registry,
        advance_adventure_world=_after_time_step,
    )
    live_ruleset_ritual_deps = ruleset_ritual.LiveRulesetRitualDependencies(
        get_instance=deps.registry.get,
        parse_game_key=_parse_game_key,
        save_instance=deps.registry.save,
        load_rule_for_game=load_rule_for_game,
        ruleset_registry=ruleset_registry,
        advance_adventure_world=_after_time_step,
    )

    mem_service = memory_service.MemoryService(
        memory_service.MemoryDependencies(
            repository=deps.memory,
            parse_game_key=_parse_game_key,
            get_instance=deps.registry.get,
        )
    )
    game_logs_service = logs.GameLogService(
        logs.LogDependencies(
            registry=deps.registry,
            parse_game_key=_parse_game_key,
        )
    )
    game_packages_service = game_packages.GamePackageService(
        game_packages.GamePackageDependencies(
            parse_game_key=_parse_game_key,
            get_instance=deps.registry.get,
            state_path_for=deps.registry.save_package_state_path,
            import_save_zip=deps.registry.import_save_zip,
            resolve_scene_image_file=deps.resolve_scene_image_file or (lambda _ref: None),
            resolve_map_background_file=deps.resolve_map_background_file or (lambda _ref: None),
            save_scene_image_upload=deps.save_scene_image_upload or (lambda *_a, **_kw: {"ok": False}),
            save_map_background_upload=deps.save_map_background_upload or (lambda *_a, **_kw: {"ok": False}),
            resolve_avatar_file=avatar_file,
            save_avatar_upload=deps.save_avatar_upload,
        )
    )
    game_controls_service = game_controls.GameControlService(
        game_controls.GameControlDependencies(
            parse_game_key=_parse_game_key,
            get_instance=deps.registry.get,
            save_instance=deps.registry.save,
            load_rule=load_rule_for_game,
            resume_after_control_change=lambda game_key, seat_uid: (
                turns.resume_after_control_change(
                    get_turn_dependencies(), game_key, seat_uid=seat_uid,
                )
            ),
        )
    )
    manual_rolls_service = manual_rolls.ManualRollService(
        manual_rolls.ManualRollDependencies(
            _parse_game_key,
            deps.registry.get,
            deps.registry.save,
            load_rule_for_game,
            resolve_check=resolve_ruleset_check,
        )
    )
    profile_games = ProfileService(
        ProfileDependencies(
            get=deps.registry.get,
            register=deps.registry.register,
            save=deps.registry.save,
            roll=lambda: secrets.randbelow(6) + 1,
        )
    )
    check_reveals_service = check_reveals.CheckRevealService(
        check_reveals.CheckRevealDependencies(
            _parse_game_key, deps.registry.get, deps.registry.save,
        )
    )
    seat_tokens_service = seat_tokens.SeatTokenService(
        seat_tokens.SeatTokenDependencies(
            _parse_game_key, deps.registry.get, deps.registry.save,
        )
    )
    game_master_service = game_master.GameMasterService(
        game_master.GameMasterDependencies(
            parse_game_key=_parse_game_key,
            get_instance=deps.registry.get,
            save_instance=deps.registry.save,
            load_rule=load_rule_for_game,
            load_runtime=load_runtime_for_game,
            generate_recap=getattr(handler, "generate_story_recap", None),
            drain_economy_outbox=deps.drain_economy_outbox,
        )
    )
    game_media_service = game_media.GameMediaService(
        game_media.GameMediaDependencies(
            parse_game_key=_parse_game_key,
            get_instance=deps.registry.get,
            save_instance=deps.registry.save,
            load_world_template=(load_world_template if deps.worlds_dir else None),
            get_lore_world=(
                deps.lorebook.get_world if deps.lorebook is not None else None
            ),
            refresh_lorebook_index=(
                deps.refresh_game_lorebook_index if handler is not None else None
            ),
            resolve_rule_id=lambda instance: game_queries.projected_rule_id(
                game_query_deps, instance,
            ),
            resolve_default_scene_image=deps.resolve_default_scene_image or (lambda *_a, **_kw: ""),
            materialize_scene_image=deps.materialize_scene_image or (lambda *_a, **_kw: ""),
        )
    )

    def resolve_scene_binding(instance: Any) -> Any:
        if deps.sync_plugin_adventure_sources is not None:
            deps.sync_plugin_adventure_sources()
        runtime_deps = get_adventure_runtime_dependencies()
        if runtime_deps is None:
            return None
        return runtime_deps.resolve_binding(instance)

    def legacy_scene_context(instance: Any, *, viewer_is_gm: bool) -> dict[str, Any]:
        runtime = load_runtime_for_game(instance)
        return (
            runtime.scene_objective_context(instance, viewer_is_gm=viewer_is_gm)
            if isinstance(runtime, CurrentSceneRuntime)
            else {}
        )

    adventure_scene_context = AdventureSceneContext(
        resolve_scene_binding, legacy_projection=legacy_scene_context,
    )

    def scene_context(instance: Any, *, viewer_is_gm: bool) -> dict[str, Any]:
        from src.engine.modules import run_story as run_story_module

        if instance.adventure_binding:
            return adventure_scene_context(instance, viewer_is_gm=viewer_is_gm)
        return run_story_module.project(instance, viewer_is_gm=viewer_is_gm)

    scene_context_provider = scene_context
    if handler is not None and hasattr(handler, "set_scene_context_provider"):
        handler.set_scene_context_provider(scene_context)
    if handler is not None and hasattr(handler, "set_adventure_world_advance"):
        handler.set_adventure_world_advance(_advance_adventure_world)
    if handler is not None and hasattr(handler, "set_adventure_run_initializer"):
        handler.set_adventure_run_initializer(
            lambda instance: (
                adventure_runtime.initialize_adventure_new_run(
                    get_adventure_runtime_dependencies(), instance,
                )
                if get_adventure_runtime_dependencies() is not None
                else None
            )
        )

    def _resolve_adventure_binding(
        adventure_id: str,
        runtime: Any,
        world_id: str,
        language: str,
        source_kind: str = "",
        source_id: str = "",
        rule_id: str = "",
    ) -> Any:
        adventure_deps = get_adventure_dependencies()
        if adventure_deps is None:
            return None
        return adventures.resolve_binding_for_runtime(
            adventure_deps,
            adventure_id,
            runtime,
            world_id,
            language,
            source_kind=source_kind,
            source_id=source_id,
            rule_id=rule_id,
        )

    def _build_custom_view_records_provider() -> Callable[..., tuple[dict[str, Any], bool]]:
        from collections import OrderedDict
        from copy import deepcopy
        import threading
        from src.engine.module_state import ModuleStateError
        from src.webui import content_sources
        from src.webui.content_scope import (
            allowed_plugin_ids_for_instance,
            instance_scope_runtimes,
        )

        cache: OrderedDict[tuple[Any, ...], tuple[dict[str, Any], bool]] = OrderedDict()
        cache_lock = threading.Lock()

        def _plugin_fp(runtimes: tuple[Any, ...]) -> tuple[Any, ...]:
            entries: list[tuple[Any, ...]] = []
            for rt in runtimes:
                manifest = getattr(rt, "manifest", None) or {}
                pid = str(manifest.get("id") or "")
                ver = str(manifest.get("version") or "")
                status = str(getattr(rt, "status", "") or "")
                cfg = getattr(rt, "config", None)
                enabled = status not in {"disabled", "failed"} and not (
                    isinstance(cfg, dict) and cfg.get("enabled") is False
                )
                raw_dir = getattr(rt, "directory", None)
                dir_str = str(raw_dir) if raw_dir is not None else ""
                stats: list[tuple[str, int, int]] = []
                if enabled and raw_dir is not None:
                    root = Path(raw_dir)
                    if root.is_dir():
                        for path in sorted(root.rglob("*")):
                            if not path.is_file():
                                continue
                            try:
                                st = path.stat()
                            except OSError:
                                continue
                            stats.append((
                                path.relative_to(root).as_posix(),
                                int(st.st_mtime_ns),
                                int(st.st_size),
                            ))
                entries.append((pid, ver, dir_str, enabled, tuple(stats)))
            entries.sort(key=lambda item: (item[0], item[1], item[2]))
            return tuple(entries)

        def _provider(instance: Any = None) -> tuple[dict[str, Any], bool]:
            host = get_plugin_host()
            allowed = allowed_plugin_ids_for_instance(instance)
            if allowed is not None:
                if not allowed:
                    return {}, False
                try:
                    runtimes = instance_scope_runtimes(host, instance) or ()
                except ModuleStateError:
                    return {}, False
                scope_key: tuple[Any, ...] = ("explicit", tuple(sorted(allowed)))
            else:
                # B05: explicit-games-only candidates never feed the declarative
                # view projection consumed by existing (old) games.
                global_scope = getattr(host, "global_scope_plugins", None)
                runtimes = tuple(global_scope()) if callable(global_scope) else ()
                scope_key = ("global",)
            key = (
                scope_key,
                getattr(host, "mechanics_revision", None),
                _plugin_fp(runtimes),
                id(content_sources.composed_catalog_sources),
                id(content_sources.build_composed_dnd_sources),
            )
            with cache_lock:
                hit = cache.get(key)
                if hit is not None:
                    cache.move_to_end(key)
                    return hit
            sink: dict[str, Any] = {}
            _sources, core_composed = content_sources.composed_catalog_sources(
                runtimes, ruleset_registry=ruleset_registry, custom_records_out=sink,
            )
            if core_composed is None and not sink:
                return {}, False
            result = (deepcopy(sink), True)
            with cache_lock:
                cache[key] = result
                cache.move_to_end(key)
                while len(cache) > 16:
                    cache.popitem(last=False)
            return result

        return _provider

    _custom_view_records_provider = _build_custom_view_records_provider()

    ruleset_gameplay_deps = ruleset_gameplay.RulesetGameplayDependencies(
        custom_view_records_provider=_custom_view_records_provider,
        get_instance=deps.registry.get,
        parse_game_key=_parse_game_key,
        load_rule_for_game=load_rule_for_game,
        ruleset_registry=ruleset_registry,
        resolve_adventure_binding=_resolve_adventure_binding,
        save_instance=deps.registry.save,
        complete_adventure_node=lambda instance, node_id, recipient_uid, actor_uid, choice_id="": (
            adventure_runtime.complete_adventure_node(
                get_adventure_runtime_dependencies(),
                instance,
                node_id,
                recipient_uid=recipient_uid,
                actor_uid=actor_uid,
                choice_id=choice_id,
            )
            if get_adventure_runtime_dependencies() is not None
            else {"ok": False}
        ),
        request_adventure_choice=lambda instance, node_id, choice_id, actor_uid: (
            adventure_runtime.request_adventure_choice(
                get_adventure_runtime_dependencies(),
                instance,
                node_id,
                choice_id,
                actor_uid,
            )
            if get_adventure_runtime_dependencies() is not None
            else {"ok": False}
        ),
        apply_memory_delta=(
            deps.memory.apply_delta if deps.memory is not None else None
        ),
        resolve_llm_client=get_llm,
        seat_runtime=ai_seat_runtime if deps.has_config_state else None,
        resolve_broadcast=deps.resolve_broadcast or (lambda: None),
        advance_adventure_world=_advance_adventure_world,
        mechanics=_build_mechanics_hook_service(get_plugin_host),
        mechanics_binding=_mechanics_runtime_binding,
    )

    hosted_combat_scheduler: HostedCombatScheduler | None = None
    if (
        deps.has_config_state
        and handler is not None
        and hasattr(handler, "set_hosted_combat_resume")
    ):
        hosted_combat_scheduler = HostedCombatScheduler(
            get_instance=deps.registry.get,
            seat_for=lambda instance: ruleset_gameplay.current_hosted_seat(
                get_ruleset_gameplay_dependencies(), instance,
            ),
            resume=lambda key, uid: ruleset_gameplay.resume_authoritative_combat(
                get_ruleset_gameplay_dependencies(), key, uid,
            ),
        )
        handler.set_hosted_combat_resume(hosted_combat_scheduler.schedule)

    turn_deps = turns.TurnDependencies(
        get_instance=deps.registry.get,
        parse_game_key=_parse_game_key,
        ruleset_registry=ruleset_registry,
        load_rule_for_game=load_rule_for_game,
        prepare_round_checks_ai=getattr(handler, "prepare_round_checks_ai", None),
        prepare_round_checks=getattr(handler, "prepare_round_checks", None),
        fill_ai_player_actions=getattr(handler, "fill_ai_player_actions", None),
        exploration_intent_options=lambda instance, uid: (
            ai_exploration_options(
                get_ruleset_gameplay_dependencies(), instance, uid,
            )
        ),
        submit_exploration_intent=lambda game_key, uid, intent: (
            submit_ai_exploration_intent(
                get_ruleset_gameplay_dependencies(), game_key, uid, intent,
            )
        ),
        resume_authoritative_combat=lambda game_key, seat_uid: (
            ruleset_gameplay.resume_authoritative_combat(
                get_ruleset_gameplay_dependencies(), game_key, seat_uid,
            )
        ),
        resolve_pending_dice=deps.resolve_pending_dice,
        roll_for_game=deps.roll_for_game,
        save_instance=deps.registry.save,
        process_round=getattr(handler, "process_round", None),
        approve_gm_draft=getattr(handler, "approve_gm_draft", None),
        reject_gm_draft=getattr(handler, "reject_gm_draft", None),
        regenerate_gm_draft=getattr(handler, "regenerate_gm_draft", None),
        submit_manual_gm_turn=getattr(handler, "submit_manual_gm_turn", None),
        schedule_decision_timeouts=getattr(handler, "schedule_decision_timeouts", None),
        resolve_luck_decision=deps.resolve_luck_decision,
        decline_pending_luck=deps.decline_pending_luck,
        drain_economy_outbox=deps.drain_economy_outbox,
        economy_auto_reward_settings=deps.economy_auto_reward_settings,
        resolve_reward=deps.resolve_reward,
        settle_adventure_completion=deps.settle_adventure_completion,
        gameplay_registry=DEFAULT_GAMEPLAYS,
    )

    from src.webui import content_sources
    from src.webui.services import content_pack_lock as content_pack_lock_service
    from src.webui.services.module_composition import (
        ModuleCompositionContext, compose_materials_strict, has_l5b_composition,
        load_package_material, runtime_is_enabled,
    )

    def _l5b_composition_health_checker(
        runtimes: tuple[Any, ...], save_rt: str, default_rt: str,
    ) -> str:
        enabled_l5b = [
            rt for rt in runtimes
            if runtime_is_enabled(rt)
            and isinstance(getattr(rt, "manifest", None), dict)
            and getattr(rt, "manifest", {}).get("plugin_type") == "content-pack"
            and has_l5b_composition(getattr(rt, "manifest", {}) or {})
        ]
        if not enabled_l5b:
            return ""
        getter = getattr(ruleset_registry, "get", None)
        runtime_for = (lambda rid: getter(rid) if rid else None) if callable(getter) else (lambda _rid: None)
        context = ModuleCompositionContext(
            installed_plugins=runtimes,
            ruleset_registry=ruleset_registry,
            core_sources_provider=lambda rid: (
                content_sources.core_l5b_base_sources() if rid and rid == default_rt else (
                    hook() if callable(hook := getattr(runtime_for(rid), "core_content_sources", None)) else ()
                )
            ),
            post_validate_provider=lambda rid: (
                hook() if callable(hook := getattr(runtime_for(rid), "composed_catalog_validator", None)) else None
            ),
            default_runtime_requirement=lambda: {"id": default_rt},
        )
        materials = []
        blockers: list[str] = []
        for rt in runtimes:
            manifest = dict(getattr(rt, "manifest", {}) or {})
            if manifest.get("plugin_type") != "content-pack" or not manifest.get("id"):
                continue
            is_on = runtime_is_enabled(rt)
            if not is_on and not has_l5b_composition(manifest):
                continue
            mat = load_package_material(
                manifest, getattr(rt, "directory", None), enabled=is_on,
                default_runtime_id=default_rt, load_catalogs=is_on and bool(manifest.get("ruleset_catalogs")),
            )
            if is_on and mat.blockers:
                affects_save = (
                    mat.ruleset_runtime_id == save_rt
                    or any(
                        getattr(t, "scope", "") == "host"
                        or (getattr(t, "scope", "") == "ruleset" and getattr(t, "runtime_id", "") == save_rt)
                        for t in ([*(s.target for s in mat.declarations), *(p.target for p in mat.patches)])
                    )
                )
                if affects_save:
                    blockers.extend(mat.blockers)
            materials.append(mat)
        comp_blockers, summary = compose_materials_strict(materials, context)
        blockers.extend(comp_blockers)
        if not blockers and summary.get("ok"):
            return ""
        targets = summary.get("targets") or []
        if targets and not any(
            not row.get("ok") and (
                (row.get("target") or {}).get("scope") == "host"
                or ((row.get("target") or {}).get("scope") == "ruleset" and (row.get("target") or {}).get("runtime_id") == save_rt)
            )
            for row in targets
        ) and not any(b.startswith("ruleset_catalog_invalid:") for b in blockers):
            return ""
        return ";".join(blockers[:4]) or "composition_failed"

    content_pack_lock_service.setup_content_pack_lock(
        # B05: explicit-games-only candidates are outside the legacy stamp
        # domain; enabling them can no longer make old saves read-only.
        lambda: tuple(get_plugin_host().global_scope_plugins()) if get_plugin_host() is not None else (),
        lambda: str(default_module_runtime_requirement().get("id") or ""),
        revision_provider=lambda: getattr(get_plugin_host(), "mechanics_revision", None) if get_plugin_host() is not None else None,
        composition_health_checker=_l5b_composition_health_checker,
        # Explicit saves look up their own stamped closure across ALL installed
        # packages (so explicit_games_only candidates stay valid for them).
        get_all_runtimes=lambda: tuple(get_plugin_host().plugins.values()) if get_plugin_host() is not None else (),
    )

    def _list_map_assets(world_id: str, *, instance: Any = None) -> Any:
        host = get_plugin_host()
        if host is not None:
            assets = host.list_map_assets(world_id)
            # B05 / C06: legacy hides explicit-only packages; explicit games use closure.
            return map_assets_for_instance(assets, getattr(host, "availability_scope", None), instance)
        return {"maps": [], "locations": [], "icons": [], "scenes": []}

    map_deps = maps.MapDependencies(
        get_instance=deps.registry.get,
        parse_game_key=_parse_game_key,
        list_lore_entries=deps.lorebook.list_entries,
        list_map_assets=_list_map_assets,
        validate_background_selection=deps.validate_map_background_selection or (lambda *_a, **_kw: None),
        save_instance=deps.registry.save,
        load_world_template=load_world_template,
        map_background_file=map_background_file,
        generated_image_file=generated_image_file,
        content_projection=getattr(handler, "content_projection", None),
    )

    kp_answerer = (
        getattr(handler, "answer_kp_question", None) if handler is not None else None
    )
    kp_negotiator = (
        getattr(handler, "negotiate_kp_question", None) if handler is not None else None
    )
    kp_questions_service = kp_questions.KPQuestionService(
        kp_questions.KPQuestionDependencies(
            registry=deps.registry,
            parse_game_key=_parse_game_key,
            answer_question=kp_answerer if callable(kp_answerer) else None,
            negotiate_question=kp_negotiator if callable(kp_negotiator) else None,
        )
    )

    table_speech_service = table_speech.TableSpeechService(
        table_speech.SpeechDependencies(
            registry=deps.registry,
            parse_game_key=_parse_game_key,
        )
    )

    def _explicit_entries_for_scope(pids: set[str], runtime_id: str) -> dict[str, dict[str, str]]:
        from types import SimpleNamespace

        host = get_plugin_host()
        runtimes = tuple(getattr(host, "plugins", {}).values()) if host is not None else ()
        probe = SimpleNamespace(modules={"ruleset_runtime": {"binding": {"id": runtime_id}}})
        return content_pack_lock_service.candidate_entries(
            runtimes, probe, str(default_module_runtime_requirement().get("id") or ""), pids=pids,
        )

    explicit_preview_deps = game_preview_service.GamePreviewDependencies(
        load_rule=load_rule_by_id,
        ruleset_registry=ruleset_registry,
        resolve_adventure_binding=_resolve_adventure_binding,
        get_runtimes=lambda: tuple(getattr(get_plugin_host(), "plugins", {}).values()) if get_plugin_host() is not None else (),
        revision_provider=lambda: getattr(get_plugin_host(), "mechanics_revision", None) if get_plugin_host() is not None else None,
        mechanics_available=lambda: get_plugin_host() is not None,
        package_digest=content_pack_lock_service.package_semantic_digest,
        revision_store=SelectionRevisionStore(),
        load_world_template=load_world_template,
    )
    explicit_coordinator = module_selection_creation.ExplicitSelectionCoordinator(
        preview_dependencies=explicit_preview_deps,
        preview_fn=game_preview_service.preview_game_creation,
        entries_for_scope=_explicit_entries_for_scope,
        world_digest_of=lambda wid: game_preview_service.world_template_digest(explicit_preview_deps, wid),
        adventure_entry_of=game_preview_service.adventure_revision_entry,
    )

    def _explicit_receipt_game_exists(game_key_str: str) -> bool:
        try:
            return deps.registry.get(_parse_game_key(game_key_str)) is not None
        except Exception:
            return False

    def _list_card_ids() -> set[str]:
        card_deps = get_character_card_dependencies()
        if card_deps is None:
            return set()
        return {
            str(c.get("id") or "")
            for c in character_cards.list_character_cards(card_deps).get("cards", [])
        }

    def _delete_card(card_id: str) -> Any:
        card_deps = get_character_card_dependencies()
        if card_deps is None:
            return None
        return character_cards.delete_character_card(card_deps, card_id)

    game_lifecycle_service = game_lifecycle.GameLifecycleService(
        game_lifecycle.GameLifecycleDependencies(
            registry=deps.registry,
            handler=handler,
            rulesets=ruleset_registry,
            lorebook=deps.lorebook,
            worlds_dir=deps.worlds_dir,
            rules_dir=deps.rules_dir,
            parse_game_key=_parse_game_key,
            llm_configuration_error=llm_config_error,
            load_rule_by_id=load_rule_by_id,
            resolve_adventure_binding=_resolve_adventure_binding,
            initialize_adventure_run=lambda instance: (
                adventure_runtime.initialize_adventure_run(
                    get_adventure_runtime_dependencies(), instance,
                )
                if get_adventure_runtime_dependencies() is not None
                else None
            ),
            resolve_default_scene_image=deps.resolve_default_scene_image or (lambda *_a, **_kw: ""),
            list_default_scene_images=deps.list_default_scene_images or (lambda *_a, **_kw: []),
            materialize_scene_image=deps.materialize_scene_image or (lambda *_a, **_kw: ""),
            validate_map_background=deps.validate_map_background_selection or (lambda *_a, **_kw: None),
            create_player=deps.create_player or (lambda *_a, **_kw: {"ok": False}),
            cleanup_orphan_game_templates=deps.cleanup_orphan_game_templates or (lambda *_a, **_kw: None),
            refresh_lorebook_index=deps.refresh_game_lorebook_index or (lambda _wid: None),
            project_rule_id=lambda instance: game_queries.projected_rule_id(
                game_query_deps, instance,
            ),
            clean_public_narration=game_queries.clean_public_narration,
            get_game_defaults=game_defaults,
            ai_seat_runtime=ai_seat_runtime,
            apply_created_ai_seats=apply_created_ai_seats,
            explicit_selection=explicit_coordinator,
            explicit_creation_receipts=game_lifecycle_context.ExplicitCreationReceipts(
                game_exists=_explicit_receipt_game_exists,
            ),
            list_character_card_ids=_list_card_ids,
            delete_character_card=_delete_card,
            resume_after_creation=lambda instance: turns.resume_after_creation(
                get_turn_dependencies(), "|".join(instance.game_key),
            ),
            materialize_module_book=lambda source_kind, source_id, book_id: (
                plugins.materialize_module_book_binding(
                    deps.plugin_content_dependencies,
                    source_kind,
                    source_id,
                    book_id,
                )
                if deps.plugin_content_dependencies is not None
                else None
            ),
            load_world_template=load_world_template,
        )
    )

    plugin_host = get_plugin_host()
    if plugin_host and handler and hasattr(handler, "set_plugin_host"):
        handler.set_plugin_host(plugin_host)

    return GameDomainBundle(
        ai_seat_runtime=ai_seat_runtime,
        ai_seats=ai_seats,
        check_decisions=check_decisions,
        game_preferences=game_preferences,
        resource_recovery=resource_recovery,
        run_story=run_story,
        check_modes=check_modes,
        game_query_dependencies=game_query_deps,
        tactical_scene_read_dependencies=tactical_scene_read_deps,
        tactical_scene_ops_dependencies=tactical_scene_ops_deps,
        encounter_map_dependencies=encounter_map_deps,
        foundry_import_dependencies=foundry_import_deps,
        character_dependencies=character_deps,
        storytelling=storytelling_service,
        ruleset_advancement_dependencies=ruleset_advancement_deps,
        live_advancement_dependencies=live_advancement_deps,
        ruleset_rest_dependencies=ruleset_rest_deps,
        live_ruleset_rest_dependencies=live_ruleset_rest_deps,
        live_ruleset_ritual_dependencies=live_ruleset_ritual_deps,
        memory_service=mem_service,
        game_logs=game_logs_service,
        game_packages=game_packages_service,
        game_controls=game_controls_service,
        manual_rolls=manual_rolls_service,
        profile_games=profile_games,
        check_reveals=check_reveals_service,
        seat_tokens=seat_tokens_service,
        game_master=game_master_service,
        game_media=game_media_service,
        kp_questions=kp_questions_service,
        table_speech=table_speech_service,
        scene_context_provider=scene_context_provider,
        ruleset_gameplay_dependencies=ruleset_gameplay_deps,
        hosted_combat_scheduler=hosted_combat_scheduler,
        turn_dependencies=turn_deps,
        map_dependencies=map_deps,
        game_lifecycle=game_lifecycle_service,
        explicit_selection=explicit_coordinator,
        after_time_step=_after_time_step,
        plan_camp_rests=_plan_camp_rests,
    )
