"""S0-EFFECT1：载荷的唯一形状（v2）与读时归一。

三条硬要求：

1. **未知字段拒绝**，不丢弃——#905 的 30 键静默蒸发就是丢弃造成的；
2. **全集比对**：48 条法术效果的每一个键都必须有归宿（casting / item），
   不是"抽查几个载荷字段"；
3. **事件形状不变**：`render_effect` 产出的字典与迁移前逐字一致。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.rulesets.dnd2024.combat.effect_items import (
    DAMAGE_FIELDS,
    EFFECT_FIELDS_V2,
    EFFECT_PAYLOADS,
    LIFETIME_EXPIRING,
    LIFETIME_INSTANT,
    LIFETIME_MAINTAINED,
    SPELL_CASTING_SECTIONS,
    ORDER_INNATE_SORCERY,
    ORDER_RIDER,
    ORDER_SMITE_OF_PROTECTION,
    ORDER_SPELL,
    ORDER_WARDING,
    SPELL_EFFECT_KEYS,
    EffectSource,
    damage_is_shared,
    duration_of,
    lifetime_of,
    normalize_effect_item,
    normalize_mastery_row,
    normalize_outcome_row,
    normalize_rider,
    normalize_spell_effect,
    render_effect,
    validate_effect_item,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError

CATALOG = json.loads(
    (Path(__file__).resolve().parents[2]
     / "templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json"
     ).read_text(encoding="utf-8")
)
EFFECTS = CATALOG["spell_effects"]


# ---------------------------------------------------------------------------
# 旧 rider → v2
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("raw, expected", [
    ({"kind": "condition", "condition": "poisoned"},
     {"condition": {"code": "poisoned"}}),
    ({"kind": "prone"}, {"condition": {"code": "prone"}}),
    ({"kind": "grapple", "escape_dc": 12, "max_target_size": "medium"},
     {"condition": {"code": "grappled", "escape_dc": 12},
      "gate": {"size_at_most": "medium"}}),
    ({"kind": "push", "distance": 10}, {"push": {"feet": 10}}),
    ({"kind": "condition", "condition": "restrained",
      "save": {"ability": "dex", "dc": 13}, "duration": "target_turn_end"},
     {"condition": {"code": "restrained"},
      "gate": {"save": {"ability": "dex", "dc": 13}},
      "lifetime": {"duration": "target_turn_end"}}),
    ({"condition": "prone", "save_repeat": "wis"},
     {"condition": {"code": "prone"}, "upkeep": {"repeat_save": "wis"}}),
])
def test_legacy_riders_normalise_into_the_v2_shape(raw, expected) -> None:
    assert normalize_effect_item(raw) == expected


def test_an_unknown_kind_is_not_guessed() -> None:
    """认不出来就返回 None：半懂的施加比不施加更坏。"""

    assert normalize_effect_item({"kind": "teleport", "distance": 30}) is None
    assert normalize_effect_item("rubbish") is None


def test_an_unknown_field_is_refused_not_dropped() -> None:
    """静默丢弃未知字段 = 调用方以为施加了，其实没有。"""

    with pytest.raises(Exception):
        normalize_effect_item({"kind": "prone", "surprise": 1})


def test_normalisation_is_idempotent() -> None:
    """应用点会对已经是 v2 的 item 再归一一次，必须稳定。"""

    once = normalize_effect_item({"kind": "grapple", "escape_dc": 12})
    assert normalize_effect_item(once) == once


def test_a_v2_item_is_validated_not_trusted() -> None:
    validate_effect_item({"condition": {"code": "prone"}}, "test")
    with pytest.raises(Exception):
        validate_effect_item({"condition": {"code": "prone", "nope": 1}}, "test")
    # 只有维度、没有载荷 = 空效果。
    with pytest.raises(Exception):
        validate_effect_item({"gate": {"size_at_most": "small"}}, "test")
    # 字段闭集之外的东西不能混进来。
    with pytest.raises(Exception):
        validate_effect_item({"condition": {"code": "prone"}, "legacy": 1}, "test")


def test_lifetime_has_three_tiers() -> None:
    assert lifetime_of({"damage": {"dice": "1d6", "type": "fire"}}) == LIFETIME_INSTANT
    assert lifetime_of({
        "condition": {"code": "prone"},
        "lifetime": {"duration": "target_turn_end"},
    }) == LIFETIME_EXPIRING
    # 需维护也有到期点，区别在于有没有维护者（重掷 / 专注）。
    assert lifetime_of({
        "condition": {"code": "paralyzed"},
        "upkeep": {"repeat_save": "wis"},
    }) == LIFETIME_MAINTAINED


def test_the_declared_source_survives_normalisation() -> None:
    """事件里的 `source_rider` 由生产方声明，不靠条件名反推。

    `{"kind":"condition","condition":"prone"}` 与 `{"kind":"prone"}` 归一后虽然
    得到同一个 item，但 `source` 各自保留原值——这正是"事件一字不动"的手段。
    """

    assert normalize_rider({"kind": "condition", "condition": "prone"}) == (
        "condition", {"condition": {"code": "prone"}},
    )
    assert normalize_rider({"kind": "prone"}) == (
        "prone", {"condition": {"code": "prone"}},
    )


def test_a_kind_less_item_declares_its_own_source() -> None:
    assert normalize_rider({"push": 10}) == ("push", {"push": {"feet": 10}})
    assert normalize_rider({"condition": "poisoned"}) == (
        "condition", {"condition": {"code": "poisoned"}},
    )


# ---------------------------------------------------------------------------
# 渲染：事件形状不变
# ---------------------------------------------------------------------------


def test_condition_renders_the_same_event_the_old_path_emitted() -> None:
    events = render_effect(
        {"condition": {"code": "prone"}, "lifetime": {"duration": "target_turn_end"}},
        source=EffectSource(source_rider="prone", order=ORDER_RIDER),
        target_id="goblin-1", source_actor_id="hero",
        expires_after=2,
    )
    assert events == [{
        "type": "condition.applied", "target_id": "goblin-1",
        "condition": "prone", "source_actor_id": "hero",
        "source_rider": "prone", "duration": "target_turn_end",
        "expires_after": 2,
    }]
    # 键序也录下来：`source_actor_id` 在 `duration` 之前，这与法术侧相反，
    # 是 rider 这一支的历史顺序。dict 相等看不出差别，所以单独断言一次。
    assert list(events[0]) == [
        "type", "target_id", "condition", "source_actor_id",
        "source_rider", "duration", "expires_after",
    ]


def test_a_source_less_condition_omits_the_rider_key() -> None:
    """武器精通与 save_action 结果行没有 rider 种类，事件里就没有这个键。"""

    events = render_effect(
        {"condition": {"code": "prone"}, "lifetime": {"duration": "until_stand"}},
        source=EffectSource(order=ORDER_RIDER),
        target_id="goblin-1", source_actor_id="hero",
    )
    assert list(events[0]) == [
        "type", "target_id", "condition", "source_actor_id", "duration",
    ]


def test_push_renders_a_forced_position_change() -> None:
    """推挤双写：`feet` + `away_from` 是几何输入，`distance` 是有符号旧字段。

    迁移前三处推挤各写一半（rider 只有 `distance`，法术只有 `feet`/`away_from`
    ——它连 `distance` 都没有），reducer 两种都认，所以丢哪一半都不会立刻报错，
    只会让 2D 输入退化成一个符号。形状统一后只有一个发射点，两边都写。
    """

    events = render_effect(
        {"push": {"feet": 10}},
        target_id="goblin-1", source_actor_id="hero", direction=-1,
    )
    assert events == [{
        "type": "dnd2024.position.changed", "actor_id": "goblin-1",
        "feet": 10, "away_from": "hero",
        "distance": -10, "forced": True, "source_rider": "push",
    }]


def test_condition_meta_rides_on_the_event_but_cannot_overwrite_the_core() -> None:
    events = render_effect(
        {"condition": {"code": "frightened", "escape_dc": 13,
                       "meta": {"condition": "forged", "turn_choice_limit": ["move"]}}},
        source=EffectSource(order=ORDER_RIDER),
        target_id="goblin-1", source_actor_id="hero",
    )
    assert events[0]["escape_dc"] == 13
    assert events[0]["turn_choice_limit"] == ["move"]
    # 核心字段由 item 的形状决定，meta 不能改写成另一个条件。
    assert events[0]["condition"] == "frightened"


def test_a_spell_condition_carries_the_casting_snapshot() -> None:
    """法术条件事件与迁移前逐字一致：来源法术、环阶、时长文本、重复豁免 DC。

    这五个值由施放当刻决定（环阶 / 超魔法 / 施法属性），目录数据里没有；
    它们走 `EffectSource` 的施放字段，不走 item——否则 `hold_person` 的 3 轮要在两个
    地方各换算一次，而 Extended Spell 翻倍只知道其中一处。
    """

    events = render_effect(
        {"condition": {"code": "paralyzed"},
         "lifetime": {"duration": "1_minute", "ends_on": ["save_success"]},
         "upkeep": {"concentration": True, "repeat_save": "wis"}},
        target_id="goblin-1", source_actor_id="hero",
        source=EffectSource(
            ref="spell:hold_person", level=4, duration_text="1_minute",
            save_dc=15, resist_types=("fire",), order=ORDER_SPELL,
        ),
    )
    assert events == [{
        "type": "condition.applied", "target_id": "goblin-1",
        "condition": "paralyzed",
        "duration": "1_minute",
        "source_actor_id": "hero",
        "concentration_owner": "hero",
        "source_spell_ref": "spell:hold_person",
        "source_spell_level": 4,
        "ends_on": ["save_success"],
        "resist_damage_types": ["fire"],
        "save_repeat": {"ability": "wis", "dc": 15},
    }]
    # 施放侧的键序：`duration` 在 `source_actor_id` 之前，与 rider 相反；
    # 三个可选键（ends_on / resist / save_repeat）夹在快照与末尾之间。
    assert list(events[0]) == [
        "type", "target_id", "condition", "duration", "source_actor_id",
        "concentration_owner", "source_spell_ref", "source_spell_level",
        "ends_on", "resist_damage_types", "save_repeat",
    ]


def test_remove_condition_only_removes_what_the_target_has() -> None:
    """撤销只对真的挂在目标身上的条件发事件。

    无条件撤销一条不存在的条件，日志里会多出一次没发生过的移除，而状态没变——
    这种"事件说做了、状态说没做"的分叉最难查。
    """

    item = {"remove_condition": ["poisoned", "blinded"]}
    assert render_effect(
        item, target_id="goblin-1", source_actor_id="hero",
        present_conditions={"poisoned"},
    ) == [{
        "type": "condition.removed", "target_id": "goblin-1", "condition": "poisoned",
    }]
    assert render_effect(
        item, target_id="goblin-1", source_actor_id="hero", present_conditions=(),
    ) == []


def test_spell_effects_are_rendered_in_removal_then_application_order() -> None:
    """`protection_from_poison` 同一刻解除 poisoned 并挂上 poison_resistant。

    顺序不是风格问题：item 列表的顺序就是事件流的顺序，而事件流是存档。
    """

    _, items = normalize_spell_effect(EFFECTS["protection_from_poison"])
    assert [next(iter(item)) for item in items][:2] == ["remove_condition", "condition"]


# ---------------------------------------------------------------------------
# 武器精通 → v2
# ---------------------------------------------------------------------------


def test_mastery_payload_kinds_become_items_and_the_trigger_face_does_not() -> None:
    """`on` / `requires_damage` 说的不是"目标身上落什么"。

    触发面留在注册表里、由命中流程判断；item 只留载荷。命中侧给条件类条目
    构造 entry 时本来就不再带 `kind`，所以没有 kind 而带 condition 的条目
    按"施加条件"读——这条默认以前也写在命中流程里。
    """

    assert normalize_mastery_row({
        "kind": "apply_condition", "on": "hit", "requires_damage": True,
        "condition": "next_attack_advantage", "duration": "after_next_attack",
    }) == ("", {
        "condition": {"code": "next_attack_advantage"},
        "lifetime": {"duration": "after_next_attack"},
    })
    assert normalize_mastery_row({
        "kind": "push", "on": "hit", "feet": 10, "size_at_most": "large",
    }) == ("", {"push": {"feet": 10}, "gate": {"size_at_most": "large"}})


def test_mastery_save_condition_carries_its_gate() -> None:
    """Topple 的豁免是 `gate.save`：DC 由命中方算好写入，没有 DC 就不落地。"""

    assert normalize_mastery_row({
        "kind": "save_condition", "on": "hit", "ability": "con",
        "condition": "prone", "duration": "until_stand", "dc": 13,
    }) == ("", {
        "condition": {"code": "prone"},
        "lifetime": {"duration": "until_stand"},
        "gate": {"save": {"ability": "con", "dc": 13}},
    })
    # 没有 DC = 声明有误：fail closed，而不是造一次必然失败的豁免。
    assert normalize_mastery_row({
        "kind": "save_condition", "condition": "prone", "duration": "until_stand",
    }) is None


def test_mastery_kinds_that_change_settlement_are_not_payloads() -> None:
    for raw in (
        {"kind": "miss_damage"},                  # graze：改失败面的结算
        {"kind": "light_extra_as_action"},         # nick：改经济
        {"kind": "granted_attack", "target_within_ft": 5},  # cleave：授予一次攻击
    ):
        assert normalize_mastery_row(raw) is None


# ---------------------------------------------------------------------------
# 法术：全集比对。不写"共 N 键"——N 每次登记都会变，守卫比的是集合。
# ---------------------------------------------------------------------------


#: 已登记、但装运数据里还没有一条声明用到的键。
#:
#: `direction_deg` 是 `area_settlement` 建区域时的**默认朝向**（意图没给角度就用
#: 声明里这个，固定朝向的区域需要它），但今天没有任何一条装运区域把它写死在数据
#: 里——朝向是每次施放的决定。留这一条是因为它有读取者（`area_settlement`），
#: 而不是"以后可能有人用"。`length_ft` / `width_ft` 曾在这里（S0-GEO5 时还没有
#: 线），S0-AOE1 的 `lightning_bolt` 进来后它们变成"有人用"，豁免随之收窄——
#: 这正是上一版留下的那句"第一条线数据进来时删掉"。
UNAUTHORED_GEOMETRY_KEYS = frozenset({"direction_deg"})


def test_the_shipped_spell_effects_only_use_declared_keys() -> None:
    """新增一个没登记的键 = fail closed，而不是悄悄丢掉。

    "用到了"要算上**结算里的效果项**：`settlements[].effect_items[]` 是同一套
    v2 item，`thunderwave` 的 10 尺推动就写在那里。只数顶层键会让 `push` 变成
    "声明了没人用"，而它其实有人读——把守卫读窄不等于守卫更严。
    """

    used: set[str] = set()
    for effect in EFFECTS.values():
        used |= set(effect)
        for rule in effect.get("settlements") or ():
            if not isinstance(rule, dict):
                continue
            for item in rule.get("effect_items") or ():
                if isinstance(item, dict):
                    used |= set(item) & EFFECT_PAYLOADS
    assert used == set(SPELL_EFFECT_KEYS) - UNAUTHORED_GEOMETRY_KEYS, (
        f"unplaced: {sorted(used - SPELL_EFFECT_KEYS)}, "
        f"declared-but-unused: "
        f"{sorted(set(SPELL_EFFECT_KEYS) - used - UNAUTHORED_GEOMETRY_KEYS)}"
    )


def test_every_shipped_spell_effect_accounts_for_every_key() -> None:
    """硬指标：48 条效果，逐条逐键都必须有归宿。

    上一版这条用例只断言"6 个载荷字段不在 casting 里"，于是 16 条法术、30 个键
    在拆分时蒸发也照绿。这里改成：**每个键要么进 casting，要么被某个 item 接住**。
    """

    assert len(EFFECTS) >= 48
    for key, effect in EFFECTS.items():
        casting, items = normalize_spell_effect(effect)
        # 1) casting 是分区的：每个分区的每个键都必须真的属于该分区。
        for section, picked in casting.items():
            assert set(picked) <= SPELL_CASTING_SECTIONS[section], (key, section)
        placed = {field for picked in casting.values() for field in picked}
        # 2) 任何没有进 casting 的键，必须由 item 承载；两者之和等于原键集合。
        missing = sorted(
            field for field in effect
            if field not in placed and not _item_covers(field, items, effect)
        )
        assert not missing, f"{key}: {missing} 既不在 casting 也不在任何 item 里"


def _item_covers(field: str, items: list[dict], effect: dict) -> bool:
    """这个键是否被某个 item（含维度）接住。

    按"字段 → item 位置"的对应关系判，不按取值判——取值相等是巧合，位置才是契约。
    """

    payload_of = {
        "damage": "damage", "damage_type": "damage", "half_on_success": "damage",
        "damage_type_choice": "damage",
        # 未命中溅一半由施放层在未命中之后单独渲染成一个 damage 实例
        # （`_spell_miss_half_event`），与 `condition_on_success` 同一模式：
        # 不是 item 的键，但归宿是 item 的位置。
        "half_on_miss": "damage",
        # S0-SUMMON S3: a construct strike adds the ability modifier to a
        # damage item; healing spells add it to a heal item.
        "healing": "heal", "add_spell_ability": ("heal", "damage"),
        # S0-SP: Power Word Heal's prone reaction rider rides the heal item.
        "prone_reaction_stand": "heal",
        "temp_hp": "temp_hp",
        "condition": "condition",
        # S0-MV S4：变形法术没有 `condition` 项，`condition_duration` 落进
        # 每个 item 的 `lifetime.duration`；两种归宿都算它被接住。
        "condition_duration": ("condition", "lifetime"),
        # 成功豁免分支由施放层在成功之后单独渲染成同一个 condition 载荷。
        "condition_on_success": "condition",
        "ends_on": "condition",
        # S0-END：伤害何时结束状态，与 `ends_on` 同层（归一进 `lifetime`，
        # 由 condition 载荷落地到状态实例）。它不是 casting 的直接键，
        # 也没有别的 item 接它，所以归宿是 condition。
        "ends_on_damage": "condition",
        "removes_conditions": "remove_condition",
        "push": "push",
        "armor_class_bonus": "modifier",
        "resist_choice": "modifier",
        "extra_damage": "extra_damage",
        "extra_damage_creature_types": "extra_damage",
        "marks_target": "mark", "mark_damage": "mark", "mark_damage_type": "mark",
        "mark_duration_hours": "mark", "mark_retarget_range": "mark",
        "mark_find_skills": "mark",
        "target_scope": "scope",
        # S0-SP fill：`level` 有两个归宿——遮蔽区归一进 `zone`（改名 obscurement），
        # 结算区的遮蔽等级随 `area` 载荷原样保留，所以两边都要认。
        "level": ("zone", "area"), "radius_ft": "zone", "magical": "zone",
        "darkness": "zone",
        "shape": "area", "size_ft": "area", "settlements": "area",
        "origin_mode": "area",
        # 地面的价格是区域自己的事实（它随区域到期而消失），所以归宿是 area
        # 载荷，不是某个 item：它不产生事件，也就没有 item 可落。
        "difficult_terrain": "area",
        # S0-SP zone_cells S3：锚定/移动与每回合去重都是区域自己的声明
        # （`AREA_ORDER` 收进 `area` 载荷），与 level 同层。
        "anchor": "area", "self_driven_ft": "area", "once_per_turn": "area",
        # S0-SP zone_cells S5：光环的速度减半与“放过谁”同样是区域声明。
        "speed_halved": "area", "designates_unaffected": "area",
        # 线的两个尺寸也由 `area` 载荷接住（`AREA_ORDER = AREA_GEOMETRY_KEYS +
        # settlements`）。漏了这两条，"线"的声明会在"每个键都要有归宿"这条
        # 硬指标上被判成无处安放——`lightning_bolt` 进来时才第一次暴露。
        "length_ft": "area", "width_ft": "area",
        # S0-GEO6：墙的哪一侧热。与长宽同层——它是形状事实，由 `area` 载荷
        # 带过去（`AREA_GEOMETRY_KEYS` 已登记），不是某个 item 的键。
        "wall_side": "area",
        # S0-GEO15：墙的三个通道事实也是区域声明，由 `area` 载荷接住。
        "blocks_movement": "area", "blocks_sight": "area", "blocks_light": "area",
        "save_repeat": "upkeep",
        "concentration": "upkeep",
        # S0-SP8：重复豁免的时点。它与 `save_repeat` 同层（维护方式的一部分），
        # 但**不**与它同键：一条条件可以回合开始付款、回合结束才豁免。
        "save_repeat_at": "upkeep",
        # S0-SP7：法术活着时还能再用一次的动作。归宿是 upkeep，与专注同层。
        "repeat": "upkeep",
        # S0-MV S3：传送的同行者与失败落点由 teleport 项位置接住（v2 只画
        # 传送距离，两条声明由结算层的 `teleport.teleport_plan` 读）。
        "companions": "teleport", "failed_arrival": "teleport",
        # S0-MV S4：形态类型与临时 HP 退出归 form 项位置（结算由
        # `polymorph.form_cast_events` 读）。
        "form_creature_type": "form", "form_ends_on_temp_hp": "form",
        # S0-SUMMON S1：九个 summon_* 声明键由 summon 项位置接住（v2 只画
        # kind，其余由 `summoning.summon_plan` 读）。
        "summon_kind": "summon", "summon_form_pool": "summon",
        "summon_template": "summon", "summon_creature_types": "summon",
        "summon_initiative": "summon", "summon_can_attack": "summon",
        "summon_dismiss_on": "summon", "summon_replaces": "summon",
        "summon_shares_resist": "summon",
        # S0-SUMMON S4: remains summons (animate_dead / create_undead).
        "summon_remains_forms": "summon", "summon_counts": "summon",
        "summon_control": "summon", "summon_night_only": "summon",
        # S0-SUMMON S3: the three construct keys are carried by the
        # `construct` payload (placement and strike are read by
        # `spell_constructs`).
        "construct_cost": "construct", "construct_move_ft": "construct",
        "construct_reach_ft": "construct",
        # S0-SP revive: Gentle Repose freeze minutes and revive window rides
        # the preserve / revive payload positions.
        "preserve_minutes": "preserve", "max_dead_minutes": "revive",
        # 自愈由伤害派生：它随一次伤害发生，所以归宿是 damage 项的位置。
        "heal_self_fraction": "damage",
        "duration_rounds": "lifetime",
        "save": "gate", "target_creature_types": "gate",
    }
    where = payload_of.get(field)
    if where == "scope":
        return any("scope" in item for item in items)
    if where is None:
        return False
    places = where if isinstance(where, tuple) else (where,)
    return any(place in item for place in places for item in items)


def test_an_area_spell_normalises_into_one_area_item() -> None:
    """区域法术的效应写在 `settlements` 里，归一收成一个 `area` 载荷。

    不拆成 condition / damage 项：同一块地的一次豁免同时决定"受伤"和"倒地"，
    拆开就变成两次独立判定。载荷原样保留，几何键按 `AREA_GEOMETRY_KEYS` 的顺序。

    豁免写在结算层、效应写在 `effect_items` 里：一次结算只有一次豁免，它管的是
    "这几件事一起过没过"；而 `8d6` 与"倒地"是那一次判定的两个后果，各自成项。
    """

    _, items = normalize_spell_effect(EFFECTS["fireball"])
    assert items == [{
        "area": {
            "shape": "sphere",
            "size_ft": 20,
            "settlements": [{
                "at": "on_create",
                "subject": "all",
                "save": "dex",
                "effect_items": [{
                    "damage": {
                        "dice": "8d6", "type": "fire", "half_on_success": True,
                        # "each creature … takes 8d6"：一组骰，圈里共用。
                        "shared_roll": True,
                    },
                }],
            }],
        },
    }]
    validate_effect_item(items[0], "spell fireball")


def test_an_area_spells_settlement_condition_is_not_a_condition_item() -> None:
    """`grease` 的 `prone` 在结算里，不是"无条件落地"的 `condition` 项。

    这一条盯的是"两套词被顺手合并"：把 settlements 里的 `condition` 提到顶格，
    就会让区域里的目标在进入前先被打上一次倒地。
    """

    _, items = normalize_spell_effect(EFFECTS["grease"])
    assert [item for item in items if "condition" in item] == []
    area = next(item["area"] for item in items if "area" in item)
    assert [
        settlement["effect_items"][0]["condition"]["code"]
        for settlement in area["settlements"]
    ] == ["prone", "prone"]
    # 区域能活多久仍是 item 的事：10 轮写在 `lifetime` 上，不是写在结算里。
    assert next(item["lifetime"] for item in items if "area" in item) == {"rounds": 10}


def test_an_area_item_rejects_geometry_it_does_not_know() -> None:
    """子键闭集：拼错的几何键不能被悄悄接受（它会被读的一方忽略）。"""

    with pytest.raises(CombatIntentError):
        validate_effect_item(
            {"area": {"shape": "sphere", "size_ftt": 20, "settlements": [{}]}},
            "typo",
        )
    with pytest.raises(CombatIntentError):
        validate_effect_item({"area": {"size_ft": 20, "settlements": [{}]}}, "no shape")
    with pytest.raises(CombatIntentError):
        validate_effect_item({"area": {"shape": "sphere", "settlements": []}}, "no settlements")


def test_a_demanding_spell_keeps_its_meaning() -> None:
    """挑几条最难的：结算里的推挤、条件移除、7 键标记、遮蔽等级。"""

    # 推挤写在结算的效果项里（区域一次豁免、两件事），所以看的是 area 载荷
    # 里的 `settlements`，而不是顶层 item——顶层 push 的拼法已经不再有数据用。
    _, items = normalize_spell_effect(EFFECTS["thunderwave"])
    area = next(item["area"] for item in items if "area" in item)
    assert area["settlements"][0]["effect_items"] == [
        {"damage": {"dice": "2d8", "type": "thunder",
                    "half_on_success": True, "shared_roll": True}},
        {"push": {"feet": 10}},
    ]

    _, items = normalize_spell_effect(EFFECTS["protection_from_poison"])
    assert any(item.get("remove_condition") == ["poisoned"] for item in items)

    _, items = normalize_spell_effect(EFFECTS["hunter_s_mark"])
    mark = next(item["mark"] for item in items if "mark" in item)
    assert mark["damage"] and mark["duration_hours"] and mark["retarget_ft"]

    _, items = normalize_spell_effect(EFFECTS["fog_cloud"])
    assert any(item.get("zone", {}).get("obscurement") for item in items)

    # 传送不是"没有效应"：`misty_step` 的位移距离就是射程。
    _, items = normalize_spell_effect(EFFECTS["misty_step"])
    assert items == [{"teleport": {"feet": 30}, "scope": "self"}]

    # 变形也不是"没有效应"：整块 stat block 替换收成一个 `form` 载荷，
    # 声明值原样带过去（`form_cast_events` 在结算时读目录原文）。
    _, items = normalize_spell_effect(EFFECTS["polymorph"])
    assert items == [{
        "form": {"creature_type": "beast", "ends_on_temp_hp": True},
        "gate": {"save": {"ability": "wis"}},
        "lifetime": {"duration": "concentration"},
        "upkeep": {"concentration": True},
    }]


def test_a_form_payload_needs_a_creature_type_and_a_boolean_flag() -> None:
    for bad in (
        {"creature_type": "", "ends_on_temp_hp": True},
        {"ends_on_temp_hp": True},
        {"creature_type": "beast", "ends_on_temp_hp": "yes"},
        {"creature_type": "beast", "ends_on_temp_hp": 1},
        {"creature_type": "beast", "extra": True},
    ):
        with pytest.raises(CombatIntentError):
            validate_effect_item({"form": bad}, "spell test")
    validate_effect_item(
        {"form": {"creature_type": "beast", "ends_on_temp_hp": False}}, "spell test",
    )


def test_every_produced_spell_item_is_a_legal_v2_item() -> None:
    """归一器的产出必须过闭集校验，否则"形状统一"只是换了个写法。

    这条用例同时盯着两件事：新增载荷忘了写渲染/校验，以及某条法术的字段组合
    造出形状之外的 item（`fog_cloud` 的 `zone` 只有遮蔽等级、没有半径，就是
    校验器第一版会误杀的形状）。
    """

    for key, effect in EFFECTS.items():
        _, items = normalize_spell_effect(effect)
        for item in items:
            validate_effect_item(item, f"spell {key}")


def test_no_spell_ends_up_without_an_effect() -> None:
    """48 条法术里没有任何一条"没有效应"。

    早先 `spare_the_dying` / `dispel_magic` / `revivify` 三条产出空列表——不是
    它们不该被收，而是归一器漏了分支：它们的效应全部写在 `mode` 上，数据里
    没有多余的字段可读。
    """

    dry = [key for key, effect in EFFECTS.items() if not normalize_spell_effect(effect)[1]]
    assert dry == []


def test_a_parameterless_payload_is_a_legal_effect() -> None:
    """`{"dispel": {}}` 的空不是缺字段，是"这类效应没有参数"。

    校验器必须能区分两种空：载荷本身没有必填字段，和写了载荷却什么也没说
    （`{"condition": {}}` 属于后者，必须拒绝）。
    """

    _, items = normalize_spell_effect(EFFECTS["dispel_magic"])
    assert items and "dispel" in items[0]
    validate_effect_item(items[0], "dispel_magic")

    _, items = normalize_spell_effect(EFFECTS["revivify"])
    assert items and "revive" in items[0]
    validate_effect_item(items[0], "revivify")

    with pytest.raises(Exception):
        validate_effect_item({"condition": {}}, "empty condition")


def test_a_chosen_value_keeps_the_choice() -> None:
    """"从列表里选一个"不能被归一成"全都要"。

    `chromatic_orb` 的伤害类型与 `protection_from_energy` 的抗性都是施放时二选一；
    写成 `type: ""` / `resistance: [五个]` 分别把"未定"和"一个"变成了"无类型"和"全抗"。
    """

    _, items = normalize_spell_effect(EFFECTS["chromatic_orb"])
    damage = next(item["damage"] for item in items if "damage" in item)
    assert damage.get("type_choice") and "type" not in damage

    _, items = normalize_spell_effect(EFFECTS["protection_from_energy"])
    modifier = next(item["modifier"] for item in items if "modifier" in item)
    assert modifier["resistance_choice"] == ["acid", "cold", "fire", "lightning", "thunder"]
    assert "resistance" not in modifier


def test_a_zone_carries_its_own_geometry_and_magicalness() -> None:
    """半径与"是否魔法"是区域事实的属性，不是施放程序的一部分。"""

    _, items = normalize_spell_effect(EFFECTS["fog_cloud"])
    zone = next(item["zone"] for item in items if "zone" in item)
    assert zone == {"obscurement": "heavily", "radius_ft": 20, "magical": False}

    _, items = normalize_spell_effect(EFFECTS["darkness"])
    zone = next(item["zone"] for item in items if "zone" in item)
    assert zone["radius_ft"] == 15 and zone["magical"] is True
    assert zone["darkness"] is True


def test_rounds_belong_to_lifetime_not_to_the_cast() -> None:
    """"几轮"是寿命，不是施放程序。换算位置在 `_duration_for`，不在归一这一步。"""

    casting, items = normalize_spell_effect(EFFECTS["fog_cloud"])
    assert "duration_rounds" not in casting.get("procedure", {})
    assert all("duration_rounds" not in picked for picked in casting.values())
    lifetime = next(item["lifetime"] for item in items if "lifetime" in item)
    assert lifetime["rounds"] == 10


def test_healing_adds_the_spell_ability_as_a_flag() -> None:
    _, items = normalize_spell_effect(EFFECTS["cure_wounds"])
    heal = next(item["heal"] for item in items if "heal" in item)
    assert heal["add_ability"] is True


def test_a_spell_key_outside_the_declared_set_is_refused() -> None:
    with pytest.raises(Exception):
        normalize_spell_effect({"damage": "1d6", "sneaky_new_key": 1})


# ---------------------------------------------------------------------------
# save_action 结果行
# ---------------------------------------------------------------------------


def test_damage_parts_normalise_with_half_on_a_successful_save() -> None:
    items = normalize_outcome_row({
        "damage": [{"dice": "2d6", "type": "fire", "half": True}],
    })
    assert items == [{"damage": {"dice": "2d6", "type": "fire", "half_on_success": True}}]


def test_a_row_that_is_already_a_flat_effect_item_still_normalises() -> None:
    assert normalize_outcome_row({"condition": "poisoned"}) == [
        {"condition": {"code": "poisoned"}},
    ]


def test_the_v2_field_set_is_the_two_layers_and_nothing_else() -> None:
    assert set(EFFECT_FIELDS_V2) == {
        "damage", "heal", "temp_hp", "extra_damage", "condition",
        "remove_condition", "push", "teleport", "modifier", "mark",
        "grant", "zone", "dispel", "revive", "area", "end_concentration",
        "form", "summon", "construct", "preserve",
        "scope", "gate", "lifetime", "upkeep", "face",
    }


def test_duration_of_falls_back_like_before() -> None:
    assert duration_of({"condition": {"code": "prone"}}) == "combat"
    assert duration_of({"lifetime": {"duration": "1_minute"}}) == "1_minute"


def test_shared_roll_is_a_damage_payload_field_that_defaults_to_false() -> None:
    """两种掷法都在词汇里，缺省是"每个目标各掷"。

    `S0SP_EFFECT_ALIGNMENT_CONTRACT` §3：`magic_missile` 的每一发各掷，
    `fireball` 的 "each creature takes 8d6" 才共享。缺省必须是 false——共享是
    内容要显式声明的规则事实，不是区域自带的属性。
    """

    assert "shared_roll" in DAMAGE_FIELDS
    assert damage_is_shared({"damage": {"dice": "8d6", "type": "fire"}}) is False
    assert damage_is_shared(
        {"damage": {"dice": "8d6", "type": "fire", "shared_roll": True}}
    ) is True
    # 不是伤害载荷的 item 谈不上共享。
    assert damage_is_shared({"condition": {"code": "prone"}}) is False


def test_shared_roll_must_be_a_boolean() -> None:
    """`"true"` / `1` 都算写错：两种猜法会给出相反的行为。"""

    for bad in ("true", 1, [True]):
        with pytest.raises(CombatIntentError):
            validate_effect_item(
                {"damage": {"dice": "8d6", "shared_roll": bad}}, "spell test",
            )


def test_an_open_ended_effect_writes_no_duration() -> None:
    """消费型效应（"下一次豁免"）没有期限，事件里就没有 `duration` 键。

    `open_ended` 与"缺失 `duration`"不是一回事：缺失会补 `"combat"`（本场战斗
    的生命周期标记），`open_ended` 是明确的"不要写"。
    """

    events = render_effect(
        {"condition": {"code": "next_save_disadvantage"},
         "lifetime": {"open_ended": True}},
        target_id="goblin-1", source_actor_id="hero",
        source=EffectSource(
            order=("type", "target_id", "condition", "source_actor_id", "source_feature"),
            extra=(("source_feature", "improved_brutal_strike"),),
        ),
    )
    assert "duration" not in events[0]
    assert list(events[0]) == [
        "type", "target_id", "condition", "source_actor_id", "source_feature",
    ]


# ---------------------------------------------------------------------------
# 尚无可构造端到端场景的四个发射点：至少把顺序表本身锁住
#
# 它们的场景需要特定的反应窗口 / 探索环境，构造成本高于收益；发射点里
# 显式写了 `order=`，而这里保证"那个名字对应的顺序"不会被人改掉。
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("order,item,expected", [
    (
        ORDER_SMITE_OF_PROTECTION,
        {"condition": {"code": "smite_of_protection"},
         "lifetime": {"duration": "combat"}},
        ["type", "target_id", "condition", "duration", "source_actor_id",
         "feature_id", "source_spell_ref", "cover_source_feature_id",
         "cover_armor_class_bonus", "cover_dex_save_bonus"],
    ),
    (
        ORDER_WARDING,
        {"condition": {"code": "shield"}, "lifetime": {"duration": "actor_turn_start"}},
        ["type", "target_id", "condition", "duration", "source_actor_id",
         "armor_class_bonus"],
    ),
    (
        ORDER_INNATE_SORCERY,
        {"condition": {"code": "innate_sorcery"}, "lifetime": {"open_ended": True}},
        ["type", "target_id", "condition", "source_actor_id", "paid_with",
         "expires_at_minute"],
    ),
])
def test_order_tables_that_have_no_end_to_end_scene(order, item, expected) -> None:
    events = render_effect(
        item, target_id="target-1", source_actor_id="actor-1",
        source=EffectSource(order=order),
    )
    # 与 `_ordered` 同口径：只查多、不查少（可选键本来就可能不出现）。
    # 顺序必须与声明一致，且不能出现表外的键。
    assert list(events[0]) == [key for key in expected if key in events[0]]


# ---------------------------------------------------------------------------
# 发射点准入：`condition.applied` 必须声明自己属于哪种历史键序
# ---------------------------------------------------------------------------


def _fire_bolt() -> dict:
    return {
        "condition": {"code": "blessed"},
        "lifetime": {"duration": "concentration"},
    }


def test_a_condition_without_a_declared_order_is_refused() -> None:
    """空 ``order`` 曾经是"不重排、不校验"，于是拼错的键静默丢字段。

    现在它是准入条件：没有 `ORDER_*` 的发射点无法落地一条条件。
    """

    with pytest.raises(CombatIntentError, match="needs a declared ORDER_"):
        render_effect(
            _fire_bolt(), target_id="target-1", source_actor_id="actor-1",
            source=EffectSource(),
        )


def test_a_condition_with_no_source_at_all_is_refused() -> None:
    """省略 ``source`` 是同一种疏忽的另一种写法，必须同样失败。"""

    with pytest.raises(CombatIntentError, match="needs a declared ORDER_"):
        render_effect(
            _fire_bolt(), target_id="target-1", source_actor_id="actor-1",
        )


def test_an_item_without_a_condition_still_needs_no_order() -> None:
    """守卫只落在 `condition.applied` 上：只撤销/只推开的 item 不需要键序。"""

    events = render_effect(
        {"remove_condition": ["poisoned"]},
        target_id="target-1", source_actor_id="actor-1",
        present_conditions={"poisoned"},
    )
    assert events == [{
        "type": "condition.removed", "target_id": "target-1", "condition": "poisoned",
    }]
