"""Shared validation for stat-block ``usage_limits`` (recharge / per-day).

Leaf module: the same closed shape is carried by attacks, save actions,
convert actions and spellcasting actions, so every declaration validator reads
it from here instead of importing one validation module from another.
"""

from __future__ import annotations

from typing import Any

from .primitives import CombatIntentError


def validate_usage_limits(limits: Any, label: str) -> None:
    """S0-MM3c / MC-S0: ``recharge`` or ``per_day`` — the two the engine can answer."""

    if limits is None:
        return
    if not isinstance(limits, dict) or len(limits) != 1:
        raise CombatIntentError(f"{label} usage_limits must name one limit")
    if "recharge" in limits:
        window = limits["recharge"]
        if not isinstance(window, dict) or set(window) - {"from", "to"}:
            raise CombatIntentError(f"{label} recharge window is invalid")
        start = window.get("from")
        end = window.get("to", 6)
        if (
            isinstance(start, bool) or not isinstance(start, int) or not 2 <= start <= 6
            or isinstance(end, bool) or not isinstance(end, int) or not start <= end <= 6
        ):
            raise CombatIntentError(f"{label} recharge window is invalid")
        return
    if "per_day" in limits:
        count = limits["per_day"]
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 10:
            raise CombatIntentError(f"{label} per_day limit is invalid")
        return
    raise CombatIntentError(f"{label} usage_limits must name recharge or per_day")
