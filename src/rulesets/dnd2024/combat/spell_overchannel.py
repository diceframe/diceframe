"""Overchannel：一次取满的价钱。

取满本身是伤害树上的变换（`maximize_dice_nodes`），代价却在**施法之后**：
记一次使用，第 N 次起每环阶掷 N 个 d12 黯蚀，掉血要过专注检定。三件事都落在
"这一次施法"上，与谁挨打无关，所以它不属于任何一个目标分支。

单开一个模块是因为它有两个调用点（普通施法的目标循环之后、区域结算之后）——
区域分支在施法路径的收尾之前 `return`，只在一处记账就会变成"取满生效、使用次数
没涨、自伤没掷"。两处共用一个函数，才不会有第二种记账方式。
"""

from __future__ import annotations

from typing import Any

from ..features.resources import (
    OVERCHANNEL_FEATURE_ID,
    OVERCHANNEL_OWNER,
    USAGE_SCOPE_LONG_REST,
    feature_usage_count,
)
from .action_adapter import formula_node_from_dice_formula, roll_damage_node


def cost_events(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    actor_id: str, spell_ref: str, slot_level: int, rng: Any,
) -> list[dict[str, Any]]:
    """记这次取满，并付施法后立即结算的代价。

    ``engine`` 只用来拿它自己的两样东西：特性目录（`features`）与专注检定
    的发射器（`_concentration_events`）。把它们作为参数传进来会让这里多出两个
    与规则无关的形状，而这条规则确实是"角色身上的特性"的一部分。
    """

    character = engine._feature_character(actor)
    before = feature_usage_count(
        character, OVERCHANNEL_OWNER, OVERCHANNEL_FEATURE_ID,
        USAGE_SCOPE_LONG_REST,
    )
    use_index = before + 1
    events: list[dict[str, Any]] = [{
        "type": "dnd2024.feature_usage.changed",
        "actor_id": actor_id,
        "owner": OVERCHANNEL_OWNER,
        "feature_id": OVERCHANNEL_FEATURE_ID,
        "scope": USAGE_SCOPE_LONG_REST,
        "spell_ref": spell_ref,
        "slot_level": slot_level,
        "before_count": before,
        "after_count": use_index,
        "use_index": use_index,
    }]
    if use_index < 2:
        return events
    # 第 N 次（N ≥ 2）：每环阶掷 N 个 d12 黯蚀。声明式基数 2 加上"每再用一次
    # +1d12"，与原文的递增表述一一对应。
    base = int(engine.features.feature_value(
        character, OVERCHANNEL_FEATURE_ID, "initial_self_damage_dice", 2,
        owner=OVERCHANNEL_OWNER,
    ) or 0)
    sides = int(engine.features.feature_value(
        character, OVERCHANNEL_FEATURE_ID, "self_damage_die", 12,
        owner=OVERCHANNEL_OWNER,
    ) or 0)
    per_level = base + (use_index - 2)
    cost_node = formula_node_from_dice_formula(f"{per_level * slot_level}d{sides}")
    cost, cost_rolls = roll_damage_node(cost_node, rng)
    # 无视抗性与免疫：不走 `_resist_damage`；临时 HP 仍由 reducer 先吸收。
    events.append({
        "type": "resource.changed", "resource": "hp", "target_id": actor_id,
        "delta": -cost, "amount": cost, "damage_type": "necrotic",
        "overchannel": True, "overchannel_cost": True,
        "ignore_resistance": True, "ignore_immunity": True,
        "rolls": cost_rolls,
        # 自己付的代价也是这位施法者打出的：没有这个键，反冲会被
        # `ends_on_damage` 当成"来源未知"而结束施法者身上的魅惑。
        "source_actor_id": actor_id,
    })
    events.extend(engine._concentration_events(instance, combat, actor, cost, rng))
    events.extend(engine._ability_rule_damage_events(
        instance, combat, events, rng, melee=False,
    ))
    return events
