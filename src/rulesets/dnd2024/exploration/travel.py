"""How long the road takes: the D&D half of the journey clock.

`src/engine/travel_graph.py` knows topology and nothing else.  This module adds
the numbers, because "a mile takes twenty minutes" is a ruleset statement, not
a graph property.

The shape is deliberate:

    minutes = Σ ( miles / speed(transport, surface, pace) ) × 60

Two dimensions, not one.  A horse on a road and a horse on a mountain track are
not the same animal, and a boat is not a fast walker -- it is the only thing
that can use a river at all.  Collapsing this into "average party speed" is how
a map ends up claiming the mountain pass is the short way round.

Nothing here reads game state, rolls dice or writes anything.  The caller owns
the clock; this only answers what the clock should be asked to advance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any
from src.engine.travel_graph import (
    Route,
    TravelEdge,
    TravelGraphError,
    TravelNetwork,
    shortest_route,
)

#: PHB 2024 travel pace, in miles per hour.  200/300/400 feet per minute.
TRAVEL_PACE_MPH: dict[str, float] = {
    "slow": 2.0,
    "normal": 3.0,
    "fast": 4.0,
}
DEFAULT_PACE = "normal"

#: How much a kind of ground slows the same traveller down.  ``road`` is the
#: baseline; ``trackless`` is the difficult-terrain halving that both 5e and
#: 2024 use; ``trail`` at 0.75 is *our* design number, not an SRD one -- a path
#: you have to follow is slower than a road you can walk abreast on, and faster
#: than country with no path at all.
SURFACE_FACTOR: dict[str, float] = {
    "road": 1.0,
    "trail": 0.75,
    "trackless": 0.5,
    "water": 0.0,
}
#: Overland speed for a mount, in miles per hour.  ``speed / 10`` is the
#: conversion both 5e and 2024 use for travel pace; a riding horse has speed 60.
#: ``None`` means "use the party's pace instead".
TRANSPORT_MPH: dict[str, float | None] = {
    "foot": None,
    "horse": 6.0,
}
#: Transport this slice deliberately refuses rather than invents a speed for.
UNSUPPORTED_TRANSPORT = frozenset({"boat"})

#: A marching day holds eight hours of walking; the rest is camp.  ``miles``
#: only ever costs the walk, so ``minutes`` without this would claim a 48-hour
#: march is two days long -- it crosses two midnights and is six days.
MARCH_MINUTES_PER_DAY = 480
#: Camp between two marching days, in minutes: the eight-hour long rest plus the
#: watches and chores around it.  Camp is time, not recovery -- see the module
#: docstring of ``exploration/journey.py`` for who owns rest effects.
CAMP_MINUTES = 960


class TravelError(ValueError):
    """A journey that cannot be costed, with a stable machine code."""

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
class JourneyPlan:
    """A costed walk: which places, how far, how long.

    ``minutes`` is the whole journey -- marching plus the camps it needs -- because
    that is what the clock is asked to advance and what the segment count is cut
    from.  ``march_minutes`` is the walking half, which is what "how long on the
    road" means to a traveller.  ``node_minutes`` is the arrival time of every
    node, so a stop mid-journey can name the last place the party actually
    reached without inventing a place.
    """

    nodes: tuple[str, ...]
    miles: float
    minutes: int
    surfaces: tuple[str, ...]
    march_minutes: int = 0
    node_minutes: tuple[int, ...] = ()
    node_miles: tuple[float, ...] = ()

    @property
    def hours(self) -> float:
        """Hours actually spent walking, not hours elapsed."""

        return (self.march_minutes or self.minutes) / 60.0


def speed_mph(transport: str = "foot", surface: str = "road", pace: str = DEFAULT_PACE) -> float:
    """Miles per hour for one traveller on one kind of ground.

    Raises :class:`TravelError` rather than returning zero: a zero speed would
    make the route infinitely long and turn a data mistake into a hang.
    """

    if transport in UNSUPPORTED_TRANSPORT:
        # 不编船速。DMG 的船只表不在 SRD 5.2.1 里，仓库也没有这份数据；
        # 编一个「2 mph」会让 J3 的时钟推进建立在猜测上，而这类错只会在
        # 玩家问「为什么帆船和划艇一样快」时现形。
        raise TravelError("transport_unsupported", transport=transport)
    if transport not in TRANSPORT_MPH:
        raise TravelError("transport_unknown", transport=transport)
    if surface not in SURFACE_FACTOR:
        raise TravelError("surface_unknown", surface=surface)
    if pace not in TRAVEL_PACE_MPH:
        raise TravelError("pace_unknown", pace=pace)
    factor = SURFACE_FACTOR[surface]
    if factor <= 0:
        raise TravelError("surface_not_walkable", surface=surface, transport=transport)
    base = TRANSPORT_MPH[transport]
    if base is None:
        base = TRAVEL_PACE_MPH[pace]
    return base * factor


def edge_minutes(edge: TravelEdge, *, transport: str = "foot", pace: str = DEFAULT_PACE) -> float:
    """Unrounded minutes for one leg; kept float for path comparison."""

    return edge.miles / speed_mph(transport, edge.surface, pace) * 60.0


def travel_minutes(
    network: TravelNetwork,
    nodes: tuple[str, ...] | list[str],
    *,
    transport: str = "foot",
    pace: str = DEFAULT_PACE,
) -> int:
    """Minutes to walk an already-decided route, in order.

    The route must be a chain of declared edges.  A missing edge is an error,
    not an invitation to fly: the whole point of the edge table is that a leg
    which does not exist cannot be walked.
    """

    total = 0.0
    for index in range(len(nodes) - 1):
        left, right = nodes[index], nodes[index + 1]
        edge = network.edge_between(left, right)
        if edge is None:
            raise TravelError("no_such_edge", from_ref=left, to_ref=right)
        total += edge_minutes(edge, transport=transport, pace=pace)
    return _whole_minutes(total)


def plan_journey(
    network: TravelNetwork,
    start: str,
    destination: str,
    *,
    transport: str = "foot",
    pace: str = DEFAULT_PACE,
) -> JourneyPlan | None:
    """The fastest route, costed.  ``None`` when no route exists.

    "Fastest" is measured in minutes, never in miles.  Ten miles of trackless
    country is a longer afternoon than twelve miles of road, and a player who
    asks "how long until we get there" is asking about the afternoon.
    """

    def weight(edge: TravelEdge) -> float:
        # 走不了的路不是「错误」，是「这条边用不上」：地图上有河，不代表
        # 步行去隔壁村子这件事出错。真正走不通会在下面单独报出来。
        try:
            return edge_minutes(edge, transport=transport, pace=pace)
        except TravelError:
            return math.inf

    _validate_mode(transport, pace)
    try:
        route = shortest_route(network, start, destination, weight)
    except TravelGraphError as exc:
        raise TravelError(exc.code, **exc.detail) from exc
    if route is None:
        _raise_if_only_the_ground_is_wrong(network, start, destination, transport, pace)
        return None
    return _plan(route, transport=transport, pace=pace)


def _validate_mode(transport: str, pace: str) -> None:
    """Fail fast on a bad transport or pace, before any graph walking.

    Costing a road mile with ``surface="road"`` exercises exactly the two
    lookups that can be wrong and touches nothing that depends on the map.
    """

    speed_mph(transport, "road", pace)


def _raise_if_only_the_ground_is_wrong(
    network: TravelNetwork, start: str, destination: str,
    transport: str, pace: str,
) -> None:
    """Tell "there is no road" apart from "you cannot walk this road".

    Both end with no route, and saying "unreachable" for a river crossing the
    party could have taken by boat is the kind of message that makes a GM
    invent a ford.  Only raised when the topology *does* connect the two ends.
    """

    topology = shortest_route(network, start, destination, lambda edge: edge.miles)
    if topology is None:
        return
    for edge in topology.edges:
        speed_mph(transport, edge.surface, pace)


def _plan(route: Route, *, transport: str, pace: str) -> JourneyPlan:
    """Cost the walk and insert the camps it needs along the way.

    Camps are inserted *while walking*, not only between nodes: a single edge can
    be twenty hours long, and a march that long needs the same rest as two short
    ones.  The last leg of the journey is never followed by a camp -- arriving
    ends the day.
    """

    edges = tuple(route.edges)
    costs = tuple(edge_minutes(edge, transport=transport, pace=pace) for edge in edges)
    walk_total = sum(costs)
    elapsed = 0.0
    marched = 0.0
    since_camp = 0.0
    node_minutes = [0]
    node_miles = [0.0]
    miles = 0.0
    for index, (edge, cost) in enumerate(zip(edges, costs)):
        remaining = cost
        while remaining > 1e-9:
            step = min(remaining, MARCH_MINUTES_PER_DAY - since_camp)
            elapsed += step
            marched += step
            since_camp += step
            remaining -= step
            last_step = remaining <= 1e-9 and index == len(edges) - 1
            if since_camp >= MARCH_MINUTES_PER_DAY - 1e-9 and not last_step:
                elapsed += CAMP_MINUTES
                since_camp = 0.0
        miles += edge.miles
        node_minutes.append(int(round(elapsed)))
        node_miles.append(round(miles, 3))
    return JourneyPlan(
        nodes=route.nodes,
        miles=round(miles, 3),
        minutes=int(round(elapsed)),
        surfaces=tuple(edge.surface for edge in edges),
        march_minutes=_whole_minutes(walk_total),
        node_minutes=tuple(node_minutes),
        node_miles=tuple(node_miles),
    )


def _whole_minutes(value: float) -> int:
    """Round up, after trimming float noise.

    3 miles at 2.25 mph is 79.99999999999999 minutes.  Rounding up the raw
    float would bill the party 80 minutes for an 80-minute walk, which is fine,
    but the same noise at 45.0000001 would bill 46.  Six decimals is far below
    any real distinction and far above double-precision drift.
    """

    return int(math.ceil(round(value, 6)))


__all__ = [
    "CAMP_MINUTES",
    "DEFAULT_PACE",
    "MARCH_MINUTES_PER_DAY",
    "SURFACE_FACTOR",
    "TRANSPORT_MPH",
    "TRAVEL_PACE_MPH",
    "UNSUPPORTED_TRANSPORT",
    "JourneyPlan",
    "TravelError",
    "edge_minutes",
    "plan_journey",
    "speed_mph",
    "travel_minutes",
]
