"""Scene-object reducers and the death/revival hooks that create remains.

A humanoid death materialises a ``remains.corpse`` object at the death site;
the reducer writes it and appends ``dnd2024.scene_object.created`` to the
batch via ``emitted_events`` (same channel as death attunement cleanup), so
no damage producer needs a death branch.  Revival removes every object whose
provenance names the revived actor.  Consumption is an explicit event emitted
by the summon settlement.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from .primitives import actor_kind as _actor_kind
from .reducer_common import (
    EventHandler,
    ReduceContext,
    canonical_actor_character,
)
from .scene_objects import (
    PAUSED_MINUTES,
    PRESERVED_SINCE,
    PRESERVED_UNTIL,
    REMAINS_OBJECT_KINDS,
    actor_location,
    actor_object_id,
    consumed_event,
    created_event,
    normalize_scene_object_record,
    provenance_source,
    removed_event,
    remains_record,
)

SCENE_OBJECT_CREATED = "dnd2024.scene_object.created"
SCENE_OBJECT_CONSUMED = "dnd2024.scene_object.consumed"
SCENE_OBJECT_REMOVED = "dnd2024.scene_object.removed"
SCENE_OBJECT_PRESERVED = "dnd2024.scene_object.preserved"


def _object_store(combat: dict[str, Any]) -> dict[str, Any]:
    store = combat.get("scene_objects")
    if not isinstance(store, dict):
        store = {}
        combat["scene_objects"] = store
    return store


def _reduce_scene_object_created(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    record = normalize_scene_object_record(event.get("object"))
    store = _object_store(combat)
    existing = store.get(record["id"])
    if existing is not None:
        if existing != record:
            raise EventBatchError("scene object id already exists")
        return
    store[record["id"]] = deepcopy(record)


def _reduce_scene_object_consumed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    object_id = str(event.get("object_id") or "")
    consumed_by = str(event.get("consumed_by") or "")
    if not object_id or not consumed_by:
        raise EventBatchError("a consumed scene object needs an object id and consumer")
    store = combat.get("scene_objects")
    record = store.get(object_id) if isinstance(store, dict) else None
    if not isinstance(record, dict):
        raise EventBatchError("scene object does not exist")
    if record.get("state") == "consumed":
        if str(record.get("consumed_by") or "") == consumed_by:
            return
        raise EventBatchError("scene object was already consumed")
    record["state"] = "consumed"
    record["consumed_by"] = consumed_by


def _reduce_scene_object_removed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    object_id = str(event.get("object_id") or "")
    if not object_id:
        return
    store = snapshot["ruleset_state"]["combat"].get("scene_objects")
    if isinstance(store, dict):
        store.pop(object_id, None)


def _reduce_scene_object_preserved(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    object_id = str(event.get("object_id") or "")
    store = combat.get("scene_objects")
    record = store.get(object_id) if isinstance(store, dict) else None
    if not isinstance(record, dict):
        raise EventBatchError("scene object does not exist")
    if record.get("kind") not in REMAINS_OBJECT_KINDS:
        raise EventBatchError("scene object is not a remains")
    if str(record.get("state") or "") != "available":
        raise EventBatchError("scene object is not available")
    values: dict[str, int] = {}
    for key in (PRESERVED_SINCE, PRESERVED_UNTIL, PAUSED_MINUTES):
        value = event.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            raise EventBatchError("scene object preserve state is invalid")
        values[key] = value
    if values[PRESERVED_UNTIL] <= values[PRESERVED_SINCE] or values[PAUSED_MINUTES] < 0:
        raise EventBatchError("scene object preserve state is invalid")
    attrs = record.get("attrs")
    if not isinstance(attrs, dict):
        attrs = {}
        record["attrs"] = attrs
    attrs.update(values)


SCENE_OBJECT_HANDLERS: dict[str, EventHandler] = {
    SCENE_OBJECT_CREATED: _reduce_scene_object_created,
    SCENE_OBJECT_CONSUMED: _reduce_scene_object_consumed,
    SCENE_OBJECT_REMOVED: _reduce_scene_object_removed,
    SCENE_OBJECT_PRESERVED: _reduce_scene_object_preserved,
}


def _character_traits(
    snapshot: dict[str, Any], bundle: Any, kind: str, raw_id: str,
) -> tuple[str, str] | None:
    if kind == "player":
        characters = snapshot.get("characters")
        if not isinstance(characters, dict) or raw_id not in characters:
            return None
    else:
        state = snapshot.get("ruleset_state")
        party = state.get("party") if isinstance(state, dict) else None
        companions = party.get("companions") if isinstance(party, dict) else None
        entry = companions.get(raw_id) if isinstance(companions, dict) else None
        if not isinstance(entry, dict) or not isinstance(entry.get("ruleset_character"), dict):
            return None
    character = canonical_actor_character(snapshot, kind, raw_id)
    identity = character.get("identity")
    identity = identity if isinstance(identity, dict) else {}
    size = str(identity.get("size") or "").lower()
    sources = character.get("sources")
    species_ref = str(
        (sources.get("species_ref") if isinstance(sources, dict) else "")
        or identity.get("species_ref")
        or ""
    )
    species_id = species_ref.removeprefix("species:") if species_ref.startswith("species:") else ""
    creature_type = ""
    if species_id and bundle is not None:
        for row in bundle.list("species"):
            if isinstance(row, dict) and str(row.get("id") or "") == species_id:
                creature_type = str(row.get("creature_type") or "").lower()
                break
    return size, creature_type


def record_remains_on_death(
    snapshot: dict[str, Any], combat: dict[str, Any], bundle: Any, actor_id: str,
) -> dict[str, Any] | None:
    """Materialise one ``remains.corpse`` after a humanoid death.

    Called after the death fact is written; a second hit on the same actor is
    a no-op because the object id already exists.
    """

    kind, raw_id = _actor_kind(str(actor_id))
    if kind == "enemy":
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, dict):
            return None
        size = str(enemy.get("size") or "").lower()
        creature_type = str(enemy.get("creature_type") or "").lower()
    elif kind in {"player", "companion"}:
        traits = _character_traits(snapshot, bundle, kind, raw_id)
        if traits is None:
            return None
        size, creature_type = traits
    else:
        return None
    if creature_type != "humanoid":
        return None
    object_id = actor_object_id(str(actor_id))
    store = combat.get("scene_objects")
    if isinstance(store, dict) and object_id in store:
        return None
    location = actor_location(combat, str(actor_id))
    if location is None:
        return None
    record = remains_record(str(actor_id), location, size=size)
    _object_store(combat)[object_id] = record
    event = created_event(record)
    snapshot.setdefault("emitted_events", []).append(event)
    return event


def remove_remains_on_revive(snapshot: dict[str, Any], actor_id: str) -> list[dict[str, Any]]:
    """Remove every object sourced from ``actor_id`` when that actor revives."""

    combat = snapshot["ruleset_state"].get("combat")
    if not isinstance(combat, dict):
        return []
    store = combat.get("scene_objects")
    if not isinstance(store, dict):
        return []
    events: list[dict[str, Any]] = []
    for object_id in sorted(list(store)):
        record = store.get(object_id)
        if isinstance(record, dict) and provenance_source(record) == str(actor_id):
            store.pop(object_id, None)
            event = removed_event(object_id, "revived")
            snapshot.setdefault("emitted_events", []).append(event)
            events.append(event)
    return events


__all__ = [
    "SCENE_OBJECT_CONSUMED",
    "SCENE_OBJECT_CREATED",
    "SCENE_OBJECT_HANDLERS",
    "SCENE_OBJECT_PRESERVED",
    "SCENE_OBJECT_REMOVED",
    "record_remains_on_death",
    "remove_remains_on_revive",
]
