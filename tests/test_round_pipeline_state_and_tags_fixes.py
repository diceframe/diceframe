"""Regression tests for PR 2: round pipeline state, solo roll, GM review reload, tags, swipe, and i18n residuals."""

from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from src.commands.dice_resolver import DiceResolver
from src.commands.economy_effects import defer_narrative_effects
from src.commands import gm_review_flow
from src.commands.item_category_resolver import ItemCategoryResolver
from src.commands.narrative_quality import build_narrative_review_state
from src.commands.round_checks import CheckPreparationContext, prepare_round_checks_ai
from src.commands.round_processor import RoundProcessor
from src.commands.state_update_applier import StateUpdateApplier
from src.commands.swipe_generator import SwipeGenerator
from src.commands.tag_parser import parse_tag_state
from src.engine import module_hooks
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import checks, combat_transcript, game_config, gm_review, investigation, world_reports
from src.engine.world_state import apply_world_ops, world_clock
from src.llm.context_builder import _compact_state_view
from src.llm.item_view import _related_item_details, prepare_item_views
from src.llm.world_prompt import world_projection_scope
from src.memory.recall import format_recalled
from src.rules.rule_system import RuleSystem
from src.rulesets.automation import summarize_automation_batches


# ---- N-A6: instance.rule_id takes precedence over world default_rule --------


def test_item_category_resolver_and_state_applier_use_instance_rule_id(tmp_path: Path) -> None:
    rules_dir = tmp_path / "rules"
    worlds_dir = tmp_path / "worlds"
    rules_dir.mkdir()
    worlds_dir.mkdir()

    default_rule = {
        "rule_id": "world_default",
        "rule_name": "Default",
        "dice_system": "d20",
        "attributes": [],
        "item_categories": {"misc": ["relic"]},
    }
    chosen_rule = {
        "rule_id": "chosen_rule",
        "rule_name": "Chosen",
        "dice_system": "d20",
        "attributes": [],
        "item_categories": {"key_item": ["relic"]},
    }
    (rules_dir / "world_default.json").write_text(json.dumps(default_rule), encoding="utf-8")
    (rules_dir / "chosen_rule.json").write_text(json.dumps(chosen_rule), encoding="utf-8")

    loader = lambda _wid, _lang="": {"default_rule": "world_default"}
    instance = GameInstance(
        game_key=("web", "na6", "gm"),
        world_id="w1",
        rule_id="chosen_rule",
        language="en",
    )

    resolver = ItemCategoryResolver(rules_dir, worlds_dir, loader)
    assert resolver.load_categories(instance) == {"key_item": ["relic"]}

    applier = StateUpdateApplier(rules_dir, worlds_dir, loader)
    loaded_by_applier = []
    orig_load_active = applier._load_active_rule

    def spy_active(inst):
        rule = orig_load_active(inst)
        loaded_by_applier.append(rule.rule_id if rule else None)
        return rule

    applier._load_active_rule = spy_active  # type: ignore[method-assign]
    applier.apply_state_update(instance, {"players": {}, "npcs": {}, "loot": []})
    assert loaded_by_applier == ["chosen_rule"]


# ---- N-A7: Solo player roll defers state_mutations & world_time_advance -----


