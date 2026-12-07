"""Difficult terrain: what a path costs, not who stands in it.

An area answers "who is inside" (``obscurement.zone_contains``): it has
members, settles on turn boundaries, and can spare its allies.  Difficult
terrain answers a different question — how expensive is this stretch of ground
to cross — and has no members, no settlement and no favourites.  It borrows the
zone's *geometry* (so a spell's mud disappears when the spell does) and is
priced in the movement layer.

The price is the one 2024 puts on it: 1 extra foot per foot actually crossed.
That is a cost per foot of *path*, which is why this module needs a path: the
board's own ``spatial.move_cost_ft`` is a straight-line distance and has no
notion of what lies between the endpoints.
"""

from __future__ import annotations

from typing import Any, Mapping

from .spatial import SpatialError, fits_board, is_grid, position_of, require_target_cell
from .spatial import move_cost_ft as spatial_move_cost_ft
from .obscurement import zone_contains_cell
from .primitives import actor_kind
from .statblock import movement_mode

__all__ = [
    "cell_is_difficult",
    "difficult_terrain_extra_ft",
    "gate_extra_ft",
    "grid_path_cells",
    "move_cost_ft",
    "movement_mode_of",
]

#: Extra feet per foot crossed, as 2024 states it.  A constant, not a field:
#: nothing in the content varies it, and a declaration nobody varies is a
#: declaration nobody reads.
DIFFICULT_TERRAIN_EXTRA_PER_FT = 1


def movement_mode_of(combat: Mapping[str, Any], actor_id: str) -> str:
    """Which speed funds this actor's movement, from combat state alone.

    Enemies keep their ``speeds`` map in the combat snapshot, so the answer is
    the same one ``movement_budget`` used.  An active form's ``speeds`` are
    projected over the true form's, the same merge ``view`` performs.  Everyone
    else only has a ``speed`` integer projected onto the actor view — the
    number, not the legs that produced it — so a player is priced as walking.  That is correct for every
    character without a fly speed and overpriced for the ones with one; the
    limitation is recorded in the slice report rather than hidden behind a
    guess, because guessing "fly" would spare the mud for everyone.
    """

    kind, raw_id = actor_kind(str(actor_id))
    if kind != "enemy":
        return "walk"
    enemies = combat.get("enemies") or {}
    enemy = enemies.get(raw_id) if isinstance(enemies, Mapping) else None
    if not isinstance(enemy, Mapping):
        return movement_mode(None)
    speeds = enemy.get("speeds")
    form = enemy.get("form")
    if isinstance(form, Mapping) and isinstance(form.get("speeds"), Mapping):
        # ``view`` projects the form's speeds over the true form's, because the
        # legs that fund the budget are the ones currently worn.  Reading the
        # base speeds here would price a flying shape as a walker.
        merged = dict(speeds) if isinstance(speeds, Mapping) else {}
        merged.update(form["speeds"])
        return movement_mode(merged)
    return movement_mode(speeds)


def grid_path_cells(
    start: Mapping[str, Any], end: Mapping[str, Any],
) -> list[tuple[int, int]]:
    """The cells a straight move crosses, excluding the one it starts in.

    ``chebyshev`` steps, diagonals first: the same count of steps the distance
    is measured in, so a path never costs more or less than the ruler says
    before terrain is applied.  The rules do not name a path, and on a square
    grid several exist between the same two cells; taking the diagonal first is
    the lattice twin of a straight line — a choice, recorded here rather than
    left to whichever loop was easier to write.

    The starting cell is excluded because standing in mud costs nothing; the
    target cell is included because entering it does.
    """

    x, y = int(start.get("x", 0) or 0), int(start.get("y", 0) or 0)
    target_x, target_y = int(end.get("x", 0) or 0), int(end.get("y", 0) or 0)
    step_x = (target_x > x) - (target_x < x)
    step_y = (target_y > y) - (target_y < y)
    cells: list[tuple[int, int]] = []
    while (x, y) != (target_x, target_y):
        if x != target_x and y != target_y:
            x += step_x
            y += step_y
        elif x != target_x:
            x += step_x
        else:
            y += step_y
        cells.append((x, y))
    return cells


