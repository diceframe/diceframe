"""Doctor-bound `.dfplugin` packaging for df_content (T2).

Only packages the exact directory verified by `doctor` on disk. Any change to the
Plan or to files under `build/<plugin_id>/` after `doctor` invalidates the digest
and refuses packaging. Never writes user game data or opens network connections.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping
import uuid


def sha256_text(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def plan_digest(plan: Mapping[str, Any]) -> str:
    from tools.df_content.generate import json_bytes

    return "sha256:" + hashlib.sha256(json_bytes(dict(plan))).hexdigest()


def tree_digest(root: Path) -> str:
    """Hash every regular file path and content hash under `root`; reject symlinks."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"package directory missing or symlink: {root}")
    rows: list[list[str]] = []
    for path in sorted(root.rglob("*"), key=lambda p: p.relative_to(root).as_posix()):
        if path.is_symlink():
            raise ValueError(f"symlink inside package tree refused: {path}")
        if path.is_dir():
            continue
        rel = path.relative_to(root).as_posix()
        rows.append([rel, hashlib.sha256(path.read_bytes()).hexdigest()])
    blob = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), sort_keys=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    from tools.df_content.generate import json_bytes

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(json_bytes(dict(payload)))
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _error(code: str, message: str, path: str = "$") -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


def _has_cross_module_patches(plan: Mapping[str, Any]) -> bool:
    pid = str(plan["plugin"]["id"])
    raw_patches = plan.get("patches")
    if not isinstance(raw_patches, list):
        return False
    for patch in raw_patches:
        if not isinstance(patch, Mapping):
            continue
        ref = patch.get("target_ref") or {}
        if isinstance(ref, Mapping) and ref.get("source_kind") == "module" and ref.get("source_id") and ref.get("source_id") != pid:
            return True
    return False


def archive_effective_errors(archive_report: Mapping[str, Any], *, allow_external_context_skip: bool) -> list[str]:
    """Filter only exact offline-context-unavailable tokens when doctor already composed cross-pack."""
    raw_errors = [str(e) for e in archive_report.get("errors") or []]
    if not allow_external_context_skip:
        return raw_errors
    return [e for e in raw_errors if e != "definition_context_unavailable"]


