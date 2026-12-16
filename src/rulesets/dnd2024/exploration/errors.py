"""Exploration-layer error types.

A leaf module on purpose: ``engine`` and every helper it delegates to need to
raise the same error, and defining it in ``engine`` would make each helper
import the engine back. Same shape as ``items/errors.py``.
"""

from __future__ import annotations


class ExplorationIntentError(ValueError):
    """Raised when an exploration intent is structurally or rules invalid."""
