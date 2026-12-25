"""The second half of a move whose opportunity-attack window opened.

A move that provokes splits in two: the first intent opens the window and moves
nobody, and the decision that answers it is what actually moves the creature.
That makes the resume a movement entry path in its own right -- it pays the same
cost, carries the same dragged creature, and settles the same areas as a move
nobody interrupted.  It lives here rather than in ``resolution.py`` so both
halves of "a creature changed position" are visible in one place.

Two facts this module owns rather than leaves to the caller:

* an opportunity attack lands *before* the creature leaves, so a mover that
  drops to 0 HP never arrives -- the move is prevented, not shortened, and a
  prevented move settles nothing;
* the resume never rolls dice for the move itself.  The only rolls it causes are
  the settlements it enters, and those belong to ``area_settlement``.
"""

from __future__ import annotations

from typing import Any

from . import spatial
from . import terrain as terrain_rules
from .area_settlement import SettlementStaging, move_entry_events


def opportunity_drops_mover(
    events: list[dict[str, Any]], mover_id: str, hp: int,
) -> bool:
    """Whether what already landed in this batch stopped the mover.

    Only the damage this batch dealt to the mover counts, and only if it takes
    the mover to 0 HP or below: a hit that merely costs them is a hit they walk
    off.
    """

    dealt = sum(
        int(event.get("amount") or 0)
        for event in events
        if event.get("type") == "resource.changed"
        and str(event.get("resource") or "") == "hp"
        and str(event.get("target_id") or "") == mover_id
        and int(event.get("delta") or 0) < 0
    )
    return bool(dealt) and hp - dealt <= 0


def resume_movement_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    movement: dict[str, Any], rng: Any,
    *, staging: SettlementStaging | None = None,
    produced: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Finish the move the window was opened for, and settle what it enters.

    ``movement`` is the payload the pending decision stored: the mover, the cost
    that was quoted before the window opened, the destination, and -- when the
    move drags someone -- that creature.  The dragged creature is moved by its
    own event and settles areas as itself, with its own before/after positions.

    ``produced`` is what the answering batch already emitted: a mover taken to
    0 HP by it never arrives, so the move is prevented rather than shortened and
    settles nothing.  The rule lives here because it is about *this* move, not
    about the decision that interrupted it.
    """

    mover_id = str(movement.get("actor_id") or "")
    if produced is not None:
        hp = int(engine._actor_view(instance, combat, mover_id)["hp"])
        if opportunity_drops_mover(produced, mover_id, hp):
            return []
    space = engine._movement_space(instance, combat)
    mover = _move_event(
        combat, movement, mover_id, instance=instance, space=space,
    )
    events: list[dict[str, Any]] = [mover]
    events.extend(move_entry_events(
        engine, instance, combat, mover, rng=rng, staging=staging,
    ))
    drag_id = str(movement.get("drag_target_id") or "")
    if drag_id:
        dragged = _move_event(
            combat, movement, drag_id, forced=True, movement_cost=0,
        )
        events.append(dragged)
        events.extend(move_entry_events(
            engine, instance, combat, dragged, rng=rng, staging=staging,
        ))
    return events


def _move_event(
    combat: dict[str, Any], movement: dict[str, Any], actor_id: str,
    *, forced: bool = False, movement_cost: int | None = None,
    instance: Any = None,
    space: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One ``position.changed`` event in the shape the mover was quoted."""

    cell = movement.get("target_cell")
    quoted = movement.get("movement_cost")
    if movement_cost is not None:
        cost = movement_cost
    elif quoted is not None:
        cost = int(quoted)
    elif isinstance(cell, dict):
        # S0-TERRAIN1：被推过泥地的人没有花自己的速度，所以地面价只加在
        # 自愿移动上；强制位移仍按直线距离记账。斜向同理。
        cost = (
            spatial.move_cost_ft(combat, actor_id, cell) if forced
            else terrain_rules.move_cost_ft(
                combat, actor_id, cell, instance, space=space,
            )
        )
    else:
        cost = abs(int(movement.get("distance") or 0))
    event: dict[str, Any] = {
        "type": "dnd2024.position.changed", "actor_id": actor_id,
        "movement_cost": cost, "forced": forced,
    }
    if isinstance(cell, dict):
        event.update({"distance": 0, "target_cell": cell})
    else:
        # A dragged creature follows the mover exactly: same event shape, its
        # own coordinate.
        event["distance"] = int(movement.get("distance") or 0)
    return event