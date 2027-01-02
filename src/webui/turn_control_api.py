"""Language-neutral WebUI orchestration for DecisionTurnControlRuntime (B04).

Never imports a concrete ruleset or ``ruleset_gameplay`` (keeps one-way import
``ruleset_gameplay -> turn_control_api`` and avoids the assembly cycle).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import AsyncExitStack
from typing import Any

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
    """Route managed turn decisions (and fenced submissions) off hosted planner."""

    if should_route_turn_intent(runtime, instance, intent, requester_is_gm):
        return True
    return bool(
        isinstance(runtime, DecisionTurnControlRuntime)
        and isinstance(intent, Mapping)
        and intent.get("session_id") is not None
    )


def turn_decision_preparer(
    runtime: Any, instance: Any, enabled: bool,
) -> Callable[[Any, dict[str, Any]], dict[str, Any] | None] | None:
    if not enabled or not isinstance(runtime, DecisionTurnControlRuntime):
        return None
    preparer = runtime.turn_decision_preparer(instance)
    return preparer if callable(preparer) else None


async def execute_turn_control_command(
    dependencies: Any,
    instance: Any,
    runtime: Any,
    body: Any,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, list[dict[str, Any]]]:
    """Run a GM control command on an isolated stage and publish atomically."""

    if not isinstance(runtime, DecisionTurnControlRuntime):
        return (
            _error(
                "TURN_CONTROL_UNAVAILABLE",
                "ruleset runtime does not support turn control",
            ),
            None,
            [],
        )
    if not isinstance(body, Mapping):
        return (
            _error(
                "INVALID_INTENT_SHAPE",
                t("webui.routes.game_gameplay_routes.body_must_be_json_object"),
            ),
            None,
            [],
        )
    payload = dict(body)
    action = str(payload.get("action") or "")
    if not instance.run_writable():
        return (
            _error(
                "run_not_writable",
                t("webui.services.ruleset_gameplay.run_not_writable"),
            ),
            None,
            [],
        )

    plan_lock = plan_lock_for(instance)
    auto_batches: list[dict[str, Any]] = []
    async with AsyncExitStack() as stack:
        if plan_lock is not None:
            await stack.enter_async_context(plan_lock)
        async with instance._lock:
            transaction = StagedGameTransaction(instance)
        staged = transaction.staged
        cmd_result = runtime.apply_turn_control_action(staged, action, payload)
        if not isinstance(cmd_result, dict) or not cmd_result.get("ok"):
            if isinstance(cmd_result, dict):
                code = str(cmd_result.get("code") or "TURN_CONTROL_REFUSED")
                refusal = _error(code, str(cmd_result.get("error") or code))
            else:
                refusal = _error("TURN_CONTROL_REFUSED", "turn control command failed")
            return refusal, None, []

        if cmd_result.get("resume_auto") and isinstance(runtime, AutomaticIntentRuntime):
            auto_batches, auto_results = advance_automatic_intents(
                runtime,
                staged,
                dependencies.rng_factory(),
                on_applied=lambda b, a: (
                    project_applied_batch(runtime, staged, b) if a.get("applied") else None
                ),
            )
            cmd_result = {**cmd_result, "automatic_results": list(auto_results)}

        if not transaction.has_changes():
            public_result = {
                key: value for key, value in cmd_result.items() if key != "context"
            }
            return None, {"applied": False, **public_result}, []

        async with instance.authoritative_write() as entered:
            if not entered:
                return (
                    _error(
                        "REWRITE_IN_PROGRESS",
                        t("webui.services.ruleset_gameplay.round_processing_retry_later"),
                    ),
                    None,
                    [],
                )
            async with instance._lock:
                if not transaction.matches(instance):
                    return (
                        _error(
                            "STALE_RUN",
                            t("webui.services.ruleset_gameplay.game_replaced_refresh"),
                        ),
                        None,
                        [],
                    )
                try:
                    transaction.publish(instance, verified=True)
                    await dependencies.save_instance(instance)
                except BaseException:
                    transaction.rollback(instance)
                    raise

    public_result = {
        key: value for key, value in cmd_result.items() if key != "context"
    }
    return None, {"applied": True, **public_result}, auto_batches
