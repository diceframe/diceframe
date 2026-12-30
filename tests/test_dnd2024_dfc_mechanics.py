"""T3 acceptance: mechanics Plan schema, Rust guest compile, sandbox smoke and packaging.

Tests are fully synthetic. Cases that compile Rust skip gracefully only when the
optional local toolchain (`cargo` + `wasm32-unknown-unknown` target) or optional
`wasmtime` host runtime is absent; `guest_toolchain_missing` itself is tested
unconditionally with an isolated environment.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any
import zipfile

import pytest

from tools.df_content.doctor import run_doctor
from tools.df_content.generate import build_package, render_package
from tools.df_content.guest_build import scan_guest_source, toolchain_status
from tools.df_content.guest_template import (
    check_mechanics_shape, render_abi_rs, starter_mechanics, write_mechanics_scaffold,
)
from tools.df_content.package import run_package
from tools.df_content.plan_schema import PLAN_TOP_KEYS, check_plan_shape

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "df_content.py"


def _rust_ready() -> bool:
    return toolchain_status()[0]


requires_rust = pytest.mark.skipif(not _rust_ready(), reason="local cargo + wasm32-unknown-unknown target not installed")


def _base_plan(pid: str = "clockwork-mech-t3") -> dict[str, Any]:
    return {
        "schema_version": 1,
        "plugin": {
            "id": pid, "name": "Clockwork Mechanics T3", "version": "1.0.0",
            "license": "CC-BY-4.0", "source_note": "Synthetic fictional T3 fixture.",
            "default_locale": "en", "supported_locales": ["en"],
        },
        "ruleset": {"runtime_id": "core:dnd2024", "minimum_runtime_version": 1},
    }


def _mech_plan(pid: str = "clockwork-mech-t3") -> dict[str, Any]:
    plan = _base_plan(pid)
    plan["mechanics"] = starter_mechanics()
    return plan


def _codes(report: dict[str, Any]) -> list[str]:
    return [str(e.get("code")) for e in (report.get("errors") or [])]


def _cli_env(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(tmp_path)
    return env


def _run_cli(args: list[str], tmp_path: Path) -> tuple[int, dict[str, Any]]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *args], cwd=str(ROOT), env=_cli_env(tmp_path),
        capture_output=True, text=True, encoding="utf-8", timeout=600,
    )
    assert proc.stdout.strip(), f"CLI produced no JSON: rc={proc.returncode} stderr={proc.stderr[-1500:]}"
    return proc.returncode, json.loads(proc.stdout)


# ---- Pure schema and static prechecks (run on every machine, including CI) -----


def test_mechanics_plan_shape_errors_and_zero_cargo_work(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    assert "mechanics" in PLAN_TOP_KEYS
    assert check_mechanics_shape(starter_mechanics()) == []

    cases: list[tuple[dict[str, Any], str]] = [
        ({"sha256": "sha256:" + "0" * 64}, "mechanics_sha256_plan_forbidden"),
        ({"entry": "../escape.wasm"}, "mechanics_entry_invalid"),
        ({"entry": "mechanics/../escape.wasm"}, "mechanics_entry_invalid"),
        ({"entry": "/abs/x.wasm"}, "mechanics_entry_invalid"),
        ({"hooks": ["resolve", "resolve"]}, "mechanics_hooks_invalid"),
        ({"hooks": ["fly"]}, "mechanics_unknown_hook"),
        ({"capabilities": ["network"]}, "mechanics_unknown_capability"),
        ({"limits": {"fuel_per_call": 5}}, "mechanics_limit_out_of_range"),
        ({"limits": {"timeout_ms": 9999}}, "mechanics_limit_out_of_range"),
        ({"state_schema_version": 0}, "mechanics_state_schema_version_invalid"),
        ({"derive_defaults": {"ratio": 1.5}}, "mechanics_plan_float_forbidden"),
        ({"derive_defaults": {"Bad-Key": 1}}, "derive_defaults_invalid"),
        ({"actions": [{"id": "ok_act", "intent_schema": {}}, {"id": "ok_act", "intent_schema": {}}]}, "mechanics_action_duplicate"),
        ({"actions": [{"id": "BadId", "intent_schema": {}}]}, "mechanics_action_id_invalid"),
        ({"actions": [{"id": "ok_act", "intent_schema": {}}], "hooks": ["derive"]}, "mechanics_actions_require_hooks"),
        ({"unautomated_notes": [{"summary": "s"}]}, "unautomated_notes_invalid"),
    ]
    for partial, code in cases:
        mech = deepcopy(starter_mechanics())
        mech.update(partial)
        errs = check_mechanics_shape(mech)
        assert code in [e["code"] for e in errs], (partial, errs)

    # A shape-invalid Plan with mechanics must never invoke cargo or product compilation.
    import tools.df_content.generate as gen_mod

    def _no_compile(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("compile_mechanics must not run on shape-invalid Plan")

    monkeypatch.setattr("tools.df_content.guest_build.compile_mechanics", _no_compile)
    bad_plan = _mech_plan()
    bad_plan["mechanics"]["entry"] = "../evil.wasm"
    b = build_package(bad_plan, tmp_path / "ws")
    assert b["ok"] is False and "mechanics_entry_invalid" in _codes(b)
    assert not (tmp_path / "ws" / "build").exists()
    assert check_plan_shape(bad_plan)  # non-empty


def test_mechanics_effect_matrix_precheck_blocks_unsupported_ops_without_compiling(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(
        "tools.df_content.guest_build.compile_mechanics",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("compile must not run for unsupported effect ops")),
    )
    plan = _mech_plan("clockwork-bad-op")
    # force_save is a known v1 binding op that is NOT enabled in the DND effect matrix.
    plan["mechanics"]["actions"][0]["effects"] = [{"op": "force_save", "target": "$target", "dc": 12}]
    b1 = build_package(plan, tmp_path / "ws1")
    assert b1["ok"] is False and b1["stage"] == "mechanics-effect-precheck"
    assert "mechanics_effect_unsupported" in _codes(b1)

    plan["mechanics"]["actions"][0]["effects"] = [{"op": "deal_damage", "target": "$target", "amount": 0}]
    b2 = build_package(plan, tmp_path / "ws2")
    assert b2["ok"] is False and "mechanics_effect_rejected" in _codes(b2)
    assert not (tmp_path / "ws1" / "build").exists()


def test_mechanics_toolchain_missing_gate_and_scanner(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Explicit nonexistent DF_CONTENT_CARGO makes find_cargo fail deterministically on every machine.
    monkeypatch.setenv("DF_CONTENT_CARGO", str(tmp_path / "no-such-cargo"))
    plan = _mech_plan("clockwork-no-rust")
    ws = tmp_path / "ws"
    b = build_package(plan, ws)
    assert b["ok"] is False and b["stage"] == "guest-compile" and b["published"] is False
    err = b["errors"][0]
    assert err["code"] == "guest_toolchain_missing" and "rustup target add wasm32-unknown-unknown" in err["message"]
    assert not (ws / "build").exists()

    doc = run_doctor(plan, ws)
    assert doc["ok"] is False and "guest_toolchain_missing" in _codes(doc)
    assert json.loads((ws / "doctor.json").read_text(encoding="utf-8"))["ok"] is False
    pkg = run_package(plan, ws)
    assert pkg["ok"] is False and _codes(pkg) == ["doctor_not_passed"]

    w = scan_guest_source("use std::fs; fn x() { println!(\"hi\"); std::fs::read(\"a\"); }")
    assert w and w[0]["code"] == "guest_forbidden_std_api"
    assert scan_guest_source("pub fn ok() -> i32 { 1 }") == []


def test_mechanics_manifest_fields_and_unautomated_notes_honesty() -> None:
    from src.plugin_host.mechanics_manifest import MECHANICS_CONTRIBUTION_FIELDS

    plan = _mech_plan("clockwork-manifest-check")
    fake_wasm = b"\x00asm\x01\x00\x00\x00-synthetic-render-bytes"
    manifest, files = render_package(plan, extra_files={"mechanics/spark_mechanics.wasm": fake_wasm})
    mitem = next(c for c in manifest["declared_contributions"] if c["kind"] == "mechanics")
    assert set(mitem) <= MECHANICS_CONTRIBUTION_FIELDS
    assert "actions" not in mitem and "intent_schema" not in mitem
    assert mitem["api_version"] == 1
    assert mitem["sha256"] == "sha256:" + hashlib.sha256(fake_wasm).hexdigest()
    assert manifest["permissions"] == ["mechanics.execute"]
    assert files["mechanics/spark_mechanics.wasm"] == fake_wasm

    readme = files["README.md"].decode("utf-8")
    assert "## GM manual adjudication notes" in readme
    assert "Narrative improvisation outside the declared action contract" in readme
    # Unautomated notes never become declared views bindings or fake action ids.
    assert "unautomated_notes" not in json.dumps(manifest)


def test_abi_rng_gate_and_scaffold_preserves_author_lib(tmp_path: Path) -> None:
    plan_no_rng = _mech_plan()
    plan_no_rng["mechanics"]["capabilities"] = []
    abi_no_rng = render_abi_rs(plan_no_rng["mechanics"])
    assert 'wasm_import_module = "df"' not in abi_no_rng and 'extern "C" {' not in abi_no_rng
    assert "rng capability not declared" in abi_no_rng

    abi_rng = render_abi_rs(plan_no_rng["mechanics"] | {"capabilities": ["rng"]})
    assert 'wasm_import_module = "df"' in abi_rng and "fn rng_i32" in abi_rng

    ws = tmp_path / "scaf"
    written = write_mechanics_scaffold(ws, plan_no_rng)
    assert "mechanics-src/src/lib.rs" in written
    lib_path = ws / "mechanics-src" / "src" / "lib.rs"
    lib_path.write_text(lib_path.read_text(encoding="utf-8") + "\n// author custom line\n", encoding="utf-8")
    abi_path = ws / "mechanics-src" / "src" / "abi.rs"
    abi_path.write_text("// hand tampered abi", encoding="utf-8")
    write_mechanics_scaffold(ws, plan_no_rng)
    assert "// author custom line" in lib_path.read_text(encoding="utf-8")
    assert "// hand tampered abi" not in abi_path.read_text(encoding="utf-8")


# ---- Real Rust compile + sandbox + WebAPI + DND combat E2E ---------------------


@requires_rust
def test_mechanics_rust_pipeline_full_sandbox_ingame_and_package(tmp_path: Path) -> None:
    pytest.importorskip("wasmtime")
    plan = _mech_plan("clockwork-rust-e2e")
    plan["entries"] = [{
        "kind": "item",
        "record": {"item_id": "clockwork_relay", "name": "Clockwork Relay", "category": "key_item", "description": "Synthetic relay widget."},
    }]
    plan_file = tmp_path / "mech.plan.json"
    ws = tmp_path / "ws"
    plan_file.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    rc_s, sc = _run_cli(["scaffold", str(plan_file), "--work-dir", str(ws)], tmp_path)
    assert rc_s == 0 and sc["ok"] is True
    lib_file = ws / "mechanics-src" / "src" / "lib.rs"
    assert lib_file.is_file() and (ws / "mechanics-src" / "src" / "abi.rs").is_file()
    author_tag = "// author custom marker line"
    lib_file.write_text(lib_file.read_text(encoding="utf-8") + "\n" + author_tag + "\n", encoding="utf-8")

    rc_pc, pc = _run_cli(["plan-check", str(plan_file)], tmp_path)
    assert rc_pc == 0 and pc["ok"] is True, pc.get("errors")
    assert pc["mechanics_build"]["sha256"].startswith("sha256:")

    rc_b, bd = _run_cli(["build", str(plan_file), "--work-dir", str(ws)], tmp_path)
    assert rc_b == 0 and bd["ok"] is True and bd["published"] is True, bd.get("errors")
    # build regenerates abi.rs inside isolated crate build dir and never overwrites author lib.rs
    assert author_tag in lib_file.read_text(encoding="utf-8")

    pkg_dir = Path(bd["package_dir"])
    wasm_file = pkg_dir / "mechanics" / "spark_mechanics.wasm"
    wasm_bytes = wasm_file.read_bytes()
    manifest = json.loads((pkg_dir / "plugin.json").read_text(encoding="utf-8"))
    mitem = next(c for c in manifest["declared_contributions"] if c["kind"] == "mechanics")
    assert mitem["sha256"] == "sha256:" + hashlib.sha256(wasm_bytes).hexdigest()
    assert manifest["permissions"] == ["mechanics.execute"]
    # Package tree contains ONLY package artifacts (no Rust sources, Cargo files, target cache or Plan).
    for forbidden in ("mechanics-src", "guest_build_crate", ".cargo-target", "Cargo.toml", "Cargo.lock", "content.plan.json", "target"):
        assert not (pkg_dir / forbidden).exists(), forbidden

    rc_d, doc = _run_cli(["doctor", str(plan_file), "--work-dir", str(ws)], tmp_path)
    assert rc_d == 0 and doc["ok"] is True, doc.get("errors")
    assert doc["smoke"]["ok"] is True and doc["smoke"]["mode"] == "mechanics_sandbox_and_archive"
    ms = doc["smoke"]["mechanics"]
    assert ms["ok"] is True
    assert set(ms["hooks_checked"]) == {"derive", "available_actions", "resolve", "on_event"}
    assert ms["unconfirmed_enable_refused"] is True
    assert ms["action_bar_mechanics_rows"] >= 1
    assert ms["actions"] and all(a["replay_safe"] for a in ms["actions"])

    rc_p, pk = _run_cli(["package", str(plan_file), "--work-dir", str(ws)], tmp_path)
    assert rc_p == 0 and pk["ok"] is True, pk
    arc = Path(pk["archive"]["path"])
    with zipfile.ZipFile(arc) as zf:
        names = zf.namelist()
        assert f"{plan['plugin']['id']}/mechanics/spark_mechanics.wasm" in names
        assert not any(n.endswith(("Cargo.toml", ".rs", "content.plan.json")) or "target/" in n or "src/" in n for n in names), names

    env = _cli_env(tmp_path)
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "validate_content_module.py"), str(arc), "--json"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=240,
    )
    v = json.loads(proc.stdout)
    assert proc.returncode == 0 and v["ok"] is True and v["errors"] == [], v

    # Standalone `smoke` CLI writes smoke_report.json with ok=True.
    rc_sm, sm_rep = _run_cli(["smoke", str(plan_file), "--work-dir", str(ws)], tmp_path)
    assert rc_sm == 0 and sm_rep["ok"] is True, sm_rep
    assert json.loads((ws / "smoke_report.json").read_text(encoding="utf-8"))["ok"] is True


@requires_rust
def test_mechanics_author_edit_recompiles_and_bad_lib_keeps_last_good_build(tmp_path: Path) -> None:
    pytest.importorskip("wasmtime")
    plan = _mech_plan("clockwork-inc-build")
    ws = tmp_path / "ws"
    b1 = build_package(plan, ws)
    assert b1["ok"] is True, b1.get("errors")
    sha1 = str(b1["mechanics_build"]["sha256"])
    wasm_path = Path(b1["package_dir"]) / "mechanics" / "spark_mechanics.wasm"
    assert hashlib.sha256(wasm_path.read_bytes()).hexdigest() == sha1.split(":", 1)[1]

    lib_file = ws / "mechanics-src" / "src" / "lib.rs"
    orig = lib_file.read_text(encoding="utf-8")
    assert "spark_charge" in orig and "1" in orig
    edited = orig.replace('{"spark_charge":1}', '{"spark_charge":7}')
    assert edited != orig
    lib_file.write_text(edited, encoding="utf-8")
    b2 = build_package(plan, ws)
    assert b2["ok"] is True, b2.get("errors")
    sha2 = str(b2["mechanics_build"]["sha256"])
    assert sha2 != sha1

    # Verify actual derive output changed in the real sandbox.
    from src.plugin_host.mechanics.runtime import execute_guest

    req = {
        "api_version": 1, "hook": "derive",
        "pack": {"id": plan["plugin"]["id"], "contribution": "spark-mechanics", "version": "1.0.0", "digest": sha2},
        "context": {"locale": "en", "round": 1, "turn_index": 0, "action_id": "", "actor": {"ref": "player:gm"}},
        "state": {"canonical": {}, "pack": {}}, "input": {"entity": "player:gm"},
    }
    r = execute_guest(wasm_path.read_bytes(), req, capabilities=(), expected_sha256=sha2)
    assert r.response["derived"]["spark_charge"] == 7

    # Broken Rust syntax must fail compilation and leave the last published package untouched.
    lib_file.write_text(edited + "\nfn completely_broken( { }\n", encoding="utf-8")
    b3 = build_package(plan, ws)
    assert b3["ok"] is False and b3["stage"] == "guest-compile" and _codes(b3) == ["guest_compile_failed"]
    sha_after = "sha256:" + hashlib.sha256(wasm_path.read_bytes()).hexdigest()
    assert sha_after == sha2


@requires_rust
def test_mechanics_negative_guest_float_and_invalid_effect_block_doctor_and_package(tmp_path: Path) -> None:
    pytest.importorskip("wasmtime")
    plan = _mech_plan("clockwork-negative-guest")
    ws = tmp_path / "ws"
    b1 = build_package(plan, ws)
    assert b1["ok"] is True
    lib_file = ws / "mechanics-src" / "src" / "lib.rs"
    orig = lib_file.read_text(encoding="utf-8")

    # Case 1: author handler tries to emit a float; abi.rs integer guard converts to guest error,
    # and real doctor + smoke reject it instead of shipping a broken guest.
    float_lib = orig.replace('{"derived": parse_static(r#"{"spark_charge":1}"#)}', '{"derived": {"ratio": 0.5}}')
    if float_lib == orig:
        # Match flexibly via direct function body replacement
        start = orig.index("pub fn on_derive(")
        end = orig.index("\n}\n", start) + 3
        float_lib = orig[:start] + 'pub fn on_derive(_req: &Value) -> Value {\n    json!({"derived": {"ratio": 0.5}})\n}\n' + orig[end:]
    lib_file.write_text(float_lib, encoding="utf-8")
    doc1 = run_doctor(plan, ws)
    assert doc1["ok"] is False and doc1["errors"], doc1
    assert doc1["smoke"]["ok"] is False and doc1["smoke"]["mechanics"]["ok"] is False
    assert json.loads((ws / "doctor.json").read_text(encoding="utf-8"))["ok"] is False
    pk1 = run_package(plan, ws)
    assert pk1["ok"] is False and "doctor_not_passed" in _codes(pk1)
    assert not (ws / "dist").exists() or not list((ws / "dist").glob("*.dfplugin"))

    # Case 2: resolve emits unsupported effect op (`grant_item` is not enabled in DND matrix).
    start = orig.index("fn resolve_flicker_jolt(")
    end = orig.index("\n}\n", start) + 3
    bad_op_body = (
        'fn resolve_flicker_jolt(_params: &Value, default_target: &str) -> Value {\n'
        '    json!({"effects": [{"op": "grant_item", "target": default_target, "item": "x"}], "state": []})\n'
        '}\n'
    )
    lib_file.write_text(orig[:start] + bad_op_body + orig[end:], encoding="utf-8")
    doc2 = run_doctor(plan, ws)
    assert doc2["ok"] is False, doc2
    codes2 = _codes(doc2)
    assert "mechanics_effect_unsupported" in codes2 or "mechanics_effect_rejected" in codes2, codes2
    pk2 = run_package(plan, ws)
    assert pk2["ok"] is False


@requires_rust
def test_mechanics_no_rng_capability_produces_zero_import_module(tmp_path: Path) -> None:
    wasmtime = pytest.importorskip("wasmtime")

    plan = _base_plan("clockwork-no-rng")
    plan["mechanics"] = {
        "contribution_id": "quiet-mechanics",
        "entry": "mechanics/quiet_mechanics.wasm",
        "hooks": ["derive", "available_actions"],
        "capabilities": [],
        "state_schema_version": 1,
        "derive_defaults": {"quiet_ready": 1},
    }
    ws = tmp_path / "ws"
    doc = run_doctor(plan, ws)
    assert doc["ok"] is True, doc.get("errors")
    assert set(doc["smoke"]["mechanics"]["hooks_checked"]) == {"derive", "available_actions"}
    wasm = (Path(doc["package_dir"]) / "mechanics" / "quiet_mechanics.wasm").read_bytes()
    cfg = wasmtime.Config()
    module = wasmtime.Module(wasmtime.Engine(cfg), wasm)
    imports = [(i.module, i.name) for i in module.imports]
    assert imports == [], imports
    pk = run_package(plan, ws)
    assert pk["ok"] is True, pk


def test_cargo_lock_pin_offline_flags_and_multi_file_staging(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import tools.df_content.guest_build as gb
    from tools.df_content.guest_template import render_cargo_toml

    assert 'version = "=1.0.157"' in render_cargo_toml()
    lock_bytes = (Path(gb.__file__).with_name("cargo_lock_template.txt")).read_bytes().replace(b"\r\n", b"\n")
    assert b'name = "serde_json"\nversion = "1.0.157"' in lock_bytes and b'checksum = "' in lock_bytes

    fake_cargo = tmp_path / "cargo-fake"
    fake_cargo.write_bytes(b"")
    monkeypatch.setattr(gb, "toolchain_status", lambda: (True, str(fake_cargo), "", ""))
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], **_kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append(list(cmd))
        tdir = Path(cmd[cmd.index("--target-dir") + 1]) / "wasm32-unknown-unknown" / "release"
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "df_guest.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(gb.subprocess, "run", fake_run)
    author = tmp_path / "author"
    (author / "src" / "sub").mkdir(parents=True)
    (author / "src" / "lib.rs").write_text("mod helper;\nmod sub;\n", encoding="utf-8")
    (author / "src" / "helper.rs").write_text("pub fn h() -> u8 { 1 }\n", encoding="utf-8")
    (author / "src" / "sub" / "deep.rs").write_text("pub fn d() -> u8 { 2 }\n", encoding="utf-8")
    (author / "src" / "abi.rs").write_text("AUTHOR_BAD_ABI = true;\n", encoding="utf-8")

    ws = tmp_path / "ws"
    comp = gb.compile_mechanics(_mech_plan(), ws, source_dir=author, offline=True)
    assert comp["ok"] and comp["offline"] is True, comp
    assert "--locked" in calls[-1] and "--offline" in calls[-1]
    crate = ws / "guest_build_crate"
    assert (crate / "Cargo.lock").read_bytes() == lock_bytes
    assert (crate / "src" / "helper.rs").is_file() and (crate / "src" / "sub" / "deep.rs").is_file()
    assert "AUTHOR_BAD_ABI" not in (crate / "src" / "abi.rs").read_text(encoding="utf-8")

    # Removed module is cleaned from build crate on rebuild; offline=None honours DF_CONTENT_CARGO_OFFLINE=1.
    (author / "src" / "helper.rs").unlink()
    monkeypatch.setenv("DF_CONTENT_CARGO_OFFLINE", "1")
    comp2 = gb.compile_mechanics(_mech_plan(), ws, source_dir=author)
    assert comp2["ok"] and comp2["offline"] is True and "--offline" in calls[-1]
    assert not (crate / "src" / "helper.rs").exists()

    monkeypatch.setenv("DF_CONTENT_CARGO_OFFLINE", "0")
    comp3 = gb.compile_mechanics(_mech_plan(), ws, source_dir=author)
    assert comp3["ok"] and comp3["offline"] is False and "--offline" not in calls[-1]


def test_non_mechanics_malformed_build_package_and_plan_check_skip_cli(tmp_path: Path) -> None:
    for bad in ({"plugin": "bad-string"}, {"plugin": {"id": "x"}}, {"plugin": {"id": "../../x"}, "entries": "bad"}, {"plugin": {"id": "ok"}, "custom_kinds": [1]}):
        res = build_package(bad, tmp_path / "bad-ws")
        assert res["ok"] is False and res["published"] is False and res["errors"]
        saved = json.loads((tmp_path / "bad-ws" / "build_report.json").read_text(encoding="utf-8"))
        assert saved["ok"] is False and Path(saved["package_dir"]).parent == tmp_path / "bad-ws" / "build"

    env = {**os.environ, "DF_CONTENT_CARGO": "Z:/definitely-missing-cargo.exe"}
    plan_path = tmp_path / "plan" / "content.plan.json"
    plan_path.parent.mkdir()
    plan_path.write_text(json.dumps(_mech_plan("skip-cargo-check")), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(CLI), "plan-check", str(plan_path), "--skip-guest-compile"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["stage"] == "static-only-guest-compile-skipped" and data["ok"] is True
    assert any(w.get("code") == "mechanics_compile_skipped" for w in data["warnings"])


@requires_rust
def test_mechanics_offline_multi_file_crate_and_cli_source_dir(tmp_path: Path) -> None:
    pytest.importorskip("wasmtime")
    from tools.df_content.guest_build import compile_mechanics

    plan = _mech_plan("offline-multi-t3")
    ws = tmp_path / "ws"
    write_mechanics_scaffold(ws, plan)
    src_dir = ws / "mechanics-src"
    eff_json = json.dumps(plan["mechanics"]["actions"][0]["effects"], separators=(",", ":"), sort_keys=True)
    (src_dir / "src" / "amounts.rs").write_text(
        f'pub fn effects() -> serde_json::Value {{ serde_json::from_str(r#"{eff_json}"#).unwrap() }}\n',
        encoding="utf-8",
    )
    lib_p = src_dir / "src" / "lib.rs"
    lib_txt = lib_p.read_text(encoding="utf-8")
    lines = [
        "    let effects = fill_target(&amounts::effects(), default_target);"
        if ln.strip().startswith("let effects = fill_target(&parse_static(") else ln
        for ln in lib_txt.splitlines()
    ]
    assert any("amounts::effects()" in ln for ln in lines)
    lib_txt = ("\n".join(lines) + "\n").replace("mod abi;", "mod abi;\nmod amounts;", 1)
    lib_p.write_text(lib_txt, encoding="utf-8")

    comp = compile_mechanics(plan, ws, offline=True)
    assert comp["ok"] and comp["offline"] is True, comp.get("errors")

    # build_package + full sandbox/game smoke with multi-file crate.
    b = build_package(plan, ws)
    assert b["ok"] is True and b["published"] is True, b.get("errors")

    # plan-check --source-dir must compile the author's lib.rs (scan warning proves custom source used),
    # and smoke --source-dir must accept and pass source_dir.
    custom_lib_dir = tmp_path / "custom_crate"
    (custom_lib_dir / "src").mkdir(parents=True)
    default_lib = lib_txt
    (custom_lib_dir / "src" / "lib.rs").write_text("// std::fs custom author marker\n" + default_lib, encoding="utf-8")
    (custom_lib_dir / "src" / "amounts.rs").write_text((src_dir / "src" / "amounts.rs").read_text(encoding="utf-8"), encoding="utf-8")
    plan_path = tmp_path / "plan_source_check.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    env = {**os.environ}
    env.pop("DF_CONTENT_CARGO_OFFLINE", None)
    pc = subprocess.run(
        [sys.executable, str(CLI), "plan-check", str(plan_path), "--source-dir", str(custom_lib_dir)],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=420,
    )
    assert pc.returncode == 0, pc.stderr
    pc_data = json.loads(pc.stdout)
    assert pc_data["ok"] is True, pc_data
    assert any(w.get("code") == "guest_forbidden_std_api" for w in pc_data["warnings"]), pc_data["warnings"]

    # smoke --source-dir: reuse author workspace src dir explicitly and verify smoke report ok.
    sm = subprocess.run(
        [sys.executable, str(CLI), "smoke", str(plan_path), "--work-dir", str(tmp_path / "smoke-ws"), "--source-dir", str(src_dir)],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=600,
    )
    assert sm.returncode == 0, sm.stderr or sm.stdout[-2000:]
    sm_data = json.loads(sm.stdout)
    assert sm_data["ok"] is True


def test_empty_mechanics_rejected_and_skip_compile_keeps_non_mechanics_checks(tmp_path: Path) -> None:
    from tools.df_content.guest_template import has_mechanics

    empty_plan = _base_plan("empty-mech")
    empty_plan["mechanics"] = {}
    assert has_mechanics(empty_plan) is True
    assert any(e["code"] == "mechanics_plan_empty" for e in check_mechanics_shape({}))
    assert any(e["code"] == "mechanics_plan_empty" for e in check_plan_shape(empty_plan))
    assert has_mechanics(_base_plan("no-mech")) is False
    assert has_mechanics({**_base_plan("null-mech"), "mechanics": None}) is False

    # Empty mechanics must fail doctor instead of bypassing WASM smoke.
    doc = run_doctor(empty_plan, tmp_path / "ws-empty")
    assert doc["ok"] is False
    assert "mechanics_plan_empty" in _codes(doc)

    # abi.rs uses unsigned_abs (safe for i64::MIN) and includes structured error on serialize failure.
    abi_src = render_abi_rs(starter_mechanics())
    assert "i.unsigned_abs()" in abi_src
    assert "i.abs()" not in abi_src
    assert '"error"' in abi_src and "serialize_failed" in abi_src

    # plan-check --skip-guest-compile still validates non-mechanics entries against product validators.
    bad_entry_plan = _mech_plan("skip-keeps-checks")
    bad_entry_plan["entries"] = [{"kind": "item", "record": {"item_id": "bad", "name": "Bad", "category": "not_a_real_category"}}]
    plan_path = tmp_path / "bad_entry.plan.json"
    plan_path.write_text(json.dumps(bad_entry_plan), encoding="utf-8")
    env = {**os.environ, "DF_CONTENT_CARGO": "Z:/definitely-missing-cargo.exe"}
    proc = subprocess.run(
        [sys.executable, str(CLI), "plan-check", str(plan_path), "--skip-guest-compile"],
        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc.returncode == 1
    data = json.loads(proc.stdout)
    assert data["ok"] is False and data["stage"] == "static-only-guest-compile-skipped"
    assert "ruleset_catalog_invalid" in _codes(data)
    assert any(w.get("code") == "mechanics_compile_skipped" for w in data["warnings"])

    # doctor CLI accepts --source-dir cleanly.
    doc_ws = tmp_path / "doc-ws"
    src_dir = tmp_path / "missing-src"
    proc_d = subprocess.run(
        [sys.executable, str(CLI), "doctor", str(plan_path), "--work-dir", str(doc_ws), "--source-dir", str(src_dir)],
        cwd=str(ROOT), env={**env, "PYTHONIOENCODING": "gbk"},
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert proc_d.returncode == 1
    d_data = json.loads(proc_d.stdout)
    assert d_data["ok"] is False and d_data["errors"]
