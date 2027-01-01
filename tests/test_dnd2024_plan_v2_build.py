"""T09 PR-2: Plan v2 tactical compiler, doctor, smoke, and scene background seam."""

from __future__ import annotations

import base64
import copy
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image
from scripts.package_plugin import make_zip
from scripts.validate_content_module import validate_package_archive

from src.adventures.bundle import AdventureBundleLoader
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state, tactical_scene
from src.engine.world.read import world_facts
from src.rulesets.dnd2024.content.catalog import (
    DndContentCatalog,
    core_catalog_sources,
    load_catalog_dir,
)
from src.rulesets.dnd2024.content.rewards import reward_intent_from_ref
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import adventure_runtime, map_backgrounds
from src.webui.services.adventure_materialization import materialize_world_seed
from test_dnd2024_plan_v2_contract import sample_plan_v2
from tools.df_import.plan_schema import ADVENTURE_COMPILE_ONLY_KEYS, PlanError
from tools.df_import.plan_v2 import normalize_plan_v2
from tools.df_import.v2_build import build_v2
from tools.df_import.v2_doctor import _check_graph_structure_v2, _simulate_v2, doctor_v2


def _png(color: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _write_source_media(root: Path) -> None:
    media = root / "media"
    media.mkdir(parents=True, exist_ok=True)
    (media / "harbor.png").write_bytes(_png((40, 100, 150), (400, 300)))
    (media / "note.png").write_bytes(_png((210, 190, 130), (200, 200)))


def _rich_plan() -> dict[str, Any]:
    plan = sample_plan_v2()
    plan["catalogs"]["items"][0]["source_pages"] = [7]
    return plan


def _build_sample(tmp_path: Path, plan: dict[str, Any] | None = None) -> tuple[Path, dict[str, Any]]:
    plan = copy.deepcopy(plan) if plan is not None else _rich_plan()
    _write_source_media(tmp_path)
    plugin_id = str(plan["module"]["plugin_id"])
    build_dir = tmp_path / "build" / plugin_id
    result = build_v2(plan, build_dir, source_root=tmp_path)
    assert result["ok"] is True
    return build_dir, result


def _load_bundle(build_dir: Path, chapter_dir: str = "demo_ch1", language: str = "en") -> Any:
    return AdventureBundleLoader(build_dir / "adventures").load(chapter_dir, language)


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _codes(report: dict[str, Any]) -> set[str]:
    return {item["code"] for item in report["issues"]}


# ---- build_v2 ---------------------------------------------------------------


def test_build_v2_compiles_all_bundle_entities_and_pure_graph(tmp_path: Path) -> None:
    build_dir, result = _build_sample(tmp_path)
    plugin_id = result["plugin_id"]
    bundle_rel = Path("adventures/demo_ch1")

    manifest = json.loads((build_dir / bundle_rel / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["reference_policy"] == "adventure-local"
    assert manifest["required_runtime"]["id"] == "core:dnd2024"
    assert manifest["default_locale"] == "en"

    graph = json.loads((build_dir / bundle_rel / "adventure.json").read_text(encoding="utf-8"))
    for key in ADVENTURE_COMPILE_ONLY_KEYS:
        assert key not in graph
    assert all("source_pages" not in node for node in graph["nodes"])
    node_map = {node["id"]: node for node in graph["nodes"]}
    assert node_map["quiet_shore"]["type"] == "ending"
    assert node_map["arrival"]["gm_notes"] == "Keep tension low."

    plugin_manifest = json.loads((build_dir / "plugin.json").read_text(encoding="utf-8"))
    assert plugin_manifest["contributes"]["scene_images"] == ["assets/scenes/*"]
    assert "handouts" not in plugin_manifest["contributes"]
    assert "content.scene-image" in plugin_manifest["capabilities"]
    assert plugin_manifest["ruleset_catalogs"] == ["packs/dnd2024"]

    bundle = _load_bundle(build_dir)
    assert bundle.manifest.reference_policy == "adventure-local"
    assert set(bundle.entities) >= {
        "adventure", "advancement_table", "scene", "npc", "handout", "encounter_catalog",
    }
    tables = bundle.list("advancement_table")
    assert len(tables) == 1
    assert tables[0]["milestones"] == [{"milestone_id": "m_clear_cellar", "target_level": 2}]

    scenes = bundle.list("scene")
    assert len(scenes) == 1 and scenes[0]["id"] == "harbor_map"
    assert scenes[0]["spec"] == "tactical-scene-v1"
    assert scenes[0]["background_asset"] == "assets/scenes/map_harbor.png"
    assert (bundle.root / scenes[0]["background_asset"]).is_file()
    assert (build_dir / "assets/scenes/map_harbor.png").is_file()
    placeables = scenes[0]["tactical_scene"]["placeables"]
    assert len(placeables["tokens"]) == 1 and len(placeables["walls"]) == 1
    token = next(iter(placeables["tokens"].values()))
    assert token["actor_ref"]["id"] == "harbor_master"

    npcs = bundle.list("npc")
    assert [row["id"] for row in npcs] == ["harbor_master"]

    handouts = {row["id"]: row for row in bundle.list("handout")}
    assert set(handouts) == {"note_1", "sketch_2"}
    assert "image" not in handouts["note_1"]
    assert handouts["sketch_2"]["image"] == "assets/handouts/note_img.png"
    assert (bundle.root / handouts["sketch_2"]["image"]).is_file()

    catalogs = bundle.list("encounter_catalog")
    assert len(catalogs) == 1
    presets = {p["id"]: p for p in catalogs[0]["presets"]}
    assert set(presets) == {"cellar_rats", "dock_crabs"}
    for preset in presets.values():
        assert preset["enemies"], "preset must carry expanded enemies"
        for enemy in preset["enemies"]:
            assert "ref" not in enemy
            assert enemy["hp"] > 0 and enemy["armor_class"] > 0 and enemy["attacks"]

    zip_path = make_zip(build_dir, tmp_path / "dist" / "sample.dfplugin", overwrite=True)
    archive = validate_package_archive(zip_path)
    assert archive["ok"] is True, archive.get("errors")


def test_build_v2_is_deterministic_for_raw_and_normalized_plan(tmp_path: Path) -> None:
    plan = _rich_plan()
    _write_source_media(tmp_path / "one")
    _write_source_media(tmp_path / "two")
    pid = str(plan["module"]["plugin_id"])
    out_a = tmp_path / "one" / "build" / pid
    out_b = tmp_path / "two" / "build" / pid
    build_v2(plan, out_a, source_root=tmp_path / "one")
    build_v2(normalize_plan_v2(plan), out_b, source_root=tmp_path / "two")

    from tools.df_import.doctor import package_digest

    assert package_digest(out_a) == package_digest(out_b)
    report = doctor_v2(
        normalize_plan_v2(plan), out_b, work_root=tmp_path / "two",
        run_dir=tmp_path / "two", run_smoke_checks=False,
    )
    assert report["ok"] is True, report["issues"]


def test_build_v2_rejects_invalid_plan_and_invalid_images_before_writing(tmp_path: Path) -> None:
    bad_plan = _rich_plan()
    for node in bad_plan["adventure"]["nodes"]:
        if node["id"] == "cellar_rats":
            node["transitions"] = []
            node["type"] = "scene"
    target = tmp_path / "build" / bad_plan["module"]["plugin_id"]
    with pytest.raises(PlanError):
        build_v2(bad_plan, target, source_root=tmp_path)
    assert not target.exists()

    _write_source_media(tmp_path)
    (tmp_path / "media" / "note.png").write_bytes(b"not a real png")
    handout_target = tmp_path / "build" / _rich_plan()["module"]["plugin_id"]
    with pytest.raises(PlanError):
        build_v2(_rich_plan(), handout_target, source_root=tmp_path)
    assert not handout_target.exists()


def test_build_v2_text_only_handouts_without_media(tmp_path: Path) -> None:
    plan = _rich_plan()
    plan["media"]["assets"] = []
    plan["adventure"]["scenes"] = []
    plan["adventure"]["handouts"] = [{"handout_id": "note_1", "name": "Note", "description": "Plain"}]
    for node in plan["adventure"]["nodes"]:
        node.pop("scene_ref", None)
        node["on_complete"] = [
            item for item in (node.get("on_complete") or [])
            if not (item.get("type") == "reveal" and item.get("ref") == "handout:sketch_2")
        ]
    build_dir, _result = _build_sample(tmp_path, plan)
    report = doctor_v2(plan, build_dir, work_root=tmp_path, run_dir=tmp_path, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["scene_entities"] is True
    assert report["checks"]["handout_entities"] is True


# ---- Generic background materialization seam (rule-neutral fakes) -----------


def _fake_scene_setup(tmp_path: Path, background_asset: str) -> tuple[GameInstance, Any, dict[str, Any], Path]:
    root = tmp_path / "bundle_root"
    (root / "assets").mkdir(parents=True)
    (root / "assets" / "map.png").write_bytes(_png((10, 20, 30), (320, 200)))
    scene_payload = {
        "schema_version": 1, "kind": "scene", "canonical_id": "s1",
        "display_name": "Harbor",
        "placeables": {"tokens": {}, "walls": {}},
    }
    entity = {
        "id": "s1", "name": "Harbor", "spec": "tactical-scene-v1",
        "tactical_scene": scene_payload,
    }
    if background_asset:
        entity["background_asset"] = background_asset
    bundle = SimpleNamespace(
        root=root,
        manifest=SimpleNamespace(adventure_id="adv_test"),
        entities={"scene": {"s1": entity}},
    )
    resolution = SimpleNamespace(bundle=bundle, source_kind="plugin", source_id="plug")
    graph = {
        "id": "adv_test",
        "nodes": [{"id": "n1", "type": "scene", "scene_ref": "scene:s1", "transitions": []}],
        "start_node_ids": ["n1"],
    }
    instance = GameInstance(game_key=("test", "bg-seam", "bot"), world_id="w", rule_id="r", gm_uid="gm")
    return instance, resolution, graph, root


def test_generic_background_hook_is_optional_and_confined(tmp_path: Path) -> None:
    instance, resolution, graph, _root = _fake_scene_setup(tmp_path, "assets/map.png")
    adventure_runtime._materialize_node_scenes(instance, resolution, graph, ["n1"])
    scenes = list(tactical_scene.scenes(instance).values())
    assert len(scenes) == 1 and scenes[0].get("background") is None

    instance2, resolution2, graph2, _ = _fake_scene_setup(tmp_path / "second", "assets/map.png")
    seen: list[Path] = []
    asset_ref = {
        "asset_id": "a" * 64, "digest": "a" * 64,
        "source_path": f"map-backgrounds/{'a' * 64}.webp", "mime": "image/webp",
    }

    def hook(source: Path) -> dict[str, str]:
        seen.append(source)
        return dict(asset_ref)

    deps = adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda _i: resolution2,
        materialize_world_seed=lambda _i, _b: {},
        materialize_scene_background=hook,
    )
    created = adventure_runtime._materialize_node_scenes(
        instance2, resolution2, graph2, ["n1"], dependencies=deps,
    )
    assert len(created) == 1 and len(seen) == 1
    scene = tactical_scene.scenes(instance2)[created[0]]
    assert scene["background"] == asset_ref

    # Traversal outside the bundle root never reaches the hook.
    instance3, resolution3, graph3, _ = _fake_scene_setup(tmp_path / "third", "../escape.png")
    outside = tmp_path / "third" / "escape.png"
    outside.parent.mkdir(parents=True, exist_ok=True)
    outside.write_bytes(_png((1, 2, 3), (320, 200)))
    called: list[Path] = []
    deps3 = adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda _i: resolution3,
        materialize_world_seed=lambda _i, _b: {},
        materialize_scene_background=lambda p: called.append(p) or dict(asset_ref),
    )
    created3 = adventure_runtime._materialize_node_scenes(
        instance3, resolution3, graph3, ["n1"], dependencies=deps3,
    )
    assert len(created3) == 1 and called == []
    assert tactical_scene.scenes(instance3)[created3[0]].get("background") is None


# ---- Real node completion + milestone/reward/reveal transaction -------------


def test_compiled_bundle_node_completion_executes_outcomes_and_scene_background(tmp_path: Path) -> None:
    plan = _rich_plan()
    plan["adventure"]["nodes"][0]["on_complete"].extend([
        {"type": "item_reward", "ref": "item:healing_salve"},
        {"type": "currency_reward", "amount": 15},
    ])
    build_dir, _ = _build_sample(tmp_path, plan)
    bundle = _load_bundle(build_dir)
    language = "en"
    world_id = str(plan["world"]["world_id"])
    plugin_id = str(plan["module"]["plugin_id"])

    catalog_dir = build_dir / "packs" / "dnd2024"
    source = load_catalog_dir(catalog_dir, source_label=f"module:{plugin_id}")
    content_catalog = DndContentCatalog([source, *core_catalog_sources()])
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "v2-runtime", "bot"), world_id=world_id,
        rule_id="dnd2024_srd", language=language, gm_uid="gm",
    )
    assert instance.bind_adventure(bundle.binding(world_id))
    choices = runtime.builder_choices(None, {"locale": language})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    sheet = runtime.finalize_character(None, {**preset["draft"], "locale": language, "name": "Hero"})
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    instance.players["p1"] = {"character_name": "Hero", "character_sheet": sheet}

    resolution = SimpleNamespace(bundle=bundle, source_kind="plugin", source_id=plugin_id)
    backgrounds_dir = tmp_path / "map-backgrounds"

    def materialize_background(source_path: Path) -> dict[str, str] | None:
        saved = map_backgrounds.save_map_background_upload(
            backgrounds_dir,
            base64.b64encode(source_path.read_bytes()).decode("ascii"),
            source_path.name,
        )
        asset_id = str(saved["map_background"]["asset_id"])
        return {
            "asset_id": asset_id, "digest": asset_id,
            "source_path": f"map-backgrounds/{asset_id}.webp", "mime": "image/webp",
        }

    queued: list[dict[str, Any]] = []

    def queue_rewards(_inst: Any, intents: list[dict[str, Any]]) -> list[dict[str, Any]]:
        queued.extend(copy.deepcopy(intents))
        return copy.deepcopy(intents)

    deps = adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda _inst: resolution,
        materialize_world_seed=materialize_world_seed,
        reward_converter=lambda _inst: (
            lambda ref, source, recipient: reward_intent_from_ref(
                content_catalog, ref,
                default_source=str(source or f"module:{plugin_id}"), recipient_uid=recipient,
            )
        ),
        queue_reward_intents=queue_rewards,
        materialize_scene_background=materialize_background,
    )
    init = adventure_runtime.initialize_adventure_run(deps, instance)
    assert init["ok"] is True and init["initialized"] is True
    scenes = list(tactical_scene.scenes(instance).values())
    assert len(scenes) == 1
    bg = scenes[0].get("background")
    assert isinstance(bg, dict) and bg["source_path"].startswith("map-backgrounds/")

    done = adventure_runtime.complete_adventure_node(
        deps, instance, "arrival", recipient_uid="p1", actor_uid="p1",
    )
    assert done["ok"] is True
    kinds = sorted(intent["kind"] for intent in done["reward_intents"])
    assert kinds == ["currency_grant", "item_grant"]
    assert len(queued) == 2
    progress = adventure_runtime_state.progress(instance)
    assert "handout:note_1" in progress["reveals"]
    assert "handout:sketch_2" in progress["reveals"]
    assert "o_clear_cellar" in progress["completed_objectives"]
    facts = world_facts(instance.world_state)
    assert facts["demo.courtesy_done"]["value"] is True
    assert facts["demo.rats_defeated"]["visibility"] == "public"


