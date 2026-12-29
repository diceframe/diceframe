"""Author CLI for D&D content pack contract schemas and conformance.

Usage:
    python scripts/content_contract.py describe-schema [kind] [--write]
    python scripts/content_contract.py describe-schema --module <dir> [kind]
    python scripts/content_contract.py compose --module <dir> [--with-module <dir> ...]
    python scripts/content_contract.py snapshot-diff <old.json> <new.json> [--include-values]
    python scripts/content_contract.py conformance [--json] [kind ...]
    python scripts/content_contract.py describe-views [--module <dir>]
    python scripts/content_contract.py views-conformance [--json]
"""

from __future__ import annotations

import argparse
import json
import sys
from io import TextIOWrapper
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.dnd2024 import Dnd2024Runtime  # noqa: E402,F401 - triggers registration
from src.content_modules.kind_contract_export import (  # noqa: E402
    canonical_json,
    contract_index,
    export_documents,
    kind_json_schema,
)
from src.content_modules.kind_contracts import (  # noqa: E402
    kind_contract,
)
from src.rulesets.dnd2024.content.conformance import run_conformance  # noqa: E402
from src.rulesets.dnd2024.content.diagnostics import DIAGNOSTICS  # noqa: E402
from src.rulesets.dnd2024.content.kind_contracts import (  # noqa: E402
    DND2024_OWNER_RUNTIME,
)
from src.plugin_host.views import (  # noqa: E402
    MAX_VIEW_BINDINGS,
    MAX_VIEW_BYTES,
    MAX_VIEW_DEPTH,
    MAX_VIEW_LIST_ITEMS,
    MAX_VIEW_LOCALE_KEYS,
    MAX_VIEW_LOCALE_VALUE_CHARS,
    MAX_VIEW_NODES,
    MAX_VIEW_SELECT_OPTIONS,
    MAX_VIEW_TABLE_COLS,
    MAX_VIEW_TABLE_ROWS,
    MAX_VIEW_TEMPLATES,
    MAX_VIEW_TEXT_CHARS,
    VIEW_ACTION_TYPES,
    VIEW_COMPONENTS,
    VIEW_COMPONENT_FIELDS,
    VIEW_DIAGNOSTIC_CODES,
    VIEW_NODE_COMMON_FIELDS,
    VIEW_REF_SOURCES,
    VIEW_SURFACES,
    VIEW_VISIBILITIES,
    parse_views_contributions,
)
from src.plugin_host.views.conformance import run_views_conformance  # noqa: E402

FIXTURES_DIR = ROOT / "tests" / "fixtures" / "content_contract"
SCHEMA_DIR = ROOT / "docs" / "rulesets" / "dnd2024" / "content_pack" / "schema"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="D&D content pack contract tooling (top-level shapes and conformance).",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    describe = commands.add_parser(
        "describe-schema",
        help="Print the top-level shape index or one kind's shape (or write the committed files).",
    )
    describe.add_argument(
        "kind", nargs="?",
        help="Optional kind to describe; omit to print the whole index.",
    )
    describe.add_argument(
        "--write", action="store_true",
        help="Regenerate every file under the committed schema directory.",
    )
    describe.add_argument(
        "--module", type=Path, default=None,
        help="Describe the custom content kinds declared by a content-pack directory.",
    )
    compose = commands.add_parser(
        "compose",
        help="Compose custom kinds and explicit definition patches into a resolved snapshot.",
    )
    compose.add_argument("--module", type=Path, required=True)
    compose.add_argument("--with-module", type=Path, action="append", default=[])
    compose.add_argument("--runtime-id", default="")
    compose.add_argument("--priority", action="append", default=[], metavar="PATCH_REF=INT")
    compose.add_argument("--require-expected", action="store_true")
    compose.add_argument("--isolate", action="store_true")
    compose.add_argument("--output", type=Path, default=None)
    diff = commands.add_parser(
        "snapshot-diff",
        help="Compare two resolved definition snapshots.",
    )
    diff.add_argument("old", type=Path)
    diff.add_argument("new", type=Path)
    diff.add_argument("--include-values", action="store_true")
    conformance = commands.add_parser(
        "conformance", help="Run contract conformance fixtures.",
    )
    conformance.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Print the conformance report as JSON.",
    )
    conformance.add_argument(
        "kinds", nargs="*", help="Optional kind filter (default: all fixtures).",
    )
    describe_views = commands.add_parser(
        "describe-views",
        help="Print the declarative views vocabulary (or one pack's declared views).",
    )
    describe_views.add_argument(
        "--module", type=Path, default=None,
        help="Describe the views contributions declared by a content-pack directory.",
    )
    views_conformance = commands.add_parser(
        "views-conformance", help="Run declarative views conformance fixtures.",
    )
    views_conformance.add_argument(
        "--json", action="store_true", dest="as_json",
        help="Print the conformance report as JSON.",
    )
    return parser


