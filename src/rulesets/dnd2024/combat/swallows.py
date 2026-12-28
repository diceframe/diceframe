"""Swallowed creatures: a monster holds a creature inside itself (S0-MM19).

``combat["swallows"]`` is keyed by the swallowed creature.  Like ``grapples``
and ``attachments`` it is a relationship ledger, not a condition: the stat
block promises a bundle that one condition slot could not carry -- the
swallowed creature is Blinded/Restrained (except the Kraken, Restrained only),
has Total Cover against attacks and other effects outside the swallower, takes
declared damage on a stated turn edge, may be regurgitated when the swallower
takes enough damage in one turn, and can crawl out of a dead swallower's corpse
by spending movement.

Total Cover is modelled the same way this codebase models a wall: as a closed
boundary that no line of effect or line of sight crosses.  A swallowed creature
and anything outside the swallower (other than the swallower itself and
co-swallowed creatures) are on opposite sides of that boundary, so direct
attacks, spells and area effects from outside cannot reach it -- and its own
area effects do not reach outside either.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .action_adapter import formula_node_from_dice_formula, roll_damage_node
from .cover import cover_row
from .effect_items import ORDER_RIDER, EffectSource, render_effect
from .primitives import (
    UNTIL_SWALLOW_ENDS_DURATION,
    CombatIntentError,
    size_at_most,
)

#: Turn edges a swallowed creature's damage tick can hang on.  ``swallower_next_turn_end``
#: is the giant frog's "at the end of the frog's next turn" single tick.
SWALLOW_TICK_AT = frozenset({
    "swallower_turn_start",
    "swallower_turn_end",
    "swallowed_turn_start",
    "swallower_next_turn_end",
})

#: The only conditions the SRD swallow clauses apply while swallowed.
SWALLOW_CONDITIONS = frozenset({"blinded", "restrained"})


def swallow_of(combat: Mapping[str, Any], target_id: str) -> dict[str, Any] | None:
    """The swallow record for one creature (``None`` when it is not swallowed)."""

    record = (combat.get("swallows") or {}).get(str(target_id or ""))
    return record if isinstance(record, dict) else None


def swallows_of(combat: Mapping[str, Any], swallower_id: str) -> dict[str, dict[str, Any]]:
    """Every swallow record held by one swallower, keyed by swallowed creature id."""

    ledger = combat.get("swallows") or {}
    if not isinstance(ledger, Mapping):
        return {}
    wanted = str(swallower_id or "")
    return {
        str(target_id): record
        for target_id, record in ledger.items()
        if isinstance(record, dict) and str(record.get("by") or "") == wanted
    }


def swallowed_by(combat: Mapping[str, Any], target_id: str) -> str:
    """The swallower holding ``target_id`` (empty string when not swallowed)."""

    record = swallow_of(combat, target_id)
    return str(record.get("by") or "") if record is not None else ""


def swallow_boundary(combat: Mapping[str, Any], first_id: str, second_id: str) -> str:
    """The swallower whose closed boundary separates the two creatures.

    The swallower itself and creatures swallowed by the same swallower are
    inside the same enclosure; anything else is outside.  Empty string means
    the pair does not cross a swallow boundary.
    """

    first = str(first_id or "")
    second = str(second_id or "")
    first_by = swallowed_by(combat, first)
    second_by = swallowed_by(combat, second)
    if first_by and second != first_by and second_by != first_by:
        return first_by
    if second_by and first != second_by and first_by != second_by:
        return second_by
    return ""


def swallow_total_cover_row(
    combat: Mapping[str, Any], observer_id: str, target_id: str,
) -> dict[str, Any] | None:
    """Total Cover granted by a swallow boundary, or ``None`` when not blocked."""

    by = swallow_boundary(combat, observer_id, target_id)
    if not by:
        return None
    return cover_row("total", [f"swallowed:{by}"])


def swallow_blocks_line(combat: Mapping[str, Any], origin_id: str, target_id: str) -> bool:
    """Whether a swallow boundary blocks line of effect / sight to the target."""

    return bool(swallow_boundary(combat, origin_id, target_id))


def swallow_capacity_left(combat: Mapping[str, Any], swallower_id: str, action: Mapping[str, Any]) -> bool:
    """Whether the swallower still has a free swallowed slot."""

    capacity = int(action.get("capacity") or 0)
    return len(swallows_of(combat, swallower_id)) < capacity


def swallow_target_eligible(
    combat: Mapping[str, Any], actor_id: str, target_id: str,
    action: Mapping[str, Any],
) -> bool:
    """Whether ``target_id`` may be chosen for this swallow action right now.

    The target must be Grappled by the swallower (the S0-MM18 grapple ledger is
    authoritative), not already swallowed, and the swallower must have a free
    slot.  Size is checked by the intent validator, which has the target view.
    """

    actor = str(actor_id or "")
    target = str(target_id or "")
    if not actor or not target or actor == target:
        return False
    if swallowed_by(combat, target) or swallowed_by(combat, actor):
        return False
    grapple = (combat.get("grapples") or {}).get(target)
    if not isinstance(grapple, dict) or str(grapple.get("by") or "") != actor:
        return False
    return swallow_capacity_left(combat, actor, action)


def _is_swallow_action(action: Any) -> bool:
    return isinstance(action, dict) and action.get("kind") == "swallow"


def automatic_swallow_intent(
    engine: Any, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    targets: list[dict[str, Any]], base: dict[str, Any],
) -> dict[str, Any] | None:
    actor_id = str(actor["actor_id"])
    for action in actor.get("actions") or ():
        if not _is_swallow_action(action):
            continue
        for target in filter_swallow_target_rows(combat, actor_id, action, targets):
            intent = {
                **base,
                "intent_id": f"{base['intent_id']}:swallow",
                "type": "swallow",
                "action_id": action["id"],
                "target_id": target["actor_id"],
            }
            if engine.validate_intent(instance, intent)["ok"]:
                return intent
    return None


def filter_swallow_target_rows(
    combat: Mapping[str, Any], actor_id: str, action: Mapping[str, Any],
    targets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Availability projection: only currently grappled, eligible targets."""

    return [
        row for row in targets
        if swallow_target_eligible(
            combat, actor_id, str((row or {}).get("actor_id") or ""), action,
        )
    ]


