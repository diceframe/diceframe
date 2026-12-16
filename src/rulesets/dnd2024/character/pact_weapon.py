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

from .item_targets import equipped_item_refs

#: Where the bond lives on the canonical character.
PACT_WEAPON_FIELD = "pact_weapon"

#: A ref that can be a pact weapon: anything the item catalog answers to.
_ITEM_PREFIX = "item:"

#: Entry flag marking a canonical-only row that exists solely as a conjured
#: pact weapon.  Live inventory/equipment rows never carry it.
CONJURED_ENTRY_FLAG = "conjured"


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


def conjured_pact_weapon(canonical: Any) -> dict[str, str] | None:
    """The conjured bond's instance and ref, or ``None`` when none is valid.

    S0-F34e: a conjured weapon has no live row and is not owned; its identity
    is minted by the combat reducer and remembered beside the bond.  A state
    that does not name a usable instance is treated as no conjured weapon at
    all (fail closed) rather than inventing an id.
    """

    if not isinstance(canonical, Mapping):
        return None
    state = canonical.get(PACT_WEAPON_FIELD)
    if not isinstance(state, Mapping) or state.get(CONJURED_ENTRY_FLAG) is not True:
        return None
    instance_id = str(state.get("instance_id") or "")
    item_ref = str(state.get("item_ref") or "")
    if not instance_id.startswith("inst-") or "@" in instance_id:
        return None
    if not item_ref.startswith(_ITEM_PREFIX) or "@" in item_ref:
        return None
    return {"instance_id": instance_id, "item_ref": item_ref}


def conjured_pact_weapon_entry(canonical: Any) -> dict[str, Any] | None:
    """The canonical equipment row a conjured pact weapon contributes."""

    state = conjured_pact_weapon(canonical)
    if state is None:
        return None
    return {
        "instance_id": state["instance_id"],
        "item_ref": state["item_ref"],
        "slot": "",
        CONJURED_ENTRY_FLAG: True,
    }


def attach_conjured_pact_weapon(
    canonical: Any, items: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Keep the conjured weapon in the equipped projection.

    ``reconcile`` rebuilds the projection from live rows only, which would
    describe a conjured weapon as "dropped" and end its own bond on the next
    reconciliation.  This appends the canonical-only row back (idempotent by
    instance id) so the one ``_end_dropped_pact_weapon`` check stays truthful.
    """

    entry = conjured_pact_weapon_entry(canonical)
    if entry is None:
        return items
    if any(
        isinstance(existing, Mapping)
        and str(existing.get("instance_id") or "") == entry["instance_id"]
        for existing in items
    ):
        return items
    return [*items, entry]


def _drop_conjured_entry(canonical: Any, fallback_ref: str = "") -> None:
    """Remove the canonical-only conjured row from the equipment projection."""

    equipment = canonical.get("equipment")
    if not isinstance(equipment, dict):
        return
    items = equipment.get("items")
    if isinstance(items, list):
        kept = [
            entry for entry in items
            if not (isinstance(entry, Mapping) and entry.get(CONJURED_ENTRY_FLAG))
        ]
        if len(kept) != len(items):
            equipment["items"] = kept
            if isinstance(equipment.get("item_refs"), list):
                equipment["item_refs"] = equipped_item_refs(kept)
        return
    refs = equipment.get("item_refs")
    if isinstance(refs, list) and fallback_ref:
        equipment["item_refs"] = [
            ref for ref in refs if str(ref).split("@", 1)[0] != fallback_ref
        ]


def record_conjured_pact_weapon(
    canonical: Any, instance_id: str, item_ref: str,
) -> None:
    """Record a conjured bond and project its instance into equipment.

    Any previous conjured row disappears first: re-conjuring or replacing a
    conjured bond with a real weapon is the SRD's own way of ending it.
    """

    if not isinstance(canonical, dict):
        return
    previous = conjured_pact_weapon(canonical)
    _drop_conjured_entry(canonical, previous["item_ref"] if previous else "")
    canonical[PACT_WEAPON_FIELD] = {
        "instance_id": str(instance_id),
        "item_ref": str(item_ref),
        CONJURED_ENTRY_FLAG: True,
    }
    equipment = canonical.get("equipment")
    if not isinstance(equipment, dict):
        equipment = {}
        canonical["equipment"] = equipment
    items = equipment.get("items")
    if not isinstance(items, list):
        items = []
        equipment["items"] = items
    items.append(conjured_pact_weapon_entry(canonical))
    refs = equipment.get("item_refs")
    if isinstance(refs, list):
        if item_ref not in refs:
            refs.append(str(item_ref))
    else:
        equipment["item_refs"] = equipped_item_refs(items)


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
    previous_conjured = conjured_pact_weapon(canonical)
    # Replacing a conjured bond ends it: the conjured weapon disappears and
    # must not linger in the equipped projection as an ordinary weapon.
    _drop_conjured_entry(canonical, previous_conjured["item_ref"] if previous_conjured else "")
    canonical[PACT_WEAPON_FIELD] = {
        "instance_id": str(instance_id),
        "item_ref": str(item_ref),
    }
    return previous


def clear_pact_weapon(canonical: Any) -> str:
    """Drop the bond and return the ref it named, or ``""``.

    A conjured weapon disappears when its bond ends (SRD p74), so its
    canonical-only equipment row is removed in the same step as the state.
    """

    if not isinstance(canonical, dict):
        return ""
    previous = pact_weapon_ref(canonical)
    previous_conjured = conjured_pact_weapon(canonical)
    canonical.pop(PACT_WEAPON_FIELD, None)
    _drop_conjured_entry(canonical, previous_conjured["item_ref"] if previous_conjured else "")
    return previous
