"""The ``construct`` spell mode: a non-actor spell object with a position.

A construct is the summoning family's second shape: the spell leaves something
on the battlefield that is **not a creature** -- Spiritual Weapon's force,
Arcane Sword's blade, Unseen Servant's shape.  It has no turn slot, no hit
points and cannot be targeted; what it has is a position, the caster's ability
to move it on later turns and (for the weapon-like ones) a strike measured
from where it stands.

Everything about one construct lives in ``combat["constructs"]`` under
``<effect_id>:<owner raw id>``:

* one record per ``(effect, caster)``; casting the spell again replaces it,
* ``expires_at_round`` / ``expires_at_minute`` deadlines like a zone, checked
  by ``expiry_events`` from ``engine._zone_expiry_events`` (re-exported through
  ``spell_repeat``),
* ``concentration`` records disappear through the existing
  ``dnd2024.concentration.ended`` cascade (``reducer_conditions``).

The maneuver ("move up to 20 feet and repeat the attack") is a **capability**
sourced from the construct, not a new action type: ``spell_construct:<spell>``
with the ``construct_maneuver`` kind, priced at the declared action slot.  The
strike itself goes back through ``engine._spell_events(..., repeat=True)`` --
the same attack roll, damage and concentration-check path a cast uses -- so a
construct attack cannot drift from an ordinary spell attack.

Dispatch never compares a mode name: the cast path asks
``ModeShape.construct_target`` and the strike is the ordinary per-target attack
branch.  Intent keys are read through the parameter named ``payload`` so the
coupling audit sees no new intent switches.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..features.models import (
    CapabilityAction,
    CapabilityCost,
    CapabilityCostView,
    CombatCapabilityView,
    FeatureCapability,
)
from .spatial import (
    distance_ft,
    has_placement_input,
    is_grid,
    normalize_position,
    occupied_cells,
    position_of,
    require_target_cell,
)
from .primitives import ACTION_COSTS, CombatIntentError, actor_kind, slot_available
from .spatial_walls import SpatialError

#: The ``capability_id`` namespace, like ``spell_repeat:``: the feature catalog
#: never returns an id starting with this, so ``declared`` answering after it
#: is safe and the two sources cannot shadow each other.
CONSTRUCT_PREFIX = "spell_construct:"

#: The one action kind a construct maneuver runs through.
CONSTRUCT_ACTION_KIND = "construct_maneuver"

#: Payload keys a construct cast owns.  Anything else that only belongs to
#: another placement mode (area origin, teleport distance, summon fields) is
#: refused by ``validate_construct_cast`` instead of being silently ignored.
_PLACEMENT_KEYS = ("target_cell", "construct_distance")


# ---------------------------------------------------------------------------
# Catalog lookup helpers
# ---------------------------------------------------------------------------


def construct_id_for(spell_ref: str, owner_id: str) -> str:
    """The record id one caster's construct of one spell lives under."""

    _kind, raw_id = actor_kind(owner_id)
    return f"{str(spell_ref).removeprefix('spell:')}:{raw_id}"


def owned_constructs(combat: Mapping[str, Any], owner_id: str) -> list[dict[str, Any]]:
    """Every construct record this actor owns, in a stable order."""

    store = combat.get("constructs")
    if not isinstance(store, Mapping):
        return []
    return [
        deepcopy(dict(record))
        for _construct_id, record in sorted(store.items())
        if isinstance(record, Mapping) and str(record.get("caster_id") or "") == owner_id
    ]


def _record_of(
    combat: Mapping[str, Any], spell_ref: str, owner_id: str,
) -> dict[str, Any] | None:
    store = combat.get("constructs")
    if not isinstance(store, Mapping):
        return None
    for record in store.values():
        if (
            isinstance(record, Mapping)
            and str(record.get("spell_ref") or "") == spell_ref
            and str(record.get("caster_id") or "") == owner_id
        ):
            return dict(record)
    return None


