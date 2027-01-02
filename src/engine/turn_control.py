"""Generic turn-level human waiting and control projection (language-neutral).

This module knows nothing about specific rulesets, actor-id prefixes, turn-order
structures, resource budgets or models. It owns one optional slot inside the
instance's persisted ``modules`` container, materialised **only** by an explicit
configuration call. Pure reads (projection, fence checks, ladder guards) never
mutate the instance; mutating helpers only write the slot they own.

The canonical control record itself is the A05 contract from
``src.engine.decision_control``; this module stores that record per encounter
scope alongside its ``run_id`` and ``config_fingerprint`` binding.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from copy import deepcopy
from typing import Any
from uuid import uuid4

from src.engine import decision_control as dc

MODULE_KEY = "decision_turn_control"
MODULE_SCHEMA = 1
TIMELINE_SCHEMA_VERSION = 1
_TIMELINE_KEY = "timeline"


def _modules_of(target: Any) -> Any:
    return target.get("modules") if isinstance(target, Mapping) else getattr(target, "modules", None)


def read_timeline_id(instance: Any) -> str | None:
    """Pure read of the persisted recovery timeline identity (D18)."""

    modules = _modules_of(instance)
    if not isinstance(modules, Mapping):
        return None
    slot = modules.get(MODULE_KEY)
    if slot is None or not isinstance(slot, Mapping):
        return None
    tl = slot.get(_TIMELINE_KEY)
    if tl is None:
        return None
    _require(
        isinstance(tl, Mapping)
        and not isinstance(tl.get("timeline_schema_version"), bool)
        and tl.get("timeline_schema_version") == TIMELINE_SCHEMA_VERSION,
        "unsupported_schema_version",
    )
    return _validate_non_empty(tl.get("timeline_id"), "invalid_timeline_id")


def ensure_timeline_id(instance: Any) -> str:
    """Materialise the timeline block on first explicit control write."""

    existing = read_timeline_id(instance)
    if existing is not None:
        return existing
    modules = _modules_of(instance)
    _require(isinstance(modules, dict), "invalid_control_state")
    slot = _slot(instance) or {"schema_version": MODULE_SCHEMA, "scopes": {}}
    timeline_id = f"tl_{uuid4().hex}"
    slot[_TIMELINE_KEY] = {
        "timeline_schema_version": TIMELINE_SCHEMA_VERSION,
        "timeline_id": timeline_id,
    }
    modules[MODULE_KEY] = slot
    return timeline_id


def rotate_timeline_id(target: Any) -> str:
    """Start a new D18 recovery lineage on explicit rollback/import/copy only.

    Closes active sessions from the old lineage, clears temporary overrides and
    advances ``controller_epoch`` so late old-epoch proposals never replay.
    Persistent modes and non-active configuration are kept.
    """

    modules = _modules_of(target)
    _require(isinstance(modules, dict), "invalid_control_state")
    slot = _slot(target) or {"schema_version": MODULE_SCHEMA, "scopes": {}}
    new_id = f"tl_{uuid4().hex}"
    slot[_TIMELINE_KEY] = {
        "timeline_schema_version": TIMELINE_SCHEMA_VERSION,
        "timeline_id": new_id,
    }
    scopes_raw = slot.get("scopes")
    scopes = deepcopy(dict(scopes_raw)) if isinstance(scopes_raw, Mapping) else {}
    for scope_id, raw_entry in list(scopes.items()):
        if not isinstance(raw_entry, Mapping):
            continue
        entry = deepcopy(dict(raw_entry))
        control = entry.get("control")
        if isinstance(control, Mapping):
            updated = deepcopy(dict(control))
            for _ in range(64):
                active = updated.get("active_session")
                if not isinstance(active, Mapping):
                    break
                updated = dc.cancel_session(updated, session_id=str(active["session_id"]))
            updated["controller_epoch"] = int(updated.get("controller_epoch") or 1) + 1
            updated["decision_overrides"] = {}
            dc.validate_control_state(updated)
            entry["control"] = updated
        scopes[scope_id] = entry
    slot["scopes"] = scopes
    modules[MODULE_KEY] = slot
    return new_id


def _require(condition: bool, code: str, message: str = "") -> None:
    if not condition:
        raise dc.DecisionContractError(code, message)


def _validate_non_empty(value: Any, code: str) -> str:
    _require(isinstance(value, str) and bool(value.strip()), code)
    return str(value)


def _slot(instance: Any) -> dict[str, Any] | None:
    modules = _modules_of(instance)
    if not isinstance(modules, Mapping):
        return None
    slot = modules.get(MODULE_KEY)
    if slot is None:
        return None
    _require(
        isinstance(slot, Mapping)
        and not isinstance(slot.get("schema_version"), bool)
        and slot.get("schema_version") == MODULE_SCHEMA,
        "unsupported_schema_version",
    )
    scopes = slot.get("scopes")
    _require(isinstance(scopes, Mapping), "invalid_control_state")
    return dict(slot)


def read_entry(instance: Any, scope_id: str) -> dict[str, Any] | None:
    """Pure read of one scope's stored entry (control + run/config binding)."""

    slot = _slot(instance)
    if slot is None or not scope_id:
        return None
    raw = slot["scopes"].get(scope_id)
    if raw is None:
        return None
    _require(isinstance(raw, Mapping), "invalid_control_state")
    entry = deepcopy(dict(raw))
    _validate_non_empty(entry.get("run_id"), "invalid_run_id")
    _validate_non_empty(entry.get("config_fingerprint"), "invalid_config_fingerprint")
    dc.validate_control_state(entry.get("control"))
    return entry


