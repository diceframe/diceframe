"""Generic decision-control contract: sessions, fences, atomic transitions.

Frozen by card A05 (see docs/internal/combat-decision-control-plane, not shipped).
This module is language-neutral: it knows nothing about table-turn order,
action budgets, per-class resources, conditions or actor-id prefixes.  All
state is plain JSON-serialisable data so the canonical control record can be
persisted next to the existing ruleset runtime state.

Ownership boundary (A02 §2):

* canonical, persisted: the control record returned by ``new_control_state``
  (encounter default mode, per-actor persistent overrides, per-decision
  temporary takeovers, controller epoch, the active ``DecisionSession``, any
  suspended committing parent sessions, a bounded list of closed session
  references and a bounded idempotency ledger);
* derived, rebuildable: legal choice sets, context bundles and proposals.  The
  session stores only digests/ids for them, never the candidate list itself
  (V20: canonical must not grow with every decision);
* audit: written by the service layer to a separate record; not stored here.

Every mutator is a pure function returning a new control record (deep copies
of the touched parts) so a caller can stage a whole transition and publish it
atomically; a rejected call raises :class:`DecisionContractError` with a
stable snake_case code and never mutates its input.

Epoch model: ``controller_epoch`` is an encounter-wide fence.  Any takeover
bumps it, voids in-flight proposals/commits of the active session and syncs
the session epoch, so an old AI response can never be settled after a human
takes over (03.3).  An ``actor_ref`` takeover writes a *decision-point*
override (``decision_overrides``) which is cleared when the root decision-point
chain closes or is cancelled; it never rewrites the persistent
``actor_overrides`` config (02.2).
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
AWAITING_HUMAN_STATES = frozenset({
    "waiting_human", "proposal_ready", "waiting_human_after_failure",
})
TERMINAL_STATES = frozenset({"closed", "cancelled"})

#: Allowed non-submit transitions.  ``committing`` is only reachable through
#: ``submit_decision`` (fences + idempotency); ``closed`` only through
#: ``commit_transition``; ``cancelled`` only through ``cancel_session``.
ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    "open": frozenset({
        "waiting_human", "planning", "waiting_human_after_failure",
    }),
    "waiting_human": frozenset({
        "planning", "proposal_ready", "waiting_human_after_failure",
    }),
    "planning": frozenset({
        "waiting_human", "proposal_ready", "waiting_human_after_failure",
    }),
    "proposal_ready": frozenset({
        "waiting_human", "planning", "waiting_human_after_failure",
    }),
    # Aborting an unsettled submission (e.g. explicit fallback to a human).
    "committing": frozenset({"waiting_human", "planning"}),
    "waiting_human_after_failure": frozenset({
        "waiting_human", "planning", "proposal_ready",
    }),
    "closed": frozenset(),
    "cancelled": frozenset(),
}

#: States ``transition()`` may never target: each has a dedicated transition.
RESERVED_TARGET_STATES = frozenset({"committing", "closed", "cancelled"})

DECISION_TIERS: tuple[str, ...] = ("R0", "R1", "R2", "R3")

#: Extension fields a normal intent may carry to bind it to a decision session.
INTENT_SESSION_FIELDS: tuple[str, ...] = (
    "session_id", "combat_revision", "controller_epoch", "idempotency_key",
)

#: Canonical bounds (V20: canonical never grows unbounded per decision).
MAX_RECENT_SESSIONS = 8
MAX_IDEMPOTENCY_RECORDS = 32
MAX_SUSPENDED_SESSIONS = 4
MAX_DECISION_OVERRIDES = MAX_SUSPENDED_SESSIONS + 1
# Idempotency window: the last MAX_IDEMPOTENCY_RECORDS (32) keys. Beyond that
# window, session_id uniqueness (checked against the live active/suspended
# sessions and the last MAX_RECENT_SESSIONS closed sessions) plus
# run/config/revision/epoch/choice fences still prevent double-settling a
# live or recently closed session.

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
    """Validate and return the *canonical summary* (no candidates stored)."""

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


def _choice_members(raw: Mapping[str, Any]) -> dict[str, str] | None:
    """Extract derived choice membership ``{choice_id: intent_digest}``.

    Only an explicit ``choice_id -> non-empty intent_digest`` mapping is
    accepted.  Bare id lists are refused (``None``) so a caller cannot bind a
    valid ``choice_id`` to an arbitrary or stale ``intent_digest`` (S7/N3).
    Never stored in canonical; used only at submit/restore re-verification.
    """

    choices = raw.get("choices")
    if not isinstance(choices, Mapping):
        return None
    members: dict[str, str] = {}
    for choice_id, digest in choices.items():
        if not isinstance(choice_id, str) or not choice_id.strip():
            return None
        if not isinstance(digest, str) or not digest.strip():
            return None
        members[choice_id] = digest
    return members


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
        "decision_overrides": {},
        "controller_epoch": 1,
        "active_session": None,
        "suspended_sessions": [],
        "recent_sessions": [],
        "idempotency": {},
    }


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
    if session.get("state") == "committing":
        for key in ("idempotency_key", "chosen_choice_id", "intent_digest"):
            _require(
                isinstance(session.get(key), str) and bool(session.get(key)),
                "invalid_session", f"committing requires {key}",
            )


def _iter_session_ids(control: Mapping[str, Any]) -> set[str]:
    ids: set[str] = set()
    active = control.get("active_session")
    if isinstance(active, Mapping):
        ids.add(str(active.get("session_id") or ""))
    for key in ("suspended_sessions", "recent_sessions"):
        for row in control.get(key) or ():
            if isinstance(row, Mapping):
                ids.add(str(row.get("session_id") or ""))
    return ids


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
    for key in ("actor_overrides", "decision_overrides"):
        overrides = control.get(key)
        _require(isinstance(overrides, Mapping), "invalid_control_state", key)
        assert isinstance(overrides, Mapping)
        if key == "decision_overrides":
            _require(
                len(overrides) <= MAX_DECISION_OVERRIDES,
                "invalid_control_state", "decision_overrides exceeds bound",
            )
        for actor_ref, mode in overrides.items():
            _require(
                isinstance(actor_ref, str) and bool(actor_ref.strip()),
                "invalid_control_state", f"{key} key",
            )
            _validate_mode(mode)
    epoch = control.get("controller_epoch")
    _require(
        isinstance(epoch, int) and not isinstance(epoch, bool) and epoch >= 1,
        "invalid_control_state", "controller_epoch",
    )
    seen: set[str] = set()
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
        seen.add(str(active.get("session_id")))
    suspended = control.get("suspended_sessions")
    _require(isinstance(suspended, list), "invalid_control_state", "suspended_sessions")
    assert isinstance(suspended, list)
    _require(
        len(suspended) <= MAX_SUSPENDED_SESSIONS,
        "invalid_control_state", "suspended_sessions exceeds bound",
    )
    if not suspended:
        _require(
            active is None or active.get("parent_session_id") is None,
            "invalid_control_state", "root session cannot have a parent",
        )
    for index, row in enumerate(suspended):
        _validate_session(row)
        _require(
            str(row.get("state")) in ACTIVE_STATES,
            "invalid_control_state", "suspended session must be active",
        )
        _require(
            int(row.get("controller_epoch", 0)) == int(epoch),
            "stale_epoch_in_state",
        )
        expected_parent = (
            str(suspended[index - 1]["session_id"]) if index > 0 else None
        )
        _require(
            row.get("parent_session_id") == expected_parent,
            "invalid_control_state", "suspended parent chain mismatch",
        )
        session_id = str(row.get("session_id"))
        _require(session_id not in seen, "invalid_control_state", "duplicate session id")
        seen.add(session_id)
    if suspended:
        _require(
            isinstance(active, Mapping),
            "invalid_control_state", "suspended sessions require an active session",
        )
        assert isinstance(active, Mapping)
        _require(
            active.get("parent_session_id") == str(suspended[-1]["session_id"]),
            "invalid_control_state", "active session parent mismatch",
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
        session_id = str(row.get("session_id"))
        _require(session_id not in seen, "invalid_control_state", "duplicate session id")
        seen.add(session_id)
    idempotency = control.get("idempotency")
    _require(isinstance(idempotency, Mapping), "invalid_control_state", "idempotency")
    _require(
        len(idempotency) <= MAX_IDEMPOTENCY_RECORDS,
        "invalid_control_state", "idempotency ledger exceeds bound",
    )


# ---------------------------------------------------------------------------
# Mode resolution, persistent config and decision-point takeover
# ---------------------------------------------------------------------------


def effective_mode(control: Mapping[str, Any], actor_ref: str) -> str:
    """Most specific configured mode: decision takeover > actor > default.

    The generic layer never inspects actor-id prefixes: callers only ask about
    actors their ruleset declares as encounter-controlled; player-seat controls
    stay owned by the host's seat policy and are not overridden here (D1/02.2).
    """

    validate_control_state(control)
    decision = control.get("decision_overrides") or {}
    if actor_ref in decision:
        return str(decision[actor_ref])
    overrides = control.get("actor_overrides") or {}
    if actor_ref in overrides:
        return str(overrides[actor_ref])
    return str(control["default_mode"])


def set_actor_mode(
    control: Mapping[str, Any], *, actor_ref: str, mode: str,
) -> dict[str, Any]:
    """Configure a persistent actor override (does not bump the epoch)."""

    updated = _copy_control(control)
    _require(isinstance(actor_ref, str) and bool(actor_ref.strip()), "invalid_actor_ref")
    updated["actor_overrides"][actor_ref] = _validate_mode(mode)
    return updated


def takeover(
    control: Mapping[str, Any], *, actor_ref: str, mode: str = "human",
) -> dict[str, Any]:
    """Temporary decision-point takeover by the authorised controller.

    Bumps the encounter-wide ``controller_epoch``, which voids any in-flight
    proposal/commit of the active session (old AI responses can never settle
    after this point), records a *temporary* decision-point override for the
    actor (cleared when the session closes; ``actor_overrides`` is untouched),
    and returns the active session to a waiting state for the new controller.
    ``decision_overrides`` is cleared when the root decision-point chain closes
    or is cancelled.
    """

    updated = _copy_control(control)
    _require(isinstance(actor_ref, str) and bool(actor_ref.strip()), "invalid_actor_ref")
    new_mode = _validate_mode(mode)
    overrides = updated["decision_overrides"]
    if actor_ref not in overrides and len(overrides) >= MAX_DECISION_OVERRIDES:
        # Make room by evicting non-chain entries first: a takeover for a live
        # decision-chain actor must never be blocked by stale unrelated keys.
        chain_actors = {
            str(row.get("actor_ref"))
            for row in (
                ([updated["active_session"]] if isinstance(updated.get("active_session"), Mapping) else [])
                + [r for r in (updated.get("suspended_sessions") or []) if isinstance(r, Mapping)]
            )
        }
        evictable = next((k for k in overrides if k not in chain_actors), None)
        _require(evictable is not None, "decision_override_limit")
        assert evictable is not None
        overrides.pop(evictable)
    updated["controller_epoch"] = int(updated["controller_epoch"]) + 1
    new_epoch = int(updated["controller_epoch"])
    overrides[actor_ref] = new_mode

    active = updated.get("active_session")
    if isinstance(active, dict):
        _sync_session_to_epoch(
            updated, active, new_epoch, taken_actor=actor_ref, new_mode=new_mode,
        )
    for parent in updated.get("suspended_sessions") or []:
        if isinstance(parent, dict):
            _sync_session_to_epoch(
                updated, parent, new_epoch, taken_actor=actor_ref, new_mode=new_mode,
            )
    return updated


def _sync_session_to_epoch(
    updated: dict[str, Any], session: dict[str, Any], new_epoch: int, *,
    taken_actor: str, new_mode: str,
) -> None:
    """Sync a session to a bumped epoch, voiding stale proposals/commits.

    Any epoch bump voids in-flight work for *every* session in the encounter
    (conservative fence): a proposal fenced to the old epoch must not survive
    and an unsettled commit must be re-submitted under the new epoch.
    """

    was_committing = session.get("state") == "committing"
    session["proposal"] = None
    session["controller_epoch"] = new_epoch
    if was_committing:
        _void_pending_commit(updated, session)
        if str(session.get("actor_ref")) == taken_actor:
            session["controller_mode"] = new_mode
        session["state"] = (
            "waiting_human"
            if str(session.get("controller_mode")) in {"human", "ai_assist"}
            else "planning"
        )
        return
    if str(session.get("actor_ref")) == taken_actor:
        session["controller_mode"] = new_mode
        if new_mode in {"human", "ai_assist"} and session["state"] in {
            "planning", "proposal_ready", "open", "waiting_human_after_failure",
        }:
            session["state"] = "waiting_human"
        elif new_mode in AI_MODES and session["state"] in {"open", "waiting_human"}:
            session["state"] = "planning"
    elif session["state"] == "proposal_ready":
        # Proposal fenced to the old epoch is gone; still a human decision point.
        session["state"] = "waiting_human"


# ---------------------------------------------------------------------------
# Session lifecycle
# ---------------------------------------------------------------------------


def _initial_state(mode: str) -> str:
    return "waiting_human" if mode == "human" else "planning"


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


def _void_pending_commit(updated: dict[str, Any], session: dict[str, Any]) -> None:
    """Drop a voided unsettled commit and its pending idempotency entry."""

    key = session.get("idempotency_key")
    if isinstance(key, str) and key:
        ledger = dict(updated.get("idempotency") or {})
        record = ledger.get(key)
        if isinstance(record, Mapping) and record.get("receipt_ref") is None:
            ledger.pop(key, None)
            updated["idempotency"] = ledger
    session["chosen_choice_id"] = None
    session["intent_digest"] = None
    session["idempotency_key"] = None


def _build_session(
    updated: dict[str, Any], *,
    session_id: str,
    actor_ref: str,
    decision_ref: str,
    combat_revision: int,
    run_id: str,
    config_fingerprint: str,
    legal_choice_set: Mapping[str, Any],
    fallback_policy: str | None,
    parent_session_id: str | None,
    mode: str,
) -> dict[str, Any]:
    return {
        "session_id": session_id,
        "parent_session_id": parent_session_id,
        "actor_ref": actor_ref,
        "decision_ref": decision_ref,
        "combat_revision": int(combat_revision),
        "controller_epoch": int(updated["controller_epoch"]),
        "controller_mode": mode,
        "run_id": run_id,
        "config_fingerprint": config_fingerprint,
        "legal_choice_set": _validate_choice_set(legal_choice_set),
        "fallback_policy": fallback_policy,
        "proposal": None,
        "state": _initial_state(mode),
        "chosen_choice_id": None,
        "intent_digest": None,
        "idempotency_key": None,
        "receipt_ref": None,
    }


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
    fallback_available: bool = False,
    parent_session_id: str | None = None,
    mode: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Open the next atomic decision-point session.

    Returns ``(updated_control, session)``.  An active session may only be
    replaced by a child window of a *committing* parent (the parent is
    suspended, never lost).  ``ai_assist``/``ai_auto`` are refused when the
    legal choice set is empty; ``fallback_policy="rules_auto"`` is refused
    when the ruleset does not provide a deterministic fallback policy.
    """

    updated = _copy_control(control)
    validate_control_state(updated)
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
    # ``controller_mode="rules_auto"`` runs the host's deterministic policy
    # directly (no AI failure involved); ``fallback_policy="rules_auto"`` is an
    # AI-failure fallback and therefore requires DecisionFallbackPolicy (N2).
    if fallback_policy == "rules_auto":
        _require(fallback_available is True, "fallback_policy_unavailable")
    _require(
        parent_session_id is None
        or (isinstance(parent_session_id, str) and bool(parent_session_id.strip())),
        "invalid_parent_session",
    )
    _require(session_id not in _iter_session_ids(updated), "session_id_reused")
    active = updated.get("active_session")
    suspended = list(updated.get("suspended_sessions") or [])
    if active is not None:
        is_parent_child = (
            parent_session_id == active.get("session_id")
            and active.get("state") == "committing"
        )
        _require(is_parent_child, "session_already_open")
        _require(
            len(suspended) < MAX_SUSPENDED_SESSIONS,
            "suspended_session_limit",
        )
        suspended.append(deepcopy(active))
    elif parent_session_id is not None:
        raise DecisionContractError("parent_session_missing", "no committing parent")
    if resolved_mode in AI_MODES:
        _require(choice_set["count"] > 0, "no_legal_choices_for_ai")

    session = _build_session(
        updated,
        session_id=session_id,
        actor_ref=actor_ref,
        decision_ref=decision_ref,
        combat_revision=combat_revision,
        run_id=run_id,
        config_fingerprint=config_fingerprint,
        legal_choice_set=legal_choice_set,
        fallback_policy=fallback_policy,
        parent_session_id=parent_session_id,
        mode=resolved_mode,
    )
    updated["suspended_sessions"] = suspended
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
    _require(choice_set_id == session["legal_choice_set"]["id"], "stale_proposal")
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
    """Move the active session along the frozen (non-submit) lifecycle table.

    ``committing``/``closed``/``cancelled`` are reserved targets with dedicated
    transitions (``submit_decision`` / ``commit_transition`` /
    ``cancel_session``) and are always rejected here.
    """

    updated = _copy_control(control)
    session = _require_active(updated, session_id)
    _require(to_state in SESSION_STATES, "invalid_session_state")
    _require(
        to_state not in RESERVED_TARGET_STATES,
        "invalid_session_transition",
        f"{session['state']} -> {to_state} is reserved",
    )
    _require(
        to_state in ALLOWED_TRANSITIONS[str(session["state"])],
        "invalid_session_transition",
        f"{session['state']} -> {to_state}",
    )
    previous = str(session["state"])
    session["state"] = to_state
    if previous == "committing":
        # Aborting an unsettled submission voids its key and ledger hold too.
        _void_pending_commit(updated, session)
    if receipt_ref is not None:
        session["receipt_ref"] = str(receipt_ref)
    return updated


