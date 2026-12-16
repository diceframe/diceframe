"""Pact of the Blade: one bonded weapon instance.

The bond is a character-level fact, so it lives on ``ruleset_character`` next
to ``forms`` and ``conditions`` rather than on the live sheet: a rest or a
level up re-projects the sheet and would otherwise forget the weapon, and the
combat reducer writes canonical actors anyway.

The bond names one concrete instance (``instance_id`` plus its base
``item_ref``).  Carrying is decided from ``equipment.items`` so a second copy
of the same weapon neither inherits the bond nor keeps it alive.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: Where the bond lives on the canonical character.
PACT_WEAPON_FIELD = "pact_weapon"

#: A ref that can be a pact weapon: anything the item catalog answers to.
_ITEM_PREFIX = "item:"


def pact_weapon_ref(canonical: Any) -> str:
    """The bonded weapon ref as recorded, or ``""`` when the state is unusable.

    Shape is checked on read rather than repaired on write: an older save, a
    hand-edited sheet or a concurrent write can all leave something here that
    is not a canonical ref, and an unfalsifiable bond would keep granting
    Charisma and proficiency to a weapon nobody can identify.
    """

    if not isinstance(canonical, Mapping):
        return ""
    state = canonical.get(PACT_WEAPON_FIELD)
    if not isinstance(state, Mapping):
        return ""
    ref = str(state.get("item_ref") or "")
    return ref if ref.startswith(_ITEM_PREFIX) else ""


def pact_weapon_instance(canonical: Any) -> str:
    """The bonded instance id, or ``""`` when the bond names no instance."""

    if not isinstance(canonical, Mapping):
        return ""
    state = canonical.get(PACT_WEAPON_FIELD)
    if not isinstance(state, Mapping):
        return ""
    return str(state.get("instance_id") or "")


def _equipped_items(canonical: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    equipment = canonical.get("equipment")
    if not isinstance(equipment, Mapping):
        return []
    items = equipment.get("items")
    if not isinstance(items, list):
        return []
    return [entry for entry in items if isinstance(entry, Mapping)]


def carried_pact_weapon_instance(canonical: Any) -> str:
    """The bonded instance id only while that exact instance is equipped."""

    ref = pact_weapon_ref(canonical)
    instance_id = pact_weapon_instance(canonical)
    if not ref or not instance_id or not isinstance(canonical, Mapping):
        return ""
    equipment = canonical.get("equipment")
    if not isinstance(equipment, Mapping):
        return ""
    items = equipment.get("items")
    if isinstance(items, list):
        for entry in items:
            if (
                isinstance(entry, Mapping)
                and str(entry.get("instance_id") or "") == instance_id
                and str(entry.get("item_ref") or "") == ref
            ):
                return instance_id
        return ""
    # Legacy/hand-built canonical without an instance projection: fall back to
    # the derived ref list, which is the only equipment fact available.
    equipped = equipment.get("item_refs")
    if not isinstance(equipped, list):
        return ""
    return instance_id if ref in {str(row) for row in equipped} else ""


def carried_pact_weapon_ref(canonical: Any) -> str:
    """The bonded ref only while the bonded instance is still equipped."""

    return pact_weapon_ref(canonical) if carried_pact_weapon_instance(canonical) else ""


def record_pact_weapon_bond(
    canonical: Any, instance_id: str, item_ref: str,
) -> str:
    """Record the bond and return the ref it replaced, or ``""``.

    Re-binding is a legal overwrite, not an error: the SRD ends the old bond
    by using the feature's Bonus Action again.
    """

    if not isinstance(canonical, dict):
        return ""
    previous = pact_weapon_ref(canonical)
    canonical[PACT_WEAPON_FIELD] = {
        "instance_id": str(instance_id),
        "item_ref": str(item_ref),
    }
    return previous


def clear_pact_weapon(canonical: Any) -> str:
    """Drop the bond and return the ref it named, or ``""``."""

    if not isinstance(canonical, dict):
        return ""
    previous = pact_weapon_ref(canonical)
    canonical.pop(PACT_WEAPON_FIELD, None)
    return previous
