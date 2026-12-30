"""「命中前直线移动 N 尺」：命中型 rider 的移动前提（GAP-28 / S0-MM25）。

SRD 里成篇的冲锋句写的是同一件事：

    "If the target is a Large or smaller creature and the elk moved 20+ feet
     straight toward it immediately before the hit, the target has the Prone
     condition."

在 S0-MM25 之前，`srd_monsters.json` 里这 16 只的 rider 已经导入，但前提被
`_RIDER_SIZE_GATE_RE` 跨过去了——不移动也能击倒。这里补上两半：

* **事实**：``record_move`` 由 `reducer_spatial._reduce_position_changed`
  在位置落账后调用，把本回合行动者的**自愿**移动压成一段「最近同向直线」
  的跑账 `economy["move_run"]`；每回合 economy 重建，强制位移 / 传送把这段
  作废。
* **判定**：``straight_toward_feet`` 与 ``move_requirement_refusal``
  回答「这段直线是不是朝着目标、跑够没有」。格子上用整数叉积 / 点积：目标
  占据的任意一格必须落在运动方向从终点出发的射线上；1D 战场只看终点是否
  在前进方向的前方。缺棋盘 / 缺位置 / 没有跑账一律当作不成立（fail closed）。

口径（"immediately before the hit"）：判定取的是本回合行动者**末尾那段连续
同向直线**的自愿移动。同回合里两段同向移动会累加（10+15=25 达标）；转向就
从新方向重新起算；被推 / 被传送 / 抄起（forced）清空；回合切换时 economy
重建。其间夹着的其它动作不清账——规则要的是"最后一趟跑过来是冲着它跑的"，
不是"中间不许做任何事"。

这个模块是叶子：只依赖 `spatial` 与 `board_terrain.footprint_cells`，不碰
引擎、不碰 rider 渲染。
"""

from __future__ import annotations

from math import gcd
from typing import Any, Mapping

from .board_terrain import footprint_cells
from .primitives import CombatIntentError
from .spatial import SpatialError, is_grid, position_of

#: `requires_move.kind` 的闭集。目前只有一种：朝目标直线移动。
MOVE_REQUIREMENT_KINDS = ("straight_toward",)
MOVE_REQUIREMENT_MIN_FT = 5
MOVE_REQUIREMENT_MAX_FT = 120
#: 前提没成立时 `dnd2024.rider.skipped` 的 reason，与 `size_gate` 并列。
MOVE_GATE_REASON = "move_gate"

__all__ = [
    "MOVE_GATE_REASON",
    "MOVE_REQUIREMENT_KINDS",
    "MOVE_REQUIREMENT_MAX_FT",
    "MOVE_REQUIREMENT_MIN_FT",
    "move_requirement_refusal",
    "record_move",
    "straight_toward_feet",
    "validate_move_requirement",
]


def validate_move_requirement(spec: Any, label: str) -> None:
    """加载期闭集校验：`{"kind": "straight_toward", "min_feet": N}`。"""

    if not isinstance(spec, Mapping) or set(spec) != {"kind", "min_feet"}:
        raise CombatIntentError(f"{label} requires_move is invalid")
    if str(spec.get("kind") or "") not in MOVE_REQUIREMENT_KINDS:
        raise CombatIntentError(f"{label} requires_move kind is invalid")
    feet = spec.get("min_feet")
    if (
        isinstance(feet, bool) or not isinstance(feet, int)
        or not MOVE_REQUIREMENT_MIN_FT <= feet <= MOVE_REQUIREMENT_MAX_FT
    ):
        raise CombatIntentError(f"{label} requires_move min_feet is invalid")


