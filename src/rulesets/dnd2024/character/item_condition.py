"""Broken condition for owned item instances (D&D 2024 narrative damage).

A broken item stays on its owner's sheet but **cannot be equipped** until it is
repaired.  The state lives on the canonical per-instance map
``equipment.item_state[instance_id]`` next to charges and permanent-effect
marks, and is mirrored onto the live inventory/equipment row as ``broken:
True`` so generic equipment entry points can refuse it without reading
ruleset internals.

This is a single flag, not a durability ladder: the rules define no generic
penalty number, so "broken" means exactly "cannot be equipped" (and anything
that is currently worn is unequipped first).  Repair and combination knowledge
lives in item descriptions for the GM; there is no automatic recipe engine.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

#: ``equipment.item_state[instance_id]`` keys owned by this module.
BROKEN_KEY = "broken"
BROKEN_REASON_KEY = "broken_reason"

_ITEM_BUCKETS = ("inventory", "equipment")


def _item_state(canonical: Mapping[str, Any]) -> Mapping[str, Any] | None:
    equipment = canonical.get("equipment")
    if not isinstance(equipment, Mapping):
        return None
    state = equipment.get("item_state")
    return state if isinstance(state, Mapping) else None


def is_instance_broken(canonical: Mapping[str, Any], instance_id: str) -> bool:
    """Whether the canonical instance is currently marked broken."""

    state = _item_state(canonical)
    if state is None or not instance_id:
        return False
    entry = state.get(instance_id)
    return isinstance(entry, Mapping) and entry.get(BROKEN_KEY) is True


def broken_reason(canonical: Mapping[str, Any], instance_id: str) -> str:
    state = _item_state(canonical)
    if state is None or not instance_id:
        return ""
    entry = state.get(instance_id)
    if not isinstance(entry, Mapping) or entry.get(BROKEN_KEY) is not True:
        return ""
    return str(entry.get(BROKEN_REASON_KEY) or "")


def mark_instance_broken(
    canonical: dict[str, Any], instance_id: str, reason: str = "",
) -> bool:
    """Mark canonical instance ``instance_id`` broken; idempotent."""

    instance_id = str(instance_id or "").strip()
    if not instance_id:
        return False
    equipment = canonical.get("equipment")
    if equipment is None:
        equipment = {}
        canonical["equipment"] = equipment
    if not isinstance(equipment, dict):
        return False
    state_map = equipment.get("item_state")
    if state_map is None:
        state_map = {}
        equipment["item_state"] = state_map
    if not isinstance(state_map, dict):
        return False
    entry = state_map.get(instance_id)
    if entry is None:
        entry = {}
        state_map[instance_id] = entry
    if not isinstance(entry, dict):
        return False
    changed = False
    if entry.get(BROKEN_KEY) is not True:
        entry[BROKEN_KEY] = True
        changed = True
    text = str(reason or "").strip()
    if text:
        if entry.get(BROKEN_REASON_KEY) != text:
            entry[BROKEN_REASON_KEY] = text
            changed = True
    return changed


def clear_instance_broken(canonical: dict[str, Any], instance_id: str) -> bool:
    """Clear a canonical broken mark; idempotent and shape-preserving."""

    instance_id = str(instance_id or "").strip()
    if not instance_id:
        return False
    equipment = canonical.get("equipment")
    if not isinstance(equipment, dict):
        return False
    state_map = equipment.get("item_state")
    if not isinstance(state_map, dict):
        return False
    entry = state_map.get(instance_id)
    if not isinstance(entry, dict):
        return False
    changed = False
    if BROKEN_KEY in entry:
        entry.pop(BROKEN_KEY, None)
        changed = True
    if BROKEN_REASON_KEY in entry:
        entry.pop(BROKEN_REASON_KEY, None)
        changed = True
    if not entry and changed:
        state_map.pop(instance_id, None)
        if not state_map and equipment.get("item_state") is state_map:
            equipment.pop("item_state", None)
    return changed


def _sync_live_row(row: Any, broken: bool, reason: str) -> bool:
    if not isinstance(row, dict):
        return False
    changed = False
    if broken:
        if row.get(BROKEN_KEY) is not True:
            row[BROKEN_KEY] = True
            changed = True
        if reason:
            if row.get(BROKEN_REASON_KEY) != reason:
                row[BROKEN_REASON_KEY] = reason
                changed = True
        elif BROKEN_REASON_KEY in row:
            row.pop(BROKEN_REASON_KEY, None)
            changed = True
    else:
        for key in (BROKEN_KEY, BROKEN_REASON_KEY):
            if key in row:
                row.pop(key, None)
                changed = True
    return changed


def sync_live_row_conditions(
    sheet: Mapping[str, Any],
    *,
    cleared_instance_ids: Collection[str] = (),
) -> bool:
    """Mirror canonical broken marks onto the live inventory/equipment rows.

    Narrative rows without ``item_ref`` keep their own live ``broken`` flag
    during ordinary reconciliation unless they have a canonical entry (e.g.
    ``broken: False``) or are explicitly listed in ``cleared_instance_ids``
    (e.g. after ``clear_instance_broken`` removed the now-empty canonical entry).
    """

    canonical = sheet.get("ruleset_character")
    if not isinstance(canonical, Mapping):
        return False
    state = _item_state(canonical)
    cleared = {str(item) for item in cleared_instance_ids if item}
    changed = False
    for bucket in _ITEM_BUCKETS:
        rows = sheet.get(bucket)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            instance_id = str(row.get("instance_id") or "")
            if not instance_id:
                continue
            entry = state.get(instance_id) if state is not None else None
            if entry is None and not row.get("item_ref") and instance_id not in cleared:
                # Narrative inventory rows keep their own broken flag unless repaired.
                continue
            broken = isinstance(entry, Mapping) and entry.get(BROKEN_KEY) is True
            reason = (
                str(entry.get(BROKEN_REASON_KEY) or "")
                if broken and isinstance(entry, Mapping) else ""
            )
            if _sync_live_row(row, broken, reason):
                changed = True
    return changed


__all__ = [
    "BROKEN_KEY",
    "BROKEN_REASON_KEY",
    "broken_reason",
    "clear_instance_broken",
    "is_instance_broken",
    "mark_instance_broken",
    "sync_live_row_conditions",
]
