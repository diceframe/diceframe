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
from typing import Any, NamedTuple

from .board_terrain import board_cell_obscurement, footprint_cells
from .light import board_ambient, brightest_tier, lit_cells
from .spatial import (
    SpatialError,
    area_geometry,
    area_intersects_position,
    is_grid,
    position_of,
)
from .primitives import actor_kind, actor_side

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


def light_obscurement(tier: str | None) -> str:
    """The one mapping from a light tier to an obscurement level.

    ``tier`` is what ``combat.light.lit_cells`` names for a cell: ``"bright"``,
    ``"dim"``, or ``None`` when no lamp reaches it (darkness).  Bright light
    leaves the air clear, dim light lightly obscures it, and darkness heavily
    obscures it.  Keeping the mapping here, beside ``best_obscurement``, is
    what stops GEO11's visibility and GEO12's exit from each spelling their own
    copy of "dim means lightly".
    """

    if tier == "bright":
        return "none"
    if tier == "dim":
        return "lightly"
    return "heavily"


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
    """The one-dimensional reach.

    A cube centred on a point reaches half its edge in every direction; a cube
    whose origin is on a **face** (``origin_mode: face``, i.e. "originating from
    you", which is thunderwave) starts at that face and reaches its full edge
    away from it. Reading ``size // 2`` for both would silently halve the spell:
    a 15-ft cube would only reach 7 ft, missing the creature at 10 ft that the
    rules say is inside.

    One dimension still cannot say "only in front", so this is a reach, not a
    direction: everyone within it is inside, on either side of the caster. That
    is the same projection limit `sphere` already has, and it is recorded rather
    than papered over.

    A line is measured by its length and carries no ``size_ft`` at all
    (``area_from_intent`` writes ``length_ft`` / ``width_ft`` for it). Reading
    the size gave every line a reach of 0: a Lightning Bolt in theater judged
    only the creatures standing on the caster's own position, and never the
    enemy in front.
    """

    if zone_shape(zone) == "line":
        return int(zone.get("length_ft") or 0)
    if zone_shape(zone) == "wall":
        # 墙以给出的点为中心展开，所以一维上只认半个身长。一维没有"哪一侧"，
        # 正反面在这里表达不出来——这是投影的极限，记下来而不是假装算到了。
        return int(zone.get("length_ft") or 0) // 2
    size = zone_size_ft(zone)
    if zone_shape(zone) != "cube":
        return size
    if str(zone.get("origin_mode") or "center") == "face":
        return size
    return size // 2


def _zone_area(zone: Mapping[str, Any], *, reach_ft: int = 0) -> dict[str, Any]:
    """区域的形状字段，组装成几何层认识的那份 mapping。

    形状字段整组带过去（含锥的方向、线的长宽、墙的哪一侧），否则区域在
    事件里是什么形状、读回来是另一个形状。两个调用方（问一个**生物**、问一个
    **格子**）共用这一份组装，不各写一次。

    ``reach_ft`` 是**结算规则**要的那块地：墙的选定侧再往外多少尺（"within 10
    feet of that side"）。它不是区域自己的属性，所以不进 ``area_geometry`` ——
    同一条墙的 ``enter`` 要墙本身，``holder_turn_end`` 要墙加那 10 尺。
    """

    area = area_geometry(zone)
    area["shape"] = zone_shape(zone)
    area["size_ft"] = zone_size_ft(zone)
    area["origin_point"] = zone.get("origin_point")
    footprint = zone.get("origin_footprint")
    if isinstance(footprint, Mapping):
        area["origin_footprint"] = dict(footprint)
    if reach_ft > 0:
        area["wall_reach_ft"] = int(reach_ft)
    return area


def _grid_board(combat: Mapping[str, Any]) -> Mapping[str, Any]:
    board = combat.get("board") or {}
    if "cell_size" not in board:
        raise SpatialError(
            "INVALID_BOARD", "grid zone is in a combat with no board",
        )
    return board