def _package_digest(manifest: dict, records: dict, legacy_sources: list) -> str:
    import hashlib
    from src.content_modules.snapshot import canonical_record_bytes

    payload = {
        "manifest": manifest,
        "records": records,
        "catalogs": [
            {f"{kind}:{record_id}": record for (kind, record_id), record in sorted(loaded.records.items())}
            for loaded in legacy_sources
        ],
    }
    return "sha256:" + hashlib.sha256(canonical_record_bytes(payload)).hexdigest()


def _ruleset_catalog_dirs(manifest: dict, resolved: Path) -> list[Path]:
    declared = manifest.get("ruleset_catalogs")
    if declared is None:
        return []
    if not isinstance(declared, list) or not declared:
        raise ValueError("ruleset_catalogs must be a non-empty string array")
    base = resolved.resolve()
    paths: list[Path] = []
    for pattern in declared:
        if not isinstance(pattern, str) or not pattern.strip():
            raise ValueError("ruleset_catalogs entries must be non-empty strings")
        normalized = pattern.strip().replace("\\", "/")
        candidate = Path(normalized)
        if candidate.is_absolute() or any(part in ("..", "") for part in candidate.parts):
            raise ValueError(f"ruleset_catalogs path is unsafe: {normalized}")
        target = base / candidate
        if target.is_symlink() or not target.is_dir():
            raise ValueError(f"ruleset_catalogs directory missing: {normalized}")
        if base not in target.resolve().parents:
            raise ValueError(f"ruleset_catalogs path escapes package: {normalized}")
        paths.append(target.resolve())
    if len({item.parent for item in paths}) != 1:
        raise ValueError("ruleset_catalogs directories must share one parent")
    return sorted(paths, key=lambda item: item.name)


def _default_ruleset_target(material_ruleset_reqs: list[dict], runtime_id: str):
    from src.content_modules.composition_types import CompositionTarget

    matching = next(
        (req for req in material_ruleset_reqs if str(req["id"]) == runtime_id),
        None,
    )
    minimum = int(matching.get("minimum_version", 1)) if matching else 1
    return CompositionTarget("ruleset", runtime_id, minimum)


def _read_composition_material(directory: Path) -> dict:
    from src.content_modules.composition_manifest import parse_composition_package
    from src.content_modules.version_requirements import (
        normalize_plugin_requirements,
        normalize_ruleset_requirements,
    )
    from src.rulesets.module_catalogs import (
        load_declared_module_catalog,
        validate_module_catalog_sources,
    )

    resolved = directory.resolve()
    manifest_path = resolved / "plugin.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("plugin.json must be an object")
    normalize_plugin_requirements(manifest)
    parsed = parse_composition_package(manifest, directory=resolved, allow_extensions=True)
    requires_rulesets = normalize_ruleset_requirements(manifest)
    effective_runtime_id = (
        str(requires_rulesets[0]["id"]) if requires_rulesets else "core:dnd2024"
    )
    package_id = str(manifest.get("id") or "")
    label = f"module:{package_id}"
    legacy_sources: list = []
    catalog_dirs = _ruleset_catalog_dirs(manifest, resolved)
    for path in catalog_dirs:
        legacy_sources.append(load_declared_module_catalog(
            effective_runtime_id, path, source_label=label,
        ))
    if legacy_sources:
        validate_module_catalog_sources(effective_runtime_id, tuple(legacy_sources))
    return {
        "directory": resolved,
        "manifest": manifest,
        "validation": parsed,
        "requires_rulesets": requires_rulesets,
        "effective_runtime_id": effective_runtime_id,
        "legacy_sources": legacy_sources,
        "package_digest": _package_digest(manifest, parsed.records, legacy_sources),
    }