@pytest.mark.asyncio
async def test_solo_player_roll_defers_state_mutations_and_world_time_until_settle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    instance = GameInstance(game_key=("web", "na7", "gm"), gm_uid="p1", language="en")
    instance.players["p1"] = {
        "user_id": "p1",
        "character_name": "Hero",
        "control_mode": "human",
        "character_sheet": {
            "hp": 20,
            "max_hp": 20,
            "attributes": {"str": 10},
            "inventory": [{"name": "Ration", "qty": 2, "instance_id": "inst-1"}],
            "equipment": [],
        },
    }
    instance.action_queue = [{"user_id": "p1", "text": "force the gate"}]
    instance.state = GameState.ACTIVE_JUDGMENT
    game_config.replace_solo_mode(instance, True)
    checks.set_player_roll_mode(instance, "self")
    instance.world_state["clock"] = {"day": 1, "minute": 600}

    rule = RuleSystem({
        "rule_id": "test_solo",
        "dice_system": "d20",
        "attributes": [{"key": "str", "name": "Strength"}],
    })

    async def fake_plan_round_checks(inst, *_args, **_kwargs):
        return (
            [
                (
                    inst.action_queue[0],
                    {
                        "check_id": "chk-1",
                        "actor_uid": "p1",
                        "actor_name": "Hero",
                        "attribute": "str",
                        "target": 15,
                        "label": "Strength",
                        "dice_system": "d20",
                    },
                )
            ],
            {
                "available": True,
                "calls": 1,
                "total_tokens": 10,
                "state_mutations": [
                    {
                        "kind": "inventory_consume",
                        "player": "p1",
                        "item": "Ration",
                        "item_instance_id": "inst-1",
                        "qty": 1,
                    },
                    {
                        "kind": "resource_delta",
                        "player": "p1",
                        "resource": "hp",
                        "delta": -5,
                        "reason": "gate trap",
                    },
                ],
                "world_time_advance": {"minutes": 30},
            },
        )

    import src.commands.round_checks as round_checks_mod

    monkeypatch.setattr(round_checks_mod, "plan_round_checks", fake_plan_round_checks)
    # Force check failure on settle so hp delta -5 passes failed_check validation.
    monkeypatch.setattr(
        round_checks_mod,
        "build_dice_constraint_block",
        lambda inst, *_a, **_k: checks.record(
            inst,
            {
                "check_id": "chk-1",
                "actor_uid": "p1",
                "actor_name": "Hero",
                "verdict": "failure",
                "verdict_code": "failure",
                "success": False,
                "total": 4,
                "target": 15,
            },
        ) or "",
    )

    registry = SimpleNamespace(get=lambda _key: instance)
    ctx = CheckPreparationContext(
        registry=registry,
        llm_client=object(),
        check_llm_client=None,
        check_model_enabled=False,
        _dice=DiceResolver(),
        _prompt=SimpleNamespace(load_rule_context=lambda *_: SimpleNamespace(rule=rule, dice_system="d20")),
        _load_world_template=lambda *_a, **_k: {},
        _narrative_check_resolver=lambda *_a: None,
        _advance_adventure_world=None,
        _deferred_check_indexes=lambda _inst: set(),
        prepare_round_checks=lambda _inst: [],
    )

    # Phase 1: enters pending solo player roll — mutations & clock must NOT apply yet.
    result = await prepare_round_checks_ai(ctx, instance)
    assert result == []
    pending = checks.player_roll(instance)
    assert pending is not None
    assert instance.players["p1"]["character_sheet"]["inventory"][0]["qty"] == 2
    assert instance.players["p1"]["character_sheet"]["hp"] == 20
    assert world_clock(instance.world_state)["minute"] == 600

    # Phase 2: player rolls with token — mutations & clock apply after real check settles.
    settled = await prepare_round_checks_ai(ctx, instance, roll_token=pending["token"])
    assert len(settled) == 1
    assert settled[0]["player_roll_batch"] is True
    assert instance.players["p1"]["character_sheet"]["inventory"][0]["qty"] == 1
    assert instance.players["p1"]["character_sheet"]["hp"] == 15
    assert world_clock(instance.world_state)["minute"] == 630
    receipts = module_hooks.read(instance, module_hooks.STATE_MUTATIONS) or []
    assert any(r.get("kind") == "resource_delta" and r.get("status") == "applied" for r in receipts)


# ---- N-A2: Economy deferred_effects retains and settles discoveries ---------


