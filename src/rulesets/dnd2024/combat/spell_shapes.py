"""每个 ``spell_mode`` 能携带哪些键：一张表。

这里只有数据，没有结算。它回答的问题是**内容作者写一条法术时能问的那个
问题**——"这个 mode 收不收 ``half_on_miss``"，而不是"命中之后怎么算"。
后者在 ``spell_resolution`` / ``area_settlement`` 里，本模块不碰。

单独成文件有两个理由，都是被守卫逼出来的：

* ``effect_items.py`` 到这张表之前已经 1343 行，而 1500 行是体积棘轮的
  新热点线（`scripts/architecture_fitness.py`）。表放进去正好越过那条线，
  而越过它的意思是"这个文件又在长胖"，不是"这次可以例外"。
* 词汇表与形状是两个不同的东西：``SPELL_EFFECT_KEYS`` 说"存在这个键吗"，
  这张表说"这个 mode 认不认它"。放在一起会让下一次只改其一时看不出
  另一份需要同步——测试守着两者的关系（见
  `tests/rulesets/test_dnd2024_spell_mode_shapes.py`）。
"""

from __future__ import annotations

from dataclasses import dataclass

from .effect_items import AREA_ORDER


@dataclass(frozen=True)
class ModeShape:
    """一个 ``mode`` 能说哪些键，以及少了哪个键它就什么也不做。

    ``keys`` 是**这个 mode 的形状**，不是"这个 mode 的数据里恰好出现过什么"。
    两者不同，且必须不同：照数据抄会让一条从来没人写过的合法组合在下次写它时
    被拒，而按"这个 mode 的结算读哪些键"来定才不会。区别体现在 ``keys`` 里
    有数据从未使用的键（``spell_attack`` 的 ``ends_on``），也体现在
    ``saving_throw`` 不接受 ``half_on_miss``（那是攻击未命中，不是豁免成功）。

    ``required`` 只放"缺了这条法术就空转"的键。**不放 ``mode`` 与 ``range``**：
    前者是分派键（缺了根本到不了这里），后者在 ``self`` 射程的法术上本来就
    近乎无意义——把它们写进必填只会让守卫多出一条永远成立的断言。
    """

    keys: frozenset[str]
    required: frozenset[str] = frozenset()


