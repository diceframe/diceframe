"""Structural validation tests for ``mechanics`` contributions (ABI v1 §2)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from src.plugin_host.mechanics_manifest import validate_mechanics_contribution

WASM_BYTES = b"\x00asm\x01\x00\x00\x00"


def make_entry(**overrides) -> dict:
    digest = hashlib.sha256(WASM_BYTES).hexdigest()
    entry = {
        "kind": "mechanics",
        "contribution_id": "core-mechanics",
        "entry": "mechanics/core.wasm",
        "sha256": f"sha256:{digest}",
        "api_version": 1,
        "hooks": ["derive", "resolve"],
        "capabilities": ["rng", "state"],
        "state_schema_version": 1,
        "limits": {"fuel_per_call": 100000, "timeout_ms": 100},
    }
    entry.update(overrides)
    return entry


def with_wasm(tmp_path: Path) -> Path:
    target = tmp_path / "mechanics" / "core.wasm"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(WASM_BYTES)
    return tmp_path


def test_valid_entry_passes_shallow_and_deep(tmp_path: Path) -> None:
    directory = with_wasm(tmp_path)
    assert validate_mechanics_contribution(make_entry()) == ()
    assert validate_mechanics_contribution(make_entry(), directory=directory) == ()


@pytest.mark.parametrize("raw", [None, "", "   ", 7])
def test_entry_is_required(raw) -> None:
    blockers = validate_mechanics_contribution(make_entry(entry=raw))
    assert "mechanics_entry_missing" in blockers


@pytest.mark.parametrize("raw", [
    "/abs/core.wasm",
    "../core.wasm",
    "mechanics/../../core.wasm",
    "mechanics/core.txt",
    "core.wasm.bin",
    "C:core.wasm",
    "mechanics/x:y.wasm",
    "mechanics./core.wasm",
    "mechanics/core?.wasm",
    "mechanics/<core>.wasm",
])
def test_entry_path_must_be_relative_wasm_inside_pack(raw: str) -> None:
    blockers = validate_mechanics_contribution(make_entry(entry=raw))
    assert "mechanics_entry_invalid" in blockers


def test_entry_missing_on_disk_is_reported_only_with_directory(tmp_path: Path) -> None:
    assert validate_mechanics_contribution(make_entry()) == ()
    assert "mechanics_entry_missing" in validate_mechanics_contribution(make_entry(), directory=tmp_path)


def test_entry_outside_pack_is_rejected_on_deep_validation(tmp_path: Path) -> None:
    directory = with_wasm(tmp_path / "pack")
    outside = tmp_path / "core.wasm"
    outside.write_bytes(WASM_BYTES)
    blockers = validate_mechanics_contribution(make_entry(entry="../core.wasm"), directory=directory)
    assert "mechanics_entry_invalid" in blockers


def test_digest_format_and_match(tmp_path: Path) -> None:
    directory = with_wasm(tmp_path)
    bad_format = make_entry(sha256="sha256:xyz")
    assert "mechanics_digest_invalid" in validate_mechanics_contribution(bad_format)
    missing = make_entry()
    missing.pop("sha256")
    assert "mechanics_digest_invalid" in validate_mechanics_contribution(missing)
    mismatch = make_entry(sha256="sha256:" + "0" * 64)
    assert validate_mechanics_contribution(mismatch) == ()
    assert "mechanics_digest_mismatch" in validate_mechanics_contribution(mismatch, directory=directory)


@pytest.mark.parametrize("value", [0, 2, True, "1", None])
def test_api_version_must_be_integer_one(value) -> None:
    assert "mechanics_unsupported_api_version" in validate_mechanics_contribution(make_entry(api_version=value))


@pytest.mark.parametrize("hooks", [[], ["resolve", "resolve"], "resolve", [1], None])
def test_hooks_shape_is_reported_separately(hooks) -> None:
    blockers = validate_mechanics_contribution(make_entry(hooks=hooks))
    assert "mechanics_hooks_invalid" in blockers


def test_unknown_hook_name_is_reported() -> None:
    assert "mechanics_unknown_hook" in validate_mechanics_contribution(make_entry(hooks=["bogus"]))


@pytest.mark.parametrize("capabilities", [["net"], ["rng", "rng"], "rng", [1], None])
def test_capabilities_are_a_closed_set(capabilities) -> None:
    blockers = validate_mechanics_contribution(make_entry(capabilities=capabilities))
    assert "mechanics_unknown_capability" in blockers


def test_empty_capabilities_is_allowed() -> None:
    assert validate_mechanics_contribution(make_entry(capabilities=[])) == ()


@pytest.mark.parametrize("value", [0, -1, True, "1", None])
def test_state_schema_version_must_be_positive_integer(value) -> None:
    blockers = validate_mechanics_contribution(make_entry(state_schema_version=value))
    assert "mechanics_state_schema_version_invalid" in blockers


def test_limits_must_be_an_object_with_closed_fields() -> None:
    assert "mechanics_limit_invalid" in validate_mechanics_contribution(make_entry(limits="low"))
    blockers = validate_mechanics_contribution(make_entry(limits={"extra": 1}))
    assert "contribution_field_unknown:mechanics.limits.extra" in blockers


@pytest.mark.parametrize("fuel, expected_ok", [
    (10_000, True),
    (10_000_000, True),
    (9_999, False),
    (10_000_001, False),
    (True, False),
    (1.5, False),
])
def test_fuel_limit_range(fuel, expected_ok: bool) -> None:
    blockers = validate_mechanics_contribution(make_entry(limits={"fuel_per_call": fuel}))
    assert ("mechanics_limit_out_of_range:fuel_per_call" in blockers) is (not expected_ok)


@pytest.mark.parametrize("timeout, expected_ok", [
    (10, True),
    (250, True),
    (9, False),
    (251, False),
    (False, False),
])
def test_timeout_limit_range(timeout, expected_ok: bool) -> None:
    blockers = validate_mechanics_contribution(make_entry(limits={"timeout_ms": timeout}))
    assert ("mechanics_limit_out_of_range:timeout_ms" in blockers) is (not expected_ok)


def test_limits_are_optional() -> None:
    entry = make_entry()
    entry.pop("limits")
    assert validate_mechanics_contribution(entry) == ()


def test_unknown_fields_are_rejected() -> None:
    blockers = validate_mechanics_contribution(make_entry(extra_field=1))
    assert blockers == ("contribution_field_unknown:mechanics.extra_field",)


def test_entry_case_mismatch_is_reported(tmp_path: Path) -> None:
    target = tmp_path / "Mechanics" / "core.wasm"
    target.parent.mkdir(parents=True)
    target.write_bytes(WASM_BYTES)
    blockers = validate_mechanics_contribution(make_entry(), directory=tmp_path)
    assert blockers
    assert set(blockers) & {"mechanics_entry_invalid", "mechanics_entry_missing"}


def test_unreadable_entry_becomes_blocker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = with_wasm(tmp_path)
    original = Path.read_bytes

    def deny(self: Path) -> bytes:
        if self.name == "core.wasm":
            raise PermissionError("locked")
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", deny)
    blockers = validate_mechanics_contribution(make_entry(), directory=directory)
    assert "mechanics_entry_unreadable" in blockers
