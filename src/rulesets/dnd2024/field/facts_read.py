"""Read-only helpers over scene facts: check suggestions and light merging.

Both functions are pure: they never write state, never call a check and never
reuse combat geometry (obscurement / line of sight).  They exist so the GM
panel and Agent GM prompt can *suggest* a source label while the GM still
decides whether to apply it.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

#: Table-driven suggestion per ambient tier.  A bright public light source
#: cancels the ambient suggestion; darkvision cancels it for that observer.
_LIGHT_SUGGESTIONS: dict[str, dict[str, str]] = {
    "dark": {"label": "darkness (no light source)", "mode": "disadvantage"},
    "dim": {"label": "dim light", "mode": "disadvantage"},
}
DARKVISION_CODE = "darkvision"


def _public_row(facts: Mapping[str, Any], kind: str) -> Mapping[str, Any] | None:
    row = facts.get(kind)
    if not isinstance(row, Mapping):
        return None
    if str(row.get("visibility") or "") == "gm":
        return None
    return row


def _has_public_bright_source(facts: Mapping[str, Any]) -> bool:
    lights = facts.get("light_sources")
    if not isinstance(lights, Mapping):
        return False
    return any(
        isinstance(row, Mapping)
        and str(row.get("visibility") or "") != "gm"
        and str(row.get("level") or "") == "bright"
        for row in lights.values()
    )


def _observers_with_darkvision(
    facts: Mapping[str, Any], observers: list[str],
) -> set[str]:
    senses = facts.get("special_senses")
    if not isinstance(senses, Mapping):
        return set()
    wanted = set(observers)
    found: set[str] = set()
    for row in senses.values():
        if not isinstance(row, Mapping):
            continue
        if str(row.get("visibility") or "") == "gm":
            continue
        actor_id = str(row.get("actor_id") or "")
        if actor_id not in wanted:
            continue
        if str(row.get("code") or "").strip().lower() == DARKVISION_CODE:
            found.add(actor_id)
    return found


def check_suggestions(
    scene_facts: Mapping[str, Any] | None, *, observers: list[str],
) -> list[dict[str, str]]:
    """Suggested source labels for perception checks in this scene.

    Only public facts participate: GM-only facts never produce a player-side
    suggestion.  The result is a list of ``{"label", "mode"}`` rows; callers
    pass the label as ``disadvantage_sources`` when the GM accepts it.
    """

    if not isinstance(scene_facts, Mapping):
        return []
    ambient = _public_row(scene_facts, "ambient_light")
    if ambient is None:
        return []
    level = str(ambient.get("level") or "")
    if level not in _LIGHT_SUGGESTIONS:
        return []
    if _has_public_bright_source(scene_facts):
        return []
    list_observers = list(observers)
    if list_observers and all(
        observer in _observers_with_darkvision(scene_facts, list_observers)
        for observer in list_observers
    ):
        return []
    return [dict(_LIGHT_SUGGESTIONS[level])]


def merged_light_sources(
    scene: Mapping[str, Any] | None, board: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Merge scene light sources with ``board.lights``; scene facts win.

    ``scene`` may be a scene object (``{"facts": {...}}``) or a facts mapping.
    The board's lights are normalized board rows keyed by id; a scene source
    with the same id replaces the board row rather than creating a second one.
    """

    merged: dict[str, Any] = {}
    if isinstance(board, Mapping):
        for row in board.get("lights") or []:
            if isinstance(row, Mapping) and isinstance(row.get("id"), str):
                merged[row["id"]] = deepcopy(dict(row))
    if isinstance(scene, Mapping):
        facts = scene.get("facts") if isinstance(scene.get("facts"), Mapping) else scene
        lights = facts.get("light_sources") if isinstance(facts, Mapping) else None
        if isinstance(lights, Mapping):
            for key, row in lights.items():
                if not isinstance(row, Mapping):
                    continue
                light_id = str(row.get("id") or key)
                merged[light_id] = deepcopy(dict(row))
    return merged


__all__ = ["check_suggestions", "merged_light_sources"]
