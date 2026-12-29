"""dnd2024 committed-batch to neutral mechanics event mapping tests (L3c1b)."""

from __future__ import annotations

from src.rulesets.dnd2024.mechanics_events import (
    ENABLED_DND2024_MECHANICS_EVENTS,
    map_dnd2024_batch,
)


def _batch(*events: dict, batch_id: str = "batch_abcdef") -> dict:
    return {"batch_id": batch_id, "events": list(events)}


def test_enabled_events_are_a_subset_of_the_closed_set() -> None:
    assert ENABLED_DND2024_MECHANICS_EVENTS == frozenset({
        "turn_started", "turn_ended", "damage_applied", "condition_applied",
    })


def test_turn_advanced_maps_to_ended_and_started_events() -> None:
    mapped = map_dnd2024_batch(_batch({
        "type": "dnd2024.turn.advanced",
        "round": 2,
        "turn_index": 1,
        "actor_id": "enemy:goblin",
        "previous_actor_id": "player:hero-1",
        "slot_id": "enemy:goblin#1",
        "economy": {},
    }))
    assert [(item.event_id, item.event_type) for item in mapped] == [
        ("batch_abcdef:0:ended", "turn_ended"),
        ("batch_abcdef:0:started", "turn_started"),
    ]
    ended, started = mapped
    assert ended.payload == {"actor": "player:hero-1"}
    assert ended.actor_ref == "player:hero-1"
    assert ended.round_index == 2 and ended.turn_index == 1
    assert started.payload == {
        "actor": "enemy:goblin",
        "round": 2,
        "turn_index": 1,
    }
    assert started.actor_ref == "enemy:goblin"
    assert started.round_index == 2 and started.turn_index == 1


def test_turn_advanced_skips_missing_previous_actor_or_non_integer_indices() -> None:
    only_started = map_dnd2024_batch(_batch({
        "type": "dnd2024.turn.advanced",
        "round": 3,
        "turn_index": 2,
        "actor_id": "player:hero-1",
    }))
    assert [item.event_type for item in only_started] == ["turn_started"]
    assert only_started[0].payload == {
        "actor": "player:hero-1",
        "round": 3,
        "turn_index": 2,
    }

    boolean_round = map_dnd2024_batch(_batch({
        "type": "dnd2024.turn.advanced",
        "round": True,
        "turn_index": 0,
        "actor_id": "player:hero-1",
        "previous_actor_id": "enemy:goblin",
    }))
    assert [item.event_type for item in boolean_round] == ["turn_ended"]
    assert boolean_round[0].payload == {"actor": "enemy:goblin"}
    assert boolean_round[0].round_index is None and boolean_round[0].turn_index is None


def test_damage_applied_maps_only_hp_loss_events() -> None:
    mapped = map_dnd2024_batch(_batch(
        {
            "type": "resource.changed", "resource": "hp", "target_id": "enemy:goblin",
            "delta": -7, "amount": 7, "damage_type": "fire",
            "source_actor_id": "player:hero-1",
        },
        {
            "type": "resource.changed", "resource": "hp", "target_id": "player:hero-1",
            "delta": -2, "amount": 2, "healing": True,
        },
        {"type": "resource.changed", "resource": "hp", "target_id": "player:hero-1", "delta": 5},
        {"type": "resource.changed", "resource": "hp", "target_id": "player:hero-1", "delta": 0},
        {"type": "resource.changed", "resource": "temp_hp", "target_id": "player:hero-1", "delta": -3},
        {"type": "resource.changed", "resource": "hp", "target_id": "nobody", "delta": -3},
        {
            "type": "resource.changed", "resource": "hp", "target_id": "player:hero-1",
            "delta": -4, "source_actor_id": "enemy:goblin",
        },
    ))
    assert [item.event_type for item in mapped] == ["damage_applied", "damage_applied"]
    first, second = mapped
    assert first.event_id == "batch_abcdef:0"
    assert first.payload == {"target": "enemy:goblin", "amount": 7, "damage_type": "fire"}
    assert first.actor_ref == "player:hero-1"
    assert second.event_id == "batch_abcdef:6"
    assert second.payload == {"target": "player:hero-1", "amount": 4}
    assert second.actor_ref == "enemy:goblin"


