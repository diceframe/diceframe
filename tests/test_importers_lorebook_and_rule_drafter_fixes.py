"""Regression tests for PR 4: lorebook import format detection, rule drafter
localization refresh, one-click rule validation, creator draft preview gate
alignment, and content-pack export / manuscript namespacing.
"""

from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.adventures.bundle import AdventureBundleLoader
from src.creator.manuscript import compile_project
from src.creator.projects import CreatorProjectStore
from src.engine.language import localized_field
from src.generation.creator import _materialize_generated_fields
from src.generation.rule_drafter import iterate_rule_draft
from src.knowledge.visibility import classify_audience, entry_visible_to_viewer
from src.lorebook.importer import (
    commit_lorebook_import,
    detect_lorebook_format,
    draft_lorebook_import,
    preview_lorebook_import,
)
from src.lorebook.store import LorebookStore
from src.plugin_host.host import PluginHost
from src.webui.services.content_pack_export import (
    PluginExportDependencies,
    PluginExportMediaDependencies,
    build_content_pack_manifest,
    export_content_pack,
)
from src.webui.services.creator_draft_preview import preview_creator_draft_views
from src.webui.services.generation import GenerationDependencies, generate_rule
from src.webui.services.view_projection import project_module_views
from tools.df_import.smoke import check_materialized_book_entries

ROOT = Path(__file__).resolve().parents[1]
HARBOR_NOTES_PATH = (
    ROOT / "plugins" / "examples" / "starter-adventure" / "content" / "lorebooks" / "harbor-notes.json"
)


