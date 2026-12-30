"""S0-MM23: the stat-block ``rampage`` action contract.

Only the printed facts live here: it costs a Bonus Action and names the attack
profile it grants.  The trigger ("damaging a creature that was already
Bloodied") and the half-Speed movement are fixed mechanics enforced by
``triggered_attacks`` and the reducer, not tunable fields.
"""

from __future__ import annotations

from typing import Any

from .primitives import CombatIntentError, validate_statblock_text
from .usage_limits import validate_usage_limits

RAMPAGE_FIELDS = frozenset({
    "id", "name", "kind", "description", "cost", "attack_id", "usage_limits",
})


def validate_rampage_action(
    action: dict[str, Any], label: str, attack_ids: set[str] | frozenset[str],
) -> None:
    for field in ("name", "description"):
        if field in action:
            validate_statblock_text(action[field], f"{label} {field}")
    if set(action) - RAMPAGE_FIELDS:
        raise CombatIntentError(f"{label} rampage has unknown field(s)")
    if action.get("cost") != "bonus_action":
        raise CombatIntentError(f"{label} rampage must cost a Bonus Action")
    attack_id = action.get("attack_id")
    if not isinstance(attack_id, str) or attack_id not in attack_ids:
        raise CombatIntentError(
            f"{label} rampage attack_id must name an attack of this stat block"
        )
    if "usage_limits" in action:
        validate_usage_limits(action.get("usage_limits"), f"{label} rampage")
