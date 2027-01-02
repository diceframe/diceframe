"""Explicit per-save module_selection reader and content-pack lock consistency tests.

All fixtures are synthetic (programmatic instances and fake package entries);
none of the fixtures are real exported user saves.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import zipfile

import pytest

from src.content_modules.module_selection import SelectionResult
from src.engine import module_hooks
from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.engine.module_state import ModuleStateError, ensure_module_states
from src.engine.modules import content_pack_lock as lock_mod
from src.engine.modules import module_selection as sel_mod
from src.migrations.instance import CURRENT_INSTANCE_SCHEMA_VERSION, migrate_game_state_payload
from src.webui.services import content_pack_lock as lock_svc

RT_ID = "core:dnd2024"


def _digest_seed(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _entries(*ids: str, version: str = "1.0.0") -> dict[str, dict[str, str]]:
    return {pid: {"version": version, "digest": _digest_seed(pid)} for pid in sorted(ids)}


def _closure(*ids: str, reason: str = "requested") -> list[dict]:
    return [{"id": pid, "reason": reason} for pid in sorted(ids)]


def _make_instance(suffix: str = "1", rt: str = RT_ID) -> GameInstance:
    inst = GameInstance(game_key=("web", "modsel", suffix))
    inst.modules["ruleset_runtime"]["binding"] = {
        "id": rt, "version": 1, "content_version": "1", "state_schema_version": 1,
    }
    return inst


def _explicit_instance(
    ids: tuple[str, ...] = ("p1",),
    *,
    requested: tuple[str, ...] | None = None,
    suffix: str = "1",
    closure: list[dict] | None = None,
) -> GameInstance:
    inst = _make_instance(suffix)
    req = list(ids if requested is None else requested)
    closure_rows = closure if closure is not None else _closure(*ids)
    slots = sel_mod.build_explicit_slots(
        runtime_id=RT_ID,
        requested=req,
        closure=closure_rows,
        packages=_entries(*ids),
    )
    inst.modules.update(deepcopy(slots))
    return inst


@pytest.fixture
def lock_env(monkeypatch):
    """Controlled lock inventory + drift provider, auto-restored per test."""
    state = {
        "inventory": _entries("p1", "p_dep", "p_other"),
        "drift": [],
        "runtimes": (),
        "comp_calls": [],
        "comp_error": "",
    }

    def provider(_instance, pids):
        inv = state["inventory"]
        return {pid: dict(row) for pid, row in inv.items() if pids is None or pid in pids}

    monkeypatch.setattr(lock_mod, "_inventory_provider", provider)
    monkeypatch.setattr(
        lock_svc, "candidate_entries",
        lambda _runtimes, _inst, _drt, pids=None: {
            pid: dict(row) for pid, row in state["inventory"].items() if pids is None or pid in pids
        },
    )
    monkeypatch.setattr(lock_mod, "_environment_drift_provider", lambda _i, _pids: list(state["drift"]))
    monkeypatch.setattr(lock_svc, "_service_get_runtimes", lambda: tuple(state["runtimes"]))
    monkeypatch.setattr(lock_svc, "_service_default_rt", lambda: RT_ID)
    monkeypatch.setattr(lock_svc, "_service_composition_checker", None)
    lock_svc.clear_digest_cache()
    yield state
    lock_svc.clear_digest_cache()


# ---------------------------------------------------------------------------
# Decision table (03.2)
# ---------------------------------------------------------------------------


def test_row1_legacy_unstamped_read_only_and_original_stamp_rule_kept(lock_env):
    inst = _make_instance("legacy-unstamped")
    before = json.dumps(inst.to_dict(), sort_keys=True)

    sel = sel_mod.inspect_selection(inst)
    assert sel["mode"] == "legacy" and sel["present"] is False and sel["locked"] is False
    ev = lock_mod.evaluate(inst)
    assert ev["stamped"] is False and ev["locked"] is False
    sel_mod.require_writable(inst)
    assert inst.run_writable() is True
    assert lock_mod.MODULE_NAME not in inst.modules
    assert json.dumps(inst.to_dict(), sort_keys=True) == before

    # Original first-write lazy stamp rule for legacy saves is unchanged.
    module_hooks.run(module_hooks.SAVE_BEFORE_PERSIST, inst)
    assert lock_mod.MODULE_NAME in inst.modules
    assert sel_mod.MODULE_NAME not in inst.modules
    assert "selection_digest" not in inst.modules[lock_mod.MODULE_NAME]


def test_row2_legacy_valid_lock_drift_and_restamp_preserved(lock_env):
    inst = _make_instance("legacy-stamped")
    lock_mod.rebase_lock(inst, _entries("p1"))
    before_modules = deepcopy(inst.modules)

    assert sel_mod.inspect_selection(inst)["mode"] == "legacy"
    assert lock_mod.evaluate(inst)["locked"] is False
    # Lock never masquerades as a hand-picked selection; inspect never writes slots.
    assert sel_mod.MODULE_NAME not in inst.modules
    assert inst.modules == before_modules

    # Legacy drift still locks and legacy GM restamp still recovers.
    lock_env["inventory"]["p1"]["version"] = "2.0.0"
    assert lock_mod.evaluate(inst)["locked"] is True

    import asyncio

    async def _restamp():
        async def save_fn(saved):
            assert saved is inst

        return await lock_svc.restamp_game_lock(
            inst, save_fn, lock_mod.evaluate(inst)["stamp_fingerprint"],
        )

    status, body = asyncio.run(_restamp())
    assert status == 200 and body["ok"] is True
    assert lock_mod.evaluate(inst)["locked"] is False
    assert sel_mod.MODULE_NAME not in inst.modules
    assert "selection_digest" not in inst.modules[lock_mod.MODULE_NAME]


def test_row3_legacy_corrupt_lock_protected_and_original_recovery_allowed(lock_env):
    import asyncio

    inst = _make_instance("legacy-corrupt")
    inst.modules[lock_mod.MODULE_NAME] = {"schema_version": 1, "packages": {}}
    raw_before = deepcopy(inst.modules[lock_mod.MODULE_NAME])

    sel = sel_mod.inspect_selection(inst)
    assert sel["mode"] == "legacy" and sel["present"] is False
    ev = lock_mod.evaluate(inst)
    assert ev["stamped"] is True and ev["locked"] is True
    assert any(d["change"] == "stamp_invalid" for d in ev["diffs"])
    assert inst.run_writable() is False
    assert inst.modules[lock_mod.MODULE_NAME] == raw_before

    async def _restamp():
        return await lock_svc.restamp_game_lock(inst, _noop_save, ev["stamp_fingerprint"])

    status, _body = asyncio.run(_restamp())
    assert status == 200
    assert lock_mod.evaluate(inst)["locked"] is False
    assert sel_mod.MODULE_NAME not in inst.modules


async def _noop_save(_instance):
    return None


def test_row4_explicit_empty_requested_keeps_closure_and_never_all_enabled(lock_env):
    lock_env["inventory"]["adv_owner"] = _entries("adv_owner")["adv_owner"]
    inst = _explicit_instance(
        ("adv_owner",), requested=(), suffix="explicit-empty",
        closure=[{"id": "adv_owner", "reason": "adventure_owner"}],
    )
    sel = sel_mod.inspect_selection(inst)
    assert sel["mode"] == "explicit" and sel["locked"] is False
    assert sel["requested"] == [] and sel["selected_ids"] == ["adv_owner"]
    assert lock_mod.evaluate(inst)["locked"] is False
    assert inst.run_writable() is True

    # Adding unrelated globally enabled packs does not expand an explicit empty selection.
    lock_env["inventory"]["p_other"] = _entries("p_other")["p_other"]
    lock_env["drift"] = [{"id": "p_other", "change": "patch_added", "actual_version": "1.0.0"}]
    assert lock_mod.evaluate(inst)["locked"] is False
    assert lock_mod.evaluate(inst)["module_selection"]["selected_ids"] == ["adv_owner"]
    assert inst.modules[sel_mod.MODULE_NAME]["requested"] == []

    # Empty lock domain cannot be expressed by the legacy non-empty stamp format:
    # refuse to fabricate a placeholder entry instead of stuffing a fake lock.
    with pytest.raises(ModuleStateError):
        sel_mod.build_explicit_slots(
            runtime_id=RT_ID, requested=[], closure=[], packages={},
        )


def test_row5_explicit_closure_matches_b02_and_selected_drift_recovers(lock_env):
    closure = [
        {"id": "p_dep", "reason": "dependency", "required_by": ["p1"]},
        {"id": "p1", "reason": "requested"},
    ]
    inst = _explicit_instance(
        ("p1", "p_dep"), requested=("p1",), suffix="closure", closure=closure,
    )
    assert sel_mod.inspect_selection(inst)["mode"] == "explicit"

    ok_result = SelectionResult(
        ok=True,
        ordered=(
            {"id": "p_dep", "reason": "dependency", "required_by": ["p1"]},
            {"id": "p1", "reason": "requested"},
        ),
    )
    assert sel_mod.closure_matches_selection(inst.modules[sel_mod.MODULE_NAME], ok_result) is True
    wrong_result = SelectionResult(ok=True, ordered=({"id": "p1", "reason": "requested"},))
    assert sel_mod.closure_matches_selection(inst.modules[sel_mod.MODULE_NAME], wrong_result) is False

    # Selected dependency disabled -> locked; original restored -> unlocked without restamp.
    del lock_env["inventory"]["p_dep"]
    ev_missing = lock_mod.evaluate(inst)
    assert ev_missing["locked"] is True
    assert any(d["id"] == "p_dep" and d["change"] == "not_enabled" for d in ev_missing["diffs"])
    assert inst.run_writable() is False

    lock_env["inventory"]["p_dep"] = _entries("p_dep")["p_dep"]
    assert lock_mod.evaluate(inst)["locked"] is False
    assert inst.run_writable() is True

    # Unrelated package drift diffs never lock an explicit selection (V17).
    lock_env["drift"] = [{"id": "p_unrelated", "change": "patch_added", "actual_version": "9.9.9"}]
    assert lock_mod.evaluate(inst)["locked"] is False


@pytest.mark.parametrize("bad_slot", [None, "corrupt-string", [1, 2], 42])
def test_non_dict_selection_survives_load_save_and_blocks_writes(lock_env, bad_slot):
    inst = _explicit_instance(("p1",), suffix="nondict")
    inst.modules[sel_mod.MODULE_NAME] = bad_slot
    normalized = ensure_module_states(deepcopy(inst.modules))
    assert sel_mod.MODULE_NAME in normalized and normalized[sel_mod.MODULE_NAME] == bad_slot

    restored = GameInstance.from_dict(inst.to_dict())
    assert sel_mod.MODULE_NAME in restored.modules
    assert restored.modules[sel_mod.MODULE_NAME] == bad_slot
    assert restored.to_dict()["modules"][sel_mod.MODULE_NAME] == bad_slot

    sel = sel_mod.inspect_selection(restored)
    assert sel["mode"] == "protected_invalid" and sel["locked"] is True
    assert lock_mod.evaluate(restored)["locked"] is True
    assert restored.run_writable() is False
    with pytest.raises(ModuleStateError):
        sel_mod.require_writable(restored)


@pytest.mark.parametrize("missing_key", sorted([
    "schema_version", "composition_policy_version", "runtime_id", "requested",
    "closure", "package_ids", "lock_fingerprint", "record_digest",
]))
def test_each_required_selection_key_deletion_blocks_and_preserves(lock_env, missing_key):
    inst = _explicit_instance(("p1",), suffix=f"del-{missing_key}")
    before = deepcopy(inst.modules)
    del inst.modules[sel_mod.MODULE_NAME][missing_key]
    after_expected = deepcopy(inst.modules)

    sel = sel_mod.inspect_selection(inst)
    assert sel["mode"] == "protected_invalid" and sel["locked"] is True
    assert lock_mod.evaluate(inst)["locked"] is True
    assert inst.run_writable() is False
    assert inst.modules[sel_mod.MODULE_NAME] == after_expected[sel_mod.MODULE_NAME]
    assert "content_pack_lock" in inst.modules and before[lock_mod.MODULE_NAME] is not None


@pytest.mark.parametrize("mutation", [
    "schema_unknown", "schema_bool", "policy_unknown", "digest_tamper",
    "requested_tamper", "packages_tamper", "closure_tamper", "extra_field",
    "runtime_mismatch", "lock_packages_edit", "lock_fingerprint_missing",
    "lock_digest_wrong", "lock_replaced_legacy", "lock_removed", "lock_corrupt",
])
def test_record_and_lock_contradictions_fail_closed_without_repair(lock_env, mutation):
    inst = _explicit_instance(("p1", "p_dep"), requested=("p1",), suffix=f"mut-{mutation}")
    rec = inst.modules[sel_mod.MODULE_NAME]
    lk = inst.modules[lock_mod.MODULE_NAME]

    if mutation == "schema_unknown":
        rec["schema_version"] = 99
    elif mutation == "schema_bool":
        rec["schema_version"] = True
    elif mutation == "policy_unknown":
        rec["composition_policy_version"] = 2
    elif mutation == "digest_tamper":
        rec["record_digest"] = _digest_seed("forged")
    elif mutation == "requested_tamper":
        rec["requested"] = []
    elif mutation == "packages_tamper":
        rec["package_ids"] = ["p1"]
    elif mutation == "closure_tamper":
        rec["closure"] = _closure("p1")
    elif mutation == "extra_field":
        rec["unexpected"] = True
    elif mutation == "runtime_mismatch":
        rec["runtime_id"] = "core:other"
        rec["record_digest"] = sel_mod.record_digest_of(rec)
        lk["selection_digest"] = rec["record_digest"]
    elif mutation == "lock_packages_edit":
        lk["packages"]["p1"]["version"] = "2.0.0"
    elif mutation == "lock_fingerprint_missing":
        del lk["stamp_fingerprint"]
    elif mutation == "lock_digest_wrong":
        lk["selection_digest"] = _digest_seed("other")
    elif mutation == "lock_replaced_legacy":
        lock_mod.rebase_lock(inst, _entries("p1", "p_dep"))
    elif mutation == "lock_removed":
        inst.modules.pop(lock_mod.MODULE_NAME)
    elif mutation == "lock_corrupt":
        inst.modules[lock_mod.MODULE_NAME] = {"schema_version": 1, "packages": {}}

    before = deepcopy(inst.modules)
    sel = sel_mod.inspect_selection(inst)
    assert sel["mode"] == "protected_invalid", (mutation, sel)
    assert sel["locked"] is True and sel["reasons"]
    assert lock_mod.evaluate(inst)["locked"] is True
    assert inst.run_writable() is False
    assert sel_mod.has_evidence(inst) is True
    with pytest.raises(ModuleStateError):
        sel_mod.require_writable(inst)
    # inspect/evaluate/run_writable are pure: no field repaired or erased.
    assert inst.modules == before


# ---------------------------------------------------------------------------
# Half-write and deletion matrix through real save, restart-load, and import
# ---------------------------------------------------------------------------


def _state_file(registry: GameRegistry, inst: GameInstance) -> Path:
    return registry.save_package_state_path(inst.game_key)


def _zip_of_state(state: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("state.json", json.dumps(state, ensure_ascii=False, indent=2))
    return buf.getvalue()


def _mutate_half_write(state: dict, op: str) -> None:
    modules = state["modules"]
    if op == "delete_selection":
        modules.pop(sel_mod.MODULE_NAME, None)
    elif op == "delete_required_key":
        del modules[sel_mod.MODULE_NAME]["requested"]
    elif op == "delete_lock_fingerprint":
        del modules[sel_mod.MODULE_NAME]["lock_fingerprint"]
    elif op == "delete_lock_stamp_fingerprint":
        del modules[lock_mod.MODULE_NAME]["stamp_fingerprint"]
    elif op == "replace_with_legacy_lock":
        lk = modules[lock_mod.MODULE_NAME]
        modules[lock_mod.MODULE_NAME] = {
            "schema_version": 1,
            "stamp_fingerprint": lk["stamp_fingerprint"],
            "runtime_id": lk["runtime_id"],
            "packages": lk["packages"],
        }
    elif op == "null_selection":
        modules[sel_mod.MODULE_NAME] = None
    elif op == "marker_only_no_selection_and_version_reset":
        modules.pop(sel_mod.MODULE_NAME, None)
    else:  # pragma: no cover - guard against typo in parametrization
        raise AssertionError(op)


@pytest.mark.asyncio
@pytest.mark.parametrize("op", [
    "delete_selection", "delete_required_key", "delete_lock_fingerprint",
    "delete_lock_stamp_fingerprint", "replace_with_legacy_lock", "null_selection",
])
async def test_half_write_matrix_real_save_restart_load_and_import(lock_env, tmp_path, op):
    reg = GameRegistry(tmp_path / "saves")
    inst = _explicit_instance(("p1",), suffix=f"hw-{op}")
    inst.state = inst.state
    reg.register(inst)
    async with inst.authoritative_write() as entered:
        assert entered
        await reg.save(inst)
    sp = _state_file(reg, inst)
    on_disk = json.loads(sp.read_text(encoding="utf-8"))
    assert on_disk["instance_schema_version"] == CURRENT_INSTANCE_SCHEMA_VERSION
    assert on_disk["instance_schema_version"] >= 49

    _mutate_half_write(on_disk, op)
    sp.write_text(json.dumps(on_disk, ensure_ascii=False, indent=2), encoding="utf-8")
    tampered_bytes = sp.read_bytes()

    # Fresh registry simulates a process restart reading from disk.
    reg2 = GameRegistry(tmp_path / "saves")
    loaded = await reg2.load(inst.game_key)
    assert loaded is not None
    assert sp.read_bytes() == tampered_bytes  # read never rewrites the file
    assert loaded.run_writable() is False
    assert lock_mod.evaluate(loaded)["locked"] is True

    # Raw evidence survives an in-memory snapshot/encode roundtrip unchanged.
    assert loaded.to_dict()["modules"] == loaded.modules
    for key in (sel_mod.MODULE_NAME, lock_mod.MODULE_NAME):
        assert (key in loaded.modules) == (key in on_disk["modules"])

    # Importing the damaged archive through the real import reader also protects it.
    zip_bytes = _zip_of_state(on_disk)
    imp_reg = GameRegistry(tmp_path / f"imp-saves-{op}")
    imported = await imp_reg.import_save_zip(zip_bytes)
    assert imported["ok"] is True
    imp_inst = imp_reg.get(tuple(imported["game_key"]))
    assert imp_inst is not None and imp_inst.run_writable() is False
    assert (sel_mod.MODULE_NAME in imp_inst.modules) == (sel_mod.MODULE_NAME in on_disk["modules"])


@pytest.mark.asyncio
async def test_valid_explicit_export_import_roundtrip_stays_writable(lock_env, tmp_path):
    reg = GameRegistry(tmp_path / "saves")
    inst = _explicit_instance(("p1",), suffix="export-ok")
    reg.register(inst)
    async with inst.authoritative_write() as entered:
        assert entered
        await reg.save(inst)
    state = json.loads(_state_file(reg, inst).read_text(encoding="utf-8"))

    reg2 = GameRegistry(tmp_path / "saves2")
    result = await reg2.import_save_zip(_zip_of_state(state))
    assert result["ok"] is True, result
    imported = reg2.get(tuple(result["game_key"]))
    assert imported is not None
    assert sel_mod.inspect_selection(imported)["mode"] == "explicit"
    assert lock_mod.evaluate(imported)["locked"] is False
    assert imported.run_writable() is True


# ---------------------------------------------------------------------------
# Snapshot, reset, and GM restamp contracts
# ---------------------------------------------------------------------------


def test_snapshot_restore_and_require_writable_contract(lock_env):
    inst = _explicit_instance(("p1",), suffix="snap")
    snap = sel_mod.capture_snapshot(inst)

    inst.modules.pop(sel_mod.MODULE_NAME)  # half-write: lock still carries marker
    assert lock_mod.MODULE_NAME in inst.modules
    assert inst.run_writable() is False

    sel_mod.restore_snapshot(inst, snap)
    assert sel_mod.inspect_selection(inst)["mode"] == "explicit"
    assert lock_mod.evaluate(inst)["locked"] is False

    # Snapshot is isolated from later mutations (deep copy both ways).
    inst.modules[sel_mod.MODULE_NAME]["requested"].append("mutated")
    assert snap["module_selection"]["value"]["requested"] != inst.modules[sel_mod.MODULE_NAME]["requested"]
    sel_mod.restore_snapshot(inst, snap)
    assert sel_mod.inspect_selection(inst)["mode"] == "explicit"

    # present=False restores absence rather than an empty default object.
    legacy = _make_instance("snap-legacy")
    legacy_snap = sel_mod.capture_snapshot(legacy)
    legacy.modules.update(deepcopy(inst.modules))
    sel_mod.restore_snapshot(legacy, legacy_snap)
    assert sel_mod.MODULE_NAME not in legacy.modules


def test_reset_and_new_run_keep_explicit_scope_and_preflight_blocks_half_write(lock_env):
    inst = _explicit_instance(("p1",), suffix="reset-explicit")
    lock_before = deepcopy(inst.modules[lock_mod.MODULE_NAME])
    sel_before = deepcopy(inst.modules[sel_mod.MODULE_NAME])
    # Global domain has extra packages (p_other); legacy reset would adopt them.
    module_hooks.run(module_hooks.INSTANCE_RESET, inst)
    assert inst.modules[lock_mod.MODULE_NAME] == lock_before
    assert inst.modules[sel_mod.MODULE_NAME] == sel_before

    # Production new-run hook receives a FRESH candidate (modules not pre-copied).
    candidate = _make_instance("candidate")
    candidate.instance_schema_version = 49
    module_hooks.run(module_hooks.INSTANCE_NEW_RUN, candidate, inst)
    assert candidate.modules[lock_mod.MODULE_NAME] == lock_before
    assert candidate.modules[sel_mod.MODULE_NAME] == sel_before
    assert candidate.modules["module_selection"] is not inst.modules["module_selection"]
    assert sel_mod.inspect_selection(candidate)["mode"] == "explicit"
    assert lock_mod.evaluate(candidate)["locked"] is False

    broken = _explicit_instance(("p1",), suffix="reset-broken")
    broken.modules.pop(sel_mod.MODULE_NAME)
    with pytest.raises(RuntimeError):
        module_hooks.run(module_hooks.INSTANCE_RESET_PREFLIGHT, broken)
    assert sel_mod.MODULE_NAME not in broken.modules
    assert lock_mod.MODULE_NAME in broken.modules  # preflight never clears evidence

    # Direct hook invocation without preflight on half-written source must not
    # clean evidence by stamping a fresh legacy lock onto the fresh candidate.
    fresh_cand = _make_instance("cand-from-broken")
    before_cand_lock = "content_pack_lock" in fresh_cand.modules
    with pytest.raises(RuntimeError):
        module_hooks.run(module_hooks.INSTANCE_NEW_RUN, fresh_cand, broken)
    assert ("content_pack_lock" in fresh_cand.modules) is before_cand_lock
    assert sel_mod.MODULE_NAME not in broken.modules  # deleted evidence not resurrected
    assert lock_mod.MODULE_NAME in broken.modules  # remaining lock evidence untouched


@pytest.mark.asyncio
async def test_real_lifecycle_reset_game_preserves_explicit_scope(lock_env, tmp_path):
    from src.engine.game_registry import GameRegistry
    from types import SimpleNamespace

    from src.commands.game_lifecycle import GameLifecycle

    source = _explicit_instance(
        ("p1", "p2"), requested=("p1",), suffix="lc-reset-src",
        closure=[
            {"id": "p1", "reason": "requested"},
            {"id": "p2", "reason": "dependency", "required_by": ["p1"]},
        ],
    )
    for pid in ("p1", "p2", "p_other"):
        lock_env["inventory"].setdefault(pid, _entries(pid)[pid])
    lock_env["inventory"]["p2"] = _entries("p2")["p2"]

    async def create_game(game_key, **_kwargs):
        fresh = GameInstance(game_key=tuple(game_key))
        fresh.modules["ruleset_runtime"]["binding"] = deepcopy(source.modules["ruleset_runtime"]["binding"])
        assert sel_mod.MODULE_NAME not in fresh.modules
        return fresh

    reg = GameRegistry(tmp_path / "lc-saves")
    reg.register(source)
    gl = GameLifecycle(
        registry=reg, llm_client=None,
        prompt=SimpleNamespace(runtime=lambda _i: None, ruleset_registry=None),
        state_applier=None, ensure_matcher_for_world=lambda *a: None, create_game=create_game,
        load_world_template=lambda *a: {}, narrative_max_tokens=100, brief_max_tokens=100,
    )
    cand = await gl.reset_game(source)
    assert sel_mod.inspect_selection(cand)["mode"] == "explicit"
    assert cand.modules[sel_mod.MODULE_NAME] == source.modules[sel_mod.MODULE_NAME]
    assert cand.modules[sel_mod.MODULE_NAME] is not source.modules[sel_mod.MODULE_NAME]
    assert set(cand.modules[lock_mod.MODULE_NAME]["packages"]) == {"p1", "p2"}
    assert sel_mod.inspect_selection(source)["mode"] == "explicit"
    assert lock_mod.evaluate(cand)["locked"] is False

    # Half-written source cannot reset into a clean global-locked candidate.
    broken = _explicit_instance(("p1",), suffix="lc-reset-broken")
    broken.modules.pop(sel_mod.MODULE_NAME)
    with pytest.raises(RuntimeError):
        await gl.reset_game(broken)


@pytest.mark.asyncio
async def test_missing_lock_slot_restamp_recovers_via_deterministic_fingerprint(lock_env):
    inst = _explicit_instance(("p1",), suffix="missing-lock-rs")
    inst.modules.pop(lock_mod.MODULE_NAME)
    ev1 = lock_mod.evaluate(inst)
    assert ev1["locked"] is True and ev1["stamp_fingerprint"]
    assert lock_mod.evaluate(inst)["stamp_fingerprint"] == ev1["stamp_fingerprint"]

    status, body = await lock_svc.restamp_game_lock(inst, _noop_save, ev1["stamp_fingerprint"])
    assert status == 200 and body["ok"] is True
    assert lock_mod.MODULE_NAME in inst.modules
    assert sel_mod.inspect_selection(inst)["mode"] == "explicit"
    assert lock_mod.evaluate(inst)["locked"] is False

    # If the saved record changes while lock is missing, the recovery fingerprint changes.
    inst2 = _explicit_instance(("p1",), suffix="missing-lock-stale")
    inst2.modules.pop(lock_mod.MODULE_NAME)
    fp_before_change = lock_mod.evaluate(inst2)["stamp_fingerprint"]
    inst2_rec = sel_mod.build_explicit_slots(
        runtime_id=RT_ID, requested=[], closure=_closure("p1"),
        packages=_entries("p1"),
    )[sel_mod.MODULE_NAME]
    inst2.modules[sel_mod.MODULE_NAME] = inst2_rec
    assert lock_mod.evaluate(inst2)["stamp_fingerprint"] != fp_before_change
    old_fp_for_changed = fp_before_change
    status2, body2 = await lock_svc.restamp_game_lock(inst2, _noop_save, old_fp_for_changed)
    assert status2 == 409 and body2["error_code"] == "STALE_GUARD"
    assert lock_mod.MODULE_NAME not in inst2.modules


def test_selection_guard_missing_and_snapshot_and_preflight_hardening(monkeypatch):
    inst = _explicit_instance(("p1",), suffix="harden")
    # Snapshot with present=True but missing value key must not partially write.
    snap = sel_mod.capture_snapshot(inst)
    bad_snap = deepcopy(snap)
    bad_snap[sel_mod.MODULE_NAME] = {"present": True}
    before = deepcopy(inst.modules)
    with pytest.raises(ModuleStateError):
        sel_mod.restore_snapshot(inst, bad_snap)
    assert inst.modules == before

    # Preflight fails closed when inventory provider omits a selected package.
    orig_inv = lock_mod._inventory_provider
    lock_mod.set_inventory_provider(lambda _i, pids: {})
    try:
        with pytest.raises(RuntimeError):
            lock_mod._preflight_inventory(inst)
    finally:
        lock_mod.set_inventory_provider(orig_inv)

    # Missing DI guard falls closed rather than reverting to legacy behavior.
    monkeypatch.setattr(lock_mod, "_selection_guard", None)
    half = _explicit_instance(("p1",), suffix="harden-half")
    half.modules.pop(sel_mod.MODULE_NAME)
    assert lock_mod.evaluate(half)["locked"] is True
    assert lock_mod._write_allowed(half) is False
    module_hooks.run(module_hooks.SAVE_BEFORE_PERSIST, half)
    assert "selection_digest" in half.modules[lock_mod.MODULE_NAME]
    assert lock_mod.evaluate(inst)["locked"] is True  # explicit with marker never silently legacy


def test_save_hook_never_stamps_or_expands_explicit_or_half_written(lock_env):
    half = _make_instance("half-nolock")
    half.modules[sel_mod.MODULE_NAME] = {"schema_version": 1}
    module_hooks.run(module_hooks.SAVE_BEFORE_PERSIST, half)
    assert lock_mod.MODULE_NAME not in half.modules

    explicit = _explicit_instance(("p1",), suffix="save-hook-explicit")
    before = deepcopy(explicit.modules[lock_mod.MODULE_NAME])
    module_hooks.run(module_hooks.SAVE_BEFORE_PERSIST, explicit)
    assert explicit.modules[lock_mod.MODULE_NAME] == before
    assert "p_other" not in explicit.modules[lock_mod.MODULE_NAME]["packages"]


@pytest.mark.asyncio
async def test_gm_restamp_explicit_scoped_and_rolls_back_both_slots_on_save_failure(lock_env):
    inst = _explicit_instance(("p1",), suffix="restamp-ok")
    lock_env["inventory"]["p1"] = _entries("p1", version="2.0.0")["p1"]
    assert lock_mod.evaluate(inst)["locked"] is True

    fp = lock_mod.evaluate(inst)["stamp_fingerprint"]
    calls = []

    async def save_ok(saved):
        calls.append(saved.game_key)

    status, body = await lock_svc.restamp_game_lock(inst, save_ok, fp)
    assert status == 200 and body["ok"] is True and calls == [inst.game_key]
    lk = inst.modules[lock_mod.MODULE_NAME]
    rec = inst.modules[sel_mod.MODULE_NAME]
    assert set(lk["packages"]) == {"p1"}  # global p_other not folded in
    assert lk["packages"]["p1"]["version"] == "2.0.0"
    assert lk["stamp_fingerprint"] == body["stamp_fingerprint"] == rec["lock_fingerprint"]
    assert lk["selection_digest"] == rec["record_digest"]
    assert sel_mod.inspect_selection(inst)["mode"] == "explicit"
    assert lock_mod.evaluate(inst)["locked"] is False

    # Now a failing save must roll back BOTH slots byte-for-byte.
    lock_env["inventory"]["p1"] = _entries("p1", version="3.0.0")["p1"]
    both_before = deepcopy({k: inst.modules[k] for k in (sel_mod.MODULE_NAME, lock_mod.MODULE_NAME)})
    fp2 = lock_mod.evaluate(inst)["stamp_fingerprint"]

    async def save_fail(_saved):
        raise OSError("simulated disk failure")

    with pytest.raises(OSError, match="simulated disk failure"):
        await lock_svc.restamp_game_lock(inst, save_fail, fp2)
    assert {k: inst.modules[k] for k in (sel_mod.MODULE_NAME, lock_mod.MODULE_NAME)} == both_before


@pytest.mark.asyncio
async def test_gm_restamp_recovery_boundaries_no_guessing_history(lock_env):
    # Lock-only pairing loss with an intact record: GM restamp may rebind lock.
    repairable = _explicit_instance(("p1",), suffix="restamp-repair")
    lock_mod.rebase_lock(repairable, _entries("p1"))  # strips selection_digest + changes nothing else
    assert sel_mod.inspect_selection(repairable)["mode"] == "protected_invalid"
    status, _ = await lock_svc.restamp_game_lock(
        repairable, _noop_save, lock_mod.evaluate(repairable)["stamp_fingerprint"],
    )
    assert status == 200
    assert sel_mod.inspect_selection(repairable)["mode"] == "explicit"

    # Unrecoverable records: GM restamp refuses and leaves raw bytes in memory untouched.
    for kind in ("bad_digest", "unknown_schema", "record_deleted"):
        bad = _explicit_instance(("p1",), suffix=f"restamp-refuse-{kind}")
        if kind == "bad_digest":
            bad.modules[sel_mod.MODULE_NAME]["record_digest"] = _digest_seed("x")
        elif kind == "unknown_schema":
            bad.modules[sel_mod.MODULE_NAME]["schema_version"] = 99
        else:
            bad.modules.pop(sel_mod.MODULE_NAME)
        before = deepcopy(bad.modules)
        status, body = await lock_svc.restamp_game_lock(
            bad, _noop_save, lock_mod.evaluate(bad)["stamp_fingerprint"],
        )
        assert status == 409 and body["ok"] is False, kind
        assert bad.modules == before


def test_webui_drift_explicit_scoped_composition_vs_legacy_global(monkeypatch):
    def fake_rt(pid: str):
        from types import SimpleNamespace

        manifest = {
            "id": pid, "version": "1.0.0", "plugin_type": "content-pack",
            "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
            "declared_contributions": [{
                "kind": "definition_patch", "contribution_id": f"{pid}_p",
                "target": {"scope": "ruleset", "runtime_id": RT_ID},
            }],
        }
        return SimpleNamespace(
            manifest=manifest, status="active", config={"enabled": True},
            directory=".", ruleset_catalogs_root=None, ruleset_catalog_directories=[],
        )

    p_base = fake_rt("p_base")
    p_new = fake_rt("p_new")
    calls: list[tuple[str, ...]] = []

    def comp_checker(runtimes, _save_rt, _default_rt):
        ids = tuple(sorted(str(rt.manifest["id"]) for rt in runtimes))
        calls.append(ids)
        return "synthetic_comp_fail" if "p_new" in ids else ""

    monkeypatch.setattr(lock_svc, "package_semantic_digest", lambda rt, **kw: _digest_seed(rt.manifest["id"]))
    monkeypatch.setattr(lock_svc, "_service_get_runtimes", lambda: (p_base, p_new))
    monkeypatch.setattr(lock_svc, "_service_default_rt", lambda: RT_ID)
    monkeypatch.setattr(lock_svc, "_service_composition_checker", comp_checker)
    monkeypatch.setattr(
        lock_mod, "_inventory_provider",
        lambda inst, pids: lock_svc.candidate_entries((p_base, p_new), inst, RT_ID, pids=pids),
    )
    monkeypatch.setattr(lock_mod, "_environment_drift_provider", lock_svc._environment_drift)
    lock_svc.clear_digest_cache()

    # Legacy stamped baseline {p_base}: p_new triggers patch_added / global composition drift.
    legacy = _make_instance("webui-legacy")
    lock_mod.rebase_lock(legacy, lock_svc.candidate_entries((p_base,), legacy, RT_ID, pids=None))
    lock_mod.evaluate(legacy)  # warm cache
    lock_svc.clear_digest_cache()
    legacy_ev = lock_mod.evaluate(legacy)
    assert legacy_ev["locked"] is True
    assert any(d["change"] in {"patch_added", "composition_failed"} for d in legacy_ev["diffs"])

    # Explicit save whose scope is only {p_base}: unrelated p_new is out of scope.
    inst = _make_instance("webui-explicit")
    slots = sel_mod.build_explicit_slots(
        runtime_id=RT_ID, requested=["p_base"], closure=_closure("p_base"),
        packages=lock_svc.candidate_entries((p_base,), inst, RT_ID, pids={"p_base"}),
    )
    inst.modules.update(slots)
    calls.clear()
    lock_svc.clear_digest_cache()
    explicit_ev = lock_mod.evaluate(inst)
    assert explicit_ev["locked"] is False, explicit_ev
    assert all("p_new" not in call for call in calls)
    lock_svc.clear_digest_cache()


# ---------------------------------------------------------------------------
# Reader fence (format version) and real 5.1.2 old-binary refusal
# ---------------------------------------------------------------------------


def test_reader_fence_49_does_not_materialize_selection_on_old_saves():
    assert CURRENT_INSTANCE_SCHEMA_VERSION >= 49
    migrated = migrate_game_state_payload({
        "instance_schema_version": 48,
        "game_key": ["web", "old", "1"],
        "modules": {"content_pack_lock": {
            "schema_version": 1, "stamp_fingerprint": "sha256:" + "0" * 64,
            "runtime_id": RT_ID, "packages": _entries("p1"),
        }},
    })
    assert migrated["instance_schema_version"] == CURRENT_INSTANCE_SCHEMA_VERSION
    assert sel_mod.MODULE_NAME not in migrated["modules"]
    assert "selection_digest" not in migrated["modules"]["content_pack_lock"]


@pytest.fixture(scope="module")
def bin_512_tree(tmp_path_factory) -> Path:
    """Export the real 5.1.2 merge-point source tree (6811d0c52) to a temp dir."""
    repo_root = Path(__file__).resolve().parents[1]
    probe = subprocess.run(
        ["git", "cat-file", "-e", "6811d0c52^{commit}"],
        cwd=repo_root, capture_output=True,
    )
    if probe.returncode != 0:
        pytest.skip("5.1.2 merge-point commit 6811d0c52 unavailable (shallow checkout)")
    out = tmp_path_factory.mktemp("bin_512")
    archive = subprocess.run(
        ["git", "archive", "6811d0c52", "src"],
        cwd=repo_root, capture_output=True, check=True,
    ).stdout
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tf:
        tf.extractall(out, filter="data")
    return out


_512_SCRIPT = r"""
import asyncio, json
from pathlib import Path
import sys

