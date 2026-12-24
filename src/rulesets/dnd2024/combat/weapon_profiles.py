"""Weapon profiles that inherit a base weapon by id (IT-18).

The DMG describes many magic weapons as a base weapon with a fixed difference:
a Longsword that deals Radiant damage and has Finesse, a Longbow whose arrows
deal Force damage, a Quarterstaff with Thrown (30/120).  Restating the whole
profile would copy ``two_handed`` / ``loading`` / mastery / ranges, and the
copy drifts from the base weapon when either side changes.

A raw entry may therefore be ``{"base_weapon": "<plain weapon id>", ...}``.
Resolution merges the base profile and the declared overrides; a ``null``
override removes an inherited field (Energy Bow has no ammunition).  The
resolved profile keeps ``base_weapon`` so later readers can still tell the
weapon is a concrete magic weapon derived from a base (Pact of the Blade
candidates must exclude it).

Inheritance is deliberately one level: the base must be a plain profile in
the same catalog.  Self-reference, chains, unknown bases, unknown override
fields, removing an undeclared field, and an item/profile damage mismatch all
fail closed at load time.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .catalog_errors import CombatCatalogError

#: Raw entries with this key inherit the named plain weapon's profile.
BASE_WEAPON_KEY = "base_weapon"

#: Fields a derived profile may override or remove.  A closed list: a typo in
#: an override would otherwise be accepted and silently do nothing.
WEAPON_PROFILE_FIELDS = frozenset({
    "category", "damage", "damage_type", "two_handed", "loading",
    "damage_two_handed", "two_handed_exception", "range", "long_range",
    "thrown_range", "ranged", "ammunition_item_ref", "finesse", "heavy",
    "light", "mastery",
})


_BOOLEAN_PROFILE_FIELDS = frozenset({
    "finesse", "heavy", "light", "loading", "ranged", "two_handed",
})


def resolve_weapon_profiles(raw: Mapping[str, Any]) -> dict[str, Any]:
    """The combat catalog's weapon table with ``base_weapon`` entries expanded."""

    resolved: dict[str, Any] = {}
    for weapon_id, weapon in raw.items():
        if not isinstance(weapon, Mapping) or BASE_WEAPON_KEY not in weapon:
            resolved[str(weapon_id)] = deepcopy(weapon)
            continue
        resolved[str(weapon_id)] = _resolve_base_weapon(
            raw, str(weapon_id), weapon,
        )
    return resolved


def _resolve_base_weapon(
    raw: Mapping[str, Any], weapon_id: str, weapon: Mapping[str, Any],
) -> dict[str, Any]:
    base_id = weapon[BASE_WEAPON_KEY]
    if not isinstance(base_id, str) or not base_id:
        raise CombatCatalogError(
            f"combat weapon base_weapon must be a non-empty string: {weapon_id}"
        )
    if base_id == weapon_id:
        raise CombatCatalogError(
            f"combat weapon cannot inherit from itself: {weapon_id}"
        )
    base = raw.get(base_id)
    if not isinstance(base, Mapping):
        raise CombatCatalogError(
            "combat weapon inherits from an unknown base weapon: "
            f"{weapon_id}: {base_id}"
        )
    if BASE_WEAPON_KEY in base:
        raise CombatCatalogError(
            "combat weapon base_weapon cannot inherit from a derived profile: "
            f"{weapon_id}: {base_id}"
        )
    profile = deepcopy(dict(base))
    for field, value in weapon.items():
        if field == BASE_WEAPON_KEY:
            continue
        if field not in WEAPON_PROFILE_FIELDS:
            raise CombatCatalogError(
                "combat weapon base_weapon overrides an unknown field: "
                f"{weapon_id}: {field}"
            )
        if value is None:
            if field not in profile:
                raise CombatCatalogError(
                    "combat weapon base_weapon removes an undeclared field: "
                    f"{weapon_id}: {field}"
                )
            del profile[field]
            continue
        if field in _BOOLEAN_PROFILE_FIELDS and not isinstance(value, bool):
            raise CombatCatalogError(
                f"combat weapon override {field} must be a boolean: {weapon_id}"
            )
        profile[field] = deepcopy(value)
    profile[BASE_WEAPON_KEY] = base_id
    return profile


def validate_weapon_item_damage(
    items: Mapping[str, Any], weapons: Mapping[str, Any],
) -> None:
    """An item's ``damage`` and its resolved weapon profile must agree."""

    for weapon_id, weapon in weapons.items():
        item = items.get(weapon_id)
        if not isinstance(item, Mapping) or not isinstance(weapon, Mapping):
            continue
        if "damage" not in item:
            continue
        if str(item["damage"]) != str(weapon.get("damage") or ""):
            raise CombatCatalogError(
                f"combat weapon damage does not match its item: {weapon_id}"
            )
