"""Contract tests for the character workbench protocol models (CWB0)."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from src.rulesets import bundle
from src.rulesets.dnd2024 import narrative_profile
from src.rulesets.dnd2024.character.authoring import contracts as wb

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_DIR = ROOT / "tests" / "fixtures" / "character_workbench"
FIXTURE_NAMES = (
    "build_mage_l1.json",
    "build_fighter_l1.json",
    "build_manual_roll.json",
    "build_legacy_unverified.json",
    "advance_fighter_l4.json",
)
CREATION_FIXTURES = (
    "build_mage_l1.json",
    "build_fighter_l1.json",
    "build_manual_roll.json",
    "build_legacy_unverified.json",
)


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def _expect_invalid(model: Any, payload: Any) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


def _recompute_plan_id(plan: dict[str, Any]) -> dict[str, Any]:
    plan["plan_id"] = wb.compute_plan_id(
        rule_id=plan["rule_id"],
        mode=plan["mode"],
        target=plan.get("target"),
        target_level=plan["target_level"],
        inputs=plan["inputs"],
        content_version=plan["content_version"],
        projection_revision=plan["projection_revision"],
    )
    return plan


def _plan_kwargs() -> dict[str, Any]:
    return {
        "rule_id": "dnd2024_srd",
        "mode": "creation",
        "target": None,
        "target_level": 1,
        "inputs": {
            "class_ref": "class:mage",
            "species_ref": "species:elf",
            "background_ref": "background:sage",
            "subclass_ref": None,
        },
        "content_version": "srd-5.2.1+r5",
        "projection_revision": "proj.2026-12-18.a",
    }


def _mage_evaluation() -> dict[str, Any]:
    return copy.deepcopy(_load("build_mage_l1.json")["evaluate_response"]["result"])


def _rolled_roll() -> dict[str, Any]:
    return copy.deepcopy(_load("build_mage_l1.json")["evaluate_request"]["draft"]["ability_roll"])


def _manual_roll() -> dict[str, Any]:
    return copy.deepcopy(_load("build_manual_roll.json")["evaluate_request"]["draft"]["ability_roll"])


def _persona_requirement() -> dict[str, Any]:
    plan = _load("build_mage_l1.json")["plan_response"]["result"]
    requirement = next(entry for entry in plan["requirements"] if entry["kind"] == "persona")
    return copy.deepcopy(requirement["persona"])


def _skill_requirement(fixture: str = "build_mage_l1.json") -> dict[str, Any]:
    plan = _load(fixture)["plan_response"]["result"]
    requirement = next(entry for entry in plan["requirements"] if entry["kind"] == "skill")
    return copy.deepcopy(requirement)


def _fighter_sheet() -> dict[str, Any]:
    return copy.deepcopy(_load("build_fighter_l1.json")["evaluate_response"]["result"]["sheet"])


def test_a1_fixtures_validate_and_roundtrip() -> None:
    for name in FIXTURE_NAMES:
        fixture = _load(name)
        models = (
            wb.PlanRequest.model_validate(fixture["plan_request"]),
            wb.PlanResponse.model_validate(fixture["plan_response"]),
            wb.EvaluateRequest.model_validate(fixture["evaluate_request"]),
            wb.EvaluateResponse.model_validate(fixture["evaluate_response"]),
        )
        for parsed in models:
            dumped = parsed.model_dump(mode="json")
            redumped = type(parsed).model_validate(dumped).model_dump(mode="json")
            assert redumped == dumped, name
        plan = models[1].result
        evaluate_request = models[2]
        evaluation = models[3].result
        assert plan.plan_id == evaluate_request.plan_id == evaluation.plan_id
        draft = evaluate_request.draft
        if "persona" in draft:
            wb.Persona.model_validate(draft["persona"])
        if "ability_roll" in draft:
            raw_roll = draft["ability_roll"]
            if isinstance(raw_roll, dict) and raw_roll.get("mode") == "unverified":
                assert wb.LegacyAbilityRoll.model_validate(raw_roll).source == "legacy"
            else:
                wb.AbilityRoll.model_validate(raw_roll)
        for entry in draft.get("ability_roll_history", []):
            wb.AbilityRoll.model_validate(entry)


def test_a2_plan_id_must_equal_the_canonical_digest() -> None:
    plan = copy.deepcopy(_load("build_mage_l1.json")["plan_response"]["result"])
    plan["plan_id"] = "0" * 64
    _expect_invalid(wb.CharacterPlan, plan)
    _recompute_plan_id(plan)
    assert wb.CharacterPlan.model_validate(plan)


def test_a3_compute_plan_id_covers_every_plan_input() -> None:
    base = _plan_kwargs()
    digest = wb.compute_plan_id(**base)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert wb.compute_plan_id(**base) == digest
    shuffled = {
        "subclass_ref": None,
        "background_ref": "background:sage",
        "species_ref": "species:elf",
        "class_ref": "class:mage",
    }
    assert wb.compute_plan_id(**{**base, "inputs": shuffled}) == digest
    assert (
        wb.compute_plan_id(**{**base, "inputs": {**base["inputs"], "class_ref": "class:fighter"}})
        != digest
    )
    assert wb.compute_plan_id(**{**base, "content_version": "srd-5.2.1+r6"}) != digest
    assert wb.compute_plan_id(**{**base, "projection_revision": "proj.2026-12-19.a"}) != digest
    card = {"kind": "card", "card_id": "card:demo-fighter"}
    seat = {"kind": "seat", "game_key": "g1", "user_id": "u1"}
    card_digest = wb.compute_plan_id(**{**base, "target": card})
    assert card_digest != digest
    assert wb.compute_plan_id(**{**base, "target": dict(card)}) == card_digest
    assert wb.compute_plan_id(**{**base, "target": seat}) != card_digest
    draft = {
        "class_ref": "class:mage",
        "species_ref": "species:elf",
        "background_ref": "background:sage",
        "features": {"subclass_ref": None},
        "alignment": "neutral_good",
        "ability_method": "rolled",
        "ability_scores_filled": True,
    }
    inputs = wb.extract_plan_inputs(draft)
    assert inputs == base["inputs"]
    assert wb.compute_plan_id(**{**base, "inputs": inputs}) == digest


def test_a4_workbench_error_codes_are_closed_and_consistent() -> None:
    for bad in ("PLAN_STALE", "plan_stale ", "not_a_real_code", ""):
        _expect_invalid(wb.WorkbenchError, {"error_code": bad, "error": "summary"})
    for code in wb.WORKBENCH_HTTP_ERROR_CODES:
        assert wb.WorkbenchError(error_code=code, error="summary").error_code == code
        assert re.fullmatch(wb.ISSUE_CODE_PATTERN, code)
    assert set(wb.WORKBENCH_HTTP_ERROR_CODES) == set(wb.WORKBENCH_HTTP_STATUS)
    assert set(wb.WORKBENCH_HTTP_STATUS.values()) <= {400, 404, 409, 413, 422, 501}
    assert wb.ABILITY_ISSUE_CODES == (
        "ability_roll_required", "ability_roll_mismatch", "ability_roll_invalid",
    )
    _expect_invalid(
        wb.WorkbenchError,
        {"error_code": "invalid_request", "error": "  "},
    )


def test_a5_issue_code_must_be_snake_case() -> None:
    for bad in ("Ability Roll", "ability-roll", "", "ability__roll", "1ability", "ABILITY_ROLL"):
        _expect_invalid(wb.Issue, {"code": bad})
    for code in wb.ABILITY_ISSUE_CODES:
        assert wb.Issue(code=code).code == code
    for code in ("draft_limit_exceeded", "skill_not_proficient", "a1_b2"):
        assert wb.Issue(code=code).code == code


def test_a6_readiness_matches_error_issues() -> None:
    ready_with_error = _mage_evaluation()
    ready_with_error["issues"] = [
        {"code": "ability_roll_required", "severity": "error", "message": "Roll scores"}
    ]
    _expect_invalid(wb.Evaluation, ready_with_error)
    incomplete_without_error = _mage_evaluation()
    incomplete_without_error["readiness"] = "incomplete"
    incomplete_without_error["issues"] = []
    _expect_invalid(wb.Evaluation, incomplete_without_error)
    ready_with_warning = _mage_evaluation()
    ready_with_warning["issues"] = [
        {"code": "ability_roll_required", "severity": "warning", "message": "Optional"}
    ]
    assert wb.Evaluation.model_validate(ready_with_warning).readiness == wb.Readiness.READY
    incomplete_with_error = _mage_evaluation()
    incomplete_with_error["readiness"] = "incomplete"
    incomplete_with_error["issues"] = [
        {"code": "ability_roll_mismatch", "severity": "error", "message": "Scores differ"}
    ]
    parsed = wb.Evaluation.model_validate(incomplete_with_error)
    assert parsed.readiness == wb.Readiness.INCOMPLETE


def test_a7_rolled_ability_roll_rejects_inconsistent_records() -> None:
    base = _rolled_roll()
    assert wb.AbilityRoll.model_validate(base).values == [17, 15, 13, 13, 10, 9]
    cases: list[dict[str, Any]] = []
    short = copy.deepcopy(base)
    short["rolls"] = short["rolls"][:5]
    cases.append(short)
    bad_dropped = copy.deepcopy(base)
    first = bad_dropped["rolls"][0]
    first["dropped"] = 4 if first["dropped"] != 4 else 5
    first["total"] = sum(first["dice"]) - first["dropped"]
    cases.append(bad_dropped)
    bad_total = copy.deepcopy(base)
    bad_total["rolls"][0]["total"] += 1
    cases.append(bad_total)
    unsorted_values = copy.deepcopy(base)
    unsorted_values["values"] = list(reversed(base["values"]))
    cases.append(unsorted_values)
    wrong_values = copy.deepcopy(base)
    wrong_values["values"][-1] -= 1
    cases.append(wrong_values)
    short_id = copy.deepcopy(base)
    short_id["roll_id"] = "abc"
    cases.append(short_id)
    spaced_id = copy.deepcopy(base)
    spaced_id["roll_id"] = "roll mage 0001"
    cases.append(spaced_id)
    bad_formula = copy.deepcopy(base)
    bad_formula["formula"] = "4d6"
    cases.append(bad_formula)
    bad_face = copy.deepcopy(base)
    bad_face["rolls"][0]["dice"] = [6, 5, 4, 7]
    bad_face["rolls"][0]["dropped"] = 4
    bad_face["rolls"][0]["total"] = 15
    cases.append(bad_face)
    for payload in cases:
        _expect_invalid(wb.AbilityRoll, payload)


def test_a8_manual_ability_roll_rejects_rolled_fields_and_bad_values() -> None:
    base = _manual_roll()
    parsed = wb.AbilityRoll.model_validate(base)
    assert parsed.mode == "manual" and parsed.roll_id is None and parsed.formula is None
    assert parsed.rolls == []
    with_id = copy.deepcopy(base)
    with_id["roll_id"] = "roll_manual_0001"
    _expect_invalid(wb.AbilityRoll, with_id)
    with_formula = copy.deepcopy(base)
    with_formula["formula"] = "4d6kh3"
    _expect_invalid(wb.AbilityRoll, with_formula)
    with_rolls = copy.deepcopy(base)
    with_rolls["rolls"] = [_rolled_roll()["rolls"][0]]
    _expect_invalid(wb.AbilityRoll, with_rolls)
    too_low = copy.deepcopy(base)
    too_low["values"] = [16, 15, 14, 12, 10, 2]
    _expect_invalid(wb.AbilityRoll, too_low)
    too_high = copy.deepcopy(base)
    too_high["values"] = [19, 15, 14, 12, 10, 9]
    _expect_invalid(wb.AbilityRoll, too_high)
    too_few = copy.deepcopy(base)
    too_few["values"] = [16, 15, 14, 12, 10]
    _expect_invalid(wb.AbilityRoll, too_few)
    too_many = copy.deepcopy(base)
    too_many["values"] = [16, 15, 14, 12, 10, 9, 8]
    _expect_invalid(wb.AbilityRoll, too_many)


def test_a9_legacy_ability_roll_accepts_only_the_frozen_literals() -> None:
    parsed = wb.LegacyAbilityRoll.model_validate({"mode": "unverified", "source": "legacy"})
    assert parsed.mode == "unverified"
    _expect_invalid(wb.LegacyAbilityRoll, {"mode": "unverified", "source": "table"})
    _expect_invalid(
        wb.LegacyAbilityRoll,
        {"mode": "unverified", "source": "legacy", "note": "extra"},
    )
    _expect_invalid(wb.LegacyAbilityRoll, {"mode": "rolled", "source": "legacy"})


def test_a10_persona_limits_and_requirement_slots() -> None:
    full = {key: "x" * limit for key, limit in wb.PERSONA_FIELD_LIMITS.items()}
    assert sum(len(value) for value in full.values()) == 584
    parsed = wb.Persona.model_validate(full)
    assert sum(len(getattr(parsed, key)) for key in wb.PERSONA_FIELD_LIMITS) == 584
    for key, limit in wb.PERSONA_FIELD_LIMITS.items():
        too_long = {**full, key: "x" * (limit + 1)}
        _expect_invalid(wb.Persona, too_long)
    slots = _persona_requirement()
    assert wb.PersonaRequirement.model_validate(slots)
    missing = copy.deepcopy(slots)
    missing["slots"] = missing["slots"][:-1]
    _expect_invalid(wb.PersonaRequirement, missing)
    wrong_limit = copy.deepcopy(slots)
    wrong_limit["slots"][0]["limit"] += 1
    _expect_invalid(wb.PersonaRequirement, wrong_limit)
    reordered = copy.deepcopy(slots)
    reordered["slots"][0], reordered["slots"][1] = reordered["slots"][1], reordered["slots"][0]
    _expect_invalid(wb.PersonaRequirement, reordered)
    wrong_total = copy.deepcopy(slots)
    wrong_total["total_limit"] = 399
    _expect_invalid(wb.PersonaRequirement, wrong_total)


def test_a11_plan_option_availability_is_consistent() -> None:
    unavailable = {
        "ref": "feat:locked",
        "name": "Locked",
        "available": False,
        "unavailable_reasons": [
            {"code": "content_unavailable", "severity": "warning", "message": "Missing"}
        ],
    }
    assert wb.PlanOption.model_validate(unavailable).available is False
    _expect_invalid(
        wb.PlanOption,
        {"ref": "feat:locked", "name": "Locked", "available": False, "unavailable_reasons": []},
    )
    _expect_invalid(
        wb.PlanOption,
        {
            "ref": "feat:open",
            "name": "Open",
            "available": True,
            "unavailable_reasons": [{"code": "content_unavailable"}],
        },
    )
    _expect_invalid(wb.PlanOption, {"ref": "", "name": "Nameless"})


def test_a12_requirement_payload_and_selection_invariants() -> None:
    _expect_invalid(wb.Requirement, {"id": "r", "kind": "abilities", "title": "Abilities"})
    _expect_invalid(
        wb.Requirement,
        {"id": "r", "kind": "spell", "title": "Spell", "persona": _persona_requirement()},
    )
    base = _skill_requirement()
    assert wb.Requirement.model_validate(base)
    bad_recommended = copy.deepcopy(base)
    bad_recommended["recommended_refs"] = ["skill:missing"]
    _expect_invalid(wb.Requirement, bad_recommended)
    bad_default = copy.deepcopy(base)
    bad_default["default_refs"] = ["skill:missing"]
    _expect_invalid(wb.Requirement, bad_default)
    bad_range = copy.deepcopy(base)
    bad_range["min_selections"] = 3
    bad_range["max_selections"] = 2
    _expect_invalid(wb.Requirement, bad_range)
    bad_total = copy.deepcopy(base)
    bad_total["total_options"] = 1
    _expect_invalid(wb.Requirement, bad_total)
    duplicate_ref = copy.deepcopy(base)
    duplicate_ref["options"][1]["ref"] = duplicate_ref["options"][0]["ref"]
    _expect_invalid(wb.Requirement, duplicate_ref)


def test_a13_models_forbid_unknown_values_and_keys() -> None:
    _expect_invalid(wb.Requirement, {"id": "r", "kind": "coverage", "title": "Coverage"})
    _expect_invalid(wb.Requirement, {"id": "r", "kind": "text", "title": "T", "coverage": 1})
    _expect_invalid(wb.CharacterSheetProjection, {"sections": [], "pages": []})
    _expect_invalid(wb.PlanOption, {"ref": "a", "name": "A", "coverage": 1})
    _expect_invalid(wb.WorkbenchTarget, {"kind": "card", "card_id": "c1", "coverage": 1})
    _expect_invalid(wb.Persona, {"pronouns": "she/her", "notes": "hidden"})


def test_a14_character_plan_mode_invariants() -> None:
    creation = copy.deepcopy(_load("build_mage_l1.json")["plan_response"]["result"])
    assert wb.CharacterPlan.model_validate(creation)
    wrong_level = copy.deepcopy(creation)
    wrong_level["target_level"] = 2
    _expect_invalid(wb.CharacterPlan, _recompute_plan_id(wrong_level))
    with_current = copy.deepcopy(creation)
    with_current["current_level"] = 1
    _expect_invalid(wb.CharacterPlan, with_current)
    with_target = copy.deepcopy(creation)
    with_target["target"] = {"kind": "card", "card_id": "card:demo-fighter"}
    _expect_invalid(wb.CharacterPlan, _recompute_plan_id(with_target))
    advancement = copy.deepcopy(_load("advance_fighter_l4.json")["plan_response"]["result"])
    assert wb.CharacterPlan.model_validate(advancement)
    no_target = copy.deepcopy(advancement)
    no_target["target"] = None
    _expect_invalid(wb.CharacterPlan, _recompute_plan_id(no_target))
    wrong_step = copy.deepcopy(advancement)
    wrong_step["current_level"] = 2
    _expect_invalid(wb.CharacterPlan, _recompute_plan_id(wrong_step))
    jump = copy.deepcopy(advancement)
    jump["target_level"] = 5
    _expect_invalid(wb.CharacterPlan, _recompute_plan_id(jump))
    bad_inputs = copy.deepcopy(creation)
    bad_inputs["inputs"] = {**bad_inputs["inputs"], "alignment": "LG"}
    _expect_invalid(wb.CharacterPlan, _recompute_plan_id(bad_inputs))


def test_a15_sheet_section_counts_and_unique_ids() -> None:
    sheet = _fighter_sheet()
    assert wb.CharacterSheetProjection.model_validate(sheet)
    bad_filled = copy.deepcopy(sheet["sections"][0])
    bad_filled["counts"]["filled"] += 1
    _expect_invalid(wb.SheetSection, bad_filled)
    bad_empty = copy.deepcopy(sheet["sections"][0])
    bad_empty["counts"]["empty"] += 1
    _expect_invalid(wb.SheetSection, bad_empty)
    duplicate_entry = copy.deepcopy(sheet["sections"][0])
    duplicate_entry["entries"].append(copy.deepcopy(duplicate_entry["entries"][0]))
    duplicate_entry["counts"]["filled"] = len(duplicate_entry["entries"])
    _expect_invalid(wb.SheetSection, duplicate_entry)
    duplicate_section = copy.deepcopy(sheet)
    duplicate_section["sections"].append(copy.deepcopy(duplicate_section["sections"][0]))
    _expect_invalid(wb.CharacterSheetProjection, duplicate_section)


def test_a16_sheet_diff_entry_change_shapes() -> None:
    added = {"change": "added", "section_id": "features", "entry_id": "feature:x", "label": "X"}
    assert wb.SheetDiffEntry.model_validate({**added, "after": "new"})
    _expect_invalid(wb.SheetDiffEntry, {**added, "before": "old", "after": "new"})
    _expect_invalid(wb.SheetDiffEntry, {**added, "after": ""})
    removed = {"change": "removed", "section_id": "s", "entry_id": "e", "label": "L"}
    _expect_invalid(wb.SheetDiffEntry, removed)
    _expect_invalid(wb.SheetDiffEntry, {**removed, "before": "old", "after": "new"})
    assert wb.SheetDiffEntry.model_validate({**removed, "before": "old"})
    changed = {"change": "changed", "section_id": "s", "entry_id": "e", "label": "L"}
    assert wb.SheetDiffEntry.model_validate({**changed, "before": "old", "after": "new"})
    _expect_invalid(wb.SheetDiffEntry, {**changed, "before": "same", "after": "same"})
    _expect_invalid(wb.SheetDiffEntry, {**changed, "before": "old"})
    _expect_invalid(wb.SheetDiffEntry, {**changed, "after": "new"})


def test_a17_constants_do_not_drift_from_their_sources() -> None:
    assert tuple(wb.PERSONA_FIELD_LIMITS.items()) == narrative_profile.FIELD_LIMITS
    assert wb.PERSONA_TOTAL_LIMIT == narrative_profile.TOTAL_LIMIT
    assert {level.value for level in wb.AutomationLevel} == bundle._AUTOMATION_LEVELS
    assert wb.ABILITY_IDS == ("str", "dex", "con", "int", "wis", "cha")
    assert wb.MAX_ABILITY_ROLL_HISTORY == 20
    assert wb.CONTRACT_VERSION == 1
    assert wb.PLAN_AFFECTING_FIELDS == (
        "class_ref",
        "species_ref",
        "background_ref",
        "subclass_ref",
    )
    assert (wb.ABILITY_ROLL_FORMULA, wb.ABILITY_ROLL_COUNT, wb.ABILITY_ROLL_SIDES) == (
        "4d6kh3",
        6,
        6,
    )


def test_a17_persona_limits_are_derived_from_narrative_profile() -> None:
    script = (
        "import sys;"
        "sys.path.insert(0, sys.argv[1]);"
        "from src.rulesets.dnd2024 import narrative_profile as np;"
        "np.FIELD_LIMITS = (('pronouns', 99),) + tuple(np.FIELD_LIMITS[1:]);"
        "np.TOTAL_LIMIT = 777;"
        "from src.rulesets.dnd2024.character.authoring import contracts as wb;"
        "assert wb.PERSONA_FIELD_LIMITS['pronouns'] == 99, wb.PERSONA_FIELD_LIMITS;"
        "assert wb.PERSONA_TOTAL_LIMIT == 777, wb.PERSONA_TOTAL_LIMIT;"
    )
    completed = subprocess.run(
        [sys.executable, "-c", script, str(ROOT)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=ROOT,
    )
    assert completed.returncode == 0, completed.stderr


def _all_keys(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        for key, child in value.items():
            found.add(key)
            found |= _all_keys(child)
    elif isinstance(value, list):
        for child in value:
            found |= _all_keys(child)
    return found


def test_a18_reserved_keys_never_appear_in_schema_or_fixtures() -> None:
    forbidden = {"coverage", "pages", "bookmarks", "active_page"}
    for name in ("contract.schema.json", *FIXTURE_NAMES):
        payload = json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))
        assert not (_all_keys(payload) & forbidden), name


def test_a19_schema_snapshot_matches_contract_schema() -> None:
    snapshot = FIXTURE_DIR / "contract.schema.json"
    stored_text = snapshot.read_text(encoding="utf-8")
    schema = wb.contract_schema()
    assert json.loads(stored_text) == schema
    expected_text = json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    assert stored_text == expected_text
    completed = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "rulesets" / "export_character_workbench_schema.py"),
            "--check",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=ROOT,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_a20_workbench_error_envelope_serialization() -> None:
    plain = wb.WorkbenchError(error_code="invalid_request", error="Bad request")
    dumped = plain.model_dump(mode="json")
    assert set(dumped) == {"ok", "contract_version", "error_code", "error"}
    assert "issues" not in dumped
    assert json.loads(plain.model_dump_json()) == dumped
    not_ready = wb.WorkbenchError(
        error_code="draft_not_ready",
        error="Draft is not ready",
        issues=[wb.Issue(code="ability_roll_required", severity="error", message="Roll scores")],
    )
    dumped_ready = not_ready.model_dump(mode="json")
    assert [issue["code"] for issue in dumped_ready["issues"]] == ["ability_roll_required"]
    assert wb.WorkbenchError.model_validate(dumped_ready) == not_ready


def test_a21_advancement_plans_forbid_equipment_requirements() -> None:
    equipment = {"id": "equipment_extra", "kind": "equipment", "title": "Extra equipment"}
    advancement = copy.deepcopy(_load("advance_fighter_l4.json")["plan_response"]["result"])
    advancement["requirements"].append(copy.deepcopy(equipment))
    _expect_invalid(wb.CharacterPlan, advancement)
    creation = copy.deepcopy(_load("build_fighter_l1.json")["plan_response"]["result"])
    assert any(requirement["kind"] == "equipment" for requirement in creation["requirements"])
    creation["requirements"].append(copy.deepcopy(equipment))
    parsed = wb.CharacterPlan.model_validate(creation)
    assert any(requirement.kind == wb.RequirementKind.EQUIPMENT for requirement in parsed.requirements)


def test_a22_extract_plan_inputs_reads_four_refs_only() -> None:
    draft = {
        "class_ref": "class:fighter",
        "species_ref": "species:human",
        "background_ref": "background:soldier",
        "features": {"subclass_ref": "subclass:champion"},
    }
    assert wb.extract_plan_inputs(draft) == {
        "class_ref": "class:fighter",
        "species_ref": "species:human",
        "background_ref": "background:soldier",
        "subclass_ref": "subclass:champion",
    }
    top_level_only = {
        "class_ref": "class:fighter",
        "species_ref": "species:human",
        "background_ref": "background:soldier",
        "subclass_ref": "subclass:champion",
        "features": {},
    }
    assert wb.extract_plan_inputs(top_level_only)["subclass_ref"] is None
    for draft_without_features in (
        {},
        {"class_ref": "class:fighter"},
        {"features": None},
        {"features": "bad"},
        {"features": []},
    ):
        assert wb.extract_plan_inputs(draft_without_features)["subclass_ref"] is None
    non_strings = {
        "class_ref": 3,
        "species_ref": "",
        "background_ref": "   ",
        "features": {"subclass_ref": ["x"]},
    }
    assert wb.extract_plan_inputs(non_strings) == {
        "class_ref": None,
        "species_ref": None,
        "background_ref": None,
        "subclass_ref": None,
    }


def test_a23_target_and_plan_request_target_rules() -> None:
    card = {"kind": "card", "card_id": "c1"}
    seat = {"kind": "seat", "game_key": "g1", "user_id": "u1"}
    assert wb.WorkbenchTarget.model_validate(card).card_id == "c1"
    assert wb.WorkbenchTarget.model_validate(seat).user_id == "u1"
    invalid_targets = (
        {"kind": "card"},
        {"kind": "card", "card_id": ""},
        {"kind": "card", "card_id": "c1", "game_key": "g1"},
        {"kind": "card", "card_id": "c1", "user_id": "u1"},
        {"kind": "seat", "game_key": "g1"},
        {"kind": "seat", "user_id": "u1"},
        {"kind": "seat", "game_key": "g1", "user_id": "u1", "card_id": "c1"},
        {"kind": "other", "card_id": "c1"},
        {"card_id": "c1"},
    )
    for payload in invalid_targets:
        _expect_invalid(wb.WorkbenchTarget, payload)
    draft = {"class_ref": "class:fighter"}
    assert wb.PlanRequest.model_validate({"mode": "creation", "draft": draft})
    assert wb.PlanRequest.model_validate(
        {"mode": "advancement", "draft": draft, "target_level": 4, "target": card}
    )
    assert wb.PlanRequest.model_validate(
        {"mode": "advancement", "draft": draft, "target_level": 4, "target": seat}
    )
    _expect_invalid(wb.PlanRequest, {"mode": "creation", "draft": draft, "target": card})
    _expect_invalid(wb.PlanRequest, {"mode": "creation", "draft": draft, "target_level": 2})
    _expect_invalid(wb.PlanRequest, {"mode": "advancement", "draft": draft, "target_level": 4})
    _expect_invalid(
        wb.PlanRequest,
        {
            "mode": "advancement",
            "draft": draft,
            "target_level": 4,
            "target": {"kind": "seat", "game_key": "g1"},
        },
    )


def test_a24_plan_target_is_part_of_plan_identity() -> None:
    fixture = _load("advance_fighter_l4.json")
    assert (
        fixture["plan_request"]["target"]
        == fixture["plan_response"]["result"]["target"]
        == fixture["evaluate_request"]["target"]
    )
    plan = copy.deepcopy(fixture["plan_response"]["result"])
    expected = wb.compute_plan_id(
        rule_id=plan["rule_id"],
        mode=plan["mode"],
        target=plan["target"],
        target_level=plan["target_level"],
        inputs=plan["inputs"],
        content_version=plan["content_version"],
        projection_revision=plan["projection_revision"],
    )
    assert plan["plan_id"] == expected
    swapped = copy.deepcopy(plan)
    swapped["target"] = {"kind": "seat", "game_key": "g1", "user_id": "u1"}
    _expect_invalid(wb.CharacterPlan, swapped)
    for name in CREATION_FIXTURES:
        creation_fixture = _load(name)
        assert creation_fixture["plan_request"].get("target") is None
        assert creation_fixture["plan_response"]["result"]["target"] is None
        assert creation_fixture["evaluate_request"].get("target") is None
    creation = copy.deepcopy(_load("build_mage_l1.json")["plan_response"]["result"])
    creation["target"] = {"kind": "card", "card_id": "card:demo-fighter"}
    _expect_invalid(wb.CharacterPlan, creation)


def test_legacy_fixture_character_has_no_profile_and_marks_legacy_roll() -> None:
    fixture = _load("build_legacy_unverified.json")
    request = wb.SheetRequest.model_validate({"character": fixture["character"]})
    canonical = request.character["ruleset_character"]
    assert "profile" not in canonical
    assert canonical["build"]["ability_method"] == "rolled"
    draft = fixture["evaluate_request"]["draft"]
    assert draft["ability_roll"] == {"mode": "unverified", "source": "legacy"}
    assert "persona" not in draft


def test_commit_and_sheet_models_accept_valid_shapes() -> None:
    plan_id = _load("build_mage_l1.json")["plan_response"]["result"]["plan_id"]
    sheet = _fighter_sheet()
    commit_base = {
        "mode": "creation",
        "plan_id": plan_id,
        "operation_id": "op-0001",
        "content_version": "srd-5.2.1+r5",
        "projection_revision": "proj.2026-12-18.a",
        "character": {"ruleset_character": {"identity": {"name": "Borin"}}},
        "sheet": sheet,
    }
    parsed = wb.CommitResult.model_validate(commit_base)
    assert parsed.revision is None
    assert parsed.replayed is False
    assert wb.CommitResult.model_validate({**commit_base, "mode": "advancement", "revision": 4}).revision == 4
    _expect_invalid(wb.CommitResult, {**commit_base, "mode": "advancement"})
    _expect_invalid(wb.CommitResult, {**commit_base, "mode": "advancement", "revision": 0})
    _expect_invalid(wb.CommitResult, {**commit_base, "revision": 1})
    _expect_invalid(wb.CommitResult, {**commit_base, "operation_id": "has space"})
    _expect_invalid(wb.CommitResult, {**commit_base, "plan_id": "abc"})
    assert wb.SheetRequest.model_validate({"character": {"ruleset_character": {}}})
    _expect_invalid(wb.SheetRequest, {"character": {}})
    _expect_invalid(wb.SheetRequest, {"character": {"ruleset_character": "nope"}})
    sheet_result = {
        "rule_id": "dnd2024_srd",
        "content_version": "srd-5.2.1+r5",
        "projection_revision": "proj.2026-12-18.a",
        "ability_status": "not_applicable",
        "sheet": sheet,
    }
    assert wb.SheetResponse.model_validate(
        {"ok": True, "contract_version": 1, "result": sheet_result}
    ).result.rule_id == "dnd2024_srd"
    _expect_invalid(wb.EvaluateRequest, {"plan_id": "xyz", "draft_revision": 0, "draft": {}})
    _expect_invalid(wb.EvaluateRequest, {"plan_id": plan_id, "draft_revision": -1, "draft": {}})
    _expect_invalid(
        wb.CommitRequest,
        {
            "plan_id": plan_id,
            "operation_id": "op-1",
            "expected_revision": -1,
            "draft_revision": 0,
            "draft": {},
        },
    )
    _expect_invalid(
        wb.WorkbenchSuccess[wb.CharacterPlan],
        {"ok": True, "contract_version": 2, "result": {}},
    )
