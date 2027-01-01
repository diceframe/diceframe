"""Passive effects an item grants while it is worn.

There is exactly one aggregation entry point (``worn_effects``): the actor view
projects its result once, and combat reads that projection.  A second reader
would be a second answer to "is this item worn and attuned?", and the two would
drift the moment shapes or attunement are involved.

Declarations are validated at the bundle load boundary
(``items.activation.validate_item_declarations``), not here: a malformed
``worn`` row must fail before combat ever looks at it.  That boundary imports
this module (never the other way round), so the vocabulary below has exactly
one owner without an import cycle.  The runtime side still fails closed instead
of guessing: anything it cannot read as a legal declaration grants nothing.

Two whitelists live here because the consumers cannot be imported back into
``items/``: ``combat.catalog`` already imports this package, so re-importing its
``DAMAGE_TYPES`` would close a cycle the architecture audit refuses.  The damage
list below is therefore a copy, and one test pins it to the catalog's set -- a
copy with a test is a fact, a copy without one is a rumour.  The condition list
is *not* copied: it is read from the bundle's own combat catalog, so a pack that
declares its own states stays authoritative.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from ..character.attunement import (
    AttunementError,
    attuned_refs,
    canonical_target_ref,
    requires_attunement,
)
from ..character.primitives import ABILITY_IDS, save_purpose_conditions
from .errors import ItemActivationError

logger = logging.getLogger(__name__)

WORN_MODES = frozenset({
    "attack_bonus", "damage_bonus", "save_bonus", "resistance", "immunity",
    "condition_immunity", "set_ability", "ability_bonus", "spell_bonus",
    "advantage", "weapon_proficiency", "speed_grant",
    "difficult_terrain_immune", "speed_reduction_immune",
    "ability_check_bonus", "ignore_cover", "armor_proficiency",
    "unarmored_ac_bonus", "unarmored_base_ac", "disadvantage", "skill_bonus",
    "darkvision", "critical_defense",
})
# IT-30：守方劣势轴——掷骰者不是佩戴者本人，而是把骰子投向佩戴者的人。
# 本片只开两个有真实消费者的闭集作用域：法术攻击对佩戴者劣势（法术守卫之盾）、
# 察觉佩戴者的感知检定劣势（精灵斗篷，由带 perceive_actor_id 的 ability_check 读）。
WORN_DISADVANTAGE_SCOPES = frozenset({"spell_attack", "skill:perception"})
# ``ignore_cover`` 本期只支持法术攻击无视半掩护（战法师魔杖），作用域显式声明。
WORN_IGNORE_COVER_APPLIES_TO = frozenset({"spell_attack"})
WORN_IGNORE_COVER_LEVELS = frozenset({"half"})
# 每个 mode 的键集合必须**恰好**匹配：多一个键是写错的内容，不是可选扩展。
WORN_MODE_KEYS: dict[str, frozenset[str]] = {
    "attack_bonus": frozenset({"mode", "value", "applies_to"}),
    "damage_bonus": frozenset({"mode", "value", "applies_to"}),
    "save_bonus": frozenset({"mode", "value"}),
    "resistance": frozenset({"mode", "damage_type"}),
    "immunity": frozenset({"mode", "damage_type"}),
    "condition_immunity": frozenset({"mode", "conditions"}),
    "set_ability": frozenset({"mode", "ability", "score"}),
    # IT-21：静态属性加值带上限（矮人腰带：体质 +2，至多 20）。``value`` 与
    # ``maximum`` 都必填：缺上限会让加值无界，缺加值则是空声明。
    "ability_bonus": frozenset({"mode", "ability", "value", "maximum"}),
    # 两轴必须都写：``dc: 0`` 是"这件物品不加 DC"的显式声明，不是缺省。
    # 允许"只写 attack"会让同一张表里出现两种省略约定。
    "spell_bonus": frozenset({"mode", "attack", "dc"}),
    "advantage": frozenset({"mode", "scope"}),
    "disadvantage": frozenset({"mode", "scope"}),
    "weapon_proficiency": frozenset({"mode", "weapons"}),
    # ``speed_grant`` 的键是四种写法里选三：必选 speed，再在 feet 与
    # equal_to 里二选一（与条件目录的 speed_grants 同一语法）。
    "speed_grant": frozenset({"mode", "speed", "feet", "equal_to"}),
    # 两个移动免疫是纯标志模式：出现即成立，不携带值。
    "difficult_terrain_immune": frozenset({"mode"}),
    "speed_reduction_immune": frozenset({"mode"}),
    "ability_check_bonus": frozenset({"mode", "value"}),
    "ignore_cover": frozenset({"mode", "applies_to", "value"}),
    "armor_proficiency": frozenset({"mode"}),
    # IT-29（防御护腕）：仅无甲无盾时生效的 AC 加值。刻意不进 ``VALUE_MODES``
    # （``worn_effects`` 的 VALUE_MODES 末尾 else 会累加进 ``save_bonus``），
    # 也不进 ``WornEffects`` payload：唯一消费者是 AC 唯一公式
    # ``derive_armor_class``，它直接读解析后物品的 ``worn`` 行。
    "unarmored_ac_bonus": frozenset({"mode", "value"}),
    # IT-33（大法师长袍）：未着护甲时把基础 AC 替换为 value + 敏捷调整值。
    # 与 ``unarmored_ac_bonus`` 同定位：不进 ``VALUE_MODES``、不进
    # ``WornEffects`` payload，唯一消费者是 ``derive_armor_class_parts``。
    "unarmored_base_ac": frozenset({"mode", "value"}),
    # IT-31：按技能限定的检定加值（盗贼手套 +5 巧手）。键闭集与值域都不同于
    # ``ability_check_bonus``，且刻意不进 ``VALUE_MODES``（防落 ``save_bonus``）。
    "skill_bonus": frozenset({"mode", "skill", "value"}),
    # IT-31：穿戴授予黑暗视觉（夜视镜）。范围由 ``view['senses']`` 唯一投影消费。
    "darkvision": frozenset({"mode", "range_ft"}),
    # IT-32（精金甲）：纯标志模式，把对佩戴者的重击降为普通命中。
    "critical_defense": frozenset({"mode"}),
}
#: ``advantage`` 的两条固定轴：先攻，以及对法术的豁免。技能轴写成
#: ``skill:<skill_id>``，id 属于内容包的技能目录（加载期查，运行期只判形状）。
#: 技能轴还可以带一个限定词 ``skill:<skill_id>:<qualifier>``：限定词只在
#: 掷骰方明确声明该次检定满足条件时生效（``sight`` = 该检定依赖视觉，如鹰之眼
#: 的"依赖视觉的感知检定"）。无条件轴不限定，限定轴绝不回退成全量轴——否则
#: 一次靠听觉的感知检定也会被送上优势。
#: 本片只表达"持有者自己掷骰有优势"；"他人对你……有劣势"是守方轴，尚未开。
ADVANTAGE_FIXED_SCOPES = frozenset({"initiative", "spell_save"})
ADVANTAGE_SKILL_PREFIX = "skill:"
#: IT-31：按「本次豁免要避免或结束的条件码」匹配的优势轴（健康护身符对中毒）。
#: 与物种 ``save_advantage.against_condition`` 读同一个 ``purpose`` 口径。
ADVANTAGE_SAVE_CONDITION_PREFIX = "save_condition:"
#: IT-33：无甲基础 AC 的值域。10 + 敏捷是无甲基线，替换值低于基线没有意义；
#: 30 是「替代基础」的防呆上界（不是属性域的硬顶，只是拒绝离谱内容）。
MIN_UNARMORED_BASE_AC = 10
MAX_UNARMORED_BASE_AC = 30
MIN_SKILL_BONUS = 1
MAX_SKILL_BONUS = 10
MIN_WORN_DARKVISION_FT = 1
MAX_WORN_DARKVISION_FT = 600
#: 记录上一次穿戴黑暗视觉合并发出的 ``source`` ref 列表，供重复投影幂等剥离。
WORN_DARKVISION_BASE_KEY = "worn_darkvision_base"
#: 技能检定轴可声明的限定词：与检定调用方（``_skill_check_events``）的
#: ``rely_on_sight`` 参数一一对应，加载期只接受这张表里的词。
ADVANTAGE_SKILL_QUALIFIERS = frozenset({"sight"})
_SKILL_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
WORN_APPLIES_TO = frozenset({"this_weapon"})
# 武器加值的另一个作用域：``weapon:<weapon_id>`` 指向战斗目录 weapons 里的
# 武器身份（如 ``weapon:longbow``）。``this_weapon`` 只属于物品本身；scoped
# 加值属于"用那把武器发动的攻击"，与持有哪件物品无关（IT-16 射手护腕）。
WEAPON_SCOPE_PREFIX = "weapon:"
_WEAPON_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
# 只有 ``this_weapon`` 与 ``weapon:<id>`` 两种作用域；``all_attacks`` 归后续
# 切片，因此没有把词汇表留成空的兼容位。
WEAPON_ONLY_MODES = frozenset({"attack_bonus", "damage_bonus"})
# 需要 ``value`` 的 mode：加值域是 1..3，拒绝 0 与负数（写错而不是"取消"）。
VALUE_MODES = frozenset({"attack_bonus", "damage_bonus", "save_bonus"})
# 以"伤害类型"为键的 mode：同一件物品可以写多条不同类型，但同一类型只能一条。
DAMAGE_TYPE_MODES = frozenset({"resistance", "immunity"})
MIN_WORN_BONUS = 1
MAX_WORN_BONUS = 3
# ``set_ability`` 的取值域与加值域不同：它写的是**属性值**，不是增量。
# 上界 30 是 D&D 属性表的硬顶，"变为 31" 在任何官方物品里都不存在。
MIN_SET_ABILITY = 1
MAX_SET_ABILITY = 30
# ``ability_bonus`` 的 value / maximum 都落在属性域 1..30：上限不是加值域，
# 仍受 D&D 属性表硬顶约束。
MIN_ABILITY_BONUS = 1
MAX_ABILITY_BONUS = 30
#: 属性词表直接复用 ``character.primitives``——它是叶子模块（不 import 任何
#: ruleset 子包），所以这里不需要像伤害类型那样再拷一份加一致性测试。
WORN_ABILITIES = frozenset(ABILITY_IDS)
#: 穿戴物品能授予的速度类型。与战斗层 ``condition_rules.SPEED_GRANT_MODES``
#: 必须逐元素相等（测试钉住）：只有飞行（``terrain.movement_mode_of``）与
#: 游泳（``terrain.swim_speed_of``）有价钱消费者；攀爬等没有之前不进表，免得
#: 声明合法却永远不生效。同 ``WORN_DAMAGE_TYPES`` 一样，这里不能反向 import
#: combat。
WORN_SPEED_GRANT_MODES = frozenset({"fly", "swim"})
MIN_SPEED_GRANT_FEET = 1
MAX_SPEED_GRANT_FEET = 600


def normalise_set_ability(ability: Any, score: Any, *, where: str) -> tuple[str, int]:
    """Validate one ``(ability, score)`` pair; raise ``ValueError`` with a reason.

    ``worn[].mode = "set_ability"`` (permanent while worn) and
    ``activation.effect.mode = "set_ability"`` (timed while the condition
    lasts) carry the same fact, so both callers share this boundary instead of
    each spelling out the 1..30 range and the ability whitelist.
    ``where`` only names the declaring field in the message.
    """

    if not isinstance(ability, str) or ability not in WORN_ABILITIES:
        raise ValueError(f"unknown ability: {ability!r}")
    if (
        isinstance(score, bool)
        or not isinstance(score, int)
        or not MIN_SET_ABILITY <= score <= MAX_SET_ABILITY
    ):
        raise ValueError(f"{where}.score must be an integer between 1 and 30")
    return ability, score


def normalise_ability_bonus(
    ability: Any, value: Any, maximum: Any, *, where: str = "worn",
) -> tuple[str, dict[str, int]]:
    """Validate one ``worn[].mode = "ability_bonus"`` row and return its payload.

    The row adds ``value`` to the current score and caps the result at
    ``maximum``; it never lowers a score already above the cap.  Both numbers
    use the 1..30 ability domain and are required: a missing cap would let the
    bonus grow without the rule's "to a maximum of 20".
    """

    if not isinstance(ability, str) or ability not in WORN_ABILITIES:
        raise ValueError(f"unknown ability: {ability!r}")
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not MIN_ABILITY_BONUS <= value <= MAX_ABILITY_BONUS
    ):
        raise ValueError(
            f"{where}.value must be an integer between 1 and 30"
        )
    if (
        isinstance(maximum, bool)
        or not isinstance(maximum, int)
        or not MIN_ABILITY_BONUS <= maximum <= MAX_ABILITY_BONUS
    ):
        raise ValueError(
            f"{where}.maximum must be an integer between 1 and 30"
        )
    return ability, {"value": value, "maximum": maximum}


def normalise_worn_speed_grant(
    speed: Any, row: Mapping[str, Any], *, where: str = "worn",
) -> dict[str, Any]:
    """Validate one ``worn[].mode = "speed_grant"`` row and return its payload.

    A speed-type grant is either a fixed number of feet (``feet``) or "equal to
    your Speed" (``equal_to: "speed"``), never both and never neither -- the
    same grammar the condition catalog's ``speed_grants`` uses.  ``where`` only
    names the declaring scope in the message; the load boundary and the runtime
    reader share this function so the two cannot disagree about which rows are
    legal.
    """

    if not isinstance(speed, str) or speed not in WORN_SPEED_GRANT_MODES:
        raise ValueError(f"unknown speed: {speed!r}")
    has_feet = "feet" in row
    has_equal_to = "equal_to" in row
    if has_feet == has_equal_to:
        raise ValueError(
            f"{where}.speed_grant needs exactly one of feet or equal_to"
        )
    if has_feet:
        feet = row.get("feet")
        if (
            isinstance(feet, bool)
            or not isinstance(feet, int)
            or not MIN_SPEED_GRANT_FEET <= feet <= MAX_SPEED_GRANT_FEET
        ):
            raise ValueError(f"{where}.feet must be an integer from 1 to 600")
        return {"speed": speed, "feet": feet}
    if str(row.get("equal_to") or "") != "speed":
        raise ValueError(f"{where}.equal_to must be speed")
    return {"speed": speed, "equal_to": "speed"}


def worn_speed_grants(
    worn: Mapping[str, Any] | None, *, speed: int,
) -> dict[str, int]:
    """Speed types the worn payload grants, keyed by type, in feet.

    ``speed`` is the holder's effective walking Speed at the moment of asking;
    an ``equal_to: "speed"`` row resolves to it, exactly like
    ``check_modes.condition_speed_grants`` resolves a condition's grant.  One
    grant per type wins by being highest -- speed types do not stack, so a ring
    of swimming (40) next to a cloak of the manta ray (60) answers 60.  A
    malformed payload row is skipped rather than guessed.
    """

    raw = worn.get("speed_grants") if isinstance(worn, Mapping) else None
    if not isinstance(raw, list):
        return {}
    granted: dict[str, int] = {}
    for row in raw:
        if not isinstance(row, Mapping):
            continue
        mode = row.get("speed")
        if not isinstance(mode, str) or mode not in WORN_SPEED_GRANT_MODES:
            continue
        if "feet" in row:
            feet = row.get("feet")
            if (
                isinstance(feet, bool)
                or not isinstance(feet, int)
                or not MIN_SPEED_GRANT_FEET <= feet <= MAX_SPEED_GRANT_FEET
            ):
                continue
        elif str(row.get("equal_to") or "") == "speed":
            feet = max(0, int(speed))
        else:
            continue
        granted[mode] = max(granted.get(mode, 0), feet)
    return granted


def worn_flag(worn: Mapping[str, Any] | None, name: str) -> bool:
    """Whether the worn payload carries the boolean movement flag ``name``.

    Fail closed: a missing payload (enemy stat blocks, old saves) or a
    non-``True`` value is simply "no flag".
    """

    return isinstance(worn, Mapping) and worn.get(name) is True


def weapon_scope_target(scope: Any) -> str:
    """The weapon id named by a ``weapon:<id>`` scope; ``""`` when it is not one."""

    if not isinstance(scope, str) or not scope.startswith(WEAPON_SCOPE_PREFIX):
        return ""
    weapon_id = scope[len(WEAPON_SCOPE_PREFIX):]
    if _WEAPON_ID_RE.fullmatch(weapon_id) is None:
        return ""
    return weapon_id


def is_weapon_bonus_scope(scope: Any) -> bool:
    """Whether ``applies_to`` names this weapon or one catalog weapon identity."""

    return scope in WORN_APPLIES_TO or bool(weapon_scope_target(scope))

#: ``spell_bonus`` 的两根轴，顺序即 ``as_payload`` 里的键序。
SPELL_BONUS_AXES = ("attack", "dc")
#: 轴 → 角色卡上的派生键。两轴落在**不同**的 derived 键上，所以它们必须
#: 分开读、分开判"这个角色有没有这个数"。
SPELL_BONUS_FIELDS = {
    "attack": "spell_attack_bonus",
    "dc": "spell_save_dc",
}

#: 与 ``combat.catalog.DAMAGE_TYPES`` 必须逐元素相等（测试钉住）。``items/``
#: 不能反向 import ``combat/``：``combat/catalog.py`` 模块级 import 本包。
WORN_DAMAGE_TYPES = frozenset({
    "bludgeoning", "slashing", "piercing", "acid", "cold", "fire", "lightning",
    "thunder", "poison", "psychic", "force", "necrotic", "radiant",
})

# 魔法物品稀有度（DMG 2024）。``none`` 是"无稀有度"的显式写法，``varies``
# 覆盖"多种稀有度"条目；``artifact`` 是神器，规则书里有 11 条，必须能加载。
ITEM_RARITIES = frozenset({
    "none", "common", "uncommon", "rare", "very_rare", "legendary", "varies",
    "artifact",
})

#: ``ac_bonus`` 合法的物品类型。护甲与盾牌各自有自己的派生分支；戒指、奇物
#: 与法杖没有基础 AC，整个 ``ac_bonus`` 就是它们的贡献（``staff`` 是 IT-15
#: 的持握加值载体：Staff of Power「持握时 AC +2」）。其余类型（武器、工具…）
#: 写这个字段会被 ``derive_armor_class`` 静默忽略，所以加载期就拒绝。
ARMOR_BONUS_ITEM_TYPES = frozenset({"armor", "shield", "ring", "wondrous", "staff"})

#: 允许声明 ``item.weapon_form`` 的物品类型：不是战斗目录里那把武器的物品，
#: 但可以被当作某把武器使用（法杖「可作为魔法长棍使用」）。``weapon`` 同列是
#: 因为不在 ``weapons`` 目录里的魔法武器也要靠这个字段借到武器档案。
WEAPON_FORM_ITEM_TYPES = frozenset({"staff", "weapon"})


@dataclass(frozen=True)
class WornEffects:
    """Aggregated passive effects, keyed by canonical item ref.

    The three keyed-by-value maps answer "which source granted this" so the
    event stream can name it.  Only one source ever wins per key: resistance and
    immunity do not stack, so a second declaration for the same type must not
    halve damage twice or add a second immunity.
    """

    attack_bonus: dict[str, int] = field(default_factory=dict)
    damage_bonus: dict[str, int] = field(default_factory=dict)
    save_bonus: int = 0
    resistance: dict[str, str] = field(default_factory=dict)
    immunity: dict[str, str] = field(default_factory=dict)
    condition_immunity: dict[str, str] = field(default_factory=dict)
    #: ``ability -> effective score``。与上面三张"值 -> 来源"的表不同，这里
    #: 只记**参数**：同一个属性只有最高值生效，来源名没有消费者（worn 不产
    #: 事件），多存一个 ref 只会让"取高"与"先到先得"两套语义并存。
    set_ability: dict[str, int] = field(default_factory=dict)
    #: ``ability -> [{"value", "maximum"}, ...]``（IT-21）：静态属性加值带上限。
    #: 同一属性的多条声明**不叠加**，但谁"最优"取决于角色当前值：``+2 上限 20``
    #: 与 ``+1 上限 22`` 在 CON 18 时分别给出 20 / 19，在 CON 20 时分别给出
    #: 20 / 21。所以这里保留全部候选，由 :func:`effective_abilities` 按当前值
    #: 逐条算结果再取最大——聚合阶段就删掉一条会按装备顺序产生错答案。
    ability_bonus: dict[str, list[dict[str, int]]] = field(default_factory=dict)
    #: ``axis -> bonus``，两轴恒在（``{"attack": 0, "dc": 0}``）。与
    #: ``save_bonus`` 同类：平坦加值、逐轴求和。
    spell_bonus: dict[str, int] = field(
        default_factory=lambda: {axis: 0 for axis in SPELL_BONUS_AXES}
    )
    #: ``scope -> source ref``。优势不叠加：同一作用域两件物品只记先到的那件，
    #: 与 ``resistance`` 同一取向；事件里的来源因此只有一个，仍可溯源。
    advantage: dict[str, str] = field(default_factory=dict)
    #: ``scope -> source ref``：别人对佩戴者掷骰时的劣势来源（IT-30）。
    disadvantage: dict[str, str] = field(default_factory=dict)
    #: ``weapon_id -> bonus``（按目录武器身份求和）。``this_weapon`` 仍走上面
    #: 按物品 ref 的 map；这里是 ``applies_to: "weapon:<id>"`` 的独立桶，两者
    #: 在读取时相加：一件 +1 长弓（this_weapon）与护腕 +2（weapon:longbow）
    #: 同时生效。
    weapon_attack_bonus: dict[str, int] = field(default_factory=dict)
    weapon_damage_bonus: dict[str, int] = field(default_factory=dict)
    #: ``weapon_id -> source ref``。武器熟练同样先到先得（重复授予不叠加）。
    weapon_proficiency: dict[str, str] = field(default_factory=dict)
    #: 速度类型授予（IT-17）：``[{"speed": "swim", "feet": 40}]`` 或
    #: ``[{"speed": "fly", "equal_to": "speed"}]``。保留声明列表而不是先算成
    #: 单一数字：``equal_to`` 要等读取时拿到当前 Speed 才能与其他来源比高低。
    speed_grants: list[dict[str, Any]] = field(default_factory=list)
    #: 移动免疫标志（与条件注册表的同名字段语义一致，读取时两边取或）：
    #: 困难地形不额外耗移动（#169 自由行动戒指）与速度不会被削减。
    difficult_terrain_immune: bool = False
    speed_reduction_immune: bool = False
    #: IT-20：武器命中/暴击附伤声明，按物品 ref 分桶。声明是"持握该武器时"
    #: 的被动事实，所以和其余穿戴效果同走这一个投影；命中结算只读当前
    #: 攻击武器那一桶，别把副手武器或背包里的同伴也算进来。
    weapon_riders: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    #: IT-27a：属性与技能检定的平坦穿戴加值（幸运石）。
    ability_check_bonus: int = 0
    #: IT-27a：``"applies_to:value"``（如 ``spell_attack:half``）-> 来源物品 ref。
    ignore_cover: dict[str, str] = field(default_factory=dict)
    #: IT-31：``skill -> bonus``（按技能求和的检定加值，盗贼手套）。仅在
    #: 该技能被掷骰时由 ``worn_ability_check_bonus(actor, skill=...)`` 读出。
    skill_bonus: dict[str, int] = field(default_factory=dict)
    #: IT-31：``[{"range_ft": 60, "source": ref}]``，保留来源以便投影到
    #: ``view["senses"]`` 时写出可溯源的 ``source`` 字段。
    darkvision: list[dict[str, Any]] = field(default_factory=list)
    #: IT-32：穿戴授予暴击防护（精金甲 #1）。仅作布尔标志，来源物品自身
    #: 已投影在 ``worn`` 上；命中/重击统一结论函数只读该布尔值。
    critical_defense: bool = False

    def as_payload(self) -> dict[str, Any]:
        """Every key, always -- consumers read ``.get()`` without probing."""

        return {
            "attack_bonus": dict(self.attack_bonus),
            "damage_bonus": dict(self.damage_bonus),
            "save_bonus": self.save_bonus,
            "resistance": dict(self.resistance),
            "immunity": dict(self.immunity),
            "condition_immunity": dict(self.condition_immunity),
            "set_ability": dict(self.set_ability),
            "ability_bonus": {
                ability: [dict(bonus) for bonus in bonuses]
                for ability, bonuses in self.ability_bonus.items()
            },
            "spell_bonus": {
                axis: int(self.spell_bonus.get(axis, 0)) for axis in SPELL_BONUS_AXES
            },
            "advantage": dict(self.advantage),
            "weapon_attack_bonus": dict(self.weapon_attack_bonus),
            "weapon_damage_bonus": dict(self.weapon_damage_bonus),
            "weapon_proficiency": dict(self.weapon_proficiency),
            "speed_grants": [dict(row) for row in self.speed_grants],
            "difficult_terrain_immune": bool(self.difficult_terrain_immune),
            "speed_reduction_immune": bool(self.speed_reduction_immune),
            "weapon_riders": {
                ref: deepcopy(rows) for ref, rows in self.weapon_riders.items()
            },
            "ability_check_bonus": int(self.ability_check_bonus),
            "ignore_cover": dict(self.ignore_cover),
            "disadvantage": dict(self.disadvantage),
            "skill_bonus": dict(self.skill_bonus),
            "darkvision": [dict(row) for row in self.darkvision],
            "critical_defense": bool(self.critical_defense),
        }


def parse_advantage_skill_scope(scope: str) -> tuple[str, str]:
    """``(skill_id, qualifier)`` for one ``skill:...`` scope; ``("", "")`` if not.

    The grammar is ``skill:<skill_id>`` or ``skill:<skill_id>:<qualifier>``.
    Anything else fails closed: an unknown qualifier is not silently dropped
    (that would turn a narrow declaration into an unconditional one), and a
    malformed skill id is not guessed.
    """

    if not scope.startswith(ADVANTAGE_SKILL_PREFIX):
        return "", ""
    parts = scope[len(ADVANTAGE_SKILL_PREFIX):].split(":")
    if len(parts) > 2:
        return "", ""
    skill_id = parts[0]
    if _SKILL_ID_RE.fullmatch(skill_id) is None:
        return "", ""
    qualifier = ""
    if len(parts) == 2:
        qualifier = parts[1]
        if qualifier not in ADVANTAGE_SKILL_QUALIFIERS:
            return "", ""
    return skill_id, qualifier


def advantage_save_condition_id(scope: Any) -> str:
    """Condition code behind ``save_condition:<id>`` (``""`` when malformed)."""

    if not isinstance(scope, str) or not scope.startswith(ADVANTAGE_SAVE_CONDITION_PREFIX):
        return ""
    code = scope[len(ADVANTAGE_SAVE_CONDITION_PREFIX):]
    return code if _SKILL_ID_RE.fullmatch(code) is not None else ""


def is_advantage_scope(scope: Any) -> bool:
    """Whether ``scope`` is one of the scopes the worn Advantage axis answers."""

    if not isinstance(scope, str):
        return False
    if scope in ADVANTAGE_FIXED_SCOPES:
        return True
    if scope.startswith(ADVANTAGE_SAVE_CONDITION_PREFIX):
        return bool(advantage_save_condition_id(scope))
    if not scope.startswith(ADVANTAGE_SKILL_PREFIX):
        return False
    skill_id, _qualifier = parse_advantage_skill_scope(scope)
    return bool(skill_id)


def validate_advantage_row(
    row: Mapping[str, Any], *,
    skill_ids: Any = None, condition_ids: Any = None,
) -> str:
    """Load-boundary check for one ``worn.advantage`` row; returns its scope."""

    scope = row.get("scope")
    if isinstance(scope, str) and scope.startswith(ADVANTAGE_SAVE_CONDITION_PREFIX):
        code = advantage_save_condition_id(scope)
        if not code:
            raise ItemActivationError(
                "worn advantage save_condition scope must name a condition id"
            )
        if condition_ids is not None and code not in frozenset(condition_ids):
            raise ItemActivationError(f"unknown condition: {code!r}")
    elif not is_advantage_scope(scope):
        raise ItemActivationError(
            "worn.scope must be initiative, spell_save, skill:<skill_id> "
            "or skill:<skill_id>:<qualifier>"
        )
    skill_id = advantage_skill_id(str(scope))
    if (
        skill_id
        and skill_ids is not None
        and skill_id not in skill_ids
    ):
        raise ItemActivationError(f"unknown skill: {skill_id!r}")
    return str(scope)


def validate_skill_bonus_row(
    row: Mapping[str, Any], *, skill_ids: Any = None,
) -> str:
    """Load-boundary check for ``worn.skill_bonus``; returns ``skill``."""

    skill = row.get("skill")
    if not isinstance(skill, str) or _SKILL_ID_RE.fullmatch(skill) is None:
        raise ItemActivationError(
            "worn.skill_bonus skill must be a lowercase skill id"
        )
    if skill_ids is not None and skill not in skill_ids:
        raise ItemActivationError(f"unknown skill: {skill!r}")
    value = row.get("value")
    if (
        isinstance(value, bool) or not isinstance(value, int)
        or not MIN_SKILL_BONUS <= value <= MAX_SKILL_BONUS
    ):
        raise ItemActivationError(
            "worn.skill_bonus value must be an integer between 1 and 10"
        )
    return skill


def validate_darkvision_row(row: Mapping[str, Any]) -> int:
    """Load-boundary check for ``worn.darkvision``; returns ``range_ft``."""

    feet = row.get("range_ft")
    if (
        isinstance(feet, bool) or not isinstance(feet, int)
        or not MIN_WORN_DARKVISION_FT <= feet <= MAX_WORN_DARKVISION_FT
    ):
        raise ItemActivationError(
            "worn.darkvision range_ft must be an integer between 1 and 600"
        )
    return feet


def validate_unarmored_base_ac_row(
    row: Mapping[str, Any], item_type: str,
) -> int:
    """Load-boundary check for ``worn.unarmored_base_ac``; returns its value."""

    value = row.get("value")
    if (
        isinstance(value, bool) or not isinstance(value, int)
        or not MIN_UNARMORED_BASE_AC <= value <= MAX_UNARMORED_BASE_AC
    ):
        raise ItemActivationError(
            "worn.unarmored_base_ac value must be an integer between 10 and 30"
        )
    if item_type in {"armor", "shield"}:
        raise ItemActivationError(
            "worn.unarmored_base_ac is only allowed on non-armor items"
        )
    return value


def advantage_skill_id(scope: str) -> str:
    """The skill id named by a ``skill:<id>`` scope (``""`` for fixed scopes)."""

    skill_id, _qualifier = parse_advantage_skill_scope(scope)
    return skill_id


def is_disadvantage_scope(scope: Any) -> bool:
    """Whether ``scope`` is a declared defender-side worn Disadvantage scope."""

    return isinstance(scope, str) and scope in WORN_DISADVANTAGE_SCOPES


def validate_disadvantage_row(row: Mapping[str, Any]) -> str:
    """Load-boundary check for one ``worn.disadvantage`` row; returns its scope."""

    scope = row.get("scope")
    if not is_disadvantage_scope(scope):
        raise ItemActivationError(
            "worn.disadvantage scope must be spell_attack or skill:perception"
        )
    return str(scope)


def _canonical_ref(value: Any) -> str:
    """Canonical ``item:<id>``, tolerating the legacy bare-id form.

    An addressed target (``item:<id>@inst-<n>``) names one instance of the
    same definition; worn effects are per item type, so the instance suffix is
    dropped here.  Anything that is not an item reference (``spell:x``, empty)
    yields ``""``: it is not a worn item, and guessing one would be worse than
    skipping it.
    """

    try:
        target = canonical_target_ref(value)
    except AttunementError:
        # 旧存档可能只写裸 id；与 ``derivation._item_key`` 同一容忍取向，
        # 不在这里另立一套前缀判断。
        text = str(value or "").strip()
        return f"item:{text}" if text and ":" not in text else ""
    return target.split("@", 1)[0]


def worn_effects(actor: Mapping[str, Any], bundle: Any) -> WornEffects:
    """Every passive effect the actor currently wears, in one pass."""

    # 同一 ref 重复出现（旧存档 / 两条装备行同 ref）不应让加值翻倍：
    # 「这件物品穿在身上」是一次事实，按 ref 去重后每件只结算一次。
    equipment = list(dict.fromkeys(
        ref for ref in (_canonical_ref(raw) for raw in actor.get("equipment_refs") or [])
        if ref
    ))
    if not equipment:
        return WornEffects()
    attuned = {
        ref for ref in (_canonical_ref(raw) for raw in actor.get("attuned_refs") or [])
        if ref
    }
    attack: dict[str, int] = {}
    damage: dict[str, int] = {}
    resistance: dict[str, str] = {}
    immunity: dict[str, str] = {}
    condition_immunity: dict[str, str] = {}
    set_ability: dict[str, int] = {}
    ability_bonus: dict[str, list[dict[str, int]]] = {}
    spell_bonus = {axis: 0 for axis in SPELL_BONUS_AXES}
    advantage: dict[str, str] = {}
    disadvantage: dict[str, str] = {}
    weapon_attack_bonus: dict[str, int] = {}
    weapon_damage_bonus: dict[str, int] = {}
    weapon_proficiency: dict[str, str] = {}
    speed_grants: list[dict[str, Any]] = []
    difficult_terrain_immune = False
    speed_reduction_immune = False
    weapon_riders: dict[str, list[dict[str, Any]]] = {}
    save_bonus = 0
    ability_check_bonus = 0
    ignore_cover: dict[str, str] = {}
    skill_bonus: dict[str, int] = {}
    darkvision: list[dict[str, Any]] = []
    critical_defense = False
    for ref in equipment:
        item = bundle.get("item", ref.removeprefix("item:"))
        if not isinstance(item, Mapping):
            # 与 ``derive_armor_class`` 同一取向：缺定义就跳过并留痕，绝不
            # 猜一个同名物品来顶替。（日志是开发者可见的英文：机械目录不新增
            # 用户可见 CJK 字面量。）
            logger.warning("D&D2024 worn: unknown item reference ignored: %s", ref)
            continue
        if requires_attunement(item) and ref not in attuned:
            # 未同调 = 普通物品：整组跳过（与 ``derive_armor_class`` 对魔法加值
            # 的门控同一语义），不按 mode 分别判断。
            continue
        declared_riders = item.get("weapon_riders")
        if isinstance(declared_riders, list):
            # 深拷贝：``save`` 是嵌套字典，浅拷贝会让投影与 bundle 缓存共享
            # 同一份内层对象，任何一方的改写都会串到另一侧。
            copied = [
                deepcopy(dict(row)) for row in declared_riders
                if isinstance(row, Mapping)
            ]
            if copied:
                weapon_riders[ref] = copied
        rows = item.get("worn")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            mode = row.get("mode")
            value = row.get("value")
            if mode in VALUE_MODES:
                if isinstance(value, bool) or not isinstance(value, int):
                    continue
                if mode in WEAPON_ONLY_MODES:
                    scope = row.get("applies_to")
                    target = weapon_scope_target(scope)
                    if scope == "this_weapon":
                        if mode == "attack_bonus":
                            attack[ref] = value
                        else:
                            damage[ref] = value
                    elif target:
                        # 按武器身份累计：两件物品同时给同一把武器加值应相加
                        # （与 save_bonus/spell_bonus 同类），不是覆盖。
                        bucket = (
                            weapon_attack_bonus
                            if mode == "attack_bonus"
                            else weapon_damage_bonus
                        )
                        bucket[target] = bucket.get(target, 0) + value
                    # 未知作用域 fail closed：加载期已拒，旧数据不猜。
                    continue
                if mode == "attack_bonus":
                    attack[ref] = value
                elif mode == "damage_bonus":
                    damage[ref] = value
                else:
                    save_bonus += value
            elif mode in DAMAGE_TYPE_MODES:
                kind = row.get("damage_type")
                if not isinstance(kind, str) or kind not in WORN_DAMAGE_TYPES:
                    continue
                # 先到先得，与 ``equipment_refs`` 顺序一致；抗性与免疫都不叠加，
                # 所以这里只需要"取一条"，不需要求和。
                (immunity if mode == "immunity" else resistance).setdefault(kind, ref)
            elif mode == "condition_immunity":
                declared = row.get("conditions")
                if not isinstance(declared, list):
                    continue
                for code in declared:
                    if isinstance(code, str) and code:
                        condition_immunity.setdefault(code, ref)
            elif mode == "set_ability":
                try:
                    ability, score = normalise_set_ability(
                        row.get("ability"), row.get("score"), where="worn",
                    )
                except ValueError:
                    continue
                # 取高，不取先到先得：RAW 是"变为 X，**原值更高则无效**"，
                # 等价于 max()。两件同属性物品（护手 19 + 腰带 21）同时穿戴时
                # 也只有最高的那个生效。
                set_ability[ability] = max(set_ability.get(ability, 0), score)
            elif mode == "ability_bonus":
                try:
                    ability, bonus = normalise_ability_bonus(
                        row.get("ability"), row.get("value"),
                        row.get("maximum"), where="worn",
                    )
                except ValueError:
                    continue
                # 同一属性多条声明：不叠加但保留每一条候选；最优候选随角色
                # 当前属性变化（见 ``effective_abilities``），这里不提前淘汰。
                ability_bonus.setdefault(ability, []).append(bonus)
            elif mode == "spell_bonus":
                # 逐轴求和：两件各 +1 是 +2（与 ``save_bonus`` 同类）。加载期
                # 已保证两轴都是 0..3 且不全为 0；运行期遇到坏数据只跳过该轴，
                # 绝不猜一个加值。
                for axis in SPELL_BONUS_AXES:
                    amount = row.get(axis)
                    if isinstance(amount, bool) or not isinstance(amount, int):
                        continue
                    if not 0 <= amount <= MAX_WORN_BONUS:
                        continue
                    spell_bonus[axis] += amount
            elif mode == "advantage":
                # 运行期同样 fail closed：加载边界不在时（旧存档、合成数据）
                # 作用域不合法就跳过这一条，绝不猜一个技能名去给优势。
                scope = row.get("scope")
                if not is_advantage_scope(scope):
                    continue
                # 同一作用域只认先到的那件；优势不会叠成第二颗骰。
                advantage.setdefault(str(scope), ref)
            elif mode == "disadvantage":
                # 运行期同样 fail closed：闭集之外的守方作用域不给劣势。
                scope = row.get("scope")
                if is_disadvantage_scope(scope):
                    disadvantage.setdefault(str(scope), ref)
            elif mode == "skill_bonus":
                try:
                    skill_key = validate_skill_bonus_row(row)
                except ItemActivationError:
                    continue
                skill_bonus[skill_key] = skill_bonus.get(skill_key, 0) + int(value)
            elif mode == "darkvision":
                try:
                    feet = validate_darkvision_row(row)
                except ItemActivationError:
                    continue
                darkvision.append({"range_ft": feet, "source": ref})
            elif mode == "weapon_proficiency":
                declared = row.get("weapons")
                if not isinstance(declared, list):
                    continue
                for weapon_id in declared:
                    if (
                        not isinstance(weapon_id, str)
                        or _WEAPON_ID_RE.fullmatch(weapon_id) is None
                    ):
                        continue
                    weapon_proficiency.setdefault(weapon_id, ref)
            elif mode == "speed_grant":
                # 运行期同样 fail closed：坏行整条跳过，不猜一个速度类型。
                try:
                    grant = normalise_worn_speed_grant(row.get("speed"), row)
                except ValueError:
                    continue
                speed_grants.append(grant)
            elif mode == "difficult_terrain_immune":
                difficult_terrain_immune = True
            elif mode == "speed_reduction_immune":
                speed_reduction_immune = True
            elif mode == "critical_defense":
                # 精确键已在加载期校验；运行期只认 ``critical_defense`` 模式本身。
                critical_defense = True
            elif mode == "ability_check_bonus":
                # 运行期 fail closed：坏值不猜、不落进 save_bonus。
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and MIN_WORN_BONUS <= value <= MAX_WORN_BONUS
                ):
                    ability_check_bonus += value
            elif mode == "ignore_cover":
                applies = row.get("applies_to")
                level = row.get("value")
                if (
                    isinstance(applies, str)
                    and applies in WORN_IGNORE_COVER_APPLIES_TO
                    and isinstance(level, str)
                    and level in WORN_IGNORE_COVER_LEVELS
                ):
                    ignore_cover.setdefault(f"{applies}:{level}", ref)
    return WornEffects(
        attack_bonus=attack,
        damage_bonus=damage,
        save_bonus=save_bonus,
        resistance=resistance,
        immunity=immunity,
        condition_immunity=condition_immunity,
        set_ability=set_ability,
        ability_bonus=ability_bonus,
        spell_bonus=spell_bonus,
        advantage=advantage,
        weapon_attack_bonus=weapon_attack_bonus,
        weapon_damage_bonus=weapon_damage_bonus,
        weapon_proficiency=weapon_proficiency,
        speed_grants=speed_grants,
        difficult_terrain_immune=difficult_terrain_immune,
        speed_reduction_immune=speed_reduction_immune,
        weapon_riders=weapon_riders,
        ability_check_bonus=ability_check_bonus,
        ignore_cover=ignore_cover,
        disadvantage=disadvantage,
        skill_bonus=skill_bonus,
        darkvision=darkvision,
        critical_defense=critical_defense,
    )


def worn_critical_defense(worn: Mapping[str, Any] | None) -> bool:
    """Whether projected ``worn`` suppresses Critical Hits (Adamantine Armor)."""

    return isinstance(worn, Mapping) and worn.get("critical_defense") is True


def worn_advantage_sources(
    worn: Mapping[str, Any] | None, *scopes: str,
) -> list[dict[str, str]]:
    """Event rows naming the worn item that grants Advantage on each scope.

    Callers pass the projected ``worn`` payload (``actor["worn"]`` or
    ``view["worn"]``), never the canonical sheet: the projection is what
    carries the attunement, equipment and shape gates already applied.  A
    malformed payload answers nothing, matching every other reader here.
    """

    granted = worn.get("advantage") if isinstance(worn, Mapping) else None
    if not isinstance(granted, Mapping):
        return []
    rows: list[dict[str, str]] = []
    for scope in dict.fromkeys(scopes):
        ref = granted.get(scope)
        if isinstance(ref, str) and ref:
            rows.append({"code": ref, "mode": "advantage"})
    return rows


def worn_disadvantage_sources(
    worn: Mapping[str, Any] | None, *scopes: str,
) -> list[dict[str, str]]:
    """Event rows naming the worn item imposing Disadvantage on the roll's side."""

    granted = worn.get("disadvantage") if isinstance(worn, Mapping) else None
    if not isinstance(granted, Mapping):
        return []
    rows: list[dict[str, str]] = []
    for scope in dict.fromkeys(scopes):
        ref = granted.get(scope)
        if isinstance(ref, str) and ref:
            rows.append({"code": ref, "mode": "disadvantage"})
    return rows


