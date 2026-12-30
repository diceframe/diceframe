"""Rust WASM compilation and real sandbox smoke for df_content mechanics (T3).

Never writes ``target/`` or Rust sources into the package tree: crates build in a
dedicated workspace folder and only the final ``.wasm`` bytes enter package files.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import dataclasses
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from typing import Any, Mapping
import uuid
import zipfile

from tools.df_content.guest_template import MAX_WASM_BYTES, normalize_mechanics, render_abi_rs, render_cargo_toml, render_default_lib_rs

FORBIDDEN_STD_PATTERNS = ("std::fs", "std::net", "std::process", "std::env::", "std::time::", "println!", "eprintln!", "include_str!", "include_bytes!")


def _issue(code: str, path: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"code": code, "path": path, "message": message, **extra}


def find_cargo() -> str | None:
    explicit = os.environ.get("DF_CONTENT_CARGO", "").strip()
    candidates: list[Path] = []
    if explicit:
        p = Path(explicit)
        # Never call Path.resolve() on rustup proxy hardlinks: argv[0] must stay cargo(.exe).
        return os.path.abspath(str(p)) if p.is_file() else None
    found = shutil.which("cargo")
    if found:
        return os.path.abspath(found)
    cargo_home = os.environ.get("CARGO_HOME", "").strip()
    names = ("cargo.exe", "cargo") if os.name == "nt" else ("cargo",)
    for base in ([Path(cargo_home)] if cargo_home else []) + [Path.home() / ".cargo"]:
        for name in names:
            candidates.append(base / "bin" / name)
    for c in candidates:
        if c.is_file():
            return os.path.abspath(str(c))
    return None


def _cargo_env(cargo_bin: str) -> dict[str, str]:
    env = os.environ.copy()
    cargo_dir = str(Path(cargo_bin).parent)
    env["PATH"] = cargo_dir + os.pathsep + env.get("PATH", "")
    env["CARGO_TERM_COLOR"] = "never"
    if not env.get("CARGO_HOME"):
        inferred_home = str(Path(cargo_bin).parent.parent)
        if (Path(inferred_home) / "bin").is_dir():
            env["CARGO_HOME"] = inferred_home
    return env


def toolchain_status() -> tuple[bool, str, str, str]:
    cargo_bin = find_cargo()
    hint = "Install Rust from https://rustup.rs and run: rustup target add wasm32-unknown-unknown (or set DF_CONTENT_CARGO)."
    if not cargo_bin:
        return False, "", "guest_toolchain_missing", f"cargo not found. {hint}"
    env = _cargo_env(cargo_bin)
    try:
        proc = subprocess.run(
            [cargo_bin, "--version"], capture_output=True, text=True, encoding="utf-8", timeout=30, env=env,
        )
        if proc.returncode != 0:
            return False, cargo_bin, "guest_toolchain_missing", f"cargo failed to run: {(proc.stderr or proc.stdout).strip()[:200]}. {hint}"
        rustc_bin = str(Path(cargo_bin).with_name("rustc.exe" if os.name == "nt" else "rustc"))
        if not Path(rustc_bin).is_file():
            rustc_bin = shutil.which("rustc", path=env.get("PATH")) or ""
        if not rustc_bin:
            return False, cargo_bin, "guest_toolchain_missing", f"rustc proxy not found next to cargo. {hint}"
        tlib = subprocess.run(
            [rustc_bin, "--print", "target-libdir", "--target", "wasm32-unknown-unknown"],
            capture_output=True, text=True, encoding="utf-8", timeout=30, env=env,
        )
        libdir = Path(tlib.stdout.strip()) if tlib.returncode == 0 and tlib.stdout.strip() else None
        if libdir is None or not libdir.is_dir() or not any(libdir.glob("libcore*.rlib")):
            return False, cargo_bin, "guest_toolchain_missing", f"Rust target wasm32-unknown-unknown is not installed. {hint}"
    except (OSError, subprocess.SubprocessError) as exc:
        return False, cargo_bin, "guest_toolchain_missing", f"toolchain probe failed: {exc}. {hint}"
    return True, cargo_bin, "", ""


def scan_guest_source(lib_rs: str) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    found = sorted({pat for pat in FORBIDDEN_STD_PATTERNS if pat in lib_rs})
    if found:
        warnings.append(_issue("guest_forbidden_std_api", "mechanics-src/src/lib.rs", f"source references non-sandbox std APIs/macros (sandbox imports will still be rejected by host): {', '.join(found)}"))
    return warnings


def _stage_author_sources(src_root: Path, dst_src: Path) -> tuple[str, str]:
    """Copy author .rs modules (multi-file crate) and return `(error, combined_text)`."""
    root_res = src_root.resolve()
    files = sorted(p for p in src_root.rglob("*.rs") if p.is_file() or p.is_symlink())
    bad = next((f for f in files if f.is_symlink() or not f.resolve().is_relative_to(root_res) or f.stat().st_size > 1024 * 1024), None)
    if bad is not None:
        return f"author Rust source is a symlink or larger than 1 MiB: {bad}", ""
    texts = [f.read_text(encoding="utf-8") for f in files]
    for f, text in zip(files, texts):
        rel = f.relative_to(src_root)
        if rel.as_posix() != "abi.rs":
            out = dst_src / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8", newline="\n")
    return "", "\n".join(texts)


def compile_mechanics(
    plan: Mapping[str, Any], work_dir: Path | None, *,
    source_dir: Path | None = None, timeout_s: int = 420, offline: bool | None = None,
) -> dict[str, Any]:
    """Compile the Rust guest and return `{ok, wasm_bytes, entry, sha256, warnings, errors}`."""
    mech = normalize_mechanics(plan)
    entry = mech["entry"]
    ok_tc, cargo_bin, tc_code, tc_hint = toolchain_status()
    if not ok_tc:
        return {"ok": False, "errors": [_issue(tc_code, "mechanics", tc_hint)], "warnings": [], "entry": entry}
    use_offline = offline if offline is not None else os.environ.get("DF_CONTENT_CARGO_OFFLINE", "").strip().lower() in ("1", "true", "yes")
    src_root: Path | None = None
    lib_text = ""
    if source_dir is not None:
        if source_dir.is_symlink() or not source_dir.is_dir():
            return {"ok": False, "errors": [_issue("mechanics_source_invalid", str(source_dir), "source_dir must be an existing non-symlink directory")], "warnings": [], "entry": entry}
        src_root = source_dir / "src" if (source_dir / "src" / "lib.rs").is_file() else source_dir
        lib_src = src_root / "lib.rs"
        if not lib_src.is_file() or lib_src.is_symlink() or lib_src.stat().st_size > 1024 * 1024:
            return {"ok": False, "errors": [_issue("mechanics_source_invalid", str(lib_src), "author lib.rs missing, symlink, or larger than 1 MiB")], "warnings": [], "entry": entry}
    elif work_dir is not None and (work_dir / "mechanics-src" / "src" / "lib.rs").is_file():
        ws_lib = work_dir / "mechanics-src" / "src" / "lib.rs"
        if ws_lib.is_symlink() or ws_lib.stat().st_size > 1024 * 1024:
            return {"ok": False, "errors": [_issue("mechanics_source_invalid", str(ws_lib), "workspace lib.rs symlink or larger than 1 MiB")], "warnings": [], "entry": entry}
        src_root = ws_lib.parent
    else:
        lib_text = render_default_lib_rs(mech)
        if work_dir is not None:
            from tools.df_content.guest_template import write_mechanics_scaffold
            write_mechanics_scaffold(work_dir, plan)
    crate_dir = (work_dir / "guest_build_crate") if work_dir is not None else Path(tempfile.mkdtemp(prefix="dfc-guest-crate-"))
    target_dir = (work_dir / ".cargo-target") if work_dir is not None else Path(tempfile.mkdtemp(prefix="dfc-guest-target-"))
    try:
        shutil.rmtree(crate_dir / "src", ignore_errors=True)
        (crate_dir / "src").mkdir(parents=True)
        if src_root is not None:
            src_err, lib_text = _stage_author_sources(src_root, crate_dir / "src")
            if src_err:
                return {"ok": False, "errors": [_issue("mechanics_source_invalid", str(src_root), src_err)], "warnings": [], "entry": entry}
        else:
            (crate_dir / "src" / "lib.rs").write_text(lib_text, encoding="utf-8", newline="\n")
        scan_warnings = scan_guest_source(lib_text)
        (crate_dir / "Cargo.toml").write_text(render_cargo_toml(), encoding="utf-8", newline="\n")
        (crate_dir / "Cargo.lock").write_bytes(Path(__file__).with_name("cargo_lock_template.txt").read_bytes().replace(b"\r\n", b"\n"))
        (crate_dir / "src" / "abi.rs").write_text(render_abi_rs(mech), encoding="utf-8", newline="\n")
        cmd = [cargo_bin, "build", "--release", "--locked", "--target", "wasm32-unknown-unknown", "--target-dir", str(target_dir.resolve())] + (["--offline"] if use_offline else [])
        started = time.monotonic()
        try:
            proc = subprocess.run(cmd, cwd=str(crate_dir), env=_cargo_env(cargo_bin), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout_s)
        except subprocess.TimeoutExpired:
            return {"ok": False, "errors": [_issue("guest_compile_failed", "mechanics", f"cargo build timed out after {timeout_s}s")], "warnings": scan_warnings, "entry": entry}
        if proc.returncode != 0:
            hint = " (offline mode: warm cache once online or unset DF_CONTENT_CARGO_OFFLINE)" if use_offline else ""
            stderr_tail = (proc.stderr or proc.stdout or "").strip()[-2500:]
            return {"ok": False, "errors": [_issue("guest_compile_failed", "mechanics", f"cargo build failed (exit {proc.returncode}){hint}: {stderr_tail}")], "warnings": scan_warnings, "entry": entry}
        wasm_path = target_dir / "wasm32-unknown-unknown" / "release" / "df_guest.wasm"
        data = wasm_path.read_bytes() if wasm_path.is_file() else b""
        if len(data) > MAX_WASM_BYTES:
            return {"ok": False, "errors": [_issue("guest_module_too_large", entry, f"compiled wasm {len(data)} > {MAX_WASM_BYTES} bytes")], "warnings": scan_warnings, "entry": entry}
        if not data:
            return {"ok": False, "errors": [_issue("guest_compile_failed", entry, "expected cdylib artifact df_guest.wasm missing or empty")], "warnings": scan_warnings, "entry": entry}
        return {"ok": True, "wasm_bytes": data, "entry": entry, "sha256": "sha256:" + hashlib.sha256(data).hexdigest(), "size_bytes": len(data),
                "warnings": scan_warnings, "errors": [], "offline": use_offline, "compile_elapsed_ms": round((time.monotonic() - started) * 1000.0, 1)}
    finally:
        for p in ((crate_dir, target_dir) if work_dir is None else ()):
            shutil.rmtree(p, ignore_errors=True)


def validate_declarative_effects(plan: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Validate Plan static effect templates against bound runtime EffectMatrix (no fake ops)."""
    mech = plan.get("mechanics")
    if not isinstance(mech, Mapping):
        return []
    rt_id = str((plan.get("ruleset") or {}).get("runtime_id") or "core:dnd2024")
    if rt_id != "core:dnd2024":
        return []  # Other runtimes: op legality is enforced by their EffectMatrix in sandbox smoke.
    from src.rulesets.dnd2024.mechanics_effects import DND2024_EFFECT_MATRIX

    errors: list[dict[str, Any]] = []
    for idx, action in enumerate(mech.get("actions") or []):
        if not isinstance(action, Mapping):
            continue
        for eidx, eff in enumerate(action.get("effects") or []):
            epath = f"$.mechanics.actions[{idx}].effects[{eidx}]"
            if not isinstance(eff, Mapping):
                errors.append(_issue("mechanics_effect_rejected", epath, "effect template must be an object"))
                continue
            op = eff.get("op")
            if not isinstance(op, str) or not DND2024_EFFECT_MATRIX.supports(op):
                errors.append(_issue("mechanics_effect_unsupported", f"{epath}.op", f"effect op {op!r} is not enabled by runtime EffectMatrix (enabled: {', '.join(DND2024_EFFECT_MATRIX.enabled_ops)})"))
                continue
            cand = {**dict(eff), "target": "player:smoke_template_check"}
            try:
                DND2024_EFFECT_MATRIX.validators[op](cand)
            except ValueError as exc:
                errors.append(_issue("mechanics_effect_rejected", epath, f"effect template rejected by {op} validator: {exc}"))
    return errors


