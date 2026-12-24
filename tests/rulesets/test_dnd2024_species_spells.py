"""Species lineage spell grants, free casts and cantrip swap (S4).

Species spells are their own grant source (``source_kind = "species"``): the
casting ability comes from the species choice named by
``ability_from_choice``, the free cast spends the declared
``resources.species`` pool, and a spell-slot cast spends the slot instead.
The only stored species-spell choice is ``spellcasting.species_cantrips`` for
the replaceable High Elf cantrip (Long Rest only).  Nothing here may write
into or read from Magic Initiate (``spellcasting.magic_initiate``).

Every check drives the real character chain (creation, advancement,
projection, exploration cast, rest) rather than a hand-built projection.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine, RestError
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.casting import spell_caster, spellcasting_projection
from src.rulesets.dnd2024.spells.feat_spells import feat_spell_grants
from src.rulesets.dnd2024.spells.narratives import narrative_entry
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from src.rulesets.dnd2024.spells.species_spells import (
    SpeciesSpellError,
    species_cantrip_overrides,
    species_spell_grants,
    wizard_cantrip_refs,
)

import test_dnd2024_free_casting as fc
from dnd2024_monk_common import (
    SequenceRng,
    advance,
    advancement_choices,
    monk_instance,
)
from test_dnd2024_origin_feat_spells import sage_monk_sheet
from test_dnd2024_species_trait_consumers import _sheet, _started, _view

_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")
# Gnome lineage grants Speak with Animals; it has no spell_effects, so this
# suite declares it as a narrative spell locally (the shipped batch keeps 10).
_BUNDLE.entities.setdefault("spell_narrative", {}).setdefault("speak_with_animals", {
    "schema_version": 1, "kind": "spell_narrative", "id": "speak_with_animals",
    "source_ref": "srd-5.2.1:p1:speak_with_animals", "automation_level": "guided",
    "spell": "speak_with_animals", "hint": "test narrative hint",
    "targets": {"kind": "self", "required": False, "max": 1}, "auto_facts": [],
})
_FEATURES = Dnd2024ClassFeatureResolver(_BUNDLE)
_REST = Dnd2024RestEngine(_BUNDLE)

#: ``rule_id -> (spell_ref, mode, min_level, resource_id)`` per lineage.
ELF_LINEAGES: dict[str, dict[str, tuple[str, str, int, str]]] = {
    "drow": {
        "drow_dancing_lights": ("spell:dancing_lights", "cantrip", 1, ""),
        "drow_faerie_fire": ("spell:faerie_fire", "always_prepared", 3, "drow_faerie_fire"),
        "drow_darkness": ("spell:darkness", "always_prepared", 5, "drow_darkness"),
    },
    "high_elf": {
        "high_elf_prestidigitation": ("spell:prestidigitation", "cantrip", 1, ""),
        "high_elf_detect_magic": (
            "spell:detect_magic", "always_prepared", 3, "high_elf_detect_magic",
        ),
        "high_elf_misty_step": ("spell:misty_step", "always_prepared", 5, "high_elf_misty_step"),
    },
    "wood_elf": {
        "wood_elf_druidcraft": ("spell:druidcraft", "cantrip", 1, ""),
        "wood_elf_longstrider": (
            "spell:longstrider", "always_prepared", 3, "wood_elf_longstrider",
        ),
        "wood_elf_pass_without_trace": (
            "spell:pass_without_trace", "always_prepared", 5, "wood_elf_pass_without_trace",
        ),
    },
}

#: Every Tiefling also gets Thaumaturgy from Otherworldly Presence.
TIEFLING_PRESENCE = {
    "otherworldly_presence_thaumaturgy": (
        "spell:thaumaturgy", "cantrip", 1, "",
    ),
}
TIEFLING_LEGACIES: dict[str, dict[str, tuple[str, str, int, str]]] = {
    "abyssal": {
        "abyssal_poison_spray": ("spell:poison_spray", "cantrip", 1, ""),
        "abyssal_ray_of_sickness": (
            "spell:ray_of_sickness", "always_prepared", 3, "abyssal_ray_of_sickness",
        ),
        "abyssal_hold_person": (
            "spell:hold_person", "always_prepared", 5, "abyssal_hold_person",
        ),
    },
    "chthonic": {
        "chthonic_chill_touch": ("spell:chill_touch", "cantrip", 1, ""),
        "chthonic_false_life": (
            "spell:false_life", "always_prepared", 3, "chthonic_false_life",
        ),
        "chthonic_ray_of_enfeeblement": (
            "spell:ray_of_enfeeblement", "always_prepared", 5,
            "chthonic_ray_of_enfeeblement",
        ),
    },
    "infernal": {
        "infernal_fire_bolt": ("spell:fire_bolt", "cantrip", 1, ""),
        "infernal_hellish_rebuke": (
            "spell:hellish_rebuke", "always_prepared", 3, "infernal_hellish_rebuke",
        ),
        "infernal_darkness": ("spell:darkness", "always_prepared", 5, "infernal_darkness"),
    },
}
TIEFLING_RESISTANCES = {
    "abyssal": ("poison", "species:tiefling:abyssal_damage_resistance"),
    "chthonic": ("necrotic", "species:tiefling:chthonic_damage_resistance"),
    "infernal": ("fire", "species:tiefling:infernal_damage_resistance"),
}

GNOME_FOREST = {
    "forest_gnome_minor_illusion": ("spell:minor_illusion", "cantrip", 1, ""),
    "forest_gnome_speak_with_animals": (
        "spell:speak_with_animals", "always_prepared", 1,
        "forest_gnome_speak_with_animals",
    ),
}


def _canonical(sheet: dict) -> dict:
    return sheet["ruleset_character"]


def _projection(character: dict) -> dict:
    return spellcasting_projection(character, _FEATURES)


def _species_grants(character: dict) -> dict[str, dict]:
    return {
        row["rule_id"]: row
        for row in _projection(character)["spell_grants"]
        if row.get("source") == "species"
    }


def _spent_pool(character: dict, resource_id: str) -> int:
    state = (character.get("resources") or {}).get("species") or {}
    return int((state.get(resource_id) or {}).get("current", -1))


def _species_sheet(
    species_id: str, answers: dict[str, str], level: int = 1,
) -> dict:
    sheet = _sheet(species_id, answers)
    if level > 1:
        sheet = advance(_RUNTIME, sheet, level)
    return sheet


def _assert_grants(
    character: dict, expected: dict[str, tuple[str, str, int, str]], level: int,
) -> None:
    grants = _species_grants(character)
    active = {
        rule_id: row for rule_id, row in expected.items() if row[2] <= level
    }
    assert set(grants) == set(active)
    for rule_id, (spell_ref, mode, _minimum, resource_id) in active.items():
        grant = grants[rule_id]
        assert grant["spell_ref"] == spell_ref
        assert grant["mode"] == mode
        assert grant["source_kind"] == "species"
        assert grant["source_ref"].startswith("species:")
        assert grant["source_ref"].endswith(f":{rule_id}")
        assert grant["rule_id"] == rule_id
        if resource_id:
            assert grant["resource_id"] == resource_id
        else:
            assert "resource_id" not in grant
    pools = (character.get("resources") or {}).get("species") or {}
    assert set(pools) == {row[3] for row in active.values() if row[3]}
    assert _projection(character)["species_resources"] == pools


def _explore(engine, instance, spell_ref: str, slot_level: int = 0) -> dict:
    state = ruleset_runtime.state(instance)
    narrative = narrative_entry(_BUNDLE, spell_ref) is not None
    intent = {
        "intent_id": f"species-cast-{state.get('version', 0)}",
        "type": "exploration.cast_spell",
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "expected_version": state.get("version", 0),
        "spell_ref": spell_ref,
        "slot_level": slot_level,
        "target_ids": [],
        **({"narrative_stage": "reserve"} if narrative else {}),
    }
    result = engine.resolve_intent(instance, intent, SequenceRng([4] * 16))
    if not result["ok"]:
        return result
    applied = engine.apply_batch(instance, result["event_batch"])
    assert applied["applied"] is True
    if narrative_entry(_BUNDLE, spell_ref) is None:
        return result
    record = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "dnd2024.spell.narrative_reserved"
    )
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    confirm = engine.resolve_intent(instance, {
        "intent_id": f"species-cast-{version}",
        "type": "exploration.cast_spell",
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "expected_version": version,
        "spell_ref": spell_ref,
        "slot_level": int(record["slot_level"]),
        "ritual": bool(record["ritual"]),
        "target_ids": [],
        "narrative_stage": "confirm",
        "reservation_id": str(record["reservation_id"]),
        "material_confirmed": True,
    }, SequenceRng([4] * 16))
    if confirm["ok"]:
        applied = engine.apply_batch(instance, confirm["event_batch"])
        assert applied["applied"] is True
    return confirm


def _offered(engine, instance, spell_ref: str) -> dict | None:
    action = next(
        row
        for row in engine.available_intents(instance, "gm")
        if row["type"] == "exploration.cast_spell"
    )
    return next(
        (row for row in action["spells"] if row["spell_ref"] == spell_ref),
        None,
    )


def _wizard_draft(species_id: str, answers: dict[str, str]) -> dict:
    draft: dict = {
        "locale": "en",
        "name": "Hero",
        "level": 1,
        "ability_method": "standard_array",
        "base_abilities": dict(fc.ABILITIES["class:wizard"]),
        "class_ref": "class:wizard",
        "species_ref": f"species:{species_id}",
        "background_ref": "background:acolyte",
        "equipment_package_ref": "equipment_package:wizard_a",
        "background_equipment_package_ref": "equipment_package:acolyte_b",
        "alignment": "neutral",
    }
    choices = _RUNTIME.builder_choices(None, draft)
    ability_refs = choices["background_ability_refs"]
    draft["background_ability_bonuses"] = {
        ability_refs[0].split(":", 1)[1]: 2,
        ability_refs[1].split(":", 1)[1]: 1,
    }
    draft["species_size"] = (choices["species_sizes"] or [""])[0]
    draft["class_skill_refs"] = [
        item["ref"] for item in choices["class_skills"]
    ][: choices["class_skill_count"]]
    draft["species_skill_refs"] = [
        item["ref"] for item in choices["species_skills"]
        if item["ref"] not in draft["class_skill_refs"]
    ][: choices["species_skill_count"]]
    if choices.get("species_feat_count"):
        draft["species_feat_refs"] = [
            item["ref"] for item in choices["species_feats"]
        ][: choices["species_feat_count"]]
    draft["class_tool_refs"] = [
        item["ref"] for item in choices["class_tools"]
    ][: choices["class_tool_count"]]
    draft["language_refs"] = ["language:common", "language:dwarvish", "language:elvish"]
    draft["species_choice_answers"] = dict(answers)
    draft["feat_choice_answers"] = {
        feat["feat_ref"]: {
            spec["id"]: [option["value"] for option in spec["options"]][: int(spec["count"])]
            for spec in feat["specs"]
        }
        for feat in choices["feat_choices"]
    }
    draft["class_spell_choices"] = fc._spell_choices(
        Dnd2024SpellSelection(_BUNDLE), "class:wizard", 1,
        {"build": {"class_levels": [{"class_ref": "class:wizard", "level": 1}]}},
        [],
    )
    errors = _RUNTIME.validate_character(None, draft)
    assert errors == [], errors
    return draft


def _wizard_sheet(species_id: str, answers: dict[str, str], level: int) -> dict:
    sheet = _RUNTIME.finalize_character(None, _wizard_draft(species_id, answers))
    selection = Dnd2024SpellSelection(_BUNDLE)
    while int(_canonical(sheet)["build"]["level"]) < level:
        canonical = _canonical(sheet)
        next_level = int(canonical["build"]["level"]) + 1
        preview = _RUNTIME.preview_advancement(None, sheet, {})
        picks = advancement_choices(preview)
        subclass = str(
            picks.get("subclass_ref")
            or (canonical.get("features") or {}).get("subclass_ref")
            or ""
        )
        probe = fc._probe(canonical, "class:wizard", next_level, subclass)
        picks["class_spell_choices"] = fc._spell_choices(
            selection, "class:wizard", next_level, probe, [],
        )
        preview = _RUNTIME.preview_advancement(None, sheet, picks)
        assert preview["ok"] is True, preview["errors"]
        sheet = _RUNTIME.apply_advancement(None, sheet, picks)
    return sheet


# ---------------------------------------------------------------------------
# 1. spell grants per lineage and level
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("lineage", sorted(ELF_LINEAGES))
def test_elf_lineage_grants_each_listed_spell_at_1_2_3_5(lineage: str) -> None:
    sheet = _species_sheet(
        "elf",
        {"elven_lineage": lineage, "lineage_spellcasting_ability": "wis"},
        1,
    )
    expected = ELF_LINEAGES[lineage]
    seen: dict[int, set[str]] = {}
    for level in (1, 2, 3, 5):
        if level > 1:
            sheet = advance(_RUNTIME, sheet, level)
        character = _canonical(sheet)
        _assert_grants(character, expected, level)
        grants = _species_grants(character)
        seen[level] = set(grants)
        for rule_id, grant in grants.items():
            assert grant["trait_id"] == "elven_lineage"
            assert grant["rule_id"] == rule_id
            assert grant["spell_ability"] == "wis"
    # Level 2 adds nothing over level 1; only the minimum_level rows appear.
    assert seen[2] == seen[1]
    assert seen[3] == seen[1] | {
        rule_id for rule_id, row in expected.items() if row[2] == 3
    }
    assert seen[5] == set(expected)


@pytest.mark.parametrize("legacy", sorted(TIEFLING_LEGACIES))
def test_tiefling_legacy_grants_each_listed_spell_at_1_2_3_5(legacy: str) -> None:
    sheet = _species_sheet(
        "tiefling",
        {"fiendish_legacy": legacy, "legacy_spellcasting_ability": "cha"},
        1,
    )
    expected = {**TIEFLING_LEGACIES[legacy], **TIEFLING_PRESENCE}
    seen: dict[int, set[str]] = {}
    for level in (1, 2, 3, 5):
        if level > 1:
            sheet = advance(_RUNTIME, sheet, level)
        character = _canonical(sheet)
        _assert_grants(character, expected, level)
        grants = _species_grants(character)
        seen[level] = set(grants)
        assert grants["otherworldly_presence_thaumaturgy"]["trait_id"] == (
            "otherworldly_presence"
        )
        for rule_id, grant in grants.items():
            if rule_id == "otherworldly_presence_thaumaturgy":
                continue
            assert grant["trait_id"] == "fiendish_legacy"
            assert grant["rule_id"] == rule_id
        for grant in grants.values():
            assert grant["spell_ability"] == "cha"
    assert seen[2] == seen[1]
    assert seen[5] == set(expected)


@pytest.mark.parametrize("legacy", sorted(TIEFLING_RESISTANCES))
def test_tiefling_legacy_resistance_is_live(legacy: str) -> None:
    damage_type, rule_ref = TIEFLING_RESISTANCES[legacy]
    sheet = _species_sheet(
        "tiefling",
        {"fiendish_legacy": legacy, "legacy_spellcasting_ability": "int"},
        1,
    )
    engine, instance, combat = _started(sheet)
    view = _view(engine, instance, combat)
    assert engine._resist_damage(view, 11, damage_type) == (5, rule_ref)
    other = "fire" if damage_type != "fire" else "cold"
    assert engine._resist_damage(view, 11, other) == (11, "")


def test_forest_gnome_grants_both_spells_and_pb_scaled_pool() -> None:
    sheet = _species_sheet(
        "gnome",
        {"gnomish_lineage": "forest_gnome", "lineage_spellcasting_ability": "cha"},
        1,
    )
    for level in (1, 2, 3, 5):
        if level > 1:
            sheet = advance(_RUNTIME, sheet, level)
        character = _canonical(sheet)
        _assert_grants(character, GNOME_FOREST, level)
        grants = _species_grants(character)
        assert grants["forest_gnome_minor_illusion"]["trait_id"] == "gnomish_lineage"
        assert grants["forest_gnome_speak_with_animals"]["trait_id"] == "gnomish_lineage"
        assert grants["forest_gnome_minor_illusion"]["spell_ability"] == "cha"
        # Speak with Animals is a Proficiency Bonus pool, not a fixed one.
        expected_pb = 3 if level >= 5 else 2
        pool = character["resources"]["species"]["forest_gnome_speak_with_animals"]
        assert pool["maximum"] == expected_pb
        assert pool["current"] == expected_pb
        assert pool["source_ref"] == "species:gnome:forest_gnome_speak_with_animals"


def test_rock_gnome_and_human_get_no_species_spells() -> None:
    rock = _canonical(_species_sheet(
        "gnome", {"gnomish_lineage": "rock_gnome", "lineage_spellcasting_ability": "int"}, 5,
    ))
    human = _canonical(_species_sheet("human", {}, 5))
    for character in (rock, human):
        assert _species_grants(character) == {}
        assert _projection(character)["species_resources"] == {}
        assert "species" not in (character.get("resources") or {})


def test_flipped_traits_are_declared_deterministic() -> None:
    elf = _BUNDLE.get("species", "elf") or {}
    tiefling = _BUNDLE.get("species", "tiefling") or {}
    gnome = _BUNDLE.get("species", "gnome") or {}
    elf_traits = {row["id"]: row.get("automation_level") for row in elf["traits"]}
    tiefling_traits = {row["id"]: row.get("automation_level") for row in tiefling["traits"]}
    gnome_traits = {row["id"]: row.get("automation_level") for row in gnome["traits"]}
    assert elf_traits["elven_lineage"] == "deterministic"
    assert tiefling_traits["fiendish_legacy"] == "deterministic"
    assert tiefling_traits["otherworldly_presence"] == "deterministic"
    assert tiefling["automation_level"] == "deterministic"
    # Forest Gnome spells are live even though Gnomish Lineage stays guided.
    assert gnome["automation_level"] == "guided"
    assert gnome_traits["gnomish_lineage"] == "guided"
    assert elf["automation_level"] == "guided"


def test_lineages_do_not_leak_each_others_grants() -> None:
    for chosen, expected in ELF_LINEAGES.items():
        character = _canonical(_species_sheet(
            "elf",
            {"elven_lineage": chosen, "lineage_spellcasting_ability": "int"},
            5,
        ))
        assert set(_species_grants(character)) == set(expected)
        for other, rows in ELF_LINEAGES.items():
            if other == chosen:
                continue
            for rule_id in rows:
                assert rule_id not in _species_grants(character)
    for chosen, expected in TIEFLING_LEGACIES.items():
        character = _canonical(_species_sheet(
            "tiefling",
            {"fiendish_legacy": chosen, "legacy_spellcasting_ability": "int"},
            5,
        ))
        assert set(_species_grants(character)) == {
            *expected, *TIEFLING_PRESENCE,
        }
        for other, rows in TIEFLING_LEGACIES.items():
            if other == chosen:
                continue
            for rule_id in rows:
                assert rule_id not in _species_grants(character)


def test_combat_view_projects_species_grants_with_automation_status() -> None:
    sheet = _species_sheet(
        "elf", {"elven_lineage": "drow", "lineage_spellcasting_ability": "cha"}, 3,
    )
    engine, instance, combat = _started(sheet)
    view = _view(engine, instance, combat)
    rows = {
        row["rule_id"]: row
        for row in view["spell_grants"]
        if row.get("source") == "species"
    }
    assert set(rows) == {"drow_dancing_lights", "drow_faerie_fire"}
    assert rows["drow_dancing_lights"]["automation_status"] == "not_automated"
    assert rows["drow_faerie_fire"]["automation_status"] == "automated"
    assert view["species_resources"]["drow_faerie_fire"]["current"] == 1


# ---------------------------------------------------------------------------
# 2. ability choice and non-caster use
# ---------------------------------------------------------------------------


def test_non_caster_uses_the_chosen_lineage_ability() -> None:
    sheet = _species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "wis"}, 1,
    )
    character = _canonical(sheet)
    # A Monk has no class spellcasting block at all.
    assert not (character.get("spellcasting") or {}).get("class")
    ability = "wis"
    assert character["abilities"][ability] > 0
    modifier = ability_modifier(int(character["abilities"][ability]))
    proficiency = int(character["derived"]["proficiency_bonus"])
    grant = _species_grants(character)["high_elf_prestidigitation"]
    assert grant["spell_ability"] == ability
    assert grant["spell_attack_bonus"] == proficiency + modifier
    assert grant["spell_save_dc"] == 8 + proficiency + modifier
    caster = spell_caster(_projection(character), "spell:prestidigitation")
    assert caster["spell_ability"] == ability
    assert caster["spell_attack_bonus"] == proficiency + modifier
    assert caster["spell_save_dc"] == 8 + proficiency + modifier


def test_another_ability_answer_changes_the_numbers() -> None:
    wis = _canonical(_species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "wis"}, 1,
    ))
    int_sheet = _canonical(_species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "int"}, 1,
    ))
    wis_grant = _species_grants(wis)["high_elf_prestidigitation"]
    int_grant = _species_grants(int_sheet)["high_elf_prestidigitation"]
    assert wis_grant["spell_ability"] == "wis"
    assert int_grant["spell_ability"] == "int"
    expected_wis = (
        8 + int(wis["derived"]["proficiency_bonus"])
        + ability_modifier(int(wis["abilities"]["wis"]))
    )
    expected_int = (
        8 + int(int_sheet["derived"]["proficiency_bonus"])
        + ability_modifier(int(int_sheet["abilities"]["int"]))
    )
    assert wis_grant["spell_save_dc"] == expected_wis
    assert int_grant["spell_save_dc"] == expected_int
    assert expected_wis != expected_int


def test_species_ability_stays_off_class_spells_and_other_characters() -> None:
    wizard = _wizard_sheet(
        "tiefling",
        {"fiendish_legacy": "infernal", "legacy_spellcasting_ability": "cha"},
        3,
    )
    character = _canonical(wizard)
    projection = _projection(character)
    # Thaumaturgy is not a Wizard spell: only the species grant supplies it.
    assert "spell:thaumaturgy" not in projection["class_spell_refs"]
    assert spell_caster(projection, "spell:thaumaturgy")["spell_ability"] == "cha"
    class_spell = next(iter(projection["class_spell_refs"]))
    class_caster = spell_caster(projection, class_spell)
    assert class_caster is projection
    assert character["spellcasting"]["class"]["ability"] == "int"
    human = _canonical(_species_sheet("human", {}, 3))
    assert _species_grants(human) == {}
    human_projection = _projection(human)
    assert "spell:thaumaturgy" not in human_projection["spell_refs"]
    assert spell_caster(human_projection, "spell:thaumaturgy") is human_projection


# ---------------------------------------------------------------------------
# 3. free cast vs spell slot
# ---------------------------------------------------------------------------


def test_free_cast_and_slot_cast_are_exclusive_and_pay_their_own_pool() -> None:
    sheet = _wizard_sheet(
        "elf", {"elven_lineage": "wood_elf", "lineage_spellcasting_ability": "wis"}, 5,
    )
    _, instance = monk_instance(_RUNTIME, sheet)
    engine = _RUNTIME._exploration_engine("en")
    spell_ref = "spell:pass_without_trace"
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    projection = _projection(canonical)
    assert spell_ref not in projection["class_spell_refs"]
    assert canonical["resources"]["species"]["wood_elf_pass_without_trace"]["current"] == 1
    slots_before = int(canonical["spellcasting"]["class"]["slots_current"]["2"])
    offered = _offered(engine, instance, spell_ref)
    assert offered is not None and offered["available_slot_levels"] == [0, 2, 3]

    # A slot cast pays the slot, never the species pool.
    slot_cast = _explore(engine, instance, spell_ref, slot_level=2)
    assert slot_cast["ok"], slot_cast
    types = [event["type"] for event in slot_cast["event_batch"]["events"]]
    assert "dnd2024.spell.slot_spent" in types
    assert "dnd2024.class_resource.spent" not in types
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert int(canonical["spellcasting"]["class"]["slots_current"]["2"]) == slots_before - 1
    assert _spent_pool(canonical, "wood_elf_pass_without_trace") == 1

    # A free cast pays the species pool, never the slot.
    free_cast = _explore(engine, instance, spell_ref, slot_level=0)
    assert free_cast["ok"], free_cast
    spent = [
        event for event in free_cast["event_batch"]["events"]
        if event["type"] == "dnd2024.class_resource.spent"
    ]
    assert len(spent) == 1
    assert spent[0]["resource_id"] == "wood_elf_pass_without_trace"
    assert spent[0]["source_ref"] == "species:elf:wood_elf_pass_without_trace"
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert int(canonical["spellcasting"]["class"]["slots_current"]["2"]) == slots_before - 1
    assert _spent_pool(canonical, "wood_elf_pass_without_trace") == 0

    # With the pool empty the free route is refused, the slot route still works.
    refused = _explore(engine, instance, spell_ref, slot_level=0)
    assert refused["ok"] is False
    assert "free spell cast is not available" in str(refused.get("error") or "")
    row = _offered(engine, instance, spell_ref)
    assert row is not None and row["available_slot_levels"] == [2, 3]
    slot_again = _explore(engine, instance, spell_ref, slot_level=2)
    assert slot_again["ok"], slot_again
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert int(canonical["spellcasting"]["class"]["slots_current"]["2"]) == slots_before - 2
    assert _spent_pool(canonical, "wood_elf_pass_without_trace") == 0


def test_free_cast_is_spent_once_and_restored_on_long_rest() -> None:
    sheet = _species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "wis"}, 3,
    )
    _, instance = monk_instance(_RUNTIME, sheet)
    engine = _RUNTIME._exploration_engine("en")
    first = _explore(engine, instance, "spell:detect_magic", slot_level=0)
    assert first["ok"], first
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert _spent_pool(canonical, "high_elf_detect_magic") == 0
    refused = _explore(engine, instance, "spell:detect_magic", slot_level=0)
    assert refused["ok"] is False
    # Detect Magic still has its Ritual tag, but no free-cast level remains.
    row = _offered(engine, instance, "spell:detect_magic")
    assert row is not None and row.get("ritual") is True
    assert row["available_slot_levels"] == []

    # Short rest does not restore a long-rest pool.
    spent_sheet = instance.get_character_sheet("gm")
    short = _RUNTIME.complete_rest(None, spent_sheet, "short")
    assert not any(
        event["type"] == "restore_species_resource" for event in short["events"]
    )
    assert _spent_pool(short["character"]["ruleset_character"], "high_elf_detect_magic") == 0

    long = _RUNTIME.complete_rest(None, short["character"], "long")
    restored = [
        event for event in long["events"]
        if event["type"] == "restore_species_resource"
        and event["resource_id"] == "high_elf_detect_magic"
    ]
    assert restored and restored[0]["before"] == 0 and restored[0]["after"] == 1
    assert _spent_pool(long["character"]["ruleset_character"], "high_elf_detect_magic") == 1


def test_gnome_pb_pool_allows_exactly_proficiency_bonus_casts() -> None:
    sheet = _species_sheet(
        "gnome",
        {"gnomish_lineage": "forest_gnome", "lineage_spellcasting_ability": "int"},
        5,
    )
    _, instance = monk_instance(_RUNTIME, sheet)
    engine = _RUNTIME._exploration_engine("en")
    for remaining in (2, 1, 0):
        result = _explore(engine, instance, "spell:speak_with_animals", slot_level=0)
        assert result["ok"], result
        canonical = instance.get_character_sheet("gm")["ruleset_character"]
        assert _spent_pool(canonical, "forest_gnome_speak_with_animals") == remaining
    refused = _explore(engine, instance, "spell:speak_with_animals", slot_level=0)
    assert refused["ok"] is False
    # Long rest refills the Proficiency Bonus pool to its maximum.
    rested = _RUNTIME.complete_rest(None, instance.get_character_sheet("gm"), "long")
    assert _spent_pool(
        rested["character"]["ruleset_character"],
        "forest_gnome_speak_with_animals",
    ) == 3


# ---------------------------------------------------------------------------
# 4. High Elf cantrip swap
# ---------------------------------------------------------------------------


def test_rest_options_expose_only_the_replaceable_wizard_cantrip() -> None:
    high = _canonical(_species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "int"}, 1,
    ))
    rows = _REST.rest_options(high)["species_cantrips"]
    assert len(rows) == 1
    row = rows[0]
    assert row["rule_id"] == "high_elf_prestidigitation"
    assert row["trait_id"] == "elven_lineage"
    assert row["source_ref"] == "species:elf:high_elf_prestidigitation"
    assert row["spell_ref"] == "spell:prestidigitation"
    assert row["spell_name"]
    wizard_cantrips = wizard_cantrip_refs(_BUNDLE)
    assert [option["ref"] for option in row["options"]] == wizard_cantrips
    assert "spell:prestidigitation" in wizard_cantrips
    assert all(option["level"] == 0 for option in row["options"])
    for species_id, answers, level in (
        ("elf", {"elven_lineage": "drow", "lineage_spellcasting_ability": "int"}, 5),
        ("elf", {"elven_lineage": "wood_elf", "lineage_spellcasting_ability": "int"}, 5),
        ("tiefling", {"fiendish_legacy": "infernal", "legacy_spellcasting_ability": "int"}, 1),
        ("gnome", {"gnomish_lineage": "forest_gnome", "lineage_spellcasting_ability": "int"}, 1),
    ):
        character = _canonical(_species_sheet(species_id, answers, level))
        assert _REST.rest_options(character)["species_cantrips"] == []


def test_high_elf_long_rest_replaces_wizard_cantrip_and_persists() -> None:
    sheet = _species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "int"}, 1,
    )
    assert _species_grants(_canonical(sheet))["high_elf_prestidigitation"]["spell_ref"] == (
        "spell:prestidigitation"
    )
    result = _RUNTIME.complete_rest(
        None, sheet, "long",
        species_cantrips={"high_elf_prestidigitation": "spell:fire_bolt"},
    )
    replaced = [
        event for event in result["events"]
        if event["type"] == "species_cantrip_replaced"
    ]
    assert len(replaced) == 1
    assert replaced[0] == {
        **replaced[0],
        "type": "species_cantrip_replaced",
        "rule_id": "high_elf_prestidigitation",
        "trait_id": "elven_lineage",
        "source_ref": "species:elf:high_elf_prestidigitation",
        "before": "spell:prestidigitation",
        "after": "spell:fire_bolt",
    }
    converted = result["character"]
    canonical = _canonical(converted)
    assert canonical["spellcasting"]["species_cantrips"] == {
        "high_elf_prestidigitation": "spell:fire_bolt",
    }
    projection = _projection(canonical)
    assert _species_grants(canonical)["high_elf_prestidigitation"]["spell_ref"] == (
        "spell:fire_bolt"
    )
    assert "spell:fire_bolt" in projection["spell_refs"]
    assert "spell:prestidigitation" not in projection["spell_refs"]
    assert species_cantrip_overrides(
        canonical, SpeciesTraitResolver(_BUNDLE),
    ) == {"high_elf_prestidigitation": "spell:fire_bolt"}
    assert _REST.rest_options(canonical)["species_cantrips"][0]["spell_ref"] == (
        "spell:fire_bolt"
    )

    # Repeating the same answer is a no-op: no event, choice kept.
    repeat = _RUNTIME.complete_rest(
        None, converted, "long",
        species_cantrips={"high_elf_prestidigitation": "spell:fire_bolt"},
    )
    assert not any(
        event["type"] == "species_cantrip_replaced" for event in repeat["events"]
    )
    assert _canonical(repeat["character"])["spellcasting"]["species_cantrips"] == {
        "high_elf_prestidigitation": "spell:fire_bolt",
    }

    # Advancement (level 2/3, >1 normalize path) keeps the stored choice.
    advanced = advance(_RUNTIME, repeat["character"], 3)
    assert _canonical(advanced)["spellcasting"]["species_cantrips"] == {
        "high_elf_prestidigitation": "spell:fire_bolt",
    }
    assert _species_grants(_canonical(advanced))["high_elf_prestidigitation"]["spell_ref"] == (
        "spell:fire_bolt"
    )

    # Both normalize branches keep the stored choice (<=1 and >1).
    rebuilt_one = _RUNTIME.normalize_character_submission(None, converted)
    assert _canonical(rebuilt_one)["spellcasting"]["species_cantrips"] == {
        "high_elf_prestidigitation": "spell:fire_bolt",
    }
    rebuilt_three = _RUNTIME.normalize_character_submission(None, advanced)
    assert _canonical(rebuilt_three)["spellcasting"]["species_cantrips"] == {
        "high_elf_prestidigitation": "spell:fire_bolt",
    }


def test_high_elf_cantrip_swap_rejects_illegal_choices() -> None:
    sheet = _species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "int"}, 1,
    )
    canonical = _canonical(sheet)
    with pytest.raises(RestError, match="no replaceable species cantrip"):
        _REST.validate_species_cantrips(canonical, {"drow_dancing_lights": "spell:fire_bolt"})
    with pytest.raises(RestError, match="must be a Wizard cantrip"):
        _REST.validate_species_cantrips(canonical, {"high_elf_prestidigitation": "spell:druidcraft"})
    with pytest.raises(RestError, match="must be a Wizard cantrip"):
        _REST.validate_species_cantrips(canonical, {"high_elf_prestidigitation": "spell:detect_magic"})
    with pytest.raises(RestError, match="must be an object"):
        _REST.validate_species_cantrips(canonical, ["spell:fire_bolt"])
    # Drow has no replaceable cantrip at all.
    drow = _canonical(_species_sheet(
        "elf", {"elven_lineage": "drow", "lineage_spellcasting_ability": "int"}, 5,
    ))
    with pytest.raises(RestError, match="no replaceable species cantrip"):
        _REST.validate_species_cantrips(drow, {"high_elf_prestidigitation": "spell:fire_bolt"})
    # Short rest is refused by the runtime transport and by option timing.
    with pytest.raises(ValueError, match="only replaced on a long rest"):
        _RUNTIME.complete_rest(
            None, sheet, "short",
            species_cantrips={"high_elf_prestidigitation": "spell:fire_bolt"},
        )
    _, instance = monk_instance(_RUNTIME, sheet)
    with pytest.raises(ValueError, match="only replaced on a long rest"):
        _RUNTIME.validate_rest_options(
            instance, "gm", "short",
            {"species_cantrips": {"high_elf_prestidigitation": "spell:fire_bolt"}},
        )
    with pytest.raises(ValueError, match="only replaced on a long rest"):
        _RUNTIME.complete_rest(None, sheet, "short", species_cantrips={})


def test_stored_cantrip_choice_fails_closed_when_corrupted() -> None:
    sheet = _species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "int"}, 1,
    )
    for stored in (
        {"high_elf_prestidigitation": "spell:druidcraft"},
        {"unknown_rule": "spell:fire_bolt"},
        {"high_elf_prestidigitation": 123},
    ):
        broken = deepcopy(sheet)
        broken["ruleset_character"].setdefault("spellcasting", {})[
            "species_cantrips"
        ] = stored
        canonical = _canonical(broken)
        with pytest.raises(SpeciesSpellError):
            _projection(canonical)
        with pytest.raises(RestError):
            _REST.rest_options(canonical)
        with pytest.raises(SpeciesSpellError):
            _RUNTIME.normalize_character_submission(None, broken)
    broken = deepcopy(sheet)
    broken["ruleset_character"].setdefault("spellcasting", {})["species_cantrips"] = [
        "spell:fire_bolt",
    ]
    with pytest.raises(SpeciesSpellError, match="must be an object"):
        _projection(_canonical(broken))
    with pytest.raises(ValueError, match="species_cantrips must be an object"):
        _RUNTIME.complete_rest(None, sheet, "long", species_cantrips=["spell:fire_bolt"])


# ---------------------------------------------------------------------------
# 5. Magic Initiate stays separate
# ---------------------------------------------------------------------------


def test_species_grants_never_write_into_magic_initiate() -> None:
    sage = sage_monk_sheet(_RUNTIME)
    sage_canonical = _canonical(sage)
    assert feat_spell_grants(sage_canonical)
    sage_projection = _projection(sage_canonical)
    assert _species_grants(sage_canonical) == {}
    assert sage_projection["species_resources"] == {}
    assert {row["source"] for row in sage_projection["spell_grants"]} == {"feat"}

    # The Acolyte background already grants Magic Initiate (Cleric); the
    # species grants and the cantrip swap must leave that block untouched.
    elf = _species_sheet(
        "elf", {"elven_lineage": "high_elf", "lineage_spellcasting_ability": "int"}, 3,
    )
    before = deepcopy(_canonical(elf)["spellcasting"]["magic_initiate"])
    assert before
    rested = _RUNTIME.complete_rest(
        None, elf, "long",
        species_cantrips={"high_elf_prestidigitation": "spell:fire_bolt"},
    )
    converted = _canonical(rested["character"])
    assert converted["spellcasting"]["magic_initiate"] == before
    assert not any(entry.get("free_cast_used") for entry in before)
    feat_grants = feat_spell_grants(converted)
    assert feat_grants
    assert {row["source"] for row in feat_grants} == {"feat"}
    species_grants = _species_grants(converted)
    assert species_grants
    for grant in species_grants.values():
        assert grant["source"] == "species"
        assert grant["source_kind"] == "species"
        assert "feat_ref" not in grant
        assert "free_cast_available" not in grant
    assert species_spell_grants(converted, SpeciesTraitResolver(_BUNDLE))
    assert species_cantrip_overrides(
        converted, SpeciesTraitResolver(_BUNDLE),
    ) == {"high_elf_prestidigitation": "spell:fire_bolt"}
