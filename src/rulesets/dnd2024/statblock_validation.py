"""Enemy stat-block profile validation (the canonical MM-shaped combat contract).

Extracted from :mod:`validation` so content-pack catalogs can delegate their
mechanics validation to the same implementation without importing the combat
engine cluster (which would create an import cycle).  Only leaf helpers are
imported here; the public entry point is :func:`validate_enemy_profiles`.
"""

from __future__ import annotations

import re
from typing import Any

from .abilities.errors import AbilityRuleError
from .abilities.schema import validate_ability_rules
from .statblock_schema import CREATURE_TYPES, ENEMY_KEYS
from .combat.action_adapter import validate_damage_formula
from .combat.afflictions import validate_condition_affliction
from .combat.conditional_damage import CONDITIONAL_DAMAGE_KINDS
from .combat.effect_items import validate_effect_item
from .combat.move_requirements import validate_move_requirement
from .combat.primitives import (
    CONDITION_CODES,
    MAX_ATTACK_DAMAGE_PARTS,
    MAX_ATTACK_RIDERS,
    PASSIVE_TRAITS,
    RIDER_DURATIONS,
    RIDER_KINDS,
    RIDER_PUSH_MAXIMUM_FT,
    RIDER_PUSH_MINIMUM_FT,
    SIZE_CODES,
    TRAIT_IDS,
    TRAIT_PARAMS,
    UNTIL_GRAPPLE_ENDS_DURATION,
    CombatIntentError,
    attack_damage_parts,
    validate_reactions,
    validate_statblock_text,
)
from .combat.validation_conversion import validate_convert_action
from .combat.validation_free_attack import validate_free_attack_graph
from .combat.validation_forms_enemy import validate_form_change
from .combat.validation_move_grant import validate_grant_move
from .combat.validation_swallow import validate_swallow_action
from .combat.validation_teleport import validate_teleport_action
from .combat.validation_rampage import validate_rampage_action
from .combat.validation_multiattack import (
    validate_multiattack_action,
    validate_save_action,
    validate_usage_limits,
)
from .statblock_spellcasting import validate_spellcasting_action
from .statblock_legendary import validate_legendary_actions
from .combat.validation_traits import validate_trait_rows


# 速度档位：walk / fly 是移动预算读的两档（地图没有介质，飞行按另一种步行）；
# swim 现在有消费者（深水按会不会游泳加价，见 terrain.deep_water_extra_ft），climb / burrow 仍只投影。

_HIT_DICE_RE = re.compile(r"^(\d{1,2})d(\d{1,2})(?:[+-]\d{1,3})?$")
#: S0-MM20：失败链升级后条件可带的小时级时长（`24_hours`）。
_TIMED_DURATION_RE = re.compile(r"^\d+_(?:round|minute|hour|day)s?$")
_SPEED_MODES = ("walk", "fly", "swim", "climb", "burrow")
# 感官档位：blindsight 已接入观察链；truesight/darkvision/tremorsense 只存不接。
_SENSE_MODES = ("darkvision", "blindsight", "tremorsense", "truesight")
# CR 闭集。分数只写到 1/2：MM 里没有比 1/8 更细的档。
_CHALLENGE_RATINGS = (
    ("0",), ("1/8",), ("1/4",), ("1/2",),
) + tuple((str(value),) for value in range(1, 31))
_CR_CODES = frozenset(code for group in _CHALLENGE_RATINGS for code in group)


def _normalize_speeds(enemy: dict[str, Any], label: str) -> dict[str, int | bool]:
    """Accept the old scalar and the structured form; return the structured one.

    旧形状 ``speed: 30`` 等价于 ``{"walk": 30}``。归一化放在装载期，是为了让
    事件与投影只有一种形状，而旧 intent / 旧存档继续可读。
    """

    raw = enemy.get("speeds")
    if raw is None:
        walk = enemy.get("speed", 30)
        if isinstance(walk, bool) or not isinstance(walk, int) or not 0 <= walk <= 200:
            raise CombatIntentError(f"{label} speed is invalid")
        return {"walk": walk}
    if not isinstance(raw, dict):
        raise CombatIntentError(f"{label} speeds must be an object")
    extra = sorted(set(raw) - set(_SPEED_MODES) - {"hover"})
    if extra:
        raise CombatIntentError(f"{label} speeds has unknown mode: {extra[0]!r}")
    speeds: dict[str, int | bool] = {}
    for mode in _SPEED_MODES:
        value = raw.get(mode, 0)
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 200:
            raise CombatIntentError(f"{label} speeds.{mode} is invalid")
        if value:
            speeds[mode] = value
    hover = raw.get("hover", False)
    if not isinstance(hover, bool):
        raise CombatIntentError(f"{label} speeds.hover must be a boolean")
    if hover and "fly" not in speeds:
        raise CombatIntentError(f"{label} speeds.hover requires a fly speed")
    if hover:
        speeds["hover"] = True
    if not any(mode in speeds for mode in _SPEED_MODES):
        raise CombatIntentError(f"{label} speeds must have at least one mode")
    return speeds


