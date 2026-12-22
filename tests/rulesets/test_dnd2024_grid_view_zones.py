"""S0-GEO15 V3 projection: the grid view answers visibility and zone cells.

The V3 combat board only draws; it must not derive visibility or zone
coverage itself (master spec I-5).  ``grid_view.tactical_view`` therefore
projects two server answers into the gameplay view:

* ``board.visible_cells`` -- the party's union of ``vision.visible_cells`` as
  ``"x,y"`` keys, so a wall-shaped zone or heavy obscurement changes what the
  player sees without the client re-running geometry;
* ``combat.zones`` -- one display row per grid zone with its covered cells and,
  for a wall, the centre line and its three channel flags.

The cases pin the things a plausible shortcut gets wrong: the visibility list
is the union across party observers (not just the first one), an empty
observer list leaves the key out instead of claiming total darkness, wall
channels are carried verbatim (a sight-only wall hides cells without blocking
light), heavy obscurement hides its cells while light obscurement does not,
and one-dimensional zones never leak into the grid list.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.combat.grid_view import grid_zones, tactical_view
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import monk_draft

from test_dnd2024_grid_combat import _start
from test_dnd2024_zone_cells import (
    PLAYER,
    _at,
    _combat,
    _heavy_zone,
    _wall_zone,
)

RUNTIME = Dnd2024Runtime()
RANGER = "player:ranger"


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _observer(actor_id: str = PLAYER, **senses: int) -> dict:
    return {"actor_id": actor_id, "senses": dict(senses)}


# ---- A. the projected board: visible_cells --------------------------------


def test_an_open_board_projects_every_cell_for_the_party() -> None:
    combat = _combat(
        width=6, height=4, ambient="bright",
        positions={PLAYER: _at(0, 1)},
    )
    view = tactical_view(combat, [_observer()])

    visible = view["board"]["visible_cells"]
    assert len(visible) == 6 * 4
    assert all(isinstance(key, str) and "," in key for key in visible)
    assert visible == sorted(visible, key=lambda k: tuple(map(int, k.split(","))))
    assert "zones" not in view, "no zones means no empty zone list"


def test_no_observer_leaves_visible_cells_out() -> None:
    combat = _combat(width=6, height=4, positions={PLAYER: _at(0, 1)})
    view = tactical_view(combat)
    assert "visible_cells" not in view["board"]


def test_an_empty_board_shape_returns_the_view_untouched() -> None:
    projected = tactical_view({"board": None}, [_observer()])
    assert projected == {"board": None, "spatial_position": {}}
    assert grid_zones({"zones": {}}, {}) == []


def test_visibility_is_the_union_of_party_observers() -> None:
    wall = _wall_zone("zone-wall", x=3.0, sight=True)
    combat = _combat(
        ambient="bright", zones={"zone-wall": wall},
        positions={PLAYER: _at(0, 4), RANGER: _at(5, 4)},
    )
    both = tactical_view(combat, [_observer(), _observer(RANGER)])
    visible = set(both["board"]["visible_cells"])
    assert "1,4" in visible and "4,4" in visible

    first_only = tactical_view(combat, [_observer()])
    left = set(first_only["board"]["visible_cells"])
    assert "1,4" in left
    assert "4,4" not in left
    assert left < visible


def test_a_wall_zone_hides_the_far_side_and_arrives_with_its_channels() -> None:
    wall = _wall_zone("zone-wall", x=3.0, sight=True)
    combat = _combat(
        ambient="bright", zones={"zone-wall": wall},
        positions={PLAYER: _at(0, 4)},
    )
    before = deepcopy(combat)
    view = tactical_view(combat, [_observer()])
    visible = set(view["board"]["visible_cells"])
    assert "2,4" in visible
    assert "4,4" not in visible
    assert combat == before, "projection must not write back to combat"

    rows = view["zones"]
    assert [row["id"] for row in rows] == ["zone-wall"]
    row = rows[0]
    assert row["shape"] == "wall"
    assert row["level"] == "none"
    assert row["difficult_terrain"] is False
    assert row["magical"] is False
    assert row["darkness"] is False
    assert "3,4" in row["cells"] and "2,4" in row["cells"]
    assert row["wall"] == {
        "x0": pytest.approx(3.0), "y0": pytest.approx(0.0),
        "x1": pytest.approx(3.0), "y1": pytest.approx(9.0),
        "blocks_movement": False,
        "blocks_sight": True,
        "blocks_light": True,
    }


def test_a_sightless_wall_projects_its_channels_without_hiding_cells() -> None:
    wall = _wall_zone("zone-wall", x=3.0, sight=False, light_channel=True)
    combat = _combat(
        ambient="bright", zones={"zone-wall": wall},
        positions={PLAYER: _at(0, 4)},
    )
    view = tactical_view(combat, [_observer()])
    assert "4,4" in set(view["board"]["visible_cells"])

    row = view["zones"][0]
    assert row["wall"]["blocks_sight"] is False
    assert row["wall"]["blocks_light"] is True
    assert row["wall"]["blocks_movement"] is False


def test_heavy_obscurement_hides_its_cells_and_light_obscurement_does_not() -> None:
    heavy = _combat(
        ambient="bright", zones=_heavy_zone((1.5, 1.5)),
        positions={PLAYER: _at(0, 0)},
    )
    heavy_view = tactical_view(heavy, [_observer()])
    assert "1,1" not in set(heavy_view["board"]["visible_cells"])
    row = heavy_view["zones"][0]
    assert row["level"] == "heavily"
    assert row["cells"] == ["1,1"]

    light = _combat(
        ambient="bright", zones=_heavy_zone((1.5, 1.5), level="lightly"),
        positions={PLAYER: _at(0, 0)},
    )
    light_view = tactical_view(light, [_observer()])
    assert "1,1" in set(light_view["board"]["visible_cells"])
    assert light_view["zones"][0]["level"] == "lightly"


def test_zones_are_projected_in_id_order_and_skip_one_dimensional_ones() -> None:
    combat = _combat(
        width=6, height=6, ambient="bright",
        zones={
            "z-b": _heavy_zone((1.5, 1.5))["fog-1"],
            "z-a": _wall_zone("unused", x=3.0),
            "one-d": {
                "shape": "sphere", "size_ft": 20, "origin": 0,
                "level": "heavily", "projection": "theater_1d",
            },
        },
        positions={PLAYER: _at(0, 0)},
    )
    view = tactical_view(combat, [_observer()])
    rows = view["zones"]
    assert [row["id"] for row in rows] == ["z-a", "z-b"]
    assert "wall" in rows[0] and "wall" not in rows[1]


# ---- B. gameplay_view integration ------------------------------------------


def test_the_gameplay_view_projects_visible_cells_into_the_board(sheet) -> None:
    engine, instance, _ = _start(sheet)
    combat = engine.gameplay_view(instance)["combat"]
    board = combat["board"]
    assert "visible_cells" in board
    assert "1,1" in set(board["visible_cells"]), "party sees its own token cell"
    assert "zones" not in combat
    assert all(
        isinstance(actor["zones"], list) for actor in combat["actors"]
    ), "the per-unit zone ring keeps its id-list shape"


def test_the_theater_view_never_grows_the_projection_keys(sheet) -> None:
    engine, instance, _ = _start(sheet, board=False)
    combat = engine.gameplay_view(instance)["combat"]
    assert "board" not in combat
    assert "zones" not in combat
