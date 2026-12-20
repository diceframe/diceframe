"""The one authority for D&D time conversion.

The game uses two clocks, not two units: combat runs on turns (a round is
six seconds), the world runs on minutes (``world_state.clock``).  Both are
kept; this leaf module only owns the ratio between them and the conversion
helpers so no other module re-declares ``10`` / ``600`` or parses a duration
code a second time.

It must not import anything from the ruleset: ``combat.primitives`` and
``spells.duration`` both depend on it.
"""

from __future__ import annotations

import re

SECONDS_PER_ROUND = 6
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 60 * SECONDS_PER_MINUTE
MINUTES_PER_HOUR = 60
HOURS_PER_DAY = 24
#: One minute is ten rounds -- derived, never a second literal.
ROUNDS_PER_MINUTE = SECONDS_PER_MINUTE // SECONDS_PER_ROUND
ROUNDS_PER_HOUR = ROUNDS_PER_MINUTE * MINUTES_PER_HOUR
MINUTES_PER_DAY = HOURS_PER_DAY * MINUTES_PER_HOUR
ROUNDS_PER_DAY = HOURS_PER_DAY * ROUNDS_PER_HOUR

#: ``n_unit`` forms and prose like ``"Concentration, up to 1 hour"``.  The
#: duration units are round / minute / hour / day; a day is 24 hours (the rule
#: spells print "up to 1 day", e.g. Find the Path, and it must not parse as
#: "no length" -- an unparseable concentration length is dropped from the dock).
_UNIT_RE = re.compile(r"(?<![a-z])(round|minute|min|hour|hr|day)s?(?![a-z])")

_WORDED_DURATIONS: dict[str, int] = {
    "one_round": 1,
    "one_minute": ROUNDS_PER_MINUTE,
    "one_hour": ROUNDS_PER_HOUR,
    "one_day": ROUNDS_PER_DAY,
}

#: One casting-time expression: optional count then unit.  ``bonus action`` /
#: ``reaction`` are action-economy spellings of one round (six seconds), not
#: zero and not a different length.
_CASTING_TIME_RE = re.compile(
    r"^(?:(?P<count>\d+)\s+)?"
    r"(?P<unit>bonus\s+action|action|reaction|round|minute|min|hour|hr|second|sec)s?$"
)


def duration_turns(code: str) -> int | None:
    """How many of the holder's turns a duration code covers.

    ``None`` means "not a length" -- ``concentration``, ``caster_next_turn_end``
    and friends say *what* ends an effect, not how long it runs.  Callers must
    treat ``None`` as "no turn counter", never as "zero turns": a counter of 0
    reads to the expiry sweep as "already over", which is how a condition with
    a missing deadline would vanish on the turn it was applied.

    Two spellings of one fact are both accepted (``one_minute`` from the feature
    catalogue, ``1_minute`` from the spell catalogue) because collapsing them
    would rewrite event text that clients and tests already read.
    """

    text = str(code or "").strip().lower().replace(" ", "_")
    if not text:
        return None
    if text in _WORDED_DURATIONS:
        return _WORDED_DURATIONS[text]
    match = _UNIT_RE.search(text)
    if not match:
        return None
    digits = "".join(ch for ch in text[: match.start()] if ch.isdigit())
    count = int(digits) if digits else 1
    unit = match.group(1)
    if unit == "round":
        return count
    if unit in {"minute", "min"}:
        return count * ROUNDS_PER_MINUTE
    if unit in {"hour", "hr"}:
        return count * ROUNDS_PER_HOUR
    return count * ROUNDS_PER_DAY


def rounds_to_minutes(rounds: int) -> int:
    """Whole minutes in ``rounds``, rounding down (fewer than ten rounds is 0).

    This is the in-combat rule for the world-clock deadline: only a duration
    that covers a full minute gets an ``expires_at_minute`` stamp.
    """

    return max(0, int(rounds)) // ROUNDS_PER_MINUTE


def rounds_to_minutes_ceil(rounds: int) -> int:
    """Minutes needed to cover ``rounds``, rounding up; never 0 for a length.

    Field (out-of-combat) effects use this: one round still occupies the
    current minute instead of rounding down to "no deadline at all".
    """

    value = max(0, int(rounds))
    return (value + ROUNDS_PER_MINUTE - 1) // ROUNDS_PER_MINUTE


def rounds_to_whole_minutes(rounds: int) -> int:
    """Minutes only when ``rounds`` is an exact multiple of a minute, else 0.

    Display/prose conversion (``Duration.minutes``): 3 rounds is not 0.3
    minutes and must not be rewritten as ``1_minute``.
    """

    value = int(rounds)
    return value // ROUNDS_PER_MINUTE if value > 0 and value % ROUNDS_PER_MINUTE == 0 else 0


def rounds_to_whole_hours(rounds: int) -> int:
    """Hours only when ``rounds`` is an exact multiple of an hour, else 0."""

    value = int(rounds)
    return value // ROUNDS_PER_HOUR if value > 0 and value % ROUNDS_PER_HOUR == 0 else 0


def duration_code_to_minutes(code: str) -> int | None:
    """World minutes a duration code needs, rounded up; ``None`` if not a length.

    ``None`` (``concentration``, ``until_dispelled``) means "no clock deadline",
    never 0.  A real length never becomes 0: ``1_round`` -> 1.
    """

    turns = duration_turns(code)
    if turns is None:
        return None
    return rounds_to_minutes_ceil(turns)


def seconds_to_minutes_ceil(seconds: int) -> int:
    """Minutes needed to cover ``seconds``, rounding up; 0 stays 0.

    Callers decide whether a cost crosses the one-minute threshold before
    advancing the world clock (see ``action_clock_advance_minutes``); this
    only does the division.
    """

    value = max(0, int(seconds))
    return (value + SECONDS_PER_MINUTE - 1) // SECONDS_PER_MINUTE if value else 0


def action_clock_advance_minutes(seconds: int) -> int:
    """World-clock minutes an action costing ``seconds`` advances.

    Mirrors the shared transaction rule: below a full minute the world clock
    does not move; longer actions round up to whole minutes.  Deadlines an
    action stamps must be measured from the clock *after* that advance --
    otherwise a one-minute cast whose duration is one minute expires the
    instant it is cast.
    """

    value = max(0, int(seconds))
    return seconds_to_minutes_ceil(value) if value >= SECONDS_PER_MINUTE else 0


def casting_time_to_seconds(code: str) -> int | None:
    """Seconds a casting-time expression takes, or ``None`` when ambiguous.

    Accepts the spell catalogue's real spellings: ``Action``, ``Bonus Action``,
    ``Reaction, which you take ...``, ``Action or Ritual``, ``1 minute``,
    ``10 minutes``, ``1 hour``, ``8 hours``.  ``Ritual`` is not folded in here
    (the caller adds the ten-minute ritual surcharge); an expression that offers
    a choice between two lengths (``Action (Overgrowth) or 8 hours
    (Enrichment)``) is refused instead of guessing.
    """

    text = str(code or "").strip()
    if not text:
        return None
    head = text.split(",", 1)[0].strip().lower()
    head = re.sub(r"\s+or\s+ritual$", "", head).strip()
    if " or " in head:
        return None
    match = _CASTING_TIME_RE.match(head)
    if not match:
        return None
    count = int(match.group("count") or 1)
    unit = match.group("unit")
    if unit in {"action", "bonus action", "reaction", "round"}:
        return count * SECONDS_PER_ROUND
    if unit in {"minute", "min"}:
        return count * SECONDS_PER_MINUTE
    if unit in {"hour", "hr"}:
        return count * SECONDS_PER_HOUR
    return count