def fill_swallow_entry(
    combat: Mapping[str, Any], actor: Mapping[str, Any],
    declaration: Mapping[str, Any], entry: dict[str, Any],
) -> None:
    """Narrow an availability action row to the swallow targets that are legal."""

    actor_id = str(actor.get("actor_id") or "")
    if not swallow_capacity_left(combat, actor_id, declaration):
        entry["targets"] = []
        entry["available"] = False
        entry["unavailable_reason"] = "all swallowed slots are full"
        return
    entry["targets"] = filter_swallow_target_rows(
        combat, actor_id, declaration, list(entry.get("targets") or []),
    )
    if not entry["targets"]:
        entry["available"] = False
        entry["unavailable_reason"] = "no grappled target"


def swallow_blocked_attack(
    combat: Mapping[str, Any], actor_id: str, weapon: Mapping[str, Any],
) -> bool:
    """Whether a swallowed target blocks this attack (giant frog/toad: Bite)."""

    weapon_id = str((weapon or {}).get("id") or "")
    if not weapon_id:
        return False
    for record in swallows_of(combat, actor_id).values():
        if str(record.get("state") or "") != "active":
            continue
        if str(record.get("blocks_attack") or "") == weapon_id:
            return True
    return False


def filter_swallow_blocked_attacks(
    combat: Mapping[str, Any], actor_id: str, attacks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Drop attacks the swallower cannot use while it has a swallowed target."""

    if not swallows_of(combat, actor_id):
        return attacks
    return [
        attack for attack in attacks
        if not swallow_blocked_attack(combat, actor_id, attack)
    ]


def swallow_blocks_teleport(combat: Mapping[str, Any], actor_id: str) -> bool:
    """Tarrasque swallow: while swallowed the creature can't teleport."""

    record = swallow_of(combat, actor_id)
    return bool(
        record is not None
        and str(record.get("state") or "") == "active"
        and record.get("cant_teleport")
    )


def swallow_condition_codes(conditions: Mapping[str, Any]) -> list[str]:
    """Conditions whose lifetime is owned by a swallow record."""

    return sorted(
        str(code) for code, meta in conditions.items()
        if isinstance(meta, Mapping)
        and str(meta.get("duration") or "") == UNTIL_SWALLOW_ENDS_DURATION
    )


def swallow_effect_source() -> EffectSource:
    return EffectSource(order=ORDER_RIDER, source_rider="swallow")


def swallow_condition_events(
    target_id: str, source_actor_id: str, codes: list[str],
) -> list[dict[str, Any]]:
    """Canonical ``condition.applied`` events for the swallowed conditions."""

    events: list[dict[str, Any]] = []
    source = swallow_effect_source()
    for code in codes:
        events.extend(render_effect(
            {
                "condition": {"code": code},
                "lifetime": {"duration": UNTIL_SWALLOW_ENDS_DURATION},
            },
            target_id=target_id, source_actor_id=source_actor_id, source=source,
        ))
    return events


def swallow_prone_events(target_id: str, source_actor_id: str) -> list[dict[str, Any]]:
    """The Prone condition an exiting swallowed creature lands with."""

    return render_effect(
        {
            "condition": {"code": "prone"},
            "lifetime": {"duration": "until_stand"},
        },
        target_id=target_id, source_actor_id=source_actor_id,
        source=swallow_effect_source(),
    )


def swallowed_event(
    actor_id: str, target_id: str, action: Mapping[str, Any],
    *, round_no: int, turn_index: int,
) -> dict[str, Any]:
    """The event that opens one swallow record."""

    return {
        "type": "dnd2024.swallowed",
        "actor_id": str(actor_id),
        "target_id": str(target_id),
        "conditions": [str(code) for code in action.get("conditions") or []],
        "tick": deepcopy(action.get("tick") or []),
        "tick_at": str(action.get("tick_at") or ""),
        "tick_once": bool(action.get("tick_once")),
        "disgorge_after_tick": bool(action.get("disgorge_after_tick")),
        "damage_threshold": action.get("damage_threshold"),
        "regurgitate_save": deepcopy(action.get("regurgitate_save")),
        "regurgitate_distance_ft": action.get("regurgitate_distance_ft"),
        "corpse_escape_movement_ft": int(action.get("corpse_escape_movement_ft") or 0),
        "blocks_attack": action.get("blocks_attack"),
        "cant_teleport": bool(action.get("cant_teleport")),
        "swallowed_round": int(round_no),
        "swallowed_turn_index": int(turn_index),
    }


def _damage_part_event(
    engine: Any, target: dict[str, Any], source_actor_id: str,
    part: Mapping[str, Any], rng: Any,
) -> dict[str, Any] | None:
    damage_dice = str(part.get("dice") or "")
    damage_type = str(part.get("type") or "")
    if not damage_dice:
        return None
    node = formula_node_from_dice_formula(damage_dice)
    amount, rolls = roll_damage_node(node, rng)
    damage, resistance = engine._resist_damage(target, max(0, int(amount)), damage_type)
    if damage <= 0:
        return None
    event: dict[str, Any] = {
        "type": "resource.changed",
        "resource": "hp",
        "target_id": str(target["actor_id"]),
        "delta": -damage,
        "amount": damage,
        "damage_type": damage_type,
        "critical": False,
        "rolls": rolls,
        "source_actor_id": source_actor_id,
    }
    if resistance:
        event["resisted"] = True
        event["resistance"] = resistance
    return event


def _tick_record_events(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    record: Mapping[str, Any], target_id: str, rng: Any,
) -> list[dict[str, Any]]:
    try:
        target = engine._actor_view(instance, dict(combat), target_id)
    except CombatIntentError:
        return []
    if int(target.get("hp", 0) or 0) <= 0:
        return []
    source_actor_id = str(record.get("by") or "")
    events: list[dict[str, Any]] = []
    for part in record.get("tick") or []:
        if not isinstance(part, Mapping):
            continue
        event = _damage_part_event(engine, target, source_actor_id, part, rng)
        if event is not None:
            events.append(event)
    return events


def swallow_tick_events(
    engine: Any, instance: Any, combat: dict[str, Any] | None,
    actor: dict[str, Any], rng: Any, *, at: str,
) -> list[dict[str, Any]]:
    """Start-of-turn swallow damage: swallower's turn and swallowed creature's turn."""

    if not isinstance(combat, dict) or at != "turn_start":
        return []
    actor_id = str((actor or {}).get("actor_id") or "")
    if not actor_id:
        return []
    events: list[dict[str, Any]] = []
    own = swallow_of(combat, actor_id)
    if (
        own is not None
        and str(own.get("state") or "") == "active"
        and str(own.get("tick_at") or "") == "swallowed_turn_start"
    ):
        events.extend(_tick_record_events(engine, instance, combat, own, actor_id, rng))
    for target_id, record in sorted(swallows_of(combat, actor_id).items()):
        if str(record.get("state") or "") != "active":
            continue
        if str(record.get("tick_at") or "") != "swallower_turn_start":
            continue
        events.extend(_tick_record_events(engine, instance, combat, record, target_id, rng))
    return events


def swallow_exit_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    target_id: str, reason: str,
) -> list[dict[str, Any]]:
    """End one swallow and land the target Prone (regurgitate / disgorge / escape)."""

    record = swallow_of(combat, target_id)
    if record is None:
        return []
    by = str(record.get("by") or "")
    try:
        view = engine._actor_view(instance, combat, target_id)
    except CombatIntentError:
        view = {}
    present = view.get("conditions") or {}
    events: list[dict[str, Any]] = []
    for code in sorted(set(record.get("conditions") or ())):
        if code in present:
            events.append({
                "type": "condition.removed", "target_id": str(target_id),
                "condition": str(code),
            })
    events.append({
        "type": "dnd2024.swallow.ended", "target_id": str(target_id),
        "by": by, "reason": str(reason),
    })
    events.extend(swallow_prone_events(str(target_id), by))
    return events


