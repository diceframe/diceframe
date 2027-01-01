"""A05 contract tests: sessions, fences, atomic transitions, recovery, routing.

The generic decision-control contract is language-neutral and pure: every test
drives ``src.engine.decision_control`` directly (no D&D runtime, no I/O, no
model).  They define the contract that B01/B02 must satisfy on the live path.
"""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from src.engine import decision_control as dc

CHOICE_SET = {"id": "cs-1", "digest": "d-1", "count": 3}
CONFIG = "cfg-1"
RUN = "run-1"


def _rebuilt(**overrides):
    value = {
        **CHOICE_SET,
        "choices": {"c1": "digest-c1", "c2": "digest-c2", "c3": "digest-c3"},
    }
    value.update(overrides)
    return value


def _control(**overrides):
    control = dc.new_control_state(encounter_id="enc-1")
    control.update(overrides)
    return control


def _open(control, *, session_id="s-1", actor_ref="actor-1", mode=None,
          choice_set=None, parent=None, revision=10, fallback_policy="rules_auto",
          fallback_available=True):
    return dc.open_session(
        control,
        session_id=session_id,
        actor_ref=actor_ref,
        decision_ref="turn_start",
        combat_revision=revision,
        run_id=RUN,
        config_fingerprint=CONFIG,
        legal_choice_set=choice_set or CHOICE_SET,
        fallback_policy=fallback_policy,
        fallback_available=fallback_available,
        parent_session_id=parent,
        mode=mode,
    )


def _request(*, choice_id="c1", key="idem-1", revision=10, epoch=1,
             rebuilt=None, intent_digest="digest-c1", **extra):
    request = {
        "run_id": RUN,
        "config_fingerprint": CONFIG,
        "combat_revision": revision,
        "controller_epoch": epoch,
        "idempotency_key": key,
        "legal_choice_set": dict(rebuilt or _rebuilt()),
        "choice_id": choice_id,
        "intent_digest": intent_digest,
    }
    request.update(extra)
    return request


def _commit(control, *, session_id="s-1", key="idem-1", receipt="r-1",
            revision=10, next_session=None):
    return dc.commit_transition(
        control, session_id=session_id, idempotency_key=key,
        receipt_ref=receipt, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=revision, next_session=next_session,
    )


def _submit_commit(control, *, session_id="s-1", key="idem-1", receipt="r-1",
                   revision=10, choice_id="c1", intent_digest="digest-c1",
                   epoch=1):
    control, _ = dc.submit_decision(
        control, session_id=session_id,
        request=_request(key=key, revision=revision, choice_id=choice_id,
                         intent_digest=intent_digest, epoch=epoch),
    )
    return _commit(control, session_id=session_id, key=key, receipt=receipt,
                   revision=revision)


# ---- 1. session creation and ownership --------------------------------------


def test_default_mode_is_rules_auto_and_modes_resolve_by_layer() -> None:
    control = _control()
    assert control["default_mode"] == "rules_auto"
    assert dc.effective_mode(control, "actor-1") == "rules_auto"

    control = dc.set_actor_mode(control, actor_ref="actor-1", mode="human")
    assert dc.effective_mode(control, "actor-1") == "human"
    assert dc.effective_mode(control, "actor-2") == "rules_auto"

    taken = dc.takeover(control, actor_ref="actor-1", mode="ai_assist")
    assert dc.effective_mode(taken, "actor-1") == "ai_assist"
    # Temporary takeover never rewrites the persistent actor override (02.2).
    assert taken["actor_overrides"]["actor-1"] == "human"
    assert taken["decision_overrides"]["actor-1"] == "ai_assist"


def test_open_session_is_typed_by_mode_and_single_active_invariant() -> None:
    control = _control()
    control, session = _open(control, mode="human")
    assert session["state"] == "waiting_human"
    assert session["controller_epoch"] == 1
    assert control["active_session"]["session_id"] == "s-1"

    with pytest.raises(dc.DecisionContractError) as exc:
        _open(control, session_id="s-2")
    assert exc.value.code == "session_already_open"

    control, session = _open(_control(), mode="ai_assist")
    assert session["state"] == "planning"


def test_ai_modes_are_refused_without_legal_choices() -> None:
    empty = {"id": "cs-0", "digest": "d-0", "count": 0}
    with pytest.raises(dc.DecisionContractError) as exc:
        _open(_control(), mode="ai_auto", choice_set=empty)
    assert exc.value.code == "no_legal_choices_for_ai"
    with pytest.raises(dc.DecisionContractError) as exc:
        _open(_control(), mode="ai_assist", choice_set=empty)
    assert exc.value.code == "no_legal_choices_for_ai"
    # A human can always be offered a decision point; rules_auto stays legacy.
    control, session = _open(_control(), mode="human", choice_set=empty)
    assert session["state"] == "waiting_human"


def test_child_window_suspends_committing_parent_and_restores_it() -> None:
    control, _ = _open(_control(), mode="human")
    with pytest.raises(dc.DecisionContractError) as exc:
        _open(control, session_id="child-1", parent="s-1")
    assert exc.value.code == "session_already_open"

    control, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    child_control, child = _open(
        control, session_id="child-1", parent="s-1", actor_ref="actor-2",
    )
    assert child["parent_session_id"] == "s-1"
    assert child_control["active_session"]["session_id"] == "child-1"
    # Parent is suspended, not lost: its chosen choice and key survive.
    suspended = child_control["suspended_sessions"]
    assert [row["session_id"] for row in suspended] == ["s-1"]
    assert suspended[0]["state"] == "committing"
    assert suspended[0]["chosen_choice_id"] == "c1"
    assert suspended[0]["idempotency_key"] == "idem-1"

    # The child cannot be committed with a next session; closing it resumes parent.
    child_control, _ = dc.submit_decision(
        child_control, session_id="child-1",
        request=_request(key="child-key", choice_id="c2", intent_digest="digest-c2"),
    )
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(
            child_control, session_id="child-1", key="child-key", receipt="r-child",
            next_session={
                "session_id": "s-3", "actor_ref": "actor-3",
                "decision_ref": "turn_start", "combat_revision": 10,
                "run_id": RUN, "config_fingerprint": CONFIG,
                "legal_choice_set": CHOICE_SET, "fallback_policy": None,
                "controller_mode": "human",
            },
        )
    assert exc.value.code == "invalid_next_session"
    resumed = _commit(child_control, session_id="child-1", key="child-key",
                      receipt="r-child")
    assert resumed["active_session"]["session_id"] == "s-1"
    assert resumed["active_session"]["state"] == "committing"
    assert resumed["suspended_sessions"] == []
    assert resumed["recent_sessions"][-1]["session_id"] == "child-1"
    assert resumed["recent_sessions"][-1]["receipt_ref"] == "r-child"

    # The parent then settles normally with its own key and receipt.
    settled = _commit(resumed, session_id="s-1", key="idem-1", receipt="r-parent")
    assert settled["active_session"] is None
    assert settled["recent_sessions"][-1]["session_id"] == "s-1"
    assert settled["recent_sessions"][-1]["closed_choice_id"] == "c1"

    with pytest.raises(dc.DecisionContractError) as exc:
        _open(resumed, session_id="s-1")
    assert exc.value.code == "session_id_reused"
    with pytest.raises(dc.DecisionContractError) as exc:
        _open(_control(), session_id="s-1", parent="missing")
    assert exc.value.code == "parent_session_missing"


