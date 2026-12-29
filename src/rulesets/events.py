"""Generic transactional EventBatch validation and replay protection."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from json import dumps
from typing import Any, Callable

from src.engine.dice_identity import strip_entropy


class EventBatchError(ValueError):
    """Raised when an event batch cannot be applied atomically."""


EventReducer = Callable[[dict[str, Any], dict[str, Any]], None]


def stable_batch_id(intent: dict[str, Any], expected_version: int) -> str:
    """Return one retry-stable identifier without trusting a client batch id.

    熵不参与身份。它是"哪只手按的"，不是"问了什么"：若它参与，客户端一次网络重试
    会带来一份新的熵、算出另一个 ``batch_id``，引擎随即判 ``INTENT_ID_CONFLICT``——
    一次正常重试变成一次失败的攻击。
    """

    intent_id = str(intent.get("intent_id") or "").strip()
    if not intent_id:
        raise EventBatchError("intent_id is required")
    payload = dumps(
        strip_entropy(intent), ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    digest = sha256(f"{expected_version}:{intent_id}:{payload}".encode()).hexdigest()
    return f"batch_{digest[:32]}"


def validate_batch(batch: dict[str, Any]) -> None:
    batch_id = str(batch.get("batch_id") or "")
    intent_id = str(batch.get("intent_id") or "")
    if not batch_id.startswith("batch_") or len(batch_id) > 80:
        raise EventBatchError("batch_id is invalid")
    if not intent_id or len(intent_id) > 120:
        raise EventBatchError("intent_id is invalid")
    before = batch.get("expected_version")
    after = batch.get("result_version")
    if (
        isinstance(before, bool) or not isinstance(before, int) or before < 0
        or isinstance(after, bool) or not isinstance(after, int) or after != before + 1
    ):
        raise EventBatchError("event batch versions are invalid")
    events = batch.get("events")
    if not isinstance(events, list) or not events or len(events) > 100:
        raise EventBatchError("event batch must contain 1 to 100 events")
    for event in events:
        if not isinstance(event, dict):
            raise EventBatchError("event must be an object")
        event_type = str(event.get("type") or "")
        if not event_type or len(event_type) > 100:
            raise EventBatchError("event type is invalid")


class _IndexedLedger(list[dict[str, Any]]):
    """List subclass carrying O(1) batch_id and intent_id lookup indexes.

    Committed entries are treated as immutable. Any in-place structural
    mutation invalidates or incrementally updates both indexes so external
    edits (such as ``del ledger[length:]`` on round rollback or
    ``ledger.clear()`` on reset) never observe stale positions.
    """

    __slots__ = ("_batch_index", "_intent_index")

    def __init__(
        self,
        items: Any = (),
        *,
        _index: dict[str, int] | None = None,
        _intent_index: dict[str, int] | None = None,
    ) -> None:
        super().__init__(items)
        self._batch_index: dict[str, int] | None = _index
        self._intent_index: dict[str, int] | None = _intent_index

    def _build_index(self) -> dict[str, int]:
        """Rebuild both indexes in one pass and return the batch index."""
        batch_index: dict[str, int] = {}
        intent_index: dict[str, int] = {}
        for idx, item in enumerate(self):
            if not isinstance(item, dict):
                continue
            bid = str(item.get("batch_id") or "")
            if bid and bid not in batch_index:
                batch_index[bid] = idx
            iid = str(item.get("intent_id") or "")
            if iid and iid not in intent_index:
                intent_index[iid] = idx
        self._batch_index = batch_index
        self._intent_index = intent_index
        return batch_index

    def _ensure_indexes(self) -> None:
        if self._batch_index is None or self._intent_index is None:
            self._build_index()

    def find_batch(self, batch_id: str) -> dict[str, Any] | None:
        index = self._batch_index
        if index is None:
            index = self._build_index()
        idx = index.get(batch_id)
        if idx is not None:
            if 0 <= idx < len(self):
                item = self[idx]
                if isinstance(item, dict) and str(item.get("batch_id") or "") == batch_id:
                    return item
            # Defensive fallback if a caller mutated an entry's batch_id in-place.
            index = self._build_index()
            idx = index.get(batch_id)
            if idx is not None and 0 <= idx < len(self):
                return self[idx]
        return None

    def find_by_intent_id(self, intent_id: str) -> dict[str, Any] | None:
        """Return the first committed entry carrying ``intent_id`` in O(1)."""
        self._ensure_indexes()
        index = self._intent_index
        idx = index.get(intent_id) if index is not None else None
        if idx is not None:
            if 0 <= idx < len(self):
                item = self[idx]
                if isinstance(item, dict) and str(item.get("intent_id") or "") == intent_id:
                    return item
            # Defensive fallback if a caller mutated an entry's intent_id in-place.
            self._build_index()
            index = self._intent_index
            idx = index.get(intent_id) if index is not None else None
            if idx is not None and 0 <= idx < len(self):
                return self[idx]
        return None

    def has_intent_id(self, intent_id: str) -> bool:
        """O(1) presence check used by ``apply_event_batch`` conflict rejection."""
        return self.find_by_intent_id(intent_id) is not None

    def _shallow_clone(self) -> _IndexedLedger:
        """Clone the list spine and indexes, sharing committed entries.

        Isolation contract: entries already in the ledger are immutable once
        committed and are intentionally shared with earlier snapshots; a clone
        never copies them. ``apply_event_batch`` appends a private deepcopy, so
        mutating that newly appended entry in place (the combat engine attaches
        derived events to it) cannot leak into an older snapshot. No caller may
        mutate a shared entry -- including the newest one on a duplicate replay.
        """
        batch_copy = self._batch_index.copy() if self._batch_index is not None else None
        intent_copy = self._intent_index.copy() if self._intent_index is not None else None
        return _IndexedLedger(self, _index=batch_copy, _intent_index=intent_copy)

    def append(self, item: dict[str, Any]) -> None:
        idx = len(self)
        super().append(item)
        if not isinstance(item, dict):
            return
        bid = str(item.get("batch_id") or "")
        if self._batch_index is not None and bid and bid not in self._batch_index:
            self._batch_index[bid] = idx
        iid = str(item.get("intent_id") or "")
        if self._intent_index is not None and iid and iid not in self._intent_index:
            self._intent_index[iid] = idx

    def __setitem__(self, key: Any, value: Any) -> None:
        self._batch_index = None
        self._intent_index = None
        super().__setitem__(key, value)

    def __delitem__(self, key: Any) -> None:
        self._batch_index = None
        self._intent_index = None
        super().__delitem__(key)

    def extend(self, iterable: Any) -> None:
        self._batch_index = None
        self._intent_index = None
        super().extend(iterable)

    def insert(self, index: Any, obj: Any) -> None:
        self._batch_index = None
        self._intent_index = None
        super().insert(index, obj)

    def pop(self, index: Any = -1) -> dict[str, Any]:
        self._batch_index = None
        self._intent_index = None
        return super().pop(index)

    def remove(self, value: Any) -> None:
        self._batch_index = None
        self._intent_index = None
        super().remove(value)

    def clear(self) -> None:
        self._batch_index = {}
        self._intent_index = {}
        super().clear()

    def reverse(self) -> None:
        self._batch_index = None
        self._intent_index = None
        super().reverse()

    def sort(self, *args: Any, **kwargs: Any) -> None:
        self._batch_index = None
        self._intent_index = None
        super().sort(*args, **kwargs)

    def __iadd__(self, other: Any) -> _IndexedLedger:
        self._batch_index = None
        self._intent_index = None
        return super().__iadd__(other)

    def __imul__(self, other: Any) -> _IndexedLedger:
        self._batch_index = None
        self._intent_index = None
        return super().__imul__(other)

    def copy(self) -> _IndexedLedger:
        return self._shallow_clone()

    def __deepcopy__(self, memo: dict[int, Any]) -> _IndexedLedger:
        copied = _IndexedLedger()
        memo[id(self)] = copied
        copied.extend(deepcopy(item, memo) for item in self)
        # ``extend`` invalidates the indexes; rebuild them for the copy so the
        # first lookup after a deepcopy stays O(1). The rebuild is O(N), the
        # same order as the deepcopy that just happened.
        copied._build_index()
        return copied


def _canonical_json(val: Any) -> str:
    return dumps(val, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _require_same_batch(existing: dict[str, Any], batch: dict[str, Any]) -> None:
    """Reject a replayed batch_id whose recorded contents differ.

    Only fields present on the recorded (possibly legacy) entry are compared;
    missing optional fields are never fabricated. ``intent_type`` is compared
    only when both sides carry it.
    """

    if str(existing.get("intent_id") or "") != str(batch["intent_id"]):
        raise EventBatchError("batch_id conflicts with an existing intent")
    for key in ("expected_version", "result_version", "events"):
        if key in existing and _canonical_json(existing[key]) != _canonical_json(batch[key]):
            raise EventBatchError(f"batch_id conflicts with recorded {key}")
    if (
        existing.get("intent_type") is not None
        and batch.get("intent_type") is not None
        and str(existing["intent_type"]) != str(batch["intent_type"])
    ):
        raise EventBatchError("batch_id conflicts with recorded intent_type")


def apply_event_batch(
    snapshot: dict[str, Any],
    ledger: list[dict[str, Any]],
    batch: dict[str, Any],
    reducer: EventReducer,
    *,
    finalize: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Apply a whole batch to copies, or leave both inputs untouched.

    Returns ``(snapshot, ledger, duplicate)``. Re-applying the same batch is a
    successful no-op; conflicting versions and reducer failures reject the
    entire transaction.  ``finalize`` runs once after every event of the batch
    has been reduced, for rules that read the batch's final state (a drag's
    two position events are only meaningful together).
    """

    validate_batch(batch)
    batch_id = str(batch["batch_id"])
    intent_id = str(batch["intent_id"])
    built_batch_index: dict[str, int] | None = None
    built_intent_index: dict[str, int] | None = None
    if isinstance(ledger, _IndexedLedger):
        existing = ledger.find_batch(batch_id)
    else:
        existing = None
        built_batch_index = {}
        built_intent_index = {}
        # One pass builds both indexes; the intent index keeps the later
        # conflict check O(1) instead of a second O(N) scan (#966 + PERF-01).
        for idx, item in enumerate(ledger):
            if not isinstance(item, dict):
                continue
            bid = str(item.get("batch_id") or "")
            if bid and bid not in built_batch_index:
                built_batch_index[bid] = idx
                if bid == batch_id:
                    existing = item
            iid = str(item.get("intent_id") or "")
            if iid and iid not in built_intent_index:
                built_intent_index[iid] = idx
    if existing is not None:
        _require_same_batch(existing, batch)
        if isinstance(ledger, _IndexedLedger):
            next_ledger = ledger._shallow_clone()
        else:
            next_ledger = _IndexedLedger(
                ledger, _index=built_batch_index, _intent_index=built_intent_index,
            )
        return deepcopy(snapshot), next_ledger, True
    if isinstance(ledger, _IndexedLedger):
        intent_used = ledger.has_intent_id(intent_id)
    else:
        intent_used = intent_id in (built_intent_index or {})
    if intent_used:
        raise EventBatchError("intent_id was already used for a different batch")
    current_version = snapshot.get("version", 0)
    if current_version != batch["expected_version"]:
        raise EventBatchError(
            f"state version conflict: expected {batch['expected_version']}, "
            f"current {current_version}"
        )
    updated = deepcopy(snapshot)
    kept_events: list[dict[str, Any]] = []
    held = False
    for event in batch["events"]:
        reducer(updated, deepcopy(event))
        if updated.pop("_held_event", False):
            held = True
            continue
        kept_events.append(event)
    if finalize is not None:
        finalize(updated)
    updated["version"] = batch["result_version"]
    if isinstance(ledger, _IndexedLedger):
        next_ledger = ledger._shallow_clone()
    else:
        next_ledger = _IndexedLedger(
            ledger, _index=built_batch_index, _intent_index=built_intent_index,
        )
    if held:
        # 被决策挂起的事件尚未落地（例如等待反击/减伤/0 HP 存活窗口的伤害），
        # 不进落地事件流与账本；决策收尾时会按最终值重新提交。调用方的 batch
        # 同步收窄，重复提交/重放仍与账本逐字一致。
        batch["events"] = kept_events
    # The committed entry is a private deepcopy: neither the caller's batch nor
    # any earlier ledger snapshot shares it, so a later in-place mutation of the
    # newest entry (combat/engine.py attaching derived events) stays isolated.
    next_ledger.append(deepcopy(batch))
    return updated, next_ledger, False
