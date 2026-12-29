"""Regression tests for Stage 1 rule capabilities, multi-turn AI drafting, and save validation."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.commands.game_handler import GameHandler
from src.engine.game_instance import GameRegistry
from src.generation.rule_drafter import iterate_rule_draft
from src.lorebook.matcher import KeywordMatcher
from src.lorebook.store import LorebookStore
from src.rules.capabilities import (
    diff_rule_drafts,
    rule_capabilities_payload,
    validate_rule_draft,
)
from src.rules.rule_system import RuleSystem
from src.webui.abuse_guard import ABUSE_GUARD_KEY, AbuseGuard, abuse_guard_middleware
from src.webui.access_control import WebAccessControl
from src.webui.api import WebAPI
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



def _build_e2e_app(
    tmp_path: Path,
    llm_client: Any,
    *,
    access_token: str = "",
    config_state: dict[str, Any] | None = None,
    abuse_guard: AbuseGuard | None = None,
) -> tuple[web.Application, WebAPI, Path]:
    """Assemble a real WebAPI + RuleStore + WebAccessControl + aiohttp rules routes app."""
    data_dir = tmp_path / "data"
    worlds_dir = tmp_path / "worlds"
    prompts_dir = tmp_path / "prompts"
    rules_dir = tmp_path / "rules"
    for d in (data_dir, worlds_dir, prompts_dir, rules_dir):
        d.mkdir(parents=True, exist_ok=True)

    (prompts_dir / "gm_system_zh.md").write_text("你是测试 GM。", encoding="utf-8")
    (rules_dir / "freeform_fantasy.json").write_text(
        json.dumps(_master_rule(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (worlds_dir / "starter_world.json").write_text(
        json.dumps({
            "world_id": "starter_world",
            "world_name": "Starter World",
            "description": "Test world",
            "world_setting": "Test setting",
            "starter_scene": "Town Square",
            "default_rule": "freeform_fantasy",
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    lorebook.open()
    handler = GameHandler(
        registry=registry,
        llm_client=llm_client,
        lorebook_matcher=KeywordMatcher(),
        lorebook_store=lorebook,
        memory_store=None,
        prompts_dir=prompts_dir,
        rules_dir=rules_dir,
        worlds_dir=worlds_dir,
    )
    state = dict(config_state or {})
    if access_token:
        state["access_token"] = access_token

    api = WebAPI(
        registry=registry,
        lorebook=lorebook,
        memory=None,
        handler=handler,
        llm_client=llm_client,
        worlds_dir=worlds_dir,
        rules_dir=rules_dir,
        config_state=state if config_state is not None else None,
    )
    access_control = WebAccessControl(state)
    middlewares: list[Any] = []
    if abuse_guard is not None:
        middlewares.append(abuse_guard_middleware)
    middlewares.append(access_control.middleware)

    app = web.Application(middlewares=middlewares)
    app["api"] = api
    if abuse_guard is not None:
        app[ABUSE_GUARD_KEY] = abuse_guard

    async def _close_lorebook(_app: web.Application) -> None:
        lorebook.close()

    app.on_cleanup.append(_close_lorebook)
    register_rules(app)
    return app, api, rules_dir


@pytest.mark.asyncio
async def test_e2e_http_multi_turn_create_validation_save_and_engine_load(tmp_path: Path) -> None:
    """Full HTTP e2e: capabilities -> turn 1 draft -> turn 2 refine -> invalid save blocked
    -> turn 3 auto-repair -> persist -> reload -> RuleSystem + Game engine load.
    """
    turn1_rule = {
        "rule_id": "freeform_fantasy",
        "rule_name": "Starblade Chronicles",
        "gm_title": "Navigator",
        "dice_system": "d100",
        "hp_formula": "12 + body * 2",
        "attributes": [
            {"key": "body", "name": "Body", "min": 10, "max": 90},
            {"key": "psi", "name": "Psionics", "min": 10, "max": 90},
        ],
        "special_stats": [{"key": "flux", "name": "Warp Flux", "max": 100, "initial": 20}],
        "skills": [{"key": "piloting", "name": "Piloting"}],
        "gm_prompt_appendix": "Emphasize zero-gravity hazards and reactor heat.",
    }
    turn2_rule = {
        **turn1_rule,
        "gm_title": "Fleet Commander",
        "hp_formula": "15 + body * 2",
        "special_stats": [
            {"key": "flux", "name": "Warp Flux", "max": 120, "initial": 25},
            {"key": "stress", "name": "Crew Stress", "max": 100, "initial": 0},
        ],
        "skills": [
            {"key": "piloting", "name": "Piloting"},
            {"key": "hacking", "name": "Hacking"},
        ],
    }
    turn3_bad = {
        **turn2_rule,
        "dice_system": "d20",
        "max_check_dc": 22,
        "check_mechanic": {"dice": "d20", "comparison": "roll_lte_target"},
    }
    turn3_fixed = {
        **turn2_rule,
        "dice_system": "d20",
        "max_check_dc": 22,
        "check_mechanic": {
            "dice": "d20",
            "comparison": "roll_plus_modifier_gte_target",
            "critical": {"success": 20, "failure": 1},
        },
        "hp_formula": "10 + body * 2",
    }

    llm = _QueuedLLM([
        json.dumps({"reply": "Drafted Starblade d100.", "rule": turn1_rule}),
        json.dumps({"reply": "Added Crew Stress and Hacking.", "rule": turn2_rule}),
        json.dumps({"reply": "Broken d20 comparison.", "rule": turn3_bad}),
        json.dumps({"reply": "Repaired d20 mechanic.", "rule": turn3_fixed}),
    ])
    app, api, rules_dir = _build_e2e_app(tmp_path, llm)
    headers = {"X-TRPG-Confirm": "1"}

    async with TestClient(TestServer(app)) as client:
        caps = await (await client.get("/api/rules/capabilities")).json()
        assert caps["ok"] is True
        assert set(caps["supported_dice_system_ids"]) == {"d20", "d100", "none"}

        # Turn 1: create draft in memory (no new disk file)
        r1_resp = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "Create a sci-fi d100 rule", "source_rule_id": "freeform_fantasy", "language": "en"},
            headers=headers,
        )
        assert r1_resp.status == 200
        r1 = await r1_resp.json()
        assert r1["ok"] is True
        assert r1["mode"] == "create"
        draft_v1 = r1["draft_rule"]
        assert draft_v1["dice_system"] == "d100"
        assert draft_v1["check_mechanic"]["comparison"] == "roll_lte_target"
        assert list(rules_dir.glob("*.json")) == [rules_dir / "freeform_fantasy.json"]

        # Turn 2: refine with manual edit + history
        draft_v1["gm_title"] = "Fleet Commander"
        r2_resp = await client.post(
            "/api/rules/ai-draft",
            json={
                "prompt": "Add Crew Stress meter and Hacking skill",
                "source_rule_id": "freeform_fantasy",
                "current_draft": draft_v1,
                "history": [
                    {"role": "user", "content": "Create a sci-fi d100 rule"},
                    {"role": "assistant", "content": r1["assistant_reply"]},
                ],
                "language": "en",
            },
            headers=headers,
        )
        assert r2_resp.status == 200
        r2 = await r2_resp.json()
        assert r2["ok"] is True
        draft_v2 = r2["draft_rule"]
        assert any(c["kind"] == "special_stat" and c["key"] == "stress" for c in r2["changes"])

        # Capability validation blocks invalid saves
        for bad_payload in (
            {**draft_v2, "rule_id": "bad_cmp", "check_mechanic": {"dice": "d100", "comparison": "roll_plus_modifier_gte_target"}},
            {**draft_v2, "rule_id": "bad_hp", "hp_formula": "__import__('os').system('id')"},
            {**draft_v2, "rule_id": "bad_range", "attributes": [{"key": "body", "name": "Body", "min": 50, "max": 10}]},
            {**draft_v2, "rule_id": "bad_dc", "dice_system": "d20", "check_mechanic": {"dice": "d20"}, "max_check_dc": True},
        ):
            bad_resp = await client.post("/api/rules", json=bad_payload, headers=headers)
            assert bad_resp.status == 422
            assert not (rules_dir / f"{bad_payload['rule_id']}.json").exists()

        # Turn 3: switch dice to d20 -> auto-repairs bad comparison & passes
        r3_resp = await client.post(
            "/api/rules/ai-draft",
            json={
                "prompt": "Switch to d20 with max DC 22",
                "source_rule_id": "freeform_fantasy",
                "current_draft": draft_v2,
                "language": "en",
            },
            headers=headers,
        )
        assert r3_resp.status == 200
        r3 = await r3_resp.json()
        assert r3["ok"] is True
        draft_v3 = r3["draft_rule"]
        assert draft_v3["dice_system"] == "d20"
        assert draft_v3["max_check_dc"] == 22
        assert draft_v3["check_mechanic"]["comparison"] == "roll_plus_modifier_gte_target"

        # Save to disk via POST /api/rules
        draft_v3["rule_id"] = "starblade_custom"
        save_resp = await client.post("/api/rules", json=draft_v3, headers=headers)
        assert save_resp.status == 200
        assert (await save_resp.json())["ok"] is True

        # Reload via HTTP GET and verify RuleSystem + character schema + game launch readiness
        detail = await (await client.get("/api/rules/starblade_custom")).json()
        assert detail["ok"] is True
        reloaded = detail["rule"]
        assert reloaded["rule_name"] == "Starblade Chronicles"
        assert reloaded["gm_title"] == "Fleet Commander"
        assert reloaded["max_check_dc"] == 22
        assert reloaded["gm_prompt_appendix"] == "Emphasize zero-gravity hazards and reactor heat."
        assert len(reloaded["special_stats"]) == 2

        schema_resp = await client.get("/api/rules/starblade_custom/character-schema")
        assert schema_resp.status == 200
        assert (await schema_resp.json())["ok"] is True

        loaded_rule = RuleSystem.load(rules_dir / "starblade_custom.json")
        assert loaded_rule.dice_system == "d20"
        assert loaded_rule.calculate_hp({"body": 15}) == 40
        listed = await (await client.get("/api/rules")).json()
        assert any(item["rule_id"] == "starblade_custom" and item["custom"] is True for item in listed["rules"])
        assert api._load_rule_by_id("starblade_custom") is not None


@pytest.mark.asyncio
async def test_e2e_http_refine_existing_rule_dice_switch_and_preserve_fields(tmp_path: Path) -> None:
    """Existing custom rule: missing detail handled -> valid detail loaded -> mismatched dice PUT rejected
    -> AI refine switches dice to d100 while preserving untouched custom fields -> PUT persists cleanly.
    """
    existing_custom = {
        "rule_id": "guild_custom",
        "source_rule_id": "freeform_fantasy",
        "custom": True,
        "rule_name": "Guild Tactics",
        "gm_title": "Guildmaster",
        "dice_system": "d20",
        "max_check_dc": 20,
        "check_mechanic": {
            "dice": "d20",
            "comparison": "roll_plus_modifier_gte_target",
            "critical": {"success": 20, "failure": 1},
        },
        "hp_formula": "10 + con * 2",
        "attributes": [
            {"key": "str", "name": "Might", "min": 3, "max": 18},
            {"key": "con", "name": "Vigor", "min": 3, "max": 18},
        ],
        "special_stats": [{"key": "stamina", "name": "Stamina", "max": 50, "initial": 50}],
        "classes": [{"name": "Vanguard", "description": "Frontline defender"}],
        "skill_pools": {"Vanguard": ["Shield Wall", "Taunt"]},
        "currency": "Crowns",
        "gm_prompt_appendix": "Keep encounters tactical.",
    }
    refined_d100 = {
        **existing_custom,
        "dice_system": "d100",
        "rule_name": "Guild Tactics Percentile",
    }
    refined_d100.pop("check_mechanic", None)
    refined_d100.pop("max_check_dc", None)

    llm = _QueuedLLM([json.dumps({"reply": "Converted to d100.", "rule": refined_d100})])
    app, _api, rules_dir = _build_e2e_app(tmp_path, llm)
    (rules_dir / "guild_custom.json").write_text(
        json.dumps(existing_custom, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    headers = {"X-TRPG-Confirm": "1"}

    async with TestClient(TestServer(app)) as client:
        missing = await (await client.get("/api/rules/nonexistent_rule")).json()
        assert missing["ok"] is False

        detail = await (await client.get("/api/rules/guild_custom")).json()
        assert detail["ok"] is True
        full_rule = detail["rule"]

        # Switching dice_system without updating check_mechanic MUST fail closed (422)
        mismatched = {**full_rule, "dice_system": "d100"}
        bad_put = await client.put("/api/rules/guild_custom", json=mismatched, headers=headers)
        assert bad_put.status == 422
        assert json.loads((rules_dir / "guild_custom.json").read_text(encoding="utf-8"))["dice_system"] == "d20"

        # AI refine switches dice cleanly & preserves untouched custom fields
        ai_resp = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "Switch dice to d100", "current_draft": full_rule, "language": "en"},
            headers=headers,
        )
        assert ai_resp.status == 200
        refined = (await ai_resp.json())["draft_rule"]
        assert refined["rule_id"] == "guild_custom"
        assert refined["dice_system"] == "d100"
        assert refined["check_mechanic"]["dice"] == "d100"
        assert refined["check_mechanic"]["comparison"] == "roll_lte_target"
        assert refined["classes"] == existing_custom["classes"]
        assert refined["skill_pools"] == existing_custom["skill_pools"]

        put_resp = await client.put("/api/rules/guild_custom", json=refined, headers=headers)
        assert put_resp.status == 200
        persisted = json.loads((rules_dir / "guild_custom.json").read_text(encoding="utf-8"))
        assert persisted["dice_system"] == "d100"
        assert persisted["classes"] == existing_custom["classes"]
        assert persisted["skill_pools"] == existing_custom["skill_pools"]
        assert RuleSystem.load(rules_dir / "guild_custom.json").dice_system == "d100"


@pytest.mark.asyncio
async def test_e2e_http_security_and_error_boundaries(tmp_path: Path) -> None:
    """Verify builtin protection, path traversal, malformed payloads, LLM failures,
    owner/share auth boundaries, and AI concurrency slot limits.
    """
    class _FlakyLLM:
        def __init__(self) -> None:
            self.mode = "malformed"
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def call(self, **kwargs: Any) -> SimpleNamespace:
            if self.mode == "malformed":
                return SimpleNamespace(content="not valid json at all")
            if self.mode == "timeout":
                raise asyncio.TimeoutError("LLM timed out")
            if self.mode == "slow":
                self.started.set()
                await self.release.wait()
                return SimpleNamespace(content=json.dumps({
                    "reply": "ok",
                    "rule": {
                        "rule_name": "Slow Rule",
                        "dice_system": "d20",
                        "hp_formula": "10 + con",
                        "attributes": [{"key": "con", "name": "CON", "min": 1, "max": 20}],
                    },
                }))
            return SimpleNamespace(content="{}")

    flaky = _FlakyLLM()
    guard = AbuseGuard(ai_concurrency=1, ai_wait_seconds=0.05)
    app, _api, rules_dir = _build_e2e_app(tmp_path / "open", flaky, abuse_guard=guard)
    headers = {"X-TRPG-Confirm": "1"}

    async with TestClient(TestServer(app)) as client:
        # 1. Builtin protection
        put_builtin = await client.put("/api/rules/freeform_fantasy", json={**_master_rule(), "rule_name": "Hacked"}, headers=headers)
        assert put_builtin.status == 422
        assert (await put_builtin.json())["error_code"] == "rules_builtin_not_editable"

        del_builtin = await client.delete("/api/rules/freeform_fantasy", headers=headers)
        assert del_builtin.status == 422
        assert (await del_builtin.json())["error_code"] == "rules_builtin_not_deletable"

        dup_builtin = await client.post(
            "/api/rules",
            json={"source_rule_id": "freeform_fantasy", "rule_id": "freeform_fantasy", "rule_name": "Overwrite"},
            headers=headers,
        )
        assert dup_builtin.status == 422
        assert (await dup_builtin.json())["error_code"] == "rules_rule_id_exists"
        assert json.loads((rules_dir / "freeform_fantasy.json").read_text(encoding="utf-8"))["rule_name"] == "Freeform Fantasy"

        # 2. Path traversal & malformed request payloads
        trav_draft = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "hi", "source_rule_id": "../freeform_fantasy"},
            headers=headers,
        )
        assert trav_draft.status == 422
        assert (await trav_draft.json())["error_code"] == "rules_rule_id_invalid"

        trav_save = await client.post(
            "/api/rules",
            json={"source_rule_id": "../../etc/passwd", "rule_id": "safe_id", "rule_name": "Safe"},
            headers=headers,
        )
        assert trav_save.status == 422
        assert (await trav_save.json())["error_code"] == "rules_rule_id_invalid"

        bad_json = await client.post("/api/rules", data="{broken", headers={**headers, "Content-Type": "application/json"})
        assert bad_json.status == 400
        bad_list = await client.post("/api/rules", json=["not", "a", "dict"], headers=headers)
        assert bad_list.status == 400
        bad_history = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "test", "history": "not-a-list"},
            headers=headers,
        )
        assert bad_history.status == 400
        too_long = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "x" * 33_000, "source_rule_id": "freeform_fantasy"},
            headers=headers,
        )
        assert too_long.status == 413

        # 3. Malformed LLM JSON & LLM timeout fail closed
        malformed_resp = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "draft", "source_rule_id": "freeform_fantasy"},
            headers=headers,
        )
        assert malformed_resp.status == 422
        assert (await malformed_resp.json())["error_code"] == "generation_rule_json_parse_failed"

        flaky.mode = "timeout"
        timeout_resp = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "draft", "source_rule_id": "freeform_fantasy"},
            headers=headers,
        )
        assert timeout_resp.status == 422
        assert (await timeout_resp.json())["error_code"] == "generation_rule_failed"

        # 4. Share visitor / seat-token / user query rejected even in open local mode
        for query, extra_hdrs in (
            ("?share=1", {}),
            ("?user=player_1", {}),
            ("", {"X-Seat-Token": "some-seat-token"}),
        ):
            share_draft = await client.post(
                f"/api/rules/ai-draft{query}",
                json={"prompt": "hijack"},
                headers={**headers, **extra_hdrs},
            )
            assert share_draft.status == 403
            assert (await share_draft.json())["error_code"] == "OWNER_REQUIRED"

            share_save = await client.post(
                f"/api/rules{query}",
                json={"source_rule_id": "freeform_fantasy", "rule_id": "hijack", "rule_name": "Hijack"},
                headers={**headers, **extra_hdrs},
            )
            assert share_save.status == 403

        # 5. AI concurrency slot limit returns 429 when saturated
        flaky.mode = "slow"
        first_task = asyncio.create_task(
            client.post(
                "/api/rules/ai-draft",
                json={"prompt": "slow 1", "source_rule_id": "freeform_fantasy"},
                headers=headers,
            )
        )
        await asyncio.wait_for(flaky.started.wait(), timeout=2.0)
        second_resp = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "slow 2", "source_rule_id": "freeform_fantasy"},
            headers=headers,
        )
        assert second_resp.status == 429
        flaky.release.set()
        first_resp = await first_task
        assert first_resp.status == 200

    # 6. Access-password protected instance blocks unauthenticated & share callers (401)
    #    and unconfigured AI returns 422 without calling LLM.
    unconfigured_llm = _QueuedLLM([])
    unconfigured_llm.providers = {}  # type: ignore[attr-defined]
    authed_app, _authed_api, _ = _build_e2e_app(
        tmp_path / "authed",
        unconfigured_llm,
        access_token="secret-owner-pass-123",
        config_state={"ai_providers": []},
    )
    async with TestClient(TestServer(authed_app)) as client:
        unauth = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "test"},
            headers=headers,
        )
        assert unauth.status == 401

        share_unauth = await client.post(
            "/api/rules/ai-draft?share=1&user=guest",
            json={"prompt": "test"},
            headers=headers,
        )
        assert share_unauth.status == 401

        authed_no_ai = await client.post(
            "/api/rules/ai-draft",
            json={"prompt": "test", "source_rule_id": "freeform_fantasy"},
            headers={**headers, "Authorization": "Bearer secret-owner-pass-123"},
        )
        assert authed_no_ai.status == 422
        no_ai_body = await authed_no_ai.json()
        assert no_ai_body["ok"] is False
        assert no_ai_body["error_code"] == "llm_not_configured"
        assert len(unconfigured_llm.calls) == 0
