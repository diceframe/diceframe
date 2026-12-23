"""Keep the df-import author skill docs in sync with the code they describe."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from df_import_fixture import sample_plan
from src.adventures.gates import GATE_TYPES
from tools.df_import import plan_schema
from tools.df_import.plan import check_plan, normalize_plan

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "tools" / "df_import" / "skill"
REFERENCES = SKILL_DIR / "references"

# Errors that only the CLI returns (not plan/doctor issue codes).
CLI_ERRORS = {
    "plan_invalid",
    "file_not_found",
    "source_unreadable",
    "no_text_layer",
    "package_invalid",
    "package_exists",
    "package_failed",
    "package_archive_invalid",
    "doctor_report_missing",
    "doctor_not_ok",
    "doctor_smoke_required",
    "doctor_report_stale",
    "report_contains_spoiler",
    "lookup_kind_unsupported",
    "lookup_name_required",
    "lookup_limit_invalid",
    "lookup_catalog_unavailable",
    "lookup_catalog_invalid",
    "lookup_not_found",
}

FILE_KEYS_CONSTANTS = (
    "NODE_TYPES",
    "VISIBILITIES",
    "DEGRADATION_WHERE",
    "MEDIA_KINDS",
    "MEDIA_HANDLING",
    "DIFFICULTIES",
    "ABILITIES",
    "CREATURE_TYPES",
    "OPTIONAL_RUNTIME_IDS",
)


_PLAN_SOURCES = ("plan.py", "plan_check.py", "plan_schema.py")
_DOCTOR_SOURCES = ("doctor.py", "doctor_common.py", "doctor_graph.py", "doctor_world.py")


def _issue_codes_in_plan_source() -> set[str]:
    codes: set[str] = set()
    import_root = ROOT / "tools" / "df_import"
    for name in _PLAN_SOURCES:
        tree = ast.parse((import_root / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "issue"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                codes.add(node.args[0].value)
    return codes


def _issue_codes_in_doctor_source() -> set[str]:
    codes: set[str] = set()
    import_root = ROOT / "tools" / "df_import"
    for name in _DOCTOR_SOURCES:
        tree = ast.parse((import_root / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_add":
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
                    codes.add(node.args[1].value)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "code":
                        codes.add(node.value.value)
    return codes


def _documented_issue_codes() -> set[str]:
    text = (REFERENCES / "issue-codes.md").read_text(encoding="utf-8")
    return set(re.findall(r"^\|\s*`([a-z][a-z0-9_]+)`\s*\|", text, flags=re.MULTILINE))


def test_issue_code_table_covers_every_emitted_code() -> None:
    emitted = _issue_codes_in_plan_source() | _issue_codes_in_doctor_source()
    documented = _documented_issue_codes()
    assert emitted <= documented, f"undocumented issue codes: {sorted(emitted - documented)}"
    cli_documented = documented & CLI_ERRORS
    assert CLI_ERRORS <= documented, f"undocumented CLI errors: {sorted(CLI_ERRORS - documented)}"
    assert documented - emitted - cli_documented == set()


def test_plan_fields_document_every_schema_key_and_enum() -> None:
    text = (REFERENCES / "plan-fields.md").read_text(encoding="utf-8")
    for name in dir(plan_schema):
        if not (name.startswith("_") and name.endswith("_KEYS")):
            continue
        keys = getattr(plan_schema, name)
        missing = [key for key in keys if key not in text]
        assert not missing, f"{name} keys missing from plan-fields.md: {missing}"
    for name in FILE_KEYS_CONSTANTS:
        for value in getattr(plan_schema, name):
            assert value in text, f"{name} value {value!r} missing from plan-fields.md"
    for gate_type in GATE_TYPES:
        assert gate_type in text, f"gate type {gate_type!r} missing from plan-fields.md"


def test_example_plan_matches_fixture_and_is_valid() -> None:
    example = json.loads((REFERENCES / "example-plan.json").read_text(encoding="utf-8"))
    assert example == normalize_plan(sample_plan())
    assert check_plan(example) == []


def test_skill_entry_links_and_commands_are_real() -> None:
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: df-import-adventure\n")
    for relative in set(re.findall(r"references/[a-z-]+\.(?:md|json)", text)):
        assert (SKILL_DIR / relative).is_file(), f"broken skill reference: {relative}"
    for command in (
        "extract", "plan-check", "revise", "build", "doctor",
        "smoke", "package", "catalog-lookup", "report",
    ):
        assert f"df_import.py {command}" in text, f"command {command!r} missing from SKILL.md"


def test_skill_docs_stay_copyright_free() -> None:
    for path in [SKILL_DIR / "SKILL.md", *sorted(REFERENCES.glob("*"))]:
        text = path.read_text(encoding="utf-8").casefold()
        for banned in ("dosi", "风骸岛", "icespire", "dragon of icespire"):
            assert banned not in text, f"{path.name} appears to contain golden-sample text: {banned}"