def _owned_record(actor: Mapping[str, Any], spell_ref: str) -> Mapping[str, Any] | None:
    for record in actor.get("constructs") or ():
        if isinstance(record, Mapping) and str(record.get("spell_ref") or "") == spell_ref:
            return record
    return None


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------


def _grid_board(combat: Mapping[str, Any]) -> Mapping[str, Any]:
    board = combat.get("board")
    if not isinstance(board, Mapping) or "cell_size" not in board:
        raise CombatIntentError("grid combat has no board")
    return board


def _normalize_cell(combat: Mapping[str, Any], raw: Any) -> dict[str, int]:
    board = _grid_board(combat)
    try:
        point = require_target_cell({"target_cell": raw})
        position = normalize_position(
            {**point, "footprint": {"w": 1, "h": 1}}, board,
        )
    except SpatialError as exc:
        raise CombatIntentError(str(exc)) from exc
    return {"x": int(position["x"]), "y": int(position["y"])}


def _cell_occupied_by_other(
    combat: Mapping[str, Any], actor_id: str, cell: Mapping[str, int],
) -> bool:
    wanted = {(int(cell["x"]), int(cell["y"]))}
    for other_id, position in (combat.get("spatial_position") or {}).items():
        if str(other_id) == str(actor_id) or not isinstance(position, Mapping):
            continue
        if occupied_cells(position) & wanted:
            return True
    return False


def _placement_distance(
    combat: Mapping[str, Any], placement: Mapping[str, Any], target_id: str,
) -> int:
    """Distance in feet from a construct placement to an actor."""

    if is_grid(combat):
        board = _grid_board(combat)
        cell = placement.get("cell") or {}
        try:
            target = position_of(combat, target_id)
        except SpatialError as exc:
            raise CombatIntentError(str(exc)) from exc
        return distance_ft(
            board,
            {"x": int(cell.get("x", 0) or 0), "y": int(cell.get("y", 0) or 0)},
            target,
        )
    position = int(placement.get("position", 0) or 0)
    positions = combat.get("positions") or {}
    return abs(position - int(positions.get(target_id, 0) or 0))


def construct_plan(
    engine: Any, combat: Mapping[str, Any], actor: Mapping[str, Any],
    effect: Mapping[str, Any], payload: Mapping[str, Any], *,
    spell_ref: str, slot_level: int, round_now: int, minute_now: int,
    plan: Any = None,
) -> dict[str, Any]:
    """Where this cast's construct appears and the record the reducer stores.

    Validation calls this and discards the answer; settlement calls it once and
    builds the event from the same record, so the validated placement and the
    settled one cannot disagree.
    """

    from ..spells import duration as spell_duration

    actor_id = str(actor["actor_id"])
    spell = engine.spells.get(spell_ref) or {}
    effect_id = str(spell_ref).removeprefix("spell:")
    range_ft = int(engine._spell_effective_range(actor, spell, effect, plan) or 0)
    if is_grid(combat):
        if payload.get("construct_distance") is not None:
            raise CombatIntentError("a grid construct uses target_cell, not construct_distance")
        raw_cell = payload.get("target_cell")
        if raw_cell is None:
            raise CombatIntentError("a grid construct cast needs target_cell")
        cell = _normalize_cell(combat, raw_cell)
        try:
            caster = position_of(combat, actor_id)
        except SpatialError as exc:
            raise CombatIntentError(str(exc)) from exc
        distance = distance_ft(_grid_board(combat), caster, cell)
        if distance > range_ft:
            raise CombatIntentError(
                f"construct cell is {distance} feet away, range is {range_ft}"
            )
        if (cell["x"], cell["y"]) in occupied_cells(caster):
            raise CombatIntentError("the caster occupies that cell")
        if _cell_occupied_by_other(combat, actor_id, cell):
            raise CombatIntentError("another creature occupies that cell")
        placement: dict[str, Any] = {"cell": cell}
    else:
        if payload.get("target_cell") is not None:
            raise CombatIntentError("a construct target_cell is grid only")
        distance = payload.get("construct_distance")
        if isinstance(distance, bool) or not isinstance(distance, int) or distance == 0:
            raise CombatIntentError("construct distance must be a non-zero integer")
        if abs(distance) > range_ft:
            raise CombatIntentError("construct distance exceeds the spell range")
        origin = int((combat.get("positions") or {}).get(actor_id, 0) or 0)
        placement = {"position": origin + distance}
    resolved = engine._duration_for(effect, spell, int(slot_level), plan)
    expires_at_round, expires_at_minute = spell_duration.zone_deadlines(
        resolved, round_now=int(round_now), minute_now=int(minute_now),
    )
    record: dict[str, Any] = {
        "construct_id": construct_id_for(spell_ref, actor_id),
        "caster_id": actor_id,
        "spell_ref": str(spell_ref),
        "effect_id": effect_id,
        "slot_level": int(slot_level),
        "cost": str(effect["construct_cost"]),
        "move_ft": int(effect["construct_move_ft"]),
        "reach_ft": int(effect.get("construct_reach_ft") or 0),
        "concentration": bool(effect.get("concentration")),
        "expires_at_round": int(expires_at_round),
        "expires_at_minute": int(expires_at_minute),
        **placement,
    }
    return {"construct_id": record["construct_id"], "record": record, "placement": placement}


