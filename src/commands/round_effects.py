"""回合解析结果的附加效果应用。"""

from __future__ import annotations

from src.engine.modules import game_config

from collections.abc import Mapping, Sequence, Set as AbstractSet
import logging
import re
from typing import Any

from src.commands.round_helpers import default_quick_actions_by_class
from src.commands.state_recap import build_state_change_messages, snapshot_public_player_state
from src.engine import module_hooks
from src.engine.character_utils import revive_character
from src.engine.difficulty import EASY as EASY_DIFFICULTY
from src.engine.difficulty import HARD as HARD_DIFFICULTY
from src.engine.game_instance import GameInstance
from src.engine.health import record_health_event
from src.engine.modules import progression_state
from src.engine.puzzle import PuzzleState
from src.engine.state_mutation_legality import parse_consumable_hp_recovery, parse_item_qty
from src.rulesets.contracts import (
    CharacterRevivalRuntime,
    NarrativeAdvancementRuntime,
    NarrativeCombatSignalRuntime,
)

logger = logging.getLogger("trpg")


def _name_matches_text(item_name: str, text_folded: str) -> bool:
    """Match an item name against folded text using word boundaries for Latin/ASCII names."""
    needle = item_name.strip().casefold()
    if len(needle) < 2 or not text_folded:
        return False
    if needle.isascii() and any(ch.isalnum() for ch in needle):
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", text_folded))
    return needle in text_folded


