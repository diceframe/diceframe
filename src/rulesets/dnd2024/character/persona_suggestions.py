"""Locale-side persona inspiration suggestions for one background.

``background.persona_suggestions`` is display-only content: each of the four
persona slots (personality / ideals / bonds / flaws) maps to a list of short
original suggestion strings.  Nothing here is mechanics or validation -- a
missing, malformed or partial table is simply ignored so a creator can always
type their own persona text.

The rows keep a stable ``original:<background_id>:suggested-characteristics``
source reference; M1 uses original tables only (X4: no SRD 5.1 derivation).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle

#: The four persona slots suggestions may fill, in display order.
SUGGESTION_SLOTS = ("personality", "ideals", "bonds", "flaws")


def persona_suggestions(
    bundle: LoadedRulesetBundle, background_ref: Any,
) -> list[dict[str, str]]:
    """Suggestion rows for one background, empty when the table is absent."""

    raw_ref = str(background_ref or "").strip()
    if not raw_ref:
        return []
    background_id = raw_ref.split(":", 1)[-1].strip()
    if not background_id:
        return []
    background = bundle.get("background", background_id)
    if not isinstance(background, Mapping):
        return []
    raw = background.get("persona_suggestions")
    if not isinstance(raw, Mapping):
        return []
    source_ref = f"original:{background_id}:suggested-characteristics"
    rows: list[dict[str, str]] = []
    for slot in SUGGESTION_SLOTS:
        entries = raw.get(slot)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, str) or not entry.strip():
                continue
            rows.append({
                "slot": slot,
                "text": entry.strip(),
                "source_ref": source_ref,
            })
    return rows
