"""Species active and triggered mechanics (S3a).

The S3a slice turns the declared ``species.trait_rules`` into live combat
mechanics through the shared authority:

* ``resources.species`` pools created by ``sync_resources`` (full on first
  sight, ``preserve_spent`` on growth), spent by capability costs through the
  canonical reducer (never below zero), and refilled by rests per the declared
  recovery policy with ``restore_species_resource`` events;
* active species rules projected into the unified capability chain (bonus
  action cost plus the ``uses.resource_id`` cost and a ``*_end`` capability
  for timed long effects);
* ``dash`` + ``temp_hp`` in one atomic batch (Orc Adrenaline Rush);
* ``drop_to_one_hp`` on reaching 0 HP after instant-death is ruled out and
  while the actor is alive (Orc Relentless Endurance);
* ``grant_flight`` for 10 minutes, ending on dismissal, expiry, or
  Incapacitated (Dragonborn Draconic Flight);
* ``large_form`` for 10 minutes: space-checked on the grid, Advantage on
  Strength checks, +10 Speed, footprint synced, all only while active (Goliath
  Large Form).

Every check drives the real character chain, combat pipeline, or rest engine
with a deterministic RNG.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.world_state import clock_from_minutes
from src.rulesets.dnd2024.combat.primitives import world_minutes
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError, stable_batch_id

from dnd2024_monk_common import SequenceRng, advance, goblin, monk_instance
from test_dnd2024_channel_control import (
    _apply,
    _canonical,
    _capability,
    _combat,
    _inject,
    _next_turn,
    _of_type,
    _setup,
    _start,
)
from test_dnd2024_grid_combat import BOARD
from test_dnd2024_species_trait_consumers import _sheet, _view

_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")
_REST = Dnd2024RestEngine(_BUNDLE)

_PLAYER = "player:gm"

_FULL_ORC_SPECIES = {
    "adrenaline_rush": {
        "current": 2,
        "maximum": 2,
        "source_ref": "species:orc:adrenaline_rush",
    },
    "relentless_endurance": {
        "current": 1,
        "maximum": 1,
        "source_ref": "species:orc:relentless_endurance",
    },
}


@pytest.fixture(scope="module")
def orc_sheet() -> dict:
    return _sheet("orc")


@pytest.fixture(scope="module")
def dragonborn_five() -> dict:
    return advance(
        _RUNTIME, _sheet("dragonborn", {"draconic_ancestry": "red"}), 5,
    )


@pytest.fixture(scope="module")
def goliath_five() -> dict:
    return advance(_RUNTIME, _sheet("goliath"), 5)


def _started(sheet: dict) -> tuple[object, object]:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    return engine, instance


def _species_resources(instance) -> dict:
    return _canonical(instance)["resources"].get("species") or {}


def _offered(engine, instance, capability_id: str) -> dict | None:
    for action in engine.available_intents(instance, "gm"):
        if (
            action.get("type") == "class_capability"
            and action.get("capability_id") == capability_id
        ):
            return action
    return None


def _cost(entry: dict, kind: str) -> dict:
    for cost in entry.get("costs") or []:
        if cost.get("kind") == kind:
            return cost
    raise AssertionError(f"no {kind} cost in {entry.get('costs')}")


def _raw_batch(instance, events: list[dict], tag: str) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"forged-{tag}-{version}",
        "type": "combat.message",
        "expected_version": version,
    }
    return {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"],
        "intent_type": "combat.message",
        "expected_version": version,
        "result_version": version + 1,
        "events": list(events),
    }


def _grid_start(sheet: dict, positions: dict):
    engine, instance = monk_instance(_RUNTIME, deepcopy(sheet), uid="gm")
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [goblin(position=5)],
        "player_positions": {"gm": 0},
        "board": {**deepcopy(BOARD), "walls": []},
        "spatial_positions": deepcopy(positions),
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


# ---------------------------------------------------------------------------
# 1. resources.species: creation, growth, rests, cap
# ---------------------------------------------------------------------------


def test_species_resources_start_full_and_mirror_in_actor_view(orc_sheet) -> None:
    engine, instance = _started(orc_sheet)
    assert _species_resources(instance) == _FULL_ORC_SPECIES
    view = _view(engine, instance, _combat(instance))
    assert view["species_resources"] == _FULL_ORC_SPECIES
    # Breath Weapon opens a level-1 pool; Draconic Flight still starts at 5.
    red = _sheet("dragonborn", {"draconic_ancestry": "red"})
    assert red["ruleset_character"]["resources"]["species"] == {
        "breath_weapon": {
            "current": 2,
            "maximum": 2,
            "source_ref": "species:dragonborn:breath_weapon_red",
        },
    }
    # Goliath's Giant Ancestry pool exists from level 1: six options share it.
    goliath = _sheet("goliath")["ruleset_character"]["resources"]["species"]
    assert goliath == {
        "giant_ancestry": {
            "current": 2,
            "maximum": 2,
            "source_ref": "species:goliath:giant_ancestry_cloud",
        },
    }


def test_species_level_gated_capabilities_appear_only_from_level_five() -> None:
    red = _sheet("dragonborn", {"draconic_ancestry": "red"})
    engine, instance = _started(red)
    assert _offered(engine, instance, "draconic_flight") is None
    assert _offered(engine, instance, "draconic_flight_end") is None
    goliath = _sheet("goliath")
    engine, instance = _started(goliath)
    assert _offered(engine, instance, "large_form") is None
    assert _offered(engine, instance, "large_form_end") is None


def test_species_resource_advancement_keeps_spent_uses(orc_sheet) -> None:
    sheet = deepcopy(orc_sheet)
    sheet["ruleset_character"]["resources"]["species"]["adrenaline_rush"][
        "current"
    ] = 1
    advanced = advance(_RUNTIME, sheet, 5)
    character = advanced["ruleset_character"]
    assert character["derived"]["proficiency_bonus"] == 3
    # One spent use stays spent: max 3, spent 1 → current 2, not a free 3.
    assert character["resources"]["species"]["adrenaline_rush"] == {
        "current": 2,
        "maximum": 3,
        "source_ref": "species:orc:adrenaline_rush",
    }
    assert character["resources"]["species"]["relentless_endurance"] == {
        "current": 1,
        "maximum": 1,
        "source_ref": "species:orc:relentless_endurance",
    }
    fresh = advance(_RUNTIME, deepcopy(orc_sheet), 5)
    assert fresh["ruleset_character"]["resources"]["species"][
        "adrenaline_rush"
    ] == {
        "current": 3,
        "maximum": 3,
        "source_ref": "species:orc:adrenaline_rush",
    }


def test_short_rest_only_refills_short_pools_and_long_rest_refills_all(
    orc_sheet,
) -> None:
    canonical = deepcopy(orc_sheet["ruleset_character"])
    canonical["resources"]["species"]["adrenaline_rush"]["current"] = 0
    canonical["resources"]["species"]["relentless_endurance"]["current"] = 0

    short = _REST.complete_short_rest(canonical)
    assert _of_type(short["events"], "restore_species_resource") == [{
        "type": "restore_species_resource",
        "resource_id": "adrenaline_rush",
        "before": 0,
        "after": 2,
    }]
    assert short["character"]["resources"]["species"]["adrenaline_rush"][
        "current"
    ] == 2
    assert short["character"]["resources"]["species"]["relentless_endurance"][
        "current"
    ] == 0

    long = _REST.complete_long_rest(canonical)
    assert _of_type(long["events"], "restore_species_resource") == [
        {
            "type": "restore_species_resource",
            "resource_id": "adrenaline_rush",
            "before": 0,
            "after": 2,
        },
        {
            "type": "restore_species_resource",
            "resource_id": "relentless_endurance",
            "before": 0,
            "after": 1,
        },
    ]
    assert long["character"]["resources"]["species"] == _FULL_ORC_SPECIES


def test_sync_resources_rebuilds_missing_species_pool_full(orc_sheet) -> None:
    canonical = deepcopy(orc_sheet["ruleset_character"])
    canonical["resources"].pop("species", None)
    synced = _REST.sync_resources(canonical)
    assert synced["resources"]["species"] == _FULL_ORC_SPECIES


# ---------------------------------------------------------------------------
# 2. Adrenaline Rush: projection, atomic dash + temp HP, spend and cap
# ---------------------------------------------------------------------------


def test_adrenaline_rush_spends_one_use_and_grants_dash_and_temp_hp_together(
    orc_sheet,
) -> None:
    engine, instance = _started(orc_sheet)
    combat = _combat(instance)
    view_before = _view(engine, instance, combat)
    speed = int(view_before["speed"])
    movement_before = int(combat["economy"]["movement"])
    assert view_before["temp_hp"] == 0
    assert combat["economy"]["bonus_action"] == 1

    entry = _offered(engine, instance, "adrenaline_rush")
    assert entry is not None
    assert entry["label"] == "Adrenaline Rush"
    assert entry["available"] is True
    assert _cost(entry, "bonus_action") == {
        "kind": "bonus_action",
        "name": "Bonus Action",
        "amount": 1,
        "current": 1,
        "maximum": 1,
    }
    assert _cost(entry, "resource") == {
        "kind": "resource",
        "name": "Adrenaline Rush",
        "amount": 1,
        "current": 2,
        "maximum": 2,
    }
    assert _offered(engine, instance, "adrenaline_rush_end") is None

    resolved = _capability(engine, instance, "adrenaline_rush")
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)
    assert _of_type(events, "dnd2024.action.spent") == [{
        "type": "dnd2024.action.spent",
        "actor_id": _PLAYER,
        "resource": "bonus_action",
        "amount": 1,
    }]
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent",
        "actor_id": _PLAYER,
        "resource_id": "adrenaline_rush",
        "amount": 1,
    }]
    assert _of_type(events, "dnd2024.movement.granted") == [{
        "type": "dnd2024.movement.granted",
        "actor_id": _PLAYER,
        "amount": speed,
    }]
    assert _of_type(events, "resource.changed") == [{
        "type": "resource.changed",
        "resource": "temp_hp",
        "target_id": _PLAYER,
        "source_actor_id": _PLAYER,
        "delta": 2,
        "amount": 2,
        "feature_id": "species:orc:adrenaline_rush",
        "rule_id": "adrenaline_rush",
    }]

    combat = _combat(instance)
    view_after = _view(engine, instance, combat)
    assert _species_resources(instance)["adrenaline_rush"]["current"] == 1
    assert view_after["species_resources"]["adrenaline_rush"]["current"] == 1
    assert combat["economy"]["bonus_action"] == 0
    assert combat["economy"]["movement"] == movement_before + speed
    assert view_after["temp_hp"] == 2
    assert view_after["hp"] == view_before["hp"]

    again = _capability(engine, instance, "adrenaline_rush")
    assert again["ok"] is False
    assert again["error"] == "the bonus action has already been spent"
    assert _species_resources(instance)["adrenaline_rush"]["current"] == 1

    _next_turn(engine, instance, _PLAYER)
    second = _capability(engine, instance, "adrenaline_rush")
    assert second["ok"] is True, second
    _apply(engine, instance, second)
    assert _species_resources(instance)["adrenaline_rush"]["current"] == 0
    assert _view(engine, instance, _combat(instance))["species_resources"][
        "adrenaline_rush"
    ]["current"] == 0


def test_species_resource_capability_refuses_when_pool_is_empty(orc_sheet) -> None:
    engine, instance = _started(orc_sheet)
    _canonical(instance)["resources"]["species"]["adrenaline_rush"][
        "current"
    ] = 0
    resolved = _capability(engine, instance, "adrenaline_rush")
    assert resolved["ok"] is False
    assert resolved["error"] == (
        "not enough Adrenaline Rush: this capability needs 1, the character has 0"
    )
    assert _species_resources(instance)["adrenaline_rush"]["current"] == 0
    assert _offered(engine, instance, "adrenaline_rush") is None


def test_species_resource_reducer_refuses_overdraw(orc_sheet) -> None:
    engine, instance = _started(orc_sheet)
    before = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    with pytest.raises(EventBatchError, match="not enough species resource"):
        engine.apply_batch(instance, _raw_batch(instance, [{
            "type": "dnd2024.class_resource.spent",
            "actor_id": _PLAYER,
            "resource_id": "adrenaline_rush",
            "amount": 3,
        }], "overdraw"))
    assert int(ruleset_runtime.state(instance).get("version", 0) or 0) == before
    assert _species_resources(instance)["adrenaline_rush"]["current"] == 2


# ---------------------------------------------------------------------------
# 3. Relentless Endurance: 0 HP → 1 HP, and the instant-death order
# ---------------------------------------------------------------------------


def test_relentless_endurance_converts_zero_hp_once(orc_sheet) -> None:
    engine, instance = _started(orc_sheet)
    _inject(engine, instance, [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": _PLAYER,
        "source_actor_id": "gm",
        "delta": -12,
        "amount": 12,
    }])
    character = _canonical(instance)
    assert character["resources"]["hp"] == 1
    assert "unconscious" not in (character.get("conditions") or {})
    assert "dead" not in (character.get("conditions") or {})
    assert character["resources"]["species"]["relentless_endurance"][
        "current"
    ] == 0
    assert _view(engine, instance, _combat(instance))["hp"] == 1

    # With the use spent, dropping to 0 HP puts the character down normally.
    _inject(engine, instance, [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": _PLAYER,
        "source_actor_id": "gm",
        "delta": -2,
        "amount": 2,
    }])
    character = _canonical(instance)
    assert character["resources"]["hp"] == 0
    assert character["conditions"]["unconscious"] == {"source": "zero_hp"}
    assert character["conditions"]["death_saves"] == {
        "successes": 0,
        "failures": 0,
    }
    assert "dead" not in character["conditions"]
    assert character["resources"]["species"]["relentless_endurance"][
        "current"
    ] == 0


def test_relentless_endurance_skips_instant_death_at_zero_and_dead_actor(
    orc_sheet,
) -> None:
    # Overflow damage equal to the HP maximum is instant death, not a save.
    engine, instance = _started(orc_sheet)
    _inject(engine, instance, [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": _PLAYER,
        "source_actor_id": "gm",
        "delta": -18,
        "amount": 18,
    }])
    character = _canonical(instance)
    assert character["resources"]["hp"] == 0
    assert "unconscious" in character["conditions"]
    assert character["resources"]["species"]["relentless_endurance"][
        "current"
    ] == 1

    # A character already at 0 HP takes a death-save failure, not a drop.
    engine, instance = _started(orc_sheet)
    _inject(engine, instance, [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": _PLAYER,
        "source_actor_id": "gm",
        "delta": -9,
        "amount": 9,
    }])
    character = _canonical(instance)
    assert character["resources"]["hp"] == 1
    assert character["resources"]["species"]["relentless_endurance"][
        "current"
    ] == 0
    character["resources"]["species"]["relentless_endurance"]["current"] = 1
    character["resources"]["hp"] = 0
    character.setdefault("conditions", {})["unconscious"] = {"source": "test"}
    _inject(engine, instance, [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": _PLAYER,
        "source_actor_id": "gm",
        "delta": -1,
        "amount": 1,
    }])
    character = _canonical(instance)
    assert character["resources"]["hp"] == 0
    assert character["conditions"]["death_saves"]["failures"] == 1
    assert character["resources"]["species"]["relentless_endurance"][
        "current"
    ] == 1

    # A dead actor is never brought back to 1 HP.
    engine, instance = _started(orc_sheet)
    character = _canonical(instance)
    character["resources"]["hp"] = 5
    character["conditions"] = {"dead": {"source": "test"}}
    _inject(engine, instance, [{
        "type": "resource.changed",
        "resource": "hp",
        "target_id": _PLAYER,
        "source_actor_id": "gm",
        "delta": -6,
        "amount": 6,
    }])
    character = _canonical(instance)
    assert character["resources"]["hp"] == 0
    assert character["resources"]["species"]["relentless_endurance"][
        "current"
    ] == 1


# ---------------------------------------------------------------------------
# 4. Draconic Flight: 10 minutes, dismissal, incapacity, one long rest
# ---------------------------------------------------------------------------


def test_draconic_flight_grants_flight_for_ten_minutes_and_one_long_rest_use(
    dragonborn_five,
) -> None:
    engine, instance = _started(dragonborn_five)
    combat = _combat(instance)
    view_before = _view(engine, instance, combat)
    speed = int(view_before["speed"])
    assert view_before["fly_speed"] == 0
    assert view_before["size"] == "medium"
    assert _species_resources(instance)["draconic_flight"] == {
        "current": 1,
        "maximum": 1,
        "source_ref": "species:dragonborn:draconic_flight",
    }

    entry = _offered(engine, instance, "draconic_flight")
    assert entry is not None
    assert entry["label"] == "Draconic Flight"
    assert entry["available"] is True
    assert _cost(entry, "bonus_action")["amount"] == 1
    assert _cost(entry, "resource") == {
        "kind": "resource",
        "name": "Draconic Flight",
        "amount": 1,
        "current": 1,
        "maximum": 1,
    }
    assert _offered(engine, instance, "draconic_flight_end") is None

    started_at = world_minutes(instance)
    resolved = _capability(engine, instance, "draconic_flight")
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)
    assert _of_type(events, "dnd2024.action.spent") == [{
        "type": "dnd2024.action.spent",
        "actor_id": _PLAYER,
        "resource": "bonus_action",
        "amount": 1,
    }]
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent",
        "actor_id": _PLAYER,
        "resource_id": "draconic_flight",
        "amount": 1,
    }]
    applied = _of_type(events, "dnd2024.long_effect.applied")
    assert applied == [{
        "type": "dnd2024.long_effect.applied",
        "actor_id": _PLAYER,
        "effect_id": "species:dragonborn:draconic_flight",
        "effect": {
            "feature_id": "species:dragonborn:draconic_flight",
            "expires_at": started_at + 10,
            "detail": {
                "fly_speed": speed,
                "speed_from": "walk",
                "ends_on": ["retire", "incapacitated"],
                "source_ref": "species:dragonborn:draconic_flight",
                "rule_id": "draconic_flight",
            },
        },
    }]
    assert _species_resources(instance)["draconic_flight"]["current"] == 0

    combat = _combat(instance)
    view = _view(engine, instance, combat)
    assert view["fly_speed"] == speed
    assert view["speed"] == speed
    assert view["long_effects"]["species:dragonborn:draconic_flight"] == (
        applied[0]["effect"]
    )
    end_entry = _offered(engine, instance, "draconic_flight_end")
    assert end_entry is not None
    assert end_entry["label"] == "Draconic Flight"

    instance.world_state["clock"] = clock_from_minutes(started_at + 9)
    view = _view(engine, instance, combat)
    assert view["fly_speed"] == speed
    assert view["long_effects"]
    instance.world_state["clock"] = clock_from_minutes(started_at + 10)
    view = _view(engine, instance, combat)
    assert view["fly_speed"] == 0
    assert view["long_effects"] == {}
    expired = _capability(engine, instance, "draconic_flight_end")
    assert expired["ok"] is False
    assert expired["error"] == "no effect to dismiss"

    _next_turn(engine, instance, _PLAYER)
    again = _capability(engine, instance, "draconic_flight")
    assert again["ok"] is False
    assert again["error"] == (
        "not enough Draconic Flight: this capability needs 1, the character has 0"
    )


def test_draconic_flight_can_be_dismissed_and_only_long_rest_refills_it(
    dragonborn_five,
) -> None:
    engine, instance = _started(dragonborn_five)
    _apply(engine, instance, _capability(engine, instance, "draconic_flight"))
    canonical = deepcopy(_canonical(instance))

    ended = _capability(engine, instance, "draconic_flight_end")
    assert ended["ok"] is True, ended
    events = _apply(engine, instance, ended)
    assert _of_type(events, "dnd2024.long_effect.ended") == [{
        "type": "dnd2024.long_effect.ended",
        "actor_id": _PLAYER,
        "effect_id": "species:dragonborn:draconic_flight",
        "reason": "dismissed",
    }]
    view = _view(engine, instance, _combat(instance))
    assert view["fly_speed"] == 0
    assert view["long_effects"] == {}
    assert _offered(engine, instance, "draconic_flight_end") is None

    short = _REST.complete_short_rest(canonical)
    assert _of_type(short["events"], "restore_species_resource") == []
    assert short["character"]["resources"]["species"]["draconic_flight"][
        "current"
    ] == 0
    long = _REST.complete_long_rest(canonical)
    assert _of_type(long["events"], "restore_species_resource") == [{
        "type": "restore_species_resource",
        "resource_id": "draconic_flight",
        "before": 0,
        "after": 1,
    }]
    assert long["character"]["resources"]["species"]["draconic_flight"][
        "current"
    ] == 1


@pytest.mark.parametrize(
    "condition", ["incapacitated", "paralyzed", "stunned", "unconscious"],
)
def test_incapacitation_ends_draconic_flight(dragonborn_five, condition) -> None:
    engine, instance = _started(dragonborn_five)
    _apply(engine, instance, _capability(engine, instance, "draconic_flight"))
    applied = [{
        "type": "condition.applied",
        "target_id": _PLAYER,
        "condition": condition,
        "duration": "actor_turn_start",
    }]
    cleanup = engine._incapacitation_cleanup_events(
        instance, _combat(instance), applied,
    )
    assert [event for event in cleanup
            if event.get("type") == "dnd2024.long_effect.ended"] == [{
        "type": "dnd2024.long_effect.ended",
        "actor_id": _PLAYER,
        "effect_id": "species:dragonborn:draconic_flight",
        "reason": "incapacitated",
    }]


def test_applying_incapacitation_cleanup_clears_draconic_flight(
    dragonborn_five,
) -> None:
    engine, instance = _started(dragonborn_five)
    _apply(engine, instance, _capability(engine, instance, "draconic_flight"))
    applied = [{
        "type": "condition.applied",
        "target_id": _PLAYER,
        "condition": "stunned",
        "duration": "actor_turn_start",
    }]
    cleanup = engine._incapacitation_cleanup_events(
        instance, _combat(instance), applied,
    )
    _inject(engine, instance, [*applied, *cleanup])
    view = _view(engine, instance, _combat(instance))
    assert view["fly_speed"] == 0
    assert view["long_effects"] == {}
    assert "long_effects" not in _canonical(instance)


def test_a_non_incapacitating_condition_keeps_draconic_flight(
    dragonborn_five,
) -> None:
    engine, instance = _started(dragonborn_five)
    _apply(engine, instance, _capability(engine, instance, "draconic_flight"))
    applied = [{
        "type": "condition.applied",
        "target_id": _PLAYER,
        "condition": "poisoned",
        "duration": "actor_turn_start",
    }]
    cleanup = engine._incapacitation_cleanup_events(
        instance, _combat(instance), applied,
    )
    assert [event for event in cleanup
            if event.get("type") == "dnd2024.long_effect.ended"] == []


# ---------------------------------------------------------------------------
# 5. Large Form: grid space, Strength Advantage, +10 Speed, footprint sync
# ---------------------------------------------------------------------------


def test_large_form_grants_strength_advantage_and_speed_only_while_active(
    goliath_five,
) -> None:
    engine, instance = _started(goliath_five)
    combat = _combat(instance)
    view_before = _view(engine, instance, combat)
    base_speed = int(view_before["speed"])
    assert view_before["size"] == "medium"

    entry = _offered(engine, instance, "large_form")
    assert entry is not None
    assert entry["label"] == "Large Form"
    assert entry["available"] is True
    assert _offered(engine, instance, "large_form_end") is None
    assert _cost(entry, "bonus_action")["amount"] == 1
    assert _cost(entry, "resource") == {
        "kind": "resource",
        "name": "Large Form",
        "amount": 1,
        "current": 1,
        "maximum": 1,
    }

    started_at = world_minutes(instance)
    resolved = _capability(engine, instance, "large_form")
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)
    assert _of_type(events, "dnd2024.action.spent") == [{
        "type": "dnd2024.action.spent",
        "actor_id": _PLAYER,
        "resource": "bonus_action",
        "amount": 1,
    }]
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent",
        "actor_id": _PLAYER,
        "resource_id": "large_form",
        "amount": 1,
    }]
    applied = _of_type(events, "dnd2024.long_effect.applied")
    assert applied == [{
        "type": "dnd2024.long_effect.applied",
        "actor_id": _PLAYER,
        "effect_id": "species:goliath:large_form",
        "effect": {
            "feature_id": "species:goliath:large_form",
            "expires_at": started_at + 10,
            "detail": {
                "size": "large",
                "speed_bonus": 10,
                "check_advantage": ["str"],
                "source_ref": "species:goliath:large_form",
                "rule_id": "large_form",
            },
        },
    }]
    assert _species_resources(instance)["large_form"]["current"] == 0

    view = _view(engine, instance, combat)
    assert view["size"] == "large"
    assert view["speed"] == base_speed + 10
    assert view["long_effects"]["species:goliath:large_form"] == (
        applied[0]["effect"]
    )

    strength = engine._ability_check_events(combat, {
        "ability": "str", "dc": 12, "check_cost": "none",
    }, view, SequenceRng([5, 18]))
    assert strength[0]["rolls"] == [5, 18]
    assert strength[0]["natural"] == 18
    assert strength[0]["advantage_mode"] == "advantage"
    assert strength[0]["advantage_sources"] == [{
        "code": "species:goliath:large_form",
        "mode": "advantage",
    }]
    dexterity = engine._ability_check_events(combat, {
        "ability": "dex", "dc": 12, "check_cost": "none",
    }, view, SequenceRng([7]))
    assert dexterity[0]["rolls"] == [7]
    assert "advantage_mode" not in dexterity[0]
    _, athletics = engine._skill_check_events(
        instance, combat, view, SequenceRng([5, 18]),
        skill="athletics", dc=12, kind="test", events=[],
    )
    assert athletics is not None
    assert athletics["rolls"] == [5, 18]
    assert athletics["effective_ability"] == "str"
    assert athletics["advantage_mode"] == "advantage"
    assert athletics["advantage_sources"] == [{
        "code": "species:goliath:large_form",
        "mode": "advantage",
    }]
    _, acrobatics = engine._skill_check_events(
        instance, combat, view, SequenceRng([7]),
        skill="acrobatics", dc=12, kind="test", events=[],
    )
    assert acrobatics is not None
    assert acrobatics["rolls"] == [7]
    assert "advantage_mode" not in acrobatics

    assert _offered(engine, instance, "large_form_end") is not None
    ended = _capability(engine, instance, "large_form_end")
    assert ended["ok"] is True, ended
    end_events = _apply(engine, instance, ended)
    assert _of_type(end_events, "dnd2024.long_effect.ended") == [{
        "type": "dnd2024.long_effect.ended",
        "actor_id": _PLAYER,
        "effect_id": "species:goliath:large_form",
        "reason": "dismissed",
    }]
    view_after = _view(engine, instance, combat)
    assert view_after["size"] == "medium"
    assert view_after["speed"] == base_speed
    assert view_after["long_effects"] == {}
    plain = engine._ability_check_events(combat, {
        "ability": "str", "dc": 12, "check_cost": "none",
    }, view_after, SequenceRng([7]))
    assert plain[0]["rolls"] == [7]
    assert "advantage_mode" not in plain[0]
    assert _offered(engine, instance, "large_form_end") is None

    _next_turn(engine, instance, _PLAYER)
    again = _capability(engine, instance, "large_form")
    assert again["ok"] is False
    assert again["error"] == (
        "not enough Large Form: this capability needs 1, the character has 0"
    )


def test_large_form_expires_after_ten_minutes(goliath_five) -> None:
    engine, instance = _started(goliath_five)
    combat = _combat(instance)
    base_speed = int(_view(engine, instance, combat)["speed"])
    started_at = world_minutes(instance)
    _apply(engine, instance, _capability(engine, instance, "large_form"))

    instance.world_state["clock"] = clock_from_minutes(started_at + 9)
    view = _view(engine, instance, combat)
    assert view["size"] == "large"
    assert view["speed"] == base_speed + 10

    instance.world_state["clock"] = clock_from_minutes(started_at + 10)
    view = _view(engine, instance, combat)
    assert view["size"] == "medium"
    assert view["speed"] == base_speed
    assert view["long_effects"] == {}
    plain = engine._ability_check_events(combat, {
        "ability": "str", "dc": 12, "check_cost": "none",
    }, view, SequenceRng([7]))
    assert plain[0]["rolls"] == [7]
    assert "advantage_mode" not in plain[0]
    expired = _capability(engine, instance, "large_form_end")
    assert expired["ok"] is False
    assert expired["error"] == "no effect to dismiss"


def test_large_form_updates_grid_footprint_and_restores_it(goliath_five) -> None:
    engine, instance = _grid_start(goliath_five, {
        _PLAYER: {"x": 1, "y": 1},
        "enemy:goblin-1": {"x": 5, "y": 5},
    })
    combat = _combat(instance)
    assert combat["spatial_position"][_PLAYER]["footprint"] == {
        "w": 1, "h": 1,
    }
    resolved = _capability(engine, instance, "large_form")
    assert resolved["ok"] is True, resolved
    _apply(engine, instance, resolved)
    combat = _combat(instance)
    assert combat["spatial_position"][_PLAYER]["footprint"] == {
        "w": 2, "h": 2,
    }
    assert _view(engine, instance, combat)["size"] == "large"
    ended = _capability(engine, instance, "large_form_end")
    assert ended["ok"] is True, ended
    _apply(engine, instance, ended)
    combat = _combat(instance)
    assert combat["spatial_position"][_PLAYER]["footprint"] == {
        "w": 1, "h": 1,
    }
    assert _view(engine, instance, combat)["size"] == "medium"


@pytest.mark.parametrize("positions", [
    {_PLAYER: {"x": 1, "y": 1}, "enemy:goblin-1": {"x": 2, "y": 2}},
    {_PLAYER: {"x": 11, "y": 8}, "enemy:goblin-1": {"x": 5, "y": 5}},
])
def test_large_form_is_refused_when_space_is_short(
    goliath_five, positions,
) -> None:
    engine, instance = _grid_start(goliath_five, positions)
    resolved = _capability(engine, instance, "large_form")
    assert resolved["ok"] is False
    assert resolved["error"] == "there is not enough room to become Large"
    combat = _combat(instance)
    assert combat["spatial_position"][_PLAYER]["footprint"] == {
        "w": 1, "h": 1,
    }
    assert _species_resources(instance)["large_form"]["current"] == 1
    view = _view(engine, instance, combat)
    assert view["size"] == "medium"
    assert view["long_effects"] == {}


def test_forged_large_size_effect_that_does_not_fit_is_refused(
    goliath_five,
) -> None:
    engine, instance = _grid_start(goliath_five, {
        _PLAYER: {"x": 11, "y": 8},
        "enemy:goblin-1": {"x": 5, "y": 5},
    })
    before = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    with pytest.raises(EventBatchError, match="does not fit on the board"):
        engine.apply_batch(instance, _raw_batch(instance, [{
            "type": "dnd2024.long_effect.applied",
            "actor_id": _PLAYER,
            "effect_id": "species:goliath:large_form",
            "effect": {
                "feature_id": "species:goliath:large_form",
                "expires_at": 10,
                "detail": {
                    "size": "large",
                    "source_ref": "species:goliath:large_form",
                },
            },
        }], "size"))
    assert int(ruleset_runtime.state(instance).get("version", 0) or 0) == before
    combat = _combat(instance)
    assert combat["spatial_position"][_PLAYER]["footprint"] == {
        "w": 1, "h": 1,
    }
    view = _view(engine, instance, combat)
    assert view["size"] == "medium"
    assert view["long_effects"] == {}


# ---------------------------------------------------------------------------
# 6. Review regressions: footprint sync, legacy pools, ledger spend, overlap
# ---------------------------------------------------------------------------


def _end_combat(engine, instance) -> None:
    state = ruleset_runtime.state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"end-{state.get('version', 0)}", "type": "combat.end",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": "gm",
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _restart_grid(engine, instance, positions: dict, uid: str = "gm") -> None:
    state = ruleset_runtime.state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"restart-{state.get('version', 0)}",
        "type": "combat.start",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": uid,
        "enemies": [goblin(position=5)],
        "player_positions": {"gm": 0},
        "board": {**deepcopy(BOARD), "walls": []},
        "spatial_positions": deepcopy(positions),
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def test_large_form_expiry_projects_and_syncs_small_footprint(goliath_five) -> None:
    engine, instance = _grid_start(goliath_five, {
        _PLAYER: {"x": 1, "y": 1},
        "enemy:goblin-1": {"x": 5, "y": 5},
    })
    started_at = world_minutes(instance)
    _apply(engine, instance, _capability(engine, instance, "large_form"))
    combat = _combat(instance)
    assert combat["spatial_position"][_PLAYER]["footprint"] == {"w": 2, "h": 2}

    instance.world_state["clock"] = clock_from_minutes(started_at + 10)
    projected = engine.read_state(instance)
    assert projected["combat"]["spatial_position"][_PLAYER]["footprint"] == {
        "w": 1, "h": 1,
    }
    view = _view(engine, instance, projected["combat"])
    assert view["size"] == "medium"
    game = engine.gameplay_view(instance)
    actor = next(
        entry for entry in game["combat"]["actors"] if entry["actor_id"] == _PLAYER
    )
    assert actor["spatial_position"]["footprint"] == {"w": 1, "h": 1}

    _next_turn(engine, instance, _PLAYER)
    assert _combat(instance)["spatial_position"][_PLAYER]["footprint"] == {
        "w": 1, "h": 1,
    }
    assert _view(engine, instance, _combat(instance))["size"] == "medium"


def test_new_grid_combat_keeps_unexpired_large_form_footprint(goliath_five) -> None:
    engine, instance = _grid_start(goliath_five, {
        _PLAYER: {"x": 1, "y": 1},
        "enemy:goblin-1": {"x": 5, "y": 5},
    })
    _apply(engine, instance, _capability(engine, instance, "large_form"))
    _end_combat(engine, instance)
    _restart_grid(engine, instance, {
        _PLAYER: {"x": 1, "y": 1},
        "enemy:goblin-1": {"x": 5, "y": 5},
    })
    combat = _combat(instance)
    assert combat["spatial_position"][_PLAYER]["footprint"] == {"w": 2, "h": 2}
    assert _view(engine, instance, combat)["size"] == "large"


def test_new_grid_combat_refuses_unexpired_large_form_that_does_not_fit(
    goliath_five,
) -> None:
    engine, instance = _grid_start(goliath_five, {
        _PLAYER: {"x": 1, "y": 1},
        "enemy:goblin-1": {"x": 5, "y": 5},
    })
    _apply(engine, instance, _capability(engine, instance, "large_form"))
    _end_combat(engine, instance)
    state = ruleset_runtime.state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"restart-{state['version']}", "type": "combat.start",
        "expected_version": int(state["version"]), "submitted_by": "gm",
        "enemies": [goblin(position=5)], "player_positions": {"gm": 0},
        "board": {**deepcopy(BOARD), "walls": []},
        "spatial_positions": {
            _PLAYER: {"x": 11, "y": 8},
            "enemy:goblin-1": {"x": 5, "y": 5},
        },
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is False
    assert "token does not fit inside the board" in resolved["error"]


def test_legacy_character_without_species_pool_projects_fail_closed(
    goliath_five,
) -> None:
    engine, instance = _started(goliath_five)
    _canonical(instance)["resources"].pop("species", None)
    assert _offered(engine, instance, "large_form") is None
    resolved = _capability(engine, instance, "large_form")
    assert resolved["ok"] is False
    assert resolved["error"] == (
        "not enough Large Form: this capability needs 1, the character has 0"
    )

    orc_engine, orc_instance = _started(_sheet("orc"))
    _canonical(orc_instance)["resources"].pop("species", None)
    assert _offered(orc_engine, orc_instance, "adrenaline_rush") is None
    overdraw = orc_engine.resolve_intent(orc_instance, {
        "intent_id": "legacy-spend", "type": "class_capability",
        "actor_id": _PLAYER, "capability_id": "adrenaline_rush",
        "expected_version": int(
            ruleset_runtime.state(orc_instance).get("version", 0) or 0
        ),
        "submitted_by": "gm",
    }, SequenceRng([]))
    assert overdraw["ok"] is False
    assert "not enough Adrenaline Rush" in overdraw["error"]
    _inject(orc_engine, orc_instance, [{
        "type": "resource.changed", "resource": "hp",
        "target_id": _PLAYER, "source_actor_id": "gm",
        "delta": -12, "amount": 12,
    }])
    character = _canonical(orc_instance)
    assert character["resources"]["hp"] == 0
    assert "unconscious" in character["conditions"]


def test_relentless_endurance_spend_is_recorded_as_resource_event(orc_sheet) -> None:
    engine, instance = _started(orc_sheet)
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp",
        "target_id": _PLAYER, "source_actor_id": "gm",
        "delta": -12, "amount": 12,
    }])
    ledger = ruleset_runtime.event_ledger(instance)
    events = ledger[-1]["events"]
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent",
        "actor_id": _PLAYER,
        "resource_id": "relentless_endurance",
        "amount": 1,
    }]
    assert _species_resources(instance)["relentless_endurance"]["current"] == 0


def test_two_large_form_events_cannot_overlap_tokens_in_one_batch(
    goliath_five,
) -> None:
    engine, instance = monk_instance(
        _RUNTIME, deepcopy(goliath_five), uid="gm",
    )
    instance.players["ally"] = {
        "character_name": "Ally", "character_sheet": deepcopy(goliath_five),
    }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [goblin(position=5)],
        "player_positions": {"gm": 0, "ally": 0},
        "board": {**deepcopy(BOARD), "walls": []},
        "spatial_positions": {
            "player:gm": {"x": 1, "y": 1},
            "player:ally": {"x": 2, "y": 2},
            "enemy:goblin-1": {"x": 5, "y": 5},
        },
    }, SequenceRng([20, 18, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    before = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    events = []
    for actor_id in ("player:gm", "player:ally"):
        events.append({
            "type": "dnd2024.long_effect.applied",
            "actor_id": actor_id,
            "effect_id": "species:goliath:large_form",
            "effect": {
                "feature_id": "species:goliath:large_form",
                "expires_at": world_minutes(instance) + 10,
                "detail": {
                    "size": "large",
                    "source_ref": "species:goliath:large_form",
                    "rule_id": "large_form",
                },
            },
        })
    with pytest.raises(EventBatchError, match="does not fit on the board"):
        engine.apply_batch(instance, _raw_batch(instance, events, "two-large"))
    assert int(ruleset_runtime.state(instance).get("version", 0) or 0) == before
    combat = _combat(instance)
    assert combat["spatial_position"]["player:gm"]["footprint"] == {"w": 1, "h": 1}
    assert combat["spatial_position"]["player:ally"]["footprint"] == {"w": 1, "h": 1}


def test_species_temp_hp_uses_declared_source_and_character_proficiency(
    orc_sheet,
) -> None:
    level_five = advance(_RUNTIME, deepcopy(orc_sheet), 5)
    engine, instance = _started(level_five)
    combat = _combat(instance)
    actor = _view(engine, instance, combat)
    capability = engine._declared_capability(actor, "adrenaline_rush")
    assert capability is not None
    assert capability.effect_source == "species"
    actor.pop("proficiency_bonus", None)
    events = engine._species_temp_hp_events(actor, capability, SequenceRng([]))
    assert events[0]["amount"] == 3
