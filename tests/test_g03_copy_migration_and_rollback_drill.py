"""G03 copy migration and application rollback drill (SYNTHETIC FIXTURES).

All six save samples constructed in this module are SYNTHETIC test fixtures
written solely under pytest ``tmp_path`` directories. They are NOT real
5.1.2 player saves and must never be cited as real-world save acceptance.

Covers:
1. Read-only preview/scan across 6 save shapes with byte-exact SHA-256 source preservation
2. Full-backup pre-restore snapshot failure and mid-restore write failure rollback
3. Idempotent double restore + refresh_runtime_after_restore + cold restart reload
4. Feature gate OFF (DICEFRAME_MODULE_SELECTION_CREATE=0) fallback behavior
5. Real v48 baseline (6cb0c9ea1) reader fence rejecting v49 explicit saves
"""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from src.engine import persistence
from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.engine.modules import content_pack_lock as lock_mod
from src.engine.modules import content_pack_repair as repair_mod
from src.engine.modules import module_selection as sel_mod
from src.migrations.instance import CURRENT_INSTANCE_SCHEMA_VERSION, migrate_game_state_payload
from src.plugin_host.host import PluginHost
from src.plugin_host.mechanics import state as mech_state
from src.webui.handoff_common import HandoffError
from src.webui.restore_admission import refresh_runtime_after_restore
from src.webui.routes.game_lifecycle_routes import _lifecycle_status
from src.webui.services import content_pack_lock as lock_svc
from src.webui.services import game_lifecycle
from src.webui.services.full_backup import FullBackupService

REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE_V48_COMMIT = "6cb0c9ea108fe5c379a9177736b58a4735913511"
RT_ID = "core:dnd2024"
EXT_RT_ID = "community:tide"
BASE_PACK_ID = "core-base-pack"
EXT_PACK_ID = "harbor-backgrounds"
MISSING_PACK_ID = "missing-pack"
MECH_PACK_ID = "ember-aura"
UNRELATED_PACK_ID = "later-global-pack"


