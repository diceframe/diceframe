"""Project installed plugin content into adventure and D&D catalog sources."""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.adventures import AdventureBundleLoader
from src.adventures.registry import AdventureSource, AdventureSourceRegistry

if TYPE_CHECKING:
    from src.plugin_host.models import PluginRuntime
    from src.rulesets.dnd2024.content.catalog import DndContentCatalog

logger = logging.getLogger("trpg")


def _runtime_is_active(runtime: Any) -> bool:
    """Exclude disabled/failed plugins and those explicitly disabled in config."""

    if str(getattr(runtime, "status", "") or "") in {"disabled", "failed"}:
        return False
    config = getattr(runtime, "config", None)
    return not (isinstance(config, Mapping) and config.get("enabled") is False)


def sync_plugin_adventure_sources(
    registry: AdventureSourceRegistry, runtimes: Iterable[PluginRuntime],
) -> None:
    """Rebuild the registry's plugin sources using declared-only loaders."""

    sources = []
    for runtime in runtimes:
        root = getattr(runtime, "adventure_packages_root", None)
        if root is None or not _runtime_is_active(runtime):
            continue
        sources.append(AdventureSource(
            "plugin",
            str(runtime.manifest.get("id") or ""),
            AdventureBundleLoader(
                root,
                allowed_directory_ids=getattr(runtime, "adventure_package_directories", ()),
            ),
        ))
    registry.sync_plugin_sources(sources)


def load_module_catalogs(
    runtimes: Iterable[PluginRuntime], *, strict: bool = False,
) -> list[tuple[str, Any]]:
    """Load declared catalogs; an invalid catalog is omitted and logged.

    ``strict=True`` (explicit game scopes) propagates the load error instead of
    silently omitting that package's source from the per-game catalog.
    """

    from src.rulesets.dnd2024.content.catalog import load_catalog_dir

    sources: list[tuple[str, Any]] = []
    for runtime in runtimes:
        root = getattr(runtime, "ruleset_catalogs_root", None)
        if root is None or not _runtime_is_active(runtime):
            continue
        label = f"module:{runtime.manifest.get('id') or ''}"
        for directory in getattr(runtime, "ruleset_catalog_directories", ()):
            try:
                source = load_catalog_dir(Path(root) / directory, source_label=label)
            except Exception as exc:
                if strict:
                    from src.engine.module_state import ModuleStateError

                    if isinstance(exc, ModuleStateError):
                        raise
                    raise ModuleStateError(str(exc)) from exc
                logger.warning(
                    "module catalog load failed: %s: %s", label, exc,
                )
                continue
            # The runtime consumes nested {kind: {record_id: record}} sources.
            nested: dict[str, dict[str, Any]] = {}
            for (kind, record_id), record in source.records.items():
                nested.setdefault(str(kind), {})[str(record_id)] = record
            sources.append((source.label, nested))
    return sources


def module_catalog(
    sources: list[tuple[str, Any]], core_sources: Any = None,
) -> DndContentCatalog:
    from src.rulesets.dnd2024.content.catalog import (
        catalog_from_runtime_sources,
        core_catalog_sources,
    )

    return catalog_from_runtime_sources([
        *(sources or []),
        *(core_catalog_sources() if core_sources is None else core_sources),
    ])


def core_l5b_base_sources() -> list[Any]:
    """Canonical L5b core base sources (monster/item/encounter + native spell)."""
    from src.rulesets.dnd2024.content.catalog import core_catalog_sources, core_spell_catalog_source

    return [*core_catalog_sources(), core_spell_catalog_source()]


