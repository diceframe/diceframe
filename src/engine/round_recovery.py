"""Round recovery / judgment bookkeeping helpers for :class:`GameInstance`.

本模块负责：

- 历史回滚 detail（``rollback_last_round_locked``）；
- 判定失败恢复 detail（``abort_round_processing_locked``）；
- 判定日志构造（``finish_judgment_locked``）；
- swipe 记账（``finish_judgment_with_swipe_locked`` / ``switch_swipe``）。

边界：

- 它**不是** Aggregate，也不拥有锁；所有 ``*_locked`` 函数的前置条件是调用方
  已经持有 ``GameInstance`` 的 ``_lock``。锁与 authority 仍由 GameInstance 持有。
- 历史回滚（rollback_last_round）与判定失败 abort（abort_round_processing）是
  **两个不同 contract**：前者撤销一个已提交的历史回合，后者只把当前判定阶段
  退回行动阶段。本模块保持它们分开，不合成"大一统 reset"。
- 不 runtime import ``src.engine.game_instance``（仅 ``TYPE_CHECKING`` 类型引用），
  依赖方向保持 ``game_instance → round_recovery``。
- 与 economy 的复用沿用既有 lazy import 位置，不引入新的 import-time 依赖。
"""

from __future__ import annotations

from collections.abc import Mapping
import copy
import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from src.engine import module_hooks, progression
from src.engine.contracts import RoundLogEntry
from src.engine.game_state import GameState
from src.engine.modules import progression_state, resource_recovery, skill_growth
from src.engine.round_failure_state import clear_last_round_failure
from src.engine.round_snapshots import (
    changed_npc_ids, narrative_snapshot_supported, restore_narrative_state, restore_players,
    restore_round_npcs,
    rewind_narrative_preflight, snapshot_players,
)
from src.engine.world_state import ensure_world_state

if TYPE_CHECKING:
    from src.engine.game_instance import GameInstance

logger = logging.getLogger("trpg")


# ---------- 历史回滚（已提交回合）---------------------------


class MissingProgressionSnapshot(ValueError):
    """An old round lacks the pre-reward state needed to replay it."""


def rollback_last_round_locked(instance: GameInstance) -> int | None:
    """``rollback_last_round`` 的持锁实现（调用方必须已持有 ``_lock``）。

    迁移自基线 ``main`` 的 ``rollback_last_round`` 函数体；撤销/恢复的执行顺序
    （经济逆结算 → 玩家恢复 → 战斗扩展恢复 → 实体/世界/叙事恢复 → 清理回合状态）
    是回滚契约的一部分，不得随意调整。
    """
    if not instance.log:
        return None
    from src.engine.modules import adventure_runtime_state, checks, round_safety, session_stats

    session_stats.require_writable(instance)
    checks.require_writable(instance)
    round_safety.require_writable(instance)
    adventure_runtime_state.require_writable(instance)
    last = instance.log[-1]
    snapshot = last.get("round_start_snapshot") or last.get("pre_state_snapshot", {})
    if last.get("actions") and isinstance(snapshot, dict):
        for uid, prior in snapshot.items():
            if uid not in instance.players or not isinstance(prior, Mapping) or "xp" in prior:
                continue
            sheet = instance.get_character_sheet(uid)
            if not sheet.get("ruleset_character") and (
                sheet.get("xp") or (sheet.get("level") or 1) != 1
            ):
                raise MissingProgressionSnapshot()
    # Refuse before history or snapshots can be changed: an entry whose narrative
    # before-image this runtime cannot restore must not be half-rewound.
    rewind_narrative_preflight(instance, last)
    target = int(last.get('round', progression_state.round_value(instance)) or progression_state.round_value(instance))
    skill_growth.rewind_preflight(instance, target)
    resource_recovery.rewind_preflight(instance, target)
    instance.log.pop()
    from src.engine.economy import reconcile_rollback_snapshot, reverse_round_economy

    rolled_back_round = int(last.get("round", progression_state.round_value(instance)) or progression_state.round_value(instance))
    module_hooks.run(module_hooks.ROUND_REWIND_BEGIN, instance, rolled_back_round)
    reverse_round_economy(instance, rolled_back_round)
    if isinstance(snapshot, dict) and snapshot:
        restore_players(instance, reconcile_rollback_snapshot(instance, snapshot, rolled_back_round))
    restore_round_npcs(instance, last)
    # Module state the entry carries (e.g. combat-extension source fields for
    # players and NPCs) is restored after players/NPCs so it is not overwritten.
    module_hooks.run(
        module_hooks.ROUND_REWIND_RESTORE, instance, last, rolled_back_round,
        module_hooks.REWIND_SOURCE_ROLLBACK,
    )
    # 世界真相同样是"这一轮结算出来的东西"：回滚到第 N 轮时，第 N 轮及
    # 之后写入的 world ops 必须一起撤销，否则世界会记住一个被丢弃的分支。
    if isinstance(last.get("pre_world_state"), dict) and last["pre_world_state"]:
        instance.world_state = ensure_world_state(last["pre_world_state"])
    # FIX-07 §10 步骤 23：Adventure 进度与世界真相由同一次权威事务写入
    # （FIX-04 §6.7），整轮回滚必须一起撤销，否则会出现"世界退回去了、进度还
    # 留在被丢弃的分支上"的半回滚。
    if isinstance(last.get("pre_adventure_progress"), dict):
        adventure_runtime_state.replace_progress(instance, copy.deepcopy(last["pre_adventure_progress"]))
    # 叙事记忆（已确认事项 / 场景 / 摘要 / 剧情追踪 / 谜题）同样是"这一轮结算出来的
    # 东西"：留在被丢弃的分支上，模型下一轮就会把旧分支当成既定事实。早于叙事快照的
    # 条目没有 before-image，保持现状（GM 侧会收到提示）。
    restore_narrative_state(instance, last.get("pre_narrative_state"))
    progression.rewind_after_rollback(instance, rolled_back_round)
    instance.action_queue.clear()
    instance.pending_actions.clear()
    instance.ready_players.clear()
    # ``reverse_round_economy`` restores still-valid proposals whose
    # settlement happened in the rolled-back round.  Do not clear the
    # compatibility projection after that restoration.
    instance.reset_round_checks()
    # Explicit rollback starts a fresh attempt for that round; do not
    # let a discarded outcome affect the replay or a later round.
    round_safety.discard_round(instance)
    instance.state = GameState.ACTIVE_ACTION
    clear_last_round_failure(instance)
    session_stats.touch(instance)
    from src.engine.turn_control import rotate_timeline_id
    rotate_timeline_id(instance)
    return progression_state.round_value(instance)


