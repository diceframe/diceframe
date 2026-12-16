"""The ground the map itself is made of.

Difficult terrain arrives at ``terrain.cell_is_difficult`` from two sources that
look nothing alike:

* a spell's mud is a **zone** — geometry, members, a settlement rule, an end;
* a map's mud is a **mark on the board** — a cartographer said these cells are
  bog, and they stay bog until the GM edits the scene.

Only the second kind lives here.  It is a set of whole cells, so the question is
"does the body overlap any of them", asked with the same rectangle the token is
drawn with.  Reusing ``obscurement.zone_contains_cell`` was tempting and wrong:
a zone carries an area in feet and a projection, while a board's cells are
already the answer, and turning one into the other would invent a geometry the
map never had.

The same block also carries **static obscurement**, and it is here for the same
reason: a fog bank drawn on the map is a mark, not a zone.  The two facts stay
separate -- a bog costs movement and hides nothing, a fog bank hides and costs
nothing -- so they are two readers over one block, not one reader over a merged
set.

**Deep water** is the third mark and the third reader.  It is not a wall, which
is the shape the first draft reached for: a wall is an unconditional fact about
a cell, and it would stop the shark with a swim speed as firmly as the farmer
without one -- the exact scene the rule exists for.  So the board only records
"this cell is deep"; whether entering it costs extra is a question about the
mover, asked in ``terrain`` where the mover's speeds are known.  Shallow water
is folded into ``difficult`` by the compiler and never appears here: on the
board the two are the same price to a walker, and a separate shallow list would
be a second answer to the same question.

Two jobs live here and they are not the same job.  ``normalize_terrain`` is the
**contract**: it runs once, in ``spatial.normalize_board``, and refuses anything
malformed, because a snapshot that lies about its own shape cannot be replayed.
The readers below it are deliberately **lenient** -- they answer "none" for
whatever they cannot parse, so a board that reached them already survived the
contract and a second refusal would only turn a stray cell into an unstartable
combat.

Nothing here imports a scene package.  The board arrives as plain data that
``spatial.normalize_board`` already accepted, and a ruleset that knew what a
scene document was would have the dependency pointing the wrong way.
"""

from __future__ import annotations

from typing import Any, Iterable, Iterator, Mapping

from .spatial_walls import SpatialError

__all__ = [
    "board_cell_is_difficult",
    "board_cell_obscurement",
    "board_deep_water_cells",
    "board_difficult_cells",
    "board_in_deep_water",
    "board_obscured_cells",
    "footprint_cells",
    "normalize_terrain",
]

#: The two levels a board may mark, least to most obscuring.  ``none`` is
#: absent on purpose: a board never writes "this cell is clear", it simply does
#: not mention the cell.  Same ladder as ``obscurement.OBSCUREMENT_LEVELS``
#: without the floor -- that tuple cannot be imported here without inverting the
#: dependency, since ``obscurement`` reads the board.
OBSCURED_LEVELS: tuple[str, ...] = ("lightly", "heavily")


def _cell_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise SpatialError("INVALID_BOARD", f"{label} must be an integer >= 0")
    return value


def _cell_pairs(raw: Any, label: str) -> list[list[int]]:
    """A stored cell list, refused loudly rather than repaired."""

    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SpatialError("INVALID_BOARD", f"{label} must be an array")
    cells: list[list[int]] = []
    for index, cell in enumerate(raw):
        if not isinstance(cell, (list, tuple)) or len(cell) != 2:
            raise SpatialError("INVALID_BOARD", f"{label}[{index}] must be a cell")
        cells.append([
            _cell_int(cell[0], f"{label}[{index}][0]"),
            _cell_int(cell[1], f"{label}[{index}][1]"),
        ])
    return cells


def _obscured_block(raw: Any) -> dict[str, list[list[int]]]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise SpatialError("INVALID_BOARD", "board.terrain.obscured must be an object")
    unknown = sorted(set(raw) - set(OBSCURED_LEVELS))
    if unknown:
        # Refused, not ignored: dropping it would turn "heavily obscured" into
        # clear air, the one direction a player cannot see from the table.
        raise SpatialError(
            "INVALID_BOARD",
            f"board.terrain.obscured has unknown level: {unknown[0]!r}",
        )
    settled: dict[str, list[list[int]]] = {}
    for level in OBSCURED_LEVELS:
        cells = _cell_pairs(raw.get(level), f"board.terrain.obscured.{level}")
        if cells:
            settled[level] = cells
    return settled


def normalize_terrain(raw: Any) -> dict[str, Any]:
    """Settle a board's terrain block, or ``{}`` when the board has none.

    Optional by design: every board written before this layer existed has no
    terrain, and a theater board has none either, so a missing block answers
    "no terrain" and replays unchanged.  A block that *is* present is a claim
    about the map and is checked -- a bad cell here would otherwise be dropped
    one layer down, silently turning a bog into flat ground.

    A level with no cells is dropped; an empty block is dropped entirely.  Both
    are absences, and ``{}`` must keep meaning "this board never asked".
    """

    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise SpatialError("INVALID_BOARD", "board.terrain must be an object")
    difficult = _cell_pairs(raw.get("difficult"), "board.terrain.difficult")
    obscured = _obscured_block(raw.get("obscured"))
    deep_water = _cell_pairs(raw.get("deep_water"), "board.terrain.deep_water")
    block: dict[str, Any] = {}
    if difficult:
        block["difficult"] = difficult
    if obscured:
        block["obscured"] = obscured
    if deep_water:
        block["deep_water"] = deep_water
    return block


