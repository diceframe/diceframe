"""Generic trigger window (after_damage): offers, opposition and settlement."""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control
from src.rulesets.dnd2024.combat.primitives import SPECIES_REACTION_HANDLED_KEY
from src.rulesets.dnd2024.combat.reaction_spells import HIT_REACTION_DECISION
from src.rulesets.dnd2024.combat.trigger_window_flow import (
    automatic_trigger_window_intent,
)
from src.rulesets.dnd2024.combat.visibility import public_pending_decision
from src.rulesets.dnd2024.combat.trigger_windows import build_after_damage_offers
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin
from test_dnd2024_channel_control import (
    _apply,
    _canonical,
    _enemy,
    _end_turn,
    _inject,
    _intent,
    _setup,
    _start,
)
from test_dnd2024_goliath_regressions import _goliath
from test_dnd2024_species_spells import _species_sheet, _wizard_sheet

_PLAYER = "player:gm"
_ENEMY = "enemy:goblin-1"
_RUNTIME = Dnd2024Runtime()


@lru_cache(maxsize=None)
def _tiefling_monk_base() -> dict:
    return _species_sheet(
        "tiefling",
        {"fiendish_legacy": "infernal", "legacy_spellcasting_ability": "cha"},
        3,
    )


@lru_cache(maxsize=None)
def _tiefling_wizard_base() -> dict:
    return _wizard_sheet(
        "tiefling",
        {"fiendish_legacy": "infernal", "legacy_spellcasting_ability": "cha"},
        3,
    )


@lru_cache(maxsize=None)
def _goliath_wizard_base() -> dict:
    sheet = _wizard_sheet("goliath", {"giant_ancestry": "stone"}, 3)
    refs = sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"]
    if "spell:hellish_rebuke" not in refs:
        refs.append("spell:hellish_rebuke")
    return sheet


@lru_cache(maxsize=None)
def _abyssal_tiefling_base() -> dict:
    return _species_sheet(
        "tiefling",
        {"fiendish_legacy": "abyssal", "legacy_spellcasting_ability": "cha"},
        3,
    )


def _save_enemy(
    *, damage_type: str = "force", dice: str = "1d8", position: int = 5,
    resist: tuple[str, ...] = (), hp: int = 60,
) -> dict:
    enemy = goblin(hp=hp)
    enemy["position"] = position
    enemy["actions"] = [{
        "id": "save-0", "name": "Test Blast", "kind": "save_action",
        "ability": "dex", "dc": 20,
        "on_fail": [{"damage": [{"dice": dice, "type": damage_type}]}],
    }]
    if resist:
        enemy["resist_damage_types"] = list(resist)
    return enemy


def _combat(sheet: dict, enemy: dict | None = None):
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[enemy or _save_enemy()])
    return engine, instance


def _enemy_save_action(engine, instance, rolls: list[int]) -> list[dict]:
    current = str(
        ruleset_runtime.state(instance)["combat"]["economy"].get("actor_id") or ""
    )
    if current != _ENEMY:
        _end_turn(engine, instance, current)
    resolved = engine.resolve_intent(instance, _intent(
        instance, actor_id=_ENEMY, type="save_action",
        target_id=_PLAYER, action_id="save-0",
    ), SequenceRng(list(rolls)))
    return _apply(engine, instance, resolved)


def _pending(instance) -> list[dict]:
    return list(ruleset_runtime.state(instance)["combat"]["pending_decisions"])


def _trigger_decisions(instance) -> list[dict]:
    return [row for row in _pending(instance) if row.get("kind") == "trigger_window"]


def _resolve_intent(
    engine, instance, decision: dict, option: str, *, offer_id: str | None = None,
    slot_level: int | None = None, rolls: list[int] = (),
) -> dict:
    body = {
        "type": "decision.resolve",
        "decision_id": decision["decision_id"],
        "option": option,
    }
    if offer_id is not None:
        body["offer_id"] = offer_id
    if slot_level is not None:
        body["slot_level"] = slot_level
    return engine.resolve_intent(instance, _intent(instance, **body), SequenceRng(list(rolls)))


def _resolve_ok(engine, instance, decision: dict, option: str, **extra) -> list[dict]:
    resolved = _resolve_intent(engine, instance, decision, option, **extra)
    assert resolved["ok"] is True, resolved
    return _apply(engine, instance, resolved)


def _hp(engine, instance) -> int:
    return int(_canonical(instance)["resources"]["hp"])


