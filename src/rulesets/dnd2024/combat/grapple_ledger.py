"""Grapple ledger: who holds whom, how far it reaches, and when distance ends it.

``combat["grapples"]`` is keyed by the held creature.  It exists because the
Grappled condition is a *relationship*: the target's condition row alone does
not say who holds it, and several rules read that answer (moving out of reach,
the grappler going down, dragging a held creature).  S0-MM18 adds the grapple's
range to the record and judges distance once per batch, after every position
event has landed -- a drag's paired moves must not be judged halfway through.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .primitives import linked_grapple_condition_codes
from .spatial import SpatialError, distance_between, is_grid

#: 没写射程的擒抱按 5 尺读（玩家徒手擒抱固定 5 尺；旧存档里的账本也没有这个键）。
DEFAULT_GRAPPLE_RANGE_FT = 5


def grapple_started_event(
    applied: dict[str, Any], range_ft: int = 0,
) -> dict[str, Any] | None:
    """The ledger-opening event for a landed ``grappled`` application.

    Every producer that applies ``grappled`` on behalf of an actor (monster
    attack riders, save-action outcome rows, future spells) goes through the
    shared renderer, so the relationship opens here once instead of in each
    caller.  GM-declared conditions carry no ``source_actor_id`` -- there is no
    grappler to record -- so they stay ordinary conditions without a ledger
    entry.  ``dc`` is the escape DC (not a save DC): the same number the
    condition instance carries.
    """

    if str(applied.get("condition") or "") != "grappled":
        return None
    by = str(applied.get("source_actor_id") or "")
    target_id = str(applied.get("target_id") or "")
    if not by or not target_id or by == target_id:
        return None
    event: dict[str, Any] = {
        "type": "dnd2024.grapple.started",
        "target_id": target_id,
        "by": by,
        "dc": int(applied.get("escape_dc") or 0),
    }
    if range_ft > 0:
        event["range_ft"] = int(range_ft)
    return event


def _grapple_distance(
    combat: Mapping[str, Any], first: str, second: str,
) -> int | None:
    """Distance between two actors in either spatial mode (None = unknown)."""

    if is_grid(combat):
        try:
            return int(distance_between(combat, first, second))
        except SpatialError:
            return None
    positions = combat.get("positions") or {}
    if not isinstance(positions, Mapping):
        return None
    first_pos = positions.get(first)
    second_pos = positions.get(second)
    if first_pos is None or second_pos is None:
        return None
    try:
        return abs(int(first_pos) - int(second_pos))
    except (TypeError, ValueError):
        return None


def release_distant_grapples(
    snapshot: dict[str, Any], combat: dict[str, Any],
    conditions_of: Callable[[dict[str, Any], dict[str, Any], str], dict[str, Any]],
) -> list[dict[str, Any]]:
    """End every grapple whose two creatures are farther apart than its range.

    The rule asks only where the two creatures are now, not who moved them:
    walking away, being pushed, teleported, or dragged past the reach all end
    it.  Running this once per batch (``CombatReducerMixin.finalize_batch``)
    keeps a drag's two position events together, and the returned
    ``condition.removed`` receipts are recorded through ``emitted_events`` so
    replay sees the same ending the live table saw.
    """

    ledger = combat.get("grapples")
    if not isinstance(ledger, dict) or not ledger:
        return []
    events: list[dict[str, Any]] = []
    for target_id, record in list(ledger.items()):
        if not isinstance(record, dict):
            continue
        by = str(record.get("by") or "")
        if not by or by == str(target_id):
            continue
        distance = _grapple_distance(combat, by, str(target_id))
        reach = int(record.get("range_ft") or DEFAULT_GRAPPLE_RANGE_FT)
        if distance is None or distance <= reach:
            continue
        conditions = conditions_of(snapshot, combat, str(target_id))
        ledger.pop(target_id, None)
        if "grappled" not in conditions:
            # 账本有、条件早没了：清理残留行，不再发一条没发生过的移除。
            continue
        linked = linked_grapple_condition_codes(conditions, conditions["grappled"])
        for code in linked:
            conditions.pop(code, None)
        conditions.pop("grappled", None)
        events.append({
            "type": "condition.removed", "target_id": str(target_id),
            "condition": "grappled",
        })
        events.extend({
            "type": "condition.removed", "target_id": str(target_id),
            "condition": code,
        } for code in linked)
    return events
