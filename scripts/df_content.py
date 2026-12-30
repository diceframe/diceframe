#!/usr/bin/env python3
"""CLI entry point for the local author content-pack toolchain (df_content, T1–T4).

Usage:
    python scripts/df_content.py describe-schema
    python scripts/df_content.py scaffold [<plan.json>] --work-dir <dir> [--overwrite]
    python scripts/df_content.py extract <foundry.json|jsonl|yaml> --out <draft-plan.json> [--report <extract_report.json>]
    python scripts/df_content.py plan-check <plan.json> [--plugin-dir <dir> ...] [--source-dir <crate>] [--skip-guest-compile]
    python scripts/df_content.py build <plan.json> --work-dir <dir> [--source-dir <crate>] [--plugin-dir <dir> ...]
    python scripts/df_content.py doctor <plan.json> --work-dir <dir> [--license-file LICENSE] [--fix] [--plugin-dir <dir> ...]
    python scripts/df_content.py smoke <plan.json> --work-dir <dir> [--source-dir <crate>] [--plugin-dir <dir> ...]
    python scripts/df_content.py package <plan.json> --work-dir <dir> [--output out.dfplugin] [--overwrite]
"""
from __future__ import annotations

import argparse
import json
from io import TextIOWrapper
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


def _read_license_file(path: Path) -> tuple[bytes | None, str]:
    if path.is_symlink():
        return None, f"license file must not be a symlink: {path}"
    if not path.is_file():
        return None, f"license file not found: {path}"
    try:
        data = path.read_bytes()
    except OSError as exc:
        return None, f"cannot read license file: {exc}"
    if not data or len(data) > 256 * 1024:
        return None, "license file must be 1..262144 bytes"
    return data, ""


