"""Unit tests for isolated WebUI domain assembly, lifecycle hooks, and WebAPI parity."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.creator.worker_jobs import WorkerJobStore
from src.engine.game_instance import GameRegistry
from src.lorebook.store import LorebookStore
from src.memory.delta import MemoryStore
from src.rulesets.builtin import build_default_ruleset_registry
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.api import WebAPI
from src.webui.assembly.platform_domain import voice_profile_exists
from src.webui.composition import (
    AssistantAgentAssemblyDependencies,
    AssistantAgentBundle,
    ContentCreatorDomainBundle,
    ContentCreatorDomainDependencies,
    GameDomainBundle,
    GameDomainDependencies,
    PlatformDomainBundle,
    PlatformDomainDependencies,
    RuntimeComposition,
    RuntimePaths,
    assemble_assistant_agent,
    assemble_content_creator_domain,
    assemble_game_domain,
    assemble_platform_domain,
)


class _MinimalRegistryStub:
    """Minimal registry double to prove domain assembly needs no WebAPI."""

    def __init__(self, save_dir: Path) -> None:
        self.save_dir = save_dir
        self.save_dir.mkdir(parents=True, exist_ok=True)
        self._instances: dict[tuple[str, str], Any] = {}

    def get(self, key: tuple[str, str]) -> Any:
        return self._instances.get(key)

    def list_all(self) -> list[Any]:
        return list(self._instances.values())

    def save(self, _instance: Any) -> None:
        return None

    def register(self, instance: Any) -> None:
        self._instances[instance.game_key] = instance

    def save_package_state_path(self, key: tuple[str, str]) -> Path:
        return self.save_dir / f"{key[0]}_{key[1]}" / "state.json"

    def import_save_zip(self, *_args: Any, **_kwargs: Any) -> Any:
        return {"ok": False}


class _RecordingHandler:
    """Handler stub recording every composition hook wired by game_domain."""

    def __init__(self, ruleset_registry: Any = None) -> None:
        self.ruleset_registry = ruleset_registry
        self.ai_seat_runtime: Any = None
        self.game_defaults_provider: Any = None
        self.scene_context_provider: Any = None
        self.adventure_world_advance: Any = None
        self.adventure_run_initializer: Any = None
        self.hosted_combat_resume: Any = None
        self.plugin_host: Any = None
        self.image_generation_service: Any = None

    def set_game_defaults_provider(self, provider: Any) -> None:
        self.game_defaults_provider = provider

    def set_scene_context_provider(self, provider: Any) -> None:
        self.scene_context_provider = provider

    def set_adventure_world_advance(self, callback: Any) -> None:
        self.adventure_world_advance = callback

    def set_adventure_run_initializer(self, callback: Any) -> None:
        self.adventure_run_initializer = callback

    def set_hosted_combat_resume(self, callback: Any) -> None:
        self.hosted_combat_resume = callback

    def set_plugin_host(self, plugin_host: Any) -> None:
        self.plugin_host = plugin_host

    def set_image_generation_service(self, service: Any) -> None:
        self.image_generation_service = service

    def invalidate_matcher_for_world(self, _world_id: str) -> None:
        return None


def test_platform_domain_assembles_in_isolation(tmp_path: Path) -> None:
    registry = _MinimalRegistryStub(tmp_path / "saves")
    saved: list[bool] = []
    config = {"proxy_enabled": False}
    speech_stub = SimpleNamespace(
        editable_voice_profiles=lambda: [{"id": "voice_alpha"}, {"id": "voice_beta"}],
    )

    bundle = assemble_platform_domain(
        PlatformDomainDependencies(
            data_dir=tmp_path,
            registry=registry,
            config_state=lambda: config,
            save_config=lambda: saved.append(True),
            speech_service=speech_stub,
            standing_portrait_is_referenced=lambda asset_id: asset_id == "locked_asset",
        )
    )

    assert isinstance(bundle, PlatformDomainBundle)
    assert bundle.content is not None
    assert bundle.legal is not None
    assert bundle.avatars is not None
    assert bundle.standing_portraits is not None
    assert bundle.scene_images is not None
    assert bundle.map_backgrounds is not None
    assert bundle.bot_access is not None
    assert bundle.bot_extensions is not None
    assert bundle.hub_service is not None
    assert bundle.web_speech is not None
    assert bundle.web_asr is not None
    assert bundle.system is not None
    assert bundle.announcements is not None
    assert bundle.generated_images is not None
    assert voice_profile_exists(speech_stub, "voice_alpha") is True
    assert voice_profile_exists(speech_stub, "voice_missing") is False
    assert voice_profile_exists(None, "anything") is True


def test_content_creator_domain_assembles_in_isolation_and_recovers_orphan_jobs(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    rules_dir = tmp_path / "rules"
    worlds_dir = tmp_path / "worlds"
    rules_dir.mkdir()
    worlds_dir.mkdir()

    # Seed an expired running worker job before assembly to confirm startup recovery.
    pre_store = WorkerJobStore(data_dir / "creator-worker-jobs.json")
    created = pre_store.create("owner-1", "proj_1", ["validate"])
    job_id = created["job"]["id"]
    pre_store.claim("owner-1", job_id, lease_seconds=1)
    state = pre_store._load()
    state["jobs"][job_id]["lease_expires_at"] = 0.0
    pre_store._save(state)

    primary_rulesets = build_default_ruleset_registry()
    secondary_rulesets = build_default_ruleset_registry()
    handler = _RecordingHandler(ruleset_registry=secondary_rulesets)

    bundle = assemble_content_creator_domain(
        ContentCreatorDomainDependencies(
            data_dir=data_dir,
            registry=registry,
            lorebook=lorebook,
            rules_dir=rules_dir,
            worlds_dir=worlds_dir,
            ruleset_registry=primary_rulesets,
            handler=handler,
        )
    )

    assert isinstance(bundle, ContentCreatorDomainBundle)
    assert bundle.adventure_resolver is bundle.adventure_loader
    assert bundle.adventure_source_registry is bundle.adventure_resolver.registry
    assert primary_rulesets._adventure_resolver is bundle.adventure_resolver
    assert secondary_rulesets._adventure_resolver is bundle.adventure_resolver
    recovered_job = bundle.creator_worker_jobs.get("owner-1", job_id)["job"]
    assert recovered_job["status"] == "interrupted"
    assert bundle.content_text_review is not None
    assert bundle.module_resources_service is not None
    assert bundle.module_forks_service is not None
    assert bundle.content_recovery is not None
    assert bundle.metadata_recovery is not None
    assert bundle.game_lorebooks is not None
    lorebook.close()


def test_game_domain_assembles_in_isolation_and_wires_handler_hooks(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    memory = MemoryStore(data_dir / "memory.db")
    rules_dir = tmp_path / "rules"
    worlds_dir = tmp_path / "worlds"
    rules_dir.mkdir()
    worlds_dir.mkdir()

    handler = _RecordingHandler()
    plugin_host = SimpleNamespace(list_map_assets=lambda _wid: {"maps": [], "locations": [], "icons": [], "scenes": []})
    config = {"game_defaults": {}}

    bundle = assemble_game_domain(
        GameDomainDependencies(
            registry=registry,
            lorebook=lorebook,
            memory=memory,
            rules_dir=rules_dir,
            worlds_dir=worlds_dir,
            handler=handler,
            plugin_host=plugin_host,
            config_state=lambda: config,
            has_config_state=True,
        )
    )

    assert isinstance(bundle, GameDomainBundle)
    assert handler.ai_seat_runtime is bundle.ai_seat_runtime
    assert callable(handler.game_defaults_provider)
    assert handler.scene_context_provider is bundle.scene_context_provider
    assert callable(handler.adventure_world_advance)
    assert callable(handler.adventure_run_initializer)
    assert bundle.hosted_combat_scheduler is not None
    assert handler.hosted_combat_resume == bundle.hosted_combat_scheduler.schedule
    assert handler.plugin_host is plugin_host
    assert bundle.game_lifecycle is not None
    assert bundle.turn_dependencies is not None
    assert bundle.game_query_dependencies is not None
    assert bundle.tactical_scene_read_dependencies is not None
    assert bundle.tactical_scene_ops_dependencies is not None
    assert bundle.manual_rolls is not None
    assert callable(bundle.after_time_step)
    assert callable(bundle.plan_camp_rests)

    asyncio.run(bundle.hosted_combat_scheduler.close())
    lorebook.close()
    memory.close()


class _StableClockInstance:
    """只带 ``after_time_step`` 要读的那几个字段的实例替身。"""

    def __init__(self, wakes_at: int) -> None:
        sheet = {
            "ruleset_character": {
                "resources": {"hp": 0, "max_hp": 10},
                "conditions": {
                    "unconscious": {"source": "zero_hp"},
                    "stable": {
                        "duration": "until_healed", "wake_roll": 2, "wakes_at": wakes_at,
                    },
                },
            },
            "ruleset_revision": 0,
        }
        self.players: dict[str, Any] = {
            "gm": {"character_name": "Arden", "character_sheet": sheet},
        }
        self.world_state = {
            "schema_version": 2,
            "revision": 0,
            "clock": {"day": 1, "minute": wakes_at},
        }

    def get_character_sheet(self, uid: str) -> dict[str, Any]:
        return self.players[uid]["character_sheet"]

    def put_player(self, uid: str, player: dict[str, Any]) -> None:
        self.players[uid] = player


def test_game_domain_time_hooks_wire_dnd2024_only(tmp_path: Path) -> None:
    """装配层把角色侧时间与营地长休接到 bundle 上，且只对 dnd2024 生效。"""

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    memory = MemoryStore(data_dir / "memory.db")
    rules_dir = tmp_path / "rules"
    worlds_dir = tmp_path / "worlds"
    rules_dir.mkdir()
    worlds_dir.mkdir()

    active_runtime: list[Any] = [Dnd2024Runtime()]
    bundle = assemble_game_domain(
        GameDomainDependencies(
            registry=registry,
            lorebook=lorebook,
            memory=memory,
            rules_dir=rules_dir,
            worlds_dir=worlds_dir,
            handler=_RecordingHandler(),
            plugin_host=SimpleNamespace(
                list_map_assets=lambda _wid: {"maps": [], "locations": [], "icons": [], "scenes": []},
            ),
            config_state=lambda: {"game_defaults": {}},
            has_config_state=True,
            load_runtime_for_game=lambda _instance: active_runtime[0],
        )
    )

    settled = _StableClockInstance(120)
    bundle.after_time_step(settled)
    after = settled.get_character_sheet("gm")
    assert after["ruleset_character"]["resources"]["hp"] == 1
    assert after["ruleset_character"]["conditions"] == {}
    assert after["ruleset_operation_log"][0]["operation_id"] == "stable_wake:gm:120"

    active_runtime[0] = SimpleNamespace(runtime_id="core:other")
    untouched = _StableClockInstance(120)
    bundle.after_time_step(untouched)
    assert untouched.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"] == 0
    assert "stable" in untouched.get_character_sheet("gm")["ruleset_character"]["conditions"]

    leg = {"camps": [[0, 960]], "minutes": 960}
    plan = bundle.plan_camp_rests(
        Dnd2024Runtime(), {"gm": {}}, leg, "travel-camp:test",
    )
    assert plan["camps"] == [{"index": 0, "start": 0, "end": 960, "completed": True}]
    assert plan["skipped"] == [{"uid": "gm", "camp": 0, "reason": "unbound"}]
    assert bundle.plan_camp_rests(
        SimpleNamespace(runtime_id="core:other"), {"gm": {}}, leg, "travel-camp:test",
    ) == {"camps": [], "sheets": {}, "settled": [], "skipped": [], "events": []}

    asyncio.run(bundle.hosted_combat_scheduler.close())
    lorebook.close()
    memory.close()


def test_assistant_agent_assembles_in_isolation(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    lorebook = LorebookStore(data_dir / "lorebook.db")
    noop = lambda *_args, **_kwargs: {"ok": True}
    stub_service = SimpleNamespace(
        write_entries=noop,
        write_book_visibility=noop,
        preview_book_visibility=noop,
        read_book_visibility_receipt=noop,
        write_world=noop,
        write_card=noop,
    )

    bundle = assemble_assistant_agent(
        AssistantAgentAssemblyDependencies(
            data_dir=data_dir,
            lorebook=lorebook,
            save_instance=lambda _inst: None,
            get_llm_client=lambda: None,
            llm_configuration_error=lambda _lang="zh-CN": None,
            get_game_instance=lambda _key: None,
            game_detail=noop,
            create_game=noop,
            set_player_control=noop,
            submit_action=noop,
            generate_text=noop,
            review_content_text=noop,
            commit_content_text=noop,
            generate_rule=noop,
            generate_generated_image=noop,
            list_worlds=noop,
            list_world_templates=noop,
            clone_world_from_template=noop,
            update_world=noop,
            list_lorebooks=noop,
            list_lorebook_bindings=noop,
            create_lorebook=noop,
            update_lorebook=noop,
            export_lorebook=noop,
            preview_lorebook_import=noop,
            commit_lorebook_plan=noop,
            list_lorebook_entries=noop,
            save_lorebook_entry=noop,
            list_adventures=noop,
            copy_adventure=noop,
            adventure_detail=noop,
            list_character_cards=noop,
            update_character_card=noop,
            list_rules=noop,
            get_rule_template=noop,
            list_games=noop,
            list_plugins=noop,
            list_plugin_tools=lambda: {"tools": []},
            invoke_plugin_tool=noop,
            update_plugin_config=noop,
            creator_projects=SimpleNamespace(),
            creator_worker_jobs=SimpleNamespace(),
            run_creator_worker=noop,
            build_creator_project=noop,
            content_recovery=stub_service,
            metadata_recovery=stub_service,
            game_lorebooks=SimpleNamespace(),
            world_snapshot=lambda _id: {"fields": {}},
            card_snapshot=lambda _id: {"fields": {}},
            game_adventure_projection=noop,
            ruleset_submit_intent=noop,
            run_story=SimpleNamespace(),
            resource_recovery=SimpleNamespace(),
            ruleset_rest_submit_live=noop,
            ruleset_rest_decide=noop,
            game_preferences=noop,
            update_game_preferences=noop,
            ruleset_available_actions=noop,
            create_manual_roll_request=noop,
            ruleset_check_options=lambda _inst, _uid: None,
            tactical_scene_read=noop,
            tactical_scene_apply=noop,
            foundry_import_preview=noop,
            foundry_import_commit=noop,
            ruleset_condition_catalog=lambda _inst: [],
            agent_ruleset_runtime_ids=lambda: ("core:dnd2024",),
            ruleset_agent_tools=lambda _deps, _rid: (),
            visible_ruleset_domains=lambda _owner, _ctx: frozenset(),
        )
    )

    assert isinstance(bundle, AssistantAgentBundle)
    assert "plugins" in bundle.application_actions._sources
    assert bundle.ruleset_agent_sources == {"ruleset_core_dnd2024": "core:dnd2024"}
    assert bundle.ruleset_agent_domains == {"core:dnd2024": "ruleset-core-dnd2024"}
    asyncio.run(bundle.assistant_agent.close())
    lorebook.close()


def test_webapi_domain_parity_and_reload_shutdown_wiring(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    rules_dir = tmp_path / "rules"
    worlds_dir = tmp_path / "worlds"
    adventures_dir = tmp_path / "adventures"
    for directory in (data_dir, rules_dir, worlds_dir, adventures_dir):
        directory.mkdir(parents=True, exist_ok=True)

    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    memory = MemoryStore(data_dir / "memory.db")
    shared_rulesets = build_default_ruleset_registry()
    handler = _RecordingHandler(ruleset_registry=shared_rulesets)
    config_state: dict[str, Any] = {"model": "demo-model", "game_defaults": {}}

    composition = RuntimeComposition(
        paths=RuntimePaths(
            data_dir=data_dir,
            prompts_dir=tmp_path / "prompts",
            rules_dir=rules_dir,
            worlds_dir=worlds_dir,
            adventures_dir=adventures_dir,
        ),
        state=config_state,
        save_config=lambda: None,
    )
    subsystems = SimpleNamespace(
        registry=registry,
        lorebook_store=lorebook,
        memory_store=memory,
        handler=handler,
        llm_client=None,
        ruleset_registry=shared_rulesets,
    )

    api_old = composition.make_api(subsystems, config=config_state)
    assert isinstance(api_old, WebAPI)
    assert api_old._content is api_old._platform_domain.content
    assert api_old._web_speech is api_old._platform_domain.web_speech
    assert api_old._creator_projects is api_old._content_creator_domain.creator_projects
    assert api_old._adventure_resolver is api_old._content_creator_domain.adventure_resolver
    assert api_old._game_lifecycle is api_old._game_domain.game_lifecycle
    assert api_old._turn_dependencies is api_old._game_domain.turn_dependencies
    travel_deps = api_old._travel_dependencies
    assert travel_deps.after_time_step is api_old._game_domain.after_time_step
    assert travel_deps.plan_camp_rests is api_old._game_domain.plan_camp_rests

    # Runtime activation wires imagegen into handler.
    RuntimeComposition.activate_api_runtime(subsystems, api_old)
    assert handler.image_generation_service is api_old._imagegen

    # Connection pool attach / detach.
    pool = SimpleNamespace(broadcast=lambda *_a, **_kw: None)
    api_old.attach_connection_pool(pool)
    assert api_old._write_broadcast(None) is pool.broadcast
    api_old.attach_connection_pool(None)
    assert api_old._write_broadcast(None) is None

    # Package hooks + reload ownership transfer + shutdown cleanup.
    hook_calls: dict[str, Any] = {}
    closed_sources: list[str] = []

    class _FakePluginHost:
        plugins: dict[str, Any] = {}
        mirrors = None

        def set_package_hooks(self, *, package_validator: Any, content_module_guard: Any) -> None:
            hook_calls["validator"] = package_validator
            hook_calls["guard"] = content_module_guard

    api_old.attach_package_hooks(_FakePluginHost())
    assert hook_calls["validator"] == api_old.validate_module_package
    assert hook_calls["guard"] == api_old.guard_module_mutation

    fake_source = SimpleNamespace(close=lambda: closed_sources.append("closed"))
    api_old._plugin_ruleset_runtime_source = fake_source
    api_new = composition.make_api(subsystems, config=config_state)
    api_new.adopt_plugin_ruleset_runtime_source(api_old)
    assert api_old._plugin_ruleset_runtime_source is None
    assert api_new._plugin_ruleset_runtime_source is fake_source

    # Closing old API after adoption must not close the adopted source.
    api_old.close_plugin_ruleset_runtime_source()
    assert closed_sources == []

    # Closing new API closes the adopted source and async shutdown hooks succeed.
    api_new.close_plugin_ruleset_runtime_source()
    assert closed_sources == ["closed"]
    asyncio.run(api_new.close_assistant_agent())
    asyncio.run(api_new.close_hosted_combat())
    asyncio.run(api_old.close_assistant_agent())
    asyncio.run(api_old.close_hosted_combat())

    lorebook.close()
    memory.close()
