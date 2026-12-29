"""Canonical snapshot projection tests (L3b, ABI §6.1)."""

from __future__ import annotations

import json

import pytest

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.plugin_host.mechanics import (
    MechanicsRuntimeError,
    build_canonical_state,
)
from src.plugin_host.mechanics.payload import canonical_json
from src.plugin_host.mechanics.snapshot import (
    SNAPSHOT_KEYS_BY_HOOK,
    parse_entity_ref,
)


def _error_code(callable_, *args, **kwargs) -> str:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value.code


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_snap")
    instance.rule_id = "dnd2024"
    instance.world_id = "world-1"
    instance.state = GameState.ACTIVE_ACTION
    instance.players["hero-1"] = {"name": "Hero", "sheet": {"hp": 12, "notes": "private"}}
    instance.npcs["goblin"] = {"name": "Goblin", "hp": 7, "secret": "ambush"}
    instance.npcs["ally"] = {"name": "Ally", "hp": 5}
    instance.log = [{"type": "chat", "text": "secret log line"}]
    instance.modules["ruleset_runtime"] = {
        "schema_version": 1,
        "binding": {},
        "state": {"combat": {"round": 3, "turn_index": 2}},
        "event_ledger": [],
    }
    return instance


def test_hook_key_table_is_fixed() -> None:
    assert SNAPSHOT_KEYS_BY_HOOK == {
        "derive": ("subject",),
        "available_actions": ("game", "subject"),
        "resolve": ("game", "subject", "targets"),
        "on_event": ("game", "subject"),
    }


def test_derive_snapshot_contains_only_the_subject() -> None:
    snapshot = build_canonical_state(_instance(), hook="derive", subject_ref="player:hero-1")
    assert set(snapshot) == {"subject"}
    assert snapshot["subject"]["ref"] == "player:hero-1"
    assert snapshot["subject"]["entity"] == {
        "name": "Hero", "sheet": {"hp": 12, "notes": "private"},
    }


def test_available_actions_includes_trimmed_game_summary() -> None:
    instance = _instance()
    snapshot = build_canonical_state(
        instance,
        hook="available_actions",
        subject_ref="player:hero-1",
        round_index=3,
        turn_index=2,
    )
    assert set(snapshot) == {"game", "subject"}
    assert snapshot["game"] == {
        "rule_id": "dnd2024",
        "state": "active_action",
        "world_id": "world-1",
        "round": 3,
        "turn": 2,
    }
    # round/turn come from explicit caller input, never from ruleset-private state.
    omitted = build_canonical_state(
        instance, hook="available_actions", subject_ref="player:hero-1",
    )
    assert "round" not in omitted["game"]
    assert "turn" not in omitted["game"]
    serialized = canonical_json(snapshot).decode("utf-8")
    assert "secret log line" not in serialized
    assert "goblin" not in serialized
    assert "modules" not in snapshot


def test_resolve_snapshot_targets_are_trimmed_for_seat_viewers() -> None:
    snapshot = build_canonical_state(
        _instance(),
        hook="resolve",
        subject_ref="player:hero-1",
        target_refs=("npc:goblin", "npc:ally"),
        viewer_is_gm=False,
    )
    assert set(snapshot) == {"game", "subject", "targets"}
    assert [item["ref"] for item in snapshot["targets"]] == ["npc:goblin", "npc:ally"]
    assert snapshot["targets"] == [
        {"entity": {"ref": "npc:goblin", "name": "Goblin"}, "ref": "npc:goblin"},
        {"entity": {"ref": "npc:ally", "name": "Ally"}, "ref": "npc:ally"},
    ]
    assert snapshot["subject"]["entity"]["sheet"]["notes"] == "private"


def test_gm_targets_are_full_and_subject_target_stays_full() -> None:
    instance = _instance()
    gm_snapshot = build_canonical_state(
        instance,
        hook="resolve",
        subject_ref="player:hero-1",
        target_refs=("npc:goblin",),
        viewer_is_gm=True,
    )
    assert gm_snapshot["targets"][0]["entity"] == {
        "name": "Goblin", "hp": 7, "secret": "ambush",
    }
    self_snapshot = build_canonical_state(
        instance,
        hook="resolve",
        subject_ref="player:hero-1",
        target_refs=("player:hero-1",),
        viewer_is_gm=False,
    )
    assert self_snapshot["targets"][0]["entity"] == instance.players["hero-1"]


def test_duplicate_target_refs_collapse_in_order() -> None:
    snapshot = build_canonical_state(
        _instance(),
        hook="resolve",
        subject_ref="player:hero-1",
        target_refs=("npc:goblin", "npc:ally", "npc:goblin"),
    )
    assert [item["ref"] for item in snapshot["targets"]] == ["npc:goblin", "npc:ally"]


def test_target_refs_are_ignored_for_non_resolve_hooks() -> None:
    snapshot = build_canonical_state(
        _instance(),
        hook="on_event",
        subject_ref="player:hero-1",
        target_refs=("npc:goblin",),
    )
    assert set(snapshot) == {"game", "subject"}


def test_actor_ref_resolves_players_then_npcs() -> None:
    instance = _instance()
    assert build_canonical_state(instance, hook="derive", subject_ref="actor:hero-1")[
        "subject"
    ]["entity"]["name"] == "Hero"
    assert build_canonical_state(instance, hook="derive", subject_ref="actor:goblin")[
        "subject"
    ]["entity"]["name"] == "Goblin"
    assert parse_entity_ref("actor:goblin") == ("actor", "goblin")


