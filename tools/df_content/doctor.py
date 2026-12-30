"""Unique gate (`doctor`) and offline index-compatibility report for df_content (T2).

`doctor.ok` is strictly the local DiceFrame gate: zero blockers and smoke.ok.
`index_compatibility` is reported separately and never blocks local packaging.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil
import uuid
from typing import Any, Mapping

from tools.df_content.package import archive_effective_errors, plan_digest, tree_digest, write_json_atomic

INDEX_POLICY_SNAPSHOT: dict[str, Any] = {
    "verified_on": "2026-12-30",
    "validator_pin_commit": "336cf7f5dc1f6de09b1a85b566234046b02dca90",
    "sources": [
        "https://github.com/diceframe/diceframe-plugins/blob/main/scripts/validator-pin.json",
        "https://github.com/diceframe/diceframe-plugins/blob/main/CONTRIBUTING.md",
    ],
}

_DOC_SECTION_BY_CODE = {
    "license": "EXTENDING_CN.md › 按需填写清单",
    "catalog": "EXTENDING_CN.md › 查一个怪物需要哪些字段",
    "patch": "EXTENDING_CN.md › 新增变体还是修改原记录",
    "definition_patch": "EXTENDING_CN.md › 新增变体还是修改原记录",
    "definition_package": "EXTENDING_CN.md › 为什么预览拒绝安装",
    "content_kind": "EXTENDING_CN.md › 给包增加新能力",
    "views": "EXTENDING_CN.md › 给包增加新能力",
    "kind_schema": "EXTENDING_CN.md › 怎么写版本要求",
    "ruleset": "EXTENDING_CN.md › 怎么写版本要求",
    "mechanics": "MECHANICS_ABI_CN.md › 清单声明与请求信封",
    "guest_": "MECHANICS_ABI_CN.md › Guest 二进制与内存约定",
    "extract_": "df_content Skill references › 草稿审核与未映射报告",
}


def _doc_section(code: str, token: str) -> str:
    for key, section in _DOC_SECTION_BY_CODE.items():
        if code.startswith(key) or token.startswith(key):
            return section
    return "EXTENDING_CN.md › 按需填写清单"


def _issue(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


def _version_tuple(text: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in str(text or "").strip().split(".")[:3]:
        num = ""
        for ch in piece:
            if ch.isdigit():
                num += ch
            else:
                break
        parts.append(int(num) if num else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def evaluate_index_compatibility(
    plan: Mapping[str, Any], manifest: Mapping[str, Any], files: Mapping[str, bytes],
) -> dict[str, Any]:
    """Report differences against the snapshot of official plugin index rules.

    Informational only: never appended to local doctor `errors` and never blocks.
    """
    issues: list[dict[str, str]] = []
    plugin = manifest.get("id") or ""
    has_views = any(c.get("kind") == "views" for c in manifest.get("declared_contributions") or [])
    has_patches = any(c.get("kind") == "definition_patch" for c in manifest.get("declared_contributions") or [])
    has_variant_or_comp = any(
        c.get("kind") == "content" and bool({"variant", "composition"} & set(c))
        for c in manifest.get("declared_contributions") or []
    )
    rt_reqs = (manifest.get("requires") or {}).get("rulesets") or []

    if has_patches:
        issues.append(_issue("index_definition_patch_not_accepted", "declared_contributions", f"Pack {plugin}: official index snapshot rejects standalone definition_patch contributions."))
    if has_variant_or_comp:
        issues.append(_issue("index_variant_or_composition_not_accepted", "declared_contributions", "Official index snapshot rejects custom content variant/composition extension blocks."))
    if any("maximum_version" in r for r in rt_reqs if isinstance(r, Mapping)):
        issues.append(_issue("index_maximum_version_not_accepted", "requires.rulesets", "Official index snapshot rejects requires.rulesets[].maximum_version."))
    if has_views:
        mva = str(manifest.get("min_app_version") or "").strip()
        if not mva or _version_tuple(mva) < (5, 1, 0):
            issues.append(_issue("index_views_min_app_version_required", "min_app_version", "Official index requires explicit min_app_version >= 5.1.0 for views contributions."))

    if "LICENSE" not in files:
        issues.append(_issue("index_license_file_required", "LICENSE", "Official plugin repository must include a real LICENSE file (we never fabricate license text)."))

    cfg_raw = files.get("config.schema.json")
    if cfg_raw is not None:
        try:
            cfg = json.loads(cfg_raw.decode("utf-8"))
            enabled_prop = (cfg.get("properties") or {}).get("enabled") if isinstance(cfg, Mapping) else None
            if isinstance(enabled_prop, Mapping) and enabled_prop.get("default") is True:
                issues.append(_issue("index_enabled_default_true_forbidden", "config.schema.json", "Index forbids enabled.default=true for sandbox-sensitive packs."))
        except ValueError:
            pass

    for item in issues:
        item["severity"] = "index-info"
    return {
        "ok": not issues,
        "issues": issues,
        "snapshot": deepcopy(INDEX_POLICY_SNAPSHOT),
        "note": "Offline snapshot of official index rules; reported for review only and never blocks local packaging.",
    }


def apply_safe_fixes(plan: Mapping[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Apply only deterministic, semantics-preserving normalizations to a copy.

    Never touches license, kind, patch operations, or record content values.
    """
    fixed = json.loads(json.dumps(plan, ensure_ascii=False))
    applied: list[dict[str, str]] = []
    if not isinstance(fixed, dict):
        return fixed, applied

    if isinstance(fixed.get("custom_kinds"), list):
        for idx, ck in enumerate(fixed["custom_kinds"]):
            if isinstance(ck, dict) and "schema_version" not in ck:
                ck["schema_version"] = 1
                applied.append({"fix": "explicit_content_schema_version", "path": f"$.custom_kinds[{idx}].schema_version"})

    raw_reqs = fixed.get("requires_plugins")
    if isinstance(raw_reqs, list):
        for idx, dep in enumerate(raw_reqs):
            if isinstance(dep, dict) and "minimum_version" not in dep:
                dep["minimum_version"] = "1.0"
                applied.append({"fix": "explicit_plugin_minimum_version", "path": f"$.requires_plugins[{idx}].minimum_version"})
        deps = {str(d["id"]) for d in raw_reqs if isinstance(d, dict) and isinstance(d.get("id"), str)}
    else:
        deps = set()

    plugin_obj = fixed.get("plugin")
    pid = str(plugin_obj.get("id")) if isinstance(plugin_obj, dict) and isinstance(plugin_obj.get("id"), str) else ""
    raw_patches = fixed.get("patches")
    if isinstance(raw_patches, list):
        for patch in raw_patches:
            if not isinstance(patch, dict):
                continue
            ref = patch.get("target_ref")
            if not isinstance(ref, dict):
                continue
            sid = str(ref.get("source_id")) if isinstance(ref.get("source_id"), str) else ""
            if ref.get("source_kind") == "module" and sid and sid != pid and sid not in deps:
                req_list = fixed.get("requires_plugins")
                if not isinstance(req_list, list):
                    req_list = []
                    fixed["requires_plugins"] = req_list
                req_list.append({"id": sid, "minimum_version": "1.0"})
                deps.add(sid)
                applied.append({"fix": "explicit_requires_plugins_entries", "path": "$.requires_plugins"})
        raw_rs_obj = fixed.get("ruleset")
        raw_rs: dict[str, Any] = raw_rs_obj if isinstance(raw_rs_obj, dict) else {}
        eff_rt = str(raw_rs.get("runtime_id") or "core:dnd2024")
        raw_min_rt = raw_rs.get("minimum_runtime_version", 1)
        eff_min_rt = raw_min_rt if type(raw_min_rt) is int and raw_min_rt >= 1 else 1
        default_target = {
            "scope": "ruleset",
            "runtime_id": eff_rt,
            "minimum_runtime_version": eff_min_rt,
        }
        reserved_cids = {
            str(ck["contribution_id"])
            for ck in (fixed.get("custom_kinds") or [])
            if isinstance(ck, dict) and isinstance(ck.get("contribution_id"), str)
        } if isinstance(fixed.get("custom_kinds"), list) else set()
        used_cids: set[str] = set(reserved_cids)
        default_cid_by_target: dict[str, str] = {}
        for patch in raw_patches:
            if isinstance(patch, dict) and isinstance(patch.get("contribution_id"), str) and patch["contribution_id"]:
                used_cids.add(patch["contribution_id"])
        for idx, patch in enumerate(raw_patches):
            if isinstance(patch, dict) and "contribution_id" not in patch:
                raw_target = patch.get("target")
                eff_target = raw_target if isinstance(raw_target, dict) else default_target
                try:
                    tkey = json.dumps(eff_target, sort_keys=True, ensure_ascii=False)
                except (TypeError, ValueError):
                    tkey = f"__invalid_{idx}"
                if tkey in default_cid_by_target:
                    cid = default_cid_by_target[tkey]
                else:
                    if "patches" not in used_cids:
                        cid = "patches"
                    else:
                        n = 2
                        while f"patches_{n}" in used_cids:
                            n += 1
                        cid = f"patches_{n}"
                    used_cids.add(cid)
                    default_cid_by_target[tkey] = cid
                patch["contribution_id"] = cid
                applied.append({"fix": "explicit_patch_contribution_id", "path": f"$.patches[{idx}].contribution_id"})
    if isinstance(fixed.get("requires_plugins"), list) and fixed["requires_plugins"]:
        fixed["requires_plugins"] = sorted(
            fixed["requires_plugins"], key=lambda d: str(d.get("id", "")) if isinstance(d, dict) else "",
        )
    return fixed, applied


