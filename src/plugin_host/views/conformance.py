"""Conformance runner for declarative views fixtures (L4).

Reads ``cases.json`` from ``tests/fixtures/content_contract/views`` and runs
every case through the same ``validate_manifest_contributions`` entry used by
the install gate and the author CLI.  A case may list extra package files
(relative path -> JSON payload) so locale and custom-kind rules are exercised
against a real temporary package directory.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from ..contributions import validate_manifest_contributions


def _write_case_files(root: Path, files: Any) -> None:
    if not isinstance(files, dict):
        return
    for raw_path, payload in files.items():
        relative = Path(str(raw_path))
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"fixture file path escapes the package: {raw_path}")
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, str):
            target.write_text(payload, encoding="utf-8")
        else:
            target.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8",
            )


def run_views_case(manifest: Any, files: Any = None) -> tuple[str, ...]:
    """Validate one fixture manifest (with optional package files)."""

    with tempfile.TemporaryDirectory(prefix="diceframe-views-conformance-") as scratch:
        root = Path(scratch)
        _write_case_files(root, files)
        validation = validate_manifest_contributions(
            manifest if isinstance(manifest, dict) else {}, directory=root,
        )
        return validation.blockers


def run_views_conformance(fixtures_dir: Path) -> dict[str, Any]:
    """Run every case in ``<fixtures_dir>/cases.json`` and return a report."""

    path = Path(fixtures_dir) / "cases.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    cases = data.get("cases") if isinstance(data, dict) else None
    if not isinstance(cases, list):
        raise ValueError("views conformance fixtures must contain a cases array")
    failures: list[dict[str, Any]] = []
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            failures.append({"name": f"case-{index}", "reason": "case must be an object"})
            continue
        name = str(case.get("name") or f"case-{index}")
        raw_expect = case.get("expect")
        expect: dict[str, Any] = raw_expect if isinstance(raw_expect, dict) else {}
        blockers = run_views_case(case.get("manifest"), case.get("files"))
        expect_ok = bool(expect.get("ok"))
        expected_code = str(expect.get("code") or "")
        if expect_ok:
            if blockers:
                failures.append({"name": name, "expected": "ok", "blockers": list(blockers)})
            continue
        if not blockers:
            failures.append({"name": name, "expected": expected_code or "blockers", "blockers": []})
            continue
        if expected_code and not any(
            blocker == expected_code or blocker.startswith(f"{expected_code}:")
            for blocker in blockers
        ):
            failures.append({
                "name": name,
                "expected": expected_code,
                "blockers": list(blockers),
            })
    total = len(cases)
    return {
        "passed": total - len(failures),
        "total": total,
        "failures": failures,
    }


__all__ = ["run_views_case", "run_views_conformance"]
