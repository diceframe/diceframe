"""S0-F34a: Pact of the Blade -- the bond, Charisma, and the damage type.

The bond names one carried ref (the live layer has no per-instance identity, so
this is attunement's boundary, not a new one).  Everything the SRD hangs on
that bond -- Charisma for attack and damage, proficiency with the weapon, the
three-way damage choice -- is derived from the bond on every read, never stored
beside it.  These tests fail if any of those three starts outliving the bond,
or if the free-cast family of rules (which writes onto the *paying* slot row)
gets confused with this one (which writes onto the character).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.pact_weapon import pact_weapon_ref
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

import test_dnd2024_invocation_core as core

LOCALE = "en"
WARLOCK = "class:warlock"
PACT = "feature:pact_of_the_blade"
CAPABILITY = "pact_weapon_bind"

#: A Martial Melee weapon the Warlock is *not* proficient with.  Every
#: Charisma-and-proficiency claim below is measured against this weapon: a
#: Simple one would already be proficient, and the second half of "you have
#: proficiency with the weapon" would be untestable.
SWORD = "item:longsword"
#: Simple Melee, and the Warlock's starting package carries two of them.
SICKLE = "item:sickle"
DAGGER = "item:dagger"
BOW = "item:shortbow"
ARMOR = "item:leather_armor"
GOBLIN = "enemy:goblin-1"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def resolver(runtime: Dnd2024Runtime) -> Dnd2024ClassFeatureResolver:
    return Dnd2024ClassFeatureResolver(runtime.load_bundle(LOCALE))


# --------------------------------------------------------------------------
# fixtures


def _carry(instance: Any, runtime: Dnd2024Runtime, ref: str, *, slot: str = "main_hand",
           item_type: str = "weapon") -> None:
    """Put one more weapon in the character's hands, through the live layer.

    The canonical ``item_refs`` list is a projection of this list, so a test
    that wrote there directly would be testing its own fixture.  Reconciling
    afterwards is what a real "you picked it up" would do.
    """

    sheet = instance.get_character_sheet("gm")
    sheet["equipment"].append({
        "name": ref, "item_ref": ref, "type": item_type, "slot": slot, "qty": 1,
    })
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(
        sheet, frozenset({"equipment"}),
    )


def _warlock(
    runtime: Dnd2024Runtime, *carried: str, cha: int = 18, item_type: str = "weapon",
) -> tuple[Any, Any]:
    """A level-2 Warlock with Pact of the Blade, in combat, at Charisma 18.

    Charisma has to beat both Strength (8) and Dexterity (14) for "the weapon
    uses Charisma" to be observable at all: equal modifiers would make the
    choice invisible, which is exactly how a broken rule would pass.
    """

    engine, instance = core._combat([PACT], level=2)
    for ref in carried:
        _carry(instance, runtime, ref, item_type=item_type)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["abilities"]["cha"] = cha
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(sheet, frozenset())
    return engine, instance


def _canonical(instance: Any) -> dict[str, Any]:
    return instance.get_character_sheet("gm")["ruleset_character"]


def _bind(engine: Any, instance: Any, ref: str) -> dict[str, Any]:
    return core._cast(engine, instance, {
        "type": "class_capability", "capability_id": CAPABILITY, "item_ref": ref,
    })


def _attack(engine: Any, instance: Any, ref: str = SWORD, **intent: Any) -> dict[str, Any]:
    return core._cast(engine, instance, {
        "type": "attack", "weapon_ref": ref, "target_id": GOBLIN, **intent,
    }, rolls=[15, 4])


def _profile(engine: Any, instance: Any, ref: str) -> dict[str, Any]:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, "player:gm")
    return next(
        item for item in engine._available_attacks(actor)
        if item.get("weapon_ref") == ref
        or str(item.get("weapon_ref") or "").startswith(f"{ref}@")
    )


def _instance_target(instance: Any, ref: str) -> str:
    for entry in (_canonical(instance).get("equipment") or {}).get("items") or []:
        if isinstance(entry, dict) and entry.get("item_ref") == ref:
            return f"{ref}@{entry['instance_id']}"
    return ref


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


# --------------------------------------------------------------------------
# 1-5: what may be bonded


def test_bonding_a_melee_weapon_costs_the_bonus_action_and_shows_the_choice(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)

    resolved = _bind(engine, instance, SWORD)
    assert resolved["ok"] is True, resolved
    events = [event["type"] for event in resolved["event_batch"]["events"]]
    assert "dnd2024.pact_weapon.bound" in events
    assert "dnd2024.action.spent" in events
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    assert pact_weapon_ref(_canonical(instance)) == SWORD
    assert ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] == 0
    profile = _profile(engine, instance, SWORD)
    assert profile["ability_choice"] == ["str", "dex", "cha"]
    assert profile["pact_weapon"] is True


def test_a_ranged_weapon_cannot_be_a_pact_weapon(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, BOW)

    resolved = _bind(engine, instance, BOW)
    assert resolved["ok"] is False
    assert core._refusal(resolved) == "a pact weapon must be a melee weapon"
    # 被拒的绑定什么都不付。
    assert ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] == 1


def test_an_item_that_is_not_a_weapon_cannot_be_a_pact_weapon(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, ARMOR, item_type="armor")

    resolved = _bind(engine, instance, ARMOR)
    assert resolved["ok"] is False
    assert core._refusal(resolved) == (
        "a pact weapon must be a simple or martial weapon"
    )


def test_two_copies_of_one_ref_are_bonded_by_instance(runtime: Dnd2024Runtime) -> None:
    """S0-ID1：同款两件是不同实例，裸 ref 有歧义，寻址串只绑定那一把。"""

    engine, instance = _warlock(runtime)

    resolved = _bind(engine, instance, DAGGER)
    assert resolved["ok"] is False
    assert "instances" in core._refusal(resolved)
    entries = [
        entry
        for entry in (_canonical(instance).get("equipment") or {}).get("items") or []
        if entry.get("item_ref") == DAGGER
    ]
    assert len(entries) >= 2
    chosen = entries[0]["instance_id"]
    bonded = _bind(engine, instance, f"{DAGGER}@{chosen}")
    assert bonded["ok"] is True, bonded
    assert engine.apply_batch(instance, bonded["event_batch"])["applied"] is True
    bound = next(
        event for event in bonded["event_batch"]["events"]
        if event["type"] == "dnd2024.pact_weapon.bound"
    )
    assert bound["instance_id"] == chosen
    actor = engine._actor_view(
        instance, ruleset_runtime.state(instance)["combat"], "player:gm",
    )
    profiles = [
        profile for profile in engine._available_attacks(actor)
        if profile.get("item_ref") == DAGGER
    ]
    assert [p["instance_id"] for p in profiles if p.get("pact_weapon")] == [chosen]
    assert len(profiles) >= 2


def test_a_weapon_the_character_does_not_carry_is_refused(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime)

    resolved = _bind(engine, instance, SWORD)
    assert resolved["ok"] is False
    assert core._refusal(resolved) == "the pact weapon is not in your equipment"
    # 也不能出现在候选里：面板不该摆出一条提交必被拒的选项。
    declared = engine._declared_capability(
        engine._actor_view(instance, ruleset_runtime.state(instance)["combat"], "player:gm"),
        CAPABILITY,
    )
    payload = engine._capability_payload(
        declared, instance,
        engine._actor_view(instance, ruleset_runtime.state(instance)["combat"], "player:gm"),
    )
    targets = [option["item_target"] for option in payload["options"]]
    assert _instance_target(instance, SICKLE) in targets
    assert SWORD not in targets
    assert all("@" in target for target in targets)


# --------------------------------------------------------------------------
# 6-7: Charisma and proficiency come from the bond, and leave with it


def test_charisma_and_proficiency_both_come_from_the_bond(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)

    # 未绑定：力量 8（-1），术士不熟练 Martial 武器（+0）。
    before = _check(_attack(engine, instance, SWORD))
    assert before["modifier"] == -1

    bonded = _bind(engine, instance, SWORD)
    assert bonded["ok"] is True, bonded
    engine.apply_batch(instance, bonded["event_batch"])

    bound = _check(_attack(engine, instance, SWORD))
    # 魅力 18（+4）加绑定给的熟练（+2）。
    assert bound["modifier"] == 6


def test_rebinding_takes_charisma_and_proficiency_off_the_old_weapon(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)

    applied = _bind(engine, instance, SWORD)
    assert applied["ok"] is True
    engine.apply_batch(instance, applied["event_batch"])
    assert _check(_attack(engine, instance, SWORD))["modifier"] == 6

    # 重新绑定到另一把武器：SRD 的"again"就是旧绑定的结束方式。
    _next_turn(engine, instance)
    swapped = _bind(engine, instance, SICKLE)
    assert swapped["ok"] is True
    engine.apply_batch(instance, swapped["event_batch"])
    assert pact_weapon_ref(_canonical(instance)) == SICKLE

    # 一次断言查两条事实：魅力与熟练都必须同时消失，不能只回退一半。
    assert _profile(engine, instance, SWORD).get("pact_weapon") is None
    assert _check(_attack(engine, instance, SWORD))["modifier"] == -1


# --------------------------------------------------------------------------
# 8: the damage type


def test_the_declared_damage_type_reaches_the_damage_event(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    resolved = _attack(engine, instance, SWORD, pact_weapon_damage="psychic")
    assert resolved["ok"] is True, resolved
    event = _damage(resolved)
    assert event["damage_type"] == "psychic"
    # 只有类型变了：骰还是 d8（掷出 4），调整值还是魅力 4。
    assert event["rolls"] == [4]
    assert event["amount"] == 4 + 4


def test_without_a_declaration_the_weapon_keeps_its_own_type(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    assert _damage(_attack(engine, instance, SWORD))["damage_type"] == "slashing"


def test_a_weapon_that_is_not_the_pact_weapon_cannot_declare_the_type(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    resolved = _attack(engine, instance, SICKLE, pact_weapon_damage="radiant")
    assert resolved["ok"] is False
    assert core._refusal(resolved) == "this attack does not use the pact weapon"


def test_a_type_outside_the_declared_set_is_refused(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    resolved = _attack(engine, instance, SWORD, pact_weapon_damage="fire")
    assert resolved["ok"] is False
    assert core._refusal(resolved) == (
        "the declared pact weapon damage type is not available"
    )


# --------------------------------------------------------------------------
# 9-12: one bond at a time, and it ends only where the SRD says


def test_rebinding_replaces_the_previous_bond(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    # 同一回合的第二个附赠动作不存在，所以重绑是下一回合的事。
    _next_turn(engine, instance)

    swapped = _bind(engine, instance, SICKLE)
    assert swapped["ok"] is True, swapped
    engine.apply_batch(instance, swapped["event_batch"])

    assert pact_weapon_ref(_canonical(instance)) == SICKLE
    assert "item:longsword" not in json.dumps(_canonical(instance).get("pact_weapon"))


def test_selling_the_weapon_ends_the_bond_and_it_does_not_come_back(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    sheet = instance.get_character_sheet("gm")
    sheet["equipment"] = [
        row for row in sheet["equipment"] if row.get("item_ref") != SWORD
    ]
    summary = runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(
        sheet, frozenset({"equipment"}),
    )
    assert summary["ended_pact_weapon"] == SWORD
    assert pact_weapon_ref(sheet["ruleset_character"]) == ""

    # 捡回来也不会自动恢复：SRD 只让附赠动作重新建立绑定。
    _carry(instance, runtime, SWORD)
    assert pact_weapon_ref(_canonical(instance)) == ""
    resolved = _attack(engine, instance, SWORD, pact_weapon_damage="necrotic")
    assert resolved["ok"] is False
    assert core._refusal(resolved) == "this attack does not use the pact weapon"


def _apply_events(instance: Any, engine: Any, events: list[dict[str, Any]]) -> None:
    version = ruleset_runtime.state(instance)["version"]
    batch = {
        "batch_id": f"batch_{uuid.uuid4().hex[:12]}",
        "intent_id": f"intent_{uuid.uuid4().hex[:12]}",
        "expected_version": version,
        "result_version": version + 1,
        "events": events,
    }
    applied = engine.apply_batch(instance, batch)
    assert applied["applied"] is True, applied


def _current(instance: Any) -> str:
    combat = ruleset_runtime.state(instance)["combat"]
    return str(combat["initiative"][combat["turn_index"]])


def _end_turn(engine: Any, instance: Any) -> dict[str, Any]:
    """Close whoever's turn it is.

    A second Bonus Action has to come from a second turn: faking one inside the
    same turn would let this suite pass while a real table was refused.
    """

    actor_id = _current(instance)
    uid = "gm" if actor_id.startswith("enemy:") else actor_id.split(":", 1)[1]
    version = ruleset_runtime.state(instance)["version"]
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"end-{version}-{actor_id}", "type": "end_turn",
        "expected_version": version, "submitted_by": uid, "actor_id": actor_id,
    }, core.SequenceRng([]))
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])
    return resolved


def _next_turn(engine: Any, instance: Any, actor_id: str = "player:gm") -> None:
    _end_turn(engine, instance)
    for _ in range(12):
        if _current(instance) == actor_id:
            return
        _end_turn(engine, instance)
    raise AssertionError("the requested actor never got a turn")


def test_death_ends_the_bond_and_revival_does_not_restore_it(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])
    assert pact_weapon_ref(_canonical(instance)) == SWORD

    _apply_events(instance, engine, [{
        "type": "dnd2024.death_save.resolved", "actor_id": "player:gm",
        "successes": 0, "failures": 3, "dead": True,
    }])
    assert "dead" in (_canonical(instance).get("conditions") or {})
    assert pact_weapon_ref(_canonical(instance)) == ""

    _apply_events(instance, engine, [{
        "type": "dnd2024.character.revived", "actor_id": "player:gm", "hp": 12,
    }])
    assert "dead" not in (_canonical(instance).get("conditions") or {})
    assert pact_weapon_ref(_canonical(instance)) == ""


def test_the_bond_survives_reprojection_and_a_save_load_round_trip(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])

    bundle = runtime.load_bundle(LOCALE)
    sheet = instance.get_character_sheet("gm")
    # 长休/升级走的就是这条重投影：canonical 是权威，绑定住在它里面，
    # 所以不需要在 LIVE_OWNED_FIELDS 里再登记一次。
    reprojected = runtime._live_projection(sheet, sheet["ruleset_character"], bundle)
    assert pact_weapon_ref(reprojected["ruleset_character"]) == SWORD

    loaded = json.loads(json.dumps(reprojected))
    assert pact_weapon_ref(loaded["ruleset_character"]) == SWORD


def test_destroying_the_weapon_ends_the_bond_in_combat(
    runtime: Dnd2024Runtime,
) -> None:
    """A destroyed weapon is gone, and so is the bond that named it.

    Only clearing ``item_refs`` is not enough: ``_end_dropped_pact_weapon``
    treats "ref still carried" as the proof the bond survives, so a weapon
    that was destroyed and then acquired again would come back bound without
    ever spending the Bonus Action again.
    """

    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])
    assert pact_weapon_ref(_canonical(instance)) == SWORD

    _apply_events(instance, engine, [{
        "type": "dnd2024.item.destroyed", "actor_id": "player:gm", "item_ref": SWORD,
    }])
    assert pact_weapon_ref(_canonical(instance)) == ""

    _carry(instance, runtime, SWORD)
    assert pact_weapon_ref(_canonical(instance)) == ""


def test_destroying_the_weapon_ends_the_bond_in_exploration(
    runtime: Dnd2024Runtime,
) -> None:
    from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine

    engine, instance = _warlock(runtime, SWORD)
    engine.apply_batch(instance, _bind(engine, instance, SWORD)["event_batch"])
    assert pact_weapon_ref(_canonical(instance)) == SWORD

    explore = Dnd2024ExplorationEngine(runtime.load_bundle(LOCALE), LOCALE)
    version = ruleset_runtime.state(instance)["version"]
    applied = explore.apply_batch(instance, {
        "batch_id": f"batch_{uuid.uuid4().hex[:12]}",
        "intent_id": f"intent_{uuid.uuid4().hex[:12]}",
        "expected_version": version,
        "result_version": version + 1,
        "events": [{
            "type": "dnd2024.item.destroyed",
            "actor_id": "player:gm",
            "item_ref": SWORD,
        }],
    })
    assert applied["applied"] is True, applied
    assert pact_weapon_ref(_canonical(instance)) == ""
