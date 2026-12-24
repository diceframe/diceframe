"""Private messages and public table talk as a persisted module slot."""

from __future__ import annotations

from typing import Any

from src.engine.contracts import TableTalkExchange, TableUtterance
from src.engine import module_hooks
from src.engine.module_state import (
    ModuleStateError, ModuleStateSpec, get_module_state, register_module_state,
)

MODULE_NAME = "private_channels"
SCHEMA_VERSION = 1
MAX_UTTERANCES = 200

# Speech ordering lives inside the same slot as the lines themselves. It is a
# cursor, not a count: numbers are handed out once and never reused, so a reader
# that saw sequence N can always ask for "everything after N" and never miss a
# line to a reissued number.
SPEECH_SEQUENCE_KEY = "next_seq"


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "private_log": {},
        "table_talk": [],
        "appeal_counts": {},
        "utterances": [],
        SPEECH_SEQUENCE_KEY: 1,
    }


def _is_sequence(value: Any) -> bool:
    """A usable sequence number: a positive int, and not a bool."""

    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _sequence_of(value: Any) -> int:
    """The stored number, or 0 when it is missing or unusable."""

    return int(value) if _is_sequence(value) else 0


def _next_sequence_floor(entries: list[Any]) -> int:
    """One past the highest number already spoken, or 1 when there is none."""

    highest = 0
    for item in entries:
        if isinstance(item, dict):
            highest = max(highest, _sequence_of(item.get("seq")))
    return highest + 1


def _repair_speech_sequence(slot: dict[str, Any], entries: list[Any]) -> None:
    """Give every stored line a number without moving the ones already there.

    A2 is additive, so a slot written by A1 (or by an A2 binary that was rolled
    back to A1 for a while) has lines but no numbers. Those lines are numbered
    in list order, continuing from the highest number seen so far — renumbering
    the whole window would move a cursor a client is holding onto a different
    line.

    Only a store whose surviving numbers are not increasing is renumbered as a
    whole. The append path cannot produce that; it takes a hand-edited or
    partly merged save, and such a store cannot be read in list order at all.
    """

    running = 0
    for item in entries:
        value = _sequence_of(item.get("seq"))
        if value:
            running = max(running, value)
        else:
            running += 1
            item["seq"] = running
    previous = 0
    disordered = False
    for item in entries:
        value = _sequence_of(item.get("seq"))
        if value <= previous:
            disordered = True
            break
        previous = value
    if disordered:
        for index, item in enumerate(entries, start=1):
            item["seq"] = index
    floor = _next_sequence_floor(entries)
    slot[SPEECH_SEQUENCE_KEY] = max(_sequence_of(slot.get(SPEECH_SEQUENCE_KEY)), floor)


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
    ]
    # Number before trimming: trimming first would restart the window at 1 and
    # invalidate any cursor a client is already holding.
    _repair_speech_sequence(raw, raw["utterances"])
    raw["utterances"][:] = raw["utterances"][-MAX_UTTERANCES:]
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
) -> int:
    """Append one spoken line under the next free number; return that number.

    Speech never touches turn state: callers do not need the round lock, and a
    line spoken while a round is generating must survive that round's commit.

    The number is taken from the slot's cursor and the cursor advances past it.
    It is *not* ``max(seq) + 1``: if a save fails the line is removed again, and
    a number taken from the surviving lines would then be handed out twice —
    which is the one failure a cursor cannot recover from.
    """

    slot = get_module_state(instance, MODULE_NAME)
    entries = utterances(instance)
    floor = _next_sequence_floor(entries)
    sequence = max(floor, _sequence_of(slot.get(SPEECH_SEQUENCE_KEY)))
    utterance["seq"] = sequence
    slot[SPEECH_SEQUENCE_KEY] = sequence + 1
    entries.append(utterance)
    if len(entries) > limit:
        del entries[:-limit]
    return sequence


def speech_cursor(instance: Any) -> int:
    """The highest number handed out so far; 0 when nobody has spoken yet.

    Readers pass this back as ``since``. Within a live process it only moves
    forward, so a client holding an older cursor either catches up or is told
    it fell out of the window. A restart that lost the last line before its
    round committed can leave it behind a client's cursor; the reader is told
    to reset rather than have that gap papered over.
    """

    slot = get_module_state(instance, MODULE_NAME)
    floor = _next_sequence_floor(utterances(instance))
    return max(_sequence_of(slot.get(SPEECH_SEQUENCE_KEY)), floor) - 1


def remove_utterance(instance: Any, utterance_id: str) -> None:
    """Undo a failed append/save while retaining the existing list object.

    The sequence number is deliberately not given back: no reader can be told a
    line never existed once it may have been read, and reusing the number would
    hide the next line from anyone holding that cursor.
    """

    entries = utterances(instance)
    entries[:] = [item for item in entries if item.get("id") != utterance_id]


