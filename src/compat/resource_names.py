"""GM command resource name → resource key (ADR-0015 §2).

`game_master._GM_RESOURCE_ALIASES` mapped 「生命值 / 血量 / hp」 → `hp` inside
business logic, in two languages only: a German GM typing `Leben` or a Russian
one typing `здоровье` matched nothing, so the numeric correction was dropped.

The table lives here because it is exactly what §2 allows a compat boundary to
carry — a display spelling → identity map — and in JSON because it is five
languages of data while the localisation ratchet counts CJK literals in source.

Rule-declared resources still win: `_resource_aliases_for_rule` overlays the
rule's own `resource_schema` aliases and labels on top of this table.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

_ALIAS_PATH = Path(__file__).with_name("resource_names.json")


@lru_cache(maxsize=1)
def _aliases() -> dict[str, str]:
    payload = json.loads(_ALIAS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{_ALIAS_PATH.name} must map resource keys to spellings")
    table: dict[str, str] = {}
    for key, spellings in payload.items():
        resource_key = str(key or "").strip()
        if not resource_key or not isinstance(spellings, list) or not spellings:
            raise ValueError(f"{_ALIAS_PATH.name}: {key!r} has no spellings")
        for spelling in spellings:
            text = str(spelling).strip()
            if text:
                table[text.casefold()] = resource_key
    return table


def normalize_spelling(text: object) -> str:
    """Canonical form used when matching a spelling against a GM command.

    `_parse_gm_resource_change` compacts the whole command (every whitespace
    character removed) before matching, so an alias that itself contains a
    space ("hit points", "очки здоровья") could never match. Both sides have
    to go through the same transformation; casefolding also makes ``ß``
    compare as ``ss``.
    """

    return re.sub(r"\s+", "", str(text or "")).casefold()


def resource_name_aliases() -> dict[str, str]:
    """A copy of the display spelling → resource key table."""

    return dict(_aliases())


#: Generic words for "money"; resolved to the rule's display unit without any
#: numeric conversion.
def currency_generic_aliases() -> tuple[str, ...]:
    """Spellings that always mean "the rule's currency", not a unit."""

    return tuple(
        spelling
        for spelling, key in _aliases().items()
        if key == "currency"
    )
