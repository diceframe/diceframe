"""T03: normal game creation derives the module default Book from a v3 World.

A module's World template is world schema v3 and names its primary Book
(``module:<plugin_id>:lorebook:<book_id>``).  Creating a game on that World
without any private ``book_bindings`` must materialize and bind that Book in
the creation transaction: a game-scoped binding for the run, a disabled
world-scoped binding so the Book stays discoverable, and only public entries
visible to players.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.lorebook.matcher import KeywordMatcher
from src.lorebook.module_books import module_book_id, primary_module_book_ref
from src.lorebook.resolver import resolve_active_books
from src.lorebook.retrieval import LoreRetriever
from src.plugin_host import PluginHost
from src.webui.services import plugins as plugin_service

from plugin_host_common import write_plugin
from webapi_harness import web_api  # noqa: F401

PLUGIN_ID = "derived-pack"
BOOK_KEY = "gm-notes"
WORLD_ID = "derived_world"
BOOK_ID = module_book_id(PLUGIN_ID, BOOK_KEY)
PRIMARY_REF = f"module:{PLUGIN_ID}:lorebook:{BOOK_KEY}"
PLAYERS = [{"character_name": "Tester", "attributes": {"str": 10}}]


# ---- pure resolver ---------------------------------------------------------


def test_primary_module_book_ref_resolves_module_and_plugin_ownership() -> None:
    for prefix in ("module", "plugin"):
        template = {
            "world_schema_version": 3,
            "primary_lorebook_ref": f"{prefix}:{PLUGIN_ID}:lorebook:{BOOK_KEY}",
        }
        assert primary_module_book_ref(template) == {
            "source_kind": "module",
            "source_id": PLUGIN_ID,
            "kind": "lorebook",
            "id": BOOK_ID,
            "digest": "",
        }


@pytest.mark.parametrize(
    "template",
    [
        None,
        {},
        {"starter_lorebook": []},
        {
            "world_schema_version": 2,
            "primary_lorebook_ref": PRIMARY_REF,
        },
        {
            "world_schema_version": 3,
            "primary_lorebook_ref": "",
        },
        {
            "world_schema_version": 3,
            "primary_lorebook_ref": "lorebook:gm-notes",
        },
    ],
)
def test_primary_module_book_ref_ignores_legacy_or_non_module_templates(template) -> None:
    assert primary_module_book_ref(template) is None


@pytest.mark.parametrize(
    "ref",
    [
        f"module:{PLUGIN_ID}",
        f"module:{PLUGIN_ID}:item:{BOOK_KEY}",
        f"module::{BOOK_KEY}",
        f"module:{PLUGIN_ID}:lorebook:",
        f"plugin: :lorebook:{BOOK_KEY}",
    ],
)
def test_primary_module_book_ref_fails_closed_on_malformed_module_refs(ref: str) -> None:
    with pytest.raises(ValueError):
        primary_module_book_ref({
            "world_schema_version": 3,
            "primary_lorebook_ref": ref,
        })


# ---- lifecycle fixture -----------------------------------------------------


def _book_entries() -> list[dict]:
    return [
        {
            "id": "harbor",
            "name": "Harbor Notice",
            "type": "location",
            "tier": "background",
            "keywords": ["harbor"],
            "content": "The harbor notice is pinned by the gate.",
            "visibility": "public",
        },
        {
            "id": "secret",
            "name": "Cellar Secret",
            "type": "location",
            "tier": "background",
            "keywords": ["secret"],
            "content": "A hidden iron hatch sits behind the crates.",
            "visibility": "gm",
        },
    ]


def _write_world_pack(plugins_dir: Path, *, primary_ref: str = PRIMARY_REF) -> PluginHost:
    write_plugin(
        plugins_dir, PLUGIN_ID, plugin_type="content-pack", entrypoint=False,
        manifest_extra={
            "content_delivery_mode": "catalog",
            "contributes": {
                "world_templates": ["content/worlds/*.json"],
                "lorebooks": ["content/lorebooks/*.json"],
            },
        },
    )
    root = plugins_dir / PLUGIN_ID
    worlds_dir = root / "content" / "worlds"
    worlds_dir.mkdir(parents=True)
    (worlds_dir / f"{WORLD_ID}.json").write_text(json.dumps({
        "world_schema_version": 3,
        "id": WORLD_ID,
        "world_id": WORLD_ID,
        "world_name": "Derived World",
        "language": "en",
        "description": "Derived binding world.",
        "world_setting": "A quiet harbor.",
        "starter_scene": "You reach the dock.",
        "default_rule": "freeform_fantasy",
        "primary_lorebook_ref": primary_ref,
    }, ensure_ascii=False), encoding="utf-8")
    books_dir = root / "content" / "lorebooks"
    books_dir.mkdir(parents=True)
    (books_dir / f"{BOOK_KEY}.json").write_text(json.dumps({
        "id": BOOK_KEY,
        "name": "Derived Notes",
        "language": "en",
        "entries": _book_entries(),
    }, ensure_ascii=False), encoding="utf-8")
    data_dir = plugins_dir.parent / "data"
    (data_dir / PLUGIN_ID).mkdir(parents=True, exist_ok=True)
    (data_dir / PLUGIN_ID / "config.json").write_text(
        json.dumps({"enabled": True}), encoding="utf-8",
    )
    host = PluginHost(plugins_dir, data_dir)
    host.discover()
    return host


def _content_dependencies(host: PluginHost, lorebook) -> plugin_service.PluginContentDependencies:
    return plugin_service.PluginContentDependencies(
        plugin_host=host,
        store=plugin_service.PluginContentStoreDependencies(
            lorebook=lorebook,
            list_games=lambda: [],
            list_character_cards=lambda: {"cards": []},
            save_character_card=lambda card: {"ok": True},
            delete_character_card=lambda card_id: {"ok": True},
            save_entry=lambda entry: {"ok": True},
        ),
        portraits=plugin_service.PluginPortraitDependencies(
            plugin_asset_path=lambda plugin_id, relative_path: host.public_asset_path(
                plugin_id, relative_path,
            ),
            avatar_file=lambda asset_id: None,
            generated_image_file=lambda asset_id: None,
            save_avatar_upload=lambda data, name: {"ok": False},
        ),
    )


@pytest.fixture()
def derived_env(web_api, tmp_path):  # noqa: F811 - pytest fixture injection
    api, lorebook, _registry, _llm, _worlds_dir = web_api
    host = _write_world_pack(tmp_path / "plugins")
    content_deps = _content_dependencies(host, lorebook)
    deps = api._game_lifecycle._dependencies
    calls: list[tuple[str, str, str]] = []

    def materialize(source_kind: str, source_id: str, book_id: str) -> bool:
        calls.append((source_kind, source_id, book_id))
        return plugin_service.materialize_module_book_binding(
            content_deps, source_kind, source_id, book_id,
        )

    object.__setattr__(
        deps, "load_world_template",
        lambda world_id, language="": host.load_world_template(world_id, language),
    )
    object.__setattr__(deps, "materialize_module_book", materialize)
    return api, lorebook, host, calls


# ---- normal creation -------------------------------------------------------


@pytest.mark.asyncio
async def test_normal_creation_materializes_and_binds_declared_module_book(derived_env) -> None:
    api, lorebook, _host, calls = derived_env

    created = await api.create_game(
        WORLD_ID, "Derived A", rule_id="freeform_fantasy", players=PLAYERS, language="en",
    )

    assert created["ok"] is True, created
    assert calls == [("module", PLUGIN_ID, BOOK_ID)]
    book = lorebook.get_lorebook(BOOK_ID)
    assert book is not None
    assert book["source_kind"] == "module"
    assert book["source_id"] == PLUGIN_ID
    rows = lorebook.list_book_entries(BOOK_ID)
    assert {row["name"] for row in rows} == {"Harbor Notice", "Cellar Secret"}

    world_bindings = [
        item for item in lorebook.list_bindings(scope_kind="world", scope_id=WORLD_ID)
        if item["book_id"] == BOOK_ID
    ]
    assert len(world_bindings) == 1
    assert world_bindings[0]["enabled"] is False, (
        "world binding must stay disabled so the Book is discoverable but not "
        "inherited by other games on the same world"
    )
    game_bindings = [
        item for item in lorebook.list_bindings(scope_kind="game")
        if item["book_id"] == BOOK_ID
    ]
    assert [str(item["scope_id"]) for item in game_bindings] == [created["game_key"]]
    assert game_bindings[0]["role"] == "runtime"
    assert game_bindings[0]["order"] == 110

    instance = api.get_game_instance(created["game_key"])
    content = instance.modules["content_binding"]
    assert content["book_selection"] == "explicit"
    assert any(
        ref["source_kind"] == "module"
        and ref["source_id"] == PLUGIN_ID
        and ref["kind"] == "lorebook"
        and ref["id"] == BOOK_ID
        for ref in content["book_refs"]
    )
    assert {ref.book_id for ref in resolve_active_books(instance, "party", store=lorebook)} == {
        BOOK_ID,
    }


@pytest.mark.asyncio
async def test_repeated_creation_is_idempotent_and_preserves_user_edits(derived_env) -> None:
    api, lorebook, _host, _calls = derived_env

    first = await api.create_game(
        WORLD_ID, "Derived A", rule_id="freeform_fantasy", players=PLAYERS, language="en",
    )
    assert first["ok"] is True, first
    original = lorebook.list_book_entries(BOOK_ID)
    assert len(original) == 2
    secret = next(row for row in original if row["name"] == "Cellar Secret")
    assert lorebook.update_book_entry(
        BOOK_ID, secret["id"], {"content": "Player-rewritten cellar notes."},
    )

    second = await api.create_game(
        WORLD_ID, "Derived B", rule_id="freeform_fantasy", players=PLAYERS, language="en",
    )

    assert second["ok"] is True, second
    rows = lorebook.list_book_entries(BOOK_ID)
    assert len(rows) == 2
    edited = lorebook.get_entry(secret["id"])
    assert edited is not None
    assert edited["content"] == "Player-rewritten cellar notes."
    world_bindings = [
        item for item in lorebook.list_bindings(scope_kind="world", scope_id=WORLD_ID)
        if item["book_id"] == BOOK_ID
    ]
    assert len(world_bindings) == 1
    game_scopes = {
        str(item["scope_id"])
        for item in lorebook.list_bindings(scope_kind="game")
        if item["book_id"] == BOOK_ID
    }
    assert game_scopes == {first["game_key"], second["game_key"]}


@pytest.mark.asyncio
async def test_player_retrieval_exposes_only_public_book_entries(derived_env) -> None:
    api, lorebook, _host, _calls = derived_env
    created = await api.create_game(
        WORLD_ID, "Derived A", rule_id="freeform_fantasy", players=PLAYERS, language="en",
    )
    assert created["ok"] is True, created
    instance = api.get_game_instance(created["game_key"])
    retriever = LoreRetriever(KeywordMatcher(), store=lorebook)

    player_hits = await retriever.retrieve(
        instance, "harbor secret", viewer_is_gm=False, viewer_uid="p1", mutate_timers=False,
    )
    assert {row.get("name") for row in player_hits} == {"Harbor Notice"}

    gm_hits = await retriever.retrieve(
        instance, "harbor secret", viewer_is_gm=True, mutate_timers=False,
    )
    assert {row.get("name") for row in gm_hits} == {"Harbor Notice", "Cellar Secret"}


# ---- opt-outs and fail-closed branches ------------------------------------


@pytest.mark.asyncio
async def test_blank_lorebook_skips_default_module_book(derived_env) -> None:
    api, lorebook, _host, calls = derived_env

    created = await api.create_game(
        WORLD_ID, "Blank", rule_id="freeform_fantasy", players=PLAYERS,
        language="en", blank_lorebook=True,
    )

    assert created["ok"] is True, created
    assert calls == []
    assert lorebook.get_lorebook(BOOK_ID) is None
    assert [
        item for item in lorebook.list_bindings()
        if item["book_id"] == BOOK_ID
    ] == []


@pytest.mark.asyncio
async def test_explicit_book_bindings_disable_default_module_book(derived_env) -> None:
    api, lorebook, _host, calls = derived_env

    created = await api.create_game(
        WORLD_ID, "Explicit", rule_id="freeform_fantasy", players=PLAYERS,
        language="en", book_bindings=[],
    )

    assert created["ok"] is True, created
    assert calls == []
    assert lorebook.get_lorebook(BOOK_ID) is None
    instance = api.get_game_instance(created["game_key"])
    assert instance.modules["content_binding"]["book_selection"] == "explicit"


@pytest.mark.asyncio
async def test_local_v3_world_with_non_module_book_is_not_derived(web_api) -> None:  # noqa: F811
    api, lorebook, _registry, _llm, worlds_dir = web_api
    worlds_dir.mkdir(parents=True, exist_ok=True)
    (worlds_dir / "lorebooks").mkdir(exist_ok=True)
    (worlds_dir / "lorebooks" / "local_notes.json").write_text(json.dumps({
        "id": "local_notes",
        "name": "Local Notes",
        "entries": [{
            "id": "local_harbor",
            "name": "Harbor",
            "keywords": ["harbor"],
            "content": "Local harbor note.",
        }],
    }, ensure_ascii=False), encoding="utf-8")
    (worlds_dir / "local_v3.json").write_text(json.dumps({
        "world_schema_version": 3,
        "id": "local_v3",
        "world_id": "local_v3",
        "world_name": "Local v3",
        "language": "zh-CN",
        "description": "Local world.",
        "default_rule": "freeform_fantasy",
        "primary_lorebook_ref": "lorebook:local_notes",
    }, ensure_ascii=False), encoding="utf-8")
    deps = api._game_lifecycle._dependencies
    materialized: list[str] = []

    def materialize(source_kind: str, source_id: str, book_id: str) -> bool:
        materialized.append(book_id)
        return False

    object.__setattr__(deps, "materialize_module_book", materialize)

    created = await api.create_game(
        "local_v3", "Local Game", rule_id="freeform_fantasy", players=PLAYERS,
        language="zh-CN",
    )

    assert created["ok"] is True, created
    assert materialized == []
    assert [item for item in lorebook.list_bindings() if item["scope_kind"] == "game"] == []


@pytest.mark.asyncio
async def test_malformed_module_primary_ref_rejected_before_creation(web_api) -> None:  # noqa: F811
    api, lorebook, _registry, _llm, _worlds_dir = web_api
    deps = api._game_lifecycle._dependencies
    object.__setattr__(
        deps, "load_world_template",
        lambda world_id, language="": {
            "world_schema_version": 3,
            "world_id": world_id,
            "primary_lorebook_ref": f"module:{PLUGIN_ID}",
        },
    )

    result = await api.create_game(
        "template_world", "Bad Ref", rule_id="freeform_fantasy", players=PLAYERS,
        language="zh-CN",
    )

    assert result["ok"] is False
    assert result["error_code"] == "WORLD_PRIMARY_BOOK_INVALID"
    assert "primary_lorebook_ref" in str(result["error"])
    assert api.list_games()["total"] == 0
    assert lorebook.get_lorebook(BOOK_ID) is None
