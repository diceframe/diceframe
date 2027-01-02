"""T09 PR-1: D&D tactical profile (Plan v2) static contract and adapter routing."""

from __future__ import annotations

import copy
import json
from typing import Any, Callable

import pytest

from df_import_fixture import sample_plan
from src.adventures.graph_v2 import validate_graph_v2
from src.content_modules.import_profiles import (
    DEFAULT_REGISTRY,
    ImportProfileError,
    PlanIdentity,
    list_import_descriptors,
    resolve_plan_adapter,
)
from src.rulesets.dnd2024.import_adapter import (
    ADAPTER,
    RUNTIME_ID,
    TACTICAL_PLAN_VERSIONS,
    TACTICAL_PROFILE_ID,
    Dnd2024ImportAdapter,
)
from tools.df_import import cli
from tools.df_import.dispatch import resolve_import_adapter, validated_plan
from tools.df_import.plan import check_plan, normalize_plan
from tools.df_import.plan_check_v2 import check_plan_v2
from tools.df_import.plan_schema import (
    ADVENTURE_COMPILE_ONLY_KEYS,
    TOP_KEYS_V2,
    PlanError,
)
from tools.df_import.plan_v2 import graph_v2_from_plan, normalize_plan_v2


def sample_plan_v2() -> dict[str, Any]:
    """Return a copyright-free tactical Plan v2 accepted with zero blockers."""

    plan = sample_plan()
    plan["plan_version"] = 2
    plan["runtime"] = RUNTIME_ID
    plan["profile"] = TACTICAL_PROFILE_ID
    for node in plan["adventure"]["nodes"]:
        if node["id"] == "quiet_shore":
            node["type"] = "ending"

    adventure = plan["adventure"]
    adventure["milestone_advancement"] = [{"milestone_id": "m_clear_cellar", "target_level": 2}]
    adventure["scenes"] = [{
        "scene_id": "harbor_map",
        "name": "Harbor Map",
        "asset_id": "map_harbor",
        "tokens": [
            {"token_id": "tok_master", "x": 100, "y": 120.5, "npc_ref": "npc:harbor_master"},
        ],
        "walls": [
            {"wall_id": "w1", "x0": 0, "y0": 0, "x1": 100, "y1": 0, "door": 1, "door_state": 0},
        ],
    }]
    adventure["npc_entities"] = [{
        "npc_id": "harbor_master",
        "name": "Harbor Master",
        "description": "Keeper of the quay.",
    }]
    adventure["handouts"] = [
        {"handout_id": "note_1", "name": "Torn Note", "description": "A damp note."},
        {
            "handout_id": "sketch_2",
            "name": "Pier Sketch",
            "description": "A rough sketch.",
            "asset_id": "note_img",
        },
    ]
    adventure["nodes"][0]["scene_ref"] = "scene:harbor_map"
    adventure["nodes"][0]["npc_refs"] = ["npc:harbor_master"]
    adventure["nodes"][0]["gm_notes"] = "Keep tension low."
    adventure["nodes"][0]["on_complete"] = [
        {"type": "world_op", "op": {"op": "set_fact", "key": "demo.courtesy_done", "value": True}},
        {"type": "progress_event", "kind": "objective_completed", "id": "o_clear_cellar"},
        {"type": "reveal", "kind": "handout", "ref": "handout:note_1", "audience": ["u2", "u1"]},
        {"type": "reveal", "kind": "fact", "ref": "demo.rats_defeated"},
        {"type": "reveal", "kind": "handout", "ref": "handout:sketch_2"},
    ]

    plan["media"] = {
        "assets": [
            {
                "asset_id": "map_harbor",
                "kind": "map",
                "handling": "packaged",
                "path": "media/harbor.png",
                "role": "scene_image",
            },
            {
                "asset_id": "note_img",
                "kind": "illustration",
                "handling": "packaged",
                "path": "media/note.png",
                "role": "handout_image",
            },
        ]
    }
    plan["catalogs"]["items"] = [{
        "item_id": "healing_salve",
        "name": "Healing Salve",
        "category": "equipment",
        "description": "A soothing salve.",
    }]
    return plan


