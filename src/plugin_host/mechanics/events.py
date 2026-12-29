"""Neutral mechanics event model for post-settlement ``on_event`` dispatch (L3c1b).

The host maps committed engine settlement events onto the ABI v1 closed event
set before handing each mapped event to :class:`MechanicsHookService`.  The
mapping itself is owned by each ruleset binding (``event_mapper``); this module
only fixes the closed type set, the neutral event shape and the deterministic
collection rules (batch de-duplication, at-most-once event ids, closed types).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .diagnostics import MechanicsRuntimeError

MECHANICS_EVENT_TYPES = frozenset({
    "turn_started",
    "turn_ended",
    "damage_applied",
    "condition_applied",
    "entity_zero_hp",
    "rest_completed",
})
MAX_EVENT_ID_LENGTH = 128

EventMapper = Callable[[Mapping[str, Any]], Sequence["MechanicsEvent"]]


@dataclass(frozen=True, slots=True)
class MechanicsEvent:
    """One mapped engine event ready for ``on_event`` dispatch."""

    event_id: str
    event_type: str
    payload: Mapping[str, Any]
    actor_ref: str = ""
    round_index: int | None = None
    turn_index: int | None = None


def _invalid(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_payload_invalid", detail)


def validate_mechanics_event(event: MechanicsEvent) -> None:
    if not isinstance(event, MechanicsEvent):
        raise _invalid("mapped mechanics event has an invalid shape")
    if (
        not isinstance(event.event_id, str)
        or not event.event_id
        or len(event.event_id) > MAX_EVENT_ID_LENGTH
    ):
        raise _invalid("mechanics event_id must be a short non-empty string")
    if event.event_type not in MECHANICS_EVENT_TYPES:
        raise _invalid("mechanics event type is outside the ABI v1 closed set")
    if not isinstance(event.payload, Mapping):
        raise _invalid("mechanics event payload must be an object")
    if event.actor_ref and not isinstance(event.actor_ref, str):
        raise _invalid("mechanics event actor_ref must be a string")
    for field in ("round_index", "turn_index"):
        value = getattr(event, field)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int) or value < 0
        ):
            raise _invalid(f"mechanics event {field} must be a non-negative integer")


def map_committed_events(
    mapper: EventMapper,
    batches: Iterable[Mapping[str, Any]] | None,
) -> tuple[MechanicsEvent, ...]:
    """Map newly committed settlement batches into a de-duplicated event list.

    Batches are processed in commit order; each distinct ``batch_id`` is mapped
    once, and repeated ``event_id`` values are dropped so one mapped event can
    never be delivered twice within a dispatch cycle.
    """

    if not callable(mapper):
        raise _invalid("mechanics event mapper is not callable")
    mapped: list[MechanicsEvent] = []
    seen_events: set[str] = set()
    seen_batches: set[str] = set()
    for batch in batches or ():
        if not isinstance(batch, Mapping):
            continue
        batch_id = str(batch.get("batch_id") or "")
        if batch_id:
            if batch_id in seen_batches:
                continue
            seen_batches.add(batch_id)
        raw_events = mapper(batch)
        if raw_events is None:
            continue
        for event in raw_events:
            validate_mechanics_event(event)
            if event.event_id in seen_events:
                continue
            seen_events.add(event.event_id)
            mapped.append(
                MechanicsEvent(
                    event_id=event.event_id,
                    event_type=event.event_type,
                    payload=dict(event.payload),
                    actor_ref=event.actor_ref,
                    round_index=event.round_index,
                    turn_index=event.turn_index,
                )
            )
    return tuple(mapped)


__all__ = [
    "EventMapper",
    "MAX_EVENT_ID_LENGTH",
    "MECHANICS_EVENT_TYPES",
    "MechanicsEvent",
    "map_committed_events",
    "validate_mechanics_event",
]