def worn_save_bonus(actor: Mapping[str, Any] | None) -> int:
    """The flat bonus worn items add to every saving throw (0 when none).

    One reader for the ordinary save, death saves, Relentless Rage's save and
    the Concentration save, so a cloak can never apply to three of them and be
    forgotten on the fourth.
    """

    worn = (actor or {}).get("worn")
    bonus = worn.get("save_bonus") if isinstance(worn, Mapping) else None
    return int(bonus) if isinstance(bonus, int) and not isinstance(bonus, bool) else 0


def worn_ability_check_bonus(
    actor: Mapping[str, Any] | None, *, skill: str = "",
) -> int:
    """The bonus worn items add to a check: flat, plus ``skill`` rows if scoped.

    Omitting ``skill`` preserves the IT-27a answer byte-for-byte (ability checks,
    Dispel checks and Stone of Good Luck callers only see ``ability_check_bonus``).
    """

    worn = actor.get("worn") if isinstance(actor, Mapping) else None
    bonus = worn.get("ability_check_bonus") if isinstance(worn, Mapping) else None
    total = int(bonus) if isinstance(bonus, int) and not isinstance(bonus, bool) else 0
    if isinstance(skill, str) and skill and isinstance(worn, Mapping):
        scoped = worn.get("skill_bonus")
        if isinstance(scoped, Mapping):
            extra = scoped.get(skill)
            if isinstance(extra, int) and not isinstance(extra, bool):
                total += extra
    return total


