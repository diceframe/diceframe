"""B03: OutcomeReceipt derivation, turn continuation projection and V06 semantics.

Also pins the three B02 review hand-offs scheduled for B03:
F-R1 (corrupt slot recovery returns structured not-ok), F-R2 (tampered unenabled
control mode fails closed), F-R4 (mechanics rejection after ``committing`` leaves
zero live residue and does not burn the idempotency key).
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.engine import decision_control as dc
from src.engine import turn_control as generic_tc
from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.contracts import DecisionOutcomeRuntime
from src.rulesets.dnd2024.combat import turn_control as bridge
from src.webui.assembly.decision_turn_submission import (
    recover_turn_control_transaction,
    submit_turn_decision_transaction,
)
from tests.test_decision_turn_control import (
    FixedRng,
    _context,
    _current,
    _no_save,
    _session_fields,
    _table,
    _turn_intent,
    _version,
)

_ENEMY = "enemy:goblin-1"
_ENEMY2 = "enemy:goblin-2"
_GM = "player:gm"
_AI1 = "player:ai1"


def _outcome_mod() -> Any:
    return importlib.import_module(
        "src.rulesets.dnd2024.combat.outcome_receipt",
    )


def _cont_mod() -> Any:
    return importlib.import_module("src.engine.turn_continuation")


def _choice_intent(
    instance: Any, engine: Any, choice_type: str, *, idem: str | None = None,
    tag: str = "b03", **extra: Any,
) -> dict[str, Any]:
    payload = _turn_intent(instance, engine, choice_type, tag=tag)
    payload.update(extra)
    if idem is not None:
        payload["idempotency_key"] = idem
    return payload


async def _submit_choice(
    instance: Any, runtime: Any, engine: Any, payload: dict[str, Any], *,
    rng_value: int = 18, save_instance: Any = None, manual_only: bool = False,
) -> Any:
    kwargs: dict[str, Any] = (
        {"automatic_segment": lambda *_args: ([], [])} if manual_only else {}
    )
    return await submit_turn_decision_transaction(
        instance, runtime, payload,
        prepare_decision=bridge.make_turn_decision_preparer(engine),
        effective_requester="gm", requester_is_gm=True,
        save_instance=save_instance or _no_save,
        rng_factory=lambda: FixedRng(rng_value),
        **kwargs,
    )


def _historical_view(receipt: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "schema_version", "receipt_ref", "batch_id", "segment_index", "ledger_index",
        "decision_ref", "intent_id", "intent_type", "actor_id", "revision",
        "ledger_confirmed", "segment", "checks", "damage", "healing",
        "conditions", "resources_spent", "positions", "visible_reactions",
        "observations",
    )
    return {key: receipt[key] for key in keys}


def _active_session(instance: Any) -> dict[str, Any]:
    scope = bridge.encounter_scope_id(instance)
    control = generic_tc.read_control(instance, scope)
    assert isinstance(control, dict)
    active = control.get("active_session")
    assert isinstance(active, dict)
    return active


def _turn_id_now(instance: Any, engine: Any) -> str:
    om = _outcome_mod()
    return str(om.turn_context_projection(instance, engine)["turn_id"])


def _bound_plan(instance: Any, engine: Any, **extra: Any) -> dict[str, Any]:
    om = _outcome_mod()
    base_view = om.turn_context_projection(instance, engine)
    plan: dict[str, Any] = {
        "actor_ref": base_view["actor_ref"],
        "turn_id": base_view["turn_id"],
        "controller_epoch": base_view.get("controller_epoch"),
        "remaining_steps": [],
    }
    plan.update(extra)
    return plan


# ---------------------------------------------------------------------------
# V06 / 11.2: receipt derived from real ledger events and wired into context
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_attack_receipt_real_facts_and_runtime_protocol_and_context_wiring() -> None:
    runtime, engine, instance = _table(
        order=[_ENEMY, _ENEMY2, _GM, _AI1],
    )
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    ctx0 = _context(instance, engine)
    assert ctx0["can_control"] is True
    assert ctx0["outcome_receipt"] is None

    payload = _choice_intent(
        instance, engine, "attack", idem="b03-atk-1", tag="atk1",
        attack_id="scimitar", target_id=_AI1,
    )
    outcome = await _submit_choice(instance, runtime, engine, payload, rng_value=18)
    assert outcome.ok is True and outcome.committed is True, outcome.error
    batch_id = str(outcome.result["event_batch"]["batch_id"])
    assert outcome.result.get("receipt_ref") == batch_id

    om = _outcome_mod()
    assert isinstance(runtime, DecisionOutcomeRuntime)
    receipt = om.receipt_for_ref(instance, engine, batch_id)
    assert receipt is not None
    assert receipt["receipt_ref"] == batch_id and receipt["batch_id"] == batch_id
    assert receipt["ledger_confirmed"] is True
    assert receipt["intent_type"] == "attack"
    assert receipt["actor_id"] == _ENEMY
    assert receipt["segment"]["type"] == "attack"
    assert _AI1 in receipt["segment"]["target_ids"]
    assert receipt["revision"] == _version(instance)

    # Real hit, real damage and real self resource cost.
    attacks = [c for c in receipt["checks"] if c["kind"] == "attack"]
    assert len(attacks) == 1 and attacks[0]["success"] is True
    assert attacks[0]["target_id"] == _AI1 and attacks[0]["natural"] == 18
    assert len(receipt["damage"]) == 1
    assert receipt["damage"][0]["target_id"] == _AI1
    assert receipt["damage"][0]["amount"] == 8
    assert receipt["damage"][0]["damage_type"] == "slashing"
    spent_types = [s["type"] for s in receipt["resources_spent"]]
    assert "dnd2024.attack.spent" in spent_types

    # Remaining economy, latest revision and remaining legal choices (V06).
    assert receipt["state"]["combat_revision"] == _version(instance)
    assert receipt["state"]["segment_revision"] == receipt["revision"]
    assert receipt["state"]["remaining_resources"]["action"] == 0
    assert receipt["state"]["target_states"][_AI1]["hp"] == 4
    assert receipt["state"]["target_states"][_AI1]["down"] is False
    assert receipt["state"]["target_states"][_AI1]["incapacitated"] is False
    legal_types = {c["type"] for c in receipt["state"]["legal_choices"]}
    assert legal_types == {"end_turn", "move"}  # B04 turn catalog adds validated reachable move
    assert receipt["state"]["next_decision"]["actor_ref"] == _ENEMY

    # Atomic link to B02 closed session + idempotency ledger; canonical holds ref only.
    scope = bridge.encounter_scope_id(instance)
    control = generic_tc.read_control(instance, scope)
    closed = [r for r in control["recent_sessions"] if r.get("receipt_ref") == batch_id]
    assert len(closed) == 1 and closed[0]["actor_ref"] == _ENEMY
    assert control["idempotency"]["b03-atk-1"]["receipt_ref"] == batch_id
    entry_json = json.dumps(instance.modules[generic_tc.MODULE_KEY], sort_keys=True)
    assert '"target_states"' not in entry_json and '"checks"' not in entry_json

    # ControlledActorContext view carries derived receipt for authorised viewer only.
    ctx1 = om.controlled_context_view(instance, engine, viewer_is_authorized=True)
    assert ctx1["can_control"] is True
    assert ctx1["outcome_receipt"] is not None
    assert ctx1["outcome_receipt"]["receipt_ref"] == batch_id
    ctx_denied = om.controlled_context_view(instance, engine, viewer_is_authorized=False)
    assert ctx_denied["outcome_receipt"] is None
    # Bridge's explicit injection channel redacts on unauthorized viewers too.
    assert bridge.controlled_actor_context(
        instance, engine, viewer_is_authorized=True, outcome_receipt=receipt,
    )["outcome_receipt"]["receipt_ref"] == batch_id
    assert bridge.controlled_actor_context(
        instance, engine, viewer_is_authorized=False, outcome_receipt=receipt,
    )["outcome_receipt"] is None

    # Protocol entry point derives from ledger and ignores forged caller events.
    ledger_row = next(
        row for row in ruleset_runtime.event_ledger(instance)
        if row.get("batch_id") == batch_id
    )
    forged = {**ledger_row, "events": []}
    via_protocol = runtime.decision_outcome(
        instance, "dnd2024.actor_turn", forged,
    )
    assert via_protocol["receipt_ref"] == batch_id
    assert via_protocol["damage"] == receipt["damage"]
    assert via_protocol["checks"] == receipt["checks"]


@pytest.mark.asyncio
async def test_dodge_segment_receipt_reports_condition_and_action_spend() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")

    outcome = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(instance, engine, "dodge", idem="b03-dodge", tag="dg"),
        rng_value=12,
    )
    assert outcome.ok is True, outcome.error
    batch_id = outcome.result["event_batch"]["batch_id"]
    receipt = _outcome_mod().receipt_for_ref(instance, engine, batch_id)
    assert receipt is not None
    applied = [
        c for c in receipt["conditions"]
        if c["change"] == "applied" and c["condition"] == "dodging"
    ]
    assert len(applied) == 1 and applied[0]["target_id"] == _ENEMY
    assert any(
        s["type"] == "dnd2024.action.spent" and s.get("resource") == "action"
        for s in receipt["resources_spent"]
    )
    assert receipt["state"]["target_states"][_ENEMY]["hp"] > 0
    assert "dodging" in receipt["state"]["target_states"][_ENEMY]["conditions"]


# ---------------------------------------------------------------------------
# V06 / 7.2: TurnContext, continuation validity and remaining-only replan
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_two_segment_turn_restart_recovery_and_receipt_replay_stability() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")

    # Segment 1: real attack; ai1 survives at 4 HP with only end_turn left.
    seg1_payload = _choice_intent(
        instance, engine, "attack", idem="b03-two-1", tag="s1",
        attack_id="scimitar", target_id=_AI1,
    )
    seg1 = await _submit_choice(instance, runtime, engine, seg1_payload, rng_value=18)
    assert seg1.ok is True, seg1.error
    batch1 = str(seg1.result["event_batch"]["batch_id"])
    om = _outcome_mod()
    r1 = om.receipt_for_ref(instance, engine, batch1)

    # Conditional continuation plan: end_turn remains legal -> valid, zero replan.
    spy_calls: list[dict[str, Any]] = []

    def _replan_spy(payload: dict[str, Any]) -> list[dict[str, Any]]:
        spy_calls.append(payload)
        return [{"type": "end_turn", "actor_id": _ENEMY}]

    plan = _bound_plan(
        instance, engine,
        intent="press_then_hold",
        preferred_target=_AI1,
        remaining_steps=[{"type": "end_turn", "actor_id": _ENEMY}],
    )
    before_view = instance.to_dict()
    view1 = om.turn_context_projection(
        instance, engine, plan=plan,
        completed_receipt_refs=[batch1],
        viewer_is_authorized=True,
        replan_callback=_replan_spy,
    )
    assert instance.to_dict() == before_view
    assert view1["actor_ref"] == _ENEMY
    assert view1["combat_revision"] == _version(instance)
    assert view1["intent"] == "press_then_hold"
    assert view1["preferred_target"] == _AI1
    assert view1["remaining_resources"]["action"] == 0
    assert view1["latest_receipt"]["receipt_ref"] == batch1
    assert [s["receipt_ref"] for s in view1["completed_segments"]] == [batch1]
    assert view1["plan_status"] == "valid"
    assert view1["invalidation_reasons"] == []
    assert view1["remaining_steps"] == plan["remaining_steps"]
    assert spy_calls == []
    assert view1["next_decision"]["session_id"] == _active_session(instance)["session_id"]

    # Segment 2: end_turn hands initiative to goblin-2 (true second segment).
    seg2_payload = _choice_intent(
        instance, engine, "end_turn", idem="b03-two-2", tag="s2",
    )
    seg2 = await _submit_choice(
        instance, runtime, engine, seg2_payload, rng_value=12, manual_only=True,
    )
    assert seg2.ok is True, seg2.error
    batch2 = str(seg2.result["event_batch"]["batch_id"])
    assert batch2 != batch1
    assert _current(instance, engine) == _ENEMY2
    r2 = om.receipt_for_ref(instance, engine, batch2)
    assert r2["intent_type"] == "end_turn"
    assert r2["actor_id"] == _ENEMY
    assert r2["revision"] == _version(instance)
    assert r2["state"]["current_actor_ref"] == _ENEMY2
    assert r2["state"]["next_decision"] is None

    # Leftover steps of goblin-1's old plan do not execute on goblin-2's turn.
    handoff_view = om.turn_context_projection(
        instance, engine,
        plan={**plan, "remaining_steps": [{"type": "attack", "target_id": _GM}]},
        completed_receipt_refs=[batch1],
        replan_callback=_replan_spy,
    )
    assert handoff_view["plan_status"] == "complete"
    assert "turn_actor_changed" in handoff_view["invalidation_reasons"]
    assert handoff_view["remaining_steps"] == []
    assert handoff_view["unexecuted_plan_snapshot"] != []
    assert spy_calls == []

    # Historical receipt facts for segment 1 survive later segments untouched.
    r1_after_seg2 = om.receipt_for_ref(instance, engine, batch1)
    assert _historical_view(r1_after_seg2) == _historical_view(r1)
    assert r1_after_seg2["state"]["combat_revision"] == _version(instance)

    # Restart from durable JSON rebuilds receipts byte-for-byte and keeps refs.
    reloaded = GameInstance.from_dict(
        json.loads(json.dumps(instance.to_dict(), sort_keys=True)),
    )
    assert om.receipt_for_ref(reloaded, engine, batch1) == r1_after_seg2
    assert om.receipt_for_ref(reloaded, engine, batch2) == r2
    scope = bridge.encounter_scope_id(reloaded)
    rcontrol = generic_tc.read_control(reloaded, scope)
    closed_refs = {row.get("receipt_ref") for row in rcontrol["recent_sessions"]}
    assert {batch1, batch2} <= closed_refs


@pytest.mark.asyncio
async def test_duplicate_submission_and_repeated_receipt_never_duplicate_effects() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    om = _outcome_mod()

    request = _choice_intent(
        instance, engine, "attack", idem="b03-repeat-key", tag="rep",
        attack_id="scimitar", target_id=_AI1,
    )
    first = await _submit_choice(instance, runtime, engine, request, rng_value=18)
    assert first.ok is True and first.committed is True
    batch1 = str(first.result["event_batch"]["batch_id"])

    after_first = instance.to_dict()
    ledger_len = len(ruleset_runtime.read_event_ledger(instance))
    r1 = om.receipt_for_ref(instance, engine, batch1)
    r2 = om.receipt_for_ref(instance, engine, batch1)
    assert r1 == r2
    assert om.receipt_for_ref(instance, engine, "batch_missing_999") is None
    assert instance.to_dict() == after_first
    assert len(ruleset_runtime.read_event_ledger(instance)) == ledger_len

    retry = {**request, "intent_id": "client-new-idem-same-payload"}
    second = await _submit_choice(instance, runtime, engine, retry, rng_value=18)
    assert second.ok is True and second.replayed is True
    assert second.committed is False and second.applied is False
    assert second.result["receipt_ref"] == batch1
    assert instance.to_dict() == after_first
    assert len(ruleset_runtime.read_event_ledger(instance)) == ledger_len
    assert om.receipt_for_ref(instance, engine, batch1) == r1
    # Exactly one attack batch for the enemy exists in the real event ledger.
    atk_batches = [
        row for row in ruleset_runtime.event_ledger(instance)
        if row.get("intent_type") == "attack"
    ]
    assert len(atk_batches) == 1


@pytest.mark.asyncio
async def test_intermediate_kill_changes_legal_options_and_replans_remaining_only() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")

    pre_choices = bridge.legal_turn_choices(instance, engine)
    assert any(
        c["type"] == "attack" and c.get("target_id") == _AI1 for c in pre_choices
    )

    # Crit (natural 20 with FixedRng(20)) drops player:ai1 to 0 HP unconscious.
    seg1 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(
            instance, engine, "attack", idem="b03-kill-1", tag="kill",
            attack_id="scimitar", target_id=_AI1,
        ),
        rng_value=20,
    )
    assert seg1.ok is True, seg1.error
    batch1 = str(seg1.result["event_batch"]["batch_id"])
    om = _outcome_mod()
    receipt = om.receipt_for_ref(instance, engine, batch1)
    tstate = receipt["state"]["target_states"][_AI1]
    assert tstate["hp"] == 0 and tstate["down"] is True
    assert tstate["incapacitated"] is True
    assert "unconscious" in tstate["conditions"]
    assert all(c["type"] != "attack" for c in receipt["state"]["legal_choices"])
    assert receipt["plan_status"] is None and receipt["invalidation_reasons"] == []

    # Unexecuted conditional plan: follow-up attack on ai1, then end_turn.
    remaining = [
        {"type": "attack", "actor_id": _ENEMY, "attack_id": "scimitar", "target_id": _AI1},
        {"type": "end_turn", "actor_id": _ENEMY},
    ]
    plan = _bound_plan(
        instance, engine, goal="finish_target", remaining_steps=remaining,
    )
    spy_calls: list[dict[str, Any]] = []

    def _replan(payload: dict[str, Any]) -> list[dict[str, Any]]:
        spy_calls.append(payload)
        return [{"type": "end_turn", "actor_id": _ENEMY}]

    before_eval = instance.to_dict()
    ledger_len = len(ruleset_runtime.read_event_ledger(instance))
    ctx_view = om.turn_context_projection(
        instance, engine, plan=plan, completed_receipt_refs=[batch1],
        viewer_is_authorized=True, replan_callback=_replan,
    )
    assert ctx_view["plan_status"] == "replan_remaining"
    assert "target_incapacitated" in ctx_view["invalidation_reasons"]
    assert len(spy_calls) == 1
    # Only the remaining unexecuted steps are passed for replanning.
    assert spy_calls[0]["remaining_steps"] == remaining
    assert len(spy_calls[0]["remaining_steps"]) == 2
    assert [s["receipt_ref"] for s in spy_calls[0]["completed_segments"]] == [batch1]
    assert ctx_view["remaining_steps"] == [{"type": "end_turn", "actor_id": _ENEMY}]
    assert [s["receipt_ref"] for s in ctx_view["completed_segments"]] == [batch1]
    # Planning/projection never re-ran segment 1 or wrote canonical state.
    assert instance.to_dict() == before_eval
    assert len(ruleset_runtime.read_event_ledger(instance)) == ledger_len

    # Receipt itself reports plan validity and invalidation reasons when asked.
    spy2_calls: list[dict[str, Any]] = []

    def _replan2(payload: dict[str, Any]) -> None:
        spy2_calls.append(payload)
        return None

    r_with_plan = om.receipt_for_ref(
        instance, engine, batch1, plan=plan, replan_callback=_replan2,
    )
    r_with_plan_again = om.receipt_for_ref(
        instance, engine, batch1, plan=plan, replan_callback=_replan2,
    )
    assert r_with_plan == r_with_plan_again
    assert r_with_plan["plan_status"] == "replan_remaining"
    assert "target_incapacitated" in r_with_plan["invalidation_reasons"]
    # M-5: receipt rebuild is a pure read; external replan callbacks never run.
    assert spy2_calls == []
    assert instance.to_dict() == before_eval


@pytest.mark.asyncio
async def test_action_spent_invalidates_followup_attack_when_target_survives() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")

    # Hit player:gm (10 HP) for 8 -> survives at 2 HP, action spent.
    seg1 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(
            instance, engine, "attack", idem="b03-spend-1", tag="spend",
            attack_id="scimitar", target_id=_GM,
        ),
        rng_value=18,
    )
    assert seg1.ok is True, seg1.error
    batch1 = str(seg1.result["event_batch"]["batch_id"])
    om = _outcome_mod()
    r1 = om.receipt_for_ref(instance, engine, batch1)
    assert r1["state"]["target_states"][_GM]["hp"] == 2
    assert r1["state"]["target_states"][_GM]["down"] is False
    assert r1["state"]["target_states"][_GM]["incapacitated"] is False

    remaining = [
        {"type": "attack", "actor_id": _ENEMY, "attack_id": "scimitar", "target_id": _GM},
        {"type": "end_turn", "actor_id": _ENEMY},
    ]
    spy_calls: list[dict[str, Any]] = []

    def _replan_none(payload: dict[str, Any]) -> None:
        spy_calls.append(payload)
        return None

    view = om.turn_context_projection(
        instance, engine,
        plan=_bound_plan(instance, engine, remaining_steps=remaining),
        completed_receipt_refs=[batch1],
        replan_callback=_replan_none,
    )
    assert view["plan_status"] == "replan_remaining"
    assert "choice_not_legal" in view["invalidation_reasons"]
    assert "target_incapacitated" not in view["invalidation_reasons"]
    assert len(spy_calls) == 1 and spy_calls[0]["remaining_steps"] == remaining
    # Even when the callback abstains, output remaining_steps only keeps steps
    # that pass current legality checks (never illegal, never completed), and
    # plan_status stays non-valid replan_remaining (not a silent resume token).
    assert view["remaining_steps"] == [{"type": "end_turn", "actor_id": _ENEMY}]


def test_visible_reaction_window_receipt_and_open_window_blocks_replan() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")

    # Move out of reach triggers a real opportunity-attack window batch.
    resolved = engine.resolve_intent(
        instance,
        {
            "intent_id": "b03-move-oa", "type": "move", "actor_id": _ENEMY,
            "target_cell": 2, "distance": 3,
            "expected_version": _version(instance), "submitted_by": "gm",
            **_session_fields(instance, engine),
        },
        FixedRng(12),
    )
    assert resolved.get("ok") is True, resolved.get("error")
    batch_id = str(resolved["event_batch"]["batch_id"])
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    om = _outcome_mod()
    receipt = om.receipt_for_ref(instance, engine, batch_id)
    assert receipt is not None
    assert receipt["visible_reactions"], receipt
    assert any(
        vr.get("kind") == "opportunity_attack" for vr in receipt["visible_reactions"]
    )
    assert any(
        obs.get("window_kind") == "opportunity_attack"
        for obs in receipt["observations"]
    )
    assert receipt["state"]["stable_normal_point"] is False
    assert receipt["state"]["open_windows"]

    spy_calls: list[dict[str, Any]] = []

    def _replan(payload: dict[str, Any]) -> list[dict[str, Any]]:
        spy_calls.append(payload)
        return []

    view = om.turn_context_projection(
        instance, engine,
        plan={
            "actor_ref": _ENEMY,
            "remaining_steps": [{"type": "end_turn", "actor_id": _ENEMY}],
        },
        completed_receipt_refs=[batch_id],
        replan_callback=_replan,
    )
    # Unresolved window interrupts normal turn planning (parent/child session rule).
    assert view["plan_status"] == "handoff_human"
    assert view["remaining_steps"] == []
    assert spy_calls == []
    assert view["latest_receipt"]["receipt_ref"] == batch_id


def test_generic_continuation_pure_rules_and_language_neutrality() -> None:
    cm = _cont_mod()
    text = Path(cm.__file__).read_text(encoding="utf-8").lower()
    for forbidden in (
        "initiative", "turn_slot", "spell_slot", "economy", "enemy:",
        "frightened", "dnd2024", "player:", "llm", "provider",
    ):
        assert forbidden not in text, forbidden

    steps = [{"type": "do_a"}, {"type": "do_b"}]
    calls: list[Any] = []
    ok = cm.evaluate_plan_continuation(
        actor_ref="a1", current_actor_ref="a1",
        stable_normal_point=True, open_window=False,
        remaining_steps=steps, completed_segments=[{"receipt_ref": "r0"}],
        receipt={"receipt_ref": "r1"}, step_issue=lambda _s: None,
        legal_choices=[{"type": "do_a"}], combat_revision=5,
        replan_callback=lambda p: calls.append(p),
    )
    assert ok["plan_status"] == "valid" and calls == []

    win = cm.evaluate_plan_continuation(
        actor_ref="a1", current_actor_ref="a1",
        stable_normal_point=False, open_window=True,
        remaining_steps=steps, completed_segments=[],
        receipt={"receipt_ref": "r1"}, step_issue=lambda _s: None,
        legal_choices=[], combat_revision=5,
        replan_callback=lambda p: calls.append(p),
    )
    assert win["plan_status"] == "handoff_human" and calls == []
    assert win["remaining_steps"] == []
    assert win["unexecuted_plan_snapshot"] == steps

    moved_on = cm.evaluate_plan_continuation(
        actor_ref="a1", current_actor_ref="a2",
        stable_normal_point=True, open_window=False,
        remaining_steps=steps, completed_segments=[],
        receipt={"receipt_ref": "r1"}, step_issue=lambda _s: None,
        legal_choices=[], combat_revision=5,
        replan_callback=lambda p: calls.append(p),
    )
    assert moved_on["plan_status"] == "complete"
    assert "turn_actor_changed" in moved_on["invalidation_reasons"] and calls == []
    assert moved_on["remaining_steps"] == []

    # Invalid callback return is rejected cleanly without mutating inputs.
    steps_copy = [dict(s) for s in steps]
    with pytest.raises(ValueError):
        cm.evaluate_plan_continuation(
            actor_ref="a1", current_actor_ref="a1",
            stable_normal_point=True, open_window=False,
            remaining_steps=steps, completed_segments=[],
            receipt={"receipt_ref": "r1"}, step_issue=lambda _s: "bad",
            legal_choices=[], combat_revision=5,
            replan_callback=lambda _p: "not-a-sequence",
        )
    assert steps == steps_copy


# ---------------------------------------------------------------------------
# B02 review hand-offs: F-R1, F-R2, F-R4
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_f_r1_corrupt_slot_recovery_returns_structured_not_ok() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    scope = bridge.encounter_scope_id(instance)

    # Tamper persisted control schema_version so read_entry raises on staged.
    raw_slot = instance.modules[generic_tc.MODULE_KEY]["scopes"][scope]["control"]
    raw_slot["schema_version"] = 999
    before = instance.to_dict()
    saves: list[str] = []

    async def _save(_inst: Any) -> None:
        saves.append("saved")

    res = await recover_turn_control_transaction(
        instance,
        repair=bridge.make_turn_recovery_repair(engine),
        save_instance=_save,
    )
    assert res["ok"] is False and res["committed"] is False and res["changed"] is False
    assert isinstance(res.get("code"), str) and res["code"].islower()
    assert saves == [] and instance.to_dict() == before

    # Awaiting-based repair that raises DecisionContractError is also contained.
    async def _bad_async(staged: Any) -> dict[str, Any]:
        raise dc.DecisionContractError("corrupt_slot", "broken")

    # A clean table plus a failing async repair is also contained.
    _, _, fresh_inst = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(fresh_inst, engine, actor_ref=_ENEMY, mode="human")
    fresh_before = fresh_inst.to_dict()
    res2 = await recover_turn_control_transaction(
        fresh_inst, repair=_bad_async, save_instance=_save,
    )
    assert res2["ok"] is False and res2.get("code") == "corrupt_slot"
    assert saves == [] and fresh_inst.to_dict() == fresh_before


@pytest.mark.asyncio
async def test_f_r2_tampered_unenabled_persistent_mode_fails_closed() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    # Use encounter default mode so no actor override shadows default_mode.
    bridge.set_encounter_default_mode(instance, engine, mode="human")
    scope = bridge.encounter_scope_id(instance)
    control = generic_tc.read_control(instance, scope)
    control["default_mode"] = "ai_auto"
    generic_tc.write_control(instance, scope_id=scope, control=control)

    ladder_intent = {"type": "end_turn", "actor_id": _ENEMY}
    assert bridge.guard_automatic_intent(engine, instance, ladder_intent) is None

    prep = bridge.make_turn_decision_preparer(engine)(
        instance,
        _choice_intent(
            instance, engine, "attack", idem="f-r2-key", tag="fr2",
            attack_id="scimitar", target_id=_AI1,
        ),
    )
    assert isinstance(prep, dict) and prep.get("handled") is True and prep.get("ok") is False
    assert prep.get("code") == "mode_not_supported"
    ctx = _context(instance, engine, authorized=True)
    assert ctx["can_control"] is False


@pytest.mark.asyncio
async def test_f_r4_mechanics_rejection_after_committing_leaves_zero_live_residue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    fields0 = _session_fields(instance, engine)
    scope = bridge.encounter_scope_id(instance)
    version0 = _version(instance)
    ledger_len0 = len(ruleset_runtime.read_event_ledger(instance))

    real_resolve = runtime.resolve_intent
    injected: list[str] = []

    def _failing_resolve(inst: Any, intent: dict[str, Any], rng: Any, **kw: Any) -> dict[str, Any]:
        injected.append(str(intent.get("intent_id") or ""))
        return {"ok": False, "code": "forced_mechanics_reject", "error": "injected reject"}

    monkeypatch.setattr(runtime, "resolve_intent", _failing_resolve)
    payload = _choice_intent(
        instance, engine, "end_turn", idem="b03-f-r4-key", tag="fr4",
    )
    rejected = await _submit_choice(instance, runtime, engine, payload)
    monkeypatch.setattr(runtime, "resolve_intent", real_resolve)

    assert injected, "preparer must have admitted the choice before resolve ran"
    assert rejected.ok is False and rejected.committed is False and rejected.applied is False
    assert rejected.error["code"] == "forced_mechanics_reject"
    control_after = generic_tc.read_control(instance, scope)
    active_after = control_after["active_session"]
    assert active_after["session_id"] == fields0["session_id"]
    assert active_after["state"] in dc.AWAITING_HUMAN_STATES
    assert "b03-f-r4-key" not in control_after["idempotency"]
    assert _version(instance) == version0
    assert len(ruleset_runtime.read_event_ledger(instance)) == ledger_len0

    # Same idempotency key was never burned on live: clean retry succeeds.
    retry = await _submit_choice(instance, runtime, engine, payload, rng_value=12)
    assert retry.ok is True and retry.committed is True
    control_final = generic_tc.read_control(instance, scope)
    assert control_final["idempotency"]["b03-f-r4-key"]["receipt_ref"] == (
        retry.result["event_batch"]["batch_id"]
    )



@pytest.mark.asyncio
async def test_receipt_still_derives_from_ledger_when_control_slot_corrupt() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    seg1 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(instance, engine, "dodge", idem="b03-corrupt-ctx", tag="cd"),
        rng_value=12,
    )
    assert seg1.ok is True
    batch_id = str(seg1.result["event_batch"]["batch_id"])
    om = _outcome_mod()
    clean_receipt = om.receipt_for_ref(instance, engine, batch_id)

    scope = bridge.encounter_scope_id(instance)
    instance.modules[generic_tc.MODULE_KEY]["scopes"][scope]["control"]["schema_version"] = 999
    before = instance.to_dict()

    r_corrupt = om.receipt_for_ref(instance, engine, batch_id)
    assert r_corrupt is not None
    assert _historical_view(r_corrupt) == _historical_view(clean_receipt)
    assert r_corrupt["state"]["target_states"][_ENEMY]["conditions"] == (
        clean_receipt["state"]["target_states"][_ENEMY]["conditions"]
    )
    view = om.turn_context_projection(instance, engine)
    assert view["next_decision"] is None and view["controller_mode"] is None
    cview = om.controlled_context_view(instance, engine, viewer_is_authorized=True)
    assert cview["can_control"] is False
    assert instance.to_dict() == before
# ---------------------------------------------------------------------------
# Review round 1 fixes: B-1, B-2, M-1..M-5, L-1..L-5
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_b1_old_plan_not_revived_across_round_wrap_and_turn_binding_required() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    om = _outcome_mod()

    seg1 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(instance, engine, "dodge", idem="b03-wrap-dg", tag="wdg"),
        rng_value=12,
    )
    assert seg1.ok is True, seg1.error
    # Dodge leaves action spent; end_turn remains legal in the current catalog.
    plan_r1 = _bound_plan(
        instance, engine,
        remaining_steps=[{"type": "end_turn", "actor_id": _ENEMY}],
    )
    fresh_view = om.turn_context_projection(instance, engine, plan=plan_r1)
    assert fresh_view["plan_status"] == "valid"
    assert fresh_view["remaining_steps"] == plan_r1["remaining_steps"]

    # A plan without explicit turn_id anchor must never be eligible for valid.
    unbound = om.turn_context_projection(
        instance, engine,
        plan={"actor_ref": _ENEMY, "remaining_steps": [{"type": "end_turn"}]},
    )
    assert unbound["plan_status"] != "valid"
    assert unbound["remaining_steps"] == []

    # Hand off to E2 (manual_only so ladder does not auto-run further turns).
    seg2 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(instance, engine, "end_turn", idem="b03-wrap-et", tag="wet"),
        rng_value=12, manual_only=True,
    )
    assert seg2.ok is True, seg2.error
    handoff = om.turn_context_projection(instance, engine, plan=plan_r1)
    assert handoff["plan_status"] == "complete"
    assert "turn_actor_changed" in handoff["invalidation_reasons"]
    assert handoff["remaining_steps"] == []

    # Wrap initiative to round 2 back to the same actor E1.
    combat = ruleset_runtime.state(instance)["combat"]
    for step_idx in range(12):
        cur = str(engine._current_actor(combat))
        rnd = int(combat.get("round") or 1)
        if cur == _ENEMY and rnd >= 2:
            break
        res = engine.resolve_intent(
            instance,
            {
                "intent_id": f"b03-wrap-{step_idx}", "type": "end_turn", "actor_id": cur,
                "expected_version": _version(instance), "submitted_by": "gm",
            },
            FixedRng(12),
        )
        assert res.get("ok") is True, res.get("error")
        assert engine.apply_batch(instance, res["event_batch"])["applied"] is True
        combat = ruleset_runtime.state(instance)["combat"]
    assert engine._current_actor(combat) == _ENEMY
    assert int(combat.get("round") or 1) >= 2
    bridge.sync_instance(instance, engine)

    spy: list[Any] = []
    view_r2 = om.turn_context_projection(
        instance, engine, plan=plan_r1,
        replan_callback=lambda p: spy.append(p) or [],
    )
    assert view_r2["turn_id"] != plan_r1["turn_id"]
    assert view_r2["plan_status"] != "valid"
    assert "turn_id_mismatch" in view_r2["invalidation_reasons"]
    assert view_r2["remaining_steps"] == []
    assert spy == []


@pytest.mark.asyncio
async def test_b1_restore_enemy_for_turn_and_generic_anchor_checks_fail_closed() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    om = _outcome_mod()

    plan = _bound_plan(
        instance, engine,
        remaining_steps=[{"type": "end_turn", "actor_id": _ENEMY}],
    )
    assert om.turn_context_projection(instance, engine, plan=plan)["plan_status"] == "valid"

    bridge.restore_enemy_for_turn(instance, engine, actor_ref=_ENEMY)
    ctx = bridge.controlled_actor_context(instance, engine, viewer_is_authorized=True)
    assert ctx["controller_mode"] == "rules_auto" and ctx["can_control"] is False

    spy: list[Any] = []
    view = om.turn_context_projection(
        instance, engine, plan=plan,
        replan_callback=lambda p: spy.append(p) or [],
    )
    assert view["plan_status"] != "valid"
    assert view["remaining_steps"] == []
    assert spy == []

    cm = _cont_mod()
    base = dict(
        actor_ref="a1", current_actor_ref="a1",
        stable_normal_point=True, open_window=False,
        remaining_steps=[{"type": "step_b"}], completed_segments=[],
        receipt={"receipt_ref": "r1"}, step_issue=lambda _s: None,
        legal_choices=[{"type": "step_b"}], combat_revision=9,
        replan_callback=lambda p: spy.append(p) or [],
    )
    # Stale epoch anchor.
    ep_bad = cm.evaluate_plan_continuation(
        **base, plan_epoch=2, current_epoch=3, controller_mode="human",
    )
    assert ep_bad["plan_status"] != "valid" and ep_bad["remaining_steps"] == []
    # Wrong current controller mode.
    mode_bad = cm.evaluate_plan_continuation(
        **base, plan_turn_id="t1", current_turn_id="t1", controller_mode="rules_auto",
    )
    assert mode_bad["plan_status"] != "valid" and mode_bad["remaining_steps"] == []
    assert "control_mode_changed" in mode_bad["invalidation_reasons"]
    # Turn token mismatch.
    turn_bad = cm.evaluate_plan_continuation(
        **base, plan_turn_id="t1", current_turn_id="t2", controller_mode="human",
    )
    assert turn_bad["plan_status"] != "valid" and turn_bad["remaining_steps"] == []
    # Human mode but session cannot control right now.
    can_bad = cm.evaluate_plan_continuation(
        **base, controller_mode="human", can_control=False,
    )
    assert can_bad["plan_status"] != "valid" and can_bad["remaining_steps"] == []
    assert spy == []


def test_b2_replan_filters_completed_and_illegal_steps_by_signature_and_ref() -> None:
    cm = _cont_mod()
    calls: list[Any] = []

    def _spy(payload: dict[str, Any]) -> list[dict[str, Any]]:
        calls.append(payload)
        return [{"type": "step_b"}]

    # Reviewer probe shape: completed intent_type + illegal callback item.
    c_probe = cm.evaluate_plan_continuation(
        actor_ref="a1", current_actor_ref="a1",
        stable_normal_point=True, open_window=False,
        remaining_steps=[{"type": "step_b", "actor_id": "a1"}],
        completed_segments=[{"receipt_ref": "b0", "intent_type": "step_a_done"}],
        receipt={"receipt_ref": "b0"},
        step_issue=lambda _s: "not_legal",
        legal_choices=[{"type": "step_b"}], combat_revision=5,
        replan_callback=lambda _p: [
            {"type": "step_a_done", "actor_id": "a1"},
            {"type": "step_illegal"},
        ],
    )
    assert c_probe["plan_status"] == "replan_remaining"
    assert c_probe["replan_performed"] is True
    assert c_probe["remaining_steps"] == []

    # Mechanism signature: same type+target as completed is dropped, same type on
    # a different target and a different legal step survive; receipt_ref identity
    # and explicit step_id identity also exclude duplicates.
    completed = [
        {
            "receipt_ref": "b1", "intent_id": "i1",
            "intent_type": "attack", "target_ids": ["t1"],
            "step_id": "done-step-1",
        },
    ]

    def _issue(step: dict[str, Any]) -> str | None:
        if step.get("type") == "end_turn":
            return None
        if step.get("type") == "attack" and step.get("target_id") == "t2":
            return None
        return "choice_not_legal"

    replacement = [
        {"type": "attack", "target_id": "t1"},  # already completed type+target
        {"type": "attack", "target_id": "t2", "receipt_ref": "b1"},  # done receipt_ref
        {"type": "move", "step_id": "done-step-1"},  # done step_id
        {"type": "attack", "target_id": "t1", "intent_id": "i1"},  # done intent_id
        {"type": "attack", "target_id": "t2"},  # future legal distinct target
        {"type": "end_turn"},  # legal
        {"type": "dodge"},  # not legal per step_issue
    ]
    c_sig = cm.evaluate_plan_continuation(
        actor_ref="a1", current_actor_ref="a1",
        stable_normal_point=True, open_window=False,
        remaining_steps=[{"type": "attack", "target_id": "t1"}],
        completed_segments=completed,
        receipt={"receipt_ref": "b1"},
        step_issue=_issue,
        legal_choices=[{"type": "end_turn"}], combat_revision=7,
        replan_callback=lambda _p: replacement,
    )
    assert c_sig["plan_status"] == "replan_remaining"
    assert c_sig["remaining_steps"] == [
        {"type": "attack", "target_id": "t2"},
        {"type": "end_turn"},
    ]
    # Input replacement list was not mutated in place.
    assert len(replacement) == 7


@pytest.mark.asyncio
async def test_b2_projection_never_returns_completed_ref_steps_from_callback() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    om = _outcome_mod()

    seg1 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(
            instance, engine, "attack", idem="b03-b2-1", tag="b21",
            attack_id="scimitar", target_id=_AI1,
        ),
        rng_value=20,
    )
    assert seg1.ok is True, seg1.error
    b1 = str(seg1.result["event_batch"]["batch_id"])

    # Callback hallucinates repeating segment 1's attack on now-downed _AI1 plus
    # one valid end_turn.
    def _hallucinate(_p: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            {"type": "attack", "actor_id": _ENEMY, "attack_id": "scimitar", "target_id": _AI1},
            {"type": "end_turn", "actor_id": _ENEMY},
        ]

    view = om.turn_context_projection(
        instance, engine,
        plan=_bound_plan(
            instance, engine,
            remaining_steps=[
                {"type": "attack", "actor_id": _ENEMY, "target_id": _AI1},
                {"type": "end_turn", "actor_id": _ENEMY},
            ],
        ),
        completed_receipt_refs=[b1],
        replan_callback=_hallucinate,
    )
    assert view["plan_status"] == "replan_remaining"
    assert view["remaining_steps"] == [{"type": "end_turn", "actor_id": _ENEMY}]


def test_m1_runtime_protocol_unknown_or_missing_batch_has_no_dangling_receipt() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    om = _outcome_mod()
    before = instance.to_dict()

    foreign = {
        "batch_id": "batch_foreign_not_in_ledger",
        "intent_id": "foreign-intent",
        "intent_type": "attack",
        "expected_version": 0,
        "result_version": 999,
        "events": [
            {"type": "intent.submitted", "actor_id": _ENEMY, "intent_type": "attack"},
            {
                "type": "resource.changed", "resource": "hp", "target_id": _AI1,
                "source_actor_id": _ENEMY, "delta": -999, "amount": 999,
            },
        ],
    }
    res_unknown = runtime.decision_outcome(instance, "dnd2024.actor_turn", foreign)
    assert res_unknown.get("ok") is False
    assert res_unknown.get("receipt_ref") is None
    assert res_unknown.get("ledger_confirmed") is False
    assert isinstance(res_unknown.get("code"), str)
    assert "damage" not in res_unknown or not res_unknown["damage"]

    res_empty = runtime.decision_outcome(instance, "ref-empty", {})
    assert res_empty.get("ok") is False
    assert res_empty.get("receipt_ref") is None
    assert res_empty.get("ledger_confirmed") is False

    # Ledger-authoritative path for a known batch_id remains intact.
    start_bid = next(
        r["batch_id"] for r in ruleset_runtime.event_ledger(instance)
        if r.get("intent_type") == "combat.start"
    )
    real = om.receipt_for_ref(
        instance, engine, start_bid, decision_ref="dnd2024.actor_turn",
    )
    via_rt = runtime.decision_outcome(
        instance, "dnd2024.actor_turn",
        {"batch_id": start_bid, "events": foreign["events"]},
    )
    assert via_rt["receipt_ref"] == start_bid
    assert via_rt["ledger_confirmed"] is True
    assert via_rt["intent_type"] == "combat.start"
    assert _historical_view(via_rt) == _historical_view(real)
    assert instance.to_dict() == before


def _spell_and_save_table() -> tuple[Any, Any, Any]:
    from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
    from src.rulesets.dnd2024.play import EncounterAccess
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime
    from tests.test_decision_turn_control import _order_turns

    rt = Dnd2024Runtime()
    inst = GameInstance(
        game_key=("test", "b03-ledger-facts", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = rt.builder_choices(None, {"locale": "en"})
    p_guard = next(i for i in choices["quick_presets"] if i["id"] == "stalwart_guardian")
    p_mage = next(i for i in choices["quick_presets"] if i["id"] == "curious_arcanist")
    c_guard = rt.finalize_character(None, {**p_guard["draft"], "locale": "en", "name": "Arden"})
    c_mage = rt.finalize_character(None, {**p_mage["draft"], "locale": "en", "name": "Mira"})
    inst.players["gm"] = {"character_name": "Arden", "character_sheet": c_guard}
    inst.players["mage"] = {
        "character_name": "Mira", "character_sheet": c_mage, "user_id": "mage",
    }
    inst.bind_ruleset_runtime(c_guard["rule_binding"])
    eng = Dnd2024CombatEngine(rt.load_bundle("en"), EncounterAccess.sandbox())
    wyrm_action = {
        "id": "breath", "name": "Breath", "kind": "save_action",
        "ability": "dex", "dc": 13,
        "on_fail": [{"damage": [{"dice": "2d6", "type": "fire"}]}],
        "usage_limits": {"per_day": 3},
    }
    wyrm = {
        "id": "wyrm-1", "name": "Wyrm", "hp": 40, "armor_class": 15, "speed": 30,
        "position": 10,
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {}, "attacks": [], "actions": [wyrm_action],
    }
    start = eng.resolve_intent(
        inst,
        {
            "intent_id": "start-b03-facts", "type": "combat.start",
            "expected_version": 0, "submitted_by": "gm", "enemies": [wyrm],
        },
        FixedRng(15),
    )
    assert start.get("ok") is True, start.get("error")
    assert eng.apply_batch(inst, start["event_batch"])["applied"] is True
    _order_turns(eng, inst, ["enemy:wyrm-1", "player:mage", "player:gm"])
    return rt, eng, inst


def test_m2_m3_real_slot_cast_and_save_action_ledger_facts() -> None:
    _rt, eng, inst = _spell_and_save_table()
    om = _outcome_mod()

    # 1. Real save_action resolved + applied via engine (save succeeds -> pure save,
    # zero HP damage events). Also consumes a per_day usage via action.used.
    save_res = eng.resolve_intent(
        inst,
        {
            "intent_id": "breath-real-1", "type": "save_action",
            "actor_id": "enemy:wyrm-1", "action_id": "breath", "target_id": "player:gm",
            "expected_version": _version(inst), "submitted_by": "gm",
        },
        FixedRng(18),
    )
    assert save_res.get("ok") is True, save_res.get("error")
    save_bid = str(save_res["event_batch"]["batch_id"])
    assert eng.apply_batch(inst, save_res["event_batch"])["applied"] is True
    save_hp_evs = [
        e for e in save_res["event_batch"]["events"]
        if e.get("type") == "resource.changed"
    ]
    assert save_hp_evs == []  # pure non-damage save batch

    s_rec = om.receipt_for_ref(inst, eng, save_bid)
    assert s_rec is not None
    assert s_rec["actor_id"] == "enemy:wyrm-1"
    assert s_rec["segment"]["actor_id"] == "enemy:wyrm-1"
    assert "player:gm" in s_rec["segment"]["target_ids"]
    assert "player:gm" in s_rec["state"]["target_states"]
    save_checks = [c for c in s_rec["checks"] if c["kind"] == "saving_throw"]
    assert len(save_checks) == 1
    assert save_checks[0]["target_id"] == "player:gm"
    assert save_checks[0]["actor_id"] == "player:gm"
    assert save_checks[0]["source_actor_id"] == "enemy:wyrm-1"
    assert save_checks[0]["success"] is True
    save_obs = [o for o in s_rec["observations"] if o["type"] == "save_observed"]
    assert len(save_obs) == 1 and save_obs[0]["target_id"] == "player:gm"
    used = [s for s in s_rec["resources_spent"] if s["type"] == "dnd2024.action.used"]
    assert len(used) == 1
    assert used[0]["action_id"] == "breath"
    assert used[0]["usage_limits"] == {"per_day": 3}
    assert used[0]["amount"] == 1

    # 2. Save batch without intent.submitted via real reducer: segment actor falls
    # back to source_actor_id (caster), never the saving target's actor_id.
    no_sub_batch = {
        "batch_id": "batch_save_nosub_real", "intent_id": "intent_nosub",
        "intent_type": "save_action", "expected_version": _version(inst),
        "result_version": _version(inst) + 1,
        "events": [
            {
                "type": "check.resolved", "kind": "saving_throw",
                "actor_id": "player:gm", "source_actor_id": "enemy:wyrm-1",
                "ability": "dex", "rolls": [3], "natural": 3, "modifier": 2,
                "total": 5, "target": 13, "success": False,
                "roll_id": "roll_b03_nosub",
            },
        ],
    }
    assert eng.apply_batch(inst, no_sub_batch)["applied"] is True
    ns_rec = om.receipt_for_ref(inst, eng, "batch_save_nosub_real")
    assert ns_rec["segment"]["actor_id"] == "enemy:wyrm-1"
    assert ns_rec["actor_id"] == "enemy:wyrm-1"
    assert "player:gm" in ns_rec["segment"]["target_ids"]
    assert ns_rec["checks"][0]["target_id"] == "player:gm"

    # 3. Real slot spell cast via engine.resolve_intent -> slot_spent in receipt.
    combat = ruleset_runtime.state(inst)["combat"]
    slots_order = [s["actor_id"] for s in combat["turn_slots"]]
    combat["turn_index"] = slots_order.index("player:mage")
    combat["economy"] = eng._fresh_economy(eng._actor_view(inst, combat, "player:mage"))
    before_slots = int(eng._actor_view(inst, combat, "player:mage")["slots"]["1"])
    cast_res = eng.resolve_intent(
        inst,
        {
            "intent_id": "mm-cast-real-1", "type": "cast_spell",
            "actor_id": "player:mage", "spell_ref": "spell:magic_missile",
            "slot_level": 1, "target_ids": ["enemy:wyrm-1"],
            "expected_version": _version(inst), "submitted_by": "mage",
        },
        FixedRng(4),
    )
    assert cast_res.get("ok") is True, cast_res.get("error")
    cast_bid = str(cast_res["event_batch"]["batch_id"])
    assert eng.apply_batch(inst, cast_res["event_batch"])["applied"] is True
    after_slots = int(eng._actor_view(inst, combat, "player:mage")["slots"]["1"])
    assert after_slots == before_slots - 1

    c_rec = om.receipt_for_ref(inst, eng, cast_bid)
    slot_spent = [
        s for s in c_rec["resources_spent"] if s["type"] == "dnd2024.spell.slot_spent"
    ]
    assert len(slot_spent) == 1
    assert slot_spent[0]["slot_level"] == 1 and slot_spent[0]["amount"] == 1

    # 4. Pure extraction covers every production _spent/_used/consumed schema
    # and non-HP negative resource.changed, retaining identifying fields.
    facts_sp = om.extract_batch_facts({
        "batch_id": "b_sp", "intent_type": "cast_spell",
        "events": [
            {"type": "dnd2024.spell.slot_spent", "actor_id": "p1", "slot_level": 2, "amount": 1},
            {"type": "dnd2024.spell.font_slot_spent", "actor_id": "p1", "slot_level": 1, "amount": 1, "source": "font_of_magic"},
            {"type": "dnd2024.feat_spell.free_cast_spent", "actor_id": "p1", "feat_ref": "feat:fey_touched"},
            {"type": "dnd2024.free_cast.spent", "actor_id": "p1", "free_slot_id": "fs1", "spell_ref": "spell:shield", "spell_level": 1},
            {"type": "dnd2024.action.used", "actor_id": "p1", "action_id": "spellcasting", "usage_limits": {"per_day": 1}},
            {"type": "dnd2024.legendary_resistance.spent", "actor_id": "p1", "per_day": 3},
            {"type": "dnd2024.bardic.consumed", "actor_id": "p1", "holder_id": "p1", "reason": "rolled"},
            {"type": "dnd2024.hit_die.spent", "actor_id": "p1", "die": "1d10", "before_count": 3, "after_count": 2},
            {"type": "resource.changed", "resource": "class_points", "target_id": "p1", "delta": -2, "amount": 2},
        ],
    })
    by_t = {s["type"]: s for s in facts_sp["resources_spent"]}
    assert len(facts_sp["resources_spent"]) == 9
    assert by_t["dnd2024.free_cast.spent"]["free_slot_id"] == "fs1"
    assert by_t["dnd2024.free_cast.spent"]["spell_ref"] == "spell:shield"
    assert by_t["dnd2024.feat_spell.free_cast_spent"]["feat_ref"] == "feat:fey_touched"
    assert by_t["dnd2024.bardic.consumed"]["holder_id"] == "p1"
    assert by_t["dnd2024.hit_die.spent"]["die"] == "1d10"
    assert by_t["resource.changed"]["resource"] == "class_points"
    assert all("amount" in s for s in facts_sp["resources_spent"])


@pytest.mark.asyncio
async def test_m4_unauthorized_turn_context_redacts_plan_choices_and_skips_callback() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    seg1 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(
            instance, engine, "attack", idem="b03-m4-1", tag="m41",
            attack_id="scimitar", target_id=_GM,
        ),
        rng_value=18,
    )
    assert seg1.ok is True
    b1 = str(seg1.result["event_batch"]["batch_id"])
    om = _outcome_mod()

    spy: list[Any] = []
    secret_plan = _bound_plan(
        instance, engine,
        intent="focus_fire_player", preferred_target=_GM,
        remaining_steps=[{
            "type": "attack", "actor_id": _ENEMY,
            "attack_id": "scimitar", "target_id": _GM,
        }],
    )
    denied = om.turn_context_projection(
        instance, engine, plan=secret_plan,
        completed_receipt_refs=[b1], viewer_is_authorized=False,
        replan_callback=lambda p: spy.append(p) or [],
    )
    assert denied["intent"] is None
    assert denied["preferred_target"] is None
    assert denied["remaining_steps"] == []
    assert denied["unexecuted_plan_snapshot"] == []
    assert denied["legal_choices"] == []
    assert denied["plan_status"] is None
    assert denied["invalidation_reasons"] == []
    assert denied["replan_performed"] is False
    assert denied["latest_receipt"] is None
    assert denied["completed_segments"] == []
    assert denied["next_decision"] is None or "session_id" not in denied["next_decision"]
    assert spy == []

    # Same call for an authorised viewer still sees plan evaluation and choices.
    allowed = om.turn_context_projection(
        instance, engine, plan=secret_plan,
        completed_receipt_refs=[b1], viewer_is_authorized=True,
        replan_callback=lambda p: [{"type": "end_turn", "actor_id": _ENEMY}],
    )
    assert allowed["intent"] == "focus_fire_player"
    assert allowed["preferred_target"] == _GM
    assert allowed["plan_status"] == "replan_remaining"
    assert len(allowed["legal_choices"]) > 0


@pytest.mark.asyncio
async def test_m5_receipt_for_ref_never_invokes_external_callback() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    seg1 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(
            instance, engine, "attack", idem="b03-m5-1", tag="m51",
            attack_id="scimitar", target_id=_GM,
        ),
        rng_value=18,
    )
    assert seg1.ok is True
    b1 = str(seg1.result["event_batch"]["batch_id"])
    om = _outcome_mod()

    plan = _bound_plan(
        instance, engine,
        remaining_steps=[{
            "type": "attack", "actor_id": _ENEMY,
            "attack_id": "scimitar", "target_id": _GM,
        }],
    )
    calls: list[Any] = []
    before = instance.to_dict()
    r_a = om.receipt_for_ref(
        instance, engine, b1, plan=plan,
        replan_callback=lambda p: calls.append(p) or [{"type": "end_turn"}],
    )
    r_b = om.receipt_for_ref(
        instance, engine, b1, plan=plan,
        replan_callback=lambda p: calls.append(p) or [],
    )
    assert calls == []
    assert r_a == r_b
    assert r_a["plan_status"] == "replan_remaining"
    assert "choice_not_legal" in r_a["invalidation_reasons"]
    assert instance.to_dict() == before


@pytest.mark.asyncio
async def test_l1_l5_ledger_index_recent_window_independence_and_deepcopy_filter() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    om = _outcome_mod()

    seg1 = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(
            instance, engine, "attack", idem="b03-l1-1", tag="l11",
            attack_id="scimitar", target_id=_AI1,
        ),
        rng_value=18,
    )
    assert seg1.ok is True
    b1 = str(seg1.result["event_batch"]["batch_id"])
    ledger = ruleset_runtime.event_ledger(instance)
    expected_idx = next(i for i, r in enumerate(ledger) if r["batch_id"] == b1)
    rec = om.receipt_for_ref(instance, engine, b1)
    assert rec["ledger_index"] == expected_idx

    # Simulate bounded recent_sessions eviction/corruption of archive order.
    scope = bridge.encounter_scope_id(instance)
    control = generic_tc.read_control(instance, scope)
    control["recent_sessions"] = []
    generic_tc.write_control(instance, scope_id=scope, control=control)

    # Ledger-based lookup still finds this actor's latest segment receipt.
    latest = om.latest_receipt_for_actor(instance, engine, _ENEMY)
    assert latest is not None and latest["receipt_ref"] == b1
    view_default = om.turn_context_projection(
        instance, engine, plan=_bound_plan(instance, engine, remaining_steps=[{"type": "end_turn"}]),
    )
    assert [s["receipt_ref"] for s in view_default["completed_segments"]] == [b1]
    assert view_default["completed_segments"][0]["ledger_index"] == expected_idx

    # L-5: explicit completed_receipt_refs ignores other actors' batches; plan
    # preferred_target is deep-copied.
    seg_gm = await _submit_choice(
        instance, runtime, engine,
        _choice_intent(instance, engine, "end_turn", idem="b03-l1-et", tag="l1et"),
        rng_value=12, manual_only=True,
    )
    assert seg_gm.ok is True
    # Now back on a plan owned by _ENEMY (even though current turn differs, refs list
    # filtering by actor is still observable on completed_segments).
    pref: list[str] = [_AI1]
    other_plan = {
        "actor_ref": _ENEMY, "turn_id": "stale", "preferred_target": pref,
        "remaining_steps": [],
    }
    v = om.turn_context_projection(
        instance, engine, plan=other_plan, completed_receipt_refs=[b1],
    )
    assert [s["receipt_ref"] for s in v["completed_segments"]] == [b1]
    assert v["preferred_target"] == pref and v["preferred_target"] is not pref
    v["preferred_target"].append("player:mutated")
    assert pref == [_AI1]

    # Vanished or malformed target ids in remaining steps never crash reads.
    v_missing = om.turn_context_projection(
        instance, engine,
        plan={
            "actor_ref": _ENEMY, "turn_id": v["turn_id"],
            "remaining_steps": [{"type": "attack", "target_id": "player:no_such_actor"}],
        },
    )
    assert v_missing["plan_status"] != "valid"


def test_l3_pure_move_reports_moved_actor_and_target_state() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    om = _outcome_mod()
    dis = engine.resolve_intent(
        instance,
        {
            "intent_id": "b03-l3-dis", "type": "disengage", "actor_id": _ENEMY,
            "expected_version": _version(instance), "submitted_by": "gm",
            **_session_fields(instance, engine),
        },
        FixedRng(12),
    )
    assert dis.get("ok") is True, dis.get("error")
    assert engine.apply_batch(instance, dis["event_batch"])["applied"] is True

    combat = ruleset_runtime.state(instance)["combat"]
    before_pos = engine._position(combat, _ENEMY)
    mv = engine.resolve_intent(
        instance,
        {
            "intent_id": "b03-l3-mv", "type": "move", "actor_id": _ENEMY,
            "target_cell": before_pos - 2, "distance": 2,
            "expected_version": _version(instance), "submitted_by": "gm",
            **_session_fields(instance, engine),
        },
        FixedRng(12),
    )
    if not mv.get("ok"):
        mv = engine.resolve_intent(
            instance,
            {
                "intent_id": "b03-l3-mv-2", "type": "move", "actor_id": _ENEMY,
                "target_cell": 2, "distance": 3,
                "expected_version": _version(instance), "submitted_by": "gm",
                **_session_fields(instance, engine),
            },
            FixedRng(12),
        )
    assert mv.get("ok") is True, mv.get("error")
    mv_bid = str(mv["event_batch"]["batch_id"])
    assert engine.apply_batch(instance, mv["event_batch"])["applied"] is True

    rec = om.receipt_for_ref(instance, engine, mv_bid)
    assert rec is not None
    assert rec["positions"], rec
    assert _ENEMY in rec["state"]["moved_actor_ids"]
    assert rec["state"]["target_states"][_ENEMY]["moved"] is True


@pytest.mark.asyncio
async def test_l4_recover_non_dict_repair_report_returns_not_ok_zero_write() -> None:
    runtime, engine, instance = _table(order=[_ENEMY, _ENEMY2, _GM, _AI1])
    bridge.configure_enemy_mode(instance, engine, actor_ref=_ENEMY, mode="human")
    before = instance.to_dict()
    saves: list[str] = []

    async def _save(_inst: Any) -> None:
        saves.append("saved")

    res = await recover_turn_control_transaction(
        instance, repair=lambda _s: "not-a-dict", save_instance=_save,
    )
    assert res["ok"] is False and res["committed"] is False and res["changed"] is False
    assert isinstance(res.get("code"), str) and res["code"].islower()
    assert res["recovery"]["status"] == "invalid_report"
    assert saves == [] and instance.to_dict() == before
