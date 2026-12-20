"""PR-1 of field actions: one authoritative time conversion.

One round is six seconds; ten rounds make a minute; an hour is sixty minutes.
Those ratios are defined once in ``timeunits`` and every existing module reads
them from there.  Two rules are pinned here beyond plain arithmetic:

* an unknown unit is ``None`` (the caller refuses), never guessed as zero;
* the field-side ceiling is never 0 for a real length (one round -> 1 minute),
  while the in-combat floor stays 0 below a full minute.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.rulesets.dnd2024.timeunits import (
    MINUTES_PER_HOUR,
    ROUNDS_PER_HOUR,
    ROUNDS_PER_MINUTE,
    SECONDS_PER_HOUR,
    SECONDS_PER_MINUTE,
    SECONDS_PER_ROUND,
    action_clock_advance_minutes,
    casting_time_to_seconds,
    duration_code_to_minutes,
    duration_turns,
    rounds_to_minutes,
    rounds_to_minutes_ceil,
    rounds_to_whole_hours,
    rounds_to_whole_minutes,
    seconds_to_minutes_ceil,
)

SRC = Path(__file__).resolve().parents[2] / "src" / "rulesets" / "dnd2024"


def test_the_ratio_is_derived_from_six_seconds() -> None:
    assert SECONDS_PER_ROUND == 6
    assert SECONDS_PER_MINUTE == 60
    assert SECONDS_PER_HOUR == 3600
    assert MINUTES_PER_HOUR == 60
    assert ROUNDS_PER_MINUTE == 10
    assert ROUNDS_PER_HOUR == 600
    assert ROUNDS_PER_MINUTE * SECONDS_PER_ROUND == SECONDS_PER_MINUTE
    assert ROUNDS_PER_HOUR * SECONDS_PER_ROUND == SECONDS_PER_HOUR


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("1_round", 1),
        ("one_round", 1),
        ("3 rounds", 3),
        ("1_minute", 10),
        ("one_minute", 10),
        ("10_minute", 100),
        ("up to 10 minutes", 100),
        ("1_hour", 600),
        ("one_hour", 600),
        ("1_hour", 600),
        ("Concentration, up to 1 hour", 600),
        ("Concentration, up to 6 rounds", 6),
        ("1_day", 14400),
        ("Concentration, up to 1 day", 14400),
    ],
)
def test_duration_code_to_turns(code: str, expected: int) -> None:
    assert duration_turns(code) == expected


@pytest.mark.parametrize(
    "code",
    ["", "concentration", "until_dispelled", "caster_next_turn_end", "instantaneous"],
)
def test_duration_code_without_a_length_is_none(code: str) -> None:
    assert duration_turns(code) is None
    assert duration_code_to_minutes(code) is None


@pytest.mark.parametrize(
    ("rounds", "expected"),
    [(0, 0), (1, 0), (9, 0), (10, 1), (11, 1), (600, 60), (-1, 0)],
)
def test_in_combat_floor_needs_a_full_minute(rounds: int, expected: int) -> None:
    assert rounds_to_minutes(rounds) == expected


@pytest.mark.parametrize(
    ("rounds", "expected"),
    [(0, 0), (1, 1), (6, 1), (9, 1), (10, 1), (11, 2), (600, 60), (-1, 0)],
)
def test_field_ceiling_never_drops_a_real_length_to_zero(rounds: int, expected: int) -> None:
    assert rounds_to_minutes_ceil(rounds) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("1_round", 1),
        ("6_round", 1),
        ("10_round", 1),
        ("11_round", 2),
        ("1_minute", 1),
        ("10_minute", 10),
        ("1_hour", 60),
        ("Concentration, up to 1 hour", 60),
        ("Concentration, up to 6 rounds", 1),
        ("Concentration, up to 1 day", 1440),
    ],
)
def test_duration_code_to_minutes_ceils(code: str, expected: int) -> None:
    assert duration_code_to_minutes(code) == expected


def test_whole_unit_helpers_only_convert_exact_multiples() -> None:
    assert rounds_to_whole_minutes(10) == 1
    assert rounds_to_whole_minutes(3) == 0
    assert rounds_to_whole_minutes(25) == 0
    assert rounds_to_whole_hours(600) == 1
    assert rounds_to_whole_hours(590) == 0
    assert rounds_to_whole_hours(59) == 0


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("Action", 6),
        ("Bonus Action", 6),
        ("1 action", 6),
        ("Reaction", 6),
        ("Reaction, which you take when you are hit by an attack roll", 6),
        (
            "Bonus Action, which you take immediately after hitting a target "
            "with a Melee weapon or an Unarmed Strike",
            6,
        ),
        ("Action or Ritual", 6),
        ("1 minute", 60),
        ("1 minute or Ritual", 60),
        ("10 minutes", 600),
        ("10 minutes or Ritual", 600),
        ("1 hour", 3600),
        ("1 hour or Ritual", 3600),
        ("8 hours", 28800),
        ("12 hours", 43200),
        ("24 hours", 86400),
        ("1 round", 6),
        ("10 rounds", 60),
        ("2 seconds", 2),
    ],
)
def test_casting_time_spellings_from_the_catalogue(code: str, expected: int) -> None:
    assert casting_time_to_seconds(code) == expected


@pytest.mark.parametrize(
    "code",
    [
        "",
        "Special",
        "Action (Overgrowth) or 8 hours (Enrichment)",
        "1 day",
        "ten minutes",
    ],
)
def test_ambiguous_or_unknown_casting_time_is_none_not_a_guess(code: str) -> None:
    assert casting_time_to_seconds(code) is None


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, 0), (6, 1), (59, 1), (60, 1), (61, 2), (600, 10)],
)
def test_seconds_to_minutes_ceil(seconds: int, expected: int) -> None:
    assert seconds_to_minutes_ceil(seconds) == expected


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, 0), (6, 0), (59, 0), (60, 1), (61, 2), (119, 2), (600, 10), (606, 11)],
)
def test_action_clock_advance_matches_the_transaction_rule(
    seconds: int, expected: int,
) -> None:
    assert action_clock_advance_minutes(seconds) == expected
    # The shared transaction uses exactly this expression; if one moves the
    # other must too or deadlines stamped by the engine drift from the clock.
    assert expected == ((seconds + 59) // 60 if seconds >= 60 else 0)


def test_ratio_constants_are_declared_only_in_timeunits() -> None:
    patterns = (
        r"(?m)^\s*(?:_?ROUNDS_PER_(?:MINUTE|HOUR))\s*=\s*\d",
        r"(?m)^\s*ONE_MINUTE_ROUNDS\s*=\s*10\b",
        r"\brounds\s*//\s*10\b",
        r"\b\d+\s*\*\s*600\b",
    )
    offenders: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "timeunits.py":
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in patterns:
            if re.search(pattern, text):
                offenders.append(f"{path.relative_to(SRC)} :: {pattern}")
    assert offenders == []


def test_duration_helpers_still_agree_with_the_catalogue_units() -> None:
    """The display side (spells.duration) keeps its exact-multiple rule."""

    from src.rulesets.dnd2024.spells.duration import Duration, base

    resolved = base({"duration_rounds": 3})
    assert resolved.rounds == 3
    assert resolved.minutes == 0
    assert resolved.total_rounds == 3
    one_minute = base({"duration_rounds": 10})
    assert one_minute.minutes == 1
    assert one_minute.total_rounds == 10
    hour = Duration(0, 60, 1)
    assert hour.total_rounds == 600
    assert hour.as_condition_text() == "1_hour"
    # A day is a length (1440 minutes), not "no length": Find the Path's
    # "Concentration, up to 1 day" must reach the dock with a real ceiling.
    day = base({}, {"duration": "Concentration, up to 1 day"})
    assert day.total_rounds == 14400
    assert day.minutes == 24 * MINUTES_PER_HOUR
    assert day.permanent is False
    # Until dispelled is the opposite: a duration with no clock deadline.
    assert base({}, {"duration": "Until dispelled"}).permanent is True
    assert base({}, {"duration": "Until dispelled or triggered"}).permanent is True
    assert base({}, {"duration": "Instantaneous"}).permanent is False
