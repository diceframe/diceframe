"""Narrative spells: contract, explicit entry, two-stage settlement and facts.

Batch 1 (10 SRD spells) is declared in ``content/spell_narratives``; it
replaces the old undeclared catch-all.  Reserve is free, only a GM
confirmation spends resources / moves the clock / writes facts, and a
rejection is free.  These tests pin the contract, every refusal code and the
ten end-to-end flows.
"""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from dnd2024_monk_common import SequenceRng
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.field import narratives as narrative_rules
from src.rulesets.dnd2024.field.engine import RITUAL_SURCHARGE_SECONDS
from src.rulesets.dnd2024.field.expiry import minutes_for_narrative
from src.rulesets.dnd2024.field.facts_read import check_suggestions
from src.rulesets.dnd2024.field.long_effects_view import project_long_effects
from src.rulesets.dnd2024.field.scope import (
    FIELD,
    SPELL_NOT_DECLARED_FOR_FIELD,
    UNSUPPORTED,
    classify,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.narratives import (
    NarrativeConfigError,
    narrative_entry,
    narrative_spell_ids,
    validate_narrative_entry,
)
from src.rulesets.dnd2024.timeunits import action_clock_advance_minutes

import test_dnd2024_field_actions as field

ROOT = Path(__file__).resolve().parents[2]
CONTENT = ROOT / "templates" / "rulesets" / "dnd2024_srd" / "content"
BATCH = {
    "light", "continual_flame", "alarm", "identify", "arcane_lock",
    "detect_magic", "find_the_path", "disguise_self", "pass_without_trace",
    "tiny_hut",
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    loaded = runtime.load_bundle("en")
    loaded.entities["item"].setdefault("potion_of_healing", deepcopy(field.POTION_DEFINITION))
    return loaded


@pytest.fixture(scope="module")
def catalog():
    return json.loads((CONTENT / "spell_catalogs" / "srd_spells.json").read_text(encoding="utf-8"))


def _prepared(sheet: dict, *refs: str) -> dict:
    copied = deepcopy(sheet)
    block = copied["ruleset_character"]["spellcasting"]["class"]
    prepared = block.setdefault("prepared_spell_refs", [])
    for ref in refs:
        if ref not in prepared:
            prepared.append(ref)
        spellbook = block.setdefault("spellbook_refs", [])
        if ref not in spellbook:
            spellbook.append(ref)
    return copied


def _intent_for(instance, *, actor_id: str, submitted_by: str, **fields):
    version = field._version(instance)
    return {
        "intent_id": f"narr-{actor_id}-{version}-{len(fields)}",
        "type": "cast_spell",
        "expected_version": version,
        "submitted_by": submitted_by,
        "actor_id": actor_id,
        **fields,
    }


def _reserve_raw(engine, instance, intent):
    return engine.resolve_intent(instance, intent, SequenceRng([]))


def _apply_ok(engine, instance, resolved):
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _reservation(instance, reservation_id: str):
    return ruleset_runtime.state(instance)["reservations"][reservation_id]


# ---------------------------------------------------------------------------
# Contract and explicit entry
# ---------------------------------------------------------------------------


def test_bundle_ships_ten_narrative_entries_that_pass_validation(
    runtime: Dnd2024Runtime, catalog,
) -> None:
    spell_ids = frozenset(row["id"] for row in catalog["spells"])
    for locale in ("en", "zh-CN"):
        loaded = runtime.load_bundle(locale)
        assert narrative_spell_ids(loaded) == BATCH
        for spell_id in sorted(BATCH):
            entry = narrative_entry(loaded, spell_id)
            assert entry is not None
            validate_narrative_entry(entry, spell_ids)
            assert entry["hint"]
    zh = narrative_entry(runtime.load_bundle("zh-CN"), "light")
    assert zh is not None and "光源" in zh["hint"]
    assert "GM hint" in narrative_entry(runtime.load_bundle("en"), "light")["hint"]
    assert len(loaded.list("spell_catalog")) == 1


def test_invalid_narrative_entry_is_refused(bundle, catalog) -> None:
    spell_ids = frozenset(row["id"] for row in catalog["spells"])
    light = narrative_entry(bundle, "light")
    assert light is not None

    def refused(mutator) -> str:
        entry = deepcopy(light)
        mutator(entry)
        with pytest.raises(NarrativeConfigError) as excinfo:
            validate_narrative_entry(entry, spell_ids)
        return str(excinfo.value)

    assert "unknown field" in refused(lambda e: e.update(extra=1))
    assert "spell must equal id" in refused(lambda e: e.update(spell="continual_flame"))
    assert "not in the spell catalog" in refused(lambda e: e.update(id="nope", spell="nope"))
    assert "hint" in refused(lambda e: e.update(hint=""))
    assert "targets" in refused(lambda e: e.update(targets={"kind": "self", "required": True, "max": 1}))
    assert "label" in refused(
        lambda e: e["auto_facts"][0]["value"].update(label="")
    )
    assert "unknown auto_facts slot" in refused(
        lambda e: e.update(auto_facts=[{"slot": "scene.weather", "target": "scene",
                                        "id": "rain", "value": {"level": "bright"}}])
    )
    assert "spell_ref" in refused(
        lambda e: e["auto_facts"][0]["value"].update(spell_ref="spell:light")
    )
    assert "eval" in refused(lambda e: e["auto_facts"][0]["value"].update(eval="x"))


def test_shipped_narrative_data_has_no_reference_keys() -> None:
    folder = CONTENT / "spell_narratives"
    files = sorted(folder.glob("*.json"))
    assert {p.stem for p in files} == BATCH
    for path in files:
        raw = path.read_text(encoding="utf-8")

        def walk(value, where: str) -> None:
            if isinstance(value, dict):
                for key, item in value.items():
                    if key != "source_ref":
                        assert not key.endswith("_ref") and not key.endswith("_refs"), (
                            path.name, where, key,
                        )
                    walk(item, f"{where}.{key}")
            elif isinstance(value, list):
                for item in value:
                    walk(item, where)

        walk(json.loads(raw), path.stem)


def test_scope_requires_declared_narrative_and_refuses_undeclared(bundle) -> None:
    effects = {}
    spells = {"spell:light": {"casting_time": "Action"},
              "spell:message": {"casting_time": "Action"}}
    declared = classify(
        {"type": "cast_spell", "spell_ref": "spell:light"}, spell_effects=effects,
        spells=spells, capabilities={}, narrative_spells=narrative_spell_ids(bundle),
    )
    assert declared.kind == FIELD and declared.reason == "spell_narrative"
    unknown = classify(
        {"type": "cast_spell", "spell_ref": "spell:message"}, spell_effects=effects,
        spells=spells, capabilities={}, narrative_spells=narrative_spell_ids(bundle),
    )
    assert unknown.kind == UNSUPPORTED
    assert unknown.code == SPELL_NOT_DECLARED_FOR_FIELD
    # The default is the empty set: a caller that forgets fails closed.
    failed_closed = classify(
        {"type": "cast_spell", "spell_ref": "spell:light"}, spell_effects=effects,
        spells=spells, capabilities={},
    )
    assert failed_closed.kind == UNSUPPORTED
    assert failed_closed.code == SPELL_NOT_DECLARED_FOR_FIELD


def test_availability_lists_only_directory_narratives(bundle) -> None:
    sheet = _prepared(
        field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True),
    )
    engine, instance = field._setup(bundle, sheet)
    actions = engine.available_intents(instance, "gm")
    rows = [
        row for action in actions if action["type"] == "cast_spell"
        for row in action["spells"] if row.get("mode") == "narrative"
    ]
    by_ref = {row["spell_ref"]: row for row in rows}
    assert set(by_ref) == {"spell:light", "spell:detect_magic", "spell:alarm"}
    assert by_ref["spell:light"]["narrative"] is True
    assert by_ref["spell:light"]["target_kind"] == "object"
    assert by_ref["spell:light"]["required_targets"] is True
    assert by_ref["spell:detect_magic"]["target_kind"] == "self"
    assert by_ref["spell:detect_magic"]["required_targets"] is False


# ---------------------------------------------------------------------------
# Reserve: free, declarations, material, no concentration conflict
# ---------------------------------------------------------------------------


def test_reserve_light_is_free_and_returns_auto_facts_snapshot(bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet)
    before_slots = deepcopy(field._canonical(instance)["spellcasting"]["class"]["slots_current"])
    now = field._clock(instance)

    reserve, events, record = field._reserve(
        engine, instance, spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "cave wall"}],
    )

    assert reserve["time_cost_seconds"] is None
    assert [event["type"] for event in events] == [
        "intent.submitted", "dnd2024.spell.narrative_reserved",
    ]
    assert field._of_type(events, "dnd2024.spell.cast") == []
    assert field._of_type(events, "dnd2024.spell.slot_spent") == []
    assert field._canonical(instance)["spellcasting"]["class"]["slots_current"] == before_slots
    assert record["status"] == "pending"
    assert record["created_at_minute"] == now
    assert record["material_check"] == "ok"
    snapshot = record["auto_facts"]
    assert set(snapshot) == {"catalog", "character", "clock", "declaration", "defaults", "sources"}
    assert snapshot["catalog"]["spell_ref"] == "spell:light"
    assert snapshot["clock"] == {"minute": now}
    assert snapshot["declaration"]["targets"][0]["label"] == "cave wall"
    assert snapshot["declaration"]["scene"] == "current"
    fact = snapshot["defaults"][0]
    assert fact["slot"] == "scene.light_sources"
    assert fact["value"]["radius_ft"] == 20 and fact["value"]["duration_from"] == "catalog"
    assert fact["value"]["ref"] == "spell:light"
    assert fact["value"]["label"] == "Light"
    assert fact["source"] == "declaration"
    assert snapshot["sources"]["catalog"] == "srd_spells"
    assert _reservation(instance, record["reservation_id"])["status"] == "pending"


