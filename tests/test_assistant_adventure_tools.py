"""T06 PR-2: GM-only bounded knowledge query tool (query_module_knowledge)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from src.engine.game_instance import GameInstance
from src.engine.world_state import apply_world_ops
from src.lorebook.store import LorebookStore
from src.webui.services.assistant_adventure_tools import (
    AdventureQueryToolDependencies,
    MAX_ITEM_TEXT_CHARS,
    MAX_ITEM_TITLE_CHARS,
    MAX_TOTAL_TEXT_CHARS,
    adventure_query_tools,
)

GM_UID = "gm"
P1 = "p1"
PUBLIC_GAME_KEY = "web|q-game|bot"


class _BundleEntities(SimpleNamespace):
    pass


def _make_tool(tmp_path, *, lorebook_override=None, on_lore_read=None):
    store = LorebookStore(tmp_path / "lore.db")
    store.open()
    store.create_lorebook({"id": "book_bound", "name": "本局书"})
    store.add_book_entry("book_bound", {
        "id": "e_secret", "name": "密会暗号",
        "content": "今夜暗号是银鸦坠月", "visible_to": [],
    })
    store.add_book_entry("book_bound", {
        "id": "e_public", "name": "城内传闻",
        "content": "北桥集市周三开放", "visible_to": ["public"],
    })
    store.add_book_entry("book_bound", {
        "id": "e_long", "name": "长标题" * 60, "content": "正文" * 500,
        "visible_to": ["p1"],
    })
    for i in range(20):
        store.add_book_entry("book_bound", {
            "id": f"b_entry_{i:02d}", "name": f"批量条目{i:02d}",
            "content": "z" * 1000, "visible_to": [],
        })
    store.bind_lorebook({
        "id": "b1", "book_id": "book_bound", "scope_kind": "game",
        "scope_id": PUBLIC_GAME_KEY, "role": "runtime", "order": 1,
    })
    # Another game's secret book bound to a different game scope must stay invisible.
    store.create_lorebook({"id": "book_other_game", "name": "别的团书"})
    store.add_book_entry("book_other_game", {
        "id": "e_other", "name": "别的团秘密", "content": "只属于另一个团的秘密手牌",
    })
    store.bind_lorebook({
        "id": "b2", "book_id": "book_other_game", "scope_kind": "game",
        "scope_id": "web|other-game|bot", "role": "runtime", "order": 1,
    })

    entities = {
        "scene": {
            "crypt": {
                "id": "crypt", "name": "地下墓穴",
                "description": "阴冷的石厅",
                "gm_notes": "祭坛下有暗门，机关在画像后",
            },
        },
        "handout": {
            "note": {"id": "note", "name": "未公开纸条", "description": "尚未公开的手牌内容"},
        },
        "adventure": {
            "adv1": {
                "nodes": [
                    {
                        "id": "n_secret", "name": "隐秘仪式间", "visibility": "gm",
                        "gm_notes": "邪教徒在此举行月蚀仪式", "description": "隐藏节点描述",
                    }
                ],
            },
        },
    }
    bundle = SimpleNamespace(
        manifest=SimpleNamespace(adventure_id="adv1"), entities=entities,
    )
    resolution = SimpleNamespace(bundle=bundle)

    game = GameInstance(
        game_key=("web", "q-game", "bot"), world_id="q_world",
        rule_id="dnd2024_srd", language="zh-CN", gm_uid=GM_UID,
        players={P1: {}, "p2": {}},
    )
    apply_world_ops(game, [
        {"op": "set_fact", "key": "secret.cult", "value": "银鸦会", "visibility": "gm"},
        {"op": "set_fact", "key": "town.market_day", "value": "周三", "visibility": "public"},
    ])

    class _CountingLorebook:
        def __init__(self, inner):
            self._inner = inner
            self.reads = 0

        def list_bindings(self, **kwargs):
            self.reads += 1
            return self._inner.list_bindings(**kwargs)

        def list_book_entries(self, book_id):
            self.reads += 1
            return self._inner.list_book_entries(book_id)

    lorebook = _CountingLorebook(store) if lorebook_override is None else lorebook_override
    adventure_reads = {"count": 0}

    def _resolve(_game):
        adventure_reads["count"] += 1
        return resolution

    deps = AdventureQueryToolDependencies(
        get_game=lambda _key: game,
        lorebook=lorebook,
        resolve_adventure=_resolve,
    )
    tool = adventure_query_tools(deps)[0]
    return store, game, tool, lorebook, adventure_reads


def _call(tool, game, owner: str = GM_UID, **kwargs):
    args = {"game_key": PUBLIC_GAME_KEY, "run_id": game.run_id, **kwargs}
    return tool.handler(args, owner)


def test_exact_reference_is_not_lost_when_another_source_exceeds_the_scan_budget(tmp_path, monkeypatch) -> None:
    from src.webui.services import assistant_adventure_tools

    monkeypatch.setattr(assistant_adventure_tools, "_MAX_CANDIDATES", 1)
    store, game, tool, _lb, _reads = _make_tool(tmp_path)
    try:
        result = _call(tool, game, refs=["adventure:adv1:node:n_secret"])
        assert [item["source_ref"] for item in result["items"]] == ["adventure:adv1:node:n_secret"]
    finally:
        store.close()


def test_gm_queries_unprojected_gm_content_across_three_sources(tmp_path) -> None:
    store, game, tool, _lb, _reads = _make_tool(tmp_path)
    try:
        facts = _call(tool, game, query="银鸦")
        fact_items = [i for i in facts["items"] if i["source"] == "world_facts"]
        assert len(fact_items) == 1
        assert fact_items[0]["source_ref"] == "world_fact:secret.cult"
        assert fact_items[0]["visibility"] == "gm"
        assert fact_items[0]["kind"] == "world_fact"

        lore = _call(tool, game, sources=["lorebook"], query="银鸦")
        assert len(lore["items"]) == 1
        entry_item = lore["items"][0]
        assert entry_item["source"] == "lorebook"
        assert entry_item["source_ref"] == "lorebook:book_bound:e_secret"
        assert entry_item["visibility"] == "gm" and entry_item["kind"] == "lore_entry"

        public_entry = _call(tool, game, sources=["lorebook"], query="集市")["items"][0]
        assert public_entry["visibility"] == "public"

        char_entry = _call(tool, game, sources=["lorebook"], refs=["e_long"])["items"][0]
        assert char_entry["visibility"] == "character"
        assert len(char_entry["title"]) == MAX_ITEM_TITLE_CHARS
        assert len(char_entry["text"]) == MAX_ITEM_TEXT_CHARS and char_entry["truncated"] is True

        # Other game's book and unbound scopes never leak.
        other = _call(tool, game, sources=["lorebook"], query="别的团")
        assert other["items"] == []

        # Unprojected bundle entity gm_notes and hidden graph node gm_notes are queryable.
        scene_items = _call(tool, game, sources=["adventure_entities"], query="暗门")["items"]
        assert len(scene_items) == 1 and scene_items[0]["kind"] == "scene"
        assert "画像后" in scene_items[0]["text"]
        assert scene_items[0]["visibility"] == "gm"
        assert scene_items[0]["source_ref"].startswith("adventure:adv1:scene:")

        node_items = _call(tool, game, sources=["adventure_entities"], query="月蚀仪式")["items"]
        assert len(node_items) == 1 and node_items[0]["kind"] == "graph_node"
        assert node_items[0]["source_ref"] == "adventure:adv1:node:n_secret"
    finally:
        store.close()


def test_seats_and_outsiders_raise_before_reading_any_source(tmp_path) -> None:
    store, game, tool, lb, adventure_reads = _make_tool(tmp_path)
    try:
        for owner in (P1, "p2", "stranger", ""):
            with pytest.raises(PermissionError):
                _call(tool, game, owner=owner, query="", refs=["secret.cult"])
        assert lb.reads == 0
        assert adventure_reads["count"] == 0

        # GM with a stale/wrong run_id is also rejected before source reads.
        with pytest.raises(ValueError):
            _call(tool, game, run_id="run_stale", query="银鸦")
        assert lb.reads == 0
        assert adventure_reads["count"] == 0
    finally:
        store.close()


def test_input_budget_and_schema_validation(tmp_path) -> None:
    store, game, tool, _lb, _reads = _make_tool(tmp_path)
    try:
        assert tool.name == "query_module_knowledge"
        assert tool.mutation is False and tool.effect == "read"
        assert tool.schema["additionalProperties"] is False

        for bad_kwargs in (
            {"query": "q" * 201},
            {"refs": [f"r{i}" for i in range(21)]},
            {"refs": ["x" * 241]},
            {"limit": 0},
            {"limit": 21},
            {"limit": True},
            {"sources": ["unknown_source"]},
        ):
            with pytest.raises(ValueError):
                _call(tool, game, **bad_kwargs)
    finally:
        store.close()


def test_output_budget_caps_item_text_total_text_and_omitted_count(tmp_path) -> None:
    store, game, tool, _lb, _reads = _make_tool(tmp_path)
    try:
        default_page = _call(tool, game, sources=["lorebook"], query="zzz")
        assert len(default_page["items"]) == 8  # default limit
        assert all(
            len(i["text"]) == MAX_ITEM_TEXT_CHARS and i["truncated"] is True
            for i in default_page["items"]
        )
        assert default_page["omitted_count"] == 12 and default_page["truncated"] is True

        full_limit = _call(tool, game, sources=["lorebook"], query="zzz", limit=20)
        # 8000 total text chars / 600 per item -> 13 items (7800 chars) fit, tail dropped.
        assert len(full_limit["items"]) == 13
        total_chars = sum(len(i["text"]) for i in full_limit["items"])
        assert total_chars <= MAX_TOTAL_TEXT_CHARS
        assert full_limit["omitted_count"] == 7 and full_limit["truncated"] is True

        # Exact ref filter and explicit refs ranking.
        only_one = _call(tool, game, refs=["b_entry_03"])
        assert len(only_one["items"]) == 1
        assert only_one["items"][0]["source_ref"] == "lorebook:book_bound:b_entry_03"
        assert only_one["omitted_count"] == 0 and only_one["truncated"] is False

        mixed = _call(tool, game, query="z" * 20, refs=["b_entry_07"], limit=5)
        assert mixed["items"][0]["source_ref"] == "lorebook:book_bound:b_entry_07"

        # Determinism across repeated calls.
        first = json.dumps(_call(tool, game, query="z" * 5), sort_keys=True, ensure_ascii=False)
        second = json.dumps(_call(tool, game, query="z" * 5), sort_keys=True, ensure_ascii=False)
        assert first == second
    finally:
        store.close()
