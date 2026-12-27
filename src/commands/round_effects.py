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
from src.engine.modules import checks, progression_state
from src.engine.puzzle import PuzzleState
from src.engine.state_mutation_legality import (
    WORLD_MUTATION_KINDS,
    has_rejected_unresolved_damage,
    parse_item_qty,
    rejected_item_consume_uids,
)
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


def _round_has_settled_effect(
    instance: GameInstance,
    data: Mapping[str, Any],
    *,
    public_state_before: Mapping[str, Any] | None,
    scene_before: str | None = None,
    npcs_before: Mapping[str, Any] | None = None,
    check_results: Sequence[Mapping[str, Any]] | None = None,
) -> bool:
    """Return True when this round produced an actual authoritative state/world/plot/check effect."""
    if public_state_before is not None:
        after = snapshot_public_player_state(instance)
        for uid, before_snap in public_state_before.items():
            if after.get(uid) != before_snap:
                return True
    current_scene = str(module_hooks.narrative_view(instance).get("scene") or "")
    if scene_before is not None:
        if current_scene != scene_before:
            return True
    else:
        state_update = data.get("state_update")
        if isinstance(state_update, Mapping) and state_update.get("scene_change"):
            return True
    if npcs_before is not None:
        if dict(getattr(instance, "npcs", None) or {}) != dict(npcs_before):
            return True
    else:
        state_update = data.get("state_update")
        if isinstance(state_update, Mapping) and state_update.get("npcs"):
            return True
    plot_update = data.get("plot_update")
    if isinstance(plot_update, Mapping):
        if any(plot_update.get(k) for k in ("quests", "decisions", "relations")):
            return True
    puzzle_updates = data.get("puzzle_updates")
    puzzle_mgr = getattr(instance, "puzzle_manager", None)
    if isinstance(puzzle_updates, Mapping) and puzzle_mgr is not None:
        if any(puzzle_mgr.get_puzzle(pid) is not None for pid in puzzle_updates):
            return True
    effective_checks = (
        check_results
        if check_results is not None
        else (checks.last_checks(instance) or ())
    )
    if effective_checks:
        return True
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    if isinstance(receipts, list):
        if any(
            isinstance(r, Mapping)
            and r.get("status") == "applied"
            and r.get("kind") in WORLD_MUTATION_KINDS
            for r in receipts
        ):
            return True
    return False