# ---- doctor_v2 static checks and failure detection --------------------------


def test_doctor_v2_static_clean_report_and_detects_tampering(tmp_path: Path) -> None:
    plan = _rich_plan()
    build_dir, _ = _build_sample(tmp_path, plan)
    clean = doctor_v2(plan, build_dir, work_root=tmp_path, run_dir=tmp_path, run_smoke_checks=False)
    assert clean["ok"] is True, clean["issues"]
    assert clean["issues"] == []
    assert clean["checks"]["advancement_table"] is True
    assert clean["checks"]["scene_entities"] is True
    assert clean["checks"]["handout_entities"] is True
    assert clean["checks"]["encounter_catalog"] is True

    chapter = build_dir / "adventures" / "demo_ch1"

    # 1. Compile-only key leaked into adventure.json
    doc_path = chapter / "adventure.json"
    doc = json.loads(doc_path.read_text(encoding="utf-8"))
    doc["scenes"] = []
    _write_json(doc_path, doc)
    leaked = doctor_v2(plan, build_dir, work_root=tmp_path, run_dir=tmp_path, run_smoke_checks=False)
    assert leaked["ok"] is False and leaked["checks"]["graph_clean"] is False
    assert "plan_keys_leaked" in _codes(leaked)

    # 2. reference_policy in another JSON
    build_dir, _ = _build_sample(tmp_path / "case2", plan)
    npc_file = build_dir / "adventures/demo_ch1/content/npcs/harbor_master.json"
    npc_doc = json.loads(npc_file.read_text(encoding="utf-8"))
    npc_doc["reference_policy"] = "adventure-local"
    _write_json(npc_file, npc_doc)
    ref_rep = doctor_v2(plan, build_dir, work_root=tmp_path / "case2", run_dir=tmp_path / "case2", run_smoke_checks=False)
    assert ref_rep["ok"] is False and ref_rep["checks"]["reference_policy"] is False
    assert "reference_policy_present" in _codes(ref_rep)

    # 3. Missing bundle scene background image
    build_dir, _ = _build_sample(tmp_path / "case3", plan)
    (build_dir / "adventures/demo_ch1/assets/scenes/map_harbor.png").unlink()
    bg_rep = doctor_v2(plan, build_dir, work_root=tmp_path / "case3", run_dir=tmp_path / "case3", run_smoke_checks=False)
    assert bg_rep["ok"] is False
    assert bg_rep["checks"]["scene_entities"] is False and bg_rep["checks"]["packaged_assets"] is False
    assert "scene_background_missing" in _codes(bg_rep)

    # 4. Undeclared non-JSON file inside package
    build_dir, _ = _build_sample(tmp_path / "case4", plan)
    (build_dir / "stray.txt").write_text("nope", encoding="utf-8")
    stray_rep = doctor_v2(plan, build_dir, work_root=tmp_path / "case4", run_dir=tmp_path / "case4", run_smoke_checks=False)
    assert stray_rep["ok"] is False and stray_rep["checks"]["packaged_assets"] is False

    # 5. Broken plan input never raises, returns blockers
    broken = doctor_v2({"plan_version": 1}, build_dir, run_smoke_checks=False)
    assert broken["ok"] is False and broken["checks"]["plan"] is False