def test_session_id_cannot_be_reused_after_close() -> None:
    control = _submit_commit(_open(_control(), mode="human")[0])
    with pytest.raises(dc.DecisionContractError) as exc:
        _open(control, session_id="s-1")
    assert exc.value.code == "session_id_reused"


# ---- 2. fences: revision / epoch / run / config / choice set / proposal ----


def test_stale_revision_epoch_run_and_config_are_rejected() -> None:
    control, _ = _open(_control(), mode="human")
    for field, value, code in (
        ("combat_revision", 11, "stale_revision"),
        ("controller_epoch", 0, "stale_epoch"),
        ("run_id", "run-2", "run_changed"),
        ("config_fingerprint", "cfg-2", "config_changed"),
    ):
        request = _request()
        request[field] = value
        with pytest.raises(dc.DecisionContractError) as exc:
            dc.submit_decision(control, session_id="s-1", request=request)
        assert exc.value.code == code, field


def test_stale_choice_set_unknown_choice_and_modified_ai_proposal_are_rejected() -> None:
    control, _ = _open(_control(), mode="ai_assist")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    assert control["active_session"]["state"] == "proposal_ready"

    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(control, session_id="s-1", request=_request(
            rebuilt=_rebuilt(digest="d-2"),
        ))
    assert exc.value.code == "stale_choice_set"

    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(control, session_id="s-1", request=_request(choice_id="c9", intent_digest="digest-c9"))
    assert exc.value.code == "choice_not_in_set"

    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(control, session_id="s-1", request=_request(
            rebuilt={k: v for k, v in _rebuilt().items() if k != "choices"},
        ))
    assert exc.value.code == "choice_membership_unverified"

    # ai_assist cannot submit a different choice than the accepted proposal.
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(control, session_id="s-1", request=_request(
            choice_id="c2", intent_digest="digest-c2",
        ))
    assert exc.value.code == "stale_proposal"

    updated, outcome = dc.submit_decision(
        control, session_id="s-1", request=_request(),
    )
    assert outcome["replayed"] is False
    assert updated["active_session"]["state"] == "committing"


def test_human_may_modify_a_proposal_but_still_against_the_legal_set() -> None:
    control, _ = _open(_control(), mode="human")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    control, outcome = dc.submit_decision(
        control, session_id="s-1",
        request=_request(choice_id="c2", intent_digest="digest-c2"),
    )
    assert outcome["replayed"] is False
    assert control["active_session"]["chosen_choice_id"] == "c2"


def test_transition_cannot_reach_reserved_states_or_bypass_submit() -> None:
    control, _ = _open(_control(), mode="human")
    for target in ("committing", "closed", "cancelled"):
        with pytest.raises(dc.DecisionContractError) as exc:
            dc.transition(control, session_id="s-1", to_state=target)
        assert exc.value.code == "invalid_session_transition", target
    assert control["active_session"]["state"] == "waiting_human"
    # A legal lifecycle move still works.
    moved = dc.transition(control, session_id="s-1", to_state="planning")
    assert moved["active_session"]["state"] == "planning"
    # Aborting an unsettled submission clears its in-flight binding.
    committing, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    aborted = dc.transition(committing, session_id="s-1", to_state="waiting_human")
    session = aborted["active_session"]
    assert session["state"] == "waiting_human"
    assert session["chosen_choice_id"] is None
    assert session["intent_digest"] is None
    assert session["idempotency_key"] is None


def test_takeover_bumps_epoch_and_voids_the_old_proposal_and_commit() -> None:
    control, _ = _open(_control(), mode="ai_auto")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    taken = dc.takeover(control, actor_ref="actor-1", mode="human")
    assert taken["controller_epoch"] == 2
    session = taken["active_session"]
    assert session["proposal"] is None
    assert session["controller_epoch"] == 2
    assert session["state"] == "waiting_human"
    assert dc.effective_mode(taken, "actor-1") == "human"

    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(taken, session_id="s-1", request=_request(epoch=1))
    assert exc.value.code == "stale_epoch"

    # Old AI submission in commit flight is voided by the takeover (03.3).
    submitted, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    assert submitted["active_session"]["state"] == "committing"
    taken_in_flight = dc.takeover(submitted, actor_ref="actor-1", mode="human")
    session = taken_in_flight["active_session"]
    assert session["state"] == "waiting_human"
    assert session["chosen_choice_id"] is None
    assert session["idempotency_key"] is None
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(taken_in_flight, session_id="s-1", key="idem-1", receipt="r-old")
    assert exc.value.code == "session_not_committing"


