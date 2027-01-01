"""``df-import`` command line entry point.

Run from the repository root as ``python scripts/df_import.py <command>`` (or
``python -m tools.df_import <command>``).

Deterministic, model-free, network-free.  Write operations only touch the
directories the caller passes (``--out`` / run dir); nothing is written inside
the repository unless the caller points there explicitly.

Commands::

    df-import extract <src.pdf> --out <run_dir>
    df-import workspace <run_dir> [--workspace-root <dir>]
    df-import source-query <run_dir> --query <text> [--limit N]
    df-import assets-annotate <run_dir> --asset-id <id> --annotation <text>
    df-import plan-patch <plan.json> --patch <ops.json> [--base-digest <sha256:...>]
    df-import plan-check <plan.json> [--out <normalized.json>]
    df-import revise <run_dir> [--plan <plan.json>] [--out <revised.json>] [--version <x.y.z>]
    df-import build <plan.json> --out <plugin_dir>
    df-import doctor <run_dir> [--build-dir <dir>] [--out <report.json>]
    df-import smoke <run_dir> [--build-dir <dir>] [--out <smoke.json>]
    df-import catalog-lookup --kind monster --name <text> [--limit N]
    df-import package <module_dir> --out <dist_dir> [--overwrite]
    df-import report <run_dir> [--doctor <doctor_report.json>] [--package <zip>]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.package_plugin import make_zip  # noqa: E402
from src.content_modules.import_workspace import (  # noqa: E402
    WorkspaceError,
    build_workspace_index,
    workspace_db_path,
)
from src.content_modules.import_workspace_patch import (  # noqa: E402
    PatchValidationError,
    annotate_assets,
    apply_plan_patch,
    query_source,
)
from scripts.validate_content_module import validate_module, validate_package_archive  # noqa: E402

from src.content_modules.import_profiles import ImportProfileError  # noqa: E402

from tools.df_import.catalog_lookup import lookup as catalog_lookup  # noqa: E402
from tools.df_import.dispatch import resolve_import_adapter, validated_plan  # noqa: E402
from tools.df_import.doctor import package_digest  # noqa: E402
from tools.df_import.extract import extract  # noqa: E402
from tools.df_import.plan import (  # noqa: E402
    PlanError,
    blocker_issues,
    check_plan,
    load_plan,
    plan_digest,
)
from tools.df_import.report import (  # noqa: E402
    artifact_entry,
    build_import_record,
    build_report,
    scan_report_payload,
    write_json,
)
from tools.df_import.revision import collect_existing_ids, revise_plan  # noqa: E402


def _print(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _resolve_run(run_dir: str, build_dir: str | None) -> tuple[Path, Path, dict[str, Any]]:
    run_path = Path(run_dir)
    raw = load_plan(run_path / "plan.json")
    module = raw.get("module") if isinstance(raw.get("module"), dict) else {}
    plugin_id = str(module.get("plugin_id") or "plugin")
    target = Path(build_dir) if build_dir else run_path / "build" / plugin_id
    return run_path, target, raw


def cmd_extract(args: argparse.Namespace) -> int:
    result = extract(args.source, args.out)
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_workspace(args: argparse.Namespace) -> int:
    """Build or refresh the private SQLite/FTS5 workspace index (no source excerpts)."""
    try:
        summary = build_workspace_index(args.run_dir, workspace_root=args.workspace_root)
    except WorkspaceError as exc:
        _print({"ok": False, "error": exc.code, "message": str(exc)})
        return 1
    _print(summary)
    return 0


def cmd_source_query(args: argparse.Namespace) -> int:
    """Typed source query (GM-only excerpts on stdout; never copy into report.json)."""
    try:
        summary = build_workspace_index(args.run_dir, workspace_root=args.workspace_root)
        result = query_source(summary["db_path"], {
            "query": args.query,
            "page_from": args.page_from,
            "page_to": args.page_to,
            "limit": args.limit,
            "offset": args.offset,
        })
    except WorkspaceError as exc:
        _print({"ok": False, "error": exc.code, "message": str(exc)})
        return 1
    _print(result)
    return 0


def cmd_assets_annotate(args: argparse.Namespace) -> int:
    """Annotate one indexed image asset (metadata note only; never guesses pixels)."""
    try:
        build_workspace_index(args.run_dir, workspace_root=args.workspace_root)
        db_path = workspace_db_path(args.workspace_root if args.workspace_root else args.run_dir)
        result = annotate_assets(db_path, [{
            "asset_id": args.asset_id,
            "annotation": args.annotation,
        }])
    except WorkspaceError as exc:
        _print({"ok": False, "error": exc.code, "message": str(exc)})
        return 1
    _print(result)
    return 0


def cmd_plan_patch(args: argparse.Namespace) -> int:
    """Apply typed plan patch with base_digest optimistic lock + check_plan."""
    patch_doc = _load_json(Path(args.patch))
    if not isinstance(patch_doc, dict):
        _print({"ok": False, "error": "patch_file_invalid"})
        return 1
    ops = patch_doc.get("ops")
    base_digest = args.base_digest or str(patch_doc.get("base_digest") or "")
    extra_keys = set(patch_doc.keys()) - {"ops", "base_digest"}
    if extra_keys or ops is None:
        _print({"ok": False, "error": "invalid_patch"})
        return 1
    try:
        result = apply_plan_patch(
            args.plan,
            {"ops": ops},
            base_digest=base_digest,
            validate_plan=check_plan,
            db_path=args.db,
            protected_prefixes=[
                ["plan_version"],
                ["module", "runtime"],
                ["module", "plugin_id"],
            ],
        )
    except PatchValidationError as exc:
        _print({"ok": False, "error": exc.code, "blockers": exc.blockers})
        return 1
    except WorkspaceError as exc:
        _print({"ok": False, "error": exc.code, "message": str(exc)})
        return 1
    _print(result)
    return 0


def cmd_plan_check(args: argparse.Namespace) -> int:
    raw = load_plan(args.plan)
    _, adapter = resolve_import_adapter(raw)
    issues = adapter.validate_plan(raw)
    blockers = blocker_issues(issues)
    normalized: dict[str, Any] | None = None
    if not blockers:
        normalized = adapter.normalize_plan(raw)
    summary: dict[str, Any] = {
        "ok": not blockers,
        "plan_digest": plan_digest(normalized) if normalized is not None else "",
        "blockers": len(blockers),
        "warnings": len(issues) - len(blockers),
        "issues": issues,
    }
    if args.out and normalized is not None:
        write_json(args.out, normalized)
        summary["normalized_plan"] = str(Path(args.out))
    _print(summary)
    return 0 if not blockers else 1


def cmd_revise(args: argparse.Namespace) -> int:
    run_path = Path(args.run_dir)
    plan_path = Path(args.plan) if args.plan else run_path / "plan.json"
    raw = load_plan(plan_path)
    _, adapter = resolve_import_adapter(raw)
    plan = validated_plan(raw, adapter)
    existing_plugins, existing_worlds = collect_existing_ids(run_path)
    previous_plugin_id = str(plan["module"]["plugin_id"])
    previous_world_id = str((plan.get("world") or {}).get("world_id") or "")
    previous_version = str(plan["module"]["version"])
    revised = revise_plan(
        plan,
        existing_plugin_ids=existing_plugins,
        existing_world_ids=existing_worlds,
        version=args.version or "",
    )
    payload: dict[str, Any] = {
        "ok": True,
        "previous_plugin_id": previous_plugin_id,
        "plugin_id": revised["module"]["plugin_id"],
        "previous_adventure_id": str(plan["module"].get("adventure_id") or ""),
        "adventure_id": revised["module"]["adventure_id"],
        "previous_world_id": previous_world_id,
        "world_id": str((revised.get("world") or {}).get("world_id") or ""),
        "previous_version": previous_version,
        "version": revised["module"]["version"],
        "plan_digest": plan_digest(revised),
    }
    if args.out:
        write_json(args.out, revised)
        payload["out"] = str(Path(args.out))
    else:
        payload["plan"] = revised
    _print(payload)
    return 0


def cmd_catalog_lookup(args: argparse.Namespace) -> int:
    result = catalog_lookup(
        args.kind, args.name, catalog_path=args.catalog or None, limit=args.limit,
    )
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_build(args: argparse.Namespace) -> int:
    raw = load_plan(args.plan)
    _, adapter = resolve_import_adapter(raw)
    plan = validated_plan(raw, adapter)
    source_root = args.source_root or str(Path(args.plan).resolve().parent)
    result = adapter.build(plan, args.out, source_root=source_root)
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_doctor(args: argparse.Namespace) -> int:
    run_path, build_path, raw = _resolve_run(args.run_dir, args.build_dir)
    _, adapter = resolve_import_adapter(raw)
    result = adapter.doctor(
        raw,
        build_path,
        work_root=run_path,
        run_dir=run_path,
        run_smoke_checks=not args.no_smoke,
    )
    report_path = Path(args.out) if args.out else run_path / "doctor_report.json"
    issues_path = run_path / "issues.json"
    write_json(report_path, result)
    write_json(issues_path, {
        "ok": result["ok"],
        "issues": result["issues"],
        "checks": result["checks"],
    })
    issues = result.get("issues") or []
    blockers = [item for item in issues if item.get("severity") == "blocker"]
    warnings = [item for item in issues if item.get("severity") == "warning"]
    smoke = result.get("smoke") or {}
    combat = [
        {
            "preset_id": record.get("preset_id"),
            "outcome": record.get("outcome"),
            "rounds": record.get("rounds"),
            "steps": record.get("steps"),
        }
        for record in smoke.get("combat") or []
        if isinstance(record, dict)
    ]
    _print({
        "ok": result["ok"],
        "blockers": len(blockers),
        "warnings": len(warnings),
        "codes": sorted({str(item.get("code") or "") for item in issues}),
        "checks": result.get("checks") or {},
        "report": str(report_path),
        "issues": str(issues_path),
        "smoke": {"ok": smoke.get("ok"), "combat": combat},
    })
    return 0 if result["ok"] else 1


def cmd_smoke(args: argparse.Namespace) -> int:
    run_path, build_path, raw = _resolve_run(args.run_dir, args.build_dir)
    _, adapter = resolve_import_adapter(raw)
    plan = validated_plan(raw, adapter)
    result = adapter.smoke(plan, build_path, run_path)
    if args.out:
        write_json(args.out, result)
    _print(result)
    return 0 if result.get("ok") else 1


def cmd_package(args: argparse.Namespace) -> int:
    module_dir = Path(args.module_dir).resolve()
    manifest = _load_json(module_dir / "plugin.json")
    if not isinstance(manifest, dict):
        _print({"ok": False, "error": "package_invalid", "message": f"missing or invalid plugin.json in {module_dir}"})
        return 1
    plugin_id = str(manifest.get("id") or "")
    version = str(manifest.get("version") or "0.0.0").strip() or "0.0.0"
    if module_dir.name != plugin_id:
        _print({
            "ok": False,
            "error": "package_invalid",
            "message": f"plugin directory name must equal plugin id: expected {plugin_id}, got {module_dir.name}",
        })
        return 1
    report = validate_module(module_dir)
    if not report.get("ok"):
        _print({"ok": False, "error": "package_invalid", "errors": report.get("errors") or []})
        return 1
    out_dir = Path(args.out) if args.out else module_dir.parent / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{plugin_id}-{version}.dfplugin"
    if zip_path.exists() and not args.overwrite:
        _print({
            "ok": False,
            "error": "package_exists",
            "package": str(zip_path),
            "message": (
                "refusing to overwrite an existing package; derive a new revision "
                "with `df-import revise` or pass --overwrite explicitly"
            ),
        })
        return 1
    try:
        make_zip(module_dir, zip_path, overwrite=bool(args.overwrite))
    except (SystemExit, OSError) as exc:
        _print({"ok": False, "error": "package_failed", "message": str(exc)})
        return 1
    archive_report = validate_package_archive(zip_path)
    if not archive_report.get("ok"):
        _print({
            "ok": False,
            "error": "package_archive_invalid",
            "errors": archive_report.get("errors") or [],
            "package": str(zip_path),
        })
        return 1
    payload = zip_path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    sidecar = zip_path.with_name(zip_path.name + ".sha256")
    sidecar.write_text(f"{digest}  {zip_path.name}\n", encoding="utf-8", newline="\n")
    _print({
        "ok": True,
        "plugin_id": plugin_id,
        "version": version,
        "package": str(zip_path),
        "bytes": len(payload),
        "sha256": digest,
        "sha256_file": str(sidecar),
        "validated": True,
    })
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    run_path, build_path, raw = _resolve_run(args.run_dir, args.build_dir)
    _, adapter = resolve_import_adapter(raw)
    plan = validated_plan(raw, adapter)
    doctor_path = Path(args.doctor) if args.doctor else run_path / "doctor_report.json"
    doctor_report = _load_json(doctor_path)
    if not isinstance(doctor_report, dict):
        _print({
            "ok": False,
            "error": "doctor_report_missing",
            "message": f"run df-import doctor first: {doctor_path}",
        })
        return 1
    if not doctor_report.get("ok"):
        blockers = [
            item for item in doctor_report.get("issues") or []
            if isinstance(item, dict) and item.get("severity") == "blocker"
        ]
        _print({
            "ok": False,
            "error": "doctor_not_ok",
            "blockers": len(blockers),
            "codes": sorted({str(item.get("code") or "") for item in blockers}),
            "message": "doctor reported blockers or failed smoke checks; fix them before writing a report",
        })
        return 1
    raw_smoke = doctor_report.get("smoke")
    smoke: dict[str, Any] = raw_smoke if isinstance(raw_smoke, dict) else {}
    if smoke.get("ok") is not True:
        _print({
            "ok": False,
            "error": "doctor_smoke_required",
            "message": "doctor report has no passing smoke run; run df-import doctor without --no-smoke",
        })
        return 1
    current_plan_digest = plan_digest(plan)
    current_package_digest = package_digest(build_path)
    mismatches: list[str] = []
    if doctor_report.get("plan_digest") != current_plan_digest:
        mismatches.append("plan_digest")
    if doctor_report.get("package_digest") != current_package_digest:
        mismatches.append("package_digest")
    if mismatches:
        _print({
            "ok": False,
            "error": "doctor_report_stale",
            "mismatches": mismatches,
            "expected": {
                "plan_digest": current_plan_digest,
                "package_digest": current_package_digest,
            },
            "actual": {
                "plan_digest": doctor_report.get("plan_digest"),
                "package_digest": doctor_report.get("package_digest"),
            },
            "message": "plan.json or the build directory changed after doctor ran; rerun build and doctor",
        })
        return 1
    artifacts: list[dict[str, Any]] = []
    package_path = Path(args.package) if args.package else None
    if package_path is None:
        dist_dir = run_path / "dist"
        candidates = sorted(dist_dir.glob("*.dfplugin")) if dist_dir.is_dir() else []
        if candidates:
            package_path = candidates[-1]
    if package_path is not None:
        entry = artifact_entry("plugin_package", package_path)
        if entry is not None:
            artifacts.append(entry)
    doctor_entry = artifact_entry("doctor_report", doctor_path)
    if doctor_entry is not None:
        artifacts.append(doctor_entry)
    report = build_report(plan, doctor_report=doctor_report, artifacts=artifacts)
    found = scan_report_payload(report, plan)
    if found:
        _print({
            "ok": False,
            "error": "report_contains_spoiler",
            "findings": len(found),
            "note": "report.json was not written; remove the leaking wording first",
        })
        return 1
    report_path = Path(args.out) if args.out else run_path / "report.json"
    write_json(report_path, report)
    record = build_import_record(plan, doctor_report=doctor_report, artifacts=artifacts)
    record_path = run_path / "private" / "import_record.json"
    write_json(record_path, record)
    _print({
        "ok": True,
        "report": str(report_path),
        "import_record": str(record_path),
        "counts": report.get("counts") or {},
        "doctor_ok": (report.get("doctor") or {}).get("ok"),
        "package_digest": (report.get("doctor") or {}).get("package_digest"),
    })
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="df-import",
        description="Deterministic adventure-module importer CLI (no model, no network).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_extract = sub.add_parser("extract", help="extract text pages + media manifest from a source PDF")
    p_extract.add_argument("source")
    p_extract.add_argument("--out", required=True)
    p_extract.set_defaults(handler=cmd_extract)

    p_ws = sub.add_parser(
        "workspace",
        help="build/refresh the private workspace SQLite/FTS5 index from extract outputs",
    )
    p_ws.add_argument("run_dir", help="extract run directory (contains source_index.json)")
    p_ws.add_argument(
        "--workspace-root", default=None,
        help="optional workspace root (DB goes to <root>/private/workspace.db; default: run_dir)",
    )
    p_ws.set_defaults(handler=cmd_workspace)

    p_sq = sub.add_parser("source-query", help="query private source index (GM excerpts on stdout)")
    p_sq.add_argument("run_dir")
    p_sq.add_argument("--workspace-root", default=None)
    p_sq.add_argument("--query", required=True)
    p_sq.add_argument("--page-from", type=int, default=None)
    p_sq.add_argument("--page-to", type=int, default=None)
    p_sq.add_argument("--limit", type=int, default=20)
    p_sq.add_argument("--offset", type=int, default=0)
    p_sq.set_defaults(handler=cmd_source_query)

    p_aa = sub.add_parser("assets-annotate", help="write a text annotation for one indexed image asset")
    p_aa.add_argument("run_dir")
    p_aa.add_argument("--workspace-root", default=None)
    p_aa.add_argument("--asset-id", required=True)
    p_aa.add_argument("--annotation", required=True)
    p_aa.set_defaults(handler=cmd_assets_annotate)

    p_pp = sub.add_parser("plan-patch", help="apply typed ops to plan.json with base_digest + check_plan")
    p_pp.add_argument("plan", help="path to plan.json (source of truth)")
    p_pp.add_argument("--patch", required=True, help="JSON file: {base_digest?, ops: [...]}")
    p_pp.add_argument("--base-digest", default=None)
    p_pp.add_argument("--db", default=None, help="optional workspace .db path to verify evidence refs")
    p_pp.set_defaults(handler=cmd_plan_patch)

    p_plan = sub.add_parser("plan-check", help="validate a plan.json without running the engine")
    p_plan.add_argument("plan")
    p_plan.add_argument("--out", default="")
    p_plan.set_defaults(handler=cmd_plan_check)

    p_revise = sub.add_parser(
        "revise",
        help="derive a fresh re-import revision (new plugin/world id + version) plan",
    )
    p_revise.add_argument("run_dir")
    p_revise.add_argument("--plan", default="")
    p_revise.add_argument("--out", default="")
    p_revise.add_argument("--version", default="")
    p_revise.set_defaults(handler=cmd_revise)

    p_build = sub.add_parser("build", help="build the plugin directory from a plan.json")
    p_build.add_argument("plan")
    p_build.add_argument("--out", required=True)
    p_build.add_argument(
        "--source-root", default="",
        help="run directory containing media/ for packaged assets (default: plan file's directory)",
    )
    p_build.set_defaults(handler=cmd_build)

    p_doctor = sub.add_parser("doctor", help="run the delivery gate on a run directory")
    p_doctor.add_argument("run_dir")
    p_doctor.add_argument("--build-dir", default="")
    p_doctor.add_argument("--out", default="")
    p_doctor.add_argument("--no-smoke", action="store_true", help="skip assembly + combat smoke (development only)")
    p_doctor.set_defaults(handler=cmd_doctor)

    p_smoke = sub.add_parser("smoke", help="run assembly + combat smoke only")
    p_smoke.add_argument("run_dir")
    p_smoke.add_argument("--build-dir", default="")
    p_smoke.add_argument("--out", default="")
    p_smoke.set_defaults(handler=cmd_smoke)

    p_lookup = sub.add_parser(
        "catalog-lookup",
        help="read-only lookup of SRD catalog entries (reference values for Plan authoring)",
    )
    p_lookup.add_argument("--kind", default="monster")
    p_lookup.add_argument("--name", required=True)
    p_lookup.add_argument("--limit", type=int, default=5)
    p_lookup.add_argument("--catalog", default="")
    p_lookup.set_defaults(handler=cmd_catalog_lookup)

    p_package = sub.add_parser("package", help="validate a module directory and pack it as .dfplugin")
    p_package.add_argument("module_dir")
    p_package.add_argument("--out", required=True)
    p_package.add_argument(
        "--overwrite",
        action="store_true",
        help="explicitly replace an existing local .dfplugin (default: refuse)",
    )
    p_package.set_defaults(handler=cmd_package)

    p_report = sub.add_parser("report", help="write report.json (zero spoiler) + private/import_record.json")
    p_report.add_argument("run_dir")
    p_report.add_argument("--doctor", default="")
    p_report.add_argument("--package", default="")
    p_report.add_argument("--build-dir", default="")
    p_report.add_argument("--out", default="")
    p_report.set_defaults(handler=cmd_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except ImportProfileError as exc:
        _print({
            "ok": False,
            "error": exc.code,
            "message": exc.message,
            "issues": [exc.to_issue()],
        })
        return 1
    except PlanError as exc:
        _print({"ok": False, "error": "plan_invalid", "message": str(exc)})
        return 1
    except FileNotFoundError as exc:
        _print({"ok": False, "error": "file_not_found", "message": str(exc)})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