def _tree_sha256(root: Path) -> dict[str, str]:
    """Return a sorted relative-path -> sha256 map for every regular file under ``root``."""
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def _write_pack(plugins_root: Path, pack_id: str, *, version: str = "1.0.0") -> None:
    d = plugins_root / pack_id
    cat = d / "packs" / "dnd2024"
    cat.mkdir(parents=True, exist_ok=True)
    (d / "plugin.json").write_text(
        json.dumps(
            {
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
        ),
        encoding="utf-8",
    )
    (d / "config.schema.json").write_text(
        json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": True}}}),
        encoding="utf-8",
    )
    (cat / "backgrounds.json").write_text("[]", encoding="utf-8")


def _make_host(root: Path, *pack_ids: str, explicit_only: tuple[str, ...] = ()) -> PluginHost:
    plugins_root = root / "plugins"
    for pid in pack_ids:
        _write_pack(plugins_root, pid)
    host = PluginHost(plugins_root, root / "data")
    host.discover()
    for pid in pack_ids:
        host.plugins[pid].status = "enabled"
        host.plugins[pid].config["enabled"] = True
    for pid in explicit_only:
        host.set_availability_scope(pid, "explicit_games_only")
    return host


def _bind_runtime(inst: GameInstance, runtime_id: str = RT_ID) -> None:
    inst.modules["ruleset_runtime"]["binding"] = {
        "id": runtime_id,
        "version": 1,
        "content_version": "1",
        "state_schema_version": 1,
    }


def _pack_entry(host: PluginHost, pid: str) -> dict[str, str]:
    return {
        "version": str(host.plugins[pid].manifest["version"]),
        "digest": lock_svc.package_semantic_digest(host.plugins[pid]),
    }


async def _save_state_json_with_schema(registry: GameRegistry, inst: GameInstance, schema_version: int) -> Path:
    """Persist ``inst`` via real ``GameRegistry.save`` and stamp exact synthetic schema version."""
    await registry.save(inst)
    path = registry.save_package_state_path(inst.game_key)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["instance_schema_version"] = schema_version
    raw = json.dumps(payload, ensure_ascii=False, indent=2)
    path.write_text(raw, encoding="utf-8")
    backup_path = path.with_name("state.backup.json")
    if backup_path.exists():
        backup_path.write_text(raw, encoding="utf-8")
    return path


async def _build_six_synthetic_samples(data_dir: Path, host: PluginHost) -> dict[str, tuple[str, str, str]]:
    """Create the 6 SYNTHETIC G03 save samples inside ``data_dir``."""
    registry = GameRegistry(data_dir / "saves")
    keys: dict[str, tuple[str, str, str]] = {
        "legacy_unlocked": ("web", "g03-legacy-unlocked", "gm"),
        "legacy_locked_healthy": ("web", "g03-legacy-locked-ok", "gm"),
        "legacy_locked_drifted": ("web", "g03-legacy-locked-drift", "gm"),
        "external_runtime": ("web", "g03-external-rt", "gm"),
        "legacy_private_mechanics": ("web", "g03-legacy-mech", "gm"),
        "explicit_v49": ("web", "g03-explicit-v49", "gm"),
    }

    # 1. Legacy v48, unlocked (no content_pack_lock, no module_selection).
    inst1 = GameInstance(game_key=keys["legacy_unlocked"])
    inst1.world_id = "greymoor"
    inst1.world_name = "Greymoor"
    inst1.gm_uid = "gm-1"
    _bind_runtime(inst1, RT_ID)
    await _save_state_json_with_schema(registry, inst1, 48)

    # 2. Legacy v48, healthy content_pack_lock created via real rebase_lock (stamp_fingerprint).
    inst2 = GameInstance(game_key=keys["legacy_locked_healthy"])
    inst2.world_id = "greymoor"
    inst2.world_name = "Greymoor"
    inst2.gm_uid = "gm-1"
    _bind_runtime(inst2, RT_ID)
    pkgs2 = {BASE_PACK_ID: _pack_entry(host, BASE_PACK_ID)}
    lock_mod.rebase_lock(inst2, pkgs2, RT_ID)
    await _save_state_json_with_schema(registry, inst2, 48)

    # 3. Legacy v48, drifted content_pack_lock created via real rebase_lock pointing to MISSING_PACK_ID.
    inst3 = GameInstance(game_key=keys["legacy_locked_drifted"])
    inst3.world_id = "greymoor"
    inst3.world_name = "Greymoor"
    inst3.gm_uid = "gm-1"
    _bind_runtime(inst3, RT_ID)
    pkgs3 = {
        MISSING_PACK_ID: {
            "version": "1.0.0",
            "digest": "sha256:" + hashlib.sha256(b"missing-pack-v1").hexdigest(),
        }
    }
    lock_mod.rebase_lock(inst3, pkgs3, RT_ID)
    await _save_state_json_with_schema(registry, inst3, 48)

    # 4. External runtime v48 save (bound to community:tide).
    inst4 = GameInstance(game_key=keys["external_runtime"])
    inst4.world_id = "tidewatch"
    inst4.world_name = "Tidewatch"
    inst4.gm_uid = "gm-1"
    _bind_runtime(inst4, EXT_RT_ID)
    await _save_state_json_with_schema(registry, inst4, 48)

    # 5. Legacy v48 save carrying valid private modules['mechanics'] state + digest.
    inst5 = GameInstance(game_key=keys["legacy_private_mechanics"])
    inst5.world_id = "emberhold"
    inst5.world_name = "Emberhold"
    inst5.gm_uid = "gm-1"
    _bind_runtime(inst5, RT_ID)
    scopes = {"game": {"omen": 3, "charges": 2}}
    inst5.modules[mech_state.MODULE_NAME] = {
        MECH_PACK_ID: {
            "aura_tracker": {
                "schema_version": mech_state.SLOT_SCHEMA_VERSION,
                "state_schema_version": 1,
                "digest": mech_state.pack_state_digest(scopes),
                "scopes": scopes,
            }
        }
    }
    await _save_state_json_with_schema(registry, inst5, 48)

    # 6. Explicit v49 save with paired module_selection + content_pack_lock.
    inst6 = GameInstance(game_key=keys["explicit_v49"])
    inst6.world_id = "harbor"
    inst6.world_name = "Harbor"
    inst6.gm_uid = "gm-1"
    _bind_runtime(inst6, RT_ID)
    selected = (BASE_PACK_ID, EXT_PACK_ID)
    pkgs6 = {pid: _pack_entry(host, pid) for pid in selected}
    pair = sel_mod.build_explicit_slots(
        runtime_id=RT_ID,
        requested=list(selected),
        closure=[{"id": pid, "reason": "requested"} for pid in selected],
        packages=pkgs6,
    )
    inst6.modules[sel_mod.MODULE_NAME] = deepcopy(pair["module_selection"])
    inst6.modules[lock_mod.MODULE_NAME] = deepcopy(pair["content_pack_lock"])
    await _save_state_json_with_schema(registry, inst6, CURRENT_INSTANCE_SCHEMA_VERSION)

    return keys


def _wire_real_lock_service(monkeypatch: pytest.MonkeyPatch, host: PluginHost) -> None:
    """Wire real ``setup_content_pack_lock`` using ``host`` global/all plugins (no fake stubs)."""
    monkeypatch.setattr(lock_svc, "_service_get_runtimes", lock_svc._service_get_runtimes)
    monkeypatch.setattr(lock_svc, "_service_all_runtimes", lock_svc._service_all_runtimes)
    monkeypatch.setattr(lock_svc, "_service_default_rt", lock_svc._service_default_rt)
    monkeypatch.setattr(lock_svc, "_service_revision_provider", lock_svc._service_revision_provider)
    monkeypatch.setattr(lock_svc, "_service_composition_checker", lock_svc._service_composition_checker)
    monkeypatch.setattr(lock_mod, "_inventory_provider", lock_mod._inventory_provider)
    monkeypatch.setattr(lock_mod, "_environment_drift_provider", lock_mod._environment_drift_provider)
    monkeypatch.setattr(lock_mod, "_composition_checker", lock_mod._composition_checker)
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )


