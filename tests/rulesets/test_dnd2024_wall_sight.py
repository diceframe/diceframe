"""S0-GEO7 E2: a wall that blocks sight hides what is behind it.

E1 gave the board two independent answers -- can a creature walk through, can
it see through -- and E5 made the second one move when a door opens.  Neither
of them had a *consumer*: `wall_blocks(channel="sight")` was correct and never
asked, so a goblin behind a stone wall was still a legal attack target and got
no cover from the stone.

The rules fact this rests on is one sentence, not two: XPHB's Area of Effect
section says only an obstacle that provides Total Cover can block an effect
spreading from its origin, and Total Cover's own text is "cannot be targeted
directly".  So blocking sight and being untargetable are the same judgement,
and the ladder in `cover.py` already has the rung for it -- total is also the
top of the ladder, which is why no source merging is needed here.

What is deliberately out of this slice (recorded in the design note):

* area effects do not yet fail to spread round a corner -- that is E3, and it
  is a different question ("can the effect arrive", not "can it be aimed");
* ``cover_level`` / Hide still has no observer, so a Hide check cannot yet say
  "hidden from that archer but not from this one";
* the two thirds of the cover ladder that need "how much of the body is
  hidden" stay unmodelled; a flat map can only answer total.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import environment, spatial
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, monk_draft
from test_dnd2024_combat import (
    _companion, _goblin, _instance as _plain_instance, _seed_companion,
    _set_turn,
)
from test_dnd2024_grid_combat import BOARD, ENEMY, PLAYER, _combat, _start
from test_dnd2024_multiattack import (
    _attack as _multiattack_attack,
    _enemy as _multiattack_enemy,
    _instance as _multiattack_instance,
)

RUNTIME = Dnd2024Runtime()

MIRA = "companion:mira"


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


SOLID_WALL = {
    "id": "w-solid",
    "x0": 3.0, "y0": 0.0, "x1": 3.0, "y1": 9.0,
    "blocks_movement": True, "blocks_sight": True,
    "door": False, "door_state": "closed",
}
#: Same wall, stopping at y = 2: walking past its end puts the two creatures on
#: one side of it without moving the wall.
SHORT_WALL = {**SOLID_WALL, "id": "w-short", "y1": 2.0}
#: Wall of Force: "an invisible wall".  Stops the walk, not the arrow.
FORCE_WALL = {**SOLID_WALL, "id": "w-force", "blocks_sight": False}
DOOR_WALL = {**SOLID_WALL, "id": "w-door", "door": True}


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _geometry(
    positions: dict[str, dict[str, int]], *walls: dict,
) -> dict[str, Any]:
    """The geometry layer on its own: a board, some stand-ins, no doors open."""

    return {
        "position_mode": "grid",
        "board": spatial.normalize_board({
            "id": "scene:wall", "width": 12, "height": 9, "cell_size": 5,
            "walls": [deepcopy(wall) for wall in (walls or (SOLID_WALL,))],
        }),
        "spatial_position": positions,
        "doors": {},
    }


def _attack_intent(engine, instance, *, target_id: str = ENEMY) -> dict:
    # 武器从服务端给出的可用意图里取：写死一个角色没有的 ref，正例会在
    # "attack profile is not available" 上先红，墙挡不挡根本轮不到。
    weapons = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "attack"
    )["weapons"]
    weapon = next(item for item in weapons if int(item.get("range") or 5) <= 5)
    return {
        "intent_id": f"attack-{_state(instance)['version']}",
        "type": "attack",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": "gm",
        "actor_id": PLAYER,
        "target_id": target_id,
        "weapon_ref": weapon["weapon_ref"],
    }


def _validate(engine, instance, intent: dict) -> dict:
    return engine.validate_intent(instance, intent)


def _set_door(engine, instance, state: str) -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"door-{state}-{_state(instance)['version']}",
        "type": "combat.set_door",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": "gm",
        "wall_id": "w-door",
        "state": state,
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


# ---- the cover row --------------------------------------------------------


def test_a_wall_gives_the_far_side_total_cover() -> None:
    """The row, not just "is it blocked": consumers downstream read the level."""

    row = environment.wall_cover_row(
        _geometry({"near": {"x": 1, "y": 1}, "far": {"x": 6, "y": 1}}),
        "near", "far",
    )

    assert row is not None
    assert row["level"] == "total"
    # Total cover is +5 on the way in, and "cannot be targeted" on the way out;
    # the row carries the first because the second is a validation refusal.
    assert row["armor_class_bonus"] == 5
    assert row["dex_save_bonus"] == 5
    assert row["sources"] == ["wall:w-solid"]


def test_cover_is_a_relation_not_a_property() -> None:
    """The same wall hides the same creature from one side only.

    Two creatures stand one cell either side of the wall's line; the third one
    is on the target's side of it.  Same target, same wall, two answers -- which
    is why the query takes an observer at all.
    """

    geometry = _geometry({
        "left": {"x": 1, "y": 1},
        "right": {"x": 4, "y": 1},
        "target": {"x": 3, "y": 1},
    }, SHORT_WALL)

    assert environment.wall_cover_row(geometry, "left", "target") is not None
    assert environment.wall_cover_row(geometry, "right", "target") is None


def test_a_wall_of_force_hides_nothing() -> None:
    """Both booleans are real: the invisible wall stops a walk and not an arrow."""

    geometry = _geometry({"near": {"x": 1, "y": 1}, "far": {"x": 6, "y": 1}})

    assert environment.wall_cover_row(geometry, "near", "far") is not None
    force = _geometry(
        {"near": {"x": 1, "y": 1}, "far": {"x": 6, "y": 1}}, FORCE_WALL,
    )
    assert environment.wall_cover_row(force, "near", "far") is None


def test_an_open_door_hides_nothing_and_a_closed_one_does() -> None:
    geometry = _geometry({"near": {"x": 1, "y": 1}, "far": {"x": 6, "y": 1}}, DOOR_WALL)

    assert environment.wall_cover_row(geometry, "near", "far") is not None

    geometry["doors"] = {"w-door": "open"}
    assert environment.wall_cover_row(geometry, "near", "far") is None


def test_a_source_is_never_its_own_cover() -> None:
    geometry = _geometry({"one": {"x": 1, "y": 1}, "two": {"x": 6, "y": 1}})

    assert environment.wall_cover_row(geometry, "one", "one") is None
    assert environment.wall_cover_row(geometry, "", "two") is None


def test_an_actor_with_no_position_is_not_silently_uncovered() -> None:
    """Fail closed: "no position" is a broken board, not a clear line of sight."""

    geometry = _geometry({"one": {"x": 1, "y": 1}, "two": {"x": 6, "y": 1}})

    with pytest.raises(spatial.SpatialError, match="MISSING_SPATIAL_POSITION"):
        environment.wall_cover_row(geometry, "ghost", "two")


def test_theatre_never_reads_a_board() -> None:
    """The module's own promise: nothing here runs unless the fight is on a grid.

    A board-shaped mapping is not enough -- ``position_mode`` decides, and a
    theatre combat that somehow carried one still has no geometry to stand
    behind.
    """

    grid = _geometry({"near": {"x": 1, "y": 1}, "far": {"x": 6, "y": 1}})
    combat: dict[str, Any] = {
        "position_mode": "theater",
        "board": grid["board"],
        "spatial_position": grid["spatial_position"],
        "doors": {},
    }

    assert environment.wall_cover_row(combat, "near", "far") is None


# ---- what the engine does with it -----------------------------------------


def test_an_attack_across_a_wall_is_refused(sheet) -> None:
    """Total cover is "cannot be targeted directly", so this never reaches a roll."""

    engine, instance, _ = _start(
        sheet,
        walls=[deepcopy(SOLID_WALL)],
        positions={PLAYER: {"x": 2, "y": 1}, ENEMY: {"x": 3, "y": 1}},
    )

    refused = _validate(engine, instance, _attack_intent(engine, instance))

    assert refused["ok"] is False
    assert "a wall blocks the line to that target" in refused["error"]


def test_stepping_past_the_end_of_the_wall_lets_the_attack_through(sheet) -> None:
    """The refusal reads geometry, not "there is a wall on this board"."""

    engine, instance, _ = _start(
        sheet,
        walls=[deepcopy(SHORT_WALL)],
        positions={PLAYER: {"x": 2, "y": 4}, ENEMY: {"x": 3, "y": 4}},
    )

    assert _validate(engine, instance, _attack_intent(engine, instance))["ok"] is True


def test_a_wall_of_force_does_not_stop_the_attack(sheet) -> None:
    """同一对坐标、同一面墙的位置，只换 `blocks_sight`：拒绝必须跟着那个布尔走。"""

    engine, instance, _ = _start(
        sheet,
        walls=[deepcopy(FORCE_WALL)],
        positions={PLAYER: {"x": 2, "y": 1}, ENEMY: {"x": 3, "y": 1}},
    )

    assert _validate(engine, instance, _attack_intent(engine, instance))["ok"] is True


def test_opening_the_door_lets_the_attack_through(sheet) -> None:
    """E5 and E2 meet here: the wall does not move, the door does."""

    engine, instance, _ = _start(
        sheet,
        walls=[deepcopy(DOOR_WALL)],
        positions={PLAYER: {"x": 2, "y": 1}, ENEMY: {"x": 3, "y": 1}},
    )
    assert _validate(engine, instance, _attack_intent(engine, instance))["ok"] is False

    _set_door(engine, instance, "open")

    assert _validate(engine, instance, _attack_intent(engine, instance))["ok"] is True


def test_the_engine_cover_row_names_the_wall_and_totals_the_ac(sheet) -> None:
    engine, instance, _ = _start(
        sheet,
        walls=[deepcopy(SOLID_WALL)],
        positions={PLAYER: {"x": 2, "y": 1}, ENEMY: {"x": 3, "y": 1}},
    )
    combat = _combat(instance)
    target = engine._actor_view(instance, combat, ENEMY)

    row = engine._cover_record(instance, combat, target, observer_id=PLAYER)

    assert row["level"] == "total"
    assert row["armor_class_bonus"] == 5
    assert row["sources"] == ["wall:w-solid"]


def test_a_declared_half_cover_does_not_outlive_a_wall(sheet) -> None:
    """The declaration precedence is about *derived* sources, not about the map.

    A GM who wants a wall-hidden target shootable opens the door or moves the
    wall; declaring half cover is not a way to shoot through stone.
    """

    engine, instance, _ = _start(
        sheet,
        walls=[deepcopy(SOLID_WALL)],
        positions={PLAYER: {"x": 2, "y": 1}, ENEMY: {"x": 3, "y": 1}},
    )
    declared = engine.resolve_intent(instance, {
        "intent_id": "cover-half",
        "type": "combat.set_cover",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": "gm",
        "target_id": ENEMY,
        "level": "half",
    }, SequenceRng([]))
    assert declared["ok"] is True, declared
    assert engine.apply_batch(instance, declared["event_batch"])["applied"] is True

    combat = _combat(instance)
    target = engine._actor_view(instance, combat, ENEMY)
    row = engine._cover_record(instance, combat, target, observer_id=PLAYER)

    assert _combat(instance)["cover"][ENEMY]["level"] == "half"
    assert row["level"] == "total"


def test_hide_still_cannot_see_the_wall(sheet) -> None:
    """Pinned on purpose: this is the boundary of the slice, not an oversight.

    ``cover_level`` answers "is this creature behind cover", with no observer,
    because Hide compares two states of one creature.  Making it ask the wall
    means answering "hidden from *whom*", which is a different slice.
    """

    engine, instance, _ = _start(
        sheet,
        walls=[deepcopy(SOLID_WALL)],
        positions={PLAYER: {"x": 2, "y": 1}, ENEMY: {"x": 3, "y": 1}},
    )

    assert engine.cover_level(instance, _combat(instance), ENEMY) == "none"


# ---- an enemy's whole routine ---------------------------------------------


def _beast_board(*, walls: list[dict]) -> tuple[Any, Any]:
    """A beast with a multiattack and the player one cell away, on a grid."""

    engine, instance = _multiattack_instance()
    beast = {
        **_multiattack_enemy(
            [_multiattack_attack("rend-0", "Rend")],
            [{
                "id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
                "repeat": {"attack_id": "rend-0", "count": 2},
            }],
        ),
        # 2x2 的底座会和隔壁的玩家叠格，夹具里换成 Medium。
        "size": "medium",
    }
    started = engine.resolve_intent(instance, {
        "intent_id": "start-wall-beast", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [beast], "player_positions": {"gm": 0},
        "board": {**deepcopy(BOARD), "walls": [deepcopy(w) for w in walls]},
        "spatial_positions": {
            PLAYER: {"x": 3, "y": 1}, "enemy:beast-1": {"x": 2, "y": 1},
        },
    }, SequenceRng([20, 1]))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    _set_turn(engine, instance, "enemy:beast-1")
    return engine, instance


def _multiattack_intent(instance) -> dict:
    return {
        "intent_id": "multi-wall", "type": "multiattack",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": PLAYER, "action_id": "multiattack-0",
    }


def test_a_multiattack_cannot_reach_through_a_wall() -> None:
    """The other validator that picks a creature target.  One action, N attacks:
    refusing after the first hit would leave half a routine resolved."""

    engine, instance = _beast_board(walls=[deepcopy(SOLID_WALL)])

    refused = engine.validate_intent(instance, _multiattack_intent(instance))

    assert refused["ok"] is False
    assert "a wall blocks the line to that target" in refused["error"]


def test_a_multiattack_with_no_wall_between_still_works() -> None:
    engine, instance = _beast_board(walls=[])

    assert engine.validate_intent(instance, _multiattack_intent(instance))["ok"] is True


# ---- spells ---------------------------------------------------------------


def _caster_board(*, walls: list[dict]) -> tuple[Any, Any]:
    """A grid fight with Mira on the far side of the wall from the goblin."""

    engine, instance = _plain_instance()
    mira = _companion(
        "mira", "Mira", hp=400, slots={4: 1}, prepared=["spell:blight"],
    )
    mira["ruleset_character"]["derived"]["spell_save_dc"] = 17
    _seed_companion(instance, mira)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-wall-spell", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [{**_goblin(), "id": "goblin-1", "hp": 400, "max_hp": 400}],
        "player_positions": {"gm": 0},
        "board": {**deepcopy(BOARD), "walls": [deepcopy(w) for w in walls]},
        "spatial_positions": {
            MIRA: {"x": 1, "y": 1},
            ENEMY: {"x": 6, "y": 5},
            PLAYER: {"x": 1, "y": 7},
        },
    }, SequenceRng([20, 1]))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    _set_turn(engine, instance, MIRA)
    return engine, instance


def _cast(engine, instance) -> dict:
    return engine.resolve_intent(instance, {
        "intent_id": "cast-blight", "type": "cast_spell",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": "gm", "actor_id": MIRA,
        "spell_ref": "spell:blight", "slot_level": 4,
        "target_ids": [ENEMY],
    }, SequenceRng([1] * 60))


def test_a_spell_cannot_pick_a_target_behind_a_wall() -> None:
    """Same judgement as the attack: "a creature you can see"."

    Kept apart from the attack case because the two live in different
    validators, and the wall is only one sentence in each.
    """

    engine, instance = _caster_board(walls=[deepcopy(SOLID_WALL)])

    refused = _cast(engine, instance)

    assert refused["ok"] is False
    assert "a wall blocks the line to that target" in refused["error"]


def test_the_same_spell_lands_when_the_line_is_clear() -> None:
    """Without this, "refused" would also pass if casting were broken."""

    engine, instance = _caster_board(walls=[])

    assert _cast(engine, instance)["ok"] is True
