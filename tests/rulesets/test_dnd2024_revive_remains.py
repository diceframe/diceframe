"""GAP-109 / S0-REVIVE-REM1: revive, remains consumption and undead summon consistency."""

from __future__ import annotations

import itertools
from copy import deepcopy

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.scene_objects import (
    consumed_remains_ids,
    restore_remains_record,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id

from dnd2024_monk_common import SequenceRng
from tests.rulesets.test_dnd2024_undead import (
    BOARD,
    GRID_SPATIAL,
    _enemy,
    _sheet as undead_cleric_sheet,
)
from tests.rulesets.test_dnd2024_revive_penalty import (
    NoRollRng,
    _field_cast,
    _field_setup,
)

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
PLAYER = "player:gm"
ALLY = "player:ally"
REM_ID = f"remains:{ALLY}"
ZOMBIE_ID = "animate_dead:gm:1"
ZOMBIE_ACTOR = f"summon:{ZOMBIE_ID}"
_IDS = itertools.count(1)


def _next_id(prefix: str) -> str:
    return f"{prefix}-{next(_IDS)}"


def _slots_current(instance: GameInstance) -> dict:
    return instance.get_character_sheet("gm")["ruleset_character"][
        "spellcasting"
    ]["class"]["slots_current"]


def _scene_objects(instance: GameInstance) -> dict:
    return ruleset_runtime.state(instance)["combat"].get("scene_objects") or {}


def _summons(instance: GameInstance) -> dict:
    return (ruleset_runtime.state(instance).get("party") or {}).get("summons") or {}


def _living_ally_sheet() -> dict:
    presets = RUNTIME.builder_choices(None, {"locale": "en"})["quick_presets"]
    preset = next(row for row in presets if row["id"] == "stalwart_guardian")
    return RUNTIME.finalize_character(
        None, {**deepcopy(preset["draft"]), "locale": "en", "name": "Fallen Ally"},
    )


def _combat_engine():
    from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
    from src.rulesets.dnd2024.play import EncounterAccess

    return Dnd2024CombatEngine(BUNDLE, EncounterAccess.sandbox())


def _apply_events(engine, instance: GameInstance, events: list[dict]) -> None:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": _next_id("inject"), "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "test:revive-remains",
    }
    applied = engine.apply_batch(instance, batch)
    assert applied["applied"] is True, applied


def _resolve(engine, instance: GameInstance, **payload) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": _next_id(str(payload.get("type") or "intent")),
        "expected_version": version, "submitted_by": "gm", **payload,
    }
    return engine.resolve_intent(instance, intent, SequenceRng([11] * 12))


def _validate(engine, instance: GameInstance, **payload) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": _next_id("validate"),
        "expected_version": version, "submitted_by": "gm", **payload,
    }
    return engine.validate_intent(instance, intent)


def _set_turn(engine, instance: GameInstance, actor_id: str = PLAYER) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    slots = combat.get("turn_slots") or []
    indexes = [
        index for index, slot in enumerate(slots)
        if str(slot.get("actor_id") or "") == actor_id
    ]
    combat["turn_index"] = indexes[0] if indexes else combat["initiative"].index(actor_id)
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, actor_id),
    )