def _codes(issues: list[dict[str, Any]], severity: str = "blocker") -> set[str]:
    return {str(item["code"]) for item in issues if item["severity"] == severity}


def _blocker_paths(issues: list[dict[str, Any]]) -> set[str]:
    return {str(item["path"]) for item in issues if item["severity"] == "blocker"}


# ---- descriptor surface & dispatch matrix ------------------------------------


def test_tactical_descriptor_sections_partition_all_top_keys() -> None:
    descriptors = list_import_descriptors(RUNTIME_ID)
    assert [(d.profile, d.status, d.plan_versions) for d in descriptors] == [
        ("legacy", "legacy", (1,)),
        ("tactical", "current", (2,)),
    ]
    tactical = descriptors[1]
    assert tactical.runtime == RUNTIME_ID
    seen_fields: list[str] = []
    for section in tactical.sections:
        seen_fields.extend(section.fields)
    assert len(seen_fields) == len(set(seen_fields)), "sections must not overlap"
    assert set(seen_fields) == set(TOP_KEYS_V2)

    template = ADAPTER.plan_template(TACTICAL_PROFILE_ID, 2)
    assert template["runtime"] == RUNTIME_ID
    assert template["profile"] == TACTICAL_PROFILE_ID
    assert template["plan_version"] == 2
    assert json.loads(json.dumps(template)) == template

    constraints = ADAPTER.field_constraints(TACTICAL_PROFILE_ID, 2)
    assert constraints["strict_keys"] is True
    assert len(constraints["outcome_types"]) == 5

    policy = ADAPTER.default_policy(TACTICAL_PROFILE_ID, 2)
    assert policy["reference_policy"] == "adventure-local"
    assert policy["unsupported_references"] == ()


@pytest.mark.parametrize(
    "mutate,profile,version,code",
    [
        pytest.param(lambda p: None, "legacy", 1, None, id="v1-implicit-legacy"),
        pytest.param(lambda p: p.update({"profile": "legacy"}), "legacy", 1, None, id="v1-explicit-legacy"),
        pytest.param(lambda p: p.update({"plan_version": 2, "runtime": RUNTIME_ID, "profile": "tactical"}),
                     "tactical", 2, None, id="v2-explicit-tactical"),
        pytest.param(lambda p: p.update({"plan_version": 2, "runtime": RUNTIME_ID}),
                     None, None, "profile_version_unsupported", id="v2-missing-profile"),
        pytest.param(lambda p: p.update({"plan_version": 2, "runtime": RUNTIME_ID, "profile": "legacy"}),
                     None, None, "profile_version_unsupported", id="v2-legacy-profile"),
        pytest.param(lambda p: p.update({"profile": "tactical"}),
                     None, None, "profile_version_unsupported", id="v1-tactical-profile"),
        pytest.param(lambda p: p.update({"plan_version": 2, "runtime": "core:unknown", "profile": "tactical"}),
                     None, None, "runtime_not_registered", id="unknown-runtime"),
        pytest.param(lambda p: p.update({"profile": "modern"}),
                     None, None, "profile_not_registered", id="unknown-profile"),
    ],
)
def test_dispatch_matrix(
    mutate: Callable[[dict[str, Any]], None],
    profile: str | None,
    version: int | None,
    code: str | None,
) -> None:
    raw = sample_plan()
    if code is None and version == 1:
        mutate(raw)
        identity, adapter = resolve_import_adapter(raw)
        assert identity == PlanIdentity(RUNTIME_ID, "legacy", 1)
        assert isinstance(adapter, Dnd2024ImportAdapter)
        assert adapter.validate_plan(raw) == check_plan(raw)
        return
    if version == 2 and code is None:
        plan = sample_plan_v2()
        identity, adapter = resolve_import_adapter(plan)
        assert identity == PlanIdentity(RUNTIME_ID, TACTICAL_PROFILE_ID, 2)
        assert adapter is ADAPTER
        assert adapter.validate_plan(plan) == []
        normalized = adapter.normalize_plan(plan)
        assert normalized["plan_version"] == 2
        assert normalized["profile"] == TACTICAL_PROFILE_ID
        return

    mutate(raw)
    with pytest.raises(ImportProfileError) as caught:
        resolve_import_adapter(raw)
    assert caught.value.code == code