def _validate_size(enemy: dict[str, Any], label: str) -> None:
    if "size" not in enemy:
        # 旧数据没有这一栏：装载成功但记为未知，消费方一律 fail closed。
        return
    size = enemy.get("size")
    if not isinstance(size, str) or size not in SIZE_CODES:
        raise CombatIntentError(
            f"{label} size must be one of {list(SIZE_CODES)}"
        )


def _damage_type_list(enemy: dict[str, Any], key: str, label: str) -> set[str]:
    # 局部导入：catalog 反过来依赖 validation 的常量，模块级导入会成环。
    from .combat.catalog import DAMAGE_TYPES

    raw = enemy.get(key)
    if raw is None:
        return set()
    if not isinstance(raw, list) or len(raw) > 20:
        raise CombatIntentError(f"{label} {key} must be a list of damage types")
    values: list[str] = []
    for value in raw:
        if not isinstance(value, str) or value not in DAMAGE_TYPES:
            raise CombatIntentError(f"{label} {key} has an unknown damage type")
        if value in values:
            raise CombatIntentError(f"{label} {key} repeats {value}")
        values.append(value)
    return set(values)


def _validate_defenses(enemy: dict[str, Any], label: str) -> None:
    resist = _damage_type_list(enemy, "resist_damage_types", label)
    immune = _damage_type_list(enemy, "immune_damage_types", label)
    vulnerable = _damage_type_list(enemy, "vulnerable_damage_types", label)
    # 同一类型不可能既是抗性又是免疫（也不是"既是抗性又是易伤"）：那两种写法
    # 只会让结算顺序决定结果，而顺序不该由内容作者决定。
    for first, second, left, right in (
        (resist, immune, "resist", "immune"),
        (resist, vulnerable, "resist", "vulnerable"),
        (immune, vulnerable, "immune", "vulnerable"),
    ):
        overlap = sorted(first & second)
        if overlap:
            raise CombatIntentError(
                f"{label} lists {overlap[0]!r} as both {left} and {right}"
            )


def _validate_senses(enemy: dict[str, Any], label: str) -> None:
    raw = enemy.get("senses")
    if raw is None:
        return
    if not isinstance(raw, dict):
        raise CombatIntentError(f"{label} senses must be an object")
    extra = sorted(set(raw) - set(_SENSE_MODES))
    if extra:
        raise CombatIntentError(f"{label} senses has unknown kind: {extra[0]!r}")
    for kind, value in raw.items():
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 300:
            raise CombatIntentError(f"{label} senses.{kind} must be an integer range")


def _validate_challenge(enemy: dict[str, Any], label: str) -> None:
    if "cr" in enemy:
        cr = enemy.get("cr")
        if isinstance(cr, int) and not isinstance(cr, bool):
            cr = str(cr)
        if not isinstance(cr, str) or cr not in _CR_CODES:
            raise CombatIntentError(f"{label} cr must be one of the SRD challenge ratings")
    # XP 是 stat block 自带的事实（"Challenge 3 (700 XP)"），由内容提供；
    # 这里只约束形状，不推导：推导需要 DMG 的 CR→XP 表，而 SRD 不含该表。
    # 上界是 CR 30 = 155,000 XP（DMG 表）。
    if "xp" in enemy:
        xp = enemy.get("xp")
        if isinstance(xp, bool) or not isinstance(xp, int) or not 0 <= xp <= 155000:
            raise CombatIntentError(f"{label} xp must be a non-negative integer")
        if "cr" not in enemy:
            raise CombatIntentError(f"{label} xp requires a cr")


