"""J7：作者拿到的两个命令，一个说"这样行不行"，一个说"这样会发生什么"。

用仓库里那份参考模组当夹具，而不是在测试里另造一份：参考模组必须是
"真的能被加载、能被校验、能被预演"的东西，否则它只是文档里一段会腐烂的示例。
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from scripts.preview_journey import build_report
from scripts.validate_content_module import validate_module

REFERENCE = Path(__file__).resolve().parents[1] / "plugins/examples/starter-adventure"


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "starter-adventure"
    shutil.copytree(REFERENCE, target)
    return target


def _edit_map(module: Path, mutate) -> None:
    path = module / "maps" / "definitions" / "harbor-route.json"
    definition = json.loads(path.read_text(encoding="utf-8"))
    mutate(definition)
    path.write_text(json.dumps(definition, ensure_ascii=False, indent=2), encoding="utf-8")


def test_the_reference_module_validates_with_no_journey_issues() -> None:
    report = validate_module(REFERENCE)

    assert report["ok"] is True
    assert report["issues"] == []
    assert report["catalogs"] == [{"directory": "dnd2024", "records": 1}]


def test_a_landscape_the_table_lacks_is_an_issue_with_a_path(tmp_path: Path) -> None:
    module = _copy(tmp_path)
    _edit_map(module, lambda data: data["journey"].update({"environment": "deep_forest"}))

    report = validate_module(module)

    assert report["ok"] is False
    issue = report["issues"][0]
    assert issue["code"] == "journey_environment_not_covered"
    assert issue["path"] == "maps/definitions/harbor-route.json:journey.environment"
    assert issue["actual"] == "deep_forest"
    assert issue["expected"]
    assert issue["fix"]


def test_a_reference_to_a_table_nobody_ships_is_an_issue(tmp_path: Path) -> None:
    module = _copy(tmp_path)
    _edit_map(module, lambda data: data["journey"].update({
        "event_table_ref": "event_table:missing_table",
    }))

    report = validate_module(module)

    assert report["ok"] is False
    assert report["issues"][0]["code"] == "journey_ref_unresolved"
    assert "missing_table" in report["issues"][0]["actual"]


def test_a_module_table_may_leave_rolls_for_the_common_layer(tmp_path: Path) -> None:
    """单张来源表可以不满：第 12 格由内核 default 层填，不阻止模组。"""

    module = _copy(tmp_path)
    path = module / "packs" / "dnd2024" / "harbor-events.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    rows = record["environments"]["coastal_road"]["1-4"]
    rows[0]["roll"] = [1, 11]  # 12 格模组没写，留给 common
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_module(module)

    assert report["ok"] is True, report
    assert report["issues"] == []


def test_a_tier_the_stack_cannot_cover_is_a_journey_issue(tmp_path: Path) -> None:
    """模组加了内核没有的 5-10 档却只写一行：合成后不满，校验必须拒绝。"""

    module = _copy(tmp_path)
    path = module / "packs" / "dnd2024" / "harbor-events.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["tiers"].append({"id": "5-10", "levels": [5, 10]})
    record["environments"]["coastal_road"]["5-10"] = [
        {"roll": [1, 10], "id": "high_road_only", "premise": "A troll on the bridge."},
    ]
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    report = validate_module(module)

    assert report["ok"] is False
    issue = report["issues"][0]
    assert issue["code"] == "journey_table_incomplete"
    assert issue["path"] == "maps/definitions/harbor-route.json:journey.event_table_ref"
    assert "uncovered" in issue["actual"]


def _args(module: Path, **overrides) -> argparse.Namespace:
    values = {
        "module": module, "map": "", "origin": "pier", "to": "beacon",
        "transport": "foot", "pace": "normal", "at": "08:00", "levels": "3,3,3",
        "seed": 0, "json": True,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_the_preview_runs_the_reference_module() -> None:
    report = build_report(_args(REFERENCE))

    assert report["ok"] is True
    assert report["map"] == "harbor-route"
    assert report["route"]["miles"] == 3.0
    assert report["table"]["ref"] == "event_table:harbor_road_events"
    assert report["table"]["environment"] == "coastal_road"


def test_the_preview_prints_the_compiled_table(capsys) -> None:
    from scripts.preview_journey import _print

    _print(build_report(_args(REFERENCE)))

    output = capsys.readouterr().out
    assert "[OK]" in output
    assert "composed: environment=coastal_road layers=common -> module" in output
    assert "module gulls_over_the_wall" in output


def test_the_preview_is_reproducible_and_honours_the_clock() -> None:
    first = build_report(_args(REFERENCE, at="22:00", seed=4))
    second = build_report(_args(REFERENCE, at="22:00", seed=4))

    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["route"]["start_minutes"] == 22 * 60


def test_the_preview_refuses_a_broken_claim(tmp_path: Path) -> None:
    module = _copy(tmp_path)
    _edit_map(module, lambda data: data["journey"].update({
        "event_table_ref": "event_table:missing_table",
    }))

    report = build_report(_args(module))

    assert report["ok"] is False
    assert report["code"] == "event_table_unresolved"


def test_the_preview_refuses_a_table_that_does_not_load(tmp_path: Path) -> None:
    """一张表写坏了，是"这一程走不了"，不是一屏 Python 回溯。

    ``validate`` 会说清哪一格是空的；``preview`` 只需把同一句话转述给作者，
    退出码非零。作者不该为了看这句话去读 traceback。
    """

    module = _copy(tmp_path)
    path = module / "packs" / "dnd2024" / "harbor-events.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    rows = record["environments"]["coastal_road"]["1-4"]
    rows[0]["roll"] = [1, 20]  # 无条件行重叠：同一层里没有 when 的两行占同一格
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    report = build_report(_args(module))

    assert report["ok"] is False
    assert report["code"] == "catalog_invalid"
    assert "overlap" in report["error"]
    assert report["module"] == "starter-adventure"
