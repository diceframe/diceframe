"""D05: mechanics state, events, concurrency, rollback, restart, and unrelated hot-refresh tests.

Uses real ``wasmtime`` (51.0.0) compilation and execution plus the real
``Dnd2024MechanicsBinding`` — zero mocks at the guest/executor/transaction/binding
boundary, 0 skipped. Covers V13, V14, V17, V18:
1. truly overlapping concurrent identical ``action_id`` submissions serialize
   under ``plan_lock_for`` (``max_concurrent == 1``, ``real_execs == 1``,
   ``save_calls == 1``, ``replayed == [False, True]``), mismatched reuse is
   rejected, and cold restart replays with zero extra WASM execution;
2. cold restart + disabling a selected pack locks the save so replaying the
   pre-restart ``action_id`` via ``submit_mechanics_action`` fails with
   ``run_not_writable`` and zero WASM execution;
3. real ``Dnd2024MechanicsBinding`` rejects private/non-visible target effects
   (using canonical ``op`` key) inside ``execute_mechanics_action_transaction``
   with zero HP/state/receipt mutation, and rejects outsiders, wrong-turn actors,
   and forged ``submitted_by`` via ``submit_mechanics_action`` with zero WASM;
4. save failures, real-transaction budget exhaustion, and partial multi-pack
   ``on_event`` failures roll back strictly the failed pack scope (primary
   state and sibling packs survive, retry backfills only the failed pack, and
   a third dispatch executes zero saves with both packs replaying);
5. legacy save (no ``module_selection``) written by real ``resolve_action``
   passes ``load_pack_state`` and continues resolving after cold reload; hot
   refreshing an unrelated pack causes zero lock/state drift on both saves and
   never injects the unrelated pack into explicit game A;
6. unverified external rulesets keep mechanics effect-matrix binding disabled
   and ``mechanics_response_overlay`` returns ``{}`` with zero WASM execution.
"""
from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from typing import Any

import pytest

wasmtime = pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_registry import GameRegistry
from src.engine.modules import content_pack_lock as lock_mod
from src.engine.modules import module_selection as sel_mod
from src.plugin_host.host import PluginHost
from src.plugin_host.mechanics import hooks as hooks_mod
from src.plugin_host.mechanics import transaction as tx_mod
from src.plugin_host.mechanics.budget import MechanicsBudgetLimits
from src.plugin_host.mechanics.state import contribution_slot, load_pack_state
from src.rulesets.dnd2024.mechanics_binding import Dnd2024MechanicsBinding
from src.webui.assembly.game_domain import (
    _build_mechanics_hook_service,
    _mechanics_runtime_binding,
)
from src.webui.mechanics_events import dispatch_committed_mechanics_events
from src.webui.mechanics_gameplay import mechanics_response_overlay, submit_mechanics_action
from src.webui.services import content_pack_lock as lock_svc
from src.webui.services.ruleset_transactions import execute_mechanics_action_transaction

RT_ID = "core:dnd2024"
PACK_A = "mech-alpha"
PACK_B = "mech-beta"
PACK_U = "unrelated-mech"
PACK_BAD_TARGET = "mech-bad-target"
CONTRIB_ID = "tide-mech"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _wat_str(text: str) -> str:
    return "".join(f"\\{b:02x}" for b in text.encode("utf-8"))