@pytest.mark.asyncio
async def test_deferred_economy_effects_preserve_and_settle_discoveries() -> None:
    instance = GameInstance(game_key=("web", "na2", "gm"), gm_uid="p1", language="en")
    instance.players["p1"] = {
        "user_id": "p1",
        "character_name": "Investigator",
        "character_sheet": {"hp": 10, "max_hp": 10, "gold": 50},
    }
    data = {
        "state_update": {
            "economy_proposals": [
                {"kind": "purchase", "uid": "p1", "payer_uid": "p1", "amount": 10, "items": ["Map"]}
            ],
            "players": {},
            "loot": [],
        },
        "discoveries": [
            {"op": "record", "uid": "p1", "title": "Receipt", "quote": "Handwritten Receipt 0142"}
        ],
    }
    response = SimpleNamespace(state_update=dict(data["state_update"]))
    deferred = defer_narrative_effects(data, response, defer_state_update=True)
    assert data["discoveries"] == []
    assert deferred["discoveries"] == [
        {"op": "record", "uid": "p1", "title": "Receipt", "quote": "Handwritten Receipt 0142"}
    ]

    deferred["allowed_player_uids"] = ["p1"]
    deferred["discovery_context"] = {
        "narration": "Handwritten Receipt 0142 lies on the desk.",
        "actions": [{"user_id": "p1", "text": "inspect desk"}],
        "public_state_before": {"p1": {"key_items": {}}},
        "replay_checks": [],
        "round_number": 1,
    }
    processor = RoundProcessor.__new__(RoundProcessor)
    processor.memory_store = None
    processor._state_applier = SimpleNamespace(apply_state_update=lambda *_a, **_k: [])
    processor._prompt = SimpleNamespace(load_rule_context=lambda *_: SimpleNamespace(rule=None))
    processor._load_world_template = lambda *_a, **_k: {}
    processor._ruleset_runtime = lambda _inst: None
    processor._progression = None

    await processor.commit_deferred_economy_effects(instance, deferred)
    items = investigation.project_for_viewer(instance, "p1")["items"]
    assert [item["title"] for item in items] == ["Receipt"]


# ---- N-A8: human_review persists & restores transient anti-replay state -----


@pytest.mark.asyncio
async def test_gm_review_persists_and_restores_transient_anti_replay_state() -> None:
    instance = GameInstance(game_key=("web", "na8", "gm"), gm_uid="gm", language="en")
    instance.state = GameState.ACTIVE_JUDGMENT
    instance.players["p1"] = {
        "user_id": "p1",
        "character_name": "Hero",
        "character_sheet": {"hp": 10, "max_hp": 10},
    }
    gm_review.set_takeover_mode(instance, "human_review")
    mutations = [{"kind": "inventory_consume", "player": "p1", "item": "Potion", "status": "applied"}]
    pre_mut = {"p1": {"hp": 10, "inventory": {"Potion": 1}}}
    unpriced = [{"payer_uid": "p1", "target": "Rare Sword"}]
    replay_checks = [{"check_id": "c1", "actor_uid": "p1", "verdict": "failure", "success": False}]
    module_hooks.record(instance, module_hooks.STATE_MUTATIONS, mutations)
    module_hooks.record(instance, module_hooks.PRE_MUTATION_PUBLIC_STATE, pre_mut)
    instance.round_unpriced_purchase_intents = deepcopy(unpriced)
    checks.replace_last_checks(instance, deepcopy(replay_checks))

    processor = SimpleNamespace(
        registry=SimpleNamespace(get=lambda _k: instance, save=AsyncMock()),
        _prompt=SimpleNamespace(load_rule_context=lambda *_: SimpleNamespace(rule=None)),
        _load_world_template=lambda *_a, **_k: {},
        _ruleset_runtime=lambda _inst: None,
        _allowed_narrative_player_uids=lambda _inst: {"p1"},
    )
    response = SimpleNamespace(
        narration="Draft narration",
        story=None,
        system_notices=[],
        total_tokens=0,
        token_budget_initial=0,
        token_budget_used=0,
        is_narration_only=False,
        info_asymmetry={},
    )
    data = {"state_update": {}, "info_asymmetry": {}}
    staged = await gm_review_flow.maybe_stage_human_review_draft(
        processor,
        instance,
        response=response,
        data=data,
        director_proposal_data={},
        allowed_uids={"p1"},
        consumed_directive_ids=set(),
        pending_combat_event_ids=[],
        protected_purchase_items=None,
        protected_ambiguous_payers=None,
        expected_run_id=instance.run_id,
        guidance="",
    )
    assert staged is True
    draft_id = gm_review.pending_drafts(instance)[0]["draft_id"]

    # Simulate process restart / reload clearing in-memory transient state.
    module_hooks.record(instance, module_hooks.STATE_MUTATIONS, [])
    world_reports.record_pre_mutation_public_state(instance, None)
    instance.round_unpriced_purchase_intents = []
    checks.replace_last_checks(instance, [])
    checks.replace_last_check(instance, None)

    seen_on_settle: dict[str, object] = {}

    async def fake_settle(inst, **_kwargs):
        seen_on_settle["mutations"] = module_hooks.read(inst, module_hooks.STATE_MUTATIONS)
        seen_on_settle["pre_mut"] = module_hooks.read_value(inst, module_hooks.PRE_MUTATION_PUBLIC_STATE)
        seen_on_settle["unpriced"] = list(inst.round_unpriced_purchase_intents)
        seen_on_settle["checks"] = list(checks.last_checks(inst))
        return "Draft narration", {}

    processor._settle_and_publish_round = fake_settle
    res = await gm_review_flow.approve_gm_draft(processor, instance, draft_id)
    assert res["ok"] is True
    assert seen_on_settle["mutations"] == mutations
    assert seen_on_settle["pre_mut"] == pre_mut
    assert seen_on_settle["unpriced"] == unpriced
    assert seen_on_settle["checks"] == replay_checks


