"""The lights a board carries, and what counts as one.

S0-GEO9.  A board frozen at ``combat.start`` names the lights that stood on the
map at that moment, so the rules can eventually answer "how bright is this
cell" (GEO10 ``lit_cells``, GEO11 ``visible_cells``, GEO12 obscurement) without
reading the Tactical Scene again -- reducing a save has no scene to read.  The
scene stays the authority for what a light *is* (ADR-0016); this module only
fixes the projected shape and refuses what it cannot read.  It never stores a
brightness level: the projection vocabulary is radii, and the
``bright``/``dim``/``dark`` judgement stays at the one exit that owns it,
``obscurement`` (line spec §3.2).

Units: radii are feet, straight from the scene's ``radius.{bright,dim}`` -- no
conversion, so a 20-ft torch stays 20.  ``x``/``y`` are grid cells (the
application service divides pixels by the grid size) and keep their fraction,
so a light sitting on a cell boundary stays on that boundary instead of being
snapped to a cell and shifting every distance by half a step.
"""

from __future__ import annotations

import math
from typing import Any, Final, Mapping, NoReturn

from .spatial_walls import SpatialError

#: The closed field set of one board light.  A key outside it is refused rather
#: than dropped: a typo such as ``bright_radius_ft`` would otherwise become a
#: light that silently lights nothing, and the board is machine-written, so a
#: wrong key can only come from a fixture or a hand-built board -- both want the
#: error.  (Walls keep the opposite habit, silently ignoring extra keys; they
#: predate this rule and their extra keys are prose, not radii.)
LIGHT_FIELDS: Final = frozenset({
    "id", "x", "y", "bright_radius", "dim_radius", "angle",
    "provides_vision", "blocked_by_walls",
})


def normalize_lights(raw: Any) -> list[dict[str, Any]]:
    """Validate one board's ``lights`` array.  Absent means no light at all.

    Every board written before S0-GEO9 has no such key, and replay must not
    invent a light for it; every board written after carries the array.
    """

    if raw is None:
        return []
    if not isinstance(raw, list):
        _fail("board.lights must be an array")
    lights: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for index, light in enumerate(raw):
        if not isinstance(light, Mapping):
            _fail(f"lights[{index}] must be an object")
        unknown = sorted(str(key) for key in light if key not in LIGHT_FIELDS)
        if unknown:
            _fail(f"lights[{index}] has unknown fields: {', '.join(unknown)}")
        # Identity, not decoration: two lights sharing an id would make the
        # board's lamp list ambiguous as soon as GEO10 addresses lights by id.
        light_id = light.get("id")
        if not isinstance(light_id, str) or not light_id.strip():
            _fail(f"lights[{index}].id must be a non-empty string")
        if light_id in seen_ids:
            _fail(f"lights[{index}].id duplicates {light_id!r}")
        seen_ids.add(light_id)
        lights.append({
            "id": light_id,
            "x": _finite(light.get("x"), f"lights[{index}].x"),
            "y": _finite(light.get("y"), f"lights[{index}].y"),
            "bright_radius": _non_negative(
                light.get("bright_radius"), f"lights[{index}].bright_radius",
            ),
            "dim_radius": _non_negative(
                light.get("dim_radius"), f"lights[{index}].dim_radius",
            ),
            # A direction is carried, not interpreted: a bullseye lantern does
            # not light a circle, and pointing that out is GEO10's job.
            "angle": _angle(light.get("angle"), f"lights[{index}].angle"),
            "provides_vision": _flag(
                light.get("provides_vision"), f"lights[{index}].provides_vision",
            ),
            "blocked_by_walls": _flag(
                light.get("blocked_by_walls"), f"lights[{index}].blocked_by_walls",
            ),
        })
    return lights


def _fail(message: str) -> NoReturn:
    raise SpatialError("INVALID_BOARD", message)


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(f"{label} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        _fail(f"{label} must be a finite number")
    return number


def _non_negative(value: Any, label: str) -> float:
    number = _finite(value, label)
    if number < 0:
        _fail(f"{label} must not be negative")
    return number


def _angle(value: Any, label: str) -> float:
    """FVTT's light angle, in degrees.  Absent is a full circle, like the scene."""

    if value is None:
        return 360.0
    number = _finite(value, label)
    if not 0.0 <= number <= 360.0:
        _fail(f"{label} must be within 0..360")
    return number


def _flag(value: Any, label: str) -> bool:
    if value is None:
        return False
    if not isinstance(value, bool):
        _fail(f"{label} must be a boolean")
    return value
