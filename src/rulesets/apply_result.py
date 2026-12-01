"""Canonical classification of ``apply_event_batch`` outcomes across runtimes."""

from __future__ import annotations

from typing import Any


def classify_apply_result(
    applied: Any, *, state_changed: bool | None = None,
) -> str:
    """Classify an ``apply_event_batch`` result across built-in and remote runtimes.

    Returns one of ``"applied"``, ``"replayed"``, ``"noop"``, or ``"rejected"``.
    A contradictory result (both ``applied=True`` and ``replayed``/``duplicate``)
    or explicit ``ok=False`` / non-dict is always ``"rejected"``.
    """
    if not isinstance(applied, dict):
        return "rejected"
    if applied.get("ok") is False:
        return "rejected"
    is_replayed = applied.get("replayed") is True or applied.get("duplicate") is True
    applied_flag = applied.get("applied")
    if is_replayed:
        if applied_flag is True:
            return "rejected"
        return "replayed"
    if applied_flag is True:
        return "applied"
    if applied_flag is False:
        return "noop"
    if applied_flag is None and applied.get("ok") is True and state_changed is True:
        return "applied"
    return "noop"