def _start_dead_ally_combat(*, grid: bool = False):
    """Real combat.start, real death condition (stamps died_at + corpse), real Animate Dead."""

    sheet = deepcopy(undead_cleric_sheet(17))
    magic = sheet["ruleset_character"]["spellcasting"]["class"]
    prepared = magic.setdefault("prepared_spell_refs", [])
    for ref in ("spell:revivify", "spell:wish"):
        if ref not in prepared:
            prepared.append(ref)
    slots = magic.setdefault("slots_current", {})
    slots.update({"3": 3, "5": 2, "9": 2})

    engine = _combat_engine()
    instance = GameInstance(
        game_key=("test", "dnd2024-revive-remains", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Hero", "character_sheet": sheet}
    instance.players["ally"] = {
        "character_name": "Fallen Ally", "character_sheet": _living_ally_sheet(),
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])

    start_payload: dict = {
        "type": "combat.start",
        "enemies": [_enemy("goblin-9", position=20, hp=40, name="Ogre")],
        "player_positions": {"gm": 5, "ally": 5},
    }
    if grid:
        start_payload["board"] = deepcopy(BOARD)
        start_payload["spatial_positions"] = {
            PLAYER: {"x": 1, "y": 1},
            ALLY: {"x": 2, "y": 1},
            "enemy:goblin-9": {"x": 8, "y": 4},
        }
        assert GRID_SPATIAL is not None
    started = _resolve(engine, instance, **start_payload)
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True

    _apply_events(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY,
        "condition": "dead", "source": "test:revive-remains",
    }])
    record = _scene_objects(instance).get(REM_ID)
    assert isinstance(record, dict) and record["state"] == "available", record

    _set_turn(engine, instance)
    animated = _resolve(
        engine, instance, type="cast_spell", actor_id=PLAYER,
        spell_ref="spell:animate_dead", slot_level=3,
        target_ids=[PLAYER], summon_remains=[REM_ID],
    )
    assert animated["ok"] is True, animated
    assert engine.apply_batch(instance, animated["event_batch"])["applied"] is True
    assert _scene_objects(instance)[REM_ID]["state"] == "consumed"
    assert ZOMBIE_ID in _summons(instance)
    assert "dead" in instance.get_character_sheet("ally")["ruleset_character"]["conditions"]
    _set_turn(engine, instance)
    return engine, instance


def _revivify_payload(target: str = ALLY) -> dict:
    return {
        "type": "cast_spell", "actor_id": PLAYER, "spell_ref": "spell:revivify",
        "slot_level": 3, "target_ids": [target],
    }


def _wish_duplicate_revivify_payload(target: str = ALLY) -> dict:
    return {
        "type": "cast_spell", "actor_id": PLAYER, "spell_ref": "spell:wish",
        "slot_level": 9, "branch": "duplicate_spell",
        "replicate": {"spell_ref": "spell:revivify", "target_id": target},
    }


# --- pure helper edges --------------------------------------------------------


def test_pure_helper_edges_are_safe() -> None:
    assert consumed_remains_ids({}, ALLY) == []
    assert consumed_remains_ids(None, ALLY) == []
    assert restore_remains_record({}, "x", "y") is False
    combat = {
        "scene_objects": {
            REM_ID: {
                "id": REM_ID, "kind": "remains.corpse", "provenance": "authored",
                "state": "consumed", "consumed_by": ZOMBIE_ACTOR,
            },
        },
    }
    # Fallback by stable id even if provenance was not defeated:<actor>.
    assert consumed_remains_ids(combat, ALLY) == [REM_ID]
    assert restore_remains_record(combat, REM_ID, "summon:other") is False
    assert combat["scene_objects"][REM_ID]["state"] == "consumed"
    assert restore_remains_record(combat, REM_ID, ZOMBIE_ACTOR) is True
    assert combat["scene_objects"][REM_ID]["state"] == "available"
    assert "consumed_by" not in combat["scene_objects"][REM_ID]


# --- combat entry -------------------------------------------------------------


@pytest.mark.parametrize("grid", [False, True])
def test_combat_revivify_and_wish_duplicate_refused_while_animated(grid: bool) -> None:
    engine, instance = _start_dead_ally_combat(grid=grid)
    slot3_before = _slots_current(instance)["3"]
    slot9_before = _slots_current(instance)["9"]

    check = _validate(engine, instance, **_revivify_payload())
    assert check["ok"] is False and check["code"] == "remains_animated", check
    refused = _resolve(engine, instance, **_revivify_payload())
    assert refused["ok"] is False, refused
    assert _slots_current(instance)["3"] == slot3_before

    # Wish duplicating revivify in combat hits the same per-target rule.
    check_wish = _validate(engine, instance, **_wish_duplicate_revivify_payload())
    assert check_wish["ok"] is False and check_wish["code"] == "remains_animated", check_wish
    refused_wish = _resolve(engine, instance, **_wish_duplicate_revivify_payload())
    assert refused_wish["ok"] is False, refused_wish
    assert _slots_current(instance)["9"] == slot9_before

    # The undead servant and the owner's dead state are untouched by refusals.
    assert ZOMBIE_ID in _summons(instance)
    assert _scene_objects(instance)[REM_ID]["consumed_by"] == ZOMBIE_ACTOR
    assert "dead" in instance.get_character_sheet("ally")["ruleset_character"]["conditions"]


