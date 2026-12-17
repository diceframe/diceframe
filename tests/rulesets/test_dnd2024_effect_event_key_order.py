# -*- coding: utf-8 -*-
"""事件键序基线：``condition.applied`` 的字段顺序是存档契约。

为什么单开一组：`assert events == [{...}]` 用的是 dict 相等，字段顺序变了照样绿。
S0-EFFECT1 第 3 步要把特性侧接到统一渲染器，接线前后的事件必须**逐字**一致，
所以先把现状录下来——这些值是接线之前（HEAD）的真实输出，改代码时它们不该动。

一条记录对应一个**发射点**，不是一条规则：不同特性各自的旧顺序不同
（`duration` 有时在 `source_actor_id` 前、有时在后），把它们抹成一种顺序
就是改写事件流。
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng
from test_dnd2024_active_buffs import (
    MONK_ABILITIES,
    RANGER_ABILITIES,
    _activate,
    _build,
    _full_monk,
    _setup,
    _start,
)
from test_dnd2024_channel_control import _capability, _of_type, _two_enemies
from test_dnd2024_long_effects import _barbarian


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def ranger14(bundle):
    return _build(
        Dnd2024Runtime(), bundle, "class:ranger", 14, RANGER_ABILITIES,
        ["skill:perception", "skill:survival", "skill:stealth"],
        "equipment_package:ranger_a",
    )


@pytest.fixture(scope="module")
def monk18(bundle):
    return _build(
        Dnd2024Runtime(), bundle, "class:monk", 18, MONK_ABILITIES,
        ["skill:acrobatics", "skill:stealth"], "equipment_package:monk_b",
    )


def _applied(events: list[dict]) -> list[dict]:
    return _of_type(events, "condition.applied")


# ---------------------------------------------------------------------------
# 1. Nature's Veil（`ongoing_effects._self_invisible_events`）
# ---------------------------------------------------------------------------


def test_natures_veil_key_order_is_recorded(ranger14) -> None:
    engine, instance = _setup(ranger14)
    _start(engine, instance)
    applied = _applied(_activate(engine, instance, "natures_veil"))
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration",
        "turns_remaining", "source_actor_id", "feature_id",
    ]


# ---------------------------------------------------------------------------
# 2. Superior Defense（`ongoing_effects._resistance_all_events`）
# ---------------------------------------------------------------------------


def test_superior_defense_key_order_is_recorded(monk18) -> None:
    engine, instance = _setup(_full_monk(monk18))
    _start(engine, instance)
    applied = _applied(_activate(engine, instance, "superior_defense"))
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration",
        "duration_minutes", "duration_rounds",
        "expires_at_minute", "expires_at_round",
        "resist_all_except", "ends_on_incapacitated",
        "source_actor_id", "feature_id",
    ]


# ---------------------------------------------------------------------------
# 3. Intimidating Presence（`ongoing_effects._intimidating_presence_events`）
# ---------------------------------------------------------------------------


def test_intimidating_presence_key_order_is_recorded(bundle) -> None:
    engine, instance = _setup(_barbarian(bundle, 14))
    _start(engine, instance, enemies=_two_enemies())
    resolved = _capability(
        engine, instance, "intimidating_presence", [1, 1],
        target_ids=["enemy:goblin-1"],
    )
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])
    applied = _applied(resolved["event_batch"]["events"])
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "turns_remaining",
        "source_actor_id", "feature_id", "channel_effect", "save_repeat",
    ]


# ---------------------------------------------------------------------------
# 4. Steady Aim（`features.kinds._resolve_steady_aim`）
# ---------------------------------------------------------------------------


def test_steady_aim_key_order_is_recorded() -> None:
    from src.rulesets.dnd2024 import Dnd2024Runtime as _Runtime
    from test_dnd2024_d20_skills import _combat as rogue_combat, _rogue

    runtime = _Runtime()
    engine, instance = rogue_combat(runtime, _rogue(runtime, 3))
    resolved = engine.resolve_intent(instance, {
        "intent_id": "cap-steady_aim",
        "type": "class_capability",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "capability_id": "steady_aim",
    }, SequenceRng([1, 1, 1, 1]))
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])
    applied = _applied(resolved["event_batch"]["events"])
    assert len(applied) == 2
    # 第一条不带 `source_actor_id`，第二条带：同一处理器里两次独立拼装，
    # 这不是笔误，是既有的写法。接线时要么保留这个不对称，要么承认改了事件流。
    assert list(applied[0]) == ["type", "target_id", "condition", "duration"]
    assert list(applied[1]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
    ]


# ---------------------------------------------------------------------------
# 5-6. 武器精通（`_mastery_commit_events` → `_apply_effect_items`）
#
# 精通的两种分支在接入前各有自己的顺序：
#   save_condition：`type, target_id, condition, duration, source_actor_id`
#   apply_condition：`type, target_id, condition, duration, …`
# 接入唯一应用点之后，两者都被写成 `source_actor_id` 在前——`duration` 与
# `source_actor_id` 互换了位置。那是顺序漂移，不是改进。
# ---------------------------------------------------------------------------


def test_topple_orders_duration_before_the_source() -> None:
    from test_dnd2024_weapon_mastery import _applied, _attack, _instance

    _runtime, engine, instance = _instance(
        equipment=["item:battleaxe"], abilities={"str": 16},
    )
    events = _attack(engine, instance, weapon="item:battleaxe", rolls=[15, 4, 2])
    applied = _applied(events, "prone")
    assert list(applied) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
    ]


def test_a_plain_mastery_condition_orders_duration_before_the_source() -> None:
    from test_dnd2024_weapon_mastery import _applied, _attack, _instance

    _runtime, engine, instance = _instance(
        equipment=["item:longsword"], abilities={"str": 16},
    )
    events = _attack(engine, instance, weapon="item:longsword", rolls=[15, 4])
    applied = _applied(events, "next_attack_disadvantage")
    assert list(applied) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
    ]


# ---------------------------------------------------------------------------
# 7. Hurl Through Hell（`hit_resolution` 里发，没有对应 action）
#
# 这条是"放 feature 级而不是 actions[]"的直接理由：它唯一的 action 是
# `restore_feature_use`，真正的效应挂在命中结算里。
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def fiend14(bundle):
    from test_dnd2024_long_effects import _fiend

    return _fiend(bundle, 14)


def test_hurl_through_hell_key_order_is_recorded(fiend14) -> None:
    """效果来自内容声明；`banishment` 仍由来源补。

    同一份数据里原本写着 `condition_turns: 1`，而代码硬编码 `turns_remaining: 2`
    ——那条参数从来没被读过。迁移时按 SRD 文本（"until the end of your next
    turn"）统一成 2 轮，事件本身不变。
    """

    from test_dnd2024_channel_control import _attack

    engine, instance = _setup(fiend14)
    _start(engine, instance, enemies=_two_enemies())
    events, _decisions = _attack(
        engine, instance, "item:dagger",
        dice=[20, 1, 1] + [6] * 8, hurl_through_hell=True,
    )
    applied = _applied(events)
    assert len(applied) == 1
    assert applied[0]["condition"] == "incapacitated"
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "turns_remaining",
        "source_actor_id", "feature_id", "banishment",
    ]


# ---------------------------------------------------------------------------
# 8. Abjure Foes：`turn_choice_limit` 与 `ends_on_damage` 走条件 meta
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def paladin9(bundle):
    from test_dnd2024_channel_control import _paladin_sheet

    return _paladin_sheet(bundle, 9)


def test_abjure_foes_key_order_is_recorded(paladin9) -> None:
    """三选一限制与"受伤即结束"都是条件的附加字段，跟 meta 一起落顶层。"""

    engine, instance = _setup(paladin9)
    _start(engine, instance, enemies=_two_enemies())
    # Charisma modifier 决定目标数（+2），所以要给两个目标。
    resolved = _capability(
        engine, instance, "abjure_foes", [3, 3],
        target_ids=["enemy:goblin-1", "enemy:goblin-2"],
    )
    assert resolved["ok"] is True, resolved
    engine.apply_batch(instance, resolved["event_batch"])
    applied = _applied(resolved["event_batch"]["events"])
    assert len(applied) == 2
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "turns_remaining",
        "source_actor_id", "feature_id", "channel_effect",
        "ends_on_damage", "turn_choice_limit",
    ]


# ---------------------------------------------------------------------------
# 9. Sacred Weapon：光照声明随条件走，武器绑定数据由来源补
#
# 它不是 class_capability，而是由"使用这件武器的第一次攻击"触发。
# ---------------------------------------------------------------------------


def test_sacred_weapon_key_order_is_recorded(paladin9) -> None:
    from test_dnd2024_channel_control import MELEE, _attack

    engine, instance = _setup(paladin9)
    _start(engine, instance, enemies=_two_enemies())
    events, _ = _attack(engine, instance, MELEE, activate_sacred_weapon=True)
    applied = [
        row for row in _applied(events) if row["condition"] == "sacred_weapon"
    ]
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "duration_minutes",
        "expires_at_minute", "weapon_ref", "bonus", "ability",
        "damage_type_choices", "bright_light_radius", "dim_light_beyond",
        "light_automation", "source_actor_id", "feature_id",
    ]


# ---------------------------------------------------------------------------
# 10-14. 机制类与 GM：item 在代码里构造，但形状同样归发射点声明
# ---------------------------------------------------------------------------


def _events(engine, instance, intent: dict, rolls=()) -> list[dict]:
    state = ruleset_runtime.state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"key-order-{state['version']}-{intent.get('type')}",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": "gm",
        **intent,
    }, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    return resolved["event_batch"]["events"]


def test_gm_condition_orders_source_before_duration(monk18) -> None:
    """GM 裁定的来源是 `source: "gm"`，不是 `source_actor_id`。"""

    engine, instance = _setup(monk18)
    _start(engine, instance, enemies=_two_enemies())
    events = _events(engine, instance, {
        "type": "gm_condition", "action": "apply",
        "target_id": "enemy:goblin-1", "condition": "poisoned",
        "duration": "combat",
    })
    applied = _applied(events)
    assert len(applied) == 1
    assert list(applied[0]) == ["type", "target_id", "condition", "source", "duration"]


def test_a_durationless_gm_condition_has_no_duration_key(monk18) -> None:
    """GM 没说多久 = 没有期限，不冒充本场战斗。"""

    engine, instance = _setup(monk18)
    _start(engine, instance, enemies=_two_enemies())
    events = _events(engine, instance, {
        "type": "gm_condition", "action": "apply",
        "target_id": "enemy:goblin-1", "condition": "poisoned",
    })
    applied = _applied(events)
    assert list(applied[0]) == ["type", "target_id", "condition", "source"]


@pytest.mark.parametrize("intent_type,condition", [
    ("dodge", "dodging"), ("disengage", "disengaged"),
])
def test_dodge_and_disengage_share_the_plain_order(monk18, intent_type, condition) -> None:
    engine, instance = _setup(monk18)
    _start(engine, instance, enemies=_two_enemies())
    events = _events(engine, instance, {
        "type": intent_type, "actor_id": "player:gm",
    })
    applied = _applied(events)
    assert len(applied) == 1
    assert applied[0]["condition"] == condition
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
    ]


# ---------------------------------------------------------------------------
# 15-16. Brutal Strike：三条互不相同的顺序，其中一条没有 duration
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def berserker_runtime():
    return Dnd2024Runtime()


def test_staggering_blow_orders_both_conditions(berserker_runtime) -> None:
    """两条一起落：豁免劣势是消费型（没有 `duration`），反应封锁有时限。"""

    from test_dnd2024_attack_state import _attack, _combat, barbarian

    engine, instance = _combat(
        berserker_runtime, {"gm": barbarian(17)}, initiative={"gm": 20},
    )
    events = _attack(
        engine, instance, weapon_ref="item:greataxe", reckless_attack=True,
        brutal_strike=True, brutal_strike_effects=["staggering"],
        rolls=[12, 3, 5, 5],
    )
    applied = {row["condition"]: row for row in _applied(events)}
    assert list(applied["next_save_disadvantage"]) == [
        "type", "target_id", "condition", "source_actor_id", "source_feature",
    ]
    assert list(applied["opportunity_attack_blocked"]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
        "source_feature",
    ]


def test_hamstring_and_sundering_keep_the_attack_bonus_in_place(
    berserker_runtime,
) -> None:
    """sundering 的 +5 排在 `source_feature` 之前，hamstring 没有这个键。"""

    from test_dnd2024_attack_state import _attack, _combat, barbarian

    engine, instance = _combat(
        berserker_runtime, {"gm": barbarian(17)}, initiative={"gm": 20},
    )
    events = _attack(
        engine, instance, weapon_ref="item:greataxe", reckless_attack=True,
        brutal_strike=True, brutal_strike_effects=["hamstring", "sundering"],
        rolls=[12, 3, 5, 5],
    )
    applied = {row["condition"]: row for row in _applied(events)}
    assert list(applied["hamstrung"]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
        "source_feature",
    ]
    assert list(applied["sundered"]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
        "attack_bonus", "source_feature",
    ]


# ---------------------------------------------------------------------------
# 17-18. Rage（时长由另一条特性改写）与 Divine Sense（感知窗口）
# ---------------------------------------------------------------------------


def test_rage_key_order_is_recorded(bundle) -> None:
    from test_dnd2024_long_effects import _barbarian

    engine, instance = _setup(_barbarian(bundle, 5))
    _start(engine, instance, enemies=_two_enemies())
    resolved = _capability(engine, instance, "rage", [])
    assert resolved["ok"] is True, resolved
    applied = _applied(resolved["event_batch"]["events"])
    assert len(applied) == 1
    assert applied[0]["condition"] == "rage"
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "turns_remaining",
        "sustained_this_turn", "established", "source_actor_id",
    ]


def test_divine_sense_key_order_is_recorded(paladin9) -> None:
    engine, instance = _setup(paladin9)
    _start(engine, instance, enemies=_two_enemies())
    resolved = _capability(engine, instance, "divine_sense", [])
    assert resolved["ok"] is True, resolved
    applied = _applied(resolved["event_batch"]["events"])
    assert len(applied) == 1
    assert applied[0]["condition"] == "divine_sense"
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "duration_minutes",
        "expires_at_minute", "range_ft", "creature_types",
        "ends_on_incapacitated", "source_actor_id", "feature_id",
    ]


# ---------------------------------------------------------------------------
# 19. Hide：`ends_on` 排在末尾（攻击、造成伤害或施法即暴露）
# ---------------------------------------------------------------------------


def test_hide_key_order_is_recorded() -> None:
    from test_dnd2024_cunning_action import _hide, _instance as rogue_instance

    _runtime, engine, instance = rogue_instance()
    result = _hide(instance, engine, [13])
    applied = [
        row for row in _applied(result["event_batch"]["events"])
        if row["condition"] == "invisible"
    ]
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
        "ends_on",
    ]
    assert applied[0]["ends_on"] == ["attack_roll", "damage_dealt", "spell_cast"]


# ---------------------------------------------------------------------------
# 20. Cunning Strike：`turn_choice_limit` 进条件 meta，DC 快照进 upkeep
# ---------------------------------------------------------------------------


def test_cunning_strike_key_order_is_recorded() -> None:
    from test_dnd2024_cunning_strike import _attack, _grant_advantage, _instance as rogue

    _runtime, engine, instance = rogue(level=14)
    _grant_advantage(instance)
    events = _attack(engine, instance, rolls=[15] + [3] * 20, effects=["daze"])
    applied = [row for row in _applied(events) if row["condition"] == "dazed"]
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
        "source_feature", "turn_choice_limit",
    ]


# ---------------------------------------------------------------------------
# 21. Turn Undead：两条条件一起落，带"逃离谁"
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def cleric5(bundle):
    from test_dnd2024_channel_control import _cleric_sheet

    return _cleric_sheet(bundle, 5)


def test_turn_undead_key_order_is_recorded(cleric5) -> None:
    from test_dnd2024_channel_control import TURN_DICE, _apply, _capability, _enemy

    engine, instance = _setup(cleric5)
    _start(engine, instance, enemies=[_enemy(creature_type="undead", hp=80)])
    events = _apply(engine, instance, _capability(
        engine, instance, "turn_undead", TURN_DICE,
        target_ids=["enemy:goblin-1"],
    ))
    applied = [row for row in _applied(events) if row["condition"] == "frightened"]
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "turns_remaining",
        "source_actor_id", "feature_id", "channel_effect", "ends_on_damage",
        "ends_on_source_incapacitated", "flees_from",
    ]


# ---------------------------------------------------------------------------
# 22. Superior Hunter's Defense：买下"同类型伤害抵抗"，抗性列表在来源之后
# ---------------------------------------------------------------------------


def test_sustained_resistance_key_order_is_recorded() -> None:
    from test_dnd2024_hunters_defense import _fight, _let_goblin_attack, _resolve

    engine, instance = _fight()
    _let_goblin_attack(engine, instance)
    events = _resolve(engine, instance, "feature")
    applied = [row for row in _applied(events) if row["condition"] == "hunters_defense"]
    assert len(applied) == 1
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "resist_damage_types",
        "source_actor_id", "feature_id",
    ]



# ---------------------------------------------------------------------------
# 24. upkeep 的两种维护者落在同一条事件上（专注归属 + 豁免快照）
#
# 第 4 步（维护者接进回合推进）的消费侧是存量代码；这里锁的是"形状接上了"：
# `upkeep.concentration` 与 `upkeep.repeat_save` 经渲染器变成事件字段，
# 顺序由 ORDER_SPELL 决定。hold_person 是唯一同时带两者的法术。
# ---------------------------------------------------------------------------


def test_upkeep_fields_land_in_one_event() -> None:
    from test_dnd2024_hold_person import cast, event_of, new_combat

    _runtime, engine, instance = new_combat()
    result = cast(
        engine, instance, "spell:hold_person", 2, ["enemy:goblin-1"], rolls=[1],
    )
    applied = event_of(result, "condition.applied", condition="paralyzed")
    assert applied["duration"] == "concentration"
    assert applied["concentration_owner"] == "player:gm"
    assert applied["save_repeat"]["ability"] == "wis"
    assert applied["save_repeat"]["dc"] > 0
    # 施放侧的顺序：`duration` 先，来源与五个快照依次在后。
    assert list(applied) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
        "concentration_owner", "source_spell_ref", "source_spell_level",
        "save_repeat",
    ]


# ---------------------------------------------------------------------------
# 25. 区域结算落下的条件与施放路径**逐字**同形
#
# 结算原来自拼一份 `condition.applied`，于是"同一条状态由法术落下还是由区域
# 落下"在存档里是两种事件。接上渲染器后键序由 ORDER_SPELL 一份决定；这里用
# `list(event)` 断言——`dict` 相等对键序无声通过，那正是 S0-EFFECT1 掉过的坑。
# ---------------------------------------------------------------------------


def test_a_settlement_condition_uses_the_cast_order() -> None:
    """stinking_cloud 落毒：形状与施放侧相同，含来源法术与专注归属。"""

    from test_dnd2024_geo_settlement import ENEMY, PLAYER, _advance, _cast, _combat

    engine, instance = _combat()
    _cast(engine, instance, rolls=[])
    events = _advance(engine, instance)

    applied = [
        event for event in _applied(events)
        if event.get("target_id") == ENEMY
    ]
    assert len(applied) == 1, events
    assert list(applied[0]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
        "concentration_owner", "source_spell_ref", "source_spell_level",
    ]
    assert applied[0]["concentration_owner"] == PLAYER
