"""Pact of the Blade: one bonded weapon, named by canonical ref.

The bond is a character-level fact, so it lives on ``ruleset_character`` next
to ``forms`` and ``conditions`` rather than on the live sheet: a rest or a
level up re-projects the sheet and would otherwise forget the weapon, and the
combat reducer writes canonical actors anyway.

The live layer has no per-instance identity -- ``attunement.py`` states the
same limit and refuses to bind two copies of one ref -- so the bond names a
ref, not a row.  When item identity lands, the migration is one field
(``item_ref`` -> a row id), not a rewrite.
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


def carried_pact_weapon_ref(canonical: Any) -> str:
    """The bonded ref only while the weapon is still in the equipment list.

    "Bonded" and "carried" are different facts, and the panel must show
    neither an ability the character cannot use nor a weapon they no longer
    hold.  The equipment projection is the authority on "carried"; sold,
    dropped and destroyed weapons have already left it.
    """

    ref = pact_weapon_ref(canonical)
    if not ref:
        return ""
    if not isinstance(canonical, Mapping):
        return ""
    equipped = (canonical.get("equipment") or {}).get("item_refs")
    if not isinstance(equipped, list):
        return ""
    return ref if ref in {str(row) for row in equipped} else ""


def record_pact_weapon_bond(canonical: Any, ref: str) -> str:
    """Record the bond and return the ref it replaced, or ``""``.

    Re-binding is a legal overwrite, not an error: the SRD ends the old bond
    by using the feature's Bonus Action again.
    """

    if not isinstance(canonical, dict):
        return ""
    previous = pact_weapon_ref(canonical)
    canonical[PACT_WEAPON_FIELD] = {"item_ref": str(ref)}
    return previous


def clear_pact_weapon(canonical: Any) -> str:
    """Drop the bond and return the ref it named, or ``""``."""

    if not isinstance(canonical, dict):
        return ""
    previous = pact_weapon_ref(canonical)
    canonical.pop(PACT_WEAPON_FIELD, None)
    return previous
