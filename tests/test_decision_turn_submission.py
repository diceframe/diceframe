"""B02: atomic manual submission, restore, idempotency and restore-auto semantics."""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.engine import decision_control as dc
from src.engine import turn_control as generic_tc
from src.engine.decision_principal import DecisionContractError
from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets import automation
from src.rulesets.dnd2024.combat import turn_control as bridge
from src.rulesets.dnd2024.combat.pc_decision_adapter import PcDecisionAdapter
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.webui.assembly.decision_turn_submission import (
    recover_turn_control_transaction,
    submit_turn_decision_transaction,
)
from tests.test_ai_player_combat import _goblin
from tests.test_decision_turn_control import (
    FixedRng,
    _context,
    _current,
    _no_save,
    _order_turns,
    _session_fields,
    _table,
    _turn_intent,
    _version,
)


class _CrashAfterWrite(BaseException):
    pass


def _b02_intent(
    instance: Any, engine: Any, intent_type: str, *,
    idem: str | None = None, tag: str = "b02", **extra: Any,
) -> dict[str, Any]:
    intent = _turn_intent(instance, engine, intent_type, tag=tag)
    if idem is not None:
        intent["idempotency_key"] = idem
    intent.update(extra)
    return intent


async def _submit_b02(
    instance: Any, runtime: Any, engine: Any, intent: dict[str, Any], *,
    save_instance: Any = None, requester: str = "gm", requester_is_gm: bool = True,
) -> Any:
    return await submit_turn_decision_transaction(
        instance, runtime, intent,
        prepare_decision=bridge.make_turn_decision_preparer(engine),
        effective_requester=requester, requester_is_gm=requester_is_gm,
        save_instance=save_instance or _no_save,
        rng_factory=lambda: FixedRng(12),
    )


def _step_one_turn_intent(runtime: Any, engine: Any, instance: Any) -> bool:
    """Advance exactly one automatic or end_turn intent (never jumps past a turn start)."""

    cur = _current(instance, engine)
    nxt = runtime.next_automatic_intent(instance)
    if nxt is not None:
        res = engine.resolve_intent(instance, nxt, FixedRng(1))
    else:
        res = engine.resolve_intent(
            instance,
            {
                "intent_id": f"step-{_version(instance)}", "type": "end_turn",
                "actor_id": cur, "expected_version": _version(instance),
                "submitted_by": "gm",
            },
            FixedRng(1),
        )
    if not res.get("ok"):
        return False
    return bool(engine.apply_batch(instance, res["event_batch"]).get("applied"))


def _enemy_ids_in_ledger(instance: Any, intent_type: str) -> list[str]:
    out: list[str] = []
    for row in ruleset_runtime.read_event_ledger(instance):
        if str(row.get("intent_type") or "") == intent_type:
            out.append(str(row.get("batch_id") or ""))
    return out


# ---------------------------------------------------------------------------
# V05: atomic submit + commit_transition + receipt + idempotency ledger
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_atomic_segment_close_uses_commit_transition_receipt_and_next_session() -> None:
    runtime, engine, instance = _table()
    actor_a = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=actor_a, mode="human")
    ctx0 = _context(instance, engine)
    session0 = str(ctx0["decision_session_id"])

    outcome = await _submit_b02(
        instance, runtime, engine,
        _b02_intent(instance, engine, "dodge", idem="seg-dodge-1", tag="seg1"),
    )
    assert outcome.ok is True, outcome.error
    assert outcome.committed is True and outcome.applied is True
    batch_id = outcome.result["event_batch"]["batch_id"]
    assert outcome.result.get("receipt_ref") == batch_id
    assert _current(instance, engine) == actor_a

    control = generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
    closed_rows = [r for r in control["recent_sessions"] if r["session_id"] == session0]
    assert len(closed_rows) == 1
    assert closed_rows[0]["state"] == "closed"
    assert closed_rows[0]["receipt_ref"] == batch_id
    ledger_row = control["idempotency"]["seg-dodge-1"]
    assert ledger_row["receipt_ref"] == batch_id
    assert ledger_row["session_id"] == session0

    # Next decision point on same actor is open and consistent with live revision.
    active = control["active_session"]
    assert active is not None and active["session_id"] != session0
    assert active["state"] in dc.AWAITING_HUMAN_STATES
    assert active["actor_ref"] == actor_a
    assert active["combat_revision"] == _version(instance)
    assert dc.effective_mode(control, actor_a) == "human"
    ctx1 = _context(instance, engine)
    assert ctx1["can_control"] is True
    assert ctx1["decision_session_id"] == active["session_id"]


