"""FIELD-CHECK: check Advantage sources, passive checks and Surprise on combat.start.

Pins the rule shape decided for out-of-combat checks and ambush starts:

* the GM names the check, the DC and (optionally) why it has Advantage or
  Disadvantage; labels cancel before any die is rolled, and both lists stay on
  the result even when they cancel;
* a passive check rolls nothing and compares 10 + the derived modifier with DC;
* ``combat.start`` accepts a Surprise declaration (actor ids + reason, 2024
  rule = Initiative with Disadvantage), applied to players, companions and
  enemies through one Initiative roll implementation.
"""

from __future__ import annotations

import asyncio

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.participant_view import resolve_viewer
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services.assistant_gameplay_tools import (
    GameplayToolDependencies,
    gameplay_tools,
)
from src.webui.services.manual_rolls import (
    ManualRollDependencies,
    ManualRollService,
)

from dnd2024_monk_common import SequenceRng
import test_dnd2024_combat_start_features as starts
from test_dnd2024_combat import _instance as _starter_instance
from test_dnd2024_survivor import _sheet


def _runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _check(instance, check, dice):
    return _runtime().resolve_ability_check(
        instance, "gm", check, rng=SequenceRng(list(dice)),
    )


def _service(instance, dice=None):
    runtime = _runtime()

    async def save(_instance):
        return None

    values = list(dice or [])
    service = ManualRollService(ManualRollDependencies(
        lambda key: tuple(key.split("/")),
        lambda _key: instance,
        save,
        None,
        resolve_check=lambda inst, uid, check: runtime.resolve_ability_check(
            inst, uid, check, rng=SequenceRng(list(values)),
        ),
    ))
    return service


def _started(events) -> dict:
    return next(
        event for event in events if event["type"] == "dnd2024.combat.started"
    )


# ---------------------------------------------------------------- sources


def test_disadvantage_rolls_two_dice_and_keeps_the_lower() -> None:
    instance = _starter_instance()[1]

    result = _check(instance, {
        "skill": "perception", "dc": 12, "disadvantage_sources": ["dim light"],
    }, [15, 4])

    assert result["rolls"] == [15, 4]
    assert result["natural"] == 4
    assert result["total"] == 4 + result["modifier"]
    assert result["success"] is False
    assert result["advantage_mode"] == "disadvantage"
    assert result["disadvantage_sources"] == ["dim light"]
    assert result["advantage_sources"] == []
    assert result["cancelled"] is False


def test_advantage_and_disadvantage_cancel_before_the_die() -> None:
    instance = _starter_instance()[1]

    result = _check(instance, {
        "skill": "perception", "dc": 12,
        "advantage_sources": ["invisible"],
        "disadvantage_sources": ["dim light"],
    }, [11])

    assert result["rolls"] == [11]
    assert result["natural"] == 11
    assert result["cancelled"] is True
    assert result["advantage_mode"] == ""
    assert result["advantage_sources"] == ["invisible"]
    assert result["disadvantage_sources"] == ["dim light"]


def test_two_advantage_sources_still_roll_two_dice() -> None:
    instance = _starter_instance()[1]

    result = _check(instance, {
        "skill": "perception", "dc": 12,
        "advantage_sources": ["remarkable athlete", "invisible"],
    }, [7, 18])

    assert result["rolls"] == [7, 18]
    assert result["natural"] == 18
    assert len(result["advantage_sources"]) == 2


def test_passive_check_compares_ten_plus_modifier_without_dice() -> None:
    instance = _starter_instance()[1]

    result = _check(instance, {"skill": "perception", "dc": 12, "passive": True}, [])

    assert result["rolls"] == []
    assert result["passive"] is True
    assert result["total"] == 10 + result["modifier"]
    assert result["success"] is True
    assert "natural" not in result


def test_old_check_shape_keeps_the_same_result_keys() -> None:
    instance = _starter_instance()[1]

    result = _check(instance, {"skill": "perception", "dc": 12}, [10])

    assert set(result) == {
        "rolls", "natural", "modifier", "ability", "skill", "total", "dc", "success",
    }


# ---------------------------------------------------------- manual rolls


