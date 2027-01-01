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
        "schema_version", "receipt_ref", "batch_id", "segment_index",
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
    assert legal_types == {"end_turn"}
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

    plan = {
        "actor_ref": _ENEMY,
        "intent": "press_then_hold",
        "preferred_target": _AI1,
        "remaining_steps": [{"type": "end_turn", "actor_id": _ENEMY}],
    }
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
    plan = {"actor_ref": _ENEMY, "goal": "finish_target", "remaining_steps": remaining}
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
    assert r_with_plan["plan_status"] == "replan_remaining"
    assert "target_incapacitated" in r_with_plan["invalidation_reasons"]
    assert len(spy2_calls) == 1 and spy2_calls[0]["remaining_steps"] == remaining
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
        plan={"actor_ref": _ENEMY, "remaining_steps": remaining},
        completed_receipt_refs=[batch1],
        replan_callback=_replan_none,
    )
    assert view["plan_status"] == "replan_remaining"
    assert "choice_not_legal" in view["invalidation_reasons"]
    assert "target_incapacitated" not in view["invalidation_reasons"]
    assert len(spy_calls) == 1 and spy_calls[0]["remaining_steps"] == remaining
    # Callback returning None keeps the remaining steps unchanged (never completed).
    assert view["remaining_steps"] == remaining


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
    assert win["remaining_steps"] == steps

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