def _enemy_hp(instance) -> int:
    return int(ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"])


def _species_pool(instance, resource_id: str = "infernal_hellish_rebuke") -> int:
    return int(
        (_canonical(instance)["resources"].get("species") or {})[resource_id]["current"]
    )


def _event(events: list[dict], event_type: str) -> dict:
    return next(event for event in events if event.get("type") == event_type)


# ---------------------------------------------------------------------------
# 1. One window, two providers, one reaction
# ---------------------------------------------------------------------------


def test_saving_throw_damage_offers_feature_and_spell_in_one_window() -> None:
    engine, instance = _combat(_goliath_wizard_base(), _save_enemy())
    hp_before = _hp(engine, instance)

    _enemy_save_action(engine, instance, [1, 8])

    decisions = _trigger_decisions(instance)
    assert len(decisions) == 1
    decision = decisions[0]
    assert decision["trigger"] == "after_damage"
    assert decision["phase"] == "after"
    assert decision["max_picks"] == 1
    assert decision["source_actor_id"] == _ENEMY
    assert decision["trigger_summary"]["amount"] == 8
    assert decision["trigger_summary"]["damage_type"] == "force"
    offer_ids = [offer["offer_id"] for offer in decision["offers"]]
    assert offer_ids == [
        "feature:species:goliath:giant_ancestry_stone:damage_reduction",
        "spell:hellish_rebuke",
    ]
    spell_offer = decision["offers"][1]
    assert [row["slot_level"] for row in spell_offer["slot_options"]] == [1, 2]
    assert all(row["free_cast"] is False for row in spell_offer["slot_options"])
    assert _hp(engine, instance) == hp_before
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1

    con_mod = ability_modifier(int(_canonical(instance)["abilities"]["con"]))
    events = _resolve_ok(
        engine, instance, decision, "use",
        offer_id=offer_ids[0], rolls=[5],
    )
    reduced = _event(events, "dnd2024.damage.reduced")
    assert reduced["feature_id"] == "species:goliath:giant_ancestry_stone"
    assert reduced["original_amount"] == 8
    assert reduced["reduction"] == max(0, 5 + con_mod)
    assert reduced["final_amount"] == max(0, 8 - (5 + con_mod))
    assert not any(event["type"] == "dnd2024.spell.cast" for event in events)
    assert _of_type_count(events, "dnd2024.reaction.spent") == 1
    assert _of_type_count(events, "dnd2024.class_resource.spent") == 1
    assert _hp(engine, instance) == hp_before - reduced["final_amount"]
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0
    assert _canonical(instance)["resources"]["species"]["giant_ancestry"]["current"] == 1
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"] == {"1": 4, "2": 2}
    assert _pending(instance) == []
    again = _resolve_intent(
        engine, instance, decision, "use", offer_id=offer_ids[0], rolls=[5],
    )
    assert again["ok"] is False


def _of_type_count(events: list[dict], event_type: str) -> int:
    return sum(1 for event in events if event.get("type") == event_type)


# ---------------------------------------------------------------------------
# 2. Hellish Rebuke mechanics (free cast, slot, save, resistance, upcast)
# ---------------------------------------------------------------------------


def test_hellish_rebuke_free_cast_damages_the_source_and_spends_the_species_pool() -> None:
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    hp_before = _hp(engine, instance)
    enemy_before = _enemy_hp(instance)

    _enemy_save_action(engine, instance, [1, 8])
    decisions = _trigger_decisions(instance)
    assert len(decisions) == 1
    decision = decisions[0]
    assert [offer["offer_id"] for offer in decision["offers"]] == ["spell:hellish_rebuke"]
    offer = decision["offers"][0]
    assert offer["slot_options"] == [{"slot_level": 0, "free_cast": True}]

    events = _resolve_ok(
        engine, instance, decision, "use",
        offer_id="spell:hellish_rebuke", slot_level=0, rolls=[1, 6, 7],
    )
    assert _hp(engine, instance) == hp_before - 8
    assert _enemy_hp(instance) == enemy_before - 13
    check = _event(events, "check.resolved")
    assert check["actor_id"] == _ENEMY
    assert check["success"] is False
    damage = next(
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("target_id") == _ENEMY
    )
    assert damage["amount"] == 13
    assert damage["damage_type"] == "fire"
    assert damage["source_actor_id"] == _PLAYER
    assert _event(events, "dnd2024.spell.cast")["spell_ref"] == "spell:hellish_rebuke"
    spent = _event(events, "dnd2024.class_resource.spent")
    assert spent["resource_id"] == "infernal_hellish_rebuke"
    assert spent["source_ref"] == "species:tiefling:infernal_hellish_rebuke"
    assert _species_pool(instance) == 0
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0
    assert _pending(instance) == []


def test_hellish_rebuke_decline_lands_the_original_damage_without_cost() -> None:
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    hp_before = _hp(engine, instance)
    enemy_before = _enemy_hp(instance)

    _enemy_save_action(engine, instance, [1, 8])
    decision = _trigger_decisions(instance)[0]
    events = _resolve_ok(engine, instance, decision, "decline")
    assert not any(event["type"] == "dnd2024.reaction.spent" for event in events)
    assert not any(event["type"] == "dnd2024.spell.cast" for event in events)
    assert _hp(engine, instance) == hp_before - 8
    assert _enemy_hp(instance) == enemy_before
    assert _species_pool(instance) == 1
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1
    assert _pending(instance) == []


def test_hellish_rebuke_save_success_halves_then_applies_fire_resistance() -> None:
    enemy = _save_enemy(resist=("fire",))
    engine, instance = _combat(_tiefling_wizard_base(), enemy)
    enemy_before = _enemy_hp(instance)

    _enemy_save_action(engine, instance, [1, 8])
    decision = _trigger_decisions(instance)[0]
    events = _resolve_ok(
        engine, instance, decision, "use",
        offer_id="spell:hellish_rebuke", slot_level=0, rolls=[20, 5, 6],
    )
    check = _event(events, "check.resolved")
    assert check["actor_id"] == _ENEMY
    assert check["success"] is True
    # 2d10 = 11 -> save success halves to 5 -> fire resistance halves to 2.
    assert _enemy_hp(instance) == enemy_before - 2
    damage = next(
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("target_id") == _ENEMY
    )
    assert damage["amount"] == 2
    assert damage["resisted"] is True
    assert _species_pool(instance) == 0


def test_hellish_rebuke_upcasts_with_a_class_slot() -> None:
    engine, instance = _combat(_tiefling_wizard_base(), _save_enemy())
    enemy_before = _enemy_hp(instance)

    _enemy_save_action(engine, instance, [1, 8])
    decision = _trigger_decisions(instance)[0]
    offer = decision["offers"][0]
    assert [row["slot_level"] for row in offer["slot_options"]] == [0, 1, 2]

    refused = _resolve_intent(
        engine, instance, decision, "use",
        offer_id="spell:hellish_rebuke", slot_level=5, rolls=[1, 1, 2, 3],
    )
    assert refused["ok"] is False
    assert "spell slot" in str(refused.get("error") or "")
    assert len(_trigger_decisions(instance)) == 1

    events = _resolve_ok(
        engine, instance, decision, "use",
        offer_id="spell:hellish_rebuke", slot_level=2, rolls=[1, 1, 2, 3],
    )
    assert _enemy_hp(instance) == enemy_before - 6
    slot_event = _event(events, "dnd2024.spell.slot_spent")
    assert slot_event["slot_level"] == 2
    slots = _canonical(instance)["spellcasting"]["class"]["slots_current"]
    assert slots["2"] == 1
    assert slots["1"] == 4
    assert _species_pool(instance) == 1
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0


def test_free_cast_uses_base_level_never_upcasts() -> None:
    engine, instance = _combat(_tiefling_wizard_base(), _save_enemy())
    enemy_before = _enemy_hp(instance)

    _enemy_save_action(engine, instance, [1, 8])
    decision = _trigger_decisions(instance)[0]
    events = _resolve_ok(
        engine, instance, decision, "use",
        offer_id="spell:hellish_rebuke", slot_level=0, rolls=[1, 5, 5],
    )
    assert _enemy_hp(instance) == enemy_before - 10
    assert not any(event["type"] == "dnd2024.spell.slot_spent" for event in events)
    spent = _event(events, "dnd2024.class_resource.spent")
    assert spent["resource_id"] == "infernal_hellish_rebuke"
    assert _species_pool(instance) == 0
    slots = _canonical(instance)["spellcasting"]["class"]["slots_current"]
    assert slots == {"1": 4, "2": 2}


# ---------------------------------------------------------------------------
# 3. Attack-hit ordering: hit_reaction first, then after_damage for spells only
# ---------------------------------------------------------------------------


def test_attack_hit_declined_reaction_opens_after_damage_spell_window() -> None:
    engine, instance = _combat(_tiefling_monk_base(), _enemy())
    hp_before = _hp(engine, instance)
    current = str(
        ruleset_runtime.state(instance)["combat"]["economy"].get("actor_id") or ""
    )
    if current != _ENEMY:
        _end_turn(engine, instance, current)
    resolved = engine.resolve_intent(instance, _intent(
        instance, actor_id=_ENEMY, type="attack",
        target_id=_PLAYER, attack_id="slam",
    ), SequenceRng([15, 4, 1]))
    _apply(engine, instance, resolved)

    pending = _pending(instance)
    assert pending and pending[0]["kind"] == HIT_REACTION_DECISION
    _resolve_ok(engine, instance, pending[0], "decline")
    decisions = _trigger_decisions(instance)
    assert len(decisions) == 1
    assert decisions[0]["trigger"] == "after_damage"
    assert [offer["offer_id"] for offer in decisions[0]["offers"]] == ["spell:hellish_rebuke"]
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1
    # The damage is held by the trigger window until that decision resolves.
    assert _hp(engine, instance) == hp_before

    _resolve_ok(engine, instance, decisions[0], "decline")
    assert _pending(instance) == []
    assert _hp(engine, instance) < hp_before
    assert _species_pool(instance) == 1


def test_attack_hit_species_reaction_marker_does_not_open_second_window() -> None:
    engine, instance = _combat(_goliath("storm"), _enemy())
    hp_before = _hp(engine, instance)
    current = str(
        ruleset_runtime.state(instance)["combat"]["economy"].get("actor_id") or ""
    )
    if current != _ENEMY:
        _end_turn(engine, instance, current)
    resolved = engine.resolve_intent(instance, _intent(
        instance, actor_id=_ENEMY, type="attack",
        target_id=_PLAYER, attack_id="slam",
    ), SequenceRng([15, 4, 1]))
    _apply(engine, instance, resolved)
    pending = _pending(instance)
    assert pending and pending[0]["kind"] == HIT_REACTION_DECISION
    assert any(
        row.get("feature_id") == "species:goliath:giant_ancestry_storm"
        for row in pending[0].get("features") or []
    )
    _resolve_ok(engine, instance, pending[0], "decline")
    assert _hp(engine, instance) < hp_before
    assert _trigger_decisions(instance) == []
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1


def test_handled_marker_only_suppresses_species_offers() -> None:
    engine, instance = _combat(_goliath_wizard_base(), _save_enemy())
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": _PLAYER,
        "delta": -8, "amount": 8, "damage_type": "force",
        "source_actor_id": _ENEMY, SPECIES_REACTION_HANDLED_KEY: True,
    }])
    decisions = _trigger_decisions(instance)
    assert len(decisions) == 1
    assert [offer["offer_id"] for offer in decisions[0]["offers"]] == ["spell:hellish_rebuke"]