def test_doctor_v2_graph_rules_and_simulation_catch_missing_reveal(tmp_path: Path) -> None:
    graph = {
        "nodes": [
            {"id": "start", "type": "scene", "transitions": [{"to": "ending"}], "on_complete": []},
            {"id": "ending", "type": "ending", "transitions": [], "on_complete": []},
        ],
        "start_node_ids": ["start"],
        "milestones": [], "objectives": [],
    }
    plan = {
        "adventure": graph,
        "verification": {"expected_terminal_nodes": ["ending"]},
    }
    sim = _simulate_v2(graph, {}, entities={}, catalog=None, plugin_id="p")
    issues: list[dict[str, str]] = []
    checks = _check_graph_structure_v2(graph, plan, sim, issues)
    assert checks["graph_dead_end"] is True and checks["ending"] is True and checks["chapter_progress"] is True

    # Non-ending leaf with optional=True is still a v2 blocker
    graph_leaf = copy.deepcopy(graph)
    graph_leaf["nodes"][0]["transitions"] = []
    graph_leaf["nodes"][0]["optional"] = True
    sim_leaf = _simulate_v2(graph_leaf, {}, entities={}, catalog=None, plugin_id="p")
    leaf_issues: list[dict[str, str]] = []
    leaf_checks = _check_graph_structure_v2(graph_leaf, plan, sim_leaf, leaf_issues)
    assert leaf_checks["graph_dead_end"] is False
    assert any(i["code"] == "dead_end" and i["severity"] == "blocker" for i in leaf_issues)

    # Reveal of undeclared handout fails in _simulate_v2 like runtime precheck
    graph_reveal = copy.deepcopy(graph)
    graph_reveal["nodes"][0]["on_complete"] = [
        {"type": "reveal", "kind": "handout", "ref": "handout:missing"},
    ]
    sim_missing = _simulate_v2(graph_reveal, {}, entities={}, catalog=None, plugin_id="p")
    assert sim_missing["failures"], "missing handout reveal must fail the simulation"