def _cell_set(raw: Any) -> frozenset[tuple[int, int]]:
    """Whole cells from whatever a board block held, dropping what is not one.

    A cell that is not a pair of integers is dropped rather than repaired.  The
    shape is settled once, in ``normalize_board``; a second repair path here
    would be a second answer to what a cell is.
    """

    if not isinstance(raw, Iterable) or isinstance(raw, (str, bytes)):
        return frozenset()
    parsed: set[tuple[int, int]] = set()
    for cell in raw:
        if not isinstance(cell, Iterable) or isinstance(cell, (str, bytes)):
            continue
        pair = list(cell)
        if len(pair) != 2:
            continue
        x, y = pair
        if isinstance(x, bool) or isinstance(y, bool):
            continue
        if isinstance(x, int) and isinstance(y, int):
            parsed.add((x, y))
    return frozenset(parsed)


def board_difficult_cells(board: Mapping[str, Any]) -> frozenset[tuple[int, int]]:
    """The cells this board itself makes difficult.

    Empty for a board with no terrain: every board that predates the layer, and
    every theater board, has to replay exactly as it did.  A missing layer is
    not a malformed one, so it answers "none", not an error.
    """

    terrain = board.get("terrain")
    if not isinstance(terrain, Mapping):
        return frozenset()
    return _cell_set(terrain.get("difficult"))


def board_obscured_cells(
    board: Mapping[str, Any], level: str,
) -> frozenset[tuple[int, int]]:
    """The cells this board marks with one obscurement level.

    Missing is "none", same as difficult ground: a map that never mentioned
    obscurement is not a map that answered "clear air".
    """

    terrain = board.get("terrain")
    if not isinstance(terrain, Mapping):
        return frozenset()
    block = terrain.get("obscured")
    if not isinstance(block, Mapping):
        return frozenset()
    return _cell_set(block.get(level))


def board_cell_obscurement(
    board: Mapping[str, Any], cell: tuple[int, int],
    footprint: Mapping[str, Any] | None = None,
) -> str:
    """The heaviest static obscurement the map puts on a body at ``cell``.

    Heaviest wins across the footprint, matching the zone rule: a Large
    creature whose anchor cell sits beside the fog is still standing in fog,
    and half a body in fog is a body an archer cannot make out.  ``none`` for a
    board that marks nothing, which is every theater board.
    """

    occupied = list(footprint_cells(cell, footprint))
    for level in ("heavily", "lightly"):
        cells = board_obscured_cells(board, level)
        if cells and any(marked in cells for marked in occupied):
            return level
    return "none"


def board_deep_water_cells(board: Mapping[str, Any]) -> frozenset[tuple[int, int]]:
    """The cells this board marks as deep water.

    Missing is "no deep water", same as the other two marks: a map that never
    mentioned a lake is not a map that answered "dry land here".
    """

    terrain = board.get("terrain")
    if not isinstance(terrain, Mapping):
        return frozenset()
    return _cell_set(terrain.get("deep_water"))


def board_in_deep_water(
    board: Mapping[str, Any], cell: tuple[int, int],
    footprint: Mapping[str, Any] | None = None,
) -> bool:
    """Whether a body at ``cell`` stands in water deep enough to cost extra.

    Any overlap counts, the same rule as bog and fog: a horse half in the lake
    is swimming, and the anchor cell is where the token is drawn.  This answers
    only "is the ground deep" -- whether that costs anything is the mover's
    question, answered in ``terrain``, because a shark pays nothing.
    """

    cells = board_deep_water_cells(board)
    if not cells:
        return False
    return any(marked in cells for marked in footprint_cells(cell, footprint))


def footprint_cells(
    cell: tuple[int, int], footprint: Mapping[str, Any] | None,
) -> Iterator[tuple[int, int]]:
    """Every cell a token anchored at ``cell`` occupies.

    The rectangle grows right and down from the anchor, which is how the board
    lays out the token and how ``spatial._footprint_rect`` measures it.  Growing
    it any other way would put a Large creature's body one cell away from where
    it is drawn.
    """

    width = height = 1
    if isinstance(footprint, Mapping):
        try:
            width = max(1, int(footprint.get("w", 1) or 1))
            height = max(1, int(footprint.get("h", 1) or 1))
        except (TypeError, ValueError):  # a malformed size is one cell
            width = height = 1
    for dx in range(width):
        for dy in range(height):
            yield (cell[0] + dx, cell[1] + dy)


def board_cell_is_difficult(
    board: Mapping[str, Any], cell: tuple[int, int],
    footprint: Mapping[str, Any] | None = None,
) -> bool:
    """Whether a body at ``cell`` stands on ground the map marks difficult.

    Any overlap counts, matching the zone rule: a Large creature whose dry
    anchor cell sits beside the bog is still walking through the bog.  The
    anchor is where the token is drawn, not where the body is.
    """

    cells = board_difficult_cells(board)
    if not cells:
        return False
    return any(marked in cells for marked in footprint_cells(cell, footprint))
