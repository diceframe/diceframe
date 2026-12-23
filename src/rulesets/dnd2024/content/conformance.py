"""Conformance runner for D&D content pack catalog contract fixtures.

Fixtures live under ``tests/fixtures/content_contract/<kind>.json``.  By
default a case is a record-level check through the same ``kind_contract``
validator used by the runtime and compares success (an object result) or the
stable ``CatalogContractError.code``.  A case may declare a ``context`` to
exercise source-scoped record validation (``owner_source``) or catalog-level
paths:

- ``mode="record"`` (default): validate the record with ``owner_source``;
- ``mode="catalog"``: validate records into a source, then build a strict
  catalog (variant resolution: cycles, depth, unresolved/missing bases);
- ``mode="validate_source"``: run offline ``validate_catalog_source`` (variant
  resolution plus merged encounter-override validation, with core SRD injected).

It does not read module manifests, plugin.json or the web UI.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.content_modules.kind_contracts import kind_contract
from src.rulesets.dnd2024.content.catalog import (
    CatalogLoadError,
    CatalogSource,
    catalog_from_sources,
    core_catalog_sources,
    validate_catalog_record,
    validate_catalog_source,
)
from src.rulesets.dnd2024.content.contracts import CATALOG_KINDS, CatalogContractError
from src.rulesets.dnd2024.content.diagnostics import DIAGNOSTICS

_CASE_KEYS = frozenset({"name", "record", "expect", "context"})
_EXPECT_KEYS = frozenset({"ok", "code"})
_CONTEXT_KEYS = frozenset({"mode", "owner_source", "records", "include_core"})
_CONTEXT_MODES = ("record", "catalog", "validate_source")
_DEFAULT_CONTEXT = {
    "mode": "record",
    "owner_source": "",
    "records": {},
    "include_core": False,
}


def _fail(message: str) -> None:
    raise ValueError(message)


def _normalize_context(raw: Any, where: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        _fail(f"{where}: context must be an object")
    extra = sorted(set(raw) - _CONTEXT_KEYS)
    if extra:
        _fail(f"{where}: unknown context field {extra[0]!r}")
    mode = raw.get("mode", "record")
    if mode not in _CONTEXT_MODES:
        _fail(f"{where}: context.mode is invalid: {mode!r}")
    owner_source = raw.get("owner_source", "")
    if not isinstance(owner_source, str):
        _fail(f"{where}: context.owner_source must be a string")
    if mode != "record" and not owner_source.strip():
        _fail(f"{where}: context.owner_source is required for mode {mode!r}")
    include_core = raw.get("include_core", False)
    if not isinstance(include_core, bool):
        _fail(f"{where}: context.include_core must be a boolean")
    if include_core and mode != "catalog":
        _fail(f"{where}: context.include_core is only valid in catalog mode")
    raw_records = raw.get("records", {})
    if not isinstance(raw_records, dict):
        _fail(f"{where}: context.records must be an object keyed by kind")
    records: dict[str, list[dict[str, Any]]] = {}
    for record_kind, items in raw_records.items():
        if record_kind not in CATALOG_KINDS:
            _fail(f"{where}: context.records has unknown kind {record_kind!r}")
        if not isinstance(items, list):
            _fail(f"{where}: context.records[{record_kind!r}] must be a list")
        for item in items:
            if not isinstance(item, dict):
                _fail(f"{where}: context.records[{record_kind!r}] entries must be objects")
        records[record_kind] = list(items)
    if mode == "record" and records:
        _fail(f"{where}: context.records requires catalog or validate_source mode")
    return {
        "mode": mode,
        "owner_source": owner_source,
        "records": records,
        "include_core": include_core,
    }


def load_cases(cases_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """Load and structurally validate every fixture file in ``cases_dir``.

    A malformed file, duplicate kind, duplicate case name, missing field,
    malformed context or unknown expected diagnostic code raises ``ValueError``
    (bad fixture, not a failed case).
    """

    root = Path(cases_dir)
    if not root.is_dir():
        _fail(f"conformance fixtures directory not found: {root}")
    loaded: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(root.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            _fail(f"{path.name}: invalid JSON: {exc}")
        if not isinstance(payload, dict):
            _fail(f"{path.name}: fixture file must be an object")
        kind = payload.get("kind")
        if not isinstance(kind, str) or not kind:
            _fail(f"{path.name}: kind must be a non-empty string")
        if kind not in CATALOG_KINDS:
            _fail(f"{path.name}: unknown catalog kind {kind!r}")
        if kind in loaded:
            _fail(f"{path.name}: duplicate fixture kind {kind!r}")
        raw_cases = payload.get("cases")
        if not isinstance(raw_cases, list) or not raw_cases:
            _fail(f"{path.name}: cases must be a non-empty list")
        cases: list[dict[str, Any]] = []
        names: set[str] = set()
        for index, case in enumerate(raw_cases):
            where = f"{path.name}: cases[{index}]"
            if not isinstance(case, dict):
                _fail(f"{where}: case must be an object")
            extra = sorted(set(case) - _CASE_KEYS)
            if extra:
                _fail(f"{where}: unknown case field {extra[0]!r}")
            if "name" not in case or "record" not in case or "expect" not in case:
                _fail(f"{where}: case requires name, record and expect")
            name = case.get("name")
            if not isinstance(name, str) or not name.strip():
                _fail(f"{where}: name must be a non-empty string")
            if name in names:
                _fail(f"{where}: duplicate case name {name!r}")
            names.add(name)
            expect = case.get("expect")
            if not isinstance(expect, dict):
                _fail(f"{where}: expect must be an object")
            extra_expect = sorted(set(expect) - _EXPECT_KEYS)
            if extra_expect:
                _fail(f"{where}: unknown expect field {extra_expect[0]!r}")
            ok = expect.get("ok")
            if not isinstance(ok, bool):
                _fail(f"{where}: expect.ok must be a boolean")
            normalized_expect: dict[str, Any] = {"ok": ok}
            if ok:
                if "code" in expect:
                    _fail(f"{where}: positive case must not declare expect.code")
            else:
                code = expect.get("code")
                if not isinstance(code, str) or not code:
                    _fail(f"{where}: negative case requires expect.code")
                if code not in DIAGNOSTICS:
                    _fail(f"{where}: expect.code {code!r} is not registered")
                normalized_expect["code"] = code
            normalized_case: dict[str, Any] = {
                "name": name,
                "record": case["record"],
                "expect": normalized_expect,
            }
            if "context" in case:
                normalized_case["context"] = _normalize_context(
                    case["context"], where,
                )
            cases.append(normalized_case)
        loaded[kind] = cases
    if not loaded:
        _fail(f"no fixture files found in {root}")
    return loaded


def _actual_error(exc: BaseException) -> str:
    code = getattr(exc, "code", None)
    if code is not None:
        return f"{type(exc).__name__}[{code}]: {exc}"
    return f"{type(exc).__name__}: {exc}"


def _source_from_context(
    kind: str, record: Any, context: dict[str, Any],
) -> CatalogSource:
    owner_source = str(context["owner_source"])
    raw_by_kind: dict[str, list[Any]] = {
        record_kind: list(items)
        for record_kind, items in context["records"].items()
    }
    raw_by_kind.setdefault(kind, []).append(record)
    normalized: dict[tuple[str, str], dict[str, Any]] = {}
    for record_kind, raw_records in raw_by_kind.items():
        record_contract = kind_contract(
            record_kind, owner_runtime="core:dnd2024",
        )
        id_field = record_contract.record_id_field
        for raw in raw_records:
            validated = validate_catalog_record(
                record_kind, raw, owner_source=owner_source,
            )
            record_id = str(validated[id_field])
            key = (record_kind, record_id)
            if key in normalized:
                raise CatalogLoadError(
                    f"catalog duplicate ref in {owner_source}: "
                    f"{record_kind}:{record_id}",
                    code="catalog_duplicate_ref",
                )
            normalized[key] = validated
    return CatalogSource(label=owner_source, records=normalized)


def _run_case(
    contract: Any, kind: str, record: Any, context: dict[str, Any],
) -> Any:
    mode = str(context["mode"])
    owner_source = str(context["owner_source"])
    if mode == "record":
        return contract.validate(copy.deepcopy(record), owner_source=owner_source)
    source = _source_from_context(kind, record, context)
    if mode == "validate_source":
        validate_catalog_source(source)
        return source
    sources: list[Any] = [source]
    if context["include_core"]:
        sources.extend(core_catalog_sources())
    return catalog_from_sources(sources)


def run_conformance(
    cases_dir: Path,
    kinds: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Run fixture cases and report per-case pass/fail without raising on a fail."""

    by_kind = load_cases(cases_dir)
    if kinds is None:
        requested = sorted(by_kind)
    else:
        requested = list(dict.fromkeys(str(kind) for kind in kinds))
        missing = [kind for kind in requested if kind not in by_kind]
        if missing:
            _fail(f"no fixtures for kind(s): {', '.join(missing)}")

    failed: list[dict[str, Any]] = []
    total = 0
    passed = 0
    for kind in requested:
        contract = kind_contract(kind, owner_runtime="core:dnd2024")
        if contract.validator is None:
            _fail(f"kind {kind!r} has no validator")
        for case in by_kind[kind]:
            total += 1
            expect = case["expect"]
            context = case.get("context") or _DEFAULT_CONTEXT
            actual: str | None = None
            try:
                result = _run_case(
                    contract, kind, case["record"], context,
                )
            except (CatalogContractError, CatalogLoadError) as exc:
                code = getattr(exc, "code", None)
                if expect["ok"]:
                    actual = f"raised {_actual_error(exc)}"
                elif code != expect["code"]:
                    actual = f"raised {_actual_error(exc)}"
            except Exception as exc:  # noqa: BLE001 - surface unexpected validator errors as failures
                actual = f"raised {_actual_error(exc)}"
            else:
                if expect["ok"]:
                    if context["mode"] == "record" and not isinstance(result, dict):
                        actual = f"returned {type(result).__name__} instead of an object"
                else:
                    actual = "returned without raising"
            if actual is None:
                passed += 1
            else:
                failed.append({
                    "kind": kind,
                    "name": case["name"],
                    "expected": copy.deepcopy(expect),
                    "actual": actual,
                })
    return {
        "ok": not failed,
        "total": total,
        "passed": passed,
        "failed": failed,
    }


__all__ = ["load_cases", "run_conformance"]
