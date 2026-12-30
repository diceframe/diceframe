"""Regression tests for Adventure v2 AI context, investigation contracts, and examples."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.graph_v2 import AdventureGraphV2Error, project_graph_v2, validate_graph_v2
from src.adventures.investigation_contract import validate_block
from src.adventures.progress import complete_node, new_progress
from src.adventures.scene_context import (
    AdventureSceneContext,
    format_scene_context,
    project_scene_objectives,
)
from src.adventures.script_import import parse_script
from src.commands.check_planner import plan_round_checks
from src.commands.investigation_round import keeper_context, settle_discoveries
from src.engine.game_instance import GameInstance
from src.engine.investigation_seed import prepare_investigation
from src.engine.modules import (
    adventure_runtime_state,
    investigation,
    npc_schedules,
    perception,
    puzzles,
    ruleset_runtime,
)
from src.engine.world_state import apply_world_ops
from src.rules.rule_system import RuleSystem
from src.rulesets.dnd2024.play.contracts import resolve_v2_encounter_access
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import adventure_script_import


class _Inst:
    def __init__(self) -> None:
        self.modules = {"ruleset_runtime": ruleset_runtime.fresh()}
        self.language = "zh-CN"


def _make_local_bundle(
    root: Path,
    name: str,
    encounter_ref: str,
    ref_policy: str | None = "adventure-local",
    *,
    presets: list[dict[str, Any]] | None = None,
) -> Path:
    d = root / name
    (d / "content" / "encounters").mkdir(parents=True)
    (d / "locales" / "zh-CN").mkdir(parents=True)
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "adventure_id": f"test:{name}",
        "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2",
        "world_policy": "portable",
        "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
        "default_locale": "zh-CN",
        "supported_locales": ["zh-CN"],
    }
    if ref_policy:
        manifest["reference_policy"] = ref_policy
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    adv = {
        "schema_version": 1,
        "kind": "adventure",
        "id": name,
        "name": name,
        "source_ref": "test:suite",
        "automation_level": "deterministic",
        "format": "diceframe:adventure-graph-v2",
        "start_node_ids": ["n1"],
        "nodes": [
            {
                "id": "n1",
                "type": "encounter",
                "name": "Bridge Ambush",
                "description": "Goblins attack on the bridge.",
                "encounter_ref": encounter_ref,
                "transitions": [],
            }
        ],
    }
    (d / "adventure.json").write_text(json.dumps(adv), encoding="utf-8")
    if presets is None:
        presets = [
            {
                "id": "local_preset",
                "difficulty": "standard",
                "enemies": [
                    {
                        "id": "g1",
                        "profile_id": "goblin_minion",
                        "hp": 7,
                        "armor_class": 12,
                        "speed": 30,
                        "position": 25,
                        "initiative_modifier": 2,
                        "abilities": {"str": 8, "dex": 15, "con": 10, "int": 10, "wis": 8, "cha": 8},
                        "saving_throws": {"str": -1, "dex": 2, "con": 0, "int": 0, "wis": -1, "cha": -1},
                        "attacks": [
                            {
                                "id": "dagger",
                                "attack_bonus": 4,
                                "damage": "1d4+2",
                                "damage_type": "piercing",
                                "range": 5,
                                "long_range": 60,
                            }
                        ],
                    }
                ],
            }
        ]
    cat = {
        "schema_version": 1,
        "kind": "encounter_catalog",
        "id": "local_pack",
        "name": "Embedded Encounter Catalog",
        "source_ref": "test:suite",
        "automation_level": "deterministic",
        "presets": presets,
    }
    (d / "content" / "encounters" / "local.json").write_text(json.dumps(cat), encoding="utf-8")
    return d


# ---- A1: unified self-contained encounter_ref -------------------------------


def test_a1_local_policy_allows_embedded_profile_preset_ref(tmp_path: Path) -> None:
    _make_local_bundle(tmp_path, "profile_pkg", "encounter_profile:local_preset", "adventure-local")
    bundle = AdventureBundleLoader(tmp_path).load("profile_pkg")
    inst = _Inst()
    prog = {"adventure_id": bundle.manifest.adventure_id, "active_nodes": ["n1"], "completed_nodes": []}
    access = resolve_v2_encounter_access(inst, bundle.adventure, prog, bundle=bundle)
    assert access.mode == "story"
    assert access.encounter_preset_id == "local_preset"
    assert access.unprepared is False

    rt = Dnd2024Runtime()
    rt.load_adventure = lambda _i, _l="", _b=bundle: _b  # type: ignore[method-assign]
    engine = rt._combat_engine(inst, access, "zh-CN")
    assert engine._preset(access.encounter_preset_id) is not None


def test_a1_local_policy_rejects_unknown_profile_preset_ref(tmp_path: Path) -> None:
    _make_local_bundle(tmp_path, "bad_profile_pkg", "encounter_profile:missing_preset", "adventure-local")
    with pytest.raises(AdventureBundleError, match="unresolved local reference"):
        AdventureBundleLoader(tmp_path).load("bad_profile_pkg")


def test_a1_catalog_ref_resolves_single_preset_with_bundle_and_marks_unprepared_without(tmp_path: Path) -> None:
    _make_local_bundle(tmp_path, "catalog_pkg", "encounter_catalog:local_pack", "adventure-local")
    bundle = AdventureBundleLoader(tmp_path).load("catalog_pkg")
    inst = _Inst()
    prog = {"adventure_id": bundle.manifest.adventure_id, "active_nodes": ["n1"], "completed_nodes": []}

    access_with_bundle = resolve_v2_encounter_access(inst, bundle.adventure, prog, bundle=bundle)
    assert access_with_bundle.mode == "story"
    assert access_with_bundle.encounter_preset_id == "local_preset"
    assert access_with_bundle.unprepared is False

    access_without_bundle = resolve_v2_encounter_access(inst, bundle.adventure, prog)
    assert access_without_bundle.mode == "story"
    assert access_without_bundle.encounter_preset_id == ""
    assert access_without_bundle.unprepared is True


def test_a1_script_import_accepts_encounter_profile_marker() -> None:
    md = b"# Quest\n### Ambush {#ambush}\n@encounter encounter_profile:local_preset\n"
    draft = parse_script(md, "quest.md", {"id": "core:dnd2024", "minimum_version": 1}, "en")
    assert draft["references"][0]["kind"] == "encounter_profile"
    assert draft["references"][0]["id"] == "local_preset"


# ---- A2: stalled non-ending leaf & script review blockers -------------------


def test_a2_stalled_gm_projection_and_formatted_notice() -> None:
    graph = validate_graph_v2({
        "schema_version": 1,
        "id": "dead_leaf",
        "start_node_ids": ["a"],
        "nodes": [
            {"id": "a", "type": "scene", "name": "Bridge", "description": "Start.", "transitions": [{"to": "b"}]},
            {"id": "b", "type": "scene", "name": "Alley", "description": "Dead end.", "transitions": []},
        ],
    })
    progress = new_progress(graph)
    complete_node(progress, graph, "a")
    complete_node(progress, graph, "b")
    assert progress["active_nodes"] == []
    assert "ending_node_id" not in progress

    gm_view = project_scene_objectives(graph, progress, viewer_is_gm=True)
    assert gm_view["stalled"] is True
    formatted_zh = format_scene_context(gm_view, "zh-CN", max_chars=2048)
    formatted_en = format_scene_context(gm_view, "en", max_chars=2048)
    assert "停滞" in formatted_zh
    assert "no open nodes left" in formatted_en
    assert project_scene_objectives(graph, progress, viewer_is_gm=False) == {}


def test_a2_script_review_blocks_unreachable_and_dead_leaf_when_endings_exist(tmp_path: Path) -> None:
    from tests.test_module_install_hardening import _make_api

    api, _host, store = _make_api(tmp_path / "data")
    try:
        md = "# Harbor\n### Start {#start}\n@choice End -> end\n@choice Trap -> trap\n### Trap {#trap}\nDead.\n### End {#end}\nDone.\n"
        preview = api.preview_adventure_script(md.encode("utf-8"), "harbor.md", "en")
        draft = preview["draft"]
        nodes = draft["files"]["adventure.json"]["nodes"]
        next(n for n in nodes if n["id"] == "end")["type"] = "ending"
        next(n for n in nodes if n["id"] == "trap")["transitions"] = []
        reviewed = api.review_adventure_script(draft)
        assert "scriptDeadEndLeaf" in reviewed["blockers"]

        nodes.append({
            "id": "orphan",
            "type": "scene",
            "name": "Orphan",
            "description": "Unreachable.",
            "visibility": "gm",
            "optional": False,
            "transitions": [],
        })
        reviewed_orphan = api.review_adventure_script(draft)
        assert "scriptUnreachableScenes" in reviewed_orphan["blockers"]
    finally:
        store.close()


# ---- C1: Markdown GM: notes -> node.gm_notes --------------------------------


def test_c1_gm_notes_attached_to_node_visible_to_gm_only() -> None:
    md = (
        "# Chapter 1\n"
        "You arrive at the keeper's cottage.\n"
        "GM: The key is hidden inside the blue vase.\n"
        "GM: Do not reveal it directly.\n"
        "## Chapter 2\n"
        "Head to the pier.\n"
    )
    draft = parse_script(md.encode("utf-8"), "harbor.md", {"id": "core:dnd2024", "minimum_version": 1}, "zh-CN")
    graph = validate_graph_v2(draft["files"]["adventure.json"])
    assert len(graph["nodes"]) == 2
    first = graph["nodes"][0]
    assert "蓝花瓶" not in first["description"]
    assert "blue vase" in first["gm_notes"]
    assert "Do not reveal it directly." in first["gm_notes"]

    # Public projection strips gm_notes even on public nodes.
    public_graph = json.loads(json.dumps(graph))
    public_graph["nodes"][0]["visibility"] = "public"
    player_graph = project_graph_v2(validate_graph_v2(public_graph), viewer_is_gm=False)
    assert "gm_notes" not in player_graph["nodes"][0]
    assert "blue vase" not in json.dumps(player_graph)

    progress = new_progress(public_graph)
    gm_view = project_scene_objectives(public_graph, progress, viewer_is_gm=True)
    player_view = project_scene_objectives(public_graph, progress, viewer_is_gm=False)
    assert "blue vase" in gm_view["current_nodes"][0]["gm_notes"]
    assert "blue vase" in format_scene_context(gm_view, "en", max_chars=2048)
    assert "blue vase" not in json.dumps(player_view)
    assert "gm_notes" not in json.dumps(player_view)

    # Oversized gm_notes rejected by validator.
    bad = json.loads(json.dumps(graph))
    bad["nodes"][0]["gm_notes"] = "x" * 5000
    with pytest.raises(AdventureGraphV2Error, match="gm_notes"):
        validate_graph_v2(bad)


# ---- B1 + B2: choices, gate states, and bounded resource dereferencing ------


def test_b1_b2_gm_projection_includes_choices_gate_status_and_resources() -> None:
    graph = validate_graph_v2({
        "schema_version": 2,
        "id": "fork_quest",
        "start_node_ids": ["fork"],
        "nodes": [
            {
                "id": "fork",
                "type": "decision",
                "name": "Cellar Fork",
                "description": "Two ways forward.",
                "choice_mode": "exclusive",
                "scene_ref": "scene:cellar",
                "npc_refs": ["npc:warden"],
                "transitions": [
                    {
                        "to": "tunnel",
                        "choice_id": "take_tunnel",
                        "choice_label": "Crawl through the iron grate",
                        "conditions": [{"type": "world.fact_equals", "key": "has_rusty_key", "value": True}],
                    },
                    {
                        "to": "stairs",
                        "choice_id": "take_stairs",
                        "choice_label": "Open the front door",
                    },
                ],
            },
            {"id": "tunnel", "type": "ending", "name": "Tunnel End", "transitions": []},
            {"id": "stairs", "type": "ending", "name": "Stairs End", "transitions": []},
        ],
    })
    progress = new_progress(graph)
    inst = GameInstance(game_key=("web", "b1b2", "bot"))
    resources = {
        "scene": {"cellar": {"id": "cellar", "name": "Damp Cellar", "description": "Cold stone walls."}},
        "npc": {"warden": {"id": "warden", "name": "Night Warden", "description": "Carries a brass lantern."}},
    }

    gm_locked = project_scene_objectives(graph, progress, viewer_is_gm=True, resources=resources, instance=inst)
    node_view = gm_locked["current_nodes"][0]
    assert node_view["type"] == "decision"
    assert node_view["choice_mode"] == "exclusive"
    by_choice = {c["choice_id"]: c for c in node_view["choices"]}
    assert by_choice["take_tunnel"]["has_conditions"] is True
    assert by_choice["take_tunnel"]["unlocked"] is False
    assert by_choice["take_stairs"]["has_conditions"] is False
    assert {r["ref"] for r in gm_locked["referenced_entities"]} == {"scene:cellar", "npc:warden"}

    formatted = format_scene_context(gm_locked, "en", max_chars=4096)
    assert "Crawl through the iron grate" in formatted
    assert "Open the front door" in formatted
    assert "locked" in formatted
    assert "Damp Cellar" in formatted
    assert "Night Warden" in formatted

    apply_world_ops(inst, [{"op": "set_fact", "key": "has_rusty_key", "value": True}])
    gm_open = project_scene_objectives(graph, progress, viewer_is_gm=True, resources=resources, instance=inst)
    by_choice_open = {c["choice_id"]: c for c in gm_open["current_nodes"][0]["choices"]}
    assert by_choice_open["take_tunnel"]["unlocked"] is True

    # Player view never exposes choices, refs, or internal metadata.
    player_view = project_scene_objectives(graph, progress, viewer_is_gm=False, resources=resources, instance=inst)
    assert "choices" not in json.dumps(player_view)
    assert "referenced_entities" not in player_view


# ---- B4: Check Planner receives active adventure scene + clue hints ---------


@pytest.mark.asyncio
async def test_b4_check_planner_receives_scene_view_and_investigation_clue_hints() -> None:
    inst = GameInstance(game_key=("web", "planner", "bot"), rule_id="test")
    inst.players = {
        "p1": {
            "user_id": "p1",
            "character_name": "Alan",
            "character_sheet": {"attributes": {"str": 14, "dex": 12}, "skills": [{"name": "Athletics", "value": 2}]},
        }
    }
    inst.action_queue = [{"user_id": "p1", "text": "Inspect the ledger on the desk"}]
    investigation.register_catalog(inst, {
        "ledger": {
            "title": "Harbor Ledger",
            "target_ref": "desk:ledger",
            "facets": {
                "margin": {
                    "label": "Margin Note",
                    "text": "TOP_SECRET_CLUE_PROSE",
                    "requires_check": True,
                    "required_skill": "spot_hidden",
                    "required_difficulty": "hard",
                }
            },
        }
    })
    scene_view = {
        "current_nodes": [
            {
                "id": "bridge",
                "name": "Gale Rope Bridge",
                "description": "HIGH_WIND_LIMIT: every crossing requires an athletics check.",
            }
        ],
        "objectives": [],
    }
    captured: dict[str, Any] = {}

    class FakeClient:
        async def call_tools(self, _system: str, user_context: str, **_kwargs: Any) -> Any:
            captured["payload"] = json.loads(user_context)
            return SimpleNamespace(
                tool_calls=[{"name": "dice_checks", "arguments": {"checks": []}}],
                total_tokens=5,
                provider_used="fake",
                native_tools=True,
            )

    rule = RuleSystem({
        "rule_id": "test",
        "name": "Test",
        "dice_system": "d20",
        "mechanics": "dnd5e_core",
        "attributes": [{"key": "str", "name": "STR"}, {"key": "dex", "name": "DEX"}],
        "dc_table": {"easy": 10, "normal": 15, "hard": 20},
    })
    await plan_round_checks(inst, rule, FakeClient(), scene_view=scene_view)
    payload = captured["payload"]
    assert payload["scene"] == "Gale Rope Bridge"
    assert "HIGH_WIND_LIMIT" in json.dumps(payload["adventure_scene"])
    assert payload["investigation_clues"] == [
        {
            "id": "ledger:margin",
            "title": "Harbor Ledger",
            "label": "Margin Note",
            "target_ref": "desk:ledger",
            "required_skill": "spot_hidden",
            "required_difficulty": "hard",
        }
    ]
    assert "TOP_SECRET_CLUE_PROSE" not in json.dumps(payload)


# ---- Item 6: investigation action_tag, keeper_context, contracts, seed, puzzles


def test_investigation_reveal_prefers_row_action_tag_and_keeper_context_is_enriched() -> None:
    inst = GameInstance(game_key=("web", "inv", "bot"))
    inst.players = {"p1": {"user_id": "p1", "character_name": "Alice", "character_sheet": {}}}
    investigation.register_catalog(inst, {
        "box": {
            "title": "Locked Box",
            "source_location": "Office",
            "facets": {
                "seal": {
                    "label": "Wax Seal",
                    "text": "HIDDEN_SEAL_TEXT",
                    "requires_action": True,
                    "required_action_tag": "break_seal",
                    "required_difficulty": "hard",
                    "prerequisite_facets": [],
                    "blocked_after_minute": 120,
                }
            },
        }
    })
    puzzles.register_puzzle(inst, {
        "puzzle_id": "pz1",
        "kind": "code_lock",
        "title": "Brass Dial",
        "prompt": "Enter 3 digits",
        "solution": "427",
    })
    npc_schedules.register_agenda(
        inst,
        agenda_id="ag1",
        npc_id="clerk",
        location="office",
        start_minute=10,
        end_minute=60,
        action_label="Sort mail",
        trace_on_complete="Mail sorted neatly",
    )
    npc_schedules.advance_schedules(inst, 60)
    perception.add_personal_overlay(
        inst,
        actor_uid="p1",
        distorted_text="The seal appears to bleed.",
        reality_anchor="It is ordinary red wax.",
    )

    ctx = keeper_context(inst)
    # Secret prose and puzzle solution stay out of GM prompt context.
    assert "HIDDEN_SEAL_TEXT" not in str(ctx)
    assert "427" not in str(ctx)
    assert ctx["catalog"][0]["title"] == "Locked Box"
    assert ctx["catalog"][0]["label"] == "Wax Seal"
    assert ctx["catalog"][0]["required_difficulty"] == "hard"
    assert ctx["catalog"][0]["blocked_after_minute"] == 120
    assert ctx["puzzles"][0]["puzzle_id"] == "pz1"
    assert ctx["puzzles"][0]["prompt"] == "Enter 3 digits"
    assert ctx["agendas"][0]["agenda_id"] == "ag1"
    assert ctx["agendas"][0]["start_minute"] == 10
    assert ctx["agendas"][0]["end_minute"] == 60
    assert ctx["agenda_traces"][0]["text"] == "Mail sorted neatly"
    assert ctx["perception_overlays"][0]["actor_uid"] == "p1"

    # GM row.action_tag overrides empty action.target_text.
    settle_discoveries(
        inst,
        {"discoveries": [{"op": "reveal", "uid": "p1", "item": "box", "facet": "seal", "action_tag": "break_seal"}]},
        "You break the wax seal.",
        [{"user_id": "p1", "action_id": "a1", "target_text": ""}],
        {},
        {"p1"},
    )
    items = investigation.project_for_viewer(inst, "p1")["items"]
    assert items and items[0]["facets"][0]["facet_id"] == "seal"


def test_investigation_contract_seed_and_puzzle_flag_reward() -> None:
    # Duplicate agenda_id rejected.
    with pytest.raises(ValueError, match="duplicate agenda id"):
        validate_block({
            "agendas": [
                {"agenda_id": "a1", "npc_id": "bob", "location": "dock", "start_minute": 0, "end_minute": 10, "action_label": "wait"},
                {"agenda_id": "a1", "npc_id": "bob", "location": "dock", "start_minute": 20, "end_minute": 30, "action_label": "leave"},
            ]
        })

    # Overlapping different locations for the same NPC rejected.
    with pytest.raises(ValueError, match="conflicting NPC agenda"):
        validate_block({
            "agendas": [
                {"agenda_id": "a1", "npc_id": "bob", "location": "dock", "start_minute": 0, "end_minute": 30, "action_label": "wait"},
                {"agenda_id": "a2", "npc_id": "bob", "location": "bank", "start_minute": 20, "end_minute": 40, "action_label": "deposit"},
            ]
        })

    # Whitespace-only strings rejected.
    with pytest.raises(ValueError, match="invalid NPC agenda"):
        validate_block({
            "agendas": [
                {"agenda_id": "a1", "npc_id": "   ", "location": "dock", "start_minute": 0, "end_minute": 10, "action_label": "wait"},
            ]
        })
    with pytest.raises(ValueError, match="invalid puzzle"):
        validate_block({
            "puzzles": [
                {"puzzle_id": "p1", "kind": "code_lock", "title": "   ", "solution": "123"},
            ]
        })

    # Puzzle reward cannot point to a check/action-tag gated facet.
    with pytest.raises(ValueError, match="puzzle reward facet"):
        validate_block({
            "catalog": {
                "clue": {
                    "title": "Clue",
                    "facets": {
                        "locked": {"text": "x", "requires_check": True, "required_skill": "spot"},
                    },
                }
            },
            "puzzles": [
                {
                    "puzzle_id": "p1",
                    "kind": "code_lock",
                    "title": "Safe",
                    "solution": "123",
                    "reward": {"grant_item_id": "clue", "grant_facet_id": "locked"},
                }
            ],
        })

    # Seed persists required_hypotheses; puzzle reward.flag writes world_state.facts.
    inst = GameInstance(game_key=("web", "seed", "bot"))
    inst.players = {"p1": {"user_id": "p1", "character_name": "Alice", "character_sheet": {}}}
    seeded = prepare_investigation(inst, {
        "catalog": {"note": {"title": "Note", "facets": {"front": {"text": "A", "supports_hypotheses": ["h1"]}}}},
        "required_hypotheses": ["h1"],
        "puzzles": [
            {"puzzle_id": "lock", "kind": "code_lock", "title": "Lock", "solution": "99", "reward": {"flag": "vault_unlocked"}}
        ],
    })
    assert seeded["investigation"]["required_hypotheses"] == ["h1"]
    inst.modules.update(seeded)
    res = puzzles.submit_attempt(inst, puzzle_id="lock", actor_uid="p1", answer="99")
    assert res["solved"] is True and res["reward_granted"] is True
    assert inst.world_state["facts"]["vault_unlocked"]["value"] is True


# ---- Item 7: official starter-adventure lantern-harbor ----------------------


def test_lantern_harbor_investigate_branch_is_player_visible_and_has_ending() -> None:
    path = Path("plugins/examples/starter-adventure/adventures/lantern-harbor/adventure.json")
    raw = json.loads(path.read_text(encoding="utf-8"))
    graph = validate_graph_v2(raw)
    endings = [n for n in graph["nodes"] if n["type"] == "ending"]
    assert any(n["id"] == "ending" for n in endings)

    player_graph = project_graph_v2(graph, viewer_is_gm=False)
    beacon = next(n for n in player_graph["nodes"] if n["id"] == "beacon")
    choice_ids = {t["choice_id"] for t in beacon["transitions"]}
    assert choice_ids == {"ask", "investigate"}
    assert "PRIVATE_STARTER_CLUE" not in json.dumps(player_graph)

    gm_graph = project_graph_v2(graph, viewer_is_gm=True)
    assert "PRIVATE_STARTER_CLUE" in json.dumps(gm_graph)
