"""Generic decision-control contract: sessions, fences, atomic transitions.

Frozen by card A05 (see docs/internal/combat-decision-control-plane, not shipped).
This module is language-neutral: it knows nothing about table-turn order,
action budgets, per-class resources, conditions or actor-id prefixes.  All
state is plain JSON-serialisable data so the canonical control record can be
persisted next to the existing ruleset runtime state.

Ownership boundary (A02 §2):

* canonical, persisted: the control record returned by ``new_control_state``
  (encounter default mode, per-actor overrides, controller epoch, the active
  ``DecisionSession`` and a bounded list of closed session references, the
  bounded idempotency ledger);
* derived, rebuildable: legal choice sets, context bundles and proposals.  The
  session stores only digests/ids for them, never the candidate list itself
  (V20: canonical must not grow with every decision);
* audit: written by the service layer to a separate record; not stored here.

Every mutator is a pure function returning a new control record (deep copies
of the touched parts) so a caller can stage a whole transition and publish it
atomically; a rejected call raises :class:`DecisionContractError` with a
stable snake_case code and never mutates its input.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

DECISION_CONTROL_SCHEMA_VERSION = 1

CONTROL_MODES: tuple[str, ...] = ("rules_auto", "human", "ai_assist", "ai_auto")
AI_MODES = frozenset({"ai_assist", "ai_auto"})
FALLBACK_POLICIES: tuple[str, ...] = ("rules_auto", "human_wait")

SESSION_STATES: tuple[str, ...] = (
    "open",
    "waiting_human",
    "planning",
    "proposal_ready",
    "committing",
    "waiting_human_after_failure",
    "closed",
    "cancelled",
)
ACTIVE_STATES = frozenset({
    "open", "waiting_human", "planning", "proposal_ready", "committing",
    "waiting_human_after_failure",
})
TERMINAL_STATES = frozenset({"closed", "cancelled"})

#: Allowed lifecycle transitions (02.3).  Committing is only reachable through
#: ``submit_decision``; closing/cancelling from committing goes through
#: ``commit_transition`` / ``cancel_session``.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({
        "waiting_human", "planning", "committing", "cancelled",
        "waiting_human_after_failure",
    }),
    "waiting_human": frozenset({
        "planning", "proposal_ready", "committing", "cancelled",
        "waiting_human_after_failure",
    }),
    "planning": frozenset({
        "waiting_human", "proposal_ready", "committing", "cancelled",
        "waiting_human_after_failure",
    }),
    "proposal_ready": frozenset({
        "waiting_human", "planning", "committing", "cancelled",
        "waiting_human_after_failure",
    }),
    "committing": frozenset({"closed", "cancelled", "planning", "waiting_human"}),
    "waiting_human_after_failure": frozenset({
        "waiting_human", "planning", "proposal_ready", "committing", "cancelled",
    }),
    "closed": frozenset(),
    "cancelled": frozenset(),
}

DECISION_TIERS: tuple[str, ...] = ("R0", "R1", "R2", "R3")

#: Extension fields a normal intent may carry to bind it to a decision session.
INTENT_SESSION_FIELDS: tuple[str, ...] = (
    "session_id", "combat_revision", "controller_epoch", "idempotency_key",
)

#: Canonical bounds (V20: canonical never grows unbounded per decision).
MAX_RECENT_SESSIONS = 8
MAX_IDEMPOTENCY_RECORDS = 32

#: Fields a legal choice set summary must expose (candidates themselves are
#: derived data and live outside the canonical record).
CHOICE_SET_REQUIRED_FIELDS: tuple[str, ...] = ("id", "digest", "count")


class DecisionContractError(ValueError):
    """A decision-control contract violation, with a stable snake_case code."""

    def __init__(self, code: str, message: str = "") -> None:
        self.code = code
        super().__init__(message or code)


def _require(condition: bool, code: str, message: str = "") -> None:
    if not condition:
        raise DecisionContractError(code, message)


def _validate_mode(mode: Any) -> str:
    _require(isinstance(mode, str) and mode in CONTROL_MODES, "invalid_control_mode")
    return str(mode)


def _validate_choice_set(value: Any) -> dict[str, Any]:
    _require(isinstance(value, Mapping), "invalid_legal_choice_set")
    for key in CHOICE_SET_REQUIRED_FIELDS:
        _require(key in value, "invalid_legal_choice_set", f"missing {key}")
    choice_set_id = value.get("id")
    digest = value.get("digest")
    count = value.get("count")
    _require(
        isinstance(choice_set_id, str) and bool(choice_set_id),
        "invalid_legal_choice_set", "id must be a non-empty string",
    )
    _require(
        isinstance(digest, str) and bool(digest),
        "invalid_legal_choice_set", "digest must be a non-empty string",
    )
    _require(
        isinstance(count, int) and not isinstance(count, bool) and count >= 0,
        "invalid_legal_choice_set", "count must be a non-negative int",
    )
    return {"id": choice_set_id, "digest": digest, "count": int(count)}


def _copy_control(control: Mapping[str, Any]) -> dict[str, Any]:
    validate_control_state(control)
    return deepcopy(dict(control))


# ---------------------------------------------------------------------------
# Control record
# ---------------------------------------------------------------------------


def new_control_state(
    *, encounter_id: str, default_mode: str = "rules_auto",
) -> dict[str, Any]:
    """Create the canonical control record for one encounter.

    Default mode is ``rules_auto``: old content and unconfigured encounters
    keep their current behaviour until a mode is enabled explicitly (D1).
    """

    _require(
        isinstance(encounter_id, str) and bool(encounter_id.strip()),
        "invalid_encounter_id",
    )
    mode = _validate_mode(default_mode)
    return {
        "schema_version": DECISION_CONTROL_SCHEMA_VERSION,
        "encounter_id": encounter_id,
        "default_mode": mode,
        "actor_overrides": {},
        "controller_epoch": 1,
        "active_session": None,
        "recent_sessions": [],
        "idempotency": {},
    }


def validate_control_state(control: Any) -> None:
    """Fail closed on an unknown schema version or a malformed record."""

    _require(isinstance(control, Mapping), "invalid_control_state")
    version = control.get("schema_version")
    _require(
        isinstance(version, int) and not isinstance(version, bool)
        and version == DECISION_CONTROL_SCHEMA_VERSION,
        "unsupported_schema_version",
    )
    _require(
        isinstance(control.get("encounter_id"), str)
        and bool(str(control.get("encounter_id")).strip()),
        "invalid_control_state", "encounter_id",
    )
    _validate_mode(control.get("default_mode"))
    overrides = control.get("actor_overrides")
    _require(isinstance(overrides, Mapping), "invalid_control_state", "actor_overrides")
    for actor_ref, mode in overrides.items():
        _require(
            isinstance(actor_ref, str) and bool(actor_ref.strip()),
            "invalid_control_state", "actor_overrides key",
        )
        _validate_mode(mode)
    epoch = control.get("controller_epoch")
    _require(
        isinstance(epoch, int) and not isinstance(epoch, bool) and epoch >= 1,
        "invalid_control_state", "controller_epoch",
    )
    active = control.get("active_session")
    if active is not None:
        _validate_session(active)
        _require(
            str(active.get("state")) in ACTIVE_STATES,
            "invalid_control_state", "active_session must be active",
        )
        _require(
            int(active.get("controller_epoch", 0)) == int(epoch),
            "stale_epoch_in_state",
        )
    recent = control.get("recent_sessions")
    _require(isinstance(recent, list), "invalid_control_state", "recent_sessions")
    _require(
        len(recent) <= MAX_RECENT_SESSIONS,
        "invalid_control_state", "recent_sessions exceeds bound",
    )
    for row in recent:
        _require(isinstance(row, Mapping), "invalid_control_state", "recent row")
        _require(
            row.get("state") in TERMINAL_STATES,
            "invalid_control_state", "recent row must be terminal",
        )
    idempotency = control.get("idempotency")
    _require(isinstance(idempotency, Mapping), "invalid_control_state", "idempotency")
    _require(
        len(idempotency) <= MAX_IDEMPOTENCY_RECORDS,
        "invalid_control_state", "idempotency ledger exceeds bound",
    )


def _validate_session(session: Any) -> None:
    _require(isinstance(session, Mapping), "invalid_session")
    for key in ("session_id", "actor_ref", "decision_ref", "run_id",
                "config_fingerprint"):
        _require(
            isinstance(session.get(key), str) and bool(str(session.get(key))),
            "invalid_session", key,
        )
    _require(session.get("state") in SESSION_STATES, "invalid_session", "state")
    _require(
        isinstance(session.get("controller_mode"), str)
        and session["controller_mode"] in CONTROL_MODES,
        "invalid_session", "controller_mode",
    )
    revision = session.get("combat_revision")
    _require(
        isinstance(revision, int) and not isinstance(revision, bool)
        and revision >= 0,
        "invalid_session", "combat_revision",
    )
    epoch = session.get("controller_epoch")
    _require(
        isinstance(epoch, int) and not isinstance(epoch, bool) and epoch >= 1,
        "invalid_session", "controller_epoch",
    )
    _validate_choice_set(session.get("legal_choice_set"))
    fallback = session.get("fallback_policy")
    _require(
        fallback is None or fallback in FALLBACK_POLICIES,
        "invalid_session", "fallback_policy",
    )
    proposal = session.get("proposal")
    if proposal is not None:
        _require(isinstance(proposal, Mapping), "invalid_session", "proposal")
        for key in ("choice_set_id", "choice_id", "intent_digest"):
            _require(
                isinstance(proposal.get(key), str) and bool(proposal.get(key)),
                "invalid_session", f"proposal.{key}",
            )


# ---------------------------------------------------------------------------
# Mode and controller epoch
# ---------------------------------------------------------------------------


def effective_mode(control: Mapping[str, Any], actor_ref: str) -> str:
    """Most specific configured mode for an encounter-controlled actor.

    The generic layer never inspects actor-id prefixes: callers only ask about
    actors their ruleset declares as encounter-controlled; player-seat controls
    stay owned by the host's seat policy and are not overridden here (D1/02.2).
    """

    validate_control_state(control)
    overrides = control.get("actor_overrides") or {}
    if actor_ref in overrides:
        return str(overrides[actor_ref])
    return str(control["default_mode"])


def set_actor_mode(
    control: Mapping[str, Any], *, actor_ref: str, mode: str,
) -> dict[str, Any]:
    """Configure an actor override without changing who is driving right now."""

    updated = _copy_control(control)
    _require(isinstance(actor_ref, str) and bool(actor_ref.strip()), "invalid_actor_ref")
    updated["actor_overrides"][actor_ref] = _validate_mode(mode)
    return updated


def takeover(
    control: Mapping[str, Any], *, actor_ref: str, mode: str = "human",
) -> dict[str, Any]:
    """Human/controller takeover: bump the epoch and void stale proposals.

    Bumping ``controller_epoch`` invalidates every pending session record and
    any in-flight AI plan that was fenced to the previous epoch (03.3).
    """

    updated = _copy_control(control)
    _require(isinstance(actor_ref, str) and bool(actor_ref.strip()), "invalid_actor_ref")
    new_mode = _validate_mode(mode)
    updated["controller_epoch"] = int(updated["controller_epoch"]) + 1
    updated["actor_overrides"][actor_ref] = new_mode
    session = updated.get("active_session")
    if isinstance(session, dict) and str(session.get("actor_ref")) == actor_ref:
        # The old proposal belongs to the previous epoch: drop it and wait for
        # the new controller instead of executing stale intent.
        session["proposal"] = None
        session["controller_epoch"] = int(updated["controller_epoch"])
        session["controller_mode"] = new_mode
        if new_mode in {"human", "ai_assist"} and session["state"] in {
            "planning", "proposal_ready", "open", "waiting_human_after_failure",
        }:
            session["state"] = "waiting_human"
    return updated


# ---------------------------------------------------------------------------
# Session lifecycle
# ---------------------------------------------------------------------------


def _initial_state(mode: str) -> str:
    return "waiting_human" if mode == "human" else "planning"


def _trim_recent(updated: dict[str, Any]) -> None:
    recent = list(updated.get("recent_sessions") or [])
    updated["recent_sessions"] = recent[-MAX_RECENT_SESSIONS:]


def _archive_session(updated: dict[str, Any], session: Mapping[str, Any]) -> None:
    recent = list(updated.get("recent_sessions") or [])
    recent.append({
        "session_id": session["session_id"],
        "actor_ref": session["actor_ref"],
        "decision_ref": session["decision_ref"],
        "controller_mode": session["controller_mode"],
        "state": session["state"],
        "receipt_ref": session.get("receipt_ref"),
        "closed_choice_id": session.get("chosen_choice_id"),
    })
    updated["recent_sessions"] = recent[-MAX_RECENT_SESSIONS:]
    _trim_recent(updated)


def open_session(
    control: Mapping[str, Any], *,
    session_id: str,
    actor_ref: str,
    decision_ref: str,
    combat_revision: int,
    run_id: str,
    config_fingerprint: str,
    legal_choice_set: Mapping[str, Any],
    fallback_policy: str | None = None,
    parent_session_id: str | None = None,
    mode: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Open the next atomic decision-point session.

    Returns ``(updated_control, session)``.  The active session must be absent
    or a committing parent (reaction/legendary child windows).  ``ai_assist``
    and ``ai_auto`` are refused when the legal choice set is empty.
    """

    updated = _copy_control(control)
    _require(
        isinstance(session_id, str) and bool(session_id.strip()), "invalid_session_id",
    )
    for label, value in (
        ("actor_ref", actor_ref), ("decision_ref", decision_ref),
        ("run_id", run_id), ("config_fingerprint", config_fingerprint),
    ):
        _require(
            isinstance(value, str) and bool(value.strip()), f"invalid_{label}",
        )
    _require(
        isinstance(combat_revision, int) and not isinstance(combat_revision, bool)
        and combat_revision >= 0,
        "invalid_combat_revision",
    )
    choice_set = _validate_choice_set(legal_choice_set)
    resolved_mode = (
        _validate_mode(mode) if mode is not None else effective_mode(updated, actor_ref)
    )
    _require(
        fallback_policy is None or fallback_policy in FALLBACK_POLICIES,
        "invalid_fallback_policy",
    )
    _require(
        parent_session_id is None
        or (isinstance(parent_session_id, str) and bool(parent_session_id.strip())),
        "invalid_parent_session",
    )
    seen = {row.get("session_id") for row in updated["recent_sessions"]}
    active = updated.get("active_session")
    if active is not None:
        _require(active.get("session_id") != session_id, "session_id_reused")
    _require(session_id not in seen, "session_id_reused")
    if active is not None:
        is_parent_child = (
            parent_session_id == active.get("session_id")
            and active.get("state") == "committing"
        )
        _require(is_parent_child, "session_already_open")
    elif parent_session_id is not None:
        raise DecisionContractError("parent_session_missing", "no committing parent")
    if resolved_mode in AI_MODES:
        _require(choice_set["count"] > 0, "no_legal_choices_for_ai")
    if resolved_mode == "ai_auto":
        _require(
            choice_set["count"] > 0, "no_legal_choices_for_ai",
        )

    session: dict[str, Any] = {
        "session_id": session_id,
        "parent_session_id": parent_session_id,
        "actor_ref": actor_ref,
        "decision_ref": decision_ref,
        "combat_revision": int(combat_revision),
        "controller_epoch": int(updated["controller_epoch"]),
        "controller_mode": resolved_mode,
        "run_id": run_id,
        "config_fingerprint": config_fingerprint,
        "legal_choice_set": choice_set,
        "fallback_policy": fallback_policy,
        "proposal": None,
        "state": _initial_state(resolved_mode),
        "chosen_choice_id": None,
        "receipt_ref": None,
    }
    updated["active_session"] = session
    return updated, deepcopy(session)


