"""Out-of-combat item activation: what is offered, what is legal, what lands.

The three answers already exist for combat, and this module reuses the same
judgement chain (``items.activation`` / ``items.charges``) and the same effect
factory (``combat.activation_effects``). What differs is only what exploration
genuinely lacks -- action economy and distance -- so the two engines cannot
drift on targeting legality or on what an activation costs.

Kept out of ``exploration.engine`` because the file is already at the 1500-line
ratchet and because this is the *item* responsibility, not the exploration
flow's. Written as module-level functions over a narrow protocol rather than a
fourth mixin, for the reasons ``combat/cast_frame.py`` states: no own state,
and a mixin would make each class restate what it assumes about itself.
"""

from __future__ import annotations

from typing import Any, Protocol

from src.localization.messages import t
from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.character.attunement import (
    attuned_instances,
    item_requires_attunement,
)
from src.rulesets.dnd2024.character.item_condition import is_instance_broken
from src.rulesets.dnd2024.character.item_targets import (
    ItemTargetError,
    item_definition_id,
    owned_instance_is_worn,
    owned_item_instances,
    resolve_owned_item_target,
    split_target,
    target_for_instance,
)
from src.rulesets.dnd2024.combat.activation_effects import activation_effect_events
from src.rulesets.dnd2024.combat.primitives import world_minutes
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    activation_condition_is_active,
    activation_deactivate_declaration,
    activation_requires_worn,
    validate_activation_declaration,
    validate_consumable_declaration,
)
from src.rulesets.dnd2024.items.charges import (
    ChargesError,
    charge_waiver_roll,
    charges_of,
    destroy_check_events,
    validate_charges_declaration,
    validate_destroy_declaration,
)

from .errors import ExplorationIntentError

#: ``spell`` **故意不在**这里，尽管它已经是数据词表里的合法 mode（IT-5）。
#: 探索侧没有法术结算：``activation_effect_events`` 只拿得到目标映射
#: （hp / max_hp / conditions），照加一个词的结果是"扣充能、发 spell.cast、
#: 零伤害"——比拒绝更糟。要能脱战放法术，得先有一个脱战可结算的载体。
SUPPORTED_ACTIVATION_MODES = frozenset({
    "healing", "temp_hp", "resistance", "condition", "set_ability",
})


def canonical_actor_id(value: Any) -> str:
    """Event/ledger identity is always ``player:<uid>``.

    The gameplay response boundary hands intents a bare uid; emitting that in
    events would make the reducer's ``player:<uid>`` consumption match fail.
    """

    raw = str(value or "")
    return raw if raw.startswith("player:") else f"player:{raw}"


class ItemActionEngine(Protocol):
    """What these functions borrow from the engine.

    Declared from the calling side so the contract sits next to the calls that
    rely on it, instead of being restated as ``TYPE_CHECKING`` stubs on each
    class that happens to mix in item handling.
    """

    bundle: LoadedRulesetBundle
    features: Any

    def _canonical_of(self, instance: Any, actor_id: str) -> dict[str, Any]: ...

    def _effect_target(self, canonical: dict[str, Any]) -> dict[str, Any]: ...

    def _party_targets(self, instance: Any) -> list[dict[str, Any]]: ...


def available_activation_items(
    engine: ItemActionEngine, instance: Any, actor_id: str,
    canonical: dict[str, Any],
) -> list[dict[str, Any]]:
    """Project legally activatable held items for the existing action dock."""

    payload = instance.get_character_sheet(actor_id.removeprefix("player:"))
    owned = owned_item_instances(payload, canonical)
    attuned = attuned_instances(canonical)
    items: list[dict[str, Any]] = []
    for entry in sorted(
        owned, key=lambda row: (str(row["item_ref"]), str(row["instance_id"])),
    ):
        if int(entry.get("qty", 0) or 0) < 1:
            continue
        item_ref = str(entry["item_ref"])
        instance_id = str(entry.get("instance_id") or "")
        if is_instance_broken(canonical, instance_id):
            continue
        item = engine.bundle.get("item", item_definition_id(item_ref))
        if not isinstance(item, dict):
            continue
        try:
            declaration = validate_activation_declaration(item)
            consumable = validate_consumable_declaration(item)
            maximum = validate_charges_declaration(item)
        except (ItemActivationError, ChargesError):
            continue
        if declaration is None:
            continue
        # 消耗品由 apply 从背包里扣，所以只有背包行算数；非消耗的穿戴物品
        # （斗篷、戒指）从装备表激活，与战斗动作坞同一口径。
        if consumable and entry.get("container") != "inventory":
            continue
        if (
            activation_requires_worn(declaration)
            and entry.get("container") not in {"equipment", "canonical"}
        ):
            continue
        mode = str((declaration.get("effect") or {}).get("mode") or "")
        if mode not in SUPPORTED_ACTIVATION_MODES:
            continue
        if item_requires_attunement(engine.bundle, item_ref) and instance_id not in attuned:
            continue
        deactivate = activation_deactivate_declaration(declaration)
        active_condition = (
            activation_condition_is_active(
                canonical.get("conditions"), item_ref, declaration,
            )
            if deactivate else ""
        )
        deactivating = bool(deactivate and active_condition)
        if not deactivating:
            charge_cost = declaration.get("charge_cost")
            if maximum is not None:
                if charge_cost is None:
                    continue
                current = charges_of(canonical, instance_id)
                if current is None or current < int(charge_cost):
                    continue
            elif charge_cost is not None:
                continue
        row = {
            "item_ref": item_ref,
            "instance_id": instance_id,
            "item_target": target_for_instance(item_ref, instance_id),
            "name": str(item.get("name") or item_ref),
            "cost": str(deactivate["cost"]) if deactivating else declaration["cost"],
            "target": declaration["target"],
        }
        if deactivating:
            row["action"] = "deactivate"
        items.append(row)
    return items


