"""GM-ARB: GM override of an undeclared spell (field only) and its catalogue."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_combat as combat_tests
import test_dnd2024_field_actions as field
import test_dnd2024_spell_adjudications as s1
from src.rulesets.dnd2024.field.override import OVERRIDE_EVENT, MAX_REASON
from src.rulesets.dnd2024.field.scope import (
    FIELD,
    SPELL_NOT_DECLARED_FOR_FIELD,
    UNSUPPORTED,
    classify,
)
from src.rulesets.dnd2024.field.expiry import minutes_for_narrative
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


@pytest.fixture(scope="module")
def wizard(runtime: Dnd2024Runtime) -> dict[str, Any]:
    return s1._wizard_sheet(runtime)


def _override_intent(instance: Any, **fields: Any) -> dict[str, Any]:
    return {
        "intent_id": f"override-{field._version(instance)}-{fields.get('spell_ref', '')}",
        "type": "cast_spell",
        "expected_version": field._version(instance),
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "gm_override": True,
        "reason": "table ruling",
        **fields,
    }


def _cast(
    engine: Any, instance: Any, spell_ref: str, **fields: Any,
) -> dict[str, Any]:
    return field._resolve(
        engine, instance, _override_intent(instance, spell_ref=spell_ref, **fields),
    )


def _undo_declared(bundle: Any) -> set[str]:
    from src.rulesets.dnd2024.field.revive import REVIVE_SEMANTICS

    effects = set(bundle.get("combat_catalog", "srd_combat_core")["spell_effects"])
    revive_spells = {ref.removeprefix("spell:") for ref in REVIVE_SEMANTICS}
    declared = set(effects) | s1.ALL_ADJUDICATION_IDS | revive_spells
    catalog = bundle.get("spell_catalog", "srd_spells")
    return {
        str(row["id"]) for row in catalog["spells"]
        if str(row["id"]) not in declared
    }


def test_scope_routes_gm_override_flag_to_the_validator(runtime, bundle) -> None:
    effects = bundle.get("combat_catalog", "srd_combat_core")["spell_effects"]
    adjudication = s1.ALL_ADJUDICATION_IDS
    spells = runtime._exploration_engine("en").spells

    def decide(fields: dict[str, Any]):
        rules = {"type": "cast_spell", "spell_ref": "spell:zone_of_truth", **fields}
        return classify(
            rules,
            spell_effects=effects, spells=spells,
            capabilities={}, adjudication_spells=frozenset(adjudication),
        )

    plain = decide({})
    assert plain.kind == UNSUPPORTED and plain.code == SPELL_NOT_DECLARED_FOR_FIELD
    flagged = decide({"gm_override": True})
    assert flagged.kind == FIELD and flagged.reason == "spell_override"
    # A malformed flag reaches the validator, which names the refusal code.
    malformed = decide({"gm_override": "yes"})
    assert malformed.kind == FIELD
    # Declared spells recover their own declaration branch, never override.
    assert classify(
        {"type": "cast_spell", "spell_ref": "spell:light", "gm_override": True},
        spell_effects=effects, spells=spells,
        capabilities={}, adjudication_spells=frozenset(adjudication),
    ).reason == "spell_adjudication"


def test_gm_override_pays_the_slot_and_leaves_an_audit_event(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    before = int(field._canonical(instance)["spellcasting"]["class"]["slots_current"]["2"])
    resolved = _cast(
        engine, instance, "spell:zone_of_truth", slot_level=2,
        reason="  table ruling: the cultist's zone  ",
    )
    assert resolved["ok"] is True, resolved
    assert resolved["time_cost_seconds"] == 6
    events = field._apply(engine, instance, resolved)
    after = int(field._canonical(instance)["spellcasting"]["class"]["slots_current"]["2"])
    assert after == before - 1
    cast = field._of_type(events, "dnd2024.spell.cast")
    assert len(cast) == 1
    assert cast[0]["context"] == "field"
    assert cast[0]["spell_ref"] == "spell:zone_of_truth"
    assert cast[0]["slot_level"] == 2
    assert "adjudication_id" not in cast[0]
    audit = field._of_type(events, OVERRIDE_EVENT)
    assert audit == [{
        "type": OVERRIDE_EVENT, "actor_id": "player:gm",
        "spell_ref": "spell:zone_of_truth", "slot_level": 2,
        "target_ids": [], "reason": "table ruling: the cultist's zone",
        "context": "field",
    }]
    assert not field._of_type(events, "dnd2024.scene.fact_set")
    assert not field._of_type(events, "dnd2024.long_effect.applied")
    assert not field._of_type(events, "dnd2024.spell.adjudication.requested")
    assert not (field._state(instance).get("adjudications") or {})


def test_override_exempts_preparation_and_class_route_but_not_slots(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    class_refs = field._canonical(instance)["spellcasting"]["class"].get("class_spell_refs") or []
    assert "spell:zone_of_truth" not in class_refs
    ok = _cast(engine, instance, "spell:zone_of_truth", slot_level=2)
    assert ok["ok"] is True, ok

    # A 5th-level slot does not exist for a level-7 wizard: the slot gate stays.
    short = _cast(
        engine, instance, "spell:geas", slot_level=5,
        submitted_by="gm", actor_id="player:gm",
    )
    assert short["ok"] is False
    assert short["code"] == "INVALID_INTENT"
    assert "slot is not available" in str(short.get("error") or short)

    # Slot level below the spell level is still refused.
    low = _cast(engine, instance, "spell:water_walk", slot_level=2, ritual=False)
    assert low["ok"] is False
    assert "lower than the spell level" in str(low.get("error") or low)


def test_override_is_gm_only_and_needs_a_reason(bundle, wizard) -> None:
    hero_engine, hero_instance = field._setup(
        bundle, wizard, uid="hero", others={"gm": deepcopy(wizard)},
    )
    refused = field._resolve(hero_engine, hero_instance, {
        "intent_id": "override-player", "type": "cast_spell",
        "expected_version": field._version(hero_instance),
        "submitted_by": "hero", "actor_id": "player:hero",
        "spell_ref": "spell:zone_of_truth", "slot_level": 2,
        "gm_override": True, "reason": "not the GM",
    })
    assert refused["ok"] is False
    assert refused["code"] == "only_gm_can_override"

    engine, instance = field._setup(bundle, wizard)
    for reason in (None, "   ", "x" * (MAX_REASON + 1), 7):
        fields: dict[str, Any] = {"slot_level": 2}
        if reason is not None:
            fields["reason"] = reason
        else:
            fields["reason"] = None
        bad = field._resolve(
            engine, instance,
            _override_intent(instance, spell_ref="spell:zone_of_truth", **fields),
        )
        assert bad["ok"] is False, (reason, bad)
        assert bad["code"] == "override_reason_required", (reason, bad)

    broken = field._resolve(
        engine, instance,
        _override_intent(
            instance, spell_ref="spell:zone_of_truth", slot_level=2,
            gm_override="yes",
        ),
    )
    assert broken["ok"] is False
    assert broken["code"] == "override_invalid"


def test_override_refuses_declared_spells(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    adjudicated = _cast(
        engine, instance, "spell:light", slot_level=0,
        declarations=[{"kind": "object", "label": "torch"}],
    )
    assert adjudicated["ok"] is False
    assert adjudicated["code"] == "spell_already_declared"
    with_effect = _cast(engine, instance, "spell:cure_wounds", slot_level=1)
    assert with_effect["ok"] is False
    assert with_effect["code"] == "spell_already_declared"


def test_override_concentration_and_ritual_settle_like_a_normal_cast(
    bundle, wizard,
) -> None:
    engine, instance = field._setup(bundle, wizard)
    now = 0
    resolved = _cast(engine, instance, "spell:suggestion", slot_level=2)
    assert resolved["ok"] is True, resolved
    events = field._apply(engine, instance, resolved)
    started = field._of_type(events, "dnd2024.concentration.started")[0]
    assert "adjudication_id" not in started
    assert started["spell_ref"] == "spell:suggestion"
    minutes = minutes_for_narrative(engine.spells.get("spell:suggestion"))
    assert minutes is not None
    assert started["expires_at_minute"] == now + int(minutes)
    concentration = field._canonical(instance)["spellcasting"]["class"]["concentration"]
    assert concentration["spell_ref"] == "spell:suggestion"

    ritual_engine, ritual_instance = field._setup(bundle, wizard)
    slot_before = int(
        field._canonical(ritual_instance)["spellcasting"]["class"]["slots_current"]["3"]
    )
    ritual = _cast(
        ritual_engine, ritual_instance, "spell:water_walk",
        ritual=True, slot_level=0,
    )
    assert ritual["ok"] is True, ritual
    assert ritual["time_cost_seconds"] == 6 + 10 * 60
    ritual_events = field._apply(ritual_engine, ritual_instance, ritual)
    assert not field._of_type(ritual_events, "dnd2024.spell.slot_spent")
    slot_after = int(
        field._canonical(ritual_instance)["spellcasting"]["class"]["slots_current"]["3"]
    )
    assert slot_after == slot_before
    cast = field._of_type(ritual_events, "dnd2024.spell.cast")[0]
    audit = field._of_type(ritual_events, OVERRIDE_EVENT)[0]
    assert cast["ritual"] is True and audit["ritual"] is True
    assert audit["slot_level"] == 0

    # A non-ritual spell cannot borrow the ritual flag.
    bad_ritual = _cast(
        ritual_engine, ritual_instance, "spell:zone_of_truth",
        ritual=True, slot_level=0,
    )
    assert bad_ritual["ok"] is False
    assert "Ritual tag" in str(bad_ritual.get("error") or bad_ritual)


def test_gm_override_catalogue_lists_only_undeclared_spells(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard, others={"hero": deepcopy(wizard)})
    actions = engine.available_intents(instance, "gm")
    row = next(
        (item for item in actions if item.get("type") == "gm_spell_override"), None,
    )
    assert row is not None
    assert row["actor_id"] == "player:gm"
    assert row["expected_version"] == field._version(instance)
    expected = _undo_declared(bundle)
    listed = [item["spell_ref"] for item in row["spells"]]
    excluded = {"feather_fall", "hellish_rebuke", "counterspell", "plant_growth"}
    assert len(listed) == len(set(listed))
    assert {ref.removeprefix("spell:") for ref in listed} == expected - excluded
    assert all(item["spell_ref"].startswith("spell:") for item in row["spells"])
    assert all(item["name"] and item["casting_time"] for item in row["spells"])
    assert row["spells"] == sorted(
        row["spells"], key=lambda item: (item["level"], item["name"], item["spell_ref"]),
    )
    actors = {item["actor_id"] for item in row["actors"]}
    assert actors == {"player:gm", "player:hero"}

    hero_actions = engine.available_intents(instance, "hero")
    assert not any(item.get("type") == "gm_spell_override" for item in hero_actions)


def test_combat_has_no_override_and_no_override_row(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    combat_tests._start(engine, instance)
    actions = engine.available_intents(instance, "gm")
    assert not any(item.get("type") == "gm_spell_override" for item in actions)
    refused = _cast(engine, instance, "spell:zone_of_truth", slot_level=2)
    assert refused["ok"] is False


def test_gm_may_override_a_cast_for_another_player(bundle, wizard) -> None:
    engine, instance = field._setup(
        bundle, wizard, uid="gm", others={"hero": deepcopy(wizard)},
    )
    before = int(
        field._canonical(instance, "hero")["spellcasting"]["class"]["slots_current"]["2"]
    )
    resolved = field._resolve(engine, instance, {
        "intent_id": "override-hero", "type": "cast_spell",
        "expected_version": field._version(instance),
        "submitted_by": "gm", "actor_id": "player:hero",
        "spell_ref": "spell:zone_of_truth", "slot_level": 2,
        "gm_override": True, "reason": "the hero's trial",
    })
    assert resolved["ok"] is True, resolved
    events = field._apply(engine, instance, resolved)
    audit = field._of_type(events, OVERRIDE_EVENT)[0]
    assert audit["actor_id"] == "player:hero"
    after = int(
        field._canonical(instance, "hero")["spellcasting"]["class"]["slots_current"]["2"]
    )
    assert after == before - 1


def test_gm_override_false_does_not_bypass_actor_ownership(bundle, wizard) -> None:
    engine, instance = field._setup(
        bundle, wizard, uid="gm", others={"hero": deepcopy(wizard)},
    )
    before = int(
        field._canonical(instance, "hero")["spellcasting"]["class"]["slots_current"]["1"]
    )
    refused = field._resolve(engine, instance, {
        "intent_id": "override-false", "type": "cast_spell",
        "expected_version": field._version(instance),
        "submitted_by": "gm", "actor_id": "player:hero",
        "spell_ref": "spell:cure_wounds", "slot_level": 1,
        "gm_override": False, "reason": "not an override",
    })
    assert refused["ok"] is False
    assert refused["code"] == "INVALID_INTENT"
    assert "only for their own character" in str(refused.get("error") or refused)
    after = int(
        field._canonical(instance, "hero")["spellcasting"]["class"]["slots_current"]["1"]
    )
    assert after == before


def test_override_refuses_companion_targets(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    combat_tests._seed_companion(instance, combat_tests._companion("mira", "Mira"))
    resolved = field._resolve(engine, instance, {
        "intent_id": "override-companion", "type": "cast_spell",
        "expected_version": field._version(instance),
        "submitted_by": "gm", "actor_id": "companion:mira",
        "spell_ref": "spell:zone_of_truth", "slot_level": 2,
        "gm_override": True, "reason": "the wolf's trial",
    })
    assert resolved["ok"] is False
    assert resolved["code"] == "override_invalid"
    assert "player character" in str(resolved.get("error") or resolved)


def test_override_refuses_when_no_gm_identity_is_configured(bundle, wizard) -> None:
    engine, instance = field._setup(bundle, wizard)
    instance.gm_uid = ""
    combat_tests._seed_companion(instance, combat_tests._companion("mira", "Mira"))
    resolved = field._resolve(engine, instance, {
        "intent_id": "override-no-gm", "type": "cast_spell",
        "expected_version": field._version(instance),
        "submitted_by": "", "actor_id": "companion:mira",
        "spell_ref": "spell:zone_of_truth", "slot_level": 2,
        "gm_override": True, "reason": "no gm configured",
    })
    assert resolved["ok"] is False
    assert resolved["code"] == "only_gm_can_override"