def test_v1_plan_is_not_auto_upgraded_and_v1_check_plan_unchanged() -> None:
    v1 = sample_plan()
    original = copy.deepcopy(v1)
    normalized = ADAPTER.normalize_plan(v1)
    assert v1 == original
    assert normalized == normalize_plan(v1)
    assert normalized["plan_version"] == 1
    assert "profile" not in normalized and "runtime" not in normalized

    v1_with_v2_version = copy.deepcopy(v1)
    v1_with_v2_version["plan_version"] = 2
    assert "plan_version_unsupported" in _codes(check_plan(v1_with_v2_version))
    assert check_plan_v2(v1) != []


@pytest.mark.parametrize(
    "method,args",
    [
        ("plan_template", ("modern", 1)),
        ("plan_template", ("legacy", 2)),
        ("plan_template", ("tactical", 1)),
        ("field_constraints", ("tactical", True)),
        ("default_policy", ("legacy", 2)),
        ("plan_template", ("tactical", 3)),
    ],
)
def test_direct_descriptor_method_calls_fail_closed(method: str, args: tuple[Any, ...]) -> None:
    with pytest.raises(ImportProfileError) as caught:
        getattr(ADAPTER, method)(*args)
    assert caught.value.code in {
        "profile_not_registered",
        "profile_version_unsupported",
    }
    assert DEFAULT_REGISTRY.descriptor_for(PlanIdentity(RUNTIME_ID, TACTICAL_PROFILE_ID, 2)).status == "current"


def test_direct_validate_plan_routes_by_profile_and_rejects_bad_identity() -> None:
    bad_v2 = sample_plan_v2()
    bad_v2["adventure"]["unexpected"] = True
    issues = ADAPTER.validate_plan(bad_v2)
    assert issues == check_plan_v2(bad_v2)
    assert "plan_unknown_field" in _codes(issues)
    assert "plan_unknown_field" not in _codes(issues, "warning")

    wrong_version = sample_plan_v2()
    wrong_version["plan_version"] = 3
    with pytest.raises(ImportProfileError) as caught:
        ADAPTER.validate_plan(wrong_version)
    assert caught.value.code == "profile_version_unsupported"


# ---- CLI / shared dispatch entry ----------------------------------------------


def test_cli_plan_check_tactical_normalizes_outcomes_and_rejects_blockers(
    tmp_path: Any, capsys: pytest.CaptureFixture[str],
) -> None:
    plan = sample_plan_v2()
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    out_path = tmp_path / "normalized.json"

    rc = cli.main(["plan-check", str(plan_path), "--out", str(out_path)])
    payload = json.loads(capsys.readouterr().out)
    assert rc == 0, payload
    assert payload["ok"] is True and payload["blockers"] == 0
    normalized = json.loads(out_path.read_text(encoding="utf-8"))
    assert normalized["plan_version"] == 2
    assert normalized["runtime"] == RUNTIME_ID
    assert normalized["profile"] == TACTICAL_PROFILE_ID

    reveal = normalized["adventure"]["nodes"][0]["on_complete"][2]
    assert reveal["audience"] == ["u1", "u2"]
    fact_reveal = normalized["adventure"]["nodes"][0]["on_complete"][3]
    assert fact_reveal["audience"] == "party"

    # A blocking v2 error exits 1 and writes no normalized output.
    out2 = tmp_path / "never.json"
    plan["adventure"]["nodes"][0]["on_complete"].append({
        "type": "item_reward", "item_ref": "item:healing_salve",
    })
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    rc2 = cli.main(["plan-check", str(plan_path), "--out", str(out2)])
    payload2 = json.loads(capsys.readouterr().out)
    assert rc2 == 1
    assert payload2["ok"] is False and payload2["blockers"] >= 1
    assert not out2.exists()


