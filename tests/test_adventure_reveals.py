"""T06 PR-1: rule-neutral reveal outcome, seat visibility and replay rollback."""

from __future__ import annotations

import base64
import json
from copy import deepcopy

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.adventures import AdventureBundleLoader, AdventureSource, AdventureSourceRegistry
from src.adventures.bundle import AdventureBundleError, _merge_locale
from src.adventures.graph_v2 import project_graph_v2, validate_graph_v2
from src.adventures.outcomes import (
    OutcomeError,
    outcomes_to_intents,
    validate_outcome,
)
from src.adventures.reveals import record_reveal, reveal_visible_to
from src.adventures.resolver import AdventureResolution, AdventureResolver
from src.engine import module_hooks
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state
from src.engine.world.read import project_visible_state, world_facts
from src.engine.world_state import apply_world_ops
from src.webui.routes.game_query_routes import (
    api_game_adventure_projection,
    api_game_adventure_reveal_image,
)
from src.webui.services import adventure_commands, adventure_runtime, adventures

ADVENTURE_ID = "reveal_quest"
PACKAGE_ID = "reveal_quest"
WORLD_ID = "reveal_world"
GM_UID = "gm"
P1 = "p1"
P2 = "p2"
PUBLIC_GAME_KEY = "crypt-game"

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def _handout(entity_id: str, name: str, description: str, image: str | None = None) -> dict:
    doc = {
        "schema_version": 1,
        "kind": "handout",
        "id": entity_id,
        "source_ref": "diceframe-test:reveal-quest",
        "automation_level": "reference",
        "name": name,
        "description": description,
    }
    if image is not None:
        doc["image"] = image
    return doc


def _graph() -> dict:
    return {
        "id": PACKAGE_ID,
        "format": "diceframe:adventure-graph-v2",
        "chapters": [{"id": "ch1", "name": "第一章"}],
        "start_node_ids": ["gate"],
        "nodes": [
            {
                "id": "gate", "type": "scene", "chapter_id": "ch1",
                "transitions": [
                    {"to": "hall"},
                    {"to": "missing_handout_node"},
                    {"to": "missing_fact_node"},
                    {"to": "bad_image_node"},
                ],
                "on_complete": [
                    {
                        "type": "reveal", "kind": "handout",
                        "ref": "handout:ledger", "audience": [P2],
                    },
                    {
                        "type": "reveal", "kind": "fact",
                        "ref": "secret.location",
                    },
                ],
            },
            {
                "id": "hall", "type": "scene", "chapter_id": "ch1",
                "transitions": [],
                "on_complete": [
                    {
                        "type": "reveal", "kind": "handout",
                        "ref": "handout:ledger", "audience": "party",
                    },
                    {
                        "type": "reveal", "kind": "handout",
                        "ref": "handout:private_note", "audience": [P1],
                    },
                ],
            },
            {
                "id": "missing_handout_node", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "hall"}],
                "on_complete": [
                    {
                        "type": "world_op",
                        "op": {"op": "set_fact", "key": "should.not.exist", "value": True},
                    },
                    {"type": "reveal", "kind": "handout", "ref": "handout:absent_card"},
                ],
            },
            {
                "id": "missing_fact_node", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "hall"}],
                "on_complete": [
                    {"type": "reveal", "kind": "fact", "ref": "clue.absent"},
                ],
            },
            {
                "id": "bad_image_node", "type": "scene", "chapter_id": "ch1",
                "transitions": [{"to": "hall"}],
                "on_complete": [
                    {"type": "reveal", "kind": "handout", "ref": "handout:evil_image"},
                ],
            },
        ],
        "objectives": [], "milestones": [],
    }