# ---- N-A9: draft_party_backstory supports dict players ----------------------


@pytest.mark.asyncio
async def test_draft_party_backstory_supports_dict_and_object_players() -> None:
    captured_prompts: list[str] = []

    class _LLM:
        async def call(self, **kwargs):
            captured_prompts.append(kwargs["user_message"])
            return SimpleNamespace(content="They met at the harbor tavern.")

    gen = SwipeGenerator(
        _LLM(), None, None, None,
        load_world_template=lambda *_a, **_k: None,
        ensure_matcher_for_world=lambda *_a, **_k: None,
        narrative_max_tokens=200,
    )
    inst = SimpleNamespace(
        players={
            "p1": {
                "character_name": "Lin",
                "character_sheet": {"class": "Rogue", "background": "Street urchin"},
            },
            "p2": SimpleNamespace(
                character_name="Bram",
                character_sheet={"occupation": "Blacksmith", "backstory": "Lost his forge"},
            ),
        },
        language="en",
    )
    out = await gen.draft_party_backstory(inst)
    assert "harbor tavern" in out
    assert "Lin (Rogue): Street urchin" in captured_prompts[0]
    assert "Bram (Blacksmith): Lost his forge" in captured_prompts[0]


# ---- N-A10: build_narrative_review_state reads nested character_sheet -------


def test_build_narrative_review_state_reads_character_sheet_hp_and_gold() -> None:
    inst = GameInstance(game_key=("web", "na10", "gm"), language="en")
    inst.players = {
        "p1": {
            "character_name": "Alice",
            "character_sheet": {"hp": 0, "gold": 0},
            "hp": 99,
            "gold": 99,
        },
        "p2": {
            "character_name": "Bob",
            "hp": 12,
            "gold": 40,
        },
    }
    snap = build_narrative_review_state(inst)
    assert snap["players"]["p1"]["hp"] == 0
    assert snap["players"]["p1"]["gold"] == 0
    assert snap["players"]["p2"]["hp"] == 12
    assert snap["players"]["p2"]["gold"] == 40


# ---- N-A11: Full-width colon support in player & world tag handlers ---------


def test_tag_handlers_accept_full_width_colons_without_breaking_json() -> None:
    text = (
        "Narration\n---\n"
        "HP:u1：-5\n"
        "REWARD:u1：20：任务报酬\n"
        "EQUIP_ITEM:u1：长剑：main_hand\n"
        "WEAPON:u1：短剑：6\n"
        "STAT:u1：resolve：-2\n"
        "LOOT:u1：医疗包x2\n"
        "KEY_ITEM:u1：青铜钥匙\n"
        "FREE_GRANT:u1：火把\n"
        "PRIVATE:u1：密道入口：第三块砖\n"
        "QUEST:寻找失踪者：completed\n"
        "PUZZLE:door1：solved\n"
        "SPELL:u1：火球术\n"
        'DISCOVERY:{"op":"record","uid":"u1","title":"Note","quote":"A:B note"}\n'
    )
    parsed = parse_tag_state(text)
    p = parsed["state_update"]["players"]["u1"]
    assert p["hp_change"] == -5
    assert p["stat_changes"]["resolve"] == -2
    assert p["cast_spell"] == "火球术"
    assert any(op.get("name") == "长剑" and op.get("slot") == "main_hand" for op in p["equipment_ops"])
    assert any(op.get("name") == "短剑" and op.get("damage") == 6 for op in p["equipment_ops"])
    assert parsed["state_update"]["economy_proposals"][0]["amount"] == 20
    assert parsed["state_update"]["economy_proposals"][0]["reason"] == "任务报酬"
    assert {"player": "u1", "item": "医疗包", "qty": 2} in parsed["state_update"]["loot"]
    assert {"player": "u1", "item": "青铜钥匙", "category": "key_item"} in parsed["state_update"]["loot"]
    assert {"player": "u1", "item": "火把"} in parsed["state_update"]["free_grants"]
    assert parsed["info_asymmetry"]["u1"] == "密道入口：第三块砖"
    assert parsed["plot_update"]["quests"] == [{"title": "寻找失踪者", "status": "completed"}]
    assert parsed["puzzle_updates"] == {"door1": "solved"}
    assert parsed["discoveries"] == [{"op": "record", "uid": "u1", "title": "Note", "quote": "A:B note"}]


