"""Wall-shaped zones as wall-channel geometry for D&D 2024 grid combat.

A wall spell leaves a line on the board, and that line can mean different
things on each of the three channels the board already owns: a wall of fire
stops sight and light but not a walk, a wall of force stops a walk and neither
of the other two.  The project names those three facts ``blocks_movement`` /
``blocks_sight`` / ``blocks_light``, the same spelling ``spatial_walls`` reads
from the board's own walls.

Pure leaf module (zero imports from the combat package): derived readers such
as ``light`` and ``spatial`` call it without pulling in the area settlement
engine, and ``spatial_walls`` accepts the segment mappings through its
``extra_walls`` keyword.  The segment is the wall's centre line: thickness and
the chosen ``wall_side`` only affect which cells the wall covers for damage
(``spatial._rotated_shape``), never what it blocks.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

#: The three channel facts a wall may declare, in a fixed order.
WALL_CHANNEL_FIELDS: tuple[str, ...] = (
    "blocks_movement", "blocks_sight", "blocks_light",
)

#: What a wall saved before the channel fields existed meant: it did not stop
#: a walk, and it was opaque (Wall of Fire's old behaviour).
LEGACY_WALL_CHANNEL_DEFAULTS: dict[str, bool] = {
    "blocks_movement": False,
    "blocks_sight": True,
    "blocks_light": True,
}


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _cell_size_value(cell_size: Any) -> float | None:
    size = _finite_number(cell_size)
    if size is None or size <= 0:
        return None
    return size


def _channel_flag(zone: Mapping[str, Any], field: str) -> bool:
    value = zone.get(field)
    if isinstance(value, bool):
        return value
    return LEGACY_WALL_CHANNEL_DEFAULTS[field]


def zone_wall_segment(
    zone_id: str, zone: Mapping[str, Any], *, cell_size: Any,
) -> dict[str, Any] | None:
    """The centre-line segment one wall-shaped zone contributes, or ``None``.

    ``None`` when the zone is not a wall, cannot say where it runs (no
    ``origin_point``, no ``direction_deg``, no positive ``length_ft``) or when
    ``cell_size`` is not a usable positive number.  Derived readers stay pure:
    a half-built or legacy zone answers "no segment" rather than raising.
    """

    if not isinstance(zone, Mapping) or str(zone.get("shape") or "") != "wall":
        return None
    size = _cell_size_value(cell_size)
    if size is None:
        return None
    origin = zone.get("origin_point")
    if not isinstance(origin, Mapping):
        return None
    ox = _finite_number(origin.get("x"))
    oy = _finite_number(origin.get("y"))
    angle = _finite_number(zone.get("direction_deg"))
    length = _finite_number(zone.get("length_ft"))
    if ox is None or oy is None or angle is None or length is None or length <= 0:
        return None
    radians = math.radians(angle)
    half = (length / 2.0) / size
    ux, uy = math.cos(radians), math.sin(radians)
    segment: dict[str, Any] = {
        "id": f"zone:{zone_id}",
        "x0": ox - half * ux,
        "y0": oy - half * uy,
        "x1": ox + half * ux,
        "y1": oy + half * uy,
    }
    for field in WALL_CHANNEL_FIELDS:
        segment[field] = _channel_flag(zone, field)
    return segment


def zone_wall_segments(
    zones: Any, *, cell_size: Any, exclude_id: str = "",
) -> tuple[dict[str, Any], ...]:
    """Every wall-shaped zone's segment, in zone id order."""

    if not isinstance(zones, Mapping) or _cell_size_value(cell_size) is None:
        return ()
    segments: list[dict[str, Any]] = []
    for zone_id, zone in sorted(zones.items(), key=lambda pair: str(pair[0])):
        if exclude_id and str(zone_id) == str(exclude_id):
            continue
        segment = zone_wall_segment(str(zone_id), zone, cell_size=cell_size)
        if segment is not None:
            segments.append(segment)
    return tuple(segments)


def combat_zone_walls(
    combat: Any, *, exclude_id: str = "",
) -> tuple[dict[str, Any], ...]:
    """The wall segments the zones of ``combat`` contribute.

    ``exclude_id`` leaves one zone out: a zone being settled must not block its
    own effect with its own wall.
    """

    if not isinstance(combat, Mapping):
        return ()
    board = combat.get("board")
    if not isinstance(board, Mapping):
        return ()
    cell_size = board.get("cell_size")
    if _cell_size_value(cell_size) is None:
        return ()
    return zone_wall_segments(
        combat.get("zones"), cell_size=cell_size, exclude_id=exclude_id,
    )


def zone_channel_fields(effect: Any) -> dict[str, bool]:
    """The declared wall-channel fields of an effect, for the ``zone.created`` event.

    Only walls carry them, and only the keys the declaration actually wrote:
    an ordinary area spell's event shape stays unchanged.
    """

    if not isinstance(effect, Mapping) or str(effect.get("shape") or "") != "wall":
        return {}
    return {
        field: effect[field]
        for field in WALL_CHANNEL_FIELDS
        if isinstance(effect.get(field), bool)
    }
