"""Canonical D&D 2024 monster stat-block schema shared by combat and catalogs.

One MM-shaped record feeds both sides of the boundary:

* the authoritative combat validation (``validate_enemy_profiles``) accepts the
  enemy-profile keys declared here;
* content-pack monster / npc_statblock records use the same keys minus the
  instance-only runtime fields, and delegate their mechanics validation to the
  combat validator.

Keeping the key set and the ability-score contract here (instead of copying
them into ``content.contracts``) means a field the engine learns to settle is
available to catalogs without a second whitelist to update.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any

DAMAGE_DICE_RE = re.compile(r"^[1-9]\d*d(?:4|6|8|10|12|20)(?:\+[1-9]\d*)?$")

ABILITY_SCORES = ("str", "dex", "con", "int", "wis", "cha")

CREATURE_TYPES = frozenset({
    "aberration", "beast", "celestial", "construct", "dragon", "elemental",
    "fey", "fiend", "giant", "humanoid", "monstrosity", "ooze", "plant", "undead",
})

# S0-MM1：敌人契约的已知字段（MM 2024 stat block 形状）。未知字段一律拒绝。
ENEMY_KEYS = frozenset({
    "id", "name", "description", "profile_id", "source_ref", "creature_type",
    "hp", "max_hp", "armor_class", "speed", "speeds", "size", "position",
    "initiative_modifier", "counterspell_dc", "abilities", "saving_throws",
    "attacks", "senses", "resist_damage_types", "immune_damage_types",
    "vulnerable_damage_types", "condition_immunities", "cr", "xp",
    "skills", "languages", "proficiency_bonus", "hit_dice", "subtype",
    "passive_perception",
    # S0-MM3b：动作容器。Multiattack 不是"攻击"，它有自己的一次动作预算。
    "actions",
    # S0-MM3d：特质容器。闭集 id，未知即拒绝。
    "traits",
    # S0-MM6：反应容器。规则字段，不是内容缺口标记。
    "reactions",
    # MONSTER-ABILITIES S0：数据驱动的自定义怪物能力规则（闭集，缺省合法）。
    "ability_rules",
    # MONSTER-LEGENDARY S0：传奇动作是回合外的独立池与窗口，不属于动作经济。
    "legendary_action_uses",
    "legendary_actions",
})

# 只属于"一次战斗里的实例"，不是印刷出来的 stat block 事实。
RUNTIME_ONLY_KEYS = frozenset({
    "id", "max_hp", "position", "initiative_modifier", "counterspell_dc",
})

# 内容包 monster / npc_statblock 可写的 stat block 字段（身份字段另行处理）。
STATBLOCK_PROFILE_KEYS = ENEMY_KEYS - RUNTIME_ONLY_KEYS

# V1 目录变体的作者字段：只存在于内容记录层，绝不加入 ENEMY_KEYS /
# STATBLOCK_PROFILE_KEYS，也不进入战斗状态或 validate_enemy_profiles。
VARIANT_AUTHOR_KEYS = frozenset({"base", "overrides"})

# 变体 / 遭遇条目覆写只改机制字段：身份、展示名、描述与 provenance 由记录
# 自己的顶层字段负责（或从 base 继承），不能通过平铺覆写改写。
STATBLOCK_OVERRIDE_EXCLUDED_KEYS = frozenset({
    "profile_id", "statblock_id", "name", "description", "source_ref",
})

# 平铺覆写允许的键：从 canonical stat block 字段派生，禁止第二份字段表。
# 运行时字段（id/max_hp/position/initiative_modifier/counterspell_dc）已不在
# STATBLOCK_PROFILE_KEYS 里，因此天然不在覆写白名单内。
STATBLOCK_OVERRIDE_KEYS = STATBLOCK_PROFILE_KEYS - STATBLOCK_OVERRIDE_EXCLUDED_KEYS

_PROFILE_ID_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")


class StatblockSchemaError(ValueError):
    """A stat-block fact does not match the shared canonical schema."""


def valid_profile_id(value: Any) -> bool:
    return isinstance(value, str) and _PROFILE_ID_RE.fullmatch(value) is not None


def validate_abilities(value: Any, label: str) -> dict[str, int]:
    """Validate the six ability scores of one stat block.

    The combat contract does not place a numeric range on stat-block ability
    scores today (some shipped SRD rows carry parsed oddities), so this helper
    enforces only the structural fact: all six scores exist as integers.
    """

    if not isinstance(value, dict) or set(value) != set(ABILITY_SCORES):
        raise StatblockSchemaError(
            f"{label} must contain exactly {', '.join(ABILITY_SCORES)}"
        )
    normalized: dict[str, int] = {}
    for score in ABILITY_SCORES:
        number = value[score]
        if isinstance(number, bool) or not isinstance(number, int):
            raise StatblockSchemaError(f"{label}.{score} must be an integer")
        normalized[score] = number
    return normalized


def apply_statblock_overrides(
    base: Mapping[str, Any],
    overrides: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Flat, whole-value override merge: no deep merge, never mutates inputs.

    Every override key replaces the base value as a whole (arrays and objects
    included); there is no delete operator (clear a collection by replacing it
    with ``[]`` / ``{}``).  ``override`` keys are validated against
    :data:`STATBLOCK_OVERRIDE_KEYS` and may not be ``null``; nested mechanics
    validity is left to the full stat-block validator after the merge.
    """

    merged = copy.deepcopy(dict(base))
    if overrides is None:
        return merged
    if not isinstance(overrides, Mapping):
        raise StatblockSchemaError("overrides must be an object")
    for key, value in overrides.items():
        name = str(key)
        if name not in STATBLOCK_OVERRIDE_KEYS:
            raise StatblockSchemaError(
                f"overrides.{name} is not an overridable stat block field"
            )
        if value is None:
            raise StatblockSchemaError(f"overrides.{name} must not be null")
        merged[name] = copy.deepcopy(value)
    return merged


def profile_to_enemy_profile(record: dict[str, Any], identity: str) -> dict[str, Any]:
    """Project a validated content-pack stat block into a combat enemy profile.

    The record already carries only canonical profile keys; the combat
    validator owns the mechanics rules, so this helper only supplies the
    instance identity and strips the npc-only identity key.
    """

    enemy = copy.deepcopy(record)
    enemy.pop("statblock_id", None)
    enemy["id"] = identity
    return enemy