def test_takeover_of_another_actor_keeps_the_session_usable() -> None:
    control, _ = _open(_control(), mode="ai_auto")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    taken = dc.takeover(control, actor_ref="actor-2", mode="human")
    assert taken["controller_epoch"] == 2
    # The epoch bump voids the in-flight proposal but the record stays valid.
    dc.validate_control_state(taken)
    assert taken["active_session"]["state"] == "waiting_human"
    assert taken["active_session"]["proposal"] is None
    assert taken["active_session"]["controller_epoch"] == 2
    assert taken["active_session"]["controller_mode"] == "ai_auto"
    projected = dc.project_can_control(taken, viewer_is_authorized=True)
    assert projected["session_id"] == "s-1"
    # The session can be submitted again under the new epoch and settle.
    submitted = dc.submit_decision(
        taken, session_id="s-1", request=_request(epoch=2, key="k-2"),
    )[0]
    assert submitted["active_session"]["state"] == "committing"
    settled = _commit(submitted, session_id="s-1", key="k-2", receipt="r-2")
    assert settled["active_session"] is None
    # A following decision point opens normally after the other-actor takeover.
    reopened, _ = _open(settled, session_id="s-2", revision=10)
    assert reopened["active_session"]["session_id"] == "s-2"


# ---- 3. duplicate submission / idempotency ----------------------------------


def test_same_idempotency_key_replays_and_different_payload_conflicts() -> None:
    control, _ = _open(_control(), mode="human")
    control, outcome = dc.submit_decision(
        control, session_id="s-1", request=_request(key="k-1"),
    )
    assert outcome["replayed"] is False
    assert outcome["pending_commit"] is True

    # A repeated submit while committing is an idempotent pending acknowledgement.
    pending_control, pending = dc.submit_decision(
        control, session_id="s-1", request=_request(key="k-1"),
    )
    assert pending == {
        "replayed": True, "pending_commit": True, "session_id": "s-1",
        "receipt_ref": None,
    }
    assert pending_control == control

    # A different key while committing is refused (no parallel settlement).
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(control, session_id="s-1", request=_request(key="k-2"))
    assert exc.value.code == "session_committing"

    committed = _commit(control, session_id="s-1", key="k-1", receipt="r-1")
    assert committed["active_session"] is None
    assert committed["idempotency"]["k-1"]["receipt_ref"] == "r-1"

    replayed_control, replay = dc.submit_decision(
        committed, session_id="s-1", request=_request(key="k-1"),
    )
    assert replay == {
        "replayed": True, "pending_commit": False, "session_id": "s-1",
        "receipt_ref": "r-1",
    }
    assert replayed_control["active_session"] is None
    assert replayed_control["idempotency"] == committed["idempotency"]

    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(committed, session_id="s-1", request=_request(key="k-1", choice_id="c2", intent_digest="digest-c2"))
    assert exc.value.code == "idempotency_conflict"

    # Replaying the same key from a different context must not be treated as
    # the same request: full fingerprint (session/run/config/revision/epoch).
    for field, value in (
        ("run_id", "run-X"), ("config_fingerprint", "cfg-X"),
        ("combat_revision", 999), ("controller_epoch", 99),
    ):
        request = _request(key="k-1")
        request[field] = value
        with pytest.raises(dc.DecisionContractError) as exc:
            dc.submit_decision(committed, session_id="s-1", request=request)
        assert exc.value.code == "idempotency_conflict", field
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(committed, session_id="s-other", request=_request(key="k-1"))
    assert exc.value.code == "idempotency_conflict"


def test_commit_must_use_the_submission_key_and_matching_fences() -> None:
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request(key="k-1"))
    for kwargs, code in (
        ({"key": "k-other"}, "idempotency_conflict"),
        ({"key": "k-1", "revision": 11}, "stale_revision"),
    ):
        with pytest.raises(dc.DecisionContractError) as exc:
            _commit(control, session_id="s-1", **kwargs)
        assert exc.value.code == code
    for field, value, code in (
        ("run_id", "run-X", "run_changed"),
        ("config_fingerprint", "cfg-X", "config_changed"),
    ):
        kwargs = {
            "session_id": "s-1", "idempotency_key": "k-1", "receipt_ref": "r-1",
            "run_id": RUN, "config_fingerprint": CONFIG, "combat_revision": 10,
        }
        kwargs[field] = value
        with pytest.raises(dc.DecisionContractError) as exc:
            dc.commit_transition(control, **kwargs)
        assert exc.value.code == code


def test_a_settled_commit_replay_returns_without_reopening() -> None:
    control = _submit_commit(_open(_control(), mode="human")[0], key="k-1", receipt="r-1")
    assert control["recent_sessions"][-1]["receipt_ref"] == "r-1"
    # Exact retry of commit_transition is idempotent: same record, no reopen.
    replayed = _commit(control, session_id="s-1", key="k-1", receipt="r-1")
    assert replayed == control
    assert dc.validate_control_state(replayed) is None
    # Different receipt, key or context with a settled key conflicts.
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(control, session_id="s-1", key="k-1", receipt="r-other")
    assert exc.value.code == "idempotency_conflict"
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(control, session_id="s-1", key="k-1", receipt="r-1", revision=11)
    assert exc.value.code == "idempotency_conflict"
    # submit_decision replay also finds the recorded receipt.
    _again, outcome = dc.submit_decision(control, session_id="s-1", request=_request(key="k-1"))
    assert outcome["replayed"] is True and outcome["receipt_ref"] == "r-1"
    assert outcome["pending_commit"] is False


# ---- 4. atomic transition and crash recovery --------------------------------


def test_commit_closes_old_and_opens_next_without_mutating_input() -> None:
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    before_commit = deepcopy(control)
    next_session = {
        "session_id": "s-2",
        "actor_ref": "actor-2",
        "decision_ref": "turn_start",
        "combat_revision": 10,
        "run_id": RUN,
        "config_fingerprint": CONFIG,
        "legal_choice_set": {"id": "cs-2", "digest": "d-2", "count": 1},
        "fallback_policy": None,
        "controller_mode": "human",
    }
    committed = _commit(control, next_session=next_session)
    # Input untouched: a failed save can publish the old record instead.
    assert control == before_commit
    assert committed["active_session"]["session_id"] == "s-2"
    assert committed["active_session"]["state"] == "waiting_human"
    assert committed["recent_sessions"][-1]["session_id"] == "s-1"
    assert committed["recent_sessions"][-1]["state"] == "closed"
    assert committed["recent_sessions"][-1]["receipt_ref"] == "r-1"
    assert committed["recent_sessions"][-1]["closed_choice_id"] == "c1"


