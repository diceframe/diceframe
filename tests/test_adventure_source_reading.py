"""R3b-1: shared source reading service and Assistant migration."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from src.adventures.source_reading import (
    AdventureSourceReader,
    AdventureSourceReadingDependencies,
    AdventureSourceService,
    SourceReadingError,
)
from src.engine.game_instance import GameInstance
from src.webui.services._common import is_game_gm
from src.webui.services.assistant_adventure_tools import (
    AdventureQueryToolDependencies,
    adventure_query_tools,
)

GM_UID = "gm"
P1 = "p1"
GAME_KEY = "web|source-reading|bot"


def _bundle():
    long_record = "RECORD_LONG_SENTINEL " + "x" * 900
    entities = {
        "source_section": {
            "ch_root": {
                "id": "ch_root", "kind": "source_section", "title": "Chapter 1: Harbor",
                "order": 1,
            },
            "ch_sub": {
                "id": "ch_sub", "kind": "source_section", "title": "Appendix: Logs",
                "order": 2, "parent_ref": "source_section:ch_root",
            },
            "ch_other": {
                "id": "ch_other", "kind": "source_section", "title": "Chapter 2: Island",
                "order": 3,
            },
        },
        "source_block": {
            "terms": {
                "id": "terms", "kind": "source_block", "name": "Commission Terms",
                "section_ref": "source_section:ch_root", "order": 1,
                "text": "TERMS_SENTINEL " + "t" * 700,
                "provenance": {"kind": "authored", "revision": 1},
                "see_also_refs": ["source_section:ch_sub", "source_block:record_a"],
            },
            "clue": {
                "id": "clue", "kind": "source_block", "name": "Oil Rumor",
                "section_ref": "source_section:ch_root", "order": 2,
                "text": "Someone saw lamp oil sold at night.",
            },
            "record_a": {
                "id": "record_a", "kind": "source_block", "name": "Record Page One",
                "section_ref": "source_section:ch_sub", "order": 1,
                "text": long_record,
                "evidence": [{"page": 1, "block_id": "p001_b001"}],
                "see_also_refs": ["source_block:record_b"],
            },
            "record_b": {
                "id": "record_b", "kind": "source_block", "name": "Record Page Two",
                "section_ref": "source_section:ch_sub", "order": 2,
                "text": "RECORD_B_SENTINEL full page two.",
            },
            "record_c": {
                "id": "record_c", "kind": "source_block", "name": "Record Page Three",
                "section_ref": "source_section:ch_sub", "order": 3,
                "text": "RECORD_C_SENTINEL full page three.",
            },
            "record_d": {
                "id": "record_d", "kind": "source_block", "name": "Record Page Four",
                "section_ref": "source_section:ch_sub", "order": 4,
                "text": "RECORD_D_SENTINEL full page four.",
            },
            "record_e": {
                "id": "record_e", "kind": "source_block", "name": "Record Page Five",
                "section_ref": "source_section:ch_sub", "order": 5,
                "text": "RECORD_E_SENTINEL full page five.",
            },
            "island_b": {
                "id": "island_b", "kind": "source_block", "name": "Island Oil Note",
                "section_ref": "source_section:ch_other", "order": 1,
                "text": "Oil rumor reaches the island too.",
            },
        },
        "scene": {
            "tavern": {
                "id": "tavern", "name": "港镇酒馆", "description": "GENERIC_ENTITY_SENTINEL",
            },
        },
    }
    bundle = SimpleNamespace(
        manifest=SimpleNamespace(adventure_id="adv:test", version="1.0.0"),
        entities=entities,
        content_digest="digest-123",
    )
    return bundle, long_record


def _game_and_resolution():
    bundle, long_record = _bundle()
    binding = {
        "adventure_id": "adv:test",
        "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2",
        "content_digest": "digest-123",
        "world_id": "world1",
    }
    resolution = SimpleNamespace(bundle=bundle, binding=lambda world_id: dict(binding))
    game = GameInstance(
        game_key=("web", "source-reading", "bot"), world_id="world1",
        rule_id="test_rule", language="zh-CN", gm_uid=GM_UID,
        players={P1: {}},
    )
    assert game.bind_adventure(binding) is True
    return game, resolution, long_record


def _service(game, resolution, calls=None):
    def resolve(g):
        if calls is not None:
            calls.append(g)
        return resolution

    return AdventureSourceService(AdventureSourceReadingDependencies(
        get_game=lambda _key: game, resolve_adventure=resolve,
        is_gm=lambda g, owner: is_game_gm(g, owner, owner_authenticated=False),
    ))


def _assert_error(code: str, func, *args, **kwargs) -> None:
    with pytest.raises(SourceReadingError) as excinfo:
        func(*args, **kwargs)
    assert excinfo.value.code == code


# ---- pure reader -----------------------------------------------------------


def test_toc_lists_titles_paths_counts_without_block_text() -> None:
    bundle, _long = _bundle()
    reader = AdventureSourceReader(bundle)

    toc = reader.toc()

    assert [row["title"] for row in toc["sections"]] == [
        "Chapter 1: Harbor", "Appendix: Logs", "Chapter 2: Island",
    ]
    by_id = {row["id"]: row for row in toc["sections"]}
    assert by_id["ch_root"]["path"] == ["Chapter 1: Harbor"]
    assert by_id["ch_sub"]["path"] == ["Chapter 1: Harbor", "Appendix: Logs"]
    assert by_id["ch_sub"]["block_count"] == 5
    assert by_id["ch_root"]["block_count"] == 2
    assert "RECORD_LONG_SENTINEL" not in json.dumps(toc, ensure_ascii=False)
    assert all("text" not in row for row in toc["blocks"])
    assert [row["id"] for row in toc["blocks"]][:4] == ["terms", "clue", "record_a", "record_b"]


def test_read_block_returns_full_text_over_600_chars_and_fails_closed() -> None:
    bundle, long_record = _bundle()
    reader = AdventureSourceReader(bundle)

    result = reader.read_block("source_block:terms")
    assert result["ref"] == "source_block:terms"
    block = result["block"]
    assert block["text"] == "TERMS_SENTINEL " + "t" * 700
    assert len(block["text"]) > 600
    assert block["chars"] == len(block["text"])
    assert "truncated" not in block
    assert block["section_path"] == ["Chapter 1: Harbor"]
    assert block["provenance"] == {"kind": "authored", "revision": 1}

    record = reader.read_block("source_block:record_a")["block"]
    assert record["text"] == long_record and record["chars"] == len(long_record)
    assert record["evidence"] == [{"page": 1, "block_id": "p001_b001"}]
    assert record["see_also_refs"] == ["source_block:record_b"]

    _assert_error("source_ref_invalid", reader.read_block, "record_a")
    _assert_error("source_ref_invalid", reader.read_block, "source_section:ch_root")
    _assert_error("source_ref_unknown", reader.read_block, "source_block:missing")


def test_read_section_paginates_whole_blocks_with_cursor_continuation() -> None:
    bundle, long_record = _bundle()
    reader = AdventureSourceReader(bundle)

    first = reader.read_section("source_section:ch_sub", limit=2)
    assert first["ref"] == "source_section:ch_sub"
    assert first["section"]["path"] == ["Chapter 1: Harbor", "Appendix: Logs"]
    assert [b["id"] for b in first["blocks"]] == ["record_a", "record_b"]
    assert first["blocks"][0]["text"] == long_record
    assert first["next_cursor"] == "source_block:record_b"
    assert first["complete"] is False and first["total_blocks"] == 5 and first["returned_blocks"] == 2

    seen = [b["id"] for b in first["blocks"]]
    cursor = first["next_cursor"]
    while cursor:
        page = reader.read_section("source_section:ch_sub", cursor=cursor, limit=2)
        seen.extend(b["id"] for b in page["blocks"])
        cursor = page["next_cursor"]
        if cursor == "":
            assert page["complete"] is True
    assert seen == ["record_a", "record_b", "record_c", "record_d", "record_e"]

    _assert_error("invalid_cursor", reader.read_section, "source_section:ch_sub", cursor="source_block:terms")
    _assert_error("invalid_cursor", reader.read_section, "source_section:ch_sub", cursor="source_block:missing")
    _assert_error("invalid_limit", reader.read_section, "source_section:ch_sub", limit=0)
    _assert_error("invalid_limit", reader.read_section, "source_section:ch_sub", limit=99)
    _assert_error("source_ref_unknown", reader.read_section, "source_section:missing")


def test_relations_expose_explicit_links_and_back_references() -> None:
    bundle, _long = _bundle()
    reader = AdventureSourceReader(bundle)

    block_rel = reader.relations("source_block:record_b")
    assert block_rel["section_ref"] == "source_section:ch_sub"
    assert [row["id"] for row in block_rel["referenced_by"]] == ["record_a"]

    terms_rel = reader.relations("source_block:terms")
    assert {row["ref"] for row in terms_rel["see_also"]} == {
        "source_section:ch_sub", "source_block:record_a",
    }
    section_target = next(row for row in terms_rel["see_also"] if row["kind"] == "source_section")
    assert section_target["title"] == "Appendix: Logs"
    assert section_target["section_path"] == ["Chapter 1: Harbor", "Appendix: Logs"]

    section_rel = reader.relations("source_section:ch_root")
    assert [row["id"] for row in section_rel["child_sections"]] == ["ch_sub"]
    assert [row["id"] for row in section_rel["blocks"]] == ["terms", "clue"]
    _assert_error("source_ref_invalid", reader.relations, "unknown")
    _assert_error("source_ref_unknown", reader.relations, "source_block:missing")


def test_search_returns_only_logical_block_candidates_within_scope() -> None:
    bundle, _long = _bundle()
    reader = AdventureSourceReader(bundle)

    unscoped = reader.search("oil")
    unscoped_refs = [row["id"] for row in unscoped["candidates"]]
    assert unscoped_refs == ["clue", "island_b"]
    assert unscoped["total_matched"] == 2 and unscoped["truncated"] is False
    for row in unscoped["candidates"]:
        assert set(row) == {"ref", "id", "name", "section_ref", "section_path", "order"}
        assert "text" not in row and "snippet" not in row

    scoped = reader.search("oil", section_ref="source_section:ch_root")
    assert [row["id"] for row in scoped["candidates"]] == ["clue"]
    assert scoped["section_ref"] == "source_section:ch_root"

    limited = reader.search("RECORD_", limit=2)
    assert len(limited["candidates"]) == 2
    assert limited["total_matched"] == 5 and limited["truncated"] is True

    _assert_error("invalid_query", reader.search, "   ")
    _assert_error("invalid_query", reader.search, "q" * 201)
    _assert_error("source_ref_unknown", reader.search, "oil", section_ref="source_section:missing")
    _assert_error("source_ref_invalid", reader.search, "oil", section_ref="ch_root")
    _assert_error("invalid_limit", reader.search, "oil", limit=51)


# ---- GM query service ------------------------------------------------------


def test_service_enforces_gm_run_binding_before_resolving_any_source() -> None:
    game, resolution, long_record = _game_and_resolution()
    calls: list[object] = []
    service = _service(game, resolution, calls)

    for owner in (P1, "stranger", ""):
        with pytest.raises(PermissionError):
            service.toc(GAME_KEY, game.run_id, owner)
        with pytest.raises(PermissionError):
            service.read_block(GAME_KEY, game.run_id, owner, "source_block:terms")
    assert calls == []

    _assert_error("run_mismatch", service.read_block, GAME_KEY, "run_stale", GM_UID, "source_block:terms")
    assert calls == []

    result = service.read_block(GAME_KEY, game.run_id, GM_UID, "source_block:record_a")
    assert result["ok"] is True and result["run_id"] == game.run_id
    assert result["ref"] == "source_block:record_a"
    assert result["adventure"] == {
        "adventure_id": "adv:test", "version": "1.0.0", "content_digest": "digest-123",
    }
    assert result["block"]["text"] == long_record and len(result["block"]["text"]) > 600

    toc = service.toc(GAME_KEY, game.run_id, GM_UID)
    assert toc["run_id"] == game.run_id
    assert "RECORD_LONG_SENTINEL" not in json.dumps(toc, ensure_ascii=False)

    relations = service.relations(GAME_KEY, game.run_id, GM_UID, "source_block:terms")
    assert relations["ref"] == "source_block:terms"
    search = service.search(GAME_KEY, game.run_id, GM_UID, "oil")
    assert [row["id"] for row in search["candidates"]] == ["clue", "island_b"]
    _assert_error(
        "source_ref_unknown", service.read_block, GAME_KEY, game.run_id, GM_UID, "source_block:nope",
    )


def test_service_fails_closed_on_missing_or_changed_binding() -> None:
    game, resolution, _long = _game_and_resolution()
    service = _service(game, resolution)
    original = dict(game.adventure_binding)
    game.adventure_binding = {}
    _assert_error("adventure_not_bound", service.toc, GAME_KEY, game.run_id, GM_UID)
    game.adventure_binding = original

    changed = SimpleNamespace(
        bundle=resolution.bundle,
        binding=lambda world_id: {"adventure_id": "adv:test", "version": "0.0.1",
                                  "format": "diceframe:adventure-graph-v2",
                                  "content_digest": "other", "world_id": world_id},
    )
    _assert_error(
        "adventure_binding_changed", _service(game, changed).toc, GAME_KEY, game.run_id, GM_UID,
    )
    missing = AdventureSourceService(AdventureSourceReadingDependencies(
        get_game=lambda _key: game, resolve_adventure=lambda _g: None,
        is_gm=lambda g, owner: is_game_gm(g, owner, owner_authenticated=False),
    ))
    _assert_error("adventure_unavailable", missing.toc, GAME_KEY, game.run_id, GM_UID)


# ---- Assistant migration ---------------------------------------------------


def test_assistant_source_tool_uses_shared_service_and_query_tool_drops_source_slices() -> None:
    game, resolution, long_record = _game_and_resolution()
    calls: list[object] = []
    deps = AdventureQueryToolDependencies(
        get_game=lambda _key: game,
        resolve_adventure=lambda g: (calls.append(g), resolution)[1],
    )
    tools = adventure_query_tools(deps)
    assert [tool.name for tool in tools] == ["query_module_knowledge", "read_adventure_source"]
    query_tool, source_tool = tools
    assert query_tool.effect == "read" and source_tool.effect == "read" and source_tool.mutation is False

    result = source_tool.handler({
        "action": "read_block", "game_key": GAME_KEY, "run_id": game.run_id,
        "ref": "source_block:record_a",
    }, GM_UID)
    assert result["block"]["text"] == long_record and len(result["block"]["text"]) > 600
    assert result["adventure"]["adventure_id"] == "adv:test"
    assert result["run_id"] == game.run_id

    with pytest.raises(PermissionError):
        source_tool.handler({
            "action": "read_block", "game_key": GAME_KEY, "run_id": game.run_id,
            "ref": "source_block:record_a",
        }, P1)
    with pytest.raises(ValueError):
        source_tool.handler({
            "action": "read_block", "game_key": GAME_KEY, "run_id": "run_stale",
            "ref": "source_block:record_a",
        }, GM_UID)
    with pytest.raises(ValueError):
        source_tool.handler({"action": "read_block", "game_key": GAME_KEY, "run_id": game.run_id}, GM_UID)

    # Legacy generic query still serves ordinary entities but no longer returns
    # a 600-character source_block/source_section slice.
    generic = query_tool.handler({
        "game_key": GAME_KEY, "run_id": game.run_id,
        "sources": ["adventure_entities"], "query": "RECORD_LONG_SENTINEL",
    }, GM_UID)
    assert generic["items"] == []
    generic_scene = query_tool.handler({
        "game_key": GAME_KEY, "run_id": game.run_id,
        "sources": ["adventure_entities"], "query": "GENERIC_ENTITY_SENTINEL",
    }, GM_UID)
    assert [item["source_ref"] for item in generic_scene["items"]] == ["adventure:adv:test:scene:tavern"]
