#!/usr/bin/env python3
"""Classify changed files into CI job execution flags (fail-closed).

Used by `.github/workflows/ci.yml` on `pull_request` events so pure-doc,
pure-frontend, or isolated component PRs skip unrelated heavy suites while
keeping every required branch-protection check passing and fail-closed.

Any unrecognized path, empty diff on error, unreadable ownership manifest,
or git failure falls back to enabling ALL flags (`true`) so CI never silently
skips a real regression.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.test_ownership import (  # noqa: E402
    DEFAULT_OWNER,
    OwnershipManifest,
    OwnershipManifestError,
    classify_test_path,
    load_ownership,
)

ALL_FLAGS: tuple[str, ...] = (
    "backend_static",
    "backend_core",
    "backend_dnd",
    "frontend_v3",
    "browser_smoke_v3",
    "launcher",
    "embedding",
)

# Root-level docs / metadata files that are NOT asserted by any test suite.
# Note: `.env.example` IS asserted by tests/test_docker_compose_env.py (core).
PURE_DOC_FILES: frozenset[str] = frozenset(
    {
        ".gitignore",
        "AGENTS.md",
        "CONTRIBUTING.md",
        "LICENSE",
        "README.md",
        "README_EN.md",
        "README_zh-CN.md",
        "RELEASE_NOTES.md",
        "THIRD_PARTY_NOTICES.md",
    }
)

# Docs paths asserted by backend_core tests.
CORE_TESTED_DOC_PREFIXES: tuple[str, ...] = (
    "docs/adr/",
    "docs/content-sync/",
)
CORE_TESTED_DOC_EXACT: frozenset[str] = frozenset(
    {
        "docs/rulesets/CONTRACT_LEDGER.md",
        "docs/plugins/EXTENDING_CN.md",
        "docs/plugins/EXTENDING_EN.md",
    }
)

# Docs paths asserted by backend_dnd tests.
DND_TESTED_DOC_PREFIXES: tuple[str, ...] = (
    "docs/rulesets/dnd2024/content_pack/schema/",
)
DND_TESTED_DOC_EXACT: frozenset[str] = frozenset(
    {
        "docs/rulesets/dnd2024/AUTOMATION_COVERAGE.md",
        "docs/plugins/EXTENDING_CN.md",
        "docs/plugins/EXTENDING_EN.md",
    }
)

# Workflow / CI-infrastructure files that must trigger every CI job.
CI_SELF_FILES: frozenset[str] = frozenset(
    {
        ".github/workflows/ci.yml",
        "scripts/ci_path_filter.py",
        "scripts/merge_pytest_durations.py",
        "scripts/test_ownership.py",
    }
)

# Non-CI workflow files that ARE asserted by backend_core tests.
CORE_TESTED_GITHUB_FILES: frozenset[str] = frozenset(
    {
        ".github/workflows/docker.yml",
    }
)

# frontend-v3 files that are cross-checked by backend_core / backend_dnd tests.
FRONTEND_V3_CORE_CONTRACT_FILES: frozenset[str] = frozenset(
    {
        "frontend-v3/package.json",
        "frontend-v3/src/features/rulesets/workbench/types.gen.ts",
        "frontend-v3/src/peer/game/operationRegistry.ts",
    }
)
FRONTEND_V3_DND_CONTRACT_FILES: frozenset[str] = frozenset(
    {
        "frontend-v3/src/features/rulesets/dnd2024/builder/builderTypes.ts",
    }
)

# Shared build / dependency files that affect multiple suites.
PYTHON_DEP_FILES: frozenset[str] = frozenset(
    {
        "pyproject.toml",
        "requirements.txt",
        "requirements-dev.txt",
    }
)

EMBEDDING_LOCK_FILES: frozenset[str] = frozenset(
    {
        "requirements-embedding.txt",
        "requirements-portable.lock",
        "requirements-docker-amd64.lock",
    }
)

LAUNCHER_TEST_FILES: frozenset[str] = frozenset(
    {
        "tests/test_build_launcher.py",
        "tests/test_launcher_promotion.py",
        "tests/test_launcher_lifecycle.py",
    }
)

LAUNCHER_SCRIPT_FILES: frozenset[str] = frozenset(
    {
        "scripts/build_launcher.py",
    }
)

EMBEDDING_SCRIPT_FILES: frozenset[str] = frozenset(
    {
        "scripts/build_portable.py",
        "scripts/build_docker_update.py",
        "scripts/smoke_test_local_embedding.py",
        "scripts/validate_portable_lock.py",
    }
)

FRONTEND_V3_SHARED_SCRIPTS: frozenset[str] = frozenset(
    {
        "scripts/audit_v3_locales.py",
        "scripts/audit_v3_design_system.py",
        "scripts/audit_v3_api_contracts.py",
        "scripts/v3_design_system_baseline.json",
        "scripts/v3_design_system_debt_baseline.json",
    }
)

E2E_SCRIPT_EXACT: frozenset[str] = frozenset(
    {
        "scripts/run_v3_e2e.py",
        "scripts/prepare_e2e_data.py",
    }
)

DOCKER_INFRA_FILES: frozenset[str] = frozenset(
    {
        "Dockerfile",
        ".dockerignore",
        "docker-compose.yml",
        "docker-compose.acme-challenge.yml",
        "docker-compose.extra-http-port.yml",
        "docker-compose.extra-https-port.yml",
    }
)


def all_flags(value: bool) -> dict[str, bool]:
    return {name: value for name in ALL_FLAGS}


def _normalize_path(raw: str) -> str:
    path = raw.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def _is_e2e_script(path: str) -> bool:
    if path in E2E_SCRIPT_EXACT:
        return True
    if path.startswith("scripts/e2e_") and path.endswith(".py"):
        return True
    return False


def _is_launcher_service_file(path: str) -> bool:
    return path.startswith("src/webui/services/launcher_") and path.endswith(".py")


def _load_manifest_or_none(repo_root: Path) -> OwnershipManifest | None:
    try:
        return load_ownership(repo_root)
    except (OwnershipManifestError, OSError):
        return None


def classify_file(
    raw_path: str,
    *,
    manifest: OwnershipManifest | None = None,
) -> dict[str, bool]:
    """Return the required CI flags for a single changed repository-relative path."""
    path = _normalize_path(raw_path)
    if not path:
        return all_flags(False)

    flags = all_flags(False)

    # 1. CI self-modification: run everything to validate the workflow itself.
    if path in CI_SELF_FILES:
        return all_flags(True)

    # 2. Other .github files (docker.yml is tested by backend_core; others skip CI).
    if path.startswith(".github/"):
        if path in CORE_TESTED_GITHUB_FILES:
            flags["backend_core"] = True
        return flags

    # 3. Pure root docs/metadata.
    if path in PURE_DOC_FILES:
        return flags

    # 4. .env.example is asserted by tests/test_docker_compose_env.py (core).
    if path == ".env.example":
        flags["backend_core"] = True
        return flags

    # 5. docs/ subtree: tested contract/architecture docs trigger their owning suites.
    if path.startswith("docs/"):
        if path in CORE_TESTED_DOC_EXACT or path.startswith(CORE_TESTED_DOC_PREFIXES):
            flags["backend_core"] = True
        if path in DND_TESTED_DOC_EXACT or path.startswith(DND_TESTED_DOC_PREFIXES):
            flags["backend_dnd"] = True
        return flags

    # 6. Python dependency & project config files.
    if path in PYTHON_DEP_FILES:
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["backend_dnd"] = True
        flags["browser_smoke_v3"] = True
        flags["launcher"] = True
        flags["embedding"] = True
        return flags

    if path in EMBEDDING_LOCK_FILES:
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["embedding"] = True
        if path == "requirements-portable.lock":
            flags["launcher"] = True
        return flags

    # 7. frontend-v3 subtree:
    #    - frontend_v3 runs typecheck/lint/vitest/locales:check/audit:ui/build
    #    - browser_smoke_v3 runs Playwright against real backend
    #    - backend_static runs audit_v3_api_contracts.py + test_audit_v3_design_system.py
    #    - cross-stack contract files also trigger backend_core / backend_dnd
    if path.startswith("frontend-v3/"):
        flags["backend_static"] = True
        flags["frontend_v3"] = True
        flags["browser_smoke_v3"] = True
        if path in FRONTEND_V3_CORE_CONTRACT_FILES:
            flags["backend_core"] = True
        if path in FRONTEND_V3_DND_CONTRACT_FILES:
            flags["backend_dnd"] = True
        return flags

    # 8. Frozen frontend-v2, legal/, web_ui.bat (checked by release/packaging tests).
    if path.startswith("frontend-v2/") or path.startswith("legal/") or path == "web_ui.bat":
        flags["backend_core"] = True
        return flags

    # 9. Shared static assets (favicon.svg is also compiled into the Windows launcher).
    if path.startswith("static-shared/"):
        flags["backend_core"] = True
        flags["browser_smoke_v3"] = True
        if path == "static-shared/favicon.svg":
            flags["launcher"] = True
        return flags

    # 10. Windows launcher sources.
    if path.startswith("src/launcher/"):
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["launcher"] = True
        return flags

    # 11. Local embedding runtime & Docker launcher sources.
    if path.startswith("src/memory/") or path.startswith("src/docker_launcher/"):
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["backend_dnd"] = True
        flags["browser_smoke_v3"] = True
        flags["embedding"] = True
        return flags

    # 12. Localization registry is imported directly by frontend-v3/src/i18n/policy.ts.
    if path == "src/localization/registry.json":
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["backend_dnd"] = True
        flags["frontend_v3"] = True
        flags["browser_smoke_v3"] = True
        return flags

    # 13. WebUI launcher service modules (used by Windows launcher tests too).
    if _is_launcher_service_file(path):
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["backend_dnd"] = True
        flags["browser_smoke_v3"] = True
        flags["launcher"] = True
        return flags

    # 14. All other src/ (including src/rulesets/dnd2024/) and web_server.py.
    if path.startswith("src/") or path == "web_server.py":
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["backend_dnd"] = True
        flags["browser_smoke_v3"] = True
        return flags

    # 15. Templates, prompts, plugins (runtime data loaded by backend & E2E).
    if path.startswith(("templates/", "prompts/", "plugins/")):
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["backend_dnd"] = True
        flags["browser_smoke_v3"] = True
        return flags

    # 16. Tools (tools/df_import/*.py is also checked by mypy in backend_static).
    if path.startswith("tools/"):
        flags["backend_static"] = True
        flags["backend_core"] = True
        flags["backend_dnd"] = True
        return flags

    # 17. Scripts.
    if path.startswith("scripts/"):
        flags["backend_static"] = True
        flags["backend_core"] = True
        matched_specific = False
        if path in LAUNCHER_SCRIPT_FILES:
            flags["launcher"] = True
            matched_specific = True
        if path in EMBEDDING_SCRIPT_FILES:
            flags["embedding"] = True
            # build_portable.py is also imported by test_build_launcher.py.
            if path == "scripts/build_portable.py":
                flags["launcher"] = True
            matched_specific = True
        if path in FRONTEND_V3_SHARED_SCRIPTS:
            flags["frontend_v3"] = True
            matched_specific = True
        if _is_e2e_script(path):
            flags["browser_smoke_v3"] = True
            matched_specific = True
        if matched_specific:
            return flags
        # Unknown scripts (e.g. build_release.py, ruleset_contract_ledger.py) may affect
        # multiple suites; run dnd2024 as well to stay conservative.
        flags["backend_dnd"] = True
        return flags

    # 18. Tests (ownership dynamically read from tests/ownership.toml).
    if path.startswith("tests/"):
        if path == "tests/README.md":
            return flags
        if path in ("tests/conftest.py", "tests/ownership.toml"):
            flags["backend_static"] = True
            flags["backend_core"] = True
            flags["backend_dnd"] = True
            return flags
        if path in LAUNCHER_TEST_FILES or path.startswith("tests/fixtures/launcher_lifecycle/"):
            flags["backend_core"] = True
            flags["launcher"] = True
            return flags
        if path in ("tests/test_generation_locale_contract.py", "tests/test_audit_v3_design_system.py"):
            flags["backend_static"] = True
            flags["backend_core"] = True
            return flags
        if manifest is None:
            # Fail closed if ownership manifest could not be loaded.
            return all_flags(True)
        owner = classify_test_path(path[len("tests/") :], manifest)
        if owner != DEFAULT_OWNER:
            # Core architecture tests (test_test_boundaries.py) still inspect ruleset tests.
            flags["backend_core"] = True
            flags["backend_dnd"] = True
            return flags
        flags["backend_core"] = True
        return flags

    # 19. Docker files.
    if path in DOCKER_INFRA_FILES:
        flags["backend_core"] = True
        flags["embedding"] = True
        return flags

    # 20. Fail-closed fallback: any unknown file enables everything.
    return all_flags(True)


def classify_paths(paths: list[str], *, repo_root: Path | None = None) -> dict[str, bool]:
    """Combine flags across all changed files. Empty input fails closed to all-true."""
    normalized = [_normalize_path(p) for p in paths if _normalize_path(p)]
    if not normalized:
        return all_flags(True)
    manifest = _load_manifest_or_none(repo_root or REPO_ROOT)
    result = all_flags(False)
    for path in normalized:
        file_flags = classify_file(path, manifest=manifest)
        for key in ALL_FLAGS:
            if file_flags[key]:
                result[key] = True
    return result


def _parse_nul_paths(stdout: bytes) -> list[str]:
    return [
        entry.decode("utf-8", errors="surrogateescape").strip()
        for entry in stdout.split(b"\0")
        if entry.strip()
    ]


def _git_diff_files(repo_root: Path, base_sha: str, head_sha: str) -> list[str] | None:
    """Resolve changed file paths for a PR checkout. Returns None on any ambiguity."""

    def _run_git(*args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(
            ["git", "-c", "core.quotePath=false", *args],
            cwd=str(repo_root),
            capture_output=True,
            check=False,
        )

    # Strategy 1: On GitHub pull_request events, actions/checkout checks out the
    # synthetic merge commit refs/pull/<n>/merge with parents HEAD^1 (base) and
    # HEAD^2 (PR head). Only trust this merge commit when HEAD^2 matches head_sha
    # (or when head_sha is omitted in synthetic tests).
    head2 = _run_git("rev-parse", "--verify", "HEAD^2")
    if head2.returncode == 0:
        head2_sha = head2.stdout.decode("utf-8", errors="replace").strip()
        if not head_sha or head2_sha == head_sha:
            diff = _run_git("diff", "--name-only", "-z", "HEAD^1", "HEAD")
            if diff.returncode == 0:
                lines = _parse_nul_paths(diff.stdout)
                if lines:
                    return lines

    # Strategy 2: Explicit base...head three-dot diff when commits are available locally.
    if base_sha and head_sha:
        diff = _run_git("diff", "--name-only", "-z", f"{base_sha}...{head_sha}")
        if diff.returncode == 0:
            lines = _parse_nul_paths(diff.stdout)
            if lines:
                return lines

    return None


def write_github_output(flags: dict[str, bool], output_path: Path) -> None:
    lines = [f"{key}={'true' if flags[key] else 'false'}\n" for key in ALL_FLAGS]
    with output_path.open("a", encoding="utf-8") as handle:
        handle.writelines(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--all-true", action="store_true", help="Emit true for every flag.")
    mode.add_argument(
        "--from-git",
        nargs=2,
        metavar=("BASE_SHA", "HEAD_SHA"),
        help="Read changed files from git diff (fail-closed to all-true on error).",
    )
    mode.add_argument("--files", nargs="*", help="Explicit list of changed file paths.")
    mode.add_argument("--stdin", action="store_true", help="Read changed file paths from stdin.")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument("--github-output", type=Path, default=None)
    args = parser.parse_args(argv)

    reason = ""
    if args.all_true:
        flags = all_flags(True)
        reason = "forced all-true"
    elif args.from_git is not None:
        base_sha, head_sha = args.from_git
        changed = _git_diff_files(args.repo_root, base_sha, head_sha)
        if changed is None:
            flags = all_flags(True)
            reason = "git diff unavailable (fail-closed -> all true)"
        else:
            flags = classify_paths(changed, repo_root=args.repo_root)
            reason = f"{len(changed)} changed file(s)"
    elif args.stdin:
        changed = [line.strip() for line in sys.stdin.read().splitlines() if line.strip()]
        flags = classify_paths(changed, repo_root=args.repo_root)
        reason = f"{len(changed)} changed file(s) from stdin"
    else:
        changed = list(args.files or [])
        flags = classify_paths(changed, repo_root=args.repo_root)
        reason = f"{len(changed)} changed file(s) from args"

    output_path = args.github_output
    if output_path is None and os.environ.get("GITHUB_OUTPUT"):
        output_path = Path(os.environ["GITHUB_OUTPUT"])
    if output_path is not None:
        write_github_output(flags, output_path)

    print(f"[ci_path_filter] {reason}")
    for key in ALL_FLAGS:
        print(f"  {key}={'true' if flags[key] else 'false'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
