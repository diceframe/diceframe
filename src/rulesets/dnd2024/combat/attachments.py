"""Attached creatures: a monster latched onto a host (S0-MM17).

A rider of kind ``attach`` declares a relationship, not a condition: the host
carries no condition of its own, and the same host may carry several attached
creatures at once (three stirges on one adventurer is a normal Tuesday).  The
state is a combat ledger keyed by the attached creature, like ``grapples`` is
keyed by the grabbed target.

What the declaration promises is everything the SRD text states while attached:
the attached creature cannot use the attack that attached it; the host takes
the declared damage at the start of each of the attached creature's turns; the
attached creature detaches itself by spending movement on its own turn; the
host, or a creature within 5 feet of it, detaches it as an action.  The
attached creature going down ends the relationship (a corpse is not attached).

This module is a leaf helper: functions take the combat engine as an argument
(the same pattern as ``area_settlement``) so neither resolution nor validation
has to import each other.
"""

from __future__ import annotations

from typing import Any

from .action_adapter import formula_node_from_dice_formula, roll_damage_node
from .check_modes import apply_damage_roll_penalty, condition_flags, damage_roll_penalty
from .conditional_damage import CONDITIONAL_DAMAGE_KINDS, conditional_damage_refusal
from .effect_items import ORDER_RIDER, normalize_rider
from .move_requirements import move_requirement_refusal
from .primitives import CombatIntentError
from .swallows import filter_swallow_blocked_attacks
from .triggered_attacks import free_attack_rider_events

ATTACH_TICK_AT = "attacker_turn_start"


def attack_has_attach_rider(attack: Any) -> bool:
    """Whether this attack profile carries the rider that latches on."""

    if not isinstance(attack, dict):
        return False
    for rider in attack.get("riders") or []:
        if isinstance(rider, dict) and str(rider.get("kind") or "") == "attach":
            return True
    return False


def attachment_of(combat: dict[str, Any], actor_id: str) -> dict[str, Any] | None:
    """The attachment record for the creature itself (``None`` if unattached)."""

    record = (combat.get("attachments") or {}).get(str(actor_id or ""))
    return record if isinstance(record, dict) else None


