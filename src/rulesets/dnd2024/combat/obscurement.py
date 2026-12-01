"""Obscurement as a level, not a pair of booleans.

The rules only define two of them -- lightly and heavily -- and this module
keeps it that way.  Two neighbouring ideas are deliberately *not* levels here:

* something solid blocking sight (a wall, a closed door) is already expressed by
  ``total`` cover: the creature cannot be targeted directly.  Modelling it a
  second time as "opaque obscurement" would give one fact two answers whose
  boundary exists only by convention;
* bright / dim / darkness is a property of a light source and an area, not of a
  creature.  When lighting lands it resolves *to* lightly or heavily; it does not
  add rungs.

Why a level instead of ``{disadvantage, cannot_see}``: the rules ask about the
level itself ("can he Hide here?" needs ``heavily``, not "cannot see"), and a
pair of booleans flattens that question into something you cannot ask back.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from . import spatial

#: Ordered, least to most obscuring.
OBSCUREMENT_LEVELS = ("none", "lightly", "heavily")

#: SRD 5.2.1 Obscured.  Lightly: Disadvantage on sight-based Perception.
#: Heavily: you cannot see into it, and are treated as Blinded for seeing.
_OBSCUREMENT_EFFECTS = {
    "none": {"sight_disadvantage": False, "blocks_sight": False},
    "lightly": {"sight_disadvantage": True, "blocks_sight": False},
    "heavily": {"sight_disadvantage": True, "blocks_sight": True},
}


def obscurement_rank(level: str) -> int:
    """Position of ``level`` in the ladder; unknown levels rank as none."""

    try:
        return OBSCUREMENT_LEVELS.index(level)
    except ValueError:
        return 0


def obscurement_effects(level: str) -> dict[str, bool]:
    """The two consequences ``level`` implies, copied so callers cannot mutate it."""

    return dict(_OBSCUREMENT_EFFECTS.get(level, _OBSCUREMENT_EFFECTS["none"]))


def best_obscurement(levels: Iterable[str]) -> str:
    """The most obscuring level among ``levels``.

    Obscurement never stacks: two sources give the worse one, not a sum.  It is
    the same reason cover is a ladder -- "heavily + lightly" is not "worse than
    heavily", it is heavily.
    """

    best = "none"
    for level in levels:
        if obscurement_rank(level) > obscurement_rank(best):
            best = level
    return best


def obscurement_row(level: str, sources: Iterable[str] = ()) -> dict[str, Any]:
    """One answer shape for every consumer: level, its effects, and sources."""

    resolved = level if level in OBSCUREMENT_LEVELS else "none"
    return {
        "level": resolved,
        **obscurement_effects(resolved),
        "sources": list(sources),
    }


#: Zones are an approximation: without a 2D map, every shape is its bounding
#: radius.  A cylinder or a cube therefore covers a sphere of the same reach --
#: recorded here so the shortcut is a decision, not an accident.
ZONE_KINDS = ("sphere", "emanation", "cylinder", "cube")

# Circle of the Land, on the one-dimensional position line.  Nature's Sanctuary
# is a 15-foot Cube placed within 120 feet and moved by a Bonus Action of at
# most 60 feet; Land's Aid is a 10-foot-radius Sphere within 60 feet.
SANCTUARY_RANGE_FT = 120
SANCTUARY_MOVE_LIMIT_FT = 60
#: "1 minute" on the round clock.  A fight does not advance the world clock,
#: so the minute limit alone would keep the Cube for the whole fight.
SANCTUARY_DURATION_ROUNDS = 10
LAND_AID_RANGE_FT = 60


def sanctuary_zone_id(actor_id: str) -> str:
    """The one Sanctuary an actor may have.

    Derived here and never read from an intent: the reducer stores a zone by
    id, so a client-chosen id could replace a zone that belongs to someone else.
    """

    return f"sanctuary:{actor_id}"


#: 区域的两种投影。缺省是 theater——旧存档、旧事件里没有这个字段，按模型解释。
THEATER_PROJECTION = "theater_1d"
GRID_PROJECTION = "grid_2d"


def zone_shape(zone: Mapping[str, Any]) -> str:
    return str(zone.get("shape") or zone.get("kind") or "sphere")


def zone_size_ft(zone: Mapping[str, Any]) -> int:
    return int(zone.get("size_ft") or zone.get("radius_ft") or 0)


def zone_projection(zone: Mapping[str, Any]) -> str:
    return str(zone.get("projection") or THEATER_PROJECTION)


def _theater_reach_ft(zone: Mapping[str, Any]) -> int:
    """The one-dimensional reach: a cube's size is its edge, others are radii."""

    size = zone_size_ft(zone)
    return size // 2 if zone_shape(zone) == "cube" else size


def zone_contains(combat: Mapping[str, Any], zone: Mapping[str, Any], actor_id: str) -> bool:
    """Whether one actor is inside a zone, under the zone's own projection.

    ``theater_1d`` keeps the pre-grid model untouched: an origin on a line plus
    a reach.  ``grid_2d`` asks the board instead, so a fog cloud on a tactical
    map is judged by cells rather than by a coordinate the map never used.

    A grid actor with no cell answers ``False`` at this level because every
    caller asks "am I inside?" and a missing coordinate cannot be inside
    anything; ``zone_members`` does not take that answer quietly, see there.
    """

    if zone_projection(zone) == GRID_PROJECTION:
        board = combat.get("board") or {}
        if "cell_size" not in board:
            raise spatial.SpatialError(
                "INVALID_BOARD", "grid zone is in a combat with no board",
            )
        try:
            position = spatial.position_of(combat, str(actor_id))
        except spatial.SpatialError:
            return False
        area = {
            "shape": zone_shape(zone),
            "size_ft": zone_size_ft(zone),
            "origin_point": zone.get("origin_point"),
        }
        return spatial.area_contains_position(board, area, position)
    position = int((combat.get("positions") or {}).get(str(actor_id), 0) or 0)
    origin = int(zone.get("origin", 0) or 0)
    return abs(position - origin) <= _theater_reach_ft(zone)