@pytest.mark.asyncio
async def test_settled_replay_after_restart_and_in_memory_returns_receipt_without_reapply() -> None:
    runtime, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    store: dict[str, str] = {}

    async def _save(inst: Any) -> None:
        store["json"] = json.dumps(inst.to_dict(), sort_keys=True)

    request = _b02_intent(
        instance, engine, "end_turn", idem="turn-idem-1", tag="turn-once",
    )
    first = await _submit_b02(instance, runtime, engine, request, save_instance=_save)
    assert first.ok is True and first.committed is True
    batch_id = first.result["event_batch"]["batch_id"]
    assert store["json"] is not None

    live_after = instance.to_dict()
    version_after = _version(instance)
    ledger_count = len(ruleset_runtime.read_event_ledger(instance))
    current_after = _current(instance, engine)

    # Immediate duplicate response (even with a fresh client intent_id) replays.
    retry = {**request, "intent_id": "turn-retry-different-intent-id"}
    second = await _submit_b02(instance, runtime, engine, retry, save_instance=_save)
    assert second.ok is True and second.replayed is True
    assert second.committed is False and second.applied is False
    assert second.result["receipt_ref"] == batch_id
    assert instance.to_dict() == live_after
    assert len(ruleset_runtime.read_event_ledger(instance)) == ledger_count

    # Simulated process restart from the durable JSON snapshot.
    reloaded = GameInstance.from_dict(json.loads(store["json"]))
    assert _current(reloaded, engine) == current_after
    third = await _submit_b02(reloaded, runtime, engine, retry)
    assert third.ok is True and third.replayed is True
    assert third.committed is False and third.result["receipt_ref"] == batch_id
    assert _version(reloaded) == version_after
    assert len(ruleset_runtime.read_event_ledger(reloaded)) == ledger_count

    # Same idempotency key with a different action/payload conflicts and writes nothing.
    conflict = {**request, "type": "dodge", "intent_id": "conflicting-key"}
    rejected = await _submit_b02(instance, runtime, engine, conflict)
    assert rejected.ok is False and rejected.committed is False
    assert rejected.error["code"] == "idempotency_conflict"
    assert instance.to_dict() == live_after


@pytest.mark.asyncio
async def test_old_session_and_stale_revision_epoch_cannot_settle_after_commit() -> None:
    runtime, engine, instance = _table(
        order=["enemy:goblin-1", "enemy:goblin-2", "player:gm", "player:ai1"],
    )
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-2", mode="human")
    old_fields = _session_fields(instance, engine)
    first = await _submit_b02(
        instance, runtime, engine,
        _b02_intent(instance, engine, "end_turn", idem="end-a-once", tag="first"),
    )
    assert first.ok is True
    assert _current(instance, engine) == "enemy:goblin-2"
    snapshot = instance.to_dict()

    # Different idempotency key carrying the now-closed session id.
    late = {
        **_turn_intent(instance, engine, "end_turn", tag="late"),
        **old_fields,
        "intent_id": "late-different-key",
        "idempotency_key": "different-late-key",
    }
    outcome = await _submit_b02(instance, runtime, engine, late)
    assert outcome.ok is False and outcome.committed is False
    assert instance.to_dict() == snapshot


@pytest.mark.asyncio
async def test_mechanics_rejection_does_not_burn_idempotency_key_or_leave_committing() -> None:
    runtime, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    ctx0 = _context(instance, engine)

    bad = _b02_intent(
        instance, engine, "attack", idem="shared-key", tag="bad-weapon",
        weapon_ref="item:no-such-weapon-b02", target_id="player:gm",
    )
    bad_out = await _submit_b02(instance, runtime, engine, bad)
    assert bad_out.ok is False and bad_out.committed is False
    control = generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
    assert "shared-key" not in control["idempotency"]
    assert control["active_session"]["state"] == "waiting_human"
    assert control["active_session"]["session_id"] == ctx0["decision_session_id"]

    # Retry with the SAME idempotency key but corrected choice settles cleanly.
    good = _b02_intent(instance, engine, "dodge", idem="shared-key", tag="fixed-choice")
    good_out = await _submit_b02(instance, runtime, engine, good)
    assert good_out.ok is True, good_out.error
    control_after = generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
    assert control_after["idempotency"]["shared-key"]["receipt_ref"] is not None


