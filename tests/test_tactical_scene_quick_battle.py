"""Tests for PR-6: Quick Battle tactical scene creation and play/map/tactical-scene agent discovery."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import media, tactical_scene
from src.engine.participant_view import Viewer
from src.webui.routes.assistant_agent import _context
from src.webui.services.assistant_agent_application import ROUTES
from src.webui.services.tactical_scene_ops import (
    TacticalSceneOpDependencies,
    create_quick_battle_scene,
)


@pytest.mark.asyncio
async def test_quick_battle_atomically_creates_active_scene_with_bound_party_and_enemy_tokens(tmp_path: Path) -> None:
    instance = GameInstance(
        game_key=("web", "quick-battle-1", "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
        language="zh-CN",
    )
    instance.players["gm-1"] = {"character_name": "骑士"}
    instance.players["p2"] = {"character_name": "法师"}
    media.replace_map_background(instance, {"kind": "upload", "asset_id": "a" * 32})

    img_path = tmp_path / "bg.png"
    from PIL import Image

    Image.new("RGB", (1920, 1080), color=(30, 40, 50)).save(img_path)

    saved: list[bool] = []

    async def _save(_inst) -> None:
        saved.append(True)

    deps = TacticalSceneOpDependencies(
        get_instance=lambda key: instance if key == "web|quick-battle-1|bot" else None,
        save_instance=_save,
    )
    viewer = Viewer("gm", "gm-1")
    fake_combat = {
        "combat_active": True,
        "enemies": [
            {"id": "goblin-1", "name": "哥布林斥候", "hp": 7},
            {"id": "goblin-dead", "name": "倒下哥布林", "hp": 0},
        ],
    }
    with patch("src.webui.services.tactical_scene_ops.module_hooks.combat_view", return_value=fake_combat):
        result = await create_quick_battle_scene(
            deps,
            "web|quick-battle-1|bot",
            viewer,
            name="林间伏击",
            resolve_background_file=lambda _sel: img_path,
        )

    assert result["ok"] is True
    assert result["token_count"] == 3  # 2 players + 1 alive enemy
    assert result["has_background"] is True
    assert tactical_scene.active_scene_ref(instance) == result["scene_id"]
    assert len(saved) == 1  # single atomic commit

    scene = result["scene"]
    assert scene["display_name"] == "林间伏击"
    assert scene["background"]["asset_id"] == "a" * 32
    assert scene["dimensions"]["width"] == 1920
    assert scene["dimensions"]["height"] == 1080
    tokens = list(scene["placeables"]["tokens"].values())
    actor_kinds = sorted(t["actor_ref"]["kind"] for t in tokens)
    assert actor_kinds == ["enemy", "player", "player"]


@pytest.mark.asyncio
async def test_quick_battle_rolls_back_on_save_failure_and_drops_missing_bg() -> None:
    instance = GameInstance(
        game_key=("web", "quick-battle-rollback", "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
    )
    media.replace_map_background(instance, {"kind": "upload", "asset_id": "b" * 32})

    async def _fail_save(_inst) -> None:
        raise OSError("disk full")

    deps = TacticalSceneOpDependencies(
        get_instance=lambda _key: instance,
        save_instance=_fail_save,
    )
    result = await create_quick_battle_scene(
        deps,
        "web|quick-battle-rollback|bot",
        Viewer("gm", "gm-1"),
        resolve_background_file=lambda _sel: None,
    )
    assert result["ok"] is False
    assert result["error_code"] == "save_failed"
    assert tactical_scene.scenes(instance) == {}
    assert tactical_scene.active_scene_ref(instance) is None


@pytest.mark.asyncio
async def test_quick_battle_forbids_non_gm_players() -> None:
    instance = GameInstance(
        game_key=("web", "quick-battle-2", "bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm-1",
    )

    async def _save(_inst) -> None:
        raise AssertionError("should not save for non-gm")

    deps = TacticalSceneOpDependencies(
        get_instance=lambda _key: instance,
        save_instance=_save,
    )
    viewer = Viewer("seat", "p2")
    result = await create_quick_battle_scene(deps, "web|quick-battle-2|bot", viewer)
    assert result["ok"] is False
    assert result["error_code"] == "tactical_scene_forbidden"


def test_tactical_scene_route_is_accepted_by_agent_context_validator() -> None:
    assert "tactical-scene" in ROUTES
    ctx = _context({"route": "tactical-scene", "game_key": "web|quick-battle-1|bot"})
    assert ctx["route"] == "tactical-scene"
    assert ctx["game_key"] == "web|quick-battle-1|bot"
