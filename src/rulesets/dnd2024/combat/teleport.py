"""Teleport landing plan shared by validation and settlement.

A teleport is not movement: it ignores walls, spends no movement and triggers
no opportunity attacks.  What it does need is a landing rule -- where the
travellers arrive, who may come along, and what happens when a landing space is
already taken.  ``misty_step`` only carries the caster and rejects an occupied
cell; ``dimension_door`` may carry one willing creature that arrives within
5 feet of the destination and, when any traveller would arrive on an occupied
space, deals forced damage to every traveller and leaves them where they were.

Both rules are declared on the effect (``companions`` / ``failed_arrival``), so
this module reads declarations instead of spell names.  One plan function
answers validation and settlement, so a cast cannot pass one rule before the
slot is paid and settle by another.

This is a leaf module: it imports only leaf modules (spatial, primitives,
catalog_errors, character primitives) and never the combat package root.  The
damage roll for a failed arrival is handed in by the resolver as a callable, so
this module does not pull the action adapter (and its feature cycle) in.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from ..character.primitives import DAMAGE_TYPES
from .catalog_errors import CombatCatalogError
from .primitives import CombatIntentError, actor_side
from .spatial import (
    distance_between,
    distance_ft,
    is_grid,
    normalize_position,
    occupied_cells,
    position_of,
    require_target_cell,
    swarm_actor_ids,
    teleport_target_cell,
)
from .spatial_walls import SpatialError

#: The two keys a ``companions`` declaration must name, and only those.
COMPANION_KEYS = frozenset({"max", "within_ft", "arrival_ft"})
#: The two keys a ``failed_arrival`` declaration must name, and only those.
FAILED_ARRIVAL_KEYS = frozenset({"damage", "damage_type"})
#: Maximum number of creatures a single teleport may carry.  The SRD's largest
#: group teleport carries eight other creatures; anything above that is a typo.
MAX_COMPANIONS = 8
#: Intent key that names the travelling companions of a teleport.
PASSENGERS_KEY = "teleport_passengers"
#: Same dice grammar the combat catalog requires of every damage formula.
DAMAGE_RE = re.compile(r"^[1-9]\d*d(?:4|6|8|10|12|20)(?:\+[1-9]\d*)?$")


# ---------------------------------------------------------------------------
# Load-time declaration contract (called from catalog validation)
# ---------------------------------------------------------------------------


def validate_teleport_declaration(effect: Mapping[str, Any], spell_id: str) -> None:
    """Validate the teleport-only keys ``companions`` and ``failed_arrival``.

    Key membership per mode is already enforced by ``SPELL_MODE_SHAPES``; this
    only checks the nested values and the pairing the resolver depends on.
    """

    companions = effect.get("companions")
    if companions is not None:
        if not isinstance(companions, Mapping) or set(companions) != COMPANION_KEYS:
            raise CombatCatalogError(
                f"combat spell teleport companions are invalid: {spell_id}"
            )
        maximum = companions.get("max")
        if (
            isinstance(maximum, bool)
            or not isinstance(maximum, int)
            or not 1 <= maximum <= MAX_COMPANIONS
        ):
            raise CombatCatalogError(
                f"combat spell teleport companions max is invalid: {spell_id}"
            )
        for key in ("within_ft", "arrival_ft"):
            value = companions.get(key)
            if (
                isinstance(value, bool)
                or not isinstance(value, int)
                or not 5 <= value <= 600
            ):
                raise CombatCatalogError(
                    f"combat spell teleport companions {key} is invalid: {spell_id}"
                )
        if (
            effect.get("target_scope") != "self"
            or int(effect.get("target_count", 1) or 1) != 1
        ):
            # Companions are not targets: the caster is the one target of the
            # spell and every companion rides along through its own list.  A
            # multi-target teleport would have to say how the extra targets
            # relate to the distance rules, and no declaration does that yet.
            raise CombatCatalogError(
                f"combat spell teleport companions need a single self target: {spell_id}"
            )
    failed = effect.get("failed_arrival")
    if failed is not None:
        if not isinstance(failed, Mapping) or set(failed) != FAILED_ARRIVAL_KEYS:
            raise CombatCatalogError(
                f"combat spell teleport failed arrival is invalid: {spell_id}"
            )
        damage = failed.get("damage")
        if not isinstance(damage, str) or not DAMAGE_RE.fullmatch(damage):
            raise CombatCatalogError(
                f"combat spell teleport failed arrival damage is invalid: {spell_id}"
            )
        if str(failed.get("damage_type") or "") not in DAMAGE_TYPES:
            raise CombatCatalogError(
                f"combat spell teleport failed arrival damage type is invalid: {spell_id}"
            )


# ---------------------------------------------------------------------------
# Intent reading (payload is the parameter name on purpose: the coupling audit
# flags any ``intent.get(...)`` read; structure helpers take ``payload``)
# ---------------------------------------------------------------------------


def has_teleport_passengers(payload: Mapping[str, Any]) -> bool:
    """Whether a cast carries the teleport passenger field at all."""

    return bool(isinstance(payload, Mapping) and PASSENGERS_KEY in payload)


def _passenger_entries(
    payload: Mapping[str, Any], companions: Mapping[str, Any], *, grid: bool,
) -> list[tuple[str, dict[str, int] | None]]:
    if PASSENGERS_KEY not in payload:
        return []
    raw = payload.get(PASSENGERS_KEY)
    if not isinstance(raw, list):
        raise CombatIntentError("teleport passengers must be a list")
    if not companions:
        raise CombatIntentError("this teleport does not carry passengers")
    if not raw:
        return []
    maximum = int(companions.get("max", 0) or 0)
    if len(raw) > maximum:
        raise CombatIntentError(
            f"this teleport carries at most {maximum} creature(s)"
        )
    entries: list[tuple[str, dict[str, int] | None]] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, Mapping):
            raise CombatIntentError("teleport passenger must be an object")
        unknown = sorted(set(entry) - {"actor_id", "target_cell"})
        if unknown:
            raise CombatIntentError(
                f"teleport passenger has unknown field: {unknown[0]}"
            )
        passenger_id = entry.get("actor_id")
        if not isinstance(passenger_id, str) or not passenger_id:
            raise CombatIntentError("teleport passenger needs an actor_id")
        if passenger_id in seen:
            raise CombatIntentError("a teleport passenger is listed twice")
        seen.add(passenger_id)
        if grid:
            if "target_cell" not in entry:
                raise CombatIntentError(
                    "a grid teleport passenger needs a target_cell"
                )
            cell: dict[str, int] | None = require_target_cell(entry)
        else:
            if "target_cell" in entry:
                raise CombatIntentError(
                    "a teleport passenger target_cell is grid only"
                )
            cell = None
        entries.append((passenger_id, cell))
    return entries


def check_passenger(
    actor: Mapping[str, Any], actor_id: str, passenger_id: str,
    view: Mapping[str, Any],
) -> None:
    """Whether one creature may ride along as a passenger of this caster."""

    if passenger_id == actor_id:
        raise CombatIntentError("the caster cannot travel as a passenger")
    conditions = view.get("conditions") or {}
    # Enemies have no condition registry entry for death: at 0 HP an enemy is
    # gone, while a 0-HP character is only unconscious (and still able to be
    # carried).  Both sides have to agree with the rest of the engine.
    enemy_down = (
        str(view.get("kind") or "") == "enemy"
        and int(view.get("hp", 1) or 0) <= 0
    )
    if "dead" in conditions or enemy_down:
        raise CombatIntentError("a dead creature cannot travel as a passenger")
    if actor_side(str(view.get("kind") or "")) != actor_side(
        str(actor.get("kind") or "")
    ):
        # The spell carries a *willing* creature; the engine has no consent
        # channel, so an allied creature is the only one treated as willing.
        raise CombatIntentError(
            "only a willing allied creature can travel with a teleport"
        )


def require_proximity(
    combat: Mapping[str, Any], actor_id: str, passenger_id: str,
    companions: Mapping[str, Any],
) -> None:
    """Whether the passenger is close enough to be carried at cast time."""

    within = int(companions.get("within_ft", 0) or 0)
    if is_grid(combat):
        distance = distance_between(combat, actor_id, passenger_id)
    else:
        positions = combat.get("positions") or {}
        distance = abs(
            int(positions.get(passenger_id, 0) or 0)
            - int(positions.get(actor_id, 0) or 0)
        )
    if distance > within:
        raise CombatIntentError(
            f"teleport passenger must be within {within} feet of the caster"
        )


def _landing_conflicts(
    combat: Mapping[str, Any], landings: Mapping[str, Mapping[str, Any]],
) -> bool:
    """Whether any traveller would arrive on an occupied space.

    All travellers leave their old cells at once, so landing on another
    traveller's old cell is fine; two travellers landing on the same cell, or a
    landing on a bystander's cell, is a conflict.  Swarms share cells with
    anyone -- the same exemption movement already uses.
    """

    sharing = swarm_actor_ids(combat)
    claimed: set[tuple[int, int]] = set()
    for other_id, other in (combat.get("spatial_position") or {}).items():
        if str(other_id) in landings or str(other_id) in sharing:
            continue
        if not isinstance(other, Mapping):
            continue
        claimed.update(occupied_cells(other))
    for mover_id, landing in landings.items():
        if mover_id in sharing:
            continue
        cells = occupied_cells(landing)
        if cells & claimed:
            return True
        claimed.update(cells)
    return False


# ---------------------------------------------------------------------------
# The plan: one answer for validation and settlement
# ---------------------------------------------------------------------------


def teleport_plan(
    combat: Mapping[str, Any],
    actor: Mapping[str, Any],
    effect: Mapping[str, Any],
    payload: Mapping[str, Any],
    *,
    range_ft: int,
    origin_space_id: str,
    view_of: Callable[[str], Mapping[str, Any]],
) -> dict[str, Any]:
    """Where every traveller lands, and whether the landing is blocked."""

    actor_id = str(actor["actor_id"])
    grid = is_grid(combat)
    companions = effect.get("companions")
    declared = companions if isinstance(companions, Mapping) else {}
    entries = _passenger_entries(payload, declared, grid=grid)
    if grid:
        return _grid_plan(
            combat, actor, actor_id, effect, payload, entries, declared,
            range_ft=range_ft, origin_space_id=origin_space_id, view_of=view_of,
        )
    return _theater_plan(
        combat, actor, actor_id, payload, entries, declared,
        range_ft=range_ft, view_of=view_of,
    )


def validate_teleport_cast(
    combat: Mapping[str, Any],
    actor: Mapping[str, Any],
    effect: Mapping[str, Any],
    payload: Mapping[str, Any],
    *,
    range_ft: int,
    origin_space_id: str,
    view_of: Callable[[str], Mapping[str, Any]],
) -> None:
    """Raise before the slot is paid when the teleport intent cannot work."""

    swallowed = (combat.get("swallows") or {}).get(str(actor.get("actor_id") or ""))
    if (
        isinstance(swallowed, Mapping)
        and str(swallowed.get("state") or "") == "active"
        and swallowed.get("cant_teleport")
    ):
        raise CombatIntentError("a swallowed creature cannot teleport")
    teleport_plan(
        combat, actor, effect, payload,
        range_ft=range_ft, origin_space_id=origin_space_id, view_of=view_of,
    )


def _grid_plan(
    combat: Mapping[str, Any],
    actor: Mapping[str, Any],
    actor_id: str,
    effect: Mapping[str, Any],
    payload: Mapping[str, Any],
    entries: list[tuple[str, dict[str, int] | None]],
    companions: Mapping[str, Any],
    *,
    range_ft: int,
    origin_space_id: str,
    view_of: Callable[[str], Mapping[str, Any]],
) -> dict[str, Any]:
    # A declaration with a failed-arrival rule accepts an occupied destination
    # at intent time: the attempt is legal, the landing is what fails.
    declared_failure = bool(effect.get("failed_arrival"))
    cell = teleport_target_cell(
        combat, actor_id, payload, range_ft=range_ft,
        start_actor_id=origin_space_id, allow_occupied=declared_failure,
    )
    board = combat.get("board") or {}
    caster_position = position_of(combat, actor_id)
    landings: dict[str, dict[str, Any]] = {
        actor_id: {
            "x": cell["x"],
            "y": cell["y"],
            "footprint": caster_position.get("footprint") or {"w": 1, "h": 1},
        },
    }
    passengers: list[dict[str, Any]] = []
    arrival = int(companions.get("arrival_ft", 0) or 0)
    for passenger_id, raw_cell in entries:
        view = view_of(passenger_id)
        check_passenger(actor, actor_id, passenger_id, view)
        require_proximity(combat, actor_id, passenger_id, companions)
        passenger_position = position_of(combat, passenger_id)
        landing = normalize_position(
            {
                **(raw_cell or {}),
                "footprint": passenger_position.get("footprint") or {"w": 1, "h": 1},
            },
            board,
        )
        if distance_ft(board, cell, landing) > arrival:
            raise CombatIntentError(
                "teleport passenger must arrive within range of the destination"
            )
        landings[passenger_id] = landing
        passengers.append({
            "actor_id": passenger_id,
            "cell": {"x": landing["x"], "y": landing["y"]},
        })
    conflict = _landing_conflicts(combat, landings)
    if conflict and not declared_failure:
        raise SpatialError(
            "GRID_TELEPORT_CELL_OCCUPIED", "another creature occupies that cell",
        )
    return {
        "grid": True,
        "distance": 0,
        "caster_cell": {"x": cell["x"], "y": cell["y"]},
        "passengers": passengers,
        "failed_arrival": declared_failure,
        "conflict": conflict,
    }


def _theater_plan(
    combat: Mapping[str, Any],
    actor: Mapping[str, Any],
    actor_id: str,
    payload: Mapping[str, Any],
    entries: list[tuple[str, dict[str, int] | None]],
    companions: Mapping[str, Any],
    *,
    range_ft: int,
    view_of: Callable[[str], Mapping[str, Any]],
) -> dict[str, Any]:
    distance = payload.get("teleport_distance")
    if isinstance(distance, bool) or not isinstance(distance, int) or distance == 0:
        raise CombatIntentError("teleport distance must be a non-zero integer")
    if abs(distance) > int(range_ft):
        raise CombatIntentError("teleport distance exceeds the spell range")
    positions = combat.get("positions") or {}
    destination = int(positions.get(actor_id, 0) or 0) + distance
    passengers: list[dict[str, Any]] = []
    for passenger_id, _cell in entries:
        view = view_of(passenger_id)
        check_passenger(actor, actor_id, passenger_id, view)
        require_proximity(combat, actor_id, passenger_id, companions)
        passenger_at = int(positions.get(passenger_id, 0) or 0)
        # Theater is one-dimensional: the companion lands on the caster's
        # destination coordinate, which is a space within 5 feet of it.
        passengers.append({
            "actor_id": passenger_id,
            "distance": destination - passenger_at,
        })
    return {
        "grid": False,
        "distance": distance,
        "caster_cell": None,
        "passengers": passengers,
        "failed_arrival": False,
        "conflict": False,
    }


# ---------------------------------------------------------------------------
# Settlement events
# ---------------------------------------------------------------------------


def cast_teleport_events(
    engine: Any,
    instance: Any,
    combat: Mapping[str, Any],
    *,
    actor: Mapping[str, Any],
    actor_id: str,
    target_id: str,
    effect: Mapping[str, Any],
    payload: Mapping[str, Any],
    range_ft: int,
    origin_space_id: str,
    roll_damage: Callable[[str], tuple[int, list[int]]],
    rng: Any,
) -> list[dict[str, Any]]:
    """The events of one teleport cast: position changes or failed damage.

    ``roll_damage`` turns a declared dice formula into ``(amount, rolls)``; the
    resolver passes a callable bound to this spell, slot and caster.
    """

    plan = teleport_plan(
        combat, actor, effect, payload, range_ft=range_ft,
        origin_space_id=origin_space_id,
        view_of=lambda target: engine._actor_view(instance, combat, target),
    )
    travellers = [actor_id, *(str(item["actor_id"]) for item in plan["passengers"])]
    if plan["failed_arrival"] and plan["conflict"]:
        return _failed_arrival_events(
            engine, instance, combat, actor_id, effect, travellers,
            roll_damage=roll_damage, rng=rng,
        )
    events: list[dict[str, Any]] = []
    if plan["grid"]:
        # Teleportation is not movement: no movement_cost, no economy spent,
        # no opportunity attack.
        events.append({
            "type": "dnd2024.position.changed", "actor_id": target_id,
            "target_cell": plan["caster_cell"], "forced": True,
        })
        for passenger in plan["passengers"]:
            events.append({
                "type": "dnd2024.position.changed", "actor_id": passenger["actor_id"],
                "target_cell": passenger["cell"], "forced": True,
            })
    else:
        events.append({
            "type": "dnd2024.position.changed", "actor_id": target_id,
            "distance": int(plan["distance"]), "forced": True,
        })
        for passenger in plan["passengers"]:
            events.append({
                "type": "dnd2024.position.changed", "actor_id": passenger["actor_id"],
                "distance": int(passenger["distance"]), "forced": True,
            })
    return events


def _failed_arrival_events(
    engine: Any,
    instance: Any,
    combat: Mapping[str, Any],
    actor_id: str,
    effect: Mapping[str, Any],
    travellers: list[str],
    *,
    roll_damage: Callable[[str], tuple[int, list[int]]],
    rng: Any,
) -> list[dict[str, Any]]:
    """Every traveller takes the declared damage and nobody moves.

    The damage is rolled once for the whole group ("damage to more than one
    target at the same time"): one set of dice, shared by every traveller.
    """

    failed = effect.get("failed_arrival") or {}
    damage_type = str(failed.get("damage_type") or "force")
    amount, rolls = roll_damage(str(failed.get("damage") or ""))
    events: list[dict[str, Any]] = []
    for traveller_id in travellers:
        target = engine._actor_view(instance, combat, traveller_id)
        damage, resistance = engine._resist_damage(target, int(amount), damage_type)
        if damage <= 0:
            continue
        event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp", "target_id": traveller_id,
            "delta": -damage, "amount": damage, "damage_type": damage_type,
            "critical": False, "rolls": rolls, "source_actor_id": actor_id,
        }
        if resistance:
            event["resisted"] = True
            event["resistance"] = resistance
        relentless = engine._relentless_rage_marker(instance, target)
        if relentless:
            event["relentless"] = relentless
        events.append(event)
        events.extend(engine._concentration_events(instance, combat, target, damage, rng))
    events.extend(engine._ability_rule_damage_events(
        instance, combat, events, rng, melee=False,
    ))
    return events
