"""S10：一张 d100 就是一次遭遇的开场，内容侧守四条。

1. **行不判断敌意。** ``present`` 说的是"谁在这里"，鹿和狼同形；开不开打由桌面定。
2. **行不能写时钟。** ``advance_time`` 会绕过到期结算；时长走 ``minutes``，
   而且要到 resume 时才结算，不在停点结算。
3. **行只能写 `road.*` 事实。** 否则一行内容就能改 `actor:<uid>.location`。
4. **单层可以不满；合成后的表要铺满抽骰空间，且每格有无条件兜底。** 少一格不是
   "路上没事"，是内容漏了——但那一格可以由下层（内核 default / 地形 / 模组）来填。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.encounters import (
    EVENT_TABLE_ID,
    MAX_EVENT_MINUTES,
    EncounterTable,
    EventTableError,
    load_event_table,
    monster_records,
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


def _table(rows: list[dict], *, tiers: list[dict] | None = None) -> EncounterTable:
    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "test_events",
        "tiers": tiers if tiers is not None else [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": rows}},
    })


def _two_rows(**first: object) -> EncounterTable:
    """Two rows covering 1-100, so a single edit can be the failing change."""

    return _table([
        _row((1, 50), **first),
        _row((51, 100), id="wind_in_the_tops", premise="Nothing but wind."),
    ])


# ----------------------------------------------------------------------
# coverage and shape
# ----------------------------------------------------------------------

def test_a_single_layer_may_leave_rolls_for_a_lower_layer() -> None:
    """一层只写自己的格：1–99 只写一行是合法的，空白留给合成时的下层填。"""

    table = _table([_row((1, 99))])

    assert [row.id for row in table.rows("forest", "1-4")] == ["some_event"]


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
    """单层（default / forest）可以不满，合成后的表必须铺满 1–100。"""

    from src.rulesets.dnd2024.encounters.composition import compose_journey_table

    for environment in ("default", "forest"):
        table = compose_journey_table(environment=environment, builtin=shipped).table
        rows = table.rows(environment, "1-4")
        covered = [roll for row in rows for roll in range(row.low, row.high + 1)]
        assert sorted(covered) == list(range(1, 101)), environment


def test_the_shipped_forest_is_a_layer_on_top_of_the_common_one(shipped) -> None:
    """forest 只写林地特有的行；渡口、神社、商队、绞架这些通用格来自 default。"""

    forest = {row.id for row in shipped.rows("forest", "1-4")}
    default = {row.id for row in shipped.rows("default", "1-4")}

    assert {"deer_crossing", "brown_bear_territory", "charcoal_burners"} <= forest
    assert {"ford_washed_out", "roadside_shrine", "merchant_caravan", "crossroads_gallows"} <= default
    assert not (forest & default)


def test_the_shipped_rows_keep_their_sentence_and_their_absence(
    shipped,
) -> None:
    """两种行都要在：有人物的，和只有一句话的。少一种就是把场景又变回遭遇。"""

    rows = shipped.rows("forest", "1-4") + shipped.rows("default", "1-4")
    assert any(row.present for row in rows), "no row may bring anyone"
    assert any(not row.present for row in rows), "every row brings someone"


def test_every_shipped_creature_exists_in_the_catalog(bundle, shipped) -> None:
    """掷到一个目录里没有的名字，是这张表坏了，不是这一场没有敌人。"""

    catalog = monster_records(bundle)
    for environment in ("default", "forest"):
        for row in shipped.rows(environment, "1-4"):
            for being in row.present:
                assert being.creature in catalog, (row.id, being.creature)


def test_every_shipped_row_writes_only_road_facts(shipped) -> None:
    for environment in ("default", "forest"):
        for row in shipped.rows(environment, "1-4"):
            for op in row.ops:
                assert str(op["key"]).startswith("road."), row.event_id


def test_shipped_event_ids_are_unique(shipped) -> None:
    ids = [
        row.event_id
        for environment in ("default", "forest")
        for row in shipped.rows(environment, "1-4")
    ]
    assert len(ids) == len(set(ids))


def test_a_pack_without_events_travels_anyway(bundle) -> None:
    assert load_event_table(bundle, "no_such_table") is None
