"""S0-GEO7 E1: a wall drawn in a scene reaches the board and blocks.

Three links sat in a row and each one neutralised the next:

* the wall contract bounded FVTT's restriction levels at 0..3, while the real
  enumeration is 0/10/20/30/40 -- a normal wall exported from FVTT carries 20,
  was judged "outside the known range", and was neutralised to 0;
* the scene route dropped every wall whose ``move`` was 0, and the editor drew
  every wall with ``move: 0``, so a wall a GM drew never reached the board;
* ``normalize_board`` kept four coordinates only, so nothing downstream could
  have known what the wall blocked even if it had arrived.

These tests drive the real route (scene document -> ``_scene_grid_start`` ->
``normalize_board`` -> ``wall_blocks``) rather than a hand-written board, which
is what let the first two links stay green in the existing suite.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.engine.modules import ruleset_runtime, tactical_scene
from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_gameplay

from dnd2024_monk_common import monk_draft
from test_dnd2024_grid_combat import _instance

RUNTIME = Dnd2024Runtime()


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _wall(
    canonical_id: str, *, move: int = 0, sight: int = 0,
    door: int = 0, door_state: int = 0,
) -> dict[str, Any]:
    """One typed wall document at x = 3 cells, spanning the board vertically."""

    return {
        "schema_version": 1, "kind": "wall", "canonical_id": canonical_id,
        "endpoints": {"x0": 300.0, "y0": 0.0, "x1": 300.0, "y1": 900.0},
        "direction": 0, "door": door, "door_state": door_state,
        "restrictions": {"move": move, "sight": sight, "sound": 0, "light": 0},
        "external_ids": {}, "flags": {}, "extensions": {}, "provenance": {},
    }


def _scene(walls: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "schema_version": 1, "kind": "scene", "canonical_id": "scene:wall",
        "display_name": "Wall", "ownership": {"default": 0, "gm": 3},
        "dimensions": {"width": 1200, "height": 900},
        "grid": {"type": "square", "size": 100, "distance": 5.0, "units": "ft"},
        "placeables": {
            "tokens": {},
            "walls": {wall["canonical_id"]: wall for wall in walls},
        },
    }


def _board(sheet: dict, walls: list[dict[str, Any]]) -> dict[str, Any]:
    """The board exactly as the combat engine would see it."""

    _engine, instance = _instance(sheet)
    tactical_scene.apply_op(
        instance, {"kind": "tactical_scene_create", "scene": _scene(walls)},
        expected_revision=0,
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_set_active", "scene_id": "scene:wall"},
        expected_revision=1,
    )
    raw, _positions = ruleset_gameplay._scene_grid_start(instance, RUNTIME)
    return spatial.normalize_board(raw)


# ---- the scene route keeps what it was told -------------------------------


def test_every_wall_in_the_scene_reaches_the_board(sheet) -> None:
    """A wall with no restrictions is still a wall the GM placed.

    Dropping it made "I drew a wall" and "there is no wall" the same board --
    and, because the editor drew every wall unblocking, it made the first true
    statement of the whole chain a silent no.
    """

    board = _board(sheet, [
        _wall("w-plain"),
        _wall("w-solid", move=20, sight=20),
        _wall("w-door", move=1, sight=1, door=1, door_state=1),
    ])

    assert [wall["id"] for wall in board["walls"]] == ["w-plain", "w-solid", "w-door"]


def test_a_wall_that_never_blocked_still_does_not_block(sheet) -> None:
    """The old scene keeps its meaning: unblocking data stays unblocking.

    Making every wall block would have been the opposite lie -- it would turn
    every wall every GM has already drawn into an obstacle overnight.
    """

    board = _board(sheet, [_wall("w-plain")])

    wall = board["walls"][0]
    assert wall["blocks_movement"] is False
    assert wall["blocks_sight"] is False


def test_a_normal_exported_wall_blocks(sheet) -> None:
    """FVTT v12 `CONST.WALL_SENSE_TYPES`: 20 is "normal", not "unknown"."""

    board = _board(sheet, [_wall("w-solid", move=20, sight=20)])

    wall = board["walls"][0]
    assert wall["blocks_movement"] is True
    assert wall["blocks_sight"] is True
    assert spatial.wall_blocks(
        board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="move",
    )


def test_the_two_channels_are_read_independently(sheet) -> None:
    """A curtain blocks sight and not movement; the board must carry both."""

    board = _board(sheet, [_wall("w-curtain", sight=20)])

    wall = board["walls"][0]
    assert wall["blocks_movement"] is False
    assert wall["blocks_sight"] is True
    assert not spatial.wall_blocks(
        board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="move",
    )
    assert spatial.wall_blocks(
        board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="sight",
    )


def test_an_open_door_lets_people_through(sheet) -> None:
    """FVTT: while a door is open, every restriction of it is "none"."""

    board = _board(sheet, [_wall("w-door", move=1, sight=1, door=1, door_state=1)])

    wall = board["walls"][0]
    assert wall["door"] is True
    assert wall["door_state"] == "open"
    assert not spatial.wall_blocks(
        board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="move",
    )


@pytest.mark.parametrize("state", [0, 2])
def test_a_closed_or_locked_door_blocks(sheet, state: int) -> None:
    board = _board(
        sheet, [_wall("w-door", move=1, sight=1, door=1, door_state=state)],
    )

    assert spatial.wall_blocks(
        board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="move",
    )


# ---- the board contract ---------------------------------------------------


def _bare_board(walls: list[dict[str, Any]]) -> dict[str, Any]:
    return spatial.normalize_board({
        "id": "scene:bare", "width": 10, "height": 10, "cell_size": 5,
        "walls": walls,
    })


def test_a_board_of_bare_coordinates_blocks_both_channels() -> None:
    """Every pre-existing board names four coordinates and nothing else.

    Those boards were written under the "a wall here blocks" reading, and that
    reading gave one answer for both channels: before this slice ``wall_blocks``
    returned True for any wall it crossed, so stone already stopped sight.
    Answering "does not block" for a missing key would change the rules of every
    board already sitting in a save -- which the next test pins down.
    """

    board = _bare_board([{"x0": 3, "y0": 0, "x1": 3, "y1": 9}])

    assert board["walls"][0]["blocks_movement"] is True
    assert board["walls"][0]["blocks_sight"] is True
    assert spatial.wall_blocks(
        board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="sight",
    )


def test_replaying_an_old_start_keeps_the_wall_in_front_of_the_eye() -> None:
    """``apply_started`` re-normalizes the board on every event reduce.

    An event written before this slice carries four coordinates per wall, so the
    replay is exactly the "key absent" path.  If that path answered "does not
    block sight", reloading a save would put an archer's line straight through
    the stone the fight was written behind -- and nothing would fail.
    """

    combat: dict[str, Any] = {"initiative": ["player:1"]}
    spatial.apply_started(combat, {
        "board": {
            "id": "scene:old", "width": 10, "height": 10, "cell_size": 5,
            "walls": [{"x0": 3, "y0": 0, "x1": 3, "y1": 9}],
        },
        "spatial_position": {"player:1": {"x": 1, "y": 4}},
    })

    wall = combat["board"]["walls"][0]
    assert wall["blocks_sight"] is True
    assert spatial.wall_blocks(
        combat["board"], {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="sight",
    )


def test_the_board_refuses_a_door_state_it_cannot_name() -> None:
    """A door state decides whether the party can walk through; no default."""

    with pytest.raises(spatial.SpatialError) as raised:
        _bare_board([{"x0": 3, "y0": 0, "x1": 3, "y1": 9, "door": True, "door_state": 7}])

    assert raised.value.code == "INVALID_BOARD"


def test_the_board_refuses_a_door_flag_that_is_not_a_boolean() -> None:
    with pytest.raises(spatial.SpatialError) as raised:
        _bare_board([{"x0": 3, "y0": 0, "x1": 3, "y1": 9, "blocks_sight": 1}])

    assert raised.value.code == "INVALID_BOARD"


def test_a_wall_cannot_be_asked_about_a_channel_that_does_not_exist() -> None:
    """Silently answering "move" for a misspelt channel is how visibility bugs
    become movement bugs."""

    board = _bare_board([{"x0": 3, "y0": 0, "x1": 3, "y1": 9}])

    with pytest.raises(spatial.SpatialError) as raised:
        spatial.wall_blocks(board, {"x": 1, "y": 4}, {"x": 5, "y": 4}, channel="sightt")

    assert raised.value.code == "INVALID_CHANNEL"
