"""What else is on the road: a d100 of things that are not a fight.

The encounter table answers "who is here" and every row is a roster, because a
random encounter is a group of creatures.  That leaves the majority of travel
days with nothing to say: a full-health party meets something on one day in
four, and the other three are silence.  Silence is legal (the plan says so), but
it is not the only thing a road can be.

This table is the second answer: a ford gone, a shrine, a caravan going the
other way, rain that turns the track to clay.  It is **rolled separately and
never instead of** the encounter gate -- the gate answers "is there a threat",
this answers "what else is there", and rolling both into one d100 would let a
content row decide how often the party fights.  It is also never shown to the
model: choosing between "wolves" and "a broken axle" is choosing a frequency,
and the plan gives the model fiction, not frequencies.

What a row may write is deliberately narrow:

* ``minutes`` -- time lost, folded into the travel's own clock advance by the
  service.  Content never writes ``advance_time`` itself: that op moves the
  clock without settling what came due while it moved.
* ``outcomes`` -- ``world_op`` declarations in the same shape adventure
  outcomes already use, restricted to facts in the ``road.`` namespace.  A
  table row that could write ``actor:<uid>.location`` could teleport the party.

Rows with neither are legal and are the majority: "a doe stands in the road" is
content, and the narrator is the one who makes it worth reading.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from src.adventures.outcomes import OutcomeError, validate_outcome

from .tables import ROLL_MAX, ROLL_MIN, parse_tiers, tier_of_levels, tiers_from_ids

#: The content entity kind and the id the built-in pack ships.
EVENT_TABLE_KIND = "event_table"
EVENT_TABLE_ID = "srd_wilderness_events"

#: The one id that means "rolled, and nothing happened".  A table that can say
#: this is a table whose own rows decide how often the road is quiet; that is
#: what lets it pace a leg instead of the encounter gate (see ``paces_itself``).
EVENT_QUIET_ID = "nothing"

#: A self-paced table may claim at most one travel day per period.  A leg is cut
#: at midnight, so a longer period could never cover one; a shorter one would
#: need a roll schedule the plan does not have.
MAX_EVENT_PERIOD_MINUTES = 1440

#: An event id is a canonical word, never a display name.
_EVENT_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
#: Road events own one fact namespace.  Without this, one content row could
#: rewrite ``actor:<uid>.location`` and move the party by table lookup.
_FACT_KEY_RE = re.compile(r"^road\.[a-z0-9_]+(?:\.[a-z0-9_]+)*$")

#: A road event may cost at most one day.  More than that is not an incident on
#: the way, it is a different journey, and it belongs to whoever authored it.
MAX_EVENT_MINUTES = 1440

#: Ops a row may not name.  Time and scheduled events need the clock, which
#: content cannot read: a static ``due_at`` would be a date in the past.
_CLOCK_OPS = frozenset({"advance_time", "schedule_event", "cancel_event", "complete_event"})
#: The only ops a road event may carry.  Records (entities, relations,
#: processes) need world identities, not content ids, and the loader would
#: reject their ``*_ref`` fields anyway.
_FACT_OPS = frozenset({"set_fact", "remove_fact"})


class EventTableError(ValueError):
    """The event table is malformed, or a row asks for something it may not do."""


@dataclass(frozen=True)
class EventRow:
    low: int
    high: int
    event_id: str
    premise: str
    minutes: int = 0
    ops: tuple[Mapping[str, Any], ...] = ()

    def covers(self, roll: int) -> bool:
        return self.low <= roll <= self.high

    @property
    def quiet(self) -> bool:
        """True for the row that says "nothing happened"."""

        return self.event_id == EVENT_QUIET_ID


@dataclass(frozen=True)
class EventTable:
    environments: Mapping[str, Mapping[str, tuple[EventRow, ...]]]
    tiers: tuple[tuple[str, int, int], ...] = ()
    #: Minutes of road one roll covers.  ``0`` is "not declared": the gate still
    #: decides whether a segment has a threat and the table only answers what
    #: else is there.  Declaring it is a claim that this table paces the road.
    period_minutes: int = 0
    #: How many rows are the quiet row, counted at load.  Kept as a number so
    #: ``paces_itself`` does not re-walk every tier on every leg.
    quiet_rows: int = 0

    def paces_itself(self) -> bool:
        """Whether the table, not the gate, decides if a segment has a threat.

        Both halves are required on purpose.  A period without a quiet row would
        claim the pacing and still be unable to say "nothing happened", so the
        gate would keep rolling underneath it and the two probabilities would
        multiply -- the exact defect the plan's §4.5 names.
        """

        return self.period_minutes > 0 and self.quiet_rows > 0

    @classmethod
    def from_entity(cls, payload: Mapping[str, Any]) -> "EventTable":
        if str(payload.get("kind") or "") != EVENT_TABLE_KIND:
            raise EventTableError("entity is not an event table")
        raw_environments = payload.get("environments")
        if not isinstance(raw_environments, dict) or not raw_environments:
            raise EventTableError("event table has no environments")
        environments: dict[str, dict[str, tuple[EventRow, ...]]] = {}
        quiet_rows = 0
        for environment, tiers in raw_environments.items():
            name = str(environment or "").strip()
            if not name or not isinstance(tiers, dict) or not tiers:
                raise EventTableError(f"environment {environment!r} has no tiers")
            rows_by_tier: dict[str, tuple[EventRow, ...]] = {}
            for tier, raw_rows in tiers.items():
                parsed = _parse_rows(name, str(tier), raw_rows)
                quiet_rows += sum(1 for row in parsed if row.quiet)
                rows_by_tier[str(tier)] = parsed
            environments[name] = rows_by_tier
        return cls(
            environments=environments,
            tiers=parse_tiers(payload.get("tiers")),
            period_minutes=_period_minutes(payload.get("period_minutes")),
            quiet_rows=quiet_rows,
        )

    def rows(self, environment: str, tier: str) -> tuple[EventRow, ...]:
        tiers = self.environments.get(environment)
        if tiers is None:
            raise EventTableError(f"unknown environment: {environment!r}")
        rows = tiers.get(tier)
        if rows is None:
            raise EventTableError(
                f"environment {environment!r} has no tier {tier!r}"
            )
        return rows

    def row_for(self, environment: str, tier: str, roll: int) -> EventRow:
        for row in self.rows(environment, tier):
            if row.covers(int(roll)):
                return row
        raise EventTableError(
            f"roll {roll} falls in no row of {environment}/{tier}"
        )

    def default_environment(self) -> str:
        """The environment to use when nothing named one; ``""`` when ambiguous."""

        names = tuple(self.environments)
        return names[0] if len(names) == 1 else ""

    def tier_for_levels(self, levels: Sequence[int]) -> str:
        """The band a party's average level falls in; ``""`` when none does."""

        return tier_of_levels(self.tiers or tiers_from_ids(self.environments), levels)


