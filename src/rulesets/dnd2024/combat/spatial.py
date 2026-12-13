"""Square-grid spatial rules for the D&D 2024 combat slice.

This module owns the *board* and *spatial_position* shapes frozen in the
combat-01 contract, plus the pure geometry the intent path needs: Chebyshev
distance, footprint occupancy, straight-line wall blocking, and move checks.
The ruleset never imports the Tactical Scene package; the application service
takes the grid snapshot from the scene and passes it in as an explicit
combat.start input.

Coordinates here are grid cells, never canvas pixels.  Wall segments are kept
in the same cell space so the ruleset stays independent of the scene's pixel
conversion.

Theater combat is untouched: nothing in this module runs unless
``combat.position_mode == "grid"``.
"""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Any, Iterable, Mapping

from .diagonal import FLAT, step_extra_cells

POSITION_MODE_GRID = "grid"
DEFAULT_CELL_SIZE_FT = 5
DISTANCE_METRIC = "dnd2024"
#: The three states an FVTT door can be in (``CONST.WALL_DOOR_STATES``). The
#: words are the normalised form; a board may arrive with the integers.
DOOR_STATES = frozenset({"closed", "open", "locked"})
_DOOR_STATE_BY_CODE = {0: "closed", 1: "open", 2: "locked"}
#: What a wall can be asked to block. ``move`` is a creature walking through,
#: ``sight`` is a line of vision or of effect. They are independent facts:
#: Wall of Force stops the first and not the second, Wall of Thorns the reverse.
WALL_CHANNELS = frozenset({"move", "sight"})
_MAX_FOOTPRINT = 64
_NEIGHBORS = tuple(
    (dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if (dx, dy) != (0, 0)
)


class SpatialError(ValueError):
    """A grid move or board input was refused; ``code`` is stable."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


def is_grid(combat: Mapping[str, Any]) -> bool:
    return str(combat.get("position_mode") or "") == POSITION_MODE_GRID


def _positive_int(value: Any, code: str, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise SpatialError(code, f"{label} must be a positive integer")
    return value


def _cell_int(value: Any, code: str, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise SpatialError(code, f"{label} must be an integer >= {minimum}")
    return value


def _finite(value: Any, code: str, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SpatialError(code, f"{label} must be a finite number")
    return float(value)


def normalize_board(raw: Any) -> dict[str, Any]:
    """Validate the frozen board snapshot and return a normalized copy."""

    if not isinstance(raw, Mapping):
        raise SpatialError("INVALID_BOARD", "board must be an object")
    scene_ref = str(raw.get("id") or "")
    if not scene_ref:
        raise SpatialError("INVALID_BOARD", "board.id must be a scene reference")
    width = _positive_int(raw.get("width"), "INVALID_BOARD", "board.width")
    height = _positive_int(raw.get("height"), "INVALID_BOARD", "board.height")
    cell_size = raw.get("cell_size", DEFAULT_CELL_SIZE_FT)
    cell_size = _positive_int(cell_size, "INVALID_BOARD", "board.cell_size")
    metric = str(raw.get("distance_metric") or DISTANCE_METRIC)
    if metric != DISTANCE_METRIC:
        raise SpatialError(
            "UNSUPPORTED_DISTANCE_METRIC", f"unknown distance metric: {metric}",
        )
    walls_raw = raw.get("walls") or []
    if not isinstance(walls_raw, list):
        raise SpatialError("INVALID_BOARD", "board.walls must be an array")
    walls: list[dict[str, Any]] = []
    for index, wall in enumerate(walls_raw):
        if not isinstance(wall, Mapping):
            raise SpatialError("INVALID_BOARD", f"board.walls[{index}] must be an object")
        walls.append({
            "id": str(wall.get("id") or ""),
            "x0": _finite(wall.get("x0"), "INVALID_BOARD", f"walls[{index}].x0"),
            "y0": _finite(wall.get("y0"), "INVALID_BOARD", f"walls[{index}].y0"),
            "x1": _finite(wall.get("x1"), "INVALID_BOARD", f"walls[{index}].x1"),
            "y1": _finite(wall.get("y1"), "INVALID_BOARD", f"walls[{index}].y1"),
            # A wall that reached the board has already been decided to be a
            # wall: a hand-written board names coordinates only, and the scene
            # route carries every wall the GM placed, blocked or not. So the
            # default is "blocks", which is what those two routes mean; sight
            # is a new fact, and a board that predates it must not have it
            # answered for.
            "blocks_movement": _board_flag(
                wall.get("blocks_movement"),
                f"walls[{index}].blocks_movement", default=True,
            ),
            "blocks_sight": _board_flag(
                wall.get("blocks_sight"),
                f"walls[{index}].blocks_sight", default=False,
            ),
            "door": _board_flag(
                wall.get("door"), f"walls[{index}].door", default=False,
            ),
            "door_state": _board_door_state(
                wall.get("door_state"), f"walls[{index}].door_state",
            ),
        })
    return {
        "id": scene_ref,
        "width": width,
        "height": height,
        "cell_size": cell_size,
        "distance_metric": metric,
        "walls": walls,
        **_scene_revision(raw),
    }


def _scene_revision(raw: Mapping[str, Any]) -> dict[str, int]:
    """The scene slot revision captured at combat.start, when supplied.

    It is optional so old grid batches (and every theater board) replay
    unchanged; the application service uses it as ``expected_revision`` when it
    writes final positions back.  A missing value is never guessed.
    """

    value = raw.get("scene_revision")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return {"scene_revision": value}
    return {}


def _board_flag(value: Any, path: str, *, default: bool) -> bool:
    """One board boolean, or the default its contract implies.

    ``None`` is "the board predates this field", not "false": a hand-written
    board and one built by the scene route mean different things by omission,
    which is why the caller names the default instead of this function picking
    a safe-sounding one.
    """

    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise SpatialError("INVALID_BOARD", f"board.{path} must be a boolean")


def _board_door_state(value: Any, path: str) -> str:
    """Normalise a door state to ``closed`` / ``open`` / ``locked``.

    The integers are FVTT's ``CONST.WALL_DOOR_STATES``; a board may already
    speak the words. An unknown state is refused rather than defaulted: it
    decides whether the party can walk through a door, and guessing there is
    the difference between a locked door and an open one.
    """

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


def normalize_position(raw: Any, board: Mapping[str, Any]) -> dict[str, Any]:
    """Validate one ``{x, y, footprint}`` entry and prove it fits the board."""

    if not isinstance(raw, Mapping):
        raise SpatialError("INVALID_POSITION", "spatial position must be an object")
    x = _cell_int(raw.get("x"), "INVALID_POSITION", "spatial position x")
    y = _cell_int(raw.get("y"), "INVALID_POSITION", "spatial position y")
    footprint_raw = raw.get("footprint") or {}
    if not isinstance(footprint_raw, Mapping):
        raise SpatialError("INVALID_POSITION", "footprint must be an object")
    w = _positive_int(footprint_raw.get("w", 1), "INVALID_POSITION", "footprint.w")
    h = _positive_int(footprint_raw.get("h", 1), "INVALID_POSITION", "footprint.h")
    if w > _MAX_FOOTPRINT or h > _MAX_FOOTPRINT:
        raise SpatialError("INVALID_POSITION", "footprint is too large")
    position = {"x": x, "y": y, "footprint": {"w": w, "h": h}}
    if not fits_board(board, position):
        raise SpatialError("POSITION_OUT_OF_BOARD", "token does not fit inside the board")
    return position


def normalize_positions(
    raw: Any, board: Mapping[str, Any], *, share: frozenset[str] = frozenset(),
) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, Mapping) or not raw:
        raise SpatialError(
            "GRID_START_POSITIONS_REQUIRED",
            "grid combat needs an initial spatial position for every actor",
        )
    result: dict[str, dict[str, Any]] = {}
    for actor_id, value in raw.items():
        actor = str(actor_id or "")
        if not actor:
            raise SpatialError("INVALID_POSITION", "spatial position actor id is empty")
        result[actor] = normalize_position(value, board)
    _reject_overlaps(result, "GRID_START_OVERLAP", share)
    return result


def fits_board(board: Mapping[str, Any], position: Mapping[str, Any]) -> bool:
    footprint = position.get("footprint") or {}
    width = int(footprint.get("w", 1) or 1)
    height = int(footprint.get("h", 1) or 1)
    x = int(position.get("x", 0) or 0)
    y = int(position.get("y", 0) or 0)
    return (
        x >= 0 and y >= 0
        and x + width <= int(board["width"])
        and y + height <= int(board["height"])
    )


#: 体型占几格。2024 规则里 Tiny/Small/Medium 都是一个 5 尺格，Large 2×2，
#: Huge 3×3，Gargantuan 4×4。这是 token 的几何事实，也是区域判定的右操作数：
#: "这只单位在不在区域内"问的是形状与**它自己的底座**有没有正面积相交
#: （S0-GEO2 D4），所以这里算出来的 w/h 会一路走到 `area_intersects_position`。
#: 在 S0-GEO2 之前，区域投影读的是"哪些格被覆盖"，与体型无关；现在有关了。
_SIZE_FOOTPRINT = {
    "tiny": 1, "small": 1, "medium": 1,
    "large": 2, "huge": 3, "gargantuan": 4,
}


def footprint_for_size(size: str) -> dict[str, int]:
    """The grid footprint a creature of this size occupies.

    未知体型按 1 格处理：读不出体型不该让一只怪凭空变成 4×4 的巨人。
    """

    side = _SIZE_FOOTPRINT.get(str(size or "").strip().lower(), 1)
    return {"w": side, "h": side}


def occupied_cells(position: Mapping[str, Any]) -> set[tuple[int, int]]:
    footprint = position.get("footprint") or {}
    width = int(footprint.get("w", 1) or 1)
    height = int(footprint.get("h", 1) or 1)
    x = int(position.get("x", 0) or 0)
    y = int(position.get("y", 0) or 0)
    return {
        (x + dx, y + dy) for dx in range(width) for dy in range(height)
    }


def _reject_overlaps(
    positions: Mapping[str, Mapping[str, Any]], code: str,
    share: frozenset[str] = frozenset(),
) -> None:
    """Two tokens may only share a cell when one of them is a swarm.

    开局的坐标同样是"占据"的一部分：群体和生物同格开局是合法的（它本来就能站在
    别人身上），而 `combat.started` 的重放会走同一条检查，所以豁免必须在这里，
    不能只在移动入口。
    """

    claimed: dict[tuple[int, int], str] = {}
    for actor_id in sorted(positions):
        for cell in occupied_cells(positions[actor_id]):
            other = claimed.get(cell)
            if other is not None and actor_id not in share and other not in share:
                raise SpatialError(
                    code, f"{other} and {actor_id} occupy the same cell {cell}",
                )
            claimed.setdefault(cell, actor_id)


def chebyshev(first: Mapping[str, Any], second: Mapping[str, Any]) -> int:
    return max(
        abs(int(first.get("x", 0) or 0) - int(second.get("x", 0) or 0)),
        abs(int(first.get("y", 0) or 0) - int(second.get("y", 0) or 0)),
    )


def distance_ft(
    board: Mapping[str, Any], first: Mapping[str, Any], second: Mapping[str, Any],
) -> int:
    """D&D 2024 square grid: every cell step, diagonals included, is 5 feet."""

    return chebyshev(first, second) * int(board["cell_size"])


def position_of(combat: Mapping[str, Any], actor_id: str) -> dict[str, Any]:
    positions = combat.get("spatial_position") or {}
    position = positions.get(str(actor_id)) if isinstance(positions, Mapping) else None
    if not isinstance(position, Mapping):
        raise SpatialError(
            "MISSING_SPATIAL_POSITION",
            f"grid actor has no spatial position: {actor_id}",
        )
    return dict(position)


def distance_between(combat: Mapping[str, Any], first: str, second: str) -> int:
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "cell_size" not in board:
        raise SpatialError("INVALID_BOARD", "grid combat has no board")
    return distance_ft(board, position_of(combat, first), position_of(combat, second))


def distance_to_cell(combat: Mapping[str, Any], actor_id: str, cell: Mapping[str, Any]) -> int:
    board = combat.get("board") or {}
    return distance_ft(board, position_of(combat, actor_id), cell)


def position_delta(combat: Mapping[str, Any], event: Mapping[str, Any]) -> int:
    """How far one ``dnd2024.position.changed`` event moves its actor, signed.

    A forced move says "N feet away from that actor"; turning that into a number
    needs positions, so the sentence lives here rather than in a caller.  Theater
    is one-dimensional (a sign); the grid never reads this -- it reads cells.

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
) -> bool:
    """Whether the segment between two anchors is blocked, on one channel.

    ``channel`` is which crossing is being asked about -- ``"move"`` for a
    creature walking, ``"sight"`` for a line of vision or of effect. It is
    required rather than defaulted because the two answers are independent
    facts: an invisible Wall of Force stops movement and not sight, a Wall of
    Thorns the other way round, and a caller that forgot to say which one it
    meant would silently get an answer about the wrong one.

    ``doors`` is the in-combat overlay (``combat["doors"]``): the GM opens a
    door mid-fight, and the board itself is the frozen start-of-combat
    snapshot. State is allowed to stack on the board; geometry is not, so the
    overlay maps a wall id to a state and nothing else.

    An open door blocks neither. FVTT sets every restriction of a door to
    "none" while it is open; that is a fact about the door, not a fifth
    channel, so it is answered here once instead of in each caller.
    """

    return first_blocking_wall(
        board, start, end, channel=channel, doors=doors,
    ) is not None


