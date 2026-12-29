"""ADR-0015 §8: the localisation ratchet, and what it actually measures.

The scripts are not a cleanup pass — they freeze today's counts so that new
user-facing CJK literals and new undeclared interface errors cannot slip in
silently. These tests pin the measurement itself (what counts, what is
excluded), because a ratchet that silently counts nothing is worse than none.
"""

from __future__ import annotations

import importlib.util
import json
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def localization():
    return _load("audit_localization")


@pytest.fixture(scope="module")
def error_codes():
    return _load("audit_error_codes")


# ------------------------------------------------------- CJK literal counting


def test_docstrings_are_not_runtime_text(tmp_path: Path, localization) -> None:
    path = tmp_path / "sample.py"
    path.write_text(
        textwrap.dedent(
            '''"""模块说明：这段中文不是运行时文案。"""
from __future__ import annotations


def f() -> str:
    """函数说明：也不是。"""
    return "这是运行时文案"


VALUE = "也是"
'''
        ),
        encoding="utf-8",
    )
    assert len(localization.cjk_literals(path)) == 2


def test_ascii_only_files_count_zero(tmp_path: Path, localization) -> None:
    path = tmp_path / "clean.py"
    path.write_text('VALUE = "success"\n', encoding="utf-8")
    assert localization.cjk_literals(path) == []


def test_the_current_counts_never_grow(localization) -> None:
    baseline = localization.load_baseline()
    counts, mechanics = localization.scan()

    grown_packages = {
        name: (baseline["packages"].get(name, 0), count)
        for name, count in counts.items()
        if count > baseline["packages"].get(name, 0)
    }
    assert not grown_packages, f"新增用户可见 CJK 字面量：{grown_packages}"

    grown_mechanics = {
        name: (baseline["mechanics"].get(name, 0), count)
        for name, count in mechanics.items()
        if count > baseline["mechanics"].get(name, 0)
    }
    assert not grown_mechanics, f"机械目录出现新的 CJK 字面量：{grown_mechanics}"


def test_the_baseline_covers_every_mechanics_file_it_should(localization) -> None:
    """A new mechanics file with CJK text cannot hide by having no entry."""

    baseline = localization.load_baseline()
    _counts, mechanics = localization.scan()
    unknown = sorted(name for name in mechanics if name not in baseline["mechanics"])
    assert not unknown, f"机械目录新增文件未登记基线：{unknown}"


def test_backend_catalog_parity_decouples_pr_and_strict_modes(tmp_path: Path, localization) -> None:
    (tmp_path / "sample.en.yml").write_text(
        'en:\n  shared: "Hello %{name}"\n  only_en: "English only"\n',
        encoding="utf-8",
    )
    (tmp_path / "sample.zh-CN.yml").write_text(
        'zh-CN:\n  shared: "你好 %{name}"\n  only_zh: "仅中文"\n',
        encoding="utf-8",
    )
    pr_errors, gaps = localization.audit_backend_catalog_parity(strict=False, locales_dir=tmp_path)
    assert pr_errors == []
    assert gaps == {"en": ["sample.only_zh"], "zh-CN": ["sample.only_en"]}

    strict_errors, _ = localization.audit_backend_catalog_parity(strict=True, locales_dir=tmp_path)
    assert any("missing in en" in err for err in strict_errors)
    assert any("missing in zh-CN" in err for err in strict_errors)

    # Placeholder mismatch must fail even in PR mode.
    (tmp_path / "sample.zh-CN.yml").write_text(
        'zh-CN:\n  shared: "你好 %{wrong}"\n',
        encoding="utf-8",
    )
    mismatch_errors, _ = localization.audit_backend_catalog_parity(strict=False, locales_dir=tmp_path)
    assert any("placeholder mismatch" in err for err in mismatch_errors)

    # A namespace with only a community locale (no core locale) fails even in PR mode.
    orphan = tmp_path / "orphan"
    orphan.mkdir()
    (orphan / "only_ja.ja.yml").write_text('ja:\n  hi: "こんにちは"\n', encoding="utf-8")
    orphan_errors, _ = localization.audit_backend_catalog_parity(strict=False, locales_dir=orphan)
    assert any("at least one core locale" in err for err in orphan_errors)

    # YAML null (`key:`) and empty mappings `{}` must fail rather than becoming str(None) == "None".
    bad_dir = tmp_path / "bad_yaml"
    bad_dir.mkdir()
    (bad_dir / "broken.en.yml").write_text("en:\n  null_leaf:\n  empty_branch: {}\n", encoding="utf-8")
    bad_errors, _ = localization.audit_backend_catalog_parity(strict=False, locales_dir=bad_dir)
    assert any("null_leaf" in err for err in bad_errors)
    assert any("empty_branch" in err for err in bad_errors)

    # Unknown CLI flags must fail closed.
    with pytest.raises(SystemExit) as exc_info:
        localization.main(["--unknown-flag"])
    assert exc_info.value.code != 0


