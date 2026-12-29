"""Unit tests for scripts/ci_path_filter.py (PR CI path filtering & fail-closed guarantees)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from scripts import ci_path_filter as cpf
from scripts.test_ownership import load_ownership


def test_pure_docs_skips_all_heavy_jobs() -> None:
    flags = cpf.classify_paths(
        [
            "README.md",
            "README_EN.md",
            "docs/ARCHITECTURE_CN.md",
            "docs/ENGINEERING_RULES.md",
            "AGENTS.md",
            "RELEASE_NOTES.md",
        ]
    )
    assert flags == cpf.all_flags(False)


def test_tested_docs_trigger_expected_owning_suites() -> None:
    for path in (
        "docs/adr/0019-sample.md",
        "docs/rulesets/CONTRACT_LEDGER.md",
        "docs/content-sync/fixtures/sample.json",
    ):
        flags = cpf.classify_paths([path])
        assert flags["backend_core"] is True, path
        assert flags["backend_dnd"] is False, path
        assert flags["frontend_v3"] is False, path
        assert flags["browser_smoke_v3"] is False, path
        assert flags["launcher"] is False, path
        assert flags["embedding"] is False, path

    for path in (
        "docs/rulesets/dnd2024/content_pack/schema/spell.schema.json",
        "docs/rulesets/dnd2024/AUTOMATION_COVERAGE.md",
    ):
        flags = cpf.classify_paths([path])
        assert flags["backend_dnd"] is True, path
        assert flags["backend_core"] is False, path

    for path in ("docs/plugins/EXTENDING_CN.md", "docs/plugins/EXTENDING_EN.md"):
        flags = cpf.classify_paths([path])
        assert flags["backend_core"] is True, path
        assert flags["backend_dnd"] is True, path
        assert flags["frontend_v3"] is False, path


def test_pure_frontend_v3_skips_heavy_backend_shards_and_windows_jobs() -> None:
    flags = cpf.classify_paths(
        [
            "frontend-v3/src/pages/HomePage.vue",
            "frontend-v3/src/i18n/locales/zh-CN.json",
        ]
    )
    assert flags["backend_static"] is True
    assert flags["frontend_v3"] is True
    assert flags["browser_smoke_v3"] is True
    assert flags["backend_core"] is False
    assert flags["backend_dnd"] is False
    assert flags["launcher"] is False
    assert flags["embedding"] is False


def test_frontend_v3_cross_stack_contract_files_trigger_backend_suites() -> None:
    for path in (
        "frontend-v3/package.json",
        "frontend-v3/src/features/rulesets/workbench/types.gen.ts",
        "frontend-v3/src/peer/game/operationRegistry.ts",
    ):
        flags = cpf.classify_paths([path])
        assert flags["backend_core"] is True, path
        assert flags["frontend_v3"] is True, path
        assert flags["browser_smoke_v3"] is True, path
        assert flags["backend_dnd"] is False, path

    builder_flags = cpf.classify_paths(
        ["frontend-v3/src/features/rulesets/dnd2024/builder/builderTypes.ts"]
    )
    assert builder_flags["backend_dnd"] is True
    assert builder_flags["frontend_v3"] is True
    assert builder_flags["browser_smoke_v3"] is True


def test_webui_backend_change_triggers_browser_smoke_but_not_launcher_or_embedding() -> None:
    flags = cpf.classify_paths(["src/webui/routes_game.py"])
    assert flags["backend_static"] is True
    assert flags["backend_core"] is True
    assert flags["backend_dnd"] is True
    assert flags["browser_smoke_v3"] is True
    assert flags["frontend_v3"] is False
    assert flags["launcher"] is False
    assert flags["embedding"] is False


def test_localization_registry_triggers_frontend_v3_too() -> None:
    flags = cpf.classify_paths(["src/localization/registry.json"])
    assert flags["backend_static"] is True
    assert flags["backend_core"] is True
    assert flags["backend_dnd"] is True
    assert flags["frontend_v3"] is True
    assert flags["browser_smoke_v3"] is True
    assert flags["launcher"] is False
    assert flags["embedding"] is False


def test_launcher_related_changes_trigger_windows_launcher() -> None:
    for path in (
        "src/launcher/DiceFrameLauncher.cs",
        "scripts/build_launcher.py",
        "tests/test_launcher_lifecycle.py",
        "tests/fixtures/launcher_lifecycle/fake_web_server.py",
    ):
        flags = cpf.classify_paths([path])
        assert flags["launcher"] is True, path
        assert flags["backend_core"] is True, path
        assert flags["backend_dnd"] is False, path
        assert flags["frontend_v3"] is False, path
        assert flags["browser_smoke_v3"] is False, path
        assert flags["embedding"] is False, path

    for path in (
        "src/webui/services/launcher_link.py",
        "src/webui/services/launcher_promotion.py",
    ):
        flags = cpf.classify_paths([path])
        assert flags["launcher"] is True, path
        assert flags["backend_core"] is True, path

    portable_script = cpf.classify_paths(["scripts/build_portable.py"])
    assert portable_script["launcher"] is True
    assert portable_script["embedding"] is True


def test_embedding_and_locks_trigger_embedding_runtime() -> None:
    for path in (
        "scripts/smoke_test_local_embedding.py",
        "scripts/build_docker_update.py",
        "requirements-docker-amd64.lock",
        "requirements-embedding.txt",
        "src/memory/local_embedding.py",
    ):
        flags = cpf.classify_paths([path])
        assert flags["embedding"] is True, path
        assert flags["launcher"] is False, path

    portable = cpf.classify_paths(["requirements-portable.lock"])
    assert portable["embedding"] is True
    assert portable["launcher"] is True
    assert portable["backend_static"] is True


def test_e2e_fixtures_and_v3_baselines_trigger_expected_suites() -> None:
    for path in (
        "scripts/run_v3_e2e.py",
        "scripts/prepare_e2e_data.py",
        "scripts/e2e_fake_hub.py",
        "scripts/e2e_coc_fixture.py",
        "scripts/e2e_choice_fixture.py",
        "scripts/e2e_dnd_window_fixture.py",
        "scripts/e2e_recovery_fixture.py",
    ):
        flags = cpf.classify_paths([path])
        assert flags["browser_smoke_v3"] is True, path
        assert flags["backend_core"] is True, path
        assert flags["backend_dnd"] is False, path

    for path in (
        "scripts/v3_design_system_baseline.json",
        "scripts/v3_design_system_debt_baseline.json",
    ):
        flags = cpf.classify_paths([path])
        assert flags["frontend_v3"] is True, path
        assert flags["backend_static"] is True, path
        assert flags["backend_dnd"] is False, path


def test_tools_triggers_backend_static_for_mypy() -> None:
    flags = cpf.classify_paths(["tools/df_import/plan.py"])
    assert flags["backend_static"] is True
    assert flags["backend_core"] is True
    assert flags["backend_dnd"] is True
    assert flags["frontend_v3"] is False


def test_docker_workflow_and_env_example_trigger_backend_core() -> None:
    for path in (".github/workflows/docker.yml", ".env.example"):
        flags = cpf.classify_paths([path])
        assert flags["backend_core"] is True, path
        assert flags["backend_dnd"] is False, path
        assert flags["frontend_v3"] is False, path


def test_ci_workflow_change_runs_everything() -> None:
    for path in (
        ".github/workflows/ci.yml",
        "scripts/ci_path_filter.py",
        "scripts/merge_pytest_durations.py",
        "scripts/test_ownership.py",
    ):
        assert cpf.classify_paths([path]) == cpf.all_flags(True)


def test_non_tested_github_workflow_skips_ci_suites() -> None:
    assert cpf.classify_paths([".github/workflows/release.yml"]) == cpf.all_flags(False)


def test_unknown_path_and_empty_input_fail_closed() -> None:
    assert cpf.classify_paths(["some_new_top_level_file.xyz"]) == cpf.all_flags(True)
    assert cpf.classify_paths([]) == cpf.all_flags(True)
    assert cpf.classify_paths(["   ", ""]) == cpf.all_flags(True)


def test_dnd2024_ownership_manifest_stays_in_sync_dynamically() -> None:
    manifest = load_ownership(cpf.REPO_ROOT)
    for rule in manifest.owners:
        for glob in rule.globs:
            sample = glob.replace("*", "sample")
            flags = cpf.classify_paths([f"tests/{sample}"])
            assert flags["backend_dnd"] is True, f"tests/{sample}"
            assert flags["backend_core"] is True, f"tests/{sample}"
            assert flags["frontend_v3"] is False
            assert flags["browser_smoke_v3"] is False


def test_missing_ownership_manifest_fails_closed_for_tests(tmp_path: Path) -> None:
    flags = cpf.classify_paths(["tests/test_something.py"], repo_root=tmp_path)
    assert flags == cpf.all_flags(True)


def test_windows_backslash_paths_are_normalized() -> None:
    flags = cpf.classify_paths([r"docs\GUIDE_CN.md"])
    assert flags == cpf.all_flags(False)


def test_cli_from_git_fails_closed_when_not_a_git_repo(tmp_path: Path) -> None:
    out_file = tmp_path / "github_output.txt"
    rc = cpf.main(
        [
            "--from-git",
            "0000000",
            "1111111",
            "--repo-root",
            str(tmp_path),
            "--github-output",
            str(out_file),
        ]
    )
    assert rc == 0
    lines = dict(line.split("=", 1) for line in out_file.read_text(encoding="utf-8").splitlines())
    assert set(lines) == set(cpf.ALL_FLAGS)
    assert all(val == "true" for val in lines.values())


def test_cli_from_git_handles_merge_commit_and_non_ascii_paths(tmp_path: Path) -> None:
    def _git(*args: str) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(tmp_path),
            check=True,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip()

    _git("init", "-b", "main")
    _git("config", "user.email", "ci@example.com")
    _git("config", "user.name", "CI")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "说明.md").write_text("v1\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "base")
    base_sha = _git("rev-parse", "HEAD")

    _git("checkout", "-b", "pr-branch")
    (tmp_path / "docs" / "说明.md").write_text("v2\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "doc tweak")
    head_sha = _git("rev-parse", "HEAD")

    _git("checkout", "main")
    _git("merge", "--no-ff", "pr-branch", "-m", "merge pr")

    out_file = tmp_path / "out.txt"
    rc = cpf.main(
        [
            "--from-git",
            base_sha,
            head_sha,
            "--repo-root",
            str(tmp_path),
            "--github-output",
            str(out_file),
        ]
    )
    assert rc == 0
    lines = dict(line.split("=", 1) for line in out_file.read_text(encoding="utf-8").splitlines())
    assert all(val == "false" for val in lines.values())


def test_cli_from_git_ignores_unrelated_merge_commit_when_head2_mismatches(tmp_path: Path) -> None:
    def _git(*args: str) -> str:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(tmp_path),
            check=True,
            capture_output=True,
            text=True,
        )
        return proc.stdout.strip()

    _git("init", "-b", "main")
    _git("config", "user.email", "ci@example.com")
    _git("config", "user.name", "CI")
    (tmp_path / "README.md").write_text("v1\n", encoding="utf-8")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "base")
    base_sha = _git("rev-parse", "HEAD")

    # Feature branch changes src/app.py, then merges a doc-only update from main.
    _git("checkout", "-b", "feature")
    (tmp_path / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "code change")

    _git("checkout", "main")
    (tmp_path / "README.md").write_text("v2\n", encoding="utf-8")
    _git("add", ".")
    _git("commit", "-m", "main doc")
    main_tip = _git("rev-parse", "HEAD")

    _git("checkout", "feature")
    _git("merge", "--no-ff", "main", "-m", "sync main")
    head_sha = _git("rev-parse", "HEAD")
    assert _git("rev-parse", "HEAD^2") == main_tip
    assert main_tip != head_sha

    out_file = tmp_path / "out.txt"
    rc = cpf.main(
        [
            "--from-git",
            base_sha,
            head_sha,
            "--repo-root",
            str(tmp_path),
            "--github-output",
            str(out_file),
        ]
    )
    assert rc == 0
    lines = dict(line.split("=", 1) for line in out_file.read_text(encoding="utf-8").splitlines())
    # Must see src/app.py from base...head rather than mistakenly diffing HEAD^1..HEAD (doc-only).
    assert lines["backend_core"] == "true"
    assert lines["backend_dnd"] == "true"
