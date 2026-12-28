"""Phase 3 state consistency regression tests ("players and memory see the same result").

Covers:
1. Separating UI swipe preview (``current_swipe`` / ``gm_response``) from the
   canonical committed branch (``active_swipe`` / ``canonical_gm_response``) so
   previewing an older draft never poisons summarizer inputs or GM history.
2. Filtering ineffective / unbacked ``CONFIRMED:`` items (failed ``USE:``,
   failed ``EQUIP_ITEM:``, or zero-effect turns claiming an unchanged owned
   inventory item) while preserving valid state-backed and pure-story facts.
"""

from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.engine import module_hooks
from src.llm.client import LLMResponse, LLMToolResponse
from src.llm.context_builder import _format_history
from src.memory.summarizer import _format_summary_entries

from webapi_harness import web_api, write_world  # noqa: F401


def _rules_source_dir() -> Path:
    data_dir = Path("data/templates/rules")
    return data_dir if data_dir.exists() else Path("templates/rules")


def _copy_rule_templates(tmp_path: Path, rule_id: str) -> None:
    src_dir = _rules_source_dir()
    for name in ("intents_base", "base_d20", rule_id):
        shutil.copyfile(src_dir / f"{name}.json", tmp_path / "rules" / f"{name}.json")


def _llm_text(narration: str, tags: list[str]) -> LLMResponse:
    return LLMResponse(
        content=f"{narration}\n---\n" + "\n".join(tags),
        narration=narration,
        state_update=None,
        memory_delta=None,
        info_asymmetry=None,
        plot_update=None,
        total_tokens=8,
        is_narration_only=False,
        provider_used="fake",
    )


