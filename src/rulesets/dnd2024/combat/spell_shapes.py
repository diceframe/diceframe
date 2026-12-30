"""每个 ``spell_mode`` 能携带哪些键、怎么定结果：一张表。

这里只有数据，没有结算。它回答两类问题：

* **内容作者**问的："这个 mode 收不收 ``half_on_miss``"；
* **消费者**问的："这条法术靠攻击骰、靠豁免、还是根本不掷骰"——即
  ``resolution`` 那四格，以及窗口、阵营、区域种类这几格修饰。

"命中之后怎么算"仍然在 ``spell_resolution`` / ``area_settlement`` 里，本
模块不碰；它只声明**怎么定结果**这一层的分类，让那些文件去读分类而不是比
mode 名。

单独成文件有两个理由，都是被守卫逼出来的：

* ``effect_items.py`` 到这张表之前已经 1343 行，而 1500 行是体积棘轮的
  新热点线（`scripts/architecture_fitness.py`）。表放进去正好越过那条线，
  而越过它的意思是"这个文件又在长胖"，不是"这次可以例外"。
* 词汇表与形状是两个不同的东西：``SPELL_EFFECT_KEYS`` 说"存在这个键吗"，
  这张表说"这个 mode 认不认它"。放在一起会让下一次只改其一时看不出
  另一份需要同步——测试守着两者的关系（见
  `tests/rulesets/test_dnd2024_spell_mode_shapes.py` 与
  `test_dnd2024_spell_resolutions.py`）。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from .effect_items import AREA_ORDER
from .obscurement import OBSCUREMENT_LEVELS
from .settlement_declarations import ZONE_ANCHORS, forms_a_zone


class Resolution(StrEnum):
    """一次施放**怎么定结果**。四个值，15 个 ``mode`` 落在其中之一。

    这是 `S0SP_ACCELERATION_TASK_SPEC` §3.3 说的那条分水岭：15 个 ``mode``
    收敛成"4 种 resolution × 修饰字段"。修饰字段就是 ``keys``——伤害、治疗、
    条件、区域几何——它们跨分辨率重复出现（``damage`` 在攻击、豁免、自动与
    触发上都合法；区域那族的伤害写在 ``settlements`` 里，逐次结算各掷一次），
    所以**载荷不是分辨率的细分，而是与它正交的一层**。上一片把载荷那一层
    定死在表里，这一片把分辨率那一层定死。

    消费者此前问的是"这个 mode 是不是 ``spell_attack``"——一条字面量比较，
    写错就静默落到下一个分支。现在问 ``shape.resolution is Resolution.ATTACK``，
    写错在 import 期就是 ``AttributeError``。
    """

    #: 投攻击骰对 AC（Fire Bolt、Scorching Ray）。
    ATTACK = "attack"
    #: 目标投豁免，成功/失败各有后果（Fireball 的单体版、Hold Monster）。
    SAVE = "save"
    #: 不掷骰：伤害、治疗、临时血、条件、位移、驱散、稳定、复活都直接发生。
    AUTOMATIC = "automatic"
    #: 施放本身不结算：场上落一个区域事实，之后由回合边界或进入触发结算。
    ZONE = "zone"


class Window(StrEnum):
    """这条法术在**什么时候**可以被点——施放窗口，不是结算方式。

    四个值互相排斥，且只有 ``CAST`` 是普通施放：触发式（他人被命中时）、
    防御式（自己被命中时）与伤害后反应（受到伤害后）。这些不是"另一种结算"，
    而是"另一个窗口"，所以它们是修饰字段而不是新的 resolution：Shield 的
    结算与别的自动效应同形，区别只在于它得先被挨打才能用。
    """

    CAST = "cast"
    ON_HIT = "on_hit"
    ON_BEING_HIT = "on_being_hit"
    AFTER_DAMAGE = "after_damage"


class Side(StrEnum):
    """这条法术允许对哪一边用。``ALLY`` 是"只能对友方"，``ANY`` 谁都行。

    此前这份分类存在两处：``view._target_side`` 的 ``BENEFICIAL_MODES`` 与
    ``validation_spells`` 里一段内联集合。两份都对、但不保证同时改——所以
    搬进表里，两边都读它。
    """

    ALLY = "ally"
    ANY = "any"
    ENEMY = "enemy"


class ZoneKind(StrEnum):
    """落在场上的区域事实是哪一种。``resolution is ZONE`` 的两个取值。

    ``SETTLED`` 会在回合边界按 ``settlements`` 逐次结算（火球落地的球、
    灵能墙），``OBSCURING`` 只遮蔽（Fog Cloud），谁也不结算。两者都"不即时
    结算"，但施放路径完全不同：前者走 ``cast_area_events``，后者只落遮蔽事实。
    """

    SETTLED = "settled"
    OBSCURING = "obscuring"


@dataclass(frozen=True)
class ModeShape:
    """一个 ``mode`` 能说哪些键，以及少了哪个键它就什么也不做。

    ``keys`` 是**这个 mode 的形状**，不是"这个 mode 的数据里恰好出现过什么"。
    两者不同，且必须不同：照数据抄会让一条从来没人写过的合法组合在下次写它时
    被拒，而按"这个 mode 的结算读哪些键"来定才不会。区别体现在 ``keys`` 里
    有数据从未使用的键（``spell_attack`` 的 ``ends_on``），也体现在
    ``saving_throw`` 不接受 ``half_on_miss``（那是攻击未命中，不是豁免成功）。

    ``required`` 只放"缺了这条法术就空转"的键。**不放 ``mode``**：它是分派键，
    缺了根本到不了这里，写进必填只多出一条永远成立的断言。``range`` 也不默认
    必填——``self`` 射程的法术上它近乎无意义；唯一显式要它的是 ``teleport``，
    那里的 ``range`` 是传送距离本身（`misty_step` 的 30 尺），缺了法术就空转。
    """

    keys: frozenset[str]
    #: 怎么定结果。**没有默认值**：17 条必须逐条显式写明，否则"新加一个 mode
    #: 却忘了归类"会悄悄落进某个默认分辨率——那正是本片要消灭的那种静默。
    resolution: Resolution
    required: frozenset[str] = frozenset()
    #: 什么时候能被点。默认施放窗口——只有两个例外要显式写。
    window: Window = Window.CAST
    #: 允许对哪一边用。默认敌方；"只能对友方"与"谁都不挑"必须显式写。
    side: Side = Side.ENEMY
    #: 区域事实是哪一种。只有 ``resolution is ZONE`` 的条目会有值。
    zone: ZoneKind | None = None
    #: 这个 mode 的落点落在棋盘格上（与 ``zone`` 并列的第二种"格目标"）。
    #: 不是 effect 键：不进 ``keys``/``required``、不进 normalized payload；
    #: 消费者读它分派落点几何，不比较 mode 字符串。只有 ``teleport`` 为真。
    cell_target: bool = False
    #: 这个 mode 在目标豁免失败后给目标换一个形态（stat block 的 `creature_type`
    #: 由 `form_creature_type` 声明）。不是 effect 键：不进 `keys`/`required`；
    #: 消费者读它分派，不比较 mode 字符串（S0-MV S4）。只有 ``form`` 为真。
    form_target: bool = False
    #: 这个 mode 造一个友方 stat-block 演员并让它参战（S0-SUMMON S1）。不是
    #: effect 键：不进 `keys`/`required`；消费者读它分派，不比较 mode 字符串。
    #: 只有 ``summon`` 为真。
    summon_target: bool = False
    #: 这个 mode 在场上留一个非演员的造物（S0-SUMMON S3）。不是 effect 键：
    #: 不进 `keys`/`required`；消费者读它分派，不比较 mode 字符串。只有
    #: ``construct`` 为真。造物施放是自动的（放下去），但它带一次可选的
    #: 攻击——那次攻击走 `Resolution.ATTACK` 那一支，由本格决定何时进入。
    construct_target: bool = False
    #: 这个 mode 对战场上的 ``remains`` 场景对象施放（S0-SP revive：Gentle
    #: Repose）。不是 effect 键：不进 `keys`/`required`；消费者读它分派，
    #: 不比较 mode 字符串。只有 ``preserve`` 为真。
    preserve_target: bool = False


#: 18 个 mode 各能携带的键。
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
#:
#: 每条还带一格 ``resolution``（必写）与三格修饰（``window`` / ``side`` /
#: ``zone``，有默认值）。为什么分辨率必写、修饰可有默认：分辨率是**每一种**
#: mode 都必须回答的问题（"怎么定结果"），漏了就没有正确的默认值可给；修饰
#: 只在少数 mode 上偏离常规（两个非施放窗口、六个只能对友方、两个区域），
#: 默认值等于"绝大多数"，偏离必须显式。
SPELL_MODE_SHAPES: dict[str, ModeShape] = {
    # 攻击掷骰命中：伤害与命中后的附加。豁免相关的键一律不在表内——
    # 攻击法术没有豁免，`half_on_miss` 才是它自己的"半"。
    "spell_attack": ModeShape(
        resolution=Resolution.ATTACK,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope", "repeat_targets",
            # S0-SP-MB：按角色等级多束（Eldritch Blast 2/3/4 束）与关闭戏法
            # 伤害骰乘倍（同一轴不能两头都涨）。只在 0 环 `spell_attack` 合法。
            "target_count_by_level", "cantrip_damage_scaling",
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
        resolution=Resolution.SAVE,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope", "save",
            "damage", "damage_type", "damage_type_choice", "half_on_success",
            "upcast_damage", "upcast_target_count",
            "condition", "condition_duration", "condition_on_success",
            "concentration", "duration_rounds", "save_repeat", "save_repeat_at",
            "target_creature_types", "ends_on",
            # 魅惑类法术（Charm Person / Charm Monster / Animal Friendship）的
            # 结束条件："until you or your allies damage it"——只有施法者那一方
            # 打的伤害才结束状态。消费者是 `reducer_health.end_damage_conditions`
            # （读实例上的这个标志与伤害事件上的 `source_actor_id`）。
            "ends_on_damage",
        }),
        required=frozenset({"save"}),
    ),
    # 自动命中（Magic Missile）：没有豁免也没有攻击掷骰，所以没有任何"半"。
    # 多份自动伤害（飞弹/飞剑）走 `target_count` + `upcast_target_count` 的
    # 目标数轴，`repeat_targets` 允许同一目标吃多发（S0-SP-MM）。
    "automatic_damage": ModeShape(
        resolution=Resolution.AUTOMATIC,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "repeat_targets", "damage", "damage_type", "damage_type_choice",
            "upcast_damage", "upcast_flat", "upcast_target_count",
            "target_creature_types",
        }),
        required=frozenset({"damage"}),
    ),
    "healing": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "healing", "add_spell_ability", "upcast_healing", "upcast_flat",
            # S0-SP heal / Power Word Heal: end conditions while healing,
            # and let a prone target spend its Reaction to stand up.
            "removes_conditions", "prone_reaction_stand",
        }),
        required=frozenset({"healing"}),
    ),
    "temp_hp": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "temp_hp", "upcast_flat", "upcast_target_count",
        }),
        required=frozenset({"temp_hp"}),
    ),
    # 增益：挂条件，不改目标的数。伤害与保存相关的键不在表内。
    "buff": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "condition", "condition_duration", "concentration",
            "duration_rounds", "ends_on", "removes_conditions",
            "resist_choice", "armor_class_bonus", "upcast_target_count",
            "save_repeat", "save_repeat_at",
            # S0-SP10（main 上的 `procedure` 组）："施放当刻顺带做一次 Dash"。
            # 它不落在任何目标身上，所以是程序不是载荷；但声明它的法术
            # （Expeditious Retreat）就是一条自我增益，归在 `buff` 这一格。
            "cast_dash",
        }),
        required=frozenset({"condition"}),
    ),
    # 变形（S0-MV S4）：豁免失败后把目标整块换成另一个 stat block。与
    # `saving_throw` 同为 SAVE 分辨率，但后果是形态而不是伤害/条件；目标侧
    # 是 `ANY`（Polymorph 可对友方或自身施放）。分派读 `form_target`。
    "form": ModeShape(
        resolution=Resolution.SAVE,
        side=Side.ANY,
        form_target=True,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "save", "concentration", "condition_duration",
            "form_creature_type", "form_ends_on_temp_hp",
        }),
        required=frozenset({"save", "form_creature_type"}),
    ),
    # 减益：与增益同形，另外带"标记"（Hunter's Mark 一族）与豁免。
    # 没有 `required`：`hunter_s_mark` 只落标记不挂条件，而"条件或标记"
    # 是一个析取，`required` 是交集——把条件写进必填会把它拒掉。
    "debuff": ModeShape(
        resolution=Resolution.AUTOMATIC,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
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
        resolution=Resolution.AUTOMATIC,
        window=Window.ON_HIT,
        keys=frozenset({
            "mode", "range", "range_kind", "trigger",
            "damage", "damage_type", "damage_type_choice",
            "extra_damage", "extra_damage_creature_types", "upcast_damage",
            "condition", "condition_duration", "save_repeat", "save_repeat_at",
            "target_creature_types",
            # Shining Smite 是"命中触发 + 专注"：触发窗口说的是*什么时候*
            # 结算，专注说的是*之后还活多久*，两者不冲突。
            "concentration",
        }),
        required=frozenset({"trigger", "damage"}),
    ),
    # 反应防御（Shield）：挂条件 + 给 AC 加值，没有目标结算。
    # `side` 留在默认的 `ENEMY`：这是 `view._target_side` 对它的旧结论（它
    # 不在任何"只能对友方"的集合里），而这一族的法术没有目标列表，投影出去
    # 的那一格没人读——改成 `ALLY` 会动投影而不动行为，属于另一个改动。
    "reaction_defense": ModeShape(
        resolution=Resolution.AUTOMATIC,
        window=Window.ON_BEING_HIT,
        keys=frozenset({
            "mode", "range", "range_kind", "trigger",
            "condition", "condition_duration", "armor_class_bonus",
        }),
        required=frozenset({"trigger", "armor_class_bonus", "condition"}),
    ),
    # 伤害后反应（Hellish Rebuke）：受到生物伤害后对伤害来源结算一次豁免伤害。
    # `trigger` 只接受 `after_damage`；`range`/`save`/`damage`/`damage_type`/
    # `half_on_success` 与 `saving_throw` 同形，但只经 `trigger_window` 施放。
    "damage_reaction": ModeShape(
        resolution=Resolution.SAVE,
        window=Window.AFTER_DAMAGE,
        keys=frozenset({
            "mode", "range", "range_kind", "trigger",
            "save", "damage", "damage_type", "half_on_success", "upcast_damage",
        }),
        required=frozenset({
            "trigger", "range", "range_kind", "save", "damage",
            "damage_type", "half_on_success",
        }),
    ),
    # 召唤（S0-SUMMON S1）：造一个友方 stat-block 演员并让它参战。九键全由
    # `summon_declarations.validate_summon_declaration` 读，`resist_choice` 复用通用抗性
    # 选择；分派读 `summon_target`，不比较 mode 字符串。
    "summon": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        summon_target=True,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "concentration", "condition_duration", "resist_choice",
            "summon_kind", "summon_form_pool", "summon_template",
            "summon_creature_types", "summon_initiative", "summon_can_attack",
            "summon_dismiss_on", "summon_replaces", "summon_shares_resist",
            # S0-SUMMON S4: remains summons (animate_dead / create_undead).
            "summon_remains_forms", "summon_counts", "summon_control",
            "summon_night_only",
        }),
        required=frozenset({
            "summon_kind", "summon_creature_types", "summon_initiative",
            "summon_dismiss_on", "summon_replaces",
        }),
    ),
    # 造物（S0-SUMMON S3）：在场上留一个非演员的造物（Spiritual Weapon 的
    # 力场、Arcane Sword 的剑、Unseen Servant 的仆役）。`construct_*` 三键由
    # `construct_declarations.validate_construct_declaration` 读；施放本身
    # 自动落地，`strike`（`damage`）在施放时可选打一次、之后每次机动再打。
    # 分派读 `construct_target`，不比较 mode 字符串。
    "construct": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        construct_target=True,
        keys=frozenset({
            "mode", "range", "range_kind", "target_scope",
            "concentration", "duration_rounds",
            "damage", "damage_type", "upcast_damage", "add_spell_ability",
            "construct_cost", "construct_move_ft", "construct_reach_ft",
        }),
        required=frozenset({"construct_cost", "construct_move_ft"}),
    ),
    # 以下四个 mode 的参数全在施放上下文里（解除几环、复活多少血、传多远），
    # 目录里没有任何载荷键——所以它们的表就是射程与目标三项。
    "dispel": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ANY,
        keys=frozenset({"mode", "range", "range_kind", "target_count", "target_scope"}),
    ),
    "revive": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            # S0-SP revive：有效死亡时长超过这个分钟数就拒绝；缺键=不限。
            "max_dead_minutes",
        }),
    ),
    "preserve": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "preserve_minutes",
        }),
        required=frozenset({"preserve_minutes"}),
        preserve_target=True,
    ),
    "stabilize": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "remove_condition_choices",
        }),
    ),
    "teleport": ModeShape(
        resolution=Resolution.AUTOMATIC,
        side=Side.ALLY,
        cell_target=True,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            # S0-MV S3：传送可以带同行者（`companions`：上限、同行距离、落点
            # 距离）与落点被占时的失败结算（`failed_arrival`：伤害与类型）。
            # 两者都由 `teleport.teleport_plan` 读取，不按法术名分派。
            "companions", "failed_arrival",
        }),
        required=frozenset({"range"}),
    ),
    # 遮蔽区域：半径与遮蔽等级是这个区域事实的全部内容。
    "obscuring_zone": ModeShape(
        resolution=Resolution.ZONE,
        zone=ZoneKind.OBSCURING,
        keys=frozenset({
            "mode", "range", "range_kind", "target_count", "target_scope",
            "level", "radius_ft", "magical", "darkness",
            "concentration", "duration_rounds",
        }),
        required=frozenset({"level", "radius_ft"}),
    ),
    # 区域：几何 + 逐次结算。几何键的权威是 `AREA_ORDER`，这里只登记"能存在"。
    "area": ModeShape(
        resolution=Resolution.ZONE,
        zone=ZoneKind.SETTLED,
        keys=frozenset({
            "mode", "range", "range_kind", "target_scope",
            *AREA_ORDER,
            "concentration", "duration_rounds", "upcast_damage",
            "target_creature_types",
        }),
        required=frozenset({"shape", "settlements"}),
    ),
}


def shape_of(effect: Mapping[str, Any]) -> ModeShape:
    """这条效应的形状。

    装载期已经拒绝表外 mode（``catalog.from_bundle``），所以这里没有 else
    分支，也不给默认值：兜底会让"表里少了某个 mode"变成"它按别的形状结算"，
    与 ``or "<默认值>"`` 是同一类静默。真拿到表外 mode 说明有人绕过了装载期，
    宁可当场 ``KeyError``。
    """
    return SPELL_MODE_SHAPES[str(effect["mode"])]


def area_obscurement_error(effect: Mapping[str, Any]) -> str | None:
    """区域自带的遮蔽等级值域；``None`` 表示没有这项事实。

    写错一个词在装载期不该通过：``obscurement_rank`` 对未知等级返回 0，
    结算时那句话会静默变成"这团虫子不遮任何东西"。``none`` 是缺省的
    等价物，不接受显式声明——它不改变任何答案，只会让数据看起来说过什么。
    """

    level = effect.get("level")
    if level is None:
        return None
    if str(level) in OBSCUREMENT_LEVELS and str(level) != "none":
        return None
    return f"combat area obscurement level is invalid: {level}"


def area_declared_error(effect: Mapping[str, Any]) -> str | None:
    """区域自带的声明值域：遮蔽等级 + 锚定/移动 + 每回合一次。

    与几何分开是因为这几项都是"这块地会发生什么"的事实，不是形状。装载期
    拒绝写错的词，而不是让它在结算时静默退化成"不动"或"每回合都多掷一次"。
    """

    if error := area_obscurement_error(effect):
        return error
    anchor = effect.get("anchor")
    if anchor is not None and str(anchor) not in ZONE_ANCHORS:
        return f"combat area anchor is invalid: {anchor}"
    move = effect.get("self_driven_ft")
    if anchor == "self_driven":
        if isinstance(move, bool) or not isinstance(move, int) or move <= 0:
            return "combat area anchor self_driven needs a positive self_driven_ft"
    elif move is not None:
        return "combat area self_driven_ft needs a self_driven anchor"
    once = effect.get("once_per_turn")
    if once is not None and not isinstance(once, bool):
        return "combat area once_per_turn must be a boolean"
    speed = effect.get("speed_halved")
    if speed is not None and not isinstance(speed, bool):
        return "combat area speed_halved must be a boolean"
    if speed and not forms_a_zone(effect):
        return "combat area speed_halved needs a lasting zone"
    designate = effect.get("designates_unaffected")
    if designate is not None and not isinstance(designate, bool):
        return "combat area designates_unaffected must be a boolean"
    return None
