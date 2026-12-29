"""Neutral mechanics event model tests (L3c1b)."""

from __future__ import annotations

import pytest

from src.plugin_host.mechanics import (
    MECHANICS_EVENT_TYPES,
    MechanicsEvent,
    MechanicsRuntimeError,
    map_committed_events,
    validate_mechanics_event,
)


def _event(**overrides) -> MechanicsEvent:
    values = {
        "event_id": "batch_x:0",
        "event_type": "damage_applied",
        "payload": {"target": "npc:goblin", "amount": 3},
        "actor_ref": "player:hero-1",
    }
    values.update(overrides)
    return MechanicsEvent(**values)


@pytest.mark.parametrize(
    "overrides",
    [
        {"event_id": ""},
        {"event_id": "x" * 129},
        {"event_type": "combat.damage_applied"},
        {"payload": "not-an-object"},
        {"actor_ref": 5},
    ],
)
def test_validate_mechanics_event_rejects_malformed_shapes(overrides) -> None:
    with pytest.raises(MechanicsRuntimeError) as excinfo:
        validate_mechanics_event(_event(**overrides))
    assert excinfo.value.code == "mechanics_payload_invalid"


def test_closed_event_set_matches_abi_v1() -> None:
    assert MECHANICS_EVENT_TYPES == frozenset({
        "turn_started",
        "turn_ended",
        "damage_applied",
        "condition_applied",
        "entity_zero_hp",
        "rest_completed",
    })


def test_map_committed_events_dedupes_batches_and_event_ids() -> None:
    calls: list[str] = []

    def mapper(batch):
        calls.append(str(batch.get("batch_id") or ""))
        return [
            _event(event_id="ev-1"),
            _event(event_id="ev-1"),
            _event(event_id="ev-2", payload={"dict": "copied"}),
        ]

    events = map_committed_events(
        mapper,
        [
            {"batch_id": "batch_a", "events": []},
            {"batch_id": "batch_a", "events": []},
            {"batch_id": "batch_b", "events": []},
            "not-a-batch",
        ],
    )
    assert calls == ["batch_a", "batch_b"]
    assert [item.event_id for item in events] == ["ev-1", "ev-2"]
    assert events[0].payload == {"target": "npc:goblin", "amount": 3}


def test_map_committed_events_drops_repeated_event_ids_across_batches() -> None:
    def mapper(_batch):
        return [_event(event_id="shared")]

    events = map_committed_events(
        mapper,
        [{"batch_id": "batch_a"}, {"batch_id": "batch_b"}],
    )
    assert [item.event_id for item in events] == ["shared"]


def test_map_committed_events_rejects_non_callable_or_invalid_mapped_event() -> None:
    with pytest.raises(MechanicsRuntimeError):
        map_committed_events(None, [{"batch_id": "batch_a"}])  # type: ignore[arg-type]

    with pytest.raises(MechanicsRuntimeError):
        map_committed_events(
            lambda _batch: [_event(event_type="unknown_event")],
            [{"batch_id": "batch_a"}],
        )
    with pytest.raises(MechanicsRuntimeError):
        map_committed_events(lambda _batch: ["not-an-event"], [{"batch_id": "batch_a"}])


@pytest.mark.parametrize(
    "overrides",
    [
        {"round_index": -1},
        {"turn_index": True},
        {"round_index": "2"},
    ],
)
def test_validate_mechanics_event_rejects_invalid_turn_context(overrides) -> None:
    with pytest.raises(MechanicsRuntimeError) as excinfo:
        validate_mechanics_event(_event(**overrides))
    assert excinfo.value.code == "mechanics_payload_invalid"


def test_map_committed_events_preserves_round_and_turn_indices() -> None:
    events = map_committed_events(
        lambda _batch: [_event(event_id="evt-ctx", round_index=3, turn_index=2)],
        [{"batch_id": "batch_ctx"}],
    )
    assert len(events) == 1
    assert (events[0].round_index, events[0].turn_index) == (3, 2)
