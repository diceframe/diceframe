"""Where a journey stopped, and what is left of it.

Both claims -- the minute the clock moved to, and the place the party stands at
-- arrive inside the event ledger, which can be built outside the resolver, so
they are checked here rather than trusted.  A halt is never an invented
location: "on the road between two places" is carried by ``remaining_minutes``,
and the place is always a node the route already passed (``journey.py:stop_ref``).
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


def validate_halted(
    raw: Any, *, limit: int, route: Sequence[str], hit: Any = None,
) -> dict[str, Any] | None:
    """The halt record, or ``None`` when this journey reached its destination.

    ``limit`` is the receipt's own ``minutes``, already cut down to the walked
    half; ``route`` is the planned walk; ``hit`` is the incident this same event
    recorded.  Each pairing is a contradiction, refused rather than repaired: a
    halt past ``limit`` (stopped early *and* arrived), a halt off ``route``
    (clock says halfway, place says elsewhere), a ``hit`` with no halt (a fight
    *and* an arrival), and a halt before its own ``hit`` (a clock going back).
    """
    if raw is None:
        if hit is not None:
            raise HaltedError("a journey hit must stop the walk")
        return None
    if not isinstance(raw, Mapping):
        raise HaltedError("journey halt must be an object")
    at = _count(raw, "at", "minute")
    if at > int(limit):
        raise HaltedError("journey halt minute is invalid")
    if hit is not None and isinstance(hit, Mapping) and at < int(hit.get("at") or 0):
        raise HaltedError("journey halt precedes its own hit")
    ref = str(raw.get("at_ref") or "").strip()
    if not ref:
        raise HaltedError("journey halt has no place")
    if ref not in tuple(str(item) for item in route):
        raise HaltedError("journey halt is not on the route")
    left = _count(raw, "remaining_minutes", "remaining minutes")
    edge = _edge(raw.get("edge"), at_ref=ref, route=route)
    # 纯旅程走了多少分钟。旧事件没有这个字段：那时 halt 的时钟只由 ``at``
    # 表达，没有「路上事件耽误了多少」这层区分，所以退化成 ``at``——与
    # 当时的语义一致，而不是凭空扣掉一个不存在的 extra。
    # 与 ``edge.walked_minutes`` 不同基准：那个是走进当前这条边的分钟。
    walked = (
        _count(raw, "walked_minutes", "walked minutes")
        if raw.get("walked_minutes") is not None else at
    )
    if walked > at:
        raise HaltedError("journey halt walked past its own minute")
    record = {
        "at": at, "at_ref": ref, "remaining_minutes": left,
        "walked_minutes": walked,
    }
    if edge is not None:
        record["edge"] = edge
    return record


def _edge(raw: Any, *, at_ref: str, route: Sequence[str]) -> dict[str, Any] | None:
    """The miles already walked into one edge, or ``None`` when the stop is on a node.

    The road has to be the one the party was on: ``from`` is the place it stands
    at and ``to`` the next node of the planned walk.  A progress record naming
    any other road would let the next journey start partway along a road nobody
    walked, so it is refused rather than corrected.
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


__all__ = ["HaltedError", "validate_halted"]
