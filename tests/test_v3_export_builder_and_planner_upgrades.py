"""Tests covering RFC 5987 downloads, D&D 2024 builder issue clarity, planner world mutations, and tolerant NDJSON story parsing."""

from __future__ import annotations

import json
from types import SimpleNamespace
from urllib.parse import unquote

import pytest

from src.engine import module_hooks
import src.engine.modules.narrative_notes  # noqa: F401
import src.engine.modules.world_reports  # noqa: F401
from src.engine.game_instance import GameInstance
from src.commands.state_mutation_settlement import apply_planned_state_mutations
from src.engine.state_mutation_legality import (
    collect_planned_memory_notes,
    format_state_mutations_block,
)
from src.engine.story import StoryFormatError, parse_story, story_text
from src.rulesets.dnd2024 import Dnd2024Runtime
from src.rulesets.dnd2024.character.authoring.evaluate import issue_from_validation_error
from src.webui.routes._common import content_disposition_attachment


def test_content_disposition_attachment_encodes_utf8_and_sanitizes_ascii_fallback():
    header = content_disposition_attachment("测试角色_card_178.json", fallback="characters.json")
    assert header.startswith('attachment; filename="')
    assert "filename*=UTF-8''" in header
    ascii_part = header.split('filename="', 1)[1].split('"', 1)[0]
    assert ascii_part.isascii()
    assert ascii_part.endswith(".json")
    utf8_part = header.split("filename*=UTF-8''", 1)[1]
    assert unquote(utf8_part) == "测试角色_card_178.json"

    # Pure Chinese filename without ASCII characters falls back to fallback stem
    pure_zh = content_disposition_attachment("幽暗地城.zip", fallback="adventure.zip")
    ascii_zh = pure_zh.split('filename="', 1)[1].split('"', 1)[0]
    assert ascii_zh == "adventure.zip"
    assert unquote(pure_zh.split("filename*=UTF-8''", 1)[1]) == "幽暗地城.zip"

    # Path traversal and header injection characters are stripped
    evil = content_disposition_attachment('../../evil\r\n"name.json', fallback="card.json")
    assert "\r" not in evil and "\n" not in evil and ".." not in evil


def test_dnd2024_builder_validation_issues_include_specific_field_and_localized_copy():
    issue_name = issue_from_validation_error("character name is required", "zh-CN")
    assert issue_name.field == "name"
    assert "名称" in issue_name.message

    issue_skills = issue_from_validation_error("class requires exactly 2 skill choices", "zh-CN")
    assert issue_skills.field == "class_skill_refs"
    assert "2" in issue_skills.message

    issue_bonus = issue_from_validation_error(
        "background ability bonuses must be +2/+1 or +1/+1/+1", "en",
    )
    assert issue_bonus.field == "background_ability_bonuses"
    assert "+2/+1" in issue_bonus.message

    issue_style_class = issue_from_validation_error(
        "class_feature_feat_choices is not available to this class", "zh-CN",
    )
    assert issue_style_class.field == "class_feature_feat_choices"
    assert "当前职业没有战斗风格可选" in issue_style_class.message
    issue_style_class_en = issue_from_validation_error(
        "class_feature_feat_choices is not available to this class", "en",
    )
    assert "does not have a fighting style" in issue_style_class_en.message

    issue_style_invalid = issue_from_validation_error(
        "fighting style feat choice is not an available fighting style: feat:grappler", "zh-CN",
    )
    assert issue_style_invalid.field == "class_feature_feat_choices"
    assert "所选战斗风格不可用" in issue_style_invalid.message

    rt = Dnd2024Runtime()
    fake_rule = SimpleNamespace(rule_id="dnd2024_srd", template={"runtime": {"id": rt.runtime_id}})
    plan = rt.workbench_plan(fake_rule, {"mode": "creation", "target_level": 1, "draft": {"locale": "zh-CN"}})
    assert plan["ok"] is True, plan
    plan_data = plan["result"]
    evaluated = rt.workbench_evaluate(
        fake_rule,
        {
            "plan_id": plan_data["plan_id"],
            "draft_revision": 1,
            "draft": {"locale": "zh-CN"},
        },
    )
    assert evaluated["ok"] is True, evaluated
    eval_data = evaluated["result"]
    assert eval_data["readiness"] == "incomplete"
    issues = eval_data["issues"]
    assert len(issues) >= 5
    # Every issue carries an explicit target field and distinct actionable message
    assert all(iss.get("field") for iss in issues)
    messages = [iss["message"] for iss in issues]
    assert len(set(messages)) == len(messages)
    assert any(iss["field"] == "name" for iss in issues)
    assert any(iss["field"] == "class_ref" for iss in issues)