def _write_plan_atomic(plan_path: Path, plan: Mapping[str, Any]) -> None:
    from tools.df_content.generate import json_bytes

    tmp = plan_path.with_name(f".{plan_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(json_bytes(plan))
        tmp.replace(plan_path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _run_archive_smoke(
    plan: Mapping[str, Any], pkg_dir: Path, work_dir: Path,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from scripts.package_plugin import make_zip, smoke_test_zip
    from scripts.validate_content_module import validate_package_archive

    pid = str(plan["plugin"]["id"])
    version = str(plan["plugin"]["version"])
    smoke_root = work_dir / f".doctor-smoke-{uuid.uuid4().hex[:8]}"
    errors: list[dict[str, Any]] = []
    try:
        smoke_root.mkdir(parents=True, exist_ok=True)
        archive_path = smoke_root / f"{pid}-{version}.dfplugin"
        make_zip(pkg_dir, archive_path, overwrite=False)
        smoke_test_zip(archive_path)
        archive_report = validate_package_archive(archive_path)
        cross_packs = False
        for patch in plan.get("patches") or []:
            ref = patch.get("target_ref") or {}
            if ref.get("source_kind") == "module" and ref.get("source_id") and ref.get("source_id") != pid:
                cross_packs = True
        eff_errors = archive_effective_errors(archive_report, allow_external_context_skip=cross_packs)
        skipped = [
            str(e) for e in (archive_report.get("errors") or [])
            if cross_packs and e == "definition_context_unavailable"
        ]
        for e in eff_errors:
            errors.append(_issue("archive_smoke_failed", "archive", e))
        smoke = {
            "ok": not eff_errors,
            "mode": "package_archive_install_boundary",
            "archive_sha256": (archive_report.get("package") or {}).get("sha256"),
            "context_only_skipped": skipped,
            "note": "Verifies zip install boundary, manifest and catalogs; WASM hook sandbox smoke is added in T3.",
        }
        return smoke, errors
    except SystemExit as exc:
        return {"ok": False, "mode": "package_archive_install_boundary"}, [_issue("archive_smoke_failed", "archive", str(exc))]
    finally:
        if smoke_root.exists():
            shutil.rmtree(smoke_root)


def run_doctor(
    plan: Mapping[str, Any],
    work_dir: Path,
    *,
    extra_plugin_dirs: tuple[Path, ...] = (),
    license_bytes: bytes | None = None,
    license_file_label: str = "",
    fix: bool = False,
    plan_path: Path | None = None,
    source_dir: Path | None = None,
) -> dict[str, Any]:
    """Run the unique local gate and persist `doctor.json` for every outcome."""
    from tools.df_content.generate import build_package, render_package
    from tools.df_content.guest_template import has_mechanics
    from tools.df_content.plan_schema import check_plan_shape

    work_dir = Path(work_dir)
    doctor_path = work_dir / "doctor.json"
    if work_dir.is_symlink() or doctor_path.is_symlink():
        return {"ok": False, "errors": [_issue("work_dir_invalid", str(work_dir), "work_dir and doctor.json must not be symlinks")]}
    work_dir.mkdir(parents=True, exist_ok=True)

    active_plan: Mapping[str, Any] = plan
    applied_fixes: list[dict[str, str]] = []
    fix_written = False
    fix_errors: list[dict[str, Any]] = []

    prov = plan.get("provenance") if isinstance(plan, Mapping) else None
    if isinstance(prov, Mapping) and prov.get("kind") == "foundry-extract" and prov.get("reviewed") is not True:
        review_err = _issue("extract_plan_not_reviewed", "$.provenance.reviewed", "extract draft Plan must be manually reviewed against extract_report.json and set provenance.reviewed=true; --fix never approves drafts")
        review_err.setdefault("doc_section", _doc_section(str(review_err.get("code", "")), ""))
        report = {
            "schema_version": 1,
            "doctor_version": 1,
            "ok": False,
            "plan_sha256": plan_digest(plan) if isinstance(plan, Mapping) else "",
            "package_dir": "",
            "package_dir_sha256": "",
            "smoke": {"ok": False, "mode": "not_run"},
            "index_compatibility": {
                "ok": False, "skipped": True, "issues": [], "snapshot": deepcopy(INDEX_POLICY_SNAPSHOT),
                "note": "Index compatibility evaluation skipped because extract draft Plan is not reviewed.",
            },
            "errors": [review_err],
            "warnings": [],
            "applied_fixes": [],
            "fix_written": False,
            "plan_bytes_sha256_note": "plan_sha256 hashes canonical generated JSON of the evaluated Plan (fixed copy when --fix applied)",
            "summary": {},
        }
        write_json_atomic(doctor_path, report)
        return report

    if fix:
        fixed_copy, applied_fixes = apply_safe_fixes(plan)
        shape_after = check_plan_shape(fixed_copy)
        if shape_after:
            fix_errors.append(_issue("fix_not_written_shape_invalid", "$", "safe --fix does not repair license/schema shape errors; Plan file left unchanged"))
        else:
            if applied_fixes and plan_path is not None and plan_path.exists() and not plan_path.is_symlink():
                _write_plan_atomic(plan_path, fixed_copy)
                fix_written = True
            active_plan = fixed_copy

    extra_files: dict[str, bytes] = {}
    extra_warnings: list[dict[str, Any]] = []
    if license_bytes is not None:
        if not license_bytes or len(license_bytes) > 256 * 1024:
            err_list = fix_errors + [_issue("license_file_invalid", license_file_label or "LICENSE", "license file bytes must be 1..262144 bytes")]
            report = {"schema_version": 1, "ok": False, "errors": err_list, "warnings": [], "smoke": {"ok": False, "mode": "not_run"}}
            write_json_atomic(doctor_path, report)
            return report
        extra_files["LICENSE"] = bytes(license_bytes)
    else:
        extra_warnings.append(_issue("license_file_missing", "LICENSE", "no LICENSE file bytes supplied; local package still declares plugin.license but never gets fabricated LICENSE text"))

    build_result = build_package(
        active_plan, work_dir, extra_plugin_dirs=extra_plugin_dirs, extra_files=extra_files, source_dir=source_dir,
    )
    errors: list[dict[str, Any]] = list(fix_errors) + list(build_result.get("errors") or [])
    warnings: list[dict[str, Any]] = extra_warnings + list(build_result.get("warnings") or [])
    for w in warnings:
        w.setdefault("doc_section", _doc_section(str(w.get("code", "")), str(w.get("product_token", ""))))

    pkg_dir = Path(str(build_result["package_dir"])) if build_result.get("package_dir") else work_dir / "build" / "invalid-plan"
    smoke: dict[str, Any] = {"ok": False, "mode": "not_run"}
    pkg_sha = ""
    if build_result.get("ok") and not fix_errors:
        try:
            pkg_sha = tree_digest(pkg_dir)
        except ValueError as exc:
            errors.append(_issue("package_tree_unsafe", str(pkg_dir), str(exc)))
        if pkg_sha:
            archive_smoke, smoke_errors = _run_archive_smoke(active_plan, pkg_dir, work_dir)
            errors.extend(smoke_errors)
            if has_mechanics(active_plan):
                from tools.df_content.guest_build import run_mechanics_smoke

                mech_smoke = run_mechanics_smoke(active_plan, pkg_dir)
                errors.extend(mech_smoke.get("errors") or [])
                smoke = {
                    "ok": bool(archive_smoke.get("ok")) and bool(mech_smoke.get("ok")),
                    "mode": "mechanics_sandbox_and_archive",
                    "archive": archive_smoke, "mechanics": mech_smoke,
                    "archive_sha256": archive_smoke.get("archive_sha256"),
                    "note": "Runs real host sandbox hooks, WebAPI sandbox confirmation, DND action_bar and intent replay plus archive boundary checks.",
                }
            else:
                smoke = archive_smoke
    for e in errors:
        e.setdefault("doc_section", _doc_section(str(e.get("code", "")), str(e.get("product_token", ""))))

    if build_result.get("ok"):
        manifest, files = render_package(active_plan, extra_files=extra_files)
        index_report = evaluate_index_compatibility(active_plan, manifest, files)
    else:
        index_report = {
            "ok": False, "skipped": True, "issues": [], "snapshot": deepcopy(INDEX_POLICY_SNAPSHOT),
            "note": "Index compatibility evaluation skipped because plan build/validation failed.",
        }
    ok = not errors and smoke.get("ok") is True

    report = {
        "schema_version": 1,
        "doctor_version": 1,
        "ok": ok,
        "plan_sha256": plan_digest(active_plan) if isinstance(active_plan, Mapping) else "",
        "package_dir": str(pkg_dir),
        "package_dir_sha256": pkg_sha,
        "smoke": smoke,
        "index_compatibility": index_report,
        "errors": errors,
        "warnings": warnings,
        "applied_fixes": applied_fixes,
        "fix_written": fix_written,
        "plan_bytes_sha256_note": "plan_sha256 hashes canonical generated JSON of the evaluated Plan (fixed copy when --fix applied)",
        "summary": build_result.get("summary") or {},
    }
    write_json_atomic(doctor_path, report)
    return report
