"""Summon presence reducers: create, retire, and the shared dismiss helper.

A summon record lives in ``ruleset_state.party.summons`` across combats; its
in-combat presence (initiative, positions, reactions, turn slot) lives in
``combat``.  This module owns both halves of the lifecycle so every dismiss
path (zero HP, caster death, spell end) removes exactly the same facts.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from .attachments import release_attachments
from .reducer_common import EventHandler, ReduceContext, conditions_for_actor, release_grapples_of
from .scene_objects import consumed_remains_ids, restore_remains_record
from .spatial import fits_board, footprint_for_size
from .summon_presence import LINKED_MODES, owner_initiative_total


def _summons_store(snapshot: dict[str, Any]) -> dict[str, Any]:
    state = snapshot.setdefault("ruleset_state", {})
    party = state.setdefault("party", {})
    return party.setdefault("summons", {})


def _apply_placement(
    combat: dict[str, Any], record: Mapping[str, Any], placement: Mapping[str, Any],
) -> None:
    actor_id = str(record.get("actor_id") or "")
    if "cell" in placement:
        board = combat.get("board")
        if not isinstance(board, Mapping) or "cell_size" not in board:
            raise EventBatchError("summon cell placement needs a grid board")
        raw = placement.get("cell")
        cell = raw if isinstance(raw, Mapping) else {}
        size = str((record.get("derived") or {}).get("size") or "")
        position = {
            "x": int(cell.get("x", 0) or 0),
            "y": int(cell.get("y", 0) or 0),
            "footprint": footprint_for_size(size),
        }
        if not fits_board(board, position):
            raise EventBatchError("summon placement is outside the board")
        combat.setdefault("spatial_position", {})[actor_id] = position
    elif "position" in placement:
        combat.setdefault("positions", {})[actor_id] = int(
            placement.get("position", 0) or 0
        )


def _insert_turn_slot(
    combat: dict[str, Any], record: Mapping[str, Any], event: Mapping[str, Any],
) -> None:
    slots = combat.get("turn_slots")
    if not isinstance(slots, list):
        return
    actor_id = str(record.get("actor_id") or "")
    existing = next((
        slot for slot in slots
        if isinstance(slot, dict) and str(slot.get("actor_id") or "") == actor_id
    ), None)
    mode = str(record.get("initiative_mode") or "own")
    owner = str(record.get("owner_actor_id") or "")
    initiative = event.get("initiative") if isinstance(event.get("initiative"), Mapping) else {}
    if mode in LINKED_MODES:
        total = owner_initiative_total(combat, owner)
        slot: dict[str, Any] = {
            "slot_id": f"{actor_id}#1", "actor_id": actor_id,
            "initiative_total": total, "kind": "linked",
            "follows_actor_id": owner,
        }
        roll_row: dict[str, Any] = {
            "actor_id": actor_id, "roll": 0, "modifier": 0, "total": total,
            "kind": "summon", "linked": True, "joined_late": True,
        }
    else:
        total = int(initiative.get("total", 0) or 0)
        slot = {
            "slot_id": f"{actor_id}#1", "actor_id": actor_id,
            "initiative_total": total, "kind": "normal",
        }
        roll_row = {
            "actor_id": actor_id,
            "roll": int(initiative.get("roll", 0) or 0),
            "modifier": int(initiative.get("modifier", 0) or 0),
            "total": total, "kind": "summon", "joined_late": True,
        }
    rolls = combat.setdefault("initiative_rolls", [])
    existing_row = next((
        row for row in rolls
        if isinstance(row, dict) and str(row.get("actor_id") or "") == actor_id
    ), None)
    if existing is not None:
        # 同 id 的槽还在（退场后被重施）：原位复活，不重复插槽、不挪回合。
        existing.pop("retired", None)
        existing["initiative_total"] = total
        if existing_row is not None:
            existing_row.clear()
            existing_row.update(roll_row)
        else:
            rolls.append(roll_row)
        return
    index = max(0, min(len(slots), int(combat.get("turn_index", 0) or 0) + 1))
    slots.insert(index, slot)
    if existing_row is None:
        rolls.append(roll_row)


def _reduce_summon_created(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    summons = _summons_store(snapshot)
    summon_id = str(event.get("summon_id") or "")
    record = event.get("record")
    if not summon_id or not isinstance(record, Mapping):
        raise EventBatchError("summon record is invalid")
    if summon_id in summons and not event.get("replaces"):
        raise EventBatchError("a summon with this id already exists and is not replaced")
    summons[summon_id] = deepcopy(dict(record))
    combat = snapshot["ruleset_state"].get("combat")
    if not isinstance(combat, dict) or str(combat.get("status") or "") != "active":
        return
    stored = summons[summon_id]
    actor_id = str(event.get("actor_id") or stored.get("actor_id") or "")
    placement = event.get("placement")
    if isinstance(placement, Mapping) and placement:
        _apply_placement(combat, stored, placement)
    if actor_id in (combat.get("initiative") or []):
        return
    combat.setdefault("initiative", []).append(actor_id)
    combat.setdefault("reactions", {})[actor_id] = 1
    _insert_turn_slot(combat, stored, event)


def dismiss_summons_for_actor_remains(snapshot: dict[str, Any], actor_id: str) -> None:
    """Dismiss any live remains-servants consuming ``actor_id``'s remains."""

    state = snapshot.get("ruleset_state") or {}
    combat = state.get("combat")
    combat_dict = combat if isinstance(combat, dict) else None
    targets = set(consumed_remains_ids(combat_dict, actor_id))
    if not targets:
        return
    party = state.get("party") or {}
    summons = party.get("summons") or {}
    for summon_id in sorted(list(summons)):
        record = summons.get(summon_id)
        if (
            isinstance(record, Mapping)
            and str(record.get("summon_kind") or "") == "remains"
            and str(record.get("remains_object_id") or "") in targets
        ):
            dismiss_summon(snapshot, combat_dict, str(summon_id))


