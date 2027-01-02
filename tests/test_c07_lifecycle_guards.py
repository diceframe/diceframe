"""C07 lifecycle guards: non-adventure saves must still protect their content packs.

All fixtures are synthetic (temporary PluginHost, AdventureSourceRegistry,
GameRegistry, and GameInstance objects). No real user saves are read or written.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.adventures.registry import AdventureSourceRegistry
from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.engine.modules import module_selection as sel_mod
from src.engine import persistence
from src.plugin_host.host import PluginHost
from src.webui.services import content_pack_lock as lock_svc
from src.webui.services.modules import (
    ModuleDependencies,
    ModuleInUse,
    assert_module_action_allowed,
    module_action_guard,
    module_bound_rows,
    module_usages,
)

RT_ID = "core:dnd2024"
EXT_PACK_ID = "harbor-backgrounds"
BASE_PACK_ID = "core-base-pack"


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_content_pack(
    plugins_root: Path,
    pack_id: str,
    *,
    version: str = "1.0.0",
    background_id: str = "harbor_hero",
) -> Path:
    pack_dir = plugins_root / pack_id
    catalog_dir = pack_dir / "packs" / "dnd2024"
    catalog_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": pack_id,
        "name": pack_id,
        "version": version,
        "plugin_type": "content-pack",
        "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
        "ruleset_catalogs": ["packs/dnd2024"],
        "contributes": {},
    }
    (pack_dir / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (pack_dir / "config.schema.json").write_text(
        json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": True}}}),
        encoding="utf-8",
    )
    (catalog_dir / "backgrounds.json").write_text(
        json.dumps([{
            "background_id": background_id,
            "name": background_id,
            "ability_scores": ["str", "dex", "con"],
            "feat_ref": "core:srd|feat|alert",
            "skill_proficiencies": ["athletics", "perception"],
            "tool_proficiency": "navigators_tools",
            "starting_equipment": {"items": [], "gold": 50},
        }]),
        encoding="utf-8",
    )
    return pack_dir


def _build_env(tmp_path: Path) -> tuple[PluginHost, AdventureSourceRegistry, GameRegistry]:
    plugins_root = tmp_path / "plugins"
    data_dir = tmp_path / "data"
    _write_content_pack(plugins_root, EXT_PACK_ID, version="1.0.0", background_id="harbor_hero")
    _write_content_pack(plugins_root, BASE_PACK_ID, version="1.0.0", background_id="folk_base")

    host = PluginHost(plugins_root, data_dir)
    host.discover()
    for pid in (EXT_PACK_ID, BASE_PACK_ID):
        rt = host.plugins[pid]
        rt.status = "enabled"
        rt.config["enabled"] = True

    adv_registry = AdventureSourceRegistry.from_directories(None, None)
    game_registry = GameRegistry(save_dir=tmp_path / "saves")
    return host, adv_registry, game_registry


def _make_explicit_game(
    host: PluginHost,
    game_key: tuple[str, str, str],
    *,
    selected_packs: tuple[str, ...],
    background_ref: str,
) -> GameInstance:
    inst = GameInstance(game_key=game_key)
    inst.world_id = "greymoor"
    inst.modules["ruleset_runtime"]["binding"] = {
        "id": RT_ID, "version": 1, "content_version": "1", "state_schema_version": 1,
    }
    packages = {
        pid: {
            "version": str(host.plugins[pid].manifest["version"]),
            "digest": lock_svc.package_semantic_digest(host.plugins[pid]),
        }
        for pid in sorted(selected_packs)
    }
    pair = sel_mod.build_explicit_slots(
        runtime_id=RT_ID,
        requested=list(selected_packs),
        closure=[{"id": pid, "reason": "requested"} for pid in sorted(selected_packs)],
        packages=packages,
    )
    sel_mod.install_explicit_slots(inst, deepcopy(pair))
    inst.players["p1"] = {
        "character_sheet": {
            "name": "Hero",
            "background_ref": background_ref,
        },
    }
    return inst


def _deps(
    host: PluginHost,
    adv_registry: AdventureSourceRegistry,
    game_registry: GameRegistry,
) -> ModuleDependencies:
    return ModuleDependencies(
        plugin_host=host,
        adventure_registry=adv_registry,
        list_instances=game_registry.list_all,
        list_save_metadata=lambda: persistence.scan_save_metadata(game_registry),
    )


def _snapshot_tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.mark.asyncio
async def test_t1a_in_memory_non_adventure_selection_blocks_pack_mutation(tmp_path: Path) -> None:
    """Room A selects pack P (background only, no adventure); room B does not."""
    host, adv_registry, game_registry = _build_env(tmp_path)
    game_a = _make_explicit_game(
        host, ("web", "room-a", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    game_b = _make_explicit_game(
        host, ("web", "room-b", "bot"),
        selected_packs=(BASE_PACK_ID,),
        background_ref=f"module:{BASE_PACK_ID}|background|folk_base",
    )
    game_registry.register(game_a)
    game_registry.register(game_b)
    await game_registry.save(game_a)
    await game_registry.save(game_b)

    pack_before = _snapshot_tree(tmp_path / "plugins" / EXT_PACK_ID)
    saves_before = _snapshot_tree(tmp_path / "saves")
    deps = _deps(host, adv_registry, game_registry)

    rows = module_bound_rows(deps, EXT_PACK_ID)
    assert [row["game_key"] for row in rows] == ["web|room-a|bot"]

    usages = module_usages(deps, EXT_PACK_ID)
    assert usages["ok"] is True
    assert usages["total_games"] == 1
    assert [g["game_key"] for g in usages["non_adventure_games"]] == ["web|room-a|bot"]

    guard = module_action_guard(deps, EXT_PACK_ID)
    assert guard["actions"]["update"]["allowed"] is False
    assert guard["actions"]["uninstall"]["allowed"] is False
    assert [g["game_key"] for g in guard["bound_games"]] == ["web|room-a|bot"]

    for action in ("update", "uninstall", "disable", "overwrite"):
        with pytest.raises(ModuleInUse) as excinfo:
            assert_module_action_allowed(deps, EXT_PACK_ID, action)
        assert [g["game_key"] for g in excinfo.value.games] == ["web|room-a|bot"]

    assert _snapshot_tree(tmp_path / "plugins" / EXT_PACK_ID) == pack_before
    assert _snapshot_tree(tmp_path / "saves") == saves_before


@pytest.mark.asyncio
async def test_t1b_unloaded_persisted_non_adventure_save_still_blocks_mutation(tmp_path: Path) -> None:
    """After unloading A from memory, disk metadata must still identify A and block P."""
    host, adv_registry, game_registry = _build_env(tmp_path)
    game_a = _make_explicit_game(
        host, ("web", "room-a", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    game_b = _make_explicit_game(
        host, ("web", "room-b", "bot"),
        selected_packs=(BASE_PACK_ID,),
        background_ref=f"module:{BASE_PACK_ID}|background|folk_base",
    )
    game_registry.register(game_a)
    game_registry.register(game_b)
    await game_registry.save(game_a)
    await game_registry.save(game_b)

    # Unload A from memory; only persisted state.json remains.
    game_registry.remove(game_a.game_key)
    deps = _deps(host, adv_registry, game_registry)

    rows = module_bound_rows(deps, EXT_PACK_ID)
    assert [row["game_key"] for row in rows] == ["web|room-a|bot"]

    usages = module_usages(deps, EXT_PACK_ID)
    assert usages["total_games"] == 1
    assert [g["game_key"] for g in usages["non_adventure_games"]] == ["web|room-a|bot"]

    with pytest.raises(ModuleInUse) as excinfo:
        assert_module_action_allowed(deps, EXT_PACK_ID, "uninstall")
    assert [g["game_key"] for g in excinfo.value.games] == ["web|room-a|bot"]


@pytest.mark.asyncio
async def test_t1c_unselected_room_b_does_not_falsely_block_pack(tmp_path: Path) -> None:
    """When only room B exists (did not select P), P has zero usages and mutation is allowed."""
    host, adv_registry, game_registry = _build_env(tmp_path)
    game_b = _make_explicit_game(
        host, ("web", "room-b", "bot"),
        selected_packs=(BASE_PACK_ID,),
        background_ref=f"module:{BASE_PACK_ID}|background|folk_base",
    )
    game_registry.register(game_b)
    await game_registry.save(game_b)
    deps = _deps(host, adv_registry, game_registry)

    assert module_bound_rows(deps, EXT_PACK_ID) == []
    usages = module_usages(deps, EXT_PACK_ID)
    assert usages["total_games"] == 0
    assert usages.get("non_adventure_games", []) == []
    assert_module_action_allowed(deps, EXT_PACK_ID, "update")
    assert_module_action_allowed(deps, EXT_PACK_ID, "uninstall")


@pytest.mark.asyncio
async def test_t2_paused_ended_corrupt_and_unknown_schema_saves_classified(tmp_path: Path) -> None:
    """Paused/ended saves are exact hits; corrupt/unknown schema are conservative."""
    from src.engine.game_state import GameState

    host, adv_registry, game_registry = _build_env(tmp_path)
    paused = _make_explicit_game(
        host, ("web", "room-paused", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    paused.state = GameState.PAUSED
    ended = _make_explicit_game(
        host, ("web", "room-ended", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    ended.state = GameState.ENDED
    game_registry.register(paused)
    game_registry.register(ended)
    await game_registry.save(paused)
    await game_registry.save(ended)
    # Remove from memory so scan_save_metadata must handle both.
    game_registry.remove(paused.game_key)
    game_registry.remove(ended.game_key)

    # Create a corrupt save directory.
    corrupt_dir = tmp_path / "saves" / "web#room-corrupt#bot"
    corrupt_dir.mkdir(parents=True)
    (corrupt_dir / "state.json").write_text("{not-json", encoding="utf-8")

    # Create an unknown future schema save directory.
    future_dir = tmp_path / "saves" / "web#room-future#bot"
    future_dir.mkdir(parents=True)
    (future_dir / "state.json").write_text(
        json.dumps({"instance_schema_version": 999, "run_id": "run_future", "state": "paused"}),
        encoding="utf-8",
    )

    deps = _deps(host, adv_registry, game_registry)
    usages = module_usages(deps, EXT_PACK_ID)
    assert sorted(g["game_key"] for g in usages["non_adventure_games"]) == [
        "web|room-ended|bot",
        "web|room-paused|bot",
    ]
    assert usages["total_games"] == 2
    conservative = {g["game_key"]: g for g in usages["conservative_games"]}
    assert "web|room-corrupt|bot" in conservative
    assert conservative["web|room-corrupt|bot"]["reason"] in {"state_json_unreadable", "metadata_unreadable"}
    assert "state_json_unreadable" in conservative["web|room-corrupt|bot"]["protection_reasons"]
    assert "web|room-future|bot" in conservative
    assert conservative["web|room-future|bot"]["reason"] == "unknown_schema"

    # Guard blocks P and includes both exact and conservative saves.
    with pytest.raises(ModuleInUse) as excinfo:
        assert_module_action_allowed(deps, EXT_PACK_ID, "uninstall")
    blocked_keys = {g["game_key"] for g in excinfo.value.games}
    assert blocked_keys == {
        "web|room-corrupt|bot",
        "web|room-ended|bot",
        "web|room-future|bot",
        "web|room-paused|bot",
    }

    # Single scan invariant: guard calls list_save_metadata once.
    calls = 0
    real_scanner = deps.list_save_metadata

    def counting_scanner():
        nonlocal calls
        calls += 1
        return real_scanner()

    counting_deps = ModuleDependencies(
        plugin_host=host,
        adventure_registry=adv_registry,
        list_instances=game_registry.list_all,
        list_save_metadata=counting_scanner,
    )
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(counting_deps, EXT_PACK_ID, "update")
    assert calls == 1


@pytest.mark.asyncio
async def test_t3_emergency_revoke_allowed_while_missing_pack_stays_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emergency revoke can disable/stop a bound pack; game A stays locked & unrestampable."""
    from src.engine.modules import content_pack_lock as lock_mod

    host, adv_registry, game_registry = _build_env(tmp_path)
    game_a = _make_explicit_game(
        host, ("web", "room-a", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    game_registry.register(game_a)
    await game_registry.save(game_a)
    deps = _deps(host, adv_registry, game_registry)

    # Normal disable is blocked; destructive actions reject emergency_revoke too.
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(deps, EXT_PACK_ID, "disable")
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(deps, EXT_PACK_ID, "uninstall", emergency_revoke=True)
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(deps, EXT_PACK_ID, "update", emergency_revoke=True)
    with pytest.raises(ModuleInUse):
        assert_module_action_allowed(deps, EXT_PACK_ID, "overwrite", emergency_revoke=True)

    # Emergency revoke IS allowed for disable and stop.
    assert_module_action_allowed(deps, EXT_PACK_ID, "disable", emergency_revoke=True)
    assert_module_action_allowed(deps, EXT_PACK_ID, "stop", emergency_revoke=True)

    # Wire lock service and actually disable EXT_PACK_ID.
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )
    host.plugins[EXT_PACK_ID].config["enabled"] = False
    host.plugins[EXT_PACK_ID].status = "disabled"

    status = lock_mod.evaluate(game_a)
    assert status["locked"] is True
    assert any(d["id"] == EXT_PACK_ID and d["change"] == "not_enabled" for d in status["diffs"])

    preview = lock_svc.repair_preview(game_a)
    assert preview["restamp_allowed"] is False
    assert preview["missing_ids"] == [EXT_PACK_ID]
    assert preview["recovery_hint_code"] == "restore_missing_packs"

    # Attempting restamp cannot erase the missing reference.
    saved_calls = 0

    async def fake_save(_inst: GameInstance) -> None:
        nonlocal saved_calls
        saved_calls += 1

    code, payload = await lock_svc.restamp_game_lock(game_a, fake_save, status["stamp_fingerprint"])
    assert code == 409
    assert payload["ok"] is False
    assert saved_calls == 0
    assert EXT_PACK_ID in game_a.modules["module_selection"]["package_ids"]


@pytest.mark.asyncio
async def test_t4_restore_original_unrelated_pack_and_locale_stability(
    tmp_path: Path,
) -> None:
    """Restoring P unlocks A; adding unrelated Q or switching locale does not drift A or B."""
    from src.engine.modules import content_pack_lock as lock_mod

    host, adv_registry, game_registry = _build_env(tmp_path)
    game_a = _make_explicit_game(
        host, ("web", "room-a", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    game_b = _make_explicit_game(
        host, ("web", "room-b", "bot"),
        selected_packs=(BASE_PACK_ID,),
        background_ref=f"module:{BASE_PACK_ID}|background|folk_base",
    )
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )

    # Remove then restore EXT_PACK_ID.
    host.plugins[EXT_PACK_ID].config["enabled"] = False
    assert lock_mod.evaluate(game_a)["locked"] is True
    assert lock_mod.evaluate(game_b)["locked"] is False

    host.plugins[EXT_PACK_ID].config["enabled"] = True
    assert lock_mod.evaluate(game_a)["locked"] is False

    # Add an unrelated explicit-only pack Q (re-enable existing packs after discover).
    _write_content_pack(tmp_path / "plugins", "unrelated-q", version="1.0.0", background_id="q_bg")
    host.discover()
    for pid in (BASE_PACK_ID, EXT_PACK_ID, "unrelated-q"):
        host.plugins[pid].status = "enabled"
        host.plugins[pid].config["enabled"] = True
    host.set_availability_scope("unrelated-q", "explicit_games_only")
    assert lock_mod.evaluate(game_a)["locked"] is False
    assert lock_mod.evaluate(game_b)["locked"] is False

    # Language switch does not change impact fingerprint or lock fingerprint.
    deps = _deps(host, adv_registry, game_registry)
    game_registry.register(game_a)
    game_registry.register(game_b)
    await game_registry.save(game_a)
    await game_registry.save(game_b)
    fp_zh = module_usages(deps, EXT_PACK_ID)["impact_fingerprint"]
    game_a.language = "en"
    fp_en = module_usages(deps, EXT_PACK_ID)["impact_fingerprint"]
    assert fp_zh == fp_en


@pytest.mark.asyncio
async def test_t5_stale_impact_fingerprint_blocks_toctou_commit(tmp_path: Path) -> None:
    """Preview sees zero usages, then room A adopts P before commit -> ModuleImpactStale."""
    from src.webui.services.modules import ModuleImpactStale, module_impact_preview

    host, adv_registry, game_registry = _build_env(tmp_path)
    deps = _deps(host, adv_registry, game_registry)
    preview = module_impact_preview(deps, EXT_PACK_ID, action="uninstall")
    assert preview["ok"] is True
    assert preview["allowed"] is True
    stale_fp = preview["impact_fingerprint"]

    # Another room starts using EXT_PACK_ID between preview and commit.
    game_a = _make_explicit_game(
        host, ("web", "room-a", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    game_registry.register(game_a)
    await game_registry.save(game_a)

    with pytest.raises(ModuleImpactStale) as excinfo:
        assert_module_action_allowed(
            deps, EXT_PACK_ID, "uninstall", expected_impact_fingerprint=stale_fp,
        )
    assert excinfo.value.expected_fingerprint == stale_fp
    assert excinfo.value.actual_fingerprint != stale_fp
    assert [g["game_key"] for g in excinfo.value.games] == ["web|room-a|bot"]


@pytest.mark.asyncio
async def test_t6_explicit_games_only_pack_restampable_and_four_save_shapes(
    tmp_path: Path,
) -> None:
    """Cover Bug 2 (explicit_games_only restamp) and four distinct save shapes."""
    from src.engine.modules import content_pack_lock as lock_mod

    host, adv_registry, game_registry = _build_env(tmp_path)
    host.set_availability_scope(EXT_PACK_ID, "explicit_games_only")
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )

    # Shape 1: legacy save without selection record or lock.
    legacy = GameInstance(game_key=("web", "legacy", "bot"))
    assert lock_mod.evaluate(legacy)["stamped"] is False
    assert lock_mod.evaluate(legacy)["locked"] is False
    assert lock_svc.repair_preview(legacy)["mode"] == "legacy"

    # Shape 2: valid explicit selection with zero extra user roots (only base pack).
    explicit_empty = _make_explicit_game(
        host, ("web", "exp-empty", "bot"),
        selected_packs=(BASE_PACK_ID,),
        background_ref=f"module:{BASE_PACK_ID}|background|folk_base",
    )
    explicit_empty.modules["module_selection"]["requested"] = []
    rec = explicit_empty.modules["module_selection"]
    rec["record_digest"] = sel_mod.record_digest_of(rec)
    explicit_empty.modules["content_pack_lock"]["selection_digest"] = rec["record_digest"]
    assert lock_mod.evaluate(explicit_empty)["locked"] is False
    assert lock_mod.evaluate(explicit_empty)["module_selection"]["mode"] == "explicit"

    # Shape 3: corrupt / half-written explicit save.
    corrupt = _make_explicit_game(
        host, ("web", "corrupt", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    corrupt.modules["module_selection"].pop("closure")
    corrupt_eval = lock_mod.evaluate(corrupt)
    assert corrupt_eval["locked"] is True
    assert corrupt_eval["module_selection"]["mode"] == "protected_invalid"
    assert lock_svc.repair_preview(corrupt)["restamp_allowed"] is False

    # Shape 4: unknown selection schema version.
    unknown_ver = _make_explicit_game(
        host, ("web", "unknown-ver", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    unknown_ver.modules["module_selection"]["schema_version"] = 99
    unknown_eval = lock_mod.evaluate(unknown_ver)
    assert unknown_eval["locked"] is True
    assert lock_svc.repair_preview(unknown_ver)["recovery_hint_code"] == "upgrade_required"
    assert lock_svc.repair_preview(unknown_ver)["restamp_allowed"] is False

    # Bug 2 regression: explicit_games_only pack updated -> GM CAN restamp it.
    explicit_only_game = _make_explicit_game(
        host, ("web", "exp-only", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    manifest_path = tmp_path / "plugins" / EXT_PACK_ID / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["version"] = "1.1.0"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    host.discover()
    host.plugins[EXT_PACK_ID].status = "enabled"
    host.plugins[EXT_PACK_ID].config["enabled"] = True
    host.plugins[BASE_PACK_ID].status = "enabled"
    host.plugins[BASE_PACK_ID].config["enabled"] = True
    host.set_availability_scope(EXT_PACK_ID, "explicit_games_only")
    lock_svc.clear_digest_cache()

    eval_before = lock_mod.evaluate(explicit_only_game)
    assert eval_before["locked"] is True
    assert lock_svc.repair_preview(explicit_only_game)["restamp_allowed"] is True

    saved = False

    async def fake_save(_inst: GameInstance) -> None:
        nonlocal saved
        saved = True

    code, res = await lock_svc.restamp_game_lock(
        explicit_only_game, fake_save, eval_before["stamp_fingerprint"],
    )
    assert code == 200
    assert res["ok"] is True
    assert saved is True
    assert lock_mod.evaluate(explicit_only_game)["locked"] is False


@pytest.mark.asyncio
async def test_t7_read_only_payload_and_routes_expose_c07_contracts(tmp_path: Path) -> None:
    """read_only_payload carries module_selection; HTTP routes return 409 stale / impact."""
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from src.webui.routes.modules import register_modules
    from src.webui.routes.plugins import register_plugins
    from src.webui.run_write_admission import read_only_payload
    from src.webui.services.modules import ModuleImpactStale

    host, adv_registry, game_registry = _build_env(tmp_path)
    corrupt = _make_explicit_game(
        host, ("web", "corrupt", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    corrupt.modules["module_selection"].pop("closure")
    payload = read_only_payload(corrupt)
    assert payload["error_code"] == "RUN_READ_ONLY"
    assert payload["content_pack_lock"]["module_selection"]["mode"] == "protected_invalid"

    class FakeAPI:
        def module_impact_preview(self, module_id: str, *, action: str = "update") -> dict[str, Any]:
            return {
                "ok": True,
                "module_id": module_id,
                "action": action,
                "allowed": False,
                "impact_fingerprint": "sha256:abc",
                "exact_games": [{"game_key": "web|room-a|bot"}],
                "conservative_games": [],
            }

        async def update_marketplace_plugin(
            self, plugin_id: str, *, expected_impact_fingerprint: str = "",
        ) -> dict[str, Any]:
            raise ModuleImpactStale(plugin_id, "update", expected_impact_fingerprint, "sha256:new", [])

        async def update_plugin_config(
            self, plugin_id: str, changes: dict[str, Any], *, emergency_revoke: bool = False,
        ) -> dict[str, Any]:
            return {"ok": True, "id": plugin_id, "emergency_revoked": emergency_revoke}

    app = web.Application()
    app["api"] = FakeAPI()
    register_modules(app)
    register_plugins(app)

    async with TestClient(TestServer(app)) as client:
        resp = await client.get(f"/api/modules/{EXT_PACK_ID}/impact?action=uninstall")
        assert resp.status == 200
        assert (await resp.json())["impact_fingerprint"] == "sha256:abc"

        resp_stale = await client.post(
            f"/api/plugins/{EXT_PACK_ID}/update",
            json={"expected_impact_fingerprint": "sha256:old"},
            headers={"X-TRPG-Confirm": "true"},
        )
        assert resp_stale.status == 409
        body_stale = await resp_stale.json()
        assert body_stale["error_code"] == "MODULE_IMPACT_STALE"

        resp_revoke = await client.put(
            f"/api/plugins/{EXT_PACK_ID}/config",
            json={"enabled": False, "emergency_revoke": True},
            headers={"X-TRPG-Confirm": "true"},
        )
        assert resp_revoke.status == 200
        assert (await resp_revoke.json())["emergency_revoked"] is True


@pytest.mark.asyncio
async def test_t7b_host_update_config_and_stop_enforce_in_lock_guard(tmp_path: Path) -> None:
    """PluginHost.update_config/stop run guard inside publish lock when enforce_guard=True."""
    host, adv_registry, game_registry = _build_env(tmp_path)
    game_a = _make_explicit_game(
        host, ("web", "room-a", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    game_registry.register(game_a)
    await game_registry.save(game_a)
    deps = _deps(host, adv_registry, game_registry)

    def _guard(pid: str, action: str, *, emergency_revoke: bool = False, expected_impact_fingerprint: str = "") -> None:
        assert_module_action_allowed(
            deps, pid, action,
            emergency_revoke=emergency_revoke,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    host.set_package_hooks(package_validator=None, content_module_guard=_guard)

    with pytest.raises(ModuleInUse):
        await host.update_config(EXT_PACK_ID, {"enabled": False}, enforce_guard=True)
    assert host.plugins[EXT_PACK_ID].config["enabled"] is True

    with pytest.raises(ModuleInUse):
        await host.stop(EXT_PACK_ID, enforce_guard=True)

    # Emergency revoke passes the in-lock guard and disables the pack.
    await host.update_config(
        EXT_PACK_ID, {"enabled": False}, enforce_guard=True, emergency_revoke=True,
    )
    assert host.plugins[EXT_PACK_ID].config["enabled"] is False
    await host.stop(EXT_PACK_ID, enforce_guard=True, emergency_revoke=True)


@pytest.mark.asyncio
async def test_t8_legacy_implicit_pack_lock_reported_without_blocking_update(tmp_path: Path) -> None:
    """Legacy auto-stamped content_pack_lock is surfaced as lock_only_games, not ModuleInUse."""
    from src.engine.modules import content_pack_lock as lock_mod
    from src.webui.services.modules import module_impact_preview

    host, adv_registry, game_registry = _build_env(tmp_path)
    legacy = GameInstance(game_key=("web", "legacy-lock", "bot"))
    legacy.modules["ruleset_runtime"]["binding"] = {
        "id": RT_ID, "version": 1, "content_version": "1", "state_schema_version": 1,
    }
    lock_mod.rebase_lock(
        legacy,
        {
            EXT_PACK_ID: {
                "version": "1.0.0",
                "digest": lock_svc.package_semantic_digest(host.plugins[EXT_PACK_ID]),
            },
        },
        RT_ID,
    )
    game_registry.register(legacy)
    await game_registry.save(legacy)
    deps = _deps(host, adv_registry, game_registry)

    # Preview surfaces the legacy save under lock_only_games while allowing disable/update.
    preview = module_impact_preview(deps, EXT_PACK_ID, action="update")
    assert preview["allowed"] is True
    assert preview["total_exact_games"] == 0
    assert [g["game_key"] for g in preview["lock_only_games"]] == ["web|legacy-lock|bot"]
    assert_module_action_allowed(deps, EXT_PACK_ID, "disable")
    assert_module_action_allowed(deps, EXT_PACK_ID, "update")


@pytest.mark.asyncio
async def test_b2_repair_preview_matches_restamp_for_missing_lock_and_stamp_invalid(
    tmp_path: Path,
) -> None:
    """B2: repair_preview must not report restamp_allowed=True when restamp returns 409."""
    from src.engine.modules import content_pack_lock as lock_mod

    host, _adv_registry, _game_registry = _build_env(tmp_path)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )

    async def noop_save(_inst: GameInstance) -> None:
        return None

    # Case 1: explicit save with lock slot deleted AND selected pack disabled.
    inst = _make_explicit_game(
        host, ("web", "b2-missing-lock", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    inst.modules.pop("content_pack_lock", None)
    host.plugins[EXT_PACK_ID].config["enabled"] = False
    host.plugins[EXT_PACK_ID].status = "disabled"

    preview = lock_svc.repair_preview(inst)
    assert preview["mode"] == "protected_invalid"
    assert preview["restamp_allowed"] is False
    assert EXT_PACK_ID in preview["missing_ids"]
    code, _res = await lock_svc.restamp_game_lock(inst, noop_save, preview["stamp_fingerprint"])
    assert code == 409

    # Case 2: legacy stamp_invalid when composition fails.
    host.plugins[EXT_PACK_ID].config["enabled"] = True
    host.plugins[EXT_PACK_ID].status = "enabled"
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
        composition_health_checker=lambda *_a: "broken_composition",
    )
    legacy_bad = GameInstance(game_key=("web", "b2-stamp-invalid", "bot"))
    legacy_bad.modules["ruleset_runtime"]["binding"] = {
        "id": RT_ID, "version": 1, "content_version": "1", "state_schema_version": 1,
    }
    legacy_bad.modules["content_pack_lock"] = {"schema_version": 1, "packages": {}}
    preview2 = lock_svc.repair_preview(legacy_bad)
    assert preview2["restamp_allowed"] is False
    assert preview2["composition_error"] == "broken_composition"
    code2, _res2 = await lock_svc.restamp_game_lock(legacy_bad, noop_save, preview2["stamp_fingerprint"])
    assert code2 == 409


@pytest.mark.asyncio
async def test_b3_installer_chain_propagates_expected_impact_fingerprint(tmp_path: Path) -> None:
    """B3: expected_impact_fingerprint reaches guard inside PluginInstaller publish lock."""
    import io
    import zipfile
    from src.webui.services.modules import ModuleImpactStale, module_impact_preview

    host, adv_registry, game_registry = _build_env(tmp_path)
    deps = _deps(host, adv_registry, game_registry)
    seen_fps: list[str] = []

    def _guard(
        pid: str,
        action: str,
        *,
        emergency_revoke: bool = False,
        expected_impact_fingerprint: str = "",
    ) -> None:
        seen_fps.append(expected_impact_fingerprint)
        assert_module_action_allowed(
            deps, pid, action,
            emergency_revoke=emergency_revoke,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    host.set_package_hooks(package_validator=None, content_module_guard=_guard)
    stale_fp = module_impact_preview(deps, EXT_PACK_ID, action="overwrite")["impact_fingerprint"]

    # Another game starts using EXT_PACK_ID before install commit.
    game_a = _make_explicit_game(
        host, ("web", "room-a", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    game_registry.register(game_a)
    await game_registry.save(game_a)

    # Build a valid updated zip for EXT_PACK_ID.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path in sorted((tmp_path / "plugins" / EXT_PACK_ID).rglob("*")):
            if path.is_file():
                rel = path.relative_to(tmp_path / "plugins" / EXT_PACK_ID).as_posix()
                data = path.read_bytes()
                if rel == "plugin.json":
                    m = json.loads(data.decode("utf-8"))
                    m["version"] = "1.1.0"
                    data = json.dumps(m).encode("utf-8")
                zf.writestr(f"{EXT_PACK_ID}/{rel}", data)
    payload = buf.getvalue()

    with pytest.raises(ModuleImpactStale):
        await host.install_from_zip(
            payload, overwrite=True, expected_impact_fingerprint=stale_fp,
        )
    assert seen_fps == [stale_fp]

    with pytest.raises(ModuleImpactStale):
        await host.uninstall(EXT_PACK_ID, expected_impact_fingerprint=stale_fp)
    assert seen_fps[-1] == stale_fp


@pytest.mark.asyncio
async def test_b4_install_routes_return_409_for_in_use_and_stale() -> None:
    """B4: all install/overwrite/store routes return 409 for ModuleInUse & ModuleImpactStale."""
    import aiohttp
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer
    from src.webui.routes.modules import register_modules
    from src.webui.routes.plugins import register_plugins
    from src.webui.services.modules import ModuleImpactStale

    class _FakeStores:
        async def install(self, _store_id: str, _body: dict[str, Any]) -> dict[str, Any]:
            raise ModuleImpactStale("ext", "overwrite", "sha256:old", "sha256:new", [])

    class _FakeAPI:
        content_stores = _FakeStores()

        async def install_plugin(self, _payload: bytes, _overwrite: bool, **_kw: Any) -> dict[str, Any]:
            raise ModuleInUse("ext", "overwrite", [{"game_key": "web|a|b"}])

        async def install_plugin_group(self, _payloads: list[bytes], _overwrite: bool, **_kw: Any) -> dict[str, Any]:
            raise ModuleImpactStale("ext", "overwrite", "sha256:old", "sha256:new", [])

        async def install_marketplace_plugin(self, _pid: str, _overwrite: bool, **_kw: Any) -> dict[str, Any]:
            raise ModuleInUse("ext", "overwrite", [{"game_key": "web|a|b"}])

        async def import_module(self, _payload: bytes, _overwrite: bool, **_kw: Any) -> dict[str, Any]:
            raise ModuleInUse("ext", "overwrite", [{"game_key": "web|a|b"}])

        async def install_marketplace_module(self, _mid: str, _overwrite: bool, **_kw: Any) -> dict[str, Any]:
            raise ModuleImpactStale("ext", "overwrite", "sha256:old", "sha256:new", [])

    @web.middleware
    async def _owner_mw(req: web.Request, handler: Any) -> web.StreamResponse:
        req["owner_authenticated"] = True
        return await handler(req)

    app = web.Application(middlewares=[_owner_mw])
    app["api"] = _FakeAPI()
    register_plugins(app)
    register_modules(app)

    def _multipart() -> aiohttp.FormData:
        form = aiohttp.FormData()
        form.add_field("overwrite", "true")
        form.add_field("expected_impact_fingerprint", "sha256:old")
        form.add_field("file", b"zipbytes", filename="pkg.dfplugin", content_type="application/zip")
        return form

    headers = {"X-TRPG-Confirm": "true"}
    async with TestClient(TestServer(app)) as client:
        r1 = await client.post("/api/plugins/install", data=_multipart(), headers=headers)
        assert r1.status == 409 and (await r1.json())["error_code"] == "MODULE_IN_USE"

        r2 = await client.post("/api/plugins/install-group", data=_multipart(), headers=headers)
        assert r2.status == 409 and (await r2.json())["error_code"] == "MODULE_IMPACT_STALE"

        r3 = await client.post(
            "/api/plugins/marketplace/install",
            json={"plugin_id": "ext", "overwrite": True, "expected_impact_fingerprint": "sha256:old"},
            headers=headers,
        )
        assert r3.status == 409 and (await r3.json())["error_code"] == "MODULE_IN_USE"

        r4 = await client.post("/api/modules/import", data=_multipart(), headers=headers)
        assert r4.status == 409 and (await r4.json())["error_code"] == "MODULE_IN_USE"

        r5 = await client.post(
            "/api/modules/ext/install",
            json={"overwrite": True, "expected_impact_fingerprint": "sha256:old"},
            headers=headers,
        )
        assert r5.status == 409 and (await r5.json())["error_code"] == "MODULE_IMPACT_STALE"

        r6 = await client.post(
            "/api/modules/stores/install",
            json={"store_id": "s1", "id": "ext", "expected_impact_fingerprint": "sha256:old"},
            headers=headers,
        )
        assert r6.status == 409 and (await r6.json())["error_code"] == "MODULE_IMPACT_STALE"


def test_b5_scan_save_metadata_closes_fail_open_blind_spots(tmp_path: Path) -> None:
    """B5: non-dict modules, bool/str schema, runtime mismatch, and corrupt state.json."""
    reg = GameRegistry(save_dir=tmp_path / "saves")

    # 1. modules is a list, not dict.
    d1 = tmp_path / "saves" / "web#bad-modules#bot"
    d1.mkdir(parents=True)
    (d1 / "state.json").write_text(json.dumps({"modules": ["corrupt"]}), encoding="utf-8")

    # 2. instance_schema_version is bool True / string "999".
    d2 = tmp_path / "saves" / "web#bool-schema#bot"
    d2.mkdir(parents=True)
    (d2 / "state.json").write_text(json.dumps({"instance_schema_version": True}), encoding="utf-8")

    d3 = tmp_path / "saves" / "web#str-schema#bot"
    d3.mkdir(parents=True)
    (d3 / "state.json").write_text(json.dumps({"instance_schema_version": "999"}), encoding="utf-8")

    # 3. explicit selection runtime_id mismatch.
    d4 = tmp_path / "saves" / "web#rt-mismatch#bot"
    d4.mkdir(parents=True)
    pair = sel_mod.build_explicit_slots(
        runtime_id=RT_ID,
        requested=[EXT_PACK_ID],
        closure=[{"id": EXT_PACK_ID, "reason": "requested"}],
        packages={EXT_PACK_ID: {"version": "1.0.0", "digest": _sha("x")}},
    )
    (d4 / "state.json").write_text(
        json.dumps({
            "instance_schema_version": 49,
            "modules": {
                "ruleset_runtime": {"binding": {"id": "core:other"}},
                **pair,
            },
        }),
        encoding="utf-8",
    )

    # 4. corrupt primary state.json with readable backup.
    d5 = tmp_path / "saves" / "web#corrupt-primary#bot"
    d5.mkdir(parents=True)
    (d5 / "state.json").write_text("{corrupt", encoding="utf-8")
    (d5 / "state.backup.json").write_text(
        json.dumps({"instance_schema_version": 48, "run_id": "run_bak", "state": "paused"}),
        encoding="utf-8",
    )

    rows = {r["game_key"]: r for r in persistence.scan_save_metadata(reg)}
    assert rows["web|bad-modules|bot"]["conservative_protection"] is True
    assert "modules_invalid" in rows["web|bad-modules|bot"]["protection_reasons"]

    assert rows["web|bool-schema|bot"]["conservative_protection"] is True
    assert "unknown_schema" in rows["web|bool-schema|bot"]["protection_reasons"]

    assert rows["web|str-schema|bot"]["conservative_protection"] is True
    assert "unknown_schema" in rows["web|str-schema|bot"]["protection_reasons"]

    assert rows["web|rt-mismatch|bot"]["conservative_protection"] is True
    assert "selection_runtime_mismatch" in rows["web|rt-mismatch|bot"]["protection_reasons"]

    assert rows["web|corrupt-primary|bot"]["conservative_protection"] is True
    assert "state_json_unreadable" in rows["web|corrupt-primary|bot"]["protection_reasons"]


@pytest.mark.asyncio
async def test_b6_legacy_guard_no_silent_drop_merge_precedence_and_corrupt_diagnostics(
    tmp_path: Path,
) -> None:
    """B6: old 2-arg guard fails closed on kwargs; explicit beats legacy; corrupt exact keeps reasons."""
    host, adv_registry, game_registry = _build_env(tmp_path)

    # B6a: 2-arg guard cannot silently drop emergency_revoke or expected_impact_fingerprint.
    def legacy_guard(_pid: str, _action: str) -> None:
        return None

    host.set_package_hooks(package_validator=None, content_module_guard=legacy_guard)
    with pytest.raises(RuntimeError, match="emergency_revoke"):
        await host.update_config(
            EXT_PACK_ID, {"enabled": False}, enforce_guard=True, emergency_revoke=True,
        )
    with pytest.raises(RuntimeError, match="expected_impact_fingerprint"):
        await host.stop(
            EXT_PACK_ID, enforce_guard=True, expected_impact_fingerprint="sha256:abc",
        )

    # B6b & static risk #2: in-memory corrupt explicit save merged with legacy disk copy
    # keeps selection_mode="protected_invalid" AND preserves protection_reasons on exact hit.
    corrupt = _make_explicit_game(
        host, ("web", "room-corrupt-exp", "bot"),
        selected_packs=(BASE_PACK_ID, EXT_PACK_ID),
        background_ref=f"module:{EXT_PACK_ID}|background|harbor_hero",
    )
    corrupt.modules["module_selection"].pop("closure")
    game_registry.register(corrupt)

    legacy_disk = [{
        "game_key": "web|room-corrupt-exp|bot",
        "adventure_id": "",
        "run_id": corrupt.run_id,
        "state": "paused",
        "metadata_readable": True,
        "selection_mode": "legacy",
        "dependency_sources": {EXT_PACK_ID: ["content_pack_lock"]},
        "conservative_protection": False,
        "protection_reasons": [],
    }]
    deps = ModuleDependencies(
        plugin_host=host,
        adventure_registry=adv_registry,
        list_instances=game_registry.list_all,
        list_save_metadata=lambda: legacy_disk,
    )
    rows = module_bound_rows(deps, EXT_PACK_ID)
    assert len(rows) == 1
    assert rows[0]["selection_mode"] == "protected_invalid"
    assert rows[0]["conservative_protection"] is True
    assert "selection_incomplete" in rows[0]["protection_reasons"]

