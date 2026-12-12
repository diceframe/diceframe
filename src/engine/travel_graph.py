"""Map edges as a weighted graph: parse them, walk them, prove them sane.

`map_definition` has always had nodes and never had edges, so nothing in the
engine could answer "how far is it from the pier to the beacon".  The answer
used to be produced by whoever was narrating, which meant the same road took
half a day on Tuesday and three days on Thursday.

This module is the structural half of the fix and knows nothing about D&D:

* ``miles`` is the authoritative length.  Node ``x``/``y`` are drawing data and
  are deliberately never read here -- a map drawn with the mountain pass
  shorter than the road around it must still route through the road.
* ``surface`` is the *quality* of the way, not part of its length.  Turning
  "the mountain road is slow" into a longer ``miles`` would corrupt the travel
  clock, the encounter cadence and the map scale at the same time.
* A network is an undirected simple graph.  ``{A,B}`` and ``{B,A}`` are one
  edge; writing both is a data error, not a second road.

Everything that decides *how many minutes a mile takes* lives in the ruleset
layer, which passes a weight callable in.  Keeping the numbers out of here is
what lets another ruleset reuse the topology without inheriting D&D's pace
table.

Three checks run at parse time, because a bad edge is invisible at play time:

1. structure -- endpoints exist, no self-loops, no duplicates, finite lengths;
2. connectivity -- one component, so no location is quietly unreachable;
3. triangle inequality -- an edge shorter than a detour would never be chosen,
   so the author would be maintaining a road nobody can ever take.

The triangle check is the one that needs justification: it is *not* about
geometric purity.  It is about the fact that a dominated edge is dead data
with no feedback loop.  Equality is allowed -- two equally long ways to the
same place are a legitimate choice for the traveller.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

#: The four ways a road can be.  Anything else is a typo, not a new terrain.
SURFACES = frozenset({"road", "trail", "water", "trackless"})
#: How a node may announce itself to a journey.  ``story`` is where the plot
#: waits, ``safe`` is where nothing should jump the party; both stop the last
#: segment of an arrival from rolling.  It lives here because it is a statement
#: about the topology's nodes, and both the content validator and the map
#: projection need the same two words.
JOURNEY_MARKERS = frozenset({"story", "safe"})
#: A single leg longer than this is a missing waypoint, not a road.  A day of
#: walking is 24 miles; 500 miles is past any plausible single leg, and a longer
#: one hides the intermediate places encounters are supposed to happen at.
MAX_EDGE_MILES = 500.0
#: Structural ceiling.  A planar map of 500 nodes has at most 3V-6 = 1494
#: edges; anything denser is a matrix written by hand, and the triangle check
#: (one shortest-path search per node) stops being cheap.
MAX_EDGES = 1500
#: Longest endpoint the world-state key grammar can hold a pair of.  A walked
#: road is remembered as one ``edge:<a>:<b>`` fact, and fact keys are capped at
#: 120 characters by ``[A-Za-z0-9_.:-]``; 5 + 56 + 1 + 56 stays under it.
MAX_EDGE_ENDPOINT_CHARS = 56
#: Floating point slop for the triangle comparison.  Equal-length detours pass.
_EPSILON = 1e-9


class TravelGraphError(ValueError):
    """A map's edge table cannot be trusted.

    ``code`` is a stable machine token; ``detail`` carries the ids needed to
    point at the offending edge.  Callers localise -- this module never
    composes a sentence, because it is also used by content validation, whose
    messages are translated.
    """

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
class TravelEdge:
    """One leg between two places, in miles, over one kind of ground."""

    from_ref: str
    to_ref: str
    miles: float
    surface: str

    def other(self, node: str) -> str:
        return self.to_ref if node == self.from_ref else self.from_ref

    def touches(self, node: str) -> bool:
        return node in (self.from_ref, self.to_ref)


@dataclass(frozen=True)
class TravelNetwork:
    """A parsed, validated edge table."""

    nodes: tuple[str, ...]
    edges: tuple[TravelEdge, ...]

    def neighbours(self, node: str) -> tuple[TravelEdge, ...]:
        return tuple(edge for edge in self.edges if edge.touches(node))

    def edge_between(self, left: str, right: str) -> TravelEdge | None:
        for edge in self.edges:
            if {edge.from_ref, edge.to_ref} == {left, right}:
                return edge
        return None


@dataclass(frozen=True)
class Route:
    """A walk from one node to another, in the order it is walked."""

    nodes: tuple[str, ...]
    edges: tuple[TravelEdge, ...]
    total: float


def parse_network(
    node_refs: Sequence[str], raw_edges: Any, *,
    require_connected: bool = True,
    require_triangle: bool = True,
) -> TravelNetwork:
    """Build a network from a map definition's node refs and ``edges`` value.

    ``raw_edges`` is whatever the JSON had: ``None``/absent means "this map has
    no topology", which is not an error -- it means the map does not take part
    in journeying yet.  An empty list is the same statement written explicitly.

    Raises :class:`TravelGraphError` with a stable code; the caller decides
    whether a bad map is a hard failure (content validation) or a soft one.
    """

    nodes = tuple(node_refs)
    if len(set(nodes)) != len(nodes):
        raise TravelGraphError("node_duplicate")
    if raw_edges is None:
        return TravelNetwork(nodes=nodes, edges=())
    if not isinstance(raw_edges, Sequence) or isinstance(raw_edges, (str, bytes)):
        raise TravelGraphError("edges_not_array")
    if len(raw_edges) > MAX_EDGES:
        raise TravelGraphError("edges_too_many", count=len(raw_edges), limit=MAX_EDGES)
    if not raw_edges:
        return TravelNetwork(nodes=nodes, edges=())

    known = set(nodes)
    seen: set[frozenset[str]] = set()
    edges: list[TravelEdge] = []
    for index, raw in enumerate(raw_edges):
        edge = _parse_edge(index, raw, known)
        pair = frozenset({edge.from_ref, edge.to_ref})
        if pair in seen:
            raise TravelGraphError(
                "edge_duplicate", index=index,
                from_ref=edge.from_ref, to_ref=edge.to_ref,
            )
        seen.add(pair)
        edges.append(edge)

    network = TravelNetwork(nodes=nodes, edges=tuple(edges))
    if require_connected:
        _assert_connected(network)
    if require_triangle:
        _assert_triangle(network)
    return network


def shortest_route(
    network: TravelNetwork, start: str, end: str,
    weight: Callable[[TravelEdge], float],
) -> Route | None:
    """Dijkstra over ``weight``; ``None`` when there is no way through.

    Ties break on the order the edges were declared, so the same map and the
    same endpoints always produce the same route -- a travelling player must
    not see the itinerary change between two identical requests.

    ``weight`` is a callable rather than a field because minutes-per-mile is
    ruleset knowledge.  The engine layer only knows that a walk has a cost.
    """

    _assert_known(network, start)
    _assert_known(network, end)
    if start == end:
        return Route(nodes=(start,), edges=(), total=0.0)
    best, previous = _search(network, start, weight, target=end)
    if end not in best:
        return None
    return _rebuild(network, start, end, previous, best[end])


def triangle_violations(network: TravelNetwork) -> list[tuple[TravelEdge, float]]:
    """Edges that are longer than going around them.

    Returns ``[(edge, detour_miles), ...]``.  An edge that ties its detour is
    not reported: a tie is a real choice, a loss is dead data.

    One search per node, not one per edge.  For an undirected graph
    ``dist[u][v] < miles(u,v)`` holds exactly when a strictly shorter way round
    exists -- and that way cannot use the edge itself, since using it would
    already cost ``miles``.  So the edge does not need to be removed, which is
    also why a bridge is never reported: removing it would disconnect the ends.
    """

    violations: list[tuple[TravelEdge, float]] = []
    seen: set[int] = set()
    for source in network.nodes:
        best, _ = _search(network, source, lambda edge: edge.miles)
        for order, edge in enumerate(network.edges):
            if order in seen or source != edge.from_ref:
                continue
            seen.add(order)
            detour = best.get(edge.to_ref)
            if detour is not None and detour < edge.miles - _EPSILON:
                violations.append((edge, detour))
    return violations


def _assert_known(network: TravelNetwork, node: str) -> None:
    if node not in set(network.nodes):
        raise TravelGraphError("unknown_location", location=node)


def _search(
    network: TravelNetwork, start: str,
    weight: Callable[[TravelEdge], float],
    target: str | None = None,
) -> tuple[dict[str, float], dict[str, TravelEdge]]:
    """Dijkstra from ``start``; stops early once ``target`` is settled.

    Returns the distance table and the edge each node was reached by, so the
    same search serves both "what is the fastest route" and "is this edge
    dominated by a detour".
    """

    adjacency: dict[str, list[tuple[float, int, TravelEdge]]] = {}
    for order, edge in enumerate(network.edges):
        cost = float(weight(edge))
        if cost < 0:
            raise TravelGraphError("negative_weight", from_ref=edge.from_ref, to_ref=edge.to_ref)
        adjacency.setdefault(edge.from_ref, []).append((cost, order, edge))
        adjacency.setdefault(edge.to_ref, []).append((cost, order, edge))

    best: dict[str, float] = {start: 0.0}
    previous: dict[str, TravelEdge] = {}
    # 序号只为让同代价的候选有确定的出队顺序：堆比较到第二项就停，
    # 不会去比字符串。用 len(previous) 当序号会让同一次循环里的两次
    # 入堆拿到同一个数，tie-break 就退回成字符串比较。
    sequence = 0
    queue: list[tuple[float, int, str]] = [(0.0, sequence, start)]
    settled: set[str] = set()
    while queue:
        cost, _, node = heapq.heappop(queue)
        if node in settled:
            continue
        settled.add(node)
        if target is not None and node == target:
            break
        for step_cost, _, edge in adjacency.get(node, ()):
            nxt = edge.other(node)
            if nxt in settled:
                continue
            candidate = cost + step_cost
            if candidate < best.get(nxt, math.inf) - _EPSILON:
                best[nxt] = candidate
                previous[nxt] = edge
                sequence += 1
                heapq.heappush(queue, (candidate, sequence, nxt))
    return best, previous


def connected_components(network: TravelNetwork) -> list[tuple[str, ...]]:
    """Node groups that can reach each other; one group means connected."""

    remaining = set(network.nodes)
    components: list[tuple[str, ...]] = []
    while remaining:
        seed = min(remaining)
        stack = [seed]
        group: list[str] = []
        remaining.discard(seed)
        while stack:
            node = stack.pop()
            group.append(node)
            for edge in network.neighbours(node):
                nxt = edge.other(node)
                if nxt in remaining:
                    remaining.discard(nxt)
                    stack.append(nxt)
        components.append(tuple(sorted(group)))
    return components


def _parse_edge(index: int, raw: Any, known: set[str]) -> TravelEdge:
    # Unknown keys are not an error.  An edge may also carry presentation
    # fields (``group`` and whatever the map renderer grows next), and this
    # module must not hold a list of them: the engine prices distance, it does
    # not know how a road is drawn.
    if not isinstance(raw, Mapping):
        raise TravelGraphError("edge_not_object", index=index)
    from_ref = str(raw.get("from_ref") or "").strip()
    to_ref = str(raw.get("to_ref") or "").strip()
    if not from_ref or not to_ref:
        raise TravelGraphError("edge_endpoint_missing", index=index)
    if from_ref == to_ref:
        raise TravelGraphError("edge_self_loop", index=index, location=from_ref)
    if from_ref not in known:
        raise TravelGraphError("edge_endpoint_unknown", index=index, location=from_ref)
    if to_ref not in known:
        raise TravelGraphError("edge_endpoint_unknown", index=index, location=to_ref)
    for endpoint in (from_ref, to_ref):
        # A walked road becomes one world fact keyed by both ends; an endpoint
        # long enough to blow that key's length budget is a schema mistake the
        # author has to see now, not a 500 on the first journey.
        if len(endpoint) > MAX_EDGE_ENDPOINT_CHARS:
            raise TravelGraphError(
                "edge_endpoint_too_long", index=index, location=endpoint,
                limit=MAX_EDGE_ENDPOINT_CHARS,
            )
    miles = _miles(raw.get("miles"), index)
    surface = str(raw.get("surface") or "").strip()
    if surface not in SURFACES:
        raise TravelGraphError("edge_surface_invalid", index=index, surface=surface)
    return TravelEdge(from_ref=from_ref, to_ref=to_ref, miles=miles, surface=surface)


def _miles(value: Any, index: int) -> float:
    # ``True`` is an ``int`` in Python; a boolean length is a schema mistake,
    # not one mile.
    if isinstance(value, bool) or value is None:
        raise TravelGraphError("edge_miles_invalid", index=index)
    try:
        miles = float(value)
    except (TypeError, ValueError) as exc:
        raise TravelGraphError("edge_miles_invalid", index=index) from exc
    if not math.isfinite(miles) or miles <= 0:
        raise TravelGraphError("edge_miles_invalid", index=index)
    if miles > MAX_EDGE_MILES:
        raise TravelGraphError(
            "edge_miles_out_of_range", index=index, miles=miles, limit=MAX_EDGE_MILES,
        )
    return miles


def _assert_connected(network: TravelNetwork) -> None:
    components = connected_components(network)
    if len(components) <= 1:
        return
    # 报最小的那块，而不是第一块：作者看到「这三个点自成一块」比看到
    # 「另外四十七个点在一块」更快定位。
    smallest = min(components, key=len)
    raise TravelGraphError(
        "graph_disconnected", locations=",".join(smallest), count=len(components),
    )


def _assert_triangle(network: TravelNetwork) -> None:
    violations = triangle_violations(network)
    if not violations:
        return
    edge, detour = violations[0]
    raise TravelGraphError(
        "edge_triangle_violated",
        from_ref=edge.from_ref, to_ref=edge.to_ref,
        miles=edge.miles, detour=round(detour, 3),
    )


def _rebuild(
    network: TravelNetwork, start: str, end: str,
    previous: Mapping[str, TravelEdge], total: float,
) -> Route:
    nodes: list[str] = [end]
    edges: list[TravelEdge] = []
    cursor = end
    while cursor != start:
        edge = previous[cursor]
        edges.append(edge)
        cursor = edge.other(cursor)
        nodes.append(cursor)
    nodes.reverse()
    edges.reverse()
    return Route(nodes=tuple(nodes), edges=tuple(edges), total=total)


__all__ = [
    "MAX_EDGE_ENDPOINT_CHARS",
    "MAX_EDGE_MILES",
    "MAX_EDGES",
    "SURFACES",
    "Route",
    "TravelEdge",
    "TravelGraphError",
    "TravelNetwork",
    "connected_components",
    "parse_network",
    "shortest_route",
    "triangle_violations",
]