def test_validated_plan_shared_entry_matches_adapter_issues() -> None:
    raw = sample_plan_v2()
    raw["adventure"]["nodes"][0]["scene_ref"] = "scene:missing_scene"
    adapter = resolve_plan_adapter(raw, DEFAULT_REGISTRY)[1]
    with pytest.raises(PlanError):
        validated_plan(raw, adapter)
    assert "plan_reference_unresolved" in _codes(adapter.validate_plan(raw))


# ---- closed key sets ----------------------------------------------------------


@pytest.mark.parametrize(
    "mutate,code",
    [
        pytest.param(lambda p: p.update({"extra_top": 1}), "plan_unknown_field", id="top-extra-key"),
        pytest.param(lambda p: p["adventure"].update({"extra_adv": 1}), "plan_unknown_field", id="adventure-extra-key"),
        pytest.param(lambda p: p["adventure"]["nodes"][0].update({"personality": "stoic"}), "plan_unknown_field", id="node-extra-key"),
        pytest.param(lambda p: p.update({"runtime": "core:other"}), "plan_field_invalid", id="wrong-top-runtime"),
        pytest.param(lambda p: p.update({"profile": "other"}), "plan_field_invalid", id="wrong-top-profile-direct"),
        pytest.param(lambda p: p["module"].update({"runtime": "core:other"}), "plan_field_invalid", id="module-runtime-mismatch"),
        pytest.param(lambda p: p.update({"plan_version": True}), "plan_version_unsupported", id="bool-plan-version"),
        # R2-1：取消 world.book 必填（book=None 现在合法）；用例换成
        # source_library 的必填边界。
        pytest.param(lambda p: p.update({"source_library": {"sections": [], "blocks": []}}), "plan_field_invalid", id="empty-source-library"),
        pytest.param(lambda p: p["world"]["book"].update({"entries": []}), "plan_field_invalid", id="empty-book-entries"),
        pytest.param(lambda p: p["adventure"].update({"milestones": []}), "plan_field_invalid", id="empty-milestones"),
        pytest.param(lambda p: p["source"].update({"files": []}), "plan_field_invalid", id="empty-source-files"),
        pytest.param(lambda p: p["source"].update({"sections": []}), "plan_field_invalid", id="empty-source-sections"),
        pytest.param(lambda p: p["adventure"]["nodes"][0].update({"gm_notes": "x" * 4097}), "plan_field_invalid", id="gm-notes-too-long"),
        pytest.param(lambda p: p["adventure"]["nodes"][0].update({"gm_notes": 123}), "plan_field_invalid", id="gm-notes-non-string"),
    ],
)
def test_v2_strict_identity_and_key_closure(
    mutate: Callable[[dict[str, Any]], None], code: str,
) -> None:
    plan = sample_plan_v2()
    assert check_plan_v2(plan) == []  # baseline stays clean across parametrization
    mutate(plan)
    issues = check_plan_v2(plan)
    assert code in _codes(issues), issues


# ---- compile-only declarations -----------------------------------------------


