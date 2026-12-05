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
            tiers=_parse_tiers(payload.get("tiers")),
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

        usable = [int(level) for level in levels if int(level) > 0]
        if not usable:
            return ""
        average = sum(usable) / len(usable)
        bands = self.tiers or _tiers_from_ids(self.environments)
        for tier_id, low, high in bands:
            if low <= average <= high:
                return tier_id
        return ""


_TIER_ID_RE = re.compile(r"^(?P<low>\d{1,2})-(?P<high>\d{1,2})$")


def _parse_tiers(raw: Any) -> tuple[tuple[str, int, int], ...]:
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


def _tiers_from_ids(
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
        rows.append(TableRow(
            low=low, high=high,
            premise=str(raw.get("premise") or "").strip(),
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
        if not (_DICE_RE.match(dice) or _FIXED_RE.match(dice)):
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


_AVERAGE_RE = re.compile(
    r"^(?P<count>\d{1,2})d(?P<sides>\d{1,3})(?:(?P<sign>[+-])(?P<bonus>\d{1,2}))?$"
)


def average_of(notation: Any) -> float:
    """Mean of a damage notation; ``0.0`` for anything that is not one.

    Used only to compare a stat block against its peers, so an unreadable
    notation contributes nothing rather than raising: the guard that matters
    (the price) has already refused an unpriced creature.
    """

    match = _AVERAGE_RE.match(str(notation or "").strip())
    if match is None:
        return 0.0
    count = int(match.group("count"))
    sides = int(match.group("sides"))
    bonus = int(match.group("bonus") or 0)
    if match.group("sign") == "-":
        bonus = -bonus
    if count < 1 or sides < 2:
        return 0.0
    return count * (sides + 1) / 2 + bonus


def roll_notation(rng: Any, notation: str) -> int:
    """Roll a ``NdM+K`` notation; the only source of randomness in a sample."""

    text = str(notation or "").strip()
    if _FIXED_RE.match(text):
        # 固定只数没有骰子：不消耗随机数，重放时也不会因为"少掷一次"而错位。
        return int(text)
    match = _DICE_RE.match(text)
    if match is None:
        raise EncounterTableError(f"not a dice notation: {notation!r}")
    count = int(match.group("count"))
    sides = int(match.group("sides"))
    bonus = int(match.group("bonus") or 0)
    if count < 1 or sides < 2:
        raise EncounterTableError(f"not a dice notation: {notation!r}")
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
