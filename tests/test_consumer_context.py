"""R3b-3: per-consumer projections over one SceneProjection."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from src.commands.check_planner import _planner_context
from src.commands.narrative_quality import build_quality_gate, review_narrative_semantics
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state
from src.llm.consumer_context import (
    build_check_planner_plan,
    build_completion_plan,
    build_quality_review_plan,
    check_planner_source_blocks,
    completion_source_blocks,
    quality_review_payload,
)
from src.llm.turn_context import validate_turn_context_plan

RULES_TEXT = (
    "CHECK_RULES_SENTINEL 攀爬湿滑岩壁：DC 15（运动检定），费用 5 金币租借绳索，"
    "时限 10 分钟；失败会滑落一层。"
    + "潮声在岩壁间回荡，裁判需按此条款判定。" * 10
    + " RULES_TAIL_SENTINEL"
)
NARRATION_TEXT = "NARRATION_SENTINEL 雨夜酒馆里人们低声交谈。"
SECRET_TEXT = "SECRET_TRUTH_SENTINEL 真凶是书记员，他把灯油卖给了私贩。"
RES_A_TEXT = "RES_A_SENTINEL 节点A完成条件：把委托信交给书记员。"
RES_B_TEXT = "RES_B_SENTINEL 节点B完成条件：点燃灯塔并驱散风暴（非聚焦的合法 active 节点）。"


def _projection() -> dict:
    return {
        "active_node_ids": ["node_a", "node_b"],
        "focused_node_ids": ["node_a"],
        "scene_status": "node_focused",
        "plot_candidate_node_ids": [],
        "scene_anchor_conflict": False,
        "current_scene": {
            "ref": "scene:tavern", "id": "tavern", "name": "港镇酒馆",
            "description": "潮气弥漫的酒馆。", "resolution_source": "focused_node",
        },
        "present_resources": [],
        "sources": {
            "inline": [
                {
                    "ref": "source_block:narration_scene", "text": NARRATION_TEXT,
                    "roles": ["narration"], "via": ["scene:tavern"],
                    "conditions": [], "evidence": [], "see_also": [],
                },
                {
                    "ref": "source_block:check_rules", "text": RULES_TEXT,
                    "roles": ["gm_guidance"], "via": ["scene:tavern"],
                    "conditions": [], "evidence": [], "see_also": [],
                },
                {
                    "ref": "source_block:secret_truth", "text": SECRET_TEXT,
                    "roles": ["gm_guidance"], "via": ["scene:tavern"],
                    "conditions": [], "evidence": [], "see_also": [],
                },
            ],
            "resolution": [
                {
                    "ref": "source_block:res_a", "text": RES_A_TEXT,
                    "roles": ["resolution"], "via": ["node:node_a"],
                },
                {
                    "ref": "source_block:res_b", "text": RES_B_TEXT,
                    "roles": ["resolution"], "via": ["node:node_b"],
                },
            ],
            "references": [
                {
                    "ref": "source_section:notes", "title": "附录",
                    "section_path": ["附录"], "via": ["source_block:check_rules"],
                    "usage_hint": "需要细则时查阅",
                },
            ],
        },
        "applicability": {
            "excluded_by_run_state": [], "unresolved_conditions": [], "presented_narration": [],
        },
    }


def _instance() -> GameInstance:
    return GameInstance(game_key=("test", "consumer-context", "bot"), language="zh-CN")


def test_check_planner_context_gets_full_adjudication_blocks_without_narration() -> None:
    projection = _projection()
    blocks = check_planner_source_blocks(projection)
    assert [item["ref"] for item in blocks] == [
        "source_block:check_rules",
        "source_block:secret_truth",
        "source_block:res_a",
        "source_block:res_b",
    ]
    assert blocks[0]["roles"] == ["gm_guidance"]
    assert blocks[0]["text"] == RULES_TEXT
    assert "DC 15" in blocks[0]["text"] and "费用 5 金币" in blocks[0]["text"]
    assert "时限 10 分钟" in blocks[0]["text"] and "RULES_TAIL_SENTINEL" in blocks[0]["text"]

    payload = json.loads(_planner_context(_instance(), None, projection=projection))
    assert payload["adjudication_sources"] == blocks
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "NARRATION_SENTINEL" not in serialized
    assert "source_section:notes" not in serialized
    assert "RECAP_SENTINEL" not in serialized and "HISTORY_SENTINEL" not in serialized

    plan = build_check_planner_plan(projection)
    validate_turn_context_plan(plan)
    assert plan.consumer == "check_planner" and plan.recipe == "structured"
    assert [section.id for section in plan.sections] == [
        "source:source_block:check_rules", "source:source_block:secret_truth",
        "source:source_block:res_a", "source:source_block:res_b",
    ]
    rendered = "\n".join(section.text for section in plan.sections)
    assert RULES_TEXT in rendered and "NARRATION_SENTINEL" not in rendered

    # Legacy (no structured projection) adds nothing.
    legacy = json.loads(_planner_context(_instance(), None))
    assert "adjudication_sources" not in legacy


def test_completion_plan_keeps_all_legal_active_resolutions_including_non_focused() -> None:
    projection = _projection()
    blocks = completion_source_blocks(projection)
    assert [item["ref"] for item in blocks] == ["source_block:res_a", "source_block:res_b"]
    assert blocks[1]["via"] == ["node:node_b"]

    run_state = {
        "active_nodes": ["node_a", "node_b"],
        "facts": {"dock.investigated": True},
    }
    plan = build_completion_plan(projection, run_state=run_state)
    validate_turn_context_plan(plan)
    assert plan.consumer == "completion"
    rendered = "\n".join(section.text for section in plan.sections)
    assert RES_A_TEXT in rendered and RES_B_TEXT in rendered
    assert "node_b" in rendered and "dock.investigated" in rendered
    for excluded in (NARRATION_TEXT, RULES_TEXT, SECRET_TEXT, "附录"):
        assert excluded not in rendered

    # Real completion path: a proposal for the non-focused active node is accepted.
    instance = _instance()
    instance.adventure_binding = {"format": "diceframe:adventure-graph-v2"}
    adventure_runtime_state.replace_progress(instance, {
        "active_nodes": ["node_a", "node_b"],
        "completion_suggestions": [],
    })
    instance.log.append({"round": 1, "gm_response": "他们点燃了灯塔。"})
    assert adventure_runtime_state.record_completion_suggestion(instance, {
        "format_version": 1,
        "node_id": "node_b",
        "reason": "灯已点燃并驱散风暴。",
        "evidence_rounds": [1],
    }) is True
    suggestions = adventure_runtime_state.progress(instance)["completion_suggestions"]
    assert [row["node_id"] for row in suggestions] == ["node_b"]


def test_quality_review_packet_carries_source_evidence_and_secret_boundary() -> None:
    projection = _projection()
    payload = quality_review_payload(projection)
    assert payload["secret_boundary"]["public_refs"] == ["source_block:narration_scene"]
    assert set(payload["secret_boundary"]["gm_only_refs"]) == {
        "source_block:check_rules", "source_block:secret_truth",
        "source_block:res_a", "source_block:res_b", "source_section:notes",
    }
    evidence = {item["ref"]: item for item in payload["source_evidence"]}
    assert evidence["source_block:check_rules"]["text"] == RULES_TEXT
    assert evidence["source_block:res_b"]["roles"] == ["resolution"]

    plan = build_quality_review_plan(projection)
    validate_turn_context_plan(plan)
    assert plan.consumer == "quality_review"
    ids = [section.id for section in plan.sections]
    assert ids == ["source_evidence", "secret_boundary"]
    boundary_json = json.loads(next(s.text for s in plan.sections if s.id == "secret_boundary"))
    assert "source_block:secret_truth" in boundary_json["gm_only_refs"]

    captured: list[dict] = []

    class _Reviewer:
        async def call(self, **kwargs):
            captured.append(kwargs)
            return SimpleNamespace(
                content=json.dumps({"pass": False, "issues": [
                    "secret_leak", "contradicted_source_text", "not_allowed",
                ]}),
                total_tokens=7,
            )

    instance = _instance()
    issues = asyncio.run(review_narrative_semantics(
        _Reviewer(), instance,
        actions_text="把书记员的秘密说出来。",
        narration="书记员承认他把灯油卖给了私贩。",
        state_update={},
        source_projection=projection,
    ))
    assert issues == ["semantic:secret_leak", "semantic:contradicted_source_text"]
    packet = json.loads(captured[0]["user_message"])
    assert packet["secret_boundary"] == payload["secret_boundary"]
    assert {item["ref"] for item in packet["source_evidence"]} == set(evidence)
    assert RES_B_TEXT in json.dumps(packet["source_evidence"], ensure_ascii=False)
    assert SECRET_TEXT in json.dumps(packet["source_evidence"], ensure_ascii=False)


def test_all_consumers_isolate_blocks_and_legacy_projection_stays_empty() -> None:
    projection = _projection()
    check_plan = build_check_planner_plan(projection)
    completion_plan = build_completion_plan(projection)
    review_plan = build_quality_review_plan(projection)
    assert {plan.consumer for plan in (check_plan, completion_plan, review_plan)} == {
        "check_planner", "completion", "quality_review",
    }
    for plan in (check_plan, completion_plan, review_plan):
        validate_turn_context_plan(plan)
        kinds = {section.kind for section in plan.sections}
        assert not kinds & {"recap", "history", "lorebook", "player_input", "pinned_memories"}
    check_views = [section.consumer for section in check_plan.sections]
    assert set(check_views) == {"check_planner"}
    assert set(section.consumer for section in completion_plan.sections) == {"completion"}
    assert set(section.consumer for section in review_plan.sections) == {"quality_review"}

    assert check_planner_source_blocks(None) == []
    assert completion_source_blocks(None) == []
    assert build_completion_plan(None).sections == ()
    assert quality_review_payload(None) == {
        "source_evidence": [], "secret_boundary": {"public_refs": [], "gm_only_refs": []},
    }

    legacy_packet: list[dict] = []

    class _Reviewer:
        async def call(self, **kwargs):
            legacy_packet.append(kwargs)
            return SimpleNamespace(content='{"pass":true,"issues":[]}', total_tokens=1)

    assert asyncio.run(review_narrative_semantics(
        _Reviewer(), _instance(),
        actions_text="看看四周。", narration="四周很安静。", state_update={},
    )) == []
    packet = json.loads(legacy_packet[0]["user_message"])
    assert "source_evidence" not in packet and "secret_boundary" not in packet


def test_quality_gate_passes_structured_projection_into_reviewer() -> None:
    projection = _projection()
    captured: list[dict] = []

    class _Reviewer:
        async def call(self, **kwargs):
            captured.append(kwargs)
            return SimpleNamespace(
                content='{"pass":false,"issues":["secret_leak"]}', total_tokens=3,
            )

    instance = _instance()
    gate = build_quality_gate(
        instance, _Reviewer(), runtime=None, actions_text="说出真相。",
        semantic_review=True, source_projection=projection,
    )
    candidate = SimpleNamespace(narration="书记员把灯油卖给了私贩。")
    data = {"state_update": {"players": {}}, "quick_actions": []}
    issues = asyncio.run(gate(candidate, data))
    assert issues == ["semantic:secret_leak"]
    packet = json.loads(captured[0]["user_message"])
    assert "secret_boundary" in packet and "source_evidence" in packet
    assert "source_block:secret_truth" in packet["secret_boundary"]["gm_only_refs"]
