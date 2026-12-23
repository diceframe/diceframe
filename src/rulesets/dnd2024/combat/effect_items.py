"""S0-EFFECT1：载荷的唯一形状（v2）。

本模块回答一件事：**"对某个目标造成什么"**。它不回答"什么时候""对谁""花什么"
——那三件事属于来源（casting-shape）与窗口层。

形状分两层：

* **原子载荷**（18 个）：``damage`` ``heal`` ``temp_hp`` ``extra_damage``
  ``condition`` ``remove_condition`` ``push`` ``teleport`` ``modifier`` ``mark``
  ``grant`` ``zone`` ``dispel`` ``revive`` ``area`` ``end_concentration`` ``form`` ``summon``。每个
  自带闭集。``end_concentration`` 不落状态，它结束目标正在维持的那段专注
  （Sleet Storm 的"have the Prone condition and lose Concentration"）。
  ``zone`` 是"留下来的一个遮蔽/几何事实"，``area`` 是"这块地在什么时候对谁结算
  什么"——雾墙与火球都有形状，但只有后者的形状带逐次结算。
* **维度**（5 个）：``scope`` ``gate`` ``lifetime`` ``upkeep`` ``face``。
  ``gate`` 回答"落不落地"，``lifetime`` 回答"活多久"，``upkeep`` 回答"谁回来
  问它"，``face`` 回答"属于攻击的哪一面"。

一个 item 至少有一个原子载荷；纯维度 item 是空效果，拒绝。

**事件形状不属于这里**：``render_effect`` 把 item 渲染成既有的线上事件
（``condition.applied`` / ``dnd2024.position.changed`` / ``resource.changed``），
``source`` 由生产方声明，不从条件名反推。这是存档兼容的唯一手段。

**收纳口径**（本片边界）：只收「主动选择目标并造成效应」的效应那一半。
改结算的（``dash`` / ``action_surge`` / 受击面的伤害倍率与减伤）不进 item——
它们不产生新状态，只改一次正在结算的数值。
"""

from __future__ import annotations

from collections.abc import Container, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from ..character.primitives import ABILITY_IDS, DAMAGE_TYPES
from .effect_legacy import (
    LEGACY_ONLY_FIELDS,
    LEGACY_RIDER_KINDS,
    legacy_to_v2,
    looks_like_v2 as _looks_like_v2,
)
from .modifier_values import validate_modifier_values
from .healing_declarations import FULL_HEALING
from .primitives import CombatIntentError
from .spatial import AREA_GEOMETRY_KEYS

# ---------------------------------------------------------------------------
# 闭集
# ---------------------------------------------------------------------------

#: ``shared_roll`` 回答"同一句话里的这组伤害骰，对被点名的多个目标算一组还是各算
#: 一组"（`S0SP_EFFECT_ALIGNMENT_CONTRACT` §3）。**缺省 false＝每个目标各掷**：
#: `magic_missile` 的每一发、每次单独应用都是各掷；`fireball` 的"each creature
#: takes 8d6"才是共享。它放在 payload 而不是应用点，因为这是规则事实——放应用点
#: 会让同一份内容在不同调用方行为不同，而内容作者无从表达。
DAMAGE_FIELDS = frozenset({"dice", "type", "type_choice", "type_by_alignment", "half_on_success", "parts", "shared_roll"})
HEAL_FIELDS = frozenset({"dice", "full", "add_ability", "prone_reaction_stand"})
TEMP_HP_FIELDS = frozenset({"dice", "flat"})
#: ``extra_damage`` 的 ``type`` 是法术 ``damage_type`` 在归一那一刻的副本，结算里
#: **没有读者**：额外那一段并进同一棵伤害树，抗性/免疫按整棵树一个类型定价
#: （见 `hit_triggers._hit_trigger_spell_damage`）。留着是因为效应项要能自述
#: "这段是什么伤害"；真出现额外段与本体不同型的法术，该拆第二个伤害事件，不是
#: 在这里给 readers 加分支。
EXTRA_DAMAGE_FIELDS = frozenset({"dice", "type", "vs_creature_types"})
CONDITION_FIELDS = frozenset({"code", "escape_dc", "escape_checks", "while_in_zone", "meta"})
PUSH_FIELDS = frozenset({"feet", "size_at_most"})
TELEPORT_FIELDS = frozenset({"feet"})
FORM_FIELDS = frozenset({"creature_type", "ends_on_temp_hp"})
SUMMON_FIELDS = frozenset({"kind"})
MODIFIER_FIELDS = frozenset({
    "armor_class", "resistance", "resistance_choice", "resistance_except",
    "obscurement", "speed", "roll", "sense", "light", "attack_bonus",
    "immune_conditions", "opportunity_attacks",
})
MARK_FIELDS = frozenset({"damage", "type", "kind", "duration_hours", "hours_by_slot", "retarget_ft", "grants_skills"})
GRANT_FIELDS = frozenset({"resource", "amount"})
ZONE_FIELDS = frozenset({"obscurement", "radius_ft", "magical", "darkness"})
#: 区域（AoE）：几何子键与 `settlements` 一起回答"这块地是什么形状、谁在里面、
#: 什么时候挨什么"。**这不是第二个读取者**：结算引擎读的是目录原文
#: （`catalog._validate_area_effect` 在装载期把关），本载荷只把同一段声明收进
#: v2 词汇，使"这条法术有效应"与"子键闭集"两件事在归一处都成立。
#: 几何子键直接取 `spatial.AREA_GEOMETRY_KEYS`（"哪些字段构成一块区域"只有那
#: 一个答案），再加 `settlements`——它回答"谁、什么时候、挨什么"，不是几何。
#: **有序元组是权威**：载荷的键序就是这里的顺序。用 frozenset 直接构造字典会让
#: 键序随 `PYTHONHASHSEED` 变，而这个仓库把键序当契约（见 ENGINEERING_RULES）。
#: S0-SP fill：区域的遮蔽等级与 `difficult_terrain` 同为场地事实，随 `area`
#: 载荷一起归一（`obscuring_zone` 那边同一个字段归一成 `zone.obscurement`）。
AREA_ORDER = (
    *AREA_GEOMETRY_KEYS, "settlements", "difficult_terrain", "level",
    "anchor", "self_driven_ft", "once_per_turn", "speed_halved",
    "designates_unaffected", "blocks_movement", "blocks_sight", "blocks_light",
)
AREA_FIELDS = frozenset(AREA_ORDER)
DISPEL_FIELDS = frozenset({"max_level", "check_ability"})
REVIVE_FIELDS = frozenset({"hp", "stabilized_only"})
#: 失去专注：不是一种状态，而是一次后果——结束目标正在维持的那段专注。
#: 没有参数：谁的专注、由谁结束都已在来源与目标里，载荷自己不再说一遍。
END_CONCENTRATION_FIELDS: frozenset[str] = frozenset()

#: 每个原子载荷的字段闭集。值是 ``None`` 的载荷取列表或标量（见 ``_check``）。
PAYLOAD_FIELDS: dict[str, frozenset[str] | None] = {
    "damage": DAMAGE_FIELDS,
    "heal": HEAL_FIELDS,
    "temp_hp": TEMP_HP_FIELDS,
    "extra_damage": EXTRA_DAMAGE_FIELDS,
    "condition": CONDITION_FIELDS,
    "remove_condition": None,
    "push": PUSH_FIELDS,
    "teleport": TELEPORT_FIELDS,
    "form": FORM_FIELDS,
    "summon": SUMMON_FIELDS,
    "modifier": MODIFIER_FIELDS,
    "mark": MARK_FIELDS,
    "grant": GRANT_FIELDS,
    "zone": ZONE_FIELDS,
    "area": AREA_FIELDS,
    "dispel": DISPEL_FIELDS,
    "revive": REVIVE_FIELDS,
    "end_concentration": END_CONCENTRATION_FIELDS,
}

EFFECT_PAYLOADS = frozenset(PAYLOAD_FIELDS)

#: 没有参数的载荷：``{"dispel": {}}`` 的"空"不是缺字段，而是这类效应的全部信息
#: 就是"它发生了"。`dispel` 的环阶上限与 `revive` 的 1 点生命都由施放时的上下文
#: 决定，不在目录数据里——硬塞一个默认值才是编数据。校验器必须能区分
#: "载荷本身没有必填字段"与"写了载荷却什么也没说"。
PARAMETERLESS_PAYLOADS = frozenset({"dispel", "revive", "end_concentration"})

