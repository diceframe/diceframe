"""R2-3 integration: canonical samples through the real player/assembly path.

Covers both endpoints required by the plan: the pure-original ``tavern_short``
sample builds, installs and opens with no PDF/source/evidence, and the
``lost_lighthouse`` mixed-provenance sample passes build/doctor/install/create
game, then every deterministic turn-script scenario reaches its ending through
authenticated GM intents with zero lorebook hits.  The same script and fixture
are reused by R3/R4/R5.
"""

from __future__ import annotations

import asyncio
import hashlib
import shutil
from pathlib import Path
from typing import Any

import pytest
from scripts.package_plugin import make_zip
from scripts.validate_content_module import validate_package_archive

from df_import_lighthouse_fixture import (
    lighthouse_plan,
    lighthouse_turn_script,
    tavern_short_plan,
)
from df_import_lighthouse_runner import pending_reward_total, run_scenario
from src.adventures.bundle import AdventureBundleLoader
from src.content_modules.import_workspace import build_workspace_index
from src.engine.economy import pending_proposals
from src.engine.modules import adventure_runtime_state, tactical_scene
from src.engine.world.read import world_facts
from src.lorebook.resolver import resolve_active_books
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from tools.df_import.smoke import _build_party, _make_api
from tools.df_import.v2_build import build_v2
from tools.df_import.v2_doctor import doctor_v2

ROOT = Path(__file__).resolve().parents[1]
LIGHTHOUSE_SOURCE = ROOT / "tools" / "df_import" / "examples" / "lost_lighthouse" / "source"


def _codes(issues: list[dict[str, Any]]) -> set[str]:
    return {str(item["code"]) for item in issues}


def _assert_zero_lorebook_hits(instance: Any, store: Any, world_id: str) -> None:
    """No lorebook entries materialize for the sample and keyword hits are empty."""

    assert store.list_entries(world_id) == []
    assert store.search_entries(world_id, "lighthouse keeper") == []
    assert store.search_entries(world_id, "lamp oil") == []
    active = resolve_active_books(instance, "party", store=store)
    assert not [book for book in active if str(book.book_id).startswith("module_book_")]
    assert not [
        ref for ref in instance.modules["content_binding"].get("book_refs") or []
        if ref.get("kind") == "lorebook"
    ]


