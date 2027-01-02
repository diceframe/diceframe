"""Carrying capacity derivation, refresh paths and sheet display.

Covers SRD 5.2.1 Carrying Capacity, Powerful Build's "one size larger for
carrying capacity" clause, the pure ``carrying`` module, canonical refresh in
builder / both reconciliation paths / GM adjustment, and the workbench sheet
entry.  Nothing here enforces an encumbrance state or slows a character.
"""

from __future__ import annotations

import json
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance, GameState
from src.rulesets.dnd2024.character.authoring.contracts import SheetSectionKind
from src.rulesets.dnd2024.character.authoring.sheet import project_sheet
from src.rulesets.dnd2024.character.carrying import (
    carried_weight_lb,
    carrying_capacity_lb,
    carrying_state,
    push_drag_lift_lb,
    size_carry_multiplier,
)
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.character.species_rules import (
    SpeciesDeclarationError,
    SpeciesTraitResolver,
    validate_trait_rules,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_characters
from src.webui.table_surface_projection import build_actor_summary

ROOT = Path(__file__).resolve().parents[2]
GOLIATH_JSON = (
    ROOT / "templates" / "rulesets" / "dnd2024_srd"
    / "content" / "species" / "goliath.json"
)
PLAYER = "p1"

#: fighter_a + soldier_a at Strength 16: items 148 lb, 18 GP = 0.36 lb.
GOLIATH_CARRYING = {
    "carried_weight_lb": 148.36,
    "carrying_capacity_lb": 480,
    "push_drag_lift_lb": 480,
    "remaining_lb": 331.64,
    "over_capacity": False,
    "unknown_weight_item_refs": [],
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _draft(species_ref: str) -> dict:
    return {
        "locale": "en",
        "name": "Carry Test",
        "level": 1,
        "alignment": "neutral_good",
        "ability_method": "standard_array",
        "base_abilities": {
            "str": 14, "dex": 15, "con": 13, "int": 12, "wis": 10, "cha": 8,
        },
        "background_ability_bonuses": {"str": 2, "con": 1},
        "class_ref": "class:fighter",
        "species_ref": species_ref,
        "background_ref": "background:soldier",
        "class_skill_refs": ["skill:insight", "skill:perception"],
        "class_feature_feat_choices": {"fighting_style": "feat:archery"},
        "equipment_package_ref": "equipment_package:fighter_a",
        "background_equipment_package_ref": "equipment_package:soldier_a",
        "language_refs": ["language:common", "language:dwarvish", "language:elvish"],
    }


def _sheet(runtime: Dnd2024Runtime, species: str = "goliath") -> dict:
    draft = _draft(f"species:{species}")
    choices = runtime.builder_choices(None, draft)
    if choices["species_sizes"]:
        draft["species_size"] = "medium"
    answers = {}
    for choice in choices["species_choices"]:
        options = choice.get("option_ids") or choice.get("option_refs") or []
        answers[choice["id"]] = options[0]
    if answers:
        draft["species_choice_answers"] = answers
    if choices["species_skill_count"]:
        draft["species_skill_refs"] = [
            row["ref"]
            for row in choices["species_skills"][:choices["species_skill_count"]]
        ]
    if choices["species_feat_count"]:
        draft["species_feat_refs"] = ["feat:alert"]
    if choices["class_tool_count"]:
        draft["class_tool_refs"] = [
            row["ref"]
            for row in choices["class_tools"][:choices["class_tool_count"]]
        ]
    assert runtime.validate_character(None, draft) == []
    return runtime.finalize_character(None, draft)


def _instance(runtime: Dnd2024Runtime, sheet: dict) -> GameInstance:
    instance = GameInstance(("web", "carry", "bot"))
    instance.state = GameState.ACTIVE_ACTION
    instance.round_number = 1
    instance.language = "en"
    instance.players[PLAYER] = {
        "character_name": "Carry Test", "character_sheet": sheet,
    }
    return instance


def _reconcile(
    runtime: Dnd2024Runtime, instance: GameInstance, domain: str = "equipment",
) -> dict | None:
    return runtime.reconcile_character_state(
        instance, PLAYER, frozenset({domain}),
    )


# ---------------------------------------------------------------------------
# 1. formula table and Powerful Build semantics


@pytest.mark.parametrize(
    "size, strength, capacity, push",
    [
        ("tiny", 10, 75, 150),
        ("tiny", 16, 120, 240),
        ("small", 10, 150, 300),
        ("medium", 16, 240, 480),
        ("large", 16, 480, 960),
        ("huge", 16, 960, 1920),
        ("gargantuan", 16, 1920, 3840),
    ],
)
def test_carrying_capacity_and_push_table(
    size: str, strength: int, capacity: int, push: int,
) -> None:
    assert carrying_capacity_lb(strength, size) == Decimal(capacity)
    assert push_drag_lift_lb(strength, size) == Decimal(push)


def test_size_multiplier_and_invalid_inputs_fail_closed() -> None:
    assert size_carry_multiplier(" Medium ") == Decimal(1)
    assert size_carry_multiplier("TINY") == Decimal("0.5")
    assert size_carry_multiplier("unknown") == 0
    assert carrying_capacity_lb(16, "unknown") == 0
    assert push_drag_lift_lb(16, "unknown") == 0
    for illegal in (-1, True, "16", None):
        assert carrying_capacity_lb(illegal, "medium") == 0
        assert push_drag_lift_lb(illegal, "medium") == 0
    # Invalid size steps count as no increase, never as a guessed bigger size.
    assert carrying_capacity_lb(16, "medium", True) == 240
    assert carrying_capacity_lb(16, "medium", -2) == 240


def test_powerful_build_steps_only_raise_carrying_capacity() -> None:
    # STR 16 Goliath counts as Large for capacity only.
    assert carrying_capacity_lb(16, "medium", 1) == 480
    assert push_drag_lift_lb(16, "medium") == 480
    # Same character without Powerful Build.
    assert carrying_capacity_lb(16, "medium") == 240
    assert push_drag_lift_lb(16, "medium") == 480
    # Large Form: actual Large + one size step = Huge for capacity only.
    assert carrying_capacity_lb(16, "large", 1) == 960
    assert push_drag_lift_lb(16, "large") == 960
    assert carrying_capacity_lb(16, "large") == 480
    # Capacity stops at Gargantuan.
    assert carrying_capacity_lb(16, "huge", 2) == 1920
    assert carrying_capacity_lb(16, "gargantuan", 5) == 1920
    assert carrying_capacity_lb(16, "large", 4) == 1920


# ---------------------------------------------------------------------------
# 2. declaration, validation and resolver


def _species_with(rules: list[dict]) -> dict:
    return {
        "id": "testling",
        "traits": [{
            "id": "trait_a",
            "source_ref": "test:original",
            "automation_level": "guided",
        }],
        "trait_rules": rules,
    }


class _SpeciesBundle:
    def __init__(self, species: dict) -> None:
        self._species = species

    def get(self, kind: str, entity_id: str = ""):
        if kind == "species" and entity_id == self._species["id"]:
            return self._species
        return None


def test_carrying_capacity_declaration_validates_and_resolves_without_name_branches(
    bundle,
) -> None:
    goliath = bundle.get("species", "goliath")
    rule = next(
        row for row in goliath["trait_rules"] if row["id"] == "powerful_build"
    )
    kinds = [effect["kind"] for effect in rule["effects"]]
    assert kinds == ["check_advantage", "carrying_capacity"]
    assert rule["effects"][0]["abilities"] == ["str", "dex"]
    assert rule["effects"][0]["purpose"] == "end_grapple"
    assert rule["effects"][1] == {"kind": "carrying_capacity", "size_steps": 1}
    assert goliath["automation_level"] == "deterministic"
    assert next(
        t for t in goliath["traits"] if t["id"] == "powerful_build"
    )["automation_level"] == "deterministic"

    resolver = SpeciesTraitResolver(bundle)
    assert resolver.carrying_capacity_size_steps(
        {"species_ref": "species:goliath", "level": 1},
    ) == 1
    assert resolver.carrying_capacity_size_steps(
        {"species_ref": "species:human", "level": 1},
    ) == 0
    assert resolver.carrying_capacity_size_steps({}) == 0

    # A synthetic species gets the same treatment: no trait/species name branch.
    synthetic = _species_with([
        {
            "id": "bulk", "trait_id": "trait_a", "trigger": "passive",
            "effects": [{"kind": "carrying_capacity", "size_steps": 2}],
        },
        {
            "id": "bulk_more", "trait_id": "trait_a", "trigger": "passive",
            "effects": [{"kind": "carrying_capacity", "size_steps": 1}],
        },
    ])
    validate_trait_rules(synthetic)
    assert SpeciesTraitResolver(_SpeciesBundle(synthetic)).carrying_capacity_size_steps(
        {"species_ref": "species:testling", "level": 1},
    ) == 3


@pytest.mark.parametrize(
    "effect",
    [
        {"kind": "carrying_capacity", "size_steps": 0},
        {"kind": "carrying_capacity", "size_steps": -1},
        {"kind": "carrying_capacity", "size_steps": True},
        {"kind": "carrying_capacity", "size_steps": "1"},
        {"kind": "carrying_capacity"},
        {"kind": "carrying_capacity", "size_steps": 1, "extra": 1},
    ],
)
def test_malformed_carrying_capacity_declaration_is_rejected(effect: dict) -> None:
    species = _species_with([{
        "id": "bulk", "trait_id": "trait_a", "trigger": "passive",
        "effects": [effect],
    }])
    with pytest.raises(SpeciesDeclarationError):
        validate_trait_rules(species)


# ---------------------------------------------------------------------------
# 3. builder derivation and refresh paths


def test_builder_derives_carrying_for_goliath_and_human(runtime) -> None:
    sheet = _sheet(runtime, "goliath")
    canonical = sheet["ruleset_character"]
    assert canonical["abilities"]["str"] == 16
    assert canonical["derived"]["carrying"] == GOLIATH_CARRYING

    human = _sheet(runtime, "human")["ruleset_character"]
    carrying = human["derived"]["carrying"]
    assert carrying["carrying_capacity_lb"] == 240
    assert carrying["push_drag_lift_lb"] == 480
    assert carrying["carried_weight_lb"] == 148.36
    assert carrying["remaining_lb"] == 91.64


def test_live_reconcile_refreshes_carrying_and_is_idempotent(runtime) -> None:
    instance = _instance(runtime, _sheet(runtime, "goliath"))
    sheet = instance.get_character_sheet(PLAYER)
    canonical = sheet["ruleset_character"]
    grants_before = deepcopy(canonical["equipment"]["item_grants"])

    first = _reconcile(runtime, instance)
    assert first is not None
    sheet = instance.get_character_sheet(PLAYER)
    canonical = sheet["ruleset_character"]
    assert canonical["derived"]["carrying"] == GOLIATH_CARRYING
    assert len(canonical["equipment"]["item_grants"]) == len(grants_before)
    revision = sheet.get("ruleset_revision")

    # A second identical reconcile is a no-op: no revision bump.
    assert _reconcile(runtime, instance) is None
    assert instance.get_character_sheet(PLAYER).get("ruleset_revision") == revision

    # Dropping the 20 arrows removes 1 lb.
    sheet = instance.get_character_sheet(PLAYER)
    sheet["inventory"] = [
        row for row in sheet["inventory"]
        if row.get("item_ref") != "item:arrows"
    ]
    instance.set_character_sheet(PLAYER, sheet)
    assert _reconcile(runtime, instance, "inventory") is not None
    carrying = instance.get_character_sheet(PLAYER)["ruleset_character"]["derived"]["carrying"]
    assert carrying["carried_weight_lb"] == 147.36
    assert carrying["remaining_lb"] == 332.64

    # Adding a magic ring with no printed weight grows the unknown list
    # without inventing weight.
    sheet = instance.get_character_sheet(PLAYER)
    sheet["inventory"] = [
        *sheet["inventory"],
        {
            "name": "Ring of Protection",
            "type": "ring",
            "qty": 1,
            "item_ref": "item:ring_of_protection",
            "rarity": "rare",
            "requires_attunement": True,
        },
    ]
    instance.set_character_sheet(PLAYER, sheet)
    assert _reconcile(runtime, instance, "inventory") is not None
    carrying = instance.get_character_sheet(PLAYER)["ruleset_character"]["derived"]["carrying"]
    assert carrying["carried_weight_lb"] == 147.36
    assert carrying["unknown_weight_item_refs"] == ["item:ring_of_protection"]

    # Buying a longsword adds 3 lb and clears the unknown ring afterwards.
    sheet = instance.get_character_sheet(PLAYER)
    sheet["inventory"] = [
        row for row in sheet["inventory"]
        if row.get("item_ref") != "item:ring_of_protection"
    ] + [{
        "name": "Longsword",
        "type": "weapon",
        "qty": 1,
        "item_ref": "item:longsword",
        "rarity": "none",
        "requires_attunement": False,
    }]
    instance.set_character_sheet(PLAYER, sheet)
    assert _reconcile(runtime, instance, "inventory") is not None
    carrying = instance.get_character_sheet(PLAYER)["ruleset_character"]["derived"]["carrying"]
    assert carrying["carried_weight_lb"] == 150.36
    assert carrying["remaining_lb"] == 329.64
    assert carrying["unknown_weight_item_refs"] == []


def test_canonical_only_reconcile_tracks_carrying(runtime, bundle) -> None:
    canonical = deepcopy(_sheet(runtime, "goliath")["ruleset_character"])
    canonical["equipment"]["item_refs"] = ["item:longsword"]
    canonical["equipment"]["items"] = [{
        "instance_id": "inst-1", "item_ref": "item:longsword", "slot": "weapon",
    }]
    canonical["equipment"]["coins_gp"] = 50
    reconciler = Dnd2024CharacterStateReconciler(bundle)

    first = reconciler.reconcile_canonical(canonical)
    assert first is not None
    assert canonical["derived"]["carrying"] == {
        "carried_weight_lb": 4,
        "carrying_capacity_lb": 480,
        "push_drag_lift_lb": 480,
        "remaining_lb": 476,
        "over_capacity": False,
        "unknown_weight_item_refs": [],
    }
    assert reconciler.reconcile_canonical(canonical) is None

    canonical["equipment"]["item_refs"] = ["item:chain_mail"]
    canonical["equipment"]["items"] = [{
        "instance_id": "inst-2", "item_ref": "item:chain_mail", "slot": "body",
    }]
    canonical["equipment"]["coins_gp"] = 0
    assert reconciler.reconcile_canonical(canonical) is not None
    assert canonical["derived"]["carrying"]["carried_weight_lb"] == 55


def test_large_form_override_changes_capacity_and_removal_restores(runtime) -> None:
    instance = _instance(runtime, _sheet(runtime, "goliath"))
    _reconcile(runtime, instance)

    sheet = instance.get_character_sheet(PLAYER)
    canonical = sheet["ruleset_character"]
    canonical["long_effects"] = {
        "species:goliath:large_form": {
            "feature_id": "species:goliath:large_form",
            "expires_at": 600,
            "detail": {"size": "large", "source_ref": "species:goliath:large_form"},
        },
    }
    instance.set_character_sheet(PLAYER, sheet)
    assert _reconcile(runtime, instance) is not None
    carrying = instance.get_character_sheet(PLAYER)["ruleset_character"]["derived"]["carrying"]
    assert carrying["carrying_capacity_lb"] == 960
    assert carrying["push_drag_lift_lb"] == 960
    assert carrying["remaining_lb"] == 811.64

    sheet = instance.get_character_sheet(PLAYER)
    sheet["ruleset_character"].pop("long_effects", None)
    instance.set_character_sheet(PLAYER, sheet)
    assert _reconcile(runtime, instance) is not None
    carrying = instance.get_character_sheet(PLAYER)["ruleset_character"]["derived"]["carrying"]
    assert carrying["carrying_capacity_lb"] == 480
    assert carrying["push_drag_lift_lb"] == 480


def test_gm_adjustment_refreshes_carrying(runtime) -> None:
    current = _sheet(runtime, "goliath")
    updated, _summary = ruleset_characters._apply_gm_adjustment(
        runtime, deepcopy(current), {"abilities": {"str": 18}},
    )
    carrying = updated["ruleset_character"]["derived"]["carrying"]
    assert carrying["carrying_capacity_lb"] == 540
    assert carrying["push_drag_lift_lb"] == 540
    assert carrying["carried_weight_lb"] == 148.36

    updated, _summary = ruleset_characters._apply_gm_adjustment(
        runtime, _sheet(runtime, "goliath"), {"gold": 100},
    )
    carrying = updated["ruleset_character"]["derived"]["carrying"]
    assert updated["ruleset_character"]["equipment"]["coins_gp"] == 100
    assert carrying["carried_weight_lb"] == 150
    assert carrying["remaining_lb"] == 330


# ---------------------------------------------------------------------------
# 4. sheet projection and table summary


def test_gm_adjustment_preserves_worn_and_condition_strength_for_carrying(runtime) -> None:
    current = _sheet(runtime, "goliath")
    canonical = current["ruleset_character"]
    canonical["equipment"]["item_refs"] = [
        *canonical["equipment"]["item_refs"],
        "item:gauntlets_of_ogre_power",
    ]
    canonical["attunement"]["refs"] = [
        *canonical["attunement"].get("refs", []),
        "item:gauntlets_of_ogre_power",
    ]
    current["equipment"] = [
        *current["equipment"],
        {
            "name": "Gauntlets of Ogre Power", "type": "wondrous", "qty": 1,
            "item_ref": "item:gauntlets_of_ogre_power", "rarity": "uncommon",
            "requires_attunement": True, "slot": "hands",
        },
    ]
    updated, _summary = ruleset_characters._apply_gm_adjustment(
        runtime, deepcopy(current), {"gold": 100},
    )
    carrying = updated["ruleset_character"]["derived"]["carrying"]
    # Gauntlets set Strength to 19; Powerful Build doubles the medium capacity.
    assert carrying["carrying_capacity_lb"] == 570
    assert carrying["push_drag_lift_lb"] == 570
    assert carrying["carried_weight_lb"] == 150
    assert carrying["unknown_weight_item_refs"] == ["item:gauntlets_of_ogre_power"]

    potion = _sheet(runtime, "goliath")
    potion["ruleset_character"]["conditions"] = {
        "potion_of_giant_strength_hill": {"set_ability": {"str": 21}},
    }
    updated, _summary = ruleset_characters._apply_gm_adjustment(
        runtime, deepcopy(potion), {"hp": 5},
    )
    carrying = updated["ruleset_character"]["derived"]["carrying"]
    assert carrying["carrying_capacity_lb"] == 630
    assert carrying["push_drag_lift_lb"] == 630


def test_spellbook_weight_matches_its_own_srd_item(runtime) -> None:
    bundle = runtime.load_bundle("en")
    assert bundle.get("item", "spellbook")["weight_lb"] == 3
    assert bundle.get("item", "history_book")["weight_lb"] == 5


def test_sheet_projection_lists_carrying_entry_in_both_locales(runtime) -> None:
    canonical = _sheet(runtime, "goliath")["ruleset_character"]
    bundle_en = runtime.load_bundle("en")
    bundle_zh = runtime.load_bundle("zh-CN")

    sheet = project_sheet(canonical, bundle_en)
    assert [section.id for section in sheet.sections] == [
        "identity", "abilities", "skills", "proficiencies", "features",
        "equipment", "persona",
    ]
    equipment = next(section for section in sheet.sections if section.id == "equipment")
    assert equipment.kind == SheetSectionKind.EQUIPMENT
    entry = equipment.entries[-1]
    assert entry.id == "equipment:carrying"
    assert entry.label == "Carrying capacity"
    assert entry.value == "148.36 / 480 lb"
    assert entry.detail is None
    assert entry.source_ref == "derived:carrying"
    assert entry.tags == []
    assert len(equipment.entries) == 13

    zh_sheet = project_sheet(canonical, bundle_zh)
    zh_equipment = next(section for section in zh_sheet.sections if section.id == "equipment")
    zh_entry = zh_equipment.entries[-1]
    assert zh_entry.id == "equipment:carrying"
    assert zh_entry.label == "载重"
    assert zh_entry.value == "148.36 / 480 磅"
    assert zh_entry.detail is None


def test_sheet_projection_flags_unknown_weights_and_never_writes_back(runtime) -> None:
    bundle_en = runtime.load_bundle("en")
    bundle_zh = runtime.load_bundle("zh-CN")
    canonical = deepcopy(_sheet(runtime, "goliath")["ruleset_character"])
    canonical["derived"]["carrying"] = {
        **GOLIATH_CARRYING,
        "unknown_weight_item_refs": ["item:ring_of_protection"],
    }
    equipment = next(
        section for section in project_sheet(canonical, bundle_en).sections
        if section.id == "equipment"
    )
    entry = equipment.entries[-1]
    assert entry.value == "148.36 / 480 lb"
    assert entry.detail == (
        "1 carried item(s) have no listed weight; "
        "the total counts known weights only"
    )
    zh_entry = next(
        section for section in project_sheet(canonical, bundle_zh).sections
        if section.id == "equipment"
    ).entries[-1]
    assert "1 件随身物品没有列出重量" in zh_entry.detail

    # Old card without derived.carrying: computed on the fly from grants, and
    # the canonical record is left untouched.
    old = deepcopy(_sheet(runtime, "goliath")["ruleset_character"])
    old["derived"].pop("carrying", None)
    old["equipment"].pop("items", None)
    old_entry = next(
        section for section in project_sheet(old, bundle_en).sections
        if section.id == "equipment"
    ).entries[-1]
    assert old_entry.value == "148.36 / 480 lb"
    assert "carrying" not in old["derived"]

    # Old card with only an unweighted item reports unknown and zero known weight.
    bare = deepcopy(old)
    bare["equipment"]["items"] = [{
        "instance_id": "inst-1",
        "item_ref": "item:ring_of_protection",
        "slot": "ring",
    }]
    bare_entry = next(
        section for section in project_sheet(bare, bundle_en).sections
        if section.id == "equipment"
    ).entries[-1]
    assert bare_entry.value == "0.36 / 480 lb"
    assert bare_entry.detail == (
        "1 carried item(s) have no listed weight; "
        "the total counts known weights only"
    )
    assert "carrying" not in bare["derived"]


def test_table_summary_does_not_show_carrying_as_a_summary_tile(runtime) -> None:
    sheet = _sheet(runtime, "goliath")
    derived = sheet["ruleset_character"]["derived"]
    assert isinstance(derived["carrying"], dict)
    summary = build_actor_summary(
        {"character_sheet": sheet}, None, language="en",
    )
    keys = [tile["key"] for tile in summary["summary_stats"]]
    assert "carrying" not in keys
    assert all(
        "carrying" not in tile["label"].lower() for tile in summary["summary_stats"]
    )
    # Focused probe with a free tile slot: the object must still be skipped,
    # so a shape change to a scalar would surface here as a tile.
    probe = deepcopy(sheet)
    probe["ruleset_character"]["derived"] = {"carrying": derived["carrying"]}
    probe_summary = build_actor_summary(
        {"character_sheet": probe}, None, language="en",
    )
    probe_keys = [tile["key"] for tile in probe_summary["summary_stats"]]
    assert "carrying" not in probe_keys


def test_carrying_module_handles_empty_rows_and_goliath_grant_state(runtime, bundle) -> None:
    state = carrying_state(
        bundle, strength=16, size="medium", size_steps=1, rows=[], coins_gp=0,
    )
    assert state == {
        "carried_weight_lb": 0,
        "carrying_capacity_lb": 480,
        "push_drag_lift_lb": 480,
        "remaining_lb": 480,
        "over_capacity": False,
        "unknown_weight_item_refs": [],
    }
    assert carried_weight_lb(bundle, []) == (Decimal(0), [])
    # Over capacity keeps a negative remaining instead of clamping to zero.
    heavy = carrying_state(
        bundle,
        strength=8,
        size="medium",
        rows=[{"item_ref": "item:chain_mail", "qty": 2}],
    )
    assert heavy["carrying_capacity_lb"] == 120
    assert heavy["carried_weight_lb"] == 110
    assert heavy["over_capacity"] is False
    overloaded = carrying_state(
        bundle,
        strength=8,
        size="medium",
        rows=[{"item_ref": "item:chain_mail", "qty": 3}],
    )
    assert overloaded["over_capacity"] is True
    assert overloaded["remaining_lb"] == -45
    assert json.loads(GOLIATH_JSON.read_text(encoding="utf-8"))["automation_level"] == (
        "deterministic"
    )
