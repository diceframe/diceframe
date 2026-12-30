"""C1: machine-readable top-level shape exports for D&D content-pack kinds.

Pins the committed artifacts under ``docs/rulesets/dnd2024/content_pack/schema/``
to the generator byte for byte, checks the honest top-level-only structure
(including the minimal ``base``/``overrides`` variant branch), the index shape,
the ``describe-schema`` CLI, module neutrality and the documentation wording.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import content_contract as content_contract_cli
import src.rulesets.dnd2024  # noqa: F401 - triggers kind-contract registration
from src.content_modules.kind_contract_export import (
    CONTRACT_SCOPE,
    GENERATED_BY,
    INDEX_FILENAME,
    SCHEMA_DIALECT,
    SCHEMA_SCOPE,
    canonical_json,
    contract_index,
    export_documents,
    kind_json_schema,
    schema_filename,
)
from src.content_modules.kind_contracts import kind_contract, registered_kind_contracts
from src.rulesets.dnd2024.content.diagnostics import DIAGNOSTICS
from src.rulesets.dnd2024.content.kind_contracts import DND2024_OWNER_RUNTIME
from src.rulesets.dnd2024.statblock_schema import STATBLOCK_OVERRIDE_KEYS

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_DIR = ROOT / "docs" / "rulesets" / "dnd2024" / "content_pack" / "schema"
SUPPORTED = (
    "monster", "npc_statblock", "item", "encounter_profile", "event_table", "spell",
    "class", "subclass", "class_feature", "feat", "species", "background",
)
DECLARED_ONLY = ("class_extension", "feature", "hazard", "reward", "trap")
EXPECTED_FILES = {INDEX_FILENAME, *(schema_filename(kind) for kind in SUPPORTED)}


def _contract(kind: str):
    return kind_contract(kind, owner_runtime=DND2024_OWNER_RUNTIME)


def _index() -> dict[str, Any]:
    return contract_index(DND2024_OWNER_RUNTIME, diagnostics=DIAGNOSTICS)


def _committed(name: str) -> str:
    return (SCHEMA_DIR / name).read_text(encoding="utf-8")


def test_committed_exports_match_generator_byte_for_byte() -> None:
    documents = export_documents(DND2024_OWNER_RUNTIME, diagnostics=DIAGNOSTICS)
    assert set(documents) == EXPECTED_FILES
    actual_files = {path.name for path in SCHEMA_DIR.iterdir() if path.is_file()}
    assert actual_files == EXPECTED_FILES
    for filename, payload in documents.items():
        # read_text applies universal newlines, so a Windows checkout with
        # core.autocrlf=true still compares equal to the LF generator output.
        committed = (SCHEMA_DIR / filename).read_text(encoding="utf-8")
        assert committed == canonical_json(payload), filename
        assert "\r" not in committed
        assert committed.endswith("\n")


def test_canonical_json_is_sorted_utf8_and_newline_terminated() -> None:
    assert canonical_json({"b": 1, "a": "规则"}) == '{\n  "a": "规则",\n  "b": 1\n}\n'


@pytest.mark.parametrize("kind", SUPPORTED)
def test_schema_is_an_honest_top_level_shape(kind: str) -> None:
    contract = _contract(kind)
    schema = kind_json_schema(contract)
    assert schema["$schema"] == SCHEMA_DIALECT
    assert schema["$id"] == f"diceframe:content-pack:dnd2024:{kind}:v{contract.schema_version}"
    title = schema["title"]
    assert "top-level shape" in title
    assert "not full record validation" in title
    assert kind in title
    assert "full record schema" not in title.lower()
    assert schema["type"] == "object"
    assert schema["additionalProperties"] is False

    assert set(schema["properties"]) == set(contract.keys)
    enums = dict(contract.enums)
    for key, shape in schema["properties"].items():
        if key in enums:
            assert shape == {"enum": sorted(enums[key])}, key
        else:
            assert shape == {}, key

    assert schema["x-diceframe-owner-runtime"] == "core:dnd2024"
    assert schema["x-diceframe-scope"] == SCHEMA_SCOPE == "top-level-keys-only"
    assert schema["x-diceframe-record-id-field"] == contract.record_id_field
    assert contract.validator is not None
    assert schema["x-diceframe-validator"] == (
        f"{contract.validator.__module__}.{contract.validator.__qualname__}"
    )
    note = schema["x-diceframe-note"]
    assert "Top-level shape only" in note
    assert "validator" in note and "conformance fixtures" in note


@pytest.mark.parametrize("kind", SUPPORTED)
def test_required_shape_matches_plain_or_variant_records(kind: str) -> None:
    contract = _contract(kind)
    schema = kind_json_schema(contract)
    if contract.variant is None:
        assert schema["required"] == sorted(contract.required_keys)
        assert "anyOf" not in schema
        return
    variant = contract.variant
    # Variant records are minimal, so the plain required list cannot live at
    # the top level; the two branches mirror the validator's routing.
    assert "required" not in schema
    assert len(schema["anyOf"]) == 2
    plain, variant_branch = schema["anyOf"]
    assert plain["required"] == sorted(contract.required_keys)
    assert plain["not"] == {
        "anyOf": [{"required": ["base"]}, {"required": ["overrides"]}],
    }
    assert variant_branch["required"] == sorted(variant.required_keys)
    assert set(variant_branch["properties"]) == set(variant.allowed_keys)
    assert all(shape == {} for shape in variant_branch["properties"].values())
    assert variant_branch["additionalProperties"] is False
    assert "variant" in schema["x-diceframe-note"]
    assert "abilities" not in variant_branch["required"]


def test_index_describes_every_registered_kind() -> None:
    index = _index()
    assert index["schema_version"] == 1
    assert index["contract_scope"] == CONTRACT_SCOPE == "ruleset_catalog"
    assert index["runtime_id"] == "core:dnd2024"
    assert index["generated_by"] == GENERATED_BY == (
        "scripts/content_contract.py describe-schema --write"
    )
    contracts = {
        contract.kind: contract
        for contract in registered_kind_contracts(owner_runtime=DND2024_OWNER_RUNTIME)
    }
    assert set(index["kinds"]) == set(SUPPORTED) | set(DECLARED_ONLY) == set(contracts)
    assert index["diagnostics"] == {
        code: DIAGNOSTICS[code] for code in sorted(DIAGNOSTICS)
    }
    assert len(index["diagnostics"]) >= 25

    for kind, contract in contracts.items():
        entry = index["kinds"][kind]
        assert entry["kind_namespace"] == f"core:dnd2024:{kind}"
        assert entry["owner_runtime"] == "core:dnd2024"
        assert entry["schema_version"] == contract.schema_version
        assert entry["support_level"] == contract.support_level
        assert entry["base_allowed"] is contract.base_allowed
        if contract.support_level == "declared_only":
            assert entry["validator"] is None
            assert entry["schema"] is None
            assert entry["keys"] == []
            assert entry["required_keys"] == []
            assert entry["enums"] == {}
            assert entry["record_id_field"] == ""
            assert entry["variant"] is None
            continue
        assert entry["record_id_field"] == contract.record_id_field
        assert entry["keys"] == sorted(contract.keys)
        assert entry["required_keys"] == sorted(contract.required_keys)
        assert entry["enums"] == {
            field: sorted(values) for field, values in contract.enums
        }
        assert contract.validator is not None
        assert entry["validator"] == (
            f"{contract.validator.__module__}.{contract.validator.__qualname__}"
        )
        assert entry["schema"] == schema_filename(kind)
        if contract.variant is None:
            assert entry["variant"] is None
        else:
            assert entry["variant"] == {
                "base_key": contract.variant.base_key,
                "overrides_key": contract.variant.overrides_key,
                "allowed_keys": sorted(contract.variant.allowed_keys),
                "required_keys": sorted(contract.variant.required_keys),
                "override_keys": sorted(contract.variant.override_keys),
            }


def test_variant_index_follows_derived_statblock_whitelist_and_s0_keys() -> None:
    index = _index()
    for kind in ("monster", "npc_statblock"):
        entry = index["kinds"][kind]
        assert entry["base_allowed"] is True
        assert entry["variant"]["override_keys"] == sorted(STATBLOCK_OVERRIDE_KEYS)
        assert {"base", "overrides"} <= set(entry["keys"])
        assert "ability_rules" in entry["keys"]
        assert "ability_rules" in entry["variant"]["override_keys"]
        assert not {"profile_id", "statblock_id", "name", "description", "source_ref"} & set(
            entry["variant"]["override_keys"]
        )


def test_declared_only_has_no_schema_and_unknown_runtime_fails_closed() -> None:
    with pytest.raises(ValueError):
        kind_json_schema(_contract("class_extension"))
    with pytest.raises(ValueError):
        contract_index("core:unknown-runtime")
    assert not (SCHEMA_DIR / schema_filename("class_extension")).exists()
    assert (SCHEMA_DIR / schema_filename("spell")).is_file()


def test_cli_describe_schema_prints_index_kind_and_declared_only(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert content_contract_cli.main(["describe-schema"]) == 0
    out = capsys.readouterr().out
    assert out == canonical_json(_index()) == _committed(INDEX_FILENAME)

    assert content_contract_cli.main(["describe-schema", "item"]) == 0
    out = capsys.readouterr().out
    assert out == canonical_json(kind_json_schema(_contract("item")))
    assert out == _committed(schema_filename("item"))

    assert content_contract_cli.main(["describe-schema", "spell"]) == 0
    out = capsys.readouterr().out
    assert out == canonical_json(kind_json_schema(_contract("spell")))
    parsed = json.loads(out)
    assert parsed["x-diceframe-owner-runtime"] == "core:dnd2024"
    entry = _index()["kinds"]["spell"]
    assert entry["support_level"] == "supported"
    assert entry["schema"] == schema_filename("spell")

    assert content_contract_cli.main(["describe-schema", "not_a_kind"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "not_a_kind" in captured.err


def test_cli_write_regenerates_committed_bytes_without_stdout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = tmp_path / "schema"
    monkeypatch.setattr(content_contract_cli, "SCHEMA_DIR", target)
    assert content_contract_cli.main(["describe-schema", "--write"]) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
    written = {path.name for path in target.iterdir() if path.is_file()}
    assert written == EXPECTED_FILES
    for filename in EXPECTED_FILES:
        assert (target / filename).read_text(encoding="utf-8") == _committed(filename)


def test_export_module_imports_only_stdlib_and_content_modules() -> None:
    source = (
        ROOT / "src" / "content_modules" / "kind_contract_export.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert imported  # the guard must not pass vacuously
    for module in imported:
        assert not module.startswith("src.rulesets"), module
        assert not module.startswith("src.webui"), module
        assert module.startswith("src.content_modules.") or module.split(".")[0] in (
            sys.stdlib_module_names
        ), module


def test_extension_docs_describe_top_level_shape_without_overclaiming() -> None:
    cn = (ROOT / "docs" / "plugins" / "EXTENDING_CN.md").read_text(encoding="utf-8")
    en = (ROOT / "docs" / "plugins" / "EXTENDING_EN.md").read_text(encoding="utf-8")
    for needle in (
        "顶层形状", "describe-schema", "conformance", "declared_only", "lore-entry",
        "docs/rulesets/dnd2024/content_pack/schema/",
    ):
        assert needle in cn, needle
    for needle in (
        "top-level shape", "describe-schema", "conformance", "declared_only", "lore-entry",
        "docs/rulesets/dnd2024/content_pack/schema/",
    ):
        assert needle in en, needle
    assert "完整记录 schema" not in cn
    assert "full record schema" not in en.lower()