def set_proposal(
    control: Mapping[str, Any], *,
    session_id: str,
    choice_set_id: str,
    choice_id: str,
    intent_digest: str,
) -> dict[str, Any]:
    """Attach a derived proposal (model or human prefill) to the active session."""

    updated = _copy_control(control)
    session = _require_active(updated, session_id)
    _require(
        session["state"] in {"waiting_human", "planning", "proposal_ready"},
        "invalid_session_state",
    )
    for label, value in (
        ("choice_set_id", choice_set_id), ("choice_id", choice_id),
        ("intent_digest", intent_digest),
    ):
        _require(
            isinstance(value, str) and bool(value.strip()), f"invalid_{label}",
        )
    _require(
        choice_set_id == session["legal_choice_set"]["id"], "stale_proposal",
    )
    session["proposal"] = {
        "choice_set_id": choice_set_id,
        "choice_id": choice_id,
        "intent_digest": intent_digest,
    }
    session["state"] = "proposal_ready"
    return updated


def transition(
    control: Mapping[str, Any], *,
    session_id: str,
    to_state: str,
    receipt_ref: str | None = None,
) -> dict[str, Any]:
    """Move the active session along the frozen lifecycle table."""

    updated = _copy_control(control)
    session = _require_active(updated, session_id)
    _require(to_state in SESSION_STATES, "invalid_session_state")
    _require(
        to_state in ALLOWED_TRANSITIONS[str(session["state"])],
        "invalid_session_transition",
        f"{session['state']} -> {to_state}",
    )
    session["state"] = to_state
    if receipt_ref is not None:
        session["receipt_ref"] = str(receipt_ref)
    return updated


