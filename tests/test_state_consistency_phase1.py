"""Phase 1 state consistency regression tests ("who may change, and by what basis").

Covers the four unified legality boundaries introduced in PR 1:
1. Target player authorization across planner mutations, narration, and swipe
   (blocking non-acting players while keeping acting players, active combat,
   and party loot working).
2. Damage basis across planner mutations, narration, and swipe (blocking
   negative HP without a failed server check and preventing rejected damage
   from persisting into confirmed_items, while keeping failed-check damage).
3. Resource recovery policy and dual-field balance synchronization across
   planner mutations and narration (CoC SAN/LUCK positive recovery blocked,
   SAN/LUCK losses synced across top-level sheet and resources pool).
4. Unpriced purchase swipe barrier (unpriced purchase intents stay blocked
   when swiping a round, even after save/reload or subsequent rounds, while
   explicit FREE_GRANT remains allowed).
"""

from __future__ import annotations

from pathlib import Path
import shutil
from types import SimpleNamespace

import pytest

from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.commands.state_update_applier import discard_unresolved_player_damage
from src.engine import module_hooks
from src.engine.game_instance import GameInstance
from src.engine.modules import checks
import src.engine.modules.world_reports  # noqa: F401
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
    return sum(
        int(row.get("qty", 1) or 0)
        for row in sheet.get("inventory", [])
        if isinstance(row, dict) and row.get("name") == name
    )


# ---------- 1. Target authorization (planner + swipe) ----------


def test_planner_rejects_unauthorized_non_acting_player_mutations() -> None:
    instance = SimpleNamespace(
        players={
            "p1": {
                "character_name": "Hero",
                "character_sheet": {
                    "hp": 10,
                    "max_hp": 10,
                    "inventory": [{"name": "蓝药", "qty": 2}],
                },
            },
            "p2": {
                "character_name": "Mate",
                "character_sheet": {
                    "hp": 10,
                    "max_hp": 10,
                    "inventory": [{"name": "蓝药", "qty": 2}],
                    "resources": {"mana": {"current": 6, "min": 0, "max": 10}},
                },
            },
        },
        modules={},
    )

    receipts = apply_planned_state_mutations(
        instance,
        [
            {"player": "p2", "kind": "inventory_consume", "item": "蓝药", "quantity": 1},
            {"player": "p2", "kind": "resource_delta", "resource": "mana", "delta": -2},
            {"player": "p2", "kind": "inventory_add", "item": "队徽", "quantity": 1},
            {"player": "p1", "kind": "inventory_consume", "item": "蓝药", "quantity": 1},
        ],
        allowed_player_uids={"p1"},
    )

    assert receipts[0]["status"] == "rejected"
    assert receipts[0]["code"] == "UNAUTHORIZED_PLAYER_TARGET"
    assert receipts[1]["status"] == "rejected"
    assert receipts[1]["code"] == "UNAUTHORIZED_PLAYER_TARGET"
    # Party loot / gift additions remain allowed.
    assert receipts[2]["status"] == "applied"
    assert receipts[3]["status"] == "applied"

    p2_sheet = instance.players["p2"]["character_sheet"]
    assert _item_qty(p2_sheet, "蓝药") == 2
    assert p2_sheet["resources"]["mana"]["current"] == 6
    assert _item_qty(p2_sheet, "队徽") == 1
    assert _item_qty(instance.players["p1"]["character_sheet"], "蓝药") == 1


