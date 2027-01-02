"""Language-neutral WebUI orchestration for DecisionTurnControlRuntime (B04).

Never imports a concrete ruleset or ``ruleset_gameplay`` (keeps one-way import
``ruleset_gameplay -> turn_control_api`` and avoids the assembly cycle).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from contextlib import AsyncExitStack
from typing import Any

from src.engine import turn_control as generic_tc
from src.engine.staged_transaction import StagedGameTransaction
from src.localization.messages import t
from src.rulesets.automation import advance_automatic_intents
from src.rulesets.combat_narration import project_applied_batch
from src.rulesets.contracts import AutomaticIntentRuntime, DecisionTurnControlRuntime
from src.webui.services.ruleset_transactions import plan_lock_for


def _error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_code": code, "code": code, "error": message}


def turn_control_view(
    runtime: Any, instance: Any, viewer_id: str, viewer_is_gm: bool,
) -> dict[str, Any] | None:
    if not isinstance(runtime, DecisionTurnControlRuntime):
        return None
    view = runtime.turn_control_context(instance, viewer_id, viewer_is_gm)
    return view if isinstance(view, dict) else None


def should_route_turn_intent(
    runtime: Any, instance: Any, intent: dict[str, Any], requester_is_gm: bool,
) -> bool:
    return (
        isinstance(runtime, DecisionTurnControlRuntime)
        and runtime.should_route_turn_intent(instance, intent, requester_is_gm) is True
    )


def should_bypass_hosted(
    runtime: Any, instance: Any, intent: dict[str, Any], requester_is_gm: bool,
) -> bool:
    """Route GM managed turn decisions and configured-session retries off hosted."""

    if requester_is_gm is not True or not isinstance(runtime, DecisionTurnControlRuntime):
        return False
    if should_route_turn_intent(runtime, instance, intent, True):
        return True
    if not isinstance(intent, Mapping):
        return False
    has_fence_or_key = intent.get("session_id") is not None or (
        isinstance(intent.get("idempotency_key"), str) and bool(intent.get("idempotency_key"))
    )
    if not has_fence_or_key:
        return False
    view = runtime.turn_control_context(
        instance, str(getattr(instance, "gm_uid", "") or ""), True,
    )
    return isinstance(view, Mapping) and view.get("configured") is True


def turn_decision_preparer(
    runtime: Any, instance: Any, enabled: bool,
) -> Callable[[Any, dict[str, Any]], dict[str, Any] | None] | None:
    if not enabled or not isinstance(runtime, DecisionTurnControlRuntime):
        return None
    preparer = runtime.turn_decision_preparer(instance)
    return preparer if callable(preparer) else None


def should_prepare_turn_decision(runtime: Any, requester_is_gm: bool) -> bool:
    """Enable staged turn-decision fence + idempotency replay check for GM."""

    return requester_is_gm is True and isinstance(runtime, DecisionTurnControlRuntime)


async def execute_turn_control_command(
    dependencies: Any,
    instance: Any,
    runtime: Any,
    body: Any,
    *,
    preflight: Callable[[], Awaitable[dict[str, Any] | None]] | None = None,
) -> tuple[
    dict[str, Any] | None, dict[str, Any] | None, list[dict[str, Any]], bool,
]:
    """Run a GM control command on an isolated stage and publish atomically."""

    if not isinstance(runtime, DecisionTurnControlRuntime):
        return (
            _error(
                "TURN_CONTROL_UNAVAILABLE",
                t("webui.services.ruleset_gameplay.turn_control_failed"),
            ),
            None,
            [],
            False,
        )
    if not isinstance(body, Mapping):
        return (
            _error(
                "INVALID_INTENT_SHAPE",
                t("webui.routes.game_gameplay_routes.body_must_be_json_object"),
            ),
            None,
            [],
            False,
        )
    payload = dict(body)
    action = str(payload.get("action") or "")
    try:
        current_timeline = generic_tc.read_timeline_id(instance)
    except Exception:
        current_timeline = None
    if (
        payload.get("timeline_id") is not None
        and str(payload.get("timeline_id")) != current_timeline
    ):
        return (
            _error("timeline_mismatch", t("webui.services.ruleset_gameplay.game_replaced_refresh")),
            None,
            [],
            False,
        )

    plan_lock = plan_lock_for(instance)
    auto_batches: list[dict[str, Any]] = []
    combat_was_active = False
    async with AsyncExitStack() as stack:
        if plan_lock is not None:
            await stack.enter_async_context(plan_lock)
        async with instance._lock:
            if preflight is not None:
                try:
                    preflight_error = await preflight()
                except Exception:
                    preflight_error = _error(
                        "turn_control_failed",
                        t("webui.services.ruleset_gameplay.turn_control_failed"),
                    )
                if preflight_error:
                    return preflight_error, None, [], False
            if not instance.run_writable():
                return (
                    _error(
                        "run_not_writable",
                        t("webui.services.ruleset_gameplay.run_not_writable"),
                    ),
                    None,
                    [],
                    False,
                )
            combat_was_active = _active_combat_safe(runtime, instance)
            transaction = StagedGameTransaction(instance)
        staged = transaction.staged
        try:
            cmd_result = runtime.apply_turn_control_action(staged, action, payload)
        except Exception:
            cmd_result = None
        if not isinstance(cmd_result, dict) or not cmd_result.get("ok"):
            if isinstance(cmd_result, dict):
                code = str(cmd_result.get("code") or "TURN_CONTROL_REFUSED")
                refusal = _error(code, str(cmd_result.get("error") or code))
            else:
                refusal = _error(
                    "turn_control_failed",
                    t("webui.services.ruleset_gameplay.turn_control_failed"),
                )
            return refusal, None, [], combat_was_active

        if cmd_result.get("resume_auto") and isinstance(runtime, AutomaticIntentRuntime):
            try:
                auto_batches, auto_results = advance_automatic_intents(
                    runtime,
                    staged,
                    dependencies.rng_factory(),
                    on_applied=lambda b, a: (
                        project_applied_batch(runtime, staged, b) if a.get("applied") else None
                    ),
                )
            except Exception:
                # Live was never touched (work ran on staged): return localized JSON.
                return (
                    _error(
                        "automatic_turn_failed",
                        t("webui.services.ruleset_gameplay.automatic_turn_failed"),
                    ),
                    None,
                    [],
                    combat_was_active,
                )
            cmd_result = {**cmd_result, "automatic_results": list(auto_results)}

        if not transaction.has_changes():
            public_result = {
                key: value for key, value in cmd_result.items() if key != "context"
            }
            return None, {"applied": False, **public_result}, [], combat_was_active

        async with instance.authoritative_write() as entered:
            if not entered:
                return (
                    _error(
                        "REWRITE_IN_PROGRESS",
                        t("webui.services.ruleset_gameplay.round_processing_retry_later"),
                    ),
                    None,
                    [],
                    combat_was_active,
                )
            async with instance._lock:
                if preflight is not None:
                    try:
                        preflight_error = await preflight()
                    except Exception:
                        preflight_error = _error(
                            "turn_control_failed",
                            t("webui.services.ruleset_gameplay.turn_control_failed"),
                        )
                    if preflight_error:
                        return preflight_error, None, [], combat_was_active
                if not transaction.matches(instance):
                    return (
                        _error(
                            "STALE_RUN",
                            t("webui.services.ruleset_gameplay.game_replaced_refresh"),
                        ),
                        None,
                        [],
                        combat_was_active,
                    )
                try:
                    transaction.publish(instance, verified=True)
                    await dependencies.save_instance(instance)
                except BaseException as exc:
                    transaction.rollback(instance)
                    if isinstance(exc, asyncio.CancelledError) or not isinstance(exc, Exception):
                        raise
                    return (
                        _error(
                            "turn_control_save_failed",
                            t("webui.services.ruleset_gameplay.turn_control_save_failed"),
                        ),
                        None,
                        [],
                        combat_was_active,
                    )

    public_result = {
        key: value for key, value in cmd_result.items() if key != "context"
    }
    return None, {"applied": True, **public_result}, auto_batches, combat_was_active


def _active_combat_safe(runtime: Any, instance: Any) -> bool:
    try:
        from src.webui.mechanics_gameplay import active_combat

        return active_combat(instance) is not None
    except Exception:
        return False