def validate_item_activation(
    engine: ItemActionEngine, instance: Any, intent: dict[str, Any], actor_id: str,
    uid: str, canonical: dict[str, Any],
) -> None:
    """Validate an out-of-combat item activation against the combat rules.

    The two engines answer the same question differently only where the
    situation genuinely differs: combat pays action economy and measures
    distance, exploration does neither.  Target legality is not one of
    those differences -- a party member who is not dead is a legal target
    in both places, and this boundary must not be the one that decides
    healing is a solo activity.
    """

    try:
        base_ref, _embedded = split_target(intent.get("item_ref"))
    except ItemTargetError as exc:
        raise ExplorationIntentError(str(exc)) from None
    item = engine.bundle.get("item", item_definition_id(base_ref))
    if not isinstance(item, dict):
        raise ExplorationIntentError("item is not defined in the active bundle")
    try:
        declaration = validate_activation_declaration(item)
        consumable = validate_consumable_declaration(item)
        maximum = validate_charges_declaration(item)
        validate_destroy_declaration(item)
    except (ItemActivationError, ChargesError) as exc:
        raise ExplorationIntentError(str(exc)) from None
    if declaration is None:
        raise ExplorationIntentError("item cannot be activated")
    # 拦的是"探索层还不认识这个效果"，不是"这不是药水"。物品类型是分类，
    # 效果 mode 才是机制边界——一件 wondrous 的治疗护符与一瓶药水在结算
    # 上没有任何区别，按 item_type 拒绝等于让分类决定能不能玩。
    mode = str((declaration.get("effect") or {}).get("mode") or "")
    if mode not in SUPPORTED_ACTIVATION_MODES:
        raise ExplorationIntentError(
            "this item has no exploration-safe activation effect"
        )
    raw_target = intent.get("target_id")
    if raw_target is not None and not isinstance(raw_target, str):
        raise ExplorationIntentError("target_id must be a string")
    target_id = str(raw_target or actor_id)
    if declaration["target"] == "self" and target_id != actor_id:
        raise ExplorationIntentError("this item can only target its user")
    # 顺序有意义：先确认目标是队伍成员，再看它是不是死的。反过来的话，
    # 一个不存在的 id 会在 ``_canonical_of`` 里抛"施法目标不存在"，错误
    # 信息指向施法而不是这次物品使用。
    party_ids = {target["actor_id"] for target in engine._party_targets(instance)}
    if target_id not in party_ids:
        raise ExplorationIntentError("item target must be a party member")
    if "dead" in (engine._canonical_of(instance, target_id).get("conditions") or {}):
        raise ExplorationIntentError("item cannot target a dead actor")
    payload = instance.get_character_sheet(uid)
    # Consumables are taken from the backpack by apply, so only inventory
    # rows are an authoritative consumable stop; worn items are activated
    # from the equipped list instead.
    try:
        instance_id, item_ref = resolve_owned_item_target(
            payload, canonical, intent.get("item_ref"), inventory_only=consumable,
        )
    except ItemTargetError as exc:
        raise ExplorationIntentError(str(exc)) from None
    if (
        item_requires_attunement(engine.bundle, item_ref)
        and instance_id not in attuned_instances(canonical)
    ):
        raise ExplorationIntentError("item requires attunement")
    if is_instance_broken(canonical, instance_id):
        raise ExplorationIntentError(t("rulesets.dnd2024.item_activation.item_broken", instance.language))
    if activation_requires_worn(declaration) and not owned_instance_is_worn(
        payload, canonical, instance_id, item_ref,
    ):
        raise ExplorationIntentError("item must be worn to activate")
    deactivate = activation_deactivate_declaration(declaration)
    if deactivate and activation_condition_is_active(
        canonical.get("conditions"), item_ref, declaration,
    ):
        return
    charge_cost = declaration.get("charge_cost")
    if maximum is not None:
        if charge_cost is None:
            raise ExplorationIntentError("charged item activation requires charge_cost")
        current = charges_of(canonical, instance_id)
        if current is None:
            raise ExplorationIntentError("item charges are not initialized")
        if current < int(charge_cost):
            raise ExplorationIntentError("not enough charges")
    elif charge_cost is not None:
        raise ExplorationIntentError("item has no charges")


