"""Tests for PR-5: campaign auto_confirm and hit_reaction_spell outcome_preview."""

from __future__ import annotations

import random
from types import SimpleNamespace

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.reaction_spells import CombatReactionSpellsMixin
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


def _submit(runtime: Dnd2024Runtime, instance: GameInstance, intent_type: str, **fields) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"intent-{intent_type}-{version}",
        "type": intent_type,
        "expected_version": version,
        "submitted_by": "gm",
        **fields,
    }
    resolved = runtime.resolve_intent(instance, intent, random.Random(7))
    assert resolved["ok"] is True, resolved
    applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return resolved


def _locked_runtime_and_instance() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-pr5", "bot"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="zh-CN",
    )
    choices = runtime.builder_choices(None, {"locale": "zh-CN"})
    preset = choices["quick_presets"][0]
    hero = runtime.finalize_character(None, {**preset["draft"], "locale": "zh-CN", "name": "英雄"})
    instance.players["gm"] = {"character_name": "英雄", "character_sheet": hero}
    assert instance.bind_ruleset_runtime(hero["rule_binding"])
    defaults = runtime.gameplay_view(instance, "gm", True)["campaign"]["session_zero_defaults"]
    _submit(runtime, instance, "session_zero.propose", agreement=defaults)
    _submit(runtime, instance, "session_zero.respond", response="accept")
    _submit(runtime, instance, "session_zero.lock")
    return runtime, instance


def test_campaign_propose_auto_confirm_commits_entity_in_single_batch() -> None:
    runtime, instance = _locked_runtime_and_instance()
    result = _submit(
        runtime,
        instance,
        "campaign.propose",
        kind="task",
        title="护送商队",
        summary="在黄昏前抵达北门。",
        visibility="public",
        auto_confirm=True,
    )
    event_types = [ev["type"] for ev in result["event_batch"]["events"]]
    assert event_types == [
        "intent.submitted",
        "dnd2024.campaign.proposal_created",
        "dnd2024.campaign.proposal_resolved",
        "dnd2024.campaign.entity_created",
    ]
    tasks = ruleset_runtime.state(instance)["campaign"]["entities"]["task"]
    assert any(item["title"] == "护送商队" for item in tasks.values())


def test_campaign_propose_default_remains_pending_without_auto_confirm() -> None:
    runtime, instance = _locked_runtime_and_instance()
    result = _submit(
        runtime,
        instance,
        "campaign.propose",
        kind="clue",
        title="断剑",
        summary="刻有狼头纹章。",
        visibility="public",
    )
    event_types = [ev["type"] for ev in result["event_batch"]["events"]]
    assert event_types == ["intent.submitted", "dnd2024.campaign.proposal_created"]
    clues = ruleset_runtime.state(instance)["campaign"]["entities"]["clue"]
    assert not clues


def test_hit_reaction_decision_projects_outcome_preview() -> None:
    class DummyReaction(CombatReactionSpellsMixin):
        def _reaction_spell_choices(self, _combat, _defender):
            return [{
                "spell_ref": "spell:shield",
                "name": "护盾术",
                "armor_class_bonus": 5,
                "available_slot_levels": [1],
            }]

        def _reaction_feature_choices(self, _combat, _defender, _attacker, _dmg, _next, *, ranged=False):
            return [
                {"feature_id": "uncanny_dodge", "name": "直觉闪避", "damage_multiplier": 0.5},
                {"feature_id": "ward_zero", "name": "免疫护盾", "damage_multiplier": 0.0},
                {"feature_id": "deflect_attacks", "name": "拨挡攻击", "effect_kind": "damage_reduction", "reduction_dice": "1d10+5"},
            ]

        def _enemy_reaction_choices(self, _combat, _defender, *, ranged=False):
            return []

    helper = DummyReaction()
    inst = SimpleNamespace(gm_uid="gm-1", players={"p1": {}}, extra_state={})
    decision = helper._hit_reaction_offer(
        inst,
        {"round": 1, "reactions": {"player:p1": 1}},
        {"actor_id": "enemy:g1", "side": "enemy"},
        {"actor_id": "player:p1", "side": "party", "hp": 20, "armor_class": 13, "conditions": {}},
        {"total": 16, "target": 13, "critical": False},
        {"amount": 10, "damage_type": "slashing"},
        {"intent_id": "atk-1"},
    )
    assert decision is not None
    preview = decision["outcome_preview"]
    assert preview["attack_total"] == 16
    assert preview["armor_class"] == 13
    assert preview["spells"] == [{"spell_ref": "spell:shield", "new_ac": 18, "blocks_hit": True}]
    assert preview["features"] == [
        {"feature_id": "uncanny_dodge", "effect_kind": "damage_multiplier", "damage_multiplier": 0.5, "reduced_damage": 5},
        {"feature_id": "ward_zero", "effect_kind": "damage_multiplier", "damage_multiplier": 0.0, "reduced_damage": 0},
        {"feature_id": "deflect_attacks", "effect_kind": "damage_reduction", "reduction_dice": "1d10+5"},
    ]
