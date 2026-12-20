"""How long a cast actually lasts.

The catalogue states a *base* duration in whichever field the effect happens to
use -- rounds for a zone, a ``1_hour``-style code for a condition, hours for a
mark.  Everything that changes it (upcasting, Extended Spell, and later ritual
casting) must be applied on top of that base rather than written back into the
catalogue, so one authority answers "when does this end" for zones, conditions
and marks alike.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from ..timeunits import (
    MINUTES_PER_HOUR,
    ROUNDS_PER_HOUR,
    ROUNDS_PER_MINUTE,
    duration_turns,
    rounds_to_minutes_ceil,
    rounds_to_whole_hours,
    rounds_to_whole_minutes,
)

_MAX_MINUTES = 24 * MINUTES_PER_HOUR
_MAX_ROUNDS = 24 * ROUNDS_PER_HOUR


@dataclass(frozen=True)
class Duration:
    """A resolved duration, in the three units the engine actually uses."""

    rounds: int
    minutes: int
    hours: int
    #: 无法换算成秒数的原文（"concentration"、"until dispelled"）。保留它，
    #: 这类时长由持有者状态决定结束，不能被改写成 24 小时。
    raw: str = ""

    @property
    def total_rounds(self) -> int:
        """The whole duration in rounds.

        The three units are three spellings of one length, not three segments to
        add up: ``rounds`` says how the clock ticks while ``minutes`` / ``hours``
        say how long it runs. So the coarsest populated unit wins -- adding them
        would make ten rounds read as twenty.
        """

        if self.hours:
            return self.hours * ROUNDS_PER_HOUR
        if self.minutes:
            return self.minutes * ROUNDS_PER_MINUTE
        return self.rounds

    @property
    def permanent(self) -> bool:
        """Whether an event -- not a clock -- ends this duration.

        ``Until dispelled`` / ``Until dispelled or triggered`` / ``Until
        destroyed`` are lengths in the rules' eyes: they last until something
        ends them.  They must never be stored as 24 hours or collapsed into
        "no length we know of" -- callers that stamp deadlines read this flag
        and leave the deadline open instead.
        """

        text = self.raw.strip().lower().replace("_", " ")
        return text.startswith("until ") or "dispelled" in text

    def as_condition_text(self) -> str:
        """How this condition ends -- which is not always how long it lasts.

        This string is the reducer's answer to "when does this go away":
        ``concentration`` means the holder decides, ``target_turn_start`` means
        the clock does, ``1_minute`` means a minute passes. So the termination
        rule outranks the length -- writing ``1_hour`` for Hex would leave the
        condition standing after concentration breaks. The length is still
        available as ``hours`` / ``total_rounds`` for callers that need it.
        """

        if self.raw:
            return self.raw
        if self.hours:
            return f"{self.hours}_hour"
        if self.minutes:
            return f"{self.minutes}_minute"
        return f"{self.rounds}_round" if self.rounds else ""


def base(effect: Mapping[str, Any], spell: Mapping[str, Any] | None = None) -> Duration:
    """The catalogue's own duration, before any modifier.

    Three fields can carry it, and they answer different questions:

    * ``duration_rounds`` says the effect *advances in rounds*;
    * ``condition_duration`` says *what ends it* -- often only "concentration",
      which is a termination rule, not a length;
    * the spell's own ``duration`` text carries the real ceiling ("Concentration,
      up to 1 hour").

    So the first two must not short-circuit the third. Fog Cloud has
    ``duration_rounds: 10`` and "up to 1 hour"; reading only the rounds field
    makes a one-hour zone last ten rounds. Hex has ``condition_duration:
    "concentration"`` and "up to 1 hour"; reading only the code makes Extended
    Spell double nothing.
    """

    ceiling = _ceiling(spell)
    rounds = int(effect.get("duration_rounds", 0) or 0)
    if rounds:
        # 轮是推进单位，上限在 spell 里；两者取长的，并把三单位换算自洽，
        # 否则回合时钟读 rounds、世界时钟读 hours，会各说各话。
        if ceiling.total_rounds > rounds:
            return Duration(
                ceiling.total_rounds, ceiling.minutes, ceiling.hours, raw=ceiling.raw,
            )
        return Duration(rounds, rounds_to_whole_minutes(rounds), 0)
    code = str(effect.get("condition_duration") or "")
    if code:
        resolved = _from_code(code)
        # "concentration" / "target_turn_start" 只说明由什么结束。上限在 spell
        # 的 "up to X" 里；把上限补上，原文仍保留在 raw 里。
        if not resolved.total_rounds and ceiling.total_rounds:
            return Duration(
                ceiling.total_rounds, ceiling.minutes, ceiling.hours, raw=resolved.raw,
            )
        return resolved
    # 没有可换算的时长时，把原文原样带回：有些条件由其它事实结束（"到你
    # 下一回合开始"），把它写成 24 小时会让条件永远不消失。

    hours = int(effect.get("mark_duration_hours", 0) or 0)
    if hours:
        return Duration(0, hours * MINUTES_PER_HOUR, hours)
    text = str((spell or {}).get("duration") or "")
    resolved = _from_code(text)
    if not resolved.total_rounds and not resolved.raw:
        return Duration(0, 0, 0, raw=text)
    return resolved

def effective(
    effect: Mapping[str, Any],
    spell: Mapping[str, Any] | None = None,
    *,
    slot_level: int = 0,
    extended: bool = False,
) -> Duration:
    """Base duration plus every modifier that applies to *this* cast.

    Upcasting is read from the effect's own per-level increments, so a spell
    that lengthens with the slot says so in data instead of in code.  Extended
    Spell doubles whatever comes out, capped at 24 hours.
    """

    resolved = base(effect, spell)
    spell_level = int((spell or {}).get("level", 0) or 0)
    steps = max(0, int(slot_level) - spell_level) if spell_level else 0
    if steps:
        resolved = Duration(
            resolved.rounds + int(effect.get("upcast_duration_rounds", 0) or 0) * steps,
            resolved.minutes + int(effect.get("upcast_duration_minutes", 0) or 0) * steps,
            resolved.hours + int(effect.get("upcast_duration_hours", 0) or 0) * steps,
            raw=resolved.raw,
        )
    if extended:
        # 三单位一起翻倍并一起封顶；丢掉 ``raw`` 会把"由专注结束"抹成空字符串，
        # 而 Extended 最常落在正是这类法术上（Hex、Bless）。
        resolved = Duration(
            min(resolved.rounds * 2, _MAX_ROUNDS),
            min(resolved.minutes * 2, _MAX_MINUTES),
            min(resolved.hours * 2, 24),
            raw=resolved.raw,
        )
    return resolved


def zone_deadlines(
    resolved: Duration, *, round_now: int, minute_now: int,
) -> tuple[int, int]:
    """The two absolute deadlines a zone is stored with, in rounds and minutes.

    A zone lives in *rounds*, but ``turn.advanced`` fires once per actor, so a
    countdown spent there burns a round whenever anyone acts: the ten-round
    Grease of an eight-creature fight would be gone inside two rounds.  Stamping
    an absolute round and letting ``engine._zone_expiry_events`` compare it is
    what makes one round cost exactly one round.

    The minute deadline answers the other half of the same question.  A long
    rest advances the world clock without advancing a turn, so a zone carrying
    only a round deadline would never end outside initiative -- the comment on
    ``_zone_expiry_events`` already asks for both clocks, and spell zones were
    the ones not writing the second.

    Durations shorter than a minute round *up* on that second clock: ending a
    zone early would drop a settlement the spell promised.
    """

    # 解析不出轮数的时长（"until dispelled"）沿用原口径十轮，是另一条待办；
    # 这里只保证"能算出来的时长都按自己的单位算"。
    rounds = resolved.total_rounds or 10
    minutes = resolved.minutes or rounds_to_minutes_ceil(rounds)
    return round_now + rounds, minute_now + minutes


def _ceiling(spell: Mapping[str, Any] | None) -> Duration:
    """The spell's own stated duration, which is the real upper bound."""

    return _from_code(str((spell or {}).get("duration") or ""))


def _from_code(code: str) -> Duration:
    """A duration code, in the three units -- via the one table that owns it.

    Length codes (``1_minute``, ``one_hour``, ``10_round``) are read by
    :func:`timeunits.duration_turns`; this function only turns the turn count
    back into the units a caller displays.  Anything ``duration_turns`` refuses
    is a *termination rule* (``concentration``, ``caster_next_turn_end``) and is
    carried through as ``raw`` -- converting those to 24 hours would make the
    condition never end.
    """

    text = code.strip().lower().replace(" ", "_")
    if not text:
        return Duration(0, 0, 0)
    if text in {"instantaneous", "instant"}:
        return Duration(0, 0, 0)
    turns = duration_turns(text)
    if turns is None:
        return Duration(0, 0, 0, raw=code)
    # 只有整十轮才有等值的分钟写法：三轮就是三轮（写成 1_minute 会让条件
    # 多撑两个回合），二十五轮也不能被截成两分钟。
    minutes = rounds_to_whole_minutes(turns)
    hours = rounds_to_whole_hours(turns)
    if hours:
        return Duration(0, hours * MINUTES_PER_HOUR, hours)
    return Duration(turns, minutes, 0)
