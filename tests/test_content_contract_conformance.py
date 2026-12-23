"""Content contract conformance fixtures, diagnostics codes and author exposure (C2)."""

from __future__ import annotations

import ast
import copy
import json
from pathlib import Path
from typing import Any

import pytest

from scripts import content_contract as content_contract_cli
from scripts.validate_content_module import validate_module
from src.content_modules.kind_contracts import kind_contract, registered_kind_contracts
from src.rulesets.builtin import (
    build_default_ruleset_registry,
    default_module_runtime_requirement,
)
from src.rulesets.dnd2024 import Dnd2024Runtime  # noqa: F401 - triggers registration
from src.rulesets.dnd2024.content.catalog import (
    CatalogLoadError,
    DndContentCatalog,
    load_catalog_dir,
    validate_catalog_source,
)
from src.rulesets.dnd2024.content.conformance import load_cases, run_conformance
from src.rulesets.dnd2024.content.contracts import (
    CATALOG_KINDS,
    CatalogContractError,
)
from src.rulesets.dnd2024.content.diagnostics import (
    CATALOG_LOAD_DIAGNOSTIC_CODES,
    DIAGNOSTIC_CODES,
    DIAGNOSTICS,
    FALLBACK_DIAGNOSTIC_CODE,
)
from src.webui.services.module_validation import (
    ModuleValidationDependencies,
    validate_module_package,
)

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = ROOT / "tests" / "fixtures" / "content_contract"

# The 20 content diagnostics defined by the C0-C2 task book (V1 added four
# override/variant codes on top; they are covered by the same fixture check).
BOOK_CONTENT_CODES = frozenset({
    "record_not_object",
    "unknown_field",
    "field_required",
    "field_too_long",
    "invalid_id",
    "invalid_source_ref",
    "invalid_abilities",
    "engine_contract_rejected",
    "invalid_item_category",
    "invalid_ruleset_item_ref",
    "invalid_encounter_difficulty",
    "invalid_encounter_enemies",
    "invalid_encounter_enemy_entry",
    "invalid_encounter_enemy_ref",
    "invalid_encounter_enemy_count",
    "invalid_event_table",
    "invalid_event_table_tiers",
    "invalid_event_table_tier_overlap",
    "invalid_event_table_tier_unreachable",
    "invalid_event_table_tier_missing",
})


def _deps() -> ModuleValidationDependencies:
    return ModuleValidationDependencies(
        ruleset_registry=build_default_ruleset_registry(),
        default_runtime_requirement=default_module_runtime_requirement,
    )


def _make_module(tmp_path: Path, *, records: dict[str, dict[str, Any]]) -> Path:
    plugin_dir = tmp_path / "contract-module"
    catalog_dir = plugin_dir / "packs" / "dnd2024"
    catalog_dir.mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(json.dumps({
        "schema_version": 1,
        "id": "contract-module",
        "name": "Contract Module",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "content_profile": "adventure-module",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "contributes": {},
    }), encoding="utf-8")
    (plugin_dir / "config.schema.json").write_text(
        '{"type": "object", "properties": {}}', encoding="utf-8",
    )
    for filename, record in records.items():
        (catalog_dir / filename).write_text(json.dumps(record), encoding="utf-8")
    return plugin_dir


def _valid_monster() -> dict[str, Any]:
    return {
        "kind": "monster",
        "profile_id": "contract_golem",
        "name": "Contract Golem",
        "source_ref": "module:contract-module",
        "hp": 45,
        "armor_class": 14,
        "speed": 20,
        "abilities": {"str": 16, "dex": 8, "con": 16, "int": 5, "wis": 10, "cha": 5},
        "attacks": [{"id": "slam", "name": "Slam", "damage": "2d8+3", "attack_bonus": 5}],
    }


def _item_record(**overrides: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "item_id": "contract_lantern",
        "name": "Contract Lantern",
        "category": "equipment",
    }
    record.update(overrides)
    return record


def _write_catalog(directory: Path, filename: str, payload: Any) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_text(json.dumps(payload), encoding="utf-8")


# ---- runner, fixtures and coverage ----------------------------------------


def test_conformance_fixtures_all_pass() -> None:
    by_kind = load_cases(FIXTURES_DIR)
    report = run_conformance(FIXTURES_DIR)
    assert report["ok"] is True
    assert report["failed"] == []
    assert report["total"] == sum(len(cases) for cases in by_kind.values())
    assert report["passed"] == report["total"]


