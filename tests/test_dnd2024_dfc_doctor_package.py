"""T2 acceptance for df_content: doctor gate, safe --fix, index report, and packaging.

Uses only synthetic fictional records and synthetic license strings written here.
"""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any
import zipfile

import pytest

from tools.df_content.doctor import evaluate_index_compatibility, run_doctor
from tools.df_content.package import run_package
from tools.df_content.plan_check import check_plan

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "df_content.py"


def _base_plan(pid: str = "clockwork-t2") -> dict[str, Any]:
    return {
        "schema_version": 1,
        "plugin": {
            "id": pid, "name": "Clockwork T2 Pack", "version": "1.0.0",
            "license": "CC-BY-4.0", "source_note": "Synthetic T2 test fixture.",
            "default_locale": "en", "supported_locales": ["en"],
        },
        "ruleset": {"runtime_id": "core:dnd2024", "minimum_runtime_version": 1},
    }


def _views_plan(pid: str = "clockwork-views", *, min_app_version: str | None = "5.1.0") -> dict[str, Any]:
    plan = _base_plan(pid)
    if min_app_version is not None:
        plan["plugin"]["min_app_version"] = min_app_version
    plan["custom_kinds"] = [{
        "content_kind": "relic_seed", "record_id_field": "relic_id",
        "keys": ["relic_id", "name", "tier"], "required_keys": ["relic_id", "tier"],
        "records": [{"relic_id": "sun_seed", "name": "Sun Seed", "tier": 2}],
    }]
    plan["views"] = [{
        "contribution_id": "relic_views",
        "templates": {
            "tier_card": {
                "component": "card", "title": {"$t": "view.relic.title"},
                "children": [
                    {"component": "text", "text": {"$ref": "record.tier"}},
                    {"component": "text", "text": {"$ref": "record.name"}},
                ],
            },
        },
        "views": [
            {
                "view_id": "dfc.relic_tier", "surface": "character_sheet_block",
                "target": {"kind": f"pack:{pid}:relic_seed"}, "template": "tier_card", "visibility": "player",
            },
            {
                "view_id": "dfc.relic_entry", "surface": "compendium_entry",
                "target": {"kind": f"pack:{pid}:relic_seed"}, "template": "tier_card", "visibility": "player",
            },
        ],
    }]
    plan["view_locales"] = {
        "en": {"view.relic.title": "Relic Tier"},
        "zh-CN": {"view.relic.title": "圣物层级"},
    }
    return plan


def _run_cli(*args: str, cwd: Path | None = None) -> tuple[int, dict[str, Any]]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=str(cwd or ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=240,
    )
    assert proc.stdout.strip(), f"CLI produced no JSON: rc={proc.returncode} stderr={proc.stderr[-1500:]}"
    return proc.returncode, json.loads(proc.stdout)


# ---- Views generation and product views validation -----------------------------


def test_views_generation_product_validation_mount_hints_and_locales() -> None:
    plan = _views_plan()
    r = check_plan(plan)
    assert r["ok"] is True, r["errors"]
    assert r["summary"]["views_bindings"] == 2
    assert r["summary"]["unmounted_view_surfaces"] == ["compendium_entry"]
    assert "view_surface_not_mounted_in_game" in [w["code"] for w in r["warnings"]]

    # Missing locale string referenced by template -> rejected by product views validator.
    missing_locale = deepcopy(plan)
    missing_locale["view_locales"]["en"] = {}
    r_miss = check_plan(missing_locale)
    assert r_miss["ok"] is False

    # Unknown surface -> rejected by product views validator.
    bad_surface = deepcopy(plan)
    bad_surface["views"][0]["views"][0]["surface"] = "not_a_real_surface"
    r_surf = check_plan(bad_surface)
    assert r_surf["ok"] is False

    # Duplicate contribution_id across custom_kinds and views -> global uniqueness error.
    dup_cid = deepcopy(plan)
    dup_cid["custom_kinds"][0]["contribution_id"] = "relic_views"
    r_dup = check_plan(dup_cid)
    assert r_dup["ok"] is False and "contribution_id_duplicate" in [e["code"] for e in r_dup["errors"]]

    # Unsafe locale filename tag -> shape rejection before product work.
    bad_tag = deepcopy(plan)
    bad_tag["view_locales"] = {"../evil": {"k": "v"}}
    assert any(e["code"] == "view_locale_tag_invalid" for e in check_plan(bad_tag)["errors"])