def _validate_condition_immunities(enemy: dict[str, Any], label: str) -> None:
    """条件免疫必须是良构的条件 id 列表（review #809 P2）。

    条件目录按需装载且不构成全局闭集，这里守住的是会写脏战斗状态的
    形状漏洞：裸字符串会在消费端被 ``set(str(code))`` 炸成单字符集合，
    dict/int 则直接进不了集合语义。未知但良构的 id 只是永远匹配不上
    的惰性条目，不构成状态污染。
    """
    raw = enemy.get("condition_immunities")
    if raw is None:
        return
    if not isinstance(raw, list):
        raise CombatIntentError(f"{label} condition_immunities must be an array")
    if not 0 <= len(raw) <= 40:
        raise CombatIntentError(f"{label} condition_immunities must list 0 to 40 codes")
    seen: set[str] = set()
    for code in raw:
        if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", code):
            raise CombatIntentError(
                f"{label} condition_immunities has an invalid condition id"
            )
        if code in seen:
            raise CombatIntentError(
                f"{label} condition_immunities lists {code!r} twice"
            )
        seen.add(code)




def validate_enemy_profiles(enemies: Any) -> None:
    """Public enemy profile validation shared by combat.start, preset
    loading, and AI temporary-encounter generation.

    Only one implementation of the safety boundary exists; callers must not
    copy or relax it.
    """

    if not isinstance(enemies, list) or not 1 <= len(enemies) <= 50:
        raise CombatIntentError("combat requires 1 to 50 enemies")
    seen: set[str] = set()
    for enemy in enemies:
        if not isinstance(enemy, dict):
            raise CombatIntentError("enemy must be an object")
        enemy_id = str(enemy.get("id") or "")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", enemy_id) or enemy_id in seen:
            raise CombatIntentError("enemy id is invalid or duplicated")
        seen.add(enemy_id)
        unknown = sorted(set(enemy) - ENEMY_KEYS)
        if unknown:
            raise CombatIntentError(
                f"enemy {enemy_id} has unknown field(s): {', '.join(unknown)}"
            )
        if len(str(enemy.get("name") or enemy_id)) > 120:
            raise CombatIntentError("enemy name is too long")
        _validate_size(enemy, f"enemy {enemy_id}")
        validate_reactions(enemy.get("reactions"), f"enemy {enemy_id}")
        _validate_defenses(enemy, f"enemy {enemy_id}")
        _validate_senses(enemy, f"enemy {enemy_id}")
        _validate_challenge(enemy, f"enemy {enemy_id}")
        _validate_condition_immunities(enemy, f"enemy {enemy_id}")
        _normalize_speeds(enemy, f"enemy {enemy_id}")
        _validate_statblock_extras(enemy, f"enemy {enemy_id}")
        # 攻击必须先校验：Multiattack 的四种形状都要核对"引用的是本生物
        # 真的拥有的攻击"，没有这份 id 集就只能在校验层放行、到展开时才炸。
        attacks = enemy.get("attacks")
        # 0 是合法形状：Giant Fly / Seahorse 在 SRD 里本来就没有攻击，
        # 但它们是合法形态（德鲁伊能变成海马）。没有攻击的敌人只是永远
        # 没有 attack 意图，而不是数据错误。
        if not isinstance(attacks, list) or not 0 <= len(attacks) <= 20:
            raise CombatIntentError("enemy requires 0 to 20 attacks")
        attack_ids: set[str] = set()
        for attack in attacks:
            if not isinstance(attack, dict):
                raise CombatIntentError("enemy attack profile is invalid")
            _validate_attack_profile(attack, attack_ids)
        for attack in attacks:
            for rider in attack.get("riders") or []:
                if (
                    isinstance(rider, dict)
                    and str(rider.get("kind") or "") == "free_attack"
                    and str(rider.get("attack_id") or "") not in attack_ids
                ):
                    raise CombatIntentError(
                        "enemy attack free_attack rider references an unknown attack"
                    )
        validate_free_attack_graph(attacks, f"enemy {enemy_id}")
        # Multiattack 的引用可以写 id、别名或名字（`resolve_attack_ref` 就是这么
        # 找的），所以校验用的键集必须与它一致，否则合法的别名会被误拒。
        known_refs = set(attack_ids)
        for attack in attacks:
            known_refs.update(str(alias).lower() for alias in attack.get("aliases") or [])
            name = str(attack.get("name") or "").lower()
            if name:
                known_refs.add(name)
        _validate_enemy_actions(enemy, f"enemy {enemy_id}", known_refs, attack_ids)
        validate_legendary_actions(enemy, f"enemy {enemy_id}", attack_ids)
        _validate_enemy_traits(enemy, f"enemy {enemy_id}")
        _validate_enemy_ability_rules(enemy, f"enemy {enemy_id}")
        if not isinstance(enemy.get("creature_type", ""), str) or (enemy.get("creature_type") and enemy["creature_type"] not in CREATURE_TYPES):
            raise CombatIntentError("enemy creature_type must be a canonical creature type")
        # ``speeds`` 在场时旧标量 ``speed`` 不再参与校验：结构形式才是权威，
        # 两者都校验会让"给了 speeds 就必须同时给 speed"变成隐式必填。
        legacy_speed = () if "speeds" in enemy else (("speed", 0, 200),)
        for field_name, minimum, maximum in (
            ("hp", 1, 10000), ("armor_class", 1, 40),
            *legacy_speed, ("position", -10000, 10000),
            ("initiative_modifier", -20, 30),
            # 反击法术能力：0 表示没有该项能力，缺省即 0。
            ("counterspell_dc", 0, 30),
        ):
            default = (
                30 if field_name in {"speed", "position"}
                else 0 if field_name in {"initiative_modifier", "counterspell_dc"} else None
            )
            value = enemy.get(field_name, default)
            if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
                raise CombatIntentError(f"enemy {field_name} is invalid")




