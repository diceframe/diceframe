"""S0-F34e: the conjure half of Pact of the Blade.

A conjured pact weapon is chosen by weapon *definition* (``item:<id>``), not by
an owned instance: the character does not have to carry it.  The combat layer
only needs three answers -- which weapon types are legal candidates, whether a
submitted ref is one of them, and how to re-check a replayed ledger event -- so
they live here once instead of being spelled again in availability, the kind
handler and the reducer.  The instance itself is minted by the reducer from the
canonical counter; the ruleset's canonical record owns its lifecycle.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..character.item_targets import (
    ItemTargetError,
    item_definition_id,
    split_target,
)
from .weapon_profiles import BASE_WEAPON_KEY

_MELEE_CATEGORIES = frozenset({"simple", "martial"})
_INVALID_WEAPON = "a conjured pact weapon must be a simple or martial melee weapon"
_INSTANCE_TARGET = "a conjured pact weapon names a weapon type, not an item instance"
_RANGED_WEAPON = "a conjured pact weapon must be a melee weapon"
_WRONG_CATEGORY = "a conjured pact weapon must be a simple or martial weapon"
_MAGIC_WEAPON = "a conjured pact weapon cannot be a magic weapon"


def conjure_weapon_options(
    catalog: Any, bundle: Any,
) -> list[dict[str, Any]]:
    """Every Simple or Martial Melee weapon a Warlock may conjure, in display order."""

    entries: list[dict[str, Any]] = []
    weapons = getattr(catalog, "weapons", None) or {}
    for weapon_id, weapon in weapons.items():
        if not isinstance(weapon, Mapping):
            continue
        if weapon.get(BASE_WEAPON_KEY):
            continue
        if weapon.get("ranged"):
            continue
        if str(weapon.get("category") or "") not in _MELEE_CATEGORIES:
            continue
        item = bundle.get("item", weapon_id) if bundle is not None else None
        name = (
            str(item.get("name") or "")
            if isinstance(item, Mapping) else ""
        ) or str(weapon_id)
        entries.append({"item_ref": f"item:{weapon_id}", "name": name})
    entries.sort(key=lambda row: (row["name"].casefold(), row["item_ref"]))
    return entries


def resolve_conjure_weapon_ref(
    weapons: Any, raw_ref: Any,
) -> tuple[str, str]:
    """``(base item_ref, "")`` for a legal conjured weapon, else ``("", reason)``."""

    raw = raw_ref if isinstance(raw_ref, str) else ""
    if not raw.startswith("item:"):
        return "", _INVALID_WEAPON
    try:
        base, embedded = split_target(raw)
    except ItemTargetError:
        return "", _INVALID_WEAPON
    if embedded is not None:
        return "", _INSTANCE_TARGET
    if not isinstance(weapons, Mapping):
        return "", _INVALID_WEAPON
    weapon = weapons.get(item_definition_id(base))
    if not isinstance(weapon, Mapping):
        return "", _INVALID_WEAPON
    if weapon.get(BASE_WEAPON_KEY):
        return "", _MAGIC_WEAPON
    if weapon.get("ranged"):
        return "", _RANGED_WEAPON
    if str(weapon.get("category") or "") not in _MELEE_CATEGORIES:
        return "", _WRONG_CATEGORY
    return base, ""


def validate_conjure_payload(
    catalog: Any, payload_field: str, intent: Mapping[str, Any],
) -> tuple[str, str]:
    """Resolve the intent's declared payload field against the combat catalog."""

    weapons = getattr(catalog, "weapons", None) or {}
    return resolve_conjure_weapon_ref(weapons, intent.get(payload_field))


def validate_conjure_event_ref(
    bundle: Any, raw_ref: Any,
) -> tuple[str, str]:
    """Re-check a replayed ledger ref against the bundle's weapon table."""

    raw = bundle.get("combat_catalog", "srd_combat_core") if bundle is not None else None
    weapons = raw.get("weapons") if isinstance(raw, Mapping) else None
    return resolve_conjure_weapon_ref(weapons if isinstance(weapons, Mapping) else {}, raw_ref)