def test_full_entity_projection_drops_internal_fields() -> None:
    instance = _instance()
    instance.players["hero-1"]["control"] = {"mode": "human"}
    instance.players["hero-1"]["_debug"] = "internal"
    instance.players["hero-1"]["sheet"]["_hidden"] = True
    snapshot = build_canonical_state(instance, hook="derive", subject_ref="player:hero-1")
    entity = snapshot["subject"]["entity"]
    assert "control" not in entity
    assert "_debug" not in entity
    assert "_hidden" not in entity["sheet"]
    assert entity["name"] == "Hero"
    assert entity["sheet"]["notes"] == "private"


def test_snapshot_is_a_deep_copy() -> None:
    instance = _instance()
    snapshot = build_canonical_state(instance, hook="derive", subject_ref="player:hero-1")
    snapshot["subject"]["entity"]["sheet"]["hp"] = 0
    assert instance.players["hero-1"]["sheet"]["hp"] == 12


def test_snapshot_is_deterministic_bytes() -> None:
    instance = _instance()
    first = canonical_json(
        build_canonical_state(instance, hook="resolve", subject_ref="player:hero-1", target_refs=("npc:goblin",))
    )
    second = canonical_json(
        build_canonical_state(instance, hook="resolve", subject_ref="player:hero-1", target_refs=("npc:goblin",))
    )
    assert first == second


@pytest.mark.parametrize(
    "kwargs,code",
    [
        ({"hook": "migrate", "subject_ref": "player:hero-1"}, "mechanics_unknown_hook"),
        ({"hook": "derive", "subject_ref": ""}, "mechanics_payload_invalid"),
        ({"hook": "derive", "subject_ref": "player:missing"}, "mechanics_payload_invalid"),
        ({"hook": "derive", "subject_ref": "hero-1"}, "mechanics_payload_invalid"),
        ({"hook": "derive", "subject_ref": "player:"}, "mechanics_payload_invalid"),
        (
            {"hook": "resolve", "subject_ref": "player:hero-1", "target_refs": ("npc:missing",)},
            "mechanics_payload_invalid",
        ),
        (
            {"hook": "resolve", "subject_ref": "player:hero-1", "target_refs": ("",)},
            "mechanics_payload_invalid",
        ),
    ],
)
def test_snapshot_fail_closed_paths(kwargs: dict, code: str) -> None:
    assert _error_code(build_canonical_state, _instance(), **kwargs) == code


def test_snapshot_is_much_smaller_than_the_persisted_projection() -> None:
    instance = _instance()
    instance.players["hero-1"]["history"] = ["x" * 200 for _ in range(50)]
    instance.npcs["goblin"]["lore"] = ["y" * 200 for _ in range(50)]
    instance.log = [{"type": "chat", "text": "z" * 400} for _ in range(100)]
    persisted = json.dumps(instance.to_dict(), default=str, ensure_ascii=False)
    snapshot = canonical_json(
        build_canonical_state(instance, hook="available_actions", subject_ref="player:hero-1")
    )
    assert len(snapshot) * 5 < len(persisted)

def test_entity_resolver_port_resolves_ruleset_combat_entities() -> None:
    instance = _instance()
    seen: list[str] = []

    def resolver(ref: str):
        seen.append(ref)
        if ref == "enemy:goblin":
            return {"name": "Goblin", "health": {"hp": 7}, "conditions": {}}
        if ref == "companion:wolf":
            return {"name": "Wolf", "health": {"hp": 4}}
        return None

    snapshot = build_canonical_state(
        instance,
        hook="resolve",
        subject_ref="enemy:goblin",
        target_refs=("companion:wolf",),
        viewer_is_gm=True,
        entity_resolver=resolver,
    )
    assert snapshot["subject"]["entity"]["name"] == "Goblin"
    assert snapshot["targets"][0]["entity"]["name"] == "Wolf"
    assert seen == ["enemy:goblin", "companion:wolf"]
    # Without the resolver, ruleset-only refs fail closed.
    assert _error_code(
        build_canonical_state, instance, hook="derive", subject_ref="enemy:goblin",
    ) == "mechanics_payload_invalid"
    # A resolver returning None falls back to the default player/npc lookup.
    fallback = build_canonical_state(
        instance, hook="derive", subject_ref="player:hero-1",
        entity_resolver=lambda ref: None,
    )
    assert fallback["subject"]["entity"]["name"] == "Hero"


def test_snapshot_omits_host_floats_so_canonical_json_stays_abi_safe() -> None:
    instance = _instance()
    instance.players["hero-1"]["sheet"]["carrying"] = {
        "capacity_lb": 255,
        "carried_weight_lb": 148.36,
        "remaining_lb": 106.64,
        "samples": [1, 2.5, "ok"],
    }
    snapshot = build_canonical_state(instance, hook="derive", subject_ref="player:hero-1")
    carrying = snapshot["subject"]["entity"]["sheet"]["carrying"]
    assert carrying == {"capacity_lb": 255, "samples": [1, "ok"]}
    encoded = canonical_json(snapshot)
    assert b"carried_weight_lb" not in encoded
    assert b"255" in encoded
