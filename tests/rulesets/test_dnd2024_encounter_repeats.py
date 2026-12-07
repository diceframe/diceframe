"""S9：同一场遭遇不该第四次一模一样地出现。

去重不是"换个随机数"，而是承认这张表说过什么：命中 `avoid`（最近几场
的阵容签名）时，行要么按作者写的 `escalates_to` 长大，要么这一格今晚不出。
升级只升一级——连续套娃就变成了无限生成器。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.encounters import (
    EncounterCandidateError,
    EncounterTable,
    EncounterTableError,
    load_budget,
    load_table,
    monster_records,
    roster_candidates,
    sample_escalation,
)

ROOT = Path(__file__).resolve().parents[2]
TABLE_ID = "srd_wilderness_tables"


class CycleRng:
    def __init__(self, values: list[int]):
        self.values = list(values)

    def randint(self, minimum: int, maximum: int) -> int:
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
def budget(bundle):
    return load_budget(bundle)


@pytest.fixture(scope="module")
def table(bundle):
    return load_table(bundle, TABLE_ID)


def _table_with(*rows: dict) -> EncounterTable:
    return EncounterTable.from_entity({
        "kind": "encounter_table",
        "id": "test_table",
        "environments": {"forest": {"1-4": list(rows)}},
    })


def _wolves(*, escalate: dict | None = None) -> dict:
    row = {
        "roll": [1, 100], "premise": "A carcass has dragged them out.",
        "entries": [{"creature": "wolf", "dice": "2"}],
    }
    if escalate is not None:
        row["escalates_to"] = escalate
    return row


def _signature(candidate) -> tuple[tuple[str, int], ...]:
    return tuple(sorted(
        (str(entry["creature_id"]), int(entry["count"])) for entry in candidate.roster
    ))


def test_a_row_with_no_escalation_is_skipped_when_repeated(
    budget, catalog,
) -> None:
    table = _table_with(_wolves())
    with pytest.raises(EncounterCandidateError):
        roster_candidates(
            table, budget, [3, 3, 3, 3], catalog, "forest", "1-4",
            CycleRng([1]), avoid=((("wolf", 2),),),
        )


def test_a_repeated_row_returns_as_its_authored_escalation(budget, catalog) -> None:
    table = _table_with(_wolves(escalate={
        "premise": "The pack has a leader now.",
        "entries": [{"creature": "dire-wolf", "dice": "1"}],
    }))
    candidates = roster_candidates(
        table, budget, [3, 3, 3, 3], catalog, "forest", "1-4",
        CycleRng([1]), limit=1, avoid=((("wolf", 2),),),
    )
    assert len(candidates) == 1
    assert _signature(candidates[0]) == (("dire-wolf", 1),)
    assert candidates[0].escalated is True
    assert candidates[0].premise == "The pack has a leader now."


def test_the_escalation_does_not_stack(budget, catalog) -> None:
    """升级只升一级：再命中 avoid 就跳过，而不是继续长大。"""

    table = _table_with(_wolves(escalate={
        "entries": [{"creature": "dire-wolf", "dice": "1"}],
    }))
    with pytest.raises(EncounterCandidateError):
        roster_candidates(
            table, budget, [3, 3, 3, 3], catalog, "forest", "1-4",
            CycleRng([1]), avoid=((("wolf", 2),), (("dire-wolf", 1),)),
        )


def test_the_variant_falls_back_to_the_rows_own_premise(budget, catalog) -> None:
    table = _table_with(_wolves(escalate={
        "entries": [{"creature": "dire-wolf", "dice": "1"}],
    }))
    row = table.row_for("forest", "1-4", 1)
    sampled = sample_escalation(
        row, budget, [3, 3, 3, 3], catalog, "forest", "1-4", CycleRng([1]),
    )
    assert sampled is not None
    assert sampled.escalated is True
    assert sampled.premise == "A carcass has dragged them out."


def test_a_row_without_escalation_samples_none(budget, catalog) -> None:
    table = _table_with(_wolves())
    row = table.row_for("forest", "1-4", 1)
    assert sample_escalation(
        row, budget, [3, 3, 3, 3], catalog, "forest", "1-4", CycleRng([1]),
    ) is None


def test_the_shipped_table_has_two_authored_escalations(table) -> None:
    wolves = table.row_for("forest", "1-4", 8)
    goblins = table.row_for("forest", "1-4", 33)
    assert wolves.escalates_to is not None
    assert [entry.creature for entry in wolves.escalates_to.entries] == [
        "dire-wolf", "wolf",
    ]
    assert goblins.escalates_to is not None
    assert [entry.creature for entry in goblins.escalates_to.entries] == [
        "goblin-boss", "goblin-warrior",
    ]


def test_a_malformed_escalation_is_refused_at_load() -> None:
    with pytest.raises(EncounterTableError):
        _table_with(_wolves(escalate={"entries": []}))


def test_the_single_environment_and_its_band_are_read_from_the_table(table) -> None:
    assert table.default_environment() == "forest"
    assert table.tier_for_levels([3, 3, 3, 3]) == "1-4"
    assert table.tier_for_levels([]) == ""


def test_two_environments_are_not_guessed() -> None:
    table = EncounterTable.from_entity({
        "kind": "encounter_table",
        "environments": {
            "forest": {"1-4": [_wolves()]},
            "swamp": {"1-4": [_wolves()]},
        },
    })
    assert table.default_environment() == ""
