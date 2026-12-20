"""Who may cast a spell as a Ritual -- one predicate for every caller.

The 2024 rule makes ritual casting a property of the spell, not a class
feature: a caster who has a spell with the Ritual tag prepared can cast it as a
Ritual, taking ten extra minutes and spending no spell slot.  The Wizard's
Ritual Adept only adds one shortcut -- Ritual spells in the spellbook count as
prepared for this purpose.

Field validation, exploration validation and both action docks ask this module,
so "offered in the dock" and "accepted on submit" cannot drift apart.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any


def spellbook_refs(canonical: Mapping[str, Any]) -> set[str]:
    """Spell refs written in the caster's class spellbook (may be empty)."""

    block = (canonical.get("spellcasting") or {}).get("class") or {}
    return {str(ref) for ref in block.get("spellbook_refs") or []}


def _is_ritual(spell: Mapping[str, Any] | None) -> bool:
    return isinstance(spell, Mapping) and bool(spell.get("ritual"))


def can_cast_as_ritual(
    *,
    prepared_refs: Iterable[str],
    spellbook_refs: Iterable[str] = (),
    spell_ref: str,
    spell: Mapping[str, Any] | None,
    ritual_adept: bool = False,
) -> bool:
    """Whether this caster may cast ``spell_ref`` as a Ritual right now."""

    if not _is_ritual(spell):
        return False
    ref = str(spell_ref)
    if ref in {str(item) for item in prepared_refs}:
        return True
    return bool(ritual_adept) and ref in {str(item) for item in spellbook_refs}


def ritual_capable_refs(
    *,
    prepared_refs: Iterable[str],
    spellbook_refs: Iterable[str] = (),
    spells: Any,
    ritual_adept: bool = False,
) -> set[str]:
    """Every ref this caster could cast as a Ritual, given the spell catalog."""

    candidates = {str(ref) for ref in prepared_refs}
    if ritual_adept:
        candidates |= {str(ref) for ref in spellbook_refs}
    getter = getattr(spells, "get", None)
    if not callable(getter):
        return set()
    return {ref for ref in candidates if _is_ritual(getter(ref))}
