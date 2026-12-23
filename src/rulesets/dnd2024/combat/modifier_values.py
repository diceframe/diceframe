"""Value shapes for the static ``modifier`` effect payload fields (D7-1).

``effect_items`` keeps the vocabulary (``MODIFIER_FIELDS``) and delegates value
checking here so its own file stays below the size hotspot line.  S0 validated
the static passive facts; S1 adds the passive ``roll`` mode object and
``opportunity_attacks``.  Legacy keys stay accepted for existing data.
"""

from __future__ import annotations

import re
from typing import Any

from ..character.primitives import DAMAGE_TYPES
from .primitives import CombatIntentError

SPEED_MODES = frozenset({"walk", "climb", "fly", "swim", "burrow"})
SENSE_KINDS = frozenset({"darkvision", "blindsight", "tremorsense", "truesight"})


def validate_modifier_values(value: dict[str, Any], label: str) -> None:
    if "resistance" in value:
        _damage_list(value["resistance"], f"{label} effect item modifier.resistance")
    if "resistance_except" in value:
        _damage_list(
            value["resistance_except"],
            f"{label} effect item modifier.resistance_except",
        )
    if "immune_conditions" in value:
        _condition_list(
            value["immune_conditions"],
            f"{label} effect item modifier.immune_conditions",
        )
    if "speed" in value:
        _feet_map(
            value["speed"], f"{label} effect item modifier.speed", SPEED_MODES,
        )
    if "sense" in value:
        _feet_map(
            value["sense"], f"{label} effect item modifier.sense", SENSE_KINDS,
        )
    if "armor_class" in value:
        bonus = value["armor_class"]
        if (
            isinstance(bonus, bool) or not isinstance(bonus, int)
            or bonus == 0 or not -5 <= bonus <= 10
        ):
            raise CombatIntentError(
                f"{label} effect item modifier.armor_class must be a non-zero "
                "integer in -5..10"
            )
    if "roll" in value:
        roll = value["roll"]
        if (
            not isinstance(roll, dict)
            or set(roll) != {"mode"}
            or roll.get("mode") not in {"advantage", "disadvantage"}
        ):
            raise CombatIntentError(
                f"{label} effect item modifier.roll must be an object with "
                "mode advantage or disadvantage"
            )
    if "opportunity_attacks" in value:
        if value["opportunity_attacks"] != "none":
            raise CombatIntentError(
                f"{label} effect item modifier.opportunity_attacks must be 'none'"
            )


def _damage_list(value: Any, label: str) -> None:
    if not isinstance(value, list) or not 1 <= len(value) <= 10:
        raise CombatIntentError(f"{label} must list 1 to 10 damage types")
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, str) or entry not in DAMAGE_TYPES:
            raise CombatIntentError(f"{label} has an unknown damage type")
        if entry in seen:
            raise CombatIntentError(f"{label} repeats {entry}")
        seen.add(entry)


def _condition_list(value: Any, label: str) -> None:
    # Condition ids are not a global closed set: combat catalogs and module
    # content may register extra condition ids, and
    # ``statblock_validation._validate_condition_immunities`` deliberately
    # enforces only the canonical shape for the same reason.  Membership is
    # checked where the live catalog is available, not against CONDITION_CODES.
    if not isinstance(value, list) or not 1 <= len(value) <= 20:
        raise CombatIntentError(f"{label} must list 1 to 20 condition codes")
    seen: set[str] = set()
    for entry in value:
        if (
            not isinstance(entry, str)
            or re.fullmatch(r"[a-z][a-z0-9_]{0,39}", entry) is None
        ):
            raise CombatIntentError(f"{label} has an invalid condition code")
        if entry in seen:
            raise CombatIntentError(f"{label} repeats {entry}")
        seen.add(entry)


def _feet_map(value: Any, label: str, allowed_modes: frozenset[str]) -> None:
    if not isinstance(value, dict) or not value:
        raise CombatIntentError(f"{label} must be a non-empty object")
    for key, feet in value.items():
        if not isinstance(key, str) or key not in allowed_modes:
            raise CombatIntentError(f"{label} has unknown key: {key!r}")
        if isinstance(feet, bool) or not isinstance(feet, int) or not 5 <= feet <= 120:
            raise CombatIntentError(f"{label}.{key} must be an integer in 5..120")
