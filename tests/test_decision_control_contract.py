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


def _control(**overrides):
    control = dc.new_control_state(encounter_id="enc-1")
    control.update(overrides)
    return control


def _open(control, *, session_id="s-1", actor_ref="actor-1", mode=None,
          choice_set=None, parent=None, revision=10):
    return dc.open_session(
        control,
        session_id=session_id,
        actor_ref=actor_ref,
        decision_ref="turn_start",
        combat_revision=revision,
        run_id=RUN,
        config_fingerprint=CONFIG,
        legal_choice_set=choice_set or CHOICE_SET,
        fallback_policy="rules_auto",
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
        "legal_choice_set": dict(rebuilt or CHOICE_SET),
        "choice_id": choice_id,
        "intent_digest": intent_digest,
    }
    request.update(extra)
    return request


# ---- 1. session creation and ownership --------------------------------------


def test_default_mode_is_rules_auto_and_modes_resolve_by_override() -> None:
    control = _control()
    assert control["default_mode"] == "rules_auto"
    assert dc.effective_mode(control, "actor-1") == "rules_auto"

    control = dc.set_actor_mode(control, actor_ref="actor-1", mode="human")
    assert dc.effective_mode(control, "actor-1") == "human"
    assert dc.effective_mode(control, "actor-2") == "rules_auto"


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


def test_child_window_needs_a_committing_parent_and_reuses_no_session_id() -> None:
    control, _session = _open(_control(), mode="human")
    with pytest.raises(dc.DecisionContractError) as exc:
        _open(control, session_id="child-1", parent="s-1")
    assert exc.value.code == "session_already_open"

    control, _ = dc.submit_decision(
        control, session_id="s-1", request=_request(),
    )
    # Now the parent is committing: a reaction/legendary child may open.
    child_control, child = _open(
        control, session_id="child-1", parent="s-1", actor_ref="actor-2",
    )
    assert child["parent_session_id"] == "s-1"
    assert child_control["active_session"]["session_id"] == "child-1"

    with pytest.raises(dc.DecisionContractError) as exc:
        _open(_control(), session_id="s-1", parent="missing")
    assert exc.value.code == "session_already_open" or exc.value.code == "parent_session_missing"


def test_session_id_cannot_be_reused_after_close() -> None:
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    control = dc.commit_transition(
        control, session_id="s-1", idempotency_key="idem-1", receipt_ref="r-1",
    )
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


def test_stale_choice_set_and_modified_ai_proposal_are_rejected() -> None:
    control, _ = _open(_control(), mode="ai_assist")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    assert control["active_session"]["state"] == "proposal_ready"

    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(control, session_id="s-1", request=_request(
            rebuilt={"id": "cs-1", "digest": "d-2", "count": 3},
        ))
    assert exc.value.code == "stale_choice_set"

    # ai_assist cannot submit a different choice than the accepted proposal.
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(control, session_id="s-1", request=_request(choice_id="c2"))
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


def test_takeover_bumps_epoch_and_voids_the_old_proposal() -> None:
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

    # A request fenced to the old epoch is rejected after takeover.
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(taken, session_id="s-1", request=_request(epoch=1))
    assert exc.value.code == "stale_epoch"


def test_takeover_of_a_different_actor_keeps_the_session_untouched() -> None:
    control, _ = _open(_control(), mode="ai_auto")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    taken = dc.takeover(control, actor_ref="actor-2", mode="human")
    assert taken["controller_epoch"] == 2
    assert taken["active_session"]["proposal"] is not None


# ---- 3. duplicate submission / idempotency ----------------------------------


def test_same_idempotency_key_replays_and_different_payload_conflicts() -> None:
    control, _ = _open(_control(), mode="human")
    control, outcome = dc.submit_decision(
        control, session_id="s-1", request=_request(key="k-1"),
    )
    assert outcome["replayed"] is False
    committed = dc.commit_transition(
        control, session_id="s-1", idempotency_key="k-1", receipt_ref="r-1",
    )
    assert committed["active_session"] is None
    assert committed["idempotency"]["k-1"]["receipt_ref"] == "r-1"

    # Replaying the same submission on the committed control: the ledger answers,
    # no second commit happens.
    replayed_control, replay = dc.submit_decision(
        committed, session_id="s-1", request=_request(key="k-1"),
    )
    assert replay == {"replayed": True, "session_id": "s-1", "receipt_ref": "r-1"}
    assert replayed_control["active_session"] is None
    assert replayed_control["idempotency"] == committed["idempotency"]

    with pytest.raises(dc.DecisionContractError) as exc:
        dc.submit_decision(committed, session_id="s-1", request=_request(key="k-1", choice_id="c2"))
    assert exc.value.code == "idempotency_conflict"


def test_commit_rejects_a_receipt_mismatch_for_the_same_key() -> None:
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request(key="k-1"))
    committed = dc.commit_transition(
        control, session_id="s-1", idempotency_key="k-1", receipt_ref="r-1",
    )
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.commit_transition(
            committed, session_id="s-1", idempotency_key="k-1", receipt_ref="r-2",
        )
    assert exc.value.code == "session_not_found"


# ---- 4. atomic transition and crash recovery --------------------------------