def build_composed_dnd_sources(
    runtimes: Iterable[PluginRuntime], *,
    ruleset_registry: Any = None,
    custom_records_out: dict[str, dict[str, dict[str, dict[str, Any]]]] | None = None,
    raise_on_composition_failure: bool = False,
) -> tuple[list[Any], list[Any] | None]:
    """Two-tier runtime source projection; ``core:srd`` never enters module sources.

    Fast path (no enabled L5b pack) or strict failure returns
    ``(legacy_module_sources, None)`` so callers keep default core sources.
    When ``custom_records_out`` is passed, a successful composition also fills
    ``{owner_module_id: {custom_kind: {record_id: record}}}`` from the same kernel
    result; any fallback clears it.
    """
    from copy import deepcopy

    from src.content_modules.composition import compose_definitions
    from src.content_modules.composition_types import (
        CompositionPackage, CompositionRequest, CompositionStrategy,
        DefinitionSource, RuntimeTargetMetadata, SourceRecord,
    )
    from src.content_modules.custom_variant_records import build_custom_kind_contract
    from src.content_modules.kind_contracts import registered_kind_contracts
    from src.content_modules.snapshot import canonical_record_bytes
    from src.content_modules.version_requirements import (
        normalize_plugin_requirements, normalize_ruleset_requirements,
    )
    from src.rulesets.builtin import default_module_runtime_requirement
    from src.rulesets.dnd2024.content.catalog import CATALOG_KINDS, validate_composed_catalog_records
    from src.webui.services.module_composition import (
        has_l5b_composition, load_package_material, runtime_is_enabled,
    )

    runtimes_list = list(runtimes)
    enabled = [r for r in runtimes_list if runtime_is_enabled(r)]
    if custom_records_out is not None:
        custom_records_out.clear()
    if not any(has_l5b_composition(getattr(r, "manifest", {}) or {}) for r in enabled):
        return load_module_catalogs(runtimes_list, strict=raise_on_composition_failure), None
    try:
        default_rt = str(default_module_runtime_requirement().get("id") or "")
        materials = []
        for r in runtimes_list:
            m = dict(getattr(r, "manifest", {}) or {})
            is_on = runtime_is_enabled(r)
            if not m.get("id") or (not is_on and not has_l5b_composition(m)):
                continue
            mat = load_package_material(
                m, getattr(r, "directory", None), enabled=is_on,
                default_runtime_id=default_rt, load_catalogs=is_on and bool(m.get("ruleset_catalogs")),
            )
            if mat.blockers:
                raise ValueError(";".join(mat.blockers))
            materials.append(mat)
        targets = sorted(
            {t for m in materials if m.enabled for t in [s.target for s in m.declarations] + [p.target for p in m.patches]},
            key=lambda t: canonical_record_bytes(t.to_dict()),
        )
        extra_kinds = tuple(sorted({s.content_kind for m in materials for s in m.declarations}))
        core_sources = core_l5b_base_sources()
        base_sources = tuple(DefinitionSource(
            label=str(src.label), package_id="",
            records=tuple(
                SourceRecord(kind=k, record_id=str(rid), value=rec, target=None, schema_version=1)
                for (k, rid), rec in sorted(src.records.items())
            ),
            kind_owners={k: default_rt for k, _ in src.records},
        ) for src in core_sources)
        merged: dict[str, dict[str, dict[str, Any]]] = {}
        for target in targets:
            runtime_meta = RuntimeTargetMetadata("host", 1, {}) if target.scope == "host" else None
            if target.scope != "host" and ruleset_registry is not None:
                rt_obj = ruleset_registry.get(target.runtime_id, minimum_version=1)
                raw_caps = getattr(rt_obj, "capabilities", {})
                caps = raw_caps.to_dict() if hasattr(raw_caps, "to_dict") else dict(raw_caps or {})
                runtime_meta = RuntimeTargetMetadata(target.runtime_id, int(getattr(rt_obj, "runtime_version", 1)), caps)
            if runtime_meta is None:
                raise ValueError(f"definition_runtime_unavailable:{target.runtime_id}")
            packages = []
            for mat in materials:
                records: list[SourceRecord] = []
                owners: dict[str, str] = {}
                if mat.enabled:
                    for spec in mat.declarations:
                        owners[spec.content_kind] = f"pack:{mat.package_id}"
                        for rid, rec in sorted(mat.custom_records.get(spec.content_kind, {}).items()):
                            records.append(SourceRecord(
                                kind=spec.content_kind, record_id=str(rid), value=rec,
                                target=spec.target, schema_version=spec.schema_version,
                            ))
                    if target.scope == "ruleset" and target.runtime_id == mat.ruleset_runtime_id:
                        for loaded in mat.legacy_sources:
                            for k in {k for k, _ in loaded.records}:
                                owners[k] = mat.ruleset_runtime_id
                            for (k, rid), rec in sorted(loaded.records.items()):
                                records.append(SourceRecord(kind=k, record_id=str(rid), value=rec, target=None, schema_version=1))
                srcs = (DefinitionSource(
                    label=f"module:{mat.package_id}", package_id=mat.package_id,
                    package_version=mat.package_version, package_digest=mat.package_digest,
                    records=tuple(records), kind_owners=owners,
                ),) if records else ()
                packages.append(CompositionPackage(
                    package_id=mat.package_id, package_version=mat.package_version,
                    package_digest=mat.package_digest,
                    requires_plugins=tuple(normalize_plugin_requirements(mat.manifest)),
                    requires_rulesets=tuple(normalize_ruleset_requirements(mat.manifest)),
                    sources=srcs,
                    contracts=tuple(build_custom_kind_contract(s, mat.package_id, extra_kinds=extra_kinds) for s in mat.declarations),
                    patches=mat.patches if mat.enabled else (), enabled=mat.enabled,
                ))
            is_dnd_target = target.scope == "ruleset" and target.runtime_id == default_rt
            result = compose_definitions(CompositionRequest(
                target=target, runtime=runtime_meta,
                base_sources=base_sources if is_dnd_target else (),
                packages=tuple(packages),
                base_kind_contracts=registered_kind_contracts(owner_runtime=target.runtime_id),
                strategy=CompositionStrategy(require_expected=True),
                post_validate=validate_composed_catalog_records if is_dnd_target else None,
            ))
            if not result.ok or result.blockers:
                blockers = ",".join(str(b) for b in result.blockers[:8]) or "not_ok"
                raise ValueError(f"{target.runtime_id}: {blockers}")
            if custom_records_out is not None:
                for mat in materials:
                    if not mat.enabled:
                        continue
                    for spec in mat.declarations:
                        if spec.target == target:
                            custom_records_out.setdefault(mat.package_id, {}).setdefault(spec.content_kind, {})
            for src in result.resolved_sources:
                for item in src.records:
                    if item.kind in CATALOG_KINDS:
                        if is_dnd_target:
                            merged.setdefault(src.label, {}).setdefault(item.kind, {})[item.record_id] = deepcopy(dict(item.value))
                    elif custom_records_out is not None and src.label.startswith("module:"):
                        owner_id = src.label.removeprefix("module:")
                        custom_records_out.setdefault(owner_id, {}).setdefault(item.kind, {})[str(item.record_id)] = deepcopy(dict(item.value))
        if not any(t.scope == "ruleset" and t.runtime_id == default_rt for t in targets):
            return load_module_catalogs(runtimes_list, strict=raise_on_composition_failure), None
        module_sources = [(label, rows) for label, rows in sorted(merged.items()) if label.startswith("module:") and rows]
        core_composed = [(label, rows) for label, rows in sorted(merged.items()) if not label.startswith("module:") and rows]
        return module_sources, core_composed
    except Exception as exc:
        if custom_records_out is not None:
            custom_records_out.clear()
        if raise_on_composition_failure:
            from src.engine.module_state import ModuleStateError

            if isinstance(exc, ModuleStateError):
                raise
            raise ModuleStateError(str(exc)) from exc
        logger.warning("L5b runtime composition error (%s); falling back to base catalogs", exc)
        return load_module_catalogs(runtimes_list, strict=False), None


def composed_catalog_sources(
    runtimes: Iterable[PluginRuntime], *,
    ruleset_registry: Any = None,
    custom_records_out: dict[str, dict[str, dict[str, dict[str, Any]]]] | None = None,
) -> tuple[list[Any], list[Any] | None]:
    """Public ``(module_sources, composed_core_sources_or_None)`` entry point."""

    return build_composed_dnd_sources(
        runtimes, ruleset_registry=ruleset_registry, custom_records_out=custom_records_out,
    )


def ordered_module_sources(
    catalogs: list[tuple[str, Any]], instance: Any = None,
) -> list[tuple[str, Any]]:
    """Put the bound adventure's owning module first; keep other sources in order."""

    sources = list(catalogs)
    owning = ""
    binding = getattr(instance, "adventure_binding", None)
    if isinstance(binding, dict) and str(binding.get("source_kind") or "") == "plugin":
        owning = str(binding.get("source_id") or "")
    if owning:
        owner_label = f"module:{owning}"
        sources.sort(key=lambda item: 0 if item[0] == owner_label else 1)
    return sources
