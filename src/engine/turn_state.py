"""Turn-state / action-queue helpers for :class:`GameInstance`.

本模块处理：

- ready / waiting 投影与多人协调状态（``multiplayer_status`` 等 query）；
- 行动队列细节（追加 / 替换 / 骰值附着）；
- 回合 readiness 查询与推进判断；
- **持锁的**回合状态 mutation detail（``*_locked``）。

边界：

- 本模块**不获取任何锁**。所有 ``*_locked`` 函数的前置条件是调用方已经持有
  ``GameInstance`` 的 ``_lock``（及所需 authority gate）；锁仍由 GameInstance
  的 public / authority 方法持有。
- Human gate 语义不变：``human_actions_ready()`` 只回答"真人一侧是否交齐"，
  它不是"AI 是否可以生成行动"；AI 的最终 fill gate 属于
  ``src/commands/ai_player.py``。
- 不 runtime import ``src.engine.game_instance``（仅 ``TYPE_CHECKING`` 类型引用），
  依赖方向保持 ``game_instance → turn_state``。
"""

from __future__ import annotations

from src.engine.modules import game_config

import logging
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from src.engine.contracts import ActionRecord
from src.engine.action_gate import (
    AI_SEAT_COMMIT_POLICY,
    GateRequest,
    SOURCE_AI_SEAT,
    StructuredIntentRequirement,
    evaluate,
)
from src.engine import module_hooks, progression
from src.engine.game_state import GameState
from src.engine.modules import progression_state, room_access
from src.engine.player_control import (
    ai_controlled_players,
    away_control_policy,
    get_control,
    unclaimed_players,
)
from src.engine.round_failure_state import clear_last_round_failure
from src.engine.round_snapshots import snapshot_players

if TYPE_CHECKING:
    from src.engine.game_instance import GameInstance

logger = logging.getLogger("trpg")


# ---------- readiness / 协调状态 query ----------------------


def all_alive_ready(instance: GameInstance) -> bool:
    """多人模式下，所有负责本轮的存活席位都提交行动后才自动推进。

    有真人时只等待真人；纯 AI 桌则等待已被 AI 补行动或安全回退标记为
    ready 的 AI 席位。未认领席位永远不会被当成已准备。
    """
    active = instance.active_human_players
    if active:
        return active.issubset(instance.ready_players)
    active_ai = {
        uid for uid in ai_controlled_players(instance)
        if uid in instance.active_alive_players
    }
    return bool(active_ai) and active_ai.issubset(instance.ready_players)


def human_actions_ready(instance: GameInstance) -> bool:
    """真人一侧是否已经交齐，可以轮到服务器 AI 补行动。

    这是 AI 托管席位补行动的唯一闸门（``src/commands/ai_player.py``）：AI
    只在真人行动齐了之后出手，绝不与尚未提交的真人并行。没有真人席位、
    还没有人提交、或真人行动仍在等掷骰时都是 ``False``——"AI 不该现在行动"
    与"这一轮不能推进"是两件事，因此 ``should_advance()`` 的语义保持不变。
    """
    if instance.has_pending_dice():
        return False
    active = instance.active_human_players
    if not active:
        return False
    return active.issubset(instance.ready_players)


