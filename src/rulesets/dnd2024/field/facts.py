"""Scene facts: GM write intents, settlement, reducer, expiry and view.

Shape validation lives in ``field/facts_schema.py``; this module owns the
intent -> event -> reducer flow and the read-side projections.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.events import EventBatchError

from ..combat.light import LIGHT_TIERS
from ..combat.primitives import CombatIntentError
from .facts_schema import (
    DEFAULT_SCENE_ID,
    DICT_FACT_KINDS,
    SCENE_INTENT_TYPES,
    SceneFactError,
    active_scene_id,
    normalize_scene_action,
)
from .facts_read import check_suggestions, merged_light_sources

def validate_scene_intent(
    instance: Any, intent: Any, *, submitted_by: str, gm_uid: str,
) -> dict[str, Any]:
    """Validate one GM scene-fact intent and return its normalized action."""

    if not isinstance(intent, Mapping):
        raise CombatIntentError("intent must be an object")
    if not str(gm_uid or "") or str(submitted_by or "") != str(gm_uid or ""):
        raise CombatIntentError("only the GM can write scene facts")
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat") if isinstance(state, dict) else None
    if isinstance(combat, Mapping) and str(combat.get("status") or "") == "active":
        raise CombatIntentError(
            "scene facts cannot be changed while combat is active; "
            "use the combat board controls during a fight"
        )
    intent_id = str(intent.get("intent_id") or "").strip()
    if not intent_id or len(intent_id) > 120:
        raise CombatIntentError("intent_id is required and must be at most 120 characters")
    expected = intent.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int):
        raise CombatIntentError("expected_version must be an integer")
    current = int((state or {}).get("version", 0) or 0)
    if expected != current:
        raise CombatIntentError(
            f"state version conflict: expected {expected}, current {current}"
        )
    return normalize_scene_action(
        instance, intent, default_scene_id=active_scene_id(state),
    )


def scene_intent_events(
    instance: Any, intent: Mapping[str, Any], *, clock_minutes: int,
) -> list[dict[str, Any]]:
    """The single fact event for a validated scene intent."""

    del clock_minutes
    state = ruleset_runtime.read_state(instance)
    action = normalize_scene_action(
        instance, intent, default_scene_id=active_scene_id(state),
    )
    if action["type"] == "scene.fact.clear":
        return [{
            "type": "dnd2024.scene.fact_cleared",
            "scene_id": action["scene_id"],
            "fact_kind": action["fact_kind"],
            "fact_id": action["fact_id"],
            "reason": action["reason"],
        }]
    return [{
        "type": "dnd2024.scene.fact_set",
        "scene_id": action["scene_id"],
        "fact_kind": action["fact_kind"],
        "fact_id": action["fact_id"],
        "value": action["value"],
        "label": action["label"],
        "visibility": action["visibility"],
    }]


def reduce_scene_event(snapshot: dict[str, Any], event: Mapping[str, Any]) -> bool:
    """Apply one ``dnd2024.scene.*`` event to the state snapshot."""

    event_type = str(event.get("type") or "")
    state = snapshot.get("ruleset_state")
    if not isinstance(state, dict):
        raise EventBatchError("ruleset_state is not an object")
    scenes = state.get("scenes")
    if event_type == "dnd2024.scene.fact_set":
        if not isinstance(scenes, dict):
            scenes = {}
            state["scenes"] = scenes
        scene_id = str(event.get("scene_id") or DEFAULT_SCENE_ID)
        scene = scenes.get(scene_id)
        if not isinstance(scene, dict):
            scene = {"id": scene_id, "label": "", "facts": {}}
            scenes[scene_id] = scene
        label = str(event.get("label") or "")
        if label:
            scene["label"] = label
        for other_id, other in scenes.items():
            if isinstance(other, dict):
                other["active"] = other_id == scene_id
        facts = scene.get("facts")
        if not isinstance(facts, dict):
            facts = {}
            scene["facts"] = facts
        kind = str(event.get("fact_kind") or "")
        if kind in DICT_FACT_KINDS:
            bucket = facts.get(kind)
            if not isinstance(bucket, dict):
                bucket = {}
                facts[kind] = bucket
            fact_id = str(event.get("fact_id") or "")
            if not fact_id:
                raise EventBatchError("scene.fact_set needs a fact id for stored facts")
            bucket[fact_id] = deepcopy(event.get("value") or {})
        else:
            facts[kind] = deepcopy(event.get("value") or {})
        return True
    if event_type == "dnd2024.scene.fact_cleared":
        if not isinstance(scenes, dict):
            return True
        scene = scenes.get(str(event.get("scene_id") or DEFAULT_SCENE_ID))
        if not isinstance(scene, dict):
            return True
        facts = scene.get("facts")
        if not isinstance(facts, dict):
            return True
        kind = str(event.get("fact_kind") or "")
        fact_id = str(event.get("fact_id") or "")
        if kind in DICT_FACT_KINDS:
            bucket = facts.get(kind)
            if isinstance(bucket, dict):
                if fact_id:
                    bucket.pop(fact_id, None)
                else:
                    facts.pop(kind, None)
                if isinstance(facts.get(kind), dict) and not facts[kind]:
                    facts.pop(kind, None)
        else:
            facts.pop(kind, None)
        return True
    return False


def _active_scene_id(scenes: Mapping[str, Any]) -> str:
    for scene_id, scene in scenes.items():
        if isinstance(scene, Mapping) and scene.get("active") is True:
            return str(scene_id)
    if DEFAULT_SCENE_ID in scenes:
        return DEFAULT_SCENE_ID
    for scene_id in scenes:
        return str(scene_id)
    return ""


def scene_light_projection(state: Mapping[str, Any] | None) -> dict[str, Any]:
    """The active scene's light facts as a combat-owned light projection.

    Combat light readers (``lit_cells`` / ``combat_ambient``) only receive the
    ``combat`` dict, while scene facts live beside it in
    ``ruleset_state["scenes"]``.  The combat reducer freezes this projection
    into ``combat["scene_light"]`` at ``combat.start`` and re-syncs it whenever
    a scene event reduces, so every pure light query keeps its signature.

    Only light facts are mirrored: ``ambient_light`` becomes ``ambient`` (a
    tier or ``None``) and every ``light_sources`` row is copied under its id.
    Rows without a usable position stay in the projection; the light reader
    decides whether an anchor resolves to a seat.
    """

    scenes = state.get("scenes") if isinstance(state, Mapping) else None
    if not isinstance(scenes, Mapping) or not scenes:
        return {"ambient": None, "sources": {}}
    scene = scenes.get(_active_scene_id(scenes))
    facts = scene.get("facts") if isinstance(scene, Mapping) else None
    if not isinstance(facts, Mapping):
        return {"ambient": None, "sources": {}}
    ambient = None
    ambient_row = facts.get("ambient_light")
    if isinstance(ambient_row, Mapping) and ambient_row.get("level") in LIGHT_TIERS:
        ambient = str(ambient_row["level"])
    sources: dict[str, Any] = {}
    lights = facts.get("light_sources")
    if isinstance(lights, Mapping):
        for key, light in lights.items():
            if isinstance(light, Mapping):
                sources[str(key)] = deepcopy(dict(light))
    return {
        "ambient": ambient, "sources": sources,
        **({"ambient_visibility": "gm"} if ambient and ambient_row.get("visibility") == "gm" else {}),
    }


def sync_scene_light(state: dict[str, Any]) -> None:
    """Re-project scene light facts into an active combat, or drop the key.

    An empty projection removes ``combat["scene_light"]`` so a fight without
    any scene light facts keeps exactly the state shape it always had.
    """

    combat = state.get("combat") if isinstance(state, dict) else None
    if not isinstance(combat, dict) or str(combat.get("status") or "") != "active":
        return
    projection = scene_light_projection(state)
    if projection["ambient"] is None and not projection["sources"]:
        combat.pop("scene_light", None)
        return
    combat["scene_light"] = projection


def scene_fact_expiry_events(
    state: Mapping[str, Any], now_minutes: int,
) -> list[dict[str, Any]]:
    """Cleared events for timed stored facts whose deadline has passed."""

    scenes = state.get("scenes") if isinstance(state, Mapping) else None
    if not isinstance(scenes, Mapping):
        return []
    events: list[dict[str, Any]] = []
    for scene_id, scene in scenes.items():
        if not isinstance(scene, Mapping):
            continue
        facts = scene.get("facts")
        if not isinstance(facts, Mapping):
            continue
        for fact_kind in DICT_FACT_KINDS:
            bucket = facts.get(fact_kind)
            if not isinstance(bucket, Mapping):
                continue
            for fact_id, row in bucket.items():
                if not isinstance(row, Mapping):
                    continue
                expires = row.get("expires_at_minute")
                if (
                    isinstance(expires, int)
                    and not isinstance(expires, bool)
                    and now_minutes >= expires
                ):
                    events.append({
                        "type": "dnd2024.scene.fact_cleared",
                        "scene_id": str(scene_id),
                        "fact_kind": fact_kind,
                        "fact_id": str(fact_id),
                        "reason": "expired",
                    })
    return events


def scene_facts_view(
    state: Mapping[str, Any] | None, *, viewer_is_gm: bool = False,
) -> dict[str, Any]:
    """The active scene's facts as one viewer may see them."""

    scenes = state.get("scenes") if isinstance(state, Mapping) else None
    if not isinstance(scenes, Mapping) or not scenes:
        return {"scene_id": DEFAULT_SCENE_ID, "label": "", "facts": {}}
    scene_id = active_scene_id(state)
    scene = scenes.get(scene_id) if isinstance(scenes.get(scene_id), Mapping) else {}
    facts = deepcopy(dict(scene.get("facts") or {}))
    if not viewer_is_gm:
        for kind in ("ambient_light", "discovery_dc"):
            row = facts.get(kind)
            if isinstance(row, Mapping) and str(row.get("visibility") or "") == "gm":
                facts.pop(kind, None)
        for kind in DICT_FACT_KINDS:
            bucket = facts.get(kind)
            if not isinstance(bucket, Mapping):
                continue
            kept = {
                key: value for key, value in bucket.items()
                if not (
                    isinstance(value, Mapping)
                    and str(value.get("visibility") or "") == "gm"
                )
            }
            if kept:
                facts[kind] = deepcopy(kept)
            else:
                facts.pop(kind, None)
    return {
        "scene_id": scene_id,
        "label": str(scene.get("label") or ""),
        "facts": facts,
    }


