"""Declarations for mechanically activating a carried item."""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Collection, Iterable, Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from .activation_save import SAVE_EFFECT_KEYS, validate_save_effect
from .errors import ItemActivationError

logger = logging.getLogger(__name__)

POTION_ITEM_TYPE = "potion"
ACTIVATION_COSTS = frozenset({"action", "bonus_action"})
#: 单效果物品的目标轴：``self`` 只对自己，``ally`` 只能给队友；``creature``
#: （IT-28 起）只对 ``save`` 效果开放，供 Wand of Paralysis 这类指定一只可见
#: 生物的豁免射线使用，射程写在效果的 ``range_ft`` 并由战斗校验强制。
ACTIVATION_TARGETS = frozenset({"self", "ally", "creature"})
_ACTIVATION_KEYS = frozenset({
    "cost", "target", "effect", "charge_cost", "spells", "cast_fixed",
    "deactivate",
})
#: ``activation.deactivate`` 的键闭集：只声明结束该物品所授状态要花哪个动作槽。
#: 不写目标、不写条件码——目标永远是使用者自己，条件码就是同一份 ``effect``
#: 已声明的那个，重复写一遍只会多出一个会漂的第二声明。
_DEACTIVATE_KEYS = frozenset({"cost"})
#: 物品自带的固定施法数值：键闭集，至少给一个轴。这些数来自物品数据而不是
#: 角色卡，所以它只允许住在带 ``spells`` 的激活里，并由结算层替代施法者的
#: 法术 DC / 法术攻击加值（见 ``combat/item_cast.py`` 的来源标记）。
CAST_FIXED_KEYS = frozenset({"save_dc", "attack_bonus"})
CAST_FIXED_BOUNDS: dict[str, tuple[int, int]] = {
    "save_dc": (1, 30),
    "attack_bonus": (0, 15),
}
#: ``activation.effect`` 的轴：``healing`` 恢复 HP，``temp_hp`` 授予临时生命值，
#: ``resistance`` 抗一种伤害（或全部）一段时间，``condition`` 给目标施加一个
#: 限时/摘除即止的状态，``set_ability`` 在一段时间内把一项属性变为给定值，
#: ``weapon_state`` 给使用者手中的武器挂一个具名状态（IT-25：涂毒等激活式
#: 武器状态，由 ``weapon_riders.requires_state`` 门控、命中即消耗）。
#: **"替代角色施放法术"不在这张表里**：法术不是一种效果，是一条可以选清单，
#: 形状也不同（``activation.spells``，每条一个充能价）。同一件物品**不许**
#: ``effect`` 与 ``spells`` 同给——两个来源都会写一条 ``resource.changed`` 或
#: 一条 ``spell.cast``，读的一侧只能挑一个。
ACTIVATION_EFFECT_MODES = frozenset({
    "healing", "temp_hp", "resistance", "condition", "set_ability",
    "weapon_state", "save",
})
_EFFECT_KEYS = frozenset({
    "mode", "healing", "temp_hp", "resistance", "duration_minutes",
    "condition", "ends_on", "while_worn", "ability", "score", "state",
    "bright_light_radius", "dim_light_beyond",
    "dc", "repeat_save", "damage", "damage_type", "damage_on_success", "range_ft",
})
#: 每个 mode 的**载荷键闭集**。``resistance`` 是唯一的两键 mode：抗什么与抗
#: 多久必须一起给——只给一个，读的一方就得替数据编一个默认值，而"默认抗 1 小时"
#: 或"默认抗火焰"都不是数据里写过的事。``set_ability`` 与 ``resistance`` 同构：
#: 属性、目标值、持续多久三者缺一不可。
_EFFECT_PAYLOAD_KEYS: dict[str, frozenset[str]] = {
    "healing": frozenset({"healing"}),
    "temp_hp": frozenset({"temp_hp"}),
    "resistance": frozenset({"resistance", "duration_minutes"}),
    "set_ability": frozenset({"ability", "score", "duration_minutes"}),
}
#: ``condition`` 的载荷是可选的组合（时长 / 摘除即止 / 触发即止），所以不放进
#: 严格等值的 ``_EFFECT_PAYLOAD_KEYS``：键闭集在这里，必填与至少一种结束方式
#: 在分支里判。
_CONDITION_EFFECT_KEYS = frozenset({
    "condition", "duration_minutes", "ends_on", "while_worn",
})
#: ``weapon_state`` 与 ``condition`` 同型：时长与结束方式至少给一种，键闭集
#: 在这里，必填在分支里判。``bright_light_radius`` / ``dim_light_beyond`` 是
#: 随状态一起消失的光照事实（与 Sacred Weapon / 法术光同键名，只报不判）。
WEAPON_STATE_EFFECT_KEYS = frozenset({
    "state", "duration_minutes", "ends_on",
    "bright_light_radius", "dim_light_beyond",
})
#: 光照半径的声明上限（尺）：与 field light_sources 的半径上界同一档。
WEAPON_STATE_LIGHT_MAX = 120
#: 每个 mode 允许出现的全部键：先查"有没有写错字段"（报 unknown activation.
#: effect field），再查"该给的给齐了没有"（报 payload 不匹配）。两步分开，才
#: 不会把"在 healing 上写了 condition"说成载荷不匹配。
_EFFECT_MODE_KEYS: dict[str, frozenset[str]] = {
    "condition": _CONDITION_EFFECT_KEYS,
    "weapon_state": WEAPON_STATE_EFFECT_KEYS,
    "save": SAVE_EFFECT_KEYS,
    **_EFFECT_PAYLOAD_KEYS,
}
#: 提前结束触发词，与法术效果的 ``ends_on`` 同一词表（见 ``combat.catalog``）。
ACTIVATION_ENDS_ON = frozenset({"attack_roll", "damage_dealt", "spell_cast"})
#: 武器状态激活效果的 mode 名（与 ``items.weapon_riders.WEAPON_STATE_MODE`` 同名）。
WEAPON_STATE_MODE = "weapon_state"


def validate_consumable_declaration(item: Mapping[str, Any]) -> bool:
    """Return whether activating the item consumes one carried copy."""

    if "consumable" not in item:
        return False
    value = item["consumable"]
    if not isinstance(value, bool):
        raise ItemActivationError("consumable must be a boolean")
    return value


def activation_requires_worn(declaration: Mapping[str, Any]) -> bool:
    """Whether this activation may only be taken while the item is worn."""

    effect = declaration.get("effect")
    if not isinstance(effect, Mapping):
        return False
    if effect.get("mode") == WEAPON_STATE_MODE:
        # 武器状态挂在“手中这件武器”上：只在背包里时，武器既非持用也非
        # 出手的寻址来源，涂毒必须要求它仍在装备列表里。
        return True
    return effect.get("while_worn") is True


def activation_requires_held(declaration: Mapping[str, Any]) -> bool:
    effect = declaration.get("effect")
    return (
        isinstance(effect, Mapping)
        and effect.get("mode") == WEAPON_STATE_MODE
        and "stow" in (effect.get("ends_on") or ())
    )


def activation_deactivate_declaration(
    declaration: Mapping[str, Any] | None,
) -> dict[str, str] | None:
    """The normalised ``activation.deactivate`` block, or ``None``.

    Only a validated declaration reaches here, but the run-time side still
    fails closed: a malformed block is treated as "no deactivate action"
    instead of spending an action that ends nothing.
    """

    if not isinstance(declaration, Mapping):
        return None
    raw = declaration.get("deactivate")
    if not isinstance(raw, Mapping):
        return None
    cost = raw.get("cost")
    if cost not in ACTIVATION_COSTS:
        return None
    return {"cost": str(cost)}


