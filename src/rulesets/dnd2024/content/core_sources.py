"""Core SRD monster source contributed by the first-party ruleset bundle.

The bundle's ``srd_monsters.json`` stores catalog entries keyed by ``id``;
content catalogs resolve monsters by ``profile_id``.  This module maps the 180
shipped entries into ``monster`` records with the fixed provenance label
``core:srd`` without rewriting the shipped template.  Both the runtime content
catalog chain and the offline module validator inject this exact source, so
``base: {"source": "core:srd", "kind": "monster", "id": ...}`` resolves the
same way offline and in play.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.rulesets.dnd2024.content.contracts import validate_monster_profile

CORE_SRD_LABEL = "core:srd"
SRD_MONSTER_CATALOG_PATH = (
    Path(__file__).resolve().parents[4]
    / "templates"
    / "rulesets"
    / "dnd2024_srd"
    / "content"
    / "monster_catalogs"
    / "srd_monsters.json"
)


@lru_cache(maxsize=1)
def _core_srd_monster_records() -> dict[str, dict[str, Any]]:
    payload = json.loads(SRD_MONSTER_CATALOG_PATH.read_text(encoding="utf-8"))
    entries = payload.get("entries") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        raise ValueError(f"SRD monster catalog has no entries list: {SRD_MONSTER_CATALOG_PATH}")
    records: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_id = str(entry.get("id") or "").strip()
        if not raw_id:
            continue
        record = {key: value for key, value in entry.items() if key != "id"}
        record["profile_id"] = raw_id
        record["source_ref"] = CORE_SRD_LABEL
        validated = validate_monster_profile(record)
        records[raw_id] = validated
    return records


def core_content_sources() -> list[tuple[str, dict[str, dict[str, Any]]]]:
    """The core content source in the runtime provider's ``(label, records)`` shape."""

    return [(CORE_SRD_LABEL, {"monster": _core_srd_monster_records()})]


__all__ = [
    "CORE_SRD_LABEL",
    "SRD_MONSTER_CATALOG_PATH",
    "core_content_sources",
]
