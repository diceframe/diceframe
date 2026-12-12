"""S0-GEO7 E3: an area does not spread round a corner.

E1 could answer "does this wall block sight", E2 spent that answer on aiming --
a creature behind a wall is not a legal target and gets total cover.  Neither
touches the other half of the same rule: XPHB says an effect expands from its
origin in straight lines, and a location those lines cannot reach is not part
of the area.  So the goblin behind the wall was untargetable and still got hit
by a fireball placed on the far side of it.

The judgement is deliberately the same one: an obstacle blocks a line of effect
by providing Total Cover, and E2 settled that "blocks sight" is what that means
in this engine.  Reusing it is not a shortcut -- a second obstacle model is how
"unattackable but hittable" happens.

What stays out (recorded in the design note):

* whether the caster can *see* the point of origin is not checked here.  An
  origin placed behind a wall reaches nobody, so the failure mode is a wasted
  spell, not a free hit;
* a spell-created wall (``combat["zones"]``) is a different source of geometry
  and a later slice; this one reads ``board["walls"]`` only;
* a large creature's edge is not sampled: the line runs to the token's centre,
  the same point range and cover use.
"""

from __future__ import annotations

from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import obscurement
from src.rulesets.dnd2024.combat.area_settlement import zone_settlement_events

from dnd2024_monk_common import SequenceRng
from test_dnd2024_aoe_damage_spells import (
    CASTER_CELL, GM, MIRA, _engine_and_cast, _hit,
)

WEST = "enemy:goblin-1"
EAST = "enemy:goblin-2"

#: Caster at (6,10); the origin sits at the centre of the cell west of the
#: wall, and the two goblins are one cell apart on either side of it.  A 10-ft
#: sphere centred on (10.5, 10.5) covers both.
ORIGIN = {"x": 10.5, "y": 10.5}
GOBLIN_CELLS = [(9, 10), (12, 10)]


def _wall(*, sight: bool = True, door: bool = False, y1: float = 24.0) -> dict:
    return {
        "id": "w-divide", "x0": 11.0, "y0": 0.0, "x1": 11.0, "y1": y1,
        "blocks_movement": True, "blocks_sight": sight,
        "door": door, "door_state": "closed",
    }


def _cast(*, walls: list[dict] | None = None, doors: dict[str, str] | None = None):
    """One board, one origin, one shatter -- and the table's door state.

    The door is written as the layer E5's ``combat.set_door`` writes, before
    the cast: this file is about how geometry reads it, and the intent-to-layer
    half lives in ``test_dnd2024_entity_door.py``.
    """

    engine, instance, _resolved, _events = _engine_and_cast(
        "spell:shatter", goblin_cells=GOBLIN_CELLS, origin=ORIGIN,
        walls=walls, cast=False,
    )
    if doors:
        ruleset_runtime.state(instance)["combat"]["doors"] = dict(doors)
    intent = {
        "intent_id": "cast-at-the-wall", "type": "cast_spell",
        "submitted_by": "gm", "actor_id": MIRA, "spell_ref": "spell:shatter",
        "slot_level": 2, "area_origin": dict(ORIGIN),
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([1] * 400))
    assert resolved["ok"] is True, resolved
    return instance, resolved["event_batch"]["events"]


def _hits(events: list[dict[str, Any]]) -> set[str]:
    return {target for target, _amount, _type, _dice in _hit(events)}


# --- the geometry ----------------------------------------------------------


def test_the_blast_stops_at_the_wall_and_still_reaches_this_side() -> None:
    """One casting, two goblins: the near one burns, the far one does not.

    Both halves matter.  A test that only places a goblin behind a wall cannot
    tell "the wall stops the effect" from "the effect hit nobody at all", and
    the second one is how a silently broken area looks.
    """

    _instance, events = _cast(walls=[_wall()])

    assert _hits(events) == {WEST}


def test_without_the_wall_both_sides_burn() -> None:
    _instance, events = _cast()

    assert _hits(events) == {WEST, EAST}


def test_the_blast_goes_round_the_end_of_a_short_wall() -> None:
    """The wall stops at y = 8; the line from (10.5, 10.5) passes below it."""

    _instance, events = _cast(walls=[_wall(y1=8.0)])

    assert _hits(events) == {WEST, EAST}


