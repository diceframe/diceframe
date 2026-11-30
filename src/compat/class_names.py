"""Class display name → archetype identity (ADR-0015 §2).

`default_quick_actions_by_class` used to test a character's class string against
「战 / 法 / 盗 / 牧 / 游」 and a handful of English words, so a German
(`Kämpfer`) or Russian (`воин`) class fell through to the generic button set —
the quick actions changed with the game language.

The archetype is what the UI needs (which family of suggestions), not the class
identity itself: a rule's own class id stays authoritative, and this table only
answers "which family is this spelling closest to". Spellings live in
`class_names.json` for the same reason as the item table: five languages of
data, not code.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_NAMES_PATH = Path(__file__).with_name("class_names.json")


@lru_cache(maxsize=1)
def _archetypes() -> tuple[tuple[str, tuple[str, ...]], ...]:
    payload = json.loads(_NAMES_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not payload:
        raise ValueError(f"{_NAMES_PATH.name} must map archetypes to spellings")
    ordered: list[tuple[str, tuple[str, ...]]] = []
    for archetype, spellings in payload.items():
        if not isinstance(spellings, list) or not spellings:
            raise ValueError(f"{_NAMES_PATH.name}: {archetype!r} has no spellings")
        ordered.append((str(archetype), tuple(str(item).casefold() for item in spellings)))
    return tuple(ordered)


def class_archetype(class_name: object) -> str:
    """Archetype key for a class spelling, or "" when nothing matches."""

    haystack = str(class_name or "").casefold()
    if not haystack:
        return ""
    for archetype, spellings in _archetypes():
        if any(spelling in haystack for spelling in spellings):
            return archetype
    return ""