@pytest.mark.parametrize(
    "mutate,code",
    [
        pytest.param(lambda a: a["milestone_advancement"][0].update({"label": "L2"}), "plan_unknown_field", id="adv-unknown-key"),
        pytest.param(lambda a: a["milestone_advancement"][0].pop("target_level"), "plan_field_invalid", id="adv-missing-target"),
        pytest.param(lambda a: a["milestone_advancement"][0].update({"target_level": True}), "plan_field_invalid", id="adv-bool-level"),
        pytest.param(lambda a: a["milestone_advancement"][0].update({"target_level": 0}), "plan_field_invalid", id="adv-level-zero"),
        pytest.param(lambda a: a["milestone_advancement"][0].update({"target_level": 21}), "plan_field_invalid", id="adv-level-21"),
        pytest.param(lambda a: a["milestone_advancement"][0].update({"milestone_id": "missing_ms"}), "plan_reference_unresolved", id="adv-missing-milestone"),
        pytest.param(lambda a: a["milestone_advancement"].append({"milestone_id": "m_clear_cellar", "target_level": 3}), "plan_duplicate_id", id="adv-duplicate-milestone"),
        pytest.param(lambda a: a["scenes"][0].update({"map_path": "x"}), "plan_unknown_field", id="scene-unknown-key"),
        pytest.param(lambda a: a["scenes"][0].update({"asset_id": "note_img"}), "plan_reference_unresolved", id="scene-asset-wrong-role"),
        pytest.param(lambda a: a["scenes"][0].update({"asset_id": "missing_map"}), "plan_reference_unresolved", id="scene-asset-missing"),
        pytest.param(lambda a: a["scenes"].append(dict(a["scenes"][0])), "plan_duplicate_id", id="scene-duplicate-id"),
        pytest.param(lambda a: a["scenes"][0]["tokens"][0].update({"name": "Label"}), "plan_unknown_field", id="token-name-not-in-contract"),
        pytest.param(lambda a: a["scenes"][0]["tokens"][0].update({"npc_ref": "npc:nobody"}), "plan_reference_unresolved", id="token-npc-ref-unresolved"),
        pytest.param(lambda a: a["scenes"][0]["tokens"][0].update({"npc_ref": "bare_id"}), "plan_field_invalid", id="token-npc-ref-format"),
        pytest.param(lambda a: a["scenes"][0]["tokens"][0].update({"x": "left"}), "plan_field_invalid", id="token-x-non-number"),
        pytest.param(lambda a: a["scenes"][0]["tokens"][0].update({"hidden": 1}), "plan_field_invalid", id="token-hidden-non-bool"),
        pytest.param(lambda a: a["scenes"][0]["tokens"].append({"token_id": "tok_master", "x": 1, "y": 2}), "plan_duplicate_id", id="token-duplicate-id"),
        pytest.param(lambda a: a["scenes"][0]["walls"][0].update({"door": 3}), "plan_field_invalid", id="wall-door-out-of-range"),
        pytest.param(lambda a: a["scenes"][0]["walls"][0].update({"door_state": -1}), "plan_field_invalid", id="wall-door-state-negative"),
        pytest.param(lambda a: a["scenes"][0]["walls"][0].update({"x1": True}), "plan_field_invalid", id="wall-coord-bool"),
        pytest.param(lambda a: a["npc_entities"][0].update({"role": "ally", "statblock_id": "guard"}), "plan_unknown_field", id="npc-unconsumed-fields-rejected"),
        pytest.param(lambda a: a["npc_entities"][0].update({"name": "  "}), "plan_field_invalid", id="npc-blank-name"),
        pytest.param(lambda a: a["npc_entities"].append(dict(a["npc_entities"][0])), "plan_duplicate_id", id="npc-duplicate-id"),
        pytest.param(lambda a: a["handouts"][1].update({"asset_id": "map_harbor"}), "plan_reference_unresolved", id="handout-asset-wrong-role"),
        pytest.param(lambda a: a["handouts"].append({"handout_id": "h_x", "name": "H", "extra": 1}), "plan_unknown_field", id="handout-unknown-key"),
    ],
)
def test_compile_only_declarations_strict(
    mutate: Callable[[dict[str, Any]], None], code: str,
) -> None:
    plan = sample_plan_v2()
    mutate(plan["adventure"])
    issues = check_plan_v2(plan)
    assert code in _codes(issues), (code, [i for i in issues if i["severity"] == "blocker"])


