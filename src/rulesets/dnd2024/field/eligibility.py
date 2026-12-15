"""The one eligibility gate for acting outside combat.

Exploration casting and the field engine ask the same question through this
leaf function, so "offered in the dock" and "accepted on submit" cannot drift:
a character at 0 HP, dead, or under an incapacitating condition takes no field
action.  It deliberately does not check reactions-only conditions
(``reaction_blocked``): those close reactions, not ordinary actions.
"""

from __future__ import annotations

from typing import Any, Mapping

from ..combat.check_modes import condition_flags


def field_action_eligible(
    condition_catalog: Any, canonical: Mapping[str, Any],
) -> bool:
    """Whether a character may take a field action (HP > 0, alive, able to act)."""

    resources = canonical.get("resources") or {}
    if int(resources.get("hp", 0) or 0) <= 0:
        return False
    conditions = canonical.get("conditions") or {}
    if "dead" in conditions:
        return False
    return not condition_flags(condition_catalog, conditions)["incapacitated"]
