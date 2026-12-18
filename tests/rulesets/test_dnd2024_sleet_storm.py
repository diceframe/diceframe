"""S0-SP zone_cells S2: Sleet Storm — the first settlement that costs Concentration.

Sleet Storm lands on the ground S1 and S2 already paved (Heavily Obscured,
Difficult Terrain, cylinder, concentration) and asks for one thing the area
model could not say: "must succeed on a Dexterity saving throw or have the
Prone condition and lose Concentration."  The slice adds a parameterless
``end_concentration`` atom payload and pins the behaviour:

* the declaration matches the SRD text (cylinder, 20 ft radius, 150 ft,
  heavily obscured, difficult terrain, 1 minute, DEX save, no upcast);
* the cast itself settles nobody -- a creature already inside only rolls when
  it enters or starts its turn there;
* failing costs the target its own Concentration (``concentration.ended``,
  ``reason: "spell_effect"``) and knocks it Prone, in that order; succeeding
  costs nothing; a creature that is not concentrating only falls Prone;
* the ledger is recorded before the effect lands, so when the *caster* fails
  inside their own storm the zone can be removed by the same batch without the
  "settled zone does not exist" error;
* the loader refuses ``end_concentration`` with parameters and refuses it
  outside the area shape.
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
SPELL = "spell:sleet_storm"
SAVE_DC = 17
CASTER_CELL = (6, 10)
TARGET_CELL = (12, 10)
OUTSIDE_CELL = (18, 10)
INSIDE_CELL = (15, 10)
ORIGIN = {"x": 12.5, "y": 10.5}


def _catalog() -> Dnd2024CombatCatalog:
    return Dnd2024CombatCatalog.from_bundle(RUNTIME.load_bundle("en"))


def _combat(
    *,
    goblin_cells: tuple[tuple[int, int], ...] = (TARGET_CELL,),
    caster_cell: tuple[int, int] = CASTER_CELL,
    rolls: list[int] | None = None,
):
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots={3: 2, 4: 1}, prepared=[SPELL],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-storm", "type": "combat.start", "expected_version": 0,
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
        "id": "scene:storm", "width": 24, "height": 20, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    positions = {MIRA: caster_cell, GM: (0, 0), **{
        f"enemy:goblin-{index + 1}": cell
        for index, cell in enumerate(goblin_cells)
    }}
    combat["spatial_position"] = {
        actor_id: {"x": cell[0], "y": cell[1], "footprint": {"w": 1, "h": 1}}
        for actor_id, cell in positions.items()
    }
    _set_turn(engine, instance, MIRA)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "cast-storm", "type": "cast_spell", "submitted_by": "gm",
        "actor_id": MIRA, "spell_ref": SPELL, "slot_level": 3,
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


def _saved(events: list[dict]) -> dict[str, bool]:
    return {
        str(event["actor_id"]): bool(event.get("success"))
        for event in events
        if event["type"] == "check.resolved" and str(event.get("kind")) == "saving_throw"
    }


def _prone(events: list[dict]) -> list[str]:
    return [
        str(event["target_id"]) for event in events
        if event["type"] == "condition.applied"
        and str(event.get("condition")) == "prone"
    ]


def _ended(events: list[dict]) -> list[dict]:
    return _of(events, "dnd2024.concentration.ended")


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
    """End turns until ``target`` begins a turn; return the batch that did it."""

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
    effect = _catalog().spell_effects["sleet_storm"]
    assert effect["mode"] == "area"
    assert effect["shape"] == "cylinder" and effect["size_ft"] == 20
    assert effect["range_kind"] == "feet" and effect["range"] == 150
    assert effect["level"] == "heavily"
    assert effect["difficult_terrain"] is True
    assert effect["concentration"] is True
    assert effect["duration_rounds"] == 10
    assert "upcast_damage" not in effect
    _, items = normalize_spell_effect(effect)
    area = next(item["area"] for item in items if "area" in item)
    assert area["level"] == "heavily"
    assert area["difficult_terrain"] is True
    rules = {rule["at"]: rule for rule in effect["settlements"]}
    assert set(rules) == {"enter", "holder_turn_start"}
    for rule in rules.values():
        assert rule["subject"] == "all" and rule["save"] == "dex"
        assert rule["effect_items"] == [
            {"end_concentration": {}},
            {"condition": {"code": "prone"}, "lifetime": {"duration": "until_stand"}},
        ]


# --- the zone lands and is both heavily obscured and difficult ---------------


def test_the_storm_obscures_heavily_and_makes_the_ground_difficult() -> None:
    _, instance, _ = _combat()
    combat = ruleset_runtime.state(instance)["combat"]
    zone_id, zone = _zone(instance)
    assert zone["projection"] == "grid_2d"
    assert zone["level"] == "heavily"
    assert zone["difficult_terrain"] is True

    row = query_obscurement_row(combat, GOBLIN)
    assert row["level"] == "heavily"
    assert row["blocks_sight"] is True
    assert row["sources"] == [f"zone:{zone_id}"]

    assert terrain.cell_is_difficult(combat, TARGET_CELL) is True
    assert terrain.cell_is_difficult(combat, CASTER_CELL) is False
    assert query_obscurement_row(combat, MIRA)["level"] == "none"


# --- the cast settles nobody already standing inside -------------------------


def test_the_cast_itself_settles_nobody_standing_inside() -> None:
    _, instance, events = _combat()
    assert not _of(events, "dnd2024.zone.settled")
    assert _saved(events) == {}
    assert _prone(events) == []
    assert _ended(events) == []
    zone_id, _ = _zone(instance)
    assert zone_id


# --- the turn-start save ------------------------------------------------------


def test_failing_at_turn_start_falls_prone_and_ends_concentration() -> None:
    engine, instance, _ = _combat()
    events = _reach_turn_start(engine, instance, GOBLIN, rolls=[1])

    settled = _of(events, "dnd2024.zone.settled", boundary="holder_turn_start")
    assert [event["actor_id"] for event in settled] == [GOBLIN]
    assert _saved(events) == {GOBLIN: False}
    assert _prone(events) == [GOBLIN]
    # The goblin is not concentrating on anything: falling Prone is the whole
    # consequence, and no phantom concentration loss enters the stream.
    assert _ended(events) == []
    # The caster's own concentration is untouched.
    _, zone = _zone(instance)
    assert zone["concentration"] is True


def test_succeeding_at_turn_start_costs_nothing() -> None:
    engine, instance, _ = _combat()
    events = _reach_turn_start(engine, instance, GOBLIN, rolls=[20])

    settled = _of(events, "dnd2024.zone.settled", boundary="holder_turn_start")
    assert [event["actor_id"] for event in settled] == [GOBLIN]
    assert _saved(events) == {GOBLIN: True}
    assert _prone(events) == []
    assert _ended(events) == []
    zone_id, _ = _zone(instance)
    assert zone_id


def test_walking_into_the_storm_settles_the_entering_creature() -> None:
    engine, instance, cast_events = _combat(goblin_cells=(TARGET_CELL, OUTSIDE_CELL))
    assert not _of(cast_events, "dnd2024.zone.settled")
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
    assert _saved(events) == {SECOND: False}
    assert _prone(events) == [SECOND]
    assert _ended(events) == []


# --- the caster fails inside their own storm ---------------------------------


def test_the_caster_failing_in_their_own_storm_loses_the_zone() -> None:
    # The caster stands in the storm: at her next turn start the settlement
    # ends her concentration on this very zone, and the reducer removes it.
    # The ledger must be written before that effect, or the same batch ends
    # with "settled zone does not exist".
    engine, instance, cast_events = _combat(
        goblin_cells=(OUTSIDE_CELL,), caster_cell=TARGET_CELL,
    )
    assert _prone(cast_events) == []
    zone_id, _ = _zone(instance)

    events = _reach_turn_start(engine, instance, MIRA, rolls=[1])

    assert _saved(events) == {MIRA: False}
    ended = _ended(events)
    assert len(ended) == 1
    assert list(ended[0]) == ["type", "actor_id", "reason"]
    assert ended[0]["actor_id"] == MIRA
    assert ended[0]["reason"] == "spell_effect"
    # End-of-concentration lands before the Prone condition the same rule adds.
    types = [event["type"] for event in events]
    assert types.index("dnd2024.concentration.ended") < types.index("condition.applied")
    assert _prone(events) == [MIRA]
    # The failed save removed the concentrating zone, and the caster is no
    # longer holding anything.
    assert ruleset_runtime.state(instance)["combat"]["zones"] == {}
    assert engine._actor_view(
        instance, ruleset_runtime.state(instance)["combat"], MIRA,
    ).get("concentration") is None

    # Nothing is left to settle: cycling another round produces no zone event.
    later = _reach_turn_start(engine, instance, MIRA, rolls=[1])
    assert not _of(later, "dnd2024.zone.settled")
    assert _ended(later) == []
    assert _prone(later) == []


# --- load-time refusal --------------------------------------------------------


def _area(**extra) -> dict:
    return {
        "mode": "area", "shape": "cylinder", "size_ft": 20,
        "settlements": [{
            "at": "enter", "subject": "all", "save": "dex",
            "effect_items": [{"end_concentration": {}}],
        }],
        **extra,
    }


def test_the_loader_accepts_parameterless_end_concentration() -> None:
    Dnd2024CombatCatalog._validate_area_effect(
        _area(settlements=[{
            "at": "holder_turn_start", "subject": "all", "save": "dex",
            "effect_items": [
                {"end_concentration": {}},
                {"condition": {"code": "prone"},
                 "lifetime": {"duration": "until_stand"}},
            ],
        }]),
        "spell:test",
    )


def test_the_loader_refuses_end_concentration_with_parameters() -> None:
    with pytest.raises(CombatCatalogError, match="end_concentration has unknown field"):
        Dnd2024CombatCatalog._validate_area_effect(
            _area(settlements=[{
                "at": "enter", "subject": "all", "save": "dex",
                "effect_items": [{"end_concentration": {"max": 1}}],
            }]),
            "spell:test",
        )


def test_only_an_area_settlement_may_carry_end_concentration() -> None:
    with pytest.raises(CombatCatalogError, match="not part of the saving_throw shape"):
        _check_mode_shape(
            {"mode": "saving_throw", "save": "dex", "end_concentration": {}},
            "spell:test",
        )