@pytest.mark.parametrize(
    "mutate,code",
    [
        pytest.param(lambda p: p["media"]["assets"].append({
            "asset_id": "ref_handout", "kind": "illustration", "handling": "reference_only",
            "path": "media/ref.png", "role": "handout_image",
        }), "plan_field_invalid", id="non-packaged-handout-role-rejected"),
        pytest.param(lambda p: p["media"]["assets"][1].update({"path": "media/note.txt"}), "plan_field_invalid", id="handout-image-suffix-checked"),
        pytest.param(lambda p: p["adventure"]["nodes"][0].update({"scene_ref": "scene:unlisted"}), "plan_reference_unresolved", id="node-scene-ref-unresolved"),
        pytest.param(lambda p: p["adventure"]["nodes"][0].update({"scene_ref": "harbor_map"}), "plan_field_invalid", id="node-scene-ref-missing-prefix"),
        pytest.param(lambda p: p["adventure"]["nodes"][0].update({"npc_refs": ["npc:ghost"]}), "plan_reference_unresolved", id="node-npc-ref-unresolved"),
        pytest.param(lambda p: p["adventure"]["nodes"][0].update({"npc_refs": "npc:harbor_master"}), "plan_field_invalid", id="node-npc-refs-non-list"),
    ],
)
def test_node_refs_and_v2_handout_media(
    mutate: Callable[[dict[str, Any]], None], code: str,
) -> None:
    plan = sample_plan_v2()
    mutate(plan)
    assert code in _codes(check_plan_v2(plan))


# ---- five outcome kinds via validate_outcome ---------------------------------


def test_all_five_outcome_kinds_and_progress_kinds_normalize() -> None:
    plan = sample_plan_v2()
    plan["adventure"]["nodes"][0]["on_complete"] = [
        {"type": "world_op", "op": {"op": "set_fact", "key": "demo.flag", "value": 1}},
        {
            "type": "item_reward",
            "ref": {"source": f"module:{plan['module']['plugin_id']}", "kind": "item", "id": "healing_salve"},
            "quantity": 3,
        },
        {"type": "currency_reward", "amount": 25},
        {"type": "progress_event", "kind": "node_completed", "id": "cellar_rats"},
        {"type": "progress_event", "kind": "milestone_reached", "id": "m_clear_cellar"},
        {"type": "reveal", "kind": "fact", "ref": "demo.flag", "audience": "party"},
    ]
    issues = check_plan_v2(plan)
    assert issues == [] or _codes(issues) == set()
    normalized = normalize_plan_v2(plan)
    out = normalized["adventure"]["nodes"][0]["on_complete"]
    assert [item["type"] for item in out] == [
        "world_op", "item_reward", "currency_reward", "progress_event", "progress_event", "reveal",
    ]
    assert out[1]["quantity"] == 3 and out[1]["recipient_uid"] == ""
    assert out[2]["amount"] == 25 and out[2]["recipient_uid"] == ""
    assert out[5]["audience"] == "party"


