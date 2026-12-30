"""S0-MM22：stat block ``teleport`` 动作的校验与结算。

复用既有传送落点规则（``teleport.teleport_plan`` / ``validate_teleport_cast``）：
传送不是移动——不扣移动力、不触发借机攻击、无视墙体（落点仍须在图内、在
距离内、未被其他生物占用，剧场模式沿用一维距离口径）。声明 ``requires_sight``
的动作还要求落点是「施术者能看见的空间」：blinded 直接拒绝，格子上再按权威
可见格校墙体 / 关门 / 光照。

Balor 的「自身或 10 尺内自愿恶魔」是一个可选目标：意图里带 ``target_id`` 时把
那只同阵营生物当作乘客（引擎没有同意通道，沿用 teleport.py 的口径：同阵营即
视为自愿）；不带或等于施术者时传送自己。动作成本与使用次数仍记在施术者名下。
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .board_terrain import footprint_cells
from .primitives import CombatIntentError
from .spatial import is_grid, position_of
from .spatial_walls import SpatialError
from .teleport import (
    check_passenger,
    require_proximity,
    teleport_plan,
    validate_teleport_cast,
)
from .vision import visible_cells

#: 意图里允许出现的字段。动作本身由 ``action_id`` 指定；落点按位置模式二选一。
TELEPORT_INTENT_KEYS = frozenset({
    "intent_id", "type", "expected_version", "submitted_by", "actor_id",
    "action_id", "target_id", "target_cell", "teleport_distance",
})


def teleport_action_distance(action: Mapping[str, Any]) -> int:
    """The printed maximum distance of this teleport action, in feet."""

    distance = action.get("distance") or {}
    return int(distance.get("feet") or 0) if isinstance(distance, Mapping) else 0


def teleport_action_plan(
    engine: Any,
    instance: Any,
    combat: Mapping[str, Any],
    actor_id: str,
    action: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Validate the teleport intent and return where the mover lands."""

    unknown = sorted(set(payload) - TELEPORT_INTENT_KEYS)
    if unknown:
        raise CombatIntentError("teleport intent has unknown field(s)")
    max_ft = teleport_action_distance(action)
    actor = engine._actor_view(instance, combat, actor_id)
    target_id = str(payload.get("target_id") or "")
    mover_id = actor_id
    if target_id and target_id != actor_id:
        within = action.get("willing_ally_within_ft")
        if within is None:
            raise CombatIntentError("this teleport cannot move another creature")
        target = engine._actor_view(instance, combat, target_id)
        check_passenger(actor, actor_id, target_id, target)
        require_proximity(combat, actor_id, target_id, {"within_ft": int(within)})
        mover_id = target_id
    mover = actor if mover_id == actor_id else engine._actor_view(instance, combat, mover_id)
    if is_grid(combat):
        if "teleport_distance" in payload:
            raise CombatIntentError("teleport_distance is theater only; use target_cell")
        cell = payload.get("target_cell")
        if not isinstance(cell, Mapping):
            raise CombatIntentError("a grid teleport needs target_cell")
        request: dict[str, Any] = {"target_cell": cell}
    else:
        if "target_cell" in payload:
            raise CombatIntentError("target_cell is grid only; use teleport_distance")
        distance = payload.get("teleport_distance")
        if isinstance(distance, bool) or not isinstance(distance, int) or distance == 0:
            raise CombatIntentError("teleport_distance must be a non-zero integer")
        request = {"teleport_distance": distance}
    try:
        # 同一份参数先过校验再求落点：被吞下且 cant_teleport 的单位在这里被拒。
        validate_teleport_cast(
            combat, mover, {}, request, range_ft=max_ft,
            origin_space_id=mover_id,
            view_of=lambda target: engine._actor_view(instance, combat, target),
        )
        plan = teleport_plan(
            combat, mover, {}, request, range_ft=max_ft,
            origin_space_id=mover_id,
            view_of=lambda target: engine._actor_view(instance, combat, target),
        )
    except (SpatialError, CombatIntentError) as exc:
        raise CombatIntentError(str(exc)) from exc
    if action.get("requires_sight") is True:
        # 印在 stat block 上的「to an unoccupied space it can see」：观察者是
        # 施术者本人（Balor 传送盟友时仍是 "the balor can see"，不是被传送者
        # 的视线）；格子上用权威可见格回答墙体 / 关门 / 光照遮挡，剧场没有
        # 墙与格，只有 blinded 这一条可判。
        if "blinded" in engine._effective_conditions(instance, combat, actor):
            raise CombatIntentError("teleport destination is not visible")
        if plan["grid"]:
            cell = plan.get("caster_cell") or {}
            seat = position_of(combat, mover_id)
            footprint = seat.get("footprint")
            landing = (int(cell.get("x", 0)), int(cell.get("y", 0)))
            visible = visible_cells(combat, actor)
            if any(
                square not in visible
                for square in footprint_cells(
                    landing, footprint if isinstance(footprint, Mapping) else None,
                )
            ):
                raise CombatIntentError("teleport destination is not visible")
    return {
        "mover_id": mover_id,
        "grid": bool(plan["grid"]),
        "target_cell": plan.get("caster_cell"),
        "distance": int(plan.get("distance") or 0),
    }


def teleport_action_events(
    engine: Any,
    instance: Any,
    combat: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Spend the action and emit the teleport position change."""

    actor_id = str(payload["actor_id"])
    actor = engine._actor_view(instance, combat, actor_id)
    action = engine._declared_action(actor, payload)
    if action is None or str(action.get("kind") or "") != "teleport":
        raise CombatIntentError("teleport action profile is not available to the actor")
    plan = teleport_action_plan(engine, instance, combat, actor_id, action, payload)
    cost = str(action.get("cost") or "action")
    events: list[dict[str, Any]] = [
        {
            "type": "dnd2024.action.spent", "actor_id": actor_id,
            "resource": engine._spend_action_resource(combat, cost), "amount": 1,
        },
        {
            "type": "dnd2024.action.used", "actor_id": actor_id,
            "action_id": str(action.get("id") or ""),
            "usage_limits": deepcopy(action.get("usage_limits")),
        },
    ]
    if plan["grid"]:
        events.append({
            "type": "dnd2024.position.changed", "actor_id": plan["mover_id"],
            "distance": 0, "movement_cost": 0, "forced": True,
            "target_cell": dict(plan["target_cell"]),
        })
    else:
        events.append({
            "type": "dnd2024.position.changed", "actor_id": plan["mover_id"],
            "distance": int(plan["distance"]), "movement_cost": 0, "forced": True,
        })
    return events