def multiplayer_status(instance: GameInstance) -> dict:
    """返回多人协调所需的轻量状态。

    ready / waiting 只统计真人席位（``active_human_players``），因此 AI
    托管与未认领的席位不会出现在 ``waiting_players`` 里、也不会阻塞推进；
    它们分别在 ``ai_players`` / ``unclaimed_players`` 中列出，说明"还差谁"
    之外的那部分席位由谁负责。``active_count`` 仍是"在场存活"席位总数。
    """
    alive = instance.alive_players
    active = instance.active_alive_players
    human_active = instance.active_human_players
    ready = human_active.intersection(instance.ready_players)
    waiting = human_active.difference(instance.ready_players)
    away = alive.intersection(instance.away_players)
    ai_hosted = ai_controlled_players(instance)
    unclaimed = unclaimed_players(instance)

    def player_label(uid: str) -> str:
        return instance.players.get(uid, {}).get("character_name") or uid

    return {
        "state": instance.state.value,
        "round_number": progression_state.round_value(instance),
        "solo_mode": game_config.solo_mode(instance),
        "player_count": len(instance.players),
        "max_players": room_access.max_players(instance),
        "ready_count": len(ready),
        "alive_count": len(alive),
        "active_count": len(active),
        "away_count": len(away),
        "ready_players": [
            {"user_id": uid, "character_name": player_label(uid)}
            for uid in sorted(ready)
        ],
        "waiting_players": [
            {"user_id": uid, "character_name": player_label(uid)}
            for uid in sorted(waiting)
        ],
        "away_players": [
            {"user_id": uid, "character_name": player_label(uid)}
            for uid in sorted(away)
        ],
        "ai_players": [
            {"user_id": uid, "character_name": player_label(uid)}
            for uid in ai_hosted
        ],
        "unclaimed_players": [
            {"user_id": uid, "character_name": player_label(uid)}
            for uid in unclaimed
        ],
        "ai_count": len(ai_hosted),
        "unclaimed_count": len(unclaimed),
        "can_accept_actions": instance.can_accept_actions(),
        "can_advance": instance.can_accept_actions() and bool(instance.action_queue),
        "action_count": len(instance.action_queue),
        "submitted_actions": [
            {
                "user_id": a.get("user_id", ""),
                "character_name": player_label(a.get("user_id", "")),
                "text": a.get("text", ""),
                "revision_count": int(a.get("revision_count", 1) or 1),
                "dice_pending": bool(a.get("dice_pending")),
                "dice_system": str(a.get("dice_system", "") or ""),
                "dice_roll_source": str(a.get("dice_roll_source", "") or ""),
                **({"check_request": a.get("check_request")} if a.get("check_request") else {}),
            }
            for a in instance.action_queue
            if a.get("user_id") in instance.players
        ],
        "pending_action_count": len(instance.pending_actions),
        "gm_uid": instance.gm_uid,
        "player_access_open": room_access.player_access_open(instance),
        "away_control_policy": away_control_policy(instance),
    }


def should_advance(instance: GameInstance) -> bool:
    """任一满足即推进：所有存活玩家已就绪，或单人模式下任一玩家已行动。

    scene 推进（GAL P7）固定单人语义：任一行动即推进，不依赖 solo_mode
    配置——防止未来非 solo 局误装 scene 模式时挂死在多人就绪屏障上。
    """
    if instance.has_pending_dice():
        return False
    if progression_state.mode(instance) == progression_state.SCENE:
        return bool(instance.action_queue)
    if game_config.solo_mode(instance) and instance.action_queue:
        return True
    return instance.all_alive_ready()


def has_action_from_source(
    instance: GameInstance, user_id: str, round_number: int, source: str,
) -> bool:
    """这一轮该席位是否已有一条来自 ``source`` 的行动（持锁与只读都安全）。"""
    return any(
        str(action.get("user_id") or "") == user_id
        and isinstance(action.get("metadata"), Mapping)
        and str(action["metadata"].get("source") or "") == source
        and int(action["metadata"].get("generated_for_round", -1) or -1) == round_number
        for action in instance.action_queue
    )


def ai_player_action_stale_reason(
    instance: GameInstance,
    user_id: str,
    *,
    expected_run_id: str,
    expected_round_number: int,
    expected_control_revision: int,
) -> str:
    """Why an in-flight hosted-seat result must be discarded, else ``""``.

    Owned by the aggregate so there is exactly one definition of "this result
    still belongs to the seat it was produced for"; callers must invoke it
    inside the same boundary as the write it guards.
    """
    from src.engine.action_gate import AI_SEAT_STALE_POLICY, GateRequest, SOURCE_AI_SEAT, evaluate

    return evaluate(
        instance,
        GateRequest(
            actor_uid=user_id,
            source=SOURCE_AI_SEAT,
            expected_run_id=expected_run_id,
            expected_round_number=expected_round_number,
            expected_control_revision=expected_control_revision,
        ),
        AI_SEAT_STALE_POLICY,
    )


