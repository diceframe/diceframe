"""Web turn-service failure result translation and SSE notification helpers."""

from __future__ import annotations

import logging
from typing import Any

from src.commands.round_checks import (
    CheckModelCallFailed,
    CheckModelNotConfigured,
    CheckPreparationError,
    InvalidCheckPlan,
)
from src.commands.round_failure import (
    build_round_failure_record,
    classify_round_failure,
    format_failure_message,
    project_round_failure,
    record_round_failure,
)
from src.localization.messages import t

logger = logging.getLogger("trpg")
_NS = "webui.services.turns"


def _res(payload: dict[str, Any], status: int = 200) -> dict[str, Any]:
    return {"payload": payload, "status": status}


def round_failure_result(
    instance: Any,
    *,
    rolled_back: bool,
    failure_reason: str = "",
    exc: BaseException | None = None,
) -> dict[str, Any]:
    """Build a 502 TurnResult for narration/round failure and record room diagnostics."""
    error_code = "ROUND_PROCESSING_FAILED" if rolled_back else "ROUND_POST_COMMIT_FAILED"
    record = build_round_failure_record(
        instance,
        stage="narration",
        error_code=error_code,
        message="",
        failure_reason=failure_reason,
        rolled_back=rolled_back,
        exc=exc,
    )
    message = format_failure_message(
        getattr(instance, "language", "") or None,
        stage="narration",
        failure_reason=failure_reason,
        rolled_back=rolled_back,
        http_status=record.get("http_status"),
    )
    record["message"] = message
    record_round_failure(instance, record)
    payload: dict[str, Any] = {
        "ok": False,
        "error_code": error_code,
        "error": message,
        "phase": "error",
        "rolled_back": rolled_back,
        "failure": project_round_failure(record, viewer_is_gm=False),
    }
    if failure_reason:
        payload["failure_reason"] = failure_reason
    return _res(payload, 502)


def round_rollback_failed_result(
    instance: Any, *, exc: BaseException | None = None,
) -> dict[str, Any]:
    """Build a 500 TurnResult when failed-round rollback itself did not persist."""
    message = t(f"{_NS}.round_rollback_failed", getattr(instance, "language", "") or None)
    record = build_round_failure_record(
        instance,
        stage="rollback",
        error_code="ROUND_ROLLBACK_FAILED",
        message=message,
        failure_reason="rollback_failed",
        rolled_back=False,
        exc=exc,
    )
    record_round_failure(instance, record)
    return _res({
        "ok": False,
        "error_code": "ROUND_ROLLBACK_FAILED",
        "error": message,
        "advanced": False,
        "rolled_back": False,
        "phase": "error",
        "failure": project_round_failure(record, viewer_is_gm=False),
    }, 500)


def check_model_result(instance: Any, exc: CheckPreparationError) -> dict[str, Any]:
    """Translate check-preparation errors and record room diagnostics."""
    language = getattr(instance, "language", "") or None
    if isinstance(exc, InvalidCheckPlan):
        details = [str(item)[:240] for item in getattr(exc, "details", ()) if str(item).strip()][:8]
        message = t(f"{_NS}.invalid_check_plan", language)
        if details:
            message = f"{message} {t(f'{_NS}.invalid_check_plan_details', language, details='；'.join(details))}"
        record = build_round_failure_record(
            instance,
            stage="check_planner",
            error_code="ROUND_PROCESSING_FAILED",
            message=message,
            failure_reason="invalid_check_plan",
            rolled_back=True,
            exc=exc,
            details=details,
        )
        record_round_failure(instance, record)
        return _res({
            "ok": False,
            "error_code": "ROUND_PROCESSING_FAILED",
            "error": message,
            "error_details": details,
            "failure_reason": "invalid_check_plan",
            "failure": project_round_failure(record, viewer_is_gm=False),
            "advanced": False,
            "rolled_back": True,
            "phase": "error",
        }, 502)

    if isinstance(exc, CheckModelCallFailed):
        reason = exc.failure_reason or classify_round_failure(exc)
        record = build_round_failure_record(
            instance,
            stage="check_planner",
            error_code="ROUND_PROCESSING_FAILED",
            message="",
            failure_reason=reason,
            rolled_back=True,
            exc=exc,
        )
        message = format_failure_message(
            language,
            stage="check_planner",
            failure_reason=reason,
            rolled_back=True,
            http_status=record.get("http_status"),
        )
        record["message"] = message
        record_round_failure(instance, record)
        payload: dict[str, Any] = {
            "ok": False,
            "error_code": "ROUND_PROCESSING_FAILED",
            "error": message,
            "failure": project_round_failure(record, viewer_is_gm=False),
            "advanced": False,
            "rolled_back": True,
            "phase": "error",
        }
        if reason:
            payload["failure_reason"] = reason
        return _res(payload, 502)

    message = t(f"{_NS}.check_model_not_configured", language)
    record = build_round_failure_record(
        instance,
        stage="check_planner",
        error_code=CheckModelNotConfigured.error_code,
        message=message,
        failure_reason="check_model_not_configured",
        rolled_back=True,
        exc=exc,
    )
    record_round_failure(instance, record)
    return _res({
        "ok": False,
        "error_code": CheckModelNotConfigured.error_code,
        "error": message,
        "failure": project_round_failure(record, viewer_is_gm=False),
        "advanced": False,
        "phase": "error",
    }, 409)


async def notify_round_failed(on_delta: Any) -> None:
    """Broadcast a lightweight round_failed SSE signal so every table client refreshes."""
    notify = getattr(on_delta, "round_failed", None)
    if notify is not None:
        try:
            await notify()
        except Exception:
            logger.warning("Could not notify clients of the round failure", exc_info=True)
