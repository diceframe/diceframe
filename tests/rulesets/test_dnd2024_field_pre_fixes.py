"""FIELD-PRE: 2024 ritual rule, day/permanent durations, dock projection.

Pins three out-of-combat rule gaps fixed ahead of the narrative-spell
workspace:

* a prepared spell with the Ritual tag can be cast as a Ritual by any caster
  (the 2024 rule); Ritual Adept only adds spellbook rituals that are not
  prepared;
* ``Concentration, up to 1 day`` is a real length (1440 minutes), so Find the
  Path is no longer silently dropped from the dock; ``Until dispelled`` is
  permanent (no deadline), not "no length";
* the field dock shows both routes for a prepared ritual: slot cast and the
  ritual (slot_level 0).
"""

from __future__ import annotations

from copy import deepcopy

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spellbook_items as spellbook
from src.rulesets.dnd2024.field.engine import RITUAL_SURCHARGE_SECONDS
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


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


def _prepared(sheet: dict, *refs: str) -> dict:
    prepared = deepcopy(sheet)
    block = prepared["ruleset_character"]["spellcasting"]["class"]
    prepared_refs = block.setdefault("prepared_spell_refs", [])
    for ref in refs:
        if ref not in prepared_refs:
            prepared_refs.append(ref)
    return prepared


def _unprepared(sheet: dict, *refs: str) -> dict:
    prepared = deepcopy(sheet)
    block = prepared["ruleset_character"]["spellcasting"]["class"]
    block["prepared_spell_refs"] = [
        ref for ref in block.get("prepared_spell_refs") or [] if ref not in refs
    ]
    return prepared


def _spell_row(actions, spell_ref: str) -> dict:
    rows = [
        row for action in actions
        if action.get("type") == "cast_spell"
        for row in action.get("spells") or []
    ]
    matches = [row for row in rows if row["spell_ref"] == spell_ref]
    assert len(matches) == 1, [row["spell_ref"] for row in rows]
    return matches[0]


def test_prepared_ritual_works_without_ritual_adept(bundle) -> None:
    sheet = _prepared(
        _unprepared(field.healing._cleric_sheet(bundle, 5), "spell:alarm"),
        "spell:alarm",
    )
    engine, instance = field._setup(bundle, sheet)
    canonical = field._canonical(instance)
    assert engine.features.has_feature(canonical, "ritual_adept") is False

    resolved = field._resolve(
        engine, instance,
        field._intent(
            instance, "cast_spell", spell_ref="spell:alarm",
            slot_level=0, ritual=True, target_ids=["player:gm"],
        ),
    )

    assert resolved["ok"] is True, resolved
    assert field._seconds(resolved) == 60 + RITUAL_SURCHARGE_SECONDS
    events = field._apply(engine, instance, resolved)
    cast = field._of_type(events, "dnd2024.spell.cast")
    assert cast and cast[0]["ritual"] is True and cast[0]["slot_level"] == 0
    assert field._of_type(events, "dnd2024.spell.slot_spent") == []


def test_unprepared_spell_without_spellbook_access_is_refused(bundle) -> None:
    sheet = _unprepared(field.healing._cleric_sheet(bundle, 5), "spell:alarm")
    engine, instance = field._setup(bundle, sheet)

    resolved = field._resolve(
        engine, instance,
        field._intent(
            instance, "cast_spell", spell_ref="spell:alarm",
            slot_level=0, ritual=True, target_ids=["player:gm"],
        ),
    )

    assert resolved["ok"] is False
    assert "ritual casting requires the spell prepared" in resolved["error"]


def test_ritual_requires_the_ritual_tag(bundle) -> None:
    sheet = _prepared(field.healing._cleric_sheet(bundle, 5), "spell:cure_wounds")
    engine, instance = field._setup(bundle, sheet)

    resolved = field._resolve(
        engine, instance,
        field._intent(
            instance, "cast_spell", spell_ref="spell:cure_wounds",
            slot_level=0, ritual=True, target_ids=["player:gm"],
        ),
    )

    assert resolved["ok"] is False
    assert "no Ritual tag" in resolved["error"]


def test_ritual_adept_keeps_book_rituals_ritual_only(
    bundle, runtime: Dnd2024Runtime,
) -> None:
    wizard = _unprepared(spellbook._wizard_sheet(runtime), "spell:detect_magic")
    engine, instance = field._setup(bundle, wizard)

    row = _spell_row(engine.available_intents(instance, "gm"), "spell:detect_magic")

    assert row["mode"] == "adjudication"
    assert row["available_slot_levels"] == [0]
    assert row["ritual"] is True and row["ritual_only"] is True


def test_prepared_ritual_offers_slot_and_ritual_routes(bundle) -> None:
    sheet = _prepared(field.healing._cleric_sheet(bundle, 5), "spell:alarm")
    engine, instance = field._setup(bundle, sheet)

    row = _spell_row(engine.available_intents(instance, "gm"), "spell:alarm")

    assert row["mode"] == "adjudication"
    assert row["ritual"] is True and row["ritual_only"] is False
    # The ritual route is the switch, not a free "level 0" slot option.
    assert 0 not in row["available_slot_levels"]
    assert any(level >= 1 for level in row["available_slot_levels"])


def test_find_the_path_is_offered_with_a_one_day_ceiling(
    bundle, runtime: Dnd2024Runtime,
) -> None:
    from src.rulesets.dnd2024.field.expiry import minutes_for_narrative

    wizard = _prepared(
        spellbook._wizard_sheet(runtime, level=11, prepared=True),
        "spell:find_the_path",
    )
    engine, instance = field._setup(bundle, wizard)

    assert minutes_for_narrative(engine.spells.get("spell:find_the_path")) == 1440
    rows = [
        row for action in engine.available_intents(instance, "gm")
        if action.get("type") == "cast_spell"
        for row in action.get("spells") or []
    ]
    row = next(row for row in rows if row["spell_ref"] == "spell:find_the_path")
    assert row["mode"] == "adjudication" and row["adjudication"] is True
    assert row["target_kind"] == "place" and row["required_targets"] is True
    assert row["concentration"] is True and not row.get("ritual")


def test_until_dispelled_spell_casts_without_a_deadline(
    bundle, runtime: Dnd2024Runtime,
) -> None:
    wizard = _prepared(
        spellbook._wizard_sheet(runtime, level=5, prepared=True),
        "spell:continual_flame",
    )
    engine, instance = field._setup(bundle, wizard)

    resolved = field._resolve(
        engine, instance,
        field._intent(
            instance, "cast_spell", spell_ref="spell:continual_flame",
            slot_level=2, target_ids=["player:gm"],
        ),
    )

    assert resolved["ok"] is True, resolved
    events = field._apply(engine, instance, resolved)
    assert not [event for event in events if "expires_at_minute" in event]
    assert field._of_type(events, "dnd2024.spell.adjudication.requested")
    assert field._of_type(events, "dnd2024.scene.fact_set")[0]["value"].get("expires_at_minute") is None


def test_material_flags_follow_the_material_text(bundle) -> None:
    from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog

    spells = Dnd2024SpellCatalog.from_bundle(bundle)
    identify = spells.get("spell:identify")
    assert identify["material_cost_specified"] is True
    # Upstream marks Identify's pearl as consumed; the 2024 text only requires
    # it to be at hand ("a pearl worth 100+ GP"), so the text is the authority.
    assert identify["material_consumed"] is False
    assert identify["material_text"] == "a pearl worth 100+ GP"
    flame = spells.get("spell:continual_flame")
    assert flame["material_consumed"] is True
    assert "consumes" in flame["material_text"]
