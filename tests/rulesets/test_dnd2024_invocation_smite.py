"""S0-F34c: Eldritch Smite -- a pact-weapon hit buys (slot + 1) d8 Force.

Eldritch Smite is an invocation, not a spell: the SRD never prints it as a
spell record, so its row is synthesized from the feature's own declaration
(see ``spells/catalog.py::feature_spell_rows``).  What these tests pin is the
half the row cannot say: the window only opens on the **current pact weapon**,
the dice follow the slot the player actually paid, and the Prone rider is
optional, size-gated, and lands after the damage.

Every "no window" assertion checks the pending-decision state, not only the
available intent: a decision that is created and then filtered in the panel
is the same bug as one that is never created, but only the first is visible
as a stuck window.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError

import test_dnd2024_invocation_core as core

LOCALE = "en"
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"
PACT = "feature:pact_of_the_blade"
THIRSTING = "feature:thirsting_blade"
SMITE = "feature:eldritch_smite"
CAPABILITY = "pact_weapon_bind"

SWORD = "item:longsword"
SICKLE = "item:sickle"
GOBLIN = "enemy:goblin-1"
SPELL = "spell:eldritch_smite"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


# --------------------------------------------------------------------------
# fixtures


def _carry(instance, runtime: Dnd2024Runtime, ref: str) -> None:
    sheet = instance.get_character_sheet("gm")
    sheet["equipment"].append({
        "name": ref, "item_ref": ref, "type": "weapon", "slot": "off_hand", "qty": 1,
    })
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(
        sheet, frozenset({"equipment"}),
    )


def _warlock(
    runtime: Dnd2024Runtime, *carried: str, level: int = 5,
    features: tuple[str, ...] = (PACT, SMITE), cha: int = 18,
):
    """A Warlock with the given invocations, one Pact slot per level.

    A real 5th-level Warlock has two 3rd-level slots; the fixture grants one
    slot of every level because the subject is *which* dice a paid slot buys
    (1 -> 2d8 ... 5 -> 6d8), not how many slots the class table prints.  The
    slot table is the same live field `grant_slot` writes in other tests.
    """

    engine, instance = core._combat(list(features), level=level)
    for ref in carried:
        _carry(instance, runtime, ref)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["abilities"]["cha"] = cha
    runtime._reconciler(runtime.load_bundle(LOCALE)).reconcile(sheet, frozenset())
    # 槽在 reconcile 之后写：reconcile 会按等级重算派生值，先写就被覆盖。
    magic = sheet["ruleset_character"].setdefault("spellcasting", {}).setdefault(
        "class", {},
    )
    magic["slots_current"] = {str(level_): 1 for level_ in range(1, 6)}
    magic["slots_max"] = {str(level_): 1 for level_ in range(1, 6)}
    state = ruleset_runtime.state(instance)["combat"]
    state["enemies"]["goblin-1"]["hp"] = 100
    state["enemies"]["goblin-1"]["max_hp"] = 100
    return engine, instance


def _bind(engine, instance, ref: str = SWORD) -> None:
    resolved = core._cast(engine, instance, {
        "type": "class_capability", "capability_id": CAPABILITY, "item_ref": ref,
    })
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    # 绑定契约武器本身是附赠动作，真实牌桌上它发生在开打之前；夹具把这一格
    # 还回去，否则每一击都先被"附赠动作已用"顶掉，测的就不是斩击而是成本。
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 1


def _attack(engine, instance, ref: str = SWORD, rolls=(15, 4)) -> dict:
    resolved = core._cast(engine, instance, {
        "type": "attack", "weapon_ref": ref, "target_id": GOBLIN,
    }, rolls=list(rolls))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _option(engine, instance) -> dict | None:
    return next(
        (
            spell
            for action in engine.available_intents(instance, "gm")
            if action["type"] == "cast_spell"
            for spell in action["spells"]
            if spell["spell_ref"] == SPELL
        ),
        None,
    )


def _pending(instance) -> list[dict]:
    return ruleset_runtime.state(instance)["combat"]["pending_decisions"]


def _smite(engine, instance, slot: int = 1, rolls=(), **extra) -> dict:
    return core._cast(engine, instance, {
        "type": "cast_spell", "spell_ref": SPELL, "slot_level": slot,
        "target_id": GOBLIN, **extra,
    }, rolls=list(rolls))


def _slots(instance) -> dict:
    return dict(
        instance.get_character_sheet("gm")["ruleset_character"]["spellcasting"][
            "class"
        ]["slots_current"]
    )


def _force(events: list[dict]) -> dict:
    return next(
        event for event in events
        if event["type"] == "resource.changed" and event.get("damage_type") == "force"
    )


def _conditions(events: list[dict]) -> list[str]:
    return [
        str(event.get("condition")) for event in events
        if event["type"] == "condition.applied"
    ]


# --------------------------------------------------------------------------
# 1-4: the window only opens on the current pact weapon


def test_the_smite_is_offered_after_a_pact_weapon_hit(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    assert _option(engine, instance) is None
    _attack(engine, instance)
    option = _option(engine, instance)
    assert option is not None
    assert option["name"] == "Eldritch Smite"
    assert option["level"] == 1
    assert option["available_slot_levels"] == [1, 2, 3, 4, 5]
    assert option["trigger_target_id"] == GOBLIN
    # 与 Divine Smite 同一个施放时间模型：命中之后立刻的附赠动作。
    assert option["casting_time"].startswith("Bonus Action")


def test_a_miss_offers_nothing(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance, rolls=(3, 4))
    assert _option(engine, instance) is None
    assert _pending(instance) == []


def test_a_hit_with_an_unbound_weapon_offers_nothing(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    # 基础配装里有两把匕首（两个实例），裸 `item:dagger` 在实例寻址下是歧义引用；
    # 这里考的是"命中用的不是契约武器"，用配装里唯一一把未绑定的镰刀即可。
    _attack(engine, instance, SICKLE)
    assert _option(engine, instance) is None
    assert _pending(instance) == []


def test_an_unarmed_hit_offers_nothing(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance, "unarmed_strike")
    assert _option(engine, instance) is None


# --------------------------------------------------------------------------
# 5-7: dice, slot level, critical, resistance


@pytest.mark.parametrize("slot,dice", [(1, 2), (2, 3), (3, 4), (4, 5), (5, 6)])
def test_the_paid_slot_sets_the_force_dice(
    runtime: Dnd2024Runtime, slot: int, dice: int,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _smite(engine, instance, slot, rolls=[1] * dice)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    force = _force(resolved["event_batch"]["events"])
    assert force["damage_type"] == "force"
    assert len(force["rolls"]) == dice
    assert force["amount"] == dice
    assert force["critical"] is False


def test_a_critical_hit_doubles_the_smite_dice(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance, rolls=(20, 4))
    resolved = _smite(engine, instance, 1, rolls=[1, 1, 1, 1])
    assert resolved["ok"] is True, resolved
    force = _force(resolved["event_batch"]["events"])
    assert force["critical"] is True
    assert len(force["rolls"]) == 4
    assert force["amount"] == 4


def test_force_resistance_halves_the_smite(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"][
        "resist_damage_types"
    ] = ["force"]
    resolved = _smite(engine, instance, 1, rolls=[5, 5])
    assert resolved["ok"] is True, resolved
    force = _force(resolved["event_batch"]["events"])
    assert force["amount"] == 5
    assert force["resisted"] is True
    assert force["resistance"] == "statblock:resist"


# --------------------------------------------------------------------------
# 8-11: the Prone rider: optional, size-gated, after the damage


def test_prone_lands_after_the_damage_when_asked(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _smite(
        engine, instance, 1, rolls=[1, 1], spell_apply_condition=True,
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert _conditions(events) == ["prone"]
    force_at = next(
        index for index, event in enumerate(events)
        if event["type"] == "resource.changed" and event.get("damage_type") == "force"
    )
    prone_at = next(
        index for index, event in enumerate(events)
        if event["type"] == "condition.applied"
    )
    assert force_at < prone_at


def test_the_smite_does_not_knock_the_target_down_by_default(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _smite(engine, instance, 1, rolls=[1, 1])
    assert resolved["ok"] is True, resolved
    assert _conditions(resolved["event_batch"]["events"]) == []


def test_a_gargantuan_target_takes_the_force_but_stays_up(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["size"] = (
        "gargantuan"
    )
    resolved = _smite(
        engine, instance, 1, rolls=[4, 4], spell_apply_condition=True,
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert _force(events)["amount"] == 8
    assert _conditions(events) == []


def test_the_optional_flag_is_refused_where_it_means_nothing(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    with pytest.raises(CombatIntentError, match="must be a boolean"):
        engine._validate_optional_condition(
            {"spell_apply_condition": "yes"}, {"condition_optional": True},
        )
    with pytest.raises(CombatIntentError, match="no optional condition"):
        engine._validate_optional_condition({"spell_apply_condition": True}, {})
    _bind(engine, instance)
    _attack(engine, instance)
    refused = _smite(engine, instance, 1, rolls=[1, 1], spell_apply_condition="yes")
    assert refused["ok"] is False
    assert "must be a boolean" in core._refusal(refused)


# --------------------------------------------------------------------------
# 12-16: decline, once per turn, bonus action, parry miss, rollback


def test_declining_keeps_the_slot_and_leaves_no_condition(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    decision = _pending(instance)[0]
    before = _slots(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "decline-smite",
        "type": "decision.resolve",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": decision["assigned_to"],
        "decision_id": decision["decision_id"],
        "option": "decline",
    }, core.SequenceRng([]))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert not any(event["type"] == "dnd2024.spell.cast" for event in events)
    assert _conditions(events) == []
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert _slots(instance) == before
    assert _pending(instance) == []


def test_a_second_hit_in_the_same_turn_offers_nothing(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(
        runtime, SWORD, features=(PACT, THIRSTING, SMITE),
    )
    _bind(engine, instance)
    _attack(engine, instance)
    first = _smite(engine, instance, 1, rolls=[1, 1])
    assert first["ok"] is True, first
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True
    _attack(engine, instance)
    assert _option(engine, instance) is None
    # 第一击的槽真的付了（1 环 1 槽 → 0），第二击只是没有窗口可给。
    assert _slots(instance)["1"] == 0


def test_a_spent_bonus_action_closes_the_window(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 0
    _attack(engine, instance)
    assert _option(engine, instance) is None
    assert _pending(instance) == []


def test_a_parry_that_turns_the_hit_into_a_miss_spends_nothing(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    state = ruleset_runtime.state(instance)["combat"]
    # 拨挡 +30 不是规则值：只为把"命中改判落空"这条路径逼出来，且不依赖
    # 攻击加值的具体数字（任何 d20 结果都会被抬到 AC 之上）。
    state["enemies"]["goblin-1"]["reactions"] = [
        {"id": "parry", "kind": "ac_bonus", "bonus": 30},
    ]
    state["enemies"]["goblin-1"]["armor_class"] = 1
    _attack(engine, instance)
    decision = next(
        row for row in _pending(instance) if row["kind"] == "hit_reaction_spell"
    )
    before = _slots(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "parry-smite",
        "type": "decision.resolve",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": decision["assigned_to"],
        "decision_id": decision["decision_id"],
        "option": "parry",
    }, core.SequenceRng([]))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert not any(
        event["type"] == "dnd2024.decision.pending"
        and event.get("kind") == "melee_hit_spell"
        for event in events
    )
    assert not any(event["type"] == "dnd2024.spell.slot_spent" for event in events)
    assert _conditions(events) == []
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert _slots(instance) == before
    assert not any(row["kind"] == "melee_hit_spell" for row in _pending(instance))


def test_a_reducer_failure_rolls_back_slot_hp_and_the_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _smite(engine, instance, 1, rolls=[1, 1])
    assert resolved["ok"] is True, resolved
    before = (
        deepcopy(ruleset_runtime.state(instance)),
        deepcopy(instance.get_character_sheet("gm")),
        deepcopy(ruleset_runtime.event_ledger(instance)),
    )
    resolved["event_batch"]["events"].append({"type": "unsupported.event"})
    with pytest.raises(EventBatchError):
        engine.apply_batch(instance, resolved["event_batch"])
    assert before == (
        ruleset_runtime.state(instance),
        instance.get_character_sheet("gm"),
        ruleset_runtime.event_ledger(instance),
    )
    applied = _smite(engine, instance, 1, rolls=[1, 1])
    assert applied["ok"] is True, applied
    assert engine.apply_batch(instance, applied["event_batch"])["applied"] is True
