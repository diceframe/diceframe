"""Validation and conversion of a legendary attack option's displacement.

An attack legendary action may move (up to half its Speed) or teleport before
making its attack, all inside one intent.  Both validation and settlement read
this one module so the landing rules are not written twice: grid moves reuse
``spatial.check_move`` (walls, occupied cells, board bounds, half-speed
budget), grid teleports reuse ``teleport_plan`` (board bounds, free cell), and
theater uses the existing signed ``distance`` / ``teleport_distance`` fields.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .terrain import gate_extra_ft
from .check_modes import effective_speed
from .obscurement import zone_speed_halved
from .primitives import CombatIntentError
from .spatial import SpatialError, check_move, is_grid, position_of
from .teleport import teleport_plan


def legendary_half_speed(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
) -> int:
    actor = engine._actor_view(instance, combat, actor_id)
    speed = effective_speed(
        engine.catalog.conditions, actor.get("conditions") or {},
        int(actor.get("speed") or 0),
        zone_halved=zone_speed_halved(combat, actor_id),
        worn=actor.get("worn"),
    )
    return speed // 2


def _parse_target_cell(cell: Mapping[str, Any]) -> tuple[int, int]:
    """Validate and unpack integer grid coordinates (rejecting missing keys/bools)."""

    if "x" not in cell or "y" not in cell:
        raise CombatIntentError("target_cell must specify integer x and y")
    x, y = cell["x"], cell["y"]
    if (
        isinstance(x, bool) or not isinstance(x, int)
        or isinstance(y, bool) or not isinstance(y, int)
    ):
        raise CombatIntentError("target_cell must specify integer x and y")
    return x, y


def _same_cell(
    combat: Mapping[str, Any], actor_id: str, cell: Mapping[str, Any],
) -> bool:
    x, y = _parse_target_cell(cell)
    current = position_of(combat, actor_id)
    return (
        x == int(current.get("x", 0) or 0)
        and y == int(current.get("y", 0) or 0)
    )


def legendary_displacement_plan(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
    displacement: Mapping[str, Any], intent: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate the landing payload; return a normalized plan for settlement."""

    kind = str(displacement.get("kind") or "")
    grid = is_grid(combat)
    actor = engine._actor_view(instance, combat, actor_id)
    approach_sources = engine._restriction_sources(
        actor.get("conditions") or {}, "cannot_approach_source",
    )
    if kind == "move":
        half = legendary_half_speed(engine, instance, combat, actor_id)
        if grid:
            cell = intent.get("target_cell")
            if not isinstance(cell, Mapping):
                raise CombatIntentError("this legendary action move needs target_cell")
            if _same_cell(combat, actor_id, cell):
                # "up to half its Speed" includes staying put (0 feet).
                return {
                    "kind": "move", "grid": True,
                    "target_cell": {
                        "x": int(cell.get("x", 0) or 0),
                        "y": int(cell.get("y", 0) or 0),
                    },
                }
            try:
                ground_ft = gate_extra_ft(
                    combat, actor_id, {"target_cell": cell}, instance,
                )
                check_move(
                    combat, actor_id, {"target_cell": cell},
                    budget_ft=half,
                    approach_sources=approach_sources,
                    extra_ft=ground_ft,
                )
            except SpatialError as exc:
                raise CombatIntentError(str(exc)) from exc
            return {
                "kind": "move", "grid": True,
                "target_cell": {
                    "x": int(cell.get("x", 0) or 0),
                    "y": int(cell.get("y", 0) or 0),
                },
            }
        distance = intent.get("distance")
        if isinstance(distance, bool) or not isinstance(distance, int):
            raise CombatIntentError(
                "this legendary action move needs an integer distance"
            )
        if abs(distance) > half:
            raise CombatIntentError(
                "the legendary action move exceeds half its Speed"
            )
        if distance != 0:
            for source_id in approach_sources:
                before = engine._distance(combat, actor_id, source_id)
                after = engine._distance_after_move(
                    combat, actor_id, source_id, distance,
                )
                if after < before:
                    raise CombatIntentError(
                        "a frightened creature cannot move closer to the source of its fear"
                    )
        return {"kind": "move", "grid": False, "distance": int(distance)}
    if kind == "teleport":
        swallowed = (combat.get("swallows") or {}).get(actor_id)
        if (
            isinstance(swallowed, Mapping)
            and str(swallowed.get("state") or "") == "active"
            and swallowed.get("cant_teleport")
        ):
            raise CombatIntentError("a swallowed creature cannot teleport")
        up_to_ft = int(displacement.get("up_to_ft") or 0)
        if grid:
            cell = intent.get("target_cell")
            if not isinstance(cell, Mapping):
                raise CombatIntentError("this legendary teleport needs target_cell")
            if _same_cell(combat, actor_id, cell):
                return {
                    "kind": "teleport", "grid": True,
                    "target_cell": {
                        "x": int(cell.get("x", 0) or 0),
                        "y": int(cell.get("y", 0) or 0),
                    },
                }
            try:
                plan = teleport_plan(
                    combat, actor, {}, {"target_cell": cell},
                    range_ft=up_to_ft, origin_space_id=actor_id,
                    view_of=lambda target_id: engine._actor_view(
                        instance, combat, target_id,
                    ),
                )
            except (SpatialError, CombatIntentError) as exc:
                raise CombatIntentError(str(exc)) from exc
            landing = plan.get("caster_cell") or {}
            return {
                "kind": "teleport", "grid": True,
                "target_cell": {
                    "x": int(landing.get("x", 0) or 0),
                    "y": int(landing.get("y", 0) or 0),
                },
            }
        distance = intent.get("teleport_distance")
        if isinstance(distance, bool) or not isinstance(distance, int):
            raise CombatIntentError(
                "this legendary teleport needs an integer teleport_distance"
            )
        if abs(distance) > up_to_ft:
            raise CombatIntentError(
                "the legendary teleport exceeds its printed distance"
            )
        return {"kind": "teleport", "grid": False, "distance": int(distance)}
    raise CombatIntentError("this legendary action displacement is not supported")


