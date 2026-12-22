"""Construct presence reducers: create, move and remove (S0-SUMMON S3).

A construct is a spell object with a position on the battlefield and nothing
else: no turn slot, no hit points, no stat block.  One record per
``(spell, caster)`` lives in ``combat["constructs"]``; casting the spell again
replaces the record under the same id, concentration ending removes it through
``reducer_conditions`` and expiry emits an explicit removal.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from .reducer_common import EventHandler, ReduceContext
from .spatial import fits_board


def _combat_of(snapshot: dict[str, Any]) -> dict[str, Any]:
    combat = (snapshot.get("ruleset_state") or {}).get("combat")
    if not isinstance(combat, dict):
        raise EventBatchError("combat state is missing for a construct")
    return combat


def _require_board_cell(combat: Mapping[str, Any], cell: Any, message: str) -> None:
    board = combat.get("board")
    if not isinstance(board, Mapping) or "cell_size" not in board:
        raise EventBatchError("construct cell placement needs a grid board")
    if not isinstance(cell, Mapping):
        raise EventBatchError(message)
    if not fits_board(board, {
        "x": int(cell.get("x", 0) or 0),
        "y": int(cell.get("y", 0) or 0),
        "footprint": {"w": 1, "h": 1},
    }):
        raise EventBatchError("construct placement is outside the board")


def _reduce_construct_created(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = _combat_of(snapshot)
    construct_id = str(event.get("construct_id") or "")
    record = event.get("record")
    if not construct_id or not isinstance(record, Mapping):
        raise EventBatchError("construct record is invalid")
    if "cell" in record:
        _require_board_cell(combat, record.get("cell"), "construct cell placement is invalid")
    store = combat.get("constructs")
    if not isinstance(store, dict):
        store = {}
        combat["constructs"] = store
    # Recasting the same spell (or channeling a new one) replaces the record:
    # the 2024 wording says the earlier one exists no more.
    store[construct_id] = deepcopy(dict(record))


def _reduce_construct_moved(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = _combat_of(snapshot)
    construct_id = str(event.get("construct_id") or "")
    store = combat.get("constructs")
    record = store.get(construct_id) if isinstance(store, dict) else None
    if not isinstance(record, dict):
        raise EventBatchError("a moved construct does not exist")
    if "cell" in event:
        _require_board_cell(combat, event.get("cell"), "construct move needs a cell")
        record["cell"] = {"x": int(event["cell"].get("x", 0) or 0),
                          "y": int(event["cell"].get("y", 0) or 0)}
        record.pop("position", None)
    elif "position" in event:
        record["position"] = int(event.get("position", 0) or 0)
        record.pop("cell", None)


def _reduce_construct_removed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = (snapshot.get("ruleset_state") or {}).get("combat")
    if not isinstance(combat, dict):
        return
    store = combat.get("constructs")
    if isinstance(store, dict):
        store.pop(str(event.get("construct_id") or ""), None)


CONSTRUCT_HANDLERS: dict[str, EventHandler] = {
    "dnd2024.construct.created": _reduce_construct_created,
    "dnd2024.construct.moved": _reduce_construct_moved,
    "dnd2024.construct.removed": _reduce_construct_removed,
}
