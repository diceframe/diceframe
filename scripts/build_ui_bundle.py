#!/usr/bin/env python3
"""Package built static-v3/ into a verifiable hot-updatable UI bundle ZIP (ADR-0018).

Usage:
    python scripts/build_ui_bundle.py --version 3.0.1 [--output dist/diceframe-ui-3.0.1.zip]
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT = Path(__file__).resolve().parent.parent
STATIC_V3 = ROOT / "static-v3"
API_CONTRACT_VERSION = 1


def build_bundle(version: str, output_path: Path) -> Path:
    if not (STATIC_V3 / "index.html").is_file():
        raise SystemExit("static-v3/index.html not found. Run `npm run build` in frontend-v3/ first.")

    bundle_id = f"ui-{version}"
    manifest = {
        "id": bundle_id,
        "version": version,
        "api_contract_version": API_CONTRACT_VERSION,
        "source": "official",
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")

    files: dict[str, bytes] = {"ui-manifest.json": manifest_bytes}
    for item in sorted(STATIC_V3.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(STATIC_V3).as_posix()
        if rel in {"ui-manifest.json", "sha256sums.json"}:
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
    parser.add_argument("--version", required=True, help="Semantic UI bundle version, e.g. 3.0.1")
    parser.add_argument("--output", default="", help="Output ZIP path")
    args = parser.parse_args()
    out = Path(args.output) if args.output else ROOT / "dist" / f"diceframe-ui-{args.version}.zip"
    created = build_bundle(args.version.strip(), out)
    print(f"UI bundle created: {created} ({created.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
