"""Phase 4 state consistency regression tests ("rewind and replay").

Covers:
1. Full round rollback of XP (base + bonus), level-up stat deltas, and NPC
   create/update changes across both planner state_mutations and narration tags.
2. Replay idempotency after rollback (replaying a rewound round cannot
   duplicate XP or stack discarded rewards).
3. Swipe branch cut of discarded NPCs and XP rewards while preserving the
   rewritten round's own base + bonus XP.
4. Snapshot deep-copy isolation so restoring players never aliases the log
   entry snapshot.
"""

from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from src.commands.check_planner import DICE_CHECKS_TOOL_NAME
from src.engine import module_hooks
from src.engine.game_instance import GameInstance
from src.engine.round_snapshots import restore_players, snapshot_players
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
    sheet["xp"] = 0
    sheet["level"] = 1
    await inst.start_round()
    return api, created["game_key"], reg, llm, inst, hero


# ---------- 1. XP rollback & replay idempotency ----------


@pytest.mark.asyncio
async def test_rollback_restores_xp_and_replay_does_not_duplicate_xp(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, game_key, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "XP Rewind Repeat")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你完成了任务，获得 25 点额外经验。", [f"XP:{hero}:25"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我完成任务")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    assert inst.get_character_sheet(hero)["xp"] == 35

    rolled = await api.rollback_round(game_key)
    assert rolled["ok"] is True
    assert inst.get_character_sheet(hero)["xp"] == 0

    # Replay the exact same round: XP must land at 35, never 70.
    await inst.add_action(hero, "我完成任务")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    assert inst.get_character_sheet(hero)["xp"] == 35


@pytest.mark.asyncio
async def test_rollback_restores_level_up_stats_when_crossing_threshold(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, game_key, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Level Up Rewind")
    sheet = inst.get_character_sheet(hero)
    sheet["xp"] = 90
    sheet["level"] = 1
    sheet["max_hp"] = 10
    sheet["hp"] = 10

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你击败了强敌。", [f"XP:{hero}:50"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "我完成试炼")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    after_sheet = inst.get_character_sheet(hero)
    assert after_sheet["level"] >= 2

    rolled = await api.rollback_round(game_key)
    assert rolled["ok"] is True
    rewound = inst.get_character_sheet(hero)
    assert rewound["xp"] == 90
    assert rewound["level"] == 1
    assert rewound["max_hp"] == 10
    assert rewound["hp"] == 10


# ---------- 2. NPC rollback (both planner npc_upsert and narrator NPC tag) ----------


@pytest.mark.parametrize("via_planner", [True, False])
@pytest.mark.asyncio
async def test_rollback_removes_round_added_npcs_and_restores_modified_npcs(
    web_api, tmp_path, monkeypatch, via_planner,
) -> None:
    api, game_key, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, f"NPC Rewind {via_planner}")
    inst.npcs["老铁匠"] = {"name": "老铁匠", "relation": "neutral", "tier": "neutral", "hp": 20, "max_hp": 20}

    async def fake_plan(*args, **kwargs):
        muts = (
            [
                {"kind": "npc_upsert", "npc_name": "林克", "npc_relation": "neutral"},
                {"kind": "npc_upsert", "npc_name": "老铁匠", "npc_relation": "hostile"},
                {"kind": "scene_change", "scene": "码头"},
            ]
            if via_planner
            else []
        )
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": muts}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        tags = [] if via_planner else ["NPC:林克:neutral", "NPC:老铁匠:hostile", "SCENE:码头"]
        return _llm_text("你在码头见到了林克。", tags)

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "去码头找林克")
    assert await inst.try_advance()
    await api._handler.process_round(inst)

    assert "林克" in inst.npcs
    if via_planner:
        assert inst.npcs["老铁匠"]["relation"] == "hostile"

    rolled = await api.rollback_round(game_key)
    assert rolled["ok"] is True
    assert "林克" not in inst.npcs
    assert inst.npcs["老铁匠"]["relation"] == "neutral"
    assert inst.get_character_sheet(hero)["xp"] == 0


# ---------- 3. Swipe rewinds discarded NPC & XP cleanly ----------