# ---- Real product smoke (sandbox + story + scene background serving) --------


@pytest.mark.integration
def test_doctor_v2_full_smoke(tmp_path: Path) -> None:

    plan = _rich_plan()
    build_dir, _ = _build_sample(tmp_path)
    report = doctor_v2(
        plan, build_dir, work_root=tmp_path / "doctor_work", run_dir=tmp_path, run_smoke_checks=True,
    )
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["assembly"] is True
    assert report["checks"]["combat"] is True
    assert report["checks"]["v2_scenes"] is True
    assert report["checks"]["story_combat"] is True
    details = report["smoke"]["v2"]["scene_details"]
    assert details and all(item.get("background_served") for item in details)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_web_importer_v2_job(tmp_path: Path) -> None:
    from aiohttp import FormData
    from aiohttp.test_utils import TestClient, TestServer
    from test_adventure_importer import _app, _wait_job

    _write_source_media(tmp_path)
    data_dir = tmp_path / "webdata"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("plan.json", json.dumps(_rich_plan()))
        for image in (tmp_path / "media").iterdir():
            archive.write(image, f"media/{image.name}")
    form = FormData()
    form.add_field("plan", buf.getvalue(), filename="tactical.zip", content_type="application/zip")
    async with TestClient(TestServer(_app(SimpleNamespace(data_dir=data_dir)))) as client:
        response = await client.post("/api/importer/jobs", data=form, headers={"X-TRPG-Confirm": "true"})
        assert response.status == 202, await response.text()
        job_id = (await response.json())["job"]["job_id"]
        current = await _wait_job(client, job_id, timeout=180)
        assert current["status"] == "succeeded", current
        assert current["issues"] == []
        package = await client.get(f"/api/importer/jobs/{job_id}/package")
        assert package.status == 200
        with zipfile.ZipFile(io.BytesIO(await package.read())) as built:
            assert any(name.endswith("/note_img.png") for name in built.namelist())
    job_dir = data_dir / "adventure_imports" / job_id
    doctor_json = json.loads((job_dir / "doctor_report.json").read_text(encoding="utf-8"))
    assert doctor_json["ok"] is True
    assert (job_dir / "report.json").is_file()
    assert (job_dir / "private" / "import_record.json").is_file()
