"""Host composition context and strict candidate gate for L5b2-A.

Pure port-based service: never touches runtime catalog projection, global kind
registries, or WebAPI private members. Candidate packages replace same-id
installed packages and run strict composition with ``require_expected=True``.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
import hashlib
from pathlib import Path
from typing import Any

from src.content_modules.composition import compose_definitions
from src.content_modules.composition_manifest import parse_composition_package
from src.content_modules.composition_types import (
    CompositionPackage, CompositionRequest, CompositionStrategy, CompositionTarget,
    DefinitionSource, RuntimeTargetMetadata, SourceRecord,
)
from src.content_modules.custom_variant_records import build_custom_kind_contract
from src.content_modules.kind_contracts import registered_kind_contracts
from src.content_modules.refs import parse_content_ref
from src.content_modules.snapshot import canonical_record_bytes
from src.content_modules.version_requirements import (
    normalize_plugin_requirements, normalize_ruleset_requirements,
)
from src.plugin_host.manifest_validation import validate_ruleset_catalogs
from src.plugin_host.runtime_attribution import attribution_runtime_id, derive_runtime_attribution
from src.rulesets.module_catalogs import load_declared_module_catalog, validate_module_catalog_sources


@dataclass(frozen=True)
class ModuleCompositionContext:
    """Explicit read-only inputs for building host composition contexts."""

    installed_plugins: tuple[Any, ...]
    ruleset_registry: Any | None = None
    core_sources_provider: Callable[[str], Iterable[Any]] | None = None
    post_validate_provider: Callable[[str], Callable[[Any], None] | None] | None = None
    default_runtime_requirement: Callable[[], dict[str, Any]] | None = None


@dataclass(frozen=True)
class PackageMaterial:
    package_id: str
    manifest: Mapping[str, Any]
    directory: Path | None
    enabled: bool
    package_version: str
    package_digest: str
    declarations: tuple[Any, ...]
    patches: tuple[Any, ...]
    custom_records: Mapping[str, Mapping[str, dict[str, Any]]]
    legacy_sources: tuple[Any, ...]
    ruleset_runtime_id: str
    blockers: tuple[str, ...] = ()


def has_l5b_composition(manifest: Mapping[str, Any]) -> bool:
    raw = manifest.get("declared_contributions") if isinstance(manifest, Mapping) else None
    return isinstance(raw, list) and any(
        isinstance(entry, Mapping) and (
            entry.get("kind") == "definition_patch"
            or (entry.get("kind") == "content" and bool(set(entry) & {"target", "variant", "composition"}))
        ) for entry in raw
    )


def runtime_is_enabled(runtime: Any) -> bool:
    status = str(getattr(runtime, "status", "") or "")
    config = getattr(runtime, "config", None)
    return status not in {"disabled", "failed"} and not (isinstance(config, Mapping) and config.get("enabled") is False)


def _default_runtime_id(context: ModuleCompositionContext) -> str:
    if callable(context.default_runtime_requirement):
        try:
            return str((context.default_runtime_requirement() or {}).get("id") or "")
        except Exception:
            pass
    return ""


def load_package_material(
    manifest: Mapping[str, Any],
    directory: Path | None,
    *,
    enabled: bool = True,
    default_runtime_id: str = "",
    load_catalogs: bool = True,
) -> PackageMaterial:
    """Load one package's pure declarations, custom records and ruleset catalogs."""
    manifest_data = dict(manifest or {})
    package_id = str(manifest_data.get("id") or "").strip()
    validation = parse_composition_package(manifest_data, directory=directory, allow_extensions=True)
    blockers = list(validation.blockers)
    legacy_sources: list[Any] = []
    requires_rulesets = tuple(normalize_ruleset_requirements(manifest_data))
    # B01: legacy ruleset_catalogs attribution is classified in one place
    # (plugin_host.runtime_attribution).  The composition loader keeps its
    # historical first-entry / default behavior on the old path; ambiguous
    # multi-runtime packs keep loading via attribution_runtime_id, while the
    # per-game selection path must treat the diagnostics as blocking.
    attribution = derive_runtime_attribution(manifest_data, default_runtime_id=default_runtime_id)
    ruleset_runtime_id = attribution_runtime_id(attribution)
    declared_catalogs = manifest_data.get("ruleset_catalogs")
    if load_catalogs and declared_catalogs and directory is not None and manifest_data.get("plugin_type") == "content-pack":
        try:
            pair = validate_ruleset_catalogs(manifest_data, Path(directory))
            if pair is not None:
                root, names = pair
                for name in names:
                    legacy_sources.append(load_declared_module_catalog(
                        ruleset_runtime_id, Path(root) / name, source_label=f"module:{package_id}",
                    ))
                if legacy_sources:
                    validate_module_catalog_sources(ruleset_runtime_id, tuple(legacy_sources))
        except Exception as exc:
            blockers.append(f"ruleset_catalog_invalid:{exc}")
    digest_payload = {
        "manifest": manifest_data, "records": validation.records,
        "catalogs": [{f"{k}:{rid}": rec for (k, rid), rec in sorted(s.records.items())} for s in legacy_sources],
    }
    digest = "sha256:" + hashlib.sha256(canonical_record_bytes(digest_payload)).hexdigest()
    return PackageMaterial(
        package_id=package_id, manifest=manifest_data,
        directory=Path(directory).resolve() if directory is not None else None, enabled=bool(enabled),
        package_version=str(manifest_data.get("version") or "1.0.0"), package_digest=digest,
        declarations=validation.declarations,
        patches=validation.patches if manifest_data.get("plugin_type") == "content-pack" else (),
        custom_records=deepcopy(dict(validation.records)), legacy_sources=tuple(legacy_sources),
        ruleset_runtime_id=ruleset_runtime_id, blockers=tuple(dict.fromkeys(blockers)),
    )