# --------------------------------------------------- undeclared error payloads


def test_an_undeclared_error_payload_is_counted(tmp_path: Path, error_codes) -> None:
    path = tmp_path / "sample.py"
    path.write_text(
        textwrap.dedent(
            '''
def a():
    return {"ok": False, "error": t("webui.services.x.y")}


def b():
    return {"ok": False, "error_code": "x_y", "error": t("webui.services.x.y")}


def c():
    return error_payload("webui.services.x.y")


def d():
    return {"ok": False, "code": "STALE_RUN", "error": t("webui.services.x.y")}
'''
        ),
        encoding="utf-8",
    )
    sites = error_codes.undeclared_sites(path)
    # a 与 d：缺 error_code；b 已声明；c 走 error_payload。
    assert len(sites) == 2


def test_the_interface_ratchet_never_grows(error_codes) -> None:
    baseline = json.loads(error_codes.BASELINE_PATH.read_text(encoding="utf-8"))["files"]
    current = {name: len(sites) for name, sites in error_codes.scan().items()}
    grown = {
        name: (baseline.get(name, 0), count)
        for name, count in current.items()
        if count > baseline.get(name, 0)
    }
    assert not grown, f"新增未声明错误码的接口错误：{grown}"


def test_the_interfaces_are_scanned_including_the_orchestrator(error_codes) -> None:
    """`api.py` 直接组装响应体；漏扫它等于给 orchestrator 开一条免检通道。"""

    assert "src/webui/api.py" in error_codes.SCAN_FILES
    assert {"src/webui/services", "src/webui/routes"} <= set(error_codes.SCAN_DIRS)
    scanned = set(error_codes.scan())
    # The orchestrator and the whole routes tree have declared every payload,
    # so they no longer appear in `scan()` (which lists only files that still
    # have an undeclared one). The guarantee that matters is that the scanner
    # really walks all three surfaces — the services tree is the one that
    # still has the documented exceptions.
    assert error_codes.undeclared_sites(error_codes.ROOT / "src/webui/api.py") == []
    assert any(name.startswith("src/webui/services/") for name in scanned)


def test_a_payload_that_only_declares_code_still_counts(tmp_path: Path, error_codes) -> None:
    """`code` 是前端读不到的写法：它和完全没声明一样需要迁移。"""

    path = tmp_path / "sample.py"
    path.write_text(
        'VALUE = {"ok": False, "code": "STALE_RUN", "error": "x"}\n',
        encoding="utf-8",
    )
    assert len(error_codes.undeclared_sites(path)) == 1

def test_adjacent_f_strings_count_the_same_on_every_interpreter(tmp_path: Path, localization) -> None:
    """计数必须与解释器版本无关，否则棘轮会变成假阳性发生器。

    相邻 f-string 隐式拼接时，3.11 把每个部分都报成**首行**行号，3.12+ 按各自
    行号上报。按行去重的旧口径因此在 CI（3.11）与开发者机器（3.12+）上给出不同
    结果——同一份源码，一边绿一边红。这里钉住的是「两处待翻译文案就是两处」。
    """
    path = tmp_path / "sample.py"
    path.write_text(
        textwrap.dedent(
            '''msgs.append(
    f"升到 Lv.{level}，"
    f"HP {old}→{new}，获得属性"
)
'''
        ),
        encoding="utf-8",
    )
    assert len(localization.cjk_literals(path)) == 2


def test_counting_is_by_occurrence_not_by_line(tmp_path: Path, localization) -> None:
    """一行两条文案是两处待翻译文本，按行去重会把它算成一处。"""
    path = tmp_path / "sample.py"
    path.write_text('LABELS = ("确定", "取消")\n', encoding="utf-8")
    assert len(localization.cjk_literals(path)) == 2


def test_baseline_declares_the_metric_it_was_measured_with() -> None:
    """基线是棘轮的刻度，口径变了却没记下来，下一个人会以为是数字漂移。"""
    data = json.loads((ROOT / "scripts" / "localization_baseline.json").read_text(encoding="utf-8"))
    assert data["metric"] == "cjk-literal-occurrences"
    assert data["total"] == sum(data["packages"].values())