def _snapshot_instances(registry: GameRegistry, keys: dict[str, tuple[str, str, str]]) -> dict[str, dict[str, Any]]:
    snap: dict[str, dict[str, Any]] = {}
    for label, gk in keys.items():
        inst = registry.get(gk)
        assert inst is not None, f"missing recovered instance {label}"
        sel = sel_mod.inspect_selection(inst)
        status = lock_mod.evaluate(inst)
        lock_slot = inst.modules.get(lock_mod.MODULE_NAME)
        snap[label] = {
            "mode": sel["mode"],
            "selected_ids": list(sel.get("selected_ids") or []),
            "locked": bool(status.get("locked")),
            "has_lock": isinstance(lock_slot, dict),
            "lock_fingerprint": lock_slot.get("stamp_fingerprint") if isinstance(lock_slot, dict) else None,
            "runtime_id": (inst.modules.get("ruleset_runtime") or {}).get("binding", {}).get("id"),
            "mechanics": deepcopy(inst.modules.get(mech_state.MODULE_NAME)),
        }
    return snap


@pytest.mark.asyncio
async def test_g03_readonly_preview_preserves_source_bytes_and_never_restamps_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All 6 synthetic samples stay byte-identical under read-only preview & drifted locks stay blocked."""
    host = _make_host(tmp_path / "env", BASE_PACK_ID, EXT_PACK_ID, explicit_only=(EXT_PACK_ID,))

    # Build the 6 raw synthetic fixtures BEFORE wiring live inventory so legacy_unlocked
    # genuinely persists without a content_pack_lock slot (simulating a pre-lock v48 save).
    monkeypatch.setattr(lock_mod, "_inventory_provider", None)
    monkeypatch.setattr(lock_mod, "_environment_drift_provider", None)
    monkeypatch.setattr(lock_mod, "_composition_checker", None)

    source_dir = tmp_path / "source_data"
    work_dir = tmp_path / "work_copy_data"
    keys = await _build_six_synthetic_samples(source_dir, host)
    _wire_real_lock_service(monkeypatch, host)
    source_before = _tree_sha256(source_dir)

    shutil.copytree(source_dir, work_dir)
    work_before = _tree_sha256(work_dir)

    registry = GameRegistry(work_dir / "saves")
    recovered = await registry.recover_all()
    assert len(recovered) == 6

    meta_rows = {row["game_key"]: row for row in persistence.scan_save_metadata(registry)}
    assert len(meta_rows) == 6

    # 1. legacy_unlocked
    i1 = registry.get(keys["legacy_unlocked"])
    assert i1 is not None
    assert sel_mod.inspect_selection(i1)["mode"] == sel_mod.MODE_LEGACY
    assert lock_mod.evaluate(i1)["locked"] is False
    assert lock_mod.MODULE_NAME not in i1.modules
    assert sel_mod.MODULE_NAME not in i1.modules
    assert repair_mod.repair_preview(i1)["recovery_hint_code"] == "none"

    # 2. legacy_locked_healthy
    i2 = registry.get(keys["legacy_locked_healthy"])
    assert i2 is not None
    assert sel_mod.inspect_selection(i2)["mode"] == sel_mod.MODE_LEGACY
    assert lock_mod.evaluate(i2)["locked"] is False
    assert sel_mod.MODULE_NAME not in i2.modules
    assert repair_mod.repair_preview(i2)["recovery_hint_code"] == "none"

    # 3. legacy_locked_drifted (must stay locked & never silently restamped clean)
    i3 = registry.get(keys["legacy_locked_drifted"])
    assert i3 is not None
    assert sel_mod.inspect_selection(i3)["mode"] == sel_mod.MODE_LEGACY
    ev3 = lock_mod.evaluate(i3)
    assert ev3["locked"] is True
    rp3 = repair_mod.repair_preview(i3)
    assert rp3["missing_ids"] == [MISSING_PACK_ID]
    assert rp3["restamp_allowed"] is False

    # 4. external_runtime
    i4 = registry.get(keys["external_runtime"])
    assert i4 is not None
    assert i4.modules["ruleset_runtime"]["binding"]["id"] == EXT_RT_ID
    assert sel_mod.inspect_selection(i4)["mode"] == sel_mod.MODE_LEGACY
    assert lock_mod.evaluate(i4)["locked"] is False

    # 5. legacy_private_mechanics (validated via real mechanics load_pack_state)
    i5 = registry.get(keys["legacy_private_mechanics"])
    assert i5 is not None
    mech_slot = i5.modules[mech_state.MODULE_NAME][MECH_PACK_ID]["aura_tracker"]
    loaded_mech = mech_state.load_pack_state(i5, MECH_PACK_ID, "aura_tracker", state_schema_version=1)
    assert loaded_mech.scopes == {"game": {"omen": 3, "charges": 2}}
    assert loaded_mech.digest == mech_slot["digest"]
    assert loaded_mech.digest == mech_state.pack_state_digest(loaded_mech.scopes)
    assert sel_mod.inspect_selection(i5)["mode"] == sel_mod.MODE_LEGACY

    # 6. explicit_v49
    i6 = registry.get(keys["explicit_v49"])
    assert i6 is not None
    sel6 = sel_mod.inspect_selection(i6)
    assert sel6["mode"] == sel_mod.MODE_EXPLICIT
    assert sorted(sel6["selected_ids"]) == sorted([BASE_PACK_ID, EXT_PACK_ID])
    assert lock_mod.evaluate(i6)["locked"] is False
    assert repair_mod.repair_preview(i6)["recovery_hint_code"] == "none"

    # Source and copy remain byte-identical after read-only load, scan, and repair preview.
    assert _tree_sha256(source_dir) == source_before
    assert _tree_sha256(work_dir) == work_before

    # Verify real stamp_fingerprint keys exist and are sha256 digests (never None).
    for locked_inst in (i2, i3, i6):
        fp_val = locked_inst.modules[lock_mod.MODULE_NAME].get("stamp_fingerprint")
        assert isinstance(fp_val, str) and fp_val.startswith("sha256:")

    # Attempting restamp on drifted save with stale fingerprint must fail closed (409 STALE_GUARD)
    # without clearing the missing pack reference or mutating disk bytes.
    status_code, res = await lock_svc.restamp_game_lock(
        i3,
        registry.save,
        "sha256:stale-fingerprint",
        get_instance=lambda: i3,
    )
    assert status_code == 409
    assert res["ok"] is False
    assert res["error_code"] == "STALE_GUARD"
    assert MISSING_PACK_ID in i3.modules[lock_mod.MODULE_NAME]["packages"]
    assert _tree_sha256(work_dir) == work_before

    # Also verify explicit v49 save with a disabled/missing selected pack refuses restamp even
    # with the EXACT current stamp_fingerprint (409 RUN_READ_ONLY, zero disk mutation).
    host.plugins[EXT_PACK_ID].status = "disabled"
    lock_svc.clear_digest_cache()
    ev6_missing = lock_mod.evaluate(i6)
    assert ev6_missing["locked"] is True
    rp6_missing = repair_mod.repair_preview(i6)
    assert rp6_missing["restamp_allowed"] is False
    assert EXT_PACK_ID in rp6_missing["missing_ids"]
    sc6, res6 = await lock_svc.restamp_game_lock(
        i6,
        registry.save,
        str(ev6_missing["stamp_fingerprint"]),
        get_instance=lambda: i6,
    )
    assert sc6 == 409
    assert res6["ok"] is False
    assert res6["error_code"] == "RUN_READ_ONLY"
    assert EXT_PACK_ID in i6.modules[lock_mod.MODULE_NAME]["packages"]
    assert EXT_PACK_ID in i6.modules[sel_mod.MODULE_NAME]["package_ids"]
    assert _tree_sha256(work_dir) == work_before
    host.plugins[EXT_PACK_ID].status = "enabled"
    lock_svc.clear_digest_cache()


@pytest.mark.asyncio
async def test_g03_full_backup_pre_snapshot_failure_and_mid_restore_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pre-restore snapshot failure and mid-restore write failure leave live data byte-identical."""
    host = _make_host(tmp_path / "env", BASE_PACK_ID, EXT_PACK_ID)
    source_dir = tmp_path / "source_data"
    live_dir = tmp_path / "live_data"
    await _build_six_synthetic_samples(source_dir, host)
    shutil.copytree(source_dir, live_dir)

    archive_bytes, _summary, _filename = FullBackupService(source_dir).export_full_backup()

    # Mutate live_dir marker file so a partial restore would visibly diverge.
    marker = live_dir / "saves" / "live_marker.json"
    marker.write_text(json.dumps({"marker": "before-restore"}), encoding="utf-8")
    live_before = _tree_sha256(live_dir)

    svc = FullBackupService(live_dir)

    # Subcase A: pre-restore snapshot fails -> nothing in live_dir changes.
    def _fail_pre_snapshot(self: FullBackupService) -> str:
        raise OSError("simulated disk full during pre-restore snapshot")

    monkeypatch.setattr(FullBackupService, "_write_pre_restore_snapshot", _fail_pre_snapshot)
    with pytest.raises(OSError, match="disk full"):
        svc.restore_full_backup(archive_bytes)
    assert _tree_sha256(live_dir) == live_before

    # Subcase B: mid-restore write fails after touching earlier files -> atomic rollback.
    monkeypatch.undo()
    real_write = FullBackupService._write_file_atomic
    calls = {"n": 0}

    def _fail_on_third(src: Path, dst: Path) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("simulated interrupted write")
        real_write(src, dst)

    monkeypatch.setattr(FullBackupService, "_write_file_atomic", staticmethod(_fail_on_third))
    with pytest.raises(HandoffError) as exc_info:
        svc.restore_full_backup(archive_bytes)
    assert exc_info.value.code == "backup_restore_failed"
    assert exc_info.value.status == 500
    assert calls["n"] >= 3

    # Exclude the pre_restore_*.dfbackup.zip snapshot directory created before Phase 4.
    after_no_backups = {
        rel: digest
        for rel, digest in _tree_sha256(live_dir).items()
        if not rel.startswith("full_backups/")
    }
    assert after_no_backups == live_before
    assert not list(live_dir.rglob("*.restore.tmp"))
    assert list((live_dir / "full_backups").glob("pre_restore_*.dfbackup.zip"))


