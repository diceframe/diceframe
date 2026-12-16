"""S0-HT1: Lifedrinker inside the unified post-hit trigger window.

SRD 5.2.1 p73: "Once per turn when you hit a creature with your pact weapon,
you can deal an extra 1d6 Necrotic, Psychic, or Radiant damage (your choice)
to the creature, and you can expend one of your Hit Point Dice to roll it and
regain a number of Hit Points equal to the roll plus your Constitution
modifier (minimum of 1 Hit Point)."

Originally landed in #1131 as its own ``hit_choice`` window; S0-HT1 folds it
into the one ``hit_trigger`` window (``combat/hit_triggers.py``) beside the
other declarative triggers and the ON_HIT spells.  What these tests pin is the
window behaviour that belongs to Lifedrinker: it opens only on the current
pact weapon after the defender's reaction, the extra damage and the Hit Die
heal are chosen independently, the Hit Die is a canonical character resource
spent exactly once and only when the hit commits, the once-per-turn mark lands
on commit, and the chain order with Savage Attacker / reactions is fixed with
no re-rolling on replay.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from src.engine.player_control import set_control
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.hit_trigger_candidates import (
    actor_hit_dice_pool,
    available_hit_die,
    hit_dice_pool,
)
from src.rulesets.dnd2024.combat.visibility import public_pending_decision
from src.rulesets.dnd2024.features import (
    ClassFeatureError,
    Dnd2024ClassFeatureResolver,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError

import test_dnd2024_invocation_core as core

LOCALE = "en"
WARLOCK = "class:warlock"
PACT = "feature:pact_of_the_blade"
LIFEDRINKER = "feature:lifedrinker"
SMITE = "feature:eldritch_smite"
THIRSTING = "feature:thirsting_blade"
CAPABILITY = "pact_weapon_bind"

SWORD = "item:longsword"
SICKLE = "item:sickle"
GOBLIN = "enemy:goblin-1"
LIFEDRINKER_TRIGGER = "feature:lifedrinker"
SMITE_TRIGGER = "feature:eldritch_smite"
HIT_DIE_EVENT = "dnd2024.hit_die.spent"
USE_EVENT = "dnd2024.feature.used"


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
    runtime: Dnd2024Runtime, *carried: str, level: int = 9,
    features: tuple[str, ...] = (PACT, LIFEDRINKER), cha: int = 18,
):
    engine, instance = core._combat(list(features), level=level)

    for ref in carried:
        _carry(instance, runtime, ref)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["abilities"]["cha"] = cha
    # `core._combat` 直接改等级、不走升级账本，Hit Point Dice 仍是 1 级建卡时的
    # 数字；9 级 Warlock 的角色卡上是 9 颗 d8（升级账本 `advancement.py` 写的就是
    # 这个数），夹具把它补齐，测试读的是"一张 9 级角色卡"的常态。
    sheet["ruleset_character"]["resources"]["hit_dice"] = {"d8": level}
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


def _canonical(instance) -> dict:
    """The live canonical character block that reducers read and write."""

    return instance.get_character_sheet("gm")["ruleset_character"]


def _sync_live_hp(instance) -> None:
    """No-op hook: both the reducer and ``_player_view`` read canonical HP."""

    return None


def _bind(engine, instance, ref: str = SWORD) -> None:
    resolved = core._cast(engine, instance, {
        "type": "class_capability", "capability_id": CAPABILITY, "item_ref": ref,
    })
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    # 绑定契约武器本身是附赠动作；真实牌桌上它发生在开打之前，夹具把这一格
    # 还回去，否则每一击先被"附赠动作已用"顶掉。
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 1


def _attack(engine, instance, ref: str = SWORD, rolls=(15, 4), **extra) -> dict:
    resolved = core._cast(engine, instance, {
        "type": "attack", "weapon_ref": ref, "target_id": GOBLIN, **extra,
    }, rolls=list(rolls))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _pending(instance) -> list[dict]:
    return ruleset_runtime.state(instance)["combat"]["pending_decisions"]


def _window(instance) -> dict | None:
    return next(
        (row for row in _pending(instance) if row["kind"] == "hit_trigger"), None,
    )


def _row(instance, trigger_id: str = LIFEDRINKER_TRIGGER) -> dict | None:
    decision = _window(instance)
    if decision is None:
        return None
    return next(
        (
            row for row in decision.get("triggers") or []
            if row.get("trigger_id") == trigger_id
        ),
        None,
    )


def _resolve_window(
    engine, instance, decision: dict, *, option: str, trigger: dict | None = None,
    rolls=(), **extra,
) -> dict:
    intent = {
        "type": "decision.resolve", "decision_id": decision["decision_id"],
        "submitted_by": decision["assigned_to"], "option": option, **extra,
    }
    if trigger is not None:
        intent["trigger"] = trigger
    return core._cast(engine, instance, intent, rolls=list(rolls))


def _choose(
    engine, instance, trigger: dict, rolls=(), decision: dict | None = None,
) -> dict:
    decision = decision or _window(instance)
    assert decision is not None
    return _resolve_window(
        engine, instance, decision, option="choice", trigger=trigger, rolls=rolls,
    )


def _choose_lifedrinker(engine, instance, rolls=(), **trigger) -> dict:
    return _choose(
        engine, instance,
        {"trigger_id": LIFEDRINKER_TRIGGER, **trigger}, rolls=rolls,
    )


def _done(engine, instance, rolls=(), decision: dict | None = None) -> dict:
    decision = decision or _window(instance)
    assert decision is not None
    return _resolve_window(
        engine, instance, decision, option="done", rolls=rolls,
    )


def _apply(engine, instance, resolved: dict) -> list[dict]:
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _end_turn(engine, instance, actor_id: str = "player:gm") -> list[dict]:
    state = ruleset_runtime.state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"end-{state['version']}", "type": "end_turn",
        "actor_id": actor_id, "expected_version": state["version"],
        "submitted_by": "gm",
    }, core.SequenceRng([]))
    return _apply(engine, instance, resolved)


def _next_player_turn(engine, instance) -> None:
    """End the player's turn, the enemy's turn, and come back to round 2."""

    _end_turn(engine, instance, "player:gm")
    _end_turn(engine, instance, "enemy:goblin-1")


def _rider(events: list[dict], damage_type: str) -> dict:
    return next(
        event for event in events
        if event["type"] == "resource.changed" and event.get("damage_type") == damage_type
        and event.get("feature_id") == "lifedrinker"
    )


def _heal(events: list[dict]) -> dict:
    return next(
        event for event in events
        if event["type"] == "resource.changed" and event.get("healing") is True
    )


def _used(events: list[dict]) -> list[dict]:
    return [event for event in events if event["type"] == USE_EVENT]


# --------------------------------------------------------------------------
# 12: the window opens on a pact-weapon hit, offers the rider, marks on commit


def test_a_pact_weapon_hit_opens_the_hit_trigger_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    decision = _window(instance)
    assert decision is not None
    assert decision["assigned_to"] == "gm"
    assert decision["options"] == ["choice", "done"]
    row = _row(instance)
    assert row is not None
    assert row["trigger_id"] == LIFEDRINKER_TRIGGER
    assert row["source"] == "feature"
    assert row["feature_id"] == "lifedrinker"
    assert row["damage_dice"] == "1d6"
    assert row["damage_types"] == ["necrotic", "psychic", "radiant"]
    assert row["once_per_turn"] is True
    assert row["heal"] == {"die": "hit_die", "add_ability": "con", "minimum": 1}
    # 9 级 Warlock 的 Hit Die 是 d8，角色卡上记了 9 颗；候选窗口报的是"池里
    # 有几颗"和"现在会花哪种骰"。
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 9}
    assert row["hit_die"] == "d8"
    assert row["hit_dice_available"] == 9


def _fresh_round_attack(engine, instance, ref: str, rolls=(15, 4)) -> dict:
    """Next round, so the Attack action is available again."""

    _next_player_turn(engine, instance)
    return _attack(engine, instance, ref, rolls=rolls)


def test_a_non_pact_weapon_miss_and_unarmed_hit_offer_no_window(
    runtime: Dnd2024Runtime,
) -> None:
    # 基础配装里有两把匕首（两个实例），裸 `item:dagger` 在实例寻址下是歧义引用；
    # 这里考的是"命中用的不是契约武器"，用配装里唯一一把未绑定的镰刀即可。
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance, SICKLE)
    assert _pending(instance) == []
    _fresh_round_attack(engine, instance, SICKLE)
    assert _pending(instance) == []
    _fresh_round_attack(engine, instance, "unarmed_strike")
    assert _pending(instance) == []
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance, rolls=(3, 4))
    assert _pending(instance) == []


def test_the_attack_intent_cannot_pre_declare_the_window_rider(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    refused = core._cast(engine, instance, {
        "type": "attack", "weapon_ref": SWORD, "target_id": GOBLIN,
        "rider_damage_type": "psychic",
    }, rolls=[15, 4])
    assert refused["ok"] is False
    assert "rider_damage_type is no longer accepted" in core._refusal(refused)
    # 状态没动：没有命中、没有窗口。
    assert _pending(instance) == []


@pytest.mark.parametrize("damage_type", ["necrotic", "psychic", "radiant"])
def test_each_declared_damage_type_is_rolled_after_the_weapon_damage(
    runtime: Dnd2024Runtime, damage_type: str,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _choose_lifedrinker(
        engine, instance, damage_type=damage_type, rolls=[3],
    )
    events = _apply(engine, instance, resolved)
    assert any(event["type"] == "dnd2024.decision.cleared" for event in events)
    weapon = next(
        event for event in events
        if event["type"] == "resource.changed" and event.get("damage_type") == "slashing"
    )
    used = _used(events)
    assert [event["feature_id"] for event in used] == ["lifedrinker"]
    assert used[0]["round"] == 1 and used[0]["turn_index"] == 0
    rider = _rider(events, damage_type)
    assert weapon["rolls"] == [4]
    assert rider["rolls"] == [3]
    assert rider["amount"] == 3 and rider["delta"] == -3
    assert rider["source_actor_id"] == "player:gm"
    assert rider["owner_ref"] == "class:warlock"
    # 每回合一次的记账紧跟主伤害提交（`_submit_hit_damage`），早于 rider 骰。
    assert events.index(weapon) < events.index(used[0]) < events.index(rider)
    # 主伤害在窗口之前就已掷定（1d8=4 + 固定加值），窗口只追加 1d6。
    assert weapon["amount"] == 8
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 89
    assert _pending(instance) == []


def test_a_critical_hit_doubles_the_rider_dice(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance, rolls=(20, 4))
    decision = _window(instance)
    assert decision["critical"] is True
    resolved = _choose_lifedrinker(
        engine, instance, damage_type="radiant", rolls=[6, 3],
    )
    events = _apply(engine, instance, resolved)
    rider = _rider(events, "radiant")
    assert rider["rolls"] == [6, 3] and rider["critical"] is True
    assert rider["amount"] == 9


def test_resistance_halves_the_rider_and_immunity_drops_it_without_a_use(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    state = ruleset_runtime.state(instance)["combat"]
    # 抗性在攻击前写：窗口开出时 `_actor_view` 的快照会带上它，结算期的
    # `_resist_damage` 也读同一份目标快照。
    state["enemies"]["goblin-1"]["resist_damage_types"] = ["psychic"]
    _attack(engine, instance)
    resolved = _choose_lifedrinker(engine, instance, damage_type="psychic", rolls=[3])
    events = _apply(engine, instance, resolved)
    rider = _rider(events, "psychic")
    assert rider["amount"] == 1 and rider["resisted"] is True
    assert any(event["type"] == USE_EVENT for event in events)

    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    state = ruleset_runtime.state(instance)["combat"]
    state["enemies"]["goblin-1"]["immune_damage_types"] = ["necrotic"]
    _attack(engine, instance)
    resolved = _choose_lifedrinker(engine, instance, damage_type="necrotic", rolls=[3])
    events = _apply(engine, instance, resolved)
    immune = _rider(events, "necrotic")
    # 免疫：rider 伤害事件仍产生，但 amount/delta 都是 0（`_resist_damage` 返回 0）。
    assert immune["amount"] == 0 and immune["delta"] == 0
    assert immune["resisted"] is True
    # 免疫不阻断每回合一次的记账（记账随主伤害提交）。
    assert any(event.get("feature_id") == "lifedrinker" for event in _used(events))


def test_done_submits_the_plain_hit_and_leaves_the_turn_open(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, features=(PACT, THIRSTING, LIFEDRINKER))
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _done(engine, instance)
    events = _apply(engine, instance, resolved)
    assert not any(event.get("feature_id") == "lifedrinker" for event in events)
    assert not any(event["type"] == HIT_DIE_EVENT for event in events)
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 92
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 9}
    # 拒绝不消耗每回合额度：同回合第二击（Thirsting Blade 的额外攻击）仍有窗口。
    _attack(engine, instance)
    assert _window(instance) is not None


def test_the_choice_is_once_per_turn_and_resets_on_the_next_turn(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, features=(PACT, THIRSTING, LIFEDRINKER))
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _choose_lifedrinker(engine, instance, damage_type="necrotic", rolls=[1, 2])
    _apply(engine, instance, resolved)
    _attack(engine, instance)
    assert _pending(instance) == []
    _next_player_turn(engine, instance)
    assert ruleset_runtime.state(instance)["combat"]["round"] == 2
    _attack(engine, instance)
    assert _window(instance) is not None


def test_public_projection_hides_internal_fields_of_the_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    decision = _window(instance)
    shown = public_pending_decision(
        decision, viewer_id=decision["assigned_to"], viewer_is_gm=False,
    )
    assert shown is not None
    row = next(
        item for item in shown["triggers"]
        if item["trigger_id"] == LIFEDRINKER_TRIGGER
    )
    assert "owner" not in row
    assert row["damage_types"] == ["necrotic", "psychic", "radiant"]
    assert "next_decision" not in shown
    assert "hit_riders" not in shown["damage_event"]
    # GM 看到的是完整权威决策。
    gm = public_pending_decision(decision, viewer_is_gm=True)
    gm_row = next(
        item for item in gm["triggers"]
        if item["trigger_id"] == LIFEDRINKER_TRIGGER
    )
    assert gm_row["owner"] == "class:warlock"


# --------------------------------------------------------------------------
# 13: the Hit Die heal is a separate optional choice on the same hit


def test_heal_only_spends_a_hit_die_and_closes_the_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    sheet = _canonical(instance)
    sheet["resources"]["hp"] = sheet["resources"]["max_hp"] - 2
    _sync_live_hp(instance)
    _attack(engine, instance)
    resolved = _choose_lifedrinker(engine, instance, heal=True, rolls=[6])
    events = _apply(engine, instance, resolved)
    # 没有选伤害类型就没有 1d6 附伤，也没有第二个伤害事件。
    assert not any(
        event["type"] == "resource.changed" and event.get("feature_id") == "lifedrinker"
        and event.get("target_id") == GOBLIN
        for event in events
    )
    spent = next(event for event in events if event["type"] == HIT_DIE_EVENT)
    heal = _heal(events)
    # Con 13 → +1；Roll 6 → 7，但只差 2 点满血，实际回复 2。
    assert spent["die"] == "d8" and spent["before_count"] == 9 and spent["after_count"] == 8
    assert spent["roll"] == 6 and spent["actor_id"] == "player:gm"
    assert heal["target_id"] == "player:gm"
    assert heal["rolls"] == [6, 1] and heal["heal_bonus"] == 1
    assert heal["amount"] == 2 and heal["delta"] == 2 and heal["actual_heal"] == 2
    assert heal["feature_id"] == "lifedrinker"
    assert events.index(spent) < events.index(heal)
    assert _canonical(instance)["resources"]["hp"] == sheet["resources"]["max_hp"]
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 8}
    # 只治疗也算"用掉了"每回合一次的选择。
    assert [event["feature_id"] for event in _used(events)] == ["lifedrinker"]
    assert ruleset_runtime.state(instance)["combat"]["feature_usage"]["player:gm"][
        "feature_ids"
    ] == ["lifedrinker"]


def test_heal_respects_the_minimum_of_one_hit_point(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    sheet = _canonical(instance)
    sheet["abilities"]["con"] = 8
    sheet["resources"]["hp"] = sheet["resources"]["max_hp"] - 3
    _sync_live_hp(instance)
    _attack(engine, instance)
    resolved = _choose_lifedrinker(engine, instance, heal=True, rolls=[1])
    events = _apply(engine, instance, resolved)
    heal = _heal(events)
    # Roll 1 + Con −1 = 0 → 最低 1 HP。
    assert heal["rolls"] == [1, -1] and heal["amount"] == 1 and heal["delta"] == 1
    assert _canonical(instance)["resources"]["hp"] == sheet["resources"]["max_hp"] - 2


def test_a_full_hp_heal_still_spends_the_die(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    sheet = _canonical(instance)
    before = sheet["resources"]["hp"]
    _attack(engine, instance)
    resolved = _choose_lifedrinker(engine, instance, heal=True, rolls=[5])
    events = _apply(engine, instance, resolved)
    spent = next(event for event in events if event["type"] == HIT_DIE_EVENT)
    heal = _heal(events)
    assert spent["roll"] == 5 and spent["after_count"] == 8
    assert heal["amount"] == 0 and heal["delta"] == 0 and heal["rolls"] == [5, 1]
    assert _canonical(instance)["resources"]["hp"] == before
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 8}


def test_damage_and_heal_are_independent_choices(runtime: Dnd2024Runtime) -> None:
    # 两者都选：伤害骰先、治疗骰后，两组各只在各自的位置掷。
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    sheet = _canonical(instance)
    sheet["resources"]["hp"] = sheet["resources"]["max_hp"] - 2
    _sync_live_hp(instance)
    _attack(engine, instance)
    resolved = _choose_lifedrinker(
        engine, instance, damage_type="psychic", heal=True, rolls=[5, 3],
    )
    events = _apply(engine, instance, resolved)
    rider = _rider(events, "psychic")
    spent = next(event for event in events if event["type"] == HIT_DIE_EVENT)
    heal = _heal(events)
    assert rider["rolls"] == [5] and spent["roll"] == 3 and heal["rolls"] == [3, 1]
    assert events.index(rider) < events.index(spent) < events.index(heal)
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 87
    assert _canonical(instance)["resources"]["hp"] == _canonical(instance)["resources"]["max_hp"]


def test_no_hit_point_dice_left_refuses_the_heal(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    sheet = _canonical(instance)
    sheet["resources"]["hit_dice"] = {"d8": 0}
    _attack(engine, instance)
    assert _row(instance)["hit_dice_available"] == 0
    before = (deepcopy(sheet), deepcopy(ruleset_runtime.state(instance)))
    refused = _choose(
        engine, instance, {"trigger_id": LIFEDRINKER_TRIGGER, "heal": True}, rolls=[],
    )
    assert refused["ok"] is False
    assert "no Hit Point Dice left" in core._refusal(refused)
    assert before == (_canonical(instance), ruleset_runtime.state(instance))
    # 没有骰仍可选伤害。
    resolved = _choose_lifedrinker(
        engine, instance, damage_type="psychic", rolls=[5],
    )
    events = _apply(engine, instance, resolved)
    assert _rider(events, "psychic")["amount"] == 5
    assert not any(event["type"] == HIT_DIE_EVENT for event in events)


def test_cannot_regain_hp_blocks_the_heal_but_spends_and_rolls_the_die(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    sheet = _canonical(instance)
    sheet.setdefault("conditions", {})["cannot_regain_hp"] = True
    sheet["resources"]["hp"] = sheet["resources"]["max_hp"] - 4
    _sync_live_hp(instance)
    _attack(engine, instance)
    resolved = _choose_lifedrinker(engine, instance, heal=True, rolls=[6])
    events = _apply(engine, instance, resolved)
    spent = next(event for event in events if event["type"] == HIT_DIE_EVENT)
    heal = _heal(events)
    assert spent["roll"] == 6 and spent["after_count"] == 8
    assert heal["amount"] == 0 and heal["delta"] == 0
    assert heal["blocked_by"] == "cannot_regain_hp"
    assert _canonical(instance)["resources"]["hp"] == sheet["resources"]["max_hp"] - 4
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 8}


def test_the_spent_die_follows_the_pool_order_and_canonical_state(
    runtime: Dnd2024Runtime,
) -> None:
    assert available_hit_die({"d8": 0, "d10": 2}) == ("d10", 10)
    assert available_hit_die({"d10": 0, "d8": 1, "d6": 1}) == ("d6", 6)
    assert available_hit_die({}) == ("", 0)
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    sheet = _canonical(instance)
    sheet["resources"]["hit_dice"] = {"d6": 1, "d8": 2}
    _attack(engine, instance)
    row = _row(instance)
    assert row["hit_die"] == "d6"
    assert row["hit_dice_available"] == 3
    resolved = _choose_lifedrinker(engine, instance, heal=True, rolls=[2])
    events = _apply(engine, instance, resolved)
    spent = next(event for event in events if event["type"] == HIT_DIE_EVENT)
    assert spent["die"] == "d6" and spent["before_count"] == 1 and spent["after_count"] == 0
    assert _canonical(instance)["resources"]["hit_dice"] == {"d6": 0, "d8": 2}


def test_a_shaped_actors_string_hit_dice_does_not_hide_the_canonical_pool(
    runtime: Dnd2024Runtime,
) -> None:
    # Wild Shape keeps the character's Hit Point Dice, but `_shaped_view`
    # writes the form's hit-dice text ("2d8") into the actor view's slot.
    # The canonical sheet still owns the pool, so heal availability must not
    # silently drop to zero while shaped.
    assert hit_dice_pool({"hit_dice": "2d8"}) == {}
    assert hit_dice_pool({"hit_dice": {"d8": 3}}) == {"d8": 3}
    assert hit_dice_pool({}) == {}
    engine, instance = _warlock(runtime, SWORD)
    _canonical(instance)["resources"]["hit_dice"] = {"d8": 3, "d6": 1}
    shaped = {"kind": "player", "actor_id": "player:gm", "hit_dice": "2d8"}
    assert actor_hit_dice_pool(engine, instance, shaped) == {"d8": 3, "d6": 1}
    # An actor with no canonical sheet falls back to the view's mapping.
    enemy = {"kind": "enemy", "actor_id": "enemy:goblin-1", "hit_dice": "2d8"}
    assert actor_hit_dice_pool(engine, instance, enemy) == {}
    assert actor_hit_dice_pool(
        engine, instance, {"kind": "enemy", "hit_dice": {"d6": 2}},
    ) == {"d6": 2}


def test_residual_hit_choice_declaration_keys_fail_closed(
    runtime: Dnd2024Runtime,
) -> None:
    runtime_bundle = runtime.load_bundle(LOCALE)
    for edit, message in (
        ({"hit_choice_mode": "window"}, "unknown invocation key: hit_choice_mode"),
        ({"hit_choice_heal": {"die": "d8"}}, "unknown invocation key: hit_choice_heal"),
        ({"hit_trigger_heal": {"die": "d8"}}, "invalid hit trigger declaration"),
    ):
        entities = deepcopy(runtime_bundle.entities)
        catalog = entities["class_feature_catalog"]["srd_class_features"]
        row = next(
            item for item in catalog["classes"]["warlock"]["features"]
            if item.get("id") == "lifedrinker"
        )
        row["parameters"].update(edit)
        with pytest.raises(ClassFeatureError, match=message):
            Dnd2024ClassFeatureResolver(replace(runtime_bundle, entities=entities))


def test_the_combat_spend_is_not_undone_by_a_short_rest_and_replays_once(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _choose_lifedrinker(
        engine, instance, damage_type="psychic", heal=True, rolls=[5, 3],
    )
    _apply(engine, instance, resolved)
    # 同一批事件再应用一次：幂等，不再扣骰也不再治疗。
    again = engine.apply_batch(instance, resolved["event_batch"])
    assert again["applied"] is False and again["duplicate"] is True
    sheet = _canonical(instance)
    assert sheet["resources"]["hit_dice"] == {"d8": 8}
    # 短休不额外返还战斗里花掉的 Hit Die（它只按 `hit_die_rolls` 再花）。
    rested = runtime.complete_rest(None, {"ruleset_character": sheet}, "short", {})
    assert rested["character"]["ruleset_character"]["resources"]["hit_dice"] == {"d8": 8}


@pytest.mark.parametrize(
    "bad,message",
    [
        ({"damage_type": "force"}, "the declared damage type is not available"),
        ({"heal": False}, "a hit trigger must choose a damage type"),
        ({"damage_type": "psychic", "heal": "yes"}, "trigger.heal must be a boolean"),
        ({"damage_type": "psychic", "excess": 1}, "unknown trigger key"),
    ],
)
def test_malformed_choices_are_refused_without_moving_state(
    runtime: Dnd2024Runtime, bad: dict, message: str,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    before = deepcopy(ruleset_runtime.state(instance))
    refused = _choose(
        engine, instance, {"trigger_id": LIFEDRINKER_TRIGGER, **bad},
    )
    assert refused["ok"] is False
    assert message in core._refusal(refused)
    assert ruleset_runtime.state(instance) == before
    assert _window(instance) is not None


def test_a_missing_or_empty_choice_object_is_refused(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    decision = _window(instance)
    refused = _choose(engine, instance, {}, decision=decision)
    assert refused["ok"] is False
    assert "a hit trigger must be an object" in core._refusal(refused)
    refused = _resolve_window(
        engine, instance, decision, option="choice",
    )
    assert refused["ok"] is False
    assert "a hit trigger must be an object" in core._refusal(refused)


def test_an_unknown_option_is_refused(runtime: Dnd2024Runtime) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    refused = _resolve_window(
        engine, instance, _window(instance), option="spend",
    )
    assert refused["ok"] is False
    assert "pending decision or option is invalid" in core._refusal(refused)


def test_a_forged_hit_die_spend_fails_closed_and_rolls_back(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    _attack(engine, instance)
    resolved = _choose_lifedrinker(engine, instance, heal=True, rolls=[3, 6])
    forged = deepcopy(resolved["event_batch"])
    spent = next(event for event in forged["events"] if event["type"] == HIT_DIE_EVENT)
    spent["after_count"] = 7
    before = (
        deepcopy(ruleset_runtime.state(instance)),
        deepcopy(_canonical(instance)),
    )
    with pytest.raises(EventBatchError):
        engine.apply_batch(instance, forged)
    assert before == (ruleset_runtime.state(instance), _canonical(instance))
    # 原批次仍然可以一次落地。
    _apply(engine, instance, resolved)
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 8}


def test_the_ai_hosted_seat_takes_the_rider_but_never_spends_the_die(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD)
    _bind(engine, instance)
    set_control(instance, "gm", "ai")
    _attack(engine, instance)
    decision = _window(instance)
    assert decision is not None and decision["assigned_to"] == "gm"
    automatic = engine.next_automatic_intent(instance)
    assert automatic["type"] == "decision.resolve"
    assert automatic["option"] == "choice"
    # 托管席位替玩家掷伤害骰，但不替玩家花 Hit Point Die。
    assert automatic["trigger"] == {
        "trigger_id": "feature:lifedrinker", "damage_type": "necrotic",
    }
    events = _apply(engine, instance, core._cast(engine, instance, automatic, rolls=[2]))
    assert _rider(events, "necrotic")["amount"] == 2
    assert not any(event["type"] == HIT_DIE_EVENT for event in events)
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 9}


# --------------------------------------------------------------------------
# 14: the window chains with reactions, Savage Attacker and forced choices


def test_lifedrinker_and_smite_chain_in_one_window_in_a_fixed_order(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, features=(PACT, SMITE, LIFEDRINKER))
    _bind(engine, instance)
    sheet = _canonical(instance)
    sheet["resources"]["hp"] = sheet["resources"]["max_hp"] - 1
    _sync_live_hp(instance)
    _attack(engine, instance)
    window = _window(instance)
    assert window is not None
    ids = [row["trigger_id"] for row in window["triggers"]]
    assert SMITE_TRIGGER in ids and LIFEDRINKER_TRIGGER in ids
    assert [row["kind"] for row in _pending(instance)] == ["hit_trigger"]
    first = _choose_lifedrinker(
        engine, instance, damage_type="psychic", heal=True, rolls=[3, 5],
    )
    first_events = _apply(engine, instance, first)
    pending = next(
        event for event in first_events if event["type"] == "dnd2024.decision.pending"
    )
    assert pending["kind"] == "hit_trigger"
    assert [row["trigger_id"] for row in pending["triggers"]] == [SMITE_TRIGGER]
    assert [row["kind"] for row in _pending(instance)] == ["hit_trigger"]
    # 选择了但还没 done：伤害、治疗、次数都还没落地。
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 9}
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 100
    assert ruleset_runtime.state(instance)["combat"].get("feature_usage") in ({}, None)

    # 第二项选魔能斩（1 环）：提交按固定序列消耗——rider 1d6（3）、
    # Smite 2d8（[2, 3]）+ 治疗骰（5）。
    second = _choose(engine, instance, {
        "trigger_id": SMITE_TRIGGER, "slot_level": 1,
    }, rolls=[3, 2, 3, 5])
    assert second["ok"] is True, second
    # 同一批事件再解析一次：掷骰由服务端按同一序列重放，事件逐字相同。
    replay = _choose(engine, instance, {
        "trigger_id": SMITE_TRIGGER, "slot_level": 1,
    }, rolls=[3, 2, 3, 5])
    assert replay["ok"] is True
    assert replay["event_batch"]["events"] == second["event_batch"]["events"]
    events = _apply(engine, instance, second)
    kinds = [event["type"] for event in events]
    weapon = next(
        event for event in events
        if event["type"] == "resource.changed" and event.get("damage_type") == "slashing"
    )
    rider = _rider(events, "psychic")
    used = _used(events)[0]
    spent = next(event for event in events if event["type"] == HIT_DIE_EVENT)
    heal = _heal(events)
    force = next(
        event for event in events
        if event["type"] == "resource.changed" and event.get("damage_type") == "force"
    )
    # 顺序：主伤害 → 每回合一次记账（紧随提交）→ rider 骰 → Smite 骰 → 治疗骰。
    order = [weapon, used, rider, force, spent, heal]
    assert [events.index(item) for item in order] == sorted(events.index(item) for item in order)
    assert kinds.count("dnd2024.decision.pending") == 0
    # RNG 顺序：尾段 rider 1d6 → Smite 2d8 → 治疗 d8。
    assert weapon["rolls"] == [4]
    assert force["rolls"] == [2, 3] and force["amount"] == 5
    assert rider["rolls"] == [3]
    assert spent["roll"] == 5
    assert heal["rolls"] == [5, 1]
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 8}
    assert _canonical(instance)["resources"]["hp"] == _canonical(instance)["resources"]["max_hp"]
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 84
    assert _pending(instance) == []


def test_done_leaves_lifedrinker_and_smite_available(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(
        runtime, SWORD,
        features=(PACT, THIRSTING, SMITE, LIFEDRINKER),
    )
    _bind(engine, instance)
    _attack(engine, instance)
    events = _apply(engine, instance, _done(engine, instance))
    assert not any(event.get("feature_id") == "lifedrinker" for event in events)
    assert not any(event["type"] == HIT_DIE_EVENT for event in events)
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 9}
    assert "lifedrinker" not in str(
        ruleset_runtime.state(instance)["combat"].get("feature_usage")
    )
    # 同回合第二击：两项可选触发都还在（done 不消耗额度）。
    _attack(engine, instance)
    pending = _window(instance)
    assert pending is not None
    ids = [row["trigger_id"] for row in pending["triggers"]]
    assert LIFEDRINKER_TRIGGER in ids and SMITE_TRIGGER in ids
    resolved = _choose(engine, instance, {
        "trigger_id": SMITE_TRIGGER, "slot_level": 1,
    }, rolls=[1, 1])
    smite_events = _apply(engine, instance, resolved)
    assert not any(event.get("feature_id") == "lifedrinker" for event in smite_events)
    assert not any(event["type"] == HIT_DIE_EVENT for event in smite_events)
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 9}


def test_a_parry_that_turns_the_hit_into_a_miss_skips_the_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, features=(PACT, SMITE, LIFEDRINKER))
    _bind(engine, instance)
    state = ruleset_runtime.state(instance)["combat"]
    state["enemies"]["goblin-1"]["reactions"] = [{"id": "parry", "kind": "ac_bonus", "bonus": 30}]
    state["enemies"]["goblin-1"]["armor_class"] = 1
    _attack(engine, instance)
    assert [row["kind"] for row in _pending(instance)] == ["hit_reaction_spell"]
    reaction = _pending(instance)[0]
    resolved = core._cast(engine, instance, {
        "type": "decision.resolve", "decision_id": reaction["decision_id"],
        "submitted_by": reaction["assigned_to"], "option": "parry",
    }, rolls=[])
    parry_events = _apply(engine, instance, resolved)
    assert not any(event.get("kind") == "hit_trigger" for event in parry_events)
    assert _pending(instance) == []
    assert _canonical(instance)["resources"]["hit_dice"] == {"d8": 9}
    assert ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 100


def test_a_parry_that_still_hits_opens_the_hit_trigger_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, features=(PACT, SMITE, LIFEDRINKER))
    _bind(engine, instance)
    state = ruleset_runtime.state(instance)["combat"]
    # 拨挡 +1、AC 5：d20=15 命中总数仍过线，只不是重击。
    state["enemies"]["goblin-1"]["reactions"] = [{"id": "parry", "kind": "ac_bonus", "bonus": 1}]
    state["enemies"]["goblin-1"]["armor_class"] = 5
    _attack(engine, instance)
    reaction = next(row for row in _pending(instance) if row["kind"] == "hit_reaction_spell")
    resolved = core._cast(engine, instance, {
        "type": "decision.resolve", "decision_id": reaction["decision_id"],
        "submitted_by": reaction["assigned_to"], "option": "parry",
    }, rolls=[])
    events = _apply(engine, instance, resolved)
    pending = next(
        event for event in events if event["type"] == "dnd2024.decision.pending"
    )
    assert pending["kind"] == "hit_trigger"
    assert [row["kind"] for row in _pending(instance)] == ["hit_trigger"]


def test_the_hit_trigger_does_not_need_a_bonus_action(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, features=(PACT, LIFEDRINKER))
    _bind(engine, instance)
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 0
    _attack(engine, instance)
    # 饮命者不需要附赠动作。
    assert [row["kind"] for row in _pending(instance)] == ["hit_trigger"]
    resolved = _choose_lifedrinker(engine, instance, damage_type="radiant", rolls=[4])
    events = _apply(engine, instance, resolved)
    assert _rider(events, "radiant")["amount"] == 4
    assert not any(event["type"] == "dnd2024.decision.pending" for event in events)
    assert _pending(instance) == []


def test_savage_attacker_is_offered_before_the_hit_trigger_window(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _warlock(runtime, SWORD, features=(PACT, LIFEDRINKER))
    _bind(engine, instance)
    # 专长在战斗 view 建立之后加进角色卡：feature 解析看的是 canonical 卡。
    _canonical(instance).setdefault("features", {}).setdefault("feat_refs", []).append(
        "feat:savage_attacker",
    )
    _attack(engine, instance)
    pending = next(
        row for row in _pending(instance) if row["kind"] == "savage_attacker"
    )
    assert pending is not None
    assert _window(instance) is None
    declined = _resolve_window(
        engine, instance, pending, option="decline",
    )
    events = _apply(engine, instance, declined)
    follow_up = next(
        event for event in events if event["type"] == "dnd2024.decision.pending"
    )
    assert follow_up["kind"] == "hit_trigger"
    assert _row(instance) is not None