def _runtime_metadata(runtime_id: str):
    from src.content_modules.composition_types import RuntimeTargetMetadata
    from src.rulesets.builtin import build_default_ruleset_registry

    runtime = build_default_ruleset_registry().get(runtime_id)
    return RuntimeTargetMetadata(
        id=runtime_id,
        version=int(runtime.runtime_version),
        capabilities=runtime.capabilities.to_dict(),
    )


def _build_composition_packages(materials: list[dict]) -> list:
    from src.content_modules.composition_types import (
        CompositionPackage,
        DefinitionSource,
        SourceRecord,
    )
    from src.content_modules.custom_variant_records import build_custom_kind_contract
    from src.content_modules.version_requirements import normalize_plugin_requirements

    custom_kinds = tuple(sorted({
        spec.content_kind
        for material in materials
        for spec in material["validation"].declarations
    }))
    packages = []
    for material in materials:
        manifest = material["manifest"]
        validation = material["validation"]
        package_id = str(manifest["id"])
        effective_runtime_id = material["effective_runtime_id"]
        requires_rulesets = material["requires_rulesets"]
        legacy_target = _default_ruleset_target(requires_rulesets, effective_runtime_id)
        records = []
        owners = {}
        for spec in validation.declarations:
            owners[spec.content_kind] = f"pack:{package_id}"
            for record_id, record in sorted(validation.records.get(spec.content_kind, {}).items()):
                records.append(SourceRecord(
                    kind=spec.content_kind,
                    record_id=record_id,
                    value=record,
                    target=spec.target,
                    schema_version=spec.schema_version,
                ))
        for loaded in material["legacy_sources"]:
            for kind in sorted({kind for kind, _ in loaded.records}):
                owners[kind] = effective_runtime_id
            for (kind, record_id), record in sorted(loaded.records.items()):
                records.append(SourceRecord(
                    kind=kind,
                    record_id=str(record_id),
                    value=record,
                    target=legacy_target,
                    schema_version=1,
                ))
        sources = []
        if records:
            sources.append(DefinitionSource(
                label=f"module:{package_id}",
                package_id=package_id,
                package_version=str(manifest.get("version") or "1.0.0"),
                package_digest=material["package_digest"],
                records=tuple(records),
                kind_owners=owners,
            ))
        mechanics_entries = [
            entry for entry in manifest.get("declared_contributions", [])
            if isinstance(entry, dict) and entry.get("kind") == "mechanics"
        ]
        artifact_digest = ""
        if mechanics_entries:
            import hashlib
            from src.content_modules.snapshot import canonical_record_bytes
            artifact_digest = "sha256:" + hashlib.sha256(canonical_record_bytes(sorted(
                str(entry.get("sha256") or "") for entry in mechanics_entries
            ))).hexdigest()
        packages.append(CompositionPackage(
            package_id=package_id,
            package_version=str(manifest.get("version") or "1.0.0"),
            package_digest=material["package_digest"],
            artifact_digest=artifact_digest,
            requires_plugins=tuple(normalize_plugin_requirements(manifest)),
            requires_rulesets=tuple(requires_rulesets),
            sources=tuple(sources),
            contracts=tuple(
                build_custom_kind_contract(spec, package_id, extra_kinds=custom_kinds)
                for spec in validation.declarations
            ),
            patches=validation.patches,
        ))
    return packages


def _select_compose_target(materials: list[dict], runtime_id: str):
    from src.content_modules.composition_types import CompositionTarget

    candidates = [
        target
        for material in materials
        for target in [
            *(spec.target for spec in material["validation"].declarations),
            *(patch.target for patch in material["validation"].patches),
        ]
    ]
    for material in materials:
        if material["legacy_sources"] and not material["validation"].declarations:
            candidates.append(_default_ruleset_target(
                material["requires_rulesets"], material["effective_runtime_id"],
            ))
    if runtime_id:
        matching = next(
            (target for target in candidates if target.scope == "ruleset" and target.runtime_id == runtime_id),
            None,
        )
        if matching is not None:
            return matching
        return _default_ruleset_target(
            [req for m in materials for req in m["requires_rulesets"]], runtime_id,
        ) or CompositionTarget("ruleset", runtime_id)
    domains = {(target.scope, target.runtime_id) for target in candidates}
    if len(domains) > 1:
        raise ValueError("multiple target domains; pass --runtime-id")
    return candidates[0] if candidates else CompositionTarget("host")


