"""End-to-end tests for v2 investigation bootstrap and live round Keeper grant wiring."""
from __future__ import annotations

import json
import pytest

from src.adventures.graph_v2 import AdventureGraphV2Error, validate_graph_v2
from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.engine.game_instance import GameInstance
from src.engine.modules import investigation
from src.llm.client import LLMToolResponse
from src.webui.services.adventure_runtime import initialize_adventure_run
from tests.test_adventure_v2_runtime import _deps, _graph, _install, _instance
from tests.test_state_consistency_phase4 import _llm_text, _setup_fantasy_game
from webapi_harness import web_api  # noqa: F401


def _discovery_tag(**proposal: object) -> str:
    return "DISCOVERY:" + json.dumps(proposal, ensure_ascii=False)


def test_v2_adventure_graph_validates_and_bootstraps_investigation(tmp_path):
    block = {
        "catalog": {
            "ledger": {
                "title": "Harbor Ledger",
                "source_location": "Pier 4 Office",
                "facets": {
                    "cover": {
                        "label": "Cover Stamp",
                        "text": "Stamped by the night watchman.",
                        "supports_hypotheses": ["berth_smuggling"],
                    },
                    "hidden_margin": {
                        "label": "Margin Cipher",
                        "text": "Secret berth code 0134.",
                        "requires_check": True,
                        "required_skill": "spot_hidden",
                    },
                },
            },
        },
        "required_hypotheses": ["berth_smuggling"],
    }

    validated = validate_graph_v2(_graph(investigation=block))
    assert validated["id"] == "v2_quest"

    with pytest.raises(AdventureGraphV2Error):
        validate_graph_v2(_graph(investigation={"unexpected_key": 1}))

    with pytest.raises(AdventureGraphV2Error):
        validate_graph_v2(_graph(investigation={
            "catalog": {
                "broken": {
                    "title": "Broken",
                    "facets": {
                        "f1": {"text": "Needs skill", "requires_check": True},
                    },
                },
            },
        }))

    resolver = _install(tmp_path, _graph(investigation=block))
    game = _instance(resolver)
    receipt = initialize_adventure_run(_deps(resolver), game)
    assert receipt["ok"] is True
    assert receipt["initialized"] is True

    game.players["p1"] = {"character_name": "Alice", "character_sheet": {"character_id": "char_p1"}}
    game.players["p2"] = {"character_name": "Bob", "character_sheet": {"character_id": "char_p2"}}

    # Before granting, players cannot see secret catalog contents.
    assert investigation.project_for_viewer(game, "p1")["items"] == []
    assert investigation.project_for_viewer(game, "p2")["items"] == []

    from src.commands.investigation_round import keeper_context

    ctx = keeper_context(game)
    assert ctx.get("catalog")
    assert "Secret berth code 0134" not in str(ctx)

    restored = GameInstance.from_dict(game.to_dict())
    assert "ledger" in restored.modules[investigation.MODULE_NAME]["catalog"]


@pytest.mark.asyncio
async def test_live_round_grants_investigation_evidence_and_record_excerpts(web_api, tmp_path, monkeypatch):
    api, key, _, llm, game, uid = await _setup_fantasy_game(web_api, tmp_path, "Dock Investigation")

    resolver = _install(tmp_path, _graph(investigation={
        "catalog": {
            "ledger": {
                "title": "Harbor Ledger",
                "source_location": "Pier 4",
                "facets": {
                    "cover": {
                        "label": "Cover Stamp",
                        "text": "Stamped by the night watchman.",
                        "supports_hypotheses": ["berth_smuggling"],
                    },
                    "hidden_margin": {
                        "label": "Margin Cipher",
                        "text": "Secret berth code 0134.",
                        "requires_check": True,
                        "required_skill": "spot_hidden",
                    },
                },
            },
        },
    }))
    game.adventure_binding = {
        "adventure_id": "user:v2_quest",
        "format": "diceframe:adventure-graph-v2",
        "source_kind": "user",
    }
    initialize_adventure_run(_deps(resolver), game)
    game.players["bystander"] = {
        "user_id": "bystander",
        "character_name": "Bystander",
        "character_sheet": {"character_id": "char_bystander", "hp": 10, "max_hp": 10},
    }

    prompts: list[str] = []

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_respond(*args, **kwargs):
        prompts.append(str((args, kwargs)))
        return _llm_text(
            "You inspect the desk and find the Morning Paper dated June 4.",
            [
                _discovery_tag(op="reveal", uid=uid, item="ledger", facet="cover"),
                # Requires a check that was never rolled -> must be rejected.
                _discovery_tag(op="reveal", uid=uid, item="ledger", facet="hidden_margin"),
                _discovery_tag(
                    op="record",
                    uid=uid,
                    title="Morning Paper",
                    quote="Morning Paper dated June 4",
                ),
                # Forged quote not in narration -> must be rejected.
                _discovery_tag(
                    op="record",
                    uid=uid,
                    title="Forged",
                    quote="This text never appeared",
                ),
            ],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_respond)

    await game.add_action(uid, "Inspect the pier desk")
    await game.add_action("bystander", "Wait outside by the pier gate")
    assert await game.try_advance()
    await api._handler.process_round(game)

    assert "DISCOVERY" in str(prompts)

    p1_items = investigation.project_for_viewer(game, uid)["items"]
    by_id = {item["item_id"]: item for item in p1_items}
    assert "ledger" in by_id
    facet_ids = [f["facet_id"] for f in by_id["ledger"]["facets"]]
    assert facet_ids == ["cover"]
    assert any(item["title"] == "Morning Paper" for item in p1_items)
    assert not any(item["title"] == "Forged" for item in p1_items)

    # Recipient isolation: bystander sees none of uid's private discoveries.
    assert investigation.project_for_viewer(game, "bystander")["items"] == []

    # Survives serialization round-trip.
    reloaded = GameInstance.from_dict(game.to_dict())
    reloaded_items = investigation.project_for_viewer(reloaded, uid)["items"]
    assert any(item["item_id"] == "ledger" for item in reloaded_items)