def first_blocking_wall(
    board: Mapping[str, Any], start: Mapping[str, Any], end: Mapping[str, Any],
    *, channel: str, doors: Mapping[str, Any] | None = None,
) -> Mapping[str, Any] | None:
    """The wall on this segment that blocks the channel, or ``None``.

    The wall itself, not a boolean, because the callers usually have a second
    question about *which* one: cover names it in its sources, and a refusal
    reads differently when it can point at the obstacle.  A segment can cross
    several walls; the first in board order is the one reported, which is
    enough for both of those uses and keeps the answer independent of the
    order walls were saved in.
    """

    ax, ay = _anchor(start)
    bx, by = _anchor(end)
    overrides = _normalised_doors(doors)
    for wall in board.get("walls") or []:
        if not _blocks_on_channel(wall, channel, overrides):
            continue
        if _segments_cross(
            ax, ay, bx, by,
            float(wall["x0"]), float(wall["y0"]), float(wall["x1"]), float(wall["y1"]),
        ):
            return wall
    return None


def door_overrides(combat: Mapping[str, Any]) -> dict[str, str]:
    """The door states changed during this combat, keyed by wall id.

    Only states the rules can name survive: a malformed entry is dropped
    rather than guessed, which leaves the board's own state in force.
    """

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
        # 缺省 true：能进 board 的两条路径（手写坐标、场景装配）在到达这里
        # 之前都已判定过「这是一堵挡路的墙」。
        return bool(wall.get("blocks_movement", True))
    return bool(wall.get("blocks_sight", False))