@pytest.mark.asyncio
async def test_g03_idempotent_double_restore_and_cold_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Restoring twice, refreshing runtime, and cold-restarting yield identical save projections."""
    host = _make_host(tmp_path / "env", BASE_PACK_ID, EXT_PACK_ID, explicit_only=(EXT_PACK_ID,))
    monkeypatch.setattr(lock_mod, "_inventory_provider", None)
    monkeypatch.setattr(lock_mod, "_environment_drift_provider", None)
    monkeypatch.setattr(lock_mod, "_composition_checker", None)

    source_dir = tmp_path / "source_data"
    live_dir = tmp_path / "live_data"
    keys = await _build_six_synthetic_samples(source_dir, host)
    _wire_real_lock_service(monkeypatch, host)
    archive_bytes, _summary, _filename = FullBackupService(source_dir).export_full_backup()

    svc = FullBackupService(live_dir)
    registry = GameRegistry(live_dir / "saves")

    # Restore #1 + runtime refresh
    r1 = svc.restore_full_backup(archive_bytes)
    assert r1["ok"] is True
    ref1 = await refresh_runtime_after_restore(
        data_dir=live_dir,
        rules_dir=tmp_path / "rules",
        worlds_dir=tmp_path / "worlds",
        registry=registry,
        lorebook=SimpleNamespace(reload=lambda: None),
        memory=SimpleNamespace(reload=lambda: None),
        config_state={},
        refresh_content_sources=lambda: None,
    )
    assert ref1["recovered_games"] == 6
    assert ref1["cache_cleared"] is True
    snap1 = _snapshot_instances(registry, keys)

    # Restore #2 (idempotent re-execution) + runtime refresh
    r2 = svc.restore_full_backup(archive_bytes)
    assert r2["ok"] is True
    ref2 = await refresh_runtime_after_restore(
        data_dir=live_dir,
        rules_dir=tmp_path / "rules",
        worlds_dir=tmp_path / "worlds",
        registry=registry,
        lorebook=SimpleNamespace(reload=lambda: None),
        memory=SimpleNamespace(reload=lambda: None),
        config_state={},
        refresh_content_sources=lambda: None,
    )
    assert ref2["recovered_games"] == 6
    snap2 = _snapshot_instances(registry, keys)
    assert snap2 == snap1

    # Cold restart (clear memory + recover from disk)
    registry.clear()
    await registry.recover_all()
    snap3 = _snapshot_instances(registry, keys)
    assert snap3 == snap1
    assert snap1["explicit_v49"]["lock_fingerprint"].startswith("sha256:")
    assert snap1["legacy_locked_healthy"]["lock_fingerprint"].startswith("sha256:")
    assert snap1["legacy_locked_drifted"]["lock_fingerprint"].startswith("sha256:")
    assert snap3["legacy_locked_drifted"]["locked"] is True
    assert snap3["explicit_v49"]["mode"] == sel_mod.MODE_EXPLICIT


@pytest.mark.asyncio
async def test_g03_feature_gate_off_blocks_new_explicit_while_protecting_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With DICEFRAME_MODULE_SELECTION_CREATE=0, new explicit creates return 403 and existing saves stay protected."""
    monkeypatch.setenv("DICEFRAME_MODULE_SELECTION_CREATE", "0")
    host = _make_host(tmp_path / "env", BASE_PACK_ID, EXT_PACK_ID, explicit_only=(EXT_PACK_ID,))
    monkeypatch.setattr(lock_mod, "_inventory_provider", None)
    monkeypatch.setattr(lock_mod, "_environment_drift_provider", None)
    monkeypatch.setattr(lock_mod, "_composition_checker", None)

    data_dir = tmp_path / "data"
    keys = await _build_six_synthetic_samples(data_dir, host)
    _wire_real_lock_service(monkeypatch, host)
    registry = GameRegistry(data_dir / "saves")
    await registry.recover_all()

    # 1. Attempting a new explicit create fails closed with HTTP 403 MODULE_SELECTION_CREATE_DISABLED.
    from src.webui.services.module_selection_creation import ExplicitSelectionCoordinator

    coordinator = ExplicitSelectionCoordinator(
        preview_dependencies=SimpleNamespace(),
        preview_fn=lambda *_a, **_kw: {"ok": False},
        entries_for_scope=lambda _pids, _rt: {},
        gate=None,
    )
    assert coordinator.gate_enabled() is False
    deps = SimpleNamespace(
        handler=SimpleNamespace(),
        registry=registry,
        plugin_host=host,
        explicit_selection=coordinator,
        parse_game_key=lambda k: tuple(k.split("|")),
        load_world_template=lambda *_a, **_kw: {},
    )
    create_res = await game_lifecycle.create_game(
        deps,
        world_id="greymoor",
        game_name="g03-new-blocked",
        group_name="g03-new-blocked",
        rule_id="dnd2024",
        language="en",
        players=[],
        module_selection={"schema_version": 1, "requested": [BASE_PACK_ID]},
        selection_revision="rev-dummy",
        creation_request_id="creq-g03-blocked",
    )
    assert create_res["ok"] is False
    assert create_res["error_code"] == "MODULE_SELECTION_CREATE_DISABLED"
    assert _lifecycle_status(create_res) == 403
    assert len(list((data_dir / "saves").iterdir())) == 6

    # 2. All 5 legacy saves stay legacy (no backfilled module_selection).
    for label in (
        "legacy_unlocked",
        "legacy_locked_healthy",
        "legacy_locked_drifted",
        "external_runtime",
        "legacy_private_mechanics",
    ):
        inst = registry.get(keys[label])
        assert inst is not None
        assert sel_mod.MODULE_NAME not in inst.modules

    # 3. Adding a new global pack UNRELATED_PACK_ID triggers patch_added on legacy_locked_healthy
    # while explicit_v49 remains completely isolated (locked=False, diffs=[]).
    _write_pack(tmp_path / "env" / "plugins", UNRELATED_PACK_ID)
    host.discover()
    host.plugins[UNRELATED_PACK_ID].status = "enabled"
    host.plugins[UNRELATED_PACK_ID].config["enabled"] = True
    lock_svc.clear_digest_cache()

    legacy_ok = registry.get(keys["legacy_locked_healthy"])
    assert legacy_ok is not None
    ev_legacy = lock_mod.evaluate(legacy_ok)
    assert ev_legacy["locked"] is True
    assert any(
        d.get("id") == UNRELATED_PACK_ID and d.get("change") == "patch_added"
        for d in ev_legacy["diffs"]
    )

    exp = registry.get(keys["explicit_v49"])
    assert exp is not None
    sel_exp = sel_mod.inspect_selection(exp)
    assert sel_exp["mode"] == sel_mod.MODE_EXPLICIT
    assert UNRELATED_PACK_ID not in sel_exp["selected_ids"]
    ev_exp = lock_mod.evaluate(exp)
    assert ev_exp["locked"] is False
    assert ev_exp["diffs"] == []

    host.plugins[EXT_PACK_ID].status = "disabled"
    lock_svc.clear_digest_cache()
    assert lock_mod.evaluate(exp)["locked"] is True


