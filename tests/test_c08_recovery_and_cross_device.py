"""C08 recovery, reset, and cross-device compatibility tests.

All fixtures are synthetic (temporary PluginHost, GameRegistry, HandoffSyncService,
and GameInstance objects). No real player saves are read or modified.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
from typing import Any
import zipfile

import pytest

from src.engine import module_hooks, persistence
from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.engine.modules import content_pack_lock as lock_mod
from src.engine.modules import module_selection as sel_mod
from src.plugin_host.host import PluginHost
from src.webui.handoff_common import HandoffError
from src.webui.restore_admission import refresh_runtime_after_restore
from src.webui.services import content_pack_lock as lock_svc
from src.webui.services import module_selection_creation as creation_svc
from src.webui.services.game_packages import GamePackageDependencies, GamePackageService
from src.webui.services.handoff_sync import HandoffDependencies, HandoffSyncService

RT_ID = "core:dnd2024"
EXT_PACK_ID = "harbor-backgrounds"
BASE_PACK_ID = "core-base-pack"


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_pack(plugins_root: Path, pack_id: str, *, version: str = "1.0.0") -> None:
    d = plugins_root / pack_id
    cat = d / "packs" / "dnd2024"
    cat.mkdir(parents=True, exist_ok=True)
    (d / "plugin.json").write_text(json.dumps({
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
    }), encoding="utf-8")
    (d / "config.schema.json").write_text(
        json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": True}}}),
        encoding="utf-8",
    )
    (cat / "backgrounds.json").write_text("[]", encoding="utf-8")


def _make_host(tmp_path: Path, *pack_ids: str, version: str = "1.0.0") -> PluginHost:
    plugins_root = tmp_path / "plugins"
    for pid in pack_ids:
        _write_pack(plugins_root, pid, version=version)
    host = PluginHost(plugins_root, tmp_path / "data")
    host.discover()
    for pid in pack_ids:
        host.plugins[pid].status = "enabled"
        host.plugins[pid].config["enabled"] = True
    return host


def _make_explicit_instance(
    host: PluginHost,
    game_key: tuple[str, str, str],
    *,
    selected_packs: tuple[str, ...] = (BASE_PACK_ID, EXT_PACK_ID),
) -> GameInstance:
    inst = GameInstance(game_key=game_key)
    inst.world_id = "greymoor"
    inst.world_name = "Greymoor"
    inst.gm_uid = "gm-1"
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
    return inst


def _make_pkg_service(registry: GameRegistry) -> GamePackageService:
    def _parse(key: str) -> tuple[str, str, str]:
        parts = key.split("|")
        return (parts[0], parts[1], parts[2])

    return GamePackageService(GamePackageDependencies(
        parse_game_key=_parse,
        get_instance=registry.get,
        state_path_for=registry.save_package_state_path,
        import_save_zip=registry.import_save_zip,
        resolve_scene_image_file=lambda _ref: None,
        resolve_map_background_file=lambda _ref: None,
        save_scene_image_upload=lambda _raw: {"ok": False},
        save_map_background_upload=lambda _raw: {"ok": False},
    ))


def _make_handoff_service(tmp_path: Path, registry: GameRegistry, pkg: GamePackageService) -> HandoffSyncService:
    def _parse(key: str) -> tuple[str, str, str]:
        parts = key.split("|")
        return (parts[0], parts[1], parts[2])

    async def _save(inst: Any) -> None:
        await registry.save(inst)

    async def _replace_mem(_key: str, entries: list[dict[str, Any]]) -> int:
        return len(entries)

    return HandoffSyncService(HandoffDependencies(
        data_dir=tmp_path / "handoff-data",
        server_instance_id=lambda: "srv-target",
        list_games=lambda: {"games": []},
        get_game_instance=lambda k: registry.get(_parse(k)),
        save_game_instance=_save,
        export_game_package=pkg.export_game_package,
        import_game_package=pkg.import_game_package,
        delete_game=lambda k: (registry.remove(_parse(k)), {"ok": True})[1],
        export_game_memories=lambda _k: [],
        replace_game_memories=_replace_mem,
        state_path_for=lambda k: registry.save_package_state_path(_parse(k)),
    ))


def _zip_from_state_dict(state: dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("state.json", json.dumps(state, ensure_ascii=False))
    return buf.getvalue()


@pytest.mark.asyncio
async def test_c08_import_to_missing_pack_host_preserves_selection_and_reports_status(
    tmp_path: Path,
) -> None:
    """Export explicit game from host with P, import into host missing P -> preserved + diagnosed."""
    src_host = _make_host(tmp_path / "src", BASE_PACK_ID, EXT_PACK_ID)
    src_reg = GameRegistry(save_dir=tmp_path / "src-saves")
    game_a = _make_explicit_instance(src_host, ("web", "room-a", "bot"))
    orig_sel = deepcopy(game_a.modules["module_selection"])
    orig_lock = deepcopy(game_a.modules["content_pack_lock"])
    src_reg.register(game_a)
    await src_reg.save(game_a)

    src_pkg = _make_pkg_service(src_reg)
    exported = src_pkg.export_game_package("web|room-a|bot")
    assert exported["ok"] is True

    # Target host lacks EXT_PACK_ID.
    dst_host = _make_host(tmp_path / "dst", BASE_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(dst_host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(dst_host.plugins.values()),
    )
    dst_reg = GameRegistry(save_dir=tmp_path / "dst-saves")
    dst_pkg = _make_pkg_service(dst_reg)

    imported = await dst_pkg.import_game_package(exported["payload"])
    assert imported["ok"] is True
    status = imported["module_selection_status"]
    assert status["mode"] == "explicit"
    assert status["locked"] is True
    assert EXT_PACK_ID in status["missing_ids"]
    assert status["recovery_hint_code"] == "restore_missing_packs"

    parts = tuple(imported["game_key"].split("|"))
    loaded = dst_reg.get(parts)
    assert loaded is not None
    assert loaded.modules["module_selection"] == orig_sel
    assert loaded.modules["content_pack_lock"] == orig_lock


@pytest.mark.asyncio
async def test_c08_import_rejects_future_or_bool_schema_without_writing_save_dir(
    tmp_path: Path,
) -> None:
    """Future or non-int schema is rejected before touching save_dir or asset importers."""
    reg = GameRegistry(save_dir=tmp_path / "saves")
    pkg = _make_pkg_service(reg)

    for bad_ver in (999, True, "999"):
        payload = _zip_from_state_dict({
            "game_key": ["web", "future", "bot"],
            "instance_schema_version": bad_ver,
            "run_id": "run_future",
        })
        res = await pkg.import_game_package(payload)
        assert res["ok"] is False
        assert res.get("error_code") == "UNSUPPORTED_INSTANCE_SCHEMA"
    assert not (tmp_path / "saves").exists() or list((tmp_path / "saves").iterdir()) == []


@pytest.mark.asyncio
async def test_c08_handoff_blocks_legacy_downgrade_and_future_schema(tmp_path: Path) -> None:
    """Legacy save cannot overwrite an explicit local game via handoff fast_forward/overwrite."""
    host = _make_host(tmp_path, BASE_PACK_ID, EXT_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )
    reg = GameRegistry(save_dir=tmp_path / "saves")
    game_a = _make_explicit_instance(host, ("web", "room-a", "bot"))
    reg.register(game_a)
    await reg.save(game_a)

    pkg = _make_pkg_service(reg)
    handoff = _make_handoff_service(tmp_path, reg, pkg)

    # Export explicit game to establish sync_id and verify manifest carries compatibility metadata.
    pkg_bytes, manifest = handoff.export_handoff_package("web|room-a|bot")
    assert manifest["module_selection_mode"] == "explicit"
    assert sorted(manifest["required_package_ids"]) == [BASE_PACK_ID, EXT_PACK_ID]
    sync_id = manifest["sync_id"]

    # Craft a legacy (no module_selection) handoff package targeting the SAME sync_id.
    legacy_state = json.loads(
        (reg.save_package_state_path(game_a.game_key)).read_text(encoding="utf-8-sig"),
    )
    legacy_state["modules"].pop("module_selection", None)
    legacy_state["modules"].pop("content_pack_lock", None)
    legacy_state["round_number"] = 2
    legacy_save_zip = _zip_from_state_dict(legacy_state)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("handoff_manifest.json", json.dumps({
            "schema_version": 1,
            "sync_id": sync_id,
            "source_server_id": "srv-old-client",
            "game_key": "web|room-a|bot",
            "world_name": "Greymoor",
            "rule_name": "",
            "run_id": legacy_state["run_id"],
            "round_number": 2,
            "state_sha256": "deadbeef",
            "base_state_sha256": manifest["state_sha256"],
            "memory_count": 0,
            "exported_at": "2027-01-02T00:00:00Z",
        }))
        zf.writestr("save.zip", legacy_save_zip)

    with pytest.raises(HandoffError) as excinfo:
        await handoff.import_handoff_package(buf.getvalue(), strategy="overwrite")
    assert excinfo.value.code == "HANDOFF_EXPLICIT_SELECTION_DOWNGRADE"
    assert excinfo.value.status == 409
    # Local explicit save stays intact.
    assert reg.get(game_a.game_key) is game_a
    assert sel_mod.inspect_selection(game_a)["mode"] == "explicit"

    # Future schema handoff is rejected with 400 UNSUPPORTED_INSTANCE_SCHEMA.
    future_save_zip = _zip_from_state_dict({
        "game_key": ["web", "future", "bot"],
        "instance_schema_version": 999,
        "run_id": "run_f",
    })
    buf_f = io.BytesIO()
    with zipfile.ZipFile(buf_f, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("handoff_manifest.json", json.dumps({
            "schema_version": 1,
            "sync_id": "hs-future-save-001",
            "source_server_id": "srv-future",
            "game_key": "web|future|bot",
            "world_name": "Future",
            "rule_name": "",
            "run_id": "run_f",
            "round_number": 1,
            "state_sha256": "deadbeef",
            "base_state_sha256": "",
            "memory_count": 0,
            "exported_at": "2027-01-02T00:00:00Z",
        }))
        zf.writestr("save.zip", future_save_zip)
    with pytest.raises(HandoffError) as exc_f:
        await handoff.import_handoff_package(buf_f.getvalue(), strategy="fast_forward")
    assert exc_f.value.code == "UNSUPPORTED_INSTANCE_SCHEMA"
    assert exc_f.value.status == 400


@pytest.mark.asyncio
async def test_c08_reset_and_new_run_keep_explicit_selection_and_reject_corrupt(
    tmp_path: Path,
) -> None:
    """Explicit reset/new_run preserve selection, never rebind to global, reject corrupt."""
    host = _make_host(tmp_path, BASE_PACK_ID, EXT_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )
    game_a = _make_explicit_instance(host, ("web", "room-a", "bot"))
    orig_sel = deepcopy(game_a.modules["module_selection"])
    orig_lock = deepcopy(game_a.modules["content_pack_lock"])

    # Add an extra global pack after game creation; reset/new_run must NOT adopt it.
    _write_pack(tmp_path / "plugins", "late-global")
    host.discover()
    for pid in (BASE_PACK_ID, EXT_PACK_ID, "late-global"):
        host.plugins[pid].status = "enabled"
        host.plugins[pid].config["enabled"] = True

    module_hooks.run(module_hooks.INSTANCE_RESET_PREFLIGHT, game_a)
    module_hooks.run(module_hooks.INSTANCE_RESET, game_a)
    assert game_a.modules["module_selection"] == orig_sel
    assert game_a.modules["content_pack_lock"] == orig_lock
    assert "late-global" not in game_a.modules["module_selection"]["package_ids"]

    cand = GameInstance(game_key=("web", "room-a", "bot"))
    cand.modules["ruleset_runtime"]["binding"] = deepcopy(game_a.modules["ruleset_runtime"]["binding"])
    module_hooks.run(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, game_a)
    module_hooks.run(module_hooks.INSTANCE_NEW_RUN, cand, game_a)
    assert cand.modules["module_selection"] == orig_sel
    assert cand.modules["content_pack_lock"] == orig_lock

    # Corrupt explicit save must fail closed even if caller skips preflight.
    corrupt = deepcopy(game_a)
    corrupt.modules["module_selection"].pop("closure")
    with pytest.raises(RuntimeError, match="inconsistent"):
        module_hooks.run(module_hooks.INSTANCE_RESET, corrupt)
    cand2 = GameInstance(game_key=("web", "room-a", "bot"))
    with pytest.raises(RuntimeError, match="inconsistent"):
        module_hooks.run(module_hooks.INSTANCE_NEW_RUN, cand2, corrupt)


@pytest.mark.asyncio
async def test_c08_restore_refresh_clears_lock_cache_and_refreshes_sources(
    tmp_path: Path,
) -> None:
    """refresh_runtime_after_restore clears content_pack_lock caches and refreshes sources."""
    host = _make_host(tmp_path, BASE_PACK_ID, EXT_PACK_ID)
    reg = GameRegistry(save_dir=tmp_path / "saves")
    game_a = _make_explicit_instance(host, ("web", "room-a", "bot"))
    reg.register(game_a)
    await reg.save(game_a)

    # Seed digest cache and track refresh hook invocation.
    lock_svc.package_semantic_digest(host.plugins[EXT_PACK_ID])
    assert len(lock_svc._DIGEST_CACHE) > 0
    refreshed = False

    def _refresh() -> None:
        nonlocal refreshed
        refreshed = True

    class _DummyStore:
        def reload(self) -> None:
            return None

    res = await refresh_runtime_after_restore(
        data_dir=tmp_path / "data",
        rules_dir=tmp_path / "rules",
        worlds_dir=tmp_path / "worlds",
        registry=reg,
        lorebook=_DummyStore(),
        memory=_DummyStore(),
        config_state={},
        refresh_content_sources=_refresh,
    )
    assert res["recovered_games"] == 1
    assert refreshed is True
    assert len(lock_svc._DIGEST_CACHE) == 0
    recovered = reg.get(game_a.game_key)
    assert recovered is not None
    assert sel_mod.inspect_selection(recovered)["mode"] == "explicit"


def test_c08_feature_flag_off_still_protects_existing_explicit_saves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Disabling DICEFRAME_MODULE_SELECTION_CREATE only stops new creations."""
    monkeypatch.setenv(creation_svc.ENV_GATE, "0")
    assert creation_svc.explicit_module_selection_enabled() is False

    host = _make_host(tmp_path, BASE_PACK_ID, EXT_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )
    game_a = _make_explicit_instance(host, ("web", "room-a", "bot"))
    # Existing explicit save remains protected when selected pack disappears.
    host.plugins[EXT_PACK_ID].config["enabled"] = False
    status = lock_mod.evaluate(game_a)
    assert status["locked"] is True
    assert status["module_selection"]["mode"] == "explicit"
    preview = lock_svc.repair_preview(game_a)
    assert preview["restamp_allowed"] is False
    assert preview["recovery_hint_code"] == "restore_missing_packs"