def combat_after_displacement(
    combat: Mapping[str, Any], actor_id: str, plan: Mapping[str, Any],
) -> dict[str, Any]:
    """A shallow combat copy with the mover at the planned landing place."""

    projected: dict[str, Any] = dict(combat)
    if plan.get("grid"):
        spatial_positions = {
            str(key): dict(value)
            for key, value in (combat.get("spatial_position") or {}).items()
            if isinstance(value, Mapping)
        }
        current = dict(spatial_positions.get(actor_id) or {"x": 0, "y": 0})
        cell = plan["target_cell"]
        current["x"] = int(cell["x"])
        current["y"] = int(cell["y"])
        spatial_positions[actor_id] = current
        projected["spatial_position"] = spatial_positions
    else:
        positions = {
            str(key): int(value or 0)
            for key, value in (combat.get("positions") or {}).items()
        }
        positions[actor_id] = int(positions.get(actor_id, 0) or 0) + int(plan["distance"])
        projected["positions"] = positions
    return projected


def displacement_event(
    actor_id: str, plan: Mapping[str, Any],
) -> dict[str, Any]:
    """The ``position.changed`` event for a legendary displacement."""

    if plan.get("grid"):
        return {
            "type": "dnd2024.position.changed",
            "actor_id": actor_id,
            "distance": 0,
            "movement_cost": 0,
            "forced": str(plan.get("kind") or "") == "teleport",
            "target_cell": dict(plan["target_cell"]),
        }
    return {
        "type": "dnd2024.position.changed",
        "actor_id": actor_id,
        "distance": int(plan["distance"]),
        "movement_cost": 0,
        "forced": str(plan.get("kind") or "") == "teleport",
    }
