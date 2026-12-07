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

from src.engine.travel_graph import TravelNetwork
from src.rulesets.dnd2024.exploration.journey import TravelContext, journey_segments
from src.rulesets.dnd2024.exploration.travel import DEFAULT_PACE, TravelError, plan_journey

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
            plan = plan_journey(context.network, origin, ref, transport=transport, pace=pace)
        except TravelError:
            # 未知 transport / pace / surface 是内容或调用方的错，不是"没有路"。
            # 吞掉它会让一张写坏的地图显示成"哪儿都去不了"，作者无从发现。
            raise
        if plan is None:
            unreachable.append(ref)
            continue
        destinations.append({
            "ref": ref,
            "miles": float(plan.miles),
            "minutes": int(plan.minutes),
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
    )


def _unavailable(code: str) -> dict[str, Any]:
    return {
        "ok": False,
        "code": code,
        "transports": list(TRANSPORTS),
        "paces": list(PACES),
        "destinations": [],
        "unreachable": [],
    }


__all__ = ["PACES", "TRANSPORTS", "travel_options"]
