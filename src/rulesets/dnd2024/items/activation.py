"""Declarations for mechanically activating a carried item."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

POTION_ITEM_TYPE = "potion"
ACTIVATION_COSTS = frozenset({"action", "bonus_action"})
#: ``creature`` 与 ``ally`` 不是同一个问题：前者问"任何生物"，后者问"你这一边
#: 的一个成员"。魔杖在 120 尺外打敌人，触碰治疗药水只够得着队友，两者的校验
#: 完全相反，所以不能用一个值表达。只有 ``spell`` mode 可以声明它——否则一瓶
#: 治疗药水也能声明 ``creature`` 把敌人治一遍。
ACTIVATION_TARGETS = frozenset({"self", "ally", "creature"})
_ACTIVATION_KEYS = frozenset({"cost", "target", "effect", "charge_cost"})
#: ``activation.effect`` 的轴：``healing`` 恢复 HP，``temp_hp`` 授予临时生命值，
#: ``resistance`` 抗一种伤害一段时间，``spell`` 让物品**代替角色施放一个法术**。
#: 同一件物品**不许**两个轴都给——两个来源都会写一条 ``resource.changed``，
#: 读的一侧只能挑一个，另一个静默失效（与 ``combat/effect_items.py`` 对法术
#: ``temp_hp`` 的「dice 或 flat 二选一」同一条纪律）。
ACTIVATION_EFFECT_MODES = frozenset({"healing", "temp_hp", "resistance", "spell"})
_EFFECT_KEYS = frozenset({
    "mode", "healing", "temp_hp", "resistance", "duration_minutes", "spell",
})
#: 每个 mode 的**载荷键闭集**。``resistance`` 是第一个两键的 mode：抗什么与抗
#: 多久必须一起给——只给一个，读的一方就得替数据编一个默认值，而"默认抗 1 小时"
#: 或"默认抗火焰"都不是数据里写过的事。``spell`` 反过来只有一个键：法术自带的
#: 环阶就是它被施放时的环阶（升环计价不在本片），多写一个 ``spell_level`` 就是
#: 一条"声明 3 环、只付 1 充能"的数据口子。键名是 ``spell`` 不是 ``spell_ref``：
#: 任何 ``<name>_ref`` 字段都会被 bundle 层当**实体引用**校验，而法术是目录条目
#: （``spell_catalog``）不是实体，写成 ``_ref`` 会让整包装载失败。
_EFFECT_PAYLOAD_KEYS: dict[str, frozenset[str]] = {
    "healing": frozenset({"healing"}),
    "temp_hp": frozenset({"temp_hp"}),
    "resistance": frozenset({"resistance", "duration_minutes"}),
    "spell": frozenset({"spell"}),
}
#: 需要**放置**的法术：区域/遮蔽区要一个原点，触发伤害要一次"打中了"的上游。
#: 物品激活两样都提供不了（合成出来的 intent 里没有 ``area_origin`` 也没有触发
#: 源），照做只会让区域落在施法者脚下——不是崩，是**静默错**，比崩更难查。
_ITEM_UNPLACEABLE_SPELL_MODES = frozenset({"area", "obscuring_zone", "triggered_damage"})


class ItemActivationError(ValueError):
    """Raised when an item activation declaration cannot be used."""


def validate_consumable_declaration(item: Mapping[str, Any]) -> bool:
    """Return whether activating the item consumes one carried copy."""

    if "consumable" not in item:
        return False
    value = item["consumable"]
    if not isinstance(value, bool):
        raise ItemActivationError("consumable must be a boolean")
    return value


def validate_worn_declaration(
    item: Mapping[str, Any], *, condition_ids: Iterable[str] | None = None,
) -> None:
    """Validate ``item.worn``; fail closed on anything the line cannot run.

    The vocabulary lives in ``items.worn`` next to the only consumer, so the
    loader and the runtime cannot drift about which modes exist.  The damage
    whitelist travels with that vocabulary; the condition whitelist does **not**
    -- it comes from the bundle's own combat catalog, because a pack that
    declares extra states must not have its items rejected by our built-in list.
    ``None`` means "the pack declares no states at all": nothing is rejected on
    that axis, which is the only choice that cannot fabricate a rule.
    """

    from .worn import (
        DAMAGE_TYPE_MODES, MAX_SET_ABILITY, MAX_WORN_BONUS, MIN_SET_ABILITY,
        MIN_WORN_BONUS, SPELL_BONUS_AXES, VALUE_MODES, WEAPON_ONLY_MODES,
        WORN_ABILITIES, WORN_APPLIES_TO, WORN_DAMAGE_TYPES, WORN_MODE_KEYS,
        WORN_MODES,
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
            if row.get("applies_to") not in WORN_APPLIES_TO:
                raise ItemActivationError("worn.applies_to must be this_weapon")
            if item_type != "weapon":
                raise ItemActivationError(f"worn mode {mode} is only allowed on a weapon")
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
            # ``score`` 是属性**值**，不是加值：1..30 而不是 1..3。写成 0 或
            # 31 是数据错误，不是"取消效果"的写法。
            ability = row.get("ability")
            if not isinstance(ability, str) or ability not in WORN_ABILITIES:
                raise ItemActivationError(f"unknown ability: {ability!r}")
            score = row.get("score")
            if (
                isinstance(score, bool)
                or not isinstance(score, int)
                or not MIN_SET_ABILITY <= score <= MAX_SET_ABILITY
            ):
                raise ItemActivationError(
                    "worn.score must be an integer between 1 and 30"
                )
            # 一件物品对同一属性设定两次是数据错误；不同属性（力 19 + 敏 19）
            # 是合法的，所以判别键必须带属性名。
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
        else:
            key = (str(mode), "")
        if key in seen:
            raise ItemActivationError(f"duplicate worn mode: {mode} {key[1]}".strip())
        seen.add(key)
    # 同一类型既抗性又免疫是数据错误：免疫已经覆盖抗性，多写的一条会被静默
    # 忽略（判定顺序让免疫先赢），静默比红着拒绝更糟。
    both = sorted(resistant_types & immune_types)
    if both:
        raise ItemActivationError(f"worn declares resistance and immunity for {both[0]}")


def validate_ac_bonus_declaration(item: Mapping[str, Any]) -> None:
    """``item.ac_bonus`` 只对"本身有 AC 概念"的物品类型合法。

    这条校验 IT-1 未决 5 就记下了：``ac_bonus`` 走 ``derive_armor_class``，
    那里按 ``item_type`` 决定要不要取值，所以一件武器写了 ``ac_bonus`` 会被
    静默忽略——数据合法、加载通过、永远不生效。加载期拒绝才是能查的那种失败。

    ``ring`` / ``wondrous`` 在本片之前也是"写了不生效"的一类（派生里没有
    分支），IT-2 补上了累加，因此它们进了允许集合。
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