GATE_FIELDS = frozenset({"save", "size_at_most", "creature_types"})
#: `open_ended`：这条效应**没有 `duration` 词**，结束由别的机制决定——被消费
#: （"下一次豁免"、"下一次攻击"），或由来源自己的时钟（`expires_at_minute`）。
#: 它与"缺失 `duration`"不同：缺失是"没声明"，渲染器会补 `"combat"` 这个
#: 生命周期标记；`open_ended` 是明确的"不要写 `duration`"。
LIFETIME_FIELDS = frozenset({
    "tier", "duration", "ends_on", "rounds", "open_ended", "ends_on_damage",
})
#: `repeat_fail`：重复豁免**失败**时落什么（升级链）。睡眠术用它：第一次失败
#: 是失能，第二次失败改成昏迷。形状是效果项列表，与载荷同一套词汇——升级后的
#: 状态要能带自己的来源、期限与渲染顺序，不能是一个裸状态码。
UPKEEP_FIELDS = frozenset({
    "concentration", "repeat_save", "retarget_ft", "repeat_fail",
    # S0-SP8：重复豁免的时点（`holder_turn_end` 缺省 / `holder_turn_start`）。
    # 与 `repeat_save` 成对，所以同在 upkeep；效应层的对应键 `save_repeat_at`
    # 与 `save_repeat` 一起在 `SPELL_LIFETIME_FIELDS`（寿命链的另一段）。
    "repeat_save_at",
    # S0-SP7：法术活着时还能再用一次的动作（`{cost: action|bonus_action}`）。
    # 归 upkeep 是因为它回答"谁在维护、维护期间还能做什么"，不产生事件。
    "repeat",
})
SAVE_FIELDS = frozenset({"ability", "dc"})

SCOPE_VALUES = frozenset({"target", "self", "area", "multi"})
FACE_VALUES = frozenset({"hit", "miss"})
LIFETIME_TIERS = frozenset({"instant", "expiring", "maintained"})
#: `ends_on_damage` 的值域。`True` 是"任何伤害都结束"（Turn Undead、Hold
#: Person、睡眠术）；`"caster_or_allies"` 是"只有施法者或其盟友造成的伤害才
#: 结束"——2024 魅惑类法术的原文是 "until you or your allies damage it"，
#: 别人（比如目标自己的同伙、或一场与施法者无关的意外）打的伤害不结束它。
#: 判据的唯一落点是 `reducer_health.end_damage_conditions`：它把伤害事件上的
#: `source_actor_id` 与条件实例上的施法者按阵营比较（`actor_side`）。
CAST_OR_ALLIES = "caster_or_allies"
ENDS_ON_DAMAGE_VALUES = frozenset({CAST_OR_ALLIES})

EFFECT_DIMENSIONS = frozenset({"scope", "gate", "lifetime", "upkeep", "face"})

#: 效果项顶层字段闭集。少一个意味着某条规则表达不了；多一个意味着有数据
#: 会静默失效——所以未知字段一律拒绝，不做"尽力而为"。
EFFECT_FIELDS_V2 = EFFECT_PAYLOADS | EFFECT_DIMENSIONS

#: `save_action` 结果行**输入方言**允许的平铺字段。这是客户端提交的形状，
#: 不是 v2 item——归一器负责把它翻成 v2，两个闭集因此可以各自演进。
SAVE_ACTION_ROW_FIELDS = frozenset({
    "damage", "condition", "push", "duration", "escape_dc",
    "max_target_size", "save", "half_on_success", "save_repeat",
})

LIFETIME_INSTANT = "instant"
LIFETIME_EXPIRING = "expiring"
LIFETIME_MAINTAINED = "maintained"


@dataclass(frozen=True)
class EffectSource:
    """一次落地的来源事实，外加**这个发射点的键序**。

    效果项回答"目标身上落什么"；这里回答同一句话的另一半——**以谁的名义落地、
    多久、凭什么抵抗、按什么顺序写进事件**。前四个都由落地那一刻算（环阶、
    超魔法、施法属性），目录数据里没有，所以不能塞进 item：`duration_rounds`
    是 3 轮，而"3 轮"在日志里写成什么、被 Extended Spell 翻倍后是多少，
    只有施放那一刻知道。

    法术、职业特性、怪物 rider 的差别只在**填哪些字段**，不在类型：三套
    `*Source` 会让 `render_effect` 长出第三个 `*_source` 形参，那正是
    "每套方言一个形状"在函数签名上重演。

    ``order`` 是这个发射点的历史键序。它不是风格：事件流进存档，旧事件的顺序
    是既有事实，而不同发射点的顺序**本来就不同**（rider 的 `source_actor_id`
    在 `duration` 之前，法术与特性侧在之后）。所以顺序由发射点声明，渲染器
    只负责照着排——`_ordered` 会拒绝任何不在 ``order`` 里的键，拼错或漏登记
    都立刻失败，而不是静默丢掉。
    """

    # --- 施放快照 ---
    ref: str = ""
    level: int = 0
    duration_text: str = ""
    save_dc: int | None = None
    resist_types: tuple[str, ...] = ()
    #: 谁在维护这条效应。平时由 item 的 `upkeep.concentration` 推出来（"这个
    #: 法术要专注"），但**区域**是例外：专注写在区域上，不在结算的每一项上，
    #: 所以区域结算自己声明维护者。留空表示"没有维护者"，与"忘了填"无关。
    concentration_owner: str = ""
    # --- 特性声明 ---
    feature_id: str = ""
    channel_effect: str = ""
    #: 生产方声明的 rider 种类（`condition` / `prone` / ...）。武器精通与
    #: save_action 结果行没有种类，留空，事件里就不出现这个键。
    source_rider: str = ""
    #: item 的 `lifetime.rounds` 该落成哪个事件键。两套历史写法都有人读：
    #: Intimidating Presence 用 `turns_remaining`，Superior Defense 用
    #: `duration_rounds`。"还能撑几轮"只有一个语义，键名由发射点定。
    rounds_key: str = "turns_remaining"
    # --- 到期机制等：由来源按自己的时钟算，不进 item，但必须登记进 order ---
    extra: tuple[tuple[str, Any], ...] = ()
    # --- 该发射点的历史键序（空 = 未声明：落地 `condition.applied` 时直接报错） ---
    order: tuple[str, ...] = ()

    @property
    def is_cast(self) -> bool:
        """这条效应是不是某次施放的产物。

        施放侧有它自己的快照与顺序；这不是"又一个来源类型"，而是一个开关。
        """

        return bool(self.ref)


#: rider（怪物动作、武器精通、save_action 结果行）的键序。
#: `source_actor_id` 在 `duration` 之前——与法术侧相反，不是笔误。
ORDER_RIDER = (
    "type", "target_id", "condition", "source_actor_id", "source_rider",
    "duration", "expires_after", "escape_dc",
)

#: 施放侧：`duration` 先，五个快照在后，可选项夹在中间。
ORDER_SPELL = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "concentration_owner", "source_spell_ref", "source_spell_level",
    "ends_on", "resist_damage_types", "save_repeat", "expires_after", "escape_dc",
    # 两个 2026-12 新增的键排在最后：它们是新发射点的键，历史形状不受影响。
    "ends_on_damage", "repeat_fail",
    # S0-SP S4/S5：限定挣脱检定的能力（`escape_checks`）与离区即终止条件的区域绑定（`zone_id`）。
    "escape_checks", "zone_id",
)

#: 应用点自己掷过豁免的那些来源（武器精通、`save_action` 结果行）：
#: `duration` 在 `source_actor_id` 之前。与 ORDER_RIDER 只差这两个键的位置，
#: 但那就是它们各自的历史形状，不能合并。
ORDER_APPLICATION = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "source_rider", "expires_after", "escape_dc",
)

# 特性侧的顺序各自不同，所以按**发射点**逐个声明，不合并。这张表就是
# `docs/internal/design/S0EFFECT1_ALL_EFFECTS_SHAPE_2026-11-28.md` §7.1(c)
# 说的"顺序由发射点声明"：新增来源只加一行，不改渲染器。

#: Nature's Veil：`turns_remaining` 在 `source_actor_id` 之前。
ORDER_NATURES_VEIL = (
    "type", "target_id", "condition", "duration", "turns_remaining",
    "source_actor_id", "feature_id",
)

