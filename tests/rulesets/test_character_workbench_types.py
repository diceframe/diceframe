"""Drift and mapping checks for the generated workbench TypeScript types (CWB-S1)."""

from __future__ import annotations

import copy
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts.rulesets import generate_character_workbench_types as gen
from src.rulesets.dnd2024.character.authoring.contracts import contract_schema

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "rulesets" / "generate_character_workbench_types.py"
TYPES_PATH = ROOT / "frontend-v3" / "src" / "features" / "rulesets" / "workbench" / "types.gen.ts"


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=ROOT,
    )


def _schema(
    models: dict[str, Any],
    *,
    enums: dict[str, list[str]] | None = None,
    error_codes: dict[str, int] | None = None,
    issue_codes: list[str] | None = None,
    plan_affecting_fields: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "schema": "diceframe.character_workbench.contract",
        "contract_version": 1,
        "enums": enums or {},
        "error_codes": error_codes if error_codes is not None else {"invalid_request": 400},
        "issue_codes": issue_codes if issue_codes is not None else ["ability_roll_required"],
        "plan_affecting_fields": (
            plan_affecting_fields if plan_affecting_fields is not None else ["class_ref"]
        ),
        "models": models,
    }


def _union_members(text: str, name: str) -> list[str]:
    match = re.search(rf"^export type {name} = (.+)$", text, re.MULTILINE)
    assert match is not None, name
    return re.findall(r"'((?:[^'\\]|\\.)*)'", match.group(1))


def test_generated_types_match_contract_schema() -> None:
    schema = contract_schema()
    stored = TYPES_PATH.read_text(encoding="utf-8")
    assert gen.render_types(schema) == stored
    assert stored.startswith("// AUTO-GENERATED")
    assert "\r" not in stored
    assert stored.endswith("\n")
    assert len(stored.splitlines()) <= 500
    assert gen.DEFAULT_OUTPUT_PATH == TYPES_PATH

    completed = _run_cli("--check")
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_generated_types_cover_contract_surface() -> None:
    schema = contract_schema()
    text = TYPES_PATH.read_text(encoding="utf-8")
    version = schema["contract_version"]

    assert f"export const WORKBENCH_CONTRACT_VERSION = {version} as const" in text

    for name, members in schema["enums"].items():
        assert _union_members(text, name) == members, name

    assert _union_members(text, "WorkbenchErrorCode") == sorted(schema["error_codes"])
    assert _union_members(text, "IssueCode") == list(schema["issue_codes"])
    assert _union_members(text, "PlanAffectingField") == list(
        schema["plan_affecting_fields"]
    )

    for name in schema["models"]:
        declared = (
            f"export interface {name} {{" in text
            or f"export interface {name}<" in text
            or f"export type {name} =" in text
        )
        assert declared, name

    assert "export interface WorkbenchSuccess<T = unknown> {" in text
    assert "  result: T\n" in text


def test_generator_write_and_check_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "types.gen.ts"
    expected = gen.render_types(contract_schema())

    written = _run_cli("--write", "--path", str(target))
    assert written.returncode == 0, written.stdout + written.stderr
    assert target.read_text(encoding="utf-8") == expected

    checked = _run_cli("--check", "--path", str(target))
    assert checked.returncode == 0, checked.stdout + checked.stderr

    target.write_text(expected + "// drift\n", encoding="utf-8", newline="\n")
    drifted = _run_cli("--check", "--path", str(target))
    assert drifted.returncode == 1
    assert "types.gen.ts" in drifted.stdout
    assert "// drift" in drifted.stdout
    assert "\n+" in drifted.stdout or drifted.stdout.startswith("---")


def test_generator_is_deterministic() -> None:
    schema = contract_schema()
    first = gen.render_types(schema)
    second = gen.render_types(contract_schema())
    assert first == second
    assert "\r" not in first

    reordered = copy.deepcopy(schema)
    for model in reordered["models"].values():
        local = model.get("$defs")
        if isinstance(local, dict):
            model["$defs"] = {key: local[key] for key in reversed(list(local))}
    reordered["models"] = {
        key: reordered["models"][key] for key in reversed(list(reordered["models"]))
    }
    assert gen.render_types(reordered) == first