def validate_rarity_declaration(item: Mapping[str, Any]) -> None:
    """Validate ``item.rarity`` **if it is present**.

    Completeness -- every bundled item declaring one -- is a later slice's
    policy: it needs the bundle identity to tell an internal pack from an
    external one, and this boundary only ever sees one item at a time.  A typo
    in a declaration that *is* written still fails here rather than in a UI
    filter three layers away.
    """

    from .worn import ITEM_RARITIES

    if "rarity" not in item:
        return
    rarity = item["rarity"]
    if not isinstance(rarity, str) or rarity not in ITEM_RARITIES:
        raise ItemActivationError(f"unknown item rarity: {rarity!r}")


def validate_item_declarations(bundle: Any) -> None:
    """Validate every bundled item's activation-related declarations.

    This is the ruleset-owned load boundary used by the D&D runtime and the
    combat catalog.  Declarations that cannot form a legal charge lifecycle
    fail here instead of surfacing on first activation or rest.
    """

    from .charges import ChargesError, validate_charges_declaration
    from .charges import validate_destroy_declaration, validate_recharge_declaration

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
    try:
        catalog = bundle.get("combat_catalog", "srd_combat_core")
        spell_catalog = bundle.get("spell_catalog", "srd_spells")
    except Exception:  # pragma: no cover - 只有残缺的 bundle 替身会走到
        catalog = spell_catalog = None
    if isinstance(catalog, Mapping):
        declared = catalog.get("conditions")
        if isinstance(declared, Mapping):
            condition_ids = [str(code) for code in declared]
    rows = spell_catalog.get("spells") if isinstance(spell_catalog, Mapping) else None
    if isinstance(rows, list):
        spell_ids = {
            str(row["id"]) for row in rows
            if isinstance(row, Mapping) and isinstance(row.get("id"), str)
        }

    for item in bundle.list("item"):
        if not isinstance(item, Mapping):
            raise ItemActivationError("item must be an object")
        item_id = str(item.get("id") or "<unknown>")
        activation = validate_activation_declaration(item, spell_ids=spell_ids)
        validate_consumable_declaration(item)
        # 穿戴效果是纯投影：形状写错必须在这里失败，不能等到第一次攻击。
        validate_worn_declaration(item, condition_ids=condition_ids)
        # IT-1 未决 5：``ac_bonus`` 走派生，写错类型会被静默忽略。
        validate_ac_bonus_declaration(item)
        validate_rarity_declaration(item)
        maximum = validate_charges_declaration(item)
        recharge = validate_recharge_declaration(item)
        if recharge is not None and recharge["on"] != "none" and maximum is None:
            raise ChargesError(f"item {item_id} declares recharge without charges")
        # 销毁判定只在「激活恰好耗尽充能」时触发：没有充能的声明永远不会生效，
        # 写错的声明也必须在加载时拒绝，而不是等到激活时才抛出。
        if validate_destroy_declaration(item) is not None and maximum is None:
            raise ChargesError(f"item {item_id} declares destroy_on_empty without charges")
        if activation is not None and maximum is None and activation["charge_cost"] is not None:
            raise ChargesError(f"item {item_id} declares activation charge_cost without charges")
        if activation is not None and maximum is not None and activation["charge_cost"] is None:
            raise ChargesError(f"item {item_id} declares charges without activation charge_cost")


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
      （"除力场外全部"）走的就是同一个键。
    * ``expires_at_minute`` 是**绝对分钟**（世界时钟）：写成相对时长的话，
      "从哪一刻开始算"会变成第二个问题，而到期清扫只想要一个数。
    * 不写 ``turns_remaining``：那是回合计数器，1 小时不该有回合数
      （``stamp_persistent_effect`` 只对 ≤1 分钟写它）。
    """

    return {
        "type": "condition.applied",
        "target_id": target_id,
        "condition": f"resistance_{damage_type}",
        "duration_minutes": minutes,
        "expires_at_minute": now_minute + minutes,
        "resist_damage_types": [damage_type],
        "source_actor_id": source_actor_id,
        "item_ref": item_ref,
    }


def validate_activation_declaration(
    item: Mapping[str, Any], *, spell_effects: Mapping[str, Any] | None = None,
    spell_ids: Iterable[str] | None = None,
) -> dict[str, Any] | None:
    """Validate ``item.activation`` and return a normalised copy.

    Items without an activation declaration return ``None``; every declared
    key is whitelisted so content errors fail closed instead of being ignored.
    Exactly one effect axis comes back, so callers dispatch on ``effect["mode"]``
    instead of probing for keys.

    ``spell_ids`` is the bundle's spell catalog: a ``spell`` item naming an id
    that catalog does not list is a typo and fails at load.

    ``spell_effects`` is the combat catalog's spell-effect table: ``None`` keeps
    this a pure shape check, which is what an editor preview or a bundle without
    a catalog can answer; the *runtime* entry points pass the full table so a
    ``spell`` item naming a spell with no automation is refused with a readable
    message before it can be clicked -- resolution reads that table by subscript
    and would raise there.  A partial table must not be used for this test (see
    ``validate_item_declarations``), so the load boundary does not pass it.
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
    target = declaration.get("target")
    if target not in ACTIVATION_TARGETS:
        raise ItemActivationError("activation.target must be self, ally or creature")
    effect = declaration.get("effect")
    if not isinstance(effect, Mapping):
        raise ItemActivationError("activation.effect must be an object")
    unknown = sorted(set(effect) - _EFFECT_KEYS)
    if unknown:
        raise ItemActivationError(f"unknown activation.effect field: {unknown[0]}")
    mode = effect.get("mode")
    if not isinstance(mode, str) or mode not in ACTIVATION_EFFECT_MODES:
        raise ItemActivationError(
            "activation.effect.mode must be healing, temp_hp, resistance or spell"
        )
    if target == "creature" and mode != "spell":
        # 目标轴的放宽只服务于"物品代替角色放法术"：其余三个 mode 的效果
        # 都写在**目标身上**（回血、垫临时血、挂抗性），允许指向敌人就是把
        # 治疗药水变成敌人的补给。
        raise ItemActivationError(
            "activation.target creature is only for spell activation"
        )
    payload_keys = frozenset(set(effect) - {"mode"})
    if payload_keys != _EFFECT_PAYLOAD_KEYS[mode]:
        # 两轴同给、或 mode 与载荷对不上：两种都是"读的一方必须猜"的写法。
        raise ItemActivationError(
            "activation.effect must declare exactly the payload of its mode "
            f"{mode}: {sorted(_EFFECT_PAYLOAD_KEYS[mode])}"
        )
    if mode == "healing":
        healing = effect.get("healing")
        from ..combat.catalog import DICE_RE

        if not isinstance(healing, str) or DICE_RE.fullmatch(healing) is None:
            raise ItemActivationError("activation.effect.healing must be a dice formula")
        normalised: dict[str, Any] = {"mode": "healing", "healing": healing}
    elif mode == "resistance":
        from ..combat.catalog import DAMAGE_TYPES

        damage_type = effect.get("resistance")
        if not isinstance(damage_type, str) or damage_type not in DAMAGE_TYPES:
            raise ItemActivationError(
                "activation.effect.resistance must be a damage type"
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
    elif mode == "spell":
        spell = effect.get("spell")
        if not isinstance(spell, str) or not spell or ":" in spell:
            raise ItemActivationError(
                "activation.effect.spell must name a spell id"
            )
        if spell_ids is not None and spell not in spell_ids:
            raise ItemActivationError(
                "activation.effect.spell must name a spell in the bundle"
            )
        if spell_effects is not None:
            automation = spell_effects.get(spell)
            if not isinstance(automation, Mapping):
                raise ItemActivationError(
                    "activation.effect.spell must name an automated spell"
                )
            unplaceable = str(automation.get("mode") or "")
            if unplaceable in _ITEM_UNPLACEABLE_SPELL_MODES:
                raise ItemActivationError(
                    "activation.effect.spell names a spell an item cannot place "
                    f"({unplaceable})"
                )
        normalised = {"mode": "spell", "spell": spell}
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
    return {
        "cost": cost,
        "target": target,
        "effect": normalised,
        "charge_cost": charge_cost,
    }
