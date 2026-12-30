"""S0-MM10A：用附赠动作做一次标准动作。

SRD 的写法是 "the goblin takes the Disengage or Hide action"。这不是新的动作形状，
而是**成本声明**：同一个 Disengage，平时花动作，有这条能力时花附赠动作。

所以契约里只有"能做哪几件事"与"花哪个池"，不描述那些动作本身怎么结算——它们各自
已有实现。
"""

from __future__ import annotations

from typing import Any

from .environment_gates import LIGHT_REQUIREMENTS
from .primitives import ACTION_COSTS, CombatIntentError, validate_statblock_text
from .usage_limits import validate_usage_limits

#: 可被转换的标准动作。只收无参动词：带参数的（attack / cast_spell）转换了也没法
#: 表达"换成什么"，所以不在闭集里。
CONVERTIBLE_ACTIONS = frozenset({"dash", "dodge", "disengage", "hide"})


def validate_convert_action(action: dict[str, Any], label: str) -> None:
    allowed = {
        "id", "name", "kind", "description", "cost", "grants", "usage_limits",
        "requires_light",
    }
    for field in ("name", "description"):
        if field in action:
            validate_statblock_text(action[field], f"{label} {field}")
    if set(action) - allowed:
        raise CombatIntentError(f"{label} convert action has unknown field(s)")
    cost = action.get("cost")
    if cost is not None and cost not in ACTION_COSTS:
        raise CombatIntentError(f"{label} convert action cost is invalid")
    if "usage_limits" in action:
        # S0-MM21：Clay Golem 的 Hasten 印着 Recharge 5-6；限制与存档动作共用
        # 同一本账（`dnd2024.action.used` / 回合开始掷回）。
        validate_usage_limits(action.get("usage_limits"), f"{label} convert action")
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
    if "requires_light" in action:
        # S0-MM24：Shadow Stealth 的「微光或黑暗」前提。闭集之外的值整条拒，
        # 不把可疑的前提当成没有前提。
        requirement = action.get("requires_light")
        if not isinstance(requirement, str) or requirement not in LIGHT_REQUIREMENTS:
            raise CombatIntentError(f"{label} convert action requires_light is invalid")


def authorize_convert_declaration(
    declared: dict[str, Any] | None,
    action_id: Any,
    intent_type: str,
) -> dict[str, Any]:
    """Re-verify convert_action authorization right before event settlement."""

    if declared is None or str(declared.get("kind") or "") != "convert_action":
        raise CombatIntentError(
            f"action_id {action_id!r} is not a convert_action"
        )
    grants = {str(item) for item in declared.get("grants") or []}
    if intent_type not in grants:
        raise CombatIntentError(
            f"this action does not grant the {intent_type} action"
        )
    return declared


def convert_spend_events(
    actor_id: str,
    resource: str,
    declared: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Build the spend event for a convert_action cost pool.

    S0-MM21: when the declaration carries ``usage_limits`` (Hasten's Recharge),
    record it on the shared action-usage ledger in the same batch as the spend.
    """

    events: list[dict[str, Any]] = [{
        "type": "dnd2024.action.spent",
        "actor_id": actor_id,
        "resource": resource,
        "amount": 1,
    }]
    if declared is not None and isinstance(declared.get("usage_limits"), dict):
        events.append({
            "type": "dnd2024.action.used",
            "actor_id": actor_id,
            "action_id": str(declared.get("id") or ""),
            "usage_limits": declared.get("usage_limits"),
        })
    return events


__all__ = [
    "CONVERTIBLE_ACTIONS",
    "authorize_convert_declaration",
    "convert_spend_events",
    "validate_convert_action",
]
