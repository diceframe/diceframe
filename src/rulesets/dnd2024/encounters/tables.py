"""The pieces every encounter table needs: counts, tiers, and one dice reading.

The table itself lives in :mod:`events`, next to the row shape it produces.
What stays here is what more than one module reads:

* how a count notation is read (``2d4``, ``1``), by the loader and the roller
  through the *same* function -- a notation that loads must roll;
* what a tier id means (``"1-4"``) and which band a party's levels fall in;
* what a damage formula is worth, for pricing a roster nobody has statted.

Nothing here names an environment or owns a d100. A second table type is exactly
the duplication the unified table replaced, so there is only one reader of rows
and it is in :mod:`events`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

_DICE_RE = re.compile(r"^(?P<count>\d{1,2})d(?P<sides>\d{1,3})(?:\+(?P<bonus>\d{1,2}))?$")
#: A bare number is a fixed count, the way printed tables write "1 giant hyena".
_FIXED_RE = re.compile(r"^\d{1,2}$")
ROLL_MIN = 1
ROLL_MAX = 100


def _dice_parts(notation: str) -> tuple[int, int, int] | None:
    """One reading of a count notation, as ``(count, sides, bonus)``.

    The loader and the roller share this function on purpose: a notation that
    loads must roll. ``0d6`` and ``1d1`` have the right shape and roll nothing
    sensible, so they are refused here rather than the first time their row
    comes up in play. A bare number is a fixed count.
    """

    text = str(notation or "").strip()
    if _FIXED_RE.match(text):
        return (int(text), 1, 0) if int(text) >= 1 else None
    match = _DICE_RE.match(text)
    if match is None:
        return None
    count = int(match.group("count"))
    sides = int(match.group("sides"))
    if count < 1 or sides < 2:
        return None
    return (count, sides, int(match.group("bonus") or 0))


class EncounterTableError(ValueError):
    """The table is malformed, or the question asked of it is impossible."""


@dataclass(frozen=True)
class TableEntry:
    creature: str
    dice: str


_TIER_ID_RE = re.compile(r"^(?P<low>\d{1,2})-(?P<high>\d{1,2})$")


def parse_tiers(raw: Any) -> tuple[tuple[str, int, int], ...]:
    if not isinstance(raw, list):
        return ()
    bands: list[tuple[str, int, int]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        tier_id = str(item.get("id") or "").strip()
        levels = item.get("levels")
        if (
            tier_id and isinstance(levels, (list, tuple)) and len(levels) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) for v in levels)
        ):
            bands.append((tier_id, int(levels[0]), int(levels[1])))
    return tuple(bands)


def tiers_from_ids(
    environments: Mapping[str, Mapping[str, Any]],
) -> tuple[tuple[str, int, int], ...]:
    """Read ``1-4`` style ids as bands when the table does not declare them."""

    bands: list[tuple[str, int, int]] = []
    for tiers in environments.values():
        for tier_id in tiers:
            match = _TIER_ID_RE.match(str(tier_id))
            if match is not None:
                bands.append((
                    str(tier_id), int(match.group("low")), int(match.group("high")),
                ))
    return tuple(dict.fromkeys(bands))


def tier_of_levels(
    bands: Sequence[tuple[str, int, int]], levels: Sequence[int],
) -> str:
    """The band a party's average level falls in; ``""`` when none does.

    ``""`` is an answer, not a failure: no band means this table has nothing to
    say about a party this strong, and the caller must not widen a band to cover
    it. A level-9 party on a table of level 1-4 rows is missing content, which is
    a gap to report rather than a reason to roll a band that was never written.
    """

    usable = [int(level) for level in levels if int(level) > 0]
    if not usable:
        return ""
    average = sum(usable) / len(usable)
    for tier_id, low, high in bands:
        if low <= average <= high:
            return tier_id
    return ""


#: One damage formula as the combat engine reads it (``combat/action_adapter.py``):
#: a dice expression, or a flat amount. This package cannot import the combat
#: module -- combat validation already imports it -- so the notation is restated
#: here, and a parity test keeps the two readings the same.
_FORMULA_DICE_RE = re.compile(r"^(\d{1,3})d(\d{1,4})([+-]\d+)?$")
_FORMULA_FLAT_RE = re.compile(r"^[1-9]\d{0,3}$")


def mean_damage(notation: Any) -> float | None:
    """Expected value of one damage formula; ``None`` when it is not one.

    Unreadable is a different answer from zero: zero is a creature that hits for
    nothing, unreadable is damage nobody has priced. The caller decides which
    ones it may shrug at.

    Read exactly as the engine reads it, whitespace included: the engine's
    validator does not trim, so neither does this -- a line only one of the two
    accepts is a stat block the price vouched for and the fight then refused.
    """

    text = str(notation or "")
    if _FORMULA_FLAT_RE.fullmatch(text):
        return float(text) if int(text) <= 1000 else None
    match = _FORMULA_DICE_RE.fullmatch(text)
    if match is None:
        return None
    count = int(match.group(1))
    sides = int(match.group(2))
    if not 1 <= count <= 100 or not 2 <= sides <= 1000:
        return None
    return count * (sides + 1) / 2 + int(match.group(3) or 0)


def attack_mean_damage(damage: Any) -> float | None:
    """Mean damage of one attack, or ``None`` when a part is not a formula.

    A stat block writes an attack's damage either as one formula or as one or
    two typed parts. Every part has to be readable: a part nobody can price is
    not "no damage", it is damage nobody can vouch for.
    """

    parts = damage if isinstance(damage, (list, tuple)) else [damage]
    total = 0.0
    for part in parts:
        mean = mean_damage(part.get("dice") if isinstance(part, Mapping) else part)
        if mean is None:
            return None
        total += mean
    return total


def average_of(notation: Any) -> float:
    """Mean of a damage notation; ``0.0`` for anything that is not one.

    Used only to compare a stat block against its peers, so an unreadable
    notation contributes nothing rather than raising: the guard that matters
    (the price) has already refused an unpriced creature.
    """

    mean = mean_damage(str(notation or "").strip())
    return 0.0 if mean is None else mean


def roll_notation(rng: Any, notation: str) -> int:
    """Roll a ``NdM+K`` notation; the only source of randomness in a sample."""

    text = str(notation or "").strip()
    parsed = _dice_parts(text)
    if parsed is None:
        raise EncounterTableError(f"not a dice notation: {notation!r}")
    count, sides, bonus = parsed
    if _FIXED_RE.match(text):
        # 固定只数没有骰子：不消耗随机数，重放时也不会因为"少掷一次"而错位。
        return count
    total = 0
    for _ in range(count):
        total += int(rng.randint(1, sides))
    return max(0, total + bonus)
