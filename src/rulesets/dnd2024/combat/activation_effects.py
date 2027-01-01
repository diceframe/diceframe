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

Modes are dispatched through the ``_MODE_BUILDERS`` table rather than a chain of
comparisons: the mode-name ratchet counts ``effect["mode"] == "..."`` as a new
dispatch point that bypasses a table, and an item's effect family is exactly such
a table (one builder per declared mode).  An unknown mode is refused here as
well as at load time: falling back to healing would turn an unrecognised effect
into a free heal if a declaration ever reached the factory unvalidated.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..items.activation import (
    ItemActivationError,
    build_item_condition_event,
    build_item_healing_event,
    build_item_resistance_event,
    build_item_set_ability_event,
    build_item_temp_hp_event,
    build_item_weapon_state_event,
)
from .action_adapter import formula_node_from_dice_formula, roll_damage_node
from .primitives import ONE_MINUTE_DURATION, ONE_MINUTE_ROUNDS

_EffectBuilder = Callable[
    [Mapping[str, Any], str, str, str, Mapping[str, Any], Any, int, str],
    list[dict[str, Any]],
]


def _with_combat_duration(
    event: dict[str, Any], minutes: Any,
) -> dict[str, Any]:
    """Add the holder-turn deadline for effects lasting at most one minute.

    A combat round does not advance the world clock, so an ``expires_at_minute``
    alone would never fire inside a fight.  One minute is ten rounds on the
    shared ``ONE_MINUTE_DURATION`` tier (the same counter a 1-minute spell
    uses), which ``_expire_conditions`` decrements at the end of each of the
    holder's turns.  ``expires_at_minute`` stays on the event for exploration
    and for a world clock that advances outside combat; whichever deadline
    arrives first ends the effect.  Longer effects are untouched: they remain
    purely world-clock timed.
    """

    if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1:
        return event
    if minutes > 1:
        return event
    ordered: dict[str, Any] = {}
    for key, value in event.items():
        ordered[key] = value
        if key == "condition":
            ordered["duration"] = ONE_MINUTE_DURATION
            ordered["turns_remaining"] = ONE_MINUTE_ROUNDS * minutes
    return ordered


def _build_resistance_events(
    effect: Mapping[str, Any], item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any, now_minute: int,
    _instance_id: str = "",
) -> list[dict[str, Any]]:
    # 限时抗性落在条件通道上：``_resist_damage`` 已经读条件 meta 的
    # ``resist_damage_types``，所以这里只负责把"抗什么、抗到哪一分钟"写成
    # 实例事实，到期由世界时钟清扫（战斗内每次意图、脱战下一次意图）。
    minutes = int(effect["duration_minutes"])
    return [_with_combat_duration(build_item_resistance_event(
        item_ref=item_ref,
        target_id=target_id,
        damage_type=str(effect["resistance"]),
        minutes=minutes,
        now_minute=now_minute,
        source_actor_id=source_actor_id,
    ), minutes)]


def _build_temp_hp_events(
    effect: Mapping[str, Any], item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any, now_minute: int,
    _instance_id: str = "",
) -> list[dict[str, Any]]:
    # 临时生命值不是恢复 HP：``cannot_regain_hp`` 拦的是"回血"，不拦"在血条
    # 前面垫一层缓冲"，所以这里不读那个条件。授予多少由归约侧按 ``max``
    # 裁决，引擎不预先比较旧值——预比较会把"保留较高者"这条规则复制到第二处。
    return [build_item_temp_hp_event(
        item_ref=item_ref,
        target_id=target_id,
        amount=int(effect["temp_hp"]),
        source_actor_id=source_actor_id,
    )]


def _build_healing_events(
    effect: Mapping[str, Any], item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any, now_minute: int,
    _instance_id: str = "",
) -> list[dict[str, Any]]:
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


def _build_condition_events(
    effect: Mapping[str, Any], item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any, now_minute: int,
    _instance_id: str = "",
) -> list[dict[str, Any]]:
    # 条件走与限时抗性同一条通道：状态码原样交给目录读取方，结束条件写进
    # meta（``expires_at_minute`` / ``ends_on`` / ``while_worn``），这里不解释
    # 规则，只把加载期校验过的事实搬到事件上。
    minutes = effect.get("duration_minutes")
    events: list[dict[str, Any]] = []
    if effect.get("temp_hp") is not None:
        # IT-30（英勇药水）：一次饮用先垫临时生命池，再挂不带专注的祝福状态。
        # 两个事件都复用各自 mode 的同一个 builder，归约侧无需新事件类型。
        events.append(build_item_temp_hp_event(
            item_ref=item_ref,
            target_id=target_id,
            amount=int(effect["temp_hp"]),
            source_actor_id=source_actor_id,
        ))
    events.append(_with_combat_duration(build_item_condition_event(
        item_ref=item_ref,
        target_id=target_id,
        condition=str(effect["condition"]),
        minutes=minutes,
        now_minute=now_minute,
        source_actor_id=source_actor_id,
        ends_on=effect.get("ends_on") or (),
        while_worn=effect.get("while_worn") is True,
    ), minutes))
    return events


