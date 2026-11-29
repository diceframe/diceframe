"""P4: a spell-granting feat's slots come from its declaration, not a hand list.

The candidate lists live in the spell catalog (``class_refs``); the feat only
says which list, how many, and whether one can be swapped later.  These tests
pin the two things a hand-written list could never guarantee: the pool follows
the catalog, and a replacement keeps the entry's count.
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.spells.feat_spells import feat_spell_grants
from src.rulesets.dnd2024.progression.advancement import (
    Dnd2024AdvancementEngine,
    ProgressionCatalogError,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_origin_feat_spells import sage_monk_sheet

LOCALE = "en"
WIZARD = "feat:magic_initiate_wizard"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _character(runtime: Dnd2024Runtime) -> dict:
    sheet = sage_monk_sheet(runtime)
    return sheet["ruleset_character"] if "ruleset_character" in sheet else sheet


def _engine(runtime: Dnd2024Runtime) -> Dnd2024AdvancementEngine:
    return Dnd2024AdvancementEngine(runtime.load_bundle(LOCALE))


def test_a_level_up_swaps_one_granted_cantrip(runtime) -> None:
    character = _character(runtime)
    answers = character["build"]["feat_choice_answers"][WIZARD]
    before = list(answers["cantrips"])

    upgraded = _engine(runtime).apply_next_level(character, {
        "spell_grant_replacement": {
            "feat_ref": WIZARD, "drop": before[0], "add": "light",
        },
    })

    after = upgraded["build"]["feat_choice_answers"][WIZARD]["cantrips"]
    assert len(after) == len(before)
    assert "light" in after
    assert before[0] not in after
    # 派生条目与可施放列表必须跟着变，否则面板读到的还是旧戏法。
    entry = next(
        row for row in upgraded["spellcasting"]["magic_initiate"]
        if row["feat_ref"] == WIZARD
    )
    assert entry["cantrip_ids"] == after
    assert "spell:light" in {g["spell_ref"] for g in feat_spell_grants(upgraded)}


def test_a_replacement_from_another_list_is_refused(runtime) -> None:
    character = _character(runtime)
    before = list(character["build"]["feat_choice_answers"][WIZARD]["cantrips"])

    with pytest.raises(ProgressionCatalogError, match="is not a wizard spell of level 0"):
        _engine(runtime).apply_next_level(character, {
            "spell_grant_replacement": {
                "feat_ref": WIZARD, "drop": before[0], "add": "guidance",
            },
        })


def test_a_level_1_spell_can_be_swapped_for_another_of_the_same_level(runtime) -> None:
    """SRD 5.2.1 "Spell Change" says *spells*, not just cantrips."""

    character = _character(runtime)
    assert character["build"]["feat_choice_answers"][WIZARD]["level_1_spell"] == ["shield"]

    upgraded = _engine(runtime).apply_next_level(character, {
        "spell_grant_replacement": {
            "feat_ref": WIZARD, "drop": "shield", "add": "magic_missile",
        },
    })

    answers = upgraded["build"]["feat_choice_answers"][WIZARD]
    assert answers["level_1_spell"] == ["magic_missile"]
    assert len(answers["cantrips"]) == 2


def test_a_feat_without_the_declaration_cannot_replace(runtime) -> None:
    """Only a feat that declares ``level_up`` may swap; this one does not."""

    character = _character(runtime)
    # 把声明改成"不可替换"的最小方式是拿一个没有该参数的专长当目标。
    with pytest.raises(ProgressionCatalogError, match="cannot replace its spells"):
        _engine(runtime).apply_next_level(character, {
            "spell_grant_replacement": {
                "feat_ref": "feat:alert", "drop": "fire_bolt", "add": "light",
            },
        })


def test_an_old_entry_without_the_count_keeps_its_free_cast(runtime) -> None:
    """Cards written before P4 have no ``free_cast`` on the entry."""

    from src.rulesets.dnd2024.spells.feat_spells import feat_spell_grants

    character = _character(runtime)
    entry = character["spellcasting"]["magic_initiate"][0]
    entry.pop("free_cast", None)

    grants = feat_spell_grants(character)
    level_one = next(
        row for row in grants if row["spell_ref"] == f"spell:{entry['level_1_spell_id']}"
    )
    assert level_one["free_cast_available"] is True


# --------------------------------------------------------------------------
# 声明与目录对不上时，建卡期就拒绝——静默失效正是这一片要消灭的
# --------------------------------------------------------------------------


def _builder(runtime: Dnd2024Runtime):
    from src.rulesets.dnd2024.character.builder import Dnd2024CharacterBuilder

    return Dnd2024CharacterBuilder(runtime.load_bundle(LOCALE))


def _definition(**parameters):
    from types import SimpleNamespace

    return SimpleNamespace(
        id="feat:test_spell_grant", parameters=parameters, legacy={},
    )


def test_slots_without_a_list_are_refused(runtime) -> None:
    with pytest.raises(ValueError, match="declares spell slots but no spell_list"):
        _builder(runtime)._spell_grant_specs(_definition(spell_grant_cantrips=2))


def test_an_unknown_list_is_refused(runtime) -> None:
    with pytest.raises(ValueError, match="the catalog does not have"):
        _builder(runtime)._spell_grant_specs(
            _definition(spell_list="artificer", spell_grant_cantrips=2),
        )


def test_listing_spells_and_naming_a_list_at_once_is_refused(runtime) -> None:
    definition = _definition(spell_list="wizard", spell_grant_cantrips=2)
    definition.legacy = {"choice_specs": [{"id": "cantrips", "count": 2}]}

    with pytest.raises(ValueError, match="must not name a spell_list and list spells"):
        _builder(runtime)._spell_grant_specs(definition)
