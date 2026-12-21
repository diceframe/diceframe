from __future__ import annotations

import copy
import json

import pytest

from df_import_fixture import mutated_plan, node_by_id, sample_plan
from tools.df_import.plan import (
    PlanError,
    blocker_issues,
    check_plan,
    load_plan,
    normalize_plan,
    plan_digest,
    require_valid_plan,
)


def _codes(issues: list[dict[str, str]]) -> set[str]:
    return {item["code"] for item in issues}


def test_sample_plan_is_clean() -> None:
    assert check_plan(sample_plan()) == []


@pytest.mark.parametrize(
    ("mutate", "expected_code"),
    [
        (lambda plan: plan.update({"plan_version": 2}), "plan_version_unsupported"),
        (lambda plan: plan["module"].update({"plugin_id": "Bad_ID"}), "plan_id_rule_invalid"),
        (lambda plan: plan.update({"unexpected": True}), "plan_unknown_field"),
        (
            lambda plan: plan["adventure"]["nodes"][1].update({"id": "arrival"}),
            "plan_duplicate_id",
        ),
        (
            lambda plan: node_by_id(plan, "arrival")["transitions"][0].update({"to": "nowhere"}),
            "plan_reference_unresolved",
        ),
        (
            lambda plan: plan["open_questions"][0].update({"blocking": True}),
            "open_question_blocking",
        ),
        (
            lambda plan: plan["verification"].update({"expected_terminal_nodes": ["arrival"]}),
            "plan_field_invalid",
        ),
        (
            lambda plan: node_by_id(plan, "cellar_rats").update(
                {"encounter_ref": "encounter_profile:missing"},
            ),
            "plan_reference_unresolved",
        ),
        (
            lambda plan: plan["catalogs"]["encounters"][0]["enemies"][0].update(
                {"ref": "monster:missing"},
            ),
            "plan_reference_unresolved",
        ),
        (lambda plan: plan.pop("world"), "plan_field_invalid"),
        (
            lambda plan: plan["adventure"]["nodes"][0].update(
                {"description": "x" * 4097},
            ),
            "plan_field_invalid",
        ),
        (lambda plan: plan["module"].update({"runtime": "core:other"}), "plan_field_invalid"),
    ],
)
def test_plan_check_reports_blockers(mutate, expected_code: str) -> None:
    plan = sample_plan()
    mutate(plan)
    issues = check_plan(plan)
    assert expected_code in _codes(issues)
    assert blocker_issues(issues)


def test_plan_check_rejects_non_object_root() -> None:
    issues = check_plan(["not", "a", "plan"])
    assert _codes(issues) == {"plan_invalid"}


def test_missing_source_pages_is_only_a_warning() -> None:
    plan = sample_plan()
    node_by_id(plan, "arrival").pop("source_pages")
    issues = check_plan(plan)
    assert _codes(issues) == {"plan_source_pages_missing"}
    assert blocker_issues(issues) == []
    assert require_valid_plan(plan)["adventure"]["nodes"][0].get("source_pages") is None


def test_normalize_plan_fills_documented_defaults() -> None:
    plan = sample_plan()
    plan["module"].pop("adventure_id")
    plan["world"].pop("world_id")
    plan["world"]["book"].pop("id")
    plan["catalogs"]["encounters"][0]["enemies"][0]["ref"] = "sewer_rat"
    arrival = node_by_id(plan, "arrival")
    for field in ("visibility", "optional", "transitions", "on_complete", "chapter_id"):
        arrival.pop(field)
    plan["world"]["template"].pop("language")
    plan["world"]["template"].pop("default_rule")

    normalized = normalize_plan(plan)

    assert normalized["module"]["adventure_id"] == "plugin:demo-isle-ch1"
    assert normalized["module"]["runtime"] == "core:dnd2024"
    assert normalized["world"]["world_id"] == "demo_isle_ch1"
    assert normalized["world"]["book"]["id"] == "module-notes"
    assert normalized["catalogs"]["encounters"][0]["enemies"][0]["ref"] == "monster:sewer_rat"
    arrival = node_by_id(normalized, "arrival")
    assert arrival["visibility"] == "public"
    assert arrival["optional"] is False
    assert arrival["transitions"] == []
    assert arrival["on_complete"] == []
    assert arrival["chapter_id"] == "ch1"
    assert normalized["world"]["template"]["language"] == "en"
    assert normalized["world"]["template"]["default_rule"] == "dnd2024_srd"
    assert normalized["world"]["book"]["entries"][0]["visibility"] == "gm"