def cancel_session(
    control: Mapping[str, Any], *, session_id: str,
) -> dict[str, Any]:
    """Cancel an active session; it becomes terminal with no receipt."""

    updated = _copy_control(control)
    session = _require_active(updated, session_id)
    if session["parent_session_id"] is not None:
        _require(isinstance(session.get("proposal"), (Mapping, type(None))), "invalid_session")
    session["state"] = "cancelled"
    session["proposal"] = None
    _archive_session(updated, session)
    updated["active_session"] = None
    return updated


def _require_active(updated: dict[str, Any], session_id: str) -> dict[str, Any]:
    session = updated.get("active_session")
    _require(isinstance(session, dict), "session_not_found")
    assert isinstance(session, dict)
    _require(session.get("session_id") == session_id, "session_not_found")
    _require(str(session.get("state")) in ACTIVE_STATES, "session_not_active")
    return session


# ---------------------------------------------------------------------------
# Intent fences, idempotency and atomic commit
# ---------------------------------------------------------------------------


def _fingerprint(request: Mapping[str, Any]) -> dict[str, Any]:
    rebuilt = request.get("legal_choice_set")
    rebuilt = rebuilt if isinstance(rebuilt, Mapping) else {}
    return {
        "choice_set_id": str(rebuilt.get("id") or ""),
        "choice_set_digest": str(rebuilt.get("digest") or ""),
        "choice_id": str(request.get("choice_id") or ""),
        "intent_digest": str(request.get("intent_digest") or ""),
    }