def _validate_attack_damage(attack: dict[str, Any]) -> None:
    """S0-MM3a: one to two damage instances, structured or legacy.

    The two shapes are alternatives, not layers: an attack that carries both
    would leave two answers to "how much damage does this do", so it is refused
    rather than resolved by precedence.
    """

    raw = attack.get("damage")
    legacy_type = attack.get("damage_type")
    # 局部导入：catalog 反向依赖本模块的常量，模块级导入会成环。
    from .combat.catalog import DAMAGE_TYPES
    if legacy_type is not None and (
        not isinstance(legacy_type, str) or legacy_type not in DAMAGE_TYPES
    ):
        raise CombatIntentError("enemy attack damage_type is invalid")
    if isinstance(raw, list):
        if not 1 <= len(raw) <= MAX_ATTACK_DAMAGE_PARTS:
            raise CombatIntentError("enemy attack damage must list 1 or 2 parts")
        if legacy_type is not None:
            raise CombatIntentError(
                "enemy attack damage is both a list and a legacy damage_type"
            )
        for row in raw:
            if not isinstance(row, dict) or set(row) - {"dice", "type"}:
                raise CombatIntentError("enemy attack damage part is invalid")
            damage_type = row.get("type")
            if not isinstance(damage_type, str) or damage_type not in DAMAGE_TYPES:
                raise CombatIntentError("enemy attack damage part type is invalid")
            validate_damage_formula(row.get("dice"))
        return
    if isinstance(raw, str):
        validate_damage_formula(raw)
        return
    # 都缺 —— 每次命中要打多少点没有答案，不能默认 0。
    raise CombatIntentError("enemy attack requires damage")


def _validate_attach_rider(rider: dict[str, Any], label: str) -> None:
    """S0-MM17：附着骑乘项——关系与它承诺的每回合伤害/解除成本。

    每个字段都对应引擎里唯一的消费者：``tick`` + ``tick_at`` 由附着者回合
    开始结算，``detach_movement_ft`` 是附着者自脱的移动成本，``detach_action``
    决定宿主/5 尺内生物能否花动作拉开。缺一项就整条拒绝，不去猜默认值。
    """

    if set(rider) - {"kind", "tick", "tick_at", "detach_movement_ft", "detach_action"}:
        raise CombatIntentError(f"{label} attach rider has unknown field(s)")
    from .combat.catalog import DAMAGE_TYPES
    tick = rider.get("tick")
    if not isinstance(tick, list) or not 1 <= len(tick) <= MAX_ATTACK_DAMAGE_PARTS:
        raise CombatIntentError(f"{label} attach rider tick is invalid")
    for part in tick:
        if not isinstance(part, dict) or set(part) - {"dice", "type"}:
            raise CombatIntentError(f"{label} attach rider tick is invalid")
        validate_damage_formula(part.get("dice"))
        if str(part.get("type") or "") not in DAMAGE_TYPES:
            raise CombatIntentError(f"{label} attach rider tick type is invalid")
    if rider.get("tick_at") != "attacker_turn_start":
        raise CombatIntentError(f"{label} attach rider tick_at is invalid")
    feet = rider.get("detach_movement_ft")
    if isinstance(feet, bool) or not isinstance(feet, int) or not 5 <= feet <= 60:
        raise CombatIntentError(f"{label} attach rider detach movement is invalid")
    if not isinstance(rider.get("detach_action"), bool):
        raise CombatIntentError(f"{label} attach rider detach action is invalid")