def test_fixture_coverage_kinds_and_unique_names() -> None:
    by_kind = load_cases(FIXTURES_DIR)
    supported = {
        contract.kind
        for contract in registered_kind_contracts(owner_runtime="core:dnd2024")
        if contract.support_level == "supported"
    }
    assert set(by_kind) == supported == set(CATALOG_KINDS)
    assert {path.name for path in FIXTURES_DIR.glob("*.json")} == {
        f"{kind}.json" for kind in supported
    }
    covered_codes: set[str] = set()
    for kind, cases in by_kind.items():
        names = [case["name"] for case in cases]
        assert len(names) == len(set(names)), kind
        positives = [case for case in cases if case["expect"]["ok"]]
        negatives = [case for case in cases if not case["expect"]["ok"]]
        assert len(positives) >= 2, kind
        assert len(negatives) >= 3, kind
        covered_codes.update(case["expect"]["code"] for case in negatives)
    load_codes = set(CATALOG_LOAD_DIAGNOSTIC_CODES)
    registered_content_codes = (
        set(DIAGNOSTICS) - {FALLBACK_DIAGNOSTIC_CODE} - load_codes
    )
    assert BOOK_CONTENT_CODES <= registered_content_codes
    assert covered_codes <= set(DIAGNOSTICS)
    assert covered_codes & registered_content_codes == registered_content_codes
    # Variant resolution fixtures cover the high-risk load/resolution codes.
    assert {
        "variant_cycle",
        "variant_self_reference",
        "variant_chain_too_deep",
        "variant_base_unresolved",
        "variant_base_source_missing",
    } <= covered_codes


def test_fixture_cases_cover_variant_and_encounter_override_contexts() -> None:
    by_kind = load_cases(FIXTURES_DIR)
    monster_names = {case["name"] for case in by_kind["monster"]}
    assert {
        "variant_own_source_context",
        "variant_minimal_catalog_resolution",
        "variant_cycle",
        "variant_self_reference",
        "variant_depth_exceeded",
        "variant_unresolved_base",
        "variant_missing_core_source",
        "variant_core_base_with_core",
    } <= monster_names
    encounter_names = {case["name"] for case in by_kind["encounter_profile"]}
    assert {
        "encounter_override_merged_valid",
        "encounter_override_merged_invalid",
    } <= encounter_names
    contexts = [
        case["context"]
        for kind in ("monster", "encounter_profile")
        for case in by_kind[kind]
        if "context" in case
    ]
    assert {context["mode"] for context in contexts} == {
        "record", "catalog", "validate_source",
    }


def test_negative_fixtures_keep_error_type_message_keywords() -> None:
    by_kind = load_cases(FIXTURES_DIR)
    samples = (
        ("item", "unknown_field", "unknown field"),
        ("item", "invalid_item_category", "category"),
        ("monster", "engine_contract_rejected", "hp"),
        ("monster", "invalid_override_field", "overridable"),
        ("encounter_profile", "invalid_override_value", "null"),
        ("event_table", "invalid_event_table_tier_overlap", "overlap"),
    )
    for kind, name, keyword in samples:
        case = next(item for item in by_kind[kind] if item["name"] == name)
        validator = kind_contract(kind, owner_runtime="core:dnd2024").validator
        assert validator is not None
        with pytest.raises(CatalogContractError) as caught:
            validator(copy.deepcopy(case["record"]))
        assert caught.value.code == case["expect"]["code"]
        assert keyword in str(caught.value)


def test_runner_is_strict_with_mismatched_expectations(tmp_path: Path) -> None:
    directory = tmp_path / "fixtures"
    directory.mkdir()
    cases = [
        {"name": "pass_case", "record": _item_record(), "expect": {"ok": True}},
        {
            "name": "unexpected_error",
            "record": _item_record(qty=2),
            "expect": {"ok": True},
        },
        {
            "name": "wrong_code",
            "record": _item_record(qty=2),
            "expect": {"ok": False, "code": "invalid_item_category"},
        },
        {
            "name": "unexpected_pass",
            "record": _item_record(),
            "expect": {"ok": False, "code": "invalid_item_category"},
        },
    ]
    (directory / "item.json").write_text(
        json.dumps({"kind": "item", "cases": cases}), encoding="utf-8",
    )
    report = run_conformance(directory)
    assert report["ok"] is False
    assert report["total"] == 4
    assert report["passed"] == 1
    failed = {item["name"]: item for item in report["failed"]}
    assert set(failed) == {"unexpected_error", "wrong_code", "unexpected_pass"}
    assert failed["unexpected_error"]["expected"] == {"ok": True}
    assert "CatalogContractError[unknown_field]" in failed["unexpected_error"]["actual"]
    assert failed["wrong_code"]["expected"] == {
        "ok": False, "code": "invalid_item_category",
    }
    assert "CatalogContractError[unknown_field]" in failed["wrong_code"]["actual"]
    assert "without raising" in failed["unexpected_pass"]["actual"]