def test_an_open_door_lets_the_blast_through() -> None:
    _instance, events = _cast(walls=[_wall(door=True)], doors={"w-divide": "open"})

    assert _hits(events) == {WEST, EAST}


def test_a_wall_of_force_does_not_stop_the_blast() -> None:
    """Same coordinates, ``blocks_sight: false``: "an invisible wall".

    Total Cover is concealment, so an invisible barrier is not cover and does
    not stop an effect spreading past it.  This is the case that keeps the
    judgement honest: if line of effect were keyed off *movement*, this goblin
    would be unreachable, and the reason is written into the data, not guessed.
    """

    _instance, events = _cast(walls=[_wall(sight=False)])

    assert _hits(events) == {WEST, EAST}


# --- the settlement, not just the template ---------------------------------


def _grid_combat():
    engine, instance, _resolved, _events = _engine_and_cast(
        "spell:shatter", goblin_cells=GOBLIN_CELLS, origin=ORIGIN,
        walls=[_wall()], cast=False,
    )
    return engine, instance


def _zone(**overrides: Any) -> dict[str, Any]:
    zone = {
        "id": "zone:divide", "shape": "sphere", "size_ft": 20,
        "origin_point": dict(ORIGIN),
        "projection": obscurement.GRID_PROJECTION,
        "save_dc": 15, "caster_id": MIRA,
        # 结算的每一项都要能回答"这条状态由哪个法术产生"，所以手工区域也要
        # 带来源。用真实的持续区域法术名，不是为了它的形状，是因为
        # `spell_ref` 会被写进 `condition.applied`，假名字会让解除魔法找不到它。
        "spell_ref": "spell:stinking_cloud", "slot_level": 3, "spell_level": 3,
        "settlements": [{
            "at": "holder_turn_start", "subject": "all", "save": "con",
            "effect_items": [
                {"condition": {"code": "poisoned"},
                 "lifetime": {"duration": "target_turn_end"}},
            ],
        }],
    }
    zone.update(overrides)
    return zone


def _settle(engine, instance, holder_id: str, zone: dict) -> list[dict[str, Any]]:
    combat = ruleset_runtime.state(instance)["combat"]
    combat["zones"] = {zone["id"]: zone}
    return zone_settlement_events(
        engine, instance, combat, "holder_turn_start",
        rng=SequenceRng([1] * 40), holder_id=holder_id,
    )


def _saves(events: list[dict[str, Any]]) -> list[str]:
    return [
        str(event["actor_id"]) for event in events
        if event["type"] == "check.resolved"
        and str(event.get("kind")) == "saving_throw"
    ]


def test_a_holder_trigger_does_not_reach_across_the_wall() -> None:
    """The persistent-zone path is a separate entry point and shares the filter.

    ``stinking_cloud`` settles at each occupant's turn start from its own
    origin.  A creature standing in the far half of the cloud, with the wall
    between it and the origin, is not affected -- the cloud did not get there.
    """

    engine, instance = _grid_combat()

    assert _saves(_settle(engine, instance, WEST, _zone())) == [WEST]
    assert _saves(_settle(engine, instance, EAST, _zone())) == []


def test_theatre_has_no_line_to_block() -> None:
    """A theater zone is measured on one axis, even if a board is still around.

    The board is deliberately left on the combat: with ``board`` absent, the
    "no board" guard alone would keep this green and the *mode* check could be
    deleted unnoticed.  The invariant being pinned is the module's own --
    "nothing here runs unless the grid mode is on".
    """

    engine, instance, _resolved, _events = _engine_and_cast(
        "spell:shatter", goblin_cells=GOBLIN_CELLS, origin=ORIGIN,
        walls=[_wall()], cast=False,
    )
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "theater"
    combat["positions"] = {WEST: 0, EAST: 10}
    combat["zones"] = {
        "zone:t": {
            **_zone(),
            "projection": obscurement.THEATER_PROJECTION,
            "origin": 0,
            "origin_point": dict(ORIGIN),
        },
    }

    events = zone_settlement_events(
        engine, instance, combat, "holder_turn_start",
        rng=SequenceRng([1] * 40), holder_id=EAST,
    )

    assert _saves(events) == [EAST]