def _validate_rider(rider: dict[str, Any], label: str) -> None:
    """S0-MM3a: what a hit does beyond damage.

    One closed set of kinds, each with exactly the fields it needs.  A rider
    that names a condition outside the canonical vocabulary, a save outside the
    six abilities, or a push distance outside 5–60 ft is a data error the
    engine must not paper over.
    """

    kind = str(rider.get("kind") or "")
    if kind not in RIDER_KINDS:
        raise CombatIntentError(f"{label} rider kind is invalid")
    # S0-MM25（GAP-28）：任何 rider 都可以带移动前提（「命中前朝目标直线移动
    # N 尺」）。形状是闭集；成立与否由运行期事实（economy.move_run）判定，
    # 这里只管声明本身合不合法。校验前先摘掉，后面的 kind 闭集不必逐个认识它。
    requirement = rider.get("requires_move")
    if requirement is not None:
        validate_move_requirement(requirement, f"{label} rider")
        rider = {key: value for key, value in rider.items() if key != "requires_move"}
    if kind == "attach":
        _validate_attach_rider(rider, label)
        return
    if kind == "free_attack":
        if set(rider) - {"kind", "attack_id", "max_target_size"}:
            raise CombatIntentError(f"{label} free attack rider has unknown field(s)")
        if not isinstance(rider.get("attack_id"), str) or not rider["attack_id"]:
            raise CombatIntentError(f"{label} free attack rider attack_id is invalid")
        size = rider.get("max_target_size")
        if size is not None and (
            not isinstance(size, str) or size not in SIZE_CODES
        ):
            raise CombatIntentError(f"{label} free attack rider target size limit is invalid")
        return
    if kind in CONDITIONAL_DAMAGE_KINDS:
        # S0-MM26：条件伤害——前提成立时加骰（extra_damage）或替骰
        # （replace_damage）。`damage` 固定一段（与攻击主伤害同类型，由调用方
        # `_validate_attack_profile` 校）；`requires_move` 已在校验前摘除。
        if set(rider) - {"kind", "damage", "max_target_size"}:
            raise CombatIntentError(f"{label} rider has unknown field(s)")
        rows = rider.get("damage")
        if (
            not isinstance(rows, list) or len(rows) != 1
            or not isinstance(rows[0], dict) or set(rows[0]) != {"dice", "type"}
        ):
            raise CombatIntentError(f"{label} rider damage is invalid")
        from .combat.catalog import DAMAGE_TYPES
        if str(rows[0].get("type") or "") not in DAMAGE_TYPES:
            raise CombatIntentError(f"{label} rider damage type is invalid")
        validate_damage_formula(rows[0].get("dice"))
        size = rider.get("max_target_size")
        if size is not None and (
            not isinstance(size, str) or size not in SIZE_CODES
        ):
            raise CombatIntentError(f"{label} rider target size limit is invalid")
        return
    from .combat.catalog import SAVE_ABILITIES

    allowed = {"kind", "save", "max_target_size", "duration"}
    if kind == "condition":
        allowed.update({"condition", "repeat_save", "repeat_fail", "meta"})
    if kind == "grapple":
        allowed.add("escape_dc")
    if kind == "push":
        allowed.add("distance")
    if set(rider) - allowed:
        raise CombatIntentError(f"{label} rider has unknown field(s)")
    if kind == "push":
        distance = rider.get("distance")
        if (
            isinstance(distance, bool) or not isinstance(distance, int)
            or not RIDER_PUSH_MINIMUM_FT <= distance <= RIDER_PUSH_MAXIMUM_FT
        ):
            raise CombatIntentError(f"{label} rider push distance is invalid")
    if kind == "grapple":
        escape_dc = rider.get("escape_dc")
        if isinstance(escape_dc, bool) or not isinstance(escape_dc, int) or not 1 <= escape_dc <= 30:
            raise CombatIntentError(f"{label} rider escape DC is invalid")
    if kind == "condition":
        condition = str(rider.get("condition") or "")
        if condition not in CONDITION_CODES:
            raise CombatIntentError(f"{label} rider condition is not canonical")
    size = rider.get("max_target_size")
    if size is not None and (
        not isinstance(size, str) or size not in SIZE_CODES
    ):
        raise CombatIntentError(f"{label} rider target size limit is invalid")
    duration = rider.get("duration")
    if duration is not None and duration not in RIDER_DURATIONS:
        raise CombatIntentError(f"{label} rider duration is not supported")
    if duration == UNTIL_GRAPPLE_ENDS_DURATION and kind != "condition":
        raise CombatIntentError(f"{label} rider duration needs a condition rider")
    if (
        duration == UNTIL_GRAPPLE_ENDS_DURATION
        and str(rider.get("condition") or "") == "grappled"
    ):
        raise CombatIntentError(
            f"{label} rider duration cannot be tied to grappled itself"
        )
    save = rider.get("save")
    if save is not None:
        if not isinstance(save, dict) or set(save) - {"ability", "dc"}:
            raise CombatIntentError(f"{label} rider save is invalid")
        ability = save.get("ability")
        dc = save.get("dc")
        if not isinstance(ability, str) or ability not in SAVE_ABILITIES:
            raise CombatIntentError(f"{label} rider save ability is invalid")
        if isinstance(dc, bool) or not isinstance(dc, int) or not 1 <= dc <= 30:
            raise CombatIntentError(f"{label} rider save DC is invalid")
    if "repeat_save" in rider or "repeat_fail" in rider:
        if kind != "condition":
            raise CombatIntentError(f"{label} rider repeat_save needs a condition rider")
        repeat_ability = rider.get("repeat_save")
        if not isinstance(repeat_ability, str) or repeat_ability not in SAVE_ABILITIES:
            raise CombatIntentError(f"{label} rider repeat_save ability is invalid")
        if "repeat_fail" not in rider:
            raise CombatIntentError(f"{label} rider repeat_save requires repeat_fail")
        repeat_fail = rider.get("repeat_fail")
        if not isinstance(repeat_fail, list) or not 1 <= len(repeat_fail) <= 3:
            raise CombatIntentError(f"{label} rider repeat_fail is invalid")
        for row in repeat_fail:
            if not isinstance(row, dict) or set(row) - {"condition", "duration"}:
                raise CombatIntentError(f"{label} rider repeat_fail entry is invalid")
            if str(row.get("condition") or "") not in CONDITION_CODES:
                raise CombatIntentError(
                    f"{label} rider repeat_fail condition is not canonical"
                )
            upgraded_duration = row.get("duration")
            if upgraded_duration is not None and not (
                upgraded_duration in RIDER_DURATIONS
                or _TIMED_DURATION_RE.fullmatch(str(upgraded_duration))
            ):
                raise CombatIntentError(
                    f"{label} rider repeat_fail duration is not supported"
                )
    rider_meta = rider.get("meta")
    if rider_meta is not None:
        if kind != "condition" or not isinstance(rider_meta, dict):
            raise CombatIntentError(f"{label} rider meta is invalid")
        if set(rider_meta) - {"affliction"}:
            raise CombatIntentError(f"{label} rider meta has unknown field(s)")
        validate_condition_affliction(rider_meta, f"{label} rider")