def _core_base_sources() -> tuple:
    from src.content_modules.composition_types import DefinitionSource, SourceRecord
    from src.rulesets.dnd2024.content.catalog import core_catalog_sources

    return tuple(
        DefinitionSource(
            label=source.label,
            records=tuple(
                SourceRecord(kind=kind, record_id=str(record_id), value=record)
                for (kind, record_id), record in source.records.items()
            ),
            kind_owners={kind: DND2024_OWNER_RUNTIME for kind, _ in source.records},
        )
        for source in core_catalog_sources()
    )


def _compose_command(args) -> int:
    from src.content_modules.composition import compose_definitions, compose_definitions_isolated
    from src.content_modules.composition_types import CompositionRequest, CompositionStrategy
    from src.content_modules.snapshot import snapshot_json
    from src.rulesets.dnd2024.content.catalog import validate_composed_catalog_records
    from src.rulesets.dnd2024.content.kind_contracts import DND2024_KIND_CONTRACTS

    try:
        materials = [
            _read_composition_material(path)
            for path in [args.module, *args.with_module]
        ]
        blockers = sorted({item for material in materials for item in material["validation"].blockers})
        if blockers:
            sys.stdout.write(canonical_json({"ok": False, "blockers": blockers, "snapshot": None}))
            return 1
        target = _select_compose_target(materials, args.runtime_id)
        packages = _build_composition_packages(materials)
        overrides = {}
        for item in args.priority:
            if "=" not in item:
                raise ValueError(f"invalid --priority: {item}")
            key, raw_value = item.rsplit("=", 1)
            overrides[key] = int(raw_value)
        strategy = CompositionStrategy(
            priority_overrides=overrides,
            require_expected=bool(args.require_expected),
            isolate_invalid=bool(args.isolate),
        )
        runtime_id = target.runtime_id if target.scope == "ruleset" else "core:dnd2024"
        runtime = _runtime_metadata(runtime_id)
        base_sources = (
            _core_base_sources()
            if target.scope == "ruleset" and runtime_id == DND2024_OWNER_RUNTIME
            else ()
        )
        request = CompositionRequest(
            target=target,
            runtime=runtime,
            base_sources=base_sources,
            packages=tuple(packages),
            base_kind_contracts=tuple(DND2024_KIND_CONTRACTS),
            strategy=strategy,
            post_validate=(
                validate_composed_catalog_records
                if target.scope == "ruleset" and runtime_id == DND2024_OWNER_RUNTIME
                else None
            ),
        )
        result = compose_definitions_isolated(request) if args.isolate else compose_definitions(request)
    except Exception as exc:
        code = getattr(exc, "code", None)
        blocker = str(code) if code else str(getattr(exc, "token", "") or f"definition_patch_entry_invalid:{type(exc).__name__}")
        sys.stdout.write(canonical_json({
            "ok": False,
            "blockers": [blocker],
            "snapshot": None,
        }))
        return 1
    if args.output is not None and result.ok and result.snapshot is not None:
        args.output.write_text(snapshot_json(result.snapshot), encoding="utf-8", newline="\n")
    sys.stdout.write(canonical_json(result.to_dict()))
    return 0 if result.ok else 1


def _snapshot_diff_command(args) -> int:
    from src.content_modules.composition_types import SpecError
    from src.content_modules.snapshot import snapshot_diff

    try:
        diff = snapshot_diff(
            args.old.read_text(encoding="utf-8"),
            args.new.read_text(encoding="utf-8"),
            include_values=bool(args.include_values),
        )
    except (OSError, SpecError) as exc:
        sys.stderr.write(f"snapshot-diff error: {exc}\n")
        return 2
    sys.stdout.write(canonical_json(diff))
    return 0


