"""Display name → canonical item identity as *data* (ADR-0015 §2/§3).

The mapping is the same one `src.compat.item_names` exposes. It is loaded here
as well because the ruleset layer is forbidden to import `src.compat`
(`tests/architecture/test_dependencies.py`), and the D&D 2024 reconciler needs
it as its old-save fallback. One data file, two faces:

* `src.engine.item_names` — the mechanics face (rulesets, engine consumers);
* `src.compat.item_names`  — the compat face (legacy saves, webui boundaries).

Keeping the aliases in JSON rather than in a module is deliberate: they are five
languages of data, and the localisation ratchet counts runtime CJK literals in
Python source.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_ALIAS_PATH = Path(__file__).with_name("item_names.json")


@lru_cache(maxsize=1)
def _aliases() -> dict[str, str]:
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


def item_name_aliases() -> dict[str, str]:
    """A copy of the display → canonical key table."""

    return dict(_aliases())


def canonical_item_key(name: object) -> str:
    """Canonical key for a known item spelling, else an empty string.

    An empty result means "no identity": callers must not guess one, and the
    persisted `item_key` stays absent rather than being filled with a display
    name.
    """

    return _aliases().get(str(name or "").strip().casefold(), "")
