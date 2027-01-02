"""C05 regression: per-game runtime catalog isolation for post-creation rules.

Two explicit games A (background/subclass/species/L5b patch packs) and B (its own
pack) plus an enabled global-scope pack that NEITHER game selected.  Drives real
WebAPI / PluginHost / GameRegistry / Dnd2024Runtime consumers:
live advancement preview/apply, HTTP direct routes + run_write_admission,
content_catalog and module sources, rest duration clock advance, rest/ritual
options, profile and GM adjustment projection, library card adoption, fail
closed on disabled/missing/tampered packages and protected_invalid records,
hot refresh and cold restart.
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager, nullcontext
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

import src.engine.modules.content_pack_lock as lock_mod
import src.engine.modules.module_selection as sel_mod
from src.commands.game_handler import GameHandler
from src.engine.game_instance import GameRegistry
from src.engine.module_state import ModuleStateError
from src.engine.world_state import clock_to_minutes, world_clock
from src.lorebook.matcher import KeywordMatcher
from src.lorebook.store import LorebookStore
from src.plugin_host.availability_scope import (
    AVAILABILITY_EXPLICIT_GAMES_ONLY,
    AVAILABILITY_GLOBAL,
)
from src.plugin_host.host import PluginHost
from src.rulesets.dnd2024 import advancement_access
from src.rulesets.dnd2024.content.catalog import core_catalog_sources
from src.rulesets.builtin import build_default_ruleset_registry
from src.webui.api import WebAPI
from src.webui.run_write_admission import run_write_admission
from src.webui.routes.games import register_games
from src.webui.services.modules import ModuleInUse
from src.webui.services import (
    character_cards,
    content_pack_lock as lock_svc,
    ruleset_advancement,
    ruleset_characters,
    ruleset_workbench,
)
from tests.test_module_install_hardening import _zip_payload
from tests.test_webui_create_flow import FakeLLMClient, _write_world

RT_ID = "core:dnd2024"
ENV_GATE = "DICEFRAME_MODULE_SELECTION_CREATE"
SUB_PID = "pack-c05-sub"
OTHER_PID = "pack-c05-other"
GLOBAL_PID = "pack-c05-global"
PATCH_PID = "pack-c05-patch"
LATE_GLOBAL_PID = "pack-c05-late-global"

SUBCLASS_A = "subclass:c05_nightblade"
SUBCLASS_GLOBAL = "subclass:c05_global_sub"
FIGHTER_REF = {"source": "core:srd", "kind": "class", "id": "fighter"}


def _monster(mid: str, hp: int, label: str) -> dict[str, Any]:
    return {
        "kind": "monster", "profile_id": mid, "name": mid,
        "source_ref": label, "hp": hp, "armor_class": 12,
        "speed": 30, "speeds": {"walk": 30}, "cr": "1/4", "size": "small",
        "abilities": {"str": 10, "dex": 12, "con": 10, "int": 3, "wis": 12, "cha": 5},
        "attacks": [{"id": "bite", "name": "Bite", "damage": "1d4", "attack_bonus": 3}],
    }


def _subclass(sub_id: str, feat_local: str, name: str) -> list[dict[str, Any]]:
    return [
        {
            "kind": "subclass", "subclass_id": sub_id,
            "class_ref": deepcopy(FIGHTER_REF), "name": name,
            "description": f"{name} synthetic subclass.",
            "feature_ids_by_level": {"3": [feat_local]},
        },
        {
            "kind": "class_feature", "prototype_id": f"{feat_local}_proto",
            "local_id": feat_local, "class_ref": deepcopy(FIGHTER_REF),
            "name": f"{name} Strike", "minimum_level": 3,
            "summary": f"{name} synthetic summary.",
        },
    ]


def _bg(bg_id: str, name: str, feat: str = "feat:alert") -> dict[str, Any]:
    return {
        "kind": "background", "id": bg_id, "name": name,
        "ability_refs": ["ability:str"],
        "skill_refs": ["skill:arcana", "skill:insight"],
        "feat_ref": feat,
    }


def _catalog_pack(
    pid: str, growth: list[dict[str, Any]], monsters: list[dict[str, Any]],
    *, version: str = "1.0.0",
) -> dict[str, bytes]:
    manifest = {
        "schema_version": 1, "id": pid, "name": pid, "version": version,
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        "packs/dnd2024/growth.json": json.dumps(growth).encode("utf-8"),
        "packs/dnd2024/monsters.json": json.dumps(monsters).encode("utf-8"),
    }


def _patch_pack(pid: str, hp: int, *, version: str = "1.0.0") -> dict[str, bytes]:
    manifest = {
        "schema_version": 1, "id": pid, "name": pid, "version": version,
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "declared_contributions": [{
            "kind": "definition_patch", "contribution_id": "c05_hp_patch",
            "target": {"scope": "ruleset", "runtime_id": RT_ID, "minimum_runtime_version": 1},
            "patches": [{
                "patch_id": pid.replace("-", "_") + "_baboon_hp",
                "target_ref": {"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "baboon"},
                "operations": [{"op": "set", "field": "hp", "value": hp}],
                "expected": {"schema_version": 1},
            }],
        }],
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
    }


def _sub_pack_files() -> dict[str, bytes]:
    label = f"module:{SUB_PID}"
    growth = [
        _bg("c05_a_bg", "Harbor C05"),
        *_subclass("c05_nightblade", "c05_night_strike", "Nightblade C05"),
        {
            "kind": "species", "id": "c05_trancefolk", "name": "Trancefolk C05",
            "speed": 30, "size_options": ["medium"], "senses": {"darkvision": 60},
            "traits": [{"id": "c05_trance", "source_ref": label, "automation_level": "guided"}],
            "trait_rules": [{
                "id": "c05_trance_rule", "trait_id": "c05_trance", "trigger": "passive",
                "effects": [{"kind": "rest_duration", "rest": "long", "minutes": 200}],
            }],
        },
    ]
    return _catalog_pack(SUB_PID, growth, [_monster("c05_wolf_a", 31, label)])


def _other_pack_files(*, version: str = "1.0.0", extra_monster: bool = False) -> dict[str, bytes]:
    label = f"module:{OTHER_PID}"
    monsters = [_monster("c05_wolf_b", 32, label)]
    if extra_monster:
        monsters.append(_monster("c05_wolf_b_hot", 45, label))
    return _catalog_pack(
        OTHER_PID, [_bg("c05_b_bg", "Woodland C05", "feat:lucky")], monsters, version=version,
    )


def _global_pack_files() -> dict[str, bytes]:
    label = f"module:{GLOBAL_PID}"
    return _catalog_pack(
        GLOBAL_PID,
        _subclass("c05_global_sub", "c05_global_strike", "Global Sword C05"),
        [_monster("c05_global_monster", 53, label)],
    )


def _late_global_pack_files() -> dict[str, bytes]:
    label = f"module:{LATE_GLOBAL_PID}"
    return _catalog_pack(
        LATE_GLOBAL_PID, [], [_monster("c05_new_global_monster", 61, label)],
    )


def _build_api_stack(data_dir: Path, worlds_dir: Path, rules_dir: Path, prompts_dir: Path) -> SimpleNamespace:
    data_dir.mkdir(parents=True, exist_ok=True)
    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    lorebook.open()
    host = PluginHost(plugins_dir=data_dir / "plugin-packages", data_dir=data_dir / "plugins")
    llm = FakeLLMClient()
    handler = GameHandler(
        registry=registry, llm_client=llm, lorebook_matcher=KeywordMatcher(),
        lorebook_store=lorebook, memory_store=None, prompts_dir=prompts_dir,
        rules_dir=rules_dir, worlds_dir=worlds_dir,
    )
    api = WebAPI(
        registry=registry, lorebook=lorebook, memory=None, rules_dir=rules_dir,
        handler=handler, llm_client=llm, worlds_dir=worlds_dir,
        adventures_dir=data_dir / "adventures", plugin_host=host,
        ruleset_registry=build_default_ruleset_registry(),
        config_state={}, save_config=lambda: None,
    )
    api.attach_package_hooks(host)
    return SimpleNamespace(
        api=api, host=host, lorebook=lorebook, registry=registry,
        worlds_dir=worlds_dir, data_dir=data_dir, tmp_path=data_dir.parent,
    )


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: Any):
    data_dir = tmp_path / "data"
    worlds_dir = tmp_path / "worlds"
    prompts_dir = tmp_path / "prompts"
    rules_dir = tmp_path / "rules"
    for directory in (data_dir, worlds_dir, prompts_dir, rules_dir):
        directory.mkdir(parents=True, exist_ok=True)
    (prompts_dir / "gm_system_zh.md").write_text("You are the GM.", encoding="utf-8")
    (rules_dir / "dnd2024_srd.json").write_text(json.dumps({
        "rule_id": "dnd2024_srd", "rule_name": "DND SRD",
        "runtime": {"id": RT_ID, "minimum_version": 1}, "dice_system": "d20",
    }), encoding="utf-8")
    _write_world(worlds_dir, "template_world", default_rule="dnd2024_srd")

    saved_providers = (
        lock_mod._inventory_provider,
        lock_mod._environment_drift_provider,
        lock_mod._selection_guard,
    )
    monkeypatch.setenv(ENV_GATE, "1")
    lock_svc.clear_digest_cache()
    ns = _build_api_stack(data_dir, worlds_dir, rules_dir, prompts_dir)
    ns.worlds_dir = worlds_dir
    ns.rules_dir = rules_dir
    ns.prompts_dir = prompts_dir
    ns.closed = False

    def close_lore() -> None:
        if not ns.closed:
            ns.closed = True
            try:
                ns.lorebook.close()
            except Exception:
                pass

    ns.close_lore = close_lore
    try:
        yield ns
    finally:
        close_lore()
        lock_mod._inventory_provider, lock_mod._environment_drift_provider, lock_mod._selection_guard = saved_providers
        lock_svc.clear_digest_cache()


async def _install_pack(env: Any, pid: str, files: dict[str, bytes], *, scope: str, overwrite: bool = False) -> None:
    api = env.api
    payload = _zip_payload(files, pid)
    pv = api.preview_module_import(payload)
    assert pv["blockers"] == [], (pid, pv["blockers"])
    res = await api.import_module(payload, overwrite=True) if overwrite else await api.import_module(payload)
    assert res.get("ok", True) is not False, (pid, res)
    en = await api.update_plugin_config(pid, {"enabled": True})
    assert en.get("ok") is True, en
    sc = api.set_plugin_availability_scope(pid, scope)
    assert sc.get("ok") is True, sc


async def _install_base_packs(env: Any) -> None:
    await _install_pack(env, SUB_PID, _sub_pack_files(), scope=AVAILABILITY_EXPLICIT_GAMES_ONLY)
    await _install_pack(env, OTHER_PID, _other_pack_files(), scope=AVAILABILITY_EXPLICIT_GAMES_ONLY)
    await _install_pack(env, GLOBAL_PID, _global_pack_files(), scope=AVAILABILITY_GLOBAL)
    await _install_pack(env, PATCH_PID, _patch_pack(PATCH_PID, 88), scope=AVAILABILITY_EXPLICIT_GAMES_ONLY)
    lock_svc.clear_digest_cache()


def _sel(requested: list[str]) -> dict[str, Any]:
    return {"schema_version": 1, "requested": requested}


def _preset_draft(name: str) -> dict[str, Any]:
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime

    rt = Dnd2024Runtime()
    choices = rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    return {**deepcopy(preset["draft"]), "locale": "en", "name": name}


def _build_card_for(env: Any, requested: list[str], overrides: dict[str, Any], name: str) -> dict[str, Any]:
    api = env.api
    opened = api.open_builder_context({
        "owner_uid": "gm1", "rule_id": "dnd2024_srd", "language": "en",
        "module_selection": _sel(requested),
    })
    assert opened.get("ok") is True, opened
    draft = {**_preset_draft(name), **overrides, "context_id": opened["context_id"]}
    fin = api.ruleset_builder_finalize("dnd2024_srd", draft, "en", owner_uid="gm1")
    assert fin.get("character"), fin
    return fin["character"]


def _preview(env: Any, requested: list[str]) -> dict[str, Any]:
    res = env.api.game_creation_preview({
        "rule_id": "dnd2024_srd", "language": "en", "world_id": "template_world",
        "module_selection": _sel(requested), "viewer_is_gm": True,
    })
    assert res.get("ok") is True, res
    return res


_REQ_SEQ = 0


async def _create_explicit(env: Any, requested: list[str], card: dict[str, Any], tag: str) -> tuple[str, Any, str]:
    global _REQ_SEQ
    _REQ_SEQ += 1
    rev = _preview(env, requested)["selection_revision"]
    res = await env.api.create_game(
        "template_world", rule_id="dnd2024_srd", players=[card], language="en",
        solo=True, gm_uid="gm1", module_selection=_sel(requested),
        selection_revision=rev, creation_request_id=f"req-c05-{tag}-{_REQ_SEQ}",
    )
    assert res.get("ok") is True, res
    gk = str(res["game_key"])
    inst = env.registry.get(env.api._parse_key(gk))
    assert inst is not None
    uid = next(iter(inst.players))
    return gk, inst, uid


async def _create_pair(env: Any, *, tag: str = "pair") -> dict[str, Any]:
    await _install_base_packs(env)
    a_roots = [SUB_PID, PATCH_PID]
    b_roots = [OTHER_PID]
    card_a = _build_card_for(env, a_roots, {
        "background_ref": "background:c05_a_bg",
        "species_ref": "species:c05_trancefolk",
        "species_skill_refs": [], "species_feat_refs": [], "species_size": "medium",
    }, "AlphaC05")
    card_b = _build_card_for(env, b_roots, {
        "background_ref": "background:c05_b_bg",
    }, "BetaC05")
    gk_a, inst_a, uid_a = await _create_explicit(env, a_roots, card_a, f"{tag}-a")
    gk_b, inst_b, uid_b = await _create_explicit(env, b_roots, card_b, f"{tag}-b")
    assert sel_mod.inspect_selection(inst_a)["mode"] == sel_mod.MODE_EXPLICIT
    assert sel_mod.inspect_selection(inst_b)["mode"] == sel_mod.MODE_EXPLICIT
    assert inst_a.run_writable() and inst_b.run_writable()

    # Legacy control save (no explicit selection): keeps global scope behavior.
    legacy_rt = env.api._ruleset_registry.get(RT_ID)
    lchoices = legacy_rt.builder_choices(None, {"locale": "en"})
    lpreset = next(x for x in lchoices["quick_presets"] if x["id"] == "stalwart_guardian")
    lcard = legacy_rt.finalize_character(None, {**lpreset["draft"], "locale": "en", "name": "LegacyC05"})
    lres = await env.api.create_game("template_world", rule_id="dnd2024_srd", solo=True, players=[lcard])
    assert lres.get("ok") is True, lres
    gk_l = str(lres["game_key"])
    inst_l = env.registry.get(env.api._parse_key(gk_l))
    uid_l = next(iter(inst_l.players))
    return {
        "gk_a": gk_a, "inst_a": inst_a, "uid_a": uid_a,
        "gk_b": gk_b, "inst_b": inst_b, "uid_b": uid_b,
        "gk_l": gk_l, "inst_l": inst_l, "uid_l": uid_l,
        "runtime": env.api._ruleset_registry.get(RT_ID),
    }


def _choices_ready(preview_advancement: dict[str, Any], extra: dict[str, Any] | None = None) -> dict[str, Any]:
    choices: dict[str, Any] = {"hp_method": "fixed", **(extra or {})}
    for req in preview_advancement.get("requirements") or []:
        if not req.get("required") or req.get("id") in choices:
            continue
        options = req.get("options") or []
        if req.get("kind") == "single" and options:
            choices[str(req["id"])] = options[0]["value"]
    return choices


def _subclass_options(sheet_or_adv: dict[str, Any]) -> list[str]:
    adv = sheet_or_adv.get("advancement", sheet_or_adv)
    req = next(row for row in adv.get("requirements") or [] if row["id"] == "subclass_ref")
    return [str(opt["value"]) for opt in req["options"]]


async def _apply_next(env: Any, pair: dict[str, Any], side: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    gk, inst, uid = pair[f"gk_{side}"], pair[f"inst_{side}"], pair[f"uid_{side}"]
    advancement_access.grant(inst, uid, source="gm")
    deps = env.api._live_advancement_dependencies
    pre = ruleset_advancement.preview_live(deps, gk, uid, {"choices": {"hp_method": "fixed"}})
    assert pre.get("ok") is True, pre
    choices = _choices_ready(pre["advancement"], extra)
    return await ruleset_advancement.apply_live(deps, gk, uid, {
        "choices": choices,
        "expected_revision": int(inst.get_character_sheet(uid).get("ruleset_revision", 0) or 0),
        "operation_id": f"c05-{side}-{len(choices)}-{int(inst.get_character_sheet(uid).get('ruleset_revision', 0) or 0)}",
    })


def _clock_minutes(inst: Any) -> int:
    return int(clock_to_minutes(world_clock(getattr(inst, "world_state", None))) or 0)


async def _http_client(api: Any) -> TestClient:
    @web.middleware
    async def identity(req: web.Request, handler: Any) -> web.Response:
        req["user_id"] = req.headers.get("X-Test-User", "")
        req["owner_authenticated"] = False
        return await handler(req)

    app = web.Application(middlewares=[identity, run_write_admission])
    app["api"] = api
    register_games(app)
    client = TestClient(TestServer(app))
    await client.start_server()
    return client


# ---------------------------------------------------------------------------
# 1. Live advancement preview / apply, interleaving, order swap, forge
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_live_advancement_isolation_interleaving_and_swapped_order(env: Any) -> None:
    pair = await _create_pair(env, tag="adv")
    deps = env.api._live_advancement_dependencies

    # Both A and B reach level 2 (pure SRD level 2 step) through live services.
    assert (await _apply_next(env, pair, "a"))["ok"] is True
    assert (await _apply_next(env, pair, "b"))["ok"] is True

    # Interleave previews A, B, B, A and again B, A for level 3.
    for order in (("a", "b", "b", "a"), ("b", "a", "a", "b")):
        previews: dict[str, list[dict[str, Any]]] = {"a": [], "b": []}
        for side in order:
            gk, uid = pair[f"gk_{side}"], pair[f"uid_{side}"]
            advancement_access.grant(pair[f"inst_{side}"], uid, source="gm")
            p = ruleset_advancement.preview_live(deps, gk, uid, {"choices": {"hp_method": "fixed"}})
            assert p.get("ok") is True, p
            previews[side].append(p)
        for p in previews["a"]:
            opts = _subclass_options(p)
            assert SUBCLASS_A in opts, opts
            assert SUBCLASS_GLOBAL not in opts, opts  # unselected global pack must not leak into A
        for p in previews["b"]:
            opts = _subclass_options(p)
            assert SUBCLASS_A not in opts, opts
            assert SUBCLASS_GLOBAL not in opts, opts

    # Switching instance display locale must not change option identities.
    pair["inst_a"].language = "zh-CN"
    pair["inst_b"].language = "zh-CN"
    try:
        advancement_access.grant(pair["inst_a"], pair["uid_a"], source="gm")
        pa = ruleset_advancement.preview_live(
            deps, pair["gk_a"], pair["uid_a"], {"choices": {"hp_method": "fixed"}},
        )
        assert SUBCLASS_A in _subclass_options(pa)
    finally:
        pair["inst_a"].language = "en"
        pair["inst_b"].language = "en"

    # A legitimately advances to level 3 choosing its explicit-only subclass.
    applied_a = await _apply_next(env, pair, "a", {"subclass_ref": SUBCLASS_A})
    assert applied_a.get("ok") is True, applied_a
    assert applied_a["character"]["ruleset_character"]["features"]["subclass_ref"] == SUBCLASS_A

    # B forges both A's explicit subclass and an unselected global pack subclass: both rejected.
    for forged in (SUBCLASS_A, SUBCLASS_GLOBAL):
        res_b = await ruleset_advancement.apply_live(
            deps, pair["gk_b"], pair["uid_b"],
            {
                "choices": {"hp_method": "fixed", "subclass_ref": forged},
                "expected_revision": int(pair["inst_b"].get_character_sheet(pair["uid_b"]).get("ruleset_revision", 0) or 0),
                "operation_id": f"forge-b-{forged.rsplit(':', 1)[-1]}",
            },
        )
        assert res_b.get("ok") is False, res_b
    sheet_b = pair["inst_b"].get_character_sheet(pair["uid_b"])
    assert int(sheet_b["ruleset_character"]["build"]["level"]) == 2

    # Legacy save keeps global behavior (sees global pack, not explicit-only pack).
    assert (await _apply_next(env, pair, "l"))["ok"] is True
    advancement_access.grant(pair["inst_l"], pair["uid_l"], source="gm")
    lpre = ruleset_advancement.preview_live(
        deps, pair["gk_l"], pair["uid_l"], {"choices": {"hp_method": "fixed"}},
    )
    lopts = _subclass_options(lpre)
    assert SUBCLASS_GLOBAL in lopts and SUBCLASS_A not in lopts, lopts


@pytest.mark.asyncio
async def test_http_direct_advancement_api_scope_permissions_and_forge(env: Any) -> None:
    pair = await _create_pair(env, tag="httpadv")
    assert (await _apply_next(env, pair, "a"))["ok"] is True
    assert (await _apply_next(env, pair, "b"))["ok"] is True
    advancement_access.grant(pair["inst_a"], pair["uid_a"], source="gm")
    advancement_access.grant(pair["inst_b"], pair["uid_b"], source="gm")

    client = await _http_client(env.api)
    try:
        url_a = f"/api/games/{pair['gk_a']}/character/{pair['uid_a']}/advancement"
        r_prev_a = await client.post(
            f"{url_a}/preview",
            json={"choices": {"hp_method": "fixed"}},
            headers={"X-Test-User": pair["uid_a"]},
        )
        body_a = await r_prev_a.json()
        assert r_prev_a.status == 200, body_a
        assert SUBCLASS_A in _subclass_options(body_a), body_a

        # Cross-user direct API call on A's seat is forbidden (solo games share seat id "gm1",
        # so use a genuinely different session user id).
        assert pair["uid_b"] != "player_b_intruder"
        r_forbidden = await client.post(
            f"{url_a}/preview",
            json={"choices": {"hp_method": "fixed"}},
            headers={"X-Test-User": "player_b_intruder"},
        )
        assert r_forbidden.status == 403

        # B forges unselected global pack subclass via direct live apply API.
        url_b_apply = f"/api/games/{pair['gk_b']}/character/{pair['uid_b']}/advancement/apply"
        r_b = await client.post(
            url_b_apply,
            json={
                "choices": {"hp_method": "fixed", "subclass_ref": SUBCLASS_GLOBAL},
                "expected_revision": int(pair["inst_b"].get_character_sheet(pair["uid_b"]).get("ruleset_revision", 0) or 0),
                "operation_id": "http-forge-b-global",
            },
            headers={"X-Test-User": pair["uid_b"]},
        )
        body_b = await r_b.json()
        assert r_b.status != 200 and body_b.get("ok") is False, (r_b.status, body_b)
        assert int(pair["inst_b"].get_character_sheet(pair["uid_b"])["ruleset_character"]["build"]["level"]) == 2
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_library_card_adoption_cannot_grant_a_background_to_b(env: Any) -> None:
    pair = await _create_pair(env, tag="card")
    # Build an explicit-only background blueprint and seed it as a stored/imported card.
    card_a = _build_card_for(env, [SUB_PID], {
        "background_ref": "background:c05_a_bg",
        "species_ref": "species:c05_trancefolk",
        "species_skill_refs": [], "species_feat_refs": [], "species_size": "medium",
    }, "CardFromA")
    row = {**character_cards.to_library_card(card_a), "id": "card_c05_bg_a"}
    deps = env.api._character_card_dependencies
    character_cards.write_library(deps, [*character_cards.read_library(deps), row])

    adopt = await env.api.adopt_ruleset_character_card(
        pair["gk_b"], pair["uid_b"], "card_c05_bg_a", gm_authority=True,
    )
    assert adopt.get("ok") is False, adopt
    assert adopt.get("error_code") == "INVALID_RULESET_CHARACTER", adopt


# ---------------------------------------------------------------------------
# 2. Content catalog chain, module sources, L5b composed core
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_content_catalog_and_sources_are_per_game_and_isolate_l5b_and_global(env: Any) -> None:
    pair = await _create_pair(env, tag="cat")
    api, rt = env.api, pair["runtime"]

    cat_a = rt.content_catalog(pair["inst_a"])
    cat_b = rt.content_catalog(pair["inst_b"])
    mons_a = cat_a.records_for("monster")
    mons_b = cat_b.records_for("monster")

    assert "c05_wolf_a" in mons_a
    assert "c05_wolf_a" not in mons_b
    assert "c05_wolf_b" in mons_b
    assert "c05_wolf_b" not in mons_a
    # Unselected global-scope pack leaks into neither game's catalog.
    assert "c05_global_monster" not in mons_a
    assert "c05_global_monster" not in mons_b

    # L5b patch selected ONLY by A patches A's core:srd baboon, never B's or legacy's.
    core_ref = {"source_kind": "core", "source_id": "srd", "kind": "monster", "id": "baboon"}
    hp_a = (cat_a.resolve_ref(core_ref, default_source="core:srd") or {}).get("hp")
    hp_b = (cat_b.resolve_ref(core_ref, default_source="core:srd") or {}).get("hp")
    srd_hp = next(
        rec["hp"] for src in core_catalog_sources() if src.label == "core:srd"
        for (kind, rid), rec in src.records.items() if kind == "monster" and rid == "baboon"
    )
    assert hp_a == 88 and hp_b == srd_hp, (hp_a, hp_b, srd_hp)

    labels_a = [label for label, _rows in api.module_content_sources(pair["inst_a"])]
    labels_b = [label for label, _rows in api.module_content_sources(pair["inst_b"])]
    assert f"module:{SUB_PID}" in labels_a and f"module:{OTHER_PID}" not in labels_a
    assert f"module:{OTHER_PID}" in labels_b and f"module:{SUB_PID}" not in labels_b
    assert f"module:{GLOBAL_PID}" not in labels_a and f"module:{GLOBAL_PID}" not in labels_b

    # Legacy instance keeps global module chain (sees global pack, not explicit-only packs).
    cat_l = rt.content_catalog(pair["inst_l"])
    mons_l = cat_l.records_for("monster")
    assert "c05_global_monster" in mons_l and "c05_wolf_a" not in mons_l
    web_cat = api.module_catalog()
    assert "c05_global_monster" in web_cat.records_for("monster")
    assert "c05_wolf_a" not in web_cat.records_for("monster")

    # Explicit instances have independent chains even after locale flip.
    pair["inst_a"].language = "zh-CN"
    pair["inst_b"].language = "zh-CN"
    try:
        assert "c05_wolf_a" in rt.content_catalog(pair["inst_a"]).records_for("monster")
        assert "c05_wolf_a" not in rt.content_catalog(pair["inst_b"]).records_for("monster")
    finally:
        pair["inst_a"].language = "en"
        pair["inst_b"].language = "en"


# ---------------------------------------------------------------------------
# 3. Rest duration / clock advance, rest & ritual options, ritual commit, projection
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rest_duration_options_ritual_and_profile_projection_use_game_bundle(env: Any, monkeypatch: Any) -> None:
    pair = await _create_pair(env, tag="rest")
    rt, inst_a, inst_b = pair["runtime"], pair["inst_a"], pair["inst_b"]

    # A's seat carries the pack species whose long-rest trait is 200 minutes.
    assert rt.rest_duration_minutes("long", inst_a.get_character_sheet(pair["uid_a"]), instance=inst_a) == 200
    assert rt.rest_duration_minutes("long", inst_b.get_character_sheet(pair["uid_b"]), instance=inst_b) == 480

    before_clock = _clock_minutes(inst_a)
    rev = int(inst_a.get_character_sheet(pair["uid_a"]).get("ruleset_revision", 0) or 0)
    rested = await env.api.ruleset_rest_resolve_live(pair["gk_a"], pair["uid_a"], {
        "rest": "long", "confirm_elapsed_time": True,
        "operation_id": "c05-long-rest-a", "expected_revision": rev,
    })
    assert rested.get("ok") is True, rested
    assert _clock_minutes(inst_a) - before_clock == 200, _clock_minutes(inst_a) - before_clock

    # Read-only rest/ritual option surfaces must read A's scoped bundle, not global.
    calls: list[Any] = []
    orig_cb = rt._content_bundle

    def spy_cb(locale: str = "", instance: Any = None) -> Any:
        calls.append(instance)
        return orig_cb(locale, instance)

    monkeypatch.setattr(rt, "_content_bundle", spy_cb)
    ro = env.api.ruleset_rest_options(pair["gk_a"], pair["uid_a"])
    assert ro.get("ok") is True, ro
    assert calls and all(c is inst_a for c in calls), calls

    calls.clear()
    rito = env.api.ruleset_ritual_options(pair["gk_a"], pair["uid_a"])
    assert rito.get("ok") is True, rito
    assert calls and all(c is inst_a for c in calls), calls

    # Timed ritual commit must pass instance to complete_ritual.
    rit_instances: list[Any] = []
    orig_complete_ritual = rt.complete_ritual

    def spy_complete(rule: Any, character: dict[str, Any], resource_id: Any = None, **kwargs: Any) -> Any:
        rit_instances.append(kwargs.get("instance"))
        return orig_complete_ritual(rule, character, resource_id, **kwargs)

    monkeypatch.setattr(rt, "complete_ritual", spy_complete)
    calls.clear()
    await env.api.ruleset_ritual_resolve_live(pair["gk_a"], pair["uid_a"], {
        "confirm_elapsed_time": True, "operation_id": "c05-ritual-a",
        "expected_revision": int(inst_a.get_character_sheet(pair["uid_a"]).get("ruleset_revision", 0) or 0),
    })
    assert rit_instances and rit_instances[-1] is inst_a, rit_instances
    monkeypatch.setattr(rt, "complete_ritual", orig_complete_ritual)

    # Give A's seat a level-3 subclass from the explicit-only pack, then update
    # profile and GM adjust: both must project against A's bundle (spy + success).
    monkeypatch.setattr(rt, "_content_bundle", orig_cb)
    adv_sheet = await _seat_level3_nightblade(env, rt, inst_a, pair["uid_a"])
    inst_a.set_character_sheet(pair["uid_a"], adv_sheet)

    calls.clear()
    monkeypatch.setattr(rt, "_content_bundle", spy_cb)
    prof = await env.api.update_ruleset_character_profile(pair["gk_a"], pair["uid_a"], {
        "profile": {"backstory": "Nightblade backstory C05"},
    })
    assert prof.get("ok") is True, prof
    assert calls and all(c is inst_a for c in calls), calls

    calls.clear()
    gm_adj = await env.api.gm_adjust_ruleset_character(
        pair["gk_a"], pair["uid_a"], {"abilities": {"str": 16}}, gm_authority=True,
    )
    assert gm_adj.get("ok") is True, gm_adj
    assert calls and all(c is inst_a for c in calls), calls


async def _seat_level3_nightblade(env: Any, rt: Any, inst: Any, uid: str) -> dict[str, Any]:
    from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine

    bundle = rt._content_bundle("en", inst)
    engine = Dnd2024AdvancementEngine(bundle)
    sheet = deepcopy(inst.get_character_sheet(uid))
    canonical = deepcopy(sheet["ruleset_character"])
    if int(canonical["build"]["level"]) < 2:
        canonical = engine.apply_next_level(canonical, {"hp_method": "fixed"})
    if int(canonical["build"]["level"]) < 3:
        canonical3 = engine.apply_next_level(canonical, {"hp_method": "fixed", "subclass_ref": SUBCLASS_A})
    else:
        canonical3 = canonical
    assert canonical3["features"]["subclass_ref"] == SUBCLASS_A
    return rt._live_projection(sheet, canonical3, bundle, instance=inst)


# ---------------------------------------------------------------------------
# 4. Seat workbench plan / repair choices scope
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workbench_seat_advancement_and_repair_scope(env: Any) -> None:
    pair = await _create_pair(env, tag="wb")
    # Bring both seats to level 2.
    assert (await _apply_next(env, pair, "a"))["ok"] is True
    assert (await _apply_next(env, pair, "b"))["ok"] is True

    api, rt = env.api, pair["runtime"]
    rule_template = api.get_rule_template("dnd2024_srd", "")["rule"]

    def wb_deps(uid: str) -> ruleset_workbench.RulesetWorkbenchDependencies:
        return ruleset_workbench.RulesetWorkbenchDependencies(
            rule_id="dnd2024_srd", rule_template=rule_template, runtime=rt,
            cards=SimpleNamespace(cards_path=env.tmp_path / "cards.json"),
            get_game_instance=lambda key: api.get_game_instance(key),
            save_game_instance=lambda inst: _noop_save(inst),
            card_library_allowed=False, session_uid=uid, owner_authenticated=False,
            can_modify=lambda s, u, gm, owner: s == u or s == gm,
            read_cards=lambda: [], write_cards=lambda rows: None,
            cards_lock=lambda: nullcontext(), language="en",
        )

    pa = ruleset_workbench.plan(wb_deps(pair["uid_a"]), {
        "mode": "advancement", "target_level": 3,
        "target": {"kind": "seat", "game_key": pair["gk_a"], "user_id": pair["uid_a"]},
        "draft": {},
    })
    pb = ruleset_workbench.plan(wb_deps(pair["uid_b"]), {
        "mode": "advancement", "target_level": 3,
        "target": {"kind": "seat", "game_key": pair["gk_b"], "user_id": pair["uid_b"]},
        "draft": {},
    })
    assert pa.get("ok") is True, pa
    assert pb.get("ok") is True, pb
    # Plan result requirements are the runtime's requirement rows.
    assert SUBCLASS_A in json.dumps(pa["result"]), pa["result"]
    assert SUBCLASS_A not in json.dumps(pb["result"]), pb["result"]
    assert SUBCLASS_GLOBAL not in json.dumps(pa["result"])

    # Missing-choice repair for a sheet missing subclass_ref resolves per game.
    sheet_missing = await _seat_level3_nightblade(env, rt, pair["inst_a"], pair["uid_a"])
    canonical_missing = deepcopy(sheet_missing["ruleset_character"])
    canonical_missing["features"].pop("subclass_ref", None)
    sheet_missing["ruleset_character"] = canonical_missing
    with _scoped_runtime_method(rt.missing_advancement_choices) as fn:
        missing_a = fn(None, sheet_missing, instance=pair["inst_a"])
        missing_b = fn(None, sheet_missing, instance=pair["inst_b"])
    ids_a = [row for row in missing_a if row.get("id") == "subclass_ref"]
    assert ids_a and "subclass:c05_nightblade" in json.dumps(ids_a), missing_a
    ids_b = [row for row in missing_b if row.get("id") == "subclass_ref"]
    assert ids_b and "subclass:c05_nightblade" not in json.dumps(ids_b), missing_b
    with _scoped_runtime_method(rt.repair_advancement) as fn:
        repaired = fn(None, sheet_missing, {"subclass_ref": SUBCLASS_A}, instance=pair["inst_a"])
    rep_canon = repaired.get("ruleset_character", repaired)
    assert rep_canon["features"]["subclass_ref"] == SUBCLASS_A


async def _noop_save(_inst: Any) -> None:
    return None


@contextmanager
def _scoped_runtime_method(runtime_method: Any) -> Any:
    """Pass instance= when supported; fail with a clear assertion during red phase."""
    import inspect

    params = inspect.signature(runtime_method).parameters
    if "instance" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        yield runtime_method
        return

    def _missing(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError(f"{runtime_method.__name__} does not support per-instance scope")

    yield _missing


# ---------------------------------------------------------------------------
# 5. Fail closed: disabled/missing selected package, no SRD fallback, forged record
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_disabled_or_missing_selected_package_never_silently_degrades_a_or_touches_b(env: Any) -> None:
    pair = await _create_pair(env, tag="disable")
    rt = pair["runtime"]

    # C07: normal disable on a pack selected by A is blocked; emergency revoke
    # still succeeds so high-risk permissions can be withdrawn immediately.
    with pytest.raises(ModuleInUse):
        await env.api.update_plugin_config(SUB_PID, {"enabled": False})
    en = await env.api.update_plugin_config(SUB_PID, {"enabled": False}, emergency_revoke=True)
    assert en.get("ok") is True, en
    assert en.get("emergency_revoked") is True
    assert pair["inst_a"].run_writable() is False  # C03 lock sees selected package disabled
    assert pair["inst_b"].run_writable() is True   # B did not select SUB_PID

    with pytest.raises(ModuleStateError):
        rt._content_bundle("en", instance=pair["inst_a"])
    with pytest.raises(ModuleStateError):
        ruleset_advancement.preview_live(
            env.api._live_advancement_dependencies,
            pair["gk_a"], pair["uid_a"], {"choices": {"hp_method": "fixed"}},
        )
    with pytest.raises(ModuleStateError):
        rt.content_catalog(pair["inst_a"])

    # B remains fully functional and isolated from A's disabled package.
    assert rt._content_bundle("en", instance=pair["inst_b"]).get("background", "c05_b_bg") is not None
    assert "c05_wolf_b" in rt.content_catalog(pair["inst_b"]).records_for("monster")

    # Re-enable restores A's bundle and write access; then simulate uninstall missing runtime.
    en2 = await env.api.update_plugin_config(SUB_PID, {"enabled": True})
    assert en2.get("ok") is True
    assert pair["inst_a"].run_writable() is True
    assert rt._content_bundle("en", instance=pair["inst_a"]).get("background", "c05_a_bg") is not None

    saved_rt = env.host.plugins.pop(SUB_PID)
    try:
        with pytest.raises(ModuleStateError):
            rt._content_bundle("en", instance=pair["inst_a"])
        with pytest.raises(ModuleStateError):
            rt.content_catalog(pair["inst_a"])
    finally:
        env.host.plugins[SUB_PID] = saved_rt


@pytest.mark.asyncio
async def test_protected_invalid_selection_fails_closed_reads_and_blocks_http_writes(env: Any) -> None:
    pair = await _create_pair(env, tag="forgerec")
    rt = pair["runtime"]
    inst_b = pair["inst_b"]
    original_sel = deepcopy(inst_b.modules["module_selection"])
    inst_b.modules["module_selection"]["package_ids"] = sorted(
        {*original_sel["package_ids"], SUB_PID},
    )
    try:
        assert sel_mod.inspect_selection(inst_b)["mode"] == sel_mod.MODE_PROTECTED_INVALID
        with pytest.raises(ModuleStateError):
            rt._content_bundle("en", instance=inst_b)
        with pytest.raises(ModuleStateError):
            rt.content_catalog(inst_b)

        client = await _http_client(env.api)
        try:
            r = await client.post(
                f"/api/games/{pair['gk_b']}/character/{pair['uid_b']}/advancement/apply",
                json={
                    "choices": {"hp_method": "fixed"},
                    "expected_revision": int(inst_b.get_character_sheet(pair["uid_b"]).get("ruleset_revision", 0) or 0),
                    "operation_id": "forged-record-write",
                },
                headers={"X-Test-User": pair["uid_b"]},
            )
            assert r.status == 409, (r.status, await r.text())
        finally:
            await client.close()
        assert int(inst_b.get_character_sheet(pair["uid_b"])["ruleset_character"]["build"]["level"]) == 1
    finally:
        inst_b.modules["module_selection"] = original_sel


# ---------------------------------------------------------------------------
# 6. Hot refresh and cold restart cross-game isolation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_hot_refresh_and_cold_restart_keep_explicit_games_isolated(env: Any, tmp_path: Path) -> None:
    pair = await _create_pair(env, tag="reload")
    rt = pair["runtime"]
    inst_a, inst_b = pair["inst_a"], pair["inst_b"]

    # C07: normal overwrite on OTHER_PID while explicit game B selects it is
    # blocked. Apply the updated files with a matching install receipt to simulate
    # an external package refresh and keep asserting per-game runtime isolation
    # and cold-restart lock behavior.
    hot_files = _other_pack_files(version="1.1.0", extra_monster=True)
    with pytest.raises(ModuleInUse):
        await _install_pack(
            env, OTHER_PID, hot_files,
            scope=AVAILABILITY_EXPLICIT_GAMES_ONLY, overwrite=True,
        )
    other_dir = env.host.plugins[OTHER_PID].directory
    for rel, content in hot_files.items():
        target = other_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    hot_manifest = json.loads(hot_files["plugin.json"].decode("utf-8"))
    env.host._save_install_receipt(
        OTHER_PID, hot_manifest,
        artifact_hash="hot-refresh-fixture",
        source="zip",
    )
    env.host.discover()
    for pid in (SUB_PID, OTHER_PID):
        env.host.plugins[pid].config["enabled"] = True
        env.host.plugins[pid].status = "enabled"
        env.host.set_availability_scope(pid, AVAILABILITY_EXPLICIT_GAMES_ONLY)
    env.api.refresh_content_sources()
    assert "c05_wolf_b_hot" in rt.content_catalog(inst_b).records_for("monster")
    assert "c05_wolf_b_hot" not in rt.content_catalog(inst_a).records_for("monster")
    assert lock_mod.evaluate(inst_a)["locked"] is False, lock_mod.evaluate(inst_a)["diffs"]

    # A brand-new enabled global-scope pack installed AFTER both saves: legacy
    # global chain gets it, but neither explicit game gains it.
    await _install_pack(env, LATE_GLOBAL_PID, _late_global_pack_files(), scope=AVAILABILITY_GLOBAL)
    assert "c05_new_global_monster" in rt.content_catalog(pair["inst_l"]).records_for("monster")
    assert "c05_new_global_monster" not in rt.content_catalog(inst_a).records_for("monster")
    assert "c05_new_global_monster" not in rt.content_catalog(inst_b).records_for("monster")

    # Cold restart: close first store and build a fresh API stack on the same data dir.
    env.close_lore()
    fresh_env = _build_api_stack(
        env.data_dir, env.worlds_dir, env.rules_dir, env.prompts_dir,
    )
    try:
        fresh_env.host.discover()
        fresh_env.api.refresh_content_sources()
        loaded_a = await fresh_env.registry.load(fresh_env.api._parse_key(pair["gk_a"]))
        loaded_b = await fresh_env.registry.load(fresh_env.api._parse_key(pair["gk_b"]))
        assert loaded_a is not None and loaded_b is not None
        fresh_env.registry.register(loaded_a)
        fresh_env.registry.register(loaded_b)

        dnd2 = fresh_env.api._ruleset_registry.get(RT_ID)
        cat_a = dnd2.content_catalog(loaded_a)
        cat_b = dnd2.content_catalog(loaded_b)
        assert "c05_wolf_a" in cat_a.records_for("monster")
        assert "c05_wolf_b" not in cat_a.records_for("monster")
        assert "c05_new_global_monster" not in cat_a.records_for("monster")
        assert "c05_wolf_b" in cat_b.records_for("monster")
        assert "c05_wolf_b_hot" in cat_b.records_for("monster")
        assert "c05_wolf_a" not in cat_b.records_for("monster")

        # B's selected package hot-updated version/digest: C03 lock survives restart.
        assert loaded_b.run_writable() is False
        assert loaded_a.run_writable() is True

        # Bring reloaded A (unlocked) to level 2 through real live apply and B
        # (write-locked) to level 2 on its in-memory sheet via its own bundle.
        pair2 = {
            "gk_a": pair["gk_a"], "inst_a": loaded_a, "uid_a": next(iter(loaded_a.players)),
            "gk_b": pair["gk_b"], "inst_b": loaded_b, "uid_b": next(iter(loaded_b.players)),
        }
        assert (await _apply_next(SimpleNamespace(api=fresh_env.api), pair2, "a"))["ok"] is True
        from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine

        sheet_b = deepcopy(loaded_b.get_character_sheet(pair2["uid_b"]))
        canon_b2 = Dnd2024AdvancementEngine(dnd2._content_bundle("en", loaded_b)).apply_next_level(
            sheet_b["ruleset_character"], {"hp_method": "fixed"},
        )
        loaded_b.set_character_sheet(
            pair2["uid_b"], dnd2._live_projection(sheet_b, canon_b2, dnd2._content_bundle("en", loaded_b), instance=loaded_b),
        )
        advancement_access.grant(loaded_a, pair2["uid_a"], source="gm")
        advancement_access.grant(loaded_b, pair2["uid_b"], source="gm")
        pre_a = ruleset_advancement.preview_live(
            fresh_env.api._live_advancement_dependencies,
            pair["gk_a"], pair2["uid_a"], {"choices": {"hp_method": "fixed"}},
        )
        pre_b = ruleset_advancement.preview_live(
            fresh_env.api._live_advancement_dependencies,
            pair["gk_b"], pair2["uid_b"], {"choices": {"hp_method": "fixed"}},
        )
        pre_a = ruleset_advancement.preview_live(
            fresh_env.api._live_advancement_dependencies,
            pair["gk_a"], pair2["uid_a"], {"choices": {"hp_method": "fixed"}},
        )
        pre_b = ruleset_advancement.preview_live(
            fresh_env.api._live_advancement_dependencies,
            pair["gk_b"], pair2["uid_b"], {"choices": {"hp_method": "fixed"}},
        )
        assert SUBCLASS_A in json.dumps(pre_a), pre_a
        assert SUBCLASS_GLOBAL not in json.dumps(pre_a), pre_a
        assert SUBCLASS_A not in json.dumps(pre_b), pre_b
        assert SUBCLASS_GLOBAL not in json.dumps(pre_b), pre_b
    finally:
        fresh_env.lorebook.close()


# ---------------------------------------------------------------------------
# 7. Concurrent cross-game reads interleaved with source refresh (V18)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_previews_and_source_refresh_never_cross_contaminate(env: Any) -> None:
    pair = await _create_pair(env, tag="conc")
    rt = pair["runtime"]
    assert (await _apply_next(env, pair, "a"))["ok"] is True
    assert (await _apply_next(env, pair, "b"))["ok"] is True
    deps = env.api._live_advancement_dependencies

    def read_side(side: str) -> tuple[bool, bool, bool]:
        inst = pair[f"inst_{side}"]
        uid = pair[f"uid_{side}"]
        advancement_access.grant(inst, uid, source="gm")
        pre = ruleset_advancement.preview_live(
            deps, pair[f"gk_{side}"], uid, {"choices": {"hp_method": "fixed"}},
        )
        mons = rt.content_catalog(inst).records_for("monster")
        other_absent = ("c05_wolf_b" not in mons) if side == "a" else ("c05_wolf_a" not in mons)
        return (
            (pre.get("ok") is True and SUBCLASS_A in json.dumps(pre)) if side == "a"
            else (pre.get("ok") is True and SUBCLASS_A not in json.dumps(pre)),
            SUBCLASS_GLOBAL not in json.dumps(pre),
            other_absent,
        )

    async def worker(side: str) -> list[tuple[bool, bool, bool]]:
        out: list[tuple[bool, bool, bool]] = []
        for _ in range(6):
            await asyncio.sleep(0)
            out.append(read_side(side))
        return out

    async def refresher() -> None:
        for _ in range(4):
            await asyncio.sleep(0)
            env.api.refresh_content_sources()

    ra, rb, _ = await asyncio.gather(worker("a"), worker("b"), refresher())
    assert all(all(row) for row in ra), ra
    assert all(all(row) for row in rb), rb
    assert pair["inst_a"].run_writable() and pair["inst_b"].run_writable()


# ---------------------------------------------------------------------------
# 8. Review round-2 regressions: evaluate/sheet/camp-rest/scope TOCTOU
# ---------------------------------------------------------------------------


def _workbench_deps(env: Any, session_uid: str) -> Any:
    from src.webui.services.ruleset_workbench import RulesetWorkbenchDependencies

    rt = env.api._ruleset_registry.get(RT_ID)
    rule_template = env.api.get_rule_template("dnd2024_srd", "")["rule"]
    return RulesetWorkbenchDependencies(
        rule_id="dnd2024_srd", rule_template=rule_template, runtime=rt,
        cards=SimpleNamespace(cards_path=env.tmp_path / "cards.json"),
        get_game_instance=lambda key: env.api.get_game_instance(key),
        save_game_instance=lambda inst: _noop_save(inst),
        card_library_allowed=False, session_uid=session_uid, owner_authenticated=False,
        can_modify=lambda s, u, gm, owner: s == u or s == gm,
        read_cards=lambda: [], write_cards=lambda rows: None,
        cards_lock=lambda: nullcontext(), language="en",
    )


@pytest.mark.asyncio
async def test_workbench_evaluate_sheet_and_commit_share_game_bundle(env: Any) -> None:
    pair = await _create_pair(env, tag="wb-r2")
    rt, inst_a, uid_a, gk_a = pair["runtime"], pair["inst_a"], pair["uid_a"], pair["gk_a"]
    assert (await _apply_next(env, pair, "a"))["ok"] is True
    deps = _workbench_deps(env, uid_a)
    target = {"kind": "seat", "game_key": gk_a, "user_id": uid_a}
    choices = {"hp_method": "fixed", "subclass_ref": SUBCLASS_A}

    plan = ruleset_workbench.plan(deps, {
        "mode": "advancement", "target_level": 3, "target": target,
        "draft": {"locale": "en"},
    })
    assert plan.get("ok") is True, plan
    plan_id = plan["result"]["plan_id"]
    ev = ruleset_workbench.evaluate(deps, {
        "plan_id": plan_id, "draft_revision": 0,
        "draft": {"locale": "en", "choices": choices}, "target": target,
    })
    assert ev.get("ok") is True, ev
    assert ev["result"]["readiness"] == "ready", ev["result"]
    assert not [i for i in ev["result"]["issues"] if i.get("severity") == "error"]

    advancement_access.grant(inst_a, uid_a, source="gm")
    cm = await ruleset_workbench.commit(deps, {
        "plan_id": plan_id, "operation_id": "c05-r2-wb-commit", "draft_revision": 0,
        "draft": {"locale": "en", "choices": choices}, "target": target,
        "expected_revision": int(inst_a.get_character_sheet(uid_a).get("ruleset_revision", 0) or 0),
    })
    assert cm.get("ok") is True, cm
    canon_after = inst_a.get_character_sheet(uid_a)["ruleset_character"]
    assert canon_after["build"]["level"] == 3
    assert canon_after["features"].get("subclass_ref") == SUBCLASS_A

    # Sheet projection for a seat must match the game bundle's projection.
    sheet3 = await _seat_level3_nightblade(env, rt, inst_a, uid_a)
    sh = ruleset_workbench.sheet(deps, {"character": deepcopy(sheet3), "target": target})
    ref = rt.workbench_sheet(deps.rule_template, {"character": deepcopy(sheet3)}, instance=inst_a)
    assert sh.get("ok") is True and ref.get("ok") is True, sh
    assert sh["result"]["projection_revision"] == ref["result"]["projection_revision"]
    assert sh["result"]["sheet"] == ref["result"]["sheet"]
    sh_json = json.dumps(sh["result"])
    assert "Nightblade C05" in sh_json or "Harbor C05" in sh_json, sh_json[:400]

    # Another player cannot project A's seat via sheet target (permission check).
    intruder = _workbench_deps(env, "intruder-user")
    denied = ruleset_workbench.sheet(intruder, {
        "character": deepcopy(sheet3), "target": target,
    })
    assert denied.get("ok") is False and denied.get("error_code") == "target_not_found", denied

    # Unscoped sheet (no target) stays closed to explicit-only pack names.
    unscoped = ruleset_workbench.sheet(deps, {"character": deepcopy(sheet3)})
    assert "Nightblade C05" not in json.dumps(unscoped)


@pytest.mark.asyncio
async def test_travel_camp_settlement_uses_game_bundle_and_keeps_features(env: Any) -> None:
    from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
    from src.rulesets.dnd2024.resting.journey_camps import plan_leg_camps
    from src.webui.services import ruleset_travel

    pair = await _create_pair(env, tag="camp-r2")
    rt, inst_a, uid_a = pair["runtime"], pair["inst_a"], pair["uid_a"]

    # Character 1: A's pack species (global bundle would reject long rest).
    sheet_pack_species = await _seat_level3_nightblade(env, rt, inst_a, uid_a)
    inst_a.set_character_sheet(uid_a, sheet_pack_species)

    # Character 2 (second seat): SRD species + A's pack subclass feature.
    uid_second = "seat-srd-sub"
    inst_a.players[uid_second] = {"name": "SrdSub"}
    base_choices = rt.builder_choices(None, {"locale": "en"})
    preset = next(x for x in base_choices["quick_presets"] if x["id"] == "stalwart_guardian")
    base = rt.finalize_character(None, {**preset["draft"], "locale": "en", "name": "SrdSub"})
    bundle = rt._content_bundle("en", inst_a)
    engine = Dnd2024AdvancementEngine(bundle)
    canon2 = engine.apply_next_level(base["ruleset_character"], {"hp_method": "fixed"})
    canon3 = engine.apply_next_level(canon2, {"hp_method": "fixed", "subclass_ref": SUBCLASS_A})
    srd_sub_sheet = rt._live_projection(base, canon3, bundle, instance=inst_a)
    expected_feature = canon3["features"]["subclass_ref"]
    inst_a.set_character_sheet(uid_second, srd_sub_sheet)

    leg = {"camps": [[0, 960]], "minutes": 960}
    before_uids = deepcopy(inst_a.get_character_sheet(uid_a))
    out = ruleset_travel._settle_camps(
        inst_a, rt, leg, "camp-intent-c05-r2", plan_leg_camps, start_minute=0,
    )
    assert out["settled"] and not out["skipped"], out
    settled_uids = {row["uid"] for row in out["settled"]}
    assert {uid_a, uid_second} <= settled_uids, out

    after_second = inst_a.get_character_sheet(uid_second)
    # Compare canonical advancement state with a direct scoped complete_rest.
    direct = rt.complete_rest(None, deepcopy(srd_sub_sheet), "long", now_minute=960, instance=inst_a)
    assert after_second["ruleset_character"]["features"] == direct["character"]["ruleset_character"]["features"]
    assert expected_feature in json.dumps(after_second["ruleset_character"])

    # Direct journey_camps call with instance also settles A's pack species cleanly.
    plan = plan_leg_camps(rt, {uid_a: deepcopy(before_uids)}, leg, "direct-camp", start_minute=0, instance=inst_a)
    assert plan["settled"] == [{"uid": uid_a, "camp": 0}] and not plan["skipped"], plan


@pytest.mark.asyncio
async def test_builder_context_scope_and_strict_catalog_load_fail_closed(env: Any) -> None:
    from src.webui.content_scope import instance_scope_runtimes
    from src.webui.content_sources import load_module_catalogs

    await _install_base_packs(env)
    host = env.host
    runtime = host.plugins[SUB_PID]
    ctx = SimpleNamespace(allowed_package_ids=[SUB_PID])
    assert instance_scope_runtimes(host, ctx) == (runtime,)

    orig_cfg = dict(runtime.config)
    try:
        runtime.config = {**orig_cfg, "enabled": False}
        with pytest.raises(ModuleStateError):
            instance_scope_runtimes(host, ctx)
    finally:
        runtime.config = orig_cfg

    saved = host.plugins.pop(SUB_PID)
    try:
        with pytest.raises(ModuleStateError):
            instance_scope_runtimes(host, ctx)
    finally:
        host.plugins[SUB_PID] = saved

    fake = SimpleNamespace(
        ruleset_catalogs_root=Path(env.data_dir) / "nonexistent-root",
        ruleset_catalog_directories=("packs/dnd2024",),
        status="active",
        config={"enabled": True},
        manifest={"id": "c05-missing-catalog"},
    )
    assert load_module_catalogs([fake], strict=False) == []
    with pytest.raises(Exception):
        load_module_catalogs([fake], strict=True)


@pytest.mark.asyncio
async def test_camp_rest_catalog_failure_rolls_back_instead_of_skipping(env: Any, monkeypatch: Any) -> None:
    from src.rulesets.dnd2024.resting.journey_camps import plan_leg_camps

    pair = await _create_pair(env, tag="camp-r3a")
    rt, inst_a, uid_a = pair["runtime"], pair["inst_a"], pair["uid_a"]
    sheet_a = await _seat_level3_nightblade(env, rt, inst_a, uid_a)
    inst_a.set_character_sheet(uid_a, sheet_a)
    leg = {"camps": [[0, 960]], "minutes": 960}

    # 1) Real on-disk selected package catalog corruption raises ModuleStateError.
    sub_rt = env.host.plugins[SUB_PID]
    cat_dir = Path(sub_rt.ruleset_catalogs_root) / sub_rt.ruleset_catalog_directories[0]
    growth_path = cat_dir / "growth.json"
    original_bytes = growth_path.read_bytes()
    try:
        growth_path.write_bytes(b"{not valid json")
        with pytest.raises(ModuleStateError):
            plan_leg_camps(rt, {uid_a: deepcopy(sheet_a)}, leg, "camp-corrupt", start_minute=0, instance=inst_a)
    finally:
        growth_path.write_bytes(original_bytes)

    # 2) Non-RestError ValueError mid-camp (TOCTOU) propagates on explicit game,
    #    while legacy keeps historical skip semantics.
    def boom(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise ValueError("ruleset_catalog_invalid: mid-camp read failure")

    monkeypatch.setattr(rt, "complete_rest", boom)
    with pytest.raises(ValueError, match="ruleset_catalog_invalid"):
        plan_leg_camps(rt, {uid_a: deepcopy(sheet_a)}, leg, "camp-toctou", start_minute=0, instance=inst_a)
    inst_l = pair["inst_l"]
    legacy_sheet = deepcopy(inst_l.get_character_sheet(pair["uid_l"]))
    legacy_plan = plan_leg_camps(
        rt, {pair["uid_l"]: legacy_sheet}, leg, "camp-legacy", start_minute=0, instance=inst_l,
    )
    assert legacy_plan["settled"] == [] and legacy_plan["skipped"][0]["reason"] == "rest_refused"
