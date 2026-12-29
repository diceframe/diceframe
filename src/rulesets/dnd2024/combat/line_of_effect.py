"""Who an area's effect actually reaches from its origin on a grid board.

Moved out of ``area_settlement`` so adding the zone-wall exclusion did not
grow that module past the size ratchet.  The question is one: XPHB says an
effect expands from its origin in straight lines, and a location no unblocked
line reaches is not part of the area.  The obstacle that blocks such a line is
one that grants Total Cover, and in this engine "blocks sight" is "grants
Total Cover" -- so this asks the sight channel of the same
``spatial_walls.first_blocking_wall`` rather than inventing a second obstacle
model.  Board walls and wall-shaped zones both answer on that channel; a wall
being settled leaves its own line out (``exclude_id``), or its own effect
could never reach anything on the far side of itself.
"""

from __future__ import annotations

from typing import Any, Mapping

from .spatial import (
    door_overrides,
    first_blocking_wall,
    is_grid,
    point_as_position,
    position_of,
)
from .zone_walls import combat_zone_walls
from .swallows import swallow_boundary


def within_line_of_effect(
    combat: dict[str, Any], zone: dict[str, Any], candidates: list[str],
    *, exclude_id: str = "",
) -> list[str]:
    """Who the area's effect can actually reach from its origin.

    A sphere overlaps the far side of a wall; the effect does not spread there.
    The line is drawn to the token's centre, the same point cover and range
    already use: an engine that judged a large creature's edge here but its
    centre there would answer "hittable but not covered" about one wall.

    ``exclude_id`` names the zone being settled (if any): its own wall segment
    is left out of the obstacles, while every other wall-shaped zone still
    blocks the spread.

    Without a board or an origin there is nothing to draw a line with.
    ``area_intersects_position`` already refuses a grid area that has no
    origin, so the guard is a guard and not a second rule -- and it leans the
    same way as the rest of this function: unanswerable is never "nobody is
    affected".
    """

    caster_id = str(zone.get("caster_id") or "")
    candidates = [
        actor_id for actor_id in candidates
        if not swallow_boundary(combat, caster_id, actor_id)
    ]
    if not candidates or not is_grid(combat):
        return candidates
    board = combat.get("board")
    origin = zone.get("origin_point")
    if not isinstance(board, Mapping) or not isinstance(origin, Mapping):
        return candidates
    doors = door_overrides(combat)
    extra_walls = combat_zone_walls(combat, exclude_id=exclude_id)
    start = point_as_position(origin)
    return [
        actor_id
        for actor_id in candidates
        if first_blocking_wall(
            board, start, position_of(combat, actor_id),
            channel="sight", doors=doors, extra_walls=extra_walls,
        ) is None
    ]
