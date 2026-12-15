"""The open scene where a journey stopped.

A halt is not a snapshot of an event and it is not a second kind of outcome. It
is the road handing the table over to a scene. The scene may contain creatures,
a washed-out ford, or nothing but a sentence; all three leave the journey in the
same place -- stopped at a real node, with the rest of the road still owed.

Everything here arrives inside the event ledger, which can be built outside the
resolver, so it is checked rather than trusted. A halt is never an invented
location: "between two places" is carried by ``remaining_minutes`` and ``edge``,
while ``at_ref`` is always a node the route already passed.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from src.rulesets.events import EventBatchError


class HaltedError(EventBatchError):
    """A halt record that cannot be replayed."""


def _count(raw: Mapping[str, Any], key: str, what: str) -> int:
    value = raw.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise HaltedError(f"journey halt {what} is invalid")
    return value


_TRANSPORTS = frozenset({"foot", "horse"})
_PACES = frozenset({"slow", "normal", "fast"})
MAX_SCENE_MINUTES = 1440


def current_halt(state: Any) -> dict[str, Any] | None:
    """The journey's open-or-closed halt record, or ``None``.

    A plain read of the persisted snapshot: it repairs nothing and never
    materializes a state slot.  Callers read it from ``ruleset_runtime``'s
    detached copy.
    """

    if not isinstance(state, Mapping):
        return None
    journey = state.get("journey")
    halt = journey.get("halt") if isinstance(journey, Mapping) else None
    return dict(halt) if isinstance(halt, Mapping) else None


def _transport(raw: Any) -> str:
    if raw is None or raw == "":
        return "foot"
    value = str(raw)
    if value not in _TRANSPORTS:
        raise HaltedError("journey halt transport is invalid")
    return value


def _pace(raw: Any) -> str:
    if raw is None or raw == "":
        return "normal"
    value = str(raw)
    if value not in _PACES:
        raise HaltedError("journey halt pace is invalid")
    return value


def _scene_minutes(raw: Any) -> int:
    if raw is None:
        # Old events predate the field: a halt whose scene cost was never
        # stored has cost zero, not an invented number.
        return 0
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= MAX_SCENE_MINUTES:
        raise HaltedError("journey halt scene minutes are invalid")
    return raw


def validate_halt(
    raw: Any, *, limit: int, route: Sequence[str],
    transport: Any = None, pace: Any = None, scene_minutes: Any = None,
) -> dict[str, Any] | None:
    """The halt record, or ``None`` when the walk reached its destination.

    ``limit`` is the receipt's own ``minutes``, already cut down to the walked
    half; ``route`` is the planned walk.  A halt past ``limit`` means "stopped
    early and arrived", a halt off ``route`` means the clock and the place
    disagree, and both are refused rather than repaired.

    ``transport`` / ``pace`` / ``scene_minutes`` arrive from the receipt's own
    top-level fields (old receipts miss them and default to foot / normal / 0).
    ``scene_minutes`` is the unsettled cost of the scene the party is standing
    in: the reducer copies it into the halt, and only an explicit resume or a
    revision closes the scene and zeroes it.

    There is no second reason to stop.  A random encounter and a scripted one
    both stop the walk and both arrive here, so the old "hit and halted are
    mutually exclusive" check is gone with the two-key shape it guarded.
    """

    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise HaltedError("journey halt must be an object")
    at = _count(raw, "at", "minute")
    if at > int(limit):
        raise HaltedError("journey halt minute is invalid")
    ref = str(raw.get("at_ref") or "").strip()
    if not ref:
        raise HaltedError("journey halt has no place")
    if ref not in tuple(str(item) for item in route):
        raise HaltedError("journey halt is not on the route")
    left = _count(raw, "remaining_minutes", "remaining minutes")
    if left > 0 and ref == str(route[-1]):
        # The party cannot be standing at the destination with road still owed.
        raise HaltedError("journey halt is at the destination with road remaining")
    # 纯走路走到了第几分钟。``at`` 回答「时钟到哪」，这个数回答「走到哪」——
    # halt 时两者不同（路上事件会推后钟点），而营地要用后者筛，否则停点被推
    # 后会多算一个没走完的营地。旧事件没有这个字段，退化成 ``at``：那时也还
    # 没有营地结算。与 ``edge.walked_minutes`` 不是一个基准——那个是走进当前
    # 这条边花了多少。
    walked = _count(raw, "walked_minutes", "walked minutes") if "walked_minutes" in raw else at
    if walked > at:
        # 走的路不能比钟点多。两条腿各写一个数，写反了就是作者或旧迁移的错，
        # 拒掉比让营地多算一格好。
        raise HaltedError("journey halt walked past its own minute")
    record: dict[str, Any] = {
        "at": at,
        "at_ref": ref,
        "walked_minutes": walked,
        "remaining_minutes": left,
        "destination": str(raw.get("destination") or route[-1]),
        "transport": _transport(transport),
        "pace": _pace(pace),
        "scene_minutes": _scene_minutes(scene_minutes),
        "scene": _scene(raw.get("scene")),
    }
    edge = _edge(raw.get("edge"), at_ref=ref, route=route)
    if edge is not None:
        record["edge"] = edge
    return record


def _scene(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise HaltedError("journey halt has no scene")
    scene_id = str(raw.get("id") or "").strip()
    premise = str(raw.get("premise") or "").strip()
    if not scene_id:
        raise HaltedError("journey scene has no id")
    if not premise:
        raise HaltedError("journey scene has no premise")
    status = str(raw.get("status") or "open").strip()
    if status != "open":
        raise HaltedError("journey scene must arrive open")
    present = raw.get("present") or []
    if not isinstance(present, list):
        raise HaltedError("journey scene present must be an array")
    lines: list[dict[str, Any]] = []
    for entry in present:
        if not isinstance(entry, Mapping):
            raise HaltedError("journey scene present entry must be an object")
        creature = str(entry.get("creature_id") or "").strip()
        count = entry.get("count")
        if not creature:
            raise HaltedError("journey scene present entry has no creature")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise HaltedError("journey scene present count is invalid")
        lines.append({"creature_id": creature, "count": count})
    # 场景块只说"这里有什么"。它的耗时与事实写入走回执上的 ``scene_minutes`` /
    # ``world_ops``：一个停点还没有发生任何事，把代价写进它，等于提前结算了。
    extra = sorted(
        key for key in raw
        if key not in {
            "id", "premise", "present", "status", "source", "occurrence_id",
            "terrain", "night",
        }
    )
    if extra:
        raise HaltedError(f"journey scene has an unsupported field: {extra[0]!r}")
    terrain = raw.get("terrain")
    if terrain is not None and not isinstance(terrain, str):
        # 地形是表名，不是自由文本：它是遇战编排选图的键。
        raise HaltedError("journey scene terrain must be a string")
    night = raw.get("night")
    if night is not None and not isinstance(night, bool):
        # 天色是掷出来那一刻的结论，只有"是夜/不是夜"两种答案。
        raise HaltedError("journey scene night must be a boolean")
    scene: dict[str, Any] = {
        "occurrence_id": str(raw.get("occurrence_id") or scene_id),
        "source": str(raw.get("source") or "random"),
        "id": scene_id,
        "premise": premise,
        "present": lines,
        # 空串是"这张表没说地形"，与旧存档读回来的缺失同一个答案。
        "terrain": str(terrain or ""),
        # 缺键是"这个停点没记过天色"（M6b 之前的存档），不是白昼。补成
        # ``False`` 会让读档凭空多出一条"当时是白天"的结论，而那条结论
        # 恰恰是这一层不该造的：钟点在掷出时就定了，事后算不出来。
        "night": night,
        "status": "open",
    }
    return scene


def _edge(raw: Any, *, at_ref: str, route: Sequence[str]) -> dict[str, Any] | None:
    """The miles already walked into one edge, or ``None`` on a node.

    The road has to be the one the party was on: ``from`` is the place it
    stands at and ``to`` the next node of the planned walk.  A progress record
    naming any other road would let the next journey start partway along a road
    nobody walked, so it is refused rather than corrected.
    """

    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise HaltedError("journey halt edge must be an object")
    head = str(raw.get("from") or "").strip()
    tail = str(raw.get("to") or "").strip()
    if head != at_ref:
        raise HaltedError("journey halt edge does not start where the party stands")
    places = [str(item) for item in route]
    if at_ref not in places:
        raise HaltedError("journey halt is not on the route")
    index = places.index(at_ref)
    if index + 1 >= len(places) or places[index + 1] != tail:
        raise HaltedError("journey halt edge is not the road ahead")
    walked = raw.get("walked_miles")
    if isinstance(walked, bool) or not isinstance(walked, (int, float)):
        raise HaltedError("journey halt edge miles are invalid")
    if not walked > 0:
        raise HaltedError("journey halt edge miles are invalid")
    return {
        "from": head,
        "to": tail,
        "walked_miles": round(float(walked), 3),
        "walked_minutes": _count(raw, "walked_minutes", "edge minutes"),
    }


#: Compatibility name for old call sites; new code names the scene.
validate_halted = validate_halt


__all__ = [
    "HaltedError",
    "MAX_SCENE_MINUTES",
    "current_halt",
    "validate_halt",
    "validate_halted",
]
