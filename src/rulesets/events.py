"""Generic transactional EventBatch validation and replay protection."""

from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
from json import dumps
from typing import Any, Callable


class EventBatchError(ValueError):
    """Raised when an event batch cannot be applied atomically."""


EventReducer = Callable[[dict[str, Any], dict[str, Any]], None]


def stable_batch_id(intent: dict[str, Any], expected_version: int) -> str:
    """Return one retry-stable identifier without trusting a client batch id."""

    intent_id = str(intent.get("intent_id") or "").strip()
    if not intent_id:
        raise EventBatchError("intent_id is required")
    payload = dumps(intent, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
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
    """List subclass carrying an O(1) batch_id lookup index.

    Historical batch entries are treated as immutable once committed. Any
    in-place structural mutation invalidates or incrementally updates the
    index so external edits (such as ``del ledger[length:]`` on round rollback
    or ``ledger.clear()`` on reset) never observe stale positions.
    """

    __slots__ = ("_batch_index",)

    def __init__(
        self,
        items: Any = (),
        *,
        _index: dict[str, int] | None = None,
    ) -> None:
        super().__init__(items)
        self._batch_index: dict[str, int] | None = _index

    def _build_index(self) -> dict[str, int]:
        index: dict[str, int] = {}
        for idx, item in enumerate(self):
            if isinstance(item, dict):
                bid = str(item.get("batch_id") or "")
                if bid and bid not in index:
                    index[bid] = idx
        self._batch_index = index
        return index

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

    def _shallow_clone(self) -> _IndexedLedger:
        index_copy = self._batch_index.copy() if self._batch_index is not None else None
        return _IndexedLedger(self, _index=index_copy)

    def append(self, item: dict[str, Any]) -> None:
        idx = len(self)
        super().append(item)
        if self._batch_index is not None and isinstance(item, dict):
            bid = str(item.get("batch_id") or "")
            if bid and bid not in self._batch_index:
                self._batch_index[bid] = idx

    def __setitem__(self, key: Any, value: Any) -> None:
        self._batch_index = None
        super().__setitem__(key, value)

    def __delitem__(self, key: Any) -> None:
        self._batch_index = None
        super().__delitem__(key)

    def extend(self, iterable: Any) -> None:
        self._batch_index = None
        super().extend(iterable)

    def insert(self, index: Any, obj: Any) -> None:
        self._batch_index = None
        super().insert(index, obj)

    def pop(self, index: Any = -1) -> dict[str, Any]:
        self._batch_index = None
        return super().pop(index)

    def remove(self, value: Any) -> None:
        self._batch_index = None
        super().remove(value)

    def clear(self) -> None:
        self._batch_index = {}
        super().clear()

    def reverse(self) -> None:
        self._batch_index = None
        super().reverse()

    def sort(self, *args: Any, **kwargs: Any) -> None:
        self._batch_index = None
        super().sort(*args, **kwargs)

    def __iadd__(self, other: Any) -> _IndexedLedger:
        self._batch_index = None
        return super().__iadd__(other)

    def __imul__(self, other: Any) -> _IndexedLedger:
        self._batch_index = None
        return super().__imul__(other)

    def copy(self) -> _IndexedLedger:
        return self._shallow_clone()

    def __deepcopy__(self, memo: dict[int, Any]) -> _IndexedLedger:
        copied = _IndexedLedger()
        memo[id(self)] = copied
        copied.extend(deepcopy(item, memo) for item in self)
        return copied


def apply_event_batch(
    snapshot: dict[str, Any],
    ledger: list[dict[str, Any]],
    batch: dict[str, Any],
    reducer: EventReducer,
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Apply a whole batch to copies, or leave both inputs untouched.

    Returns ``(snapshot, ledger, duplicate)``. Re-applying the same batch is a
    successful no-op; conflicting versions and reducer failures reject the
    entire transaction.
    """

    validate_batch(batch)
    batch_id = str(batch["batch_id"])
    built_index: dict[str, int] | None = None
    if isinstance(ledger, _IndexedLedger):
        existing = ledger.find_batch(batch_id)
    else:
        existing = None
        built_index = {}
        for idx, item in enumerate(ledger):
            if isinstance(item, dict):
                bid = str(item.get("batch_id") or "")
                if bid and bid not in built_index:
                    built_index[bid] = idx
                    if bid == batch_id:
                        existing = item
    if existing is not None:
        if str(existing.get("intent_id") or "") != str(batch["intent_id"]):
            raise EventBatchError("batch_id conflicts with an existing intent")
        if isinstance(ledger, _IndexedLedger):
            next_ledger = ledger._shallow_clone()
        else:
            next_ledger = _IndexedLedger(ledger, _index=built_index)
        return deepcopy(snapshot), next_ledger, True
    current_version = snapshot.get("version", 0)
    if current_version != batch["expected_version"]:
        raise EventBatchError(
            f"state version conflict: expected {batch['expected_version']}, "
            f"current {current_version}"
        )
    updated = deepcopy(snapshot)
    for event in batch["events"]:
        reducer(updated, deepcopy(event))
    updated["version"] = batch["result_version"]
    if isinstance(ledger, _IndexedLedger):
        next_ledger = ledger._shallow_clone()
    else:
        next_ledger = _IndexedLedger(ledger, _index=built_index)
    next_ledger.append(deepcopy(batch))
    return updated, next_ledger, False
