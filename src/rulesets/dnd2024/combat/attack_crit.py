"""Single SRD conclusion for an attack check's hit and critical facts.

SRD 5.2.1 separates two rules:
* "Rolling 20 or 1": a natural 20 on an attack roll hits regardless of modifiers
  or the target's AC, and a natural 1 misses regardless. Auto-hit belongs to the
  natural 20 die face, not to the critical flag.
* "Critical Hits": a critical hit rolls the attack's damage dice twice (including
  extra dice such as Sneak Attack). Improved Critical widens the d20 range that
  can score a Critical Hit (19-20) without granting auto-hit on 19.

Item effects such as adamantine armor turn a Critical Hit into a normal hit:
they suppress ``critical`` and any 5-foot critical upgrade while leaving the
natural-20 auto-hit and ordinary AC comparison untouched. Keeping both facts in
this one pure function prevents roll-time and window-reroll conclusions drifting.
"""

from __future__ import annotations

from typing import Any


def attack_hit_and_critical(
    natural: int,
    total: int,
    target_ac: int,
    *,
    crit_threshold: int = 20,
    crit_on_hit_eligible: bool = False,
    critical_defense: bool = False,
) -> tuple[bool, bool, bool]:
    """Return ``(hit, critical, crit_on_hit)`` for one attack check state."""

    die = int(natural)
    hit = die != 1 and (die == 20 or int(total) >= int(target_ac))
    if critical_defense:
        return hit, False, False
    crit_by_die = die >= int(crit_threshold)
    upgrade = bool(hit and not crit_by_die and crit_on_hit_eligible)
    critical = bool(hit and (crit_by_die or upgrade))
    return hit, critical, upgrade


def apply_attack_crit_to_check(
    check: dict[str, Any],
    *,
    critical_defense: bool = False,
    crit_on_hit_eligible: bool | None = None,
) -> bool:
    """Re-derive ``success``/``critical`` on an existing ``check`` dict in place.

    Returns the resolved 5-foot ``crit_on_hit`` upgrade flag for callers that
    also carry ``settlement["crit_on_hit"]`` into damage settlement.
    """

    eligible = (
        bool(check.get("critical_upgrade"))
        if crit_on_hit_eligible is None
        else bool(crit_on_hit_eligible)
    )
    hit, critical, upgrade = attack_hit_and_critical(
        int(check.get("natural", 0) or 0),
        int(check.get("total", 0) or 0),
        int(check.get("target", 0) or 0),
        crit_threshold=int(check.get("crit_threshold", 20) or 20),
        crit_on_hit_eligible=eligible,
        critical_defense=critical_defense,
    )
    check["success"] = hit
    check["critical"] = critical
    if upgrade:
        check["critical_upgrade"] = True
    else:
        check.pop("critical_upgrade", None)
    return upgrade