# ---------------------------------------------------------------------------
# 4. Trigger gates and validation boundaries
# ---------------------------------------------------------------------------


def test_sourceless_or_out_of_range_or_blinded_damage_opens_no_window() -> None:
    # No source actor: environmental / unsourced damage lands untouched.
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    hp_before = _hp(engine, instance)
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": _PLAYER,
        "delta": -5, "amount": 5, "damage_type": "force",
    }])
    assert _hp(engine, instance) == hp_before - 5
    assert _pending(instance) == []

    # Source beyond Hellish Rebuke's 60 feet: no offer, damage still lands.
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy(position=70))
    hp_before = _hp(engine, instance)
    _enemy_save_action(engine, instance, [1, 8])
    assert _hp(engine, instance) == hp_before - 8
    assert _pending(instance) == []

    # Blinded caster cannot see the creature that damaged them.
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": _PLAYER,
        "condition": "blinded", "duration": "combat",
        "source_actor_id": _ENEMY,
    }])
    hp_before = _hp(engine, instance)
    _enemy_save_action(engine, instance, [1, 8])
    assert _hp(engine, instance) == hp_before - 8
    assert _pending(instance) == []


def test_spent_reaction_blocked_condition_and_empty_offers_open_no_window() -> None:
    # No reaction budget: damage lands with no window.
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] = 0
    hp_before = _hp(engine, instance)
    _enemy_save_action(engine, instance, [1, 8])
    assert _hp(engine, instance) == hp_before - 8
    assert _pending(instance) == []

    # reaction_blocked condition: same.
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": _PLAYER,
        "condition": "reaction_blocked", "duration": "combat",
        "source_actor_id": _ENEMY,
    }])
    hp_before = _hp(engine, instance)
    _enemy_save_action(engine, instance, [1, 8])
    assert _hp(engine, instance) == hp_before - 8
    assert _pending(instance) == []

    # Free pool empty and no spell slots: no offer, no empty window.
    sheet = deepcopy(_tiefling_monk_base())
    sheet["ruleset_character"]["resources"]["species"]["infernal_hellish_rebuke"]["current"] = 0
    engine, instance = _combat(sheet, _save_enemy())
    hp_before = _hp(engine, instance)
    _enemy_save_action(engine, instance, [1, 8])
    assert _hp(engine, instance) == hp_before - 8
    assert _pending(instance) == []


