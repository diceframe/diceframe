"""S7：候选——表只给"能打的几条"，不给"凑数的三条"。

候选的质量由三条排除法决定，每一条都必须单独守住：

* 超预算的行不是"难"，是打不起来；
* 被硬门拒的 roster 交给模型就是陷阱，门会当场把它砸回去；
* 表很窄时少给几条，绝不"再掷到凑满为止"——那是用骰子配比例。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.encounters import (
    EncounterCandidateError,
    EncounterTable,
    load_budget,
    load_table,
    monster_records,
    roster_candidates,
)

ROOT = Path(__file__).resolve().parents[2]
TABLE_ID = "srd_wilderness_tables"


class CycleRng:
    """Scripted d100 rolls, cycled; every other range gets its minimum."""

    def __init__(self, values: list[int]):
        self.values = list(values)
        self.calls = 0

    def randint(self, minimum: int, maximum: int) -> int:
        self.calls += 1
        if maximum != 100 or not self.values:
            return minimum
        value = self.values.pop(0)
        assert minimum <= value <= maximum, (value, minimum, maximum)
        self.values.append(value)
        return value


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.fixture(scope="module")
def catalog(bundle):
    return monster_records(bundle)


@pytest.fixture(scope="module")
def table(bundle):
    return load_table(bundle, TABLE_ID)


@pytest.fixture(scope="module")
def budget(bundle):
    return load_budget(bundle)


def _custom_table(rows: list[dict]) -> EncounterTable:
    return EncounterTable.from_entity({
        "kind": "encounter_table",
        "id": "test_table",
        "environments": {"forest": {"1-4": rows}},
    })


def _row(low, high, premise, entries):
    return {
        "roll": [low, high],
        "premise": premise,
        "entries": entries,
    }


def test_three_offers_are_three_different_encounters(table, budget, catalog) -> None:
    candidates = roster_candidates(
        table, budget, [3, 3, 3, 3], catalog, "forest", "1-4", CycleRng([1, 40, 75]),
    )
    signatures = {
        tuple(sorted((str(e["creature_id"]), int(e["count"])) for e in candidate.roster))
        for candidate in candidates
    }
    assert len(candidates) == 3
    assert len(signatures) == 3


def test_a_row_that_cannot_be_afforded_is_never_offered(budget, catalog) -> None:
    # 一条龙与一只食人魔对两名 1 级角色都远超上限；只有哥布林那一行能打。
    table = _custom_table([
        _row(1, 40, "A shadow with wings.", [{"creature": "black-dragon-wyrmling", "dice": "1"}]),
        _row(41, 70, "Something heavy in the brush.", [{"creature": "ogre", "dice": "1"}]),
        _row(71, 100, "Goblins on the trail.", [{"creature": "goblin-warrior", "dice": "2"}]),
    ])
    candidates = roster_candidates(
        table, budget, [1, 1], catalog, "forest", "1-4", CycleRng([1, 41, 90]),
    )
    assert [candidate.roster for candidate in candidates] == [
        ({"creature_id": "goblin-warrior", "count": 2},),
    ]
    assert candidates[0].verdict.blocked is False


def test_a_slice_with_no_runnable_row_is_an_error(budget, catalog) -> None:
    # 只有打不起来的那一行：宁可说"没有遭遇"，也不给一条注定被拒/被削的选项。
    table = _custom_table([
        _row(1, 100, "Something far past this party.", [{"creature": "ogre", "dice": "2"}]),
    ])
    with pytest.raises(EncounterCandidateError):
        roster_candidates(table, budget, [1, 1], catalog, "forest", "1-4", CycleRng([1]))


def test_a_narrow_table_offers_fewer_rather_than_repeating(budget, catalog) -> None:
    table = _custom_table([
        _row(1, 50, "A herd breaks cover.", [{"creature": "deer", "dice": "2"}]),
        _row(51, 100, "Goblins on the trail.", [{"creature": "goblin-warrior", "dice": "2"}]),
    ])
    candidates = roster_candidates(
        table, budget, [1, 1], catalog, "forest", "1-4", CycleRng([10, 60]),
    )
    assert len(candidates) == 2


def test_a_repeated_roll_does_not_become_a_second_option(budget, catalog) -> None:
    # 同一行掷两次是同一场遭遇；前因一样，人数也一样，给两遍只是让模型做无意义的选择。
    table = _custom_table([
        _row(1, 100, "Goblins on the trail.", [{"creature": "goblin-warrior", "dice": "2"}]),
    ])
    candidates = roster_candidates(
        table, budget, [1, 1], catalog, "forest", "1-4", CycleRng([10]),
    )
    assert len(candidates) == 1


def test_an_unknown_slice_is_an_error_not_an_empty_list(budget, catalog, table) -> None:
    from src.rulesets.dnd2024.encounters import EncounterTableError

    with pytest.raises(EncounterTableError):
        roster_candidates(table, budget, [1, 1], catalog, "underdark", "1-4", CycleRng([1]))


def test_describe_names_creatures_but_never_offers_their_ids(
    table, budget, catalog,
) -> None:
    candidate = roster_candidates(
        table, budget, [3, 3, 3, 3], catalog, "forest", "1-4", CycleRng([1]),
    )[0]
    described = candidate.describe(catalog)
    assert described["id"] == candidate.candidate_id
    assert described["premise"] == candidate.premise
    assert described["roster"], "a candidate must say who is in it"
    assert set(described["roster"][0]) == {"name", "cr", "count"}
    assert all(isinstance(line["count"], int) for line in described["roster"])