def read_control(instance: Any, scope_id: str) -> dict[str, Any] | None:
    entry = read_entry(instance, scope_id)
    return deepcopy(entry["control"]) if entry is not None else None


def _write_entry(instance: Any, scope_id: str, entry: Mapping[str, Any]) -> None:
    modules = getattr(instance, "modules", None)
    _require(isinstance(modules, dict), "invalid_control_state")
    assert isinstance(modules, dict)
    existing = _slot(instance)
    slot: dict[str, Any] = deepcopy(existing) if existing is not None else {
        "schema_version": MODULE_SCHEMA,
        "scopes": {},
    }
    scopes: dict[str, Any] = deepcopy(dict(slot.get("scopes") or {}))
    scopes[str(scope_id)] = deepcopy(dict(entry))
    slot["scopes"] = scopes
    modules[MODULE_KEY] = slot


def _base_entry(scope_id: str, run_id: str, config_fingerprint: str) -> dict[str, Any]:
    return {
        "run_id": _validate_non_empty(run_id, "invalid_run_id"),
        "config_fingerprint": _validate_non_empty(
            config_fingerprint, "invalid_config_fingerprint",
        ),
        "control": dc.new_control_state(encounter_id=scope_id),
    }


def configure_actor_mode(
    instance: Any, *,
    scope_id: str,
    actor_ref: str,
    mode: str,
    run_id: str,
    config_fingerprint: str = "default",
) -> dict[str, Any]:
    """Explicitly persist a mode override for one actor in one encounter scope."""

    scope = _validate_non_empty(scope_id, "invalid_scope_id")
    actor = _validate_non_empty(actor_ref, "invalid_actor_ref")
    entry = read_entry(instance, scope) or _base_entry(
        scope, run_id, config_fingerprint,
    )
    entry["run_id"] = _validate_non_empty(run_id, "invalid_run_id")
    entry["config_fingerprint"] = _validate_non_empty(
        config_fingerprint, "invalid_config_fingerprint",
    )
    entry["control"] = dc.set_actor_mode(
        entry["control"], actor_ref=actor, mode=mode,
    )
    _write_entry(instance, scope, entry)
    return deepcopy(entry["control"])


def set_default_mode(
    instance: Any, *,
    scope_id: str,
    mode: str,
    run_id: str,
    config_fingerprint: str = "default",
) -> dict[str, Any]:
    """Explicitly persist the encounter default mode (caller checks domain)."""

    scope = _validate_non_empty(scope_id, "invalid_scope_id")
    entry = read_entry(instance, scope) or _base_entry(
        scope, run_id, config_fingerprint,
    )
    control = deepcopy(entry["control"])
    control["default_mode"] = mode
    dc.validate_control_state(control)
    entry["run_id"] = _validate_non_empty(run_id, "invalid_run_id")
    entry["config_fingerprint"] = _validate_non_empty(
        config_fingerprint, "invalid_config_fingerprint",
    )
    entry["control"] = control
    _write_entry(instance, scope, entry)
    return deepcopy(control)


