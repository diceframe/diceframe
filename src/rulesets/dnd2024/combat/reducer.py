"""Event reducer stage for D&D 2024 combat.

Dispatches validated events to pure domain handler modules grouped by state
owner:

* ``reducer_turn.py`` -- encounter lifecycle, turn schedule, reactions, decisions;
* ``reducer_economy.py`` -- turn action economy, weapon grip, attack ledgers;
* ``reducer_resources.py`` -- character/enemy resources, slots, items, usage;
* ``reducer_conditions.py`` -- conditions, concentration, long effects, forms;
* ``reducer_spatial.py`` -- positions, movement, grapples, cover, obscurement, zones;
* ``reducer_health.py`` -- HP, temp HP, death saves, revival, relentless rage.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from src.rulesets.events import EventBatchError

from .grapple_ledger import release_distant_grapples
from .reducer_common import (
    EventHandler,
    ReduceContext,
    canonical_actor_character,
    companion_character,
    release_grapples_of,
)
from .reducer_clockwork import CLOCKWORK_HANDLERS
from .reducer_conditions import CONDITION_HANDLERS
from .reducer_constructs import CONSTRUCT_HANDLERS
from .reducer_economy import ECONOMY_HANDLERS
from .reducer_health import (
    HEALTH_HANDLERS,
    apply_hp_change,
    apply_temp_hp_change,
    end_damage_conditions,
    open_relentless_rage,
)
from .reducer_resources import MAX_TEMPORARY_SLOT_LEVEL, RESOURCE_HANDLERS
from .reducer_scene_objects import SCENE_OBJECT_HANDLERS
from .reducer_spatial import SPATIAL_HANDLERS
from .reducer_spatial import position_delta as _position_delta
from .reducer_summons import SUMMON_HANDLERS
from .reducer_turn import TURN_HANDLERS
from .swallows import reduce_swallow_ended, reduce_swallowed

if TYPE_CHECKING:
    from src.rulesets.bundle import LoadedRulesetBundle

# 审计事件：它们记录事实或拒绝回执，不改变权威状态。
_NOOP_EVENTS = frozenset({
    "intent.submitted",
    "dnd2024.spell.cast",
    # GM-admitted cast of a spell with no deterministic or adjudication
    # declaration: the audit record is the event itself, no state is written.
    "dnd2024.spell.override",
    "dnd2024.combat.message",
    "dnd2024.spell.countered",
    # condition.blocked 是 S0-MM1 的免疫回执。
    "condition.blocked",
    "dnd2024.rider.skipped",
    # 诡诈打击的选择在结算时可能落不了地（偷袭不成立 / 预算不足）。
    "dnd2024.cunning_strike.skipped",
    # 拨挡攻击把这一次伤害压小了：明细在事件里，HP 变化由随后的 resource.changed 承担。
    "dnd2024.damage.reduced",
    # C03 D4 步进序列：started 记录首段与剩余步骤，step 记录续段完成；
    # 进度本身由 turn_control 信封持有，reducer 不改战斗状态。
    "dnd2024.multiattack.sequence.started",
    "dnd2024.multiattack.sequence.step",
    # Multiattack 提前收尾的回执：剩余几击没打出去，原因写在事件里。
    "dnd2024.multiattack.truncated",
    "dnd2024.multiattack.part_skipped",
    # 纯审计事件：谁把哪几颗骰子重掷了、前值后值各是多少。
    "dnd2024.metamagic.rerolled",
    # 每回合一次由 once_per_turn 经 capabilities_used 落地，这里仅作账本明细。
    "dnd2024.wild_resurgence.used",
    # Rock Gnome clockwork device activation: the reproduced Prestidigitation
    # effect is narrative, so the event is audit-only and changes no state.
    "dnd2024.clockwork_device.activated",
})


def _reduce_check_resolved(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    if event.get("kind") != "attack":
        return
    # 本回合"打过谁"是规则事实：Horde Breaker 要求第二目标"this turn
    # 还没被打过"，而回合经济只记动作数，答不了这个问题。这里按
    # round/turn_index 记账，查询方自己按当前回合过滤，因此不需要
    # 在回合边界做清理。
    combat = snapshot["ruleset_state"]["combat"]
    history = combat.setdefault("attack_history", [])
    # 命中与武器都必须落在这里：Cleave 的前提是"我上一次**命中**用的
    # 是带 Cleave 的武器"，而回合经济只答得了"打没打过谁"。
    weapon = combat.pop("pending_attack_weapon", None)
    same_attack = (
        isinstance(weapon, dict)
        and str(weapon.get("actor_id") or "") == str(event.get("actor_id") or "")
        and int(weapon.get("round", -1)) == int(combat.get("round", 0) or 0)
        and int(weapon.get("turn_index", -1)) == int(combat.get("turn_index", 0) or 0)
    )
    history.append({
        "actor_id": str(event.get("actor_id") or ""),
        "target_id": str(event.get("target_id") or ""),
        "round": int(combat.get("round", 0) or 0),
        "turn_index": int(combat.get("turn_index", 0) or 0),
        "hit": bool(event.get("success")),
        "weapon_ref": str((weapon or {}).get("weapon_ref") or "") if same_attack else "",
    })


def _build_dispatch_table(
    *tables: Mapping[str, EventHandler],
) -> dict[str, EventHandler]:
    merged: dict[str, EventHandler] = {}
    for table in tables:
        for event_type, handler in table.items():
            if event_type in merged:
                raise RuntimeError(f"duplicate combat reducer handler: {event_type}")
            merged[event_type] = handler
    return merged


EVENT_HANDLERS: dict[str, EventHandler] = _build_dispatch_table(
    {"check.resolved": _reduce_check_resolved},
    TURN_HANDLERS,
    ECONOMY_HANDLERS,
    RESOURCE_HANDLERS,
    CONDITION_HANDLERS,
    SPATIAL_HANDLERS,
    HEALTH_HANDLERS,
    SCENE_OBJECT_HANDLERS,
    SUMMON_HANDLERS,
    CONSTRUCT_HANDLERS,
    {
        "dnd2024.swallowed": reduce_swallowed,
        "dnd2024.swallow.ended": reduce_swallow_ended,
    },
    CLOCKWORK_HANDLERS,
)

__all__ = [
    "CombatReducerMixin",
    "EVENT_HANDLERS",
    "MAX_TEMPORARY_SLOT_LEVEL",
    "_position_delta",
]


class CombatReducerMixin:
    """Apply validated events to a detached authoritative snapshot."""

    __slots__ = ()

    if TYPE_CHECKING:
        bundle: LoadedRulesetBundle
        def _conditions(
            self, snapshot: dict[str, Any], combat: dict[str, Any], target_id: str,
        ) -> dict[str, Any]: ...
        def _expire_conditions(
            self, snapshot: dict[str, Any], combat: dict[str, Any], actor_id: str,
            previous_actor_id: str,
        ) -> None: ...
        def _remove_concentration_conditions(
            self, snapshot: dict[str, Any], combat: dict[str, Any], owner: str,
        ) -> None: ...

    def _reduce_context(self) -> ReduceContext:
        return ReduceContext(
            bundle=self.bundle,
            conditions_of=self._conditions,
            expire_conditions=self._expire_conditions,
            remove_concentration_conditions=self._remove_concentration_conditions,
        )

    def _reduce_event(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None:
        # Preserve snapshot structure access ordering before dispatch.
        _ = snapshot["ruleset_state"]["combat"]
        event_type = str(event["type"])
        # Scene facts and spell adjudication records are world state that both
        # this engine and the field engine produce, so the base reducer owns
        # reducing them: an engine must reduce every event it can emit.
        if event_type.startswith("dnd2024.scene."):
            from ..field.facts import reduce_scene_event, sync_scene_light

            if reduce_scene_event(snapshot, event):
                sync_scene_light(snapshot["ruleset_state"])
                return
        elif event_type.startswith("dnd2024.spell.adjudication."):
            from ..field.adjudications import reduce_adjudication_event

            if reduce_adjudication_event(snapshot, event):
                return
        elif event_type.startswith("dnd2024.world_effect."):
            from ..field.world_effects import reduce_world_effect_event

            if reduce_world_effect_event(snapshot, event):
                return
        elif event_type.startswith("dnd2024.comm."):
            from ..field.communications import reduce_comm_event

            if reduce_comm_event(snapshot, event):
                return
        if event_type in _NOOP_EVENTS:
            return
        handler = EVENT_HANDLERS.get(event_type)
        if handler is None:
            raise EventBatchError(f"unsupported event type: {event_type}")
        handler(snapshot, event, self._reduce_context())

    def _release_grapples_of(
        self, snapshot: dict[str, Any], combat: dict[str, Any], grappler_id: str,
    ) -> None:
        release_grapples_of(snapshot, combat, grappler_id, self._conditions)

    def finalize_batch(self, snapshot: dict[str, Any]) -> None:
        """S0-MM18：一批事件落完后的跨实体规则——擒抱超出射程就松手。

        规则只问两只生物此刻的距离，不问是谁移的（走开、被推开、传送、
        拖拽都算）。逐事件判会在拖拽的配对移动中间误判：抓人者的位置事件
        先落，被拖者还没动，距离会短暂超过射程。所以等整批位置事件都落完
        再量一次；条件移除回执走 ``emitted_events`` 进入账本，重放一致。
        """

        if not snapshot.pop("_positions_moved", False):
            return
        combat = (snapshot.get("ruleset_state") or {}).get("combat")
        if not isinstance(combat, dict):
            return
        events = release_distant_grapples(snapshot, combat, self._conditions)
        if events:
            snapshot.setdefault("emitted_events", []).extend(events)

    def _companion_character(self, snapshot: dict[str, Any], companion_id: str) -> dict[str, Any]:
        return companion_character(snapshot, companion_id)

    def _canonical_of(self, snapshot: dict[str, Any], kind: str, raw_id: str) -> dict[str, Any]:
        return canonical_actor_character(snapshot, kind, raw_id)

    def _apply_temp_hp_change(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None:
        apply_temp_hp_change(snapshot, event)

    def _apply_hp_change(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None:
        apply_hp_change(snapshot, event, self.bundle, conditions_of=self._conditions)

    @staticmethod
    def _end_damage_conditions(
        conditions: dict[str, Any], before_hp: int, after_hp: int,
        event: dict[str, Any],
    ) -> None:
        end_damage_conditions(conditions, before_hp, after_hp, event)

    def _open_relentless_rage(
        self, snapshot: dict[str, Any], target_id: str, before: int,
        event: dict[str, Any], marker: dict[str, Any],
    ) -> None:
        open_relentless_rage(snapshot, target_id, before, event, marker)
