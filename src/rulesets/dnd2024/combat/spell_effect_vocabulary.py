"""``spell_effects`` 的词汇表：哪些键合法、归到哪一组。

单一来源。`effect_items.normalize_spell_effect` 按这张表分派，`catalog` 用它
拒绝未知键，`spell_shapes` 用它核对每种 mode 能带哪些键。单独成叶子模块，只为
让 ``effect_items`` 留在体积棘轮线以下；本模块不 import 任何 combat 内部模块。
"""

from __future__ import annotations

#: 施放程序：回答"什么时候能用、对谁、升环变什么"。它们不是效应，但也不是被丢弃
#: 的东西——它们按分区各有闭集，与效应项一起构成同一条法术的完整描述。
#: **按分区而不是一个大集合**：一个大集合就是垃圾桶，"剩下什么就进 casting"
#: 正是 #905 丢键的机制。
SPELL_CASTING_SECTIONS: dict[str, frozenset[str]] = {
    # S0-SP10：`cast_dash` 是"施放当刻顺带做一次 Dash"，属于施放程序而不是
    # 效应：它不落在任何目标身上，也不占效应项（Expeditious Retreat 的第一句）。
    "procedure": frozenset({
        "mode", "trigger", "cast_dash", "remove_condition_choices",
    }),
    # S0-RG1：`range` 说距离，`range_kind` 说语义（feet/self/touch/...）。
    # 两者同在 targeting：一个法术的射程是一条声明，不是两处各说各话。
    "targeting": frozenset({"range", "range_kind", "target_count", "repeat_targets"}),
    # S0-SP-MB：按角色等级缩放。`target_count_by_level` 让戏法到级多束
    # （Eldritch Blast）；`cantrip_damage_scaling: false` 关掉同一轴上的伤害
    # 骰乘倍。只在 0 环 `spell_attack` 合法（装载期校验值域与互斥）。
    "scaling": frozenset({"target_count_by_level", "cantrip_damage_scaling"}),
    "upcast": frozenset({
        "upcast_damage", "upcast_target_count", "upcast_healing",
        "upcast_flat", "mark_duration_hours_by_slot",
    }),
}
SPELL_CASTING_FIELDS = frozenset().union(*SPELL_CASTING_SECTIONS.values())

#: 回答"活多久"的字段。`duration_rounds` 在这里，不在 casting：几轮就是寿命，
#: 把它放进程只是因为"换算成 duration 词"的代码在那儿——那是换算的位置，
#: 不是语义的位置。换算仍由 `_duration_for` 负责，item 只带事实。
SPELL_LIFETIME_FIELDS = frozenset({
    "save_repeat", "concentration", "duration_rounds", "repeat",
    # S0-SP8：豁免在哪个时点重掷。与 `save_repeat` 同层——它回答"多久"这条
    # 维护链的其中一段，不产生存载荷。
    "save_repeat_at",
    # 顶层法术效果也能说"受到（谁打的）伤害就结束"。此前只有效果项
    # `lifetime.ends_on_damage` 能写，`spell_effects` 点名它的那几条魅惑
    # 法术于是无处分期声明——它们真的结束不了。
    # 值域同 `valid_ends_on_damage`（布尔或 `ENDS_ON_DAMAGE_VALUES` 里那一格）。
    "ends_on_damage",
})

#: 回答"凭什么抵抗"的字段：进 `gate` 维度，不进 casting。
SPELL_GATE_FIELDS = frozenset({"save", "target_creature_types"})

