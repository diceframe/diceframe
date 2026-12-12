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
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..character.attunement import (
    AttunementError,
    canonical_item_ref,
    requires_attunement,
)

logger = logging.getLogger(__name__)

WORN_MODES = frozenset({"attack_bonus", "damage_bonus"})
# 每个 mode 的键集合必须**恰好**匹配：多一个键是写错的内容，不是可选扩展。
WORN_MODE_KEYS: dict[str, frozenset[str]] = {
    mode: frozenset({"mode", "value", "applies_to"}) for mode in WORN_MODES
}
WORN_APPLIES_TO = frozenset({"this_weapon"})
# 本片只有"用这件武器发动攻击"一种作用域；``all_attacks`` 归后续切片，
# 因此没有把词汇表留成空的兼容位。
WEAPON_ONLY_MODES = frozenset({"attack_bonus", "damage_bonus"})
MIN_WORN_BONUS = 1
MAX_WORN_BONUS = 3

# 魔法物品稀有度（DMG 2024）。``none`` 是"无稀有度"的显式写法，``varies``
# 覆盖"多种稀有度"条目；``artifact`` 是神器，规则书里有 11 条，必须能加载。
ITEM_RARITIES = frozenset({
    "none", "common", "uncommon", "rare", "very_rare", "legendary", "varies",
    "artifact",
})


@dataclass(frozen=True)
class WornEffects:
    """Aggregated passive bonuses, keyed by canonical item ref."""

    attack_bonus: dict[str, int] = field(default_factory=dict)
    damage_bonus: dict[str, int] = field(default_factory=dict)

    def as_payload(self) -> dict[str, dict[str, int]]:
        return {
            "attack_bonus": dict(self.attack_bonus),
            "damage_bonus": dict(self.damage_bonus),
        }


def _canonical_ref(value: Any) -> str:
    """Canonical ``item:<id>``, tolerating the legacy bare-id form.

    Anything that is not an item reference (``spell:x``, empty) yields ``""``:
    it is not a worn item, and guessing one would be worse than skipping it.
    """

    try:
        return canonical_item_ref(value)
    except AttunementError:
        # 旧存档可能只写裸 id；与 ``derivation._item_key`` 同一容忍取向，
        # 不在这里另立一套前缀判断。
        text = str(value or "").strip()
        return f"item:{text}" if text and ":" not in text else ""


def worn_effects(actor: Mapping[str, Any], bundle: Any) -> WornEffects:
    """Every passive effect the actor currently wears, in one pass."""

    equipment = [
        ref for ref in (_canonical_ref(raw) for raw in actor.get("equipment_refs") or [])
        if ref
    ]
    if not equipment:
        return WornEffects()
    attuned = {
        ref for ref in (_canonical_ref(raw) for raw in actor.get("attuned_refs") or [])
        if ref
    }
    attack: dict[str, int] = {}
    damage: dict[str, int] = {}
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
        rows = item.get("worn")
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            mode = row.get("mode")
            value = row.get("value")
            if mode not in WORN_MODES:
                continue
            if row.get("applies_to") not in WORN_APPLIES_TO:
                # 本片只实现 "this_weapon"；更宽的作用域宁可现在不给加值，
                # 也不能被当成"这件武器"悄悄生效。
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                continue
            if mode == "attack_bonus":
                attack[ref] = value
            else:
                damage[ref] = value
    return WornEffects(attack_bonus=attack, damage_bonus=damage)