# ---- P1: item_view priority, combat_transcript hooks, world scope, swipe ----


def test_item_view_prioritizes_named_and_receipt_items_over_broken() -> None:
    sheet = {
        "equipment": [
            {"instance_id": "b1", "name": "Cracked Shield", "broken": True},
            {"instance_id": "b2", "name": "Bent Helm", "broken": True},
        ],
        "inventory": [
            {"instance_id": "b3", "name": "Rusty Sword", "broken": True},
            {"instance_id": "r1", "name": "Torch", "qty": 1},
            {"instance_id": "n1", "name": "Silver Key", "qty": 1},
        ],
    }
    details = _related_item_details(sheet, "i use the silver key", {"r1"})
    ids = [row["instance_id"] for row in details]
    assert ids[0] == "n1"
    assert ids[1] == "r1"
    assert len(ids) == 3


def test_combat_transcript_clears_on_reset_abort_and_rewind() -> None:
    inst = SimpleNamespace(modules={})
    for hook_call in (
        lambda: module_hooks.run(module_hooks.INSTANCE_RESET, inst),
        lambda: module_hooks.run(module_hooks.ROUND_ABORT, inst),
        lambda: module_hooks.run(
            module_hooks.ROUND_REWIND_RESTORE, inst, {}, 1, module_hooks.REWIND_SOURCE_ROLLBACK,
        ),
    ):
        combat_transcript.append_line(
            inst, speaker_id="player:u1", speaker_name="Aria", kind="speech", text="charge!",
        )
        assert combat_transcript.entries(inst)
        hook_call()
        assert combat_transcript.entries(inst) == []


def test_world_projection_scope_derives_canonical_location_and_fails_open() -> None:
    inst = GameInstance(game_key=("web", "ws-scope", "gm"))
    assert world_projection_scope(inst, ["p1"]) == ("", [])

    apply_world_ops(inst, [
        {"op": "register_entity", "entity_id": "location:dock", "kind": "location"},
        {"op": "register_entity", "entity_id": "player:p1", "kind": "npc"},
        {"op": "set_fact", "key": "actor:p1.location", "value": "location:dock"},
    ])
    loc, participants = world_projection_scope(inst, ["p1"])
    assert loc == "location:dock"
    assert participants == ["player:p1"]


