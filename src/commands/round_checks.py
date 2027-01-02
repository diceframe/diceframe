"""Check planning and settlement preparation for the round's judgment stage.

``RoundProcessor`` owns the round lifecycle; this module owns the first stage
of a judged round: the model plans the checks, stale plans are fenced against
the live instance, the plan's structured side effects settle (economy offers,
world legality, world time), and the server-side dice constraint block is
prepared for settlement.  The offline compatibility path stays the processor's
own ``prepare_round_checks`` and is reached through the context.

Every entry point takes an explicit :class:`CheckPreparationContext` rather
than the processor, so nothing here can reach back into round state it does
not own.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from src.commands.check_planner import plan_round_checks
from src.commands.round_actions import build_dice_constraint_block, collect_actions_text
from src.commands.round_failure import classify_round_failure
from src.engine import module_hooks, progression
from src.engine.economy import (
    economy_changes_are_resolutions_only,
    economy_fingerprint,
    has_pending_identical_purchase,
    queue_purchase_offer,
)
from src.engine.player_control import control_mode, human_controlled_players
from src.engine.checks import build_check_request
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import adventure_runtime_state, checks, game_config, progression_state, session_stats
from src.commands.state_recap import snapshot_public_player_state
from src.engine.state_mutation_legality import (
    allowed_narrative_player_uids,
    applied_player_mutation_uids,
)
from src.rulesets import resource_recovery
from src.commands.state_mutation_settlement import apply_planned_state_mutations
from src.engine.world_events import advance_game_time
from src.engine.world_legality import evaluate_world_requirements
from src.llm.client import LLMToolCallError
from src.rulesets.narrative_checks import resolve_planned_checks

logger = logging.getLogger("trpg")


class CheckPreparationError(RuntimeError):
    """Failure before check settlement; callers own the rollback of the turn."""

    def __init__(
        self,
        message: str,
        *,
        rolled_back: bool | None = None,
        rollback_failed: bool = False,
    ) -> None:
        super().__init__(message)
        # ``prepare_round_checks_ai`` raises this before it owns progression;
        # ``process_round`` fills these fields when it performs recovery for a
        # direct caller (luck timeout/CLI).
        self.rolled_back = rolled_back
        self.rollback_failed = rollback_failed


class CheckModelNotConfigured(CheckPreparationError):
    """独立检定模型已启用但无法构建客户端，检定规划无法进行。

    这是可恢复的配置错误而不是程序缺陷：调用方必须翻译成稳定的
    ``error_code``（``CHECK_MODEL_NOT_CONFIGURED``）与非 2xx 响应，并把对局
    状态完整退回（见回合服务的推进回滚），绝不让它冒泡成 500 或被当成
    成功回合。``error_code`` 是对外契约，不得随文案改动。
    """

    error_code = "CHECK_MODEL_NOT_CONFIGURED"


class InvalidCheckPlan(CheckPreparationError):
    """The configured check model did not produce a usable plan."""

    def __init__(self, message: str, *, details: list[str] | tuple[str, ...] = ()) -> None:
        super().__init__(message)
        # Safe, bounded diagnostics (check index / field / reason) for logs and
        # the owner's error response; never the prompt, raw model text, or plot.
        self.details = tuple(str(item) for item in details if str(item).strip())


class CheckModelCallFailed(CheckPreparationError):
    """A configured dedicated check model failed at the provider/relay boundary."""

    def __init__(
        self,
        message: str,
        *,
        failure_reason: str = "",
        status_codes: frozenset[int] = frozenset(),
        provider_name: str = "",
        model_name: str = "",
        upstream_error: str = "",
        timeout_seconds: float | None = None,
        error_type: str = "",
        http_status: int | None = None,
        rolled_back: bool | None = None,
        rollback_failed: bool = False,
    ) -> None:
        super().__init__(message, rolled_back=rolled_back, rollback_failed=rollback_failed)
        self.failure_reason = str(failure_reason or "").strip()
        self.status_codes = frozenset(status_codes)
        self.provider_name = str(provider_name or "").strip()
        self.model_name = str(model_name or "").strip()
        self.upstream_error = str(upstream_error or "").strip()
        self.timeout_seconds = timeout_seconds
        self.error_type = str(error_type or "").strip()
        self.http_status = int(http_status) if http_status else None


@dataclass(frozen=True, slots=True)
class CheckPreparationContext:
    """The processor state the check-preparation pipeline is allowed to touch.

    Built fresh on every call by ``RoundProcessor._check_context``.  The
    callables are the processor's own bound methods, so ruleset resolution,
    deferred-check admission and the offline compatibility fallback keep
    behaving exactly as before.
    """

    registry: Any
    llm_client: Any
    check_llm_client: Any | None
    check_model_enabled: bool
    _dice: Any
    _prompt: Any
    _load_world_template: Callable[[str, str], dict | None]
    _narrative_check_resolver: Callable[[GameInstance, Any], Any | None]
    _advance_adventure_world: Callable[[GameInstance], dict[str, Any]] | None
    _deferred_check_indexes: Callable[[GameInstance], set[int]]
    prepare_round_checks: Callable[[GameInstance], list[dict]]


async def prepare_round_checks_ai(
    ctx: CheckPreparationContext, instance: GameInstance, *, roll_token: str = "",
) -> list[dict]:
    """Stage runtime work away from live authority; retain the core path."""
    progression.require_writable(instance)
    session_stats.require_writable(instance)
    checks.require_writable(instance)
    if checks.round_checks_prepared(instance):
        return list(checks.last_checks(instance))
    if instance.state != GameState.ACTIVE_JUDGMENT:
        return []
    rule_ctx = ctx._prompt.load_rule_context(instance, ctx._load_world_template)
    pending = checks.player_roll(instance)
    if pending and (not roll_token or pending["token"] != roll_token):
        return []
    if roll_token and not pending:
        return []
    if pending or _solo_roller(instance) or ctx._narrative_check_resolver(instance, rule_ctx.rule) is not None:
        from src.commands.runtime_check_preparation import prepare_runtime_checks

        async def prepare(candidate: GameInstance) -> list[dict]:
            current = checks.player_roll(candidate)
            if current:
                if roll_token == current["token"]:
                    return await _settle_player_roll(ctx, candidate)
                return []
            if roll_token:
                return []
            return await _prepare_round_checks_ai(ctx, candidate, isolated_runtime=True)

        return await prepare_runtime_checks(instance, ctx.registry, prepare)
    return await _prepare_round_checks_ai(ctx, instance)


def _solo_roller(instance: GameInstance) -> str:
    # Count assigned human seats rather than people currently connected.
    owner = instance.gm_uid
    if not owner or not game_config.solo_mode(instance) or checks.player_roll_mode(instance) == "off":
        return ""
    return owner if human_controlled_players(instance) == [owner] else ""


def _player_roll_entries(instance: GameInstance, planned: list, *, runtime: bool) -> list[dict]:
    roller = _solo_roller(instance)
    if not roller:
        return []
    proxy = checks.player_roll_mode(instance) == "party"
    entries = []
    for action, request in planned:
        uid = str(request.get("actor_uid") or "")
        if action.get("dice_value") is not None or isinstance(action.get("check_result"), dict):
            continue
        if not uid or uid not in instance.players:
            continue
        if uid != roller and (not proxy or control_mode(instance, uid) != "ai"):
            continue
        entries.append({
            "id": request["check_id"],
            "actor_name": request.get("actor_name") or instance.players[uid].get("character_name") or uid,
            "label": request.get("label") or "",
            "dice": "" if runtime else request.get("dice_system", ""),
        })
    return entries


def _stage_player_roll(
    instance: GameInstance,
    planned: list,
    entries: list[dict],
    *,
    runtime: bool,
    deferred_indexes: set[int],
    pending_effects: dict[str, Any] | None = None,
) -> None:
    for action in instance.action_queue:
        action.pop("check_request", None)
    for action, request in planned:
        action["check_request"] = request
    checks.stage_player_roll(
        instance,
        entries,
        runtime=runtime,
        deferred_indexes=sorted(deferred_indexes),
        pending_effects=pending_effects,
    )


def _offline_checks(ctx: CheckPreparationContext, instance: GameInstance) -> list[dict]:
    # Preserve blockers from the planner even when it could not handle checks.
    recovered_unpriced = list(instance.round_unpriced_purchase_intents)
    if _solo_roller(instance):
        rule_ctx = ctx._prompt.load_rule_context(instance, ctx._load_world_template)
        deferred = ctx._deferred_check_indexes(instance)
        planned = []
        if rule_ctx.dice_system != "none":
            for index, action in enumerate(instance.action_queue):
                if index in deferred:
                    continue
                request = build_check_request(instance, action, rule_ctx.rule)
                if request:
                    if not request.get("check_id"):
                        request["check_id"] = uuid.uuid4().hex
                    planned.append((action, request))
        entries = _player_roll_entries(instance, planned, runtime=False)
        if entries:
            _stage_player_roll(instance, planned, entries, runtime=False, deferred_indexes=deferred)
            return []
    prepared = ctx.prepare_round_checks(instance)
    instance.round_unpriced_purchase_intents = recovered_unpriced
    return prepared


async def _resolve_requests(instance, planned, resolver):
    if resolver is not None and planned:
        # Only detached candidates may cross the worker-thread boundary.
        planned = await asyncio.to_thread(resolve_planned_checks, instance, resolver, planned)
    for action, request in planned:
        action["check_request"] = request


def _apply_planned_world_effects(
    ctx: CheckPreparationContext,
    instance: GameInstance,
    rule: Any,
    *,
    raw_state_mutations: list[Any],
    economy_offers: list[Any],
    unpriced_intents: list[Any],
    time_advance: Any,
) -> None:
    """Apply planner state mutations and logical world time advance after checks settle."""
    recovery_policy = resource_recovery.policy(rule)
    managed_recovery = (
        resource_recovery.managed_resources(rule)
        if recovery_policy is not None
        else frozenset()
    )
    pre_mutation_public_state = (
        snapshot_public_player_state(instance) if raw_state_mutations else None
    )
    runtime_getter = getattr(ctx._prompt, "runtime", None)
    try:
        bound_runtime = runtime_getter(instance) if callable(runtime_getter) else None
    except Exception:
        logger.warning("bound ruleset runtime resolution failed for state mutations", exc_info=True)
        bound_runtime = None
    mutation_receipts = apply_planned_state_mutations(
        instance,
        raw_state_mutations,
        economy_offers=economy_offers,
        unpriced_intents=unpriced_intents,
        allowed_player_uids=allowed_narrative_player_uids(instance),
        recovery_policy_active=recovery_policy is not None,
        managed_recovery_resources=managed_recovery,
        runtime=bound_runtime,
    )
    module_hooks.record(instance, module_hooks.STATE_MUTATIONS, mutation_receipts)
    module_hooks.record(
        instance,
        module_hooks.PRE_MUTATION_PUBLIC_STATE,
        pre_mutation_public_state if applied_player_mutation_uids(instance) else None,
    )
    # 逻辑世界时间：模型只报告本轮经过的时间，server 推进时钟并确定性
    # 结算到期事件（无后台 tick、无独立 scheduler）。
    if isinstance(time_advance, dict) and time_advance.get("minutes"):
        before_world = deepcopy(getattr(instance, "world_state", None))
        before_progress = deepcopy(adventure_runtime_state.progress(instance))
        # 时间推进也可能落在角色上（ruleset 的到期语义：谁该在途中醒来）。
        # 世界、Adventure 进度与角色 sheet 是同一笔内存事务，只回一半会留下
        # 一个「世界跑过六天、队友还停在倒下那一分钟」的状态。
        before_players = deepcopy(instance.players)
        steps: list[dict[str, Any]] = []
        try:
            advance_game_time(
                instance, int(time_advance["minutes"]),
                advance_adventure_world=ctx._advance_adventure_world,
                outcomes=steps,
            )
        except Exception as exc:
            # 一次推进就是一笔权威事务：失败时整段回滚，重试才会把同一笔
            # 结算恰好做一次，而不是只推进了半截。
            instance.world_state = before_world
            adventure_runtime_state.replace_progress(instance, before_progress)
            instance.replace_players(before_players)
            logger.warning("世界时间推进被拒绝: %s", exc)
        else:
            # 分片推进后 receipt 仍是平铺的一张表：调用方看到的顺序就是
            # 时钟走过的顺序。
            module_hooks.record(instance, module_hooks.WORLD_EVENTS, [
                {**item, "status": "applied"}
                for step in steps for item in step.get("applied") or []
            ] + [
                {**item, "status": "failed"}
                for step in steps for item in step.get("failed") or []
            ])
    # Gate 重估不只跟着时钟走：本回合的 state_mutations 与 server 侧
    # world_legality 写入的 fact 都可能满足 gate。已推进过时再调一次是幂等
    # no-op；没有时间推进（或推进失败已回滚）的回合靠这一次补齐。
    if ctx._advance_adventure_world is not None:
        before_sync_progress: dict[str, Any] = {}
        try:
            before_sync_progress = adventure_runtime_state.progress_snapshot(instance)
            ctx._advance_adventure_world(instance)
        except Exception as exc:
            if before_sync_progress:
                adventure_runtime_state.replace_progress(instance, before_sync_progress)
            logger.warning("冒险门禁重估失败: %s", exc)


async def _settle_player_roll(ctx: CheckPreparationContext, instance: GameInstance) -> list[dict]:
    pending = checks.player_roll(instance)
    rule_ctx = ctx._prompt.load_rule_context(instance, ctx._load_world_template)
    resolver = ctx._narrative_check_resolver(instance, rule_ctx.rule)
    if pending["runtime"] != (resolver is not None):
        raise CheckPreparationError("Narrative check runtime is unavailable")
    planned = [
        (action, action.pop("check_request"))
        for action in instance.action_queue
        if isinstance(action.get("check_request"), dict)
    ]
    await _resolve_requests(instance, planned, resolver)
    instance.round_unpriced_purchase_intents = list(pending["unpriced_purchase_intents"])
    build_dice_constraint_block(
        instance, collect_actions_text(instance), rule_ctx.rule, rule_ctx.dice_system,
        ctx._dice, planned_only=True, skip_action_indexes=set(pending["deferred_indexes"]),
        allow_legacy_roll_text=False,
    )
    for check in checks.last_checks(instance):
        check["player_roll_batch"] = True
    pending_effects = pending.get("pending_effects")
    if isinstance(pending_effects, dict):
        _apply_planned_world_effects(
            ctx,
            instance,
            rule_ctx.rule,
            raw_state_mutations=list(pending_effects.get("state_mutations") or []),
            economy_offers=list(pending_effects.get("economy_offers") or []),
            unpriced_intents=list(pending_effects.get("unpriced_purchase_intents") or []),
            time_advance=pending_effects.get("world_time_advance"),
        )
    return _complete_preparation(instance, rule_ctx.rule)


async def _prepare_round_checks_ai(
    ctx: CheckPreparationContext, instance: GameInstance, *, isolated_runtime: bool = False,
) -> list[dict]:
    """阶段 1：由 GM 模型统一规划检定，再由服务端一次性掷骰结算。"""
    progression.require_writable(instance)
    session_stats.require_writable(instance)
    checks.require_writable(instance)
    if checks.round_checks_prepared(instance):
        return list(checks.last_checks(instance))
    if instance.state != GameState.ACTIVE_JUDGMENT:
        return []
    if ctx.check_model_enabled and ctx.check_llm_client is None:
        raise CheckModelNotConfigured(
            "独立检定模型未配置，请在设置中选择有效服务商和模型，或关闭独立检定模型"
        )
    actions_text = collect_actions_text(instance)
    rule_ctx = ctx._prompt.load_rule_context(instance, ctx._load_world_template)
    # Fail closed on malformed resource_recovery declarations before any check
    # reset, planner call, or state mutation can occur.
    resource_recovery.policy(rule_ctx.rule)
    narrative_resolver = ctx._narrative_check_resolver(instance, rule_ctx.rule)
    instance.reset_round_checks()
    deferred_indexes = ctx._deferred_check_indexes(instance)
    expected_run_id = instance.run_id
    expected_economy_fingerprint = economy_fingerprint(instance)

    def planning_target_is_current() -> bool:
        # A detached runtime candidate is fenced as a whole on publication.
        if isolated_runtime:
            return True
        current = ctx.registry.get(instance.game_key)
        return (
            current is instance
            and instance.run_id == expected_run_id
            # 玩家确认既有提案不使规划过期；回滚/状态篡改仍会。
            and economy_changes_are_resolutions_only(
                expected_economy_fingerprint, economy_fingerprint(instance),
            )
        )

    try:
        plan_started = time.perf_counter()
        try:
            scene_view = (
                ctx._prompt.scene_objective_view(instance, viewer_is_gm=True)
                if ctx._prompt is not None and hasattr(ctx._prompt, "scene_objective_view")
                else None
            )
            projection = None
            turn_view_fn = getattr(ctx._prompt, "turn_context_view", None)
            if callable(turn_view_fn):
                turn_view = turn_view_fn(instance)
                if isinstance(turn_view, dict) and turn_view.get("recipe") == "structured":
                    candidate = turn_view.get("projection")
                    if isinstance(candidate, dict):
                        projection = candidate
            planned, metadata = await plan_round_checks(
                instance, rule_ctx.rule,
                ctx.check_llm_client if ctx.check_model_enabled else ctx.llm_client,
                narrative_checks=narrative_resolver is not None,
                scene_view=scene_view,
                projection=projection,
            )
        except Exception as exc:
            if isinstance(exc, LLMToolCallError) or not ctx.check_model_enabled or not instance.action_queue:
                raise
            # Handle decoding/normalization failures after the stale-run fence.
            # A dedicated planner must not silently settle the round offline.
            # P3：程序性 bug 不能只留异常类名——保留完整堆栈便于排障。
            logger.exception("检定规划器抛出未预期异常: %s", type(exc).__name__)
            planned, metadata = [], {"available": False, "errors": [type(exc).__name__]}
        if not planning_target_is_current():
            logger.info(
                "丢弃过期检定规划: game=%s run=%s",
                instance.game_key,
                expected_run_id,
            )
            instance.reset_round_checks()
            return []
        if ctx.check_model_enabled and instance.action_queue and not metadata.get("available"):
            detail_errors = [
                str(item)[:240]
                for item in (metadata.get("error_details") or metadata.get("errors") or [])
                if str(item).strip()
            ][:8]
            logger.warning(
                "独立检定方案不可用: game=%s round=%d errors=%s",
                instance.game_key,
                progression_state.round_value(instance),
                detail_errors,
            )
            # P3：被拒方案也是已计费调用——先入账再中止，实例侧用量不漏记。
            rejected_tokens = int(metadata.get("total_tokens", 0) or 0)
            if rejected_tokens > 0:
                instance.record_llm_usage(rejected_tokens, calls=1)
            raise InvalidCheckPlan(
                "独立检定模型未返回有效检定方案，请重试或检查模型配置",
                details=detail_errors,
            )
        logger.info(
            "检定规划: 完成 (round=%d, 耗时=%dms)",
            progression_state.round_value(instance),
            int((time.perf_counter() - plan_started) * 1000),
        )
        # AI 报价落库必须在过时检查之后：创建提案会推进 revision，
        # 提前创建会让 planning_target_is_current() 误判规划过期。
        for offer in metadata.get("economy_offers") or []:
            try:
                if has_pending_identical_purchase(
                    instance, str(offer["payer_uid"]), str(offer["target"]),
                ):
                    logger.info(
                        "同商品购买已待确认，跳过重复 AI 报价: payer=%s target=%s round=%d",
                        offer["payer_uid"], offer["target"], progression_state.round_value(instance),
                    )
                    continue
                quantity = max(1, min(8, int(offer.get("quantity", 1) or 1)))
                queue_purchase_offer(
                    instance,
                    payer_uid=str(offer["payer_uid"]),
                    amount=int(offer["amount"]),
                    items=[str(offer["target"])] * quantity,
                    reason=str(offer.get("note") or ""),
                    source="table_offer",
                    initial_due=(
                        int(offer["initial_due"])
                        if offer.get("initial_due") is not None else None
                    ),
                    remaining_due=(
                        int(offer["remaining_due"])
                        if offer.get("remaining_due") is not None else None
                    ),
                    quote_evidence=str(offer.get("evidence") or ""),
                    ambiguous_target=bool(offer.get("ambiguous_target")),
                    source_ref=(
                        f"ai:{instance.run_id}:{progression_state.round_value(instance)}:"
                        f"{offer['payer_uid']}:{offer['target']}:{quantity}:"
                        f"{offer.get('amount_scope') or 'total'}:{offer['amount']}:"
                        f"{offer.get('max_total') if offer.get('max_total') is not None else ''}:"
                        f"{offer.get('initial_due') if offer.get('initial_due') is not None else ''}:"
                        f"{offer.get('evidence') or ''}"
                    ),
                )
            except Exception:
                logger.warning(
                    "AI 报价提案创建失败，已跳过: %s", offer, exc_info=True,
                )
        # 无价购买意图留在实例回合内存中：结算阶段拦截同轮模型授予
        # （从不持久化、不产生金额；叙事后价格复检已按 ADR 0002 修订移除）。
        instance.round_unpriced_purchase_intents = list(
            metadata.get("unpriced_purchase_intents") or [],
        )
        if not metadata.get("available"):
            logger.warning("模型工具不可用，进入离线检定兼容路径: %s", instance.game_key)
            return _offline_checks(ctx, instance)
        deferred_actions = {
            id(instance.action_queue[index]) for index in deferred_indexes
        }
        planned = [
            (action, request) for action, request in planned
            if id(action) not in deferred_actions
        ]
        if narrative_resolver is not None and not isolated_runtime:
            raise RuntimeError("runtime checks require isolated preparation")
        entries = _player_roll_entries(instance, planned, runtime=narrative_resolver is not None)
        if not entries:
            await _resolve_requests(instance, planned, narrative_resolver)
            # Roll planned checks BEFORE applying planner state_mutations so
            # damage-basis validation sees this round's real server check verdicts.
            build_dice_constraint_block(
                instance,
                actions_text,
                rule_ctx.rule,
                rule_ctx.dice_system,
                ctx._dice,
                planned_only=True,
                skip_action_indexes=deferred_indexes,
            )
        if not metadata.get("skipped"):
            instance.record_llm_usage(
                int(metadata.get("total_tokens", 0) or 0),
                calls=max(1, int(metadata.get("calls", 1) or 1)),
            )
        errors = metadata.get("errors") or []
        if errors:
            logger.warning("部分 AI 检定参数被拒绝: %s", "; ".join(str(item) for item in errors))
        module_hooks.record(
            instance, module_hooks.OVERREACH, list(metadata.get("overreach") or []),
        )
        # 世界合法性：模型只提议结构化地点，server 对照权威世界真相后才阻断或
        # 落库合法移动；空世界/未知地点一律不阻断（旧游戏行为不变）。
        world_result = evaluate_world_requirements(
            instance, metadata.get("world_requirements") or [],
        )
        module_hooks.record(
            instance, module_hooks.WORLD_LEGALITY, list(world_result.get("notes") or []),
        )
        raw_state_mutations = metadata.get("state_mutations") or []
        time_advance = metadata.get("world_time_advance")
        if entries:
            # Solo player-roll mode: defer state_mutations and world_time_advance
            # until the player settles dice in ``_settle_player_roll`` so damage
            # basis checks see real verdicts and items/clock do not mutate early.
            pending_effects = {
                "state_mutations": deepcopy(raw_state_mutations),
                "economy_offers": deepcopy(metadata.get("economy_offers") or []),
                "unpriced_purchase_intents": deepcopy(
                    metadata.get("unpriced_purchase_intents") or [],
                ),
                "world_time_advance": deepcopy(time_advance) if isinstance(time_advance, dict) else None,
            }
            _stage_player_roll(
                instance,
                planned,
                entries,
                runtime=narrative_resolver is not None,
                deferred_indexes=deferred_indexes,
                pending_effects=pending_effects,
            )
            return []
        _apply_planned_world_effects(
            ctx,
            instance,
            rule_ctx.rule,
            raw_state_mutations=list(raw_state_mutations),
            economy_offers=list(metadata.get("economy_offers") or []),
            unpriced_intents=list(metadata.get("unpriced_purchase_intents") or []),
            time_advance=time_advance,
        )
    except CheckPreparationError:
        raise
    except LLMToolCallError as exc:
        if ctx.check_model_enabled:
            # A configured dedicated model is an explicit user choice.  If
            # every provider/tool call fails, falling back to the shared
            # offline planner would make that choice appear to work while
            # silently changing the check-model contract.
            logger.warning(
                "独立检定模型调用失败，不进入离线兼容路径: game=%s",
                instance.game_key,
                exc_info=True,
            )
            raise CheckModelCallFailed(
                str(exc) or "dedicated check model call failed",
                failure_reason=classify_round_failure(exc),
                status_codes=exc.status_codes,
                provider_name=getattr(exc, "provider_name", ""),
                model_name=getattr(exc, "model_name", ""),
                upstream_error=getattr(exc, "upstream_error", ""),
                timeout_seconds=getattr(exc, "timeout_seconds", None),
                error_type=getattr(exc, "error_type", ""),
                http_status=getattr(exc, "http_status", None),
            ) from exc
        logger.exception("AI 检定规划失败，进入离线检定兼容路径: %s", instance.game_key)
        if not planning_target_is_current():
            instance.reset_round_checks()
            return []
        return _offline_checks(ctx, instance)
    except Exception:
        logger.exception("AI 检定规划失败，进入离线检定兼容路径: %s", instance.game_key)
        if not planning_target_is_current():
            instance.reset_round_checks()
            return []
        return _offline_checks(ctx, instance)
    return _complete_preparation(instance, rule_ctx.rule)


def _complete_preparation(instance: GameInstance, rule: Any) -> list[dict]:
    for check in checks.last_checks(instance):
        uid = check.get("actor_uid")
        if uid and uid in instance.players:
            check["actor_control"] = control_mode(instance, uid)
        if not check.get("check_id"):
            check["check_id"] = uuid.uuid4().hex
        if check.get("luck_spend_available"):
            check["luck_decision"] = "pending"
    from src.engine import check_decisions

    check_decisions.prepare(instance, rule)
    instance.complete_round_check_preparation()
    return list(checks.last_checks(instance))
