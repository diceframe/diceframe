"""S0-SUMMON S5: scene objects carry battlefield remains and their lifecycle."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.reducer_scene_objects import record_remains_on_death
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError, stable_batch_id

from dnd2024_monk_common import SequenceRng, goblin, monk_draft

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
ENEMY2 = "enemy:goblin-2"
LIVE = "enemy:goblin-9"
REMAINS = "remains:enemy:goblin-1"
BOARD = {
    "id": "scene:yard",
    "width": 12,
    "height": 9,
    "cell_size": 5,
    "distance_metric": "dnd2024",
    "walls": [],
}
GRID_SPATIAL = {
    PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 3, "y": 2}, LIVE: {"x": 11, "y": 8},
}


@lru_cache(maxsize=None)
def _sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _instance(sheet: dict):
    instance = GameInstance(
        game_key=("test", "dnd2024-scene-objects", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Hero", "character_sheet": deepcopy(sheet),
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    engine = Dnd2024CombatEngine(BUNDLE, EncounterAccess.sandbox())
    return engine, instance


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _version(instance) -> int:
    return int(_state(instance).get("version", 0) or 0)


def _combat(instance) -> dict:
    return _state(instance)["combat"]


def _objects(instance) -> dict:
    return _combat(instance).get("scene_objects") or {}


def _canonical(instance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _enemy(
    ident: str = "goblin-1", *, position: int = 10, hp: int = 1,
    size: str = "small", creature_type: str = "humanoid", name: str = "Goblin",
) -> dict:
    row = goblin(position=position, hp=hp)
    row.update({
        "id": ident, "name": name, "size": size,
        "creature_type": creature_type,
    })
    return row


def _live() -> dict:
    return _enemy("goblin-9", position=25, hp=50, name="Ogre")


def _start(engine, instance, *, enemies=None, board=None, spatial=None):
    payload = {
        "intent_id": f"start-{_version(instance)}",
        "type": "combat.start",
        "expected_version": _version(instance),
        "submitted_by": "gm",
        "enemies": enemies if enemies is not None else [_enemy(), _live()],
        "player_positions": {"gm": 5},
    }
    if board is not None:
        payload["board"] = deepcopy(board)
        payload["spatial_positions"] = deepcopy(spatial or GRID_SPATIAL)
    resolved = engine.resolve_intent(instance, payload, SequenceRng([3, 20, 2, 15]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _combat_ready(*, enemies=None, board=None, spatial=None):
    engine, instance = _instance(_sheet())
    _start(engine, instance, enemies=enemies, board=board, spatial=spatial)
    return engine, instance


def _grid_ready(*, enemies=None, spatial=None):
    return _combat_ready(
        enemies=enemies, board=BOARD, spatial=spatial or GRID_SPATIAL,
    )


def _batch(instance, events: list[dict]) -> dict:
    version = _version(instance)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    return {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:scene",
    }


def _apply(engine, instance, events: list[dict]) -> list[dict]:
    result = engine.apply_batch(instance, _batch(instance, events))
    assert result["applied"] is True
    return result["event_batch"]["events"]


def _kill(engine, instance, actor_id: str, amount: int = 50) -> list[dict]:
    return _apply(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": actor_id,
        "delta": -amount, "amount": amount, "damage_type": "necrotic",
        "critical": False, "rolls": [], "source_actor_id": PLAYER,
    }])


def _kill_humanoid_to_death(engine, instance, actor_id: str) -> list[dict]:
    events: list[dict] = []
    for _ in range(4):
        events = _kill(engine, instance, actor_id)
    return events


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event["type"] == kind]


def _seed_companion(instance, companion_id: str = "mira", position: int = 12) -> str:
    state = _state(instance)
    state.setdefault("party", {}).setdefault("companions", {})[companion_id] = {
        "ruleset_character": deepcopy(_canonical(instance)),
    }
    actor_id = f"companion:{companion_id}"
    _combat(instance)["positions"][actor_id] = position
    return actor_id


# --- A. death materialises remains -------------------------------------------


def test_humanoid_enemy_death_creates_one_remains_object_with_created_event() -> None:
    engine, instance = _combat_ready()
    events = _kill(engine, instance, ENEMY)
    record = {
        "id": REMAINS,
        "kind": "remains.corpse",
        "location": {"position": 10},
        "size": "small",
        "provenance": f"defeated:{ENEMY}",
        "attrs": {"creature_type": "humanoid"},
        "state": "available",
    }
    assert _objects(instance) == {REMAINS: record}
    assert _of_type(events, "dnd2024.scene_object.created") == [
        {"type": "dnd2024.scene_object.created", "object": record},
    ]
    # The object is not an actor and does not join positions/initiative.
    assert REMAINS not in _combat(instance)["positions"]
    assert REMAINS not in _combat(instance)["initiative"]
    assert all(
        target["actor_id"] != REMAINS
        for target in engine._all_targets(instance, _combat(instance))
    )
    # A second hit on the downed enemy does not duplicate the object/event.
    events = _kill(engine, instance, ENEMY)
    assert _of_type(events, "dnd2024.scene_object.created") == []
    assert list(_objects(instance)) == [REMAINS]


def test_replaying_the_resolved_death_batch_is_a_duplicate_noop() -> None:
    engine, instance = _combat_ready()
    dead_event = {
        "type": "resource.changed", "resource": "hp", "target_id": ENEMY,
        "delta": -50, "amount": 50, "damage_type": "necrotic",
        "critical": False, "rolls": [], "source_actor_id": PLAYER,
    }
    batch = _batch(instance, [dead_event])
    first = engine.apply_batch(instance, batch)
    assert first["applied"] is True
    assert len(first["event_batch"]["events"]) > 1
    before = deepcopy(_objects(instance))
    replay = engine.apply_batch(instance, batch)
    assert replay["duplicate"] is True
    assert replay["applied"] is False
    assert _objects(instance) == before
    assert "derived_events_from" not in replay["event_batch"]


def test_replaying_the_full_recorded_death_batch_is_a_duplicate_noop() -> None:
    engine, instance = _combat_ready()
    batch = _batch(instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": ENEMY,
        "delta": -50, "amount": 50, "damage_type": "necrotic",
        "critical": False, "rolls": [], "source_actor_id": PLAYER,
    }])
    first = engine.apply_batch(instance, batch)
    assert first["applied"] is True
    recorded = deepcopy(ruleset_runtime.event_ledger(instance)[-1])
    assert recorded["derived_events_from"] == 1
    assert len(recorded["events"]) > 1
    before = deepcopy(_objects(instance))
    replay = engine.apply_batch(instance, recorded)
    assert replay["duplicate"] is True
    assert replay["applied"] is False
    assert _objects(instance) == before
    assert "derived_events_from" not in replay["event_batch"]


def test_truncated_ordinary_batch_conflicts_instead_of_duplicating() -> None:
    engine, instance = _combat_ready()
    batch = _batch(instance, [
        {
            "type": "resource.changed", "resource": "hp", "target_id": LIVE,
            "delta": -1, "amount": 1, "damage_type": "slashing",
            "critical": False, "rolls": [], "source_actor_id": PLAYER,
        },
        {
            "type": "resource.changed", "resource": "hp", "target_id": LIVE,
            "delta": -1, "amount": 1, "damage_type": "slashing",
            "critical": False, "rolls": [], "source_actor_id": PLAYER,
        },
    ])
    first = engine.apply_batch(instance, batch)
    assert first["applied"] is True
    assert len(first["event_batch"]["events"]) == 2
    assert "derived_events_from" not in ruleset_runtime.event_ledger(instance)[-1]
    before = deepcopy(_state(instance))
    truncated = {**batch, "events": batch["events"][:1]}
    with pytest.raises(EventBatchError) as excinfo:
        engine.apply_batch(instance, truncated)
    assert str(excinfo.value) == "batch_id conflicts with recorded events"
    assert _state(instance) == before


def test_grid_death_keeps_the_actor_cell_in_the_remains_location() -> None:
    engine, instance = _grid_ready()
    events = _kill(engine, instance, ENEMY)
    assert _objects(instance)[REMAINS]["location"] == {"cell": {"x": 3, "y": 2}}
    assert len(_of_type(events, "dnd2024.scene_object.created")) == 1
    assert "remains:enemy:goblin-1" not in _combat(instance)["spatial_position"]


def test_non_humanoid_death_leaves_no_scene_object() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("wolf-1", position=11, creature_type="beast", size="medium", name="Wolf"),
        _live(),
    ])
    events = _kill(engine, instance, "enemy:wolf-1")
    assert _objects(instance) == {}
    assert _of_type(events, "dnd2024.scene_object.created") == []
    events = _kill(engine, instance, "enemy:wolf-1")
    assert _objects(instance) == {}
    assert _of_type(events, "dnd2024.scene_object.created") == []


def test_large_humanoid_leaves_a_large_remains_object_for_casting_to_refuse() -> None:
    engine, instance = _combat_ready(enemies=[
        _enemy("ogre-1", position=12, size="large", name="Ogre"),
        _live(),
    ])
    _kill(engine, instance, "enemy:ogre-1")
    object_id = "remains:enemy:ogre-1"
    assert _objects(instance)[object_id] == {
        "id": object_id,
        "kind": "remains.corpse",
        "location": {"position": 12},
        "size": "large",
        "provenance": "defeated:enemy:ogre-1",
        "attrs": {"creature_type": "humanoid"},
        "state": "available",
    }


def test_player_unconscious_does_not_leave_remains_but_death_does() -> None:
    engine, instance = _combat_ready()
    for _ in range(3):
        events = _kill(engine, instance, PLAYER)
        assert _of_type(events, "dnd2024.scene_object.created") == []
        assert _objects(instance) == {}
    assert "dead" not in (_canonical(instance)["conditions"])
    events = _kill(engine, instance, PLAYER)
    object_id = f"remains:{PLAYER}"
    assert _of_type(events, "dnd2024.scene_object.created") == [{
        "type": "dnd2024.scene_object.created",
        "object": _objects(instance)[object_id],
    }]
    assert _objects(instance)[object_id] == {
        "id": object_id,
        "kind": "remains.corpse",
        "location": {"position": 5},
        "size": str(_canonical(instance)["identity"]["size"]).lower(),
        "provenance": f"defeated:{PLAYER}",
        "attrs": {"creature_type": "humanoid"},
        "state": "available",
    }


def test_death_save_failure_and_condition_applied_dead_create_remains() -> None:
    engine, instance = _combat_ready()
    events = _apply(engine, instance, [{
        "type": "dnd2024.death_save.resolved", "actor_id": PLAYER,
        "successes": 0, "failures": 3, "dead": True,
    }])
    object_id = f"remains:{PLAYER}"
    assert object_id in _objects(instance)
    assert _objects(instance)[object_id]["provenance"] == f"defeated:{PLAYER}"
    assert len(_of_type(events, "dnd2024.scene_object.created")) == 1

    engine, instance = _combat_ready()
    events = _apply(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER,
        "condition": "dead", "source": "gm",
    }])
    assert object_id in _objects(instance)
    assert len(_of_type(events, "dnd2024.scene_object.created")) == 1

    engine, instance = _combat_ready()
    _apply(engine, instance, [{
        "type": "condition.applied", "target_id": ENEMY,
        "condition": "defeated", "source": "gm",
    }])
    assert REMAINS in _objects(instance)


def test_companion_death_creates_remains_from_its_canonical_sheet() -> None:
    engine, instance = _combat_ready()
    companion = _seed_companion(instance)
    events: list[dict] = []
    for _ in range(4):
        events = _kill(engine, instance, companion)
    object_id = f"remains:{companion}"
    assert object_id in _objects(instance)
    assert _objects(instance)[object_id]["location"] == {"position": 12}
    assert _objects(instance)[object_id]["provenance"] == f"defeated:{companion}"
    assert len(_of_type(events, "dnd2024.scene_object.created")) == 1


def test_missing_species_data_fails_closed_without_a_remains_object() -> None:
    engine, instance = _combat_ready()
    snapshot = {
        "characters": {"gm": deepcopy(_canonical(instance))},
        "ruleset_state": {"combat": deepcopy(_combat(instance)), "party": {}},
    }
    snapshot["characters"]["gm"]["identity"]["species_ref"] = "species:unknown"
    snapshot["characters"]["gm"].setdefault("sources", {})["species_ref"] = "species:unknown"
    snapshot["characters"]["gm"]["conditions"] = {"dead": {"source": "test"}}
    combat = snapshot["ruleset_state"]["combat"]
    assert record_remains_on_death(snapshot, combat, BUNDLE, PLAYER) is None
    assert not combat.get("scene_objects")


# --- B. revival and event validation -----------------------------------------


def test_revival_removes_the_sourced_remains_and_a_later_death_recreates_it() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    events = _apply(engine, instance, [{
        "type": "dnd2024.character.revived", "actor_id": ENEMY, "hp": 10,
    }])
    assert _objects(instance) == {}
    assert _of_type(events, "dnd2024.scene_object.removed") == [{
        "type": "dnd2024.scene_object.removed",
        "object_id": REMAINS,
        "reason": "revived",
    }]
    events = _kill(engine, instance, ENEMY)
    assert REMAINS in _objects(instance)
    assert len(_of_type(events, "dnd2024.scene_object.created")) == 1
    # A consumed object is removed too; its summons are not touched here.
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.consumed",
        "object_id": REMAINS, "consumed_by": "summon:test:1",
    }])
    assert _objects(instance)[REMAINS]["state"] == "consumed"
    events = _apply(engine, instance, [{
        "type": "dnd2024.character.revived", "actor_id": ENEMY, "hp": 10,
    }])
    assert _objects(instance) == {}
    assert len(_of_type(events, "dnd2024.scene_object.removed")) == 1


def test_player_revival_removes_only_objects_from_that_actor() -> None:
    engine, instance = _combat_ready()
    _kill(engine, instance, ENEMY)
    _kill_humanoid_to_death(engine, instance, PLAYER)
    assert f"remains:{PLAYER}" in _objects(instance)
    events = _apply(engine, instance, [{
        "type": "dnd2024.character.revived", "actor_id": PLAYER, "hp": 7,
    }])
    assert list(_objects(instance)) == [REMAINS]
    assert _of_type(events, "dnd2024.scene_object.removed") == [{
        "type": "dnd2024.scene_object.removed",
        "object_id": f"remains:{PLAYER}",
        "reason": "revived",
    }]


def _record(object_id: str = "remains:test:1", **overrides) -> dict:
    record = {
        "id": object_id,
        "kind": "remains.corpse",
        "location": {"position": 7},
        "size": "small",
        "provenance": "authored",
        "attrs": {"creature_type": "humanoid"},
        "state": "available",
    }
    record.update(overrides)
    return record


def test_scene_object_created_is_idempotent_and_refuses_conflicting_records() -> None:
    engine, instance = _combat_ready()
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.created", "object": _record(),
    }])
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.created", "object": _record(),
    }])
    assert list(_objects(instance)) == ["remains:test:1"]
    with pytest.raises(EventBatchError) as excinfo:
        engine.apply_batch(instance, _batch(instance, [{
            "type": "dnd2024.scene_object.created",
            "object": _record(size="medium"),
        }]))
    assert str(excinfo.value) == "scene object id already exists"
    with pytest.raises(EventBatchError) as excinfo:
        engine.apply_batch(instance, _batch(instance, [{
            "type": "dnd2024.scene_object.created",
            "object": _record(unknown="x"),
        }]))
    assert str(excinfo.value) == "scene object record is invalid"
    with pytest.raises(EventBatchError) as excinfo:
        engine.apply_batch(instance, _batch(instance, [{
            "type": "dnd2024.scene_object.created",
            "object": _record(location={"cell": {"x": 1}}),
        }]))
    assert str(excinfo.value) == "scene object location is invalid"
    assert _objects(instance)["remains:test:1"]["size"] == "small"


def test_scene_object_consumed_and_removed_reducer_guards() -> None:
    engine, instance = _combat_ready()
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.created", "object": _record(),
    }])
    with pytest.raises(EventBatchError) as excinfo:
        engine.apply_batch(instance, _batch(instance, [{
            "type": "dnd2024.scene_object.consumed",
            "object_id": "remains:missing", "consumed_by": "summon:test:1",
        }]))
    assert str(excinfo.value) == "scene object does not exist"
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.consumed",
        "object_id": "remains:test:1", "consumed_by": "summon:test:1",
    }])
    assert _objects(instance)["remains:test:1"]["state"] == "consumed"
    assert _objects(instance)["remains:test:1"]["consumed_by"] == "summon:test:1"
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.consumed",
        "object_id": "remains:test:1", "consumed_by": "summon:test:1",
    }])
    with pytest.raises(EventBatchError) as excinfo:
        engine.apply_batch(instance, _batch(instance, [{
            "type": "dnd2024.scene_object.consumed",
            "object_id": "remains:test:1", "consumed_by": "summon:other:2",
        }]))
    assert str(excinfo.value) == "scene object was already consumed"
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.removed",
        "object_id": "remains:test:1", "reason": "revived",
    }])
    assert _objects(instance) == {}
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.removed",
        "object_id": "remains:test:1", "reason": "revived",
    }])
    assert _objects(instance) == {}


# --- C. projection -----------------------------------------------------------


def test_gameplay_view_lists_only_available_objects_without_internal_fields() -> None:
    engine, instance = _combat_ready()
    view = engine.gameplay_view(instance)
    assert "scene_objects" not in view["combat"]
    _kill(engine, instance, ENEMY)
    view = engine.gameplay_view(instance)
    assert view["combat"]["scene_objects"] == [{
        "id": REMAINS,
        "kind": "remains.corpse",
        "location": {"position": 10},
        "size": "small",
        "attrs": {"creature_type": "humanoid"},
    }]
    assert "provenance" not in view["combat"]["scene_objects"][0]
    assert "state" not in view["combat"]["scene_objects"][0]
    assert "consumed_by" not in view["combat"]["scene_objects"][0]
    # Objects do not appear in the actor lists or as actor views.
    actor_ids = [actor["actor_id"] for actor in view["combat"]["actors"]]
    assert all(not actor_id.startswith("remains:") for actor_id in actor_ids)
    with pytest.raises(CombatIntentError):
        engine._actor_view(instance, _combat(instance), REMAINS)
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.created",
        "object": _record("remains:a", location={"position": 8}),
    }])
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.consumed",
        "object_id": REMAINS, "consumed_by": "summon:test:1",
    }])
    view = engine.gameplay_view(instance)
    assert [row["id"] for row in view["combat"]["scene_objects"]] == ["remains:a"]
    _apply(engine, instance, [{
        "type": "dnd2024.scene_object.consumed",
        "object_id": "remains:a", "consumed_by": "summon:test:2",
    }])
    assert "scene_objects" not in engine.gameplay_view(instance)["combat"]