def _validate_attack_ranged(ranged: Any) -> None:
    """S0-MM8j: an attack that has both a melee reach and a ranged form.

    ``range`` 记的是**近战触及**（这只生物贴身能打到多远），``ranged`` 记的是
    投掷/远程那一档。此前 "reach 5 ft. or range 20/60 ft." 只留下其中一档：
    要么丢掉 20 尺常规射程，要么丢掉 5 尺贴身。
    """

    if not isinstance(ranged, dict) or set(ranged) != {"range", "long_range"}:
        raise CombatIntentError("enemy attack ranged form is invalid")
    short = ranged.get("range")
    far = ranged.get("long_range")
    if (
        isinstance(short, bool) or not isinstance(short, int) or not 5 <= short <= 1000
        or isinstance(far, bool) or not isinstance(far, int)
        or not short <= far <= 2000
    ):
        raise CombatIntentError("enemy attack ranged form is invalid")


def _validate_attack_profile(attack: dict[str, Any], attack_ids: set[str]) -> None:
    """One attack profile: identity, reach, damage instances and riders."""

    attack_id = str(attack.get("id") or "")
    for field in ("name", "description"):
        if field in attack:
            validate_statblock_text(attack[field], f"enemy attack {field}")
    attack_bonus = attack.get("attack_bonus")
    normal_range = attack.get("range", 5)
    long_range = attack.get("long_range", normal_range)
    ranged = attack.get("ranged")
    if ranged is not None:
        _validate_attack_ranged(ranged)
    if (
        not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", attack_id)
        or attack_id in attack_ids
        or isinstance(attack_bonus, bool)
        or not isinstance(attack_bonus, int)
        or not -20 <= attack_bonus <= 30
        or isinstance(normal_range, bool)
        or not isinstance(normal_range, int)
        or not 1 <= normal_range <= 1000
        or isinstance(long_range, bool)
        or not isinstance(long_range, int)
        or long_range < normal_range
        or long_range > 2000
    ):
        raise CombatIntentError("enemy attack profile is invalid")
    _validate_attack_damage(attack)
    # GAP-104：攻击检定动作也能带使用限次（"Rock (Recharge 6)" 等）；
    # 形状与 save_action / spellcasting 共用同一份闭集校验。
    if attack.get("usage_limits") is not None:
        validate_usage_limits(attack.get("usage_limits"), "enemy attack")
    riders = attack.get("riders")
    if riders is not None:
        if not isinstance(riders, list) or not 0 <= len(riders) <= MAX_ATTACK_RIDERS:
            raise CombatIntentError("enemy attack riders must list 0 to 3 entries")
        if sum(isinstance(r, dict) and r.get("kind") == "replace_damage" for r in riders) > 1:
            raise CombatIntentError("enemy attack has multiple damage replacements")
        main_type = attack_damage_parts(attack)[0]["type"]
        for rider in riders:
            if not isinstance(rider, dict):
                raise CombatIntentError("enemy attack rider is invalid")
            _validate_rider(rider, "enemy attack")
            if (
                str(rider.get("kind") or "") in CONDITIONAL_DAMAGE_KINDS
                and str(rider["damage"][0]["type"]) != main_type
            ):
                raise CombatIntentError(
                    "enemy attack conditional damage type must match the attack"
                )
    aliases = attack.get("aliases")
    if aliases is not None:
        # 生物内的别名：SRD 的 Multiattack 常用一个不存在的动作名指代组合
        # （"two Rend attacks" 而动作表里只有 Claw / Bite）。别名只在这只
        # 生物自己的攻击表里解析，禁止全局匹配。
        if (
            not isinstance(aliases, list) or not 1 <= len(aliases) <= 3
            or any(
                not isinstance(alias, str) or not alias.strip() or len(alias) > 40
                for alias in aliases
            )
        ):
            raise CombatIntentError("enemy attack aliases are invalid")
    attack_ids.add(attack_id)










