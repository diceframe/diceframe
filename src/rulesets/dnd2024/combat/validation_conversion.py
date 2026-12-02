"""S0-MM10A：用附赠动作做一次标准动作。

SRD 的写法是 "the goblin takes the Disengage or Hide action"。这不是新的动作形状，
而是**成本声明**：同一个 Disengage，平时花动作，有这条能力时花附赠动作。

所以契约里只有"能做哪几件事"与"花哪个池"，不描述那些动作本身怎么结算——它们各自
已有实现。
"""

from __future__ import annotations

from typing import Any

from .primitives import ACTION_COSTS, CombatIntentError

#: 可被转换的标准动作。只收无参动词：带参数的（attack / cast_spell）转换了也没法
#: 表达"换成什么"，所以不在闭集里。
CONVERTIBLE_ACTIONS = frozenset({"dash", "dodge", "disengage", "hide"})


def validate_convert_action(action: dict[str, Any], label: str) -> None:
    allowed = {"id", "name", "kind", "description", "cost", "grants"}
    if set(action) - allowed:
        raise CombatIntentError(f"{label} convert action has unknown field(s)")
    cost = action.get("cost")
    if cost is not None and cost not in ACTION_COSTS:
        raise CombatIntentError(f"{label} convert action cost is invalid")
    grants = action.get("grants")
    if not isinstance(grants, list) or not 1 <= len(grants) <= len(CONVERTIBLE_ACTIONS):
        raise CombatIntentError(
            f"{label} convert action must grant 1 to {len(CONVERTIBLE_ACTIONS)} actions"
        )
    seen: set[str] = set()
    for verb in grants:
        if not isinstance(verb, str) or verb not in CONVERTIBLE_ACTIONS:
            raise CombatIntentError(f"{label} convert action grants an unknown action")
        if verb in seen:
            raise CombatIntentError(f"{label} convert action grants a duplicate action")
        seen.add(verb)


__all__ = ["CONVERTIBLE_ACTIONS", "validate_convert_action"]