def _install_package(tmp_path):
    root = tmp_path / "adventures"
    package = root / PACKAGE_ID
    handouts = {
        "ledger": _handout(
            "ledger", "血字账页", "账页写着暗号：银鸦。",
            image="assets/handouts/ledger.png",
        ),
        "private_note": _handout("private_note", "私信", "只有受赠席位能读。"),
        "evil_image": _handout("evil_image", "越界图", "路径不合法", image="../outside.png"),
    }
    files: dict[str, dict] = {
        "manifest.json": {
            "schema_version": 1, "adventure_id": ADVENTURE_ID, "version": "1.0.0",
            "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
            "recommended_world_id": WORLD_ID,
            "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
            "default_locale": "zh-CN", "supported_locales": ["zh-CN"],
            "reference_policy": "adventure-local",
        },
        "adventure.json": {
            "schema_version": 1, "kind": "adventure", "id": PACKAGE_ID,
            "source_ref": "diceframe-test:reveal-quest", "recommended_world_id": WORLD_ID,
            "automation_level": "guided", **_graph(),
        },
        "locales/zh-CN/adventure.json": {
            "locale_schema_version": 1, "locale": "zh-CN",
            "target": {"kind": "adventure", "id": PACKAGE_ID},
            "fields": {"name": "手牌冒险", "summary": "T06 测试"},
        },
        "locales/zh-CN/handout.json": {
            "locale_schema_version": 1, "locale": "zh-CN",
            "target": {"kind": "handout", "id": "private_note"},
            "fields": {"name": "私信（译）"},
        },
    }
    for entity_id, doc in handouts.items():
        files[f"content/handout/{entity_id}.json"] = doc
    for rel, data in files.items():
        target = package / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    image_path = package / "assets/handouts/ledger.png"
    image_path.parent.mkdir(parents=True, exist_ok=True)
    image_path.write_bytes(PNG_BYTES)
    (tmp_path / "outside.png").write_bytes(b"outside-secret")
    loader = AdventureBundleLoader(root)
    return loader, loader.load(PACKAGE_ID, "zh-CN")


def _setup(tmp_path):
    loader, bundle = _install_package(tmp_path)
    resolution = AdventureResolution(bundle, "plugin", "reveal-pack")
    runtime_deps = adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda _instance: resolution,
        materialize_world_seed=lambda _inst, _bundle: {},
    )
    instance = GameInstance(
        game_key=("web", "reveal-game", "bot"), world_id=WORLD_ID,
        rule_id="dnd2024_srd", language="zh-CN", gm_uid=GM_UID,
        players={P1: {}, P2: {}},
    )
    assert instance.bind_adventure(resolution.binding(WORLD_ID)) is True
    adventure_runtime.initialize_adventure_run(runtime_deps, instance)
    apply_world_ops(instance, [{
        "op": "set_fact", "key": "secret.location",
        "value": "北门地窖", "visibility": "gm",
    }])
    registry = AdventureSourceRegistry()
    registry.register(
        AdventureSource("plugin", "reveal-pack", AdventureBundleLoader(loader.adventures_dir))
    )
    resolver = AdventureResolver(registry)
    adv_deps = adventures.AdventureDependencies(
        adventure_loader=loader,
        list_instances=lambda: [instance],
        load_rule_by_id=lambda *a, **k: None,
        ruleset_registry=None,  # type: ignore[arg-type]
        default_runtime_requirement=lambda: {},
        adventure_resolver=resolver,
    )
    return loader, resolution, runtime_deps, instance, adv_deps


def _projection_for(adv_deps, instance, uid: str, *, is_gm: bool) -> dict:
    result = adventures.game_adventure_projection(
        adv_deps, instance,
        viewer_is_gm=is_gm, viewer_uid=uid,
        game_key=PUBLIC_GAME_KEY,
    )
    assert result["ok"] is True and result["adventure"]["available"] is True
    return result["adventure"]


# ---- 1. Outcome declaration contract ----------------------------------------


