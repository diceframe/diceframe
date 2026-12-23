"""Footprint occupancy helpers for grid combat positions.

The board and geometry contract lives in ``spatial.py``; dynamic footprint
reconciliation (species size effects and start-of-combat placement) lives
here so the base spatial module does not grow another feature hook.
"""

from __future__ import annotations

from typing import Any, Mapping

from .spatial import fits_board, footprint_for_size, occupied_cells, swarm_actor_ids


def space_available(
    combat: Mapping[str, Any], actor_id: str, candidate: Mapping[str, Any],
) -> bool:
    """Whether ``candidate`` fits the board without overlapping another token.

    ``combat`` must already carry the frozen board and every token's current
    position; ``actor_id`` is ignored as an occupant so growing in place is
    checked against the board and the other tokens only.  Swarms share cells,
    matching every other occupancy predicate in ``spatial.py``.
    """

    board = combat.get("board")
    if not isinstance(board, Mapping) or not fits_board(board, candidate):
        return False
    sharing = swarm_actor_ids(combat)
    if str(actor_id) in sharing:
        return True
    claimed: set[tuple[int, int]] = set()
    for other_id, other in (combat.get("spatial_position") or {}).items():
        if str(other_id) == str(actor_id) or not isinstance(other, Mapping):
            continue
        if str(other_id) in sharing:
            continue
        claimed.update(occupied_cells(other))
    return not (claimed & occupied_cells(candidate))


def with_size_footprints(
    positions: Mapping[str, Mapping[str, Any]],
    sizes: Mapping[str, str],
) -> dict[str, dict[str, Any]]:
    """Return ``positions`` with footprints resized from an actor -> size map."""

    updated: dict[str, dict[str, Any]] = {}
    for actor_id, position in positions.items():
        entry = dict(position)
        size = sizes.get(str(actor_id))
        if isinstance(size, str) and size:
            entry["footprint"] = footprint_for_size(size)
        updated[str(actor_id)] = entry
    return updated
