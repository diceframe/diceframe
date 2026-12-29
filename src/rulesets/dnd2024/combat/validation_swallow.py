"""Validation for the stat-block Swallow action and its two combat intents."""

from __future__ import annotations

from typing import Any, Mapping

from .primitives import (
    ACTION_COSTS,
    MAX_ATTACK_DAMAGE_PARTS,
    SIZE_CODES,
    CombatIntentError,
    size_at_most,
    validate_statblock_text,
)
from .action_adapter import validate_damage_formula
from .swallows import (
    SWALLOW_CONDITIONS,
    SWALLOW_TICK_AT,
    swallow_capacity_left,
    swallow_of,
    swallowed_by,
)


def _validate_damage_parts(parts: Any, label: str) -> None:
    from .catalog import DAMAGE_TYPES

    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_ATTACK_DAMAGE_PARTS:
        raise CombatIntentError(f"{label} must list 1 or 2 damage parts")
    for part in parts:
        if not isinstance(part, dict) or set(part) - {"dice", "type"}:
            raise CombatIntentError(f"{label} damage part is invalid")
        validate_damage_formula(part.get("dice"))
        if str(part.get("type") or "") not in DAMAGE_TYPES:
            raise CombatIntentError(f"{label} damage type is invalid")


def validate_swallow_action(
    action: dict[str, Any], label: str, attack_ids: set[str],
) -> None:
    """S0-MM19: the closed shape of one Swallow action declaration."""

    from .catalog import SAVE_ABILITIES

    allowed = {
        "id", "name", "kind", "description", "cost", "ability", "dc",
        "max_target_size", "swallow_max_size", "capacity", "on_fail",
        "conditions", "tick", "tick_at", "tick_once", "disgorge_after_tick",
        "damage_threshold", "regurgitate_save", "regurgitate_distance_ft",
        "corpse_escape_movement_ft", "blocks_attack", "cant_teleport",
        "usage_limits",
    }
    if set(action) - allowed:
        raise CombatIntentError(f"{label} swallow action has unknown field(s)")
    if "name" in action:
        validate_statblock_text(action["name"], f"{label} name")
    if "description" in action:
        validate_statblock_text(action["description"], f"{label} description")
    cost = action.get("cost")
    if cost is not None and cost not in ACTION_COSTS:
        raise CombatIntentError(f"{label} swallow cost is invalid")
    if action.get("usage_limits") is not None:
        raise CombatIntentError(f"{label} swallow action cannot carry usage limits")
    ability = action.get("ability")
    dc = action.get("dc")
    if (ability is None) != (dc is None):
        raise CombatIntentError(f"{label} swallow save needs both ability and DC")
    if ability is not None:
        if not isinstance(ability, str) or ability not in SAVE_ABILITIES:
            raise CombatIntentError(f"{label} swallow save ability is invalid")
        if isinstance(dc, bool) or not isinstance(dc, int) or not 1 <= dc <= 30:
            raise CombatIntentError(f"{label} swallow save DC is invalid")
    max_size = action.get("max_target_size")
    if max_size is not None and (
        not isinstance(max_size, str) or max_size not in SIZE_CODES
    ):
        raise CombatIntentError(f"{label} swallow max_target_size is invalid")
    swallow_size = action.get("swallow_max_size")
    if not isinstance(swallow_size, str) or swallow_size not in SIZE_CODES:
        raise CombatIntentError(f"{label} swallow_max_size is invalid")
    capacity = action.get("capacity")
    if isinstance(capacity, bool) or not isinstance(capacity, int) or not 1 <= capacity <= 8:
        raise CombatIntentError(f"{label} swallow capacity is invalid")
    conditions = action.get("conditions")
    if (
        not isinstance(conditions, list) or not conditions
        or any(not isinstance(code, str) for code in conditions)
        or len(set(conditions)) != len(conditions)
        or any(code not in SWALLOW_CONDITIONS for code in conditions)
    ):
        raise CombatIntentError(f"{label} swallow conditions are invalid")
    _validate_damage_parts(action.get("tick"), f"{label} swallow tick")
    if action.get("tick_at") not in SWALLOW_TICK_AT:
        raise CombatIntentError(f"{label} swallow tick_at is invalid")
    tick_once = action.get("tick_once")
    disgorge = action.get("disgorge_after_tick")
    if not isinstance(tick_once, bool) or not isinstance(disgorge, bool):
        raise CombatIntentError(f"{label} swallow tick flags are invalid")
    if disgorge and not tick_once:
        raise CombatIntentError(f"{label} disgorge requires a single tick")
    if "on_fail" in action and action.get("on_fail") is not None:
        if ability is None:
            raise CombatIntentError(f"{label} swallow on_fail requires a save")
        _validate_damage_parts(action.get("on_fail"), f"{label} swallow on_fail")
    threshold = action.get("damage_threshold")
    save = action.get("regurgitate_save")
    distance = action.get("regurgitate_distance_ft")
    if threshold is None and save is None and distance is None:
        pass
    else:
        if isinstance(threshold, bool) or not isinstance(threshold, int) or not 1 <= threshold <= 1000:
            raise CombatIntentError(f"{label} swallow damage_threshold is invalid")
        if not isinstance(save, dict) or set(save) != {"ability", "dc"}:
            raise CombatIntentError(f"{label} swallow regurgitate_save is invalid")
        if str(save.get("ability") or "") not in SAVE_ABILITIES:
            raise CombatIntentError(f"{label} swallow regurgitate save ability is invalid")
        if isinstance(save.get("dc"), bool) or not isinstance(save.get("dc"), int) or not 1 <= int(save["dc"]) <= 30:
            raise CombatIntentError(f"{label} swallow regurgitate save DC is invalid")
        if isinstance(distance, bool) or not isinstance(distance, int) or not 5 <= distance <= 60:
            raise CombatIntentError(f"{label} swallow regurgitate distance is invalid")
    escape = action.get("corpse_escape_movement_ft")
    if isinstance(escape, bool) or not isinstance(escape, int) or not 5 <= escape <= 60:
        raise CombatIntentError(f"{label} swallow corpse escape movement is invalid")
    blocked = action.get("blocks_attack")
    if blocked is not None:
        if not isinstance(blocked, str) or blocked not in attack_ids:
            raise CombatIntentError(f"{label} swallow blocks_attack is invalid")
    if not isinstance(action.get("cant_teleport"), bool):
        raise CombatIntentError(f"{label} swallow cant_teleport is invalid")