# ---------------------------------------------------------------------------
# Cast validation and settlement
# ---------------------------------------------------------------------------


def _validate_strike_target(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    effect: Mapping[str, Any], placement: Mapping[str, Any], target_id: str,
) -> None:
    if not target_id:
        raise CombatIntentError("this spell's strike needs a target")
    target = engine._actor_view(instance, combat, target_id)
    if int(target.get("hp", 0) or 0) <= 0:
        raise CombatIntentError("this spell's strike needs a living target")
    reach = int(effect.get("construct_reach_ft") or 0)
    if reach and _placement_distance(combat, placement, target_id) > reach:
        raise CombatIntentError(f"this spell's strike reaches {reach} feet")


def validate_construct_cast(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor: Mapping[str, Any], effect: Mapping[str, Any], payload: Mapping[str, Any],
    *, spell_ref: str, slot_level: int, plan: Any = None,
    target_ids: list[str],
) -> None:
    """Raise before the slot is paid when this construct cast cannot work."""

    if payload.get("metamagic"):
        raise CombatIntentError("metamagic cannot modify a construct spell")
    if payload.get("overchannel"):
        raise CombatIntentError("overchannel cannot maximize a construct spell")
    has_point, has_direction = has_placement_input(payload)
    if has_point or has_direction:
        raise CombatIntentError("construct spells do not take an area placement")
    for foreign in (
        "teleport_distance", "summon_distance", "summon_creature_type",
        "summon_form",
    ):
        if payload.get(foreign) is not None:
            raise CombatIntentError(f"a construct spell does not take {foreign}")
    if len(target_ids) > 1:
        raise CombatIntentError("a construct cast strikes at most one target")
    outcome = construct_plan(
        engine, combat, actor, effect, payload,
        spell_ref=spell_ref, slot_level=slot_level, plan=plan,
        round_now=int(combat.get("round", 0) or 0),
        minute_now=int(engine._logical_minutes(instance)),
    )
    if not target_ids:
        return
    if not effect.get("damage"):
        raise CombatIntentError("this spell's construct does not attack")
    _validate_strike_target(
        engine, instance, combat, effect, outcome["placement"], target_ids[0],
    )


