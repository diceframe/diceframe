"""Pact of the Tome: the conjured Book of Shadows and the spells it holds.

Like ``pact_weapon`` this is a character-level fact recorded on
``ruleset_character`` next to ``forms`` and ``conditions``: a rest, a level up
or a sheet re-projection rebuilds the live sheet and would otherwise forget
which spells the book keeps prepared.

The book has no item instance -- "while the book is on your person" is simply
"the block exists" -- so a block whose shape does not match the contract reads
as "no book at all" (fail closed) instead of guessing how to repair it.  An
unfalsifiable book would keep five spells prepared for a conjuring nobody can
verify.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: Where the book lives on the canonical character.
BOOK_OF_SHADOWS_FIELD = "book_of_shadows"

#: Spell-list sizes the block must hold.  The declaration carries the same
#: numbers (``book_of_shadows_cantrip_count`` / ``_ritual_count``); the reader
#: pins the SRD shape so a tampered block cannot shrink the book to fit.
DEFAULT_CANTRIP_COUNT = 3
DEFAULT_RITUAL_COUNT = 2

_SPELL_PREFIX = "spell:"

#: Keys the block may carry.  S0-F35b adds ``protectors`` to this tuple.
_BLOCK_KEYS = frozenset({"cantrips", "rituals"})


def _shape_refs(value: Any, count: int) -> list[str] | None:
    if not isinstance(value, list) or len(value) != count:
        return None
    if not all(
        isinstance(ref, str) and ref.startswith(_SPELL_PREFIX) and "@" not in ref
        for ref in value
    ):
        return None
    if len(set(value)) != len(value):
        return None
    return list(value)


def book_of_shadows(
    canonical: Any, *, cantrip_count: int = DEFAULT_CANTRIP_COUNT,
    ritual_count: int = DEFAULT_RITUAL_COUNT,
) -> dict[str, list[str]] | None:
    """The book's chosen spell refs, or ``None`` when there is no usable book.

    Shape is checked on read rather than repaired on write: an older save, a
    hand-edited sheet or a concurrent write can leave anything here, and a
    half-valid block must grant nothing rather than part of a conjuring.
    """

    if not isinstance(canonical, Mapping):
        return None
    state = canonical.get(BOOK_OF_SHADOWS_FIELD)
    if not isinstance(state, Mapping) or set(state) != _BLOCK_KEYS:
        return None
    cantrips = _shape_refs(state.get("cantrips"), int(cantrip_count))
    rituals = _shape_refs(state.get("rituals"), int(ritual_count))
    if cantrips is None or rituals is None:
        return None
    return {"cantrips": cantrips, "rituals": rituals}


def conjure_book_of_shadows(
    canonical: Any, cantrips: list[str], rituals: list[str],
) -> dict[str, list[str]]:
    """Record a freshly conjured book, replacing any previous one."""

    block = {
        "cantrips": [str(ref) for ref in cantrips],
        "rituals": [str(ref) for ref in rituals],
    }
    if isinstance(canonical, dict):
        canonical[BOOK_OF_SHADOWS_FIELD] = block
    return {"cantrips": list(block["cantrips"]), "rituals": list(block["rituals"])}


def clear_book_of_shadows(canonical: Any) -> dict[str, Any] | None:
    """Drop the book and return its previous block, or ``None`` (idempotent).

    The book vanishes when its owner dies (SRD 5.2.1 p74); clearing a character
    that has none is not an error.
    """

    if not isinstance(canonical, dict):
        return None
    previous = canonical.pop(BOOK_OF_SHADOWS_FIELD, None)
    return dict(previous) if isinstance(previous, Mapping) else None
