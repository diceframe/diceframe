"""S0-SP zone_cells S3: Cloudkill — the first self-driven, once-per-turn zone.

Until this slice an area zone was fixed in place: nothing in the engine could
move a stored zone unless a class feature emitted its own ``zone.moved``, and a
creature that entered and then ended its turn in the same area saved twice.
Cloudkill asks for both:

* ``anchor: "self_driven"`` + ``self_driven_ft: 10`` -- at the start of each of
  the caster's turns the sphere moves 10 feet away from the caster;
* ``once_per_turn: true`` -- "A creature makes this save only once per turn";
* the sphere settles on create, when entered, when it moves into a creature's
  space, and when a creature ends its turn there.

The slice pins the declaration, the 5d8/2d8-half poison CON save (shared roll,
+1d8 upcast), the drift in both projections (origin never refreshes expiry), the
newly-covered creature's immediate ``enter`` settlement, once-per-turn dedupe
across the ``enter`` and ``holder_turn_end`` boundaries, and load-time refusals.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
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
SPELL = "spell:cloudkill"
SAVE_DC = 17
CASTER_CELL = (6, 10)
TARGET_CELL = (12, 10)
OUTSIDE_CELL = (22, 10)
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
        "intent_id": "start-cloud", "type": "combat.start", "expected_version": 0,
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
        "id": "scene:cloud", "width": 24, "height": 20, "cell_size": 5,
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
        "intent_id": "cast-cloud", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": SPELL, "slot_level": slot_level,
        "area_origin": dict(ORIGIN),
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng(list(rolls or [1] * 400)))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return engine, instance, resolved["event_batch"]["events"]


def _theater_combat(
    *, positions: dict[str, int] | None = None, rolls: list[int] | None = None,
):
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots={5: 2}, prepared=[SPELL],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-cloud", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [{**_goblin(), "id": "goblin-1"}, {**_goblin(), "id": "goblin-2"}],
    }, SequenceRng([20] + [1] * 80))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"] = positions or {MIRA: 0, GOBLIN: 40, SECOND: 65}
    _set_turn(engine, instance, MIRA)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "cast-cloud", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": SPELL, "slot_level": 5,
        "target_ids": [GOBLIN],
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


def _saved(events: list[dict]) -> dict[str, bool]:
    return {
        str(event["actor_id"]): bool(event.get("success"))
        for event in events
        if event["type"] == "check.resolved" and str(event.get("kind")) == "saving_throw"
    }


def _hit(events: list[dict]) -> list[tuple[str, int, str, int]]:
    return [
        (event["target_id"], int(event["amount"]),
         str(event.get("damage_type") or ""), len(event.get("rolls") or []))
        for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    ]


def _end_turn(engine, instance, *, rolls: list[int] | None = None):
    state = ruleset_runtime.state(instance)
    combat = state["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    result = engine.resolve_intent(instance, {
        "intent_id": f"end:{actor}:{state['version']}", "type": "end_turn",
        "submitted_by": "gm", "actor_id": actor,
        "expected_version": state["version"],
    }, SequenceRng(list(rolls or [])))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return actor, result["event_batch"]["events"]


def _reach_turn_start(
    engine, instance, target: str, *, rolls: list[int] | None = None,
) -> list[dict]:
    for _ in range(12):
        actor, events = _end_turn(engine, instance, rolls=rolls)
        state = ruleset_runtime.state(instance)
        combat = state["combat"]
        next_actor = str(combat["initiative"][int(combat["turn_index"])])
        if next_actor == target and actor != target:
            return events
    raise AssertionError(f"turn start of {target} never happened")


# --- the declaration says what the spell text says ---------------------------


def test_the_declaration_says_what_the_spell_text_says() -> None:
    effect = _catalog().spell_effects["cloudkill"]
    assert effect["mode"] == "area"
    assert effect["shape"] == "sphere" and effect["size_ft"] == 20
    assert effect["range_kind"] == "feet" and effect["range"] == 120
    assert effect["level"] == "heavily"
    assert effect["concentration"] is True
    assert effect["duration_rounds"] == 100
    assert effect["anchor"] == "self_driven" and effect["self_driven_ft"] == 10
    assert effect["once_per_turn"] is True
    assert effect["upcast_damage"] == "1d8"
    assert "difficult_terrain" not in effect
    _, items = normalize_spell_effect(effect)
    area = next(item["area"] for item in items if "area" in item)
    assert area["anchor"] == "self_driven" and area["self_driven_ft"] == 10
    assert area["once_per_turn"] is True
    rules = {rule["at"]: rule for rule in effect["settlements"]}
    assert set(rules) == {"on_create", "enter", "holder_turn_end"}
    for rule in rules.values():
        assert rule["subject"] == "all" and rule["save"] == "con"
        assert rule["effect_items"] == [{
            "damage": {
                "dice": "5d8", "type": "poison",
                "half_on_success": True, "shared_roll": True,
            },
        }]


# --- the cast: heavy fog and one shared CON save ----------------------------


def test_the_cast_settles_inside_creatures_and_obscures_heavily() -> None:
    _, instance, events = _combat(rolls=[1] * 400)
    combat = ruleset_runtime.state(instance)["combat"]
    _, zone = _zone(instance)
    assert zone["level"] == "heavily"
    assert zone["anchor"] == "self_driven" and zone["self_driven_ft"] == 10
    assert zone["once_per_turn"] is True
    assert zone["origin_point"] == ORIGIN
    assert query_obscurement_row(combat, GOBLIN)["level"] == "heavily"
    assert query_obscurement_row(combat, MIRA)["level"] == "none"
    assert _saved(events) == {GOBLIN: False}
    assert _hit(events) == [(GOBLIN, 5, "poison", 5)]


def test_a_successful_save_halves_the_shared_roll() -> None:
    # The shared 5d8 is taken first (all ones = 5), then the CON save (20).
    _, _, events = _combat(rolls=[1, 1, 1, 1, 1, 20])
    assert _saved(events) == {GOBLIN: True}
    assert _hit(events) == [(GOBLIN, 2, "poison", 5)]


def test_upcasting_adds_one_d8_per_slot_above_five() -> None:
    _, _, events = _combat(slot_level=6, rolls=[1] * 400)
    assert _hit(events) == [(GOBLIN, 6, "poison", 6)]


# --- once per turn across the enter / end-of-turn boundaries -----------------


def test_entering_and_ending_the_turn_inside_settles_only_once() -> None:
    engine, instance, cast_events = _combat(goblin_cells=(OUTSIDE_CELL,))
    assert not _of(cast_events, "check.resolved", kind="saving_throw")

    _set_turn(engine, instance, GOBLIN)
    state = ruleset_runtime.state(instance)
    moved = engine.resolve_intent(instance, {
        "intent_id": "walk-in", "type": "move", "submitted_by": "gm",
        "actor_id": GOBLIN,
        "target_cell": {"x": 16, "y": 10},
        "expected_version": state["version"],
    }, SequenceRng([1] * 100))
    assert moved["ok"] is True, moved
    assert engine.apply_batch(instance, moved["event_batch"])["applied"] is True
    walk = moved["event_batch"]["events"]
    assert _of(walk, "dnd2024.zone.settled", boundary="enter")
    assert _saved(walk) == {GOBLIN: False}
    assert _hit(walk) == [(GOBLIN, 5, "poison", 5)]

    _, ended = _end_turn(engine, instance, rolls=[1] * 50)
    # The goblin ends its turn inside the fog, but it already made this save
    # on this very turn: no second save, no second `holder_turn_end` entry.
    assert not _of(ended, "check.resolved", kind="saving_throw")
    assert not _of(ended, "dnd2024.zone.settled", boundary="holder_turn_end")
    assert _hit(ended) == []


# --- the sphere drifts 10 feet away from the caster at the caster's turn start


def test_the_sphere_moves_away_and_settles_creatures_it_covers() -> None:
    # The goblin at (17,10) is outside the 20-ft sphere centred at x=12.5
    # (its cell spans 85-90 ft from the origin; the sphere reaches 82.5 ft).
    # After the drift to x=14.5 the sphere's edge is 92.5 ft and covers it.
    engine, instance, cast_events = _combat(goblin_cells=((17, 10),))
    assert not _of(cast_events, "dnd2024.zone.settled")
    assert _hit(cast_events) == []
    _, zone = _zone(instance)
    expires = (zone["expires_at_round"], zone["expires_at_minute"])

    # Ending the caster's own turn starts the goblin's turn: no drift.
    _, goblin_turn = _end_turn(engine, instance, rolls=[1] * 50)
    assert not _of(goblin_turn, "dnd2024.zone.moved")

    # The goblin ends its turn (outside the fog); the caster's next turn starts
    # and the sphere drifts east, into the goblin's space.
    events = _reach_turn_start(engine, instance, MIRA, rolls=[1] * 50)

    moved = _of(events, "dnd2024.zone.moved")
    assert len(moved) == 1
    assert moved[0]["origin_point"] == {"x": 14.5, "y": 10.5}
    assert "origin" not in moved[0]
    settled = _of(events, "dnd2024.zone.settled", boundary="enter")
    assert [event["actor_id"] for event in settled] == [GOBLIN]
    assert _saved(events) == {GOBLIN: False}
    assert _hit(events) == [(GOBLIN, 5, "poison", 5)]

    _, zone_after = _zone(instance)
    assert zone_after["origin_point"] == {"x": 14.5, "y": 10.5}
    # Moving only changes the origin: the spell's deadlines are untouched.
    assert (zone_after["expires_at_round"], zone_after["expires_at_minute"]) == expires


def test_in_theater_the_origin_steps_ten_feet_away_from_the_caster() -> None:
    engine, instance, cast_events = _theater_combat()
    # Cast at the goblin at 40 ft: the sphere covers 20-60 ft.
    assert _saved(cast_events) == {GOBLIN: False}
    _, zone = _zone(instance)
    assert zone["origin"] == 40
    expires = (zone["expires_at_round"], zone["expires_at_minute"])

    events = _reach_turn_start(engine, instance, MIRA, rolls=[1] * 100)

    moved = _of(events, "dnd2024.zone.moved")
    assert len(moved) == 1 and moved[0]["origin"] == 50
    assert "origin_point" not in moved[0]
    # SECOND at 65 ft was outside (40 + 20 = 60) and the sphere moved onto it.
    settled = _of(events, "dnd2024.zone.settled", boundary="enter")
    assert [event["actor_id"] for event in settled] == [SECOND]
    assert _saved(events)[SECOND] is False

    _, zone_after = _zone(instance)
    assert zone_after["origin"] == 50
    assert (zone_after["expires_at_round"], zone_after["expires_at_minute"]) == expires


# --- load-time refusal --------------------------------------------------------


def _area(**extra) -> dict:
    return {
        "mode": "area", "shape": "sphere", "size_ft": 20,
        "settlements": [{
            "at": "enter", "subject": "all", "save": "con",
            "effect_items": [{
                "damage": {"dice": "5d8", "type": "poison", "half_on_success": True},
            }],
        }],
        **extra,
    }


def test_the_loader_accepts_a_valid_self_driven_once_per_turn_area() -> None:
    Dnd2024CombatCatalog._validate_area_effect(
        _area(anchor="self_driven", self_driven_ft=10, once_per_turn=True),
        "spell:test",
    )


@pytest.mark.parametrize("extra, match", [
    ({"anchor": "follows_caster"}, "anchor is invalid"),
    ({"anchor": "self_driven"}, "needs a positive self_driven_ft"),
    ({"anchor": "self_driven", "self_driven_ft": 0}, "needs a positive self_driven_ft"),
    ({"anchor": "self_driven", "self_driven_ft": True}, "needs a positive self_driven_ft"),
    ({"self_driven_ft": 10}, "needs a self_driven anchor"),
    ({"once_per_turn": "yes"}, "once_per_turn must be a boolean"),
])
def test_the_loader_refuses_invalid_anchor_and_turn_flags(
    extra: dict, match: str,
) -> None:
    with pytest.raises(CombatCatalogError, match=match):
        Dnd2024CombatCatalog._validate_area_effect(_area(**extra), "spell:test")


def test_only_an_area_may_carry_self_driven_anchoring() -> None:
    with pytest.raises(CombatCatalogError, match="not part of the saving_throw shape"):
        _check_mode_shape(
            {"mode": "saving_throw", "save": "con", "anchor": "self_driven"},
            "spell:test",
        )
