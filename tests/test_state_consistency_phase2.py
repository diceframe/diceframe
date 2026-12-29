"""Phase 2 state consistency regression tests ("how many times did this happen?").

Covers item consumption/grant convergence between planner state_mutations and
narration tags, blocking healing from unavailable items, and zero/missing
quantity consistency across legality, applier, and state recap.
"""

from __future__ import annotations

from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.commands.madness_tracker import MadnessTracker
from src.commands.player_state_applier import PlayerStateApplier
from src.commands.state_recap import item_counts
from src.engine.game_instance import GameInstance, GameState
from src.commands.state_mutation_settlement import apply_planned_state_mutations
from src.llm.client import LLMResponse, LLMToolResponse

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


def _item_qty(sheet: dict, name: str) -> int:
    total = 0
    for row in sheet.get("inventory", []):
        if not isinstance(row, dict) or row.get("name") != name:
            continue
        raw = row.get("qty", 1)
        total += 1 if raw is None else max(0, int(raw))
    return total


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


# ---------- 1. Planner + narration item convergence ----------


@pytest.mark.asyncio
async def test_planner_consume_and_narrator_use_reconcile_without_double_deduction(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Double Consume")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "inventory_consume", "player": hero, "item": "蓝药", "quantity": 1},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你喝下一瓶蓝药。", [f"USE:{hero}:蓝药", "CONFIRMED:喝了一瓶蓝药"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我喝一瓶蓝药")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    sheet = inst.get_character_sheet(hero)
    assert _item_qty(sheet, "蓝药") == 1
    assert sheet["hp"] == 5
    changes = " ".join(inst.log[-1].get("state_changes") or [])
    assert "蓝药" in changes
    assert "3 → 5" in changes


@pytest.mark.asyncio
async def test_planner_one_consume_plus_two_narrator_uses_consumes_two_total(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Plan1 Plus Use2")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "inventory_consume", "player": hero, "item": "蓝药", "quantity": 1},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你连喝两瓶蓝药。", [f"USE:{hero}:蓝药", f"USE:{hero}:蓝药"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我连喝两瓶蓝药")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    sheet = inst.get_character_sheet(hero)
    assert _item_qty(sheet, "蓝药") == 0
    assert sheet["hp"] == 7


@pytest.mark.asyncio
async def test_planner_add_and_narrator_loot_reconcile_without_duplicate_grant(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Duplicate Gain")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "inventory_add", "player": hero, "item": "银杯", "quantity": 1},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("店主递过一只银杯。", [f"LOOT:{hero}:银杯", "CONFIRMED:收到一个银杯"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我接过银杯")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    sheet = inst.get_character_sheet(hero)
    assert _item_qty(sheet, "银杯") == 1
    changes = " ".join(inst.log[-1].get("state_changes") or [])
    assert "银杯" in changes


@pytest.mark.asyncio
async def test_planner_add_one_and_narrator_loot_three_grants_three_total(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Gain Net Delta")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "inventory_add", "player": hero, "item": "箭矢", "quantity": 1},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你拾起三支箭矢。", [f"LOOT:{hero}:箭矢x3"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我拾起箭矢")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert _item_qty(inst.get_character_sheet(hero), "箭矢") == 3


# ---------- 2. Healing from unavailable item blocked ----------


@pytest.mark.parametrize("with_planner_reject", [True, False])
@pytest.mark.asyncio
async def test_healing_from_unavailable_item_is_blocked(
    web_api, tmp_path, monkeypatch, with_planner_reject,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "No Item Heal")
    inst.get_character_sheet(hero)["inventory"] = []

    async def fake_plan(*args, **kwargs):
        muts = (
            [{"kind": "inventory_consume", "player": hero, "item": "蓝药", "quantity": 1}]
            if with_planner_reject
            else []
        )
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": muts}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text(
            "你喝下一瓶蓝药。",
            [f"USE:{hero}:蓝药", f"HP:{hero}:+2", "CONFIRMED:喝了一瓶蓝药"],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我喝一瓶蓝药")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert inst.get_character_sheet(hero)["hp"] == 3


@pytest.mark.asyncio
async def test_independent_healing_without_failed_item_use_still_works(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Independent Heal")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("圣光抚平了你的伤口。", [f"HP:{hero}:+2"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "在神殿祈祷休整")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert inst.get_character_sheet(hero)["hp"] == 5


# ---------- 3. Zero-qty and missing-qty consistency ----------


def test_zero_qty_row_is_skipped_by_planner_and_counts_as_zero_in_recap() -> None:
    assert item_counts([{"name": "蓝药", "qty": 0}]) == {}
    assert item_counts([{"name": "蓝药"}]) == {"蓝药": 1}
    assert item_counts([{"name": "蓝药", "qty": 0}, {"name": "蓝药", "qty": 2}]) == {"蓝药": 2}

    instance = SimpleNamespace(
        players={
            "p1": {
                "character_name": "Hero",
                "character_sheet": {
                    "hp": 3,
                    "max_hp": 10,
                    "inventory": [
                        {"name": "蓝药", "qty": 0, "effect": "恢复2HP"},
                        {"name": "蓝药", "qty": 1, "effect": "恢复2HP"},
                    ],
                },
            },
        },
        modules={},
    )
    receipts = apply_planned_state_mutations(
        instance,
        [{"player": "p1", "kind": "inventory_consume", "item": "蓝药", "quantity": 1}],
    )
    assert receipts[0]["status"] == "applied"
    assert receipts[0]["remaining"] == 0
    assert instance.players["p1"]["character_sheet"]["hp"] == 5


def test_player_state_applier_treats_missing_qty_as_one() -> None:
    instance = GameInstance(("web", "missing-qty", "bot"))
    instance.state = GameState.ACTIVE_ACTION
    instance.players["p1"] = {
        "character_name": "Hero",
        "character_sheet": {
            "hp": 3,
            "max_hp": 10,
            "inventory": [{"name": "蓝药", "effect": "恢复2HP"}],
        },
    }
    PlayerStateApplier(MadnessTracker()).apply_players(
        instance, {"p1": {"item_uses": [{"name": "蓝药"}]}},
    )
    sheet = instance.get_character_sheet("p1")
    assert sheet["hp"] == 5
    assert sheet["inventory"][0]["qty"] == 0


# ---------- 4. Adversarial review regression coverage ----------


def test_consumable_hp_effect_parser_blocks_poisons_and_parses_multilingual_heals() -> None:
    from src.engine.state_mutation_legality import parse_consumable_hp_recovery, parse_item_qty

    assert parse_consumable_hp_recovery("恢复2HP") == 2
    assert parse_consumable_hp_recovery("恢复5点HP") == 5
    assert parse_consumable_hp_recovery("Restore 6 hp") == 6
    assert parse_consumable_hp_recovery("+4 HP") == 4
    assert parse_consumable_hp_recovery("HP低于50%时恢复10HP") == 10
    assert parse_consumable_hp_recovery("3回合内每回合恢复2HP") == 2
    # Negative / damage / cost / negation must fail closed to 0.
    assert parse_consumable_hp_recovery("消耗5HP，恢复20MP") == 0
    assert parse_consumable_hp_recovery("损失3HP") == 0
    assert parse_consumable_hp_recovery("-2HP") == 0
    assert parse_consumable_hp_recovery("Deals 8 HP damage") == 0
    assert parse_consumable_hp_recovery("恢复20MP，不恢复HP") == 0

    # Consistent qty parsing across bool / invalid / missing / zero.
    assert parse_item_qty({"name": "x", "qty": False}) == 0
    assert parse_item_qty({"name": "x", "qty": "abc"}) == 0
    assert parse_item_qty({"name": "x", "qty": 0}) == 0
    assert parse_item_qty({"name": "x"}) == 1
    assert parse_item_qty({"name": "x", "qty": None}) == 1
    assert item_counts([{"name": "x", "qty": False}, {"name": "y", "qty": "abc"}]) == {}


@pytest.mark.asyncio
async def test_planner_potion_consume_plus_narrator_hp_tag_does_not_double_heal(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "No Double Heal")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "inventory_consume", "player": hero, "item": "蓝药", "quantity": 1},
                        {"kind": "resource_delta", "player": hero, "resource": "hp", "delta": 2},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你喝下蓝药恢复了2点生命。", [f"HP:{hero}:+2"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我喝一瓶蓝药")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    sheet = inst.get_character_sheet(hero)
    assert _item_qty(sheet, "蓝药") == 1
    assert sheet["hp"] == 5


def test_planner_blocks_heal_on_rejected_consume_and_protects_authoritative_sheet() -> None:
    instance = SimpleNamespace(
        players={
            "p1": {
                "character_name": "Hero",
                "character_sheet": {"hp": 3, "max_hp": 10, "inventory": []},
            },
            "auth": {
                "character_name": "DndHero",
                "character_sheet": {
                    "hp": 10,
                    "max_hp": 20,
                    "ruleset_character": {"schema_version": 1},
                    "inventory": [{"name": "Healing Potion", "qty": 1, "effect": "Heal 5 HP"}],
                },
            },
        },
        modules={},
    )
    # Put resource_delta BEFORE inventory_consume to verify order-independence.
    receipts = apply_planned_state_mutations(
        instance,
        [
            {"player": "p1", "kind": "resource_delta", "resource": "hp", "delta": 2},
            {"player": "p1", "kind": "inventory_consume", "item": "蓝药", "quantity": 1},
            {"player": "auth", "kind": "inventory_consume", "item": "Healing Potion", "quantity": 1},
        ],
    )
    assert receipts[0]["status"] == "rejected"
    assert receipts[0]["code"] == "HEAL_BLOCKED_BY_REJECTED_CONSUME"
    assert receipts[1]["status"] == "rejected"
    assert receipts[1]["code"] == "ITEM_NOT_OWNED"
    assert receipts[2]["status"] == "rejected"
    assert receipts[2]["code"] == "AUTHORITATIVE_SHEET_PROTECTED"
    assert instance.players["p1"]["character_sheet"]["hp"] == 3
    assert instance.players["auth"]["character_sheet"]["inventory"][0]["qty"] == 1


def test_same_round_lethal_damage_and_potion_keeps_character_alive() -> None:
    instance = GameInstance(("web", "dmg-then-potion", "bot"))
    instance.state = GameState.ACTIVE_ACTION
    instance.players["p1"] = {
        "character_name": "Hero",
        "character_sheet": {
            "hp": 10,
            "max_hp": 10,
            "inventory": [{"name": "蓝药", "qty": 1, "effect": "恢复5HP"}],
        },
    }
    PlayerStateApplier(MadnessTracker()).apply_players(
        instance,
        {"p1": {"hp_change": -10, "item_uses": [{"name": "蓝药"}]}},
    )
    sheet = instance.get_character_sheet("p1")
    assert sheet["hp"] == 5
    assert not sheet.get("deceased")


@pytest.mark.asyncio
async def test_planner_add_plus_narrator_key_item_promotes_without_duplicating_inventory(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Key Item Promote")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "inventory_add", "player": hero, "item": "古墓钥匙", "quantity": 1},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你收起了古墓钥匙。", [f"KEY_ITEM:{hero}:古墓钥匙"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "拿走古墓钥匙")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    sheet = inst.get_character_sheet(hero)
    assert _item_qty(sheet, "古墓钥匙") == 0
    assert any(item.get("name") == "古墓钥匙" for item in sheet.get("key_items", []))
