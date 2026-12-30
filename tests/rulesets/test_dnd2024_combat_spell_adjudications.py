"""OPEN-S1 S1b: in-combat casting of spell adjudication declarations."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spellbook_items as spellbook
from dnd2024_monk_common import SequenceRng
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT, RESOLVED_EVENT
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024 import timeunits

ADJUDICATION_REFS = (
    "spell:light",
    "spell:continual_flame",
    "spell:alarm",
    "spell:pass_without_trace",
    "spell:identify",
    "spell:detect_magic",
    "spell:augury",
    "spell:divination",
    "spell:speak_with_dead",
)
OBJECT_DECLARATIONS = [{"kind": "object", "label": "staff"}]
S2_COMBAT_REFS = (
    "spell:speak_with_animals", "spell:speak_with_plants", "spell:find_traps",
    "spell:disguise_self", "spell:arcane_lock", "spell:locate_object",
)
S2_NOT_COMBAT_REFS = (
    "spell:commune", "spell:commune_with_nature", "spell:contact_other_plane",
    "spell:legend_lore", "spell:detect_thoughts", "spell:scrying",
    "spell:clairvoyance", "spell:arcane_eye", "spell:locate_creature",
    "spell:locate_animals_or_plants", "spell:find_the_path", "spell:dream",
    "spell:minor_illusion", "spell:arcanist_s_magic_aura", "spell:tiny_hut",
)
E1_COMBAT_REFS = ("spell:mislead", "spell:project_image")
E1_NOT_COMBAT_REFS = (
    "spell:silent_image", "spell:major_image", "spell:programmed_illusion",
    "spell:seeming", "spell:magic_mouth", "spell:illusory_script",
    "spell:creation", "spell:fabricate", "spell:mirage_arcane",
    "spell:hallucinatory_terrain",
)
E2_NOT_COMBAT_REFS = (
    "spell:planar_ally", "spell:planar_binding", "spell:gate",
    "spell:awaken", "spell:imprisonment", "spell:sequester",
)
SPECIES_NARRATIVE_NOT_COMBAT_REFS = (
    "spell:dancing_lights", "spell:druidcraft", "spell:thaumaturgy",
)
S5_COMBAT_REFS = (
    "spell:comprehend_languages", "spell:detect_evil_and_good",
    "spell:detect_poison_and_disease", "spell:knock", "spell:rope_trick",
    "spell:meld_into_stone", "spell:secret_chest", "spell:stone_shape",
)
S5_NOT_COMBAT_REFS = (
    "spell:elementalism", "spell:mage_hand", "spell:message",
    "spell:create_or_destroy_water", "spell:floating_disk",
    "spell:purify_food_and_drink", "spell:darkvision",
    "spell:create_food_and_water", "spell:tongues",
    "spell:water_breathing", "spell:water_walk", "spell:private_sanctum",
    "spell:heroes_feast", "spell:instant_summons",
    "spell:magnificent_mansion", "spell:demiplane",
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    row = deepcopy(spellbook._wizard_sheet(runtime, level=13, prepared=True))
    block = row["ruleset_character"]["spellcasting"]["class"]
    refs = block.setdefault("prepared_spell_refs", [])
    for ref in (
        ADJUDICATION_REFS + S2_COMBAT_REFS + S2_NOT_COMBAT_REFS
        + E1_COMBAT_REFS + E1_NOT_COMBAT_REFS + E2_NOT_COMBAT_REFS
        + SPECIES_NARRATIVE_NOT_COMBAT_REFS + S5_COMBAT_REFS + S5_NOT_COMBAT_REFS
    ):
        if ref not in refs:
            refs.append(ref)
    return row


def _goblin(position: int = 5) -> dict[str, Any]:
    return {
        "id": "goblin-1", "name": "Goblin", "hp": 18, "armor_class": 12,
        "speed": 30, "position": position, "initiative_modifier": 2,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "saving_throws": {"dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }


def _combat_started(runtime: Dnd2024Runtime, bundle: Any) -> tuple[Dnd2024FieldEngine, Any]:
    instance = field._instance(_sheet(runtime))
    engine = Dnd2024FieldEngine(bundle, EncounterAccess.sandbox())
    start = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": field._version(instance),
        "submitted_by": "gm", "enemies": [_goblin()],
    }, SequenceRng([20, 1]))
    assert start["ok"] is True, start
    assert engine.apply_batch(instance, start["event_batch"])["applied"] is True
    assert field._combat(instance)["status"] == "active"
    return engine, instance


def _cast(
    engine: Dnd2024FieldEngine, instance: Any, spell_ref: str, *,
    slot_level: int | None = None, declarations: Any = None,
    metamagic: Any = None, actor_id: str = "player:gm",
) -> dict[str, Any]:
    spell = engine.spells.get(spell_ref)
    fields: dict[str, Any] = {"spell_ref": spell_ref}
    if slot_level is not None:
        fields["slot_level"] = slot_level
    if declarations is not None:
        fields["declarations"] = declarations
    if metamagic is not None:
        fields["metamagic"] = metamagic
    intent = field._intent(instance, "cast_spell", **fields)
    intent["actor_id"] = actor_id
    return field._resolve(engine, instance, intent)


def _resolve_adjudication(
    engine: Dnd2024FieldEngine, instance: Any, adjudication_id: str, *,
    text: str | None = None, submitted_by: str = "gm", intent_id: str | None = None,
) -> dict[str, Any]:
    intent = {
        "intent_id": intent_id or f"resolve-{field._version(instance)}",
        "type": "spell.adjudication.resolve",
        "expected_version": field._version(instance),
        "submitted_by": submitted_by,
        "actor_id": f"player:{submitted_by.removeprefix('player:')}",
        "adjudication_id": adjudication_id,
    }
    if text is not None:
        intent["text"] = text
    return engine.resolve_intent(instance, intent, SequenceRng([]))


def _events_of(events: list[dict[str, Any]], event_type: str) -> list[dict[str, Any]]:
    return [event for event in events if event.get("type") == event_type]


def test_light_in_combat_spends_action_and_writes_light_source(runtime, bundle) -> None:
    engine, instance = _combat_started(runtime, bundle)
    resolved = _cast(
        engine, instance, "spell:light", slot_level=0,
        declarations=OBJECT_DECLARATIONS,
    )
    assert resolved["ok"] is True, resolved
    events = field._apply(engine, instance, resolved)
    assert _events_of(events, "dnd2024.action.spent")[0]["resource"] == "action"
    assert field._combat(instance)["economy"]["action"] == 0
    casts = _events_of(events, "dnd2024.spell.cast")
    assert len(casts) == 1
    assert casts[0]["adjudication_id"].startswith("sa_")
    assert "context" not in casts[0]
    facts = _events_of(events, "dnd2024.scene.fact_set")
    assert len(facts) == 1
    value = facts[0]["value"]
    assert facts[0]["fact_kind"] == "light_sources"
    assert value["ref"] == "spell:light"
    assert value["radius_ft"] == 20
    assert value["level"] == "bright"
    now = int(engine._logical_minutes(instance))
    assert value["expires_at_minute"] == now + 60
    assert not _events_of(events, REQUESTED_EVENT)
    assert not (field._state(instance).get("adjudications") or {})
    # The action is already spent; a second cast is refused by the economy.
    again = _cast(
        engine, instance, "spell:light", slot_level=0,
        declarations=OBJECT_DECLARATIONS,
    )
    assert again["ok"] is False
    assert "action has already been spent" in str(again.get("error") or "")


def test_detect_magic_in_combat_costs_slot_starts_concentration_and_requests(runtime, bundle) -> None:
    engine, instance = _combat_started(runtime, bundle)
    canonical = field._canonical(instance)
    slots_before = int(
        canonical["spellcasting"]["class"]["slots_current"]["1"]
    )
    resolved = _cast(engine, instance, "spell:detect_magic", slot_level=1)
    assert resolved["ok"] is True, resolved
    events = field._apply(engine, instance, resolved)
    assert _events_of(events, "dnd2024.action.spent")[0]["resource"] == "action"
    assert field._combat(instance)["economy"]["action"] == 0
    canonical = field._canonical(instance)
    assert int(canonical["spellcasting"]["class"]["slots_current"]["1"]) == slots_before - 1
    assert (
        canonical["spellcasting"]["class"]["concentration"]["spell_ref"]
        == "spell:detect_magic"
    )
    started = _events_of(events, "dnd2024.concentration.started")[0]
    now = int(engine._logical_minutes(instance))
    assert started["expires_at_minute"] == now + 10
    casts = _events_of(events, "dnd2024.spell.cast")
    assert len(casts) == 1 and casts[0]["adjudication_id"].startswith("sa_")
    assert not _events_of(events, "dnd2024.spell.narrative")
    requests = _events_of(events, REQUESTED_EVENT)
    assert len(requests) == 1
    request = requests[0]
    assert request["actor_id"] == "player:gm"
    assert request["spell_ref"] == "spell:detect_magic"
    assert request["slot_level"] == 1
    assert request["ritual"] is False
    assert request["declarations"] == []
    assert request["material_check"] == "ok"
    assert request["auto_facts"] == []
    records = field._state(instance)["adjudications"]
    assert len(records) == 1
    record = records[request["adjudication_id"]]
    assert record["status"] == "pending"
    assert record["spell_ref"] == "spell:detect_magic"
    # Combat stays active; the cast only spent economy, slot and concentration.
    assert field._combat(instance)["status"] == "active"


def test_gm_can_resolve_an_in_combat_request_and_non_gm_is_refused(runtime, bundle) -> None:
    engine, instance = _combat_started(runtime, bundle)
    cast = _cast(engine, instance, "spell:detect_magic", slot_level=1)
    assert cast["ok"] is True, cast
    events = field._apply(engine, instance, cast)
    adjudication_id = _events_of(events, REQUESTED_EVENT)[0]["adjudication_id"]

    refused = _resolve_adjudication(
        engine, instance, adjudication_id, text="nope", submitted_by="player:gm",
    )
    assert refused["ok"] is False
    assert refused["code"] == "adjudication_gm_only"

    answer = _resolve_adjudication(
        engine, instance, adjudication_id, text="The locket is abjuration.",
    )
    assert answer["ok"] is True, answer
    assert answer.get("time_cost_seconds") is None
    reply_events = field._apply(engine, instance, answer)
    resolved_event = _events_of(reply_events, RESOLVED_EVENT)[0]
    assert resolved_event["text"] == "The locket is abjuration."
    record = field._state(instance)["adjudications"][adjudication_id]
    assert record["status"] == "resolved"
    assert record["text"] == "The locket is abjuration."
    assert record["resolved_at_minute"] == int(engine._logical_minutes(instance))
    # The combat state itself was untouched by the reply.
    assert field._combat(instance)["status"] == "active"
    assert field._combat(instance)["economy"]["action"] == 0

    again = _resolve_adjudication(engine, instance, adjudication_id, text="late")
    assert again["ok"] is False
    assert again["code"] == "adjudication_not_pending"


def test_combat_rejects_unavailable_target_kind_casting_time_and_modifiers(runtime, bundle) -> None:
    engine, instance = _combat_started(runtime, bundle)

    alarm = _cast(
        engine, instance, "spell:alarm", slot_level=1,
        declarations=[{"kind": "place", "label": "north door"}],
    )
    assert alarm["ok"] is False
    assert alarm["code"] == "adjudication_target_kind_not_supported_in_combat"

    for spell_ref, kind in (
        ("spell:dancing_lights", "place"),
        ("spell:druidcraft", "other"),
        ("spell:thaumaturgy", "other"),
    ):
        refused = _cast(
            engine, instance, spell_ref, slot_level=0,
            declarations=[{"kind": kind, "label": "the scene"}],
        )
        assert refused["ok"] is False
        assert refused["code"] == "adjudication_target_kind_not_supported_in_combat"

    augury = _cast(engine, instance, "spell:augury", slot_level=2)
    assert augury["ok"] is False
    assert augury["code"] == "adjudication_casting_time_not_available_in_combat"

    identify = _cast(
        engine, instance, "spell:identify", slot_level=1,
        declarations=OBJECT_DECLARATIONS,
    )
    assert identify["ok"] is False
    assert identify["code"] == "adjudication_casting_time_not_available_in_combat"

    metamagic = _cast(
        engine, instance, "spell:light", slot_level=0,
        declarations=OBJECT_DECLARATIONS, metamagic=["careful_spell"],
    )
    assert metamagic["ok"] is False
    assert metamagic["code"] == "adjudication_modifiers_not_supported"

    missing = _cast(engine, instance, "spell:light", slot_level=0, declarations=[])
    assert missing["ok"] is False
    assert missing["code"] == "adjudication_declarations_required"

    # None of the refusals moved state.
    assert field._state(instance).get("adjudications") in (None, {})
    assert field._combat(instance)["economy"]["action"] == 1


def test_combat_available_spells_include_only_supported_adjudications(runtime, bundle) -> None:
    engine, instance = _combat_started(runtime, bundle)
    actor = engine._actor_view(instance, field._combat(instance), "player:gm")
    rows = engine._available_spells(instance, actor, field._combat(instance)["economy"])
    adjudications = {
        row["spell_ref"]: row for row in rows if row.get("adjudication") is True
    }
    assert set(adjudications) == {
        "spell:light", "spell:continual_flame", "spell:pass_without_trace",
        "spell:detect_magic", "spell:divination", "spell:speak_with_dead",
        "spell:speak_with_animals", "spell:speak_with_plants",
        "spell:find_traps", "spell:disguise_self", "spell:arcane_lock",
        "spell:locate_object", "spell:mislead", "spell:project_image",
        *S5_COMBAT_REFS,
    }
    for ref in S2_COMBAT_REFS + E1_COMBAT_REFS + S5_COMBAT_REFS:
        assert ref in adjudications
    for ref in S2_NOT_COMBAT_REFS + E1_NOT_COMBAT_REFS + E2_NOT_COMBAT_REFS + S5_NOT_COMBAT_REFS:
        assert ref not in adjudications
    for ref in E1_COMBAT_REFS:
        assert adjudications[ref]["target_kind"] == "self"
        assert adjudications[ref]["required_targets"] is False
        assert adjudications[ref]["concentration"] is True
    light = adjudications["spell:light"]
    assert light["mode"] == "adjudication"
    assert light["target_kind"] == "object"
    assert light["required_targets"] is True
    assert light["description"]
    assert light["school"]
    assert light["components"]
    assert light["concentration"] is False
    assert light["needs_gm_reply"] is False
    assert 0 in light["available_slot_levels"]
    detect = adjudications["spell:detect_magic"]
    assert detect["target_kind"] == "self"
    assert detect["required_targets"] is False
    assert detect["concentration"] is True
    assert detect["needs_gm_reply"] is True
    assert adjudications["spell:continual_flame"]["needs_gm_reply"] is True
    assert "spell:augury" not in adjudications
    assert "spell:identify" not in adjudications
    assert "spell:alarm" not in adjudications
    assert all(ref not in adjudications for ref in S2_NOT_COMBAT_REFS)
    assert all(ref not in adjudications for ref in SPECIES_NARRATIVE_NOT_COMBAT_REFS)
    assert adjudications["spell:disguise_self"]["target_kind"] == "self"
    assert adjudications["spell:arcane_lock"]["target_kind"] == "object"
    assert adjudications["spell:arcane_lock"]["required_targets"] is True
    locate = adjudications["spell:locate_object"]
    assert locate["target_kind"] == "object"
    assert locate["required_targets"] is True
    assert locate["needs_gm_reply"] is True


def test_combat_casting_time_gate_uses_seconds_boundary(runtime, bundle) -> None:
    assert timeunits.casting_time_to_seconds("Action or Ritual") == 6
    assert timeunits.casting_time_to_seconds("1 min or Ritual") == 60


def test_bare_combat_engine_reduces_adjudication_and_scene_events(runtime, bundle) -> None:
    """The base combat engine must reduce every event a combat cast emits."""

    instance = field._instance(_sheet(runtime))
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    start = engine.resolve_intent(instance, {
        "intent_id": "start-bare", "type": "combat.start",
        "expected_version": field._version(instance),
        "submitted_by": "gm", "enemies": [_goblin()],
    }, SequenceRng([20, 1]))
    assert start["ok"] is True, start
    assert engine.apply_batch(instance, start["event_batch"])["applied"] is True

    cast = _cast(
        engine, instance, "spell:continual_flame", slot_level=2,
        declarations=OBJECT_DECLARATIONS,
    )
    assert cast["ok"] is True, cast
    events = field._apply(engine, instance, cast)
    fact = _events_of(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "light_sources"
    assert "expires_at_minute" not in fact["value"]
    assert field._state(instance)["scenes"]["current"]["facts"]["light_sources"][
        fact["fact_id"]
    ]["ref"] == "spell:continual_flame"
    request = _events_of(events, REQUESTED_EVENT)[0]
    record = field._state(instance)["adjudications"][request["adjudication_id"]]
    assert record["status"] == "pending"
    assert record["spell_ref"] == "spell:continual_flame"
