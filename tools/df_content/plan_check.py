"""Plan check orchestration backed by product validation entry points (df_content).

Order of work:
1. Pure shape check. Any error returns immediately without importing product runtime
   modules, writing staging files, or running composition.
2. KindContract pre-checks (supported level, id field, top-level keys, duplicate ids)
   and --plugin-dir manifest readability. Errors return before staging work.
3. Write an isolated temporary staging package and run the shared product module
   validator (`validate_module_package`, the same function used by install preview)
   with a real L5b composition provider, plus catalog loader round-trip.
"""
from __future__ import annotations

from pathlib import Path
import json
import re
import tempfile
from types import SimpleNamespace
from typing import Any, Mapping

from tools.df_content.generate import catalog_directory, render_package, write_package_files
from tools.df_content.plan_schema import check_plan_shape

_TOKEN_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,80}$")

_FIX_HINTS = {
    "license_required": "Set plugin.license explicitly to a license you have the right to grant; no license is assumed.",
    "definition_patch_target_missing": "Check target_ref (source_kind/source_id/kind/id); core:srd L5b sources hold monster and spell records, while item patches usually target module item records.",
    "definition_patch_field_forbidden": "Field or operation is not allowed by the target kind's CompositionPolicy (patch_fields / patch_operations).",
    "definition_package_dependency_missing": "Cross-package target pack is not present in this offline check; pass --plugin-dir <source-pack-dir> and keep requires.plugins satisfied.",
    "definition_package_dependency_version": "Declared minimum_version in requires.plugins is not satisfied by the available source pack version.",
    "kind_declared_only": "Only kinds with support_level=supported are consumed by rules; do not disguise rules as custom content.",
    "lore_mode_not_supported_use_lorebooks": "Native item/spell/monster belong in entries without mode; reference text belongs in top-level lorebooks.",
}


def _issue(code: str, path: str, message: str, *, product_token: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"code": code, "path": path, "message": message}
    if product_token is not None:
        item["product_token"] = product_token
    if code in _FIX_HINTS:
        item["fix_hint"] = _FIX_HINTS[code]
    return item


def _token_code(token: str) -> str:
    head = re.split(r"[:|\s]", token, maxsplit=1)[0]
    return head if _TOKEN_CODE_RE.fullmatch(head) else "module_package_blocker"


def _blocker_issue(token: str) -> dict[str, Any]:
    code = _token_code(token)
    item: dict[str, Any] = {
        "code": code, "path": "$", "message": token, "product_token": token,
    }
    for hint_key, hint in _FIX_HINTS.items():
        if code == hint_key or token.startswith(f"{hint_key}:"):
            item["fix_hint"] = hint
            break
    return item


def _load_extra_runtimes(extra_plugin_dirs: tuple[Path, ...]) -> tuple[list[Any], list[dict[str, Any]]]:
    runtimes: list[Any] = []
    issues: list[dict[str, Any]] = []
    for raw_dir in extra_plugin_dirs:
        pdir = Path(raw_dir)
        manifest_path = pdir / "plugin.json"
        try:
            if manifest_path.is_symlink() or not manifest_path.is_file():
                issues.append(_issue("plugin_dir_invalid", str(pdir), "expected a regular plugin.json inside --plugin-dir"))
                continue
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            issues.append(_issue("plugin_dir_invalid", str(pdir), f"cannot read plugin.json: {exc}"))
            continue
        if not isinstance(manifest, Mapping) or not str(manifest.get("id") or "").strip():
            issues.append(_issue("plugin_dir_invalid", str(pdir), "plugin.json lacks a valid string id"))
            continue
        runtimes.append(SimpleNamespace(
            manifest=dict(manifest), directory=pdir.resolve(),
            config={"enabled": True}, status="enabled",
        ))
    return runtimes, issues


def _resolve_default_rt(default_rt: str) -> tuple[str, int]:
    from src.rulesets.builtin import default_module_runtime_requirement

    req = default_module_runtime_requirement()
    resolved = default_rt or str(req.get("id") or "")
    min_ver = int(req.get("minimum_version") or 1)
    return resolved, min_ver


