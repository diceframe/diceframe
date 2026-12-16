"""What a journey would cost, for every place the party could reach.

This is the read-only twin of :func:`exploration.journey.resolve_travel`: the
same costing, the same refusals, no dice and no writes.  It exists because the
UI has to answer "how long to the beacon" *before* anyone commits, and the one
thing worse than no number is a number produced by a second implementation.

The caller hands in a plain mapping, because the generic web layer may not
import this module's dataclasses.  Only the fields a context is built from are
read, and anything else is ignored.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.engine.modules import ruleset_runtime
from src.engine.travel_graph import TravelNetwork
from src.rulesets.dnd2024.exploration.halted import current_halt
from src.rulesets.dnd2024.exploration.journey import (
    MINUTES_PER_DAY,
    TravelContext,
    edge_pairs,
    journey_segments,
)
from src.rulesets.dnd2024.exploration.travel import (
    DEFAULT_PACE,
    JourneyPlan,
    TravelError,
    plan_journey,
)

#: Transport the option list advertises.  ``boat`` is absent on purpose: the
#: travel layer refuses it, and offering a choice that always fails is worse
#: than not offering it.
TRANSPORTS: tuple[str, ...] = ("foot", "horse")
PACES: tuple[str, ...] = ("slow", "normal", "fast")


def travel_options(
    instance: Any,
    travel: Mapping[str, Any] | None,
    *,
    transport: str = "foot",
    pace: str = DEFAULT_PACE,
) -> dict[str, Any]:
    """Every reachable node from the party's position, costed, plus the rest.

    ``unreachable`` is not an error list: a map with two islands is a legal map,
    and "no road" is a fact about the world.  The two lists together always
    account for every other node, so the UI can render the map honestly instead
    of silently dropping places the player can see drawn.
    """

    if current_halt(ruleset_runtime.read_state(instance)) is not None:
        # 停点存在时没有"下一程"可选：唯一的出口是显式续走（travel.resume），
        # 否则面板会报一份注定被拒的报价。
        return _unavailable("journey_halted")
    context = _context(travel)
    if context is None:
        return _unavailable("travel_unavailable")
    origin = str(context.origin or "").strip()
    if not origin:
        # 位置缺失不是"默认从第一个节点出发"：那会让一次没有出发地的旅程
        # 静默成立，而它本该是一次带码的拒绝。
        return _unavailable("no_known_location")

    destinations: list[dict[str, Any]] = []
    unreachable: list[str] = []
    for ref in context.network.nodes:
        if ref == origin:
            continue
        try:
            plan = plan_journey(
                context.network, origin, ref, transport=transport, pace=pace,
                resume=context.resume,
            )
        except TravelError:
            # 未知 transport / pace / surface 是内容或调用方的错，不是"没有路"。
            # 吞掉它会让一张写坏的地图显示成"哪儿都去不了"，作者无从发现。
            raise
        if plan is None:
            unreachable.append(ref)
            continue
        walked = _every_leg_known(plan, context.known_edges)
        destinations.append({
            "ref": ref,
            # An un-walked road gets no number at all.  Handing out exact
            # miles and letting the UI decide not to print them would leak the
            # same answer one field over, and a party that has never been
            # there cannot know it.
            "miles": float(plan.miles) if walked else None,
            "minutes": int(plan.minutes) if walked else None,
            "estimate": None if walked else _estimate(int(plan.minutes)),
            "segments": journey_segments(context.start_minutes, int(plan.minutes)),
            "surfaces": list(plan.surfaces),
            "route": list(plan.nodes),
            "marker": str(context.markers.get(ref) or ""),
        })
    return {
        "ok": True,
        "origin": origin,
        "transport": transport,
        "pace": pace,
        "transports": list(TRANSPORTS),
        "paces": list(PACES),
        "destinations": destinations,
        "unreachable": unreachable,
    }


def _every_leg_known(
    plan: JourneyPlan, known: frozenset[tuple[str, str]],
) -> bool:
    """Whether this whole route has been walked before.

    All of it, not most of it: one un-walked leg decides how long the trip
    takes, so a route that is 90% familiar is exactly as unknown as one the
    party has never seen.
    """

    for head, tail in zip(plan.nodes, plan.nodes[1:]):
        pair = (head, tail) if head < tail else (tail, head)
        if pair not in known:
            return False
    return True


def _estimate(minutes: int) -> dict[str, Any]:
    """A duration coarse enough that it cannot be read as a measurement.

    Hours below a day, days above it: "about 4 hours" and "about 3 days" are
    both things a person could say about a road they have only heard of.
    """

    if minutes < MINUTES_PER_DAY:
        return {"unit": "hour", "value": max(1, round(minutes / 60))}
    return {"unit": "day", "value": max(1, round(minutes / MINUTES_PER_DAY))}


def _context(travel: Mapping[str, Any] | None) -> TravelContext | None:
    if not isinstance(travel, Mapping):
        return None
    network = travel.get("network")
    if not isinstance(network, TravelNetwork):
        return None
    markers = travel.get("markers")
    return TravelContext(
        network=network,
        origin=str(travel.get("origin") or ""),
        start_minutes=int(travel.get("start_minutes") or 0),
        markers=dict(markers) if isinstance(markers, Mapping) else {},
        known_edges=edge_pairs(travel.get("known_edges")),
        resume=travel.get("resume") if isinstance(travel.get("resume"), Mapping) else None,
    )


def _unavailable(code: str) -> dict[str, Any]:
    return {
        "ok": False,
        "code": code,
        "error_code": code,
        "transports": list(TRANSPORTS),
        "paces": list(PACES),
        "destinations": [],
        "unreachable": [],
    }


__all__ = ["PACES", "TRANSPORTS", "travel_options"]