class _QueuedLLM:
    def __init__(self, responses: list[str]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def call(self, **kwargs: Any) -> SimpleNamespace:
        self.calls.append(kwargs)
        text = self._responses.pop(0) if self._responses else "{}"
        return SimpleNamespace(content=text, total_tokens=0)


# ---------------------------------------------------------------------------
# N-A19: Lorebook format detection, DiceFrame field preservation, smoke check
# ---------------------------------------------------------------------------


def test_harbor_notes_not_misdetected_as_sillytavern_and_preserves_fields(tmp_path: Path) -> None:
    payload = json.loads(HARBOR_NOTES_PATH.read_text(encoding="utf-8"))

    assert detect_lorebook_format(payload) == "diceframe_legacy"
    draft = draft_lorebook_import(payload)
    assert len(draft.entries) == 2

    by_id = {entry.external_id: entry for entry in draft.entries}
    assert set(by_id) == {"keeper", "sealed-order"}

    keeper = by_id["keeper"]
    assert keeper.name == "The keeper"
    assert keeper.keys == ["keeper"]
    assert keeper.type == "npc"
    assert keeper.visible_to == ["*"]
    assert classify_audience({"visible_to": keeper.visible_to}) == "public"
    assert entry_visible_to_viewer({"visible_to": keeper.visible_to}, "party") is True

    sealed = by_id["sealed-order"]
    assert sealed.name == "Sealed order"
    assert sealed.keys == ["beacon"]
    assert sealed.type == "fact"
    assert sealed.visible_to == []
    assert classify_audience({"visible_to": sealed.visible_to}) == "gm"
    assert entry_visible_to_viewer({"visible_to": sealed.visible_to}, "party") is False
    assert entry_visible_to_viewer({"visible_to": sealed.visible_to}, "gm") is True

    # End-to-end store round-trip + smoke check helper.
    store = LorebookStore(tmp_path / "lore.db")
    store.open()
    try:
        book_id = commit_lorebook_import(store, draft, book_id="book:harbor")
        rows = store.list_book_entries(book_id)
        ok, mismatches = check_materialized_book_entries(payload["entries"], rows)
        assert ok is True, mismatches

        # Tampering keywords or visibility is caught by smoke check.
        bad_rows = [dict(r) for r in rows]
        for row in bad_rows:
            if row["name"] == "The keeper":
                row["keywords"] = []
                row["visible_to"] = []
        ok_bad, mismatches_bad = check_materialized_book_entries(payload["entries"], bad_rows)
        assert ok_bad is False
        assert "keywords_mismatch:keeper" in mismatches_bad
        assert "visibility_mismatch:keeper" in mismatches_bad
    finally:
        store.close()


def test_real_sillytavern_payload_remains_detected_as_sillytavern() -> None:
    for st_payload in (
        {"name": "ST", "entries": [{"uid": 1, "key": ["dragon"], "content": "fire"}]},
        {"name": "ST", "entries": [{"uid": 1, "keysecondary": ["ice"], "content": "cold"}]},
        {"name": "ST", "entries": [{"uid": 1, "selectiveLogic": 3, "content": "logic"}]},
        {"name": "ST minimal", "entries": [{"uid": 1, "content": "legacy st"}]},
    ):
        assert detect_lorebook_format(st_payload) == "sillytavern"
        preview = preview_lorebook_import(st_payload)
        assert preview["format"] == "sillytavern"


def test_legacy_explicit_visible_to_wins_and_unknown_visibility_fails_closed() -> None:
    payload = {
        "name": "Mixed",
        "entries": [
            {
                "id": "explicit",
                "uid": 1,
                "keywords": ["alpha"],
                "content": "a",
                "visibility": "gm",
                "visible_to": ["player-1"],
            },
            {
                "id": "unknown-vis",
                "uid": 2,
                "keywords": ["beta"],
                "content": "b",
                "visibility": "everyone-maybe",
            },
        ],
    }
    assert detect_lorebook_format(payload) == "diceframe_legacy"
    draft = draft_lorebook_import(payload)
    by_id = {entry.external_id: entry for entry in draft.entries}
    assert by_id["explicit"].visible_to == ["player-1"]
    assert by_id["unknown-vis"].visible_to == []


# ---------------------------------------------------------------------------
# N-A20: Multi-turn rule_drafter shadow fields in ja/de/ru
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("locale", ["ja", "de", "ru"])
async def test_rule_drafter_refinement_updates_localized_shadow_fields(locale: str) -> None:
    master = {
        "rule_id": "freeform_fantasy",
        "rule_name": "Base",
        "dice_system": "d20",
        "max_check_dc": 20,
        "hp_formula": "10 + con * 2",
        "attributes": [{"key": "con", "name": "Con", "min": 1, "max": 20}],
    }
    turn1_rule = {
        "rule_name": f"Title V1 {locale}",
        "description": f"Desc V1 {locale}",
        "gm_prompt_appendix": f"Appendix V1 {locale}",
        "dice_system": "d20",
        "max_check_dc": 20,
        "hp_formula": "10 + con * 2",
        "attributes": [{"key": "con", "name": f"Body V1 {locale}", "min": 1, "max": 20}],
        "special_stats": [{"key": "mp", "name": f"Mana V1 {locale}", "description": f"MP V1 {locale}", "max": 10}],
        "classes": [{"id": "mage", "name": f"Mage V1 {locale}", "description": f"Mage Desc V1 {locale}"}],
        "skills": [{"key": "arcana", "name": f"Arcana V1 {locale}", "description": f"Skill V1 {locale}"}],
    }
    turn2_rule = {
        **turn1_rule,
        "rule_name": f"Title V2 {locale}",
        "description": f"Desc V2 {locale}",
        "gm_prompt_appendix": f"Appendix V2 {locale}",
        "attributes": [{"key": "con", "name": f"Body V2 {locale}", "min": 1, "max": 20}],
        "special_stats": [{"key": "mp", "name": f"Mana V2 {locale}", "description": f"MP V2 {locale}", "max": 20}],
        "classes": [{"id": "mage", "name": f"Mage V2 {locale}", "description": f"Mage Desc V2 {locale}"}],
        "skills": [{"key": "arcana", "name": f"Arcana V2 {locale}", "description": f"Skill V2 {locale}"}],
        # Simulate LLM echoing stale shadow fields from turn 1.
        f"rule_name_{locale}": f"Title V1 {locale}",
        f"description_{locale}": f"Desc V1 {locale}",
        f"gm_prompt_appendix_{locale}": f"Appendix V1 {locale}",
    }
    llm = _QueuedLLM([
        json.dumps({"reply": "v1", "rule": turn1_rule}),
        json.dumps({"reply": "v2", "rule": turn2_rule}),
    ])
    r1 = await iterate_rule_draft(
        llm,
        prompt="draft v1",
        source_rule=master,
        source_rule_id="freeform_fantasy",
        language=locale,
    )
    assert r1["ok"] is True
    assert localized_field(r1["draft_rule"], "rule_name", locale) == f"Title V1 {locale}"

    r2 = await iterate_rule_draft(
        llm,
        prompt="refine to v2",
        source_rule=master,
        source_rule_id="freeform_fantasy",
        current_draft=r1["draft_rule"],
        language=locale,
    )
    assert r2["ok"] is True
    draft2 = r2["draft_rule"]
    assert localized_field(draft2, "rule_name", locale) == f"Title V2 {locale}"
    assert localized_field(draft2, "description", locale) == f"Desc V2 {locale}"
    assert localized_field(draft2, "gm_prompt_appendix", locale) == f"Appendix V2 {locale}"
    assert localized_field(draft2["attributes"][0], "name", locale) == f"Body V2 {locale}"
    assert localized_field(draft2["special_stats"][0], "name", locale) == f"Mana V2 {locale}"
    assert localized_field(draft2["special_stats"][0], "description", locale) == f"MP V2 {locale}"
    assert localized_field(draft2["classes"][0], "name", locale) == f"Mage V2 {locale}"
    assert localized_field(draft2["classes"][0], "description", locale) == f"Mage Desc V2 {locale}"
    assert localized_field(draft2["skills"][0], "name", locale) == f"Arcana V2 {locale}"
    assert localized_field(draft2["skills"][0], "description", locale) == f"Skill V2 {locale}"


def test_materialize_generated_fields_default_preserves_and_overwrite_updates() -> None:
    data = {"rule_name": "New", "rule_name_ja": "Old"}
    _materialize_generated_fields(data, "ja")
    assert data["rule_name_ja"] == "Old"
    _materialize_generated_fields(data, "ja", overwrite=True)
    assert data["rule_name_ja"] == "New"


# ---------------------------------------------------------------------------
# N-A21: One-click generate_rule enforces validate_rule_draft before saving
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_patch",
    [
        {"hp_formula": "__import__('os').system('echo bad')"},
        {"attributes": [{"key": "str", "name": "STR", "min": 20, "max": 5}]},
        {"dice_system": "d20", "max_check_dc": 99},
    ],
)
async def test_one_click_generate_rule_rejects_invalid_draft_without_writing(
    tmp_path: Path,
    bad_patch: dict[str, Any],
) -> None:
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir()
    master = {
        "rule_id": "freeform_fantasy",
        "rule_name": "Freeform Fantasy",
        "dice_system": "d20",
        "max_check_dc": 20,
        "hp_formula": "10 + con * 2",
        "attributes": [{"key": "con", "name": "CON", "min": 1, "max": 20}],
    }
    (rules_dir / "freeform_fantasy.json").write_text(json.dumps(master), encoding="utf-8")

    generated = {
        "rule_name": "Broken Generated Rule",
        "dice_system": "d20",
        "max_check_dc": 20,
        "hp_formula": "10 + con * 2",
        "attributes": [{"key": "con", "name": "CON", "min": 1, "max": 20}],
        **bad_patch,
    }
    deps = GenerationDependencies(
        llm_client=_QueuedLLM([json.dumps(generated)]),
        llm_configuration_error=lambda _lang: None,
        worlds_dir=tmp_path / "worlds",
        lorebook_store=None,
        rules_dir=rules_dir,
        registry=None,
        parse_game_key=lambda key: (key,),
        get_instance=lambda _key: None,
        load_rule_by_id=lambda _rid, _lang="": None,
        load_rule_for_game=lambda _inst: None,
        character_gen_max_tokens=4096,
        text_gen_max_tokens=2048,
    )
    result = await generate_rule(deps, "bad rule test", source_rule_id="freeform_fantasy", language="en")
    assert result["ok"] is False
    assert result["error_code"] == "rule_draft_validation_failed"
    assert result["validation_errors"]
    assert list(rules_dir.glob("ai_rule_*.json")) == []


