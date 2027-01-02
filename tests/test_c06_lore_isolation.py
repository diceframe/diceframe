"""C06: lorebook, retrieval, L1 and L3 isolation by game and package closure."""

from __future__ import annotations

import asyncio
import json
from copy import deepcopy

import pytest

import src.engine.modules.module_selection as sel_mod
from src.content_modules.projection import ContentProjectionService
from src.engine.game_instance import GameInstance
from src.engine.modules import content_binding as cb_mod, ruleset_runtime as rr_mod
from src.engine.participant_view import Viewer
from src.llm.context_builder import build_context, build_player_safe_context
from src.lorebook.matcher import KeywordMatcher
from src.lorebook.resolver import resolve_active_books
from src.lorebook.retrieval import LoreRetriever
from src.lorebook.store import LorebookStore

PKG_A = "c06-pack-a"
PKG_B = "c06-pack-b"
PKG_OWN = "c06-pack-own"
WORLD = "w_shared"
RT_ID = "core:dnd2024"


@pytest.fixture
def store(tmp_path):
    st = LorebookStore(tmp_path / "lore.db")
    st.open()
    try:
        yield st
    finally:
        st.close()


def add_book(st, book_id, pkg_id=None):
    st.create_lorebook({
        "id": book_id,
        "name": book_id,
        "language": "en",
        "source_kind": "module" if pkg_id else "native",
        "source_id": pkg_id or "",
    })


def add_entry(st, book_id, entry_id, content, *, keywords=None, visible_to=None, vector_mode=None):
    row = {
        "id": entry_id,
        "name": entry_id,
        "type": "other",
        "keywords": keywords or ["lorekw"],
        "content": content,
        "visible_to": visible_to if visible_to is not None else ["public"],
    }
    if vector_mode:
        row["vector_activation"] = vector_mode
    st.add_book_entry(book_id, row)


def bind_book(st, bind_id, book_id, scope_kind, scope_id):
    st.bind_lorebook({
        "id": bind_id,
        "book_id": book_id,
        "scope_kind": scope_kind,
        "scope_id": scope_id,
        "enabled": True,
        "order": 100,
    })


def explicit_game(key, selected, *, book_refs=None):
    inst = GameInstance(
        game_key=key, world_id=WORLD, rule_id="freeform_fantasy",
        language="en", gm_uid="gm1",
    )
    packages = {pid: {"version": "1.0.0", "digest": "sha256:" + "0" * 64} for pid in selected}
    pair = sel_mod.build_explicit_slots(
        runtime_id=RT_ID,
        requested=list(selected),
        closure=[{"id": pid, "reason": "requested"} for pid in selected],
        packages=packages,
    )
    sel_mod.install_explicit_slots(inst, pair)
    slot = rr_mod.fresh()
    slot["binding"] = {"id": RT_ID}
    inst.modules["ruleset_runtime"] = slot
    cb = cb_mod.fresh()
    cb["book_refs"] = list(book_refs or [])
    inst.modules["content_binding"] = cb
    assert sel_mod.inspect_selection(inst)["mode"] == sel_mod.MODE_EXPLICIT
    return inst


def book_ref(pkg_id, book_id):
    return {"source_kind": "module", "source_id": pkg_id, "kind": "lorebook", "id": book_id, "digest": ""}


class GateEmbed:
    model = "fake"
    base_url = "local://gate"
    max_input_chars = 4096

    def __init__(self):
        self.first_started = asyncio.Event()
        self.second_started = asyncio.Event()
        self.release = asyncio.Event()
        self.calls = 0

    async def embed(self, text):
        self.calls += 1
        if self.calls == 1:
            self.first_started.set()
            await asyncio.wait_for(self.release.wait(), timeout=5)
        elif self.calls == 2:
            self.second_started.set()
        return [1.0, 0.0]

    async def embed_batch(self, texts):
        return [[1.0, 0.0] for _ in texts]


