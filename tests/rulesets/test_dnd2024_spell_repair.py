"""Spell counts a card owes are repaired through the same list rules as level-up."""

from __future__ import annotations

from contextlib import nullcontext
from copy import deepcopy
from types import SimpleNamespace

import pytest

from src.rulesets.dnd2024.progression.advancement import (
    Dnd2024AdvancementEngine,
    ProgressionCatalogError,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services.ruleset_advancement import (
    CardAdvancementDependencies,
    complete_card_choices,
    pending_card_choices,
)

LOCALE = "en"
SPELL_KEYS = ("cantrip_refs", "prepared_spell_refs", "spellbook_refs")


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _engine(runtime: Dnd2024Runtime) -> Dnd2024AdvancementEngine:
    return Dnd2024AdvancementEngine(runtime.load_bundle(LOCALE))


def _preset_character(runtime: Dnd2024Runtime, preset_id: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": LOCALE})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    draft = {**preset["draft"], "locale": LOCALE, "name": "Spell Repair Tester"}
    return runtime.finalize_character(None, draft)["ruleset_character"]


def _trim(character: dict, key: str, keep: int) -> dict:
    damaged = deepcopy(character)
    damaged["spellcasting"]["class"][key] = (
        damaged["spellcasting"]["class"][key][:keep]
    )
    return damaged


def _row(engine: Dnd2024AdvancementEngine, character: dict, count_id: str) -> dict:
    return next(
        row for row in engine.missing_choices(character) if row["id"] == count_id
    )


def _fill(row: dict) -> list[str]:
    """Keep the recorded spells and take the missing ones from the row's options."""

    deficit = int(row["expected"]) - len(row["selected_refs"])
    offered = [
        option["value"]
        for option in row["options"]
        if option["value"] not in row["selected_refs"]
    ]
    return [*row["selected_refs"], *offered[:deficit]]


def _card(character: dict) -> dict:
    return {
        "id": "card-1",
        "rule_id": "test_dnd2024",
        "language": LOCALE,
        "ruleset_revision": 0,
        "ruleset_character": character,
        "equipment": [],
    }


def _card_dependencies(
    cards: list[dict], runtime: Dnd2024Runtime,
) -> CardAdvancementDependencies:
    return CardAdvancementDependencies(
        read_cards=lambda: cards,
        write_cards=lambda updated: cards.__setitem__(slice(None), updated),
        load_rule_by_id=lambda rule_id, language="": SimpleNamespace(
            rule_id=rule_id,
        ),
        runtime_for_card=lambda card: runtime,
        lock=lambda: nullcontext(),
    )


def test_the_prepared_spell_row_offers_legal_options(runtime: Dnd2024Runtime) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "prepared_spell_refs", 1)

    row = _row(engine, damaged, "prepared_spell_count")

    assert row["kind"] == "spell_selection"
    assert row["enforced"] is True and row["required"] is True
    assert row["list_key"] == "prepared_spell_refs"
    assert row["level"] == 1
    assert row["actual"] == 1
    assert row["expected"] == 4
    assert row["selected_refs"] == wizard["spellcasting"]["class"][
        "prepared_spell_refs"
    ][:1]
    assert row["options"], "the row must carry what the repair form may choose"
    assert all(option["level"] >= 1 for option in row["options"])
    assert all(option["value"].startswith("spell:") for option in row["options"])
    assert all(option["name"] for option in row["options"])
    book = set(wizard["spellcasting"]["class"]["spellbook_refs"])
    assert {option["value"] for option in row["options"]} <= book
    assert "expects 4 prepared spells, 1 selected" in row["reason"]


def test_cantrip_rows_offer_cantrips_only(runtime: Dnd2024Runtime) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "cantrip_refs", 1)

    row = _row(engine, damaged, "cantrip_count")

    assert row["list_key"] == "cantrip_refs"
    assert row["actual"] == 1
    assert row["expected"] == 3
    assert all(option["level"] == 0 for option in row["options"])
    assert row["selected_refs"] == wizard["spellcasting"]["class"][
        "cantrip_refs"
    ][:1]