# ---------------------------------------------------------------------------
# N-A22: Creator draft preview respects package_check & permission blockers
#        and authorizes valid actions for gm/player preview roles
# ---------------------------------------------------------------------------


def _button_draft_files() -> dict[str, str]:
    manifest = {
        "schema_version": 1,
        "id": "btn-pack",
        "name": "Button Pack",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "config_schema": "config.schema.json",
        "default_locale": "en",
        "contributes": {},
        "declared_contributions": [
            {
                "kind": "content",
                "contribution_id": "relics",
                "content_kind": "relic",
                "schema_version": 1,
                "record_id_field": "id",
                "keys": ["id", "name"],
                "required_keys": ["id", "name"],
                "directory": "content/relics",
            },
            {
                "kind": "views",
                "contribution_id": "ui",
                "templates": {
                    "relic_card": {
                        "component": "card",
                        "title": {"$ref": "record.name"},
                        "children": [
                            {
                                "component": "button",
                                "label": "Player Action",
                                "visibility": "player",
                                "action": {"type": "intent", "name": "combat.attack"},
                            },
                            {
                                "component": "button",
                                "label": "GM Action",
                                "visibility": "gm",
                                "action": {"type": "intent", "name": "gm.reveal"},
                            },
                        ],
                    },
                },
                "views": [
                    {
                        "view_id": "btn.relic",
                        "surface": "compendium_entry",
                        "target": {"kind": "pack:btn-pack:relic"},
                        "template": "relic_card",
                        "visibility": "player",
                    },
                ],
            },
        ],
    }
    return {
        "plugin.json": json.dumps(manifest, indent=2),
        "config.schema.json": json.dumps({"type": "object", "properties": {}}),
        "content/relics/orb.json": json.dumps({"id": "orb", "name": "Glass Orb"}),
    }