def _describe_pack_schema(module_dir: Path, kind: str | None) -> int:
    manifest_path = module_dir / "plugin.json"
    if not manifest_path.is_file():
        print(f"describe-schema error: missing plugin.json in {module_dir}", file=sys.stderr)
        return 1
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"describe-schema error: invalid plugin.json: {exc}", file=sys.stderr)
        return 1
    if not isinstance(manifest, dict):
        print("describe-schema error: plugin.json must be an object", file=sys.stderr)
        return 1
    from src.content_modules.composition_manifest import parse_composition_package
    from src.content_modules.custom_kinds import pack_owner_runtime

    resolved = module_dir.resolve()
    validation = parse_composition_package(manifest, directory=resolved, allow_extensions=True)
    if validation.blockers:
        print("describe-schema blockers:", file=sys.stderr)
        for token in validation.blockers:
            print(f"  {token}", file=sys.stderr)
        return 1
    plugin_id = str(manifest.get("id") or "")
    owner_runtime = pack_owner_runtime(plugin_id)
    kinds = {}
    for spec in sorted(validation.declarations, key=lambda item: item.content_kind):
        entry: dict = {
            "owner_runtime": owner_runtime,
            "support_level": "supported",
            "schema_version": spec.schema_version,
            "record_id_field": spec.record_id_field,
            "keys": sorted(spec.keys),
            "required_keys": sorted(spec.required_keys),
            "enums": {field: sorted(values) for field, values in spec.enums},
            "ref_fields": sorted(spec.ref_fields),
            "base_allowed": spec.variant is not None,
        }
        if spec.variant is not None:
            entry["variant"] = {
                "base_key": spec.variant.base_key,
                "overrides_key": spec.variant.overrides_key,
                "allowed_keys": list(spec.variant.allowed_keys),
                "required_keys": list(spec.variant.required_keys),
                "override_keys": sorted(spec.variant.override_keys),
            }
        if spec.composition is not None:
            entry["composition"] = {
                "patch_fields": sorted(spec.composition.patch_fields),
                "patch_operations": sorted(spec.composition.patch_operations),
                "allow_tombstone": spec.composition.allow_tombstone,
            }
        kinds[spec.content_kind] = entry
    if kind is not None:
        if kind not in kinds:
            print(f"unknown kind: {kind}", file=sys.stderr)
            return 1
        kinds = {kind: kinds[kind]}
    sys.stdout.write(canonical_json({
        "contract_scope": "pack-top-level-shape",
        "plugin_id": plugin_id,
        "kinds": kinds,
    }))
    return 0


def _describe_schema(
    kind: str | None, *, write: bool, module: Path | None = None,
) -> int:
    if module is not None:
        if write:
            print(
                "describe-schema error: --module and --write are mutually exclusive",
                file=sys.stderr,
            )
            return 1
        return _describe_pack_schema(module, kind)
    if write:
        try:
            documents = export_documents(
                DND2024_OWNER_RUNTIME, diagnostics=DIAGNOSTICS,
            )
        except ValueError as exc:
            print(f"describe-schema error: {exc}", file=sys.stderr)
            return 1
        SCHEMA_DIR.mkdir(parents=True, exist_ok=True)
        for filename, payload in documents.items():
            (SCHEMA_DIR / filename).write_text(
                canonical_json(payload), encoding="utf-8", newline="\n",
            )
        return 0
    try:
        index = contract_index(DND2024_OWNER_RUNTIME, diagnostics=DIAGNOSTICS)
    except ValueError as exc:
        print(f"describe-schema error: {exc}", file=sys.stderr)
        return 1
    if kind is None:
        sys.stdout.write(canonical_json(index))
        return 0
    try:
        contract = kind_contract(kind, owner_runtime=DND2024_OWNER_RUNTIME)
    except KeyError:
        print(f"unknown kind: {kind}", file=sys.stderr)
        return 1
    if contract.support_level == "declared_only":
        sys.stdout.write(canonical_json(index["kinds"][contract.kind]))
        return 0
    sys.stdout.write(canonical_json(kind_json_schema(contract)))
    return 0


