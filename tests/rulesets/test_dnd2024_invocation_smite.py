"""S0-HT1: Eldritch Smite is a declarative hit trigger, not a spell.

The SRD never prints Eldritch Smite as a spell record.  Since S0-HT1 it is a
declarative feature trigger inside the unified post-hit window
(``combat/hit_triggers.py``): zero action, costs one Pact slot through
``hit_trigger_cost`` (``{"spell_slot": "choice"}``) without setting the
spell-cast flag, and the Prone rider is optional, size-gated, and lands after
the damage.  Every trigger row -- feature or spell -- shares the same window.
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
LIFEDRINKER = "feature:lifedrinker"
CAPABILITY = "pact_weapon_bind"

TRIGGER = "feature:eldritch_smite"
LIFEDRINKER_TRIGGER = "feature:lifedrinker"

SWORD = "item:longsword"
SICKLE = "item:sickle"
GOBLIN = "enemy:goblin-1"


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
    """A Warlock with the given invocations, one Pact slot per level."""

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


def _pending(instance) -> list[dict]:
    return ruleset_runtime.state(instance)["combat"]["pending_decisions"]


def _window(instance) -> dict | None:
    return next(
        (row for row in _pending(instance) if row.get("kind") == "hit_trigger"),
        None,
    )


def _option(engine, instance) -> dict | None:
    decision = _window(instance)
    if decision is None:
        return None
    return next(
        (
            row
            for row in decision.get("triggers") or []
            if row.get("trigger_id") == TRIGGER
        ),
        None,
    )


def _row(instance, trigger_id: str) -> dict | None:
    decision = _window(instance)
    if decision is None:
        return None
    return next(
        (
            row
            for row in decision.get("triggers") or []
            if row.get("trigger_id") == trigger_id
        ),
        None,
    )


def _choose(engine, instance, trigger: dict, rolls=()) -> dict:
    decision = _window(instance)
    assert decision is not None
    return core._cast(engine, instance, {
        "type": "decision.resolve",
        "decision_id": decision["decision_id"],
        "option": "choice",
        "trigger": trigger,
    }, rolls=list(rolls))


def _done(engine, instance, rolls=()) -> dict:
    decision = _window(instance)
    assert decision is not None
    return core._cast(engine, instance, {
        "type": "decision.resolve",
        "decision_id": decision["decision_id"],
        "option": "done",
    }, rolls=list(rolls))


def _smite(engine, instance, slot: int = 1, rolls=(), **extra) -> dict:
    return _choose(
        engine, instance,
        {"trigger_id": TRIGGER, "slot_level": slot, **extra},
        rolls=rolls,
    )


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
    assert option["source"] == "feature"
    assert option["feature_id"] == "eldritch_smite"
    # 魔能斩不是法术：零动作、只花 Pact 位、没有施法时间。
    assert option["cost"]["slot"] == ""
    assert option["cost"]["resources"] == [{
        "spell_slot": "choice", "available_levels": [1, 2, 3, 4, 5],
    }]
    assert option["available_slot_levels"] == [1, 2, 3, 4, 5]
    assert option["default_slot_level"] == 1
    assert option["condition"] == {
        "code": "prone", "optional": True, "size_at_most": "huge",
    }
    assert _window(instance)["target_id"] == GOBLIN
    assert _window(instance)["options"] == ["choice", "done"]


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
    # 特性槽支出带 exchange，且不置施法旗标、不占动作。
    slot_spent = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.spell.slot_spent"
    )
    assert slot_spent["exchange"] is True
    assert slot_spent["slot_level"] == slot
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert not economy.get("slot_spell_cast")
    assert economy["bonus_action"] == 1
    assert _slots(instance)[str(slot)] == 0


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
        engine, instance, 1, rolls=[1, 1], condition=True,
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
        engine, instance, 1, rolls=[4, 4], condition=True,
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert _force(events)["amount"] == 8
    assert _conditions(events) == []


def test_the_optional_flag_is_refused_where_it_means_nothing(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    # 非布尔的条件开关直接拒绝；窗口不被消耗，也不花槽。
    refused = _smite(engine, instance, 1, rolls=[1, 1], condition="yes")
    assert refused["ok"] is False
    assert "must be a boolean" in core._refusal(refused)
    # eldritch_smite 没有治疗块，给 heal 即拒。
    refused_heal = _smite(engine, instance, 1, rolls=[1, 1], heal=True)
    assert refused_heal["ok"] is False
    assert "cannot heal" in core._refusal(refused_heal)
    # 旧的意图键不再是白名单一部分。
    refused_key = _smite(engine, instance, 1, rolls=[1, 1], spell_apply_condition=True)
    assert refused_key["ok"] is False
    assert "unknown trigger key" in core._refusal(refused_key)
    assert _window(instance) is not None
    assert _slots(instance)["1"] == 1


# --------------------------------------------------------------------------
# 12-16: done, once per turn, no action cost, parry miss, rollback


def test_declining_keeps_the_slot_and_leaves_no_condition(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    before = _slots(instance)
    resolved = _done(engine, instance)
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert not any(event["type"] == "dnd2024.spell.cast" for event in events)
    assert not any(event["type"] == "dnd2024.spell.slot_spent" for event in events)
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


def test_a_spent_bonus_action_does_not_close_the_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 0
    _attack(engine, instance)
    option = _option(engine, instance)
    assert option is not None
    assert option["cost"]["slot"] == ""
    resolved = _smite(engine, instance, 1, rolls=[1, 1])
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["bonus_action"] == 0
    assert not economy.get("slot_spell_cast")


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
        and event.get("kind") == "hit_trigger"
        for event in events
    )
    assert not any(event["type"] == "dnd2024.spell.slot_spent" for event in events)
    assert _conditions(events) == []
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert _slots(instance) == before
    assert not any(row["kind"] == "hit_trigger" for row in _pending(instance))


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


# --------------------------------------------------------------------------
# 17-20: S0-HT1 unified window with declarative triggers


def test_lifedrinker_and_eldritch_smite_are_picks_in_one_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(
        runtime, SWORD, level=9, features=(PACT, SMITE, LIFEDRINKER),
    )
    _bind(engine, instance)
    _attack(engine, instance)
    window = _window(instance)
    assert window is not None
    ids = [row["trigger_id"] for row in window["triggers"]]
    assert TRIGGER in ids and LIFEDRINKER_TRIGGER in ids
    lifedrinker = _row(instance, LIFEDRINKER_TRIGGER)
    assert lifedrinker["damage_types"] == ["necrotic", "psychic", "radiant"]
    assert lifedrinker["heal"] == {
        "die": "hit_die", "add_ability": "con", "minimum": 1,
    }
    # 第一项：魔能斩（环 1），窗口重开并仍列出饮命者。
    first = _smite(engine, instance, 1, rolls=[1, 1])
    assert first["ok"] is True, first
    events = first["event_batch"]["events"]
    assert any(event["type"] == "dnd2024.decision.pending" for event in events)
    assert not any(event["type"] == "dnd2024.spell.slot_spent" for event in events)
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True
    remaining_ids = [row["trigger_id"] for row in _window(instance)["triggers"]]
    assert TRIGGER not in remaining_ids
    assert LIFEDRINKER_TRIGGER in remaining_ids
    assert _window(instance)["picks"][0]["trigger_id"] == TRIGGER
    # 第二项：饮命者（暗蚀），不治疗。
    second = _choose(
        engine, instance,
        {"trigger_id": LIFEDRINKER_TRIGGER, "damage_type": "necrotic", "heal": False},
        rolls=[1],
    )
    assert second["ok"] is True, second
    events = second["event_batch"]["events"]
    assert any(
        event["type"] == "resource.changed" and event.get("damage_type") == "necrotic"
        for event in events
    )
    assert engine.apply_batch(instance, second["event_batch"])["applied"] is True
    assert _pending(instance) == []
    # 两个触发都按每回合一次记账：同回合下一击不再出现任何一行。
    # 夹具补回攻击动作（模拟同一回合的额外攻击），回合与已用记录不变。
    ruleset_runtime.state(instance)["combat"]["economy"]["action"] = 1
    _attack(engine, instance)
    assert _window(instance) is None


def test_lifedrinker_heal_spends_a_hit_die(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(
        runtime, SWORD, level=9, features=(PACT, LIFEDRINKER),
    )
    _bind(engine, instance)
    # 先掉血，治疗才有可回的空间。
    instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"] = 1
    _attack(engine, instance)
    lifedrinker = _row(instance, LIFEDRINKER_TRIGGER)
    assert lifedrinker is not None
    assert lifedrinker.get("hit_dice_available", 0) > 0
    resolved = _choose(
        engine, instance,
        {"trigger_id": LIFEDRINKER_TRIGGER, "damage_type": "psychic", "heal": True},
        rolls=[1, 3, 4],
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert any(event["type"] == "dnd2024.hit_die.spent" for event in events)
    heal = next(
        event for event in events
        if event["type"] == "resource.changed" and event.get("resource") == "hp"
        and event.get("target_id") == "player:gm"
    )
    assert heal["delta"] > 0
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def test_a_multi_type_trigger_requires_an_explicit_damage_type(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(
        runtime, SWORD, level=9, features=(PACT, LIFEDRINKER),
    )
    _bind(engine, instance)
    _attack(engine, instance)
    refused = _choose(
        engine, instance,
        {"trigger_id": LIFEDRINKER_TRIGGER}, rolls=[],
    )
    assert refused["ok"] is False
    assert "must choose a damage type" in core._refusal(refused)
    bad_type = _choose(
        engine, instance,
        {"trigger_id": LIFEDRINKER_TRIGGER, "damage_type": "fire"}, rolls=[],
    )
    assert bad_type["ok"] is False
    assert "not available" in core._refusal(bad_type)
    assert _window(instance) is not None


def test_legacy_hit_windows_are_rejected_on_load(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    state = ruleset_runtime.state(instance)
    for legacy in ("melee_hit_spell", "hit_choice"):
        broken = deepcopy(state)
        broken["combat"]["pending_decisions"] = [{
            "decision_id": "legacy",
            "kind": legacy,
            "actor_id": "player:gm",
        }]
        with pytest.raises(CombatIntentError, match="legacy"):
            engine._normalize_combat_state(broken)


def test_public_projection_hides_private_trigger_fields(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    from src.rulesets.dnd2024.combat.visibility import public_pending_decision
    decision = _window(instance)
    assert decision is not None
    public = public_pending_decision(
        decision, viewer_id="gm", viewer_is_gm=False,
    )
    assert public is not None
    assert "picks" not in public
    assert "intent_id" not in public
    assert "attack" not in public
    row = next(item for item in public["triggers"] if item["trigger_id"] == TRIGGER)
    assert "owner" not in row
    assert "condition_spec" not in row
    assert row["condition"] == {
        "code": "prone", "optional": True, "size_at_most": "huge",
    }
    assert public_pending_decision(decision, viewer_id="someone-else", viewer_is_gm=False) is None
