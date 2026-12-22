"""Application service facade for DiceFrame Worlds (/town)."""

from __future__ import annotations

import asyncio
import secrets
import time
from pathlib import Path
from typing import Any

from aiohttp import web

from .bridges import (
    generate_npc_dialogue_via_df_llm,
    instantiate_npc_from_df_card,
    list_df_character_cards,
    list_df_lorebooks,
    retrieve_lore_snippets,
)
from .artgen import generate_town_art
from .asset_library import TownAssetLibrary
from .chromakey import process_21frame_greenscreen, process_square_portrait
from .director import advance_world_tick, run_sandbox_chat
from .gameplay import perform_skill_check, resolve_accusation
from .kernel import apply_command
from .living import (
    VALID_STORYTELLERS,
    generate_procedural_cast,
    hydrate_living_state,
    post_bulletin_note,
)
from .map_ai import extract_walkable_from_image
from .map_templates import (
    apply_map_template_to_town,
    delete_map_template,
    list_map_templates,
    save_map_template,
)
from .procedural_map import generate_procedural_map
from .scenarios import (
    advance_battle_royale,
    advance_council_vote,
    advance_werewolf_game,
    confront_npc_with_clue,
    ensure_scenario_engines,
    interact_relic_hunt,
    set_scenario_kind,
    set_social_link,
)
from .storage import TownStorage, validate_town_id
from .themes import get_theme, list_sprite_wardrobe, list_themes
from .worldforge import (
    apply_plot_custom_image,
    clear_plot_custom_image,
    compile_adventure_to_scenario,
    generate_lore_via_llm,
    generate_npc_via_llm,
    generate_scenario_via_llm,
    get_town_ai_status,
    invite_visitor_card,
    list_df_adventures,
    mutate_decor_prop,
    parse_imported_lore_text,
    save_custom_zone_map,
    switch_active_zone,
    test_canonical_provider,
    upgrade_building_plot,
)
from .worldgen import generate_town_state

TOWN_SERVICE_KEY = "town_service"