def test_concurrent_retrieve_same_world_does_not_cross_games(store):
    add_book(store, "game-book-a")
    add_entry(store, "game-book-a", "e_a", "ALPHA_A_BODY", keywords=["alpha"])
    add_book(store, "game-book-b")
    add_entry(store, "game-book-b", "e_b", "ALPHA_B_SECRET_BODY", keywords=["alpha"])
    key_a = ("web", "room-a", "bot")
    key_b = ("web", "room-b", "bot")
    bind_book(store, "ba", "game-book-a", "game", "|".join(key_a))
    bind_book(store, "bb", "game-book-b", "game", "|".join(key_b))
    inst_a = GameInstance(
        game_key=key_a, world_id=WORLD, rule_id="freeform_fantasy",
        language="en", gm_uid="gm1",
    )
    inst_b = GameInstance(
        game_key=key_b, world_id=WORLD, rule_id="freeform_fantasy",
        language="en", gm_uid="gm1",
    )

    gate = GateEmbed()
    retriever = LoreRetriever(
        KeywordMatcher(), store=store, embedding_client_provider=lambda: gate,
        semantic_top_k=5, semantic_threshold=0.5,
    )

    async def run_both():
        task_a = asyncio.create_task(retriever.retrieve(inst_a, "alpha", mutate_timers=False))
        await asyncio.wait_for(gate.first_started.wait(), timeout=5)
        task_b = asyncio.create_task(retriever.retrieve(inst_b, "alpha", mutate_timers=False))
        await asyncio.wait_for(gate.second_started.wait(), timeout=5)
        gate.release.set()
        return await asyncio.gather(task_a, task_b)

    hits_a, hits_b = asyncio.run(run_both())
    assert {row["id"] for row in hits_a} == {"e_a"}
    assert {row["id"] for row in hits_b} == {"e_b"}
    assert "ALPHA_B_SECRET_BODY" not in json.dumps(hits_a)
    assert {row["entry_id"] for row in inst_a.lorebook_activation_trace} == {"e_a"}
    assert {row["book_id"] for row in inst_a.lorebook_activation_trace} == {"game-book-a"}
    assert {row["entry_id"] for row in inst_b.lorebook_activation_trace} == {"e_b"}



def setup_world_module_books(store):
    add_book(store, "book-pkg-a", PKG_A)
    add_entry(store, "book-pkg-a", "e-pkg-a", "PKG_A_LORE_BODY")
    add_book(store, "book-pkg-b", PKG_B)
    add_entry(store, "book-pkg-b", "e-pkg-b", "PKG_B_LORE_BODY")
    bind_book(store, "wb-a", "book-pkg-a", "world", WORLD)
    bind_book(store, "wb-b", "book-pkg-b", "world", WORLD)


def test_unselected_module_book_on_shared_world_stays_out_of_explicit_game(store):
    setup_world_module_books(store)
    key_a = ("web", "game-a", "bot")
    key_b = ("web", "game-b", "bot")
    inst_a = explicit_game(key_a, [PKG_A])
    inst_b = explicit_game(key_b, [PKG_B])

    ids_a = [ref.book_id for ref in resolve_active_books(inst_a, "gm", store=store)]
    ids_b = [ref.book_id for ref in resolve_active_books(inst_b, "gm", store=store)]
    assert "book-pkg-a" in ids_a
    assert "book-pkg-b" not in ids_a
    assert "book-pkg-b" in ids_b
    assert "book-pkg-a" not in ids_b

    inst_a.players = {"p1": {"character_name": "Hero"}}
    projection = ContentProjectionService(store)
    gm_rows = projection.for_viewer(inst_a, Viewer("gm", "gm1"))
    seat_rows = projection.for_viewer(inst_a, Viewer("seat", "p1"))
    outsider_rows = projection.for_viewer(inst_a, Viewer("outsider", ""))
    for rows in (gm_rows, seat_rows, outsider_rows):
        blob = json.dumps(rows)
        assert "PKG_A_LORE_BODY" in blob
        assert "PKG_B" not in blob

    retriever = LoreRetriever(KeywordMatcher(), store=store)
    hits = asyncio.run(retriever.retrieve(inst_a, "lorekw", mutate_timers=False))
    assert {row["id"] for row in hits} == {"e-pkg-a"}


def test_legacy_and_protected_invalid_lorebook_semantics_preserved(store):
    setup_world_module_books(store)
    legacy = GameInstance(
        game_key=("web", "legacy", "bot"), world_id=WORLD,
        rule_id="freeform_fantasy", language="en", gm_uid="gm1",
    )
    legacy_ids = [ref.book_id for ref in resolve_active_books(legacy, "gm", store=store)]
    assert legacy_ids == ["book-pkg-a", "book-pkg-b"]

    broken = explicit_game(("web", "broken", "bot"), [PKG_A])
    broken.modules["module_selection"]["package_ids"] = []
    snapshot_modules = deepcopy(broken.modules)
    bindings_before = store.list_bindings()
    broken_ids = [ref.book_id for ref in resolve_active_books(broken, "gm", store=store)]
    assert broken_ids == []
    assert broken.modules == snapshot_modules
    assert store.list_bindings() == bindings_before