def validate_swallow_intent(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    payload: Mapping[str, Any], actor: Mapping[str, Any],
) -> None:
    """S0-MM19: the target must be Grappled by the swallower and fit the slot."""

    allowed = {
        "intent_id", "type", "expected_version", "submitted_by", "actor_id",
        "target_id", "action_id",
    }
    if set(payload) - allowed:
        raise CombatIntentError("swallow intent has unknown field(s)")
    target_id = str(payload.get("target_id") or "")
    if not target_id:
        raise CombatIntentError("swallow needs a target")
    actor_id = str(actor.get("actor_id") or "")
    action = engine._declared_action(actor, dict(payload))
    if action is None or str(action.get("kind") or "") != "swallow":
        raise CombatIntentError("swallow profile is not available to the actor")
    target = engine._actor_view(instance, combat, target_id)
    if (
        str(target.get("side") or "") == str(actor.get("side") or "")
        or int(target.get("hp", 0) or 0) <= 0
    ):
        raise CombatIntentError("swallow target must be a living hostile actor")
    if swallowed_by(combat, actor_id):
        raise CombatIntentError("a swallowed creature cannot swallow another")
    if swallowed_by(combat, target_id):
        raise CombatIntentError("that creature is already swallowed")
    grapple = (combat.get("grapples") or {}).get(target_id)
    if not isinstance(grapple, dict) or str(grapple.get("by") or "") != actor_id:
        raise CombatIntentError("swallow target must be Grappled by this creature")
    max_size = action.get("max_target_size")
    if max_size is not None and not size_at_most(
        str(target.get("size") or ""), str(max_size),
    ):
        raise CombatIntentError("swallow target is too large")
    if not swallow_capacity_left(combat, actor_id, action):
        raise CombatIntentError("this creature cannot swallow any more targets")


def validate_swallow_escape_intent(
    combat: Mapping[str, Any], payload: Mapping[str, Any],
    actor: Mapping[str, Any], economy: Mapping[str, Any],
) -> None:
    """S0-MM19: only a swallowed creature inside a dead swallower may crawl out."""

    allowed = {
        "intent_id", "type", "expected_version", "submitted_by", "actor_id",
    }
    if set(payload) - allowed:
        raise CombatIntentError("swallow_escape intent has unknown field(s)")
    actor_id = str(actor.get("actor_id") or "")
    record = swallow_of(combat, actor_id)
    if record is None:
        raise CombatIntentError("that creature is not swallowed")
    if str(record.get("state") or "") != "corpse":
        raise CombatIntentError("the swallower must be dead before escaping the corpse")
    cost = int(record.get("corpse_escape_movement_ft") or 0)
    if int(economy.get("movement", 0) or 0) < cost:
        raise CombatIntentError("not enough movement left to escape the corpse")
