"""S0-HT1: the unified post-hit trigger window (declarative features + spells).

One window kind (``hit_trigger``) carries every option a hit opens: the
declarative feature triggers (Divine Strike, Primal Strike, Lifedrinker,
Eldritch Smite) and the genuinely-spell triggers (Divine Searing Shining
Smite).  This file covers the feature-provider half end to end: declaration
validation, attack-kind qualification, per-turn ledger, damage-type choices,
upgrade dice, the Savage Attacker ordering, AI auto-resolution, the removed
``rider_damage_type`` declaration, and panel-facing availability.
"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace

import pytest

from src.engine.player_control import set_control
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.features.models import ClassFeatureError
from src.rulesets.dnd2024.features.validation import validate_hit_rider_parameters
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from dnd2024_monk_common import SequenceRng, advancement_choices, monk_draft
from test_dnd2024_channel_control import _cleric_sheet, _paladin_sheet
from test_dnd2024_survivor import _instance

import test_dnd2024_invocation_smite as invocation_smite

ENEMY = "enemy:goblin-1"


# ---------------------------------------------------------------------------
# fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def definitions(bundle) -> dict:
    resolver = Dnd2024ClassFeatureResolver(bundle)
    return {row.id: row for row in resolver.catalog.features_by_key.values()}


@pytest.fixture(scope="module")
def conditions(bundle) -> dict:
    return (bundle.get("combat_catalog", "srd_combat_core") or {}).get(
        "conditions", {},
    )


def _enemy(*, hp: int = 300) -> dict:
    return {
        "id": "goblin-1", "name": "Brute", "hp": hp, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 5,
        "creature_type": "humanoid",
        "abilities": {
            "str": 16, "dex": 10, "con": 14, "int": 8, "wis": 8, "cha": 8,
        },
        "saving_throws": {"str": 3, "con": 2},
        "attacks": [{
            "id": "slam", "name": "Slam", "attack_bonus": 5,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }


def _intent(instance, **body) -> dict:
    state = ruleset_runtime.state(instance)
    return {
        "intent_id": f"{body.get('type')}-{state['version']}",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": "gm", "actor_id": "player:gm", **body,
    }


def _start(engine, instance) -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "submitted_by": "gm", "enemies": [_enemy()],
    }, SequenceRng([20, 3]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _combat(sheet: dict):
    engine, instance = _instance(Dnd2024Runtime().load_bundle("en"), deepcopy(sheet))
    _start(engine, instance)
    return engine, instance


def _resolve(engine, instance, body: dict, rolls=()):
    return engine.resolve_intent(
        instance, _intent(instance, **body), SequenceRng(list(rolls)),
    )


def _apply(engine, instance, resolved: dict) -> list[dict]:
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _refusal(resolved: dict) -> str:
    if resolved.get("error"):
        return str(resolved["error"])
    return " ".join(str(item) for item in resolved.get("errors") or [])


def _pending(instance) -> list[dict]:
    return ruleset_runtime.state(instance)["combat"]["pending_decisions"]


def _window(instance) -> dict | None:
    return next(
        (row for row in _pending(instance) if row.get("kind") == "hit_trigger"),
        None,
    )


def _row(instance, trigger_id: str) -> dict | None:
    window = _window(instance)
    if window is None:
        return None
    return next(
        (
            row for row in window.get("triggers") or []
            if row.get("trigger_id") == trigger_id
        ),
        None,
    )


def _attack(
    engine, instance, *, weapon: str = "item:sickle",
    rolls=(15, 3, 5), decline: bool = True, **extra,
) -> list[dict]:
    resolved = _resolve(engine, instance, {
        "type": "attack", "target_id": ENEMY, "weapon_ref": weapon, **extra,
    }, rolls)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    events = resolved["event_batch"]["events"]
    if decline:
        events = events + _done(engine, instance)
    return events


def _choose(engine, instance, trigger: dict, rolls=()) -> list[dict]:
    window = _window(instance)
    assert window is not None
    resolved = _resolve(engine, instance, {
        "type": "decision.resolve", "decision_id": window["decision_id"],
        "option": "choice", "trigger": trigger,
    }, rolls)
    return _apply(engine, instance, resolved)


def _done(engine, instance, rolls=()) -> list[dict]:
    window = _window(instance)
    if window is None:
        return []
    resolved = _resolve(engine, instance, {
        "type": "decision.resolve", "decision_id": window["decision_id"],
        "option": "done",
    }, rolls)
    return _apply(engine, instance, resolved)


def _damage_events(events: list[dict], damage_type: str) -> list[dict]:
    return [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("damage_type") == damage_type
        and int(event.get("amount") or 0) > 0
    ]


def _feature_used(events: list[dict], feature_id: str) -> list[dict]:
    return [
        event for event in events
        if event["type"] == "dnd2024.feature.used"
        and event.get("feature_id") == feature_id
    ]


def _spell_choices(bundle, class_ref: str, level: int) -> dict:
    options = Dnd2024SpellSelection(bundle).options(class_ref, level)
    requirements = options["requirements"]
    return {
        "cantrip_refs": [row["ref"] for row in options["cantrips"]][
            : int(requirements["cantrip_count"])
        ],
        "prepared_spell_refs": [row["ref"] for row in options["leveled_spells"]][
            : int(requirements["prepared_spell_count"])
        ],
        "spellbook_refs": [],
    }


def _druid_sheet(bundle, level: int) -> dict:
    """A Druid advanced through the real chain, picking Primal Strike."""

    runtime = Dnd2024Runtime()
    draft = monk_draft(runtime, "en")
    draft.update(
        class_ref="class:druid",
        class_skill_refs=["skill:nature", "skill:perception"],
        equipment_package_ref="equipment_package:druid_a",
        base_abilities={
            "str": 8, "dex": 12, "con": 14, "int": 10, "wis": 15, "cha": 13,
        },
    )
    choices = runtime.builder_choices(None, draft)
    draft["class_tool_refs"] = [item["ref"] for item in choices["class_tools"]][
        : choices["class_tool_count"]
    ]
    draft["class_spell_choices"] = _spell_choices(bundle, "class:druid", 1)
    sheet = runtime.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < level:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = runtime.preview_advancement(None, sheet, {})
        picks = advancement_choices(preview)
        picks["class_spell_choices"] = _spell_choices(
            bundle, "class:druid", next_level,
        )
        if next_level >= 3 and "subclass_ref" in picks:
            picks["subclass_ref"] = "subclass:circle_of_the_land"
        for entry in picks.get("feature_choices") or []:
            if entry.get("feature_id") == "elemental_fury":
                entry["selected_refs"] = ["feature:primal_strike"]
        preview = runtime.preview_advancement(None, sheet, picks)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, picks)
    return sheet


# ---------------------------------------------------------------------------
# Divine Strike: window option, type choice, once per turn
# ---------------------------------------------------------------------------


def test_divine_strike_character_attacks(bundle) -> None:
    engine, instance = _combat(_cleric_sheet(bundle, 7))
    _attack(engine, instance, weapon="item:mace", decline=False)
    row = _row(instance, "feature:divine_strike")
    assert row is not None
    assert row["source"] == "feature"
    assert row["feature_id"] == "divine_strike"
    assert row["damage_dice"] == "1d8"
    assert row["damage_types"] == ["necrotic", "radiant"]
    assert row["once_per_turn"] is True
    # 命中后选择：没有动作、没有资源、也没有预设的条件。
    assert row["cost"] == {"slot": "", "resources": [], "timing": ""}
    assert "condition" not in row and "heal" not in row
    assert "damage_type" not in row
    assert _window(instance)["target_id"] == ENEMY
    assert _window(instance)["options"] == ["choice", "done"]


def test_divine_strike_upgrade_sets_two_d8(bundle) -> None:
    sheet = _cleric_sheet(bundle, 14)
    engine, instance = _combat(sheet)
    character = instance.get_character_sheet("gm")["ruleset_character"]
    assert engine.features.has_feature(character, "improved_blessed_strikes")
    _attack(engine, instance, weapon="item:mace", decline=False)
    assert _row(instance, "feature:divine_strike")["damage_dice"] == "2d8"


def test_choosing_divine_strike_lands_rider_damage_and_marks_use(bundle) -> None:
    engine, instance = _combat(_cleric_sheet(bundle, 7))
    _attack(engine, instance, weapon="item:mace", decline=False)
    events = _choose(
        engine, instance,
        {"trigger_id": "feature:divine_strike", "damage_type": "radiant"},
        rolls=[5],
    )
    radiant = _damage_events(events, "radiant")
    assert len(radiant) == 1
    assert radiant[0]["amount"] == 5
    assert radiant[0]["feature_id"] == "divine_strike"
    assert len(_feature_used(events, "divine_strike")) == 1
    assert _pending(instance) == []
    # 同回合第二次命中：每回合一次已记，窗口不再出现。
    ruleset_runtime.state(instance)["combat"]["economy"]["attacks_remaining"] = 1
    _attack(engine, instance, weapon="item:mace", decline=False)
    assert _window(instance) is None
    assert _pending(instance) == []


def test_a_hit_trigger_needs_an_explicit_available_damage_type(bundle) -> None:
    engine, instance = _combat(_cleric_sheet(bundle, 7))
    _attack(engine, instance, weapon="item:mace", decline=False)
    window = _window(instance)
    refused = _resolve(engine, instance, {
        "type": "decision.resolve", "decision_id": window["decision_id"],
        "option": "choice", "trigger": {"trigger_id": "feature:divine_strike"},
    })
    assert refused["ok"] is False
    assert "must choose a damage type" in _refusal(refused)
    bad = _resolve(engine, instance, {
        "type": "decision.resolve", "decision_id": window["decision_id"],
        "option": "choice",
        "trigger": {
            "trigger_id": "feature:divine_strike", "damage_type": "fire",
        },
    })
    assert bad["ok"] is False
    assert "not available" in _refusal(bad)
    # 失败不消耗窗口也不掷骰。
    assert _window(instance) is not None
    assert _pending(instance)[0]["decision_id"] == window["decision_id"]


def test_divine_strike_needs_a_weapon_attack(bundle) -> None:
    engine, instance = _combat(_cleric_sheet(bundle, 7))
    _attack(engine, instance, weapon="unarmed_strike", decline=False)
    assert _row(instance, "feature:divine_strike") is None
    assert _pending(instance) == []


def test_attack_with_rider_damage_type_is_rejected(bundle) -> None:
    engine, instance = _combat(_cleric_sheet(bundle, 7))
    refused = _resolve(engine, instance, {
        "type": "attack", "target_id": ENEMY, "weapon_ref": "item:mace",
        "rider_damage_type": "radiant",
    }, rolls=(15, 3, 3))
    assert refused["ok"] is False
    assert "rider_damage_type is no longer accepted" in _refusal(refused)
    assert _pending(instance) == []


# ---------------------------------------------------------------------------
# Primal Strike: weapon/beast-form only, upgrade at 15
# ---------------------------------------------------------------------------


def test_primal_strike_offers_four_types(bundle) -> None:
    engine, instance = _combat(_druid_sheet(bundle, 7))
    _attack(engine, instance, weapon="item:sickle", decline=False)
    row = _row(instance, "feature:primal_strike")
    assert row is not None
    assert row["damage_dice"] == "1d8"
    assert row["damage_types"] == ["cold", "fire", "lightning", "thunder"]
    events = _choose(
        engine, instance,
        {"trigger_id": "feature:primal_strike", "damage_type": "thunder"},
        rolls=[6],
    )
    thunder = _damage_events(events, "thunder")
    assert len(thunder) == 1 and thunder[0]["amount"] == 6
    assert len(_feature_used(events, "primal_strike")) == 1
    assert _pending(instance) == []


def test_primal_strike_upgrade_and_attack_kinds(bundle) -> None:
    sheet = _druid_sheet(bundle, 15)
    engine, instance = _combat(sheet)
    character = instance.get_character_sheet("gm")["ruleset_character"]
    assert engine.features.has_feature(character, "improved_elemental_fury")
    _attack(engine, instance, weapon="item:sickle", decline=False)
    assert _row(instance, "feature:primal_strike")["damage_dice"] == "2d8"
    _done(engine, instance)
    # 原初打击是武器或兽形攻击：徒手不算。
    ruleset_runtime.state(instance)["combat"]["economy"]["attacks_remaining"] = 1
    _attack(engine, instance, weapon="unarmed_strike", decline=False)
    assert _row(instance, "feature:primal_strike") is None


# ---------------------------------------------------------------------------
# Radiant Strikes stays always-on; ON_HIT spells leave cast_spell
# ---------------------------------------------------------------------------


def test_radiant_strikes_stays_always_on(bundle) -> None:
    engine, instance = _combat(_paladin_sheet(bundle, 11))
    _attack(engine, instance, weapon="item:longsword", decline=False)
    assert _row(instance, "feature:radiant_strikes") is None
    events = _done(engine, instance)
    radiant = _damage_events(events, "radiant")
    assert len(radiant) == 1
    assert radiant[0]["feature_id"] == "radiant_strikes"


def test_triggered_spells_are_not_cast_spell_options(bundle) -> None:
    engine, instance = _combat(_paladin_sheet(bundle, 11))
    intents = engine.available_intents(instance, "gm")
    castable = [
        row["spell_ref"]
        for item in intents if item["type"] == "cast_spell"
        for row in item.get("spells") or []
    ]
    assert "spell:divine_smite" not in castable
    assert "spell:bless" in castable
    refused = _resolve(engine, instance, {
        "type": "cast_spell", "spell_ref": "spell:divine_smite",
        "slot_level": 1, "target_id": ENEMY,
    }, rolls=(15, 3, 3))
    assert refused["ok"] is False
    assert "hit trigger window" in _refusal(refused)


def test_a_pending_window_offers_decisions_and_no_cast_spell(bundle) -> None:
    engine, instance = _combat(_cleric_sheet(bundle, 7))
    _attack(engine, instance, weapon="item:mace", decline=False)
    assert [row["kind"] for row in _pending(instance)] == ["hit_trigger"]
    intents = engine.available_intents(instance, "gm")
    assert [item["type"] for item in intents] == [
        "combat.message", "decision.resolve", "combat.end",
    ]
    decisions = intents[1]["decisions"]
    assert [row["kind"] for row in decisions] == ["hit_trigger"]


# ---------------------------------------------------------------------------
# Savage Attacker ordering
# ---------------------------------------------------------------------------


def _savage_paladin(bundle) -> dict:
    sheet = _paladin_sheet(bundle, 11)
    character = sheet["ruleset_character"]
    character["features"]["feat_refs"].append("feat:savage_attacker")
    sheet.update(
        Dnd2024ClassFeatureResolver(bundle).projection_fields(character),
    )
    return sheet


def test_savage_attacker_is_resolved_before_the_hit_trigger_window(bundle) -> None:
    engine, instance = _combat(_savage_paladin(bundle))
    resolved = _resolve(engine, instance, {
        "type": "attack", "target_id": ENEMY, "weapon_ref": "item:longsword",
    }, rolls=(15, 3))
    events = _apply(engine, instance, resolved)
    pending = [
        event for event in events
        if event.get("type") == "dnd2024.decision.pending"
    ]
    assert [row["kind"] for row in pending] == ["savage_attacker"]
    # 伤害还没落地：Savage 的重掷先于触发窗口，也先于提交。
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 300
    savage = pending[0]
    spent = _resolve(engine, instance, {
        "type": "decision.resolve", "decision_id": savage["decision_id"],
        "option": "spend",
    }, rolls=(8,))
    _apply(engine, instance, spent)
    window = _window(instance)
    assert window is not None
    held = window["damage_event"]
    assert held["damage_rerolls"] == [[3], [8]]
    assert held["damage_reroll_picked"] == 1
    assert held["damage_reroll_source"] == "savage_attacker"
    assert [row["trigger_id"] for row in window["triggers"]] == [
        "spell:divine_smite",
    ]
    done = _done(engine, instance)
    main = [
        event for event in done
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and event.get("damage_type") == "slashing"
    ]
    assert main and main[0]["damage_reroll_picked"] == 1
    assert main[0]["damage_rerolls"] == [[3], [8]]
    assert (
        ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"]
        == 300 - int(held["amount"]) - sum(
            int(event.get("amount") or 0)
            for event in _damage_events(done, "radiant")
        )
    )


def test_declining_savage_attacker_keeps_the_hit_trigger_window(bundle) -> None:
    engine, instance = _combat(_savage_paladin(bundle))
    resolved = _resolve(engine, instance, {
        "type": "attack", "target_id": ENEMY, "weapon_ref": "item:longsword",
    }, rolls=(15, 4))
    events = _apply(engine, instance, resolved)
    savage = next(
        event for event in events
        if event.get("type") == "dnd2024.decision.pending"
    )
    declined = _resolve(engine, instance, {
        "type": "decision.resolve", "decision_id": savage["decision_id"],
        "option": "decline",
    })
    follow_up = _apply(engine, instance, declined)
    assert [
        event.get("kind") for event in follow_up
        if event.get("type") == "dnd2024.decision.pending"
    ] == ["hit_trigger"]
    assert _row(instance, "spell:divine_smite") is not None
    assert "damage_rerolls" not in _window(instance)["damage_event"]


# ---------------------------------------------------------------------------
# AI automatic resolution
# ---------------------------------------------------------------------------


def test_ai_hosted_seat_takes_only_free_rows_and_finishes_the_window(bundle) -> None:
    runtime = Dnd2024Runtime()
    engine, instance = invocation_smite._warlock(
        runtime, "item:longsword", level=9,
        features=(
            "feature:pact_of_the_blade", "feature:eldritch_smite",
            "feature:lifedrinker",
        ),
    )
    invocation_smite._bind(engine, instance)
    invocation_smite._attack(engine, instance)
    # 人类席位不被服务器代答。
    assert engine.next_automatic_intent(instance) is None
    set_control(instance, "gm", "ai")
    auto = engine.next_automatic_intent(instance)
    assert auto is not None and auto["type"] == "decision.resolve"
    assert auto["option"] == "choice"
    # 只选零动作零资源的行：饮命者伤害（不治疗），不选魔能斩。
    assert auto["trigger"] == {
        "trigger_id": "feature:lifedrinker", "damage_type": "necrotic",
    }
    resolved = engine.resolve_intent(instance, auto, SequenceRng([]))
    events = _apply(engine, instance, resolved)
    assert not any(
        event["type"] == "resource.changed" and event.get("healing")
        for event in events
    )
    pending = [
        event for event in events
        if event.get("type") == "dnd2024.decision.pending"
    ]
    assert [row["trigger_id"] for row in pending[0]["triggers"]] == [
        "feature:eldritch_smite",
    ]
    # 剩余的只有要花槽的行：AI 直接 done，不替席位花资源。
    auto = engine.next_automatic_intent(instance)
    assert auto is not None and auto["option"] == "done"
    _apply(engine, instance, engine.resolve_intent(instance, auto, SequenceRng([])))
    assert _pending(instance) == []


# ---------------------------------------------------------------------------
# load-time declaration validation
# ---------------------------------------------------------------------------


def _bad_smite(definitions: dict, **changes) -> object:
    base = definitions["eldritch_smite"]
    parameters = deepcopy(dict(base.parameters))
    for key, value in changes.items():
        if value is None:
            parameters.pop(key, None)
        else:
            parameters[key] = value
    return replace(base, parameters=parameters)


def test_valid_hit_trigger_declarations_load(bundle, definitions, conditions) -> None:
    for feature_id in ("eldritch_smite", "lifedrinker", "divine_strike", "primal_strike"):
        validate_hit_rider_parameters(
            definitions[feature_id], combat_conditions=conditions,
            feature_definitions=definitions,
        )


@pytest.mark.parametrize(
    "feature_id,mutate,message",
    [
        pytest.param(
            "eldritch_smite",
            lambda p: p.update(hit_trigger_cost={"resources": [{"id": "focus_points", "amount": 1}]}),
            "invalid hit trigger declaration",
            id="per-slot-dice-without-slot-cost",
        ),
        pytest.param(
            "eldritch_smite",
            lambda p: p.update(hit_trigger_cost={"resources": [{"spell_slot": "choice"}], "bogus": 1}),
            "invalid hit trigger declaration",
            id="hit-trigger-cost-unknown-key",
        ),
        pytest.param(
            "eldritch_smite",
            lambda p: p.update(hit_trigger_condition={"condition": "prone", "optional": True, "bogus": 1}),
            "invalid hit trigger declaration",
            id="condition-unknown-key",
        ),
        pytest.param(
            "eldritch_smite",
            lambda p: p.update(hit_trigger_condition={"condition": "prone", "optional": True, "size_at_most": "colossal"}),
            "size_at_most must be one of",
            id="condition-illegal-size",
        ),
        pytest.param(
            "eldritch_smite",
            lambda p: p.update(hit_trigger_condition={"condition": "banana", "optional": True}),
            "unknown condition",
            id="condition-unknown-code",
        ),
        pytest.param(
            "eldritch_smite",
            lambda p: p.update(spell_casting_time="Bonus Action"),
            "does not support spell_casting_time",
            id="residual-spell-key",
        ),
        pytest.param(
            "divine_strike",
            lambda p: p.update(hit_trigger_upgrade={"feature": "improved_blessed_strikes"}),
            "invalid hit trigger declaration",
            id="upgrade-missing-parameter",
        ),
        pytest.param(
            "divine_strike",
            lambda p: p.update(hit_trigger_upgrade={"feature": "no_such_feature", "parameter": "divine_strike_dice"}),
            "names an undeclared feature",
            id="upgrade-undeclared-feature",
        ),
        pytest.param(
            "divine_strike",
            lambda p: p.update(hit_trigger_upgrade={"feature": "improved_blessed_strikes", "parameter": "temp_hp_range_ft"}),
            "must be a dice formula",
            id="upgrade-parameter-not-dice",
        ),
    ],
)
def test_bad_hit_trigger_declarations_are_rejected(
    definitions, conditions, feature_id: str, mutate, message: str,
) -> None:
    base = definitions[feature_id]
    parameters = deepcopy(dict(base.parameters))
    mutate(parameters)
    broken = replace(base, parameters=parameters)
    with pytest.raises(ClassFeatureError, match=message):
        validate_hit_rider_parameters(
            broken, combat_conditions=conditions, feature_definitions=definitions,
        )


# ---------------------------------------------------------------------------
# content: Eldritch Smite left the spell catalog; always_prepared still works
# ---------------------------------------------------------------------------


def test_eldritch_smite_is_not_a_spell_in_the_catalog(bundle) -> None:
    runtime = Dnd2024Runtime()
    engine, instance = invocation_smite._warlock(
        runtime, "item:longsword", level=5,
        features=("feature:pact_of_the_blade", "feature:eldritch_smite"),
    )
    catalog = engine.spells
    assert catalog.get("spell:eldritch_smite") is None
    assert "eldritch_smite" not in catalog.spells
    assert not hasattr(catalog, "feature_spells")
    assert not hasattr(catalog, "feature_labels")
    sheet = instance.get_character_sheet("gm")
    assert "spell:eldritch_smite" not in json.dumps(sheet)
    # always_prepared 对目录内真实法术仍然生效（生命领域 5 级准备复活术）。
    cleric = _cleric_sheet(bundle, 5)
    assert "spell:revivify" in json.dumps(cleric)
