"""Build the managed-Docker application update artifact for Linux AMD64."""

from __future__ import annotations

import argparse
import ast
import json
import os
import platform
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

try:
    from . import build_release, build_ui_bundle
except ImportError:
    import build_release
    import build_ui_bundle

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.docker_launcher.contracts import (  # noqa: E402
    VERSIONED_DATA_MODE,
    LAUNCHER_SCHEMA,
    PLATFORM,
    PYTHON_ABI,
    RUNTIME_API,
    file_sha256,
)

DIST_DIR = ROOT / "dist"
BUILD_ROOT = DIST_DIR / "_docker_update_build"
LOCK_FILE = ROOT / "requirements-docker-amd64.lock"


def _assert_lock_covers_requirements() -> None:
    """Fail closed when requirements.txt grew a dependency the lock never pinned.

    v3.3.0-beta.1 shipped without ``python-i18n`` because #740 added it to
    requirements.txt but nobody regenerated the lock; the candidate then died
    on import inside every Docker update. The lock is the only dependency
    source for the update artifact, so an uncovered name must stop the build.
    """

    import re

    separator = re.compile(r"[-_.]+")
    requirement = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9_.-]*)")
    wanted: set[str] = set()
    for filename in ("requirements.txt", "requirements-embedding.txt"):
        for line in (ROOT / filename).read_text(encoding="utf-8").splitlines():
            stripped = line.split("#", 1)[0].strip()
            if not stripped or stripped.startswith("-"):
                continue
            match = requirement.match(stripped)
            if match:
                wanted.add(separator.sub("-", match.group(1)).lower())
    locked: set[str] = set()
    for line in LOCK_FILE.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)==", line.strip())
        if match:
            locked.add(separator.sub("-", match.group(1)).lower())
    missing = sorted(wanted - locked)
    if missing:
        raise SystemExit(
            "requirements-docker-amd64.lock is missing pinned entries for: "
            + ", ".join(missing)
            + ". Regenerate the lock before building the Docker update."
        )


def install_runtime(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable, "-m", "pip", "install",
        "--require-hashes", "--no-deps", "--only-binary=:all:",
        "--platform", "manylinux_2_17_x86_64",
        "--platform", "manylinux2014_x86_64",
        "--platform", "manylinux_2_28_x86_64",
        "--python-version", "3.11", "--implementation", "cp", "--abi", "cp311",
        "--target", str(target), "-r", str(LOCK_FILE),
    ]
    subprocess.run(command, cwd=ROOT, check=True)
    for directory in sorted(
        (path for path in target.rglob("*") if path.is_dir() and path.name in {"test", "tests", "__pycache__"}),
        key=lambda path: len(path.parts),
        reverse=True,
    ):
        shutil.rmtree(directory, ignore_errors=True)
    for compiled in target.rglob("*.py[co]"):
        compiled.unlink(missing_ok=True)


def current_data_schemas() -> dict[str, int]:
    # Docker's build stage has only stdlib Python. Read the owners' literal
    # declarations without importing the application or executing migrations.
    def declaration(filename: str, name: str) -> ast.expr:
        tree = ast.parse((ROOT / "src" / "migrations" / filename).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign):
                if any(isinstance(target, ast.Name) and target.id == name for target in node.targets):
                    return node.value
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                if node.target.id == name and node.value is not None:
                    return node.value
        raise ValueError(f"cannot read Docker data schema declaration: {filename}:{name}")

    def integer(node: ast.expr) -> int:
        if isinstance(node, ast.Constant) and type(node.value) is int and node.value > 0:
            return node.value
        raise ValueError("Docker data schema must be a positive literal integer")

    instance = integer(declaration("instance.py", "CURRENT_INSTANCE_SCHEMA_VERSION"))
    steps = declaration("lorebook.py", "MIGRATIONS")
    if not isinstance(steps, ast.Tuple) or not steps.elts:
        raise ValueError("cannot read Lorebook data schema migration sequence")
    versions = []
    for step in steps.elts:
        if not isinstance(step, ast.Tuple) or len(step.elts) != 2:
            raise ValueError("cannot read Lorebook data schema migration step")
        versions.append(integer(step.elts[0]))
    if versions != sorted(set(versions)):
        raise ValueError("Lorebook data schema migration sequence is not ordered")
    return {"instance": instance, "lorebook": versions[-1]}


