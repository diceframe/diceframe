"""FD6b: one acquisition entry, and the rules each source is allowed to grant by.

FD2b made "where did this feat come from" a derived view and put the duplicate
rule in `acquire`.  What was still missing is "may *this* source grant *this*
feat": count, category and allowed list were checked in three modules, each
with its own copy.  `FeatGrantRule` is that answer in one shape, and the repair
path calls it before writing a history entry.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.features.feat_models import load_feat_definitions
from src.rulesets.dnd2024.features.feat_provenance import (
    FeatAcquisitionError,
    FeatGrantRule,
    FeatProvenance,
    acquire,
    feat_provenance,
    owned_feat_refs,
    rule_from_advancement,
    rule_from_feature,
    rule_from_species,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

LOCALE = "en"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle(LOCALE)


def _sheet(**parts) -> dict:
    return {
        "identity": {"species_ref": "", "background_ref": ""},
        "build": {"class_levels": [{"class_ref": "class:fighter", "level": 1}]},
        "features": {},
        "progression": {},
        **parts,
    }


def test_a_general_slot_refuses_a_fighting_style_feat(bundle) -> None:
    definitions = load_feat_definitions(bundle)

    with pytest.raises(FeatAcquisitionError, match="only grants general"):
        acquire(
            (),
            "feat:archery",
            FeatProvenance("feat:archery", "advancement", "level:4", 4),
            repeatable=False,
            rule=rule_from_advancement("general"),
            definitions=definitions,
        )


def test_a_source_list_refuses_a_feat_outside_it(bundle) -> None:
    definitions = load_feat_definitions(bundle)

    with pytest.raises(FeatAcquisitionError, match="allowed list"):
        acquire(
            (),
            "feat:lucky",
            FeatProvenance("feat:lucky", "species", "species:human"),
            repeatable=True,
            rule=FeatGrantRule(count=1, allowed_refs=("feat:alert",)),
            definitions=definitions,
        )


def test_one_source_cannot_grant_more_than_its_count() -> None:
    existing = (FeatProvenance("feat:alert", "background", "background:soldier"),)

    with pytest.raises(FeatAcquisitionError, match="may grant 1 feat"):
        acquire(
            existing,
            "feat:lucky",
            FeatProvenance("feat:lucky", "background", "background:soldier"),
            repeatable=True,
            rule=FeatGrantRule(count=1),
        )


def test_a_feature_rule_reads_the_slots_own_declaration(bundle) -> None:
    """The feature adapter translates `choice`; it does not invent a second list."""

    definitions = load_feat_definitions(bundle)
    # 风格槽的 category 就是 fighting_style，没有额外白名单。
    rule = rule_from_advancement("fighting_style")
    assert rule.category == "fighting_style"
    assert rule.count == 1
    # `feat:archery` 是该类别的成员，所以同一个来源可以给。
    assert acquire(
        (),
        "feat:archery",
        FeatProvenance("feat:archery", "class_feature", "class:fighter", 1),
        repeatable=False,
        rule=rule,
        definitions=definitions,
    )[-1].ref == "feat:archery"

    class _Choice:
        count = 1
        category = "fighting_style"
        enabled_options = ("feat:archery",)
        allows_plain_increase = False

    class _Definition:
        choice = _Choice()

    adapter = rule_from_feature(_Definition())
    assert adapter == FeatGrantRule(
        count=1, category="fighting_style", allowed_refs=("feat:archery",),
    )


def test_the_index_is_derived_so_an_empty_list_still_gets_the_feat(bundle) -> None:
    """`feat_refs` is not maintained by the writer: derivation fills it.

    This is why the repair path no longer appends: an append would either
    duplicate the derivation or be overwritten by it on the next read.
    """

    sheet = _sheet(
        progression={"history": [{"to_level": 4, "diff": {"advancement_feat_ref": "feat:grappler"}}]},
        features={"feat_refs": []},
    )

    assert owned_feat_refs(feat_provenance(bundle, sheet)) == ["feat:grappler"]


def test_a_repair_refreshes_the_persisted_index(runtime) -> None:
    """The repair path must leave ``feat_refs`` equal to what it just granted.

    Deleting the append without a refresh was the slice's first version: the
    history entry said "grappler", the stored index did not, and the next grant
    of grappler looked new.  This walks the real repair entry point.
    """

    from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine

    from test_dnd2024_choice_repair import _fighter, _history

    engine = Dnd2024AdvancementEngine(runtime.load_bundle(LOCALE))
    character = _fighter(runtime)
    character["build"]["level"] = 4
    character["build"]["class_levels"] = [{"class_ref": "class:fighter", "level": 4}]
    character["progression"] = {
        "mode": "single_class", "class_ref": "class:fighter", "level": 4,
        "history": _history(3) + [{
            "from_level": 3, "to_level": 4, "choices": {}, "diff": {},
            "source_ref": "test:fixture",
        }],
    }

    repaired = engine.repair_choices(character, {"advancements": [{
        "level": 4,
        "feat_ref": "feat:grappler",
        "ability_score_increases": {"str": 1},
    }]})

    assert "feat:grappler" in repaired["features"]["feat_refs"]
    # 索引与来源视图一致，不再靠手工 append 维持。
    assert repaired["features"]["feat_refs"] == owned_feat_refs(
        feat_provenance(bundle_of(runtime), repaired),
    )


def bundle_of(runtime: Dnd2024Runtime):
    return runtime.load_bundle(LOCALE)


# --------------------------------------------------------------------------
# FD6c: the species declares a category instead of copying the list
# --------------------------------------------------------------------------


def test_a_species_category_accepts_an_origin_feat_and_refuses_another(
    runtime,
) -> None:
    from test_dnd2024_fighting_style import fighter_draft

    draft = fighter_draft(runtime, fighting_style=None)
    draft["species_feat_refs"] = ["feat:alert"]
    runtime.finalize_character(None, draft)

    stray = {**draft, "species_feat_refs": ["feat:archery"]}
    with pytest.raises(ValueError, match="species feat choice is not allowed"):
        runtime.finalize_character(None, stray)


def test_a_new_origin_feat_joins_the_species_pool_without_a_code_change(
    runtime, bundle,
) -> None:
    """The category is the list: a new origin feat is selectable immediately."""

    from test_dnd2024_fighting_style import bundle_with

    fake = {
        "schema_version": 1,
        "kind": "feat",
        "id": "test_origin_feat",
        "automation_level": "guided",
        "category": "origin",
        "source_ref": "test:feat-acquisition",
    }
    patched = bundle_with(bundle, feat_list=[*bundle.list("feat"), fake])
    definitions = load_feat_definitions(patched)
    human = bundle.get("species", "human")

    chosen = acquire(
        (),
        "feat:test_origin_feat",
        FeatProvenance("feat:test_origin_feat", "species", "species:human"),
        repeatable=False,
        rule=rule_from_species(human),
        definitions=definitions,
    )

    assert chosen[-1].ref == "feat:test_origin_feat"


def test_a_species_choice_may_not_declare_a_list_and_a_category() -> None:
    from src.rulesets.dnd2024.features.feat_provenance import rule_from_species

    with pytest.raises(FeatAcquisitionError, match="not both"):
        rule_from_species({
            "feat_choice": {"count": 1, "allowed_refs": ["feat:alert"], "category": "origin"},
        })


def test_level_up_no_longer_writes_the_dead_ownership_record(runtime) -> None:
    """`class_feature_grants` had no reader; the writer is gone too."""

    from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine

    from test_dnd2024_choice_repair import _advance_to, _fighter

    engine = Dnd2024AdvancementEngine(runtime.load_bundle(LOCALE))
    character = _advance_to(engine, _fighter(runtime), 4)

    assert "class_feature_grants" not in character["features"]


def test_a_species_choice_without_a_list_or_a_category_is_refused() -> None:
    """Both empty would mean "any feat", which no species intends."""

    from src.rulesets.dnd2024.features.feat_provenance import rule_from_species

    with pytest.raises(FeatAcquisitionError, match="must name allowed_refs or category"):
        rule_from_species({"feat_choice": {"count": 1}})