def _validate_enemy_traits(enemy: dict[str, Any], label: str) -> None:
    """S0-MM3d / S0-MM11A：特质行的契约。实现在 `validation_traits`。

    抽出去是为了 volume 棘轮：`validation.py` 已经在 1500 行的线上下，新增语义
    要开新文件，不能再往这里堆。
    """

    validate_trait_rows(enemy.get("traits"), label)


def _validate_enemy_ability_rules(enemy: dict[str, Any], label: str) -> None:
    """MONSTER-ABILITIES S0：``ability_rules`` 加载期契约。

    行形状、触发/目标/次数与启用表在纯叶包 ``abilities``；效果项校验与原文
    校验由这里注入，保持 ``abilities`` 不 import combat。
    """

    from .combat.catalog import DAMAGE_TYPES

    try:
        validate_ability_rules(
            enemy,
            validate_effect=validate_effect_item,
            validate_text=validate_statblock_text,
            damage_types=DAMAGE_TYPES,
            label=label,
        )
    except AbilityRuleError as exc:
        raise CombatIntentError(str(exc)) from exc


def _validate_enemy_actions(
    enemy: dict[str, Any], label: str, attack_ids: set[str],
    raw_attack_ids: set[str] | frozenset[str] = frozenset(),
) -> None:
    """S0-MM3b: the stat block's ``actions[]`` container.

    Only Multiattack is expressible today; a save-based action is the next
    slice's kind, and an unknown kind must fail closed rather than be ignored —
    an action the engine cannot settle is worse than an action it refuses.
    """

    raw = enemy.get("actions")
    if raw is None:
        return
    if not isinstance(raw, list) or not 0 <= len(raw) <= 20:
        raise CombatIntentError(f"{label} actions must list 0 to 20 entries")
    seen: set[str] = set()
    # Multiattack 可以引用同一档案里靠后声明的动作，所以先把 save_action 的 id
    # 收全，再逐条校验。
    save_actions = {
        str(row.get("id") or "").lower(): row for row in raw
        if isinstance(row, dict) and str(row.get("kind") or "") == "save_action"
    }
    # S0-MM14 C2：Multiattack 的施法替换项引用同档案的施法动作，同样先收全。
    spellcasters = {
        str(row.get("id") or "").lower(): row for row in raw
        if isinstance(row, dict) and str(row.get("kind") or "") == "spellcasting"
    }
    for action in raw:
        if not isinstance(action, dict):
            raise CombatIntentError(f"{label} action must be an object")
        action_id = str(action.get("id") or "")
        if (
            not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", action_id)
            or action_id in seen
            or action_id in attack_ids
        ):
            # action 与 attack 共用扁平的 ``enemy.usage`` 账本；同名会让一次
            # 充能/日限记账同时消耗另一条档案，加载期就拒绝。
            raise CombatIntentError(
                f"{label} action id is invalid, duplicated or collides with an attack"
            )
        seen.add(action_id)
        kind = str(action.get("kind") or "")
        if kind == "multiattack":
            validate_multiattack_action(
                action, f"{label} {action_id}", attack_ids, save_actions,
                spellcasters=spellcasters,
            )
            continue
        if kind == "save_action":
            validate_save_action(action, f"{label} {action_id}")
            continue
        if kind == "form_change":
            validate_form_change(action, f"{label} {action_id}")
            continue
        if kind == "grant_move":
            validate_grant_move(action, f"{label} {action_id}")
            continue
        if kind == "convert_action":
            validate_convert_action(action, f"{label} {action_id}")
            continue
        if kind == "spellcasting":
            validate_spellcasting_action(action, f"{label} {action_id}")
            continue
        if kind == "swallow":
            validate_swallow_action(action, f"{label} {action_id}", attack_ids)
            continue
        if kind == "teleport":
            validate_teleport_action(action, f"{label} {action_id}")
            continue
        if kind == "rampage":
            validate_rampage_action(
                action, f"{label} {action_id}", set(raw_attack_ids) or attack_ids,
            )
            continue
        raise CombatIntentError(f"{label} action kind is not supported")