@dataclass(frozen=True)
class RoadEvent:
    """One row as it was rolled: what happened, what it cost, what it wrote."""

    event_id: str
    premise: str
    minutes: int = 0
    ops: tuple[Mapping[str, Any], ...] = ()

    def record(self, segment: int) -> dict[str, Any]:
        """The ledger shape.  It carries the ops so a replay need not re-roll."""

        return {
            "id": self.event_id,
            "premise": self.premise,
            "minutes": int(self.minutes),
            "segment": int(segment),
            "ops": [dict(op) for op in self.ops],
        }


def sample_event(
    table: EventTable, environment: str, tier: str, rng: Any,
) -> RoadEvent:
    """One d100, one row.  The roll is the only randomness."""

    roll = int(rng.randint(ROLL_MIN, ROLL_MAX))
    row = table.row_for(environment, tier, roll)
    return RoadEvent(
        event_id=row.event_id, premise=row.premise,
        minutes=row.minutes, ops=row.ops,
    )


def sample_event_for(
    table: EventTable | None, levels: Sequence[int], rng: Any, *, environment: str = "",
) -> RoadEvent | None:
    """Sample for this party, or ``None`` when nothing can be answered.

    A missing table is not an error: events are optional content, and a pack
    that ships only encounters still travels.  An ambiguous environment or a
    tier the table does not cover answers ``None`` too -- guessing which forest
    this is would be the same mistake the encounter path refuses to make.  The
    gap is caught by a content test, not by failing a journey at the table.

    ``environment`` is the landscape the map declared.  When it is empty the
    table's single environment is used, which is the pre-J7 behaviour: a table
    with one landscape has no ambiguity to resolve.  An environment the table
    does not have is *not* silently replaced by its default -- that would make
    a mistyped map roll the wrong table's rows for a whole campaign.
    """

    if table is None:
        return None
    chosen = str(environment or "").strip() or table.default_environment()
    tier = table.tier_for_levels(levels)
    if not chosen or not tier:
        return None
    if chosen not in table.environments:
        raise EventTableError(f"event table has no environment: {chosen!r}")
    return sample_event(table, chosen, tier, rng)