def takeover_actor(
    instance: Any, *,
    scope_id: str,
    actor_ref: str,
    mode: str = "human",
) -> dict[str, Any]:
    """Decision-point takeover of an already-configured scope (bumps epoch)."""

    scope = _validate_non_empty(scope_id, "invalid_scope_id")
    entry = read_entry(instance, scope)
    _require(entry is not None, "control_not_configured")
    assert entry is not None
    control: dict[str, Any] = deepcopy(entry["control"])
    overrides = dict(control.get("decision_overrides") or {})
    active = control.get("active_session")
    protected = entry.get("synced_actor_ref")
    if not isinstance(protected, str) or not protected:
        protected = (
            str(active.get("actor_ref") or "")
            if isinstance(active, Mapping) else ""
        )
    chain_actors = {
        str(row.get("actor_ref"))
        for row in (
            ([active] if isinstance(active, Mapping) else [])
            + [
                row for row in (control.get("suspended_sessions") or [])
                if isinstance(row, Mapping)
            ]
        )
    }
    # Protect the current actor's live temporary override from eviction by
    # unrelated future pre-arrangements; dc.takeover would otherwise evict the
    # oldest key first when no decision chain is open.
    if actor_ref not in overrides and len(overrides) >= dc.MAX_DECISION_OVERRIDES:
        evictable = next(
            (
                key for key in overrides
                if key != protected and key not in chain_actors
            ),
            None,
        )
        _require(evictable is not None, "decision_override_limit")
        working = dict(overrides)
        working.pop(evictable)
        control["decision_overrides"] = working
    entry["control"] = dc.takeover(
        control, actor_ref=actor_ref, mode=mode,
    )
    _write_entry(instance, scope, entry)
    return deepcopy(entry["control"])


def write_control(
    instance: Any, *, scope_id: str, control: Mapping[str, Any],
) -> bool:
    """Persist an already-validated control record into an existing entry."""

    scope = _validate_non_empty(scope_id, "invalid_scope_id")
    entry = read_entry(instance, scope)
    if entry is None:
        return False
    dc.validate_control_state(control)
    updated_control = deepcopy(dict(control))
    if updated_control == entry["control"]:
        return False
    entry["control"] = updated_control
    _write_entry(instance, scope, entry)
    return True


def restore_persistent_mode(
    instance: Any, *,
    scope_id: str,
    actor_ref: str,
    mode: str,
) -> dict[str, Any]:
    """Set a persistent actor mode without dropping a temporary hold on others.

    Keeps the entry's existing run/config binding and clears any temporary
    override for the same actor so the persistent choice takes effect at once.
    """

    scope = _validate_non_empty(scope_id, "invalid_scope_id")
    actor = _validate_non_empty(actor_ref, "invalid_actor_ref")
    entry = read_entry(instance, scope)
    _require(entry is not None, "control_not_configured")
    assert entry is not None
    control = dc.set_actor_mode(entry["control"], actor_ref=actor, mode=mode)
    remaining = dict(control.get("decision_overrides") or {})
    remaining.pop(actor, None)
    control["decision_overrides"] = remaining
    dc.validate_control_state(control)
    entry["control"] = control
    _write_entry(instance, scope, entry)
    return deepcopy(control)


def _choice_summary(value: Mapping[str, Any]) -> dict[str, Any]:
    _require(isinstance(value, Mapping), "invalid_legal_choice_set")
    summary = {
        "id": _validate_non_empty(value.get("id"), "invalid_legal_choice_set"),
        "digest": _validate_non_empty(value.get("digest"), "invalid_legal_choice_set"),
        "count": value.get("count"),
    }
    _require(
        isinstance(summary["count"], int)
        and not isinstance(summary["count"], bool)
        and summary["count"] >= 0,
        "invalid_legal_choice_set",
    )
    return summary


def _cancel_preserving_overrides(
    control: dict[str, Any], overrides: Mapping[str, Any],
) -> dict[str, Any]:
    """Close the root session without dropping surviving temporary overrides."""

    active = control.get("active_session")
    if not isinstance(active, Mapping):
        return control
    updated = dc.cancel_session(control, session_id=str(active["session_id"]))
    updated["decision_overrides"] = dict(overrides)
    return updated


