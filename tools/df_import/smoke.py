"""Real product-path smoke tests for a built module directory.

Two stages run against a throwaway data directory inside the run dir:

1. **assembly** – install the packaged ``.dfplugin`` through ``WebAPI``,
   enable it, create a game on the module's world template id, bind the
   adventure, load it and inspect the content catalog / encounter presets.
2. **combat** – for every requested preset, start a real headless combat with
   four AI-controlled level-1 characters and run ``next_automatic_intent``
   until the battle settles.

No engine rules are re-implemented here: every check goes through product code.
"""

from __future__ import annotations

import asyncio
import json
import random
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from scripts.package_plugin import make_zip

from src.engine.game_instance import GameInstance, GameRegistry
from src.llm.client import LLMResponse
from src.lorebook.matcher import KeywordMatcher
from src.lorebook.module_books import module_book_id
from src.lorebook.store import LorebookStore
from src.plugin_host.host import PluginHost
from src.rulesets.builtin import build_default_ruleset_registry
from src.rulesets.dnd2024.play.contracts import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.api import WebAPI
from src.commands.game_handler import GameHandler

PARTY = (
    ("gm", "stalwart_guardian"),
    ("p2", "curious_arcanist"),
    ("p3", "kindly_bulwark"),
    ("p4", "woodland_guide"),
)
MAX_COMBAT_STEPS = 600


class _OfflineLLM:
    """Minimal client object: WebAPI only requires a non-None client without providers."""

    default = "offline"

    def __init__(self) -> None:
        self.model = ""
        self.calls: list[dict[str, Any]] = []

    async def call(self, system_prompt: str, user_message: str, **kwargs: Any) -> LLMResponse:
        self.calls.append({"system_prompt": system_prompt, "user_message": user_message})
        return LLMResponse(
            content="",
            narration="",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=0,
            is_narration_only=True,
            provider_used="offline",
        )


def _make_api(data_dir: Path) -> tuple[WebAPI, PluginHost, LorebookStore]:
    rules_dir = data_dir / "rules"
    worlds_dir = data_dir / "worlds"
    adventures_dir = data_dir / "templates" / "adventures"
    prompts_dir = data_dir / "prompts"
    for directory in (rules_dir, worlds_dir, adventures_dir, prompts_dir, data_dir / "saves"):
        directory.mkdir(parents=True, exist_ok=True)
    (prompts_dir / "gm_system_zh.md").write_text("你是测试 GM。", encoding="utf-8")
    (rules_dir / "dnd2024_srd.json").write_text(
        json.dumps({
            "rule_id": "dnd2024_srd",
            "rule_name": "5E 2024 SRD 专业规则",
            "dice_system": "d20",
            "runtime": {"id": "core:dnd2024", "minimum_version": 1},
            "attributes": [
                {"key": key, "name": key.upper(), "min": 3, "max": 20}
                for key in ("str", "dex", "con", "int", "wis", "cha")
            ],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    lorebook.open()
    host = PluginHost(plugins_dir=data_dir / "plugin-packages", data_dir=data_dir / "plugins")
    client = _OfflineLLM()
    handler = GameHandler(
        registry=registry,
        llm_client=client,  # type: ignore[arg-type]
        lorebook_matcher=KeywordMatcher(),
        lorebook_store=lorebook,
        prompts_dir=prompts_dir,
        rules_dir=rules_dir,
        worlds_dir=worlds_dir,
    )
    api = WebAPI(
        registry=registry,
        lorebook=lorebook,
        memory=None,
        rules_dir=rules_dir,
        handler=handler,
        llm_client=client,  # type: ignore[arg-type]
        worlds_dir=worlds_dir,
        adventures_dir=adventures_dir,
        plugin_host=host,
        ruleset_registry=build_default_ruleset_registry(),
        config_state={},
        save_config=lambda: None,
    )
    api.attach_package_hooks(host)
    from src.webui.services import plugins as plugin_service

    content_deps = plugin_service.PluginContentDependencies(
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
            plugin_asset_path=lambda plugin_id, relative_path: host.public_asset_path(plugin_id, relative_path),
            avatar_file=lambda asset_id: None,
            generated_image_file=lambda asset_id: None,
            save_avatar_upload=lambda data, name: {"ok": False},
        ),
    )
    lifecycle_deps = api._game_lifecycle._dependencies  # noqa: SLF001 - composition wiring
    object.__setattr__(
        lifecycle_deps,
        "materialize_module_book",
        lambda source_kind, source_id, book_id: plugin_service.materialize_module_book_binding(
            content_deps, source_kind, source_id, book_id,
        ),
    )
    return api, host, lorebook


def _build_party(runtime: Dnd2024Runtime, language: str) -> list[dict[str, Any]]:
    choices = runtime.builder_choices(None, {"locale": language})
    presets = {item["id"]: item for item in choices.get("quick_presets") or []}
    players: list[dict[str, Any]] = []
    for index, (_, preset_id) in enumerate(PARTY):
        preset = presets.get(preset_id) or next(iter(presets.values()))
        name = f"Smoke{index + 1}"
        sheet = runtime.finalize_character(
            None, {**preset["draft"], "locale": language, "name": name},
        )
        players.append({**sheet, "character_name": name})
    return players


def run_smoke(plan: dict[str, Any], build_dir: str | Path, work_root: str | Path) -> dict[str, Any]:
    """Run assembly + combat smoke and return a JSON-serialisable report."""

    base = Path(work_root).resolve()
    base.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="smoke-", dir=base))
    try:
        return asyncio.run(_run_smoke_async(plan, Path(build_dir).resolve(), scratch))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