def commit_ai_player_action_locked(
    instance: GameInstance,
    user_id: str,
    action_text: str,
    *,
    source: str,
    expected_run_id: str,
    expected_round_number: int,
    expected_control_revision: int,
    action_metadata: dict | None = None,
    requires_structured_intent: StructuredIntentRequirement = False,
    admission_check: Callable[[], str] | None = None,
    evaluate_fn: Callable[..., str] = evaluate,
    policy: Any = AI_SEAT_COMMIT_POLICY,
) -> str:
    """Re-confirm a hosted seat and commit its action while ``instance._lock`` is held.

    The aggregate remains the lock/authority owner and the public facade keeps
    the injectable ``GameInstance`` seams used by existing callers and tests.

    The LLM call deliberately happens *outside* every lock; the danger is that
    the world moves between "the model answered" and "we write the answer".
    So the re-confirmation and the write are one boundary: every identity the
    caller captured (run, round, seat, control mode, control revision, phase)
    is re-checked, then that the **human gate is still open** and that this
    round has no action from ``source`` yet, and only then the action lands.

    The human gate matters on its own: a hosted seat only ever acts *after*
    the humans are done. If somebody claims another seat (or a player returns
    from away) while this result was in flight, the table suddenly has an
    active human who has not submitted yet, and an action written now would
    break "AI acts after the humans" — so it is discarded instead.

    Returns ``""`` on commit, otherwise the reason the result was dropped
    (``run_changed`` / ``round_changed`` / ``seat_removed`` /
    ``control_changed`` / ``phase_changed`` / ``human_gate_changed`` /
    ``duplicate`` / ``STRUCTURED_INTENT_REQUIRED`` / ``action_rejected``).
    Callers must treat a non-empty result as "write nothing".
    """
    stale = instance.ai_player_action_stale_reason(
        user_id,
        expected_run_id=expected_run_id,
        expected_round_number=expected_round_number,
        expected_control_revision=expected_control_revision,
    )
    if stale:
        return stale
    if admission_check is not None:
        code = admission_check()
        if code:
            return code
    code = evaluate_fn(
        instance,
        GateRequest(
            actor_uid=user_id,
            source=SOURCE_AI_SEAT,
            expected_run_id=expected_run_id,
            expected_round_number=expected_round_number,
            expected_control_revision=expected_control_revision,
            action_source=source,
            requires_structured_intent=requires_structured_intent,
        ),
        policy,
    )
    if code:
        return code
    from src.engine.modules import session_stats

    progression.require_writable(instance)
    session_stats.require_writable(instance)
    added = instance._add_action_locked(
        user_id,
        action_text,
        source=source,
        action_metadata=action_metadata,
        defer_out_of_phase=False,
    )
    return "" if added else "action_rejected"


def has_pending_dice(instance: GameInstance, user_id: str | None = None) -> bool:
    return any(
        action.get("dice_pending")
        and (user_id is None or action.get("user_id") == user_id)
        for action in instance.action_queue
    )


def pending_dice_actions(
    instance: GameInstance, user_id: str | None = None,
) -> list[dict]:
    return [
        action for action in instance.action_queue
        if action.get("dice_pending")
        and (user_id is None or action.get("user_id") == user_id)
    ]


# ---------- 持锁 mutation detail（调用方已持锁）--------------