@pytest.mark.asyncio
async def test_views_package_passes_real_webapi_preview_with_locales(tmp_path: Path) -> None:
    from tests.test_module_install_hardening import _make_api, _zip_payload

    plan = _views_plan("clockwork-views")
    ws = tmp_path / "ws"
    doc = run_doctor(plan, ws)
    assert doc["ok"] is True, doc["errors"]
    pkg = run_package(plan, ws)
    assert pkg["ok"] is True, pkg

    with zipfile.ZipFile(pkg["archive"]["path"]) as zf:
        payload = zf.read("clockwork-views/plugin.json")
        assert b"views" in payload
        names = zf.namelist()
        assert "clockwork-views/locales/views/en.json" in names
        assert "clockwork-views/locales/views/zh-CN.json" in names
        files = {n.split("/", 1)[1]: zf.read(n) for n in names if "/" in n}

    api, _host, store = _make_api(tmp_path / "data")
    try:
        pv = api.preview_module_import(_zip_payload(files, "clockwork-views"))
        assert pv["blockers"] == [], pv
    finally:
        store.close()


# ---- Index report is informational; LICENSE bytes verbatim ---------------------


def test_index_compatibility_reports_only_and_never_blocks_local_doctor_or_package(tmp_path: Path) -> None:
    plan = _views_plan("clockwork-index", min_app_version=None)
    plan["ruleset"]["maximum_version"] = 1
    plan["custom_kinds"][0]["composition"] = {"patch_fields": ["tier"], "patch_operations": ["set"]}
    plan["patches"] = [{
        "patch_id": "p_core", "target_ref": {"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "goblin-warrior"},
        "expected": {"schema_version": 1}, "operations": [{"op": "set", "field": "hp", "value": 30}],
    }]

    ws = tmp_path / "ws"
    doc = run_doctor(plan, ws)  # no LICENSE bytes supplied
    assert doc["ok"] is True, doc["errors"]
    idx = doc["index_compatibility"]
    assert idx["ok"] is False
    idx_codes = {i["code"] for i in idx["issues"]}
    assert {
        "index_definition_patch_not_accepted",
        "index_variant_or_composition_not_accepted",
        "index_maximum_version_not_accepted",
        "index_views_min_app_version_required",
        "index_license_file_required",
    } <= idx_codes
    assert idx["snapshot"]["verified_on"] == "2026-12-30"
    assert "license_file_missing" in [w["code"] for w in doc["warnings"]]

    # Local package succeeds, and never fabricates a LICENSE file.
    pkg = run_package(plan, ws)
    assert pkg["ok"] is True, pkg
    with zipfile.ZipFile(pkg["archive"]["path"]) as zf:
        names = zf.namelist()
        assert "clockwork-index/LICENSE" not in names
        assert sum(1 for n in names if n.endswith("/plugin.json")) == 1
        assert all(not n.startswith("/") and ".." not in Path(n).parts for n in names)

    # Supplying real author license bytes copies them verbatim and clears LICENSE index flag.
    lic_text = b"Synthetic test license terms for T2 verification only.\nVersion 1.\n"
    doc2 = run_doctor(plan, ws, license_bytes=lic_text)
    assert doc2["ok"] is True
    assert "index_license_file_required" not in {i["code"] for i in doc2["index_compatibility"]["issues"]}
    assert "license_file_missing" not in {w["code"] for w in doc2["warnings"]}
    pkg2 = run_package(plan, ws, overwrite=True)
    assert pkg2["ok"] is True, pkg2
    with zipfile.ZipFile(pkg2["archive"]["path"]) as zf:
        assert zf.read("clockwork-index/LICENSE") == lic_text

    # Pure unit check: index issues never leak into evaluate_index_compatibility ok=True for clean pack.
    clean_idx = evaluate_index_compatibility(_views_plan(), *_views_plan_rendered())
    assert clean_idx["ok"] is True, clean_idx


def _views_plan_rendered() -> tuple[dict[str, Any], dict[str, bytes]]:
    from tools.df_content.generate import render_package

    m, f = render_package(_views_plan(), extra_files={"LICENSE": b"x"})
    return m, f


# ---- Hash binding & anti-tamper gates ------------------------------------------


def test_package_refuses_before_doctor_and_after_plan_or_disk_changes(tmp_path: Path) -> None:
    plan = _views_plan("clockwork-guard")
    ws = tmp_path / "ws"

    before = run_package(plan, ws)
    assert before["ok"] is False and before["errors"][0]["code"] == "doctor_not_found"

    doc = run_doctor(plan, ws)
    assert doc["ok"] is True

    # Plan changed after doctor -> refused.
    edited_plan = deepcopy(plan)
    edited_plan["plugin"]["description"] = "changed after doctor"
    r_plan = run_package(edited_plan, ws)
    assert r_plan["ok"] is False and r_plan["errors"][0]["code"] == "doctor_stale_plan"
    assert not (ws / "dist" / "clockwork-guard-1.0.0.dfplugin").exists()

    # Files on disk under build/ edited after doctor -> refused.
    build_file = ws / "build" / "clockwork-guard" / "content" / "relic_seed" / "sun_seed.json"
    original_bytes = build_file.read_bytes()
    build_file.write_bytes(original_bytes + b" ")
    r_disk = run_package(plan, ws)
    assert r_disk["ok"] is False and r_disk["errors"][0]["code"] == "doctor_stale_build"
    assert not (ws / "dist" / "clockwork-guard-1.0.0.dfplugin").exists()
    build_file.write_bytes(original_bytes)

    # Once a good .dfplugin exists, a later failing package run never overwrites it.
    good_pkg = run_package(plan, ws)
    assert good_pkg["ok"] is True
    out_path = Path(good_pkg["archive"]["path"])
    good_bytes = out_path.read_bytes()

    r_over = run_package(plan, ws, overwrite=False)
    assert r_over["ok"] is False and r_over["errors"][0]["code"] == "package_overwrite_refused"
    assert out_path.read_bytes() == good_bytes

    build_file.write_bytes(original_bytes + b"\n")
    r_tampered = run_package(plan, ws, overwrite=True)
    assert r_tampered["ok"] is False and r_tampered["errors"][0]["code"] == "doctor_stale_build"
    assert out_path.read_bytes() == good_bytes
    build_file.write_bytes(original_bytes)

    # A subsequent FAILED doctor overwrites doctor.json with ok=false so old pass is not reused.
    bad_plan = deepcopy(plan)
    bad_plan["plugin"]["license"] = ""
    bad_doc = run_doctor(bad_plan, ws)
    assert bad_doc["ok"] is False
    saved_doc = json.loads((ws / "doctor.json").read_text(encoding="utf-8"))
    assert saved_doc["ok"] is False
    r_after_fail = run_package(plan, ws, overwrite=True)
    assert r_after_fail["ok"] is False and r_after_fail["errors"][0]["code"] in {"doctor_not_passed", "doctor_stale_plan"}


# ---- Safe --fix allowlist ------------------------------------------------------


def test_safe_fix_only_applies_allowlisted_normalizations(tmp_path: Path) -> None:
    plan = _views_plan("clockwork-fix")
    ck = plan["custom_kinds"][0]
    ck["composition"] = {"patch_fields": ["tier"], "patch_operations": ["set"]}
    ck.pop("schema_version", None)
    plan["patches"] = [{
        "patch_id": "fix_patch",
        "target_ref": {"source_kind": "module", "source_id": "clockwork-fix", "kind": "relic_seed", "id": "sun_seed"},
        "operations": [{"op": "set", "field": "tier", "value": 3}],
    }]

    ws = tmp_path / "ws"
    plan_file = ws / "content.plan.json"
    ws.mkdir(parents=True)
    plan_file.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    original_disk = plan_file.read_bytes()

    # Without --fix, Plan file is never touched.
    r_plain = run_doctor(plan, ws, plan_path=plan_file, fix=False)
    assert r_plain["applied_fixes"] == [] and r_plain["fix_written"] is False
    assert plan_file.read_bytes() == original_disk

    # With --fix, only explicit normalizations are added; operations and license untouched.
    r_fix = run_doctor(plan, ws, plan_path=plan_file, fix=True)
    assert r_fix["fix_written"] is True, r_fix
    assert r_fix["ok"] is True, r_fix["errors"]
    fix_names = {f["fix"] for f in r_fix["applied_fixes"]}
    assert {"explicit_content_schema_version", "explicit_patch_contribution_id"} <= fix_names

    written = json.loads(plan_file.read_text(encoding="utf-8"))
    assert written["plugin"]["license"] == plan["plugin"]["license"]
    assert written["patches"][0]["operations"] == plan["patches"][0]["operations"]
    assert written["custom_kinds"][0]["schema_version"] == 1
    assert written["patches"][0]["contribution_id"] == "patches"

    # Missing license is NEVER auto-fixed and never overwrites author's broken Plan file.
    no_lic = deepcopy(plan)
    no_lic["plugin"]["license"] = "TODO"
    plan_file.write_text(json.dumps(no_lic), encoding="utf-8")
    before_todo = plan_file.read_bytes()
    r_nolic = run_doctor(no_lic, ws, plan_path=plan_file, fix=True)
    assert r_nolic["ok"] is False and r_nolic["fix_written"] is False
    assert "license_required" in [e["code"] for e in r_nolic["errors"]]
    assert plan_file.read_bytes() == before_todo


# ---- Full CLI flow producing real .dfplugin -------------------------------------


def test_cli_doctor_package_produces_archive_accepted_by_product_validator(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    rc_s, _ = _run_cli("scaffold", "--work-dir", str(ws), cwd=tmp_path)
    assert rc_s == 0
    plan_path = ws / "content.plan.json"
    (ws / "LICENSE").write_text("Synthetic starter license text for CLI test.\n", encoding="utf-8")

    rc_d, out_d = _run_cli("doctor", str(plan_path), "--work-dir", str(ws), cwd=tmp_path)
    assert rc_d == 0 and out_d["ok"] is True, out_d.get("errors")
    assert (ws / "doctor.json").is_file()

    rc_p, out_p = _run_cli("package", str(plan_path), "--work-dir", str(ws), cwd=tmp_path)
    assert rc_p == 0 and out_p["ok"] is True, out_p
    pkg_file = Path(out_p["archive"]["path"])
    assert pkg_file.is_file() and pkg_file.suffix == ".dfplugin"

    # Product's own archive validator on the generated .dfplugin file.
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_content_module.py"), str(pkg_file), "--json"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=240,
    )
    v = json.loads(proc.stdout)
    assert proc.returncode == 0 and v["ok"] is True and v["errors"] == [], v

    # Doctor on invalid JSON writes ok=false doctor.json (blocking subsequent package).
    plan_path.write_text("{not valid json", encoding="utf-8")
    rc_bad, out_bad = _run_cli("doctor", str(plan_path), "--work-dir", str(ws), cwd=tmp_path)
    assert rc_bad != 0 and out_bad["ok"] is False
    saved = json.loads((ws / "doctor.json").read_text(encoding="utf-8"))
    assert saved["ok"] is False


def test_error_and_archive_failure_branches_are_structured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    plan = _views_plan("clockwork-err")
    ws = tmp_path / "ws"

    # Empty license bytes return structured license_file_invalid and persist ok=false doctor.json.
    r_lic = run_doctor(plan, ws, license_bytes=b"")
    assert r_lic["ok"] is False and r_lic["errors"][0]["code"] == "license_file_invalid"
    assert json.loads((ws / "doctor.json").read_text(encoding="utf-8"))["ok"] is False

    # Archive smoke failure returns archive_smoke_failed blockers rather than raising.
    import scripts.validate_content_module as vcm

    real_vpa = vcm.validate_package_archive
    good_doc = run_doctor(plan, ws)
    assert good_doc["ok"] is True
    monkeypatch.setattr(vcm, "validate_package_archive", lambda _p: {"ok": False, "errors": ["simulated_bad_zip_entry"]})
    r_smoke_fail = run_doctor(plan, ws)
    assert r_smoke_fail["ok"] is False and r_smoke_fail["smoke"]["ok"] is False
    assert "archive_smoke_failed" in [e["code"] for e in r_smoke_fail["errors"]]

    # Package archive failure removes the freshly produced bad archive and refuses to leave it on disk.
    monkeypatch.setattr(vcm, "validate_package_archive", real_vpa)
    passing_doc = run_doctor(plan, ws)
    assert passing_doc["ok"] is True
    monkeypatch.setattr(vcm, "validate_package_archive", lambda _p: {"ok": False, "errors": ["simulated_bad_zip_entry"]})
    r_pkg_bad = run_package(plan, ws)
    assert r_pkg_bad["ok"] is False and r_pkg_bad["errors"][0]["code"] == "archive_validation_failed"
    assert not Path(r_pkg_bad["package_file"]).exists()

    # Symlinked work_dir on doctor returns work_dir_invalid without writing through link.
    real_dir = tmp_path / "real_ws"
    real_dir.mkdir()
    link_dir = tmp_path / "link_ws"
    try:
        os.symlink(real_dir, link_dir, target_is_directory=True)
    except OSError:
        return
    r_link = run_doctor(plan, link_dir)
    assert r_link["ok"] is False and r_link["errors"][0]["code"] == "work_dir_invalid"
    assert not (real_dir / "doctor.json").exists()


def test_doctor_gate_requires_both_zero_errors_and_smoke_ok(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import tools.df_content.doctor as doctor_mod

    plan = _views_plan("clockwork-conj")
    ws = tmp_path / "ws"
    # Even if the smoke flag says ok, any attached gate error must keep overall ok=False.
    monkeypatch.setattr(
        doctor_mod, "_run_archive_smoke",
        lambda *_a, **_kw: ({"ok": True, "mode": "package_archive_install_boundary"}, [{"code": "post_smoke_error", "path": "archive", "message": "synthetic gate error"}]),
    )
    r_err_with_smoke_ok = doctor_mod.run_doctor(plan, ws)
    assert r_err_with_smoke_ok["smoke"]["ok"] is True
    assert r_err_with_smoke_ok["ok"] is False

    # And smoke failure with zero other errors still blocks.
    monkeypatch.setattr(doctor_mod, "_run_archive_smoke", lambda *_a, **_kw: ({"ok": False, "mode": "package_archive_install_boundary"}, []))
    r_smoke_only_fail = doctor_mod.run_doctor(plan, ws)
    assert r_smoke_only_fail["errors"] == [] and r_smoke_only_fail["ok"] is False


def test_doctor_and_safe_fix_survive_malformed_plans_and_views_no_dup_errors(tmp_path: Path) -> None:
    from tools.df_content.doctor import apply_safe_fixes
    from tools.df_content.plan_schema import check_plan_shape

    malformed_variants: list[Any] = [
        {},
        {"schema_version": 1, "plugin": []},
        {"schema_version": 1, "plugin": {"id": {"bad": "id"}}, "custom_kinds": ["not-a-dict"], "requires_plugins": [42, "x"], "patches": ["bad", 7]},
        {"schema_version": 1, "plugin": "str-plugin", "custom_kinds": {"x": 1}, "requires_plugins": "deps", "patches": {"p": 1}},
        {
            **_base_plan("ck-bad-elem"),
            "custom_kinds": [{"schema_version": "wrong"}, None, 5],
            "requires_plugins": [{"minimum_version": 3}, "not-dict"],
            "patches": [{"target_ref": "bad-ref"}, None, {"target_ref": {"source_kind": "module", "source_id": "other-pack"}}],
        },
    ]
    for idx, bad in enumerate(malformed_variants):
        ws = tmp_path / f"ws-{idx}"
        pfile = ws / "plan.json"
        ws.mkdir(parents=True)
        pfile.write_text(json.dumps(bad), encoding="utf-8")
        original_bytes = pfile.read_bytes()
        for use_fix in (False, True):
            res = run_doctor(bad, ws, fix=use_fix, plan_path=pfile)
            assert res["ok"] is False and res["errors"], (idx, use_fix)
            saved = json.loads((ws / "doctor.json").read_text(encoding="utf-8"))
            assert saved["ok"] is False and saved["package_dir_sha256"] == ""
            assert saved["smoke"]["mode"] == "not_run"
            assert saved["index_compatibility"]["ok"] is False and saved["index_compatibility"]["skipped"] is True
            assert pfile.read_bytes() == original_bytes

    # Also verify valid plugin.id + cross-module patch on non-dict requires_plugins does not raise in apply_safe_fixes.
    fixed, _ = apply_safe_fixes({"plugin": {"id": "me"}, "requires_plugins": "weird", "patches": [None, {"target_ref": {"source_kind": "module", "source_id": "other"}}]})
    assert isinstance(fixed["requires_plugins"], list)

    v_missing_tpl = {"views": [{"views": [{"surface": "action_bar", "bindings": []}]}], **{k: v for k, v in _base_plan().items() if k != "views"}}
    errs1 = [e["code"] for e in check_plan_shape(v_missing_tpl) if e["path"].startswith("$.views[0]")]
    assert "views_templates_invalid" in errs1 and "views_templates_required" not in errs1

    v_empty_tpl = deepcopy(v_missing_tpl)
    v_empty_tpl["views"][0]["templates"] = {}
    v_empty_tpl["views"][0]["views"] = [{"surface": "action_bar"}]
    errs2 = [e["code"] for e in check_plan_shape(v_empty_tpl) if e["path"].startswith("$.views[0]")]
    assert "views_templates_required" in errs2 and "views_templates_invalid" not in errs2


def test_package_overwrite_preserves_existing_archive_on_validation_failure_and_guards_malformed_plan(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import scripts.validate_content_module as vcm

    plan = _views_plan("clockwork-atomic")
    ws = tmp_path / "ws"
    doc = run_doctor(plan, ws)
    assert doc["ok"] is True
    good = run_package(plan, ws)
    assert good["ok"] is True
    archive_path = Path(good["archive"]["path"])
    original_bytes = archive_path.read_bytes()

    # Overwrite=True + archive validation failure must NOT delete or corrupt the old archive.
    monkeypatch.setattr(vcm, "validate_package_archive", lambda _p: {"ok": False, "errors": ["simulated_bad_archive"]})
    failed = run_package(plan, ws, overwrite=True)
    assert failed["ok"] is False and failed["errors"][0]["code"] == "archive_validation_failed"
    assert archive_path.read_bytes() == original_bytes
    assert list(archive_path.parent.glob("*.tmp.dfplugin")) == []

    # Malformed plans must return structured errors instead of raising.
    for bad_plan in [None, "not-a-dict", {}, {"plugin": "bad"}, {"plugin": {"id": "../escape"}}]:
        res = run_package(bad_plan, ws)  # type: ignore[arg-type]
        assert res["ok"] is False and res["errors"]

    # doctor.json with missing or empty package_dir is rejected cleanly.
    doc_path = ws / "doctor.json"
    saved = json.loads(doc_path.read_text(encoding="utf-8"))
    for bad_dir in ["", str(tmp_path / "nonexistent-dir")]:
        tampered = {**saved, "package_dir": bad_dir}
        doc_path.write_text(json.dumps(tampered), encoding="utf-8")
        res = run_package(plan, ws, overwrite=True)
        assert res["ok"] is False and res["errors"][0]["code"] in {"doctor_report_invalid", "doctor_stale_build"}
    assert archive_path.read_bytes() == original_bytes


def test_safe_fix_multi_patch_targets_and_fix_written_flag(tmp_path: Path) -> None:
    from tools.df_content.doctor import apply_safe_fixes
    from tools.df_content.plan_schema import check_plan_shape

    plan = _base_plan("clockwork-mp-fix")
    base_ref = {"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "goblin-warrior"}
    alt_target = {"scope": "module", "module_id": "other-pack"}
    plan["patches"] = [
        {"patch_id": "p1", "target_ref": base_ref, "operations": [{"op": "set", "field": "hp", "value": 10}]},
        {"patch_id": "p2", "target_ref": base_ref, "operations": [{"op": "set", "field": "armor_class", "value": 14}]},
        {"patch_id": "p3", "target": alt_target, "target_ref": base_ref, "operations": [{"op": "set", "field": "hp", "value": 20}]},
        {"patch_id": "p4", "target": alt_target, "target_ref": base_ref, "operations": [{"op": "set", "field": "armor_class", "value": 16}]},
    ]
    fixed, applied = apply_safe_fixes(plan)
    assert applied and check_plan_shape(fixed) == []
    cids = [p["contribution_id"] for p in fixed["patches"]]
    assert cids[0] == cids[1] == "patches"
    assert cids[2] == cids[3] == "patches_2"

    # Calling run_doctor(fix=True) when no fixes are needed must NOT rewrite the plan file.
    ws = tmp_path / "ws"
    ws.mkdir(parents=True)
    pfile = ws / "content.plan.json"
    clean_plan = _views_plan("clockwork-noop-fix")
    clean_plan["custom_kinds"][0]["schema_version"] = 1
    pfile.write_text(json.dumps(clean_plan, indent=2), encoding="utf-8")
    before = pfile.read_bytes()
    r = run_doctor(clean_plan, ws, plan_path=pfile, fix=True)
    assert r["ok"] is True, r["errors"]
    assert r["applied_fixes"] == [] and r["fix_written"] is False
    assert pfile.read_bytes() == before
