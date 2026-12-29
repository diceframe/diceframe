"""Ephemeral per-instance storage for the latest round failure diagnostic.

Stored out-of-band keyed by object identity with weakref finalization so
unhashable dataclass ``GameInstance`` objects work without growing persisted
save schemas or ``GameInstance`` top-level field count.
"""

from __future__ import annotations

import weakref
from typing import Any

_FAILURES: dict[int, tuple[weakref.ref[Any] | None, dict[str, Any]]] = {}


def _evict_if_dead(obj_id: int, ref: weakref.ref[Any]) -> None:
    entry = _FAILURES.get(obj_id)
    if entry is not None and entry[0] is ref:
        _FAILURES.pop(obj_id, None)


def get_last_round_failure(instance: Any) -> dict[str, Any] | None:
    """Return a shallow copy of the instance's latest transient failure, if any."""
    if instance is None:
        return None
    entry = _FAILURES.get(id(instance))
    if entry is None:
        return None
    ref, record = entry
    if ref is not None and ref() is not instance:
        return None
    return dict(record)


def set_last_round_failure(instance: Any, record: dict[str, Any] | None) -> dict[str, Any] | None:
    """Record or clear the instance's transient round failure diagnostic."""
    if instance is None:
        return record
    obj_id = id(instance)
    if not isinstance(record, dict):
        _FAILURES.pop(obj_id, None)
        return record
    try:
        ref: weakref.ref[Any] | None = weakref.ref(instance)
        weakref.finalize(instance, _evict_if_dead, obj_id, ref)
    except TypeError:
        ref = None
    _FAILURES[obj_id] = (ref, dict(record))
    return record


def clear_last_round_failure(instance: Any) -> None:
    """Remove any transient round failure diagnostic for the given instance."""
    set_last_round_failure(instance, None)