@pytest.mark.asyncio
async def test_swipe_passes_world_context_lore_budget_and_applies_tail_chain() -> None:
    instance = GameInstance(game_key=("web", "swipe-p1", "gm"), gm_uid="p1", language="en")
    instance.players["p1"] = {
        "user_id": "p1",
        "character_name": "Hero",
        "character_sheet": {"hp": 10, "max_hp": 10, "xp": 0},
    }
    instance.log.append({
        "round": 1,
        "actions": [{"user_id": "p1", "text": "search room"}],
        "gm_response": "Old narration.",
        "swipes": ["Old narration."],
        "current_swipe": 0,
        "check_results": [],
        "pre_state_snapshot": {"p1": {"hp": 10, "xp": 0}},
    })
    apply_world_ops(instance, [
        {"op": "set_fact", "key": "gate.locked", "value": True},
    ])

    captured_ctx_kwargs: dict[str, object] = {}
    captured_lore_budget: list[int] = []
    memory_calls: list[dict] = []

    class _Prompt:
        def load_swipe_rule_context(self, _inst, _loader):
            return SimpleNamespace(
                rule=None, combat_model="hp_based",
                world_data={"lorebook_token_budget": 123}, rule_appendix="",
            )

        def compose_gm_prompt(self, *_args, **_kwargs):
            return "sys"

        async def build_user_context(self, *_args, **kwargs):
            captured_ctx_kwargs.update(kwargs)
            return "ctx"

    class _Retriever:
        last_active_sealed_terms = ()

        async def retrieve(self, _inst, _text, **_kwargs):
            captured_lore_budget.append(int(_kwargs.get("overall_budget") or 0))
            return []

    class _LLM:
        default = "fake"

        async def call(self, **_kwargs):
            return SimpleNamespace(
                content=(
                    "You spot a loose brick.\n---\n"
                    "PRIVATE:p1:Secret compartment behind the brick.\n"
                    "QUICK_ACTIONS:Open it|Leave it\n"
                    "MEMORY:Found a loose brick in the study.\n"
                ),
            )

    class _MemoryStore:
        async def apply_delta(self, namespace, delta, round_num):
            memory_calls.append({"ns": namespace, "delta": delta, "round": round_num})

    gen = SwipeGenerator(
        _LLM(), None, _Prompt(),
        SimpleNamespace(apply_state_update=lambda *_a, **_k: []),
        load_world_template=lambda *_a, **_k: {"lorebook_token_budget": 123},
        ensure_matcher_for_world=lambda *_a, **_k: None,
        narrative_max_tokens=200,
        get_instance=lambda _k: instance,
        save_instance=AsyncMock(),
        lore_retriever=_Retriever(),
        memory_store=_MemoryStore(),
    )
    narration = await gen.generate(instance, 1)
    assert narration is not None
    assert captured_lore_budget == [123]
    assert "gate.locked" in str(captured_ctx_kwargs.get("world_state_text") or "")
    assert "world_legality_text" in captured_ctx_kwargs
    assert "world_events_text" in captured_ctx_kwargs
    assert "directives_text" in captured_ctx_kwargs
    assert module_hooks.read(instance, module_hooks.QUICK_ACTIONS) == ["Open it", "Leave it"]
    private_log = module_hooks.read_value(instance, module_hooks.PRIVATE_LOG) or {}
    assert any("Secret compartment" in str(item.get("text") or "") for item in private_log.get("p1", []))
    assert memory_calls and "Found a loose brick in the study." in memory_calls[0]["delta"]["add"]


# ---- #1513: Localization residual cleanup -----------------------------------


def test_residual_i18n_helpers_localize_for_non_zh_locales() -> None:
    import re

    cjk = re.compile(r"[\u4e00-\u9fff]")

    batches = [{"events": [{"type": "dnd2024.combat.started"}]}]
    for lang in ("en", "de"):
        assert not cjk.search(summarize_automation_batches(batches, language=lang))
        assert not cjk.search(format_recalled([{"entity": "Key", "relation": "at", "value": "desk"}], language=lang))

    state = {
        "language": "en",
        "players": {"p1": {"character_sheet": {"key_items": [f"item-{i}" for i in range(10)]}}},
    }
    _compact_state_view(state)
    assert not cjk.search(state["players"]["p1"]["character_sheet"]["key_items_note"])

    inst = SimpleNamespace(
        language="en",
        players={"p1": {"character_sheet": {"inventory": [{"name": f"i{k}", "qty": 1} for k in range(85)]}}},
    )
    proj = {"players": {"p1": {"character_sheet": {"inventory": [{"name": f"i{k}", "qty": 1} for k in range(85)]}}}}
    prepare_item_views(inst, proj, "")
    assert not cjk.search(proj["players"]["p1"]["item_handles_note"])

    from src.engine.game_context_projector import GameContextProjector

    g = GameInstance(game_key=("web", "i18n-proj", "gm"), language="en")
    g.players = {"p1": {"character_name": "AwayHero", "character_sheet": {"hp": 10}}}
    g.away_players.add("p1")
    ctx_view = GameContextProjector.project(g)
    assert not cjk.search(ctx_view["attendance_note"])
