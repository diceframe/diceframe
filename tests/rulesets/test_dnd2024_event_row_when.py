"""J10：行级 ``when`` 是覆盖，不是加权。

守四件事：

1. **兜底永远存在。** 每个 d100 值至少有一条不带条件的行，任何条件下都有答案。
2. **重叠只在带条件时合法。** 两条无条件的行压在同一格上，前一条永远掷不到。
3. **后声明者胜。** 同一格里多条条件同时成立时，写作顺序就是覆盖顺序。
4. **不知道时刻就不猜。** ``night=None`` 时条件行不参与，回落兜底。

不进本片的：天气、季节、``where`` 过滤——它们没有生产者，写了键只会静默失效。
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.encounters.composition import TableLayer, compose_table
from src.rulesets.dnd2024.encounters.events import (
    EncounterTable,
    EventTableError,
    is_night,
    sample_event,
)
from src.rulesets.dnd2024.encounters.rhythm import EncounterTrace, PartyPulse
from src.rulesets.dnd2024.exploration.journey import roll_leg


class RecordingRng:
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


def _row(roll: tuple[int, int], event_id: str, **extra: object) -> dict:
    return {"roll": list(roll), "id": event_id, "premise": "Something is here.", **extra}


def _table(rows: list[dict]) -> EncounterTable:
    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "test_events",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": rows}},
    })


def _sampled(rows: list[dict], roll: int, night: bool | None) -> str:
    table = _table(rows)
    return sample_event(table, "forest", "1-4", RecordingRng(d100=[roll]), night=night).event_id


def _pulse() -> PartyPulse:
    return PartyPulse(size=1, hp_ratio=1.0, downed=0, levels=(1,))


# ----------------------------------------------------------------------
# 没有条件行时，一切照旧
# ----------------------------------------------------------------------


def test_a_table_without_when_behaves_the_same() -> None:
    rows = [_row((1, 50), "cart"), _row((51, 100), "shrine")]

    for night in (True, False, None):
        assert _sampled(rows, 10, night) == "cart"
        assert _sampled(rows, 90, night) == "shrine"


# ----------------------------------------------------------------------
# 覆盖
# ----------------------------------------------------------------------


def test_a_night_row_overrides_its_slot_only_at_night() -> None:
    rows = [
        _row((1, 100), "quiet_road"),
        _row((1, 50), "wolves_in_the_dark", when={"time": "night"}),
    ]

    assert _sampled(rows, 10, True) == "wolves_in_the_dark"
    assert _sampled(rows, 10, False) == "quiet_road"
    # 不知道时刻：不猜，回落兜底。
    assert _sampled(rows, 10, None) == "quiet_road"
    # 条件不覆盖的格子仍是兜底。
    assert _sampled(rows, 80, True) == "quiet_road"


def test_the_later_row_wins_when_both_conditions_hold() -> None:
    rows = [
        _row((1, 100), "quiet_road"),
        _row((1, 50), "wolves", when={"time": "night"}),
        _row((1, 50), "wolves_and_rain", when={"time": "night"}),
    ]

    assert _sampled(rows, 10, True) == "wolves_and_rain"


def test_a_day_row_and_a_night_row_split_the_same_slot() -> None:
    rows = [
        _row((1, 100), "quiet_road"),
        _row((1, 100), "night_camp", when={"time": "night"}),
        _row((1, 100), "day_cart", when={"time": "day"}),
    ]

    assert _sampled(rows, 10, True) == "night_camp"
    assert _sampled(rows, 10, False) == "day_cart"
    assert _sampled(rows, 10, None) == "quiet_road"


# ----------------------------------------------------------------------
# 装载期拒绝
# ----------------------------------------------------------------------


def test_two_unconditional_rows_on_one_number_are_refused() -> None:
    rows = [_row((1, 60), "cart"), _row((50, 100), "shrine")]

    with pytest.raises(EventTableError, match="overlap without a 'when'"):
        _table(rows)


def _compose(rows: list[dict]) -> EncounterTable:
    return compose_table("forest", [TableLayer("biome", _table(rows), "forest")]).table


def test_a_number_without_a_fallback_is_refused_at_composition() -> None:
    """单层可以把兜底留给下层；合成完仍没有无条件行，就是这一格没人兜。"""

    rows = [
        _row((1, 50), "quiet_road"),
        _row((1, 100), "night_camp", when={"time": "night"}),
    ]

    with pytest.raises(EventTableError, match="51 without a fallback row"):
        _compose(rows)


def test_a_number_nobody_wrote_is_still_reported_as_uncovered_at_composition() -> None:
    rows = [_row((1, 50), "cart")]

    with pytest.raises(EventTableError, match="uncovered, first: 51"):
        _compose(rows)


def test_an_unknown_when_key_is_refused() -> None:
    rows = [_row((1, 100), "quiet_road", when={"weather": "rain"})]

    with pytest.raises(EventTableError, match="unsupported key: 'weather'"):
        _table(rows)


def test_an_unknown_when_value_is_refused() -> None:
    rows = [_row((1, 100), "quiet_road", when={"time": "dusk"})]

    with pytest.raises(EventTableError, match="when.time must be one of"):
        _table(rows)


# ----------------------------------------------------------------------
# 昼夜的定义只有一份
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("minute", "expected"),
    [
        (0, True),          # 午夜
        (359, True),        # 05:59
        (360, False),       # 06:00
        (1079, False),      # 17:59
        (1080, True),       # 18:00
        (1439, True),       # 23:59
        (1440 + 180, True),  # 次日 03:00
    ],
)
def test_is_night_boundaries(minute: int, expected: bool) -> None:
    assert is_night(minute) is expected


def test_roll_leg_judges_night_by_the_segment_start() -> None:
    rows = [
        _row((1, 100), "day_road"),
        _row((1, 100), "night_road", when={"time": "night"}),
    ]
    table = _table(rows)
    # 03:00 出发，走一小时：这一段整段都在夜里，所以覆盖行胜出。
    leg = roll_leg(
        _pulse(), EncounterTrace(), RecordingRng(gates=[0.0], d100=[10]),
        segments=1, table=table, environment="forest",
        start_minutes=180, total_minutes=60, nodes=("a", "b"), node_minutes=(0, 60),
    )

    assert leg.halt is not None
    assert leg.halt["scene"]["id"] == "night_road"


def test_the_same_road_by_day_is_the_fallback_row() -> None:
    rows = [
        _row((1, 100), "day_road"),
        _row((1, 100), "night_road", when={"time": "night"}),
    ]
    leg = roll_leg(
        _pulse(), EncounterTrace(), RecordingRng(gates=[0.0], d100=[10]),
        segments=1, table=_table(rows), environment="forest",
        start_minutes=600, total_minutes=60, nodes=("a", "b"), node_minutes=(0, 60),
    )

    assert leg.halt is not None
    assert leg.halt["scene"]["id"] == "day_road"
