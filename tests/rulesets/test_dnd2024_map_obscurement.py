"""S0-TERRAIN3: the map's own obscurement, and the cell that carries it.

A fog bank drawn on a wilderness map is a mark, exactly like bog: the
cartographer said these cells cannot be seen into, and it stays true until the
GM edits the scene.  Until this slice obscurement came from two sources that
are both *things someone did* -- a GM declaration and a spell's zone -- so a map
that hid anything was decoration.

What this pins, and why each one needs pinning:

* a body standing in a heavily obscured cell is heavily obscured, and the row
  says the map is where it came from;
* the map cannot *lower* what was declared.  A GM who says "you are heavily
  obscured" and a map that marks lightly must still answer heavily, because the
  table asked about the creature, not about the ground;
* a larger body is obscured by any cell it covers, not only by its anchor --
  the anchor is where the token is drawn, not where the body is;
* a board with no obscurement answers ``none`` and never raises.  Every board
  written before this layer, and every theater board, takes this path;
* an actor with no seat on the board is not an error.  ``query_obscurement_row``
  is asked about creatures the map has never heard of, including during the
  window between combat.start and the first placement;
* the board refuses a level outside the two the rules define.  Ignoring it
  would turn "heavily obscured" into clear air, which is the one direction a
  player cannot see from the table.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.combat.board_terrain import (
    board_cell_obscurement,
    board_obscured_cells,
)
from src.rulesets.dnd2024.combat.environment import query_obscurement_row
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, monk_draft, monk_instance

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
GOBLIN = "enemy:goblin-1"
EMPTY = "enemy:nobody"

BOARD = {
    "id": "scene:fog", "width": 20, "height": 20, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _start(
    sheet: dict, *, player_cell: tuple[int, int] = (3, 4),
    fog: dict[str, tuple[tuple[int, int], ...]] | None = None,
):
    """A grid combat whose board carries the map's obscurement."""

    engine, instance = monk_instance(RUNTIME, deepcopy(sheet), uid="gm")
    board = deepcopy(BOARD)
    if fog:
        board["terrain"] = {
            "obscured": {
                level: [list(cell) for cell in cells] for level, cells in fog.items()
            },
        }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-fog", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=5)],
        "player_positions": {"gm": 0}, "board": board,
        "spatial_positions": {
            PLAYER: {"x": player_cell[0], "y": player_cell[1]},
            GOBLIN: {"x": 10, "y": 10},
        },
    }, SequenceRng([20, 1, 15]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _declare(engine, instance, level: str, *, target: str = PLAYER) -> None:
    version = int(ruleset_runtime.state(instance)["version"])
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"obscure-{level}-{version}", "type": "combat.set_obscurement",
        "expected_version": version, "submitted_by": "gm",
        "target_id": target, "level": level,
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


# ---------------------------------------------------------------------------
# 1-2: the board block itself
# ---------------------------------------------------------------------------


def test_the_board_keeps_the_two_levels_and_drops_an_empty_one() -> None:
    board = spatial.normalize_board({
        **BOARD,
        "terrain": {
            "obscured": {"heavily": [[2, 2], [3, 2]], "lightly": []},
        },
    })

    assert board["terrain"] == {"obscured": {"heavily": [[2, 2], [3, 2]]}}


def test_the_board_refuses_a_level_the_rules_do_not_define() -> None:
    with pytest.raises(spatial.SpatialError) as caught:
        spatial.normalize_board({
            **BOARD, "terrain": {"obscured": {"dimly": [[1, 1]]}},
        })

    assert caught.value.code == "INVALID_BOARD"
    assert "dimly" in str(caught.value)


def test_obscurement_and_difficult_ground_live_in_one_block_without_merging() -> None:
    board = spatial.normalize_board({
        **BOARD,
        "terrain": {"difficult": [[1, 1]], "obscured": {"lightly": [[2, 2]]}},
    })

    assert board["terrain"]["difficult"] == [[1, 1]]
    assert board["terrain"]["obscured"] == {"lightly": [[2, 2]]}
    assert board_obscured_cells(board, "heavily") == frozenset()


# ---------------------------------------------------------------------------
# 3-4: the per-cell question, footprint included
# ---------------------------------------------------------------------------


def test_any_cell_under_a_large_body_decides_its_obscurement() -> None:
    board = spatial.normalize_board({
        **BOARD, "terrain": {"obscured": {"heavily": [[5, 5]]}},
    })

    # The anchor cell (4, 4) is clear; the body reaches (5, 5).
    assert board_cell_obscurement(board, (4, 4), {"w": 2, "h": 2}) == "heavily"
    assert board_cell_obscurement(board, (2, 4), {"w": 2, "h": 2}) == "none"


def test_a_board_that_marks_nothing_answers_none() -> None:
    assert board_cell_obscurement(spatial.normalize_board(BOARD), (3, 4)) == "none"
    assert board_cell_obscurement({}, (3, 4)) == "none"


# ---------------------------------------------------------------------------
# 5-6: the query a consumer reads
# ---------------------------------------------------------------------------


def test_a_creature_standing_in_fog_reads_the_map_as_its_source(sheet) -> None:
    _, instance = _start(sheet, player_cell=(3, 4), fog={"heavily": ((3, 4),)})

    row = query_obscurement_row(_combat(instance), PLAYER)

    assert row["level"] == "heavily"
    assert row["sources"] == ["board"]
    assert row["blocks_sight"] is True


def test_the_map_cannot_lower_what_the_table_declared(sheet) -> None:
    engine, instance = _start(
        sheet, player_cell=(3, 4), fog={"lightly": ((3, 4),)},
    )
    _declare(engine, instance, "heavily")

    row = query_obscurement_row(_combat(instance), PLAYER)

    assert row["level"] == "heavily"
    assert sorted(row["sources"]) == ["board", "gm"]


def test_a_board_without_the_layer_leaves_obscurement_alone(sheet) -> None:
    _, instance = _start(sheet, player_cell=(3, 4))

    assert query_obscurement_row(_combat(instance), PLAYER)["level"] == "none"


def test_an_actor_with_no_seat_on_the_board_is_not_an_error(sheet) -> None:
    _, instance = _start(sheet, player_cell=(3, 4), fog={"heavily": ((3, 4),)})

    assert query_obscurement_row(_combat(instance), EMPTY)["level"] == "none"
