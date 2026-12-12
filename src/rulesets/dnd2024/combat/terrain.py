"""What a move costs: the ground it crosses, and the diagonal it cuts.

An area answers "who is inside" (``obscurement.zone_contains``): it has
members, settles on turn boundaries, and can spare its allies.  Difficult
terrain answers a different question — how expensive is this stretch of ground
to cross — and has no members, no settlement and no favourites.  It borrows the
zone's *geometry* (so a spell's mud disappears when the spell does) and is
priced in the movement layer.

The two prices this module adds to the ruler's distance:

* **Mud.** 2024 charges 1 extra foot per foot actually crossed.  That is a cost
  per foot of *path*, which is why it needs a path: the board's own
  ``spatial.move_cost_ft`` is a straight-line distance and has no notion of what
  lies between the endpoints.
* **Diagonals.** A table variant (``dnd2024.combat.movement.diagonal``) charges
  a diagonal step more than an orthogonal one.  Unlike mud this is a property
  of the lattice, not of the ground, so it is charged to every walker, flyer
  included, and it needs the turn's diagonal count rather than the path's
  contents.  The arithmetic itself lives in :mod:`diagonal`; this module only
  decides what it is applied to.

Everything here is deliberately one owner per question: the gate that accepts a
move, the event that records what it cost and the staged move that records it
later all call :func:`move_cost_ft`, so they cannot quote three different
numbers for one move.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.rulesets.dnd2024.options import option_value

from .diagonal import FLAT, extra_cells, step_extra_cells
from .spatial import SpatialError, fits_board, is_grid, position_of, require_target_cell
from .spatial import move_cost_ft as spatial_move_cost_ft
from .obscurement import zone_contains_cell
from .primitives import actor_kind
from .statblock import movement_mode

__all__ = [
    "DIAGONAL_OPTION",
    "cell_is_difficult",
    "diagonal_mode",
    "difficult_terrain_extra_ft",
    "extra_ft",
    "gate_extra_ft",
    "grid_path_cells",
    "move_cost_ft",
    "movement_mode_of",
]

#: Extra feet per foot crossed, as 2024 states it.  A constant, not a field:
#: nothing in the content varies it, and a declaration nobody varies is a
#: declaration nobody reads.
DIFFICULT_TERRAIN_EXTRA_PER_FT = 1

#: The table rule that decides what a diagonal step is worth.  Read here and
#: nowhere else; the arithmetic it selects lives in :mod:`diagonal`.
DIAGONAL_OPTION = "dnd2024.combat.movement.diagonal"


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


def diagonal_mode(instance: Any) -> str:
    """Which diagonal rule this table plays.

    ``instance`` is ``None`` only for callers that predate the option (a handful
    of tools and unit tests); they get ``flat``, which is exactly the behaviour
    they were written against.  Every production path passes the instance.
    """

    if instance is None:
        return FLAT
    return str(option_value(instance, DIAGONAL_OPTION))


def diagonal_taken(combat: Mapping[str, Any]) -> int:
    """How many diagonals the acting creature has already crossed this turn.

    Turn state, not move state: one turn's movement may arrive as several
    intents, and the variant's parity spans them.  ``economy`` is replaced
    wholesale at every turn boundary, so this resets without a cleanup step.
    """

    economy = combat.get("economy")
    if not isinstance(economy, Mapping):
        return 0
    return int(economy.get("diagonal_steps", 0) or 0)


def _diagonal_steps(start: Mapping[str, Any], target: Mapping[str, Any]) -> int:
    """Diagonal steps in the straight path between two cells (`min(|dx|, |dy|)`)."""

    return min(
        abs(int(target.get("x", 0) or 0) - int(start.get("x", 0) or 0)),
        abs(int(target.get("y", 0) or 0) - int(start.get("y", 0) or 0)),
    )


def _diagonal_extra_ft(
    combat: Mapping[str, Any], actor_id: str, target_cell: Mapping[str, Any],
    mode: str, taken: int,
) -> int:
    """Extra feet the diagonals in this move owe.

    No ``movement_mode_of`` gate, on purpose: mud is a fact about the ground, so
    a flyer is spared it, but a diagonal is a fact about the lattice and a
    flyer crosses the same lattice.  Flight buys the budget, not the geometry.
    """

    if mode == FLAT or not is_grid(combat):
        return 0
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "cell_size" not in board:
        return 0
    cell_size = int(board.get("cell_size", 0) or 0)
    if cell_size <= 0:
        return 0
    start = position_of(combat, actor_id)
    # Defense in depth, same as the mud: a far-off target must not become a
    # price even though this only needs arithmetic.
    if not fits_board(board, {**target_cell, "footprint": start.get("footprint")}):
        return 0
    steps = _diagonal_steps(start, target_cell)
    if steps <= 0:
        return 0
    return extra_cells(mode, steps, taken) * cell_size


def extra_ft(
    combat: Mapping[str, Any], actor_id: str, target_cell: Mapping[str, Any],
    instance: Any = None,
) -> int:
    """Everything the ground and the lattice add on top of the distance."""

    mode = diagonal_mode(instance)
    taken = diagonal_taken(combat)
    return _diagonal_extra_ft(
        combat, actor_id, target_cell, mode, taken,
    ) + difficult_terrain_extra_ft(
        combat, actor_id, target_cell, mode=mode, taken=taken,
    )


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
    *, mode: str = FLAT, taken: int = 0,
) -> int:
    """Extra feet this move owes for the mud it crosses, on top of the distance.

    Zero when the mover is not walking (flight crosses the same ground for
    free), and zero on a theatre board: one dimension has no "which cells did
    you cross", so there is nothing to charge against.  That is the projection's
    limit, not a rule that terrain does not exist there.

    Each crossed step is charged **its own price**, not a flat five feet: when
    the table prices a diagonal at ten, walking that diagonal through mud costs
    twenty, otherwise mud would be cheaper diagonally than straight.  Under
    ``flat`` every step is five and this is byte-for-byte the old number.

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
    # ``grid_path_cells`` steps diagonally first, so the first ``diagonals``
    # cells are the diagonal steps of this move.
    diagonals = _diagonal_steps(start, target_cell)
    extra = 0
    for index, cell in enumerate(cells):
        if not _cell_is_difficult_in(zones, combat, cell, footprint):
            continue
        step = cell_size
        if index < diagonals:
            step += step_extra_cells(mode, taken + index) * cell_size
        extra += step
    return extra * DIFFICULT_TERRAIN_EXTRA_PER_FT


def gate_extra_ft(
    combat: Mapping[str, Any], actor_id: str, intent: Mapping[str, Any],
    instance: Any = None,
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
    return extra_ft(combat, str(actor_id), target_cell, instance)


def move_cost_ft(
    combat: Mapping[str, Any], actor_id: str, target_cell: Mapping[str, Any],
    instance: Any = None,
) -> int:
    """What one grid move costs: the distance plus the price of the path.

    One function, because three callers quote this number — the gate that
    accepts the move, the event that records what it cost, and the staged move
    that records it later.  Three copies of "distance plus terrain" diverge on
    the first day someone adds a fourth kind of ground.
    """

    return spatial_move_cost_ft(combat, actor_id, target_cell) + extra_ft(
        combat, actor_id, target_cell, instance,
    )
