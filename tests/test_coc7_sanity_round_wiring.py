"""Tests for wiring advanced CoC7 sanity settlement into normal rounds while keeping light CoC intact."""
from __future__ import annotations

import pytest

from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.engine.game_instance import GameInstance
from src.engine.modules import perception, ruleset_runtime
from src.llm.client import LLMToolResponse
from src.rulesets.coc7.runtime import COC7_RUNTIME_ID, Coc7AdvancedRuntime
from src.rulesets.sanity import apply_sanity_loss
from tests.test_coc7_investigation_review_regressions import _setup_coc7
from tests.test_state_consistency_phase4 import _llm_text, _setup_fantasy_game
from webapi_harness import web_api  # noqa: F401


def test_advanced_coc7_sanity_zero_is_permanent_insanity_not_deceased():
    game, _, _ = _setup_coc7()
    uid = next(iter(game.players))
    sheet = game.get_character_sheet(uid)
    # Caller already debited SAN to 0 with a 5-point loss.
    sheet["sanity"] = 0
    apply_sanity_loss(game, uid, sheet, 5)
    assert sheet["sanity"] == 0
    assert sheet["madness_state"] == "permanent_insanity"
    assert sheet.get("permanent_insanity") is True
    assert not sheet.get("deceased")
    overlays = perception.project_for_viewer(game, uid)["overlays"]
    assert overlays


def test_advanced_coc7_sanity_loss_does_not_deduct_twice():
    game, _, _ = _setup_coc7()
    uid = next(iter(game.players))
    sheet = game.get_character_sheet(uid)
    sheet["sanity"] = 45  # already debited from 50 by 5
    apply_sanity_loss(game, uid, sheet, 5)
    assert sheet["sanity"] == 45
    assert not sheet.get("deceased")


def test_light_coc_sanity_regression_preserves_legacy_behavior():
    # Unbound (light CoC) game keeps the legacy light insanity rules untouched.
    game = GameInstance("light-coc", "Light CoC", "coc7", "default")
    uid = "p1"
    game.players[uid] = {
        "user_id": uid,
        "character_name": "Investigator",
        "character_sheet": {"sanity": 0, "hp": 10, "max_hp": 10},
    }
    sheet = game.get_character_sheet(uid)
    apply_sanity_loss(game, uid, sheet, 6)
    assert sheet.get("deceased") is True
    assert sheet.get("death_cause") == "永久疯狂"

    # Non-zero >= 5 loss still produces legacy temporary madness dict.
    sheet2 = {"sanity": 40, "hp": 10, "max_hp": 10}
    apply_sanity_loss(game, uid, sheet2, 5)
    assert not sheet2.get("deceased")
    assert sheet2["madness"]["type"] == "temporary"


@pytest.mark.asyncio
async def test_advanced_coc7_normal_round_san_zero_keeps_character_alive(web_api, tmp_path, monkeypatch):
    api, key, _, llm, game, uid = await _setup_fantasy_game(web_api, tmp_path, "Advanced CoC SAN Zero")
    # Bind advanced CoC7 runtime onto this live game instance.
    from tests.test_coc7_investigation_review_regressions import _load_coc_rule

    rule = _load_coc_rule()
    game.rule_id = "coc7_advanced"
    Coc7AdvancedRuntime().bind_game(game, rule, locale=getattr(game, "language", "en") or "en")
    sheet = game.get_character_sheet(uid)
    sheet["sanity"] = 4
    sheet["max_sanity"] = 60
    sheet["attributes"] = {**dict(sheet.get("attributes") or {}), "INT": 60, "POW": 60}
    game.set_character_sheet(uid, sheet)

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {
                "checks": [],
                "state_mutations": [
                    {"kind": "resource_delta", "player": uid, "resource": "sanity", "delta": -4, "reason": "mythos_sight"},
                ],
            }}],
            10,
            "fake",
        )

    async def fake_respond(*args, **kwargs):
        return _llm_text("The abyss stares back and shatters your composure.", [])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_respond)

    await game.add_action(uid, "Gaze into the sunken altar")
    assert await game.try_advance()
    await api._handler.process_round(game)

    after = game.get_character_sheet(uid)
    assert after["sanity"] == 0
    assert after["madness_state"] == "permanent_insanity"
    assert after.get("permanent_insanity") is True
    assert not after.get("deceased")