def _subst_placeholders(value: Any, env_map: Mapping[str, str]) -> Any:
    if isinstance(value, str) and value in env_map:
        return env_map[value]
    if isinstance(value, list):
        return [_subst_placeholders(v, env_map) for v in value]
    return {k: _subst_placeholders(v, env_map) for k, v in value.items()} if isinstance(value, Mapping) else deepcopy(value)


def _default_action_params(schema: Mapping[str, Any], params: Mapping[str, Any], env_map: Mapping[str, str]) -> tuple[dict[str, Any], list[str]]:
    out = dict(_subst_placeholders(dict(params), env_map))
    auto: list[str] = []
    raw_props = schema.get("properties")
    props: Mapping[str, Any] = raw_props if isinstance(raw_props, Mapping) else {}
    for req in schema.get("required") or []:
        if req in out or not isinstance(req, str):
            continue
        raw_ps = props.get(req)
        pschema: Mapping[str, Any] = raw_ps if isinstance(raw_ps, Mapping) else {}
        if req == "target" and pschema.get("type") == "string" and env_map.get("$enemy"):
            out[req] = env_map["$enemy"]
            auto.append(req)
    return out, auto


def _make_zip_bytes(pkg_dir: Path, pid: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(pkg_dir.rglob("*")):
            if path.is_symlink():
                raise ValueError(f"symlink in package directory refused: {path}")
            if path.is_file():
                zf.writestr(f"{pid}/{path.relative_to(pkg_dir).as_posix()}", path.read_bytes())
    return buf.getvalue()


def _run_coro_isolated(coro: Any, timeout_s: float) -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(asyncio.run, coro)
        return fut.result(timeout=timeout_s)


def run_mechanics_smoke(plan: Mapping[str, Any], pkg_dir: Path, *, work_root: Path | None = None) -> dict[str, Any]:
    """Real sandbox + WebAPI install/enable + DND action_bar/intent smoke for built package."""
    try:
        return _run_coro_isolated(_mechanics_smoke_async(plan, Path(pkg_dir), work_root), timeout_s=240)
    except Exception as exc:
        code = getattr(exc, "code", "") or "mechanics_smoke_failed"
        return {
            "ok": False, "mode": "mechanics_sandbox_ingame",
            "errors": [_issue(code, "mechanics", f"{type(exc).__name__}: {exc}")], "hooks_checked": [], "actions": [],
        }


async def _mechanics_smoke_async(plan: Mapping[str, Any], pkg_dir: Path, work_root: Path | None) -> dict[str, Any]:
    from src.engine.game_instance import GameInstance, GameRegistry, GameState
    from src.engine.modules import ruleset_runtime
    from src.lorebook.store import LorebookStore
    from src.plugin_host.host import PluginHost
    from src.plugin_host.mechanics.diagnostics import MechanicsRuntimeError
    from src.plugin_host.mechanics.limits import MechanicsCallLimits
    from src.plugin_host.mechanics.rng import seeded_rng_supplier
    from src.plugin_host.mechanics.runtime import verify_guest_digest, wasmtime_available
    from src.plugin_host.mechanics.transaction import MechanicsActionContext, MechanicsContribution, run_mechanics_action, run_mechanics_readonly
    from src.rules.loader import RuleBundleLoader
    from src.rules.rule_system import RuleSystem
    from src.rulesets.builtin import build_default_ruleset_registry
    from src.rulesets.dnd2024.content.encounter import expand_encounter_enemies
    from src.webui.api import WebAPI

    manifest = json.loads((pkg_dir / "plugin.json").read_text(encoding="utf-8"))
    pid = str(manifest["id"])
    entry_item = next((c for c in manifest.get("declared_contributions") or [] if isinstance(c, Mapping) and c.get("kind") == "mechanics"), None)
    if entry_item is None:
        return {"ok": False, "mode": "mechanics_sandbox_ingame", "errors": [_issue("mechanics_entry_missing", "plugin.json", "built manifest has no mechanics contribution")], "hooks_checked": [], "actions": []}
    if not wasmtime_available():
        return {"ok": False, "mode": "mechanics_sandbox_ingame", "errors": [_issue("mechanics_host_unavailable", "mechanics", "wasmtime optional dependency is required to run sandbox smoke")], "hooks_checked": [], "actions": []}

    entry_rel = str(entry_item["entry"])
    wasm_path = pkg_dir / Path(*entry_rel.split("/"))
    if not wasm_path.is_file():
        return {"ok": False, "mode": "mechanics_sandbox_ingame", "errors": [_issue("mechanics_entry_missing", entry_rel, "built wasm entry missing on disk")], "hooks_checked": [], "actions": []}
    wasm = wasm_path.read_bytes()
    errors: list[dict[str, Any]] = []
    try:
        verify_guest_digest(wasm, str(entry_item["sha256"]))
    except MechanicsRuntimeError as exc:
        return {"ok": False, "mode": "mechanics_sandbox_ingame", "errors": [_issue(exc.code, entry_rel, str(exc))], "hooks_checked": [], "actions": []}

    repo_root = Path(__file__).resolve().parents[2]
    hooks_declared = list(entry_item.get("hooks") or [])
    caps = tuple(entry_item.get("capabilities") or [])
    mech_plan = normalize_mechanics(plan)
    contrib = MechanicsContribution(
        plugin_id=pid, contribution_id=str(entry_item["contribution_id"]), version=str(manifest.get("version") or "1.0.0"),
        digest=str(entry_item["sha256"]), capabilities=caps, state_schema_version=int(entry_item.get("state_schema_version") or 1),
        limits=MechanicsCallLimits(**dict(entry_item["limits"])) if entry_item.get("limits") else None,
    )
    payload = _make_zip_bytes(pkg_dir, pid)
    hooks_checked: list[str] = []
    action_records: list[dict[str, Any]] = []
    root_tmp = Path(tempfile.mkdtemp(prefix="dfc-mech-smoke-", dir=str(work_root) if work_root else None))
    lorebook = None
    try:
        rules_dir, worlds_dir, adv_dir = root_tmp / "rules", root_tmp / "worlds", root_tmp / "adventures"
        for d in (rules_dir, worlds_dir, adv_dir):
            d.mkdir(parents=True, exist_ok=True)
        lorebook = LorebookStore(root_tmp / "lorebook.db")
        lorebook.open()
        host = PluginHost(plugins_dir=root_tmp / "plugin-packages", data_dir=root_tmp / "plugins")
        api = WebAPI(
            registry=GameRegistry(root_tmp / "saves"), lorebook=lorebook, memory=None, rules_dir=rules_dir,
            handler=None, llm_client=None, worlds_dir=worlds_dir, adventures_dir=adv_dir, plugin_host=host,
            ruleset_registry=build_default_ruleset_registry(), config_state={}, save_config=lambda: None,
        )
        api.attach_package_hooks(host)
        pv = api.preview_module_import(payload)
        if pv.get("blockers"):
            return {"ok": False, "mode": "mechanics_sandbox_ingame", "errors": [_issue("mechanics_preview_blocked", "preview_module_import", f"product preview blockers: {pv.get('blockers')}")], "hooks_checked": [], "actions": []}
        imp = await api.import_module(payload)
        if imp.get("ok", True) is False:
            return {"ok": False, "mode": "mechanics_sandbox_ingame", "errors": [_issue("mechanics_import_failed", "import_module", f"{imp.get('error') or imp.get('code')}")], "hooks_checked": [], "actions": []}
        en_no = await api.update_plugin_config(pid, {"enabled": True})
        unconfirmed_blocked = en_no.get("ok") is not True
        if not unconfirmed_blocked:
            errors.append(_issue("mechanics_confirmation_gate_failed", pid, "sandbox pack enabled without confirm_sandbox=true"))
        en = await api.update_plugin_config(pid, {"enabled": True, "confirm_sandbox": True})
        if en.get("ok") is not True:
            errors.append(_issue("mechanics_enable_failed", pid, f"sandbox enable with confirmation failed: {en.get('error_code') or en.get('code') or en.get('error')}"))

        dnd_rt = api._ruleset_registry.get("core:dnd2024")
        rule = RuleSystem(RuleBundleLoader().load_rule(repo_root / "templates" / "rules", "dnd2024_srd", "en"))
        api._ruleset_gameplay_dependencies = dataclasses.replace(api._ruleset_gameplay_dependencies, load_rule_for_game=lambda inst: rule)
        instance = GameInstance(game_key=("web", f"dfc-smoke-{uuid.uuid4().hex[:8]}", "bot"), rule_id="dnd2024_srd", gm_uid="gm", language="en")
        preset = next(it for it in dnd_rt.builder_choices(None, {"locale": "en"})["quick_presets"] if it["id"] == "relentless_vanguard")
        sheet_gm = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Arden"})
        sheet_p1 = dnd_rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Bryn"})
        instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet_gm}
        instance.players["p1"] = {"character_name": "Bryn", "character_sheet": sheet_p1}
        instance.bind_ruleset_runtime(sheet_gm["rule_binding"])
        instance.state = GameState.ACTIVE_ACTION
        api._reg.register(instance)
        gk = "|".join(instance.game_key)

        started = await api.ruleset_submit_intent(gk, "gm", True, {
            "type": "combat.start", "intent_id": "dfc-smoke-combat-start", "expected_version": 0,
            "submitted_by": "gm", "mode": "sandbox",
            "enemies": [dict(e, id=f"smoke_target_{i}") for i, e in enumerate(expand_encounter_enemies(dnd_rt.content_catalog(instance), [{"ref": "monster:baboon"}, {"ref": "monster:baboon"}], default_source="core:srd"), start=1)],
            "player_positions": {"gm": 0, "p1": 5},
        })
        if started.get("ok") is not True:
            errors.append(_issue("mechanics_smoke_combat_failed", "combat.start", f"synthetic combat failed to start: {started.get('code') or started.get('error_code')}"))
            return {"ok": False, "mode": "mechanics_sandbox_ingame", "errors": errors, "hooks_checked": hooks_checked, "actions": action_records}
        combat = ruleset_runtime.state(instance)["combat"]
        enemies_dict = combat.get("enemies") or {}
        first_enemy = f"enemy:{sorted(enemies_dict)[0]}" if enemies_dict else "player:gm"
        binding = api._ruleset_gameplay_dependencies.mechanics_binding("core:dnd2024")
        req_id, is_gm, subject_ref = "gm", True, "player:gm"
        for cand_r, cand_g in (("gm", False), ("p1", False), ("gm", True)):
            adm = binding.admit_action(instance, requester_id=cand_r, requester_is_gm=cand_g)
            if not adm.error_code and adm.actor_ref:
                req_id, is_gm, subject_ref = cand_r, cand_g, str(adm.actor_ref)
                break
        round_no = int(combat.get("round") or 1)
        ctx_base = {"subject_ref": subject_ref, "viewer_is_gm": True, "round_index": round_no, "turn_index": int(combat.get("turn_index") or 0)}

        def ent_res() -> Any:
            return binding.entity_resolver(instance, actor_ref=subject_ref, viewer_is_gm=True) if binding else None

        if "derive" in hooks_declared:
            modules_before = deepcopy(getattr(instance, "modules", {}))
            try:
                d_out = run_mechanics_readonly(
                    instance, contrib, wasm, hook="derive", context=MechanicsActionContext(**ctx_base, action_id=""),
                    input_payload={"entity": subject_ref}, rng_supplier=seeded_rng_supplier("dfc-smoke-seed", "derive"), entity_resolver=ent_res(),
                )
                if getattr(instance, "modules", {}) != modules_before:
                    errors.append(_issue("mechanics_readonly_mutated_state", "derive", "read-only derive hook mutated instance modules state"))
                hooks_checked.append("derive")
            except MechanicsRuntimeError as exc:
                errors.append(_issue(exc.code, "derive", f"sandbox derive failed: {exc}"))

        offered: list[dict[str, Any]] = []
        if "available_actions" in hooks_declared:
            modules_before = deepcopy(getattr(instance, "modules", {}))
            try:
                a_out = run_mechanics_readonly(
                    instance, contrib, wasm, hook="available_actions", context=MechanicsActionContext(**ctx_base, action_id=""),
                    input_payload={"scope": "actor"}, rng_supplier=seeded_rng_supplier("dfc-smoke-seed", "available_actions"), entity_resolver=ent_res(),
                )
                offered = [dict(a) for a in (a_out.response.get("actions") or []) if isinstance(a, Mapping)]
                if getattr(instance, "modules", {}) != modules_before:
                    errors.append(_issue("mechanics_readonly_mutated_state", "available_actions", "read-only available_actions mutated instance modules state"))
                hooks_checked.append("available_actions")
            except MechanicsRuntimeError as exc:
                errors.append(_issue(exc.code, "available_actions", f"sandbox available_actions failed: {exc}"))
            offered_short = {str(a.get("id")) for a in offered}
            for a in mech_plan["actions"]:
                if str(a["id"]) not in offered_short:
                    errors.append(_issue("mechanics_action_not_offered", "mechanics.actions", f"Plan action {a['id']!r} is not returned by guest available_actions in smoke state"))

        bar_rows: list[dict[str, Any]] = []
        if offered and "available_actions" in hooks_declared:
            bar = await api.game_views(gk, req_id, is_gm, surface="action_bar", language="en")
            if bar.get("ok") is not True:
                errors.append(_issue("mechanics_action_bar_failed", "action_bar", f"game_views action_bar failed: {bar.get('code') or bar.get('error_code')}"))
            else:
                bar_rows = [dict(r) for r in (bar.get("surfaces") or []) if isinstance(r, Mapping) and (r.get("target") or {}).get("kind") == "mechanics"]
                if not bar_rows:
                    errors.append(_issue("mechanics_action_bar_missing", "action_bar", "offered mechanics actions did not project onto action_bar surface"))

        if "resolve" in hooks_declared:
            env_map = {"$enemy": first_enemy, "$subject": subject_ref, "$player": "player:gm"}
            to_run: list[tuple[str, Mapping[str, Any], Mapping[str, Any]]] = []
            ns = f"module:{pid}:{entry_item['contribution_id']}"
            errors_before_resolve = len(errors)
            if mech_plan["actions"]:
                for a in mech_plan["actions"]:
                    sch_a, sp_a = a.get("intent_schema"), a.get("smoke_params")
                    to_run.append((str(a["id"]), sch_a if isinstance(sch_a, Mapping) else {}, sp_a if isinstance(sp_a, Mapping) else {}))
            else:
                for off in offered:
                    raw_sch = off.get("intent_schema")
                    sch: Mapping[str, Any] = raw_sch if isinstance(raw_sch, Mapping) else {}
                    if not (sch.get("required") or []):
                        to_run.append((str(off.get("id")), sch, {}))
            for short_id, schema, raw_params in to_run:
                params, auto_fields = _default_action_params(schema, raw_params, env_map)
                body = {"type": "mechanics.action", "action": f"{ns}.{short_id}", "action_id": f"dfc-smoke-{short_id}-{uuid.uuid4().hex[:8]}", "params": params}
                res = await api.ruleset_submit_intent(gk, req_id, is_gm, body)
                if res.get("ok") is not True:
                    raw_code = res.get("code") or res.get("error_code")
                    code = str(raw_code) if isinstance(raw_code, str) and raw_code else "mechanics_smoke_intent_failed"
                    errors.append(_issue(code, f"{ns}.{short_id}", f"ruleset_submit_intent rejected action: {res.get('error') or res.get('message') or raw_code}"))
                    continue
                hp_mid = {k: (v or {}).get("hp") for k, v in ((ruleset_runtime.state(instance).get("combat") or {}).get("enemies") or {}).items()}
                replay = await api.ruleset_submit_intent(gk, req_id, is_gm, body)
                hp_after = {k: (v or {}).get("hp") for k, v in ((ruleset_runtime.state(instance).get("combat") or {}).get("enemies") or {}).items()}
                if replay.get("ok") is not True or hp_mid != hp_after:
                    errors.append(_issue("mechanics_smoke_replay_unsafe", f"{ns}.{short_id}", f"idempotent replay changed state or failed: ok={replay.get('ok')}"))
                    continue
                action_records.append({"action": f"{ns}.{short_id}", "params": params, "params_auto_filled": auto_fields, "ok": True, "replay_safe": True})
            offered_full = {f"{ns}.{a.get('id')}" for a in offered}
            probe = next((c for c in ("unoffered_probe", "unoffered_probe_2", "unoffered_probe_3") if f"{ns}.{c}" not in offered_full), None)
            if probe:
                bad = await api.ruleset_submit_intent(gk, req_id, is_gm, {"type": "mechanics.action", "action": f"{ns}.{probe}", "action_id": f"dfc-smoke-bad-{uuid.uuid4().hex[:6]}", "params": {}})
                if bad.get("ok") is True:
                    errors.append(_issue("mechanics_smoke_unoffered_accepted", f"{ns}.{probe}", "host accepted an action not offered by the contribution"))
            if to_run and len(errors) == errors_before_resolve:
                hooks_checked.append("resolve")

        if "on_event" in hooks_declared and not errors:
            try:
                run_mechanics_action(
                    instance, contrib, wasm, hook="on_event",
                    context=MechanicsActionContext(**ctx_base, action_id=f"dfc-smoke-evt-{uuid.uuid4().hex[:8]}"),
                    input_payload={"event": {"type": "turn_started", "payload": {"actor": subject_ref, "round": round_no, "turn_index": 0}}},
                    matrix=binding.matrix(), target_resolver=binding.target_resolver(instance, actor_ref=subject_ref, viewer_is_gm=True),
                    effect_applier=binding.effect_applier(), entity_resolver=ent_res(),
                    rng_supplier=seeded_rng_supplier("dfc-smoke-seed", "on_event"), rng_scope_key=f"{pid}:{entry_item['contribution_id']}:smoke",
                )
                hooks_checked.append("on_event")
            except MechanicsRuntimeError as exc:
                errors.append(_issue(exc.code, "on_event", f"sandbox on_event failed: {exc}"))

        return {
            "ok": not errors, "mode": "mechanics_sandbox_ingame", "errors": errors,
            "hooks_declared": hooks_declared, "hooks_checked": hooks_checked,
            "offer_count": len(offered), "action_bar_mechanics_rows": len(bar_rows),
            "unconfirmed_enable_refused": unconfirmed_blocked, "actions": action_records,
            "wasm_size_bytes": len(wasm),
        }
    finally:
        if lorebook is not None:
            try:
                lorebook.close()
            except Exception:
                pass
        shutil.rmtree(root_tmp, ignore_errors=True)
