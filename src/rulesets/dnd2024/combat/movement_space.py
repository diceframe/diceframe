"""Creature spaces on the grid: who owns a cell and who may cross it.

2024 "Moving Around Other Creatures" is one rule shared by three questions the
engine asks about a move: which cells a path crosses (``grid_path_cells``),
who occupies them (``occupied_cells`` / ``claimed_cells``), and whether this
mover may enter an occupied space (``may_pass_creature_space``).  A second
question is priced rather than refused: another creature's space is Difficult
Terrain unless that creature is Tiny or the mover's ally
(``space_is_difficult``).

The gate (``spatial.check_move``), the price (``terrain.extra_ft``) and the
reachable projection all read these functions, so a cell cannot be blocked for
one reader and affordable for another.  Actor facts come from the combat
projection (``movement_context``): ``side``, ``size``, ``incapacitated`` and
the species ``creature_space_passage`` declaration.  Missing facts fail
closed: an unresolved occupant blocks and counts as difficult.  Swarms share
space with everyone, claim no cell, and are filtered by the callers as before.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .primitives import SIZE_CODES


def occupied_cells(position: Mapping[str, Any]) -> set[tuple[int, int]]:
    footprint = position.get("footprint") or {}
    width = int(footprint.get("w", 1) or 1)
    height = int(footprint.get("h", 1) or 1)
    x = int(position.get("x", 0) or 0)
    y = int(position.get("y", 0) or 0)
    return {
        (x + dx, y + dy) for dx in range(width) for dy in range(height)
    }


def claimed_cells(
    positions: Mapping[str, Any], *, mover_id: str, sharing: Iterable[str],
) -> dict[tuple[int, int], str]:
    """Cells held by someone other than ``mover_id``, mapped to their owner.

    Swarms are skipped on both sides of the sharing rule: they claim no cell
    and may enter others' cells, which the gate applies separately.
    """

    share = {str(actor_id) for actor_id in sharing}
    claimed: dict[tuple[int, int], str] = {}
    for other_id, other in positions.items():
        if str(other_id) == mover_id or not isinstance(other, Mapping):
            continue
        if str(other_id) in share:
            continue
        for cell in occupied_cells(other):
            claimed[cell] = str(other_id)
    return claimed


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
    target cell is included because entering it does.  The gate passes
    ``[:-1]`` to ask about intermediate cells only: the target cell is already
    refused as a stopping place when occupied.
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


def grid_path_footprints(
    start: Mapping[str, Any], end: Mapping[str, Any],
) -> list[set[tuple[int, int]]]:
    """The cells newly covered at each step of a footprint mover's path.

    A Large token sweeps its whole base, not just its anchor.  Subtracting the
    previous footprint lists each cell once when the body enters it, so a
    blocker in a cell the anchor never visits still blocks, and a creature's
    space is not charged again on every later step that still overlaps it.
    """

    footprint = start.get("footprint") if isinstance(start, Mapping) else None
    previous = occupied_cells(start)
    steps: list[set[tuple[int, int]]] = []
    for x, y in grid_path_cells(start, end):
        current = occupied_cells({"x": x, "y": y, "footprint": footprint})
        steps.append(current - previous)
        previous = current
    return steps


def size_at_least_one_larger(size: str, base: str) -> bool:
    """Whether ``size`` is at least one category larger than ``base``."""

    size = str(size or "").strip().lower()
    base = str(base or "").strip().lower()
    if size not in SIZE_CODES or base not in SIZE_CODES:
        return False
    return SIZE_CODES.index(size) > SIZE_CODES.index(base)


def _size_rank(fact: Mapping[str, Any]) -> int | None:
    size = str(fact.get("size") or "").strip().lower()
    if size not in SIZE_CODES:
        return None
    return SIZE_CODES.index(size)


def _same_side(mover: Mapping[str, Any], occupant: Mapping[str, Any]) -> bool:
    side = str(mover.get("side") or "")
    return bool(side) and side == str(occupant.get("side") or "")


def may_pass_creature_space(
    mover: Mapping[str, Any] | None, occupant: Mapping[str, Any] | None,
) -> bool:
    """Whether ``mover`` may move through ``occupant``'s space.

    Passing is allowed through an ally, a dead creature, a creature with the
    Incapacitated condition, a Tiny creature, or a creature at least two sizes
    larger or smaller.  A species ``creature_space_passage`` (Halfling Nimbleness)
    additionally opens every creature larger than the mover.  Unknown facts
    answer ``False`` so a token the engine cannot classify is never crossed.
    """

    if not isinstance(mover, Mapping) or not isinstance(occupant, Mapping):
        return False
    if _same_side(mover, occupant):
        return True
    if occupant.get("dead") is True:
        return True
    if occupant.get("incapacitated") is True:
        return True
    occupant_rank = _size_rank(occupant)
    mover_rank = _size_rank(mover)
    if occupant_rank == 0:
        return True
    if occupant_rank is None or mover_rank is None:
        return False
    if abs(occupant_rank - mover_rank) >= 2:
        return True
    return bool(mover.get("pass_larger")) and occupant_rank > mover_rank


def space_is_difficult(
    mover: Mapping[str, Any] | None, occupant: Mapping[str, Any] | None,
) -> bool:
    """Whether ``occupant``'s space is Difficult Terrain for ``mover``.

    "Another creature's space is Difficult Terrain unless that creature is Tiny
    or your ally."  Incapacitated or not, the space is passable and expensive
    unless the occupant is Tiny or an ally; unknown facts answer ``True``
    (fail closed) and a Tiny occupant is never difficult.
    """

    if not isinstance(occupant, Mapping):
        return True
    if _size_rank(occupant) == 0:
        return False
    if not isinstance(mover, Mapping):
        return True
    return not _same_side(mover, occupant)


def space_passage_blocker(
    mover_id: str, footprints: Iterable[Iterable[tuple[int, int]]],
    claimed: Mapping[tuple[int, int], str],
    space: Mapping[str, Mapping[str, Any]] | None,
    *, mover_shares_space: bool = False,
) -> str | None:
    """First occupant blocking passage through ``footprints``, or ``None``."""

    if mover_shares_space:
        return None
    mover = space.get(str(mover_id)) if isinstance(space, Mapping) else None
    for footprint in footprints:
        for cell in footprint:
            other = claimed.get(cell)
            if not other:
                continue
            occupant = space.get(other) if isinstance(space, Mapping) else None
            if not may_pass_creature_space(mover, occupant):
                return other
    return None
