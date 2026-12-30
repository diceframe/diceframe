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
from .primitives import INITIATIVE_CHOICES


def initiative_choices(intent: dict[str, Any]) -> dict[str, dict[str, bool]]:
    """The per-actor declarations made when Initiative was rolled.

    A declaration only says *whether* to use an optional feature.  Every
    amount, target and die comes from the server, so a client cannot
    declare "regain 40 Focus" or a made-up slot; anything that is not a
    known choice name is dropped here and rejected by validation first.
    """

    raw = intent.get("initiative_choices")
    if not isinstance(raw, dict):
        return {}
    choices: dict[str, dict[str, bool]] = {}
    for actor_id, entry in raw.items():
        if not isinstance(entry, dict):
            continue
        chosen = {
            key: value for key, value in entry.items()
            if key in INITIATIVE_CHOICES and value is True
        }
        if chosen:
            choices[str(actor_id)] = chosen
    return choices


def initiative_rank(combat: dict[str, Any], actor_id: str) -> tuple[int, str]:
    """A stable tie-break key: initiative order first, then actor id."""

    order = [str(item) for item in (combat.get("initiative") or [])]
    try:
        return (order.index(actor_id), actor_id)
    except ValueError:
        return (len(order), actor_id)


def roll_initiative(
    modifier: int, sources: list[dict[str, Any]], rng: Any,
    penalty: int = 0,
    ability_check_bonus: int = 0,
) -> dict[str, Any]:
    """Roll Initiative once; ``sources`` are normalised ``{"mode": ...}`` rows.

    ``penalty`` is the revive penalty (a flat subtraction from the D20 Test
    total, never from the modifier itself).  ``ability_check_bonus`` is the
    flat worn bonus (e.g. Stone of Good Luck), since Initiative is a Dexterity
    ability check.  Both are recorded on the payload only when non-zero so
    existing rows keep their exact shape.
    """

    mode = mode_from_sources(sources)
    rolls = [int(rng.randint(1, 20))]
    if mode:
        rolls.append(int(rng.randint(1, 20)))
    natural = rolls[0]
    if mode == "advantage":
        natural = max(rolls)
    elif mode == "disadvantage":
        natural = min(rolls)
    value = int(penalty or 0)
    check_bonus = int(ability_check_bonus or 0)
    payload: dict[str, Any] = {
        "roll": natural, "total": natural + int(modifier) + check_bonus - value,
    }
    if check_bonus:
        payload["ability_check_bonus"] = check_bonus
    if value:
        payload["revive_penalty"] = value
    if sources:
        payload["advantage_sources"] = list(sources)
        if mode:
            payload["rolls"] = rolls
            payload["advantage_mode"] = mode
        else:
            payload["cancelled"] = True
    return payload