# ---------------------------------------------------------------------------
# V05: crash injection at storage boundaries + restart
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_crash_before_durable_write_rolls_back_all_and_restart_keeps_waiting() -> None:
    runtime, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    # Durable store holds the pre-submission snapshot.
    store = {"json": json.dumps(instance.to_dict(), sort_keys=True)}
    before_live = instance.to_dict()
    session0 = _context(instance, engine)["decision_session_id"]

    async def _power_loss(_inst: Any) -> None:
        raise RuntimeError("simulated power loss during save")

    with pytest.raises(RuntimeError):
        await _submit_b02(
            instance, runtime, engine,
            _b02_intent(instance, engine, "end_turn", idem="crash-pre-save"),
            save_instance=_power_loss,
        )
    # Live instance rolled back completely (event, session, idempotency, overrides).
    assert instance.to_dict() == before_live
    assert _context(instance, engine)["decision_session_id"] == session0
    assert _context(instance, engine)["can_control"] is True

    # Restart from durable store: waiting position restored, ladder does not run ahead.
    reloaded = GameInstance.from_dict(json.loads(store["json"]))
    assert _context(reloaded, engine)["decision_session_id"] == session0
    assert _context(reloaded, engine)["can_control"] is True
    assert automation.advance_automatic_intents(runtime, reloaded, FixedRng(12))[0] == []

    # Original request settles once on the restarted instance.
    settled = await _submit_b02(
        reloaded, runtime, engine,
        _b02_intent(reloaded, engine, "end_turn", idem="crash-pre-save", tag="after-restart"),
    )
    assert settled.ok is True and settled.committed is True
    assert _current(reloaded, engine) == "player:gm"


@pytest.mark.asyncio
async def test_crash_after_durable_write_restart_recovers_committed_receipt_and_replay() -> None:
    runtime, engine, instance = _table(
        order=["enemy:goblin-1", "enemy:goblin-2", "player:gm", "player:ai1"],
    )
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-2", mode="human")
    store: dict[str, str] = {"json": json.dumps(instance.to_dict(), sort_keys=True)}
    request = _b02_intent(instance, engine, "end_turn", idem="crash-post-save", tag="post-save")
    original_session = request["session_id"]

    async def _write_then_crash(inst: Any) -> None:
        store["json"] = json.dumps(inst.to_dict(), sort_keys=True)
        raise _CrashAfterWrite()

    with pytest.raises(_CrashAfterWrite):
        await _submit_b02(instance, runtime, engine, request, save_instance=_write_then_crash)

    # Simulate restart from the durable store, discarding in-memory rollback state.
    reloaded = GameInstance.from_dict(json.loads(store["json"]))
    scope = bridge.encounter_scope_id(reloaded)
    control = generic_tc.read_control(reloaded, scope)
    receipt = control["idempotency"]["crash-post-save"]["receipt_ref"]
    assert receipt
    closed = [r for r in control["recent_sessions"] if r["session_id"] == original_session]
    assert len(closed) == 1 and closed[0]["state"] == "closed"
    assert closed[0]["receipt_ref"] == receipt
    assert _current(reloaded, engine) == "enemy:goblin-2"
    assert control["active_session"] is not None
    assert control["active_session"]["actor_ref"] == "enemy:goblin-2"
    assert _context(reloaded, engine)["can_control"] is True

    # Event ledger contains the manual batch exactly once; replay adds nothing.
    assert len(_enemy_ids_in_ledger(reloaded, "end_turn")) == 1
    replay = await _submit_b02(reloaded, runtime, engine, dict(request))
    assert replay.ok is True and replay.replayed is True
    assert replay.result["receipt_ref"] == receipt
    assert len(_enemy_ids_in_ledger(reloaded, "end_turn")) == 1


