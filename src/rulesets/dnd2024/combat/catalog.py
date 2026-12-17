"""Validated compact combat mechanics from the SRD bundle."""

from __future__ import annotations

import math
import re
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from src.rulesets.bundle import LoadedRulesetBundle

from ..items.activation import validate_item_declarations
from ..character.primitives import ABILITY_IDS
from .effect_items import (
    EFFECT_PAYLOADS,
    SPELL_EFFECT_KEYS,
    SPELL_RANGE_KINDS,
    validate_effect_item,
    valid_ends_on_damage,
)
from .primitives import ATTACK_KINDS, CombatIntentError
from .settlement_declarations import (
    NO_SAVE, RESERVED_TRIGGERS, SETTLEMENT_TRIGGERS, SUBJECTS, forms_a_zone,
)
from .spatial import WALL_SIDES
from .spell_condition_refs import first_undeclared_spell_condition
from .spell_shapes import SPELL_MODE_SHAPES, Resolution, Window, ZoneKind, shape_of
from .validation_conversion import CONVERTIBLE_ACTIONS


DICE_RE = re.compile(r"^[1-9]\d*d(?:4|6|8|10|12|20)(?:\+[1-9]\d*)?$")

#: 条件能施加劣势的三类检定。与 `check_modifiers.surface` 不同——那个
#: 只有 `skill_check` 有消费者，这里三类各有结算入口（`_ability_check_events`
#: / `_skill_check_events` / `_saving_throw_check`）。
CHECK_SURFACES = frozenset({"ability_check", "skill_check", "saving_throw"})

#: 类状态效应的到期 tick 触发点。只开"持有者自己的回合结束"：Acid Arrow 的
#: "at the end of its next turn" 就是这个时刻。施法者回合开始（Phantasmal
#: Force）是另一条线（GAP-56），需要目标集合，本表暂不接纳。
#: `bonus_action` / `magic_action` 不在这里：那是"授予一个动作"，属 capability，
#: 不是自动 tick。
#: 到期 tick 与重复豁免共用的两个时点。S0-SP8 加 `holder_turn_start`：
#: 灼热斩是"目标**回合开始**受伤，然后**再**做体质豁免"，与酸液的
#: "下回合结束 2d4"不是同一个时刻，也不该共用一个隐式默认。
TICK_TRIGGERS = frozenset({"holder_turn_end", "holder_turn_start"})
# 固定伤害（例如徒手打击的 1 点基础伤害）：没有骰子，因此重击不翻倍。
FLAT_DAMAGE_RE = re.compile(r"^[1-9]\d{0,3}$")
_DICE_PARTS_RE = re.compile(r"^([1-9]\d*)d(4|6|8|10|12|20)(?:\+([1-9]\d*))?$")


def _dice_average(formula: str) -> float:
    """Expected value of one dice formula, used only for data-shape checks."""

    match = _DICE_PARTS_RE.fullmatch(formula)
    if match is None:
        return 0.0
    count, sides, bonus = match.groups()
    return int(count) * (int(sides) + 1) / 2 + int(bonus or 0)


# SRD 5.2.1 p91：Two-Handed 的"骑乘例外"只出现在骑枪上。合法值做成闭集，
# 否则 ``two_handed_exception`` 会退化成"随便写的豁免开关"。
TWO_HANDED_HAND_EXCEPTIONS = frozenset({"mounted"})


def _validate_weapon_hand_properties(weapon_id: str, weapon: dict[str, Any]) -> None:
    """Validate the weapon's base hand properties.

    ``two_handed`` / ``loading`` are closed-list SRD properties: a weapon either
    has the property or it does not, so there is no third "unknown" state. The
    bundle must therefore declare both keys explicitly — a forgotten
    declaration is a load error rather than a silently weaker weapon. External
    content is a different problem (it is not loaded through this catalog).
    """

    for prop in ("two_handed", "loading"):
        if prop not in weapon:
            raise CombatCatalogError(
                f"combat weapon {weapon_id} must declare {prop!r} explicitly"
            )
        if not isinstance(weapon[prop], bool):
            raise CombatCatalogError(
                f"combat weapon {prop} must be a boolean: {weapon_id}"
            )
    if weapon["two_handed"] and "damage_two_handed" in weapon:
        # 两用是"可单手可双手"，与"必须双手"互斥。
        raise CombatCatalogError(
            f"a two-handed weapon cannot also declare versatile damage: {weapon_id}"
        )
    if weapon["two_handed"] and bool(weapon.get("light")):
        raise CombatCatalogError(f"a two-handed weapon cannot be light: {weapon_id}")
    if weapon["loading"] and not bool(weapon.get("ranged")):
        # Loading 描述的是"装填-射击"的节流，近战武器没有这个语义。
        raise CombatCatalogError(f"only a ranged weapon can be loading: {weapon_id}")
    exception = weapon.get("two_handed_exception")
    if exception is not None:
        if not weapon["two_handed"]:
            raise CombatCatalogError(
                f"two_handed_exception requires a two-handed weapon: {weapon_id}"
            )
        if exception not in TWO_HANDED_HAND_EXCEPTIONS:
            raise CombatCatalogError(
                f"combat weapon hand exception is invalid: {weapon_id}"
            )


SPELL_MODES = frozenset({
    "spell_attack", "saving_throw", "healing", "automatic_damage", "buff", "debuff", "triggered_damage",
    "stabilize", "reaction_defense", "temp_hp", "teleport", "dispel", "revive",
    # 区域遮蔽：法术自己不定目标伤害，只在场上落一个区域事实。
    "obscuring_zone",
    # 区域生效：落一个区域事实，并在回合边界对区域内的人结算（S0-GEO1 步 2）。
    "area",
})
DAMAGE_TYPES = frozenset({
    "bludgeoning", "slashing", "piercing", "acid", "cold", "fire", "lightning",
    "thunder", "poison", "psychic", "force", "necrotic", "radiant",
})
SAVE_ABILITIES = frozenset({"str", "dex", "con", "int", "wis", "cha"})
#: 生物类型的全集（规则词汇，不是某条法术的适用对象）。怪物目录实测的取值正好
#: 是这 14 种；`extra_damage_creature_types` 用它做闭集校验。把它写在这里而不是
#: 写在某个法术的校验分支里：`{"fiend","undead"}` 那种写法是"某条法术打谁"，
#: 属于数据，不属于引擎。
CREATURE_TYPES = frozenset({
    "aberration", "beast", "celestial", "construct", "dragon", "elemental",
    "fey", "fiend", "giant", "humanoid", "monstrosity", "ooze", "plant", "undead",
})
# check_bonus_dice 使用规则语言的语义检定类别，而不是事件 kind 值。
CHECK_BONUS_KINDS = frozenset({"attack", "saving_throw", "ability_check"})
CHECK_BONUS_DIE_SIDES = frozenset({4, 6, 8, 10, 12, 20})


class CombatCatalogError(ValueError):
    """Raised when compact combat data cannot be used authoritatively."""


def _check_mode_shape(effect: dict[str, Any], spell_id: str) -> None:
    """这条 ``spell_effects`` 的键集合，与它声明的 mode 的形状是否一致。

    两个方向都查，因为它们失败的样子不同：多一个键，是作者把另一族法术的
    写法抄了过来，结算时会静默忽略；少一个键，是这条法术什么也不做，但装着
    一副合法样子。前者是 #905 的反面（键在、没人读），后者是"声明了没生效"。
    """

    mode = str(effect["mode"])
    shape = SPELL_MODE_SHAPES[mode]
    unsupported = sorted(set(effect) - shape.keys)
    if unsupported:
        raise CombatCatalogError(
            f"combat spell {unsupported[0]} is not part of the {mode} shape: {spell_id}"
        )
    absent = sorted(shape.required - set(effect))
    if absent:
        raise CombatCatalogError(f"combat spell {mode} needs {absent[0]}: {spell_id}")