async def _setup_fantasy_game(web_api, tmp_path: Path, title: str):
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_fantasy")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_fantasy")
    created = await api.create_game(
        "template_world",
        title,
        rule_id="freeform_fantasy",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    await inst.activate()
    sheet = inst.get_character_sheet(hero)
    sheet["inventory"] = [{"name": "蓝药", "qty": 2, "effect": "恢复2HP"}]
    sheet["hp"] = 3
    sheet["max_hp"] = 10
    if "hp" in sheet.get("resources", {}):
        sheet["resources"]["hp"].update(current=3, max=10)
    await inst.start_round()
    return api, reg, llm, inst, hero


# ---------- 1. Swipe preview vs canonical summary/history ----------


@pytest.mark.asyncio
async def test_switch_swipe_preview_does_not_overwrite_canonical_summary_or_history(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Switch Preview Isolation")

    phase = {"swipe": False}

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        if phase["swipe"]:
            return _llm_text("你看看远处的码头。", ["SCENE:码头"])
        return _llm_text("你已喝下一瓶蓝药。", [f"USE:{hero}:蓝药", "CONFIRMED:喝了一瓶蓝药"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我喝一瓶蓝药")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    round_num = inst.log[-1]["round"]
    assert inst.get_character_sheet(hero)["hp"] == 5

    # Swipe to branch 1 (did not drink potion, went to dock).
    phase["swipe"] = True
    assert await api._handler.generate_swipe(inst, round_num)
    assert inst.get_character_sheet(hero)["hp"] == 3

    # Preview old branch 0 via switch_swipe: UI preview shows old text, but
    # canonical summary input & GM history must STILL use active branch 1!
    assert await inst.switch_swipe(round_num, 0)
    entry = inst.log[-1]
    assert entry["current_swipe"] == 0
    assert "喝下" in entry["gm_response"]

    summary_input = _format_summary_entries([entry])
    history_input = _format_history([entry], max_chars=2000, language="zh-CN")
    assert "码头" in summary_input
    assert "喝下" not in summary_input
    assert "码头" in history_input
    assert "喝下" not in history_input


# ---------- 2. Ineffective action confirmed facts blocked ----------


@pytest.mark.parametrize(
    "case,action,narration,tags",
    [
        ("control", "我喝一瓶蓝药", "你已喝下一瓶蓝药。", ["CONFIRMED:喝了一瓶蓝药"]),
        ("badname", "我喝一瓶蓝药", "你已喝下一瓶蓝药。", ["USE:{uid}:药", "CONFIRMED:喝了一瓶蓝药"]),
        ("equip", "我戴上之前的头盔", "你已经戴上头盔。", ["EQUIP_ITEM:{uid}:不存在的头盔:head", "CONFIRMED:已戴上头盔"]),
    ],
)
@pytest.mark.asyncio
async def test_ineffective_actions_do_not_persist_confirmed_items(
    web_api, tmp_path, monkeypatch, case, action, narration, tags,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, f"Ineffective {case}")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    rendered_tags = [tag.format(uid=hero) for tag in tags]

    async def fake_call(*args, **kwargs):
        return _llm_text(narration, rendered_tags)

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, action)
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert list(module_hooks.narrative_view(inst)["confirmed_items"]) == []


@pytest.mark.asyncio
async def test_valid_pure_story_and_effective_action_confirmed_items_still_persist(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Valid Confirmed Facts")

    step = {"mode": "story"}

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        if step["mode"] == "story":
            return _llm_text("酒馆老板压低声音告诉你暗门在壁炉后面。", ["CONFIRMED:壁炉后方存在暗门"])
        return _llm_text("你喝下一瓶蓝药。", [f"USE:{hero}:蓝药", "CONFIRMED:喝了一瓶蓝药"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    # Pure story clue without state tags must still be recorded.
    await inst.add_action(hero, "询问酒馆老板关于密室的传闻")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    assert "壁炉后方存在暗门" in list(module_hooks.narrative_view(inst)["confirmed_items"])

    # Effective item use must still record its confirmed fact.
    step["mode"] = "use"
    await inst.add_action(hero, "我喝一瓶蓝药")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    assert "喝了一瓶蓝药" in list(module_hooks.narrative_view(inst)["confirmed_items"])


# ---------- 3. Adversarial review regression coverage ----------


def test_canonical_gm_response_protects_planner_economy_and_legacy_saves() -> None:
    from src.commands.check_planner_context import _planner_context
    from src.commands.economy_planner import normalize_economy_actions
    from src.engine.game_instance import GameInstance
    from src.engine.round_recovery import canonical_gm_response

    # Legacy save: swipes=[v0, v1], user previewing v0 (current_swipe=0), no active_swipe.
    legacy_entry = {
        "round": 1,
        "swipes": ["旧草稿：银杯1金币。", "生效分支：银杯50金币。"],
        "current_swipe": 0,
        "gm_response": "旧草稿：银杯1金币。",
        "actions": [],
    }
    assert canonical_gm_response(legacy_entry) == "生效分支：银杯50金币。"

    inst = GameInstance(("web", "preview-econ", "gm"))
    inst.players["p1"] = {"character_name": "Hero", "character_sheet": {"hp": 10, "max_hp": 10, "gold": 100}}
    inst.log.append(legacy_entry)

    planner_ctx = _planner_context(inst, None)
    assert "银杯50金币" in planner_ctx
    assert "银杯1金币" not in planner_ctx

    # Previewed draft quote ("银杯1金币") must NOT be trusted as gm_narrated evidence.
    offers, unpriced, _ = normalize_economy_actions(inst, [{
        "type": "purchase",
        "player": "p1",
        "target": "银杯",
        "amount": 1,
        "unit": "unit",
        "price_source": "gm_narrated",
        "evidence": "银杯1金币",
    }])
    assert offers == []
    assert len(unpriced) == 1

    # Active committed branch quote ("银杯50金币") IS trusted.
    offers_ok, _, _ = normalize_economy_actions(inst, [{
        "type": "purchase",
        "player": "p1",
        "target": "银杯",
        "amount": 50,
        "unit": "unit",
        "price_source": "gm_narrated",
        "evidence": "银杯50金币",
    }])
    assert len(offers_ok) == 1
    assert offers_ok[0]["amount"] == 50


@pytest.mark.asyncio
async def test_word_boundary_clue_preserved_and_same_scene_tag_cannot_bypass_failed_use(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Confirmed Precision")
    sheet = inst.get_character_sheet(hero)
    sheet["inventory"] = [
        {"name": "Hat", "qty": 1},
        {"name": "钥匙", "qty": 1},
        {"name": "蓝药", "qty": 2, "effect": "恢复2HP"},
    ]

    step = {"mode": "en_clue"}

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        if step["mode"] == "en_clue":
            return _llm_text(
                "You realized that the baron lied about the locked door.",
                ["CONFIRMED:The party realized that the baron lied", "CONFIRMED:暗门需要钥匙开启"],
            )
        # Re-emitting the unchanged current scene must NOT let failed USE confirm consumption.
        current_scene = str(module_hooks.narrative_view(inst).get("scene") or "游戏开始")
        return _llm_text(
            "你喝下一瓶蓝药。",
            [f"SCENE:{current_scene}", f"USE:{hero}:药", "CONFIRMED:喝了一瓶蓝药"],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    # Pure story clues must NOT be dropped due to substring "hat" in "that" or unacted "钥匙".
    await inst.add_action(hero, "询问关于男爵和暗门的传闻")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    confirmed = list(module_hooks.narrative_view(inst)["confirmed_items"])
    assert "The party realized that the baron lied" in confirmed
    assert "暗门需要钥匙开启" in confirmed

    # Same-scene SCENE tag must NOT mask failed USE:Hero:药.
    step["mode"] = "same_scene_bad_use"
    await inst.add_action(hero, "我喝一瓶蓝药")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    confirmed_after = list(module_hooks.narrative_view(inst)["confirmed_items"])
    assert "喝了一瓶蓝药" not in confirmed_after
