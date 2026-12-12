"""S10：行模型本身——档位跨槽、在场者按骰子掷出来、一格一行。

这三件事以前散在「遭遇表」和「事件表」两个类型里，各有一套解析、各有一套覆盖检查。
合成一张表之后它们只有一个答案，这里把它们钉在一次：

1. `tiers` 让一行同时属于多个档位，不必在每个槽位抄一遍；
2. `rows(环境, 档位)` 把该档位能到的行聚在一起，`row_for` 再按 d100 与 `when` 收敛；
3. `present` 用行自己写的骰子掷出只数，固定只数不消耗随机数。
"""

from __future__ import annotations

import pytest

from src.rulesets.dnd2024.encounters import (
    EncounterRow,
    EncounterTable,
    EventTableError,
    sample_encounter,
)


class SequenceRng:
    def __init__(self, values: list[int]):
        self.values = list(values)
        self.calls = 0

    def randint(self, minimum: int, maximum: int) -> int:
        self.calls += 1
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum, (value, minimum, maximum)
        return value


def _row(roll: tuple[int, int], **extra) -> dict:
    return {
        "roll": list(roll), "id": "some_row", "premise": "Something is here.",
        **extra,
    }


def _table(rows: list[dict], *, tiers: list[dict] | None = None) -> EncounterTable:
    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "test_encounters",
        "tiers": tiers if tiers is not None else [
            {"id": "1-4", "levels": [1, 4]},
            {"id": "5-10", "levels": [5, 10]},
        ],
        "environments": {"forest": {"1-4": rows}},
    })


def _shared_tier_table() -> EncounterTable:
    """One row good at every level, plus one that only the low band reaches."""

    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "test_encounters",
        "tiers": [
            {"id": "1-4", "levels": [1, 4]},
            {"id": "5-10", "levels": [5, 10]},
        ],
        "environments": {"forest": {
            "1-4": [
                _row((1, 40), id="shrine", premise="A dry shrine."),
                _row((41, 100), id="deer", premise="A herd breaks cover.",
                     present=[{"creature": "deer", "dice": "2d6"}]),
            ],
            "5-10": [
                _row((1, 100), id="shrine", premise="A dry shrine."),
            ],
        }},
    })


def test_a_row_can_belong_to_every_band_at_once() -> None:
    table = _shared_tier_table()

    # 同一行在两个档位都能被抽到：内容不必把神社抄进每个槽位。
    for tier in ("1-4", "5-10"):
        ids = [row.id for row in table.rows("forest", tier)]
        assert "shrine" in ids


def test_a_band_reaches_only_its_own_slot_rows_plus_the_shared_ones() -> None:
    table = _shared_tier_table()

    low = {row.id for row in table.rows("forest", "1-4")}
    high = {row.id for row in table.rows("forest", "5-10")}

    assert low == {"shrine", "deer"}
    assert high == {"shrine"}


def test_the_shared_row_keeps_its_own_d100_slot() -> None:
    table = _shared_tier_table()

    assert table.row_for("forest", "5-10", 40).id == "shrine"
    assert table.row_for("forest", "1-4", 40).id == "shrine"
    assert table.row_for("forest", "1-4", 41).id == "deer"


def test_a_tier_slot_that_no_band_selects_is_refused() -> None:
    with pytest.raises(EventTableError, match="no tier slot"):
        _table([_row((1, 100), tiers=["5-10"])], tiers=[
            {"id": "1-4", "levels": [1, 4]},
        ])


def test_present_is_rolled_with_the_rows_own_dice() -> None:
    table = _table([_row((1, 100), id="wolves", present=[
        {"creature": "wolf", "dice": "2d4"},
    ])])

    scene = sample_encounter(table, "forest", "1-4", SequenceRng([1, 3, 4]))

    assert scene.id == "wolves"
    assert scene.present == ({"creature_id": "wolf", "count": 7},)


def test_a_fixed_count_spends_no_randomness() -> None:
    table = _table([_row((1, 100), id="bear", present=[
        {"creature": "brown-bear", "dice": "1"},
    ])])
    rng = SequenceRng([1])

    scene = sample_encounter(table, "forest", "1-4", rng)

    assert scene.present == ({"creature_id": "brown-bear", "count": 1},)
    # 只有 d100 那一次。
    assert rng.calls == 1


def test_a_row_may_bring_nobody() -> None:
    table = _table([_row((1, 100), id="ford", premise="The ford is gone.")])

    scene = sample_encounter(table, "forest", "1-4", SequenceRng([50]))

    assert scene.present == ()
    assert scene.has_present is False


def test_the_scene_record_carries_the_rolled_counts_not_the_dice() -> None:
    """重放不许再掷：账本里写的必须是掷出来的只数。"""

    table = _table([_row((1, 100), id="wolves", minutes=60, present=[
        {"creature": "wolf", "dice": "1d4"},
    ])])

    scene = sample_encounter(table, "forest", "1-4", SequenceRng([50, 2]))
    record = scene.record(segment=1)

    assert record["present"] == [{"creature_id": "wolf", "count": 2}]
    assert record["minutes"] == 60
    assert record["segment"] == 1


def test_every_row_is_a_row() -> None:
    table = _shared_tier_table()
    assert all(isinstance(row, EncounterRow) for row in table.rows("forest", "1-4"))


def test_an_unknown_environment_is_an_error() -> None:
    with pytest.raises(EventTableError, match="unknown environment"):
        _shared_tier_table().rows("swamp", "1-4")
