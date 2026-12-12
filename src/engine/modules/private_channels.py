"""Private messages and public table talk as a persisted module slot."""

from __future__ import annotations

from typing import Any

from src.engine.contracts import TableTalkExchange, TableUtterance
from src.engine import module_hooks
from src.engine.module_state import ModuleStateSpec, get_module_state, register_module_state

MODULE_NAME = "private_channels"
SCHEMA_VERSION = 1
MAX_UTTERANCES = 200


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "private_log": {},
        "table_talk": [],
        "appeal_counts": {},
        "utterances": [],
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if raw.get("schema_version") != SCHEMA_VERSION:
        return raw
    if not isinstance(raw.get("private_log"), dict):
        raw["private_log"] = {}
    if not isinstance(raw.get("table_talk"), list):
        raw["table_talk"] = []
    if not isinstance(raw.get("appeal_counts"), dict):
        raw["appeal_counts"] = {}
    # Additive field: an older save simply has no spoken lines yet. Bumping
    # SCHEMA_VERSION would make ``ensure`` return the old slot untouched, which
    # is the opposite of what an additive key needs.
    if not isinstance(raw.get("utterances"), list):
        raw["utterances"] = []
    # Preserve the old decode filter and limit without breaking live aliases.
    raw["table_talk"][:] = [
        item for item in raw["table_talk"]
        if isinstance(item, dict) and item.get("visibility") == "party"
    ][-50:]
    raw["utterances"][:] = [
        item for item in raw["utterances"] if isinstance(item, dict)
    ][-MAX_UTTERANCES:]
    return raw


def private_log(instance: Any) -> dict[str, list[dict[str, Any]]]:
    return get_module_state(instance, MODULE_NAME)["private_log"]


def replace_private_log(instance: Any, value: Any) -> None:
    get_module_state(instance, MODULE_NAME)["private_log"] = value if isinstance(value, dict) else {}


def table_talk(instance: Any) -> list[TableTalkExchange]:
    return get_module_state(instance, MODULE_NAME)["table_talk"]


def replace_table_talk(instance: Any, value: Any) -> None:
    get_module_state(instance, MODULE_NAME)["table_talk"] = value if isinstance(value, list) else []


def remove_table_talk_exchange(instance: Any, exchange_id: str) -> None:
    """Undo a failed append/save while retaining the existing list object."""
    entries = table_talk(instance)
    entries[:] = [item for item in entries if item.get("id") != exchange_id]


def utterances(instance: Any) -> list[TableUtterance]:
    slot = get_module_state(instance, MODULE_NAME)
    if not isinstance(slot.get("utterances"), list):
        slot["utterances"] = []
    return slot["utterances"]


def append_utterance(
    instance: Any, utterance: TableUtterance, *, limit: int = MAX_UTTERANCES,
) -> None:
    """Append one spoken line, keeping the store bounded.

    Speech never touches turn state: callers do not need the round lock, and a
    line spoken while a round is generating must survive that round's commit.
    """
    entries = utterances(instance)
    entries.append(utterance)
    if len(entries) > limit:
        del entries[:-limit]


def remove_utterance(instance: Any, utterance_id: str) -> None:
    """Undo a failed append/save while retaining the existing list object."""
    entries = utterances(instance)
    entries[:] = [item for item in entries if item.get("id") != utterance_id]


def capture_speech(instance: Any) -> list[Any] | None:
    """The live ``utterances`` list object, for ``restore_speech``."""
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return None
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return None
    entries = slot.get("utterances")
    return entries if isinstance(entries, list) else None


def restore_speech(instance: Any, captured: list[Any] | None) -> None:
    """Put back the spoken lines a staged aggregate replaced ``modules`` over.

    A line spoken while the GM is planning belongs to that round's commit, not
    to the plan: the plan was made without it and must not roll it back. Only
    this one list is preserved — ``private_log`` and ``table_talk`` stay in the
    published copy, because those are legitimate planning output.
    """
    if captured is None:
        return
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return
    slot["utterances"] = captured


def appeal_counts(instance: Any) -> dict[str, int]:
    slot = get_module_state(instance, MODULE_NAME)
    if not isinstance(slot.get("appeal_counts"), dict):
        slot["appeal_counts"] = {}
    return slot["appeal_counts"]


def round_appeal_count(instance: Any, round_number: int, actor_uid: str) -> int:
    key = f"{int(round_number)}:{actor_uid}"
    return int(appeal_counts(instance).get(key, 0) or 0)


def increment_round_appeal_count(instance: Any, round_number: int, actor_uid: str, delta: int = 1) -> int:
    counts = appeal_counts(instance)
    key = f"{int(round_number)}:{actor_uid}"
    next_val = max(0, int(counts.get(key, 0) or 0) + int(delta))
    counts[key] = next_val
    # Keep bounded map size across long campaigns
    if len(counts) > 64:
        for old_key in list(counts.keys())[:-48]:
            counts.pop(old_key, None)
    return next_val


def reset(instance: Any) -> None:
    private_log(instance).clear()
    table_talk(instance).clear()
    appeal_counts(instance).clear()
    utterances(instance).clear()


def read_state(instance: Any, kind: str) -> Any:
    if kind == module_hooks.PRIVATE_LOG:
        return private_log(instance)
    if kind == module_hooks.TABLE_TALK:
        return table_talk(instance)
    if kind == module_hooks.TABLE_SPEECH:
        return utterances(instance)
    return None


SPEC = ModuleStateSpec(name=MODULE_NAME, schema_version=SCHEMA_VERSION, fresh=fresh, ensure=ensure)
register_module_state(SPEC)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, reset)
module_hooks.register(module_hooks.STATE_READ, MODULE_NAME, read_state)
