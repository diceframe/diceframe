"""The numeric boundary of an AI-authored encounter, and how it is priced.

This lives with the encounter rules rather than with the director on purpose.
The director's job is to ask a model for a stat block and to normalise what
comes back; *what a stat block is allowed to be* is an encounter rule, and
``combat/`` has to be able to enforce it without importing the director. That
constraint is not stylistic -- the architecture audit refuses a combat module
that reaches back into ``director``, because the director already imports the
combat validator and the two would form a cycle.

Two layers, and the difference matters:

* **shape** -- ``ENEMY_FIELD_BOUNDS`` and friends. Plain sanity ranges ("a
  goblin is not 5000 hit points"), independent of any party.
* **price** -- ``validate_temporary_encounter_balance``. How much of the party's
  budget this roster spends. This is the whole difficulty judgement; the shape
  layer never pretends to make one.

``require_statblock_matches_cr`` sits between them: it catches a stat block that
claims a CR its own numbers contradict, so the price cannot be fooled by a
relabelled monster.
"""

from __future__ import annotations

from typing import Any, Mapping

from .budget import normalize_cr
from .gate import EncounterPricing, GateResult, peer_bounds
from .tables import average_of

#: Above this a proposal is not an encounter, it's a battle line.
MAX_TEMPORARY_ENEMIES = 12

ENEMY_FIELD_BOUNDS: dict[str, tuple[int, int]] = {
    "hp": (1, 500),
    "armor_class": (8, 25),
    "speed": (0, 80),
    "position": (-1000, 1000),
    "initiative_modifier": (-5, 10),
}
ATTACK_FIELD_BOUNDS: dict[str, tuple[int, int]] = {
    "attack_bonus": (-2, 15),
    "range": (5, 600),
    "long_range": (5, 600),
}
ENEMY_FIELD_DEFAULTS: dict[str, int] = {
    "speed": 30, "position": 30, "initiative_modifier": 0,
}
ATTACK_FIELD_DEFAULTS: dict[str, int] = {"range": 5}

#: How far past the widest catalog creature at the same CR a stat block may go
#: before we treat the declared rating as a mistake rather than a choice.
CR_TOLERANCE = 1.5
CR_FLAT_TOLERANCE = 2


def coerce_bounded_int(
    value: Any, field_name: str, bounds: tuple[int, int], default: int | None = None,
) -> int:
    """A shape bound: inside the range or refused, never silently clamped."""

    minimum, maximum = bounds
    if value is None:
        if default is None:
            raise ValueError(f"敌人 {field_name} 数值无效")
        value = default
    if isinstance(value, bool):
        raise ValueError(f"敌人 {field_name} 数值无效")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"敌人 {field_name} 必须是整数") from None
    if not minimum <= number <= maximum:
        raise ValueError(
            f"敌人 {field_name} 超出临时遭遇允许范围（{minimum}-{maximum}）",
        )
    return number


def passthrough_statblock_facts(raw: Mapping[str, Any], target: dict[str, Any]) -> None:
    """Carry the stat block facts a model can legitimately give.

    ``size`` / ``senses`` are part of the enemy contract (S0-MM1); dropping them
    here would mean an AI draft could never be a large creature with darkvision.
    Nothing is judged at this layer -- ``validate_enemy_profiles`` owns shape.
    ``cr`` is deliberately **not** carried: it was normalised before this runs
    and letting the raw value overwrite it would split ``0.25`` and ``"1/4"``
    back into two keys.
    """

    if isinstance(raw.get("size"), str):
        target["size"] = raw["size"]
    senses = raw.get("senses")
    if isinstance(senses, dict):
        target["senses"] = {
            str(kind): value for kind, value in senses.items()
            if isinstance(value, int) and not isinstance(value, bool)
        }


def temporary_encounter_budget(pricing: EncounterPricing) -> dict[str, int]:
    """The budget this party can meet, in the numbers the model can act on.

    These replace the old hit-point and armour-class ceilings, which were a
    proxy for difficulty and a bad one: they priced a creature by how much of
    the party's health it could outlast, so a CR 2 ogre was refused for a 3rd
    level party while a 20-hit-point creature with a +12 attack walked through.
    XP does not guess -- it is the same table the SRD uses -- so the budget is
    stated once and every creature is priced by its challenge rating.
    """

    levels = pricing.levels
    return {
        "xp_budget": pricing.budget.party_budget(levels, "moderate"),
        "xp_high": pricing.budget.party_budget(levels, "high"),
        "max_cr": max(int(level) for level in levels) + pricing.budget.guards.cr_above_party_max,
        "max_enemies": min(MAX_TEMPORARY_ENEMIES, max(1, len(levels) * 2)),
    }