def test_planned_world_state_mutations_apply_scene_quest_npc_and_memory():
    inst = GameInstance(game_key=("web", "test_world_mut", "bot"))
    receipts = apply_planned_state_mutations(
        inst,
        [
            {"kind": "scene_change", "scene": "迷雾酒馆二楼"},
            {
                "kind": "quest_update",
                "quest_name": "寻找失踪的钟表匠",
                "quest_status": "active",
                "quest_description": "打听老佩里的去向",
            },
            {
                "kind": "npc_upsert",
                "npc_name": "老佩里",
                "npc_relation": "neutral",
                "npc_description": "古怪的钟表铺老板",
            },
            {
                "kind": "memory_note",
                "memory_content": "老佩里拒绝在夜间开门接待陌生人",
            },
        ],
    )
    module_hooks.record(inst, module_hooks.STATE_MUTATIONS, receipts)

    assert len(receipts) == 4
    assert all(r["status"] == "applied" for r in receipts)
    assert inst.modules["narrative_notes"]["scene"] == "迷雾酒馆二楼"
    assert "老佩里" in inst.npcs
    assert inst.npcs["老佩里"]["tier"] == "neutral"
    assert any(q.title == "寻找失踪的钟表匠" for q in inst.plot_tracker.quests.values())
    assert collect_planned_memory_notes(inst) == ["老佩里拒绝在夜间开门接待陌生人"]

    prompt_block = format_state_mutations_block(inst)
    assert "SCENE:/QUEST:/NPC:/MEMORY:" in prompt_block
    assert "迷雾酒馆二楼" in prompt_block
    assert "寻找失踪的钟表匠" in prompt_block
    assert "老佩里" in prompt_block


def test_tolerant_ndjson_story_preserves_valid_bubbles_for_weak_models():
    inst = GameInstance(game_key=("web", "test_story_tol", "bot"))
    # 1) Bullet prefix + trailing comma + interleaved plain narration + glued JSON objects
    raw = "\n".join([
        '- {"kind": "narration", "text": "门轴发出轻响。"},',
        '{"kind": "dialogue", "speaker": "new:guard", "name": "守卫", "text": "站住！"}{"kind": "dialogue", "speaker": "new:guard", "name": "守卫", "text": "亮明身份。"}',
        "雨点拍打在石阶上。",
    ])
    story = parse_story(inst, raw, round_number=1)
    segs = story["segments"]
    assert len(segs) == 4
    assert segs[0]["kind"] == "narration" and segs[0]["text"] == "门轴发出轻响。"
    assert segs[1]["kind"] == "dialogue" and segs[1]["speaker_name"] == "守卫"
    assert segs[2]["kind"] == "dialogue" and segs[2]["speaker_id"] == segs[1]["speaker_id"]
    assert segs[3]["kind"] == "narration" and segs[3]["text"] == "雨点拍打在石阶上。"

    # strict=True must still reject malformed wrapper/interleaved prose
    with pytest.raises(StoryFormatError):
        parse_story(inst, raw, round_number=1, strict=True)

    # Truncated JSON carrying private metadata must never leak
    broken = '{"kind": "dialogue", "speaker": "new:a", "name": "旅人", "text": "你好"}\n{"kind": "dialogue", "private_note": "secret_traitor_001'
    parsed_broken = parse_story(inst, broken, round_number=1)
    assert len(parsed_broken["segments"]) == 1
    assert parsed_broken["segments"][0]["kind"] == "dialogue"
    assert "secret_traitor_001" not in json.dumps(parsed_broken)
    assert "secret_traitor_001" not in story_text(parsed_broken)
