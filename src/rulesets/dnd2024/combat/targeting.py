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

import logging
import math
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Iterator, Mapping, Sequence

import src.rulesets.dnd2024.combat.apex as apex
import src.rulesets.dnd2024.combat.spatial as spatial

from .apex import AIM_DIRECTIONS
from .spell_area_facts import anchored_on_target, spares_caster, takes_chosen_targets

_targeting_logger = logging.getLogger("trpg")


@dataclass(frozen=True)
class AreaCandidate:
    """One placement, with the creatures the shared geometry put inside it.

    ``direction_deg`` is `None` for a shape that does not turn (a centred sphere
    or cube picks a point), and the angle for one that does (cone, line, face
    cube).  For a cone or a line ``origin`` is the **apex** of that particular
    candidate -- one of the caster's footprint edge midpoints or corners -- so
    candidates with the same angle can differ in what they hit.  A face cube
    still opens from the footprint centre, one apex for all eight angles
    (S0-GEO6 §6).
    """

    origin: dict[str, float]
    hostiles: tuple[str, ...]
    allies: tuple[str, ...]
    direction_deg: float | None = None

    @property
    def safe(self) -> bool:
        """Nobody on the caster's own side is inside the template."""

        return not self.allies

    @property
    def hostile_hits(self) -> int:
        return len(self.hostiles)


def spell_slot_for(actor: Mapping[str, Any], level: int) -> int | None:
    """The cheapest slot that can pay for this spell; 0 for a cantrip.

    Shared by every place the ladder casts (healing, area, hosted seats) so
    "which level does this cost" cannot drift between them -- a second copy is
    how one rung starts upcasting and another does not.
    """

    if level == 0:
        return 0
    slots = actor.get("slots") or {}
    return next(
        (
            candidate for candidate in sorted(int(key) for key in slots)
            if int(slots.get(str(candidate), 0) or 0) > 0 and candidate >= level
        ),
        None,
    )


def area_sides(
    targets: Sequence[Mapping[str, Any]], side: str, caster_id: str,
) -> tuple[list[str], list[str]]:
    """Split a fight into "enemies with HP" and "everyone on my side".

    ``side`` comes from ``primitives.actor_side`` -- the same discriminator
    ``_hostile_targets`` uses, so "ally" here and "hostile" there cannot
    disagree.  The caster is always its own ally: its own footprint is the first
    thing a self-centred placement must be rejected for, and it is the reason
    §8.1 measured a caster saving against their own fireball.

    Only a *dead* body is on neither list.  A companion at 0 HP is still an
    ally: it is in death saves, and a template that reaches it is another failed
    save (§"damage at 0 HP").  Excluding it would make the ladder happy to bomb
    a downed teammate -- the exact shape of "stupid AOE" this rung exists to
    prevent.  ``dead`` is the condition, not ``hp == 0``: the difference between
    "cannot be hurt any more" and "can be killed".
    """

    hostiles: list[str] = []
    allies: list[str] = []
    for target in targets:
        actor_id = str(target.get("actor_id") or "")
        if not actor_id or bool(target.get("is_dead")):
            continue
        if str(target.get("side") or "") == side:
            allies.append(actor_id)
        elif int(target.get("hp", 0) or 0) > 0:
            hostiles.append(actor_id)
    if caster_id not in allies:
        allies.append(caster_id)
    return hostiles, allies


