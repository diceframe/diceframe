"""Prepare the private part of a resolved adventure before publishing a new run."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from src.engine.modules import investigation


def prepare_investigation(instance: Any, block: dict) -> dict:
    candidate = SimpleNamespace(modules={})
    if block.get("catalog"):
        investigation.require_writable(instance)
        investigation.register_catalog(candidate, block["catalog"])
    # These are initial conditions, not the first turn's reversible edits.
    for slot in candidate.modules.values():
        slot["_before_round"] = None
    return candidate.modules