work = Path(sys.argv[1])
saves_dir = Path(sys.argv[2])
zip_path = Path(sys.argv[3])
import src.engine.game_instance as gi
assert str(Path(gi.__file__).resolve()).startswith(str(Path(sys.argv[4]).resolve())), gi.__file__

from src.engine.game_registry import GameRegistry
from src.engine import persistence
GameInstance = gi.GameInstance


async def main():
    key = ("web", "modsel", "fence-oldbin")
    reg = GameRegistry(saves_dir)
    out = {}
    payload_text = (Path(sys.argv[5])).read_text(encoding="utf-8")
    try:
        GameInstance.from_dict(json.loads(payload_text))
        out["from_dict_raised"] = False
    except ValueError as exc:
        out["from_dict_raised"] = "unsupported game instance schema version" in str(exc)

    sp = saves_dir / "web_modsel_fence-oldbin"
    # Find actual state.json location via persistence._save_path.
    sp = persistence._save_path(reg, key)
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_bytes(payload_text.encode("utf-8"))
    before = sp.read_bytes()
    try:
        got = await persistence.load(reg, key)
        out["load_result"] = "loaded" if got is not None else "none"
    except ValueError as exc:
        out["load_result"] = "rejected:yes" if "unsupported game instance schema version" in str(exc) else "rejected:other"
    out["load_registered_in_memory"] = reg.get(key) is not None
    out["load_left_bytes"] = sp.read_bytes() == before

    recovered = await reg.recover_all()
    out["recover_count"] = len(recovered)
    out["recover_left_bytes"] = sp.read_bytes() == before

    try:
        res = await persistence.import_save_zip(reg, zip_path.read_bytes())
        out["import_result"] = res.get("ok")
    except ValueError as exc:
        out["import_result"] = "rejected:yes" if "unsupported game instance schema version" in str(exc) else "rejected:other"

    preserved_all = True
    for sf in saves_dir.rglob("state.json"):
        data = json.loads(sf.read_text(encoding="utf-8"))
        if "module_selection" not in data.get("modules", {}):
            preserved_all = False
    out["every_disk_state_kept_selection"] = preserved_all
    out["registered_count"] = len(list(reg._instances))
    print("RESULT_JSON:" + json.dumps(out))