def swallow_end_turn_events(
    engine: Any, instance: Any, combat: dict[str, Any] | None,
    actor_id: str, rng: Any,
) -> list[dict[str, Any]]:
    """End-of-turn swallow rules: toad/frog ticks, then the damage threshold."""

    if not isinstance(combat, dict):
        return []
    previous = str(actor_id or "")
    current_round = int(combat.get("round", 0) or 0)
    current_turn = int(combat.get("turn_index", 0) or 0)
    events: list[dict[str, Any]] = []
    kicking: list[str] = []
    for target_id, record in sorted(swallows_of(combat, previous).items()):
        if str(record.get("state") or "") != "active":
            continue
        tick_at = str(record.get("tick_at") or "")
        if tick_at == "swallower_turn_end":
            events.extend(_tick_record_events(engine, instance, combat, record, target_id, rng))
            continue
        if tick_at != "swallower_next_turn_end":
            continue
        if (
            int(record.get("swallowed_round", -1)) == current_round
            and int(record.get("swallowed_turn_index", -1)) == current_turn
        ):
            continue
        tick_events = _tick_record_events(engine, instance, combat, record, target_id, rng)
        events.extend(tick_events)
        if not record.get("disgorge_after_tick"):
            continue
        try:
            victim = engine._actor_view(instance, combat, target_id)
        except CombatIntentError:
            continue
        dealt = sum(
            -int(event.get("delta", 0) or 0)
            for event in tick_events if event.get("target_id") == target_id
        )
        if int(victim.get("hp", 0) or 0) - dealt > 0:
            kicking.append(target_id)
    for target_id in kicking:
        events.extend(swallow_exit_events(engine, instance, combat, target_id, "disgorge"))

    swallowers = sorted({
        str(record.get("by") or "")
        for record in (combat.get("swallows") or {}).values()
        if isinstance(record, dict) and str(record.get("state") or "") == "active"
    })
    for swallower_id in swallowers:
        if not swallower_id:
            continue
        records = {
            target_id: record for target_id, record in swallows_of(combat, swallower_id).items()
            if str(record.get("state") or "") == "active"
        }
        if not records:
            continue
        first = next(iter(records.values()))
        threshold = first.get("damage_threshold")
        if not isinstance(threshold, int) or isinstance(threshold, bool):
            continue
        total = sum(int(record.get("turn_damage", 0) or 0) for record in records.values())
        if total < threshold:
            continue
        save = first.get("regurgitate_save") or {}
        try:
            swallower = engine._actor_view(instance, combat, swallower_id)
        except CombatIntentError:
            continue
        if int(swallower.get("hp", 0) or 0) <= 0:
            continue
        check = engine._saving_throw_check(
            instance, combat, swallower, swallower_id,
            str(save.get("ability") or "con"), int(save.get("dc") or 0),
            "", events, rng, defer_window=False,
        )
        events.append(check)
        if check.get("success"):
            continue
        for target_id in sorted(records):
            events.extend(
                swallow_exit_events(engine, instance, combat, target_id, "regurgitate"),
            )
    return events


