"""Author CLI for D&D content pack contract schemas and conformance.

Usage:
    python scripts/content_contract.py describe-schema [kind] [--write]
    python scripts/content_contract.py describe-schema --module <dir> [kind]
    python scripts/content_contract.py conformance [--json] [kind ...]
    python scripts/content_contract.py describe-views [--module <dir>]
    python scripts/content_contract.py views-conformance [--json]
"""

from __future__ import annotations

import argparse
import json
import sys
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
    from src.content_modules.custom_kinds import (
        pack_owner_runtime,
        parse_content_contributions,
    )
    from src.plugin_host.contributions import validate_manifest_contributions

    resolved = module_dir.resolve()
    contribution_validation = validate_manifest_contributions(manifest, directory=resolved)
    content_validation = parse_content_contributions(manifest, directory=resolved)
    blockers = list(dict.fromkeys([
        *contribution_validation.blockers,
        *content_validation.blockers,
    ]))
    if blockers:
        print("describe-schema blockers:", file=sys.stderr)
        for token in blockers:
            print(f"  {token}", file=sys.stderr)
        return 1
    plugin_id = str(manifest.get("id") or "")
    owner_runtime = pack_owner_runtime(plugin_id)
    kinds = {
        declaration.content_kind: {
            "owner_runtime": owner_runtime,
            "support_level": "supported",
            "schema_version": declaration.schema_version,
            "record_id_field": declaration.record_id_field,
            "keys": sorted(declaration.keys),
            "required_keys": sorted(declaration.required_keys),
            "enums": {field: sorted(values) for field, values in declaration.enums},
            "ref_fields": sorted(declaration.ref_fields),
            "base_allowed": False,
        }
        for declaration in sorted(content_validation.declarations, key=lambda item: item.content_kind)
    }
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
    if args.command == "conformance":
        return _conformance(args.kinds, as_json=args.as_json)
    if args.command == "describe-views":
        return _describe_views(args.module)
    if args.command == "views-conformance":
        return _views_conformance(as_json=args.as_json)
    return 2  # pragma: no cover - argparse enforces choices


if __name__ == "__main__":
    raise SystemExit(main())