def _restore_suspended_parent(
    updated: dict[str, Any], parent_session_id: str | None,
) -> bool:
    """Pop one suspended parent and make it the active committing session."""

    if not parent_session_id:
        return False
    suspended = list(updated.get("suspended_sessions") or [])
    for index in range(len(suspended) - 1, -1, -1):
        if suspended[index].get("session_id") == parent_session_id:
            parent = suspended.pop(index)
            updated["suspended_sessions"] = suspended
            updated["active_session"] = parent
            return True
    return False


def cancel_session(
    control: Mapping[str, Any], *, session_id: str,
) -> dict[str, Any]:
    """Cancel an active session; a suspended parent (if any) resumes."""

    updated = _copy_control(control)
    session = _require_active(updated, session_id)
    session["state"] = "cancelled"
    session["proposal"] = None
    _void_pending_commit(updated, session)
    _archive_session(updated, session)
    updated["active_session"] = None
    _restore_suspended_parent(updated, session.get("parent_session_id"))
    if updated.get("active_session") is None:
        # The whole decision-point chain ended: temporary takeovers never
        # leak into a later, unrelated decision point (N4).
        updated["decision_overrides"] = {}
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


def _fingerprint(session_id: str, request: Mapping[str, Any]) -> dict[str, Any]:
    rebuilt = request.get("legal_choice_set")
    rebuilt = rebuilt if isinstance(rebuilt, Mapping) else {}
    return {
        "session_id": str(session_id),
        "run_id": str(request.get("run_id") or ""),
        "config_fingerprint": str(request.get("config_fingerprint") or ""),
        "combat_revision": request.get("combat_revision"),
        "controller_epoch": request.get("controller_epoch"),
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
        isinstance(rebuilt.get("id"), str)
        and isinstance(rebuilt.get("digest"), str)
        and isinstance(rebuilt.get("count"), int)
        and not isinstance(rebuilt.get("count"), bool)
        and rebuilt.get("id") == session["legal_choice_set"]["id"]
        and rebuilt.get("digest") == session["legal_choice_set"]["digest"]
        and rebuilt.get("count") == session["legal_choice_set"]["count"],
        "stale_choice_set",
    )
    choice_id = request.get("choice_id")
    _require(
        isinstance(choice_id, str) and bool(choice_id.strip()), "invalid_choice_id",
    )
    members = _choice_members(rebuilt)
    _require(
        members is not None, "choice_membership_unverified",
        "rebuilt legal_choice_set must list its choices",
    )
    assert isinstance(choice_id, str) and members is not None
    _require(choice_id in members, "choice_not_in_set")
    raw_digest = request.get("intent_digest")
    _require(
        isinstance(raw_digest, str) and bool(raw_digest.strip()),
        "intent_digest_mismatch",
    )
    _require(raw_digest == members[choice_id], "intent_digest_mismatch")
    proposal = session.get("proposal")
    if session["controller_mode"] in AI_MODES and isinstance(proposal, Mapping):
        _require(
            choice_id == proposal["choice_id"]
            and raw_digest == proposal["intent_digest"],
            "stale_proposal",
        )