def area_candidates(
    combat: Mapping[str, Any],
    area: Mapping[str, Any],
    *,
    hostiles: Sequence[str],
    allies: Sequence[str],
    caster_id: str | None = None,
) -> list[AreaCandidate]:
    """Placements worth considering, best first.

    Two families, because two different questions are being asked (S0-GEO5 §3):

    * a shape that does **not** turn gets a **point**: the centre of every
      hostile's footprint (what a player does most of the time), plus the
      midpoint between any two hostiles (covers "they are one empty cell apart",
      which the first family cannot reach);
    * a shape that **turns** (cone, line, face cube) gets an **angle**.  For a
      cone or a line the apex is free too: eight points on the caster's footprint
      (edge midpoints first, then corners), and only the pairs whose template
      does not open through the caster's own cell survive.  A face cube still
      opens from the footprint centre, so its eight candidates differ only in
      angle.

    ``combat`` must be a grid board; theater has no two-dimensional origin and
    its casts are judged by distance, so it yields no candidates at all.  A
    shape anchored on the caster that does *not* turn (an `origin_mode: self`
    sphere) has no freedom in either family, so it yields none -- that question
    is answered once by ``anchored_on_target`` and once by
    ``apex.needs_direction``, and asking it again here is how "which spells
    can be placed" would start disagreeing with "which spells need a name".
    """

    if not spatial.is_grid(combat):
        return []
    turns = apex.needs_direction(area)
    if not turns and not anchored_on_target(area):
        return []

    board = combat.get("board") or {}
    cell = int(board.get("cell_size") or spatial.DEFAULT_CELL_SIZE_FT)
    caster = (
        _centre(spatial.position_of(combat, caster_id)) if caster_id else None
    )
    candidates: list[AreaCandidate] = []
    if turns:
        if caster is None:
            # 没有施法者格位就没有顶点，量不出任何一个角度。这一档跳过，不猜。
            return []
        position = spatial.position_of(combat, caster_id)
        if apex.needs_point_apex(area):
            # 顶点在 footprint 的边中点或角上：只有「张不开到自己格子里」的配对
            # 进表。施法者不再单独从"友军"里剔出去——他本来就罩不到，而少这一条
            # 特判正是让 `turn_is_clear` 出错时测试会红（S0-GEO6 D2）。
            candidates = [
                _judge(
                    combat, board, area, point,
                    hostiles=hostiles, allies=allies, direction=degrees,
                )
                for point in apex.footprint_apexes(position)
                for degrees in AIM_DIRECTIONS
                if apex.turn_is_clear(area, position, point, degrees, cell=cell)
            ]
        else:
            # 贴面立方仍从 footprint 中心展开（S0-GEO6 §6 未决），几何上罩得住
            # 自己那格，所以施法者还得从"友军"里剔一次——但只在结算层确实豁免
            # 他时（`spares_caster`），否则自伤要算进"不安全"。
            judged_allies = tuple(
                ally for ally in allies if ally != caster_id or not spares_caster(area)
            )
            candidates = [
                _judge(
                    combat, board, area, caster,
                    hostiles=hostiles, allies=judged_allies, direction=degrees,
                )
                for degrees in AIM_DIRECTIONS
            ]
    else:
        centres = [
            _centre(spatial.position_of(combat, str(actor_id)))
            for actor_id in hostiles
        ]
        points = [*centres, *_midpoints(centres)]
        seen: set[tuple[float, float]] = set()
        for point in points:
            key = _snap_half_pair(point)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                _judge(combat, board, area, key, hostiles=hostiles, allies=allies)
            )

    candidates.sort(
        key=lambda candidate: (
            # 会伤友军的整体排到最后：`safe` 是布尔，先于命中数比较。
            not candidate.safe,
            -candidate.hostile_hits,
            _distance(caster, candidate.origin),
            candidate.origin["x"],
            candidate.origin["y"],
            # 会转的候选**不再**共享一个顶点：八个边界点的方位与离中心距离都不同，
            # 所以 x / y / 角度一起才定得住"同一局面每次选同一边"（S0-GEO6 D2）。
            candidate.direction_deg if candidate.direction_deg is not None else 0.0,
        )
    )
    return candidates


def ranked_area_candidates(
    candidates: Sequence[AreaCandidate], *, min_hostiles: int = 2,
) -> Iterator[AreaCandidate]:
    """Every placement worth a slot, best first.

    The same filter ``choose_area_candidate`` takes the first match from.  A
    caller that has to clear another gate per placement (range, action budget)
    walks this instead: the table knows geometry only, so its first entry can
    be one the ruleset refuses, and the spell still has places left to go.
    """

    return (
        candidate for candidate in candidates
        if candidate.safe and candidate.hostile_hits >= min_hostiles
    )


def placement_fields(
    candidate: AreaCandidate, area: Mapping[str, Any],
) -> dict[str, Any]:
    """Write one candidate into the intent fields it means.

    A turned candidate names an **angle**; a cone's or a line's also names its
    **apex**, because the server has eight of them and the choice changes what
    the template hits.  ``area`` separates the two turned families: a face cube
    must not carry ``area_origin`` (its apex is the face it opens from, and
    ``validation_spells`` refuses a placed one), so it gets only the angle.  An
    unturned candidate names the point.

    ``area`` is required rather than optional, because the fallback is not a
    harmless one: a cone that loses its apex leaves the server to derive one, and
    the derived apex can hit a different set than the option promised.
    """

    if candidate.direction_deg is not None:
        fields: dict[str, Any] = {"direction_deg": float(candidate.direction_deg)}
        if apex.needs_point_apex(area):
            fields["area_origin"] = dict(candidate.origin)
        return fields
    return {"area_origin": dict(candidate.origin)}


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

    return next(ranked_area_candidates(candidates, min_hostiles=min_hostiles), None)