def test_combat_revivify_after_zero_hp_dismiss_and_death_recycle_loop() -> None:
    engine, instance = _start_dead_ally_combat()
    # Kill the zombie through a real HP-change batch: triggers zero_hp dismiss.
    _apply_events(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": ZOMBIE_ACTOR,
        "delta": -100, "amount": 100, "damage_type": "radiant",
        "critical": False, "rolls": [], "source_actor_id": PLAYER,
    }])
    assert ZOMBIE_ID not in _summons(instance)
    restored = _scene_objects(instance)[REM_ID]
    assert restored["state"] == "available" and "consumed_by" not in restored

    _set_turn(engine, instance)
    revived = _resolve(engine, instance, **_revivify_payload())
    assert revived["ok"] is True, revived
    assert engine.apply_batch(instance, revived["event_batch"])["applied"] is True
    canonical = instance.get_character_sheet("ally")["ruleset_character"]
    assert canonical["resources"]["hp"] == 1 and "dead" not in canonical["conditions"]
    assert REM_ID not in _scene_objects(instance)

    # Once dead again, a fresh available corpse is materialised normally.
    _apply_events(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY,
        "condition": "dead", "source": "test:revive-remains",
    }])
    assert _scene_objects(instance)[REM_ID]["state"] == "available"


def test_dismiss_remains_only_restores_matching_consumer_and_non_active_status() -> None:
    engine, instance = _start_dead_ally_combat()
    # Simulate non-active combat (cross-scene / between encounters).
    ruleset_runtime.state(instance)["combat"]["status"] = "ended"
    _apply_events(engine, instance, [{
        "type": "dnd2024.summon.dismissed", "summon_id": ZOMBIE_ID, "reason": "test",
    }])
    assert ZOMBIE_ID not in _summons(instance)
    assert _scene_objects(instance)[REM_ID]["state"] == "available"


def test_caster_death_dismiss_restores_remains() -> None:
    engine, instance = _start_dead_ally_combat()
    # Animate Dead has dismiss_on caster_death: killing the caster via HP loss sweeps it.
    events: list[dict] = [{
        "type": "resource.changed", "resource": "hp", "target_id": PLAYER,
        "delta": -200, "amount": 200, "damage_type": "necrotic",
        "critical": False, "rolls": [], "source_actor_id": "enemy:goblin-9",
    }]
    for _ in range(3):
        events.append({
            "type": "resource.changed", "resource": "hp", "target_id": PLAYER,
            "delta": -1, "amount": 1, "damage_type": "necrotic",
            "critical": False, "rolls": [], "source_actor_id": "enemy:goblin-9",
        })
    _apply_events(engine, instance, events)
    assert "dead" in instance.get_character_sheet("gm")["ruleset_character"]["conditions"]
    assert ZOMBIE_ID not in _summons(instance)
    assert _scene_objects(instance)[REM_ID]["state"] == "available"


# --- field / exploration / GM override consistency ----------------------------


