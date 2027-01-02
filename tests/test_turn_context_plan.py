"""R3a-1: legacy context is wrapped into a TurnContextPlan without changing bytes."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import economy_state, narrative_notes, table_chronicle
from src.engine.plot_tracker import PlotTracker
from src.llm.context_builder import build_context, build_player_safe_context, lore_entry_projection
from src.llm.turn_context import (
    MAIN_NARRATIVE,
    TurnContextPlan,
    TurnContextSection,
    build_legacy_plan,
    render_turn_context_plan,
    validate_turn_context_plan,
)

_GOLDEN_PATH = Path(__file__).parent / "fixtures" / "turn_context_legacy_golden.json"


class GoldenInstance:
    game_key = ("web", "golden", "bot")
    language = "zh-CN"
    world_name = "潮汐镇"
    world_id = ""
    rule_id = ""
    run_id = "run-golden"
    away_players = set()

    def __init__(self):
        self.modules = {}
        self.log = []
        self.plot_tracker = PlotTracker()
        self.action_queue = []

    @property
    def players(self):
        return {
            "p1": {
                "character_name": "艾琳",
                "character_sheet": {"hp": 10, "max_hp": 10},
            },
        }

    def to_llm_view(self):
        return {
            "world_name": "潮汐镇",
            "round_number": 7,
            "scene": "码头",
            "players": {
                "p1": {
                    "character_name": "艾琳",
                    "character_sheet": {"hp": 10, "max_hp": 10},
                },
            },
        }


def _golden_instance() -> GoldenInstance:
    inst = GoldenInstance()
    inst.log = [
        {
            "round": i,
            "actions": [{"text": f"行动{i}：检查码头边的木箱。"}],
            "gm_response": f"第{i}轮：潮水拍打木桩，箱盖下露出半截绳索。",
            "state_changes": ["hp:-1"] if i == 5 else [],
        }
        for i in range(1, 7)
    ]
    inst.plot_tracker.apply_update(
        {"quests": [{"title": "寻找失踪的守塔人", "status": "active"}]},
        round_number=7,
    )
    inst.plot_tracker.apply_update(
        {"quests": [{"title": "归还借来的钥匙", "status": "completed"}]},
        round_number=6,
    )
    narrative_notes.replace_scene(inst, "码头")
    narrative_notes.replace_game_time(inst, "黄昏")
    narrative_notes.replace_summary(inst, {"narrative": "队伍在码头找到了半截绳索，决定去灯塔看看。"})
    narrative_notes.replace_key_facts(inst, [
        {"content": "码头的木箱被人为撬开。"},
        {"content": "绳索上沾着灯油。"},
    ])
    narrative_notes.replace_confirmed_items(inst, ["守塔人已经三天没有回港。", "船夫拒绝在夜里出海。"])
    table_chronicle.set_party_backstory(inst, text="艾琳来自北港，曾与守塔人共事。", updated_by="gm")
    table_chronicle.add_pin(inst, text="玩家坚持不伤害码头上的醉汉。", round_num=4)
    economy_state.replace_state(inst, {
        "outcomes": [{
            "proposal_id": "pay-declined",
            "kind": "payment",
            "payer_uid": "p1",
            "recipient_uid": "boatman",
            "amount": 12,
            "reason": "夜航船费",
            "status": "declined",
            "effects_status": "discarded",
            "visibility": "party",
            "round": 6,
        }],
        "proposals": [{
            "id": "pay-pending",
            "kind": "payment",
            "payer_uid": "p1",
            "recipient_uid": "innkeeper",
            "amount": 5,
            "reason": "住宿费",
            "status": "pending",
            "visibility": "party",
            "round": 7,
        }],
    })
    return inst


_GOLDEN_LOREBOOK = [
    {
        "id": "harbor_rumor",
        "type": "location",
        "tier": "core",
        "name": "码头传闻",
        "content": "夜里有人看见无灯的船靠岸。",
    },
    {
        "id": "gm_secret_lamp",
        "type": "other",
        "tier": "background",
        "name": "灯油真相",
        "content": "守塔人把灯油卖给了走私船。",
        "visible_to": [],
    },
]

_GOLDEN_KWARGS = {
    "gm_prompt_filled": "你是测试 GM 的系统提示词。",
    "lorebook_entries": _GOLDEN_LOREBOOK,
    "player_message": "我提着灯走向码头尽头。",
    "provider_name": "deepseek",
    "directives_text": "【GM私密指令】\n- 让船夫保持沉默。",
    "overreach_text": "[越界提醒]\n不要替玩家决定行动。",
    "world_state_text": "【世界状态】\n码头：黄昏，潮水上涨。",
    "world_legality_text": "【世界合法性】\n准许登船。",
    "world_events_text": "【世界事件】\n灯塔仍未点亮。",
    "authoritative_events_text": "【已结算战斗事实】\n[]",
}


def _reconstruct_from_trace(trace: dict) -> str:
    sections = trace["turn_context"]["sections"]
    return "".join(
        ("" if index == 0 else section["join_before"]) + section["text"]
        for index, section in enumerate(sections)
    )


def _section(section_id: str = "state", **overrides) -> TurnContextSection:
    values = {
        "id": section_id,
        "kind": "run_state",
        "trust": "authoritative",
        "requirement": "required",
        "consumer": MAIN_NARRATIVE,
        "text": "STATE",
        "budget_chars": 100,
        "provenance": (),
        "overflow": "shrink",
    }
    values.update(overrides)
    return TurnContextSection(**values)


def test_legacy_plan_marks_emptied_and_trimmed_sections() -> None:
    plan = build_legacy_plan(
        part_ids=["summary", "player_message"],
        parts=["", "PLAYER"],
        original_chars=[80, len("PLAYER")],
        budgets=[100, 1000],
        trimmed=["dropped_lore"],
        max_total=1000,
        reminder="REMINDER",
    )

    assert render_turn_context_plan(plan) == "\n\n---\n\nPLAYER\n\nREMINDER"
    assert plan.sections[0].omitted_reason == "overflow_shrink"
    assert plan.sections[0].overflow_applied == "shrink"
    assert {"id": "summary", "kind": "recap", "reason": "overflow_shrink"} in plan.omitted
    assert {"id": "dropped_lore", "kind": "lorebook_entry", "reason": "budget"} in plan.omitted
    assert plan.sections[-1].id == "scene_reminder"
    assert plan.sections[-1].join_before == "\n\n"


def test_renderer_joins_sections_and_supports_structured_recipe() -> None:
    plan = TurnContextPlan(
        consumer="completion",
        recipe="structured",
        sections=(
            _section(
                "scene", kind="scene", trust="authored_source", requirement="required",
                consumer="completion", text="SCENE", overflow="fail",
            ),
            _section(
                "resolution", kind="player_input", trust="authoritative",
                requirement="required", consumer="completion", text="RESOLUTION",
                provenance=("source_block:quest_terms",),
            ),
            _section(
                "reminder", kind="scene_reminder", trust="runtime_guidance",
                consumer="completion", text="REMINDER", join_before="\n\n",
            ),
        ),
    )

    rendered = render_turn_context_plan(plan)

    assert rendered == "SCENE\n\n---\n\nRESOLUTION\n\nREMINDER"


@pytest.mark.parametrize(
    "section_overrides",
    [
        {"trust": "guessed"},
        {"requirement": "maybe"},
        {"overflow": "truncate"},
        {"kind": "made_up"},
        {"consumer": "npc_dialogue"},
        {"budget_chars": -1},
    ],
)
def test_plan_validation_fails_closed_on_invalid_section_fields(section_overrides) -> None:
    plan = TurnContextPlan(
        consumer=MAIN_NARRATIVE,
        recipe="legacy",
        sections=(_section(**section_overrides),),
    )
    with pytest.raises(ValueError):
        validate_turn_context_plan(plan)


def test_plan_validation_rejects_unknown_plan_fields_and_duplicate_ids() -> None:
    with pytest.raises(ValueError):
        validate_turn_context_plan(TurnContextPlan(consumer="unknown", recipe="legacy", sections=()))
    with pytest.raises(ValueError):
        validate_turn_context_plan(TurnContextPlan(consumer=MAIN_NARRATIVE, recipe="unknown"))
    duplicate = TurnContextPlan(
        consumer=MAIN_NARRATIVE,
        recipe="legacy",
        sections=(_section("state"), _section("state")),
    )
    with pytest.raises(ValueError):
        validate_turn_context_plan(duplicate)


@pytest.mark.asyncio
async def test_legacy_context_matches_pre_refactor_golden_and_plan_trace() -> None:
    fixture = json.loads(_GOLDEN_PATH.read_text(encoding="utf-8"))
    instance = _golden_instance()

    context = await build_context(instance, **_GOLDEN_KWARGS)

    assert context == fixture["context"]
    trace = table_chronicle.last_context_trace(instance)
    assert trace is not None
    assert trace["sections"] == fixture["legacy_sections"]
    assert trace["lorebook_injected"] == fixture["lorebook_injected"]
    assert trace["lorebook_trimmed"] == fixture["lorebook_trimmed"]
    assert trace["history_rounds"] == fixture["history_rounds"]
    assert trace["total_log_rounds"] == fixture["total_log_rounds"]
    plan_trace = trace["turn_context"]
    assert plan_trace["schema_version"] == 1
    assert plan_trace["consumer"] == "main_narrative"
    assert plan_trace["recipe"] == "legacy"
    assert [section["id"] for section in plan_trace["sections"]] == [
        "lorebook",
        "summary",
        "confirmed",
        "party_backstory",
        "pinned_memories",
        "history",
        "plot",
        "state",
        "economy",
        "player_message",
        "directives",
        "overreach",
        "world_state",
        "world_legality",
        "world_events",
        "authoritative_events",
    ]
    by_id = {section["id"]: section for section in plan_trace["sections"]}
    assert by_id["lorebook"]["trust"] == "authored_source"
    assert by_id["lorebook"]["requirement"] == "optional"
    assert by_id["state"]["trust"] == "authoritative"
    assert by_id["state"]["requirement"] == "required"
    assert by_id["player_message"]["trust"] == "untrusted_player"
    assert by_id["player_message"]["requirement"] == "required"
    assert by_id["directives"]["trust"] == "runtime_guidance"
    assert by_id["summary"]["trust"] == "derived_memory"
    assert by_id["state"]["budget_chars"] == int(trace["max_chars"] * 0.12)
    assert all(section["consumer"] == "main_narrative" for section in plan_trace["sections"])
    assert all(isinstance(section["text"], str) for section in plan_trace["sections"])
    assert all(section["provenance"] == [] for section in plan_trace["sections"])
    assert _reconstruct_from_trace(trace) == context
    assert trace["total_chars"] == len(context)


@pytest.mark.asyncio
async def test_plan_trace_records_lorebook_budget_omission() -> None:
    instance = GoldenInstance()
    kept = {"id": "kept", "type": "other", "tier": "core", "name": "短条目", "content": "保留。"}
    dropped = {"id": "dropped", "type": "other", "tier": "core", "name": "长条目", "content": "不应进入。" * 100}
    budget = len(lore_entry_projection(kept)) + 1

    context = await build_context(
        instance,
        gm_prompt_filled="你是测试 GM。",
        lorebook_entries=[kept, dropped],
        player_message="继续。",
        provider_name="deepseek",
        lorebook_budget=budget,
    )

    trace = table_chronicle.last_context_trace(instance)
    plan_trace = trace["turn_context"]
    lore = next(section for section in plan_trace["sections"] if section["id"] == "lorebook")
    assert lore["budget_chars"] == budget
    assert "kept" in lore["text"] and "dropped" not in lore["text"]
    assert {"id": "dropped", "kind": "lorebook_entry", "reason": "budget"} in plan_trace["omitted"]
    assert trace["lorebook_trimmed"] == ["dropped"]
    assert _reconstruct_from_trace(trace) == context


@pytest.mark.asyncio
async def test_plan_trace_marks_shrunk_sections_under_overflow(monkeypatch) -> None:
    monkeypatch.setenv("TRPG_MAX_CONTEXT_CHARS", "3000")
    instance = GoldenInstance()
    narrative_notes.replace_confirmed_items(instance, [f"已确认事项{i}" * 20 for i in range(200)])
    instance.log = [
        {
            "round": i,
            "actions": [{"text": f"行动 {i}：前往村口寻找线索。"}],
            "gm_response": f"第{i}轮 GM 回复：你沿小路走去，夜色中传来低语。" * 3,
        }
        for i in range(1, 31)
    ]

    context = await build_context(
        instance,
        gm_prompt_filled="你是测试 GM，负责推动剧情。" * 30,
        lorebook_entries=[
            {"type": "location", "name": f"地点{i}", "content": "旧祠深处埋着石碑。" * 20}
            for i in range(1, 60)
        ],
        player_message="我" * 1500,
        provider_name="deepseek",
    )

    trace = table_chronicle.last_context_trace(instance)
    plan_trace = trace["turn_context"]
    shrunk = [section for section in plan_trace["sections"] if section["overflow_applied"] == "shrink"]
    assert shrunk
    assert any(section["id"] in {"history", "confirmed"} for section in shrunk)
    assert all(section["overflow"] == "shrink" for section in shrunk)
    assert len(context) <= 3000
    assert _reconstruct_from_trace(trace) == context


@pytest.mark.asyncio
async def test_section_order_is_stable_when_only_player_message_changes() -> None:
    first = _golden_instance()
    second = _golden_instance()
    first_ctx = await build_context(first, **{**_GOLDEN_KWARGS, "player_message": "我举起灯。"})
    second_ctx = await build_context(second, **{**_GOLDEN_KWARGS, "player_message": "我放下灯。"})

    first_trace = table_chronicle.last_context_trace(first)
    second_trace = table_chronicle.last_context_trace(second)
    first_ids = [section["id"] for section in first_trace["turn_context"]["sections"]]
    second_ids = [section["id"] for section in second_trace["turn_context"]["sections"]]
    assert first_ids == second_ids
    # The stable prefix before the player block stays identical; only the
    # volatile player block differs.
    cutoff = "【玩家发言】"
    assert first_ctx.split(cutoff)[0] == second_ctx.split(cutoff)[0]
    assert first_ctx != second_ctx


@pytest.mark.asyncio
async def test_gm_trace_text_stays_gm_only_and_player_safe_context_is_unchanged() -> None:
    instance = GameInstance(game_key=("test", "turn-context", "bot"), language="zh-CN")
    instance.put_player("alice", {"character_name": "Alice", "character_sheet": {}})
    entries = [
        {
            "id": "gm_secret",
            "type": "other",
            "tier": "core",
            "name": "幕后真相",
            "content": "GM_ONLY_SECRET",
            "visible_to": [],
        },
        {
            "id": "public_note",
            "type": "location",
            "tier": "core",
            "name": "镇口告示",
            "content": "PUBLIC_NOTE",
            "visible_to": ["party"],
        },
    ]

    gm_context = await build_context(instance, "GM", entries, "我看看告示。")
    assert "GM_ONLY_SECRET" in gm_context
    trace = table_chronicle.last_context_trace(instance)
    assert trace is not None
    assert "GM_ONLY_SECRET" in json.dumps(trace, ensure_ascii=False)

    player_projection = table_chronicle.projection(instance, is_gm=False)
    assert player_projection["has_context_trace"] is False
    assert "GM_ONLY_SECRET" not in json.dumps(player_projection, ensure_ascii=False)
    before = copy.deepcopy(trace)

    safe_context = await build_player_safe_context(
        instance, "GM rules", entries, "告示上写了什么？", "alice", provider_name="deepseek",
    )
    assert "GM_ONLY_SECRET" not in safe_context
    assert "PUBLIC_NOTE" in safe_context
    assert table_chronicle.last_context_trace(instance) == before
