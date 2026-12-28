"""Safe LLM provider error extraction, redaction, and fallback policy helpers."""

from __future__ import annotations

import asyncio
import html
import json
import re
from typing import Any

import aiohttp

_ALWAYS_SKIP_FALLBACK_HTTP_STATUSES = frozenset({
    401, 402, 403, 404, 408, 429,
    502, 503, 504,
    520, 521, 522, 523, 524,
})

_TOOL_INCOMPATIBLE_HINTS = (
    "tool_choice",
    "function calling",
    "function_call",
    "does not support tools",
    "tools is not supported",
    "tools are not supported",
    "unsupported parameter: 'tools'",
    "unsupported parameter: \"tools\"",
)

_STATUS_PRIORITY: tuple[int, ...] = (
    402, 429, 401, 403, 408, 504, 524, 502, 503, 500, 520, 521, 522, 523, 404,
)

_HTML_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_TRUNCATED_JSON_MSG_RE = re.compile(
    r'"(?:message|detail|msg|reason|error)"\s*:\s*"((?:\\.|[^"\\])+)"',
)

# Conservative secret patterns so upstream relay error echoes never expose credentials.
_REDACT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(authorization\s*[:=]\s*(?:bearer|basic|token|apikey|api-key)\s+)[^\s\"',;}{]+"), r"\1[redacted]"),
    (re.compile(r"(?i)\b((?:bearer|basic|apikey)\s+)[A-Za-z0-9._~+/=-]{6,}"), r"\1[redacted]"),
    (re.compile(r"(?i)\b(x-goog-api-key|x-api-key|api[_-]?key|authorization|access[_-]?token|token)\s*[:=]\s*[\"']?[^\s\"',;}{]{4,}"), r"\1=[redacted]"),
    (re.compile(r"(?i)([?&](?:key|api_key|apikey|x-goog-api-key|token|access_token)=)[^&\s\"']+"), r"\1[redacted]"),
    (re.compile(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@"), r"\1[redacted]@"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "[redacted]"),
    (re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|AIza[0-9A-Za-z_-]{16,}|ghp_[A-Za-z0-9]{16,})\b"), "[redacted]"),
)


class LLMToolCallError(RuntimeError):
    """Provider failure with HTTP facts preserved for application feedback."""

    def __init__(
        self,
        message: str,
        status_codes: frozenset[int],
        *,
        usage: dict[str, Any] | None = None,
        provider_name: str = "",
        model_name: str = "",
        upstream_error: str = "",
        timeout_seconds: float | None = None,
        error_type: str = "",
        http_status: int | None = None,
    ):
        super().__init__(message)
        self.status_codes = status_codes
        self.usage = usage
        self.provider_name = str(provider_name or "").strip()
        self.model_name = str(model_name or "").strip()
        self.upstream_error = sanitize_upstream_error(upstream_error)
        self.timeout_seconds = float(timeout_seconds) if timeout_seconds is not None else None
        self.error_type = str(error_type or "").strip()
        self.http_status = int(http_status) if http_status else None


class LLMRequestError(RuntimeError):
    """RuntimeError subclass carrying safe, structured provider failure facts."""

    def __init__(
        self,
        message: str,
        *,
        status_codes: frozenset[int] = frozenset(),
        provider_name: str = "",
        model_name: str = "",
        upstream_error: str = "",
        timeout_seconds: float | None = None,
        error_type: str = "",
        http_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_codes = frozenset(status_codes)
        self.provider_name = str(provider_name or "").strip()
        self.model_name = str(model_name or "").strip()
        self.upstream_error = sanitize_upstream_error(upstream_error)
        self.timeout_seconds = float(timeout_seconds) if timeout_seconds is not None else None
        self.error_type = str(error_type or "").strip()
        self.http_status = int(http_status) if http_status else None


def build_llm_request_error(
    message: str,
    provider: Any,
    last_error: BaseException | None,
    status_codes: set[int] | frozenset[int],
    timeout_seconds: float,
) -> LLMRequestError:
    """Construct an LLMRequestError from the terminal provider failure."""
    api_key = str(getattr(provider, "api_key", "") or "") if provider else ""
    http_status: int | None = None
    if isinstance(last_error, aiohttp.ClientResponseError):
        http_status = int(last_error.status or 0) or None
        raw_upstream = getattr(last_error, "message", "")
    else:
        raw_upstream = str(last_error or "")
    upstream = sanitize_upstream_error(raw_upstream, secret_values=(api_key,) if api_key else ())
    timeout = timeout_seconds if isinstance(last_error, (TimeoutError, asyncio.TimeoutError)) else None
    return LLMRequestError(
        message,
        status_codes=frozenset(status_codes),
        provider_name=getattr(provider, "provider_name", "") if provider else "",
        model_name=getattr(provider, "model_name", "") if provider else "",
        upstream_error=upstream,
        timeout_seconds=timeout,
        error_type=type(last_error).__name__ if last_error is not None else "",
        http_status=http_status,
    )


def record_tool_failure_diag(
    diag: dict[str, Any],
    status_codes: set[int],
    exc: Exception,
    provider: Any,
    timeout_seconds: float,
) -> str:
    """Replace tool-call diagnostic fields from the latest exception so providers never cross-contaminate."""
    reason = type(exc).__name__
    api_key = str(getattr(provider, "api_key", "") or "") if provider is not None else ""
    secrets = (api_key,) if api_key else ()
    diag.clear()
    if provider is not None:
        diag["provider_name"] = getattr(provider, "provider_name", "")
        diag["model_name"] = getattr(provider, "model_name", "")
    diag["error_type"] = reason
    diag["timeout_seconds"] = None
    diag["upstream_error"] = ""
    diag["http_status"] = None

    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        diag["timeout_seconds"] = timeout_seconds
    elif isinstance(exc, aiohttp.ClientResponseError):
        status_codes.add(exc.status)
        reason = f"HTTP {exc.status}"
        diag["http_status"] = int(exc.status)
        diag["upstream_error"] = sanitize_upstream_error(exc.message, secret_values=secrets)
    elif isinstance(exc, (aiohttp.ClientConnectionError, aiohttp.ServerDisconnectedError, ConnectionError)):
        diag["upstream_error"] = sanitize_upstream_error(str(exc), secret_values=secrets)
    return reason


def should_skip_tool_json_fallback(exc: BaseException | None) -> bool:
    """Return True when native tool failure is transport/upstream rather than tool incompatibility."""
    if exc is None:
        return False
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return True
    if isinstance(
        exc,
        (
            aiohttp.ClientConnectionError,
            aiohttp.ServerDisconnectedError,
            ConnectionError,
            OSError,
        ),
    ):
        return True
    if isinstance(exc, aiohttp.ClientResponseError):
        status = int(exc.status or 0)
        if status in _ALWAYS_SKIP_FALLBACK_HTTP_STATUSES:
            return True
        if status == 500:
            body = str(getattr(exc, "message", "") or "").lower()
            if any(hint in body for hint in _TOOL_INCOMPATIBLE_HINTS):
                return False
            return True
    return False


def _extract_json_error_text(raw: str) -> str:
    try:
        parsed = json.loads(raw)
    except Exception:
        match = _TRUNCATED_JSON_MSG_RE.search(raw)
        if match:
            try:
                return json.loads(f'"{match.group(1)}"').strip()
            except Exception:
                return match.group(1).strip()
        return ""
    if not isinstance(parsed, dict):
        return ""

    parts: list[str] = []
    err = parsed.get("error")
    if isinstance(err, dict):
        msg = str(err.get("message") or err.get("detail") or "").strip()
        code = str(err.get("code") or err.get("type") or "").strip()
        if msg:
            parts.append(msg)
        if code and code.lower() not in msg.lower():
            parts.append(f"[{code}]")
    elif isinstance(err, str) and err.strip():
        parts.append(err.strip())

    if not parts:
        for key in ("message", "detail", "msg", "reason"):
            val = parsed.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
                break
    return " ".join(parts).strip()


def sanitize_upstream_error(
    raw: Any,
    *,
    secret_values: tuple[str, ...] = (),
    max_chars: int = 200,
) -> str:
    """Extract a short, credential-free diagnostic summary from an upstream error payload."""
    text = str(raw or "").strip()
    if not text:
        return ""

    if text.startswith("{"):
        extracted = _extract_json_error_text(text)
        if extracted:
            text = extracted
    elif "<html" in text.lower() or "<!doctype" in text.lower():
        title_match = _HTML_TITLE_RE.search(text)
        if title_match and title_match.group(1).strip():
            text = html.unescape(title_match.group(1).strip())
        else:
            text = html.unescape(_HTML_TAG_RE.sub(" ", text))

    for secret in secret_values:
        token = str(secret or "").strip()
        if len(token) >= 4 and token in text:
            text = text.replace(token, "[redacted]")

    for pattern, repl in _REDACT_PATTERNS:
        text = pattern.sub(repl, text)

    text = _WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > max_chars:
        text = text[: max_chars - 1].rstrip() + "…"
    return text


def _pick_deterministic_status(explicit_status: int | None, status_codes: set[int]) -> int | None:
    if explicit_status and explicit_status > 0:
        return explicit_status
    if not status_codes:
        return None
    for code in _STATUS_PRIORITY:
        if code in status_codes:
            return code
    return max(status_codes)


def extract_llm_error_diagnostics(exc: BaseException) -> dict[str, Any]:
    """Walk an exception chain and collect safe provider/HTTP/timeout metadata."""
    status_codes: set[int] = set()
    explicit_status: int | None = None
    provider_name = ""
    model_name = ""
    upstream_error = ""
    timeout_seconds: float | None = None
    error_type = ""

    current: BaseException | None = exc
    seen: set[int] = set()
    for _ in range(6):
        if current is None or id(current) in seen:
            break
        seen.add(id(current))

        if not error_type:
            et = str(getattr(current, "error_type", "") or "").strip()
            if et:
                error_type = et

        if not provider_name:
            provider_name = str(getattr(current, "provider_name", "") or "").strip()
        if not model_name:
            model_name = str(getattr(current, "model_name", "") or "").strip()
        if timeout_seconds is None:
            raw_timeout = getattr(current, "timeout_seconds", None)
            if isinstance(raw_timeout, (int, float)) and raw_timeout > 0:
                timeout_seconds = float(raw_timeout)
        if explicit_status is None:
            raw_http = getattr(current, "http_status", None)
            if isinstance(raw_http, int) and raw_http > 0:
                explicit_status = raw_http

        codes = getattr(current, "status_codes", None)
        if codes:
            for code in codes:
                try:
                    c = int(code)
                except (TypeError, ValueError):
                    continue
                if c > 0:
                    status_codes.add(c)

        if isinstance(current, aiohttp.ClientResponseError):
            code = int(current.status or 0)
            if code > 0:
                status_codes.add(code)
                if explicit_status is None:
                    explicit_status = code
            if not upstream_error:
                upstream_error = sanitize_upstream_error(getattr(current, "message", ""))
            if not error_type:
                error_type = "ClientResponseError"

        if not upstream_error:
            raw_up = getattr(current, "upstream_error", "")
            if raw_up:
                upstream_error = sanitize_upstream_error(raw_up)

        if isinstance(current, (TimeoutError, asyncio.TimeoutError)) and not error_type:
            error_type = "TimeoutError"
        elif isinstance(
            current,
            (aiohttp.ClientConnectionError, aiohttp.ServerDisconnectedError, ConnectionError),
        ):
            if not error_type:
                error_type = type(current).__name__
            if not upstream_error:
                upstream_error = sanitize_upstream_error(str(current))

        current = current.__cause__ or current.__context__

    return {
        "status_codes": frozenset(status_codes),
        "http_status": _pick_deterministic_status(explicit_status, status_codes),
        "provider_name": provider_name,
        "model_name": model_name,
        "upstream_error": upstream_error,
        "timeout_seconds": int(round(timeout_seconds)) if timeout_seconds is not None else None,
        "error_type": error_type or type(exc).__name__,
    }
