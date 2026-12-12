"""S0-GEO7 E5: a door changes state during the fight, not just at its start.

E1 made the door's start-of-combat state reach the board. That is only half a
door: "he pushes the door shut" is one of the most common things said at a
table, and if the engine cannot hear it then its walls are not the table's
walls.

The split is the one the board already implies: geometry is frozen at
``combat.start`` and a state layer sits on top of it (``combat["doors"]``).
The board is never rewritten -- a replay that rewrote it would depend on the
order the GM happened to open doors in.
"""

from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.participant_view import resolve_viewer
from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services.assistant_ruleset_tools import (
    DOOR_STATES,
    RulesetToolDependencies,
    dnd2024_tools,
)

from dnd2024_monk_common import SequenceRng, goblin, monk_draft
from test_dnd2024_grid_combat import (
    BOARD, ENEMY, PLAYER, _instance, _start,
)

RUNTIME = Dnd2024Runtime()
GAME_KEY = "test|dnd2024-combat|bot"

DOOR_WALL = {
    "id": "w-door",
    "x0": 3.0, "y0": 0.0, "x1": 3.0, "y1": 9.0,
    "blocks_movement": True, "blocks_sight": True,
    "door": True, "door_state": "closed",
}
SOLID_WALL = {
    "id": "w-solid",
    "x0": 3.0, "y0": 0.0, "x1": 3.0, "y1": 9.0,
    "blocks_movement": True, "blocks_sight": True,
    "door": False, "door_state": "closed",
}


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _combat(sheet: dict, *walls: dict):
    engine, instance, _batch = _start(
        sheet,
        positions={PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 8, "y": 5}},
        walls=[deepcopy(wall) for wall in (walls or (DOOR_WALL,))],
    )
    return engine, instance


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _move(engine, instance, target: dict) -> dict:
    version = int(_state(instance)["version"])
    return engine.resolve_intent(instance, {
        "intent_id": f"move-{version}", "type": "move",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": PLAYER, "target_cell": target,
    }, SequenceRng([]))


def _move_ok(engine, instance, target: dict) -> dict:
    resolved = _move(engine, instance, target)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def _apply(engine, instance, resolved: dict) -> list[dict]:
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _set_door(
    engine, instance, *, wall_id: str = "w-door", state: str = "open",
    submitted_by: str = "gm",
) -> dict:
    version = int(_state(instance)["version"])
    return engine.resolve_intent(instance, {
        "intent_id": f"door-{state}-{version}-{submitted_by}",
        "type": "combat.set_door",
        "expected_version": version,
        "submitted_by": submitted_by,
        "wall_id": wall_id,
        "state": state,
    }, SequenceRng([]))


# ---- the act itself -------------------------------------------------------


def test_a_closed_door_blocks_the_move(sheet) -> None:
    engine, instance = _combat(sheet)

    blocked = _move(engine, instance, {"x": 6, "y": 1})

    assert blocked["ok"] is False
    assert "GRID_MOVE_BLOCKED_BY_WALL" in blocked["error"]


def test_the_gm_opens_it_and_the_same_move_passes(sheet) -> None:
    """The whole point of the slice: the wall does not move, the door does."""

    engine, instance = _combat(sheet)
    _apply(engine, instance, _set_door(engine, instance, state="open"))

    _move_ok(engine, instance, {"x": 6, "y": 1})

    combat = _state(instance)["combat"]
    assert combat["doors"] == {"w-door": "open"}


def test_closing_it_again_blocks_again(sheet) -> None:
    engine, instance = _combat(sheet)
    _apply(engine, instance, _set_door(engine, instance, state="open"))
    _apply(engine, instance, _set_door(engine, instance, state="closed"))

    blocked = _move(engine, instance, {"x": 6, "y": 1})

    assert blocked["ok"] is False
    assert "GRID_MOVE_BLOCKED_BY_WALL" in blocked["error"]


