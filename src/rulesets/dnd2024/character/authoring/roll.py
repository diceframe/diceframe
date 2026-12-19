"""Ability score roll generation and record preservation (CWB1a)."""

from __future__ import annotations

import secrets
from copy import deepcopy
from typing import Any

from pydantic import ValidationError

from .contracts import (
    ABILITY_ROLL_COUNT,
    ABILITY_ROLL_FORMULA,
    ABILITY_ROLL_SIDES,
    AbilityRoll,
)


def roll_ability_scores(rng: Any) -> AbilityRoll:
    """Roll six 4d6 drop-lowest groups and return a validated record."""

    rolls: list[dict[str, Any]] = []
    for _ in range(ABILITY_ROLL_COUNT):
        dice = [int(rng.randint(1, ABILITY_ROLL_SIDES)) for _ in range(4)]
        dropped = min(dice)
        rolls.append({
            "dice": dice,
            "dropped": dropped,
            "total": sum(dice) - dropped,
        })
    values = sorted((row["total"] for row in rolls), reverse=True)
    return AbilityRoll(
        mode="rolled",
        roll_id=f"roll_{secrets.token_hex(8)}",
        formula=ABILITY_ROLL_FORMULA,
        rolls=rolls,
        values=values,
    )


def preserve_ability_roll(raw: Any) -> dict[str, Any] | None:
    """Return a copy of a valid concrete AbilityRoll record, else ``None``."""

    if not isinstance(raw, dict):
        return None
    try:
        AbilityRoll.model_validate(raw)
    except ValidationError:
        return None
    return deepcopy(raw)
