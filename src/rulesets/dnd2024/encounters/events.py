"""One d100 table for what the party runs into on the road.

A random encounter is not a roster with a story attached.  It is a moment:
sometimes there are creatures, sometimes there is a ford gone, sometimes there
is a gallows nobody cut down.  The d100 names the moment; whether a fight
follows is decided at the table, by the people at it.

The row therefore owns three things and nothing else:

* ``premise`` -- what is here, in prose the narrator can use;
* ``present`` -- who is here, if anyone.  It is not an enemy list: two deer and
  two wolves have the same shape, and neither declares hostility;
* ``minutes`` / ``outcomes`` -- what the moment costs and which ``road.*`` facts
  it leaves behind.  Content never moves the clock directly.

A row may share its d100 slot with a conditional override (``when: time``).
The last declared row whose condition holds wins.  One source table is a
*layer*: it may leave d100 slots empty, and the stack (common -> biome ->
module) is compiled in :mod:`composition` into one table where every number
has an unconditional fallback so no roll can fall into silence.  A segment with
no row at all is the gate's answer, not a content row saying "nothing".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from src.adventures.outcomes import OutcomeError, validate_outcome

from .tables import (
    ROLL_MAX,
    ROLL_MIN,
    EncounterTableError,
    TableEntry,
    _dice_parts,
    parse_tiers,
    tier_of_levels,
    tiers_from_ids,
)

#: The content entity kind and the id the built-in pack ships.  ``event_table``
#: is kept as the entity kind so existing module references keep resolving; the
#: model, not the file name, is what changed.
EVENT_TABLE_KIND = "event_table"
EVENT_TABLE_ID = "srd_wilderness_encounters"
#: The environment every landscape falls back on (the common layer).  A table
#: that names it answers any landscape through it; a map with no journey block
#: lands here.
DEFAULT_ENVIRONMENT = "default"

#: An id is a canonical word, never a display name.
_ROW_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
#: A road row owns one fact namespace.  Without this, content could rewrite
#: ``actor:<uid>.location`` and move the party by table lookup.
_FACT_KEY_RE = re.compile(r"^road\.[a-z0-9_]+(?:\.[a-z0-9_]+)*$")

#: A road row may cost at most one day.  More than that is not an incident on
#: the way, it is a different journey, and it belongs to whoever authored it.
MAX_EVENT_MINUTES = 1440

#: The only condition a row may declare.  Weather and season have no producer
#: yet, and accepting the key while ignoring it would let an author write
#: ``weather: rain`` and silently get the fallback on every roll.
_WHEN_KEYS = frozenset({"time"})
_WHEN_TIMES = frozenset({"day", "night"})
#: What "day" means, in minutes after midnight.  Six to eighteen is the window
#: a road row can reasonably call daytime; anything outside is night.
DAY_START_MINUTE = 360
DAY_END_MINUTE = 1080

#: Ops a row may not name.  Time and scheduled events need the clock, which
#: content cannot read: a static ``due_at`` would be a date in the past.
_CLOCK_OPS = frozenset({"advance_time", "schedule_event", "cancel_event", "complete_event"})
#: The only ops a road row may carry.  Records (entities, relations,
#: processes) need world identities, not content ids.
_FACT_OPS = frozenset({"set_fact", "remove_fact"})


#: One error type for one table type.  ``EncounterTableError`` is the name the
#: shared primitives raise; ``EventTableError`` is the name this module used
#: when a second table still existed, kept so both spellings stay one class.
EventTableError = EncounterTableError


@dataclass(frozen=True)
class EncounterAgain:
    """What the same row becomes when the party meets it a second time."""

    premise: str
    present: tuple[TableEntry, ...] = ()

    @property
    def entries(self) -> tuple[TableEntry, ...]:
        return self.present


@dataclass(frozen=True)
class EncounterRow:
    low: int
    high: int
    id: str
    premise: str
    present: tuple[TableEntry, ...] = ()
    minutes: int = 0
    outcomes: tuple[Mapping[str, Any], ...] = ()
    #: ``{"time": "night"}`` or empty.  This is an override on the d100 slot,
    #: never a weighted variant: two rows on one number mean "the later one
    #: wins when its condition holds".
    when: Mapping[str, str] = field(default_factory=dict)
    #: Tiers this row is valid in.  Empty means every tier the table declares.
    tiers: tuple[str, ...] = ()
    again: EncounterAgain | None = None
    #: Declaration sequence, so "later wins" survives ``rows()`` sorting.
    sequence: int = 0

    @property
    def event_id(self) -> str:
        """Compatibility name for callers written before the unified model."""

        return self.id

    @property
    def entries(self) -> tuple[TableEntry, ...]:
        return self.present

    @property
    def ops(self) -> tuple[Mapping[str, Any], ...]:
        return self.outcomes

    def covers(self, roll: int) -> bool:
        return self.low <= roll <= self.high

    def matches(self, night: bool | None) -> bool:
        if not self.when:
            return True
        if night is None:
            return False
        return self.when.get("time") == ("night" if night else "day")

    def applies_to(self, tier: str) -> bool:
        return not self.tiers or tier in self.tiers


@dataclass(frozen=True)
class EncounterTable:
    environments: Mapping[str, Mapping[str, tuple[EncounterRow, ...]]]
    tiers: tuple[tuple[str, int, int], ...] = ()

    @classmethod
    def from_entity(cls, payload: Mapping[str, Any]) -> "EncounterTable":
        if str(payload.get("kind") or "") != EVENT_TABLE_KIND:
            raise EncounterTableError("entity is not a road encounter table")
        raw_environments = payload.get("environments")
        if not isinstance(raw_environments, dict) or not raw_environments:
            raise EncounterTableError("encounter table has no environments")
        environments: dict[str, dict[str, tuple[EncounterRow, ...]]] = {}
        for environment, tiers in raw_environments.items():
            name = str(environment or "").strip()
            if not name or not isinstance(tiers, dict) or not tiers:
                raise EncounterTableError(f"environment {environment!r} has no tiers")
            rows_by_tier: dict[str, tuple[EncounterRow, ...]] = {}
            for tier, raw_rows in tiers.items():
                rows_by_tier[str(tier)] = _parse_rows(name, str(tier), raw_rows)
            environments[name] = rows_by_tier
        table = cls(
            environments=environments,
            tiers=parse_tiers(payload.get("tiers")),
        )
        table._check_tier_coverage()
        return table

    def rows(self, environment: str, tier: str) -> tuple[EncounterRow, ...]:
        """Every row valid in this environment and tier, sorted by d100."""

        tiers = self.environments.get(environment)
        if tiers is None:
            raise EncounterTableError(f"unknown environment: {environment!r}")
        if tier not in tiers:
            raise EncounterTableError(
                f"environment {environment!r} has no tier {tier!r}"
            )
        selected: list[EncounterRow] = []
        seen: set[int] = set()
        for slot, rows in tiers.items():
            for row in rows:
                if id(row) in seen or not row.applies_to(tier):
                    continue
                seen.add(id(row))
                selected.append(row)
        return tuple(sorted(selected, key=lambda row: (row.low, row.sequence)))

    def row_for(
        self, environment: str, tier: str, roll: int, night: bool | None = None,
    ) -> EncounterRow:
        candidates = [
            row for row in self.rows(environment, tier)
            if row.covers(int(roll)) and row.matches(night)
        ]
        if not candidates:
            raise EncounterTableError(
                f"roll {roll} falls in no row of {environment}/{tier} "
                f"for night={night!r}"
            )
        return max(candidates, key=lambda row: row.sequence)

    def default_environment(self) -> str:
        """The environment when nothing named one; ``""`` when ambiguous.

        A table with a ``default`` environment lands there: that environment is
        the common layer, not one of several landscapes to guess between.
        """

        names = tuple(self.environments)
        if DEFAULT_ENVIRONMENT in self.environments:
            return DEFAULT_ENVIRONMENT
        return names[0] if len(names) == 1 else ""

    def tier_for_levels(self, levels: Sequence[int]) -> str:
        return tier_of_levels(self.tiers or tiers_from_ids(self.environments), levels)

    def _check_tier_coverage(self) -> None:
        """Every tier a row names must be a slot this environment declares.

        Coverage of the whole d100 is checked on the *composed* table
        (:mod:`composition`): one layer may leave slots for a lower layer.
        """

        for environment, slots in self.environments.items():
            tier_names = {
                tier
                for rows in slots.values()
                for row in rows
                for tier in (row.tiers or tuple(slots))
            }
            for tier in tier_names:
                if tier not in slots:
                    raise EncounterTableError(
                        f"{environment}/{tier} has rows but no tier slot"
                    )


@dataclass(frozen=True)
class EncounterScene:
    """One row as it was rolled: the opening of a scene, not a finished event."""

    id: str
    premise: str
    present: tuple[Mapping[str, Any], ...] = ()
    minutes: int = 0
    ops: tuple[Mapping[str, Any], ...] = ()
    when: Mapping[str, str] = field(default_factory=dict)

    @property
    def event_id(self) -> str:
        return self.id

    @property
    def has_present(self) -> bool:
        return bool(self.present)

    def record(self, segment: int) -> dict[str, Any]:
        """The ledger shape.  It carries the rolled counts, so replay never rerolls."""

        return {
            "id": self.id,
            "premise": self.premise,
            "present": [dict(item) for item in self.present],
            "minutes": int(self.minutes),
            "segment": int(segment),
            "ops": [dict(op) for op in self.ops],
        }


#: Compatibility name for callers written before scenes replaced events.
RoadEvent = EncounterScene


def _scene_from_row(
    row: EncounterRow, rng: Any, seen: Sequence[str] = (),
) -> EncounterScene:
    """The row's opening, or its second act when the party has met it before.

    ``again`` only replaces the opening and who is present; the row keeps its
    id, cost, facts and time condition, so the ledger and source names do not
    change between the first and later meetings.
    """

    seen_ids = {str(item) for item in seen}
    again = row.again if row.id in seen_ids else None
    premise = again.premise if again is not None else row.premise
    entries = again.present if again is not None else row.present
    present = _roll_present(entries, rng)
    return EncounterScene(
        id=row.id,
        premise=premise,
        present=tuple(present),
        minutes=row.minutes,
        ops=row.outcomes,
        when=dict(row.when),
    )


def sample_event(
    table: EncounterTable, environment: str, tier: str, rng: Any,
    night: bool | None = None, *, seen: Sequence[str] = (),
) -> EncounterScene:
    """One d100, one row, one rolled present list.  The roll is the randomness."""

    return sample_encounter(table, environment, tier, rng, night=night, seen=seen)


def sample_encounter(
    table: EncounterTable, environment: str, tier: str, rng: Any,
    night: bool | None = None, *, seen: Sequence[str] = (),
) -> EncounterScene:
    roll = int(rng.randint(ROLL_MIN, ROLL_MAX))
    row = table.row_for(environment, tier, roll, night=night)
    return _scene_from_row(row, rng, seen)


#: A replacement draw must land on a different moment than the one it replaces.
#: The table is checked for an alternative first, so this is only a guard
#: against a generator that keeps answering with the excluded row.
MAX_REPLACEMENT_DRAWS = 1000


def sample_replacement(
    table: EncounterTable, environment: str, tier: str, rng: Any, *,
    night: bool | None = None, exclude: Sequence[str] = (),
    seen: Sequence[str] = (),
) -> tuple[int, EncounterScene]:
    """One d100 that avoids ``exclude`` rows, with the number that drew it.

    A GM replacement re-rolls on the same composed table, in the same landscape
    and time of day as the original draw; only the excluded row is ruled out.
    A row the party has already met opens its ``again`` act, same as a walk.
    """

    skipped = {str(item) for item in exclude if str(item)}
    has_alternative = False
    for candidate in range(ROLL_MIN, ROLL_MAX + 1):
        try:
            row = table.row_for(environment, tier, candidate, night=night)
        except EventTableError:
            continue
        if row.id not in skipped:
            has_alternative = True
            break
    if not has_alternative:
        raise EventTableError("table has no replacement row")
    for _ in range(MAX_REPLACEMENT_DRAWS):
        roll = int(rng.randint(ROLL_MIN, ROLL_MAX))
        row = table.row_for(environment, tier, roll, night=night)
        if row.id in skipped:
            continue
        return roll, _scene_from_row(row, rng, seen)
    raise EventTableError("could not draw a replacement row")


def sample_event_for(
    table: EncounterTable | None, levels: Sequence[int], rng: Any, *,
    environment: str = "", night: bool | None = None,
    seen: Sequence[str] = (),
) -> EncounterScene | None:
    """Sample for this party, or ``None`` when the table cannot answer.

    A missing table is legal: the gate may answer quiet for ever.  An ambiguous
    environment or tier also answers ``None`` rather than guessing which forest
    the party is in.
    """

    if table is None:
        return None
    chosen = str(environment or "").strip() or table.default_environment()
    tier = table.tier_for_levels(levels)
    if not chosen or not tier:
        return None
    if chosen not in table.environments:
        raise EventTableError(f"encounter table has no environment: {chosen!r}")
    return sample_encounter(table, chosen, tier, rng, night=night, seen=seen)


def _parse_rows(environment: str, tier: str, raw_rows: Any) -> tuple[EncounterRow, ...]:
    if not isinstance(raw_rows, list) or not raw_rows:
        raise EventTableError(f"{environment}/{tier} has no rows")
    rows: list[EncounterRow] = []
    for raw in raw_rows:
        if not isinstance(raw, dict):
            raise EventTableError(f"{environment}/{tier} row must be an object")
        roll = raw.get("roll")
        if (
            not isinstance(roll, (list, tuple)) or len(roll) != 2
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in roll)
        ):
            raise EventTableError(f"{environment}/{tier} row roll must be [low, high]")
        low, high = int(roll[0]), int(roll[1])
        if not ROLL_MIN <= low <= high <= ROLL_MAX:
            raise EventTableError(
                f"{environment}/{tier} row roll {low}-{high} is outside {ROLL_MIN}-{ROLL_MAX}"
            )
        where = f"{environment}/{tier} row {low}-{high}"
        tiers = _tiers(raw.get("tiers"), tier, where)
        rows.append(EncounterRow(
            low=low,
            high=high,
            id=_row_id(raw.get("id"), where),
            premise=_premise(raw.get("premise"), where),
            present=_present(raw.get("present", raw.get("entries")), where),
            minutes=_minutes(raw.get("minutes"), where),
            outcomes=_ops(raw.get("outcomes"), where),
            when=_when(raw.get("when"), where),
            tiers=tiers,
            again=_again(raw.get("again", raw.get("escalates_to")), where),
            sequence=len(rows),
        ))
    _check_overlaps(environment, tier, rows)
    return tuple(sorted(rows, key=lambda row: row.low))


def _row_id(value: Any, where: str) -> str:
    text = str(value or "").strip()
    if not _ROW_ID_RE.fullmatch(text):
        raise EventTableError(f"{where} has an invalid id: {text!r}")
    return text


def _premise(value: Any, where: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise EventTableError(f"{where} has no premise")
    return text


def _tiers(value: Any, slot: str, where: str) -> tuple[str, ...]:
    if value is None:
        return (slot,)
    if not isinstance(value, list) or not value:
        raise EventTableError(f"{where} tiers must be a non-empty array")
    tiers: list[str] = []
    for item in value:
        tier = str(item or "").strip()
        if not tier:
            raise EventTableError(f"{where} tiers has an empty entry")
        tiers.append(tier)
    return tuple(dict.fromkeys(tiers))


def _present(raw: Any, where: str) -> tuple[TableEntry, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise EventTableError(f"{where} present must be an array")
    present: list[TableEntry] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise EventTableError(f"{where} present entry must be an object")
        creature = str(entry.get("creature") or "").strip()
        if not creature:
            raise EventTableError(f"{where} present entry has no creature")
        dice = str(entry.get("dice") or "").strip()
        if _dice_parts(dice) is None:
            raise EventTableError(f"{where} present dice is invalid: {dice!r}")
        present.append(TableEntry(creature=creature, dice=dice))
    return tuple(present)


def _again(raw: Any, where: str) -> EncounterAgain | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise EventTableError(f"{where} again must be an object")
    present = _present(raw.get("present", raw.get("entries")), f"{where} again")
    premise = str(raw.get("premise") or "").strip()
    if not premise:
        raise EventTableError(f"{where} again has no premise")
    return EncounterAgain(premise=premise, present=present)


def _roll_present(entries: Sequence[TableEntry], rng: Any) -> list[dict[str, Any]]:
    from .tables import roll_notation

    roster: list[dict[str, Any]] = []
    for entry in entries:
        count = roll_notation(rng, entry.dice)
        if count > 0:
            roster.append({"creature_id": entry.creature, "count": count})
    return roster


def _check_overlaps(environment: str, tier: str, rows: list[EncounterRow]) -> None:
    for index, left in enumerate(rows):
        for right in rows[index + 1:]:
            if left.when or right.when:
                continue
            if max(left.low, right.low) <= min(left.high, right.high):
                raise EventTableError(
                    f"{environment}/{tier} rows {left.low}-{left.high} and "
                    f"{right.low}-{right.high} overlap without a 'when'"
                )


def _when(value: Any, where: str) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise EventTableError(f"{where} when must be an object")
    extra = sorted(str(key) for key in value if key not in _WHEN_KEYS)
    if extra:
        raise EventTableError(f"{where} when has an unsupported key: {extra[0]!r}")
    moment = str(value.get("time") or "").strip()
    if moment not in _WHEN_TIMES:
        raise EventTableError(
            f"{where} when.time must be one of {sorted(_WHEN_TIMES)}, got {moment!r}"
        )
    return {"time": moment}


def is_night(total_minutes: int) -> bool:
    minute = int(total_minutes) % 1440
    return not DAY_START_MINUTE <= minute < DAY_END_MINUTE


def _minutes(value: Any, where: str) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise EventTableError(f"{where} minutes must be an integer")
    if not 0 <= int(value) <= MAX_EVENT_MINUTES:
        raise EventTableError(
            f"{where} minutes must be 0..{MAX_EVENT_MINUTES}, got {value}"
        )
    return int(value)


def _ops(raw: Any, where: str) -> tuple[dict[str, Any], ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise EventTableError(f"{where} outcomes must be an array")
    ops: list[dict[str, Any]] = []
    for position, item in enumerate(raw):
        try:
            outcome = validate_outcome(item)
        except OutcomeError as exc:
            raise EventTableError(f"{where} outcome #{position + 1}: {exc}") from None
        if outcome["type"] != "world_op":
            raise EventTableError(
                f"{where} may only write the world, not {outcome['type']!r}"
            )
        ops.append(_fact_op(outcome["op"], f"{where} outcome #{position + 1}"))
    return tuple(ops)


def _fact_op(raw: Mapping[str, Any], where: str) -> dict[str, Any]:
    name = str(raw.get("op") or "")
    if name in _CLOCK_OPS:
        raise EventTableError(
            f"{where} may not move the clock; declare minutes instead"
        )
    if name not in _FACT_OPS:
        raise EventTableError(f"{where} may only set or remove a fact, not {name!r}")
    key = str(raw.get("key") or "")
    if not _FACT_KEY_RE.fullmatch(key):
        raise EventTableError(f"{where} writes outside the road namespace: {key!r}")
    if name == "set_fact":
        value = raw.get("value")
        if not isinstance(value, (bool, int, str)):
            raise EventTableError(f"{where} fact value must be a scalar: {key!r}")
    return dict(raw)


__all__ = [
    "DAY_END_MINUTE",
    "DAY_START_MINUTE",
    "DEFAULT_ENVIRONMENT",
    "EVENT_TABLE_ID",
    "EVENT_TABLE_KIND",
    "MAX_EVENT_MINUTES",
    "MAX_REPLACEMENT_DRAWS",
    "EncounterAgain",
    "EncounterRow",
    "EncounterScene",
    "EncounterTable",
    "EncounterTableError",
    "EventTableError",
    "RoadEvent",
    "is_night",
    "sample_encounter",
    "sample_event",
    "sample_event_for",
    "sample_replacement",
]
