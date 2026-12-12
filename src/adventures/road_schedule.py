"""Which Adventure scenes wait on which piece of road (S10 §4.5).

The ruleset already knows how to arbitrate a source: a travel-day segment with
a scheduled preset consumes no random roll, and the preset opens the same open
scene a d100 row would.  What it cannot know is *where an author put a scene* --
that is a content question, and it is answered here.

The anchor is the one the bundle already carries::

    node.scene_ref -> scene:<id> -> scene.map_marker_id -> a travel-network node

A scene declares ``map_marker_id`` next to its ``map_location_ref``, and the
marker names the road node the scene waits at.  The resolver therefore emits
``at_ref`` and lets :func:`journey.roll_leg` decide whether that node is on the
route being walked; a scene on another road is simply not this leg's business,
which is exactly how the leg-level arbitration is worded.

Two rules keep this honest:

* **only active nodes count.**  A node that progress has not opened is not a
  promise the module made at segment start, so it must not silence the random
  table.  Hooking an adventure, or merely having one running, is not a preset
  (acceptance 10).
* **nothing is invented.**  A node with no ``scene_ref``, no marker, or a marker
  that is not a routable node yields no preset rather than a guessed one.  The
  cast of a preset stays in its authored prose, and the combat roster stays the
  author's optional ``encounter_ref`` -- neither is rebuilt from a name.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from src.adventures.graph_v2 import ADVENTURE_GRAPH_FORMAT_V2, validate_graph_v2
from src.adventures.resolver import AdventureResolution, binding_matches
from src.engine.modules import adventure_runtime_state


def _scene_id(node: Mapping[str, Any]) -> str:
    """The entity id behind ``scene_ref``, or ``""``.

    The ref is ``kind:id``; anything not naming a scene is not this module's
    business, and a malformed ref is treated the same as a missing one.
    """

    kind, _, entity_id = str(node.get("scene_ref") or "").partition(":")
    if kind != "scene" or not entity_id:
        return ""
    return entity_id


def _premise(node: Mapping[str, Any]) -> str:
    """The authored opening: the scene brief first, the name as the floor.

    An adventure node's description *is* the opening the GM narrates from; the
    name alone is the least it can say without inventing atmosphere.
    """

    return str(node.get("description") or "").strip() or str(node.get("name") or "").strip()


def scheduled_scenes(
    resolution: AdventureResolution, progress: Any,
) -> tuple[dict[str, Any], ...]:
    """One journey preset per active node that names a road marker.

    Returns ``()`` for anything that is not an Adventure v2 package: a v1
    adventure keeps its campaign path and gains nothing from this seam.

    The payload is the shape ``journey._scheduled_scene`` reads -- occurrence
    identity, source label and an inner ``scene`` block -- plus the ``at_ref``
    the segment matcher needs.  ``minutes`` stays ``0``: a scene's cost is
    settled when the party walks on, not when it opens.
    """

    bundle = getattr(resolution, "bundle", None)
    manifest = getattr(bundle, "manifest", None)
    if str(getattr(manifest, "format", "")) != ADVENTURE_GRAPH_FORMAT_V2:
        return ()
    if not isinstance(progress, Mapping):
        return ()
    active = progress.get("active_nodes")
    if not isinstance(active, list) or not active:
        return ()
    adventure = getattr(bundle, "adventure", None)
    lookup = getattr(bundle, "get", None)
    if not isinstance(adventure, dict) or not callable(lookup):
        return ()
    try:
        graph = validate_graph_v2(adventure)
    except ValueError:
        # A graph this build cannot read is not a scheduling source.  The
        # bundle loader already refused it; travel must not fail with it.
        return ()
    nodes = {
        str(node.get("id") or ""): node
        for node in graph.get("nodes", [])
        if isinstance(node, Mapping)
    }
    adventure_id = str(getattr(manifest, "adventure_id", "") or "")
    presets: list[dict[str, Any]] = []
    for node_id in active:
        node = nodes.get(str(node_id))
        if not isinstance(node, Mapping):
            continue
        scene_id = _scene_id(node)
        if not scene_id:
            continue
        scene = lookup("scene", scene_id)
        if not isinstance(scene, Mapping):
            continue
        marker = str(scene.get("map_marker_id") or "").strip()
        if not marker:
            continue
        identity = str(node_id)
        presets.append({
            "occurrence_id": f"adventure:{adventure_id}:{identity}",
            "source": f"adventure:{identity}",
            "at_ref": marker,
            "scene": {
                "id": identity,
                "premise": _premise(node),
                "present": [],
                "minutes": 0,
                "ops": [],
            },
        })
    return tuple(presets)


def road_scenes_for_save(
    instance: Any, resolve_binding: Callable[[Any], Any],
) -> tuple[dict[str, Any], ...]:
    """The presets this save promises, or ``()`` when it promises nothing.

    Mirrors :class:`AdventureSceneContext`: resolve the save's own package, then
    refuse anything whose binding no longer matches.  Every failure answers
    ``()`` on purpose -- a broken adventure must cost the party its preset, not
    its walk.
    """

    binding = getattr(instance, "adventure_binding", None)
    if not isinstance(binding, Mapping) or not binding.get("adventure_id"):
        return ()
    try:
        resolution = resolve_binding(instance)
        if resolution is None:
            return ()
        if not binding_matches(binding, resolution.binding(instance.world_id)):
            return ()
        progress = adventure_runtime_state.progress_snapshot(instance)
    except (ValueError, OSError):
        return ()
    return scheduled_scenes(resolution, progress)


__all__ = ["road_scenes_for_save", "scheduled_scenes"]