def swallow_escape_events(
    engine: Any, instance: Any, combat: dict[str, Any], payload: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Settle one ``swallow_escape`` intent: pay movement, leave the corpse, land Prone."""

    actor_id = str(payload.get("actor_id") or "")
    record = swallow_of(combat, actor_id)
    if record is None:
        raise CombatIntentError("that creature is not swallowed")
    cost = int(record.get("corpse_escape_movement_ft") or 0)
    events = [{
        "type": "dnd2024.position.changed", "actor_id": actor_id,
        "distance": 0, "movement_cost": cost, "forced": False,
        "reason": "swallow_escape",
    }]
    events.extend(swallow_exit_events(engine, instance, combat, actor_id, "escape"))
    return events


def swallow_escape_rows(
    combat: Mapping[str, Any], actor: Mapping[str, Any],
    current: str, version: int, economy: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """The escape-the-corpse movement option for a swallowed actor."""

    if current != str(actor.get("actor_id") or ""):
        return []
    record = swallow_of(combat, current)
    if record is None or str(record.get("state") or "") != "corpse":
        return []
    cost = int(record.get("corpse_escape_movement_ft") or 0)
    return [{
        "type": "swallow_escape", "label": "Escape", "actor_id": current,
        "expected_version": version, "cost": "movement",
        "movement_cost": cost,
        "available": int(economy.get("movement", 0) or 0) >= cost,
    }]


def _swallow_start_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    actor_id: str, target_id: str, action: Mapping[str, Any],
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = [
        {
            "type": "condition.removed", "target_id": target_id,
            "condition": "grappled",
        },
        swallowed_event(
            actor_id, target_id, action,
            round_no=int(combat.get("round", 0) or 0),
            turn_index=int(combat.get("turn_index", 0) or 0),
        ),
    ]
    events.extend(swallow_condition_events(
        target_id, actor_id, [str(code) for code in action.get("conditions") or []],
    ))
    return events


def swallow_intent_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    payload: Mapping[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """Settle one ``swallow`` action intent, save or automatic."""

    actor_id = str(payload.get("actor_id") or "")
    target_id = str(payload.get("target_id") or "")
    actor = engine._actor_view(instance, combat, actor_id)
    action = engine._declared_action(actor, dict(payload))
    if action is None or not _is_swallow_action(action):
        raise CombatIntentError("swallow profile is not available to the actor")
    action_id = str(action.get("id") or "")
    events: list[dict[str, Any]] = [
        {
            "type": "dnd2024.action.spent", "actor_id": actor_id,
            "resource": engine._spend_action_resource(
                combat, str(action.get("cost") or "action"),
            ),
            "amount": 1,
        },
        {
            "type": "dnd2024.action.used", "actor_id": actor_id,
            "action_id": action_id,
            "usage_limits": deepcopy(action.get("usage_limits")),
        },
    ]
    target = engine._actor_view(instance, combat, target_id)
    if action.get("ability") and action.get("dc"):
        check = engine._saving_throw_check(
            instance, combat, target, target_id,
            str(action.get("ability")), int(action.get("dc")), actor_id,
            events, rng, purpose=(), defer_window=False,
        )
        check["source_action"] = action_id
        events.append(check)
        if check.get("success"):
            return events
        for part in action.get("on_fail") or []:
            if isinstance(part, Mapping):
                damage = _damage_part_event(engine, target, actor_id, part, rng)
                if damage is not None:
                    events.append(damage)
    limit = action.get("swallow_max_size")
    if limit and not size_at_most(str(target.get("size") or ""), str(limit)):
        return events
    events.extend(_swallow_start_events(engine, instance, combat, actor_id, target_id, action))
    return events


def record_swallow_damage(combat: Mapping[str, Any], event: Mapping[str, Any]) -> None:
    """Accumulate damage a swallowed creature dealt its swallower this turn."""

    if str(event.get("resource") or "") != "hp":
        return
    if int(event.get("delta", 0) or 0) >= 0:
        return
    target_id = str(event.get("target_id") or "")
    source_id = str(event.get("source_actor_id") or "")
    if not target_id or not source_id:
        return
    record = swallow_of(combat, source_id)
    if record is None or str(record.get("state") or "") != "active":
        return
    if str(record.get("by") or "") != target_id:
        return
    record["turn_damage"] = int(record.get("turn_damage", 0) or 0) + max(
        0, -int(event.get("delta", 0) or 0),
    )


def reset_swallow_turn_damage(combat: Mapping[str, Any]) -> None:
    for record in (combat.get("swallows") or {}).values():
        if isinstance(record, dict):
            record["turn_damage"] = 0


def mark_swallows_down(
    snapshot: dict[str, Any], combat: dict[str, Any], actor_id: str,
    conditions_of: Any,
) -> None:
    """A swallower goes down (corpse escape opens) or a swallowed creature dies."""

    actor = str(actor_id or "")
    ledger = combat.get("swallows")
    if not actor or not isinstance(ledger, dict):
        return
    for target_id, record in list(ledger.items()):
        if not isinstance(record, dict):
            continue
        if str(record.get("by") or "") == actor:
            record["state"] = "corpse"
            conditions = conditions_of(snapshot, combat, str(target_id))
            meta = conditions.get("restrained")
            if (
                isinstance(meta, Mapping)
                and str(meta.get("duration") or "") == UNTIL_SWALLOW_ENDS_DURATION
            ):
                conditions.pop("restrained", None)
        elif str(target_id) == actor:
            ledger.pop(target_id, None)
            conditions = conditions_of(snapshot, combat, str(target_id))
            for code in swallow_condition_codes(conditions):
                conditions.pop(code, None)


def reduce_swallowed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: Any,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event.get("actor_id") or "")
    target_id = str(event.get("target_id") or "")
    if not actor_id or not target_id or actor_id == target_id:
        return
    combat.setdefault("swallows", {})[target_id] = {
        "by": actor_id,
        "state": "active",
        "conditions": [str(code) for code in event.get("conditions") or []],
        "tick": deepcopy(event.get("tick") or []),
        "tick_at": str(event.get("tick_at") or ""),
        "tick_once": bool(event.get("tick_once")),
        "disgorge_after_tick": bool(event.get("disgorge_after_tick")),
        "damage_threshold": event.get("damage_threshold"),
        "regurgitate_save": deepcopy(event.get("regurgitate_save")),
        "regurgitate_distance_ft": event.get("regurgitate_distance_ft"),
        "corpse_escape_movement_ft": int(event.get("corpse_escape_movement_ft") or 0),
        "blocks_attack": event.get("blocks_attack"),
        "cant_teleport": bool(event.get("cant_teleport")),
        "turn_damage": 0,
        "swallowed_round": int(event.get("swallowed_round", 0) or 0),
        "swallowed_turn_index": int(event.get("swallowed_turn_index", 0) or 0),
    }


def reduce_swallow_ended(
    snapshot: dict[str, Any], event: dict[str, Any], ctx: Any,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    ledger = combat.get("swallows")
    target_id = str(event.get("target_id") or "")
    if isinstance(ledger, dict):
        ledger.pop(target_id, None)
    conditions = ctx.conditions_of(snapshot, combat, target_id)
    for code in swallow_condition_codes(conditions):
        conditions.pop(code, None)