def _runtime_metadata_for(target: CompositionTarget, context: ModuleCompositionContext) -> RuntimeTargetMetadata | None:
    if target.scope == "host":
        return RuntimeTargetMetadata("host", 1, {})
    if context.ruleset_registry is not None:
        try:
            runtime = context.ruleset_registry.get(target.runtime_id, minimum_version=1)
            raw_caps = getattr(runtime, "capabilities", {})
            caps = raw_caps.to_dict() if hasattr(raw_caps, "to_dict") else dict(raw_caps or {})
            return RuntimeTargetMetadata(target.runtime_id, int(getattr(runtime, "runtime_version", 1)), caps)
        except Exception:
            pass
    return None


def _base_definition_sources(sources: Iterable[Any], runtime_id: str) -> tuple[DefinitionSource, ...]:
    return tuple(DefinitionSource(
        label=str(source.label), package_id="",
        records=tuple(
            SourceRecord(kind=kind, record_id=str(rid), value=rec, target=None, schema_version=1)
            for (kind, rid), rec in sorted(source.records.items())
        ),
        kind_owners={kind: runtime_id for kind, _ in source.records},
    ) for source in sources)


def _packages_for_target(
    target: CompositionTarget, materials: list[PackageMaterial], extra_kinds: tuple[str, ...],
) -> tuple[CompositionPackage, ...]:
    packages = []
    for material in materials:
        records: list[SourceRecord] = []
        owners: dict[str, str] = {}
        if material.enabled:
            for spec in material.declarations:
                owners[spec.content_kind] = f"pack:{material.package_id}"
                for rid, rec in sorted(material.custom_records.get(spec.content_kind, {}).items()):
                    records.append(SourceRecord(
                        kind=spec.content_kind, record_id=str(rid), value=rec,
                        target=spec.target, schema_version=spec.schema_version,
                    ))
            if target.scope == "ruleset" and target.runtime_id == material.ruleset_runtime_id:
                for loaded in material.legacy_sources:
                    for kind in {kind for kind, _ in loaded.records}:
                        owners[kind] = material.ruleset_runtime_id
                    for (kind, rid), rec in sorted(loaded.records.items()):
                        records.append(SourceRecord(kind=kind, record_id=str(rid), value=rec, target=None, schema_version=1))
        sources = (DefinitionSource(
            label=f"module:{material.package_id}", package_id=material.package_id,
            package_version=material.package_version, package_digest=material.package_digest,
            records=tuple(records), kind_owners=owners,
        ),) if records else ()
        packages.append(CompositionPackage(
            package_id=material.package_id, package_version=material.package_version,
            package_digest=material.package_digest,
            requires_plugins=tuple(normalize_plugin_requirements(material.manifest)),
            requires_rulesets=tuple(normalize_ruleset_requirements(material.manifest)),
            sources=sources,
            contracts=tuple(build_custom_kind_contract(s, material.package_id, extra_kinds=extra_kinds) for s in material.declarations),
            patches=material.patches if material.enabled else (), enabled=material.enabled,
        ))
    return tuple(packages)


