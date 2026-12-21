"""What a move costs: the ground it crosses, and the diagonal it cuts.

An area answers "who is inside" (``obscurement.zone_contains``): it has
members, settles on turn boundaries, and can spare its allies.  Difficult
terrain answers a different question — how expensive is this stretch of ground
to cross — and has no members, no settlement and no favourites.  It borrows the
zone's *geometry* (so a spell's mud disappears when the spell does) and is
priced in the movement layer.

The prices this module adds to the ruler's distance:

* **Mud.** 2024 charges 1 extra foot per foot actually crossed.  That is a cost
  per foot of *path*, which is why it needs a path: the board's own
  ``spatial.move_cost_ft`` is a straight-line distance and has no notion of what
  lies between the endpoints.
* **Deep water.** The same shape of price, one extra foot per foot, but it is
  charged only to a mover that cannot swim -- which is why it needs the mover's
  own ``swim_speed`` and why the board records the water but never charges for
  it.  Both prices apply when a cell is both, because the book adds them.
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

import heapq
from typing import Any, Iterable, Mapping

from src.rulesets.dnd2024.options import option_value

from .board_terrain import (
    board_deep_water_cells,
    board_difficult_cells,
    board_in_deep_water,
    footprint_cells,
)
from .diagonal import ALTERNATING, FLAT, extra_cells, step_extra_cells
from .spatial import (
    SpatialError,
    distance_ft,
    door_overrides,
    fits_board,
    is_grid,
    occupied_cells,
    position_of,
    require_target_cell,
    swarm_actor_ids,
    wall_blocks,
)
from .spatial import move_cost_ft as spatial_move_cost_ft
from .obscurement import zone_contains_cell
from .primitives import actor_kind
from .statblock import movement_mode
from .zone_walls import combat_zone_walls

__all__ = [
    "DIAGONAL_OPTION",
    "cell_is_difficult",
    "deep_water_extra_ft",
    "diagonal_mode",
    "difficult_terrain_immune",
    "difficult_terrain_extra_ft",
    "extra_ft",
    "gate_extra_ft",
    "grid_path_cells",
    "move_cost_ft",
    "movement_mode_of",
    "reachable_cells",
    "swim_speed_of",
]

#: Extra feet per foot crossed, as 2024 states it.  A constant, not a field:
#: nothing in the content varies it, and a declaration nobody varies is a
#: declaration nobody reads.
DIFFICULT_TERRAIN_EXTRA_PER_FT = 1

#: Extra cell prices a deep-water step owes when the mover cannot swim.  One
#: price per cell means "1 extra foot per foot", which is how the SRD charges
#: deep water -- and it is a separate constant from the mud above because they
#: are separate prices that happen to share a number.  A cell that is both bog
#: and deep water owes both, and that sum (three prices for one five-foot step)
#: is the "2 extra feet per foot" the book describes.
DEEP_WATER_EXTRA_PER_STEP = 1

#: The table rule that decides what a diagonal step is worth.  Read here and
#: nowhere else; the arithmetic it selects lives in :mod:`diagonal`.
DIAGONAL_OPTION = "dnd2024.combat.movement.diagonal"


def movement_mode_of(combat: Mapping[str, Any], actor_id: str) -> str:
    """Which speed funds this actor's movement, from combat state alone.

    Enemies keep their ``speeds`` map in the combat snapshot, so the answer is
    the same one ``movement_budget`` used.  An active form's ``speeds`` are
    projected over the true form's, the same merge ``view`` performs.

    Everyone else answers from the turn's economy snapshot, which carries
    ``fly_speed`` next to ``speed`` (a condition's grant already merged in).
    The same rule decides: flight funds the budget when it is at least as fast
    as walking (``statblock.movement_mode``), a snapshot written before
    ``fly_speed`` existed answers ``walk``, and another actor's economy is not
    this actor's legs -- reading it would spare the mud for the wrong creature.
    """

    kind, raw_id = actor_kind(str(actor_id))
    if kind != "enemy":
        economy = combat.get("economy")
        if (
            not isinstance(economy, Mapping)
            or str(economy.get("actor_id") or "") != str(actor_id)
        ):
            return "walk"
        fly = _feet(economy.get("fly_speed"))
        if fly <= 0:
            return "walk"
        return movement_mode({"walk": _feet(economy.get("speed")), "fly": fly})
    enemies = combat.get("enemies") or {}
    enemy = enemies.get(raw_id) if isinstance(enemies, Mapping) else None
    if not isinstance(enemy, Mapping):
        return movement_mode(None)
    raw_speeds = enemy.get("speeds")
    speeds: dict[str, Any] = dict(raw_speeds) if isinstance(raw_speeds, Mapping) else {}
    form = enemy.get("form")
    if isinstance(form, Mapping) and isinstance(form.get("speeds"), Mapping):
        # ``view`` projects the form's speeds over the true form's, because the
        # legs that fund the budget are the ones currently worn.  Reading the
        # base speeds here would price a flying shape as a walker.
        speeds.update(form["speeds"])
    economy = combat.get("economy")
    if isinstance(economy, Mapping) and str(economy.get("actor_id") or "") == str(actor_id):
        # A carried condition's grant is already merged into this turn's
        # snapshot; the stat block's own map is the floor, never the cap.
        fly = _feet(economy.get("fly_speed"))
        if fly > _feet(speeds.get("fly")):
            speeds["fly"] = fly
    return movement_mode(speeds)


def swim_speed_of(combat: Mapping[str, Any], actor_id: str) -> int:
    """The swim speed this actor has, from combat state alone.

    Deep water is the one price that asks a question about the mover rather
    than about the ground, so this is the whole reason the SRD keeps swim speed
    apart from walk: the same cell costs a farmer double and a shark nothing.

    Enemies answer from the snapshot's ``speeds`` map, merged with an active
    form's, exactly as ``movement_mode_of`` does -- two readers of one field
    must not disagree about which legs are worn.

    Everyone else answers from the turn's economy, which carries ``swim_speed``
    next to ``speed`` because that is where the actor view is already
    snapshotted once per turn.  A snapshot written before this field existed
    has no key and answers 0: "this creature cannot swim" is what every pre-lake
    save meant, and refusing to price its moves would make old tables
    unplayable.  A creature whose economy belongs to someone else answers 0 too
    -- the price is asked about the mover, and another turn's numbers are not
    the mover's.
    """

    kind, raw_id = actor_kind(str(actor_id))
    if kind == "enemy":
        enemies = combat.get("enemies") or {}
        enemy = enemies.get(raw_id) if isinstance(enemies, Mapping) else None
        if not isinstance(enemy, Mapping):
            return 0
        speeds: Mapping[str, Any] = {}
        raw_speeds = enemy.get("speeds")
        if isinstance(raw_speeds, Mapping):
            speeds = raw_speeds
        form = enemy.get("form")
        if isinstance(form, Mapping) and isinstance(form.get("speeds"), Mapping):
            speeds = {**speeds, **form["speeds"]}
        return _feet(speeds.get("swim"))
    economy = combat.get("economy") or {}
    if not isinstance(economy, Mapping):
        return 0
    if str(economy.get("actor_id") or "") != str(actor_id):
        return 0
    return _feet(economy.get("swim_speed"))


def difficult_terrain_immune(combat: Mapping[str, Any], actor_id: str) -> bool:
    """Whether this move's mover ignores difficult terrain.

    A hole in the ground does not cost a creature that "can move across
    difficult terrain without extra movement" (Freedom of Movement).  That is a
    fact about the mover, snapshotted into the turn's economy together with the
    speed types, so this asks the one place the turn's facts already live: the
    mover's own economy.  A snapshot belonging to another actor, or written
    before the field existed, answers ``False`` -- the mover pays until proven
    otherwise.
    """

    economy = combat.get("economy")
    if not isinstance(economy, Mapping) or str(economy.get("actor_id") or "") != str(actor_id):
        return False
    return bool(economy.get("difficult_terrain_immune"))


def _feet(raw: Any) -> int:
    """A speed in feet, with a bool refused rather than counted as one foot."""

    if isinstance(raw, bool) or not isinstance(raw, int):
        return 0
    return max(0, raw)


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
    ground = difficult_terrain_extra_ft(
        combat, actor_id, target_cell, mode=mode, taken=taken,
    ) + deep_water_extra_ft(
        combat, actor_id, target_cell, mode=mode, taken=taken,
    )
    return _diagonal_extra_ft(
        combat, actor_id, target_cell, mode, taken,
    ) + ground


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


def _difficult_marks(combat: Mapping[str, Any]) -> frozenset[tuple[int, int]]:
    """The cells this board itself marks difficult, parsed once per question."""

    board = combat.get("board")
    return board_difficult_cells(board) if isinstance(board, Mapping) else frozenset()


def _deep_water_marks(combat: Mapping[str, Any]) -> frozenset[tuple[int, int]]:
    """The cells this board marks deep, parsed once per question."""

    board = combat.get("board")
    return board_deep_water_cells(board) if isinstance(board, Mapping) else frozenset()


def _cell_is_difficult(
    zones: list[Mapping[str, Any]], marked: frozenset[tuple[int, int]],
    combat: Mapping[str, Any], cell: tuple[int, int],
    footprint: Mapping[str, Any] | None,
) -> bool:
    """One answer for "is this cell difficult", from both sources.

    The two sources are checked here and nowhere else so the gate, the priced
    event and the reachable set cannot each know about a different subset of
    the ground.  ``marked`` is passed in already parsed because the walkers
    below ask this once per candidate cell.
    """

    if _cell_is_difficult_in(zones, combat, cell, footprint):
        return True
    return any(spot in marked for spot in footprint_cells(cell, footprint))


def cell_is_difficult(
    combat: Mapping[str, Any], cell: tuple[int, int],
    footprint: Mapping[str, Any] | None = None,
) -> bool:
    """Whether one grid cell is difficult ground, however it became difficult.

    Two things make ground expensive and they are not alternatives: a spell's
    mud sits in a ``difficult_terrain`` zone and disappears with the spell,
    while a map's bog is a set of cells the scene carries and stays until the
    GM edits it.  A mover pays for both, so this asks both.

    For a zone, the cell is asked through ``obscurement.zone_contains_cell``,
    which asks the same geometry every other "is this inside" question asks.
    Any positive overlap counts, so a cell half under a greased floor is
    difficult: the creature walked through the mud that is in it.

    ``footprint`` is the mover's own size.  A Large creature crossing a muddy
    slab still walks through it when its anchor cell happens to be dry — the
    anchor is where the token is drawn, not where the body is.
    """

    return _cell_is_difficult(
        _difficult_zones(combat), _difficult_marks(combat), combat, cell, footprint,
    )


def difficult_terrain_extra_ft(
    combat: Mapping[str, Any], actor_id: str, target_cell: Mapping[str, Any],
    *, mode: str = FLAT, taken: int = 0,
) -> int:
    """Extra feet this move owes for the mud it crosses, on top of the distance.

    Zero when the mover is not walking (flight crosses the same ground for
    free), zero for a mover that ignores difficult terrain (a carried state's
    ``difficult_terrain_immune``), and zero on a theatre board: one dimension
    has no "which cells did you cross", so there is nothing to charge against.
    That is the projection's limit, not a rule that terrain does not exist there.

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
    # "Mud" is either source: a spell's zone or the map's own marks.  Asking
    # only the zones would price a swamp at zero whenever nobody had cast on it.
    zones = _difficult_zones(combat)
    marked = _difficult_marks(combat)
    if not zones and not marked:
        return 0
    if not is_grid(combat):
        return 0
    if movement_mode_of(combat, actor_id) != "walk":
        return 0
    if difficult_terrain_immune(combat, actor_id):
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
        if not _cell_is_difficult(zones, marked, combat, cell, footprint):
            continue
        step = cell_size
        if index < diagonals:
            step += step_extra_cells(mode, taken + index) * cell_size
        extra += step
    return extra * DIFFICULT_TERRAIN_EXTRA_PER_FT


def deep_water_extra_ft(
    combat: Mapping[str, Any], actor_id: str, target_cell: Mapping[str, Any],
    *, mode: str = FLAT, taken: int = 0,
) -> int:
    """Extra feet this move owes for the deep water it crosses.

    The price is the ground's, not the map's: the board only says "this cell is
    deep", and this function asks the two questions that decide whether anyone
    pays.  A swimmer pays nothing -- swim speed exists precisely so that water
    is not an obstacle to a creature built for it -- and a flyer pays nothing
    for the same reason it is spared the mud: flight funded the budget, so the
    feet are not on the ground.  A walker without a swim speed pays **one cell
    price per deep cell crossed**, on top of the distance and on top of any mud.

    **Both charges apply, they do not compete.**  The SRD's "2 extra feet if the
    water is also difficult terrain" is one extra foot for the water and one for
    the bog, so a cell that is both costs three prices for one step; taking the
    maximum would quietly hand the swamp a discount.  Swim speed spares only the
    water half -- a swimmer still wades through the reeds.

    Each crossed step is charged its own price, not a flat five feet, for the
    same reason the mud is: under a table rule that prices a diagonal at ten,
    deep water crossed diagonally costs twenty, otherwise the water would be
    cheaper to cross sideways.

    Nothing to charge means no path to sample: a board with no deep water
    answers 0 before it looks at the mover, so a far-off coordinate never
    becomes a walk along the line between here and there.
    """

    board = combat.get("board")
    if not isinstance(board, Mapping):
        return 0
    if not board_deep_water_cells(board):
        return 0
    if not is_grid(combat):
        return 0
    if movement_mode_of(combat, actor_id) != "walk":
        return 0
    if swim_speed_of(combat, actor_id) > 0:
        return 0
    if "width" not in board or "height" not in board:
        return 0
    cell_size = int(board.get("cell_size", 0) or 0)
    if cell_size <= 0:
        return 0
    start = position_of(combat, str(actor_id))
    footprint = start.get("footprint") if isinstance(start, Mapping) else None
    if not fits_board(board, {**target_cell, "footprint": footprint}):
        return 0
    cells = grid_path_cells(start, target_cell)
    diagonals = _diagonal_steps(start, target_cell)
    extra = 0
    for index, cell in enumerate(cells):
        if not board_in_deep_water(board, cell, footprint):
            continue
        step = cell_size
        if index < diagonals:
            step += step_extra_cells(mode, taken + index) * cell_size
        extra += step
    return extra * DEEP_WATER_EXTRA_PER_STEP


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


#: The eight cell steps, in a fixed order so a tie is broken the same way twice.
_STEPS: tuple[tuple[int, int], ...] = (
    (1, 0), (0, 1), (-1, 0), (0, -1),
    (1, 1), (1, -1), (-1, 1), (-1, -1),
)


def _cell_position(cell: tuple[int, int], footprint: Any) -> dict[str, Any]:
    """One cell as a position, carrying the mover's own footprint.

    The footprint matters: ``spatial._anchor`` centres a token on
    ``x + w/2``, so a wall is crossed at a different place for a Large mover
    than for a Medium one.  Dropping it here would price and block one creature
    like another.
    """

    position: dict[str, Any] = {"x": cell[0], "y": cell[1]}
    if isinstance(footprint, Mapping):
        position["footprint"] = footprint
    return position


def reachable_cells(
    combat: Mapping[str, Any], actor_id: str, *,
    budget_ft: int, approach_sources: Iterable[str] = (),
    instance: Any = None,
) -> dict[tuple[int, int], int]:
    """Every cell this actor can actually get to, and what the cheapest route costs.

    This answers a different question than ``move_cost_ft``: that one prices the
    straight line the gate will charge for one intent, this one asks which
    cells a *sequence* of legal single-cell moves can reach, and at what price.
    The difference is not academic — ``spatial.check_move`` blocks a straight
    segment that crosses a wall, so without this the only legal answers are
    lines of sight, and a client that draws them refuses moves the server would
    accept.

    Each step is priced the way the gate prices a one-cell move: ``cell_size``
    for the step (diagonals too — ``spatial.distance_ft`` is chebyshev, five
    feet a step) plus ``cell_size`` again when the cell entered is difficult
    terrain and the mover walks.  Same predicates as the gate, so a cell is
    reachable exactly when stepping into it would be accepted.

    What this deliberately does **not** reuse is ``check_move`` itself: it
    prices only from the actor's real position, and a route *around* a wall is
    the whole point of this function.  Reusing the predicates and the unit
    price keeps the two answers from drifting; reusing the gate would have
    meant pretending every intermediate cell is where the token stands.

    The result excludes the starting cell, never enters ``combat``, and is not
    written to any event: a visibility/reachability set that replays would fork
    the transcript (see the line contract, §4.5).
    """

    budget = max(0, int(budget_ft or 0))
    if budget <= 0 or not is_grid(combat):
        return {}
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "width" not in board or "height" not in board:
        return {}
    cell_size = int(board.get("cell_size", 0) or 0)
    if cell_size <= 0:
        return {}
    try:
        start = position_of(combat, str(actor_id))
    except SpatialError:
        # A grid actor without a coordinate is a broken state, not an empty
        # answer to invent.  The caller keeps its own error surface; here the
        # honest projection is "no cells".
        return {}
    footprint = start.get("footprint")
    start_cell = (int(start.get("x", 0) or 0), int(start.get("y", 0) or 0))
    positions = combat.get("spatial_position") or {}
    if not isinstance(positions, Mapping):
        positions = {}
    # The same occupancy rule the gate applies: a swarm shares space both ways,
    # and a swarm therefore claims no cell at all; everyone else owns theirs.
    sharing = swarm_actor_ids(combat)
    mover_shares_space = str(actor_id) in sharing
    claimed: dict[tuple[int, int], str] = {}
    for other_id, other in positions.items():
        if str(other_id) == str(actor_id) or not isinstance(other, Mapping):
            continue
        if str(other_id) in sharing:
            continue
        for cell in occupied_cells(other):
            claimed[cell] = str(other_id)
    sources = [
        str(source_id) for source_id in approach_sources
        if str(source_id) in positions
    ]
    walking = movement_mode_of(combat, str(actor_id)) == "walk"
    doors = door_overrides(combat)
    zone_walls = combat_zone_walls(combat)
    # Parsed once, not once per candidate cell: this loop asks "is it
    # difficult" for every neighbour it expands.  A mover that ignores
    # difficult terrain has no mud to parse: nothing it enters is priced.
    pays_mud = walking and not difficult_terrain_immune(combat, str(actor_id))
    zones = _difficult_zones(combat) if pays_mud else []
    marked = _difficult_marks(combat) if pays_mud else frozenset()
    # Deep water is parsed once for the same reason, and dropped entirely for a
    # swimmer: "does the water cost me anything" is a fact about the mover, not
    # about the cell, so it is not a per-cell question at all.
    deep = (
        _deep_water_marks(combat)
        if walking and swim_speed_of(combat, str(actor_id)) <= 0
        else frozenset()
    )
    mode = diagonal_mode(instance)
    start_parity = (diagonal_taken(combat) % 2) if mode == ALTERNATING else 0
    start_state = (start_cell, start_parity)
    best_state: dict[tuple[tuple[int, int], int], int] = {start_state: 0}
    frontier: list[tuple[int, tuple[int, int], int]] = [(0, start_cell, start_parity)]
    while frontier:
        cost, cell, parity = heapq.heappop(frontier)
        if cost != best_state.get((cell, parity)):
            continue  # a cheaper route to this cell landed while it sat here
        here = _cell_position(cell, footprint)
        for step_x, step_y in _STEPS:
            target = (cell[0] + step_x, cell[1] + step_y)
            candidate = _cell_position(target, footprint)
            if not fits_board(board, candidate):
                continue
            if not mover_shares_space and any(
                occupied in claimed for occupied in occupied_cells(candidate)
            ):
                continue
            if wall_blocks(
                board, here, candidate, channel="move", doors=doors,
                extra_walls=zone_walls,
            ):
                continue
            if _approaches_source(board, here, candidate, sources, positions):
                continue
            is_diag = step_x != 0 and step_y != 0
            step_base = cell_size
            next_parity = parity
            if is_diag:
                step_base += step_extra_cells(mode, parity) * cell_size
                if mode == ALTERNATING:
                    next_parity = (parity + 1) % 2
            step_cost = step_base
            if walking and _cell_is_difficult(
                zones, marked, combat, target, footprint,
            ):
                step_cost += step_base * DIFFICULT_TERRAIN_EXTRA_PER_FT
            if deep and any(
                spot in deep for spot in footprint_cells(target, footprint)
            ):
                step_cost += step_base * DEEP_WATER_EXTRA_PER_STEP
            total = cost + step_cost
            if total > budget:
                continue
            next_state = (target, next_parity)
            if total < best_state.get(next_state, budget + 1):
                best_state[next_state] = total
                heapq.heappush(frontier, (total, target, next_parity))
    best: dict[tuple[int, int], int] = {}
    for (cell, _parity), cost in best_state.items():
        if cell == start_cell:
            continue
        if cost < best.get(cell, budget + 1):
            best[cell] = cost
    return best


def _approaches_source(
    board: Mapping[str, Any], here: Mapping[str, Any],
    candidate: Mapping[str, Any], sources: Iterable[str],
    positions: Mapping[str, Any],
) -> bool:
    """Whether this one step ends closer to a source it must not approach.

    Frightened says "can't move closer", and it is judged per move — the gate
    refuses the whole intent if its end point is nearer.  A route that walks
    sideways and then away is therefore legal, which is why the test is on the
    single step rather than on the start of the route.
    """

    for source_id in sources:
        position = positions.get(source_id)
        if not isinstance(position, Mapping):
            continue
        if distance_ft(board, candidate, position) < distance_ft(board, here, position):
            return True
    return False