#: Superior Defense：两个时钟与排除式抗性都在来源声明里，`source_actor_id`
#: 与 `feature_id` 排在最后。
ORDER_SUPERIOR_DEFENSE = (
    "type", "target_id", "condition", "duration", "duration_minutes",
    "duration_rounds", "expires_at_minute", "expires_at_round",
    "resist_all_except", "ends_on_incapacitated", "source_actor_id", "feature_id",
)

#: Intimidating Presence：`channel_effect` 与 `save_repeat` 排在 `feature_id` 之后。
ORDER_INTIMIDATING_PRESENCE = (
    "type", "target_id", "condition", "duration", "turns_remaining",
    "source_actor_id", "feature_id", "channel_effect", "save_repeat",
)

#: Divine Sense：感知窗口。半径与生物类型进条件 meta，世界时钟由来源算。
ORDER_DIVINE_SENSE = (
    "type", "target_id", "condition", "duration", "duration_minutes",
    "expires_at_minute", "range_ft", "creature_types",
    "ends_on_incapacitated", "source_actor_id", "feature_id",
)

#: Turn Undead：两条条件（frightened / incapacitated）一起落，带"逃离谁"。
ORDER_TURN_UNDEAD = (
    "type", "target_id", "condition", "duration", "turns_remaining",
    "source_actor_id", "feature_id", "channel_effect", "ends_on_damage",
    "ends_on_source_incapacitated", "flees_from",
)

#: 被买下的"同类型伤害抵抗"（反应特性）：抗性列表排在 `source_actor_id` 之前。
ORDER_SUSTAINED = (
    "type", "target_id", "condition", "duration", "resist_damage_types",
    "source_actor_id", "feature_id",
)

#: 反应法术给的护盾类 AC 加值：加值排在最后。
ORDER_WARDING = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "armor_class_bonus",
)

#: Hide 的结果：`ends_on` 写在末尾，说明"攻击、造成伤害或施法即暴露"。
ORDER_HIDE = (
    "type", "target_id", "condition", "duration", "source_actor_id", "ends_on",
)

#: 最朴素的一支：`duration` 在 `source_actor_id` 之前，没有别的键。
#: 多个来源（Stunning Strike、稳定动作、GM 之外的状态）历史顺序恰好相同，
#: 所以共用；顺序不同的仍各自声明——共用不等于可以抹平。
ORDER_PLAIN = (
    "type", "target_id", "condition", "duration", "source_actor_id",
)

#: Steady Aim 的两条：优势没有 `source_actor_id`，减速有。两条不一致是历史事实。
ORDER_STEADY_AIM_ADVANTAGE = ("type", "target_id", "condition", "duration")
ORDER_STEADY_AIM_SLOW = (
    "type", "target_id", "condition", "duration", "source_actor_id",
)

#: GM 裁定原语：来源是 `source: "gm"` 而不是 `source_actor_id`，`duration` 可选。
ORDER_GM = ("type", "target_id", "condition", "source", "duration", "expires_after")

#: Rage：两个布尔状态排在 `source_actor_id` 之前。
ORDER_RAGE = (
    "type", "target_id", "condition", "duration", "turns_remaining",
    "sustained_this_turn", "established", "source_actor_id",
)

#: Innate Sorcery：没有 `duration` 词，结束由 `expires_at_minute` 判定。
ORDER_INNATE_SORCERY = (
    "type", "target_id", "condition", "source_actor_id", "paid_with",
    "expires_at_minute",
)

#: 命中触发窗口的特性条件（S0-HT1）：`duration` 在 `source_actor_id` 之前，
#: `feature_id` 排最后（与施放侧相反，与 ORDER_PLAIN 同形再加来源特性）。
ORDER_HIT_TRIGGER = (
    "type", "target_id", "condition", "duration", "source_actor_id", "feature_id",
)

#: Smite of Protection：触发法术与"半掩蔽"三项都排在 `feature_id` 之后。
ORDER_SMITE_OF_PROTECTION = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "feature_id", "source_spell_ref", "cover_source_feature_id",
    "cover_armor_class_bonus", "cover_dex_save_bonus",
)

#: Cunning Strike：可选键最多的一支，顺序按历史写法逐项列出。
ORDER_CUNNING = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "source_feature", "save_repeat", "ends_on_damage", "turn_choice_limit",
    "turns_remaining", "expires_after",
)

#: Monster ability-rule trigger emission (S1): the rule's source code rides in
#: `source_feature`; lifetime rounds keep the generic `turns_remaining` key.
ORDER_ABILITY_RULE = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "source_feature", "turns_remaining", "ends_on", "expires_after",
    "escape_dc", "escape_checks",
)

#: 来源用 `source_feature` 而不是 `feature_id` 的那一族：Brutal Strike、
#: Open Hand Technique、Reckless Attack 的历史顺序恰好相同，所以共用一张表。
#: 共用不等于可以抹平——顺序真的不同时仍然各自声明。
ORDER_SOURCE_FEATURE = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "source_feature",
)

#: staggering 的第一条没有 `duration` 键：它是消费型（"下一次豁免"）。
ORDER_SOURCE_FEATURE_OPEN_ENDED = (
    "type", "target_id", "condition", "source_actor_id", "source_feature",
)

#: Sundering 额外带一个攻击加值，排在 `source_feature` 之前。
ORDER_SUNDERING = (
    "type", "target_id", "condition", "duration", "source_actor_id",
    "attack_bonus", "source_feature",
)

#: Sacred Weapon：武器绑定数据与光照声明都在事件里，`source_actor_id` 与
#: `feature_id` 排最后。
ORDER_SACRED_WEAPON = (
    "type", "target_id", "condition", "duration", "duration_minutes",
    "expires_at_minute", "weapon_ref", "bonus", "ability",
    "damage_type_choices", "bright_light_radius", "dim_light_beyond",
    "light_automation", "source_actor_id", "feature_id",
)

#: Hurl Through Hell：命中结算里发，`banishment` 排在最后。
ORDER_HURL_THROUGH_HELL = ("type", "target_id", "condition", "duration", "turns_remaining", "source_actor_id", "feature_id", "banishment")

#: Abjure Foes：`ends_on_damage` 与三选一限制排在 `channel_effect` 之后。
ORDER_ABJURE_FOES = (
    "type", "target_id", "condition", "duration", "turns_remaining",
    "source_actor_id", "feature_id", "channel_effect",
    "ends_on_damage", "turn_choice_limit",
)

