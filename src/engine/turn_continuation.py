"""Language-neutral plan continuation evaluation after a settled segment (B03).

Pure and model-free. Given completed segment records, an unexecuted remainder of
conditional steps and the latest outcome receipt, decide whether the current
plan remains valid, needs remaining-only re-evaluation, has completed, or must
be handed to a human/window owner. Completed segments are never re-run and
never appear inside ``remaining_steps``. Nothing here is persisted.

Execution contract for consumers:
- Only ``plan_status == "valid"`` permits continuing the incoming plan's own
  ``remaining_steps`` without re-planning (zero callback calls).
- ``complete`` and ``handoff_human`` always return ``remaining_steps == []``;
  the incoming steps are retained only under ``unexecuted_plan_snapshot`` for
  audit and must never be used as an execution queue.
- ``replan_remaining`` returns only candidate steps that are neither completed
  nor currently illegal (per ``step_issue``). It never means "execute the old
  plan unchanged". Even when no callback is supplied, or the callback returns
  ``None``, illegal and completed entries are stripped from ``remaining_steps``.
- Callers must not put already-executed steps into ``remaining_steps``;
  ``completed_segments`` is audit context plus an exclusion reference set.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from typing import Any

PLAN_VALID = "valid"
PLAN_REPLAN = "replan_remaining"
PLAN_COMPLETE = "complete"
PLAN_HANDOFF = "handoff_human"

_PLAN_STATUSES = frozenset({PLAN_VALID, PLAN_REPLAN, PLAN_COMPLETE, PLAN_HANDOFF})
_IDENTITY_KEYS = ("step_id", "receipt_ref", "segment_ref", "intent_id")
_STEP_IDENTITY_KEYS = ("step_id", "sequence_id", "attack_id")


def _collect_targets(row: Mapping[str, Any], keys: Sequence[str]) -> frozenset[str]:
    out: set[str] = set()
    for key in keys:
        val = row.get(key)
        if isinstance(val, Sequence) and not isinstance(val, (str, bytes, bytearray)):
            for item in val:
                if item is not None and str(item):
                    out.add(str(item))
        elif val is not None and str(val):
            out.add(str(val))
    return frozenset(out)


def _step_is_completed(
    step: Mapping[str, Any], completed: Sequence[Mapping[str, Any]],
) -> bool:
    """Identify an already-completed step by identity or mechanism signature.

    Identity keys (``step_id`` / ``receipt_ref`` / ``segment_ref`` / ``intent_id``)
    match one-to-one. Mechanism signature matches ``type`` against the completed
    segment's ``intent_type`` only when target sets overlap or one side carries
    no explicit target (so a future same-type step aimed at a *different* target
    is not wrongly discarded).
    """

    step_targets = _collect_targets(step, ("target_ids", "target_id"))
    step_type = str(step.get("type") or "")
    for seg in completed:
        for key in _IDENTITY_KEYS:
            s_val = step.get(key)
            c_val = seg.get(key)
            if (
                s_val is not None and c_val is not None
                and str(s_val) and str(s_val) == str(c_val)
            ):
                return True
        seg_type = str(seg.get("intent_type") or seg.get("type") or "")
        if not (step_type and seg_type and step_type == seg_type):
            continue
        # L2-2: an explicit step identity never falls back to the coarse
        # (type, target-set) mechanism signature.  Same target but a different
        # attack_id / step_id is a different attack step and must survive.
        if _step_identity_conflict(step, seg):
            continue
        c_targets = _collect_targets(seg, ("target_ids", "targets", "target_id"))
        if not c_targets or not step_targets or (step_targets & c_targets):
            return True
    return False


def _step_identity_conflict(
    step: Mapping[str, Any], seg: Mapping[str, Any],
) -> bool:
    for key in _STEP_IDENTITY_KEYS:
        s_val = step.get(key)
        c_val = seg.get(key)
        s_set = s_val is not None and bool(str(s_val))
        c_set = c_val is not None and bool(str(c_val))
        if s_set and c_set and str(s_val) != str(c_val):
            return True
        # A step that declares its own step_id/attack_id can only be matched by
        # a segment carrying that same identity, never by signature overlap.
        if key in {"step_id", "attack_id"} and s_set and not c_set:
            return True
    return False


def _step_has_issue(
    step_issue: Callable[[Mapping[str, Any]], str | None], step: Mapping[str, Any],
) -> bool:
    code = step_issue(step)
    return isinstance(code, str) and bool(code)


def _stop_plan(
    result: dict[str, Any], status: str, reasons: Sequence[str],
    incoming: Sequence[Mapping[str, Any]],
) -> None:
    result["plan_status"] = status
    result["invalidation_reasons"] = list(reasons)
    result["remaining_steps"] = []
    result["unexecuted_plan_snapshot"] = deepcopy(list(incoming))


def evaluate_plan_continuation(
    *,
    actor_ref: str,
    current_actor_ref: str,
    stable_normal_point: bool,
    open_window: bool,
    remaining_steps: Sequence[Mapping[str, Any]],
    completed_segments: Sequence[Mapping[str, Any]],
    receipt: Mapping[str, Any],
    step_issue: Callable[[Mapping[str, Any]], str | None],
    legal_choices: Sequence[Mapping[str, Any]],
    combat_revision: int,
    replan_callback: Callable[[dict[str, Any]], Any] | None = None,
    plan_turn_id: str | None = None,
    current_turn_id: str | None = None,
    plan_epoch: int | None = None,
    current_epoch: int | None = None,
    controller_mode: str | None = None,
    can_control: bool | None = None,
) -> dict[str, Any]:
    """Evaluate plan continuation without mutating any input.

    ``replan_callback`` is invoked at most once, and only when the status is
    ``replan_remaining``; it receives only the unexecuted remaining steps (plus
    references to completed segments for audit, never as work to redo).

    Anchor checks (each runs only when the caller supplies the current anchor):
    - ``current_turn_id``: ``plan_turn_id`` must be present and equal it; a
      missing anchor returns ``handoff_human`` (``plan_turn_unbound``) and a
      mismatched one returns ``complete`` (``turn_id_mismatch``).
    - ``current_epoch`` / ``plan_epoch``: explicit mismatch returns
      ``handoff_human`` (``controller_epoch_changed``).
    - ``controller_mode``: any mode other than ``"human"`` returns
      ``handoff_human`` (``control_mode_changed``).
    - ``can_control``: explicit ``False`` returns ``handoff_human``
      (``control_session_not_ready``).
    None of these stale-anchor exits invokes ``replan_callback``.
    """

    remaining_list = [dict(step) for step in remaining_steps]
    completed_list = [deepcopy(dict(seg)) for seg in completed_segments]

    result: dict[str, Any] = {
        "plan_status": PLAN_VALID,
        "invalidation_reasons": [],
        "replan_performed": False,
        "remaining_steps": deepcopy(remaining_list),
        "unexecuted_plan_snapshot": [],
        "completed_segments": completed_list,
        "combat_revision": int(combat_revision),
    }

    if open_window or not stable_normal_point:
        _stop_plan(
            result, PLAN_HANDOFF,
            ["decision_window_open"] if open_window else ["decision_point_unstable"],
            remaining_list,
        )
        return result

    if str(actor_ref) != str(current_actor_ref):
        _stop_plan(result, PLAN_COMPLETE, ["turn_actor_changed"], remaining_list)
        return result

    if controller_mode is not None and controller_mode != "human":
        _stop_plan(
            result, PLAN_HANDOFF, ["control_mode_changed"], remaining_list,
        )
        return result

    if can_control is False:
        _stop_plan(
            result, PLAN_HANDOFF, ["control_session_not_ready"], remaining_list,
        )
        return result

    if current_turn_id is not None:
        if not plan_turn_id:
            _stop_plan(result, PLAN_HANDOFF, ["plan_turn_unbound"], remaining_list)
            return result
        if str(plan_turn_id) != str(current_turn_id):
            _stop_plan(result, PLAN_COMPLETE, ["turn_id_mismatch"], remaining_list)
            return result

    if (
        current_epoch is not None and plan_epoch is not None
        and int(plan_epoch) != int(current_epoch)
    ):
        _stop_plan(
            result, PLAN_HANDOFF, ["controller_epoch_changed"], remaining_list,
        )
        return result

    if not remaining_list:
        _stop_plan(result, PLAN_COMPLETE, [], remaining_list)
        return result

    issues: set[str] = set()
    for step in remaining_list:
        code = step_issue(step)
        if isinstance(code, str) and code:
            issues.add(code)

    if not issues:
        return result

    reasons = sorted(issues)
    result["plan_status"] = PLAN_REPLAN
    result["invalidation_reasons"] = reasons
    result["unexecuted_plan_snapshot"] = deepcopy(remaining_list)

    source_list: Sequence[Mapping[str, Any]] = remaining_list
    if replan_callback is not None:
        callback_payload = {
            "completed_segments": deepcopy(completed_list),
            "last_receipt_ref": receipt.get("receipt_ref"),
            "receipt": deepcopy(dict(receipt)),
            "remaining_steps": deepcopy(remaining_list),
            "invalidation_reasons": list(reasons),
            "legal_choices": deepcopy([dict(c) for c in legal_choices]),
            "current_actor_ref": str(current_actor_ref),
            "combat_revision": int(combat_revision),
        }
        replacement = replan_callback(callback_payload)
        result["replan_performed"] = True
        if replacement is not None:
            if not isinstance(replacement, Sequence) or isinstance(
                replacement, (str, bytes, bytearray)
            ):
                raise ValueError("invalid_replan_remaining_steps")
            replacement_list = list(replacement)
            if not all(isinstance(item, Mapping) for item in replacement_list):
                raise ValueError("invalid_replan_remaining_steps")
            source_list = [dict(item) for item in replacement_list]

    result["remaining_steps"] = [
        deepcopy(dict(step)) for step in source_list
        if not _step_is_completed(step, completed_list)
        and not _step_has_issue(step_issue, step)
    ]
    return result


def valid_plan_statuses() -> frozenset[str]:
    """Public status vocabulary for contract consumers."""

    return _PLAN_STATUSES