def test_a_check_with_sources_is_stored_and_settled_with_two_dice() -> None:
    instance = _starter_instance()[1]
    service = _service(instance, [15, 4])

    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-dis", "run_id": instance.run_id,
        "purpose": "check", "target_uids": ["gm"],
        "check": {
            "skill": "perception", "dc": 12,
            "disadvantage_sources": ["dim light"],
        },
    }))
    assert created["ok"] is True, created
    request = created["request"]
    assert request["check"]["disadvantage_sources"] == ["dim light"]
    assert request["status"] == "pending"

    resolved = asyncio.run(service.resolve(
        "test/game", "gm", request["id"], {"run_id": instance.run_id},
    ))

    assert resolved["ok"] is True, resolved
    assert resolved["result"]["advantage_mode"] == "disadvantage"
    assert resolved["result"]["rolls"] == [15, 4]
    assert resolved["result"]["disadvantage_sources"] == ["dim light"]
    assert resolved["result"]["verdict"] == "failure"


def test_a_passive_check_is_settled_when_created() -> None:
    instance = _starter_instance()[1]
    service = _service(instance)

    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-passive", "run_id": instance.run_id,
        "purpose": "check", "target_uids": ["gm"],
        "check": {"skill": "perception", "dc": 12, "passive": True},
    }))

    assert created["ok"] is True, created
    request = created["request"]
    assert request["status"] == "resolved"
    value = request["results"]["gm"]
    assert value["passive"] is True and value["rolls"] == []
    assert value["total"] == 10 + value["modifier"]
    assert value["verdict"] in {"success", "failure"}


@pytest.mark.parametrize("check", [
    {"skill": "perception", "dc": 12, "mode": "advantage"},
    {"skill": "perception", "dc": 12, "advantage_sources": "dim light"},
    {"skill": "perception", "dc": 12, "advantage_sources": [""]},
    {"skill": "perception", "dc": 12, "disadvantage_sources": ["x"] * 9},
    {"skill": "perception", "dc": 12, "passive": "yes"},
])
def test_unknown_check_keys_and_bad_sources_are_refused(check) -> None:
    instance = _starter_instance()[1]
    service = _service(instance)

    created = asyncio.run(service.create("test/game", "gm", {
        "operation_id": "op-invalid", "run_id": instance.run_id,
        "purpose": "check", "target_uids": ["gm"], "check": check,
    }))

    assert created["ok"] is False, created
    assert created["error_code"] == "manual_roll_request_invalid"


def test_request_ability_check_passes_sources_and_passive() -> None:
    instance = _starter_instance()[1]
    runtime = _runtime()
    service = _service(instance)
    deps = GameplayToolDependencies(
        get_game=lambda _key: instance,
        viewer_for=lambda inst, owner: resolve_viewer(
            inst, user_id=owner, owner_authenticated=True, player_preview=False,
        ),
        create_manual_roll=service.create,
        check_options=runtime.ability_check_options,
    )
    tool = {row.name: row for row in gameplay_tools(deps)}["request_ability_check"]

    result = asyncio.run(tool.handler({
        "game_key": "test/game", "run_id": instance.run_id, "target_uids": ["gm"],
        "skill": "perception", "dc": 12, "label": "Dim light ambush",
        "disadvantage_sources": ["dim light"], "passive": True,
    }, "gm"))

    assert result["ok"] is True, result
    request = result["request"]
    assert request["check"]["disadvantage_sources"] == ["dim light"]
    assert request["check"]["passive"] is True
    assert request["status"] == "resolved"
    assert request["results"]["gm"]["passive"] is True


# ---------------------------------------------------------------- surprise


def test_a_surprised_player_rolls_initiative_with_disadvantage() -> None:
    runtime = _runtime()
    engine, instance = starts._setup(_sheet(runtime, 1, "stalwart_guardian"))

    resolved = starts._try_start(
        engine, instance, [18, 5, 10],
        surprise={"actor_ids": ["player:gm"], "reason": "ambushed from darkness"},
    )

    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    started = _started(events)
    assert started["surprise"] == {
        "actor_ids": ["player:gm"], "reason": "ambushed from darkness",
    }
    player = next(
        row for row in started["initiative_rolls"] if row["actor_id"] == "player:gm"
    )
    assert player["advantage_mode"] == "disadvantage"
    assert player["rolls"] == [18, 5]
    assert player["roll"] == 5
    assert player["advantage_sources"] == [{"code": "surprised", "mode": "disadvantage"}]
    enemy = next(
        row for row in started["initiative_rolls"]
        if row["actor_id"] == "enemy:goblin-1"
    )
    assert enemy["roll"] == 10 and "advantage_sources" not in enemy

    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    assert combat["surprise"] == {
        "actor_ids": ["player:gm"], "reason": "ambushed from darkness",
    }