def _parse_rows(environment: str, tier: str, raw_rows: Any) -> tuple[EventRow, ...]:
    if not isinstance(raw_rows, list) or not raw_rows:
        raise EventTableError(f"{environment}/{tier} has no rows")
    rows: list[EventRow] = []
    covered: set[int] = set()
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
        overlap = covered.intersection(range(low, high + 1))
        if overlap:
            raise EventTableError(
                f"{environment}/{tier} rolls overlap at {sorted(overlap)[0]}"
            )
        covered.update(range(low, high + 1))
        where = f"{environment}/{tier} row {low}-{high}"
        event_id = _event_id(raw.get("id"), where)
        quiet = event_id == EVENT_QUIET_ID
        row = EventRow(
            low=low, high=high,
            event_id=event_id,
            premise=_premise(raw.get("premise"), where, quiet=quiet),
            minutes=_minutes(raw.get("minutes"), where),
            ops=_ops(raw.get("outcomes"), where),
        )
        if quiet and (row.minutes or row.ops):
            # "Nothing happened" cannot cost an afternoon or write a fact: the
            # author has written a contradiction, and the table would silently
            # pick one half of it.
            raise EventTableError(
                f"{where} is the quiet row and may not cost time or write anything"
            )
        rows.append(row)
    missing = sorted(set(range(ROLL_MIN, ROLL_MAX + 1)) - covered)
    if missing:
        # 和遭遇表同一条：缺一格就是"掷到这一格什么都没有"，而这一格没人写过。
        raise EventTableError(
            f"{environment}/{tier} leaves rolls uncovered, first: {missing[0]}"
        )
    return tuple(sorted(rows, key=lambda row: row.low))


def _event_id(value: Any, where: str) -> str:
    text = str(value or "").strip()
    if not _EVENT_ID_RE.fullmatch(text):
        raise EventTableError(f"{where} has an invalid id: {text!r}")
    return text


def _premise(value: Any, where: str, *, quiet: bool = False) -> str:
    text = str(value or "").strip()
    if not text:
        # 空 premise 等于没有：这一行就退化成"掷到了，但没人知道掷到了什么"。
        # 唯一的例外是无事档：它说的本来就是"什么也没发生"，不该被逼着编一句。
        if quiet:
            return ""
        raise EventTableError(f"{where} has no premise")
    return text


def _period_minutes(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int):
        raise EventTableError("period_minutes must be an integer")
    # 0 与"没写"同义：规范化后的记录会带默认值，往返一次不能变成非法。
    if not 0 <= int(value) <= MAX_EVENT_PERIOD_MINUTES:
        raise EventTableError(
            f"period_minutes must be 0..{MAX_EVENT_PERIOD_MINUTES}, got {value}"
        )
    return int(value)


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
            # 发东西要走奖励权威，进度要走冒险权威；一张路边的表两样都不该有。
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
        raise EventTableError(
            f"{where} may only set or remove a fact, not {name!r}"
        )
    key = str(raw.get("key") or "")
    if not _FACT_KEY_RE.fullmatch(key):
        raise EventTableError(f"{where} writes outside the road namespace: {key!r}")
    if name == "set_fact":
        value = raw.get("value")
        # 早一点拒绝，比走到半路才被写入口拒绝好：那时队伍已经出发了。
        if not isinstance(value, (bool, int, str)):
            raise EventTableError(f"{where} fact value must be a scalar: {key!r}")
    return dict(raw)


__all__ = [
    "EVENT_QUIET_ID",
    "EVENT_TABLE_ID",
    "EVENT_TABLE_KIND",
    "MAX_EVENT_MINUTES",
    "MAX_EVENT_PERIOD_MINUTES",
    "EventRow",
    "EventTable",
    "EventTableError",
    "RoadEvent",
    "sample_event",
    "sample_event_for",
]
