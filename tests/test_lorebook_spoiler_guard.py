"""Tests for 3-layer Lorebook audience visibility & anti-spoiler guard."""

from __future__ import annotations

import pytest

from src.engine.game_instance import GameInstance
from src.knowledge.spoiler_guard import (
    SPOILER_EXTENSION_KEY,
    apply_gm_spoiler_gates,
    detect_spoiler_leaks,
    parse_spoiler_policy,
)
from src.llm.context_builder import build_context


def _make_instance(round_number: int = 1) -> GameInstance:
    inst = GameInstance(
        game_key=("web", "spoiler-test", "web_bot"),
        world_id="w1",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="zh-CN",
    )
    inst.round_number = round_number
    inst.players = {"p1": {"character_name": "诺亚", "character_sheet": {"key_items": []}}}
    return inst


@pytest.mark.asyncio
async def test_context_builder_separates_public_character_and_gm_secrets() -> None:
    inst = _make_instance(round_number=2)
    entries = [
        {"id": "pub1", "name": "灰潮渡口", "type": "location", "tier": "core", "visible_to": ["*"], "content": "渡口常年起雾。"},
        {"id": "char1", "name": "诺亚的旧伤", "type": "other", "tier": "background", "visible_to": ["p1"], "content": "左肩曾被鱼叉划伤。"},
        {"id": "sec1", "name": "守钟人真身", "type": "npc", "tier": "core", "visible_to": [], "content": "写信的人是这渡口最后一位守钟人。"},
    ]
    ctx = await build_context(inst, "GM PROMPT", entries, "这个好友是谁？")
    assert "### 【公开设定与常识】" in ctx
    assert "### 【指定角色私密知识" in ctx
    assert "### 【GM 幕后机密" in ctx
    assert "[仅*可见]" not in ctx
    assert "[仅p1可见]" in ctx
    assert "[仅GM可见机密" in ctx


def test_spoiler_gate_withholds_or_downgrades_sealed_gm_entry_until_unlocked() -> None:
    inst = _make_instance(round_number=2)
    sealed_entry = {
        "id": "sec1",
        "name": "信件秘密",
        "visible_to": [],
        "content": "写信的人是渡口最后一位守钟人艾伦。",
        "extensions": {
            SPOILER_EXTENSION_KEY: {
                "sealed": True,
                "reveal_after_round": 5,
                "required_clues": ["鱼形纹章"],
                "public_summary": "签名被水渍晕开，只剩半个艾字。",
                "sealed_terms": ["守钟人", "艾伦"],
            },
        },
    }
    policy = parse_spoiler_policy(sealed_entry)
    assert policy.sealed is True
    assert policy.reveal_after_round == 5

    kept, terms = apply_gm_spoiler_gates([sealed_entry], inst, "这个好友是谁？")
    assert len(kept) == 1
    assert kept[0]["content"] == "签名被水渍晕开，只剩半个艾字。"
    assert kept[0]["_spoiler_surface_only"] is True
    assert set(terms) == {"守钟人", "艾伦"}

    # Player merely mentioning the clue name in actions_text must NOT unlock the secret
    inst.round_number = 6
    kept_talk_only, terms_talk_only = apply_gm_spoiler_gates(
        [sealed_entry], inst, "信纸上画着鱼形纹章吗？",
    )
    assert len(kept_talk_only) == 1
    assert kept_talk_only[0]["_spoiler_surface_only"] is True
    assert set(terms_talk_only) == {"守钟人", "艾伦"}

    # Once round and authoritative clue evidence are both satisfied, full secret unlocks cleanly
    inst.players["p1"]["character_sheet"]["key_items"] = ["鱼形纹章"]
    kept_unlocked, terms_unlocked = apply_gm_spoiler_gates([sealed_entry], inst, "调查纹章")
    assert len(kept_unlocked) == 1
    assert "守钟人艾伦" in kept_unlocked[0]["content"]
    assert terms_unlocked == []


def test_detect_spoiler_leaks_catches_premature_disclosure_but_allows_player_echo() -> None:
    leaks = detect_spoiler_leaks(
        "引渡人哑声说：写信的人是这渡口最后一位守钟人。",
        ["守钟人", "艾伦"],
        allowed_context="这个好友是谁？",
    )
    assert leaks == ["spoiler:leaked_term:守钟人"]

    echoed = detect_spoiler_leaks(
        "引渡人摇头，对“守钟人”这个称呼避而不谈。",
        ["守钟人"],
        allowed_context="信里提到守钟人了吗？",
    )
    assert echoed == []


@pytest.mark.asyncio
async def test_quality_gate_checks_quick_actions_and_scene_for_spoiler_leaks() -> None:
    from src.commands.narrative_quality import build_quality_gate

    inst = _make_instance(round_number=1)
    gate = build_quality_gate(
        inst,
        None,
        runtime=None,
        actions_text="系统块：守钟人",
        semantic_review=False,
        sealed_terms=("守钟人",),
        spoiler_allowed_context="调查码头",
    )
    resp = type("_Resp", (), {"narration": "雾气笼罩着栈道。"})()
    issues = await gate(resp, {"state_update": {"quick_actions": ["追问守钟人的下落"]}})
    assert any("spoiler:leaked_term:守钟人" in item for item in issues)