def test_surprise_cancels_against_initiative_advantage_and_keeps_both_sources() -> None:
    runtime = _runtime()
    engine, instance = starts._setup(_sheet(runtime, 9, "stalwart_guardian"))

    resolved = starts._try_start(
        engine, instance, [17, 10],
        surprise={"actor_ids": ["player:gm"], "reason": "caught off guard"},
    )

    assert resolved["ok"] is True, resolved
    started = _started(resolved["event_batch"]["events"])
    player = next(
        row for row in started["initiative_rolls"] if row["actor_id"] == "player:gm"
    )
    assert player["cancelled"] is True
    assert "rolls" not in player
    assert player["roll"] == 17
    codes = {row["code"] for row in player["advantage_sources"]}
    assert "surprised" in codes and len(codes) >= 2


def test_a_surprised_enemy_rolls_with_disadvantage() -> None:
    runtime = _runtime()
    engine, instance = starts._setup(_sheet(runtime, 1, "stalwart_guardian"))

    resolved = starts._try_start(
        engine, instance, [14, 16, 3],
        surprise={"actor_ids": ["enemy:goblin-1"], "reason": "ambush"},
    )

    assert resolved["ok"] is True, resolved
    started = _started(resolved["event_batch"]["events"])
    enemy = next(
        row for row in started["initiative_rolls"]
        if row["actor_id"] == "enemy:goblin-1"
    )
    assert enemy["rolls"] == [16, 3]
    assert enemy["roll"] == 3
    assert enemy["total"] == 3 + enemy["modifier"]
    assert enemy["advantage_mode"] == "disadvantage"
    assert enemy["advantage_sources"] == [{"code": "surprised", "mode": "disadvantage"}]


@pytest.mark.parametrize("surprise", [
    {"actor_ids": ["player:nobody"], "reason": "x"},
    {"actor_ids": [], "reason": "x"},
    {"actor_ids": ["player:gm"], "reason": ""},
    {"actor_ids": ["player:gm"], "reason": "x" * 201},
    {"actor_ids": ["player:gm"], "reason": "x", "extra": 1},
    {"actor_ids": ["gm"], "reason": "x"},
    {"actor_ids": ["player:gm"]},
    "ambush",
])
def test_invalid_surprise_is_refused(surprise) -> None:
    runtime = _runtime()
    engine, instance = starts._setup(_sheet(runtime, 1, "stalwart_guardian"))

    resolved = starts._try_start(engine, instance, [10], surprise=surprise)

    assert resolved["ok"] is False, resolved
    assert "surprise" in str(resolved.get("error") or "")
    assert ruleset_runtime.state(instance).get("combat", {}).get("status") != "active"


def test_start_without_surprise_keeps_the_event_shape() -> None:
    runtime = _runtime()
    engine, instance = starts._setup(_sheet(runtime, 1, "stalwart_guardian"))

    resolved = starts._try_start(engine, instance, [12, 8])

    assert resolved["ok"] is True, resolved
    started = _started(resolved["event_batch"]["events"])
    assert "surprise" not in started
    player = next(
        row for row in started["initiative_rolls"] if row["actor_id"] == "player:gm"
    )
    assert set(player) == {"actor_id", "modifier", "kind", "roll", "total"}


def test_dark_cave_ambush_flows_from_check_to_surprised_initiative() -> None:
    runtime = _runtime()
    instance = _starter_instance()[1]

    check = runtime.resolve_ability_check(instance, "gm", {
        "skill": "perception", "dc": 15,
        "disadvantage_sources": ["dim light, no darkvision"],
    }, rng=SequenceRng([12, 3]))

    assert check["success"] is False and check["natural"] == 3
    assert check["advantage_mode"] == "disadvantage"

    engine, battle = starts._setup(_sheet(runtime, 1, "stalwart_guardian"))
    resolved = starts._try_start(
        engine, battle, [16, 4, 9],
        surprise={"actor_ids": ["player:gm"], "reason": "failed to notice the ambush"},
    )
    assert resolved["ok"] is True, resolved
    started = _started(resolved["event_batch"]["events"])
    player = next(
        row for row in started["initiative_rolls"] if row["actor_id"] == "player:gm"
    )
    assert player["advantage_mode"] == "disadvantage" and player["roll"] == 4