def add_action_locked(
    instance: GameInstance,
    user_id: str,
    action_text: str,
    *,
    selected_attribute: str = "",
    selected_skill: str = "",
    target_text: str = "",
    source: str = "",
    dice_pending: bool = False,
    dice_system: str = "",
    check_request: dict | None = None,
    count_revision: bool = True,
    action_metadata: dict | None = None,
    defer_out_of_phase: bool = True,
) -> bool:
    """``add_action`` 的持锁实现（调用方必须已持有写权限与 ``_lock``）。

    单独抽出来是为了让需要「先复核再写入」的调用方能在**同一个** boundary
    内完成两件事：自己在锁内复核，再调用这里追加，而不是写两层加锁。
    """
    from src.engine.modules import session_stats

    session_stats.require_writable(instance)
    module_hooks.run(module_hooks.SEAT_PREFLIGHT, instance)
    if user_id in instance.players:
        cs = instance.get_character_sheet(user_id)
        if cs.get("deceased"):
            return False  # 死亡玩家不能行动
        instance.away_players.discard(user_id)
        # 真人控制（或玩家暂离、AI 临时托管）的席位声明行动（入队或延后到下一轮）
        # 即视为已行动：之后只有 GM 能为它套用角色卡或删除它（见 seat_activity）。
        # 永久交给 AI / 未认领的席位不算，由模块按控制权判定。
        module_hooks.run(module_hooks.SEAT_ACTED, instance, user_id, module_hooks.SEAT_SOURCE_ACTION)
    action_entry: ActionRecord = {
        "action_id": f"act_{uuid.uuid4().hex[:12]}",
        "user_id": user_id, "text": action_text,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "selected_attribute": selected_attribute,
        "selected_skill": selected_skill,
        "target_text": target_text,
        "source": source,
    }
    if action_metadata:
        action_entry["metadata"] = dict(action_metadata)
    if dice_pending:
        action_entry["dice_pending"] = True
        action_entry["dice_system"] = dice_system or "d20"
    if check_request:
        action_entry["check_request"] = dict(check_request)
    if not instance.can_accept_actions():
        if not defer_out_of_phase:
            return False
        instance.pending_actions.append(action_entry)
        return False
    # 切换行动时替换同玩家的旧条目（solo 与多人一致）：
    # 避免 solo 模式反复追加堆积多条行动、触发 3 条上限，
    # 也让未掷骰的旧检定随替换作废，不再卡住掷骰。
    existing_index = next(
        (index for index, action in enumerate(instance.action_queue)
         if action.get("user_id") == user_id),
        None,
    )
    if existing_index is not None:
        existing = instance.action_queue[existing_index]
        old_roll = next(
            (line for line in str(existing.get("text", "")).splitlines()
             if line.startswith("(系统掷骰:") and line.endswith(")")),
            "",
        )
        if old_roll:
            clean_text = "\n".join(
                line for line in str(action_text).splitlines()
                if not (line.startswith("(系统掷骰:") and line.endswith(")"))
            ).rstrip()
            action_entry["text"] = f"{clean_text}\n{old_roll}"
            action_entry["dice_pending"] = False
            action_entry["dice_system"] = existing.get("dice_system", "")
            action_entry["dice_roll_source"] = existing.get("dice_roll_source", "")
            action_entry["dice_value"] = existing.get("dice_value")
            action_entry["dice_rolls"] = list(existing.get("dice_rolls") or [])
            action_entry["check_request"] = existing.get("check_request")
            # 规则运行时结算的检定与骰值同属本回合既成事实：玩家改行动文本
            # 不能让它丢失，否则重算会退回核心的 d20/d100 路径。
            if existing.get("check_result"):
                action_entry["check_result"] = existing.get("check_result")
        old_revision = int(existing.get("revision_count", 1) or 1)
        action_entry["revision_count"] = old_revision + 1 if count_revision else old_revision
        instance.action_queue[existing_index] = action_entry
    else:
        action_entry["revision_count"] = 1
        instance.action_queue.append(action_entry)
    instance.ready_players.add(user_id)
    session_stats.touch(instance)
    return True


def start_round_locked(instance: GameInstance) -> None:
    """``start_round`` 的持锁实现（调用方必须已持有 ``_lock``）。"""
    from src.engine.modules import checks, round_safety, session_stats

    session_stats.require_writable(instance)
    checks.require_writable(instance)
    round_safety.require_writable(instance)
    # GAL P7：scene 推进在冒险抵达结局（P4 冻结）后不再开启新推进；
    # narrative_round 跑团不受影响（冻结的冒险进度不拦跑团回合）。
    progression.ensure_advancement_allowed(instance)
    progression.open_next_round(instance)
    current = str(progression_state.round_value(instance))
    round_safety.keep_death_saves_for(instance, current)
    instance.state = GameState.ACTIVE_ACTION
    checks.invalidate_prepared(instance)
    checks.clear_player_roll(instance)
    round_safety.clear_snapshots(instance)
    instance.action_queue.clear()
    instance.ready_players.clear()
    if instance.pending_actions:
        instance.action_queue.extend(instance.pending_actions)
        instance.pending_actions.clear()
    session_stats.touch(instance)
    logger.info("Round %d 开始 - game_key=%s", progression_state.round_value(instance), instance.game_key)