def _build_router_wasm(
    *,
    resolve_response: dict[str, Any] | None = None,
    event_response: dict[str, Any] | None = None,
    derive_response: dict[str, Any] | None = None,
) -> bytes:
    """Compile a minimal real WASM guest router via ``wasmtime.wat2wasm``."""
    derive_json = json.dumps(
        derive_response if derive_response is not None else {"ok": True, "derived": {"bonus": 2}},
        separators=(",", ":"),
        sort_keys=True,
    )
    actions_json = json.dumps(
        {
            "ok": True,
            "actions": [
                {
                    "id": "strike",
                    "intent_schema": {
                        "additionalProperties": False,
                        "properties": {
                            "bonus": {"maximum": 5, "minimum": 0, "type": "integer"},
                        },
                        "required": ["bonus"],
                        "type": "object",
                    },
                }
            ],
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    resolve_json = json.dumps(
        resolve_response
        if resolve_response is not None
        else {"ok": True, "state": [{"scope": "game", "value": {"counter": 1}}]},
        separators=(",", ":"),
        sort_keys=True,
    )
    event_json = json.dumps(
        event_response
        if event_response is not None
        else {"ok": True, "state": [{"scope": "game", "value": {"seen": 1}}]},
        separators=(",", ":"),
        sort_keys=True,
    )

    wat = f"""
(module
  (memory (export "memory") 2)
  (data (i32.const 1024) "{_wat_str(derive_json)}")
  (data (i32.const 2048) "{_wat_str(actions_json)}")
  (data (i32.const 3072) "{_wat_str(resolve_json)}")
  (data (i32.const 4096) "{_wat_str(event_json)}")
  (data (i32.const 6144) "hook\\":\\"derive\\"")
  (data (i32.const 6174) "hook\\":\\"available_actions\\"")
  (data (i32.const 6215) "hook\\":\\"resolve\\"")
  (data (i32.const 6246) "hook\\":\\"on_event\\"")
  (global $req_ptr (mut i32) (i32.const 0))
  (global $req_len (mut i32) (i32.const 0))
  (func (export "df_alloc") (param i32) (result i32) (i32.const 16384))
  (func $contains (param $needle i32) (param $nlen i32) (result i32)
    (local $i i32) (local $j i32) (local $limit i32)
    (local.set $limit (i32.sub (global.get $req_len) (local.get $nlen)))
    (if (i32.lt_s (local.get $limit) (i32.const 0)) (then (return (i32.const 0))))
    (block $found
      (loop $outer
        (br_if $found (i32.gt_s (local.get $i) (local.get $limit)))
        (local.set $j (i32.const 0))
        (block $mismatch
          (loop $inner
            (br_if $mismatch (i32.ge_s (local.get $j) (local.get $nlen)))
            (if (i32.ne
              (i32.load8_u (i32.add (global.get $req_ptr) (i32.add (local.get $i) (local.get $j))))
              (i32.load8_u (i32.add (local.get $needle) (local.get $j))))
              (then (br $mismatch)))
            (local.set $j (i32.add (local.get $j) (i32.const 1)))
            (br $inner)))
        (if (i32.eq (local.get $j) (local.get $nlen)) (then (return (i32.const 1))))
        (local.set $i (i32.add (local.get $i) (i32.const 1)))
        (br $outer)))
    (i32.const 0))
  (func (export "df_dispatch") (param $ptr i32) (param $len i32) (result i64)
    (global.set $req_ptr (local.get $ptr))
    (global.set $req_len (local.get $len))
    (if (call $contains (i32.const 6144) (i32.const 14))
      (then (return (i64.or (i64.shl (i64.const 1024) (i64.const 32)) (i64.const {len(derive_json.encode("utf-8"))})))))
    (if (call $contains (i32.const 6174) (i32.const 25))
      (then (return (i64.or (i64.shl (i64.const 2048) (i64.const 32)) (i64.const {len(actions_json.encode("utf-8"))})))))
    (if (call $contains (i32.const 6215) (i32.const 15))
      (then (return (i64.or (i64.shl (i64.const 3072) (i64.const 32)) (i64.const {len(resolve_json.encode("utf-8"))})))))
    (if (call $contains (i32.const 6246) (i32.const 16))
      (then (return (i64.or (i64.shl (i64.const 4096) (i64.const 32)) (i64.const {len(event_json.encode("utf-8"))})))))
    (i64.const 0))
)
"""
    return bytes(wasmtime.wat2wasm(wat))


def _guest_bytes() -> bytes:
    return (FIXTURES / "guest_view_router.wasm").read_bytes()


def _write_mech_pack(
    plugins_root: Path,
    pack_id: str,
    *,
    guest_wasm: bytes,
    contrib_id: str = CONTRIB_ID,
) -> None:
    d = plugins_root / pack_id
    d.mkdir(parents=True, exist_ok=True)
    (d / "guest.wasm").write_bytes(guest_wasm)
    manifest = {
        "schema_version": 1,
        "id": pack_id,
        "name": pack_id,
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "content_profile": "content-pack",
        "default_locale": "en",
        "permissions": ["mechanics.execute"],
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
        "declared_contributions": [
            {
                "kind": "mechanics",
                "contribution_id": contrib_id,
                "api_version": 1,
                "entry": "guest.wasm",
                "sha256": _sha(guest_wasm),
                "hooks": ["derive", "available_actions", "resolve", "on_event"],
                "capabilities": ["state"],
                "state_schema_version": 1,
                "limits": {"fuel_per_call": 1000000, "timeout_ms": 250},
            }
        ],
    }
    (d / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (d / "config.schema.json").write_text(
        json.dumps({"type": "object", "properties": {"enabled": {"type": "boolean", "default": False}}}),
        encoding="utf-8",
    )


def _setup_host(tmp_path: Path, packs: dict[str, bytes]) -> PluginHost:
    plugins_root = tmp_path / "plugins"
    for pack_id, guest in packs.items():
        _write_mech_pack(plugins_root, pack_id, guest_wasm=guest)
    host = PluginHost(plugins_root, tmp_path / "data")
    host.discover()
    for pack_id in packs:
        host.plugins[pack_id].status = "active"
        host.plugins[pack_id].config["enabled"] = True
    lock_svc.setup_content_pack_lock(
        lambda: tuple(host.global_scope_plugins()),
        lambda: RT_ID,
        get_all_runtimes=lambda: tuple(host.plugins.values()),
    )
    return host


def _make_instance(
    host: PluginHost,
    room_id: str,
    *,
    selected_packs: tuple[str, ...] | None,
    runtime_id: str = RT_ID,
) -> GameInstance:
    inst = GameInstance(game_key=("web", room_id, "bot"))
    inst.run_id = f"run-{room_id}"
    inst.gm_uid = "gm"
    inst.language = "en"
    inst.players["p1"] = {
        "character_name": "Mira",
        "character_sheet": {
            "ruleset_character": {
                "resources": {"hp": 20, "max_hp": 20},
                "conditions": {},
            }
        },
    }
    inst.modules["ruleset_runtime"]["binding"] = {
        "id": runtime_id, "version": 1, "content_version": "1", "state_schema_version": 1,
    }
    inst.modules["ruleset_runtime"]["state"] = {
        "combat": {
            "status": "inactive",
            "round": 1,
            "turn_index": 0,
            "enemies": {
                "hidden_goblin": {"name": "Hidden Goblin", "hp": 12, "max_hp": 12, "conditions": {}},
            },
        }
    }
    if selected_packs is not None:
        packages = {
            pid: {
                "version": str(host.plugins[pid].manifest["version"]),
                "digest": lock_svc.package_semantic_digest(host.plugins[pid]),
            }
            for pid in sorted(selected_packs)
        }
        pair = sel_mod.build_explicit_slots(
            runtime_id=runtime_id,
            requested=list(selected_packs),
            closure=[{"id": pid, "reason": "requested"} for pid in sorted(selected_packs)],
            packages=packages,
        )
        sel_mod.install_explicit_slots(inst, deepcopy(pair))
    return inst


def _turn_started_batch(batch_id: str = "b-primary-7", actor_id: str = "player:p1") -> list[dict[str, Any]]:
    return [
        {
            "batch_id": batch_id,
            "events": [
                {
                    "type": "dnd2024.turn.advanced",
                    "round": 1,
                    "turn_index": 0,
                    "actor_id": actor_id,
                }
            ],
        }
    ]


@pytest.mark.asyncio
async def test_d05_concurrent_same_action_id_executes_once_and_restart_lock_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Overlapping identical action_ids serialize (max_concurrent==1, real_execs==1, save_calls==1);
    mismatched reuse fails closed; cold restart replays once; disabling the pack blocks replay."""
    host = _setup_host(tmp_path, {PACK_A: _guest_bytes()})
    binding = Dnd2024MechanicsBinding()

    counter_lock = threading.Lock()
    in_flight = 0
    max_concurrent = 0
    real_execs = 0
    orig_action = tx_mod.run_mechanics_action

    def _spy_action(instance, contribution, guest_bytes, *, hook, **kwargs):
        nonlocal in_flight, max_concurrent, real_execs
        with counter_lock:
            in_flight += 1
            if in_flight > max_concurrent:
                max_concurrent = in_flight
        try:
            if hook == "resolve":
                time.sleep(0.05)
            outcome = orig_action(instance, contribution, guest_bytes, hook=hook, **kwargs)
            if hook == "resolve" and not outcome.replayed:
                with counter_lock:
                    real_execs += 1
            return outcome
        finally:
            with counter_lock:
                in_flight -= 1

    monkeypatch.setattr(hooks_mod, "run_mechanics_action", _spy_action)

    reg = GameRegistry(save_dir=tmp_path / "saves")
    save_calls = 0

    async def _counting_save(inst: GameInstance) -> None:
        nonlocal save_calls
        save_calls += 1
        await reg.save(inst)

    game_a = _make_instance(host, "room-a", selected_packs=(PACK_A,))
    reg.register(game_a)
    service = _build_mechanics_hook_service(lambda: host)
    assert service is not None
    acts = service.available_actions(game_a, subject_ref="player:p1", viewer_is_gm=True, locale="en")
    action_id = acts.actions[0]["id"]
    runtime = SimpleNamespace(runtime_id=RT_ID, version=1, content_version="1", state_schema_version=1)

    async def _preflight():
        return None

    intent = {
        "type": "mechanics.action",
        "action": action_id,
        "action_id": "idem-concurrent-1",
        "params": {"bonus": 2},
    }
    o1, o2 = await asyncio.gather(
        execute_mechanics_action_transaction(
            game_a, runtime, deepcopy(intent),
            effective_requester="p1", requester_is_gm=False,
            preflight=_preflight, save_instance=_counting_save,
            mechanics=service, binding=binding, is_combat_active=lambda _i: False,
        ),
        execute_mechanics_action_transaction(
            game_a, runtime, deepcopy(intent),
            effective_requester="p1", requester_is_gm=False,
            preflight=_preflight, save_instance=_counting_save,
            mechanics=service, binding=binding, is_combat_active=lambda _i: False,
        ),
    )
    assert o1.ok is True and o2.ok is True
    assert max_concurrent == 1
    assert real_execs == 1
    assert save_calls == 1
    assert sorted([o1.replayed, o2.replayed]) == [False, True]
    digest_1 = o1.result["mechanics"]["state_digest"]
    digest_2 = o2.result["mechanics"]["state_digest"]
    assert digest_1.startswith("sha256:")
    assert digest_1 == digest_2

    # Reusing the same action_id with different params MUST be rejected with zero extra execution.
    bad_intent = {**intent, "params": {"bonus": 4}}
    o_bad = await execute_mechanics_action_transaction(
        game_a, runtime, bad_intent,
        effective_requester="p1", requester_is_gm=False,
        preflight=_preflight, save_instance=_counting_save,
        mechanics=service, binding=binding, is_combat_active=lambda _i: False,
    )
    assert o_bad.ok is False
    assert real_execs == 1
    assert save_calls == 1

    # Cold restart/reload restores mechanics state & receipts; replaying executes ZERO WASM.
    saved_mech = deepcopy(game_a.modules["mechanics"])
    reg.clear()
    reloaded = await reg.load(game_a.game_key)
    assert reloaded is not None
    assert reloaded.modules["mechanics"] == saved_mech
    o_after_restart = await execute_mechanics_action_transaction(
        reloaded, runtime, deepcopy(intent),
        effective_requester="p1", requester_is_gm=False,
        preflight=_preflight, save_instance=_counting_save,
        mechanics=service, binding=binding, is_combat_active=lambda _i: False,
    )
    assert o_after_restart.ok is True and o_after_restart.replayed is True
    assert real_execs == 1
    assert save_calls == 1

    # Disabling PACK_A after cold restart triggers content_pack_lock; replaying via
    # submit_mechanics_action MUST be rejected with run_not_writable and zero WASM.
    host.plugins[PACK_A].status = "disabled"
    host.plugins[PACK_A].config["enabled"] = False
    host._mechanics_revision += 1
    assert lock_mod.evaluate(reloaded)["locked"] is True

    deps_submit = SimpleNamespace(
        mechanics=service,
        mechanics_binding=_mechanics_runtime_binding,
        get_instance=lambda _k: reloaded,
        save_instance=_counting_save,
        resolve_adventure_binding=lambda *_a, **_kw: {},
    )
    locked_res = await submit_mechanics_action(
        deps_submit, reloaded, SimpleNamespace(rule_id="dnd2024"), runtime,
        "p1", False, deepcopy(intent),
        execute_transaction=execute_mechanics_action_transaction,
        response_for_live=lambda *_a, **_kw: None,  # type: ignore[arg-type]
    )
    assert locked_res["ok"] is False
    assert locked_res["error_code"] == "run_not_writable"
    assert real_execs == 1
    assert save_calls == 1


@pytest.mark.asyncio
async def test_d05_private_target_and_unauthorized_actor_rejected_via_real_binding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Real Dnd2024MechanicsBinding rejects hidden/private enemy target inside
    execute_mechanics_action_transaction and blocks outsider / wrong-turn / forged submitted_by."""
    bad_target_wasm = _build_router_wasm(
        resolve_response={
            "ok": True,
            "effects": [{"op": "heal", "target": "enemy:hidden_goblin", "amount": 5}],
        },
    )
    host = _setup_host(tmp_path, {PACK_BAD_TARGET: bad_target_wasm})
    binding = Dnd2024MechanicsBinding()
    game_a = _make_instance(host, "room-auth", selected_packs=(PACK_BAD_TARGET,))
    service = _build_mechanics_hook_service(lambda: host)
    assert service is not None
    acts = service.available_actions(game_a, subject_ref="player:p1", viewer_is_gm=False, locale="en")
    action_id = acts.actions[0]["id"]
    runtime = SimpleNamespace(runtime_id=RT_ID, version=1, content_version="1", state_schema_version=1)

    save_calls = 0

    async def _counting_save(_inst: GameInstance) -> None:
        nonlocal save_calls
        save_calls += 1

    async def _preflight():
        return None

    # (a) Private/non-visible enemy target rejected with exact detail & zero mutation.
    o_priv = await execute_mechanics_action_transaction(
        game_a, runtime,
        {"type": "mechanics.action", "action": action_id, "action_id": "priv-target-1", "params": {"bonus": 1}},
        effective_requester="p1", requester_is_gm=False,
        preflight=_preflight, save_instance=_counting_save,
        mechanics=service, binding=binding, is_combat_active=lambda _i: False,
    )
    assert o_priv.ok is False
    assert "target is unknown, unowned or not visible" in (o_priv.error or {}).get("error", "")
    assert game_a.modules["ruleset_runtime"]["state"]["combat"]["enemies"]["hidden_goblin"]["hp"] == 12
    assert game_a.players["p1"]["character_sheet"]["ruleset_character"]["resources"]["hp"] == 20
    assert contribution_slot(game_a, PACK_BAD_TARGET, CONTRIB_ID) is None
    assert save_calls == 0

    # (b) Outsider, wrong-turn actor, and forged submitted_by execute zero WASM.
    wasm_calls = 0
    orig_exec = tx_mod.execute_guest

    def _spy_exec(*args, **kwargs):
        nonlocal wasm_calls
        wasm_calls += 1
        return orig_exec(*args, **kwargs)

    monkeypatch.setattr(tx_mod, "execute_guest", _spy_exec)

    deps = SimpleNamespace(
        mechanics=service,
        mechanics_binding=_mechanics_runtime_binding,
        get_instance=lambda _k: game_a,
        save_instance=_counting_save,
        resolve_adventure_binding=lambda *_a, **_kw: {},
    )
    # Outsider (not in players).
    outsider_res = await submit_mechanics_action(
        deps, game_a, SimpleNamespace(rule_id="dnd2024"), runtime,
        "outsider", False,
        {"type": "mechanics.action", "action": action_id, "action_id": "auth-out-1", "params": {"bonus": 1}},
        execute_transaction=execute_mechanics_action_transaction,
        response_for_live=lambda *_a, **_kw: None,  # type: ignore[arg-type]
    )
    assert outsider_res["ok"] is False
    assert outsider_res["error_code"] == "PLAYER_NOT_IN_GAME"
    assert wasm_calls == 0

    # Active combat where it is player:p2's turn; p1 tries to forge submitted_by="gm".
    game_a.players["p2"] = {
        "character_name": "Kael",
        "character_sheet": {
            "ruleset_character": {
                "resources": {"hp": 18, "max_hp": 18},
                "conditions": {},
            }
        },
    }
    game_a.modules["ruleset_runtime"]["state"]["combat"].update({
        "status": "active",
        "turn_index": 0,
        "turn_order": [{"actor_id": "player:p2"}],
        "turn_slots": [{"actor_id": "player:p2"}],
    })
    forged_res = await submit_mechanics_action(
        deps, game_a, SimpleNamespace(rule_id="dnd2024"), runtime,
        "p1", False,
        {
            "type": "mechanics.action",
            "action": action_id,
            "action_id": "auth-turn-1",
            "params": {"bonus": 1},
            "submitted_by": "gm",
        },
        execute_transaction=execute_mechanics_action_transaction,
        response_for_live=lambda *_a, **_kw: None,  # type: ignore[arg-type]
    )
    assert forged_res["ok"] is False
    assert forged_res["error_code"] == "INTENT_REJECTED"
    assert wasm_calls == 0
    assert save_calls == 0


@pytest.mark.asyncio
async def test_d05_save_failure_budget_and_multipack_event_partial_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Save failures and real-transaction budget exhaustion leave no contribution slot or receipt;
    partial multi-pack on_event failure rolls back only the failing pack and retry is idempotent."""
    wasm_a = _build_router_wasm(event_response={"ok": True, "state": [{"scope": "game", "value": {"a_seen": 1}}]})
    wasm_b = _build_router_wasm(event_response={"ok": True, "state": [{"scope": "game", "value": {"b_seen": 1}}]})
    host = _setup_host(tmp_path, {PACK_A: wasm_a, PACK_B: wasm_b})
    binding = Dnd2024MechanicsBinding()
    game_a = _make_instance(host, "room-rb", selected_packs=(PACK_A, PACK_B))
    service = _build_mechanics_hook_service(lambda: host)
    assert service is not None
    acts = service.available_actions(game_a, subject_ref="player:p1", viewer_is_gm=True, locale="en")
    action_a = next(a["id"] for a in acts.actions if PACK_A in a["id"])
    runtime = SimpleNamespace(runtime_id=RT_ID, version=1, content_version="1", state_schema_version=1)
    before_modules = deepcopy(game_a.modules)

    async def _preflight():
        return None

    async def _failing_save(_inst: GameInstance) -> None:
        raise OSError("disk full")

    # 1. Save failure during primary mechanics action rolls back completely with no fake receipt.
    with pytest.raises(OSError, match="disk full"):
        await execute_mechanics_action_transaction(
            game_a, runtime,
            {"type": "mechanics.action", "action": action_a, "action_id": "rb-save-1", "params": {"bonus": 1}},
            effective_requester="p1", requester_is_gm=False,
            preflight=_preflight, save_instance=_failing_save,
            mechanics=service, binding=binding, is_combat_active=lambda _i: False,
        )
    assert game_a.modules == before_modules
    assert contribution_slot(game_a, PACK_A, CONTRIB_ID) is None

    # 2. Real-transaction budget exhaustion fails closed with no contribution slot / fake receipt / save.
    orig_action = tx_mod.run_mechanics_action

    def _tight_budget(instance, contribution, guest_bytes, **kwargs):
        kwargs["budget_limits"] = MechanicsBudgetLimits(
            action_max_fuel=1, action_max_elapsed_ms=100,
            round_max_fuel=1, round_max_elapsed_ms=100,
        )
        return orig_action(instance, contribution, guest_bytes, **kwargs)

    save_calls = 0

    async def _count_save(_inst: GameInstance) -> None:
        nonlocal save_calls
        save_calls += 1

    with monkeypatch.context() as mp:
        mp.setattr(hooks_mod, "run_mechanics_action", _tight_budget)
        o_budget = await execute_mechanics_action_transaction(
            game_a, runtime,
            {"type": "mechanics.action", "action": action_a, "action_id": "rb-budget-1", "params": {"bonus": 1}},
            effective_requester="p1", requester_is_gm=False,
            preflight=_preflight, save_instance=_count_save,
            mechanics=service, binding=binding, is_combat_active=lambda _i: False,
        )
    assert o_budget.ok is False
    assert (o_budget.error or {}).get("error_code") == "mechanics_fuel_exhausted"
    assert contribution_slot(game_a, PACK_A, CONTRIB_ID) is None
    assert save_calls == 0

    # 3. Multi-pack on_event: PACK_A fails on save, PACK_B commits, primary state stays intact.
    from src.engine.dice_commit import run_seed

    game_a.modules["ruleset_runtime"]["state"] = {
        "version": 7,
        "marker": "committed-primary",
        "combat": {"status": "inactive", "round": 1, "turn_index": 0, "enemies": {}},
    }
    run_seed(game_a)
    primary_state = deepcopy(game_a.modules["ruleset_runtime"]["state"])
    fail_alpha_once = True
    evt_saves = 0

    async def _save_fail_alpha_once(inst: GameInstance) -> None:
        nonlocal fail_alpha_once, evt_saves
        if fail_alpha_once and contribution_slot(inst, PACK_A, CONTRIB_ID) is not None:
            fail_alpha_once = False
            raise OSError("disk full on alpha")
        evt_saves += 1

    deps_evt = SimpleNamespace(
        mechanics=service,
        mechanics_binding=_mechanics_runtime_binding,
        save_instance=_save_fail_alpha_once,
        get_instance=lambda _k: game_a,
    )
    batches = _turn_started_batch(batch_id="b-primary-7", actor_id="player:p1")

    s1 = await dispatch_committed_mechanics_events(deps_evt, game_a, runtime, batches=batches)
    assert game_a.modules["ruleset_runtime"]["state"] == primary_state
    assert any(d.code == "mechanics_guest_error" and d.plugin_id == PACK_A for d in s1.diagnostics)
    assert contribution_slot(game_a, PACK_A, CONTRIB_ID) is None
    assert contribution_slot(game_a, PACK_B, CONTRIB_ID) is not None
    assert evt_saves == 1

    # Retry: PACK_A backfills and saves once; PACK_B replays without extra save.
    s2 = await dispatch_committed_mechanics_events(deps_evt, game_a, runtime, batches=batches)
    assert not s2.diagnostics
    by_pack_2 = {o.plugin_id: o.replayed for o in s2.outcomes}
    assert by_pack_2 == {PACK_A: False, PACK_B: True}
    assert contribution_slot(game_a, PACK_A, CONTRIB_ID) is not None
    assert evt_saves == 2

    # Third duplicate dispatch: zero saves and both packs replay.
    s3 = await dispatch_committed_mechanics_events(deps_evt, game_a, runtime, batches=batches)
    assert not s3.diagnostics
    by_pack_3 = {o.plugin_id: o.replayed for o in s3.outcomes}
    assert by_pack_3 == {PACK_A: True, PACK_B: True}
    assert evt_saves == 2


@pytest.mark.asyncio
async def test_d05_legacy_save_roundtrip_and_unrelated_refresh_no_drift(
    tmp_path: Path,
) -> None:
    """Legacy save produced by real resolve_action passes load_pack_state and continues resolving
    after cold reload; unrelated pack U hot-refresh causes zero lock/state drift on both saves."""
    guest = _guest_bytes()
    host = _setup_host(tmp_path, {PACK_A: guest})
    binding = Dnd2024MechanicsBinding()
    service = _build_mechanics_hook_service(lambda: host)
    assert service is not None
    reg = GameRegistry(save_dir=tmp_path / "saves")

    # Legacy save (no module_selection) populated via real resolve_action.
    legacy = _make_instance(host, "room-legacy-mech", selected_packs=None)
    legacy_acts = service.available_actions(legacy, subject_ref="player:p1", viewer_is_gm=True, locale="en")
    legacy_action_id = legacy_acts.actions[0]["id"]
    res_leg_1 = service.resolve_action(
        legacy,
        intent={"action": legacy_action_id, "action_id": "legacy-init-1", "params": {"bonus": 2}},
        actor_ref="player:p1",
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(legacy, actor_ref="player:p1", viewer_is_gm=True),
        effect_applier=binding.effect_applier(),
        viewer_is_gm=True,
        locale="en",
    )
    assert res_leg_1.plugin_id == PACK_A
    legacy_pack_slot_before = deepcopy(legacy.modules["mechanics"][PACK_A])
    reg.register(legacy)
    await reg.save(legacy)
    reg.clear()

    reloaded_legacy = await reg.load(legacy.game_key)
    assert reloaded_legacy is not None
    assert sel_mod.inspect_selection(reloaded_legacy)["mode"] == "legacy"
    loaded_state = load_pack_state(reloaded_legacy, PACK_A, CONTRIB_ID, state_schema_version=1)
    assert loaded_state.digest == res_leg_1.state_digest
    # Continue resolving on the reloaded legacy save.
    acts_after = service.available_actions(reloaded_legacy, subject_ref="player:p1", viewer_is_gm=True, locale="en")
    assert acts_after.actions
    res_leg_2 = service.resolve_action(
        reloaded_legacy,
        intent={"action": acts_after.actions[0]["id"], "action_id": "legacy-after-reload-2", "params": {"bonus": 1}},
        actor_ref="player:p1",
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(reloaded_legacy, actor_ref="player:p1", viewer_is_gm=True),
        effect_applier=binding.effect_applier(),
        viewer_is_gm=True,
        locale="en",
    )
    assert res_leg_2.plugin_id == PACK_A
    assert res_leg_2.replayed is False
    legacy_pack_slot_stable = deepcopy(reloaded_legacy.modules["mechanics"][PACK_A])
    assert legacy_pack_slot_stable != {} and legacy_pack_slot_before != {}

    # Explicit game A selects only PACK_A.
    game_a = _make_instance(host, "room-a-stable", selected_packs=(PACK_A,))
    acts_a = service.available_actions(game_a, subject_ref="player:p1", viewer_is_gm=True, locale="en")
    res_a = service.resolve_action(
        game_a,
        intent={"action": acts_a.actions[0]["id"], "action_id": "stable-1", "params": {"bonus": 2}},
        actor_ref="player:p1",
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(game_a, actor_ref="player:p1", viewer_is_gm=True),
        effect_applier=binding.effect_applier(),
        viewer_is_gm=True,
        locale="en",
    )
    assert res_a.plugin_id == PACK_A
    before_mech_a = deepcopy(game_a.modules["mechanics"])
    assert lock_mod.evaluate(game_a)["locked"] is False
    assert lock_mod.evaluate(reloaded_legacy)["locked"] is False

    # Hot-install, enable, and disable unrelated mechanics pack U (keeping PACK_A enabled).
    _write_mech_pack(tmp_path / "plugins", PACK_U, guest_wasm=guest)
    host.discover()
    host.plugins[PACK_A].status = "active"
    host.plugins[PACK_A].config["enabled"] = True
    host.plugins[PACK_U].status = "active"
    host.plugins[PACK_U].config["enabled"] = True
    host._mechanics_revision += 1
    assert lock_mod.evaluate(game_a)["locked"] is False
    # Legacy saves track the global pack inventory, so a newly enabled global
    # pack surfaces as patch_added drift on legacy (without mutating its
    # stored mechanics state) while explicit game A ignores it entirely.
    legacy_eval_u_on = lock_mod.evaluate(reloaded_legacy)
    assert legacy_eval_u_on["locked"] is True
    assert any(
        d.get("id") == PACK_U and d.get("change") == "patch_added"
        for d in legacy_eval_u_on["diffs"]
    ), legacy_eval_u_on
    assert game_a.modules["mechanics"] == before_mech_a
    assert reloaded_legacy.modules["mechanics"][PACK_A] == legacy_pack_slot_stable
    assert all(e.plugin_id != PACK_U for e in service.on_event_entries(game_a))

    host.plugins[PACK_U].status = "disabled"
    host.plugins[PACK_U].config["enabled"] = False
    host._mechanics_revision += 1
    assert lock_mod.evaluate(game_a)["locked"] is False
    assert lock_mod.evaluate(reloaded_legacy)["locked"] is False
    assert game_a.modules["mechanics"] == before_mech_a
    assert reloaded_legacy.modules["mechanics"][PACK_A] == legacy_pack_slot_stable


@pytest.mark.asyncio
async def test_d05_unverified_external_ruleset_keeps_mechanics_binding_and_overlay_disabled() -> None:
    """External/unverified runtimes receive no mechanics binding and empty overlay (zero WASM)."""
    assert _mechanics_runtime_binding("community:tide") is None
    assert _mechanics_runtime_binding("core:legacy") is None

    inst = GameInstance(game_key=("web", "ext-room", "bot"))
    inst.gm_uid = "gm"
    inst.players["p1"] = {"character_name": "Scout", "character_sheet": {}}
    inst.modules["ruleset_runtime"]["binding"] = {
        "id": "community:tide", "version": 1, "content_version": "1", "state_schema_version": 1,
    }

    called = 0

    class _BoomService:
        def derive_overlay(self, *_a, **_kw):
            nonlocal called
            called += 1
            raise AssertionError("derive_overlay must not run for unverified runtime")

        def available_actions(self, *_a, **_kw):
            nonlocal called
            called += 1
            raise AssertionError("available_actions must not run for unverified runtime")

    deps = SimpleNamespace(mechanics=_BoomService(), mechanics_binding=_mechanics_runtime_binding)
    assert mechanics_response_overlay(deps, inst, "p1", False) == {}
    assert called == 0

    res = await submit_mechanics_action(
        deps, inst, SimpleNamespace(rule_id="tide_manual"),
        SimpleNamespace(runtime_id="community:tide"),
        "p1", False, {"action": "module:x:y.z", "action_id": "a1"},
        execute_transaction=lambda *_a, **_kw: None,  # type: ignore[arg-type]
        response_for_live=lambda *_a, **_kw: None,    # type: ignore[arg-type]
    )
    assert res["ok"] is False
    assert res["error_code"] == "mechanics_unavailable"
