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

Nothing here imports a scene package.  The board arrives as plain data that
``spatial.normalize_board`` already accepted, and a ruleset that knew what a
scene document was would have the dependency pointing the wrong way.
"""

from __future__ import annotations

from typing import Any, Iterable, Iterator, Mapping

__all__ = [
    "board_cell_is_difficult",
    "board_difficult_cells",
    "footprint_cells",
]


def board_difficult_cells(board: Mapping[str, Any]) -> frozenset[tuple[int, int]]:
    """The cells this board itself makes difficult.

    Empty for a board with no terrain: every board that predates the layer, and
    every theater board, has to replay exactly as it did.  A missing layer is
    not a malformed one, so it answers "none", not an error.

    A cell that is not a pair of integers is dropped rather than repaired.  The
    shape is settled once, in ``normalize_board``; a second repair path here
    would be a second answer to what a cell is.
    """

    terrain = board.get("terrain")
    if not isinstance(terrain, Mapping):
        return frozenset()
    cells = terrain.get("difficult")
    if not isinstance(cells, Iterable) or isinstance(cells, (str, bytes)):
        return frozenset()
    parsed: set[tuple[int, int]] = set()
    for cell in cells:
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
