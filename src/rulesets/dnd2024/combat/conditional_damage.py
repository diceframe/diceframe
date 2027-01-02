"""命中型「条件伤害」：S0-MM26 的额外伤害与替代伤害（GAP-126）。

SRD 里两句共用同一个前提「the X moved N+ feet straight toward it immediately
before the hit」，但它们改的是**这一次命中的伤害**，不是命中后落在目标身上的
状态，所以不走 rider 渲染，只在掷伤害之前判一次：

* ``extra_damage``：前提成立时多掷一段骰子，和主伤害一起结算（同类型、同一次
  抗性 / 重击）；不成立仍按主伤害打，并在 rider 阶段由 `apply_statblock_riders`
  留一条 ``rider.skipped`` 回执（``reason`` 为 ``size_gate`` 或 ``move_gate``）。
* ``replace_damage``：前提成立时用条件骰替换主伤害骰（goat 的 1 → 1d4、
  giant-seahorse 的 2d6+2 → 2d8+2）；不成立仍用印刷的基础伤害。

门与 S0-MM25 的 rider 门完全同源：体型门读 ``size_at_most``，移动门读
``move_requirements.move_requirement_refusal``（``economy.move_run`` 事实）。
判定读目标的**当前**体型与落点，不缓存。

这个模块是叶子：只依赖 ``primitives`` 与 ``move_requirements``，不碰引擎、
不碰 rider 渲染。
"""

from __future__ import annotations

from typing import Any, Mapping

from .move_requirements import move_requirement_refusal
from .primitives import CombatIntentError, attack_riders, size_at_most

#: 条件伤害 rider 的闭集 kind。
CONDITIONAL_DAMAGE_KINDS = ("extra_damage", "replace_damage")
#: 体型门不成立时 ``dnd2024.rider.skipped`` 的 reason，与 ``move_gate`` 并列。
SIZE_GATE_REASON = "size_gate"

__all__ = [
    "CONDITIONAL_DAMAGE_KINDS",
    "SIZE_GATE_REASON",
    "conditional_damage_refusal",
    "hit_conditional_damage",
]


def conditional_damage_refusal(
    combat: Mapping[str, Any], attacker_id: str, target: Mapping[str, Any],
    rider: Mapping[str, Any],
) -> str | None:
    """前提成立返回 ``None``，否则返回 ``rider.skipped`` 的 reason。"""

    limit = rider.get("max_target_size")
    if isinstance(limit, str) and limit:
        if not size_at_most(str(target.get("size") or ""), limit):
            return SIZE_GATE_REASON
    requirement = rider.get("requires_move")
    if requirement is not None:
        return move_requirement_refusal(
            combat, attacker_id, str(target.get("actor_id") or ""), requirement,
        )
    return None


def hit_conditional_damage(
    combat: Mapping[str, Any], attacker_id: str, target: Mapping[str, Any],
    weapon: Mapping[str, Any],
) -> tuple[list[str], str]:
    """命中掷伤害前的条件调整：``(extra_dice, replacement_formula)``。

    ``extra_dice`` 是待追加到主伤害的骰式列表（同类型主伤害的加骰）；
    ``replacement_formula`` 非空时替换主伤害骰式。两者都按 rider 声明顺序，
    前提不成立的条目在这里静默跳过——``apply_statblock_riders`` 会为它发
    ``dnd2024.rider.skipped``。
    """

    extra: list[str] = []
    replacement = ""
    for rider in attack_riders(weapon):
        kind = str(rider.get("kind") or "")
        if kind not in CONDITIONAL_DAMAGE_KINDS:
            continue
        if conditional_damage_refusal(combat, attacker_id, target, rider) is not None:
            continue
        rows = rider.get("damage")
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            continue
        dice = str(rows[0].get("dice") or "")
        if not dice:
            continue
        if kind == "extra_damage":
            extra.append(dice)
        else:
            if replacement:
                raise CombatIntentError("enemy attack has multiple damage replacements")
            replacement = dice
    return extra, replacement
