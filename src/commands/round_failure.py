"""Round failure classification, safe diagnostics recording, and viewer projection."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from src.engine.round_failure_state import (
    clear_last_round_failure,
    get_last_round_failure,
    set_last_round_failure,
)
from src.llm.error_summary import extract_llm_error_diagnostics, sanitize_upstream_error
from src.localization.messages import t

_TURNS_NS = "webui.services.turns"

_UPSTREAM_HTTP_STATUSES = frozenset({500, 502, 503, 520, 521, 522, 523})
_TIMEOUT_HTTP_STATUSES = frozenset({408, 504, 524})
_AUTH_HTTP_STATUSES = frozenset({401, 403})

_ROLLED_BACK_FAILURE_KEYS: dict[str, str] = {
    "output_truncated": f"{_TURNS_NS}.failure_output_truncated",
    "story_format": f"{_TURNS_NS}.failure_story_format",
    "quality_gate": f"{_TURNS_NS}.failure_quality_gate",
    "llm_timeout": f"{_TURNS_NS}.failure_llm_timeout",
    "llm_rate_limit": f"{_TURNS_NS}.failure_llm_rate_limit",
    "llm_quota": f"{_TURNS_NS}.failure_llm_quota",
    "llm_auth": f"{_TURNS_NS}.failure_llm_auth",
    "llm_upstream": f"{_TURNS_NS}.failure_llm_upstream",
    "llm_network": f"{_TURNS_NS}.failure_llm_network",
    "context_budget_exceeded": f"{_TURNS_NS}.failure_context_budget_exceeded",
    "structured_context_unavailable": f"{_TURNS_NS}.failure_structured_context_unavailable",
}

_CHECK_FAILURE_KEYS: dict[str, str] = {
    "check_model_not_configured": f"{_TURNS_NS}.check_model_not_configured",
    "invalid_check_plan": f"{_TURNS_NS}.invalid_check_plan",
    "llm_timeout": f"{_TURNS_NS}.check_failure_llm_timeout",
    "llm_rate_limit": f"{_TURNS_NS}.check_failure_llm_rate_limit",
    "llm_quota": f"{_TURNS_NS}.check_failure_llm_quota",
    "llm_auth": f"{_TURNS_NS}.check_failure_llm_auth",
    "llm_upstream": f"{_TURNS_NS}.check_failure_llm_upstream",
    "llm_network": f"{_TURNS_NS}.check_failure_llm_network",
    "output_truncated": f"{_TURNS_NS}.check_failure_output_truncated",
}


def classify_round_failure(exc: BaseException) -> str:
    """Classify an unexpected round failure into a safe, non-leaking reason code."""
    explicit_reason = str(getattr(exc, "failure_reason", "") or "").strip()
    if explicit_reason:
        return explicit_reason

    from src.commands.narrative_quality import NarrativeQualityError
    from src.engine.story import StoryFormatError
    from src.llm.client import OutputTruncatedError

    if isinstance(exc, OutputTruncatedError):
        return "output_truncated"
    if isinstance(exc, StoryFormatError):
        return "story_format"
    if isinstance(exc, NarrativeQualityError):
        return "quality_gate"
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "llm_timeout"

    diag = extract_llm_error_diagnostics(exc)
    codes: frozenset[int] = diag["status_codes"]
    if 402 in codes:
        return "llm_quota"
    if 429 in codes:
        return "llm_rate_limit"
    if codes & _AUTH_HTTP_STATUSES:
        return "llm_auth"
    if codes & _TIMEOUT_HTTP_STATUSES:
        return "llm_timeout"
    if codes & _UPSTREAM_HTTP_STATUSES:
        return "llm_upstream"
    if diag["error_type"] == "TimeoutError":
        return "llm_timeout"

    msg = str(exc or "").lower()
    if "finish_reason=length" in msg or "output_truncated" in msg:
        return "output_truncated"
    if "402" in msg or "insufficient balance" in msg or "insufficient_quota" in msg:
        return "llm_quota"
    if "429" in msg or "rate limit" in msg or "rate_limit" in msg or "too many requests" in msg:
        return "llm_rate_limit"
    if (
        "401" in msg
        or "403" in msg
        or "unauthorized" in msg
        or "invalid api key" in msg
        or "invalid_api_key" in msg
        or "authentication" in msg
    ):
        return "llm_auth"
    if "timed out" in msg or "timeout" in msg or "504" in msg or "524" in msg:
        return "llm_timeout"
    if any(code in msg for code in ("502", "503", "500", "bad gateway", "service unavailable")):
        return "llm_upstream"

    try:
        import aiohttp
        is_client_err = isinstance(exc, aiohttp.ClientError)
    except Exception:
        is_client_err = False
    if (
        is_client_err
        or isinstance(exc, (ConnectionError, OSError))
        or diag["error_type"] in {"ClientConnectorError", "ClientOSError", "ServerDisconnectedError"}
        or "cannot connect" in msg
        or "connection refused" in msg
        or "connection reset" in msg
        or "network" in msg
    ):
        return "llm_network"
    return ""


def format_failure_message(
    language: str | None,
    *,
    stage: str,
    failure_reason: str,
    rolled_back: bool,
    http_status: int | None = None,
) -> str:
    """Resolve a localized, user-facing failure message for a rolled-back or failed turn."""
    lang = language or None
    if not rolled_back:
        if stage in {"check_planner", "rollback"}:
            return t(f"{_TURNS_NS}.round_rollback_failed", lang)
        return t(f"{_TURNS_NS}.failure_post_commit", lang)

    if stage == "check_planner":
        if failure_reason == "llm_upstream" and http_status:
            return t(f"{_TURNS_NS}.check_failure_llm_upstream_status", lang, status=http_status)
        key = _CHECK_FAILURE_KEYS.get(failure_reason)
        if key:
            return t(key, lang)
        return t(f"{_TURNS_NS}.check_failure_generic", lang)

    if failure_reason == "llm_upstream" and http_status:
        return t(f"{_TURNS_NS}.failure_llm_upstream_status", lang, status=http_status)
    key = _ROLLED_BACK_FAILURE_KEYS.get(failure_reason)
    if key:
        return t(key, lang)
    return t(f"{_TURNS_NS}.failure_generic_rolled_back", lang)


def build_round_failure_record(
    instance: Any,
    *,
    stage: str,
    error_code: str,
    message: str,
    failure_reason: str = "",
    rolled_back: bool = True,
    exc: BaseException | None = None,
    details: list[str] | tuple[str, ...] = (),
) -> dict[str, Any]:
    """Create an in-memory round failure diagnostic record for the room."""
    from src.engine.modules import progression_state

    diag = extract_llm_error_diagnostics(exc) if exc is not None else {
        "http_status": None,
        "provider_name": "",
        "model_name": "",
        "upstream_error": "",
        "timeout_seconds": None,
        "error_type": "",
    }
    try:
        round_num = int(progression_state.round_value(instance) or 0)
    except Exception:
        round_num = 0

    clean_details = [
        sanitize_upstream_error(item, max_chars=240)
        for item in details
        if str(item).strip()
    ][:8]

    return {
        "failure_id": uuid4().hex[:12],
        "stage": stage,
        "failure_reason": str(failure_reason or "").strip(),
        "error_code": str(error_code or "ROUND_PROCESSING_FAILED"),
        "message": str(message or "").strip(),
        "rolled_back": bool(rolled_back),
        "round": round_num,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "http_status": diag.get("http_status"),
        "timeout_seconds": diag.get("timeout_seconds"),
        "provider": str(diag.get("provider_name") or "").strip(),
        "model": str(diag.get("model_name") or "").strip(),
        "upstream_summary": str(diag.get("upstream_error") or "").strip(),
        "details": clean_details,
    }


def get_round_failure(instance: Any) -> dict[str, Any] | None:
    """Read the transient round failure diagnostic for a live GameInstance."""
    return get_last_round_failure(instance)


def record_round_failure(instance: Any, record: dict[str, Any] | None) -> dict[str, Any] | None:
    """Attach a transient round failure diagnostic to a live GameInstance."""
    return set_last_round_failure(instance, record)


def clear_round_failure(instance: Any) -> None:
    """Clear any transient round failure diagnostic on a live GameInstance."""
    clear_last_round_failure(instance)


def project_round_failure(
    record: dict[str, Any] | None,
    *,
    viewer_is_gm: bool,
) -> dict[str, Any] | None:
    """Project a room's last round failure safely for GM vs regular players."""
    if not isinstance(record, dict) or not record.get("message"):
        return None
    public: dict[str, Any] = {
        "failure_id": str(record.get("failure_id") or ""),
        "stage": str(record.get("stage") or "narration"),
        "failure_reason": str(record.get("failure_reason") or ""),
        "error_code": str(record.get("error_code") or "ROUND_PROCESSING_FAILED"),
        "message": str(record.get("message") or ""),
        "rolled_back": bool(record.get("rolled_back", True)),
        "round": int(record.get("round") or 0),
        "occurred_at": str(record.get("occurred_at") or ""),
    }
    if record.get("http_status"):
        public["http_status"] = int(record["http_status"])
    if record.get("timeout_seconds"):
        public["timeout_seconds"] = int(record["timeout_seconds"])
    if viewer_is_gm:
        if record.get("provider"):
            public["provider"] = str(record["provider"])
        if record.get("model"):
            public["model"] = str(record["model"])
        if record.get("upstream_summary"):
            public["upstream_summary"] = str(record["upstream_summary"])
        details = record.get("details")
        if isinstance(details, list) and details:
            public["details"] = [str(item) for item in details if str(item).strip()][:8]
    return public
