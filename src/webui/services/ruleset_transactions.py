"""Unified staged transaction coordinator for authoritative ruleset gameplay.

All ruleset planning (regular intents, sequential action plans, automatic turn
ladders, and remote runtime RPCs) runs exclusively against an isolated
``StagedGameTransaction.staged`` aggregate with live locks released. Live state
is mutated only during the atomic authority/state-fenced commit phase, and any
save failure (including ``asyncio.CancelledError``) rolls back the entire
published domain state (including cross-owner slots and ``seat_activity``).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from copy import deepcopy
from dataclasses import dataclass
import logging
from typing import Any
import weakref

from src.engine import module_hooks
from src.engine.dice_commit import intent_rng, is_batch_recorded, stamp_dice_provenance
from src.engine.dice_identity import strip_entropy
from src.engine.modules import session_stats
from src.engine.staged_transaction import (
    StagedGameTransaction,
    fork_domain_state,
    snapshot_domain_projection,
)
from src.localization.messages import t
from src.rulesets.contracts import SequentialActionRuntime
from src.rulesets.apply_result import classify_apply_result
from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter
from src.rulesets.sequential_actions import execute_sequential_plan
from src.engine.world_events import advance_game_time

logger = logging.getLogger("trpg")

# Per-instance planning serialization lock kept out of GameInstance fields so
# concurrent intent submissions observe sequential state versions without
# holding instance._lock or instance._authority_lock during remote RPC I/O.
# Keyed by object id + weakref (GameInstance is an unhashable dataclass).
# Lock order: plan_lock -> _authority_lock -> _lock.
_PLAN_LOCKS: dict[int, tuple[weakref.ref[Any], asyncio.Lock]] = {}


def _cleanup_plan_lock(key: int, lock: asyncio.Lock) -> None:
    entry = _PLAN_LOCKS.get(key)
    if entry is not None and entry[1] is lock:
        _PLAN_LOCKS.pop(key, None)


def _plan_lock_for(instance: Any) -> asyncio.Lock | None:
    key = id(instance)
    entry = _PLAN_LOCKS.get(key)
    if entry is not None and entry[0]() is instance:
        return entry[1]
    lock = asyncio.Lock()
    try:
        ref = weakref.ref(
            instance,
            lambda _ref, k=key, owned=lock: _cleanup_plan_lock(k, owned),
        )
    except TypeError:
        return None
    _PLAN_LOCKS[key] = (ref, lock)
    return lock


def plan_lock_for(instance: Any) -> asyncio.Lock | None:
    """Per-instance planning lock shared with post-commit mechanics hooks."""

    return _plan_lock_for(instance)


def _error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_code": code, "code": code, "error": message}


def _normalize_rejection(
    raw: Any, *, default_code: str, default_message: str,
) -> dict[str, Any]:
    if isinstance(raw, dict):
        code = str(raw.get("code") or raw.get("error_code") or default_code)
        message = str(raw.get("error") or default_message)
        return {
            **deepcopy(raw),
            "ok": False,
            "code": code,
            "error_code": code,
            "error": message,
        }
    return _error(default_code, default_message)


@dataclass(frozen=True)
class IntentTransactionOutcome:
    ok: bool
    committed: bool
    applied: bool
    replayed: bool
    intent: dict[str, Any]
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    memory_batches: tuple[dict[str, Any], ...] = ()
    combat_was_active: bool = False
    post_snapshot: Any = None


@dataclass(frozen=True)
class AutomaticResumeOutcome:
    ok: bool
    resumed: bool
    automatic_batches: tuple[dict[str, Any], ...] = ()
    automatic_results: tuple[dict[str, Any], ...] = ()
    error: dict[str, Any] | None = None
    reason: str = ""
    post_snapshot: Any = None


@dataclass(frozen=True)
class _PlannedIntent:
    """Internal stage-2 result; never an interface payload on its own.

    Planning used to expose a plain dict with a bare ``"error"`` key.  That
    shape is indistinguishable from an HTTP error body, so the interface
    ratchets counted every internal branch as an undeclared interface error.
    A dataclass keeps the plan contract explicit without manufacturing those
    response payloads.
    """

    kind: str
    intent: dict[str, Any]
    error: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    applied: bool = False
    replayed: bool = False
    memory_batches: tuple[dict[str, Any], ...] = ()


async def execute_intent_transaction(
    instance: Any,
    runtime: Any,
    raw_intent: dict[str, Any],
    *,
    effective_requester: str,
    requester_is_gm: bool,
    preflight: Callable[[], Awaitable[dict[str, Any] | None]],
    bind_grid_start: Callable[[Any, Any, dict[str, Any]], dict[str, Any] | None],
    project_public_batch: Callable[[Any, Any, dict[str, Any], dict[str, Any]], None],
    automatic_segment: Callable[[Any, Any, Any], tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    save_instance: Callable[[Any], Awaitable[None]],
    rng_factory: Callable[[], Any],
    is_combat_active: Callable[[Any], bool],
    advance_adventure_world: Callable[[Any], Any] | None = None,
    prepare_decision: Callable[[Any, dict[str, Any]], dict[str, Any] | None] | None = None,
) -> IntentTransactionOutcome:
    """Plan a structured or sequential intent on an isolated clone and commit atomically."""

    plan_lock = _plan_lock_for(instance)
    async with AsyncExitStack() as stack:
        if plan_lock is not None:
            await stack.enter_async_context(plan_lock)

        # Stage 1: brief locked preflight & full domain snapshot.
        async with instance._lock:
            preflight_error = await preflight()
            if preflight_error:
                return IntentTransactionOutcome(
                    ok=False, committed=False, applied=False, replayed=False,
                    intent=raw_intent, error=preflight_error,
                )
            combat_was_active = is_combat_active(instance)
            transaction = StagedGameTransaction(instance)

        staged = transaction.staged

        # Stage 2: unlocked isolated planning (never touches live instance).
        def _plan_on_staged() -> _PlannedIntent:
            prepared = runtime.prepare_intent_submission(
                deepcopy(raw_intent), effective_requester, requester_is_gm, staged,
            )
            if not isinstance(prepared, dict):
                return _PlannedIntent(
                    "error", raw_intent,
                    error=_error(
                        "INVALID_INTENT_SHAPE",
                        "runtime returned invalid prepared intent",
                    ),
                )
            board_error = bind_grid_start(runtime, staged, prepared)
            if board_error:
                return _PlannedIntent("error", prepared, error=board_error)

            is_sequential = str(prepared.get("type") or "") == "sequential_action"
            marks_seat = (
                not requester_is_gm
                and effective_requester in staged.players
                and not module_hooks.seat_has_acted(staged, effective_requester)
            )
            # 玩家这一次行动的熵。自动阶梯另起一个服务端源（见下面两处
            # ``automatic_segment(..., rng_factory())``）：共用一条流会让玩家的熵
            # 漂到敌人的骰上，而那正是"我一掷，哥布林就暴击"的来路。
            player_rng, provenance = intent_rng(staged, prepared, rng_factory)
            rng = player_rng
            # The RNG has consumed the client entropy; the ruleset validates
            # the intent's own shape and closed-set validators reject the
            # transport-only fields, so strip them before resolution.
            prepared = strip_entropy(prepared)

            if is_sequential:
                if not isinstance(runtime, SequentialActionRuntime):
                    return _PlannedIntent(
                        "error", prepared,
                        error=_error(
                            "SEQUENTIAL_ACTION_UNAVAILABLE",
                            "the current ruleset runtime does not provide sequential action authority",
                        ),
                    )
                sequential = execute_sequential_plan(
                    staged, runtime, prepared, effective_requester, requester_is_gm, rng,
                    provenance=provenance,
                )
                if not isinstance(sequential, dict) or not sequential.get("ok"):
                    return _PlannedIntent(
                        "error", prepared,
                        error=_normalize_rejection(
                            sequential,
                            default_code="SEQUENTIAL_PLAN_REJECTED",
                            default_message="the ruleset runtime rejected the sequential action plan",
                        ),
                    )
                is_replayed = bool(sequential.get("replayed", False))
                batches = [
                    item for item in (sequential.get("resolved_event_batches") or [])
                    if isinstance(item, dict)
                ]
                if is_replayed:
                    return _PlannedIntent(
                        "replayed", prepared,
                        result={
                            **sequential,
                            "applied": False,
                            "replayed": True,
                            "automatic_event_batches": [],
                            "automatic_results": [],
                        },
                    )
                is_applied = bool(sequential.get("applied", bool(batches)))
                if not is_applied:
                    return _PlannedIntent(
                        "noop", prepared,
                        result={
                            **sequential,
                            "applied": False,
                            "replayed": False,
                            "automatic_event_batches": [],
                            "automatic_results": [],
                        },
                    )
                applied_marker = {"ok": True, "applied": True}
                for seq_batch in batches:
                    project_public_batch(runtime, staged, seq_batch, applied_marker)
                if marks_seat:
                    module_hooks.run(
                        module_hooks.SEAT_ACTED, staged, effective_requester,
                        module_hooks.SEAT_SOURCE_INTENT,
                    )
                automatic_batches, automatic_results = automatic_segment(runtime, staged, rng_factory())
                session_stats.touch(staged)
                return _PlannedIntent(
                    "commit", prepared,
                    result={
                        **sequential,
                        "automatic_event_batches": automatic_batches,
                        "automatic_results": automatic_results,
                    },
                    applied=True,
                    memory_batches=tuple([*batches, *automatic_batches]),
                )

            if prepare_decision is not None and not is_sequential:
                # Optional domain decision gate runs on the isolated stage
                # before mechanics resolution.  A replayed settlement never
                # resolves or applies mechanics again; a refusal aborts the
                # stage (discarding any staged session/idempotency holds).
                decision_step = prepare_decision(staged, prepared)
                if isinstance(decision_step, dict) and decision_step:
                    if decision_step.get("replayed"):
                        step_result = dict(decision_step.get("result") or {})
                        if decision_step.get("receipt_ref") is not None:
                            step_result.setdefault(
                                "receipt_ref", decision_step.get("receipt_ref"),
                            )
                        return _PlannedIntent(
                            "replayed", prepared,
                            result={
                                **step_result,
                                "applied": False,
                                "replayed": True,
                                "automatic_event_batches": [],
                                "automatic_results": [],
                            },
                        )
                    if decision_step.get("handled") and not decision_step.get("ok", False):
                        return _PlannedIntent(
                            "error", prepared,
                            error=_normalize_rejection(
                                decision_step,
                                default_code="INTENT_REJECTED",
                                default_message="decision submission refused",
                            ),
                        )

            resolved = runtime.resolve_intent(staged, prepared, rng)
            if not isinstance(resolved, dict) or not resolved.get("ok"):
                return _PlannedIntent(
                    "error", prepared,
                    error=_normalize_rejection(
                        resolved,
                        default_code="INTENT_REJECTED",
                        default_message="intent was rejected",
                    ),
                )
            batch = resolved.get("event_batch")
            if not isinstance(batch, dict):
                return _PlannedIntent(
                    "error", prepared,
                    error=_error(
                        "INVALID_EVENT_BATCH",
                        t("webui.services.ruleset_gameplay.runtime_no_event_batch"),
                    ),
                )
            # apply 会把事件抄进 ledger：来源必须在这之前写上。
            # 判据是**账本**，不是 ``resolved["replayed"]``：远程 runtime 命中收据后
            # 只回子进程算出的原始批次，那个批次没有 ``replayed`` 键，也没有来源。
            # 据此重盖章会让内容摘要与账本不符，一次正常重试变成 ``INTENT_REJECTED``。
            if not is_batch_recorded(staged, batch):
                stamp_dice_provenance(batch, provenance, instance=staged)
            before_apply = snapshot_domain_projection(staged)
            applied = runtime.apply_event_batch(staged, batch)
            outcome = classify_apply_result(
                applied, state_changed=snapshot_domain_projection(staged) != before_apply,
            )
            if outcome == "rejected":
                return _PlannedIntent(
                    "error", prepared,
                    error=_normalize_rejection(
                        applied,
                        default_code="INTENT_REJECTED",
                        default_message="event batch was rejected",
                    ),
                )
            if outcome == "noop":
                return _PlannedIntent(
                    "noop", prepared,
                    result={
                        **applied,
                        "applied": False,
                        "replayed": False,
                        "pending_decision": deepcopy(resolved.get("pending_decision")),
                        "automatic_event_batches": [],
                        "automatic_results": [],
                        "resolved_event_batches": [],
                    },
                )

            if outcome == "replayed":
                return _PlannedIntent(
                    "replayed", prepared,
                    result={
                        **applied,
                        "applied": False,
                        "replayed": True,
                        "pending_decision": deepcopy(resolved.get("pending_decision")),
                        "automatic_event_batches": [],
                        "automatic_results": [],
                        "resolved_event_batches": [batch],
                    },
                )

            time_fields: dict[str, int] = {}
            minutes = 0
            if "time_cost_seconds" in resolved:
                seconds = resolved.get("time_cost_seconds")
                cost = (
                    int(seconds)
                    if isinstance(seconds, int) and not isinstance(seconds, bool) and seconds > 0
                    else 0
                )
                # Below a full minute the world clock does not move; longer
                # actions round up to whole minutes.
                minutes = (cost + 59) // 60 if cost >= 60 else 0
                if minutes:
                    advance_game_time(
                        staged, minutes,
                        advance_adventure_world=advance_adventure_world,
                    )
                time_fields = {
                    "time_cost_seconds": cost,
                    "time_advanced_minutes": minutes,
                }
            # Field casts settle before the clock moves; a cast that crosses a
            # deadline must sweep again after the advance.  Out-of-combat
            # exploration casts now settle through the same field engine and
            # keep their own audit context, so both contexts count.  The
            # ruleset exposes one opaque runtime method so this service never
            # imports a concrete ruleset or names one of its event types.
            expiry_batches: list[dict[str, Any]] = []
            field_action = any(
                str(event.get("context") or "") in {"field", "exploration"}
                for event in batch.get("events") or [] if isinstance(event, dict)
            )
            sweep = getattr(runtime, "expire_world_clock", None)
            if minutes and field_action and callable(sweep):
                expiry = sweep(staged)
                if isinstance(expiry, dict) and expiry.get("ok"):
                    applied_expiry = expiry.get("applied_result") or applied
                    for expiry_batch in expiry.get("event_batches") or []:
                        if isinstance(expiry_batch, dict):
                            project_public_batch(
                                runtime, staged, expiry_batch, applied_expiry,
                            )
                            expiry_batches.append(expiry_batch)

            project_public_batch(runtime, staged, batch, applied)
            if marks_seat:
                # A player-side intent applied for its own seat: the seat has
                # acted, so card adoption / deletion become GM-only for it.
                module_hooks.run(
                    module_hooks.SEAT_ACTED, staged, effective_requester,
                    module_hooks.SEAT_SOURCE_INTENT,
                )
            automatic_batches, automatic_results = automatic_segment(runtime, staged, rng_factory())
            session_stats.touch(staged)
            resolved_batches = [
                item for item in (resolved.get("resolved_event_batches") or [batch])
                if isinstance(item, dict)
            ]
            return _PlannedIntent(
                "commit", prepared,
                result={
                    **applied,
                    "replayed": bool(
                        resolved.get("replayed", False) or applied.get("replayed", False)
                    ),
                    "pending_decision": deepcopy(resolved.get("pending_decision")),
                    "automatic_event_batches": automatic_batches,
                    "automatic_results": automatic_results,
                    "resolved_event_batches": [batch, *expiry_batches, *automatic_batches],
                    "world_expiry_batches": expiry_batches,
                    **time_fields,
                },
                applied=True,
                memory_batches=tuple([
                    *resolved_batches, *expiry_batches, *automatic_batches,
                ]),
            )

        try:
            if isinstance(runtime, RemoteRulesetRuntimeAdapter):
                plan = await asyncio.to_thread(_plan_on_staged)
            else:
                plan = _plan_on_staged()
        except (ValueError, KeyError, TypeError) as exc:
            return IntentTransactionOutcome(
                ok=False, committed=False, applied=False, replayed=False,
                intent=raw_intent, error=_error("INTENT_REJECTED", str(exc)),
            )

        if plan.kind == "error":
            return IntentTransactionOutcome(
                ok=False, committed=False, applied=False, replayed=False,
                intent=plan.intent, error=plan.error,
            )
        if plan.kind in {"noop", "replayed"}:
            return IntentTransactionOutcome(
                ok=True,
                committed=False,
                applied=False,
                replayed=(plan.kind == "replayed"),
                intent=plan.intent,
                result=plan.result,
                combat_was_active=combat_was_active,
                post_snapshot=transaction.before,
            )

        # Stage 3: atomic authority/state-fenced publish + durable save with BaseException rollback.
        # Gameplay writes are never administrative: the run lifecycle gate must
        # reject ENDED/frozen saves instead of bypassing run_writable().
        async with instance.authoritative_write() as entered:
            if not entered:
                if not instance.run_writable():
                    return IntentTransactionOutcome(
                        ok=False, committed=False, applied=False, replayed=False,
                        intent=plan.intent,
                        error=_error("run_not_writable", t("webui.services.ruleset_gameplay.run_not_writable")),
                    )
                return IntentTransactionOutcome(
                    ok=False, committed=False, applied=False, replayed=False,
                    intent=plan.intent,
                    error=_error("REWRITE_IN_PROGRESS", t("webui.services.ruleset_transactions.rewrite_in_progress")),
                )
            async with instance._lock:
                if instance.run_id != transaction.before.run_id:
                    return IntentTransactionOutcome(
                        ok=False, committed=False, applied=False, replayed=False,
                        intent=plan.intent,
                        error=_error("STALE_RUN", t("webui.services.ruleset_gameplay.game_replaced_refresh")),
                    )
                preflight_error = await preflight()
                if preflight_error:
                    return IntentTransactionOutcome(
                        ok=False, committed=False, applied=False, replayed=False,
                        intent=plan.intent, error=preflight_error,
                    )
                if not transaction.matches(instance):
                    return IntentTransactionOutcome(
                        ok=False, committed=False, applied=False, replayed=False,
                        intent=plan.intent,
                        error=_error("GAME_CHANGED", t("webui.services.ruleset_gameplay.game_replaced_refresh")),
                    )
                try:
                    transaction.publish(instance, verified=True)
                    await save_instance(instance)
                except BaseException as exc:
                    transaction.rollback(instance)
                    if isinstance(exc, (ValueError, KeyError, TypeError)):
                        return IntentTransactionOutcome(
                            ok=False, committed=False, applied=False, replayed=False,
                            intent=plan.intent,
                            error=_error("INTENT_REJECTED", str(exc)),
                        )
                    raise
                post_snapshot = (
                    fork_domain_state(instance)
                    if isinstance(runtime, RemoteRulesetRuntimeAdapter)
                    else None
                )

        return IntentTransactionOutcome(
            ok=True,
            committed=True,
            applied=bool(plan.applied),
            replayed=bool(plan.replayed),
            intent=plan.intent,
            result=plan.result,
            memory_batches=plan.memory_batches,
            combat_was_active=combat_was_active,
            post_snapshot=post_snapshot,
        )


async def _charge_failed_mechanics_call(
    instance: Any,
    round_index: int,
    exc: Exception,
) -> None:
    """Charge the host-side round budget of a failed mechanics call.

    The failed call rolls back its staged transaction, so without this a pack
    could burn the full per-call fuel and return an invalid effect forever.
    Only the cross-contribution round counters are touched in the live
    instance's in-memory slot (persisted by the next successful save); no game
    state, action record or pack state is written and no extra disk write
    happens on failure.
    """

    fuel = getattr(exc, "mechanics_fuel_used", None)
    elapsed = getattr(exc, "mechanics_elapsed_ms", None)
    if not isinstance(fuel, int) or isinstance(fuel, bool):
        return
    if not isinstance(elapsed, int) or isinstance(elapsed, bool):
        return
    from src.plugin_host.mechanics.budget import charge_failed_usage

    try:
        async with instance._lock:
            charge_failed_usage(
                instance, int(round_index), fuel=fuel, elapsed_ms=elapsed,
            )
    except Exception:
        logger.debug("failed mechanics call budget charge skipped", exc_info=True)


async def execute_mechanics_action_transaction(
    instance: Any,
    runtime: Any,
    intent: dict[str, Any],
    *,
    effective_requester: str,
    requester_is_gm: bool,
    preflight: Callable[[], Awaitable[dict[str, Any] | None]],
    save_instance: Callable[[Any], Awaitable[None]],
    mechanics: Any,
    binding: Any,
    is_combat_active: Callable[[Any], bool] | None = None,
) -> IntentTransactionOutcome:
    """Run one ``mechanics.action`` intent through the staged/atomic protocol (L3c).

    Mirrors :func:`execute_intent_transaction`: planning happens on the
    isolated staged aggregate, and only a fenced, saved commit reaches the live
    instance.  The guest, its idempotency record, pack state and effects are
    all planned inside that one transaction; any rejection leaves live state
    untouched.
    """

    from src.plugin_host.mechanics.diagnostics import MechanicsRuntimeError

    plan_lock = _plan_lock_for(instance)
    async with AsyncExitStack() as stack:
        if plan_lock is not None:
            await stack.enter_async_context(plan_lock)

        async with instance._lock:
            preflight_error = await preflight()
            if preflight_error:
                return IntentTransactionOutcome(
                    ok=False, committed=False, applied=False, replayed=False,
                    intent=intent, error=preflight_error,
                )
            combat_was_active = bool(is_combat_active(instance)) if is_combat_active else False
            transaction = StagedGameTransaction(instance)

        staged = transaction.staged

        async def _plan_on_staged() -> _PlannedIntent:
            admission = binding.admit_action(
                staged, requester_id=effective_requester, requester_is_gm=requester_is_gm,
            )
            if admission.error_code:
                return _PlannedIntent(
                    "error",
                    intent,
                    error=_error(
                        admission.error_code,
                        admission.error_detail or admission.error_code,
                    ),
                )
            actor_ref = admission.actor_ref
            resolved_round, resolved_turn = binding.combat_indices(staged)

            def _resolve_action() -> Any:
                resolver_factory = getattr(binding, "entity_resolver", None)
                entity_resolver = (
                    resolver_factory(
                        staged, actor_ref=actor_ref, viewer_is_gm=requester_is_gm,
                    )
                    if callable(resolver_factory)
                    else None
                )
                return mechanics.resolve_action(
                    staged,
                    intent=intent,
                    actor_ref=actor_ref,
                    matrix=binding.matrix(),
                    target_resolver=binding.target_resolver(
                        staged, actor_ref=actor_ref, viewer_is_gm=requester_is_gm,
                    ),
                    effect_applier=binding.effect_applier(),
                    viewer_is_gm=requester_is_gm,
                    locale=str(getattr(staged, "language", "") or "en"),
                    round_index=int(resolved_round),
                    turn_index=int(resolved_turn),
                    entity_resolver=entity_resolver,
                    staged_transaction=transaction,
                )

            try:
                # Guest execution can take up to its per-call wall clock on
                # every hook; keep it off the asyncio event-loop thread.
                outcome = await asyncio.to_thread(_resolve_action)
            except MechanicsRuntimeError as exc:
                await _charge_failed_mechanics_call(instance, resolved_round, exc)
                return _PlannedIntent(
                    "error",
                    intent,
                    error=_error(exc.code, exc.detail or exc.code),
                )
            result = {
                "ok": True,
                "action_id": str(intent.get("action_id") or ""),
                "mechanics": {
                    "plugin_id": outcome.plugin_id,
                    "contribution_id": outcome.contribution_id,
                    "pack_ns": outcome.pack_ns,
                    "state_digest": outcome.state_digest,
                    "effects": [deepcopy(dict(effect)) for effect in outcome.effects],
                    # Raw resolve views are untrusted guest output: L4 only
                    # projects validated views through /views, so the submit
                    # response never echoes the unvalidated structure.
                    "view": None,
                    "replayed": bool(outcome.replayed),
                },
            }
            if outcome.replayed or not transaction.has_changes():
                return _PlannedIntent("replayed", intent, result=result, replayed=True)
            if not requester_is_gm and effective_requester in staged.players:
                if not module_hooks.seat_has_acted(staged, effective_requester):
                    module_hooks.run(
                        module_hooks.SEAT_ACTED, staged, effective_requester,
                        module_hooks.SEAT_SOURCE_INTENT,
                    )
            session_stats.touch(staged)
            return _PlannedIntent("commit", intent, result=result, applied=True)

        plan = await _plan_on_staged()

        if plan.kind == "error":
            return IntentTransactionOutcome(
                ok=False, committed=False, applied=False, replayed=False,
                intent=intent, error=plan.error,
            )
        if plan.kind == "replayed":
            return IntentTransactionOutcome(
                ok=True, committed=False, applied=False, replayed=True,
                intent=intent, result=plan.result,
                combat_was_active=combat_was_active,
                post_snapshot=transaction.before,
            )

        async with instance.authoritative_write() as entered:
            if not entered:
                if not instance.run_writable():
                    return IntentTransactionOutcome(
                        ok=False, committed=False, applied=False, replayed=False,
                        intent=intent,
                        error=_error(
                            "run_not_writable",
                            t("webui.services.ruleset_gameplay.run_not_writable"),
                        ),
                    )
                return IntentTransactionOutcome(
                    ok=False, committed=False, applied=False, replayed=False,
                    intent=intent,
                    error=_error(
                        "REWRITE_IN_PROGRESS",
                        t("webui.services.ruleset_transactions.rewrite_in_progress"),
                    ),
                )
            async with instance._lock:
                if instance.run_id != transaction.before.run_id:
                    return IntentTransactionOutcome(
                        ok=False, committed=False, applied=False, replayed=False,
                        intent=intent,
                        error=_error(
                            "STALE_RUN",
                            t("webui.services.ruleset_gameplay.game_replaced_refresh"),
                        ),
                    )
                preflight_error = await preflight()
                if preflight_error:
                    return IntentTransactionOutcome(
                        ok=False, committed=False, applied=False, replayed=False,
                        intent=intent, error=preflight_error,
                    )
                if not transaction.matches(instance):
                    return IntentTransactionOutcome(
                        ok=False, committed=False, applied=False, replayed=False,
                        intent=intent,
                        error=_error(
                            "GAME_CHANGED",
                            t("webui.services.ruleset_gameplay.game_replaced_refresh"),
                        ),
                    )
                try:
                    transaction.publish(instance, verified=True)
                    await save_instance(instance)
                except BaseException as exc:
                    transaction.rollback(instance)
                    if isinstance(exc, (ValueError, KeyError, TypeError)):
                        return IntentTransactionOutcome(
                            ok=False, committed=False, applied=False, replayed=False,
                            intent=intent,
                            error=_error("INTENT_REJECTED", str(exc)),
                        )
                    raise

        return IntentTransactionOutcome(
            ok=True,
            committed=True,
            applied=bool(plan.applied),
            replayed=False,
            intent=intent,
            result=plan.result,
            combat_was_active=combat_was_active,
        )


async def execute_automatic_resume_transaction(
    instance: Any,
    runtime: Any,
    *,
    game_key: str,
    seat_uid: str,
    expected_actor_id: str,
    preflight: Callable[[], Awaitable[dict[str, Any] | None]],
    automatic_segment: Callable[[Any, Any, Any], tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    save_instance: Callable[[Any], Awaitable[None]],
    rng_factory: Callable[[], Any],
) -> AutomaticResumeOutcome:
    """Plan and atomically commit a non-hosted automatic combat turn ladder.

    Planning is serialized per instance through the same plan lock as the
    hosted path, so two resume/automatic ladders cannot interleave their staged
    snapshots.
    """

    async def _run() -> AutomaticResumeOutcome:
        return await _execute_automatic_resume_transaction(
            instance,
            runtime,
            game_key=game_key,
            seat_uid=seat_uid,
            expected_actor_id=expected_actor_id,
            preflight=preflight,
            automatic_segment=automatic_segment,
            save_instance=save_instance,
            rng_factory=rng_factory,
        )

    plan_lock = _plan_lock_for(instance)
    if plan_lock is None:
        return await _run()
    async with plan_lock:
        return await _run()


async def _execute_automatic_resume_transaction(
    instance: Any,
    runtime: Any,
    *,
    game_key: str,
    seat_uid: str,
    expected_actor_id: str,
    preflight: Callable[[], Awaitable[dict[str, Any] | None]],
    automatic_segment: Callable[[Any, Any, Any], tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    save_instance: Callable[[Any], Awaitable[None]],
    rng_factory: Callable[[], Any],
) -> AutomaticResumeOutcome:
    async with instance._lock:
        preflight_error = await preflight()
        if preflight_error:
            return AutomaticResumeOutcome(
                ok=False, resumed=False,
                error={**preflight_error, "handled": True, "resumed": False},
            )
        if not isinstance(runtime, RemoteRulesetRuntimeAdapter):
            pending = runtime.next_automatic_intent(instance)
            if pending is None or str(pending.get("actor_id") or "") != expected_actor_id:
                return AutomaticResumeOutcome(ok=True, resumed=False, reason="not_this_seat")
        transaction = StagedGameTransaction(instance)

    staged = transaction.staged

    def _plan_resume() -> dict[str, Any]:
        if isinstance(runtime, RemoteRulesetRuntimeAdapter):
            pending = runtime.next_automatic_intent(staged)
            if pending is None or str(pending.get("actor_id") or "") != expected_actor_id:
                return {"kind": "skip", "reason": "not_this_seat"}
        rng = rng_factory()
        automatic_batches, automatic_results = automatic_segment(runtime, staged, rng)
        if not automatic_batches:
            return {"kind": "skip", "reason": "no_automatic_batches"}
        session_stats.touch(staged)
        return {
            "kind": "commit",
            "automatic_batches": automatic_batches,
            "automatic_results": automatic_results,
        }

    try:
        if isinstance(runtime, RemoteRulesetRuntimeAdapter):
            plan = await asyncio.to_thread(_plan_resume)
        else:
            plan = _plan_resume()
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning(
            "Authoritative turn advance after a control change failed and was rolled back: game=%s uid=%s",
            game_key, seat_uid, exc_info=True,
        )
        return AutomaticResumeOutcome(
            ok=False, resumed=False,
            error={
                "ok": False, "handled": True, "resumed": False,
                "code": "AUTOMATIC_TURN_FAILED", "error_code": "AUTOMATIC_TURN_FAILED",
                "error": str(exc),
            },
        )

    if plan["kind"] == "skip":
        return AutomaticResumeOutcome(ok=True, resumed=False, reason=plan["reason"])

    # Gameplay writes are never administrative: ENDED/frozen saves must fail
    # the run_writable() gate instead of being mutated by an automatic ladder.
    async with instance.authoritative_write() as entered:
        if not entered:
            if not instance.run_writable():
                return AutomaticResumeOutcome(
                    ok=False, resumed=False,
                    error={
                        **_error("run_not_writable", t("webui.services.ruleset_gameplay.run_not_writable")),
                        "handled": True, "resumed": False,
                    },
                )
            return AutomaticResumeOutcome(
                ok=False, resumed=False,
                error={
                    "ok": False, "handled": True, "resumed": False,
                    "code": "REWRITE_IN_PROGRESS", "error_code": "REWRITE_IN_PROGRESS",
                    "error": t("webui.services.ruleset_transactions.rewrite_in_progress"),
                },
            )
        async with instance._lock:
            if instance.run_id != transaction.before.run_id:
                return AutomaticResumeOutcome(
                    ok=False, resumed=False,
                    error={
                        "ok": False, "handled": True, "resumed": False,
                        "code": "STALE_RUN", "error_code": "STALE_RUN",
                        "error": t("webui.services.ruleset_gameplay.game_replaced_refresh"),
                    },
                )
            preflight_error = await preflight()
            if preflight_error:
                return AutomaticResumeOutcome(
                    ok=False, resumed=False,
                    error={**preflight_error, "handled": True, "resumed": False},
                )
            if not transaction.matches(instance):
                return AutomaticResumeOutcome(
                    ok=False, resumed=False,
                    error={
                        "ok": False, "handled": True, "resumed": False,
                        "code": "AUTOMATIC_PLAN_STALE", "error_code": "AUTOMATIC_PLAN_STALE",
                        "error": t("webui.services.ruleset_gameplay.game_replaced_refresh"),
                    },
                )
            try:
                transaction.publish(instance, verified=True)
                await save_instance(instance)
            except BaseException as exc:
                transaction.rollback(instance)
                if isinstance(exc, (ValueError, KeyError, TypeError)):
                    logger.warning(
                        "Authoritative turn advance after a control change failed and was rolled back: game=%s uid=%s",
                        game_key, seat_uid, exc_info=True,
                    )
                    return AutomaticResumeOutcome(
                        ok=False, resumed=False,
                        error={
                            "ok": False, "handled": True, "resumed": False,
                            "code": "AUTOMATIC_TURN_FAILED",
                            "error_code": "AUTOMATIC_TURN_FAILED",
                            "error": str(exc),
                        },
                    )
                raise
            post_snapshot = (
                fork_domain_state(instance)
                if isinstance(runtime, RemoteRulesetRuntimeAdapter)
                else None
            )

    return AutomaticResumeOutcome(
        ok=True,
        resumed=True,
        automatic_batches=tuple(plan["automatic_batches"]),
        automatic_results=tuple(plan["automatic_results"]),
        post_snapshot=post_snapshot,
    )
