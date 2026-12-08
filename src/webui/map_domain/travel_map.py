"""Turn a map definition into the two things a journey needs.

``map_definition`` is authored content: nodes with drawing coordinates, edges
with miles and a surface.  A journey needs something narrower -- a topology it
can route on, and the arrival character of each node.  This module is the only
place that translation happens, so "what counts as a road" has one answer.

Two deliberate refusals:

* **A bad map is not an exception here.**  Content validation already refuses
  such a map before it is written to disk; raising again at read time would
  turn one broken definition into a 500 for the whole map panel.  A map that
  cannot be parsed becomes an empty network, which the caller renders as "this
  map does not take part in journeying yet".
* **Coordinates are not distances.**  ``x`` / ``y`` exist for drawing and are
  never read here.  Using them would answer "the mountain pass is shorter",
  which is exactly the mistake the edge table exists to prevent.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.engine.travel_graph import (
    JOURNEY_MARKERS,
    TravelGraphError,
    TravelNetwork,
    parse_network,
)

EMPTY_NETWORK = TravelNetwork(nodes=(), edges=())


def node_refs(definition: Mapping[str, Any] | None) -> tuple[str, ...]:
    """The node refs of a definition, in author order, duplicates dropped."""

    if not isinstance(definition, Mapping):
        return ()
    raw = definition.get("nodes")
    if not isinstance(raw, list):
        return ()
    refs: list[str] = []
    for node in raw:
        if not isinstance(node, Mapping):
            continue
        ref = str(node.get("location_ref") or "").strip()
        if ref and ref not in refs:
            refs.append(ref)
    return tuple(refs)


def travel_network(definition: Mapping[str, Any] | None) -> TravelNetwork:
    """Build the routable network, or an empty one when the map cannot be read.

    ``require_connected=False`` on purpose: a map with two islands is a legal
    map.  Disconnected nodes are reported to the player as "no road", which is
    a fact about the world, not a broken definition.
    """

    refs = node_refs(definition)
    if not refs:
        return EMPTY_NETWORK
    raw_edges = definition.get("edges") if isinstance(definition, Mapping) else None
    try:
        return parse_network(refs, raw_edges, require_connected=False)
    except TravelGraphError:
        # 内容校验本该拦下这张图；这里再抛一次只会让一个坏地图把地图面板打成 500。
        return EMPTY_NETWORK


def journey_markers(definition: Mapping[str, Any] | None) -> dict[str, str]:
    """``location_ref -> "story" | "safe"`` for the nodes that declare one."""

    if not isinstance(definition, Mapping):
        return {}
    raw = definition.get("nodes")
    if not isinstance(raw, list):
        return {}
    markers: dict[str, str] = {}
    for node in raw:
        if not isinstance(node, Mapping):
            continue
        ref = str(node.get("location_ref") or "").strip()
        marker = str(node.get("journey_marker") or "").strip().casefold()
        if ref and marker in JOURNEY_MARKERS:
            markers[ref] = marker
    return markers


def journey_declaration(definition: Mapping[str, Any] | None) -> dict[str, Any]:
    """The map's ``journey`` block, projected verbatim.

    ``environment`` and ``event_table_ref`` are claims about content, and this
    layer does not resolve either: the environment is a canonical key the
    ruleset compares, and the ref is handed to the ruleset's content chain as
    written (string or object).  Copying without interpreting is what keeps
    "which table" answered in exactly one place.
    """

    if not isinstance(definition, Mapping):
        return {}
    raw = definition.get("journey")
    if not isinstance(raw, Mapping):
        return {}
    declaration: dict[str, Any] = {}
    environment = str(raw.get("environment") or "").strip()
    if environment:
        declaration["environment"] = environment
    if raw.get("event_table_ref"):
        declaration["event_table_ref"] = raw["event_table_ref"]
    return declaration


def travel_parts(definition: Mapping[str, Any] | None) -> dict[str, Any]:
    """The pair a :class:`TravelContext` is built from.

    Plain data rather than the dataclass itself: this module sits in the
    generic web layer, which must not import a concrete ruleset.  The service
    that owns the transaction hands these to the ruleset, which builds its own
    context from them.
    """

    return {
        "network": travel_network(definition),
        "markers": journey_markers(definition),
        **journey_declaration(definition),
    }


__all__ = [
    "EMPTY_NETWORK",
    "JOURNEY_MARKERS",
    "journey_declaration",
    "journey_markers",
    "node_refs",
    "travel_network",
    "travel_parts",
]