def activation_condition_is_active(
    conditions: Any, item_ref: Any, declaration: Mapping[str, Any] | None,
    *, instance_id: str = "",
) -> str:
    """The condition code this item currently sustains on its wearer, or ``""``.

    It must be the condition this item declared *and* the stored instance must
    name this item as its source (``item_ref``): ending someone else's
    Invisible (a Hide, a potion) with the ring's Bonus Action would be a free
    disengage from an unrelated effect.  Instance suffixes are dropped because
    the condition meta stores the base ref.

    A ``weapon_state`` effect (IT-26) sustains one state per weapon instance,
    stored under the addressed code ``weapon_state_<item>_<state>@<inst>``;
    without an ``instance_id`` that state cannot be told apart from a second
    copy of the same weapon, so the lookup fails closed.
    """

    if not isinstance(declaration, Mapping) or not isinstance(conditions, Mapping):
        return ""
    effect = declaration.get("effect")
    if not isinstance(effect, Mapping):
        return ""
    base_ref = str(item_ref or "").split("@", 1)[0]
    if not base_ref:
        return ""
    if effect.get("mode") == WEAPON_STATE_MODE:
        state = str(effect.get("state") or "")
        if not state or not instance_id:
            return ""
        from ..character.item_targets import target_for_instance
        from .weapon_riders import weapon_state_condition_code

        code = weapon_state_condition_code(base_ref, state, instance_id)
        meta = conditions.get(code)
        if not isinstance(meta, Mapping):
            return ""
        source_ref = str(meta.get("item_ref") or "").split("@", 1)[0]
        if source_ref != base_ref:
            return ""
        weapon_ref = meta.get("weapon_ref")
        if (
            isinstance(weapon_ref, str)
            and weapon_ref
            and weapon_ref != target_for_instance(base_ref, instance_id)
        ):
            return ""
        return code
    if effect.get("mode") != "condition":
        return ""
    code = str(effect.get("condition") or "")
    if not code:
        return ""
    meta = conditions.get(code)
    if not isinstance(meta, Mapping):
        return ""
    source_ref = str(meta.get("item_ref") or "").split("@", 1)[0]
    if not source_ref or source_ref != base_ref:
        return ""
    return code


def validate_worn_declaration(
    item: Mapping[str, Any], *, condition_ids: Iterable[str] | None = None,
    skill_ids: Iterable[str] | None = None,
    weapon_ids: Collection[str] | None = None,
) -> None:
    """Validate ``item.worn``; fail closed on anything the line cannot run.

    The vocabulary lives in ``items.worn`` next to the only consumer, so the
    loader and the runtime cannot drift about which modes exist.  The damage
    whitelist travels with that vocabulary; the condition whitelist does **not**
    -- it comes from the bundle's own combat catalog, because a pack that
    declares extra states must not have its items rejected by our built-in list.
    ``None`` means "the pack declares no states at all": nothing is rejected on
    that axis, which is the only choice that cannot fabricate a rule.  The same
    rule applies to ``skill:<id>`` advantage scopes against the pack's own
    skill catalog.
    """

    from .worn import (
        DAMAGE_TYPE_MODES, MAX_WORN_BONUS, MIN_WORN_BONUS, SPELL_BONUS_AXES,
        VALUE_MODES, WEAPON_ONLY_MODES, WORN_DAMAGE_TYPES,
        WORN_IGNORE_COVER_APPLIES_TO, WORN_IGNORE_COVER_LEVELS,
        WORN_MODE_KEYS, WORN_MODES, advantage_skill_id, is_advantage_scope,
        is_weapon_bonus_scope, normalise_ability_bonus,
        normalise_set_ability, normalise_worn_speed_grant,
        validate_armor_proficiency_row, weapon_scope_target,
    )

    if not isinstance(item, Mapping):
        raise ItemActivationError("item must be an object")
    if "worn" not in item:
        return
    rows = item["worn"]
    if not isinstance(rows, list):
        raise ItemActivationError("worn must be an array")
    item_type = str(item.get("item_type") or "")
    known_conditions = frozenset(condition_ids) if condition_ids is not None else None
    known_skills = frozenset(skill_ids) if skill_ids is not None else None
    known_weapons = frozenset(weapon_ids) if weapon_ids is not None else None
    # 重复判定按 ``(mode, 判别键)``：一件"免疫火与冰"的物品合法，一件写了两遍
    # 火焰抗性的物品是数据错误。
    seen: set[tuple[str, str]] = set()
    resistant_types: set[str] = set()
    immune_types: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ItemActivationError(f"worn[{index}] must be an object")
        mode = row.get("mode")
        if mode not in WORN_MODES:
            raise ItemActivationError(f"unknown worn mode: {mode!r}")
        unknown = sorted(set(row) - WORN_MODE_KEYS[mode])
        if unknown:
            raise ItemActivationError(f"unknown worn field: {unknown[0]}")
        if mode in VALUE_MODES:
            value = row.get("value")
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not MIN_WORN_BONUS <= value <= MAX_WORN_BONUS
            ):
                raise ItemActivationError("worn.value must be an integer between 1 and 3")
        if mode in WEAPON_ONLY_MODES:
            scope = row.get("applies_to")
            if not is_weapon_bonus_scope(scope):
                raise ItemActivationError(
                    "worn.applies_to must be this_weapon or weapon:<id>"
                )
            if scope == "this_weapon":
                # 法杖也能声明这件武器自己的加值：它原文是"可作为魔法长棍使用"，
                # 由 ``weapon_form`` 给出武器档案（见 ``validate_weapon_form_declaration``）。
                if item_type != "weapon" and not _has_weapon_form(item):
                    raise ItemActivationError(f"worn mode {mode} is only allowed on a weapon")
            else:
                target_weapon = weapon_scope_target(scope)
                if known_weapons is not None and target_weapon not in known_weapons:
                    raise ItemActivationError(f"unknown weapon: {target_weapon!r}")
        if mode == "weapon_proficiency":
            declared = row.get("weapons")
            if not isinstance(declared, list) or not declared:
                raise ItemActivationError("worn.weapons must be a non-empty array")
            seen_weapons: set[str] = set()
            for weapon_id in declared:
                if not isinstance(weapon_id, str) or not weapon_id:
                    raise ItemActivationError("worn.weapons must contain strings")
                if weapon_id in seen_weapons:
                    raise ItemActivationError(f"duplicate weapon: {weapon_id!r}")
                if not weapon_scope_target(f"weapon:{weapon_id}"):
                    raise ItemActivationError(f"unknown weapon: {weapon_id!r}")
                if known_weapons is not None and weapon_id not in known_weapons:
                    raise ItemActivationError(f"unknown weapon: {weapon_id!r}")
                seen_weapons.add(weapon_id)
        if mode == "speed_grant":
            # 速度类型授予与条件目录的 ``speed_grants`` 同一语法：speed 闭集，
            # feet / equal_to 二选一。边界与运行期共用 normalise，避免两处漂移。
            try:
                normalise_worn_speed_grant(row.get("speed"), row)
            except ValueError as exc:
                raise ItemActivationError(str(exc)) from None
        if mode in DAMAGE_TYPE_MODES:
            kind = row.get("damage_type")
            if not isinstance(kind, str) or kind not in WORN_DAMAGE_TYPES:
                raise ItemActivationError(f"unknown damage type: {kind!r}")
            (immune_types if mode == "immunity" else resistant_types).add(kind)
            key = (str(mode), kind)
        elif mode == "condition_immunity":
            declared = row.get("conditions")
            if not isinstance(declared, list) or not declared:
                raise ItemActivationError("worn.conditions must be a non-empty array")
            for code in declared:
                if not isinstance(code, str) or not code:
                    raise ItemActivationError("worn.conditions must contain strings")
                if known_conditions is not None and code not in known_conditions:
                    raise ItemActivationError(f"unknown condition: {code!r}")
                key = (str(mode), code)
                if key in seen:
                    raise ItemActivationError(f"duplicate worn mode: {mode} {code}")
                seen.add(key)
            continue
        elif mode == "set_ability":
            # ``score`` 是属性**值**，不是加值：1..30 而不是 1..3。边界与限时
            # 属性设定共用 ``normalise_set_ability``，两处不能各写一份。
            try:
                ability, _score = normalise_set_ability(
                    row.get("ability"), row.get("score"), where="worn",
                )
            except ValueError as exc:
                raise ItemActivationError(str(exc)) from None
            # 一件物品对同一属性设定两次是数据错误；不同属性（力 19 + 敏 19）
            # 是合法的，所以判别键必须带属性名。
            key = (str(mode), ability)
        elif mode == "ability_bonus":
            # 加值与上限都是 1..30 且必填；边界与运行期共用 normalise。
            try:
                ability, _bonus = normalise_ability_bonus(
                    row.get("ability"), row.get("value"),
                    row.get("maximum"), where="worn",
                )
            except ValueError as exc:
                raise ItemActivationError(str(exc)) from None
            # 同一属性只能声明一条加值；不同属性（体 +2 与敏 +1）可共存。
            key = (str(mode), ability)
        elif mode == "spell_bonus":
            # 两轴都是加值域 0..3：0 表示"这根轴不加"，不是缺省写法。
            amounts = {}
            for axis in SPELL_BONUS_AXES:
                amount = row.get(axis)
                if (
                    isinstance(amount, bool)
                    or not isinstance(amount, int)
                    or not 0 <= amount <= MAX_WORN_BONUS
                ):
                    raise ItemActivationError(
                        f"worn.{axis} must be an integer between 0 and 3"
                    )
                amounts[axis] = amount
            if not any(amounts.values()):
                # 两轴都 0 = 写了等于没写。加载期拒绝，比"能加载、永远不生效"好查。
                raise ItemActivationError("worn.spell_bonus declares no bonus")
            # 两轴必须写在同一行里，所以一件物品只能有一条：判别键不带轴。
            key = (str(mode), "")
        elif mode == "advantage":
            scope = row.get("scope")
            if not isinstance(scope, str) or not is_advantage_scope(scope):
                raise ItemActivationError(
                    "worn.scope must be initiative, spell_save, skill:<skill_id> "
                    "or skill:<skill_id>:<qualifier>"
                )
            skill_id = advantage_skill_id(scope)
            if (
                skill_id
                and known_skills is not None
                and skill_id not in known_skills
            ):
                raise ItemActivationError(f"unknown skill: {skill_id!r}")
            # 同一作用域只写一次；不同作用域（技能 + 先攻）可同时声明。
            key = (str(mode), scope)
        elif mode == "weapon_proficiency":
            # 一件物品一条即可带全部武器；重复声明是数据错误。
            key = (str(mode), "")
        elif mode == "ability_check_bonus":
            value = row.get("value")
            if (
                isinstance(value, bool) or not isinstance(value, int)
                or not MIN_WORN_BONUS <= value <= MAX_WORN_BONUS
            ):
                raise ItemActivationError(
                    "worn.ability_check_bonus value must be an integer "
                    "between 1 and 3"
                )
            key = (str(mode), "")
        elif mode == "ignore_cover":
            applies_to = row.get("applies_to")
            if applies_to not in WORN_IGNORE_COVER_APPLIES_TO:
                raise ItemActivationError(
                    "worn.ignore_cover applies_to must be spell_attack"
                )
            level = row.get("value")
            if not isinstance(level, str) or level not in WORN_IGNORE_COVER_LEVELS:
                raise ItemActivationError(
                    "worn.ignore_cover value must be half"
                )
            key = (str(mode), f"{applies_to}:{level}")
        elif mode == "armor_proficiency":
            validate_armor_proficiency_row(item, item_type)
            key = (str(mode), "")
        elif mode == "unarmored_ac_bonus":
            amount = row.get("value")
            if (
                isinstance(amount, bool) or not isinstance(amount, int)
                or not MIN_WORN_BONUS <= amount <= MAX_WORN_BONUS
            ):
                raise ItemActivationError(
                    "worn.unarmored_ac_bonus value must be an integer between 1 and 3"
                )
            if item_type in {"armor", "shield"}:
                raise ItemActivationError(
                    "worn.unarmored_ac_bonus is only allowed on non-armor items"
                )
            key = (str(mode), "")
        elif mode == "speed_grant":
            # 同一速度类型只能授予一次；飞行与游泳可同时写。
            key = (str(mode), str(row.get("speed")))
        else:
            # 武器加值按 applies_to 判重：``this_weapon`` 与不同
            # ``weapon:<id>`` 可共存，同一作用域写两遍拒绝。
            scope = row.get("applies_to") if mode in WEAPON_ONLY_MODES else ""
            key = (str(mode), str(scope or ""))
        if key in seen:
            raise ItemActivationError(f"duplicate worn mode: {mode} {key[1]}".strip())
        seen.add(key)
    # 同一类型既抗性又免疫是数据错误：免疫已经覆盖抗性，多写的一条会被静默
    # 忽略（判定顺序让免疫先赢），静默比红着拒绝更糟。
    both = sorted(resistant_types & immune_types)
    if both:
        raise ItemActivationError(f"worn declares resistance and immunity for {both[0]}")


