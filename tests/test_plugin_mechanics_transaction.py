"""Mechanics action transaction tests over a real GameInstance (L3b)."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.plugin_host.mechanics import (
    EffectMatrix,
    MechanicsActionContext,
    MechanicsBudgetLimits,
    MechanicsContribution,
    MechanicsRuntimeError,
    canonical_json,
    check_effect_fields,
    load_pack_state,
    pack_state_digest,
    run_mechanics_action,
    write_pack_state,
)
from src.plugin_host.mechanics import transaction as transaction_module
from src.plugin_host.mechanics.state import contribution_slot


def _validate_amount(effect):
    check_effect_fields(effect, required=frozenset({"amount"}))
    amount = effect["amount"]
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
        raise ValueError("amount must be a positive integer")
    return {"amount": amount}


TEST_EFFECT_MATRIX = EffectMatrix(
    runtime_id="core:test",
    validators={"deal_damage": _validate_amount, "heal": _validate_amount},
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
PLUGIN = "example.pack"
CONTRIB = "core-mechanics"


def _wasm(name: str) -> bytes:
    return (FIXTURES / f"{name}.wasm").read_bytes()


def _contribution(name: str = "guest_echo", **overrides) -> tuple[MechanicsContribution, bytes]:
    wasm = _wasm(name)
    values = {
        "plugin_id": PLUGIN,
        "contribution_id": CONTRIB,
        "digest": "sha256:" + hashlib.sha256(wasm).hexdigest(),
        "capabilities": ("rng", "state"),
        "state_schema_version": 1,
    }
    values.update(overrides)
    return MechanicsContribution(**values), wasm


def _resolver(ref) -> bool:
    return ref.kind == "npc" and ref.id in {"goblin", "ally"}


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_tx")
    instance.state = GameState.ACTIVE_ACTION
    instance.players["hero-1"] = {"name": "Hero", "hp": 10}
    instance.npcs["goblin"] = {"name": "Goblin", "hp": 7}
    instance.npcs["ally"] = {"name": "Ally", "hp": 5}
    return instance


def _context(**overrides) -> MechanicsActionContext:
    values = {
        "subject_ref": "player:hero-1",
        "action_id": "act-1",
        "viewer_is_gm": False,
        "round_index": 1,
        "turn_index": 0,
        "locale": "en",
    }
    values.update(overrides)
    return MechanicsActionContext(**values)


def _run(instance, name="guest_echo", *, context=None, input_payload=None, applier=None, **kwargs):
    contribution, wasm = _contribution(name, **kwargs.pop("contribution_overrides", {}))
    return run_mechanics_action(
        instance,
        contribution,
        wasm,
        hook=kwargs.pop("hook", "resolve"),
        context=context or _context(),
        input_payload=input_payload if input_payload is not None else {"intent": {"type": "use", "params": {}}},
        matrix=kwargs.pop("matrix", TEST_EFFECT_MATRIX),
        target_resolver=kwargs.pop("target_resolver", _resolver),
        effect_applier=applier,
        budget_limits=kwargs.pop("budget_limits", None),
        rng_scope_key=kwargs.pop("rng_scope_key", ""),
        entity_resolver=kwargs.pop("entity_resolver", None),
    )


def _error(callable_, *args, **kwargs) -> MechanicsRuntimeError:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value


def _damage_applier(log: list[dict]):
    def apply(staged, effect):
        log.append(effect)
        if effect["op"] == "deal_damage":
            staged.npcs["goblin"]["hp"] -= effect["amount"]
        elif effect["op"] == "heal":
            staged.npcs["ally"]["hp"] += effect["amount"]

    return apply


# ---- derive / guards -------------------------------------------------------


def test_derive_call_records_round_usage_and_rng_receipts() -> None:
    instance = _instance()
    outcome = _run(instance, "guest_echo", hook="derive", context=_context(action_id=""))
    assert outcome.replayed is False
    assert outcome.response == {"derived": {"demo.roll": "0x0000000c"}, "ok": True}
    assert outcome.rng_receipts == ({"stream": 1, "sides": 20, "value": 12, "counter": 0},)
    assert outcome.scopes == {}
    assert outcome.fuel_used > 0
    slot = contribution_slot(instance, PLUGIN, CONTRIB)
    assert slot is not None
    root = instance.modules["mechanics"]
    assert root["__round_budget__"]["round"] == 1
    assert root["__round_budget__"]["usage"]["calls"] == 1
    assert "round" not in (slot.get("budget") or {})
    assert "actions" not in slot


def test_resolve_and_event_require_action_id() -> None:
    instance = _instance()
    for hook in ("resolve", "on_event"):
        error = _error(_run, instance, "guest_echo", hook=hook, context=_context(action_id=""))
        assert error.code == "mechanics_payload_invalid"
    error = _error(_run, instance, "guest_echo", hook="migrate")
    assert error.code == "mechanics_unknown_hook"


def test_missing_subject_is_rejected() -> None:
    error = _error(
        _run, _instance(), "guest_echo", context=_context(subject_ref="player:missing"),
    )
    assert error.code == "mechanics_payload_invalid"


# ---- state -----------------------------------------------------------------


def test_state_updates_accumulate_and_clear() -> None:
    instance = _instance()
    first = _run(instance, "guest_state", context=_context(action_id="act-s1"))
    assert first.scopes == {"game": {"counter": 1}}
    assert first.state_digest == pack_state_digest(first.scopes)

    second = _run(instance, "guest_state_actor", context=_context(action_id="act-s2"))
    assert second.scopes == {
        "game": {"counter": 1},
        "actor:hero-1": {"marked": True},
    }

    cleared = _run(instance, "guest_state_clear", context=_context(action_id="act-s3"))
    assert cleared.scopes == {"actor:hero-1": {"marked": True}}
    loaded = load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1)
    assert loaded.scopes == cleared.scopes
    assert loaded.digest == cleared.state_digest


def test_state_capability_is_required_to_read_or_write_pack_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance = _instance()
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"counter": 5}})
    seen: list[dict] = []
    original_execute = transaction_module.execute_guest

    def capture_execute(wasm, request, **kwargs):
        seen.append(request)
        return original_execute(wasm, request, **kwargs)

    monkeypatch.setattr(transaction_module, "execute_guest", capture_execute)
    error = _error(
        _run,
        instance,
        "guest_state",
        context=_context(action_id="act-nostate"),
        contribution_overrides={"capabilities": ("rng",)},
    )
    assert error.code == "mechanics_payload_invalid"
    assert seen and seen[0]["state"]["pack"] == {}
    assert load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1).scopes == {
        "game": {"counter": 5},
    }
    # A guest without the state capability that returns no state still runs.
    outcome = _run(
        instance,
        "guest_echo",
        hook="derive",
        contribution_overrides={"capabilities": ("rng",)},
    )
    assert outcome.replayed is False
    assert load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1).scopes == {
        "game": {"counter": 5},
    }


def test_seed_is_derived_on_staged_copy_only_when_commit_succeeds() -> None:
    from src.engine.modules import ruleset_runtime

    instance = _instance()
    state = ruleset_runtime.state(instance)
    state.pop("dice", None)
    error = _error(
        _run,
        instance,
        "guest_guest_error",
        context=_context(action_id="act-seed-fail"),
        rng_scope_key="seed:test:resolve",
    )
    assert error.code == "mechanics_guest_error"
    assert "seed" not in (ruleset_runtime.state(instance).get("dice") or {})

    instance = _instance()
    ruleset_runtime.state(instance).pop("dice", None)
    outcome = _run(
        instance,
        "guest_hook_router_rng",
        context=_context(action_id="act-seed-ok"),
        rng_scope_key="seed:test:resolve",
    )
    assert outcome.replayed is False
    seed = ruleset_runtime.state(instance)["dice"]["seed"]
    assert isinstance(seed, str) and len(seed) == 64


def test_state_version_mismatch_blocks_before_guest_runs() -> None:
    instance = _instance()
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=2, scopes={})
    before = canonical_json(contribution_slot(instance, PLUGIN, CONTRIB))
    error = _error(_run, instance, "guest_state", context=_context(action_id="act-v"))
    assert error.code == "mechanics_state_version_mismatch"
    assert canonical_json(contribution_slot(instance, PLUGIN, CONTRIB)) == before


# ---- effects ---------------------------------------------------------------


def test_effects_apply_atomically_inside_the_staged_transaction() -> None:
    instance = _instance()
    log: list[dict] = []
    outcome = _run(instance, "guest_effects_state", applier=_damage_applier(log))
    assert outcome.effects == (
        {
            "amount": 3,
            "op": "deal_damage",
            "target": {"id": "goblin", "kind": "npc", "source": f"module:{PLUGIN}"},
        },
    )
    assert len(log) == 1
    assert instance.npcs["goblin"]["hp"] == 4
    assert outcome.scopes == {"game": {"counter": 1}}
    assert load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1).scopes == {
        "game": {"counter": 1},
    }


def test_invalid_effect_rejects_the_whole_batch_before_any_apply() -> None:
    instance = _instance()
    log: list[dict] = []
    error = _error(_run, instance, "guest_effect_two", applier=_damage_applier(log))
    assert error.code == "mechanics_effect_rejected"
    assert log == []
    assert instance.npcs["goblin"]["hp"] == 7
    assert instance.npcs["ally"]["hp"] == 5
    assert "mechanics" not in instance.modules


def test_effect_unknown_key_and_unsupported_op_are_rejected() -> None:
    instance = _instance()
    log: list[dict] = []
    assert _error(
        _run, instance, "guest_effect_unknown_key", applier=_damage_applier(log),
    ).code == "mechanics_effect_rejected"
    assert log == []
    assert _error(
        _run, instance, "guest_effect_unsupported", applier=_damage_applier(log),
    ).code == "mechanics_effect_unsupported"
    assert log == []
    assert instance.modules.get("mechanics") is None


def test_effects_without_an_applier_are_rejected() -> None:
    instance = _instance()
    error = _error(_run, instance, "guest_effects")
    assert error.code == "mechanics_effect_rejected"
    assert "mechanics" not in instance.modules


def test_applier_failure_rolls_back_state_and_slot() -> None:
    instance = _instance()
    seen: list[dict] = []

    def failing_applier(staged, effect):
        seen.append(effect)
        if len(seen) == 1:
            staged.npcs["goblin"]["hp"] = 0
            raise RuntimeError("boom")

    error = _error(_run, instance, "guest_effect_two_valid", applier=failing_applier)
    assert error.code == "mechanics_effect_rejected"
    assert instance.npcs["goblin"]["hp"] == 7
    assert instance.npcs["ally"]["hp"] == 5
    assert "mechanics" not in instance.modules


def test_transaction_fence_rejects_concurrent_live_mutation() -> None:
    instance = _instance()

    def concurrent_applier(staged, effect):
        instance.npcs["goblin"]["hp"] = 999

    error = _error(_run, instance, "guest_effects", applier=concurrent_applier)
    assert error.code == "mechanics_payload_invalid"
    assert instance.modules.get("mechanics") is None


# ---- idempotency / replay --------------------------------------------------


def test_idempotent_replay_returns_recorded_result_without_rerunning_guest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance = _instance()
    calls = {"guest": 0}
    original_execute = transaction_module.execute_guest

    def counting_execute(*args, **kwargs):
        calls["guest"] += 1
        return original_execute(*args, **kwargs)

    monkeypatch.setattr(transaction_module, "execute_guest", counting_execute)
    log: list[dict] = []
    applier = _damage_applier(log)
    first = _run(instance, "guest_effects", applier=applier)
    second = _run(instance, "guest_effects", applier=applier)
    assert first.replayed is False
    assert second.replayed is True
    assert second.response == first.response
    assert second.rng_receipts == first.rng_receipts
    assert second.effects == first.effects
    assert calls["guest"] == 1
    assert len(log) == 1
    assert instance.npcs["goblin"]["hp"] == 4


def test_replay_is_byte_identical() -> None:
    instance = _instance()
    first = _run(instance, "guest_hook_router_rng")
    replay = _run(instance, "guest_hook_router_rng")
    assert canonical_json(first.response) == canonical_json(replay.response)
    assert canonical_json(list(first.rng_receipts)) == canonical_json(list(replay.rng_receipts))
    assert first.scopes == replay.scopes
    assert first.state_digest == replay.state_digest


def test_replay_returns_recorded_state_digest_after_later_state_changes() -> None:
    instance = _instance()
    first = _run(instance, "guest_state", context=_context(action_id="act-d1"))
    later = _run(instance, "guest_state_actor", context=_context(action_id="act-d2"))
    assert first.state_digest != later.state_digest
    replay = _run(instance, "guest_state", context=_context(action_id="act-d1"))
    assert replay.replayed is True
    assert replay.state_digest == first.state_digest


def test_reusing_action_id_with_different_request_fails_closed() -> None:
    instance = _instance()
    _run(instance, "guest_hook_router_rng")
    error = _error(
        _run,
        instance,
        "guest_hook_router_rng",
        input_payload={"intent": {"type": "other", "params": {}}},
    )
    assert error.code == "mechanics_payload_invalid"


def test_action_replay_survives_save_roundtrip() -> None:
    instance = _instance()
    first = _run(instance, "guest_effects_state", applier=_damage_applier([]))
    loaded = GameInstance.from_dict(instance.to_dict())
    assert loaded.npcs["goblin"]["hp"] == 4
    replay = _run(loaded, "guest_effects_state", applier=_damage_applier([]))
    assert replay.replayed is True
    assert replay.response == first.response
    assert replay.scopes == first.scopes
    assert loaded.npcs["goblin"]["hp"] == 4


# ---- aggregate budgets -----------------------------------------------------


def test_action_fuel_and_elapsed_ceilings_reject_before_commit() -> None:
    instance = _instance()
    error = _error(
        _run, instance, "guest_effects", applier=_damage_applier([]),
        budget_limits=MechanicsBudgetLimits(action_max_fuel=0),
    )
    assert error.code == "mechanics_fuel_exhausted"
    assert instance.npcs["goblin"]["hp"] == 7
    assert "mechanics" not in instance.modules
    error = _error(
        _run, instance, "guest_effects", applier=_damage_applier([]),
        budget_limits=MechanicsBudgetLimits(action_max_elapsed_ms=0),
    )
    assert error.code == "mechanics_timeout"
    assert instance.npcs["goblin"]["hp"] == 7


def test_round_call_budget_blocks_next_action_and_resets_next_round() -> None:
    instance = _instance()
    limits = MechanicsBudgetLimits(round_max_calls=1)
    _run(instance, "guest_state", context=_context(action_id="act-r1"), budget_limits=limits)
    error = _error(
        _run,
        instance,
        "guest_state_actor",
        context=_context(action_id="act-r2"),
        budget_limits=limits,
    )
    assert error.code == "mechanics_fuel_exhausted"
    assert load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1).scopes == {
        "game": {"counter": 1},
    }
    # New round resets the round counters.
    third = _run(
        instance,
        "guest_state_actor",
        context=_context(action_id="act-r3", round_index=2),
        budget_limits=limits,
    )
    assert third.replayed is False
    assert third.scopes == {"game": {"counter": 1}, "actor:hero-1": {"marked": True}}


def test_round_elapsed_budget_rejects_with_timeout() -> None:
    instance = _instance()
    error = _error(
        _run,
        instance,
        "guest_hook_router_rng",
        budget_limits=MechanicsBudgetLimits(round_max_elapsed_ms=0),
    )
    assert error.code == "mechanics_timeout"
    assert instance.modules.get("mechanics") is None


# ---- cross-process replay determinism --------------------------------------


def test_cross_process_replay_is_byte_identical() -> None:
    instance = _instance()
    outcome = _run(instance, "guest_effects_state", applier=_damage_applier([]))
    in_process = hashlib.sha256(
        canonical_json({
            "effects": list(outcome.effects),
            "response": dict(outcome.response),
            "rng": list(outcome.rng_receipts),
            "scopes": dict(outcome.scopes),
            "state_digest": outcome.state_digest,
        })
    ).hexdigest()

    script = """
