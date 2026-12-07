"""Stage the existing rules authority ladder while model requests run unlocked."""
from __future__ import annotations

import asyncio
import random
import logging
from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import Any

from src.engine.dice_commit import intent_rng, is_batch_recorded, stamp_dice_provenance
from src.engine.modules import session_stats
from src.localization.messages import t
from src.engine.staged_transaction import (
    StagedGameTransaction,
    snapshot_domain_projection,
)
from src.llm.combat_choice import HostedCombatChooser
from src.llm.seat_policy import SeatRuntime
from src.rulesets.automation import advance_automatic_intents_with_choice
from src.rulesets.apply_result import classify_apply_result
from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter

logger = logging.getLogger("trpg")


def _rejection(raw: Any, default_code: str, default_message: str) -> dict:
    if isinstance(raw, dict):
        code = str(raw.get("code") or raw.get("error_code") or default_code)
        message = str(raw.get("error") or default_message)
        return {**deepcopy(raw), "ok": False, "code": code, "error_code": code, "error": message}
    return {"ok": False, "code": default_code, "error_code": default_code, "error": default_message}


async def _next_automatic_intent(runtime: Any, instance: Any) -> dict | None:
    """Read the next automatic intent from an isolated aggregate.

    A remote runtime's RPC blocks the calling thread, so it must never run on
    the event loop or while ``instance._lock`` is held.  The isolated staged
    aggregate is the only instance it is ever given.
    """

    if isinstance(runtime, RemoteRulesetRuntimeAdapter):
        return await asyncio.to_thread(runtime.next_automatic_intent, instance)
    return runtime.next_automatic_intent(instance)