def test_runner_filters_kinds_and_rejects_unknown_kind() -> None:
    by_kind = load_cases(FIXTURES_DIR)
    report = run_conformance(FIXTURES_DIR, ["item"])
    assert report["ok"] is True
    assert report["total"] == len(by_kind["item"])
    with pytest.raises(ValueError, match="no fixtures"):
        run_conformance(FIXTURES_DIR, ["not_a_kind"])


def test_load_cases_rejects_bad_fixture(tmp_path: Path) -> None:
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "broken.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        load_cases(bad)

    unknown_code = tmp_path / "unknown-code"
    unknown_code.mkdir()
    (unknown_code / "item.json").write_text(json.dumps({
        "kind": "item",
        "cases": [{
            "name": "x",
            "record": _item_record(),
            "expect": {"ok": False, "code": "made_up_code"},
        }],
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="not registered"):
        load_cases(unknown_code)


@pytest.mark.parametrize(
    ("context", "match"),
    [
        ("nope", "context must be an object"),
        ({"mode": "bogus"}, "context.mode is invalid"),
        ({"extra": 1}, "unknown context field"),
        ({"mode": "catalog"}, "owner_source is required"),
        ({"mode": "record", "include_core": True}, "only valid in catalog mode"),
        (
            {"mode": "record", "owner_source": "module:m",
             "records": {"item": [_item_record()]}},
            "requires catalog or validate_source mode",
        ),
        (
            {"mode": "catalog", "owner_source": "module:m",
             "records": {"dragon": []}},
            "unknown kind",
        ),
        (
            {"mode": "catalog", "owner_source": "module:m",
             "records": {"item": "nope"}},
            "must be a list",
        ),
    ],
)
def test_load_cases_rejects_bad_context(
    tmp_path: Path, context: Any, match: str,
) -> None:
    directory = tmp_path / "bad-context"
    directory.mkdir()
    (directory / "item.json").write_text(json.dumps({
        "kind": "item",
        "cases": [{
            "name": "x",
            "record": _item_record(),
            "context": context,
            "expect": {"ok": True},
        }],
    }), encoding="utf-8")
    with pytest.raises(ValueError, match=match):
        load_cases(directory)


def test_runner_compares_catalog_load_error_codes(tmp_path: Path) -> None:
    directory = tmp_path / "load-codes"
    directory.mkdir()
    (directory / "monster.json").write_text(json.dumps({
        "kind": "monster",
        "cases": [
            {
                "name": "self_reference_expects_wrong_code",
                "record": {
                    "profile_id": "contract_self",
                    "base": "monster:contract_self",
                },
                "context": {"mode": "catalog", "owner_source": "module:m"},
                "expect": {"ok": False, "code": "variant_cycle"},
            },
            {
                "name": "self_reference_expects_ok",
                "record": {
                    "profile_id": "contract_self",
                    "base": "monster:contract_self",
                },
                "context": {"mode": "catalog", "owner_source": "module:m"},
                "expect": {"ok": True},
            },
        ],
    }), encoding="utf-8")
    report = run_conformance(directory)
    assert report["ok"] is False
    failed = {item["name"]: item for item in report["failed"]}
    assert set(failed) == {
        "self_reference_expects_wrong_code", "self_reference_expects_ok",
    }
    for item in failed.values():
        assert "CatalogLoadError[variant_self_reference]" in item["actual"]


def test_catalog_ast_guard_all_load_errors_declare_registered_codes() -> None:
    source = (
        ROOT / "src" / "rulesets" / "dnd2024" / "content" / "catalog.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)

    class _LoadGuard(ast.NodeVisitor):
        def __init__(self) -> None:
            self.violations: list[str] = []
            self.checked = 0

        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            if isinstance(func, ast.Name) and func.id == "CatalogLoadError":
                self.checked += 1
                keywords = {keyword.arg: keyword.value for keyword in node.keywords}
                code = keywords.get("code")
                if code is None:
                    self.violations.append(f"line {node.lineno}: missing code=")
                elif isinstance(code, ast.Constant) and isinstance(code.value, str):
                    if code.value not in DIAGNOSTICS:
                        self.violations.append(
                            f"line {node.lineno}: unregistered code {code.value!r}"
                        )
                elif (
                    isinstance(code, ast.Attribute)
                    and isinstance(code.value, ast.Name)
                    and code.value.id == "exc"
                    and code.attr == "code"
                ):
                    pass
                else:
                    self.violations.append(
                        f"line {node.lineno}: code must be a registered literal or passthrough"
                    )
            self.generic_visit(node)

    guard = _LoadGuard()
    guard.visit(tree)
    assert guard.checked >= 10
    assert guard.violations == []


# ---- diagnostics registry and AST guard ----------------------------------


def test_diagnostics_registry_and_constructor_compatibility() -> None:
    assert DIAGNOSTIC_CODES == tuple(DIAGNOSTICS)
    assert FALLBACK_DIAGNOSTIC_CODE in DIAGNOSTICS
    assert BOOK_CONTENT_CODES <= set(DIAGNOSTICS)
    for code, summary in DIAGNOSTICS.items():
        assert isinstance(code, str) and code
        assert isinstance(summary, str) and summary.strip()
    error = CatalogContractError("m")
    assert error.code == FALLBACK_DIAGNOSTIC_CODE
    assert str(error) == "m"
    tagged = CatalogContractError("m", code="unknown_field")
    assert tagged.code == "unknown_field"
    assert str(tagged) == "m"


def test_contracts_ast_guard_all_raises_declare_registered_codes() -> None:
    source = (ROOT / "src" / "rulesets" / "dnd2024" / "content" / "contracts.py").read_text(
        encoding="utf-8",
    )
    tree = ast.parse(source)

    class _CallGuard(ast.NodeVisitor):
        def __init__(self) -> None:
            self.functions: list[str] = []
            self.violations: list[str] = []
            self.checked = 0

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self.functions.append(node.name)
            self.generic_visit(node)
            self.functions.pop()

        visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            if isinstance(func, ast.Name) and func.id == "CatalogContractError":
                self.checked += 1
                keywords = {keyword.arg: keyword.value for keyword in node.keywords}
                code = keywords.get("code")
                if code is None:
                    self.violations.append(f"line {node.lineno}: missing code=")
                elif isinstance(code, ast.Constant) and isinstance(code.value, str):
                    if code.value not in DIAGNOSTICS:
                        self.violations.append(
                            f"line {node.lineno}: unregistered code {code.value!r}"
                        )
                elif (
                    isinstance(code, ast.Attribute)
                    and isinstance(code.value, ast.Name)
                    and code.value.id == "exc"
                    and code.attr == "code"
                ):
                    pass
                elif (
                    isinstance(code, ast.Name)
                    and code.id == "code"
                    and self.functions
                    and self.functions[-1] == "_bounded_int"
                ):
                    pass
                else:
                    self.violations.append(
                        f"line {node.lineno}: code must be a registered literal or passthrough"
                    )
            self.generic_visit(node)

    guard = _CallGuard()
    guard.visit(tree)
    assert guard.checked >= 20
    assert guard.violations == []


# ---- CatalogLoadError code propagation -----------------------------------


def test_catalog_load_error_carries_contract_code_and_message(tmp_path: Path) -> None:
    directory = tmp_path / "packs"
    _write_catalog(directory, "items.json", {
        "kind": "item", "item_id": "contract_lantern", "name": "Contract Lantern",
        "category": "equipment", "qty": 2,
    })
    with pytest.raises(CatalogLoadError) as caught:
        load_catalog_dir(directory, source_label="module:contract-pack")
    assert caught.value.code == "unknown_field"
    assert str(caught.value) == (
        "catalog record invalid (items.json): "
        "item record has unknown field: 'qty'"
    )


def test_non_contract_catalog_load_error_has_no_code(tmp_path: Path) -> None:
    directory = tmp_path / "packs"
    directory.mkdir()
    (directory / "broken.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(CatalogLoadError) as caught:
        load_catalog_dir(directory, source_label="module:contract-pack")
    assert caught.value.code == "catalog_json_invalid"


def test_catalog_load_and_variant_errors_carry_registered_codes(tmp_path: Path) -> None:
    from src.rulesets.dnd2024.content.catalog import (
        catalog_from_sources,
        validate_catalog_record,
    )

    def load_code(directory: Path) -> str | None:
        try:
            load_catalog_dir(directory, source_label="module:contract-pack")
        except CatalogLoadError as exc:
            return exc.code
        return None

    assert load_code(tmp_path / "missing") == "catalog_source_not_directory"

    broken = tmp_path / "broken"
    broken.mkdir()
    _write_catalog(broken, "broken.json", [1])
    assert load_code(broken) == "catalog_entry_not_object"
    (broken / "broken.json").write_text("{not json", encoding="utf-8")
    assert load_code(broken) == "catalog_json_invalid"

    unknown = tmp_path / "unknown"
    unknown.mkdir()
    _write_catalog(unknown, "records.json", {"kind": "dragon", "id": "x"})
    assert load_code(unknown) == "catalog_entry_kind_invalid"

    duplicate = tmp_path / "duplicate"
    duplicate.mkdir()
    monster = _valid_monster()
    _write_catalog(duplicate, "records.json", [monster, monster])
    assert load_code(duplicate) == "catalog_duplicate_ref"

    with pytest.raises(CatalogLoadError) as caught:
        validate_catalog_record("dragon", {})
    assert caught.value.code == "catalog_entry_kind_invalid"
    with pytest.raises(CatalogLoadError) as caught:
        validate_catalog_record("item", ["not", "an", "object"])
    assert caught.value.code == "catalog_entry_not_object"
    with pytest.raises(CatalogLoadError) as caught:
        validate_catalog_source([])
    assert caught.value.code == "catalog_validation_input_invalid"

    def variant(profile_id: str, base: object) -> dict[str, Any]:
        return {"profile_id": profile_id, "base": base}

    def resolution_code(monsters: dict[str, dict[str, Any]]) -> str | None:
        try:
            catalog_from_sources([("module:contract-pack", {"monster": monsters})])
        except CatalogLoadError as exc:
            return exc.code
        return None

    assert resolution_code({
        "contract_self": variant("contract_self", "monster:contract_self"),
    }) == "variant_self_reference"
    assert resolution_code({
        "contract_a": variant("contract_a", "monster:contract_b"),
        "contract_b": variant("contract_b", "monster:contract_a"),
    }) == "variant_cycle"
    assert resolution_code({
        "contract_missing": variant("contract_missing", "monster:nope"),
    }) == "variant_base_unresolved"
    assert resolution_code({
        "contract_core": variant(
            "contract_core",
            {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
        ),
    }) == "variant_base_source_missing"
    chain: dict[str, dict[str, Any]] = {"contract_goblin": monster}
    for depth in range(1, 11):
        previous = "contract_goblin" if depth == 1 else f"contract_v{depth - 1}"
        chain[f"contract_v{depth}"] = variant(
            f"contract_v{depth}", f"monster:{previous}",
        )
    assert resolution_code(chain) == "variant_chain_too_deep"
    assert set(CATALOG_LOAD_DIAGNOSTIC_CODES) <= set(DIAGNOSTICS)


def test_module_validation_reports_catalog_load_diagnostic_code(tmp_path: Path) -> None:
    plugin_dir = _make_module(
        tmp_path, records={"items.json": {"kind": "item", **_item_record()}},
    )
    catalog_dir = plugin_dir / "packs" / "dnd2024"
    _write_catalog(catalog_dir, "monsters.json", [
        _valid_monster(),
        {
            "kind": "monster", "profile_id": "contract_cycle_a",
            "base": "monster:contract_cycle_b",
        },
        {
            "kind": "monster", "profile_id": "contract_cycle_b",
            "base": "monster:contract_cycle_a",
        },
    ])
    manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    validation = validate_module_package(
        manifest, deps=_deps(), directory=plugin_dir, require_content_pack=True,
    )
    assert validation.ok is False
    assert [item["code"] for item in validation.diagnostics] == ["variant_cycle"]
    assert validation.diagnostics[0]["directory"] == "dnd2024"


def test_variant_resolution_and_encounter_overrides_keep_codes(tmp_path: Path) -> None:
    variant_dir = tmp_path / "variants"
    base = _valid_monster()
    variant = {
        "kind": "monster",
        "profile_id": "contract_golem_chief",
        "name": "Contract Golem Chief",
        "base": "monster:contract_golem",
        "overrides": {"hp": 10001},
    }
    _write_catalog(variant_dir, "monsters.json", [base, variant])
    source = load_catalog_dir(variant_dir, source_label="module:contract-pack")
    with pytest.raises(CatalogLoadError) as caught:
        DndContentCatalog([source])
    assert caught.value.code == "engine_contract_rejected"
    assert "hp" in str(caught.value)

    encounter_dir = tmp_path / "encounter"
    encounter = {
        "kind": "encounter_profile",
        "encounter_id": "contract_ambush",
        "name": "Contract Ambush",
        "source_ref": "module:contract-pack",
        "difficulty": "standard",
        "enemies": [{
            "ref": "monster:contract_golem",
            "count": 1,
            "overrides": {"hp": 10001},
        }],
    }
    _write_catalog(encounter_dir, "monsters.json", base)
    _write_catalog(encounter_dir, "encounters.json", encounter)
    encounter_source = load_catalog_dir(
        encounter_dir, source_label="module:contract-pack",
    )
    with pytest.raises(CatalogLoadError) as caught:
        validate_catalog_source(encounter_source)
    assert caught.value.code == "engine_contract_rejected"
    assert "hp" in str(caught.value)


# ---- diagnostics reaching author-facing validation reports ----------------


@pytest.mark.parametrize(
    ("record", "expected_code", "keyword"),
    [
        (_item_record(qty=2), "unknown_field", "unknown field"),
        (_item_record(category="weapon"), "invalid_item_category", "category"),
    ],
)
def test_author_validation_reports_carry_diagnostics(
    tmp_path: Path, record: dict[str, Any], expected_code: str, keyword: str,
) -> None:
    plugin_dir = _make_module(
        tmp_path, records={"items.json": {"kind": "item", **record}},
    )
    manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    validation = validate_module_package(
        manifest, deps=_deps(), directory=plugin_dir, require_content_pack=True,
    )
    assert validation.ok is False
    assert any(
        blocker.startswith("ruleset_catalog_invalid:dnd2024:") and keyword in blocker
        for blocker in validation.blockers
    )
    assert len(validation.diagnostics) == 1
    diagnostic = validation.diagnostics[0]
    assert diagnostic["code"] == expected_code
    assert diagnostic["directory"] == "dnd2024"
    assert keyword in diagnostic["message"]
    assert validation.preview()["diagnostics"] == [dict(diagnostic)]
    assert validation.preview()["blockers"] == list(validation.blockers)

    report = validate_module(plugin_dir)
    assert report["ok"] is False
    assert report["diagnostics"] == [dict(diagnostic)]
    assert any(
        error.startswith("catalog dnd2024:") and keyword in error
        for error in report["errors"]
    )


def test_valid_module_keeps_empty_diagnostics(tmp_path: Path) -> None:
    plugin_dir = _make_module(tmp_path, records={"monsters.json": _valid_monster()})
    manifest = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    validation = validate_module_package(
        manifest, deps=_deps(), directory=plugin_dir, require_content_pack=True,
    )
    assert validation.ok is True
    assert validation.blockers == ()
    assert validation.diagnostics == ()
    assert validation.preview()["diagnostics"] == []
    report = validate_module(plugin_dir)
    assert report["ok"] is True
    assert report["errors"] == []
    assert report["diagnostics"] == []
    assert report["catalogs"] == [{"directory": "dnd2024", "records": 1}]


# ---- CLI -----------------------------------------------------------------


def test_cli_conformance_and_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert content_contract_cli.main(["conformance"]) == 0
    text = capsys.readouterr().out
    assert "conformance" in text
    assert "passed" in text

    assert content_contract_cli.main(["conformance", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["failed"] == []
    assert payload["total"] == sum(
        len(cases) for cases in load_cases(FIXTURES_DIR).values()
    )

    assert content_contract_cli.main(["conformance", "--json", "item"]) == 0
    item_payload = json.loads(capsys.readouterr().out)
    assert item_payload["total"] == len(load_cases(FIXTURES_DIR)["item"])


def test_cli_conformance_fails_on_bad_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "broken.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(content_contract_cli, "FIXTURES_DIR", bad)
    assert content_contract_cli.main(["conformance"]) == 1
    assert "conformance error" in capsys.readouterr().err

    assert content_contract_cli.main(["conformance", "not_a_kind"]) == 1
    assert "conformance error" in capsys.readouterr().err