def test_condition_applied_maps_optional_duration_and_rounds() -> None:
    mapped = map_dnd2024_batch(_batch(
        {
            "type": "condition.applied", "target_id": "enemy:goblin",
            "condition": "frightened", "duration": "target_turn_end",
            "turns_remaining": 2, "source_actor_id": "player:hero-1",
        },
        {
            "type": "condition.applied", "target_id": "player:hero-1",
            "condition": "prone", "duration_rounds": 1,
        },
        {"type": "condition.applied", "target_id": "enemy:goblin"},
        {
            "type": "condition.removed", "target_id": "enemy:goblin",
            "condition": "prone",
        },
    ))
    assert [item.event_type for item in mapped] == [
        "condition_applied", "condition_applied",
    ]
    first, second = mapped
    assert first.payload == {
        "target": "enemy:goblin",
        "condition": "frightened",
        "duration": "target_turn_end",
        "rounds": 2,
    }
    assert first.actor_ref == "player:hero-1"
    assert second.payload == {"target": "player:hero-1", "condition": "prone", "rounds": 1}
    assert second.actor_ref == "player:hero-1"


def test_mapping_is_deterministic_and_ignores_invalid_batches() -> None:
    batch = _batch({
        "type": "resource.changed", "resource": "hp", "target_id": "npc:ally",
        "delta": -1,
    })
    assert map_dnd2024_batch(batch) == map_dnd2024_batch(batch)
    assert map_dnd2024_batch({"events": []}) == ()
    assert map_dnd2024_batch({"batch_id": "batch_x", "events": "nope"}) == ()
    assert map_dnd2024_batch(_batch("bad", {"type": "dnd2024.combat.started"})) == ()


def test_combat_started_emits_first_turn_started() -> None:
    mapped = map_dnd2024_batch(_batch({
        "type": "dnd2024.combat.started",
        "round": 1,
        "turn_index": 1,
        "turn_slots": [
            {"actor_id": "player:hero-1", "slot_id": "player:hero-1#1"},
            {"actor_id": "enemy:goblin", "slot_id": "enemy:goblin#1"},
        ],
    }))
    assert len(mapped) == 1
    event = mapped[0]
    assert (event.event_id, event.event_type) == ("batch_abcdef:0:started", "turn_started")
    assert event.payload == {"actor": "enemy:goblin", "round": 1, "turn_index": 1}
    assert event.actor_ref == "enemy:goblin"
    assert (event.round_index, event.turn_index) == (1, 1)


def test_preserves_companion_and_summon_refs_in_events() -> None:
    mapped = map_dnd2024_batch(_batch(
        {
            "type": "resource.changed", "resource": "hp", "target_id": "companion:wolf",
            "delta": -3, "source_actor_id": "enemy:goblin",
        },
        {
            "type": "condition.applied", "target_id": "summon:spirit",
            "condition": "prone", "source_actor_id": "player:hero-1",
        },
    ))
    assert mapped[0].payload["target"] == "companion:wolf"
    assert mapped[0].actor_ref == "enemy:goblin"
    assert mapped[1].payload["target"] == "summon:spirit"


def test_batch_tracks_turn_context_for_later_events() -> None:
    mapped = map_dnd2024_batch(_batch(
        {"type": "dnd2024.turn.advanced", "round": 2, "turn_index": 0,
         "actor_id": "player:hero-1", "previous_actor_id": "enemy:goblin"},
        {"type": "resource.changed", "resource": "hp", "target_id": "enemy:goblin",
         "delta": -4, "source_actor_id": "player:hero-1"},
        {"type": "dnd2024.turn.advanced", "round": 2, "turn_index": 1,
         "actor_id": "enemy:goblin", "previous_actor_id": "player:hero-1"},
        {"type": "condition.applied", "target_id": "player:hero-1",
         "condition": "prone", "source_actor_id": "enemy:goblin"},
    ))
    damage = next(item for item in mapped if item.event_type == "damage_applied")
    condition = next(item for item in mapped if item.event_type == "condition_applied")
    assert (damage.round_index, damage.turn_index) == (2, 0)
    assert (condition.round_index, condition.turn_index) == (2, 1)


def test_skips_mechanics_sourced_events_and_mechanics_damage_batches() -> None:
    mapped = map_dnd2024_batch(_batch(
        {
            "type": "resource.changed", "resource": "hp", "target_id": "enemy:goblin",
            "delta": -5, "source": "mechanics",
        },
        {
            "type": "condition.applied", "target_id": "enemy:goblin",
            "condition": "prone", "source": "mechanics",
        },
        {
            "type": "resource.changed", "resource": "hp", "target_id": "enemy:goblin",
            "delta": -2, "source_actor_id": "player:hero-1",
        },
    ))
    assert len(mapped) == 1
    assert mapped[0].event_type == "damage_applied"
    assert mapped[0].payload["amount"] == 2

    damage_batch = {
        **_batch({
            "type": "resource.changed", "resource": "hp", "target_id": "enemy:goblin",
            "delta": -5,
        }),
        "intent_type": "mechanics.damage",
    }
    assert map_dnd2024_batch(damage_batch) == ()