def test_a_locked_door_blocks_like_a_closed_one(sheet) -> None:
    """The locked flag is a table fact ("the players cannot open it"), not an
    opening: it is still a closed door for everyone walking into it."""

    engine, instance = _combat(sheet)
    _apply(engine, instance, _set_door(engine, instance, state="locked"))

    blocked = _move(engine, instance, {"x": 6, "y": 1})

    assert blocked["ok"] is False
    assert "GRID_MOVE_BLOCKED_BY_WALL" in blocked["error"]


def test_the_board_keeps_the_state_combat_started_with(sheet) -> None:
    """Geometry is frozen; only the overlay moves. A replay that rewrote the
    board would depend on the order the GM opened doors in."""

    engine, instance = _combat(sheet)
    _apply(engine, instance, _set_door(engine, instance, state="open"))

    combat = _state(instance)["combat"]
    assert combat["board"]["walls"][0]["door_state"] == "closed"
    assert combat["doors"] == {"w-door": "open"}


def test_the_view_answers_with_the_state_in_force(sheet) -> None:
    """A GM reading the board after opening the door must not see "closed"."""

    engine, instance = _combat(sheet)
    _apply(engine, instance, _set_door(engine, instance, state="open"))

    view = engine.gameplay_view(instance)
    wall = view["combat"]["board"]["walls"][0]

    assert wall["door_state"] == "open"
    # 投影是副本：改了它不该动到权威 board。
    assert _state(instance)["combat"]["board"]["walls"][0]["door_state"] == "closed"


def test_the_change_is_a_recorded_event(sheet) -> None:
    engine, instance = _combat(sheet)

    events = _apply(engine, instance, _set_door(engine, instance, state="open"))
    changed = [event for event in events if event["type"] == "dnd2024.door.changed"]

    assert len(changed) == 1
    # 键序是契约的一部分：`== [list]`，不是 dict 相等。
    assert list(changed[0]) == ["type", "wall_id", "state", "source"]
    assert changed[0]["wall_id"] == "w-door"
    assert changed[0]["state"] == "open"
    assert changed[0]["source"] == "gm"


# ---- what the intent refuses ---------------------------------------------


def test_only_the_gm_may_set_a_door(sheet) -> None:
    engine, instance = _combat(sheet)
    instance.players["someone"] = instance.players["gm"]

    refused = _set_door(engine, instance, submitted_by="someone")
    assert refused["ok"] is False
    assert "only the GM" in refused["error"]

    assert _set_door(engine, instance)["ok"] is True


def test_a_state_the_rules_cannot_name_is_refused(sheet) -> None:
    engine, instance = _combat(sheet)

    refused = _set_door(engine, instance, state="ajar")

    assert refused["ok"] is False
    assert "door state must be one of" in refused["error"]


def test_a_wall_that_is_not_a_door_cannot_be_opened(sheet) -> None:
    """Recording the state anyway would leave a fact that never takes effect
    while the GM believes the passage is open."""

    engine, instance = _combat(sheet, SOLID_WALL)

    refused = _set_door(engine, instance, wall_id="w-solid", state="open")

    assert refused["ok"] is False
    assert "wall is not a door" in refused["error"]


def test_an_unknown_wall_is_refused(sheet) -> None:
    engine, instance = _combat(sheet)

    refused = _set_door(engine, instance, wall_id="w-nope")

    assert refused["ok"] is False
    assert "door wall does not exist" in refused["error"]


def test_a_new_combat_starts_from_the_board_not_the_last_fight(sheet) -> None:
    engine, instance = _combat(sheet)
    _apply(engine, instance, _set_door(engine, instance, state="open"))

    version = int(_state(instance)["version"])
    _apply(engine, instance, engine.resolve_intent(instance, {
        "intent_id": f"end-{version}", "type": "combat.end",
        "expected_version": version, "submitted_by": "gm",
    }, SequenceRng([])))
    version = int(_state(instance)["version"])
    _apply(engine, instance, engine.resolve_intent(instance, {
        "intent_id": f"start-{version}", "type": "combat.start",
        "expected_version": version, "submitted_by": "gm",
        "enemies": [goblin(position=5)],
        "player_positions": {"gm": 0},
        "board": {**deepcopy(BOARD), "walls": [deepcopy(DOOR_WALL)]},
        "spatial_positions": {
            PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 8, "y": 5},
        },
    }, SequenceRng([20, 1])))

    combat = _state(instance)["combat"]
    assert not (combat.get("doors") or {})
    assert combat["board"]["walls"][0]["door_state"] == "closed"