def _apply_session_fields(
    control: dict[str, Any], session_fields: Mapping[str, Any] | None,
) -> None:
    """Merge ruleset-owned extension fields onto the active session.

    The generic layer carries these fields without interpreting them;
    a ``None`` value clears the key.  They are applied before a lazy
    ``legal_choice_set`` factory runs so a stored choice set is always
    derived from the same session state that will be persisted.
    """

    if session_fields is None:
        return
    session = control.get("active_session")
    if not isinstance(session, dict):
        return
    for key, value in session_fields.items():
        if value is None:
            session.pop(str(key), None)
        else:
            session[str(key)] = deepcopy(value)


def sync_waiting_session(
    instance: Any, *,
    scope_id: str,
    current_actor_ref: str,
    stable_normal_point: bool,
    managed_actor: bool,
    combat_revision: int,
    legal_choice_set: Mapping[str, Any] | Callable[[], Mapping[str, Any]],
    decision_ref: str = "actor_turn",
    receipt_ref: str | None = None,
    retain_override_actors: Collection[str] | None = None,
    session_fields: Mapping[str, Any] | None = None,
) -> None:
    """Reconcile the persisted waiting session with the current decision point.

    No-op when the scope was never explicitly configured. The caller supplies
    the ruleset facts (stable point flag, actor ownership flag, revision and
    derived choice-set summary); this function never mutates during pure reads.
    A ``committing`` active session is closed through ``dc.commit_transition``
    with the applied batch's ``receipt_ref`` before opening/reusing the next
    waiting session. ``legal_choice_set`` may be a lazy factory so candidate
    rebuilds run against the already-committed active session fences.
    """

    entry = read_entry(instance, scope_id)
    if entry is None:
        return
    timeline_id = ensure_timeline_id(instance)
    _require(
        isinstance(combat_revision, int)
        and not isinstance(combat_revision, bool)
        and combat_revision >= 0,
        "invalid_combat_revision",
    )
    run_id = entry["run_id"]
    fingerprint = entry["config_fingerprint"]
    control = deepcopy(entry["control"])
    active = control.get("active_session")

    # Scope a temporary decision override to the actor's decision point.  A
    # pre-arranged override for a future actor stays until that actor acts;
    # the departing actor's override is dropped on handoff (and all are dropped
    # when there is no current actor).  dc.cancel_session clears root-chain
    # overrides as a side effect, so keep the surviving set explicit below.
    prev_actor = entry.get("synced_actor_ref")
    if not isinstance(prev_actor, str) or not prev_actor:
        prev_actor = (
            str(active.get("actor_ref") or "")
            if isinstance(active, Mapping) else current_actor_ref
        )
    overrides = dict(control.get("decision_overrides") or {})
    if prev_actor and prev_actor != current_actor_ref:
        overrides.pop(prev_actor, None)
    if not current_actor_ref:
        overrides.clear()
    if retain_override_actors is not None:
        for key in list(overrides):
            if key != current_actor_ref and key not in retain_override_actors:
                overrides.pop(key, None)
    control["decision_overrides"] = dict(overrides)

    # Atomic settlement of a staged decision commit: commit_transition closes
    # the committing session with the applied receipt and clears root-chain
    # temporary overrides, so restore the surviving overrides right after.
    if (
        isinstance(active, Mapping)
        and active.get("state") == "committing"
        and receipt_ref
    ):
        control = dc.commit_transition(
            control,
            session_id=str(active["session_id"]),
            idempotency_key=str(active.get("idempotency_key") or ""),
            receipt_ref=str(receipt_ref),
            run_id=str(active.get("run_id") or run_id),
            config_fingerprint=str(active.get("config_fingerprint") or fingerprint),
            combat_revision=int(active["combat_revision"]),
        )
        control["decision_overrides"] = dict(overrides)

    want_session = (
        bool(stable_normal_point)
        and bool(managed_actor)
        and dc.effective_mode(control, current_actor_ref) == "human"
    )
    active = control.get("active_session")

    if not want_session and active is not None:
        keep_for_window = (
            not stable_normal_point
            and active.get("actor_ref") == current_actor_ref
            and active.get("state") in dc.ACTIVE_STATES
        )
        if not keep_for_window:
            control = _cancel_preserving_overrides(control, overrides)

    control["decision_overrides"] = dict(overrides)
    dc.validate_control_state(control)

    if callable(legal_choice_set):
        if want_session:
            provisional = {
                "id": f"{scope_id}:provisional:{combat_revision}",
                "digest": "0" * 64,
                "count": 0,
            }
            active = control.get("active_session")
            reusable = (
                isinstance(active, Mapping)
                and active.get("state") in dc.AWAITING_HUMAN_STATES
                and active.get("actor_ref") == current_actor_ref
                and active.get("controller_mode") == "human"
                and active.get("controller_epoch") == control["controller_epoch"]
                and active.get("run_id") == run_id
                and active.get("config_fingerprint") == fingerprint
            )
            if reusable and isinstance(control.get("active_session"), dict):
                session = control["active_session"]
                session["combat_revision"] = int(combat_revision)
                session["legal_choice_set"] = provisional
                session["timeline_id"] = timeline_id
            else:
                control = _cancel_preserving_overrides(control, overrides)
                control, _ = dc.open_session(
                    control,
                    session_id=f"turn_{uuid4().hex}",
                    actor_ref=current_actor_ref,
                    decision_ref=decision_ref,
                    combat_revision=int(combat_revision),
                    run_id=run_id,
                    config_fingerprint=fingerprint,
                    legal_choice_set=provisional,
                    mode="human",
                )
            control["decision_overrides"] = dict(overrides)
            if isinstance(control.get("active_session"), dict):
                control["active_session"]["timeline_id"] = timeline_id
            _apply_session_fields(control, session_fields)
            dc.validate_control_state(control)
            entry["control"] = control
            entry["synced_actor_ref"] = current_actor_ref
            _write_entry(instance, scope_id, entry)

            summary = _choice_summary(legal_choice_set())
            session = control["active_session"]
            session["legal_choice_set"] = summary
            dc.validate_control_state(control)
            entry["control"] = control
            _write_entry(instance, scope_id, entry)
        elif (
            control != entry["control"]
            or entry.get("synced_actor_ref") != current_actor_ref
        ):
            entry["control"] = control
            entry["synced_actor_ref"] = current_actor_ref
            _write_entry(instance, scope_id, entry)
        return

    summary = _choice_summary(legal_choice_set)
    if want_session:
        active = control.get("active_session")
        reusable = (
            isinstance(active, Mapping)
            and active.get("state") in dc.AWAITING_HUMAN_STATES
            and active.get("actor_ref") == current_actor_ref
            and active.get("controller_mode") == "human"
            and active.get("controller_epoch") == control["controller_epoch"]
            and active.get("run_id") == run_id
            and active.get("config_fingerprint") == fingerprint
        )
        if reusable and isinstance(control.get("active_session"), dict):
            session = control["active_session"]
            session["combat_revision"] = int(combat_revision)
            session["legal_choice_set"] = summary
            session["timeline_id"] = timeline_id
        else:
            control = _cancel_preserving_overrides(control, overrides)
            control, _ = dc.open_session(
                control,
                session_id=f"turn_{uuid4().hex}",
                actor_ref=current_actor_ref,
                decision_ref=decision_ref,
                combat_revision=int(combat_revision),
                run_id=run_id,
                config_fingerprint=fingerprint,
                legal_choice_set=summary,
                mode="human",
            )
        control["decision_overrides"] = dict(overrides)
        if isinstance(control.get("active_session"), dict):
            control["active_session"]["timeline_id"] = timeline_id
        _apply_session_fields(control, session_fields)
        dc.validate_control_state(control)

    if (
        control != entry["control"]
        or entry.get("synced_actor_ref") != current_actor_ref
    ):
        entry["control"] = control
        entry["synced_actor_ref"] = current_actor_ref
        _write_entry(instance, scope_id, entry)