def test_normalize_plan_does_not_mutate_input() -> None:
    plan = sample_plan()
    before = copy.deepcopy(plan)
    normalized = normalize_plan(plan)
    normalized["module"]["name"] = "changed"
    assert plan == before


def test_require_valid_plan_raises_with_first_blocker() -> None:
    plan = sample_plan()
    plan["module"]["plugin_id"] = "Bad_ID"
    with pytest.raises(PlanError, match="module.plugin_id"):
        require_valid_plan(plan)


def test_load_plan_rejects_bad_files(tmp_path) -> None:
    bad_json = tmp_path / "plan.json"
    bad_json.write_text("{not json", encoding="utf-8")
    with pytest.raises(PlanError, match="not valid JSON"):
        load_plan(bad_json)
    list_json = tmp_path / "list.json"
    list_json.write_text(json.dumps([1, 2]), encoding="utf-8")
    with pytest.raises(PlanError, match="JSON object"):
        load_plan(list_json)
    with pytest.raises(PlanError, match="cannot read"):
        load_plan(tmp_path / "missing.json")


def test_plan_digest_is_canonical_and_sensitive() -> None:
    plan = sample_plan()
    reordered = {key: plan[key] for key in reversed(list(plan))}
    assert plan_digest(plan) == plan_digest(reordered)
    changed = mutated_plan(verification={"smoke_encounters": ["cellar_rats"]})
    assert plan_digest(plan) != plan_digest(changed)
    assert plan_digest(plan).startswith("sha256:")


def test_plan_version_rejects_boolean_true() -> None:
    plan = sample_plan()
    plan["plan_version"] = True
    issues = check_plan(plan)
    assert _codes(issues) == {"plan_version_unsupported"}


@pytest.mark.parametrize(
    "mutate",
    [
        lambda plan: plan["adventure"].__setitem__("nodes", 5),
        lambda plan: plan["adventure"].__setitem__("start_node_ids", 5),
        lambda plan: plan["adventure"].__setitem__("objectives", 5),
        lambda plan: plan["adventure"].__setitem__("milestones", 5),
        lambda plan: plan["adventure"]["world_seed"].__setitem__("facts", 5),
        lambda plan: node_by_id(plan, "arrival").__setitem__("transitions", 5),
        lambda plan: node_by_id(plan, "arrival").__setitem__("on_complete", 5),
        lambda plan: plan["adventure"].__setitem__("chapters", 5),
        lambda plan: plan["catalogs"].__setitem__("encounters", 5),
    ],
)
def test_check_plan_reports_non_list_fields_without_crashing(mutate) -> None:
    plan = sample_plan()
    mutate(plan)
    issues = check_plan(plan)
    assert any(item["code"] == "plan_field_invalid" for item in issues)
    assert all(item["severity"] in ("blocker", "warning") for item in issues)
    with pytest.raises(PlanError):
        require_valid_plan(plan)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("chapter_dir", "../../escaped_chapter"),
        ("chapter_dir", "a/b"),
        ("chapter_dir", ".."),
        ("book_id", "../../escaped_book"),
        ("book_id", "a/b"),
        ("book_id", ".."),
    ],
)
def test_plan_rejects_path_like_resource_ids(field: str, value: str) -> None:
    plan = sample_plan()
    if field == "chapter_dir":
        plan["module"]["chapter_dir"] = value
        expected_path = "module.chapter_dir"
    else:
        plan["world"]["book"]["id"] = value
        expected_path = "world.book.id"
    issues = check_plan(plan)
    matching = [
        item for item in issues
        if item["code"] == "plan_id_rule_invalid" and item["path"] == expected_path
    ]
    assert matching, issues
    with pytest.raises(PlanError):
        require_valid_plan(plan)
