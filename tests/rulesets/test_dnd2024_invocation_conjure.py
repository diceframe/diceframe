"""S0-F34e: Pact of the Blade -- conjure a pact weapon.

The conjure half of the invocation creates a Simple or Martial Melee weapon
the character does not own.  These tests pin the whole lifecycle: a server
minted canonical-only instance, full participation in the equipped projection
(Charisma, proficiency, damage type, Thirsting Blade, Smite/Lifedrinker hit
triggers), mutual exclusion with the bind half, and disappearance of the
conjured weapon when the bond ends -- while a real bound weapon stays put.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError

import test_dnd2024_invocation_core as core

LOCALE = "en"
PACT = "feature:pact_of_the_blade"
THIRSTING = "feature:thirsting_blade"
SMITE = "feature:eldritch_smite"
LIFEDRINKER = "feature:lifedrinker"
CONJURE = "pact_weapon_conjure"
BIND = "pact_weapon_bind"

SWORD = "item:longsword"
DAGGER = "item:dagger"
SICKLE = "item:sickle"
BOW = "item:shortbow"
ARMOR = "item:leather_armor"
GOBLIN = "enemy:goblin-1"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


# --------------------------------------------------------------------------
# fixtures


def _carry(instance: Any, runtime: Dnd2024Runtime, ref: str) -> None:
    sheet = instance.get_character_sheet("gm")
    sheet["equipment"].append({
        "name": ref, "item_ref": ref, "type": "weapon", "slot": "main_hand", "qty": 1,
    })
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(
        sheet, frozenset({"equipment"}),
    )


def _warlock(
    runtime: Dnd2024Runtime, *carried: str, level: int = 2,
    features: tuple[str, ...] = (PACT,), cha: int = 18,
) -> tuple[Any, Any]:
    engine, instance = core._combat(list(features), level=level)
    for ref in carried:
        _carry(instance, runtime, ref)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["abilities"]["cha"] = cha
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(sheet, frozenset())
    state = ruleset_runtime.state(instance)["combat"]
    state["enemies"]["goblin-1"]["hp"] = 80
    state["enemies"]["goblin-1"]["max_hp"] = 80
    return engine, instance


def _canonical(instance: Any) -> dict[str, Any]:
    return instance.get_character_sheet("gm")["ruleset_character"]


def _apply(instance: Any, engine: Any, resolved: dict[str, Any]) -> dict[str, Any]:
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved


def _events(resolved: dict[str, Any]) -> list[str]:
    return [event["type"] for event in resolved["event_batch"]["events"]]


def _conjure(engine: Any, instance: Any, ref: str = SWORD) -> dict[str, Any]:
    return core._cast(engine, instance, {
        "type": "class_capability", "capability_id": CONJURE, "weapon_ref": ref,
    })


def _bind(engine: Any, instance: Any, target: str) -> dict[str, Any]:
    return core._cast(engine, instance, {
        "type": "class_capability", "capability_id": BIND, "item_ref": target,
    })


def _conjured_target(instance: Any) -> str:
    state = _canonical(instance)["pact_weapon"]
    return f"{state['item_ref']}@{state['instance_id']}"


def _equipped_target(instance: Any, ref: str) -> str:
    for entry in (_canonical(instance).get("equipment") or {}).get("items") or []:
        if isinstance(entry, dict) and entry.get("item_ref") == ref:
            return f"{ref}@{entry['instance_id']}"
    raise AssertionError(f"{ref} is not equipped")


def _conjured_entries(instance: Any) -> list[dict[str, Any]]:
    return [
        entry
        for entry in (_canonical(instance).get("equipment") or {}).get("items") or []
        if isinstance(entry, dict) and entry.get("conjured")
    ]


def _attack(
    engine: Any, instance: Any, target: str, **intent: Any,
) -> dict[str, Any]:
    return core._cast(engine, instance, {
        "type": "attack", "weapon_ref": target, "target_id": GOBLIN, **intent,
    }, rolls=[15, 4])


def _check(resolved: dict[str, Any]) -> dict[str, Any]:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "check.resolved"
    )


def _damage(resolved: dict[str, Any]) -> dict[str, Any]:
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
    )


def _apply_events(instance: Any, engine: Any, events: list[dict[str, Any]]) -> dict[str, Any]:
    version = ruleset_runtime.state(instance)["version"]
    return engine.apply_batch(instance, {
        "batch_id": f"batch_{uuid.uuid4().hex[:12]}",
        "intent_id": f"intent_{uuid.uuid4().hex[:12]}",
        "expected_version": version,
        "result_version": version + 1,
        "events": events,
    })


def _current(instance: Any) -> str:
    combat = ruleset_runtime.state(instance)["combat"]
    return str(combat["initiative"][combat["turn_index"]])


def _end_turn(engine: Any, instance: Any) -> None:
    actor_id = _current(instance)
    uid = "gm" if actor_id.startswith("enemy:") else actor_id.split(":", 1)[1]
    version = ruleset_runtime.state(instance)["version"]
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"end-{version}-{actor_id}", "type": "end_turn",
        "expected_version": version, "submitted_by": uid, "actor_id": actor_id,
    }, core.SequenceRng([]))
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])


def _next_turn(engine: Any, instance: Any, actor_id: str = "player:gm") -> None:
    _end_turn(engine, instance)
    for _ in range(12):
        if _current(instance) == actor_id:
            return
        _end_turn(engine, instance)
    raise AssertionError("the requested actor never got a turn")


def _profile(engine: Any, instance: Any, target: str) -> dict[str, Any] | None:
    actor = engine._actor_view(
        instance, ruleset_runtime.state(instance)["combat"], "player:gm",
    )
    return next(
        (
            item for item in engine._available_attacks(actor)
            if str(item.get("weapon_ref") or "") == target
        ),
        None,
    )


# --------------------------------------------------------------------------
# 1-2: legal conjure and the profile it creates


def test_conjure_costs_the_bonus_action_and_mints_a_canonical_instance(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    before_rows = len(instance.get_character_sheet("gm")["equipment"])

    resolved = _conjure(engine, instance, SWORD)
    assert resolved["ok"] is True, resolved
    kinds = _events(resolved)
    assert "dnd2024.pact_weapon.conjured" in kinds
    assert "dnd2024.action.spent" in kinds
    _apply(instance, engine, resolved)

    canonical = _canonical(instance)
    state = canonical["pact_weapon"]
    assert state["item_ref"] == SWORD
    assert state["conjured"] is True
    assert state["instance_id"].startswith("inst-")
    entries = _conjured_entries(instance)
    assert entries == [{
        "instance_id": state["instance_id"],
        "item_ref": SWORD,
        "slot": "",
        "conjured": True,
    }]
    assert SWORD in canonical["equipment"]["item_refs"]
    sheet = instance.get_character_sheet("gm")
    assert len(sheet["equipment"]) == before_rows
    assert ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] == 0
    assert int(sheet["item_instance_sequence"]) == int(
        canonical["item_instance_sequence"]
    )


def test_the_conjured_weapon_gets_charisma_proficiency_and_the_damage_choice(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    target = _conjured_target(instance)

    profile = _profile(engine, instance, target)
    assert profile is not None
    assert profile["pact_weapon"] is True
    assert profile["ability_choice"] == ["str", "dex", "cha"]
    assert profile["item_ref"] == SWORD
    assert profile["instance_id"] == _canonical(instance)["pact_weapon"]["instance_id"]

    assert _check(_attack(engine, instance, target))["modifier"] == 6
    assert _damage(_attack(engine, instance, target))["damage_type"] == "slashing"
    psychic = _damage(_attack(engine, instance, target, pact_weapon_damage="psychic"))
    assert psychic["damage_type"] == "psychic"


# --------------------------------------------------------------------------
# 3-4: what may be conjured, and what the panel is offered


@pytest.mark.parametrize("payload,message", [
    ("", "a conjured pact weapon must be a simple or martial melee weapon"),
    (ARMOR, "a conjured pact weapon must be a simple or martial melee weapon"),
    ("item:laser_sword", "a conjured pact weapon must be a simple or martial melee weapon"),
    (BOW, "a conjured pact weapon must be a melee weapon"),
    (f"{DAGGER}@inst-1", "a conjured pact weapon names a weapon type, not an item instance"),
    ("item:longsword_plus_1", "a conjured pact weapon cannot be a magic weapon"),
    ("item:vorpal_sword", "a conjured pact weapon cannot be a magic weapon"),
])
def test_only_simple_or_martial_melee_weapon_types_can_be_conjured(
    runtime: Dnd2024Runtime, payload: str, message: str,
) -> None:
    engine, instance = _warlock(runtime)

    resolved = _conjure(engine, instance, payload)
    assert resolved["ok"] is False
    assert core._refusal(resolved) == message
    assert ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] == 1
    assert "pact_weapon" not in _canonical(instance)


def test_the_projection_offers_exactly_the_simple_and_martial_melee_weapons(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    actor = engine._actor_view(
        instance, ruleset_runtime.state(instance)["combat"], "player:gm",
    )
    declared = engine._declared_capability(actor, CONJURE)
    assert declared is not None
    payload = engine._capability_payload(declared, instance, actor)
    assert payload["kind"] == "weapon"
    assert payload["field"] == "weapon_ref"
    options = payload["options"]
    expected = {
        f"item:{weapon_id}"
        for weapon_id, weapon in engine.catalog.weapons.items()
        if not weapon.get("ranged")
        and not weapon.get("base_weapon")
        and str(weapon.get("category") or "") in {"simple", "martial"}
    }
    assert {row["item_ref"] for row in options} == expected
    assert len(options) == len(expected)
    assert SWORD in {row["item_ref"] for row in options}
    assert BOW not in {row["item_ref"] for row in options}
    assert ARMOR not in {row["item_ref"] for row in options}
    assert all(set(row) == {"item_ref", "name"} and row["name"] for row in options)
    assert options == sorted(
        options, key=lambda row: (row["name"].casefold(), row["item_ref"]),
    )


# --------------------------------------------------------------------------
# 5-7: one bond at a time; rebinding ends the conjured weapon


def test_binding_a_real_weapon_ends_the_conjured_bond_and_removes_the_weapon(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    conjured_target = _conjured_target(instance)

    _next_turn(engine, instance)
    sickle = _equipped_target(instance, SICKLE)
    resolved = _bind(engine, instance, sickle)
    assert resolved["ok"] is True, resolved
    _apply(instance, engine, resolved)

    canonical = _canonical(instance)
    assert canonical["pact_weapon"]["item_ref"] == SICKLE
    assert canonical["pact_weapon"].get("conjured") is not True
    assert _conjured_entries(instance) == []
    assert all(
        entry.get("item_ref") != SWORD
        for entry in canonical["equipment"]["items"]
    )
    assert SWORD not in canonical["equipment"]["item_refs"]
    assert _profile(engine, instance, conjured_target) is None
    profile = _profile(engine, instance, sickle)
    assert profile is not None and profile["pact_weapon"] is True


def test_conjuring_after_a_real_bond_keeps_the_real_weapon_but_ends_its_bond(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    sword_target = _equipped_target(instance, SWORD)
    _apply(instance, engine, _bind(engine, instance, sword_target))
    assert _profile(engine, instance, sword_target)["pact_weapon"] is True

    _next_turn(engine, instance)
    _apply(instance, engine, _conjure(engine, instance, DAGGER))

    canonical = _canonical(instance)
    real_entries = [
        entry for entry in canonical["equipment"]["items"]
        if entry.get("item_ref") == SWORD
    ]
    assert real_entries and not any(entry.get("conjured") for entry in real_entries)
    assert canonical["pact_weapon"]["item_ref"] == DAGGER
    assert canonical["pact_weapon"]["conjured"] is True
    assert SWORD not in json.dumps(canonical["pact_weapon"])
    assert _profile(engine, instance, sword_target).get("pact_weapon") is None
    dagger_profile = _profile(engine, instance, _conjured_target(instance))
    assert dagger_profile is not None and dagger_profile["pact_weapon"] is True


def test_reconjuring_replaces_the_instance_and_needs_a_fresh_bonus_action(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    old_target = _conjured_target(instance)
    old_id = _canonical(instance)["pact_weapon"]["instance_id"]

    refused = _conjure(engine, instance, DAGGER)
    assert refused["ok"] is False
    assert "bonus action" in core._refusal(refused)
    assert _canonical(instance)["pact_weapon"]["instance_id"] == old_id

    _next_turn(engine, instance)
    _apply(instance, engine, _conjure(engine, instance, DAGGER))

    canonical = _canonical(instance)
    entries = _conjured_entries(instance)
    assert len(entries) == 1
    assert entries[0]["item_ref"] == DAGGER
    assert entries[0]["instance_id"] != old_id
    assert old_id not in json.dumps(canonical["equipment"]["items"])
    assert SWORD not in canonical["equipment"]["item_refs"]
    assert _profile(engine, instance, old_target) is None
    new_profile = _profile(engine, instance, _conjured_target(instance))
    assert new_profile is not None and new_profile["pact_weapon"] is True


# --------------------------------------------------------------------------
# 8-12: death, ended event, reconcile, coexistence, destruction


def test_death_ends_the_conjured_bond_and_the_weapon_does_not_come_back(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    applied = _apply_events(instance, engine, [{
        "type": "dnd2024.death_save.resolved", "actor_id": "player:gm",
        "successes": 0, "failures": 3, "dead": True,
    }])
    assert any(
        event["type"] == "dnd2024.pact_weapon.ended" and event.get("reason") == "death"
        for event in applied["event_batch"]["events"]
    )
    assert "pact_weapon" not in _canonical(instance)
    assert _conjured_entries(instance) == []
    assert SWORD not in _canonical(instance)["equipment"]["item_refs"]

    _apply_events(instance, engine, [{
        "type": "dnd2024.character.revived", "actor_id": "player:gm", "hp": 12,
    }])
    assert "pact_weapon" not in _canonical(instance)
    assert _conjured_entries(instance) == []


def test_the_ended_event_removes_the_conjured_weapon_and_is_idempotent(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    target = _conjured_target(instance)
    event = {"type": "dnd2024.pact_weapon.ended", "actor_id": "player:gm"}
    first = _apply_events(instance, engine, [event])
    assert first["applied"] is True
    assert "pact_weapon" not in _canonical(instance)
    assert _conjured_entries(instance) == []
    assert _profile(engine, instance, target) is None
    assert _attack(engine, instance, target, pact_weapon_damage="psychic")["ok"] is False

    second = _apply_events(instance, engine, [event])
    assert second["applied"] is True
    assert "pact_weapon" not in _canonical(instance)


def test_reconcile_keeps_the_conjured_weapon_and_stays_idempotent(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    original = dict(_canonical(instance)["pact_weapon"])
    reconciler = runtime._reconciler(runtime.load_bundle(LOCALE))
    bundle = runtime.load_bundle(LOCALE)
    sheet = instance.get_character_sheet("gm")

    summary = reconciler.reconcile(sheet, frozenset({"equipment"}))
    assert summary is None or summary["ended_pact_weapon"] == ""
    assert sheet["ruleset_character"]["pact_weapon"] == original
    assert [entry["instance_id"] for entry in _conjured_entries(instance)] == [
        original["instance_id"],
    ]
    assert reconciler.reconcile(sheet, frozenset({"equipment"})) is None

    reprojected = runtime._live_projection(sheet, sheet["ruleset_character"], bundle)
    assert reprojected["ruleset_character"]["pact_weapon"] == original
    loaded = json.loads(json.dumps(reprojected))
    assert loaded["ruleset_character"]["pact_weapon"] == original
    assert [
        entry["instance_id"]
        for entry in loaded["ruleset_character"]["equipment"]["items"]
        if entry.get("conjured")
    ] == [original["instance_id"]]


def test_a_live_equipment_change_coexists_with_the_conjured_weapon(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    original = dict(_canonical(instance)["pact_weapon"])

    _carry(instance, runtime, DAGGER)
    canonical = _canonical(instance)
    items = canonical["equipment"]["items"]
    ids = [entry["instance_id"] for entry in items]
    assert len(ids) == len(set(ids))
    assert [entry["instance_id"] for entry in _conjured_entries(instance)] == [
        original["instance_id"],
    ]
    assert canonical["pact_weapon"] == original
    assert SWORD in canonical["equipment"]["item_refs"]
    sheet = instance.get_character_sheet("gm")
    assert int(sheet["item_instance_sequence"]) >= int(ids[-1].split("-", 1)[1])


def test_destroying_the_conjured_instance_ends_the_bond_and_it_stays_gone(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    state = dict(_canonical(instance)["pact_weapon"])
    _apply_events(instance, engine, [{
        "type": "dnd2024.item.destroyed", "actor_id": "player:gm",
        "item_ref": state["item_ref"], "instance_id": state["instance_id"],
    }])
    assert "pact_weapon" not in _canonical(instance)
    assert _conjured_entries(instance) == []
    assert SWORD not in _canonical(instance)["equipment"]["item_refs"]
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(
        instance.get_character_sheet("gm"), frozenset({"equipment"}),
    )
    assert "pact_weapon" not in _canonical(instance)
    assert _conjured_entries(instance) == []


# --------------------------------------------------------------------------
# 13-15: exclusion, actor gates, and the advanced invocations


def test_the_conjured_weapon_is_not_a_bind_candidate_or_a_bind_target(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    target = _conjured_target(instance)
    actor = engine._actor_view(
        instance, ruleset_runtime.state(instance)["combat"], "player:gm",
    )
    declared = engine._declared_capability(actor, BIND)
    payload = engine._capability_payload(declared, instance, actor)
    assert target not in [option["item_target"] for option in payload["options"]]

    _next_turn(engine, instance)
    refused = _bind(engine, instance, target)
    assert refused["ok"] is False
    assert core._refusal(refused) == "the pact weapon is not in your equipment"
    assert _canonical(instance)["pact_weapon"]["conjured"] is True


def test_a_character_without_the_invocation_cannot_conjure(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, features=())
    resolved = _conjure(engine, instance, SWORD)
    assert resolved["ok"] is False
    assert "pact_weapon" not in _canonical(instance)

    ok_engine, ok_instance = _warlock(runtime)
    error = ok_engine._validate_pact_weapon_conjure(
        "weapon_ref", ok_instance, {"actor_id": "companion:wolf"},
        {"weapon_ref": SWORD},
    )
    assert error == "only a player can conjure a pact weapon"


def test_thirsting_blade_counts_the_conjured_weapon_for_its_second_attack(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, level=5, features=(PACT, THIRSTING))
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    target = _conjured_target(instance)

    first = _attack(engine, instance, target)
    assert first["ok"] is True, first
    spent = next(
        event for event in first["event_batch"]["events"]
        if event["type"] == "dnd2024.attack.spent"
    )
    assert spent["attacks_per_action"] == 2
    assert spent["pact_attacks_per_action"] == 1
    assert spent["pact_weapon"] is True
    engine.apply_batch(instance, first["event_batch"])

    second = _attack(engine, instance, target)
    assert second["ok"] is True, second
    engine.apply_batch(instance, second["event_batch"])

    third = _attack(engine, instance, target)
    assert third["ok"] is False
    assert core._refusal(third) == "the Attack action is no longer available"


def test_smite_and_lifedrinker_trigger_on_a_conjured_weapon_hit(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(
        runtime, level=9, features=(PACT, SMITE, LIFEDRINKER),
    )
    sheet = instance.get_character_sheet("gm")
    magic = sheet["ruleset_character"].setdefault("spellcasting", {}).setdefault(
        "class", {},
    )
    magic["slots_current"] = {str(level): 1 for level in range(1, 6)}
    magic["slots_max"] = {str(level): 1 for level in range(1, 6)}
    _apply(instance, engine, _conjure(engine, instance, SWORD))
    target = _conjured_target(instance)

    resolved = _attack(engine, instance, target)
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])
    pending = ruleset_runtime.state(instance)["combat"]["pending_decisions"]
    window = next(
        row for row in pending if row.get("kind") == "hit_trigger"
    )
    triggers = {row.get("trigger_id") for row in window.get("triggers") or []}
    assert {SMITE, LIFEDRINKER} <= triggers


# --------------------------------------------------------------------------
# 16-17: legacy saves and replayed ledger events


def test_a_malformed_conjured_state_is_dropped_not_migrated_onto_a_real_weapon(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["pact_weapon"] = {
        "item_ref": SWORD, "conjured": True,
    }
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(
        sheet, frozenset({"equipment"}),
    )
    assert "pact_weapon" not in sheet["ruleset_character"]


def test_the_reducer_refuses_forged_conjure_events_without_changing_state(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)
    sheet = instance.get_character_sheet("gm")
    counter = sheet.get("item_instance_sequence")
    for event, message in (
        (
            {"type": "dnd2024.pact_weapon.conjured",
             "actor_id": "companion:wolf", "item_ref": SWORD},
            "only a player can conjure a pact weapon",
        ),
        (
            {"type": "dnd2024.pact_weapon.conjured",
             "actor_id": "player:gm", "item_ref": BOW},
            "a conjured pact weapon must be a melee weapon",
        ),
        (
            {"type": "dnd2024.pact_weapon.conjured",
             "actor_id": "player:gm", "item_ref": ARMOR},
            "a conjured pact weapon must be a simple or martial melee weapon",
        ),
        (
            {"type": "dnd2024.pact_weapon.conjured",
             "actor_id": "player:gm", "item_ref": "item:longsword_plus_1"},
            "a conjured pact weapon cannot be a magic weapon",
        ),
    ):
        with pytest.raises(EventBatchError) as excinfo:
            _apply_events(instance, engine, [event])
        assert str(excinfo.value) == message
        assert "pact_weapon" not in _canonical(instance)
        assert _conjured_entries(instance) == []
        assert sheet.get("item_instance_sequence") == counter
        assert _canonical(instance).get("item_instance_sequence") == counter
        assert instance.get_character_sheet("gm").get("item_instance_sequence") == counter