def _conformance(kinds: list[str], *, as_json: bool) -> int:
    try:
        report = run_conformance(FIXTURES_DIR, kinds or None)
    except ValueError as exc:
        print(f"conformance error: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        status = "OK" if report["ok"] else "FAILED"
        print(f"[{status}] conformance: {report['passed']}/{report['total']} passed")
        for item in report["failed"]:
            print(
                f"  failed: {item['kind']}/{item['name']}: "
                f"expected {item['expected']}, actual {item['actual']}"
            )
    return 0 if report["ok"] else 1


def _views_vocabulary() -> dict:
    return {
        "contract_scope": "declarative-views-v1",
        "components": {
            name: sorted(VIEW_COMPONENT_FIELDS[name]) for name in VIEW_COMPONENTS
        },
        "common_node_fields": sorted(VIEW_NODE_COMMON_FIELDS),
        "surfaces": list(VIEW_SURFACES),
        "visibilities": list(VIEW_VISIBILITIES),
        "ref_sources": sorted(VIEW_REF_SOURCES),
        "action_types": sorted(VIEW_ACTION_TYPES),
        "limits": {
            "max_nodes": MAX_VIEW_NODES,
            "max_depth": MAX_VIEW_DEPTH,
            "max_text_chars": MAX_VIEW_TEXT_CHARS,
            "max_list_items": MAX_VIEW_LIST_ITEMS,
            "max_table_rows": MAX_VIEW_TABLE_ROWS,
            "max_table_cols": MAX_VIEW_TABLE_COLS,
            "max_select_options": MAX_VIEW_SELECT_OPTIONS,
            "max_templates": MAX_VIEW_TEMPLATES,
            "max_bindings": MAX_VIEW_BINDINGS,
            "max_bytes": MAX_VIEW_BYTES,
            "max_locale_keys": MAX_VIEW_LOCALE_KEYS,
            "max_locale_value_chars": MAX_VIEW_LOCALE_VALUE_CHARS,
        },
        "diagnostics": list(VIEW_DIAGNOSTIC_CODES),
    }


def _describe_views(module: Path | None) -> int:
    if module is None:
        sys.stdout.write(canonical_json(_views_vocabulary()))
        return 0
    manifest_path = module / "plugin.json"
    if not manifest_path.is_file():
        print(f"describe-views error: missing plugin.json in {module}", file=sys.stderr)
        return 1
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        print(f"describe-views error: invalid plugin.json: {exc}", file=sys.stderr)
        return 1
    if not isinstance(manifest, dict):
        print("describe-views error: plugin.json must be an object", file=sys.stderr)
        return 1
    validation = parse_views_contributions(manifest, directory=module)
    if validation.blockers:
        print("describe-views blockers:", file=sys.stderr)
        for blocker in validation.blockers:
            print(f"  {blocker}", file=sys.stderr)
        return 1
    sys.stdout.write(canonical_json({
        "contract_scope": "pack-views",
        "plugin_id": str(manifest.get("id") or ""),
        "views": [item.to_summary() for item in validation.contributions],
    }))
    return 0


def _views_conformance(*, as_json: bool) -> int:
    try:
        report = run_views_conformance(FIXTURES_DIR / "views")
    except ValueError as exc:
        print(f"views-conformance error: {exc}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        status = "OK" if report["passed"] == report["total"] else "FAILED"
        print(f"[{status}] views-conformance: {report['passed']}/{report['total']} passed")
        for item in report["failures"]:
            print(
                f"  failed: {item['name']}: expected {item.get('expected')}, "
                f"actual {item.get('blockers')}"
            )
    return 0 if report["passed"] == report["total"] else 1


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "describe-schema":
        return _describe_schema(args.kind, write=args.write, module=args.module)
    if args.command == "compose":
        return _compose_command(args)
    if args.command == "snapshot-diff":
        return _snapshot_diff_command(args)
    if args.command == "conformance":
        return _conformance(args.kinds, as_json=args.as_json)
    if args.command == "describe-views":
        return _describe_views(args.module)
    if args.command == "views-conformance":
        return _views_conformance(as_json=args.as_json)
    return 2  # pragma: no cover - argparse enforces choices


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    raise SystemExit(main())