asyncio.run(main())
"""


def test_real_512_binary_refuses_to_load_recover_or_import_v49_explicit_save(
    lock_env, bin_512_tree, tmp_path,
):
    import sys

    inst = _explicit_instance(("p1",), suffix="fence-oldbin")
    payload = inst.to_dict()
    payload_file = tmp_path / "explicit_v49.json"
    payload_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    saves_dir = tmp_path / "old_saves"
    saves_dir.mkdir()
    zip_path = tmp_path / "export.zip"
    zip_path.write_bytes(_zip_of_state(payload))

    env = {
        **os.environ,
        "PYTHONPATH": str(bin_512_tree),
        "PYTHONIOENCODING": "utf-8",
    }
    proc = subprocess.run(
        [
            sys.executable, "-c", _512_SCRIPT, str(tmp_path), str(saves_dir),
            str(zip_path), str(bin_512_tree), str(payload_file),
        ],
        cwd=bin_512_tree, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120,
    )
    assert proc.returncode == 0, (proc.stdout[-2000:], proc.stderr[-2000:])
    line = next(line for line in proc.stdout.splitlines() if line.startswith("RESULT_JSON:"))
    out = json.loads(line[len("RESULT_JSON:"):])
    assert out["from_dict_raised"] is True, out
    assert out["load_result"] == "rejected:yes", out
    assert out["load_registered_in_memory"] is False
    assert out["load_left_bytes"] is True
    assert out["recover_count"] == 0
    assert out["recover_left_bytes"] is True
    assert out["import_result"] == "rejected:yes", out
    assert out["every_disk_state_kept_selection"] is True
    assert out["registered_count"] == 0
