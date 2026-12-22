"""AI tactical scene proposal validation and service tests."""

from __future__ import annotations

import json

import pytest

from src.engine.modules import narrative_notes
from src.engine.game_instance import GameInstance
from src.engine.participant_view import resolve_viewer
from src.webui.services.tactical_scene_proposal import (
    TacticalSceneProposalDependencies,
    normalize_proposal,
    propose_tactical_scene,
)

GAME_KEY = "g"


def _instance() -> GameInstance:
    inst = GameInstance(game_key=("web", "g", "u"), gm_uid="gm1")
    inst.world_name = "Neon Harbor"
    inst.rule_id = "freeform_cyberpunk"
    inst.language = "zh-CN"
    inst.players["p1"] = {
        "character_name": "Kestrel",
        "character_sheet": {"class": "Netrunner", "race": "Human", "level": 2},
    }
    inst.log = [
        {"round": 1, "gm_response": "雨水打在仓库铁皮顶上，三名守卫堵住门口。", "actions": [{"user_id": "p1", "text": "我贴墙观察"}]},
        {"round": 2, "gm_response": "守卫正在检查货箱。", "actions": []},
    ]
    narrative_notes.replace_scene(inst, "雨夜码头仓库")
    return inst


def _viewer(inst: GameInstance, uid: str):
    return resolve_viewer(inst, user_id=uid, owner_authenticated=False, player_preview=False)


def _deps(inst: GameInstance, generate=None):
    return TacticalSceneProposalDependencies(
        get_instance=lambda key: inst if key == GAME_KEY else None,
        generate_text=generate or generate,
    )


def test_normalize_proposal_bounds_model_output():
    proposal = normalize_proposal({
        "title": "A" * 200,
        "description": "dock fight",
        "background_prompt": "battlemap prompt",
        "grid": {"columns": 999, "rows": -3, "cell_size": 1, "distance": 999, "units": "x" * 30, "type": "weird"},
        "tokens": [
            {"name": "Hero", "side": "player", "col": 99, "row": -5, "size": 99},
            {"name": "Thug", "side": "weird", "col": 2, "row": 3},
            {"name": "bad"},
        ] + [{"name": f"T{i}"} for i in range(30)],
        "walls": [{"x1": -10, "y1": 0, "x2": 99, "y2": 0, "door": True}, {"x1": 1, "y1": 1, "x2": 1, "y2": 1}] + [{"x1": 0, "y1": 0, "x2": 1, "y2": 0} for _ in range(30)],
        "lights": [{"col": 99, "row": 99, "bright": 99, "dim": 1, "color": "red"}] + [{"col": 1, "row": 1} for _ in range(10)],
    })
    assert len(proposal["title"]) == 80
    assert proposal["grid"]["columns"] == 24
    assert proposal["grid"]["rows"] == 6
    assert proposal["grid"]["cell_size"] == 64
    assert proposal["grid"]["distance"] == 50
    assert proposal["grid"]["type"] == "square"
    assert len(proposal["tokens"]) == 16
    assert proposal["tokens"][0] == {"name": "Hero", "side": "player", "col": 23, "row": 0, "size": 3}
    assert proposal["tokens"][1]["side"] == "neutral"
    assert proposal["walls"][0] == {"x1": 0, "y1": 0, "x2": 24, "y2": 0, "door": True}
    assert len(proposal["walls"]) == 23
    assert len(proposal["lights"]) == 6
    assert proposal["lights"][0] == {"col": 23, "row": 5, "bright": 12, "dim": 12, "color": "#ffd27f"}


@pytest.mark.asyncio
async def test_proposal_uses_current_scene_context_and_returns_valid_proposal():
    inst = _instance()
    seen: dict[str, object] = {}

    async def fake_generate(prompt, system_hint, language):
        seen.update(prompt=prompt, system_hint=system_hint, language=language)
        return {"ok": True, "text": json.dumps({
            "title": "仓库伏击",
            "description": "守卫在货箱后",
            "background_prompt": "top-down warehouse battlemap",
            "grid": {"columns": 12, "rows": 9},
            "tokens": [{"name": "Kestrel", "side": "player", "col": 1, "row": 2}],
            "walls": [{"x1": 0, "y1": 0, "x2": 12, "y2": 0}],
            "lights": [{"col": 3, "row": 3}],
        }, ensure_ascii=False)}

    result = await propose_tactical_scene(_deps(inst, fake_generate), GAME_KEY, _viewer(inst, "gm1"), hint="夜晚偷袭")
    assert result["ok"] is True
    proposal = result["proposal"]
    assert proposal["title"] == "仓库伏击"
    assert proposal["tokens"][0]["name"] == "Kestrel"
    assert "雨夜码头仓库" in str(seen["prompt"])
    assert "三名守卫" in str(seen["prompt"])
    assert "Kestrel" in str(seen["prompt"])
    assert "夜晚偷袭" in str(seen["prompt"])
    assert seen["language"] == "zh-CN"


@pytest.mark.asyncio
async def test_proposal_is_gm_only_and_fails_closed_on_bad_model_output():
    inst = _instance()
    seat = await propose_tactical_scene(_deps(inst, generate=None), GAME_KEY, _viewer(inst, "p1"))
    assert seat["ok"] is False
    assert seat["error_code"] == "tactical_scene_forbidden"

    async def broken_generate(prompt, system_hint, language):
        return {"ok": True, "text": "not json"}

    bad = await propose_tactical_scene(_deps(inst, broken_generate), GAME_KEY, _viewer(inst, "gm1"))
    assert bad["ok"] is False
    assert bad["error_code"] == "proposal_invalid_output"

    async def unavailable(prompt, system_hint, language):
        return {"ok": False, "error_code": "generation_llm_client_uninitialized"}

    missing = await propose_tactical_scene(_deps(inst, unavailable), GAME_KEY, _viewer(inst, "gm1"))
    assert missing["ok"] is False
    assert missing["error_code"] == "llm_unavailable"