def _check_fences(
    updated: dict[str, Any], session: dict[str, Any], request: Mapping[str, Any],
) -> None:
    for key in ("run_id", "config_fingerprint"):
        _require(
            isinstance(request.get(key), str) and bool(request[key]),
            f"missing_{key}",
        )
    _require(request["run_id"] == session["run_id"], "run_changed")
    _require(
        request["config_fingerprint"] == session["config_fingerprint"],
        "config_changed",
    )
    _require(
        isinstance(request.get("combat_revision"), int)
        and not isinstance(request.get("combat_revision"), bool),
        "invalid_combat_revision",
    )
    _require(
        int(request["combat_revision"]) == int(session["combat_revision"]),
        "stale_revision",
    )
    _require(
        isinstance(request.get("controller_epoch"), int)
        and not isinstance(request.get("controller_epoch"), bool),
        "invalid_controller_epoch",
    )
    _require(
        int(request["controller_epoch"]) == int(session["controller_epoch"])
        == int(updated["controller_epoch"]),
        "stale_epoch",
    )
    rebuilt = request.get("legal_choice_set")
    if not isinstance(rebuilt, Mapping):
        raise DecisionContractError("stale_choice_set")
    _require(
        rebuilt.get("id") == session["legal_choice_set"]["id"]
        and rebuilt.get("digest") == session["legal_choice_set"]["digest"]
        and rebuilt.get("count") == session["legal_choice_set"]["count"],
        "stale_choice_set",
    )
    choice_id = request.get("choice_id")
    _require(
        isinstance(choice_id, str) and bool(choice_id.strip()), "invalid_choice_id",
    )
    proposal = session.get("proposal")
    if session["controller_mode"] in AI_MODES and isinstance(proposal, Mapping):
        _require(
            choice_id == proposal["choice_id"]
            and str(request.get("intent_digest") or "") == proposal["intent_digest"],
            "stale_proposal",
        )
    elif isinstance(proposal, Mapping) and session["state"] == "proposal_ready":
        # A human may modify a proposal, but it must still be a legal choice:
        # the caller rebuilds/validates the choice set and passes its digest.
        _require(
            str(rebuilt.get("id") or "") == str(proposal["choice_set_id"]),
            "stale_proposal",
        )