#: Gaze of Two Minds: the link sits on the caster; linked id rides in the meta tail.
ORDER_GAZE_OF_TWO_MINDS = ("type", "target_id", "condition", "duration", "turns_remaining", "source_actor_id", "feature_id")


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_payload(key: str, value: Any, label: str) -> None:
    fields = PAYLOAD_FIELDS[key]
    if fields is None:
        # `remove_condition`：条件码列表。
        if not isinstance(value, list) or not value:
            raise CombatIntentError(f"{label} effect item {key} must be a non-empty list")
        if any(not isinstance(code, str) or not code for code in value):
            raise CombatIntentError(f"{label} effect item {key} has an empty code")
        return
    if not isinstance(value, dict):
        raise CombatIntentError(f"{label} effect item {key} must be an object")
    if not value and key not in PARAMETERLESS_PAYLOADS:
        raise CombatIntentError(f"{label} effect item {key} is empty")
    unknown = sorted(set(value) - fields)
    if unknown:
        raise CombatIntentError(f"{label} effect item {key} has unknown field(s): {unknown[0]}")
    if key in {"damage", "extra_damage"}:
        if not str(value.get("dice") or ""):
            raise CombatIntentError(f"{label} effect item {key} needs dice")
        shared = value.get("shared_roll")
        if shared is not None and not isinstance(shared, bool):
            # `"true"` / `1` 都算"写错了"：读的一方要么按布尔分支走，要么按
            # 存在性判断，两种猜法会给出相反的行为。
            raise CombatIntentError(
                f"{label} effect item {key} shared_roll must be a boolean"
            )
        choice = value.get("type_choice")
        if choice is not None and (
            not isinstance(choice, list) or not choice or "type" in value
        ):
            # 类型要么已知、要么由施放时选，两者只能有一个：同时给会让读的一方
            # 悄悄丢掉"选择"这层语义，把"火焰或寒冷"变成"火焰"。
            raise CombatIntentError(
                f"{label} effect item {key} takes type or type_choice, not both",
            )
        by_alignment = value.get("type_by_alignment")
        if by_alignment is not None:
            # 2024 Spirit Guardians：伤害类型不是施放时选的，而是随施法者的
            # 道德阵营（good / neutral → radiant，evil → necrotic）。三档都
            # 必须写明、值必须是合法伤害类型——缺一档会让某个阵营的施法者
            # 结算时无类型可落。
            if (
                "type" in value
                or "type_choice" in value
                or not isinstance(by_alignment, dict)
                or set(by_alignment) != {"good", "neutral", "evil"}
                or any(
                    not isinstance(kind, str) or kind not in DAMAGE_TYPES
                    for kind in by_alignment.values()
                )
            ):
                raise CombatIntentError(
                    f"{label} effect item {key} type_by_alignment is invalid"
                )
    if key == "heal":
        dice = str(value.get("dice") or "")
        full = value.get("full")
        if full is not None and full is not True:
            raise CombatIntentError(f"{label} effect item heal full must be true")
        if not dice and not full:
            raise CombatIntentError(f"{label} effect item heal needs dice")
        if dice and full:
            # 平直/回满二选一：同时给两种来源，读的一方只能挑一个。
            raise CombatIntentError(
                f"{label} effect item heal takes dice or full, not both"
            )
        for flag in ("add_ability", "prone_reaction_stand"):
            if flag in value and not isinstance(value[flag], bool):
                raise CombatIntentError(
                    f"{label} effect item heal {flag} must be a boolean"
                )
    if key == "temp_hp" and ("dice" in value) == ("flat" in value):
        # 二选一：同时给两种来源，读的一方只能挑一个，另一个静默失效。
        raise CombatIntentError(f"{label} effect item temp_hp takes dice or flat, not both")
    if key == "condition":
        if not str(value.get("code") or ""):
            raise CombatIntentError(f"{label} effect item condition needs a code")
        escape_dc = value.get("escape_dc")
        if escape_dc is not None and escape_dc != "spell":
            # `"spell"` 是 S4 新增的来源表达式：落地那一刻取施法者的法术豁免
            # DC（`_settlement_source` 已经带着它）。其余仍须是 1..30 的整数，
            # bool 是 int 的子类，不能当成"1 点 DC"。
            if (
                isinstance(escape_dc, bool)
                or not isinstance(escape_dc, int)
                or not 1 <= escape_dc <= 30
            ):
                raise CombatIntentError(
                    f"{label} effect item condition escape_dc must be 1..30 or 'spell'"
                )
        checks = value.get("escape_checks")
        if checks is not None and (
            not isinstance(checks, list)
            or not checks
            or any(not isinstance(item, str) or item not in ABILITY_IDS for item in checks)
        ):
            raise CombatIntentError(
                f"{label} effect item condition escape_checks is invalid"
            )
        if "while_in_zone" in value and not isinstance(value["while_in_zone"], bool):
            raise CombatIntentError(f"{label} effect item condition while_in_zone must be a boolean")
        meta = value.get("meta")
        if meta is not None and not isinstance(meta, dict):
            raise CombatIntentError(f"{label} effect item condition meta must be an object")
    if key == "push":
        feet = value.get("feet")
        if not _is_int(feet) or feet == 0:
            raise CombatIntentError(f"{label} effect item push needs a non-zero feet")
    if key == "teleport" and not _is_int(value.get("feet")):
        raise CombatIntentError(f"{label} effect item teleport needs a distance")
    if key == "form" and (not str(value.get("creature_type") or "") or not isinstance(value.get("ends_on_temp_hp", False), bool)):
        raise CombatIntentError(f"{label} effect item form needs a creature_type and a boolean ends_on_temp_hp")
    if key == "summon" and str(value.get("kind") or "") not in {"statblock", "template"}:
        raise CombatIntentError(f"{label} effect item summon needs a statblock or template kind")
    if key == "zone":
        # 区域是"留下的一个事实"：几何（半径）与"是否魔法"都是这个事实的属性，
        # 不是施放程序的一部分——同样一个 20 尺球，是雾还是火墙，差别在效应里。
        if not str(value.get("obscurement") or "") and not _is_int(value.get("radius_ft")):
            raise CombatIntentError(f"{label} effect item zone needs obscurement or radius")
    if key == "area":
        # 闭集已在上面查过；这里只查"这条区域说清了没有"。逐次结算的内容由
        # `catalog._validate_area_effect` 在装载期校验——两处都查同一份数据会
        # 各自漂移，所以这里不重复它的细则（触发词、豁免属性、效果白名单）。
        if not str(value.get("shape") or ""):
            raise CombatIntentError(f"{label} effect item area needs a shape")
        settlements = value.get("settlements")
        if not isinstance(settlements, list) or not settlements:
            raise CombatIntentError(f"{label} effect item area needs settlements")
    if key == "grant" and not str(value.get("resource") or ""):
        raise CombatIntentError(f"{label} effect item grant needs a resource")
    if key == "modifier":
        validate_modifier_values(value, label)


def valid_ends_on_damage(value: Any) -> bool:
    """`ends_on_damage` 的合法值：布尔（任何伤害 / 不结束）或点名的那一格。"""

    return isinstance(value, bool) or (
        isinstance(value, str) and value in ENDS_ON_DAMAGE_VALUES
    )


def _check_dimension(key: str, value: Any, label: str) -> None:
    if key in {"scope", "face"}:
        allowed = SCOPE_VALUES if key == "scope" else FACE_VALUES
        if value not in allowed:
            raise CombatIntentError(f"{label} effect item {key} is invalid")
        return
    if not isinstance(value, dict) or not value:
        raise CombatIntentError(f"{label} effect item {key} must be a non-empty object")
    fields = {"gate": GATE_FIELDS, "lifetime": LIFETIME_FIELDS, "upkeep": UPKEEP_FIELDS}[key]
    unknown = sorted(set(value) - fields)
    if unknown:
        raise CombatIntentError(f"{label} effect item {key} has unknown field(s): {unknown[0]}")
    if key == "gate":
        save = value.get("save")
        if save is not None:
            if not isinstance(save, dict):
                raise CombatIntentError(f"{label} effect item gate.save must be an object")
            unknown = sorted(set(save) - SAVE_FIELDS)
            if unknown:
                raise CombatIntentError(
                    f"{label} effect item gate.save has unknown field(s): {unknown[0]}",
                )
            if not str(save.get("ability") or ""):
                raise CombatIntentError(f"{label} effect item gate.save needs an ability")
            dc = save.get("dc")
            if dc is not None:
                if isinstance(dc, bool) or not isinstance(dc, int):
                    if not isinstance(dc, dict):
                        raise CombatIntentError(
                            f"{label} effect item gate.save.dc must be an integer "
                            "or dynamic DC object"
                        )
                    if (
                        set(dc) != {"base", "plus_damage_taken"}
                        or isinstance(dc.get("base"), bool)
                        or not isinstance(dc.get("base"), int)
                        or not 0 <= dc["base"] <= 30
                        or dc.get("plus_damage_taken") is not True
                    ):
                        raise CombatIntentError(
                            f"{label} effect item gate.save.dc dynamic object is invalid"
                        )
                elif not 1 <= dc <= 30:
                    raise CombatIntentError(
                        f"{label} effect item gate.save.dc must be in 1..30"
                    )
    if key == "lifetime":
        tier = value.get("tier")
        if tier is not None and tier not in LIFETIME_TIERS:
            raise CombatIntentError(f"{label} effect item lifetime.tier is invalid")
        if "ends_on_damage" in value and not valid_ends_on_damage(value["ends_on_damage"]):
            raise CombatIntentError(
                f"{label} effect item lifetime.ends_on_damage must be a boolean "
                f"or {CAST_OR_ALLIES!r}"
            )
    if key == "upkeep" and "repeat_fail" in value:
        # 升级链只在"重复豁免失败"那一刻发生；没有 `repeat_save` 就没有那一刻，
        # 写了也永远不会触发——这与"声明了没人用"是同一种静默失效。
        if not value.get("repeat_save"):
            raise CombatIntentError(
                f"{label} effect item upkeep.repeat_fail needs repeat_save"
            )
        items = value["repeat_fail"]
        if not isinstance(items, list) or not items:
            raise CombatIntentError(
                f"{label} effect item upkeep.repeat_fail must be a non-empty list"
            )
        for item in items:
            validate_effect_item(item, label)


