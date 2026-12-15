"""S0-TERRAIN2: the ground the map itself is made of.

Until this slice every difficult cell came from a spell.  A wilderness map marks
bog, scree and undergrowth in the scene itself, and those cells have to cost
what a grease patch costs -- otherwise a map full of swamp plays like a parking
lot and the tactical map is decoration.

What this pins, and why each one needs pinning:

* a marked cell costs one extra foot per foot crossed, priced through the same
  function the gate and the recorded event share, so a move cannot be accepted
  at one number and written down at another;
* flat cells on a marked map still cost the distance: terrain is not a tax on
  the whole board;
* a board with no terrain block charges nothing, which is every save written
  before this layer existed;
* a spell's zone and the map's mark on the same cell charge once.  Two sources
  that each answer "difficult" must not each add five feet;
* a body larger than a cell pays for the bog its footprint covers even when its
  anchor cell is dry, because the anchor is where the token is drawn;
* the marks survive the event stream.  Replay rebuilds the board from the
  ``combat.started`` event rather than from the scene, so a mark that only
  lived in the scene would vanish on the first reconnect.

The theatre board is deliberately absent: it has no cells at all, a limit
``test_dnd2024_difficult_terrain`` already records.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime, tactical_scene
from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.combat.board_terrain import (
    board_cell_is_difficult,
    board_difficult_cells,
    footprint_cells,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_gameplay

from dnd2024_monk_common import SequenceRng, goblin, monk_draft, monk_instance

from test_dnd2024_combat import _companion, _seed_companion, _set_turn

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
MIRA = "companion:mira"
GOBLIN = "enemy:goblin-1"
OGRE = "enemy:ogre-1"
SAVE_DC = 17

BOARD = {
    "id": "scene:fen", "width": 20, "height": 20, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}

#: `grease` is a 10-ft cube; origin on a cell corner spans exactly cells 4 and 5.
GREASE_ORIGIN = {"x": 5.0, "y": 5.0}


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _ogre() -> dict:
    """An ogre: walk 60, and a body two cells wide."""

    enemy = goblin(position=0)
    enemy.update({
        "id": "ogre-1", "name": "Ogre", "hp": 400, "armor_class": 11,
        "speeds": {"walk": 60}, "initiative_modifier": 0, "size": "large",
    })
    enemy.pop("speed", None)
    return enemy


def _start(
    sheet: dict, *, player_cell: tuple[int, int] = (3, 4),
    bog: tuple[tuple[int, int], ...] = (), ogre_cell: tuple[int, int] | None = None,
    companion: bool = False,
):
    engine, instance = monk_instance(RUNTIME, deepcopy(sheet), uid="gm")
    if companion:
        mira = _companion(
            "mira", "Mira", hp=400, slots={1: 3}, prepared=["spell:grease"],
        )
        mira["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
        _seed_companion(instance, mira)

    board = deepcopy(BOARD)
    if bog:
        board["terrain"] = {"difficult": [list(cell) for cell in bog]}
    enemies = [goblin(position=5)]
    positions = {
        PLAYER: {"x": player_cell[0], "y": player_cell[1]},
        MIRA: {"x": 1, "y": 10},
        GOBLIN: {"x": 10, "y": 10},
    }
    if ogre_cell is not None:
        enemies.append(_ogre())
        positions[OGRE] = {
            "x": ogre_cell[0], "y": ogre_cell[1],
            "footprint": {"w": 2, "h": 2},
        }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-bog", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemies,
        "player_positions": {"gm": 0}, "board": board,
        "spatial_positions": positions,
    }, SequenceRng([20, 1, 15]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance, resolved["event_batch"]


def _grease(engine, instance, *, origin: dict = GREASE_ORIGIN) -> None:
    _set_turn(engine, instance, MIRA)
    version = int(ruleset_runtime.state(instance)["version"])
    cast = engine.resolve_intent(instance, {
        "intent_id": f"grease-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": "gm", "actor_id": MIRA,
        "spell_ref": "spell:grease", "slot_level": 1,
        "target_ids": [GOBLIN], "area_origin": dict(origin),
    }, SequenceRng([1] * 40))
    assert cast["ok"] is True, cast
    assert engine.apply_batch(instance, cast["event_batch"])["applied"] is True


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


# --- the price of a marked path --------------------------------------------


def test_a_marked_cell_costs_an_extra_foot_per_foot(sheet) -> None:
    """(3,4) → (7,4)：20 尺路里跨过 2 格地图标出的泥地，付 30 尺。

    这是整片的验收：从 combat.start 起步，价格落在移动事件上。
    """

    engine, instance, _batch = _start(sheet, bog=((4, 4), (5, 4)))
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (7, 4))

    assert _charged(batch) == 30, "20 尺路 + 2 格 × 5 尺"
    assert _combat_state(instance)["economy"]["movement"] == 0


def test_flat_cells_on_a_marked_map_still_cost_the_distance(sheet) -> None:
    """同一张标了泥地的图，走干净的一段仍是 25 尺。"""

    engine, instance, _batch = _start(sheet, bog=((4, 4), (5, 4)))
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (3, 9))

    assert _charged(batch) == 25
    assert _combat_state(instance)["economy"]["movement"] == 5


def test_a_map_with_no_terrain_block_charges_nothing(sheet) -> None:
    """没有 terrain 键的板（旧存档）与平地完全一致。"""

    engine, instance, _batch = _start(sheet)
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (7, 4))

    assert _charged(batch) == 20
    assert "terrain" not in _combat_state(instance)["board"]


def test_a_spell_and_the_map_charge_one_cell_once(sheet) -> None:
    """grease 与地图标的是同样两格：仍付 30，不是 40。"""

    engine, instance, _batch = _start(sheet, bog=((4, 4), (5, 4)), companion=True)
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (7, 4))

    assert _charged(batch) == 30, "两个来源都说是泥地，但只收一次"


def test_a_large_body_pays_for_the_bog_beside_its_anchor(sheet) -> None:
    """ogre 锚点 (5,5) 是干的，身体压到 (6,6)：往 (5,6) 走一格付 10 尺。

    锚点是画 token 的地方，不是身体所在的地方。只按锚点判定会给出 5 尺。
    """

    engine, instance, _batch = _start(sheet, bog=((6, 6),), ogre_cell=(5, 5))
    _set_turn(engine, instance, OGRE)

    batch = _walk_ok(engine, instance, OGRE, (5, 6))

    assert _charged(batch) == 10, "5 尺一格 + 身体压到的那格泥地"


def test_marked_cells_survive_the_event_stream(sheet) -> None:
    """replay 从事件重建 board，不从场景读，所以标记必须跟着事件走。

    走的是真的重放路径：另起一个 instance，只喂 combat.start 的 batch。
    """

    engine, instance, batch = _start(sheet, bog=((4, 4), (5, 4)))
    live = _combat_state(instance)
    assert board_difficult_cells(live["board"]) == frozenset({(4, 4), (5, 4)})

    replay_engine, replay_instance = monk_instance(
        RUNTIME, deepcopy(sheet), uid="gm",
    )
    assert replay_engine.apply_batch(
        replay_instance, deepcopy(batch),
    )["applied"] is True
    replayed = _combat_state(replay_instance)

    assert replayed["board"] == live["board"]
    assert board_difficult_cells(replayed["board"]) == frozenset({(4, 4), (5, 4)})


# --- board -> cells --------------------------------------------------------


def test_board_terrain_ignores_a_board_without_the_layer() -> None:
    assert board_difficult_cells({}) == frozenset()
    assert board_difficult_cells({"id": "s", "width": 5, "height": 5}) == frozenset()
    assert board_difficult_cells({"terrain": "forest"}) == frozenset()


def test_board_terrain_drops_a_cell_that_is_not_a_pair() -> None:
    """形状由 normalize_board 定；这里只是不让畸形条目炸掉整次移动。"""

    board = {"terrain": {"difficult": [[1, 2], [3], "x", [4, 5], [True, 6]]}}
    assert board_difficult_cells(board) == frozenset({(1, 2), (4, 5)})


def test_footprint_grows_right_and_down_from_the_anchor() -> None:
    assert list(footprint_cells((2, 3), {"w": 2, "h": 2})) == [
        (2, 3), (2, 4), (3, 3), (3, 4),
    ]
    assert list(footprint_cells((2, 3), None)) == [(2, 3)]


def test_a_mark_under_the_body_is_enough() -> None:
    board = {"terrain": {"difficult": [[3, 3]]}}

    assert board_cell_is_difficult(board, (2, 2), {"w": 2, "h": 2}) is True
    assert board_cell_is_difficult(board, (2, 2), {"w": 1, "h": 1}) is False


# --- the board contract ----------------------------------------------------


def test_normalize_board_keeps_marked_cells() -> None:
    board = spatial.normalize_board({
        **BOARD, "terrain": {"difficult": [[4, 4], [5, 4]]},
    })

    assert board["terrain"] == {"difficult": [[4, 4], [5, 4]]}


def test_normalize_board_omits_terrain_when_there_is_none() -> None:
    """没有 terrain 的板不该长出一个空的 terrain：那是另一种说法。"""

    assert "terrain" not in spatial.normalize_board(dict(BOARD))
    assert "terrain" not in spatial.normalize_board({**BOARD, "terrain": {"difficult": []}})


def test_a_malformed_marked_cell_is_refused() -> None:
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.normalize_board({**BOARD, "terrain": {"difficult": [[1]]}})

    assert "board.terrain.difficult[0]" in str(caught.value)


def test_a_negative_marked_cell_is_refused() -> None:
    with pytest.raises(spatial.SpatialError):
        spatial.normalize_board({**BOARD, "terrain": {"difficult": [[-1, 0]]}})


# --- scene flags -> board --------------------------------------------------


def _scene_payload(flags: dict | None = None) -> dict:
    def _actor(kind: str, actor_id: str) -> dict:
        return {
            "source_kind": "diceframe", "source_id": "test",
            "kind": kind, "id": actor_id, "digest": "",
        }

    document = {
        "schema_version": 1,
        "kind": "scene",
        "canonical_id": "scene:fen",
        "display_name": "Fen",
        "ownership": {"default": 0, "gm": 3},
        "dimensions": {"width": 1200, "height": 900},
        "grid": {"type": "square", "size": 100, "distance": 5.0, "units": "ft"},
        "placeables": {
            "tokens": {
                "token_hero": {
                    "schema_version": 1, "kind": "token", "canonical_id": "token_hero",
                    "actor_ref": _actor("player", "gm"),
                    "position": {"x": 100.0, "y": 100.0},
                    "size": {"width": 1.0, "height": 1.0},
                },
            },
        },
    }
    if flags is not None:
        document["flags"] = flags
    return document


def _scene_board(flags: dict | None = None) -> dict:
    engine, instance = monk_instance(
        RUNTIME, RUNTIME.finalize_character(None, monk_draft(RUNTIME)), uid="gm",
    )
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_create", "scene": _scene_payload(flags)},
        expected_revision=0,
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_set_active", "scene_id": "scene:fen"},
        expected_revision=1,
    )
    board, _positions = ruleset_gameplay._scene_grid_start(instance, RUNTIME)
    return board


def test_a_scene_flag_block_becomes_board_terrain() -> None:
    board = _scene_board({
        "dnd2024": {"board_terrain": {"difficult": [[2, 3], [2, 4]]}},
    })

    assert board["terrain"] == {"difficult": [[2, 3], [2, 4]]}


def test_a_scene_without_the_flag_block_keeps_the_old_board() -> None:
    assert "terrain" not in _scene_board()
    assert "terrain" not in _scene_board({"dnd2024": {}})