def _difficult_zones(combat: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    zones = combat.get("zones") or {}
    if not isinstance(zones, Mapping):
        return []
    return [
        zone for zone in zones.values()
        if isinstance(zone, Mapping) and zone.get("difficult_terrain")
    ]


def _cell_is_difficult_in(
    zones: list[Mapping[str, Any]], combat: Mapping[str, Any],
    cell: tuple[int, int], footprint: Mapping[str, Any] | None,
) -> bool:
    return any(zone_contains_cell(combat, zone, cell, footprint) for zone in zones)


def cell_is_difficult(
    combat: Mapping[str, Any], cell: tuple[int, int],
    footprint: Mapping[str, Any] | None = None,
) -> bool:
    """Whether one grid cell is covered by a difficult-terrain zone.

    The cell is asked through ``obscurement.zone_contains_cell``, which asks the
    same geometry every other "is this inside" question asks.  Any positive
    overlap counts, so a cell half under a greased floor is difficult: the
    creature walked through the mud that is in it.

    ``footprint`` is the mover's own size.  A Large creature crossing a muddy
    slab still walks through it when its anchor cell happens to be dry — the
    anchor is where the token is drawn, not where the body is.
    """

    return _cell_is_difficult_in(
        _difficult_zones(combat), combat, cell, footprint,
    )


def difficult_terrain_extra_ft(
    combat: Mapping[str, Any], actor_id: str, target_cell: Mapping[str, Any],
) -> int:
    """Extra feet this move owes, on top of the distance.

    Zero when the mover is not walking (flight crosses the same ground for
    free), and zero on a theatre board: one dimension has no "which cells did
    you cross", so there is nothing to charge against.  That is the projection's
    limit, not a rule that terrain does not exist there.

    The caller adds this **before** any movement grant overrides the price.  An
    action that buys "up to 30 feet of movement for 10 feet" buys the whole
    stretch; the mud under that stretch is part of what the action bought, not
    something the 10 feet were expected to cover on their own.  Counting it
    after the override would make a dash cheaper than a walk over the same
    ground.
    """

    # No mud means no path to price.  Checking this before anything else also
    # short-circuits a malformed far-off target: without it, an empty board
    # still walks the whole straight line between the mover and the cell.
    zones = _difficult_zones(combat)
    if not zones:
        return 0
    if not is_grid(combat):
        return 0
    if movement_mode_of(combat, actor_id) != "walk":
        return 0
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "width" not in board or "height" not in board:
        return 0
    cell_size = int(board.get("cell_size", 0) or 0)
    if cell_size <= 0:
        return 0
    start = position_of(combat, str(actor_id))
    footprint = start.get("footprint") if isinstance(start, Mapping) else None
    # Defense in depth: the gate rejects an off-board target before calling
    # here, but this function is also reached from the forced-move path.  A
    # coordinate such as ``{"x": 100_000_000}`` must not become a path.
    if not fits_board(board, {**target_cell, "footprint": footprint}):
        return 0
    cells = grid_path_cells(start, target_cell)
    crossed = sum(
        1 for cell in cells
        if _cell_is_difficult_in(zones, combat, cell, footprint)
    )
    return crossed * cell_size * DIFFICULT_TERRAIN_EXTRA_PER_FT


def gate_extra_ft(
    combat: Mapping[str, Any], actor_id: str, intent: Mapping[str, Any],
) -> int:
    """Ground price for one move intent, refused before any path is sampled.

    The order matters: the target must be provably inside the board *first*,
    and only then does the path get sampled.  A far-off coordinate would
    otherwise be walked cell by cell before anything rejected it.  This lives
    next to the pricing function so the gate and the event price one intent the
    same way; ``SpatialError`` is raised unchanged and the caller keeps its own
    error surface.
    """

    target_cell = require_target_cell(intent)
    board = combat.get("board") or {}
    start = position_of(combat, str(actor_id))
    footprint = start.get("footprint")
    if (
        isinstance(board, Mapping) and "width" in board and "height" in board
        and not fits_board(board, {**target_cell, "footprint": footprint})
    ):
        raise SpatialError(
            "POSITION_OUT_OF_BOARD", "token does not fit inside the board",
        )
    return difficult_terrain_extra_ft(combat, str(actor_id), target_cell)


def move_cost_ft(
    combat: Mapping[str, Any], actor_id: str, target_cell: Mapping[str, Any],
) -> int:
    """What one grid move costs: the distance plus the price of the path.

    One function, because three callers quote this number — the gate that
    accepts the move, the event that records what it cost, and the staged move
    that records it later.  Three copies of "distance plus terrain" diverge on
    the first day someone adds a fourth kind of ground.
    """

    return spatial_move_cost_ft(combat, actor_id, target_cell) + (
        difficult_terrain_extra_ft(combat, actor_id, target_cell)
    )