def test_reserve_declarations_are_required_and_forbidden_by_target_kind(bundle) -> None:
    sheet = _prepared(
        field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True),
        "spell:alarm",
    )
    engine, instance = field._setup(bundle, sheet)

    missing = field._resolve(engine, instance, field._intent(
        instance, "cast_spell", spell_ref="spell:alarm", slot_level=0,
        ritual=True, narrative_stage="reserve",
    ))
    assert missing["code"] == "narrative_declarations_required"

    self_bad = field._resolve(engine, instance, field._intent(
        instance, "cast_spell", spell_ref="spell:detect_magic", slot_level=1,
        narrative_stage="reserve",
        declarations=[{"kind": "object", "label": "a wand"}],
    ))
    assert self_bad["code"] == "narrative_declarations_not_allowed"

    bad_ref = field._resolve(engine, instance, field._intent(
        instance, "cast_spell", spell_ref="spell:alarm", slot_level=0,
        ritual=True, narrative_stage="reserve",
        declarations=[{"kind": "object", "label": ""}],
    ))
    assert bad_ref["code"] == "declaration_ref_invalid"

    stage_missing = field._resolve(engine, instance, field._intent(
        instance, "cast_spell", spell_ref="spell:alarm", slot_level=0,
        ritual=True, declarations=[{"kind": "place", "label": "cave mouth"}],
    ))
    assert stage_missing["code"] == "narrative_stage_required"