def test_non_infernal_tiefling_has_no_hellish_rebuke_offer() -> None:
    engine, instance = _combat(_abyssal_tiefling_base(), _save_enemy())
    hp_before = _hp(engine, instance)
    _enemy_save_action(engine, instance, [1, 8])
    assert _hp(engine, instance) == hp_before - 8
    assert _pending(instance) == []


def test_fatal_damage_does_not_open_an_after_damage_spell_window() -> None:
    sheet = deepcopy(_tiefling_monk_base())
    sheet["ruleset_character"]["resources"]["hp"] = 5
    engine, instance = _combat(sheet, _save_enemy())
    enemy_before = _enemy_hp(instance)
    events = _enemy_save_action(engine, instance, [1, 8])

    assert _trigger_decisions(instance) == []
    assert not any(event["type"] == "dnd2024.reaction.spent" for event in events)
    assert _hp(engine, instance) == 0
    assert _enemy_hp(instance) == enemy_before
    assert _species_pool(instance) == 1
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1


def test_damage_reduction_does_not_require_a_damage_source() -> None:
    engine, instance = _combat(_goliath_wizard_base(), _save_enemy())
    hp_before = _hp(engine, instance)
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": _PLAYER,
        "delta": -5, "amount": 5, "damage_type": "force",
    }])
    decision, = _trigger_decisions(instance)
    reduction, = decision["offers"]
    _resolve_ok(engine, instance, decision, "use", offer_id=reduction["offer_id"], rolls=[10])
    assert _hp(engine, instance) == hp_before


