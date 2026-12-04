"""Area placements a server-owned combatant may choose (S0-GEO4 §8).

The AI never names a point on the canvas.  It asks this module for the
placements worth considering, each already judged against the board with
``spatial.area_intersects_position`` -- the same function the cast itself uses --
and labelled with who it would touch.  Two reasons for that shape:

* geometry has exactly one implementation (S0-GEO2 D4/D5).  A second one inside
  the AI would drift precisely where it matters: the half cell that decides
  whether one more creature is inside the sphere;
* "may this placement hurt an ally" is a rules question, not a search problem,
  so it belongs next to the geometry that answers it, not in a prompt.

This is deliberately not an optimizer; the task book records why (§8.6).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from . import spatial

#: 源点在施法者身上的形状：落点不是自由度（贴面立方"从你身上展开"，锥与线的
#: 源点由规则定义在施法者身上）。锥/线还额外需要一个朝向，而 UI 与 AI 都还没有
#: 表达"朝哪边"的入口，所以它们连候选也不产生。
_SHAPES_NEEDING_A_DIRECTION = frozenset({"cone", "line"})
_SELF_ORIGIN_MODES = frozenset({"face", "self"})


@dataclass(frozen=True)
class AreaCandidate:
    """One placement, with the creatures the shared geometry put inside it."""

    origin: dict[str, float]
    hostiles: tuple[str, ...]
    allies: tuple[str, ...]

    @property
    def safe(self) -> bool:
        """Nobody on the caster's own side is inside the template."""

        return not self.allies

    @property
    def hostile_hits(self) -> int:
        return len(self.hostiles)


def area_candidates(
    combat: Mapping[str, Any],
    area: Mapping[str, Any],
    *,
    hostiles: Sequence[str],
    allies: Sequence[str],
    caster_id: str | None = None,
) -> list[AreaCandidate]:
    """Placements worth considering, best first.

    Two families, in increasing cost:

    * the centre of every hostile creature's footprint -- this is what a player
      does most of the time, and it already covers "two goblins standing next to
      each other";
    * the midpoint between any two hostiles -- covers "they are one empty cell
      apart", which the first family cannot reach.

    ``combat`` must be a grid board; theater has no two-dimensional origin and
    its casts are judged by distance, so it yields no candidates at all.
    """

    if not spatial.is_grid(combat):
        return []
    shape = str(area.get("shape") or "sphere")
    if shape in _SHAPES_NEEDING_A_DIRECTION:
        return []
    if str(area.get("origin_mode") or "center") in _SELF_ORIGIN_MODES:
        return []

    board = combat.get("board") or {}
    centres = [
        _centre(spatial.position_of(combat, str(actor_id)))
        for actor_id in hostiles
    ]
    points = [*centres, *_midpoints(centres)]

    seen: set[tuple[float, float]] = set()
    candidates: list[AreaCandidate] = []
    for point in points:
        key = _snap_half_pair(point)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(
            _judge(combat, board, area, key, hostiles=hostiles, allies=allies)
        )

    caster = (
        _centre(spatial.position_of(combat, caster_id)) if caster_id else None
    )
    candidates.sort(
        key=lambda candidate: (
            # 会伤友军的整体排到最后：`safe` 是布尔，先于命中数比较。
            not candidate.safe,
            -candidate.hostile_hits,
            _distance(caster, candidate.origin),
            candidate.origin["x"],
            candidate.origin["y"],
        )
    )
    return candidates


def choose_area_candidate(
    candidates: Sequence[AreaCandidate], *, min_hostiles: int = 2,
) -> AreaCandidate | None:
    """The first placement that hits enough enemies and no ally.

    ``min_hostiles`` is 2 for AOE (§8.3): a slot spent on one creature is a
    worse action than the weapon attack the ladder would otherwise take.  No
    candidate means "do not cast this spell", never "cast it anyway" -- the
    self-centred fireball is a legal cast, which is exactly the trap §8.1
    measured.
    """

    for candidate in candidates:
        if candidate.safe and candidate.hostile_hits >= min_hostiles:
            return candidate
    return None


def _judge(
    combat: Mapping[str, Any],
    board: Mapping[str, Any],
    area: Mapping[str, Any],
    origin: tuple[float, float],
    *,
    hostiles: Sequence[str],
    allies: Sequence[str],
) -> AreaCandidate:
    placed = {**area, "origin_point": {"x": origin[0], "y": origin[1]}}

    def inside(actor_id: str) -> bool:
        return spatial.area_intersects_position(
            board, placed, spatial.position_of(combat, str(actor_id)),
        )

    return AreaCandidate(
        origin={"x": origin[0], "y": origin[1]},
        hostiles=tuple(str(actor_id) for actor_id in hostiles if inside(actor_id)),
        allies=tuple(str(actor_id) for actor_id in allies if inside(actor_id)),
    )


def _centre(position: Mapping[str, Any]) -> tuple[float, float]:
    """The middle of a token's footprint, in cells.

    A 1x1 creature gives ``(x + .5, y + .5)`` -- the cell centre; a 2x2 gives
    ``(x + 1, y + 1)`` -- a grid intersection.  Both are legal origins (G4-3).
    """

    footprint = position.get("footprint") or {}
    width = max(1, int(footprint.get("w", 1) or 1))
    height = max(1, int(footprint.get("h", 1) or 1))
    return (
        float(position.get("x", 0) or 0) + width / 2.0,
        float(position.get("y", 0) or 0) + height / 2.0,
    )


def _midpoints(
    centres: Sequence[tuple[float, float]],
) -> list[tuple[float, float]]:
    result: list[tuple[float, float]] = []
    for index, first in enumerate(centres):
        for second in centres[index + 1:]:
            result.append((
                _snap_half((first[0] + second[0]) / 2),
                _snap_half((first[1] + second[1]) / 2),
            ))
    return result


def _snap_half_pair(point: tuple[float, float]) -> tuple[float, float]:
    return (_snap_half(point[0]), _snap_half(point[1]))


def _snap_half(value: float) -> float:
    """Nearest half cell: a footprint centre or a grid corner, never a third.

    Footprint centres of mixed creature sizes do not average to a half cell
    (a 2x2 centre at 1 and a 1x1 centre at 3.5 give 2.25), and 2.25 is neither
    shape of placement the rules talk about.
    """

    return math.floor(value * 2 + 0.5) / 2


def _distance(
    first: tuple[float, float] | None, second: Mapping[str, float],
) -> float:
    if first is None:
        return 0.0
    return math.hypot(first[0] - second["x"], first[1] - second["y"])