#: 回答"造成什么"的字段：进原子载荷（`target_scope` 进 `scope` 维度）。
SPELL_PAYLOAD_FIELDS = frozenset({
    "damage", "damage_type", "damage_type_choice", "half_on_success",
    # S0-SP5：未命中的攻击法术仍溅一半**初始**伤害（Acid Arrow）。它不是
    # "豁免成功减半"（那由 `half_on_success` 表达，且只对豁免成立），
    # 所以单独一个键：写错位置会变成"命中反而减半"。
    "half_on_miss",
    # S0-SP7：法术造成伤害时施法者恢复其中一部分（Vampiric Touch 的一半）。
    # 归 damage 而不是新的 heal 项：恢复量由**实际造成的伤害**派生，不是一次
    # 独立的治疗掷骰；分成两项就可能算出两个不同的数。
    "heal_self_fraction",
    "healing", "add_spell_ability",
    # S0-SP heal：律令医疗的「有 prone 时可用反应起身」骑手，归 heal 项。
    "prone_reaction_stand",
    "temp_hp",
    "condition", "condition_duration", "condition_on_success",
    "ends_on",
    "removes_conditions",
    "push",
    "armor_class_bonus",
    "resist_choice",
    "extra_damage", "extra_damage_creature_types",
    "marks_target", "mark_damage", "mark_damage_type", "mark_duration_hours",
    "mark_retarget_range", "mark_find_skills",
    "target_scope",
    "level", "radius_ft", "magical", "darkness",
    # 区域法术：几何与逐次结算。几何键只登记**有据可依**的那些。
    # `length_ft` / `width_ft` 被 `spatial._rotated_shape` 的 line 分支读（线的尺寸
    # 不是 `size_ft`）；`direction_deg` 是 `area_settlement` 建区域时的**默认朝向**
    # ——意图给了就用意图的，没给就用声明里这个（`area_settlement:653`）。
    # 三个键此前不登记（登记了就是"声明了没人用"，被全集守卫当场报出来），现在随
    # "锥/线可以声明"一起登记。
    "shape", "size_ft", "settlements", "origin_mode",
    "direction_deg", "length_ft", "width_ft",
    # S0-GEO6：墙的哪一侧热。它随形状一起走（`AREA_ORDER` 从
    # `spatial.AREA_GEOMETRY_KEYS` 派生，这里只是与其余几何键同层登记），
    # 装在结算规则上的 `wall_side_reach_ft` 则不是几何——它一条规则一个值。
    "wall_side",
    # S0-TERRAIN1：区域把地面变贵。它不是结算项（不产生事件、不挑成员），
    # 是给移动层读的场地事实，所以与 `level`（遮蔽）同层，落在 zone 上。
    # 只对 `area` 模式成立——其它模式在施放路径上会把它当效应项吞掉，
    # 装载期因此显式拒绝（见 `catalog` 的 half_on_miss 旁）。
    "difficult_terrain",
    # S0-SP zone_cells S2：结算里让失败者失去专注（Sleet Storm 的
    # "have the Prone condition and lose Concentration"）。它是原子载荷，
    # 与其余载荷同层登记。
    "end_concentration",
    # S0-SP zone_cells S3：区域原点的锚定/移动（cloudkill 在施法者回合开始
    # 时远离 10 尺）与"每回合最多结算一次"（cloudkill / black_tentacles 原文）。
    "anchor", "self_driven_ft", "once_per_turn",
    # S0-SP zone_cells S5（spirit_guardians）：区域内的他人速度减半
    # （`speed_halved`），以及"施放时指定不受影响的生物"（`designates_unaffected`
    # 声明 + 意图的 `unaffected_ids`）。两者都是区域事实，不再是结算载荷。
    "speed_halved", "designates_unaffected", "companions", "failed_arrival", "form_creature_type", "form_ends_on_temp_hp", "blocks_movement", "blocks_sight", "blocks_light",  # S0-MV S3 teleport / S4 form / S0-GEO15 wall channels
    # S0-SUMMON S1：召唤声明。九键全由 `summon_declarations.validate_summon_declaration`
    # 读取；归一只收 `summon_kind` 成一个 `summon` 载荷。
    "summon_kind", "summon_form_pool", "summon_template", "summon_creature_types",
    "summon_initiative", "summon_can_attack", "summon_dismiss_on",
    "summon_replaces", "summon_shares_resist",
    "construct_cost", "construct_move_ft", "construct_reach_ft",
    "summon_remains_forms", "summon_counts", "summon_control", "summon_night_only",
    # S0-SP revive：gentle_repose 冻结分钟数；revive 族的最长死亡分钟数。
    "preserve_minutes", "max_dead_minutes",
})

#: `spell_effects` 的全部已知键，四组之并。不属于任何一组的键必须被拒绝，
#: 而不是像 #905 那样默认丢弃——那一次丢了 30 个键还没人发现。
#: 不在这里写"共 N 个键"：数字会随每一次登记变陈，而守卫比的是集合本身。
SPELL_EFFECT_KEYS = (
    SPELL_CASTING_FIELDS | SPELL_LIFETIME_FIELDS | SPELL_GATE_FIELDS | SPELL_PAYLOAD_FIELDS
)

#: `range_kind` 的闭集（母本 §3.3）：`range` 说距离，它说语义。
#: `unknown` 不收录——集合外取值与缺键都在装载期拒绝（I-1 未声明即拒绝）。
SPELL_RANGE_KINDS = frozenset({"feet", "self", "touch", "sight", "unlimited", "special"})
