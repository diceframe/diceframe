"""S0-TERRAIN4: deep water is a price that asks who is crossing.

The map format has carried ``water[depth=deep]`` since the maps landed and the
compiler dropped it on the floor: a lake was flat ground, and a shark paid the
same as a farmer.  The first draft of this slice "fixed" that by compiling deep
water into an impassable wall, which is worse -- a wall is an unconditional
fact about a cell, so it stops the swimmer the rule exists for.  Deep water is
not an obstacle, it is an expensive crossing for anyone without a swim speed.

So the board records the water and charges nothing; ``terrain`` asks the mover.
What this pins, and why each one needs pinning:

* a walker without a swim speed pays one cell price per deep cell crossed, on
  top of the distance -- the SRD's "1 extra foot per foot";
* the same cell costs a swimmer nothing, and the swim speed it reads is the
  mover's own: a player's comes from the sheet through the turn's economy, an
  enemy's from its ``speeds`` map;
* flight pays nothing, for the same reason it is spared the mud: the budget was
  funded by the fly speed, so the feet are not on the ground;
* deep water and difficult terrain **add**, they do not compete.  The SRD's
  "2 extra feet if the water is also difficult terrain" is one foot for the
  water plus one for the bog, so a cell that is both costs three prices;
* a snapshot written before this field existed answers "cannot swim" instead of
  raising.  Old saves must keep replaying, and "no swim speed" is exactly what
  an old save meant;
* the board refuses a malformed water cell, and a board that marks no water
  costs the plain distance.

The one thing deliberately not here is the underwater combat rules (melee
disadvantage, ranged auto-miss past normal range, fire resistance while
submerged): they all need a per-creature ``submerged`` state, and a cell that
says "the water is deep" cannot say "someone dove into it".
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.combat import terrain as terrain_rules
from src.rulesets.dnd2024.combat.board_terrain import (
    board_deep_water_cells,
    board_in_deep_water,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, monk_draft, monk_instance

from test_dnd2024_combat import _set_turn

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
GOBLIN = "enemy:goblin-1"
SWIMMER = "enemy:sahuagin-1"
FLIER = "enemy:bat-1"
EMPTY = "enemy:nobody"

BOARD = {
    "id": "scene:lake", "width": 20, "height": 20, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}

#: One cell of lake.  Every test walks into it from ``(3, 3)``, so 5 feet of
#: distance plus whatever the water costs is the whole arithmetic.
DEEP = (4, 3)


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _swimmer() -> dict:
    """A sahuagin: walk 30, swim 40.  Deep water is home, not a wall."""

    enemy = goblin(position=0)
    enemy.update({
        "id": "sahuagin-1", "name": "Sahuagin", "hp": 400, "armor_class": 12,
        "speeds": {"walk": 30, "swim": 40}, "initiative_modifier": 0,
    })
    enemy.pop("speed", None)
    return enemy


def _flier() -> dict:
    """A bat: walk 5, fly 30.  Its budget is funded by flight."""

    enemy = goblin(position=0)
    enemy.update({
        "id": "bat-1", "name": "Bat", "hp": 400, "armor_class": 13,
        "speeds": {"walk": 5, "fly": 30}, "initiative_modifier": 0,
    })
    enemy.pop("speed", None)
    return enemy


def _combat(
    sheet: dict, *, player_cell: tuple[int, int] = (3, 3),
    goblin_cell: tuple[int, int] = (10, 10),
    swimmer_cell: tuple[int, int] = (10, 16),
    flier_cell: tuple[int, int] = (1, 1),
    deep: tuple[tuple[int, int], ...] = (DEEP,),
    difficult: tuple[tuple[int, int], ...] = (),
    swim_speed: int | None = None,
):
    """A grid combat on one board, with the player's own swim speed optional.

    ``swim_speed`` patches the character's derived profile instead of inventing
    a projection: the sheet is the canonical source, and the view copies it.
    A sheet finalized by the runtime has ``swim_speed: 0`` for this monk, which
    is the landbound case every other test uses.
    """

    local = deepcopy(sheet)
    if swim_speed is not None:
        local["ruleset_character"]["derived"]["swim_speed"] = swim_speed
    engine, instance = monk_instance(RUNTIME, local, uid="gm")
    board = deepcopy(BOARD)
    terrain: dict[str, Any] = {}
    if deep:
        terrain["deep_water"] = [list(cell) for cell in deep]
    if difficult:
        terrain["difficult"] = [list(cell) for cell in difficult]
    if terrain:
        board["terrain"] = terrain
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-lake", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [
            {**goblin(position=0), "hp": 400, "max_hp": 400}, _swimmer(), _flier(),
        ],
        "player_positions": {"gm": 0}, "board": board,
        "spatial_positions": {
            PLAYER: {"x": player_cell[0], "y": player_cell[1]},
            GOBLIN: {"x": goblin_cell[0], "y": goblin_cell[1]},
            SWIMMER: {"x": swimmer_cell[0], "y": swimmer_cell[1]},
            FLIER: {"x": flier_cell[0], "y": flier_cell[1]},
        },
    }, SequenceRng([20, 1, 15]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _combat_state(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _walk_ok(engine, instance, actor_id: str, cell: tuple[int, int]) -> dict:
    version = int(ruleset_runtime.state(instance)["version"])
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"walk-{version}", "type": "move", "expected_version": version,
        "submitted_by": "gm", "actor_id": actor_id,
        "target_cell": {"x": cell[0], "y": cell[1]},
    }, SequenceRng([1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def _charged(batch: dict) -> int:
    moved = [
        event for event in batch["events"]
        if event["type"] == "dnd2024.position.changed"
    ]
    assert len(moved) == 1, moved
    return int(moved[0]["movement_cost"])


# ---------------------------------------------------------------------------
# 1-3: the board block itself
# ---------------------------------------------------------------------------


def test_the_board_keeps_the_lake_and_drops_an_empty_one() -> None:
    board = spatial.normalize_board({
        **BOARD, "terrain": {"deep_water": [[2, 2], [3, 2]]},
    })

    assert board["terrain"] == {"deep_water": [[2, 2], [3, 2]]}

    # An empty list is not a claim: the board says nothing, exactly as a board
    # built before this layer existed says nothing.
    empty = spatial.normalize_board({**BOARD, "terrain": {"deep_water": []}})
    assert empty.get("terrain") in ({}, None)


def test_the_board_refuses_a_water_cell_that_is_not_a_cell() -> None:
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.normalize_board({**BOARD, "terrain": {"deep_water": [[1]]}})

    assert caught.value.code == "INVALID_BOARD"
    assert "deep_water" in str(caught.value)


def test_a_board_without_the_layer_has_no_deep_water() -> None:
    board = spatial.normalize_board({**BOARD})

    assert board_deep_water_cells(board) == frozenset()
    assert board_in_deep_water(board, DEEP) is False


def test_any_cell_under_a_large_body_is_in_the_lake() -> None:
    """The anchor is where the token is drawn, not where the body is."""

    board = spatial.normalize_board({
        **BOARD, "terrain": {"deep_water": [[2, 2]]},
    })
    large = {"w": 2, "h": 2}

    # Anchor on dry ground, one cell of the body in the water.
    assert board_in_deep_water(board, (1, 1), large) is True
    # Anchor on the water, rest of the body dry.
    assert board_in_deep_water(board, (2, 2), large) is True
    # Entirely out of it.
    assert board_in_deep_water(board, (8, 8), large) is False
    # The same body without its size is priced as one cell.
    assert board_in_deep_water(board, (1, 1)) is False


# ---------------------------------------------------------------------------
# 4-6: what the crossing costs
# ---------------------------------------------------------------------------


def test_a_walker_who_cannot_swim_pays_for_the_water(sheet) -> None:
    engine, instance = _combat(sheet)
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, DEEP)

    assert _charged(batch) == 10, "5 尺距离 + 5 尺深水"
    assert _combat_state(instance)["economy"]["movement"] == 20


def test_the_same_cell_costs_a_swimmer_nothing(sheet) -> None:
    engine, instance = _combat(sheet, swim_speed=40)
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, DEEP)

    assert _charged(batch) == 5, "会游泳的人按原价过水"


def test_an_enemy_swimmer_is_spared_by_its_own_speeds(sheet) -> None:
    """The price is asked of the mover, and a monster's speeds are its own."""

    engine, instance = _combat(sheet, deep=((11, 16),))
    _set_turn(engine, instance, SWIMMER)

    batch = _walk_ok(engine, instance, SWIMMER, (11, 16))

    assert _charged(batch) == 5