def _ledger_record(
    control: dict[str, Any], key: str, fingerprint: Mapping[str, Any],
) -> Mapping[str, Any] | None:
    ledger = control["idempotency"]
    record = ledger.get(key)
    if record is None:
        return None
    _require(isinstance(record, Mapping), "idempotency_record_corrupted")
    assert isinstance(record, Mapping)
    _require(record.get("fingerprint") == dict(fingerprint), "idempotency_conflict")
    return record


def _remember(
    updated: dict[str, Any], key: str, fingerprint: Mapping[str, Any],
    *, receipt_ref: str | None,
) -> None:
    ledger = dict(updated["idempotency"])
    existing = ledger.get(key)
    if isinstance(existing, Mapping) and existing.get("receipt_ref") is not None:
        _require(
            existing.get("receipt_ref") == receipt_ref,
            "idempotency_conflict",
        )
        return
    entry_data: dict[str, Any] = {
        "fingerprint": dict(fingerprint),
        "receipt_ref": receipt_ref,
        "session_id": fingerprint.get("session_id"),
    }
    if isinstance(existing, Mapping) and existing.get("timeline_id") is not None:
        entry_data["timeline_id"] = existing.get("timeline_id")
    ledger[key] = entry_data
    while len(ledger) > MAX_IDEMPOTENCY_RECORDS:
        oldest = next(iter(ledger))
        ledger.pop(oldest)
    updated["idempotency"] = ledger


