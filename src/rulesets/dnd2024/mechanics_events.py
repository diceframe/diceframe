"""Map committed dnd2024 settlement batches to neutral mechanics events (L3c1b).

Only events that can be derived deterministically from the existing recorded
batch stream are emitted (``turn_started``, ``turn_ended``, ``damage_applied``,
``condition_applied``).  ``entity_zero_hp`` and ``rest_completed`` stay in the
ABI v1 closed set but are not emitted yet: the former has no reducer-emitted
signal (it would need a state transition port) and the latter is produced by
the rest service rather than an event-batch settlement.  The mapping is pure:
no instance state is read, so the same recorded batch always yields the same
events and event ids.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.plugin_host.mechanics.events import MechanicsEvent

ENABLED_DND2024_MECHANICS_EVENTS = frozenset({
    "turn_started",
    "turn_ended",
    "damage_applied",
    "condition_applied",
})

# Actor kinds that the bound dnd2024 resolver accepts as effect targets.  The
# original kind prefix is preserved verbatim: the ruleset-side resolver needs
# it to route a target back to the right authoritative container.
_REF_KINDS = frozenset({"player", "companion", "summon", "enemy", "npc", "monster"})


def _entity_ref(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    value = raw.strip()
    if not value or ":" not in value:
        return ""
    prefix, identifier = value.split(":", 1)
    if not identifier or identifier != identifier.strip():
        return ""
    if prefix in _REF_KINDS:
        return f"{prefix}:{identifier}"
    return ""


def _int_value(raw: Any) -> int | None:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    return raw


def _str_value(raw: Any) -> str:
    return raw if isinstance(raw, str) and raw else ""


def _turn_events(
    event: Mapping[str, Any], base_id: str,
) -> list[MechanicsEvent]:
    events: list[MechanicsEvent] = []
    round_value = _int_value(event.get("round"))
    turn_value = _int_value(event.get("turn_index"))
    context = (round_value, turn_value) if round_value is not None and turn_value is not None else (None, None)
    previous = _entity_ref(event.get("previous_actor_id"))
    if previous:
        events.append(
            MechanicsEvent(
                event_id=f"{base_id}:ended",
                event_type="turn_ended",
                payload={"actor": previous},
                actor_ref=previous,
                round_index=context[0],
                turn_index=context[1],
            )
        )
    current = _entity_ref(event.get("actor_id"))
    if current and round_value is not None and turn_value is not None:
        events.append(
            MechanicsEvent(
                event_id=f"{base_id}:started",
                event_type="turn_started",
                payload={
                    "actor": current,
                    "round": round_value,
                    "turn_index": turn_value,
                },
                actor_ref=current,
                round_index=round_value,
                turn_index=turn_value,
            )
        )
    return events


def _combat_started_event(
    event: Mapping[str, Any], base_id: str,
) -> MechanicsEvent | None:
    """``combat.started`` already names the first actor; emit its turn start."""

    round_value = _int_value(event.get("round"))
    turn_value = _int_value(event.get("turn_index"))
    slots = event.get("turn_slots")
    if round_value is None or round_value < 1 or turn_value is None:
        return None
    if not isinstance(slots, list) or not 0 <= turn_value < len(slots):
        return None
    slot = slots[turn_value]
    if not isinstance(slot, Mapping):
        return None
    current = _entity_ref(slot.get("actor_id"))
    if not current:
        return None
    return MechanicsEvent(
        event_id=f"{base_id}:started",
        event_type="turn_started",
        payload={
            "actor": current,
            "round": round_value,
            "turn_index": turn_value,
        },
        actor_ref=current,
        round_index=round_value,
        turn_index=turn_value,
    )


def _damage_event(
    event: Mapping[str, Any],
    base_id: str,
    *,
    round_index: int | None,
    turn_index: int | None,
) -> MechanicsEvent | None:
    if event.get("source") == "mechanics":
        return None
    if event.get("resource") != "hp" or event.get("healing"):
        return None
    delta = _int_value(event.get("delta"))
    if delta is None or delta >= 0:
        return None
    target = _entity_ref(event.get("target_id"))
    if not target:
        return None
    payload: dict[str, Any] = {"target": target, "amount": -delta}
    damage_type = _str_value(event.get("damage_type"))
    if damage_type:
        payload["damage_type"] = damage_type
    actor = _entity_ref(event.get("source_actor_id")) or target
    return MechanicsEvent(
        event_id=base_id,
        event_type="damage_applied",
        payload=payload,
        actor_ref=actor,
        round_index=round_index,
        turn_index=turn_index,
    )


def _condition_event(
    event: Mapping[str, Any],
    base_id: str,
    *,
    round_index: int | None,
    turn_index: int | None,
) -> MechanicsEvent | None:
    if event.get("source") == "mechanics":
        return None
    target = _entity_ref(event.get("target_id"))
    condition = _str_value(event.get("condition"))
    if not target or not condition:
        return None
    payload: dict[str, Any] = {"target": target, "condition": condition}
    duration = _str_value(event.get("duration"))
    if duration:
        payload["duration"] = duration
    rounds = _int_value(event.get("turns_remaining"))
    if rounds is None:
        rounds = _int_value(event.get("duration_rounds"))
    if rounds is not None:
        payload["rounds"] = rounds
    actor = _entity_ref(event.get("source_actor_id")) or target
    return MechanicsEvent(
        event_id=base_id,
        event_type="condition_applied",
        payload=payload,
        actor_ref=actor,
        round_index=round_index,
        turn_index=turn_index,
    )


def map_dnd2024_batch(batch: Mapping[str, Any]) -> tuple[MechanicsEvent, ...]:
    """Return the neutral mechanics events derived from one recorded batch.

    Events carry the round/turn slot in force at that point of the batch when
    the batch itself establishes it (``combat.started`` / ``turn.advanced``);
    later events inherit the latest established context so a multi-turn
    automatic batch never borrows the final post-state indices for every hit.
    """

    batch_id = str(batch.get("batch_id") or "")
    if batch.get("intent_type") == "mechanics.damage":
        return ()
    raw_events = batch.get("events")
    if not batch_id or not isinstance(raw_events, list):
        return ()
    mapped: list[MechanicsEvent] = []
    current_round: int | None = None
    current_turn: int | None = None
    for index, raw in enumerate(raw_events):
        if not isinstance(raw, Mapping):
            continue
        event_type = str(raw.get("type") or "")
        base_id = f"{batch_id}:{index}"
        if event_type == "dnd2024.combat.started":
            started = _combat_started_event(raw, base_id)
            if started is not None:
                mapped.append(started)
                current_round = started.round_index
                current_turn = started.turn_index
        elif event_type == "dnd2024.turn.advanced":
            turn_events = _turn_events(raw, base_id)
            mapped.extend(turn_events)
            for item in turn_events:
                if item.round_index is not None:
                    current_round = item.round_index
                if item.turn_index is not None:
                    current_turn = item.turn_index
        elif event_type == "resource.changed":
            damage = _damage_event(
                raw, base_id, round_index=current_round, turn_index=current_turn,
            )
            if damage is not None:
                mapped.append(damage)
        elif event_type == "condition.applied":
            condition = _condition_event(
                raw, base_id, round_index=current_round, turn_index=current_turn,
            )
            if condition is not None:
                mapped.append(condition)
    return tuple(mapped)


__all__ = ["ENABLED_DND2024_MECHANICS_EVENTS", "map_dnd2024_batch"]
