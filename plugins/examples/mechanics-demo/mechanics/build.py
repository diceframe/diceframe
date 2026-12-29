#!/usr/bin/env python3
"""Rebuild ``mechanics-demo.wasm`` from ``src/demo.wat`` and verify its digest.

Usage (from anywhere)::

    python plugins/examples/mechanics-demo/mechanics/build.py
    python plugins/examples/mechanics-demo/mechanics/build.py --write

Without ``--write`` the script only checks that compiling the WAT source
reproduces the committed ``demo.wasm`` byte-for-byte and that its sha256
matches ``plugin.json``.  With ``--write`` it rewrites both.  Requires the
optional ``wasmtime`` package (the same dependency the host uses to run
mechanics contributions); it does not import any project code.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

PACK = Path(__file__).resolve().parent.parent
WAT = PACK / "mechanics" / "src" / "demo.wat"
WASM = PACK / "mechanics" / "demo.wasm"
MANIFEST = PACK / "plugin.json"


def compile_wat(source: str) -> bytes:
    try:
        import wasmtime
    except Exception as exc:  # pragma: no cover - depends on optional dependency
        raise SystemExit(
            "wasmtime is required to rebuild the demo guest: pip install wasmtime==51.0.0"
        ) from exc
    return bytes(wasmtime.wat2wasm(source))


def manifest_digest(manifest: dict) -> str:
    for item in manifest.get("declared_contributions", []):
        if isinstance(item, dict) and item.get("kind") == "mechanics":
            return str(item.get("sha256") or "")
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="rewrite demo.wasm and plugin.json")
    args = parser.parse_args(argv)

    compiled = compile_wat(WAT.read_text(encoding="utf-8"))
    digest = "sha256:" + hashlib.sha256(compiled).hexdigest()
    if args.write:
        WASM.write_bytes(compiled)
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        for item in manifest.get("declared_contributions", []):
            if isinstance(item, dict) and item.get("kind") == "mechanics":
                item["sha256"] = digest
        MANIFEST.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
        )
        print(f"wrote {WASM.name} ({len(compiled)} bytes, {digest})")
        return 0

    committed = WASM.read_bytes() if WASM.exists() else b""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    declared = manifest_digest(manifest)
    problems: list[str] = []
    if committed != compiled:
        problems.append(
            f"{WASM.name} differs from the rebuilt WAT bytes "
            f"({len(committed)} != {len(compiled)} bytes)"
        )
    if declared != digest:
        problems.append(f"plugin.json sha256 {declared or '<missing>'} != {digest}")
    if problems:
        for line in problems:
            print(line, file=sys.stderr)
        return 1
    print(f"ok {len(compiled)} bytes {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