def record_move(
    combat: dict[str, Any], actor_id: str, previous: Any, *, forced: bool = False,
) -> None:
    """在 `position.changed` 落账之后维护本回合行动者的直线移动跑账。

    `economy["move_run"]` 只记最近一段**同向直线**的自愿移动：`dir` 是约化后的
    方向（格子为 `[dx, dy]`，1D 为 ±1），`to` 是这段结束时所在的位置，`feet` 是
    这段的几何尺数（不受困难地形加价影响）。同向接续累加；转向重新起算；强制
    位移 / 传送把整段作废——被推过去不算自己跑过来。每回合 economy 重建，旧回合
    的账自然消失。

    调用方：`reducer_spatial._reduce_position_changed` 是唯一写入者。
    """

    economy = combat.get("economy")
    if not isinstance(economy, dict):
        return
    if str(economy.get("actor_id") or "") != str(actor_id):
        # economy 属于当前行动者；别人回合里的位移不记在它名下。
        return
    if forced:
        economy.pop("move_run", None)
        return
    if is_grid(combat):
        board = combat.get("board") or {}
        if not isinstance(board, Mapping) or "cell_size" not in board:
            economy.pop("move_run", None)
            return
        try:
            current = position_of(combat, actor_id)
        except SpatialError:
            economy.pop("move_run", None)
            return
        origin = previous if isinstance(previous, Mapping) else {}
        dx = int(current.get("x", 0) or 0) - int(origin.get("x", 0) or 0)
        dy = int(current.get("y", 0) or 0) - int(origin.get("y", 0) or 0)
        if not dx and not dy:
            # 零距离事件（如起身的 position.changed）不是移动：不记，也不打断。
            return
        divisor = gcd(abs(dx), abs(dy)) or 1
        direction: Any = [dx // divisor, dy // divisor]
        feet = max(abs(dx), abs(dy)) * int(board["cell_size"])
        here: Any = [int(current.get("x", 0) or 0), int(current.get("y", 0) or 0)]
        began: Any = [int(origin.get("x", 0) or 0), int(origin.get("y", 0) or 0)]
    else:
        positions = combat.get("positions") or {}
        if not isinstance(positions, Mapping):
            return
        current_scalar = int(positions.get(str(actor_id), 0) or 0)
        delta = current_scalar - int(previous or 0)
        if not delta:
            return
        direction = 1 if delta > 0 else -1
        feet = abs(delta)
        here = current_scalar
        began = current_scalar - delta
    run = economy.get("move_run")
    if (
        isinstance(run, dict)
        and run.get("dir") == direction
        and run.get("to") == began
    ):
        run["to"] = here
        run["feet"] = int(run.get("feet") or 0) + feet
    else:
        economy["move_run"] = {"dir": direction, "to": here, "feet": feet}


def straight_toward_feet(
    combat: Mapping[str, Any], actor_id: str, target_id: str,
) -> int:
    """本回合行动者最后一段同向直线移动里，朝着 `target_id` 的那部分尺数。

    0 表示没有可用事实：没动、跑的是别的方向、目标不在射线前方、缺棋盘或坐标。
    """

    economy = combat.get("economy")
    if not isinstance(economy, Mapping):
        return 0
    if str(economy.get("actor_id") or "") != str(actor_id):
        return 0
    run = economy.get("move_run")
    if not isinstance(run, Mapping):
        return 0
    feet = run.get("feet")
    if isinstance(feet, bool) or not isinstance(feet, int) or feet <= 0:
        return 0
    if is_grid(combat):
        direction = run.get("dir")
        end = run.get("to")
        if (
            not isinstance(direction, (list, tuple)) or len(direction) != 2
            or not isinstance(end, (list, tuple)) or len(end) != 2
        ):
            return 0
        try:
            ux, uy = int(direction[0]), int(direction[1])
            ex, ey = int(end[0]), int(end[1])
            target = position_of(combat, target_id)
        except (TypeError, ValueError, SpatialError):
            return 0
        if not ux and not uy:
            return 0
        tx = int(target.get("x", 0) or 0)
        ty = int(target.get("y", 0) or 0)
        footprint = target.get("footprint")
        cells = footprint_cells(
            (tx, ty), footprint if isinstance(footprint, Mapping) else None,
        )
        for cx, cy in cells:
            vx, vy = cx - ex, cy - ey
            # 整数叉积为 0：目标格在运动方向这条线上；点积 > 0：在终点前方。
            if ux * vy - uy * vx == 0 and ux * vx + uy * vy > 0:
                return feet
        return 0
    positions = combat.get("positions")
    if not isinstance(positions, Mapping) or str(target_id) not in positions:
        return 0
    direction_scalar = run.get("dir")
    end_scalar = run.get("to")
    if isinstance(direction_scalar, bool) or direction_scalar not in (-1, 1):
        return 0
    if isinstance(end_scalar, bool) or not isinstance(end_scalar, int):
        return 0
    target_scalar = positions.get(str(target_id))
    if isinstance(target_scalar, bool) or not isinstance(target_scalar, int):
        return 0
    if (target_scalar - end_scalar) * int(direction_scalar) > 0:
        return feet
    return 0


def move_requirement_refusal(
    combat: Mapping[str, Any], actor_id: str, target_id: str, spec: Any,
) -> str | None:
    """`requires_move` 成立返回 None；否则返回 `rider.skipped` 的 reason。"""

    if not isinstance(spec, Mapping) or str(spec.get("kind") or "") != "straight_toward":
        return MOVE_GATE_REASON
    feet = spec.get("min_feet")
    if isinstance(feet, bool) or not isinstance(feet, int) or feet <= 0:
        return MOVE_GATE_REASON
    if straight_toward_feet(combat, actor_id, target_id) >= feet:
        return None
    return MOVE_GATE_REASON