def zone_contains_cell(
    combat: Mapping[str, Any], zone: Mapping[str, Any], cell: tuple[int, int],
    footprint: Mapping[str, Any] | None = None,
) -> bool:
    """Whether one grid cell is covered by a zone.

    The cell is asked as a token at that cell, through the same
    ``area_intersects_position`` every other area question goes through: "is
    this cell inside" is the same question as "is this creature inside" for a
    creature that fills one cell, and answering it with a second geometry
    implementation is how the two answers start disagreeing.

    ``footprint`` asks the same question for a body larger than one cell — a
    Large creature crossing a muddy slab has mud under it even when its anchor
    cell is dry.  It is the caller's size, not a second geometry path.

    A one-dimensional zone covers no cells.  It has an origin on a line, not a
    point on a board; returning a guess here is how a fog cloud ends up covering
    nobody.
    """

    if zone_projection(zone) != GRID_PROJECTION:
        return False
    size = dict(footprint or {"w": 1, "h": 1})
    position = {"x": cell[0], "y": cell[1], "footprint": size}
    return area_intersects_position(
        _grid_board(combat), _zone_area(zone), position,
    )


class CellObscurement(NamedTuple):
    """One cell's assembled obscurement.

    ``level`` is the answer a plain eye gets; ``non_dark_level`` is the worst
    source that is *not* Dim Light / Darkness (fog zones and map marks).  The
    split exists because Devil's Sight sees normally in Dim Light and Darkness
    -- magical or not -- but not through fog; a single merged ``heavily``
    could not tell the two apart.
    """

    level: str
    magical: bool
    sources: list[str]
    non_dark_level: str


def zone_is_darkness(zone: Mapping[str, Any]) -> bool:
    """Whether a zone is *Darkness* rather than a mere heavy obscurement.

    The distinction is data, not a guess from ``magical``: a future magical fog
    would also be magical and must still stop Devil's Sight.  Missing key is
    False (fail closed).
    """

    return bool(zone.get("darkness"))


def cell_obscurement(
    combat: Mapping[str, Any],
    cell: tuple[int, int],
    *,
    footprint: Mapping[str, Any] | None = None,
    lit: Mapping[tuple[int, int], str] | None = None,
) -> CellObscurement:
    """``(level, magical, sources, non_dark_level)`` for one body at ``cell``.

    S0-GEO12.  The one place a cell's obscurement is assembled: the board's
    ambient tier brightened by lamps (through ``light_obscurement``), every
    ``grid_2d`` zone covering the body, and the map's own marked cells.  Both
    ``vision.visible_cells`` and ``environment.query_obscurement_row`` read
    this, so light, zones and terrain cannot mean two things.  Obscurement is a
    ladder, never a sum: the worst source wins.

    ``lit`` accepts a precomputed ``light.lit_cells`` mapping so the caller
    that walks every cell of a board pays for the lamps once.  ``magical``
    follows the existing exit: any covering magical zone makes the obscurement
    magical for the darkvision question.  Light (ambient and lamps) and zones
    declared with ``darkness`` are Dim Light / Darkness, so they never enter
    ``non_dark_level``.
    """

    board = combat.get("board")
    if not isinstance(board, Mapping):
        board = {}
    cells = list(footprint_cells(cell, footprint)) if footprint else [cell]
    ambient = board_ambient(board)
    lamps = lit_cells(combat) if lit is None else lit
    levels: list[str] = []
    non_dark: list[str] = []
    sources: list[str] = []
    for occupied in cells:
        lamp_tier = lamps.get(occupied)
        tier = brightest_tier(ambient, lamp_tier)
        level = light_obscurement(tier)
        if level == "none":
            continue
        levels.append(level)
        source = "light" if lamp_tier == tier and lamp_tier != ambient else "ambient"
        if source not in sources:
            sources.append(source)
    magical = False
    for zone_id, zone in sorted((combat.get("zones") or {}).items()):
        if not isinstance(zone, Mapping):
            continue
        if zone_projection(zone) != GRID_PROJECTION:
            continue
        if not any(zone_contains_cell(combat, zone, occupied) for occupied in cells):
            continue
        level = str(zone.get("level") or "none")
        levels.append(level)
        if not zone_is_darkness(zone):
            non_dark.append(level)
        sources.append(f"zone:{zone_id}")
        if zone.get("magical"):
            magical = True
    mapped = board_cell_obscurement(board, cell, footprint)
    if mapped != "none":
        levels.append(mapped)
        non_dark.append(mapped)
        sources.append("board")
    return CellObscurement(
        best_obscurement(levels), magical, sources, best_obscurement(non_dark),
    )