def _field_with_consumed_remains():
    runtime, instance = _field_setup(
        slots={"1": 2, "3": 3, "5": 1, "7": 1, "9": 1},
        ally_died_at=1000, clock=1000,
    )
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    prepared = canonical["spellcasting"]["class"]["prepared_spell_refs"]
    if "spell:wish" not in prepared:
        prepared.append("spell:wish")
    state = ruleset_runtime.state(instance)
    combat_bucket = state.setdefault("combat", {})
    assert isinstance(combat_bucket, dict)
    combat_bucket["scene_objects"] = {
        REM_ID: {
            "id": REM_ID, "kind": "remains.corpse", "location": {"position": 5},
            "size": "medium", "provenance": f"defeated:{ALLY}",
            "attrs": {"creature_type": "humanoid"},
            "state": "consumed", "consumed_by": ZOMBIE_ACTOR,
        },
    }
    state["party"] = {"summons": {
        ZOMBIE_ID: {
            "summon_id": ZOMBIE_ID, "actor_id": ZOMBIE_ACTOR,
            "owner_actor_id": "player:necro", "summon_kind": "remains",
            "remains_object_id": REM_ID, "hp": 22, "max_hp": 22,
        },
    }}
    return runtime, instance


def _field_apply(runtime: Dnd2024Runtime, instance: GameInstance, resolved: dict) -> list[dict]:
    assert resolved["ok"] is True, resolved
    applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return list(resolved["event_batch"]["events"])


def _wish_field_intent(instance: GameInstance, replicate_ref: str, target: str) -> dict:
    state = ruleset_runtime.state(instance)
    return {
        "intent_id": _next_id("field-wish"), "type": "cast_spell",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": "gm", "actor_id": PLAYER, "spell_ref": "spell:wish",
        "slot_level": 9, "branch": "duplicate_spell",
        "replicate": {"spell_ref": replicate_ref, "target_id": target},
    }


def test_field_raise_dead_refused_while_animated_and_succeeds_after_dismiss() -> None:
    runtime, instance = _field_with_consumed_remains()
    refused = _field_cast(runtime, instance, "spell:raise_dead", 5)
    assert refused["ok"] is False and refused["code"] == "remains_animated", refused
    assert _slots_current(instance)["5"] == 1  # not spent

    # Wish duplicating revivify in the field delegates to the same field gate.
    wish_refused = runtime.resolve_intent(
        instance, _wish_field_intent(instance, "spell:revivify", ALLY), NoRollRng(),
    )
    assert wish_refused["ok"] is False and wish_refused["code"] == "remains_animated", wish_refused

    # Dismiss the undead servant through a real batch: remains return to available.
    from src.rulesets.dnd2024.field import Dnd2024FieldEngine

    field_engine = Dnd2024FieldEngine(BUNDLE)
    _apply_events(field_engine, instance, [{
        "type": "dnd2024.summon.dismissed", "summon_id": ZOMBIE_ID, "reason": "test",
    }])
    assert ZOMBIE_ID not in _summons(instance)
    assert _scene_objects(instance)[REM_ID]["state"] == "available"

    revived = _field_cast(runtime, instance, "spell:raise_dead", 5)
    events = _field_apply(runtime, instance, revived)
    assert any(e["type"] == "dnd2024.character.revived" for e in events)
    canonical = instance.get_character_sheet("ally")["ruleset_character"]
    assert canonical["resources"]["hp"] == 1 and "dead" not in canonical["conditions"]
    assert REM_ID not in _scene_objects(instance)
    # Proves the earlier refusal left the slot intact rather than slots being broken.
    assert _slots_current(instance)["5"] == 0

    # Fresh field wish duplicate on a fresh consumed-remains fixture.
    runtime2, instance2 = _field_with_consumed_remains()
    field_engine2 = Dnd2024FieldEngine(BUNDLE)
    _apply_events(field_engine2, instance2, [{
        "type": "dnd2024.summon.dismissed", "summon_id": ZOMBIE_ID, "reason": "test",
    }])
    slot9 = _slots_current(instance2)["9"]
    ok_wish = runtime2.resolve_intent(
        instance2, _wish_field_intent(instance2, "spell:revivify", ALLY), NoRollRng(),
    )
    assert ok_wish["ok"] is True, ok_wish
    _field_apply(runtime2, instance2, ok_wish)
    assert _slots_current(instance2)["9"] == slot9 - 1