def move_cost_ft(
    combat: Mapping[str, Any], actor_id: str, target: Mapping[str, Any],
) -> int:
    board = combat.get("board") or {}
    return distance_ft(board, position_of(combat, actor_id), target)


def _intent_swarm_ids(payload: Mapping[str, Any]) -> frozenset[str]:
    """swarm 档案 id，从 `combat.start` 的意图里取（此时 combat 还不存在）。"""

    found: set[str] = set()
    for enemy in payload.get("enemies") or []:
        if not isinstance(enemy, Mapping):
            continue
        traits = enemy.get("traits") or []
        if not isinstance(traits, list):
            continue
        if _declares_swarm(traits):
            found.add(f"enemy:{enemy.get('id')}")
    return frozenset(found)


def _declares_swarm(traits: Any) -> bool:
    if not isinstance(traits, list):
        return False
    return any(
        isinstance(row, Mapping) and str(row.get("id") or "") == "swarm"
        for row in traits
    )


def swarm_actor_ids(combat: Mapping[str, Any]) -> frozenset[str]:
    """Actors whose stat block declares the ``swarm`` trait.

    这里重复了一遍 ``primitives.trait_ids`` 的判定，是**故意的**：spatial 是叶子
    模块，整个文件不 import 任何带业务依赖的战斗模块（否则 move/占据与 reducer 会成环）。
    ``diagonal`` 是唯一的例外，因为它是零导入的纯算术，不构成环。
    重复的是三行谓词，不是规则。
    """

    enemies = combat.get("enemies") or {}
    if not isinstance(enemies, Mapping):
        return frozenset()
    return frozenset(
        f"enemy:{enemy_id}"
        for enemy_id, enemy in enemies.items()
        if isinstance(enemy, Mapping) and _declares_swarm(enemy.get("traits"))
    )


def check_move(
    combat: Mapping[str, Any], actor_id: str, payload: Mapping[str, Any],
    *, budget_ft: int, approach_sources: Iterable[str] = (),
    toward_targets: Iterable[str] | None = None,
    charge_ft: int | None = None, extra_ft: int = 0,
) -> int:
    """Validate one grid move and return its cost in feet.

    ``payload`` is the move intent.  Reading it here (rather than in the
    combat package hotspots) keeps the new ``target_cell`` field in one owner.

    ``extra_ft`` is what the ground adds on top of the distance (difficult
    terrain).  It is a parameter rather than a lookup because this module is a
    leaf and knows nothing about zones; the caller that owns the board's facts
    computes it.  A declared ``charge_ft`` (a jump, an action that buys
    distance) does not pay it: the price belongs to feet the mover walked.
    """

    target = require_target_cell(payload)
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "cell_size" not in board:
        raise SpatialError("INVALID_BOARD", "grid combat has no board")
    start = position_of(combat, actor_id)
    target = normalize_position({**target, "footprint": start.get("footprint")}, board)
    if chebyshev(start, target) == 0:
        raise SpatialError("GRID_MOVE_NO_DISTANCE", "target cell is the current cell")
    positions = combat.get("spatial_position") or {}
    # S0-MM10C：群体可以与他人共享格子，而且**双向**——它走进别人的格子、
    # 别人走进它的格子都成立。原文是 "occupy another creature's space and vice
    # versa"，所以两条都要放行，只放一条等于只读了一半。
    sharing = swarm_actor_ids(combat)
    mover_shares_space = str(actor_id) in sharing
    claimed: dict[tuple[int, int], str] = {}
    for other_id, other in positions.items():
        if str(other_id) == str(actor_id) or not isinstance(other, Mapping):
            continue
        if str(other_id) in sharing:
            continue
        for cell in occupied_cells(other):
            claimed[cell] = str(other_id)
    for cell in occupied_cells(target):
        if cell in claimed and not mover_shares_space:
            raise SpatialError(
                "GRID_MOVE_CELL_OCCUPIED",
                f"target cell {cell} is occupied by {claimed[cell]}",
            )
    if wall_blocks(
        board, start, target, channel="move", doors=door_overrides(combat),
    ):
        raise SpatialError("GRID_MOVE_BLOCKED_BY_WALL", "a wall blocks this move")
    cost = move_cost_ft(combat, actor_id, target)
    # S0-MM9C：一段位移可以"走 30 尺只扣 10 尺"。`charge_ft` 是实际扣费，
    # 几何照旧按真实距离算（借机攻击、穿墙都用真实距离）。
    charged = cost if charge_ft is None else int(charge_ft)
    if charge_ft is None:
        # S0-TERRAIN1：地面的代价只加在"走"出来的距离上，声明了扣费的那类
        # 位移（跳跃）不经过地面，就不该被泥地加价。
        charged += max(0, int(extra_ft or 0))
    if charged > max(0, int(budget_ft or 0)):
        raise SpatialError(
            "GRID_MOVE_EXCEEDS_SPEED",
            f"movement costs {charged} feet but only {budget_ft} remain",
        )
    for source_id in approach_sources:
        source = str(source_id or "")
        if not source or source not in positions:
            continue
        before = distance_between(combat, actor_id, source)
        after = distance_ft(board, target, positions[source])
        if after < before:
            raise SpatialError(
                "GRID_MOVE_CANNOT_APPROACH",
                "a frightened creature cannot move closer to the source of its fear",
            )
    if toward_targets is not None:
        approached = False
        for target_id in toward_targets:
            tid = str(target_id or "")
            if not tid or tid not in positions:
                continue
            before = distance_between(combat, actor_id, tid)
            after = distance_ft(board, target, positions[tid])
            if after < before:
                approached = True
                break
        if not approached:
            raise SpatialError(
                "GRID_MOVE_MUST_APPROACH_TARGET",
                "this move must bring the creature closer to a hostile target",
            )
    return cost


def require_target_cell(payload: Mapping[str, Any]) -> dict[str, int]:
    if not isinstance(payload, Mapping):
        raise SpatialError("GRID_MOVE_SHAPE", "move intent must be an object")
    if "distance" in payload:
        raise SpatialError(
            "GRID_MOVE_SHAPE", "grid moves use target_cell, not distance",
        )
    raw = payload.get("target_cell")
    if not isinstance(raw, Mapping):
        raise SpatialError("GRID_MOVE_TARGET_REQUIRED", "grid move needs target_cell")
    return {
        "x": _cell_int(raw.get("x"), "GRID_MOVE_SHAPE", "target_cell.x"),
        "y": _cell_int(raw.get("y"), "GRID_MOVE_SHAPE", "target_cell.y"),
    }


def has_start_input(payload: Mapping[str, Any]) -> bool:
    return isinstance(payload, Mapping) and (
        "board" in payload or "spatial_positions" in payload
    )


def start_input(
    payload: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]] | None:
    """Read the explicit combat.start board input.  No board means theater."""

    if not has_start_input(payload):
        return None
    if "board" not in payload:
        raise SpatialError("INVALID_BOARD", "spatial_positions requires board")
    board = normalize_board(payload.get("board"))
    positions = normalize_positions(
        payload.get("spatial_positions"), board, share=_intent_swarm_ids(payload),
    )
    return board, positions


def validate_start_input(payload: Mapping[str, Any]) -> None:
    start_input(payload)