def validate_effect_item(item: Any, label: str) -> None:
    """一个 v2 效果项。未知字段、空效果、载荷/维度形状错误都拒绝。"""

    if not isinstance(item, dict):
        raise CombatIntentError(f"{label} effect item must be an object")
    unknown = sorted(set(item) - EFFECT_FIELDS_V2)
    if unknown:
        raise CombatIntentError(f"{label} effect item has unknown field(s): {unknown[0]}")
    if not set(item) & EFFECT_PAYLOADS:
        raise CombatIntentError(f"{label} effect item has no payload")
    for key, value in item.items():
        if key in EFFECT_PAYLOADS:
            _check_payload(key, value, label)
        else:
            _check_dimension(key, value, label)


# ---------------------------------------------------------------------------
# 读
# ---------------------------------------------------------------------------


def lifetime_of(item: dict[str, Any]) -> str:
    """三档寿命。显式 ``lifetime.tier`` 优先，否则按维护者 / 到期点推断。"""

    lifetime = item.get("lifetime")
    if isinstance(lifetime, dict) and lifetime.get("tier"):
        return str(lifetime["tier"])
    if (item.get("upkeep") or {}).get("repeat_save"):
        return LIFETIME_MAINTAINED
    if isinstance(lifetime, dict) and (lifetime.get("duration") or lifetime.get("ends_on")):
        return LIFETIME_EXPIRING
    return LIFETIME_INSTANT


def duration_of(item: dict[str, Any], default: str = "combat") -> str:
    lifetime = item.get("lifetime")
    if isinstance(lifetime, dict) and lifetime.get("duration"):
        return str(lifetime["duration"])
    return default


def area_settles_at_cast(effect: dict[str, Any]) -> bool:
    """Whether every settlement this area declares fires inside the cast itself.

    Only ``on_create`` settles while the casting is still running -- and only
    there does the intent exist, which is what Overchannel and the metamagic
    plan are read from.  A zone that settles later is a battlefield fact: "this
    casting paid a point for Empowered Spell" is a decision of one casting and
    nobody stored it, so anything depending on it has to be refused up front
    rather than accepted and quietly ignored.
    """

    triggers = [
        str(rule.get("at")) for rule in effect.get("settlements") or ()
        if isinstance(rule, dict)
    ]
    return bool(triggers) and all(trigger == "on_create" for trigger in triggers)


def settlement_damage(effect: dict[str, Any]) -> dict[str, Any] | None:
    """The damage payload an area's settlements declare, if any deals damage.

    An area spell has no top-level ``damage``: the dice live in the settlement
    that lands them.  Read it from there rather than from a field the mode
    never fills.
    """

    for rule in effect.get("settlements") or ():
        if not isinstance(rule, dict):
            continue
        for item in rule.get("effect_items") or ():
            if isinstance(item, dict) and isinstance(item.get("damage"), dict):
                return dict(item["damage"])
    return None


def gate_of(item: dict[str, Any]) -> dict[str, Any]:
    gate = item.get("gate")
    return gate if isinstance(gate, dict) else {}


def damage_is_shared(item: dict[str, Any]) -> bool:
    """这条伤害对被点名的多个目标算一组骰，还是各算一组。

    **缺省 false**（每个目标各掷），只有显式写 ``shared_roll`` 才是共享
    （`S0SP_EFFECT_ALIGNMENT_CONTRACT` §3）。调用方据此决定"掷一次缓存"还是
    "每个目标各掷一次"；豁免永远逐目标，共享的只是伤害骰。
    """

    damage = item.get("damage")
    if not isinstance(damage, dict):
        return False
    return damage.get("shared_roll") is True


def _sub_object(item: dict[str, Any], key: str) -> dict[str, Any]:
    """维度子对象；缺失或类型不对一律当空。"""

    value = item.get(key)
    return value if isinstance(value, dict) else {}


def damage_item(items: list[dict[str, Any]], label: str) -> dict[str, Any]:
    """挑出带伤害的那一个 item。

    不写 ``items[0]``：顺序是实现细节，哪天归一器先产条件再产伤害，
    ``items[0]`` 就会把条件当伤害用。
    """

    for item in items:
        payload = item.get("damage")
        if isinstance(payload, dict) and payload.get("dice"):
            return item
    raise CombatIntentError(f"{label} effect has no damage item")


def extra_damage_item(items: list[dict[str, Any]], label: str) -> dict[str, Any] | None:
    """挑出"对特定生物多打一段"的那一个 item，没有就返回 None。

    与 ``damage_item`` 同一理由不写 ``items[0]``：顺序是实现细节。区别是这里
    缺项**不是错误**——绝大多数法术没有额外伤害段。
    """

    for item in items:
        payload = item.get("extra_damage")
        if isinstance(payload, dict) and payload.get("dice"):
            return item
    return None


# ---------------------------------------------------------------------------
# 归一：旧形状 → v2
# ---------------------------------------------------------------------------


def normalize_effect_item(raw: Any) -> dict[str, Any] | None:
    """任意一种旧形状 → v2。认不出来返回 None；形状错则拒绝。

    幂等：已是 v2 的 item 原样校验后返回。
    """

    if not isinstance(raw, dict):
        return None
    if _looks_like_v2(raw):
        if not raw:
            return None
        validate_effect_item(raw, "normalized")
        return dict(raw)
    return legacy_to_v2(raw, EFFECT_FIELDS_V2)


def declared_condition_codes(items: Any) -> list[str]:
    """Condition codes an effect-item list would apply once its gate is passed.

    The saving-throw purpose is derived from the authoritative pending effect
    (spell effect items, save-action outcome rows, zone settlement rules),
    never from a client-supplied intent field.  Both the normalized v2 shape
    (``{"condition": {"code": ...}}``) and a legacy bare string are read.
    """

    codes: list[str] = []
    if isinstance(items, (str, bytes, Mapping)):
        return codes
    if not isinstance(items, Sequence):
        return codes
    for item in items:
        if not isinstance(item, Mapping):
            continue
        condition = item.get("condition")
        if isinstance(condition, Mapping):
            code = condition.get("code")
        else:
            code = condition
        if isinstance(code, str) and code and code not in codes:
            codes.append(code)
    return codes


def normalize_effect_items(raw_items: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_items, list):
        return []
    items: list[dict[str, Any]] = []
    for raw in raw_items:
        item = normalize_effect_item(raw)
        if item is not None:
            items.append(item)
    return items


def normalize_rider(raw: Any) -> tuple[str, dict[str, Any]] | None:
    """一条旧 rider → ``(source, item)``。

    `source` 是**生产方声明的**种类，不是从条件名反推的——反推会把
    ``{"kind":"condition","condition":"prone"}`` 写成 ``"prone"``，而旧事件写的是
    ``"condition"``。事件的 ``source_rider`` 保留它，replay 才不变。
    """

    item = normalize_effect_item(raw)
    if item is None:
        return None
    source = str((raw or {}).get("kind") or "")
    if not source:
        source = "push" if "push" in item else "condition"
    return source, item


def normalize_rider_items(raw_items: Any) -> list[tuple[str, dict[str, Any]]]:
    if not isinstance(raw_items, list):
        return []
    pairs: list[tuple[str, dict[str, Any]]] = []
    for raw in raw_items:
        pair = normalize_rider(raw)
        if pair is not None:
            pairs.append(pair)
    return pairs


#: 武器精通里真正回答"造成什么"的三种 kind。其余五种（`miss_damage` /
#: `light_extra_as_action` / `granted_attack`）改的是结算面或授予资格，
#: 不产生目标状态，按 §2 判据不进 item。
MASTERY_PAYLOAD_KINDS = frozenset({"apply_condition", "save_condition", "push"})