def construct_cast_events(
    engine: Any, instance: Any, combat: Mapping[str, Any], *,
    actor: Mapping[str, Any], effect: Mapping[str, Any], payload: Mapping[str, Any],
    spell_ref: str, slot_level: int, plan: Any = None,
    outcome: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """The event that puts the construct on the battlefield.

    ``outcome`` lets the caller hand in an already computed ``construct_plan``
    answer so the placement validated, placed and struck from is the same one.
    """

    if outcome is None:
        outcome = construct_plan(
            engine, combat, actor, effect, payload,
            spell_ref=spell_ref, slot_level=slot_level, plan=plan,
            round_now=int(combat.get("round", 0) or 0),
            minute_now=int(engine._logical_minutes(instance)),
        )
    return [{
        "type": "dnd2024.construct.created",
        "construct_id": outcome["construct_id"],
        "record": outcome["record"],
    }]


def strike_geometry_combat(
    combat: Mapping[str, Any], caster_id: str, record: Mapping[str, Any],
) -> dict[str, Any]:
    """A combat snapshot whose caster token stands on the construct's space.

    A construct's strike is measured from where the construct is, not from
    the caster (Spiritual Weapon's blade attacks from its own space).  The
    attack, cover and auto-crit helpers resolve positions by actor id, and a
    construct is not an actor, so this copy keeps every id valid and moves
    the caster's position onto the construct's for this one roll.  The real
    state is never touched.
    """

    geometry = dict(combat)
    if is_grid(combat):
        cell = record.get("cell")
        if not isinstance(cell, Mapping):
            raise CombatIntentError("this construct has no cell on the board")
        spatial = dict(combat.get("spatial_position") or {})
        spatial[str(caster_id)] = {
            "x": int(cell.get("x", 0) or 0),
            "y": int(cell.get("y", 0) or 0),
            "footprint": {"w": 1, "h": 1},
        }
        geometry["spatial_position"] = spatial
    else:
        positions = dict(combat.get("positions") or {})
        positions[str(caster_id)] = int(record.get("position", 0) or 0)
        geometry["positions"] = positions
    return geometry


# ---------------------------------------------------------------------------
# The maneuver capability (move, and strike if the declaration has damage)
# ---------------------------------------------------------------------------


def declared(
    effects: Mapping[str, Mapping[str, Any]],
    actor: Mapping[str, Any],
    wanted: str,
) -> FeatureCapability | None:
    """The maneuver capability a live construct declares under ``wanted``.

    Returns ``None`` for every id this source does not own: wrong prefix, a
    spell the actor has no live construct for, a declaration without a price
    in the closed set.  Validation, resolution and availability all ask this
    predicate so a forged id cannot take a different path than a real one.
    """

    wanted = str(wanted or "")
    if not wanted.startswith(CONSTRUCT_PREFIX):
        return None
    spell_ref = wanted[len(CONSTRUCT_PREFIX):]
    effect = effects.get(spell_ref.removeprefix("spell:"))
    if not isinstance(effect, Mapping):
        return None
    cost = str(effect.get("construct_cost") or "")
    if cost not in ACTION_COSTS:
        return None
    if _owned_record(actor, spell_ref) is None:
        return None
    return FeatureCapability(
        id=wanted,
        feature_id=spell_ref,
        cost=CapabilityCost(slot=cost),
        requires_hostile_target=False,
        actions=(CapabilityAction(kind=CONSTRUCT_ACTION_KIND),),
        target_kind="position",
    )


def capability_views(
    effects: Mapping[str, Mapping[str, Any]],
    spells: Any,
    actor: Mapping[str, Any],
    economy: Mapping[str, Any],
    *,
    include_unavailable: bool = False,
) -> tuple[CombatCapabilityView, ...]:
    """One dock row per live construct this actor owns.

    ``current`` is read off the same ``slot_available`` the commit check uses.
    On a board the row is offered only when the declaration has a strike: the
    board movement of a construct needs a cell picker the dock does not have
    yet, and a button whose only possible payload is a numeric theater origin
    would be refused every time it was pressed.
    """

    if actor.get("kind") not in {"player", "companion"}:
        return ()
    rows: list[CombatCapabilityView] = []
    for record in actor.get("constructs") or ():
        if not isinstance(record, Mapping):
            continue
        effect = effects.get(str(record.get("effect_id") or ""))
        if not isinstance(effect, Mapping):
            continue
        cost = str(effect.get("construct_cost") or "")
        if cost not in ACTION_COSTS:
            continue
        usable = slot_available(economy, cost)
        if not usable and not include_unavailable:
            continue
        spell_ref = str(record.get("spell_ref") or "")
        spell = spells.get(spell_ref) or {}
        strike = bool(effect.get("damage"))
        on_board = "cell" in record
        if on_board and not strike:
            continue
        rows.append(CombatCapabilityView(
            id=f"{CONSTRUCT_PREFIX}{spell_ref}",
            feature_id=spell_ref,
            name=str(spell.get("name") or spell_ref),
            available=usable,
            blocked_reason="" if usable else f"no {cost.replace('_', ' ')} left this turn",
            requires_hostile_target=False,
            costs=(CapabilityCostView(
                kind=cost, name=cost.replace("_", " "), amount=1,
                current=1 if usable else 0, maximum=1,
            ),),
            target_kind="creature" if on_board else "position",
            requires_target=strike,
            optional_target=strike,
            origin_limit_ft=0 if on_board else int(effect.get("construct_move_ft") or 0),
            origin_anchor_ft=None if on_board else int(record.get("position", 0) or 0),
        ))
    return tuple(rows)


def _maneuver_placement(
    combat: Mapping[str, Any], record: Mapping[str, Any], payload: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Where the maneuver puts the construct, or ``None`` when it stays put."""

    move_ft = int(record.get("move_ft", 0) or 0)
    origin = payload.get("origin")
    raw_cell = payload.get("target_cell")
    if is_grid(combat):
        if origin is not None:
            raise CombatIntentError("a construct on a board moves with target_cell, not origin")
        if raw_cell is None:
            return None
        cell = _normalize_cell(combat, raw_cell)
        old = record.get("cell") or {}
        old_cell = {"x": int(old.get("x", 0) or 0), "y": int(old.get("y", 0) or 0)}
        if cell == old_cell:
            return None
        distance = distance_ft(_grid_board(combat), old_cell, cell)
        if distance > move_ft:
            raise CombatIntentError(
                f"a construct may travel at most {move_ft} feet at a time"
            )
        caster_id = str(record.get("caster_id") or "")
        if caster_id:
            try:
                caster = position_of(combat, caster_id)
            except SpatialError as exc:
                raise CombatIntentError(str(exc)) from exc
            if (int(cell["x"]), int(cell["y"])) in occupied_cells(caster):
                raise CombatIntentError("the caster occupies that cell")
        if _cell_occupied_by_other(combat, str(record.get("caster_id") or ""), cell):
            raise CombatIntentError("another creature occupies that cell")
        return {"cell": cell}
    if raw_cell is not None:
        raise CombatIntentError("a construct target_cell is grid only")
    if origin is None:
        return None
    if isinstance(origin, bool) or not isinstance(origin, int):
        raise CombatIntentError("a construct's new position must be an integer")
    current = int(record.get("position", 0) or 0)
    if origin == current:
        return None
    if abs(origin - current) > move_ft:
        raise CombatIntentError(
            f"a construct may travel at most {move_ft} feet at a time"
        )
    return {"position": origin}


def _maneuver_plan(
    engine: Any, combat: Mapping[str, Any], actor_id: str,
    capability: FeatureCapability, payload: Mapping[str, Any],
) -> dict[str, Any]:
    spell_ref = str(capability.feature_id)
    record = _record_of(combat, spell_ref, actor_id)
    if record is None:
        raise CombatIntentError("this construct is no longer on the battlefield")
    effect = engine.catalog.spell_effects.get(spell_ref.removeprefix("spell:"))
    if not isinstance(effect, Mapping):
        raise CombatIntentError("this spell has no declared effect")
    return {
        "record": record,
        "effect": effect,
        "placement": _maneuver_placement(combat, record, payload),
        "target_id": str(payload.get("target_id") or ""),
    }


def validate_construct_maneuver(
    engine: Any, capability: FeatureCapability, context: Any,
) -> None:
    """Authority gate for one construct maneuver, run before payment."""

    outcome = _maneuver_plan(
        engine, context.combat, str(context.actor_id), capability, context.intent,
    )
    target_id = outcome["target_id"]
    if not target_id:
        return
    effect = outcome["effect"]
    if not effect.get("damage"):
        raise CombatIntentError("this spell's construct does not attack")
    placement = {**outcome["record"], **(outcome["placement"] or {})}
    _validate_strike_target(
        engine, context.instance, context.combat, effect, placement, target_id,
    )


def construct_maneuver_events(
    engine: Any, capability: FeatureCapability, context: Any, rng: Any,
) -> list[dict[str, Any]]:
    """Move the construct and, when a target is named, repeat its strike."""

    outcome = _maneuver_plan(
        engine, context.combat, str(context.actor_id), capability, context.intent,
    )
    record = outcome["record"]
    events: list[dict[str, Any]] = []
    placement = outcome["placement"]
    if placement is not None:
        events.append({
            "type": "dnd2024.construct.moved",
            "construct_id": str(record["construct_id"]),
            **placement,
        })
    target_id = outcome["target_id"]
    if target_id:
        strike: dict[str, Any] = {
            "actor_id": str(context.actor_id),
            "spell_ref": str(record["spell_ref"]),
            "target_ids": [target_id],
            # The slot the construct was cast with, not the spell's base level:
            # the strike is part of the same cast and keeps its upcast dice.
            "slot_level": int(record.get("slot_level") or 0),
        }
        events.extend(
            engine._spell_events(
                context.instance, context.combat, strike, rng, repeat=True,
                construct={**record, **(placement or {})},
            )
        )
    return events


# ---------------------------------------------------------------------------
# Expiry
# ---------------------------------------------------------------------------


def expiry_events(
    engine: Any, instance: Any, combat: Mapping[str, Any], *,
    end_concentration: Any,
) -> list[dict[str, Any]]:
    """Constructs past either deadline leave the field.

    Both clocks are checked for the same reason zones check both: a fight does
    not advance the world clock and a long rest does not advance the round.
    A concentration construct also ends its caster's concentration through the
    same helper zones use; it is passed in because that helper lives in
    ``area_settlement``, which sits on the engine's import cycle, and this
    module stays a leaf off it.
    """

    now = int(engine._logical_minutes(instance))
    round_now = int(combat.get("round", 0) or 0)
    events: list[dict[str, Any]] = []
    for construct_id, record in sorted((combat.get("constructs") or {}).items()):
        if not isinstance(record, Mapping):
            continue
        round_deadline = record.get("expires_at_round")
        minute_deadline = record.get("expires_at_minute")
        round_spent = (
            isinstance(round_deadline, int) and not isinstance(round_deadline, bool)
            and round_now >= round_deadline
        )
        minute_spent = (
            isinstance(minute_deadline, int) and not isinstance(minute_deadline, bool)
            and now >= minute_deadline
        )
        if not (round_spent or minute_spent):
            continue
        events.append({
            "type": "dnd2024.construct.removed",
            "construct_id": str(construct_id),
            "reason": "expired",
        })
        events.extend(end_concentration(record, "expired", events))
    return events


__all__ = [
    "CONSTRUCT_ACTION_KIND",
    "CONSTRUCT_PREFIX",
    "capability_views",
    "construct_cast_events",
    "construct_id_for",
    "construct_maneuver_events",
    "construct_plan",
    "declared",
    "expiry_events",
    "owned_constructs",
    "strike_geometry_combat",
    "validate_construct_cast",
    "validate_construct_maneuver",
]
