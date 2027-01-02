"""R3b-5: NPC actor_view whitelists and structural dialogue-context isolation."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from df_import_lighthouse_fixture import (
    lighthouse_plan,
    write_lighthouse_media,
    write_lighthouse_source,
)
from src.adventures.actor_view import (
    ACTOR_VIEW_DIALOGUE,
    ACTOR_VIEW_FIELD,
    ACTOR_VIEW_KNOWLEDGE,
    ActorViewError,
    actor_view_for,
    project_actor_view,
    restrict_projection_for_dialogue,
    validate_actor_view,
    validate_actor_views,
)
from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.gates import gates_satisfied
from src.adventures.graph_v2 import validate_graph_v2
from src.adventures.progress import new_progress, set_scene_anchor
from src.adventures.scene_context import AdventureSceneContext
from src.adventures.source_reading import AdventureSourceReader
from src.commands.prompt_composer import PromptComposer
from src.commands.source_lookup import run_source_lookup, source_lookup_spec_from_context
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state
from src.llm.turn_policy import (
    ProviderCapabilities,
    discover_provider_capabilities,
    work_profile_for,
)
from tools.df_import.v2_build import build_v2

TRUTH_PROBE = "sold the delivered lamp oil"
KNOWLEDGE_PROBE = "he signed the receipt"
LIE_PROBE = "No oil barge ever came"
CONFESSION_PROBE = "the receipt is genuine"
EXPOSURE_RULE_PROBE = "Reading the record never exposes"


def _build_lighthouse(tmp_path: Path) -> tuple[Path, GameInstance, AdventureSceneContext]:
    run_dir = tmp_path / "run"
    write_lighthouse_source(run_dir)
    write_lighthouse_media(run_dir)
    build_dir = tmp_path / "build"
    assert build_v2(lighthouse_plan(), build_dir, source_root=run_dir)["ok"] is True
    bundle = AdventureBundleLoader(build_dir / "adventures").load("lost_lighthouse")
    resolution = SimpleNamespace(bundle=bundle, binding=bundle.binding)
    context = AdventureSceneContext(lambda _inst: resolution)
    instance = GameInstance(
        game_key=("test", "actor-view", "bot"),
        world_id="lighthouse_world",
        rule_id="dnd2024_srd",
        language="en",
    )
    assert instance.bind_adventure(bundle.binding("lighthouse_world")) is True
    progress = new_progress(validate_graph_v2(bundle.adventure))
    set_scene_anchor(progress, "scene:lighthouse")
    adventure_runtime_state.replace_progress(instance, progress)
    instance.world_state = {
        "schema_version": 2,
        "facts": {"keeper.exposed": {"value": False, "visibility": "gm"}},
    }
    return build_dir, instance, context


def _evaluator(instance: GameInstance, progress: dict) -> object:
    return lambda conditions: gates_satisfied(conditions, instance=instance, progress=progress)


def _set_exposed(instance: GameInstance, value: bool) -> None:
    instance.world_state = {
        "schema_version": 2,
        "facts": {"keeper.exposed": {"value": value, "visibility": "public"}},
    }


def test_bundle_validates_actor_view_closed_set_and_gm_scope(tmp_path) -> None:
    build_dir, _instance, _context = _build_lighthouse(tmp_path)
    bundle = AdventureBundleLoader(build_dir / "adventures").load("lost_lighthouse")
    keeper = bundle.entities["npc"]["keeper_marrow"]
    assert keeper[ACTOR_VIEW_FIELD] == {
        ACTOR_VIEW_KNOWLEDGE: [
            "source_block:keeper_knowledge", "source_block:keeper_confession",
        ],
        ACTOR_VIEW_DIALOGUE: [
            "source_block:keeper_lie", "source_block:keeper_confession",
        ],
    }
    validate_actor_views(bundle.entities)

    with pytest.raises(ActorViewError, match="unknown field"):
        validate_actor_view({"is_lie": ["source_block:keeper_lie"]}, "test")
    with pytest.raises(ActorViewError) as unknown_ref:
        validate_actor_views({
            **bundle.entities,
            "npc": {
                **bundle.entities["npc"],
                "keeper_marrow": {
                    **keeper,
                    ACTOR_VIEW_FIELD: {ACTOR_VIEW_DIALOGUE: ["source_block:missing"]},
                },
            },
        })
    assert unknown_ref.value.code == "actor_view_unknown_ref"
    with pytest.raises(ActorViewError) as outside_gm:
        validate_actor_views({
            **bundle.entities,
            "npc": {
                **bundle.entities["npc"],
                "keeper_marrow": {
                    **keeper,
                    ACTOR_VIEW_FIELD: {ACTOR_VIEW_DIALOGUE: ["source_block:lighthouse_log_delivery"]},
                },
            },
        })
    assert outside_gm.value.code == "actor_view_not_in_source_refs"
    with pytest.raises(ActorViewError) as wrong_kind:
        validate_actor_views({
            **bundle.entities,
            "scene": {
                **bundle.entities["scene"],
                "lighthouse": {
                    **bundle.entities["scene"]["lighthouse"],
                    ACTOR_VIEW_FIELD: {ACTOR_VIEW_DIALOGUE: ["source_block:keeper_lie"]},
                },
            },
        })

    assert wrong_kind.value.code == "actor_view_wrong_kind"
    manifest_path = build_dir / "adventures" / "lost_lighthouse" / "manifest.json"
    keeper_path = build_dir / "adventures" / "lost_lighthouse" / "content" / "npcs" / "keeper_marrow.json"
    entity = json.loads(keeper_path.read_text(encoding="utf-8"))
    entity[ACTOR_VIEW_FIELD] = {ACTOR_VIEW_DIALOGUE: ["source_block:missing"]}
    keeper_path.write_text(json.dumps(entity), encoding="utf-8")
    assert manifest_path.exists()
    with pytest.raises(AdventureBundleError, match="actor_view"):
        AdventureBundleLoader(build_dir / "adventures").load("lost_lighthouse")


def test_three_consumers_see_distinct_views_and_condition_routing(tmp_path) -> None:
    _build_dir, instance, context = _build_lighthouse(tmp_path)
    entities = context._resolve_binding(instance).bundle.entities
    progress = adventure_runtime_state.progress_snapshot(instance)
    evaluator = _evaluator(instance, progress)
    keeper = f"npc:keeper_marrow"

    gm = project_actor_view(entities, keeper, consumer="gm", gate_evaluator=evaluator)
    assert gm["consumer"] == "gm" and gm["has_actor_view"] is True
    assert "source_block:keeper_truth" in gm["gm_refs"]
    assert "source_block:keeper_exposure_rule" in gm["gm_refs"]
    assert ACTOR_VIEW_DIALOGUE in gm and ACTOR_VIEW_KNOWLEDGE in gm

    planning = project_actor_view(entities, keeper, consumer="actor_planning", gate_evaluator=evaluator)
    assert [item["ref"] for item in planning["items"]] == ["source_block:keeper_knowledge"]
    assert KNOWLEDGE_PROBE in planning["items"][0]["text"]
    assert TRUTH_PROBE not in json.dumps(planning, ensure_ascii=False)
    assert "source_block:keeper_lie" in planning["gm_only_refs"]

    dialogue = project_actor_view(entities, keeper, consumer="dialogue_writer", gate_evaluator=evaluator)
    assert [item["ref"] for item in dialogue["items"]] == ["source_block:keeper_lie"]
    assert LIE_PROBE in dialogue["items"][0]["text"]
    assert TRUTH_PROBE not in json.dumps(dialogue, ensure_ascii=False)
    assert KNOWLEDGE_PROBE not in json.dumps(dialogue, ensure_ascii=False)

    # Explicit run-state fact flips the applicable dialogue without editing static blocks.
    _set_exposed(instance, True)
    evaluator = _evaluator(instance, progress)
    exposed = project_actor_view(entities, keeper, consumer="dialogue_writer", gate_evaluator=evaluator)
    assert [item["ref"] for item in exposed["items"]] == ["source_block:keeper_confession"]
    assert CONFESSION_PROBE in exposed["items"][0]["text"]
    assert LIE_PROBE not in json.dumps(exposed, ensure_ascii=False)
    assert TRUTH_PROBE not in json.dumps(exposed, ensure_ascii=False)
    assert "sold the delivered lamp oil" in entities["source_block"]["keeper_truth"]["text"]

    # Unknown / failed evaluation never auto-reveals a gated block.
    unresolved = project_actor_view(entities, keeper, consumer="dialogue_writer", gate_evaluator=None)
    assert unresolved["items"] == []
    assert len(unresolved["unresolved_conditions"]) == 2
    assert all(row["reason"] == "evaluator_unavailable" for row in unresolved["unresolved_conditions"])

    failing = project_actor_view(
        entities, keeper, consumer="dialogue_writer",
        gate_evaluator=lambda _conditions: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    assert failing["items"] == []
    assert all(row["reason"] == "evaluation_failed" for row in failing["unresolved_conditions"])


def test_main_narrative_context_is_structurally_isolated_across_tiers(tmp_path) -> None:
    _build_dir, instance, context = _build_lighthouse(tmp_path)
    progress = adventure_runtime_state.progress_snapshot(instance)
    evaluator = _evaluator(instance, progress)
    view = context.turn_context_view(instance)

    assert view["recipe"] == "structured"
    assert "source_block:keeper_truth" in {
        entry["ref"] for entry in view["projection"]["sources"]["references"]
    }
    assert "source_block:keeper_truth" not in {
        entry["ref"] for entry in view["dialogue_projection"]["sources"]["references"]
    }
    assert "source_block:keeper_truth" in view["actor_view_boundary"]["gm_only_refs"]
    assert "source_block:keeper_lie" in view["actor_view_boundary"]["public_refs"]

    composer = PromptComposer(Path("prompts"), Path("templates/rules"))
    composer.set_turn_context_provider(context.turn_context_view)
    capabilities = discover_provider_capabilities(None)
    for tier in ("economy", "standard", "enhanced"):
        meta: dict = {}
        text = asyncio.run(composer.build_user_context(
            instance, "SYS", [{"id": "legacy", "type": "location", "tier": "core",
                               "name": "秘密", "content": "LEGACY_SECRET_SENTINEL"}],
            "Why did the lamp go dark?", provider_name="deepseek",
            provider_capabilities=capabilities, execution_tier=tier, meta=meta,
        ))
        assert LIE_PROBE in text
        assert TRUTH_PROBE not in text
        assert KNOWLEDGE_PROBE not in text
        assert CONFESSION_PROBE not in text
        assert EXPOSURE_RULE_PROBE not in text
        assert "source_block:keeper_truth" not in text
        assert "LEGACY_SECRET_SENTINEL" not in text
        spec = source_lookup_spec_from_context(instance, meta)
        assert spec is not None
        assert "source_block:keeper_truth" not in spec.read_scope
        assert "source_block:keeper_knowledge" not in spec.read_scope
        assert "source_block:lamp_oil_source" in spec.read_scope
        assert meta["adjudication_projection"] == view["projection"]
        trace = __import__(
            "src.engine.modules.table_chronicle", fromlist=["last_context_trace"],
        ).last_context_trace(instance)
        assert trace["execution"]["tier"] == tier
    assert work_profile_for("economy", "ordinary_narration").tier == "economy"


def test_dialogue_lookup_rejects_gm_secret_probe(tmp_path) -> None:
    _build_dir, instance, context = _build_lighthouse(tmp_path)
    composer = PromptComposer(Path("prompts"), Path("templates/rules"))
    composer.set_turn_context_provider(context.turn_context_view)
    meta: dict = {}
    asyncio.run(composer.build_user_context(
        instance, "SYS", [], "Why did the lamp go dark?",
        provider_name="deepseek", meta=meta,
        provider_capabilities=ProviderCapabilities(
            provider_name="deepseek", tool_calls=True,
            on_demand_source_reading=True, limitation_codes=(),
        ),
    ))
    spec = source_lookup_spec_from_context(instance, meta)
    assert spec is not None

    class _Client:
        def __init__(self) -> None:
            self.messages: list[str] = []
            self.tools: list = []

        async def call_tools(self, system_prompt, user_message, *, tools, **_kwargs):
            self.messages.append(user_message)
            self.tools = tools
            return SimpleNamespace(
                tool_calls=[{
                    "name": "read_adventure_source",
                    "arguments": {"refs": ["source_block:keeper_truth", "source_block:lamp_oil_source"]},
                }],
                total_tokens=9, provider_used="deepseek", native_tools=True,
                usage={}, attempted_requests=1,
            )

    client = _Client()
    result = asyncio.run(run_source_lookup(client, instance, spec))
    assert TRUTH_PROBE not in result.text
    assert result.text and "source_block:lamp_oil_source" in result.text
    trace = result.trace
    assert any(
        row["ref"] == "source_block:keeper_truth" and row["reason"] == "not_in_read_scope"
        for row in trace["rejected_refs"]
    )
    assert client.tools and client.tools[0]["function"]["name"] == "read_adventure_source"


def test_human_gm_reader_exposes_truth_and_actor_view(tmp_path) -> None:
    build_dir, instance, context = _build_lighthouse(tmp_path)
    bundle = context._resolve_binding(instance).bundle
    source_reader = AdventureSourceReader(bundle)
    relations = source_reader.relations("npc:keeper_marrow")
    assert relations["kind"] == "npc"
    assert relations["actor_view"][ACTOR_VIEW_DIALOGUE] == [
        "source_block:keeper_lie", "source_block:keeper_confession",
    ]
    assert "source_block:keeper_truth" in {
        entry["ref"] for entry in relations["source_refs"]
    }
    truth = source_reader.read_block("source_block:keeper_truth")
    assert TRUTH_PROBE in truth["block"]["text"]
    assert (build_dir / "adventures" / "lost_lighthouse" / "manifest.json").exists()


def test_legacy_npc_without_actor_view_fails_closed_and_keeps_projection(tmp_path) -> None:
    _build_dir, instance, context = _build_lighthouse(tmp_path)
    entities = context._resolve_binding(instance).bundle.entities
    assert actor_view_for(entities, "npc:clerk_avery") is None

    clerk_planning = project_actor_view(entities, "npc:clerk_avery", consumer="actor_planning")
    clerk_dialogue = project_actor_view(entities, "npc:clerk_avery", consumer="dialogue_writer")
    assert clerk_planning["items"] == [] and clerk_dialogue["items"] == []
    assert clerk_planning["has_actor_view"] is False and clerk_dialogue["has_actor_view"] is False

    # When no present NPC declares actor_view, the derived dialogue projection is identical.
    legacy_entities = {
        **entities,
        "npc": {
            npc_id: {key: value for key, value in npc.items() if key != ACTOR_VIEW_FIELD}
            for npc_id, npc in entities["npc"].items()
        },
    }
    projection = context.turn_context_view(instance)["projection"]
    derived, boundary = restrict_projection_for_dialogue(projection, legacy_entities)
    assert derived == projection
    assert boundary["npc_refs"] == []
    assert actor_view_for(legacy_entities, "npc:keeper_marrow") is None
    assert instance.adventure_binding is not None


def test_distinct_npcs_do_not_share_secrets(tmp_path) -> None:
    _build_dir, instance, context = _build_lighthouse(tmp_path)
    entities = context._resolve_binding(instance).bundle.entities
    npcs = dict(entities["npc"])
    npcs["keeper_marrow"] = {
        **npcs["keeper_marrow"],
        ACTOR_VIEW_FIELD: {ACTOR_VIEW_DIALOGUE: ["source_block:keeper_lie"]},
    }
    npcs["smuggler_vey"] = {
        **npcs["smuggler_vey"],
        "source_refs": [
            *(npcs["smuggler_vey"].get("source_refs") or []),
            {"ref": "source_block:keeper_truth", "role": "reference",
             "usage_hint": "Smuggler's private leverage over Marrow."},
        ],
        ACTOR_VIEW_FIELD: {ACTOR_VIEW_DIALOGUE: ["source_block:smuggler_note"]},
    }
    projection = context.turn_context_view(instance)["projection"]
    projection = dict(projection)
    projection["present_resources"] = [
        *projection["present_resources"],
        {"ref": "npc:smuggler_vey", "kind": "npc", "id": "smuggler_vey",
         "name": "Smuggler Vey", "description": ""},
    ]
    progress = adventure_runtime_state.progress_snapshot(instance)
    derived, boundary = restrict_projection_for_dialogue(
        projection, {**entities, "npc": npcs},
        gate_evaluator=_evaluator(instance, progress),
    )
    serialized = json.dumps(derived, ensure_ascii=False)
    assert TRUTH_PROBE not in serialized
    assert LIE_PROBE in serialized
    assert "source_block:smuggler_note" in boundary["public_refs"]
    assert "source_block:keeper_truth" in boundary["gm_only_refs"]