def test_an_enemy_walker_pays_even_though_a_swimmer_is_on_the_board(sheet) -> None:
    """One creature's swim speed must not become the table's."""

    engine, instance = _combat(sheet, deep=((11, 10),))
    _set_turn(engine, instance, GOBLIN)

    batch = _walk_ok(engine, instance, GOBLIN, (11, 10))

    assert _charged(batch) == 10


def test_flight_does_not_pay_for_the_water(sheet) -> None:
    engine, instance = _combat(sheet, deep=((2, 1),))
    _set_turn(engine, instance, FLIER)

    batch = _walk_ok(engine, instance, FLIER, (2, 1))

    assert _charged(batch) == 5, "飞过去的人不踩水面"


def test_deep_water_and_difficult_ground_both_charge(sheet) -> None:
    """一格里既有泥又有深水：两个价格相加，取最大值会白送沼泽一个折扣。"""

    engine, instance = _combat(sheet, deep=(DEEP,), difficult=(DEEP,))
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, DEEP)

    assert _charged(batch) == 15, "5 尺距离 + 5 尺泥 + 5 尺水"


def test_a_board_with_no_water_costs_the_distance(sheet) -> None:
    engine, instance = _combat(sheet, deep=())
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, DEEP)

    assert _charged(batch) == 5


