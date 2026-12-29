"""OPEN-S2: SRD-only second batch of spell adjudication declarations."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spell_adjudications as s1
import test_dnd2024_spellbook_items as spellbook
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT
from src.rulesets.dnd2024.spells.adjudications import (
    adjudication_entry,
    spell_adjudication_ids,
)

S2_REFS = (
    "spell:commune", "spell:commune_with_nature", "spell:contact_other_plane",
    "spell:legend_lore", "spell:speak_with_animals", "spell:speak_with_plants",
    "spell:detect_thoughts", "spell:scrying", "spell:clairvoyance",
    "spell:arcane_eye", "spell:locate_object", "spell:locate_creature",
    "spell:locate_animals_or_plants", "spell:find_the_path", "spell:find_traps",
    "spell:dream", "spell:minor_illusion", "spell:disguise_self",
    "spell:arcanist_s_magic_aura", "spell:arcane_lock", "spell:tiny_hut",
)
S2_IDS = frozenset(ref.removeprefix("spell:") for ref in S2_REFS)

# id -> (target kind, parts kinds)
MANIFEST: dict[str, tuple[str, tuple[str, ...]]] = {
    "commune": ("self", ("gm_text",)),
    "commune_with_nature": ("self", ("gm_text",)),
    "contact_other_plane": ("self", ("gm_text",)),
    "legend_lore": ("other", ("gm_text",)),
    "speak_with_animals": ("self", ("gm_text",)),
    "speak_with_plants": ("self", ("gm_text",)),
    "detect_thoughts": ("creature", ("gm_text",)),
    "scrying": ("other", ("gm_text",)),
    "clairvoyance": ("place", ("gm_text",)),
    "arcane_eye": ("place", ("gm_text",)),
    "locate_object": ("object", ("gm_text",)),
    "locate_creature": ("creature", ("gm_text",)),
    "locate_animals_or_plants": ("other", ("gm_text",)),
    "find_the_path": ("place", ("gm_text",)),
    "find_traps": ("self", ("gm_text",)),
    "dream": ("creature", ("gm_text",)),
    "minor_illusion": ("place", ("gm_text",)),
    "disguise_self": ("self", ("auto_fact", "gm_text")),
    "arcanist_s_magic_aura": ("other", ("auto_fact", "gm_text")),
    "arcane_lock": ("object", ("auto_fact", "gm_text")),
    "tiny_hut": ("self", ("auto_fact", "gm_text")),
}


@pytest.fixture(scope="module")
def runtime() -> Any:
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime

    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Any) -> Any:
    return runtime.load_bundle("en")


@pytest.fixture(scope="module")
def sheet(runtime: Any) -> dict[str, Any]:
    row = deepcopy(spellbook._wizard_sheet(runtime, level=13, prepared=True))
    block = row["ruleset_character"]["spellcasting"]["class"]
    for ref in S2_REFS:
        if ref not in (block.get("prepared_spell_refs") or []):
            block.setdefault("prepared_spell_refs", []).append(ref)
        if ref not in (block.get("spellbook_refs") or []):
            block.setdefault("spellbook_refs", []).append(ref)
    return row


def _entry(engine: Any, spell_ref: str) -> dict[str, Any] | None:
    return adjudication_entry(engine.bundle, spell_ref)


def test_s2_manifest_matches_bundled_entries_and_excludes_non_srd(bundle) -> None:
    ids = spell_adjudication_ids(bundle)
    assert S2_IDS <= ids
    catalog = bundle.get("spell_catalog", "srd_spells")["spells"]
    sources = {str(row["id"]): str(row.get("source_ref") or "") for row in catalog}
    for spell_id, (kind, parts) in MANIFEST.items():
        entry = bundle.get("spell_adjudication", spell_id)
        assert entry["targets"]["kind"] == kind
        assert entry["targets"]["required"] is (kind != "self")
        assert [part["kind"] for part in entry["parts"]] == list(parts)
        assert entry["source_ref"] == sources[spell_id]
    for excluded in (
        "beast_sense", "feign_death", "telepathy", "friends",
        "tasha_s_bubbling_cauldron",
    ):
        assert excluded not in ids


def test_s2_auto_facts_land_on_their_slots(bundle) -> None:
    expected = {
        "disguise_self": ("caster.long_effect", "caster"),
        "arcanist_s_magic_aura": ("scene.object_effects", "declared"),
        "arcane_lock": ("scene.object_effects", "declared"),
        "tiny_hut": ("scene.area_effects", "scene"),
    }
    for spell_id in MANIFEST:
        entry = bundle.get("spell_adjudication", spell_id)
        auto = [part for part in entry["parts"] if part["kind"] == "auto_fact"]
        if spell_id not in expected:
            assert auto == []
            continue
        assert len(auto) == 1
        part = auto[0]
        assert (part["slot"], part["target"]) == expected[spell_id]
    disguise = [
        part for part in bundle.get("spell_adjudication", "disguise_self")["parts"]
        if part["kind"] == "auto_fact"
    ][0]
    assert disguise["value"] == {"detail": {}, "duration_from": "catalog"}
    aura = [
        part for part in bundle.get("spell_adjudication", "arcanist_s_magic_aura")["parts"]
        if part["kind"] == "auto_fact"
    ][0]
    assert aura["value"]["effect"] == "magic_aura"
    assert aura["value"]["visibility"] == "gm"
    assert aura["value"]["duration_from"] == "catalog"
    lock = [
        part for part in bundle.get("spell_adjudication", "arcane_lock")["parts"]
        if part["kind"] == "auto_fact"
    ][0]
    assert lock["value"] == {"effect": "arcane_lock", "duration_from": "catalog"}
    hut = [
        part for part in bundle.get("spell_adjudication", "tiny_hut")["parts"]
        if part["kind"] == "auto_fact"
    ][0]
    assert hut["value"] == {"effect": "tiny_hut", "radius_ft": 10, "duration_from": "catalog"}


def test_self_only_spell_casts_without_declaration_and_opens_request(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    resolved, events = s1._cast_ok(engine, instance, "spell:commune")
    assert resolved["time_cost_seconds"] == 60
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["spell_ref"] == "spell:commune"
    assert requested["declarations"] == []
    assert requested["adjudication_id"] == cast["adjudication_id"]
    record = s1._record(instance, cast["adjudication_id"])
    assert record["status"] == "pending" and record["slot_level"] == 5
    assert record["material_check"] in {"ok", "needs_gm"}


def test_required_declaration_and_focus_deadline(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    missing = s1._cast(engine, instance, "spell:detect_thoughts")
    assert missing["ok"] is False
    assert missing["code"] == "adjudication_declarations_required"
    assert field._state(instance).get("adjudications") is None

    resolved, events = s1._cast_ok(
        engine, instance, "spell:detect_thoughts",
        declarations=s1._declaration("creature", "the innkeeper"),
    )
    assert resolved["time_cost_seconds"] == 6
    started = field._of_type(events, "dnd2024.concentration.started")[0]
    assert isinstance(started["expires_at_minute"], int)
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["declarations"][0]["kind"] == "creature"
    assert requested["declarations"][0]["label"] == "the innkeeper"


def test_scrying_and_find_the_path_use_catalog_durations(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    resolved, events = s1._cast_ok(
        engine, instance, "spell:scrying",
        declarations=s1._declaration("other", "the old tower"),
    )
    assert resolved["time_cost_seconds"] == 600
    started = field._of_type(events, "dnd2024.concentration.started")[0]
    assert started["expires_at_minute"] == before + 10 + 10

    engine2, instance2 = field._setup(bundle, sheet)
    before2 = field._clock(instance2)
    resolved2, events2 = s1._cast_ok(
        engine2, instance2, "spell:find_the_path",
        declarations=s1._declaration("place", "the sunken temple"),
    )
    assert resolved2["time_cost_seconds"] == 60
    started2 = field._of_type(events2, "dnd2024.concentration.started")[0]
    assert started2["expires_at_minute"] == before2 + 1 + 1440


def test_disguise_self_applies_long_effect_and_asks_gm(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    resolved, events = s1._cast_ok(engine, instance, "spell:disguise_self")
    long_effect = field._of_type(events, "dnd2024.long_effect.applied")[0]
    effect = long_effect["effect"]
    assert effect["source"]["ref"] == "spell:disguise_self"
    assert effect["detail"] == {} and effect["kind"] == "spell"
    assert isinstance(effect["expires_at"], int)
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["auto_facts"][0]["slot"] == "caster.long_effect"
    assert requested["material_check"] == "ok"


def test_arcane_lock_material_advisory_and_object_fact(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    missing = s1._cast(engine, instance, "spell:arcane_lock")
    assert missing["ok"] is False
    assert missing["code"] == "adjudication_declarations_required"

    resolved, events = s1._cast_ok(
        engine, instance, "spell:arcane_lock",
        declarations=s1._declaration("object", "the cellar door"),
    )
    assert field._of_type(events, "dnd2024.long_effect.applied") == []
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "object_effects"
    assert fact["fact_id"].startswith("arcane_lock.sa_")
    value = fact["value"]
    assert value["label"] == "the cellar door"
    assert value["effect"] == "arcane_lock"
    assert value["ref"] == "spell:arcane_lock"
    assert "expires_at_minute" not in value
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["material_check"] == "needs_gm"
    assert requested["declarations"][0]["label"] == "the cellar door"
    assert requested["auto_facts"][0]["slot"] == "scene.object_effects"


def test_minor_illusion_is_a_slotless_declared_cantrip(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    resolved, events = s1._cast_ok(
        engine, instance, "spell:minor_illusion",
        declarations=s1._declaration("place", "a chair by the fire"),
    )
    assert resolved["time_cost_seconds"] == 6
    assert field._of_type(events, "dnd2024.spell.slot_spent") == []
    assert field._of_type(events, "dnd2024.spell.cast")[0]["slot_level"] == 0


def test_newly_declared_spells_are_reachable_from_field_rows(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    actions = engine.available_intents(instance, "gm")
    rows = {
        row["spell_ref"]: row
        for action in actions if action.get("type") == "cast_spell"
        for row in action.get("spells") or []
    }
    for ref in S2_REFS:
        assert rows[ref]["mode"] == "adjudication"
        assert rows[ref]["adjudication"] is True
        assert rows[ref]["target_kind"] == _entry(engine, ref)["targets"]["kind"]
        assert rows[ref]["description"] and rows[ref]["casting_time"]