def worn_save_advantage_sources(
    worn: Mapping[str, Any] | None, purpose: Any,
) -> list[dict[str, str]]:
    """Worn advantage rows matching the condition(s) this save avoids or ends."""

    scopes = [
        f"{ADVANTAGE_SAVE_CONDITION_PREFIX}{code}"
        for code in sorted(save_purpose_conditions(purpose))
    ]
    return worn_advantage_sources(worn, *scopes) if scopes else []


def worn_ignored_cover_source(worn: Mapping[str, Any] | None, scope: str) -> str:
    """Source ref of the worn item ignoring cover for ``scope`` (``""`` if none)."""

    ignored = worn.get("ignore_cover") if isinstance(worn, Mapping) else None
    if not isinstance(ignored, Mapping):
        return ""
    ref = ignored.get(scope)
    return ref if isinstance(ref, str) else ""


def item_grants_armor_proficiency(item: Mapping[str, Any] | None) -> bool:
    """Whether an armor item declares ``worn.armor_proficiency`` (self-trained)."""

    rows = item.get("worn") if isinstance(item, Mapping) else None
    if not isinstance(rows, list):
        return False
    return any(
        isinstance(row, Mapping) and row.get("mode") == "armor_proficiency"
        for row in rows
    )


def validate_armor_proficiency_row(
    item: Mapping[str, Any], item_type: str,
) -> None:
    """Load-time gate for ``armor_proficiency``: non-attunement armor only.

    ``derive_armor_training_state`` grants self-training per equipped armor ref
    without attunement filtering, so pairing the mode with attunement would
    silently ignore the binding requirement.
    """

    if item_type != "armor":
        raise ItemActivationError(
            "worn.armor_proficiency is only allowed on armor"
        )
    if item.get("requires_attunement"):
        raise ItemActivationError(
            "worn.armor_proficiency cannot be combined with requires_attunement"
        )