def filter_unbacked_confirmed_items(
    instance: GameInstance,
    data: dict[str, Any],
    *,
    public_state_before: Mapping[str, Any] | None = None,
    scene_before: str | None = None,
    npcs_before: Mapping[str, Any] | None = None,
    rejected_ops: Sequence[Mapping[str, Any]] = (),
    allowed_player_uids: AbstractSet[str] | None = None,
    check_results: Sequence[Mapping[str, Any]] | None = None,
    actions: Sequence[Mapping[str, Any]] | None = None,
) -> list[str]:
    """Strip unverified CONFIRMED items that contradict ineffective or rejected state ops.

    Pure story/clue confirmations remain allowed. Confirmations are dropped only
    when:
    1. An authorized player's state op failed/was rejected (unresolved damage,
       missing item use, failed equip/unequip) and no settled state/world/plot
       change occurred (dropping all unverified entries), or when other settled
       effects exist, dropping entries referencing any rejected item name; or
    2. Zero settled state/world/plot/check change occurred in the round AND a
       CONFIRMED string names an unchanged owned item (from inventory,
       equipment, or key_items) that also appeared in the player's action text.
    """
    confirmed = data.get("confirmed")
    if not isinstance(confirmed, list) or not confirmed:
        return []

    has_effect = _round_has_settled_effect(
        instance,
        data,
        public_state_before=public_state_before,
        scene_before=scene_before,
        npcs_before=npcs_before,
        check_results=check_results,
    )
    authorized_rejected_ops = [
        op
        for op in rejected_ops
        if isinstance(op, Mapping)
        and (allowed_player_uids is None or str(op.get("uid") or "") in allowed_player_uids)
    ]
    rejected_consumes = rejected_item_consume_uids(instance)
    if allowed_player_uids is not None:
        rejected_consumes = {uid for uid in rejected_consumes if uid in allowed_player_uids}
    has_rejected = (
        bool(authorized_rejected_ops)
        or bool(rejected_consumes)
        or has_rejected_unresolved_damage(
            instance,
            allowed_player_uids=allowed_player_uids,
            check_results=check_results,
        )
    )
    if has_rejected and not has_effect:
        dropped = list(confirmed)
        data["confirmed"] = []
        logger.warning(
            "Suppressed unverified CONFIRMED items after ineffective state op: game=%s round=%d count=%d",
            instance.game_key,
            progression_state.round_value(instance),
            len(dropped),
        )
        return dropped

    if has_rejected and has_effect:
        rejected_item_names: set[str] = {
            str(op.get("item") or "").strip()
            for op in authorized_rejected_ops
            if len(str(op.get("item") or "").strip()) >= 2
        }
        for receipt in (module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []):
            if not isinstance(receipt, Mapping):
                continue
            if (
                receipt.get("kind") == "inventory_consume"
                and receipt.get("status") == "rejected"
                and str(receipt.get("player") or "").strip() in rejected_consumes
            ):
                item = str(receipt.get("item") or "").strip()
                if len(item) >= 2:
                    rejected_item_names.add(item)
        if rejected_item_names:
            kept: list[Any] = []
            dropped_items: list[str] = []
            for entry in confirmed:
                text = str(entry or "")
                folded = text.casefold()
                if any(_name_matches_text(name, folded) for name in rejected_item_names):
                    dropped_items.append(text)
                else:
                    kept.append(entry)
            if dropped_items:
                data["confirmed"] = kept
                logger.warning(
                    "Suppressed CONFIRMED items matching rejected item ops: game=%s round=%d count=%d",
                    instance.game_key,
                    progression_state.round_value(instance),
                    len(dropped_items),
                )
            return dropped_items
        return []

    if has_effect:
        return []

    # Zero-effect turn: check whether any CONFIRMED entry claims an unchanged
    # owned item (inventory/equipment/key_items) that the acting player acted on.
    action_list = actions if actions is not None else (getattr(instance, "action_queue", None) or ())
    acting_uids: set[str] = set()
    action_texts_folded: list[str] = []
    for action in action_list:
        if not isinstance(action, Mapping):
            continue
        uid = str(action.get("user_id") or "")
        if uid in instance.players:
            acting_uids.add(uid)
            text = str(action.get("text") or "").strip()
            if text:
                action_texts_folded.append(text.casefold())
    if not acting_uids and len(instance.players) == 1:
        acting_uids = set(instance.players)
    combined_actions_folded = "\n".join(action_texts_folded)

    unchanged_item_names: set[str] = set()
    for uid in acting_uids:
        sheet = instance.get_character_sheet(uid)
        for row in sheet.get("inventory", []) or []:
            if isinstance(row, Mapping):
                if parse_item_qty(row) <= 0:
                    continue
                name = str(row.get("name") or "").strip()
            elif isinstance(row, str):
                name = row.strip()
            else:
                continue
            if len(name) >= 2:
                unchanged_item_names.add(name)
        for bucket in ("equipment", "key_items"):
            for row in sheet.get(bucket, []) or []:
                name = (
                    str(row.get("name") or "").strip()
                    if isinstance(row, Mapping)
                    else (row.strip() if isinstance(row, str) else "")
                )
                if len(name) >= 2:
                    unchanged_item_names.add(name)
    if not unchanged_item_names:
        return []

    acted_unchanged_names = {
        name
        for name in unchanged_item_names
        if not combined_actions_folded or _name_matches_text(name, combined_actions_folded)
    }
    if not acted_unchanged_names:
        return []

    kept = []
    dropped_items = []
    for entry in confirmed:
        text = str(entry or "")
        folded = text.casefold()
        if any(_name_matches_text(name, folded) for name in acted_unchanged_names):
            dropped_items.append(text)
        else:
            kept.append(entry)
    if dropped_items:
        data["confirmed"] = kept
        logger.warning(
            "Suppressed unbacked inventory CONFIRMED items on zero-effect turn: game=%s round=%d count=%d",
            instance.game_key,
            progression_state.round_value(instance),
            len(dropped_items),
        )
    return dropped_items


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