def test_reveal_outcome_validation_is_closed_and_rule_neutral() -> None:
    assert validate_outcome({
        "type": "reveal", "kind": "handout", "ref": "handout:ledger",
    }) == {
        "type": "reveal", "kind": "handout", "ref": "handout:ledger", "audience": "party",
    }
    deduped = validate_outcome({
        "type": "reveal", "kind": "handout", "ref": "handout:ledger",
        "audience": ["p2", "p1", "p2"],
    })
    assert deduped["audience"] == ["p1", "p2"]

    invalid = [
        {"type": "reveal", "kind": "handout", "ref": "handout:a", "extra": 1},
        {"type": "reveal", "kind": "spell", "ref": "spell:fireball"},
        {"type": "reveal", "kind": "handout", "ref": "npc:bob"},
        {"type": "reveal", "kind": "handout", "ref": "handout:bad ref"},
        {"type": "reveal", "kind": "fact", "ref": "bad key with space"},
        {"type": "reveal", "kind": "fact", "ref": ""},
        {"type": "reveal", "kind": "fact", "ref": "ok.key", "audience": []},
        {"type": "reveal", "kind": "fact", "ref": "ok.key", "audience": ["p1"]},
        {"type": "reveal", "kind": "fact", "ref": "ok.key", "audience": ["p1", 2]},
        {"type": "reveal", "kind": "fact", "ref": "ok.key", "audience": [" padded"]},
        {"type": "reveal", "kind": "fact", "ref": "ok.key", "audience": None},
        {
            "type": "reveal", "kind": "fact", "ref": "ok.key",
            "audience": [f"u{i}" for i in range(17)],
        },
    ]
    for raw in invalid:
        with pytest.raises(OutcomeError):
            validate_outcome(raw)

    intents = outcomes_to_intents(
        [{"type": "reveal", "kind": "fact", "ref": "ok.key"}],
        default_source="",
    )
    assert intents["world_ops"] == [] and intents["reward_intents"] == []
    assert intents["reveal_intents"] == [
        {"kind": "fact", "ref": "ok.key", "audience": "party"}
    ]

    graph = validate_graph_v2({
        "id": "g", "format": "diceframe:adventure-graph-v2",
        "start_node_ids": ["n1"],
        "nodes": [{
            "id": "n1", "type": "scene", "visibility": "public",
            "transitions": [], "on_complete": [
                {"type": "reveal", "kind": "handout", "ref": "handout:ledger"},
            ],
        }],
        "objectives": [], "milestones": [], "chapters": [],
    })
    player_nodes = project_graph_v2(graph, viewer_is_gm=False)["nodes"]
    assert "on_complete" not in player_nodes[0]
    gm_nodes = project_graph_v2(graph, viewer_is_gm=True)["nodes"]
    assert gm_nodes[0]["on_complete"][0]["type"] == "reveal"


def test_handout_locale_overlay_and_visibility_predicate(tmp_path) -> None:
    _loader, bundle = _install_package(tmp_path)
    note = bundle.entities["handout"]["private_note"]
    assert note["name"] == "私信（译）"
    assert note["description"] == "只有受赠席位能读。"
    target = dict(note)
    _merge_locale(target, {"description": "新描述"}, "handout")
    assert target["description"] == "新描述"
    with pytest.raises(AdventureBundleError):
        _merge_locale(target, {"image": "assets/handouts/other.png"}, "handout")

    record = {"party": False, "uids": [P2]}
    assert reveal_visible_to(record, is_gm=True, uid="") is True
    assert reveal_visible_to(record, is_gm=False, uid=P2) is True
    assert reveal_visible_to(record, is_gm=False, uid=P1) is False
    assert reveal_visible_to(record, is_gm=False, uid="") is False
    assert reveal_visible_to(None, is_gm=False, uid=P2) is False


# ---- 2. Runtime execution, audience merge and seat projection ---------------


def test_handout_and_fact_reveal_idempotent_merge_and_seat_projection(tmp_path) -> None:
    _loader, _bundle, deps, instance, adv_deps = _setup(tmp_path)
    for uid, is_gm in ((GM_UID, True), (P1, False), (P2, False)):
        assert _projection_for(adv_deps, instance, uid, is_gm=is_gm)["reveals"] == []

    non_gm_world = project_visible_state(instance, viewer_uid=P1, viewer_is_gm=False)
    assert "secret.location" not in non_gm_world.get("facts", {})

    adventure_runtime.complete_adventure_node(deps, instance, "gate")
    gm_cards = _projection_for(adv_deps, instance, GM_UID, is_gm=True)["reveals"]
    p2_cards = _projection_for(adv_deps, instance, P2, is_gm=False)["reveals"]
    p1_cards = _projection_for(adv_deps, instance, P1, is_gm=False)["reveals"]
    assert len(gm_cards) == len(p2_cards) == 1 and p1_cards == []
    assert gm_cards[0]["audience"] == [P2]
    assert "audience" not in p2_cards[0]
    assert p2_cards[0]["name"] == "血字账页"
    assert p2_cards[0]["image_url"].startswith("/api/games/crypt-game/adventure-reveals/image")
    assert world_facts(instance.world_state)["secret.location"]["visibility"] == "public"
    public_world = project_visible_state(instance, viewer_uid=P1, viewer_is_gm=False)
    assert public_world["facts"]["secret.location"]["value"] == "北门地窖"

    # Second reveal to party widens audience monotonically into one shared card.
    adventure_runtime.complete_adventure_node(deps, instance, "hall")
    p1_cards = _projection_for(adv_deps, instance, P1, is_gm=False)["reveals"]
    assert {card["ref"] for card in p1_cards} == {"handout:ledger", "handout:private_note"}
    reveals_map = adventure_runtime_state.progress(instance)["reveals"]
    assert len(reveals_map) == 3
    ledger_record = reveals_map["handout:ledger"]
    assert ledger_record["party"] is True and ledger_record["uids"] == []
    assert ledger_record["source_node_id"] == "gate"


