"""Travelling as one transaction: resolve the leg, then write it once.

The ruleset decides *what* the leg is; this module is the only place that
writes it.  Two authorities are involved and they are not the same container:

* the world owns the clock, the party's position and the process record;
* the ruleset owns ``journey`` (the leg the encounter gate reads).

They are written in that order because ``apply_event_batch`` bumps the ruleset
version.  A failure after that bump would need a ruleset rollback, which is
deeper and easier to get wrong than restoring one ``world_state`` snapshot.

This module deliberately names no D&D 2024 symbol -- no import, no event type.
The generic backend must reach a concrete ruleset through the runtime object,
the same way ``ruleset_rest`` does; a concrete import here would be recorded as
new debt against an empty baseline.  What it needs from the resolution is the
``travel`` summary the runtime returns, which is plain numbers and ids.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable, Mapping

from src.engine.world.read import fact_value
from src.engine.world_legality import actor_location_fact_key
from src.engine.world_state import (
    apply_world_ops,
    clock_from_minutes,
    clock_to_minutes,
    world_clock,
)
from src.webui.services.world_time import advance_game_time

#: The process kind recorded for a walk.  A generic word on purpose: the world
#: stores free-form canonical ids and must not learn a ruleset vocabulary.
PROCESS_KIND = "party_travel"


def travel_context(
    instance: Any, travel: Mapping[str, Any] | None, uid: str,
) -> dict[str, Any] | None:
    """Add what the ruleset may not read itself: position and clock.

    ``travel`` carries the topology and destination markers (content), and the
    caller may have filled them already.  The origin and the clock always come
    from here -- a caller that supplied its own origin would be declaring where
    the party stands, which is the one thing a journey must not accept.

    A missing position is *not* defaulted: the resolver refuses an empty origin,
    so the failure stays a refusal with a code instead of a walk from nowhere.
    """

    if not travel:
        return None
    state = getattr(instance, "world_state", None)
    return {
        **travel,
        "origin": str(fact_value(state, actor_location_fact_key(uid)) or "").strip(),
        "start_minutes": clock_to_minutes(world_clock(state)),
    }


def commit_travel(
    instance: Any,
    runtime: Any,
    intent: Mapping[str, Any],
    rng: Any,
    travel: Mapping[str, Any] | None,
    *,
    advance_adventure_world: Callable[[Any], Any] | None = None,
) -> dict[str, Any]:
    """Resolve one walk and write it: clock, party position, process, leg.

    A replay returns the original receipt without touching the world: the first
    run already moved the clock, and moving it twice for one intent is exactly
    the double-charge the ledger exists to prevent.
    """

    uid = str(intent.get("actor_id") or "").removeprefix("player:")
    context = travel_context(instance, travel, uid)
    resolved = runtime.resolve_intent(instance, intent, rng, travel=context)
    if not resolved.get("ok"):
        return resolved
    if resolved.get("replayed"):
        return resolved
    leg = resolved.get("travel")
    if not isinstance(leg, Mapping):  # pragma: no cover - resolve always emits it
        return {"ok": False, "code": "TRAVEL_UNRESOLVED", "error": "travel produced no leg"}
    before_world = deepcopy(getattr(instance, "world_state", None))
    try:
        _write_world(instance, leg, uid, advance_adventure_world)
        applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    except Exception:
        instance.world_state = before_world
        raise
    return {
        **resolved,
        "applied": bool(applied.get("applied")),
        "duplicate": bool(applied.get("duplicate")),
        "clock": dict(world_clock(instance.world_state)),
        "journey": {
            "segments": int(leg["segments"]),
            "rolled": int(leg.get("rolled", 0) or 0),
            "triggered": int(leg.get("triggered", 0) or 0),
            "destination": str(leg.get("destination_marker") or ""),
        },
    }


def _write_world(
    instance: Any,
    leg: Mapping[str, Any],
    uid: str,
    advance_adventure_world: Callable[[Any], Any] | None,
) -> None:
    """Start the walk, move the clock, then land the party.

    Position is written last on purpose: a scheduled event that comes due while
    the party is walking should see them still on the road, not already at the
    destination.
    """

    origin = str(leg["from_ref"])
    destination = str(leg["to_ref"])
    minutes = int(leg["minutes"])
    party = [str(item) for item in getattr(instance, "players", {})]
    start = clock_to_minutes(world_clock(getattr(instance, "world_state", None)))
    apply_world_ops(instance, [{
        "op": "start_process",
        "process_id": f"travel:{uid}:{start}",
        "kind": PROCESS_KIND,
        "participants": party,
        "location": origin,
        "due_at": clock_from_minutes(start + minutes),
    }])
    # ``advance_game_time`` already splits by ``MAX_ADVANCE_MINUTES`` and lets
    # adventure gates and world memory follow, which a raw clock write would not.
    advance_game_time(
        instance, minutes, advance_adventure_world=advance_adventure_world,
    )
    apply_world_ops(instance, [
        {"op": "set_fact", "key": actor_location_fact_key(member), "value": destination}
        for member in party
    ])


__all__ = ["PROCESS_KIND", "commit_travel", "travel_context"]