def view(combat: Mapping[str, Any]) -> dict[str, Any]:
    """The grid portion of one gameplay view (board + one authority per actor)."""

    board = combat.get("board")
    overrides = door_overrides(combat)
    projected = dict(board) if isinstance(board, Mapping) else None
    if projected is not None and overrides:
        # The projection answers with the state in force, not the frozen one:
        # a GM who opened the door must not read "closed" off the board next
        # to the combat that records the change. Only the walls the overlay
        # actually names are rewritten, so every other wall keeps its shape.
        projected["walls"] = [
            {**wall, "door_state": _effective_door_state(wall, overrides)}
            if str(wall.get("id") or "") in overrides else wall
            for wall in projected.get("walls") or []
        ]
    positions = combat.get("spatial_position") or {}
    return {
        "board": projected,
        "spatial_position": {
            str(actor): dict(value)
            for actor, value in positions.items()
            if isinstance(value, Mapping)
        },
    }


def actor_view(combat: Mapping[str, Any], actor_id: str) -> dict[str, Any]:
    positions = combat.get("spatial_position") or {}
    current = positions.get(str(actor_id)) if isinstance(positions, Mapping) else None
    return {
        "spatial_position": dict(current) if isinstance(current, Mapping) else None,
        "position_authority": "combat",
    }


def apply_started(combat: dict[str, Any], event: Mapping[str, Any]) -> None:
    """Land a grid ``combat.started`` event on a freshly built combat dict.

    A grid start without a complete initial position for every participant is
    refused: replay must never invent a two-dimensional coordinate.
    """

    board = normalize_board(event.get("board"))
    positions = normalize_positions(
        event.get("spatial_position"), board, share=swarm_actor_ids(combat),
    )
    initiative = [str(actor) for actor in combat.get("initiative") or []]
    missing = sorted(actor for actor in initiative if actor not in positions)
    if missing:
        raise SpatialError(
            "GRID_START_MISSING_POSITION",
            "grid combat.started lacks spatial position for: " + ", ".join(missing),
        )
    combat["board"] = board
    combat["spatial_position"] = {actor: positions[actor] for actor in initiative}


def apply_move_event(
    combat: Mapping[str, Any], actor_id: str, event: Mapping[str, Any],
) -> None:
    """Apply one ``dnd2024.position.changed`` spatial delta during replay.

    Cost accounting stays in the reducer's single movement path; this only
    moves the authoritative cell.  A grid event carries either an explicit
    ``target_cell`` (ordinary move and teleport) or the forced-move sentence
    ``feet`` + ``away_from``, which is turned into a cell here.  Anything else
    fails closed so an old event never invents a two-dimensional coordinate.
    """

    cell = event.get("target_cell")
    if not isinstance(cell, Mapping):
        cell = forced_target_cell(combat, actor_id, event)
    if isinstance(cell, Mapping):
        current = (combat.get("spatial_position") or {}).get(actor_id)
        if not isinstance(current, Mapping):
            raise SpatialError(
                "MISSING_SPATIAL_POSITION",
                f"grid actor has no spatial position: {actor_id}",
            )
        combat.setdefault("spatial_position", {})[actor_id] = normalize_position(
            {
                "x": cell.get("x"), "y": cell.get("y"),
                "footprint": current.get("footprint"),
            },
            combat.get("board") or {},
        )
        return
    if int(event.get("distance") or 0) or event.get("feet"):
        raise SpatialError("GRID_MOVE_SHAPE", "grid movement must carry target_cell")


def moved_diagonal_steps(
    combat: Mapping[str, Any], actor_id: str, event: Mapping[str, Any],
) -> int:
    """How many diagonal steps one position event crosses.

    Read off the event's cells rather than off its price, so it stays correct
    when the move was quoted by an earlier intent — an opportunity-attack window
    splits one move into two, and the second half must still advance the turn's
    parity.  An event that names no cell (a forced move written as "N feet away
    from that actor") crosses no *chosen* diagonal: ``forced_target_cell`` picks
    one, and charging the variant for a push would be inventing a cost.
    """

    cell = event.get("target_cell")
    current = (combat.get("spatial_position") or {}).get(str(actor_id))
    if not isinstance(cell, Mapping) or not isinstance(current, Mapping):
        return 0
    return min(
        abs(int(cell.get("x", 0) or 0) - int(current.get("x", 0) or 0)),
        abs(int(cell.get("y", 0) or 0) - int(current.get("y", 0) or 0)),
    )


def _sign(value: int) -> int:
    return (value > 0) - (value < 0)


def _occupied_by_other(
    combat: Mapping[str, Any], actor_id: str, candidate: Mapping[str, Any],
) -> bool:
    sharing = swarm_actor_ids(combat)
    if str(actor_id) in sharing:
        # 群体走到哪都不被占格拦住：推挤、传送、寻路读的是同一条判定。
        return False
    claimed: set[tuple[int, int]] = set()
    for other_id, other in (combat.get("spatial_position") or {}).items():
        if str(other_id) == str(actor_id) or not isinstance(other, Mapping):
            continue
        if str(other_id) in sharing:
            continue
        for cell in occupied_cells(other):
            claimed.add(cell)
    return bool(claimed & occupied_cells(candidate))


def forced_target_cell(
    combat: Mapping[str, Any], actor_id: str, event: Mapping[str, Any],
) -> dict[str, int] | None:
    """Where a grid forced move lands, described as ``feet`` away from a source.

    Push riders say "N feet away from that creature" and never name a cell; the
    direction is the sign of the anchor delta and diagonal pushes are legal.
    The creature advances one cell at a time and stops before the first step
    that would leave the board, enter an occupied cell or cross a wall, so a
    push never tunnels through an obstacle.  ``None`` means the event is not a
    forced move, and the caller must fail closed.
    """

    feet = event.get("feet")
    away_from = str(event.get("away_from") or "")
    if isinstance(feet, bool) or not isinstance(feet, int) or feet <= 0 or not away_from:
        return None
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "cell_size" not in board:
        raise SpatialError("INVALID_BOARD", "grid combat has no board")
    current = position_of(combat, actor_id)
    source = position_of(combat, away_from)
    dx = int(current.get("x", 0) or 0) - int(source.get("x", 0) or 0)
    dy = int(current.get("y", 0) or 0) - int(source.get("y", 0) or 0)
    if dx == 0 and dy == 0:
        raise SpatialError(
            "GRID_FORCED_NO_DIRECTION",
            "a forced move needs a direction away from its source",
        )
    cell_size = int(board["cell_size"])
    steps = int(feet) // cell_size
    if steps <= 0:
        # A push shorter than one cell still displaces one whole cell.
        steps = 1
    sx, sy = _sign(dx), _sign(dy)
    footprint = deepcopy(current.get("footprint") or {"w": 1, "h": 1})
    origin_x = int(current.get("x", 0) or 0)
    origin_y = int(current.get("y", 0) or 0)
    target = {"x": origin_x, "y": origin_y}
    doors = door_overrides(combat)
    for step in range(1, steps + 1):
        candidate = {
            "x": origin_x + sx * step,
            "y": origin_y + sy * step,
            "footprint": footprint,
        }
        if not fits_board(board, candidate):
            break
        if _occupied_by_other(combat, actor_id, candidate):
            break
        if wall_blocks(
            board, current, candidate, channel="move", doors=doors,
        ):
            break
        target = {"x": candidate["x"], "y": candidate["y"]}
    return target


