"""PR-5: the out-of-combat dock and the field engine ask one question.

Every row projected here must be a row the field validator accepts; hostile
enemies never appear in the target list, and a hostile submission keeps the
stable snake_case guidance code instead of falling back to INVALID_INTENT.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.field.scope import HOSTILE_ACTION_REQUIRES_COMBAT

import test_dnd2024_field_actions as field

POTION = field.POTION


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    loaded = runtime.load_bundle("en")
    loaded.entities["item"].setdefault(
        "potion_of_healing", deepcopy(field.POTION_DEFINITION),
    )
    return loaded


@pytest.fixture(scope="module")
def sheets(runtime: Dnd2024Runtime, bundle) -> dict[str, dict]:
    return {
        "paladin5": field.healing._paladin_sheet(bundle, 5),
        "cleric5": field.healing._cleric_sheet(bundle, 5),
        "bard7": field.windows._bard(runtime, 7),
    }


def _with_potion(sheet: dict) -> dict:
    prepared = deepcopy(sheet)
    prepared["inventory"] = [{
        "name": POTION, "item_ref": POTION, "type": "potion", "qty": 1,
    }]
    prepared["ruleset_character"]["inventory"] = list(prepared["inventory"])
    return prepared


def test_field_projection_lists_lay_on_hands_spells_and_items(bundle, sheets) -> None:
    engine, instance = field._setup(bundle, _with_potion(sheets["paladin5"]))

    actions = engine.available_intents(instance, "gm")
    types = {str(action["type"]) for action in actions}

    assert {"cast_spell", "class_capability", "activate_item"} <= types
    lay = next(
        action for action in actions
        if str(action.get("capability_id") or "") == "lay_on_hands"
    )
    assert lay["actor_id"] == "player:gm"
    assert lay["targets"]
    assert all(
        not str(target["actor_id"]).startswith("enemy:")
        for target in lay["targets"]
    )
    potion = next(
        action for action in actions if str(action["type"]) == "activate_item"
    )
    assert any(row["item_ref"] == POTION for row in potion["items"])


def test_projected_adjudication_spell_is_submittable(bundle, sheets) -> None:
    sheet = deepcopy(sheets["cleric5"])
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    if "spell:detect_magic" not in block["prepared_spell_refs"]:
        block["prepared_spell_refs"].append("spell:detect_magic")
    engine, instance = field._setup(bundle, sheet)

    actions = engine.available_intents(instance, "gm")
    spells = next(action["spells"] for action in actions if action["type"] == "cast_spell")
    row = next(row for row in spells if row["spell_ref"] == "spell:detect_magic")

    assert row["mode"] == "adjudication"
    assert row["adjudication"] is True
    assert row["target_kind"] == "self" and row["required_targets"] is False
    assert row["description"]
    assert 1 in row["available_slot_levels"]
    intent = field._intent(
        instance, "cast_spell", spell_ref="spell:detect_magic", slot_level=1,
        target_ids=[],
    )
    assert engine.validate_intent(instance, intent)["ok"] is True


def test_enemy_targets_are_absent_and_hostile_submission_guidance_is_stable(
    bundle, sheets,
) -> None:
    engine, instance = field._setup(bundle, sheets["cleric5"])

    actions = engine.available_intents(instance, "gm")
    for action in actions:
        for target in action.get("targets") or []:
            assert not str(target["actor_id"]).startswith("enemy:")

    hostile = field._intent(
        instance, "cast_spell", spell_ref="spell:cure_wounds", slot_level=1,
        target_id="enemy:goblin",
    )
    rejected = engine.validate_intent(instance, hostile)
    assert rejected["ok"] is False
    assert rejected["code"] == HOSTILE_ACTION_REQUIRES_COMBAT


def test_runtime_non_combat_listing_includes_field_actions(bundle, sheets) -> None:
    runtime = Dnd2024Runtime()
    _, instance = field._setup(bundle, sheets["paladin5"])

    actions = runtime.available_intents(instance, "gm")

    assert any(
        action["type"] == "class_capability"
        and action.get("capability_id") == "lay_on_hands"
        for action in actions
    )
