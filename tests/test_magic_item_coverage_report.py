"""IT-7：魔法物品覆盖率报告脚本。

报告只量、不设门禁：断言落在"行数 == 目录文件数 / 汇总各项之和 == 总数 /
阈值只报告"上，不写死当前 129/75/4/50 —— 后续数据批次会动这些数。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.rulesets import report_magic_item_coverage as cover

ITEMS_DIR = ROOT / "templates" / "rulesets" / "dnd2024_srd" / "content" / "items"
TESTS_DIR = ROOT / "tests"


@pytest.fixture(scope="module")
def real_report() -> dict:
    return cover.build_report(ITEMS_DIR, TESTS_DIR)


def _item(item_id: str, **overrides) -> dict:
    row = {
        "id": item_id, "item_type": "ring",
        "automation_level": "deterministic", "rarity": "none",
    }
    row.update(overrides)
    return row


def _write_items(directory: Path, items: list[dict]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for item in items:
        (directory / f"{item['id']}.json").write_text(
            json.dumps(item, ensure_ascii=False), encoding="utf-8",
        )


# --------------------------------------------------------------------------
# 真实内容包
# --------------------------------------------------------------------------

def test_report_covers_every_item_once(real_report) -> None:
    rows = real_report["items"]
    files = sorted(ITEMS_DIR.glob("*.json"))
    assert len(rows) == len(files)
    ids = [row["id"] for row in rows]
    assert all(ids)
    assert len(set(ids)) == len(ids)
    summary = real_report["summary"]
    assert summary["total"] == len(rows)
    assert sum(
        entry["count"] for entry in summary["by_automation_level"].values()
    ) == len(rows)
    assert sum(summary["by_rarity"].values()) == len(rows)
    assert summary["reference"]["stop_condition_triggered"] == (
        summary["reference"]["ratio"] > cover.REFERENCE_STOP_RATIO
    )


def test_csv_has_the_documented_header(real_report) -> None:
    text = cover._csv_text(real_report["items"])
    lines = text.splitlines()
    assert lines[0] == "id,item_type,rarity,automation_level,modes,tested"
    assert lines[0].split(",") == list(cover.CSV_HEADER)
    assert len(lines) == len(real_report["items"]) + 1


# --------------------------------------------------------------------------
# modes 提取
# --------------------------------------------------------------------------

def test_extract_modes_covers_each_mechanism_shape() -> None:
    assert cover.extract_modes({
        "worn": [{"mode": "attack_bonus"}, {"mode": "damage_bonus"}],
        "ac_bonus": 1,
        "activation": {"effect": {"mode": "healing"}},
    }) == ["attack_bonus", "damage_bonus", "ac_bonus", "healing"]

    assert cover.extract_modes({
        "activation": {"spells": [{"spell": "light", "charge_cost": 1}]},
    }) == ["spell"]

    assert cover.extract_modes({"activation": {"spells": []}}) == []
    assert cover.extract_modes({}) == []
    assert cover.extract_modes({
        "worn": [{"mode": "healing"}, {"mode": "healing"}],
        "ac_bonus": 2,
        "activation": {"effect": {"mode": "healing"}},
    }) == ["healing", "ac_bonus"]


# --------------------------------------------------------------------------
# tested 扫描
# --------------------------------------------------------------------------

def test_tested_scan_matches_only_real_literal_tokens(tmp_path: Path) -> None:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_sample.py").write_text(
        '"""longsword_plus_1 appears in a module docstring"""\n'
        '# "dagger" appears in a comment\n'
        'REF = "item:wand_of_healing"\n'
        'OTHER = "potion_of_healing"\n'
        'PREFIX = "longsword_plus_1_extra"\n'
        'def probe():\n'
        '    """shield_plus_1 appears in a function docstring"""\n'
        '    return "ring_of_fire_resistance"\n',
        encoding="utf-8",
    )

    tokens = cover.collect_tested_tokens(tests_dir)

    assert "wand_of_healing" in tokens
    assert "potion_of_healing" in tokens
    assert "ring_of_fire_resistance" in tokens
    assert "longsword" not in tokens
    assert "longsword_plus_1" not in tokens
    assert "dagger" not in tokens
    assert "shield_plus_1" not in tokens


def test_tested_column_uses_whole_token_match(tmp_path: Path) -> None:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_probe.py").write_text(
        'USE = "item:longsword_plus_1"\n', encoding="utf-8",
    )
    items_dir = tmp_path / "items"
    _write_items(items_dir, [
        _item("longsword"),
        _item("longsword_plus_1", rarity="rare", activation={
            "effect": {"mode": "healing"},
        }),
    ])

    rows = cover.build_report(items_dir, tests_dir)["items"]

    by_id = {row["id"]: row for row in rows}
    assert by_id["longsword"]["tested"] is False
    assert by_id["longsword_plus_1"]["tested"] is True


# --------------------------------------------------------------------------
# 停止条件：只报告，不设门禁
# --------------------------------------------------------------------------

def test_reference_stop_condition_is_reported_not_gated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()

    below = tmp_path / "below"
    _write_items(below, [
        _item("a", rarity="rare", automation_level="reference"),
        _item("b", rarity="rare", automation_level="reference"),
        _item("c", rarity="rare", automation_level="reference"),
        _item("d"),
        _item("e"),
    ])
    report = cover.build_report(below, tests_dir)
    assert report["summary"]["reference"]["ratio"] == 0.6
    assert report["summary"]["reference"]["stop_condition_triggered"] is False
    assert cover.main([
        "--items-dir", str(below), "--tests-dir", str(tests_dir),
    ]) == 0

    above = tmp_path / "above"
    _write_items(above, [
        _item("a", rarity="rare", automation_level="reference"),
        _item("b", rarity="rare", automation_level="reference"),
        _item("c", rarity="rare", automation_level="reference"),
        _item("d", rarity="rare", automation_level="reference"),
        _item("e"),
    ])
    report = cover.build_report(above, tests_dir)
    assert report["summary"]["reference"]["stop_condition_triggered"] is True
    assert cover.main([
        "--items-dir", str(above), "--tests-dir", str(tests_dir),
    ]) == 0
    output = capsys.readouterr().out
    assert "triggered" in output


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def test_cli_writes_csv_and_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    items_dir = tmp_path / "items"
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_probe.py").write_text(
        'REF = "item:alpha"\n', encoding="utf-8",
    )
    _write_items(items_dir, [
        _item("alpha", item_type="potion", rarity="common", activation={
            "effect": {"mode": "healing"},
        }),
        _item("beta", rarity="rare", automation_level="reference"),
    ])

    csv_path = tmp_path / "out.csv"
    assert cover.main([
        "--items-dir", str(items_dir), "--tests-dir", str(tests_dir),
        "--csv", str(csv_path),
    ]) == 0
    csv_lines = csv_path.read_text(encoding="utf-8").splitlines()
    assert csv_lines[0] == "id,item_type,rarity,automation_level,modes,tested"
    assert csv_lines[1:] == [
        "alpha,potion,common,deterministic,healing,yes",
        "beta,ring,rare,reference,,no",
    ]
    capsys.readouterr()

    assert cover.main([
        "--items-dir", str(items_dir), "--tests-dir", str(tests_dir), "--json",
    ]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert [row["id"] for row in payload["items"]] == ["alpha", "beta"]
    summary = payload["summary"]
    assert summary["total"] == 2
    assert summary["mechanism"]["with_modes"] == 1
    assert summary["tested"]["deterministic_tested"] == 1
    assert summary["tested"]["magic_tested"] == 1

    assert cover.main([
        "--items-dir", str(items_dir), "--tests-dir", str(tests_dir),
        "--csv", "-",
    ]) == 0
    stdout = capsys.readouterr().out
    assert stdout.startswith("id,item_type,rarity,automation_level,modes,tested\n")
