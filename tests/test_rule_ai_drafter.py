"""Regression tests for Stage 1 rule capabilities, multi-turn AI drafting, and save validation."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.generation.rule_drafter import iterate_rule_draft
from src.rules.capabilities import (
    diff_rule_drafts,
    rule_capabilities_payload,
    validate_rule_draft,
)
from src.webui.routes.rules import register_rules
from src.webui.services.rules import RuleDependencies, save_custom_rule, update_custom_rule


class _QueuedLLM:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def call(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        text = self._responses.pop(0) if self._responses else "{}"
        return SimpleNamespace(content=text)


def _master_rule() -> dict[str, Any]:
    return {
        "rule_id": "freeform_fantasy",
        "rule_name": "Freeform Fantasy",
        "gm_title": "GM",
        "dice_system": "d20",
        "max_check_dc": 20,
        "hp_formula": "10 + con * 2",
        "attributes": [
            {"key": "str", "name": "Strength", "min": 1, "max": 20},
            {"key": "con", "name": "Constitution", "min": 1, "max": 20},
        ],
        "special_stats": [],
        "currency": "Gold",
    }


def test_rule_capabilities_and_draft_validation_fail_closed() -> None:
    caps = rule_capabilities_payload()
    assert caps["ok"] is True
    assert set(caps["supported_dice_system_ids"]) == {"d20", "d100", "none"}

    ok, errors, _ = validate_rule_draft(_master_rule())
    assert ok is True
    assert errors == []

    bad_dice = dict(_master_rule(), dice_system="2d6")
    ok, errors, _ = validate_rule_draft(bad_dice)
    assert ok is False
    assert any("dice_system" in err for err in errors)

    bad_hp = dict(_master_rule(), hp_formula="__import__('os').system('echo x')")
    ok, errors, _ = validate_rule_draft(bad_hp)
    assert ok is False
    assert any("hp_formula" in err for err in errors)


@pytest.mark.asyncio
async def test_multi_turn_rule_draft_create_refine_and_diff() -> None:
    turn1_rule = {
        "rule_id": "freeform_fantasy",
        "rule_name": "Jade Cultivation",
        "gm_title": "Elder",
        "dice_system": "d100",
        "hp_formula": "10 + root * 2",
        "attributes": [
            {"key": "root", "name": "Spirit Root", "min": 10, "max": 90},
            {"key": "mind", "name": "Dao Heart", "min": 10, "max": 90},
        ],
        "special_stats": [
            {"key": "qi", "name": "Spirit Qi", "max": 100, "initial": 50},
        ],
        "skills": [{"key": "alchemy", "name": "Alchemy"}],
        "gm_prompt_appendix": "Focus on sect tribulations and qi deviation.",
    }
    turn2_rule = {
        **turn1_rule,
        "hp_formula": "15 + root * 2",
        "special_stats": [
            {"key": "qi", "name": "Spirit Qi", "max": 120, "initial": 60},
            {"key": "demon", "name": "Inner Demon", "max": 100, "initial": 0},
        ],
        "skills": [
            {"key": "alchemy", "name": "Alchemy"},
            {"key": "swordplay", "name": "Swordplay"},
        ],
    }

    llm = _QueuedLLM([
        json.dumps({"reply": "Created Jade Cultivation draft.", "rule": turn1_rule}),
        json.dumps({"reply": "Added Inner Demon and Swordplay.", "rule": turn2_rule}),
    ])

    r1 = await iterate_rule_draft(
        llm,
        prompt="Create a cultivation d100 ruleset with Spirit Qi.",
        source_rule=_master_rule(),
        source_rule_id="freeform_fantasy",
        language="en",
    )
    assert r1["ok"] is True
    assert r1["mode"] == "create"
    assert r1["draft_rule"]["rule_id"] != "freeform_fantasy"
    assert r1["draft_rule"]["rule_id"].startswith("ai_rule_")
    assert r1["draft_rule"]["dice_system"] == "d100"
    assert r1["draft_rule"]["rule_name"] == "Jade Cultivation"
    draft_v1 = r1["draft_rule"]

    # Simulate user manual edit before turn 2
    draft_v1["gm_title"] = "Sect Master"
    r2 = await iterate_rule_draft(
        llm,
        prompt="Add Inner Demon meter and raise Qi cap to 120.",
        source_rule=_master_rule(),
        source_rule_id="freeform_fantasy",
        current_draft=draft_v1,
        history=[
            {"role": "user", "content": "Create a cultivation d100 ruleset"},
            {"role": "assistant", "content": r1["assistant_reply"]},
        ],
        language="en",
    )
    assert r2["ok"] is True
    assert r2["mode"] == "refine"
    # Verify manual edit was included in prompt sent to LLM
    assert "Sect Master" in llm.calls[1]["user_message"]
    assert r2["draft_rule"]["rule_id"] == draft_v1["rule_id"]

    diff_keys = {(c["kind"], c["op"], c["key"]) for c in r2["changes"]}
    assert ("special_stat", "added", "demon") in diff_keys
    assert ("special_stat", "changed", "qi") in diff_keys
    assert ("skill", "added", "Swordplay") in diff_keys
    assert ("field", "changed", "hp_formula") in diff_keys


@pytest.mark.asyncio
async def test_rule_draft_auto_repairs_invalid_output_and_fails_closed_if_still_bad() -> None:
    bad_first = {
        "rule_name": "Broken Dice",
        "dice_system": "2d6",
        "hp_formula": "10 + con",
        "attributes": [{"key": "con", "name": "CON", "min": 1, "max": 20}],
    }
    fixed_second = {**bad_first, "dice_system": "d20"}
    llm_repair = _QueuedLLM([
        json.dumps({"reply": "first", "rule": bad_first}),
        json.dumps({"reply": "fixed to d20", "rule": fixed_second}),
    ])
    res_ok = await iterate_rule_draft(
        llm_repair,
        prompt="Test repair",
        source_rule=_master_rule(),
        source_rule_id="freeform_fantasy",
        language="en",
    )
    assert res_ok["ok"] is True
    assert res_ok["draft_rule"]["dice_system"] == "d20"
    assert len(llm_repair.calls) == 2

    llm_still_bad = _QueuedLLM([
        json.dumps({"reply": "first", "rule": bad_first}),
        json.dumps({"reply": "still bad", "rule": bad_first}),
    ])
    res_fail = await iterate_rule_draft(
        llm_still_bad,
        prompt="Test fail closed",
        source_rule=_master_rule(),
        source_rule_id="freeform_fantasy",
        language="en",
    )
    assert res_fail["ok"] is False
    assert res_fail["error_code"] == "rule_draft_validation_failed"


def test_save_and_update_custom_rule_preserves_full_ai_draft_and_rejects_bad_hp(tmp_path: Path) -> None:
    (tmp_path / "freeform_fantasy.json").write_text(
        json.dumps(_master_rule(), ensure_ascii=False), encoding="utf-8",
    )
    deps = RuleDependencies(rules_dir=tmp_path)

    bad = save_custom_rule(deps, {
        "rule_id": "bad_rule",
        "source_rule_id": "freeform_fantasy",
        "rule_name": "Bad",
        "dice_system": "2d6",
    })
    assert bad["ok"] is False
    assert not (tmp_path / "bad_rule.json").exists()

    saved = save_custom_rule(deps, {
        "rule_id": "jade_rule",
        "source_rule_id": "freeform_fantasy",
        "rule_name": "Jade Cultivation",
        "gm_title": "Elder",
        "dice_system": "d100",
        "hp_formula": "12 + con * 2",
        "attributes": [{"key": "con", "name": "Body", "min": 10, "max": 90}],
        "special_stats": [{"key": "qi", "name": "Qi", "max": 100}],
        "skills": [{"key": "alchemy", "name": "Alchemy"}],
        "gm_prompt_appendix": "Cultivation house rules.",
    })
    assert saved["ok"] is True
    persisted = json.loads((tmp_path / "jade_rule.json").read_text(encoding="utf-8"))
    assert persisted["hp_formula"] == "12 + con * 2"
    assert persisted["gm_prompt_appendix"] == "Cultivation house rules."
    assert persisted["skills"] == [{"key": "alchemy", "name": "Alchemy"}]

    bad_update = update_custom_rule(deps, "jade_rule", {
        **persisted,
        "hp_formula": "eval('1+1')",
    })
    assert bad_update["ok"] is False


@pytest.mark.asyncio
async def test_http_routes_capabilities_and_ai_draft_require_confirm_header() -> None:
    class _StubApi:
        def rule_capabilities(self) -> dict[str, Any]:
            return rule_capabilities_payload()

        async def ai_draft_rule(self, **kwargs: Any) -> dict[str, Any]:
            return {"ok": True, "mode": "create", "draft_rule": _master_rule(), "assistant_reply": "ok", "changes": []}

    app = web.Application()
    app["api"] = _StubApi()
    register_rules(app)

    async with TestClient(TestServer(app)) as client:
        caps_resp = await client.get("/api/rules/capabilities")
        assert caps_resp.status == 200
        caps_json = await caps_resp.json()
        assert "d20" in caps_json["supported_dice_system_ids"]

        # Without X-TRPG-Confirm -> denied (403)
        denied = await client.post("/api/rules/ai-draft", json={"prompt": "test"})
        assert denied.status == 403

        ok = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "test"},
            headers={"X-TRPG-Confirm": "1"},
        )
        assert ok.status == 200
        body = await ok.json()
        assert body["ok"] is True
        assert body["draft_rule"]["rule_id"] == "freeform_fantasy"



@pytest.mark.asyncio
async def test_switching_dice_does_not_inherit_incompatible_check_mechanic() -> None:
    rule = _master_rule()
    rule["check_mechanic"] = {"dice": "d20", "comparison": "roll_plus_modifier_gte_target"}
    llm = _QueuedLLM([json.dumps({"reply": "Switched dice", "rule": {
        "rule_name": "Percentile Sample", "dice_system": "d100",
    }})])
    drafted = await iterate_rule_draft(
        llm, prompt="Use percentile dice", source_rule=rule,
        source_rule_id="freeform_fantasy", current_draft=rule, language="en",
    )
    assert drafted["ok"]
    assert drafted["draft_rule"]["check_mechanic"]["dice"] == "d100"
