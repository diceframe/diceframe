"""GAP-115: object / area auto facts for open-cast spell adjudications."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_gm_field_tools as gm_tools
import test_dnd2024_spell_adjudications as s1
import test_dnd2024_spellbook_items as spellbook
from src.engine.world_events import advance_game_time
from src.rulesets.dnd2024.field.adjudications import (
    REQUESTED_EVENT,
    AdjudicationRefusal,
    validate_adjudication_durations,
)
from src.rulesets.dnd2024.field.facts import scene_facts_view
from src.rulesets.dnd2024.field.facts_schema import FACT_KINDS
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    AdjudicationConfigError,
    validate_adjudication_entry,
)
from src.webui.services.assistant_ruleset_tools import SCENE_FACT_KINDS

SPELL_REFS = (
    "spell:arcanist_s_magic_aura", "spell:arcane_lock", "spell:tiny_hut",
)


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
    for ref in SPELL_REFS:
        for key in ("prepared_spell_refs", "spellbook_refs"):
            if ref not in (block.get(key) or []):
                block.setdefault(key, []).append(ref)
    return row


def _scene_set(engine: Any, instance: Any, fact: dict[str, Any]) -> dict[str, Any]:
    intent = {
        "intent_id": f"objfact-set-{field._version(instance)}",
        "type": "scene.fact.set",
        "expected_version": field._version(instance),
        "submitted_by": "gm",
        "fact": fact,
    }
    return engine.resolve_intent(instance, intent, field.SequenceRng([]))


def _scene_clear(
    engine: Any, instance: Any, *, fact_kind: str, fact_id: str | None = None,
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": f"objfact-clear-{field._version(instance)}",
        "type": "scene.fact.clear",
        "expected_version": field._version(instance),
        "submitted_by": "gm",
        "fact_kind": fact_kind,
    }
    if fact_id is not None:
        intent["fact_id"] = fact_id
    return engine.resolve_intent(instance, intent, field.SequenceRng([]))


def test_scene_fact_set_stores_object_and_area_effects(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    field._apply(engine, instance, _scene_set(engine, instance, {
        "kind": "object_effects", "id": "lock-1", "label": "the cellar door",
        "effect": "arcane_lock", "ref": "spell:arcane_lock",
    }))
    facts = field._state(instance)["scenes"]["current"]["facts"]
    row = facts["object_effects"]["lock-1"]
    assert row["label"] == "the cellar door"
    assert row["effect"] == "arcane_lock"
    assert row["ref"] == "spell:arcane_lock"
    assert row["visibility"] == "public"

    field._apply(engine, instance, _scene_set(engine, instance, {
        "kind": "area_effects", "id": "hut-1", "label": "Tiny Hut",
        "effect": "tiny_hut", "radius_ft": 10,
    }))
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert facts["area_effects"]["hut-1"]["radius_ft"] == 10

    field._apply(engine, instance, _scene_set(engine, instance, {
        "kind": "object_effects", "id": "aura-1", "label": "the silver ring",
        "effect": "magic_aura", "visibility": "gm",
    }))
    state = field._state(instance)
    gm_view = scene_facts_view(state, viewer_is_gm=True)
    player_view = scene_facts_view(state, viewer_is_gm=False)
    assert set(gm_view["facts"]["object_effects"]) == {"lock-1", "aura-1"}
    assert set(player_view["facts"]["object_effects"]) == {"lock-1"}
    assert player_view["facts"]["area_effects"]["hut-1"]["radius_ft"] == 10

    field._apply(engine, instance, _scene_clear(
        engine, instance, fact_kind="object_effects", fact_id="aura-1",
    ))
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert set(facts["object_effects"]) == {"lock-1"}

    field._apply(engine, instance, _scene_clear(
        engine, instance, fact_kind="area_effects",
    ))
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert "area_effects" not in facts


def test_scene_fact_set_refuses_bad_object_and_area_shapes(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    bad_shapes = (
        {"kind": "object_effects", "id": "x", "label": "x", "effect": "Bad Code"},
        {
            "kind": "object_effects", "id": "x", "label": "x",
            "effect": "arcane_lock", "radius_ft": 10,
        },
        {"kind": "area_effects", "id": "x", "label": "x", "effect": "tiny_hut"},
        {
            "kind": "area_effects", "id": "x", "label": "x",
            "effect": "tiny_hut", "radius_ft": 4,
        },
        {"kind": "object_effects", "id": "x", "label": "", "effect": "arcane_lock"},
        {
            "kind": "object_effects", "id": "x", "label": "x",
            "effect": "arcane_lock", "detail": [],
        },
    )
    for fact in bad_shapes:
        resolved = _scene_set(engine, instance, fact)
        assert resolved["ok"] is False, fact
        assert resolved["code"] == "scene_fact_invalid", (fact, resolved)
    assert "scenes" not in field._state(instance) or not field._state(instance)[
        "scenes"
    ].get("current", {}).get("facts")


def test_scene_fact_expiry_sweeps_object_and_area_facts(bundle, sheet, runtime) -> None:
    engine, instance = field._setup(bundle, sheet)
    now = field._clock(instance)
    field._apply(engine, instance, _scene_set(engine, instance, {
        "kind": "object_effects", "id": "short", "label": "Short Aura",
        "effect": "magic_aura", "expires_at_minute": now + 5,
    }))
    field._apply(engine, instance, _scene_set(engine, instance, {
        "kind": "area_effects", "id": "hut", "label": "Tiny Hut",
        "effect": "tiny_hut", "radius_ft": 10, "expires_at_minute": now + 1,
    }))
    advance_game_time(instance, 1)
    swept = runtime.expire_world_clock(instance)
    assert swept["applied"] is True
    cleared = field._of_type(
        swept["event_batches"][0]["events"], "dnd2024.scene.fact_cleared",
    )
    assert [
        (event["fact_kind"], event["fact_id"], event["reason"]) for event in cleared
    ] == [("area_effects", "hut", "expired")]
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert "hut" not in facts.get("area_effects", {})
    assert "short" in facts["object_effects"]

    advance_game_time(instance, 4)
    swept = runtime.expire_world_clock(instance)
    assert swept["applied"] is True
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert "short" not in facts.get("object_effects", {})


def test_arcane_lock_cast_lands_object_fact_in_active_scene(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    scene_intent = {
        "intent_id": "scene-crypt", "type": "scene.fact.set",
        "expected_version": field._version(instance), "submitted_by": "gm",
        "scene_id": "crypt_hall", "label": "Crypt Hall",
        "fact": {"kind": "ambient_light", "level": "dim"},
    }
    field._apply(engine, instance, field._resolve(engine, instance, scene_intent))

    resolved, events = s1._cast_ok(
        engine, instance, "spell:arcane_lock",
        declarations=s1._declaration("object", "the cellar door"),
    )
    assert resolved["time_cost_seconds"] == 6
    assert len(field._of_type(events, "dnd2024.spell.slot_spent")) == 1
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["scene_id"] == "crypt_hall"
    assert fact["fact_kind"] == "object_effects"
    assert fact["fact_id"] == f"arcane_lock.{cast['adjudication_id']}"
    value = fact["value"]
    assert value["id"] == fact["fact_id"]
    assert value["label"] == "the cellar door"
    assert value["effect"] == "arcane_lock"
    assert value["ref"] == "spell:arcane_lock"
    assert value["source_actor_id"] == "player:gm"
    assert value["adjudication_id"] == cast["adjudication_id"]
    assert "expires_at_minute" not in value
    assert fact["visibility"] == "public"
    stored = field._state(instance)["scenes"]["crypt_hall"]["facts"]
    assert stored["object_effects"][fact["fact_id"]]["effect"] == "arcane_lock"
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["auto_facts"] == [{
        "slot": "scene.object_effects", "target": "declared",
        "id": "arcane_lock", "fact_id": fact["fact_id"],
    }]


def test_arcanist_s_magic_aura_gm_fact_has_24h_deadline(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    _resolved, events = s1._cast_ok(
        engine, instance, "spell:arcanist_s_magic_aura",
        declarations=s1._declaration("other", "the silver ring"),
    )
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "object_effects"
    assert fact["fact_id"] == f"arcanist_s_magic_aura.{cast['adjudication_id']}"
    value = fact["value"]
    assert value["label"] == "the silver ring"
    assert value["effect"] == "magic_aura"
    assert value["detail"] == {"modes": ["mask", "false_aura"]}
    assert value["visibility"] == "gm"
    assert value["ref"] == "spell:arcanist_s_magic_aura"
    assert value["expires_at_minute"] == before + 1440
    assert fact["visibility"] == "gm"

    state = field._state(instance)
    gm_view = scene_facts_view(state, viewer_is_gm=True)
    player_view = scene_facts_view(state, viewer_is_gm=False)
    assert fact["fact_id"] in gm_view["facts"]["object_effects"]
    assert "object_effects" not in player_view["facts"]
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["auto_facts"][0]["slot"] == "scene.object_effects"
    record = s1._record(instance, cast["adjudication_id"])
    assert record["status"] == "pending"


def test_tiny_hut_ritual_lands_area_fact_with_8h_deadline(bundle, sheet) -> None:
    engine, instance = field._setup(bundle, sheet)
    before = field._clock(instance)
    resolved, events = s1._cast_ok(engine, instance, "spell:tiny_hut", ritual=True)
    assert resolved["time_cost_seconds"] == 60 + 600
    assert field._of_type(events, "dnd2024.spell.slot_spent") == []
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    assert cast["ritual"] is True
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "area_effects"
    assert fact["fact_id"] == f"tiny_hut.{cast['adjudication_id']}"
    value = fact["value"]
    assert value["label"] == "Tiny Hut"
    assert value["effect"] == "tiny_hut"
    assert value["radius_ft"] == 10
    assert value["ref"] == "spell:tiny_hut"
    assert value["source_actor_id"] == "player:gm"
    assert value["visibility"] == "public"
    assert value["expires_at_minute"] == before + 11 + 480
    assert fact["visibility"] == "public"
    stored = field._state(instance)["scenes"]["current"]["facts"]
    assert stored["area_effects"][fact["fact_id"]]["radius_ft"] == 10
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["ritual"] is True
    assert requested["auto_facts"] == [{
        "slot": "scene.area_effects", "target": "scene",
        "id": "tiny_hut", "fact_id": fact["fact_id"],
    }]


def test_adjudication_schema_validates_object_and_area_slots(bundle) -> None:
    lock = deepcopy(bundle.get("spell_adjudication", "arcane_lock"))
    validate_adjudication_entry(lock, {"arcane_lock"})
    hut = deepcopy(bundle.get("spell_adjudication", "tiny_hut"))
    validate_adjudication_entry(hut, {"tiny_hut"})

    def auto_part(entry: dict[str, Any]) -> dict[str, Any]:
        return next(part for part in entry["parts"] if part["kind"] == "auto_fact")

    bad_entries: list[tuple[dict[str, Any], set[str]]] = []
    clone = deepcopy(lock)
    auto_part(clone)["value"]["effect"] = "Bad Code"
    bad_entries.append((clone, {"arcane_lock"}))
    clone = deepcopy(lock)
    auto_part(clone)["value"]["radius_ft"] = 10
    bad_entries.append((clone, {"arcane_lock"}))
    clone = deepcopy(lock)
    auto_part(clone)["value"]["visibility"] = "secret"
    bad_entries.append((clone, {"arcane_lock"}))
    clone = deepcopy(lock)
    auto_part(clone)["value"]["duration_from"] = "manual"
    bad_entries.append((clone, {"arcane_lock"}))
    clone = deepcopy(lock)
    auto_part(clone)["value"]["detail"] = []
    bad_entries.append((clone, {"arcane_lock"}))
    clone = deepcopy(lock)
    auto_part(clone)["slot"] = "scene.effects"
    bad_entries.append((clone, {"arcane_lock"}))
    clone = deepcopy(hut)
    auto_part(clone)["value"].pop("radius_ft")
    bad_entries.append((clone, {"tiny_hut"}))

    for entry, spell_ids in bad_entries:
        with pytest.raises(AdjudicationConfigError):
            validate_adjudication_entry(entry, spell_ids)


def test_object_effect_catalog_duration_must_resolve(bundle) -> None:
    entry = {
        "parts": [{
            "kind": "auto_fact", "slot": "scene.object_effects",
            "target": "scene", "id": "x",
            "value": {"effect": "x", "duration_from": "catalog"},
        }],
    }
    with pytest.raises(AdjudicationRefusal) as refused:
        validate_adjudication_durations(entry, {"duration": "Instantaneous"})
    assert refused.value.code == "field_action_unsupported"
    validate_adjudication_durations(entry, {"duration": "Until dispelled"})
    validate_adjudication_durations(entry, {"duration": "24 hours"})


def test_agent_scene_fact_tools_accept_object_and_area_effects() -> None:
    assert set(SCENE_FACT_KINDS) == set(FACT_KINDS)
    assert {"object_effects", "area_effects"} <= set(SCENE_FACT_KINDS)
    engine, instance = gm_tools._setup()
    calls: list[dict[str, Any]] = []
    tools = gm_tools._tools(engine, instance, calls)

    created = gm_tools._call(
        tools, "set_scene_fact", run_id=instance.run_id,
        fact={
            "kind": "object_effects", "id": "lock-2", "label": "back gate",
            "effect": "arcane_lock",
        },
    )
    assert created["ok"] is True, created
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert facts["object_effects"]["lock-2"]["effect"] == "arcane_lock"

    area = gm_tools._call(
        tools, "set_scene_fact", run_id=instance.run_id,
        fact={
            "kind": "area_effects", "id": "hut-2", "label": "Tiny Hut",
            "effect": "tiny_hut", "radius_ft": 10,
        },
    )
    assert area["ok"] is True, area
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert facts["area_effects"]["hut-2"]["radius_ft"] == 10

    cleared = gm_tools._call(
        tools, "clear_scene_fact", run_id=instance.run_id,
        fact_kind="object_effects", fact_id="lock-2",
    )
    assert cleared["ok"] is True, cleared
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert "object_effects" not in facts
