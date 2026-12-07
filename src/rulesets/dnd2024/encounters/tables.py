"""Wilderness encounter tables: "who is here", authored as rows.

A row is the unit of a random encounter -- not a balanced party of monsters.
"2d4 wolves" and "goblins and their wolves" are both rows; neither is a
composition problem to be solved, which is exactly why no role taxonomy is
needed here. What a row buys over a bare roster is the premise: a sentence that
says why these creatures are in this place, so the encounter is not just "three
things appear".

Rows are composed from SRD monsters by us (``source_ref`` says so). They are
deliberately not a transcription of any published table: the shape of such a
table is maths, but a specific selection and arrangement is somebody's work.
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


@dataclass(frozen=True)
class TableVariant:
    """What the same row becomes when it comes back a second time.

    The escalation is authored, not derived: which creature makes "the wolves
    again" into "the pack has a leader" is a content decision, and a sampler
    that guessed it would be composing encounters by dice -- exactly what this
    table exists to avoid.
    """

    premise: str
    entries: tuple[TableEntry, ...]


@dataclass(frozen=True)
class TableRow:
    low: int
    high: int
    premise: str
    entries: tuple[TableEntry, ...]
    #: Optional: the row's own escalation. ``None`` means "this row does not
    #: grow"; a repeated roster is then skipped rather than restatted.
    escalates_to: TableVariant | None = None

    def covers(self, roll: int) -> bool:
        return self.low <= roll <= self.high


@dataclass(frozen=True)
class EncounterTable:
    environments: Mapping[str, Mapping[str, tuple[TableRow, ...]]]
    #: Declared level bands, ``(id, low, high)``. Empty for a table that only
    #: names its tiers; the ids are still parseable as ``"1-4"``.
    tiers: tuple[tuple[str, int, int], ...] = ()

    @classmethod
    def from_entity(cls, payload: Mapping[str, Any]) -> "EncounterTable":
        if str(payload.get("kind") or "") != "encounter_table":
            raise EncounterTableError("entity is not an encounter table")
        raw_environments = payload.get("environments")
        if not isinstance(raw_environments, dict) or not raw_environments:
            raise EncounterTableError("encounter table has no environments")
        environments: dict[str, dict[str, tuple[TableRow, ...]]] = {}
        for environment, tiers in raw_environments.items():
            name = str(environment or "").strip()
            if not name or not isinstance(tiers, dict) or not tiers:
                raise EncounterTableError(f"environment {environment!r} has no tiers")
            rows_by_tier: dict[str, tuple[TableRow, ...]] = {}
            for tier, raw_rows in tiers.items():
                rows_by_tier[str(tier)] = _parse_rows(name, str(tier), raw_rows)
            environments[name] = rows_by_tier
        return cls(
            environments=environments,
            tiers=parse_tiers(payload.get("tiers")),
        )

    def rows(self, environment: str, tier: str) -> tuple[TableRow, ...]:
        tiers = self.environments.get(environment)
        if tiers is None:
            raise EncounterTableError(f"unknown environment: {environment!r}")
        rows = tiers.get(tier)
        if rows is None:
            raise EncounterTableError(
                f"environment {environment!r} has no tier {tier!r}"
            )
        return rows

    def row_for(self, environment: str, tier: str, roll: int) -> TableRow:
        for row in self.rows(environment, tier):
            if row.covers(int(roll)):
                return row
        raise EncounterTableError(
            f"roll {roll} falls in no row of {environment}/{tier}"
        )

    def default_environment(self) -> str:
        """The environment to use when nothing named one.

        A table with one environment has no ambiguity to resolve. Two is a
        question only the caller can answer (a forest table has no business
        guessing that this scene is a swamp), so it answers empty.
        """

        names = tuple(self.environments)
        return names[0] if len(names) == 1 else ""

    def tier_for_levels(self, levels: Sequence[int]) -> str:
        """The band a party's average level falls in; ``""`` when none does."""

        return tier_of_levels(self.tiers or tiers_from_ids(self.environments), levels)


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

    Shared by every table that bands by level: the encounter table and the road
    event table must not disagree about what "1-4" means.
    """

    usable = [int(level) for level in levels if int(level) > 0]
    if not usable:
        return ""
    average = sum(usable) / len(usable)
    for tier_id, low, high in bands:
        if low <= average <= high:
            return tier_id
    return ""


def _parse_rows(environment: str, tier: str, raw_rows: Any) -> tuple[TableRow, ...]:
    if not isinstance(raw_rows, list) or not raw_rows:
        raise EncounterTableError(f"{environment}/{tier} has no rows")
    rows: list[TableRow] = []
    covered: set[int] = set()
    for raw in raw_rows:
        if not isinstance(raw, dict):
            raise EncounterTableError(f"{environment}/{tier} row must be an object")
        roll = raw.get("roll")
        if (
            not isinstance(roll, (list, tuple)) or len(roll) != 2
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in roll)
        ):
            raise EncounterTableError(f"{environment}/{tier} row roll must be [low, high]")
        low, high = int(roll[0]), int(roll[1])
        if not ROLL_MIN <= low <= high <= ROLL_MAX:
            raise EncounterTableError(
                f"{environment}/{tier} row roll {low}-{high} is outside {ROLL_MIN}-{ROLL_MAX}"
            )
        overlap = covered.intersection(range(low, high + 1))
        if overlap:
            raise EncounterTableError(
                f"{environment}/{tier} rolls overlap at {sorted(overlap)[0]}"
            )
        covered.update(range(low, high + 1))
        entries = _parse_entries(environment, tier, raw.get("entries"))
        variant = _parse_variant(environment, tier, raw.get("escalates_to"))
        premise = str(raw.get("premise") or "").strip()
        if not premise:
            # 一行没有前因，就只是"出现了三只东西"——而这张表存在的理由正是那句话。
            # 装运表有一条用例盯着；模块带来的表没有，所以这条规则得长在解析里。
            raise EncounterTableError(
                f"{environment}/{tier} row {low}-{high} has no premise"
            )
        rows.append(TableRow(
            low=low, high=high,
            premise=premise,
            entries=entries,
            escalates_to=variant,
        ))
    missing = sorted(set(range(ROLL_MIN, ROLL_MAX + 1)) - covered)
    if missing:
        # 缺一行就是"掷到这一格什么都没有"——随机遭遇不该有沉默的空洞。
        raise EncounterTableError(
            f"{environment}/{tier} leaves rolls uncovered, first: {missing[0]}"
        )
    return tuple(sorted(rows, key=lambda row: row.low))


def _parse_entries(
    environment: str, tier: str, raw_entries: Any,
) -> tuple[TableEntry, ...]:
    if not isinstance(raw_entries, list) or not raw_entries:
        raise EncounterTableError(f"{environment}/{tier} row has no entries")
    entries: list[TableEntry] = []
    for raw_entry in raw_entries:
        if not isinstance(raw_entry, dict):
            raise EncounterTableError(f"{environment}/{tier} entry must be an object")
        creature = str(raw_entry.get("creature") or "").strip()
        if not creature:
            raise EncounterTableError(f"{environment}/{tier} entry has no creature")
        dice = str(raw_entry.get("dice") or "").strip()
        if _dice_parts(dice) is None:
            raise EncounterTableError(
                f"{environment}/{tier} entry dice is invalid: {dice!r}"
            )
        entries.append(TableEntry(creature=creature, dice=dice))
    return tuple(entries)


def _parse_variant(
    environment: str, tier: str, raw: Any,
) -> TableVariant | None:
    """An optional escalation; absent is legal, malformed is not."""

    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise EncounterTableError(
            f"{environment}/{tier} escalates_to must be an object"
        )
    entries = _parse_entries(environment, tier, raw.get("entries"))
    return TableVariant(
        premise=str(raw.get("premise") or "").strip(),
        entries=entries,
    )


def creatures(table: EncounterTable) -> tuple[str, ...]:
    """Every creature id the table can name, rows and authored escalations alike.

    ``load_table`` checks them against the catalog: a name the catalog does not
    have can never be rolled, and finding that out at the table (as a bare
    ``KeyError`` in the middle of a turn) is the worst possible moment.
    """

    names: set[str] = set()
    for tiers in table.environments.values():
        for rows in tiers.values():
            for row in rows:
                names.update(entry.creature for entry in row.entries)
                variant = row.escalates_to
                if variant is not None:
                    names.update(entry.creature for entry in variant.entries)
    return tuple(sorted(names))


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


def roll_entries(entries: Sequence[TableEntry], rng: Any) -> list[dict[str, Any]]:
    """Roll each entry's count into roster lines; a zero count is not there."""

    roster: list[dict[str, Any]] = []
    for entry in entries:
        count = roll_notation(rng, entry.dice)
        if count > 0:
            roster.append({"creature_id": entry.creature, "count": count})
    return roster


def sample_row(
    table: EncounterTable, environment: str, tier: str, rng: Any,
) -> tuple[TableRow, list[dict[str, Any]]]:
    """Pick a row by d100 and roll its counts into a roster."""

    roll = int(rng.randint(ROLL_MIN, ROLL_MAX))
    row = table.row_for(environment, tier, roll)
    roster = roll_entries(row.entries, rng)
    if not roster:
        raise EncounterTableError(f"row {row.low}-{row.high} rolled no creatures")
    return row, roster
