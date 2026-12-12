"""Declarations for mechanically activating a carried item."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

POTION_ITEM_TYPE = "potion"
ACTIVATION_COSTS = frozenset({"action", "bonus_action"})
ACTIVATION_TARGETS = frozenset({"self", "ally"})
_ACTIVATION_KEYS = frozenset({"cost", "target", "effect", "charge_cost"})
_EFFECT_KEYS = frozenset({"mode", "healing"})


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


def validate_worn_declaration(item: Mapping[str, Any]) -> None:
    """Validate ``item.worn``; fail closed on anything IT-1 cannot run.

    The vocabulary lives in ``items.worn`` next to the only consumer, so the
    loader and the runtime cannot drift about which modes exist.
    """

    from .worn import (
        MAX_WORN_BONUS, MIN_WORN_BONUS, WEAPON_ONLY_MODES, WORN_APPLIES_TO,
        WORN_MODE_KEYS, WORN_MODES,
    )

    if not isinstance(item, Mapping):
        raise ItemActivationError("item must be an object")
    if "worn" not in item:
        return
    rows = item["worn"]
    if not isinstance(rows, list):
        raise ItemActivationError("worn must be an array")
    item_type = str(item.get("item_type") or "")
    seen: set[str] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ItemActivationError(f"worn[{index}] must be an object")
        mode = row.get("mode")
        if mode not in WORN_MODES:
            raise ItemActivationError(f"unknown worn mode: {mode!r}")
        unknown = sorted(set(row) - WORN_MODE_KEYS[mode])
        if unknown:
            raise ItemActivationError(f"unknown worn field: {unknown[0]}")
        value = row.get("value")
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not MIN_WORN_BONUS <= value <= MAX_WORN_BONUS
        ):
            raise ItemActivationError("worn.value must be an integer between 1 and 3")
        if row.get("applies_to") not in WORN_APPLIES_TO:
            raise ItemActivationError("worn.applies_to must be this_weapon")
        if mode in WEAPON_ONLY_MODES and item_type != "weapon":
            raise ItemActivationError(f"worn mode {mode} is only allowed on a weapon")
        if mode in seen:
            raise ItemActivationError(f"duplicate worn mode: {mode}")
        seen.add(mode)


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

    for item in bundle.list("item"):
        if not isinstance(item, Mapping):
            raise ItemActivationError("item must be an object")
        item_id = str(item.get("id") or "<unknown>")
        activation = validate_activation_declaration(item)
        validate_consumable_declaration(item)
        # 穿戴效果是纯投影：形状写错必须在这里失败，不能等到第一次攻击。
        validate_worn_declaration(item)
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


def validate_activation_declaration(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """Validate ``item.activation`` and return a normalised copy.

    Items without an activation declaration return ``None``; every declared
    key is whitelisted so content errors fail closed instead of being ignored.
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
        raise ItemActivationError("activation.target must be self or ally")
    effect = declaration.get("effect")
    if not isinstance(effect, Mapping):
        raise ItemActivationError("activation.effect must be an object")
    unknown = sorted(set(effect) - _EFFECT_KEYS)
    if unknown:
        raise ItemActivationError(f"unknown activation.effect field: {unknown[0]}")
    if effect.get("mode") != "healing":
        raise ItemActivationError("activation.effect.mode must be healing")
    healing = effect.get("healing")
    from ..combat.catalog import DICE_RE

    if not isinstance(healing, str) or DICE_RE.fullmatch(healing) is None:
        raise ItemActivationError("activation.effect.healing must be a dice formula")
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
        "effect": {"mode": "healing", "healing": healing},
        "charge_cost": charge_cost,
    }
