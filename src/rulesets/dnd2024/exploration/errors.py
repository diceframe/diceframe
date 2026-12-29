"""Exploration-layer error types.

A leaf module on purpose: ``engine`` and every helper it delegates to need to
raise the same error, and defining it in ``engine`` would make each helper
import the engine back. Same shape as ``items/errors.py``.
"""

from __future__ import annotations


class ExplorationIntentError(ValueError):
    """Raised when an exploration intent is structurally or rules invalid.

    ``code`` keeps a stable machine code (such as ``death_time_unknown``)
    through the exploration boundary instead of collapsing to INVALID_INTENT.
    """

    def __init__(self, message: str, *, code: str = "") -> None:
        super().__init__(message)
        self.code = code