# ---------- 判定失败恢复（未提交回合）-----------------------


def abort_round_processing_locked(instance: GameInstance) -> bool:
    """``abort_round_processing`` 的持锁实现（调用方必须已持有 ``_lock``）。

    迁移自基线 ``main`` 的 ``abort_round_processing`` 函数体；仅 ``ACTIVE_JUDGMENT``
    可 abort，恢复顺序（玩家 → 战斗扩展 → 旧版实体）与基线逐句一致。
    """
    if instance.state != GameState.ACTIVE_JUDGMENT:
        return False
    from src.engine.modules import (
        adventure_runtime_state, checks, round_safety, ruleset_runtime, session_stats,
    )

    session_stats.require_writable(instance)
    checks.require_writable(instance)
    round_safety.require_writable(instance)
    adventure_runtime_state.require_writable(instance)
    ruleset_runtime.require_writable(instance)
    restored = False
    if round_safety.round_start_snapshot(instance):
        restore_players(instance, round_safety.round_start_snapshot(instance))
        restored = True
    if module_hooks.run_any(module_hooks.ROUND_ABORT, instance):
        restored = True
    # 旧版战斗路径直接改写的实体（npcs/world_state/adventure 进度）。
    entities_restored = instance.restore_round_entity_snapshot()
    restored = restored or entities_restored
    if restored:
        instance._drop_stale_combat_caches(all_targets=entities_restored)
    for check_id in list(instance._luck_timers):
        instance._cancel_luck_timer(check_id)
    instance.reset_round_checks()
    round_safety.discard_round(instance)
    instance.state = GameState.ACTIVE_ACTION
    session_stats.touch(instance)
    return True


# ---------- 判定完成记账 -----------------------------------