def _handoff_zip_bytes(manifest: dict[str, Any], save_zip: bytes) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("handoff_manifest.json", json.dumps(manifest, ensure_ascii=False))
        zf.writestr("save.zip", save_zip)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_c08_handoff_blocks_disk_only_explicit_downgrade_and_preserves_sync_id(
    tmp_path: Path,
) -> None:
    """Disk-only explicit or unreadable save still blocks legacy/invalid overwrite."""
    host = _make_host(tmp_path, BASE_PACK_ID, EXT_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )
    reg = GameRegistry(save_dir=tmp_path / "saves")
    game_a = _make_explicit_instance(host, ("web", "room-a", "bot"))
    reg.register(game_a)
    await reg.save(game_a)
    orig_state_path = reg.save_package_state_path(game_a.game_key)
    orig_state_text = orig_state_path.read_text(encoding="utf-8-sig")

    pkg = _make_pkg_service(reg)
    handoff = _make_handoff_service(tmp_path, reg, pkg)
    _, manifest = handoff.export_handoff_package("web|room-a|bot")
    sync_id = manifest["sync_id"]
    orig_index = json.loads((tmp_path / "handoff-data" / "handoff_sync.json").read_text(encoding="utf-8"))

    # Unload from memory; save remains on disk only.
    reg.clear()
    assert reg.get(game_a.game_key) is None

    legacy_state = json.loads(orig_state_text)
    legacy_state["modules"].pop("module_selection", None)
    legacy_state["modules"].pop("content_pack_lock", None)
    legacy_state["round_number"] = 3
    legacy_pkg = _handoff_zip_bytes(
        {
            "schema_version": 1,
            "sync_id": sync_id,
            "source_server_id": "srv-old",
            "game_key": "web|room-a|bot",
            "world_name": "Greymoor",
            "rule_name": "",
            "run_id": legacy_state["run_id"],
            "round_number": 3,
            "state_sha256": "deadbeef",
            "base_state_sha256": manifest["state_sha256"],
            "memory_count": 0,
            "exported_at": "2027-01-02T00:00:00Z",
        },
        _zip_from_state_dict(legacy_state),
    )

    with pytest.raises(HandoffError) as exc_legacy:
        await handoff.import_handoff_package(legacy_pkg, strategy="overwrite")
    assert exc_legacy.value.code == "HANDOFF_EXPLICIT_SELECTION_DOWNGRADE"
    assert exc_legacy.value.status == 409
    assert json.loads((tmp_path / "handoff-data" / "handoff_sync.json").read_text(encoding="utf-8")) == orig_index
    assert orig_state_path.read_text(encoding="utf-8-sig") == orig_state_text

    # Corrupt/unreadable local state.json must also fail closed on overwrite.
    orig_state_path.write_text("{not-json", encoding="utf-8")
    with pytest.raises(HandoffError) as exc_corrupt:
        await handoff.import_handoff_package(legacy_pkg, strategy="overwrite")
    assert exc_corrupt.value.code == "HANDOFF_EXPLICIT_SELECTION_DOWNGRADE"
    assert exc_corrupt.value.status == 409
    assert json.loads((tmp_path / "handoff-data" / "handoff_sync.json").read_text(encoding="utf-8")) == orig_index

    # Explicit copy strategy still succeeds without altering original sync_id mapping.
    copied = await handoff.import_handoff_package(legacy_pkg, strategy="copy")
    assert copied["ok"] is True
    assert copied["action"] == "copied"
    assert copied["sync_id"] != sync_id
    after_index = json.loads((tmp_path / "handoff-data" / "handoff_sync.json").read_text(encoding="utf-8"))
    assert after_index["games"][sync_id] == orig_index["games"][sync_id]


