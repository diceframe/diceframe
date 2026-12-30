"""In-combat narrative transcript: bounded speech, AI lines and GM beats.

This slot is a narrative workspace, not a mechanics record.  It is reset when a
combat starts, cleared after the ending archive is packaged, and must never be
used as a ledger or public story log.
"""

from __future__ import annotations

from collections.abc import Collection
from copy import deepcopy
from typing import Any

from src.engine import module_hooks
from src.engine.module_state import ModuleStateSpec, get_module_state, register_module_state

MODULE_NAME = "combat_transcript"
SCHEMA_VERSION = 1
MAX_ENTRIES = 80
MAX_LINE_CHARS = 500
MAX_TOTAL_CHARS = 8000
MAX_CONTEXT_ENTRIES = 12
MAX_CONTEXT_CHARS = 1000
MAX_ALLY_LINE_CHARS = 160
MAX_ALLY_LINE_SENTENCES = 2
MAX_BEAT_NARRATION_CHARS = 200
MAX_BEAT_CALLS_PER_COMBAT = 8
KINDS = frozenset({"speech", "ally_line", "gm_narration"})

_VISIBLE_FIELDS = ("seq", "speaker_id", "speaker_name", "kind", "text", "round")


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "entries": [],
        "beat_calls": 0,
        "beat_round": 0,
    }


def _positive_int(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


def _clean_entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "")
    text = str(raw.get("text") or "").strip()
    speaker_id = str(raw.get("speaker_id") or "").strip()
    if kind not in KINDS or not text or not speaker_id:
        return None
    return {
        "seq": _positive_int(raw.get("seq")),
        "round": _positive_int(raw.get("round")),
        "turn_index": _positive_int(raw.get("turn_index")),
        "speaker_id": speaker_id,
        "speaker_name": str(raw.get("speaker_name") or speaker_id).strip() or speaker_id,
        "kind": kind,
        "text": text[:MAX_LINE_CHARS],
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if raw.get("schema_version") != SCHEMA_VERSION:
        return raw
    entries = raw.get("entries")
    cleaned = [entry for item in entries if (entry := _clean_entry(item))] if isinstance(entries, list) else []
    raw["entries"] = cleaned
    raw["beat_calls"] = _positive_int(raw.get("beat_calls"))
    raw["beat_round"] = _positive_int(raw.get("beat_round"))
    return raw


def _slot(instance: Any) -> dict[str, Any]:
    return get_module_state(instance, MODULE_NAME)


def entries(instance: Any) -> list[dict[str, Any]]:
    return deepcopy(_slot(instance)["entries"])


def _trim(slot: dict[str, Any]) -> None:
    rows = slot["entries"]
    total = sum(len(str(row.get("text") or "")) for row in rows)
    while len(rows) > MAX_ENTRIES or (total > MAX_TOTAL_CHARS and len(rows) > 1):
        removed = rows.pop(0)
        total -= len(str(removed.get("text") or ""))


def append_line(
    instance: Any,
    *,
    speaker_id: str,
    speaker_name: str,
    kind: str,
    text: str,
    round_number: int = 0,
    turn_index: int = 0,
) -> dict[str, Any] | None:
    speaker_id = str(speaker_id or "").strip()
    kind = str(kind or "")
    clean_text = str(text or "").strip()[:MAX_LINE_CHARS]
    if not speaker_id or not clean_text or kind not in KINDS:
        return None
    slot = _slot(instance)
    rows = slot["entries"]
    next_seq = max((_positive_int(row.get("seq")) for row in rows), default=0) + 1
    row = {
        "seq": next_seq,
        "round": _positive_int(round_number),
        "turn_index": _positive_int(turn_index),
        "speaker_id": speaker_id,
        "speaker_name": str(speaker_name or "").strip() or speaker_id,
        "kind": kind,
        "text": clean_text,
    }
    rows.append(row)
    _trim(slot)
    return deepcopy(row)


def reset_for_combat(instance: Any) -> None:
    slot = _slot(instance)
    slot["entries"] = []
    slot["beat_calls"] = 0
    slot["beat_round"] = 0


def clear(instance: Any) -> None:
    reset_for_combat(instance)


def recent(
    instance: Any,
    *,
    kinds: Collection[str] | None = None,
    max_entries: int = MAX_CONTEXT_ENTRIES,
    max_chars: int = MAX_CONTEXT_CHARS,
) -> list[dict[str, Any]]:
    wanted = set(kinds) if kinds is not None else None
    rows = _slot(instance)["entries"]
    picked: list[dict[str, Any]] = []
    used = 0
    for row in reversed(rows):
        if len(picked) >= max_entries:
            break
        if wanted is not None and row.get("kind") not in wanted:
            continue
        text = str(row.get("text") or "")
        if used + len(text) > max_chars and picked:
            break
        if len(text) > max_chars and not picked:
            return [{
                "speaker": str(row.get("speaker_name") or ""),
                "kind": str(row.get("kind") or ""),
                "text": text[:max_chars],
            }]
        picked.append({
            "speaker": str(row.get("speaker_name") or ""),
            "kind": str(row.get("kind") or ""),
            "text": text,
        })
        used += len(text)
    picked.reverse()
    return picked


def visible(instance: Any) -> list[dict[str, Any]]:
    return [
        {key: deepcopy(row.get(key)) for key in _VISIBLE_FIELDS}
        for row in _slot(instance)["entries"]
    ]


def has_ally_line(instance: Any, speaker_id: str, round_number: int, turn_index: int) -> bool:
    return any(
        row.get("kind") == "ally_line"
        and row.get("speaker_id") == speaker_id
        and _positive_int(row.get("round")) == _positive_int(round_number)
        and _positive_int(row.get("turn_index")) == _positive_int(turn_index)
        for row in _slot(instance)["entries"]
    )


def beat_available(
    instance: Any,
    round_number: int,
    *,
    max_per_combat: int = MAX_BEAT_CALLS_PER_COMBAT,
) -> bool:
    slot = _slot(instance)
    return (
        _positive_int(slot.get("beat_calls")) < max_per_combat
        and _positive_int(slot.get("beat_round")) != _positive_int(round_number)
    )


def record_beat_call(instance: Any, round_number: int) -> None:
    slot = _slot(instance)
    slot["beat_calls"] = _positive_int(slot.get("beat_calls")) + 1
    slot["beat_round"] = _positive_int(round_number)


def _on_instance_reset(instance: Any) -> None:
    clear(instance)


def _on_round_abort(instance: Any) -> bool:
    clear(instance)
    return False


def _on_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    del entry, target_round, source
    clear(instance)


SPEC = ModuleStateSpec(
    name=MODULE_NAME, schema_version=SCHEMA_VERSION, fresh=fresh, ensure=ensure,
)
register_module_state(SPEC)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _on_instance_reset)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _on_round_abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _on_round_rewind)