def condition_set_ability(conditions: Any) -> dict[str, int]:
    """Aggregate timed ``set_ability`` scores carried by active conditions.

    An item activation such as a Potion of Giant Strength writes
    ``set_ability: {ability: score}`` onto the condition meta; this reader
    collapses every active condition into one ``ability -> highest score`` map.
    The rule is the one ``worn_effects`` already applies to equipped items
    (max wins, bad entries are skipped), so a belt and a potion cannot
    disagree about which Strength a character actually has.
    """

    merged: dict[str, int] = {}
    if not isinstance(conditions, Mapping):
        return merged
    for meta in conditions.values():
        if not isinstance(meta, Mapping):
            continue
        declared = meta.get("set_ability")
        if not isinstance(declared, Mapping):
            continue
        for ability, raw_score in declared.items():
            try:
                key, score = normalise_set_ability(
                    ability, raw_score, where="set_ability",
                )
            except ValueError:
                continue
            merged[key] = max(merged.get(key, 0), score)
    return merged


def condition_ability_caps(
    condition_catalog: Any, conditions: Any,
) -> dict[str, int]:
    """Aggregate catalog ``ability_score_cap`` values across active conditions."""

    caps: dict[str, int] = {}
    if not isinstance(condition_catalog, Mapping) or not isinstance(conditions, Mapping):
        return caps
    for code in conditions:
        entry = condition_catalog.get(code)
        declared = entry.get("ability_score_cap") if isinstance(entry, Mapping) else None
        if not isinstance(declared, Mapping):
            continue
        for ability, score in declared.items():
            if (
                isinstance(ability, str) and ability in WORN_ABILITIES
                and not isinstance(score, bool) and isinstance(score, int)
            ):
                caps[ability] = min(caps.get(ability, score), score)
    return caps


