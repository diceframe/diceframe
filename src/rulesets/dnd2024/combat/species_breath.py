"""Breath weapon area geometry shared with spell areas (S5).

A breath weapon is an attack-replacement self-originated cone or line, not a
spell: it has no slot, no spell effect declaration and no stored zone.  Its
template is still one geometry question, so this module builds the area with
the same ``area_from_intent`` and judges membership with the same
``zone_members`` / ``within_line_of_effect`` helpers every area spell uses.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.rulesets.dnd2024.character.species_rules import BREATH_WEAPON_SHAPE_AREAS

from .apex import needs_direction, require_turned_apex
from .area_placement import area_from_intent
from .line_of_effect import within_line_of_effect
from .obscurement import zone_members
from .spatial import SpatialError, area_geometry, is_grid, require_area_placement


def breath_area_effect(shape: str) -> dict[str, Any] | None:
    """The synthetic area effect one breath shape stands for."""

    raw = BREATH_WEAPON_SHAPE_AREAS.get(str(shape))
    if not isinstance(raw, Mapping):
        return None
    return {
        "shape": str(raw.get("shape") or ""),
        "size_ft": int(raw.get("size_ft") or 0),
        "length_ft": int(raw.get("length_ft") or 0),
        "width_ft": int(raw.get("width_ft") or 0),
        "origin_mode": "center",
    }


def validate_breath_area(
    combat: dict[str, Any], actor_id: str, effect: Mapping[str, Any],
    intent: dict[str, Any],
) -> str:
    """Refuse a board placement that is not a legal caster apex/direction.

    Reads the same placement gate and turned-apex rules as an area spell.  The
    returned text is already the refusal reason the capability validator reports
    (``SpatialError`` messages are the shared geometry vocabulary, not localized
    keys, exactly as they reach ``CombatIntentError`` on the spell path).
    """

    try:
        point, direction = require_area_placement(
            combat, actor_id, intent, 0,
        )
        require_turned_apex(combat, actor_id, effect, point, direction)
    except SpatialError as exc:
        return str(exc)
    if (
        needs_direction(effect)
        and direction is None
        and is_grid(combat)
    ):
        return "an area that turns needs direction_deg on a board"
    return ""


def breath_area(
    engine: Any, combat: dict[str, Any], effect: Mapping[str, Any],
    intent: dict[str, Any], actor_id: str,
) -> dict[str, Any]:
    """The area a breath placement covers, built by the spell geometry helper.

    On a grid the apex is derived from the aim exactly as a spell cone/line
    does (``area_from_intent``); in theater the origin is the actor's 1D
    position and the shape reach is its printed length.
    """

    return area_from_intent(
        engine, combat, dict(effect), intent, actor_id, [],
    )


def breath_area_snapshot(area: Mapping[str, Any]) -> dict[str, Any]:
    """The geometry facts stored on breath check/damage events."""

    snapshot = area_geometry(area)
    for key in ("projection", "origin_point", "origin"):
        if key in area:
            snapshot[key] = area[key]
    return snapshot


def breath_targets(
    engine: Any, instance: Any, combat: dict[str, Any],
    area: Mapping[str, Any], actor_id: str,
) -> list[str]:
    """Every other living creature inside the template, in roster order.

    Membership is ``obscurement.zone_members`` plus the same line-of-effect
    filter area settlements apply; the caster is the one exclusion (their own
    footprint is never inside a legal turned template, and the theater
    projection has no direction to say "only in front").  Allies are not
    filtered out: the rule hits each creature in the area, like an area spell
    without ``subject: others``.
    """

    members = zone_members(combat, area)
    living: list[str] = []
    for member_id in members:
        if member_id == actor_id:
            continue
        view = engine._actor_view(instance, combat, member_id)
        if int(view.get("hp", 0) or 0) > 0 and "dead" not in (view.get("conditions") or {}):
            living.append(member_id)
    return within_line_of_effect(combat, dict(area), living)


__all__ = [
    "breath_area",
    "breath_area_effect",
    "breath_area_snapshot",
    "breath_targets",
    "validate_breath_area",
]