def controlled_actor_context(
    instance: Any, *,
    scope_id: str,
    current_actor_ref: str,
    combat_revision: int,
    stable_normal_point: bool,
    managed_actor: bool,
    viewer_is_authorized: bool,
    outcome_receipt: Any = None,
) -> dict[str, Any]:
    """Server-authoritative ControlledActorContext projection (pure read).

    ``can_control`` is true only when the viewer is explicitly authorised, the
    current point is a stable normal decision point for an encounter-managed
    actor in ``human`` mode, and a matching active session exists at the current
    combat revision and controller epoch. ``is_gm`` alone is never authority.
    """

    try:
        entry = read_entry(instance, scope_id)
        timeline_id = read_timeline_id(instance)
    except dc.DecisionContractError:
        # Stored control state failed contract validation: project a safe
        # unavailable state instead of leaking a raw contract exception.
        return {
            "actor_ref": None,
            "decision_session_id": None,
            "combat_revision": int(combat_revision),
            "controller_epoch": None,
            "controller_mode": None,
            "control_source": None,
            "can_control": False,
            "outcome_receipt": outcome_receipt if viewer_is_authorized is True else None,
            "session_state": None,
            "legal_choice_set_id": None,
            "timeline_id": None,
        }
    epoch = int(entry["control"]["controller_epoch"]) if entry is not None else None
    if viewer_is_authorized is not True:
        return {
            "actor_ref": None,
            "decision_session_id": None,
            "combat_revision": int(combat_revision),
            "controller_epoch": epoch,
            "controller_mode": None,
            "control_source": None,
            "can_control": False,
            "outcome_receipt": None,
            "session_state": None,
            "legal_choice_set_id": None,
            "timeline_id": None,
        }
    if entry is None:
        return {
            "actor_ref": None,
            "decision_session_id": None,
            "combat_revision": int(combat_revision),
            "controller_epoch": None,
            "controller_mode": "rules_auto",
            "control_source": "rules_auto",
            "can_control": False,
            "outcome_receipt": outcome_receipt,
            "session_state": None,
            "legal_choice_set_id": None,
            "timeline_id": timeline_id,
        }
    control = entry["control"]
    active = control.get("active_session")
    is_mapping = isinstance(active, Mapping)
    mode = (
        dc.effective_mode(control, current_actor_ref)
        if managed_actor else "rules_auto"
    )
    can = bool(
        stable_normal_point
        and managed_actor
        and is_mapping
        and mode == "human"
        and active.get("state") in dc.AWAITING_HUMAN_STATES
        and active.get("controller_mode") == "human"
        and active.get("actor_ref") == current_actor_ref
        and active.get("combat_revision") == int(combat_revision)
        and active.get("controller_epoch") == int(control["controller_epoch"])
        and active.get("run_id") == entry["run_id"]
        and active.get("config_fingerprint") == entry["config_fingerprint"]
    )
    choice_set = active.get("legal_choice_set") if is_mapping else None
    return {
        "actor_ref": str(active["actor_ref"]) if is_mapping else None,
        "decision_session_id": str(active["session_id"]) if is_mapping else None,
        "combat_revision": int(combat_revision),
        "controller_epoch": epoch,
        "controller_mode": str(active["controller_mode"]) if is_mapping else mode,
        "control_source": "human_gm" if can else "rules_auto",
        "can_control": can,
        "outcome_receipt": outcome_receipt,
        "session_state": str(active["state"]) if is_mapping else None,
        "legal_choice_set_id": (
            str(choice_set["id"]) if isinstance(choice_set, Mapping) else None
        ),
        "timeline_id": timeline_id,
    }


