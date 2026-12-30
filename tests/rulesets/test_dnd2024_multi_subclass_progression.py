"""Engine-internal multi-subclass support on Dnd2024ProgressionCatalog.

Slice A is pure engine refactoring: bundles with multiple subclasses per class
already load, drive candidate options, grant the chosen subclass's owner-scoped
features, and refuse foreign refs through the real advancement/repair/resolver
entry points. Package installation is intentionally not involved here.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from typing import Any

import pytest

from src.rulesets.dnd2024.features.errors import ClassFeatureError
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
from src.rulesets.dnd2024.progression.catalog import (
    Dnd2024ProgressionCatalog,
    ProgressionCatalogError,
    pending_subclass_level_for,
    subclass_candidate_rows,
    subclass_for_ref,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

SHADOW_REF = "subclass:shadow_blade"
CHAMPION_REF = "subclass:champion"
THIEF_REF = "subclass:thief"


@pytest.fixture(scope="module")
def srd_bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def derived_bundle(srd_bundle):
    """SRD bundle where fighter gains a second subclass ``shadow_blade``."""

    entities = deepcopy(srd_bundle.entities)
    sc = entities["subclass_catalog"]["srd_subclasses"]
    champion = sc["subclasses"]["fighter"]
    sc["subclasses"]["fighter"] = [
        champion,
        {
            "id": "shadow_blade",
            "class_ref": "class:fighter",
            "source_ref": "test:c5:shadow-blade",
            "feature_ids_by_level": {"3": ["shadow_edge"], "6": ["shadow_surge"]},
        },
    ]
    sc["labels"]["shadow_blade"] = "Shadow Blade"
    sc["summaries"]["shadow_blade"] = "A synthetic shadow blade tradition."

    cf = entities["class_feature_catalog"]["srd_class_features"]
    cf["classes"]["fighter"]["features"].extend([
        {
            "id": "shadow_edge",
            "owner": "subclass:shadow_blade",
            "minimum_level": 3,
            "source_ref": "test:c5:shadow-edge",
            "summary": "Synthetic level 3 feature.",
            "parameters": {"initiative_advantage": True},
        },
        {
            "id": "shadow_surge",
            "owner": "subclass:shadow_blade",
            "minimum_level": 6,
            "source_ref": "test:c5:shadow-surge",
            "summary": "Synthetic level 6 feature.",
            "parameters": {"turn_start_heroic_inspiration": True},
        },
    ])
    cf["labels"]["shadow_edge"] = "Shadow Edge"
    cf["labels"]["shadow_surge"] = "Shadow Surge"
    return replace(srd_bundle, entities=entities)


@pytest.fixture(scope="module")
def fighter_cards(srd_bundle) -> dict[str, dict[str, Any]]:
    """One real level-2 card and one real level-5 card, built once per module."""

    runtime = Dnd2024Runtime()
    engine = Dnd2024AdvancementEngine(srd_bundle)
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    draft = {**preset["draft"], "locale": "en", "name": "Multi Subclass Tester"}
    card = runtime.finalize_character(None, draft)["ruleset_character"]
    while int(card["build"]["level"]) < 2:
        card = engine.apply_next_level(card, {})
    two = deepcopy(card)
    while int(card["build"]["level"]) < 5:
        requirements = {row["id"] for row in engine.preview_next_level(card)["requirements"]}
        answers: dict[str, Any] = {}
        if "subclass_ref" in requirements:
            answers["subclass_ref"] = CHAMPION_REF
        if "ability_score_increases" in requirements:
            answers["ability_score_increases"] = {"str": 2}
        card = engine.apply_next_level(card, answers)
    return {"two": two, "five": card}


def _subclass_table(entities: dict[str, Any]) -> dict[str, Any]:
    return entities["subclass_catalog"]["srd_subclasses"]["subclasses"]


def test_catalog_keys_and_candidate_lookups(derived_bundle) -> None:
    catalog = Dnd2024ProgressionCatalog.from_bundle(derived_bundle)

    assert "fighter" not in catalog.subclasses
    assert "champion" in catalog.subclasses and "shadow_blade" in catalog.subclasses
    assert [row["id"] for row in catalog.subclasses_for_class("class:fighter")] == [
        "champion", "shadow_blade",
    ]
    assert subclass_candidate_rows(catalog, "class:fighter")[0]["id"] == "champion"
    assert catalog.subclass_by_id("shadow_blade")["class_ref"] == "class:fighter"
    assert catalog.subclass_by_id("does_not_exist") is None
    # Returned rows are copies: mutating a candidate must not corrupt the catalog.
    rows = catalog.subclasses_for_class("class:fighter")
    rows[1]["feature_ids_by_level"]["3"] = []
    assert catalog.subclasses["shadow_blade"]["feature_ids_by_level"]["3"] == ["shadow_edge"]

    with pytest.raises(ProgressionCatalogError, match="ambiguous subclass choice"):
        catalog.subclass_choice("class:fighter")
    assert catalog.subclass_choice("class:rogue")["id"] == "thief"
    with pytest.raises(ProgressionCatalogError, match="unknown class progression"):
        catalog.subclass_choice("class:nonexistent")


def test_from_bundle_accepts_bare_dict_and_mixed_values(srd_bundle) -> None:
    pure_srd = Dnd2024ProgressionCatalog.from_bundle(srd_bundle)
    assert set(pure_srd.subclasses) == {
        str(row["id"]) for row in srd_bundle.entities["subclass_catalog"]["srd_subclasses"]["subclasses"].values()
    }

    entities = deepcopy(srd_bundle.entities)
    sc = _subclass_table(entities)
    rogue_row = sc["rogue"]
    sc["rogue"] = [rogue_row, {
        "id": "mastermind_test",
        "class_ref": "class:rogue",
        "source_ref": "test:c5:mastermind-test",
        "feature_ids_by_level": {"3": ["supreme_sneak"]},
    }]
    mixed = Dnd2024ProgressionCatalog.from_bundle(replace(srd_bundle, entities=entities))
    assert [row["id"] for row in mixed.subclasses_for_class("class:rogue")] == ["thief", "mastermind_test"]


@pytest.mark.parametrize("mutation, match", [
    (lambda t: t["fighter"].append({
        "id": "shadow_blade_copy", "class_ref": "class:rogue",
        "source_ref": "test:c5:x", "feature_ids_by_level": {"3": ["fast_hands"]},
    }), "class_ref"),
    (lambda t: t.update(fighter=[]), "non-empty"),
    (lambda t: t.pop("rogue"), "cover every class"),
    (lambda t: t.update(fighter=["not-a-dict"]), "must be objects"),
])
def test_invalid_subclass_table_shapes_fail_closed(derived_bundle, mutation, match) -> None:
    entities = deepcopy(derived_bundle.entities)
    mutation(_subclass_table(entities))
    with pytest.raises(ProgressionCatalogError, match=match):
        Dnd2024ProgressionCatalog.from_bundle(replace(derived_bundle, entities=entities))


def test_duplicate_subclass_id_across_classes_is_rejected(derived_bundle) -> None:
    entities = deepcopy(derived_bundle.entities)
    table = _subclass_table(entities)
    table["rogue"] = [
        table["rogue"],
        {**deepcopy(table["fighter"][1]), "class_ref": "class:rogue"},
    ]
    with pytest.raises(ProgressionCatalogError, match="duplicate subclass id"):
        Dnd2024ProgressionCatalog.from_bundle(replace(derived_bundle, entities=entities))


def test_public_subclass_helpers_scope_refs_to_the_class(derived_bundle) -> None:
    catalog = Dnd2024ProgressionCatalog.from_bundle(derived_bundle)
    assert subclass_for_ref(catalog, "class:fighter", SHADOW_REF)["id"] == "shadow_blade"
    assert subclass_for_ref(catalog, "class:rogue", SHADOW_REF) is None
    assert subclass_for_ref(catalog, "class:fighter", THIEF_REF) is None
    assert subclass_for_ref(catalog, "class:fighter", "shadow_blade") is None
    assert subclass_for_ref(catalog, "class:fighter", None) is None

    assert pending_subclass_level_for(catalog, "class:fighter", {}, 2) is None
    assert pending_subclass_level_for(catalog, "class:fighter", {}, 5) == 3
    assert pending_subclass_level_for(catalog, "class:fighter", {"subclass_ref": SHADOW_REF}, 5) is None


def test_advancement_offers_all_candidates_and_grants_only_chosen_subclass(
    derived_bundle, fighter_cards,
) -> None:
    engine = Dnd2024AdvancementEngine(derived_bundle)
    two = deepcopy(fighter_cards["two"])

    preview = engine.preview_next_level(two, {})
    assert preview["ok"] is False
    req = next(row for row in preview["requirements"] if row["id"] == "subclass_ref")
    assert req["kind"] == "single" and req["required"] is True
    assert [opt["value"] for opt in req["options"]] == [CHAMPION_REF, SHADOW_REF]
    assert req["options"][1]["name"] == "Shadow Blade"
    assert req["options"][1]["description"] == "A synthetic shadow blade tradition."

    shadow_preview = engine.preview_next_level(two, {"subclass_ref": SHADOW_REF})
    assert shadow_preview["ok"] is True
    assert "shadow_edge" in shadow_preview["diff"]["gained_feature_ids"]
    assert "improved_critical" not in shadow_preview["diff"]["gained_feature_ids"]
    assert "remarkable_athlete" not in shadow_preview["diff"]["gained_feature_ids"]

    shadow_three = engine.apply_next_level(two, {"subclass_ref": SHADOW_REF})
    assert shadow_three["features"]["subclass_ref"] == SHADOW_REF
    assert "shadow_edge" in shadow_three["progression"]["history"][-1]["diff"]["gained_feature_ids"]
    resolver = Dnd2024ClassFeatureResolver(derived_bundle)
    assert resolver.has_feature(shadow_three, "shadow_edge", owner="subclass:shadow_blade")
    assert not resolver.has_feature(shadow_three, "improved_critical")

    # Level 3 -> 4 keeps the already chosen second subclass without re-picking.
    four_reqs = {row["id"] for row in engine.preview_next_level(shadow_three)["requirements"]}
    four_choices: dict[str, Any] = {}
    if "ability_score_increases" in four_reqs:
        four_choices["ability_score_increases"] = {"str": 2}
    four = engine.apply_next_level(shadow_three, four_choices)
    assert four["features"]["subclass_ref"] == SHADOW_REF
    four_features = resolver.features_for(four)
    assert any(d.owner == "subclass:shadow_blade" and d.id == "shadow_edge" for d in four_features)
    assert all(d.id != "improved_critical" for d in four_features)

    # Foreign or unknown subclass refs are rejected before any state change.
    for bad in ("subclass:thief", "subclass:rogue_only", "shadow_blade"):
        bad_preview = engine.preview_next_level(two, {"subclass_ref": bad})
        assert bad_preview["ok"] is False
        assert any("not an available subclass for this class" in err for err in bad_preview["errors"])
        with pytest.raises(ProgressionCatalogError, match="not an available subclass"):
            engine.apply_next_level(two, {"subclass_ref": bad})
    assert "subclass_ref" not in two.get("features", {})


def test_champion_choice_does_not_grant_second_subclass_features(derived_bundle, fighter_cards) -> None:
    engine = Dnd2024AdvancementEngine(derived_bundle)
    champion_preview = engine.preview_next_level(deepcopy(fighter_cards["two"]), {"subclass_ref": CHAMPION_REF})
    assert "improved_critical" in champion_preview["diff"]["gained_feature_ids"]
    assert "shadow_edge" not in champion_preview["diff"]["gained_feature_ids"]
    three = engine.apply_next_level(deepcopy(fighter_cards["two"]), {"subclass_ref": CHAMPION_REF})
    resolver = Dnd2024ClassFeatureResolver(derived_bundle)
    assert resolver.has_feature(three, "improved_critical", owner="subclass:champion")
    assert not resolver.has_feature(three, "shadow_edge")

    # Switching an already chosen subclass is forbidden even if the target is a candidate.
    preview = engine.preview_next_level(three, {"subclass_ref": SHADOW_REF})
    assert preview["ok"] is False
    assert any("cannot be changed once selected" in err for err in preview["errors"])


def test_missing_choices_and_repair_offer_and_accept_second_subclass(
    derived_bundle, fighter_cards,
) -> None:
    engine = Dnd2024AdvancementEngine(derived_bundle)
    missing_card = deepcopy(fighter_cards["five"])
    missing_card["features"].pop("subclass_ref", None)

    missing = engine.missing_choices(missing_card)
    sub_missing = next(row for row in missing if row["id"] == "subclass_ref")
    assert sub_missing["level"] == 3 and sub_missing["kind"] == "single"
    assert [opt["value"] for opt in sub_missing["options"]] == [CHAMPION_REF, SHADOW_REF]

    repaired = engine.repair_choices(missing_card, {"subclass_ref": SHADOW_REF})
    assert repaired["features"]["subclass_ref"] == SHADOW_REF
    assert repaired["build"]["level"] == 5
    level3_history = [
        row for row in repaired["progression"]["history"]
        if row.get("to_level") == 3 and row.get("choices", {}).get("subclass_ref")
    ]
    assert level3_history and level3_history[-1]["choices"]["subclass_ref"] == SHADOW_REF
    resolver = Dnd2024ClassFeatureResolver(derived_bundle)
    assert resolver.has_feature(repaired, "shadow_edge", owner="subclass:shadow_blade")

    with pytest.raises(ProgressionCatalogError, match="not an available subclass"):
        engine.repair_choices(missing_card, {"subclass_ref": THIEF_REF})


def test_resolver_ignores_foreign_subclass_ref_for_grants(derived_bundle) -> None:
    resolver = Dnd2024ClassFeatureResolver(derived_bundle)
    foreign = {
        "build": {"level": 6, "class_levels": [{"class_ref": "class:fighter", "level": 6}]},
        "features": {"subclass_ref": THIEF_REF},
    }
    owned_ids = {d.id for d in resolver.features_for(foreign)}
    assert "shadow_edge" not in owned_ids and "shadow_surge" not in owned_ids
    assert not any(d.owner.startswith("subclass:") for d in resolver.features_for(foreign))


def test_owner_grant_validation_checks_the_exact_subclass_table(derived_bundle) -> None:
    # "edge_clone" is genuinely granted at level 3 by one of fighter's subclasses
    # (shadow_blade), so a check that only asks "is it in any subclass table of this
    # class" would pass.  Its owner names a nonexistent subclass and must fail.
    entities = deepcopy(derived_bundle.entities)
    features = entities["class_feature_catalog"]["srd_class_features"]["classes"]["fighter"]["features"]
    features.append({
        "id": "edge_clone",
        "owner": "subclass:nonexistent_sub",
        "minimum_level": 3,
        "source_ref": "test:c5:edge-clone",
        "summary": "Wrong-owner clone.",
        "parameters": {"initiative_advantage": True},
    })
    features_by_level = _subclass_table(entities)["fighter"][1]["feature_ids_by_level"]
    features_by_level["3"] = [*features_by_level["3"], "edge_clone"]
    with pytest.raises(ClassFeatureError, match="edge_clone.owner is not a subclass of fighter"):
        Dnd2024ClassFeatureResolver(replace(derived_bundle, entities=entities))


def test_grant_integrity_reports_real_class_id_from_row(derived_bundle) -> None:
    entities = deepcopy(derived_bundle.entities)
    by_level = entities["subclass_catalog"]["srd_subclasses"]["subclasses"]["fighter"][1]["feature_ids_by_level"]
    by_level["3"] = [*by_level["3"], "ghost_shadow_grant"]
    with pytest.raises(ClassFeatureError, match="ghost_shadow_grant") as excinfo:
        Dnd2024ClassFeatureResolver(replace(derived_bundle, entities=entities))
    assert "class fighter" in str(excinfo.value)