def compose_materials_strict(
    materials: list[PackageMaterial], context: ModuleCompositionContext,
) -> tuple[list[str], dict[str, Any]]:
    """Run strict L5b1 composition once per target bucket and collect blockers/summary."""
    targets = sorted(
        {t for m in materials if m.enabled for t in [s.target for s in m.declarations] + [p.target for p in m.patches]},
        key=lambda t: canonical_record_bytes(t.to_dict()),
    )
    blockers: list[str] = []
    extra_kinds = tuple(sorted({s.content_kind for m in materials for s in m.declarations}))
    results: dict[CompositionTarget, Any] = {}
    for target in targets:
        runtime_meta = _runtime_metadata_for(target, context)
        if runtime_meta is None:
            blockers.append(f"definition_runtime_unavailable:{target.runtime_id}")
            continue
        core = context.core_sources_provider(target.runtime_id) if context.core_sources_provider else ()
        post_validate = context.post_validate_provider(target.runtime_id) if context.post_validate_provider else None
        result = compose_definitions(CompositionRequest(
            target=target, runtime=runtime_meta, base_sources=_base_definition_sources(core, target.runtime_id),
            packages=_packages_for_target(target, materials, extra_kinds),
            base_kind_contracts=registered_kind_contracts(owner_runtime=target.runtime_id),
            strategy=CompositionStrategy(require_expected=True), post_validate=post_validate,
        ))
        results[target] = result
        for token in result.blockers:
            if token not in blockers:
                blockers.append(token)
    rows = [{
        "target": t.to_dict(), "ok": r.ok,
        "snapshot_digest": str(r.snapshot["snapshot_digest"]) if r.snapshot else "",
        "applied_patch_order": list(r.order.get("applied_patch_order", [])),
        "excluded_optional_patches": [dict(i) for i in r.excluded_optional_patches],
    } for t, r in sorted(results.items(), key=lambda kv: canonical_record_bytes(kv[0].to_dict()))]
    skipped = [item for row in rows for item in row["excluded_optional_patches"]]
    snapshot_digest = ""
    if not blockers and rows:
        if len(rows) == 1:
            snapshot_digest = str(rows[0]["snapshot_digest"])
        else:
            digest_in = [(r["target"], r["snapshot_digest"]) for r in rows]
            snapshot_digest = "sha256:" + hashlib.sha256(canonical_record_bytes(digest_in)).hexdigest()
    return blockers, {
        "ok": not blockers and all(r["ok"] for r in rows), "snapshot_digest": snapshot_digest,
        "targets": rows, "excluded_optional_patches": skipped,
    }


def _candidate_materials(
    context: ModuleCompositionContext, manifest: Mapping[str, Any], directory: Path | None,
) -> tuple[PackageMaterial, list[PackageMaterial]]:
    default_rt = _default_runtime_id(context)
    candidate_id = str(manifest.get("id") or "")
    candidate = load_package_material(manifest, directory, enabled=True, default_runtime_id=default_rt)
    installed: list[PackageMaterial] = []
    for runtime in sorted(context.installed_plugins, key=lambda r: str((getattr(r, "manifest", {}) or {}).get("id") or "")):
        m = dict(getattr(runtime, "manifest", {}) or {})
        pid = str(m.get("id") or "")
        if not pid or pid == candidate_id:
            continue
        has_custom = any(isinstance(e, Mapping) and e.get("kind") == "content" for e in m.get("declared_contributions", []) or [])
        has_patch = any(isinstance(e, Mapping) and e.get("kind") == "definition_patch" for e in m.get("declared_contributions", []) or [])
        if not has_custom and not m.get("ruleset_catalogs") and not has_patch:
            continue
        mat = load_package_material(
            m, getattr(runtime, "directory", None), enabled=runtime_is_enabled(runtime),
            default_runtime_id=default_rt, load_catalogs=bool(m.get("ruleset_catalogs")),
        )
        if mat.blockers:
            mat = replace(mat, custom_records={}, legacy_sources=(), patches=(), blockers=())
        installed.append(mat)
    return candidate, installed


def build_composition_provider(
    context: ModuleCompositionContext,
) -> Callable[[Mapping[str, Any], Path | None], tuple[list[str], dict[str, Any]]]:
    """Return a strict provider callable ``(manifest, directory) -> (blockers, summary)``."""
    def provider(manifest: Mapping[str, Any], directory: Path | None) -> tuple[list[str], dict[str, Any]]:
        if not has_l5b_composition(manifest):
            cid = manifest.get("id")
            active = [rt.manifest for rt in context.installed_plugins if runtime_is_enabled(rt)]
            if not (any(m.get("id") == cid for m in active) and any(has_l5b_composition(m) for m in active)):
                return [], {}
        candidate, installed = _candidate_materials(context, manifest, directory)
        blockers = list(candidate.blockers)
        comp_blockers, summary = compose_materials_strict([candidate, *installed], context)
        blockers.extend(t for t in comp_blockers if t not in blockers)
        return blockers, {**summary, "ok": not blockers and bool(summary.get("ok"))}
    return provider