def submit_decision(
    control: Mapping[str, Any], *, session_id: str, request: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Fence one submission and move the session to ``committing``.

    Returns ``(updated_control, outcome)``.  A repeated ``idempotency_key``
    with the exact same payload returns ``outcome["replayed"] = True`` with the
    recorded receipt (or a pending-commit acknowledgement while the session is
    still ``committing``); the same key with any different context (session,
    run, config, revision, epoch, choice set or choice) raises
    ``idempotency_conflict``.  A *different* key while the session is already
    committing raises ``session_committing``.
    """

    updated = _copy_control(control)
    _require(isinstance(request, Mapping), "invalid_decision_request")
    idempotency_key = request.get("idempotency_key")
    _require(
        isinstance(idempotency_key, str) and bool(idempotency_key.strip()),
        "missing_idempotency_key",
    )
    assert isinstance(idempotency_key, str)
    digest = _fingerprint(session_id, request)
    record = _ledger_record(updated, idempotency_key, digest)
    if record is not None and record.get("receipt_ref") is None:
        # Pending ledger holds are only replayable while the exact session is
        # still committing under this key; a stale hold is dropped (N5).
        active = updated.get("active_session")
        if not (
            isinstance(active, Mapping)
            and active.get("session_id") == session_id
            and active.get("state") == "committing"
            and active.get("idempotency_key") == idempotency_key
        ):
            ledger = dict(updated["idempotency"])
            ledger.pop(idempotency_key, None)
            updated["idempotency"] = ledger
            record = None
    if record is not None:
        return updated, {
            "replayed": True,
            "session_id": str(record.get("session_id") or session_id),
            "receipt_ref": record.get("receipt_ref"),
            "pending_commit": record.get("receipt_ref") is None,
        }
    session = _require_active(updated, session_id)
    _require(
        session["state"] != "committing", "session_committing",
    )
    _require(
        session["state"] in {"waiting_human", "proposal_ready",
                             "waiting_human_after_failure", "planning"},
        "invalid_session_state",
    )
    _check_fences(updated, session, request)
    session["state"] = "committing"
    session["chosen_choice_id"] = digest["choice_id"]
    session["intent_digest"] = digest["intent_digest"]
    session["idempotency_key"] = idempotency_key
    _remember(updated, idempotency_key, digest, receipt_ref=None)
    return updated, {
        "replayed": False,
        "pending_commit": True,
        "session_id": session_id,
        "idempotency_key": idempotency_key,
        "fingerprint": digest,
    }


def commit_transition(
    control: Mapping[str, Any], *,
    session_id: str,
    idempotency_key: str,
    receipt_ref: str,
    run_id: str,
    config_fingerprint: str,
    combat_revision: int,
    next_session: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Atomically close the committing session and open the next one.

    Re-fences at commit time (run/config/revision/epoch, the original
    submission's idempotency key and receipt), archives the closed session with
    its receipt reference, resumes a suspended parent when a child window
    closes, and opens ``next_session`` with the same strict rules as
    ``open_session``.  One call, one control record: the caller's input is
    never mutated, so a failed save keeps the previous record intact (03.2).
    """

    updated = _copy_control(control)
    _require(
        isinstance(idempotency_key, str) and bool(idempotency_key.strip()),
        "missing_idempotency_key",
    )
    _require(
        isinstance(receipt_ref, str) and bool(receipt_ref.strip()),
        "invalid_receipt_ref",
    )
    existing = updated["idempotency"].get(idempotency_key)
    if isinstance(existing, Mapping) and existing.get("receipt_ref") is not None:
        # Settled replay: idempotently return the unchanged record (no second
        # settlement, no reopen) only when every commit fence still matches.
        fp = existing.get("fingerprint")
        _require(
            isinstance(fp, Mapping)
            and existing.get("session_id") == session_id
            and fp.get("session_id") == session_id
            and fp.get("run_id") == run_id
            and fp.get("config_fingerprint") == config_fingerprint
            and isinstance(combat_revision, int)
            and not isinstance(combat_revision, bool)
            and fp.get("combat_revision") == combat_revision
            and existing.get("receipt_ref") == receipt_ref,
            "idempotency_conflict",
        )
        return updated
    session = _require_active(updated, session_id)
    _require(session["state"] == "committing", "session_not_committing")
    _require(
        session.get("idempotency_key") == idempotency_key,
        "idempotency_conflict",
    )
    _require(session["run_id"] == run_id, "run_changed")
    _require(session["config_fingerprint"] == config_fingerprint, "config_changed")
    _require(
        isinstance(combat_revision, int) and not isinstance(combat_revision, bool)
        and int(combat_revision) == int(session["combat_revision"]),
        "stale_revision",
    )
    _require(
        int(session["controller_epoch"]) == int(updated["controller_epoch"]),
        "stale_epoch",
    )
    _require(
        isinstance(receipt_ref, str) and bool(receipt_ref.strip()),
        "invalid_receipt_ref",
    )
    fingerprint = {
        "session_id": session_id,
        "run_id": session["run_id"],
        "config_fingerprint": session["config_fingerprint"],
        "combat_revision": session["combat_revision"],
        "controller_epoch": session["controller_epoch"],
        "choice_set_id": session["legal_choice_set"]["id"],
        "choice_set_digest": session["legal_choice_set"]["digest"],
        "choice_id": str(session.get("chosen_choice_id") or ""),
        "intent_digest": str(session.get("intent_digest") or ""),
    }
    _require(bool(fingerprint["choice_id"]), "invalid_session", "no chosen choice")
    record = _ledger_record(updated, idempotency_key, fingerprint)
    _require(record is not None, "idempotency_record_missing")
    assert isinstance(record, Mapping)
    _require(record.get("receipt_ref") is None, "idempotency_conflict")
    _remember(updated, idempotency_key, fingerprint, receipt_ref=receipt_ref)

    closed = deepcopy(session)
    closed["state"] = "closed"
    closed["receipt_ref"] = receipt_ref
    closed["proposal"] = None
    _archive_session(updated, closed)
    updated["active_session"] = None

    if closed.get("parent_session_id"):
        _require(next_session is None, "invalid_next_session")
        restored = _restore_suspended_parent(updated, closed.get("parent_session_id"))
        _require(restored, "parent_session_missing")
        return updated

    # Root decision-point chain closes here: temporary takeovers end with it.
    updated["decision_overrides"] = {}
    if next_session is not None:
        _require(isinstance(next_session, Mapping), "invalid_next_session")
        assert isinstance(next_session, Mapping)
        # Raw lookup (no pre-coercion): open_session enforces strict types.
        field: Any = next_session.get
        updated, _opened = open_session(
            updated,
            session_id=field("session_id"),
            actor_ref=field("actor_ref"),
            decision_ref=field("decision_ref"),
            combat_revision=field("combat_revision", -1),
            run_id=field("run_id"),
            config_fingerprint=field("config_fingerprint"),
            legal_choice_set=field("legal_choice_set"),
            fallback_policy=field("fallback_policy"),
            fallback_available=field("fallback_available") is True,
            parent_session_id=field("parent_session_id"),
            mode=field("controller_mode"),
        )
    return updated


# ---------------------------------------------------------------------------
# Plan failure exit and capability degradation
# ---------------------------------------------------------------------------


def on_plan_failure(
    control: Mapping[str, Any], *, session_id: str, fallback_available: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Apply the frozen failure exit for an AI plan decision point.

    With ``fallback_policy="rules_auto"`` and a ruleset that provides the
    deterministic fallback capability, the exit is ``deterministic_fallback``
    (the caller invokes the ``DecisionFallbackPolicy``).  Otherwise the
    proposal is dropped and the session waits for a human
    (``waiting_human_after_failure``) -- AI failure never dead-ends and never
    invents an automatic choice the ruleset cannot make.
    """

    updated = _copy_control(control)
    session = _require_active(updated, session_id)
    _require(
        session["state"] in {"planning", "proposal_ready", "waiting_human_after_failure"},
        "invalid_session_state",
    )
    policy = session.get("fallback_policy")
    if policy == "rules_auto" and fallback_available is True:
        session["proposal"] = None
        session["state"] = "planning"
        return updated, {"exit": "deterministic_fallback", "session_id": session_id}
    session["proposal"] = None
    session["state"] = "waiting_human_after_failure"
    reason = "fallback_unavailable" if policy == "rules_auto" else "no_fallback_policy"
    return updated, {
        "exit": "waiting_human", "session_id": session_id, "reason": reason,
    }


# ---------------------------------------------------------------------------
# Crash recovery and derived-candidate re-validation
# ---------------------------------------------------------------------------


def _revalidate_live_session(
    updated: dict[str, Any], session: dict[str, Any], *,
    run_id: str, config_fingerprint: str, combat_revision: int,
    rebuilt_choice_set: Mapping[str, Any] | None,
) -> dict[str, Any]:
    reasons: list[str] = []
    if session["run_id"] != run_id:
        reasons.append("run_changed")
    if session["config_fingerprint"] != config_fingerprint:
        reasons.append("config_changed")
    if int(session["combat_revision"]) != int(combat_revision):
        reasons.append("stale_revision")
    rebuilt: dict[str, Any] | None = None
    members: dict[str, str] | None = None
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
            members = _choice_members(rebuilt_choice_set)
    pending_choice: tuple[str, str] | None = None
    proposal = session.get("proposal")
    if isinstance(proposal, Mapping):
        pending_choice = (str(proposal.get("choice_id") or ""),
                          str(proposal.get("intent_digest") or ""))
    elif session.get("state") == "committing":
        pending_choice = (str(session.get("chosen_choice_id") or ""),
                          str(session.get("intent_digest") or ""))
    if not reasons and pending_choice is not None:
        choice_id, digest = pending_choice
        if members is None:
            reasons.append("choice_membership_unverified")
        elif choice_id not in members:
            reasons.append("choice_not_in_set")
        elif not digest or members[choice_id] != digest:
            reasons.append("intent_digest_mismatch")
    proposal_valid = not reasons and pending_choice is not None
    if reasons:
        session["proposal"] = None
        _void_pending_commit(updated, session)
        # Rebind the session context to the recovered world's run/config/
        # revision/epoch (and to the rebuilt choice-set summary when available)
        # so old-context requests can never pass _check_fences again, while an
        # honest fresh submission at the recovered revision can proceed (M1).
        session["run_id"] = run_id
        session["config_fingerprint"] = config_fingerprint
        session["combat_revision"] = int(combat_revision)
        session["controller_epoch"] = int(updated["controller_epoch"])
        if rebuilt is not None:
            session["legal_choice_set"] = dict(rebuilt)
        session["state"] = "waiting_human_after_failure"
    return {
        "session_id": str(session.get("session_id")),
        "status": "invalidated" if reasons else "ok",
        "reason": reasons[0] if reasons else "",
        "proposal_valid": proposal_valid,
    }


def recover_after_restore(
    control: Mapping[str, Any], *,
    run_id: str,
    config_fingerprint: str,
    combat_revision: int,
    rebuilt_choice_set: Mapping[str, Any] | None,
    rebuilt_choice_sets: Mapping[str, Mapping[str, Any] | None] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Re-validate every live session against rebuilt (derived) candidates.

    After a restart or a stale revision a proposal/commit is only valid if the
    legal choice set can be rebuilt deterministically, still matches the
    recorded digest/count, the run/config/revision still line up and the
    stored ``choice_id`` belongs to the rebuilt set with the same intent
    digest.  Otherwise the proposal/commit is voided and the session falls
    back to a safe wait -- a stored ``choice_id`` is never executed without
    re-validation (03.1).  An unsettled ``committing`` session whose fences
    fail becomes ``waiting_human_after_failure`` and can no longer be
    committed; it must be re-submitted under the recovered state.

    Suspended parent sessions are re-validated too (N1): pass their rebuilt
    sets in ``rebuilt_choice_sets`` keyed by ``session_id``.  Any suspended
    session without a rebuilt set is failed closed (invalidated), so a parent
    whose candidates were never verified can never settle an old choice after
    the child closes.  ``rebuilt_choice_set`` is the fallback for the active
    session when ``rebuilt_choice_sets`` has no entry for it.
    """

    updated = _copy_control(control)
    _require(
        isinstance(run_id, str) and bool(run_id.strip()),
        "invalid_run_id",
    )
    _require(
        isinstance(config_fingerprint, str) and bool(config_fingerprint.strip()),
        "invalid_config_fingerprint",
    )
    _require(
        isinstance(combat_revision, int) and not isinstance(combat_revision, bool)
        and combat_revision >= 0,
        "invalid_combat_revision",
    )
    _require(
        rebuilt_choice_sets is None or isinstance(rebuilt_choice_sets, Mapping),
        "invalid_rebuilt_choice_sets",
    )
    report: dict[str, Any] = {
        "status": "idle", "reason": "", "proposal_valid": False,
        "session_id": None, "sessions": [],
    }
    per_session: list[dict[str, Any]] = []
    active = updated.get("active_session")
    if isinstance(active, dict):
        active_set: Mapping[str, Any] | None = rebuilt_choice_set
        if rebuilt_choice_sets is not None and active["session_id"] in rebuilt_choice_sets:
            active_set = rebuilt_choice_sets[active["session_id"]]
        entry = _revalidate_live_session(
            updated, active,
            run_id=run_id, config_fingerprint=config_fingerprint,
            combat_revision=combat_revision, rebuilt_choice_set=active_set,
        )
        per_session.append(entry)
        report["session_id"] = active["session_id"]
        report["proposal_valid"] = bool(entry["proposal_valid"])
    for row in updated.get("suspended_sessions") or []:
        if not isinstance(row, dict):
            continue
        row_set = (
            rebuilt_choice_sets.get(row["session_id"])
            if isinstance(rebuilt_choice_sets, Mapping) else None
        )
        per_session.append(_revalidate_live_session(
            updated, row,
            run_id=run_id, config_fingerprint=config_fingerprint,
            combat_revision=combat_revision, rebuilt_choice_set=row_set,
        ))
    report["sessions"] = per_session
    invalidated = next(
        (item for item in per_session if item["status"] == "invalidated"), None,
    )
    if invalidated is not None:
        report["status"] = "invalidated"
        report["reason"] = str(invalidated["reason"])
    elif per_session:
        report["status"] = "ok"
    return updated, report


# ---------------------------------------------------------------------------
# Projections (read-only views for the client)
# ---------------------------------------------------------------------------


def _redacted_projection(control: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "can_control": False,
        "session_id": None,
        "actor_ref": None,
        "controller_epoch": int(control["controller_epoch"]),
        "controller_mode": None,
        "legal_choice_set_id": None,
        "state": None,
    }


def project_can_control(
    control: Mapping[str, Any], *, viewer_is_authorized: bool,
) -> dict[str, Any]:
    """Server-side ``can_control`` projection for the active decision point.

    ``is_gm`` alone is not action authority: the caller decides whether the
    viewer is the authorised controller for this actor; an unauthorised viewer
    receives a redacted envelope (no session id, actor, choice set or mode).
    """

    validate_control_state(control)
    if viewer_is_authorized is not True:
        return _redacted_projection(control)
    session = control.get("active_session")
    if not isinstance(session, Mapping):
        return _redacted_projection(control)
    awaiting_human = str(session.get("state")) in AWAITING_HUMAN_STATES
    return {
        "can_control": awaiting_human,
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
    """Public session summary; never includes derived candidates or contexts.

    Unauthorised viewers get the redacted envelope only: proposal choice id,
    actor and decision point stay hidden.
    """

    summary = project_can_control(
        control, viewer_is_authorized=viewer_is_authorized is True,
    )
    if viewer_is_authorized is not True:
        return summary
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
