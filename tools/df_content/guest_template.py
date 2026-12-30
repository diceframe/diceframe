"""Pure-stdlib Plan mechanics shape rules and Rust cdylib guest templates (T3).

Imported by ``plan_schema`` during structural preflight, so this module must keep
zero ``src/`` imports, zero third-party imports, and zero import-time disk I/O.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping
import re

MECHANICS_HOOKS = frozenset({"derive", "available_actions", "resolve", "on_event"})
MECHANICS_CAPABILITIES = frozenset({"rng", "state"})
MECHANICS_LIMIT_KEYS = frozenset({"fuel_per_call", "timeout_ms"})
MECHANICS_PLAN_KEYS = frozenset({
    "contribution_id", "entry", "hooks", "capabilities", "state_schema_version",
    "limits", "actions", "derive_defaults", "unautomated_notes",
})
MECHANICS_ACTION_KEYS = frozenset({"id", "intent_schema", "effects", "smoke_params"})
UNAUTOMATED_NOTE_KEYS = frozenset({"summary", "gm_guidance"})
ACTION_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
CONTRIB_ID_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
DERIVE_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
MAX_WASM_BYTES = 4 * 1024 * 1024
FUTURE_MECHANICS_ERROR = "t1_feature_not_supported"


def _err(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


def _is_int(v: Any) -> bool:
    return type(v) is int


def _has_float_or_bad_number(value: Any, depth: int = 0) -> bool:
    if depth > 24:
        return True
    if isinstance(value, bool) or value is None or isinstance(value, (str, int)):
        return False
    if isinstance(value, float):
        return True
    if isinstance(value, Mapping):
        return any(not isinstance(k, str) or _has_float_or_bad_number(v, depth + 1) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_float_or_bad_number(v, depth + 1) for v in value)
    return True


def _valid_entry_path(raw: Any) -> bool:
    if not isinstance(raw, str) or not raw.strip():
        return False
    norm = raw.strip().replace("\\", "/")
    if "\\" in raw or norm.startswith("/") or ".." in norm.split("/") or ":" in norm:
        return False
    parts = norm.split("/")
    return len(parts) >= 2 and parts[0] == "mechanics" and all(parts) and norm.endswith(".wasm")


def has_mechanics(plan: Any) -> bool:
    """Return True when plan carries a non-null ``mechanics`` mapping (including ``{}``)."""
    return isinstance(plan, Mapping) and plan.get("mechanics") is not None and isinstance(plan.get("mechanics"), Mapping)


def check_mechanics_shape(raw: Any) -> list[dict[str, str]]:
    path = "$.mechanics"
    if not isinstance(raw, Mapping):
        return [_err("mechanics_plan_invalid", path, "mechanics must be an object")]
    if not raw:
        return [_err("mechanics_plan_empty", path, "mechanics must be a non-empty object")]
    errors: list[dict[str, str]] = []
    for key in sorted(set(raw) - MECHANICS_PLAN_KEYS):
        code = "mechanics_sha256_plan_forbidden" if key == "sha256" else "plan_unknown_field"
        msg = "sha256 is computed from compiled wasm bytes by build and must not be hand-written" if key == "sha256" else f"unexpected field {key!r}"
        errors.append(_err(code, f"{path}.{key}", msg))
    if "contribution_id" in raw and (not isinstance(raw["contribution_id"], str) or not CONTRIB_ID_RE.fullmatch(raw["contribution_id"]) or raw["contribution_id"].startswith("legacy-")):
        errors.append(_err("contribution_id_invalid", f"{path}.contribution_id", "contribution_id must match ^[a-z][a-z0-9_-]{1,63}$ without legacy- prefix"))
    if "entry" in raw and not _valid_entry_path(raw["entry"]):
        errors.append(_err("mechanics_entry_invalid", f"{path}.entry", "entry must be a safe relative path under mechanics/ ending in .wasm"))

    hooks_raw = raw.get("hooks")
    if hooks_raw is not None:
        if not isinstance(hooks_raw, list) or not hooks_raw or len(set(hooks_raw)) != len(hooks_raw) or not all(isinstance(h, str) for h in hooks_raw):
            errors.append(_err("mechanics_hooks_invalid", f"{path}.hooks", "hooks must be a non-empty list of unique strings"))
        elif not set(hooks_raw) <= MECHANICS_HOOKS:
            errors.append(_err("mechanics_unknown_hook", f"{path}.hooks", "hooks must be a subset of derive, available_actions, resolve, on_event"))
    caps_raw = raw.get("capabilities")
    if caps_raw is not None:
        if not isinstance(caps_raw, list) or len(set(caps_raw)) != len(caps_raw) or not all(isinstance(c, str) for c in caps_raw):
            errors.append(_err("mechanics_unknown_capability", f"{path}.capabilities", "capabilities must be a list of unique strings"))
        elif not set(caps_raw) <= MECHANICS_CAPABILITIES:
            errors.append(_err("mechanics_unknown_capability", f"{path}.capabilities", "capabilities must be a subset of rng, state"))
    ssv = raw.get("state_schema_version")
    if ssv is not None and (not _is_int(ssv) or ssv < 1):
        errors.append(_err("mechanics_state_schema_version_invalid", f"{path}.state_schema_version", "state_schema_version must be an integer >= 1"))

    limits = raw.get("limits")
    if limits is not None:
        if not isinstance(limits, Mapping):
            errors.append(_err("mechanics_limit_invalid", f"{path}.limits", "limits must be an object"))
        else:
            for lk in sorted(set(limits) - MECHANICS_LIMIT_KEYS):
                errors.append(_err("plan_unknown_field", f"{path}.limits.{lk}", f"unexpected limits field {lk!r}"))
            f = limits.get("fuel_per_call")
            t = limits.get("timeout_ms")
            if f is not None and (not _is_int(f) or not 10_000 <= f <= 10_000_000):
                errors.append(_err("mechanics_limit_out_of_range", f"{path}.limits.fuel_per_call", "fuel_per_call must be an integer in 10000..10000000"))
            if t is not None and (not _is_int(t) or not 10 <= t <= 250):
                errors.append(_err("mechanics_limit_out_of_range", f"{path}.limits.timeout_ms", "timeout_ms must be an integer in 10..250"))

    actions = raw.get("actions", [])
    if not isinstance(actions, list):
        errors.append(_err("mechanics_actions_invalid", f"{path}.actions", "actions must be a list"))
        actions = []
    elif len(actions) > 32:
        errors.append(_err("mechanics_actions_invalid", f"{path}.actions", "actions must contain at most 32 items"))
    seen_ids: set[str] = set()
    for idx, item in enumerate(actions):
        apath = f"{path}.actions[{idx}]"
        if not isinstance(item, Mapping):
            errors.append(_err("mechanics_actions_invalid", apath, "action entry must be an object"))
            continue
        for ak in sorted(set(item) - MECHANICS_ACTION_KEYS):
            errors.append(_err("plan_unknown_field", f"{apath}.{ak}", f"unexpected action field {ak!r}"))
        aid = item.get("id")
        if not isinstance(aid, str) or not ACTION_ID_RE.fullmatch(aid):
            errors.append(_err("mechanics_action_id_invalid", f"{apath}.id", "action id must match ^[a-z][a-z0-9_]{1,63}$"))
        elif aid in seen_ids:
            errors.append(_err("mechanics_action_duplicate", f"{apath}.id", f"duplicate action id {aid!r}"))
        else:
            seen_ids.add(aid)
        if "intent_schema" not in item or not isinstance(item["intent_schema"], Mapping):
            errors.append(_err("mechanics_intent_schema_invalid", f"{apath}.intent_schema", "intent_schema must be a JSON object"))
        for opt in ("effects", "smoke_params"):
            if opt not in item:
                continue
            val = item[opt]
            ok_type = isinstance(val, list) if opt == "effects" else isinstance(val, Mapping)
            if not ok_type or (opt == "effects" and any(not isinstance(e, Mapping) for e in val)):
                errors.append(_err("mechanics_action_template_invalid", f"{apath}.{opt}", f"{opt} has invalid container/item type"))
            elif _has_float_or_bad_number(val):
                errors.append(_err("mechanics_plan_float_forbidden", f"{apath}.{opt}", f"{opt} must contain integers and JSON values only (no floats, max depth 24)"))

    if actions and isinstance(hooks_raw, list) and ({"available_actions", "resolve"} - set(h for h in hooks_raw if isinstance(h, str))):
        errors.append(_err("mechanics_actions_require_hooks", f"{path}.hooks", "declaring static actions requires both available_actions and resolve in hooks (or omit actions for dynamic hooks)"))

    derived = raw.get("derive_defaults", {})
    if not isinstance(derived, Mapping):
        errors.append(_err("derive_defaults_invalid", f"{path}.derive_defaults", "derive_defaults must be an object"))
    else:
        if any(not isinstance(k, str) or not DERIVE_KEY_RE.fullmatch(k) for k in derived):
            errors.append(_err("derive_defaults_invalid", f"{path}.derive_defaults", "derive_defaults keys must match ^[a-z][a-z0-9_]{1,63}$"))
        if _has_float_or_bad_number(derived):
            errors.append(_err("mechanics_plan_float_forbidden", f"{path}.derive_defaults", "derive_defaults values must be integer-only JSON (no floats)"))

    notes = raw.get("unautomated_notes", [])
    if not isinstance(notes, list):
        errors.append(_err("unautomated_notes_invalid", f"{path}.unautomated_notes", "unautomated_notes must be a list"))
    else:
        for idx, note in enumerate(notes):
            npath = f"{path}.unautomated_notes[{idx}]"
            if not isinstance(note, Mapping):
                errors.append(_err("unautomated_notes_invalid", npath, "unautomated note must be an object"))
                continue
            for nk in sorted(set(note) - UNAUTOMATED_NOTE_KEYS):
                errors.append(_err("plan_unknown_field", f"{npath}.{nk}", f"unexpected note field {nk!r}"))
            for nk, limit in (("summary", 500), ("gm_guidance", 2000)):
                v = note.get(nk)
                if not isinstance(v, str) or not v.strip() or len(v) > limit:
                    errors.append(_err("unautomated_notes_invalid", f"{npath}.{nk}", f"{nk} must be a non-empty string <= {limit} chars"))
    return errors


MECHANICS_PLAN_JSON_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False,
    "properties": {
        "contribution_id": {"type": "string"},
        "entry": {"type": "string", "description": "Relative path under mechanics/ ending in .wasm; sha256 is computed by build"},
        "hooks": {"type": "array", "minItems": 1, "items": {"type": "string", "enum": sorted(MECHANICS_HOOKS)}},
        "capabilities": {"type": "array", "items": {"type": "string", "enum": sorted(MECHANICS_CAPABILITIES)}},
        "state_schema_version": {"type": "integer", "minimum": 1},
        "limits": {"type": "object", "additionalProperties": False, "properties": {"fuel_per_call": {"type": "integer", "minimum": 10000, "maximum": 10000000}, "timeout_ms": {"type": "integer", "minimum": 10, "maximum": 250}}},
        "actions": {
            "type": "array", "maxItems": 32,
            "items": {
                "type": "object", "additionalProperties": False, "required": ["id", "intent_schema"],
                "properties": {
                    "id": {"type": "string", "pattern": ACTION_ID_RE.pattern},
                    "intent_schema": {"type": "object"},
                    "effects": {"type": "array", "items": {"type": "object"}},
                    "smoke_params": {"type": "object"},
                },
            },
        },
        "derive_defaults": {"type": "object"},
        "unautomated_notes": {"type": "array", "items": {"type": "object", "required": ["summary", "gm_guidance"]}},
    },
}


def default_contribution_id(plugin_id: str) -> str:
    base = re.sub(r"[^a-z0-9_-]", "_", str(plugin_id).strip().lower().replace("-", "_"))
    if not base or not base[0].isalpha():
        base = "m_" + base
    cid = f"{base}_mechanics"[:64].rstrip("-_")
    return cid if CONTRIB_ID_RE.fullmatch(cid) else "df_mechanics"


def _dict_or_empty(val: Any) -> dict[str, Any]:
    return {str(k): v for k, v in val.items()} if isinstance(val, Mapping) else {}


def _map_items(val: Any) -> list[dict[str, Any]]:
    return [dict(x) for x in val if isinstance(x, Mapping)] if isinstance(val, list) else []


def normalize_mechanics(plan: Mapping[str, Any]) -> dict[str, Any]:
    raw = plan.get("mechanics")
    raw = dict(raw) if isinstance(raw, Mapping) else {}
    pid = str((plan.get("plugin") or {}).get("id") or "pack")
    cid = str(raw.get("contribution_id") or default_contribution_id(pid))
    h_raw, c_raw = raw.get("hooks"), raw.get("capabilities")
    return {
        "contribution_id": cid,
        "entry": str(raw.get("entry") or f"mechanics/{cid}.wasm"),
        "hooks": [str(x) for x in h_raw] if isinstance(h_raw, list) and h_raw else ["derive", "available_actions", "resolve", "on_event"],
        "capabilities": [str(x) for x in c_raw] if isinstance(c_raw, list) else ["rng", "state"],
        "state_schema_version": int(raw["state_schema_version"]) if _is_int(raw.get("state_schema_version")) else 1,
        "limits": _dict_or_empty(raw.get("limits")),
        "actions": _map_items(raw.get("actions")),
        "derive_defaults": _dict_or_empty(raw.get("derive_defaults")),
        "unautomated_notes": _map_items(raw.get("unautomated_notes")),
    }


def starter_mechanics() -> dict[str, Any]:
    return {
        "contribution_id": "spark-mechanics",
        "entry": "mechanics/spark_mechanics.wasm",
        "hooks": ["derive", "available_actions", "resolve", "on_event"],
        "capabilities": ["rng", "state"],
        "state_schema_version": 1,
        "limits": {"fuel_per_call": 2_000_000, "timeout_ms": 250},
        "derive_defaults": {"spark_charge": 1},
        "actions": [{
            "id": "flicker_jolt",
            "intent_schema": {
                "type": "object", "additionalProperties": False,
                "properties": {"target": {"type": "string"}}, "required": ["target"],
            },
            "effects": [{"op": "deal_damage", "target": "$target", "amount": 2}],
            "smoke_params": {"target": "$enemy"},
        }],
        "unautomated_notes": [{
            "summary": "Narrative improvisation outside the declared action contract",
            "gm_guidance": "Resolve unusual table rulings manually as GM; this pack never emits fake buttons for them.",
        }],
    }


def mechanics_manifest_item(mech: Mapping[str, Any], wasm_bytes: bytes | None) -> dict[str, Any]:
    import hashlib

    digest = "sha256:" + (hashlib.sha256(wasm_bytes).hexdigest() if wasm_bytes is not None else "0" * 64)
    item: dict[str, Any] = {
        "kind": "mechanics",
        "contribution_id": str(mech.get("contribution_id")),
        "entry": str(mech.get("entry")),
        "sha256": digest,
        "api_version": 1,
        "hooks": list(mech.get("hooks") or []),
        "capabilities": list(mech.get("capabilities") or []),
        "state_schema_version": mech.get("state_schema_version", 1),
    }
    if mech.get("limits"):
        item["limits"] = dict(mech["limits"])
    return item


def _rust_raw(text: str) -> str:
    hashes = 1
    while ('"' + "#" * hashes) in text:
        hashes += 1
    return 'r' + "#" * hashes + '"' + text + '"' + "#" * hashes


def render_cargo_toml() -> str:
    return (
        '[package]\nname = "df_guest"\nversion = "0.1.0"\nedition = "2021"\n\n'
        '[lib]\nname = "df_guest"\ncrate-type = ["cdylib"]\n\n'
        '# BTreeMap-backed Map (preserve_order NOT enabled) => sorted canonical keys.\n'
        '# No serde derive proc-macro needed; pure serde_json::Value API.\n'
        '[dependencies]\nserde_json = { version = "=1.0.157", default-features = false, features = ["std"] }\n\n'
        '[profile.release]\npanic = "abort"\nlto = true\nopt-level = "s"\nstrip = true\ncodegen-units = 1\n'
    )


def render_abi_rs(mech: Mapping[str, Any]) -> str:
    hooks = [h for h in mech.get("hooks") or [] if h in MECHANICS_HOOKS]
    caps = set(mech.get("capabilities") or [])
    if "rng" in caps:
        rng_block = (
            '#[link(wasm_import_module = "df")]\nextern "C" {\n    fn rng_i32(stream: i32, sides: i32) -> i32;\n}\n\n'
            'pub fn host_rng(stream: i32, sides: i32) -> i32 {\n    unsafe { rng_i32(stream, sides) }\n}\n'
        )
    else:
        rng_block = (
            'pub fn host_rng(_stream: i32, _sides: i32) -> i32 {\n    panic!("rng capability not declared in manifest");\n}\n'
        )
    fn_map = {"derive": "on_derive", "available_actions": "on_available_actions", "resolve": "on_resolve", "on_event": "on_event"}
    arms = "\n".join(f'        "{h}" => crate::{fn_map[h]}(&req),' for h in hooks)
    template = r'''
// GENERATED BY df_content build. Do not hand-edit: build regenerates this file.
use serde_json::{json, Value};

__RNG_BLOCK__

fn forbidden_number(v: &Value) -> bool {
    match v {
        Value::Number(n) => {
            if !(n.is_i64() || n.is_u64()) { return true; }
            if let Some(i) = n.as_i64() {
                return i.unsigned_abs() > 9_007_199_254_740_991;
            }
            n.as_u64().map(|u| u > 9_007_199_254_740_991).unwrap_or(true)
        }
        Value::Array(a) => a.iter().any(forbidden_number),
        Value::Object(o) => o.values().any(forbidden_number),
        _ => false,
    }
}

#[no_mangle]
pub extern "C" fn df_alloc(size: i32) -> i32 {
    if size <= 0 || size > 4 * 1024 * 1024 { return 0; }
    let mut v: Vec<u8> = vec![0u8; size as usize];
    let ptr = v.as_mut_ptr();
    std::mem::forget(v);
    ptr as i32
}

// Host uses a fresh Instance per call, so per-call buffers die with linear memory.
#[no_mangle]
pub extern "C" fn df_dispatch(ptr: i32, len: i32) -> i64 {
    if ptr <= 0 || len <= 0 || len > 262144 { return 0; }
    let slice = unsafe { core::slice::from_raw_parts(ptr as *const u8, len as usize) };
    let req: Value = match serde_json::from_slice(slice) {
        Ok(v) => v,
        Err(_) => return 0,
    };
    let hook = req.get("hook").and_then(|v| v.as_str()).unwrap_or("");
    let mut resp: Value = match hook {
__HOOK_ARMS__
        _ => json!({"ok": false, "error": {"code": "hook_not_declared", "message_key": "errors.hook_not_declared"}}),
    };
    if let Value::Object(ref mut m) = resp {
        m.entry("ok".to_string()).or_insert(Value::Bool(true));
    }
    if forbidden_number(&resp) {
        resp = json!({"ok": false, "error": {"code": "float_forbidden", "message_key": "errors.float_forbidden"}});
    }
    let bytes = serde_json::to_vec(&resp).unwrap_or_else(|_| b"{\"ok\":false,\"error\":{\"code\":\"serialize_failed\",\"message_key\":\"errors.serialize_failed\"}}".to_vec());
    let mut boxed = bytes.into_boxed_slice();
    let bptr = boxed.as_mut_ptr();
    let blen = boxed.len();
    std::mem::forget(boxed);
    ((bptr as i64) << 32) | ((blen as i64) & 0xFFFF_FFFF)
}
'''
    return template.replace("__RNG_BLOCK__", rng_block).replace("__HOOK_ARMS__", arms).lstrip()


def render_default_lib_rs(mech: Mapping[str, Any]) -> str:
    actions = []
    for a in mech.get("actions") or []:
        actions.append({"id": str(a.get("id")), "intent_schema": dict(a.get("intent_schema") or {})})
    actions_json = json.dumps(actions, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    derived_json = json.dumps(mech.get("derive_defaults") or {}, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    handlers = []
    for a in mech.get("actions") or []:
        aid = str(a.get("id"))
        eff_json = json.dumps(list(a.get("effects") or []), ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        handlers.append(
            f'fn resolve_{aid}(_params: &Value, default_target: &str) -> Value {{\n'
            f'    let effects = fill_target(&parse_static({_rust_raw(eff_json)}), default_target);\n'
            f'    json!({{"effects": effects, "state": []}})\n'
            f'}}'
        )
    arm_lines = "\n".join(f'        "{a["id"]}" => resolve_{a["id"]}(&params, &default_target),' for a in mech.get("actions") or [])
    template = r'''
// Author-owned mechanics handlers. Edit freely; `df_content build` never overwrites this file.
// `src/abi.rs` is regenerated by `df_content build` on every build.
#![allow(dead_code)]
mod abi;
use serde_json::{json, Value};

fn parse_static(text: &str) -> Value {
    serde_json::from_str(text).unwrap_or(Value::Null)
}

fn fill_target(v: &Value, target: &str) -> Value {
    match v {
        Value::String(s) if s == "$target" => Value::String(target.to_string()),
        Value::Array(a) => Value::Array(a.iter().map(|x| fill_target(x, target)).collect()),
        Value::Object(o) => Value::Object(o.iter().map(|(k, x)| (k.clone(), fill_target(x, target))).collect()),
        other => other.clone(),
    }
}

pub fn on_derive(_req: &Value) -> Value {
    json!({"derived": parse_static(__DERIVED_JSON__)})
}

pub fn on_available_actions(_req: &Value) -> Value {
    json!({"actions": parse_static(__ACTIONS_JSON__)})
}

__RESOLVE_HANDLERS__

pub fn on_resolve(req: &Value) -> Value {
    let action = req.pointer("/input/intent/action").and_then(|v| v.as_str()).unwrap_or("");
    let short = action.rsplit('.').next().unwrap_or("");
    let params = req.pointer("/input/intent/params").cloned().unwrap_or_else(|| json!({}));
    let default_target = params.get("target").and_then(|v| v.as_str()).unwrap_or_else(|| {
        req.pointer("/context/actor/ref").and_then(|v| v.as_str()).unwrap_or("")
    });
    match short {
__RESOLVE_ARMS__
        _ => json!({"effects": [], "state": []}),
    }
}

pub fn on_event(_req: &Value) -> Value {
    json!({"effects": [], "state": []})
}
'''
    handlers_txt = "\n\n".join(handlers) if handlers else "// Add custom pure handlers above or edit on_resolve below."
    return (
        template.replace("__DERIVED_JSON__", _rust_raw(derived_json))
        .replace("__ACTIONS_JSON__", _rust_raw(actions_json))
        .replace("__RESOLVE_HANDLERS__", handlers_txt)
        .replace("__RESOLVE_ARMS__", arm_lines)
        .lstrip()
    )


def write_mechanics_scaffold(work_dir: Path, plan: Mapping[str, Any]) -> list[str]:
    """Create initial `mechanics-src/` files without overwriting an existing lib.rs."""
    mech = normalize_mechanics(plan)
    src_dir = work_dir / "mechanics-src" / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    cargo_path = work_dir / "mechanics-src" / "Cargo.toml"
    if not cargo_path.exists():
        cargo_path.write_text(render_cargo_toml(), encoding="utf-8", newline="\n")
        written.append("mechanics-src/Cargo.toml")
    abi_path = src_dir / "abi.rs"
    abi_path.write_text(render_abi_rs(mech), encoding="utf-8", newline="\n")
    written.append("mechanics-src/src/abi.rs")
    lib_path = src_dir / "lib.rs"
    if not lib_path.exists():
        lib_path.write_text(render_default_lib_rs(mech), encoding="utf-8", newline="\n")
        written.append("mechanics-src/src/lib.rs")
    readme = work_dir / "mechanics-src" / "README.md"
    if not readme.exists():
        readme.write_text(
            "# Rust mechanics guest\n\n"
            "- `src/lib.rs` is yours: edit handlers (`on_derive`, `on_available_actions`, `on_resolve`, `on_event`).\n"
            "- `src/abi.rs` and `Cargo.toml` are regenerated/managed by `df_content build` from Plan.\n"
            "- Import whitelist: only `df.rng_i32` when `capabilities` includes `rng`. No WASI, stdio, fs, net or env.\n"
            "- Only integer numbers are allowed in responses. Use `abi::host_rng(stream, sides)` for host-ledger RNG.\n"
            "- Re-run `python scripts/df_content.py build <plan> --work-dir <this-work-dir>` after editing `lib.rs`.\n",
            encoding="utf-8", newline="\n",
        )
        written.append("mechanics-src/README.md")
    return written


def mechanics_readme_lines(plan: Mapping[str, Any]) -> list[str]:
    if not has_mechanics(plan):
        return []
    mech = normalize_mechanics(plan)
    lines = [
        f"- `mechanics` contribution `{mech['contribution_id']}` (`{mech['entry']}`, api_version 1): sandbox WASM hooks {', '.join(mech['hooks'])}; capabilities {', '.join(mech['capabilities']) or 'none'}.",
        "- Sandboxed plugins need explicit enable confirmation (`confirm_sandbox: true`); only declared hooks and host-enabled effects run.",
        "- Guest build uses pinned serde_json and bundled Cargo.lock (`cargo build --locked`); set `DF_CONTENT_CARGO_OFFLINE=1` for `--offline` builds once crates are cached. Sibling `.rs` modules under `mechanics-src/src/` are compiled too (`abi.rs` is regenerated).",
    ]
    notes = mech.get("unautomated_notes") or []
    lines += ["", "## GM manual adjudication notes (not automated)", ""]
    if notes:
        for n in notes:
            lines.append(f"- **{n.get('summary')}**: {n.get('gm_guidance')}")
    else:
        lines.append("- None declared.")
    lines.append("")
    return lines
