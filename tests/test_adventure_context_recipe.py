"""R3a-2 bundle recipe declaration and AdventureSceneContext structured adapter."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.graph_v2 import validate_graph_v2
from src.adventures.progress import new_progress, set_scene_anchor
from src.adventures.scene_context import AdventureSceneContext
from src.adventures.source_reading import AdventureSourceReader
from src.commands.prompt_composer import PromptComposer
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state, table_chronicle


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_bundle(tmp_path: Path, *, recipe: str | None = "structured") -> Path:
    package = tmp_path / "adventures" / "ctx_pkg"
    manifest = {
        "schema_version": 1,
        "adventure_id": "user:ctx_pkg",
        "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2",
        "world_policy": "portable",
        "recommended_world_id": "",
        "required_runtime": {"id": "test:ctx", "minimum_version": 1},
        "default_locale": "zh-CN",
        "supported_locales": ["zh-CN"],
        "reference_policy": "adventure-local",
    }
    if recipe is not None:
        manifest["context_recipe"] = recipe
    _write_json(package / "manifest.json", manifest)
    _write_json(package / "adventure.json", {
        "schema_version": 2,
        "kind": "adventure",
        "id": "ctx_pkg",
        "source_ref": "test:ctx_pkg",
        "automation_level": "guided",
        "format": "diceframe:adventure-graph-v2",
        "name": "Structured Ctx",
        "chapters": [{"id": "ch1", "name": "Ch1"}],
        "nodes": [{
            "id": "start_node",
            "type": "scene",
            "chapter_id": "ch1",
            "name": "酒馆委托",
            "description": "NODE_DESC_SENTINEL",
            "scene_ref": "scene:tavern",
            "npc_refs": ["npc:clerk"],
            "transitions": [],
            "source_refs": [
                {"ref": "source_block:terms", "role": "narration"},
                {"ref": "source_block:done", "role": "resolution"},
            ],
        }],
        "objectives": [{"id": "o1", "name": "接受委托", "node_ids": ["start_node"]}],
        "milestones": [],
        "start_node_ids": ["start_node"],
    })
    _write_json(package / "locales/zh-CN/adventure.json", {
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": "adventure", "id": "ctx_pkg"},
        "fields": {"name": "结构化测试"},
    })
    _write_json(package / "content/source_sections/notes.json", {
        "schema_version": 1,
        "kind": "source_section",
        "id": "notes",
        "source_ref": "test:ctx_pkg",
        "automation_level": "reference",
        "title": "附录",
        "order": 1,
    })
    block_texts = {
        "terms": "INLINE_SENTINEL 委托条款：预付十金币。",
        "done": "RESOLUTION_SENTINEL 完成条件：把委托信交给书记员。",
        "scene_terms": "SCENE_INLINE_SENTINEL 酒馆里弥漫着海雾。",
    }
    for index, (block_id, text) in enumerate(block_texts.items(), start=1):
        block: dict[str, object] = {
            "schema_version": 1,
            "kind": "source_block",
            "id": block_id,
            "source_ref": "test:ctx_pkg",
            "automation_level": "reference",
            "name": block_id,
            "section_ref": "source_section:notes",
            "order": index,
            "text": text,
            "provenance": {"kind": "authored", "revision": 1},
            "text_sha256": _sha(text),
        }
        if block_id == "terms":
            block["see_also_refs"] = ["source_section:notes"]
        _write_json(package / f"content/source_blocks/{block_id}.json", block)
    _write_json(package / "content/scenes/tavern.json", {
        "schema_version": 1,
        "kind": "scene",
        "id": "tavern",
        "source_ref": "test:ctx_pkg",
        "automation_level": "guided",
        "name": "港镇酒馆",
        "description": "潮气弥漫的酒馆。",
        "source_refs": [{"ref": "source_block:scene_terms", "role": "narration"}],
    })
    _write_json(package / "content/npcs/clerk.json", {
        "schema_version": 1,
        "kind": "npc",
        "id": "clerk",
        "source_ref": "test:ctx_pkg",
        "automation_level": "guided",
        "name": "书记员",
        "description": "发愁的港务书记员。",
    })
    return package


def test_manifest_context_recipe_defaults_legacy_accepts_structured_and_rejects_unknown(tmp_path) -> None:
    _write_bundle(tmp_path, recipe=None)
    loader = AdventureBundleLoader(tmp_path / "adventures")
    assert loader.load("ctx_pkg").manifest.context_recipe == "legacy"

    _write_bundle(tmp_path, recipe="structured")
    assert loader.load("ctx_pkg").manifest.context_recipe == "structured"

    _write_bundle(tmp_path, recipe="auto")
    with pytest.raises(AdventureBundleError, match="context_recipe"):
        loader.load("ctx_pkg")


def _bound_instance(package: Path, *, recipe: str | None = "structured") -> tuple[GameInstance, AdventureSceneContext]:
    _write_bundle(package.parent.parent, recipe=recipe)
    loader = AdventureBundleLoader(package.parent)
    bundle = loader.load("ctx_pkg")
    resolution = SimpleNamespace(bundle=bundle, binding=bundle.binding)
    context = AdventureSceneContext(lambda _inst: resolution)
    instance = GameInstance(
        game_key=("test", "ctx-pkg", "bot"),
        world_id="ctx_world",
        rule_id="test_rule",
        language="zh-CN",
    )
    assert instance.bind_adventure(bundle.binding("ctx_world")) is True
    progress = new_progress(validate_graph_v2(bundle.adventure))
    set_scene_anchor(progress, "scene:tavern")
    adventure_runtime_state.replace_progress(instance, progress)
    return instance, context


def test_adventure_scene_context_structured_projection_feeds_prompt_composer(tmp_path) -> None:
    package = tmp_path / "adventures" / "ctx_pkg"
    instance, context = _bound_instance(package)

    view = context.turn_context_view(instance)

    assert view["recipe"] == "structured"
    assert isinstance(view["source_reader"], AdventureSourceReader)
    projection = view["projection"]
    assert projection["current_scene"]["ref"] == "scene:tavern"
    assert projection["scene_status"] == "node_focused"
    inline_refs = {entry["ref"] for entry in projection["sources"]["inline"]}
    assert inline_refs == {"source_block:terms", "source_block:scene_terms"}
    resolution_refs = {entry["ref"] for entry in projection["sources"]["resolution"]}
    assert resolution_refs == {"source_block:done"}
    reference_refs = {entry["ref"] for entry in projection["sources"]["references"]}
    assert "source_section:notes" in reference_refs

    composer = PromptComposer(Path("prompts"), Path("templates/rules"))
    composer.set_turn_context_provider(context.turn_context_view)

    import asyncio

    text = asyncio.run(composer.build_user_context(
        instance, "SYS", [{"id": "legacy", "type": "location", "tier": "core",
                           "name": "旧设定", "content": "LEGACY_LOREBOOK_SENTINEL"}],
        "我推开酒馆的门。", provider_name="deepseek",
    ))
    assert "INLINE_SENTINEL" in text
    assert "SCENE_INLINE_SENTINEL" in text
    assert "RESOLUTION_SENTINEL" in text
    assert "LEGACY_LOREBOOK_SENTINEL" not in text
    assert "NODE_DESC_SENTINEL" not in text
    trace = table_chronicle.last_context_trace(instance)
    assert trace["turn_context"]["recipe"] == "structured"
    assert trace["execution"]["tier"] == "standard"
    assert trace["execution"]["provider_capabilities"]["limitation_codes"] == [
        "on_demand_source_reading_unavailable",
    ]


def test_legacy_declared_bundle_keeps_legacy_recipe_and_bad_binding_stays_legacy(tmp_path) -> None:
    package = tmp_path / "adventures" / "ctx_pkg"
    instance, context = _bound_instance(package, recipe=None)
    assert context.turn_context_view(instance) == {"recipe": "legacy"}

    other_root = tmp_path / "other"
    package2 = other_root / "adventures" / "ctx_pkg"
    instance2, context2 = _bound_instance(package2, recipe="structured")
    instance2.adventure_binding["content_digest"] = "changed"
    assert context2.turn_context_view(instance2) == {"recipe": "legacy"}

    # A broken structured projection must fail closed as structured, never
    # silently fall back to the legacy recipe.
    instance3, context3 = _bound_instance(tmp_path / "third" / "adventures" / "ctx_pkg", recipe="structured")
    progress = adventure_runtime_state.progress_snapshot(instance3)
    progress["scene_anchor_ref"] = "scene:missing"
    adventure_runtime_state.replace_progress(instance3, progress)
    broken = context3.turn_context_view(instance3)
    assert broken["recipe"] == "structured"
    assert broken["projection"] is None
    assert broken["error_code"] == "scene_projection_invalid"


def test_built_source_backed_plan_manifest_declares_structured_recipe(tmp_path) -> None:
    from df_import_lighthouse_fixture import lighthouse_plan, write_lighthouse_media, write_lighthouse_source
    from src.content_modules.import_workspace import build_workspace_index
    from tools.df_import.v2_build import build_v2

    run_dir = tmp_path / "run"
    write_lighthouse_source(run_dir)
    write_lighthouse_media(run_dir)
    assert build_workspace_index(run_dir)["ok"] is True
    build_dir = tmp_path / "build"
    built = build_v2(lighthouse_plan(), build_dir, source_root=run_dir)
    assert built["ok"] is True
    manifest = json.loads(
        (build_dir / "adventures" / "lost_lighthouse" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["context_recipe"] == "structured"
    bundle = AdventureBundleLoader(build_dir / "adventures").load("lost_lighthouse")
    assert bundle.manifest.context_recipe == "structured"
