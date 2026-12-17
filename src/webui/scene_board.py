"""Scene document facts the rules board freezes at ``combat.start``.

The board is a rules snapshot: replaying a save has no scene to read, so
anything the rules later judge from light must be projected here once.  Lamps
arrived with S0-GEO9; S0-GEO12 adds the scene's baseline light (``ambient``),
folded from the editor's continuous ``environment.darkness`` into the three
tiers the rules name.

Keeping this beside the application service rather than inside the ruleset
preserves the dependency direction: the ruleset owns board semantics and never
imports a scene document.
"""

from __future__ import annotations

from typing import Any


def scene_lights(document: dict[str, Any], cell_px: int) -> list[dict[str, Any]]:
    """The lights a board carries, in cells and feet.

    Two lights are dropped rather than projected, both because the board is a
    rules snapshot and not a picture of the editor:

    * ``hidden`` -- the GM has staged the light and not revealed it.  The board
      is frozen at ``combat.start``, so revealing it later could not reach this
      fight anyway; letting it light cells now would reveal it early.
    * zero radius on both rings -- a light that lights nothing is not a fact.

    Radii stay in feet, exactly as the scene holds them.  Positions become
    cells and keep their fraction: a lamp on a cell boundary is on that
    boundary, and rounding it would move every distance measured from it.
    """

    lights: list[dict[str, Any]] = []
    for key, light in (document["placeables"].get("lights") or {}).items():
        if light.get("hidden"):
            continue
        radius = light.get("radius") or {}
        bright = float(radius.get("bright") or 0.0)
        dim = float(radius.get("dim") or 0.0)
        if bright <= 0.0 and dim <= 0.0:
            continue
        anchor = light["position"]
        raw_angle = light.get("angle")
        lights.append({
            "id": str(light.get("canonical_id") or key),
            "x": float(anchor["x"]) / cell_px,
            "y": float(anchor["y"]) / cell_px,
            "bright_radius": bright,
            "dim_radius": dim,
            # Kept as a fact even though nothing reads it yet: a bullseye
            # lantern is not a circle, and dropping the angle here would make
            # that unanswerable where it matters (S0-GEO10).  Only a missing
            # angle means a full circle -- an explicit 0 is a direction too.
            "angle": 360.0 if raw_angle is None else float(raw_angle),
            "provides_vision": bool(light.get("provides_vision")),
            "blocked_by_walls": bool(light.get("blocked_by_walls")),
        })
    return lights


def scene_ambient(document: dict[str, Any]) -> str:
    """The scene's baseline light tier, folded into ``bright``/``dim``/``dark``.

    ``global_illumination`` is the editor's "ignore darkness" switch and is
    what the canvas checks before painting the shroud, so it answers bright.
    Otherwise the continuous ``environment.darkness`` folds at its endpoints:
    zero is full daylight (bright), one is full darkness (dark), and anything
    between is the twilight the rules call dim light.  The wilderness trail
    only ever writes 0 or 1, so the middle tier exists for the editor slider
    and imported scenes, not as a guess about the trail.
    """

    environment = document.get("environment") or {}
    if environment.get("global_illumination"):
        return "bright"
    darkness = float(environment.get("darkness") or 0.0)
    if darkness <= 0.0:
        return "bright"
    if darkness >= 1.0:
        return "dark"
    return "dim"