def test_reserve_ignores_an_existing_concentration(bundle) -> None:
    sheet = _prepared(
        field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True),
        "spell:alarm",
    )
    engine, instance = field._setup(bundle, sheet)
    field._narrative_cast(engine, instance, spell_ref="spell:detect_magic", slot_level=1)
    holder_before = deepcopy(
        field._canonical(instance)["spellcasting"]["class"]["concentration"],
    )

    reserve, _, record = field._reserve(
        engine, instance, spell_ref="spell:alarm", slot_level=0, ritual=True,
        declarations=[{"kind": "place", "label": "cave mouth"}],
    )

    assert reserve["reservation"]["reservation_id"] == record["reservation_id"]
    assert field._canonical(instance)["spellcasting"]["class"]["concentration"] == holder_before


# ---------------------------------------------------------------------------
# GM confirmation / rejection
# ---------------------------------------------------------------------------


def test_confirm_is_gm_only_and_gm_may_confirm_for_a_player(bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet, uid="p1")

    reserve = _reserve_raw(engine, instance, _intent_for(
        instance, actor_id="player:p1", submitted_by="p1",
        spell_ref="spell:light", slot_level=0, narrative_stage="reserve",
        declarations=[{"kind": "object", "label": "a lantern"}],
    ))
    reserve_events = _apply_ok(engine, instance, reserve)
    record = next(e for e in reserve_events if e["type"] == "dnd2024.spell.narrative_reserved")

    not_gm = _reserve_raw(engine, instance, _intent_for(
        instance, actor_id="player:p1", submitted_by="p1",
        spell_ref="spell:light", slot_level=0, narrative_stage="confirm",
        reservation_id=record["reservation_id"],
    ))
    assert not_gm["ok"] is False and not_gm["code"] == "narrative_gm_only"

    wrong_spell = _reserve_raw(engine, instance, _intent_for(
        instance, actor_id="player:p1", submitted_by="gm",
        spell_ref="spell:alarm", slot_level=0, narrative_stage="confirm",
        reservation_id=record["reservation_id"],
    ))
    assert wrong_spell["ok"] is False and wrong_spell["code"] == "reservation_mismatch"

    confirm = _reserve_raw(engine, instance, _intent_for(
        instance, actor_id="player:p1", submitted_by="gm",
        spell_ref="spell:light", slot_level=0, narrative_stage="confirm",
        reservation_id=record["reservation_id"],
    ))
    events = _apply_ok(engine, instance, confirm)
    assert _reservation(instance, record["reservation_id"])["status"] == "confirmed"
    cache = [
        event["value"] for event in events if event["type"] == "dnd2024.scene.fact_set"
    ]
    assert cache and cache[0]["id"] == "light"