def apply_action_roll_locked(
    instance: GameInstance,
    user_id: str,
    dice_system: str,
    value: int,
    *,
    rolls: list[int] | None = None,
    source: str = "player",
) -> bool:
    """``apply_action_roll`` 的持锁实现（调用方必须已持有写权限与 ``_lock``）。"""
    action = next(
        (
            item for item in instance.action_queue
            if item.get("user_id") == user_id and item.get("dice_pending")
        ),
        None,
    )
    if not action:
        return False
    from src.engine.modules import session_stats

    session_stats.require_writable(instance)
    clean_text = "\n".join(
        line for line in str(action.get("text", "")).splitlines()
        if not (line.startswith("(系统掷骰:") and line.endswith(")"))
    ).rstrip()
    system = dice_system or str(action.get("dice_system") or "d20")
    action["text"] = f"{clean_text}\n(系统掷骰: {system}={int(value)})"
    action["dice_pending"] = False
    action["dice_system"] = system
    action["dice_roll_source"] = source
    action["dice_value"] = int(value)
    action["dice_rolls"] = [int(item) for item in (rolls or [value])]
    instance.ready_players.add(user_id)
    session_stats.touch(instance)
    return True


def set_player_away_locked(instance: GameInstance, user_id: str, away: bool) -> bool:
    """``set_player_away`` 的持锁实现（调用方必须已持有 ``_lock``）。

    单独抽出来是为了让「暂离」和它可能触发的控制权转换能在**同一个**
    transaction 内完成：``_lock`` 不可重入，所以调用方不能在持锁时再调
    ``set_player_away``。
    """
    if user_id not in instance.players or not instance.is_alive(user_id):
        return False
    from src.engine.modules import session_stats

    session_stats.require_writable(instance)
    if away:
        instance.away_players.add(user_id)
        instance.ready_players.discard(user_id)
    else:
        instance.away_players.discard(user_id)
    session_stats.touch(instance)
    return True


def apply_away_transition_locked(
    instance: GameInstance,
    user_id: str,
    away: bool,
    *,
    policy: str,
    control_change_block_fn: Any,
    begin_away_hosting_fn: Any,
    end_away_hosting_fn: Any,
) -> str:
    """Apply presence and temporary control handover in one held-lock boundary."""
    handover = away and policy == "ai_takeover"
    if handover or not away:
        block = control_change_block_fn(instance)
        if block:
            return block
    if not instance._set_player_away_locked(user_id, away):
        return "UNKNOWN_PLAYER"
    if handover:
        begin_away_hosting_fn(instance, user_id)
    elif not away:
        # 只在席位确实是「临时托管」时归还；GM 永久交给 AI 的席位不会被抢回。
        end_away_hosting_fn(instance, user_id)
    return ""


def apply_player_control_change_locked(
    instance: GameInstance,
    user_id: str,
    mode: str,
    *,
    control_change_block_fn: Any,
    set_control_fn: Any,
    player_control_error_type: type[Exception],
) -> str:
    """Apply a GM control handover while the authority/state locks are held."""
    block = control_change_block_fn(instance)
    if block:
        return block
    if user_id not in instance.players:
        return "UNKNOWN_PLAYER"
    try:
        set_control_fn(instance, user_id, mode)
    except player_control_error_type:
        logger.warning(
            "拒绝托管切换: game_key=%s uid=%s mode=%s",
            instance.game_key, user_id, mode, exc_info=True,
        )
        return "CONTROL_REJECTED"
    return ""


def do_advance_locked(instance: GameInstance) -> bool:
    """在锁内执行推进（调用方需持锁）。"""
    if instance.state != GameState.ACTIVE_ACTION:
        return False
    from src.engine.modules import adventure_runtime_state, checks, round_safety, ruleset_runtime

    checks.require_writable(instance)
    round_safety.require_writable(instance)
    adventure_runtime_state.require_writable(instance)
    ruleset_runtime.require_writable(instance)
    for uid in instance.alive_players:
        instance.ready_players.add(uid)
    instance.state = GameState.ACTIVE_JUDGMENT
    clear_last_round_failure(instance)
    checks.invalidate_prepared(instance)
    checks.clear_player_roll(instance)
    round_safety.capture_players(instance, snapshot_players(instance))
    instance.capture_round_entity_snapshot()
    logger.info("进入判定阶段 - game_key=%s, actions=%d",
                instance.game_key, len(instance.action_queue))
    return True