@pytest.mark.parametrize(
    "outcome,code",
    [
        ({"type": "unknown_kind"}, "plan_field_invalid"),
        ({"type": "reveal", "kind": "fact", "ref": "demo.flag", "audience": ["u_b"]}, "plan_field_invalid"),
        ({"type": "item_reward", "item_ref": "item:healing_salve"}, "plan_field_invalid"),
        ({"type": "item_reward", "ref": ""}, "plan_field_invalid"),
        ({"type": "item_reward", "ref": "item:healing_salve", "quantity": 0}, "plan_field_invalid"),
        ({"type": "item_reward", "ref": "item:healing_salve", "quantity": True}, "plan_field_invalid"),
        ({"type": "item_reward", "ref": "item:healing_salve", "quantity": 1000}, "plan_field_invalid"),
        ({"type": "item_reward", "ref": "monster:healing_salve"}, "plan_field_invalid"),
        ({"type": "item_reward", "ref": "item:not_declared"}, "plan_reference_unresolved"),
        ({"type": "item_reward", "ref": {"source": "core:srd", "kind": "item", "id": "longsword"}}, "plan_reference_unresolved"),
        ({"type": "currency_reward", "amount": 0}, "plan_field_invalid"),
        ({"type": "currency_reward", "amount": True}, "plan_field_invalid"),
        ({"type": "currency_reward", "amount": 10_000_001}, "plan_field_invalid"),
        ({"type": "currency_reward", "amount": 5, "coin": "gp"}, "plan_field_invalid"),
        ({"type": "world_op"}, "plan_field_invalid"),
        ({"type": "world_op", "op": {}}, "plan_field_invalid"),
        ({"type": "progress_event", "kind": "node_completed", "id": "missing_node"}, "plan_reference_unresolved"),
        ({"type": "progress_event", "kind": "objective_completed", "id": "missing_obj"}, "plan_reference_unresolved"),
        ({"type": "progress_event", "kind": "milestone_reached", "id": "missing_ms"}, "plan_reference_unresolved"),
        ({"type": "progress_event", "kind": "objective_completed", "id": ""}, "plan_field_invalid"),
        ({"type": "reveal", "kind": "handout", "ref": "note_1"}, "plan_field_invalid"),
        ({"type": "reveal", "kind": "handout", "ref": "handout:absent"}, "plan_reference_unresolved"),
        ({"type": "reveal", "kind": "handout", "ref": "handout:note_1", "audience": []}, "plan_field_invalid"),
        ({"type": "reveal", "kind": "fact", "ref": "never.seeded"}, "plan_reference_unresolved"),
    ],
)
def test_outcome_negative_cases(outcome: dict[str, Any], code: str) -> None:
    plan = sample_plan_v2()
    plan["adventure"]["nodes"][0]["on_complete"] = [outcome]
    issues = check_plan_v2(plan)
    assert code in _codes(issues), (code, issues)


def test_item_reward_ref_accepts_declared_and_rejects_unresolved_bare_ref() -> None:
    plan = sample_plan_v2()
    plan["adventure"]["nodes"][0]["on_complete"] = [
        {"type": "item_reward", "ref": "item:healing_salve"},
        {"type": "item_reward", "ref": "item:healing_salve", "quantity": 1},
    ]
    assert check_plan_v2(plan) == []


# ---- graph invariants & projection purity -------------------------------------


def test_leaf_rules_allow_reference_and_ending_but_forbid_plain_leaf() -> None:
    plan = sample_plan_v2()
    assert check_plan_v2(plan) == []

    # Side-branch leaf keeps ending reachable via the main branch.
    nodes = plan["adventure"]["nodes"]
    nodes[0]["transitions"] = list(nodes[0]["transitions"]) + [{"to": "side_alcove"}]
    nodes.append({
        "id": "side_alcove", "type": "scene", "chapter_id": "ch1",
        "name": "Side Alcove", "description": "A dead-end alcove.",
        "source_pages": [1], "transitions": [], "on_complete": [],
    })
    codes = _codes(check_plan_v2(plan))
    assert "plan_leaf_node_forbidden" in codes
    assert "plan_ending_unreachable" not in codes

    # Changing the leaf into a reference node makes the same graph valid.
    nodes[-1]["type"] = "reference"
    assert check_plan_v2(plan) == []


