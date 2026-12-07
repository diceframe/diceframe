"""S6：遭遇表——"谁在这里"，按行掷，不算配比。"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.encounters import (
    EncounterTableError,
    load_budget,
    load_table,
    roll_notation,
    sample_encounter,
)

ROOT = Path(__file__).resolve().parents[2]
TABLE_ID = "srd_wilderness_tables"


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


def _bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.fixture(scope="module")
def shipped():
    return _bundle()


@pytest.fixture(scope="module")
def table(shipped):
    return load_table(shipped, TABLE_ID)


def _catalog() -> dict[str, dict]:
    entries: dict[str, dict] = {}
    for payload in _bundle().list("monster_catalog"):
        for entry in payload.get("entries") or []:
            if isinstance(entry, dict) and entry.get("id"):
                entries[str(entry["id"])] = entry
    return entries


def test_every_row_is_reachable_and_covers_the_whole_d100(table) -> None:
    rows = table.rows("forest", "1-4")
    assert rows
    covered = [roll for row in rows for roll in range(row.low, row.high + 1)]
    assert sorted(covered) == list(range(1, 101))


def test_every_row_names_creatures_that_exist_in_the_catalog(table) -> None:
    """表里写了目录里没有的怪，就永远掷不出来——这一条最容易悄悄坏掉。"""

    catalog = _catalog()
    unknown = [
        (entry.creature, row.low)
        for row in table.rows("forest", "1-4")
        for entry in row.entries
        if entry.creature not in catalog
    ]
    assert unknown == []


def test_every_row_carries_a_premise(table) -> None:
    """"为什么它们在这里"是这一层的全部价值；空字符串等于没有。"""

    for row in table.rows("forest", "1-4"):
        assert row.premise.strip(), row.low


def test_dice_notation_is_rolled_not_guessed() -> None:
    assert roll_notation(SequenceRng([3, 3]), "2d4") == 6
    assert roll_notation(SequenceRng([1]), "1d4+1") == 2
    with pytest.raises(EncounterTableError):
        roll_notation(SequenceRng([1]), "2d")


def test_a_roll_lands_in_exactly_one_row(table) -> None:
    for roll in (1, 50, 78, 100):
        row = table.row_for("forest", "1-4", roll)
        assert row.covers(roll)


def test_an_overlapping_table_is_refused() -> None:
    from src.rulesets.dnd2024.encounters.tables import EncounterTable

    payload = {
        "kind": "encounter_table",
        "environments": {"forest": {"1-4": [
            {"roll": [1, 60], "premise": "a", "entries": [{"creature": "wolf", "dice": "1d4"}]},
            {"roll": [50, 100], "premise": "b", "entries": [{"creature": "wolf", "dice": "1d4"}]},
        ]}},
    }
    with pytest.raises(EncounterTableError):
        EncounterTable.from_entity(payload)


def test_a_table_with_a_hole_is_refused() -> None:
    from src.rulesets.dnd2024.encounters.tables import EncounterTable

    payload = {
        "kind": "encounter_table",
        "environments": {"forest": {"1-4": [
            {"roll": [1, 50], "premise": "a", "entries": [{"creature": "wolf", "dice": "1d4"}]},
        ]}},
    }
    with pytest.raises(EncounterTableError, match="uncovered"):
        EncounterTable.from_entity(payload)


def test_sampling_returns_a_roster_with_its_premise(shipped, table) -> None:
    budget = load_budget(shipped)
    sampled = sample_encounter(
        table, budget, (3, 3, 3, 3), _catalog(), "forest", "1-4",
        SequenceRng([7, 3, 3]),   # d100=7（狼群 2d4），两颗骰都出 3 → 6 只
    )
    assert sampled.roster == ({"creature_id": "wolf", "count": 6},)
    assert sampled.premise
    assert sampled.verdict.difficulty in {"low", "moderate", "high", "beyond"}
    assert sampled.trimmed is False


def test_a_row_is_trimmed_to_the_budget_but_never_below_one(shipped, table) -> None:
    """十只狼对两个 1 级角色太多：减到预算内，但不能减成零。"""

    budget = load_budget(shipped)
    sampled = sample_encounter(
        table, budget, (1, 1), _catalog(), "forest", "1-4",
        SequenceRng([7, 4, 4]),   # 狼群 2d4 = 8 只
    )
    assert sampled.trimmed is True
    count = sampled.roster[0]["count"]
    assert 1 <= count < 8
    assert sampled.verdict.xp <= budget.party_budget((1, 1), "high")


def test_a_single_creature_over_budget_is_reported_not_dropped(shipped, table) -> None:
    """一行只有一只熊、而队伍扛不住：如实报 blocked，不许悄悄换成"没遭遇"。"""

    budget = load_budget(shipped)
    sampled = sample_encounter(
        table, budget, (1,), _catalog(), "forest", "1-4",
        SequenceRng([99]),   # 98-100 = 1 只棕熊
    )
    assert len(sampled.roster) == 1
    assert sampled.over_budget is True
    assert sampled.verdict.difficulty == "beyond"


def test_an_unknown_environment_is_an_error(table) -> None:
    with pytest.raises(EncounterTableError):
        table.rows("tundra", "1-4")


def test_the_and_clause_is_shaved_before_the_creature_the_row_is_about(shipped, table) -> None:
    """先减 "and their wolves"，再减哥布林——行说的是哥布林。

    按 XP 挑要减的那一项时，两者都是 50 XP，稳定排序先减哥布林，于是滚出
    "一只哥布林领着三只狼"：那不是这一行变小了，是换了一场遭遇。
    """

    budget = load_budget(shipped)
    sampled = sample_encounter(
        table, budget, (1,), _catalog(), "forest", "1-4",
        SequenceRng([80, 4, 3]),   # 78-83 = 哥布林 2d4=4 与狼 1d3=3
    )
    assert sampled.roster == ({"creature_id": "goblin-warrior", "count": 2},)
    assert sampled.trimmed is True
    assert sampled.over_budget is False


# ---- 审核修订 ----


def _one_row_table(**row: object) -> dict:
    """A one-row table over the whole d100, the smallest legal shape."""

    base = {"roll": [1, 100], "premise": "Something is here.", "entries": [{"creature": "wolf", "dice": "1d4"}]}
    base.update(row)
    return {
        "kind": "encounter_table",
        "environments": {"forest": {"1-4": [base]}},
    }


@pytest.mark.parametrize("dice", ["0d6", "00d4", "1d1", "0", "00"])
def test_a_count_that_rolls_nothing_is_refused_at_load(dice: str) -> None:
    """装载期能过、掷到这一行才报错的写法，等于把一次数据错误推迟到桌上。

    装载与掷骰读的是同一个解析（`_dice_parts`）：能装载的就必须能掷。
    """

    from src.rulesets.dnd2024.encounters.tables import EncounterTable

    table = _one_row_table()
    table["environments"]["forest"]["1-4"][0]["entries"] = [{"creature": "wolf", "dice": dice}]
    with pytest.raises(EncounterTableError, match="dice is invalid"):
        EncounterTable.from_entity(table)
    with pytest.raises(EncounterTableError):
        roll_notation(SequenceRng([1]), dice)


def test_a_row_without_a_premise_is_refused() -> None:
    """装运表有 `test_every_row_carries_a_premise` 盯着；模块的表没有，所以这条
    规则得长在解析里：空白的和缺失的一样是"没有前因"。"""

    from src.rulesets.dnd2024.encounters.tables import EncounterTable

    with pytest.raises(EncounterTableError, match="premise"):
        EncounterTable.from_entity(_one_row_table(premise="   "))
    table = _one_row_table()
    del table["environments"]["forest"]["1-4"][0]["premise"]
    with pytest.raises(EncounterTableError, match="premise"):
        EncounterTable.from_entity(table)


class _BundleWithOneTable:
    """The shipped bundle plus one table, the way a module adds its own."""

    def __init__(self, table: dict) -> None:
        self._shipped = _bundle()
        self._table = table

    def list(self, kind: str):
        if kind == "encounter_table":
            return [self._table]
        return self._shipped.list(kind)


def test_a_table_naming_a_creature_the_catalog_lacks_is_refused_at_load() -> None:
    """目录里没有的名字永远掷不出来：在装载口拒，而不是在回合中间抛 KeyError。"""

    table = _one_row_table(entries=[{"creature": "not-in-catalog", "dice": "1d4"}])
    table["id"] = "module_table"
    with pytest.raises(EncounterTableError, match="not-in-catalog"):
        load_table(_BundleWithOneTable(table), "module_table")


def test_sampling_an_unknown_creature_is_a_table_error_not_a_key_error(shipped, table) -> None:
    """绕过装载口直接构造的表：采样时报的仍是"表写错了"，不是引擎崩了。"""

    from src.rulesets.dnd2024.encounters.tables import EncounterTable

    rogue = EncounterTable.from_entity(
        _one_row_table(entries=[{"creature": "not-in-catalog", "dice": "1d4"}])
    )
    with pytest.raises(EncounterTableError, match="unknown creature"):
        sample_encounter(
            rogue, load_budget(shipped), (3,), _catalog(), "forest", "1-4",
            SequenceRng([50, 2]),
        )