def validate_enchantment_layer_declaration(
    item: Mapping[str, Any], *, armor_ids: Collection[str] | None = None,
) -> None:
    """A generic enchantment layer names its base kind and no base-item fields.

    Shape errors fail for every bundle: a layer whose ``item_type`` disagrees
    with ``base_kind`` could never resolve, and a layer that restates base
    stats would silently fight the merge in ``items.composition.resolve_item``.
    """

    from .composition import BASE_KINDS, BASE_OWNED_FIELDS
    from .composition import validate_armor_overrides_declaration

    if "base_kind" not in item:
        validate_armor_overrides_declaration(item, armor_ids=armor_ids)
        return

    kind = item["base_kind"]
    if not isinstance(kind, str) or kind not in BASE_KINDS:
        raise ItemActivationError("base_kind must be armor or weapon")
    if str(item.get("item_type") or "") != kind:
        raise ItemActivationError("enchantment layer item_type must match base_kind")
    forbidden = sorted(set(item) & BASE_OWNED_FIELDS)
    if forbidden:
        raise ItemActivationError(
            f"enchantment layer must not declare base item field: {forbidden[0]}"
        )
    validate_armor_overrides_declaration(item, armor_ids=armor_ids)


def _has_weapon_form(item: Mapping[str, Any]) -> bool:
    """Whether the item declares the weapon profile it is wielded as."""

    form = item.get("weapon_form")
    return isinstance(form, str) and bool(form)


def validate_weapon_form_declaration(
    item: Mapping[str, Any], *, weapon_ids: Collection[str] | None = None,
) -> None:
    """Validate optional ``item.weapon_form``: the catalog weapon it is wielded as.

    A magic staff says "can be wielded as a magic Quarterstaff"; the combat
    catalog has no profile under the staff's own id, so the item names the
    weapon whose profile it borrows.  The field is a shape error wherever it
    is written wrong; ``weapon_ids`` is the bundle's own combat weapon table
    (``None`` when the bundle exposes none, in which case only the shape is
    checked).  An item that already has its own profile must not declare a
    second one, and an enchantment layer inherits its base weapon's profile.
    """

    from .worn import WEAPON_FORM_ITEM_TYPES

    if "weapon_form" not in item:
        return
    form = item["weapon_form"]
    if not isinstance(form, str) or not form:
        raise ItemActivationError("weapon_form must be a non-empty string")
    item_type = str(item.get("item_type") or "")
    if item_type not in WEAPON_FORM_ITEM_TYPES:
        raise ItemActivationError(
            f"weapon_form is not allowed on item_type {item_type!r}"
        )
    if "base_kind" in item:
        raise ItemActivationError("weapon_form is not allowed on an enchantment layer")
    if weapon_ids is not None:
        if str(item.get("id") or "") in weapon_ids:
            raise ItemActivationError(
                "weapon_form is not allowed on an item with its own weapon profile"
            )
        if form not in weapon_ids:
            raise ItemActivationError(f"unknown weapon_form: {form!r}")