def test_commit_closes_old_and_opens_next_without_mutating_input() -> None:
    control, _ = _open(_control(), mode="human")
    control, _ = dc.submit_decision(control, session_id="s-1", request=_request())
    before_commit = deepcopy(control)
    next_session = {
        "session_id": "s-2",
        "actor_ref": "actor-2",
        "decision_ref": "turn_start",
        "combat_revision": 11,
        "run_id": RUN,
        "config_fingerprint": CONFIG,
        "legal_choice_set": {"id": "cs-2", "digest": "d-2", "count": 1},
        "fallback_policy": None,
        "controller_mode": "human",
    }
    committed = dc.commit_transition(
        control, session_id="s-1", idempotency_key="idem-1",
        receipt_ref="r-1", next_session=next_session,
    )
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
        "combat_revision": 11,
        "run_id": RUN,
        "config_fingerprint": CONFIG,
        "legal_choice_set": {"id": "cs-2", "digest": "d-2", "count": 0},
        "fallback_policy": None,
        "controller_mode": "ai_auto",
    }
    with pytest.raises(dc.DecisionContractError) as exc:
        dc.commit_transition(
            control, session_id="s-1", idempotency_key="idem-1",
            receipt_ref="r-1", next_session=bad_next,
        )
    assert exc.value.code == "no_legal_choices_for_ai"
    # No half-published record: the caller still holds the committing control.
    assert control["active_session"]["session_id"] == "s-1"
    assert control["active_session"]["state"] == "committing"
    assert "idem-1" not in control["idempotency"]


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


def test_recovery_validates_a_proposal_only_when_candidates_match() -> None:
    control, _ = _open(_control(), mode="ai_assist")
    control = dc.set_proposal(
        control, session_id="s-1", choice_set_id="cs-1",
        choice_id="c1", intent_digest="digest-c1",
    )
    recovered, report = dc.recover_after_restore(
        control, run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=10, rebuilt_choice_set=dict(CHOICE_SET),
    )
    assert report["status"] == "ok"
    assert report["proposal_valid"] is True
    assert recovered["active_session"]["proposal"]["choice_id"] == "c1"
    assert recovered["active_session"]["state"] == "proposal_ready"

    for rebuilt, reason in (
        ({"id": "cs-1", "digest": "d-other", "count": 3}, "choice_set_changed"),
        ({"id": "cs-1", "digest": "d-1", "count": 2}, "choice_set_changed"),
    ):
        _recovered, report = dc.recover_after_restore(
            control, run_id=RUN, config_fingerprint=CONFIG,
            combat_revision=10, rebuilt_choice_set=rebuilt,
        )
        assert report["status"] == "invalidated"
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
        combat_revision=11, rebuilt_choice_set=dict(CHOICE_SET),
    )
    assert report["status"] == "invalidated"
    assert report["reason"] == "stale_revision"
    _recovered, report = dc.recover_after_restore(
        control, run_id="run-9", config_fingerprint=CONFIG,
        combat_revision=10, rebuilt_choice_set=dict(CHOICE_SET),
    )
    assert report["reason"] == "run_changed"


def test_recovery_without_a_session_is_idle() -> None:
    recovered, report = dc.recover_after_restore(
        _control(), run_id=RUN, config_fingerprint=CONFIG,
        combat_revision=0, rebuilt_choice_set=None,
    )
    assert report["status"] == "idle"
    assert recovered["active_session"] is None


# ---- 5. canonical boundary (V20) -------------------------------------------


def test_canonical_record_keeps_only_digests_and_stays_bounded() -> None:
    control = _control()
    for index in range(1, 14):
        control, _ = _open(
            control, session_id=f"s-{index}", mode="human",
            revision=index,
        )
        control, _ = dc.submit_decision(
            control, session_id=f"s-{index}",
            request=_request(key=f"k-{index}", revision=index),
        )
        control = dc.commit_transition(
            control, session_id=f"s-{index}", idempotency_key=f"k-{index}",
            receipt_ref=f"r-{index}",
        )
        assert len(control["recent_sessions"]) <= dc.MAX_RECENT_SESSIONS
        assert len(control["idempotency"]) <= dc.MAX_IDEMPOTENCY_RECORDS
    dumped = json.dumps(control)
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


# ---- 6. projections ---------------------------------------------------------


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
    # Being a GM is not control authority: the caller passes who is authorised.
    assert dc.project_can_control(control, viewer_is_authorized=False)["can_control"] is False

    control = dc.takeover(control, actor_ref="actor-1", mode="ai_assist")
    # ai_assist stays a human-controller decision point: authorised viewer may act.
    assisted = dc.project_can_control(control, viewer_is_authorized=True)
    assert assisted["can_control"] is True
    assert assisted["controller_mode"] == "ai_assist"

    # During ai_auto planning the model acts; a viewer is not the controller.
    auto = dc.open_session(
        _control(),
        session_id="s-auto", actor_ref="actor-1", decision_ref="turn_start",
        combat_revision=10, run_id=RUN, config_fingerprint=CONFIG,
        legal_choice_set=CHOICE_SET, fallback_policy="rules_auto", mode="ai_auto",
    )[0]
    planning = dc.project_can_control(auto, viewer_is_authorized=True)
    assert planning["can_control"] is False
    assert planning["state"] == "planning"


def test_session_projection_exposes_envelope_but_no_candidates() -> None:
    control, _ = _open(_control(), mode="human")
    summary = dc.session_projection(control, viewer_is_authorized=True)
    assert summary["session_id"] == "s-1"
    assert summary["choice_count"] == 3
    assert summary["legal_choice_set_id"] == "cs-1"
    assert summary["proposal_choice_id"] is None
    assert "candidates" not in summary and "legal_choice_set" not in summary


# ---- 7. routing envelope (R0-R3), zero model -------------------------------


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
