"""An Adventure v2 game advances on a narrator proposal without anyone opening the
Adventure panel.

Real creation, real turn pipeline and real persistence; only the model is
scripted. The rule declares no ``adventure_progression``, so a solo table runs on
the derived default — the case a solo player hit for 107 rounds with zero
progress (runtime log 2026-11-30), while a table with a GM keeps the proposal for
review.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from src.engine.game_registry import GameRegistry
from src.engine.modules import adventure_runtime_state, progression_state
from src.llm.client import LLMResponse
from tests.test_webui_create_flow import web_api  # noqa: F401


def _narration(instance: Any, *, tag_name: bool = True) -> LLMResponse:
    """A GM reply that proposes completing the opening node this very round."""
    proposal = json.dumps({
        "format_version": 1, "node_id": "opening",
        "reason": "The investigator found the clue.",
        "evidence_rounds": [progression_state.round_value(instance)],
    })
    text = "The investigator finds the clue under the desk."
    return LLMResponse(
        content=f"{text}\n---\nADVENTURE_COMPLETE:{proposal}" if tag_name else f"{text}\n---\n{proposal}",
        narration=text, state_update=None, memory_delta=None, info_asymmetry=None,
        plot_update=None, total_tokens=12, is_narration_only=True, provider_used="fake",
    )


async def _bound_game(api, registry, *, solo: bool):
    package = api.create_adventure({"directory_id": "solo_story", "name": "Solo story"}, "en")
    created = await api.create_game(
        "template_world", rule_id="freeform_fantasy", gm_uid="gm",
        adventure_id=package["adventure_id"], play_mode="adventure", language="en", solo=solo,
        players=[{"user_id": "gm", "character_name": "Investigator", "attributes": {"str": 10}}],
    )
    assert created["ok"], created
    instance = registry.get(api._parse_key(created["game_key"]))
    assert adventure_runtime_state.progress(instance)["active_nodes"] == ["opening"]
    await instance.activate()
    await instance.start_round()
    return created["game_key"], instance


@pytest.mark.asyncio
@pytest.mark.parametrize("tag_name", [True, False], ids=["tagged", "tag-name-dropped"])
async def test_solo_adventure_advances_on_a_narrator_proposal(web_api, monkeypatch, tag_name):
    api, _lorebook, registry, llm, worlds = web_api
    game_key, instance = await _bound_game(api, registry, solo=True)
    round_number = progression_state.round_value(instance)
    prompts: list[str] = []

    async def call(system_prompt, user_message, **kwargs):
        prompts.append(user_message)
        return _narration(instance, tag_name=tag_name)

    monkeypatch.setattr(llm, "call", call)

    result = await api.submit_action(game_key, "gm", "I search the desk", expected_run_id=instance.run_id)

    assert result["status"] == 200 and result["payload"]["advanced"] is True
    # The scene block showed the narrator the exact line it has to emit ...
    assert any("This line is the only way the adventure advances" in prompt
               and 'ADVENTURE_COMPLETE:{"format_version":1' in prompt for prompt in prompts)
    # ... and the very last thing it reads names the node and the round again:
    # a small model proposed in 2 of 8 finished rounds without it, 6 of 6 with.
    assert prompts and prompts[0].rstrip().endswith(
        f'ADVENTURE_COMPLETE:{{"format_version":1,"node_id":"opening","reason":"…","evidence_rounds":[{round_number}]}}'
        ". If no listed goal was reached this round, do not output it."
    )
    progress_value = adventure_runtime_state.progress(instance)
    assert progress_value["completed_nodes"] == ["opening"]
    assert "opening" not in progress_value["active_nodes"]
    assert progress_value.get("completion_suggestions", []) == []
    # The completion outlives the process.
    reloaded = await GameRegistry(worlds.parent / "data" / "saves").load(instance.game_key)
    assert adventure_runtime_state.progress(reloaded)["completed_nodes"] == ["opening"]


@pytest.mark.asyncio
async def test_table_with_a_gm_keeps_the_proposal_for_review(web_api, monkeypatch):
    api, _lorebook, registry, llm, _worlds = web_api
    game_key, instance = await _bound_game(api, registry, solo=False)

    async def call(system_prompt, user_message, **kwargs):
        return _narration(instance)

    monkeypatch.setattr(llm, "call", call)

    result = await api.submit_action(game_key, "gm", "I search the desk", expected_run_id=instance.run_id)

    assert result["status"] == 200 and result["payload"]["advanced"] is True
    progress_value = adventure_runtime_state.progress(instance)
    assert progress_value["active_nodes"] == ["opening"]
    assert progress_value["completed_nodes"] == []
    assert [row["node_id"] for row in progress_value["completion_suggestions"]] == ["opening"]