@pytest.mark.asyncio
async def test_multiplayer_non_acting_player_protected_in_planner_and_swipe(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_fantasy")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_fantasy")
    created = await api.create_game(
        "template_world",
        "MP Target Guard",
        rule_id="freeform_fantasy",
        players=[
            {"character_name": "Hero", "attributes": {"str": 10}, "gold": 20},
            {"character_name": "Mate", "attributes": {"str": 10}, "gold": 20},
        ],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero, mate = list(inst.players.keys())
    inst.gm_uid = hero
    await inst.activate()
    for uid in (hero, mate):
        sheet = inst.get_character_sheet(uid)
        sheet["inventory"] = [{"name": "蓝药", "qty": 2, "effect": "恢复2HP"}]
        sheet["hp"] = 3
        sheet["max_hp"] = 10
        if "hp" in sheet.get("resources", {}):
            sheet["resources"]["hp"].update(current=3, max=10)
    await inst.start_round()

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "inventory_consume", "player": mate, "item": "蓝药", "quantity": 1},
                        {"kind": "resource_delta", "player": mate, "resource": "hp", "delta": -2},
                    ],
                },
            }],
            10,
            "fake",
        )

    swipe_phase = {"active": False}

    async def fake_call(*args, **kwargs):
        if swipe_phase["active"]:
            return _llm_text("你看看远处的码头。", [f"USE:{mate}:蓝药", f"HP:{mate}:-2"])
        return _llm_text("你站在码头上看着远处的风景。", ["SCENE:码头"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我看看风景")
    assert await inst.advance_round()
    await api._handler.process_round(inst)

    mate_sheet = inst.get_character_sheet(mate)
    assert _item_qty(mate_sheet, "蓝药") == 2
    assert mate_sheet["hp"] == 3

    # Swipe rewriting must enforce the same acting-player boundary.
    swipe_phase["active"] = True
    rewritten = await api._handler.generate_swipe(inst, inst.log[-1]["round"])
    assert rewritten
    mate_sheet = inst.get_character_sheet(mate)
    assert _item_qty(mate_sheet, "蓝药") == 2
    assert mate_sheet["hp"] == 3


# ---------- 2. Damage basis + confirmed facts ----------


def test_planner_rejects_negative_hp_without_failed_check_and_allows_with_failure() -> None:
    inst = GameInstance(game_key=("web", "dmg-basis", "gm"))
    inst.players["p1"] = {
        "character_name": "Hero",
        "character_sheet": {
            "hp": 10,
            "max_hp": 10,
            "resources": {"hp": {"current": 10, "min": 0, "max": 10}},
        },
    }

    # No checks -> negative HP rejected, positive healing still works.
    checks.replace_last_checks(inst, [])
    rejected = apply_planned_state_mutations(
        inst,
        [{"player": "p1", "kind": "resource_delta", "resource": "hp", "delta": -3}],
    )
    assert rejected[0]["status"] == "rejected"
    assert rejected[0]["code"] == "DAMAGE_REQUIRES_FAILED_CHECK"
    assert inst.get_character_sheet("p1")["hp"] == 10

    # Successful check -> still rejected.
    checks.replace_last_checks(inst, [{"actor_uid": "p1", "verdict": "成功"}])
    rejected_after_pass = apply_planned_state_mutations(
        inst,
        [{"player": "p1", "kind": "resource_delta", "resource": "hp", "delta": -3}],
    )
    assert rejected_after_pass[0]["status"] == "rejected"
    assert rejected_after_pass[0]["code"] == "DAMAGE_REQUIRES_FAILED_CHECK"
    assert inst.get_character_sheet("p1")["hp"] == 10

    # Failed check -> allowed and synced.
    checks.replace_last_checks(inst, [{"actor_uid": "p1", "verdict": "失败"}])
    applied = apply_planned_state_mutations(
        inst,
        [{"player": "p1", "kind": "resource_delta", "resource": "hp", "delta": -3}],
    )
    assert applied[0]["status"] == "applied"
    assert applied[0]["after"] == 7
    sheet = inst.get_character_sheet("p1")
    assert sheet["hp"] == 7
    assert sheet["resources"]["hp"]["current"] == 7


@pytest.mark.parametrize("mode", ["hp_tag", "hp_plan", "hp_both"])
@pytest.mark.asyncio
async def test_unresolved_damage_never_persists_in_hp_or_confirmed_items(
    web_api, tmp_path, monkeypatch, mode,
) -> None:
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_fantasy")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_fantasy")
    created = await api.create_game(
        "template_world",
        f"Damage Guard {mode}",
        rule_id="freeform_fantasy",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    await inst.activate()
    sheet = inst.get_character_sheet(hero)
    sheet["hp"] = 3
    sheet["max_hp"] = 10
    if "hp" in sheet.get("resources", {}):
        sheet["resources"]["hp"].update(current=3, max=10)
    await inst.start_round()

    mut = []
    tags = ["CONFIRMED:损失两点生命值"]
    if mode in ("hp_plan", "hp_both"):
        mut.append({"kind": "resource_delta", "player": hero, "resource": "hp", "delta": -2})
    if mode in ("hp_tag", "hp_both"):
        tags.append(f"HP:{hero}:-2")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": mut}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("落石击中肩膀，损失两点生命值。", tags)

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我看看四周")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert inst.get_character_sheet(hero)["hp"] == 3
    assert list(module_hooks.narrative_view(inst)["confirmed_items"]) == []


def test_discard_unresolved_player_damage_uses_explicit_check_results_for_swipe() -> None:
    inst = GameInstance(game_key=("web", "swipe-dmg", "gm"))
    inst.players["p1"] = {"character_name": "Hero", "character_sheet": {"hp": 10, "max_hp": 10}}
    # Live checks cleared after round, but target_entry had a failed check.
    checks.replace_last_checks(inst, [])
    keep_update = {"players": {"p1": {"hp_change": -3}}}
    discarded_with_fail = discard_unresolved_player_damage(
        inst, keep_update, check_results=[{"actor_uid": "p1", "verdict": "失败"}],
    )
    assert discarded_with_fail == []
    assert keep_update["players"]["p1"]["hp_change"] == -3

    # Live checks has a failure from a later round, but target_entry had NO failed check.
    checks.replace_last_checks(inst, [{"actor_uid": "p1", "verdict": "失败"}])
    drop_update = {"players": {"p1": {"hp_change": -3}}}
    discarded_without_fail = discard_unresolved_player_damage(
        inst, drop_update, check_results=[],
    )
    assert len(discarded_without_fail) == 1
    assert drop_update == {"players": {}}


# ---------- 3. Resource recovery policy & synchronized balances ----------


@pytest.mark.parametrize(
    "case,resource,initial,delta,expected",
    [
        ("san_plan", "sanity", 40, 4, 40),
        ("luck_plan", "luck", 40, 4, 40),
        ("san_zero", "sanity", 0, 4, 0),
        ("san_loss", "sanity", 40, -4, 36),
        ("san_alias_loss", "san", 40, -4, 36),
    ],
)
@pytest.mark.asyncio
async def test_coc_planner_resource_policy_and_synced_balances(
    web_api, tmp_path, monkeypatch, case, resource, initial, delta, expected,
) -> None:
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_coc")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_coc")
    created = await api.create_game(
        "template_world",
        f"CoC Resource {case}",
        rule_id="freeform_coc",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    await inst.activate()
    sheet = inst.get_character_sheet(hero)
    canonical = "sanity" if resource in ("san", "sanity") else "luck"
    for key in ("sanity", "luck"):
        val = initial if key == canonical else 40
        sheet[key] = val
        sheet[f"max_{key}"] = 99
        sheet.setdefault("resources", {})[key] = {"current": val, "max": 99, "min": 0}
    await inst.start_round()

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "resource_delta", "player": hero, "resource": resource, "delta": delta},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你在长椅上休息了一会儿。", ["SCENE:长椅"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我在长椅上休息片刻")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    public_sheet = api.list_characters(created["game_key"], viewer_is_gm=False)["players"][0]["character_sheet"]
    assert public_sheet[canonical] == expected
    assert public_sheet["resources"][canonical]["current"] == expected