def test_the_hint_prices_the_water_the_way_the_gate_does(sheet) -> None:
    """高亮集合与闸门必须是同一个价格。

    两套算法给出不同答案时，玩家会点到服务端准备拒绝的格子——`board.walls`
    那次已经踩过：服务端放行、AI 放行、玩家点不过去，反过来更糟。
    """

    engine, instance = _combat(sheet)
    _set_turn(engine, instance, PLAYER)

    cells = engine.gameplay_view(instance)["combat"]["reachable"]["cells"]

    assert cells[f"{DEEP[0]},{DEEP[1]}"] == 10, "深水格按 5 尺距离 + 5 尺水报价"
    assert cells["4,4"] == 5, "同样一步的平地仍是 5 尺"


# ---------------------------------------------------------------------------
# 7: the snapshot written before the field existed
# ---------------------------------------------------------------------------


def test_a_snapshot_without_swim_speed_is_treated_as_landbound(sheet) -> None:
    """A save from before this slice has no ``economy.swim_speed``.

    It must price like a walker, not raise: the creature did not become a
    swimmer overnight, and an old table must keep replaying.
    """

    _, instance = _combat(sheet)
    combat = deepcopy(_combat_state(instance))
    combat["economy"].pop("swim_speed", None)

    cost = terrain_rules.move_cost_ft(combat, PLAYER, {"x": DEEP[0], "y": DEEP[1]})

    assert cost == 10
    assert terrain_rules.swim_speed_of(combat, PLAYER) == 0


def test_another_actors_economy_is_not_this_actors_swim_speed(sheet) -> None:
    """The economy is one creature's turn; reading it for someone else lies."""

    _, instance = _combat(sheet, swim_speed=40)
    combat = _combat_state(instance)

    # The turn belongs to the player, who can swim.  The goblin cannot, and the
    # player's snapshot must not be read for it.
    assert combat["economy"]["actor_id"] == PLAYER
    assert terrain_rules.swim_speed_of(combat, PLAYER) == 40
    assert terrain_rules.swim_speed_of(combat, GOBLIN) == 0
    assert terrain_rules.swim_speed_of(combat, EMPTY) == 0