async def _run_smoke_async(
    plan: dict[str, Any], build_dir: Path, scratch: Path,
) -> dict[str, Any]:
    module = plan["module"]
    plugin_id = str(module["plugin_id"])
    adventure_id = str(module.get("adventure_id") or f"plugin:{plugin_id}")
    world_id = str((plan.get("world") or {}).get("world_id") or "")
    language = str(module["language"])
    verification = plan.get("verification") or {}
    smoke_presets = [str(item) for item in verification.get("smoke_encounters") or []]
    book = (plan.get("world") or {}).get("book") or {}
    book_entries = book.get("entries") or []

    result: dict[str, Any] = {
        "ok": False,
        "assembly": {"steps": [], "ok": False},
        "combat": [],
        "errors": [],
    }
    assembly = result["assembly"]

    def step(name: str, ok: bool, **extra: Any) -> None:
        assembly["steps"].append({"step": name, "ok": bool(ok), **extra})
        if not ok:
            result["errors"].append(f"assembly:{name}:{extra.get('message', '')}")

    zip_path = scratch / f"{plugin_id}.dfplugin"
    make_zip(build_dir, zip_path, overwrite=True)
    payload = zip_path.read_bytes()
    step("package", True, bytes=len(payload))

    api, host, store = _make_api(scratch / "data")
    try:
        installed = await api.import_module(payload)
        if not installed.get("ok"):
            step("install", False, message=str(installed)[:400], result=installed)
            return result
        step("install", True)

        enabled = await api.update_plugin_config(plugin_id, {"enabled": True})
        if not enabled.get("ok"):
            step("enable", False, message=str(enabled)[:400], result=enabled)
            return result
        step("enable", True)

        runtime = Dnd2024Runtime()
        runtime.set_adventure_resolver(api._adventure_resolver)  # noqa: SLF001 - composition wiring
        runtime.set_module_content_sources(api.module_content_sources)
        players = _build_party(runtime, language)

        book_bindings = None
        if isinstance(book, dict) and book.get("id") and book_entries:
            bind_book_id = module_book_id(plugin_id, str(book["id"]))
            book_bindings = [{
                "ref": {
                    "source_kind": "module",
                    "source_id": plugin_id,
                    "kind": "lorebook",
                    "id": bind_book_id,
                },
                "role": "runtime",
                "order": 110,
            }]
        created = await api.create_game(
            world_id,
            game_name=f"{plugin_id} smoke",
            rule_id="dnd2024_srd",
            players=players,
            language=language,
            adventure_id=adventure_id,
            adventure_source_kind="plugin",
            adventure_source_id=plugin_id,
            book_bindings=book_bindings,
        )
        if not created.get("ok"):
            step("create_game", False, message=str(created)[:400], result=created)
            return result
        game_key = created.get("game_key")
        step("create_game", True, game_key=game_key)

        instance = api.get_game_instance(game_key)
        if instance is None:
            step("load_instance", False, message="created game instance not found")
            return result
        binding = dict(getattr(instance, "adventure_binding", None) or {})
        binding_ok = (
            str(binding.get("adventure_id") or "") == adventure_id
            and str(binding.get("world_id") or "") == world_id
        )
        step("binding", binding_ok, binding=binding)
        if not binding_ok:
            return result

        try:
            bundle = runtime.load_adventure(instance, language)
        except Exception as exc:  # noqa: BLE001 - surface product errors in the report
            step("load_adventure", False, message=f"{type(exc).__name__}: {exc}")
            return result
        if bundle is None:
            step("load_adventure", False, message="runtime.load_adventure returned None")
            return result
        graph_nodes = len(bundle.adventure.get("nodes") or [])
        expected_nodes = len(plan["adventure"].get("nodes") or [])
        step("load_adventure", graph_nodes == expected_nodes, nodes=graph_nodes, expected_nodes=expected_nodes)

        catalog = runtime.content_catalog(instance)
        catalog_summary = {
            kind: sorted(catalog.records_for(kind))
            for kind in ("monster", "npc_statblock", "encounter_profile")
        }
        expected_catalog = {
            "monster": sorted(str(item["profile_id"]) for item in (plan.get("catalogs") or {}).get("monsters") or []),
            "npc_statblock": sorted(str(item["statblock_id"]) for item in (plan.get("catalogs") or {}).get("npcs") or []),
            "encounter_profile": sorted(str(item["encounter_id"]) for item in (plan.get("catalogs") or {}).get("encounters") or []),
        }
        step("catalog", catalog_summary == expected_catalog, catalog=catalog_summary)

        engine = runtime._combat_engine(instance, EncounterAccess.sandbox(), language)  # noqa: SLF001
        preset_map = {str(item["id"]): item for item in engine.encounter_presets()}
        missing_presets = [preset_id for preset_id in smoke_presets if preset_id not in preset_map]
        step("presets", not missing_presets, missing=missing_presets, available=sorted(preset_map))

        book_ok = True
        book_detail: dict[str, Any] = {}
        if isinstance(book, dict) and book.get("id") and book_entries:
            expected_book_id = module_book_id(plugin_id, str(book["id"]))
            stored = store.get_lorebook(expected_book_id)
            rows = store.list_book_entries(expected_book_id)
            bindings = store.list_bindings()
            world_bound = any(
                str(item.get("book_id") or "") == expected_book_id
                and str(item.get("scope_kind") or "") == "world"
                and str(item.get("scope_id") or "") == world_id
                for item in (bindings or [])
            )
            book_ok = stored is not None and len(rows or []) == len(book_entries) and world_bound
            book_detail = {
                "book_id": expected_book_id,
                "stored": stored is not None,
                "entries": len(rows or []),
                "world_bound": world_bound,
            }
        step("book_binding", book_ok, **book_detail)

        assembly["ok"] = not result["errors"]
        if not assembly["ok"]:
            return result

        for index, preset_id in enumerate(smoke_presets):
            record = _play_preset(
                api, runtime, players, preset_id=preset_id, seed=1000 + index,
                plugin_id=plugin_id, adventure_id=adventure_id, world_id=world_id,
                language=language,
            )
            result["combat"].append(record)
        result["ok"] = all(
            record.get("started")
            and not record.get("errors")
            and record.get("outcome") in ("ended", "victory", "defeat")
            for record in result["combat"]
        )
        if not result["ok"]:
            result["errors"].append("combat:smoke combat did not settle")
        return result
    finally:
        store.close()


