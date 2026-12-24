"""Minimal scene-object carrier: addressable battlefield props.

S0-SUMMON S5 only materialises ``remains.*`` objects (one per humanoid death)
so *Animate Dead* / *Create Undead* can target a corpse instead of reading the
enemy record.  The carrier is deliberately thin: an object has an id, a kind,
a location, a provenance string, a few attrs and an availability state.  It
is not an actor -- no initiative, HP, grid footprint or condition bucket.

Walls, doors, terrain, light and spell zones stay in their existing geometry
primitives; only targetable/consumable objects belong here.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from .spatial import is_grid

#: Object kinds this slice knows how to store.  A future kind extends this
#: closed set together with its own payload rules.
REMAINS_OBJECT_KINDS = frozenset({
    "remains.corpse", "remains.bones", "remains.other",
})
OBJECT_STATES = frozenset({"available", "consumed"})
#: Top-level fields one stored scene-object record may carry.
SCENE_OBJECT_FIELDS = frozenset({
    "id", "kind", "location", "size", "provenance", "attrs", "state",
    "consumed_by",
})
SCENE_OBJECT_REQUIRED = frozenset({
    "id", "kind", "location", "size", "provenance", "attrs", "state",
})


def actor_object_id(actor_id: str) -> str:
    """The stable object id for the remains left behind by ``actor_id``."""

    return f"remains:{actor_id}"


def object_remains_kind(kind: str) -> str:
    """``"corpse"`` / ``"bones"`` / ``"other"`` for a ``remains.*`` object."""

    text = str(kind or "")
    return text[len("remains."):] if text.startswith("remains.") else ""


def provenance_source(record: Mapping[str, Any]) -> str:
    """The actor id named by ``defeated:<actor_id>``, or ``""``."""

    provenance = str(record.get("provenance") or "")
    return provenance[len("defeated:"):] if provenance.startswith("defeated:") else ""


def actor_location(combat: Mapping[str, Any], actor_id: str) -> dict[str, Any] | None:
    """The object location matching where ``actor_id`` stands, or ``None``."""

    if is_grid(combat):
        spatial = combat.get("spatial_position")
        position = spatial.get(actor_id) if isinstance(spatial, Mapping) else None
        if not isinstance(position, Mapping):
            return None
        return {"cell": {
            "x": int(position.get("x", 0) or 0),
            "y": int(position.get("y", 0) or 0),
        }}
    positions = combat.get("positions")
    if not isinstance(positions, Mapping) or actor_id not in positions:
        return None
    return {"position": int(positions.get(actor_id, 0) or 0)}


def remains_record(
    actor_id: str, location: Mapping[str, Any], *, size: str,
) -> dict[str, Any]:
    """The record a humanoid death leaves on the battlefield."""

    return {
        "id": actor_object_id(actor_id),
        "kind": "remains.corpse",
        "location": deepcopy(dict(location)),
        "size": str(size or "").lower(),
        "provenance": f"defeated:{actor_id}",
        "attrs": {"creature_type": "humanoid"},
        "state": "available",
    }


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _normalize_location(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or len(raw) != 1:
        raise EventBatchError("scene object location is invalid")
    if "cell" in raw:
        cell = raw.get("cell")
        if not isinstance(cell, Mapping) or set(cell) != {"x", "y"}:
            raise EventBatchError("scene object location is invalid")
        x, y = cell.get("x"), cell.get("y")
        if not _is_int(x) or not _is_int(y):
            raise EventBatchError("scene object location is invalid")
        return {"cell": {"x": x, "y": y}}
    if "position" in raw:
        position = raw.get("position")
        if not _is_int(position):
            raise EventBatchError("scene object location is invalid")
        return {"position": position}
    raise EventBatchError("scene object location is invalid")


def normalize_scene_object_record(raw: Any) -> dict[str, Any]:
    """Validate one stored scene-object record; refuse malformed payloads."""

    if not isinstance(raw, Mapping):
        raise EventBatchError("scene object record is invalid")
    if set(raw) - SCENE_OBJECT_FIELDS or not SCENE_OBJECT_REQUIRED <= set(raw):
        raise EventBatchError("scene object record is invalid")
    object_id = raw.get("id")
    kind = raw.get("kind")
    size = raw.get("size")
    provenance = raw.get("provenance")
    attrs = raw.get("attrs")
    state = raw.get("state")
    if not isinstance(object_id, str) or not object_id:
        raise EventBatchError("scene object record is invalid")
    if not isinstance(kind, str) or kind not in REMAINS_OBJECT_KINDS:
        raise EventBatchError("scene object record is invalid")
    if not isinstance(size, str):
        raise EventBatchError("scene object record is invalid")
    if not isinstance(provenance, str) or not provenance:
        raise EventBatchError("scene object record is invalid")
    if not isinstance(attrs, Mapping):
        raise EventBatchError("scene object record is invalid")
    if state not in OBJECT_STATES:
        raise EventBatchError("scene object record is invalid")
    normalized: dict[str, Any] = {
        "id": object_id,
        "kind": kind,
        "location": _normalize_location(raw.get("location")),
        "size": size,
        "provenance": provenance,
        "attrs": deepcopy(dict(attrs)),
        "state": state,
    }
    consumed_by = raw.get("consumed_by")
    if state == "consumed":
        if not isinstance(consumed_by, str) or not consumed_by:
            raise EventBatchError("scene object record is invalid")
        normalized["consumed_by"] = consumed_by
    elif "consumed_by" in raw:
        raise EventBatchError("scene object record is invalid")
    return normalized


def available_scene_objects(combat: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every available object as a detached record, sorted by id."""

    store = combat.get("scene_objects")
    if not isinstance(store, Mapping):
        return []
    records = [
        deepcopy(dict(record)) for record in store.values()
        if isinstance(record, Mapping) and record.get("state") == "available"
    ]
    return sorted(records, key=lambda record: str(record.get("id") or ""))


def public_scene_objects(combat: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Presentation-safe rows for the gameplay view (no state/provenance)."""

    return [
        {key: record[key] for key in ("id", "kind", "location", "size", "attrs")}
        for record in available_scene_objects(combat)
    ]


def created_event(record: Mapping[str, Any]) -> dict[str, Any]:
    return {"type": "dnd2024.scene_object.created", "object": deepcopy(dict(record))}


def consumed_event(object_id: str, consumed_by: str) -> dict[str, Any]:
    return {
        "type": "dnd2024.scene_object.consumed",
        "object_id": str(object_id),
        "consumed_by": str(consumed_by),
    }


def removed_event(object_id: str, reason: str) -> dict[str, Any]:
    return {
        "type": "dnd2024.scene_object.removed",
        "object_id": str(object_id),
        "reason": str(reason),
    }


__all__ = [
    "OBJECT_STATES",
    "REMAINS_OBJECT_KINDS",
    "SCENE_OBJECT_FIELDS",
    "SCENE_OBJECT_REQUIRED",
    "actor_location",
    "actor_object_id",
    "available_scene_objects",
    "consumed_event",
    "created_event",
    "normalize_scene_object_record",
    "object_remains_kind",
    "provenance_source",
    "public_scene_objects",
    "remains_record",
    "removed_event",
]
