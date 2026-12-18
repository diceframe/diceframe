"""Where a spell is cast from and who perceives it (Gaze of Two Minds).

One resolver for validation, settlement and projection.  While the caster
holds the link condition, a cast perceives through the linked creature's
senses; when the intent names that creature as ``origin_actor_id``, every
positional fact (range, walls, cover, areas, teleports, pushes) moves to the
linked creature's space.  The caster remains the actor, the spell's owner and
the holder of every condition.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .check_modes import sense_declarations
from .primitives import (
    CombatIntentError,
    GAZE_OF_TWO_MINDS_CONDITION,
    GAZE_OF_TWO_MINDS_FEATURE,
)


@dataclass(frozen=True, slots=True)
class SpellOrigin:
    caster_id: str
    space_id: str
    observer_id: str
    origin_actor_id: str = ""
    space: dict[str, Any] | None = None
    observer: dict[str, Any] | None = None

    @property
    def uses_origin(self) -> bool:
        return bool(self.origin_actor_id)


def link_state(actor: Mapping[str, Any]) -> dict[str, Any] | None:
    """The active Gaze of Two Minds link on this actor, or ``None``."""

    conditions = actor.get("conditions")
    if not isinstance(conditions, dict):
        return None
    link = conditions.get(GAZE_OF_TWO_MINDS_CONDITION)
    if not isinstance(link, dict):
        return None
    linked = str(link.get("linked_actor_id") or "")
    if not linked:
        return None
    return {"linked_actor_id": linked}


def _view(
    engine: Any, instance: Any, combat: dict[str, Any], actor_id: str,
) -> dict[str, Any] | None:
    try:
        return engine._actor_view(instance, combat, actor_id)
    except CombatIntentError:
        return None


def linked_actor_view(
    engine: Any, instance: Any, combat: dict[str, Any], actor: Mapping[str, Any],
) -> dict[str, Any] | None:
    state = link_state(actor)
    if state is None:
        return None
    caster_id = str(actor.get("actor_id") or "")
    linked_id = state["linked_actor_id"]
    if not caster_id or linked_id == caster_id:
        return None
    return _view(engine, instance, combat, linked_id)


def _linked_is_active(view: Mapping[str, Any] | None) -> bool:
    if not view:
        return False
    if int(view.get("hp", 0) or 0) <= 0:
        return False
    return "dead" not in (view.get("conditions") or {})


def gaze_cast_range_ft(engine: Any, actor: Mapping[str, Any]) -> int:
    value = engine.features.feature_value(
        engine._feature_character(dict(actor)), GAZE_OF_TWO_MINDS_FEATURE,
        "gaze_cast_range_ft", 60,
    )
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return 60
    return value


def resolve_spell_origin(
    engine: Any, instance: Any, combat: dict[str, Any], actor: Mapping[str, Any],
    payload: Mapping[str, Any], *, active: bool = True,
) -> SpellOrigin:
    """Resolve the cast's space and observer; reject an invalid override.

    ``active`` is false for paths that are not a direct ``cast_spell`` (a
    repeat attack, an item activation): they never inherit a link's observer
    and may not name an origin.
    """

    caster_id = str(actor.get("actor_id") or "")
    requested = payload.get("origin_actor_id")
    if requested is not None:
        if payload.get("retarget_mark"):
            raise CombatIntentError(
                "origin_actor_id cannot be combined with retarget_mark"
            )
        if not isinstance(requested, str) or not requested.strip():
            raise CombatIntentError("origin_actor_id must be a non-empty actor id")
        if not active:
            raise CombatIntentError(
                "origin_actor_id is only valid for a direct cast_spell"
            )
    if not active:
        return SpellOrigin(caster_id, caster_id, caster_id)
    link = link_state(actor)
    if requested is None:
        if link is None:
            return SpellOrigin(caster_id, caster_id, caster_id)
        linked_id = link["linked_actor_id"]
        linked = _view(engine, instance, combat, linked_id)
        if not _linked_is_active(linked):
            return SpellOrigin(caster_id, caster_id, caster_id)
        return SpellOrigin(caster_id, caster_id, linked_id, "", None, linked)
    if link is None:
        raise CombatIntentError("no Gaze of Two Minds link is active")
    if requested != link["linked_actor_id"]:
        raise CombatIntentError(
            "origin_actor_id must be the creature linked by Gaze of Two Minds"
        )
    linked = _view(engine, instance, combat, requested)
    if not _linked_is_active(linked):
        raise CombatIntentError("the linked creature is not active")
    limit = gaze_cast_range_ft(engine, actor)
    if engine._distance(combat, caster_id, requested) > limit:
        raise CombatIntentError(
            f"the linked creature is more than {limit} feet away"
        )
    return SpellOrigin(caster_id, requested, requested, requested, linked, linked)


def cast_origins(
    engine: Any, instance: Any, combat: dict[str, Any], actor: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """The ``origins`` projection row for ``cast_spell`` (empty without a link)."""

    link = link_state(actor)
    if link is None:
        return []
    caster_id = str(actor.get("actor_id") or "")
    linked_id = link["linked_actor_id"]
    view = _view(engine, instance, combat, linked_id)
    limit = gaze_cast_range_ft(engine, actor)
    available = _linked_is_active(view) and linked_id != caster_id
    blocked = "" if available else "the linked creature is not active"
    if available:
        try:
            if engine._distance(combat, caster_id, linked_id) > limit:
                available = False
                blocked = f"the linked creature is more than {limit} feet away"
        except CombatIntentError:
            available = False
            blocked = "the linked creature is not active"
    name = linked_id
    for row in engine._all_targets(instance, combat):
        if str(row.get("actor_id") or "") == linked_id:
            name = str(row.get("name") or linked_id)
            break
    senses = sense_declarations(engine, view) if view is not None else []
    return [{
        "actor_id": linked_id, "name": name, "range_ft": int(limit),
        "available": available, "blocked_reason": blocked, "senses": senses,
    }]