def test_a_rejected_next_session_leaves_the_old_session_committing() -> None:
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    bad_next = {
        "session_id": "s-2",
        "actor_ref": "actor-2",
        "decision_ref": "turn_start",
        "combat_revision": 10,
        "run_id": RUN,
        "config_fingerprint": CONFIG,
        "legal_choice_set": {"id": "cs-2", "digest": "d-2", "count": 0},
        "fallback_policy": None,
        "controller_mode": "ai_auto",
    }
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(control, next_session=bad_next)
    assert exc.value.code == "no_legal_choices_for_ai"
    # No half-published record: the caller still holds the committing control.
    assert control["active_session"]["session_id"] == "s-1"
    assert control["active_session"]["state"] == "committing"
    assert control["idempotency"]["idem-1"]["receipt_ref"] is None


def test_recovery_drops_a_proposal_when_candidates_cannot_be_rebuilt() -> None:
    control, _ = _open(_control(), mode="ai_assist")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    # Persist and reload through JSON to prove the record is plain data.
    reloaded = json.loads(json.dumps(control))

    recovered, report = dc.recover_after_restore(
        reloaded, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=10, rebuilt_choice_set=None,
    )
    assert report["status"] == "invalidated"
    assert report["reason"] == "choice_set_unavailable"
    assert report["proposal_valid"] is False
    assert recovered["active_session"]["proposal"] is None
    assert recovered["active_session"]["state"] == "waiting_human_after_failure"


def test_recovery_validates_a_proposal_against_membership_and_digest() -> None:
    control, _ = _open(_control(), mode="ai_assist")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    recovered, report = dc.recover_after_restore(
        control, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=10, rebuilt_choice_set=_rebuilt(),
    )
    assert report["status"] == "ok"
    assert report["proposal_valid"] is True
    assert recovered["active_session"]["proposal"]["choice_id"] == "c1"
    assert recovered["active_session"]["state"] == "proposal_ready"

    for rebuilt, reason in (
        (_rebuilt(digest="d-other"), "choice_set_changed"),
        (_rebuilt(count=2), "choice_set_changed"),
        (_rebuilt(choices={"c2": "digest-c2", "c3": "digest-c3"}), "choice_not_in_set"),
        (_rebuilt(choices={"c1": "digest-other", "c2": "digest-c2"}), "intent_digest_mismatch"),
        ({k: v for k, v in _rebuilt().items() if k != "choices"}, "choice_membership_unverified"),
    ):
        _recovered, report = dc.recover_after_restore(
            control, run_id=RUN, config_fingerprint=CONFIG,
            combat_revision=10, rebuilt_choice_set=rebuilt,
        )
        assert report["status"] == "invalidated", rebuilt
        assert report["reason"] == reason
        assert report["proposal_valid"] is False


def test_recovery_rejects_a_stale_revision_or_run() -> None:
    control, _ = _open(_control(), mode="ai_assist")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    _recovered, report = dc.recover_after_restore(
        control, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=11, rebuilt_choice_set=_rebuilt(),
    )
    assert report["status"] == "invalidated"
    assert report["reason"] == "stale_revision"
    _recovered, report = dc.recover_after_restore(
        control, run_id="run-9", config_fingerprint=CONFIG,
        combat_revision=10, rebuilt_choice_set=_rebuilt(),
    )
    assert report["reason"] == "run_changed"


def test_recovery_voids_an_unsettled_commit_so_old_choice_cannot_settle() -> None:
    control, _ = _open(_control(), mode="ai_assist")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    assert control["active_session"]["state"] == "committing"

    recovered, report = dc.recover_after_restore(
        control, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=11, rebuilt_choice_set=None,
    )
    assert report["status"] == "invalidated"
    assert report["reason"] == "stale_revision"
    session = recovered["active_session"]
    assert session["state"] == "waiting_human_after_failure"
    assert session["chosen_choice_id"] is None
    assert session["intent_digest"] is None
    assert session["idempotency_key"] is None
    # The recovery ran without a rebuilt candidate set, so the stale commit
    # can never be settled afterwards.
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(recovered, session_id="s-1", key="idem-1", receipt="r-after-crash")
    assert exc.value.code == "session_not_committing"


def test_recovery_keeps_a_valid_in_flight_commit_settleable() -> None:
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    recovered, report = dc.recover_after_restore(
        control, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=10, rebuilt_choice_set=_rebuilt(),
    )
    assert report["status"] == "ok"
    assert report["proposal_valid"] is True
    assert recovered["active_session"]["state"] == "committing"
    settled = _commit(recovered, session_id="s-1", key="idem-1", receipt="r-1")
    assert settled["active_session"] is None


def test_recovery_without_a_session_is_idle() -> None:
    recovered, report = dc.recover_after_restore(
        _control(), run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=0, rebuilt_choice_set=None,
    )
    assert report["status"] == "idle"
    assert recovered["active_session"] is None


# ---- 5. failure exit / capability degradation ---------------------------------


def test_fallback_policy_requires_the_ruleset_capability() -> None:
    with pytest.raises(dc.DecisionContractError) as exc:
        _open(_control(), mode="ai_assist", fallback_policy="rules_auto",
              fallback_available=False)
    assert exc.value.code == "fallback_policy_unavailable"
    # Without the capability only an explicit human wait policy is accepted.
    control, session = _open(
        _control(), mode="ai_assist", fallback_policy=None, fallback_available=False,
    )
    assert session["fallback_policy"] is None
    control, outcome = dc.on_plan_failure(
        control, session_id="s-1", fallback_available=False,
    )
    assert outcome == {
        "exit": "waiting_human", "session_id": "s-1", "reason": "no_fallback_policy",
    }
    assert control["active_session"]["state"] == "waiting_human_after_failure"


