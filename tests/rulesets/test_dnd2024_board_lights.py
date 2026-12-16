"""S0-GEO9: a light standing on the map becomes a fact on the board.

The scene has carried a complete light model since ADR-0016 gave it the
authority (``tactical_scene/contract.py``: position, ``radius.{bright,dim}``,
``angle``, ``provides_vision``, ``blocked_by_walls``), and nothing ever read it:
``grep '"lights"' src/rulesets src/webui`` was empty, so a torch a GM lit was
invisible to the rules.

Why the board and not the combat state: ``combat.start`` freezes the scene into
the board, and reducing a save replays that board with no scene to read.  A
light kept anywhere else would either be unreadable after a reload or a second
source of truth next to the scene.

What this slice deliberately did not do: read a light into a judgement.  The
cells (GEO10), visibility (GEO11) and the single obscurement exit (GEO12) came
later; the bottom of this file now pins that the exit really reads a lamp.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime, tactical_scene
from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_gameplay

from dnd2024_monk_common import SequenceRng, goblin, monk_draft
from test_dnd2024_entity_wall import _wall as _scene_wall
from test_dnd2024_grid_combat import ENEMY, PLAYER, _instance

RUNTIME = Dnd2024Runtime()


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


# ---- the scene route ------------------------------------------------------


def _light(
    canonical_id: str, *, x: float = 300.0, y: float = 450.0,
    bright: float = 20.0, dim: float = 40.0, angle: float = 360.0,
    hidden: bool = False, provides_vision: bool = False,
    blocked_by_walls: bool = True,
) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "light", "canonical_id": canonical_id,
        "position": {"x": x, "y": y},
        "radius": {"bright": bright, "dim": dim},
        "angle": angle, "hidden": hidden,
        "provides_vision": provides_vision, "blocked_by_walls": blocked_by_walls,
    }


def _wall(canonical_id: str, *, light: int = 0, door: int = 0, door_state: int = 0):
    """A wall that blocks walking and seeing, and blocks light as told."""

    wall = _scene_wall(canonical_id, move=20, sight=20, door=door, door_state=door_state)
    wall["restrictions"]["light"] = light
    return wall


def _scene(*, walls: tuple = (), lights: tuple = ()) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "scene", "canonical_id": "scene:lights",
        "display_name": "Lights", "ownership": {"default": 0, "gm": 3},
        "dimensions": {"width": 1200, "height": 900},
        "grid": {"type": "square", "size": 100, "distance": 5.0, "units": "ft"},
        "placeables": {
            "tokens": {},
            "walls": {wall["canonical_id"]: wall for wall in walls},
            "lights": {light["canonical_id"]: light for light in lights},
        },
    }


def _board_light(canonical_id: str = "light:torch", **overrides: Any) -> dict[str, Any]:
    """One light in the shape the board holds (cells and feet)."""

    light: dict[str, Any] = {
        "id": canonical_id, "x": 3.0, "y": 4.5,
        "bright_radius": 20.0, "dim_radius": 40.0, "angle": 360.0,
        "provides_vision": False, "blocked_by_walls": True,
    }
    light.update(overrides)
    return light


def _board(sheet: dict, *, walls: tuple = (), lights: tuple = ()) -> dict[str, Any]:
    """The board exactly as the combat engine would see it."""

    _engine, instance = _instance(sheet)
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_create", "scene": _scene(walls=walls, lights=lights)},
        expected_revision=0,
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_set_active", "scene_id": "scene:lights"},
        expected_revision=1,
    )
    raw, _positions = ruleset_gameplay._scene_grid_start(instance, RUNTIME)
    return spatial.normalize_board(raw)


def _bare(lights: Any) -> dict[str, Any]:
    return spatial.normalize_board({
        "id": "scene:bare", "width": 10, "height": 10, "cell_size": 5,
        "walls": [], "lights": lights,
    })


# ---- what reaches the board ----------------------------------------------


def test_a_torch_reaches_the_board_with_its_own_radii(sheet) -> None:
    """Feet stay feet: a 20/40 torch is not 4/8 cells.

    Radii are the projection layer's own vocabulary (line spec §3.2), so this
    slice must not convert them -- the board's ``cell_size`` says how many feet
    a cell is, and anything measuring light reads it from there.
    """

    board = _board(sheet, lights=(
        _light("light:torch", bright=20.0, dim=40.0),
        _light("light:daylight", bright=60.0, dim=120.0),
    ))

    assert [light["id"] for light in board["lights"]] == ["light:torch", "light:daylight"]
    assert [light["bright_radius"] for light in board["lights"]] == [20.0, 60.0]
    assert [light["dim_radius"] for light in board["lights"]] == [40.0, 120.0]


def test_a_light_keeps_its_place_on_a_cell_boundary(sheet) -> None:
    """(300, 450) px on 100 px cells is (3, 4.5), not (3, 4).

    Snapping here would shift every distance measured from the lamp by half a
    step, and the lamp that sits on a wall's line is the common case.
    """

    board = _board(sheet, lights=(_light("light:torch", x=300.0, y=450.0),))

    light = board["lights"][0]
    assert light["x"] == 3.0
    assert light["y"] == 4.5


def test_a_hidden_light_does_not_reach_the_board(sheet) -> None:
    """``hidden`` is the GM staging a reveal, not a fact about the room.

    The board freezes at ``combat.start``, so a later reveal could not reach
    this fight anyway; lighting the cells now would reveal it early.
    """

    board = _board(sheet, lights=(
        _light("light:torch"),
        _light("light:staged", hidden=True),
    ))

    assert [light["id"] for light in board["lights"]] == ["light:torch"]


def test_a_lamp_that_lights_nothing_is_not_a_fact(sheet) -> None:
    """Both rings at zero: the scene keeps it, the board does not."""

    board = _board(sheet, lights=(
        _light("light:torch"),
        _light("light:doused", bright=0.0, dim=0.0),
    ))

    assert [light["id"] for light in board["lights"]] == ["light:torch"]


@pytest.mark.parametrize("angle", [0.0, 90.0])
def test_a_direction_is_carried_not_interpreted(sheet, angle: float) -> None:
    """A bullseye lantern is not a circle; the board records the angle.

    Nothing reads it in this slice, and that is the point: dropping it here
    would make the question unanswerable exactly where it matters (GEO10),
    since a replay has no scene left to ask.  ``0`` is a direction, not
    "missing" -- defaulting it to a full circle would light the wrong arc.
    """

    board = _board(sheet, lights=(_light("light:bullseye", angle=angle),))

    assert board["lights"][0]["angle"] == angle


def test_the_carried_flags_survive_the_projection(sheet) -> None:
    board = _board(sheet, lights=(
        _light("light:lantern", provides_vision=True, blocked_by_walls=False),
    ))

    light = board["lights"][0]
    assert light["provides_vision"] is True
    assert light["blocked_by_walls"] is False


# ---- the third wall channel ----------------------------------------------


def test_a_wall_of_stone_stops_light_and_a_curtain_does_not(sheet) -> None:
    """``restrictions.light`` is the third independent answer, not a copy.

    The two walls are asked on separate boards: one board holding both would
    answer "blocked" for the curtain too, because the stone is in the way.
    """

    stone = _board(sheet, walls=(_wall("w-stone", light=20),))
    curtain = _board(sheet, walls=(_wall("w-curtain", light=0),))

    assert stone["walls"][0]["blocks_light"] is True
    assert curtain["walls"][0]["blocks_light"] is False
    assert spatial.wall_blocks(
        stone, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="light",
    )
    assert not spatial.wall_blocks(
        curtain, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="light",
    )


def test_an_open_door_lets_the_light_through(sheet) -> None:
    """FVTT: while a door is open every one of its restrictions is "none"."""

    board = _board(sheet, walls=(_wall("w-door", light=20, door=1, door_state=1),))

    assert board["walls"][0]["door_state"] == "open"
    assert not spatial.wall_blocks(
        board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="light",
    )


def test_a_board_of_bare_coordinates_still_blocks_light(sheet) -> None:
    """Same reading as ``blocks_sight``: four coordinates meant "a wall".

    Before this slice a wall that reached the board stopped light as well, and
    a missing key is exactly such a board.
    """

    board = spatial.normalize_board({
        "id": "scene:bare", "width": 10, "height": 10, "cell_size": 5,
        "walls": [{"x0": 3, "y0": 0, "x1": 3, "y1": 9}],
    })

    assert board["walls"][0]["blocks_light"] is True
    assert board["lights"] == []


def test_a_wall_cannot_be_asked_about_a_channel_it_does_not_have(sheet) -> None:
    board = _board(sheet, walls=(_wall("w-stone", light=20),))

    with pytest.raises(spatial.SpatialError) as raised:
        spatial.wall_blocks(board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="sound")

    assert raised.value.code == "INVALID_CHANNEL"


# ---- replay --------------------------------------------------------------


def test_replaying_a_start_written_before_lights_invents_none() -> None:
    """An old ``combat.started`` has no lights key and never had one.

    Reading "absent" as "the room is unlit" is what makes a reload honest: the
    combat it replays was fought before lights existed, and the engine that
    reduced it knew nothing about them.
    """

    combat: dict[str, Any] = {"initiative": ["player:1"]}
    spatial.apply_started(combat, {
        "board": {
            "id": "scene:old", "width": 10, "height": 10, "cell_size": 5,
            "walls": [{"x0": 3, "y0": 0, "x1": 3, "y1": 9}],
        },
        "spatial_position": {"player:1": {"x": 1, "y": 4}},
    })

    assert combat["board"]["lights"] == []
    assert combat["board"]["walls"][0]["blocks_light"] is True


def test_replaying_a_start_with_lights_keeps_them() -> None:
    """The board is the fact: a reload does not need the scene to still exist."""

    combat: dict[str, Any] = {"initiative": ["player:1"]}
    spatial.apply_started(combat, {
        "board": {
            "id": "scene:new", "width": 10, "height": 10, "cell_size": 5,
            "walls": [],
            "lights": [_board_light()],
        },
        "spatial_position": {"player:1": {"x": 1, "y": 4}},
    })

    light = combat["board"]["lights"][0]
    assert light["id"] == "light:torch"
    assert (light["x"], light["y"]) == (3.0, 4.5)
    assert light["bright_radius"] == 20.0


# ---- the load-time refusals ---------------------------------------------


@pytest.mark.parametrize(("lights", "reason"), [
    ([_board_light(bright_radius=-5.0)], "negative radius"),
    ([{**_board_light(), "bright_radius_ft": 20.0}], "unknown key"),
    ([{**_board_light(), "provides_vision": 1}], "non-boolean flag"),
    ([{**_board_light(), "angle": 400.0}], "impossible angle"),
    ([_board_light(canonical_id="")], "empty id"),
    ({"light:torch": _board_light()}, "not an array"),
    ([_board_light(), _board_light()], "duplicate id"),
])
def test_the_board_refuses_a_light_it_cannot_read(lights: Any, reason: str) -> None:
    with pytest.raises(spatial.SpatialError) as raised:
        _bare(lights)

    assert raised.value.code == "INVALID_BOARD", reason


def test_a_light_without_a_position_is_refused() -> None:
    """A lamp nowhere is not a lamp; guessing a cell would invent a fact."""

    light = _board_light()
    light.pop("x")

    with pytest.raises(spatial.SpatialError) as raised:
        _bare([light])

    assert raised.value.code == "INVALID_BOARD"


# ---- the promise: nothing is judged yet ----------------------------------


def _start(sheet: dict, board: dict[str, Any]):
    engine, instance = _instance(sheet)
    intent = {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [goblin(position=5)],
        "player_positions": {"gm": 0},
        "board": deepcopy(board),
        "spatial_positions": {
            PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 5, "y": 5},
        },
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])
    combat = ruleset_runtime.state(instance)["combat"]
    return engine, combat


def test_a_lit_room_now_reaches_the_obscurement_exit(sheet) -> None:
    """S0-GEO9 only froze the lamp; S0-GEO12 wires it into the one exit.

    A dark room (ambient dark) makes the goblin at (5, 5) heavily obscured.  A
    torch at the corner (0, 0) puts that same cell in its dim ring (27.5 ft:
    past 20, inside 40), lifting the answer to lightly obscured with the lamp
    named as the source.  Nothing is cached on the combat: the row is still
    derived on demand.
    """

    base = {
        "id": "scene:lit", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [], "ambient": "dark",
    }
    dark_engine, dark = _start(sheet, {**base})
    lit_engine, lit = _start(sheet, {**base, "lights": [
        _board_light("light:torch", x=0.0, y=0.0),
    ]})

    assert lit["board"]["lights"][0]["bright_radius"] == 20.0
    dark_row = dark_engine.obscurement_row(dark, ENEMY)
    assert dark_row["level"] == "heavily"
    assert dark_row["sources"] == ["ambient"]
    lit_row = lit_engine.obscurement_row(lit, ENEMY)
    assert lit_row["level"] == "lightly"
    assert lit_row["sources"] == ["light"]
    assert "lit_cells" not in lit


def test_the_board_view_only_gains_the_lights_key(sheet) -> None:
    """No new top-level keys, and no second copy of the light list."""

    base = {
        "id": "scene:lit", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    _engine, dark = _start(sheet, {**base})
    _engine, lit = _start(sheet, {**base, "lights": [
        _board_light("light:torch", x=5.0, y=5.0),
    ]})

    assert list(spatial.view(lit)) == list(spatial.view(dark))
    assert spatial.view(lit)["board"]["lights"] != spatial.view(dark)["board"]["lights"]