def _validate_statblock_extras(enemy: dict[str, Any], label: str) -> None:
    """S0-MM2: the stat-block fields that are neither traits nor actions.

    Six fields, each with the narrowest shape that answers the question the
    engine actually asks.  Nothing here invents a default: a missing field stays
    missing so consumers fail closed instead of reading a guess.
    """

    subtype = enemy.get("subtype")
    if subtype is not None and (
        not isinstance(subtype, str) or len(subtype) > 40
    ):
        raise CombatIntentError(f"{label} subtype is invalid")

    skills = enemy.get("skills")
    if skills is not None:
        if not isinstance(skills, dict) or len(skills) > 32:
            raise CombatIntentError(f"{label} skills must be an object")
        for skill_id, bonus in skills.items():
            if not isinstance(skill_id, str) or not skill_id:
                raise CombatIntentError(f"{label} skill id is invalid")
            if isinstance(bonus, bool) or not isinstance(bonus, int) or not -20 <= bonus <= 40:
                raise CombatIntentError(f"{label} skill bonus is invalid")

    languages = enemy.get("languages")
    if languages is not None:
        if not isinstance(languages, list) or len(languages) > 20:
            raise CombatIntentError(f"{label} languages must be a list")
        seen: set[str] = set()
        for item in languages:
            # 语言是内容引用（`language:common`），不是显示名：显示名走 locale，
            # 两边用同一个 id 才能和玩家的 language_refs 对上。
            if (
                not isinstance(item, str)
                or not item.startswith("language:")
                or not item[len("language:"):].strip()
                or len(item) > 60
            ):
                raise CombatIntentError(f"{label} language entry is invalid")
            if item in seen:
                raise CombatIntentError(f"{label} language entry is duplicated")
            seen.add(item)

    bonus = enemy.get("proficiency_bonus")
    if bonus is not None and (
        isinstance(bonus, bool) or not isinstance(bonus, int) or not 1 <= bonus <= 9
    ):
        raise CombatIntentError(f"{label} proficiency_bonus is invalid")

    hit_dice = enemy.get("hit_dice")
    if hit_dice is not None:
        # 只校验形状，不校验与 hp 相等：SRD 允许取平均值或取整。
        match = _HIT_DICE_RE.fullmatch(str(hit_dice))
        if match is None:
            raise CombatIntentError(f"{label} hit_dice is invalid")
        count, sides = int(match.group(1)), int(match.group(2))
        if not 1 <= count <= 30 or sides not in {4, 6, 8, 10, 12, 20}:
            raise CombatIntentError(f"{label} hit_dice is invalid")

    passive = enemy.get("passive_perception")
    if passive is not None and (
        isinstance(passive, bool) or not isinstance(passive, int)
        or not 0 <= passive <= 40
    ):
        raise CombatIntentError(f"{label} passive_perception is invalid")
