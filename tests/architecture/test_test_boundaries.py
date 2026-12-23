"""Test-suite ownership boundaries (AST + manifest, shrink-only).

tests/ownership.toml is the single source of truth for which suite owns a test
file.  These guards keep the split honest while the dnd2024 runtime is still
in-tree:

- a core-owned test may not add a new direct import of src.rulesets.dnd2024
  (existing ones are recorded in test_ownership_baseline and must shrink);
- every test file under tests/rulesets/ must be claimed by a ruleset owner in
  the manifest or declared as a generic contract test;
- declared owner globs must keep matching real files.

Synthetic regressions use tmp_path so the guards never depend on the current
shape of the real test tree.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.architecture_fitness import DependencyDebt, assert_debt_matches_allowlist
from scripts.test_ownership import (
    DND2024_MODULE,
    OwnershipManifestError,
    classify_test_path,
    core_owned_rulesets_tests,
    load_ownership,
    scan_test_ruleset_imports,
    stale_owner_globs,
    relative_test_path,
)
from test_ownership_baseline import (
    CORE_DND2024_IMPORT_ALLOWLIST,
    GENERIC_TESTS_IN_RULESETS,
)

ROOT = Path(__file__).resolve().parents[2]
TESTS_ROOT = ROOT / "tests"
_OWNERSHIP_KIND = "test_ownership"


def test_core_ruleset_imports_match_shrink_only_baseline() -> None:
    manifest = load_ownership(ROOT)
    actual: set[DependencyDebt] = set()
    for repo_path in scan_test_ruleset_imports(ROOT):
        rel = relative_test_path(TESTS_ROOT, ROOT / repo_path)
        assert rel is not None
        if classify_test_path(rel, manifest) == "core":
            actual.add(DependencyDebt(repo_path, _OWNERSHIP_KIND, DND2024_MODULE))
    allowed = {
        DependencyDebt(path, _OWNERSHIP_KIND, DND2024_MODULE)
        for path in CORE_DND2024_IMPORT_ALLOWLIST
    }
    assert_debt_matches_allowlist(actual, allowed, boundary="core-owned tests -> dnd2024 runtime")


def test_rulesets_directory_is_claimed_or_declared_generic() -> None:
    manifest = load_ownership(ROOT)
    actual = {
        DependencyDebt(path, _OWNERSHIP_KIND, "core")
        for path in core_owned_rulesets_tests(ROOT, manifest)
    }
    allowed = {
        DependencyDebt(path, _OWNERSHIP_KIND, "core")
        for path in GENERIC_TESTS_IN_RULESETS
    }
    assert_debt_matches_allowlist(
        actual,
        allowed,
        boundary="tests/rulesets file unclaimed by a ruleset owner",
    )


def test_owner_globs_match_existing_files() -> None:
    manifest = load_ownership(ROOT)
    stale = stale_owner_globs(ROOT, manifest)
    assert not stale, "stale globs in tests/ownership.toml (fix or remove):\n" + "\n".join(stale)


def test_dnd2024_owner_claims_its_named_tests() -> None:
    manifest = load_ownership(ROOT)
    assert classify_test_path("rulesets/test_dnd2024_combat.py", manifest) == "dnd2024"
    assert classify_test_path("test_dndmod_homebrew.py", manifest) == "dnd2024"
    assert classify_test_path("rulesets/test_dnd2024_helpers.py", manifest) == "dnd2024"
    # The workbench protocol tests belong to the generic contract owner.
    assert classify_test_path("rulesets/test_character_workbench_protocol.py", manifest) == "core"
    assert classify_test_path("rulesets/test_runtime_registry.py", manifest) == "core"


def test_missing_manifest_fails_closed(tmp_path: Path) -> None:
    with pytest.raises(OwnershipManifestError):
        load_ownership(tmp_path)


def _write_manifest(tmp_path: Path) -> None:
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "ownership.toml").write_text(
        'schema = 1\n\n[[owners]]\nname = "dnd2024"\nglobs = ["test_dnd2024_*.py"]\n',
        encoding="utf-8",
    )


def test_new_core_test_importing_dnd2024_is_flagged(tmp_path: Path) -> None:
    _write_manifest(tmp_path)
    tests_dir = tmp_path / "tests"
    (tests_dir / "test_new_root.py").write_text(
        "from src.rulesets.dnd2024.runtime import Dnd2024Runtime\n", encoding="utf-8"
    )
    (tests_dir / "rulesets").mkdir()
    (tests_dir / "rulesets" / "test_new_rule.py").write_text(
        "from src.rulesets import dnd2024\n", encoding="utf-8"
    )
    (tests_dir / "rulesets" / "test_dnd2024_claimed.py").write_text(
        "from src.rulesets.dnd2024 import runtime\n", encoding="utf-8"
    )
    (tests_dir / "architecture").mkdir()
    (tests_dir / "architecture" / "test_scans_source.py").write_text(
        "from src.rulesets.dnd2024 import runtime\n", encoding="utf-8"
    )

    manifest = load_ownership(tmp_path)
    importers = scan_test_ruleset_imports(tmp_path)

    assert importers == {
        "tests/test_new_root.py",
        "tests/rulesets/test_new_rule.py",
        "tests/rulesets/test_dnd2024_claimed.py",
    }
    assert classify_test_path("test_new_root.py", manifest) == "core"
    assert classify_test_path("rulesets/test_new_rule.py", manifest) == "core"
    assert classify_test_path("rulesets/test_dnd2024_claimed.py", manifest) == "dnd2024"


def test_unclaimed_rulesets_test_is_reported_core(tmp_path: Path) -> None:
    _write_manifest(tmp_path)
    rulesets = tmp_path / "tests" / "rulesets"
    rulesets.mkdir()
    (rulesets / "test_mystery_rule.py").write_text("assert True\n", encoding="utf-8")
    (rulesets / "test_dnd2024_owned.py").write_text("assert True\n", encoding="utf-8")

    manifest = load_ownership(tmp_path)

    assert core_owned_rulesets_tests(tmp_path, manifest) == {"tests/rulesets/test_mystery_rule.py"}
