"""Viewer projection of D&D 2024 combat data: monster stat blocks are GM-only.

The authoritative state keeps full enemy stat blocks (attacks, abilities,
saving throws) because combat resolution needs them.  Non-GM viewers -- seated
players and P2P guests relayed as a seat -- only get what the combat roster
already shows them: name, exact HP, AC, speed and conditions.  The encounter
preset catalog is GM tooling; players see at most a name/description preview
of the encounter the story is asking for.
"""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from typing import Any

from src.engine.player_control import is_ai_controlled

from .hit_triggers import HIT_TRIGGER_DECISION
from .primitives import SPECIES_DAMAGE_REACTION_DECISION, TRIGGER_WINDOW_DECISION
from .trigger_windows import public_offer
from .reaction_spells import HIT_REACTION_DECISION

PUBLIC_ENEMY_FIELDS = (
    "id", "name", "hp", "max_hp", "temp_hp", "armor_class", "speed", "conditions",
)
PUBLIC_PRESET_FIELDS = ("id", "name", "description", "difficulty")
_BATCH_LIST_KEYS = ("automatic_event_batches", "resolved_event_batches")

# Pending decisions are authoritative state, not a second stat-block channel.
# A non-GM owner needs the rolled result and the choices required to resolve the
# window, but never the held settlement (which may contain an enemy weapon
# profile or an internal intent).  Keep this allow-list explicit so new
# decision fields fail closed at the public boundary.
_PUBLIC_DECISION_FIELDS = frozenset({
    "decision_id", "kind", "surface", "window_code", "window_owner_id",
    "actor_id", "attacker_id", "target_id", "assigned_to", "options",
    "check", "resource_id", "die_sides", "damage_sides", "damage_event",
    "attack_total", "armor_class", "critical", "spells", "features",
    "threat_actor_ids", "movement",
    # 拨挡的重定向窗口：目标列表、豁免 DC、Focus 价格与伤害骰都属于"玩家要做的
    # 那个决定"本身。不投影它，玩家会收到一个只有 redirect/decline 两个选项
    # 却看不到任何目标的窗口。窗口内部的结算链（damage_event/next_decision）
    # 仍按既有规则过滤。
    "redirect",
    # S0-HT1 统一命中触发窗口：候选行是玩家做决定所需的全部；已选列表
    # （picks）与续接参数（intent_id/attack）刻意不在公开白名单里。
    "triggers",
    # S2-HI：英雄激励重掷窗口的公开面（整组骰面、可选索引、窗口身份与其
    # 归属人）；续接结算 settlement 刻意不在白名单里。溢出转赠窗口只暴露
    # 目标列表与来源。
    "roll_id", "rolls", "selectable_indexes", "window_id",
    "owner_id", "eligible_target_ids", "source",
    # 通用触发窗口：公开的是触发器、类型安全摘要与 offer 列表（不含
    # trigger_payload 里的挂起事件原文）；每个 offer 的 payload 也不投影。
    "trigger", "phase", "max_picks", "offers", "trigger_summary",
    "source_actor_id",
})
#: 一行命中触发候选里，非 GM 可见的字段。``owner`` 与内部条件规格
#: （``condition_spec``）是服务端账本事实，不出公开投影。
_PUBLIC_TRIGGER_FIELDS = frozenset({
    "trigger_id", "source", "feature_id", "spell_ref", "name", "cost",
    "damage_dice", "damage_types", "once_per_turn",
    "damage_dice_per_slot_level", "available_slot_levels",
    "default_slot_level", "condition", "heal", "hit_die",
    "hit_dice_available", "casting_time", "level", "damage_type",
    # IT-24 物品充能行：玩家要据此选充能档；item_ref/instance_id/owner 仍是
    # 服务端账本事实，刻意不公开。
    "charge_cost",
})
#: ``source_actor_id`` 是公开的伤害归属（与 ``condition.applied`` 同口径），
#: 非 GM 需要它来判断"这次伤害算谁的"——伤害窗口的续接也依赖同一事实。
_PUBLIC_DAMAGE_FIELDS = frozenset({
    "type", "resource", "target_id", "source_actor_id", "delta", "amount",
    "damage_type", "critical", "rolls", "resisted", "resistance", "penalty",
    "penalty_rolls",
})
#: 决策要求"在看到结果之前决定"时，伤害事件只保留能描述这件事的字段。
#: 例如 Savage Attacker：若玩家先看到这一组骰面，就可以"只在这组低时才重掷"，
#: 比印刷版的能力更强。骰面在 resolve 之后的事件里才公开。
_CONCEALED_DAMAGE_FIELDS = frozenset({
    "type", "target_id", "damage_type", "critical",
})
def public_enemy(enemy: Any) -> Any:
    if not isinstance(enemy, dict):
        return enemy
    return {key: deepcopy(enemy[key]) for key in PUBLIC_ENEMY_FIELDS if key in enemy}