def test_record_reveal_pure_merge_is_idempotent() -> None:
    reveals: dict = {}
    intent = {"kind": "handout", "ref": "handout:a", "audience": [P2, P1]}
    assert record_reveal(reveals, intent, round_number=2, node_id="n1", source_ref="s") is True
    first = deepcopy(reveals)
    assert record_reveal(reveals, intent, round_number=9, node_id="n2", source_ref="s") is False
    assert reveals == first and first["handout:a"]["revealed_round"] == 2
    # Widening to party absorbs uids; a later uid-only reveal cannot narrow it.
    party_intent = {"kind": "handout", "ref": "handout:a", "audience": "party"}
    assert record_reveal(reveals, party_intent, round_number=3, node_id="n3", source_ref="s") is True
    assert record_reveal(reveals, intent, round_number=4, node_id="n4", source_ref="s") is False
    assert reveals["handout:a"]["party"] is True and reveals["handout:a"]["uids"] == []


# ---- 3. Real HTTP projection and image authorization ------------------------


@web.middleware
async def _identity(request: web.Request, handler):
    request["user_id"] = request.headers.get("X-Test-User", "")
    request["owner_authenticated"] = False
    request["player_preview"] = False
    return await handler(request)


class _Api:
    def __init__(self, instance, adv_deps) -> None:
        self.instance = instance
        self.adv_deps = adv_deps

    def get_game_instance(self, game_key: str):
        return self.instance

    def game_adventure_projection(self, game_key, *, viewer_is_gm, viewer_uid):
        return adventures.game_adventure_projection(
            self.adv_deps, self.instance,
            viewer_is_gm=viewer_is_gm, viewer_uid=viewer_uid, game_key=game_key,
        )

    def game_adventure_reveal_image(self, game_key, viewer, ref):
        return adventures.game_reveal_image(
            self.adv_deps, self.instance,
            viewer_is_gm=viewer.is_gm, viewer_uid=viewer.uid,
            viewer_is_member=viewer.is_member, ref=ref,
        )