def test_exploration_preview_and_resolve_both_refuse_animated_remains() -> None:
    from src.rulesets.dnd2024.exploration import Dnd2024ExplorationEngine

    runtime, instance = _field_with_consumed_remains()
    exploration = Dnd2024ExplorationEngine(BUNDLE)
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": _next_id("explore-revive"), "type": "exploration.cast_spell",
        "expected_version": version, "submitted_by": "gm", "actor_id": PLAYER,
        "spell_ref": "spell:raise_dead", "slot_level": 5, "target_ids": [ALLY],
    }
    preview = exploration.validate_intent(instance, intent)
    assert preview["ok"] is False and preview["code"] == "remains_animated", preview
    resolved = exploration.resolve_intent(instance, intent, NoRollRng())
    assert resolved["ok"] is False, resolved
    assert _slots_current(instance)["5"] == 1


def test_reducer_backstop_dismisses_servant_on_direct_character_revived() -> None:
    from src.rulesets.dnd2024.field import Dnd2024FieldEngine

    runtime, instance = _field_with_consumed_remains()
    field_engine = Dnd2024FieldEngine(BUNDLE)
    # Bypass validate_intent and inject character.revived straight into a batch.
    _apply_events(field_engine, instance, [{
        "type": "dnd2024.character.revived", "actor_id": ALLY, "hp": 1,
    }])
    assert ZOMBIE_ID not in _summons(instance)
    assert REM_ID not in _scene_objects(instance)
    canonical = instance.get_character_sheet("ally")["ruleset_character"]
    assert canonical["resources"]["hp"] == 1 and "dead" not in canonical["conditions"]


# --- symmetric guard on animate_dead ------------------------------------------


def test_animate_dead_refuses_orphan_available_remains_of_living_player() -> None:
    engine, instance = _start_dead_ally_combat()
    # First dismiss the zombie so its corpse returns to available, then revive the owner
    # via direct batch *without* removing scene_objects, leaving an orphan available corpse.
    ruleset_runtime.state(instance)["combat"]["status"] = "ended"
    _apply_events(engine, instance, [{
        "type": "dnd2024.summon.dismissed", "summon_id": ZOMBIE_ID, "reason": "test",
    }])
    # Strip dead condition without touching scene_objects (legacy / GM-edit leftover).
    canonical = instance.get_character_sheet("ally")["ruleset_character"]
    canonical["resources"]["hp"] = 10
    canonical["conditions"].pop("dead", None)
    ruleset_runtime.state(instance)["combat"]["status"] = "active"

    _set_turn(engine, instance)
    slots3 = _slots_current(instance)["3"]
    result = _resolve(
        engine, instance, type="cast_spell", actor_id=PLAYER,
        spell_ref="spell:animate_dead", slot_level=3,
        target_ids=[PLAYER], summon_remains=[REM_ID],
    )
    assert result["ok"] is False, result
    assert _slots_current(instance)["3"] == slots3


def test_gentle_repose_paused_minutes_survive_animation_and_dismiss() -> None:
    runtime, instance = _field_with_consumed_remains()
    # died_at=0, clock=15000, paused=600 -> effective dead minutes = 14400 (exact limit).
    # If paused_minutes were lost on restore, elapsed would be 15000 -> dead_too_long.
    instance.world_state = {"clock": {"day": 15000 // 1440 + 1, "minute": 15000 % 1440}}
    record = _scene_objects(instance)[REM_ID]
    record["attrs"]["paused_minutes"] = 600

    refused = _field_cast(runtime, instance, "spell:raise_dead", 5)
    assert refused["ok"] is False and refused["code"] == "remains_animated", refused

    from src.rulesets.dnd2024.field import Dnd2024FieldEngine

    field_engine = Dnd2024FieldEngine(BUNDLE)
    _apply_events(field_engine, instance, [{
        "type": "dnd2024.summon.dismissed", "summon_id": ZOMBIE_ID, "reason": "test",
    }])
    assert _scene_objects(instance)[REM_ID]["attrs"]["paused_minutes"] == 600
    revived = _field_cast(runtime, instance, "spell:raise_dead", 5)
    assert revived["ok"] is True, revived