def _public_enemies(enemies: Any) -> Any:
    if isinstance(enemies, dict):
        return {key: public_enemy(value) for key, value in enemies.items()}
    if isinstance(enemies, list):
        return [public_enemy(value) for value in enemies]
    return enemies


def _public_damage_event(event: Any) -> Any:
    if not isinstance(event, dict):
        return event
    return {
        key: deepcopy(event[key])
        for key in _PUBLIC_DAMAGE_FIELDS
        if key in event
    }


def public_pending_decision(
    decision: Any, *, viewer_id: str = "", viewer_is_gm: bool = False,
) -> dict[str, Any] | None:
    """Project one pending decision for a viewer without exposing internals.

    GM tooling may inspect the full authoritative decision.  A non-GM only
    receives a decision assigned to that viewer, and the internal settlement
    chain is deliberately omitted even for the owner.
    """

    if not isinstance(decision, dict):
        return None
    if viewer_is_gm:
        return deepcopy(decision)
    assigned_to = str(decision.get("assigned_to") or "")
    if not str(viewer_id or "") or not assigned_to or assigned_to != str(viewer_id):
        return None
    projected: dict[str, Any] = {}
    for key in _PUBLIC_DECISION_FIELDS:
        if key not in decision:
            continue
        if key == "damage_event":
            projected[key] = _public_damage_event(decision[key])
            if decision.get("conceal_damage"):
                # 这个窗口的存在理由是"选择发生在结果之前"；数值与骰面
                # 留到 resolve 之后的事件里（GM 分支不受影响）。
                projected[key] = {
                    field: projected[key][field]
                    for field in _CONCEALED_DAMAGE_FIELDS
                    if field in projected[key]
                }
        elif key == "next_decision":
            # Nested decisions are authoritative continuation state; the owner
            # resolves only the current window and must not receive the chain.
            continue
        elif key == "triggers":
            rows = decision[key]
            projected[key] = [
                {
                    field: deepcopy(row[field])
                    for field in _PUBLIC_TRIGGER_FIELDS
                    if field in row
                }
                for row in (rows if isinstance(rows, list) else [])
                if isinstance(row, dict)
            ]
        elif key == "offers":
            rows = decision[key]
            projected[key] = [
                item
                for row in (rows if isinstance(rows, list) else [])
                if (item := public_offer(row)) is not None
            ]
        else:
            projected[key] = deepcopy(decision[key])
    return projected


def public_pending_decisions(
    decisions: Any, *, viewer_id: str = "", viewer_is_gm: bool = False,
) -> list[dict[str, Any]]:
    if not isinstance(decisions, list):
        return []
    return [
        projected
        for decision in decisions
        if (projected := public_pending_decision(
            decision, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
        )) is not None
    ]


def gm_pending_decisions(
    instance: Any, combat: dict[str, Any], actor_id: str,
) -> list[dict[str, Any]]:
    """Pending decisions a real GM must still see, including AI-owned species reactions."""

    def _gm_species_pending(item: dict[str, Any]) -> bool:
        if item.get("kind") not in {
            SPECIES_DAMAGE_REACTION_DECISION, TRIGGER_WINDOW_DECISION,
        }:
            return False
        owner = str(item.get("actor_id") or "")
        return owner.startswith("companion:") or (
            owner.startswith("player:")
            and is_ai_controlled(instance, owner.removeprefix("player:"))
        )

    return [
        item for item in combat.get("pending_decisions", [])
        if (
            item.get("assigned_to") == actor_id
            and item.get("kind") not in {
                HIT_TRIGGER_DECISION, HIT_REACTION_DECISION,
            }
        )
        or _gm_species_pending(item)
    ]