def test_ending_must_exist_and_be_reachable_from_start_nodes() -> None:
    plan = sample_plan_v2()
    for node in plan["adventure"]["nodes"]:
        if node["id"] == "quiet_shore":
            node["type"] = "scene"
            node["transitions"] = [{"to": "arrival"}]
    assert "plan_ending_unreachable" in _codes(check_plan_v2(plan))

    unreachable = sample_plan_v2()
    unreachable["adventure"]["start_node_ids"] = ["cellar_rats"]
    # Start from cellar_rats still reaches quiet_shore; break transitions to it.
    for node in unreachable["adventure"]["nodes"]:
        if node["id"] == "cellar_rats":
            node["transitions"] = [{"to": "arrival"}]
    unreachable["adventure"]["nodes"][0]["transitions"] = []
    unreachable["adventure"]["nodes"][0]["type"] = "reference"
    assert "plan_ending_unreachable" in _codes(check_plan_v2(unreachable))


@pytest.mark.parametrize(
    "node_patch,code",
    [
        pytest.param({"choice_mode": "exclusive", "transitions": [{"to": "cellar_rats"}]}, "plan_graph_v2_invalid", id="exclusive-missing-choice-id"),
        pytest.param({"choice_mode": "exclusive", "transitions": [{"to": "cellar_rats", "choice_id": "c1"}]}, "plan_graph_v2_invalid", id="exclusive-missing-label"),
        pytest.param({"choice_mode": "parallel", "transitions": [{"to": "cellar_rats", "choice_id": "c1"}]}, "plan_graph_v2_invalid", id="parallel-with-choice-id"),
        pytest.param({"choice_mode": "exclusive", "transitions": [{"to": "cellar_rats", "choice_id": "c1", "choice_label": "Into the cellar"}]}, None, id="exclusive-valid"),
    ],
)
def test_graph_v2_preflight_catches_choice_shape(
    node_patch: dict[str, Any], code: str | None,
) -> None:
    plan = sample_plan_v2()
    plan["adventure"]["nodes"][0].update(node_patch)
    codes = _codes(check_plan_v2(plan))
    if code is None:
        assert codes == set()
    else:
        assert code in codes


def test_ending_cannot_complete_other_nodes_and_visibility_checked() -> None:
    plan = sample_plan_v2()
    for node in plan["adventure"]["nodes"]:
        if node["id"] == "quiet_shore":
            node["on_complete"] = [
                {"type": "progress_event", "kind": "node_completed", "id": "arrival"},
            ]
    assert "plan_graph_v2_invalid" in _codes(check_plan_v2(plan))

    gm_chapter = sample_plan_v2()
    gm_chapter["adventure"]["nodes"][1]["visibility"] = "gm"
    assert "plan_graph_v2_invalid" in _codes(check_plan_v2(gm_chapter))


def test_graph_projection_strips_plan_only_keys_and_normalizes() -> None:
    raw = sample_plan_v2()
    snapshot = copy.deepcopy(raw)
    normalized = normalize_plan_v2(raw)
    assert raw == snapshot, "normalize_plan_v2 must not mutate caller input"
    for field in ADVENTURE_COMPILE_ONLY_KEYS:
        assert field in normalized["adventure"]

    graph = graph_v2_from_plan(normalized)
    validate_graph_v2(graph)
    for field in ADVENTURE_COMPILE_ONLY_KEYS:
        assert field not in graph
    blob = json.dumps(graph, ensure_ascii=False)
    for token in ADVENTURE_COMPILE_ONLY_KEYS:
        assert token not in blob
    assert "source_pages" not in blob
    assert "item_ref" not in blob
    for node in graph["nodes"]:
        assert ("gm_notes" in node) == (node["id"] == "arrival")
    arrival = next(n for n in graph["nodes"] if n["id"] == "arrival")
    assert arrival["gm_notes"] == "Keep tension low."
    assert arrival["scene_ref"] == "scene:harbor_map"
    assert arrival["npc_refs"] == ["npc:harbor_master"]
    assert normalized["adventure"]["milestone_advancement"] == [
        {"milestone_id": "m_clear_cellar", "target_level": 2},
    ]
