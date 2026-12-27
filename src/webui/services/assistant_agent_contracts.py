"""Shared pure contracts and helper utilities for DF Agent tools and runtime.

This leaf module breaks circular imports between ``assistant_agent`` (the runtime)
and tool-definition modules such as ``assistant_agent_application`` and
``assistant_agent_knowledge``. It depends only on ``src.application_actions`` and
``src.runtime_diagnostics``, never on the runtime or service implementations.
"""
from __future__ import annotations

import re
from typing import Any

from src.application_actions import ApplicationAction as AgentTool, _digest
from src.runtime_diagnostics import redact_runtime_log_text

_PUBLIC_BUDGET_FIELDS = frozenset({
    "max_tokens", "total_tokens", "input_tokens", "output_tokens",
    "used_tokens", "token_budget", "known_input_tokens",
    "known_output_tokens", "known_reasoning_tokens",
    "narrative_max_tokens", "character_gen_max_tokens", "summary_max_tokens",
    "brief_max_tokens", "analysis_max_tokens", "text_gen_max_tokens",
    "assistant_agent_max_tokens", "assistant_agent_task_max_tokens",
})
_CREDENTIAL_KEY_RE = re.compile(
    r"password|api.?key|token|credential|authorization|secret_key", re.I
)
_LOG_QUERY_MARKERS = (
    "检查运行日志", "分析运行日志", "查看运行日志", "检查日志", "分析日志", "排查日志", "日志报错", "控制台报错",
    "check runtime log", "analyze runtime log", "diagnose runtime log", "troubleshoot log",
    "実行ログ",
)


def wants_runtime_log_context(question: Any) -> bool:
    """True when the user explicitly asks to inspect or diagnose runtime logs."""
    normalized = str(question or "").replace("\x00", "").strip()[:8000].lower()
    return any(marker in normalized for marker in _LOG_QUERY_MARKERS)


def obj(properties=None, required=()):
    return {
        "type": "object",
        "properties": properties or {},
        "required": list(required),
        "additionalProperties": False,
    }


def string(limit=200, choices=None, minimum=0):
    return {
        "type": "string",
        "maxLength": limit,
        "minLength": minimum,
        **({"enum": list(choices)} if choices else {}),
    }


def safe_data(value: Any) -> Any:
    """Exclude credential fields from observations, task cards and receipts."""
    if isinstance(value, dict):
        return {
            str(k): safe_data(v)
            for k, v in value.items()
            if (str(k) in _PUBLIC_BUDGET_FIELDS and type(v) in {int, float})
            or not _CREDENTIAL_KEY_RE.search(str(k))
        }
    if isinstance(value, list):
        return [safe_data(v) for v in value]
    if isinstance(value, str):
        return redact_runtime_log_text(value)
    return value


def coded_error(exc_cls: type[Exception], code: str, message: str) -> Exception:
    """Attach a machine-readable error code to a standard ValueError/PermissionError."""
    err = exc_cls(message)
    setattr(err, "code", code)
    return err


__all__ = [
    "AgentTool", "_LOG_QUERY_MARKERS", "_digest", "coded_error",
    "obj", "safe_data", "string", "wants_runtime_log_context",
]
