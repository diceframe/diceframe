"""Difficulty identity (ADR-0015 §2).

A table's difficulty is an identity, and today it is persisted as the *Chinese
display string* ("轻松" / "标准" / "硬核") — the WebUI sends those too. Two
modules compared those strings literally (`npc_state_applier` scaling NPC HP,
`round_effects` gating the hardcore rules), so any spelling the code did not
know about silently meant "standard": a locale-dependent mechanic.

This module is the single place that turns any known spelling into the code.
It is deliberately read-side only: the stored value is untouched, legacy saves
keep working, and both spellings are accepted on write. Moving the persisted
field itself to codes needs a schema bump plus a frontend change, which is a
separate, explicit decision — not something a reader should do implicitly.

The spellings live in `difficulty_names.json`, not in this module: they are
legacy/compat data (every language the field has ever been written in), and the
localisation ratchet counts runtime CJK literals in source.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

EASY = "easy"
STANDARD = "standard"
HARD = "hard"

_NAMES_PATH = Path(__file__).with_name("difficulty_names.json")


@lru_cache(maxsize=1)
def _spellings() -> dict[str, str]:
    payload = json.loads(_NAMES_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{_NAMES_PATH.name} must map spellings to difficulty codes")
    spellings: dict[str, str] = {}
    for spelling, code in payload.items():
        value = str(code or "")
        if value not in {EASY, STANDARD, HARD}:
            raise ValueError(f"{_NAMES_PATH.name}: {spelling!r} maps to unknown code {value!r}")
        spellings[str(spelling).strip()] = value
        spellings[str(spelling).strip().casefold()] = value
    return spellings


def difficulty_code(value: object, default: str = STANDARD) -> str:
    """Canonical difficulty code for any known spelling.

    An unknown value falls back to ``default`` rather than raising: difficulty is
    read on hot paths (every check, every NPC) and an unrecognised spelling must
    not break a round. "Standard" is the same assumption ``game_config.fresh()``
    makes for a new game, so an unknown value behaves like a new table.
    """

    text = str(value or "").strip()
    if not text:
        return default
    return _spellings().get(text, _spellings().get(text.casefold(), default))