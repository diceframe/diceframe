"""Legacy save compatibility for pending Heroic Inspiration windows (O4).

Old saves may still carry a pending ``heroic_inspiration_reroll`` decision
written before Heroic Inspiration was narrowed to D20 Tests.  The fixtures
were produced by the old engine and JSON round-tripped exactly like a save
load.
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_combat import SequenceRng
from test_dnd2024_heroic_inspiration import _instance, _start
from test_dnd2024_item_activation import _instance as _item_instance
from test_dnd2024_heroic_inspiration import (
    _carry,
    _charged_potion,
    _install_item,
    _reconcile,
    _thief_sheet,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "legacy_heroic"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}_pending.json").read_text(encoding="utf-8"))


def _restore(instance, fixture: dict) -> dict:
    ruleset_runtime.replace_state(instance, deepcopy(fixture["state"]))
    ruleset_runtime.replace_event_ledger(instance, deepcopy(fixture["ledger"]))
    return ruleset_runtime.state(instance)["combat"]["pending_decisions"][0]


def _decision_intent(instance, decision: dict, option: str, *, die_index=None) -> dict:
    intent = {
        "intent_id": f"resolve:{decision['decision_id']}:{option}",
        "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
        "decision_id": decision["decision_id"],
        "option": option,
    }
    if die_index is not None:
        intent["die_index"] = die_index
    return intent


@pytest.mark.parametrize(
    ("option", "die_index", "rolls", "expected_hp", "spent"),
    [
        ("decline", None, [18, 4, 5], 15, False),
        ("spend", 0, [18, 4, 5], 6, True),
    ],
)
def test_legacy_attack_window_accepts_both_choices(
    option, die_index, rolls, expected_hp, spent,
) -> None:
    engine, instance = _instance()
    # The fixture holds the old state/ledger only; the holder still has to
    # own the flag in the live character sheet for a spend to be legal.
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["heroic_inspiration"] = {
        "granted": True, "source": "species:human:resourceful",
    }
    instance.set_character_sheet("gm", sheet)
    decision = _restore(instance, _load("attack"))
    assert decision["kind"] == "heroic_inspiration_reroll"

    resolved = engine.resolve_intent(
        instance, _decision_intent(instance, decision, option, die_index=die_index),
        SequenceRng(rolls),
    )
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    events = resolved["event_batch"]["events"]
    assert "dnd2024.decision.cleared" in [event["type"] for event in events]
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == expected_hp
    flag = instance.get_character_sheet("gm")["ruleset_character"]["heroic_inspiration"]
    assert bool(flag.get("granted")) is (not spent)
    assert ("dnd2024.heroic_inspiration.spent" in [e["type"] for e in events]) is spent

    # Replaying the same batch is idempotent and never re-rolls or double-spends.
    replayed = engine.apply_batch(instance, resolved["event_batch"])
    assert replayed["duplicate"] is True
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == expected_hp
    # Submitting the already-cleared decision again is rejected.
    retry = engine.resolve_intent(
        instance,
        {
            "intent_id": "resolve:again",
            "type": "decision.resolve",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": "gm",
            "decision_id": decision["decision_id"],
            "option": "decline",
        },
        SequenceRng([]),
    )
    assert retry["ok"] is False


def test_unknown_pending_decision_kind_fails_closed() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["pending_decisions"].append({
        "decision_id": "future-window", "kind": "future_kind",
        "assigned_to": "gm", "options": ["decline"],
    })
    before = deepcopy(ruleset_runtime.state(instance))
    intent = {
        "intent_id": "resolve:future",
        "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
        "decision_id": "future-window",
        "option": "decline",
    }
    with pytest.raises(CombatIntentError):
        engine.resolve_intent(instance, intent, SequenceRng([]))
    assert ruleset_runtime.state(instance) == before


def _hit_damage_instance():
    engine, instance = _instance()
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["heroic_inspiration"] = {
        "granted": True, "source": "species:human:resourceful",
    }
    instance.set_character_sheet("gm", sheet)
    decision = _restore(instance, _load("hit_damage"))
    return engine, instance, decision


def _spell_heal_instance():
    engine, instance = _instance(wizard=True)
    fixture = _load("spell_heal")
    instance.set_character_sheet("gm", deepcopy(fixture["gm_sheet"]))
    decision = _restore(instance, fixture)
    return engine, instance, decision


def _item_charge_instance():
    fixture = _load("item_charge")
    runtime = Dnd2024Runtime()
    _sheet = _thief_sheet(runtime)
    item_ref = _install_item(runtime, _charged_potion())
    _carry(_sheet, {item_ref: 1})
    _reconcile(runtime, _sheet)
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    instance = _item_instance(deepcopy(fixture["sheet"]))
    decision = _restore(instance, fixture)
    return engine, instance, decision


def test_legacy_retired_windows_finish_with_the_original_roll() -> None:
    engine, instance, decision = _hit_damage_instance()
    assert decision["kind"] == "heroic_inspiration_reroll"
    assert decision["surface"] == "hit_damage"
    resolved = engine.resolve_intent(
        instance, _decision_intent(instance, decision, "decline"), SequenceRng([2] * 10),
    )
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    damage = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed"
    )
    assert damage["amount"] == 10 and damage["rolls"] == [3, 4]
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 8

    engine, instance, decision = _spell_heal_instance()
    assert decision["surface"] == "spell_heal"
    resolved = engine.resolve_intent(
        instance, _decision_intent(instance, decision, "decline"), SequenceRng([2] * 10),
    )
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    heal = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed"
    )
    assert heal["delta"] == 10 and heal["rolls"] == [3, 4]
    assert instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"] == 8

    engine, instance, decision = _item_charge_instance()
    assert decision["surface"] == "item_charge"
    resolved = engine.resolve_intent(
        instance, _decision_intent(instance, decision, "decline"), SequenceRng([2] * 10),
    )
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    types = [event["type"] for event in resolved["event_batch"]["events"]]
    assert "dnd2024.item.charge_roll" in types
    assert "dnd2024.item.activated" in types
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []


def test_legacy_retired_window_refuses_reroll_and_keeps_pending_data() -> None:
    builders = (_hit_damage_instance, _spell_heal_instance, _item_charge_instance)
    for build in builders:
        engine, instance, decision = build()
        before_state = deepcopy(ruleset_runtime.state(instance))
        before_ledger = deepcopy(ruleset_runtime.event_ledger(instance))
        resolved = engine.resolve_intent(
            instance,
            _decision_intent(instance, decision, "spend", die_index=0),
            SequenceRng([6] * 10),
        )
        assert resolved["ok"] is False
        assert resolved["code"] == "INVALID_INTENT"
        assert ruleset_runtime.state(instance) == before_state
        assert ruleset_runtime.event_ledger(instance) == before_ledger