def closed_contains(combat: Mapping[str, Any], zone: Mapping[str, Any], actor_id: str) -> bool:
    """``zone_contains`` for a call that must not lose a combatant silently.

    Only the grid projection can be under-specified: a theater zone answers for
    every id because a missing coordinate reads as 0 there, which is the model
    it has always had.  On the grid a missing cell is a board fact the zone
    cannot stand in for, so it is raised instead of answered.
    """

    if zone_projection(zone) == GRID_PROJECTION:
        spatial.position_of(combat, str(actor_id))
    return zone_contains(combat, zone, actor_id)


def zone_members(
    combat: Mapping[str, Any], zone: Mapping[str, Any], predicate=None,
) -> list[str]:
    """Who is inside this area, in a stable order.

    The roster comes from the projection: theater combat keeps one coordinate
    per combatant in ``positions``, grid combat keeps ``spatial_position``.
    Reading the wrong one is how a fog cloud ends up covering nobody.

    An actor on the grid with no cell is *not* silently dropped.  "Not in the
    area" and "the board does not say where it is" are different answers, and a
    roster that returns fewer names than the board can account for is how a
    fogged creature ends up fighting at full visibility with nothing in the log.
    """

    grid = zone_projection(zone) == GRID_PROJECTION
    roster = (combat.get("spatial_position") if grid else combat.get("positions")) or {}
    members: list[str] = []
    for actor_id in sorted(str(actor) for actor in roster):
        if predicate is not None and not predicate(actor_id):
            continue
        if grid and not closed_contains(combat, zone, actor_id):
            continue
        if not grid and not zone_contains(combat, zone, actor_id):
            continue
        members.append(actor_id)
    return members


def zone_row(zone_id: str, zone: dict) -> dict:
    """One zone as a source row: the level plus where it came from."""

    return {
        "level": str(zone.get("level") or "none"),
        "magical": bool(zone.get("magical")),
        "source": f"zone:{zone_id}",
        "spell_ref": str(zone.get("spell_ref") or ""),
    }


def combine_sources(levels: Iterable[str]) -> str:
    """Thin alias kept for readability at call sites that merge sources."""

    return best_obscurement(levels)


#: Senses that change the answer, and how.  ``darkvision`` downgrades
#: *nonmagical* obscurement by one rung; the others ignore it entirely because
#: they do not use sight at all (Blindsight) or see through its causes (Truesight).
SENSE_KINDS = ("darkvision", "blindsight", "truesight")


def sense_map(senses: Any) -> dict[str, int]:
    """One sense table, from either shape a caller can be holding.

    A stat block stores the flat mapping it was loaded from
    (``{"darkvision": 60}``); an actor view stores what
    ``sense_declarations`` derived (``[{"code", "range_ft", "source"}]``),
    because the source is part of what a table has to be able to audit.  Both
    arrive under the same ``senses`` field, so they are merged here once
    instead of every consumer guessing: reading only the mapping silently gave
    every *player character* no senses at all, which is indistinguishable from
    "this creature has none".

    A code that arrives twice keeps the longer range -- holding two sources of
    the same sense must never make a creature see less far.
    """

    merged: dict[str, int] = {}
    if isinstance(senses, Mapping):
        pairs: Iterable[tuple[Any, Any]] = senses.items()
    elif isinstance(senses, Iterable) and not isinstance(senses, (str, bytes)):
        pairs = (
            (row.get("code"), row.get("range_ft"))
            for row in senses
            if isinstance(row, Mapping)
        )
    else:
        return {}
    for code, value in pairs:
        if not isinstance(code, str) or not code:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            # ``{"darkvision": true}`` is a flag, not a range: treating it as
            # one would invent a 1-foot sense.
            continue
        merged[code] = max(merged.get(code, 0), int(value))
    return merged


def effective_level(
    level: str, *, magical: bool, senses: Any, distance_ft: int,
) -> tuple[str, str]:
    """``(level, bypass)`` after the observer's senses narrow the answer.

    ``bypass`` is the reason recorded on the event/answer so a table can see why
    a creature in heavy fog still fights normally -- silence here would look
    like a bug.
    """

    if level == "none":
        return "none", ""
    owned = sense_map(senses)
    blindsight = owned.get("blindsight", 0)
    if blindsight and distance_ft <= blindsight:
        return "none", "blindsight"
    truesight = owned.get("truesight", 0)
    if truesight and distance_ft <= truesight:
        return "none", "truesight"
    darkvision = owned.get("darkvision", 0)
    if darkvision and distance_ft <= darkvision:
        if magical:
            # 魔法黑暗明文"Darkvision can't see through it"：降级不成立，
            # 但要把原因记下来，免得看起来像没生效。
            return level, "darkvision_fails_magical_darkness"
        if level == "heavily":
            return "lightly", "darkvision"
        if level == "lightly":
            return "none", "darkvision"
    return level, ""