def _heavy_zone_covers(combat: Mapping[str, Any], cell: tuple[int, int]) -> bool:
    """Whether a heavily obscuring grid zone covers one cell.

    A non-raising reader: a zone without a usable board answers "no" rather
    than turning a pure light query into an error.
    """

    board = combat.get("board")
    if not isinstance(board, Mapping) or "cell_size" not in board:
        return False
    for zone in (combat.get("zones") or {}).values():
        if not isinstance(zone, Mapping):
            continue
        if zone_projection(zone) != GRID_PROJECTION:
            continue
        if str(zone.get("level") or "") != "heavily":
            continue
        try:
            covered = zone_contains_cell(combat, zone, cell)
        except SpatialError:
            continue
        if covered:
            return True
    return False


def cell_light_tier(
    combat: Mapping[str, Any],
    cell: tuple[int, int],
    *,
    lit: Mapping[tuple[int, int], str] | None = None,
) -> str:
    """The light tier at one cell: board ambient brightened by any lamp.

    A heavily obscuring grid zone covering the cell (fog cloud, ...) ignores
    lamps and leaves the board's ambient baseline: ambient is not blocked by
    cloud, while a lamp's glow does not brighten a cell inside it.  A lightly
    obscuring zone does not hide a lamp.
    """

    board = combat.get("board")
    if not isinstance(board, Mapping):
        board = {}
    if _heavy_zone_covers(combat, cell):
        return board_ambient(board)
    lamps = lit_cells(combat) if lit is None else lit
    return brightest_tier(board_ambient(board), lamps.get(cell))


def actor_light_tier(combat: Mapping[str, Any], actor_id: str) -> str | None:
    """The light tier an actor stands in, or ``None`` when the framework has
    no light fact for them (theater combat, a grid without a seat, or no board).

    One exit for every light precondition (One with Shadows).  A Darkness zone
    covering any occupied cell counts as Darkness even under bright ambient;
    any other heavily obscuring grid zone covering the anchor cell hides the
    lamps and leaves the board's ambient tier.  The lamp tier reads the anchor
    cell, matching ``environment._grid_seat`` and ``cell_obscurement`` -- a
    multi-cell body spanning bright and dark cells is an approximation
    recorded in this slice's report.
    """

    board = combat.get("board")
    if not actor_id or not isinstance(board, Mapping) or not is_grid(combat):
        return None
    try:
        position = position_of(combat, actor_id)
    except SpatialError:
        return None
    cell = (int(position.get("x") or 0), int(position.get("y") or 0))
    footprint = position.get("footprint")
    cells = (
        list(footprint_cells(cell, footprint))
        if isinstance(footprint, Mapping) else [cell]
    )
    for zone in (combat.get("zones") or {}).values():
        if not isinstance(zone, Mapping) or not zone_is_darkness(zone):
            continue
        if zone_projection(zone) != GRID_PROJECTION:
            continue
        if any(zone_contains_cell(combat, zone, occupied) for occupied in cells):
            return "dark"
    return cell_light_tier(combat, cell)


def zone_contains(
    combat: Mapping[str, Any], zone: Mapping[str, Any], actor_id: str, *,
    reach_ft: int = 0,
) -> bool:
    """Whether one actor is inside a zone, under the zone's own projection.

    ``theater_1d`` keeps the pre-grid model untouched: an origin on a line plus
    a reach.  ``grid_2d`` asks the board instead, so a fog cloud on a tactical
    map is judged by the token's footprint rather than by a coordinate the map
    never used.

    ``reach_ft`` extends the judged ground on the zone's ``wall_side`` (see
    ``_zone_area``).  A one-dimensional projection has no sides at all, so the
    reach cannot apply there and two combatants "within 10 feet of that side"
    are not distinguishable -- that limit is the projection's, not the wall's.
    """

    if zone_projection(zone) == GRID_PROJECTION:
        board = _grid_board(combat)
        try:
            position = position_of(combat, str(actor_id))
        except SpatialError:
            # A combatant with no spatial position is not somewhere in the area.
            return False
        return area_intersects_position(
            board, _zone_area(zone, reach_ft=reach_ft), position,
        )
    # 一维投影：位置是一条线上的一个数，和格坐标不是同一种东西，名字也不同。
    flat_position = int((combat.get("positions") or {}).get(str(actor_id), 0) or 0)
    origin = int(zone.get("origin", 0) or 0)
    return abs(flat_position - origin) <= _theater_reach_ft(zone)