def test_plan_failure_uses_deterministic_fallback_only_when_available() -> None:
    control, _ = _open(
        _control(), mode="ai_assist", fallback_policy="rules_auto",
        fallback_available=True,
    )
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    # Capability disappeared between open and failure: never guess a fallback.
    waited, outcome = dc.on_plan_failure(
        control, session_id="s-1", fallback_available=False,
    )
    assert outcome["exit"] == "waiting_human"
    assert outcome["reason"] == "fallback_unavailable"
    assert waited["active_session"]["state"] == "waiting_human_after_failure"
    assert waited["active_session"]["proposal"] is None

    fell_back, outcome = dc.on_plan_failure(
        control, session_id="s-1", fallback_available=True,
    )
    assert outcome == {"exit": "deterministic_fallback", "session_id": "s-1"}
    assert fell_back["active_session"]["state"] == "planning"
    assert fell_back["active_session"]["proposal"] is None


# ---- 6. canonical boundary (V20) -------------------------------------------


def test_canonical_record_keeps_only_digests_and_stays_bounded() -> None:
    control = _control()
    for index in range(1, 14):
        control, _ = _open(
            control, session_id=f"s-{index}", mode="human",
            revision=index, fallback_policy=None,
        )
        control, _ = dc.submit_decision(
            control, session_id=f"s-{index}",
            request=_request(key=f"k-{index}", revision=index),
        )
        control = _commit(
            control, session_id=f"s-{index}", key=f"k-{index}",
            receipt=f"r-{index}", revision=index,
        )
        assert len(control["recent_sessions"]) <= dc.MAX_RECENT_SESSIONS
        assert len(control["idempotency"]) <= dc.MAX_IDEMPOTENCY_RECORDS
    dumped = json.dumps(control)
    assert "choices" not in control["recent_sessions"][-1]
    assert "candidates" not in dumped
    assert "context_bundle" not in dumped
    assert "legal_choices" not in dumped
    assert len(control["recent_sessions"]) == dc.MAX_RECENT_SESSIONS
    assert dc.MAX_RECENT_SESSIONS < 13


def test_unknown_schema_version_fails_closed() -> None:
    control = _control()
    control["schema_version"] = 99
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.validate_control_state(control)
    assert exc.value.code == "unsupported_schema_version"


# ---- 7. projections ---------------------------------------------------------


def test_can_control_projection_requires_an_authorised_viewer() -> None:
    idle = dc.project_can_control(_control(), viewer_is_authorized=True)
    assert idle["can_control"] is False
    assert idle["session_id"] is None

    control, _ = _open(_control(), mode="human")
    waiting = dc.project_can_control(control, viewer_is_authorized=True)
    assert waiting["can_control"] is True
    assert waiting["session_id"] == "s-1"
    assert waiting["actor_ref"] == "actor-1"
    assert waiting["state"] == "waiting_human"
    # Being a GM is not control authority: the caller passes who is authorised,
    # and an unauthorised viewer sees a redacted envelope only.
    viewer = dc.project_can_control(control, viewer_is_authorized=False)
    assert viewer["can_control"] is False
    assert viewer["session_id"] is None
    assert viewer["actor_ref"] is None
    assert viewer["controller_mode"] is None
    assert viewer["legal_choice_set_id"] is None

    # During ai_auto planning the model acts; a viewer is not the controller.
    auto = _open(_control(), session_id="s-auto", mode="ai_auto")[0]
    planning = dc.project_can_control(auto, viewer_is_authorized=True)
    assert planning["can_control"] is False
    assert planning["state"] == "planning"


def test_session_projection_exposes_envelope_but_no_candidates() -> None:
    control, _ = _open(_control(), mode="human")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    summary = dc.session_projection(control, viewer_is_authorized=True)
    assert summary["session_id"] == "s-1"
    assert summary["choice_count"] == 3
    assert summary["legal_choice_set_id"] == "cs-1"
    assert summary["proposal_choice_id"] == "c1"
    assert "candidates" not in summary and "legal_choice_set" not in summary

    redacted = dc.session_projection(control, viewer_is_authorized=False)
    assert redacted["can_control"] is False
    assert redacted["session_id"] is None
    assert redacted["actor_ref"] is None
    assert "proposal_choice_id" not in redacted
    assert "decision_ref" not in redacted


# ---- 8. routing envelope (R0-R3), zero model -------------------------------


def test_routing_envelope_enforces_tiers_and_cap() -> None:
    facts = {"candidate_count": 3, "distinct_target_count": 2}
    envelope = dc.routing_envelope(
        decision_ref="turn_start", tier="R1",
        eligible_tiers=["R0", "R1", "R2"], max_tier_allowed="R1",
        demand_facts=facts, threshold_ref="policy-v0",
    )
    assert envelope["envelope_version"] == 1
    assert envelope["tier"] == "R1"
    assert envelope["exit_semantics"]["on_over_cap"] == "human_wait"
    assert envelope["threshold_ref"] == "policy-v0"

    with pytest.raises(dc.DecisionContractError) as exc:
        dc.routing_envelope(
            decision_ref="turn_start", tier="R2",
            eligible_tiers=["R0", "R1", "R2"], max_tier_allowed="R1",
            demand_facts=facts,
        )
    assert exc.value.code == "tier_over_automation_cap"
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.routing_envelope(
            decision_ref="turn_start", tier="R3",
            eligible_tiers=["R0", "R1"], max_tier_allowed="R3",
            demand_facts=facts,
        )
    assert exc.value.code == "tier_not_eligible"


def test_routing_exit_semantics_are_explicit_and_extendable() -> None:
    envelope = dc.routing_envelope(
        decision_ref="turn_start", tier="R0", eligible_tiers=["R0"],
        max_tier_allowed="R0", demand_facts={},
        exit_semantics={"on_timeout": "fallback"},
    )
    assert dc.routing_exit(envelope, "timeout") == "fallback"
    assert dc.routing_exit(envelope, "over_cap") == "human_wait"
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.routing_exit(envelope, "unknown_symptom")
    assert exc.value.code == "unknown_routing_symptom"


def test_decision_control_module_is_language_neutral_and_model_free() -> None:
    source = Path(dc.__file__).read_text(encoding="utf-8").lower()
    for forbidden in (
        "initiative", "turn_slots", "spell_slot", "economy", "enemy:",
        "frightened", "dnd2024", "llm", "openai", "provider",
    ):
        assert forbidden not in source, forbidden