def _judge(
    combat: Mapping[str, Any],
    board: Mapping[str, Any],
    area: Mapping[str, Any],
    origin: tuple[float, float],
    *,
    hostiles: Sequence[str],
    allies: Sequence[str],
    direction: float | None = None,
) -> AreaCandidate:
    placed = {**area, "origin_point": {"x": origin[0], "y": origin[1]}}
    if direction is not None:
        # 会转的形状靠这个角度张开；不转的形状多给一个角度没有意义，也从不给。
        placed["direction_deg"] = direction

    def inside(actor_id: str) -> bool:
        return spatial.area_intersects_position(
            board, placed, spatial.position_of(combat, str(actor_id)),
        )

    return AreaCandidate(
        origin={"x": origin[0], "y": origin[1]},
        hostiles=tuple(str(actor_id) for actor_id in hostiles if inside(actor_id)),
        allies=tuple(str(actor_id) for actor_id in allies if inside(actor_id)),
        direction_deg=direction,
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


def area_candidates_for_effect(
    combat: Mapping[str, Any],
    actor_id: str,
    effect: Mapping[str, Any],
    hostiles: Sequence[str],
    allies: Sequence[str],
) -> list[AreaCandidate]:
    """Every engine placement for an area effect, safe ones first."""

    area = {
        "shape": str(effect.get("shape") or "sphere"),
        "size_ft": int(effect.get("size_ft") or 0),
        "length_ft": int(effect.get("length_ft") or 0),
        "width_ft": int(effect.get("width_ft") or 0),
        "origin_mode": str(effect.get("origin_mode") or "center"),
        "settlements": effect.get("settlements") or (),
    }
    try:
        return area_candidates(
            combat, area, hostiles=hostiles, allies=allies, caster_id=actor_id,
        )
    except spatial.SpatialError:
        _targeting_logger.warning("area candidates skipped: no usable grid position", exc_info=True)
        return []


def safe_area_candidates(
    combat: Mapping[str, Any],
    actor_id: str,
    effect: Mapping[str, Any],
    hostiles: Sequence[str],
    allies: Sequence[str],
) -> list[AreaCandidate]:
    """Safe area-placement candidates on a grid, swallowing missing-position gaps."""

    return [
        candidate
        for candidate in area_candidates_for_effect(
            combat, actor_id, effect, hostiles, allies,
        )
        if candidate.safe
    ]


def area_placements_for_effect(
    combat: Mapping[str, Any],
    actor_id: str,
    effect: Mapping[str, Any],
    all_targets: Sequence[Mapping[str, Any]],
    caster_side: str,
) -> list[dict[str, Any]] | None:
    """Return safe placement options for an area spell, or ``None`` when non-placeable."""

    if (
        takes_chosen_targets(effect)
        or not (anchored_on_target(effect) or apex.needs_direction(effect))
        or not spatial.is_grid(combat)
    ):
        return None
    hostiles, allies = area_sides(all_targets, caster_side, actor_id)
    if len(hostiles) < 2:
        return []
    return [
        placement_fields(candidate, effect)
        for candidate in safe_area_candidates(combat, actor_id, effect, hostiles, allies)
        if candidate.hostile_hits
    ]


def area_origin_facts(
    combat: Mapping[str, Any],
    actor_id: str,
    effect: Mapping[str, Any],
    targets: Sequence[Mapping[str, Any]],
    caster_side: str,
) -> list[dict[str, Any]]:
    """Grid-cell area origins with hit/target facts, ranked best-first.

    Shared by D3/D16 spatial facts and the B04 spellcasting candidate catalog:
    ``area_origin`` is board-cell coordinates (never feet), the hit lists come
    from the real area geometry, and origins that hit no hostile are dropped.
    """

    hostiles, allies = area_sides(targets, caster_side, actor_id)
    facts: list[dict[str, Any]] = []
    for candidate in area_candidates_for_effect(
        combat, actor_id, effect, hostiles, allies,
    ):
        if candidate.hostile_hits <= 0:
            continue
        fields = placement_fields(candidate, effect)
        origin = fields.get("area_origin") or dict(candidate.origin)
        fact: dict[str, Any] = {
            "coordinate_system": "grid_cells",
            "area_origin": {
                "x": float(origin.get("x", 0.0)),
                "y": float(origin.get("y", 0.0)),
            },
            "enemy_hits": int(candidate.hostile_hits),
            "friendly_hits": len(candidate.allies),
            "enemy_targets": sorted(str(item) for item in candidate.hostiles),
            "friendly_targets": sorted(str(item) for item in candidate.allies),
            "fields": deepcopy(fields),
        }
        if candidate.direction_deg is not None:
            fact["direction_deg"] = float(candidate.direction_deg)
        facts.append(fact)
    facts.sort(key=lambda row: (
        -int(row["enemy_hits"]),
        int(row["friendly_hits"]),
        float(row["area_origin"]["x"]),
        float(row["area_origin"]["y"]),
        float(row.get("direction_deg", 0.0)),
    ))
    return facts


def _distance(
    first: tuple[float, float] | None, second: Mapping[str, float],
) -> float:
    if first is None:
        return 0.0
    return math.hypot(first[0] - second["x"], first[1] - second["y"])