def test_confirm_records_deviations_without_rewriting_the_snapshot(bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet)
    now = field._clock(instance)
    reserve, _, record = field._reserve(
        engine, instance, spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "cave wall"}],
    )
    confirmed_value = {
        "label": "Light", "radius_ft": 30, "level": "bright",
        "ref": "spell:light", "duration_from": "catalog",
    }
    confirm = field._confirm(
        engine, instance, record,
        confirmed_facts=[{
            "slot": "scene.light_sources", "target": "declared",
            "id": "light", "value": confirmed_value,
        }],
    )
    events = field._apply(engine, instance, confirm)

    assert [event["type"] for event in events] == [
        "intent.submitted",
        "dnd2024.spell.narrative_confirmed",
        "dnd2024.spell.cast",
        "dnd2024.spell.narrative",
        "dnd2024.scene.fact_set",
    ]
    confirmed = next(e for e in events if e["type"] == "dnd2024.spell.narrative_confirmed")
    assert confirmed["deviations"] == [{
        "path": "defaults[0].value.radius_ft", "default": 20, "confirmed": 30,
    }]
    fact = next(e for e in events if e["type"] == "dnd2024.scene.fact_set")
    assert fact["value"]["radius_ft"] == 30
    assert fact["value"]["expires_at_minute"] == now + 60
    stored = _reservation(instance, record["reservation_id"])
    assert stored["status"] == "confirmed"
    assert stored["deviations"] == confirmed["deviations"]
    assert stored["auto_facts"]["defaults"][0]["value"]["radius_ft"] == 20
    assert stored["confirmed_facts"][0]["value"]["radius_ft"] == 30


def test_confirm_and_reject_are_single_use_and_zero_cost_on_reject(bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet)
    before_slots = deepcopy(field._canonical(instance)["spellcasting"]["class"]["slots_current"])
    _, _, record = field._reserve(
        engine, instance, spell_ref="spell:detect_magic", slot_level=1,
    )

    reject = field._confirm(
        engine, instance, record, narrative_stage="reject", reason="not now",
    )
    assert reject["ok"] is True, reject
    rejected = _apply_ok(engine, instance, reject)
    assert [e["type"] for e in rejected] == [
        "intent.submitted", "dnd2024.spell.narrative_rejected",
    ]
    stored = _reservation(instance, record["reservation_id"])
    assert stored["status"] == "rejected" and stored["reason"] == "not now"
    assert field._of_type(rejected, "dnd2024.spell.cast") == []
    assert field._canonical(instance)["spellcasting"]["class"]["slots_current"] == before_slots

    again = field._confirm(engine, instance, record)
    assert again["ok"] is False and again["code"] == "reservation_not_pending"

    _, _, second = field._reserve(
        engine, instance, spell_ref="spell:detect_magic", slot_level=1,
    )
    first = field._confirm(engine, instance, second)
    field._apply(engine, instance, first)
    twice = field._confirm(engine, instance, second)
    assert twice["ok"] is False and twice["code"] == "reservation_not_pending"
    assert _reservation(instance, second["reservation_id"])["status"] == "confirmed"