def _cross_package_needed(material: PackageMaterial) -> bool:
    own_label = f"module:{material.package_id}"
    extra_kinds = tuple(spec.content_kind for spec in material.declarations)
    for patch in material.patches:
        ref = patch.target_ref
        if (ref.get("source_kind") == "module" and ref.get("source_id") != material.package_id) or any(
            not str(item).startswith(f"{material.package_id}:") for item in patch.after
        ):
            return True
    for records in material.custom_records.values():
        for record in records.values():
            if "base" in record:
                try:
                    ref = parse_content_ref(record["base"], default_source=own_label, extra_kinds=extra_kinds)
                except Exception:
                    continue
                if ref.source != own_label:
                    return True
    return False


def run_local_validation_composition(
    manifest: Mapping[str, Any], directory: Path | None, *,
    ruleset_registry: Any = None,
    default_runtime_requirement: Callable[[], dict[str, Any]] | None = None,
    core_sources_provider: Callable[[str], Iterable[Any]] | None = None,
) -> tuple[list[str], dict[str, Any]]:
    """Offline composition for single-package candidates; cross-package fails closed."""
    registry = ruleset_registry
    if registry is None:
        from src.rulesets.builtin import build_default_ruleset_registry
        registry = build_default_ruleset_registry()
    getter = getattr(registry, "get", None)
    runtime_for = (lambda rid: getter(rid)) if callable(getter) else (lambda _rid: None)
    builtin_sources = lambda rid: hook() if callable(hook := getattr(runtime_for(rid), "core_content_sources", None)) else ()
    builtin_post_val = lambda rid: hook() if callable(hook := getattr(runtime_for(rid), "composed_catalog_validator", None)) else None
    context = ModuleCompositionContext(
        installed_plugins=(), ruleset_registry=registry,
        default_runtime_requirement=default_runtime_requirement,
        core_sources_provider=core_sources_provider or builtin_sources,
        post_validate_provider=builtin_post_val,
    )
    candidate = load_package_material(manifest, directory, enabled=True, default_runtime_id=_default_runtime_id(context))
    if _cross_package_needed(candidate):
        return ["definition_context_unavailable"], {}
    comp_blockers, summary = compose_materials_strict([candidate], context)
    blockers = list(dict.fromkeys([*candidate.blockers, *comp_blockers]))
    return blockers, {**summary, "ok": not blockers and bool(summary.get("ok"))}


__all__ = [
    "ModuleCompositionContext", "PackageMaterial", "build_composition_provider", "compose_materials_strict",
    "has_l5b_composition", "load_package_material", "run_local_validation_composition", "runtime_is_enabled",
]

def preview_game_creation_from_api(
    *, load_rule: Callable[..., Any], ruleset_registry: Any,
    adventure_dependencies: Any, plugins: Any,
    load_world_template: Callable[..., Any], payload: dict[str, Any],
) -> dict[str, Any]:
    """Wire B04 preview dependencies from explicit WebAPI-provided callables."""
    from src.content_modules.module_selection import SelectionRevisionStore
    from src.webui.services import adventures, game_preview

    def _resolve_binding(
        adventure_id: str, runtime: Any, world_id: str, language: str,
        source_kind: str = "", source_id: str = "", rule_id: str = "",
    ) -> Any:
        if adventure_dependencies is None:
            return None
        return adventures.resolve_binding_for_runtime(
            adventure_dependencies, adventure_id, runtime, world_id, language,
            source_kind=source_kind, source_id=source_id, rule_id=rule_id,
        )

    from src.webui.services import content_pack_lock as content_pack_lock_service

    deps = game_preview.GamePreviewDependencies(
        load_rule=load_rule, ruleset_registry=ruleset_registry,
        resolve_adventure_binding=_resolve_binding,
        get_runtimes=lambda: list(plugins.plugins.values()) if plugins else (),
        revision_provider=lambda: getattr(plugins, "mechanics_revision", None) if plugins is not None else None,
        mechanics_available=lambda: plugins is not None,
        package_digest=content_pack_lock_service.package_semantic_digest,
        revision_store=SelectionRevisionStore(),
        load_world_template=load_world_template,
    )
    # Builder contexts and other internal callers may pass extra keys
    # (e.g. owner_uid); preview only consumes its declared inputs.
    return game_preview.preview_game_creation(
        deps,
        rule_id=str(payload.get("rule_id") or ""),
        language=str(payload.get("language") or ""),
        world_id=str(payload.get("world_id") or ""),
        adventure_id=str(payload.get("adventure_id") or ""),
        adventure_source_kind=str(payload.get("adventure_source_kind") or ""),
        adventure_source_id=str(payload.get("adventure_source_id") or ""),
        module_selection=payload.get("module_selection"),
        viewer_is_gm=bool(payload.get("viewer_is_gm", False)),
    )
