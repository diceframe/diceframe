"""Construct declarations: the load-time contract for ``construct`` spells.

A construct is a spell-created object with a position but **no turn, no hit
points and no stat block** (Spiritual Weapon, Arcane Sword, Unseen Servant).
This module is deliberately a leaf -- its imports are the shared declaration
primitives the catalog already depends on -- so the catalog can validate a
construct without pulling the combat engine (and the modules that import it)
back into the catalog's import cluster.

Runtime behaviour (placement, the move-and-strike maneuver, expiry) lives in
``spell_constructs``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..character.primitives import DAMAGE_TYPES
from .catalog_errors import CombatCatalogError
from .primitives import ACTION_COSTS, CombatIntentError

#: The positive-integer keys every construct declaration carries.
CONSTRUCT_DISTANCE_KEYS = ("construct_move_ft",)


def validate_construct_declaration(
    effect: Mapping[str, Any], spell_id: str,
) -> None:
    """Reject a malformed construct declaration at load time.

    Only effects that declare ``construct_cost`` are checked: the mode shape
    table already refuses a construct key on any other mode, so the presence
    of the key is what marks this effect as a construct.
    """

    if "construct_cost" not in effect:
        return
    cost = str(effect.get("construct_cost") or "")
    if cost not in ACTION_COSTS:
        raise CombatCatalogError(
            f"combat spell construct cost is invalid: {spell_id}"
        )
    for key in ("range", "duration_rounds", *CONSTRUCT_DISTANCE_KEYS):
        value = effect.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise CombatCatalogError(
                f"combat spell {key} must be a positive integer: {spell_id}"
            )
    if "construct_reach_ft" in effect:
        reach = effect.get("construct_reach_ft")
        if isinstance(reach, bool) or not isinstance(reach, int) or reach <= 0:
            raise CombatCatalogError(
                f"combat spell construct_reach_ft must be a positive integer: {spell_id}"
            )
    if "add_spell_ability" in effect and not isinstance(effect["add_spell_ability"], bool):
        raise CombatCatalogError(
            f"combat spell add_spell_ability must be a boolean: {spell_id}"
        )
    if effect.get("damage"):
        if str(effect.get("damage_type") or "") not in DAMAGE_TYPES:
            raise CombatCatalogError(f"combat spell damage type is invalid: {spell_id}")
        if effect.get("damage_type_choice"):
            raise CombatCatalogError(
                f"combat construct strike does not take damage_type_choice: {spell_id}"
            )
        if "construct_reach_ft" not in effect:
            raise CombatCatalogError(
                f"combat construct strike needs construct_reach_ft: {spell_id}"
            )
    else:
        if "construct_reach_ft" in effect:
            raise CombatCatalogError(
                f"combat construct reach needs a strike: {spell_id}"
            )
        if "add_spell_ability" in effect:
            raise CombatCatalogError(
                f"combat construct add_spell_ability needs damage: {spell_id}"
            )


#: The payload keys a v2 ``construct`` effect item carries.
CONSTRUCT_FIELDS = frozenset({"cost", "move_ft", "reach_ft"})


def validate_construct_payload(value: Mapping[str, Any], label: str) -> None:
    """Reject a malformed construct payload at intent time."""

    if str(value.get("cost") or "") not in ACTION_COSTS:
        raise CombatIntentError(f"{label} effect item construct cost is invalid")
    move_ft = value.get("move_ft")
    if isinstance(move_ft, bool) or not isinstance(move_ft, int) or move_ft <= 0:
        raise CombatIntentError(f"{label} effect item construct needs a positive move_ft")
    reach = value.get("reach_ft", 0)
    if isinstance(reach, bool) or not isinstance(reach, int) or reach < 0:
        raise CombatIntentError(f"{label} effect item construct reach_ft is invalid")


def construct_payload_from_effect(effect: Mapping[str, Any]) -> dict[str, Any] | None:
    """Normalize one ``construct_cost`` spell declaration into its payload."""

    if "construct_cost" not in effect:
        return None
    return {
        "cost": str(effect.get("construct_cost") or ""),
        "move_ft": int(effect.get("construct_move_ft") or 0),
        "reach_ft": int(effect.get("construct_reach_ft") or 0),
    }