def test_reject_only_from_gm_and_valid_reason(bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet, uid="p1")
    reserve = _reserve_raw(engine, instance, _intent_for(
        instance, actor_id="player:p1", submitted_by="p1",
        spell_ref="spell:light", slot_level=0, narrative_stage="reserve",
        declarations=[{"kind": "object", "label": "a lamp"}],
    ))
    events = _apply_ok(engine, instance, reserve)
    record = next(e for e in events if e["type"] == "dnd2024.spell.narrative_reserved")
    player_reject = _reserve_raw(engine, instance, _intent_for(
        instance, actor_id="player:p1", submitted_by="p1",
        spell_ref="spell:light", slot_level=0, narrative_stage="reject",
        reservation_id=record["reservation_id"],
    ))
    assert player_reject["ok"] is False and player_reject["code"] == "narrative_gm_only"
    long_reason = _reserve_raw(engine, instance, _intent_for(
        instance, actor_id="player:p1", submitted_by="gm",
        spell_ref="spell:light", slot_level=0, narrative_stage="reject",
        reservation_id=record["reservation_id"], reason="x" * 201,
    ))
    assert long_reason["ok"] is False and long_reason["code"] == "narrative_reason_invalid"
    missing = _reserve_raw(engine, instance, _intent_for(
        instance, actor_id="player:p1", submitted_by="gm",
        spell_ref="spell:light", slot_level=0, narrative_stage="reject",
        reservation_id="nr_0000000000000000",
    ))
    assert missing["ok"] is False and missing["code"] == "reservation_missing"


# ---------------------------------------------------------------------------
# Material check
# ---------------------------------------------------------------------------


def test_material_check_needs_gm_for_priced_or_missing_focus(bundle) -> None:
    runtime = Dnd2024Runtime()
    engine_for_sheet = field.spellbook._wizard_sheet(runtime, level=5, prepared=True)
    plain = deepcopy(engine_for_sheet)
    equipment = plain["ruleset_character"]["equipment"]
    equipment["items"] = []
    equipment["item_refs"] = []
    plain["inventory"] = []
    plain["equipment"] = []

    engine, instance = field._setup(bundle, plain)
    _, _, light = field._reserve(
        engine, instance, spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "a pebble"}],
    )
    assert light["material_check"] == "needs_gm"
    refused = field._confirm(engine, instance, light, material_confirmed=False)
    assert refused["ok"] is False and refused["code"] == "material_not_confirmed"
    assert field._confirm(engine, instance, light)["ok"] is True

    identified = _prepared(plain, "spell:identify")
    engine2, instance2 = field._setup(bundle, identified)
    _, _, identify = field._reserve(
        engine2, instance2, spell_ref="spell:identify", slot_level=1,
        declarations=[{"kind": "object", "label": "a strange idol"}],
    )
    assert identify["material_check"] == "needs_gm"
    assert field._confirm(engine2, instance2, identify, material_confirmed=False)["ok"] is False
    confirmed = field._confirm(engine2, instance2, identify)
    assert confirmed["ok"] is True
    events = field._apply(engine2, instance2, confirmed)
    assert next(e for e in events if e["type"] == "dnd2024.spell.narrative_confirmed")["material_confirmed"] is True

    engine3, instance3 = field._setup(bundle, engine_for_sheet)
    _, _, detect = field._reserve(
        engine3, instance3, spell_ref="spell:detect_magic", slot_level=1,
    )
    assert detect["material_check"] == "ok"
    ok = field._confirm(engine3, instance3, detect, material_confirmed=False)
    assert ok["ok"] is True


# ---------------------------------------------------------------------------
# Facts: scene light / long effects / concentration
# ---------------------------------------------------------------------------


def _scene_dark(engine, instance) -> list[dict]:
    version = field._version(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"scene-dark-{version}", "type": "scene.fact.set",
        "expected_version": version, "submitted_by": "gm", "scene_id": "current",
        "fact": {"kind": "ambient_light", "level": "dark"},
    }, SequenceRng([]))
    return _apply_ok(engine, instance, resolved)


def test_light_writes_scene_light_and_clears_darkness_suggestion(bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet)
    _scene_dark(engine, instance)
    facts = ruleset_runtime.state(instance)["scenes"]["current"]["facts"]
    assert check_suggestions(facts, observers=["player:gm"]) == [{
        "label": "darkness (no light source)", "mode": "disadvantage",
    }]
    now = field._clock(instance)

    _, events = field._narrative_cast(
        engine, instance, spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "cave wall"}],
    )

    fact_event = next(e for e in events if e["type"] == "dnd2024.scene.fact_set")
    assert fact_event["fact_kind"] == "light_sources"
    assert fact_event["fact_id"] == "light"
    assert fact_event["visibility"] == "public"
    value = fact_event["value"]
    assert value == {
        "id": "light", "radius_ft": 20, "level": "bright", "label": "Light",
        "ref": "spell:light", "expires_at_minute": now + 60, "visibility": "public",
    }
    facts = ruleset_runtime.state(instance)["scenes"]["current"]["facts"]
    assert check_suggestions(facts, observers=["player:gm"]) == []
    assert facts["light_sources"]["light"]["radius_ft"] == 20