# ---------------------------------------------------------------------------
# 5. Public projection, AI decline, legacy decision compatibility
# ---------------------------------------------------------------------------


def test_public_projection_hides_trigger_payload_and_offer_payloads() -> None:
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    _enemy_save_action(engine, instance, [1, 8])
    decision = _trigger_decisions(instance)[0]
    projected = public_pending_decision(
        decision, viewer_id="gm", viewer_is_gm=False,
    )
    assert projected is not None
    assert projected["kind"] == "trigger_window"
    assert projected["trigger"] == "after_damage"
    assert "trigger_payload" not in projected
    assert projected["offers"] == [{
        "offer_id": "spell:hellish_rebuke",
        "kind": "spell",
        "source_ref": "spell:hellish_rebuke",
        "name": "Hellish Rebuke",
        "cost": {"slot": "reaction"},
        "slot_options": [{"slot_level": 0, "free_cast": True}],
        "preview": {
            "save": "dex",
            "damage": "2d10",
            "damage_type": "fire",
            "half_on_success": True,
        },
    }]
    assert projected["trigger_summary"] == {
        "source_actor_id": _ENEMY, "damage_type": "force", "amount": 8,
    }
    assert public_pending_decision(
        decision, viewer_id="someone-else", viewer_is_gm=False,
    ) is None
    gm_view = public_pending_decision(decision, viewer_id="gm", viewer_is_gm=True)
    assert "trigger_payload" in gm_view


def test_ai_controlled_seat_declines_automatically_while_human_is_not_forced() -> None:
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    _enemy_save_action(engine, instance, [1, 8])
    decision = _trigger_decisions(instance)[0]
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    assert automatic_trigger_window_intent(instance, decision, version) is None

    set_control(instance, "gm", "ai")
    intent = automatic_trigger_window_intent(instance, decision, version)
    assert intent is not None
    assert intent["option"] == "decline"
    assert intent["type"] == "decision.resolve"
    assert intent["decision_id"] == decision["decision_id"]


