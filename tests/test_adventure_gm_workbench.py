"""R5a-1: GM current scene and source reading share the AI SceneProjection."""

from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.adventures import AdventureResolver
from src.adventures.scene_context import AdventureSceneContext
from src.adventures.source_reading import SourceReadingError
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state, table_chronicle
from src.webui.routes._common import _get_api
from src.webui.routes.adventure_gm_workbench import register as register_gm_workbench
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.games import register_games
from src.webui.services import adventures
from src.webui.services._common import is_game_gm
from src.webui.services.adventure_gm_workbench import (
    AdventureGmWorkbenchService,
    GmSceneWorkbenchError,
    ai_audit_payload,
    build_gm_scene_service,
    map_gm_error,
)

PACKAGE_ID = "gm_scene_pkg"
ADVENTURE_ID = "user:gm_scene_pkg"
WORLD_ID = "gm_scene_world"
GAME_KEY = "web|gm-scene|bot"
GM_UID = "gm"
P1_UID = "p1"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _install(tmp_path: Path) -> AdventureResolver:
    package = tmp_path / "adventures" / PACKAGE_ID
    _write_json(package / "manifest.json", {
        "schema_version": 1, "adventure_id": ADVENTURE_ID, "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
        "recommended_world_id": WORLD_ID,
        "required_runtime": {"id": "test:gm-scene", "minimum_version": 1},
        "default_locale": "en", "supported_locales": ["en"],
        "reference_policy": "adventure-local", "context_recipe": "structured",
    })
    _write_json(package / "adventure.json", {
        "schema_version": 2, "kind": "adventure", "id": PACKAGE_ID,
        "source_ref": "test:gm_scene_pkg", "automation_level": "guided",
        "format": "diceframe:adventure-graph-v2", "name": "GM Scene Probe",
        "chapters": [{"id": "ch1", "name": "Chapter One"}],
        "nodes": [
            {
                "id": "opening", "type": "scene", "chapter_id": "ch1",
                "name": "Harbor Tavern", "description": "The commission begins.",
                "scene_ref": "scene:tavern", "npc_refs": ["npc:keeper"],
                "transitions": [{"to": "ending"}],
                "source_refs": [
                    {"ref": "source_block:opening_text", "role": "narration"},
                    {"ref": "source_block:keeper_truth", "role": "gm_guidance"},
                ],
            },
            {"id": "ending", "type": "ending", "chapter_id": "ch1", "name": "End", "description": "Done.", "transitions": []},
        ],
        "objectives": [{"id": "o1", "name": "Restore light", "node_ids": ["opening"]}],
        "milestones": [], "start_node_ids": ["opening"],
    })
    _write_json(package / "locales/en/adventure.json", {
        "locale_schema_version": 1, "locale": "en",
        "target": {"kind": "adventure", "id": PACKAGE_ID},
        "fields": {"name": "GM Scene Probe"},
    })
    _write_json(package / "content/source_sections/ch1.json", {
        "schema_version": 1, "kind": "source_section", "id": "ch1",
        "source_ref": "test:gm_scene_pkg", "automation_level": "reference",
        "title": "Chapter One Records", "order": 1,
    })
    long_text = "FULL_LONG_SENTINEL " + "L" * 1500 + " TAIL_SENTINEL"
    for block_id, name, order, text, refs in (
        ("opening_text", "Opening Text", 1, "OPENING_SENTINEL The harbor awaits.", []),
        ("keeper_truth", "Keeper Truth", 2, "SECRET_SENTINEL The keeper sold the oil.", []),
        ("page_a", "Page A", 3, long_text, ["source_block:page_b"]),
        ("page_b", "Page B", 4, "PAGE_B_SENTINEL Full second page.", []),
        ("page_c", "Page C", 5, "PAGE_C_SENTINEL Full third page.", []),
    ):
        payload: dict[str, Any] = {
            "schema_version": 1, "kind": "source_block", "id": block_id,
            "source_ref": "test:gm_scene_pkg", "automation_level": "reference",
            "name": name, "section_ref": "source_section:ch1", "order": order, "text": text,
            "provenance": {"kind": "authored", "revision": 1},
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
        if refs:
            payload["see_also_refs"] = refs
        _write_json(package / f"content/source_blocks/{block_id}.json", payload)
    _write_json(package / "content/scenes/tavern.json", {
        "schema_version": 1, "kind": "scene", "id": "tavern",
        "source_ref": "test:gm_scene_pkg", "automation_level": "reference",
        "name": "Harbor Tavern", "description": "Rain on the windows.",
    })
    _write_json(package / "content/npcs/keeper.json", {
        "schema_version": 1, "kind": "npc", "id": "keeper",
        "source_ref": "test:gm_scene_pkg", "automation_level": "reference",
        "name": "Keeper Marrow", "description": "The lighthouse keeper.",
        "source_refs": [
            {"ref": "source_block:keeper_truth", "role": "gm_guidance"},
            {"ref": "source_block:opening_text", "role": "narration"},
        ],
        "actor_view": {
            "knowledge_refs": ["source_block:keeper_truth"],
            "dialogue_refs": ["source_block:opening_text"],
        },
    })
    return AdventureResolver.single_directory(tmp_path / "adventures", source_kind="user")


def _service(tmp_path: Path) -> tuple[AdventureGmWorkbenchService, GameInstance, dict[str, Any]]:
    resolver = _install(tmp_path)
    deps = adventures.AdventureDependencies(
        adventure_loader=None, list_instances=lambda: [], load_rule_by_id=lambda r, v: None,
        ruleset_registry=SimpleNamespace(), default_runtime_requirement=lambda: {},
        adventure_resolver=resolver,
    )
    resolve_bound = lambda inst: resolver.resolve_binding(inst.adventure_binding, "en")
    scene_context = AdventureSceneContext(resolve_bound)
    instance = GameInstance(
        game_key=("web", "gm-scene", "bot"), world_id=WORLD_ID,
        rule_id="test:gm-scene", language="en", gm_uid=GM_UID,
        players={P1_UID: {}},
    )
    binding = resolver.resolve_with_source(ADVENTURE_ID, "en").binding(WORLD_ID)
    assert instance.bind_adventure(binding) is True
    adventure_runtime_state.replace_progress(instance, {"active_nodes": ["opening"], "focused_node_id": "opening"})
    progress = adventure_runtime_state.progress_snapshot(instance)
    service = build_gm_scene_service(
        get_game=lambda key: instance if key == GAME_KEY else None,
        is_gm=lambda game, owner: is_game_gm(game, str(owner or ""), owner_authenticated=False),
        resolve_adventure=resolve_bound,
        turn_context_view=scene_context.turn_context_view,
        game_adventure_projection=lambda key, is_gm, uid: adventures.game_adventure_projection(
            deps, instance, viewer_is_gm=is_gm, viewer_uid=uid, game_key=key,
        ),
        progress_snapshot=adventure_runtime_state.progress_snapshot,
        last_context_trace=table_chronicle.last_context_trace,
    )
    return service, instance, progress


def test_gm_current_scene_matches_ai_projection_and_keeps_progress(tmp_path: Path) -> None:
    service, instance, _progress = _service(tmp_path)
    ai_view = service._deps.turn_context_view(instance)
    assert ai_view.get("recipe") == "structured"
    result = service.current_scene(GAME_KEY, str(instance.run_id), GM_UID)
    assert result["ok"] and result["available"] is True
    assert result["scene_view"] == ai_view["scene_view"]
    assert result["projection"] == ai_view["projection"]
    assert result["dialogue_projection"] == ai_view["dialogue_projection"]
    assert result["permissions"] == {"gm_only": True, "run_id": str(instance.run_id), "owner": GM_UID}
    assert result["shared_sources"] == {"status": "pending-r1-6", "resolution": "adventure-local-only"}
    assert "active_nodes" in result["progress"]
    assert "focused_node_id" in result["progress"] or result["progress"].get("focused_node_id", "") == ""
    catalog = result["source_catalog"]
    assert any(section["title"] == "Chapter One Records" for section in catalog["sections"])
    assert all("text" not in block and "evidence" not in block for block in catalog["blocks"])
    assert result["ai_audit"] is None

    table_chronicle.record_context_trace(instance, {
        "recipe": "structured", "prompt_tokens": 700, "limit_tokens": 1200,
        "turn_context": {"recipe": "structured", "consumer": "main_narrative"},
        "execution": {"tier": "economy", "work_type": "narration", "api_key": "SECRET_DO_NOT_LEAK"},
        "recorded_at": "2027-01-02T00:00:00Z",
    })
    audited = service.current_scene(GAME_KEY, str(instance.run_id), GM_UID)
    assert audited["ai_audit"]["consumer"] == "main_narrative"
    assert audited["ai_audit"]["execution"]["tier"] == "economy"
    assert "SECRET_DO_NOT_LEAK" not in json.dumps(audited, ensure_ascii=False)


def test_player_is_denied_and_stale_run_or_foreign_ref_fail_closed(tmp_path: Path) -> None:
    service, instance, _progress = _service(tmp_path)
    with pytest.raises(PermissionError):
        service.current_scene(GAME_KEY, str(instance.run_id), P1_UID)
    assert map_gm_error(PermissionError()) == (403, "gm_only")
    with pytest.raises(GmSceneWorkbenchError) as exc:
        service.current_scene(GAME_KEY, "stale-run", GM_UID)
    assert exc.value.code == "run_mismatch"
    with pytest.raises(GmSceneWorkbenchError) as unknown:
        service.current_scene(GAME_KEY, str(instance.run_id), GM_UID, ref="source_block:other_adventure_secret")
    assert unknown.value.code == "source_ref_unknown"
    with pytest.raises(GmSceneWorkbenchError) as bad_prefix:
        service.read_source(GAME_KEY, str(instance.run_id), GM_UID, "world_state:secret")
    assert bad_prefix.value.code == "source_ref_invalid"
    assert ai_audit_payload(None) is None


def test_source_pagination_never_truncates_a_block_and_relations_are_scoped(tmp_path: Path) -> None:
    service, instance, _progress = _service(tmp_path)
    block = service.read_source(GAME_KEY, str(instance.run_id), GM_UID, "source_block:page_a")
    assert "FULL_LONG_SENTINEL" in block["block"]["text"]
    assert "TAIL_SENTINEL" in block["block"]["text"]
    assert len(block["block"]["text"]) > 1200
    assert block["deep_link"]["ref"] == "source_block:page_a"

    page1 = service.read_source(GAME_KEY, str(instance.run_id), GM_UID, "source_section:ch1", limit=2)
    assert [b["id"] for b in page1["blocks"]] == ["opening_text", "keeper_truth"]
    assert page1["next_cursor"] == "source_block:keeper_truth"
    page2 = service.read_source(
        GAME_KEY, str(instance.run_id), GM_UID, "source_section:ch1",
        cursor=page1["next_cursor"], limit=2,
    )
    assert [b["id"] for b in page2["blocks"]] == ["page_a", "page_b"]
    assert page2["blocks"][0]["text"].endswith("TAIL_SENTINEL")
    with pytest.raises(SourceReadingError) as bad_cursor:
        service.read_source(GAME_KEY, str(instance.run_id), GM_UID, "source_section:ch1", cursor="source_block:not_in_section")
    assert bad_cursor.value.code == "invalid_cursor"

    related = service.relations(GAME_KEY, str(instance.run_id), GM_UID, "source_block:page_a")
    assert any(item["ref"] == "source_block:page_b" for item in related["see_also"])
    npc = service.relations(GAME_KEY, str(instance.run_id), GM_UID, "npc:keeper")
    assert npc["actor_view"]["dialogue_refs"] == ["source_block:opening_text"]
    hits = service.search(GAME_KEY, str(instance.run_id), GM_UID, "SENTINEL", section_ref="source_section:ch1")
    assert hits["ok"] and hits["candidates"] and all("text" not in item for item in hits["candidates"])


def test_free_scene_and_node_focus_share_one_projection(tmp_path: Path) -> None:
    service, instance, _progress = _service(tmp_path)
    focused = service.current_scene(GAME_KEY, str(instance.run_id), GM_UID)
    assert focused["progress"].get("focused_node_id") == "opening"
    assert focused["scene_view"] == service._deps.turn_context_view(instance)["scene_view"]

    adventure_runtime_state.replace_progress(instance, {"active_nodes": ["opening"], "focused_node_id": ""})
    free = service.current_scene(GAME_KEY, str(instance.run_id), GM_UID)
    assert free["progress"].get("focused_node_id", "") == ""
    assert free["scene_view"] == service._deps.turn_context_view(instance)["scene_view"]
    assert free["projection"] is not None


def test_actor_dossier_four_views_keep_truth_and_speakable_separate(tmp_path: Path) -> None:
    service, instance, _progress = _service(tmp_path)
    dossier = service.actor_dossier(GAME_KEY, str(instance.run_id), GM_UID, "npc:keeper")
    assert dossier["ok"] and dossier["ref"] == "npc:keeper"
    assert dossier["roleplay"]["actor_view_declared"] is True
    truth_text = " ".join(str(item.get("text") or "") for item in dossier["roleplay"]["truth"])
    dialogue_text = " ".join(str(item.get("text") or "") for item in dossier["roleplay"]["dialogue"])
    assert "SECRET_SENTINEL" in truth_text
    assert "SECRET_SENTINEL" not in dialogue_text
    assert "OPENING_SENTINEL" in dialogue_text
    assert dossier["roleplay"]["exposure"]
    assert dossier["mechanics"]["available"] is False
    assert dossier["mechanics"]["statblock"] is None
    assert dossier["run"]["active_nodes"] == ["opening"]
    assert dossier["source"]["actor_view"]["knowledge_refs"] == ["source_block:keeper_truth"]
    assert dossier["source"]["source_refs"]

    with pytest.raises(PermissionError):
        service.actor_dossier(GAME_KEY, str(instance.run_id), P1_UID, "npc:keeper")
    with pytest.raises(GmSceneWorkbenchError) as foreign:
        service.actor_dossier(GAME_KEY, str(instance.run_id), GM_UID, "npc:ghost")
    assert foreign.value.code == "source_ref_unknown"
    # Template entity remains immutable after dossier reads.
    entity = service._deps.resolve_adventure(instance).bundle.entities["npc"]["keeper"]
    assert "actor_view" in entity and "statblock" not in entity


def test_missing_or_changed_dependency_reports_reason_without_mixing_packages(tmp_path: Path) -> None:
    service, instance, _progress = _service(tmp_path)
    broken = build_gm_scene_service(
        get_game=service._deps.get_game,
        is_gm=service._deps.is_gm,
        resolve_adventure=service._deps.resolve_adventure,
        turn_context_view=service._deps.turn_context_view,
        game_adventure_projection=lambda key, is_gm, uid: {
            "ok": True, "adventure": {"available": False, "reason": "source_changed", "binding": {"adventure_id": ADVENTURE_ID}},
        },
        progress_snapshot=service._deps.progress_snapshot,
        last_context_trace=service._deps.last_context_trace,
    )
    result = broken.current_scene(GAME_KEY, str(instance.run_id), GM_UID)
    assert result["available"] is False
    assert result["reason"] == "source_changed"
    assert result["projection"] is None
    assert result["shared_sources"]["status"] == "pending-r1-6"


class _FakeApi:
    def __init__(self, service: AdventureGmWorkbenchService, instance: GameInstance) -> None:
        self.data_dir = ""
        self.service = service
        self.instance = instance

    def get_game_instance(self, game_key: str):
        return self.instance if game_key == GAME_KEY else None

    def gm_scene_workbench(self):
        return self.service

    def game_adventure_projection(self, game_key, *, viewer_is_gm, viewer_uid=""):
        return self.service._deps.game_adventure_projection(game_key, viewer_is_gm, viewer_uid)


@pytest.mark.asyncio
async def test_read_only_gm_routes_enforce_player_boundary_and_keep_legacy_api(tmp_path: Path) -> None:
    service, instance, _progress = _service(tmp_path)
    api = _FakeApi(service, instance)

    def make_app(uid: str) -> web.Application:
        @web.middleware
        async def auth(request, handler):
            request[ACCESS_PASSWORD_CONFIGURED_KEY] = True
            request["user_id"] = uid
            request["owner_authenticated"] = False
            return await handler(request)

        app = web.Application(middlewares=[auth])
        app["api"] = api
        register_games(app)
        register_gm_workbench(app)
        return app

    gm_client = TestClient(TestServer(make_app(GM_UID)))
    await gm_client.start_server()
    try:
        resp = await gm_client.get(
            f"/api/games/{GAME_KEY}/gm/scene",
            params={"run_id": str(instance.run_id), "ref": "source_block:opening_text"},
        )
        assert resp.status == 200, await resp.text()
        body = await resp.json()
        assert body["available"] is True
        assert body["deep_link"]["ref"] == "source_block:opening_text"
        assert "Chapter One Records" in json.dumps(body, ensure_ascii=False)

        src = await gm_client.get(
            f"/api/games/{GAME_KEY}/gm/source",
            params={"run_id": str(instance.run_id), "ref": "source_block:page_a"},
        )
        assert src.status == 200 and "TAIL_SENTINEL" in (await src.json())["block"]["text"]
        stale = await gm_client.get(f"/api/games/{GAME_KEY}/gm/scene", params={"run_id": "old"})
        assert stale.status == 409 and (await stale.json())["error_code"] == "run_mismatch"
        actor = await gm_client.get(
            f"/api/games/{GAME_KEY}/gm/actor",
            params={"run_id": str(instance.run_id), "ref": "npc:keeper"},
        )
        assert actor.status == 200 and "SECRET_SENTINEL" in await actor.text()
        # Legacy read-only projection route remains registered.
        legacy = await gm_client.get(f"/api/games/{GAME_KEY}/adventure")
        assert legacy.status == 200
        assert (await legacy.json())["adventure"]["available"] is True
    finally:
        await gm_client.close()

    player_client = TestClient(TestServer(make_app(P1_UID)))
    await player_client.start_server()
    try:
        for path in ("scene", "source", "relations", "search", "actor"):
            denied = await player_client.get(
                f"/api/games/{GAME_KEY}/gm/{path}",
                params={"run_id": str(instance.run_id), "ref": "source_block:keeper_truth", "q": "SECRET"},
            )
            assert denied.status == 403, (path, await denied.text())
            text = await denied.text()
            assert "SECRET_SENTINEL" not in text and "Chapter One Records" not in text
    finally:
        await player_client.close()

    assert asyncio.iscoroutinefunction(api.get_game_instance) is False


def test_gm_scene_workbench_api_accessor_wires_reveals_snapshot() -> None:
    from src.webui.assembly.gm_scene_workbench import cached_gm_scene_service

    fake_api = SimpleNamespace(
        get_game_instance=lambda _key: None,
        game_adventure_projection=lambda *_args: None,
    )
    service = cached_gm_scene_service(fake_api, deps=SimpleNamespace())
    assert service._deps.reveals_snapshot is adventures.stored_reveals