def run_package(
    plan: Mapping[str, Any],
    work_dir: Path,
    *,
    overwrite: bool = False,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Verify doctor.json digests and package `build/<plugin_id>` into `.dfplugin`."""
    from scripts.package_plugin import make_zip, smoke_test_zip
    from scripts.validate_content_module import validate_package_archive
    from tools.df_content.plan_schema import PLUGIN_ID_RE, VERSION_RE

    work_dir = Path(work_dir)
    report: dict[str, Any] = {
        "ok": False, "doctor_report_schema": 1, "package_schema_version": 1,
        "errors": [], "warnings": [],
    }
    if work_dir.is_symlink():
        report["errors"] = [_error("work_dir_invalid", "work_dir must not be a symlink", str(work_dir))]
        return report

    if not isinstance(plan, Mapping) or not isinstance(plan.get("plugin"), Mapping):
        report["errors"] = [_error("plan_root_not_object", "plan and plan.plugin must be JSON objects")]
        write_json_atomic(work_dir / "package_report.json", report)
        return report

    plugin_obj = plan["plugin"]
    raw_pid = plugin_obj.get("id")
    if not isinstance(raw_pid, str) or not PLUGIN_ID_RE.fullmatch(raw_pid):
        report["errors"] = [_error("plugin_id_invalid", "plugin.id must be a valid plugin id", "$.plugin.id")]
        write_json_atomic(work_dir / "package_report.json", report)
        return report
    pid = raw_pid
    raw_version = plugin_obj.get("version")
    version = raw_version if isinstance(raw_version, str) and VERSION_RE.fullmatch(raw_version) else "0.0.0"

    doctor_path = work_dir / "doctor.json"
    try:
        if doctor_path.is_symlink():
            raise ValueError("doctor.json must not be a symlink")
        doctor_data = json.loads(doctor_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        report["errors"] = [_error("doctor_not_found", f"run df_content doctor before package: {exc}")]
        write_json_atomic(work_dir / "package_report.json", report)
        return report

    pkg_dir = work_dir / "build" / pid
    report["package_dir"] = str(pkg_dir)

    errors: list[dict[str, Any]] = []
    if not isinstance(doctor_data, dict) or doctor_data.get("schema_version") != 1:
        errors.append(_error("doctor_report_invalid", "doctor.json schema_version must be 1"))
    elif doctor_data.get("ok") is not True:
        errors.append(_error("doctor_not_passed", "doctor.json reports ok=false; fix doctor blockers before packaging"))
    if not errors:
        doc_pkg_dir = doctor_data.get("package_dir")
        if not isinstance(doc_pkg_dir, str) or not doc_pkg_dir.strip():
            errors.append(_error("doctor_report_invalid", "doctor.json package_dir must be a non-empty string"))
        elif not Path(doc_pkg_dir).is_dir():
            errors.append(_error("doctor_stale_build", f"doctor.json package_dir does not exist: {doc_pkg_dir}"))
        elif Path(doc_pkg_dir).resolve() != pkg_dir.resolve():
            errors.append(_error("doctor_stale_build", "doctor.json package_dir does not match current build directory"))
    if not errors:
        current_plan_digest = plan_digest(plan)
        if doctor_data.get("plan_sha256") != current_plan_digest:
            errors.append(_error("doctor_stale_plan", "Plan changed after doctor; re-run doctor before packaging"))
        else:
            try:
                current_tree_digest = tree_digest(pkg_dir)
            except ValueError as exc:
                current_tree_digest = ""
                errors.append(_error("doctor_stale_build", str(exc)))
            if not errors and doctor_data.get("package_dir_sha256") != current_tree_digest:
                errors.append(_error("doctor_stale_build", "files in build directory changed after doctor; re-run doctor"))

    if errors:
        report["errors"] = errors
        write_json_atomic(work_dir / "package_report.json", report)
        return report

    out = Path(output_path) if output_path is not None else work_dir / "dist" / f"{pid}-{version}.dfplugin"
    report["package_file"] = str(out)
    if out.is_symlink():
        report["errors"] = [_error("output_symlink_refused", f"refusing symlink output path: {out}")]
        write_json_atomic(work_dir / "package_report.json", report)
        return report
    if out.exists() and not overwrite:
        report["errors"] = [_error("package_overwrite_refused", f"Output already exists: {out}")]
        write_json_atomic(work_dir / "package_report.json", report)
        return report

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out.with_name(f".{out.name}.{uuid.uuid4().hex}.tmp.dfplugin")
    try:
        try:
            make_zip(pkg_dir, tmp_out, overwrite=True)
            smoke_test_zip(tmp_out)
        except SystemExit as exc:
            msg = str(exc)
            code = "package_overwrite_refused" if "Output already exists" in msg else "package_make_failed"
            report["errors"] = [_error(code, msg)]
            write_json_atomic(work_dir / "package_report.json", report)
            return report
        except (OSError, ValueError) as exc:
            report["errors"] = [_error("package_make_failed", str(exc))]
            write_json_atomic(work_dir / "package_report.json", report)
            return report

        archive_report = validate_package_archive(tmp_out)
        allow_skip = _has_cross_module_patches(plan)
        eff_errors = archive_effective_errors(archive_report, allow_external_context_skip=allow_skip)
        skipped_context = [
            str(e) for e in (archive_report.get("errors") or [])
            if allow_skip and e == "definition_context_unavailable"
        ]
        archive_summary = {
            "ok": not eff_errors,
            "effective_errors": eff_errors,
            "context_only_skipped": skipped_context,
            "archive_sha256": (archive_report.get("package") or {}).get("sha256"),
        }
        report["archive_check"] = archive_summary
        if eff_errors:
            # Never touch an existing valid output archive when validation fails.
            report["errors"] = [_error("archive_validation_failed", e) for e in eff_errors]
            write_json_atomic(work_dir / "package_report.json", report)
            return report

        if out.is_symlink():
            report["errors"] = [_error("output_symlink_refused", f"refusing symlink output path: {out}")]
            write_json_atomic(work_dir / "package_report.json", report)
            return report
        if out.exists() and not overwrite:
            report["errors"] = [_error("package_overwrite_refused", f"Output already exists: {out}")]
            write_json_atomic(work_dir / "package_report.json", report)
            return report
        os.replace(tmp_out, out)
    finally:
        if tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass

    payload = out.read_bytes()
    report["ok"] = True
    report["archive"] = {
        "path": str(out), "bytes": len(payload),
        "sha256": "sha256:" + hashlib.sha256(payload).hexdigest(),
    }
    report["doctor_plan_sha256"] = doctor_data.get("plan_sha256")
    report["doctor_package_dir_sha256"] = doctor_data.get("package_dir_sha256")
    report["warnings"] = [
        _error("product_warning", str(w), "archive") for w in (archive_report.get("warnings") or [])
    ]
    write_json_atomic(work_dir / "package_report.json", report)
    return report
