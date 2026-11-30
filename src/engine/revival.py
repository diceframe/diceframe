"""Revival method identity (ADR-0015 §2).

`revive_character` decided how much HP comes back — 50% / 30% / 10% plus an XP
cost — by comparing the method string against 「法术」 / 「NPC」 / 「自然」, and
`_normalize_revive_method` only recognised Chinese and English spellings of
them. A Japanese or Russian GM command therefore fell through to the default
branch: the healing a revive gives depended on the language it was typed in.

The three methods are mechanics, so they are codes: `spell`, `npc`, `natural`.
The spellings live in `revival_methods.json` (five languages plus the legacy
Chinese values older saves and prompts carry) for the same reason as the item
and difficulty tables: it is data, and the localisation ratchet counts runtime
CJK literals in source.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

SPELL = "spell"
NPC = "npc"
NATURAL = "natural"

_CODES = (SPELL, NPC, NATURAL)
_METHODS_PATH = Path(__file__).with_name("revival_methods.json")


@lru_cache(maxsize=1)
def _spellings() -> dict[str, str]:
    payload = json.loads(_METHODS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{_METHODS_PATH.name} must map spellings to revival codes")
    table: dict[str, str] = {}
    for code, spellings in payload.items():
        if code not in _CODES:
            raise ValueError(f"{_METHODS_PATH.name}: unknown revival code {code!r}")
        if not isinstance(spellings, list) or not spellings:
            raise ValueError(f"{_METHODS_PATH.name}: {code!r} has no spellings")
        for spelling in spellings:
            text = str(spelling).strip().casefold()
            if not text:
                continue
            table[text] = code
    return table


def revival_method(value: object, default: str = SPELL) -> str:
    """Canonical revival code for any known spelling of a revival method.

    An unknown value keeps the historical default (spell) instead of raising:
    the GM command path must still revive the character, and "spell" is what the
    pre-identifier code did for anything it did not recognise.
    """

    text = str(value or "").strip().casefold()
    if not text:
        return default
    return _spellings().get(text, default)