def submit_decision(
    control: Mapping[str, Any], *, session_id: str, request: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Fence one submission and move the session to ``committing``.

    Returns ``(updated_control, outcome)``.  A repeated ``idempotency_key``
    with the same payload returns ``outcome["replayed"] = True`` and the
    recorded receipt without opening a second commit; the same key with a
    different payload raises ``idempotency_conflict``.
    """

    updated = _copy_control(control)
    _require(isinstance(request, Mapping), "invalid_decision_request")
    idempotency_key = request.get("idempotency_key")
    _require(
        isinstance(idempotency_key, str) and bool(idempotency_key.strip()),
        "missing_idempotency_key",
    )
    digest = _fingerprint(request)
    ledger = updated["idempotency"]
    if idempotency_key in ledger:
        record = ledger[idempotency_key]
        _require(
            isinstance(record, Mapping) and record.get("fingerprint") == digest,
            "idempotency_conflict",
        )
        return updated, {
            "replayed": True,
            "session_id": str(record.get("session_id") or session_id),
            "receipt_ref": record.get("receipt_ref"),
        }
    session = _require_active(updated, session_id)
    _require(
        session["state"] in {"waiting_human", "proposal_ready",
                             "waiting_human_after_failure", "planning"},
        "invalid_session_state",
    )
    _check_fences(updated, session, request)
    session["state"] = "committing"
    session["chosen_choice_id"] = digest["choice_id"]
    session["intent_digest"] = digest["intent_digest"]
    return updated, {
        "replayed": False,
        "session_id": session_id,
        "idempotency_key": idempotency_key,
        "fingerprint": digest,
    }


def commit_transition(
    control: Mapping[str, Any], *,
    session_id: str,
    idempotency_key: str,
    receipt_ref: str,
    next_session: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Atomically close the committing session and open the next one.

    One call, one control record: applying the event batch, closing the old
    session, creating the next session and referencing the receipt cannot be
    observed half-done (03.2).  If the caller fails to save, the previous
    record is still untouched because the input is never mutated.
    """

    updated = _copy_control(control)
    session = _require_active(updated, session_id)
    _require(session["state"] == "committing", "session_not_committing")
    _require(
        isinstance(receipt_ref, str) and bool(receipt_ref.strip()),
        "invalid_receipt_ref",
    )
    _require(
        isinstance(idempotency_key, str) and bool(idempotency_key.strip()),
        "missing_idempotency_key",
    )
    fingerprint = {
        "choice_set_id": session["legal_choice_set"]["id"],
        "choice_set_digest": session["legal_choice_set"]["digest"],
        "choice_id": str(session.get("chosen_choice_id") or ""),
        "intent_digest": str(session.get("intent_digest") or ""),
    }
    ledger = dict(updated["idempotency"])
    existing = ledger.get(idempotency_key)
    if isinstance(existing, Mapping):
        _require(existing.get("fingerprint") == fingerprint, "idempotency_conflict")
        _require(existing.get("receipt_ref") == receipt_ref, "idempotency_conflict")
    else:
        ledger[idempotency_key] = {
            "fingerprint": fingerprint,
            "receipt_ref": receipt_ref,
            "session_id": session_id,
        }
        while len(ledger) > MAX_IDEMPOTENCY_RECORDS:
            oldest = next(iter(ledger))
            ledger.pop(oldest)
        updated["idempotency"] = ledger

    session["state"] = "closed"
    session["receipt_ref"] = receipt_ref
    session["proposal"] = None
    _archive_session(updated, session)
    updated["active_session"] = None

    if next_session is not None:
        _require(isinstance(next_session, Mapping), "invalid_next_session")
        # Reuse the same validation/opening rules as open_session so the
        # closed-and-next transition is exactly as strict as a fresh session.
        reopened_control, reopened = open_session(
            updated,
            session_id=str(next_session.get("session_id") or ""),
            actor_ref=str(next_session.get("actor_ref") or ""),
            decision_ref=str(next_session.get("decision_ref") or ""),
            combat_revision=int(next_session.get("combat_revision", -1)),
            run_id=str(next_session.get("run_id") or ""),
            config_fingerprint=str(next_session.get("config_fingerprint") or ""),
            legal_choice_set=next_session.get("legal_choice_set"),  # type: ignore[arg-type]
            fallback_policy=next_session.get("fallback_policy"),  # type: ignore[arg-type]
            parent_session_id=next_session.get("parent_session_id"),  # type: ignore[arg-type]
            mode=next_session.get("controller_mode"),  # type: ignore[arg-type]
        )
        updated = reopened_control
        assert updated["active_session"] is not None
        assert reopened["session_id"] == next_session.get("session_id")
    return updated


# ---------------------------------------------------------------------------
# Crash recovery and derived-candidate re-validation
# ---------------------------------------------------------------------------


def recover_after_restore(
    control: Mapping[str, Any], *,
    run_id: str,
    config_fingerprint: str,
    combat_revision: int,
    rebuilt_choice_set: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Re-validate the active session against rebuilt (derived) candidates.

    After a restart or a stale revision the proposal is only valid if the
    legal choice set can be rebuilt deterministically and still matches the
    recorded digest/count, the run/config/revision still line up and the
    proposal still points into that set.  Otherwise the proposal is dropped and
    the session falls back to a safe wait -- a stored ``choice_id`` is never
    executed without re-validation (03.1).
    """

    updated = _copy_control(control)
    report: dict[str, Any] = {
        "status": "ok", "reason": "", "proposal_valid": False, "session_id": None,
    }
    session = updated.get("active_session")
    if not isinstance(session, dict):
        report["status"] = "idle"
        return updated, report
    report["session_id"] = session.get("session_id")
    reasons: list[str] = []
    if session["run_id"] != run_id:
        reasons.append("run_changed")
    if session["config_fingerprint"] != config_fingerprint:
        reasons.append("config_changed")
    if int(session["combat_revision"]) != int(combat_revision):
        reasons.append("stale_revision")
    rebuilt: dict[str, Any] | None = None
    if rebuilt_choice_set is None:
        reasons.append("choice_set_unavailable")
    else:
        try:
            rebuilt = _validate_choice_set(rebuilt_choice_set)
        except DecisionContractError:
            reasons.append("choice_set_unavailable")
        else:
            if (
                rebuilt["id"] != session["legal_choice_set"]["id"]
                or rebuilt["digest"] != session["legal_choice_set"]["digest"]
                or rebuilt["count"] != session["legal_choice_set"]["count"]
            ):
                reasons.append("choice_set_changed")
    proposal = session.get("proposal")
    if isinstance(proposal, Mapping):
        if (
            not reasons and rebuilt is not None
            and proposal.get("choice_set_id") == rebuilt["id"]
            and int(rebuilt["count"]) > 0
        ):
            report["proposal_valid"] = True
        elif not reasons:
            reasons.append("proposal_not_rebuildable")
    if reasons:
        session["proposal"] = None
        if session["state"] in {"proposal_ready", "planning", "open",
                                "waiting_human_after_failure"}:
            session["state"] = "waiting_human_after_failure"
        report["status"] = "invalidated"
        report["reason"] = reasons[0]
    return updated, report


# ---------------------------------------------------------------------------
# Projections (read-only views for the client)
# ---------------------------------------------------------------------------


def project_can_control(
    control: Mapping[str, Any], *, viewer_is_authorized: bool,
) -> dict[str, Any]:
    """Server-side ``can_control`` projection for the active decision point.

    ``is_gm`` alone is not action authority: the caller decides whether the
    viewer is the authorised controller for this actor; this projection only
    reports it together with the public session envelope.
    """

    validate_control_state(control)
    session = control.get("active_session")
    if not isinstance(session, Mapping):
        return {
            "can_control": False,
            "session_id": None,
            "actor_ref": None,
            "controller_epoch": int(control["controller_epoch"]),
            "controller_mode": None,
            "legal_choice_set_id": None,
            "state": None,
        }
    awaiting_human = session.get("state") in {
        "waiting_human", "proposal_ready", "waiting_human_after_failure",
    }
    return {
        "can_control": bool(viewer_is_authorized) and awaiting_human,
        "session_id": str(session["session_id"]),
        "actor_ref": str(session["actor_ref"]),
        "controller_epoch": int(session["controller_epoch"]),
        "controller_mode": str(session["controller_mode"]),
        "legal_choice_set_id": str(session["legal_choice_set"]["id"]),
        "state": str(session["state"]),
    }


def session_projection(
    control: Mapping[str, Any], *, viewer_is_authorized: bool,
) -> dict[str, Any]:
    """Public session summary; never includes derived candidates or contexts."""

    summary = project_can_control(
        control, viewer_is_authorized=viewer_is_authorized,
    )
    session = control.get("active_session")
    if isinstance(session, Mapping):
        proposal = session.get("proposal")
        summary["decision_ref"] = str(session["decision_ref"])
        summary["combat_revision"] = int(session["combat_revision"])
        summary["choice_count"] = int(session["legal_choice_set"]["count"])
        summary["fallback_policy"] = session.get("fallback_policy")
        summary["proposal_choice_id"] = (
            str(proposal["choice_id"]) if isinstance(proposal, Mapping) else None
        )
    return summary


# ---------------------------------------------------------------------------
# Routing envelope (R0-R3) -- thresholds are supplied, never hardcoded here
# ---------------------------------------------------------------------------


def routing_envelope(
    *,
    decision_ref: str,
    tier: str,
    eligible_tiers: list[str] | tuple[str, ...],
    max_tier_allowed: str,
    demand_facts: Mapping[str, Any],
    exit_semantics: Mapping[str, str] | None = None,
    threshold_ref: str = "",
    fallback_ref: str | None = None,
) -> dict[str, Any]:
    """Build and validate an R0-R3 routing envelope (A02 §3).

    This function performs no routing and calls no model: it only checks that
    the envelope is well formed.  Thresholds live behind ``threshold_ref`` and
    are not decided in the contract freeze.
    """

    defaults = {
        "on_over_cap": "human_wait",
        "on_budget_exhausted": "human_wait",
        "on_timeout": "human_wait",
        "on_no_progress": "human_wait",
        "on_illegal_choice": "human_wait",
        "on_stale_session": "drop_and_replan",
    }
    exits = {**defaults, **dict(exit_semantics or {})}
    allowed_exits = {
        "human_wait", "fallback", "reject", "abort_close", "drop_and_replan",
    }
    _require(isinstance(decision_ref, str) and bool(decision_ref.strip()), "invalid_decision_ref")
    _require(tier in DECISION_TIERS, "invalid_decision_tier")
    _require(max_tier_allowed in DECISION_TIERS, "invalid_decision_tier")
    _require(
        isinstance(demand_facts, Mapping), "invalid_demand_facts",
    )
    tiers = tuple(eligible_tiers)
    _require(
        bool(tiers) and all(item in DECISION_TIERS for item in tiers),
        "invalid_decision_tier",
    )
    for key, value in exits.items():
        _require(value in allowed_exits, "invalid_exit_semantics", key)
    if tier not in tiers:
        raise DecisionContractError("tier_not_eligible", tier)
    if DECISION_TIERS.index(tier) > DECISION_TIERS.index(max_tier_allowed):
        raise DecisionContractError("tier_over_automation_cap", tier)
    if fallback_ref is not None:
        _require(
            isinstance(fallback_ref, str) and bool(fallback_ref.strip()),
            "invalid_fallback_ref",
        )
    return {
        "envelope_version": 1,
        "decision_ref": decision_ref,
        "tier": tier,
        "eligible_tiers": list(tiers),
        "max_tier_allowed": max_tier_allowed,
        "demand_facts": dict(demand_facts),
        "exit_semantics": exits,
        "threshold_ref": str(threshold_ref or ""),
        "fallback_ref": fallback_ref,
    }


def routing_exit(envelope: Mapping[str, Any], symptom: str) -> str:
    """Return the declared exit for a symptom (never guesses a fallback)."""

    exits = envelope.get("exit_semantics")
    _require(isinstance(exits, Mapping), "invalid_routing_envelope")
    code = f"on_{symptom}"
    assert isinstance(exits, Mapping)
    _require(code in exits, "unknown_routing_symptom")
    return str(exits[code])
