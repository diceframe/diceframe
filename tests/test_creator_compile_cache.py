"""Contract tests for the bounded, digest-keyed manuscript compile cache."""

from __future__ import annotations

import pytest

import src.creator.projects as projects
from src.creator.manuscript import CompileResult


@pytest.fixture(autouse=True)
def _clear_cache():
    projects._COMPILE_CACHE.clear()
    yield
    projects._COMPILE_CACHE.clear()


def _stub(monkeypatch, calls):
    def fake(files, *, locale):
        calls.append((dict(files), locale))
        compiled = {"adventures/x/adventure.json": "{}"}
        return CompileResult(ok=True, files={**files, **compiled}, compiled=compiled)
    monkeypatch.setattr(projects, "compile_project", fake)


def test_identical_sources_hit_cache(monkeypatch):
    calls: list = []
    _stub(monkeypatch, calls)
    files = {"plugin.json": "{}", "manuscript/a.md": "# T\n"}
    first = projects._compile_cached(files, "zh-CN")
    second = projects._compile_cached(files, "zh-CN")
    assert first is second
    assert len(calls) == 1


def test_content_change_invalidates(monkeypatch):
    calls: list = []
    _stub(monkeypatch, calls)
    files = {"plugin.json": "{}", "manuscript/a.md": "# T\n"}
    first = projects._compile_cached(files, "zh-CN")
    changed = {**files, "manuscript/a.md": "# T2\n"}
    second = projects._compile_cached(changed, "zh-CN")
    assert second is not first
    assert len(calls) == 2


def test_locale_is_part_of_key(monkeypatch):
    calls: list = []
    _stub(monkeypatch, calls)
    files = {"plugin.json": "{}", "manuscript/a.md": "# T\n"}
    projects._compile_cached(files, "zh-CN")
    projects._compile_cached(files, "en")
    assert len(calls) == 2


def test_cache_is_bounded(monkeypatch):
    calls: list = []
    _stub(monkeypatch, calls)
    for i in range(projects._COMPILE_CACHE_MAX + 5):
        projects._compile_cached({"manuscript/a.md": f"# {i}\n"}, "zh-CN")
    assert len(projects._COMPILE_CACHE) <= projects._COMPILE_CACHE_MAX


def test_legacy_pack_bypasses_cache(monkeypatch):
    calls: list = []
    _stub(monkeypatch, calls)
    files = {"plugin.json": "{}", "content/x.json": "{}"}
    projects._compile_cached(files, "zh-CN")
    projects._compile_cached(files, "zh-CN")
    assert len(calls) == 2
    assert len(projects._COMPILE_CACHE) == 0


def test_compiled_files_uses_cache(monkeypatch):
    calls: list = []
    _stub(monkeypatch, calls)
    files = {"plugin.json": "{}", "manuscript/a.md": "# T\n"}
    merged, errors = projects._compiled_files(files)
    assert errors == []
    assert "adventures/x/adventure.json" in merged
    projects._compiled_files(files)
    assert len(calls) == 1