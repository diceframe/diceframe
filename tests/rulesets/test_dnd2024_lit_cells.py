"""S0-GEO10: a lamp on the board lights cells, and a wall can stop it.

GEO9 put ``board.lights`` and the ``light`` wall channel on the board and
deliberately lit nothing; this slice is the first reader of those radii.  It
answers one observer-free question -- "which cells does this board light, and
how brightly" -- and returns a pure mapping.  It does not fold the answer into
obscurement (GEO12 owns that exit), does not decide what a creature can see
(GEO11), and writes nothing back to ``combat`` (invariant I-4).

Every rule asserted here is a decision; the docstring of ``lit_cells`` is the
contract they pin: cell centres in the walls' cell space, the board's own
distance metric, inclusive radii, the ``light`` channel with door overlay,
and a lamp standing on a wall segment not being blinded by the wall it hangs
on.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from src.engine.modules import tactical_scene
from src.rulesets.dnd2024.combat import light, spatial
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_gameplay

from dnd2024_monk_common import monk_draft
from test_dnd2024_grid_combat import _instance

RUNTIME = Dnd2024Runtime()


def _board_light(
    canonical_id: str = "light:torch", *, x: float = 3.5, y: float = 4.5,
    bright: float = 10.0, dim: float = 20.0, angle: float = 360.0,
    blocked_by_walls: bool = True,
) -> dict[str, Any]:
    return {
        "id": canonical_id, "x": x, "y": y,
        "bright_radius": bright, "dim_radius": dim, "angle": angle,
        "provides_vision": False, "blocked_by_walls": blocked_by_walls,
    }


def _wall(
    wall_id: str = "w", *, x0: float = 3.0, y0: float = 0.0,
    x1: float = 3.0, y1: float = 9.0, **flags: Any,
) -> dict[str, Any]:
    return {"id": wall_id, "x0": x0, "y0": y0, "x1": x1, "y1": y1, **flags}


def _combat(
    *, width: int = 12, height: int = 9, cell_size: int = 5,
    walls: tuple = (), lights: tuple = (),
    doors: dict[str, str] | None = None,
) -> dict[str, Any]:
    board = spatial.normalize_board({
        "id": "scene:lit", "width": width, "height": height,
        "cell_size": cell_size, "walls": list(walls), "lights": list(lights),
    })
    combat: dict[str, Any] = {"position_mode": "grid", "board": board}
    if doors is not None:
        combat["doors"] = doors
    return combat


# ---- tiers, radii and centres --------------------------------------------


def test_a_torch_lights_cells_in_two_tiers() -> None:
    cells = light.lit_cells(_combat(lights=(_board_light(),)))

    # A 10-ft bright / 20-ft dim lamp centred in cell (3, 4).
    assert cells[(3, 4)] == "bright"
    assert cells[(5, 4)] == "bright"  # centre exactly 10 ft away: inclusive
    assert cells[(6, 4)] == "dim"  # 15 ft
    assert cells[(7, 4)] == "dim"  # centre exactly 20 ft away: inclusive
    assert (8, 4) not in cells  # 25 ft
    # Diagonal is one cell (Chebyshev, the board's own metric): (5, 6) is
    # 2 cells / 10 ft away and bright, not 14.1 ft away and dim.
    assert cells[(5, 6)] == "bright"
    assert cells[(7, 8)] == "dim"  # 4 cells / 20 ft, not 28.3 ft
    assert set(cells.values()) <= {"bright", "dim"}
    assert all(0 <= x < 12 and 0 <= y < 9 for x, y in cells)


def test_radii_are_feet_on_the_board_cell_size() -> None:
    """A 10-ft cell makes 20 ft two cells, not four."""

    cells = light.lit_cells(_combat(
        width=8, height=8, cell_size=10,
        lights=(_board_light(x=4.5, y=4.5, bright=20.0, dim=30.0),),
    ))

    assert cells[(6, 4)] == "bright"  # 2 cells = 20 ft
    assert cells[(7, 4)] == "dim"  # 3 cells = 30 ft
    assert (0, 4) not in cells  # 4 cells = 40 ft


def test_a_lamp_keeps_its_half_cell_boundary() -> None:
    """A lamp at x = 3.0 cell units sits on the boundary, not in cell 3."""

    cells = light.lit_cells(_combat(
        lights=(_board_light(x=3.0, y=4.5, bright=10.0, dim=15.0),),
    ))

    assert [cells[(cx, 4)] for cx in (1, 2, 3, 4)] == ["bright"] * 4
    assert cells[(0, 4)] == "dim"  # 2.5 cells = 12.5 ft
    assert cells[(5, 4)] == "dim"
    assert (6, 4) not in cells


def test_the_board_bounds_clip_the_answer() -> None:
    cells = light.lit_cells(_combat(
        width=4, height=4,
        lights=(_board_light(x=0.5, y=0.5, bright=20.0, dim=20.0),),
    ))

    assert all(0 <= x < 4 and 0 <= y < 4 for x, y in cells)
    assert cells[(0, 0)] == "bright"
    assert cells[(3, 3)] == "bright"  # 3 cells = 15 ft


# ---- walls, doors and the light channel -----------------------------------


def test_a_wall_stops_light_one_cell_behind_it() -> None:
    wall = _wall(x0=3.0, y0=0.0, x1=3.0, y1=9.0)
    cells = light.lit_cells(_combat(
        walls=(wall,),
        lights=(_board_light(x=1.5, y=4.5, bright=40.0, dim=40.0),),
    ))

    assert cells[(1, 4)] == "bright"
    assert cells[(2, 4)] == "bright"  # near side of the wall
    assert cells[(0, 8)] == "bright"  # the ray never crosses x = 3
    assert (3, 4) not in cells  # 5 ft behind the wall
    assert (5, 4) not in cells
    assert (3, 0) not in cells


def test_a_wall_blocks_only_the_rays_that_cross_it() -> None:
    wall = _wall(x0=3.0, y0=0.0, x1=3.0, y1=2.0)
    cells = light.lit_cells(_combat(
        walls=(wall,),
        lights=(_board_light(x=1.5, y=4.5, bright=40.0, dim=40.0),),
    ))

    assert cells[(3, 4)] == "bright"  # crossing at y = 4.5 misses the wall
    assert (3, 0) not in cells  # crossing at y = 1.5 hits it


def test_the_light_channel_is_read_not_sight_or_move() -> None:
    stone = _wall(blocks_light=True, blocks_sight=False, blocks_movement=False)
    curtain = _wall(blocks_light=False, blocks_sight=True, blocks_movement=True)

    blocked = light.lit_cells(_combat(
        walls=(stone,),
        lights=(_board_light(x=1.5, y=4.5, bright=20.0, dim=20.0),),
    ))
    passing = light.lit_cells(_combat(
        walls=(curtain,),
        lights=(_board_light(x=1.5, y=4.5, bright=20.0, dim=20.0),),
    ))

    assert (3, 4) not in blocked
    assert passing[(3, 4)] == "bright"


def test_an_open_door_lets_light_through() -> None:
    open_door = _wall("w-door", door=True, door_state="open", blocks_light=True)
    closed_door = _wall("w-door", door=True, door_state="closed", blocks_light=True)
    lamp = _board_light(x=1.5, y=4.5, bright=20.0, dim=20.0)

    assert light.lit_cells(_combat(
        walls=(open_door,), lights=(lamp,),
    ))[(3, 4)] == "bright"
    assert (3, 4) not in light.lit_cells(_combat(
        walls=(closed_door,), lights=(lamp,),
    ))


def test_the_combat_door_overlay_wins_over_the_frozen_board() -> None:
    """A door opened mid-fight is in ``combat['doors']``, not the board."""

    closed_door = _wall("w-door", door=True, door_state="closed", blocks_light=True)
    open_door = _wall("w-door", door=True, door_state="open", blocks_light=True)
    lamp = _board_light(x=1.5, y=4.5, bright=20.0, dim=20.0)

    assert light.lit_cells(_combat(
        walls=(closed_door,), lights=(lamp,), doors={"w-door": "open"},
    ))[(3, 4)] == "bright"
    assert (3, 4) not in light.lit_cells(_combat(
        walls=(open_door,), lights=(lamp,), doors={"w-door": "closed"},
    ))


def test_a_light_that_ignores_walls_shines_through_them() -> None:
    wall = _wall(x0=3.0, y0=0.0, x1=3.0, y1=9.0)
    cells = light.lit_cells(_combat(
        walls=(wall,),
        lights=(_board_light(x=1.5, y=4.5, bright=20.0, dim=20.0, blocked_by_walls=False),),
    ))

    assert cells[(3, 4)] == "bright"


def test_a_lamp_on_a_wall_line_lights_both_sides_of_that_wall() -> None:
    """A sconce drawn on the wall line hangs on that wall, not behind it.

    The walls it hangs on are the only ones ignored; the next wall still stops
    the glow.
    """

    wall = _wall("w-mounted", x0=3.0, y0=0.0, x1=3.0, y1=9.0)
    cells = light.lit_cells(_combat(
        walls=(wall,),
        lights=(_board_light(x=3.0, y=4.5, bright=10.0, dim=10.0),),
    ))

    assert [cells[(cx, 4)] for cx in (1, 2, 3, 4)] == ["bright"] * 4
    assert (0, 4) not in cells
    assert (5, 4) not in cells

    both = light.lit_cells(_combat(
        walls=(wall, _wall("w-far", x0=5.0, y0=0.0, x1=5.0, y1=9.0)),
        lights=(_board_light(x=3.0, y=4.5, bright=20.0, dim=20.0),),
    ))
    assert all(both.get((cx, 4)) == "bright" for cx in (1, 2, 3, 4))
    assert (5, 4) not in both  # the far wall still blocks


# ---- unions, purity, and the deliberate approximations --------------------


def test_two_lamps_union_and_the_brighter_tier_wins() -> None:
    cells = light.lit_cells(_combat(lights=(
        _board_light("light:left", x=1.5, y=1.5, bright=10.0, dim=20.0),
        _board_light("light:right", x=6.5, y=1.5, bright=10.0, dim=20.0),
    )))

    assert cells[(4, 1)] == "bright"  # dim under the left lamp, bright under the right
    assert cells[(0, 5)] == "dim"  # only the left lamp reaches it
    assert (10, 8) not in cells  # neither lamp reaches it


def test_no_lights_is_an_empty_answer() -> None:
    assert light.lit_cells(_combat()) == {}
    assert light.lit_cells({}) == {}
    assert light.lit_cells({"position_mode": "grid"}) == {}


def test_lit_cells_is_pure_and_repeatable() -> None:
    combat = _combat(lights=(_board_light(),))
    before = deepcopy(combat)

    first = light.lit_cells(combat)
    second = light.lit_cells(combat)

    assert first == second
    assert combat == before
    assert "lit_cells" not in combat


@pytest.mark.parametrize("angle", [90.0, 0.0])
def test_a_targeted_light_is_a_full_circle_until_headings_land(angle: float) -> None:
    """The board carries an aperture but no heading; GEO10 states the gap.

    A cone would not reach the cell behind the lamp.  Treating it as a full
    circle over-lights, but guessing a direction would be worse, and the
    approximation is pinned here so carrying the scene's ``rotation`` later
    has a test to flip.
    """

    cells = light.lit_cells(_combat(lights=(
        _board_light(x=3.5, y=4.5, bright=10.0, dim=10.0, angle=angle),
    )))

    assert cells[(1, 4)] == "bright"
    assert cells[(5, 4)] == "bright"


# ---- the scene route: pixel projection and cell space agree ---------------


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _scene_document(
    walls: tuple[dict[str, Any], ...] = (),
    lights: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "scene", "canonical_id": "scene:lit",
        "display_name": "Lit", "ownership": {"default": 0, "gm": 3},
        "dimensions": {"width": 1200, "height": 900},
        "grid": {"type": "square", "size": 100, "distance": 5.0, "units": "ft"},
        "placeables": {
            "tokens": {},
            "walls": {wall["canonical_id"]: wall for wall in walls},
            "lights": {lamp["canonical_id"]: lamp for lamp in lights},
        },
    }


def _scene_light(canonical_id: str, *, x: float, y: float) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "light", "canonical_id": canonical_id,
        "position": {"x": x, "y": y}, "radius": {"bright": 10.0, "dim": 20.0},
        "angle": 360.0, "hidden": False,
        "provides_vision": False, "blocked_by_walls": True,
    }


def _scene_wall(canonical_id: str, *, x: float) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "wall", "canonical_id": canonical_id,
        "endpoints": {"x0": x, "y0": 0.0, "x1": x, "y1": 900.0},
        "direction": 0, "door": 0, "door_state": 0,
        "restrictions": {"move": 20, "sight": 20, "sound": 0, "light": 20},
        "external_ids": {}, "flags": {}, "extensions": {}, "provenance": {},
    }


def test_a_scene_lamp_lights_the_right_cells_on_its_board(sheet: dict) -> None:
    """Drives the real route: scene pixels -> board cells -> ``lit_cells``.

    The lamp is at (450, 450) px on 100 px cells: the centre of cell (4, 4).
    The wall at x = 500 px is the boundary between cells 4 and 5.  If either
    side used a different cell-centre convention, the 10-ft bright boundary or
    the wall test would land one cell off.
    """

    _engine, instance = _instance(sheet)
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_create", "scene": _scene_document(
            walls=(_scene_wall("wall.mid", x=500.0),),
            lights=(_scene_light("light.torch", x=450.0, y=450.0),),
        )},
        expected_revision=0,
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_set_active", "scene_id": "scene:lit"},
        expected_revision=1,
    )
    raw, _positions = ruleset_gameplay._scene_grid_start(instance, RUNTIME)
    board = spatial.normalize_board(raw)
    cells = light.lit_cells({"position_mode": "grid", "board": board})

    assert cells[(4, 4)] == "bright"
    assert cells[(2, 4)] == "bright"  # 2 cells left, exactly 10 ft
    assert cells[(1, 4)] == "dim"  # 3 cells = 15 ft
    assert cells[(0, 4)] == "dim"  # 4 cells = 20 ft
    assert (5, 4) not in cells  # behind the wall at x = 500 px
    assert (6, 4) not in cells
    assert (8, 4) not in cells