async def plan_and_commit(
    instance: Any, runtime: Any, seats: SeatRuntime, *,
    preflight: Callable[[], Awaitable[dict | None]], save: Callable[[Any], Awaitable[None]],
    project_batch: Callable[[Any, dict, dict], None],
    initial_intent: dict | None = None, resume_uid: str | None = None,
    prepare_initial: Callable[[Any, dict], tuple[dict | None, dict | None]] | None = None,
    on_initial_applied: Callable[[Any], None] | None = None,
    rng_factory: Callable[[], Any] | None = None,
    is_combat_active: Callable[[Any], bool] | None = None,
) -> dict:
    """Plan the hosted combat ladder unlocked and commit under optimistic fencing."""
    async with instance._lock:
        error = await preflight()
        if error:
            return error
        combat_was_active = bool(is_combat_active(instance)) if is_combat_active is not None else False
        transaction = StagedGameTransaction(instance)
    staged = transaction.staged
    if resume_uid is not None:
        # The ownership check is read-only and never needs the live lock: run it
        # against the isolated staged aggregate (off-thread for remote runtimes).
        pending = await _next_automatic_intent(runtime, staged)
        if not pending or pending.get("actor_id") != f"player:{resume_uid}":
            return {"ok": True, "resumed": False, "reason": "not_this_seat"}
    def _server_rng() -> Any:
        # 自动阶梯的熵：AI 托管的席位、敌人回合、同伴行动。它与提交者的手势无关，
        # 所以每次都要一个**新的**服务端源，绝不复用玩家那条流。
        return rng_factory() if rng_factory is not None else random.SystemRandom()

    rng = _server_rng()
    chooser = HostedCombatChooser(runtime, seats)
    initial, batch, applied = {}, None, {}
    prepared_intent = deepcopy(initial_intent) if initial_intent is not None else None
    try:
        if prepared_intent is not None:
            if prepare_initial is not None:
                prepared_intent, prepare_error = prepare_initial(staged, prepared_intent)
                if prepare_error:
                    return prepare_error
                if not isinstance(prepared_intent, dict):
                    return _rejection(None, "INVALID_INTENT_SHAPE", t("webui.services.hosted_combat.invalid_prepared_intent"))
            # 玩家这一次行动用自己的熵；没有熵（或没有 intent_id）就退回服务端源，
            # 并在事件上如实标 server。
            player_rng, provenance = intent_rng(staged, prepared_intent, _server_rng)
            initial = runtime.resolve_intent(staged, prepared_intent, player_rng)
            if not isinstance(initial, dict) or not initial.get("ok"):
                return _rejection(initial, "INTENT_REJECTED", t("webui.services.hosted_combat.intent_rejected"))
            batch = initial.get("event_batch")
            if not isinstance(batch, dict):
                return {"ok": False, "code": "INVALID_EVENT_BATCH", "error_code": "INVALID_EVENT_BATCH", "error": t("webui.services.hosted_combat.invalid_event_batch")}
            # 在 apply 之前写来源：apply 会把事件抄进 ledger，之后再改只改到响应副本。
            # 判据是账本，不是 ``initial["replayed"]``——远程 runtime 命中收据时
            # 不返回那个键，而重盖章会让内容摘要与账本不符。
            if not is_batch_recorded(staged, batch):
                stamp_dice_provenance(batch, provenance, instance=staged)
            before_apply = snapshot_domain_projection(staged)
            applied = runtime.apply_event_batch(staged, batch)
            outcome = classify_apply_result(
                applied, state_changed=snapshot_domain_projection(staged) != before_apply,
            )
            if outcome == "rejected":
                return _rejection(applied, "INTENT_REJECTED", t("webui.services.hosted_combat.event_batch_rejected"))
            if outcome == "noop":
                return {
                    "ok": True, "resumed": False, "committed": False, "applied": False,
                    "combat_was_active": combat_was_active, "intent": prepared_intent,
                    "batches": [],
                    "result": {
                        **applied, "applied": False, "replayed": False,
                        "pending_decision": deepcopy(initial.get("pending_decision")),
                        "automatic_event_batches": [], "automatic_results": [],
                        "resolved_event_batches": [],
                    },
                }
            if outcome == "replayed":
                return {
                    "ok": True, "resumed": False, "committed": False, "applied": False,
                    "replayed": True,
                    "combat_was_active": combat_was_active, "intent": prepared_intent,
                    "batches": [],
                    "result": {
                        **applied, "applied": False, "replayed": True,
                        "pending_decision": deepcopy(initial.get("pending_decision")),
                        "automatic_event_batches": [], "automatic_results": [],
                        "resolved_event_batches": [batch],
                    },
                }
            project_batch(staged, batch, applied)
            if on_initial_applied is not None:
                on_initial_applied(staged)
        batches, results = await advance_automatic_intents_with_choice(
            runtime, staged, rng, choose=chooser.choose,
            on_applied=lambda b, a: project_batch(staged, b, a),
        )
        if prepared_intent is None and not batches:
            return {
                "ok": True, "resumed": False, "committed": False, "applied": False,
                "reason": "no_automatic_batches", "batches": [],
            }
        session_stats.touch(staged)
    except (ValueError, KeyError, TypeError):
        logger.warning("Hosted combat plan rejected before publication", exc_info=True)
        return {"ok": False, "code": "AUTOMATIC_TURN_FAILED", "error_code": "AUTOMATIC_TURN_FAILED", "error": t("webui.services.hosted_combat.automatic_turn_failed")}
    # Do not hold any live authority, processing or state lock across model I/O.
    # Gameplay writes are never administrative: ENDED/frozen saves must fail
    # the run_writable() gate rather than being mutated by hosted combat.
    async with instance.authoritative_write() as entered:
        if not entered:
            return {"ok": False, "code": "AUTOMATIC_PLAN_STALE", "error_code": "AUTOMATIC_PLAN_STALE", "error": t("webui.services.hosted_combat.rewrite_in_progress")}
        async with instance._lock:
            if (
                instance.run_id != transaction.before.run_id
                or chooser.admission_check()
            ):
                return {"ok": False, "code": "AUTOMATIC_PLAN_STALE", "error_code": "AUTOMATIC_PLAN_STALE", "error": t("webui.services.hosted_combat.plan_stale")}
            error = await preflight()
            if error:
                return error
            if not transaction.matches(instance):
                return {"ok": False, "code": "AUTOMATIC_PLAN_STALE", "error_code": "AUTOMATIC_PLAN_STALE", "error": t("webui.services.hosted_combat.plan_stale")}
            transaction.publish(instance, verified=True)
            try:
                await save(instance)
            except BaseException:
                transaction.rollback(instance)
                raise
    resolved_batches = [*([batch] if batch is not None else []), *batches]
    memory_batches = [*([batch] if batch is not None else []), *batches]
    return {
        "ok": True, "resumed": True, "committed": True,
        "applied": bool(batch is not None or batches),
        "combat_was_active": combat_was_active, "intent": prepared_intent,
        "batches": memory_batches,
        "result": {
            **applied,
            "replayed": bool(initial.get("replayed", False) or applied.get("replayed", False)),
            "pending_decision": deepcopy(initial.get("pending_decision")),
            "automatic_event_batches": batches, "automatic_results": results,
            "resolved_event_batches": resolved_batches,
        },
    }
