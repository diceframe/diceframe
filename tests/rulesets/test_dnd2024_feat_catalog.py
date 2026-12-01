"""FD3: one feat pool, enumerated by kind.

The old shape had seven feats as `feat` entities and thirteen rows inside one
`advancement_feat_catalog`.  "The pool" did not exist: every consumer read both
kinds and knew the catalog's entity id, so a new catalog needed a code change to
be seen.  These tests pin the replacement: one kind, one enumeration, closed
category vocabulary.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.features.catalog import (
    FeatCatalogError,
    advancement_feat_entities,
    feat_entities,
    feats_by_category,
)
from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
from src.rulesets.dnd2024.progression.catalog import ProgressionCatalogError
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_fighting_style import bundle_with

ORIGIN = {
    "alert", "lucky", "skilled", "savage_attacker",
    "magic_initiate_cleric", "magic_initiate_druid", "magic_initiate_wizard",
}
ADVANCEMENT = {
    "ability_score_improvement", "grappler", "archery", "defense",
    "great_weapon_fighting", "two_weapon_fighting",
    "boon_of_combat_prowess", "boon_of_dimensional_travel", "boon_of_fate",
    "boon_of_irresistible_offense", "boon_of_spell_recall",
    "boon_of_the_night_spirit", "boon_of_truesight",
    "dual_wielder",
}
# SRD 的七条恩惠与属性提升目前没有效果；四个战斗风格有读者。
# Grappler 已离开这一组：三条增益都有引擎行为（Punch and Grab / Attack
# Advantage / Fast Wrestler）。
GUIDED = (
    {"ability_score_improvement", "dual_wielder"}
    | {feat for feat in ADVANCEMENT if feat.startswith("boon_of_")}
    # 七个起源专长里 Skilled（选择）与 Savage Attacker（重掷额度）已有读者，其余仍是声明。
    | {
        "alert", "lucky",
        "magic_initiate_cleric", "magic_initiate_druid", "magic_initiate_wizard",
    }
)


def _bundle():
    return Dnd2024Runtime().load_bundle("en")


def _fake(**overrides) -> dict:
    entity = {
        "schema_version": 1,
        "kind": "feat",
        "id": "test_general_feat",
        "automation_level": "guided",
        "category": "general",
        "source_ref": "test:feat-catalog",
    }
    entity.update(overrides)
    return entity


def test_the_pool_holds_every_feat_under_one_kind() -> None:
    entities = feat_entities(_bundle())

    assert set(entities) == ORIGIN | ADVANCEMENT
    assert len(entities) == 21


def test_the_advancement_pool_is_everything_but_origin() -> None:
    assert set(advancement_feat_entities(_bundle())) == ADVANCEMENT


def test_a_new_general_feat_joins_without_a_code_change() -> None:
    bundle = _bundle()
    pool = feats_by_category(
        bundle_with(bundle, feat_list=[*bundle.list("feat"), _fake()]),
        "general",
    )

    assert "test_general_feat" in [entity["id"] for entity in pool]


def test_an_unknown_category_fails_closed() -> None:
    bundle = _bundle()

    with pytest.raises(FeatCatalogError, match="unknown category"):
        feat_entities(
            bundle_with(
                bundle, feat_list=[*bundle.list("feat"), _fake(category="origins")],
            )
        )


def test_guided_matches_the_declarations_that_have_no_effect_yet() -> None:
    entities = feat_entities(_bundle())
    guided = {
        feat_id for feat_id, entity in entities.items()
        if entity.get("automation_level") == "guided"
    }

    assert guided == GUIDED
    # 四个风格有读者，所以它们是 deterministic；这是"完整度自评"的落点。
    assert {
        feat_id for feat_id, entity in entities.items()
        if entity.get("automation_level") == "deterministic"
    } == {
        "archery", "defense", "great_weapon_fighting", "two_weapon_fighting",
        # Skilled 的选择与 Savage Attacker 的重掷额度都有读者，同样是 deterministic。
        "skilled", "savage_attacker",
        # Grappler 的三条增益现在都有引擎行为（Punch and Grab / Attack
        # Advantage / Fast Wrestler），所以它离开了 guided。
        "grappler",
    }


def test_every_advancement_feat_has_a_locale_name_in_both_languages() -> None:
    for locale in ("en", "zh-CN"):
        entities = feat_entities(Dnd2024Runtime().load_bundle(locale))
        missing = [
            feat_id for feat_id in ADVANCEMENT
            if not str(entities[feat_id].get("name") or "").strip()
        ]
        assert not missing, f"{locale} has no name for {missing}"


def test_a_missing_locale_name_fails_closed() -> None:
    bundle = _bundle()
    nameless = [
        {key: value for key, value in entity.items() if key != "name"}
        for entity in bundle.list("feat")
    ]

    with pytest.raises(ProgressionCatalogError, match="no locale name"):
        Dnd2024AdvancementEngine(bundle_with(bundle, feat_list=nameless))
