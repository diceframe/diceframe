"""Grid-only presentation projection for the tactical board (S0-GEO15 V3).

The ruleset already answered the questions the board actually needs to draw:
``vision.visible_cells`` says which cells the party can see right now (walls,
wall-shaped zones, light, ambient, obscurement and senses in one pure answer),
and ``obscurement`` knows which cells each grid zone covers plus the centre
line a wall-shaped zone contributes on the three channels.  The frontend is
not allowed to derive either answer again (master spec I-5: "前端只画不判"),
so this leaf projects both into the gameplay view:

* ``board.visible_cells`` -- the union of the party's ``visible_cells``, as
  sorted ``"x,y"`` cell keys (the same key language as ``reachable.cells``).
  Only present while there is at least one party observer: an absent key lets
  the client fall back, an empty list would claim "nobody sees anything".
* ``combat.zones`` -- one row per grid-projected zone: identity, shape, level,
  public display flags, the exact covered cells and (for a wall) the centre
  line with its three channel flags.

Pure projection: it reads ``combat`` and writes nothing back, emits no event
and is never stored.  Nothing here imports the combat engine, so it is safe to
call from the projection path without opening a cycle.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .obscurement import (
    GRID_PROJECTION,
    zone_contains_cell,
    zone_projection,
    zone_shape,
)
from .spatial import SpatialError, view as spatial_view
from .vision import visible_cells
from .zone_walls import WALL_CHANNEL_FIELDS, zone_wall_segment

#: The wall-segment keys the board's wall renderer and channel readers share.
_WALL_SEGMENT_KEYS: tuple[str, ...] = ("x0", "y0", "x1", "y1", *WALL_CHANNEL_FIELDS)


def tactical_view(
    combat: Mapping[str, Any], observers: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """``spatial.view`` plus the grid-only visibility and zone facts.

    ``observers`` are the party actor views (``side == "party"``); each carries
    ``actor_id`` and ``senses``.  Enemies are never observers here.
    """

    projected = spatial_view(combat)
    board = projected.get("board")
    if not isinstance(board, Mapping):
        return projected
    board_out = dict(board)
    observer_views = [
        observer for observer in observers if isinstance(observer, Mapping)
    ]
    if observer_views:
        visible: set[tuple[int, int]] = set()
        for observer in observer_views:
            visible |= visible_cells(combat, observer)
        board_out["visible_cells"] = [
            f"{x},{y}" for x, y in sorted(visible)
        ]
    zones = grid_zones(combat, board_out)
    projected["board"] = board_out
    if zones:
        projected["zones"] = zones
    return projected


def grid_zones(
    combat: Mapping[str, Any], board: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """The grid-projected zones as public display rows, in zone id order."""

    raw = combat.get("zones")
    if not isinstance(raw, Mapping):
        return []
    try:
        width = int(board["width"])
        height = int(board["height"])
        cell_size = int(board.get("cell_size") or 0)
    except (KeyError, TypeError, ValueError):
        return []
    if width <= 0 or height <= 0 or cell_size <= 0:
        return []
    rows: list[dict[str, Any]] = []
    for zone_id in sorted(raw, key=str):
        zone = raw[zone_id]
        if not isinstance(zone, Mapping):
            continue
        if zone_projection(zone) != GRID_PROJECTION:
            continue
        shape = zone_shape(zone)
        row: dict[str, Any] = {
            "id": str(zone_id),
            "shape": shape,
            "level": str(zone.get("level") or "none"),
            "difficult_terrain": bool(zone.get("difficult_terrain")),
            "magical": bool(zone.get("magical")),
            "darkness": bool(zone.get("darkness")),
            "cells": _covered_cells(combat, zone, width, height),
        }
        if shape == "wall":
            segment = zone_wall_segment(zone_id, zone, cell_size=cell_size)
            if segment is not None:
                row["wall"] = {
                    key: segment[key] for key in _WALL_SEGMENT_KEYS
                }
        rows.append(row)
    return rows


def _covered_cells(
    combat: Mapping[str, Any], zone: Mapping[str, Any],
    width: int, height: int,
) -> list[str]:
    try:
        return [
            f"{x},{y}"
            for x in range(width)
            for y in range(height)
            if zone_contains_cell(combat, zone, (x, y))
        ]
    except SpatialError:
        return []