def dismiss_summon(
    snapshot: dict[str, Any], combat: Mapping[str, Any] | None, summon_id: str,
) -> None:
    """Remove one summon record and every in-combat fact that pointed at it."""

    state = snapshot.get("ruleset_state") or {}
    party = state.get("party") if isinstance(state, Mapping) else None
    summons = party.get("summons") if isinstance(party, Mapping) else None
    if not isinstance(summons, dict):
        return
    record = summons.get(str(summon_id))
    if not isinstance(record, Mapping):
        return
    if str(record.get("summon_kind") or "") == "remains":
        restore_remains_record(
            combat, str(record.get("remains_object_id") or ""),
            str(record.get("actor_id") or ""),
        )
    if not isinstance(combat, dict) or str(combat.get("status") or "") != "active":
        summons.pop(str(summon_id), None)
        return
    actor_id = str(record.get("actor_id") or "")
    release_attachments(combat, actor_id)
    release_grapples_of(snapshot, combat, actor_id, conditions_for_actor)
    (combat.get("grapples") or {}).pop(actor_id, None)
    summons.pop(str(summon_id), None)
    initiative = combat.get("initiative")
    if isinstance(initiative, list):
        combat["initiative"] = [
            actor for actor in initiative if str(actor) != actor_id
        ]
    for key in ("positions", "spatial_position", "reactions"):
        mapping = combat.get(key)
        if isinstance(mapping, dict):
            mapping.pop(actor_id, None)
    slots = combat.get("turn_slots")
    if isinstance(slots, list):
        for slot in slots:
            if isinstance(slot, dict) and str(slot.get("actor_id") or "") == actor_id:
                slot["retired"] = True


def dismiss_owned(
    snapshot: dict[str, Any], combat: Mapping[str, Any] | None,
    owner_actor_id: str, reason: str,
) -> None:
    """Dismiss every active summon of one owner whose record names ``reason``."""

    state = snapshot.get("ruleset_state") or {}
    party = state.get("party") if isinstance(state, Mapping) else None
    summons = party.get("summons") if isinstance(party, Mapping) else None
    if not isinstance(summons, dict):
        return
    for summon_id in sorted(list(summons)):
        record = summons.get(summon_id)
        if not isinstance(record, Mapping):
            continue
        if str(record.get("owner_actor_id") or "") != str(owner_actor_id):
            continue
        if reason not in (record.get("dismiss_on") or []):
            continue
        dismiss_summon(snapshot, combat, summon_id)


def _stored_summons(snapshot: dict[str, Any]) -> Mapping[str, Any]:
    state = snapshot.get("ruleset_state") or {}
    party = state.get("party") if isinstance(state, Mapping) else None
    summons = party.get("summons") if isinstance(party, Mapping) else None
    return summons if isinstance(summons, Mapping) else {}


def _reduce_summon_reasserted(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    summons = _stored_summons(snapshot)
    deadline = event.get("control_expires_at_minute")
    summon_ids = event.get("summon_ids")
    if isinstance(deadline, bool) or not isinstance(deadline, int) or not isinstance(summon_ids, list):
        raise EventBatchError("summon reassert event is invalid")
    for summon_id in summon_ids:
        record = summons.get(str(summon_id))
        if not isinstance(record, dict):
            raise EventBatchError("a reasserted summon does not exist")
        record["control_expires_at_minute"] = int(deadline)


def _reduce_summon_commanded(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    summons = _stored_summons(snapshot)
    summon_ids = event.get("summon_ids")
    if not isinstance(summon_ids, list) or not summon_ids:
        raise EventBatchError("summon command names no summons")
    for summon_id in summon_ids:
        record = summons.get(str(summon_id))
        if not isinstance(record, dict):
            raise EventBatchError("a commanded summon does not exist")
        record["commanded"] = True


def _reduce_summon_dismissed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    summon_id = str(event.get("summon_id") or "")
    if not summon_id:
        raise EventBatchError("a dismissed summon does not exist")
    if summon_id not in _stored_summons(snapshot):
        # Two causes can name one servant in the same batch (its control
        # deadline sweeping while the caster dies, or the servant drops to
        # zero HP): the first dismissal already removed it, so a repeated
        # dismissal is a no-op instead of failing the whole batch.
        return
    dismiss_summon(snapshot, snapshot["ruleset_state"].get("combat"), summon_id)


SUMMON_HANDLERS: dict[str, EventHandler] = {
    "dnd2024.summon.created": _reduce_summon_created,
    "dnd2024.summon.reasserted": _reduce_summon_reasserted,
    "dnd2024.summon.commanded": _reduce_summon_commanded,
    "dnd2024.summon.dismissed": _reduce_summon_dismissed,
}
