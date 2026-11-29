"""P4: a spell-granting feat's slots come from its declaration, not a hand list.

The candidate lists live in the spell catalog (``class_refs``); the feat only
says which list, how many, and whether one can be swapped later.  These tests
pin the two things a hand-written list could never guarantee: the pool follows
the catalog, and a replacement keeps the entry's count.
"""

from __future__ import annotations

import pytest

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


def test_a_replacement_from_another_list_is_refused(runtime) -> None:
    character = _character(runtime)
    before = list(character["build"]["feat_choice_answers"][WIZARD]["cantrips"])

    with pytest.raises(ProgressionCatalogError, match="is not a wizard cantrip"):
        _engine(runtime).apply_next_level(character, {
            "spell_grant_replacement": {
                "feat_ref": WIZARD, "drop": before[0], "add": "guidance",
            },
        })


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