def test_continual_flame_writes_a_permanent_light_source(bundle) -> None:
    runtime = Dnd2024Runtime()
    sheet = _prepared(
        field.spellbook._wizard_sheet(runtime, level=5, prepared=True),
        "spell:continual_flame",
    )
    engine, instance = field._setup(bundle, sheet)
    _, events = field._narrative_cast(
        engine, instance, spell_ref="spell:continual_flame", slot_level=2,
        declarations=[{"kind": "object", "label": "a bronze brazier"}],
    )
    fact_event = next(e for e in events if e["type"] == "dnd2024.scene.fact_set")
    assert fact_event["fact_kind"] == "light_sources"
    assert "expires_at_minute" not in fact_event["value"]
    assert fact_event["value"]["ref"] == "spell:continual_flame"
    assert ruleset_runtime.state(instance)["scenes"]["current"]["facts"]["light_sources"][
        "continual_flame"
    ]["radius_ft"] == 20


def test_concentration_durations_use_the_catalog_and_old_focus_ends(bundle) -> None:
    runtime = Dnd2024Runtime()
    sheet = _prepared(
        field.spellbook._wizard_sheet(runtime, level=11, prepared=True),
        "spell:pass_without_trace", "spell:find_the_path",
    )
    engine, instance = field._setup(bundle, sheet)
    now = field._clock(instance)
    _, events = field._narrative_cast(
        engine, instance, spell_ref="spell:detect_magic", slot_level=1,
    )
    started = field._of_type(events, "dnd2024.concentration.started")
    assert started and started[0]["expires_at_minute"] == now + 10

    _, events2 = field._narrative_cast(
        engine, instance, spell_ref="spell:pass_without_trace", slot_level=2,
    )
    assert any(
        e["type"] == "dnd2024.concentration.ended"
        and e["reason"] == "new_concentration_spell" for e in events2
    )
    started = field._of_type(events2, "dnd2024.concentration.started")
    assert started[0]["expires_at_minute"] == now + 60

    confirm, events3 = field._narrative_cast(
        engine, instance, spell_ref="spell:find_the_path", slot_level=6,
    )
    offset = action_clock_advance_minutes(confirm["time_cost_seconds"])
    started = field._of_type(events3, "dnd2024.concentration.started")
    assert started[0]["expires_at_minute"] == now + offset + 1440
    assert minutes_for_narrative(engine.spells.get("spell:find_the_path")) == 1440


def test_disguise_self_writes_a_one_hour_caster_long_effect(bundle) -> None:
    runtime = Dnd2024Runtime()
    sheet = _prepared(
        field.spellbook._wizard_sheet(runtime, level=5, prepared=True),
        "spell:disguise_self",
    )
    engine, instance = field._setup(bundle, sheet)
    now = field._clock(instance)
    _, events = field._narrative_cast(
        engine, instance, spell_ref="spell:disguise_self", slot_level=1,
    )
    applied = next(e for e in events if e["type"] == "dnd2024.long_effect.applied")
    assert applied["actor_id"] == "player:gm"
    effect = applied["effect"]
    assert effect["expires_at"] == now + 60
    assert effect["kind"] == "spell"
    assert effect["detail"] == {}
    assert effect["source"]["type"] == "spell"
    assert effect["source"]["ref"] == "spell:disguise_self"
    assert effect["source"]["reservation_id"]
    canonical = field._canonical(instance)
    assert applied["effect_id"] in canonical["long_effects"]
    assert project_long_effects(canonical, now + 60, True) == {}


# ---------------------------------------------------------------------------
# End-to-end: all ten spells
# ---------------------------------------------------------------------------


