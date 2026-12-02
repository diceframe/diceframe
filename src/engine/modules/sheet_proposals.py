"""Persisted module slot for in-game character sheet change proposals."""

from __future__ import annotations

from typing import Any

from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    register_module_state,
)

MODULE_NAME = "sheet_proposals"
SCHEMA_VERSION = 1


def fresh() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "proposals": []}


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if raw.get("schema_version") != SCHEMA_VERSION:
        return raw
    proposals = raw.get("proposals")
    if not isinstance(proposals, list):
        proposals = []
    raw["proposals"] = [item for item in proposals if isinstance(item, dict)]
    return raw


def proposals_list(instance: Any) -> list[dict[str, Any]]:
    """Return the persisted proposal list for a GameInstance, or fallback for stubs."""
    modules = getattr(instance, "modules", None)
    if isinstance(modules, dict):
        try:
            slot = get_module_state(instance, MODULE_NAME)
            items = slot.get("proposals")
            if isinstance(items, list):
                return items
        except ModuleStateError:
            pass
    raw = getattr(instance, "sheet_change_proposals", None)
    if not isinstance(raw, list):
        raw = []
        setattr(instance, "sheet_change_proposals", raw)
    return raw


register_module_state(
    ModuleStateSpec(
        name=MODULE_NAME,
        schema_version=SCHEMA_VERSION,
        fresh=fresh,
        ensure=ensure,
    )
)