def _fail_doctor_file(work_dir: Path, code: str, message: str) -> int:
    from tools.df_content.package import write_json_atomic

    report = {"schema_version": 1, "ok": False, "errors": [{"code": code, "path": "$", "message": message}], "warnings": []}
    if not work_dir.is_symlink():
        work_dir.mkdir(parents=True, exist_ok=True)
        write_json_atomic(work_dir / "doctor.json", report)
    _print_json(report)
    return 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Local content-pack Plan -> scaffold / check / doctor / build / package toolchain.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("describe-schema", help="Print the Plan JSON Schema as JSON.")

    scaffold = sub.add_parser("scaffold", help="Create a starter workspace (optionally from an explicit Plan JSON).")
    scaffold.add_argument("plan", type=Path, nargs="?", default=None, help="Optional Plan JSON used as the scaffold Plan (enables mechanics-src scaffold).")
    scaffold.add_argument("--work-dir", type=Path, required=True, help="Existing or new workspace directory (must not be a symlink).")
    scaffold.add_argument("--overwrite", action="store_true", help="Explicitly overwrite an existing content.plan.json.")

    for name, help_text in (
        ("plan-check", "Validate a Plan with product validators."),
        ("build", "Validate and build a pure-data package directory."),
        ("doctor", "Run the unique local gate and write hash-bound doctor.json (plus index-compatibility report)."),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("plan", type=Path, help="Path to content.plan.json.")
        p.add_argument("--work-dir", type=Path, required=name in {"build", "doctor"}, help="Build workspace directory.")
        p.add_argument(
            "--plugin-dir", type=Path, action="append", default=[],
            help="Local source pack directory supplying cross-package Patch targets (repeatable; never touches live game data).",
        )
        if name == "doctor":
            p.add_argument("--license-file", type=Path, default=None, help="Author-supplied LICENSE file copied verbatim (default: LICENSE next to Plan if present).")
            p.add_argument("--fix", action="store_true", help="Apply only explicit allowlisted normalizations to Plan and re-run doctor.")
        if name in {"build", "plan-check", "doctor"}:
            p.add_argument("--source-dir", type=Path, default=None, help="Explicit Rust guest source dir containing lib.rs/src/lib.rs (default: <work-dir>/mechanics-src, or for plan-check ./mechanics-src next to Plan).")
        if name == "plan-check":
            p.add_argument("--skip-guest-compile", action="store_true", help="Run static shape + EffectMatrix prechecks without invoking cargo (skips wasm entry digest verification).")

    sm = sub.add_parser("smoke", help="Run isolated build and sandbox/game smoke (mechanics) or doctor smoke and write smoke_report.json.")
    sm.add_argument("plan", type=Path, help="Path to content.plan.json.")
    sm.add_argument("--work-dir", type=Path, required=True, help="Workspace directory.")
    sm.add_argument("--source-dir", type=Path, default=None, help="Explicit Rust guest source dir for mechanics build (default: <work-dir>/mechanics-src).")
    sm.add_argument("--plugin-dir", type=Path, action="append", default=[], help="Local source pack directory for cross-package Patch targets (repeatable).")

    ex = sub.add_parser("extract", help="Convert a local flat Foundry JSON/JSONL/YAML source into a reviewed=false draft Plan and extract_report.json.")
    ex.add_argument("input", type=Path, help="Local flat compendium source file (JSON array, JSONL/NDJSON or YAML; never LevelDB).")
    ex.add_argument("--out", type=Path, required=True, help="Output draft Plan JSON path (starts with provenance.reviewed=false).")
    ex.add_argument("--report", type=Path, default=None, help="Output report path (default: <stem>.extract_report.json next to --out so multiple drafts in one folder never collide).")
    ex.add_argument("--pack-type", default="", help="Declared Foundry document type when records omit documentName (e.g. Item, Actor).")
    ex.add_argument("--plugin-id", default="", help="Draft plugin id slug (default derived from pack/file name).")
    ex.add_argument("--license", default="", help="Explicit SPDX license id supplied by author (never defaulted by extract).")
    ex.add_argument("--overwrite", action="store_true", help="Allow replacing an existing --out or --report file (never overwrites source input).")

    pkg = sub.add_parser("package", help="Package a doctor-verified build directory into .dfplugin (refuses stale builds).")
    pkg.add_argument("plan", type=Path, help="Path to content.plan.json (same Plan that passed doctor).")
    pkg.add_argument("--work-dir", type=Path, required=True, help="Workspace directory containing doctor.json and build/.")
    pkg.add_argument("-o", "--output", type=Path, default=None, help="Output .dfplugin path (default: <work-dir>/dist/<id>-<version>.dfplugin).")
    pkg.add_argument("--overwrite", action="store_true", help="Allow replacing an existing .dfplugin file.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.command == "describe-schema":
        from tools.df_content.plan_schema import PLAN_JSON_SCHEMA

        _print_json(dict(PLAN_JSON_SCHEMA))
        return 0

    if args.command == "scaffold":
        from tools.df_content.generate import scaffold_workspace

        scaffold_plan = None
        if args.plan is not None:
            scaffold_plan, p_err = _load_plan_file(args.plan)
            if scaffold_plan is None:
                _print_json(p_err or {"ok": False, "error_code": "plan_file_invalid"})
                return 2
        try:
            report = scaffold_workspace(args.work_dir, overwrite=args.overwrite, plan=scaffold_plan)
        except FileExistsError as exc:
            _print_json({"ok": False, "error_code": "workspace_exists", "error": str(exc)})
            return 2
        except ValueError as exc:
            _print_json({"ok": False, "error_code": "workspace_invalid", "error": str(exc)})
            return 2
        _print_json(report)
        return 0 if report.get("ok") else 1

    if args.command == "extract":
        from tools.df_content.foundry_extract import extract_foundry_draft
        from tools.df_content.package import write_json_atomic

        out_path: Path = args.out
        report_path: Path = args.report or (out_path.parent / f"{out_path.stem}.extract_report.json")
        src_resolved = args.input.resolve()
        bad_msg = ""
        if out_path.is_symlink() or report_path.is_symlink():
            bad_msg = "--out and --report must not be symlinks"
        elif out_path.resolve() == report_path.resolve():
            bad_msg = "--out and --report must be different files"
        elif out_path.resolve() == src_resolved or report_path.resolve() == src_resolved:
            bad_msg = "--out and --report must never overwrite the input source file"
        elif not args.overwrite and (out_path.exists() or report_path.exists()):
            bad_msg = "output Plan or report already exists (pass --overwrite to replace outputs, never source)"
        if bad_msg:
            _print_json({"ok": False, "error_code": "extract_output_invalid", "errors": [{"code": "extract_output_invalid", "message": bad_msg}]})
            return 2

        res = extract_foundry_draft(args.input, pack_type=args.pack_type, plugin_id=args.plugin_id, license_spdx=args.license)
        write_json_atomic(report_path, res["report"])
        if not res["ok"] or res["plan"] is None:
            _print_json({"ok": False, "report": str(report_path), "errors": res["report"].get("errors") or []})
            return 1
        write_json_atomic(out_path, res["plan"])
        _print_json({
            "ok": True, "out": str(out_path), "report": str(report_path), "reviewed": False,
            "counts": res["report"].get("counts") or {}, "errors": [],
        })
        return 0

    plan, error = _load_plan_file(args.plan)
    if plan is None or error is not None:
        err_payload = error or {"ok": False, "errors": [{"code": "plan_file_invalid", "path": str(args.plan)}]}
        if args.command == "doctor":
            first = (err_payload.get("errors") or [{}])[0]
            return _fail_doctor_file(args.work_dir, str(first.get("code") or "plan_file_invalid"), str(first.get("message") or "invalid Plan"))
        _print_json(err_payload)
        return 2

    plugin_dirs = tuple(Path(p) for p in (getattr(args, "plugin_dir", None) or []))
    if args.command == "plan-check":
        from tools.df_content.guest_template import has_mechanics
        from tools.df_content.plan_check import check_plan
        from tools.df_content.plan_schema import check_plan_shape

        if not has_mechanics(plan) or check_plan_shape(plan):
            report = check_plan(plan, extra_plugin_dirs=plugin_dirs)
        elif args.skip_guest_compile:
            from tools.df_content.guest_build import validate_declarative_effects

            plan_without_mech = {k: v for k, v in plan.items() if k != "mechanics"}
            base_report = check_plan(plan_without_mech, extra_plugin_dirs=plugin_dirs)
            static_errors = validate_declarative_effects(plan)
            combined_errors = list(base_report.get("errors") or []) + list(static_errors)
            report = {
                **base_report,
                "ok": not combined_errors,
                "stage": "static-only-guest-compile-skipped",
                "errors": combined_errors,
                "warnings": list(base_report.get("warnings") or []) + [
                    {"code": "mechanics_compile_skipped", "path": "mechanics", "message": "cargo compilation skipped by --skip-guest-compile; wasm entry sha256 not verified"},
                ],
            }
        else:
            from tools.df_content.guest_build import compile_mechanics

            src_dir = args.source_dir
            if src_dir is None and (args.plan.resolve().parent / "mechanics-src" / "src" / "lib.rs").is_file():
                src_dir = args.plan.resolve().parent / "mechanics-src"
            comp = compile_mechanics(plan, None, source_dir=src_dir)
            if not comp.get("ok"):
                report = {"ok": False, "errors": comp.get("errors") or [], "warnings": comp.get("warnings") or []}
            else:
                report = check_plan(plan, extra_plugin_dirs=plugin_dirs, extra_files={str(comp["entry"]): comp["wasm_bytes"]})
                report["warnings"] = list(report.get("warnings") or []) + list(comp.get("warnings") or [])
                report["mechanics_build"] = {k: v for k, v in comp.items() if k not in ("wasm_bytes", "warnings", "errors")}
    elif args.command == "build":
        from tools.df_content.generate import build_package

        report = build_package(plan, args.work_dir, extra_plugin_dirs=plugin_dirs, source_dir=args.source_dir)
    elif args.command == "smoke":
        from tools.df_content.doctor import run_doctor
        from tools.df_content.generate import build_package
        from tools.df_content.guest_build import run_mechanics_smoke
        from tools.df_content.guest_template import has_mechanics
        from tools.df_content.package import write_json_atomic

        b = build_package(plan, args.work_dir, extra_plugin_dirs=plugin_dirs, source_dir=args.source_dir)
        if not b.get("ok"):
            report = {"ok": False, "stage": "build", "errors": b.get("errors") or []}
        elif has_mechanics(plan):
            sm = run_mechanics_smoke(plan, Path(str(b["package_dir"])))
            report = {"ok": bool(sm.get("ok")), "package_dir": str(b["package_dir"]), "smoke": sm, "errors": sm.get("errors") or []}
        else:
            d = run_doctor(plan, args.work_dir, extra_plugin_dirs=plugin_dirs)
            report = {"ok": bool(d.get("ok")), "smoke": d.get("smoke"), "errors": d.get("errors") or []}
        write_json_atomic(args.work_dir / "smoke_report.json", report)
    elif args.command == "doctor":
        from tools.df_content.doctor import run_doctor

        license_bytes: bytes | None = None
        license_label = ""
        lic_path = args.license_file
        if lic_path is not None:
            license_bytes, err_msg = _read_license_file(lic_path)
            if license_bytes is None:
                return _fail_doctor_file(args.work_dir, "license_file_invalid", err_msg)
            license_label = str(lic_path)
        else:
            default_lic = args.plan.resolve().parent / "LICENSE"
            if default_lic.is_file() and not default_lic.is_symlink():
                license_bytes, err_msg = _read_license_file(default_lic)
                if license_bytes is not None:
                    license_label = str(default_lic)
        report = run_doctor(
            plan, args.work_dir, extra_plugin_dirs=plugin_dirs,
            license_bytes=license_bytes, license_file_label=license_label,
            fix=bool(args.fix), plan_path=args.plan if args.fix else None,
            source_dir=args.source_dir,
        )
        report["license_file_used"] = license_label
        _print_json(report)
        return 0 if report.get("ok") else 1
    else:
        from tools.df_content.package import run_package

        report = run_package(plan, args.work_dir, overwrite=bool(args.overwrite), output_path=args.output)
    _print_json(report)
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
