"""Revive penalty: a flat −4 on every D20 Test, decaying one per long rest.

The penalty lives as a top-level canonical character field (``revive_penalty``,
an integer 1..4; absent means 0) rather than inside ``conditions``: it is not a
rulebook condition the GM or a spell can apply, and it never appears in the
condition catalog.  ``character.revived`` carries the field when a revive
spell's semantics declare it; old events without the field leave the state
untouched.

Everything this module needs is here so the many D20-Test producers share one
reader (``revive_penalty_of``) and the two revive reducers share one writer
(``apply_revive_penalty``).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.events import EventBatchError

#: The −4 penalty a revive spell starts at, and the ceiling any writer accepts.
REVIVE_PENALTY_MAX = 4
#: What one completed long rest gives back.
LONG_REST_DECAY = 1


def revive_penalty_of(actor: Any) -> int:
    """The penalty carried by one actor/view, clamped to 0..4 (0 when absent)."""

    if not isinstance(actor, Mapping):
        return 0
    value = actor.get("revive_penalty")
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    if value <= 0:
        return 0
    return min(REVIVE_PENALTY_MAX, value)


def penalized_total(actor: Any, total: int) -> tuple[int, int]:
    """``(total - penalty, penalty)`` so callers subtract and record once."""

    penalty = revive_penalty_of(actor)
    if not penalty:
        return total, 0
    return total - penalty, penalty


def validate_revive_penalty_event(event: Mapping[str, Any]) -> int:
    """The validated ``revive_penalty`` field (1..4); refuses anything else."""

    value = event.get("revive_penalty")
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= REVIVE_PENALTY_MAX:
        raise EventBatchError("revive penalty must be between 1 and 4")
    return value


def apply_revive_penalty(character: dict[str, Any], event: Mapping[str, Any]) -> None:
    """Write ``character.revived``'s optional penalty onto the canonical sheet.

    A present field replaces any previous penalty (a new revival is 4 again,
    never a stack); an absent field changes nothing, so old events, Revivify
    and GM narrative revivals keep whatever the sheet already had.
    """

    if "revive_penalty" not in event:
        return
    character["revive_penalty"] = validate_revive_penalty_event(event)


__all__ = [
    "LONG_REST_DECAY",
    "REVIVE_PENALTY_MAX",
    "apply_revive_penalty",
    "penalized_total",
    "revive_penalty_of",
    "validate_revive_penalty_event",
]