def validate_weight_declaration(item: Mapping[str, Any]) -> None:
    """Validate optional ``item.weight_lb``: pounds per single unit.

    ``weight_lb`` is the weight of one unit of the stack (one arrow, one
    sword, one whole pack), never the weight of the quantity an equipment
    grant happens to hand out.  A non-negative finite number with at most six
    decimal places is legal; ``0`` is an explicit weightless item.  Absence
    means unknown, not zero.  Shape errors are refused for every bundle; an
    enchantment layer may not declare its own weight because it inherits the
    base item's weight.
    """

    value = item.get("weight_lb") if "weight_lb" in item else None
    if value is None:
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ItemActivationError(
            "weight_lb must be a non-negative number with at most 6 decimal places"
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise ItemActivationError("weight_lb must be a finite number")
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise ItemActivationError("weight_lb must be a decimal number") from exc
    if amount < 0:
        raise ItemActivationError("weight_lb must not be negative")
    exponent = amount.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -6:
        raise ItemActivationError("weight_lb must have at most 6 decimal places")


def validate_ac_bonus_declaration(item: Mapping[str, Any]) -> None:
    """``item.ac_bonus`` 只对"本身有 AC 概念"的物品类型合法。

    这条校验 IT-1 未决 5 就记下了：``ac_bonus`` 走 ``derive_armor_class``，
    那里按 ``item_type`` 决定要不要取值，所以一件武器写了 ``ac_bonus`` 会被
    静默忽略——数据合法、加载通过、永远不生效。加载期拒绝才是能查的那种失败。

    ``ring`` / ``wondrous`` 在本片之前也是"写了不生效"的一类（派生里没有
    分支），IT-2 补上了累加，因此它们进了允许集合；``staff`` 同理由 IT-15
    补上（Staff of Power 的持握 +2 AC）。
    """

    from .worn import ARMOR_BONUS_ITEM_TYPES

    if "ac_bonus" not in item:
        return
    value = item["ac_bonus"]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ItemActivationError("ac_bonus must be a non-negative integer")
    item_type = str(item.get("item_type") or "")
    if item_type not in ARMOR_BONUS_ITEM_TYPES:
        raise ItemActivationError(f"ac_bonus is not allowed on item_type {item_type!r}")


#: ``srd_scope`` 的引用格式：``srd-5.2.1:p<页码>:<slug>[:<slug>...]``，
#: 与仓库既有 ``source_ref`` 的 ``srd-5.2.1:p91:equipment`` 同构，魔法物品用
#: ``srd-5.2.1:p210:magic-item:9``。它只声明"这条内容在 SRD 5.2.1 的哪一页"，
#: 真实来源书仍由 ``source_ref`` 表达（例如 ``dmg-2024:treasure:...``）。
SRD_SCOPE_RE = re.compile(
    r"^srd-5\.2\.1:p[1-9]\d{0,3}:[a-z0-9][a-z0-9-]*(?::[a-z0-9][a-z0-9-]*)*$"
)
#: 引用 SRD 范围之外的真实来源书前缀：这些内容若放进 SRD 内容包，必须用
#: ``srd_scope`` 说明它在 SRD 5.2.1 的出处（双语义：来源书 + SRD 范围）。
_BOOK_SOURCE_PREFIXES = ("dmg-2024:", "phb-2024:")
PRIMARY_SRD_CONTENT_PACK = "srd-5.2.1"


def validate_srd_scope_declaration(item: Mapping[str, Any]) -> None:
    """Validate ``item.srd_scope`` **if it is present**.

    Shape errors fail for every bundle; "is it required" is a completeness
    policy and lives in :func:`validate_item_completeness`.  The key must not
    end in ``_ref``: the bundle loader treats every other ``*_ref`` as an
    internal entity reference, which would make an SRD citation unloadable.
    """

    if "srd_scope" not in item:
        return
    value = item["srd_scope"]
    if not isinstance(value, str) or SRD_SCOPE_RE.fullmatch(value) is None:
        raise ItemActivationError(
            "srd_scope must be an SRD 5.2.1 citation like srd-5.2.1:p210:magic-item:9"
        )


def validate_rarity_declaration(item: Mapping[str, Any]) -> None:
    """Validate ``item.rarity`` **if it is present**.

    A typo in a declaration that *is* written fails here rather than in a UI
    filter three layers away.  Whether an item must *have* one is the bundle's
    policy and lives in :func:`validate_item_completeness`, which is the only
    place that sees the bundle identity.
    """

    from .worn import ITEM_RARITIES

    if "rarity" not in item:
        return
    rarity = item["rarity"]
    if not isinstance(rarity, str) or rarity not in ITEM_RARITIES:
        raise ItemActivationError(f"unknown item rarity: {rarity!r}")


#: 第一方内容包（``core:dnd2024-srd`` 等）的 ``bundle_id`` 前缀。内置包必须
#: 写全声明，外部包允许省略、按 warning 处理（§5.4）。
_INTERNAL_BUNDLE_PREFIX = "core:"


def _is_internal_bundle(bundle: Any) -> bool:
    """Whether the bundle is a first-party pack (strict completeness policy)."""

    manifest = getattr(bundle, "manifest", None)
    bundle_id = str(getattr(manifest, "bundle_id", "") or "")
    return bundle_id.startswith(_INTERNAL_BUNDLE_PREFIX)


def validate_item_completeness(item: Mapping[str, Any], *, strict: bool) -> None:
    """Enforce the §5.4 completeness policy for one item.

    A first-party bundle must declare ``rarity`` on every item, and every magic
    item (``rarity != "none"``) must also declare how it works: a non-empty
    ``worn`` list, an ``activation`` block, the legacy top-level ``ac_bonus``
    channel, a ``permanent_effect`` block (the study-gated manuals/tomes), or
    ``automation_level: "reference"``.  ``guided`` items must say
    who handles the remainder in ``guided_choice``; the field is refused on any
    other tier because a stale note lies about what the engine does.

    Shape errors always raise, whoever shipped the bundle.  A missing
    declaration on an external bundle is logged as a warning instead, so a
    third-party pack that predates this policy stays loadable.
    """

    item_id = str(item.get("id") or "<unknown>")
    validate_rarity_declaration(item)
    problems: list[str] = []
    if "rarity" not in item:
        problems.append("missing rarity")
    source_ref = str(item.get("source_ref") or "")
    if (
        str(item.get("content_pack") or "") == PRIMARY_SRD_CONTENT_PACK
        and source_ref.startswith(_BOOK_SOURCE_PREFIXES)
        and "srd_scope" not in item
    ):
        # 真实来源是 DMG/PHB 的条目放进 SRD 内容包，却没说它在 SRD 5.2.1 的
        # 哪一页：两种语义缺一种，玩家无法核对"这条到底在不在 SRD 范围内"。
        problems.append("missing srd_scope for SRD-scoped content")
    automation = str(item.get("automation_level") or "")
    rarity = item.get("rarity")
    if isinstance(rarity, str) and rarity != "none":
        has_channel = (
            bool(item.get("worn"))
            or item.get("activation") is not None
            or "ac_bonus" in item
            or item.get("permanent_effect") is not None
            or item.get("weapon_riders") is not None
            or item.get("armor_overrides") is not None
            or automation == "reference"
        )
        if not has_channel:
            problems.append(
                "magic item declares no worn, activation, ac_bonus, "
                "permanent_effect, weapon_riders, or reference"
            )
    if automation == "guided":
        if "guided_choice" not in item:
            problems.append("guided item is missing guided_choice")
        elif not isinstance(item["guided_choice"], str) or not item["guided_choice"].strip():
            raise ItemActivationError(
                f"item {item_id} guided_choice must be a non-empty string"
            )
    elif "guided_choice" in item:
        raise ItemActivationError(
            f"item {item_id} declares guided_choice without automation_level guided"
        )
    if not problems:
        return
    message = f"item {item_id} " + "; ".join(problems)
    if strict:
        raise ItemActivationError(message)
    logger.warning("D&D2024 item completeness warning: %s", message)


def validate_item_declarations(bundle: Any) -> None:
    """Validate every bundled item's activation-related declarations.

    This is the ruleset-owned load boundary used by the D&D runtime and the
    combat catalog.  Declarations that cannot form a legal charge lifecycle
    fail here instead of surfacing on first activation or rest.
    """

    from .charges import ChargesError, recharge_upper_bound, validate_charges_declaration
    from .charges import validate_destroy_declaration, validate_recharge_declaration
    from .permanent import validate_permanent_effect_declaration
    from .weapon_riders import validate_weapon_riders_declaration
    from ..character.attunement import validate_item_declaration as _validate_attunement_declaration

    # 条件白名单来自内容包自己的战斗目录：包声明了哪些状态，就以哪些为准。
    # 读不到（没写 conditions 段、或替身 bundle 不实现该 kind）就是 ``None``，
    # 那一轴不校验——不能用"我们内置表里没有"去否决别人的物品。
    condition_ids: list[str] | None = None
    # 法术**名**来自内容包自己的法术目录（``spell_catalog``）：写错一个 id 是
    # 加载期就该拒绝的声明。这里**故意不查** ``spell_effects``——战斗目录允许是
    # 部分表（大量用例用 ``catalog_bundle`` 只塞一条效应），拿部分表去判"这个
    # 法术有没有机制"会把合法物品判死；"有没有机制"留给真正的结算入口判（战斗
    # 校验与动作坞都带完整表，拒绝时给的是可读消息，不是下标 KeyError）。
    spell_ids: set[str] | None = None
    spell_levels: dict[str, int] | None = None
    # ``weapon_form`` 引用的武器 id 同样来自内容包自己的战斗目录；读不到表
    # （替身 bundle 没写 ``weapons`` 段）就是 ``None``，只查形状。
    weapon_ids: set[str] | None = None
    try:
        catalog = bundle.get("combat_catalog", "srd_combat_core")
        spell_catalog = bundle.get("spell_catalog", "srd_spells")
    except Exception:  # pragma: no cover - 只有残缺的 bundle 替身会走到
        catalog = spell_catalog = None
    if isinstance(catalog, Mapping):
        declared = catalog.get("conditions")
        if isinstance(declared, Mapping):
            condition_ids = [str(code) for code in declared]
        declared_weapons = catalog.get("weapons")
        if isinstance(declared_weapons, Mapping):
            weapon_ids = {str(key) for key in declared_weapons}
    rows = spell_catalog.get("spells") if isinstance(spell_catalog, Mapping) else None
    if isinstance(rows, list):
        spell_ids = {
            str(row["id"]) for row in rows
            if isinstance(row, Mapping) and isinstance(row.get("id"), str)
        }
        spell_levels = {
            str(row["id"]): int(row.get("level") or 0) for row in rows
            if isinstance(row, Mapping) and isinstance(row.get("id"), str)
        }

    strict = _is_internal_bundle(bundle)
    items = bundle.list("item")
    item_ids = {
        str(row["id"]) for row in items
        if isinstance(row, Mapping) and isinstance(row.get("id"), str)
    } or None
    armor_ids = {
        str(row["id"]) for row in items
        if isinstance(row, Mapping)
        and row.get("item_type") == "armor"
        and "base_kind" not in row
        and isinstance(row.get("id"), str)
    } or None
    class_ids = {
        str(row["id"]) for row in bundle.list("class")
        if isinstance(row, Mapping) and isinstance(row.get("id"), str)
    } or None
    species_ids = {
        str(row["id"]) for row in bundle.list("species")
        if isinstance(row, Mapping) and isinstance(row.get("id"), str)
    } or None
    skill_ids = {
        str(row["id"]) for row in bundle.list("skill")
        if isinstance(row, Mapping) and isinstance(row.get("id"), str)
    } or None
    for item in items:
        if not isinstance(item, Mapping):
            raise ItemActivationError("item must be an object")
        item_id = str(item.get("id") or "<unknown>")
        activation = validate_activation_declaration(
            item, spell_ids=spell_ids, spell_levels=spell_levels,
            condition_ids=condition_ids,
        )
        _validate_attunement_declaration(
            item, class_ids=class_ids, species_ids=species_ids, item_ids=item_ids,
        )
        validate_consumable_declaration(item)
        # 武器形态先校验：``worn`` 的 this_weapon 加值允许挂在声明了
        # ``weapon_form`` 的法杖上，形状错误要先给出字段名而不是"只许武器"。
        validate_weapon_form_declaration(item, weapon_ids=weapon_ids)
        # 穿戴效果是纯投影：形状写错必须在这里失败，不能等到第一次攻击。
        validate_worn_declaration(
            item, condition_ids=condition_ids, skill_ids=skill_ids,
            weapon_ids=weapon_ids,
        )
        validate_weapon_riders_declaration(item, condition_ids=condition_ids)
        # IT-1 未决 5：``ac_bonus`` 走派生，写错类型会被静默忽略。
        validate_ac_bonus_declaration(item)
        validate_weight_declaration(item)
        validate_enchantment_layer_declaration(item, armor_ids=armor_ids)
        validate_permanent_effect_declaration(item)
        validate_srd_scope_declaration(item)
        validate_item_completeness(item, strict=strict)
        maximum = validate_charges_declaration(item)
        recharge = validate_recharge_declaration(item)
        if recharge is not None and recharge["on"] != "none" and maximum is None:
            raise ChargesError(f"item {item_id} declares recharge without charges")
        if recharge is not None and maximum is not None:
            # 恢复量的上界不得超过池子：`1d6+4` 写在 4 充能的物品上不是"慷慨"，
            # 是一条在桌上不可能发生的声明。运行期会 `min(maximum, ...)` 把越界
            # 部分悄悄吃掉，于是数据错到"每次长休都满"也永远不报。
            upper = recharge_upper_bound(recharge)
            if upper is not None and upper > maximum:
                raise ChargesError(
                    f"item {item_id} recharges more charges than it can hold"
                )
        # 销毁判定只在「激活恰好耗尽充能」时触发：没有充能的声明永远不会生效，
        # 写错的声明也必须在加载时拒绝，而不是等到激活时才抛出。
        if validate_destroy_declaration(item) is not None and maximum is None:
            raise ChargesError(f"item {item_id} declares destroy_on_empty without charges")
        if activation is not None:
            costs = _declared_charge_costs(activation)
            if any(costs) and maximum is None:
                raise ChargesError(
                    f"item {item_id} declares activation charge_cost without charges"
                )
            if maximum is not None and not any(costs):
                raise ChargesError(
                    f"item {item_id} declares charges without activation charge_cost"
                )
            if maximum is not None and costs and max(costs) > maximum:
                # 一条永远付不起的条目：数据合法、运行时永远"充能不足"，比红着
                # 拒绝更难查。
                raise ChargesError(
                    f"item {item_id} declares a spell costing more charges than it holds"
                )


def _declared_charge_costs(activation: Mapping[str, Any]) -> list[int]:
    """Every charge price this activation can ask for (0 = at will)."""

    spells = activation.get("spells")
    if isinstance(spells, list):
        return [int(row.get("charge_cost") or 0) for row in spells]
    declared = activation.get("charge_cost")
    return [] if declared is None else [int(declared)]


def build_item_healing_event(
    *,
    item_ref: str,
    target_id: str,
    rolls: list[int],
    healing: int,
    hp_before: int,
    hp_max: int,
    blocked_by: str | None = None,
) -> dict[str, Any]:
    """Build the shared item-healing event for combat and exploration."""

    blocked = blocked_by is not None
    hp_after = hp_before if blocked else min(hp_max, hp_before + healing)
    # ``delta`` is the HP actually restored; the raw roll stays in ``rolls`` so
    # an over-heal on a near-full target is still auditable.
    amount = 0 if blocked else max(0, hp_after - hp_before)
    event: dict[str, Any] = {
        "type": "resource.changed",
        "resource": "hp",
        "target_id": target_id,
        "delta": amount,
        "amount": amount,
        "healing": True,
        "rolls": list(rolls),
        "item_ref": item_ref,
        "heal_before": hp_before,
        "heal_after": hp_after,
        "hp_after": hp_after,
    }
    if blocked:
        event["blocked_by"] = blocked_by
    return event


def build_item_temp_hp_event(
    *, item_ref: str, target_id: str, amount: int, source_actor_id: str,
) -> dict[str, Any]:
    """Build the shared item temporary-HP event for combat and exploration.

    ``delta`` and ``amount`` carry the same number, the way the spell and
    feature versions already do (``spell_resolution`` / ``hit_resolution``):
    two reducers read different keys, and equal values mean either one gets the
    right number regardless of order.  Nothing is rolled here, so ``rolls`` is
    an empty list rather than an absent key -- a reader should not have to
    branch on ``in``.
    """

    return {
        "type": "resource.changed",
        "resource": "temp_hp",
        "target_id": target_id,
        "delta": amount,
        "amount": amount,
        "rolls": [],
        "source_actor_id": source_actor_id,
        "item_ref": item_ref,
    }


def build_item_resistance_event(
    *,
    item_ref: str,
    target_id: str,
    damage_type: str,
    minutes: int,
    now_minute: int,
    source_actor_id: str,
) -> dict[str, Any]:
    """Build the shared item timed-resistance event for combat and exploration.

    这条事件落在**条件**通道上，不是因为抗性是状态，而是因为
    ``hit_resolution._resist_damage`` 已经读条件 meta 的 ``resist_damage_types``：
    加第六个抗性来源会打破"只减半一次"的单点判定，而写 meta 不需要改消费方
    任何一行。

    四个被写进 meta 的事实，各有原因：

    * ``condition`` 带类型（``resistance_fire``）：条件表按码键控，火抗与冰抗
      必须能共存；同一码再施加一次就是刷新时长，这正好是"再喝一瓶不叠加"。
    * ``resist_damage_types`` 是**列表**：消费者 ``set(...)`` 读它，多类型抗性
      （"除力场外全部"）走的就是同一个键。``damage_type == "all"`` 时不写这个
      键而写 ``resist_all_except: []``——同一消费方早已实现的"全部除某些"
      写法，空列表就是"全部"，不会随伤害类型表增长而漏掉新类型。
    * ``expires_at_minute`` 是**绝对分钟**（世界时钟）：写成相对时长的话，
      "从哪一刻开始算"会变成第二个问题，而到期清扫只想要一个数。
    * 不写 ``turns_remaining``：那是回合计数器，1 小时不该有回合数
      （``stamp_persistent_effect`` 只对 ≤1 分钟写它）。
    """

    event: dict[str, Any] = {
        "type": "condition.applied",
        "target_id": target_id,
        "condition": f"resistance_{damage_type}",
        "duration_minutes": minutes,
        "expires_at_minute": now_minute + minutes,
    }
    if damage_type == "all":
        event["resist_all_except"] = []
    else:
        event["resist_damage_types"] = [damage_type]
    event["source_actor_id"] = source_actor_id
    event["item_ref"] = item_ref
    return event


def build_item_condition_event(
    *,
    item_ref: str,
    target_id: str,
    condition: str,
    minutes: int | None,
    now_minute: int,
    source_actor_id: str,
    ends_on: Iterable[str] = (),
    while_worn: bool = False,
) -> dict[str, Any]:
    """Build the shared item timed-condition event for combat and exploration.

    与限时抗性同一条条件通道：``condition`` 是目录里的状态码（``invisible``）。
    ``duration_minutes`` 给出世界时钟到期；``while_worn`` 让"不再穿戴"成为
    第二个结束条件；``ends_on`` 复用 ``_spell_end_trigger_events`` 已读的提前
    结束触发词。三种事实各自可选，但加载期已保证至少存在一种结束方式——没有
    结束方式的状态会永久留在角色卡上。
    """

    event: dict[str, Any] = {
        "type": "condition.applied",
        "target_id": target_id,
        "condition": condition,
    }
    if minutes is not None:
        event["duration_minutes"] = minutes
        event["expires_at_minute"] = now_minute + minutes
    triggers = list(ends_on)
    if triggers:
        event["ends_on"] = triggers
    if while_worn:
        event["while_worn"] = True
    event["source_actor_id"] = source_actor_id
    event["item_ref"] = item_ref
    return event


def build_item_weapon_state_event(
    *,
    item_ref: str,
    instance_id: str,
    state: str,
    minutes: int | None,
    now_minute: int,
    target_id: str,
    source_actor_id: str,
    ends_on: Iterable[str] = (),
    bright_light_radius: int | None = None,
    dim_light_beyond: int | None = None,
) -> dict[str, Any]:
    """Build the shared weapon-state activation event for combat and exploration.

    与限时条件同一条条件通道：合成条件码带物品、状态与实例
    （``weapon_state_<item>_<state>@<instance>``），meta 里写 ``weapon_state``
    与寻址 ``weapon_ref``，让 ``weapon_riders`` 的门控与命中消耗只认这一把
    武器实例；``duration_minutes`` / ``ends_on`` 各自可选但加载期保证至少
    一种结束方式。``turns_remaining`` 由调用方（``_with_combat_duration``）
    对 ≤1 分钟的效果补齐，与同族限时效果共用一条路径。
    """

    from ..character.item_targets import target_for_instance
    from .weapon_riders import weapon_state_condition_code

    event: dict[str, Any] = {
        "type": "condition.applied",
        "target_id": target_id,
        "condition": weapon_state_condition_code(item_ref, state, instance_id),
    }
    if minutes is not None:
        event["duration_minutes"] = minutes
        event["expires_at_minute"] = now_minute + minutes
    triggers = list(ends_on)
    if triggers:
        event["ends_on"] = triggers
    event["weapon_state"] = state
    event["item_ref"] = item_ref
    event["instance_id"] = instance_id
    event["weapon_ref"] = target_for_instance(item_ref, instance_id)
    if bright_light_radius is not None:
        event["bright_light_radius"] = int(bright_light_radius)
    if dim_light_beyond is not None:
        event["dim_light_beyond"] = int(dim_light_beyond)
    event["source_actor_id"] = source_actor_id
    return event


def build_item_deactivation_events(
    *,
    actor: Mapping[str, Any],
    item_ref: str,
    instance_id: str,
    declaration: Mapping[str, Any] | None,
    actor_id: str,
) -> list[dict[str, Any]] | None:
    """Events for an item's declared ``deactivate`` action, else ``None``.

    An item whose declaration offers a re-hide action (the Ring of Invisibility)
    spends the ``deactivate`` cost slot and ends only the condition this very
    item sustains on its holder; it spends no charge, consumes no copy and
    applies no effect again.  When the declaration offers no deactivate action
    or the holder is not under this item's condition, the caller continues with
    the ordinary activation path.
    """

    deactivate = activation_deactivate_declaration(declaration)
    if deactivate is None:
        return None
    active_condition = activation_condition_is_active(
        actor.get("conditions"), item_ref, declaration,
        instance_id=instance_id,
    )
    if not active_condition:
        return None
    cost = str(deactivate["cost"])
    return [
        {
            "type": "dnd2024.action.spent", "actor_id": actor_id,
            "resource": cost, "amount": 1,
        },
        {
            "type": "condition.removed", "target_id": actor_id,
            "condition": active_condition, "reason": "item deactivated",
        },
        {
            "type": "dnd2024.item.activated", "actor_id": actor_id,
            "item_ref": item_ref, "instance_id": instance_id,
            "target_id": actor_id, "cost": cost,
        },
    ]


def build_item_set_ability_event(
    *,
    item_ref: str,
    target_id: str,
    ability: str,
    score: int,
    minutes: int,
    now_minute: int,
    source_actor_id: str,
) -> dict[str, Any]:
    """Build the shared timed-ability event for combat and exploration.

    与限时抗性同一条条件通道：``condition`` 是携带 meta 的载体（属性设定不是
    战斗目录里的状态，所以不走 ``condition`` mode 的目录校验）。条件码带属性
    与分值（``set_ability_str_25``），让不同分档可共存、由 ``effective_abilities``
    取高；同码再施加一次就是刷新时长（同分值再喝一瓶不叠加）。meta 上的
    ``set_ability`` 是视图与对账器唯一读取的键。
    """

    return {
        "type": "condition.applied",
        "target_id": target_id,
        "condition": f"set_ability_{ability}_{score}",
        "duration_minutes": minutes,
        "expires_at_minute": now_minute + minutes,
        "set_ability": {ability: score},
        "source_actor_id": source_actor_id,
        "item_ref": item_ref,
    }


def validate_activation_declaration(
    item: Mapping[str, Any], *, spell_ids: Iterable[str] | None = None,
    spell_levels: Mapping[str, int] | None = None,
    condition_ids: Iterable[str] | None = None,
) -> dict[str, Any] | None:
    """Validate ``item.activation`` and return a normalised copy.

    Items without an activation declaration return ``None``; every declared
    key is whitelisted so content errors fail closed instead of being ignored.
    Exactly one shape comes back: ``effect`` (one of healing / temp_hp /
    resistance / condition / set_ability) or ``spells`` (a list of castable
    spells), never both.

    ``condition_ids`` is the bundle's combat-catalog condition list: an
    ``effect.condition`` naming a state the pack does not define is a typo and
    fails at load.  ``None`` means "no catalog to check against" (partial test
    bundles), the same rule ``validate_worn_declaration`` uses.

    ``spell_ids`` is the bundle's spell catalog: an item naming a spell id the
    catalog does not list is a typo and fails at load.  ``spell_levels`` is the
    same catalog's level map, used only to reject a ``slot_level`` below the
    spell's own level.

    "这条法术现在有没有机制 / 能不能被物品放置"**不在这里判**：战斗目录允许是
    部分表（大量用例只塞一条效应），拿部分表判机制会把合法物品判死。那一轴由
    运行期入口（动作坞与战斗校验）拿完整表判，拒绝时给的是可读消息。
    """

    if not isinstance(item, Mapping):
        raise ItemActivationError("item must be an object")
    if "activation" not in item:
        return None
    declaration = item["activation"]
    if not isinstance(declaration, Mapping):
        raise ItemActivationError("activation must be an object")
    unknown = sorted(set(declaration) - _ACTIVATION_KEYS)
    if unknown:
        raise ItemActivationError(f"unknown activation field: {unknown[0]}")
    cost = declaration.get("cost")
    if cost not in ACTIVATION_COSTS:
        raise ItemActivationError("activation.cost must be action or bonus_action")
    effect = declaration.get("effect")
    spells = declaration.get("spells")
    if effect is not None and spells is not None:
        # 两个来源都会写事件（一条 resource.changed 或一条 spell.cast），读的一
        # 侧只能挑一个，另一个静默失效。
        raise ItemActivationError("activation declares effect and spells")
    deactivate_raw = declaration.get("deactivate")
    if deactivate_raw is not None and (
        spells is not None
        or not isinstance(effect, Mapping)
        or effect.get("mode") not in {"condition", WEAPON_STATE_MODE}
    ):
        # 只能结束同一份 effect 声明的状态；法术清单与其它 mode 没有"这个物品
        # 维持的状态"可结束。weapon_state 挂的同样是本物品发起的状态（IT-26）。
        raise ItemActivationError(
            "activation.deactivate requires a condition or weapon_state effect"
        )
    if spells is not None:
        return _normalise_spell_activation(
            declaration, cost, spells, spell_ids=spell_ids, spell_levels=spell_levels,
        )
    if "cast_fixed" in declaration:
        # 单效果物品没有 DC / 攻击加值，写了就是"读的一方要猜它管什么"。
        raise ItemActivationError("activation.cast_fixed requires spells")
    target = declaration.get("target")
    if target not in ACTIVATION_TARGETS:
        raise ItemActivationError("activation.target must be self, ally or creature")
    if deactivate_raw is not None:
        # 重新显形的是自己：目标轴不是自己能决定的就不是这条规则。
        if target != "self":
            raise ItemActivationError(
                "activation.deactivate requires target self"
            )
        if not isinstance(deactivate_raw, Mapping):
            raise ItemActivationError("activation.deactivate must be an object")
        unknown = sorted(set(deactivate_raw) - _DEACTIVATE_KEYS)
        if unknown:
            raise ItemActivationError(
                f"unknown activation.deactivate field: {unknown[0]}"
            )
        deactivate_cost = deactivate_raw.get("cost")
        if deactivate_cost not in ACTIVATION_COSTS:
            raise ItemActivationError(
                "activation.deactivate.cost must be action or bonus_action"
            )
    if not isinstance(effect, Mapping):
        raise ItemActivationError("activation.effect must be an object")
    unknown = sorted(set(effect) - _EFFECT_KEYS)
    if unknown:
        raise ItemActivationError(f"unknown activation.effect field: {unknown[0]}")
    mode = effect.get("mode")
    if not isinstance(mode, str) or mode not in ACTIVATION_EFFECT_MODES:
        raise ItemActivationError(
            "activation.effect.mode must be healing, temp_hp, resistance, condition, "
            "set_ability, weapon_state or save"
        )
    if target == "creature" and mode != "save":
        raise ItemActivationError(
            "activation.target creature is only allowed on a save effect"
        )
    payload_keys = frozenset(set(effect) - {"mode"})
    unknown = sorted(payload_keys - _EFFECT_MODE_KEYS[mode])
    if unknown:
        allowed = sorted(_EFFECT_MODE_KEYS[mode])
        raise ItemActivationError(
            f"unknown activation.effect field: {unknown[0]}; "
            "activation.effect must declare exactly the payload of its mode "
            f"{mode}: {allowed}"
        )
    if mode == "condition":
        code = effect.get("condition")
        if not isinstance(code, str) or not code:
            raise ItemActivationError(
                "activation.effect.condition must be a condition id"
            )
        if condition_ids is not None and code not in frozenset(condition_ids):
            raise ItemActivationError(f"unknown condition: {code!r}")
        minutes = effect.get("duration_minutes")
        if minutes is not None and (
            isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1
        ):
            raise ItemActivationError(
                "activation.effect.duration_minutes must be a positive integer"
            )
        while_worn = effect.get("while_worn")
        if while_worn is not None and while_worn is not True:
            raise ItemActivationError("activation.effect.while_worn must be true")
        if while_worn is True and bool(item.get("consumable")):
            raise ItemActivationError(
                "activation.effect.while_worn is only allowed on a worn item"
            )
        if minutes is None and while_worn is not True:
            raise ItemActivationError(
                "activation.effect must declare duration_minutes or while_worn"
            )
        ends_on = effect.get("ends_on")
        if ends_on is not None and (
            not isinstance(ends_on, list)
            or not ends_on
            or any(
                not isinstance(trigger, str) or trigger not in ACTIVATION_ENDS_ON
                for trigger in ends_on
            )
        ):
            raise ItemActivationError(
                "activation.effect.ends_on must list attack_roll, damage_dealt or spell_cast"
            )
        normalised = {"mode": "condition", "condition": code}
        if minutes is not None:
            normalised["duration_minutes"] = minutes
        if ends_on is not None:
            normalised["ends_on"] = list(dict.fromkeys(ends_on))
        if while_worn is True:
            normalised["while_worn"] = True
    elif mode == "save":
        from ..combat.catalog import DICE_RE, DAMAGE_TYPES

        normalised = validate_save_effect(
            effect, target=target, condition_ids=condition_ids,
            dice_re=DICE_RE, damage_types=DAMAGE_TYPES,
        )
    elif mode == "weapon_state":
        from .weapon_riders import WEAPON_STATE_ENDS_ON, WEAPON_STATE_NAME_RE

        state = effect.get("state")
        if not isinstance(state, str) or WEAPON_STATE_NAME_RE.fullmatch(state) is None:
            raise ItemActivationError(
                "activation.effect.state must be a weapon state id"
            )
        minutes = effect.get("duration_minutes")
        if minutes is not None and (
            isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1
        ):
            raise ItemActivationError(
                "activation.effect.duration_minutes must be a positive integer"
            )
        ends_on = effect.get("ends_on")
        if ends_on is not None and (
            not isinstance(ends_on, list)
            or not ends_on
            or any(
                not isinstance(trigger, str) or trigger not in WEAPON_STATE_ENDS_ON
                for trigger in ends_on
            )
        ):
            raise ItemActivationError(
                "activation.effect.ends_on must list hit, drop or stow"
            )
        if minutes is None and ends_on is None:
            raise ItemActivationError(
                "activation.effect must declare duration_minutes or ends_on"
            )
        for key in ("bright_light_radius", "dim_light_beyond"):
            radius = effect.get(key)
            if radius is None:
                continue
            if isinstance(radius, bool) or not isinstance(radius, int) or radius < 1:
                raise ItemActivationError(
                    f"activation.effect.{key} must be a positive integer"
                )
            if radius > WEAPON_STATE_LIGHT_MAX:
                raise ItemActivationError(
                    f"activation.effect.{key} must be at most "
                    f"{WEAPON_STATE_LIGHT_MAX}"
                )
        if (
            effect.get("dim_light_beyond") is not None
            and effect.get("bright_light_radius") is None
        ):
            raise ItemActivationError(
                "activation.effect.dim_light_beyond requires bright_light_radius"
            )
        if target != "self":
            raise ItemActivationError(
                "activation.effect.weapon_state requires target self"
            )
        item_type = str(item.get("item_type") or "")
        if item_type != "weapon" and not _has_weapon_form(item):
            raise ItemActivationError(
                "activation.effect.weapon_state is only allowed on a weapon"
            )
        if bool(item.get("consumable")):
            # weapon_state 恒要求穿戴，而 consumable 只从背包消耗：组合后
            # 加载通过却永远无法激活，与 while_worn 同口径在加载期拒绝。
            raise ItemActivationError(
                "activation.effect.weapon_state is not allowed on a "
                "consumable item"
            )
        normalised = {"mode": "weapon_state", "state": state}
        if minutes is not None:
            normalised["duration_minutes"] = minutes
        if ends_on is not None:
            normalised["ends_on"] = list(dict.fromkeys(ends_on))
        for key in ("bright_light_radius", "dim_light_beyond"):
            if effect.get(key) is not None:
                normalised[key] = int(effect[key])
    elif payload_keys != _EFFECT_PAYLOAD_KEYS[mode]:
        # 两轴同给、或 mode 与载荷对不上：两种都是"读的一方必须猜"的写法。
        raise ItemActivationError(
            "activation.effect must declare exactly the payload of its mode "
            f"{mode}: {sorted(_EFFECT_PAYLOAD_KEYS[mode])}"
        )
    elif mode == "healing":
        healing = effect.get("healing")
        from ..combat.catalog import DICE_RE

        if not isinstance(healing, str) or DICE_RE.fullmatch(healing) is None:
            raise ItemActivationError("activation.effect.healing must be a dice formula")
        normalised: dict[str, Any] = {"mode": "healing", "healing": healing}
    elif mode == "resistance":
        from ..combat.catalog import DAMAGE_TYPES

        damage_type = effect.get("resistance")
        if not isinstance(damage_type, str) or (
            damage_type not in DAMAGE_TYPES and damage_type != "all"
        ):
            raise ItemActivationError(
                "activation.effect.resistance must be a damage type or all"
            )
        minutes = effect.get("duration_minutes")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1:
            raise ItemActivationError(
                "activation.effect.duration_minutes must be a positive integer"
            )
        normalised = {
            "mode": "resistance",
            "resistance": damage_type,
            "duration_minutes": minutes,
        }
    elif mode == "set_ability":
        from .worn import normalise_set_ability

        try:
            ability, score = normalise_set_ability(
                effect.get("ability"), effect.get("score"),
                where="activation.effect",
            )
        except ValueError as exc:
            raise ItemActivationError(str(exc)) from None
        minutes = effect.get("duration_minutes")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 1:
            raise ItemActivationError(
                "activation.effect.duration_minutes must be a positive integer"
            )
        normalised = {
            "mode": "set_ability",
            "ability": ability,
            "score": score,
            "duration_minutes": minutes,
        }
    else:
        # 剩下的就是 temp_hp：mode 已在闭集里、载荷键也已按 mode 核对过，
        # 所以这里只做数值检查，不再问一次「是不是 temp_hp」——那句
        # ``mode == "temp_hp"`` 会被 mode 名棘轮记成表分派之外的又一处分派。
        # 临时生命值不是治疗：0 或负数不是"取消效果"的写法，是数据错误。
        grant = effect.get("temp_hp")
        if isinstance(grant, bool) or not isinstance(grant, int) or grant < 1:
            raise ItemActivationError(
                "activation.effect.temp_hp must be a positive integer"
            )
        normalised = {"mode": "temp_hp", "temp_hp": grant}
    charge_cost = declaration.get("charge_cost")
    if charge_cost is not None and (
        isinstance(charge_cost, bool)
        or not isinstance(charge_cost, int)
        or charge_cost < 1
    ):
        raise ItemActivationError("activation.charge_cost must be a positive integer")
    result: dict[str, Any] = {
        "cost": cost,
        "target": target,
        "effect": normalised,
        "charge_cost": charge_cost,
    }
    if deactivate_raw is not None:
        result["deactivate"] = {"cost": deactivate_raw["cost"]}
    return result


def normalise_cast_fixed(raw: Any) -> dict[str, int]:
    """Validate ``activation.cast_fixed`` (item-owned DC / attack bonus)."""

    if not isinstance(raw, Mapping):
        raise ItemActivationError("activation.cast_fixed must be an object")
    unknown = sorted(set(raw) - CAST_FIXED_KEYS)
    if unknown:
        raise ItemActivationError(f"unknown activation.cast_fixed field: {unknown[0]}")
    if not raw:
        raise ItemActivationError(
            "activation.cast_fixed must declare save_dc or attack_bonus"
        )
    normalised: dict[str, int] = {}
    for key, (low, high) in CAST_FIXED_BOUNDS.items():
        if key not in raw:
            continue
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ItemActivationError(
                f"activation.cast_fixed.{key} must be an integer from {low} to {high}"
            )
        normalised[key] = value
    return normalised


def _normalise_spell_activation(
    declaration: Mapping[str, Any], cost: str, spells: Any, *,
    spell_ids: Iterable[str] | None, spell_levels: Mapping[str, int] | None,
) -> dict[str, Any]:
    """The list shape: one price per spell, the reach comes from the spell.

    返回的 ``target`` 是 ``creature``，但它是**推导值不是声明值**——法杖上的
    ``dispel_magic`` 要敌人、``light`` 要触碰的人，一条 ``target`` 表达不了，
    所以物品数据里禁止写它（写了就拒绝），这里给一个"恒需选目标"的标记，让前端
    复用既有"要不要选目标"的判定。真正的射程校验由战斗校验按选中法术取。
    """

    from .activation_spells import normalise_spell_entries

    if "target" in declaration:
        raise ItemActivationError(
            "activation.target is decided by each spell, not by the item"
        )
    if "charge_cost" in declaration:
        raise ItemActivationError(
            "activation.charge_cost belongs to each spell entry"
        )
    entries = normalise_spell_entries(
        spells, spell_ids=spell_ids, spell_levels=spell_levels,
    )
    normalised: dict[str, Any] = {
        "cost": cost,
        "target": "creature",
        "spells": entries,
        "charge_cost": None,
    }
    if "cast_fixed" in declaration:
        normalised["cast_fixed"] = normalise_cast_fixed(declaration["cast_fixed"])
    return normalised
