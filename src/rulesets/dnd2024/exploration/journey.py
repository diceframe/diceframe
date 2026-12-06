"""Travelling as an action: cost the road and decide the leg.

Three layers already answer three different questions:

* ``src/engine/travel_graph.py`` -- is there a way through, and which one;
* ``exploration/travel.py`` -- how long does that way take;
* ``encounters/rhythm.py`` -- does this leg of road have an encounter.

None of them writes anything.  This module is the one that turns a decision
into a *leg*: how many travel days, where it ends, what the party looks like
when it arrives.  It still writes nothing.

What it deliberately does not do:

* **roll for encounters.**  A travel that rolls needs a table, a model and a GM
  confirmation; mixing that in here would make "the clock moved but nothing
  rolled" and "something rolled but the clock did not move" the same failure.
* **trust the client about where the party stands.**  The origin arrives in a
  :class:`TravelContext` that only the composition root can build, and it is
  built from ``actor:<uid>.location``.  An ``origin`` field on the intent is
  ignored, so a player cannot declare they are already at the gate.
* **write the world.**  ``src.rulesets`` must not import ``world_state`` /
  ``world_events`` / ``world_legality`` (architecture gate); the clock, the
  party position and the process are written by the service that owns the
  transaction.
* **invent a destination marker.**  ``journey_marker`` is content; an unmarked
  map simply has no protected arrival, which is the same statement as J1's
  "no marker, no protection, roll normally".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from src.engine.travel_graph import TravelGraphError, TravelNetwork
from src.rulesets.dnd2024.exploration.travel import (
    DEFAULT_PACE,
    JourneyPlan,
    TravelError,
    plan_journey,
)

TRAVEL_INTENT_TYPE = "exploration.travel"
#: One logical day.  ``advance_world_time`` refuses more than this per call, so
#: a three-day walk is three authoritative writes, not one oversized one.
MINUTES_PER_DAY = 1440
#: The process kind recorded for a walk.  Free-form canonical id by design.
PROCESS_KIND = "party_travel"


class TravelRefusal(ValueError):
    """A journey the server will not run, with a stable machine code."""

    def __init__(self, code: str, **detail: Any) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail

    def __str__(self) -> str:
        if not self.detail:
            return self.code
        pairs = " ".join(f"{key}={value}" for key, value in sorted(self.detail.items()))
        return f"{self.code} ({pairs})"


@dataclass(frozen=True)
class TravelContext:
    """Everything about *this moment* that the ruleset may not read itself.

    Built by the composition root, which alone is allowed to read the world:
    the topology comes from content, the origin from ``actor:<uid>.location``,
    and the clock from the world state.  Handing them in keeps this module pure
    and keeps the ruleset layer out of the world's authority modules.

    ``markers`` maps a location ref to ``"story"`` / ``"safe"``.  It is a
    separate mapping rather than an edge field because it describes the place,
    not the road to it -- and an empty mapping is a legal answer.
    """

    network: TravelNetwork
    origin: str
    start_minutes: int
    markers: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class TravelPlan:
    """A costed, validated walk plus everything the writers need."""

    actor_id: str
    origin: str
    destination: str
    route: tuple[str, ...]
    surfaces: tuple[str, ...]
    miles: float
    minutes: int
    segments: int
    transport: str
    pace: str
    marker: str
    start_minutes: int
    party: tuple[str, ...]

    def event(self) -> dict[str, Any]:
        """The ledger record.  Everything here must replay to the same journey."""

        return {
            "type": "dnd2024.travel.completed",
            "actor_id": self.actor_id,
            "from_ref": self.origin,
            "to_ref": self.destination,
            "route": list(self.route),
            "surfaces": list(self.surfaces),
            "miles": self.miles,
            "minutes": self.minutes,
            "segments": self.segments,
            "transport": self.transport,
            "pace": self.pace,
            "destination_marker": self.marker,
        }

    def journey(self) -> dict[str, Any]:
        """The leg as the encounter gate reads it.

        ``rolled`` and ``triggered`` start at zero because nothing has asked the
        gate yet: this slice moves the party, it does not roll.  J4 advances
        them, one segment at a time, as it asks.
        """

        return {
            "segments": self.segments,
            "rolled": 0,
            "triggered": 0,
            "destination": self.marker,
        }


def journey_segments(start_minutes: int, minutes: int) -> int:
    """How many travel days this walk crosses, midnights + 1.

    A two-hour errand is still one leg: the party is on the road, and a road
    with no roll at all would make short trips free of risk.  Crossing midnight
    starts a new day -- the party slept, ate and walked again.
    """

    if minutes <= 0:
        return 1
    return (start_minutes + minutes) // MINUTES_PER_DAY - start_minutes // MINUTES_PER_DAY + 1


def resolve_travel(
    instance: Any, intent: Mapping[str, Any], context: TravelContext | None,
) -> TravelPlan:
    """Validate and cost one walk.  Reads the instance, writes nothing.

    Raises :class:`TravelRefusal` for anything the server will not run and
    :class:`TravelError` for a map that cannot be costed (which content
    validation should already have rejected).
    """

    if context is None:
        raise TravelRefusal("travel_unavailable")
    uid = str(intent.get("actor_id") or "").removeprefix("player:")
    destination = str(intent.get("destination") or "").strip()
    if not destination:
        raise TravelRefusal("destination_required")
    origin = str(context.origin or "").strip()
    if not origin:
        raise TravelRefusal("no_known_location", actor=uid)
    if destination == origin:
        raise TravelRefusal("already_there", location=destination)
    transport = str(intent.get("transport") or "foot")
    pace = str(intent.get("pace") or DEFAULT_PACE)
    try:
        plan = plan_journey(
            context.network, origin, destination, transport=transport, pace=pace,
        )
    except TravelGraphError as exc:
        # 图上没有这个节点：作者写错，或客户端编了地名。与「有节点但无路」
        # 是两种不同的错误，提示也必须不同。
        raise TravelRefusal(exc.code, **exc.detail) from exc
    except TravelError as exc:
        raise TravelRefusal(exc.code, **exc.detail) from exc
    if plan is None:
        raise TravelRefusal("no_route", from_ref=origin, to_ref=destination)
    marker = str(context.markers.get(destination) or "").strip().casefold()
    return _plan_of(
        plan, uid=uid, origin=origin, destination=destination,
        transport=transport, pace=pace, marker=marker,
        start=int(context.start_minutes),
        party=tuple(str(item) for item in getattr(instance, "players", {})),
    )


def _plan_of(
    plan: JourneyPlan, *, uid: str, origin: str, destination: str,
    transport: str, pace: str, marker: str, start: int, party: tuple[str, ...],
) -> TravelPlan:
    return TravelPlan(
        actor_id=f"player:{uid}",
        origin=origin,
        destination=destination,
        route=tuple(plan.nodes),
        surfaces=tuple(plan.surfaces),
        miles=float(plan.miles),
        minutes=int(plan.minutes),
        segments=journey_segments(start, int(plan.minutes)),
        transport=transport,
        pace=pace,
        marker=marker,
        start_minutes=start,
        party=party,
    )


__all__ = [
    "MINUTES_PER_DAY",
    "PROCESS_KIND",
    "TRAVEL_INTENT_TYPE",
    "TravelContext",
    "TravelPlan",
    "TravelRefusal",
    "journey_segments",
    "resolve_travel",
]
