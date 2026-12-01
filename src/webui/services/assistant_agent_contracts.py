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


__all__ = ["AgentTool", "_digest", "obj", "safe_data", "string"]