def _batch_cases():
    runtime = Dnd2024Runtime()
    wizard5 = field.spellbook._wizard_sheet(runtime, level=5, prepared=True)
    wizard11 = field.spellbook._wizard_sheet(runtime, level=11, prepared=True)
    return [
        ("light", wizard5, {"slot_level": 0, "declarations": [{"kind": "object", "label": "a stone"}]}),
        ("continual_flame", _prepared(wizard5, "spell:continual_flame"),
         {"slot_level": 2, "declarations": [{"kind": "object", "label": "a shield"}]}),
        ("alarm", _prepared(wizard5, "spell:alarm"),
         {"slot_level": 0, "ritual": True, "declarations": [{"kind": "place", "label": "camp"}]}),
        ("identify", _prepared(wizard5, "spell:identify"),
         {"slot_level": 1, "declarations": [{"kind": "object", "label": "an idol"}]}),
        ("arcane_lock", _prepared(wizard5, "spell:arcane_lock"),
         {"slot_level": 2, "declarations": [{"kind": "object", "label": "a door"}]}),
        ("detect_magic", wizard5, {"slot_level": 1}),
        ("find_the_path", _prepared(wizard11, "spell:find_the_path"), {"slot_level": 6}),
        ("disguise_self", _prepared(wizard5, "spell:disguise_self"), {"slot_level": 1}),
        ("pass_without_trace", _prepared(wizard5, "spell:pass_without_trace"), {"slot_level": 2}),
        ("tiny_hut", _prepared(wizard5, "spell:tiny_hut"),
         {"slot_level": 0, "ritual": True, "declarations": [{"kind": "place", "label": "clearing"}]}),
    ]


@pytest.mark.parametrize("spell_id,sheet,fields", _batch_cases())
def test_batch_e2e_reserve_then_confirm(bundle, spell_id, sheet, fields) -> None:
    engine, instance = field._setup(bundle, sheet)
    spell_ref = f"spell:{spell_id}"
    reserve, reserve_events, record = field._reserve(
        engine, instance, spell_ref=spell_ref, **fields,
    )
    assert reserve["time_cost_seconds"] is None
    assert record["status"] == "pending"
    assert narrative_entry(bundle, spell_id) is not None

    confirmed = field._confirm(engine, instance, record)
    assert confirmed["ok"] is True, confirmed
    events = field._apply(engine, instance, confirmed)
    types = [event["type"] for event in events]
    assert "dnd2024.spell.narrative_confirmed" in types
    assert "dnd2024.spell.cast" in types
    assert "dnd2024.spell.narrative" in types
    assert types.index("dnd2024.spell.narrative_confirmed") < types.index("dnd2024.spell.cast")
    stored = _reservation(instance, record["reservation_id"])
    assert stored["status"] == "confirmed"
    assert stored["confirmed_at_minute"] == field._clock(instance)
    # Neither the spell prose nor the GM hint leaks into state.
    state_text = json.dumps(ruleset_runtime.state(instance), ensure_ascii=False)
    assert narrative_entry(bundle, spell_id)["hint"] not in state_text
    assert str(engine.spells.get(spell_ref)["description"]) not in state_text


def test_narrative_spell_does_not_accept_narrative_fields_when_declared(bundle) -> None:
    sheet = field.healing._cleric_sheet(bundle, 5)
    engine, instance = field._setup(bundle, sheet)
    resolved = field._resolve(engine, instance, field._intent(
        instance, "cast_spell", spell_ref="spell:cure_wounds", slot_level=1,
        target_ids=["player:gm"], narrative_stage="reserve",
    ))
    assert resolved["ok"] is False
    assert resolved["code"] == "narrative_stage_invalid"


# ---------------------------------------------------------------------------
# Gameplay projection: player status vs GM briefing
# ---------------------------------------------------------------------------


def _reserve_for_player(engine, instance, *, uid: str, **fields) -> dict:
    version = field._version(instance)
    intent = {
        "intent_id": f"narr-{uid}-{version}",
        "type": "cast_spell",
        "expected_version": version,
        "submitted_by": uid,
        "actor_id": f"player:{uid}",
        "narrative_stage": "reserve",
        **fields,
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.spell.narrative_reserved"
    )