def test_legacy_species_damage_reaction_decision_still_validates_and_resolves() -> None:
    engine, instance = _combat(_goliath("stone"))
    state = ruleset_runtime.state(instance)
    hp_before = int(_canonical(instance)["resources"]["hp"])
    legacy = {
        "decision_id": "legacy-species-1",
        "kind": "species_damage_reaction",
        "actor_id": _PLAYER,
        "attacker_id": _ENEMY,
        "assigned_to": "gm",
        "options": ["use", "decline"],
        "damage_event": {
            "type": "resource.changed", "resource": "hp", "target_id": _PLAYER,
            "delta": -8, "amount": 8, "damage_type": "force",
            "source_actor_id": _ENEMY,
        },
        "features": [{
            "feature_id": "species:goliath:giant_ancestry_stone",
            "rule_id": "giant_ancestry_stone",
            "trait_id": "giant_ancestry",
            "name": "Stone's Endurance",
            "mode": "reaction_defense",
            "effect_kind": "damage_reduction",
            "reduction_dice": "1d12",
            "reduction_ability": "con",
            "reduction_level_scale": 0,
            "class_level": 0,
            "redirect": {},
            "resource_id": "giant_ancestry",
            "resource_amount": 1,
            "source_kind": "species",
        }],
    }
    state["combat"].setdefault("pending_decisions", []).append(legacy)
    con_mod = ability_modifier(int(_canonical(instance)["abilities"]["con"]))
    events = _resolve_ok(engine, instance, legacy, "use", rolls=[5])
    reduced = _event(events, "dnd2024.damage.reduced")
    assert reduced["reduction"] == max(0, 5 + con_mod)
    assert int(_canonical(instance)["resources"]["hp"]) == (
        hp_before - max(0, 8 - (5 + con_mod))
    )
    assert _canonical(instance)["resources"]["species"]["giant_ancestry"]["current"] == 1
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0


def test_hellish_rebuke_cannot_be_cast_directly_in_combat() -> None:
    engine, instance = _combat(_tiefling_wizard_base(), _save_enemy())
    slots_before = deepcopy(
        _canonical(instance)["spellcasting"]["class"]["slots_current"]
    )
    resolved = engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref="spell:hellish_rebuke",
        slot_level=1, target_ids=[_ENEMY],
    ), SequenceRng([]))
    assert resolved["ok"] is False
    assert "after you take damage" in str(resolved.get("error") or "")
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"] == slots_before
    assert _species_pool(instance) == 1


def test_resurrection_tax_blocks_hellish_rebuke_offer_and_resolution() -> None:
    # Active blocks_spellcasting condition suppresses the after_damage spell offer.
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": _PLAYER,
        "condition": "resurrection_tax", "duration": "long_rest",
        "source_actor_id": _ENEMY,
    }])
    hp_before = _hp(engine, instance)
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": _PLAYER,
        "delta": -8, "amount": 8, "damage_type": "force",
        "source_actor_id": _ENEMY,
    }])
    assert _hp(engine, instance) == hp_before - 8
    assert _trigger_decisions(instance) == []

    # Even if a spell window was already open, gaining resurrection_tax blocks resolution.
    engine2, instance2 = _combat(_tiefling_monk_base(), _save_enemy())
    _enemy_save_action(engine2, instance2, [1, 8])
    decision = _trigger_decisions(instance2)[0]
    _inject(engine2, instance2, [{
        "type": "condition.applied", "target_id": _PLAYER,
        "condition": "resurrection_tax", "duration": "long_rest",
        "source_actor_id": _ENEMY,
    }])
    refused = _resolve_intent(
        engine2, instance2, decision, "use",
        offer_id="spell:hellish_rebuke", slot_level=0, rolls=[1, 6, 7],
    )
    assert refused["ok"] is False
    assert "cannot cast spells" in str(refused.get("error") or "")


def test_total_cover_on_attacker_suppresses_hellish_rebuke_offer() -> None:
    engine, instance = _combat(_tiefling_monk_base(), _save_enemy())
    ruleset_runtime.state(instance)["combat"].setdefault("cover", {})[_ENEMY] = "total"
    hp_before = _hp(engine, instance)
    _enemy_save_action(engine, instance, [1, 8])
    assert _hp(engine, instance) == hp_before - 8
    assert _trigger_decisions(instance) == []