def _kind_prechecks(plan: Mapping[str, Any], rt_id: str) -> list[dict[str, Any]]:
    from src.content_modules.kind_contracts import registered_kind_contracts
    from src.rulesets.builtin import build_default_ruleset_registry

    build_default_ruleset_registry()  # triggers built-in kind contract registration
    contracts = {c.kind: c for c in registered_kind_contracts(owner_runtime=rt_id)}
    errors: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for idx, item in enumerate(plan.get("entries") or []):
        path = f"$.entries[{idx}]"
        kind = str(item["kind"])
        contract = contracts.get(kind)
        if contract is None:
            errors.append(_issue("catalog_kind_unknown", f"{path}.kind", f"kind {kind!r} is not registered for runtime {rt_id}"))
            continue
        if contract.support_level != "supported":
            errors.append(_issue("kind_declared_only", f"{path}.kind", f"kind {kind!r} is declared_only and is not consumed by the rules engine"))
            continue
        rec = item["record"]
        allowed_keys = set(contract.keys) | {"kind", "source_ref"}
        for field in sorted(rec):
            if field not in allowed_keys:
                errors.append(_issue("catalog_record_unknown_field", f"{path}.record.{field}", f"field {field!r} is not in {kind} contract keys"))
        id_key = contract.record_id_field
        rid = rec.get(id_key)
        if not isinstance(rid, str) or not rid.strip():
            errors.append(_issue("catalog_record_id_missing", f"{path}.record.{id_key}", f"record requires non-empty string {id_key!r}"))
            continue
        pair = (kind, rid)
        if pair in seen_keys:
            errors.append(_issue("catalog_record_duplicate", f"{path}.record.{id_key}", f"duplicate {kind} record id {rid}"))
        seen_keys.add(pair)
    return errors


def _build_composition_provider(
    extra_runtimes: list[Any], registry: Any, default_rt: str, min_rt: int,
) -> Any:
    from src.webui import content_sources
    from src.webui.services.module_composition import ModuleCompositionContext, build_composition_provider

    def core_sources(rid: str) -> list[Any]:
        if rid and rid == default_rt:
            return content_sources.core_l5b_base_sources()
        return []

    def post_validate(rid: str) -> Any:
        if not rid:
            return None
        try:
            rt_obj = registry.get(rid)
        except Exception:
            return None
        hook = getattr(rt_obj, "composed_catalog_validator", None)
        return hook() if callable(hook) else None

    ctx = ModuleCompositionContext(
        installed_plugins=tuple(extra_runtimes),
        ruleset_registry=registry,
        core_sources_provider=core_sources,
        post_validate_provider=post_validate,
        default_runtime_requirement=lambda: {"id": default_rt, "minimum_version": min_rt},
    )
    return build_composition_provider(ctx)


def _dedupe_issues(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out: list[dict[str, Any]] = []
    for item in items:
        key = (str(item["code"]), str(item["message"]))
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _assemble_report(
    errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]],
    plan: Mapping[str, Any],
    default_rt: str,
    extra_summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    errors = _dedupe_issues(errors)
    warnings = _dedupe_issues(warnings)
    pid = str(((plan.get("plugin") or {}) if isinstance(plan, Mapping) else {}).get("id") or "")
    summary: dict[str, Any] = {
        "plugin_id": pid,
        "default_runtime_id": default_rt,
        "native_entries": len(plan.get("entries") or []) if isinstance(plan, Mapping) else 0,
        "patches": len(plan.get("patches") or []) if isinstance(plan, Mapping) else 0,
        "custom_kinds": len(plan.get("custom_kinds") or []) if isinstance(plan, Mapping) else 0,
        "lorebooks": len(plan.get("lorebooks") or []) if isinstance(plan, Mapping) else 0,
        "views": len(plan.get("views") or []) if isinstance(plan, Mapping) else 0,
    }
    if extra_summary:
        summary.update(extra_summary)
    return {"ok": not errors, "errors": errors, "warnings": warnings, "summary": summary}


