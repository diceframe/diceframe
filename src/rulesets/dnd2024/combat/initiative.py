"""Initiative rolls: characters, companions and enemies fill one shape.

Initiative is a Dexterity ability check -- Advantage and Disadvantage cancel
before one d20 is kept, and every source stays on the roll even when the lists
cancel out (the 2024 Surprise rule is exactly this: a surprised creature rolls
Initiative with Disadvantage).  All three rolling paths call this module so the
merge rule and the payload shape cannot drift apart.
"""

from __future__ import annotations

from typing import Any

from .check_modes import mode_from_sources


def roll_initiative(
    modifier: int, sources: list[dict[str, Any]], rng: Any,
) -> dict[str, Any]:
    """Roll Initiative once; ``sources`` are normalised ``{"mode": ...}`` rows."""

    mode = mode_from_sources(sources)
    rolls = [int(rng.randint(1, 20))]
    if mode:
        rolls.append(int(rng.randint(1, 20)))
    natural = rolls[0]
    if mode == "advantage":
        natural = max(rolls)
    elif mode == "disadvantage":
        natural = min(rolls)
    payload: dict[str, Any] = {"roll": natural, "total": natural + int(modifier)}
    if sources:
        payload["advantage_sources"] = list(sources)
        if mode:
            payload["rolls"] = rolls
            payload["advantage_mode"] = mode
        else:
            payload["cancelled"] = True
    return payload