def normalize_mastery_row(raw: Any) -> tuple[str, dict[str, Any]] | None:
    """一条武器精通效果 → ``(source, item)``。不是载荷的 kind 返回 None。

    精通没有 rider 种类：``source`` 是空串，``condition.applied`` 因此不带
    ``source_rider``（与迁移前一致）。``on`` / ``requires_damage`` /
    ``once_per_turn`` 回答的是"这次命中的哪一面触发"，不是"目标身上落什么"，
    它们留在注册表里、由命中流程判断；只有载荷进 item。

    声明里没写 ``kind`` 的条目按"施加条件"读——命中侧早就在没有 kind 时这么
    默认了，数据里也确有这种条目（`sap` / `vex` / `slow` 的 entry 只带条件）。
    """

    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or ("apply_condition" if raw.get("condition") else ""))
    if kind not in MASTERY_PAYLOAD_KINDS:
        return None
    item: dict[str, Any] = {}
    gate: dict[str, Any] = {}
    if kind == "push":
        feet = int(raw.get("feet") or 0)
        if feet <= 0:
            return None
        item["push"] = {"feet": feet}
    else:
        code = str(raw.get("condition") or "")
        if not code:
            return None
        item["condition"] = {"code": code}
        # 倒下类没有写 duration 时是"直到站起来"；其余没写就是没有期限可言。
        duration = str(raw.get("duration") or ("until_stand" if kind == "save_condition" else ""))
        if duration:
            item["lifetime"] = {"duration": duration}
        if kind == "save_condition":
            dc = int(raw.get("dc") or 0)
            if dc <= 0:
                # DC 由命中方算好写进来；缺失说明声明有误，fail closed：
                # 不掷骰、也不施加条件，避免"必然失败"的豁免。
                return None
            gate["save"] = {"ability": str(raw.get("ability") or "con"), "dc": dc}
    size_at_most = str(raw.get("size_at_most") or "")
    if size_at_most:
        gate["size_at_most"] = size_at_most
    if gate:
        item["gate"] = gate
    return "", item


def normalize_outcome_row(row: dict[str, Any]) -> list[dict[str, Any]]:
    """一条 `save_action` 结果行 → 效果项列表。

    旧行是 ``{"damage": [{"dice","type"}, ...]}``（一到两段、各自独立抗性），
    新行直接是效果项。两种都收：旧数据零迁移是承诺。
    """

    damage = row.get("damage")
    if isinstance(damage, list):
        items: list[dict[str, Any]] = []
        for part in damage:
            if not isinstance(part, dict) or not part.get("dice"):
                continue
            payload: dict[str, Any] = {
                "dice": str(part["dice"]),
                "type": str(part.get("type") or ""),
            }
            if part.get("half") or row.get("half_on_success"):
                payload["half_on_success"] = True
            items.append({"damage": payload})
        return items
    item = normalize_effect_item(row)
    return [item] if item is not None else []


# ---------------------------------------------------------------------------
# 归一：spell_effects → (casting, items)
# ---------------------------------------------------------------------------

