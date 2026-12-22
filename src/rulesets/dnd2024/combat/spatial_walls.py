"""Wall and door channel blocking geometry for D&D 2024 grid combat.

Pure leaf module (zero imports from the combat package) re-exported by
:mod:`spatial`. Owns wall/door channel normalisation, segment intersection,
and door state overlay resolution.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Mapping

#: The three states an FVTT door can be in (``CONST.WALL_DOOR_STATES``). The
#: words are the normalised form; a board may arrive with the integers.
DOOR_STATES = frozenset({"closed", "open", "locked"})
_DOOR_STATE_BY_CODE = {0: "closed", 1: "open", 2: "locked"}
#: What a wall can be asked to block. ``move`` is a creature walking through,
#: ``sight`` is a line of vision or of effect, ``light`` is a lamp's glow.
#: They are independent facts: Wall of Force stops the first and not the
#: second, a curtain the second and not the first, and a wall of stone all
#: three.  ``sound`` is the fourth FVTT channel and nothing reads it yet.
WALL_CHANNELS = frozenset({"move", "sight", "light"})


class SpatialError(ValueError):
    """A grid move or board input was refused; ``code`` is stable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def _board_flag(value: Any, path: str, *, default: bool) -> bool:
    """One board boolean, or the default its contract implies."""

    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise SpatialError("INVALID_BOARD", f"board.{path} must be a boolean")


def _board_door_state(value: Any, path: str) -> str:
    """Normalise a door state to ``closed`` / ``open`` / ``locked``."""

    if value is None:
        return "closed"
    if isinstance(value, str):
        if value in DOOR_STATES:
            return value
        raise SpatialError("INVALID_BOARD", f"board.{path} is not a door state")
    if isinstance(value, bool):
        raise SpatialError("INVALID_BOARD", f"board.{path} must be a door state")
    if isinstance(value, int):
        state = _DOOR_STATE_BY_CODE.get(value)
        if state is not None:
            return state
    raise SpatialError("INVALID_BOARD", f"board.{path} must be a door state")


def _anchor(position: Mapping[str, Any]) -> tuple[float, float]:
    footprint = position.get("footprint") or {}
    return (
        float(position.get("x", 0) or 0) + float(footprint.get("w", 1) or 1) / 2.0,
        float(position.get("y", 0) or 0) + float(footprint.get("h", 1) or 1) / 2.0,
    )


def _orientation(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _on_segment(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> bool:
    return (
        min(ax, bx) <= cx <= max(ax, bx)
        and min(ay, by) <= cy <= max(ay, by)
    )


def _segments_cross(
    ax: float, ay: float, bx: float, by: float,
    cx: float, cy: float, dx: float, dy: float,
) -> bool:
    o1 = _orientation(ax, ay, bx, by, cx, cy)
    o2 = _orientation(ax, ay, bx, by, dx, dy)
    o3 = _orientation(cx, cy, dx, dy, ax, ay)
    o4 = _orientation(cx, cy, dx, dy, bx, by)
    if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0):
        return True
    if o1 == 0 and _on_segment(ax, ay, bx, by, cx, cy):
        return True
    if o2 == 0 and _on_segment(ax, ay, bx, by, dx, dy):
        return True
    if o3 == 0 and _on_segment(cx, cy, dx, dy, ax, ay):
        return True
    if o4 == 0 and _on_segment(cx, cy, dx, dy, bx, by):
        return True
    return False


def wall_blocks(
    board: Mapping[str, Any], start: Mapping[str, Any], end: Mapping[str, Any],
    *, channel: str, doors: Mapping[str, Any] | None = None,
    extra_walls: Iterable[Mapping[str, Any]] = (),
) -> bool:
    """Whether the segment between two anchors is blocked, on one channel."""

    return first_blocking_wall(
        board, start, end, channel=channel, doors=doors,
        extra_walls=extra_walls,
    ) is not None


def first_blocking_wall(
    board: Mapping[str, Any], start: Mapping[str, Any], end: Mapping[str, Any],
    *, channel: str, doors: Mapping[str, Any] | None = None,
    extra_walls: Iterable[Mapping[str, Any]] = (),
) -> Mapping[str, Any] | None:
    """The wall on this segment that blocks the channel, or ``None``.

    ``extra_walls`` are wall-shaped zone segments (``zone_walls``) in the same
    mapping shape the board uses.  They sit after the board's own walls and
    carry no door state.
    """

    ax, ay = _anchor(start)
    bx, by = _anchor(end)
    overrides = _normalised_doors(doors)
    walls = [*(board.get("walls") or ()), *(extra_walls or ())]
    for wall in walls:
        if not _blocks_on_channel(wall, channel, overrides):
            continue
        if _segments_cross(
            ax, ay, bx, by,
            float(wall["x0"]), float(wall["y0"]), float(wall["x1"]), float(wall["y1"]),
        ):
            return wall
    return None


def door_overrides(combat: Mapping[str, Any]) -> dict[str, str]:
    """The door states changed during this combat, keyed by wall id."""

    return _normalised_doors(combat.get("doors"))


def _normalised_doors(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    return {
        str(wall_id): str(state)
        for wall_id, state in raw.items()
        if isinstance(state, str) and state in DOOR_STATES
    }


def _effective_door_state(
    wall: Mapping[str, Any], doors: Mapping[str, str],
) -> str:
    """The state in force: the combat overlay wins over the frozen board."""

    wall_id = str(wall.get("id") or "")
    if wall_id:
        state = doors.get(wall_id)
        if state is not None:
            return state
    return str(wall.get("door_state") or "closed")


def _blocks_on_channel(
    wall: Mapping[str, Any], channel: str, doors: Mapping[str, str],
) -> bool:
    """Whether this one wall blocks the named channel right now."""

    if channel not in WALL_CHANNELS:
        raise SpatialError("INVALID_CHANNEL", f"unknown wall channel: {channel}")
    if wall.get("door") and _effective_door_state(wall, doors) == "open":
        return False
    if channel == "move":
        return bool(wall.get("blocks_movement", True))
    # `sight` / `light` are named after their channel, and default the same way
    # `move` does: a board that reached this point had every wall stopping every
    # channel back when the field did not exist, and `apply_started` re-normalises
    # an old board on every event reduce -- answering "does not block" here would
    # silently change the rules of a fight already in a save.  `channel` has been
    # checked against the closed set above, so this cannot spell a key that does
    # not exist.
    return bool(wall.get(f"blocks_{channel}", True))


def point_as_position(point: Mapping[str, Any]) -> dict[str, float]:
    """A free-standing point (a cell centre) in the shape wall queries take."""

    return {"x": float(point["x"]) - 0.5, "y": float(point["y"]) - 0.5}