# ---- the geometry layer ---------------------------------------------------


def test_wall_blocks_reads_the_overlay_it_is_given() -> None:
    """The overlay is an argument, not a second board: the same wall answers
    both ways without any state being rewritten."""

    board = spatial.normalize_board({
        "id": "scene:door", "width": 12, "height": 9, "cell_size": 5,
        "walls": [deepcopy(DOOR_WALL)],
    })
    left, right = {"x": 1, "y": 1}, {"x": 6, "y": 1}

    assert spatial.wall_blocks(board, left, right, channel="move")
    assert not spatial.wall_blocks(
        board, left, right, channel="move", doors={"w-door": "open"},
    )
    assert not spatial.wall_blocks(
        board, left, right, channel="sight", doors={"w-door": "open"},
    )


def test_an_overlay_state_the_rules_cannot_name_is_dropped() -> None:
    """A malformed overlay must fall back to the board, not to "open"."""

    board = spatial.normalize_board({
        "id": "scene:door", "width": 12, "height": 9, "cell_size": 5,
        "walls": [deepcopy(DOOR_WALL)],
    })

    assert spatial.wall_blocks(
        board, {"x": 1, "y": 1}, {"x": 6, "y": 1},
        channel="move", doors={"w-door": "ajar"},
    )


def _geometry(
    positions: dict[str, dict[str, int]], doors: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The geometry layer on its own: a board, some stand-ins, a door overlay."""

    return {
        "board": spatial.normalize_board({
            "id": "scene:door", "width": 12, "height": 9, "cell_size": 5,
            "walls": [deepcopy(DOOR_WALL)],
        }),
        "spatial_position": positions,
        "doors": dict(doors or {}),
    }


def test_a_push_stops_at_a_closed_door_and_goes_through_an_open_one() -> None:
    """Forced movement walks the same wall as a walk: a shove may not push a
    creature through a door the table has shut."""

    positions = {"pusher": {"x": 1, "y": 4}, "pushed": {"x": 2, "y": 4}}
    push = {"feet": 30, "away_from": "pusher"}

    shut = spatial.forced_target_cell(_geometry(positions), "pushed", push)
    assert shut == {"x": 2, "y": 4}

    ajar = spatial.forced_target_cell(
        _geometry(positions, {"w-door": "open"}), "pushed", push,
    )
    assert ajar is not None and ajar["x"] > 3


def test_an_automatic_step_walks_up_to_the_door_then_through_it() -> None:
    """The AI ladder uses a different search than the player validator; both
    have to hear the same door. 30 feet is six cells, so the open door lets it
    end at x = 7 instead of stopping on the near side at x = 2."""

    positions = {"walker": {"x": 1, "y": 4}, "goal": {"x": 8, "y": 4}}

    shut = spatial.automatic_move_target(_geometry(positions), "walker", "goal", 30)
    assert shut == {"x": 2, "y": 4}

    ajar = spatial.automatic_move_target(
        _geometry(positions, {"w-door": "open"}), "walker", "goal", 30,
    )
    assert ajar == {"x": 7, "y": 4}


def test_an_empty_wall_id_is_never_matched_by_an_overlay() -> None:
    """Two walls with no id are not the same door."""

    board = spatial.normalize_board({
        "id": "scene:anonymous", "width": 12, "height": 9, "cell_size": 5,
        "walls": [{
            "x0": 3.0, "y0": 0.0, "x1": 3.0, "y1": 9.0,
            "door": True, "door_state": "closed",
        }],
    })

    assert spatial.wall_blocks(
        board, {"x": 1, "y": 1}, {"x": 6, "y": 1},
        channel="move", doors={"": "open"},
    )


# ---- the GM agent tool ----------------------------------------------------


def _tools(engine, instance, captured: dict) -> dict:
    async def submit(game_key, uid, is_gm, intent):
        captured.update(game_key=game_key, uid=uid, is_gm=is_gm, intent=intent)
        effective = str(instance.gm_uid) if is_gm else uid
        resolved = engine.resolve_intent(
            instance, {**intent, "submitted_by": effective}, SequenceRng([]),
        )
        if not resolved.get("ok"):
            return resolved
        engine.apply_batch(instance, resolved["event_batch"])
        return {"ok": True, "events": resolved["event_batch"]["events"]}

    deps = RulesetToolDependencies(
        get_game=lambda _key: instance,
        viewer_for=lambda inst, owner: resolve_viewer(
            inst, user_id=owner, owner_authenticated=True, player_preview=False),
        submit_ruleset_intent=submit,
    )
    return {tool.name: tool for tool in dnd2024_tools(deps, "core:dnd2024")}


def _tool(engine, instance, captured: dict, *, owner: str = "gm", **overrides) -> dict:
    args = {
        "game_key": GAME_KEY,
        "run_id": instance.run_id,
        "wall_id": "w-door",
        "state": "open",
        **overrides,
    }
    return asyncio.run(
        _tools(engine, instance, captured)["set_door"].handler(args, owner),
    )


def test_the_tool_submits_the_same_intent_the_table_would(sheet) -> None:
    engine, instance = _combat(sheet)
    captured: dict[str, Any] = {}

    result = _tool(engine, instance, captured, state="open")

    assert result["ok"] is True, result
    assert captured["intent"]["type"] == "combat.set_door"
    assert captured["intent"]["wall_id"] == "w-door"
    assert captured["intent"]["state"] == "open"
    assert _state(instance)["combat"]["doors"] == {"w-door": "open"}


def test_the_tool_answers_an_unknown_door_with_the_current_ones(sheet) -> None:
    """One clean retry: a wrong wall id comes back with the doors there are --
    and only the doors, because a solid wall is not one."""

    engine, instance = _combat(sheet, DOOR_WALL, SOLID_WALL)
    captured: dict[str, Any] = {}

    result = _tool(engine, instance, captured, wall_id="w-nope")

    assert result["ok"] is False
    assert result["error_code"] == "unknown_door"
    assert result["doors"] == [{"wall_id": "w-door", "state": "closed"}]
    assert captured == {}


def test_the_tool_refuses_a_table_that_is_not_the_gm(sheet) -> None:
    """The refusal happens before an intent exists: a request that never
    reaches ``resolve_intent`` cannot be remembered as a GM decision."""

    engine, instance = _combat(sheet)
    instance.players["someone"] = instance.players["gm"]
    captured: dict[str, Any] = {}

    result = _tool(engine, instance, captured, owner="someone")

    assert result["ok"] is False
    assert result["error_code"] == "FORBIDDEN"
    assert captured == {}
    assert _state(instance)["combat"].get("doors") is None


def test_the_tool_refuses_when_no_fight_is_running(sheet) -> None:
    engine, instance = _combat(sheet)
    _state(instance)["combat"]["status"] = "ended"
    captured: dict[str, Any] = {}

    result = _tool(engine, instance, captured)

    assert result["ok"] is False
    assert result["error_code"] == "COMBAT_NOT_ACTIVE"
    assert captured == {}


def test_the_tool_lists_the_state_in_force_not_the_board_state(sheet) -> None:
    engine, instance = _combat(sheet)
    _apply(engine, instance, _set_door(engine, instance, state="open"))
    captured: dict[str, Any] = {}

    result = _tool(engine, instance, captured, wall_id="w-nope")

    assert result["doors"] == [{"wall_id": "w-door", "state": "open"}]


def test_the_tool_mirrors_the_ruleset_door_states() -> None:
    """The webui layer may not import the ruleset, so the list is mirrored;
    this is the test that keeps the mirror honest."""

    assert set(DOOR_STATES) == spatial.DOOR_STATES