@dataclass(frozen=True, slots=True)
class Dnd2024CombatCatalog:
    source_ref: str
    weapons: dict[str, dict[str, Any]]
    spell_effects: dict[str, dict[str, Any]]
    # 徒手打击是每个 player-like actor 的天然攻击能力，不是捆绑物品；
    # 因此它有自己的 compact 档案，而不是混进 weapons（weapons 全部必须是 item）。
    unarmed_strike: dict[str, Any] | None = None
    # condition -> 攻击掷骰模式注册表：condition 自己声明它挂在攻击者还是
    # 受击者身上、贡献优势还是劣势、被哪些感官 condition 抵消、何时消耗。
    conditions: dict[str, dict[str, Any]] = field(default_factory=dict)
    # 来源绑定效应与规则书状态分表存放，但解释器只需要一张合并注册表；
    # 这里两者都留着：``conditions`` 是合并视图（运行时读），``effects``
    # 是效应自己的目录（反查来源用）。
    effects: dict[str, dict[str, Any]] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)

    def gm_appliable_conditions(self) -> dict[str, dict[str, Any]]:
        """The states a GM may hand out, i.e. the rulebook conditions.

        ``conditions`` remains the merged runtime registry so every existing
        reader (``condition_flags`` 等) keeps working; the split between state
        and source-bound effect is data-level (``kind``).  Effects are produced
        by a spell / feature / item and are never handed out by hand.
        """

        return {
            condition_id: deepcopy(entry)
            for condition_id, entry in self.conditions.items()
            if str(entry.get("kind") or "") == "condition"
        }

    def condition_definition(self, condition_id: str) -> dict[str, Any] | None:
        """A rulebook state's three facts: name, rules summary, mechanical flags.

        名称与摘要是 locale 文本（``labels`` 通道），机械 flag 留在 canonical
        条目里。GM 选择器、战斗面板与将来的规则查询都从这里读，不各自拼。
        """

        entry = self.conditions.get(condition_id)
        if entry is None or str(entry.get("kind") or "") != "condition":
            return None
        return {
            "id": condition_id,
            "name": self.labels.get(f"condition.{condition_id}") or condition_id,
            "summary": self.labels.get(f"condition.{condition_id}.summary") or "",
            "effects": {
                key: deepcopy(value) for key, value in entry.items() if key != "kind"
            },
        }

    def effects_for_source(self, source_ref: str) -> list[str]:
        """Effects produced by one source, e.g. ``feature:brutal_strike``.

        来源侧不写反向指针：两份表各存一次同一个关系，只会在改名时漂移。
        反查由效应目录派生，永远和 ``source_ref`` 一致。
        """

        return sorted(
            effect_id
            for effect_id, entry in self.effects.items()
            if str(entry.get("source_ref") or "") == source_ref
        )

    def condition_catalog(self) -> list[dict[str, Any]]:
        """Every state a GM may hand out, in stable id order."""

        condition_ids = sorted(
            condition_id
            for condition_id, entry in self.conditions.items()
            if str(entry.get("kind") or "") == "condition"
        )
        rows = (self.condition_definition(condition_id) for condition_id in condition_ids)
        return [row for row in rows if row is not None]

    @classmethod
    def from_bundle(
        cls, bundle: LoadedRulesetBundle, *, validate_items: bool = True,
    ) -> Dnd2024CombatCatalog:
        raw = bundle.get("combat_catalog", "srd_combat_core")
        if raw is None:
            raise CombatCatalogError("D&D 2024 combat catalog is missing")
        weapons = raw.get("weapons")
        effects = raw.get("spell_effects")
        if not isinstance(weapons, dict) or not isinstance(effects, dict):
            raise CombatCatalogError("combat weapons and spell effects must be objects")
        items = {
            str(item["id"]): item for item in bundle.list("item") if isinstance(item, dict)
        }
        if validate_items:
            try:
                validate_item_declarations(bundle)
            except ValueError as exc:
                raise CombatCatalogError(str(exc)) from None
        for weapon_id, weapon in weapons.items():
            if weapon_id not in items or not isinstance(weapon, dict):
                raise CombatCatalogError(f"combat weapon is not a bundled item: {weapon_id}")
            damage = str(weapon.get("damage") or "")
            if not (DICE_RE.fullmatch(damage) or FLAT_DAMAGE_RE.fullmatch(damage)):
                # SRD 的吹箭筒只造成固定 1 点伤害；固定伤害与徒手打击同源，
                # 走同一套"没有骰子、重击不翻倍"的结算，不是特例分支。
                raise CombatCatalogError(f"combat weapon damage is invalid: {weapon_id}")
            if not 5 <= int(weapon.get("range", 0) or 0) <= 600:
                raise CombatCatalogError(f"combat weapon range is invalid: {weapon_id}")
            _validate_weapon_hand_properties(weapon_id, weapon)
            if "damage_two_handed" in weapon:
                two_handed = weapon["damage_two_handed"]
                if not isinstance(two_handed, str) or not DICE_RE.fullmatch(two_handed):
                    raise CombatCatalogError(
                        f"combat weapon two-handed damage is invalid: {weapon_id}"
                    )
                # 两用是"换取更大骰子"的声明：固定伤害或远程武器携带该字段，
                # 以及双手骰并不优于单手骰，都是数据错误而不是可选写法。
                if DICE_RE.fullmatch(damage) is None or bool(weapon.get("ranged")):
                    raise CombatCatalogError(
                        f"weapon cannot declare two-handed damage: {weapon_id}"
                    )
                if _dice_average(two_handed) <= _dice_average(damage):
                    raise CombatCatalogError(
                        f"two-handed damage does not exceed one-handed: {weapon_id}"
                    )
            if "ammunition_item_ref" in weapon:
                ammo_ref = weapon["ammunition_item_ref"]
                if not isinstance(ammo_ref, str) or not ammo_ref.startswith("item:"):
                    raise CombatCatalogError(
                        f"combat weapon ammunition ref is invalid: {weapon_id}"
                    )
                if not bool(weapon.get("ranged")):
                    raise CombatCatalogError(
                        f"only ranged weapons consume ammunition: {weapon_id}"
                    )
                ammo = items.get(ammo_ref.removeprefix("item:"))
                if not isinstance(ammo, dict) or ammo.get("item_type") != "ammunition":
                    raise CombatCatalogError(
                        f"combat weapon ammunition is not a bundled ammunition item: {weapon_id}"
                    )
        spell_catalog = bundle.get("spell_catalog", "srd_spells") or {}
        spell_entries = [
            item for item in spell_catalog.get("spells", []) if isinstance(item, dict)
        ]
        spell_ids = {str(item.get("id") or "") for item in spell_entries}
        spell_levels = {
            str(item.get("id") or ""): int(item.get("level", 0) or 0)
            for item in spell_entries
        }
        # S0-HT1：Eldritch Smite 不再被法术化，`spell_effects` 只剩 339 条
        # 目录法术（与 `spell_catalog` 同一集合）。
        for spell_id, effect in effects.items():
            if spell_id not in spell_ids or not isinstance(effect, dict):
                raise CombatCatalogError(f"combat spell is not in the spell catalog: {spell_id}")
            if effect.get("mode") not in SPELL_MODES:
                raise CombatCatalogError(f"combat spell mode is invalid: {spell_id}")
            # 这个 mode 收哪些键、缺哪个键它就不成立——一张表，见
            # `spell_shapes.SPELL_MODE_SHAPES`。放在所有逐键校验之前：一条
            # 串味的声明（`healing` 带 `damage`）在这里就被拒，不会走到后面
            # 那些"看起来校验过了"的类型检查。
            _check_mode_shape(effect, spell_id)
            # S0-RG1：射程语义（range_kind）是闭集且必填；散文 `range_text`
            # 不再参与机制判定，缺键不能靠猜默认值补上。
            range_kind = effect.get("range_kind")
            if range_kind not in SPELL_RANGE_KINDS:
                raise CombatCatalogError(
                    f"combat spell range kind is invalid: {spell_id}"
                )
            # 后面每一条校验问的都是形状而不是 mode 名：分辨率、窗口、区域
            # 种类各是一格，写错在装载期就报，不会静默落到别的分支。
            shape = shape_of(effect)
            # 本批只支持缺省与 self；显式 null、空串或未来语义都在装载时
            # fail closed，避免未实现的声明在前端伪装成合法约束。
            if "target_scope" in effect and effect["target_scope"] != "self":
                raise CombatCatalogError(
                    f"combat spell target scope is invalid: {spell_id}"
                )
            # S0-SP10：施放当刻顺带一次 Dash。它只对"我自己"有意义，也只能有
            # 一个目标——否则一条 buff 会给同一次施放发出好几份移动，而原文
            # 从头到尾只有一个受益者（你自己）。
            if "cast_dash" in effect:
                if not isinstance(effect["cast_dash"], bool):
                    raise CombatCatalogError(
                        f"combat spell cast_dash must be a boolean: {spell_id}"
                    )
                if effect["cast_dash"] and (
                    effect.get("mode") != "buff"
                    or effect.get("target_scope") != "self"
                    or int(effect.get("target_count", 1) or 1) != 1
                ):
                    raise CombatCatalogError(
                        "combat spell cast_dash needs a single self buff: "
                        f"{spell_id}"
                    )
            for dice_field in ("damage", "healing", "upcast_damage", "upcast_healing", "extra_damage"):
                dice = effect.get(dice_field)
                if dice is not None and not DICE_RE.fullmatch(str(dice)):
                    raise CombatCatalogError(
                        f"combat spell {dice_field} is invalid: {spell_id}"
                    )
            # S0-SP2：`condition` 允许字符串或 {choices, picked} 对象。对象形态
            # 只服务"二选一"（Blindness/Deafness），所以只允许这两个键。
            condition = effect.get("condition")
            if isinstance(condition, dict):
                if set(condition) - {"choices", "picked"}:
                    raise CombatCatalogError(
                        f"combat spell condition object has unknown fields: {spell_id}"
                    )
                choices = condition.get("choices")
                # 与字符串形态一致：只校验形状，不校验候选项是否在当前
                # catalog 里登记过。字符串 `condition` 从来不做存在性校验，
                # 对象形态更严格会让"删掉 conditions 的最小 catalog"装不上。
                if (
                    not isinstance(choices, list) or not choices
                    or any(not isinstance(c, str) or not c for c in choices)
                ):
                    raise CombatCatalogError(
                        f"combat spell condition choices are invalid: {spell_id}"
                    )
                picked = condition.get("picked", 0)
                if isinstance(picked, bool) or not isinstance(picked, int) or not 0 <= picked < len(choices):
                    raise CombatCatalogError(
                        f"combat spell condition picked is out of range: {spell_id}"
                    )
            elif condition is not None and not isinstance(condition, str):
                raise CombatCatalogError(
                    f"combat spell condition is invalid: {spell_id}"
                )
            # S0-SP3：成功豁免后仍施加的条件。只接受对象——成功分支的时长
            # 几乎总与失败分支不同，裸字符串会逼出"时长从哪来"的猜测。
            success_condition = effect.get("condition_on_success")
            if success_condition is not None:
                if (
                    not isinstance(success_condition, dict)
                    or set(success_condition) != {"condition", "duration"}
                ):
                    raise CombatCatalogError(
                        f"combat spell condition_on_success must be "
                        f"{{condition, duration}}: {spell_id}"
                    )
                if not str(success_condition.get("condition") or ""):
                    raise CombatCatalogError(
                        f"combat spell condition_on_success names no condition: {spell_id}"
                    )
                if not str(success_condition.get("duration") or ""):
                    raise CombatCatalogError(
                        f"combat spell condition_on_success has no duration: {spell_id}"
                    )
            # S0-SP5：`ongoing` 已删。它曾是一段只有校验、没有消费方的声明
            # ——`src` 里零读取、内容里零使用，看起来像"持续伤害已支持"，
            # 实际什么也不做。持续效应现在归 `condition_effects` 的 `tick`。
            # `trigger` 与 `damage` 的存在性已由 `SPELL_MODE_SHAPES` 的
            # `required` 表达；这里只剩"必须是命中触发"这个值域。
            if shape.window is Window.ON_HIT and effect.get("trigger") != "melee_hit":
                raise CombatCatalogError(f"combat spell trigger is invalid: {spell_id}")
            # S0-SP5：攻击法术未命中时受初始伤害的一半（Acid Arrow 的
            # "On a miss … half as much of the initial damage only"）。
            # 只对攻击成立：豁免法术的"半"由 `half_on_success` 表达，两者
            # 不是同一件事，写错位置会变成"命中反而减半"。允许它出现的 mode
            # 由 `SPELL_MODE_SHAPES` 决定（攻击法术表内有这个键，其余没有），
            # 这里只剩类型。
            if "half_on_miss" in effect and not isinstance(effect["half_on_miss"], bool):
                raise CombatCatalogError(
                    f"combat spell half_on_miss must be a boolean: {spell_id}"
                )
            # 三项的存在性由 `required` 表达；这里只剩"必须是挨打触发"与
            # AC 加值的值域——两者都是值域，不是键的归属。
            if shape.window is Window.ON_BEING_HIT and (
                effect.get("trigger") != "hit_by_attack"
                or not 1 <= int(effect.get("armor_class_bonus", 0) or 0) <= 10
            ):
                raise CombatCatalogError(f"combat reaction spell is invalid: {spell_id}")
            if shape.zone is ZoneKind.SETTLED:
                cls._validate_area_effect(effect, spell_id)
            # S0-TERRAIN1：困难地形是区域落在地上的一份场地事实。除 `area`
            # 之外的模式在施放路径上不经过区域校验，这个键会被归一成效应项
            # 然后没人读——"声明了没人读"正是 #905 的形态，所以在这里拒绝，
            # 而不是等桌上发现"泥地法术不泥"。
            if "difficult_terrain" in effect:
                cls._validate_difficult_terrain(effect, spell_id)
            # S0-SP7：法术授予一个重复动作 / 一次按伤害派生的自愈。
            if "repeat" in effect:
                cls._validate_repeat(effect, spell_id)
            if "heal_self_fraction" in effect:
                cls._validate_heal_self_fraction(effect, spell_id)
            if "extra_damage_creature_types" in effect and (
                not isinstance(effect["extra_damage_creature_types"], list)
                or any(
                    not isinstance(kind, str) or kind not in CREATURE_TYPES
                    for kind in effect["extra_damage_creature_types"]
                )
            ):
                raise CombatCatalogError(f"combat spell creature types are invalid: {spell_id}")
            upcast_targets = effect.get("upcast_target_count")
            if upcast_targets is not None and (
                isinstance(upcast_targets, bool)
                or not isinstance(upcast_targets, int)
                or not 0 < upcast_targets <= 10
            ):
                raise CombatCatalogError(f"combat spell upcast target count is invalid: {spell_id}")
            # S0-SP-MB：戏法按角色等级多束（总目标数）与关闭戏法伤害骰缩放
            # 只对 0 环 `spell_attack` 成立（形状表已把键锁在该 mode 上）。
            # 阈值必须从 2 级起是规范十进制串、严格递增，值严格递增且大于
            # 基线 `target_count`，且不能与升环加目标并存——戏法没有槽位，
            # 两套缩放不能叠。
            if "target_count_by_level" in effect:
                tiers = effect["target_count_by_level"]
                base_targets = effect.get("target_count", 1)
                if (
                    spell_levels.get(spell_id, 0) != 0
                    or not isinstance(tiers, dict)
                    or not tiers
                    or upcast_targets is not None
                    or bool(effect.get("upcast_target_bonus"))
                    or isinstance(base_targets, bool)
                    or not isinstance(base_targets, int)
                    or base_targets < 1
                ):
                    raise CombatCatalogError(
                        f"combat spell target count by level is invalid: {spell_id}"
                    )
                parsed_tiers: list[tuple[int, int]] = []
                for threshold, count in tiers.items():
                    if (
                        not isinstance(threshold, str)
                        or not threshold.isdigit()
                        or threshold != str(int(threshold))
                        or not 2 <= int(threshold) <= 20
                        or isinstance(count, bool)
                        or not isinstance(count, int)
                        or not 1 <= count <= 10
                    ):
                        raise CombatCatalogError(
                            f"combat spell target count by level is invalid: {spell_id}"
                        )
                    parsed_tiers.append((int(threshold), count))
                parsed_tiers.sort()
                counts = [count for _threshold, count in parsed_tiers]
                if (
                    any(
                        counts[index] <= counts[index - 1]
                        for index in range(1, len(counts))
                    )
                    or counts[0] <= base_targets
                ):
                    raise CombatCatalogError(
                        f"combat spell target count by level is invalid: {spell_id}"
                    )
            if "cantrip_damage_scaling" in effect and (
                not isinstance(effect["cantrip_damage_scaling"], bool)
                or spell_levels.get(spell_id, 0) != 0
            ):
                raise CombatCatalogError(
                    f"combat spell cantrip damage scaling is invalid: {spell_id}"
                )
            # S0-SP9：法术帧只写**一个**标记（`mark_target_id` 取 `target_ids[0]`）。
            # 声明了 `marks_target` 却允许多个目标，"标记了谁"就成了一个没人回答
            # 的问题：帧会静默只记第一个。升环加目标同理——所以目标数必须是那个
            # 整数 1，且不许有加目标的键。放在 `upcast_target_count` 校验之后，
            # 这样这里读到的值已经是"要么没有、要么是合法整数"。
            if effect.get("marks_target"):
                declared = effect.get("target_count", 1)
                if (
                    isinstance(declared, bool) or not isinstance(declared, int)
                    or declared != 1 or upcast_targets is not None
                ):
                    raise CombatCatalogError(
                        f"combat spell marks exactly one target: {spell_id}"
                    )
            resist_choice = effect.get("resist_choice")
            if resist_choice is not None and (
                not isinstance(resist_choice, list)
                or not resist_choice
                or any(not isinstance(kind, str) or kind not in DAMAGE_TYPES for kind in resist_choice)
                or len(set(resist_choice)) != len(resist_choice)
            ):
                raise CombatCatalogError(f"combat spell resist choice is invalid: {spell_id}")
            removes_conditions = effect.get("removes_conditions")
            if removes_conditions is not None and (
                not isinstance(removes_conditions, list)
                or not removes_conditions
                or any(
                    not isinstance(code, str) or not re.fullmatch(r"[a-z0-9_]{1,64}", code)
                    for code in removes_conditions
                )
            ):
                raise CombatCatalogError(
                    f"combat spell removed conditions are invalid: {spell_id}"
                )
            ends_on = effect.get("ends_on")
            if ends_on is not None and (
                not isinstance(ends_on, list)
                or any(code not in {"attack_roll", "damage_dealt", "spell_cast"} for code in ends_on)
            ):
                raise CombatCatalogError(f"combat spell end triggers are invalid: {spell_id}")
            # "受到伤害就结束"的两种口径：`true`（任何伤害）与
            # `"caster_or_allies"`（只有施法者那一方打的）。别的字符串会让
            # `end_damage_conditions` 把一条没人认识的规则当成"任何伤害"或
            # "永不结束"，两种都是静默地改规则，所以装载期拒绝。
            if "ends_on_damage" in effect and not valid_ends_on_damage(
                effect["ends_on_damage"]
            ):
                raise CombatCatalogError(
                    f"combat spell ends_on_damage is invalid: {spell_id}"
                )
            if effect.get("condition") and not effect.get("condition_duration"):
                # 没有时长就没有结束路径：状态会永久挂着，带 tick 的还会
                # 每回合付款。这不是"默认值没填"，是语义上缺了一半。
                raise CombatCatalogError(
                    f"combat spell condition needs a duration: {spell_id}"
                )
            save_repeat = effect.get("save_repeat")
            if save_repeat is not None and save_repeat not in SAVE_ABILITIES:
                raise CombatCatalogError(f"combat spell repeat save is invalid: {spell_id}")
            # S0-SP8：重复豁免的时点。缺省是回合结束（既有法术全是这个），
            # 只有显式声明才改成回合开始（灼热斩"先受伤、再豁免"）。
            save_repeat_at = effect.get("save_repeat_at")
            if save_repeat_at is not None:
                if save_repeat is None:
                    # 时点属于豁免这条维护方式，没有豁免就没有时点可谈；
                    # 写了就是一条永远不生效的声明。
                    raise CombatCatalogError(
                        f"combat spell repeat save at needs a repeat save: {spell_id}"
                    )
                if str(save_repeat_at) not in TICK_TRIGGERS:
                    raise CombatCatalogError(
                        f"combat spell repeat save at is invalid: {spell_id}"
                    )
                if not effect.get("condition"):
                    # 重复豁免挂在条件实例上；没有条件，豁免无处记录
                    # "成功就结束"这件事。
                    raise CombatCatalogError(
                        f"combat spell repeat save at needs a condition: {spell_id}"
                    )
            target_creature_types = effect.get("target_creature_types")
            if target_creature_types is not None and (
                not isinstance(target_creature_types, list)
                or not target_creature_types
                or any(not isinstance(kind, str) or not kind for kind in target_creature_types)
            ):
                raise CombatCatalogError(
                    f"combat spell target creature types are invalid: {spell_id}"
                )
            if "repeat_targets" in effect and not isinstance(effect["repeat_targets"], bool):
                raise CombatCatalogError(
                    f"combat spell repeat targets flag is invalid: {spell_id}"
                )
            # 公式的类型：`temp_hp` 只出现在 `temp_hp` 这一族（表已经把这条
            # 键关在那一格里），所以判据是"声明了临时血公式"，不是 mode 名。
            if "temp_hp" in effect and not isinstance(effect.get("temp_hp"), str):
                # 公式本身由 spell_formula_node 在结算时 fail closed；这里只锁类型。
                raise CombatCatalogError(f"combat spell temp HP formula is invalid: {spell_id}")
            upcast_flat = effect.get("upcast_flat")
            if upcast_flat is not None and (
                isinstance(upcast_flat, bool)
                or not isinstance(upcast_flat, int)
                or not 0 < upcast_flat <= 50
            ):
                raise CombatCatalogError(
                    f"combat spell upcast flat bonus is invalid: {spell_id}"
                )
            if not 5 <= int(effect.get("range", 0) or 0) <= 600:
                raise CombatCatalogError(f"combat spell range is invalid: {spell_id}")
            if range_kind == "touch" and int(effect.get("range", 0) or 0) != 5:
                raise CombatCatalogError(
                    f"combat spell touch range must be 5 feet: {spell_id}"
                )
        states = cls._validated_conditions(raw.get("conditions"))
        # 顶层 ``effects`` 是 bundle 自己保留的字段（实体效果操作数组），
        # 所以状态效应目录用 ``condition_effects``，避免撞名。
        condition_effects = cls._validated_conditions(raw.get("condition_effects"))
        overlap = sorted(set(states) & set(condition_effects))
        if overlap:
            # 合并视图里后者会无声盖掉前者：一条规则书状态就这样变成不可手工施加
            # 的效应，而没有任何地方报错。
            raise CombatCatalogError(
                f"combat condition is declared in both sections: {overlap}"
            )
        # 解释器（condition_flags / attack_modes / resist）只按 flag 取值，
        # 所以运行时必须看到合并视图；分表的目的是"谁能被手工施加"。
        conditions = {**states, **condition_effects}
        cls._validate_tick_save_alignment(effects, conditions)
        cls._validate_suppression_targets(conditions)
        undeclared = first_undeclared_spell_condition(effects, conditions)
        if undeclared:
            raise CombatCatalogError(
                f"combat spell condition is not declared: {undeclared}"
            )
        labels = raw.get("labels") or {}
        if not isinstance(labels, dict):
            raise CombatCatalogError("combat catalog labels must be an object")
        return cls(
            source_ref=str(raw.get("source_ref") or ""),
            weapons=deepcopy(weapons),
            spell_effects=deepcopy(effects),
            unarmed_strike=deepcopy(cls._validated_unarmed_strike(raw.get("unarmed_strike"))),
            conditions=deepcopy(conditions),
            effects=deepcopy(condition_effects),
            labels={str(key): str(value) for key, value in labels.items()},
        )

    #: 区域效果允许的形状。锥与线要旋转求交，那个几何在 S0-GEO1 步 3 已经落地
    #: （`spatial._rotated_shape`），所以这里只是**代码支持什么**的清单，不再
    #: 代表"还没做"。尺寸按形状分别校验：线是长度 + 宽度，其余是边长/半径。
    AREA_SHAPES = frozenset({
        "sphere", "cube", "cylinder", "emanation", "cone", "line", "wall",
    })
    #: 结算的键。效果项用 `effect_items` 这个名字：bundle 把该子树交给
    #: 专属校验器（`manifest.delegated_subtrees`），因为 v2 的
    #: `condition.code` 里有 `code` 这个在禁止键名单上的字面键。换个名字
    #: 塞不进去——那不是绕过黑名单，而是绕过它存在的理由。
    AREA_SETTLEMENT_KEYS = frozenset({
        "at", "subject", "save", "effect_items", "wall_side_reach_ft",
    })
    #: 结算里允许出现的载荷：这三个引擎真的会渲染。收了不渲染的载荷，读起来
    #: 像"支持"，到了桌上什么也不发生——比没有声明更糟。
    AREA_SETTLEMENT_PAYLOADS = frozenset({"damage", "condition", "push"})

    @classmethod
    def _validate_area_effect(cls, effect: dict[str, Any], spell_id: str) -> None:
        """Fail closed on an area the engine would not actually settle.

        A declaration nobody evaluates is worse than no declaration: it reads
        like support in the content and silently does nothing at the table.
        """

        # 区域法术在施放路径上**不经过** `normalize_spell_effect`（area 分支在归一
        # 之前就 return），所以"未登记的键一律拒绝"这条纪律只能在这里守。不守的
        # 话，一个拼错的顶格键装载期通过、结算时被无视——正是 #905 的形态。
        unknown = sorted(set(effect) - SPELL_EFFECT_KEYS)
        if unknown:
            raise CombatCatalogError(
                f"combat area effect has unknown field: {spell_id}: {unknown[0]}"
            )
        shape = str(effect.get("shape") or "")
        if shape not in cls.AREA_SHAPES:
            raise CombatCatalogError(f"combat area shape is invalid: {spell_id}")
        if shape in {"line", "wall"}:
            # 线与墙都是两个尺寸：长度与宽度。几何只在这一对都给全时才画得出来
            # （`spatial._rotated_shape` 的 line / wall 分支读的正是 `length_ft` /
            # `width_ft`，不读 `size_ft`），所以在这里就要求齐，而不是等到桌上
            # 施放时才抛 INVALID_AREA。墙的 `width_ft` 是厚度。
            for key in ("length_ft", "width_ft"):
                value = effect.get(key)
                if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                    raise CombatCatalogError(
                        f"combat area {shape} needs a positive {key}: {spell_id}"
                    )
        else:
            size = effect.get("size_ft")
            if isinstance(size, bool) or not isinstance(size, int) or size <= 0:
                raise CombatCatalogError(f"combat area size is invalid: {spell_id}")
        direction = effect.get("direction_deg")
        if direction is not None and (
            isinstance(direction, bool) or not isinstance(direction, (int, float))
            or not math.isfinite(direction)
        ):
            # 声明的默认朝向是一份数据：几何层对它做 `float(raw)`，一个 "north"
            # 会在结算时抛 ValueError——不是被拒的意图，是 500。棋盘上它不会被
            # 读到（意图必须自带朝向），所以这条只在一维结算路上才致命，正因如此
            # 才更要在装载期拦住。
            raise CombatCatalogError(f"combat area direction_deg is invalid: {spell_id}")
        wall_side = effect.get("wall_side")
        if wall_side is not None:
            # 「哪一侧」只有墙有。收下一个别的形状永远不读的侧，就是又一次
            # "声明了但没人读"——它会读起来像支持，到了桌上什么也不发生。
            if shape != "wall":
                raise CombatCatalogError(
                    f"combat area wall_side only applies to a wall: {spell_id}"
                )
            if str(wall_side) not in WALL_SIDES:
                raise CombatCatalogError(
                    f"combat area wall_side is invalid: {spell_id}"
                )
        rules = effect.get("settlements")
        if not isinstance(rules, list) or not rules:
            raise CombatCatalogError(f"combat area has no settlements: {spell_id}")
        for rule in rules:
            if not isinstance(rule, dict) or set(rule) - cls.AREA_SETTLEMENT_KEYS:
                raise CombatCatalogError(f"combat area settlement is invalid: {spell_id}")
            at = str(rule.get("at") or "")
            if at in RESERVED_TRIGGERS:
                raise CombatCatalogError(
                    f"combat area trigger is not implemented: {spell_id}"
                )
            if at not in SETTLEMENT_TRIGGERS:
                raise CombatCatalogError(f"combat area trigger is invalid: {spell_id}")
            if str(rule.get("subject") or "all") not in SUBJECTS:
                raise CombatCatalogError(f"combat area subject is invalid: {spell_id}")
            reach = rule.get("wall_side_reach_ft")
            if reach is not None:
                # 扩出去的那 10 尺挂在哪一侧，是墙说了算。没有墙就没有"那一侧"，
                # 没有选定侧则扩哪边未定义——两种都必须在装载期拒绝，不能等到
                # 结算时按缺省去猜。
                if shape != "wall":
                    raise CombatCatalogError(
                        f"combat area side reach needs a wall: {spell_id}"
                    )
                if not str(effect.get("wall_side") or ""):
                    raise CombatCatalogError(
                        f"combat area side reach needs a wall_side: {spell_id}"
                    )
                if isinstance(reach, bool) or not isinstance(reach, int) or reach <= 0:
                    # bool 是 int 的子类：`True` 会被当成"扩 1 尺"，静默且荒谬。
                    raise CombatCatalogError(
                        f"combat area side reach is invalid: {spell_id}"
                    )
            items = rule.get("effect_items")
            if not isinstance(items, list) or not items:
                # 旧形状（扁平 dict，`duration` / `push_ft` / 顶格 `save`）在
                # S0-GEO1 C 迁到效果项后不再接受：两套词并存就是下一次读错的
                # 地方，宁可装载期报错也不静默按一半字段结算。
                # 这一条排在 `save` 之前：形状错了就说形状，不要让读的人去改
                # 一个其实没问题的豁免属性。
                raise CombatCatalogError(
                    f"combat area settlement needs effect_items: {spell_id}"
                )
            save = str(rule.get("save") or "")
            if save not in SAVE_ABILITIES and save != NO_SAVE:
                # 一次结算一次豁免：`thunderwave` 的 8d8 与 10 尺推动共用它。
                # 豁免属性写在结算层而不是 item 的 `gate` 上，正是因为它管的是
                # "这几件事一起过没过"，不是某一件。``NO_SAVE`` 是"根本没有这次
                # 判定"（`wall_of_fire` 的回合末与进墙伤害），不是一种豁免。
                raise CombatCatalogError(f"combat area save is invalid: {spell_id}")
            for item in items:
                if not isinstance(item, dict):
                    raise CombatCatalogError(
                        f"combat area effect is invalid: {spell_id}"
                    )
                try:
                    validate_effect_item(item, f"combat area {spell_id}")
                except CombatIntentError as error:
                    raise CombatCatalogError(str(error)) from None
                payloads = set(item) & EFFECT_PAYLOADS
                extra = sorted(payloads - cls.AREA_SETTLEMENT_PAYLOADS)
                if extra:
                    raise CombatCatalogError(
                        f"combat area cannot settle {extra[0]}: {spell_id}"
                    )
                damage = item.get("damage")
                if isinstance(damage, dict) and damage.get("type") is not None:
                    if str(damage["type"]) not in DAMAGE_TYPES:
                        raise CombatCatalogError(
                            f"combat area damage type is invalid: {spell_id}"
                        )
                upkeep = item.get("upkeep")
                repeat = (upkeep or {}).get("repeat_save") if isinstance(upkeep, dict) else None
                if repeat is not None and str(repeat) not in SAVE_ABILITIES:
                    # 结算会把它写成 `condition.applied.save_repeat`；拼错的能力名
                    # 会让条件永远等一个不存在的豁免。
                    raise CombatCatalogError(
                        f"combat area repeat save is invalid: {spell_id}"
                    )

    @classmethod
    def _validate_difficult_terrain(
        cls, effect: dict[str, Any], spell_id: str,
    ) -> None:
        """困难地形只能声明在区域上。

        它不是效应项：不产生事件、不挑成员，只有区域才有"这块地"这个概念。
        把它写在别的模式上，施放路径会把它归一成一个没人读的载荷——声明了却
        什么也不发生，正是 #905 那次丢键的形态。装载期拒绝，代价最小。
        """

        value = effect.get("difficult_terrain")
        if not isinstance(value, bool):
            raise CombatCatalogError(
                f"combat spell difficult_terrain must be a boolean: {spell_id}"
            )
        if not value:
            return
        if shape_of(effect).zone is not ZoneKind.SETTLED:
            raise CombatCatalogError(
                "combat spell difficult_terrain only applies to area spells: "
                f"{spell_id}"
            )
        # 地形随区域生灭，所以它要求这块地**真的会被落下来**。瞬时区域
        # （只有 `on_create`、也没有时长——`fireball` 那种）写完就没了，写成
        # 地形等于声明一块不存在的地面：装载期通过、施放时无声无息，正是
        # #905 的形态。判据与 `cast_area_events` 共用 `forms_a_zone`：两处各判
        # 一次，就是下一次"一边认为会落、一边认为不会"。
        if not forms_a_zone(effect):
            raise CombatCatalogError(
                "combat spell difficult_terrain needs a lasting zone: "
                f"{spell_id}"
            )

    @staticmethod
    def _validate_repeat(effect: dict[str, Any], spell_id: str) -> None:
        """A repeat needs a shape the capability channel can charge for.

        Four declarations must all hold, and each fails differently: a price in
        the closed set, a mode whose result can be repeated (only
        ``spell_attack`` today -- an area replay or a movable summon is a
        different primitive), and a concentration instance to live on.  Without
        the last one the declaration loads and the button never appears, which
        is the #905 shape: declared, and nobody reads it.
        """

        repeat = effect["repeat"]
        if not isinstance(repeat, dict) or set(repeat) != {"cost"}:
            raise CombatCatalogError(
                f"combat spell repeat must be {{cost}}: {spell_id}"
            )
        if str(repeat.get("cost") or "") not in {"action", "bonus_action"}:
            raise CombatCatalogError(
                f"combat spell repeat cost is invalid: {spell_id}"
            )
        if shape_of(effect).resolution is not Resolution.ATTACK:
            raise CombatCatalogError(
                "combat spell repeat is only implemented for spell_attack: "
                f"{spell_id}"
            )
        if int(effect.get("range") or 0) <= 0:
            # A repeat without a range has nothing to check the target against:
            # the reach test would be skipped and any creature on the field
            # would look attackable.
            raise CombatCatalogError(
                "combat spell repeat needs a range to check its target against: "
                f"{spell_id}"
            )
        if not effect.get("concentration"):
            raise CombatCatalogError(
                "combat spell repeat needs a concentration instance to live on: "
                f"{spell_id}"
            )

    @staticmethod
    def _validate_heal_self_fraction(effect: dict[str, Any], spell_id: str) -> None:
        """The caster's share is derived from damage, so damage must exist."""

        value = effect["heal_self_fraction"]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise CombatCatalogError(
                f"combat spell heal_self_fraction must be a number: {spell_id}"
            )
        if not 0 < float(value) <= 1:
            raise CombatCatalogError(
                f"combat spell heal_self_fraction must be in (0, 1]: {spell_id}"
            )
        if not effect.get("damage"):
            raise CombatCatalogError(
                "combat spell heal_self_fraction needs damage to derive from: "
                f"{spell_id}"
            )
        if shape_of(effect).resolution is not Resolution.ATTACK:
            raise CombatCatalogError(
                "combat spell heal_self_fraction is only implemented for "
                f"spell_attack: {spell_id}"
            )

    @staticmethod
    def _validated_conditions(raw: Any) -> dict[str, dict[str, Any]]:
        """Validate the optional condition -> attack-mode registry.

        Missing data means "no condition declares attack modifiers"; the engine
        then simply has no registry sources instead of owning a hard-coded list.
        Every entry is checked here so combat code may trust the shape.
        """

        if raw is None:
            return {}
        if not isinstance(raw, dict):
            raise CombatCatalogError("combat conditions must be an object")
        result: dict[str, dict[str, Any]] = {}
        # S0-SP10：授予动词的 `id` 是投影与派发的唯一句柄——`view._granted_action`
        # 按 id 取**第一个**匹配行。所以 id 必须全局唯一：条件内重复时后一行永远
        # 发不出去（它照样出现在投影里，点下去报 "this action does not grant ..."），
        # 跨条件重复则谁赢取决于字典顺序。两种都在加载期拒绝，而不是等桌上发现。
        granted_ids: set[str] = set()
        for condition_id, entry in raw.items():
            if not isinstance(entry, dict):
                raise CombatCatalogError(
                    f"combat condition must be an object: {condition_id}"
                )
            if set(entry) - {
                "kind", "source_ref", "attack_modes", "resist_damage_types", "implies_incapacitated",
                "speed_zero", "auto_fail_saves", "crit_on_hit_within_5",
                "speed_modifier", "speed_halved", "check_bonus_dice",
                "initiative_advantage", "cannot_attack_source", "cannot_approach_source",
                # S0-SP2：条件对**检定**的劣势与对**伤害骰**的减值。
                # 与 `check_modifiers`（特性给的加值/替换）不是同一件事：那是
                # "改数值"，这是"优劣势"，两套并存。
                "check_modes", "damage_roll_modifier",
                # S0-MM3e：条件自带"怎么解除"，与"怎么施加"分开声明。
                "escape", "stand_up",
                # S0-SP5：法术自造状态的三条新词汇。都是**声明**，消费方
                # 在生效期读实例元数据，不在读取侧回查目录。
                # `armor_class_base_min` 替换基础 AC；`armor_class_min` 是
                # 加值结算之后的最终下限。两者不是同一种机制。
                "armor_class_base_min", "armor_class_min", "tick",
                # S0-SP9：法术状态自带的两个事实。`bright_light_radius` 与
                # Sacred Weapon 同口径——只报事实、不参与判定；加载时盖章写进
                # `condition.applied`。`suppresses_conditions` 是"条件还在但不
                # 产生效果"，与免疫（落不下）是两件事，所以不走拦截器。
                "suppresses_conditions", "bright_light_radius",
                # 携带中的状态让持有者对某个条件免疫（Heroism："immune to
                # the Frightened condition"）。与 `suppresses_conditions` 不同：
                # 那是"条件还在但不产生效果"，这是"根本落不下来"——走拦截器。
                "immune_conditions",
                # S0-SP10：状态改变一个数或一个动词的两条声明。
                # `hit_extra_damage` 是"每一次武器命中多一段骰"，骰式在盖章时
                # 烤进实例（几环已折进去）；`convert_actions` 是"这条状态让你
                # 用某个池做某个动词"，形状与怪物目录的 `convert_action` 相同，
                # 但来源是法术而不是 stat block。
                "hit_extra_damage", "convert_actions",
            }:
                raise CombatCatalogError(
                    f"combat condition has unknown fields: {condition_id}"
                )
            # 状态与来源绑定效应共用一个运行时注册表（解释器只按 flag 取值），
            # 但只有 ``condition`` 是规则书里的公共状态、可以由 GM 直接施加；
            # ``effect`` 是法术/特性/物品自己制造的产物，一对一绑在来源上。
            check_modes = entry.get("check_modes")
            if check_modes is not None:
                if not isinstance(check_modes, list):
                    raise CombatCatalogError(
                        f"combat condition check_modes must be an array: {condition_id}"
                    )
                for row in check_modes:
                    if not isinstance(row, dict):
                        raise CombatCatalogError(
                            f"combat condition check_modes row must be an object: {condition_id}"
                        )
                    if set(row) - {"surface", "mode", "abilities"}:
                        raise CombatCatalogError(
                            f"combat condition check_modes row has unknown fields: {condition_id}"
                        )
                    if str(row.get("surface") or "") not in CHECK_SURFACES:
                        raise CombatCatalogError(
                            f"combat condition check_modes surface is invalid: {condition_id}"
                        )
                    # 只有 disadvantage 有消费者。写 advantage 会静默无效，
                    # 与"枚举值存在但引擎丢弃"是同一类问题。
                    if str(row.get("mode") or "") != "disadvantage":
                        raise CombatCatalogError(
                            f"combat condition check_modes mode is invalid: {condition_id}"
                        )
                    abilities = row.get("abilities")
                    if abilities is not None and (
                        not isinstance(abilities, list)
                        or any(str(a) not in ABILITY_IDS for a in abilities)
                    ):
                        raise CombatCatalogError(
                            f"combat condition check_modes abilities are invalid: {condition_id}"
                        )
            modifier = entry.get("damage_roll_modifier")
            if modifier is not None:
                if not isinstance(modifier, dict) or set(modifier) != {"dice"}:
                    raise CombatCatalogError(
                        f"combat condition damage_roll_modifier must be {{dice}}: {condition_id}"
                    )
                if not DICE_RE.fullmatch(str(modifier["dice"]).lstrip("-")):
                    raise CombatCatalogError(
                        f"combat condition damage_roll_modifier dice is invalid: {condition_id}"
                    )
            # S0-SP5：AC 下限（Barkskin / Mage Armor）。两者都读作"若更低则
            # 视为 N"，但作用点不同，混用会算错：
            # * `armor_class_base_min` 替换**基础 AC**（Mage Armor 的
            #   "base AC becomes 13 plus Dex"），之后 Shield of Faith / Shield
            #   的加值照常叠加；
            # * `armor_class_min` 是**加值之后的最终下限**（Barkskin 的
            #   "AC cannot be less than 17"），12 + 2 仍是 17，而不是 19。
            # `plus_dex` 要按目标自己算，所以施加时解析成一个数字写进实例；
            # 读取方只读实例，不回查目录。
            for floor_field in ("armor_class_base_min", "armor_class_min"):
                floor = entry.get(floor_field)
                if floor is None:
                    continue
                if not isinstance(floor, dict) or set(floor) - {"base", "plus_dex"}:
                    raise CombatCatalogError(
                        f"combat condition {floor_field} has unknown fields: {condition_id}"
                    )
                base = floor.get("base")
                if isinstance(base, bool) or not isinstance(base, int) or not 1 <= base <= 30:
                    raise CombatCatalogError(
                        f"combat condition {floor_field} base is invalid: {condition_id}"
                    )
                if "plus_dex" in floor and not isinstance(floor["plus_dex"], bool):
                    raise CombatCatalogError(
                        f"combat condition {floor_field} plus_dex is invalid: {condition_id}"
                    )
            # S0-SP5：到期 tick（Acid Arrow 的下回合 2d4）。S0-SP8 加了第二个
            # 时点 `holder_turn_start`（灼热斩）与 `persist`（付完不删条件，
            # 由条件自己的寿命或重复豁免决定何时结束）。`caster_turn_start`
            # （Phantasmal Force，GAP-56）仍然留位不实现——声明一个没有消费
            # 方的值，等于让内容作者写出永远不结算的伤害。
            #
            # 一条 tick 只能是两种付款之一：**伤害**（`damage` + `damage_type`，
            # 可选 `upcast_damage`）或**临时生命值**（`temp_hp: "spell_ability"`
            # ——Heroism 的"回合开始获得等于施法属性调整值的临时 HP"）。两者
            # 混写会让"这一行付的是伤害还是临时血"没有答案，装载期就拒绝。
            tick = entry.get("tick")
            if tick is not None:
                if not isinstance(tick, dict) or set(tick) - {
                    "at", "damage", "damage_type", "upcast_damage", "persist",
                    "temp_hp",
                }:
                    raise CombatCatalogError(
                        f"combat condition tick has unknown fields: {condition_id}"
                    )
                if "persist" in tick and not isinstance(tick["persist"], bool):
                    # 字符串 "true" 会被读取方当假值，条件就在第一次 tick 后
                    # 悄悄消失——一个布尔字段只接受布尔。
                    raise CombatCatalogError(
                        f"combat condition tick persist is invalid: {condition_id}"
                    )
                if str(tick.get("at") or "") not in TICK_TRIGGERS:
                    raise CombatCatalogError(
                        f"combat condition tick at is invalid: {condition_id}"
                    )
                if "temp_hp" in tick:
                    # 值域只有一格："施法者的施法属性调整值"。写一个骰式或一个
                    # 定值会把"谁来算这个数"变成作者的事，而原文明说它随施法者
                    # 的施法属性走。
                    if str(tick.get("temp_hp") or "") != "spell_ability":
                        raise CombatCatalogError(
                            f"combat condition tick temp_hp is invalid: {condition_id}"
                        )
                    if any(
                        key in tick for key in ("damage", "damage_type", "upcast_damage")
                    ):
                        raise CombatCatalogError(
                            "combat condition tick cannot grant temp_hp and deal "
                            f"damage at once: {condition_id}"
                        )
                else:
                    if not DICE_RE.fullmatch(str(tick.get("damage") or "")):
                        raise CombatCatalogError(
                            f"combat condition tick damage is invalid: {condition_id}"
                        )
                    if str(tick.get("damage_type") or "") not in DAMAGE_TYPES:
                        raise CombatCatalogError(
                            f"combat condition tick damage type is invalid: {condition_id}"
                        )
                    damage_row = _DICE_PARTS_RE.fullmatch(str(tick.get("damage") or ""))
                    upcast = tick.get("upcast_damage")
                    if upcast is not None:
                        if not DICE_RE.fullmatch(str(upcast)):
                            raise CombatCatalogError(
                                f"combat condition tick upcast_damage is invalid: {condition_id}"
                            )
                        upcast_row = _DICE_PARTS_RE.fullmatch(str(upcast))
                        if (
                            damage_row is None or upcast_row is None
                            # 升环骰必须与基础骰同面；不同面会在回合末结算时
                            # 才由 `spell_formula_node` 拒绝，等于让一个通过加载
                            # 的效应在打到人身上时突然报错。
                            or damage_row.group(2) != upcast_row.group(2)
                        ):
                            raise CombatCatalogError(
                                f"combat condition tick upcast_damage die face "
                                f"does not match damage: {condition_id}"
                            )
            # S0-SP9：状态自带的光照半径与"它让谁失去效果"。
            # `bright_light_radius` 只报事实（与 Sacred Weapon 同口径），所以只
            # 校验"是一个合理的尺数"；`suppresses_conditions` 的对象是**别的
            # 条件码**，列自己等于让这条状态一落地就失效——那是写错了，不是
            # 一种玩法。
            radius = entry.get("bright_light_radius")
            if radius is not None and (
                isinstance(radius, bool) or not isinstance(radius, int)
                or not 0 < radius <= 120
            ):
                raise CombatCatalogError(
                    f"combat condition bright light radius is invalid: {condition_id}"
                )
            suppressed = entry.get("suppresses_conditions")
            if suppressed is not None:
                if (
                    not isinstance(suppressed, list)
                    or not suppressed
                    or any(
                        not isinstance(code, str) or not code or code == condition_id
                        for code in suppressed
                    )
                    or len(set(suppressed)) != len(suppressed)
                ):
                    raise CombatCatalogError(
                        f"combat condition suppresses_conditions is invalid: "
                        f"{condition_id}"
                    )
            # 携带中的状态授予的免疫（Heroism）。列自己等于"这条状态一落地就
            # 让自己落不下来"，是写错而不是玩法；对象是否存在由合并表的交叉
            # 校验（`_validate_suppression_targets`）回答。
            immune = entry.get("immune_conditions")
            if immune is not None:
                if (
                    not isinstance(immune, list)
                    or not immune
                    or any(
                        not isinstance(code, str) or not code or code == condition_id
                        for code in immune
                    )
                    or len(set(immune)) != len(immune)
                ):
                    raise CombatCatalogError(
                        f"combat condition immune_conditions is invalid: {condition_id}"
                    )
            kind = entry.get("kind")
            if kind is not None and str(kind) not in {"condition", "effect"}:
                raise CombatCatalogError(
                    f"combat condition kind is invalid: {condition_id}"
                )
            # 效应是某个来源的产物，必须说清它来自哪里；状态是规则书条目，
            # 来源就是规则书本身，不需要反向指针。
            source_ref = entry.get("source_ref")
            if kind == "effect" and not (
                isinstance(source_ref, str) and source_ref.strip()
            ):
                raise CombatCatalogError(
                    f"combat effect must name its source: {condition_id}"
                )
            for flag in (
                "implies_incapacitated", "speed_zero", "crit_on_hit_within_5",
                "initiative_advantage", "cannot_attack_source", "cannot_approach_source",
                "speed_halved",
            ):
                if flag in entry and not isinstance(entry[flag], bool):
                    raise CombatCatalogError(
                        f"combat condition flag must be a boolean: {condition_id}"
                    )
            speed_modifier = entry.get("speed_modifier")
            if speed_modifier is not None and (
                isinstance(speed_modifier, bool)
                or not isinstance(speed_modifier, int)
                or speed_modifier == 0
                or not -600 <= speed_modifier <= 600
            ):
                raise CombatCatalogError(
                    f"combat condition speed modifier is invalid: {condition_id}"
                )
            auto_fail = entry.get("auto_fail_saves")
            if auto_fail is not None and (
                not isinstance(auto_fail, list)
                or any(
                    not isinstance(ability, str) or ability not in SAVE_ABILITIES
                    for ability in auto_fail
                )
            ):
                raise CombatCatalogError(
                    f"combat condition auto-fail saves are invalid: {condition_id}"
                )
            resist_types = entry.get("resist_damage_types")
            if resist_types is not None and (
                not isinstance(resist_types, list)
                or not resist_types
                or any(
                    not isinstance(kind, str) or kind not in DAMAGE_TYPES
                    for kind in resist_types
                )
                or len(set(resist_types)) != len(resist_types)
            ):
                raise CombatCatalogError(
                    f"combat condition resist types are invalid: {condition_id}"
                )
            modes = entry.get("attack_modes")
            bonus_dice = entry.get("check_bonus_dice")
            if bonus_dice is not None and (
                not isinstance(bonus_dice, list)
                or not bonus_dice
                or any(
                    not isinstance(declaration, dict)
                    or set(declaration) != {"die", "kinds"}
                    or isinstance(declaration.get("die"), bool)
                    or not isinstance(declaration.get("die"), int)
                    or declaration.get("die") not in CHECK_BONUS_DIE_SIDES
                    or not isinstance(declaration.get("kinds"), list)
                    or not declaration.get("kinds")
                    or any(
                        not isinstance(kind, str) or kind not in CHECK_BONUS_KINDS
                        for kind in declaration["kinds"]
                    )
                    or len(set(declaration["kinds"])) != len(declaration["kinds"])
                    for declaration in bonus_dice
                )
            ):
                raise CombatCatalogError(
                    f"combat condition bonus dice are invalid: {condition_id}"
                )
            hit_extra = entry.get("hit_extra_damage")
            if hit_extra is not None:
                if (
                    not isinstance(hit_extra, dict)
                    # 没有 `upcast_damage`：Divine Favor 在两个版本里都没有
                    # higher-level 条目，声明一个"每环多一颗"就等于凭空多给
                    # 骰。哪天真有会升环的命中附伤，再把这个键连同读者一起加。
                    or set(hit_extra) - {"dice", "damage_type", "attack_kinds"}
                    or not hit_extra.get("dice")
                    or DICE_RE.fullmatch(str(hit_extra["dice"])) is None
                ):
                    raise CombatCatalogError(
                        f"combat condition hit extra damage is invalid: {condition_id}"
                    )
                if str(hit_extra.get("damage_type") or "") not in DAMAGE_TYPES:
                    raise CombatCatalogError(
                        f"combat condition hit extra damage type is invalid: {condition_id}"
                    )
                kinds = hit_extra.get("attack_kinds")
                if (
                    not isinstance(kinds, list) or not kinds
                    or any(
                        not isinstance(kind, str) or kind not in ATTACK_KINDS
                        for kind in kinds
                    )
                    or len(set(kinds)) != len(kinds)
                ):
                    raise CombatCatalogError(
                        f"combat condition hit extra attack kinds are invalid: {condition_id}"
                    )
            granted = entry.get("convert_actions")
            if granted is not None:
                if not isinstance(granted, list) or not granted:
                    raise CombatCatalogError(
                        f"combat condition convert actions are invalid: {condition_id}"
                    )
                for row in granted:
                    if (
                        not isinstance(row, dict)
                        or set(row) - {"id", "name", "grants", "cost"}
                        or not isinstance(row.get("id"), str)
                        or not row["id"]
                        # 标签是要给人看的字符串；数字或对象会在投影里变成
                        # `str(...)` 的意外形状，而 stat block 那条同名校验
                        # 也是按字符串收的。
                        or ("name" in row and not isinstance(row["name"], str))
                    ):
                        raise CombatCatalogError(
                            "combat condition convert action has unknown fields:"
                            f" {condition_id}"
                        )
                    if str(row.get("cost") or "") not in {"action", "bonus_action"}:
                        raise CombatCatalogError(
                            f"combat condition convert action cost is invalid: {condition_id}"
                        )
                    grant_id = str(row.get("id") or "")
                    if grant_id in granted_ids:
                        raise CombatCatalogError(
                            "combat condition convert action id is duplicated:"
                            f" {grant_id}"
                        )
                    granted_ids.add(grant_id)
                    verbs = row.get("grants")
                    if (
                        not isinstance(verbs, list) or not verbs
                        or any(
                            not isinstance(verb, str) or verb not in CONVERTIBLE_ACTIONS
                            for verb in verbs
                        )
                        or len(set(verbs)) != len(verbs)
                    ):
                        raise CombatCatalogError(
                            f"combat condition convert action grants are invalid: {condition_id}"
                        )
            # A condition may declare resistance, a passive flag, or bonus
            # dice only; if it declares no mechanics and no attack modes the
            # entry is still rejected, matching the P1 rule that every entry
            # states something.
            if modes is None and (
                resist_types is not None
                or bonus_dice is not None
                or any(
                    key in entry for key in (
                        "implies_incapacitated", "speed_zero",
                        "auto_fail_saves", "crit_on_hit_within_5", "speed_modifier",
                        "speed_halved", "cannot_attack_source", "cannot_approach_source",
                        "escape", "stand_up",
                        # S0-SP5：AC 下限与到期 tick 同样是"这条效应声明了机制"，
                        # 与攻击模式无关，所以走同一条免 `attack_modes` 的快路径。
                        # S0-SP9：光照与压制同理——一条只有"它会发亮"或"它让人
                        # 失去隐形"的效应也是有效应，不该被要求同时声明攻击模式。
                        "armor_class_base_min", "armor_class_min", "tick",
                        "bright_light_radius", "suppresses_conditions",
                        # 只声明"携带者对某个条件免疫"也是一条有效应（Heroism
                        # 的免疫半边；它另有 tick，所以这里不列也过得去，但
                        # 下一条只给免疫的状态不该因此被要求补攻击模式）。
                        "immune_conditions",
                        # S0-SP10：专给命中附伤 / 授予动词的效应也是有效应。
                        "hit_extra_damage", "convert_actions",
                    )
                )
            ):
                result[str(condition_id)] = deepcopy(entry)
                continue
            if not isinstance(modes, list):
                raise CombatCatalogError(
                    f"combat condition attack_modes must be an array: {condition_id}"
                )
            for declaration in modes:
                if not isinstance(declaration, dict):
                    raise CombatCatalogError(
                        f"combat condition attack mode must be an object: {condition_id}"
                    )
                if set(declaration) - {
                    "side", "mode", "negated_by", "consume_on", "within_ft", "beyond_ft",
                    # Grappled 的"对非擒抱者才有劣势"：它在读取时要看条件实例上
                    # 的 source_actor_id，所以只能是声明字段，不能由 combat 猜。
                    "unless_target_grappler",
                }:
                    raise CombatCatalogError(
                        f"combat condition attack mode has unknown fields: {condition_id}"
                    )
                for bound in ("within_ft", "beyond_ft"):
                    value = declaration.get(bound)
                    if value is None:
                        continue
                    if (
                        isinstance(value, bool) or not isinstance(value, int)
                        or not 0 <= value <= 600
                    ):
                        raise CombatCatalogError(
                            f"combat condition attack mode {bound} is invalid: {condition_id}"
                        )
                if "within_ft" in declaration and "beyond_ft" in declaration:
                    raise CombatCatalogError(
                        "combat condition attack mode cannot be both within and beyond"
                        f": {condition_id}"
                    )
                if (
                    declaration.get("side") not in {"actor", "target"}
                    or declaration.get("mode") not in {"advantage", "disadvantage"}
                ):
                    raise CombatCatalogError(
                        f"combat condition attack mode is invalid: {condition_id}"
                    )
                negated_by = declaration.get("negated_by")
                if negated_by is not None and (
                    not isinstance(negated_by, list)
                    or any(not isinstance(code, str) or not code for code in negated_by)
                ):
                    raise CombatCatalogError(
                        f"combat condition negated_by is invalid: {condition_id}"
                    )
                if "consume_on" in declaration and declaration["consume_on"] != "attack_resolved":
                    raise CombatCatalogError(
                        f"combat condition consume_on is invalid: {condition_id}"
                    )
            Dnd2024CombatCatalog._validate_condition_release(entry, str(condition_id))
            result[str(condition_id)] = deepcopy(entry)
        return result

    @classmethod
    def _validate_tick_save_alignment(
        cls, effects: dict[str, Any], conditions: dict[str, Any],
    ) -> None:
        """S0-SP8: a repeated save and its tick must name the same moment.

        Searing Smite says "takes 1d6 Fire damage **and then** makes a
        Constitution saving throw", both at the start of the target's turn.
        Declared apart, the two halves can disagree -- a spell whose save runs
        at turn end while its tick runs at turn start rewinds the order the
        text prints, and the target gets to escape before it burns.  Neither
        half looks wrong on its own, so the cross-check is the only place that
        can see it.
        """

        for spell_id, effect in effects.items():
            if not isinstance(effect, dict):
                continue
            code = effect.get("condition")
            if not isinstance(code, str):
                continue
            tick = (conditions.get(code) or {}).get("tick")
            if not isinstance(tick, dict):
                # 有豁免没 tick 是合法的（`blindness_deafness`、`hold_person`）：
                # 没有付款就没有次序可分叉。
                continue
            tick_at = str(tick.get("at") or "")
            if not effect.get("save_repeat"):
                continue
            at = effect.get("save_repeat_at")
            if not at:
                # 缺省是回合结束；一条在回合开始付款的条件若把豁免留在
                # 回合结束，目标会晚一整轮才有机会逃脱，而两半各自都"合法"。
                raise CombatCatalogError(
                    f"combat spell repeat save must name its moment beside a "
                    f"tick: {spell_id}"
                )
            if str(at) != tick_at:
                raise CombatCatalogError(
                    f"combat spell repeat save and tick disagree on when: "
                    f"{spell_id}: {at!r} != {tick_at!r}"
                )
            if not tick.get("persist"):
                # tick 付完就删，豁免却还排在同一个时点：条件已经没了，
                # 这次豁免要么空掷、要么再发一条"移除"。
                raise CombatCatalogError(
                    f"combat spell tick must persist when its condition also "
                    f"repeats a save: {spell_id}"
                )

    @staticmethod
    def _validate_suppression_targets(conditions: dict[str, Any]) -> None:
        """S0-SP9: a suppression or immunity must name a state that exists.

        ``suppresses_conditions: ["invizible"]`` loads, is stored, and then
        matches nothing -- the caster spends a slot on a sentence that does
        nothing, and the single entry looks perfectly fine on its own. Only
        the merged registry can tell a typo from a code, so the check lives
        here next to the tick/save cross-check and not in the per-entry
        validator. ``immune_conditions`` has the same failure shape: the
        condition it names would never be blocked.
        """

        for condition_id, entry in conditions.items():
            if not isinstance(entry, dict):
                continue
            for field, verb in (
                ("suppresses_conditions", "suppresses"),
                ("immune_conditions", "grants immunity to"),
            ):
                for code in entry.get(field) or ():
                    if code not in conditions:
                        raise CombatCatalogError(
                            f"combat condition {verb} an unknown condition: "
                            f"{condition_id} -> {code}"
                        )

    @staticmethod
    def _validate_condition_release(entry: dict[str, Any], condition_id: str) -> None:
        """S0-MM3e: how a condition can be ended from inside it.

        ``escape`` names the checks that may remove it and what they cost;
        ``stand_up`` names the movement price of ending it yourself.  The DC is
        *not* here: two creatures can grab with different DCs, so the number
        lives on the applied instance and this block only says what shape the
        attempt has.
        """

        escape = entry.get("escape")
        if escape is not None:
            if not isinstance(escape, dict) or set(escape) - {"cost", "checks"}:
                raise CombatCatalogError(
                    f"combat condition escape is invalid: {condition_id}"
                )
            if escape.get("cost") not in {"action", "bonus_action"}:
                raise CombatCatalogError(
                    f"combat condition escape cost is invalid: {condition_id}"
                )
            checks = escape.get("checks")
            if not isinstance(checks, list) or not 1 <= len(checks) <= 4:
                raise CombatCatalogError(
                    f"combat condition escape checks are invalid: {condition_id}"
                )
            seen_abilities: set[str] = set()
            for row in checks:
                if not isinstance(row, dict) or set(row) - {"ability", "skill"}:
                    raise CombatCatalogError(
                        f"combat condition escape check is invalid: {condition_id}"
                    )
                ability = row.get("ability")
                if ability not in SAVE_ABILITIES or ability in seen_abilities:
                    raise CombatCatalogError(
                        f"combat condition escape ability is invalid: {condition_id}"
                    )
                seen_abilities.add(str(ability))
                skill = row.get("skill")
                if skill is not None and (not isinstance(skill, str) or not skill):
                    raise CombatCatalogError(
                        f"combat condition escape skill is invalid: {condition_id}"
                    )
        stand_up = entry.get("stand_up")
        if stand_up is not None:
            if not isinstance(stand_up, dict) or set(stand_up) - {"cost", "fraction"}:
                raise CombatCatalogError(
                    f"combat condition stand up is invalid: {condition_id}"
                )
            if stand_up.get("cost") != "movement":
                raise CombatCatalogError(
                    f"combat condition stand up cost is invalid: {condition_id}"
                )
            fraction = stand_up.get("fraction")
            if (
                isinstance(fraction, bool) or not isinstance(fraction, int)
                or not 1 <= fraction <= 4
            ):
                raise CombatCatalogError(
                    f"combat condition stand up fraction is invalid: {condition_id}"
                )

    @staticmethod
    def _validated_unarmed_strike(raw: Any) -> dict[str, Any] | None:
        """Validate the optional canonical Unarmed Strike profile.

        Missing data means "this content does not declare unarmed strikes": the
        engine then exposes none, instead of inventing mechanics in code.
        """

        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise CombatCatalogError("combat unarmed strike profile must be an object")
        damage = str(raw.get("damage") or "")
        if not (DICE_RE.fullmatch(damage) or FLAT_DAMAGE_RE.fullmatch(damage)):
            raise CombatCatalogError("combat unarmed strike damage is invalid")
        if not str(raw.get("damage_type") or "").strip():
            raise CombatCatalogError("combat unarmed strike damage type is invalid")
        if not 5 <= int(raw.get("range", 0) or 0) <= 600:
            raise CombatCatalogError("combat unarmed strike range is invalid")
        return raw
