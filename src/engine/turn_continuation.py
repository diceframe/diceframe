"""Language-neutral plan continuation evaluation after a settled segment (B03).

Pure and model-free. Given completed segment records, an unexecuted remainder of
conditional steps and the latest outcome receipt, decide whether the current
plan remains valid, needs remaining-only re-evaluation, has completed, or must
be handed to a human/window owner. Completed segments are never re-run and
never appear inside ``remaining_steps``. Nothing here is persisted.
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
) -> dict[str, Any]:
    """Evaluate plan continuation without mutating any input or invoking I/O.

    ``replan_callback`` is invoked at most once, and only when the status is
    ``replan_remaining``; it receives only the unexecuted remaining steps (plus
    references to completed segments for audit, never as work to redo).
    """

    remaining_list = [dict(step) for step in remaining_steps]
    completed_list = [deepcopy(dict(seg)) for seg in completed_segments]

    result: dict[str, Any] = {
        "plan_status": PLAN_VALID,
        "invalidation_reasons": [],
        "replan_performed": False,
        "remaining_steps": deepcopy(remaining_list),
        "completed_segments": completed_list,
        "combat_revision": int(combat_revision),
    }

    if open_window or not stable_normal_point:
        result["plan_status"] = PLAN_HANDOFF
        result["invalidation_reasons"] = (
            ["decision_window_open"] if open_window else ["decision_point_unstable"]
        )
        return result

    if str(actor_ref) != str(current_actor_ref):
        result["plan_status"] = PLAN_COMPLETE
        result["invalidation_reasons"] = ["turn_actor_changed"]
        return result

    if not remaining_list:
        result["plan_status"] = PLAN_COMPLETE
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

    if replan_callback is None:
        return result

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

    if replacement is None:
        return result
    if not isinstance(replacement, Sequence) or isinstance(
        replacement, (str, bytes, bytearray)
    ):
        raise ValueError("invalid_replan_remaining_steps")
    replacement_list = list(replacement)
    if not all(isinstance(item, Mapping) for item in replacement_list):
        raise ValueError("invalid_replan_remaining_steps")
    result["remaining_steps"] = deepcopy(replacement_list)
    return result


def valid_plan_statuses() -> frozenset[str]:
    """Public status vocabulary for contract consumers."""

    return _PLAN_STATUSES
