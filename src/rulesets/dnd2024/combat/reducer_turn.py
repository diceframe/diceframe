"""Encounter lifecycle, turn schedule, reaction, and decision reducers."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import src.rulesets.dnd2024.encounters.rhythm as rhythm
from src.rulesets.dnd2024.character.heroic_inspiration import (
    carry_over_pending_decisions,
)

from src.rulesets.events import EventBatchError

from . import spatial
from .primitives import (
    PERSISTENT_RAGE_DURATION,
    TURNS_SCOPED_DURATIONS,
    UNTIL_GRAPPLE_ENDS_DURATION,
    UNTIL_SWALLOW_ENDS_DURATION,
)
from .legendary_actions import (
    LEGENDARY_ACTION_USED,
    LEGENDARY_WINDOW_CLOSED,
    LEGENDARY_WINDOW_OPENED,
    LEGENDARY_WINDOW_UPDATED,
    OPTION_LIMIT_OWNER_TURN_START,
)
from .reducer_common import EventHandler, ReduceContext
from .swallows import reset_swallow_turn_damage

# 只在回合边界到期的条件时长；战斗结束时一并清除。
_TURN_SCOPED_DURATIONS = frozenset({
    "actor_turn_start", "target_turn_start", "target_turn_end",
    "caster_turn_end", "caster_next_turn_end", "after_next_attack",
    "attacker_next_turn_start",
}) | TURNS_SCOPED_DURATIONS


def _reduce_encounter_readiness_changed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    state = snapshot["ruleset_state"]
    request = state.get("encounter_request")
    if not isinstance(request, dict) or request.get("status") != "pending":
        raise EventBatchError("encounter readiness has no pending request")
    player_id = str(event["player_id"])
    ready_ids = {
        str(item) for item in request.get("ready_player_ids") or [] if str(item)
    }
    if event.get("ready"):
        ready_ids.add(player_id)
    else:
        ready_ids.discard(player_id)
    request["ready_player_ids"] = sorted(ready_ids)


def _reduce_encounter_request_dismissed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    state = snapshot["ruleset_state"]
    request = state.get("encounter_request")
    if not isinstance(request, dict) or request.get("status") != "pending":
        raise EventBatchError("encounter dismissal has no pending request")
    # 与 ``combat.start`` 落地后那次清除同形：请求走了，跟着它记账的就绪名单
    # 一起走。不留"已撤销"的墓碑——读这个键的地方只认 pending，而"没有请求"
    # 是每一条读路径本来就要处理的形状。
    state.pop("encounter_request", None)


def _reduce_combat_player_joined(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    if not actor_id.startswith("player:"):
        raise EventBatchError("joined combat actor must be a player")
    if actor_id in combat.get("initiative", []):
        raise EventBatchError("player is already in combat initiative")
    raw_id = actor_id.removeprefix("player:")
    if raw_id not in snapshot["characters"]:
        raise EventBatchError("joined combat player does not exist")
    order = combat.setdefault("initiative", [])
    insert_index = max(0, min(len(order), int(event.get("insert_index", len(order)))))
    order.insert(insert_index, actor_id)
    combat.setdefault("initiative_rolls", []).append({
        "actor_id": actor_id,
        "roll": int(event.get("roll", 0) or 0),
        "modifier": int(event.get("modifier", 0) or 0),
        "total": int(event.get("total", 0) or 0),
        "kind": "player",
        "joined_late": True,
        **{
            key: deepcopy(event[key])
            for key in ("revive_penalty", "advantage_sources", "rolls", "advantage_mode", "cancelled")
            if key in event
        },
    })
    combat.setdefault("positions", {})[actor_id] = int(event.get("position", 0) or 0)
    combat.setdefault("reactions", {})[actor_id] = 1
    # slot 才是回合表：只往 initiative 里插人会让新加入者永远轮不到。
    # 插入点在"当前回合之后"，当前 slot 的下标因此保持不变，已结算的
    # 先攻顺序也不会被重排。
    slots = combat.get("turn_slots")
    if isinstance(slots, list):
        index = max(0, min(len(slots), int(combat.get("turn_index", 0) or 0) + 1))
        slots.insert(index, {
            "slot_id": f"{actor_id}#1", "actor_id": actor_id,
            "initiative_total": int(event.get("total", 0) or 0),
            "kind": "normal",
        })


def _reduce_combat_started(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    state = snapshot["ruleset_state"]
    previous_combat = state.get("combat")
    carried_pending = carry_over_pending_decisions(previous_combat)
    state["combat"] = {
        "status": "active", "round": event["round"], "turn_index": int(event.get("turn_index", 0)),
        "initiative": deepcopy(event["initiative"]),
        # 首轮 turn 顺序的权威形态：一个角色可以有两个 slot（Thief's
        # Reflexes），``initiative`` 仍保持去重，因为其他读者只问
        # "谁在场"。旧事件没有这个字段时退回单 slot 语义。
        "turn_slots": deepcopy(event.get("turn_slots") or []),
        "initiative_rolls": deepcopy(event["initiative_rolls"]),
        "enemies": deepcopy(event["enemies"]),
        "positions": deepcopy(event["positions"]),
        "economy": deepcopy(event["economy"]),
        "pending_decisions": carried_pending, "position_mode": event["position_mode"],
        "reactions": deepcopy(event["reactions"]),
        "feature_usage": {},
        # Reckless 的"本回合第一次攻击"计数与 Studied Attacks 的目标
        # 标记都只活在一场战斗里：新战斗从零开始，不继承上一场。
        "attack_rolls": {},
        "attack_marks": {},
        "encounter_instance_id": str(event.get("encounter_instance_id") or ""),
        "encounter_preset_id": str(event.get("encounter_preset_id") or ""),
        "origin_step_id": str(event.get("origin_step_id") or ""),
        "mode": str(event.get("mode") or "sandbox"),
        "adventure_binding": deepcopy(event.get("adventure_binding")),
        # C2A：掩护声明随战斗生灭，不落盘到角色卡。
        "cover": {},
        "obscurement": {},
        # 表面接触（石面/空中/其他）是 GM 对本场场景的现场确认，同样随战斗生灭。
        "surfaces": {},
        "zones": {},
        # 遭遇级的持握与骑乘：两者都随这场战斗生灭，不落盘到角色卡。
        "hands": {},
        # 本回合谁打过谁：Horde Breaker 与"第二目标未被打过"共用。
        "attack_history": [],
        "mark_damage_history": [],
        "mounted": deepcopy(event.get("mounted") or {}),
    }
    legendary_pools: dict[str, Any] = {}
    for key, entry in (state["combat"].get("enemies") or {}).items():
        if not isinstance(entry, dict) or not entry.get("legendary_actions"):
            continue
        enemy_id = str(entry.get("id") or key)
        legendary_pools[f"enemy:{enemy_id}"] = {
            "uses_left": int(entry.get("legendary_action_uses") or 0),
            "options_used": [],
        }
    if legendary_pools:
        state["combat"]["legendary_actions"] = legendary_pools
        state["combat"]["legendary_window"] = None
    surprise = event.get("surprise")
    if isinstance(surprise, dict):
        state["combat"]["surprise"] = deepcopy(surprise)
    if str(event.get("position_mode") or "") == spatial.POSITION_MODE_GRID:
        # 加法字段：旧事件没有 board，仍按 theater 重放，绝不猜二维。
        try:
            spatial.apply_started(state["combat"], event)
        except spatial.SpatialError as exc:
            raise EventBatchError(str(exc)) from exc
    summons = ((state.get("party") or {}).get("summons") or {}).values()
    for record in summons:
        if isinstance(record, dict) and record.get("command_cost"):
            record["commanded"] = False
    # Scene light facts already standing (out-of-combat Light, GM ambient)
    # reach the frozen board as a combat-owned projection; the pure light
    # readers only ever receive the combat dict.
    from ..field.facts import scene_light_projection

    scene_light = scene_light_projection(state)
    if scene_light["ambient"] is not None or scene_light["sources"]:
        state["combat"]["scene_light"] = scene_light


def _reduce_combat_ended(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    state = snapshot["ruleset_state"]
    combat = state["combat"]
    combat["status"] = "ended"
    combat["outcome"] = str(event.get("reason") or "ended")
    combat["economy"] = {}
    # 握持、骑乘与两个攻击窗口账本都是"这一场"的事实：战斗结束就没有
    # 回合，也没有"手上拿着什么"。留着它们只会让下一场之前的读取看到
    # 一场已经结束的战斗的姿势。
    for key in (
        "hands", "mounted", "light_attacks", "loading_shots", "attack_marks",
        "granted_attacks", "armed_triggers", "surfaces",
    ):
        combat[key] = {}
    combat.pop("attachments", None)
    combat.pop("scene_light", None)
    # 英雄激励窗口的核销账本同样只属于"这一场"：窗口 id 含全局
    # state_version，跨场不会撞号；战斗结束后没有待决窗口，留着只会随
    # 场次单调增长。
    state.pop("heroic_inspiration_spent_windows", None)
    if "legendary_actions" in combat:
        combat["legendary_actions"] = {}
        combat["legendary_window"] = None
    # 狂暴靠每回合攻击或附赠动作续期；按回合计时的效果也只在回合
    # 边界到期。战斗结束后没有回合，它们随之结束；``duration=combat``
    # （如 Hide 的 Invisible）同样以本场战斗为界，不能带进下一场战斗。
    party = [*snapshot["characters"].values()]
    companions = (state.get("party") or {}).get("companions") or {}
    for companion in companions.values():
        canonical = companion.get("ruleset_character") if isinstance(companion, dict) else None
        if isinstance(canonical, dict):
            party.append(canonical)
    for record in ((state.get("party") or {}).get("summons") or {}).values():
        if isinstance(record, dict):
            party.append(record)
    for character in party:
        conditions = character.get("conditions") or {}
        for condition_id in [
            key for key, value in conditions.items()
            # 持久狂暴是"10 分钟"而不是"到战斗结束"：结束一场战斗
            # 不在官方提前结束条件里，仍在期限内的它必须留下来。
            if not (
                isinstance(value, dict)
                and (
                    value.get("duration") == PERSISTENT_RAGE_DURATION
                    or (
                        (value.get("source_rider") == "save_action" or value.get("weapon_state"))
                        and isinstance(value.get("expires_at_minute"), int)
                    )
                )
            )
            and (
                key == "rage" or (
                    isinstance(value, dict) and (
                        value.get("duration") in _TURN_SCOPED_DURATIONS
                        or value.get("duration") == "combat"
                        # `until_stand` 的结束条件是"站起来"，战斗结束
                        # 后没有那个动作了：姿势不能带进下一场。它与
                        # "按回合到期"不是一回事，所以不复用集合。
                        # `until_grapple_ends` 同理：战斗结束没有擒抱可挂。
                        or value.get("duration") in {
                            "until_stand", UNTIL_GRAPPLE_ENDS_DURATION,
                            UNTIL_SWALLOW_ENDS_DURATION,
                        }
                    )
                )
            )
        ]:
            conditions.pop(condition_id, None)
    encounter_id = str(combat.get("encounter_instance_id") or "")
    if encounter_id:
        history = state.setdefault("combat_history", [])
        if not any(
            isinstance(item, dict) and item.get("encounter_instance_id") == encounter_id
            for item in history
        ):
            history.append({
                "encounter_instance_id": encounter_id,
                "encounter_preset_id": str(combat.get("encounter_preset_id") or ""),
                "origin_step_id": str(combat.get("origin_step_id") or ""),
                "outcome": combat["outcome"],
                # S9：节奏闸门要知道"跟谁打的"。签名来自 combat 自己，
                # 不给 ``combat.started`` 增键——事件形状不因本片变动。
                # 叙事回合由 runtime 在批次落地后补：reducer 只认 combat，
                # 不认 progression，编一个回合号就等于编时间。
                "signature": [
                    list(pair)
                    for pair in rhythm.roster_signature(combat.get("enemies"))
                ],
            })
            del history[:-64]


def _reduce_turn_advanced(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    ctx.expire_conditions(
        snapshot, combat, str(event["actor_id"]),
        str(event["previous_actor_id"]),
    )
    combat["round"] = int(event["round"])
    combat["turn_index"] = int(event["turn_index"])
    reset_swallow_turn_damage(combat)
    # 区域寿命不在这里扣：`turn.advanced` 每人一次，而时长单位是轮。区域存
    # `expires_at_round` / `expires_at_minute`，由 `_zone_expiry_events` 到点
    # 发 `zone.removed`（见 `spells.duration.zone_deadlines`）。
    combat["economy"] = deepcopy(event["economy"])
    # 换回合：整份 economy 被新的替换，``capabilities_used`` 里的
    # "本回合一次"标记随之消失，不需要单独的清理。
    combat.setdefault("reactions", {})[str(event["actor_id"])] = 1
    new_actor = str(event["actor_id"])
    if new_actor.startswith("enemy:"):
        owner = (combat.get("enemies") or {}).get(new_actor.removeprefix("enemy:"))
        if isinstance(owner, dict) and owner.get("legendary_actions"):
            combat.setdefault("legendary_actions", {})[new_actor] = {
                "uses_left": int(owner.get("legendary_action_uses") or 0),
                "options_used": [],
            }
    previous = str(event.get("previous_actor_id") or "")
    if previous.startswith("summon:"):
        summons = ((snapshot["ruleset_state"].get("party") or {}).get("summons") or {})
        record = summons.get(previous.removeprefix("summon:"))
        if isinstance(record, dict) and record.get("command_cost"):
            record["commanded"] = False


def _reduce_reaction_spent(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    reactions = combat.setdefault("reactions", {})
    if int(reactions.get(actor_id, 0) or 0) < 1:
        raise EventBatchError("reaction is already spent")
    reactions[actor_id] = 0


def _reduce_decision_pending(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    combat.setdefault("pending_decisions", []).append({
        key: deepcopy(value) for key, value in event.items() if key != "type"
    })


def _reduce_decision_cleared(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    combat["pending_decisions"] = [
        item for item in combat.get("pending_decisions", [])
        if item.get("decision_id") != event["decision_id"]
    ]


def _reduce_legendary_window_opened(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    if isinstance(combat.get("legendary_window"), dict):
        raise EventBatchError("legendary action window is already open")
    combat["legendary_window"] = {
        "window_id": str(event["window_id"]),
        "after_actor_id": str(event["after_actor_id"]),
        "acted_actor_ids": [],
        "phase": "choosing",
        "resume": None,
    }


def _reduce_legendary_window_updated(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    window = combat.get("legendary_window")
    if (
        not isinstance(window, dict)
        or str(window.get("window_id") or "") != str(event.get("window_id") or "")
    ):
        raise EventBatchError("legendary action window does not match")
    phase = str(event.get("phase") or "")
    if phase not in {"choosing", "settling"}:
        raise EventBatchError("legendary action window phase is invalid")
    window["phase"] = phase
    window["resume"] = (
        deepcopy(event.get("resume")) if phase == "settling" else None
    )


def _reduce_legendary_window_closed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    window = combat.get("legendary_window")
    if (
        not isinstance(window, dict)
        or str(window.get("window_id") or "") != str(event.get("window_id") or "")
    ):
        raise EventBatchError("legendary action window does not match")
    combat["legendary_window"] = None


def _reduce_legendary_action_used(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    window = combat.get("legendary_window")
    if (
        not isinstance(window, dict)
        or str(window.get("window_id") or "") != str(event.get("window_id") or "")
    ):
        raise EventBatchError("legendary action window does not match")
    if str(window.get("phase") or "choosing") != "choosing":
        raise EventBatchError("legendary action window is not choosing")
    actor_id = str(event.get("actor_id") or "")
    pools = combat.get("legendary_actions")
    pool = pools.get(actor_id) if isinstance(pools, dict) else None
    if not isinstance(pool, dict):
        raw_id = actor_id.removeprefix("enemy:") if actor_id.startswith("enemy:") else ""
        enemy = (combat.get("enemies") or {}).get(raw_id)
        if not isinstance(enemy, dict) or not enemy.get("legendary_actions"):
            raise EventBatchError("legendary action actor has no uses pool")
        pool = {
            "uses_left": int(enemy.get("legendary_action_uses") or 0),
            "options_used": [],
        }
        combat.setdefault("legendary_actions", {})[actor_id] = pool
    cost = int(event.get("cost") or 0)
    if cost <= 0 or int(pool.get("uses_left") or 0) < cost:
        raise EventBatchError("not enough legendary action uses remain")
    pool["uses_left"] = int(pool["uses_left"]) - cost
    option_id = str(event.get("option_id") or "")
    if event.get("option_limit") == OPTION_LIMIT_OWNER_TURN_START:
        used = list(pool.get("options_used") or [])
        if option_id in used:
            raise EventBatchError("legendary action option is already locked")
        used.append(option_id)
        pool["options_used"] = used
    acted = window.setdefault("acted_actor_ids", [])
    if actor_id in acted:
        raise EventBatchError("legendary action actor already acted in this window")
    acted.append(actor_id)


TURN_HANDLERS: dict[str, EventHandler] = {
    "dnd2024.encounter.readiness.changed": _reduce_encounter_readiness_changed,
    "dnd2024.encounter.request.dismissed": _reduce_encounter_request_dismissed,
    "dnd2024.combat.player_joined": _reduce_combat_player_joined,
    "dnd2024.combat.started": _reduce_combat_started,
    "dnd2024.combat.ended": _reduce_combat_ended,
    "dnd2024.turn.advanced": _reduce_turn_advanced,
    "dnd2024.reaction.spent": _reduce_reaction_spent,
    "dnd2024.decision.pending": _reduce_decision_pending,
    "dnd2024.decision.cleared": _reduce_decision_cleared,
    LEGENDARY_WINDOW_OPENED: _reduce_legendary_window_opened,
    LEGENDARY_WINDOW_UPDATED: _reduce_legendary_window_updated,
    LEGENDARY_WINDOW_CLOSED: _reduce_legendary_window_closed,
    LEGENDARY_ACTION_USED: _reduce_legendary_action_used,
}
