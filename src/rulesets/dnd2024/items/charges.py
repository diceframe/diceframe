"""Charge budgets for charged magic items.

``max`` lives in the bundle declaration; the only mutable runtime value is
``canonical.equipment.item_state[instance_id].charges.current``.  The key is
the item instance id: two copies of the same charged item keep independent
budgets and recharge independently.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from typing import Any

from src.engine.dice_rng import server_rng

logger = logging.getLogger(__name__)

CHARGES_KEYS = frozenset({"max"})
RECHARGE_KEYS = frozenset({"on", "amount"})
RECHARGE_TRIGGERS = frozenset({"dawn", "short_rest", "none"})
DESTROY_KEYS = frozenset({"die", "threshold"})
_RECHARGE_TRIGGER_TO_REST = {"dawn": "long", "short_rest": "short"}
#: 恢复量专用的骰式：比伤害骰多一个 ``d3``。SRD 5.2.1 里有 14 条魔法物品在
#: 黎明回充 ``1d3``（Cube of Force、Helm of Teleportation 等），而伤害/治疗
#: 骰仍走 ``combat.catalog.DICE_RE``（不含 d3）——放开的只是充能恢复这一格，
#: 不是把 d3 扩散到所有骰式。
RECHARGE_DICE_RE = re.compile(r"^[1-9]\d*d(?:3|4|6|8|10|12|20)(?:\+[1-9]\d*)?$")


class ChargesError(ValueError):
    """Raised when charge declarations or runtime state are unusable."""


def _dice_amount(formula: str) -> tuple[int, int, int]:
    if RECHARGE_DICE_RE.fullmatch(formula) is None:
        raise ChargesError("recharge amount must be a positive integer or dice formula")
    count, sides = formula.split("d", 1)
    bonus = 0
    if "+" in sides:
        sides, _, raw_bonus = sides.partition("+")
        bonus = int(raw_bonus)
    return int(count), int(sides), bonus


def validate_charges_declaration(item: Mapping[str, Any]) -> int | None:
    """Return the declared maximum for ``item.charges``, or ``None``."""

    if not isinstance(item, Mapping):
        raise ChargesError("item must be an object")
    if "charges" not in item:
        return None
    declaration = item["charges"]
    if not isinstance(declaration, Mapping):
        raise ChargesError("charges must be an object")
    unknown = sorted(set(declaration) - CHARGES_KEYS)
    if unknown:
        raise ChargesError(f"unknown charges field: {unknown[0]}")
    maximum = declaration.get("max")
    if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 1:
        raise ChargesError("charges.max must be a positive integer")
    return maximum


def validate_recharge_declaration(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """Validate ``item.recharge`` and return ``{"on", "amount"}``."""

    if not isinstance(item, Mapping):
        raise ChargesError("item must be an object")
    if "recharge" not in item:
        return None
    declaration = item["recharge"]
    if not isinstance(declaration, Mapping):
        raise ChargesError("recharge must be an object")
    unknown = sorted(set(declaration) - RECHARGE_KEYS)
    if unknown:
        raise ChargesError(f"unknown recharge field: {unknown[0]}")
    trigger = declaration.get("on")
    if trigger not in RECHARGE_TRIGGERS:
        raise ChargesError("recharge.on must be dawn, short_rest, or none")
    if trigger == "none":
        if "amount" in declaration:
            raise ChargesError("recharge.on none does not accept amount")
        return {"on": "none"}
    amount = declaration.get("amount", 1)
    if isinstance(amount, bool) or not isinstance(amount, (int, str)):
        raise ChargesError("recharge.amount must be a positive integer or dice formula")
    if isinstance(amount, int):
        if amount < 1:
            raise ChargesError("recharge.amount must be a positive integer")
        return {"on": trigger, "amount": amount}
    if RECHARGE_DICE_RE.fullmatch(amount) is None:
        raise ChargesError("recharge.amount must be a positive integer or dice formula")
    return {"on": trigger, "amount": amount}


def recharge_upper_bound(declaration: Mapping[str, Any]) -> int | None:
    """The most charges one recharge of this declaration can restore.

    ``None`` when the declaration restores nothing (``on: "none"``).  Dice need
    the ceiling, because "regains 1d6+4" on a 4-charge item is not a generous
    recharge -- it is a declaration that cannot happen at the table.  Clamping
    it silently would hide the data error behind a full pool on every rest.
    """

    amount = declaration.get("amount")
    if isinstance(amount, bool):
        return None
    if isinstance(amount, int):
        return amount
    if not isinstance(amount, str):
        return None
    count, sides, bonus = _dice_amount(amount)
    return count * sides + bonus


def item_charges_max(item: Mapping[str, Any]) -> int | None:
    """Declared maximum charges, or ``None`` when the item has none."""

    return validate_charges_declaration(item)


def validate_destroy_declaration(item: Mapping[str, Any]) -> dict[str, Any] | None:
    """Validate ``item.destroy_on_empty`` and return ``{"die", "threshold"}``.

    The die is fixed at ``1d20`` so the roll is always auditable against a
    single event shape; only the "at or below this roll the item is
    destroyed" threshold is content-configurable.
    """

    if not isinstance(item, Mapping):
        raise ChargesError("item must be an object")
    if "destroy_on_empty" not in item:
        return None
    declaration = item["destroy_on_empty"]
    if not isinstance(declaration, Mapping):
        raise ChargesError("destroy_on_empty must be an object")
    unknown = sorted(set(declaration) - DESTROY_KEYS)
    if unknown:
        raise ChargesError(f"unknown destroy_on_empty field: {unknown[0]}")
    die = declaration.get("die", "1d20")
    if die != "1d20":
        raise ChargesError("destroy_on_empty.die must be 1d20")
    threshold = declaration.get("threshold", 1)
    if isinstance(threshold, bool) or not isinstance(threshold, int):
        raise ChargesError("destroy_on_empty.threshold must be an integer")
    if not 1 <= threshold <= 20:
        raise ChargesError("destroy_on_empty.threshold must be between 1 and 20")
    return {"die": "1d20", "threshold": threshold}


def should_check_destroy(item: Mapping[str, Any], remaining_charges: int | None) -> bool:
    """True only when a declared item is exactly emptied by this activation."""

    if remaining_charges is None:
        return False
    return validate_destroy_declaration(item) is not None and remaining_charges == 0


def destroy_check_events(
    item: Mapping[str, Any],
    *,
    actor_id: str,
    item_ref: str,
    instance_id: str = "",
    remaining_charges: int | None,
    rng: Any,
) -> list[dict[str, Any]]:
    """Roll the destroy check once when this activation emptied the item.

    Returns ``[]`` without consuming any random number when the item declares
    no ``destroy_on_empty`` or still has charges left — the sentinel-die
    contract: an item that cannot be destroyed must not shift the RNG.
    """

    if not should_check_destroy(item, remaining_charges):
        return []
    declaration = validate_destroy_declaration(item)
    if declaration is None:  # pragma: no cover - guarded by should_check_destroy
        return []
    threshold = int(declaration["threshold"])
    roll = int(rng.randint(1, 20))
    destroyed = roll <= threshold
    events: list[dict[str, Any]] = [{
        "type": "dnd2024.item.destroy_check",
        "actor_id": actor_id,
        "item_ref": item_ref,
        "instance_id": instance_id,
        "roll": roll,
        "threshold": threshold,
        "destroyed": destroyed,
    }]
    if destroyed:
        events.append({
            "type": "dnd2024.item.destroyed",
            "actor_id": actor_id,
            "item_ref": item_ref,
            "instance_id": instance_id,
        })
    return events


def charges_of(canonical: Mapping[str, Any], instance_id: str) -> int | None:
    """Current charges for one item instance, ``None`` when uninitialised."""

    equipment = canonical.get("equipment")
    if not isinstance(equipment, Mapping):
        return None
    item_state = equipment.get("item_state")
    if not isinstance(item_state, Mapping):
        return None
    state = item_state.get(instance_id)
    if not isinstance(state, Mapping):
        return None
    charges = state.get("charges")
    if not isinstance(charges, Mapping):
        return None
    current = charges.get("current")
    if isinstance(current, bool) or not isinstance(current, int) or current < 0:
        return None
    return current


def spend_charges(current: int, amount: int, maximum: int) -> int:
    """Pure charge spend: validate the budget and return the new current value."""

    for value in (current, amount, maximum):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ChargesError("charge values must be integers")
    if maximum < 0 or current < 0 or current > maximum:
        raise ChargesError("item charges are outside the declared maximum")
    if amount < 1:
        raise ChargesError("charge cost must be a positive integer")
    if current < amount:
        raise ChargesError("not enough charges")
    return current - amount


#: Use Magic Device 的充能免收：每次"会消耗充能"的属性使用掷一次 d6。
USE_MAGIC_DEVICE = "use_magic_device"
CHARGE_WAIVE_KEY = "charge_waive_on_d6"


def charge_waiver_roll(
    canonical: Any, resolver: Any, rng: Any,
) -> tuple[int, int] | None:
    """One d6 for Use Magic Device, or ``None`` when no roll should happen.

    ``None`` is load-bearing: a table without the feature must keep its RNG
    stream unchanged, and "no charges spent" / "not a charge-spending property"
    never reach here at all.  The threshold comes from the declaration rather
    than a constant, so 6 is data that one feature owns.
    """

    if resolver is None or not resolver.has_feature(canonical, USE_MAGIC_DEVICE):
        return None
    threshold = resolver.feature_value(
        canonical, USE_MAGIC_DEVICE, CHARGE_WAIVE_KEY, 0,
    )
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, int)
        or not 2 <= threshold <= 6
    ):
        # 声明缺失或越界：按普通扣费处理，而不是"免收但没掷骰"。
        return None
    return int(rng.randint(1, 6)), threshold


def charge_spend_events(
    *,
    character: Any,
    features: Any,
    actor_id: str,
    item_ref: str,
    instance_id: str,
    declared: int,
    rng: Any,
) -> tuple[int, list[dict[str, Any]]]:
    """Spend a declared charge price, with the Use Magic Device waiver roll.

    Returns ``(spent, events)``.  ``spent`` is 0 when the waiver waived the
    charge and equals ``declared`` otherwise; callers pass it on to the later
    destroy check and never re-derive it.  This is the only implementation of
    the waiver roll plus the ``charge_roll`` / ``charge_spent`` event pair, so
    combat activation, exploration activation and hit-trigger item riders can
    never disagree about how much was actually spent.

    ``declared <= 0`` is a free use of the property: it rolls no dice and emits
    nothing, so a table without the feat keeps its RNG stream unchanged.
    """

    if declared <= 0:
        return 0, []
    spent = int(declared)
    events: list[dict[str, Any]] = []
    waiver = charge_waiver_roll(character, features, rng)
    if waiver is not None:
        roll, threshold = waiver
        waived = roll >= threshold
        if waived:
            spent = 0
        # 掷了就要留骰迹：1–5 与 6 的区别必须能从事件流里读出来，
        # 否则"每次只掷一次"和"根本没掷"无法区分。
        events.append({
            "type": "dnd2024.item.charge_roll",
            "actor_id": actor_id,
            "item_ref": item_ref, "instance_id": instance_id,
            "declared": int(declared),
            "roll": roll,
            "threshold": threshold,
            "waived": waived,
        })
    if spent:
        events.append({
            "type": "dnd2024.item.charge_spent",
            "actor_id": actor_id,
            "item_ref": item_ref, "instance_id": instance_id,
            "amount": spent,
        })
    return spent, events


def _held_pairs(
    canonical: Mapping[str, Any], held: Any,
) -> list[tuple[str, str]]:
    """Normalize held-instance input to ``(instance_id, item_ref)`` pairs.

    Accepted shapes: mapping ``{instance_id: item_ref}``, or an iterable of
    ``(instance_id, item_ref)`` pairs / entries with those keys.  A legacy plain
    item ref is accepted only as a compatibility path and keyed by itself,
    matching pre-instance canonical state.
    """

    pairs: list[tuple[str, str]] = []
    if isinstance(held, Mapping):
        for key, value in held.items():
            pairs.append((str(key), str(value)))
        return pairs
    if not isinstance(held, Iterable):
        return pairs
    for entry in held:
        if isinstance(entry, Mapping):
            pairs.append((
                str(entry.get("instance_id") or ""),
                str(entry.get("item_ref") or ""),
            ))
        elif isinstance(entry, (tuple, list)) and len(entry) == 2:
            pairs.append((str(entry[0] or ""), str(entry[1] or "")))
        elif isinstance(entry, str):
            text = entry.strip()
            if "@" in text:
                base, _, instance_id = text.partition("@")
                pairs.append((instance_id, base))
            else:
                pairs.append((text, text))
    return [(key, ref) for key, ref in pairs if key and ref]


def _ref_for_held_key(
    canonical: Mapping[str, Any], key: str, held_map: Mapping[str, str],
) -> str:
    if key in held_map:
        return held_map[key]
    if key.startswith("inst-"):
        equipment = canonical.get("equipment")
        items = equipment.get("items") if isinstance(equipment, Mapping) else None
        if isinstance(items, list):
            for entry in items:
                if (
                    isinstance(entry, Mapping)
                    and str(entry.get("instance_id") or "") == key
                ):
                    return str(entry.get("item_ref") or "")
    return key


def initialize_item_state(
    canonical: dict[str, Any], bundle: Any, held_instances: Any,
) -> bool:
    """Initialise missing charge state for held instances; never reset charges.

    Only single-copy instances are initialised; stacks of a charged item have
    already been split by reconciliation.
    """

    equipment = canonical.get("equipment")
    existing = equipment.get("item_state") if isinstance(equipment, Mapping) else None
    if existing is not None and not isinstance(existing, dict):
        logger.warning("D&D2024 item_state is not an object; skipping charges")
        return False
    state = existing
    changed = False
    pairs = sorted(set(_held_pairs(canonical, held_instances)))
    for instance_id, item_ref in pairs:
        item_id = str(item_ref).removeprefix("item:")
        item = bundle.get("item", item_id) if bundle is not None else None
        if not isinstance(item, Mapping):
            continue
        try:
            maximum = validate_charges_declaration(item)
        except ChargesError as exc:
            logger.warning("D&D2024 item charge declaration rejected: %s", exc)
            continue
        if maximum is None or (state is not None and instance_id in state):
            continue
        if state is None:
            equipment = canonical.setdefault("equipment", {})
            state = {}
            equipment["item_state"] = state
        state[instance_id] = {"charges": {"current": maximum}}
        changed = True
    return changed


def recharge_for_rest(
    canonical: dict[str, Any], bundle: Any, held_instances: Any, rest: str,
    *, rng: Any | None = None,
) -> list[dict[str, Any]]:
    """Recharge held instances whose declaration matches this rest.

    Returns audit events and mutates only ``charges.current`` in canonical state.
    One item's unusable state is contained to that item: the rest still finishes
    and the skip shows up as a ``recharge_item.skipped`` event.

    ``held_instances`` may be a mapping ``{instance_id: item_ref}`` or an
    iterable of the same pairs; a legacy plain ref set is still accepted when
    it matches the canonical state keys directly.

    ``rng`` is the entropy source for dice-shaped recharge amounts; it defaults
    to :func:`server_rng` because the rest service does not own entropy today.
    One source is resolved for the whole rest, not one per item.
    """

    if rest not in {"short", "long"}:
        raise ChargesError("rest must be short or long")
    source = rng if rng is not None else server_rng()
    equipment = canonical.get("equipment")
    item_state = equipment.get("item_state") if isinstance(equipment, Mapping) else None
    if not isinstance(item_state, dict):
        return []
    pairs = _held_pairs(canonical, held_instances)
    held_map = {key: ref for key, ref in pairs}
    held_keys = set(held_map)
    plans: list[tuple[str, str, str, dict[str, Any], int, int, list[int]]] = []
    skipped: list[dict[str, Any]] = []
    for key in sorted(item_state):
        if key not in held_keys:
            continue
        item_ref = _ref_for_held_key(canonical, key, held_map)
        instance_id = key if str(key).startswith("inst-") else ""
        base_ref = item_ref.split("@", 1)[0]
        item_id = base_ref.removeprefix("item:")
        item = bundle.get("item", item_id) if bundle is not None else None
        if not isinstance(item, Mapping):
            # 内容被删除后残留的 canonical 状态：忽略，不恢复也不报错。
            continue
        declaration = validate_recharge_declaration(item)
        if declaration is None or declaration["on"] == "none":
            continue
        if _RECHARGE_TRIGGER_TO_REST[declaration["on"]] != rest:
            continue
        maximum = validate_charges_declaration(item)
        if maximum is None:
            raise ChargesError(f"{key} declares recharge without charges")
        state = item_state[key]
        charges = state.get("charges") if isinstance(state, dict) else None
        if not isinstance(charges, dict):
            # 单件状态损坏不能拖垮整次休息：跳过这件并留下可审计记录。
            logger.warning(
                "D&D2024 charge state is not an object for %s; skipped recharge", key,
            )
            skipped.append({
                "item_ref": base_ref, "instance_id": instance_id,
                "reason": "charges_not_initialized",
            })
            continue
        current = charges.get("current")
        if isinstance(current, bool) or not isinstance(current, int) or current < 0:
            # Corrupt legacy value for this one item: skip it without failing
            # the rest of the rest.  No value is invented or truncated, but the
            # skip is recorded so the bad value is not invisible.
            logger.warning(
                "D&D2024 charge state rejected for %s: current=%r", key, current,
            )
            skipped.append({
                "item_ref": base_ref, "instance_id": instance_id,
                "reason": "invalid_current",
            })
            continue
        before = current
        if current > maximum:
            # The content's maximum changed under an old save.  Clamp explicitly
            # and keep the original value in the audit event instead of silently
            # rewriting it or aborting the whole rest.
            current = maximum
        amount = declaration["amount"]
        rolls: list[int] = []
        if isinstance(amount, str):
            count, sides, bonus = _dice_amount(amount)
            rolls = [source.randint(1, sides) for _ in range(count)]
            gained = sum(rolls) + bonus
        else:
            gained = amount
        after = min(maximum, current + max(0, gained))
        if after == current and before == current:
            continue
        plans.append((key, base_ref, instance_id, charges, before, after, rolls))

    # 先校验并算完全部条目，再统一写入；后续条目损坏时不得留下部分回充。
    events: list[dict[str, Any]] = []
    for key, base_ref, instance_id, charges, current, after, rolls in plans:
        charges["current"] = after
        events.append({
            "type": "recharge_item",
            "item_ref": base_ref,
            "instance_id": instance_id,
            "before": current,
            "after": after,
            "rolls": rolls,
        })
    for entry in skipped:
        events.append({"type": "recharge_item.skipped", **entry})
    return events