def require_versioned_data() -> dict[str, int]:
    schemas = current_data_schemas()
    if set(schemas) != {"instance", "lorebook"} or any(type(value) is not int or value < 1 for value in schemas.values()):
        raise ValueError("Docker data schema declaration is invalid")
    if not (ROOT / "src" / "docker_launcher" / "data_versions.py").is_file():
        raise ValueError("Docker versioned data bootstrap is missing")
    return schemas


def write_manifest(package_dir: Path, version: str, commit: str) -> None:
    schemas = require_versioned_data()
    payload = {
        "schema": 1,
        "version": version,
        "platform": PLATFORM,
        "python_abi": PYTHON_ABI,
        "launcher_schema_min": LAUNCHER_SCHEMA,
        "runtime_api": RUNTIME_API,
        "data_schemas": schemas,
        "data_mode": VERSIONED_DATA_MODE,
        "data_rollback_safe": True,
        "entrypoint": "app/web_server.py",
        "site_packages": "runtime/site-packages",
        "health_path": "/api/system/update/health",
        "probation_seconds": 90,
        "commit": commit,
    }
    (package_dir / "manifest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )


def build_package(
    version: str,
    output_dir: Path,
    commit: str = "",
    *,
    build_frontend_assets: bool = True,
) -> Path:
    require_versioned_data()
    version = version.strip().lstrip("vV")
    package_name = f"DiceFrame-v{version}-docker-update-linux-amd64"
    package_dir = BUILD_ROOT / package_name
    if BUILD_ROOT.exists():
        shutil.rmtree(BUILD_ROOT)
    package_dir.mkdir(parents=True)

    app_dir = package_dir / "app"
    build_release.prepare_runtime_app_tree(app_dir)
    if build_frontend_assets:
        build_release.build_frontend(app_dir)
    else:
        prebuilt = ROOT / "static-v2"
        if not (prebuilt / "index.html").is_file():
            raise RuntimeError("--skip-frontend requires a prebuilt static-v2/index.html")
        shutil.copytree(prebuilt, app_dir / "static-v2", dirs_exist_ok=True)
        prebuilt_v3 = ROOT / "static-v3"
        if not (prebuilt_v3 / "index.html").is_file():
            raise RuntimeError("--skip-frontend requires a prebuilt static-v3/index.html")
        shutil.copytree(prebuilt_v3, app_dir / "static-v3", dirs_exist_ok=True)
        build_ui_bundle.write_builtin_manifest(app_dir / "static-v3")
    shutil.rmtree(app_dir / "frontend-v2", ignore_errors=True)
    shutil.rmtree(app_dir / "frontend-v3", ignore_errors=True)
    _assert_lock_covers_requirements()
    site_packages = package_dir / "runtime" / "site-packages"
    install_runtime(site_packages)
    if sys.platform == "linux" and platform.machine() == "x86_64" and sys.version_info[:2] == (3, 11):
        subprocess.run(
            [
                sys.executable, "-I", "-B", "-S", str(ROOT / "scripts/smoke_test_local_embedding.py"),
                str(app_dir), str(site_packages),
            ],
            cwd=ROOT,
            check=True,
        )
    write_manifest(package_dir, version, commit)

    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{package_name}.zip"
    output.unlink(missing_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(package_dir.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(package_dir.parent).as_posix())

    from scripts.validate_docker_update import validate_archive

    validate_archive(output, expected_version=version)
    output.with_suffix(output.suffix + ".sha256").write_text(
        f"{file_sha256(output)}  {output.name}\n", encoding="utf-8",
    )
    return output


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version", default=os.getenv("DICEFRAME_BUILD_VERSION") or build_release.app_version(),
    )
    parser.add_argument("--output-dir", type=Path, default=DIST_DIR)
    parser.add_argument("--commit", default="")
    parser.add_argument("--skip-frontend", action="store_true")
    parser.add_argument("--allow-dirty", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    # --allow-dirty must short-circuit: git_dirty() shells out to git, which is
    # absent from the python:3.11-slim build stage (and .dockerignore strips .git),
    # so evaluating it first makes every in-image build die on FileNotFoundError.
    if not args.allow_dirty and build_release.git_dirty():
        print("Working tree is dirty; commit first or use --allow-dirty.", file=sys.stderr)
        return 2
    output = build_package(
        args.version, args.output_dir.resolve(), args.commit,
        build_frontend_assets=not args.skip_frontend,
    )
    print(f"Docker update package created: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