def test_repairing_prepared_spells_clears_the_row_and_keeps_recorded_ones(
    runtime: Dnd2024Runtime,
) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "prepared_spell_refs", 1)
    row = _row(engine, damaged, "prepared_spell_count")
    chosen = _fill(row)

    repaired = engine.repair_choices(
        damaged, {"spellcasting": {"prepared_spell_refs": chosen}},
    )

    assert [row["id"] for row in engine.missing_choices(repaired)] == []
    block = repaired["spellcasting"]["class"]
    assert block["prepared_spell_refs"] == chosen
    assert chosen[0] == row["selected_refs"][0]
    assert block["cantrip_refs"] == wizard["spellcasting"]["class"]["cantrip_refs"]
    assert block["spellbook_refs"] == wizard["spellcasting"]["class"]["spellbook_refs"]


def test_repairing_cantrips_fills_the_cantrip_list(runtime: Dnd2024Runtime) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "cantrip_refs", 1)
    chosen = _fill(_row(engine, damaged, "cantrip_count"))

    repaired = engine.repair_choices(
        damaged, {"spellcasting": {"cantrip_refs": chosen}},
    )

    assert [row["id"] for row in engine.missing_choices(repaired)] == []
    assert repaired["spellcasting"]["class"]["cantrip_refs"] == chosen


def test_prepared_casters_without_a_spellbook_repair_prepared_spells(
    runtime: Dnd2024Runtime,
) -> None:
    engine = _engine(runtime)
    cleric = _preset_character(runtime, "kindly_bulwark")
    damaged = _trim(cleric, "prepared_spell_refs", 1)
    row = _row(engine, damaged, "prepared_spell_count")
    assert row["list_key"] == "prepared_spell_refs"

    repaired = engine.repair_choices(
        damaged, {"spellcasting": {"prepared_spell_refs": _fill(row)}},
    )

    assert [item["id"] for item in engine.missing_choices(repaired)] == []
    assert len(repaired["spellcasting"]["class"]["prepared_spell_refs"]) == int(
        row["expected"]
    )


def test_spell_repair_refuses_to_drop_a_recorded_spell(
    runtime: Dnd2024Runtime,
) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "prepared_spell_refs", 1)
    row = _row(engine, damaged, "prepared_spell_count")
    choices = [
        option["value"]
        for option in row["options"]
        if option["value"] not in row["selected_refs"]
    ][: int(row["expected"])]

    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(
            damaged, {"spellcasting": {"prepared_spell_refs": choices}},
        )

    assert "prepared_spell_refs must keep the spells already recorded" in str(
        caught.value
    )


@pytest.mark.parametrize(
    ("pick", "message"),
    [
        ("spell:not_a_spell", "prepared_spell_refs contains unknown spell"),
        ("spell:cure_wounds", "is not on the class:wizard spell list"),
        ("spell:fireball", "is not eligible at spell level 1"),
    ],
)
def test_spell_repair_applies_the_list_rules(
    runtime: Dnd2024Runtime, pick: str, message: str,
) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "prepared_spell_refs", 1)
    row = _row(engine, damaged, "prepared_spell_count")
    chosen = _fill(row)
    chosen[-1] = pick

    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(
            damaged, {"spellcasting": {"prepared_spell_refs": chosen}},
        )

    assert message in str(caught.value)


def test_spell_repair_refuses_duplicates(runtime: Dnd2024Runtime) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "prepared_spell_refs", 1)
    row = _row(engine, damaged, "prepared_spell_count")
    chosen = _fill(row)
    chosen[-1] = chosen[0]

    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(
            damaged, {"spellcasting": {"prepared_spell_refs": chosen}},
        )

    assert "prepared_spell_refs must not contain duplicate spells" in str(caught.value)


