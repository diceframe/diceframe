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


def test_key_reads_need_a_lookup_not_a_quoted_name() -> None:
    # 键是"被查表读"才算读者；白名单集合、错误消息、docstring 里拼出这个名字
    # 都不算——旧判据把这类拼写也算进去，才会把只做形状校验的条目报成 wired。
    assert "probe_key" in cov._extract_key_reads('value = parameters["probe_key"]\n')
    assert "probe_key" in cov._extract_key_reads('value = parameters.get("probe_key")\n')
    assert "probe_key" in cov._extract_key_reads(
        'value = parameters["probe_key"]["nested"]\n'
    )
    assert "probe_key" not in cov._extract_key_reads(
        'PROBE_KEYS = frozenset({"probe_key"})\n'
    )
    assert "probe_key" not in cov._extract_key_reads('raise Error("probe_key must be 30")\n')
    assert "probe_key" not in cov._extract_key_reads('"""probe_key"""\nx = 1\n')


def test_a_key_composed_at_the_lookup_site_is_a_reader() -> None:
    # check_modes.sense_declarations 读 parameters.get(f"{code}_range_ft")，
    # 字面上从不出现 "blindsight_range_ft"；只有单占位的查表模板算读者，
    # 格式化消息、多占位模板、纯字面量都不是。
    prefixes, suffixes = cov._extract_dynamic_key_patterns(
        'value = parameters.get(f"{code}_range_ft")\n'
        'value = parameters[f"ability_bonus_{ability}"]\n'
        'message = f"{name}_track is invalid"\n'
        'pair = f"{a}_{b}"\n'
    )
    assert prefixes == {"ability_bonus_"}
    assert suffixes == {"_range_ft"}

    mechanism, detail = cov._classify({
        "id": "probe_composed",
        "minimum_level": 18,
        "parameters": {"blindsight_range_ft": 30},
    })
    assert mechanism == "parameter"
    assert detail == "blindsight_range_ft"


def test_the_rangers_senses_are_wired_by_the_shared_sense_loop() -> None:
    # 锁死修正后的结论：feral_senses 的 blindsight 由 sense_declarations 的
    # f"{code}_range_ft" 循环真正消费（obscurement 的观察链也吃它），
    # 所以它不是缺口，基线不该跟着"收紧"掉下去。
    gaps = {gap["id"] for gap in survey()["classes"]["ranger"]["gaps"]}
    assert "feral_senses" not in gaps


def test_a_shape_check_is_not_a_mechanism() -> None:
    # 形状校验只断言值合法，不算机制；用一个既不是字面键读、也没有动态模板
    # 匹配的参数键，条目必须报缺口。
    mechanism, detail = cov._classify({
        "id": "probe_validation_only",
        "minimum_level": 3,
        "parameters": {"probe_threshold": 30},
    })
    assert mechanism == ""
    assert detail == "no reader for ['probe_threshold']"

    # 白名单里的键名也不是读者：models.INVOCATION_PARAMETER_KINDS 拼出了它，
    # 但没有任何代码查表读这个键（旧判据会因此判 wired）。
    assert cov._classify({
        "id": "probe_whitelisted_only",
        "parameters": {"invocation_free_cast_maximized": True},
    })[0] == ""


def test_shape_validation_reads_are_excluded_from_readers(tmp_path, monkeypatch) -> None:
    # 形状校验模块里的键读和 id 提及都不算读者：把源码根指到临时目录，
    # validation.py 里的查表与拼写不得让 probe_key / probe_only_id 变成 wired。
    (tmp_path / "features").mkdir()
    engine = tmp_path / "features" / "engine.py"
    validation = tmp_path / "features" / "validation.py"
    engine.write_text('raise Error("probe_other")\n', encoding="utf-8")
    validation.write_text(
        'params.get("probe_key")\nvalue = "probe_only_id"\n', encoding="utf-8"
    )
    monkeypatch.setattr(cov, "SOURCE", tmp_path)
    caches = (cov._key_reads, cov._code_identifiers, cov._dynamic_key_affixes)
    for cached in caches:
        cached.cache_clear()
    try:
        assert "probe_key" not in cov._key_reads()
        assert "probe_only_id" not in cov._code_identifiers()
        assert not cov._mentions("probe_only_id")
    finally:
        for cached in caches:
            cached.cache_clear()


def test_upgrade_entry_is_attributed_to_its_carrier(monkeypatch) -> None:
    # improved_cunning_strike 自己没有参数，效果挂在 cunning_strike 的
    # `upgrade_level` 上；不归因就会被读成缺口，归给一个"没有读者的承载者"
    # 又是空话，所以承载者自己的参数也必须有读者。
    monkeypatch.setattr(cov, "_key_reads", lambda: frozenset({"probe_dc"}))
    monkeypatch.setattr(cov, "_mentions", lambda key: False)
    carrier = {
        "id": "probe_carrier",
        "minimum_level": 5,
        "parameters": {"probe_dc": "dex", "upgrade_level": 11},
    }
    entry = {"id": "probe_upgrade", "minimum_level": 11}
    mechanism, detail = cov._classify(entry, [carrier, entry])
    assert mechanism == "upgrade"
    assert "probe_carrier" in detail

    dead_carrier = {
        "id": "probe_dead_carrier",
        "minimum_level": 5,
        "parameters": {"upgrade_level": 11},
    }
    assert cov._classify(entry, [dead_carrier, entry])[0] == ""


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