def test_generator_fails_closed_on_unsupported_keywords() -> None:
    with pytest.raises(ValueError) as one_of:
        gen.render_types(
            _schema(
                {
                    "Bad": {
                        "type": "object",
                        "properties": {"x": {"oneOf": [{"type": "string"}]}},
                    },
                }
            )
        )
    assert "oneOf" in str(one_of.value)
    assert "x" in str(one_of.value)

    with pytest.raises(ValueError, match="allOf"):
        gen.render_types(
            _schema(
                {
                    "Bad": {
                        "type": "object",
                        "properties": {"x": {"allOf": [{"type": "string"}]}},
                    },
                }
            )
        )

    with pytest.raises(ValueError, match="patternProperties"):
        gen.render_types(
            _schema(
                {
                    "Bad": {
                        "type": "object",
                        "patternProperties": {"^x": {"type": "string"}},
                    },
                }
            )
        )


def test_generator_rejects_conflicting_definitions() -> None:
    shared_a = {"type": "object", "properties": {"a": {"type": "string"}}}
    shared_b = {"type": "object", "properties": {"a": {"type": "integer"}}}
    with pytest.raises(ValueError, match="conflicting \\$defs definition for Shared"):
        gen.render_types(
            _schema(
                {
                    "One": {
                        "type": "object",
                        "properties": {"a": {"type": "string"}},
                        "$defs": {"Shared": shared_a},
                    },
                    "Two": {
                        "type": "object",
                        "properties": {"b": {"type": "string"}},
                        "$defs": {"Shared": shared_b},
                    },
                }
            )
        )

    with pytest.raises(ValueError, match="conflicting \\$defs definition for model Thing"):
        gen.render_types(
            _schema(
                {
                    "Thing": {
                        "type": "object",
                        "properties": {"a": {"type": "string"}},
                    },
                    "Holder": {
                        "type": "object",
                        "properties": {"thing": {"type": "string"}},
                        "$defs": {"Thing": shared_b},
                    },
                }
            )
        )

    identical = shared_a
    rendered = gen.render_types(
        _schema(
            {
                "One": {
                    "type": "object",
                    "properties": {"a": {"type": "string"}},
                    "$defs": {"Shared": identical},
                },
                "Two": {
                    "type": "object",
                    "properties": {"b": {"type": "string"}},
                    "$defs": {"Shared": copy.deepcopy(identical)},
                },
                "Shared": copy.deepcopy(identical),
            }
        )
    )
    assert rendered.count("export interface Shared {") == 1


def test_generator_mapping_rules() -> None:
    other = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    schema = _schema(
        {
            "Other": copy.deepcopy(other),
            "Sample": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "req",
                    "flag",
                    "count",
                    "arr",
                    "inline",
                    "open",
                    "tally",
                    "mixed",
                ],
                "properties": {
                    "req": {"type": "string"},
                    "opt": {"type": "string"},
                    "maybe": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                    "flag": {"const": True},
                    "count": {"type": "integer"},
                    "ratio": {"type": "number"},
                    "arr": {"type": "array", "items": {"$ref": "#/$defs/Other"}},
                    "inline": {"enum": ["a", "b"]},
                    "open": {"type": "object", "additionalProperties": True},
                    "tally": {
                        "type": "object",
                        "additionalProperties": {"type": "integer"},
                    },
                    "mixed": {
                        "type": "object",
                        "properties": {"x": {"type": "string"}},
                        "required": ["x"],
                        "additionalProperties": True,
                    },
                    "empty": {},
                },
                "$defs": {"Other": copy.deepcopy(other)},
            },
        }
    )

    rendered = gen.render_types(schema)
    lines = set(rendered.splitlines())
    assert "  req: string" in lines
    assert "  opt?: string" in lines
    assert "  maybe?: string | null" in lines
    assert "  flag: true" in lines
    assert "  count: number" in lines
    assert "  ratio?: number" in lines
    assert "  arr: Other[]" in lines
    assert "  inline: 'a' | 'b'" in lines
    assert "  open: Record<string, unknown>" in lines
    assert "  tally: Record<string, number>" in lines
    assert "  mixed: { x: string } & Record<string, unknown>" in lines
    assert "  empty?: unknown" in lines
    assert rendered.count("export interface Other {") == 1


def test_generator_ignores_metadata_only_keys() -> None:
    rendered = gen.render_types(
        _schema(
            {
                "Meta": {
                    "title": "MetaTitle",
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["value"],
                    "properties": {
                        "value": {
                            "title": "ValueTitle",
                            "default": "fallback",
                            "type": "string",
                        },
                    },
                }
            }
        )
    )
    assert "MetaTitle" not in rendered
    assert "ValueTitle" not in rendered
    assert "default:" not in rendered
    assert "export interface Meta {" in rendered
    assert "  value: string" in rendered


def test_no_cjk_in_generated_types() -> None:
    text = TYPES_PATH.read_text(encoding="utf-8")
    assert re.search(r"[\u4e00-\u9fff]", text) is None