def test_capability_protocols_are_optional_and_presence_gated() -> None:
    from src.rulesets import contracts

    class PointOnly:
        def decision_point(self, instance):
            return None

    point = PointOnly()
    assert isinstance(point, contracts.DecisionPointRuntime)
    assert not isinstance(point, contracts.DecisionChoiceRuntime)
    assert not isinstance(point, contracts.DecisionContextRuntime)
    assert not isinstance(point, contracts.DecisionFallbackPolicy)


# ---- review round 2: N1-N7 counterexamples -------------------------------------


def _suspend_parent(*, parent_mode="human", parent_key="kp", child_id="c-1"):
    parent_control, _ = _open(
        _control(), session_id="p-1", mode=parent_mode, fallback_policy=None,
    )
    if parent_mode != "human":
        parent_control = dc.set_proposal(
            parent_control, session_id="p-1", choice_set_id="cs-1",
            choice_id="c1", intent_digest="digest-c1",
        )
    parent_control, _ = dc.submit_decision(
        parent_control, session_id="p-1", request=_request(key=parent_key),
    )
    return _open(
        parent_control, session_id=child_id, parent="p-1",
        actor_ref="actor-2", mode="human", choice_set=CHOICE_SET,
    )


def test_n1_recovery_covers_suspended_parents_so_stale_choice_never_settles() -> None:
    control, _ = _suspend_parent()

    # Case 1: world revision changed on restore; cancel child and try to settle parent.
    recovered, report = dc.recover_after_restore(
        control, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=11, rebuilt_choice_set=_rebuilt(),
    )
    assert report["status"] == "invalidated"
    parent_row = recovered["suspended_sessions"][0]
    assert parent_row["state"] == "waiting_human_after_failure"
    assert parent_row["chosen_choice_id"] is None
    assert parent_row["idempotency_key"] is None
    resumed = dc.cancel_session(recovered, session_id="c-1")
    assert resumed["active_session"]["session_id"] == "p-1"
    assert resumed["active_session"]["state"] == "waiting_human_after_failure"
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(resumed, session_id="p-1", key="kp", receipt="r-stale-parent")
    assert exc.value.code == "session_not_committing"
    dc.validate_control_state(resumed)

    # Case 2: revision unchanged, but caller only supplied the active child's
    # rebuilt set and nothing for the suspended parent -> fail closed on parent.
    recovered2, _report2 = dc.recover_after_restore(
        control, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=10, rebuilt_choice_set=_rebuilt(),
    )
    assert recovered2["suspended_sessions"][0]["state"] == "waiting_human_after_failure"
    resumed2 = dc.cancel_session(recovered2, session_id="c-1")
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(resumed2, session_id="p-1", key="kp", receipt="r-unverified-parent")
    assert exc.value.code == "session_not_committing"

    # Case 3: child commits (closes) rather than cancels after parent invalidation.
    submitted_child, _ = dc.submit_decision(
        recovered, session_id="c-1",
        request=_request(
            key="kc", revision=11, choice_id="c2", intent_digest="digest-c2",
        ),
    )
    closed_child = _commit(
        submitted_child, session_id="c-1", key="kc", receipt="r-child-2",
        revision=11,
    )
    assert closed_child["active_session"]["session_id"] == "p-1"
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(closed_child, session_id="p-1", key="kp", receipt="r-via-close")
    assert exc.value.code == "session_not_committing"


def test_n1_suspended_parent_survives_recovery_only_with_its_own_rebuilt_set() -> None:
    parent_cs = {"id": "cs-parent", "digest": "d-parent", "count": 2}
    parent_rebuilt = {
        **parent_cs,
        "choices": {"c1": "digest-c1", "c9": "digest-c9"},
    }
    p, _ = dc.open_session(
        _control(), session_id="p-1", actor_ref="actor-1", decision_ref="turn_start",
        combat_revision=10, run_id=RUN, config_fingerprint=CONFIG,
        legal_choice_set=parent_cs, fallback_policy=None, mode="human",
    )
    p, _ = dc.submit_decision(
        p, session_id="p-1",
        request=_request(key="kp", rebuilt={
            **parent_cs, "choices": {"c1": "digest-c1", "c9": "digest-c9"},
        }),
    )
    child, _ = dc.open_session(
        p, session_id="c-1", parent_session_id="p-1",
        actor_ref="actor-2", decision_ref="reaction", combat_revision=10,
        run_id=RUN, config_fingerprint=CONFIG, legal_choice_set=CHOICE_SET,
        mode="human",
    )
    recovered, report = dc.recover_after_restore(
        child, run_id=RUN, config_fingerprint=CONFIG, combat_revision=10,
        rebuilt_choice_set=_rebuilt(),
        rebuilt_choice_sets={"c-1": _rebuilt(), "p-1": parent_rebuilt},
    )
    assert report["status"] == "ok"
    assert recovered["suspended_sessions"][0]["state"] == "committing"
    resumed = dc.cancel_session(recovered, session_id="c-1")
    settled = _commit(resumed, session_id="p-1", key="kp", receipt="r-parent-ok")
    assert settled["recent_sessions"][-1]["closed_choice_id"] == "c1"
    dc.validate_control_state(settled)


def test_n2_fallback_available_defaults_fail_closed_everywhere() -> None:
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.open_session(
            _control(), session_id="s-1", actor_ref="actor-1", decision_ref="turn",
            combat_revision=10, run_id=RUN, config_fingerprint=CONFIG,
            legal_choice_set=CHOICE_SET, fallback_policy="rules_auto",
            mode="ai_assist",
        )
    assert exc.value.code == "fallback_policy_unavailable"

    control, _ = dc.open_session(
        _control(), session_id="s-1", actor_ref="actor-1", decision_ref="turn",
        combat_revision=10, run_id=RUN, config_fingerprint=CONFIG,
        legal_choice_set=CHOICE_SET, fallback_policy=None, mode="human",
    )
    control, _ = dc.submit_decision(
        control, session_id="s-1", request=_request(key="k-next"),
    )
    base_next = {
        "session_id": "s-2", "actor_ref": "actor-1", "decision_ref": "turn",
        "combat_revision": 10, "run_id": RUN, "config_fingerprint": CONFIG,
        "legal_choice_set": CHOICE_SET, "fallback_policy": "rules_auto",
        "controller_mode": "ai_assist",
    }
    for override in ({}, {"fallback_available": "false"}, {"fallback_available": 1}):
        with pytest.raises(dc.DecisionContractError) as exc:
            _commit(control, session_id="s-1", key="k-next", next_session={
                **base_next, **override,
            })
        assert exc.value.code == "fallback_policy_unavailable"


