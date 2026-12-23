"""Conformance runner for D&D content pack catalog contract fixtures.

Fixtures live under ``tests/fixtures/content_contract/<kind>.json`` and are
record-level cases: the runner validates each record through the same
``kind_contract`` validator used by the runtime and compares either success
(an object result) or the stable ``CatalogContractError.code``.  It does not
read module manifests, plugin.json or the web UI.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.content_modules.kind_contracts import kind_contract
from src.rulesets.dnd2024.content.contracts import CATALOG_KINDS, CatalogContractError
from src.rulesets.dnd2024.content.diagnostics import DIAGNOSTICS

_CASE_KEYS = frozenset({"name", "record", "expect"})
_EXPECT_KEYS = frozenset({"ok", "code"})


def _fail(message: str) -> None:
    raise ValueError(message)


def load_cases(cases_dir: Path) -> dict[str, list[dict[str, Any]]]:
    """Load and structurally validate every fixture file in ``cases_dir``.

    A malformed file, duplicate kind, duplicate case name, missing field or
    unknown expected diagnostic code raises ``ValueError`` (bad fixture, not a
    failed case).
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
            cases.append({
                "name": name,
                "record": case["record"],
                "expect": normalized_expect,
            })
        loaded[kind] = cases
    if not loaded:
        _fail(f"no fixture files found in {root}")
    return loaded


def _actual_error(exc: BaseException) -> str:
    if isinstance(exc, CatalogContractError):
        return f"CatalogContractError[{exc.code}]: {exc}"
    return f"{type(exc).__name__}: {exc}"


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
        validator = contract.validator
        if validator is None:
            _fail(f"kind {kind!r} has no validator")
        for case in by_kind[kind]:
            total += 1
            expect = case["expect"]
            actual: str | None = None
            try:
                result = validator(copy.deepcopy(case["record"]))
            except CatalogContractError as exc:
                if expect["ok"]:
                    actual = f"raised {_actual_error(exc)}"
                elif exc.code != expect["code"]:
                    actual = f"raised {_actual_error(exc)}"
            except Exception as exc:  # noqa: BLE001 - surface unexpected validator errors as failures
                actual = f"raised {_actual_error(exc)}"
            else:
                if expect["ok"]:
                    if not isinstance(result, dict):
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
