"""Where persistent summons sit in the turn order and on the board.

Summons live in ``ruleset_state.party.summons`` across combats; their
in-combat presence is rebuilt at ``combat.start`` and extended in place by
``summon.created``.  This module owns the shared pieces of that presence:

* the owner's Initiative total a linked summon copies,
* the start-of-combat initiative rows / theater positions / grid cells,
* the linked-slot insertion directly after the owner's first slot.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .initiative import roll_initiative
from .primitives import CombatIntentError
from .spatial import fits_board, footprint_for_size, occupied_cells
from .statblock import initiative_modifier

LINKED_MODES = frozenset({"linked_same_count", "linked_after"})


def owner_initiative_total(combat: Mapping[str, Any], owner_actor_id: str) -> int:
    """The owner's Initiative total in this combat, from the authoritative rows."""

    owner = str(owner_actor_id or "")
    for slot in combat.get("turn_slots") or []:
        if (
            isinstance(slot, Mapping)
            and str(slot.get("actor_id") or "") == owner
            and str(slot.get("kind") or "") == "normal"
        ):
            return int(slot.get("initiative_total", 0) or 0)
    for row in combat.get("initiative_rolls") or []:
        if isinstance(row, Mapping) and str(row.get("actor_id") or "") == owner:
            return int(row.get("total", 0) or 0)
    return 0


def start_initiative(
    summons: Mapping[str, Mapping[str, Any]], rng: Any, payload: Mapping[str, Any],
    initiatives: list[dict[str, Any]], positions: dict[str, int],
) -> None:
    """Append every active summon to the start-of-combat initiative list."""

    totals = {
        str(row.get("actor_id") or ""): int(row.get("total", 0) or 0)
        for row in initiatives
    }
    explicit = payload.get("player_positions") if isinstance(payload, Mapping) else None
    explicit = explicit if isinstance(explicit, Mapping) else {}
    for summon_id in sorted(summons):
        record = summons[summon_id]
        actor_id = str(record.get("actor_id") or "")
        owner = str(record.get("owner_actor_id") or "")
        if not actor_id:
            continue
        mode = str(record.get("initiative_mode") or "own")
        if mode in LINKED_MODES:
            initiatives.append({
                "actor_id": actor_id, "kind": "summon", "modifier": 0,
                "roll": 0, "total": totals.get(owner, 0), "linked": True,
            })
        else:
            modifier = initiative_modifier(record.get("derived") or {})
            initiatives.append({
                "actor_id": actor_id, "kind": "summon", "modifier": modifier,
                **roll_initiative(modifier, [], rng),
            })
        given = explicit.get(summon_id)
        positions[actor_id] = int(
            given if given is not None else positions.get(owner, 0) or 0
        )


def insert_linked_slots(
    slots: list[dict[str, Any]], summons: Mapping[str, Mapping[str, Any]],
    initiatives: list[dict[str, Any]],
) -> None:
    """Insert linked summon slots directly after the owner's first slot."""

    totals = {
        str(row.get("actor_id") or ""): int(row.get("total", 0) or 0)
        for row in initiatives
    }
    inserted: dict[str, int] = {}
    for summon_id in sorted(summons):
        record = summons[summon_id]
        if str(record.get("initiative_mode") or "own") not in LINKED_MODES:
            continue
        actor_id = str(record.get("actor_id") or "")
        owner = str(record.get("owner_actor_id") or "")
        slot = {
            "slot_id": f"{actor_id}#1", "actor_id": actor_id,
            "initiative_total": totals.get(owner, 0), "kind": "linked",
            "follows_actor_id": owner,
        }
        index = next((
            i for i, item in enumerate(slots)
            if str(item.get("actor_id") or "") == owner
            and str(item.get("kind") or "") == "normal"
        ), None)
        if index is None:
            slots.append(slot)
            continue
        offset = inserted.get(owner, 0) + 1
        slots.insert(index + offset, slot)
        inserted[owner] = offset


def place_grid_summons(
    summons: Mapping[str, Mapping[str, Any]], board: Mapping[str, Any],
    grid_positions: dict[str, dict[str, Any]],
) -> None:
    """Give every grid summon without a declared token a free cell by its owner."""

    for summon_id in sorted(summons):
        record = summons[summon_id]
        actor_id = str(record.get("actor_id") or "")
        if not actor_id or actor_id in grid_positions:
            continue
        owner = str(record.get("owner_actor_id") or "")
        owner_position = grid_positions.get(owner)
        if not isinstance(owner_position, Mapping):
            raise CombatIntentError(
                "GRID_SUMMON_NO_SPACE: the summoner has no starting position",
            )
        derived = record.get("derived") or {}
        footprint = footprint_for_size(str(derived.get("size") or ""))
        claimed: set[tuple[int, int]] = set()
        for entry in grid_positions.values():
            if isinstance(entry, Mapping):
                claimed |= occupied_cells(entry)
        cell = _adjacent_free_cell(owner_position, footprint, board, claimed)
        if cell is None:
            raise CombatIntentError(
                "GRID_SUMMON_NO_SPACE: no free cell next to the summoner",
            )
        grid_positions[actor_id] = {
            "x": cell["x"], "y": cell["y"], "footprint": dict(footprint),
        }


def _adjacent_free_cell(
    owner_position: Mapping[str, Any], footprint: Mapping[str, int],
    board: Mapping[str, Any], claimed: set[tuple[int, int]],
) -> dict[str, int] | None:
    """First free cell around the owner's space: right, down, left, up."""

    ox = int(owner_position.get("x", 0) or 0)
    oy = int(owner_position.get("y", 0) or 0)
    owner_footprint = owner_position.get("footprint") or {}
    ow = int(owner_footprint.get("w", 1) or 1)
    oh = int(owner_footprint.get("h", 1) or 1)
    w = int(footprint.get("w", 1) or 1)
    h = int(footprint.get("h", 1) or 1)
    candidates = (
        {"x": ox + ow, "y": oy},
        {"x": ox, "y": oy + oh},
        {"x": ox - w, "y": oy},
        {"x": ox, "y": oy - h},
    )
    for candidate in candidates:
        position = {**candidate, "footprint": {"w": w, "h": h}}
        if not fits_board(board, position):
            continue
        if occupied_cells(position) & claimed:
            continue
        return candidate
    return None