@pytest.mark.asyncio
async def test_c08_handoff_blocks_when_local_export_fails(tmp_path: Path) -> None:
    """Export failure on an active local save must not fall back to action='create'."""
    host = _make_host(tmp_path, BASE_PACK_ID, EXT_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )
    reg = GameRegistry(save_dir=tmp_path / "saves")
    game_a = _make_explicit_instance(host, ("web", "room-a", "bot"))
    reg.register(game_a)
    await reg.save(game_a)
    pkg = _make_pkg_service(reg)
    orig_state = json.loads(reg.save_package_state_path(game_a.game_key).read_text(encoding="utf-8-sig"))

    def _parse(key: str) -> tuple[str, str, str]:
        p = key.split("|")
        return (p[0], p[1], p[2])

    async def _save(inst: Any) -> None:
        await reg.save(inst)

    async def _replace_mem(_k: str, entries: list[dict[str, Any]]) -> int:
        return len(entries)

    failing_handoff = HandoffSyncService(HandoffDependencies(
        data_dir=tmp_path / "handoff-data",
        server_instance_id=lambda: "srv-target",
        list_games=lambda: {"games": []},
        get_game_instance=lambda k: reg.get(_parse(k)),
        save_game_instance=_save,
        export_game_package=lambda _k: {"ok": False, "error": "boom", "status": 500},
        import_game_package=pkg.import_game_package,
        delete_game=lambda k: (reg.remove(_parse(k)), {"ok": True})[1],
        export_game_memories=lambda _k: [],
        replace_game_memories=_replace_mem,
        state_path_for=lambda k: reg.save_package_state_path(_parse(k)),
    ))
    state = failing_handoff._load_state()
    state["games"]["hs-export-fail-01"] = {
        "game_key": "web|room-a|bot",
        "last_synced_sha256": "",
        "last_synced_round": 0,
        "last_synced_at": "",
        "peer_server_id": "",
    }
    failing_handoff._save_state(state)

    legacy_state = deepcopy(orig_state)
    legacy_state["modules"].pop("module_selection", None)
    legacy_state["modules"].pop("content_pack_lock", None)
    legacy_pkg = _handoff_zip_bytes(
        {
            "schema_version": 1,
            "sync_id": "hs-export-fail-01",
            "source_server_id": "srv-old",
            "game_key": "web|room-a|bot",
            "world_name": "Greymoor",
            "rule_name": "",
            "run_id": legacy_state["run_id"],
            "round_number": 2,
            "state_sha256": "deadbeef",
            "base_state_sha256": "",
            "memory_count": 0,
            "exported_at": "2027-01-02T00:00:00Z",
        },
        _zip_from_state_dict(legacy_state),
    )
    with pytest.raises(HandoffError) as exc_info:
        await failing_handoff.import_handoff_package(legacy_pkg, strategy="overwrite")
    assert exc_info.value.code == "HANDOFF_EXPLICIT_SELECTION_DOWNGRADE"
    assert exc_info.value.status == 409

    # Even explicit incoming package must not hijack sync_id when local export failed.
    explicit_pkg = _handoff_zip_bytes(
        {
            "schema_version": 1,
            "sync_id": "hs-export-fail-01",
            "source_server_id": "srv-new",
            "game_key": "web|room-a|bot",
            "world_name": "Greymoor",
            "rule_name": "",
            "run_id": orig_state["run_id"],
            "round_number": 2,
            "state_sha256": "cafebabe",
            "base_state_sha256": "",
            "memory_count": 0,
            "exported_at": "2027-01-02T00:00:00Z",
        },
        _zip_from_state_dict(orig_state),
    )
    with pytest.raises(HandoffError) as exc_exp:
        await failing_handoff.import_handoff_package(explicit_pkg, strategy="overwrite")
    assert exc_exp.value.code == "HANDOFF_LOCAL_UNREADABLE"
    assert exc_exp.value.status == 409