def public_combat_state(
    combat: Any, *, viewer_id: str = "", viewer_is_gm: bool = False,
) -> Any:
    if not isinstance(combat, dict):
        return combat
    projected = deepcopy(combat)
    scene_light = projected.get("scene_light")
    if isinstance(scene_light, dict) and not viewer_is_gm:
        if scene_light.pop("ambient_visibility", None) == "gm":
            scene_light["ambient"] = None
        for key, source in list((scene_light.get("sources") or {}).items()):
            if isinstance(source, dict) and source.get("visibility") == "gm":
                del scene_light["sources"][key]
        if scene_light.get("ambient") is None and not scene_light.get("sources"):
            projected.pop("scene_light", None)
    if "enemies" in projected:
        projected["enemies"] = _public_enemies(projected["enemies"])
    if "pending_decisions" in projected:
        projected["pending_decisions"] = public_pending_decisions(
            combat.get("pending_decisions"),
            viewer_id=viewer_id,
            viewer_is_gm=viewer_is_gm,
        )
    return projected


def _gm_only_event(event: dict[str, Any]) -> bool:
    """Whether an event (or its payload) is marked as GM-only."""

    if str(event.get("visibility") or "") == "gm":
        return True
    effect = event.get("effect")
    return isinstance(effect, dict) and str(effect.get("visibility") or "") == "gm"


def public_event_batch(
    batch: Any, *, viewer_id: str = "", viewer_is_gm: bool = False,
) -> Any:
    if not isinstance(batch, dict):
        return batch
    projected = deepcopy(batch)
    events = projected.get("events")
    if isinstance(events, list):
        from ..field.adjudications import public_adjudication_event
        from ..field.world_effects import public_world_effect_event
        from ..field.communications import public_comm_event

        public_events: list[Any] = []
        for event in events:
            if not isinstance(event, dict):
                public_events.append(event)
                continue
            visible = public_comm_event(
                event, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
            )
            if visible is None:
                continue
            event = visible
            visible = public_adjudication_event(
                event, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
            )
            if visible is None:
                continue
            event = visible
            event = public_world_effect_event(event, viewer_is_gm=viewer_is_gm)
            if event is None:
                continue
            if event.get("type") == "dnd2024.decision.pending":
                pending = public_pending_decision(
                    event, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
                )
                if pending is None:
                    continue
                public_events.append({"type": event["type"], **pending})
                continue
            if not viewer_is_gm and _gm_only_event(event):
                continue
            if "enemies" in event:
                event["enemies"] = _public_enemies(event["enemies"])
            public_events.append(event)
        projected["events"] = public_events
    return projected


def _public_apply_result(
    result: Any, *, viewer_id: str = "", viewer_is_gm: bool = False,
) -> Any:
    if not isinstance(result, dict):
        return result
    projected = dict(result)
    if "combat" in projected:
        projected["combat"] = public_combat_state(
            projected["combat"], viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
        )
    if "event_batch" in projected:
        projected["event_batch"] = public_event_batch(
            projected["event_batch"], viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
        )
    if "pending_decision" in projected:
        pending = public_pending_decision(
            projected["pending_decision"],
            viewer_id=viewer_id,
            viewer_is_gm=viewer_is_gm,
        )
        if pending is None:
            projected.pop("pending_decision", None)
        else:
            projected["pending_decision"] = pending
    return projected


def public_intent_result(
    result: dict[str, Any], *, viewer_id: str = "", viewer_is_gm: bool = False,
) -> dict[str, Any]:
    """Project an intent/automation response for a non-GM viewer (copy)."""

    projected = _public_apply_result(
        deepcopy(result), viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
    )
    for key in _BATCH_LIST_KEYS:
        batches = projected.get(key)
        if isinstance(batches, list):
            projected[key] = [
                public_event_batch(
                    batch, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
                )
                for batch in batches
            ]
    results = projected.get("automatic_results")
    if isinstance(results, list):
        projected["automatic_results"] = [
            _public_apply_result(
                item, viewer_id=viewer_id, viewer_is_gm=viewer_is_gm,
            )
            for item in results
        ]
    return projected


def encounter_preview(
    presets: Iterable[Any], preset_ids: Iterable[str],
) -> dict[str, Any] | None:
    """Name/description of the first preset the story currently points at."""

    by_id = {
        str(preset.get("id") or ""): preset
        for preset in presets if isinstance(preset, dict)
    }
    for preset_id in preset_ids:
        preset = by_id.get(str(preset_id or ""))
        if preset is not None:
            return {
                key: deepcopy(preset[key]) for key in PUBLIC_PRESET_FIELDS if key in preset
            }
    return None


__all__ = [
    "PUBLIC_ENEMY_FIELDS", "PUBLIC_PRESET_FIELDS", "encounter_preview",
    "public_combat_state", "public_enemy", "public_event_batch",
    "public_intent_result", "public_pending_decision", "public_pending_decisions",
]