def teleport_target_cell(
    combat: Mapping[str, Any], actor_id: str, payload: Mapping[str, Any],
    *, range_ft: int,
) -> dict[str, int]:
    """Validate a grid ``target_cell`` teleport: in range, free, in the board.

    Teleportation is not movement: it ignores walls and spends no movement, but
    it still may not land on another creature or outside the board.
    """

    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "cell_size" not in board:
        raise SpatialError("INVALID_BOARD", "grid combat has no board")
    raw = require_target_cell(payload)
    start = position_of(combat, actor_id)
    target = normalize_position({**raw, "footprint": start.get("footprint")}, board)
    if chebyshev(start, target) == 0:
        raise SpatialError(
            "GRID_TELEPORT_NO_DISTANCE", "teleport target is the current cell",
        )
    if distance_ft(board, start, target) > int(range_ft or 0):
        raise SpatialError(
            "GRID_TELEPORT_OUT_OF_RANGE",
            f"teleport target is {distance_ft(board, start, target)} feet away, "
            f"range is {range_ft}",
        )
    if _occupied_by_other(combat, actor_id, target):
        raise SpatialError(
            "GRID_TELEPORT_CELL_OCCUPIED", "another creature occupies that cell",
        )
    return {"x": target["x"], "y": target["y"]}


