"""Persisted chronicle utilities: pinned memories, one-shot director steer, and party backstory.

Ruleset-agnostic narrative helpers owned by a dedicated module slot so
``narrative_notes`` v2 keeps its exact migration contract.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import re
from typing import Any
from uuid import uuid4
from weakref import WeakKeyDictionary

from src.engine import module_hooks
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    register_module_state,
)

MODULE_NAME = "table_chronicle"
SCHEMA_VERSION = 1

PIN_TOKEN_CAP = 1200
MAX_PIN_TEXT_CHARS = 1200
MAX_PINS = 24
MAX_DIRECTOR_TEXT_CHARS = 320
MAX_PARTY_BACKSTORY_CHARS = 800

DIRECTOR_PRESETS = frozenset({
    "combat",
    "twist",
    "social",
    "clue",
    "respite",
    "windfall",
})

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_CONTEXT_TRACES: WeakKeyDictionary[Any, dict[str, Any]] = WeakKeyDictionary()
_FALLBACK_CONTEXT_TRACES: dict[str, dict[str, Any]] = {}
_MAX_FALLBACK_TRACES = 64


def _trace_fallback_key(instance: Any) -> str:
    game_key = str(getattr(instance, "game_key", "") or "").strip()
    return f"gk:{game_key}" if game_key else f"id:{id(instance)}"


def estimate_tokens(text: str) -> int:
    """Fast CJK-aware token estimate for pin budget and context trace."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return 0
    cjk_count = len(_CJK_RE.findall(cleaned))
    non_cjk = len(cleaned) - cjk_count
    return max(1, cjk_count + (non_cjk + 3) // 4)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "pinned_memories": [],
        "director_steer": None,
        "party_backstory": "",
        "party_backstory_by": "",
        "party_backstory_at": "",
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if raw.get("schema_version") != SCHEMA_VERSION:
        return raw
    if not isinstance(raw.get("pinned_memories"), list):
        raw["pinned_memories"] = []
    steer = raw.get("director_steer")
    if steer is not None and not isinstance(steer, dict):
        raw["director_steer"] = None
    for key in ("party_backstory", "party_backstory_by", "party_backstory_at"):
        if not isinstance(raw.get(key), str):
            raw[key] = ""
    return raw


def require_writable(instance: Any) -> None:
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return
    if slot.get("schema_version") != SCHEMA_VERSION:
        raise ModuleStateError(f"unsupported table_chronicle module schema: {slot.get('schema_version')!r}")


def pinned_memories(instance: Any) -> list[dict[str, Any]]:
    slot = get_module_state(instance, MODULE_NAME)
    pins = slot.get("pinned_memories")
    return [dict(item) for item in pins if isinstance(item, dict) and item.get("text")] if isinstance(pins, list) else []


def total_pin_tokens(instance: Any) -> int:
    return sum(int(item.get("tokens") or estimate_tokens(str(item.get("text") or ""))) for item in pinned_memories(instance))


def add_pin(instance: Any, *, text: str, round_num: int = 0, created_by: str = "") -> dict[str, Any]:
    require_writable(instance)
    cleaned = str(text or "").strip()[:MAX_PIN_TEXT_CHARS]
    if not cleaned:
        raise ValueError("pin text must not be empty")
    slot = get_module_state(instance, MODULE_NAME)
    pins = slot["pinned_memories"]
    if len(pins) >= MAX_PINS:
        raise ValueError("pin_limit_reached")
    tokens = estimate_tokens(cleaned)
    used = sum(int(item.get("tokens") or estimate_tokens(str(item.get("text") or ""))) for item in pins if isinstance(item, dict))
    if used + tokens > PIN_TOKEN_CAP:
        raise ValueError("pin_budget_exceeded")
    row = {
        "id": f"pin_{uuid4().hex[:10]}",
        "round": max(0, int(round_num or 0)),
        "text": cleaned,
        "tokens": tokens,
        "created_by": str(created_by or "")[:64],
        "created_at": _now_iso(),
    }
    pins.append(row)
    return dict(row)


def remove_pin(instance: Any, pin_id: str) -> bool:
    require_writable(instance)
    target = str(pin_id or "").strip()
    if not target:
        return False
    slot = get_module_state(instance, MODULE_NAME)
    pins = slot["pinned_memories"]
    before = len(pins)
    slot["pinned_memories"] = [item for item in pins if not (isinstance(item, dict) and item.get("id") == target)]
    return len(slot["pinned_memories"]) < before


def director_steer(instance: Any) -> dict[str, Any] | None:
    slot = get_module_state(instance, MODULE_NAME)
    steer = slot.get("director_steer")
    return dict(steer) if isinstance(steer, dict) and (steer.get("preset") or steer.get("text")) else None


def arm_director_steer(
    instance: Any,
    *,
    preset: str = "",
    text: str = "",
    armed_by: str = "",
) -> dict[str, Any]:
    require_writable(instance)
    preset_clean = str(preset or "").strip().lower()
    if preset_clean and preset_clean not in DIRECTOR_PRESETS:
        raise ValueError(f"unsupported director preset: {preset_clean}")
    text_clean = str(text or "").strip()[:MAX_DIRECTOR_TEXT_CHARS]
    if not preset_clean and not text_clean:
        raise ValueError("director steer requires preset or text")
    payload = {
        "preset": preset_clean,
        "text": text_clean,
        "armed_by": str(armed_by or "")[:64],
        "armed_at": _now_iso(),
    }
    get_module_state(instance, MODULE_NAME)["director_steer"] = payload
    return dict(payload)


def clear_director_steer(instance: Any) -> bool:
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    was_armed = slot.get("director_steer") is not None
    slot["director_steer"] = None
    return was_armed


def consume_director_steer(instance: Any) -> dict[str, Any] | None:
    steer = director_steer(instance)
    if steer is not None:
        clear_director_steer(instance)
    return steer


def party_backstory_view(instance: Any) -> dict[str, str]:
    slot = get_module_state(instance, MODULE_NAME)
    return {
        "text": str(slot.get("party_backstory") or ""),
        "updated_by": str(slot.get("party_backstory_by") or ""),
        "updated_at": str(slot.get("party_backstory_at") or ""),
    }


def set_party_backstory(instance: Any, *, text: str, updated_by: str = "") -> dict[str, str]:
    require_writable(instance)
    cleaned = str(text or "").strip()[:MAX_PARTY_BACKSTORY_CHARS]
    slot = get_module_state(instance, MODULE_NAME)
    slot["party_backstory"] = cleaned
    slot["party_backstory_by"] = str(updated_by or "")[:64]
    slot["party_backstory_at"] = _now_iso() if cleaned else ""
    return party_backstory_view(instance)


def record_context_trace(instance: Any, trace: dict[str, Any]) -> None:
    copied = deepcopy(trace)
    try:
        _CONTEXT_TRACES[instance] = copied
    except TypeError:
        key = _trace_fallback_key(instance)
        _FALLBACK_CONTEXT_TRACES.pop(key, None)
        _FALLBACK_CONTEXT_TRACES[key] = copied
        while len(_FALLBACK_CONTEXT_TRACES) > _MAX_FALLBACK_TRACES:
            _FALLBACK_CONTEXT_TRACES.pop(next(iter(_FALLBACK_CONTEXT_TRACES)), None)


def last_context_trace(instance: Any) -> dict[str, Any] | None:
    try:
        trace = _CONTEXT_TRACES.get(instance)
    except TypeError:
        trace = _FALLBACK_CONTEXT_TRACES.get(_trace_fallback_key(instance))
    return deepcopy(trace) if isinstance(trace, dict) else None


def projection(instance: Any, *, is_gm: bool) -> dict[str, Any]:
    pins = pinned_memories(instance)
    steer = director_steer(instance)
    return {
        "pins": pins,
        "pin_tokens": sum(int(item.get("tokens") or 0) for item in pins),
        "pin_token_cap": PIN_TOKEN_CAP,
        "party_backstory": party_backstory_view(instance),
        "director": (
            {"armed": True, **steer}
            if (steer and is_gm)
            else {"armed": bool(steer)}
        ),
        "has_context_trace": bool(is_gm and last_context_trace(instance)),
    }


SPEC = ModuleStateSpec(name=MODULE_NAME, schema_version=SCHEMA_VERSION, fresh=fresh, ensure=ensure)
register_module_state(SPEC)


def _reset(instance: Any) -> None:
    require_writable(instance)
    get_module_state(instance, MODULE_NAME).update(fresh())
    try:
        _CONTEXT_TRACES.pop(instance, None)
    except TypeError:
        _FALLBACK_CONTEXT_TRACES.pop(_trace_fallback_key(instance), None)


def _read_state(instance: Any, kind: str) -> Any:
    if kind == module_hooks.TABLE_CHRONICLE_CONTEXT:
        return {
            "party_backstory": party_backstory_view(instance)["text"].strip(),
            "pinned_memories": pinned_memories(instance),
            "director_steer": director_steer(instance),
        }
    if kind == module_hooks.TABLE_CHRONICLE_PROJECTION_GM:
        return projection(instance, is_gm=True)
    if kind == module_hooks.TABLE_CHRONICLE_PROJECTION_PLAYER:
        return projection(instance, is_gm=False)
    return None


def _record_state(instance: Any, kind: str, value: Any) -> None:
    if kind == module_hooks.TABLE_CHRONICLE_TRACE and isinstance(value, dict):
        record_context_trace(instance, value)


def _on_round_commit(instance: Any, _entry: Any, _pre: Any) -> None:
    consume_director_steer(instance)


module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _reset)
module_hooks.register(module_hooks.STATE_READ, MODULE_NAME, _read_state)
module_hooks.register(module_hooks.STATE_RECORD, MODULE_NAME, _record_state)
module_hooks.register(module_hooks.ROUND_COMMIT, MODULE_NAME, _on_round_commit)