def _build_set_ability_events(
    effect: Mapping[str, Any], item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any, now_minute: int,
    _instance_id: str = "",
) -> list[dict[str, Any]]:
    # 限时属性设定与限时抗性同一条条件通道：属性/分值写进事件的 meta，
    # 视图与对账器用 ``condition_set_ability`` 读出来、再交给同一个
    # ``effective_abilities`` 取高。到期由世界时钟清扫，不需要专用分支。
    return [build_item_set_ability_event(
        item_ref=item_ref,
        target_id=target_id,
        ability=str(effect["ability"]),
        score=int(effect["score"]),
        minutes=int(effect["duration_minutes"]),
        now_minute=now_minute,
        source_actor_id=source_actor_id,
    )]


def _build_weapon_state_events(
    effect: Mapping[str, Any], item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any, now_minute: int,
    instance_id: str = "",
) -> list[dict[str, Any]]:
    # 武器状态落在持用者的条件通道上，条件码带物品与实例；同族限时效果
    # 共用 ``_with_combat_duration``：1 分钟同时写 ``turns_remaining`` 与
    # ``expires_at_minute``，世界时钟与回合末哪边先到都结束。
    minutes = effect.get("duration_minutes")
    return [_with_combat_duration(build_item_weapon_state_event(
        item_ref=item_ref,
        instance_id=instance_id,
        state=str(effect["state"]),
        minutes=minutes,
        now_minute=now_minute,
        target_id=target_id,
        source_actor_id=source_actor_id,
        ends_on=effect.get("ends_on") or (),
        bright_light_radius=effect.get("bright_light_radius"),
        dim_light_beyond=effect.get("dim_light_beyond"),
    ), minutes)]


def _build_remove_condition_events(
    effect: Mapping[str, Any], item_ref: str, target_id: str,
    source_actor_id: str, target: Mapping[str, Any], rng: Any, now_minute: int,
    _instance_id: str = "",
) -> list[dict[str, Any]]:
    # 只撤销目标身上真的有的状态：与效果项渲染器的 ``present_conditions``
    # 同口径——不存在的条件也发 ``condition.removed`` 会在日志里写下一次
    # 没有发生过的移除。
    present = target.get("conditions")
    if not isinstance(present, Mapping):
        return []
    return [
        {
            "type": "condition.removed", "target_id": target_id,
            "condition": str(code),
        }
        for code in (effect.get("conditions") or ())
        if isinstance(code, str) and code in present
    ]


#: Builders are named ``_build_<mode>_events`` on purpose: the effect-ownership
#: guard treats ``_<kind>_events`` as a second implementation of a feature kind,
#: and ``temp_hp`` is one (``features/activation_effects.py`` holds its entry).
_MODE_BUILDERS: dict[str, _EffectBuilder] = {
    "resistance": _build_resistance_events,
    "temp_hp": _build_temp_hp_events,
    "healing": _build_healing_events,
    "condition": _build_condition_events,
    "set_ability": _build_set_ability_events,
    "weapon_state": _build_weapon_state_events,
    "remove_condition": _build_remove_condition_events,
}


def activation_effect_events(
    declaration: Mapping[str, Any],
    *,
    item_ref: str,
    target_id: str,
    source_actor_id: str,
    target: Mapping[str, Any],
    rng: Any,
    now_minute: int,
    instance_id: str = "",
) -> list[dict[str, Any]]:
    """Build the event(s) that carry the effect of one activation.

    ``target`` is read for ``hp``, ``max_hp`` and ``conditions`` only, so both
    an actor view and a canonical character can be handed in through a thin
    adapter at the call site. ``now_minute`` is the caller's world clock: 限时
    效果写成绝对分钟，工厂不该自己去读 instance 的形状来问时间。
    ``instance_id`` names the activated instance so ``weapon_state`` can address
    the exact weapon the state belongs to (older modes ignore it).
    """

    effect = declaration["effect"]
    mode = str(effect.get("mode") or "")
    builder = _MODE_BUILDERS.get(mode)
    if builder is None:
        raise ItemActivationError(f"unknown activation.effect.mode: {mode!r}")
    return builder(
        effect, item_ref, target_id, source_actor_id, target, rng, now_minute,
        instance_id,
    )