#: 施放程序：回答"什么时候能用、对谁、升环变什么"。它们不是效应，但也不是被丢弃
#: 的东西——它们按分区各有闭集，与效应项一起构成同一条法术的完整描述。
#: **按分区而不是一个大集合**：一个大集合就是垃圾桶，"剩下什么就进 casting"
#: 正是 #905 丢键的机制。
SPELL_CASTING_SECTIONS: dict[str, frozenset[str]] = {
    # S0-SP10：`cast_dash` 是"施放当刻顺带做一次 Dash"，属于施放程序而不是
    # 效应：它不落在任何目标身上，也不占效应项（Expeditious Retreat 的第一句）。
    "procedure": frozenset({"mode", "trigger", "cast_dash"}),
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


def normalize_spell_effect(effect: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """一条 `spell_effects` → ``(casting_shape, items)``。全键分派，未知键拒绝。

    ``casting_shape`` 是按 `SPELL_CASTING_SECTIONS` 分区的字典，不是"剩下什么"。
    这条函数只做分派，不做换算：`duration_rounds` 原样进 ``lifetime.rounds``，
    由 `_duration_for` 在施放时换成 duration 词。
    """

    unknown = sorted(set(effect) - SPELL_EFFECT_KEYS)
    if unknown:
        raise CombatIntentError(f"spell effect has unknown field(s): {unknown[0]}")

    mode = str(effect.get("mode") or "")

    casting: dict[str, dict[str, Any]] = {}
    for section, fields in SPELL_CASTING_SECTIONS.items():
        picked = {key: value for key, value in effect.items() if key in fields}
        if picked:
            casting[section] = picked

    gate: dict[str, Any] = {}
    if effect.get("save"):
        gate["save"] = {"ability": str(effect["save"])}
    if effect.get("target_creature_types"):
        gate["creature_types"] = list(effect["target_creature_types"])

    lifetime: dict[str, Any] = {}
    if effect.get("condition_duration"):
        lifetime["duration"] = str(effect["condition_duration"])
    if effect.get("duration_rounds"):
        lifetime["rounds"] = int(effect["duration_rounds"])
    if effect.get("ends_on"):
        lifetime["ends_on"] = effect["ends_on"]
    if effect.get("ends_on_damage"):
        # 只有真值才落进 lifetime：`False` 与缺省同义（"伤害不结束它"），
        # 写一个 `"ends_on_damage": false` 进实例只会让每个读者多问一次。
        lifetime["ends_on_damage"] = effect["ends_on_damage"]

    upkeep: dict[str, Any] = {}
    if effect.get("save_repeat"):
        upkeep["repeat_save"] = effect["save_repeat"]
    if effect.get("save_repeat_at"):
        upkeep["repeat_save_at"] = str(effect["save_repeat_at"])
    if effect.get("concentration"):
        upkeep["concentration"] = True
    if effect.get("repeat"):
        # 形状原样保留（`{cost: ...}`）：消费方是 capability 的第二个来源，
        # 归一这一步不该替它决定价格合法不合法。
        upkeep["repeat"] = dict(effect["repeat"])

    items: list[dict[str, Any]] = []

    def _stamp(item: dict[str, Any], *, duration: str | None = None) -> dict[str, Any]:
        if gate:
            item["gate"] = dict(gate)
        life = dict(lifetime)
        if duration:
            life["duration"] = duration
        if life:
            item["lifetime"] = life
        if upkeep:
            item["upkeep"] = dict(upkeep)
        if effect.get("target_scope"):
            item["scope"] = str(effect["target_scope"])
        return item

    if effect.get("damage"):
        damage: dict[str, Any] = {"dice": str(effect["damage"])}
        if effect.get("damage_type_choice"):
            # 类型由施放时选。写一个空 `type` 会让下游把"火焰或寒冷"当成
            # "无类型"——那是把选择权丢在归一这一步。
            damage["type_choice"] = list(effect["damage_type_choice"])
        elif effect.get("damage_type"):
            damage["type"] = str(effect["damage_type"])
        if effect.get("half_on_success"):
            damage["half_on_success"] = True
        items.append(_stamp({"damage": damage}))
    if effect.get("healing"):
        raw_healing = str(effect["healing"])
        heal: dict[str, Any] = (
            {"full": True} if raw_healing == FULL_HEALING
            else {"dice": raw_healing}
        )
        if effect.get("add_spell_ability"):
            heal["add_ability"] = True
        if effect.get("prone_reaction_stand"):
            heal["prone_reaction_stand"] = True
        items.append(_stamp({"heal": heal}))
    if effect.get("temp_hp"):
        items.append(_stamp({"temp_hp": {"dice": str(effect["temp_hp"])}}))
    raw_removes = effect.get("removes_conditions")
    if raw_removes is not None:
        # 字符串会被 `list(...)` 拆成单个字符：在归一这一步就拒绝，而不是
        # 静默生成一串永远匹配不到的条件码。
        if (
            not isinstance(raw_removes, list)
            or not raw_removes
            or any(not isinstance(code, str) or not code for code in raw_removes)
            or len(set(raw_removes)) != len(raw_removes)
        ):
            raise CombatIntentError(
                "spell removes_conditions must be a non-empty list of unique codes"
            )
        if effect.get("prone_reaction_stand"):
            if "prone" not in raw_removes:
                raise CombatIntentError(
                    "spell prone_reaction_stand requires prone removal"
                )
            # 倒地由 heal 项的 `prone_reaction_stand` 骑手按是否愿意花反应
            # 条件解除；不能同时作为无条件 remove_condition 落下去。
            raw_removes = [code for code in raw_removes if code != "prone"]
        if raw_removes:
            # 撤销排在施加之前：同一次施放里"解除旧的、挂上新的"就是读它的顺序。
            items.append(_stamp({"remove_condition": list(raw_removes)}))
    declared_condition = effect.get("condition")
    if isinstance(declared_condition, dict):
        # 二选一的法术（Blindness/Deafness）用 {choices, picked} 表达；归一在
        # 这里取声明值，让下游只看见一个码。
        choices = [str(code) for code in declared_condition.get("choices") or []]
        picks = int(declared_condition.get("picked", 0) or 0)
        declared_condition = choices[picks] if 0 <= picks < len(choices) else ""
    if declared_condition:
        items.append(_stamp({"condition": {"code": str(declared_condition)}}))
    # `condition_on_success` 是成功豁免分支，由施放层在成功后单独渲染；归一不
    # 生成 item，否则失败分支会把它一起落下去。
    if mode == "stabilize":
        # `spare_the_dying` 的全部内容就是"目标获得 stable"；数据里没有 condition
        # 键，所以早先这条法术在 v2 里一个效应都没有。
        items.append(_stamp({"condition": {"code": "stable"}}, duration="until_healed"))
    if effect.get("push"):
        items.append(_stamp({"push": {"feet": int(effect["push"])}}))
    if effect.get("armor_class_bonus"):
        items.append(_stamp({"modifier": {"armor_class": int(effect["armor_class_bonus"])}}))
    if effect.get("resist_choice"):
        # 抗性从列表里**选一个**，不是全给。写成 `resistance: [...五个]` 会把
        # "选择"升级成"全部"，是比丢键更糟的失真。
        items.append(_stamp({"modifier": {"resistance_choice": list(effect["resist_choice"])}}))
    if effect.get("extra_damage"):
        extra: dict[str, Any] = {
            "dice": str(effect["extra_damage"]),
            "type": str(effect.get("damage_type") or ""),
        }
        if effect.get("extra_damage_creature_types"):
            extra["vs_creature_types"] = list(effect["extra_damage_creature_types"])
        items.append(_stamp({"extra_damage": extra}))
    if effect.get("marks_target"):
        mark: dict[str, Any] = {}
        if effect.get("mark_damage"):
            mark["damage"] = str(effect["mark_damage"])
        if effect.get("mark_damage_type"):
            mark["type"] = str(effect["mark_damage_type"])
        if effect.get("mark_duration_hours"):
            mark["duration_hours"] = int(effect["mark_duration_hours"])
        if effect.get("mark_retarget_range"):
            mark["retarget_ft"] = int(effect["mark_retarget_range"])
        if effect.get("mark_find_skills"):
            mark["grants_skills"] = list(effect["mark_find_skills"])
        items.append(_stamp({"mark": mark or {"kind": "marked"}}))
    if mode == "area":
        # 区域法术的效应写在 `settlements` 里（谁、什么时候、挨什么），归一不
        # 拆开它：拆成条件/伤害项会让"同一次豁免一起决定这几件事"这条语义
        # 散进几个 item，而结算引擎读的仍是目录原文。这里收进一个 `area`
        # 载荷，只为让这条法术在 v2 里"有效应"且子键受闭集约束。
        area: dict[str, Any] = {
            key: effect[key] for key in AREA_ORDER if key in effect
        }
        if area:
            items.append(_stamp({"area": area}))
    if mode == "obscuring_zone":
        # `level` 在本表里只表示遮蔽等级（`fog_cloud` / `darkness` 各一次），
        # 与法术环级无关。半径与"是否魔法"同属这个区域事实，一并收进来。
        zone: dict[str, Any] = {}
        if effect.get("level"):
            zone["obscurement"] = str(effect["level"])
        if effect.get("radius_ft"):
            zone["radius_ft"] = int(effect["radius_ft"])
        if "magical" in effect:
            zone["magical"] = bool(effect["magical"])
        if "darkness" in effect:
            zone["darkness"] = bool(effect["darkness"])
        items.append(_stamp({"zone": zone}))
    if mode == "dispel":
        # 环阶上限由施放时的 slot 决定，目录里没有这个数——无线索就是无线索，
        # 不编一个默认值。
        items.append(_stamp({"dispel": {}}))
    if mode == "revive":
        items.append(_stamp({"revive": {}}))
    if mode == "teleport" and effect.get("range"):
        # `misty_step` 只有 `{mode, range, target_count, target_scope}`：位移距离
        # 就是射程。不为它造 item 的话，这条法术在 v2 里根本没有效应。
        items.append(_stamp({"teleport": {"feet": int(effect["range"])}}))
    if "form_creature_type" in effect:  # 载荷键即分派键：只有 form 形状收它且 required 必在；不比较 mode 名（棘轮），也不 import spell_shapes（与 AREA_ORDER 成环）
        items.append(_stamp({"form": {"creature_type": str(effect.get("form_creature_type") or ""), "ends_on_temp_hp": bool(effect.get("form_ends_on_temp_hp"))}}))
    if "summon_kind" in effect:  # S0-SUMMON S1：同一个按载荷键分派的规矩
        items.append(_stamp({"summon": {"kind": str(effect.get("summon_kind") or "")}}))
    return casting, items


# ---------------------------------------------------------------------------
# 渲染：item → 既有线上事件
# ---------------------------------------------------------------------------


def _ordered(
    applied: dict[str, Any], order: tuple[str, ...], label: str,
) -> dict[str, Any]:
    """按发射点声明的键序重排；``order`` 之外的键一律报错。

    只查"多"不查"少"：可选键（`ends_on` / `escape_dc` / 动态的 meta 键）
    本来就可能不出现，缺失不是错误；但多出一个没登记的键，说明有人拼错了
    键名或忘了声明，那会让这条事件在别的消费者那里静默少一个字段。
    """

    if not order:
        return applied
    unlisted = [key for key in applied if key not in order]
    if unlisted:
        raise CombatIntentError(
            f"{label} condition.applied has unregistered key: {unlisted[0]}"
        )
    return {key: applied[key] for key in order if key in applied}


def render_effect(
    item: dict[str, Any],
    *,
    target_id: str,
    source_actor_id: str,
    source: EffectSource | None = None,
    direction: int = 1,
    expires_after: int | None = None,
    present_conditions: Container[str] = (),
    concentrating: bool = False,
) -> list[dict[str, Any]]:
    """把一个效果项渲染成事件列表。

    ``direction`` 是推挤方向（+1 远离攻击者 / -1 靠近），由调用方按位置算；
    ``expires_after`` 是同回合的双倍撑时长补偿，也由调用方按回合经济算——
    这两件事都需要战场状态，不属于纯形状。

    ``source`` 是**这次落地以谁的名义、按什么顺序**：施放快照、特性 id、
    rider 种类都装在同一个 ``EffectSource`` 里，键序由它的 ``order`` 声明。
    空字段不落键，所以事件内容仍由来源决定；载荷本身在设计上不知道自己是
    法术、特性还是怪物动作。

    ``present_conditions`` 用于 ``remove_condition``：只撤销目标身上真的有的
    条件。不存在的条件也发一条 ``condition.removed``，会让日志里出现一次
    没有发生过的移除。

    ``concentrating`` 是目标此刻是否真的在维持专注，与 ``present_conditions``
    同一个角色：``end_concentration`` 只有在为真时才发事件。给一个没专注的人
    写一条 ``dnd2024.concentration.ended`` 会让日志出现一次没有发生的失去，
    也会让 reducer 清一份它本来就不持有的状态。没有在维持专注的调用方不传，
    默认便是不发。
    """

    src = source or EffectSource()
    events: list[dict[str, Any]] = []
    if item.get("end_concentration") is not None and concentrating:
        events.append({
            "type": "dnd2024.concentration.ended", "actor_id": target_id,
            "reason": "spell_effect",
        })
    removed = item.get("remove_condition")
    if isinstance(removed, list):
        # 先撤销、后施加：`protection_from_poison` 同一刻解除 poisoned 并挂上
        # poison_resistant，先后顺序是它读起来的样子。
        for code in removed:
            if str(code) in present_conditions:
                events.append({
                    "type": "condition.removed", "target_id": target_id,
                    "condition": str(code),
                })
    push = item.get("push")
    if isinstance(push, dict):
        events.append({
            "type": "dnd2024.position.changed", "actor_id": target_id,
            # 双写：`feet` + `away_from` 是几何输入（reducer 优先读它们），
            # `distance` 是有符号的旧字段，供迁移前的重放与旧消费者读。
            "feet": int(push["feet"]),
            **({"away_from": source_actor_id} if source_actor_id else {}),
            "distance": direction * int(push["feet"]),
            "forced": True,
            "source_rider": "push",
        })
    condition = item.get("condition")
    if isinstance(condition, dict) and condition.get("code"):
        events.append(_condition_applied(
            item, condition, src,
            target_id=target_id, source_actor_id=source_actor_id,
            expires_after=expires_after,
        ))
    return events


def condition_item(code: Any, duration: Any) -> dict[str, Any]:
    """声明行里的"条件码 + 时长" → 一个效果项。

    时长由声明给，不从条件名反推——反推会让同一份声明在两个条件上写出不同
    的期限，而那正是这次重构要消掉的分叉。没有时长就不写 `lifetime`，
    渲染器会补 `"combat"`（本场战斗内有效的生命周期标记）。
    """

    item: dict[str, Any] = {"condition": {"code": str(code)}}
    lasted = str(duration or "")
    if lasted:
        item["lifetime"] = {"duration": lasted}
    return item


def render_effect_items(
    items: Sequence[dict[str, Any]],
    feature_id: str = "",
    *,
    target_id: str,
    source_actor_id: str,
    order: tuple[str, ...] = (),
    rounds_key: str = "turns_remaining",
    extra: tuple[tuple[str, Any], ...] = (),
    save_dc: int | None = None,
    present_conditions: Container[str] = (),
) -> list[dict[str, Any]]:
    """一组效果项 → 事件，共用一个来源。

    handler 只回答"以谁的名义、按哪份顺序"，不再逐项拼事件；空列表返回空，
    由调用方决定"没有声明算不算错误"（有的能力必须有，有的可以不落状态）。
    """

    source = EffectSource(
        feature_id=feature_id, order=order, rounds_key=rounds_key,
        extra=extra, save_dc=save_dc,
    )
    events: list[dict[str, Any]] = []
    for item in items:
        events.extend(render_effect(
            item,
            target_id=target_id,
            source_actor_id=source_actor_id,
            source=source,
            present_conditions=present_conditions,
        ))
    return events


def _condition_applied(
    item: dict[str, Any],
    condition: dict[str, Any],
    source: EffectSource,
    *,
    target_id: str,
    source_actor_id: str,
    expires_after: int | None,
) -> dict[str, Any]:
    """``condition.applied``：先拼全部键值，再按来源声明的顺序重排。

    拼装顺序在这里不重要——重要的是 ``source.order``。同一个渲染器服务
    五种历史顺序（rider、施放、三个特性发射点），靠的是"顺序由发射点声明"
    而不是"把顺序抹成一种"。
    """

    lifetime = _sub_object(item, "lifetime")
    upkeep = _sub_object(item, "upkeep")
    code = str(condition["code"])
    if not source.order:
        # 空的 order 以前是"不重排、不校验"：事件跟着 dict 拼装顺序走，且表外
        # 的键不会被拒。这比报错更贵——拼错一个键名会静默丢掉一个消费者要读
        # 的字段，而 `assert events == [{...}]` 抓不到顺序。
        # 现在把它变成发射点的准入条件：任何 `condition.applied` 都必须由
        # `EffectSource(order=ORDER_*)` 声明自己属于哪种历史形状。
        raise CombatIntentError(
            "condition.applied needs a declared ORDER_* at its emission site: "
            f"condition={code!r} target={target_id!r}"
        )
    if not source.is_cast:
        applied: dict[str, Any] = {
            "type": "condition.applied", "target_id": target_id,
            "condition": code,
        }
        # GM 裁定没有 actor：它的来源写成 `source: "gm"`。其余路径一律有
        # `source_actor_id`，空串意味着"真的没有"，不是"忘了填"。
        if source_actor_id:
            applied["source_actor_id"] = source_actor_id
        # 缺失时写 `"combat"`：它不是某条规则的期限，而是引擎的"本场战斗内
        # 有效"标记——`reducer` 在 `combat.ended` 时靠它清掉姿态与会随战斗
        # 结束的状态。没有这个键，一条没写期限的 rider（怪物咬一口的 prone）
        # 会跟着角色卡走进下一场战斗。
        #
        # 但它**不能替代规则期限**：Prone 的结束是"站起来"（`until_stand`），
        # 消费型（"下一次豁免"）的结束是掷过那次骰子。这两处要显式写出来，
        # 兜底只是为了不让状态泄漏。
        # `open_ended` 的效应没有期限：写 `duration` 会让它看起来"到某个时点
        # 结束"，而它实际是在被消费的那一刻消失（掷过那次豁免）。
        if not lifetime.get("open_ended"):
            applied["duration"] = duration_of(item)
        if source.source_rider:
            applied["source_rider"] = source.source_rider
        if source.feature_id:
            applied["feature_id"] = source.feature_id
        if source.channel_effect:
            applied["channel_effect"] = source.channel_effect
        # "还能撑几轮"是 item 的事（`lifetime.rounds`）；落成哪个键由发射点
        # 声明——`turns_remaining` 与 `duration_rounds` 是两个历史键名。
        if lifetime.get("rounds") is not None:
            applied[source.rounds_key] = int(lifetime["rounds"])
        if source.save_dc is not None and upkeep.get("repeat_save"):
            # "每回合重掷"是这条效应自己的维护方式（进 item 的 upkeep）；
            # DC 是落地当刻的快照（来源给）。两半都齐了才写这个键。
            applied["save_repeat"] = {
                "ability": str(upkeep["repeat_save"]),
                "dc": int(source.save_dc),
            }
            if upkeep.get("repeat_save_at"):
                # S0-SP8：豁免在哪一边。只在**显式声明**时写，缺省仍是回合
                # 结束——既有法术的事件形状逐字不变（`blindness_deafness`
                # 不声明这个键，存档里也不会凭空多一行）。读取方按
                # "缺失即 holder_turn_end" 处理旧存档。
                applied["save_repeat"]["at"] = str(upkeep["repeat_save_at"])
            if upkeep.get("repeat_fail"):
                # 升级链随快照一起落地：重复豁免的消费者手上没有 spell，只有
                # 这条 meta，所以它必须自足。
                applied["repeat_fail"] = deepcopy(upkeep["repeat_fail"])
    else:
        applied = {
            "type": "condition.applied", "target_id": target_id,
            "condition": code,
            "duration": source.duration_text,
            "source_actor_id": source_actor_id,
            # 维护者优先取来源声明的（区域把专注写在区域上），否则看 item 的
            # `upkeep`：同一个键，两种填法，不新增第二个字段名。
            "concentration_owner": (
                source.concentration_owner
                or (source_actor_id if upkeep.get("concentration") else "")
            ),
            # 服务端来源快照：解除魔法只认这两个键，客户端不可声明。
            "source_spell_ref": source.ref,
            "source_spell_level": int(source.level),
        }
        if source.resist_types:
            applied["resist_damage_types"] = list(source.resist_types)
        if source.save_dc is not None and upkeep.get("repeat_save"):
            applied["save_repeat"] = {
                "ability": str(upkeep["repeat_save"]),
                "dc": int(source.save_dc),
            }
            if upkeep.get("repeat_save_at"):
                # 同上：只在显式声明时写，缺省即回合结束。
                applied["save_repeat"]["at"] = str(upkeep["repeat_save_at"])
            if upkeep.get("repeat_fail"):
                applied["repeat_fail"] = deepcopy(upkeep["repeat_fail"])
    # `ends_on` 与来源类型无关：法术写"save_success"，Hide 写
    # "attack_roll / damage_dealt / spell_cast"——都是"什么会让它结束"。
    if "ends_on" in lifetime:
        applied["ends_on"] = deepcopy(lifetime["ends_on"])
    if lifetime.get("ends_on_damage"):
        # "受到伤害就结束"是这条实例自己的到期条件（Turn Undead 也用它）：
        # reducer 在每次 HP 真下降时按这个标志清掉它，不结束专注。值原样落地
        # ——`True` 是任何伤害，`"caster_or_allies"` 只认施法者那一方打的。
        applied["ends_on_damage"] = lifetime["ends_on_damage"]
    for key, value in source.extra:
        applied[key] = deepcopy(value)
    if expires_after:
        applied["expires_after"] = int(expires_after)
    escape_dc = condition.get("escape_dc")
    if escape_dc == "spell":
        # 来源表达式：结算把法术豁免 DC 放进 `source.save_dc`；没有它的来源
        # 写这个值，宁可当场拒绝也不落一个"挣不脱的条件"。
        if source.save_dc is None:
            raise CombatIntentError(
                "condition escape_dc 'spell' needs a source save DC"
            )
        applied["escape_dc"] = int(source.save_dc)
    elif escape_dc:
        applied["escape_dc"] = int(escape_dc)
    if isinstance(condition.get("escape_checks"), list):
        applied["escape_checks"] = list(condition["escape_checks"])
    meta = condition.get("meta") or {}
    for key, value in meta.items():
        applied.setdefault(str(key), value)
    # meta 的键是动态的（`turn_choice_limit` 之类），无法预先登记进 order，
    # 但它们跟着条件的书写顺序走，接在末尾即可。
    return _ordered(applied, (*source.order, *map(str, meta)), "condition")