# ---------- 4. Unpriced purchase swipe barrier ----------


@pytest.mark.asyncio
async def test_unpriced_purchase_stays_blocked_on_swipe_even_after_reload(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_fantasy")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_fantasy")
    created = await api.create_game(
        "template_world",
        "Unpriced Swipe Barrier",
        rule_id="freeform_fantasy",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    await inst.activate()
    await inst.start_round()

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "economy_actions": [
                        {"type": "purchase", "player": hero, "target": "银杯", "price_source": "none"},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("店主递过一只银杯。", [f"LOOT:{hero}:银杯"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我买银杯")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert _item_qty(inst.get_character_sheet(hero), "银杯") == 0
    round_num = inst.log[-1]["round"]

    # Simulate save & reload (in-memory round_unpriced_purchase_intents is gone).
    await reg.save(inst)
    reg._instances.pop(inst.game_key, None)
    reloaded = await reg.load(inst.game_key)
    assert reloaded is not None
    assert reloaded.round_unpriced_purchase_intents == []

    # Swiping the reloaded round must STILL block unpriced LOOT delivery.
    rewritten = await api._handler.generate_swipe(reloaded, round_num)
    assert rewritten
    assert _item_qty(reloaded.get_character_sheet(hero), "银杯") == 0

    # Explicit FREE_GRANT during swipe must still be allowed when narrated free.
    async def fake_free_grant_call(*args, **kwargs):
        return _llm_text(
            "店主笑道这只银杯送你了。",
            [f"LOOT:{hero}:银杯", f"FREE_GRANT:{hero}:银杯"],
        )

    monkeypatch.setattr(llm, "call", fake_free_grant_call)
    rewritten_free = await api._handler.generate_swipe(reloaded, round_num)
    assert rewritten_free
    assert _item_qty(reloaded.get_character_sheet(hero), "银杯") == 1
    from src.commands.economy_effects import unpriced_purchase_notice
    assert unpriced_purchase_notice(reloaded.language) not in (
        reloaded.log[-1].get("state_changes") or []
    )


@pytest.mark.asyncio
async def test_coc_planner_san_loss_to_zero_triggers_permanent_insanity(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_coc")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_coc")
    created = await api.create_game(
        "template_world",
        "CoC Planner Permanent Insanity",
        rule_id="freeform_coc",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    await inst.activate()
    sheet = inst.get_character_sheet(hero)
    sheet["sanity"] = 10
    sheet["max_sanity"] = 99
    sheet.setdefault("resources", {})["sanity"] = {"current": 10, "max": 99, "min": 0}
    await inst.start_round()

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "resource_delta", "player": hero, "resource": "sanity", "delta": -20},
                    ],
                },
            }],
            10,
            "fake",
        )

    seen_prompts: list[str] = []

    async def fake_call(*args, **kwargs):
        seen_prompts.append(str(kwargs.get("user_message") or (args[1] if len(args) > 1 else "")))
        return _llm_text("不可名状的真相击碎了你的理智。", ["SCENE:祭坛"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "直视祭坛")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    # Player's action must still reach narration on the turn their sanity drops to 0.
    assert seen_prompts and "直视祭坛" in seen_prompts[0]
    assert "本轮没有玩家行动" not in seen_prompts[0]

    final_sheet = inst.get_character_sheet(hero)
    assert final_sheet["sanity"] == 0
    assert final_sheet["resources"]["sanity"]["current"] == 0
    assert final_sheet.get("deceased") is True
    assert final_sheet.get("death_cause") == "永久疯狂"


# ---------- 5. Adversarial review regression coverage ----------


@pytest.mark.asyncio
async def test_e2e_failed_check_allows_planner_hp_damage_and_keeps_confirmed(
    web_api, tmp_path, monkeypatch,
) -> None:
    """P0 regression: planner checks must roll before planner state_mutations evaluate HP."""
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_fantasy")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_fantasy")
    created = await api.create_game(
        "template_world",
        "Failed Check Planner Damage",
        rule_id="freeform_fantasy",
        players=[{"character_name": "Hero", "attributes": {"dex": 10}, "gold": 20}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    await inst.activate()
    sheet = inst.get_character_sheet(hero)
    sheet["hp"] = 8
    sheet["max_hp"] = 10
    if "hp" in sheet.get("resources", {}):
        sheet["resources"]["hp"].update(current=8, max=10)
    await inst.start_round()

    # Force a deterministic failed roll on DC 25.
    monkeypatch.setattr("random.randint", lambda a, b: 1)

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [{
                        "player": hero,
                        "attribute": "dex",
                        "reason": "躲避落石",
                        "target": 20,
                        "dc_reason": "落石突然塌方",
                    }],
                    "state_mutations": [
                        {"kind": "resource_delta", "player": hero, "resource": "hp", "delta": -3},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("落石砸中肩膀，你受了伤。", ["CONFIRMED:被落石砸伤"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "躲开落石")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert inst.get_character_sheet(hero)["hp"] == 5
    assert "被落石砸伤" in list(module_hooks.narrative_view(inst)["confirmed_items"])


@pytest.mark.asyncio
async def test_staged_solo_player_roll_preserves_state_mutations_and_blocks_confirmed(
    web_api, tmp_path, monkeypatch,
) -> None:
    """P1 regression: StagedGameTransaction publish must preserve STATE_MUTATIONS receipts."""
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_fantasy")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_fantasy")
    created = await api.create_game(
        "template_world",
        "Staged Solo Guard",
        rule_id="freeform_fantasy",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    inst.configure_session(solo_mode=True)
    checks.set_player_roll_mode(inst, "self")
    await inst.activate()
    sheet = inst.get_character_sheet(hero)
    sheet["hp"] = 5
    sheet["max_hp"] = 10
    await inst.start_round()

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "resource_delta", "player": hero, "resource": "hp", "delta": -2},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("落石击中肩膀。", ["CONFIRMED:损失两点生命值"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我看看四周")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert inst.get_character_sheet(hero)["hp"] == 5
    assert list(module_hooks.narrative_view(inst)["confirmed_items"]) == []


@pytest.mark.asyncio
async def test_swipe_blocks_priced_table_offer_and_does_not_leak_later_unpriced_intents(
    web_api, tmp_path, monkeypatch,
) -> None:
    """P1 regressions: priced offer stays blocked on swipe; R2 unpriced does not pollute R1 swipe."""
    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_fantasy")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_fantasy")
    created = await api.create_game(
        "template_world",
        "Swipe Economy Isolation",
        rule_id="freeform_fantasy",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 50}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    await inst.activate()
    await inst.start_round()

    phase = {"step": "r1_gift"}

    async def fake_plan(*args, **kwargs):
        if phase["step"] == "r1_gift":
            return LLMToolResponse(
                [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": []}}],
                10,
                "fake",
            )
        if phase["step"] == "r2_unpriced":
            return LLMToolResponse(
                [{
                    "name": DICE_CHECKS_TOOL_NAME,
                    "arguments": {
                        "checks": [],
                        "economy_actions": [
                            {"type": "purchase", "player": hero, "target": "金杯", "price_source": "none"},
                        ],
                    },
                }],
                10,
                "fake",
            )
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "economy_actions": [{
                        "type": "purchase",
                        "player": hero,
                        "target": "银杯",
                        "amount": 5,
                        "unit": "unit",
                        "amount_scope": "total",
                        "price_source": "player_stated",
                        "evidence": "我出5金币买银杯",
                    }],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        if phase["step"] == "r1_gift":
            return _llm_text("路人送了你一只金杯。", [f"LOOT:{hero}:金杯"])
        if phase["step"] == "r1_swipe":
            return _llm_text("路人改口送你一只金杯。", [f"LOOT:{hero}:金杯"])
        if phase["step"] == "r2_unpriced":
            return _llm_text("店主摆出金杯。", ["SCENE:集市"])
        if phase["step"] == "r2_priced":
            return _llm_text("店主递过银杯。", [f"LOOT:{hero}:银杯"])
        return _llm_text(
            "店主笑道送你了。",
            [f"LOOT:{hero}:银杯", f"FREE_GRANT:{hero}:银杯"],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    # Round 1: legitimate gift of 金杯 (no unpriced intent on R1).
    await inst.add_action(hero, "和路人打招呼")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    r1_num = inst.log[-1]["round"]
    assert _item_qty(inst.get_character_sheet(hero), "金杯") == 1

    # Round 2: unpriced purchase of 金杯 sets live instance.round_unpriced_purchase_intents.
    phase["step"] = "r2_unpriced"
    await inst.add_action(hero, "我买金杯")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    assert inst.round_unpriced_purchase_intents

    # Swiping historical Round 1 must NOT be blocked by Round 2's unpriced intent.
    phase["step"] = "r1_swipe"
    assert await api._handler.generate_swipe(inst, r1_num)
    assert _item_qty(inst.get_character_sheet(hero), "金杯") == 1

    # Now run a priced table_offer round (5 gold for 银杯), then swipe it:
    # reversing the offer must NOT let swipe deliver 银杯 for free, even with FREE_GRANT.
    phase["step"] = "r2_priced"
    await inst.add_action(hero, "我出5金币买银杯")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    r2_num = inst.log[-1]["round"]
    from src.engine.modules import economy_state
    priced_proposals = [
        p for p in economy_state.state(inst)["proposals"]
        if p.get("kind") == "purchase" and p.get("round") == r2_num and p.get("status") == "pending"
    ]
    assert len(priced_proposals) == 1
    assert _item_qty(inst.get_character_sheet(hero), "银杯") == 0

    phase["step"] = "r2_priced_swipe"
    assert await api._handler.generate_swipe(inst, r2_num)
    assert _item_qty(inst.get_character_sheet(hero), "银杯") == 0


def test_resource_delta_san_alias_legacy_field_case_sync_and_malformed_sheet() -> None:
    """P1 regressions: legacy san field cannot bypass CoC recovery; case sync & malformed inputs safe."""
    instance = SimpleNamespace(
        players={
            "p1": {
                "character_name": "Investigator",
                "character_sheet": {
                    "san": 40,
                    "sanity": 40,
                    "max_sanity": 99,
                    "mp": 8,
                    "max_mp": 10,
                    "resources": {
                        "sanity": {"current": 40, "min": 0, "max": 99},
                        "MP": {"current": 3, "min": 0, "max": 10},  # stale & uppercase
                    },
                },
            },
            "bad": {
                "character_name": "Malformed",
                "character_sheet": {
                    "sanity": "not-a-number",
                    "resources": {"sanity": {"current": 20, "min": 0, "max": 99}},
                },
            },
        },
        modules={},
    )

    receipts = apply_planned_state_mutations(
        instance,
        [
            {"player": "p1", "kind": "resource_delta", "resource": "san", "delta": 5},
            {"player": "p1", "kind": "resource_delta", "resource": "mp", "delta": -2},
            {"player": "bad", "kind": "resource_delta", "resource": "sanity", "delta": -3},
        ],
        recovery_policy_active=True,
        managed_recovery_resources=frozenset({"sanity", "luck"}),
    )

    # Legacy "san" key must NOT bypass active CoC recovery policy.
    assert receipts[0]["status"] == "rejected"
    assert receipts[0]["code"] == "RECOVERY_REQUIRES_AUTHORIZATION"
    assert instance.players["p1"]["character_sheet"]["san"] == 40
    assert instance.players["p1"]["character_sheet"]["sanity"] == 40

    # Top-level sheet["mp"] (8) takes authority over stale resources["MP"] (3), and both sync to 6.
    assert receipts[1]["status"] == "applied"
    assert receipts[1]["before"] == 8
    assert receipts[1]["after"] == 6
    assert instance.players["p1"]["character_sheet"]["mp"] == 6
    assert instance.players["p1"]["character_sheet"]["resources"]["MP"]["current"] == 6

    # Malformed string in sheet["sanity"] never raises; falls back cleanly to pool current (20 -> 17).
    assert receipts[2]["status"] == "applied"
    assert receipts[2]["after"] == 17
    assert instance.players["bad"]["character_sheet"]["sanity"] == 17
    assert instance.players["bad"]["character_sheet"]["resources"]["sanity"]["current"] == 17


@pytest.mark.asyncio
async def test_malformed_resource_recovery_fails_closed_before_check_planning(
    web_api, tmp_path, monkeypatch,
) -> None:
    """P1 regression: malformed resource_recovery must raise ValueError, never degrade offline."""
    import json

    api, _, reg, llm, _ = web_api
    _copy_rule_templates(tmp_path, "freeform_coc")
    write_world(tmp_path / "worlds", "template_world", default_rule="freeform_coc")

    created = await api.create_game(
        "template_world",
        "Bad Recovery Policy",
        rule_id="freeform_coc",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    inst = reg.get(api._parse_key(created["game_key"]))
    hero = next(iter(inst.players))
    inst.gm_uid = hero
    await inst.activate()
    await inst.start_round()

    # Corrupt the rule file after game creation to exercise round_checks fail-closed guard.
    bad_rule_path = tmp_path / "rules" / "freeform_coc.json"
    rule_data = json.loads(bad_rule_path.read_text(encoding="utf-8"))
    rule_data["resource_recovery"] = {"version": 99, "policy": "unknown", "luck_recovery": "always"}
    bad_rule_path.write_text(json.dumps(rule_data, ensure_ascii=False), encoding="utf-8")

    called = {"plan": False}

    async def should_not_plan(*args, **kwargs):
        called["plan"] = True
        return LLMToolResponse([], 0, "fake")

    monkeypatch.setattr(llm, "call_tools", should_not_plan, raising=False)
    await inst.add_action(hero, "休息片刻")
    assert await inst.try_advance()

    with pytest.raises(ValueError, match="resource_recovery"):
        await api._handler.process_round(inst)
    assert called["plan"] is False