def capture_speech(instance: Any) -> dict[str, Any] | None:
    """The live speech sub-state (list object plus cursor), for ``restore_speech``.

    Both halves travel together because they are one thing: restoring the lines
    without the cursor makes the next line reuse a number, and restoring the
    cursor without the lines makes a reader skip past lines it never saw.
    """

    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return None
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return None
    entries = slot.get("utterances")
    if not isinstance(entries, list):
        return None
    return {"utterances": entries, SPEECH_SEQUENCE_KEY: slot.get(SPEECH_SEQUENCE_KEY)}


def restore_speech(instance: Any, captured: dict[str, Any] | None) -> None:
    """Put back the spoken lines a staged aggregate replaced ``modules`` over.

    A line spoken while the GM is planning belongs to that round's commit, not
    to the plan: the plan was made without it and must not roll it back. Only
    this sub-state is preserved — ``private_log`` and ``table_talk`` stay in the
    published copy, because those are legitimate planning output.

    The cursor keeps the higher of the two values. Publishing a copy taken
    before someone spoke must not wind the counter back, or the next line would
    take a number a reader has already moved past.
    """

    if not isinstance(captured, dict):
        return
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        return
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return
    entries = captured.get("utterances")
    if isinstance(entries, list):
        slot["utterances"] = entries
    best = max(
        _sequence_of(slot.get(SPEECH_SEQUENCE_KEY)),
        _sequence_of(captured.get(SPEECH_SEQUENCE_KEY)),
        _next_sequence_floor(slot.get("utterances") or []),
    )
    slot[SPEECH_SEQUENCE_KEY] = best


def require_writable(instance: Any) -> None:
    """Read-only transaction preflight; never repair or materialize a slot."""
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return  # Missing/corrupt slots have the documented fresh default.
    if slot.get("schema_version") != SCHEMA_VERSION:
        raise ModuleStateError(f"unsupported private_channels module schema: {slot.get('schema_version')!r}")


def _from_discarded_branch(message: Any, first_round: int, inclusive: bool) -> bool:
    """Whether ``message`` was delivered by a round the table has thrown away."""
    if not isinstance(message, dict) or type(message.get("round")) is not int:
        return False
    if message.get("source") == "gm":
        return False  # A whisper is the GM's own words, not a product of the round.
    return message["round"] >= first_round if inclusive else message["round"] > first_round


def discard_round_messages(instance: Any, first_round: int, *, inclusive: bool = True) -> int:
    """Drop the private messages a discarded branch delivered; return how many.

    叙事感知与经济结算通知都按轮次记录。被回滚 / 被重摇切掉的轮次已经不在时间线上，
    它们留下的消息必须一起移走：``format_gm_private_perceptions`` 只按轮次号过滤，
    该轮次号被重打复用后，旧分支的消息会被当成本轮感知重新注入 GM 上下文。
    GM 悄悄话（``source == "gm"``）不是回合结算的产物，保留。
    """
    floor = int(first_round)
    removed = 0
    log = private_log(instance)
    for uid in list(log):
        messages = log[uid]
        if not isinstance(messages, list):
            continue
        kept = [
            message for message in messages
            if not _from_discarded_branch(message, floor, inclusive)
        ]
        if len(kept) == len(messages):
            continue
        removed += len(messages) - len(kept)
        if kept:
            messages[:] = kept
        else:
            del log[uid]
    return removed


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
    # A reset starts a new table, so the timeline starts over with it.
    get_module_state(instance, MODULE_NAME)[SPEECH_SEQUENCE_KEY] = 1


def read_state(instance: Any, kind: str) -> Any:
    if kind == module_hooks.PRIVATE_LOG:
        return private_log(instance)
    if kind == module_hooks.TABLE_TALK:
        return table_talk(instance)
    if kind == module_hooks.TABLE_SPEECH:
        return utterances(instance)
    return None


def _rewind_restore(instance: Any, _entry: Any, target_round: int, source: str) -> None:
    # 回滚丢掉目标轮本身。重摇只是改写目标轮：它交付过的感知留在玩家的私密记录里
    # （GM 上下文对带 swipe 的轮次本就不收录），只清掉被切掉的后续轮次。
    discard_round_messages(
        instance, int(target_round), inclusive=source != module_hooks.REWIND_SOURCE_SWIPE,
    )


SPEC = ModuleStateSpec(name=MODULE_NAME, schema_version=SCHEMA_VERSION, fresh=fresh, ensure=ensure)
register_module_state(SPEC)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, reset)
module_hooks.register(module_hooks.STATE_READ, MODULE_NAME, read_state)
module_hooks.register(module_hooks.ROUND_RECOVERY_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _rewind_restore)