@pytest.mark.asyncio
async def test_http_player_projection_and_image_visibility_by_seat(tmp_path) -> None:
    _loader, _bundle, deps, instance, adv_deps = _setup(tmp_path)
    adventure_runtime.complete_adventure_node(deps, instance, "gate")

    app = web.Application(middlewares=[_identity])
    app["api"] = _Api(instance, adv_deps)
    app.router.add_get("/api/games/{game_key}/adventure", api_game_adventure_projection)
    app.router.add_get(
        "/api/games/{game_key}/adventure-reveals/image", api_game_adventure_reveal_image,
    )
    gm = {"X-Test-User": GM_UID}
    seat1 = {"X-Test-User": P1}
    seat2 = {"X-Test-User": P2}
    outsider = {"X-Test-User": "stranger"}

    async with TestClient(TestServer(app)) as client:
        p2_view = await (await client.get(
            f"/api/games/{PUBLIC_GAME_KEY}/adventure", headers=seat2,
        )).json()
        p2_cards = p2_view["adventure"]["reveals"]
        assert len(p2_cards) == 1
        assert "audience" not in p2_cards[0]
        p2_image_url = p2_cards[0]["image_url"]

        p1_view = await (await client.get(
            f"/api/games/{PUBLIC_GAME_KEY}/adventure", headers=seat1,
        )).json()
        assert p1_view["adventure"]["reveals"] == []
        gm_view = await (await client.get(
            f"/api/games/{PUBLIC_GAME_KEY}/adventure", headers=gm,
        )).json()
        assert gm_view["adventure"]["reveals"][0]["audience"] == [P2]

        ok_img = await client.get(p2_image_url, headers=seat2)
        assert ok_img.status == 200
        assert await ok_img.read() == PNG_BYTES
        gm_img = await client.get(p2_image_url, headers=gm)
        assert gm_img.status == 200 and await gm_img.read() == PNG_BYTES

        # Seat not in audience, outsider and anonymous all get the same 404.
        for headers in (seat1, outsider, {}):
            resp = await client.get(p2_image_url, headers=headers)
            assert resp.status == 404
        # Other seats cannot read the private card via projection either.
        unauth = await client.get(
            f"/api/games/{PUBLIC_GAME_KEY}/adventure-reveals/image?ref=handout:private_note",
            headers=seat2,
        )
        assert unauth.status == 404

        # Once widened to party via hall completion, seat1 can also fetch the image.
        adventure_runtime.complete_adventure_node(deps, instance, "hall")
        now_allowed = await client.get(p2_image_url, headers=seat1)
        assert now_allowed.status == 200 and await now_allowed.read() == PNG_BYTES
        # private_note was revealed only to p1: seat2 still gets 404.
        note_url = "/api/games/crypt-game/adventure-reveals/image?ref=handout%3Aprivate_note"
        assert (await client.get(note_url, headers=seat1)).status == 404  # no image on note
        note_proj = await (await client.get(
            f"/api/games/{PUBLIC_GAME_KEY}/adventure", headers=seat1,
        )).json()
        note_cards = [c for c in note_proj["adventure"]["reveals"] if c["ref"] == "handout:private_note"]
        assert len(note_cards) == 1 and note_cards[0]["image_url"] == ""


# ---- 4. Fail closed, transaction rollback, save failure and replay ----------


@pytest.mark.parametrize(
    "node_id",
    ["missing_handout_node", "missing_fact_node", "bad_image_node"],
)
def test_invalid_reveal_target_fails_closed_and_rolls_back_everything(tmp_path, node_id) -> None:
    _loader, _bundle, deps, instance, _adv_deps = _setup(tmp_path)
    progress = adventure_runtime_state.progress(instance)
    progress["active_nodes"] = [node_id]
    before_progress = deepcopy(progress)
    before_world = deepcopy(instance.world_state)
    with pytest.raises(OutcomeError):
        adventure_runtime.complete_adventure_node(deps, instance, node_id)
    assert adventure_runtime_state.progress(instance) == before_progress
    assert "reveals" not in adventure_runtime_state.progress(instance)
    assert instance.world_state == before_world
    assert "should.not.exist" not in world_facts(instance.world_state)


def test_corrupt_reveals_slot_and_traversal_record_fail_closed(tmp_path) -> None:
    _loader, _bundle, deps, instance, adv_deps = _setup(tmp_path)
    progress = adventure_runtime_state.progress(instance)
    progress["reveals"] = ["not", "a", "dict"]
    before_progress = deepcopy(progress)
    before_world = deepcopy(instance.world_state)
    with pytest.raises(Exception):
        adventure_runtime.complete_adventure_node(deps, instance, "gate")
    assert adventure_runtime_state.progress(instance) == before_progress
    assert instance.world_state == before_world

    # Even if a hand-crafted record points to evil_image, image serving refuses.
    clean_progress = deepcopy(before_progress)
    clean_progress["reveals"] = {
        "handout:evil_image": {
            "kind": "handout", "ref": "handout:evil_image", "party": True,
            "uids": [], "revealed_round": 1, "source_node_id": "x", "source_ref": "s",
        }
    }
    adventure_runtime_state.replace_progress(instance, clean_progress)
    assert adventures.game_reveal_image(
        adv_deps, instance, viewer_is_gm=False, viewer_uid=P1,
        viewer_is_member=True, ref="handout:evil_image",
    ) is None