def ability_overlay_key(
    conditions: Any, condition_catalog: Any,
) -> tuple[dict[str, int], dict[str, int]]:
    """Change key covering both ``set_ability`` and ``ability_score_cap``."""

    return (condition_set_ability(conditions), condition_ability_caps(condition_catalog, conditions))


def bundle_condition_caps(bundle: Any, conditions: Any) -> dict[str, int]:
    raw = bundle.get("combat_catalog", "srd_combat_core") if bundle is not None else None
    registry = raw.get("condition_effects") if isinstance(raw, Mapping) else None
    return condition_ability_caps(registry, conditions)


def effective_abilities(
    abilities: Mapping[str, Any], set_ability: Mapping[str, Any] | None,
    ability_bonus: Mapping[str, Any] | None = None,
    ability_caps: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The ability scores an actor actually uses while wearing its items.

    ``set_ability`` declares "this score *becomes* N", so the result is
    ``max(current, N)`` -- an item that would lower a stronger character is
    inert by RAW.  A missing score is replaced outright: there is no original
    value to compare against, and writing N is closer to the declaration than
    inventing a 10.

    ``ability_bonus`` (IT-21) adds ``value`` to the score and caps the result
    at ``maximum``.  It runs after ``set_ability`` and never lowers a score
    already above the cap: ``max(current, min(current + value, cap))``.  One
    ability may carry several candidates (several worn items); they do not
    stack and the best one wins **for this current score**, so the loop takes
    the maximum over the per-candidate results instead of picking a candidate
    up front.

    This is the single function behind both consumers: the reconciler passes its
    result into every ability-derived formula, and the combat view replaces its
    ``abilities`` with it.  Deriving the number twice would let the sheet and
    the battlefield disagree about the same gauntlets.
    """

    merged = dict(abilities)
    for ability, raw_score in (set_ability or {}).items():
        if not isinstance(ability, str) or ability not in WORN_ABILITIES:
            continue
        if isinstance(raw_score, bool) or not isinstance(raw_score, int):
            continue
        current = merged.get(ability)
        if isinstance(current, bool) or not isinstance(current, int):
            merged[ability] = raw_score
        else:
            merged[ability] = max(current, raw_score)
    for ability, declared in (ability_bonus or {}).items():
        if not isinstance(ability, str) or ability not in WORN_ABILITIES:
            continue
        current = merged.get(ability)
        if isinstance(current, bool) or not isinstance(current, int):
            continue
        candidates = (
            declared if isinstance(declared, (list, tuple)) else [declared]
        )
        best = current
        for declaration in candidates:
            if not isinstance(declaration, Mapping):
                continue
            value = declaration.get("value")
            maximum = declaration.get("maximum")
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not MIN_ABILITY_BONUS <= value <= MAX_ABILITY_BONUS
                or isinstance(maximum, bool)
                or not isinstance(maximum, int)
                or not MIN_ABILITY_BONUS <= maximum <= MAX_ABILITY_BONUS
            ):
                continue
            best = max(best, min(current + value, maximum))
        merged[ability] = best
    for ability, cap in (ability_caps or {}).items():
        if not isinstance(ability, str) or ability not in WORN_ABILITIES:
            continue
        if isinstance(cap, bool) or not isinstance(cap, int):
            continue
        current = merged.get(ability)
        merged[ability] = (
            min(current, cap)
            if isinstance(current, int) and not isinstance(current, bool) else cap
        )
    return merged


#: View key holding the swim / fly baseline before worn speed grants.
WORN_SPEED_BASE_KEY = "worn_speed_base"
SWIM_SPEED_BASE_KEY = "swim_speed_base"


def _worn_speed_feet(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int):
        return 0
    return max(0, raw)


def apply_worn_speed_grants(view: dict[str, Any]) -> dict[str, Any]:
    """Overlay worn speed-type grants on the view's ``swim_speed`` / ``fly_speed``.

    The pre-worn baseline is remembered under ``WORN_SPEED_BASE_KEY`` so a shape
    refresh can replace the overlay instead of stacking on top of it: a shape
    that drops the ring must return the view to its own legs, and a shape that
    grants a faster fly speed must still beat the ring.  Grants do not stack
    with each other either -- one per type, highest wins.
    """

    base = view.get(WORN_SPEED_BASE_KEY)
    if not isinstance(base, Mapping):
        base = {
            "swim": _worn_speed_feet(view.get("swim_speed")),
            "fly": _worn_speed_feet(view.get("fly_speed")),
        }
    base_swim = _worn_speed_feet(base.get("swim"))
    base_fly = _worn_speed_feet(base.get("fly"))
    view[WORN_SPEED_BASE_KEY] = {"swim": base_swim, "fly": base_fly}
    grants = worn_speed_grants(
        view.get("worn"), speed=_worn_speed_feet(view.get("speed")),
    )
    view["swim_speed"] = max(base_swim, grants.get("swim", 0))
    view["fly_speed"] = max(base_fly, grants.get("fly", 0))
    return view


def apply_worn_speed_grants_to_profile(
    profile: dict[str, Any], grants: Any, *, speed: int,
) -> dict[str, Any]:
    """Fold worn speed-type grants into a ``derive_movement_profile`` result.

    Canonical derived carries the speed types it always had (climb and swim);
    a fly grant stays a projection fact like long-effect flight and is not
    written here.  ``grants`` is the normalized ``speed_grants`` list from the
    worn aggregation; the caller recomputes the profile from scratch, so a
    removed ring simply stops raising it.
    """

    resolved = worn_speed_grants({"speed_grants": grants}, speed=speed)
    base = _worn_speed_feet(profile.get("swim_speed"))
    # The combat projection needs the natural speed when a form drops worn gear.
    profile[SWIM_SPEED_BASE_KEY] = base
    profile["swim_speed"] = max(base, resolved.get("swim", 0))
    return profile


def merge_worn_speed_base(
    view: dict[str, Any], *, swim: Any = 0, fly: Any = 0,
) -> dict[str, Any]:
    """Fold a shape's speeds into the pre-worn baseline before re-applying worn.

    Called by the shape merge in place of "max against the current field": the
    current field may already contain the worn grant, and a shape that drops
    the item must not inherit it.
    """

    base = view.get(WORN_SPEED_BASE_KEY)
    if not isinstance(base, Mapping):
        base = {"swim": view.get("swim_speed"), "fly": view.get("fly_speed")}
    base_swim = max(_worn_speed_feet(base.get("swim")), _worn_speed_feet(swim))
    base_fly = max(_worn_speed_feet(base.get("fly")), _worn_speed_feet(fly))
    view[WORN_SPEED_BASE_KEY] = {"swim": base_swim, "fly": base_fly}
    view["swim_speed"] = base_swim
    view["fly_speed"] = base_fly
    return view


def apply_worn_projection(
    view: dict[str, Any], character: Mapping[str, Any], bundle: Any,
) -> dict[str, Any]:
    """Write the whole worn projection into a freshly built combat view.

    One call site for three facts that must move together: worn effects are
    aggregated exactly once (IT-1), ``set_ability`` replaces the ability scores
    every combat formula reads (IT-3a), and the two spell numbers are absolute
    values rather than deltas (IT-3b).  It runs before the shape merge: a shape
    overwrites ``abilities`` and filters the equipment, so both effects fall
    away during a transformation by construction.
    """

    # 同调绑定是 canonical 上的事实：视图里不带这一项，"需同调"的
    # 穿戴效果就无法判断自己到底生效没有。
    view["attuned_refs"] = sorted(attuned_refs(character))
    view["worn"] = worn_effects(view, bundle).as_payload()
    # 静态穿戴（腰带）与限时条件（力量药水）都是"属性变为 N"，走同一个取高
    # 函数：两次调用等价于 max 合并，谁先谁后不影响结果。
    view["abilities"] = effective_abilities(
        effective_abilities(
            view.get("abilities") or {}, view["worn"].get("set_ability") or {},
            view["worn"].get("ability_bonus"),
        ),
        condition_set_ability(view.get("conditions")),
        ability_caps=bundle_condition_caps(bundle, view.get("conditions")),
    )
    view.update(spell_numbers(character, view["worn"]))
    apply_worn_speed_grants(view)
    return apply_worn_darkvision_senses(view)


def apply_worn_darkvision_senses(view: dict[str, Any]) -> dict[str, Any]:
    """Fold the strongest worn ``darkvision`` grant into ``view["senses"]``.

    Baseline darkvision rows (species / feature / stat block) stay untouched for
    provenance; ``sense_map`` takes ``max``, so appending ``base + grant`` yields
    the summed range.  Rows emitted by an earlier pass are stripped first via
    ``WORN_DARKVISION_BASE_KEY``, keeping re-application and shape refreshes
    idempotent and dropping the grant cleanly when the item leaves equipment.
    """

    worn = view.get("worn")
    raw_rows = worn.get("darkvision") if isinstance(worn, Mapping) else None
    best: tuple[int, str] | None = None
    if isinstance(raw_rows, list):
        for row in raw_rows:
            if not isinstance(row, Mapping):
                continue
            feet = row.get("range_ft")
            source = row.get("source")
            if (
                isinstance(feet, int) and not isinstance(feet, bool)
                and MIN_WORN_DARKVISION_FT <= feet <= MAX_WORN_DARKVISION_FT
                and isinstance(source, str) and source
                and (best is None or feet > best[0])
            ):
                best = (feet, source)
    previous = view.get(WORN_DARKVISION_BASE_KEY)
    if best is None and previous is None:
        return view
    prev_sources = (
        {s for s in previous if isinstance(s, str)}
        if isinstance(previous, list) else set()
    )
    base_rows = [
        dict(row) for row in (view.get("senses") or [])
        if isinstance(row, Mapping)
        and not (
            row.get("code") == "darkvision"
            and row.get("source") in prev_sources
        )
    ]
    if best is None:
        view["senses"] = base_rows
        view.pop(WORN_DARKVISION_BASE_KEY, None)
        return view
    base_ft = 0
    for row in base_rows:
        if row.get("code") == "darkvision":
            val = row.get("range_ft")
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                base_ft = max(base_ft, int(val))
    base_rows.append({
        "code": "darkvision", "range_ft": base_ft + best[0], "source": best[1],
    })
    view["senses"] = base_rows
    view[WORN_DARKVISION_BASE_KEY] = [best[1]]
    return view


def worn_projection_fields(
    character: Mapping[str, Any], bundle: Any,
) -> dict[str, Any]:
    """Canonical-side worn facts an out-of-combat view must carry.

    Exploration builds its view from ``ruleset_character`` rather than an actor
    view, so it cannot call ``apply_worn_projection``: there is no ``view`` to
    project onto yet.  Reading the equipment and attunement facts here keeps the
    owner in ``items/`` and avoids a second copy in ``exploration/engine.py``.
    """
    equipment = character.get("equipment")
    refs = equipment.get("item_refs") if isinstance(equipment, Mapping) else None
    return worn_effects(
        {"equipment_refs": list(refs or []), "attuned_refs": sorted(attuned_refs(character))},
        bundle,
    ).as_payload()


def refresh_worn_after_shape(
    view: dict[str, Any], character: Mapping[str, Any], bundle: Any,
) -> dict[str, Any]:
    """Recompute the worn projection after a shape filters the equipment.

    A shape that drops an item must also drop its bonus; the two spell numbers
    are absolute, so a replacement here cannot double-count the wand.
    """
    view["worn"] = worn_effects(view, bundle).as_payload()
    view.update(spell_numbers(character, view["worn"]))
    apply_worn_speed_grants(view)
    return apply_worn_darkvision_senses(view)


def spell_numbers_of(character: Mapping[str, Any], bundle: Any) -> dict[str, int]:
    """Absolute spell numbers including what this character currently wears."""
    return spell_numbers(character, worn_projection_fields(character, bundle))


def spell_numbers(
    character: Mapping[str, Any], worn: Mapping[str, Any] | None,
) -> dict[str, int]:
    """The two spell numbers this character casts with right now.

    Returns **absolute** values (``derived`` base + worn bonus), never a delta:
    the combat view runs this once per projection *and* once more after a shape
    filters the equipment, so an additive contract would count the wand twice on
    the second pass.  Absolute values make the second call a replacement, and a
    shape that drops the equipment falls back to the base with no extra branch.

    A character whose sheet never computed one of these has no such number to
    raise.  Reading "missing" as zero would let a fighter holding the wand claim
    a spell attack bonus the rules never gave them -- and
    ``spell_resolution`` reads that field whenever it rolls a spell attack, so
    the invented number would be spendable.
    """

    source = character.get("derived")
    derived = source if isinstance(source, Mapping) else {}
    bonus = (worn or {}).get("spell_bonus")
    granted = bonus if isinstance(bonus, Mapping) else {}
    numbers: dict[str, int] = {}
    for axis in SPELL_BONUS_AXES:
        field = SPELL_BONUS_FIELDS[axis]
        base = derived.get(field)
        if isinstance(base, bool) or not isinstance(base, int):
            numbers[field] = 0
            continue
        amount = granted.get(axis, 0)
        if isinstance(amount, bool) or not isinstance(amount, int):
            amount = 0
        numbers[field] = base + amount
    return numbers