@pytest.mark.asyncio
async def test_swipe_rewinds_discarded_npc_and_recomputes_branch_xp(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, game_key, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Swipe NPC XP")
    phase = {"swipe": False}

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        if phase["swipe"]:
            return _llm_text("你独自站在空荡荡的码头。", ["SCENE:空码头"])
        return _llm_text("林克交给你秘密任务。", ["NPC:林克:friendly", f"XP:{hero}:25", "SCENE:码头"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "去码头看看")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    round_num = inst.log[-1]["round"]
    assert "林克" in inst.npcs
    assert inst.get_character_sheet(hero)["xp"] == 35

    # A later independent NPC must survive both a rewrite and the next undo.
    inst.npcs["vendor"] = {"name": "vendor", "hp": 8}
    phase["swipe"] = True
    assert await api._handler.generate_swipe(inst, round_num)
    assert inst.npcs["vendor"]["hp"] == 8
    assert "林克" not in inst.npcs
    # Rewritten branch has no bonus XP tag, so only base +10 XP applies.
    assert inst.get_character_sheet(hero)["xp"] == 10
    assert module_hooks.narrative_view(inst).get("scene") == "空码头"
    assert (await api.rollback_round(game_key))["ok"]
    assert inst.npcs["vendor"]["hp"] == 8
    assert "林克" not in inst.npcs


# ---------- 4. Snapshot deep-copy isolation ----------


def test_restore_players_does_not_alias_snapshot_lists() -> None:
    inst = GameInstance(("web", "alias-check", "gm"))
    inst.players["p1"] = {
        "character_name": "Hero",
        "character_sheet": {
            "hp": 10,
            "max_hp": 10,
            "xp": 0,
            "level": 1,
            "inventory": [{"name": "蓝药", "qty": 2}],
            "equipment": [],
            "key_items": [],
        },
    }
    snap = snapshot_players(inst)
    restore_players(inst, snap)
    inst.get_character_sheet("p1")["inventory"][0]["qty"] = 0
    assert snap["p1"]["inventory"][0]["qty"] == 2


# ---------- 5. Adversarial review regressions (P0/P1/P2) ----------


def test_level_up_points_and_newly_created_fields_do_not_leak_across_rollback() -> None:
    inst = GameInstance(("web", "points-leak", "gm"))
    inst.players["p1"] = {
        "character_name": "Hero",
        "character_sheet": {
            "hp": 10,
            "max_hp": 10,
            "xp": 90,
            "level": 1,
            "attr_points_max": 20,
            "inventory": [],
            "equipment": [],
            "key_items": [],
        },
    }
    snap = snapshot_players(inst)
    cs = inst.get_character_sheet("p1")
    cs["level"] = 2
    cs["xp"] = 50
    cs["level_up_points"] = 2
    cs["attr_points_max"] = 22
    cs["cyberware"] = [{"name": "神经接口"}]
    cs["spells_known"] = ["火球术"]
    cs["mana"] = 10
    cs["mp"] = 8

    restore_players(inst, snap)
    restored = inst.get_character_sheet("p1")
    assert restored["level"] == 1
    assert restored["xp"] == 90
    assert "level_up_points" not in restored
    assert restored["attr_points_max"] == 20
    assert "cyberware" not in restored
    assert "spells_known" not in restored
    assert "mana" not in restored
    assert "mp" not in restored


@pytest.mark.asyncio
async def test_legacy_save_without_xp_snapshot_does_not_double_grant_on_swipe(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Legacy Swipe XP")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你重新观察了码头。", ["SCENE:旧码头"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "检查旧码头")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    round_num = inst.log[-1]["round"]
    assert inst.get_character_sheet(hero)["xp"] == 10

    # Simulate a legacy log entry created before Phase 4 (no xp/level/pre_npcs).
    inst.log[-1]["pre_state_snapshot"][hero].pop("xp", None)
    inst.log[-1]["pre_state_snapshot"][hero].pop("level", None)
    inst.log[-1].pop("pre_npcs", None)
    inst.log[-1].pop("pre_state_npcs", None)
    inst.npcs["old_npc"] = {"name": "老水手", "status": "alive"}

    assert await api._handler.generate_swipe(inst, round_num)
    # Legacy save must neither double-grant XP nor wipe existing NPCs.
    assert inst.get_character_sheet(hero)["xp"] == 10
    assert "old_npc" in inst.npcs


@pytest.mark.asyncio
async def test_authoritative_dnd2024_swipe_does_not_run_generic_xp_growth(
    web_api, tmp_path, monkeypatch,
) -> None:
    from src.engine.modules import ruleset_runtime

    api, _, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Auth Swipe XP")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("你挥剑击退了地精。", [f"XP:{hero}:120"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "挥剑迎战")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    round_num = inst.log[-1]["round"]

    # Bind authoritative D&D 2024 runtime and reset sheet to level 1 / 0 XP.
    ruleset_runtime.bind(inst, {"id": "core:dnd2024", "state_schema_version": 1})
    inst.log[-1]["pre_state_snapshot"][hero]["xp"] = 0
    inst.log[-1]["pre_state_snapshot"][hero]["level"] = 1

    assert await api._handler.generate_swipe(inst, round_num)
    cs = inst.get_character_sheet(hero)
    assert cs["xp"] == 0
    assert cs["level"] == 1


@pytest.mark.asyncio
async def test_swipe_preserves_planner_npc_upsert_via_pre_state_npcs(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, game_key, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Swipe Planner NPC")
    phase = {"swipe": False}

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [
                        {"kind": "npc_upsert", "npc_name": "船长", "npc_relation": "friendly"},
                    ],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        if phase["swipe"]:
            return _llm_text("船长沉默地站在船头。", ["SCENE:船头"])
        return _llm_text("船长向你挥手，旁边的线人也走了过来。", ["NPC:线人:neutral"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "登船见船长")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    round_num = inst.log[-1]["round"]
    assert "船长" in inst.npcs
    assert "线人" in inst.npcs

    # Swipe only rewrites narration (T3 -> T4): Planner's authoritative NPC stays,
    # while narration-only NPC from the discarded branch is cleared.
    phase["swipe"] = True
    assert await api._handler.generate_swipe(inst, round_num)
    assert "船长" in inst.npcs
    assert "线人" not in inst.npcs

    # Full rollback (T1) clears Planner's NPC as well.
    rolled = await api.rollback_round(game_key)
    assert rolled["ok"] is True
    assert "船长" not in inst.npcs


@pytest.mark.asyncio
async def test_rollback_restores_pre_npcs_before_combat_extension_hook(
    web_api, tmp_path, monkeypatch,
) -> None:
    from src.engine.modules import combat_extension_state

    api, game_key, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "CombatExt NPC Rollback")

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{"name": DICE_CHECKS_TOOL_NAME, "arguments": {"checks": [], "state_mutations": []}}],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        return _llm_text("哥布林受了伤。", ["SCENE:洞穴"])

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    inst.npcs["goblin"] = {"name": "哥布林", "hp": 20}
    # Simulate combat_extension capturing pre-action NPC hp=20, then lowering it to 5
    # before judgment entry (so judgment-entry pre_npcs sees hp=5).
    combat_extension_state.capture_combat_extension_snapshot(inst, {"npc:goblin": ("hp",)})
    inst.npcs["goblin"]["hp"] = 5

    await inst.add_action(hero, "观察哥布林")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    assert inst.log[-1]["pre_npcs"]["goblin"]["hp"] == 5

    rolled = await api.rollback_round(game_key)
    assert rolled["ok"] is True
    # ROUND_REWIND_RESTORE must run AFTER pre_npcs restore, bringing goblin back to 20.
    assert inst.npcs["goblin"]["hp"] == 20


@pytest.mark.asyncio
async def test_deferred_economy_swipe_still_grants_base_xp_immediately(
    web_api, tmp_path, monkeypatch,
) -> None:
    api, _, _, llm, inst, hero = await _setup_fantasy_game(web_api, tmp_path, "Deferred Economy Swipe XP")
    phase = {"swipe": False}

    async def fake_plan(*args, **kwargs):
        return LLMToolResponse(
            [{
                "name": DICE_CHECKS_TOOL_NAME,
                "arguments": {
                    "checks": [],
                    "state_mutations": [],
                },
            }],
            10,
            "fake",
        )

    async def fake_call(*args, **kwargs):
        if phase["swipe"]:
            return _llm_text(
                "村长欣喜地递上一袋悬赏金币。",
                [f"GOLD:{hero}:+15:完成护送悬赏", f"XP:{hero}:30"],
            )
        return _llm_text(
            "村长拿出悬赏金作为报酬。",
            [f"GOLD:{hero}:+15:完成悬赏任务", f"XP:{hero}:25"],
        )

    monkeypatch.setattr(llm, "call_tools", fake_plan, raising=False)
    monkeypatch.setattr(llm, "call", fake_call)

    await inst.add_action(hero, "向村长领取悬赏")
    assert await inst.try_advance()
    await api._handler.process_round(inst)
    round_num = inst.log[-1]["round"]
    # Normal round with deferred economy grants base +10 XP immediately (bonus +25 deferred).
    assert inst.get_character_sheet(hero)["xp"] == 10

    phase["swipe"] = True
    assert await api._handler.generate_swipe(inst, round_num)
    # Rewritten swipe with deferred economy must match normal round: base +10 XP immediate.
    assert inst.get_character_sheet(hero)["xp"] == 10