def _file_digests(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


async def _open_game(
    api: Any,
    plan: dict[str, Any],
    plugin_id: str,
    game_name: str,
) -> tuple[str, Any]:
    runtime = Dnd2024Runtime()
    players = _build_party(runtime, "en")
    created = await api.create_game(
        str(plan["world"]["world_id"]),
        game_name=game_name,
        rule_id="dnd2024_srd",
        players=players,
        language="en",
        adventure_id=plan["module"]["adventure_id"],
        adventure_source_kind="plugin",
        adventure_source_id=plugin_id,
    )
    assert created.get("ok") is True, created
    game_key = str(created["game_key"])
    instance = api.get_game_instance(game_key)
    assert instance is not None
    return game_key, instance


@pytest.mark.asyncio
@pytest.mark.integration
async def test_pure_authored_tavern_short_builds_installs_and_reaches_ending(
    tmp_path: Path,
) -> None:
    plan = tavern_short_plan()
    plugin_id = str(plan["module"]["plugin_id"])
    build_dir = tmp_path / "build" / plugin_id
    built = build_v2(plan, build_dir, source_root=tmp_path)
    assert built["ok"] is True
    assert built["source_report"]["provenance"] == {
        "authored": 3, "extracted": 0, "adapted": 0,
    }
    archive_path = make_zip(build_dir, tmp_path / "dist" / f"{plugin_id}.dfplugin", overwrite=True)
    archive = validate_package_archive(archive_path)
    assert archive["ok"] is True, archive.get("errors")

    report = await asyncio.to_thread(
        doctor_v2, plan, build_dir, work_root=tmp_path / "doctor_work",
        run_dir=None, run_smoke_checks=True,
    )
    assert report["ok"] is True, report["issues"]
    assert "combat_smoke_failed" not in _codes(report["issues"])
    for key in ("assembly", "combat", "v2_scenes", "story_combat"):
        assert report["checks"][key] is True, key

    api, _host, store = _make_api(tmp_path / "webdata")
    try:
        installed = await api.import_module(archive_path.read_bytes())
        assert installed.get("ok") is True, installed
        enabled = await api.update_plugin_config(plugin_id, {"enabled": True})
        assert enabled.get("ok") is True, enabled

        game_key, instance = await _open_game(api, plan, plugin_id, "Tavern Evening")
        # Pure original narrative sample binds no lorebook at all.
        _assert_zero_lorebook_hits(instance, store, str(plan["world"]["world_id"]))
        progress = adventure_runtime_state.progress(instance)
        assert progress["active_nodes"] == ["tavern_evening"]
        assert progress.get("ending_node_id") is None

        gm_uid = str(instance.gm_uid)
        non_gm_uid = next(uid for uid in sorted(instance.players) if uid != gm_uid)
        denied = await api.ruleset_submit_intent(
            game_key, non_gm_uid, False,
            {"type": "adventure.node.complete", "node_id": "tavern_evening"},
        )
        assert denied.get("ok") is False and denied.get("error_code")
        assert "tavern_evening" in adventure_runtime_state.progress(instance)["active_nodes"]

        opened = await api.ruleset_submit_intent(
            game_key, gm_uid, True,
            {"type": "adventure.node.complete", "node_id": "tavern_evening"},
        )
        assert opened.get("ok") is True, opened
        progress = adventure_runtime_state.progress(instance)
        assert progress["completed_nodes"] == ["tavern_evening"]
        assert progress["active_nodes"] == ["betting_table"]
        assert world_facts(instance.world_state)["bet.offered"]["value"] is True

        settled = await api.ruleset_submit_intent(
            game_key, gm_uid, True,
            {"type": "adventure.node.complete", "node_id": "betting_table", "choice_id": "take_bet"},
        )
        assert settled.get("ok") is True, settled
        progress = adventure_runtime_state.progress(instance)
        assert progress["active_nodes"] == ["ending_bell_rang"]
        assert progress.get("ending_node_id") is None

        finished = await api.ruleset_submit_intent(
            game_key, gm_uid, True,
            {"type": "adventure.node.complete", "node_id": "ending_bell_rang"},
        )
        assert finished.get("ok") is True, finished
        progress = adventure_runtime_state.progress(instance)
        assert progress["active_nodes"] == []
        assert progress["ending_node_id"] == "ending_bell_rang"
        assert progress["completed_objectives"] == ["o_settle_bet"]
        assert progress["completed_milestones"] == ["m_tavern_night"]
        facts = world_facts(instance.world_state)
        assert facts["bet.decided"]["value"] is True
        assert facts["bet.paid"]["value"] is True
        assert facts["bet.declined"]["value"] is False
        assert pending_proposals(instance) == []
    finally:
        store.close()


@pytest.mark.asyncio
@pytest.mark.integration
async def test_lost_lighthouse_end_to_end_and_deterministic_turn_script(
    tmp_path: Path,
) -> None:
    run_dir = tmp_path / "run"
    shutil.copytree(LIGHTHOUSE_SOURCE, run_dir)
    source_before = _file_digests(run_dir)
    index = build_workspace_index(run_dir)
    assert index["ok"] is True and index["rebuilt"] is True

    plan = lighthouse_plan()
    plugin_id = str(plan["module"]["plugin_id"])
    build_dir = tmp_path / "build" / plugin_id
    built = build_v2(plan, build_dir, source_root=run_dir)
    assert built["ok"] is True
    archive_path = make_zip(build_dir, tmp_path / "dist" / f"{plugin_id}.dfplugin", overwrite=True)
    archive = validate_package_archive(archive_path)
    assert archive["ok"] is True, archive.get("errors")

    report = await asyncio.to_thread(
        doctor_v2, plan, build_dir, work_root=tmp_path / "doctor_work",
        run_dir=run_dir, run_smoke_checks=True,
    )
    assert report["ok"] is True, [i for i in report["issues"] if i["severity"] == "blocker"]
    assert _codes(report["issues"]) <= {"provenance_missing"}
    for key in ("assembly", "combat", "v2_scenes", "story_combat", "source_library"):
        assert report["checks"][key] is True, key
    scene_details = report["smoke"]["v2"]["scene_details"]
    assert "tavern" in {row["entity_id"] for row in scene_details}
    assert all(row.get("background_served") for row in scene_details)

    bundle = AdventureBundleLoader(build_dir / "adventures").load("lost_lighthouse")
    graph = bundle.entities["adventure"]["lost_lighthouse"]
    entities = bundle.entities

    api, _host, store = _make_api(tmp_path / "webdata")
    try:
        installed = await api.import_module(archive_path.read_bytes())
        assert installed.get("ok") is True, installed
        enabled = await api.update_plugin_config(plugin_id, {"enabled": True})
        assert enabled.get("ok") is True, enabled

        script = lighthouse_turn_script()
        for scenario in script["scenarios"]:
            game_key, instance = await _open_game(
                api, plan, plugin_id, f"Lighthouse {scenario['id']}",
            )
            # Zero lorebook hits yet the source-backed projection is complete.
            _assert_zero_lorebook_hits(instance, store, str(plan["world"]["world_id"]))
            progress = adventure_runtime_state.progress(instance)
            assert progress["active_nodes"] == ["tavern_commission"]

            gm_uid = str(instance.gm_uid)

            async def complete(node_id: str, choice_id: str, *, key: str = game_key,
                               uid: str = gm_uid) -> dict[str, Any]:
                body: dict[str, Any] = {"type": "adventure.node.complete", "node_id": node_id}
                if choice_id:
                    body["choice_id"] = choice_id
                return await api.ruleset_submit_intent(key, uid, True, body)

            await run_scenario(instance, graph, entities, scenario, complete_node=complete)

            progress = adventure_runtime_state.progress(instance)
            if scenario["id"] == "free_scene_bypass":
                assert progress["active_nodes"] == ["tavern_commission"]
                assert "ending_node_id" not in progress
            else:
                assert progress["active_nodes"] == []
                assert progress.get("ending_node_id")
            if scenario["id"] == "restore_by_confession":
                # All three places materialize through the real activation path
                # and every background is served by the real asset route.
                materialized = tactical_scene.scenes(instance)
                assert len(materialized) == 3, list(materialized)
                for scene in materialized.values():
                    background = scene.get("background") or {}
                    served = api.map_background_asset(
                        game_key, str(background.get("asset_id") or ""),
                    )
                    assert served is not None and Path(served).is_file()

        # Prepayment/progress survives a saved-snapshot round-trip and revisiting
        # the commission node never pays again.
        game_key, instance = await _open_game(api, plan, plugin_id, "Lighthouse Snapshot")
        gm_uid = str(instance.gm_uid)
        first = await api.ruleset_submit_intent(
            game_key, gm_uid, True,
            {"type": "adventure.node.complete", "node_id": "tavern_commission"},
        )
        assert first.get("ok") is True, first
        assert pending_reward_total(instance) == 10
        saved = instance.to_dict()
        reloaded = type(instance).from_dict(saved)
        reloaded_progress = adventure_runtime_state.progress(reloaded)
        assert reloaded_progress["completed_nodes"] == ["tavern_commission"]
        assert reloaded_progress["active_nodes"] == ["dock_quay"]
        assert "handout:commission_note" in reloaded_progress["reveals"]
        assert pending_reward_total(reloaded) == 10
        again = await api.ruleset_submit_intent(
            game_key, gm_uid, True,
            {"type": "adventure.node.complete", "node_id": "tavern_commission"},
        )
        assert again.get("ok") is False
        assert pending_reward_total(instance) == 10
    finally:
        store.close()

    # Source materials remain byte-identical after workspace indexing, builds,
    # doctoring and the playthrough (only private/workspace.db may be added).
    source_after = _file_digests(run_dir)
    for relative, digest in source_before.items():
        assert source_after.get(relative) == digest, relative