def check_plan(
    plan: Mapping[str, Any],
    *,
    extra_plugin_dirs: tuple[Path, ...] = (),
    default_rt: str = "",
    extra_files: Mapping[str, bytes] | None = None,
) -> dict[str, Any]:
    """Validate a Plan and return `{ok, errors, warnings, summary}`."""
    rt_id = default_rt or "core:dnd2024"
    shape_errors = check_plan_shape(plan)
    if shape_errors:
        return _assemble_report(shape_errors, [], plan if isinstance(plan, Mapping) else {}, rt_id)

    resolved_rt, min_rt = _resolve_default_rt(default_rt)
    rt = plan.get("ruleset") or {}
    save_rt = str(rt.get("runtime_id") or resolved_rt)

    extra_runtimes, dir_errors = _load_extra_runtimes(extra_plugin_dirs)
    pre_errors: list[dict[str, Any]] = [*dir_errors, *_kind_prechecks(plan, save_rt)]
    if pre_errors:
        return _assemble_report(pre_errors, [], plan, save_rt)

    manifest, files = render_package(plan, default_rt=resolved_rt, extra_files=extra_files)
    warnings: list[dict[str, Any]] = []
    contribs = list(manifest.get("declared_contributions") or [])
    cids = [str(c.get("contribution_id")) for c in contribs]
    if len(set(cids)) != len(cids):
        dup = sorted({c for c in cids if cids.count(c) > 1})
        dup_issue = _issue("contribution_id_duplicate", "$.declared_contributions", f"contribution_id must be unique across all contribution kinds: {', '.join(dup)}")
        return _assemble_report([dup_issue], [], plan, save_rt)

    explicit_deps = {str(d["id"]) for d in plan.get("requires_plugins") or []}
    auto_deps = sorted(
        str(p["id"]) for p in (manifest["requires"].get("plugins") or []) if p["id"] not in explicit_deps
    )
    if auto_deps:
        warnings.append(_issue("requires_plugins_auto_added", "$.requires_plugins", f"auto-added cross-pack dependency ids: {', '.join(auto_deps)} (default minimum_version 1.0)"))
    for idx, patch in enumerate(plan.get("patches") or []):
        if "expected" not in patch:
            warnings.append(_issue("expected_defaulted_schema_version", f"$.patches[{idx}].expected", f"patch {patch['patch_id']} omitted expected; filled {{'schema_version': 1}}"))
    if not (plan["plugin"].get("source_note") or "").strip():
        warnings.append(_issue("source_note_missing", "$.plugin.source_note", "no source_note recorded; consider noting provenance and rights locally"))

    from src.content_modules.custom_kinds import parse_content_contributions
    from src.plugin_host.views import parse_views_contributions
    from src.rulesets.builtin import build_default_ruleset_registry, default_module_runtime_requirement
    from src.rulesets.module_catalogs import load_declared_module_catalog
    from src.webui.services.module_validation import ModuleValidationDependencies, validate_module_package

    registry = build_default_ruleset_registry()
    comp_provider = _build_composition_provider(extra_runtimes, registry, resolved_rt, min_rt)
    deps = ModuleValidationDependencies(
        ruleset_registry=registry,
        default_runtime_requirement=default_module_runtime_requirement,
        composition_provider=comp_provider,
    )

    tokens: list[str] = []
    product_warnings: tuple[str, ...] = ()
    with tempfile.TemporaryDirectory(prefix="dfc-plan-check-") as tmp_name:
        staging = Path(tmp_name) / str(manifest["id"])
        write_package_files(staging, manifest, files)
        validation = validate_module_package(
            manifest, deps=deps, directory=staging, require_content_pack=True,
        )
        tokens.extend(validation.blockers)
        product_warnings = tuple(validation.warnings)
        ck_validation = parse_content_contributions(manifest, directory=staging)
        tokens.extend(ck_validation.blockers)
        views_validation = parse_views_contributions(manifest, directory=staging)

        entries = list(plan.get("entries") or [])
        if entries and not tokens:
            cat_dir = catalog_directory(save_rt)
            try:
                loaded = load_declared_module_catalog(
                    save_rt, staging / cat_dir, source_label=f"module:{manifest['id']}",
                )
                loaded_records = getattr(loaded, "records", None)
                if not isinstance(loaded_records, Mapping) or len(loaded_records) != len(entries):
                    tokens.append("dfc_catalog_record_count_mismatch")
            except Exception as exc:
                tokens.append(f"catalog_loader_failed:{getattr(exc, 'code', '') or type(exc).__name__}:{exc}")

    errors: list[dict[str, Any]] = []
    for token in dict.fromkeys(tokens):
        item = _blocker_issue(str(token))
        if token == "dfc_catalog_record_count_mismatch":
            item["code"] = "catalog_loader_record_count_mismatch"
            item["message"] = "catalog loader record count differs from Plan entries (possible duplicate overwrite)"
        errors.append(item)
    for w in product_warnings:
        warnings.append(_issue("product_warning", "$", str(w), product_token=str(w)))
    try:
        from src.webui.services.view_projection import IN_GAME_MOUNTED_VIEW_SURFACES as mounted_set
    except Exception:
        mounted_set = frozenset({"character_sheet_block", "action_bar", "ledger_card", "choice_dialog"})
    unmounted = sorted({
        str(b.surface)
        for c in views_validation.contributions
        for b in c.bindings
        if str(b.surface or "") not in mounted_set
    })
    if unmounted:
        warnings.append(_issue("view_surface_not_mounted_in_game", "$.views", f"surfaces not mounted in live games (detail preview only): {', '.join(unmounted)}"))
    extra_summary = {"views_bindings": sum(len(c.bindings) for c in views_validation.contributions), "unmounted_view_surfaces": unmounted}
    return _assemble_report(errors, warnings, plan, save_rt, extra_summary)