def require_statblock_matches_cr(pricing: EncounterPricing, enemy: Mapping[str, Any]) -> None:
    """Refuse a stat block that claims a CR its own numbers contradict.

    This is a consistency check, not a second difficulty rule: the price already
    decides whether the fight may happen. What it cannot catch is a model that
    writes a 300-hit-point creature and labels it CR 1/8, because the price is
    computed from the label. Peers are our own catalog creatures at that CR, so
    there is no table to transcribe and the bounds widen as the catalog grows.
    """

    bounds = peer_bounds(pricing.catalog, enemy.get("cr"))
    if bounds is None:
        # 目录里没有这个 CR 的样本就不编造上界：编出来的数字会误杀合法怪物。
        return
    label = f"CR {enemy.get('cr')}"
    hp = int(enemy.get("hp") or 0)
    if hp > bounds.max_hp * CR_TOLERANCE:
        raise ValueError(
            f"敌人生命值（{hp}）与所报{label}不符：SRD 同 CR 怪物的最高生命值是 "
            f"{bounds.max_hp}"
        )
    armor_class = int(enemy.get("armor_class") or 0)
    if armor_class > bounds.max_armor_class + CR_FLAT_TOLERANCE:
        raise ValueError(
            f"敌人护甲等级（{armor_class}）与所报{label}不符：SRD 同 CR 怪物的最高护甲是 "
            f"{bounds.max_armor_class}"
        )
    for attack in enemy.get("attacks") or []:
        if not isinstance(attack, Mapping):
            continue
        attack_bonus = int(attack.get("attack_bonus") or 0)
        if attack_bonus > bounds.max_attack_bonus + CR_FLAT_TOLERANCE:
            raise ValueError(
                f"敌人攻击加值（+{attack_bonus}）与所报{label}不符：SRD 同 CR 怪物的最高加值是 "
                f"+{bounds.max_attack_bonus}"
            )
        average = average_of(attack.get("damage"))
        if average > bounds.max_average_damage * CR_TOLERANCE:
            raise ValueError(
                f"敌人单次攻击平均伤害（{average:g}）与所报{label}不符：SRD 同 CR 怪物的最高值是 "
                f"{bounds.max_average_damage:g}"
            )


def validate_temporary_encounter_balance(
    pricing: EncounterPricing, proposal: Mapping[str, Any],
) -> GateResult:
    """Price a proposal against the party; refuse only what must be refused.

    Same rule as ``combat.start``: the budget caps a fight, it does not decide
    how one is composed. A proposal that lands in ``high`` is reported as high
    and allowed -- the model was asked for "normal" and the GM can see the
    number -- while one that trips a hard guard is refused outright.
    """

    limits = temporary_encounter_budget(pricing)
    enemies = proposal.get("enemies")
    if not isinstance(enemies, list):
        raise ValueError("临时遭遇敌人数据无效")
    if len(enemies) > limits["max_enemies"]:
        raise ValueError(f"临时遭遇敌人数超过当前队伍的上限（{limits['max_enemies']}）")
    result = pricing.price(enemies)
    if result.unpriced:
        raise ValueError("敌人缺少可定价的挑战等级：" + "、".join(result.unpriced))
    if result.verdict is None:  # pragma: no cover - unreachable with unpriced empty
        raise ValueError("临时遭遇无法定价")
    if result.verdict.blocked:
        raise ValueError("；".join(result.verdict.reasons))
    for enemy in enemies:
        if isinstance(enemy, Mapping):
            require_statblock_matches_cr(pricing, enemy)
    return result


def validate_final_temporary_enemies(
    pricing: EncounterPricing, enemies: Any,
) -> GateResult:
    """``combat.start`` 确认入口：对 GM 编辑并展开后的最终敌人重走临时遭遇边界。

    服务端不信任 AI 原始预览，也不信任前端的"已校验"标记；id 格式/唯一性、
    字段类型与伤害公式由 combat.start 现有的 ``validate_enemy_profiles`` 负责，
    这里在其之上复用生成期同一套收紧范围与定价。只校验、不改写，任何越界都
    整场拒绝，绝不部分开战。
    """

    if not isinstance(enemies, list) or not 1 <= len(enemies) <= MAX_TEMPORARY_ENEMIES:
        raise ValueError(f"临时遭遇需要 1 到 {MAX_TEMPORARY_ENEMIES} 个敌人")
    checked: list[dict[str, Any]] = []
    for enemy in enemies:
        if not isinstance(enemy, Mapping):
            raise ValueError("敌人数据无效")
        label = str(enemy.get("name") or "") or "敌人"
        profile: dict[str, Any] = {
            "cr": normalize_cr(enemy.get("cr")),
            **{
                field_name: coerce_bounded_int(
                    enemy.get(field_name), field_name, bounds,
                    ENEMY_FIELD_DEFAULTS.get(field_name),
                )
                for field_name, bounds in ENEMY_FIELD_BOUNDS.items()
            },
        }
        raw_attacks = enemy.get("attacks")
        if not isinstance(raw_attacks, list) or not 1 <= len(raw_attacks) <= 3:
            raise ValueError(f"敌人 {label} 需要 1 到 3 个攻击")
        attacks: list[dict[str, Any]] = []
        for raw_attack in raw_attacks:
            if not isinstance(raw_attack, Mapping):
                raise ValueError(f"敌人 {label} 的攻击数据无效")
            attack: dict[str, Any] = {
                "attack_bonus": coerce_bounded_int(
                    raw_attack.get("attack_bonus"), "attack_bonus",
                    ATTACK_FIELD_BOUNDS["attack_bonus"],
                ),
                "damage": str(raw_attack.get("damage") or "").strip()[:40],
                "range": coerce_bounded_int(
                    raw_attack.get("range"), "range",
                    ATTACK_FIELD_BOUNDS["range"], ATTACK_FIELD_DEFAULTS["range"],
                ),
            }
            attack["long_range"] = coerce_bounded_int(
                raw_attack.get("long_range"), "long_range",
                ATTACK_FIELD_BOUNDS["long_range"], attack["range"],
            )
            attacks.append(attack)
        profile["attacks"] = attacks
        passthrough_statblock_facts(enemy, profile)
        checked.append(profile)
    # 定价与生成期完全同一份实现。
    return validate_temporary_encounter_balance(pricing, {"enemies": checked})