class TownService:
    """Thread/async-safe coordinator owning town saves, commands, and DF bridges."""

    def __init__(self, data_dir: Path, config_state: dict[str, Any]) -> None:
        self.data_dir = Path(data_dir)
        self.config_state = config_state
        self.storage = TownStorage(self.data_dir)
        self.asset_library = TownAssetLibrary(self.data_dir)
        self._locks: dict[str, asyncio.Lock] = {}
        self._ws_rooms: dict[str, dict[str, tuple[web.WebSocketResponse, dict[str, Any]]]] = {}
        self._ws_tickets: dict[str, tuple[str, float]] = {}

    def issue_ws_ticket(self, town_id: str, ttl_seconds: float = 60.0) -> str:
        clean_id = validate_town_id(town_id)
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._ws_tickets.items() if exp <= now]
        for k in expired:
            self._ws_tickets.pop(k, None)
        if len(self._ws_tickets) >= 256:
            oldest = sorted(self._ws_tickets.items(), key=lambda item: item[1][1])[:64]
            for k, _ in oldest:
                self._ws_tickets.pop(k, None)
        ticket = secrets.token_urlsafe(24)
        self._ws_tickets[ticket] = (clean_id, now + max(5.0, float(ttl_seconds)))
        return ticket

    def consume_ws_ticket(self, town_id: str, ticket: str) -> bool:
        tok = str(ticket or "").strip()
        if not tok:
            return False
        entry = self._ws_tickets.pop(tok, None)
        if entry is None:
            return False
        expected_id, expires_at = entry
        return expected_id == town_id and time.monotonic() <= expires_at

    def verify_share_code(self, town_id: str, share_code: str) -> bool:
        code = str(share_code or "").strip()
        if not code:
            return False
        town = self.storage.load_town(town_id)
        if town is None:
            return False
        expected = str(town.get("shareCode") or "").strip()
        return bool(expected and secrets.compare_digest(code, expected))

    async def enable_or_rotate_share_code(self, town_id: str, *, disable: bool = False) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            town["shareCode"] = "" if disable else secrets.token_urlsafe(8)
            self.storage.save_town(town, event_type="town.share_updated")
            return {"ok": True, "shareCode": town["shareCode"], "state": town}

    def export_npc_as_df_card(self, town_id: str, npc_id: str) -> dict[str, Any] | None:
        """Export a beloved town resident as a DiceFrame-compatible character card JSON snapshot."""
        town = self.storage.load_town(town_id)
        if town is None:
            return None
        npc = next((n for n in town.get("npcs") or [] if n.get("id") == npc_id), None)
        if npc is None:
            return None
        memories = "\n".join(f"- {m}" for m in (npc.get("memories") or []))
        return {
            "id": f"town-export-{town['id']}-{npc['id']}",
            "character_name": npc["name"],
            "personality": npc.get("personality") or npc.get("roleTitle") or "",
            "background": f"Former resident of {town['name']} (Day {town.get('day', 1)}, {npc.get('gold', 0)}G).\n{memories}".strip(),
            "first_mes": npc.get("greeting") or "",
            "avatar_url": npc.get("avatarUrl") or "",
            "source_town": {"town_id": town["id"], "town_name": town["name"], "theme_id": town.get("themeId", "mistbrook")},
        }

    def register_ws_peer(self, town_id: str, peer_id: str, ws: web.WebSocketResponse, meta: dict[str, Any]) -> None:
        room = self._ws_rooms.setdefault(town_id, {})
        room[peer_id] = (ws, meta)

    def unregister_ws_peer(self, town_id: str, peer_id: str) -> None:
        room = self._ws_rooms.get(town_id)
        if not room:
            return
        room.pop(peer_id, None)
        if not room:
            self._ws_rooms.pop(town_id, None)

    def list_ws_peers(self, town_id: str) -> list[dict[str, Any]]:
        room = self._ws_rooms.get(town_id) or {}
        return [dict(meta) for _ws, meta in room.values()]

    async def broadcast_ws(self, town_id: str, payload: dict[str, Any], *, exclude_peer: str = "") -> None:
        room = self._ws_rooms.get(town_id)
        if not room:
            return
        stale: list[str] = []
        for pid, (ws, _meta) in list(room.items()):
            if pid == exclude_peer:
                continue
            if ws.closed:
                stale.append(pid)
                continue
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(pid)
        for pid in stale:
            self.unregister_ws_peer(town_id, pid)

    def _lock_for(self, town_id: str) -> asyncio.Lock:
        lock = self._locks.get(town_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[town_id] = lock
        return lock

    def list_themes(self) -> list[dict[str, Any]]:
        return list_themes()

    def list_wardrobe(self) -> list[dict[str, Any]]:
        return list_sprite_wardrobe()

    def upload_custom_sprite(self, raw_bytes: bytes) -> dict[str, Any]:
        """Process an uploaded 21-frame green-screen PNG and persist clean transparent assets."""
        sheet_png, portrait_png = process_21frame_greenscreen(raw_bytes)
        sprite_id = f"cs-{secrets.token_hex(6)}"
        out_dir = self.data_dir / "towns" / "custom_sprites" / sprite_id
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "spritesheet.png").write_bytes(sheet_png)
        (out_dir / "portrait.png").write_bytes(portrait_png)
        return {
            "ok": True,
            "spriteId": sprite_id,
            "spriteSheetUrl": f"/api/town/custom-sprites/{sprite_id}/spritesheet.png",
            "portraitUrl": f"/api/town/custom-sprites/{sprite_id}/portrait.png",
        }

    def upload_custom_portrait(self, raw_bytes: bytes) -> dict[str, Any]:
        """Center-crop any uploaded PNG/JPG/WEBP into a crisp 256x256 avatar portrait."""
        portrait_png = process_square_portrait(raw_bytes, size=256)
        pid = f"cp-{secrets.token_hex(6)}"
        out_dir = self.data_dir / "towns" / "custom_portraits"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{pid}.png").write_bytes(portrait_png)
        return {
            "ok": True,
            "portraitId": pid,
            "portraitUrl": f"/api/town/custom-portraits/{pid}.png",
        }

    def get_custom_portrait_path(self, filename: str) -> Path | None:
        clean = "".join(ch for ch in str(filename or "") if ch.isalnum() or ch in {"-", "_", "."})
        if not clean or "/" in clean or ".." in clean or not clean.endswith(".png"):
            return None
        path = self.data_dir / "towns" / "custom_portraits" / clean
        return path if path.is_file() else None

    async def generate_custom_npc(self, *, prompt: str = "", theme_id: str = "mistbrook", language: str = "zh-CN") -> dict[str, Any]:
        return await generate_npc_via_llm(self.config_state, prompt=prompt, theme_id=theme_id, language=language)

    def get_custom_sprite_path(self, sprite_id: str, filename: str) -> Path | None:
        clean_id = "".join(ch for ch in str(sprite_id or "") if ch.isalnum() or ch in {"-", "_"})
        if not clean_id or filename not in {"spritesheet.png", "portrait.png"}:
            return None
        path = self.data_dir / "towns" / "custom_sprites" / clean_id / filename
        return path if path.is_file() else None

    def list_saves(self) -> list[dict[str, Any]]:
        saves = self.storage.list_summaries()
        if not saves:
            for tid, theme_id, seed in (
                ("town-qingyun-official", "qingyun", "QINGYUN-771"),
                ("town-mistbrook-official", "mistbrook", "MISTBROOK-402"),
            ):
                th = get_theme(theme_id)
                starter = generate_town_state(
                    town_id=tid,
                    name=th.get("name", theme_id),
                    seed=seed,
                    biome="valley",
                    theme_id=theme_id,
                )
                self.storage.save_town(starter, event_type="town.created", event_payload={"themeId": theme_id})
            saves = self.storage.list_summaries()
        return saves

    def fork_timeline(self, town_id: str, *, new_name: str = "") -> dict[str, Any]:
        """Clone an existing town state into a new parallel timeline branch (WorldX feature)."""
        clean_id = validate_town_id(town_id)
        source = self.storage.load_town(clean_id)
        if source is None:
            return {"ok": False, "code": "town_not_found"}
        import copy

        cloned = copy.deepcopy(source)
        new_id = f"town-{int(time.time() * 1000):x}-{secrets.token_hex(3)}"
        cloned["id"] = new_id
        cloned["name"] = (str(new_name or "").strip()[:48]) or f"{source.get('name', 'World')} #{int(source.get('tickSeq', 0))}B"
        cloned["createdAt"] = int(time.time() * 1000)
        cloned["updatedAt"] = cloned["createdAt"]
        cloned["shareCode"] = ""
        self.storage.save_town(cloned, event_type="town.forked", event_payload={"parentId": clean_id})
        return {"ok": True, "town": cloned}

    def create_town(
        self,
        *,
        name: str = "",
        seed: str = "",
        biome: str = "valley",
        theme_id: str = "mistbrook",
        lorebook_world_ids: list[str] | None = None,
        player_profile: dict[str, Any] | None = None,
        play_style: str = "cozy",
        import_card_ids: list[str] | None = None,
        play_mode: str = "trpg",
        rule_system: str = "d20",
        doom_ticks: int | None = None,
        avatar_stats: dict[str, Any] | None = None,
        art_style: dict[str, Any] | None = None,
        custom_scenario: dict[str, Any] | None = None,
        adventure_id: str = "",
        custom_lore_entries: list[dict[str, Any]] | None = None,
        custom_npcs: list[dict[str, Any]] | None = None,
        initial_npcs: list[dict[str, Any]] | None = None,
        start_weather: str = "",
        start_minutes: int | None = None,
        custom_map_image_base64: str = "",
        custom_map_asset_url: str = "",
        custom_tmj: dict[str, Any] | None = None,
        initial_props: list[dict[str, Any]] | None = None,
        map_mode: str = "preset",
        asset_pack_id: str = "",
        storyteller: str = "dramatic",
        scenario_kind: str = "",
        hd2d_topology: str = "",
        map_template_id: str = "",
    ) -> dict[str, Any]:
        town_id = f"town-{int(time.time() * 1000):x}-{secrets.token_hex(3)}"
        resolved_scenario = custom_scenario
        if not resolved_scenario and adventure_id:
            resolved_scenario = compile_adventure_to_scenario(self.data_dir, adventure_id)
        state = generate_town_state(
            town_id=town_id,
            name=name,
            seed=seed,
            biome=biome,
            theme_id=theme_id,
            lorebook_world_ids=lorebook_world_ids,
            player_profile=player_profile,
            play_style=play_style,
            play_mode=play_mode,
            rule_system=rule_system,
            doom_ticks=doom_ticks,
            avatar_stats=avatar_stats,
            art_style=art_style,
            custom_scenario=resolved_scenario,
            custom_lore_entries=custom_lore_entries,
            custom_npcs=custom_npcs,
            initial_npcs=initial_npcs,
            start_weather=start_weather,
            start_minutes=start_minutes,
            storyteller=storyteller,
            scenario_kind=scenario_kind,
        )
        if hd2d_topology:
            state["hd2dTopology"] = str(hd2d_topology).strip()
        if str(map_mode or "").strip().lower() == "procedural" and not custom_map_image_base64 and not custom_map_asset_url:
            proc = generate_procedural_map(
                seed=str(state.get("seed") or seed or "SEED-1"),
                theme_id=str(state.get("themeId") or theme_id),
                data_dir=self.data_dir,
                pack_id=str(asset_pack_id or "").strip(),
                extra_building_paths=self.asset_library.get_building_paths(),
            )
            if proc.get("ok"):
                save_custom_zone_map(
                    self.data_dir,
                    state,
                    zone_id="main",
                    zone_name=state["name"],
                    kind="overworld",
                    image_bytes=proc["imageBytes"],
                    tmj_dict=proc["tmj"],
                    world_width=int(proc["worldWidth"]),
                    world_height=int(proc["worldHeight"]),
                )
                state["proceduralWaterStyle"] = proc.get("waterStyle", "")
                state["assetPackId"] = str(asset_pack_id or "").strip()
        elif custom_map_image_base64 or custom_tmj or custom_map_asset_url:
            import base64

            raw_img: bytes | None = None
            if custom_map_image_base64:
                b64 = custom_map_image_base64.split(",", 1)[1] if "," in custom_map_image_base64 else custom_map_image_base64
                try:
                    decoded = base64.b64decode(b64, validate=True)
                    if 0 < len(decoded) <= 16 * 1024 * 1024:
                        raw_img = decoded
                except Exception:
                    raw_img = None
            elif custom_map_asset_url and custom_map_asset_url.startswith("/api/town/custom-assets/"):
                asset_path = self.get_custom_asset_path(custom_map_asset_url.rsplit("/", 1)[-1])
                if asset_path is not None:
                    raw_img = asset_path.read_bytes()

            gw, gh, tw = 80, 45, 24
            if isinstance(custom_tmj, dict) and isinstance(custom_tmj.get("layers"), list):
                tmj_to_save = custom_tmj
                gw = int(custom_tmj.get("width", gw))
                gh = int(custom_tmj.get("height", gh))
                tw = int(custom_tmj.get("tilewidth", tw))
            else:
                walk_data = [
                    1 if (5 <= x < gw - 5 and 6 <= y < gh - 5) else 0
                    for y in range(gh)
                    for x in range(gw)
                ]
                tmj_to_save = {
                    "width": gw,
                    "height": gh,
                    "tilewidth": tw,
                    "tileheight": tw,
                    "orientation": "orthogonal",
                    "type": "map",
                    "version": "1.10",
                    "layers": [
                        {"id": 1, "name": "walkable", "type": "tilelayer", "width": gw, "height": gh, "data": walk_data, "visible": True, "opacity": 1, "x": 0, "y": 0},
                        {"id": 2, "name": "locations", "type": "objectgroup", "objects": [{"id": 1, "name": "main_area", "type": "location", "x": 160, "y": 160, "width": 1600, "height": 760}], "visible": True, "opacity": 1, "x": 0, "y": 0},
                    ],
                }
            if raw_img is not None or isinstance(custom_tmj, dict):
                save_custom_zone_map(
                    self.data_dir,
                    state,
                    zone_id="main",
                    zone_name=state["name"],
                    kind="overworld",
                    image_bytes=raw_img,
                    tmj_dict=tmj_to_save,
                    world_width=gw * tw,
                    world_height=gh * tw,
                )
        for prop_item in (initial_props or [])[:48]:
            if not isinstance(prop_item, dict):
                continue
            mutate_decor_prop(
                state,
                action="add",
                prop_kind=str(prop_item.get("kind") or "bench"),
                label=str(prop_item.get("label") or ""),
                image_url=str(prop_item.get("imageUrl") or ""),
                x=int(prop_item.get("x", 900)),
                y=int(prop_item.get("y", 620)),
                scale=float(prop_item.get("scale", 1.0)),
                rot_y=float(prop_item.get("rotY", 0.0)),
            )
        if map_template_id:
            apply_map_template_to_town(
                self.data_dir,
                state,
                str(map_template_id).strip(),
                replace_existing=not bool(initial_props),
                apply_seed=False,
            )
        imported_any = False
        for card_id in (import_card_ids or [])[:6]:
            npc = instantiate_npc_from_df_card(self.data_dir, str(card_id), state["npcs"])
            if npc is not None:
                state["npcs"].append(npc)
                imported_any = True
        if imported_any:
            state.pop("werewolfGame", None)
            state.pop("battleRoyale", None)
            ensure_scenario_engines(state)
        self.storage.save_town(state, event_type="town.created", event_payload={"themeId": state["themeId"], "seed": state["seed"]})
        return state

    def get_town(self, town_id: str) -> dict[str, Any] | None:
        town = self.storage.load_town(town_id)
        if town is not None:
            ensure_scenario_engines(town)
        return town

    def delete_town(self, town_id: str) -> bool:
        clean_id = validate_town_id(town_id)
        removed = self.storage.delete_town(clean_id)
        if removed:
            self._locks.pop(clean_id, None)
            self._ws_rooms.pop(clean_id, None)
        return removed

    async def execute_command(self, town_id: str, command: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found", "state": None}
            outcome = apply_command(town, command)
            if outcome["ok"]:
                self.storage.save_town(
                    town,
                    event_type=f"cmd.{command.get('type', 'unknown')}",
                    event_payload={"code": outcome["code"], "params": outcome.get("params", {})},
                )
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**outcome, "state": town}

    async def talk_to_npc(
        self,
        town_id: str,
        *,
        npc_id: str,
        message: str,
        language: str = "zh-CN",
    ) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            npc = next((n for n in town.get("npcs") or [] if n.get("id") == npc_id), None)
            if npc is None:
                return {"ok": False, "code": "unknown_npc"}
            lore_snippets = retrieve_lore_snippets(
                self.data_dir,
                list(town.get("lorebookWorldIds") or []),
                f"{npc['name']} {message}",
                custom_entries=list(town.get("customLoreEntries") or []),
            )

        # Execute LLM outside lock so other actions never stall while waiting on network
        llm_result = await generate_npc_dialogue_via_df_llm(
            config_state=self.config_state,
            town=town,
            npc=npc,
            player_message=message,
            lore_snippets=lore_snippets,
            language=language,
        )

        async with self._lock_for(clean_id):
            fresh = self.storage.load_town(clean_id)
            if fresh is None:
                return {"ok": False, "code": "town_not_found"}
            fresh_npc = next((n for n in fresh.get("npcs") or [] if n.get("id") == npc_id), None)
            if fresh_npc is None:
                return {"ok": False, "code": "unknown_npc"}

            if llm_result is not None:
                fresh_npc["mood"] = llm_result["expression"]
                fresh_npc["trust"] = max(0, min(100, int(fresh_npc.get("trust", 50)) + int(llm_result["trustDelta"])))
                if llm_result.get("memoryNote"):
                    mem = fresh_npc.setdefault("memories", [])
                    mem.insert(0, f"Day {fresh['day']}: {llm_result['memoryNote']}")
                    del mem[8:]
                fresh["aiUsage"] = town.get("aiUsage", fresh.get("aiUsage"))
                self.storage.save_town(fresh, event_type="npc.dialogue", event_payload={"npcId": npc_id, "mode": "llm"})
                return {
                    "ok": True,
                    "providerMode": "llm",
                    "model": llm_result.get("model", ""),
                    "reply": llm_result["reply"],
                    "expression": llm_result["expression"],
                    "proposeContract": llm_result["proposeContract"],
                    "loreHitCount": len(lore_snippets),
                    "state": fresh,
                }

            # Deterministic graceful fallback when no AI provider is configured or budget reached
            fresh_npc["trust"] = min(100, int(fresh_npc.get("trust", 50)) + 2)
            self.storage.save_town(fresh, event_type="npc.dialogue", event_payload={"npcId": npc_id, "mode": "fallback"})
            return {
                "ok": True,
                "providerMode": "fallback",
                "model": "",
                "reply": "",
                "expression": str(fresh_npc.get("mood") or "happy"),
                "proposeContract": False,
                "loreHitCount": len(lore_snippets),
                "state": fresh,
            }

    def list_df_lorebooks(self) -> list[dict[str, Any]]:
        return list_df_lorebooks(self.data_dir)

    async def set_lorebook_bindings(self, town_id: str, world_ids: list[str]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            town["lorebookWorldIds"] = [str(w).strip() for w in world_ids if str(w).strip()][:8]
            self.storage.save_town(town, event_type="town.lorebooks_updated")
            return {"ok": True, "state": town}

    def list_df_characters(self) -> list[dict[str, Any]]:
        return list_df_character_cards(self.data_dir)

    async def import_df_character(
        self,
        town_id: str,
        card_id: str,
        *,
        sprite_sheet_url: str = "",
        custom_portrait_url: str = "",
    ) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            existing = town.setdefault("npcs", [])
            if any(n.get("sourceCardId") == card_id for n in existing):
                return {"ok": False, "code": "character_already_in_town", "state": town}
            npc = instantiate_npc_from_df_card(
                self.data_dir,
                card_id,
                existing,
                sprite_sheet_url=sprite_sheet_url,
                custom_portrait_url=custom_portrait_url,
            )
            if npc is None:
                return {"ok": False, "code": "card_not_found", "state": town}
            existing.append(npc)
            self.storage.save_town(town, event_type="town.npc_imported", event_payload={"cardId": card_id, "npcId": npc["id"]})
            await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {"ok": True, "npc": npc, "state": town}

    async def step_world_tick(self, town_id: str, *, language: str = "zh-CN") -> dict[str, Any]:
        """Advance autonomous living world simulation by one dramatic beat."""
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            result = await advance_world_tick(
                town,
                config_state=self.config_state,
                data_dir=self.data_dir,
                language=language,
            )
            if not result.get("ok"):
                return result
            self.storage.save_town(
                town,
                event_type="town.tick",
                event_payload={"tickSeq": town.get("tickSeq", 0), "locationId": result["event"].get("locationId", "")},
            )
            await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return result

    async def sandbox_chat(
        self,
        town_id: str,
        *,
        npc_id: str,
        disguise: str,
        message: str,
        history: list[dict[str, str]],
        language: str = "zh-CN",
    ) -> dict[str, Any]:
        """Isolated WorldX-style Sandbox Chat (read-only against main town save)."""
        clean_id = validate_town_id(town_id)
        town = self.storage.load_town(clean_id)
        if town is None:
            return {"ok": False, "code": "town_not_found"}
        return await run_sandbox_chat(
            town,
            config_state=self.config_state,
            data_dir=self.data_dir,
            npc_id=npc_id,
            disguise=disguise,
            message=message,
            history=history,
            language=language,
        )

    # ── TRPG Gameplay Engine ─────────────────────────────────────────────

    async def execute_skill_check(
        self,
        town_id: str,
        *,
        target_type: str,
        target_id: str,
        skill: str,
        approach_text: str = "",
    ) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            result = perform_skill_check(
                town,
                target_type=target_type,
                target_id=target_id,
                skill=skill,
                approach_text=approach_text,
            )
            if result.get("ok"):
                self.storage.save_town(
                    town,
                    event_type="town.skill_check",
                    event_payload={"skill": skill, "outcome": result["check"]["outcome"]},
                )
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**result, "state": town}

    async def resolve_case(
        self,
        town_id: str,
        *,
        accused_npc_id: str,
        motive_note: str = "",
    ) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            result = resolve_accusation(
                town,
                accused_npc_id=accused_npc_id,
                motive_note=motive_note,
            )
            if result.get("ok"):
                self.storage.save_town(
                    town,
                    event_type="town.case_resolved",
                    event_payload={"endingKey": result["ending"]["endingKey"]},
                )
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**result, "state": town}

    # ── World Forge, 4-Source Lore, Plots, Multi-Zone & Visiting ─────────

    def list_df_adventures(self) -> list[dict[str, Any]]:
        return list_df_adventures(self.data_dir)

    def get_ai_status(self) -> dict[str, Any]:
        return get_town_ai_status(self.config_state)

    async def test_ai_provider(self, provider_ref: str) -> dict[str, Any]:
        return await test_canonical_provider(self.config_state, provider_ref=provider_ref)

    def parse_lore_upload(self, raw_text: str, *, filename: str = "") -> list[dict[str, Any]]:
        return parse_imported_lore_text(raw_text, filename=filename)

    async def generate_lore_entries(self, *, topic: str, style_hint: str = "", language: str = "zh-CN") -> dict[str, Any]:
        return await generate_lore_via_llm(self.config_state, topic=topic, style_hint=style_hint, language=language)

    async def generate_custom_scenario(self, *, prompt: str, theme_id: str = "mistbrook", language: str = "zh-CN") -> dict[str, Any]:
        return await generate_scenario_via_llm(self.config_state, prompt=prompt, theme_id=theme_id, language=language)

    async def save_custom_lore(self, town_id: str, entries: list[dict[str, Any]]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            cleaned: list[dict[str, Any]] = []
            for idx, item in enumerate(entries[:80]):
                if not isinstance(item, dict):
                    continue
                content = str(item.get("content") or "").strip()[:1200]
                if not content:
                    continue
                raw_kw = item.get("keywords") or []
                kws = (
                    [k.strip()[:40] for k in raw_kw.split(",") if k.strip()][:12]
                    if isinstance(raw_kw, str)
                    else [str(k).strip()[:40] for k in raw_kw if str(k).strip()][:12]
                )
                cleaned.append(
                    {
                        "id": str(item.get("id") or f"lore-{secrets.token_hex(4)}"),
                        "title": str(item.get("title") or f"Entry {idx + 1}").strip()[:80],
                        "keywords": kws,
                        "content": content,
                        "source": str(item.get("source") or "manual")[:20],
                    }
                )
            town["customLoreEntries"] = cleaned
            self.storage.save_town(town, event_type="town.custom_lore_updated")
            return {"ok": True, "state": town}

    async def upgrade_plot(self, town_id: str, plot_id: str) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = upgrade_building_plot(town, plot_id)
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.plot_upgraded", event_payload={"plotId": plot_id})
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def override_plot_image(self, town_id: str, plot_id: str, raw_bytes: bytes, *, style_tag: str = "") -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = apply_plot_custom_image(self.data_dir, town, plot_id, raw_bytes, style_tag=style_tag)
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.plot_image_updated", event_payload={"plotId": plot_id})
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def update_decor_prop(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = mutate_decor_prop(
                town,
                action=str(payload.get("action") or "add"),
                prop_id=str(payload.get("id") or ""),
                prop_kind=str(payload.get("kind") or payload.get("propKind") or "bench"),
                label=str(payload.get("label") or ""),
                image_url=str(payload.get("imageUrl") or ""),
                x=int(payload.get("x", 800)),
                y=int(payload.get("y", 600)),
                scale=float(payload.get("scale", 1.0)),
                rot_y=float(payload.get("rotY", 0.0)),
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.decor_updated")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    def list_map_templates(self) -> list[dict[str, Any]]:
        return list_map_templates(self.data_dir)

    def save_map_template(self, payload: dict[str, Any]) -> dict[str, Any]:
        town_id = str(payload.get("townId") or "").strip()
        decor_props = payload.get("props") if isinstance(payload.get("props"), list) else None
        topology = str(payload.get("topology") or "").strip()
        seed = str(payload.get("seed") or "").strip()
        theme_id = str(payload.get("themeId") or "").strip()
        if town_id and decor_props is None:
            clean_tid = validate_town_id(town_id)
            town = self.storage.load_town(clean_tid)
            if town is not None:
                active_zone = str(town.get("activeZoneId") or "main")
                decor_props = [
                    p for p in (town.get("decorProps") or [])
                    if str(p.get("zoneId") or "main") == active_zone
                ]
                topology = topology or str(town.get("hd2dTopology") or "river_valley")
                seed = seed or str(town.get("seed") or "")
                theme_id = theme_id or str(town.get("themeId") or "")
        return save_map_template(
            self.data_dir,
            name=str(payload.get("name") or ""),
            description=str(payload.get("description") or ""),
            theme_id=theme_id,
            topology=topology or "river_valley",
            seed=seed,
            decor_props=decor_props or [],
            template_id=str(payload.get("id") or ""),
        )

    def delete_map_template(self, template_id: str) -> dict[str, Any]:
        return delete_map_template(self.data_dir, template_id)

    async def apply_map_template(
        self,
        town_id: str,
        *,
        template_id: str,
        replace_existing: bool = True,
        apply_seed: bool = False,
    ) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = apply_map_template_to_town(
                self.data_dir,
                town,
                template_id,
                replace_existing=replace_existing,
                apply_seed=apply_seed,
            )
            if res.get("ok"):
                self.storage.save_town(
                    town,
                    event_type="town.map_template_applied",
                    event_payload={"templateId": template_id},
                )
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def save_zone_map(
        self,
        town_id: str,
        *,
        zone_id: str,
        zone_name: str,
        kind: str,
        image_bytes: bytes | None,
        tmj_dict: dict[str, Any],
        world_width: int,
        world_height: int,
    ) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = save_custom_zone_map(
                self.data_dir,
                town,
                zone_id=zone_id,
                zone_name=zone_name,
                kind=kind,
                image_bytes=image_bytes,
                tmj_dict=tmj_dict,
                world_width=world_width,
                world_height=world_height,
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.zone_saved", event_payload={"zoneId": zone_id})
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def switch_zone(self, town_id: str, zone_id: str) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = switch_active_zone(town, zone_id)
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.zone_switched", event_payload={"zoneId": zone_id})
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def invite_visitor(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = invite_visitor_card(
                town,
                name=str(payload.get("name") or ""),
                origin_town=str(payload.get("originTown") or ""),
                note=str(payload.get("note") or ""),
                sprite_sheet_url=str(payload.get("spriteSheetUrl") or ""),
                portrait_url=str(payload.get("portraitUrl") or ""),
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.visitor_arrived")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    def get_custom_asset_path(self, filename: str) -> Path | None:
        clean = "".join(ch for ch in str(filename or "") if ch.isalnum() or ch in {"-", "_", "."})
        if not clean or "/" in clean or ".." in clean or not clean.endswith(".png"):
            return None
        path = self.data_dir / "towns" / "custom_assets" / clean
        return path if path.is_file() else None

    def get_custom_map_path(self, map_id: str, filename: str) -> Path | None:
        clean_id = "".join(ch for ch in str(map_id or "") if ch.isalnum() or ch in {"-", "_"})
        if not clean_id or filename not in {"background.png", "map.tmj"}:
            return None
        path = self.data_dir / "towns" / "custom_maps" / clean_id / filename
        return path if path.is_file() else None

    # ── v5 Living Engine: Bulletin Board, Storyteller & Cast Gene-Forge ──

    def generate_cast_ensemble(
        self,
        *,
        seed: str = "",
        count: int = 6,
        theme_id: str = "qingyun",
        language: str = "zh-CN",
    ) -> list[dict[str, Any]]:
        return generate_procedural_cast(
            seed or secrets.token_hex(4),
            count=count,
            theme_id=theme_id,
            language=language,
        )

    async def post_bulletin(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = post_bulletin_note(
                town,
                author_name=str(payload.get("authorName") or (town.get("playerProfile") or {}).get("name") or "Traveler"),
                author_id="player",
                title=str(payload.get("title") or ""),
                content=str(payload.get("content") or ""),
                is_anonymous=bool(payload.get("isAnonymous", False)),
                is_rumor=bool(payload.get("isRumor", False)),
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.bulletin_posted")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def set_storyteller(self, town_id: str, storyteller: str) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        clean_st = str(storyteller or "dramatic").strip().lower()
        if clean_st not in VALID_STORYTELLERS:
            return {"ok": False, "code": "invalid_storyteller"}
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            hydrate_living_state(town, storyteller=clean_st)
            self.storage.save_town(town, event_type="town.storyteller_updated", event_payload={"storyteller": clean_st})
            await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {"ok": True, "storyteller": clean_st, "state": town}

    # ── v5 Phase 2 & 3: Multi-Scenario Engines, Deep Social Links & Smart Auto-Walkable ──

    def auto_extract_walkable_map(self, raw_bytes: bytes, *, grid_w: int = 80, grid_h: int = 45) -> dict[str, Any]:
        return extract_walkable_from_image(raw_bytes, grid_w=grid_w, grid_h=grid_h)

    async def switch_scenario_kind(self, town_id: str, scenario_kind: str) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = set_scenario_kind(town, scenario_kind)
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.scenario_kind_updated", event_payload={"scenarioKind": res["scenarioKind"]})
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def confront_npc(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = confront_npc_with_clue(
                town,
                npc_id=str(payload.get("npcId") or ""),
                clue_id=str(payload.get("clueId") or ""),
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.confrontation")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def run_council_action(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = advance_council_vote(
                town,
                action=str(payload.get("action") or "next_phase"),
                candidate_id=str(payload.get("candidateId") or ""),
                target_npc_id=str(payload.get("targetNpcId") or ""),
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.council_updated")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def run_relic_action(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = interact_relic_hunt(
                town,
                action=str(payload.get("action") or "trade"),
                target_npc_id=str(payload.get("targetNpcId") or ""),
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.relic_updated")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def run_werewolf_action(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            raw_hide = payload.get("hideRoles")
            res = advance_werewolf_game(
                town,
                action=str(payload.get("action") or "next_phase"),
                target_npc_id=str(payload.get("targetNpcId") or ""),
                hide_roles=bool(raw_hide) if isinstance(raw_hide, bool) else None,
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.werewolf_updated")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def run_battle_royale_action(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = advance_battle_royale(
                town,
                action=str(payload.get("action") or "advance_ring"),
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.battle_royale_updated")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def update_social_link(self, town_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            raw_min = payload.get("targetMinutes")
            target_minutes = int(raw_min) if isinstance(raw_min, (int, float)) else None
            res = set_social_link(
                town,
                action=str(payload.get("action") or ""),
                npc_id=str(payload.get("npcId") or ""),
                location_id=str(payload.get("locationId") or ""),
                target_minutes=target_minutes,
            )
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.social_link_updated")
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def clear_plot_image(self, town_id: str, plot_id: str) -> dict[str, Any]:
        clean_id = validate_town_id(town_id)
        async with self._lock_for(clean_id):
            town = self.storage.load_town(clean_id)
            if town is None:
                return {"ok": False, "code": "town_not_found"}
            res = clear_plot_custom_image(town, plot_id)
            if res.get("ok"):
                self.storage.save_town(town, event_type="town.plot_image_cleared", event_payload={"plotId": plot_id})
                await self.broadcast_ws(clean_id, {"type": "state_sync", "state": town})
            return {**res, "state": town}

    async def generate_art(self, payload: dict[str, Any]) -> dict[str, Any]:
        res = await generate_town_art(
            self.config_state,
            self.data_dir,
            kind=str(payload.get("kind") or "portrait"),
            prompt=str(payload.get("prompt") or ""),
            style_hint=str(payload.get("styleHint") or ""),
            prop_kind=str(payload.get("propKind") or ""),
            extra_instructions=str(payload.get("extraInstructions") or ""),
        )
        # Automatically archive newly generated buildings & props into the cross-save Personal Asset Library!
        if res.get("ok") and res.get("kind") in {"building", "prop"} and res.get("assetUrl"):
            fname = str(res["assetUrl"]).rsplit("/", 1)[-1]
            fp = self.get_custom_asset_path(fname)
            if fp is not None:
                lib_res = self.asset_library.add_item(
                    category=str(res["kind"]),
                    name=str(payload.get("prompt") or payload.get("propKind") or res["kind"])[:36],
                    raw_bytes=fp.read_bytes(),
                    prop_kind=str(payload.get("propKind") or ""),
                    is_night_light=str(payload.get("propKind") or "") in {"campfire", "lantern_post"},
                    style_tag=str(payload.get("styleHint") or "")[:36],
                )
                if lib_res.get("ok"):
                    res["libraryItem"] = lib_res["item"]
        return res

    # ── v6 Stage B & C: Seeded 2K Procedural Map Preview + Cross-Save Asset Library & .zip Packs ──

    def preview_procedural_map(self, *, seed: str, theme_id: str = "qingyun", pack_id: str = "") -> dict[str, Any]:
        import base64
        import io
        from PIL import Image

        proc = generate_procedural_map(
            seed=str(seed or "SEED-1"),
            theme_id=str(theme_id or "qingyun"),
            data_dir=self.data_dir,
            pack_id=str(pack_id or "").strip(),
            extra_building_paths=self.asset_library.get_building_paths(),
        )
        im = Image.open(io.BytesIO(proc["imageBytes"])).convert("RGB")
        im.thumbnail((640, 360), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return {
            "ok": True,
            "waterStyle": proc["waterStyle"],
            "buildingCount": proc["buildingCount"],
            "previewDataUrl": f"data:image/jpeg;base64,{b64}",
        }

    def list_asset_library(self) -> dict[str, Any]:
        return self.asset_library.list_all()

    def add_library_asset(
        self,
        *,
        category: str,
        name: str,
        raw_bytes: bytes,
        prop_kind: str = "",
        indoor: bool = True,
        is_night_light: bool = False,
        style_tag: str = "",
    ) -> dict[str, Any]:
        return self.asset_library.add_item(
            category=category,
            name=name,
            raw_bytes=raw_bytes,
            prop_kind=prop_kind,
            indoor=indoor,
            is_night_light=is_night_light,
            style_tag=style_tag,
        )

    def delete_library_asset(self, item_id: str) -> dict[str, Any]:
        return self.asset_library.delete_item(item_id)

    def get_library_file_path(self, filename: str) -> Path | None:
        return self.asset_library.get_item_file_path(filename)

    def import_asset_pack_zip(self, zip_bytes: bytes) -> dict[str, Any]:
        return self.asset_library.import_pack_zip(zip_bytes)

    def export_asset_pack_zip(self, *, pack_name: str = "My Town Pack", author: str = "Creator") -> bytes:
        return self.asset_library.export_personal_pack_zip(pack_name=pack_name, author=author)
