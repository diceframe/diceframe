"""Resolve a declared item activation effect into its events.

Both engines pay the same cost/charge/copy sequence before the effect lands, and
both used to build the effect event inline.  That shape worked while there was
exactly one effect mode; the second one (IT-4b's ``temp_hp``) would have meant a
second copy of the same dispatch, and the next mode a third.  One function, so a
new ``activation.effect`` mode is a single place to edit.

The caller owns everything that is *not* the effect: action economy, charges,
the consumed copy, and the destroy check.  That split is deliberate -- combat
spends actions and measures distance, exploration does neither, and merging
those is how the two paths diverged in the first place.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from ..items.activation import (
    build_item_healing_event,
    build_item_resistance_event,
    build_item_temp_hp_event,
)
from .action_adapter import formula_node_from_dice_formula, roll_damage_node


def activation_effect_events(
    declaration: Mapping[str, Any],
    *,
    item_ref: str,
    target_id: str,
    source_actor_id: str,
    target: Mapping[str, Any],
    rng: Any,
    now_minute: int,
) -> list[dict[str, Any]]:
    """Build the event(s) that carry the effect of one activation.

    ``target`` is read for ``hp``, ``max_hp`` and ``conditions`` only, so both
    an actor view and a canonical character can be handed in through a thin
    adapter at the call site. ``now_minute`` is the caller's world clock: 限时
    效果写成绝对分钟，工厂不该自己去读 instance 的形状来问时间。
    """

    effect = declaration["effect"]
    if effect["mode"] == "resistance":
        # 限时抗性落在条件通道上：``_resist_damage`` 已经读条件 meta 的
        # ``resist_damage_types``，所以这里只负责把"抗什么、抗到哪一分钟"写成
        # 实例事实，到期由世界时钟清扫（战斗内每次意图、脱战下一次意图）。
        return [build_item_resistance_event(
            item_ref=item_ref,
            target_id=target_id,
            damage_type=str(effect["resistance"]),
            minutes=int(effect["duration_minutes"]),
            now_minute=now_minute,
            source_actor_id=source_actor_id,
        )]
    if effect["mode"] == "temp_hp":
        # 临时生命值不是恢复 HP：``cannot_regain_hp`` 拦的是"回血"，不拦"在血条
        # 前面垫一层缓冲"，所以这里不读那个条件。授予多少由归约侧按 ``max``
        # 裁决，引擎不预先比较旧值——预比较会把"保留较高者"这条规则复制到第二处。
        return [build_item_temp_hp_event(
            item_ref=item_ref,
            target_id=target_id,
            amount=int(effect["temp_hp"]),
            source_actor_id=source_actor_id,
        )]
    node = formula_node_from_dice_formula(effect["healing"])
    healing, rolls = roll_damage_node(node, rng)
    # 掷出 0 或负数不是"没治好"，是"这次激活无效"；下限 1 与治疗法术一致。
    healing = max(1, healing)
    blocked = "cannot_regain_hp" in (target.get("conditions") or {})
    return [build_item_healing_event(
        item_ref=item_ref,
        target_id=target_id,
        rolls=rolls,
        healing=healing,
        hp_before=int(target.get("hp", 0) or 0),
        hp_max=int(target.get("max_hp", 0) or 0),
        blocked_by="cannot_regain_hp" if blocked else None,
    )]