def test_n3_bare_choice_id_list_never_skips_intent_digest_check() -> None:
    list_rebuilt = {**CHOICE_SET, "choices": ["c1", "c2", "c3"]}
    control, _ = _open(_control(), mode="human")
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(
            control, session_id="s-1",
            request=_request(intent_digest="WRONG-digest", rebuilt=list_rebuilt),
        )
    assert exc.value.code == "choice_membership_unverified"

    ai_control, _ = _open(_control(), mode="ai_assist", fallback_policy=None)
    ai_control = dc.set_proposal(
        ai_control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="WRONG-digest",
    )
    recovered, report = dc.recover_after_restore(
        ai_control, run_id=RUN, config_fingerprint=CONFIG, combat_revision=10,
        rebuilt_choice_set=list_rebuilt,
    )
    assert report["status"] == "invalidated"
    assert report["reason"] == "choice_membership_unverified"
    assert recovered["active_session"]["proposal"] is None

    # Mapping with empty digest strings is also refused.
    bad_digest_map = {**CHOICE_SET, "choices": {"c1": ""}}
    with pytest.raises(dc.DecisionContractError):
        dc.submit_decision(
            control, session_id="s-1",
            request=_request(rebuilt=bad_digest_map),
        )


def test_n4_decision_overrides_never_leak_across_root_sessions_and_are_bounded() -> None:
    control, _ = _open(_control(), mode="ai_auto", fallback_policy=None)
    control = dc.takeover(control, actor_ref="actor-2", mode="human")
    assert dc.effective_mode(control, "actor-2") == "human"
    # Voided by takeover; close actor-1's root session -> overrides clear.
    dc.submit_decision(
        control, session_id="s-1",
        request=_request(epoch=2, key="k-2"),
    )
    control, _ = dc.submit_decision(
        control, session_id="s-1",
        request=_request(epoch=2, key="k-2b"),
    )
    closed = _commit(control, session_id="s-1", key="k-2b", receipt="r-2b")
    assert closed["decision_overrides"] == {}
    assert dc.effective_mode(closed, "actor-2") == "rules_auto"

    # Cancel path also clears root decision overrides.
    cancelled = dc.cancel_session(control, session_id="s-1")
    assert cancelled["decision_overrides"] == {}

    # Many unrelated takeovers evict non-chain keys and never exceed the bound;
    # filling the cap with unrelated keys never blocks taking over the active actor.
    looped, _ = _open(_control(), mode="ai_auto", fallback_policy=None)
    for index in range(20):
        looped = dc.takeover(looped, actor_ref=f"extra-{index}", mode="human")
        assert len(looped["decision_overrides"]) <= dc.MAX_DECISION_OVERRIDES
        dc.validate_control_state(looped)
    current_actor = dc.takeover(looped, actor_ref="actor-1", mode="human")
    assert dc.effective_mode(current_actor, "actor-1") == "human"
    assert len(current_actor["decision_overrides"]) <= dc.MAX_DECISION_OVERRIDES
    dc.validate_control_state(current_actor)


def test_n5_voided_commits_clear_pending_ledger_so_same_key_can_resubmit() -> None:
    # Path A: explicit abort via transition out of committing.
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request(key="k-a"))
    aborted = dc.transition(control, session_id="s-1", to_state="planning")
    assert "k-a" not in aborted["idempotency"]
    retried, outcome = dc.submit_decision(
        aborted, session_id="s-1", request=_request(key="k-a"),
    )
    assert outcome["replayed"] is False
    assert retried["active_session"]["state"] == "committing"

    # Path B: recovery invalidation, then re-submit under new fences with same key.
    ctrl, _ = _open(_control(), mode="human")
    ctrl, _ = dc.submit_decision(ctrl, session_id="s-1", request=_request(key="k-b"))
    recovered, _report = dc.recover_after_restore(
        ctrl, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=10, rebuilt_choice_set=None,
    )
    assert "k-b" not in recovered["idempotency"]
    # Session now waits for human at same revision/epoch: same key resubmits fresh.
    resubmitted, outcome_b = dc.submit_decision(
        recovered, session_id="s-1", request=_request(key="k-b"),
    )
    assert outcome_b["replayed"] is False
    assert resubmitted["active_session"]["state"] == "committing"

    # Path C: takeover during committing drops the pending ledger entry.
    taken = dc.takeover(ctrl, actor_ref="actor-1", mode="human")
    assert "k-b" not in taken["idempotency"]


def test_n7_next_session_rejects_bool_and_non_int_revision_cleanly() -> None:
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(
        control, session_id="s-1", request=_request(key="k-1"),
    )
    base_next = {
        "session_id": "s-2", "actor_ref": "actor-1", "decision_ref": "turn",
        "run_id": RUN, "config_fingerprint": CONFIG,
        "legal_choice_set": CHOICE_SET, "fallback_policy": None,
        "controller_mode": "human",
    }
    for bad_value in (True, False, "not-an-int", None):
        with pytest.raises(dc.DecisionContractError) as exc:
            _commit(control, session_id="s-1", key="k-1", next_session={
                **base_next, "combat_revision": bad_value,
            })
        assert exc.value.code == "invalid_combat_revision"
    # Non-string session_id in next_session is rejected rather than str()-coerced.
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(control, session_id="s-1", key="k-1", next_session={
            **base_next, "combat_revision": 10, "session_id": 123,
        })
    assert exc.value.code == "invalid_session_id"


# ---- review round 3: M1-M6 counterexamples -------------------------------------