def finish_judgment_locked(
    instance: GameInstance,
    gm_response: str,
    pre_state_snapshot: dict | None = None,
    state_changes: list[str] | None = None,
    pre_combat_extension_snapshot: dict[str, Any] | None = None,
    story: dict[str, Any] | None = None,
    adventure_completion_candidate: Any = None,
    pre_state_npcs: dict[str, Any] | None = None,
) -> None:
    """构造并写入本轮判定 log entry（``finish_judgment`` 的持锁部分）。

    GameInstance wrapper 先校验推进与经济模块，再在同一段状态锁内依次
    调用本函数和 ``start_round_locked``，使日志提交与下一轮开启不可交错。
    """
    from src.engine.modules import adventure_runtime_state, checks, round_safety, session_stats

    session_stats.require_writable(instance)
    checks.require_writable(instance)
    round_safety.require_writable(instance)
    adventure_runtime_state.require_writable(instance)
    entry: RoundLogEntry = {
        "round": progression_state.round_value(instance),
        "actions": list(instance.action_queue),
        "gm_response": gm_response,
        "state_changes": list(state_changes or []),
        "check_results": [dict(item) for item in checks.last_checks(instance)],
        "round_start_snapshot": (
            copy.deepcopy(round_safety.round_start_snapshot(instance))
            if round_safety.round_start_snapshot(instance) else snapshot_players(instance)
        ),
        "swipes": [],
        "current_swipe": 0,
        "pre_state_snapshot": pre_state_snapshot if pre_state_snapshot is not None else snapshot_players(instance),
        # 判定入口的世界真相：整轮回滚 / swipe 分支切换时一起撤销本轮
        # 写入的 world ops（与玩家、战斗扩展快照同一语义）。
        "pre_world_state": copy.deepcopy(
            round_safety.round_entity_snapshot(instance).get("world_state", instance.world_state)
        ),
        # FIX-07 §10 步骤 23：Adventure 进度与世界真相同属"本轮结算出来的东西"，
        # 回滚必须一起撤销（否则世界退回去了、进度还留在被丢弃的分支上）。
        "pre_adventure_progress": copy.deepcopy(
            round_safety.round_entity_snapshot(instance).get(
                "adventure_progress", adventure_runtime_state.progress(instance),
            )
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    # The pre-narration snapshot already includes these effects. Retain only
    # reconciliation fields, never free-form planner text or private reasoning.
    fields = ("kind", "player", "item", "status", "quantity", "healed_hp",
              "resource", "delta", "after", "code")
    receipts = [
        {key: row[key] for key in fields if key in row}
        for row in (module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or [])
        if isinstance(row, Mapping) and (
            row.get("kind") in ("inventory_consume", "inventory_add")
            or (row.get("kind") == "resource_delta" and row.get("resource") == "hp")
        )
    ]
    if receipts:
        # Record only touched counters, not an additional character snapshot.
        baseline = module_hooks.read_value(instance, module_hooks.PRE_MUTATION_PUBLIC_STATE) or {}
        for receipt in receipts:
            actor = baseline.get(receipt.get("player"))
            if not actor or receipt.get("status") != "applied":
                continue
            if receipt.get("item"):
                receipt["qty_before"] = actor["inventory"].get(receipt["item"], 0)
            if receipt.get("healed_hp") or receipt.get("resource") == "hp":
                receipt["hp_before"] = actor.get("hp")
        entry["planner_item_receipts"] = receipts
    entity_snapshot = round_safety.round_entity_snapshot(instance)
    pre_npcs_source = entity_snapshot.get("npcs")
    entry["pre_npcs"] = copy.deepcopy(
        pre_npcs_source if isinstance(pre_npcs_source, dict) else instance.npcs
    )
    entry["pre_state_npcs"] = copy.deepcopy(
        pre_state_npcs if isinstance(pre_state_npcs, dict) else entry["pre_npcs"]
    )
    entry["changed_npc_ids"] = sorted(
        changed_npc_ids(entry["pre_npcs"], entry["pre_state_npcs"])
        | changed_npc_ids(entry["pre_state_npcs"], instance.npcs)
    )
    # 叙事侧 before-image 与世界真相同一条线：判定入口拍、随条目走、回滚 / swipe 还原。
    narrative_state = entity_snapshot.get("narrative_state")
    if narrative_snapshot_supported(narrative_state):
        entry["pre_narrative_state"] = copy.deepcopy(narrative_state)
    if story is not None:
        entry["story"] = copy.deepcopy(story)
    # Preserve this round's unpriced purchase barriers on the immutable log entry
    # so rewriting (swipe) the round enforces the same anti-free-delivery guard
    # even after reload or later rounds clear live round memory.
    unpriced_intents = []
    for item in (getattr(instance, "round_unpriced_purchase_intents", None) or ()):
        if not isinstance(item, dict):
            continue
        payer_uid = str(item.get("payer_uid") or "").strip()
        target = str(item.get("target") or "").strip()
        ambiguous = item.get("ambiguous_target") is True
        if not payer_uid or (not target and not ambiguous):
            continue
        record: dict[str, Any] = {"payer_uid": payer_uid, "target": target}
        if ambiguous:
            record["ambiguous_target"] = True
        unpriced_intents.append(record)
    if unpriced_intents:
        entry["unpriced_purchase_intents"] = unpriced_intents
    # Module fields (e.g. combat-extension snapshots, pending combat summaries
    # merged into state_changes) are added before the entry is committed.
    module_hooks.run(module_hooks.ROUND_COMMIT, instance, entry, pre_combat_extension_snapshot)
    instance.log.append(entry)
    adventure_runtime_state.record_completion_suggestion(
        instance, adventure_completion_candidate,
    )
    clear_last_round_failure(instance)
    session_stats.record_llm_usage(instance, 0, calls=1)
    session_stats.touch(instance)


def canonical_gm_response(entry: Mapping[str, Any]) -> str:
    """Return the committed (state-owning) narration text for a log entry.

    ``switch_swipe`` switches ``current_swipe`` and ``gm_response`` as a
    reading preview without rolling back game state. Summarizers, planners,
    quote verifiers, and prompt history must read ``active_swipe`` (or the
    latest generated swipe on legacy saves) so previewing an older draft cannot
    leak discarded outcomes into canonical memory or authority checks.
    """
    swipes = entry.get("swipes")
    if isinstance(swipes, list) and swipes:
        active = entry.get("active_swipe")
        if isinstance(active, int) and not isinstance(active, bool) and 0 <= active < len(swipes):
            return str(swipes[active] or "")
        return str(swipes[-1] or "")
    return str(entry.get("gm_response") or "")


def finish_judgment_with_swipe_locked(
    instance: GameInstance,
    gm_response: str,
    original_round: int,
    state_changes: list[str] | None = None,
    story: dict[str, Any] | None = None,
    adventure_completion_candidate: Any = None,
) -> None:
    """为已有轮次添加 swipe 的持锁 detail（不推进回合）。"""
    from src.engine.modules import adventure_runtime_state, session_stats

    session_stats.require_writable(instance)
    for entry in instance.log:
        if entry.get("round") == original_round:
            swipes = entry.setdefault("swipes", [])
            if not swipes:
                swipes.append(entry.get("gm_response", ""))
            # Keep every story beside the exact text revision it describes.
            if story is not None or "story" in entry or "swipe_stories" in entry:
                stories = entry.setdefault("swipe_stories", [])
                while len(stories) < len(swipes):
                    stories.append(copy.deepcopy(entry.get("story")) if not stories else None)
                stories.append(copy.deepcopy(story))
            swipes.append(gm_response)
            entry["current_swipe"] = len(swipes) - 1
            entry["active_swipe"] = len(swipes) - 1
            entry["gm_response"] = gm_response
            if story is None:
                entry.pop("story", None)
            else:
                entry["story"] = copy.deepcopy(story)
            if state_changes is not None:
                entry["state_changes"] = list(state_changes)
            adventure_runtime_state.clear_completion_suggestions_for_round(
                instance, original_round,
            )
            adventure_runtime_state.record_completion_suggestion(
                instance, adventure_completion_candidate,
            )
            break
    clear_last_round_failure(instance)
    session_stats.record_llm_usage(instance, 0, calls=1)
    session_stats.touch(instance)


def switch_swipe(instance: GameInstance, round_num: int, swipe_idx: int) -> bool:
    """切换指定轮次的 swipe 展示。

    与基线一致：该方法当前**不持有** ``_lock``，本函数是纯 detail 迁移，
    不顺手改变它的并发语义。
    """
    from src.engine.modules import adventure_runtime_state, session_stats

    for entry in instance.log:
        if entry.get("round") == round_num:
            swipes = entry.get("swipes", [])
            if not swipes or swipe_idx < 0 or swipe_idx >= len(swipes):
                return False
            if "active_swipe" not in entry:
                # Historically, only the latest appended swipe held committed state.
                entry["active_swipe"] = len(swipes) - 1
            entry["current_swipe"] = swipe_idx
            entry["gm_response"] = swipes[swipe_idx]
            adventure_runtime_state.clear_completion_suggestions_for_round(
                instance, round_num,
            )
            stories = entry.get("swipe_stories")
            if isinstance(stories, list) and swipe_idx < len(stories) and isinstance(stories[swipe_idx], dict):
                entry["story"] = copy.deepcopy(stories[swipe_idx])
            else:
                entry.pop("story", None)
            panel_history = entry.get("swipe_scene_panels")
            if isinstance(panel_history, list) and swipe_idx < len(panel_history):
                entry["scene_panels"] = copy.deepcopy(panel_history[swipe_idx])
            prompt_history = entry.get("swipe_scene_image_prompts")
            if isinstance(prompt_history, list) and swipe_idx < len(prompt_history):
                entry["scene_image_prompt"] = str(prompt_history[swipe_idx] or "")
            if isinstance(getattr(instance, "modules", None), dict):
                session_stats.touch(instance)
            logger.info("Swipe 切换: round=%d → %d/%d", round_num, swipe_idx, len(swipes))
            return True
    return False
