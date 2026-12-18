"""S0-SP fill: Insect Plague — the first settled area that obscures its own air.

Until now ``area`` could settle damage and conditions but could not say that
its volume was also obscured: ``level`` belonged to ``obscuring_zone`` alone.
Insect Plague is the first shipped spell whose SRD text asks for both at once
("its area is Lightly Obscured and Difficult Terrain") while still settling a
Constitution save on the creatures inside.  The engine already carried the
fact end to end -- ``zone_created_event`` copies ``level``, the reducer stores
it, ``obscurement.cell_obscurement`` reads it -- so this slice adds the key to
the area shape and pins the behaviour:

* the declaration matches the SRD text (sphere, 20 ft, lightly, difficult
  terrain, 4d10 piercing against CON, half on success, 1d10 per slot above 5);
* a creature inside the zone is lightly obscured and the ground it stands on
  is difficult, while a creature outside is neither;
* the initial save and the end-of-turn save both settle, and the shared roll
  halves on a successful save;
* the loader refuses an area whose ``level`` is outside the ladder, and the
  shape table keeps ``level`` out of every mode that would ignore it.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import terrain
from src.rulesets.dnd2024.combat.effect_items import normalize_spell_effect
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
    _check_mode_shape,
)
from src.rulesets.dnd2024.combat.environment import query_obscurement_row
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng

from test_dnd2024_combat import (
    _companion,
    _goblin,
    _instance,
    _seed_companion,
    _set_turn,
)

RUNTIME = Dnd2024Runtime()
MIRA = "companion:mira"
GM = "player:gm"
GOBLIN = "enemy:goblin-1"
SECOND = "enemy:goblin-2"
SPELL = "spell:insect_plague"
SAVE_DC = 17
CASTER_CELL = (6, 10)
TARGET_CELL = (12, 10)
OUTSIDE_CELL = (18, 10)
INSIDE_CELL = (15, 10)
ORIGIN = {"x": 12.5, "y": 10.5}


def _catalog() -> Dnd2024CombatCatalog:
    return Dnd2024CombatCatalog.from_bundle(RUNTIME.load_bundle("en"))


def _combat(
    *, goblin_cells: tuple[tuple[int, int], ...] = (TARGET_CELL,),
    slot_level: int = 5, rolls: list[int] | None = None,
):
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots={5: 2, 6: 1}, prepared=[SPELL],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-plague", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**_goblin(), "id": f"goblin-{index + 1}"}
            for index in range(len(goblin_cells))
        ],
    }, SequenceRng([20] + [1] * 80))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:plague", "width": 24, "height": 20, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    positions = {MIRA: CASTER_CELL, GM: (0, 0), **{
        f"enemy:goblin-{index + 1}": cell
        for index, cell in enumerate(goblin_cells)
    }}
    combat["spatial_position"] = {
        actor_id: {"x": cell[0], "y": cell[1], "footprint": {"w": 1, "h": 1}}
        for actor_id, cell in positions.items()
    }
    _set_turn(engine, instance, MIRA)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "cast-plague", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": SPELL, "slot_level": slot_level,
        "area_origin": dict(ORIGIN),
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng(list(rolls or [1] * 400)))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return engine, instance, resolved["event_batch"]["events"]


def _zone(instance) -> tuple[str, dict]:
    zones = ruleset_runtime.state(instance)["combat"]["zones"]
    assert len(zones) == 1, zones
    zone_id, zone = next(iter(zones.items()))
    return zone_id, zone


def _of(events: list[dict], event_type: str, **match) -> list[dict]:
    return [
        event for event in events
        if event["type"] == event_type
        and all(event.get(key) == value for key, value in match.items())
    ]


def _hit(events: list[dict]) -> list[tuple[str, int, str, int]]:
    """``(target, amount, type, dice)`` for each creature that took damage."""

    return [
        (event["target_id"], int(event["amount"]),
         str(event.get("damage_type") or ""), len(event.get("rolls") or []))
        for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    ]


def _saved(events: list[dict]) -> dict[str, bool]:
    return {
        str(event["actor_id"]): bool(event.get("success"))
        for event in events
        if event["type"] == "check.resolved" and str(event.get("kind")) == "saving_throw"
    }


def _end_turn(engine, instance):
    state = ruleset_runtime.state(instance)
    combat = state["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    result = engine.resolve_intent(instance, {
        "intent_id": f"end:{actor}:{state['version']}", "type": "end_turn",
        "submitted_by": "gm", "actor_id": actor,
        "expected_version": state["version"],
    }, SequenceRng(list()))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return actor, result["event_batch"]["events"]


def _end_until(engine, instance, target: str) -> list[dict]:
    for _ in range(12):
        actor, events = _end_turn(engine, instance)
        if actor == target:
            return events
    raise AssertionError(f"turn of {target} never ended")


# --- the declaration says what the spell text says ---------------------------


def test_the_declaration_says_what_the_spell_text_says() -> None:
    effect = _catalog().spell_effects["insect_plague"]
    assert effect["mode"] == "area"
    assert effect["shape"] == "sphere" and effect["size_ft"] == 20
    assert effect["range_kind"] == "feet" and effect["range"] == 300
    assert effect["level"] == "lightly"
    assert effect["difficult_terrain"] is True
    assert effect["concentration"] is True
    # SRD "Concentration, up to 10 minutes" = 100 rounds (the catalog row is
    # authoritative; a 10-round value would end the swarm after one minute).
    assert effect["duration_rounds"] == 100
    # SRD: "A creature makes this save only once per turn."
    assert effect["once_per_turn"] is True
    assert effect["upcast_damage"] == "1d10"
    _, items = normalize_spell_effect(effect)
    area = next(item["area"] for item in items if "area" in item)
    assert area["level"] == "lightly"
    assert area["difficult_terrain"] is True
    assert area["once_per_turn"] is True
    rules = {rule["at"]: rule for rule in effect["settlements"]}
    assert set(rules) == {"on_create", "enter", "holder_turn_end"}
    for rule in rules.values():
        assert rule["subject"] == "all" and rule["save"] == "con"
        assert rule["effect_items"] == [{
            "damage": {
                "dice": "4d10", "type": "piercing",
                "half_on_success": True, "shared_roll": True,
            },
        }]


# --- the zone lands and is both obscured and difficult -----------------------


def test_the_swarm_obscures_lightly_and_makes_the_ground_difficult() -> None:
    _, instance, _ = _combat()
    combat = ruleset_runtime.state(instance)["combat"]
    zone_id, zone = _zone(instance)
    assert zone["projection"] == "grid_2d"
    assert zone["level"] == "lightly"
    assert zone["difficult_terrain"] is True

    row = query_obscurement_row(combat, GOBLIN)
    assert row["level"] == "lightly"
    assert row["sight_disadvantage"] is True and row["blocks_sight"] is False
    assert row["sources"] == [f"zone:{zone_id}"]

    assert terrain.cell_is_difficult(combat, TARGET_CELL) is True
    assert terrain.cell_is_difficult(combat, CASTER_CELL) is False

    # The caster stands outside the sphere: the obscurement is the zone's, not
    # a board-wide fact.
    assert query_obscurement_row(combat, MIRA)["level"] == "none"


# --- settlement at the cast and at the end of a turn -------------------------


def test_a_failed_save_takes_4d10_piercing() -> None:
    _, _, events = _combat(rolls=[1] * 400)
    assert _saved(events) == {GOBLIN: False}
    assert _hit(events) == [(GOBLIN, 4, "piercing", 4)]


def test_a_successful_save_halves_the_shared_roll() -> None:
    # The shared roll is taken first (4d10 all ones = 4), then the save (20).
    _, _, events = _combat(rolls=[1, 1, 1, 1, 20])
    assert _saved(events) == {GOBLIN: True}
    assert _hit(events) == [(GOBLIN, 2, "piercing", 4)]


def test_upcasting_adds_one_d10_per_slot_above_five() -> None:
    _, _, events = _combat(slot_level=6, rolls=[1] * 400)
    assert _hit(events) == [(GOBLIN, 5, "piercing", 5)]


def test_ending_a_turn_in_the_swarm_settles_again() -> None:
    engine, instance, cast_events = _combat()
    assert _hit(cast_events) == [(GOBLIN, 4, "piercing", 4)]

    ended = _end_until(engine, instance, GOBLIN)

    settled = _of(ended, "dnd2024.zone.settled", boundary="holder_turn_end")
    assert [event["actor_id"] for event in settled] == [GOBLIN]
    assert _hit(ended) == [(GOBLIN, 4, "piercing", 4)]


def test_walking_into_the_swarm_settles_the_entering_creature() -> None:
    engine, instance, cast_events = _combat(goblin_cells=(TARGET_CELL, OUTSIDE_CELL))
    assert [row[0] for row in _hit(cast_events)] == [GOBLIN], "the outside goblin is not in the swarm"
    _set_turn(engine, instance, SECOND)
    state = ruleset_runtime.state(instance)
    moved = engine.resolve_intent(instance, {
        "intent_id": "walk-in", "type": "move", "submitted_by": "gm",
        "actor_id": SECOND,
        "target_cell": {"x": INSIDE_CELL[0], "y": INSIDE_CELL[1]},
        "expected_version": state["version"],
    }, SequenceRng([1] * 100))
    assert moved["ok"] is True, moved
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True
    events = moved["event_batch"]["events"]

    settled = _of(events, "dnd2024.zone.settled", boundary="enter")
    assert [event["actor_id"] for event in settled] == [SECOND]
    assert _hit(events) == [(SECOND, 4, "piercing", 4)]


def test_the_cast_settles_and_books_the_on_create_boundary() -> None:
    _, instance, cast_events = _combat()
    assert _hit(cast_events) == [(GOBLIN, 4, "piercing", 4)]
    settled = _of(cast_events, "dnd2024.zone.settled", boundary="on_create")
    assert [event["actor_id"] for event in settled] == [GOBLIN]
    _, zone = _zone(instance)
    assert zone["settled_boundaries"][GOBLIN]["on_create"]


def test_entering_then_ending_the_turn_inside_settles_only_once() -> None:
    engine, instance, cast_events = _combat(goblin_cells=(OUTSIDE_CELL,))
    assert not _of(cast_events, "dnd2024.zone.settled")
    assert _hit(cast_events) == []

    _set_turn(engine, instance, GOBLIN)
    state = ruleset_runtime.state(instance)
    moved = engine.resolve_intent(instance, {
        "intent_id": "walk-in", "type": "move", "submitted_by": "gm",
        "actor_id": GOBLIN,
        "target_cell": {"x": INSIDE_CELL[0], "y": INSIDE_CELL[1]},
        "expected_version": state["version"],
    }, SequenceRng([1] * 100))
    assert moved["ok"] is True, moved
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True
    walk = moved["event_batch"]["events"]
    assert _of(walk, "dnd2024.zone.settled", boundary="enter")
    assert _hit(walk) == [(GOBLIN, 4, "piercing", 4)]

    _, ended = _end_turn(engine, instance)
    # It ends its turn inside the swarm, but it already saved this turn.
    assert not _of(ended, "dnd2024.zone.settled", boundary="holder_turn_end")
    assert not _of(ended, "check.resolved", kind="saving_throw")
    assert _hit(ended) == []


# --- load-time refusal -------------------------------------------------------


def _area(**extra) -> dict:
    return {
        "mode": "area", "shape": "sphere", "size_ft": 20,
        "settlements": [{
            "at": "on_create", "subject": "all", "save": "con",
            "effect_items": [{"condition": {"code": "poisoned"}}],
        }],
        **extra,
    }


@pytest.mark.parametrize("level", ["dim", "none", "Lightly"])
def test_the_loader_refuses_an_area_level_outside_the_ladder(level: str) -> None:
    with pytest.raises(CombatCatalogError, match="obscurement level is invalid"):
        Dnd2024CombatCatalog._validate_area_effect(_area(level=level), "spell:test")
    # The valid rung is the contrast: same declaration, only the level differs.
    Dnd2024CombatCatalog._validate_area_effect(_area(level="lightly"), "spell:test")


def test_only_an_area_may_carry_a_settled_zone_level() -> None:
    with pytest.raises(CombatCatalogError, match="not part of the saving_throw shape"):
        _check_mode_shape(
            {"mode": "saving_throw", "save": "wis", "condition": "charmed",
             "level": "lightly"},
            "spell:test",
        )