@pytest.mark.parametrize("extra_count", [0, 1, 100])
def test_l1_unselected_static_packages_do_not_change_candidates_or_prompt(store, extra_count):
    add_book(store, "book-own", PKG_OWN)
    add_entry(store, "book-own", "e-own", "OWN_PACKAGE_LORE")
    bind_book(store, "b-own", "book-own", "game", "web|l1|bot")
    key = ("web", "l1", "bot")
    inst = explicit_game(key, [PKG_OWN], book_refs=[book_ref(PKG_OWN, "book-own")])
    for idx in range(extra_count):
        pid = "extra-static-pkg-" + str(idx)
        bid = "book-extra-" + str(idx)
        add_book(store, bid, pid)
        add_entry(store, bid, "e-extra-" + str(idx), "UNSELECTED_PACKAGE_BODY_" + str(idx))
        bind_book(store, "b-extra-" + str(idx), bid, "world", WORLD)

    refs = resolve_active_books(inst, "gm", store=store)
    assert sorted({ref.book_id for ref in refs}) == ["book-own"]

    retriever = LoreRetriever(KeywordMatcher(), store=store)
    hits = asyncio.run(retriever.retrieve(inst, "lorekw", mutate_timers=False))
    assert [row["id"] for row in hits] == ["e-own"]
    prompt = asyncio.run(build_context(inst, "SYSTEM_PROMPT", hits, "lorekw"))
    assert "OWN_PACKAGE_LORE" in prompt
    assert "UNSELECTED_PACKAGE_BODY_" not in prompt


class OneVectorEmbed:
    model = "one-vector"
    base_url = "local://fake"
    max_input_chars = 4096

    async def embed(self, text):
        return [1.0, 0.0]

    async def embed_batch(self, texts):
        return [[1.0, 0.0] for _ in texts]


def test_l3_player_vector_retrieval_and_context_hide_forbidden_markers(store):
    markers = (
        "MARKER_OTHER_GAME_BODY",
        "MARKER_GM_ONLY_BODY",
        "MARKER_UNSELECTED_PKG_BODY",
    )
    key = ("web", "l3", "bot")
    inst = explicit_game(key, [PKG_OWN], book_refs=[book_ref(PKG_OWN, "book-own")])
    inst.players = {"p1": {"character_name": "Hero"}}

    add_book(store, "book-own", PKG_OWN)
    add_entry(store, "book-own", "e-public", "PUBLIC_LORE_BODY")
    add_entry(
        store, "book-own", "e-gm-only", markers[1],
        visible_to=[], vector_mode="vector_only",
    )
    bind_book(store, "bind-own-game", "book-own", "game", "|".join(key))

    add_book(store, "book-other-game")
    add_entry(
        store, "book-other-game", "e-other-game", markers[0],
        vector_mode="vector_only",
    )
    bind_book(store, "bind-other-game", "book-other-game", "game", "web|other-room|bot")

    add_book(store, "book-unsel", "c06-unselected-pkg")
    add_entry(
        store, "book-unsel", "e-unsel", markers[2],
        vector_mode="vector_only",
    )
    bind_book(store, "bind-unsel", "book-unsel", "world", WORLD)

    retriever = LoreRetriever(
        KeywordMatcher(),
        store=store,
        embedding_client_provider=lambda: OneVectorEmbed(),
        semantic_top_k=20,
        semantic_threshold=0.5,
    )
    hits = asyncio.run(retriever.retrieve(
        inst, "lorekw",
        viewer_is_gm=False, viewer_uid="p1", viewer_name="Hero", mutate_timers=False,
    ))
    assert {row["id"] for row in hits} == {"e-public"}

    cand_ids, cand_scores = asyncio.run(retriever._semantic_candidates(
        "lorekw", timed_state=None,
        viewer_is_gm=False, viewer_uid="p1", viewer_name="Hero",
    ))
    assert cand_ids == {"e-public"}
    assert set(cand_scores) == {"e-public"}

    trace_json = json.dumps(inst.lorebook_activation_trace)
    prompt = asyncio.run(build_player_safe_context(
        inst, "SYSTEM", hits, "lorekw", "p1",
    ))
    for forbidden in markers + ("e-other-game", "e-gm-only", "e-unsel"):
        assert forbidden not in json.dumps(hits)
        assert forbidden not in trace_json
        assert forbidden not in prompt


@pytest.mark.parametrize("protected", [False, True])
def test_explicit_game_retrieve_after_ensure_world_uses_bound_books(store, protected):
    import src.engine.modules.content_binding as cb_module

    add_book(store, "book-world", None)
    add_entry(store, "book-world", "e-world", "LEGACY_WORLD_ONLY_BODY")
    bind_book(store, "bw", "book-world", "world", WORLD)
    add_book(store, "book-own", PKG_OWN)
    add_entry(store, "book-own", "e-own", "OWN_EXPLICIT_BODY")
    bind_book(store, "bg", "book-own", "game", "web|after-ew|bot")
    inst = explicit_game(
        ("web", "after-ew", "bot"), [PKG_OWN],
        book_refs=[book_ref(PKG_OWN, "book-own")],
    )
    cb_module.select_books_explicitly(inst)
    if protected:
        inst.modules["module_selection"]["package_ids"] = []

    retriever = LoreRetriever(KeywordMatcher(), store=store)
    retriever.ensure_world(WORLD, "en")
    assert retriever._legacy_world_mode is True
    hits = asyncio.run(retriever.retrieve(inst, "lorekw", mutate_timers=False))
    ids = {str(row["id"]) for row in hits}
    if protected:
        assert ids == set()
    else:
        assert ids == {"e-own"}
