"""J5：路上的事——一张 d100，写事实与时长，不写时钟也不写怪。

守四件事：

1. **事件行不能开战。** 表里没有 creature 字段；混进候选池等于让模型决定频率。
2. **事件不能写时钟。** `advance_time` 会绕过到期结算；时长走 `minutes`。
3. **事件只能写 `road.*` 事实。** 否则一行内容就能改 `actor:<uid>.location`。
4. **覆盖与遭遇表对齐。** 少一个档位不是"没有事件"，是内容漏了。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.encounters import (
    EVENT_TABLE_ID,
    MAX_EVENT_MINUTES,
    EventTable,
    EventTableError,
    load_event_table,
    load_table,
    sample_event,
)

ROOT = Path(__file__).resolve().parents[2]


class SequenceRng:
    """Deterministic rng: every call pops the next value."""

    def __init__(self, values: list[int]):
        self.values = list(values)
        self.calls = 0

    def randint(self, minimum: int, maximum: int) -> int:
        self.calls += 1
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum, (value, minimum, maximum)
        return value


def _row(roll: tuple[int, int], **extra) -> dict:
    return {"roll": list(roll), "id": "some_event", "premise": "Something is here.", **extra}


def _table(rows: list[dict], *, tiers: list[dict] | None = None) -> EventTable:
    return EventTable.from_entity({
        "kind": "event_table",
        "id": "test_events",
        "tiers": tiers if tiers is not None else [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": rows}},
    })


def _two_rows(**first: object) -> EventTable:
    """Two rows covering 1-100, so a single edit can be the failing change."""

    return _table([
        _row((1, 50), **first),
        _row((51, 100), id="quiet_road", premise="Nothing at all."),
    ])


# ----------------------------------------------------------------------
# coverage and shape
# ----------------------------------------------------------------------

def test_rows_must_cover_the_whole_d100() -> None:
    with pytest.raises(EventTableError, match="uncovered"):
        _table([_row((1, 99))])


def test_rows_must_not_overlap() -> None:
    with pytest.raises(EventTableError, match="overlap"):
        _table([_row((1, 60)), _row((60, 100))])


def test_a_row_needs_a_premise() -> None:
    with pytest.raises(EventTableError, match="premise"):
        _two_rows(premise="   ")


def test_an_event_id_is_a_canonical_word() -> None:
    with pytest.raises(EventTableError, match="id"):
        _two_rows(id="A Broken Axle")


def test_minutes_are_bounded() -> None:
    with pytest.raises(EventTableError, match="minutes"):
        _two_rows(minutes=MAX_EVENT_MINUTES + 1)


def test_minutes_cannot_go_backwards() -> None:
    with pytest.raises(EventTableError, match="minutes"):
        _two_rows(minutes=-30)


# ----------------------------------------------------------------------
# what a row may write
# ----------------------------------------------------------------------

def test_a_row_may_not_move_the_clock() -> None:
    """时长走 ``minutes``：``advance_time`` 会让到期事件被跳过。"""

    with pytest.raises(EventTableError, match="clock"):
        _two_rows(outcomes=[
            {"type": "world_op", "op": {"op": "advance_time", "minutes": 60}},
        ])


def test_a_row_may_not_write_outside_the_road_namespace() -> None:
    with pytest.raises(EventTableError, match="namespace"):
        _two_rows(outcomes=[
            {"type": "world_op", "op": {
                "op": "set_fact", "key": "actor:u1.location", "value": "beacon",
            }},
        ])


def test_a_row_may_not_grant_items() -> None:
    with pytest.raises(EventTableError, match="only write the world"):
        _two_rows(outcomes=[{"type": "item_reward", "ref": "item:rope"}])


def test_a_fact_value_is_a_scalar() -> None:
    with pytest.raises(EventTableError, match="scalar"):
        _two_rows(outcomes=[
            {"type": "world_op", "op": {
                "op": "set_fact", "key": "road.ford", "value": {"state": "out"},
            }},
        ])


def test_a_road_fact_is_accepted() -> None:
    table = _two_rows(outcomes=[
        {"type": "world_op", "op": {
            "op": "set_fact", "key": "road.ford_washed_out", "value": True,
        }},
    ])

    row = table.row_for("forest", "1-4", 1)

    assert row.ops == ({"op": "set_fact", "key": "road.ford_washed_out", "value": True},)


# ----------------------------------------------------------------------
# sampling
# ----------------------------------------------------------------------

def test_the_roll_picks_the_row_and_carries_its_outcome() -> None:
    table = _table([
        _row((1, 20), id="ford_washed_out", premise="The ford is gone.", minutes=240),
        _row((21, 100), id="empty_road", premise="Nothing but wind."),
    ])

    event = sample_event(table, "forest", "1-4", SequenceRng([11]))

    assert event.event_id == "ford_washed_out"
    assert event.premise == "The ford is gone."
    assert event.minutes == 240
    assert event.record(segment=2)["segment"] == 2


def test_a_tier_the_table_does_not_cover_raises() -> None:
    table = _table([_row((1, 100))])

    with pytest.raises(EventTableError, match="no tier"):
        table.rows("forest", "5-10")


# ----------------------------------------------------------------------
# the shipped content
# ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.fixture(scope="module")
def shipped(bundle):
    table = load_event_table(bundle, EVENT_TABLE_ID)
    assert table is not None, "the shipped pack must declare its road events"
    return table


def test_the_shipped_table_covers_every_roll(shipped) -> None:
    rows = shipped.rows("forest", "1-4")
    covered = [roll for row in rows for roll in range(row.low, row.high + 1)]
    assert sorted(covered) == list(range(1, 101))


def test_every_environment_has_the_same_tiers_as_the_encounter_table(
    bundle, shipped,
) -> None:
    """少一个档位不是"这段路没有事件"，是内容漏了。"""

    encounters = load_table(bundle, "srd_wilderness_tables")
    for environment, tiers in encounters.environments.items():
        assert environment in shipped.environments, environment
        assert set(tiers) == set(shipped.environments[environment]), environment


def test_every_shipped_row_writes_only_road_facts(shipped) -> None:
    for row in shipped.rows("forest", "1-4"):
        for op in row.ops:
            assert str(op["key"]).startswith("road."), row.event_id


def test_shipped_event_ids_are_unique(shipped) -> None:
    ids = [row.event_id for row in shipped.rows("forest", "1-4")]
    assert len(ids) == len(set(ids))


def test_a_pack_without_events_travels_anyway(bundle) -> None:
    assert load_event_table(bundle, "no_such_table") is None