def _play_preset(
    api: WebAPI,
    runtime: Dnd2024Runtime,
    players: list[dict[str, Any]],
    *,
    preset_id: str,
    seed: int,
    plugin_id: str,
    adventure_id: str,
    world_id: str,
    language: str,
) -> dict[str, Any]:
    from src.engine.modules import ruleset_runtime
    from src.engine.player_control import set_control

    inst = GameInstance(
        game_key=("web", f"smoke-{preset_id}", "bot"),
        world_id=world_id,
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language=language,
    )
    for index, sheet in enumerate(players):
        uid = PARTY[index][0]
        inst.players[uid] = {
            "character_name": sheet.get("character_name") or uid,
            "character_sheet": sheet,
        }
        if index == 0 and not inst.bind_ruleset_runtime(sheet["rule_binding"]):
            return {"preset_id": preset_id, "seed": seed, "started": False,
                    "errors": [{"step": "bind_ruleset", "error": "failed"}], "outcome": "error"}
        set_control(inst, uid, "ai")

    resolution = api._adventure_resolver.resolve_with_source(  # noqa: SLF001
        adventure_id, language, source_kind="plugin", source_id=plugin_id,
    )
    if not inst.bind_adventure(resolution.binding(world_id)):
        return {"preset_id": preset_id, "seed": seed, "started": False,
                "errors": [{"step": "bind_adventure", "error": "failed"}], "outcome": "error"}
    engine = runtime._combat_engine(inst, EncounterAccess.sandbox(), language)  # noqa: SLF001
    rng = random.Random(seed)

    def apply(intent: dict[str, Any]) -> dict[str, Any]:
        version = int(ruleset_runtime.state(inst).get("version", 0) or 0)
        resolved = engine.resolve_intent(inst, {**intent, "expected_version": version}, rng)
        if not resolved.get("ok"):
            return resolved
        applied = engine.apply_batch(inst, resolved["event_batch"])
        if not applied.get("applied"):
            return {"ok": False, "error": f"apply_batch failed: {applied}"}
        return resolved

    started = apply({
        "intent_id": f"smoke-{preset_id}-start",
        "type": "combat.start",
        "submitted_by": "gm",
        "encounter_preset_id": preset_id,
    })
    if not started.get("ok"):
        return {"preset_id": preset_id, "seed": seed, "started": False,
                "errors": [{"step": "start", "error": started}], "outcome": "error"}

    errors: list[dict[str, Any]] = []
    intents: Counter = Counter()
    steps = 0
    for step in range(MAX_COMBAT_STEPS):
        combat = (ruleset_runtime.state(inst) or {}).get("combat") or {}
        if combat.get("status") != "active":
            break
        intent = engine.next_automatic_intent(inst)
        if intent is None:
            errors.append({"step": step, "error": "no automatic intent"})
            break
        intents[str(intent.get("type"))] += 1
        resolved = apply(intent)
        if not resolved.get("ok"):
            errors.append({"step": step, "intent": intent.get("type"), "error": str(resolved)[:300]})
            break
        steps = step + 1

    combat = (ruleset_runtime.state(inst) or {}).get("combat") or {}
    enemies = combat.get("enemies") or {}
    enemy_hp = {str(eid): int(entry.get("hp", 0) or 0) for eid, entry in enemies.items()}
    party_hp = {
        uid: int((inst.get_character_sheet(uid).get("ruleset_character") or {}).get("resources", {}).get("hp", 0) or 0)
        for uid, _ in PARTY
    }
    if combat.get("status") != "active":
        outcome = "ended"
    elif enemy_hp and all(hp <= 0 for hp in enemy_hp.values()):
        outcome = "victory"
    elif party_hp and all(hp <= 0 for hp in party_hp.values()):
        outcome = "defeat"
    else:
        outcome = "unfinished"
    return {
        "preset_id": preset_id,
        "seed": seed,
        "started": True,
        "steps": steps,
        "rounds": int(combat.get("round", 0) or 0),
        "outcome": outcome,
        "enemies": enemy_hp,
        "party_hp": party_hp,
        "intent_counts": dict(intents),
        "errors": errors,
    }


def run_combat_smoke(plan: dict[str, Any], build_dir: str | Path, work_root: str | Path) -> list[dict[str, Any]]:
    """Convenience wrapper returning only the combat records."""

    return list(run_smoke(plan, build_dir, work_root).get("combat") or [])


__all__ = ["run_smoke", "run_combat_smoke"]
