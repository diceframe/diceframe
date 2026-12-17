"""Compatibility re-export for revive semantics.

The revive spell family used to be settled by the exploration engine only.
Out-of-combat casting now settles through the field engine, so the single
implementation lives in :mod:`src.rulesets.dnd2024.field.revive`.
"""

from __future__ import annotations

from src.rulesets.dnd2024.field.revive import (
    IMPLEMENTED_CLEANSES,
    IMPLEMENTED_KEYS,
    REVIVE_SEMANTICS,
    UNSUPPORTED_MESSAGE,
    is_fully_implemented,
    revive_definition,
    revive_events,
)

__all__ = [
    "IMPLEMENTED_CLEANSES",
    "IMPLEMENTED_KEYS",
    "REVIVE_SEMANTICS",
    "UNSUPPORTED_MESSAGE",
    "is_fully_implemented",
    "revive_definition",
    "revive_events",
]
