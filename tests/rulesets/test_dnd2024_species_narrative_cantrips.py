"""Species narrative cantrips: Dancing Lights, Druidcraft and Thaumaturgy.

They are granted by species choices (Drow, Wood Elf, Tiefling) and share the
existing open spell adjudication channel: a single ``gm_text`` reply, field
only, with the same target-kind and combat gates as the other narrative
cantrips.  No new engine path is involved.
"""

from __future__ import annotations

from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spell_adjudications as s1
import test_dnd2024_species_spells as species
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    adjudication_entry,
    spell_adjudication_ids,
    validate_adjudication_entities,
)

MANIFEST = {
    "dancing_lights": ("place", "Bonus Action", "Dim Light"),
    "druidcraft": ("other", "Weather Sensor", "Fire Play"),
    "thaumaturgy": ("other", "Booming Voice", "Intimidation"),
}

SPECIES_CASES = (
    (
        "elf",
        {"elven_lineage": "drow", "lineage_spellcasting_ability": "int"},
        "spell:dancing_lights",
        "place",
    ),
    (
        "elf",
        {"elven_lineage": "wood_elf", "lineage_spellcasting_ability": "wis"},
        "spell:druidcraft",
        "other",
    ),
    (
        "tiefling",
        {"fiendish_legacy": "infernal", "legacy_spellcasting_ability": "cha"},
        "spell:thaumaturgy",
        "other",
    ),
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime) -> Any:
    return runtime.load_bundle("en")


def test_manifest_overlay_and_hints(bundle: Any, runtime: Dnd2024Runtime) -> None:
    validate_adjudication_entities(bundle)
    assert set(MANIFEST) <= spell_adjudication_ids(bundle)
    zh = runtime.load_bundle("zh-CN")
    for spell_id, (kind, en_needle_1, en_needle_2) in MANIFEST.items():
        entry = adjudication_entry(bundle, spell_id)
        zh_entry = adjudication_entry(zh, spell_id)
        assert entry is not None and zh_entry is not None
        assert entry["automation_level"] == "guided"
        assert entry["targets"] == {"kind": kind, "required": True, "max": 1}
        assert entry["parts"] == [{"kind": "gm_text"}]
        assert en_needle_1 in entry["hint"] and en_needle_2 in entry["hint"]
        assert zh_entry["hint"].strip() and zh_entry["hint"] != entry["hint"]
    assert "微光" in adjudication_entry(zh, "dancing_lights")["hint"]
    assert "天气" in adjudication_entry(zh, "druidcraft")["hint"]
    assert "威吓" in adjudication_entry(zh, "thaumaturgy")["hint"]


def _available_rows(bundle: Any, sheet: dict[str, Any]) -> list[dict[str, Any]]:
    engine, instance = field._setup(bundle, sheet)
    actions = engine.available_intents(instance, "gm")
    spells = next(action["spells"] for action in actions if action["type"] == "cast_spell")
    return spells


@pytest.mark.parametrize(("species_id", "answers", "spell_ref", "kind"), SPECIES_CASES)
def test_species_granted_cantrip_opens_gm_text_request_and_resolves(
    bundle: Any, runtime: Dnd2024Runtime,
    species_id: str, answers: dict[str, str], spell_ref: str, kind: str,
) -> None:
    sheet = species._wizard_sheet(species_id, answers, 1)
    rows = {row["spell_ref"]: row for row in _available_rows(bundle, sheet)}
    row = rows[spell_ref]
    assert row["mode"] == "adjudication"
    assert row["adjudication"] is True
    assert row["needs_gm_reply"] is True
    assert row["target_kind"] == kind
    assert row["required_targets"] is True

    engine, instance = field._setup(bundle, sheet)
    missing = s1._cast(engine, instance, spell_ref)
    assert missing["ok"] is False
    assert missing["code"] == "adjudication_declarations_required"
    assert field._state(instance).get("adjudications") in (None, {})

    _resolved, events = s1._cast_ok(
        engine, instance, spell_ref,
        declarations=s1._declaration(kind, "the chosen target"),
    )
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["spell_ref"] == spell_ref
    declaration = requested["declarations"][0]
    assert declaration["kind"] == kind
    assert declaration["label"] == "the chosen target"
    record = s1._record(instance, requested["adjudication_id"])
    assert record["status"] == "pending"
    assert record["spell_ref"] == spell_ref

    concentration = field._of_type(events, "dnd2024.concentration.started")
    if spell_ref == "spell:dancing_lights":
        assert len(concentration) == 1
        assert concentration[0]["spell_ref"] == spell_ref
        assert isinstance(concentration[0]["expires_at_minute"], int)
    else:
        assert concentration == []

    answered = s1._answer(
        engine, instance, requested["adjudication_id"],
        text="The GM confirms the minor magical effect.",
    )
    assert answered["ok"] is True
    field._apply(engine, instance, answered)
    settled = s1._record(instance, requested["adjudication_id"])
    assert settled["status"] == "resolved"
    assert settled["text"] == "The GM confirms the minor magical effect."


def test_a_lineage_only_receives_its_own_granted_cantrip(bundle: Any) -> None:
    drow = species._wizard_sheet(
        "elf", {"elven_lineage": "drow", "lineage_spellcasting_ability": "int"}, 1,
    )
    refs = {row["spell_ref"] for row in _available_rows(bundle, drow)}
    assert "spell:dancing_lights" in refs
    assert "spell:druidcraft" not in refs
    assert "spell:thaumaturgy" not in refs
