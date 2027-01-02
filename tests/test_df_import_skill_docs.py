"""Keep the df-import author skill docs in sync with the code they describe."""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

from df_import_fixture import sample_plan
from src.adventures.gates import GATE_TYPES
from src.rulesets.dnd2024.abilities.defaults import MIGRATED_TRAIT_IDS
from src.rulesets.dnd2024.abilities.effects import (
    ENABLED_EFFECT_FIELDS,
    ENABLED_TRIGGERS,
    ENABLED_WHEN_FIELDS,
)
from src.rulesets.dnd2024.abilities.schema import (
    MAX_EFFECTS,
    MAX_RULES,
    RULE_KEYS,
    TARGETS_ALLOWED,
    TRIGGER_KEYS,
    USES_KEYS,
    WHEN_FIELDS,
    WITHIN_FT_TRIGGERS,
)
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


_PLAN_SOURCES = ("plan.py", "plan_check.py", "plan_check_v2.py", "plan_schema.py", "v2_source.py")
_DOCTOR_SOURCES = (
    "doctor.py", "doctor_common.py", "doctor_graph.py", "doctor_world.py", "v2_doctor.py",
    "v2_source.py",
)


def _issue_codes_in_plan_source() -> set[str]:
    codes: set[str] = set()
    import_root = ROOT / "tools" / "df_import"
    for name in _PLAN_SOURCES:
        tree = ast.parse((import_root / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in ("issue", "_err")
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


def _matrix_rows(text: str, marker: str) -> list[list[str]]:
    start = f"<!-- {marker}:start -->"
    end = f"<!-- {marker}:end -->"
    assert start in text and end in text, f"missing matrix markers: {marker}"
    block = text.split(start, 1)[1].split(end, 1)[0]
    raw_rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in block.splitlines()
        if line.strip().startswith("|")
    ]
    rows = [
        row for row in raw_rows
        if not all(set(cell) <= set("-: ") for cell in row if cell)
    ]
    assert rows, f"empty matrix: {marker}"
    return rows[1:]


def _tokens(cell: str) -> set[str]:
    return set(re.findall(r"`([^`]+)`", cell))


def _effect_fields(cell: str) -> frozenset[str] | None:
    if "列表" in cell:
        return None
    if "（无）" in cell:
        return frozenset()
    return frozenset(_tokens(cell))


def test_monster_ability_matrix_matches_engine_constants() -> None:
    text = (REFERENCES / "monster-abilities.md").read_text(encoding="utf-8")

    trigger_rows = {
        next(iter(_tokens(row[0]))): row
        for row in _matrix_rows(text, "trigger-matrix")
    }
    assert set(trigger_rows) == set(ENABLED_TRIGGERS) == set(TRIGGER_KEYS)
    for trigger, row in trigger_rows.items():
        documented_when = _tokens(row[1])
        assert documented_when == set(ENABLED_WHEN_FIELDS[trigger]), trigger
        expected_targets = set(TARGETS_ALLOWED[trigger]) | (
            {"within_ft"} if trigger in WITHIN_FT_TRIGGERS else set()
        )
        documented_targets = set() if "禁止" in row[2] else _tokens(row[2])
        assert documented_targets == expected_targets, trigger

    effect_rows: dict[tuple[str, str], frozenset[str] | None] = {}
    for row in _matrix_rows(text, "effect-matrix"):
        trigger = next(iter(_tokens(row[0])))
        payload = next(iter(_tokens(row[1])))
        assert (trigger, payload) not in effect_rows, (trigger, payload)
        effect_rows[(trigger, payload)] = _effect_fields(row[2])
    expected_effects = {
        key: (None if allowed is None else frozenset(allowed))
        for key, allowed in ENABLED_EFFECT_FIELDS.items()
    }
    assert effect_rows == expected_effects

    for key in RULE_KEYS | USES_KEYS | set(MIGRATED_TRAIT_IDS):
        assert f"`{key}`" in text, f"monster-abilities.md missing {key!r}"
    assert str(MAX_RULES) in text and str(MAX_EFFECTS) in text
    assert set(WHEN_FIELDS) == set(ENABLED_WHEN_FIELDS)


def test_monster_ability_doc_lists_disabled_capabilities() -> None:
    text = (REFERENCES / "monster-abilities.md").read_text(encoding="utf-8")
    disabled = (
        "on_damaged_reaction", "extra_damage", "grant", "mark", "teleport",
        "zone", "dispel", "area", "form", "summon", "end_concentration",
        "scope", "face", "upkeep", "per_day",
    )
    for token in disabled:
        assert token in text, f"disabled capability {token!r} missing from doc"
    enabled_payloads = {payload for _, payload in ENABLED_EFFECT_FIELDS}
    assert not set(disabled) & enabled_payloads


def test_skill_docs_stay_copyright_free() -> None:
    for path in [SKILL_DIR / "SKILL.md", *sorted(REFERENCES.glob("*"))]:
        text = path.read_text(encoding="utf-8").casefold()
        for banned in ("dosi", "风骸岛", "icespire", "dragon of icespire"):
            assert banned not in text, f"{path.name} appears to contain golden-sample text: {banned}"