@pytest.mark.asyncio
async def test_command_save_failure_rolls_back_reveals_and_world_fact(tmp_path) -> None:
    _loader, _bundle, deps, instance, _adv_deps = _setup(tmp_path)
    progress_before = deepcopy(adventure_runtime_state.progress(instance))
    world_before = deepcopy(instance.world_state)

    async def failing_save(_instance):
        raise RuntimeError("disk full")

    async def _async_none():
        return None

    callback_deps = adventure_commands.AdventureCommandDependencies(
        save=failing_save,
        complete=lambda inst, node_id, *a, **kw: adventure_runtime.complete_adventure_node(
            deps, inst, node_id,
        ),
        request_choice=None,
        admission=lambda: None,
        binding=_async_none,
        get_instance=lambda _k: instance,
    )
    outcome = await adventure_commands.execute(
        callback_deps, instance,
        {"type": "adventure.node.complete", "node_id": "gate"},
        GM_UID, is_gm=True,
    )
    assert outcome["ok"] is False
    assert adventure_runtime_state.progress(instance) == progress_before
    assert instance.world_state == world_before
    assert world_facts(instance.world_state)["secret.location"]["visibility"] == "gm"


def test_mid_transaction_failure_after_reveal_rolls_back_slot(tmp_path) -> None:
    from dataclasses import replace

    from src.content_modules.adapters.foundry_scene import scene_entity

    _loader, resolution, _deps, instance, _adv_deps = _setup(tmp_path)
    bundle = resolution.bundle
    broken_scene = scene_entity(
        {
            "schema_version": 1, "kind": "scene", "canonical_id": "broken_tpl",
            "placeables": {
                "tokens": {
                    "bad_tok": {
                        "schema_version": 1, "kind": "token",
                        "canonical_id": "invalid token id!",
                        "position": {"x": 1, "y": 2},
                    }
                }
            },
        },
        entity_id="broken_tpl", source_ref="diceframe-test:broken", name="坏图",
    )
    entities = {k: dict(v) for k, v in bundle.entities.items()}
    adv_map = {k: deepcopy(v) for k, v in (entities.get("adventure") or {}).items()}
    for raw_adventure in adv_map.values():
        for node in raw_adventure["nodes"]:
            if node["id"] == "hall":
                node["scene_ref"] = "scene:broken_tpl"
    entities["adventure"] = adv_map
    entities["scene"] = {"broken_tpl": broken_scene}
    broken_bundle = replace(bundle, entities=entities)
    broken_res = AdventureResolution(broken_bundle, "plugin", "reveal-pack")
    fail_deps = adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda _inst: broken_res,
        materialize_world_seed=lambda _i, _b: {},
    )
    progress_before = deepcopy(adventure_runtime_state.progress(instance))
    world_before = deepcopy(instance.world_state)
    with pytest.raises(ValueError):
        adventure_runtime.complete_adventure_node(fail_deps, instance, "gate")
    assert adventure_runtime_state.progress(instance) == progress_before
    assert instance.world_state == world_before
    assert world_facts(instance.world_state)["secret.location"]["visibility"] == "gm"


def test_swipe_replay_and_save_reload_restore_reveals(tmp_path) -> None:
    _loader, _bundle, deps, instance, adv_deps = _setup(tmp_path)
    pre_progress = deepcopy(adventure_runtime_state.progress(instance))
    adventure_runtime.complete_adventure_node(deps, instance, "gate")
    assert adventure_runtime_state.progress(instance)["reveals"]

    # Save/reload round trip preserves reveal records and audience projection.
    restored = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
    assert adventure_runtime_state.progress(restored)["reveals"] == (
        adventure_runtime_state.progress(instance)["reveals"]
    )
    assert len(project_handout_via_instance(restored, adv_deps, P2)) == 1

    # Swipe back to the log entry's pre-round progress snapshot drops the reveal.
    entry = {"pre_adventure_progress": pre_progress}
    module_hooks.run(
        module_hooks.ROUND_REWIND_RESTORE, instance, entry, 1,
        module_hooks.REWIND_SOURCE_SWIPE,
    )
    assert "reveals" not in adventure_runtime_state.progress(instance)
    assert _projection_for(adv_deps, instance, P2, is_gm=False)["reveals"] == []
    # Note: swipe hook restores progress only (mirroring world fact is world authority's job).


def project_handout_via_instance(instance, adv_deps, uid: str) -> list:
    return _projection_for(adv_deps, instance, uid, is_gm=False)["reveals"]
