"""Guards for the class-feature coverage survey.

The survey is a *computation*, so it can regress like any other code: a catalog
rename, a changed ``handled_by`` value or a deleted parameter reader silently
turns a wired feature into a "gap".  These tests pin the shape of the answer
and the ratchet, not the current list -- implementing a gap must not break the
suite, losing one must.
"""

from __future__ import annotations

import json

from scripts import class_feature_coverage as cov
from scripts.class_feature_coverage import BASELINE_WIRED, main, survey


def test_every_class_reports_a_mechanism_count() -> None:
    data = survey()
    classes = data["classes"]
    assert classes, "the feature catalog should declare at least one class"
    for name, entry in classes.items():
        assert entry["total"] > 0, name
        assert 0 <= entry["wired"] <= entry["total"], name
        assert entry["wired"] + len(entry["gaps"]) == entry["total"], name


def test_every_gap_says_what_is_missing() -> None:
    # 直接测分类器本身，保证未来所有缺口都补齐时测试不会自爆。
    mech_empty, detail_empty = cov._classify({"id": "definitely_unwired_feature_probe"})
    assert mech_empty == "" and detail_empty
    mech_res, detail_res = cov._classify({"id": "probe", "resource_id": "nonexistent_resource_xyz"})
    assert mech_res == "" and "nonexistent_resource_xyz" in detail_res
    # 注释/docstring 里的字面量不能伪造已接线状态。
    assert "comment_only_id" not in cov._extract_code_strings('"""comment_only_id"""\n# "comment_only_id"\nx = "real_id"\n')
    assert "real_id" in cov._extract_code_strings('"""doc"""\nx = "real_id"\n')

    data = survey()
    gaps = [gap for entry in data["classes"].values() for gap in entry["gaps"]]
    for gap in gaps:
        assert gap["detail"], gap["id"]
        assert gap["level"] >= 1, gap["id"]


def test_subclass_gaps_are_sorted_numerically_by_level() -> None:
    data = survey()
    by_sub: dict[str, list[int]] = {}
    for row in data["subclasses"]:
        by_sub.setdefault(str(row["subclass"]), []).append(int(row["level"]))
    for sub_id, levels in by_sub.items():
        assert levels == sorted(levels), sub_id


def test_every_subclass_grant_resolves() -> None:
    # 授予表点名了一个目录里没有的 id 时，解析器会静默跳过它：角色升到那一级
    # 什么都不多。这条钉住"引用必须闭合"，与"有声明但没机制"是两件事。
    data = survey()
    assert [row for row in data["subclasses"] if row.get("missing")] == []


def _write_json(path, payload) -> None:
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_check_fails_when_a_subclass_grant_has_no_declaration(
    monkeypatch, capsys, tmp_path,
) -> None:
    # 驱动真实 survey()/--check：临时子职表里放一条目录里没有的授予，断言
    # survey 自己标出 missing、--check 据此退出 1，而不是在测试里手写 missing。
    probe = tmp_path / "srd_subclasses.json"
    _write_json(probe, {"subclasses": {
        "rogue": {
            "id": "probe_subclass",
            "feature_ids_by_level": {"9": ["probe_feature"]},
        },
    }})
    monkeypatch.setattr(cov, "SUBCLASS_CATALOG", probe)

    rows = [
        row for row in cov.survey()["subclasses"]
        if row["feature"] == "probe_feature"
    ]
    assert len(rows) == 1
    assert rows[0]["missing"] is True
    assert rows[0]["detail"] == "not in the catalog"

    assert main(["--check"]) == 1
    err = capsys.readouterr().err
    assert "no declaration" in err


def test_a_declaration_under_a_foreign_owner_is_missing(
    monkeypatch, tmp_path,
) -> None:
    # 与 grant_integrity 同作用域：声明挂在别的 owner 下时，resolver 会拒绝，
    # 脚本也不能因为「同 id 存在」就判为已声明。
    features = tmp_path / "srd_class_features.json"
    _write_json(features, {"classes": {"rogue": {"features": [{
        "id": "probe_feature", "owner": "subclass:someone_else",
    }]}}})
    subclasses = tmp_path / "srd_subclasses.json"
    _write_json(subclasses, {"subclasses": {"rogue": {
        "id": "probe_subclass",
        "feature_ids_by_level": {"9": ["probe_feature"]},
    }}})
    monkeypatch.setattr(cov, "FEATURE_CATALOG", features)
    monkeypatch.setattr(cov, "SUBCLASS_CATALOG", subclasses)

    rows = cov.survey()["subclasses"]
    assert [row["feature"] for row in rows if row.get("missing")] == [
        "probe_feature",
    ]


def test_check_fails_when_coverage_drops_below_baseline(monkeypatch, capsys) -> None:
    monkeypatch.setattr(cov, "BASELINE_WIRED", 10_000)
    assert main(["--check"]) == 1
    assert "dropped" in capsys.readouterr().err


def test_pool_demand_comes_from_the_progression_track() -> None:
    data = survey()
    curves = {
        pool: entry["demand_curve"]
        for pool, entry in data["pools"].items()
        if entry["demand_curve"]
    }
    assert curves, "a counted pool should carry its per-level curve"
    for pool, entry in data["pools"].items():
        curve = entry["demand_curve"]
        if curve:
            assert entry["demand_max"] == max(curve), pool
        assert entry["selectable"] <= len(entry["options"]), pool


def test_the_coverage_ratchet_holds() -> None:
    assert BASELINE_WIRED > 0
    assert main(["--check"]) == 0


def test_json_output_is_stable(capsys) -> None:
    assert main(["--json"]) == 0
    payload = capsys.readouterr().out
    assert payload.lstrip().startswith("{")
    for key in ("classes", "pools", "subclasses"):
        assert f'"{key}"' in payload
