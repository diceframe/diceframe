"""Position, movement, grapple, cover, obscurement, and zone reducers."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.rulesets.events import EventBatchError

from . import spatial
from .grapple_ledger import DEFAULT_GRAPPLE_RANGE_FT
from .move_requirements import record_move
from .primitives import SURFACE_CONTACTS
from .reducer_common import EventHandler, ReduceContext
from .zone_walls import WALL_CHANNEL_FIELDS
# ``position_delta`` 是几何读法（feet + away_from 与 positions 的关系），所以它
# 住在 spatial；这里保留原名导出，旧的导入点不必改。
from .spatial import position_delta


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


def _record_diagonal_steps(
    combat: dict[str, Any], actor_id: str, event: dict[str, Any],
) -> None:
    """Advance the turn's diagonal count for a *chosen* step.

    A forced move is pushed, not walked: it is priced by the ruler, so it must
    not make the creature's next diagonal dearer.  Neither does a move by
    somebody other than the acting creature -- ``economy`` belongs to the turn's
    actor, and a creature acting out of turn starts its own count at zero on its
    own turn anyway.  Both exclusions are the same rule seen from two sides: the
    count is "diagonals this creature chose to walk this turn".
    """

    economy = combat.get("economy")
    if not isinstance(economy, dict) or event.get("forced"):
        return
    if str(economy.get("actor_id") or "") != actor_id:
        return
    steps = spatial.moved_diagonal_steps(combat, actor_id, event)
    if steps:
        economy["diagonal_steps"] = int(economy.get("diagonal_steps", 0) or 0) + steps


def _carry_attached_actor(combat: dict[str, Any], attached_id: str, host_id: str) -> None:
    if spatial.is_grid(combat):
        positions = combat.get("spatial_position") or {}
        attached, host = positions.get(attached_id), positions.get(host_id)
        if isinstance(attached, dict) and isinstance(host, dict):
            attached.update(x=host["x"], y=host["y"])
    else:
        positions = combat.get("positions") or {}
        if host_id in positions and attached_id in positions:
            positions[attached_id] = positions[host_id]


def _reduce_position_changed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    actor_id = str(event["actor_id"])
    if spatial.is_grid(combat):
        previous_position = dict((combat.get("spatial_position") or {}).get(actor_id) or {})
        # Before the cell moves: the count is read from where the mover stands.
        _record_diagonal_steps(combat, actor_id, event)
        try:
            spatial.apply_move_event(combat, actor_id, event)
        except spatial.SpatialError as exc:
            raise EventBatchError(str(exc)) from exc
        position_changed = previous_position != (combat.get("spatial_position") or {}).get(actor_id)
    else:
        previous_position = int((combat.get("positions") or {}).get(actor_id, 0) or 0)
        delta = position_delta(combat, event)
        combat["positions"][actor_id] = previous_position + delta
        position_changed = delta != 0
    for attached_id, attachment in (combat.get("attachments") or {}).items():
        if isinstance(attachment, dict) and attachment.get("target_id") == actor_id:
            _carry_attached_actor(combat, attached_id, actor_id)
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
    # S0-MM25：rider 的「命中前直线移动 N 尺」事实（GAP-28）。强制位移 / 传送
    # 把这段直线作废；自愿移动按同向直线累加。位置已经在上面落账。
    record_move(combat, actor_id, previous_position, forced=bool(event.get("forced")))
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
    # S0-MM18：本批位移过位置；擒抱的距离规则在整批落完后再量（见
    # `CombatReducerMixin.finalize_batch`）。
    if position_changed:
        snapshot["_positions_moved"] = True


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
    target_id = str(event.get("target_id") or "")
    grappler_id = str(event.get("by") or "")
    if not target_id or not grappler_id or target_id == grappler_id:
        return
    condition = _ctx.conditions_of(snapshot, combat, target_id).get("grappled")
    if not isinstance(condition, dict) or condition.get("source_actor_id") != grappler_id:
        return
    combat.setdefault("grapples", {})[target_id] = {
        "by": grappler_id,
        "dc": int(condition.get("escape_dc") or event.get("dc") or 0),
        "round": int(combat.get("round", 0) or 0),
        "turn_index": int(combat.get("turn_index", 0) or 0),
        "range_ft": int(event.get("range_ft") or DEFAULT_GRAPPLE_RANGE_FT),
    }


def _reduce_attached(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    """S0-MM17：附着者 → 宿主。按附着者记账，一个宿主可以挂多个。"""

    combat = snapshot["ruleset_state"]["combat"]
    attacker_id = str(event.get("actor_id") or "")
    target_id = str(event.get("target_id") or "")
    if not attacker_id or not target_id or attacker_id == target_id:
        return
    conditions = _ctx.conditions_of(snapshot, combat, target_id)
    if {"dead", "defeated"}.intersection(conditions):
        return
    tick = [
        {"dice": str(part.get("dice") or ""), "type": str(part.get("type") or "")}
        for part in event.get("tick") or []
        if isinstance(part, dict)
    ]
    combat.setdefault("attachments", {})[attacker_id] = {
        "target_id": target_id,
        "tick": tick,
        "tick_at": str(event.get("tick_at") or "attacker_turn_start"),
        "detach_movement_ft": int(event.get("detach_movement_ft") or 0),
        "detach_action": bool(event.get("detach_action")),
    }
    _carry_attached_actor(combat, attacker_id, target_id)


def _reduce_detached(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    attachments = combat.get("attachments")
    if not isinstance(attachments, dict):
        return
    attacker_id = str(event.get("actor_id") or "")
    record = attachments.get(attacker_id)
    if isinstance(record, dict):
        target_id = str(event.get("target_id") or "")
        if not target_id or str(record.get("target_id") or "") == target_id:
            attachments.pop(attacker_id, None)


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
        "darkness": bool(event.get("darkness")),
        "spell_ref": str(event.get("spell_ref") or ""),
        "caster_id": str(event.get("caster_id") or ""),
        "concentration": bool(event.get("concentration")),
        "ward_type": str(event.get("ward_type") or ""),
        "owner_id": str(event.get("owner_id") or event.get("caster_id") or ""),
        "beneficiaries": str(event.get("beneficiaries") or "all"),
        "half_cover": bool(event.get("half_cover")),
        # S0-TERRAIN1：这块地面每走一尺多付一尺。移动层读它，结算层不读它
        # （它不产生事件），所以它和 `level` 一样是场地事实而不是结算声明。
        "difficult_terrain": bool(event.get("difficult_terrain")),
        # S0-SP zone_cells S3：原点怎么跟施法者走、每回合是否只结算一次。
        # 缺省 fixed / 0 / False，旧事件的区域与从前逐字一致。
        "anchor": str(event.get("anchor") or "fixed"),
        "self_driven_ft": int(event.get("self_driven_ft", 0) or 0),
        "once_per_turn": bool(event.get("once_per_turn")),
        # S0-SP zone_cells S5（spirit_guardians）：区域内他人速度减半，以及施放
        # 时点名"不受影响"的名单。两者都是随区域生灭的场地事实。
        "speed_halved": bool(event.get("speed_halved")),
        "unaffected": [str(item) for item in event.get("unaffected") or []],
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
    footprint = event.get("origin_footprint")
    if isinstance(footprint, dict):
        zones[zone_id]["origin_footprint"] = {
            "w": int(footprint.get("w", 1) or 1),
            "h": int(footprint.get("h", 1) or 1),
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
    # 墙的哪一侧。不落盘的话区域一入库就丢了正反面——而 `wall_side` 缺失的
    # 含义是"没选定侧"，几何会就此停止外扩，伤害静默地少算一侧。
    if event.get("wall_side"):
        zones[zone_id]["wall_side"] = str(event["wall_side"])
    # S0-GEO15 / GEO6 W2：墙的三个通道事实。只落事件真的带了的键；旧墙事件
    # 没有这三个键，不补写，读取时按 legacy 默认（不挡路、挡视线/光）解释。
    if zones[zone_id]["shape"] == "wall":
        for key in WALL_CHANNEL_FIELDS:
            if isinstance(event.get(key), bool):
                zones[zone_id][key] = event[key]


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
    # 二维棋盘只认 origin_point，一维只认 origin：两种投影各改各的，不
    # 伪造另一个坐标（旧事件只带 origin，走原来那条）。
    if "origin_point" in event:
        point = event["origin_point"]
        if (
            not isinstance(point, dict)
            or point.get("x") is None or point.get("y") is None
        ):
            raise EventBatchError("zone move needs a complete origin_point")
        zone["origin_point"] = {
            "x": float(point["x"]), "y": float(point["y"]),
        }
    else:
        zone["origin"] = int(event["origin"])
    # 移动不重建区域、不刷新时长：只改原点。


def _reduce_zone_settled(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    # 一次结算的记账："这条区域在这个边界上已经结算过这个生物"。丢事件
    # 而不记账会让同一个边界重复结算，所以它必须落盘。
    combat = snapshot["ruleset_state"]["combat"]
    zone = (combat.get("zones") or {}).get(str(event["zone_id"]))
    if not isinstance(zone, dict):
        raise EventBatchError("settled zone does not exist")
    actor_id = str(event["actor_id"])
    round_index = int(event.get("round", 0) or 0)
    # 迁移前的形状只有"这一轮结算过"这一个事实：写它，旧读者（旧存档的
    # 重放、旧快照的兼容读）才不会被新代码悄悄改掉语义。
    zone.setdefault("settled", {})[actor_id] = round_index
    # 边界与回合身份是可选的 v2 字段。带它们的事件把"这一轮"细化成"这个
    # 回合的这一步"，这正是同一轮里第二个回合（Thief's Reflexes）与"进入 +
    # 回合结束"两种触发各自结算的依据。不带它们的老事件只写上面那一行，
    # 不猜一个回合身份出来。
    boundary = str(event.get("boundary") or "")
    turn = str(event.get("turn") or "")
    if boundary and turn:
        log = zone.setdefault("settled_boundaries", {})
        log.setdefault(actor_id, {})[boundary] = turn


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


def _reduce_surface_declared(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    combat = snapshot["ruleset_state"]["combat"]
    target_id = str(event.get("target_id") or "")
    surface = str(event.get("surface") or "")
    if not target_id or surface not in SURFACE_CONTACTS:
        # 畸形事件不能写入未知的表面接触值；fail closed 保持原样。
        return
    surfaces = combat.setdefault("surfaces", {})
    if surface == "none":
        # 撤销就是删键：与掩护、遮蔽同口径，不留墓碑。
        surfaces.pop(target_id, None)
    else:
        surfaces[target_id] = {
            "surface": surface,
            "source": str(event.get("source") or "gm"),
        }


def _reduce_door_changed(
    snapshot: dict[str, Any], event: dict[str, Any], _ctx: ReduceContext,
) -> None:
    """Layer one door's new state over the frozen board.

    The board never changes: it is the start-of-combat snapshot, and a replay
    that rewrote it would depend on the order the GM happened to open doors
    in. What changes is this overlay, keyed by the wall's own identity.
    """

    combat = snapshot["ruleset_state"]["combat"]
    wall_id = str(event.get("wall_id") or "")
    state = str(event.get("state") or "")
    if not wall_id or state not in spatial.DOOR_STATES:
        # 畸形事件不能给出一扇"不存在的门"或一个叫不出的状态；board 就是
        # 冻结输入，忽略它等于那扇门保持原样。
        return
    combat.setdefault("doors", {})[wall_id] = state


SPATIAL_HANDLERS: dict[str, EventHandler] = {
    "dnd2024.movement.granted": _reduce_movement_granted,
    "dnd2024.position.changed": _reduce_position_changed,
    "dnd2024.cover.declared": _reduce_cover_declared,
    "dnd2024.grapple.started": _reduce_grapple_started,
    "dnd2024.attached": _reduce_attached,
    "dnd2024.detached": _reduce_detached,
    "dnd2024.zone.created": _reduce_zone_created,
    "dnd2024.zone.removed": _reduce_zone_removed,
    "dnd2024.zone.moved": _reduce_zone_moved,
    "dnd2024.zone.settled": _reduce_zone_settled,
    "dnd2024.obscurement.declared": _reduce_obscurement_declared,
    "dnd2024.surface.declared": _reduce_surface_declared,
    "dnd2024.door.changed": _reduce_door_changed,
}
