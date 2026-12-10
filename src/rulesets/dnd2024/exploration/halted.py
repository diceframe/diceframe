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
    return {"at": at, "at_ref": ref, "remaining_minutes": left}


__all__ = ["HaltedError", "validate_halted"]
