"""Gnomish Lineage (GNOME): Rock Gnome clockwork devices and narrative cantrips.

Rock Gnome grants *Mending* and *Prestidigitation* as species cantrips (chosen
lineage ability), and a 10-minute activity that spends *Prestidigitation* to
create a Tiny clockwork device (AC 5, HP 1, lasts 8 hours, at most three).
Each device fixes one Prestidigitation function, is activated with a Bonus
Action by its creator or a creature within touch, and is dismantled with an
action by its creator.

The two cantrips have no deterministic spell effect; they declare a
``spell_adjudication`` entry with one ``gm_text`` part and ride the existing
open-cast narrative channel.  Every check drives the real character chain,
the field/combat engine and the canonical records (no hand-built state).
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spell_adjudications as s1
from src.engine.world_state import clock_from_minutes
from src.localization.messages import t
from src.rulesets.dnd2024.character.clockwork import (
    clockwork_device_live,
    clockwork_function_codes,
    live_clockwork_devices,
    parse_clockwork_function,
)
from src.rulesets.dnd2024.combat.clockwork_devices import (
    ACTIVATE_PREFIX,
    DISMANTLE_PREFIX,
    activate_events,
    clockwork_function_options,
    create_events,
    dismantle_events,
    validate_activate,
    validate_dismantle,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError, world_minutes
from src.rulesets.dnd2024.features.models import (
    CapabilityCost,
    FeatureCapability,
)
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT, RESOLVED_EVENT
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    adjudication_entry,
    spell_adjudication_ids,
)
from src.rulesets.dnd2024.spells.casting import spellcasting_projection

from dnd2024_monk_common import SequenceRng
from test_dnd2024_combat import _goblin
from test_dnd2024_species_trait_consumers import _sheet

_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")
_FEATURES = Dnd2024ClassFeatureResolver(_BUNDLE)

_CREATE = "rock_gnome_clockwork_device"
_SOURCE_REF = "species:gnome:rock_gnome_clockwork_device"
_GM = "player:gm"
_DEVICE_FUNCTIONS = (
    "sensory_effect",
    "fire_play:ignite", "fire_play:snuff",
    "clean_or_soil:clean", "clean_or_soil:soil",
    "minor_sensation:chill", "minor_sensation:warm", "minor_sensation:flavor",
    "magic_mark:color", "magic_mark:mark", "magic_mark:symbol",
    "minor_creation:trinket", "minor_creation:image",
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return _RUNTIME


@pytest.fixture(scope="module")
def bundle() -> Any:
    return _BUNDLE


@pytest.fixture(scope="module")
def zh_bundle() -> Any:
    return _RUNTIME.load_bundle("zh-CN")


def _rock_gnome(ability: str = "int") -> dict[str, Any]:
    return _sheet(
        "gnome",
        {"gnomish_lineage": "rock_gnome", "lineage_spellcasting_ability": ability},
    )


def _forest_gnome() -> dict[str, Any]:
    return _sheet("gnome", {"gnomish_lineage": "forest_gnome"})


def _setup(
    sheet: dict[str, Any], *, others: dict[str, dict[str, Any]] | None = None,
) -> tuple[Dnd2024FieldEngine, Any]:
    instance = field._instance(sheet, uid="gm", others=others)
    return Dnd2024FieldEngine(_BUNDLE, EncounterAccess.sandbox()), instance


def _canonical(instance: Any) -> dict[str, Any]:
    return instance.get_character_sheet("gm")["ruleset_character"]


def _devices(instance: Any) -> dict[str, dict[str, Any]]:
    return _canonical(instance).get("clockwork_devices") or {}


def _capability(
    engine: Dnd2024FieldEngine, instance: Any, capability_id: str, *,
    actor: str = _GM, submitted_by: str = "gm", **extra: Any,
) -> dict[str, Any]:
    version = field._version(instance)
    intent = {
        "intent_id": f"device-{capability_id}-{version}",
        "type": "class_capability",
        "expected_version": version,
        "submitted_by": submitted_by,
        "actor_id": actor,
        "capability_id": capability_id,
        **extra,
    }
    return engine.resolve_intent(instance, intent, SequenceRng([]))


def _create(
    engine: Dnd2024FieldEngine, instance: Any, function: str = "sensory_effect",
) -> list[dict[str, Any]]:
    resolved = _capability(
        engine, instance, _CREATE, device_function=function,
    )
    assert resolved["ok"] is True, resolved
    return field._apply(engine, instance, resolved)


def _offered(engine: Dnd2024FieldEngine, instance: Any, actor: str = "gm") -> list[dict]:
    return [
        row for row in engine.available_intents(instance, actor)
        if row.get("type") == "class_capability"
    ]


def _offered_ids(engine: Dnd2024FieldEngine, instance: Any, actor: str = "gm") -> set[str]:
    return {str(row.get("capability_id") or "") for row in _offered(engine, instance, actor)}


def _start_combat(
    engine: Dnd2024FieldEngine, instance: Any, *,
    player_positions: dict[str, int] | None = None,
    rolls: tuple[int, ...] = (20, 1),
) -> dict[str, Any]:
    version = field._version(instance)
    intent: dict[str, Any] = {
        "intent_id": f"start-{version}",
        "type": "combat.start",
        "expected_version": version,
        "submitted_by": "gm",
        "enemies": [_goblin(position=30)],
    }
    if player_positions is not None:
        intent["player_positions"] = player_positions
    resolved = engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    field._apply(engine, instance, resolved)
    return field._state(instance)["combat"]


# ---------------------------------------------------------------------------
# declaration and content
# ---------------------------------------------------------------------------


def test_gnome_declaration_lists_rock_gnome_lineage_mechanisms(bundle) -> None:
    species = bundle.get("species", "gnome")
    assert species["automation_level"] == "deterministic"
    rules = {str(rule["id"]): rule for rule in species["trait_rules"]}
    for rule_id, spell_ref in (
        ("rock_gnome_mending", "spell:mending"),
        ("rock_gnome_prestidigitation", "spell:prestidigitation"),
    ):
        rule = rules[rule_id]
        assert rule["trait_id"] == "gnomish_lineage"
        assert rule["trigger"] == "passive"
        assert rule["when_choice"] == {
            "choice_id": "gnomish_lineage", "option_id": "rock_gnome",
        }
        assert rule["effects"] == [{
            "kind": "spell_grant",
            "mode": "cantrip",
            "spell_ref": spell_ref,
            "ability_from_choice": "lineage_spellcasting_ability",
        }]
    device = rules[_CREATE]
    assert device["trait_id"] == "gnomish_lineage"
    assert device["trigger"] == "activity"
    assert device["when_choice"] == {
        "choice_id": "gnomish_lineage", "option_id": "rock_gnome",
    }
    assert device["effects"] == [{
        "kind": "clockwork_device",
        "minutes": 10,
        "lifetime_minutes": 480,
        "max_devices": 3,
        "size": "tiny",
        "armor_class": 5,
        "hit_points": 1,
    }]
    assert clockwork_function_codes() == _DEVICE_FUNCTIONS
    assert len(clockwork_function_options("en")) == 13
    for code in _DEVICE_FUNCTIONS:
        assert parse_clockwork_function(code) is not None
    for malformed in ("fire_play", "fire_play:boom", "clean_or_soil", "unknown", ""):
        assert parse_clockwork_function(malformed) is None


def test_rock_gnome_cantrips_use_the_chosen_lineage_ability() -> None:
    for ability in ("int", "wis", "cha"):
        sheet = _rock_gnome(ability)
        projection = spellcasting_projection(
            sheet["ruleset_character"], _FEATURES,
        )
        grants = {
            row["rule_id"]: row for row in projection["spell_grants"]
            if row.get("source") == "species"
        }
        assert set(grants) == {
            "rock_gnome_mending", "rock_gnome_prestidigitation",
        }
        assert grants["rock_gnome_mending"]["spell_ref"] == "spell:mending"
        assert grants["rock_gnome_prestidigitation"]["spell_ref"] == (
            "spell:prestidigitation"
        )
        for row in grants.values():
            assert row["mode"] == "cantrip"
            assert row["spell_ability"] == ability
    forest = spellcasting_projection(
        _forest_gnome()["ruleset_character"], _FEATURES,
    )
    forest_grants = {
        row["rule_id"] for row in forest["spell_grants"]
        if row.get("source") == "species"
    }
    assert forest_grants == {
        "forest_gnome_minor_illusion", "forest_gnome_speak_with_animals",
    }


def test_adjudications_cover_mending_and_prestidigitation_in_both_locales(
    runtime, bundle, zh_bundle,
) -> None:
    ids = spell_adjudication_ids(bundle)
    assert {"mending", "prestidigitation"} <= ids
    assert {"mending", "prestidigitation"} <= spell_adjudication_ids(zh_bundle)
    catalog = bundle.get("spell_catalog", "srd_spells")["spells"]
    sources = {str(row["id"]): str(row.get("source_ref") or "") for row in catalog}
    for spell_id, kind in (("mending", "object"), ("prestidigitation", "other")):
        entry = adjudication_entry(bundle, spell_id)
        assert entry is not None
        assert entry["targets"] == {"kind": kind, "required": True, "max": 1}
        assert [part["kind"] for part in entry["parts"]] == ["gm_text"]
        assert entry["source_ref"] == sources[spell_id]
        zh_entry = adjudication_entry(zh_bundle, spell_id)
        assert zh_entry is not None
        assert zh_entry["hint"].strip() and zh_entry["hint"] != entry["hint"]
        assert any("\u4e00" <= char <= "\u9fff" for char in zh_entry["hint"])


def test_rock_gnome_field_offers_both_narrative_cantrips(bundle) -> None:
    engine, instance = _setup(_rock_gnome())
    actions = engine.available_intents(instance, "gm")
    cast = next(row for row in actions if row.get("type") == "cast_spell")
    refs = {row["spell_ref"] for row in cast.get("spells") or []}
    assert {"spell:mending", "spell:prestidigitation"} <= refs


# ---------------------------------------------------------------------------
# narrative cantrips through the open adjudication channel
# ---------------------------------------------------------------------------


def test_prestidigitation_and_mending_open_the_gm_narrative_request(bundle) -> None:
    engine, instance = _setup(_rock_gnome())
    cases = (
        ("spell:prestidigitation", "other", "a pebble", 6),
        ("spell:mending", "object", "a cracked cup", 60),
    )
    for spell_ref, kind, label, seconds in cases:
        resolved, events = s1._cast_ok(
            engine, instance, spell_ref,
            declarations=s1._declaration(kind, label),
        )
        assert resolved["time_cost_seconds"] == seconds
        cast = field._of_type(events, "dnd2024.spell.cast")[0]
        assert cast["spell_ref"] == spell_ref and cast["slot_level"] == 0
        assert cast["context"] == "field"
        requested = field._of_type(events, REQUESTED_EVENT)[0]
        assert requested["spell_ref"] == spell_ref
        assert requested["declarations"][0]["kind"] == kind
        assert requested["declarations"][0]["label"] == label
        adjudication_id = requested["adjudication_id"]
        assert adjudication_id == cast["adjudication_id"]
        record = s1._record(instance, adjudication_id)
        assert record["status"] == "pending"
        assert record["slot_level"] == 0
        assert record["material_check"] in {"ok", "needs_gm"}
        answered = s1._answer(
            engine, instance, adjudication_id,
            text="The world shifts as the GM narrates the result.",
        )
        assert answered["ok"] is True, answered
        reply = field._apply(engine, instance, answered)
        resolved_events = field._of_type(reply, RESOLVED_EVENT)
        assert len(resolved_events) == 1
        assert resolved_events[0]["adjudication_id"] == adjudication_id
        assert s1._record(instance, adjudication_id)["status"] == "resolved"


def test_narrative_cantrips_are_field_only_in_combat(bundle) -> None:
    engine, instance = _setup(_rock_gnome())
    _start_combat(engine, instance)
    prestidigitation = s1._cast(
        engine, instance, "spell:prestidigitation",
        declarations=s1._declaration("other", "a pebble"),
    )
    assert prestidigitation["ok"] is False
    assert prestidigitation["code"] == (
        "adjudication_target_kind_not_supported_in_combat"
    )
    assert prestidigitation["error"] == (
        "this spell adjudication's target kind is not available in combat"
    )
    mending = s1._cast(
        engine, instance, "spell:mending",
        declarations=s1._declaration("object", "a cracked cup"),
    )
    assert mending["ok"] is False
    assert mending["code"] == (
        "adjudication_casting_time_not_available_in_combat"
    )
    assert mending["error"] == (
        "this spell adjudication's casting time is not available in combat"
    )
    assert field._state(instance).get("adjudications") is None


# ---------------------------------------------------------------------------
# clockwork devices out of combat
# ---------------------------------------------------------------------------


def test_clockwork_device_creation_spends_ten_minutes_and_writes_canonical(
    bundle,
) -> None:
    engine, instance = _setup(_rock_gnome())
    rows = {
        row["capability_id"]: row for row in _offered(engine, instance)
    }
    creation = rows[_CREATE]
    assert creation["available"] is True
    payload = creation["payload"]
    assert payload["kind"] == "device_function"
    assert payload["field"] == "device_function"
    assert [option["ref"] for option in payload["options"]] == list(_DEVICE_FUNCTIONS)
    assert payload["options"][1]["name"] == "Fire Play (ignite)"

    before = world_minutes(instance)
    resolved = _capability(
        engine, instance, _CREATE, device_function="fire_play:ignite",
    )
    assert resolved["ok"] is True, resolved
    assert resolved["time_cost_seconds"] == 600
    events = field._apply(engine, instance, resolved)
    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.clockwork_device.created",
    ]
    created = field._of_type(events, "dnd2024.clockwork_device.created")[0]
    assert created["actor_id"] == _GM
    assert created["device_id"] == "clockwork_device:player:gm:1"
    assert created["effect"] == "fire_play" and created["option"] == "ignite"
    assert created["created_at"] == before + 10
    assert created["expires_at"] == before + 10 + 480
    assert created["armor_class"] == 5 and created["hit_points"] == 1
    assert created["size"] == "tiny"
    assert created["source_ref"] == _SOURCE_REF
    assert _devices(instance) == {
        "clockwork_device:player:gm:1": {
            "id": "clockwork_device:player:gm:1",
            "effect": "fire_play",
            "option": "ignite",
            "created_at": before + 10,
            "expires_at": before + 490,
            "armor_class": 5,
            "hit_points": 1,
            "size": "tiny",
            "source_ref": _SOURCE_REF,
        },
    }


def test_rock_gnome_may_keep_at_most_three_live_devices_and_only_valid_functions(
    bundle,
) -> None:
    engine, instance = _setup(_rock_gnome())
    for code in ("sensory_effect", "fire_play:ignite", "magic_mark:color"):
        _create(engine, instance, code)
    devices = _devices(instance)
    assert sorted(devices) == [
        "clockwork_device:player:gm:1",
        "clockwork_device:player:gm:2",
        "clockwork_device:player:gm:3",
    ]
    assert [devices[key]["effect"] for key in sorted(devices)] == [
        "sensory_effect", "fire_play", "magic_mark",
    ]
    before = deepcopy(field._state(instance))
    fourth = _capability(
        engine, instance, _CREATE, device_function="minor_creation:trinket",
    )
    assert fourth["ok"] is False
    assert fourth["code"] == "INVALID_INTENT"
    assert fourth["error"] == t(
        "rulesets.dnd2024.combat.engine.clockwork_device_limit_reached",
        "en", limit=3,
    )
    # The dock and validation read the same limit: a full creator is not offered
    # a create button only to be refused after clicking it.
    assert _CREATE not in _offered_ids(engine, instance)
    assert field._state(instance) == before
    for extra in (
        {},
        {"device_function": "fire_play"},
        {"device_function": "fire_play:explode"},
        {"device_function": "clean_or_soil:polish"},
        {"device_function": "not_a_function"},
        {"device_function": 7},
    ):
        rejected = _capability(engine, instance, _CREATE, **extra)
        assert rejected["ok"] is False, extra
        assert rejected["error"] == "this capability needs a valid device_function"
    assert field._state(instance) == before


def test_devices_expire_after_eight_hours_and_free_the_limit(bundle) -> None:
    engine, instance = _setup(_rock_gnome())
    for code in ("sensory_effect", "fire_play:ignite", "magic_mark:color"):
        _create(engine, instance, code)
    canonical = _canonical(instance)
    assert len(live_clockwork_devices(canonical, 489)) == 3
    assert live_clockwork_devices(canonical, 490) == {}
    record = _devices(instance)["clockwork_device:player:gm:1"]
    assert clockwork_device_live(record, 489) is True
    assert clockwork_device_live(record, 490) is False

    instance.world_state["clock"] = clock_from_minutes(490)
    ids = _offered_ids(engine, instance)
    assert not any(row.startswith(ACTIVATE_PREFIX) for row in ids)
    assert not any(row.startswith(DISMANTLE_PREFIX) for row in ids)
    forged = _capability(
        engine, instance, f"{ACTIVATE_PREFIX}clockwork_device:player:gm:1",
    )
    assert forged["ok"] is False
    assert forged["error"] == "this action is not supported out of combat"
    fresh = _capability(
        engine, instance, _CREATE, device_function="minor_creation:image",
    )
    assert fresh["ok"] is True, fresh
    field._apply(engine, instance, fresh)
    devices = _devices(instance)
    assert len(devices) == 4
    fresh_id = "clockwork_device:player:gm:4"
    assert devices[fresh_id]["created_at"] == 500
    assert devices[fresh_id]["expires_at"] == 980
    live = live_clockwork_devices(_canonical(instance), 490)
    assert sorted(live) == [fresh_id]
    assert sorted(live_clockwork_devices(_canonical(instance), 979)) == [fresh_id]
    assert live_clockwork_devices(_canonical(instance), 980) == {}


def test_out_of_combat_activation_and_owner_only_dismantle(bundle) -> None:
    engine, instance = _setup(_rock_gnome())
    _create(engine, instance, "clean_or_soil:clean")
    device_id = "clockwork_device:player:gm:1"
    rows = {row["capability_id"]: row for row in _offered(engine, instance)}
    activate_id = f"{ACTIVATE_PREFIX}{device_id}"
    dismantle_id = f"{DISMANTLE_PREFIX}{device_id}"
    assert rows[activate_id]["costs"][0]["kind"] == "bonus_action"
    assert rows[dismantle_id]["costs"][0]["kind"] == "action"

    activated = _capability(engine, instance, activate_id)
    assert activated["ok"] is True, activated
    events = field._apply(engine, instance, activated)
    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.clockwork_device.activated",
    ]
    event = field._of_type(events, "dnd2024.clockwork_device.activated")[0]
    assert event == {
        "type": "dnd2024.clockwork_device.activated",
        "actor_id": _GM,
        "owner_id": _GM,
        "device_id": device_id,
        "effect": "clean_or_soil",
        "option": "clean",
        "function": "clean_or_soil:clean",
        "source_ref": _SOURCE_REF,
    }
    assert device_id in _devices(instance)

    dismantled = _capability(engine, instance, dismantle_id)
    assert dismantled["ok"] is True, dismantled
    events = field._apply(engine, instance, dismantled)
    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.clockwork_device.dismantled",
    ]
    assert "clockwork_devices" not in _canonical(instance)
    ids = _offered_ids(engine, instance)
    assert activate_id not in ids and dismantle_id not in ids
    again = _capability(engine, instance, activate_id)
    assert again["ok"] is False
    assert again["error"] == "this action is not supported out of combat"


# ---------------------------------------------------------------------------
# combat: action costs, reach and creator-only dismantle
# ---------------------------------------------------------------------------


def test_combat_activation_costs_a_bonus_action_and_dismantle_an_action(
    bundle,
) -> None:
    engine, instance = _setup(_rock_gnome())
    _create(engine, instance, "sensory_effect")
    _create(engine, instance, "fire_play:snuff")
    first = "clockwork_device:player:gm:1"
    second = "clockwork_device:player:gm:2"
    combat = _start_combat(engine, instance)
    view = engine._actor_view(instance, combat, _GM)
    rows = {row["id"]: row for row in view["clockwork_devices"]}
    assert set(rows) == {first, second}
    assert rows[first]["owner_is_actor"] is True
    assert rows[first]["function"] == "sensory_effect"
    assert rows[first]["function_label"] == "Sensory Effect"
    assert rows[first]["owner_id"] == _GM
    assert rows[first]["armor_class"] == 5 and rows[first]["hit_points"] == 1
    assert rows[first]["size"] == "tiny"
    assert rows[first]["source_ref"] == _SOURCE_REF
    assert rows[second]["function"] == "fire_play:snuff"
    assert rows[second]["function_label"] == "Fire Play (snuff)"

    offered = {row["capability_id"]: row for row in _offered(engine, instance)}
    assert offered[f"{ACTIVATE_PREFIX}{first}"]["label"] == (
        "Activate Clockwork Device (Sensory Effect)"
    )
    assert offered[f"{DISMANTLE_PREFIX}{second}"]["label"] == (
        "Dismantle Clockwork Device (Fire Play (snuff))"
    )
    assert offered[f"{ACTIVATE_PREFIX}{first}"]["costs"][0]["kind"] == "bonus_action"
    assert offered[f"{DISMANTLE_PREFIX}{second}"]["costs"][0]["kind"] == "action"

    activated = _capability(engine, instance, f"{ACTIVATE_PREFIX}{first}")
    assert activated["ok"] is True, activated
    events = field._apply(engine, instance, activated)
    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.action.spent",
        "dnd2024.clockwork_device.activated",
    ]
    spent = field._of_type(events, "dnd2024.action.spent")[0]
    assert spent["actor_id"] == _GM
    assert sorted(_devices(instance)) == [first, second]

    after_bonus = {row["capability_id"]: row for row in _offered(engine, instance)}
    assert f"{ACTIVATE_PREFIX}{first}" not in after_bonus
    assert f"{ACTIVATE_PREFIX}{second}" not in after_bonus
    assert f"{DISMANTLE_PREFIX}{second}" in after_bonus
    second_activation = _capability(engine, instance, f"{ACTIVATE_PREFIX}{second}")
    assert second_activation["ok"] is False
    assert second_activation["error"] == (
        "the Bonus Action has already been spent this turn"
    )

    dismantled = _capability(engine, instance, f"{DISMANTLE_PREFIX}{second}")
    assert dismantled["ok"] is True, dismantled
    field._apply(engine, instance, dismantled)
    assert sorted(_devices(instance)) == [first]
    unknown = _capability(
        engine, instance, f"{ACTIVATE_PREFIX}clockwork_device:player:gm:9",
    )
    assert unknown["ok"] is False
    assert unknown["error"] == "class capability is not available to this actor"


def test_ally_within_five_feet_activates_but_cannot_dismantle_and_far_ally_cannot(
    bundle,
) -> None:
    device_id = "clockwork_device:player:gm:1"
    activate_id = f"{ACTIVATE_PREFIX}{device_id}"
    dismantle_id = f"{DISMANTLE_PREFIX}{device_id}"

    near_engine, near_instance = _setup(
        _rock_gnome(), others={"ally": _forest_gnome()},
    )
    _create(near_engine, near_instance, "minor_creation:trinket")
    near_combat = _start_combat(
        near_engine, near_instance,
        player_positions={"gm": 0, "ally": 5}, rolls=(20, 18, 1),
    )
    assert near_engine._current_actor(near_combat) == "player:ally"
    ally_view = near_engine._actor_view(near_instance, near_combat, "player:ally")
    ally_rows = {row["id"]: row for row in ally_view["clockwork_devices"]}
    assert set(ally_rows) == {device_id}
    assert ally_rows[device_id]["owner_is_actor"] is False
    assert ally_rows[device_id]["owner_id"] == _GM
    assert ally_rows[device_id]["function_label"] == "Minor Creation (trinket)"
    ally_ids = _offered_ids(near_engine, near_instance, "ally")
    assert activate_id in ally_ids
    assert dismantle_id not in ally_ids

    activated = _capability(
        near_engine, near_instance, activate_id,
        actor="player:ally", submitted_by="ally",
    )
    assert activated["ok"] is True, activated
    events = field._apply(near_engine, near_instance, activated)
    event = field._of_type(events, "dnd2024.clockwork_device.activated")[0]
    assert event["actor_id"] == "player:ally"
    assert event["owner_id"] == _GM
    assert event["device_id"] == device_id
    assert event["function"] == "minor_creation:trinket"
    assert device_id in _devices(near_instance)

    forged_dismantle = _capability(
        near_engine, near_instance, dismantle_id,
        actor="player:ally", submitted_by="ally",
    )
    assert forged_dismantle["ok"] is False
    assert forged_dismantle["error"] == "class capability is not available to this actor"
    assert device_id in _devices(near_instance)

    far_engine, far_instance = _setup(
        _rock_gnome(), others={"ally": _forest_gnome()},
    )
    _create(far_engine, far_instance, "minor_creation:trinket")
    far_combat = _start_combat(
        far_engine, far_instance,
        player_positions={"gm": 0, "ally": 15}, rolls=(20, 18, 1),
    )
    assert far_engine._current_actor(far_combat) == "player:ally"
    far_view = far_engine._actor_view(far_instance, far_combat, "player:ally")
    assert far_view.get("clockwork_devices") == []
    far_ids = _offered_ids(far_engine, far_instance, "ally")
    assert activate_id not in far_ids and dismantle_id not in far_ids
    far_activate = _capability(
        far_engine, far_instance, activate_id,
        actor="player:ally", submitted_by="ally",
    )
    assert far_activate["ok"] is False
    assert far_activate["error"] == "class capability is not available to this actor"


def test_clockwork_errors_follow_instance_language_and_forged_actor_fails_auth_first(
    bundle,
) -> None:
    engine, instance = _setup(_rock_gnome())
    _create(engine, instance, "sensory_effect")
    device_id = "clockwork_device:player:gm:1"
    dismantle_id = f"{DISMANTLE_PREFIX}{device_id}"

    # A forged actor_id must fail ownership before the dynamic capability table
    # can reveal whether the target owns a device.
    for capability_id in (dismantle_id, f"{DISMANTLE_PREFIX}clockwork_device:player:gm:99"):
        forged = _capability(
            engine, instance, capability_id,
            actor=_GM, submitted_by="ally",
        )
        assert forged["ok"] is False
        assert forged["error"] == "a player can submit intents only for their own character"

    instance.language = "zh-CN"
    for _ in range(2):
        _create(engine, instance, "fire_play:ignite")
    fourth = _capability(engine, instance, _CREATE, device_function="minor_creation:trinket")
    assert fourth["ok"] is False
    assert fourth["error"] == t(
        "rulesets.dnd2024.combat.engine.clockwork_device_limit_reached",
        "zh-CN", limit=3,
    )
    actor = engine._actor_view(instance, field._state(instance)["combat"], _GM)
    create = engine._declared_capability(actor, _CREATE)
    assert create is not None
    with pytest.raises(CombatIntentError, match=t(
        "rulesets.dnd2024.combat.engine.clockwork_device_function_invalid",
        "zh-CN",
    )):
        create_events(engine, instance, actor, create, {"device_function": "nope"})
    probe_activate = FeatureCapability(
        id=f"{ACTIVATE_PREFIX}missing", feature_id="x",
        cost=CapabilityCost(), requires_hostile_target=False, actions=(),
    )
    assert validate_activate(engine, instance, actor, probe_activate) == t(
        "rulesets.dnd2024.combat.engine.clockwork_device_not_in_reach",
        "zh-CN",
    )
    with pytest.raises(CombatIntentError, match=t(
        "rulesets.dnd2024.combat.engine.clockwork_device_not_in_reach",
        "zh-CN",
    )):
        activate_events(engine, instance, actor, probe_activate)
    probe_dismantle = FeatureCapability(
        id=f"{DISMANTLE_PREFIX}missing", feature_id="x",
        cost=CapabilityCost(), requires_hostile_target=False, actions=(),
    )
    assert validate_dismantle(engine, instance, actor, probe_dismantle) == t(
        "rulesets.dnd2024.combat.engine.clockwork_device_not_owned",
        "zh-CN",
    )
    with pytest.raises(CombatIntentError, match=t(
        "rulesets.dnd2024.combat.engine.clockwork_device_not_owned",
        "zh-CN",
    )):
        dismantle_events(engine, instance, actor, probe_dismantle)


def test_creation_is_refused_during_combat(bundle) -> None:
    engine, instance = _setup(_rock_gnome())
    _start_combat(engine, instance)
    assert _CREATE not in _offered_ids(engine, instance)
    rejected = _capability(
        engine, instance, _CREATE, device_function="sensory_effect",
    )
    assert rejected["ok"] is False
    assert rejected["code"] == "INVALID_INTENT"
    assert rejected["error"] == "this activity requires out-of-combat time"
    assert _devices(instance) == {}
