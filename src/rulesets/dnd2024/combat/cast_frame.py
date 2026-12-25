"""一次施放的前置段：结束旧法术、付费、开专注、报"发生了这次施放"。

直施与命中触发两条路径共用这一段。它们的下游确实不同——直施结算目标与
区域，命中触发结算"已经发生的那一击"——但这四段讲的是同一件事，各写一份的
代价就是补漏：命中触发路径此前**从来没有**发过 `concentration.started`，于是
一条专注型斩击会把 `concentration_owner` 写给一个从未开始专注的人，破专注时
也没有人能结束它。

写成**模块级函数**而不是第四个 mixin：它没有自己的状态，只借用引擎已有的
三件事（结束旧法术、付费、标记时长）。mixin 会让 `CombatSpellResolutionMixin`
与 `CombatTriggeredSpellsMixin` 各写一份 `if TYPE_CHECKING` 桩，而桩是
"这个类假定自己有这个方法"的第三份声明——与它要消掉的重复同一个形状。
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol


class CastFrameEngine(Protocol):
    """What the frame borrows: end the old spell, pay, and read the mark's hours.

    Declared instead of ``Any`` so this module still states its contract with
    the engine -- one place, next to the calls that make it.  Not the same thing
    as the per-mixin stubs the module docstring above rejects: those are each
    class asserting something about itself, while this names exactly the three
    methods the frame calls, from the side that calls them.
    """

    def _spell_end_trigger_events(
        self, actor: dict[str, Any], trigger: str,
    ) -> list[dict[str, Any]]: ...

    def _spell_cost_events(
        self, actor: dict[str, Any], spell: dict[str, Any], slot_level: int,
        *, spend_action: bool = True, quickened: bool = False,
    ) -> list[dict[str, Any]]: ...

    def _mark_duration_hours(
        self, effect: dict[str, Any], slot_level: int,
    ) -> int: ...


def cast_frame_events(
    engine: CastFrameEngine,
    actor: dict[str, Any],
    spell: dict[str, Any],
    spell_ref: str,
    slot_level: int,
    effect: dict[str, Any],
    target_ids: list[str],
    *,
    repeat: bool = False,
    quickened: bool = False,
    extended: bool = False,
    overchannel: bool = False,
    prior_events: Sequence[dict[str, Any]] = (),
    pay_cost: bool = True,
    origin_actor_id: str = "",
    adjudication_id: str = "",
) -> list[dict[str, Any]]:
    """``prior_events`` 参与"旧专注是否已被结束"的判断：同一次施放不能对
    同一个所有者发两条 ``concentration.ended``。

    ``pay_cost`` 为 ``False`` 时只跳过付费这一段：物品激活已经花掉了动作和
    它自己的充能，法术不该再收第二遍。``slot_level`` 的含义不变（物品按法术
    自身等级施放），专注、cast 事件与所有下游规则照常运行。
    """

    actor_id = str(actor["actor_id"])
    events: list[dict[str, Any]] = []
    # 施法本身就会终止"施法即结束"的旧法术（例如隐形术的自重刷）；
    # 重做一次不会。
    if not repeat:
        events.extend(engine._spell_end_trigger_events(actor, "spell_cast"))
    ended_owners = {
        str(event["actor_id"])
        for event in [*prior_events, *events]
        if event.get("type") == "dnd2024.concentration.ended"
    }
    if not repeat and pay_cost:
        # 重做一次不花法术位：这一次攻击属于已经付过钱的那次施法。
        # 物品激活同理：动作与充能由激活自己付，法术不再付第二遍。
        events.extend(engine._spell_cost_events(
            actor, spell, slot_level, quickened=quickened,
        ))
    if effect.get("concentration") and not repeat:
        if actor.get("concentration") and actor_id not in ended_owners:
            events.append({
                "type": "dnd2024.concentration.ended", "actor_id": actor_id,
                "reason": "new_concentration_spell",
            })
        started: dict[str, Any] = {
            "type": "dnd2024.concentration.started", "actor_id": actor_id,
            "spell_ref": spell_ref, "target_ids": target_ids,
        }
        if extended:
            # Extended Spell 的"维持专注有优势"跟着这次施放的实例走，
            # 不是角色的常驻状态：法术结束就该消失。
            started["extended"] = True
        if effect.get("marks_target"):
            # 唯一当前目标与剩余时长随实例一起落地：走这条唯一写入点，
            # 才能保证"一个施法者同时只有一个标记"是数据形状而非约定。
            # `[0]` 的存在由两道门禁保证：装载期要求 `marks_target` 的法术
            # `target_count` 恰为 1、升环不加目标（`catalog` 的装载期拒绝），
            # 施放门禁要求意图给足这么多目标。
            started["mark_target_id"] = target_ids[0]
            started["mark_expires_hours"] = engine._mark_duration_hours(
                effect, slot_level,
            ) * (2 if extended else 1)
        events.append(started)
    if not repeat:
        # 重做一次不是一次施法：世界没有"又放了一个法术"，只有一个已经
        # 在运行的法术又打了一次。
        cast_event: dict[str, Any] = {
            "type": "dnd2024.spell.cast", "actor_id": actor_id,
            "spell_ref": spell_ref, "slot_level": slot_level,
            "target_ids": target_ids,
        }
        if overchannel:
            cast_event["overchannel"] = True
        if origin_actor_id:
            # Gaze of Two Minds: only a cast that used the linked space carries
            # this key, so every earlier cast event keeps its exact shape.
            cast_event["origin_actor_id"] = origin_actor_id
        if adjudication_id:
            cast_event["adjudication_id"] = adjudication_id
        events.append(cast_event)
    return events
