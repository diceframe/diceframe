"""R3a-2 structured recipe: whitelist, trust separation, budget and tiers."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

from src.commands.prompt_composer import PromptComposer
from src.commands.round_failure import classify_round_failure, format_failure_message
from src.engine.game_instance import GameInstance
from src.engine.modules import narrative_notes, table_chronicle
from src.engine.plot_tracker import PlotTracker
from src.llm.structured_context import TurnContextBudgetError, build_structured_context
from src.llm.turn_policy import ProviderCapabilities


def _instance(language: str = "zh-CN") -> GameInstance:
    inst = GameInstance(game_key=("test", "structured-context", "bot"), language=language)
    inst.put_player("alice", {"character_name": "Alice", "character_sheet": {"hp": 8}})
    inst.log = [
        {"round": 1, "actions": [{"text": "我看看告示。"}], "gm_response": "告示上写着委托。"},
    ]
    narrative_notes.replace_summary(inst, {"narrative": "RECAP_SENTINEL 队伍接下了送信委托。"})
    narrative_notes.replace_key_facts(inst, [{"content": "KEY_FACT_SENTINEL"}])
    narrative_notes.replace_confirmed_items(inst, ["CONFIRMED_SENTINEL"])
    table_chronicle.set_party_backstory(inst, text="BACKSTORY_SENTINEL 来自北港。", updated_by="gm")
    table_chronicle.add_pin(inst, text="PIN_SENTINEL 不伤害醉汉。", round_num=1)
    tracker = PlotTracker()
    tracker.apply_update({"quests": [{"title": "PLOT_TRACKER_SENTINEL", "status": "active"}]}, round_number=1)
    inst.plot_tracker = tracker
    return inst


def _projection(**overrides) -> dict:
    projection = {
        "active_node_ids": ["tavern_commission"],
        "focused_node_ids": ["tavern_commission"],
        "scene_status": "node_focused",
        "plot_candidate_node_ids": [],
        "scene_anchor_conflict": False,
        "current_scene": {
            "ref": "scene:tavern", "id": "tavern", "name": "港镇酒馆",
            "description": "潮气弥漫的酒馆。", "resolution_source": "focused_node",
        },
        "present_resources": [
            {"ref": "scene:tavern", "kind": "scene", "id": "tavern", "name": "港镇酒馆", "description": "潮气弥漫的酒馆。"},
            {"ref": "npc:clerk", "kind": "npc", "id": "clerk", "name": "书记员", "description": "发愁的港务书记员。"},
        ],
        "sources": {
            "inline": [
                {
                    "ref": "source_block:terms",
                    "text": "INLINE_SENTINEL 委托条款：预付十金币。",
                    "roles": ["narration"], "via": ["scene:tavern"],
                    "conditions": [], "evidence": [], "see_also": ["source_section:log"],
                },
            ],
            "resolution": [
                {
                    "ref": "source_block:done",
                    "text": "RESOLUTION_SENTINEL 完成条件：把委托信交给书记员。",
                    "via": ["node:tavern_commission"],
                },
            ],
            "references": [
                {
                    "ref": "source_section:log", "title": "维护记录",
                    "section_path": ["附录", "灯塔"], "via": ["source_block:terms"],
                    "usage_hint": "玩家问灯油时查阅",
                },
            ],
        },
        "applicability": {
            "excluded_by_run_state": [{"ref": "source_block:secret", "role": "narration", "via": "scene:tavern"}],
            "unresolved_conditions": [{"ref": "source_block:uncertain", "role": "gm_guidance", "reason": "evaluator_unavailable"}],
            "presented_narration": [{"ref": "source_block:already", "role": "narration"}],
        },
    }
    projection.update(overrides)
    return projection


def _scene_view(**overrides) -> dict:
    view = {
        "current_nodes": [{
            "id": "tavern_commission",
            "name": "酒馆委托",
            "description": "NODE_DESC_SENTINEL",
            "choices": [{"choice_id": "accept", "choice_label": "接受委托", "has_conditions": False}],
            "gm_notes": "保持轻快。",
        }],
        "objectives": [{"id": "o1", "name": "接受委托", "status": "active"}],
        "possible_next_nodes": [],
        "referenced_entities": [{"ref": "npc:clerk", "name": "书记员", "description": "OLD_REFERENCED_SENTINEL"}],
    }
    view.update(overrides)
    return view


def _composer(viewport: dict | None = None) -> PromptComposer:
    composer = PromptComposer(Path("prompts"), Path("templates/rules"))
    composer.set_turn_context_provider(
        lambda _inst: {"recipe": "structured", "projection": viewport or _projection(), "scene_view": _scene_view()},
    )
    return composer


def _budget_composer(projection: dict | None = None) -> PromptComposer:
    projection = projection or _projection(sources={
        "inline": [{
            "ref": "source_block:big", "text": "X" * 2000,
            "roles": ["narration"], "via": ["scene:tavern"], "conditions": [], "evidence": [], "see_also": [],
        }],
        "resolution": [], "references": [],
    })
    composer = PromptComposer(Path("prompts"), Path("templates/rules"))
    composer.set_turn_context_provider(
        lambda _inst: {"recipe": "structured", "projection": projection, "scene_view": _scene_view()},
    )
    return composer


@pytest.mark.asyncio
async def test_structured_context_excludes_legacy_channels_and_separates_trust() -> None:
    instance = _instance()
    composer = _composer()

    context = await composer.build_user_context(
        instance,
        "SYSTEM_PROMPT_SENTINEL",
        [{"id": "legacy_lore", "type": "location", "tier": "core", "name": "旧设定",
          "content": "LEGACY_LOREBOOK_SENTINEL"}],
        "我推开酒馆的门。",
        provider_name="deepseek",
        directives_text="【GM私密指令】DIRECTIVE_SENTINEL",
        world_state_text="WORLD_STATE_SENTINEL 权威世界事实",
        authoritative_events_text="AUTH_EVENT_SENTINEL 已结算结果",
        provider_capabilities=ProviderCapabilities(provider_name="test", tool_calls=False),
    )

    for expected in (
        "港镇酒馆", "书记员", "INLINE_SENTINEL", "RESOLUTION_SENTINEL",
        "RECAP_SENTINEL", "维护记录", "BACKSTORY_SENTINEL", "PIN_SENTINEL",
        "WORLD_STATE_SENTINEL", "DIRECTIVE_SENTINEL", "AUTH_EVENT_SENTINEL",
    ):
        assert expected in context
    for excluded in (
        "SYSTEM_PROMPT_SENTINEL", "LEGACY_LOREBOOK_SENTINEL", "PLOT_TRACKER_SENTINEL",
        "KEY_FACT_SENTINEL", "CONFIRMED_SENTINEL", "NODE_DESC_SENTINEL",
        "OLD_REFERENCED_SENTINEL",
    ):
        assert excluded not in context
    # The player's own section must not contain trusted directives or world truth.
    player_section = context.split("## 玩家发言", 1)[1].split("\n\n---\n\n", 1)[0]
    assert "我推开酒馆的门。" in player_section
    assert "DIRECTIVE_SENTINEL" not in player_section
    assert "WORLD_STATE_SENTINEL" not in player_section

    trace = table_chronicle.last_context_trace(instance)
    plan = trace["turn_context"]
    assert plan["recipe"] == "structured"
    assert plan["consumer"] == "main_narrative"
    by_id = {section["id"]: section for section in plan["sections"]}
    assert by_id["inline:source_block:terms"]["provenance"] == ["source_block:terms"]
    assert by_id["resolution:source_block:done"]["provenance"] == ["source_block:done"]
    assert by_id["reference_index"]["provenance"] == ["source_section:log"]
    assert by_id["player_message"]["trust"] == "untrusted_player"
    assert by_id["state"]["trust"] == "authoritative"
    assert by_id["world_state"]["trust"] == "authoritative"
    assert by_id["inline:source_block:terms"]["trust"] == "authored_source"
    assert by_id["recap"]["trust"] == "derived_memory"
    assert by_id["directives"]["trust"] == "runtime_guidance"
    reasons = {(item["id"], item["reason"]) for item in plan["omitted"]}
    assert ("source_block:secret", "condition_false") in reasons
    assert ("source_block:uncertain", "condition_unresolved") in reasons
    assert ("source_block:already", "already_presented") in reasons
    assert trace["execution"]["recipe"] == "structured"
    assert trace["execution"]["tier"] == "standard"
    assert trace["execution"]["work_type"] == "rules_action"
    assert trace["execution"]["provider_capabilities"]["limitation_codes"] == [
        "on_demand_source_reading_unavailable",
    ]
    rendered_from_trace = "".join(
        ("" if index == 0 else section["join_before"]) + section["text"]
        for index, section in enumerate(plan["sections"])
    )
    assert rendered_from_trace == context


@pytest.mark.asyncio
async def test_required_overflow_fails_closed_without_model_call_and_marks_optional_omissions(monkeypatch) -> None:
    monkeypatch.setenv("TRPG_MAX_CONTEXT_CHARS", "1200")
    instance = _instance()
    with pytest.raises(TurnContextBudgetError) as excinfo:
        await _budget_composer().build_user_context(
            instance, "SYS", [], "继续。", provider_name="deepseek",
        )
    error = excinfo.value
    assert error.error_code == error.failure_reason == "context_budget_exceeded"
    assert error.required_chars > error.max_chars == 1200
    assert set(error.recovery) >= {"increase_context_window", "manual_gm_review", "narrow_scene_focus"}
    assert classify_round_failure(error) == "context_budget_exceeded"
    message = format_failure_message(
        "en", stage="narration", failure_reason=error.failure_reason, rolled_back=True,
    )
    assert "model was not called" in message
    assert "context window" in message and "manual" in message.lower()
    assert "本轮未调用模型" in format_failure_message(
        "zh-CN", stage="narration", failure_reason=error.failure_reason, rolled_back=True,
    )

    monkeypatch.setenv("TRPG_MAX_CONTEXT_CHARS", "4000")
    large = _instance()
    narrative_notes.replace_summary(large, {"narrative": "长回顾 " * 1500})
    large.log = [
        {"round": i, "actions": [{"text": f"第{i}轮行动"}], "gm_response": f"第{i}轮回复" * 20}
        for i in range(1, 15)
    ]
    context = await _composer().build_user_context(
        large, "SYS", [], "继续。", provider_name="deepseek",
    )
    assert len(context) <= 4000
    assert "INLINE_SENTINEL" in context and "RESOLUTION_SENTINEL" in context
    trace = table_chronicle.last_context_trace(large)
    assert any(
        item["reason"] == "budget" and item["id"] in {"recap", "history", "reference_index"}
        for item in trace["turn_context"]["omitted"]
    )
    assert trace["execution"]["optional_omitted"]


@pytest.mark.asyncio
async def test_free_scene_keeps_base_scene_resources_and_all_active_resolutions() -> None:
    projection = _projection(
        active_node_ids=["tavern_commission", "smuggler_offer"],
        focused_node_ids=[],
        scene_status="free_scene",
        plot_candidate_node_ids=[],
        sources={
            "inline": [{
                "ref": "source_block:scene_scene", "text": "INLINE_FREE_SCENE 自由场景资料。",
                "roles": ["narration"], "via": ["scene:tavern"], "conditions": [], "evidence": [], "see_also": [],
            }],
            "resolution": [
                {"ref": "source_block:res_a", "text": "RES_A_SENTINEL 节点A完成条件。", "via": ["node:tavern_commission"]},
                {"ref": "source_block:res_b", "text": "RES_B_SENTINEL 节点B完成条件。", "via": ["node:smuggler_offer"]},
            ],
            "references": [],
        },
        applicability={"excluded_by_run_state": [], "unresolved_conditions": [], "presented_narration": []},
    )
    scene_view = {
        "current_nodes": [],
        "objectives": [{"id": "o1", "name": "自由探索", "status": "active"}],
        "possible_next_nodes": [],
    }
    composer = PromptComposer(Path("prompts"), Path("templates/rules"))
    composer.set_turn_context_provider(
        lambda _inst: {"recipe": "structured", "projection": projection, "scene_view": scene_view},
    )
    instance = _instance()

    context = await composer.build_user_context(instance, "SYS", [], "去码头看看。", provider_name="deepseek")

    assert "港镇酒馆" in context and "书记员" in context
    assert "INLINE_FREE_SCENE" in context
    assert "RES_A_SENTINEL" in context and "RES_B_SENTINEL" in context
    assert "自由场面" in context
    trace = table_chronicle.last_context_trace(instance)
    ids = [section["id"] for section in trace["turn_context"]["sections"]]
    assert "inline:source_block:scene_scene" in ids
    assert "resolution:source_block:res_a" in ids and "resolution:source_block:res_b" in ids
    assert "scene_reminder" not in ids  # free scene has no active focus node to remind
    assert trace["execution"]["work_type"] == "multi_task_progress"


@pytest.mark.asyncio
async def test_tiers_share_one_plan_and_never_silently_upgrade(monkeypatch) -> None:
    monkeypatch.delenv("TRPG_TURN_EXECUTION_TIER", raising=False)
    instance = _instance()
    composer = _composer()
    capabilities = ProviderCapabilities(provider_name="declared", tool_calls=True, on_demand_source_reading=True, limitation_codes=())
    rendered: dict[str, str] = {}
    profiles: dict[str, dict] = {}
    for tier in ("economy", "standard", "enhanced"):
        rendered[tier] = await composer.build_user_context(
            instance, "SYS", [], "推进。", provider_name="deepseek",
            provider_capabilities=capabilities, execution_tier=tier,
        )
        trace = table_chronicle.last_context_trace(instance)
        assert trace["execution"]["tier"] == tier
        assert trace["execution"]["silent_tier_upgrade"] is False
        profiles[tier] = trace["execution"]["work_profile"]
    assert rendered["economy"] == rendered["standard"] == rendered["enhanced"]
    assert profiles["economy"]["max_model_calls"] <= profiles["standard"]["max_model_calls"] <= profiles["enhanced"]["max_model_calls"]
    assert profiles["economy"]["max_source_reads"] <= profiles["standard"]["max_source_reads"] <= profiles["enhanced"]["max_source_reads"]
    assert profiles["economy"]["max_input_tokens"] < profiles["standard"]["max_input_tokens"] < profiles["enhanced"]["max_input_tokens"]

    # Stable prefix: changing only the player's message keeps earlier blocks identical.
    second = _instance()
    second_ctx = await composer.build_user_context(
        second, "SYS", [], "停下。", provider_name="deepseek",
        provider_capabilities=capabilities, execution_tier="economy",
    )
    cutoff = "## 玩家发言"
    assert rendered["economy"].split(cutoff)[0] == second_ctx.split(cutoff)[0]
    assert rendered["economy"].split(cutoff)[0].count("INLINE_SENTINEL") == 1

    # Unrelated legacy state (plot tracker) cannot change the structured prefix.
    second.plot_tracker.apply_update(
        {"quests": [{"title": "UNRELATED_PLOT_UPDATE", "status": "completed"}]}, round_number=9,
    )
    again = await composer.build_user_context(
        second, "SYS", [], "停下。", provider_name="deepseek",
        provider_capabilities=capabilities, execution_tier="economy",
    )
    assert again == second_ctx


@pytest.mark.asyncio
async def test_legacy_and_structured_recipes_do_not_stack() -> None:
    instance = _instance()
    legacy = PromptComposer(Path("prompts"), Path("templates/rules"))
    legacy_ctx = await legacy.build_user_context(
        instance, "SYS",
        [{"id": "legacy_lore", "type": "location", "tier": "core", "name": "旧设定",
          "content": "LEGACY_LOREBOOK_SENTINEL"}],
        "继续。", provider_name="deepseek",
    )
    assert "LEGACY_LOREBOOK_SENTINEL" in legacy_ctx
    assert "INLINE_SENTINEL" not in legacy_ctx
    legacy_trace = table_chronicle.last_context_trace(instance)
    assert legacy_trace["turn_context"]["recipe"] == "legacy"

    structured_ctx = await _composer().build_user_context(
        instance, "SYS",
        [{"id": "legacy_lore", "type": "location", "tier": "core", "name": "旧设定",
          "content": "LEGACY_LOREBOOK_SENTINEL"}],
        "继续。", provider_name="deepseek",
    )
    assert "INLINE_SENTINEL" in structured_ctx
    assert "LEGACY_LOREBOOK_SENTINEL" not in structured_ctx
    trace = table_chronicle.last_context_trace(instance)
    assert trace["turn_context"]["recipe"] == "structured"
    assert trace["lorebook_injected"] == []
    assert trace["execution"]["lorebook_ignored"] == 1


@pytest.mark.asyncio
async def test_same_source_block_text_appears_once_with_multiple_roles() -> None:
    projection = _projection(sources={
        "inline": [
            {"ref": "source_block:same", "text": "DUP_BLOCK_SENTINEL 同一块。", "roles": ["narration"],
             "via": ["scene:tavern"], "conditions": [], "evidence": [], "see_also": []},
        ],
        "resolution": [
            {"ref": "source_block:same", "text": "DUP_BLOCK_SENTINEL 同一块。", "via": ["node:tavern_commission"]},
            {"ref": "source_block:other", "text": "OTHER_RES_SENTINEL 另一块。", "via": ["node:tavern_commission"]},
        ],
        "references": [],
    })
    composer = _composer(projection)
    context = await composer.build_user_context(_instance(), "SYS", [], "继续。", provider_name="deepseek")
    assert context.count("DUP_BLOCK_SENTINEL") == 1
    assert "OTHER_RES_SENTINEL" in context


@pytest.mark.asyncio
async def test_structured_plan_errors_are_fail_closed() -> None:
    instance = _instance()
    composer = PromptComposer(Path("prompts"), Path("templates/rules"))
    composer.set_turn_context_provider(
        lambda _inst: {"recipe": "structured", "projection": None, "scene_view": _scene_view()},
    )
    with pytest.raises(ValueError):
        await composer.build_user_context(instance, "SYS", [], "继续。", provider_name="deepseek")
    composer.set_turn_context_provider(
        lambda _inst: {
            "recipe": "structured", "projection": None,
            "scene_view": _scene_view(), "error_code": "scene_projection_budget",
        },
    )
    with pytest.raises(TurnContextBudgetError):
        await composer.build_user_context(instance, "SYS", [], "继续。", provider_name="deepseek")
    # Legacy state is untouched: the failed structured builds did not call or
    # mutate any authoritative state.
    before = copy.deepcopy(instance.to_dict())
    await _composer().build_user_context(instance, "SYS", [], "继续。", provider_name="deepseek")
    assert instance.to_dict() == before
