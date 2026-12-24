"""Area placement built from one cast intent (shared by spells and breath).

This is the single builder for an area's origin/shape facts (``area_from_intent``)
and the origin fallbacks it relies on.  It lives in a leaf module because both
``area_settlement`` and the breath-weapon geometry consume it; importing the
settlement module from the breath path would pull the whole settlement graph
into the combat capability cycle.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .apex import needs_point_apex, turn_origin
from .obscurement import GRID_PROJECTION, THEATER_PROJECTION
from .primitives import designated_unaffected
from .spell_area_facts import anchored_on_target
from .spatial import (
    DEFAULT_CELL_SIZE_FT,
    SpatialError,
    area_placement as read_area_placement,
    area_side as read_area_side,
    is_grid,
    position_of,
    zone_origin_point,
)


def area_from_intent(
    engine: Any, combat: dict[str, Any], effect: dict[str, Any],
    payload: Any, actor_id: str, target_ids: list[str], *, anchor_actor_id: str | None = None,
) -> dict[str, Any]:
    """A zone-shaped area built from a cast, so it can be settled or stored.

    On a board the origin comes from `area_origin` when the intent named one; a
    cone or a line without one gets an apex derived from its direction (see
    ``_derived_origin``), and every other shape keeps the anchor's cell as the
    old fallback.  In theater the origin is the anchor's one-dimensional
    position.  ``anchor_actor_id`` (Gaze of Two Minds) opens self-originating
    shapes from another space; the caster stays the area's owner.
    """

    point, direction = read_area_placement(payload)
    # 一个角度、一个来源。payload 没给时才回落到声明上的默认值，而顶点推导必须用
    # **同一个**值：两边各取一次，会出现"区域朝 A、顶点按 B 挑"的分裂，且
    # `direction_deg` 是登记在册的合法声明键（`effect_items` 的 AREA_ORDER）。
    chosen_direction = direction if direction is not None else effect.get("direction_deg")
    # 「哪一侧」与朝向同一条规则：意图给了就用意图的，没给才回落声明。读取器在
    # `spatial.area_side`（它把非法值读成"没说"而不是抛），拒绝由
    # `spatial.require_area_side` 在意图层完成——一个来源、一个答案。
    chosen_side = read_area_side(payload) or effect.get("wall_side")
    area: dict[str, Any] = {
        "shape": str(effect.get("shape") or "sphere"),
        "size_ft": int(effect.get("size_ft") or 0),
        "length_ft": int(effect.get("length_ft") or 0),
        "width_ft": int(effect.get("width_ft") or 0),
        "origin_mode": str(effect.get("origin_mode") or "center"),
        "direction_deg": chosen_direction,
        "wall_side": str(chosen_side) if chosen_side else None,
        # 由 cast_area_events 填：它拿得到 instance 与法术快照。
        "save_dc": 0,
        "caster_id": actor_id,
        "projection": THEATER_PROJECTION,
    }
    if is_grid(combat):
        if point is not None:
            area["origin_point"] = point
        else:
            point = _derived_origin(
                combat, _anchor_actor(anchor_actor_id or actor_id, target_ids, area), area,
                chosen_direction,
            )
            if point is None:
                raise SpatialError(
                    "MISSING_AREA_ORIGIN",
                    "a grid area needs area_origin or an anchor on the board",
                )
            area["origin_point"] = point
        if str(area["shape"]) == "emanation":
            # 2024 Emanation 从源生物底座边缘向外延伸 size_ft（spatial 的
            # `origin_footprint` 分支）：不写这块底座，圆盘会从底座中心量起，
            # 斜向的边角格会少算。源生物是谁与原点同源（`_anchor_actor`）。
            anchor_id = _anchor_actor(actor_id, target_ids, area)
            footprint = position_of(combat, anchor_id).get("footprint")
            if isinstance(footprint, Mapping):
                area["origin_footprint"] = dict(footprint)
        area["projection"] = GRID_PROJECTION
    else:
        anchor = _anchor_actor(anchor_actor_id or actor_id, target_ids, area)
        area["origin"] = int((combat.get("positions") or {}).get(anchor, 0) or 0)
    if effect.get("designates_unaffected"):
        # 施放时点名的"放过谁"跟着区域走：on_create 结算与之后每一次 enter /
        # holder_turn_end 读的是同一份名单，否则只会在施放那一下放过他们。
        area["unaffected"] = designated_unaffected(payload)
    return area


def _derived_origin(
    combat: Mapping[str, Any], anchor_id: str, area: Mapping[str, Any],
    direction: float | None,
) -> dict[str, float] | None:
    """Where a cast lands when the intent named no point.

    A turned area anchored on its caster gets the apex the geometry allows:
    ``apex.turn_origin`` walks the footprint's eight boundary points and returns
    the one whose bearing is **closest to the aim** among those that do not open
    through the caster's own cell.  That is the default a player who only chose a
    direction gets -- and it is why the centre is no longer used, since a centre
    apex always covers the source cell (S0-GEO6 D1/D3, §9.1).

    Everything else keeps the old fallback: ``zone_origin_point``, the anchor's
    footprint centre.  A ``None`` here is "the board cannot answer", and the
    caller must say so rather than invent a point.
    """

    if direction is not None and needs_point_apex(area):
        try:
            position = position_of(combat, str(anchor_id))
        except SpatialError:
            return zone_origin_point(combat, str(anchor_id))
        cell = int(
            (combat.get("board") or {}).get("cell_size")
            or DEFAULT_CELL_SIZE_FT
        )
        point_at = turn_origin(area, position, direction, cell=cell)
        if point_at is None:
            raise SpatialError(
                "MISSING_AREA_ORIGIN",
                "no apex can open in this direction without covering the caster",
            )
        return {"x": point_at[0], "y": point_at[1]}
    return zone_origin_point(combat, str(anchor_id))




def _anchor_actor(actor_id: str, picked: list[str], area: dict[str, Any]) -> str:
    """这块区域以谁的位置为原点。

    意图层还会拒绝带目标的贴面立方（`validation_spells`），这里守的是另一条
    路径：直接调 `_spell_events` 的内部调用方，不该因为多传了一个目标就把区域
    挪到别人脚下。锥与线则不拒绝目标——``subject: chosen`` 的锥仍要"选谁中"，
    锚点自源与目标列表可以同时存在。
    """

    if not anchored_on_target(area):
        return actor_id
    return picked[0] if picked else actor_id
