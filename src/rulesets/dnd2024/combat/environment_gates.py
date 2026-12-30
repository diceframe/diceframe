"""S0-MM24: the light precondition printed on a stat-block action.

Shadow Stealth reads "While in Dim Light or darkness, the shadow takes the
Hide action."  The clause is a declaration field (``requires_light``), and the
engine answers it from the one light exit the table already has --
``obscurement.actor_light_tier``: the board's ambient tier brightened by lamps,
with a Darkness zone counting as dark even under bright ambient.

A theater fight has no board and no seats, so no light tier exists for the
actor: the gate fails closed there (``actor_light_tier`` returns ``None``) --
"cannot prove the square is dark" is answered as "not available", never as a
guessed tier.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .obscurement import actor_light_tier

#: The closed set of ``requires_light`` values.  One real stat block (Shadow
#: Stealth) drives the only member; a new value needs its own printed example
#: and positive/negative tests before it joins.
LIGHT_REQUIREMENTS = frozenset({"dim_or_dark"})

LIGHT_REFUSAL = "this action requires dim light or darkness"


def environment_precondition_error(
    combat: Mapping[str, Any],
    actor_id: str,
    declaration: Mapping[str, Any] | None,
) -> str:
    """Why this declared action is refused by its environment, or ``""``.

    One reader for every caller (validation and availability projection), so
    the pool-side projection and the intent-side check cannot disagree about
    whether the actor stands in dim light or darkness.
    """

    if not isinstance(declaration, Mapping):
        return ""
    requirement = declaration.get("requires_light")
    if requirement is None:
        return ""
    # The loader has already refused unknown values; the membership check
    # here keeps a hand-built declaration refused rather than guessed.
    if not isinstance(requirement, str) or requirement not in LIGHT_REQUIREMENTS:
        return LIGHT_REFUSAL
    if actor_light_tier(combat, actor_id) not in ("dim", "dark"):
        return LIGHT_REFUSAL
    return ""


__all__ = [
    "LIGHT_REFUSAL",
    "LIGHT_REQUIREMENTS",
    "environment_precondition_error",
]