def assert_session_fences(
    entry: Mapping[str, Any] | None, *,
    actor_id: str,
    current_actor_id: str,
    session_id: Any,
    combat_revision: Any,
    controller_epoch: Any,
    current_revision: int,
) -> None:
    """Verify session identity, actor match and freshness fences or raise."""

    _require(actor_id == current_actor_id, "actor_mismatch")
    _validate_non_empty(session_id, "session_required")
    control = entry.get("control") if isinstance(entry, Mapping) else None
    active = control.get("active_session") if isinstance(control, Mapping) else None
    _require(
        isinstance(active, Mapping)
        and (
            active.get("state") in dc.AWAITING_HUMAN_STATES
            or active.get("state") == "committing"
        ),
        "no_active_session",
    )
    assert isinstance(active, Mapping) and isinstance(control, Mapping)
    _require(str(session_id) == active.get("session_id"), "session_mismatch")
    _require(
        isinstance(combat_revision, int) and not isinstance(combat_revision, bool),
        "invalid_combat_revision",
    )
    _require(
        int(combat_revision) == int(active["combat_revision"])
        and int(combat_revision) == int(current_revision),
        "stale_revision",
    )
    _require(
        isinstance(controller_epoch, int) and not isinstance(controller_epoch, bool),
        "invalid_controller_epoch",
    )
    _require(
        int(controller_epoch) == int(active["controller_epoch"])
        and int(controller_epoch) == int(control["controller_epoch"]),
        "stale_epoch",
    )
