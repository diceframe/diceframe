"""The spell-coverage report is the only source of truth for fill-in progress.

``scripts/spell_coverage.py`` turns two catalogs plus the gap matrix into numbers,
so it can lie in two ways: the matrix stops parsing (or starts being read as a
list of ids when it is prose), and the matrix drifts away from the catalog. Both
must raise instead of quietly reporting "nothing missing" — a coverage tool that
under-reports is worse than no tool, because the slice plan reads it before every
slice.

This pins the real files, and pins the prose rule on a synthetic matrix.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.spell_coverage as spell_coverage

# 矩阵是维护者内部文档，不随仓库分发；没有它的检出（如 CI）跳过这两条
# 「钉住真实文件」的测试。合成矩阵的解析测试不受影响，继续全量运行。
requires_shipped_matrix = pytest.mark.skipif(
    not spell_coverage.GAP_MATRIX.exists(),
    reason="maintainer-internal SPELL_GAP_MATRIX.md is not distributed with this checkout",
)


@requires_shipped_matrix
def test_the_shipped_matrix_and_catalogs_produce_a_report() -> None:
    report = spell_coverage.build_report()

    assert report["totals"]["spells"] >= 300
    # 棘轮：实现条数低于基线时 ``--check`` 会红，这里先红同一个事实。
    assert report["totals"]["with_effects"] >= spell_coverage.BASELINE_EFFECTS
    # 反向漂移：`spell_effects` 里有目录没有的 id，说明有人改了 id 却只改了一处。
    assert report["totals"]["effects_not_in_catalog"] == []


@requires_shipped_matrix
def test_every_undeclared_spell_has_a_bucket() -> None:
    """矩阵自称"无重复无遗漏"；漏一条，那一条就永远不会出现在排期里。"""

    report = spell_coverage.build_report()

    assert report["unclassified"] == []


def test_prose_under_a_bucket_is_not_read_as_spell_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """桶下面的「已落地」说明会点名实现细节，而不是法术 id。

    S0-SP5 在直填桶下写了一段 ``**已落地**：`armor_class_min` / `tick` …``，
    脚本把三个词当成法术 id，报「矩阵点名了目录里没有的法术」并 exit 1 ——
    覆盖率工具当场失效。清单行是纯 ASCII 的 id 串，散文一定含中文，据此分开。
    """

    matrix = tmp_path / "SPELL_GAP_MATRIX.md"
    matrix.write_text(
        "# 缺口矩阵\n\n"
        "### 直填桶 single（2）\n\n"
        "alpha, beta\n\n"
        "**已落地（2026-12-06）**：`armor_class_min` 与 `tick`。\n"
        "续行同样点名 `hit_by_attack`，它也不是法术。\n\n"
        "### 位移/变形 move（1）\n\n"
        "gamma\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(spell_coverage, "GAP_MATRIX", matrix)

    assert spell_coverage._load_buckets() == {
        "直填桶 single": {"alpha", "beta"},
        "位移/变形 move": {"gamma"},
    }
