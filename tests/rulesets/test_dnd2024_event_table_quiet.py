"""J7b：让一张表自己管节奏——无事档与 ``period_minutes``。

守三件事：

1. **"什么也没发生"要有写法。** d100 必须填满，所以以前每一格都得编一个事件；
   作者写「4-6 无事」没有合法形状，只能塞一个假事件。
2. **周期与无事档必须成对。** 只声明周期、不能说出"无事"，闸门照旧掷，
   两层概率仍然相乘——这正是母计划 §4.5 要修的那个掉到 0.2 的问题。
3. **让位的只是概率，不是守卫。** 战斗中、待批请求、终点保护仍然拦。
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.content.contracts import (
    CatalogContractError,
    validate_event_table,
)
from src.rulesets.dnd2024.encounters.events import (
    EVENT_QUIET_ID,
    MAX_EVENT_PERIOD_MINUTES,
    EventTable,
    EventTableError,
)
from src.rulesets.dnd2024.encounters.rhythm import (
    EncounterTrace,
    JourneyState,
    PartyPulse,
    trigger_decision,
)
from src.rulesets.dnd2024.exploration.journey import roll_leg


class RecordingRng:
    """两把骰子分开记：闸门用 ``random()``，事件表用 ``randint()``。"""

    def __init__(self, *, gates: list[float] | None = None, d100: list[int] | None = None):
        self.gates = list(gates or [])
        self.d100 = list(d100 or [])
        self.gate_calls = 0

    def random(self) -> float:
        self.gate_calls += 1
        return self.gates.pop(0) if self.gates else 0.99

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.d100.pop(0) if self.d100 else minimum
        assert minimum <= value <= maximum, (value, minimum, maximum)
        return value


def _row(roll: tuple[int, int], **extra: object) -> dict:
    return {"roll": list(roll), "id": "some_event", "premise": "Something is here.", **extra}


def _rows(*, quiet: bool = True, quiet_cost: int = 0) -> list[dict]:
    """Three rows covering 1-100; the last one is the quiet one by default."""

    third = (
        {"roll": [81, 100], "id": EVENT_QUIET_ID, "premise": "", "minutes": quiet_cost}
        if quiet
        else _row((81, 100), id="doe_in_the_road")
    )
    return [_row((1, 40), id="cart_in_the_ditch"), _row((41, 80), id="wayside_shrine"), third]


def _table(rows: list[dict], *, period: int | None = None) -> EventTable:
    payload: dict = {
        "kind": "event_table",
        "id": "test_events",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": rows}},
    }
    if period is not None:
        payload["period_minutes"] = period
    return EventTable.from_entity(payload)


def _pulse() -> PartyPulse:
    return PartyPulse(size=4, hp_ratio=1.0, downed=0, levels=(1, 1, 1, 1))


def _trace() -> EncounterTrace:
    return EncounterTrace()


# ----------------------------------------------------------------------
# 1. 无事档是一种行，不是一种缺失
# ----------------------------------------------------------------------

def test_a_quiet_row_may_say_nothing_at_all() -> None:
    table = _table(_rows())

    quiet = table.rows("forest", "1-4")[2]

    assert quiet.quiet is True
    # 别的行必须写 premise；无事档不该被逼着编一句"路上很安静"。
    assert quiet.premise == ""
    assert table.quiet_rows == 1


def test_the_quiet_row_may_not_cost_time() -> None:
    with pytest.raises(EventTableError, match="quiet row"):
        _table(_rows(quiet_cost=120))


def test_the_quiet_row_may_not_write_a_fact() -> None:
    rows = _rows()
    rows[2]["outcomes"] = [
        {"type": "world_op", "op": {"op": "set_fact", "key": "road.quiet", "value": True}}
    ]
    with pytest.raises(EventTableError, match="quiet row"):
        _table(rows)


def test_an_ordinary_row_still_needs_a_premise() -> None:
    rows = _rows()
    rows[0]["premise"] = ""
    with pytest.raises(EventTableError, match="no premise"):
        _table(rows)


# ----------------------------------------------------------------------
# 2. 周期只在能说出"无事"时才成立
# ----------------------------------------------------------------------

@pytest.mark.parametrize("period", [-1, MAX_EVENT_PERIOD_MINUTES + 1, True, "480", 1.5])
def test_period_must_be_a_whole_number_of_minutes(period: object) -> None:
    with pytest.raises(EventTableError, match="period_minutes"):
        _table(_rows(), period=period)  # type: ignore[arg-type]


def test_a_normalised_zero_means_the_period_was_never_declared() -> None:
    # 校验器把记录写回目录时会带默认值；往返一次不能变成非法。
    assert _table(_rows(), period=0).paces_itself() is False


def test_period_and_a_quiet_row_together_pace_the_table() -> None:
    assert _table(_rows(), period=480).paces_itself() is True


def test_a_period_without_a_quiet_row_does_not_pace_anything() -> None:
    # 让位的前提少一半：表说"我管节奏"，却永远说不出"无事"。
    assert _table(_rows(quiet=False), period=480).paces_itself() is False


def test_a_quiet_row_without_a_period_still_leaves_pacing_to_the_gate() -> None:
    assert _table(_rows()).paces_itself() is False


def test_the_loader_refuses_a_period_that_would_never_take_effect() -> None:
    record = {
        "event_id": "half_paced",
        "environments": {"forest": {"1-4": _rows(quiet=False)}},
        "period_minutes": 480,
    }

    with pytest.raises(CatalogContractError, match=EVENT_QUIET_ID):
        validate_event_table(record)


def test_the_loader_keeps_the_period_it_accepted() -> None:
    record = {
        "event_id": "paced",
        "environments": {"forest": {"1-4": _rows()}},
        "period_minutes": 480,
    }

    assert validate_event_table(record)["period_minutes"] == 480


# ----------------------------------------------------------------------
# 3. 闸门让出概率，守卫一个不放
# ----------------------------------------------------------------------

def test_a_self_paced_gate_does_not_spend_a_roll() -> None:
    rng = RecordingRng()

    decision = trigger_decision(
        JourneyState(segments=2), _pulse(), _trace(), rng, self_paced=True,
    )

    assert rng.gate_calls == 0
    # roll = 0 而不是 -1：这一段被问过了，重放时不能算"门拦下"。
    assert decision.roll == 0.0
    assert decision.trigger is False
    assert decision.reason == "self_paced"


def test_self_pacing_does_not_excuse_the_guards() -> None:
    decision = trigger_decision(
        JourneyState(segments=2), _pulse(), _trace(), RecordingRng(),
        combat_status="active", self_paced=True,
    )

    assert decision.roll == -1.0
    assert decision.reason == "in_combat"


def test_a_paced_table_answers_every_segment_itself() -> None:
    rng = RecordingRng(d100=[10, 50, 90])

    leg = roll_leg(
        _pulse(), _trace(), rng,
        segments=3, events=_table(_rows(), period=480), event_environment="forest",
    )

    assert leg.rolled == 3
    assert leg.triggered == 0
    assert rng.gate_calls == 0
    assert [event["id"] for event in leg.events] == [
        "cart_in_the_ditch", "wayside_shrine", EVENT_QUIET_ID,
    ]
    assert leg.extra_minutes == 0


def test_an_unpaced_table_still_asks_the_gate() -> None:
    rng = RecordingRng(gates=[0.99], d100=[10])

    leg = roll_leg(
        _pulse(), _trace(), rng,
        segments=1, events=_table(_rows()), event_environment="forest",
    )

    assert rng.gate_calls == 1
    assert leg.rolled == 1
    assert leg.triggered == 0


def test_a_paced_leg_still_stops_for_a_fight() -> None:
    rng = RecordingRng(d100=[10])

    leg = roll_leg(
        _pulse(), _trace(), rng,
        segments=2, events=_table(_rows(), period=480), event_environment="forest",
        combat_status="active",
    )

    # 守卫拦下：这一段没被问过，队伍也不在路上出事。
    assert leg.rolled == 0
    assert leg.events == ()