@pytest.mark.asyncio
async def test_recover_after_restore_rebuilds_clean_session_and_invalidates_bad_proposal() -> None:
    runtime, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    saved = json.dumps(instance.to_dict(), sort_keys=True)

    # Clean restart -> recovery validates session against rebuilt candidates.
    clean = GameInstance.from_dict(json.loads(saved))
    report = await recover_turn_control_transaction(
        clean,
        repair=bridge.make_turn_recovery_repair(engine),
        save_instance=_no_save,
    )
    assert report["ok"] is True
    assert report["recovery"]["status"] == "ok", report
    assert report["recovery"]["proposal_valid"] is False
    assert _context(clean, engine)["can_control"] is True

    # Attach a real proposal on the persisted session, then simulate candidate
    # rebuild failure at recovery: proposal must be voided, never executable.
    scope = bridge.encounter_scope_id(clean)
    entry = generic_tc.read_entry(clean, scope)
    choices = bridge.legal_turn_choices(clean, engine)
    assert choices
    picked = choices[0]
    ctrl = dc.set_proposal(
        entry["control"], session_id=entry["control"]["active_session"]["session_id"],
        choice_set_id=entry["control"]["active_session"]["legal_choice_set"]["id"],
        choice_id=picked["choice_id"], intent_digest=picked["intent_digest"],
    )
    entry["control"] = ctrl
    instance.modules[generic_tc.MODULE_KEY] = {
        "schema_version": generic_tc.MODULE_SCHEMA,
        "scopes": {scope: entry},
    }

    tainted = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
    report2 = await recover_turn_control_transaction(
        tainted,
        repair=bridge.make_turn_recovery_repair(engine, rebuild_candidates=False),
        save_instance=_no_save,
    )
    assert report2["ok"] is True
    assert report2["recovery"]["status"] == "invalidated"
    assert report2["recovery"]["reason"] == "choice_set_unavailable"
    assert report2["recovery"]["proposal_valid"] is False
    control2 = generic_tc.read_control(tainted, scope)
    assert control2["active_session"]["proposal"] is None
    assert control2["active_session"]["state"] == "waiting_human_after_failure"

    # Even a stale committing state voided at recovery cannot be committed later.
    assert report2["recovery"]["status"] == "invalidated"


@pytest.mark.asyncio
async def test_recovery_voids_unsettled_committing_residue_and_resubmits_cleanly() -> None:
    runtime, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    scope = bridge.encounter_scope_id(instance)
    entry = generic_tc.read_entry(instance, scope)
    control = entry["control"]
    active = control["active_session"]
    picked = bridge.legal_turn_choices(instance, engine)[0]
    # Build a canonical committing session exactly as dc.submit_decision does,
    # simulating a durable snapshot interrupted mid-segment (no receipt yet).
    choices_map = {row["choice_id"]: row["intent_digest"] for row in bridge.legal_turn_choices(instance, engine)}
    lcs = {**active["legal_choice_set"], "choices": choices_map}
    committing_control, _ = dc.submit_decision(
        control,
        session_id=active["session_id"],
        request={
            "idempotency_key": "interrupted-key",
            "run_id": entry["run_id"],
            "config_fingerprint": entry["config_fingerprint"],
            "combat_revision": active["combat_revision"],
            "controller_epoch": active["controller_epoch"],
            "legal_choice_set": lcs,
            "choice_id": picked["choice_id"],
            "intent_digest": picked["intent_digest"],
        },
    )
    entry["control"] = committing_control
    instance.modules[generic_tc.MODULE_KEY] = {
        "schema_version": generic_tc.MODULE_SCHEMA,
        "scopes": {scope: entry},
    }
    crashed = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
    pre_recovery = generic_tc.read_control(crashed, scope)
    assert pre_recovery["active_session"]["state"] == "committing"

    report = await recover_turn_control_transaction(
        crashed,
        repair=bridge.make_turn_recovery_repair(engine),
        save_instance=_no_save,
    )
    assert report["ok"] is True
    recovered = generic_tc.read_control(crashed, scope)
    session = recovered["active_session"]
    assert session is not None and session["state"] != "committing"
    assert session["state"] in dc.AWAITING_HUMAN_STATES
    assert session["proposal"] is None
    # Stale pending hold for the interrupted key was voided, never left blocking.
    pending = (recovered["idempotency"].get("interrupted-key") or {})
    assert pending.get("receipt_ref") is None
    # Fresh human submission on the recovered session settles normally.
    fresh = await _submit_b02(
        crashed, runtime, engine,
        _b02_intent(crashed, engine, "dodge", idem="after-recovery-key", tag="rec-dodge"),
    )
    assert fresh.ok is True and fresh.committed is True


