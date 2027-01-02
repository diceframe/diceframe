"""Grid-start integration belongs to the ruleset suite."""
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import tactical_scene
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.tactical_scene.procedural_battlemap import generate_procedural_battlemap
from src.webui.services import ruleset_gameplay

RUNTIME = Dnd2024Runtime()


def _party() -> list[dict[str, Any]]:
    return [
        {"actor_id": "player:p1", "name": "Aria"},
        {"actor_id": "player:p2", "name": "Bram"},
    ]


def _companions() -> list[dict[str, Any]]:
    return [{"actor_id": "companion:c1", "name": "Scout Hawk"}]


def _enemies() -> list[dict[str, Any]]:
    return [
        {"actor_id": "enemy:e1", "name": "Goblin", "size": "medium"},
        {"actor_id": "enemy:e2", "name": "Wolf", "size": "medium"},
    ]


# ---- seam with ruleset_gameplay._scene_grid_start -------------------------


@pytest.mark.parametrize("theme", ("cave", "swamp", "riverside", "field"))
def test_procedural_scene_binds_to_combat_start_board(theme: str) -> None:
    instance = GameInstance(
        game_key=("web", f"proc-{theme}", "bot"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="p1",
        language="en",
    )
    scene = generate_procedural_battlemap(
        game_key=f"web|proc-{theme}|bot",
        scene_id=f"proc.{theme}.bind",
        theme=theme,
        seed=55,
        party=_party(),
        companions=_companions(),
        enemies=_enemies(),
    )
    tactical_scene.apply_op(
        instance,
        {"kind": "tactical_scene_create", "scene": scene},
        expected_revision=0,
    )
    assert not tactical_scene.active_scene_ref(instance)

    intent = {
        "type": "combat.start",
        "position_mode": "grid",
        "scene_ref": f"proc.{theme}.bind",
    }
    err = ruleset_gameplay._bind_grid_start_input(RUNTIME, instance, intent)
    assert err is None, err

    board = intent["board"]
    positions = intent["spatial_positions"]
    assert board["id"] == f"proc.{theme}.bind"
    assert board["walls"]
    assert set(positions) == {
        "player:p1", "player:p2", "companion:c1", "enemy:e1", "enemy:e2",
    }
    if theme in {"swamp", "riverside"}:
        assert board["terrain"]["deep_water"]
        assert board["terrain"]["difficult"]
    elif theme == "cave":
        assert board["ambient"] == "dark"
        assert board["lights"]
