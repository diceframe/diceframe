"""Mechanics sandbox ABI v1 conformance: all 18 runtime codes plus the example pack.

The negative matrix runs mostly without the optional ``wasmtime`` dependency;
the executor-level cases are skipped when it is absent.  The positive flow
drives the synthetic ``mechanics-demo`` example through all four hooks.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import ruleset_runtime
from src.plugin_host.mechanics import (
    MECHANICS_RUNTIME_DIAGNOSTIC_CODES,
    EffectMatrix,
    MechanicsCallLimits,
    MechanicsCatalog,
    MechanicsContribution,
    MechanicsHookService,
    MechanicsRuntimeError,
    RngLedger,
    apply_state_updates,
    canonical_json,
    check_effect_fields,
    decode_canonical_json,
    execute_guest,
    load_pack_state,
    validate_effect_batch,
    validate_request,
    wasmtime_available,
    write_pack_state,
)
from src.plugin_host.mechanics.catalog import MechanicsSource
from src.plugin_host.mechanics_manifest import FUEL_MIN, TIMEOUT_MIN, validate_mechanics_contribution
from src.plugin_host.mechanics.runtime import verify_guest_digest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
EXAMPLE_PACK = ROOT / "plugins" / "examples" / "mechanics-demo"
EXAMPLE_PLUGIN = "mechanics-demo"
EXAMPLE_CONTRIB = "demo-mechanics"
EXAMPLE_NS = f"module:{EXAMPLE_PLUGIN}:{EXAMPLE_CONTRIB}"
HAVE_WASMTIME = wasmtime_available()
requires_wasmtime = pytest.mark.skipif(
    not HAVE_WASMTIME, reason="optional wasmtime dependency is not installed",
)


def _wasm(name: str) -> bytes:
    return (FIXTURES / f"{name}.wasm").read_bytes()


def _request(**overrides: object) -> dict:
    request = {
        "api_version": 1,
        "hook": "resolve",
        "pack": {"id": "example.pack", "contribution": "demo-mechanics", "version": "1.0.0"},
        "context": {"action_id": "act-0001", "actor": {"ref": "player:hero-1"}, "round": 1},
        "state": {"canonical": {}, "pack": {}},
        "input": {"intent": {"type": "mechanics.action", "action": "x", "params": {}}},
    }
    request.update(overrides)
    return request


def _error(callable_, *args, **kwargs) -> MechanicsRuntimeError:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value


def _validate_amount(effect):
    check_effect_fields(effect, required=frozenset({"amount"}))
    amount = effect["amount"]
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
        raise ValueError("amount must be a positive integer")
    return {"amount": amount}


TEST_MATRIX = EffectMatrix(runtime_id="core:test", validators={"deal_damage": _validate_amount})


def _resolver(ref) -> bool:
    return ref.kind == "npc" and ref.id in {"goblin", "ally"}


# ---- 18-code negative matrix -------------------------------------------------


def _case_unsupported_api_version(tmp_path, monkeypatch) -> str:
    return _error(validate_request, _request(api_version=2)).code


def _case_unknown_hook(tmp_path, monkeypatch) -> str:
    return _error(validate_request, _request(hook="cast_spell")).code


def _case_unknown_capability(tmp_path, monkeypatch) -> str:
    return _error(
        execute_guest, b"\x00asm\x01\x00\x00\x00", _request(), capabilities=("clock",),
    ).code


def _case_entry_missing(tmp_path, monkeypatch) -> str:
    entry = {
        "kind": "mechanics",
        "contribution_id": "demo-mechanics",
        "entry": "mechanics/missing.wasm",
        "sha256": "sha256:" + "0" * 64,
        "api_version": 1,
        "hooks": ["resolve"],
        "capabilities": [],
        "state_schema_version": 1,
    }
    blockers = validate_mechanics_contribution(entry, directory=tmp_path)
    return "mechanics_entry_missing" if "mechanics_entry_missing" in blockers else repr(blockers)


def _case_digest_mismatch(tmp_path, monkeypatch) -> str:
    return _error(verify_guest_digest, b"not the declared guest", "sha256:" + "0" * 64).code


def _case_host_unavailable(tmp_path, monkeypatch) -> str:
    monkeypatch.setitem(sys.modules, "wasmtime", None)
    return _error(execute_guest, b"\x00asm\x01\x00\x00\x00", _request()).code


def _case_import_forbidden(tmp_path, monkeypatch) -> str:
    return _error(
        execute_guest, _wasm("guest_wasi"), _request(), capabilities=("rng",),
    ).code


def _case_payload_invalid(tmp_path, monkeypatch) -> str:
    return _error(decode_canonical_json, b'{"a":1, "b":2}').code


def _case_payload_too_large(tmp_path, monkeypatch) -> str:
    return _error(canonical_json, {"blob": "x" * 64}, max_bytes=16).code


def _case_payload_float_forbidden(tmp_path, monkeypatch) -> str:
    return _error(decode_canonical_json, b'{"ratio":1.5}').code


def _case_fuel_exhausted(tmp_path, monkeypatch) -> str:
    return _error(
        execute_guest,
        _wasm("guest_loop"),
        _request(),
        limits=MechanicsCallLimits(fuel_per_call=FUEL_MIN),
    ).code


def _case_timeout(tmp_path, monkeypatch) -> str:
    import wasmtime

    wasm = bytes(wasmtime.wat2wasm(
        """
        (module
          (import "df" "rng_i32" (func $rng (param i32 i32) (result i32)))
          (memory (export "memory") 1 1)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64)
            (drop (call $rng (i32.const 1) (i32.const 20)))
            (loop $l
              (br $l))
            (i64.const 0))
        )
        """
    ))

    def _slow_supplier(stream: int, sides: int, counter: int) -> int:
        time.sleep((TIMEOUT_MIN + 40) / 1000.0)
        return 1

    return _error(
        execute_guest,
        wasm,
        _request(),
        capabilities=("rng",),
        limits=MechanicsCallLimits(timeout_ms=TIMEOUT_MIN),
        rng=RngLedger(supplier=_slow_supplier),
    ).code


def _case_guest_error(tmp_path, monkeypatch) -> str:
    return _error(execute_guest, _wasm("guest_missing_export"), _request()).code


def _case_rng_mismatch(tmp_path, monkeypatch) -> str:
    ledger = RngLedger(
        recorded=[{"stream": 1, "sides": 6, "value": 3, "counter": 0}],
    )
    assert ledger.roll(2, 6) == 0  # recorded stream 1 != requested stream 2
    return _error(ledger.verify_complete).code


def _case_effect_unsupported(tmp_path, monkeypatch) -> str:
    return _error(
        validate_effect_batch,
        [{"op": "force_save", "target": "npc:goblin"}],
        matrix=TEST_MATRIX,
        target_resolver=_resolver,
        default_source="module:demo",
    ).code


def _case_effect_rejected(tmp_path, monkeypatch) -> str:
    return _error(
        validate_effect_batch,
        [{"op": "deal_damage", "target": "npc:not-there", "amount": 2}],
        matrix=TEST_MATRIX,
        target_resolver=_resolver,
        default_source="module:demo",
    ).code


def _case_state_too_large(tmp_path, monkeypatch) -> str:
    return _error(
        apply_state_updates,
        {},
        [{"scope": "game", "value": {"blob": "x" * 70_000}}],
    ).code


def _case_state_version_mismatch(tmp_path, monkeypatch) -> str:
    instance = _instance()
    write_pack_state(
        instance, EXAMPLE_PLUGIN, EXAMPLE_CONTRIB,
        state_schema_version=2, scopes={"game": {"a": 1}},
    )
    return _error(
        load_pack_state, instance, EXAMPLE_PLUGIN, EXAMPLE_CONTRIB, state_schema_version=1,
    ).code


CONFORMANCE_CASES = {
    "mechanics_unsupported_api_version": _case_unsupported_api_version,
    "mechanics_unknown_hook": _case_unknown_hook,
    "mechanics_unknown_capability": _case_unknown_capability,
    "mechanics_entry_missing": _case_entry_missing,
    "mechanics_digest_mismatch": _case_digest_mismatch,
    "mechanics_host_unavailable": _case_host_unavailable,
    "mechanics_import_forbidden": _case_import_forbidden,
    "mechanics_payload_invalid": _case_payload_invalid,
    "mechanics_payload_too_large": _case_payload_too_large,
    "mechanics_payload_float_forbidden": _case_payload_float_forbidden,
    "mechanics_fuel_exhausted": _case_fuel_exhausted,
    "mechanics_timeout": _case_timeout,
    "mechanics_guest_error": _case_guest_error,
    "mechanics_rng_mismatch": _case_rng_mismatch,
    "mechanics_effect_unsupported": _case_effect_unsupported,
    "mechanics_effect_rejected": _case_effect_rejected,
    "mechanics_state_too_large": _case_state_too_large,
    "mechanics_state_version_mismatch": _case_state_version_mismatch,
}


def test_the_matrix_covers_every_registered_runtime_code() -> None:
    assert tuple(CONFORMANCE_CASES) == MECHANICS_RUNTIME_DIAGNOSTIC_CODES
    assert len(CONFORMANCE_CASES) == 18


WASMTIME_DEPENDENT_CASES = frozenset({
    "mechanics_import_forbidden",
    "mechanics_fuel_exhausted",
    "mechanics_timeout",
    "mechanics_guest_error",
})


@pytest.mark.parametrize("code", list(CONFORMANCE_CASES))
def test_each_runtime_code_has_a_failing_negative_case(
    code: str, tmp_path, monkeypatch,
) -> None:
    if code in WASMTIME_DEPENDENT_CASES and not HAVE_WASMTIME:
        pytest.skip("optional wasmtime dependency is not installed")
    observed = CONFORMANCE_CASES[code](tmp_path, monkeypatch)
    assert observed == code


# ---- positive flow over the synthetic example pack ---------------------------


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_conformance")
    instance.state = GameState.ACTIVE_ACTION
    instance.players["hero-1"] = {
        "name": "Hero",
        "character_sheet": {
            "ruleset_character": {
                "resources": {
                    "hp": 12, "max_hp": 12, "class": {}, "species": {},
                },
                "conditions": {},
            },
        },
    }
    state = ruleset_runtime.state(instance)
    state["dice"] = {"seed": "c" * 64}
    state["combat"] = {
        "round": 1,
        "turn_index": 0,
        "enemies": {"goblin": {"hp": 7, "max_hp": 7, "temp_hp": 0, "conditions": {}}},
    }
    return instance


def _example_service() -> MechanicsHookService:
    manifest = json.loads((EXAMPLE_PACK / "plugin.json").read_text(encoding="utf-8"))
    source = MechanicsSource(
        plugin_id=EXAMPLE_PLUGIN, directory=EXAMPLE_PACK, manifest=manifest, enabled=True,
    )
    catalog = MechanicsCatalog.from_sources([source])
    assert catalog.diagnostics == ()
    assert len(catalog.entries) == 1
    return MechanicsHookService(catalog)


def _applier(log: list[dict]):
    def apply(staged, effect):
        log.append(effect)
        enemy = ruleset_runtime.state(staged)["combat"]["enemies"][effect["target"]["id"]]
        enemy["hp"] = max(0, enemy["hp"] - effect["amount"])

    return apply


@requires_wasmtime
def test_example_pack_runs_all_four_hooks_with_namespacing_idempotency_and_no_cascade() -> None:
    instance = _instance()
    service = _example_service()

    derived = service.derive_overlay(instance, subject_ref="player:hero-1", round_index=1)
    assert derived.diagnostics == ()
    assert derived.derived == {f"{EXAMPLE_NS}.strike_bonus": 2}
    assert derived.views == {}

    offered = service.available_actions(instance, subject_ref="player:hero-1", round_index=1)
    assert offered.diagnostics == ()
    assert len(offered.actions) == 1
    action = offered.actions[0]
    assert action["id"] == f"{EXAMPLE_NS}.strike"
    assert action["source"] == EXAMPLE_NS

    # Read-only hooks must not create a mechanics slot, record or budget entry.
    assert "mechanics" not in instance.modules

    applied: list[dict] = []
    intent = {
        "type": "mechanics.action",
        "action": action["id"],
        "action_id": "act-conf-1",
        "params": {"target": "npc:goblin"},
    }
    outcome = service.resolve_action(
        instance,
        intent=intent,
        actor_ref="player:hero-1",
        matrix=TEST_MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier(applied),
        round_index=1,
    )
    assert outcome.replayed is False
    assert outcome.effects == (
        {
            "amount": 2,
            "op": "deal_damage",
            "target": {"source": f"module:{EXAMPLE_PLUGIN}", "kind": "npc", "id": "goblin"},
        },
    )
    assert len(outcome.rng_receipts) == 1
    assert outcome.rng_receipts[0]["stream"] == 1
    assert outcome.rng_receipts[0]["sides"] == 6
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin"]["hp"] == 5
    assert instance.modules["mechanics"][EXAMPLE_PLUGIN][EXAMPLE_CONTRIB]["scopes"] == {
        "game": {"strikes": 1},
    }
    assert len(applied) == 1

    replay = service.resolve_action(
        instance,
        intent=intent,
        actor_ref="player:hero-1",
        matrix=TEST_MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier(applied),
        round_index=1,
    )
    assert replay.replayed is True
    assert replay.rng_receipts == outcome.rng_receipts
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin"]["hp"] == 5
    assert len(applied) == 1

    # Events originating from mechanics effects never re-enter the hook.
    cascade = service.dispatch_event(
        instance,
        event_id="evt-cascade",
        event_type="damage_applied",
        payload={"source": "mechanics", "target": "npc:goblin"},
        actor_ref="player:hero-1",
        matrix=TEST_MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier(applied),
        round_index=1,
    )
    assert cascade.outcomes == ()
    assert instance.modules["mechanics"][EXAMPLE_PLUGIN][EXAMPLE_CONTRIB]["scopes"] == {
        "game": {"strikes": 1},
    }

    event = service.dispatch_event(
        instance,
        event_id="evt-conf-1",
        event_type="damage_applied",
        payload={"target": "npc:goblin"},
        actor_ref="player:hero-1",
        matrix=TEST_MATRIX,
        target_resolver=_resolver,
        effect_applier=_applier(applied),
        round_index=1,
    )
    assert event.diagnostics == ()
    assert len(event.outcomes) == 1
    assert event.outcomes[0].view == {"note": "event"}
    assert instance.modules["mechanics"][EXAMPLE_PLUGIN][EXAMPLE_CONTRIB]["scopes"] == {
        "game": {"events": 1},
    }


@requires_wasmtime
def test_example_guest_digest_is_verified_against_the_manifest() -> None:
    manifest = json.loads((EXAMPLE_PACK / "plugin.json").read_text(encoding="utf-8"))
    entry = manifest["declared_contributions"][0]
    wasm = (EXAMPLE_PACK / entry["entry"]).read_bytes()
    contribution = MechanicsContribution(
        plugin_id=EXAMPLE_PLUGIN,
        contribution_id=EXAMPLE_CONTRIB,
        digest=entry["sha256"],
    )
    assert contribution.digest == "sha256:" + hashlib.sha256(wasm).hexdigest()