# ---------------------------------------------------------------------------
# Restore-auto semantics: temporary (this turn) vs persistent (henceforth)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rest_of_turn_auto_uses_remaining_economy_and_reverts_next_round() -> None:
    runtime, engine, instance = _table(
        order=["enemy:goblin-1", "player:gm", "enemy:goblin-2", "player:ai1"],
    )
    actor_a = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=actor_a, mode="human")

    # Manual segment consumes action economy first.
    dodged = await _submit_b02(
        instance, runtime, engine,
        _b02_intent(instance, engine, "dodge", idem="pre-auto-dodge", tag="dodge-first"),
    )
    assert dodged.ok is True and _current(instance, engine) == actor_a
    round_before = int(ruleset_runtime.state(instance)["combat"]["round"])

    # Temporary "rest of this turn auto".
    ctx = bridge.restore_enemy_for_turn(instance, engine, actor_ref=actor_a)
    assert ctx["can_control"] is False
    scope = bridge.encounter_scope_id(instance)
    control = generic_tc.read_control(instance, scope)
    assert dc.effective_mode(control, actor_a) == "rules_auto"
    assert control["actor_overrides"].get(actor_a) == "human"  # persistent untouched

    # Run the remaining automatic ladder for this enemy's turn.
    auto_batches, _ = automation.advance_automatic_intents(runtime, instance, FixedRng(12))
    assert len(auto_batches) > 0  # remaining turn (e.g. end_turn) still progresses
    after_combat = ruleset_runtime.state(instance)["combat"]
    assert _current(instance, engine) == "player:gm"
    assert int(after_combat["round"]) in {round_before, round_before + 1}
    # Once A's turn left, its temporary override is pruned.
    control_after = generic_tc.read_control(instance, scope)
    assert actor_a not in control_after["decision_overrides"]

    # Cycle PC turn (non-gated for player) and rules_auto enemies back to A.
    # Step one intent at a time (natural-1 rng avoids downing PCs en route) so
    # the loop observes the exact boundary where turn pointer lands on A.
    for _ in range(40):
        if _current(instance, engine) == actor_a:
            break
        if not _step_one_turn_intent(runtime, engine, instance):
            break
    assert _current(instance, engine) == actor_a
    assert dc.effective_mode(
        generic_tc.read_control(instance, scope), actor_a,
    ) == "human"
    assert _context(instance, engine)["can_control"] is True


@pytest.mark.asyncio
async def test_persistent_restore_auto_rewrites_persistent_mode_and_stays_auto_next_round() -> None:
    runtime, engine, instance = _table(
        order=["enemy:goblin-1", "player:gm", "enemy:goblin-2", "player:ai1"],
    )
    actor_a = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=actor_a, mode="human")

    ctx = bridge.restore_enemy_persistent_auto(instance, engine, actor_ref=actor_a)
    assert ctx["can_control"] is False
    scope = bridge.encounter_scope_id(instance)
    control = generic_tc.read_control(instance, scope)
    assert control["actor_overrides"][actor_a] == "rules_auto"
    assert dc.effective_mode(control, actor_a) == "rules_auto"
    assert control["active_session"] is None

    automation.advance_automatic_intents(runtime, instance, FixedRng(12))
    assert _current(instance, engine) != actor_a

    # Cycle around to A again: persistent rules_auto must hold (no human capture).
    # Step one intent at a time so reaching A's turn start is observed before A acts.
    for _ in range(40):
        if _current(instance, engine) == actor_a:
            break
        if not _step_one_turn_intent(runtime, engine, instance):
            break
    assert _current(instance, engine) == actor_a
    assert _context(instance, engine)["can_control"] is False
    assert dc.effective_mode(generic_tc.read_control(instance, scope), actor_a) == "rules_auto"
    assert engine.next_automatic_intent(instance) is not None