def item_activation_events(
    engine: ItemActionEngine, instance: Any, intent: dict[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """Settle one out-of-combat activation into events."""

    actor_id = canonical_actor_id(intent["actor_id"])
    canonical = engine._canonical_of(instance, actor_id)
    payload = instance.get_character_sheet(actor_id.removeprefix("player:"))
    try:
        base_ref, _embedded = split_target(intent.get("item_ref"))
    except ItemTargetError as exc:
        raise ExplorationIntentError(str(exc)) from None
    item = engine.bundle.get("item", item_definition_id(base_ref))
    declaration = validate_activation_declaration(item)
    if declaration is None:  # pragma: no cover - validation guards this
        raise ExplorationIntentError("item cannot be activated")
    consumable = validate_consumable_declaration(item)
    try:
        instance_id, item_ref = resolve_owned_item_target(
            payload, canonical, intent.get("item_ref"), inventory_only=consumable,
        )
    except ItemTargetError as exc:  # pragma: no cover - validation guards this
        raise ExplorationIntentError(str(exc)) from None
    maximum = validate_charges_declaration(item)
    deactivate = activation_deactivate_declaration(declaration)
    active_condition = (
        activation_condition_is_active(
            canonical.get("conditions"), item_ref, declaration,
        )
        if deactivate else ""
    )
    if deactivate and active_condition:
        cost = str(deactivate["cost"])
        return [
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
    events: list[dict[str, Any]] = []
    charge_cost = declaration.get("charge_cost")
    # 与战斗内同一判定：免收时本次实际扣 0，事件与销毁检查都读这个值。
    spent: int | None = None
    if maximum is not None and charge_cost is not None:
        declared = int(charge_cost)
        spent = declared
        waiver = charge_waiver_roll(canonical, engine.features, rng)
        if waiver is not None:
            roll, threshold = waiver
            waived = roll >= threshold
            if waived:
                spent = 0
            # 与战斗内同一骰迹：掷了就记，1–5 也要能看见。
            events.append({
                "type": "dnd2024.item.charge_roll", "actor_id": actor_id,
                "item_ref": item_ref, "instance_id": instance_id,
                "declared": declared, "roll": roll,
                "threshold": threshold, "waived": waived,
            })
        if spent:
            events.append({
                "type": "dnd2024.item.charge_spent", "actor_id": actor_id,
                "item_ref": item_ref, "instance_id": instance_id,
                "amount": spent,
            })
    if validate_consumable_declaration(item):
        events.append({
            "type": "dnd2024.item.consumed", "actor_id": actor_id,
            "item_ref": item_ref, "instance_id": instance_id, "amount": 1,
        })
    # 效果落在 ``target_id`` 身上，成本与扣件永远落在使用者身上。取目标的
    # canonical 而不是使用者：读使用者的话，喂药会把自己治一遍，而队友的
    # 血量从头到尾没被碰过——这正是本片要消掉的那一件事。
    target_id = str(intent.get("target_id") or actor_id)
    canonical = engine._canonical_of(instance, target_id)
    # 效果事件与战斗侧同一个工厂：一个 mode 一处分派，不是每边一份。
    events.extend(activation_effect_events(
        declaration, item_ref=item_ref, target_id=target_id,
        source_actor_id=actor_id, target=engine._effect_target(canonical),
        rng=rng, now_minute=world_minutes(instance),
    ))
    events.append({
        "type": "dnd2024.item.activated", "actor_id": actor_id,
        "item_ref": item_ref, "instance_id": instance_id,
        "target_id": target_id, "cost": declaration["cost"],
    })
    # 与战斗内同一语义、同一事件形状：效果结算完毕后才判定销毁。
    if spent is not None:
        current = charges_of(canonical, instance_id)
        if current is not None:
            remaining = current - spent
            events.extend(destroy_check_events(
                item,
                actor_id=actor_id,
                item_ref=item_ref,
                instance_id=instance_id,
                remaining_charges=remaining if remaining >= 0 else None,
                rng=rng,
            ))
    return events
