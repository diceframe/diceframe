"""MONSTER-ABILITIES S3: migrated trait default declarations and SRD coverage."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from src.rulesets.dnd2024.abilities import defaults, evaluator
from src.rulesets.dnd2024.abilities.defaults import (
    FLYBY_DEFAULT,
    MAGIC_RESISTANCE_DEFAULT,
    MIGRATED_TRAIT_IDS,
    PACK_TACTICS_DEFAULT,
    default_rule,
)
from src.rulesets.dnd2024.abilities.effects import validate_rule_enabled
from src.rulesets.dnd2024.abilities.errors import AbilityRuleError
from src.rulesets.dnd2024.abilities.resolver import (
    effective_rules,
    has_declared_trait_rule,
    passive_facts,
    rule_source_code,
    trigger_rules,
)
from src.rulesets.dnd2024.abilities.schema import validate_ability_rules
from src.rulesets.dnd2024.character.primitives import DAMAGE_TYPES
from src.rulesets.dnd2024.combat.effect_items import validate_effect_item
from src.rulesets.dnd2024.combat.primitives import validate_statblock_text

ROOT = Path(__file__).resolve().parents[2]
SRD_MONSTERS = (
    ROOT / "templates" / "rulesets" / "dnd2024_srd" / "content"
    / "monster_catalogs" / "srd_monsters.json"
)


def _srd_trait_cases() -> list[tuple[str, tuple[str, ...], dict]]:
    entries = json.loads(SRD_MONSTERS.read_text(encoding="utf-8"))["entries"]
    cases: list[tuple[str, tuple[str, ...], dict]] = []
    for entry in entries:
        traits = {
            str(row.get("id") or "")
            for row in entry.get("traits") or []
            if isinstance(row, dict)
        }
        present = tuple(trait for trait in MIGRATED_TRAIT_IDS if trait in traits)
        if present:
            cases.append((str(entry["id"]), present, entry))
    return cases


SRD_TRAIT_CASES = _srd_trait_cases()


def _check(record: dict) -> None:
    validate_ability_rules(
        record,
        validate_effect=validate_effect_item,
        validate_text=validate_statblock_text,
        damage_types=DAMAGE_TYPES,
        label="enemy test",
    )


def test_default_declarations_match_the_spec_and_are_fresh_copies() -> None:
    assert MIGRATED_TRAIT_IDS == ("pack_tactics", "magic_resistance", "flyby")
    assert PACK_TACTICS_DEFAULT == {
        "id": "pack_tactics",
        "trait_id": "pack_tactics",
        "trigger": "passive",
        "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
        "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
    }
    assert MAGIC_RESISTANCE_DEFAULT == {
        "id": "magic_resistance",
        "trait_id": "magic_resistance",
        "trigger": "passive",
        "when": {"roll": "save", "against": "spell"},
        "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
    }
    assert FLYBY_DEFAULT == {
        "id": "flyby",
        "trait_id": "flyby",
        "trigger": "passive",
        "effects": [{"modifier": {"opportunity_attacks": "none"}}],
    }
    for trait_id in MIGRATED_TRAIT_IDS:
        copy = default_rule(trait_id)
        assert copy == defaults.DEFAULT_DECLARATIONS[trait_id]
        assert copy is not defaults.DEFAULT_DECLARATIONS[trait_id]
        copy["trigger"] = "on_hit"
    assert defaults.PACK_TACTICS_DEFAULT["trigger"] == "passive"
    assert default_rule("legendary_resistance") is None
    assert default_rule("flyby_from_homebrew") is None


def test_default_declarations_pass_the_enabled_rule_table() -> None:
    for trait_id in MIGRATED_TRAIT_IDS:
        rule = default_rule(trait_id)
        assert rule is not None
        validate_rule_enabled(rule, f"default.{trait_id}")


def test_effective_rules_appends_defaults_after_explicit_rules_without_mutation() -> None:
    explicit = {
        "id": "custom_ward", "name": "Custom Ward", "text": "Warded.",
        "trigger": "passive",
        "effects": [{"modifier": {"armor_class": 1}}],
    }
    record = {
        "traits": [
            {"id": "flyby"}, {"id": "pack_tactics"},
            {"id": "magic_resistance"}, {"id": "swarm"},
        ],
        "ability_rules": [explicit],
    }
    before = json.dumps(record, sort_keys=True)
    rules = effective_rules(record)
    assert [rule.get("id") for rule in rules] == [
        "custom_ward", "pack_tactics", "magic_resistance", "flyby",
    ]
    assert [rule.get("trait_id") for rule in rules] == [
        None, "pack_tactics", "magic_resistance", "flyby",
    ]
    assert [rule_source_code(rule) for rule in rules] == [
        "trait:custom_ward", "pack_tactics", "magic_resistance", "flyby",
    ]
    assert json.dumps(record, sort_keys=True) == before
    assert "ability_rules" in record and len(record["ability_rules"]) == 1


def test_explicit_trait_rule_replaces_only_that_default() -> None:
    record = {
        "traits": [{"id": "flyby"}, {"id": "pack_tactics"}],
        "ability_rules": [{
            "id": "pack_tactics", "trait_id": "pack_tactics",
            "trigger": "passive",
            "effects": [{"modifier": {"armor_class": 1}}],
        }],
    }
    assert has_declared_trait_rule(record, "pack_tactics") is True
    assert has_declared_trait_rule(record, "flyby") is False
    rules = effective_rules(record)
    assert [rule["trait_id"] for rule in rules] == ["pack_tactics", "flyby"]
    assert rules[0] == record["ability_rules"][0]
    assert trigger_rules(record, "passive") == rules
    assert [rule.get("when") for rule in rules] == [None, None]


def test_counts_and_unknown_traits_are_not_defaulted() -> None:
    record = {"traits": [{"id": "swarm"}, {"id": "legendary_resistance"}]}
    assert effective_rules(record) == []
    assert effective_rules({"traits": "pack_tactics"}) == []
    assert effective_rules(None) == []


def test_defaults_do_not_count_toward_the_twenty_rule_limit() -> None:
    explicit = [
        {
            "id": f"rule_{index}", "name": f"Rule {index}",
            "text": "Static ward.", "trigger": "passive",
            "effects": [{"modifier": {"armor_class": 1}}],
        }
        for index in range(20)
    ]
    record = {
        "traits": [{"id": "flyby"}],
        "ability_rules": explicit,
    }
    _check(record)
    rules = effective_rules(record)
    assert len(rules) == 21
    assert rules[-1]["trait_id"] == "flyby"
    record["ability_rules"].append({
        "id": "rule_20", "name": "Rule 20", "text": "Static ward.",
        "trigger": "passive",
        "effects": [{"modifier": {"armor_class": 1}}],
    })
    with pytest.raises(AbilityRuleError) as caught:
        _check(record)
    assert "ability_rules must list 0 to 20 entries" in str(caught.value)


def test_srd_trait_case_set_covers_all_37_monsters() -> None:
    counts = Counter(
        trait for _monster_id, trait_ids, _record in SRD_TRAIT_CASES
        for trait in trait_ids
    )
    # S0-MM14 C2 后 CR6+ 的成龙入目录（魔抗 +4）→ 37 只；S0-MM16 把
    # bone-devil（magic_resistance）因未建模尾句退回 skipped → 36 只。
    assert len(SRD_TRAIT_CASES) == 36
    assert counts == {"pack_tactics": 18, "flyby": 7, "magic_resistance": 11}
    assert all("ability_rules" not in record for _i, _t, record in SRD_TRAIT_CASES)


@pytest.mark.parametrize(
    ("monster_id", "trait_ids", "record"),
    SRD_TRAIT_CASES,
    ids=[case[0] for case in SRD_TRAIT_CASES],
)
def test_srd_monster_uses_default_declarations_without_data_change(
    monster_id: str, trait_ids: tuple[str, ...], record: dict,
) -> None:
    assert "ability_rules" not in record
    rules = [
        rule for rule in effective_rules(record)
        if rule.get("trait_id") in MIGRATED_TRAIT_IDS
    ]
    assert [rule["trait_id"] for rule in rules] == list(trait_ids)
    for trait_id, rule in zip(trait_ids, rules):
        assert rule_source_code(rule) == trait_id
        assert rule == defaults.DEFAULT_DECLARATIONS[trait_id]
        if trait_id == "pack_tactics":
            assert evaluator.match(rule, {
                "roll": "attack", "requires": {"ally_within_5ft": True},
            })
            assert not evaluator.match(rule, {
                "roll": "attack", "requires": {"ally_within_5ft": False},
            })
        elif trait_id == "magic_resistance":
            assert evaluator.match(rule, {
                "roll": "save", "against_spell": True,
            })
            assert not evaluator.match(rule, {
                "roll": "save", "against_spell": False,
            })
        else:
            assert trait_id == "flyby"
            assert passive_facts(record)["opportunity_attacks"] == "none"


def _tri_trait_monster(
    profile_id: str, traits: list[dict], *, cr: str = "0", xp: int = 10,
) -> dict:
    return {
        "profile_id": profile_id, "name": profile_id.replace("_", " ").title(),
        "creature_type": "beast", "size": "medium", "cr": cr, "xp": xp,
        "hp": 20, "armor_class": 12, "speeds": {"walk": 30},
        "abilities": {
            "str": 10, "dex": 12, "con": 10, "int": 4, "wis": 10, "cha": 6,
        },
        "attacks": [{
            "id": "bite-0", "name": "Bite", "attack_bonus": 5,
            "range": 5, "long_range": 5,
            "damage": [{"dice": "1d6+2", "type": "piercing"}],
        }],
        "traits": traits,
    }


def test_three_migrated_traits_flow_from_catalog_to_combat_start() -> None:
    from src.rulesets.dnd2024.content.catalog import catalog_from_sources
    from src.rulesets.dnd2024.content.contracts import validate_monster_profile
    from src.rulesets.dnd2024.content.encounter import expand_encounter_enemies
    from test_dnd2024_monster_ability_triggers import (
        _events, _instance, _start, _version,
    )

    traits = [
        {"id": trait_id, "name": trait_id.replace("_", " ").title(),
         "text": "A migrated trait."}
        for trait_id in MIGRATED_TRAIT_IDS
    ]
    verified = validate_monster_profile(
        _tri_trait_monster("tri_trait", traits)
    )
    ally = validate_monster_profile(
        _tri_trait_monster("tri_ally", [], cr="0", xp=10)
    )
    assert "ability_rules" not in verified
    catalog = catalog_from_sources([(
        "module:tri-module",
        {"monster": {"tri_trait": verified, "tri_ally": ally}},
    )])
    enemies = expand_encounter_enemies(
        catalog,
        [{"ref": "monster:tri_trait"}, {"ref": "monster:tri_ally"}],
        default_source="module:tri-module",
    )
    assert [rule["trait_id"] for rule in effective_rules(enemies[0])
            if rule.get("trait_id")] == list(MIGRATED_TRAIT_IDS)
    assert effective_rules(enemies[1]) == []

    engine, instance = _instance()
    _start(engine, instance, enemies, [1, 20], {"gm": 25})
    attack = _events(engine, instance, {
        "intent_id": "s3-atk-1", "type": "attack",
        "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "enemy:tri_trait",
        "target_id": "player:gm", "attack_id": "bite-0",
    }, [15, 2, 3])
    check = next(
        event for event in attack
        if event.get("type") == "check.resolved"
        and event.get("kind") == "attack"
    )
    assert "pack_tactics" in [
        row["code"] for row in check.get("advantage_sources") or []
    ]
    move = _events(engine, instance, {
        "intent_id": "s3-move-1", "type": "move",
        "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "enemy:tri_trait",
        "distance": 20,
    }, [])
    assert not [
        event for event in move
        if event.get("type") == "dnd2024.decision.pending"
        and event.get("kind") == "opportunity_attack"
    ]
