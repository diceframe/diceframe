"""Atomic submission and restart recovery for turn-level human decisions (B02).

Language-neutral orchestration over ``execute_intent_transaction`` and
``StagedGameTransaction``.  The caller injects the ruleset bridge's
``prepare_decision`` / ``repair`` callbacks; this module never imports a
concrete ruleset and never mutates live state outside the atomic publish/save
window with rollback.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import replace
from inspect import isawaitable
from typing import Any

from src.engine import decision_control as dc
from src.engine.modules import ruleset_runtime
from src.engine.staged_transaction import StagedGameTransaction
from src.rulesets.automation import advance_automatic_intents
from src.webui.services.ruleset_transactions import (
    IntentTransactionOutcome,
    execute_intent_transaction,
    plan_lock_for,
)


async def _default_preflight() -> dict[str, Any] | None:
    return None


def _default_is_combat_active(instance: Any) -> bool:
    combat = ruleset_runtime.read_state(instance).get("combat") or {}
    return combat.get("status") == "active"


async def submit_turn_decision_transaction(
    instance: Any,
    runtime: Any,
    raw_intent: dict[str, Any],
    *,
    prepare_decision: Callable[[Any, dict[str, Any]], dict[str, Any] | None] | None = None,
    effective_requester: str = "gm",
    requester_is_gm: bool = True,
    preflight: Callable[[], Awaitable[dict[str, Any] | None]] | None = None,
    bind_grid_start: Callable[[Any, Any, dict[str, Any]], dict[str, Any] | None] | None = None,
    project_public_batch: Callable[[Any, Any, dict[str, Any], dict[str, Any]], None] | None = None,
    automatic_segment: Callable[
        [Any, Any, Any], tuple[list[dict[str, Any]], list[dict[str, Any]]]
    ] | None = None,
    save_instance: Callable[[Any], Awaitable[None]],
    rng_factory: Callable[[], Any],
    is_combat_active: Callable[[Any], bool] | None = None,
) -> IntentTransactionOutcome:
    """Settle one manual decision and its segment atomically via staged commit."""

    outcome = await execute_intent_transaction(
        instance,
        runtime,
        raw_intent,
        effective_requester=effective_requester,
        requester_is_gm=requester_is_gm,
        preflight=preflight or _default_preflight,
        bind_grid_start=bind_grid_start or (lambda *_args, **_kw: None),
        project_public_batch=project_public_batch or (lambda *_args, **_kw: None),
        automatic_segment=automatic_segment or (
            lambda rt, inst, rng: advance_automatic_intents(rt, inst, rng)
        ),
        save_instance=save_instance,
        rng_factory=rng_factory,
        is_combat_active=is_combat_active or _default_is_combat_active,
        prepare_decision=prepare_decision,
    )
    if outcome.committed and isinstance(outcome.result, dict):
        result = dict(outcome.result)
        if result.get("receipt_ref") is None:
            event_batch = result.get("event_batch")
            batch_id = (
                event_batch.get("batch_id")
                if isinstance(event_batch, dict) else None
            )
            if batch_id:
                result["receipt_ref"] = batch_id
        return replace(outcome, result=result)
    return outcome


async def recover_turn_control_transaction(
    instance: Any,
    *,
    repair: Callable[[Any], dict[str, Any]],
    save_instance: Callable[[Any], Awaitable[None]],
) -> dict[str, Any]:
    """Run restart control recovery on an isolated stage and persist if changed.

    Returns ``{"ok": True, "recovery": {...}}``; ``recovery`` is the bridge/A05
    recovery report.  When recovery changes nothing (for example an encounter
    that never configured turn control), live state is neither published nor
    saved and an unconfigured slot is never materialised.
    """

    plan_lock = plan_lock_for(instance)
    async with AsyncExitStack() as stack:
        if plan_lock is not None:
            await stack.enter_async_context(plan_lock)

        async with instance._lock:
            transaction = StagedGameTransaction(instance)
        staged = transaction.staged
        try:
            raw_repair = repair(staged)
            repair_result = (
                await raw_repair if isawaitable(raw_repair) else raw_repair
            )
        except dc.DecisionContractError as exc:
            # Corrupt stored slot fails closed as a structured report, never
            # leaking an exception or writing/saving the broken stage.
            code = exc.code or "invalid_control_state"
            return {
                "ok": False,
                "committed": False,
                "changed": False,
                "code": code,
                "error": str(exc),
                "recovery": {"status": "error", "code": code, "changed": False},
            }
        if not isinstance(repair_result, dict):
            return {
                "ok": False,
                "committed": False,
                "changed": False,
                "code": "invalid_recovery_report",
                "error": "recovery repair callback returned a non-dict report",
                "recovery": {"status": "invalid_report", "changed": False},
            }
        recovery_report = {
            key: value for key, value in repair_result.items() if key != "changed"
        }

        if not repair_result.get("changed") or not transaction.has_changes():
            return {
                "ok": True,
                "committed": False,
                "changed": False,
                "recovery": recovery_report,
            }

        async with instance.authoritative_write() as entered:
            if not entered:
                return {
                    "ok": False,
                    "committed": False,
                    "changed": False,
                    "recovery": recovery_report,
                    "error": "run_not_writable",
                }
            async with instance._lock:
                if not transaction.matches(instance):
                    return {
                        "ok": False,
                        "committed": False,
                        "changed": False,
                        "recovery": recovery_report,
                        "error": "game_changed",
                    }
                try:
                    transaction.publish(instance, verified=True)
                    await save_instance(instance)
                except BaseException:
                    transaction.rollback(instance)
                    raise

        return {
            "ok": True,
            "committed": True,
            "changed": True,
            "recovery": recovery_report,
        }