def automatic_move_target(
    combat: Mapping[str, Any], actor_id: str, target_id: str, budget_ft: int,
    *, diagonal_mode: str = FLAT, diagonal_taken: int = 0,
    goal_ft: int | None = None,
) -> dict[str, int] | None:
    """A greedy grid step toward ``target_id`` the budget can actually pay for.

    One step per iteration, always reducing Chebyshev distance, never entering
    an occupied cell or crossing a wall.  ``None`` means no legal step exists
    (or no affordable one), and the automatic ladder falls back to its next
    choice.

    Each step is charged **its own** price, so a step that does not fit stops
    the walk instead of being taken and refused later.  The old shape — "as many
    steps as ``budget // cell_size``" — silently assumed every step costs one
    cell, which stopped being true the moment diagonals could cost two.

    ``budget_ft`` is the purse and ``goal_ft`` is the geometry.  They are two
    different numbers and must not be collapsed: a caller that wants "close
    5 feet" passes ``goal_ft=5`` with its whole remaining movement as the purse,
    because a diagonal step that closes 5 may cost 10.  Passing the geometry as
    the purse instead spends the gap as if it were money, which is how a
    surcharged step stops being affordable at all.  Without ``goal_ft`` the
    purse alone bounds the walk, which is what the price tests want.
    """

    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "cell_size" not in board:
        return None
    cell_size = max(1, int(board.get("cell_size") or 1))
    max_steps = int(budget_ft or 0) // cell_size
    if goal_ft is not None:
        max_steps = min(max_steps, int(goal_ft or 0) // cell_size)
    if max_steps <= 0:
        return None
    try:
        current = position_of(combat, actor_id)
        goal = position_of(combat, target_id)
    except SpatialError:
        return None
    start = {"x": int(current.get("x", 0) or 0), "y": int(current.get("y", 0) or 0)}
    best = start
    footprint = current.get("footprint") or {"w": 1, "h": 1}
    remaining = int(budget_ft or 0)
    diagonals = 0
    for _ in range(max_steps):
        step = _greedy_step(combat, actor_id, board, best, goal, footprint)
        if step is None:
            break
        diagonal_step = step["x"] != best["x"] and step["y"] != best["y"]
        price = cell_size
        if diagonal_step:
            price += step_extra_cells(diagonal_mode, diagonal_taken + diagonals) * cell_size
        if price > remaining:
            break
        remaining -= price
        if diagonal_step:
            diagonals += 1
        best = step
        if chebyshev(best, goal) == 0:
            break
    if best == start:
        return None
    if wall_blocks(
        board, {**start, "footprint": footprint}, {**best, "footprint": footprint},
        channel="move", doors=door_overrides(combat),
    ):
        # The grid move validator checks the straight start -> target segment;
        # a stepwise path that crosses a wall end-to-end is not a legal move.
        return None
    return {"x": best["x"], "y": best["y"]}


def _greedy_step(
    combat: Mapping[str, Any], actor_id: str, board: Mapping[str, Any],
    current: Mapping[str, Any], goal: Mapping[str, Any], footprint: Any,
) -> dict[str, int] | None:
    here = chebyshev(current, goal)
    doors = door_overrides(combat)
    options: list[tuple[int, int, int, int, dict[str, int]]] = []
    for dx, dy in _NEIGHBORS:
        cell = {
            "x": int(current.get("x", 0) or 0) + dx,
            "y": int(current.get("y", 0) or 0) + dy,
            "footprint": footprint,
        }
        distance = chebyshev(cell, goal)
        if distance >= here:
            continue
        if not fits_board(board, cell):
            continue
        if _occupied_by_other(combat, actor_id, cell):
            continue
        if wall_blocks(
            board, current, cell, channel="move", doors=doors,
        ):
            continue
        # Prefer straight over diagonal, then a stable ordering.
        options.append((distance, abs(dx) + abs(dy), dx, dy, {
            "x": cell["x"], "y": cell["y"],
        }))
    if not options:
        return None
    options.sort(key=lambda item: (item[0], item[1], item[2], item[3]))
    return options[0][4]


def guard_automatic_intent(
    candidate: Mapping[str, Any] | None, combat: Mapping[str, Any],
) -> Mapping[str, Any] | None:
    """Refuse a grid move that carries only a theater distance.

    The grid automatic ladder emits ``target_cell`` moves through
    :func:`automatic_move_target`; an intent still shaped for the one-dimensional
    map cannot be validated by any grid rule and would roll the whole batch
    back, so it ends its turn instead.
    """

    if (
        isinstance(candidate, Mapping)
        and str(candidate.get("type") or "") == "move"
        and is_grid(combat)
        and not isinstance(candidate.get("target_cell"), Mapping)
    ):
        guarded = {
            key: value for key, value in candidate.items() if key != "distance"
        }
        guarded["type"] = "end_turn"
        guarded["intent_id"] = f"{guarded.get('intent_id')}:grid-end"
        return guarded
    return candidate

# --- areas of effect -------------------------------------------------------
#
# 本步只实现轴对齐的四种形状。锥与线需要「旋转多边形 ∩ 单位」（S0-GEO1 D2），
# 留到步 3：现在没有任何一条已实现的区域法术用到它们，先造只会得到没人跑的
# 分支，而且很容易让「任意角」悄悄退化成 8 方向查表。
#
# S0-GEO2 D4/D5：被影响的是**单位**，不是格。问的是「形状与这个 token 的底座
# 有没有正面积相交」，没有覆盖率门槛，也没有格枚举。格只是底座的度量单位
# （footprint 以格计），不是被判断的对象。

AREA_SHAPES_IMPLEMENTED = frozenset({
    "sphere", "cube", "cylinder", "emanation", "cone", "line", "wall",
})
#: 墙的哪一侧。几何把走向 ``u`` 的法向 ``n = (-uy, ux)`` 当 ``right``——
#: 网格坐标 y 向下，于是 ``direction_deg = 0`` 时 ``n`` 指南，正是"沿走向前进
#: 时的右手边"。``left`` 取 ``-n``。这条约定必须与用例逐字对齐：翻一次手性，
#: 一半的墙会把伤害打到背对施法者的那一侧，而场上没有任何提示。
WALL_SIDES = frozenset({"left", "right"})
#: 只挡「零面积相切」，不是阈值：0.01 ft² 的擦碰照样算命中（D5）。
_AREA_TOUCH_EPSILON_FT2 = 1e-6
#: 锥的半角：2024 原文「截面上任意一点的直径等于该点到源点的距离」，
#: 于是半宽 = 距离/2，半角 = atan(0.5) ≈ 26.57°（总角约 53°）。
#: 不是 45°：45° 会让 15 尺锥从 6 格变成 10 格以上。
CONE_HALF_ANGLE = math.atan(0.5)


def anchor_point(position: Mapping[str, Any]) -> dict[str, float]:
    """A token's footprint centre, in cells. Grid intersections are integers."""

    x, y = _anchor(position)
    return {"x": x, "y": y}


def point_as_position(point: Mapping[str, Any]) -> dict[str, float]:
    """A free-standing point (a cell centre) in the shape wall queries take.

    Wall queries are fed ``spatial_position`` entries -- a cell index plus a
    footprint, whose anchor is *the footprint's centre*.  An area origin is
    already a centre, so it is wrapped as a 1x1 footprint sitting half a cell
    back from itself.  The half cell is why this helper exists: written by hand
    at a call site, a ray quietly starts half a cell off, and no test that only
    ever uses a 1x1 token centred on the line would notice.
    """

    return {"x": float(point["x"]) - 0.5, "y": float(point["y"]) - 0.5}


#: Fields that describe an area's shape.  A zone keeps them flat (that is what
#: `zone.created` carries and what the reducer stores); the geometry reads them
#: off one mapping.  Keeping the list here means "which fields make an area an
#: area" has a single answer -- a field missing from it is a zone that silently
#: changes shape between the event that created it and the query that reads it.
AREA_GEOMETRY_KEYS = (
    "shape", "size_ft", "length_ft", "width_ft", "origin_mode", "direction_deg",
    # S0-GEO6：墙的哪一侧。它是墙的形状事实（一堵墙只有一面热），不是结算
    # 参数，所以与走向同层。带 ``wall_`` 前缀是因为 ``side`` 在这个仓库里已经
    # 属于阵营（``actor["side"]`` / `catalog` 的 ``"actor"|"target"``）——同名
    # 会让读的人以为 ``zone["side"]`` 是"这堵墙属于哪一边"。
    "wall_side",
)


def area_geometry(zone: Mapping[str, Any]) -> dict[str, Any]:
    """The shape fields of a stored zone, as the mapping geometry expects."""

    return {
        key: zone[key] for key in AREA_GEOMETRY_KEYS if zone.get(key) is not None
    }


def area_intersects_position(
    board: Mapping[str, Any], area: Mapping[str, Any],
    position: Mapping[str, Any],
) -> bool:
    """Whether the area overlaps this token's footprint with positive area.

    The judged object is the unit (S0-GEO2 D4): a 3x3 creature is one 15x15 ft
    rectangle, not nine separate "is this cell covered" questions.  Any positive
    overlap counts (D5) -- ``_AREA_TOUCH_EPSILON_FT2`` only keeps a template that
    merely touches the footprint edge out; it is not a coverage threshold.

    ``origin_point`` may be any point, not necessarily a grid intersection:
    where the template was put is input, not a rule (D8).  ``cube`` is still
    centred on that point -- 2024 PHB puts a cube's origin on one of its faces,
    which needs the direction field the reserved shapes bring.
    """

    shape = str(area.get("shape") or "sphere")
    if shape not in AREA_SHAPES_IMPLEMENTED:
        raise SpatialError("AREA_SHAPE_UNKNOWN", f"unknown area shape: {shape}")
    cell = int(board.get("cell_size") or DEFAULT_CELL_SIZE_FT)
    if cell <= 0:
        raise SpatialError("INVALID_BOARD", "board.cell_size must be positive")
    # 线与墙的尺寸是长度不是半径/边长：它们有自己的两个参数。
    size = int(
        (area.get("length_ft") if shape in {"line", "wall"} else area.get("size_ft")) or 0
    )
    if size <= 0:
        raise SpatialError("INVALID_AREA", f"area {shape} needs a positive size")
    raw_origin = area.get("origin_point")
    if (
        not isinstance(raw_origin, Mapping)
        or raw_origin.get("x") is None
        or raw_origin.get("y") is None
    ):
        raise SpatialError("MISSING_AREA_ORIGIN", "grid area needs origin_point")

    ox = float(raw_origin["x"]) * cell
    oy = float(raw_origin["y"]) * cell
    x0, y0, x1, y1 = _footprint_rect(position, cell)
    if shape == "cube" and str(area.get("origin_mode") or "center") == "face":
        # 贴面立方（"originating from you"）：源点在施法者底座上，立方朝
        # direction 展开。它不是轴对齐矩形，所以走与锥/线同一条求交路径。
        return _polygon_rect_area(
            _rotated_shape(area, "cube", ox, oy), x0, y0, x1, y1,
        ) > _AREA_TOUCH_EPSILON_FT2
    if shape == "cube":
        half = size / 2.0
        shared = _rect_rect_area(
            ox - half, oy - half, ox + half, oy + half, x0, y0, x1, y1,
        )
        return shared > _AREA_TOUCH_EPSILON_FT2
    if shape == "emanation" and isinstance(area.get("origin_footprint"), Mapping):
        # D&D 2024 Emanation 从源生物底座边缘向外延伸 size_ft：若显式提供多格
        # origin_footprint，按两底座矩形之间的最短欧氏距离严格小于 size_ft 判定。
        ofp = area["origin_footprint"]
        ow = max(1, int(ofp.get("w", 1) or 1)) * cell
        oh = max(1, int(ofp.get("h", 1) or 1)) * cell
        sx0, sy0 = ox - ow / 2.0, oy - oh / 2.0
        sx1, sy1 = ox + ow / 2.0, oy + oh / 2.0
        dx = max(0.0, max(sx0 - x1, x0 - sx1))
        dy = max(0.0, max(sy0 - y1, y0 - sy1))
        return math.hypot(dx, dy) < float(size) - 1e-9
    if shape in {"cone", "line", "wall"}:
        return _polygon_rect_area(
            _rotated_shape(area, shape, ox, oy), x0, y0, x1, y1,
        ) > _AREA_TOUCH_EPSILON_FT2
    # sphere / cylinder / emanation: a disc.  Height is stored, not judged
    # (S0-GEO1 D3 -- the board has no levels yet).
    shared = _circle_rect_area(ox, oy, float(size), x0, y0, x1, y1)
    return shared > _AREA_TOUCH_EPSILON_FT2


def _footprint_rect(
    position: Mapping[str, Any], cell: int,
) -> tuple[float, float, float, float]:
    """The token's footprint in feet, as ``x0, y0, x1, y1``."""

    footprint = position.get("footprint") or {}
    width = max(1, int(footprint.get("w", 1) or 1))
    height = max(1, int(footprint.get("h", 1) or 1))
    x = int(position.get("x", 0) or 0)
    y = int(position.get("y", 0) or 0)
    return (x * cell, y * cell, (x + width) * cell, (y + height) * cell)


def _rect_rect_area(
    ax0: float, ay0: float, ax1: float, ay1: float,
    bx0: float, by0: float, bx1: float, by1: float,
) -> float:
    """Area shared by two axis-aligned rectangles; ``0.0`` when they miss."""

    width = min(ax1, bx1) - max(ax0, bx0)
    height = min(ay1, by1) - max(ay0, by0)
    if width <= 0.0 or height <= 0.0:
        return 0.0
    return width * height


def _circle_rect_area(
    cx: float, cy: float, radius: float,
    x0: float, y0: float, x1: float, y1: float,
) -> float:
    """Exact area shared by a circle and an axis-aligned rectangle.

    Inclusion-exclusion over the four quadrants around the centre: each quadrant
    contributes the integral of ``min(top, sqrt(r² - x²))``, which has a closed
    form.  No sampling -- a sampled "half a cell" would depend on the sample
    count and could disagree with itself at exactly 50%.
    """

    def quadrant(x: float, y: float) -> float:
        """Signed area of the quadrant ``[0, x] × [0, y]`` inside the circle.

        The sign matters: inclusion-exclusion runs over rectangles that may sit
        entirely on the negative side of the centre, and a function that clamps
        negatives to zero would silently return 0 for three of the four
        quadrants.  So this is the odd extension of the positive-quadrant area
        (``q(-x, y) = -q(x, y)``), which is what makes the four-corner
        subtraction correct for any rectangle.
        """

        if radius <= 0.0 or x == 0.0 or y == 0.0:
            return 0.0
        sign = (-1.0 if x < 0 else 1.0) * (-1.0 if y < 0 else 1.0)
        x = min(abs(x), radius)
        y = min(abs(y), radius)
        # Below ``split`` the circle height exceeds ``y``, so the slab is full.
        split = min(x, math.sqrt(max(0.0, radius * radius - y * y)))
        area = y * split
        if x > split:
            area += _circle_integral(split, x, radius)
        return sign * area

    return (
        quadrant(x1 - cx, y1 - cy)
        - quadrant(x0 - cx, y1 - cy)
        - quadrant(x1 - cx, y0 - cy)
        + quadrant(x0 - cx, y0 - cy)
    )


def _circle_integral(a: float, b: float, radius: float) -> float:
    """``∫ sqrt(r² - t²) dt`` from ``a`` to ``b``, for ``0 ≤ a ≤ b ≤ r``."""

    def primitive(t: float) -> float:
        t = max(0.0, min(t, radius))
        root = math.sqrt(max(0.0, radius * radius - t * t))
        return 0.5 * (t * root + radius * radius * math.asin(t / radius))

    return primitive(b) - primitive(a)


def zone_origin_point(
    combat: Mapping[str, Any], actor_id: str,
) -> dict[str, float] | None:
    """The cell centre an actor stands on, or ``None`` when it has no cell.

    Zone creation needs a point on the board.  Placement is still "where the
    anchor stands" -- arbitrary placement needs a targeting intent, which is a
    later slice; returning ``None`` keeps that limitation explicit instead of
    inventing coordinates.
    """

    try:
        return anchor_point(position_of(combat, str(actor_id)))
    except SpatialError:
        return None


def _direction_radians(area: Mapping[str, Any]) -> float:
    raw = area.get("direction_deg")
    if raw is None:
        raise SpatialError(
            "MISSING_AREA_DIRECTION",
            # 贴面立方也要方向：源点在面上，立方朝哪边展开只有意图知道。
            "cone, line and face-origin cube areas need direction_deg",
        )
    return math.radians(float(raw))


def _rotated_shape(
    area: Mapping[str, Any], shape: str, ox: float, oy: float,
) -> list[tuple[float, float]]:
    """The cone, line or wall as a convex polygon in feet, around ``(ox, oy)``.

    A cone is a triangle: 2024 defines its width at any distance as that
    distance, so half-width grows at 1:2 and the half-angle is ``atan(0.5)``.
    A line is a rectangle of ``width_ft`` starting at the origin.
    A wall is the same rectangle **centred** on the origin, optionally widened
    on one side only (``wall_side`` + ``wall_reach_ft``).
    """

    angle = _direction_radians(area)
    ux, uy = math.cos(angle), math.sin(angle)
    # 法向：逆时针转 90°，用于给线宽和锥底定位。``n`` 同时是墙的 ``right`` 侧
    # （见 ``WALL_SIDES``）。
    nx, ny = -uy, ux
    if shape == "cube":
        size = float(int(area.get("size_ft", 0) or 0))
        if size <= 0:
            raise SpatialError("INVALID_AREA", "cube edge must be positive")
        half = size / 2.0
        return [
            (ox - half * nx, oy - half * ny),
            (ox + size * ux - half * nx, oy + size * uy - half * ny),
            (ox + size * ux + half * nx, oy + size * uy + half * ny),
            (ox + half * nx, oy + half * ny),
        ]
    if shape == "cone":
        length = float(int(area.get("size_ft", 0) or 0))
        if length <= 0:
            raise SpatialError("INVALID_AREA", "cone length must be positive")
        half = CONE_HALF_ANGLE
        left = (math.cos(angle - half), math.sin(angle - half))
        right = (math.cos(angle + half), math.sin(angle + half))
        return [
            (ox, oy),
            (ox + length * left[0], oy + length * left[1]),
            (ox + length * right[0], oy + length * right[1]),
        ]
    if shape == "wall":
        length = float(int(area.get("length_ft", 0) or 0))
        thickness = float(int(area.get("width_ft", 0) or 0))
        if length <= 0 or thickness <= 0:
            raise SpatialError(
                "INVALID_AREA", "wall needs positive length_ft and width_ft",
            )
        # 选定侧与"扩多少尺"必须同时在场才扩：只有扩张距离而不知道是哪一侧，
        # 扩哪边是未定义的（旧存档的墙就没有 ``wall_side``）。缺一侧就只算墙
        # 本身——少算一次伤害好过打到背对施法者的人。
        side = str(area.get("wall_side") or "")
        reach = float(int(area.get("wall_reach_ft", 0) or 0)) if side in WALL_SIDES else 0.0
        if side == "left":
            near, far = -(thickness / 2.0 + reach), thickness / 2.0
        else:
            near, far = -thickness / 2.0, thickness / 2.0 + reach
        half = length / 2.0
        return [
            (ox + near * nx - half * ux, oy + near * ny - half * uy),
            (ox + near * nx + half * ux, oy + near * ny + half * uy),
            (ox + far * nx + half * ux, oy + far * ny + half * uy),
            (ox + far * nx - half * ux, oy + far * ny - half * uy),
        ]
    length = float(int(area.get("length_ft", 0) or 0))
    width = float(int(area.get("width_ft", 0) or 0))
    if length <= 0 or width <= 0:
        raise SpatialError("INVALID_AREA", "line needs positive length_ft and width_ft")
    half_width = width / 2.0
    far_x, far_y = ox + length * ux, oy + length * uy
    return [
        (ox - half_width * nx, oy - half_width * ny),
        (far_x - half_width * nx, far_y - half_width * ny),
        (far_x + half_width * nx, far_y + half_width * ny),
        (ox + half_width * nx, oy + half_width * ny),
    ]


def _polygon_rect_area(
    points: list[tuple[float, float]],
    x0: float, y0: float, x1: float, y1: float,
) -> float:
    """How much of this convex polygon lies inside a token's footprint.

    The judged object is the unit (S0-GEO2 D4), so a 3x3 creature is one
    15x15 ft rectangle, not nine cells.  Clipping the polygon to that rectangle
    answers the same question the axis-aligned shapes ask with
    ``_rect_rect_area``, and the caller compares it against the same
    tangent-only epsilon (D5).
    """

    polygon = _counter_clockwise(points)

    rect = _counter_clockwise([
        (x0, y0), (x1, y0), (x1, y1), (x0, y1),
    ])
    return abs(_polygon_area(_clip_to_convex(rect, polygon)))


def _counter_clockwise(
    points: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    if _polygon_area(points) < 0:
        return list(reversed(points))
    return list(points)


def _polygon_area(points: list[tuple[float, float]]) -> float:
    """Signed shoelace area; positive when the vertices run counter-clockwise."""

    if len(points) < 3:
        return 0.0
    total = 0.0
    for index, (x, y) in enumerate(points):
        next_x, next_y = points[(index + 1) % len(points)]
        total += x * next_y - next_x * y
    return total / 2.0


def _clip_to_convex(
    subject: list[tuple[float, float]], clip: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Sutherland-Hodgman: keep the part of ``subject`` inside a convex ``clip``."""

    output = list(subject)
    for index, (ax, ay) in enumerate(clip):
        if not output:
            break
        bx, by = clip[(index + 1) % len(clip)]
        edge_x, edge_y = bx - ax, by - ay

        def side(point: tuple[float, float]) -> float:
            return edge_x * (point[1] - ay) - edge_y * (point[0] - ax)

        current, output = output, []
        for position, point in enumerate(current):
            previous = current[position - 1]
            inside, was_inside = side(point) >= 0, side(previous) >= 0
            if inside != was_inside:
                output.append(_edge_intersection(previous, point, ax, ay, bx, by))
            if inside:
                output.append(point)
    return output


def _edge_intersection(
    first: tuple[float, float], second: tuple[float, float],
    ax: float, ay: float, bx: float, by: float,
) -> tuple[float, float]:
    x1, y1 = first
    x2, y2 = second
    denom = (x1 - x2) * (ay - by) - (y1 - y2) * (ax - bx)
    if denom == 0:
        return second
    t = ((x1 - ax) * (ay - by) - (y1 - ay) * (ax - bx)) / denom
    return (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def has_placement_input(payload: Mapping[str, Any]) -> tuple[bool, bool]:
    """Whether the payload names a point and an angle -- presence, not validity.

    Exists so the combat layer never reads these two keys itself: "which intent
    fields are geometry" is a fact about this module, and reading them elsewhere
    is how a second, divergent rule about their legal domain appears.
    """

    return (
        payload.get("area_origin") is not None,
        payload.get("direction_deg") is not None,
    )


def area_placement(
    payload: Mapping[str, Any],
) -> tuple[dict[str, float] | None, float | None]:
    """Read where a cast puts its area, and which way it points.

    The two travel together and belong to the same owner: a point on the board
    and an angle.  Returning them as plain values keeps the reader of the intent
    at the boundary, the same way ``require_target_cell`` owns ``target_cell``
    for moves and teleports.

    This is the **reader**, not the gate: it answers "what did the payload say".
    ``require_area_placement`` is the gate -- it refuses the intent.  Malformed
    numbers read as "absent" here rather than raising, because an intent that
    got this far already passed the gate; a ``float("sw")`` blowing up on the
    resolution path would be a 500 for a 400.
    """

    origin = payload.get("area_origin")
    point = None
    if isinstance(origin, Mapping) and origin.get("x") is not None and origin.get("y") is not None:
        raw_x, raw_y = _optional_float(origin.get("x")), _optional_float(origin.get("y"))
        if raw_x is not None and raw_y is not None:
            point = {"x": raw_x, "y": raw_y}
    direction = _optional_float(payload.get("direction_deg"))
    return point, direction


def _optional_float(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError 是 `float(10**400)`：和"不是数字"同一类事——载荷给了
        # 一个表达不了的值，不是引擎算错了。不接住它就会从 `except SpatialError`
        # 漏出去变成 500。
        return None
    return number if math.isfinite(number) else None


def require_area_placement(
    combat: Mapping[str, Any], actor_id: str, payload: Mapping[str, Any],
    range_ft: int,
) -> tuple[dict[str, float] | None, float | None]:
    """Check the point and the angle a cast asked for, or refuse it.

    Four things were unchecked before this existed, and every one of them was
    reachable: a point outside the board, a point beyond the spell's range (no
    target list means no per-target range check either), a direction that is not
    a number, and a grid point on a theater fight where it means nothing.

    The point is optional -- GEO1-D4 keeps the old anchor fallback -- so absence
    is not an error here.  Range is measured with the same grid distance the rest
    of the engine uses, from the caster's anchor to the cell containing the point.

    A cone's or a line's point has two more rules, and they live in
    ``apex.require_turned_apex``: the caller checks them right after this returns.
    They are not checked here because ``apex`` reuses this module's geometry --
    importing it back would make a cycle the architecture audit rejects.
    """

    raw_origin = payload.get("area_origin")
    point = None
    if raw_origin is not None:
        if not is_grid(combat):
            raise SpatialError(
                "AREA_ORIGIN_OFF_GRID",
                "area_origin is a board coordinate; a theater fight has no point to place",
            )
        point = area_placement(payload)[0]
        if point is None:
            raise SpatialError(
                "INVALID_AREA_ORIGIN", "area_origin needs finite x and y",
            )
        board = combat.get("board") or {}
        width = int(board.get("width", 0) or 0)
        height = int(board.get("height", 0) or 0)
        if width and height and not (
            0 <= point["x"] <= width and 0 <= point["y"] <= height
        ):
            raise SpatialError(
                "AREA_ORIGIN_OFF_BOARD",
                f"area_origin ({point['x']}, {point['y']}) is outside the board",
            )
        if int(range_ft) > 0:
            # 距离取**落点所在的格**，与引擎其它射程检查同一口径（`distance_ft`
            # 按 chebyshev × cell_size）：站在那一格里的生物也在同一距离上。
            # 所以 `.5` 的格心与 `.0` 的格交点共享一格，判出来的射程相同。
            # `range_ft <= 0` 表示"不限射程"，那时连施法者有没有格都不该要求。
            cell = {"x": math.floor(point["x"]), "y": math.floor(point["y"])}
            feet = distance_to_cell(combat, actor_id, cell)
            if feet > int(range_ft):
                raise SpatialError(
                    "AREA_ORIGIN_OUT_OF_RANGE",
                    f"area_origin is {feet} ft away; the spell reaches {int(range_ft)} ft",
                )
    raw_direction = payload.get("direction_deg")
    direction = None
    if raw_direction is not None:
        direction = _optional_float(raw_direction)
        if direction is None:
            raise SpatialError(
                "INVALID_AREA_DIRECTION", "direction_deg must be a finite number",
            )
    return point, direction


def area_side(payload: Mapping[str, Any]) -> str | None:
    """Which side of a wall the cast named, or ``None`` when it named none.

    The reader, not the gate: ``require_area_side`` refuses the intent.  A value
    outside ``WALL_SIDES`` reads as absent here for the same reason malformed
    numbers do in ``area_placement`` -- the cast already passed the gate, and
    turning an impossible side into a 500 on the resolution path is worse than
    treating it as "not said".
    """

    raw = payload.get("wall_side")
    return str(raw) if str(raw) in WALL_SIDES else None


def require_area_side(
    payload: Mapping[str, Any], effect: Mapping[str, Any],
) -> str | None:
    """Check the side a cast asked for, or refuse it.

    Two refusals, and both are the #905 shape (a field that is accepted but read
    by nobody): a spell with no wall taking ``wall_side``, and a wall taking a
    side that is not one of two.  The second is not pedantry -- an unusable side
    reads as "no side", and the geometry's fallback for that is the closed wall,
    so the cast would quietly lose the side it paid for.

    Absence is not an error: a wall declares its own default in content, and a
    cast that says nothing gets exactly that.
    """

    raw = payload.get("wall_side")
    declared = str(effect.get("wall_side") or "")
    if raw is None:
        return declared or None
    side = str(raw)
    if side not in WALL_SIDES:
        raise SpatialError(
            "INVALID_WALL_SIDE", "wall_side must be 'left' or 'right'",
        )
    if not declared:
        raise SpatialError(
            "WALL_SIDE_NOT_APPLICABLE",
            "this area is not a wall, so it has no side to choose"
            f" (shape={effect.get('shape')})",
        )
    return side