#: 15 个 mode 各能携带的键。
#:
#: 为什么是一张表而不是散在装载期的一段段 ``if effect["mode"] == ...``：
#: 原来只有**被踩过的**那几种串味被挡住了（``half_on_miss`` 只在攻击法术、
#: ``difficult_terrain`` 只在区域），一条 ``healing`` 法术带 ``damage``
#: 则一路装进去、结算时被静默忽略——与 #905 丢键同一种形态，只是方向相反：
#: 键不丢，但没人读。表把这件事变成装载期的拒绝，并且**同时是给内容作者看的
#: 词汇表**：写一条新法术时不必去读结算代码就能知道这个 mode 收哪些键。
#:
#: 表外键一律拒绝，包括其它 mode 合法、本 mode 无意义的键。要放宽就改这张表
#: 并在同一处说明**哪个消费者开始读它**——"先允许、以后再实现"正是静默失效
#: 的来源。
SPELL_MODE_SHAPES: dict[str, ModeShape] = {
    # 攻击掷骰命中：伤害与命中后的附加。豁免相关的键一律不在表内——
    # 攻击法术没有豁免，`half_on_miss` 才是它自己的"半"。
    "spell_attack": ModeShape(
        keys=frozenset({
            "mode", "range", "target_count", "target_scope", "repeat_targets",
            "damage", "damage_type", "damage_type_choice", "half_on_miss",
            "heal_self_fraction", "upcast_damage", "upcast_target_count",
            "condition", "condition_duration", "concentration",
            "duration_rounds", "repeat", "ends_on",
        }),
        required=frozenset({"damage"}),
    ),
    # 豁免：`save` 是这个 mode 的定义性字段，缺了它就不是豁免法术。
    # 没有 `repeat`：可重复的那一次结算只有攻击成立（`_validate_repeat` 明写
    # 只收 `spell_attack`）；表里放行、后面再被拒，等于这张表在说谎。
    "saving_throw": ModeShape(
        keys=frozenset({
            "mode", "range", "target_count", "target_scope", "save",
            "damage", "damage_type", "damage_type_choice", "half_on_success",
            "upcast_damage", "upcast_target_count",
            "condition", "condition_duration", "condition_on_success",
            "concentration", "duration_rounds", "save_repeat", "save_repeat_at",
            "target_creature_types", "ends_on",
        }),
        required=frozenset({"save"}),
    ),
    # 自动命中（Magic Missile）：没有豁免也没有攻击掷骰，所以没有任何"半"。
    "automatic_damage": ModeShape(
        keys=frozenset({
            "mode", "range", "target_count", "target_scope",
            "damage", "damage_type", "damage_type_choice",
            "upcast_damage", "upcast_flat", "target_creature_types",
        }),
        required=frozenset({"damage"}),
    ),
    "healing": ModeShape(
        keys=frozenset({
            "mode", "range", "target_count", "target_scope",
            "healing", "add_spell_ability", "upcast_healing", "upcast_flat",
        }),
        required=frozenset({"healing"}),
    ),
    "temp_hp": ModeShape(
        keys=frozenset({
            "mode", "range", "target_count", "target_scope",
            "temp_hp", "upcast_flat", "upcast_target_count",
        }),
        required=frozenset({"temp_hp"}),
    ),
    # 增益：挂条件，不改目标的数。伤害与保存相关的键不在表内。
    "buff": ModeShape(
        keys=frozenset({
            "mode", "range", "target_count", "target_scope",
            "condition", "condition_duration", "concentration",
            "duration_rounds", "ends_on", "removes_conditions",
            "resist_choice", "armor_class_bonus", "upcast_target_count",
            "save_repeat", "save_repeat_at",
        }),
        required=frozenset({"condition"}),
    ),
    # 减益：与增益同形，另外带"标记"（Hunter's Mark 一族）与豁免。
    # 没有 `required`：`hunter_s_mark` 只落标记不挂条件，而"条件或标记"
    # 是一个析取，`required` 是交集——把条件写进必填会把它拒掉。
    "debuff": ModeShape(
        keys=frozenset({
            "mode", "range", "target_count", "target_scope",
            "condition", "condition_duration",
            "concentration", "duration_rounds", "save", "save_repeat",
            "save_repeat_at", "upcast_target_count",
            "marks_target", "mark_damage", "mark_damage_type",
            "mark_duration_hours", "mark_duration_hours_by_slot",
            "mark_retarget_range", "mark_find_skills",
        }),
    ),
    # 触发式伤害（至圣斩、灼热斩）：`trigger` 与 `damage` 缺一不可，
    # 原来这段是装载期一条 if，现在由这里的 `required` 表达。
    "triggered_damage": ModeShape(
        keys=frozenset({
            "mode", "range", "trigger",
            "damage", "damage_type", "damage_type_choice",
            "extra_damage", "extra_damage_creature_types", "upcast_damage",
            "condition", "condition_duration", "save_repeat", "save_repeat_at",
            "target_creature_types",
        }),
        required=frozenset({"trigger", "damage"}),
    ),
    # 反应防御（Shield）：挂条件 + 给 AC 加值，没有目标结算。
    "reaction_defense": ModeShape(
        keys=frozenset({
            "mode", "range", "trigger",
            "condition", "condition_duration", "armor_class_bonus",
        }),
        required=frozenset({"trigger", "armor_class_bonus", "condition"}),
    ),
    # 以下四个 mode 的参数全在施放上下文里（解除几环、复活多少血、传多远），
    # 目录里没有任何载荷键——所以它们的表就是射程与目标三项。
    "dispel": ModeShape(
        keys=frozenset({"mode", "range", "target_count", "target_scope"}),
    ),
    "revive": ModeShape(
        keys=frozenset({"mode", "range", "target_count", "target_scope"}),
    ),
    "stabilize": ModeShape(
        keys=frozenset({"mode", "range", "target_count", "target_scope"}),
    ),
    "teleport": ModeShape(
        keys=frozenset({"mode", "range", "target_count", "target_scope"}),
        required=frozenset({"range"}),
    ),
    # 遮蔽区域：半径与遮蔽等级是这个区域事实的全部内容。
    "obscuring_zone": ModeShape(
        keys=frozenset({
            "mode", "range", "target_count", "target_scope",
            "level", "radius_ft", "magical",
            "concentration", "duration_rounds",
        }),
        required=frozenset({"level", "radius_ft"}),
    ),
    # 区域：几何 + 逐次结算。几何键的权威是 `AREA_ORDER`，这里只登记"能存在"。
    "area": ModeShape(
        keys=frozenset({
            "mode", "range", "target_scope",
            *AREA_ORDER,
            "concentration", "duration_rounds", "upcast_damage",
            "target_creature_types",
        }),
        required=frozenset({"shape", "settlements"}),
    ),
}