@pytest.mark.asyncio
async def test_c08_handoff_blocks_protected_invalid_overwrite_of_explicit(
    tmp_path: Path,
) -> None:
    """Corrupted/half-written incoming explicit save cannot overwrite a healthy explicit save."""
    host = _make_host(tmp_path, BASE_PACK_ID, EXT_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )
    reg = GameRegistry(save_dir=tmp_path / "saves")
    game_a = _make_explicit_instance(host, ("web", "room-a", "bot"))
    reg.register(game_a)
    await reg.save(game_a)

    pkg = _make_pkg_service(reg)
    handoff = _make_handoff_service(tmp_path, reg, pkg)
    _, manifest = handoff.export_handoff_package("web|room-a|bot")
    sync_id = manifest["sync_id"]

    invalid_state = json.loads(reg.save_package_state_path(game_a.game_key).read_text(encoding="utf-8-sig"))
    invalid_state["modules"].pop("content_pack_lock", None)
    invalid_pkg = _handoff_zip_bytes(
        {
            "schema_version": 1,
            "sync_id": sync_id,
            "source_server_id": "srv-broken",
            "game_key": "web|room-a|bot",
            "world_name": "Greymoor",
            "rule_name": "",
            "run_id": invalid_state["run_id"],
            "round_number": 2,
            "state_sha256": "badc0ffee",
            "base_state_sha256": manifest["state_sha256"],
            "memory_count": 0,
            "exported_at": "2027-01-02T00:00:00Z",
        },
        _zip_from_state_dict(invalid_state),
    )

    with pytest.raises(HandoffError) as exc_info:
        await handoff.import_handoff_package(invalid_pkg, strategy="overwrite")
    assert exc_info.value.code == "HANDOFF_INVALID_SELECTION_OVERWRITE"
    assert exc_info.value.status == 409
    assert reg.get(game_a.game_key) is game_a
    assert sel_mod.inspect_selection(game_a)["mode"] == "explicit"

    copied = await handoff.import_handoff_package(invalid_pkg, strategy="copy")
    assert copied["ok"] is True
    assert copied["action"] == "copied"
    assert copied["sync_id"] != sync_id