def test_prepared_spells_must_live_in_the_spellbook(runtime: Dnd2024Runtime) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "prepared_spell_refs", 1)
    row = _row(engine, damaged, "prepared_spell_count")
    book = set(wizard["spellcasting"]["class"]["spellbook_refs"])
    outsiders = [
        option["value"] for option in row["options"]
        if option["value"] not in book
    ]
    outsider = outsiders[0] if outsiders else "spell:burning_hands"
    assert outsider not in book and outsider not in row["selected_refs"]
    chosen = _fill(row)
    chosen[-1] = outsider

    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(
            damaged, {"spellcasting": {"prepared_spell_refs": chosen}},
        )

    assert "prepared_spell_refs must be in spellbook_refs" in str(caught.value)


def test_repairing_the_spellbook_keeps_prepared_spells_in_the_book(
    runtime: Dnd2024Runtime,
) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "spellbook_refs", 2)
    row = _row(engine, damaged, "spellbook_minimum")
    assert row["list_key"] == "spellbook_refs"
    assert row["actual"] == 2
    chosen = _fill(row)

    repaired = engine.repair_choices(
        damaged, {"spellcasting": {"spellbook_refs": chosen}},
    )

    assert [item["id"] for item in engine.missing_choices(repaired)] == []
    block = repaired["spellcasting"]["class"]
    prepared = set(block["prepared_spell_refs"])
    assert prepared.issubset(set(block["spellbook_refs"]))
    assert len(block["spellbook_refs"]) >= int(row["expected"])


def test_spell_repair_refuses_rows_the_character_does_not_owe(
    runtime: Dnd2024Runtime,
) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    prepared = wizard["spellcasting"]["class"]["prepared_spell_refs"]

    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(
            wizard, {"spellcasting": {"prepared_spell_refs": prepared}},
        )
    assert "prepared_spell_refs is not missing from this character" in str(caught.value)

    damaged = _trim(wizard, "prepared_spell_refs", 1)
    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(damaged, {"spellcasting": {"bogus": []}})
    assert "unknown spellcasting repair keys: bogus" in str(caught.value)

    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(damaged, {"spellcasting": "nope"})
    assert "spellcasting repairs must be an object" in str(caught.value)

    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(
            damaged, {"spellcasting": {"prepared_spell_refs": "nope"}},
        )
    assert "prepared_spell_refs must be an array of spell refs" in str(caught.value)

    with pytest.raises(ProgressionCatalogError) as caught:
        engine.repair_choices(damaged, {"spellcasting": {}})
    assert "no outstanding choice was filled" in str(caught.value)


def test_a_level_one_spell_repair_round_trips(runtime: Dnd2024Runtime) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "prepared_spell_refs", 1)
    chosen = _fill(_row(engine, damaged, "prepared_spell_count"))

    repaired = engine.repair_choices(
        damaged, {"spellcasting": {"prepared_spell_refs": chosen}},
    )
    normalized = runtime.normalize_character_submission(
        None, {"ruleset_character": repaired}, LOCALE,
    )["ruleset_character"]

    assert normalized["spellcasting"]["class"]["prepared_spell_refs"] == chosen
    assert repaired["build"]["class_spell_choices"]["prepared_spell_refs"] == chosen


def test_the_card_endpoint_lists_and_completes_spell_rows(
    runtime: Dnd2024Runtime,
) -> None:
    engine = _engine(runtime)
    wizard = _preset_character(runtime, "curious_arcanist")
    damaged = _trim(wizard, "prepared_spell_refs", 1)
    cards = [_card(damaged)]
    dependencies = _card_dependencies(cards, runtime)

    pending = pending_card_choices(dependencies, "card-1")

    assert [row["id"] for row in pending["missing"]] == ["prepared_spell_count"]
    chosen = _fill(pending["missing"][0])

    result = complete_card_choices(dependencies, "card-1", {
        "repairs": {"spellcasting": {"prepared_spell_refs": chosen}},
        "expected_revision": 0,
        "operation_id": "repair-spells-1",
    })

    assert result["ok"] is True, result
    assert result["revision"] == 1
    assert result["character"]["ruleset_character"]["spellcasting"]["class"][
        "prepared_spell_refs"
    ] == chosen
    assert pending_card_choices(dependencies, "card-1")["missing"] == []
