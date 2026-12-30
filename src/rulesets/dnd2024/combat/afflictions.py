"""Disease / curse clauses that ride on an applied condition (S0-MM20).

A monster's disease text ("While Poisoned, … Long Rest …") is not a second
condition: the target is Poisoned, and that instance of Poisoned keeps doing
something at Long Rest.  The declaration therefore lives in the condition
item's ``meta.affliction`` and is copied onto the ``condition.applied`` event
verbatim by :func:`effect_items._condition_applied`.  The resting engine is
its only consumer: it rolls the save and drains the Hit Point maximum.

This module is a leaf: it owns the closed shape so ``statblock_validation``
and the resting engine validate the exact same fields without importing each
other.
"""

from __future__ import annotations

import re
from typing import Any

from .primitives import CombatIntentError

AFFLICTION_FIELDS = frozenset({
    "save", "hp_max_drain", "on_success", "blocks_max_hp_recovery",
})
_AFFLICTION_ABILITIES = frozenset({"str", "dex", "con", "int", "wis", "cha"})
_AFFLICTION_DICE_RE = re.compile(r"^(?P<count>[1-9]\d?)d(?P<sides>4|6|8|10|12|20|100)$")


def parse_affliction_dice(formula: Any) -> tuple[int, int] | None:
    """(count, sides) for a supported fixed-dice formula, else ``None``."""

    match = _AFFLICTION_DICE_RE.fullmatch(str(formula or ""))
    if match is None:
        return None
    count, sides = int(match.group("count")), int(match.group("sides"))
    if count > 20:
        return None
    return count, sides


def validate_affliction_meta(value: Any, label: str) -> None:
    """Closed-set check for ``condition.meta.affliction`` (S0-MM20)."""

    if not isinstance(value, dict) or not value:
        raise CombatIntentError(f"{label} affliction must be a non-empty object")
    unknown = sorted(set(value) - AFFLICTION_FIELDS)
    if unknown:
        raise CombatIntentError(f"{label} affliction has unknown field(s): {unknown[0]}")
    save = value.get("save")
    if not isinstance(save, dict) or set(save) != {"ability", "dc"}:
        raise CombatIntentError(f"{label} affliction save is invalid")
    if str(save.get("ability") or "") not in _AFFLICTION_ABILITIES:
        raise CombatIntentError(f"{label} affliction save ability is invalid")
    dc = save.get("dc")
    if isinstance(dc, bool) or not isinstance(dc, int) or not 1 <= dc <= 30:
        raise CombatIntentError(f"{label} affliction save DC is invalid")
    if parse_affliction_dice(value.get("hp_max_drain")) is None:
        raise CombatIntentError(f"{label} affliction hp_max_drain is invalid")
    on_success = value.get("on_success")
    if on_success is not None and on_success != "remove_condition":
        raise CombatIntentError(f"{label} affliction on_success is invalid")
    blocks = value.get("blocks_max_hp_recovery")
    if blocks is not None and not isinstance(blocks, bool):
        raise CombatIntentError(
            f"{label} affliction blocks_max_hp_recovery must be a boolean"
        )


def validate_condition_affliction(meta: Any, label: str) -> None:
    """Validate the affliction block when a condition's meta declares one."""

    if not isinstance(meta, dict):
        return
    if "affliction" in meta:
        validate_affliction_meta(meta["affliction"], label)