@pytest.mark.parametrize("field,bad_value,new_value", [
    ("combat_revision", 11, 11),
    ("run_id", "run-2", "run-2"),
    ("config_fingerprint", "cfg-2", "cfg-2"),
])
def test_m1_recovery_invalidated_session_rejects_old_context_accepts_new(
    field, bad_value, new_value,
) -> None:
    control, _ = _open(_control(), mode="ai_assist", fallback_policy=None)
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    kwargs = {
        "run_id": RUN, "config_fingerprint": CONFIG, "combat_revision": 10,
        "rebuilt_choice_set": _rebuilt(),
    }
    kwargs[field] = new_value if field != "combat_revision" else bad_value
    recovered, report = dc.recover_after_restore(control, **kwargs)
    assert report["status"] == "invalidated"
    session = recovered["active_session"]
    assert session["state"] == "waiting_human_after_failure"
    assert session["proposal"] is None
    assert session["combat_revision"] == (11 if field == "combat_revision" else 10)
    assert session["run_id"] == ("run-2" if field == "run_id" else RUN)
    expected_cfg = "cfg-2" if field == "config_fingerprint" else CONFIG
    assert session["config_fingerprint"] == expected_cfg

    # Old context (old revision/run/config + old choice c1) cannot resubmit.
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(recovered, session_id="s-1", request=_request(key="old-k"))
    assert exc.value.code in {"stale_revision", "run_changed", "config_changed"}
    dc.validate_control_state(recovered)

    # Honest fresh submission under the recovered context and rebuilt set works.
    fresh = _request(key="new-k", choice_id="c2", intent_digest="digest-c2")
    fresh["combat_revision"] = int(recovered["active_session"]["combat_revision"])
    fresh["run_id"] = str(recovered["active_session"]["run_id"])
    fresh["config_fingerprint"] = str(recovered["active_session"]["config_fingerprint"])
    submitted, outcome = dc.submit_decision(recovered, session_id="s-1", request=fresh)
    assert outcome["replayed"] is False
    settled = dc.commit_transition(
        submitted, session_id="s-1", idempotency_key="new-k", receipt_ref="r-new",
        run_id=fresh["run_id"], config_fingerprint=fresh["config_fingerprint"],
        combat_revision=fresh["combat_revision"],
    )
    assert settled["recent_sessions"][-1]["closed_choice_id"] == "c2"


def test_m1_suspended_parent_rebound_on_recovery_cannot_settle_old_revision() -> None:
    control, _ = _suspend_parent()
    recovered, report = dc.recover_after_restore(
        control, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=11, rebuilt_choice_set=_rebuilt(),
        rebuilt_choice_sets={"c-1": _rebuilt()},
    )
    assert report["status"] == "invalidated"
    resumed = dc.cancel_session(recovered, session_id="c-1")
    assert resumed["active_session"]["combat_revision"] == 11
    assert resumed["active_session"]["state"] == "waiting_human_after_failure"
    with pytest.raises(dc.DecisionContractError) as exc:
        _commit(resumed, session_id="p-1", key="kp", receipt="r-old-parent")
    assert exc.value.code == "session_not_committing"
    with pytest.raises(dc.DecisionContractError) as exc2:
        dc.submit_decision(resumed, session_id="p-1", request=_request(key="kp", revision=10))
    assert exc2.value.code == "stale_revision"


def test_m2_and_m6_boolean_flags_are_strictly_literal_true() -> None:
    control, _ = _open(_control(), mode="ai_assist", fallback_policy="rules_auto")
    for bad_flag in ("false", 1, 0, "true", None):
        failed, outcome = dc.on_plan_failure(
            control, session_id="s-1", fallback_available=bad_flag,  # type: ignore[arg-type]
        )
        assert outcome["exit"] == "waiting_human", bad_flag
        assert failed["active_session"]["state"] == "waiting_human_after_failure"

    proposed = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    for bad_auth in ("false", 1, "true"):
        proj = dc.session_projection(
            proposed, viewer_is_authorized=bad_auth,  # type: ignore[arg-type]
        )
        assert proj["can_control"] is False
        assert proj.get("proposal_choice_id") is None


def test_m4_validate_rejects_orphan_or_mismatched_suspended_stack() -> None:
    control, _ = _suspend_parent()
    orphan = json.loads(json.dumps(control))
    orphan["active_session"] = None
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.validate_control_state(orphan)
    assert exc.value.code == "invalid_control_state"
    with pytest.raises(dc.DecisionContractError):
        dc.open_session(
            orphan, session_id="new-root", actor_ref="actor-9", decision_ref="turn",
            combat_revision=10, run_id=RUN, config_fingerprint=CONFIG,
            legal_choice_set=CHOICE_SET, mode="human",
        )

    bad_parent = json.loads(json.dumps(control))
    bad_parent["active_session"]["parent_session_id"] = "DOES-NOT-EXIST"
    with pytest.raises(dc.DecisionContractError) as exc2:
        dc.validate_control_state(bad_parent)
    assert exc2.value.code == "invalid_control_state"


def test_m5_strict_digest_count_and_rebuilt_map_types() -> None:
    control, _ = _open(_control(), mode="human")
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(
            control, session_id="s-1",
            request=_request(rebuilt={**CHOICE_SET, "choices": {"c1": "123"}},
                             intent_digest=123),
        )
    assert exc.value.code == "intent_digest_mismatch"
    with pytest.raises(dc.DecisionContractError) as exc2:
        dc.submit_decision(
            control, session_id="s-1",
            request=_request(rebuilt={**CHOICE_SET, "count": True}),
        )
    assert exc2.value.code == "stale_choice_set"
    with pytest.raises(dc.DecisionContractError) as exc3:
        dc.recover_after_restore(
            control, run_id=RUN, config_fingerprint=CONFIG,
            combat_revision=10, rebuilt_choice_set=_rebuilt(),
            rebuilt_choice_sets=123,  # type: ignore[arg-type]
        )
    assert exc3.value.code == "invalid_rebuilt_choice_sets"


def test_r4_1_recover_rejects_malformed_world_identity_upfront() -> None:
    control, _ = _open(_control(), mode="human")
    for extra, code in (
        ({"run_id": "  "}, "invalid_run_id"),
        ({"config_fingerprint": ""}, "invalid_config_fingerprint"),
        ({"combat_revision": -1}, "invalid_combat_revision"),
    ):
        kwargs = {
            "run_id": RUN, "config_fingerprint": CONFIG,
            "combat_revision": 10, "rebuilt_choice_set": None, **extra,
        }
        with pytest.raises(dc.DecisionContractError) as exc:
            dc.recover_after_restore(control, **kwargs)
        assert exc.value.code == code
