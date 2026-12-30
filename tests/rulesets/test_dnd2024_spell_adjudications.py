"""OPEN-S1: open spell adjudication declarations, one-step settlement and GM replies."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_field_actions as field
import test_dnd2024_spellbook_items as spellbook
from src.rulesets.dnd2024.field.adjudication_views import (
    adjudications_view,
    attach_gameplay_views,
)
from src.rulesets.dnd2024.field.adjudications import (
    MAX_PENDING,
    MAX_RESOLVED,
    REQUESTED_EVENT,
    RESOLVED_EVENT,
    RESOLVE_INTENT_TYPE,
    adjudication_id_for,
    reduce_adjudication_event,
)
from src.rulesets.dnd2024.field.scope import (
    FIELD,
    SPELL_NOT_DECLARED_FOR_FIELD,
    UNSUPPORTED,
    classify,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.adjudications import (
    AdjudicationConfigError,
    adjudication_entry,
    spell_adjudication_ids,
    validate_adjudication_entities,
    validate_adjudication_entry,
)
from src.rulesets.events import EventBatchError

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
ADJUDICATION_IDS = {ref.removeprefix("spell:") for ref in ADJUDICATION_REFS}

S2_IDS = frozenset({
    "commune", "commune_with_nature", "contact_other_plane", "legend_lore",
    "speak_with_animals", "speak_with_plants", "detect_thoughts", "scrying",
    "clairvoyance", "arcane_eye", "locate_object", "locate_creature",
    "locate_animals_or_plants", "find_the_path", "find_traps", "dream",
    "minor_illusion", "disguise_self", "arcanist_s_magic_aura", "arcane_lock",
    "tiny_hut",
})
# GNOME: the two Rock Gnome cantrips share the same open-cast narrative channel.
GNOME_IDS = frozenset({"mending", "prestidigitation"})
COMM_IDS = frozenset({"sending", "telepathic_bond"})
E1_IDS = frozenset({
    "silent_image", "major_image", "programmed_illusion", "project_image",
    "mislead", "seeming", "magic_mouth", "illusory_script", "creation",
    "fabricate", "mirage_arcane", "hallucinatory_terrain",
})
E2_IDS = frozenset({
    "planar_ally", "planar_binding", "gate", "awaken", "imprisonment",
    "sequester",
})
SPECIES_NARRATIVE_IDS = frozenset({"dancing_lights", "druidcraft", "thaumaturgy"})
E3_IDS = frozenset({"wish"})
S5_IDS = frozenset({
    "elementalism", "mage_hand", "message", "comprehend_languages",
    "create_or_destroy_water", "detect_evil_and_good",
    "detect_poison_and_disease", "floating_disk", "purify_food_and_drink",
    "darkvision", "knock", "rope_trick", "create_food_and_water",
    "meld_into_stone", "tongues", "water_breathing",
    "water_walk", "private_sanctum", "secret_chest", "stone_shape",
    "heroes_feast", "instant_summons", "magnificent_mansion", "demiplane",
})
PG_IDS = frozenset({"plant_growth"})
ALL_ADJUDICATION_IDS = (
    frozenset(ADJUDICATION_IDS) | S2_IDS | E1_IDS | E2_IDS | SPECIES_NARRATIVE_IDS | GNOME_IDS | COMM_IDS | E3_IDS | S5_IDS | PG_IDS
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _wizard_sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    sheet = deepcopy(spellbook._wizard_sheet(runtime, level=7, prepared=True))
    refs = sheet["ruleset_character"]["spellcasting"]["class"].setdefault(
        "prepared_spell_refs", [],
    )
    for ref in ADJUDICATION_REFS:
        if ref not in refs:
            refs.append(ref)
    return sheet


@pytest.fixture(scope="module")
def wizard(runtime: Dnd2024Runtime) -> dict[str, Any]:
    return _wizard_sheet(runtime)


def _intent(instance: Any, intent_type: str, **fields: Any) -> dict[str, Any]:
    return {
        "intent_id": f"open-{intent_type}-{field._version(instance)}",
        "type": intent_type,
        "expected_version": field._version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        **fields,
    }


def _cast(
    engine: Any, instance: Any, spell_ref: str, *,
    ritual: bool = False,
    slot_level: int | None = None,
    declarations: Any = None,
    submitted_by: str = "gm",
    actor_id: str = "player:gm",
    intent_id: str | None = None,
) -> dict[str, Any]:
    spell = engine.spells.get(spell_ref)
    fields: dict[str, Any] = {"spell_ref": spell_ref, "ritual": ritual}
    if slot_level is not None:
        fields["slot_level"] = slot_level
    elif not ritual:
        fields["slot_level"] = int(spell["level"])
    if declarations is not None:
        fields["declarations"] = declarations
    intent = _intent(instance, "cast_spell", **fields)
    intent["submitted_by"] = submitted_by
    intent["actor_id"] = actor_id
    if intent_id:
        intent["intent_id"] = intent_id
    return field._resolve(engine, instance, intent)


def _cast_ok(
    engine: Any, instance: Any, spell_ref: str, **kwargs: Any,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    resolved = _cast(engine, instance, spell_ref, **kwargs)
    assert resolved["ok"] is True, resolved
    return resolved, field._apply(engine, instance, resolved)


def _answer(
    engine: Any, instance: Any, adjudication_id: str, *,
    text: str | None = None, submitted_by: str = "gm",
    intent_id: str | None = None,
) -> dict[str, Any]:
    intent = _intent(instance, RESOLVE_INTENT_TYPE, adjudication_id=adjudication_id)
    intent["submitted_by"] = submitted_by
    if text is not None:
        intent["text"] = text
    if intent_id:
        intent["intent_id"] = intent_id
    return field._resolve(engine, instance, intent)


def _record(instance: Any, adjudication_id: str) -> dict[str, Any]:
    assert adjudication_id in (field._state(instance).get("adjudications") or {})
    return field._state(instance)["adjudications"][adjudication_id]


def _declaration(kind: str, label: str = "target") -> list[dict[str, str]]:
    return [{"kind": kind, "label": label}]


# ---------------------------------------------------------------------------
# contract / load / scope
# ---------------------------------------------------------------------------


def test_bundle_loads_adjudications_and_locale_overlays(runtime, bundle) -> None:
    assert spell_adjudication_ids(bundle) == ALL_ADJUDICATION_IDS
    validate_adjudication_entities(bundle)
    zh = runtime.load_bundle("zh-CN")
    assert spell_adjudication_ids(zh) == ALL_ADJUDICATION_IDS
    for spell_id in ALL_ADJUDICATION_IDS:
        en_entry = adjudication_entry(bundle, spell_id)
        zh_entry = adjudication_entry(zh, spell_id)
        assert en_entry is not None and zh_entry is not None
        assert en_entry["hint"].strip() and zh_entry["hint"].strip()
        assert en_entry["hint"] != zh_entry["hint"]
        assert any("\u4e00" <= char <= "\u9fff" for char in zh_entry["hint"])
    catalog = bundle.get("spell_catalog", "srd_spells")
    assert len(catalog["spells"]) == 339
    effects = bundle.get("combat_catalog", "srd_combat_core")
    assert "light" not in effects["spell_effects"]


def test_validation_rejects_malformed_adjudications(bundle) -> None:
    spell_ids = {
        str(row["id"])
        for row in bundle.get("spell_catalog", "srd_spells")["spells"]
    }
    light = adjudication_entry(bundle, "light")
    identify = adjudication_entry(bundle, "identify")
    pass_trace = adjudication_entry(bundle, "pass_without_trace")

    def rejects(entry: dict[str, Any]) -> None:
        with pytest.raises(AdjudicationConfigError):
            validate_adjudication_entry(entry, spell_ids)

    bad = deepcopy(light)
    bad["extra"] = 1
    rejects(bad)

    bad = deepcopy(light)
    bad["spell"] = "alarm"
    rejects(bad)

    bad = deepcopy(light)
    bad["id"] = bad["spell"] = "not_a_spell"
    rejects(bad)

    bad = deepcopy(light)
    bad["hint"] = "   "
    rejects(bad)

    bad = deepcopy(light)
    bad["hint"] = "x" * 401
    rejects(bad)

    bad = deepcopy(identify)
    bad["parts"] = []
    rejects(bad)

    bad = deepcopy(identify)
    bad["parts"] = [{"kind": "gm_text"}, {"kind": "gm_text"}]
    rejects(bad)

    bad = deepcopy(light)
    bad["parts"][0]["slot"] = "scene.unknown"
    rejects(bad)

    bad = deepcopy(light)
    bad["parts"][0]["value"]["spell_ref"] = "spell:light"
    rejects(bad)

    bad = deepcopy(pass_trace)
    bad["parts"][0]["value"]["detail"] = {"eval": "1 + 1"}
    rejects(bad)

    bad = deepcopy(light)
    bad["targets"]["required"] = False
    rejects(bad)

    bad = deepcopy(light)
    bad["parts"][0]["value"]["duration_from"] = "manual"
    rejects(bad)


def test_scope_explicit_entry_and_resolve_intent(bundle, wizard) -> None:
    engine, _instance = field._setup(bundle, wizard)
    ids = spell_adjudication_ids(bundle)
    kwargs = {
        "spell_effects": engine.catalog.spell_effects,
        "spells": engine.spells,
        "capabilities": {},
    }
    light = classify(
        {"type": "cast_spell", "spell_ref": "spell:light"},
        adjudication_spells=ids, **kwargs,
    )
    assert (light.kind, light.allowed, light.reason) == (FIELD, True, "spell_adjudication")
    fallback = classify(
        {"type": "cast_spell", "spell_ref": "spell:light"}, **kwargs,
    )
    assert fallback.kind == UNSUPPORTED
    assert fallback.code == SPELL_NOT_DECLARED_FOR_FIELD
    guidance = classify(
        {"type": "cast_spell", "spell_ref": "spell:guidance"},
        adjudication_spells=ids, **kwargs,
    )
    assert guidance.kind == UNSUPPORTED
    assert guidance.code == SPELL_NOT_DECLARED_FOR_FIELD
    resolve = classify(
        {"type": RESOLVE_INTENT_TYPE, "adjudication_id": "sa_x"},
        adjudication_spells=ids, **kwargs,
    )
    assert resolve.kind == FIELD
    assert resolve.reason == "spell_adjudication_resolve"


def test_field_availability_carries_text_and_adjudication_rows(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    actions = engine.available_intents(instance, "gm")
    spells = next(action["spells"] for action in actions if action["type"] == "cast_spell")
    rows = {row["spell_ref"]: row for row in spells}
    for ref in ("spell:light", "spell:identify", "spell:detect_magic", "spell:pass_without_trace"):
        row = rows[ref]
        assert row["mode"] == "adjudication"
        assert row["adjudication"] is True
        assert row["description"]
        assert row["school"] and row["duration"] and row["range_text"]
        assert isinstance(row["components"], list)
        assert row["material_text"] == (engine.spells.get(ref).get("material_text") or "")
        assert row["concentration"] is bool(engine.spells.get(ref)["concentration"])
    assert rows["spell:light"]["target_kind"] == "object"
    assert rows["spell:light"]["required_targets"] is True
    assert rows["spell:light"]["needs_gm_reply"] is False
    assert rows["spell:detect_magic"]["target_kind"] == "self"
    assert rows["spell:detect_magic"]["required_targets"] is False
    assert rows["spell:detect_magic"]["needs_gm_reply"] is True
    assert rows["spell:identify"]["needs_gm_reply"] is True
    assert "spell:message" not in rows
    assert "spell:guidance" not in rows


# ---------------------------------------------------------------------------
# field settlement
# ---------------------------------------------------------------------------


def test_light_is_one_step_auto_fact(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    resolved, events = _cast_ok(
        engine, instance, "spell:light",
        declarations=_declaration("object", "staff"),
    )
    assert resolved["time_cost_seconds"] == 6
    assert field._of_type(events, "dnd2024.spell.narrative") == []
    assert field._of_type(events, REQUESTED_EVENT) == []
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    assert cast["adjudication_id"].startswith("sa_")
    assert adjudication_id_for(
        resolved["event_batch"]["intent_id"], "spell:light",
    ) == cast["adjudication_id"]
    assert field._state(instance).get("adjudications") is None
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "light_sources"
    assert fact["fact_id"] == f"light.{cast['adjudication_id']}"
    value = fact["value"]
    assert value["id"] == fact["fact_id"]
    assert value["label"] == "Light"
    assert value["radius_ft"] == 20 and value["level"] == "bright"
    assert value["ref"] == "spell:light"
    assert value["visibility"] == "public"
    assert isinstance(value["expires_at_minute"], int)
    scene = field._state(instance)["scenes"]["current"]["facts"]
    assert scene["light_sources"][fact["fact_id"]]["radius_ft"] == 20


def test_identify_requires_declaration_and_opens_pending_request(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    missing = _cast(engine, instance, "spell:identify")
    assert missing["ok"] is False
    assert missing["code"] == "adjudication_declarations_required"
    assert field._state(instance).get("adjudications") is None

    resolved, events = _cast_ok(
        engine, instance, "spell:identify",
        declarations=_declaration("object", "locket"),
    )
    assert resolved["time_cost_seconds"] == 60
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    adjudication_id = cast["adjudication_id"]
    assert field._of_type(events, "dnd2024.spell.narrative") == []
    assert len(field._of_type(events, "dnd2024.spell.slot_spent")) == 1
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["adjudication_id"] == adjudication_id
    assert requested["spell_ref"] == "spell:identify"
    assert requested["declarations"][0]["label"] == "locket"
    assert requested["auto_facts"] == []
    record = _record(instance, adjudication_id)
    assert record["status"] == "pending"
    assert record["material_check"] == "needs_gm"
    assert record["slot_level"] == 1


def test_automatic_facts_for_permanent_light_and_long_effect(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    error = _cast(engine, instance, "spell:continual_flame")
    assert error["ok"] is False
    assert error["code"] == "adjudication_declarations_required"

    resolved, events = _cast_ok(
        engine, instance, "spell:continual_flame",
        declarations=_declaration("object", "torch"),
    )
    fact = field._of_type(events, "dnd2024.scene.fact_set")[0]
    assert fact["fact_kind"] == "light_sources"
    assert "expires_at_minute" not in fact["value"]
    assert fact["value"]["label"] == "Continual Flame"
    record = next(iter(field._state(instance)["adjudications"].values()))
    assert record["status"] == "pending"
    assert record["spell_ref"] == "spell:continual_flame"
    assert record["material_check"] == "needs_gm"

    resolved, events = _cast_ok(engine, instance, "spell:pass_without_trace")
    started = field._of_type(events, "dnd2024.concentration.started")[0]
    assert isinstance(started["expires_at_minute"], int)
    long_effect = field._of_type(events, "dnd2024.long_effect.applied")[0]
    assert long_effect["effect_id"].startswith("sa_")
    effect = long_effect["effect"]
    assert effect["expires_at"] == started["expires_at_minute"]
    assert effect["detail"] == {}
    assert effect["kind"] == "spell"
    assert effect["source"]["ref"] == "spell:pass_without_trace"
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["auto_facts"][0]["slot"] == "caster.long_effect"


def test_concentration_deadline_and_material_advisory(bundle, runtime, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    _resolved, events = _cast_ok(engine, instance, "spell:detect_magic")
    started = field._of_type(events, "dnd2024.concentration.started")[0]
    assert started["spell_ref"] == "spell:detect_magic"
    assert isinstance(started["expires_at_minute"], int)
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["material_check"] == "ok"
    assert requested["auto_facts"] == []

    sheet = deepcopy(wizard)
    sheet["inventory"] = [{"name": "Pearl", "item_ref": "item:pearl", "type": "treasure", "qty": 1}]
    engine2, instance2 = field._setup(bundle, sheet)
    _resolved, events2 = _cast_ok(
        engine2, instance2, "spell:identify",
        declarations=_declaration("object", "locket"),
    )
    requested2 = field._of_type(events2, REQUESTED_EVENT)[0]
    assert requested2["material_check"] == "ok"

    sheet3 = deepcopy(wizard)
    sheet3["equipment"] = []
    sheet3["inventory"] = []
    canonical3 = sheet3["ruleset_character"]
    canonical3["equipment"]["item_refs"] = []
    canonical3["equipment"]["item_grants"] = []
    if isinstance(canonical3.get("inventory"), list):
        canonical3["inventory"] = []
    engine3, instance3 = field._setup(bundle, sheet3)
    _resolved, events3 = _cast_ok(
        engine3, instance3, "spell:identify",
        declarations=_declaration("object", "locket"),
    )
    assert field._of_type(events3, REQUESTED_EVENT)[0]["material_check"] == "needs_gm"


# ---------------------------------------------------------------------------
# GM reply
# ---------------------------------------------------------------------------


def test_gm_resolve_permissions_shape_and_idempotency(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    _resolved, events = _cast_ok(
        engine, instance, "spell:identify",
        declarations=_declaration("object", "locket"),
    )
    adjudication_id = field._of_type(events, REQUESTED_EVENT)[0]["adjudication_id"]
    before = deepcopy(field._state(instance))

    non_gm = _answer(engine, instance, adjudication_id, text="no", submitted_by="intruder")
    assert non_gm["ok"] is False and non_gm["code"] == "adjudication_gm_only"
    unknown = _answer(engine, instance, "sa_does_not_exist", text="no")
    assert unknown["ok"] is False and unknown["code"] == "adjudication_missing"
    bad_text = _answer(engine, instance, adjudication_id, text=123)  # type: ignore[arg-type]
    assert bad_text["ok"] is False and bad_text["code"] == "adjudication_text_invalid"
    too_long = _answer(engine, instance, adjudication_id, text="x" * 2001)
    assert too_long["ok"] is False and too_long["code"] == "adjudication_text_too_long"

    before_version = field._state(instance)["version"]
    answer_intent = _intent(
        instance, RESOLVE_INTENT_TYPE, adjudication_id=adjudication_id,
    )
    answer_intent["submitted_by"] = "gm"
    answer_intent["text"] = "  A pearl-handled wand.  "
    assert answer_intent["expected_version"] == before_version
    resolved = field._resolve(engine, instance, answer_intent)
    assert resolved["ok"] is True, resolved
    assert resolved["time_cost_seconds"] is None
    reply_events = field._apply(engine, instance, resolved)
    assert field._of_type(reply_events, "dnd2024.spell.cast") == []
    assert field._of_type(reply_events, "dnd2024.spell.slot_spent") == []
    reply = field._of_type(reply_events, RESOLVED_EVENT)[0]
    assert reply["text"] == "A pearl-handled wand."
    record = _record(instance, adjudication_id)
    assert record["status"] == "resolved"
    assert record["text"] == "A pearl-handled wand."
    assert isinstance(record["resolved_at_minute"], int)
    after = field._state(instance)
    assert after["version"] == before["version"] + 1
    assert after["combat"] == before["combat"]
    assert after.get("scenes") == before.get("scenes")

    again = _answer(engine, instance, adjudication_id, text="changed")
    assert again["ok"] is False and again["code"] == "adjudication_not_pending"

    replay = field._resolve(engine, instance, deepcopy(answer_intent))
    assert replay["ok"] is True and replay.get("replayed") is True
    assert replay["event_batch"]["batch_id"] == resolved["event_batch"]["batch_id"]
    # Blank text is a valid "handled, no note" answer.
    _resolved2, events2 = _cast_ok(
        engine, instance, "spell:identify",
        declarations=_declaration("object", "ring"),
    )
    second_id = field._of_type(events2, REQUESTED_EVENT)[0]["adjudication_id"]
    blank = _answer(engine, instance, second_id)
    assert blank["ok"] is True
    field._apply(engine, instance, blank)
    assert _record(instance, second_id)["text"] == ""


def test_gm_can_answer_casts_made_by_another_player(bundle, runtime, wizard) -> None:
    engine, instance = field._setup(bundle, wizard, uid="hero")
    resolved, events = _cast_ok(
        engine, instance, "spell:identify",
        declarations=_declaration("object", "locket"),
        submitted_by="hero", actor_id="player:hero",
    )
    adjudication_id = field._of_type(events, REQUESTED_EVENT)[0]["adjudication_id"]
    assert _record(instance, adjudication_id)["actor_id"] == "player:hero"
    reply = _answer(engine, instance, adjudication_id, text="A locket.", submitted_by="gm")
    assert reply["ok"] is True, reply
    field._apply(engine, instance, reply)
    assert _record(instance, adjudication_id)["text"] == "A locket."


# ---------------------------------------------------------------------------
# capacity / projections
# ---------------------------------------------------------------------------


def test_pending_cap_and_resolved_retention() -> None:
    snapshot: dict[str, Any] = {"ruleset_state": {}}
    for index in range(MAX_PENDING):
        assert reduce_adjudication_event(snapshot, {
            "type": REQUESTED_EVENT,
            "adjudication_id": f"sa_p{index}",
            "actor_id": "player:gm",
            "spell_ref": "spell:identify",
            "slot_level": 1,
            "auto_facts": [],
            "material_check": "ok",
            "created_at_minute": index,
        }) is True
    with pytest.raises(EventBatchError):
        reduce_adjudication_event(snapshot, {
            "type": REQUESTED_EVENT,
            "adjudication_id": "sa_overflow",
            "actor_id": "player:gm",
            "spell_ref": "spell:identify",
            "slot_level": 1,
            "auto_facts": [],
            "material_check": "ok",
            "created_at_minute": 99,
        })
    for index in range(MAX_RESOLVED + 2):
        reduce_adjudication_event(snapshot, {
            "type": RESOLVED_EVENT,
            "adjudication_id": f"sa_p{index}",
            "text": f"answer {index}",
            "resolved_at_minute": index + 1,
        })
    records = snapshot["ruleset_state"]["adjudications"]
    resolved_ids = [
        key for key, value in records.items()
        if value["status"] == "resolved"
    ]
    assert len(resolved_ids) == MAX_RESOLVED
    assert "sa_p0" not in records and "sa_p1" not in records
    assert "sa_p2" in records
    # Replaying a resolved event or the original request does not overwrite.
    reduce_adjudication_event(snapshot, {
        "type": RESOLVED_EVENT,
        "adjudication_id": "sa_p2",
        "text": "forged",
        "resolved_at_minute": 999,
    })
    assert records["sa_p2"]["text"] == "answer 2"
    reduce_adjudication_event(snapshot, {
        "type": REQUESTED_EVENT,
        "adjudication_id": "sa_p2",
        "actor_id": "player:gm",
        "spell_ref": "spell:identify",
        "slot_level": 1,
        "auto_facts": [],
        "material_check": "ok",
        "created_at_minute": 1,
    })
    assert records["sa_p2"]["status"] == "resolved"


def test_views_hide_gm_briefing_from_players_and_attach(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard, uid="hero")
    _resolved, events = _cast_ok(
        engine, instance, "spell:identify",
        declarations=_declaration("object", "locket"),
        submitted_by="hero", actor_id="player:hero",
    )
    adjudication_id = field._of_type(events, REQUESTED_EVENT)[0]["adjudication_id"]
    state = field._state(instance)
    gm_items = adjudications_view(
        state, bundle, engine.spells, viewer_id="gm", viewer_is_gm=True,
    )
    assert len(gm_items) == 1
    gm_item = gm_items[0]
    assert gm_item["adjudication_id"] == adjudication_id
    assert gm_item["description"]
    assert gm_item["hint"]
    assert gm_item["material_check"] == "needs_gm"
    assert gm_item["actions"]["resolve"] == {
        "type": RESOLVE_INTENT_TYPE, "adjudication_id": adjudication_id,
    }
    owner_items = adjudications_view(
        state, bundle, engine.spells, viewer_id="hero", viewer_is_gm=False,
    )
    assert len(owner_items) == 1
    owner = owner_items[0]
    assert owner["description"]
    assert "hint" not in owner and "material_check" not in owner and "actions" not in owner
    assert adjudications_view(
        state, bundle, engine.spells, viewer_id="someone_else", viewer_is_gm=False,
    ) == []

    reply = _answer(engine, instance, adjudication_id, text="A locket.")
    assert reply["ok"] is True
    field._apply(engine, instance, reply)
    state = field._state(instance)
    gm_after = adjudications_view(
        state, bundle, engine.spells, viewer_id="gm", viewer_is_gm=True,
    )[0]
    assert gm_after["status"] == "resolved"
    assert "actions" not in gm_after and "hint" not in gm_after
    owner_after = adjudications_view(
        state, bundle, engine.spells, viewer_id="hero", viewer_is_gm=False,
    )[0]
    assert owner_after["text"] == "A locket."
    assert owner_after["status"] == "resolved"

    view: dict[str, Any] = {}
    attach_gameplay_views(
        view, state, bundle, engine.spells, viewer_id="hero", viewer_is_gm=False,
    )
    assert "scene_facts" in view and view["adjudications"][0]["text"] == "A locket."


def test_alarm_is_gm_text_only_ritual_cast(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    missing = _cast(engine, instance, "spell:alarm", ritual=True, declarations=None)
    assert missing["ok"] is False
    assert missing["code"] == "adjudication_declarations_required"
    resolved, events = _cast_ok(
        engine, instance, "spell:alarm", ritual=True,
        declarations=_declaration("place", "north door"),
    )
    assert resolved["time_cost_seconds"] == 60 + 600
    assert field._of_type(events, "dnd2024.scene.fact_set") == []
    assert field._of_type(events, "dnd2024.long_effect.applied") == []
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["ritual"] is True
    assert requested["declarations"][0]["label"] == "north door"
    assert requested["material_check"] == "ok"


# ---------------------------------------------------------------------------
# review fixes: scene targeting, holders, privacy, concentration cleanup
# ---------------------------------------------------------------------------


def test_light_lands_in_the_active_scene_and_repeated_casts_stay_distinct(
    bundle, wizard,
) -> None:
    engine, instance = field._setup(bundle, wizard)
    scene_intent = {
        "intent_id": "scene-crypt",
        "type": "scene.fact.set",
        "expected_version": field._version(instance),
        "submitted_by": "gm",
        "scene_id": "crypt_hall", "label": "Crypt Hall",
        "fact": {"kind": "ambient_light", "level": "dim"},
    }
    scene_resolved = field._resolve(engine, instance, scene_intent)
    field._apply(engine, instance, scene_resolved)

    first, first_events = _cast_ok(
        engine, instance, "spell:light",
        declarations=_declaration("object", "first torch"),
    )
    second, second_events = _cast_ok(
        engine, instance, "spell:light",
        declarations=_declaration("object", "second torch"),
    )
    state = field._state(instance)
    assert state["scenes"]["crypt_hall"]["active"] is True
    assert "current" not in state["scenes"]
    lights = state["scenes"]["crypt_hall"]["facts"]["light_sources"]
    first_fact = field._of_type(first_events, "dnd2024.scene.fact_set")[0]
    second_fact = field._of_type(second_events, "dnd2024.scene.fact_set")[0]
    assert first_fact["scene_id"] == "crypt_hall"
    assert second_fact["scene_id"] == "crypt_hall"
    assert first_fact["fact_id"] != second_fact["fact_id"]
    assert set(lights) == {first_fact["fact_id"], second_fact["fact_id"]}
    assert first_fact["fact_id"].startswith("light.sa_")
    assert state["scenes"]["crypt_hall"]["facts"]["ambient_light"]["level"] == "dim"
    assert first is not None and second is not None


def test_long_effect_holders_must_be_player_characters() -> None:
    from types import SimpleNamespace

    from src.rulesets.dnd2024.field.adjudications import (
        AdjudicationRefusal,
        validate_adjudication_holders,
    )

    instance = SimpleNamespace(players={"gm": {}})
    entry = {
        "parts": [{"kind": "auto_fact", "slot": "caster.long_effect", "target": "caster"}],
    }
    validate_adjudication_holders(
        instance, entry, actor_id="player:gm", target_ids=[],
    )
    with pytest.raises(AdjudicationRefusal) as refused:
        validate_adjudication_holders(
            instance, entry, actor_id="companion:wolf1", target_ids=[],
        )
    assert refused.value.code == "adjudication_long_effect_holder_unsupported"

    target_entry = {
        "parts": [{"kind": "auto_fact", "slot": "target.long_effect", "target": "declared"}],
    }
    with pytest.raises(AdjudicationRefusal) as refused_target:
        validate_adjudication_holders(
            instance, target_entry, actor_id="player:gm",
            target_ids=["companion:wolf1"],
        )
    assert refused_target.value.code == "adjudication_long_effect_holder_unsupported"
    with pytest.raises(AdjudicationRefusal):
        validate_adjudication_holders(
            instance, target_entry, actor_id="player:gm",
            target_ids=["player:nobody"],
        )
    validate_adjudication_holders(
        instance, target_entry, actor_id="player:gm", target_ids=["player:gm"],
    )


def test_breaking_concentration_removes_adjudication_long_effect(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    _resolved, events = _cast_ok(engine, instance, "spell:pass_without_trace")
    assert field._of_type(events, "dnd2024.long_effect.applied")
    assert _canonical_effects(instance), "the long effect should be stored on the caster"

    _next_resolved, next_events = _cast_ok(engine, instance, "spell:detect_magic")
    assert field._of_type(next_events, "dnd2024.concentration.ended")
    assert _canonical_effects(instance) == {}
    concentration = field._canonical(instance)["spellcasting"]["class"]["concentration"]
    assert concentration["spell_ref"] == "spell:detect_magic"


def _canonical_effects(instance: Any) -> dict[str, Any]:
    return dict(field._canonical(instance).get("long_effects") or {})


def test_public_intent_result_redacts_adjudication_privacy(bundle, wizard) -> None:
    from src.rulesets.dnd2024.combat.visibility import public_intent_result

    engine, instance = field._setup(bundle, wizard, uid="hero")
    resolved, events = _cast_ok(
        engine, instance, "spell:identify",
        declarations=_declaration("object", "locket"),
        submitted_by="hero", actor_id="player:hero",
    )
    assert field._of_type(events, REQUESTED_EVENT)[0]["material_check"] == "needs_gm"

    own = public_intent_result(
        deepcopy(resolved), viewer_id="hero", viewer_is_gm=False,
    )
    own_events = field._of_type(own["event_batch"]["events"], REQUESTED_EVENT)
    assert len(own_events) == 1
    assert "material_check" not in own_events[0]
    assert own_events[0]["declarations"][0]["label"] == "locket"

    other = public_intent_result(
        deepcopy(resolved), viewer_id="someone_else", viewer_is_gm=False,
    )
    assert field._of_type(other["event_batch"]["events"], REQUESTED_EVENT) == []
    gm = public_intent_result(deepcopy(resolved), viewer_id="gm", viewer_is_gm=True)
    assert field._of_type(gm["event_batch"]["events"], REQUESTED_EVENT)[0][
        "material_check"
    ] == "needs_gm"

    answer = _answer(engine, instance, own_events[0]["adjudication_id"], text="A locket.")
    assert answer["ok"] is True, answer
    answer_events = answer["event_batch"]["events"]
    own_answer = public_intent_result(
        deepcopy(answer), viewer_id="hero", viewer_is_gm=False,
    )
    assert field._of_type(own_answer["event_batch"]["events"], RESOLVED_EVENT)
    other_answer = public_intent_result(
        deepcopy(answer), viewer_id="someone_else", viewer_is_gm=False,
    )
    assert field._of_type(other_answer["event_batch"]["events"], RESOLVED_EVENT) == []
    assert any(event.get("type") == RESOLVED_EVENT for event in answer_events)


def test_empty_gm_uid_cannot_resolve_an_adjudication() -> None:
    from types import SimpleNamespace

    from src.rulesets.dnd2024.field.adjudications import (
        AdjudicationRefusal,
        validate_adjudication_resolve,
    )

    instance = SimpleNamespace(gm_uid="")
    intent = {
        "intent_id": "resolve-empty-gm", "expected_version": 0,
        "submitted_by": "", "adjudication_id": "sa_any",
    }
    with pytest.raises(AdjudicationRefusal) as refused:
        validate_adjudication_resolve(
            instance, {"version": 0, "adjudications": {}}, intent,
        )
    assert refused.value.code == "adjudication_gm_only"
