"""AI-hosted seats can choose server-validated exploration casts in narrative rounds."""

from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.commands.ai_player import StructuredExplorationBridge, fill_ai_player_actions
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.assembly.ai_exploration import (
    ai_exploration_options,
    submit_ai_exploration_intent,
)
from src.webui.services.ruleset_gameplay import RulesetGameplayDependencies
from tests.rulesets.test_dnd2024_combat import _character


def _table(*, with_seat_runtime: bool = True):
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "ai-exploration-casting", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    gm = _character(runtime, "curious_arcanist", "GM")
    ai = _character(runtime, "curious_arcanist", "Aria")
    for sheet in (gm, ai):
        class_magic = sheet["ruleset_character"]["spellcasting"]["class"]
        prepared = class_magic.setdefault("prepared_spell_refs", [])
        if "spell:cure_wounds" not in prepared:
            prepared.append("spell:cure_wounds")
        class_magic["slots_current"] = {"1": 2}
    gm["ruleset_character"]["resources"]["hp"] = 0
    instance.players["gm"] = {"character_name": "GM", "character_sheet": gm}
    instance.players["ai1"] = {"character_name": "Aria", "character_sheet": ai}
    set_control(instance, "ai1", "ai")
    instance.state = GameState.ACTIVE_ACTION
    assert instance.bind_ruleset_runtime(gm["rule_binding"])
    saved = []

    async def save(target):
        saved.append(deepcopy(target.to_dict()))

    deps = RulesetGameplayDependencies(
        get_instance=lambda _key: instance,
        parse_game_key=lambda _key: instance.game_key,
        load_rule_for_game=lambda _inst: SimpleNamespace(rule_id="dnd2024_srd", template={
            "runtime": {"id": runtime.runtime_id, "minimum_version": runtime.runtime_version}}),
        ruleset_registry=RulesetRuntimeRegistry([runtime]),
        resolve_adventure_binding=lambda *_: {},
        save_instance=save,
        apply_memory_delta=None,
        seat_runtime=object() if with_seat_runtime else None,
    )
    return runtime, instance, deps


def _cure_wounds_option(options):
    return next(
        row for row in options
        if row["intent"]["spell_ref"] == "spell:cure_wounds"
        and row["intent"]["target_ids"] == ["player:gm"]
    )


@pytest.mark.asyncio
async def test_ai_seat_options_are_validated_and_submit_heals_through_authority():
    _runtime, instance, deps = _table()
    options = await ai_exploration_options(deps, instance, "ai1")
    option = _cure_wounds_option(options)
    assert option["intent"]["submitted_by"] == "gm"
    assert option["intent"]["actor_id"] == "player:ai1"
    assert option["slot_level"] == 1

    result = await submit_ai_exploration_intent(deps, "game", "ai1", option["intent"])

    assert result["ok"] is True
    gm = instance.players["gm"]["character_sheet"]["ruleset_character"]
    assert gm["resources"]["hp"] > 0
    slots = instance.players["ai1"]["character_sheet"]["ruleset_character"][
        "spellcasting"]["class"]["slots_current"]
    assert slots["1"] == 1
    batches = ruleset_runtime.read_event_ledger(instance)
    assert any(
        event.get("type") == "dnd2024.spell.cast"
        and event.get("context") == "exploration"
        for batch in batches for event in batch.get("events") or []
    )


@pytest.mark.asyncio
async def test_model_choice_executes_cast_and_writes_resolved_action():
    _runtime, instance, deps = _table()
    await instance.add_action("gm", "Hold the line.")
    offered = await ai_exploration_options(deps, instance, "ai1")
    chosen = _cure_wounds_option(offered)
    choice_id = f"e{next(i for i, row in enumerate(offered) if row is chosen)}"
    calls = []

    class Client:
        async def call(self, system, context, **_kwargs):
            calls.append(system)
            return SimpleNamespace(
                content=json.dumps({"choice_id": choice_id}), narration="",
                total_tokens=7, provider_used="fake",
            )

    async def options(target, uid):
        return await ai_exploration_options(deps, target, uid)

    async def submit(target, uid, intent):
        return await submit_ai_exploration_intent(deps, "game", uid, intent)

    bridge = StructuredExplorationBridge(options=options, submit=submit)
    records = await fill_ai_player_actions(
        instance, llm_client=Client(), structured_exploration=bridge,
    )

    assert len(calls) == 1
    assert "choice_id" in calls[0]
    assert records == [{"uid": "ai1", "status": "added", "reason": "", "tokens": 7}]
    gm = instance.players["gm"]["character_sheet"]["ruleset_character"]
    assert gm["resources"]["hp"] > 0
    action = next(a for a in instance.action_queue if a["user_id"] == "ai1")
    assert action["metadata"]["resolved_intent_type"] == "exploration.cast_spell"
    assert "Cure Wounds" in action["text"]
    assert "ai1" in instance.ready_players


@pytest.mark.asyncio
async def test_free_text_still_works_when_options_are_offered():
    _runtime, instance, deps = _table()
    await instance.add_action("gm", "Hold the line.")

    class Client:
        async def call(self, system, context, **_kwargs):
            return SimpleNamespace(
                content="I check the altar.", narration="I check the altar.",
                total_tokens=5, provider_used="fake",
            )

    async def options(target, uid):
        return await ai_exploration_options(deps, target, uid)

    bridge = StructuredExplorationBridge(options=options, submit=None)
    records = await fill_ai_player_actions(
        instance, llm_client=Client(), structured_exploration=bridge,
    )

    assert records[0]["status"] == "added"
    action = next(a for a in instance.action_queue if a["user_id"] == "ai1")
    assert action["text"] == "I check the altar."
    assert "resolved_intent_type" not in action.get("metadata", {})
