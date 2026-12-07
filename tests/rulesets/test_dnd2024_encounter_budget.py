"""S2：遭遇难度是算出来的，不是写上去的。"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.encounters import (
    LABEL_TIERS,
    EncounterBudgetError,
    creature_xp,
    difficulty_of,
    load_budget,
    party_budget,
    monster_records,
    resolve_creature_refs,
    roster_xp,
    verdict_of,
)

ROOT = Path(__file__).resolve().parents[2]
BUDGET_ID = "srd_encounter_budget"


def _bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.fixture(scope="module")
def budget():
    return load_budget(_bundle())


def _catalog() -> dict[str, dict]:
    entries: dict[str, dict] = {}
    for payload in _bundle().list("monster_catalog"):
        for entry in payload.get("entries") or []:
            if isinstance(entry, dict) and entry.get("id"):
                entries[str(entry["id"])] = entry
    return entries


def test_the_table_is_complete_and_ascending(budget) -> None:
    assert sorted(budget.per_character) == list(range(1, 21))
    previous = 0
    for level in range(1, 21):
        row = budget.per_character[level]
        assert row["low"] < row["moderate"] < row["high"]
        # 逐级不减：高等级不能比低等级便宜。
        assert row["low"] >= previous
        previous = row["low"]


def test_the_cr_table_matches_what_the_catalog_ships(budget) -> None:
    """目录的 xp 与 cr_to_xp 同源；漂移说明一边错了。"""

    for entry in _catalog().values():
        if entry["cr"] in {"0", "1/8", "1/4", "1/2"} or str(entry["cr"]).isdigit():
            xp = int(entry.get("xp") or 0)
            if xp == 0:
                continue  # CR 0 的印刷值是 0，按 zero_cr_xp 处理
            assert xp == budget.xp_for_cr(entry["cr"]), (entry["id"], entry["cr"], xp)


def test_party_budget_sums_per_character(budget) -> None:
    # 人数是求和维度，不是查表维度。
    assert party_budget(budget, (3, 3, 3, 3), "moderate") == 225 * 4
    assert party_budget(budget, (3, 3, 3, 5), "moderate") == 225 * 3 + 750


def test_difficulty_boundaries_are_inclusive(budget) -> None:
    thresholds = budget.thresholds((3, 3, 3, 3))
    low, moderate, high = thresholds["low"], thresholds["moderate"], thresholds["high"]

    assert difficulty_of(low, thresholds) == "low"
    assert difficulty_of(low + 1, thresholds) == "moderate"
    assert difficulty_of(moderate, thresholds) == "moderate"
    assert difficulty_of(moderate + 1, thresholds) == "high"
    assert difficulty_of(high, thresholds) == "high"
    assert difficulty_of(high + 1, thresholds) == "beyond"


def test_a_cr_zero_creature_is_not_free(budget) -> None:
    """十条獒犬不该是零预算——目录里 CR 0 的印刷 xp 就是 0。"""

    bat = {"id": "bat", "cr": "0", "xp": 0}
    assert creature_xp(bat, budget) == budget.zero_cr_xp
    assert roster_xp(
        [{"creature_id": "bat", "count": 10}], budget, _catalog(),
    ) == 10 * budget.zero_cr_xp


def test_a_creature_without_xp_or_cr_is_an_error(budget) -> None:
    with pytest.raises(EncounterBudgetError):
        creature_xp({"id": "mystery"}, budget)


def test_an_unknown_creature_is_an_error(budget) -> None:
    with pytest.raises(EncounterBudgetError):
        roster_xp([{"creature_id": "no-such-thing"}], budget, _catalog())


def test_the_catalog_is_used_for_catalog_roster(budget) -> None:
    xp = roster_xp(
        [{"creature_id": "goblin-warrior", "count": 3}], budget, _catalog(),
    )
    assert xp == 3 * 50


def test_a_fatal_roster_is_refused(budget) -> None:
    # 4 个 3 级角色：最高等级 3，+5 = 8。CR 9 的怪一出手就是团灭，
    # 哪怕 XP 总量还在预算内也要拒。目录只到 CR 5，所以这里用内联档案。
    roster = [{"cr": "9", "xp": 5000}]
    verdict = verdict_of(roster, (3, 3, 3, 3), budget, _catalog())
    assert verdict.blocked is True
    assert any("above the party" in reason for reason in verdict.reasons)


def test_a_party_carrying_more_than_two_enemies_each_is_warned(budget) -> None:
    roster = [{"creature_id": "goblin-warrior", "count": 9}]
    verdict = verdict_of(roster, (3, 3, 3, 3), budget, _catalog())
    assert verdict.blocked is False
    assert any("action economy" in reason for reason in verdict.reasons)


def test_the_shipped_presets_agree_with_their_labels(budget) -> None:
    """标签是设计者写的词，档位是算出来的——用一张表把两者对上。

    ``difficulty`` 只认内容契约的四个词（story / standard / challenging /
    lethal）。把预算词（low / moderate / high）写进这个字段曾经"看起来更准"，
    实际是合并了两套词表：预览里两个词并列输出，就是为了不让人把标签读成
    档位。所以这里既查词表归属，也查它声明的那一档确实是算出来的那一档。
    """

    bundle = _bundle()
    catalog = _catalog()
    records = monster_records(bundle)
    rows = []
    for payload in bundle.list("encounter_catalog"):
        for preset in payload.get("presets") or []:
            # 预设引用目录条目（S1）：计价前必须先解析，否则拿到的是没有 cr 的引用。
            enemies = resolve_creature_refs(records, preset.get("enemies") or [])
            roster = [{k: v for k, v in enemy.items() if k != "id"} for enemy in enemies]
            verdict = verdict_of(roster, (3, 3, 3, 3), budget, catalog)
            rows.append((preset["id"], preset["difficulty"], verdict.difficulty))

    assert rows, "the SRD bundle must ship training encounters"
    for name, declared, computed in rows:
        assert declared in LABEL_TIERS, f"{name}: {declared!r} is not a content label"
        assert computed == LABEL_TIERS[declared], name


def test_the_encounter_audit_passes_on_the_shipped_content() -> None:
    """审计脚本要真的被跑一次：没人执行的检查等于没有检查。

    ``scripts/audit_encounters.py`` 不是 workflow 的一步（改 ``.github/`` 需要
    另一套权限），所以它由这里代跑。它管的是用例不容易覆盖的两件事：标签与
    实算档位是否一致，以及预设/遭遇档里的 ``creature`` 是否都指向目录里真实
    存在的怪。任何一条破了都该让 CI 红。
    """

    script = ROOT / "scripts" / "audit_encounters.py"
    completed = subprocess.run(
        [sys.executable, str(script), "--level", "3", "--strict"],
        capture_output=True, text=True, cwd=ROOT,
    )
    output = completed.stdout + completed.stderr
    assert completed.returncode == 0, output
    assert "unresolved" not in output.lower(), output
    assert "disagree with their declared difficulty" not in output, output