def filter_unbacked_confirmed_items(
    instance: GameInstance,
    data: dict[str, Any],
    *,
    public_state_before: Mapping[str, Any],
    rejected_ops: Sequence[Mapping[str, Any]] = (),
    allowed_player_uids: AbstractSet[str] | None = None,
    actions: Sequence[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Compare each affected item with its own before-image.

    A scene change cannot establish consumption, nor does reading an owned
    document require an inventory delta. Preserve unrelated observations.
    """
    confirmed = data.get("confirmed")
    if not isinstance(confirmed, list) or not confirmed:
        return []
    denied: set[tuple[str, str]] = set()
    action_rows = actions if actions is not None else instance.action_queue
    for action in action_rows:
        uid = str(action.get("user_id") or "")
        if uid not in instance.players:
            continue
        text = str(action.get("text") or "").casefold()
        for item in instance.get_character_sheet(uid).get("inventory", []) or []:
            if not isinstance(item, Mapping) or parse_item_qty(item) <= 0:
                continue
            name = str(item.get("name") or "").strip()
            if _name_matches_text(name, text) and (
                item.get("category") == "consumable"
                or parse_consumable_hp_recovery(str(item.get("effect") or ""))
            ):
                denied.add((uid, name))

    for op in rejected_ops:
        uid = str(op.get("uid"))
        if allowed_player_uids is not None and uid not in allowed_player_uids:
            continue
        name = str(op.get("item") or "").strip()
        if name:
            denied.add((uid, name))
            if op.get("kind") == "equipment_op":
                # Equipment labels may include a qualifier missing from the
                # player's original action. Restrict aliases to that actor.
                for action in action_rows:
                    if action.get("user_id") != uid:
                        continue
                    text = str(action.get("text") or "").casefold()
                    for start in range(len(name) - 1):
                        if _name_matches_text(name[start:], text):
                            denied.add((uid, name[start:]))
    for row in module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []:
        if not isinstance(row, Mapping) or row.get("status") != "rejected":
            continue
        uid = str(row.get("player"))
        if allowed_player_uids is not None and uid not in allowed_player_uids:
            continue
        if row.get("kind") in ("inventory_consume", "inventory_add"):
            denied.add((uid, str(row.get("item") or "").strip()))
    if not denied:
        return []
    after = snapshot_public_player_state(instance)
    for uid, name in tuple(denied):
        original = public_state_before.get(uid, {})
        current = after.get(uid, {})
        for bucket in ("inventory", "equipment", "key_items"):
            if original.get(bucket, {}).get(name, 0) != current.get(bucket, {}).get(name, 0):
                denied.discard((uid, name))
                break

    def unsupported(fact: Any) -> bool:
        folded = str(fact).casefold()
        return any(_name_matches_text(name, folded) for _, name in denied)

    dropped = [fact for fact in confirmed if unsupported(fact)]
    data["confirmed"] = [fact for fact in confirmed if fact not in dropped]
    return dropped


def apply_confirmed_items(instance: GameInstance, data: dict) -> None:
    confirmed = data.get("confirmed", [])
    if not confirmed:
        return
    instance.add_confirmed_items(confirmed)


def apply_puzzle_updates(instance: GameInstance, data: dict) -> None:
    puzzle_updates = data.get("puzzle_updates", {})
    if not puzzle_updates or not instance.puzzle_manager:
        return
    for puzzle_id, new_state in puzzle_updates.items():
        puzzle = instance.puzzle_manager.get_puzzle(puzzle_id)
        if not puzzle:
            continue
        if new_state == "solved":
            puzzle.solve()
        elif new_state == "failed":
            puzzle.state = PuzzleState.FAILED
        elif new_state == "hint_given":
            puzzle.hint_given = True
        logger.info("谜题状态更新: %s → %s", puzzle_id, new_state)


def apply_ruleset_combat_signal(
    instance: GameInstance,
    data: dict,
    runtime: Any | None,
    proposal: dict[str, Any] | None = None,
) -> bool:
    """Let an authoritative runtime turn a GM combat marker into a tool request."""

    signal = str(data.get("combat_command") or "").strip().casefold()
    if signal not in {"start", "begin"} or not isinstance(
        runtime, NarrativeCombatSignalRuntime,
    ):
        return False
    return bool(runtime.apply_narrative_combat_signal(instance, signal, proposal))


def apply_revive_commands(
    instance: GameInstance, data: dict, runtime: Any | None = None,
) -> None:
    revive_commands = data.get("revive_commands", [])
    # P2-O：硬核难度禁止复活，落实"硬核=角色可永久死亡"的机制差异（不只靠 GM prompt 文案）。
    hardcore = game_config.difficulty_code(instance) == HARD_DIFFICULTY
    for cmd in revive_commands:
        uid = cmd["uid"]
        method = cmd.get("method", "spell")
        if uid not in instance.players:
            continue
        if hardcore:
            logger.info("硬核局禁止复活，忽略: %s method=%s", uid, method)
            continue
        character_sheet = instance.get_character_sheet(uid)
        if not revive_character(character_sheet, method):
            continue
        instance.set_character_sheet(uid, character_sheet)
        if isinstance(runtime, CharacterRevivalRuntime):
            runtime.on_character_revived(instance, str(uid))
        logger.info("复活: %s method=%s hp=%d",
                    instance.players[uid].get("character_name", uid),
                    method, character_sheet["hp"])


def apply_growth_rewards(
    instance: GameInstance,
    data: dict,
    response: Any,
    rule: Any,
    progression: Any,
    runtime: Any | None = None,
    *,
    include_base: bool = True,
) -> list[str]:
    if isinstance(runtime, NarrativeAdvancementRuntime):
        messages = runtime.apply_narrative_advancement_rewards(instance, data)
        return list(messages or [])
    growth_system = rule.growth_system if rule else "xp_level"
    if growth_system == "skill_improvement":
        from src.engine import module_hooks
        from src.engine.modules import checks
        module_hooks.run(module_hooks.SETTLED_SKILL_USE, instance, rule, list(checks.last_checks(instance)))
        return []

    xp_rewards: dict[str, int] = data.get("xp_rewards", {})
    level_up_msgs: list[str] = []
    for uid in instance.alive_players:
        bonus_xp = xp_rewards.get(uid, 0)
        total_xp = (10 if include_base else 0) + bonus_xp
        if total_xp <= 0:
            continue
        character_sheet = instance.get_character_sheet(uid)
        character_sheet["xp"] = character_sheet.get("xp", 0) + total_xp
        instance.set_character_sheet(uid, character_sheet)
        up_msgs = progression.try_level_up(instance, uid)
        level_up_msgs.extend(up_msgs)
    for msg in level_up_msgs:
        logger.info("%s %s", instance.game_key, msg)
    return level_up_msgs


def update_quick_actions(instance: GameInstance, data: dict) -> None:
    quick_actions = data.get("quick_actions", [])
    if not quick_actions:
        first_uid = next(iter(instance.alive_players), "")
        class_name = instance.get_character_sheet(first_uid).get("class", "")
        quick_actions = default_quick_actions_by_class(class_name, instance.language)
    instance.set_quick_actions(quick_actions)

async def apply_memory_delta(instance: GameInstance, response: Any, memory_store: Any) -> None:
    if response.memory_delta and memory_store:
        try:
            await memory_store.apply_delta(
                instance.memory_namespace, response.memory_delta, progression_state.round_value(instance),
            )
        except Exception:
            logger.exception("记忆写入失败 (round=%d)", progression_state.round_value(instance))
            record_health_event(
                instance,
                component="memory",
                code="MEMORY_WRITE_FAILED",
                severity="warning",
                title="记忆写入失败",
                message="本轮 memory_delta 未能写入长期记忆。",
                impact="长团连续性可能下降，AI 之后可能忘记本轮关键事实。",
                fallback="skip_memory_delta",
                repair_hint="检查 memory 数据库、embedding 配置或手动记录关键事实。",
            )


def apply_plot_update(instance: GameInstance, response: Any) -> None:
    plot_update = response.plot_update
    if isinstance(plot_update, dict) and "adventure_completion" in plot_update:
        plot_update = dict(plot_update)
        plot_update.pop("adventure_completion", None)
    if isinstance(plot_update, dict) and 'story_transition' in plot_update:
        from src.engine import module_hooks
        module_hooks.record(instance, 'story_candidate', plot_update['story_transition'])
    if plot_update and instance.plot_tracker:
        try:
            changes = instance.plot_tracker.apply_update(
                plot_update, progression_state.round_value(instance),
            )
            if changes:
                logger.info("剧情更新: round=%d, changes=%s", progression_state.round_value(instance), changes)
        except Exception:
            logger.exception("剧情更新异常，已跳过 (round=%d)", progression_state.round_value(instance))


def store_private_messages(instance: GameInstance, response: Any) -> None:
    info_asym = response.info_asymmetry or {}
    for uid, msg in info_asym.items():
        instance.append_private_message(uid, {
            "round": progression_state.round_value(instance),
            "text": msg,
        })


def append_state_change_messages(
    instance: GameInstance,
    response: Any,
    public_state_before: dict[str, dict],
    data: dict,
) -> list[str]:
    state_change_msgs = build_state_change_messages(instance, public_state_before, data)
    if not state_change_msgs:
        return []
    for msg in state_change_msgs:
        logger.info("%s %s", instance.game_key, msg)
    return state_change_msgs