def end_adjudication_scene_facts(
    snapshot: Mapping[str, Any], adjudication_id: str,
) -> None:
    """Drop the scene facts one concentration adjudication cast left behind.

    The rows carry the ``adjudication_id`` of the cast, so an early end of
    concentration removes them during the same reduction step, mirroring
    ``_end_adjudication_long_effects``.  No ``scene.fact_cleared`` event is
    appended: the stream already carries ``concentration.ended`` and replaying
    it must land on the same state.
    """

    target_id = str(adjudication_id or "")
    if not target_id:
        return
    state = snapshot.get("ruleset_state")
    if not isinstance(state, dict):
        return
    scenes = state.get("scenes")
    if not isinstance(scenes, dict):
        return
    for scene in scenes.values():
        if not isinstance(scene, dict):
            continue
        facts = scene.get("facts")
        if not isinstance(facts, dict):
            continue
        for kind in ("object_effects", "area_effects"):
            bucket = facts.get(kind)
            if not isinstance(bucket, dict):
                continue
            for fact_id, row in list(bucket.items()):
                if (
                    isinstance(row, dict)
                    and str(row.get("adjudication_id") or "") == target_id
                ):
                    bucket.pop(fact_id, None)
            if not bucket:
                facts.pop(kind, None)


__all__ = [
    "DEFAULT_SCENE_ID",
    "DICT_FACT_KINDS",
    "SCENE_INTENT_TYPES",
    "SceneFactError",
    "check_suggestions",
    "end_adjudication_scene_facts",
    "merged_light_sources",
    "reduce_scene_event",
    "scene_fact_expiry_events",
    "scene_facts_view",
    "scene_intent_events",
    "scene_light_projection",
    "sync_scene_light",
    "validate_scene_intent",
]
