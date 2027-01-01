from __future__ import annotations

import copy
import json

import pytest

from df_import_fixture import featured_plan, mutated_plan, node_by_id, sample_plan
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
        (
            lambda plan: node_by_id(plan, "arrival").update(
                {"scene_ref": "scene:harbor_dock"},
            ),
            "plan_reference_unresolved",
        ),
        (
            lambda plan: node_by_id(plan, "arrival").update(
                {"npc_refs": ["npc:innkeeper_vale"]},
            ),
            "plan_reference_unresolved",
        ),
        (
            lambda plan: node_by_id(plan, "quiet_shore")["on_complete"].append(
                {"type": "item_reward", "ref": "item:silver_lantern"},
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


def test_plan_check_rejects_legacy_item_ref_alias() -> None:
    plan = sample_plan()
    node_by_id(plan, "quiet_shore")["on_complete"] = [
        {"type": "item_reward", "item_ref": "item:silver_lantern"},
    ]
    issues = check_plan(plan)
    assert "plan_field_invalid" in _codes(issues)
    assert "item_ref" in issues[0]["path"]


def test_plan_check_rejects_malformed_npc_refs_shape() -> None:
    plan = sample_plan()
    node_by_id(plan, "arrival")["npc_refs"] = "npc:innkeeper_vale"
    issues = check_plan(plan)
    assert "plan_field_invalid" in _codes(issues)


def test_plan_accepts_empty_optional_reference_placeholders() -> None:
    plan = sample_plan()
    node_by_id(plan, "arrival").update({"scene_ref": "", "npc_refs": []})
    assert check_plan(plan) == []


def test_plan_accepts_ability_rules_variants_and_overrides() -> None:
    plan = featured_plan()
    assert check_plan(plan) == []
    normalized = normalize_plan(plan)
    assert normalized["catalogs"]["monsters"][0]["ability_rules"][0]["id"] == "moss_hide"
    assert normalized["catalogs"]["monsters"][2]["base"]["source"] == "core:srd"
    assert normalized["catalogs"]["npcs"][0]["ability_rules"][0]["id"] == "swift_wings"
    assert normalized["catalogs"]["encounters"][0]["enemies"][0]["overrides"] == {"hp": 9}


def test_plan_accepts_local_bare_base_variant() -> None:
    plan = sample_plan()
    plan["catalogs"]["monsters"].append({
        "profile_id": "big_rat",
        "name": "Big Rat",
        "base": "monster:sewer_rat",
        "overrides": {"hp": 14, "armor_class": 13},
        "source_pages": [2],
    })
    assert check_plan(plan) == []


def test_plan_accepts_migrated_trait_rule_in_variant_overrides() -> None:
    plan = featured_plan()
    plan["catalogs"]["monsters"][2]["overrides"] = {
        "traits": [{
            "id": "pack_tactics",
            "name": "Pack Tactics",
            "text": "The scout has advantage when an ally is within 5 feet of the target.",
        }],
        "ability_rules": [{
            "id": "pack_tactics",
            "trait_id": "pack_tactics",
            "trigger": "passive",
            "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
            "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
        }],
    }
    assert check_plan(plan) == []


def _variant_chain_plan(length: int) -> dict:
    plan = sample_plan()
    plan["catalogs"]["monsters"] = [{
        "profile_id": "chain_0",
        "name": "Chain Zero",
        "hp": 5,
        "armor_class": 12,
        "speed": 30,
        "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
        "attacks": [{"id": "bite", "name": "Bite", "damage": "1d4", "attack_bonus": 2, "range": 5}],
        "description": "Base of the variant chain.",
        "creature_type": "beast",
        "source_pages": [1],
    }]
    for index in range(1, length + 1):
        plan["catalogs"]["monsters"].append({
            "profile_id": f"chain_{index}",
            "name": f"Chain {index}",
            "base": f"monster:chain_{index - 1}",
            "overrides": {"hp": 5 + index},
            "source_pages": [1],
        })
    plan["catalogs"]["encounters"][0]["enemies"] = [{"ref": "monster:chain_0", "count": 1}]
    plan["catalogs"]["encounters"][1]["enemies"] = [{"ref": "monster:chain_0", "count": 1}]
    return plan


def test_plan_check_variant_graph_depth_boundary() -> None:
    assert check_plan(_variant_chain_plan(9)) == []
    issues = check_plan(_variant_chain_plan(10))
    assert "plan_field_invalid" in _codes(issues)
    depth = [item for item in issues if "exceeds depth 8" in item["message"]]
    assert [item["path"] for item in depth] == ["catalogs.monsters[10].base"]


def test_plan_check_variant_graph_rejects_missing_self_and_cycle() -> None:
    plan = sample_plan()
    plan["catalogs"]["monsters"].append({
        "profile_id": "orphan_variant", "name": "Orphan Variant",
        "base": "monster:missing", "overrides": {"hp": 5}, "source_pages": [1],
    })
    issues = check_plan(plan)
    assert "plan_reference_unresolved" in _codes(issues)

    self_plan = sample_plan()
    self_plan["catalogs"]["monsters"].append({
        "profile_id": "self_variant", "name": "Self Variant",
        "base": "monster:self_variant", "overrides": {"hp": 5}, "source_pages": [1],
    })
    issues = check_plan(self_plan)
    assert any("self reference" in item["message"] for item in issues)

    cycle_plan = sample_plan()
    cycle_plan["catalogs"]["monsters"].extend([
        {
            "profile_id": "cycle_a", "name": "Cycle A",
            "base": "monster:cycle_b", "overrides": {"hp": 5}, "source_pages": [1],
        },
        {
            "profile_id": "cycle_b", "name": "Cycle B",
            "base": "monster:cycle_a", "overrides": {"hp": 5}, "source_pages": [1],
        },
    ])
    issues = check_plan(cycle_plan)
    assert any("cycle" in item["message"] for item in issues)


@pytest.mark.parametrize(
    ("mutate", "expected_code", "path_fragment"),
    [
        (
            lambda plan: plan["catalogs"]["monsters"][0]["ability_rules"][0].update(
                {"trigger": "on_cast"},
            ),
            "plan_field_invalid",
            "catalogs.monsters[0].ability_rules",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][0].update({"ability_rules": None}),
            "plan_field_invalid",
            "catalogs.monsters[0].ability_rules",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][0]["ability_rules"][0].update(
                {"trait_id": "pack_tactics"},
            ),
            "plan_field_invalid",
            "catalogs.monsters[0].ability_rules",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][0]["ability_rules"][0].update(
                {"effects": []},
            ),
            "plan_field_invalid",
            "catalogs.monsters[0].ability_rules",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][0]["ability_rules"][0].update(
                {"effects": [{"damage": {"dice": "1d6", "type": "fire"}}]},
            ),
            "plan_field_invalid",
            "catalogs.monsters[0].ability_rules",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"].__setitem__(0, {
                "profile_id": "sewer_rat", "name": "Sewer Rat", "overrides": {"hp": 9},
            }),
            "plan_field_invalid",
            "catalogs.monsters[0].base",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2].update({
                "base": "npc_statblock:innkeeper_vale",
            }),
            "plan_field_invalid",
            "catalogs.monsters[2].base",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2].update({
                "base": {"source": "module:other-module", "kind": "monster", "id": "x"},
            }),
            "plan_field_invalid",
            "catalogs.monsters[2].base",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2].update({
                "base": {"kind": "monster", "id": "goblin-warrior"},
            }),
            "plan_field_invalid",
            "catalogs.monsters[2].base",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2].update({"base": 42}),
            "plan_field_invalid",
            "catalogs.monsters[2].base",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2].update({"hp": 9}),
            "plan_unknown_field",
            "catalogs.monsters[2].hp",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2]["overrides"].update({"bogus": 1}),
            "plan_field_invalid",
            "catalogs.monsters[2].overrides.bogus",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2]["overrides"].update({"name": "X"}),
            "plan_field_invalid",
            "catalogs.monsters[2].overrides.name",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2]["overrides"].update({"hp": None}),
            "plan_field_invalid",
            "catalogs.monsters[2].overrides.hp",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2]["overrides"].update(
                {"base": "monster:x"},
            ),
            "plan_field_invalid",
            "catalogs.monsters[2].overrides.base",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2].update({"overrides": []}),
            "plan_field_invalid",
            "catalogs.monsters[2].overrides",
        ),
        (
            lambda plan: plan["catalogs"]["monsters"][2]["overrides"].update({
                "ability_rules": [{
                    "id": "bad", "name": "Bad", "text": "Bad rule.",
                    "trigger": "on_cast",
                    "effects": [{"damage": {"dice": "1d6", "type": "fire"}}],
                }],
            }),
            "plan_field_invalid",
            "catalogs.monsters[2].overrides.ability_rules",
        ),
        (
            lambda plan: plan["catalogs"]["encounters"][0]["enemies"][0]["overrides"].update(
                {"bogus": 1},
            ),
            "plan_field_invalid",
            "catalogs.encounters[0].enemies[0].overrides.bogus",
        ),
        (
            lambda plan: plan["catalogs"]["encounters"][0]["enemies"][0]["overrides"].update(
                {"hp": None},
            ),
            "plan_field_invalid",
            "catalogs.encounters[0].enemies[0].overrides.hp",
        ),
        (
            lambda plan: plan["catalogs"]["encounters"][0]["enemies"][0]["overrides"].update({
                "ability_rules": [{
                    "id": "bad", "name": "Bad", "text": "Bad rule.",
                    "trigger": "on_cast",
                    "effects": [{"damage": {"dice": "1d6", "type": "fire"}}],
                }],
            }),
            "plan_field_invalid",
            "catalogs.encounters[0].enemies[0].overrides.ability_rules",
        ),
        (
            lambda plan: plan["catalogs"]["npcs"].__setitem__(0, {
                "statblock_id": "innkeeper_vale", "name": "Innkeeper Vale",
                "base": {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
            }),
            "plan_field_invalid",
            "catalogs.npcs[0].base",
        ),
    ],
)
def test_plan_check_rejects_bad_ability_rules_variants_and_overrides(
    mutate, expected_code: str, path_fragment: str,
) -> None:
    plan = featured_plan()
    mutate(plan)
    issues = check_plan(plan)
    assert expected_code in _codes(issues)
    assert any(path_fragment in item["path"] for item in issues), [
        (item["code"], item["path"], item["message"]) for item in issues
    ]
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
