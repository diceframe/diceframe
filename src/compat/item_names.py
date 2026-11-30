"""Display name → canonical item identity (ADR-0015 §2/§3).

Rules consume canonical item keys (`longsword`, `leather_armor`); the names a
player or a legacy save carries are display data in five languages. This module
is the **only** place allowed to translate a display name into an identity,
because the ADR confines that mapping to `src/compat/` — everywhere else a
translated string is not a key.

Why it exists: `WEAPON_DAMAGE` / `ARMOR_LITE` used to be keyed by display names
("长剑" + "longsword" + "ロングソード" hand-added per table). A German or Russian
game therefore missed every hop and fell back to the default damage — a mechanic
that silently changed with the game language.

The table lives in `item_names.json` rather than in this file for two reasons:
it is data, and the localisation ratchet counts runtime CJK literals in Python
source — mapping 251 spellings is not debt to pay down.

Resolution order for callers:

1. an explicit `item_key` / canonical key hits the canonical tables directly;
2. otherwise the display spelling is looked up here (casefolded);
3. otherwise there is no identity — callers keep their previous fallback.

Adding a language is a data change to the JSON, not a code change elsewhere.
"""

from __future__ import annotations

import json
from pathlib import Path

_ALIAS_PATH = Path(__file__).with_name("item_names.json")


def _load_aliases() -> dict[str, str]:
    payload = json.loads(_ALIAS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{_ALIAS_PATH.name} must map display names to canonical keys")
    aliases: dict[str, str] = {}
    for alias, key in payload.items():
        # Fail fast on a table that would invent a dead identity: the target
        # must be a lowercase ASCII identifier, never a translated name.
        if not isinstance(key, str) or not key or not key.isascii() or key != key.casefold().strip() or " " in key:
            raise ValueError(f"{_ALIAS_PATH.name}: {alias!r} maps to a non-canonical key {key!r}")
        aliases[str(alias).casefold()] = key
    return aliases


#: Display spelling (casefolded) → canonical key.
ITEM_NAME_ALIASES: dict[str, str] = _load_aliases()


def canonical_item_key(name: object) -> str:
    """Canonical key for a known item spelling, else an empty string.

    An empty result means "no identity": callers must not guess one, and the
    persisted `item_key` stays absent rather than being filled with a display
    name.
    """

    return ITEM_NAME_ALIASES.get(str(name or "").strip().casefold(), "")