def zone_members(
    combat: Mapping[str, Any], zone: Mapping[str, Any], predicate=None, *,
    reach_ft: int = 0,
) -> list[str]:
    """Who is inside this area, in a stable order.

    The roster comes from the projection: theater combat keeps one coordinate
    per combatant in ``positions``, grid combat keeps ``spatial_position``.
    Reading the wrong one is how a fog cloud ends up covering nobody.
    """

    if zone_projection(zone) == GRID_PROJECTION:
        roster = (combat.get("spatial_position") or {}).keys()
    else:
        roster = (combat.get("positions") or {}).keys()
    members: list[str] = []
    for actor_id in sorted(str(actor) for actor in roster):
        if predicate is not None and not predicate(actor_id):
            continue
        if zone_contains(combat, zone, actor_id, reach_ft=reach_ft):
            members.append(actor_id)
    return members


def zone_applies_to(
    combat: Mapping[str, Any], zone: Mapping[str, Any], actor_id: str, *,
    side: str | None = None,
) -> bool:
    """Whether the zone actually bears on this actor, not merely contains it.

    Geometry answers "is it inside"; a zone declared for allies only does not
    affect an enemy standing in it.  When the caller does not know the actor's
    side it comes from ``actor_side``, the single kind → side entry point --
    not from a fourth local ``startswith`` chain.
    """

    if not zone_contains(combat, zone, actor_id):
        return False
    if str(zone.get("beneficiaries") or "all") != "allies":
        return True
    if side is None:
        side = actor_side(actor_kind(str(actor_id))[0])
    source_id = str(zone.get("owner_id") or zone.get("caster_id") or "").strip()
    ally_side = actor_side(actor_kind(source_id)[0]) if source_id else "party"
    return side == ally_side


def zone_speed_halved(combat: Mapping[str, Any], actor_id: str) -> bool:
    """Whether a zone halves this creature's Speed right now.

    A zone may declare ``speed_halved`` (Spirit Guardians: "Any other
    creature's Speed is halved in the Emanation").  The caster and the cast-time
    ``unaffected`` list are exempt.  Like obscurement, the answer is read from
    geometry and declarations on demand, so entering or leaving the area
    changes it without a condition to apply and clean up.
    """

    wanted = str(actor_id)
    for zone in (combat.get("zones") or {}).values():
        if not isinstance(zone, Mapping) or not zone.get("speed_halved"):
            continue
        if str(zone.get("caster_id") or "") == wanted:
            continue
        if wanted in {str(item) for item in zone.get("unaffected") or []}:
            continue
        if zone_applies_to(combat, zone, wanted):
            return True
    return False


def affecting_zones(
    combat: Mapping[str, Any], actor_id: str, *, side: str | None = None,
) -> list[str]:
    """The zones that bear on this actor right now, in id order.

    This is what "highlight the affected units" needs: the unit-level area
    judgement already decided *who* is affected, so the projection only has to
    name the zones instead of re-deriving membership.
    """

    return [
        str(zone_id)
        for zone_id, zone in sorted((combat.get("zones") or {}).items())
        if isinstance(zone, dict) and zone_applies_to(combat, zone, actor_id, side=side)
    ]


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
#: *nonmagical* obscurement by one rung; ``blindsight`` ignores it entirely
#: (it does not use sight); ``truesight`` sees through every cause; and
#: ``devils_sight`` peels off Dim Light / Darkness and keeps only the cell's
#: ``non_dark_level`` (fog and map marks still stop it).
SENSE_KINDS = ("darkvision", "blindsight", "truesight", "devils_sight")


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
    non_dark_level: str | None = None,
) -> tuple[str, str]:
    """``(level, bypass)`` after the observer's senses narrow the answer.

    ``bypass`` is the reason recorded on the event/answer so a table can see why
    a creature in heavy fog still fights normally -- silence here would look
    like a bug.

    ``non_dark_level`` is the worst non-Darkness obscurement on the cell
    (``CellObscurement.non_dark_level``).  Devil's Sight peels off Dim Light
    and Darkness -- magical darkness included -- and leaves that remainder;
    ``None`` means the caller did not separate sources, so it grants nothing.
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
    devils_sight = owned.get("devils_sight", 0)
    if devils_sight and distance_ft <= devils_sight:
        if non_dark_level is not None and non_dark_level != level:
            return non_dark_level, "devils_sight"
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
