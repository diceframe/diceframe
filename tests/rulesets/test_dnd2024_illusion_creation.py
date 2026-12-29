"""OPEN-S4 (E1): illusion / creation spell adjudications."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spell_adjudications as s1
import test_dnd2024_spellbook_items as spellbook
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

SPELL_REFS = (
    "spell:silent_image", "spell:major_image", "spell:programmed_illusion",
    "spell:project_image", "spell:mislead", "spell:seeming",
    "spell:magic_mouth", "spell:illusory_script", "spell:creation",
    "spell:fabricate", "spell:mirage_arcane", "spell:hallucinatory_terrain",
)

#: id -> (targets.kind, targets.max, slot or None, effect or None, radius or None)
ENTRY_TABLE: dict[str, tuple[str, int, str | None, str | None, int | None]] = {
    "silent_image": ("place", 1, "scene.area_effects", "silent_image", 10),
    "major_image": ("place", 1, "scene.area_effects", "major_image", 10),
    "programmed_illusion": (
        "place", 1, "scene.area_effects", "programmed_illusion", 15,
    ),
    "project_image": ("self", 1, "caster.long_effect", None, None),
    "mislead": ("self", 1, "caster.long_effect", None, None),
    "seeming": ("creature", 8, "caster.long_effect", None, None),
    "magic_mouth": ("object", 1, "scene.object_effects", "magic_mouth", None),
    "illusory_script": (
        "object", 1, "scene.object_effects", "illusory_script", None,
    ),
    "creation": ("place", 1, "scene.object_effects", "creation", None),
    "fabricate": ("object", 1, None, None, None),
    "mirage_arcane": ("place", 1, "caster.long_effect", None, None),
    "hallucinatory_terrain": (
        "place", 1, "scene.area_effects", "hallucinatory_terrain", 75,
    ),
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


@pytest.fixture(scope="module")
def sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    row = deepcopy(spellbook._wizard_sheet(runtime, level=13, prepared=True))
    block = row["ruleset_character"]["spellcasting"]["class"]
    for ref in (*SPELL_REFS, "spell:detect_magic", "spell:pass_without_trace"):
        for key in ("prepared_spell_refs", "spellbook_refs"):
            if ref not in (block.get(key) or []):
                block.setdefault(key, []).append(ref)
    return row


def _facts(instance: Any) -> dict[str, Any]:
    return field._state(instance).get("scenes", {}).get("current", {}).get("facts", {})


def _long_effects(instance: Any) -> dict[str, Any]:
    return dict(field._canonical(instance).get("long_effects") or {})


# ---------------------------------------------------------------------------
# data contract
# ---------------------------------------------------------------------------


def test_all_twelve_entries_have_expected_shapes(bundle) -> None:
    for spell_id, (kind, maximum, slot, effect, radius) in ENTRY_TABLE.items():
        entry = bundle.get("spell_adjudication", spell_id)
        assert entry is not None, spell_id
        assert entry["spell"] == spell_id
        assert entry["targets"]["kind"] == kind, spell_id
        assert entry["targets"]["max"] == maximum, spell_id
        assert entry["targets"]["required"] is (kind != "self"), spell_id
        assert 1 <= len(entry["hint"]) <= 400, spell_id
        parts = entry["parts"]
        assert parts[-1] == {"kind": "gm_text"}, spell_id
        if slot is None:
            assert parts == [{"kind": "gm_text"}], spell_id
            continue
        assert len(parts) == 2, spell_id
        auto = parts[0]
        assert auto["kind"] == "auto_fact" and auto["id"] == spell_id
        assert auto["slot"] == slot, spell_id
        assert auto["target"] == ("caster" if slot == "caster.long_effect" else "declared")
        value = auto["value"]
        if effect is not None:
            assert value["effect"] == effect, spell_id
        if radius is not None:
            assert value["radius_ft"] == radius, spell_id
        else:
            assert "radius_ft" not in value, spell_id
    # Fabricate is instantaneous: only the GM text part.
    assert bundle.get("spell_adjudication", "fabricate")["parts"] == [{"kind": "gm_text"}]
    # Creation has no catalog length; it must not ask for one.
    creation = bundle.get("spell_adjudication", "creation")
    assert "duration_from" not in creation["parts"][0]["value"]


def test_locale_hints_exist_in_both_languages(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    for spell_id in ENTRY_TABLE:
        en_entry = en.get("spell_adjudication", spell_id)
        zh_entry = zh.get("spell_adjudication", spell_id)
        assert en_entry["hint"] != zh_entry["hint"], spell_id
        assert any("\u4e00" <= char <= "\u9fff" for char in zh_entry["hint"]), spell_id


# ---------------------------------------------------------------------------
# scene area facts: concentration illusions and terrain
# ---------------------------------------------------------------------------


def test_silent_image_records_area_fact_and_concentration(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:silent_image",
        declarations=s1._declaration("place", "the north archway"),
    )
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "area_effects"
    assert fact["fact_id"] == f"silent_image.{cast['adjudication_id']}"
    value = fact["value"]
    assert value["label"] == "the north archway"
    assert value["effect"] == "silent_image"
    assert value["radius_ft"] == 10
    assert value["detail"] == {"cube_ft": 15}
    assert value["ref"] == "spell:silent_image"
    assert value["source_actor_id"] == "player:gm"
    assert value["adjudication_id"] == cast["adjudication_id"]
    assert value["expires_at_minute"] == before + 10
    assert value["visibility"] == "public"
    started = field._of_type(events, "dnd2024.concentration.started")[0]
    assert started["spell_ref"] == "spell:silent_image"
    assert started["expires_at_minute"] == before + 10
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["auto_facts"] == [{
        "slot": "scene.area_effects", "target": "declared",
        "id": "silent_image", "fact_id": fact["fact_id"],
    }]
    assert s1._record(instance, cast["adjudication_id"])["status"] == "pending"
    assert fact["fact_id"] in _facts(instance)["area_effects"]


def test_ending_concentration_early_removes_the_illusion_area_fact(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:silent_image",
        declarations=s1._declaration("place", "the north archway"),
    )
    fact_id = field._of_type(events, "dnd2024.scene.fact_set")[0]["fact_id"]
    assert fact_id in _facts(instance)["area_effects"]

    _next, next_events = s1._cast_ok(engine, instance, "spell:detect_magic")
    ended = field._of_type(next_events, "dnd2024.concentration.ended")
    assert len(ended) == 1 and ended[0]["actor_id"] == "player:gm"
    assert "area_effects" not in _facts(instance)
    assert field._canonical(instance)["spellcasting"]["class"]["concentration"][
        "spell_ref"
    ] == "spell:detect_magic"


def test_major_image_and_hallucinatory_terrain_deadlines(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:major_image",
        declarations=s1._declaration("place", "the far end of the hall"),
    )
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    value = fact["value"]
    assert value["effect"] == "major_image"
    assert value["radius_ft"] == 10
    assert value["detail"] == {
        "cube_ft": 20, "sound": True, "smell": True, "temperature": True,
    }
    assert value["expires_at_minute"] == before + 10

    _resolved, events = s1._cast_ok(
        engine, instance, "spell:hallucinatory_terrain", slot_level=4,
        declarations=s1._declaration("place", "the marsh"),
    )
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    value = fact["value"]
    assert value["effect"] == "hallucinatory_terrain"
    assert value["radius_ft"] == 75
    assert value["detail"] == {"cube_ft": 150}
    assert value["expires_at_minute"] == before + 10 + 1440


def test_programmed_illusion_is_dormant_until_dispelled(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:programmed_illusion", slot_level=6,
        declarations=s1._declaration("place", "the trapped door"),
    )
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    value = fact["value"]
    assert value["effect"] == "programmed_illusion"
    assert value["radius_ft"] == 15
    assert value["detail"] == {"cube_ft": 30, "trigger": True}
    assert "expires_at_minute" not in value
    assert field._of_type(events, "dnd2024.concentration.started") == []


# ---------------------------------------------------------------------------
# scene object facts
# ---------------------------------------------------------------------------


def test_magic_mouth_ritual_records_object_fact_until_dispelled(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    resolved, events = s1._cast_ok(
        engine, instance, "spell:magic_mouth", ritual=True,
        declarations=s1._declaration("object", "the statue"),
    )
    assert resolved["time_cost_seconds"] == 60 + 600
    assert field._of_type(events, "dnd2024.spell.slot_spent") == []
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    assert cast["ritual"] is True
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "object_effects"
    fact_id = fact["fact_id"]
    assert fact_id == f"magic_mouth.{cast['adjudication_id']}"
    value = fact["value"]
    assert value["label"] == "the statue"
    assert value["effect"] == "magic_mouth"
    assert value["detail"] == {"trigger": True, "max_words": 25}
    assert "expires_at_minute" not in value
    assert _facts(instance)["object_effects"][fact_id]["effect"] == "magic_mouth"


def test_illusory_script_and_creation_object_facts(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:illusory_script", slot_level=1,
        declarations=s1._declaration("object", "the sealed letter"),
    )
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    value = fact["value"]
    assert fact["fact_kind"] == "object_effects"
    assert value["effect"] == "illusory_script"
    assert value["label"] == "the sealed letter"
    assert value["detail"] == {"hidden_message": True}
    assert value["expires_at_minute"] == before + 1 + 14400

    _resolved, events = s1._cast_ok(
        engine, instance, "spell:creation", slot_level=5,
        declarations=s1._declaration("place", "beside the wagon"),
    )
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    value = fact["value"]
    assert value["effect"] == "creation"
    assert value["label"] == "beside the wagon"
    assert value["detail"] == {"cube_ft": 5}
    assert "expires_at_minute" not in value
    assert field._of_type(events, REQUESTED_EVENT)


def test_fabricate_only_requests_gm_text(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:fabricate", slot_level=4,
        declarations=s1._declaration("object", "the fallen oak"),
    )
    assert field._of_type(events, "dnd2024.scene.fact_set") == []
    assert field._of_type(events, "dnd2024.long_effect.applied") == []
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["auto_facts"] == []
    assert requested["material_check"] == "ok"
    assert s1._record(instance, requested["adjudication_id"])["status"] == "pending"


# ---------------------------------------------------------------------------
# caster long effects
# ---------------------------------------------------------------------------


def test_project_image_mislead_and_seeming_record_caster_long_effects(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)

    before = field._clock(instance)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:project_image", slot_level=7,
    )
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    applied = field._of_type(events, "dnd2024.long_effect.applied")[0]
    assert applied["actor_id"] == "player:gm"
    assert applied["effect_id"] == f"{cast['adjudication_id']}:0"
    payload = applied["effect"]
    assert payload["detail"] == {"double": True, "range_miles": 500}
    assert payload["expires_at"] == before + 1440
    assert payload["source"]["adjudication_id"] == cast["adjudication_id"]
    assert payload["source"]["ref"] == "spell:project_image"
    assert applied["effect_id"] in _long_effects(instance)

    before = field._clock(instance)
    _resolved, events = s1._cast_ok(engine, instance, "spell:mislead", slot_level=5)
    applied = field._of_type(events, "dnd2024.long_effect.applied")[0]
    assert applied["effect"]["detail"] == {"invisible": True, "double": True}
    assert applied["effect"]["expires_at"] == before + 60

    before = field._clock(instance)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:seeming", slot_level=5,
        declarations=[
            {"kind": "creature", "label": "Hero"},
            {"kind": "creature", "label": "Ally"},
        ],
    )
    applied = field._of_type(events, "dnd2024.long_effect.applied")[0]
    assert applied["effect"]["detail"] == {
        "group_appearance": True, "max_targets": 8,
    }
    assert applied["effect"]["expires_at"] == before + 480
    assert field._of_type(events, "dnd2024.scene.fact_set") == []


def test_mirage_arcane_records_ten_day_caster_long_effect(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:mirage_arcane", slot_level=7,
        declarations=s1._declaration("place", "the western moor"),
    )
    applied = field._of_type(events, "dnd2024.long_effect.applied")[0]
    payload = applied["effect"]
    assert payload["detail"] == {
        "terrain_illusion": True, "area": "1-mile square",
    }
    assert payload["expires_at"] == before + 10 + 14400
    assert field._of_type(events, "dnd2024.scene.fact_set") == []
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert [
        (item["kind"], item["label"]) for item in requested["declarations"]
    ] == [("place", "the western moor")]


def test_ending_concentration_early_removes_caster_long_effect(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    _resolved, events = s1._cast_ok(engine, instance, "spell:mislead", slot_level=5)
    effect_id = field._of_type(events, "dnd2024.long_effect.applied")[0]["effect_id"]
    assert effect_id in _long_effects(instance)

    _next, next_events = s1._cast_ok(engine, instance, "spell:detect_magic")
    ended = field._of_type(next_events, "dnd2024.concentration.ended")
    assert len(ended) == 1 and ended[0]["actor_id"] == "player:gm"
    assert effect_id not in _long_effects(instance)


def test_seeming_caps_declarations_at_eight(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    resolved = s1._cast(
        engine, instance, "spell:seeming", slot_level=5,
        declarations=[
            {"kind": "creature", "label": f"T{i}"} for i in range(9)
        ],
    )
    assert resolved["ok"] is False
    assert resolved["code"] == "declaration_ref_invalid"


# ---------------------------------------------------------------------------
# combat availability
# ---------------------------------------------------------------------------


def test_combat_casts_mislead_and_concentration_end_clears_its_long_effect(
    runtime, bundle,
) -> None:
    import test_dnd2024_combat_spell_adjudications as combat_t

    engine, instance = combat_t._combat_started(runtime, bundle)
    cast = combat_t._cast(engine, instance, "spell:mislead", slot_level=5)
    assert cast["ok"] is True, cast
    events = field._apply(engine, instance, cast)
    applied = field._of_type(events, "dnd2024.long_effect.applied")
    assert len(applied) == 1 and applied[0]["actor_id"] == "player:gm"
    effect_id = applied[0]["effect_id"]
    assert effect_id in _long_effects(instance)
    assert field._of_type(events, REQUESTED_EVENT)

    for actor_id in ("player:gm", "enemy:goblin-1"):
        ended_turn = engine.resolve_intent(instance, {
            "intent_id": f"end-{actor_id}-{field._version(instance)}",
            "type": "end_turn", "expected_version": field._version(instance),
            "submitted_by": "gm", "actor_id": actor_id,
        }, field.SequenceRng([]))
        assert ended_turn["ok"] is True, ended_turn
        field._apply(engine, instance, ended_turn)

    next_cast = combat_t._cast(engine, instance, "spell:detect_magic", slot_level=1)
    assert next_cast["ok"] is True, next_cast
    next_events = field._apply(engine, instance, next_cast)
    assert field._of_type(next_events, "dnd2024.concentration.ended")
    assert effect_id not in _long_effects(instance)