def _collect_buttons(node: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if node.get("component") == "button":
        found.append(node)
    for child in node.get("children") or []:
        if isinstance(child, dict):
            found.extend(_collect_buttons(child))
    return found


def test_draft_preview_keeps_valid_buttons_for_gm_and_player_roles(tmp_path: Path) -> None:
    store = CreatorProjectStore(tmp_path / "projects.json", package_checker=None)
    proj = store.create("alice", "Btn Pack")["project"]
    proj = store.update("alice", proj["id"], expected_revision=0, files=_button_draft_files())["project"]

    player = preview_creator_draft_views(
        store, "alice", proj["id"], project_views=project_module_views, viewer_role="player", language="en",
    )
    assert player["ok"] is True
    player_buttons = _collect_buttons(player["surfaces"][0]["root"])
    assert [btn["label"] for btn in player_buttons] == ["Player Action"]
    assert not any(d.get("code") == "view_action_unauthorized" for d in player["surfaces"][0]["diagnostics"])

    gm = preview_creator_draft_views(
        store, "alice", proj["id"], project_views=project_module_views, viewer_role="gm", language="en",
    )
    assert gm["ok"] is True
    gm_buttons = _collect_buttons(gm["surfaces"][0]["root"])
    assert [btn["label"] for btn in gm_buttons] == ["Player Action", "GM Action"]
    assert not any(d.get("code") == "view_action_unauthorized" for d in gm["surfaces"][0]["diagnostics"])


def test_draft_preview_fails_closed_on_package_check_and_permission_blockers(tmp_path: Path) -> None:
    # 1. Failing package_checker must not return ok=True.
    store = CreatorProjectStore(
        tmp_path / "pkg_fail.json",
        package_checker=lambda _payload: ["missing config.schema.json"],
    )
    proj = store.create("alice", "Bad Package")["project"]
    proj = store.update("alice", proj["id"], expected_revision=0, files=_button_draft_files())["project"]
    res = preview_creator_draft_views(
        store, "alice", proj["id"], project_views=project_module_views, viewer_role="owner", language="en",
    )
    assert res["ok"] is False
    assert res["package_check_status"] == "failed"
    assert res["surfaces"] == []
    assert any("missing config.schema.json" in err for err in res["errors"])

    # 2. Missing mechanics.execute permission blocks preview even without package_checker.
    import hashlib

    perm_files = _button_draft_files()
    wasm_stub = "wasm-placeholder"
    wasm_sha = hashlib.sha256(wasm_stub.encode("utf-8")).hexdigest()
    perm_manifest = json.loads(perm_files["plugin.json"])
    perm_manifest["permissions"] = ["content.read"]
    perm_manifest["declared_contributions"].append({
        "kind": "mechanics",
        "contribution_id": "rules",
        "entry": "mechanics/rules.wasm",
        "sha256": f"sha256:{wasm_sha}",
        "api_version": 1,
        "hooks": ["derive"],
        "capabilities": ["state"],
        "state_schema_version": 1,
    })
    perm_files["plugin.json"] = json.dumps(perm_manifest, indent=2)
    perm_files["mechanics/rules.wasm"] = wasm_stub
    unchecked_store = CreatorProjectStore(tmp_path / "perm_fail.json", package_checker=None)
    p2 = unchecked_store.create("alice", "Missing Perm")["project"]
    p2 = unchecked_store.update("alice", p2["id"], expected_revision=0, files=perm_files)["project"]
    perm_res = preview_creator_draft_views(
        unchecked_store, "alice", p2["id"], project_views=project_module_views, viewer_role="owner", language="en",
    )
    assert perm_res["ok"] is False
    assert perm_res["surfaces"] == []
    assert any(d.get("code") == "permission_blocked" for d in perm_res["diagnostics"])


# ---------------------------------------------------------------------------
# N-A23: content_pack_export & manuscript namespacing
# ---------------------------------------------------------------------------


def test_build_content_pack_manifest_adventure_resources_excludes_manifest() -> None:
    manifest = build_content_pack_manifest(
        "adv-pack",
        "Adventure Pack",
        "1.0.0",
        "desc",
        has_world=False,
        has_rule=False,
        has_cards=False,
        has_adventures=True,
        adventure_directories=["ch1"],
    )
    assert manifest["contributes"]["adventure_resources"] == ["adventures/*/adventure.json"]


def test_export_content_pack_rewrites_user_adventure_id_and_required_rule_id(tmp_path: Path) -> None:
    rules_dir = tmp_path / "rules"
    rules_dir.mkdir()
    orig_rule_id = "My Custom Rule"
    (rules_dir / f"{orig_rule_id}.json").write_text(
        json.dumps({
            "rule_id": orig_rule_id,
            "rule_name": "My Custom Rule",
            "dice_system": "d20",
            "max_check_dc": 20,
            "hp_formula": "10 + con * 2",
            "attributes": [{"key": "con", "name": "CON", "min": 1, "max": 20}],
        }),
        encoding="utf-8",
    )

    adv_root = tmp_path / "adventures" / "chapter_one"
    (adv_root / "locales" / "en").mkdir(parents=True)
    (adv_root / "manifest.json").write_text(
        json.dumps({
            "schema_version": 1,
            "adventure_id": "user:chapter-one",
            "version": "1.0.0",
            "format": "diceframe:adventure-graph-v2",
            "world_policy": "agnostic",
            "recommended_world_id": "",
            "required_runtime": {"id": "core:adventure", "minimum_version": 1},
            "required_rule_id": orig_rule_id,
            "default_locale": "en",
            "supported_locales": ["en"],
        }),
        encoding="utf-8",
    )
    (adv_root / "adventure.json").write_text(
        json.dumps({
            "schema_version": 2,
            "kind": "adventure",
            "id": "chapter_one",
            "source_ref": "user:chapter-one",
            "automation_level": "guided",
            "format": "diceframe:adventure-graph-v2",
            "name": "Chapter One",
            "summary": "Intro",
            "chapters": [{"id": "c1", "name": "C1"}],
            "nodes": [{"id": "n1", "type": "scene", "chapter_id": "c1", "name": "Start", "description": "Begin"}],
            "objectives": [],
            "milestones": [],
            "start_node_ids": ["n1"],
            "world_seed": {"entities": [], "relations": [], "facts": [], "processes": []},
        }),
        encoding="utf-8",
    )
    (adv_root / "locales" / "en" / "adventure.json").write_text(
        json.dumps({
            "locale_schema_version": 1,
            "locale": "en",
            "target": {"kind": "adventure", "id": "chapter_one"},
            "fields": {"name": "Chapter One", "summary": "Intro"},
        }),
        encoding="utf-8",
    )

    class _Resolver:
        def list_resolutions(self, _locale: str) -> list[Any]:
            return [
                SimpleNamespace(
                    source_kind="user",
                    source_id="",
                    bundle=SimpleNamespace(
                        root=adv_root,
                        manifest=SimpleNamespace(adventure_id="user:chapter-one"),
                    ),
                ),
            ]

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    media = PluginExportMediaDependencies(
        package_scene_image=lambda *_a, **_kw: None,
        package_content_map=lambda *_a, **_kw: None,
        avatar_file=lambda _id: None,
        generated_image_file=lambda _id: None,
        plugin_asset_path=lambda _pid, _p: tmp_path / "missing",
    )
    deps = PluginExportDependencies(
        plugin_host=host,
        lorebook=None,
        rules_dir=rules_dir,
        list_character_cards=lambda: {"cards": []},
        media=media,
        adventure_resolver=_Resolver(),
    )
    exported = export_content_pack(
        deps,
        plugin_id="exported-pack",
        name="Exported Pack",
        version="1.0.0",
        description="desc",
        rule_id=orig_rule_id,
        language="en",
        adventure_refs=[{"source_kind": "user", "source_id": "", "adventure_id": "user:chapter-one"}],
    )
    assert exported["ok"] is True, exported

    with zipfile.ZipFile(BytesIO(exported["payload"])) as zf:
        plugin_manifest = json.loads(zf.read("exported-pack/plugin.json").decode("utf-8"))
        adv_manifest = json.loads(zf.read("exported-pack/adventures/chapter_one/manifest.json").decode("utf-8"))

    assert plugin_manifest["contributes"]["adventure_resources"] == ["adventures/*/adventure.json"]
    assert adv_manifest["adventure_id"] == "plugin:exported-pack:chapter-one"
    assert adv_manifest["required_rule_id"] == "my_custom_rule"


def test_manuscript_compile_namespaces_adventure_id_with_plugin_id(tmp_path: Path) -> None:
    story = "# Story\n\n## Ch 1\n\n### Scene 1\n\nHello.\n"
    res_a = compile_project({
        "plugin.json": json.dumps({
            "schema_version": 1, "id": "pack-alpha", "name": "Alpha", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "adventure",
        }),
        "manuscript/story.md": story,
    }, locale="en")
    res_b = compile_project({
        "plugin.json": json.dumps({
            "schema_version": 1, "id": "pack-beta", "name": "Beta", "version": "1.0.0",
            "plugin_type": "content-pack", "content_profile": "adventure",
        }),
        "manuscript/story.md": story,
    }, locale="en")
    assert res_a.ok and res_b.ok
    man_a = json.loads(res_a.compiled["adventures/story/manifest.json"])
    man_b = json.loads(res_b.compiled["adventures/story/manifest.json"])
    assert man_a["adventure_id"] == "plugin:pack-alpha:story"
    assert man_b["adventure_id"] == "plugin:pack-beta:story"
    assert man_a["adventure_id"] != man_b["adventure_id"]

    # Confirm the namespaced manifest loads cleanly through AdventureBundleLoader.
    for path, content in res_a.compiled.items():
        if path == "plugin.json":
            continue
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    loaded = AdventureBundleLoader(tmp_path / "adventures").load("story")
    assert loaded.manifest.adventure_id == "plugin:pack-alpha:story"