import hashlib
import sys
from pathlib import Path

ROOT = Path(__ROOT__)
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.plugin_host.mechanics import (
    EffectMatrix,
    MechanicsActionContext,
    MechanicsContribution,
    canonical_json,
    check_effect_fields,
    run_mechanics_action,
)


def _validate_amount(effect):
    check_effect_fields(effect, required=frozenset({"amount"}))
    amount = effect["amount"]
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
        raise ValueError("amount must be a positive integer")
    return {"amount": amount}


TEST_EFFECT_MATRIX = EffectMatrix(
    runtime_id="core:test",
    validators={"deal_damage": _validate_amount, "heal": _validate_amount},
)

wasm = (ROOT / "tests" / "fixtures" / "mechanics" / "guest_effects_state.wasm").read_bytes()
contrib = MechanicsContribution(
    plugin_id="example.pack",
    contribution_id="core-mechanics",
    digest="sha256:" + hashlib.sha256(wasm).hexdigest(),
)
inst = GameInstance(game_key=("web", "target", "account"), run_id="run_tx")
inst.state = GameState.ACTIVE_ACTION
inst.players["hero-1"] = {"name": "Hero", "hp": 10}
inst.npcs["goblin"] = {"name": "Goblin", "hp": 7}
inst.npcs["ally"] = {"name": "Ally", "hp": 5}
ctx = MechanicsActionContext(subject_ref="player:hero-1", action_id="act-1", round_index=1)
out = run_mechanics_action(
    inst,
    contrib,
    wasm,
    hook="resolve",
    context=ctx,
    input_payload={"intent": {"type": "use", "params": {}}},
    matrix=TEST_EFFECT_MATRIX,
    target_resolver=lambda ref: ref.kind == "npc" and ref.id in {"goblin", "ally"},
    effect_applier=lambda staged, effect: None,
)
payload = canonical_json({
    "effects": list(out.effects),
    "response": dict(out.response),
    "rng": list(out.rng_receipts),
    "scopes": dict(out.scopes),
    "state_digest": out.state_digest,
})
print(hashlib.sha256(payload).hexdigest())
""".replace("__ROOT__", repr(str(ROOT)))
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        part
        for part in (str(ROOT), str(ROOT / "src"), env.get("PYTHONPATH", ""))
        if part
    )
    digests = []
    for _ in range(2):
        proc = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        assert proc.returncode == 0, proc.stderr[-2000:]
        digests.append(proc.stdout.strip().splitlines()[-1])
    assert digests == [in_process, in_process]

# ---- review hardening: shared round budget, failure usage, entity port ----


def test_round_budget_is_shared_across_contributions() -> None:
    instance = _instance()
    limits = MechanicsBudgetLimits(round_max_calls=1)
    _run(instance, "guest_state", context=_context(action_id="act-r1"), budget_limits=limits)
    error = _error(
        _run,
        instance,
        "guest_state_actor",
        context=_context(action_id="act-r2"),
        budget_limits=limits,
        contribution_overrides={"contribution_id": "other-mechanics"},
    )
    assert error.code == "mechanics_fuel_exhausted"
    assert contribution_slot(instance, PLUGIN, "other-mechanics") is None


def test_failed_call_exposes_consumed_budget_for_charging() -> None:
    from src.plugin_host.mechanics.budget import (
        charge_failed_usage,
        read_instance_round_usage,
    )

    instance = _instance()

    def failing(staged, effect):
        raise ValueError("boom")

    error = _error(_run, instance, "guest_effects", applier=failing)
    assert error.code == "mechanics_effect_rejected"
    assert getattr(error, "mechanics_fuel_used", 0) > 0
    assert isinstance(getattr(error, "mechanics_elapsed_ms", None), int)
    assert "mechanics" not in instance.modules
    charge_failed_usage(
        instance, 1,
        fuel=error.mechanics_fuel_used, elapsed_ms=error.mechanics_elapsed_ms,
    )
    used = read_instance_round_usage(instance, 1)
    assert used.calls == 1 and used.fuel == error.mechanics_fuel_used
    blocked = _error(
        _run, instance, "guest_echo",
        budget_limits=MechanicsBudgetLimits(round_max_fuel=1),
    )
    assert blocked.code == "mechanics_fuel_exhausted"


def test_entity_resolver_lets_ruleset_subject_run_the_action() -> None:
    instance = _instance()
    enemy = {"name": "Goblin", "health": {"hp": 7}}

    def resolver(ref: str):
        return enemy if ref == "enemy:goblin" else None

    context = _context(subject_ref="enemy:goblin", action_id="act-enemy")
    assert _error(_run, instance, "guest_state", context=context).code == (
        "mechanics_payload_invalid"
    )
    outcome = _run(instance, "guest_state", context=context, entity_resolver=resolver)
    assert outcome.replayed is False
    assert outcome.response["ok"] is True

# ---- review round 2: readonly gate, round/turn passthrough, shared tx -----


def test_readonly_hook_requires_state_capability_and_passes_round_context(monkeypatch) -> None:
    from src.plugin_host.mechanics.transaction import run_mechanics_readonly, write_pack_state

    instance = _instance()
    write_pack_state(
        instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"secret": 7}},
    )
    captured = {}
    real_request = transaction_module.build_action_request
    real_canonical = transaction_module.build_canonical_state

    def capture_request(contribution, **kwargs):
        captured.update(kwargs)
        return real_request(contribution, **kwargs)

    def capture_canonical(*args, **kwargs):
        captured["canonical_kwargs"] = kwargs
        return real_canonical(*args, **kwargs)

    monkeypatch.setattr(transaction_module, "build_action_request", capture_request)
    monkeypatch.setattr(transaction_module, "build_canonical_state", capture_canonical)

    # Without the state capability the existing pack scopes are not exposed.
    contribution, wasm = _contribution("guest_echo", capabilities=("rng",))
    context = _context(action_id="", round_index=4, turn_index=2)
    outcome = run_mechanics_readonly(
        instance, contribution, wasm, hook="derive", context=context,
    )
    assert outcome.response["ok"] is True
    assert captured["pack_scopes"] == {}
    assert captured["canonical_kwargs"]["round_index"] == 4
    assert captured["canonical_kwargs"]["turn_index"] == 2
    assert captured["canonical_kwargs"]["entity_resolver"] is None

    # With the state capability the pack scopes are visible.
    contribution, wasm = _contribution("guest_echo", capabilities=("rng", "state"))
    run_mechanics_readonly(instance, contribution, wasm, hook="derive", context=context)
    assert captured["pack_scopes"] == {"game": {"secret": 7}}


def test_shared_staged_transaction_is_not_nested_or_published() -> None:
    from src.engine.staged_transaction import StagedGameTransaction

    instance = _instance()
    transaction = StagedGameTransaction(instance)
    staged = transaction.staged
    contribution, wasm = _contribution("guest_state")
    outcome = run_mechanics_action(
        staged,
        contribution,
        wasm,
        hook="resolve",
        context=_context(action_id="act-shared"),
        input_payload={"intent": {"type": "use", "params": {}}},
        matrix=TEST_EFFECT_MATRIX,
        target_resolver=_resolver,
        staged_transaction=transaction,
    )
    assert outcome.replayed is False
    # The runner planned on the caller-owned staged copy and left the live
    # instance untouched; the caller publishes once.
    assert "mechanics" not in instance.modules
    assert transaction.has_changes()
    transaction.publish(instance, verified=True)
    assert load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1).scopes == {
        "game": {"counter": 1},
    }
