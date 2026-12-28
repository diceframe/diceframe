"""Reducer handlers for the Rock Gnome's clockwork devices (Gnomish Lineage).

Devices live on the canonical character (``ruleset_character.clockwork_devices``)
so an eight-hour device crosses fights and rests; the creation and dismantling
events are the only writers.  Activation is audit-only (the reproduced effect is
narrative) and is listed among the reducer's no-op events.
"""

from __future__ import annotations

from typing import Any

from src.rulesets.events import EventBatchError

from .primitives import actor_kind
from .reducer_common import EventHandler, ReduceContext, canonical_actor_character

CLOCKWORK_DEVICE_CREATED = "dnd2024.clockwork_device.created"
CLOCKWORK_DEVICE_DISMANTLED = "dnd2024.clockwork_device.dismantled"

#: Event fields copied verbatim onto the stored record (plus ``id``).
_RECORD_FIELDS = (
    "effect", "option", "created_at", "expires_at", "armor_class",
    "hit_points", "size", "source_ref",
)


def _device_store(character: dict[str, Any]) -> dict[str, Any]:
    raw = character.get("clockwork_devices")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise EventBatchError("clockwork_devices is not an object")
    return raw


def _reduce_device_created(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    kind, raw_id = actor_kind(str(event.get("actor_id") or ""))
    if kind not in {"player", "companion"}:
        raise EventBatchError("only a player or companion can create a clockwork device")
    character = canonical_actor_character(snapshot, kind, raw_id)
    device_id = str(event.get("device_id") or "")
    if not device_id:
        raise EventBatchError("a clockwork device needs an id")
    store = _device_store(character)
    record = {"id": device_id, **{key: event.get(key) for key in _RECORD_FIELDS}}
    existing = store.get(device_id)
    if existing is not None:
        if existing == record:
            return
        raise EventBatchError("a clockwork device with this id already exists")
    store[device_id] = record
    character["clockwork_devices"] = store


def _reduce_device_dismantled(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    owner_id = str(event.get("owner_id") or event.get("actor_id") or "")
    kind, raw_id = actor_kind(owner_id)
    if kind not in {"player", "companion"}:
        raise EventBatchError("only a player or companion can own a clockwork device")
    character = canonical_actor_character(snapshot, kind, raw_id)
    device_id = str(event.get("device_id") or "")
    if not device_id:
        return
    store = _device_store(character)
    store.pop(device_id, None)
    if store:
        character["clockwork_devices"] = store
    else:
        character.pop("clockwork_devices", None)


CLOCKWORK_HANDLERS: dict[str, EventHandler] = {
    CLOCKWORK_DEVICE_CREATED: _reduce_device_created,
    CLOCKWORK_DEVICE_DISMANTLED: _reduce_device_dismantled,
}

__all__ = [
    "CLOCKWORK_DEVICE_CREATED",
    "CLOCKWORK_DEVICE_DISMANTLED",
    "CLOCKWORK_HANDLERS",
]
