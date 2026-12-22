"""Reach of one availability action as board cells or actors in range.

S0-GEO14: ``action_range_scope`` is a pure projection -- it reads ``combat``
and one availability row and answers which grid cells (or actors) that row
can reach.  It composes the same primitives the validation layer uses:

* area placement distance is ``spatial.distance_ft`` on the frozen board
  (Chebyshev x ``cell_size``) with no wall filter, matching
  ``spatial.require_area_placement``;
* target and attack distance is ``spatial.distance_between`` (grid) or the
  one-dimensional ``positions`` difference (theater), with sight walls
  answered by ``environment.wall_cover_row``;
* a turned area lists the grid cells under its legal apexes, judged by
  ``apex.turn_is_clear`` over ``targeting.AIM_DIRECTIONS``;
* a one-dimensional position capability is the integer slice around the
  actor's ``position``, the same window ``validation`` / ``_origin_position``
  enforce.

Nothing here is written back: the result belongs to one availability response
and is never stored on the combat state or an event (line contract §4.5).
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from .apex import (
    AIM_DIRECTIONS, footprint_apexes, needs_point_apex, turn_is_clear,
)
from .environment import wall_cover_row
from .spatial import (
    DEFAULT_CELL_SIZE_FT, SpatialError, anchor_point, distance_between,
    distance_ft, is_grid, position_of, teleport_target_cell,
)
from .spell_shapes import ZoneKind, shape_of


def _actor_id(actor: Mapping[str, Any] | None, action: Mapping[str, Any]) -> str:
    return str((actor or {}).get("actor_id") or action.get("actor_id") or "")


def _actor_roster(combat: Mapping[str, Any]) -> list[str]:
    """Every actor id the combat knows, initiative order first."""

    names: list[str] = []
    seen: set[str] = set()
    initiative = combat.get("initiative") or []
    if isinstance(initiative, list):
        for item in initiative:
            name = str(item or "")
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    for key in ("spatial_position", "positions"):
        table = combat.get(key) or {}
        if not isinstance(table, Mapping):
            continue
        for item in table:
            name = str(item or "")
            if name and name not in seen:
                seen.add(name)
                names.append(name)
    return names


def _theater_position(combat: Mapping[str, Any], actor_id: str) -> int:
    positions = combat.get("positions") or {}
    if not isinstance(positions, Mapping):
        return 0
    return int(positions.get(str(actor_id), 0) or 0)


def _distance(combat: Mapping[str, Any], first: str, second: str) -> int:
    if is_grid(combat):
        return distance_between(combat, first, second)
    return abs(_theater_position(combat, first) - _theater_position(combat, second))


def _distance_or_none(
    combat: Mapping[str, Any], first: str, second: str,
) -> int | None:
    try:
        return _distance(combat, first, second)
    except SpatialError:
        return None


def _blocked_by_wall(
    combat: Mapping[str, Any], actor_id: str, target_id: str,
) -> bool:
    """Whether a sight wall separates the two, with a broken board failing closed."""

    try:
        return wall_cover_row(combat, actor_id, target_id) is not None
    except SpatialError:
        return True


def _cell_result(
    cells: list[str] | list[int], reach_ft: int, long_reach_ft: int = 0,
) -> dict[str, Any]:
    return {
        "kind": "cells",
        "cells": cells,
        "reach_ft": int(reach_ft),
        "long_reach_ft": int(long_reach_ft),
    }


def _target_result(
    targets: list[str], reach_ft: int, long_reach_ft: int = 0,
) -> dict[str, Any]:
    return {
        "kind": "targets",
        "targets": targets,
        "reach_ft": int(reach_ft),
        "long_reach_ft": int(long_reach_ft),
    }


def _area_base_range(action: Mapping[str, Any]) -> int:
    """The catalogue distance the validation gate compares against.

    ``range_base`` is projected only when a feature rewrote the effective
    distance; a placed area is still gated with the catalogue number, so the
    preview reads the same one.
    """

    raw = action.get("range_base")
    if raw is None:
        raw = action.get("range")
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return 0
    return max(0, int(raw))


def _grid_position(combat: Mapping[str, Any], actor_id: str) -> dict[str, Any] | None:
    try:
        return position_of(combat, actor_id)
    except SpatialError:
        return None


def _point_area_cells(
    combat: Mapping[str, Any], actor_id: str, base_ft: int,
) -> list[str]:
    if not is_grid(combat):
        return []
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "width" not in board or "height" not in board:
        return []
    origin = _grid_position(combat, actor_id)
    if origin is None:
        return []
    width = int(board["width"])
    height = int(board["height"])
    cells: list[str] = []
    for x in range(width):
        for y in range(height):
            if base_ft <= 0 or distance_ft(
                board, origin, {"x": x, "y": y},
            ) <= base_ft:
                cells.append(f"{x},{y}")
    return cells


def _turned_area_cells(
    combat: Mapping[str, Any], actor_id: str, action: Mapping[str, Any],
) -> list[str]:
    if not is_grid(combat):
        return []
    position = _grid_position(combat, actor_id)
    if position is None:
        return []
    board = combat.get("board") or {}
    cell = (
        int(board.get("cell_size") or DEFAULT_CELL_SIZE_FT)
        if isinstance(board, Mapping) else DEFAULT_CELL_SIZE_FT
    )
    if not needs_point_apex(action):
        # A face cube opens from the footprint centre; there is one point.
        centre = anchor_point(position)
        return [f"{math.floor(centre['x'])},{math.floor(centre['y'])}"]
    raw_direction = action.get("direction_deg")
    directions: tuple[float, ...]
    if raw_direction is None:
        directions = AIM_DIRECTIONS
    elif isinstance(raw_direction, bool) or not isinstance(raw_direction, (int, float)):
        raise ValueError("direction_deg must be a number")
    else:
        directions = (float(raw_direction),)
    keys: set[tuple[int, int]] = set()
    for point in footprint_apexes(position):
        if not any(
            turn_is_clear(action, position, point, direction, cell=cell)
            for direction in directions
        ):
            continue
        keys.add((math.floor(point[0]), math.floor(point[1])))
    return [f"{x},{y}" for x, y in sorted(keys)]


def _teleport_cells(
    combat: Mapping[str, Any], actor_id: str, base_ft: int, *, space_id: str = "",
    allow_occupied: bool = True,
) -> list[str]:
    """Every board cell the teleport may land on, by the validation predicate.

    Each cell is judged by ``spatial.teleport_target_cell`` itself (occupied
    cells allowed: a declaration may settle a blocked landing), so the preview
    cannot disagree with the cast about range, the caster's own cell, or the
    board.  Occupancy conflicts are the server's call at cast time.
    """

    if not is_grid(combat):
        return []
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "width" not in board or "height" not in board:
        return []
    cells: list[str] = []
    for x in range(int(board["width"])):
        for y in range(int(board["height"])):
            try:
                teleport_target_cell(
                    combat, actor_id, {"target_cell": {"x": x, "y": y}},
                    range_ft=base_ft, start_actor_id=space_id or None,
                    allow_occupied=allow_occupied,
                )
            except SpatialError:
                continue
            cells.append(f"{x},{y}")
    return cells


def _spell_target_scope(
    combat: Mapping[str, Any], actor_id: str, action: Mapping[str, Any],
    *, space_id: str = "",
) -> dict[str, Any]:
    reach = int(action.get("range") or 0)
    trigger_target = action.get("trigger_target_id")
    if trigger_target:
        return _target_result([str(trigger_target)], reach)
    roster = _actor_roster(combat)
    self_scoped = str(action.get("target_scope") or "") == "self"
    if self_scoped:
        candidates = [actor_id] if actor_id else []
    else:
        candidates = [name for name in roster if name != actor_id]
    anchor = actor_id if self_scoped else (space_id or actor_id)
    targets: list[str] = []
    for target_id in candidates:
        distance = _distance_or_none(combat, anchor, target_id)
        if distance is None or distance > reach:
            continue
        if _blocked_by_wall(combat, anchor, target_id):
            continue
        targets.append(target_id)
    return _target_result(targets, reach)


def _line_result(
    combat: Mapping[str, Any], actor: Mapping[str, Any] | None, actor_id: str,
    action: Mapping[str, Any], *, from_actor_position: bool,
) -> dict[str, Any]:
    reach = int(action.get("origin_limit_ft") or 0)
    long_reach = int(action.get("origin_move_limit_ft") or 0)
    origin: Any = None
    anchor = action.get("origin_anchor_ft")
    if isinstance(anchor, int) and not isinstance(anchor, bool):
        origin = anchor
    if origin is None and from_actor_position and isinstance(actor, Mapping):
        origin = actor.get("position")
    if isinstance(origin, bool) or not isinstance(origin, int):
        origin = _theater_position(combat, actor_id)
    cells = list(range(origin - reach, origin + reach + 1))
    return _cell_result(cells, reach, long_reach)


def _capability_target_scope(
    combat: Mapping[str, Any], actor_id: str, action: Mapping[str, Any],
) -> dict[str, Any]:
    reach = int(action.get("range_ft") or 0)
    declared = action.get("targets")
    if isinstance(declared, list):
        candidates = [
            str(item.get("actor_id") or "") if isinstance(item, Mapping) else str(item)
            for item in declared
        ]
    else:
        candidates = [name for name in _actor_roster(combat) if name != actor_id]
    targets: list[str] = []
    seen: set[str] = set()
    for target_id in candidates:
        if not target_id or target_id in seen:
            continue
        distance = _distance_or_none(combat, actor_id, target_id)
        if distance is None or distance > reach:
            continue
        seen.add(target_id)
        targets.append(target_id)
    return _target_result(targets, reach)


def _weapon_reach(weapon: Mapping[str, Any]) -> tuple[int, int]:
    normal = int(weapon.get("thrown_range") or weapon.get("range", 5) or 5)
    maximum = int(
        weapon.get("long_range") or weapon.get("thrown_range")
        or weapon.get("range", 5) or 5
    )
    ranged = weapon.get("ranged")
    if isinstance(ranged, Mapping):
        melee = int(weapon.get("range", 5) or 5)
        far_short = int(ranged.get("range") or 0)
        far_long = int(ranged.get("long_range") or far_short)
        if far_short > 0:
            normal = far_short
            maximum = max(far_long, melee)
    return normal, max(maximum, normal)


def _weapon_target_scope(
    combat: Mapping[str, Any], actor_id: str, action: Mapping[str, Any],
) -> dict[str, Any]:
    reach, long_reach = _weapon_reach(action)
    targets: list[str] = []
    for target_id in _actor_roster(combat):
        if target_id == actor_id:
            continue
        distance = _distance_or_none(combat, actor_id, target_id)
        if distance is None or distance > long_reach:
            continue
        if _blocked_by_wall(combat, actor_id, target_id):
            continue
        targets.append(target_id)
    return _target_result(targets, reach, long_reach)


def action_range_scope(
    combat: Mapping[str, Any],
    actor: Mapping[str, Any] | None,
    action: Mapping[str, Any],
    *, space_id: str = "",
) -> dict[str, Any]:
    """The reach of one availability row, as cells or as actor ids.

    ``space_id`` is the casting space (Gaze of Two Minds); empty keeps the
    actor's own position.
    """

    if not isinstance(action, Mapping):
        raise ValueError("action_range_scope expects an action mapping")
    actor_id = _actor_id(actor, action)
    kind = str(action.get("type") or "")
    if kind == "cast_spell":
        if not str(action.get("mode") or ""):
            raise ValueError("cast_spell action has no mode")
        try:
            # Same classification ``view`` projects from (settled zone = area).
            shape = shape_of(action)
        except KeyError as error:
            raise ValueError("cast_spell action has an unknown mode") from error
        if shape.cell_target or shape.construct_target:
            base = _area_base_range(action)
            # A construct cast refuses an occupied cell outright; teleports keep
            # their declaration's own landing rules (occupied allowed here).
            cells = _teleport_cells(
                combat, actor_id, base, space_id=space_id,
                allow_occupied=not shape.construct_target,
            )
            return _cell_result(cells, base)
        if shape.zone is ZoneKind.SETTLED:
            base = _area_base_range(action)
            anchor = space_id or actor_id
            cells = (
                _turned_area_cells(combat, anchor, action)
                if str(action.get("area_aim") or "") == "angle"
                else _point_area_cells(combat, anchor, base)
            )
            return _cell_result(cells, base)
        return _spell_target_scope(combat, actor_id, action, space_id=space_id)
    if kind == "class_capability":
        target_kind = str(action.get("target_kind") or "none")
        if target_kind == "position":
            return _line_result(
                combat, actor, actor_id, action, from_actor_position=True,
            )
        if target_kind == "teleport":
            reach = int(action.get("origin_limit_ft") or action.get("range_ft") or 0)
            if is_grid(combat):
                cells = _teleport_cells(
                    combat, actor_id, reach, allow_occupied=False,
                )
                return _cell_result(cells, reach)
            return _line_result(
                combat, actor, actor_id, {"origin_limit_ft": reach},
                from_actor_position=True,
            )
        if target_kind in {"creature", "bloodied_creature", "undead", "hostile"} or bool(
            action.get("requires_target")
        ):
            return _capability_target_scope(combat, actor_id, action)
        raise ValueError(f"class_capability cannot be ranged: {target_kind}")
    if kind == "land_aid":
        return _line_result(
            combat, actor, actor_id, action, from_actor_position=False,
        )
    if kind == "attack":
        return _weapon_target_scope(combat, actor_id, action)
    raise ValueError(f"unsupported action for range scope: {kind or '<empty>'}")


def attach_range_scopes(
    combat: Mapping[str, Any],
    actor: Mapping[str, Any] | None,
    actions: list[dict[str, Any]],
    spell_effects: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Attach derived ``range_scope`` (and spell ``range_kind``) to rows.

    The availability rows are built once per call and owned by the caller, so
    this mutates them in place and returns the same list.  Nothing is stored
    on ``combat``: the projection lives only in the response.
    """

    for entry in actions:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("type") or "")
        if kind == "cast_spell":
            origins = [
                str(origin.get("actor_id") or "")
                for origin in entry.get("origins") or []
                if isinstance(origin, Mapping) and str(origin.get("actor_id") or "")
            ]
            for row in entry.get("spells") or []:
                if not isinstance(row, dict):
                    continue
                ref = str(row.get("spell_ref") or "").removeprefix("spell:")
                effect = spell_effects.get(ref)
                if not isinstance(effect, Mapping):
                    continue
                row["range_kind"] = str(effect.get("range_kind") or "")
                row["range_scope"] = action_range_scope(
                    combat, actor, {**row, "type": "cast_spell"},
                )
                if origins:
                    row["origin_range_scopes"] = {
                        origin_id: action_range_scope(
                            combat, actor, {**row, "type": "cast_spell"},
                            space_id=origin_id,
                        )
                        for origin_id in origins
                    }
        elif kind == "class_capability":
            if (
                int(entry.get("range_ft") or 0) > 0
                or str(entry.get("target_kind") or "") in {"position", "teleport"}
            ):
                entry["range_scope"] = action_range_scope(combat, actor, entry)
        elif kind == "land_aid":
            entry["range_scope"] = action_range_scope(combat, actor, entry)
        elif kind == "attack":
            for weapon in entry.get("weapons") or []:
                if isinstance(weapon, dict):
                    weapon["range_scope"] = action_range_scope(
                        combat, actor, {**weapon, "type": "attack"},
                    )
    return actions