def filter_attached_attacks(
    combat: dict[str, Any], actor_id: str, attacks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Drop the attack that attached this creature while the attachment holds."""

    if attachment_of(combat, actor_id) is None:
        return attacks
    return [attack for attack in attacks if not attack_has_attach_rider(attack)]


def attached_attacks(
    engine: Any, combat: dict[str, Any], actor: dict[str, Any],
) -> list[dict[str, Any]]:
    """The actor's available attacks minus the one its attachment blocks."""

    actor_id = str(actor.get("actor_id") or "")
    attacks = filter_attached_attacks(combat, actor_id, engine._available_attacks(actor))
    return filter_swallow_blocked_attacks(combat, actor_id, attacks)


def attack_blocked_by_attachment(
    combat: dict[str, Any], actor_id: str, attack: Any,
) -> bool:
    """The attack that attached this creature is unavailable while attached."""

    return attachment_of(combat, actor_id) is not None and attack_has_attach_rider(attack)


def attach_event(
    attacker_id: str, target_id: str, rider: dict[str, Any],
) -> dict[str, Any]:
    """The event a landed hit emits for "the X attaches to the target"."""

    return {
        "type": "dnd2024.attached",
        "actor_id": str(attacker_id),
        "target_id": str(target_id),
        "tick": [
            {"dice": str(part.get("dice") or ""), "type": str(part.get("type") or "")}
            for part in rider.get("tick") or []
            if isinstance(part, dict)
        ],
        "tick_at": str(rider.get("tick_at") or ATTACH_TICK_AT),
        "detach_movement_ft": int(rider.get("detach_movement_ft") or 0),
        "detach_action": bool(rider.get("detach_action")),
    }


def attachment_tick_events(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    rng: Any,
) -> list[dict[str, Any]]:
    """Damage the attached creature deals its host at the start of its turn."""

    if not isinstance(combat, dict):
        return []
    attacker_id = str((actor or {}).get("actor_id") or "")
    record = attachment_of(combat, attacker_id)
    if record is None:
        return []
    if str(record.get("tick_at") or "") != ATTACH_TICK_AT:
        return []
    host_id = str(record.get("target_id") or "")
    if not host_id:
        return []
    try:
        host = engine._actor_view(instance, combat, host_id)
    except CombatIntentError:
        return []
    if {"dead", "defeated"}.intersection(host.get("conditions") or {}):
        return []
    conditions = engine._effective_conditions(instance, combat, actor)
    penalty = damage_roll_penalty(engine.catalog.conditions, conditions)
    events: list[dict[str, Any]] = []
    for part in record.get("tick") or []:
        if not isinstance(part, dict):
            continue
        damage_dice = str(part.get("dice") or "")
        damage_type = str(part.get("type") or "")
        if not damage_dice:
            continue
        node = formula_node_from_dice_formula(damage_dice)
        amount, rolls = roll_damage_node(node, rng)
        damage_penalty: dict[str, Any] | None = None
        if penalty:
            signed, damage_penalty = apply_damage_roll_penalty(
                engine.catalog.conditions, conditions, amount, rng,
            )
            amount = max(0, int(amount) + signed)
        damage, resistance = engine._resist_damage(host, max(0, int(amount)), damage_type)
        if damage <= 0:
            continue
        event: dict[str, Any] = {
            "type": "resource.changed",
            "resource": "hp",
            "target_id": host_id,
            "delta": -damage,
            "amount": damage,
            "damage_type": damage_type,
            "critical": False,
            "rolls": rolls,
            "source_actor_id": attacker_id,
        }
        if damage_penalty:
            event["damage_roll_penalty"] = damage_penalty
        if resistance:
            event["resisted"] = True
            event["resistance"] = resistance
        events.append(event)
    total_damage = sum(event["amount"] for event in events)
    if total_damage:
        events.extend(engine._concentration_events(instance, combat, host, total_damage, rng))
    return events


def detach_events(
    combat: dict[str, Any], payload: dict[str, Any],
) -> list[dict[str, Any]]:
    """Settle one detach: movement by the attached creature, or an action."""

    actor_id = str(payload.get("actor_id") or "")
    attached_id = str(payload.get("target_id") or "")
    record = attachment_of(combat, attached_id)
    if record is None:
        raise CombatIntentError("that creature is not attached to anything")
    host_id = str(record.get("target_id") or "")
    if actor_id == attached_id:
        cost = int(record.get("detach_movement_ft") or 0)
        return [
            {
                "type": "dnd2024.position.changed",
                "actor_id": attached_id,
                "distance": 0,
                "movement_cost": cost,
                "forced": False,
                "reason": "detach",
            },
            {
                "type": "dnd2024.detached",
                "actor_id": attached_id,
                "target_id": host_id,
                "reason": "movement",
            },
        ]
    return [
        {
            "type": "dnd2024.action.spent",
            "actor_id": actor_id,
            "resource": "action",
            "amount": 1,
        },
        {
            "type": "dnd2024.detached",
            "actor_id": attached_id,
            "target_id": host_id,
            "reason": "action",
            "detached_by": actor_id,
        },
    ]


def release_attachments(combat: dict[str, Any], actor_id: str) -> None:
    """Drop every attachment the downed creature holds or hosts.

    Called wherever a creature stops being a valid host or attached creature
    (enemy defeated, player dead): a dead stirge does not keep drinking, and a
    corpse is not a host.
    """

    attachments = combat.get("attachments")
    if not isinstance(attachments, dict):
        return
    actor = str(actor_id or "")
    for attached_id, record in list(attachments.items()):
        if attached_id == actor or str((record or {}).get("target_id") or "") == actor:
            attachments.pop(attached_id, None)


def attachment_rows(
    engine: Any, combat: dict[str, Any], actor: dict[str, Any], current: str,
    version: int, economy: dict[str, Any],
) -> list[dict[str, Any]]:
    """Detach options visible to the current actor.

    The attached creature spends movement on its own turn; the host, or any
    creature within 5 feet of the host, spends an action.  Both answers come
    from the record the attachment wrote, never from the panel.
    """

    attachments = combat.get("attachments") or {}
    if not isinstance(attachments, dict) or not attachments:
        return []
    rows: list[dict[str, Any]] = []
    movement = int(economy.get("movement", 0) or 0)
    flags = condition_flags(engine.catalog.conditions, actor.get("conditions") or {})
    own = attachment_of(combat, current)
    if own is not None:
        cost = int(own.get("detach_movement_ft") or 0)
        rows.append({
            "type": "detach",
            "label": "Detach",
            "actor_id": current,
            "target_id": current,
            "host_id": str(own.get("target_id") or ""),
            "expected_version": version,
            "cost": "movement",
            "movement_cost": cost,
            "available": cost > 0 and movement >= cost and not flags["speed_zero"],
        })
    action_ready = int(economy.get("action", 0) or 0) > 0 and not flags["incapacitated"]
    for attached_id, record in sorted(attachments.items()):
        if attached_id == current or not isinstance(record, dict):
            continue
        if not record.get("detach_action"):
            continue
        host_id = str(record.get("target_id") or "")
        if not host_id:
            continue
        if current != host_id and engine._distance(combat, current, host_id) > 5:
            continue
        rows.append({
            "type": "detach",
            "label": "Detach",
            "actor_id": current,
            "target_id": attached_id,
            "host_id": host_id,
            "expected_version": version,
            "cost": "action",
            "available": action_ready,
        })
    return rows


def apply_statblock_riders(
    engine: Any, instance: Any, combat: dict[str, Any], attacker_id: str,
    target: dict[str, Any], riders: list[Any], rng: Any,
    events: list[dict[str, Any]], *, reach_ft: int = 0,
    granted: bool = False,
) -> list[dict[str, Any]]:
    """Settle a stat-block hit's riders in declaration order.

    S0-MM17: ``attach`` is a relationship, not an effect-item payload, so it
    emits its own event here.  Every other rider still goes through the one
    application point, one at a time, so the declaration order is preserved.
    S0-MM18: ``reach_ft`` is the attack's reach, handed to the renderer so a
    landed grapple opens its ledger entry with the right range.
    S0-MM25: a rider may carry ``requires_move`` (GAP-28) — the whole rider is
    skipped, with a ``rider.skipped`` receipt, unless the attacker's trailing
    straight run this turn actually points at this target and is long enough.
    The gate sits here, before the kind dispatch, so ``prone`` / ``condition``
    and ``free_attack`` all read the same fact the same way.
    """

    target_id = str(target["actor_id"])
    applied: list[dict[str, Any]] = []
    for raw in riders:
        if not isinstance(raw, dict):
            continue
        requirement = raw.get("requires_move")
        if requirement is not None:
            refusal = move_requirement_refusal(
                combat, attacker_id, target_id, requirement,
            )
            if refusal is not None:
                applied.append({
                    "type": "dnd2024.rider.skipped", "target_id": target_id,
                    "source_actor_id": attacker_id, "kind": "rider",
                    "reason": refusal,
                })
                continue
        kind = str(raw.get("kind") or "")
        if kind == "attach":
            applied.append(attach_event(attacker_id, target_id, raw))
        elif kind == "free_attack":
            applied.extend(free_attack_rider_events(
                attacker_id, target, raw, combat=combat, granted=granted,
            ))
        elif kind in CONDITIONAL_DAMAGE_KINDS:
            # S0-MM26：条件伤害（额外 / 替代主伤害骰）已在命中拼骰时判门并计入；
            # 这里只补前提不成立的回执。移动门在循环顶部已经跳过并发过 skip，
            # 走到这里剩下的拒绝只有体型门。
            refusal = conditional_damage_refusal(combat, attacker_id, target, raw)
            if refusal is not None:
                applied.append({
                    "type": "dnd2024.rider.skipped", "target_id": target_id,
                    "source_actor_id": attacker_id, "kind": "rider",
                    "reason": refusal,
                })
        elif (pair := normalize_rider(raw)) is not None:
            applied.extend(engine._apply_effect_items(
                instance, combat, attacker_id, target, [pair], rng,
                events=[*events, *applied], order=ORDER_RIDER,
                grapple_range_ft=reach_ft,
            ))
    return applied
