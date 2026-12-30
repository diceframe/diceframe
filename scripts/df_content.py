#!/usr/bin/env python3
"""CLI entry point for the local author content-pack toolchain (df_content, T1).

Usage:
    python scripts/df_content.py describe-schema
    python scripts/df_content.py scaffold --work-dir <dir> [--overwrite]
    python scripts/df_content.py plan-check <plan.json> [--plugin-dir <dir> ...]
    python scripts/df_content.py build <plan.json> --work-dir <dir> [--plugin-dir <dir> ...]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.df_content.plan_schema import MAX_PLAN_BYTES  # noqa: E402


def _print_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _load_plan_file(path: Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    try:
        if path.is_symlink():
            return None, {"ok": False, "errors": [{"code": "plan_file_invalid", "path": str(path), "message": "plan file must not be a symlink"}]}
        size = path.stat().st_size
        if size <= 0 or size > MAX_PLAN_BYTES:
            return None, {"ok": False, "errors": [{"code": "plan_file_invalid", "path": str(path), "message": f"plan file size {size} outside 1..{MAX_PLAN_BYTES} bytes"}]}
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return None, {"ok": False, "errors": [{"code": "plan_file_invalid", "path": str(path), "message": f"cannot read Plan JSON: {exc}"}]}
    if not isinstance(data, dict):
        return None, {"ok": False, "errors": [{"code": "plan_root_not_object", "path": "$", "message": "Plan root must be a JSON object"}]}
    return data, None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Local content-pack Plan -> scaffold / doctor-lite / build toolchain.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("describe-schema", help="Print the T1 Plan JSON Schema as JSON.")

    scaffold = sub.add_parser("scaffold", help="Create a starter workspace whose Plan passes plan-check.")
    scaffold.add_argument("--work-dir", type=Path, required=True, help="Existing or new workspace directory (must not be a symlink).")
    scaffold.add_argument("--overwrite", action="store_true", help="Explicitly overwrite an existing content.plan.json.")

    for name, help_text in (("plan-check", "Validate a Plan with product validators."), ("build", "Validate and build a pure-data package directory.")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("plan", type=Path, help="Path to content.plan.json.")
        p.add_argument("--work-dir", type=Path, help="Build workspace directory (required for build).")
        p.add_argument(
            "--plugin-dir", type=Path, action="append", default=[],
            help="Local source pack directory supplying cross-package Patch targets (repeatable; never touches live game data).",
        )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.command == "describe-schema":
        from tools.df_content.plan_schema import PLAN_JSON_SCHEMA

        _print_json(dict(PLAN_JSON_SCHEMA))
        return 0

    if args.command == "scaffold":
        from tools.df_content.generate import scaffold_workspace

        try:
            report = scaffold_workspace(args.work_dir, overwrite=args.overwrite)
        except FileExistsError as exc:
            _print_json({"ok": False, "error_code": "workspace_exists", "error": str(exc)})
            return 2
        except ValueError as exc:
            _print_json({"ok": False, "error_code": "workspace_invalid", "error": str(exc)})
            return 2
        _print_json(report)
        return 0 if report.get("ok") else 1

    if args.command == "build" and args.work_dir is None:
        _print_json({"ok": False, "errors": [{"code": "work_dir_required", "path": "--work-dir", "message": "build requires --work-dir"}]})
        return 2

    plan, error = _load_plan_file(args.plan)
    if plan is None or error is not None:
        _print_json(error or {"ok": False, "errors": [{"code": "plan_file_invalid", "path": str(args.plan)}]})
        return 2

    plugin_dirs = tuple(Path(p) for p in args.plugin_dir)
    if args.command == "plan-check":
        from tools.df_content.plan_check import check_plan

        report = check_plan(plan, extra_plugin_dirs=plugin_dirs)
    else:
        from tools.df_content.generate import build_package

        report = build_package(plan, args.work_dir, extra_plugin_dirs=plugin_dirs)
    _print_json(report)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
