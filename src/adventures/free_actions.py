"""Bounded, adjudicated free-action world-fact proposals (R3b-4).

主计划 ADVENTURE_MODULE_COMPLETION_PLAN §8.4：玩家经营酒馆、接受模组外委托等
偏离主线的行动，其本局后果必须由 GM 裁定后经权威 ``apply_world_ops`` 落盘；
源文不变、不自动完成或关闭任何 active 节点、不推进进度。本模块只负责提案
校验与 op 构造，不直接写实例状态，属于 ``src.adventures`` core 包。
"""

from __future__ import annotations

import re
from typing import Any

MAX_FREE_ACTION_FACTS = 16
MAX_FACT_KEY_CHARS = 120
MAX_FACT_VALUE_CHARS = 2000

_FACT_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")
_VISIBILITIES = ("public", "gm")


class FreeActionError(ValueError):
    """A free-action consequence proposal was invalid: fail closed."""


def _bounded_value(value: Any, label: str) -> Any:
    if isinstance(value, (str, int, float, bool)) or value is None:
        encoded = str(value) if isinstance(value, str) else repr(value)
        if len(encoded) > MAX_FACT_VALUE_CHARS:
            raise FreeActionError(f"{label} exceeds {MAX_FACT_VALUE_CHARS} characters")
        return value
    if isinstance(value, list) and len(value) <= 16:
        return [_bounded_value(item, label) for item in value]
    if isinstance(value, dict) and len(value) <= 16:
        return {
            str(key): _bounded_value(item, label)
            for key, item in value.items()
            if isinstance(key, str) and len(key) <= 120
        }
    raise FreeActionError(f"{label} has an unsupported value type")


def normalize_free_action_facts(raw: Any) -> list[dict[str, Any]]:
    """Validate and normalize a bounded batch of adjudicated `set_fact` facts."""

    if not isinstance(raw, list) or not raw or len(raw) > MAX_FREE_ACTION_FACTS:
        raise FreeActionError(
            f"facts must be a non-empty array of at most {MAX_FREE_ACTION_FACTS} entries"
        )
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        label = f"facts[{index}]"
        if not isinstance(entry, dict) or set(entry) - {"key", "value", "visibility"}:
            raise FreeActionError(f"{label} has invalid fields")
        key = str(entry.get("key") or "")
        if not _FACT_KEY_RE.fullmatch(key):
            raise FreeActionError(f"{label}.key is invalid: {key!r}")
        if key in seen:
            raise FreeActionError(f"{label}.key is duplicated: {key!r}")
        seen.add(key)
        visibility = str(entry.get("visibility") or "gm")
        if visibility not in _VISIBILITIES:
            raise FreeActionError(f"{label}.visibility is invalid: {visibility!r}")
        if "value" not in entry:
            raise FreeActionError(f"{label}.value is required")
        out.append({
            "key": key,
            "value": _bounded_value(entry["value"], f"{label}.value"),
            "visibility": visibility,
        })
    return out


def free_action_world_ops(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert normalized free-action facts into the single authority's `set_fact` ops."""

    return [
        {"op": "set_fact", "key": item["key"], "value": item["value"],
         "visibility": item["visibility"]}
        for item in normalize_free_action_facts(facts)
    ]


__all__ = [
    "MAX_FACT_KEY_CHARS",
    "MAX_FACT_VALUE_CHARS",
    "MAX_FREE_ACTION_FACTS",
    "FreeActionError",
    "free_action_world_ops",
    "normalize_free_action_facts",
]
