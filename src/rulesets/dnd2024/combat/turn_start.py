"""What happens at the start of a turn, and in what order.

``resolution._turn_start_events`` is a schedule: every line in it is a thing
whose *position* is its meaning.  This module holds the two halves of that
schedule whose order is a rule rather than an implementation detail.

Searing Smite is two payments in one spell: an extra 1d6 Fire on the hit, then
"at the start of each of its turns ... 1d6 Fire damage and then a Constitution
saving throw".  The state written on the hit already carries that second
payment (``ongoing_effects.stamp_persistent_effect``); this module is the edge
that pays it out.

Two things make the start edge its own place rather than a flag on the end
edge:

* the order is reversed.  Acid Arrow settles at ``holder_turn_end`` **after**
the repeat save, so a save that ended it is not paid; Searing Smite settles
**before** the save, because the text says the target burns and only then gets
to shake it off.  Sharing one entry point would force one of the two to lie.
* a turn end belongs to the actor who is leaving; a turn start belongs to the
one arriving, and every path that arrives (first actor of a combat, a normal
turn, Thief's second turn) already funnels through
``resolution._turn_start_events``.  Putting the tick anywhere else means one
of those paths silently misses it.

The actor's own three registration-order effects (Survivor regen, Heroic
Warrior, recharge) live here for the same reason: their only meaning is their
order, and they were three separate lines in a schedule that no longer has room
for them -- ``resolution.py`` sits one line under the size ratchet (1961
against a baseline of 1862 plus the 100-line slack).  That is not a licence to
park unrelated code here: the next slice to touch that schedule has to extract
something of its own.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .attachments import attachment_tick_events
from .swallows import swallow_tick_events


def turn_start_recharge_events(
    actor: dict[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """S0-MM3c + GAP-104: roll each spent recharge action / attack back at the
    owner's turn start.

    The roll happens here rather than at intent time because the rule is
    "at the start of its turn, roll a d6": doing it lazily would let a
    creature decide after seeing whether it wants the action.  A recharge
    action (or recharge-limited attack profile) that is still available rolls
    nothing.
    """

    usage = actor.get("usage")
    if not isinstance(usage, dict):
        return []
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    for group in ("actions", "attacks"):
        for action in actor.get(group) or []:
            if not isinstance(action, dict):
                continue
            limits = action.get("usage_limits")
            if not isinstance(limits, dict) or "recharge" not in limits:
                continue
            action_id = str(action.get("id") or "")
            if action_id in seen:
                # 旧数据里同名档案可能出现在两张表里；一个 action id 一次回合
                # 开始只掷一次充能，两份档案共用同一行 usage。
                continue
            seen.add(action_id)
            row = usage.get(action_id)
            if not isinstance(row, dict) or row.get("available", True):
                continue
            window = limits.get("recharge") or {}
            events.append({
                "type": "dnd2024.action.recharge_rolled",
                "actor_id": str(actor["actor_id"]),
                "action_id": action_id,
                "roll": int(rng.randint(1, 6)),
                "from": int(window.get("from", 6)),
                "to": int(window.get("to", 6)),
            })
    return events


class CombatTurnStartMixin:
    """回合开始的顺序：这个生物自己的三件事，然后它身上还挂着什么。"""

    __slots__ = ()

    if TYPE_CHECKING:
        # 这三个由 `resolution` / `ongoing_effects` 提供，顺序即语义。
        def _turn_start_regen_events(self, actor: dict[str, Any]) -> list[dict[str, Any]]: ...
        def _turn_start_heroic_events(self, actor: dict[str, Any]) -> list[dict[str, Any]]: ...
        def _turn_start_recharge_events(
            self, actor: dict[str, Any], rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _turn_start_ability_rule_events(
            self, instance: Any, combat: dict[str, Any] | None,
            actor: dict[str, Any], rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _persistent_tick_events(
            self, instance: Any, combat: dict[str, Any], actor_id: str, rng: Any,
            *, prior_events: Any = (), at: str = "holder_turn_end",
        ) -> list[dict[str, Any]]: ...
        def _save_repeat_events(
            self, instance: Any, combat: dict[str, Any], actor_id: str, rng: Any,
            *, pending: Any = None, at: str = "holder_turn_end",
        ) -> list[dict[str, Any]]: ...

    def _turn_start_actor_events(
        self, instance: Any, combat: dict[str, Any] | None,
        actor: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """这个生物自己的三件回合开始事，按注册顺序。

        Survivor 的再生排第一、Heroic Warrior 排第二、充能在第三——它们
        各自的用例都锁着位置，合并调用不能改顺序，所以整段一起搬。
        MONSTER-ABILITIES S1/S2：规则自己的 per_turn 重置、recharge 掷骰与
        on_turn_start 效果排在既有动作充能之后（`ability_rules`）。
        """

        return [
            *self._turn_start_regen_events(actor),
            *self._turn_start_heroic_events(actor),
            *self._turn_start_recharge_events(actor, rng),
            *self._turn_start_ability_rule_events(instance, combat, actor, rng),
            # S0-MM17：“the target takes … damage at the start of each of the
            # stirge's turns”：附着者在它自己的回合开始向宿主付款。
            *attachment_tick_events(self, instance, combat, actor, rng),
            # S0-MM19：吞下伤害在吞人者/被吞者的回合开始结算。
            *swallow_tick_events(self, instance, combat, actor, rng, at="turn_start"),
        ]

    def _turn_start_persistent_events(
        self, instance: Any, combat: dict[str, Any] | None,
        actor: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """回合开始：先付持续伤害，再做重复豁免。

        顺序是规则原文的（"takes 1d6 Fire damage **and then** makes a
        Constitution saving throw"），不是实现偏好。反过来会让目标在燃烧
        之前就有机会逃脱，而两个事件都"存在"——只有位置能区分对错。

        重复豁免可能打开一个投骰窗口并在此处暂停；付款已经落地，续跑的是
        豁免那一半，所以 `pending` 不带 tick 行。
        """

        actor_id = str(actor["actor_id"])
        if combat is None:
            # 战斗开始的那一刻还没有 combat 聚合：首个角色的回合开始不结算
            # 持续伤害，与光环同一条理由——`_actor_view` 没有战斗可读。
            return []
        events = self._persistent_tick_events(
            instance, combat, actor_id, rng, at="holder_turn_start",
        )
        # tick 可能已经把它打倒了：0 HP 的生物不再掷豁免。伤害只能从刚产出的
        # 事件里累加——结算阶段状态还没落地，重新取视图读到的仍是旧 HP。
        dealt = sum(
            -int(event.get("delta", 0) or 0)
            for event in events
            if event.get("type") == "resource.changed"
            and event.get("target_id") == actor_id
        )
        if int(actor.get("hp", 0) or 0) - dealt <= 0:
            return events
        events.extend(self._save_repeat_events(
            instance, combat, actor_id, rng, at="holder_turn_start",
        ))
        return events
