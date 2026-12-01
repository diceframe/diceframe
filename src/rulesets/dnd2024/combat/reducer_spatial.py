"""Position, movement, grapple, cover, obscurement, and zone reducers."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from . import spatial
from .reducer_common import EventHandler, ReduceContext


def position_delta(combat: dict[str, Any], event: dict[str, Any]) -> int:
    """How far this event moves the actor, in whatever geometry exists.

    A forced move says "N feet away from that actor"; turning that into a
    number needs positions, and positions belong here.  Theater is
    one-dimensional (a sign); the grid's two-dimensional interpretation lives
    in :mod:`spatial` and never reaches this function.

    ``distance`` is still accepted for events written before ``feet`` /
    ``away_from`` existed; both are emitted during the transition.
    """

    feet = event.get("feet")
    away_from = str(event.get("away_from") or "")
    if isinstance(feet, int) and not isinstance(feet, bool) and feet and away_from:
        positions = combat.get("positions") or {}
        here = int(positions.get(str(event["actor_id"]), 0) or 0)
        there = int(positions.get(away_from, 0) or 0)
        # 同格时恒取向 +1：显式规则，不是比较符的副产物。
        return feet if here >= there else -feet
    return int(event.get("distance") or 0)


def _reduce_movement_granted(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    amount = int(event["amount"])
    combat["economy"]["movement"] = int(combat["economy"].get("movement", 0)) + amount
    if event.get("provokes_opportunity") is False:
        # 一次性免借机额度：覆盖且只覆盖下一次移动。暴击后移动、
        # Forceful Blow 的跟步、诡诈打击的撤步是同一个形状，差别只
        # 在有没有方向约束，所以它们共用这一个键。
        combat["economy"]["move_allowance"] = {
            "amount": amount,
            "reason": str(event.get("reason") or ""),
            "target_id": str(event.get("target_id") or ""),
        }


def _reduce_position_changed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    if spatial.is_grid(combat):
        try:
            spatial.apply_move_event(combat, actor_id, event)
        except spatial.SpatialError as exc:
            raise EventBatchError(str(exc)) from exc
    else:
        combat["positions"][actor_id] = int(
            combat["positions"].get(actor_id, 0)
        ) + position_delta(combat, event)
    cost = int(event.get("movement_cost", 0) or 0)
    if cost:
        remaining = int(combat["economy"].get("movement", 0) or 0)
        if remaining < cost:
            raise EventBatchError("movement resource is already spent")
        combat["economy"]["movement"] = remaining - cost
    if (
        str(combat["economy"].get("actor_id") or "") == actor_id
        and not event.get("forced")
    ):
        combat["economy"]["moved"] = True
    if (
        event.get("move_allowance")
        or event.get("crit_move")
        or event.get("brutal_move")
    ):
        # 额度只覆盖它自己这一次移动；消费后即失效，其他移动要按
        # 常规规则判定借机攻击。三个标记都清：新事件带 move_allowance，
        # 旧存档/旧批次可能带另两个，而读取侧认识全部三种。
        combat["economy"].pop("move_allowance", None)
        combat["economy"]["crit_move"] = 0
        combat["economy"].pop("brutal_move", None)


def _reduce_cover_declared(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    cover = combat.setdefault("cover", {})
    target_id = str(event["target_id"])
    level = str(event["level"])
    if level == "none":
        # 撤销就是删键：留一个墓碑会让"有没有声明过"有两种答案。
        cover.pop(target_id, None)
    else:
        cover[target_id] = {
            "level": level,
            "source": str(event.get("source") or "gm"),
        }


def _reduce_grapple_started(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 谁抓着谁：挣脱的 DC 与"移动被抓者"的额外速度都读这张表。
    # 一个生物只记一个抓人者（2024 规则里一个目标不会被两处同时擒抱）。
    combat = snapshot["ruleset_state"]["combat"]
    combat.setdefault("grapples", {})[str(event["target_id"])] = {
        "by": str(event["by"]),
        "dc": int(event.get("dc") or 0),
        "round": int(combat.get("round", 0) or 0),
        "turn_index": int(combat.get("turn_index", 0) or 0),
    }


def _reduce_zone_created(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    zones = combat.setdefault("zones", {})
    zone_id = str(event["zone_id"])
    zones[zone_id] = {
        "kind": str(event.get("kind") or "sphere"),
        # 形状与尺寸：sphere 用半径，cube 用边长；一维下 cube 的成员是
        # |pos - origin| <= 边长/2（投影，不是几何真值）。
        "shape": str(event.get("shape") or "sphere"),
        "size_ft": int(event.get("size_ft", event.get("radius_ft", 0)) or 0),
        "level": str(event.get("level") or "heavily"),
        "origin": int(event.get("origin", 0) or 0),
        "radius_ft": int(event.get("radius_ft", 0) or 0),
        "magical": bool(event.get("magical")),
        "spell_ref": str(event.get("spell_ref") or ""),
        "caster_id": str(event.get("caster_id") or ""),
        "concentration": bool(event.get("concentration")),
        # 0 = 不按回合递减（Sanctuary 用 expires_at_round / expires_at_minute）；>0 才是按回合。
        "rounds_left": int(event.get("rounds_left", 10) or 0),
        "ward_type": str(event.get("ward_type") or ""),
        "owner_id": str(event.get("owner_id") or event.get("caster_id") or ""),
        "beneficiaries": str(event.get("beneficiaries") or "all"),
        "half_cover": bool(event.get("half_cover")),
        "resistance_from_owner": bool(event.get("resistance_from_owner")),
        "expires_at_minute": event.get("expires_at_minute"),
        "expires_at_round": event.get("expires_at_round"),
        "ends_on_owner_incapacitated": bool(
            event.get("ends_on_owner_incapacitated")
        ),
        "feature_id": str(event.get("feature_id") or ""),
        "projection": str(event.get("projection") or "theater_1d"),
        # 结算声明与它的 DC：区域自己就能回答"豁免几"，不必回头找施法者。
        "settlements": deepcopy(event.get("settlements") or []),
        "save_dc": int(event.get("save_dc", 0) or 0),
        # 结算的骰：几环放的、法术自己的环阶、每升一环多几颗骰。这三个数在
        # 施放时是真的，之后翻目录会把旧区域算成新规则，所以随区域快照。
        "slot_level": int(event.get("slot_level", 0) or 0),
        "spell_level": int(event.get("spell_level", 0) or 0),
        "upcast_damage": event.get("upcast_damage"),
    }
    # 二维棋盘上的原点只在 grid 里出现；缺省不写键，避免给 theater 的
    # 区域添一个永远为 null 的字段（判断“有没有”只有一种答案）。
    point = event.get("origin_point")
    if isinstance(point, dict):
        zones[zone_id]["origin_point"] = {
            "x": float(point["x"]), "y": float(point["y"]),
        }
    # 旋转几何：锥的方向、线的长与宽、贴面立方的原点在哪一面。
    # 不落盘就等于区域一入库就换了形状——判定下一次会抛
    # MISSING_AREA_DIRECTION，或者更糟，按默认朝向算出不同答案。
    for key in ("length_ft", "width_ft"):
        if event.get(key) is not None:
            zones[zone_id][key] = int(event[key])
    if event.get("origin_mode"):
        zones[zone_id]["origin_mode"] = str(event["origin_mode"])
    if event.get("direction_deg") is not None:
        zones[zone_id]["direction_deg"] = float(event["direction_deg"])


def _reduce_zone_removed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    (combat.get("zones") or {}).pop(str(event["zone_id"]), None)


def _reduce_zone_moved(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    zone = (combat.get("zones") or {}).get(str(event["zone_id"]))
    if not isinstance(zone, dict):
        raise EventBatchError("zone does not exist")
    zone["origin"] = int(event["origin"])
    # 移动不重建区域、不刷新时长：只改原点。


def _reduce_zone_settled(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 一次结算的记账："这条区域在这个回合已经结算过这个生物"。丢事件
    # 而不记账会让同一个边界重复结算，所以它必须落盘。
    combat = snapshot["ruleset_state"]["combat"]
    zone = (combat.get("zones") or {}).get(str(event["zone_id"]))
    if not isinstance(zone, dict):
        raise EventBatchError("settled zone does not exist")
    settled = zone.setdefault("settled", {})
    settled[str(event["actor_id"])] = int(event.get("round", 0) or 0)


def _reduce_obscurement_declared(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    obscurement = combat.setdefault("obscurement", {})
    target_id = str(event["target_id"])
    level = str(event["level"])
    if level == "none":
        # 撤销就是删键：与掩护同口径，不留墓碑。
        obscurement.pop(target_id, None)
    else:
        obscurement[target_id] = {
            "level": level,
            "source": str(event.get("source") or "gm"),
        }


SPATIAL_HANDLERS: dict[str, EventHandler] = {
    "dnd2024.movement.granted": _reduce_movement_granted,
    "dnd2024.position.changed": _reduce_position_changed,
    "dnd2024.cover.declared": _reduce_cover_declared,
    "dnd2024.grapple.started": _reduce_grapple_started,
    "dnd2024.zone.created": _reduce_zone_created,
    "dnd2024.zone.removed": _reduce_zone_removed,
    "dnd2024.zone.moved": _reduce_zone_moved,
    "dnd2024.zone.settled": _reduce_zone_settled,
    "dnd2024.obscurement.declared": _reduce_obscurement_declared,
}
