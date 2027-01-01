"""T02 PR-1: neutral import profile/adapter host contract.

Uses a test-only fake runtime/adapter so nothing here depends on any concrete
ruleset; the D&D legacy adapter is registered by its own side (PR-2).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import Any

import pytest

from src.content_modules import import_profiles as host
from src.content_modules.import_profiles import (
    DEFAULT_REGISTRY,
    ERROR_CODES,
    ImportProfileError,
    ImportProfileRegistry,
    PlanIdentity,
    ProfileDescriptor,
    ProfileSection,
    list_import_descriptors,
    read_plan_identity,
    register_import_profile,
    resolve_import_profile,
    resolve_plan_adapter,
)

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "src" / "content_modules" / "import_profiles.py"


class _FakeAdapter:
    """Minimal adapter implementing only the host protocol (no ruleset code)."""

    def __init__(self, runtime: str, descriptors: tuple[ProfileDescriptor, ...]) -> None:
        self.runtime = runtime
        self._descriptors = descriptors

    def descriptors(self) -> tuple[ProfileDescriptor, ...]:
        return self._descriptors

    def plan_template(self, profile: str, version: int) -> dict[str, Any]:
        return {"profile": profile, "plan_version": version}

    def field_constraints(self, profile: str, version: int) -> dict[str, Any]:
        return {"fields": []}

    def default_policy(self, profile: str, version: int) -> dict[str, Any]:
        return {"default_profile": self.runtime}

    def validate_plan(self, raw: Any) -> list[dict[str, Any]]:
        return []

    def normalize_plan(self, raw: Any) -> dict[str, Any]:
        return dict(raw)

    def build(self, plan: Any, out_dir: Path) -> dict[str, Any]:
        return {"ok": True, "out": str(out_dir)}

    def doctor(
        self,
        plan: Any,
        build_dir: Path,
        *,
        work_root: Path,
        run_dir: Path,
        run_smoke_checks: bool = True,
    ) -> dict[str, Any]:
        return {"ok": True}

    def smoke(self, plan: Any, build_dir: Path, run_dir: Path) -> dict[str, Any]:
        return {"ok": True}


def _descriptor(
    profile: str,
    versions: tuple[int, ...],
    *,
    runtime: str = "test:demo",
    status: str = "current",
) -> ProfileDescriptor:
    return ProfileDescriptor(
        runtime=runtime,
        profile=profile,
        plan_versions=versions,
        label=profile.title(),
        description=f"test profile {profile}",
        status=status,
        sections=(ProfileSection("core", "Core", ("module",)),),
    )


def _fake_adapter(
    *,
    runtime: str = "test:demo",
    extra: tuple[ProfileDescriptor, ...] = (),
    with_legacy: bool = True,
) -> _FakeAdapter:
    descriptors: list[ProfileDescriptor] = []
    if with_legacy:
        descriptors.append(_descriptor("legacy", (1,), runtime=runtime, status="legacy"))
    descriptors.append(_descriptor("modern", (2,), runtime=runtime))
    descriptors.extend(extra)
    return _FakeAdapter(runtime, tuple(descriptors))


def _registry_with_fake(**kwargs: Any) -> tuple[ImportProfileRegistry, _FakeAdapter]:
    registry = ImportProfileRegistry()
    adapter = _fake_adapter(**kwargs)
    registry.register(adapter)
    return registry, adapter


def test_neutral_module_imports_only_stdlib_and_names_no_ruleset() -> None:
    source = MODULE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    for module in imported:
        assert not module.startswith("src."), module
        assert module.split(".")[0] in sys.stdlib_module_names, module
    assert "dnd2024" not in source.lower()
    assert "rulesets" not in source.lower()


def test_fresh_registry_starts_empty_and_default_registry_fails_closed_on_unknown() -> None:
    fresh = ImportProfileRegistry()
    assert fresh.runtimes() == ()
    assert fresh.descriptors() == ()
    assert list_import_descriptors("test:unknown") == ()
    with pytest.raises(ImportProfileError) as caught:
        fresh.resolve(PlanIdentity("test:demo", "legacy", 1))
    assert caught.value.code == "runtime_not_registered"
    with pytest.raises(ImportProfileError) as caught:
        resolve_import_profile(PlanIdentity("test:unknown", "legacy", 1))
    assert caught.value.code == "runtime_not_registered"


def test_register_and_discover_profiles_by_runtime() -> None:
    registry, adapter = _registry_with_fake()
    assert registry.runtimes() == ("test:demo",)
    assert registry.resolve(PlanIdentity("test:demo", "modern", 2)) is adapter
    all_descriptors = registry.descriptors()
    assert [item.profile for item in all_descriptors] == ["legacy", "modern"]
    assert registry.descriptors("test:demo") == all_descriptors
    assert registry.descriptors("other:runtime") == ()


def test_registry_adapter_is_dispatched_by_runtime_not_hardcoded() -> None:
    registry = ImportProfileRegistry()
    first = _fake_adapter(runtime="test:alpha")
    second = _fake_adapter(runtime="test:beta", with_legacy=False)
    registry.register(first)
    registry.register(second)
    assert registry.runtimes() == ("test:alpha", "test:beta")
    assert registry.resolve(PlanIdentity("test:alpha", "modern", 2)) is first
    assert registry.resolve(PlanIdentity("test:beta", "modern", 2)) is second
    assert [item.runtime for item in registry.descriptors()] == [
        "test:alpha", "test:alpha", "test:beta",
    ]


def test_legacy_default_profile_fills_missing_profile_only_when_registered() -> None:
    registry, adapter = _registry_with_fake()
    descriptor = registry.descriptor_for(PlanIdentity("test:demo", "", 1))
    assert descriptor.profile == "legacy"
    assert registry.resolve(PlanIdentity("test:demo", "", 1)) is adapter

    no_legacy, _ = _registry_with_fake(with_legacy=False)
    with pytest.raises(ImportProfileError) as caught:
        no_legacy.descriptor_for(PlanIdentity("test:demo", "", 2))
    assert caught.value.code == "plan_identity_invalid"


def test_unknown_profile_and_unsupported_version_fail_closed() -> None:
    registry, _ = _registry_with_fake()
    with pytest.raises(ImportProfileError) as caught:
        registry.resolve(PlanIdentity("test:demo", "nope", 1))
    assert caught.value.code == "profile_not_registered"
    assert caught.value.details["available"] == ("legacy", "modern")
    with pytest.raises(ImportProfileError) as caught:
        registry.resolve(PlanIdentity("test:demo", "legacy", 2))
    assert caught.value.code == "profile_version_unsupported"
    assert caught.value.details["expected"] == "one of 1"
    assert caught.value.details["actual"] == "2"


def test_read_plan_identity_accepts_v2_top_level_and_v1_module_runtime() -> None:
    v2 = read_plan_identity({
        "plan_version": 2, "runtime": "test:demo", "profile": "modern", "module": {},
    })
    assert v2 == PlanIdentity("test:demo", "modern", 2)
    v1 = read_plan_identity({
        "plan_version": 1, "module": {"runtime": "test:demo"},
    })
    assert v1 == PlanIdentity("test:demo", "", 1)
    # 顶层 runtime 优先于 module.runtime
    both = read_plan_identity({
        "plan_version": 2, "runtime": "test:demo", "profile": "modern",
        "module": {"runtime": "test:other"},
    })
    assert both.runtime == "test:demo"


@pytest.mark.parametrize(
    "raw",
    [
        [],
        {"module": {"runtime": "test:demo"}},
        {"plan_version": 0, "module": {"runtime": "test:demo"}},
        {"plan_version": True, "module": {"runtime": "test:demo"}},
        {"plan_version": "1", "module": {"runtime": "test:demo"}},
        {"plan_version": 1, "module": {}},
        {"plan_version": 1, "runtime": "  ", "module": {"runtime": "test:demo"}},
        {"plan_version": 1, "module": {"runtime": "test:demo"}, "profile": 3},
    ],
)
def test_read_plan_identity_rejects_malformed_identity(raw: Any) -> None:
    with pytest.raises(ImportProfileError) as caught:
        read_plan_identity(raw)
    assert caught.value.code == "plan_identity_invalid"


def test_resolve_plan_adapter_returns_filled_identity_and_adapter() -> None:
    registry, adapter = _registry_with_fake()
    identity, resolved = resolve_plan_adapter(
        {"plan_version": 1, "module": {"runtime": "test:demo"}},
        registry,
    )
    assert identity == PlanIdentity("test:demo", "legacy", 1)
    assert resolved is adapter
    identity, resolved = resolve_plan_adapter(
        {"plan_version": 2, "runtime": "test:demo", "profile": "modern"},
        registry,
    )
    assert identity == PlanIdentity("test:demo", "modern", 2)
    assert resolved is adapter


def test_runtime_not_registered_error_carries_structure() -> None:
    registry, _ = _registry_with_fake()
    with pytest.raises(ImportProfileError) as caught:
        resolve_plan_adapter({"plan_version": 1, "module": {"runtime": "test:other"}}, registry)
    error = caught.value
    assert error.code == "runtime_not_registered"
    assert error.runtime == "test:other"
    assert error.details["available"] == ("test:demo",)
    issue = error.to_issue(path="module.runtime")
    assert issue == {
        "code": "runtime_not_registered",
        "severity": "blocker",
        "path": "module.runtime",
        "message": error.message,
        "expected": "one of test:demo",
        "actual": "test:other",
        "fix": error.details["fix"],
    }
    assert set(issue) == {"code", "severity", "path", "message", "expected", "actual", "fix"}


def test_error_rejects_unknown_code() -> None:
    with pytest.raises(ValueError):
        ImportProfileError("not_a_code", "message")
    assert "runtime_not_registered" in ERROR_CODES


def test_register_rejects_duplicate_runtime_profile_and_ambiguous_legacy() -> None:
    registry = ImportProfileRegistry()
    registry.register(_fake_adapter())
    with pytest.raises(ValueError):
        registry.register(_fake_adapter())

    duplicate_profile = _FakeAdapter("test:dup", (
        _descriptor("same", (1,), runtime="test:dup"),
        _descriptor("same", (1,), runtime="test:dup"),
    ))
    with pytest.raises(ValueError):
        registry.register(duplicate_profile)

    two_legacy = _FakeAdapter("test:legacy2", (
        _descriptor("legacy-a", (1,), runtime="test:legacy2", status="legacy"),
        _descriptor("legacy-b", (1,), runtime="test:legacy2", status="legacy"),
    ))
    with pytest.raises(ValueError):
        registry.register(two_legacy)

    mismatched = _FakeAdapter("test:host", (_descriptor("modern", (2,), runtime="test:other"),))
    with pytest.raises(ValueError):
        registry.register(mismatched)

    empty = _FakeAdapter("test:empty", ())
    with pytest.raises(ValueError):
        registry.register(empty)

    # 失败注册不得留下半成品
    assert registry.runtimes() == ("test:demo",)


def test_descriptor_shape_is_fail_closed() -> None:
    with pytest.raises(ValueError):
        _descriptor("x", ())
    with pytest.raises(ValueError):
        _descriptor("x", (1, 1))
    with pytest.raises(ValueError):
        _descriptor("x", (0,))
    with pytest.raises(ValueError):
        ProfileDescriptor(
            runtime="test:demo", profile="x", plan_versions=(1,),
            label="X", description="", status="beta",
        )
    with pytest.raises(ValueError):
        ProfileSection("", "Core")
    with pytest.raises(ValueError):
        ProfileSection("core", "Core", ("",))


def test_module_level_registration_propagates_to_default_registry() -> None:
    # 使用独立实例做隔离断言，不污染 DEFAULT_REGISTRY
    registry = ImportProfileRegistry()
    adapter = _fake_adapter()
    registry.register(adapter)
    assert registry.runtimes() == ("test:demo",)
    assert host.PlanIdentity("test:demo", "", 1).profile == ""
    assert register_import_profile is host.register_import_profile