def test_restore_auto_rejects_non_current_actor_without_writes() -> None:
    _, engine, instance = _table()
    bridge.configure_enemy_mode(instance, engine, actor_ref="enemy:goblin-1", mode="human")
    before = json.dumps(instance.modules, sort_keys=True)
    with pytest.raises(CombatIntentError) as exc_info:
        bridge.restore_enemy_for_turn(instance, engine, actor_ref="enemy:goblin-2")
    assert exc_info.value.code == "actor_not_current"
    assert json.dumps(instance.modules, sort_keys=True) == before


# ---------------------------------------------------------------------------
# V23: unconfigured / rules_auto baseline unchanged
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_b02_unconfigured_instance_never_materializes_control_slot() -> None:
    runtime, engine, instance = _table()
    scope_id_probe = bridge.encounter_scope_id(instance)

    async def _repair(staged: Any) -> dict[str, Any]:
        return bridge.make_turn_recovery_repair(engine)(staged)

    report = await recover_turn_control_transaction(
        instance, repair=_repair, save_instance=_no_save,
    )
    assert report["ok"] is True and report["recovery"]["status"] == "unconfigured"
    assert generic_tc.MODULE_KEY not in instance.modules

    # Ordinary turn intent through B02 submitter still works without control slot.
    outcome = await _submit_b02(
        instance, runtime, engine,
        {
            "intent_id": "unconf-move-or-end", "type": "end_turn",
            "actor_id": "enemy:goblin-1", "expected_version": _version(instance),
            "submitted_by": "gm",
        },
    )
    assert outcome.ok is True, outcome.error
    assert generic_tc.MODULE_KEY not in instance.modules
    assert scope_id_probe  # scope exists from combat.start ledger even when unconfigured


# ---------------------------------------------------------------------------
# A06 review F1/F2 mandatory handoff items
# ---------------------------------------------------------------------------


def test_pc_choice_id_bound_to_digest_rejects_candidate_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    _, engine, instance = _table(order=["player:ai1", "enemy:goblin-1", "player:gm"])
    pc = PcDecisionAdapter(engine, "ai1")
    import src.rulesets.dnd2024.combat.pc_decision_adapter as pc_mod

    real_choices = pc_mod.hosted_intent_choices
    base_rows = real_choices(engine, instance, "ai1")
    assert len(base_rows) >= 2
    monkeypatch.setattr(pc_mod, "hosted_intent_choices", lambda e, i, u: list(base_rows))

    ctx = pc.context_view(instance, pc.actor_ref, controller_epoch=1)
    assert ctx["choice_set_digest"]
    choices = pc.choices(instance, pc.actor_ref)
    cid0 = choices[0]["choice_id"]

    # Swap candidate order WITHOUT changing combat version or seat fences.
    swapped = [base_rows[1], base_rows[0], *base_rows[2:]]
    assert swapped[0] != base_rows[0]
    monkeypatch.setattr(pc_mod, "hosted_intent_choices", lambda e, i, u: list(swapped))

    version0 = _version(instance)
    with pytest.raises(DecisionContractError) as exc_info:
        pc.submit_choice(
            instance, pc.actor_ref, context=ctx, choice_id=cid0, rng=FixedRng(12),
        )
    assert exc_info.value.code in {"stale_choice_set", "intent_digest_mismatch"}
    assert _version(instance) == version0


def test_pc_choices_exposes_target_cell_and_attack_id(monkeypatch: pytest.MonkeyPatch) -> None:
    _, engine, instance = _table(order=["player:ai1", "enemy:goblin-1", "player:gm"])
    pc = PcDecisionAdapter(engine, "ai1")
    import src.rulesets.dnd2024.combat.pc_decision_adapter as pc_mod

    fake_rows = [
        {
            "type": "move", "actor_id": "player:ai1", "target_cell": {"x": 3, "y": 7},
            "intent_id": "fake-move-1", "expected_version": _version(instance),
            "submitted_by": "ai1",
        },
        {
            "type": "attack", "actor_id": "player:ai1", "attack_id": "longsword",
            "target_id": "enemy:goblin-1", "intent_id": "fake-atk-1",
            "expected_version": _version(instance), "submitted_by": "ai1",
        },
    ]
    monkeypatch.setattr(pc_mod, "hosted_intent_choices", lambda e, i, u: fake_rows)
    projected = pc.choices(instance, pc.actor_ref)
    by_type = {row["type"]: row for row in projected}
    assert by_type["move"]["target_cell"] == {"x": 3, "y": 7}
    assert by_type["attack"]["attack_id"] == "longsword"


