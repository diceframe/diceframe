"""Carrying capacity and carried weight derivation (SRD 5.2.1 p188).

Pure functions over canonical facts: no persistence, no combat dependency and
no speed/condition side effects.  2024 Carrying Capacity only defines the two
thresholds below; it has no 2014-style encumbrance tiers, so nothing here
marks a character encumbered or slows them down.  A table that drags, lifts
or pushes more than the carrying capacity has Speed at most 5 feet -- that is
a GM ruling, not a derived field this module writes.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from ..items.composition import item_definition_id, resolve_item

#: Size rows in increasing order; carrying capacity moves up from the actual
#: row by ``size_steps`` (Powerful Build) and caps at the last row.
SIZE_ORDER = ("tiny", "small", "medium", "large", "huge", "gargantuan")
SIZE_CARRY_MULTIPLIERS: dict[str, Decimal] = {
    "tiny": Decimal("0.5"),
    "small": Decimal("1"),
    "medium": Decimal("1"),
    "large": Decimal("2"),
    "huge": Decimal("4"),
    "gargantuan": Decimal("8"),
}
#: Both tables are ``STR x 15`` and ``STR x 30`` on Small/Medium; each size row
#: doubles or halves from there (Tiny is half).  Push/drag/lift never takes
#: ``size_steps``: Powerful Build changes only carrying capacity.
_CARRY_BASE_PER_STRENGTH = Decimal("15")
_PUSH_BASE_PER_STRENGTH = Decimal("30")
_COINS_PER_POUND = Decimal("50")
_TWO_PLACES = Decimal("0.01")


def _normalize_size(size: Any) -> str:
    return str(size or "").strip().lower()


def _valid_strength(strength: Any) -> int | None:
    if isinstance(strength, bool) or not isinstance(strength, int):
        return None
    if strength < 0:
        return None
    return strength


def _valid_steps(size_steps: Any) -> int:
    if isinstance(size_steps, bool) or not isinstance(size_steps, int):
        return 0
    return max(0, size_steps)


def size_carry_multiplier(size: str) -> Decimal:
    """The carrying-capacity row multiplier for ``size``; unknown -> 0."""

    return SIZE_CARRY_MULTIPLIERS.get(_normalize_size(size), Decimal(0))


def carrying_capacity_lb(strength: Any, size: str, size_steps: int = 0) -> Decimal:
    """Carrying capacity in pounds: STR x 15 x the row multiplier.

    ``size_steps`` counts the character as larger for this value only and
    stops at Gargantuan.  An unknown size, a non-integer or negative Strength
    yields 0 (fail closed, never guessed).
    """

    score = _valid_strength(strength)
    actual = _normalize_size(size)
    if score is None or actual not in SIZE_ORDER:
        return Decimal(0)
    index = SIZE_ORDER.index(actual) + _valid_steps(size_steps)
    counted = SIZE_ORDER[min(index, len(SIZE_ORDER) - 1)]
    return score * _CARRY_BASE_PER_STRENGTH * SIZE_CARRY_MULTIPLIERS[counted]


def push_drag_lift_lb(strength: Any, size: str) -> Decimal:
    """Weight a creature can drag, lift or push: STR x 30 x the actual row."""

    score = _valid_strength(strength)
    if score is None:
        return Decimal(0)
    multiplier = size_carry_multiplier(size)
    return score * _PUSH_BASE_PER_STRENGTH * multiplier


def _valid_weight(value: Any) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    exponent = amount.as_tuple().exponent
    if amount < 0 or (isinstance(exponent, int) and exponent < -6):
        return None
    return amount


def _coins_pounds(coins_gp: Any) -> Decimal:
    if isinstance(coins_gp, bool) or not isinstance(coins_gp, (int, float)):
        return Decimal(0)
    if isinstance(coins_gp, float) and not math.isfinite(coins_gp):
        return Decimal(0)
    try:
        coins = Decimal(str(coins_gp))
    except InvalidOperation:
        return Decimal(0)
    if coins < 0:
        return Decimal(0)
    return coins / _COINS_PER_POUND


def _canonical_item_ref(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    item_id = item_definition_id(raw)
    if not item_id or ":" in item_id:
        return ""
    return f"item:{item_id}"


def _row_qty(row: Mapping[str, Any]) -> int:
    raw = row.get("qty", 1)
    if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
        return 0
    return raw


def carried_weight_lb(
    bundle: Any, rows: Iterable[Mapping[str, Any]], coins_gp: Any = 0,
) -> tuple[Decimal, list[str]]:
    """Sum carried weight and list the carried refs whose weight is unknown.

    Each row is one owned item instance ``{item_ref, base_item_ref?, qty}``;
    the unit weight is multiplied by ``qty``.  Enchantment layers resolve to
    their base item through ``resolve_item`` so they inherit the base weight.
    Rows that cannot resolve, or whose item declares no (or an unusable)
    weight, contribute nothing to the total and are reported as canonical
    ``item:<id>`` refs instead -- unknown is never silently treated as zero.
    Gold pieces are 50 to a pound and count once.
    """

    total = _coins_pounds(coins_gp)
    unknown: set[str] = set()
    for row in rows or ():
        if not isinstance(row, Mapping):
            continue
        qty = _row_qty(row)
        if qty <= 0:
            continue
        item_ref = str(row.get("item_ref") or "")
        canonical = _canonical_item_ref(item_ref)
        if not item_ref:
            continue
        base_ref = row.get("base_item_ref")
        resolved = resolve_item(bundle, item_ref, base_ref)
        if resolved is None:
            if canonical:
                unknown.add(canonical)
            continue
        weight = _valid_weight(resolved.get("weight_lb"))
        if weight is None:
            # 一行是一件随身物品：附魔层与基座都没印重量时只报一次，
            # 否则展示层会把 1 件物品数成 2 件。
            unknown_ref = canonical or _canonical_item_ref(base_ref)
            if unknown_ref:
                unknown.add(unknown_ref)
            continue
        total += weight * qty
    return total, sorted(unknown)


def _json_number(value: Decimal) -> int | float:
    rounded = value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)
    if rounded == rounded.to_integral_value():
        return int(rounded)
    return float(rounded)


def carrying_state(
    bundle: Any,
    *,
    strength: Any,
    size: str,
    size_steps: int = 0,
    rows: Iterable[Mapping[str, Any]] = (),
    coins_gp: Any = 0,
) -> dict[str, Any]:
    """The canonical ``derived.carrying`` shape for one character snapshot.

    ``remaining_lb`` may be negative; ``over_capacity`` compares the exact
    unrounded weights.  It is only a complete verdict when
    ``unknown_weight_item_refs`` is empty -- callers surface that list rather
    than pretending an unknown item weighs nothing.
    """

    carried, unknown = carried_weight_lb(bundle, rows, coins_gp)
    capacity = carrying_capacity_lb(strength, size, size_steps)
    push = push_drag_lift_lb(strength, size)
    return {
        "carried_weight_lb": _json_number(carried),
        "carrying_capacity_lb": _json_number(capacity),
        "push_drag_lift_lb": _json_number(push),
        "remaining_lb": _json_number(capacity - carried),
        "over_capacity": carried > capacity,
        "unknown_weight_item_refs": unknown,
    }