def test_reservation_projection_hides_gm_briefing_from_players(bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet, uid="ann")
    record = _reserve_for_player(
        engine, instance, uid="ann", spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "a lantern"}],
    )
    state = ruleset_runtime.state(instance)
    lookup = engine.spells.get

    own = narrative_rules.narrative_reservations_view(
        state, bundle, lookup, viewer_id="ann", viewer_is_gm=False,
    )
    assert len(own) == 1
    row = own[0]
    assert row["reservation_id"] == record["reservation_id"]
    assert row["spell_name"] == "Light"
    assert row["status"] == "pending"
    assert row["declarations"][0]["label"] == "a lantern"
    assert row["auto_facts"]["defaults"][0]["value"]["label"] == "Light"
    assert "hint" not in row and "description" not in row and "actions" not in row

    other = narrative_rules.narrative_reservations_view(
        state, bundle, lookup, viewer_id="bob", viewer_is_gm=False,
    )
    assert other == []

    gm = narrative_rules.narrative_reservations_view(
        state, bundle, lookup, viewer_id="gm", viewer_is_gm=True,
    )
    assert len(gm) == 1
    brief = gm[0]
    assert brief["reservation_id"] == record["reservation_id"]
    assert brief["description"].startswith("You touch one Large or smaller object")
    assert "GM hint" in brief["hint"]
    assert brief["casting_time"] == "Action"
    assert brief["range"] == "Touch"
    assert brief["duration"] == "1 hour"
    assert brief["components"] == ["V", "M"]
    assert brief["material_check"] == "ok"
    assert brief["actions"]["confirm"] == {
        "type": "cast_spell", "actor_id": "player:ann", "spell_ref": "spell:light",
        "slot_level": 0, "ritual": False, "narrative_stage": "confirm",
        "reservation_id": record["reservation_id"],
    }
    assert brief["actions"]["reject"]["narrative_stage"] == "reject"


def test_reservation_projection_reflects_confirm_and_reject(bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet, uid="ann")
    record = _reserve_for_player(
        engine, instance, uid="ann", spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "a lantern"}],
    )
    version = field._version(instance)
    confirm = engine.resolve_intent(instance, {
        "intent_id": f"confirm-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": "gm", "actor_id": "player:ann",
        "spell_ref": "spell:light", "slot_level": 0, "ritual": False,
        "narrative_stage": "confirm", "reservation_id": record["reservation_id"],
    }, SequenceRng([]))
    assert confirm["ok"] is True, confirm
    assert engine.apply_batch(instance, confirm["event_batch"])["applied"] is True
    state = ruleset_runtime.state(instance)
    brief = narrative_rules.narrative_reservations_view(
        state, bundle, engine.spells.get, viewer_id="gm", viewer_is_gm=True,
    )[0]
    assert brief["status"] == "confirmed"
    assert "actions" not in brief
    own = narrative_rules.narrative_reservations_view(
        state, bundle, engine.spells.get, viewer_id="ann", viewer_is_gm=False,
    )[0]
    assert own["status"] == "confirmed"

    # Reject another reservation: the reason and status surface to the player.
    second = _reserve_for_player(
        engine, instance, uid="ann", spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "a cup"}],
    )
    # Same intent_id would replay the first reserve; use a fresh version.
    version = field._version(instance)
    reject = engine.resolve_intent(instance, {
        "intent_id": f"reject-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": "gm", "actor_id": "player:ann",
        "spell_ref": "spell:light", "narrative_stage": "reject",
        "reservation_id": second["reservation_id"], "reason": "the lantern is not lit",
    }, SequenceRng([]))
    assert reject["ok"] is True, reject
    assert engine.apply_batch(instance, reject["event_batch"])["applied"] is True
    state = ruleset_runtime.state(instance)
    own_rows = {
        row["reservation_id"]: row for row in narrative_rules.narrative_reservations_view(
            state, bundle, engine.spells.get, viewer_id="ann", viewer_is_gm=False,
        )
    }
    assert own_rows[second["reservation_id"]]["status"] == "rejected"
    assert own_rows[second["reservation_id"]]["reason"] == "the lantern is not lit"


def test_gameplay_view_carries_reservations_for_gm_and_owner(runtime, bundle) -> None:
    sheet = field.spellbook._wizard_sheet(Dnd2024Runtime(), level=5, prepared=True)
    engine, instance = field._setup(bundle, sheet, uid="ann")
    _reserve_for_player(
        engine, instance, uid="ann", spell_ref="spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "a lantern"}],
    )
    gm_view = runtime.gameplay_view(instance, "gm", True)
    assert len(gm_view["narrative_reservations"]) == 1
    gm_row = gm_view["narrative_reservations"][0]
    assert gm_row["description"] and gm_row["hint"]
    own_view = runtime.gameplay_view(instance, "ann", False)
    assert len(own_view["narrative_reservations"]) == 1
    assert "hint" not in own_view["narrative_reservations"][0]
    other_view = runtime.gameplay_view(instance, "bob", False)
    assert other_view["narrative_reservations"] == []