@pytest.mark.asyncio
async def test_g03_v48_baseline_reader_fence_rejects_v49_and_reads_v48(tmp_path: Path) -> None:
    """Real v48 migration logic from baseline commit 6cb0c9ea1 rejects v49 explicit saves without modifying bytes."""
    host = _make_host(tmp_path / "env", BASE_PACK_ID, EXT_PACK_ID)
    data_dir = tmp_path / "data"
    keys = await _build_six_synthetic_samples(data_dir, host)
    registry = GameRegistry(data_dir / "saves")

    v48_path = registry.save_package_state_path(keys["legacy_unlocked"])
    v49_path = registry.save_package_state_path(keys["explicit_v49"])
    v48_sha_before = hashlib.sha256(v48_path.read_bytes()).hexdigest()
    v49_sha_before = hashlib.sha256(v49_path.read_bytes()).hexdigest()

    v48_source = subprocess.check_output(
        ["git", "-C", str(REPO_ROOT), "show", f"{BASELINE_V48_COMMIT}:src/migrations/instance.py"],
        text=True,
        encoding="utf-8",
    )
    # Execute the baseline v48 module source inside an isolated namespace in a clean subprocess.
    probe = r"""
import json, sys, types
from pathlib import Path
# Pre-import current migrations package cleanly so shared compat modules are initialized.
import src.migrations.instance  # noqa: F401
v48_src = sys.stdin.read()
v48_mod = types.ModuleType("v48_instance_migrations")
exec(compile(v48_src, "6cb0c9ea1:src/migrations/instance.py", "exec"), v48_mod.__dict__)
assert v48_mod.CURRENT_INSTANCE_SCHEMA_VERSION == 48
v48_payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
v49_payload = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
res_v48 = v48_mod.migrate_game_state_payload(v48_payload)
assert res_v48["instance_schema_version"] == 48
rejected = False
try:
    v48_mod.migrate_game_state_payload(v49_payload)
except ValueError as exc:
    rejected = "unsupported game instance schema version: 49" in str(exc)
assert rejected, "v48 baseline failed to reject v49 explicit save"
print("V48_READER_FENCE_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-c", probe, str(v48_path), str(v49_path)],
        input=v48_source,
        text=True,
        encoding="utf-8",
        capture_output=True,
        cwd=str(REPO_ROOT),
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    assert "V48_READER_FENCE_OK" in proc.stdout

    # Current v49 reader accepts v49 cleanly and source bytes remain untouched.
    v49_loaded = migrate_game_state_payload(json.loads(v49_path.read_text(encoding="utf-8")))
    assert v49_loaded["instance_schema_version"] == CURRENT_INSTANCE_SCHEMA_VERSION
    assert hashlib.sha256(v48_path.read_bytes()).hexdigest() == v48_sha_before
    assert hashlib.sha256(v49_path.read_bytes()).hexdigest() == v49_sha_before
