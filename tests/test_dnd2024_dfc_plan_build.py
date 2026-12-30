"""T1 acceptance for df_content: Plan -> plan-check -> scaffold -> build (pure data packs).

All fixtures are synthetic fictional content written for this test. No non-SRD
commercial book text, tables, or proper nouns are included.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

from src.content_modules.composition_manifest import (
    CONTENT_CONTRIBUTION_FIELDS,
    PATCH_FIELDS,
)
from tools.df_content import plan_check as pc_mod
from tools.df_content import generate as gen_mod
from tools.df_content.generate import build_package, render_package, scaffold_workspace
from tools.df_content.plan_check import check_plan
from tools.df_content.plan_schema import (
    CUSTOM_KIND_CONTRIBUTION_KEYS,
    MAX_PLAN_BYTES,
    PATCH_CONTRIBUTION_PATCH_KEYS,
)
from tests.test_module_install_hardening import _make_api, _zip_payload

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "df_content.py"
RT = "core:dnd2024"


def _base_plan(pid: str = "clockwork-test", *, license_value: Any = "CC-BY-4.0", include_license: bool = True) -> dict[str, Any]:
    plugin: dict[str, Any] = {
        "id": pid, "name": "Clockwork Test Pack", "version": "1.0.0",
        "source_note": "Synthetic test fixture written for df_content tests.",
    }
    if include_license:
        plugin["license"] = license_value
    return {
        "schema_version": 1,
        "plugin": plugin,
        "ruleset": {"runtime_id": RT, "minimum_runtime_version": 1},
    }


def _codes(report: dict[str, Any], key: str = "errors") -> list[str]:
    return [str(item["code"]) for item in report.get(key, [])]


def _run_cli(*args: str, cwd: Path | None = None) -> tuple[int, dict[str, Any]]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env.pop("PYTHONPATH", None)
    proc = subprocess.run(
        [sys.executable, str(CLI), *args],
        cwd=str(cwd or ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert proc.stdout.strip(), f"CLI printed no JSON stdout: rc={proc.returncode} stderr={proc.stderr[-1500:]}"
    return proc.returncode, json.loads(proc.stdout)


# ---- Schema alignment & pure boundaries --------------------------------------


def test_plan_field_sets_stay_aligned_with_product_contracts() -> None:
    assert set(PATCH_CONTRIBUTION_PATCH_KEYS) == set(PATCH_FIELDS)
    assert set(CUSTOM_KIND_CONTRIBUTION_KEYS) == set(CONTENT_CONTRIBUTION_FIELDS)


@pytest.mark.parametrize("bad_license", [None, "", "   ", "TODO", "tbd", "Unknown", "<your-license>"])
def test_license_is_explicit_and_never_silently_defaulted(bad_license: Any) -> None:
    plan = _base_plan(license_value=bad_license)
    report = check_plan(plan)
    assert report["ok"] is False
    assert "license_required" in _codes(report)

    missing = _base_plan(include_license=False)
    missing["entries"] = [{"kind": "item", "record": {"item_id": "x", "name": "X", "category": "key_item"}}]
    r_missing = check_plan(missing)
    assert r_missing["ok"] is False and "license_required" in _codes(r_missing)


def test_shape_errors_do_no_product_work(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("product validation/rendering must not run when shape check fails")

    monkeypatch.setattr(pc_mod, "_kind_prechecks", forbidden)
    monkeypatch.setattr(pc_mod, "render_package", forbidden)
    monkeypatch.setattr(gen_mod, "write_package_files", forbidden)

    bad_bool_schema = _base_plan()
    bad_bool_schema["schema_version"] = True
    r1 = check_plan(bad_bool_schema)
    assert r1["ok"] is False and "plan_schema_version_invalid" in _codes(r1)

    bad_key = _base_plan()
    bad_key["unknown_top"] = {"x": 1}
    r2 = check_plan(bad_key)
    assert r2["ok"] is False and "plan_unknown_field" in _codes(r2)

    # Also bad shape inside build_package: must refuse before staging or publishing.
    b_report = build_package(bad_key, tmp_path / "ws")
    assert b_report["ok"] is False and b_report["published"] is False and b_report["stage"] == "plan-check"
    assert not (tmp_path / "ws" / "build" / "clockwork-test").exists()
    saved = json.loads((tmp_path / "ws" / "build_report.json").read_text(encoding="utf-8"))
    assert saved["ok"] is False and saved["published"] is False


def test_kind_lore_and_slice_boundaries_are_explicit() -> None:
    declared_only = _base_plan()
    declared_only["entries"] = [{"kind": "class_extension", "record": {"id": "custom_extension"}}]
    assert "kind_declared_only" in _codes(check_plan(declared_only))

    incomplete_class = _base_plan()
    incomplete_class["entries"] = [{"kind": "class", "record": {"id": "custom_class"}}]
    assert "ruleset_catalog_invalid" in _codes(check_plan(incomplete_class))

    lore_mode = _base_plan()
    lore_mode["entries"] = [{"kind": "spell", "mode": "lore", "record": {"id": "x"}}]
    r_lore = check_plan(lore_mode)
    assert "lore_mode_not_supported_use_lorebooks" in _codes(r_lore)

    bad_mech_shape = _base_plan()
    bad_mech_shape["mechanics"] = {"entry": "../evil.wasm"}
    assert "mechanics_entry_invalid" in _codes(check_plan(bad_mech_shape))

    reserved = _base_plan()
    reserved["entries"] = [{"kind": "item", "record": {"item_id": "a", "name": "A", "category": "key_item", "kind": "spell"}}]
    assert "record_kind_reserved" in _codes(check_plan(reserved))

    bad_cat = _base_plan()
    bad_cat["entries"] = [{"kind": "item", "record": {"item_id": "a", "name": "A", "category": "not_a_real_category"}}]
    assert "ruleset_catalog_invalid" in _codes(check_plan(bad_cat))


def test_bad_plugin_dir_and_symlink_plan_refused_even_for_optional_patch(tmp_path: Path) -> None:
    plan = _base_plan()
    plan["patches"] = [{
        "patch_id": "opt_p", "optional": True,
        "target_ref": {"source_kind": "module", "source_id": "other-pack", "kind": "relic_seed", "id": "ember"},
        "operations": [{"op": "set", "field": "tier", "value": 2}],
    }]
    report = check_plan(plan, extra_plugin_dirs=(tmp_path / "missing-dir",))
    assert report["ok"] is False and "plugin_dir_invalid" in _codes(report)

    plan_file = tmp_path / "p.json"
    plan_file.write_bytes(json.dumps(plan).encode("utf-8"))
    try:
        link = tmp_path / "link.json"
        os.symlink(plan_file, link)
    except OSError:
        pytest.skip("symlink creation not permitted on this host")
    rc, out = _run_cli("plan-check", str(link))
    assert rc == 2 and out["ok"] is False and _codes(out) == ["plan_file_invalid"]

    huge = tmp_path / "huge.json"
    with huge.open("wb") as fh:
        fh.truncate(MAX_PLAN_BYTES + 1)
    rc2, out2 = _run_cli("plan-check", str(huge))
    assert rc2 == 2 and "plan_file_invalid" in _codes(out2)


# ---- Real CLI scaffold / build -----------------------------------------------


def test_cli_scaffold_build_and_non_overwrite_preserve_author_edits(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    rc_s, out_s = _run_cli("scaffold", "--work-dir", str(ws), cwd=tmp_path)
    assert rc_s == 0 and out_s["ok"] is True and out_s["starter_check_ok"] is True

    rc_schema, out_schema = _run_cli("describe-schema", cwd=tmp_path)
    assert rc_schema == 0 and out_schema["properties"]["plugin"]["required"] == ["id", "name", "version", "license"]

    plan_file = ws / "content.plan.json"
    rc_p, out_p = _run_cli("plan-check", str(plan_file), cwd=tmp_path)
    assert rc_p == 0 and out_p["ok"] is True, out_p["errors"]
    # Explicit schema_version on content kind avoids deprecated_implicit_content_schema_version warning.
    assert all("deprecated_implicit_content_schema_version" not in str(w.get("product_token", "")) for w in out_p["warnings"])

    # Simulate author edit: second scaffold without --overwrite must not clobber it.
    data = json.loads(plan_file.read_text(encoding="utf-8"))
    data["plugin"]["description"] = "Author custom edit marker"
    plan_file.write_text(json.dumps(data), encoding="utf-8")
    rc_again, out_again = _run_cli("scaffold", "--work-dir", str(ws), cwd=tmp_path)
    assert rc_again == 2 and out_again["error_code"] == "workspace_exists"
    assert "Author custom edit marker" in plan_file.read_text(encoding="utf-8")

    rc_b, out_b = _run_cli("build", str(plan_file), "--work-dir", str(ws), cwd=tmp_path)
    assert rc_b == 0 and out_b["ok"] is True and out_b["published"] is True
    pkg_dir = Path(out_b["package_dir"])
    assert (pkg_dir / "plugin.json").is_file() and (pkg_dir / "config.schema.json").is_file()

    # Product's standalone validator accepts the generated directory.
    v_env = os.environ.copy()
    v_env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_content_module.py"), str(pkg_dir), "--json"],
        cwd=str(ROOT), env=v_env, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    v_report = json.loads(proc.stdout)
    assert proc.returncode == 0 and v_report["ok"] is True and v_report["errors"] == []


# ---- Real WebAPI install and catalog/lorebook consumption ---------------------


@pytest.mark.asyncio
async def test_built_package_passes_real_webapi_preview_install_and_publishes_atomically(tmp_path: Path) -> None:
    plan = _base_plan("clockwork-rich")
    plan["plugin"]["default_locale"] = "en"
    plan["plugin"]["supported_locales"] = ["en"]
    plan["entries"] = [
        {"kind": "monster", "record": {
            "profile_id": "clockwork_owl", "name": "Clockwork Owl", "hp": 18, "armor_class": 14,
            "speed": 30, "speeds": {"walk": 30}, "cr": "1/4", "size": "small",
            "abilities": {"str": 10, "dex": 16, "con": 12, "int": 4, "wis": 12, "cha": 6},
            "attacks": [{"id": "peck", "name": "Peck", "damage": "1d6+3", "attack_bonus": 5}],
        }},
        {"kind": "item", "record": {
            "item_id": "shard_focus", "name": "Shard Focus", "category": "key_item",
            "description": "Original synthetic focus wrapper.", "ruleset_item_ref": "item:longsword",
        }},
    ]
    plan["custom_kinds"] = [{
        "content_kind": "relic_seed", "record_id_field": "relic_id",
        "keys": ["relic_id", "name", "tier"], "required_keys": ["relic_id", "tier"],
        "composition": {"patch_fields": ["tier"], "patch_operations": ["set"]},
        "records": [{"relic_id": "sun_seed", "name": "Sun Seed", "tier": 1}, {"relic_id": "ash_seed", "name": "Ash Seed", "tier": 2}],
    }]
    plan["patches"] = [{
        "patch_id": "tune_srd_goblin",
        "target_ref": {"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "goblin-warrior"},
        "expected": {"schema_version": 1},
        "operations": [{"op": "set", "field": "hp", "value": 61}],
    }]
    plan["lorebooks"] = [{
        "id": "clockwork_notes", "name": "Clockwork Notes",
        "entries": [{"id": "owl_note", "name": "Owl Note", "content": "Synthetic reference text only."}],
    }]

    ws = tmp_path / "ws"
    b1 = build_package(plan, ws)
    assert b1["ok"] is True and b1["published"] is True
    pkg_dir = Path(b1["package_dir"])
    all_paths = sorted(p for p in pkg_dir.rglob("*") if p.is_file())
    hashes1 = {p.relative_to(pkg_dir).as_posix(): p.read_bytes() for p in all_paths}

    # Custom kind files are one object per file, without leaked Plan-only keys.
    ck_file = json.loads((pkg_dir / "content" / "relic_seed" / "sun_seed.json").read_text(encoding="utf-8"))
    assert isinstance(ck_file, dict) and ck_file == {"relic_id": "sun_seed", "name": "Sun Seed", "tier": 1}

    # Deterministic rebuild produces byte-identical files.
    b2 = build_package(plan, ws)
    assert b2["ok"] is True
    hashes2 = {p.relative_to(pkg_dir).as_posix(): p.read_bytes() for p in pkg_dir.rglob("*") if p.is_file()}
    assert hashes1 == hashes2

    # A failing rebuild for the SAME plugin id must leave the previous good build untouched.
    bad_same = deepcopy(plan)
    bad_same["plugin"]["license"] = "TODO"
    bad_res = build_package(bad_same, ws)
    assert bad_res["ok"] is False and bad_res["published"] is False
    for rel, content in hashes1.items():
        assert (pkg_dir / rel).read_bytes() == content

    # Real WebAPI install preview + import + enable + host lorebook contribution.
    payload = _zip_payload(hashes1, "clockwork-rich")
    api, host, store = _make_api(tmp_path / "data")
    try:
        preview = api.preview_module_import(payload)
        assert preview["blockers"] == [] and preview.get("ok") is True, preview
        imp = await api.import_module(payload)
        assert imp.get("ok", True) is True, imp
        en = await api.update_plugin_config("clockwork-rich", {"enabled": True})
        assert en.get("ok") is True, en
        books = [item for item in host.contributions.list("lorebook") if item.plugin_id == "clockwork-rich"]
        assert [b.key for b in books] == ["clockwork_notes"], books
    finally:
        store.close()


# ---- Cross-package Patch composition & version gates -------------------------


def _relic_source_plan() -> dict[str, Any]:
    plan = _base_plan("relic-base")
    plan["custom_kinds"] = [{
        "content_kind": "relic_seed", "record_id_field": "relic_id",
        "keys": ["relic_id", "name", "tier"], "required_keys": ["relic_id", "tier"],
        "composition": {"patch_fields": ["tier"], "patch_operations": ["set"]},
        "records": [{"relic_id": "ember", "name": "Ember Relic", "tier": 1}],
    }]
    return plan


def test_cross_module_patch_requires_plugin_dir_auto_requires_and_version_gate(tmp_path: Path) -> None:
    src_dir = Path(build_package(_relic_source_plan(), tmp_path / "src_ws")["package_dir"])

    patch_plan = _base_plan("relic-tune")
    patch_plan["patches"] = [{
        "patch_id": "tune_ember",
        "target_ref": {"source_kind": "module", "source_id": "relic-base", "kind": "relic_seed", "id": "ember"},
        "expected": {"schema_version": 1},
        "operations": [{"op": "set", "field": "tier", "value": 9}],
    }, {
        "patch_id": "tune_acid_range",
        "target_ref": {"source_kind": "core", "source_id": "srd", "kind": "spell", "id": "acid_splash"},
        "operations": [{"op": "set", "field": "range", "value": "90 feet"}],
    }]

    without_src = check_plan(patch_plan)
    assert without_src["ok"] is False
    assert any(c in _codes(without_src) for c in ("definition_package_dependency_missing", "definition_patch_target_missing"))

    with_src = check_plan(patch_plan, extra_plugin_dirs=(src_dir,))
    assert with_src["ok"] is True, with_src["errors"]
    assert "requires_plugins_auto_added" in _codes(with_src, "warnings")
    # Missing expected on acid_splash patch is surfaced as explicit warning.
    assert "expected_defaulted_schema_version" in _codes(with_src, "warnings")
    manifest, _ = render_package(patch_plan)
    plugin_deps = manifest["requires"]["plugins"]
    assert plugin_deps == [{"id": "relic-base", "minimum_version": "1.0"}], plugin_deps

    # Explicit minimum_version that exceeds actual source version must NOT be downgraded by auto-merge.
    version_mismatch = deepcopy(patch_plan)
    version_mismatch["requires_plugins"] = [{"id": "relic-base", "minimum_version": "2.1"}]
    r_mis = check_plan(version_mismatch, extra_plugin_dirs=(src_dir,))
    assert r_mis["ok"] is False and "definition_package_dependency_version" in _codes(r_mis)

    # Operation forbidden by custom kind composition policy (`unset` when only `set` declared).
    bad_op = deepcopy(patch_plan)
    bad_op["patches"] = [{
        "patch_id": "unset_tier", "target_ref": {
            "source_kind": "module", "source_id": "relic-base", "kind": "relic_seed", "id": "ember",
        }, "expected": {"schema_version": 1}, "operations": [{"op": "unset", "field": "tier"}],
    }]
    r_op = check_plan(bad_op, extra_plugin_dirs=(src_dir,))
    assert r_op["ok"] is False and "definition_patch_field_forbidden" in _codes(r_op)

    # Patch item inside build staging (patch pack build path, not just in-memory check).
    b_patch = build_package(patch_plan, tmp_path / "patch_ws", extra_plugin_dirs=(src_dir,))
    assert b_patch["ok"] is True and b_patch["published"] is True
    built_manifest = json.loads((Path(b_patch["package_dir"]) / "plugin.json").read_text(encoding="utf-8"))
    assert built_manifest["requires"]["plugins"] == plugin_deps


def test_custom_kind_and_directory_validation_guards(tmp_path: Path) -> None:
    traversal = _base_plan()
    traversal["custom_kinds"] = [{
        "content_kind": "relic_seed", "record_id_field": "relic_id",
        "keys": ["relic_id"], "required_keys": ["relic_id"], "directory": "../escape",
        "records": [{"relic_id": "a"}],
    }]
    assert "custom_kind_directory_invalid" in _codes(check_plan(traversal))

    extra_field = deepcopy(traversal)
    extra_field["custom_kinds"][0]["directory"] = "content/relics"
    extra_field["custom_kinds"][0]["records"] = [{"relic_id": "a", "undeclared": 1}]
    r_extra = check_plan(extra_field)
    assert "custom_record_unknown_field" in _codes(r_extra)
    assert any(e["path"] == "$.custom_kinds[0].records[0].undeclared" for e in r_extra["errors"])

    # Symlinked work_dir is refused before creating anything inside it.
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    link_dir = tmp_path / "link"
    try:
        os.symlink(real_dir, link_dir, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlink creation not permitted on this host")
    with pytest.raises(ValueError):
        build_package(_base_plan(), link_dir)
    with pytest.raises(ValueError):
        scaffold_workspace(link_dir)


# ---- Copyright & offline engineering constraints ------------------------------


def test_tool_has_no_network_imports_or_non_srd_book_terms() -> None:
    forbidden_modules = {"requests", "httpx", "aiohttp", "urllib.request", "socket", "ftplib"}
    forbidden_terms = ("Player's Handbook", "Tome of Beasts", "Xanathar", "Deep Magic", "Volo's")
    paths = sorted((ROOT / "tools" / "df_content").glob("*.py")) + [ROOT / "scripts" / "df_content.py"]
    assert len(paths) >= 5
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for term in forbidden_terms:
            assert term not in text, f"non-SRD title {term!r} found in {path.name}"
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = {alias.name.split(".")[0] for alias in node.names}
                assert not (names & forbidden_modules), f"network import in {path.name}: {names & forbidden_modules}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                root_mod = node.module.split(".")[0]
                assert root_mod not in forbidden_modules, f"network import in {path.name}: {node.module}"
                assert not (node.module.startswith("urllib") and "request" in node.module)


def test_malformed_plans_never_crash_build_and_cross_contrib_ids_checked(tmp_path: Path) -> None:
    from tools.df_content.plan_schema import check_plan_shape

    ws = tmp_path / "ws"
    good = build_package(_base_plan("keep-safe"), ws)
    assert good["published"] is True
    good_pkg = Path(good["package_dir"])
    before = {p.relative_to(good_pkg).as_posix(): p.read_bytes() for p in good_pkg.rglob("*") if p.is_file()}

    malformed_plans = [
        {},
        {"schema_version": 1, "plugin": {}},
        {"schema_version": 1, "plugin": {"id": "../../escape"}},
        {**_base_plan("bad-custom-list"), "custom_kinds": "not-a-list"},
        {
            **_base_plan("bad-ck-item"),
            "custom_kinds": [{
                "content_kind": "relic_seed", "record_id_field": {"bad": 1},
                "keys": ["relic_id"], "records": [{"relic_id": {"unhashable": 1}}],
            }],
        },
    ]
    for bad in malformed_plans:
        res = build_package(bad, ws)
        assert res["ok"] is False and res["published"] is False and res["errors"], bad
        saved = json.loads((ws / "build_report.json").read_text(encoding="utf-8"))
        assert saved["ok"] is False and saved["published"] is False
        assert Path(saved["package_dir"]).parent == ws / "build"
    assert {p.relative_to(good_pkg).as_posix(): p.read_bytes() for p in good_pkg.rglob("*") if p.is_file()} == before
    assert not (tmp_path / "escape").exists()

    ck = _relic_source_plan()
    ck["custom_kinds"][0]["records"][0]["relic_id"] = {"unhashable": True}
    assert any(e["code"] == "custom_record_id_invalid" for e in check_plan_shape(ck))
    ck["custom_kinds"][0]["records"][0]["relic_id"] = ["also-unhashable"]
    assert "custom_record_id_invalid" in _codes(check_plan(ck))

    cross = _relic_source_plan()
    cross["custom_kinds"][0]["contribution_id"] = "shared-cid"
    base_ref = {"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "goblin-warrior"}
    alt_target = {"scope": "module", "module_id": "other-pack"}
    cross["patches"] = [
        {"patch_id": "p1", "contribution_id": "shared-cid", "target_ref": base_ref, "operations": [{"op": "set", "field": "hp", "value": 12}]},
        {"patch_id": "p2", "contribution_id": "within-cid", "target_ref": base_ref, "operations": [{"op": "set", "field": "hp", "value": 12}]},
        {"patch_id": "p3", "contribution_id": "within-cid", "target_ref": base_ref, "operations": [{"op": "set", "field": "hp", "value": 13}]},
        {"patch_id": "p4", "contribution_id": "conflict-cid", "target_ref": base_ref, "operations": [{"op": "set", "field": "hp", "value": 14}]},
        {"patch_id": "p5", "contribution_id": "conflict-cid", "target": alt_target, "target_ref": base_ref, "operations": [{"op": "set", "field": "hp", "value": 15}]},
    ]
    dup_errs = [e for e in check_plan_shape(cross) if e["code"] == "contribution_id_duplicate"]
    assert any("also used by a custom kind" in e["message"] for e in dup_errs)
    assert any("different target within patches" in e["message"] for e in dup_errs)
    assert not any("within-cid" in e["message"] for e in dup_errs)

    # Same contribution_id + same target merges cleanly into one definition_patch contribution.
    same_target = _base_plan("multi-patch-merge")
    same_target["patches"] = [
        {"patch_id": "p_hp", "contribution_id": "shared-patches", "target_ref": base_ref, "operations": [{"op": "set", "field": "hp", "value": 12}]},
        {"patch_id": "p_ac", "contribution_id": "shared-patches", "target_ref": base_ref, "operations": [{"op": "set", "field": "armor_class", "value": 15}]},
    ]
    assert check_plan_shape(same_target) == []
    merged_manifest, _ = render_package(same_target)
    patch_contribs = [c for c in merged_manifest["declared_contributions"] if c["kind"] == "definition_patch"]
    assert len(patch_contribs) == 1
    assert patch_contribs[0]["contribution_id"] == "shared-patches"
    assert [p["patch_id"] for p in patch_contribs[0]["patches"]] == ["p_hp", "p_ac"]


@pytest.mark.parametrize(
    "bad_dir",
    [
        "C:/evil/a",
        "C:evil",
        "D:\\escape",
        "content/bad:name",
        "content/bad*name",
        "content/trailing.",
        "content/trailing ",
        "content/ leading",
        "content\\backslash",
        "content/../escape",
        "/abs/path",
        "content//double",
        "content/./dot",
    ],
)
def test_windows_drive_and_unsafe_paths_rejected(tmp_path: Path, bad_dir: str) -> None:
    plan = _relic_source_plan()
    plan["custom_kinds"][0]["directory"] = bad_dir
    assert "custom_kind_directory_invalid" in _codes(check_plan(plan))
    with pytest.raises(ValueError):
        render_package(plan)
    with pytest.raises(ValueError):
        gen_mod.write_package_files(tmp_path / "out", {"id": "x"}, {f"{bad_dir}/a.json": b"{}"})


def test_write_package_files_rejects_symlink_parent(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    root_link = tmp_path / "pkg_link"
    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    try:
        os.symlink(outside, root_link, target_is_directory=True)
        os.symlink(outside, pkg_dir / "content", target_is_directory=True)
    except OSError:
        pytest.skip("directory symlink creation not permitted on this host")
    with pytest.raises(ValueError, match="symlink"):
        gen_mod.write_package_files(root_link, {"id": "x"}, {"content/escape.json": b"{}"})
    with pytest.raises(ValueError, match="symlink"):
        gen_mod._assert_no_symlink_components(pkg_dir, ("content", "escape.json"))
    assert not (outside / "escape.json").exists()