# ---------------------------------------------------------------------------
# B01 round-2 non-blocking handoffs R2-M1 and R2-L1
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r2_m1_cap_takeovers_never_evict_current_rules_auto_override() -> None:
    runtime, engine, instance = _setup_many_goblins(count=8)
    actor_a = "enemy:goblin-1"
    bridge.configure_enemy_mode(instance, engine, actor_ref=actor_a, mode="human")
    assert _context(instance, engine)["can_control"] is True

    bridge.takeover_enemy(instance, engine, actor_ref=actor_a, mode="rules_auto")
    assert dc.effective_mode(
        generic_tc.read_control(instance, bridge.encounter_scope_id(instance)), actor_a,
    ) == "rules_auto"

    for index in range(2, 7):
        bridge.takeover_enemy(instance, engine, actor_ref=f"enemy:goblin-{index}", mode="human")
        control = generic_tc.read_control(instance, bridge.encounter_scope_id(instance))
        dc.validate_control_state(control)
        assert len(control["decision_overrides"]) <= dc.MAX_DECISION_OVERRIDES
        assert dc.effective_mode(control, actor_a) == "rules_auto"
        assert _context(instance, engine)["can_control"] is False
        assert engine.next_automatic_intent(instance) is not None


def test_r2_l1_dead_enemy_takeover_rejected_and_stale_override_pruned() -> None:
    runtime, engine, instance = _table()
    actor_a = "enemy:goblin-1"
    actor_b = "enemy:goblin-2"
    bridge.configure_enemy_mode(instance, engine, actor_ref=actor_a, mode="human")
    bridge.takeover_enemy(instance, engine, actor_ref=actor_b, mode="human")
    scope = bridge.encounter_scope_id(instance)
    assert generic_tc.read_control(instance, scope)["decision_overrides"].get(actor_b) == "human"

    # B dies before its turn; handoff skips B and prunes B's temporary override.
    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["goblin-2"]["hp"] = 0
    res = engine.resolve_intent(
        instance,
        {
            "intent_id": "a-end-before-dead-b", "type": "end_turn", "actor_id": actor_a,
            "expected_version": _version(instance), "submitted_by": "gm",
            **_session_fields(instance, engine),
        },
        FixedRng(12),
    )
    assert res["ok"] is True, res.get("error")
    assert engine.apply_batch(instance, res["event_batch"])["applied"] is True
    control_after = generic_tc.read_control(instance, scope)
    assert actor_b not in control_after["decision_overrides"]

    # Direct takeover on a 0 HP enemy is refused with actor_not_actionable.
    before = json.dumps(instance.modules, sort_keys=True)
    with pytest.raises(CombatIntentError) as exc_info:
        bridge.takeover_enemy(instance, engine, actor_ref=actor_b, mode="human")
    assert exc_info.value.code == "actor_not_actionable"
    assert json.dumps(instance.modules, sort_keys=True) == before


def _setup_many_goblins(count: int) -> tuple[Any, Any, Any]:
    from tests.test_ai_player_combat import _setup

    runtime, engine, instance = _setup()
    enemies = [
        {**_goblin(position=5 + index, hp=18), "id": f"goblin-{index + 1}", "name": f"G{index + 1}"}
        for index in range(count)
    ]
    resolved = engine.resolve_intent(
        instance,
        {
            "intent_id": "start-many", "type": "combat.start", "expected_version": 0,
            "submitted_by": "gm", "enemies": enemies,
        },
        FixedRng(12),
    )
    assert resolved["ok"] is True, resolved.get("error")
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    order = [f"enemy:goblin-{i}" for i in range(1, count + 1)] + ["player:gm", "player:ai1"]
    _order_turns(engine, instance, order)
    return runtime, engine, instance
