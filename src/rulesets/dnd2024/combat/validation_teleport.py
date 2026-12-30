"""S0-MM22：怪物 ``teleport`` 动作的加载期契约。

只描述印在 stat block 上的事实：传送到多远处、是否附带一个「自身或近旁自愿
盟友」的选择、使用次数。落点规则（占格、边界、距离）由既有 ``teleport_plan``
回答，不在这里重复。
"""

from __future__ import annotations

from typing import Any

from .primitives import ACTION_COSTS, CombatIntentError, validate_statblock_text
from .usage_limits import validate_usage_limits


def validate_teleport_action(action: dict[str, Any], label: str) -> None:
    allowed = {
        "id", "name", "kind", "description", "cost", "distance",
        "usage_limits", "willing_ally_within_ft", "requires_sight",
    }
    for field in ("name", "description"):
        if field in action:
            validate_statblock_text(action[field], f"{label} {field}")
    if set(action) - allowed:
        raise CombatIntentError(f"{label} teleport has unknown field(s)")
    cost = action.get("cost")
    if cost is not None and cost not in ACTION_COSTS:
        raise CombatIntentError(f"{label} teleport cost is invalid")
    distance = action.get("distance")
    if not isinstance(distance, dict) or set(distance) != {"kind", "feet"}:
        raise CombatIntentError(f"{label} teleport needs a fixed distance")
    if str(distance.get("kind") or "") != "fixed":
        raise CombatIntentError(f"{label} teleport distance must be fixed")
    feet = distance.get("feet")
    if isinstance(feet, bool) or not isinstance(feet, int) or not 1 <= feet <= 600:
        raise CombatIntentError(f"{label} teleport distance feet is invalid")
    within = action.get("willing_ally_within_ft")
    if within is not None and (
        isinstance(within, bool) or not isinstance(within, int) or not 5 <= within <= 120
    ):
        raise CombatIntentError(f"{label} teleport willing ally distance is invalid")
    if "requires_sight" in action and not isinstance(action.get("requires_sight"), bool):
        raise CombatIntentError(f"{label} teleport requires_sight is invalid")
    if "usage_limits" in action:
        validate_usage_limits(action.get("usage_limits"), f"{label} teleport")
