#!/usr/bin/env python3
"""Package built static-v3/ into a verifiable hot-updatable UI bundle ZIP (ADR-0018).

The UI version has one source of truth: ``frontend-v3/package.json``.  Release
builds also stamp the same version into the built-in ``static-v3/ui-manifest.json``.

Usage:
    python scripts/build_ui_bundle.py [--output dist/DiceFrame-ui-v3.2.0.zip]
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any
import zipfile

ROOT = Path(__file__).resolve().parent.parent
STATIC_V3 = ROOT / "static-v3"
FRONTEND_PACKAGE_JSON = ROOT / "frontend-v3" / "package.json"
API_CONTRACT_VERSION = 2
_MANIFEST_FILE = "ui-manifest.json"
_MIN_APP_VERSION_RE = re.compile(r"^\d+(?:\.\d+){1,3}(?:-[0-9A-Za-z.]+)?$")


def package_ui_version() -> str:
    """Read the single UI semantic version from ``frontend-v3/package.json``."""
    try:
        package = json.loads(FRONTEND_PACKAGE_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Cannot read UI version from {FRONTEND_PACKAGE_JSON}: {exc}") from exc
    version = str(package.get("version") or "").strip().lstrip("vV")
    if not version:
        raise SystemExit(f"frontend-v3/package.json is missing a version: {FRONTEND_PACKAGE_JSON}")
    return version


def resolve_ui_version(requested: str = "") -> str:
    """Require an explicit release tag/version (when given) to match package.json."""
    package_version = package_ui_version()
    normalized = str(requested or "").strip().lstrip("vV")
    if normalized and normalized != package_version:
        raise SystemExit(
            f"UI version {normalized!r} does not match frontend-v3/package.json ({package_version!r})"
        )
    return package_version


def package_min_app_version() -> str:
    """Read the optional minimum host app version from ``frontend-v3/package.json``."""
    try:
        package = json.loads(FRONTEND_PACKAGE_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Cannot read UI version from {FRONTEND_PACKAGE_JSON}: {exc}") from exc
    raw = str(package.get("ui_min_app_version") or "").strip().lstrip("vV")
    if raw and _MIN_APP_VERSION_RE.fullmatch(raw) is None:
        raise SystemExit(f"frontend-v3/package.json ui_min_app_version is invalid: {raw!r}")
    return raw


def resolve_min_app_version(requested: str = "") -> str:
    normalized = str(requested or "").strip().lstrip("vV")
    if normalized:
        if _MIN_APP_VERSION_RE.fullmatch(normalized) is None:
            raise SystemExit(f"min_app_version is invalid: {normalized!r}")
        return normalized
    return package_min_app_version()


def builtin_manifest(version: str | None = None) -> dict[str, Any]:
    resolved = resolve_ui_version(version or "")
    return {
        "id": "builtin",
        "version": resolved,
        "api_contract_version": API_CONTRACT_VERSION,
        "source": "builtin",
    }


def write_builtin_manifest(static_v3_dir: Path, version: str | None = None) -> Path:
    """Stamp the built-in static-v3 directory so runtime can compare real versions."""
    target = Path(static_v3_dir)
    if not (target / "index.html").is_file():
        raise SystemExit(f"Built-in UI index.html not found: {target}")
    manifest = builtin_manifest(version)
    manifest_path = target / _MANIFEST_FILE
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest_path


def bundle_manifest(version: str, min_app_version: str = "") -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "id": f"ui-{version}",
        "version": version,
        "api_contract_version": API_CONTRACT_VERSION,
        "source": "official",
    }
    if min_app_version:
        manifest["min_app_version"] = min_app_version
    return manifest


def build_bundle(version: str, output_path: Path, *, min_app_version: str = "") -> Path:
    if not (STATIC_V3 / "index.html").is_file():
        raise SystemExit("static-v3/index.html not found. Run `npm run build` in frontend-v3/ first.")

    manifest = bundle_manifest(version, min_app_version or resolve_min_app_version())
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")

    files: dict[str, bytes] = {_MANIFEST_FILE: manifest_bytes}
    for item in sorted(STATIC_V3.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(STATIC_V3).as_posix()
        if rel in {_MANIFEST_FILE, "sha256sums.json"}:
            continue
        files[rel] = item.read_bytes()

    checksums = {rel: hashlib.sha256(data).hexdigest() for rel, data in sorted(files.items())}
    files["sha256sums.json"] = json.dumps(checksums, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, data in sorted(files.items()):
            zf.writestr(rel, data)
    return output_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a hot-updatable DiceFrame UI bundle ZIP")
    parser.add_argument("--version", default="", help="Semantic UI bundle version; must match frontend-v3/package.json when given")
    parser.add_argument("--output", default="", help="Output ZIP path")
    parser.add_argument("--min-app-version", default="", help="Minimum host app version (defaults to frontend-v3/package.json ui_min_app_version)")
    parser.add_argument("--manifest-output", default="", help="Also write the bundle ui-manifest.json to this path")
    args = parser.parse_args()
    version = resolve_ui_version(args.version)
    min_app_version = resolve_min_app_version(args.min_app_version)
    out = Path(args.output) if args.output else ROOT / "dist" / f"DiceFrame-ui-v{version}.zip"
    created = build_bundle(version, out, min_app_version=min_app_version)
    if args.manifest_output:
        manifest_out = Path(args.manifest_output)
        manifest_out.parent.mkdir(parents=True, exist_ok=True)
        manifest_out.write_text(
            json.dumps(bundle_manifest(version, min_app_version), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"UI manifest created: {manifest_out}")
    print(f"UI bundle created: {created} ({created.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
