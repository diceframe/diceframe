"""S0-MM9C：``grant_move`` —— 花一个池换一段位移。

SRD 里的形状是"动作换位移"，并且带修饰：不引发借机攻击、只能朝某个目标、
位移 N 尺但只扣 M 尺速度。契约只描述这些事实，**不描述路径**：我们的位置模型
是一维整数或单个格子，没有"途经哪些格"，所以 `through`（穿过某些生物的空间）
不在契约里——写进来只能是个不生效的字段。
"""

from __future__ import annotations

from typing import Any

from .primitives import ACTION_COSTS, SIZE_CODES, CombatIntentError, validate_statblock_text

#: 位移量的两种写法：速度的整数/一半，或一个固定英尺数。
DISTANCE_KINDS = ("speed", "fixed")


def validate_grant_move(action: dict[str, Any], label: str) -> None:
    allowed = {"id", "name", "kind", "description", "cost", "distance", "cost_feet", "provokes", "toward", "only_in_forms"}
    for field in ("name", "description"):
        if field in action:
            validate_statblock_text(action[field], f"{label} {field}")
    if set(action) - allowed:
        raise CombatIntentError(f"{label} move grant has unknown field(s)")
    cost = action.get("cost")
    if cost is not None and cost not in ACTION_COSTS:
        raise CombatIntentError(f"{label} move grant cost is invalid")
    distance = action.get("distance")
    if not isinstance(distance, dict):
        raise CombatIntentError(f"{label} move grant needs a distance")
    if set(distance) - {"kind", "feet", "multiplier"}:
        raise CombatIntentError(f"{label} move grant distance has unknown field(s)")
    kind = str(distance.get("kind") or "")
    if kind not in DISTANCE_KINDS:
        raise CombatIntentError(f"{label} move grant distance kind is invalid")
    if kind == "fixed":
        feet = distance.get("feet")
        if isinstance(feet, bool) or not isinstance(feet, int) or not 1 <= feet <= 500:
            raise CombatIntentError(f"{label} move grant distance feet is invalid")
    else:
        multiplier = distance.get("multiplier", 1)
        if multiplier not in (1, 0.5):
            raise CombatIntentError(f"{label} move grant multiplier is invalid")
    cost_feet = action.get("cost_feet")
    if cost_feet is not None and (
        isinstance(cost_feet, bool) or not isinstance(cost_feet, int) or not 0 <= cost_feet <= 500
    ):
        raise CombatIntentError(f"{label} move grant cost_feet is invalid")
    provokes = action.get("provokes", True)
    if not isinstance(provokes, bool):
        raise CombatIntentError(f"{label} move grant provokes is invalid")
    toward = action.get("toward")
    if toward is not None and toward != "target":
        raise CombatIntentError(f"{label} move grant toward is invalid")
    forms = action.get("only_in_forms")
    if forms is not None:
        if not isinstance(forms, list) or not forms or len(forms) > 3:
            raise CombatIntentError(f"{label} move grant only_in_forms is invalid")
        for form_id in forms:
            if not isinstance(form_id, str) or not form_id:
                raise CombatIntentError(f"{label} move grant only_in_forms is invalid")


def move_grant_distance(action: dict[str, Any], speed: int) -> int:
    """How far this grant lets the creature move, in feet."""

    distance = action.get("distance") or {}
    if str(distance.get("kind") or "") == "fixed":
        return int(distance.get("feet") or 0)
    multiplier = distance.get("multiplier", 1)
    base = max(0, int(speed or 0))
    return int(base * multiplier)


def move_grant_cost_feet(action: dict[str, Any], moved: int) -> int:
    """What the move actually costs, when the text says it is cheaper than that."""

    declared = action.get("cost_feet")
    if declared is None:
        return moved
    return int(declared)


__all__ = [
    "DISTANCE_KINDS",
    "SIZE_CODES",
    "move_grant_cost_feet",
    "move_grant_distance",
    "validate_grant_move",
]