@pytest.mark.asyncio
async def test_c08_handoff_missing_pack_locked_updates_gm_uid_and_allows_repair(
    tmp_path: Path,
) -> None:
    """Device B importing a locked missing-pack handoff gets gm_uid ownership without unlocking gameplay."""
    src_host = _make_host(tmp_path / "src", BASE_PACK_ID, EXT_PACK_ID)
    src_reg = GameRegistry(save_dir=tmp_path / "src-saves")
    game_a = _make_explicit_instance(src_host, ("web", "room-a", "bot"))
    game_a.gm_uid = "uid-device-A"
    orig_sel = deepcopy(game_a.modules["module_selection"])
    orig_lock = deepcopy(game_a.modules["content_pack_lock"])
    src_reg.register(game_a)
    await src_reg.save(game_a)
    src_pkg = _make_pkg_service(src_reg)
    src_handoff = _make_handoff_service(tmp_path / "src", src_reg, src_pkg)
    payload, _ = src_handoff.export_handoff_package("web|room-a|bot")

    # Device B lacks EXT_PACK_ID.
    dst_host = _make_host(tmp_path / "dst", BASE_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(dst_host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(dst_host.plugins.values()),
    )
    dst_reg = GameRegistry(save_dir=tmp_path / "dst-saves")
    dst_pkg = _make_pkg_service(dst_reg)
    dst_handoff = _make_handoff_service(tmp_path / "dst", dst_reg, dst_pkg)

    imported = await dst_handoff.import_handoff_package(payload, owner_uid="uid-device-B")
    assert imported["ok"] is True
    assert imported["module_selection_status"]["locked"] is True
    assert imported["module_selection_status"]["recovery_hint_code"] == "restore_missing_packs"

    parts = tuple(imported["game_key"].split("|"))
    inst = dst_reg.get(parts)
    assert inst is not None
    # Ownership updated in memory and persisted on disk...
    assert inst.gm_uid == "uid-device-B"
    persisted = json.loads(dst_reg.save_package_state_path(parts).read_text(encoding="utf-8-sig"))
    assert persisted["gm_uid"] == "uid-device-B"
    # ...while gameplay write stays locked and selection/lock slots are untouched.
    assert inst.run_writable() is False
    assert inst.modules["module_selection"] == orig_sel
    assert inst.modules["content_pack_lock"] == orig_lock

    # Restoring the missing pack lets Device B's GM restamp successfully.
    _write_pack(tmp_path / "dst" / "plugins", EXT_PACK_ID)
    dst_host.discover()
    dst_host.plugins[EXT_PACK_ID].status = "enabled"
    dst_host.plugins[EXT_PACK_ID].config["enabled"] = True
    lock_svc.clear_digest_cache()
    preview = lock_svc.repair_preview(inst)
    status_code, body = await lock_svc.restamp_game_lock(
        inst,
        dst_reg.save,
        preview["stamp_fingerprint"],
        get_instance=lambda: dst_reg.get(parts),
    )
    assert status_code == 200
    assert body["ok"] is True
    assert body["locked"] is False


@pytest.mark.asyncio
async def test_c08_import_module_selection_status_matches_repair_preview(
    tmp_path: Path,
) -> None:
    """import_save_zip module_selection_status matches repair_preview across all 4 divergence cases."""
    src_host = _make_host(tmp_path / "src", BASE_PACK_ID, EXT_PACK_ID)
    src_reg = GameRegistry(save_dir=tmp_path / "src-saves")
    base_inst = _make_explicit_instance(src_host, ("web", "room-a", "bot"))
    src_reg.register(base_inst)
    await src_reg.save(base_inst)
    base_state = json.loads(src_reg.save_package_state_path(base_inst.game_key).read_text(encoding="utf-8-sig"))

    # Helper to assert exact parity on all repair_preview keys.
    def _assert_parity(imported: dict[str, Any], reg: GameRegistry) -> dict[str, Any]:
        assert imported["ok"] is True
        loaded = reg.get(tuple(imported["game_key"].split("|")))
        assert loaded is not None
        expected = lock_svc.repair_preview(loaded)
        actual = imported["module_selection_status"]
        for key, value in expected.items():
            assert actual[key] == value, f"mismatch for {key}: {actual[key]!r} != {value!r}"
        return actual

    # Case 1: ENDED + missing pack -> run_ended_read_only.
    dst1_host = _make_host(tmp_path / "dst1", BASE_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(dst1_host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(dst1_host.plugins.values()),
    )
    dst1_reg = GameRegistry(save_dir=tmp_path / "dst1-saves")
    dst1_pkg = _make_pkg_service(dst1_reg)
    ended_state = deepcopy(base_state)
    ended_state["state"] = "ended"
    st1 = _assert_parity(await dst1_pkg.import_game_package(_zip_from_state_dict(ended_state)), dst1_reg)
    assert st1["recovery_hint_code"] == "run_ended_read_only"
    assert EXT_PACK_ID in st1["missing_ids"]

    # Case 2: protected_invalid (missing lock slot, valid record, all packs present) -> review_and_restamp.
    dst2_host = _make_host(tmp_path / "dst2", BASE_PACK_ID, EXT_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(dst2_host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(dst2_host.plugins.values()),
    )
    dst2_reg = GameRegistry(save_dir=tmp_path / "dst2-saves")
    dst2_pkg = _make_pkg_service(dst2_reg)
    missing_lock_state = deepcopy(base_state)
    missing_lock_state["modules"].pop("content_pack_lock", None)
    st2 = _assert_parity(await dst2_pkg.import_game_package(_zip_from_state_dict(missing_lock_state)), dst2_reg)
    assert st2["mode"] == "protected_invalid"
    assert st2["restamp_allowed"] is True
    assert st2["recovery_hint_code"] == "review_and_restamp"

    # Case 3: protected_invalid (missing lock slot, valid record, missing pack) -> restore_missing_packs + missing_ids.
    dst3_host = _make_host(tmp_path / "dst3", BASE_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(dst3_host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(dst3_host.plugins.values()),
    )
    dst3_reg = GameRegistry(save_dir=tmp_path / "dst3-saves")
    dst3_pkg = _make_pkg_service(dst3_reg)
    st3 = _assert_parity(await dst3_pkg.import_game_package(_zip_from_state_dict(missing_lock_state)), dst3_reg)
    assert st3["mode"] == "protected_invalid"
    assert st3["restamp_allowed"] is False
    assert st3["recovery_hint_code"] == "restore_missing_packs"
    assert EXT_PACK_ID in st3["missing_ids"]

    # Case 4: explicit + composition_failed -> manual_recovery_required.
    dst4_host = _make_host(tmp_path / "dst4", BASE_PACK_ID, EXT_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(dst4_host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(dst4_host.plugins.values()),
        composition_health_checker=lambda _rts, _srt, _drt: "patch_conflict:demo",
    )
    dst4_reg = GameRegistry(save_dir=tmp_path / "dst4-saves")
    dst4_pkg = _make_pkg_service(dst4_reg)
    st4 = _assert_parity(await dst4_pkg.import_game_package(_zip_from_state_dict(base_state)), dst4_reg)
    assert st4["mode"] == "explicit"
    assert st4["restamp_allowed"] is False
    assert st4["recovery_hint_code"] == "manual_recovery_required"
    assert "patch_conflict:demo" in st4["composition_error"]


@pytest.mark.asyncio
async def test_c08_push_and_pull_preserve_specific_error_codes_and_status(
    tmp_path: Path,
) -> None:
    """push_to_peer preserves 409 error codes; pull_from_peer legacy fallback preserves error code, owner & status."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    src_host = _make_host(tmp_path / "src", BASE_PACK_ID, EXT_PACK_ID)
    src_reg = GameRegistry(save_dir=tmp_path / "src-saves")
    game_a = _make_explicit_instance(src_host, ("web", "room-a", "bot"))
    game_a.gm_uid = "uid-device-A"
    src_reg.register(game_a)
    await src_reg.save(game_a)
    src_pkg = _make_pkg_service(src_reg)
    exported = src_pkg.export_game_package("web|room-a|bot")
    assert exported["ok"] is True

    future_zip = _zip_from_state_dict({
        "game_key": ["web", "future", "bot"],
        "instance_schema_version": 999,
        "run_id": "run_future",
    })

    app = web.Application()

    async def _import_409(_request: web.Request) -> web.Response:
        return web.json_response(
            {
                "ok": False,
                "error_code": "HANDOFF_EXPLICIT_SELECTION_DOWNGRADE",
                "error": "cannot downgrade",
                "details": {"local_mode": "explicit", "incoming_mode": "legacy"},
            },
            status=409,
        )

    async def _handoff_404(_request: web.Request) -> web.Response:
        return web.json_response({"ok": False}, status=404)

    async def _legacy_export(request: web.Request) -> web.Response:
        if request.match_info["gk"] == "future-save":
            return web.Response(body=future_zip, content_type="application/zip")
        return web.Response(body=exported["payload"], content_type="application/zip")

    app.router.add_post("/api/sync/handoff/packages/import", _import_409)
    app.router.add_get("/api/sync/handoff/packages/{sync_id}", _handoff_404)
    app.router.add_get("/api/games/{gk}/export", _legacy_export)

    # Target device misses EXT_PACK_ID.
    dst_host = _make_host(tmp_path / "dst", BASE_PACK_ID)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(dst_host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(dst_host.plugins.values()),
    )
    dst_reg = GameRegistry(save_dir=tmp_path / "dst-saves")
    dst_pkg = _make_pkg_service(dst_reg)
    dst_handoff = _make_handoff_service(tmp_path / "dst", dst_reg, dst_pkg)

    async with TestServer(app) as server:
        base_url = f"http://{server.host}:{server.port}"
        state = dst_handoff._load_state()
        state["peers"]["peer-1"] = {
            "label": "Peer 1",
            "url": base_url,
            "server_instance_id": "srv-peer-1",
            "supports_handoff": True,
            "paired_at": "2027-01-02T00:00:00Z",
        }
        dst_handoff._save_state(state)

        # push_to_peer preserves specific 409 error_code.
        src_handoff = _make_handoff_service(tmp_path / "src", src_reg, src_pkg)
        s_state = src_handoff._load_state()
        s_state["peers"]["peer-1"] = {
            "label": "Peer 1",
            "url": base_url,
            "server_instance_id": "srv-peer-1",
            "supports_handoff": True,
            "paired_at": "2027-01-02T00:00:00Z",
        }
        src_handoff._save_state(s_state)
        with pytest.raises(HandoffError) as push_exc:
            await src_handoff.push_to_peer("peer-1", "web|room-a|bot", strategy="overwrite")
        assert push_exc.value.status == 409
        assert push_exc.value.code == "HANDOFF_EXPLICIT_SELECTION_DOWNGRADE"

        # pull_from_peer legacy fallback preserves UNSUPPORTED_INSTANCE_SCHEMA.
        with pytest.raises(HandoffError) as pull_future_exc:
            await dst_handoff.pull_from_peer("peer-1", "future-save", owner_uid="uid-device-B")
        assert pull_future_exc.value.code == "UNSUPPORTED_INSTANCE_SCHEMA"
        assert pull_future_exc.value.status == 400

        # pull_from_peer legacy fallback assigns owner on locked save and forwards module_selection_status.
        pulled = await dst_handoff.pull_from_peer("peer-1", "legacy-explicit", owner_uid="uid-device-B")
        assert pulled["ok"] is True
        assert pulled["action"] == "created_legacy"
        assert pulled["module_selection_status"]["recovery_hint_code"] == "restore_missing_packs"
        assert EXT_PACK_ID in pulled["module_selection_status"]["missing_ids"]
        loaded = dst_reg.get(tuple(pulled["game_key"].split("|")))
        assert loaded is not None
        assert loaded.gm_uid == "uid-device-B"
        assert loaded.run_writable() is False
