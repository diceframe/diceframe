"""HTTP & WebSocket routes for DiceFrame Worlds (/api/town/* and /ws/town/*)."""

from __future__ import annotations

import secrets
from typing import Any

from aiohttp import WSMsgType, web

from src.town.service import TOWN_SERVICE_KEY, TownService
from src.webui.request_language import resolved_language
from src.webui.routes._common import require_content_owner


def _get_service(request: web.Request) -> TownService:
    return request.app[TOWN_SERVICE_KEY]


async def _read_json_dict(request: web.Request) -> dict[str, Any] | None:
    try:
        body = await request.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


_HOST_ONLY_COMMANDS = frozenset({
    "toggle_sandbox",
    "sandbox_brush",
    "god_event",
    "whisper",
    "update_hd2d_world",
    "update_npc_profile",
    "update_player_profile",
    "toggle_weather",
    "sleep",
})


def _is_share_guest(request: web.Request) -> bool:
    """True when the caller is authenticated solely via a town share code rather than as content owner."""
    share = str(request.query.get("share") or request.headers.get("X-Town-Share") or "").strip()
    if not share:
        return False
    return require_content_owner(request) is not None


def _require_town_access(request: web.Request, town_id: str) -> web.Response | None:
    """Allow either the host owner or an invited friend presenting a valid town share code."""
    share = str(request.query.get("share") or request.headers.get("X-Town-Share") or "").strip()
    if share and _get_service(request).verify_share_code(town_id, share):
        return None
    return require_content_owner(request)


async def api_town_themes(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, "themes": _get_service(request).list_themes()})


async def api_town_list_saves(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, "saves": _get_service(request).list_saves()})


async def api_town_create_save(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    raw_lorebooks = body.get("lorebookWorldIds")
    lorebook_ids = [str(x) for x in raw_lorebooks] if isinstance(raw_lorebooks, list) else []
    raw_cards = body.get("importCardIds")
    card_ids = [str(x) for x in raw_cards] if isinstance(raw_cards, list) else []
    player_profile = body.get("playerProfile") if isinstance(body.get("playerProfile"), dict) else None
    avatar_stats = body.get("avatarStats") if isinstance(body.get("avatarStats"), dict) else None
    art_style = body.get("artStyle") if isinstance(body.get("artStyle"), dict) else None
    custom_scenario = body.get("customScenario") if isinstance(body.get("customScenario"), dict) else None
    custom_lore = body.get("customLoreEntries") if isinstance(body.get("customLoreEntries"), list) else None
    custom_npcs = body.get("customNpcs") if isinstance(body.get("customNpcs"), list) else None
    initial_npcs = body.get("initialNpcs") if isinstance(body.get("initialNpcs"), list) else None
    raw_doom = body.get("doomTicks")
    doom_ticks = int(raw_doom) if isinstance(raw_doom, (int, float)) else None
    raw_mins = body.get("startMinutes")
    start_minutes = int(raw_mins) if isinstance(raw_mins, (int, float)) else None
    custom_tmj = body.get("customTmj") if isinstance(body.get("customTmj"), dict) else None
    initial_props = body.get("initialProps") if isinstance(body.get("initialProps"), list) else None
    town = _get_service(request).create_town(
        name=str(body.get("name") or ""),
        seed=str(body.get("seed") or ""),
        biome=str(body.get("biome") or "valley"),
        theme_id=str(body.get("themeId") or "mistbrook"),
        lorebook_world_ids=lorebook_ids,
        player_profile=player_profile,
        play_style=str(body.get("playStyle") or "cozy"),
        import_card_ids=card_ids,
        play_mode=str(body.get("playMode") or "trpg"),
        rule_system=str(body.get("ruleSystem") or "d20"),
        doom_ticks=doom_ticks,
        avatar_stats=avatar_stats,
        art_style=art_style,
        custom_scenario=custom_scenario,
        adventure_id=str(body.get("adventureId") or "").strip(),
        custom_lore_entries=custom_lore,
        custom_npcs=custom_npcs,
        initial_npcs=initial_npcs,
        start_weather=str(body.get("startWeather") or "").strip(),
        start_minutes=start_minutes,
        custom_map_image_base64=str(body.get("customMapImageBase64") or "").strip(),
        custom_map_asset_url=str(body.get("customMapAssetUrl") or "").strip(),
        custom_tmj=custom_tmj,
        initial_props=initial_props,
        map_mode=str(body.get("mapMode") or "preset").strip(),
        asset_pack_id=str(body.get("assetPackId") or "").strip(),
        storyteller=str(body.get("storyteller") or "dramatic").strip(),
        scenario_kind=str(body.get("scenarioKind") or "").strip(),
        hd2d_topology=str(body.get("hd2dTopology") or "").strip(),
        map_template_id=str(body.get("mapTemplateId") or "").strip(),
    )
    return web.json_response({"ok": True, "town": town}, status=201)


async def api_town_get_save(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    town = _get_service(request).get_town(town_id)
    if town is None:
        return web.json_response({"ok": False, "error_code": "town_not_found"}, status=404)
    return web.json_response({"ok": True, "town": town})


async def api_town_delete_save(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    try:
        removed = _get_service(request).delete_town(request.match_info["town_id"])
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    if not removed:
        return web.json_response({"ok": False, "error_code": "town_not_found"}, status=404)
    return web.json_response({"ok": True})


async def api_town_command(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    # Guests via share link (query or X-Town-Share header) cannot invoke host-only mutations or budget resets
    if _is_share_guest(request) and str(body.get("type") or "").strip().lower() in _HOST_ONLY_COMMANDS:
        return web.json_response({"ok": False, "error_code": "owner_required"}, status=403)
    try:
        result = await _get_service(request).execute_command(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if result.get("ok") else (404 if result.get("code") == "town_not_found" else 400)
    return web.json_response(result, status=status)


async def api_town_dialogue(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    npc_id = str(body.get("npcId") or "").strip()
    message = str(body.get("message") or "").strip()
    if not npc_id or not message:
        return web.json_response({"ok": False, "error_code": "missing_dialogue_fields"}, status=400)
    language = resolved_language(request, body.get("language") or request.get("language"))
    try:
        result = await _get_service(request).talk_to_npc(
            town_id,
            npc_id=npc_id,
            message=message,
            language=language,
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if result.get("ok") else 404
    return web.json_response(result, status=status)


async def api_town_share(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    try:
        result = await _get_service(request).enable_or_rotate_share_code(
            request.match_info["town_id"],
            disable=bool(body.get("disable", False)),
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if result.get("ok") else 404
    return web.json_response(result, status=status)


async def api_town_df_lorebooks(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, "lorebooks": _get_service(request).list_df_lorebooks()})


async def api_town_set_lorebooks(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    raw = body.get("lorebookWorldIds")
    ids = [str(x) for x in raw] if isinstance(raw, list) else []
    try:
        result = await _get_service(request).set_lorebook_bindings(request.match_info["town_id"], ids)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if result.get("ok") else 404
    return web.json_response(result, status=status)


async def api_town_df_characters(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, "characters": _get_service(request).list_df_characters()})


async def api_town_import_character(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    card_id = str(body.get("cardId") or "").strip()
    if not card_id:
        return web.json_response({"ok": False, "error_code": "missing_card_id"}, status=400)
    sprite_sheet_url = str(body.get("spriteSheetUrl") or "").strip()
    custom_portrait_url = str(body.get("customPortraitUrl") or "").strip()
    try:
        result = await _get_service(request).import_df_character(
            request.match_info["town_id"],
            card_id,
            sprite_sheet_url=sprite_sheet_url,
            custom_portrait_url=custom_portrait_url,
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if result.get("ok") else 400
    return web.json_response(result, status=status)


async def api_town_wardrobe(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, "wardrobe": _get_service(request).list_wardrobe()})


async def api_town_fork_timeline(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    try:
        result = _get_service(request).fork_timeline(
            request.match_info["town_id"],
            new_name=str(body.get("name") or ""),
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 201 if result.get("ok") else 404
    return web.json_response(result, status=status)


async def _read_image_upload(request: web.Request, max_bytes: int) -> tuple[bytes | None, dict[str, Any]]:
    """Accept either authenticated JSON {imageBase64, ...} or raw image bytes."""
    ctype = str(request.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype:
        body = await _read_json_dict(request) or {}
        raw_b64 = str(body.get("imageBase64") or "").strip()
        if "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        if not raw_b64:
            return None, body
        import base64

        try:
            raw = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return None, body
        return (raw if 0 < len(raw) <= max_bytes else None), body
    raw = await request.read()
    return (raw if 0 < len(raw) <= max_bytes else None), {}


async def api_town_upload_custom_sprite(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    raw, _ = await _read_image_upload(request, 12 * 1024 * 1024)
    if not raw:
        return web.json_response({"ok": False, "error_code": "invalid_image_size"}, status=400)
    try:
        res = _get_service(request).upload_custom_sprite(raw)
    except Exception:
        return web.json_response({"ok": False, "error_code": "invalid_image_data"}, status=400)
    return web.json_response(res, status=201)


async def api_town_get_custom_sprite(request: web.Request) -> web.StreamResponse:
    path = _get_service(request).get_custom_sprite_path(
        request.match_info["sprite_id"],
        request.match_info["filename"],
    )
    if path is None:
        return web.json_response({"ok": False, "error_code": "not_found"}, status=404)
    return web.FileResponse(path)


async def api_town_export_character(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    npc_id = str(body.get("npcId") or "").strip()
    card = _get_service(request).export_npc_as_df_card(request.match_info["town_id"], npc_id)
    if card is None:
        return web.json_response({"ok": False, "error_code": "unknown_npc"}, status=404)
    return web.json_response({"ok": True, "card": card})


async def api_town_tick(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    language = resolved_language(request, body.get("language") or request.get("language"))
    try:
        result = await _get_service(request).step_world_tick(town_id, language=language)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if result.get("ok") else (404 if result.get("code") == "town_not_found" else 400)
    return web.json_response(result, status=status)


async def api_town_sandbox_chat(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    npc_id = str(body.get("npcId") or "").strip()
    message = str(body.get("message") or "").strip()
    if not npc_id or not message:
        return web.json_response({"ok": False, "error_code": "missing_dialogue_fields"}, status=400)
    disguise = str(body.get("disguise") or "Mysterious Traveler").strip()[:48]
    raw_history = body.get("history")
    sliced_history = raw_history[-12:] if isinstance(raw_history, list) else []
    history = [
        {"role": str(item.get("role") or "user")[:16], "content": str(item.get("content") or "")[:360]}
        for item in sliced_history
        if isinstance(item, dict)
    ]
    language = resolved_language(request, body.get("language") or request.get("language"))
    try:
        result = await _get_service(request).sandbox_chat(
            town_id,
            npc_id=npc_id,
            disguise=disguise,
            message=message,
            history=history,
            language=language,
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if result.get("ok") else 404
    return web.json_response(result, status=status)


async def api_town_ws_ticket(request: web.Request) -> web.Response:
    """Mint a single-use short-lived WebSocket ticket for the authenticated host."""
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    town_id = request.match_info["town_id"]
    service = _get_service(request)
    if service.get_town(town_id) is None:
        return web.json_response({"ok": False, "error_code": "town_not_found"}, status=404)
    try:
        ticket = service.issue_ws_ticket(town_id)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response({"ok": True, "ticket": ticket})


async def ws_town_room(request: web.Request) -> web.StreamResponse:
    """Real-time single-port WebSocket sync for multiplayer peers & live state updates."""
    town_id = request.match_info["town_id"]
    service = _get_service(request)
    ws_ticket = str(request.query.get("ticket") or "").strip()
    if not (ws_ticket and service.consume_ws_ticket(town_id, ws_ticket)):
        denied = _require_town_access(request, town_id)
        if denied is not None:
            return denied

    town = service.get_town(town_id)
    if town is None:
        return web.json_response({"ok": False, "error_code": "town_not_found"}, status=404)

    ws = web.WebSocketResponse(heartbeat=25.0)
    await ws.prepare(request)

    peer_id = secrets.token_hex(6)
    nickname = str(request.query.get("name") or ("Host" if not request.query.get("share") else f"Guest-{peer_id[:4]}"))[:20]
    colors = ("#4ade80", "#60a5fa", "#f472b6", "#facc15", "#c084fc")
    meta = {
        "peerId": peer_id,
        "name": nickname,
        "color": colors[int(peer_id[:2], 16) % len(colors)],
        "tx": int(town.get("playerTx", 7)),
        "ty": int(town.get("playerTy", 11)),
    }
    service.register_ws_peer(town_id, peer_id, ws, meta)

    try:
        await ws.send_json({"type": "welcome", "peerId": peer_id, "peers": service.list_ws_peers(town_id)})
        await service.broadcast_ws(town_id, {"type": "peers_updated", "peers": service.list_ws_peers(town_id)}, exclude_peer=peer_id)

        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    data = msg.json()
                except Exception:
                    continue
                if isinstance(data, dict) and data.get("type") == "move":
                    try:
                        next_tx = max(0, min(120, int(data.get("tx", meta["tx"]))))
                        next_ty = max(0, min(120, int(data.get("ty", meta["ty"]))))
                    except (TypeError, ValueError):
                        continue
                    meta["tx"] = next_tx
                    meta["ty"] = next_ty
                    await service.broadcast_ws(
                        town_id,
                        {"type": "peer_moved", "peerId": peer_id, "tx": meta["tx"], "ty": meta["ty"]},
                        exclude_peer=peer_id,
                    )
    finally:
        service.unregister_ws_peer(town_id, peer_id)
        await service.broadcast_ws(town_id, {"type": "peers_updated", "peers": service.list_ws_peers(town_id)})

    return ws


async def api_town_skill_check(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    try:
        res = await _get_service(request).execute_skill_check(
            town_id,
            target_type=str(body.get("targetType") or "scene"),
            target_id=str(body.get("targetId") or "town_square"),
            skill=str(body.get("skill") or "perception"),
            approach_text=str(body.get("approach") or ""),
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if res.get("ok") else (404 if res.get("code") == "town_not_found" else 400)
    return web.json_response(res, status=status)


async def api_town_resolve_case(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    try:
        res = await _get_service(request).resolve_case(
            town_id,
            accused_npc_id=str(body.get("accusedNpcId") or ""),
            motive_note=str(body.get("motiveNote") or ""),
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    status = 200 if res.get("ok") else (404 if res.get("code") == "town_not_found" else 400)
    return web.json_response(res, status=status)


async def api_town_df_adventures(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, "adventures": _get_service(request).list_df_adventures()})


async def api_town_ai_status(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response(_get_service(request).get_ai_status())


async def api_town_ai_test(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    ref = str(body.get("providerRef") or "").strip()
    if not ref:
        return web.json_response({"ok": False, "code": "missing_provider_ref"}, status=400)
    res = await _get_service(request).test_ai_provider(ref)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_parse_lore(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    entries = _get_service(request).parse_lore_upload(
        str(body.get("text") or ""),
        filename=str(body.get("filename") or ""),
    )
    return web.json_response({"ok": True, "entries": entries})


async def api_town_generate_lore(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    res = await _get_service(request).generate_lore_entries(
        topic=str(body.get("topic") or ""),
        style_hint=str(body.get("styleHint") or ""),
        language=resolved_language(request, body.get("language")),
    )
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_generate_scenario(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    res = await _get_service(request).generate_custom_scenario(
        prompt=str(body.get("prompt") or ""),
        theme_id=str(body.get("themeId") or "mistbrook"),
        language=resolved_language(request, body.get("language")),
    )
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_save_custom_lore(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    entries = body.get("entries") if isinstance(body.get("entries"), list) else []
    try:
        res = await _get_service(request).save_custom_lore(request.match_info["town_id"], entries)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 404)


async def api_town_upgrade_plot(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    plot_id = str(body.get("plotId") or "").strip()
    try:
        res = await _get_service(request).upgrade_plot(request.match_info["town_id"], plot_id)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_override_plot_image(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    plot_id = str(request.match_info["plot_id"] or "").strip()
    raw, body = await _read_image_upload(request, 12 * 1024 * 1024)
    if not raw:
        return web.json_response({"ok": False, "error_code": "invalid_image_size"}, status=400)
    style_tag = str(body.get("styleTag") or request.query.get("styleTag") or "")
    try:
        res = await _get_service(request).override_plot_image(
            request.match_info["town_id"], plot_id, raw, style_tag=style_tag
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    except Exception:
        return web.json_response({"ok": False, "error_code": "invalid_image_data"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_clear_plot_image(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    plot_id = str(request.match_info["plot_id"] or "").strip()
    try:
        res = await _get_service(request).clear_plot_image(request.match_info["town_id"], plot_id)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_decor_props(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    try:
        res = await _get_service(request).update_decor_prop(request.match_info["town_id"], body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_save_zone_map(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    import base64

    image_bytes: bytes | None = None
    b64 = str(body.get("imageBase64") or "").strip()
    if b64:
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        try:
            image_bytes = base64.b64decode(b64, validate=True)
        except Exception:
            return web.json_response({"ok": False, "error_code": "invalid_image_data"}, status=400)
        if len(image_bytes) > 16 * 1024 * 1024:
            return web.json_response({"ok": False, "error_code": "invalid_image_size"}, status=400)
    tmj_dict = body.get("tmj") if isinstance(body.get("tmj"), dict) else {}
    try:
        res = await _get_service(request).save_zone_map(
            request.match_info["town_id"],
            zone_id=str(body.get("zoneId") or "custom"),
            zone_name=str(body.get("zoneName") or "Custom Zone"),
            kind=str(body.get("kind") or "overworld"),
            image_bytes=image_bytes,
            tmj_dict=tmj_dict,
            world_width=int(body.get("worldWidth", 2048)),
            world_height=int(body.get("worldHeight", 1152)),
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_switch_zone(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    try:
        res = await _get_service(request).switch_zone(town_id, str(body.get("zoneId") or "main"))
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_invite_visitor(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    try:
        res = await _get_service(request).invite_visitor(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_get_custom_asset(request: web.Request) -> web.StreamResponse:
    path = _get_service(request).get_custom_asset_path(request.match_info["filename"])
    if path is None:
        return web.json_response({"ok": False, "error_code": "not_found"}, status=404)
    return web.FileResponse(path)


async def api_town_get_custom_map(request: web.Request) -> web.StreamResponse:
    path = _get_service(request).get_custom_map_path(
        request.match_info["map_id"], request.match_info["filename"]
    )
    if path is None:
        return web.json_response({"ok": False, "error_code": "not_found"}, status=404)
    return web.FileResponse(path)


async def api_town_upload_custom_portrait(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    raw, _ = await _read_image_upload(request, 10 * 1024 * 1024)
    if not raw:
        return web.json_response({"ok": False, "error_code": "invalid_image_size"}, status=400)
    try:
        res = _get_service(request).upload_custom_portrait(raw)
    except Exception:
        return web.json_response({"ok": False, "error_code": "invalid_image_data"}, status=400)
    return web.json_response(res, status=201)


async def api_town_get_custom_portrait(request: web.Request) -> web.StreamResponse:
    path = _get_service(request).get_custom_portrait_path(request.match_info["filename"])
    if path is None:
        return web.json_response({"ok": False, "error_code": "not_found"}, status=404)
    return web.FileResponse(path)


async def api_town_generate_npc(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    res = await _get_service(request).generate_custom_npc(
        prompt=str(body.get("prompt") or ""),
        theme_id=str(body.get("themeId") or "mistbrook"),
        language=resolved_language(request, body.get("language")),
    )
    return web.json_response(res)


async def api_town_generate_cast(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    cast = _get_service(request).generate_cast_ensemble(
        seed=str(body.get("seed") or ""),
        count=int(body.get("count", 6)),
        theme_id=str(body.get("themeId") or "qingyun"),
        language=resolved_language(request, body.get("language")),
    )
    return web.json_response({"ok": True, "cast": cast})


async def api_town_post_bulletin(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    try:
        res = await _get_service(request).post_bulletin(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_set_storyteller(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    try:
        res = await _get_service(request).set_storyteller(
            request.match_info["town_id"],
            str(body.get("storyteller") or "dramatic"),
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_set_scenario_kind(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    try:
        res = await _get_service(request).switch_scenario_kind(
            request.match_info["town_id"],
            str(body.get("scenarioKind") or "mystery"),
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_confront(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    try:
        res = await _get_service(request).confront_npc(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_council(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    if _is_share_guest(request) and str(body.get("action") or "").strip().lower() in {"reset", "start"}:
        return web.json_response({"ok": False, "error_code": "owner_required"}, status=403)
    try:
        res = await _get_service(request).run_council_action(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_relic(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    try:
        res = await _get_service(request).run_relic_action(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_werewolf(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    if _is_share_guest(request) and str(body.get("action") or "").strip().lower() in {"reset", "toggle_hide"}:
        return web.json_response({"ok": False, "error_code": "owner_required"}, status=403)
    try:
        res = await _get_service(request).run_werewolf_action(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_battle_royale(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    if _is_share_guest(request) and str(body.get("action") or "").strip().lower() == "reset":
        return web.json_response({"ok": False, "error_code": "owner_required"}, status=403)
    try:
        res = await _get_service(request).run_battle_royale_action(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_social_link(request: web.Request) -> web.Response:
    town_id = request.match_info["town_id"]
    denied = _require_town_access(request, town_id)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    try:
        res = await _get_service(request).update_social_link(town_id, body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_auto_walkable(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    ctype = str(request.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype:
        body = await _read_json_dict(request) or {}
        raw_b64 = str(body.get("imageBase64") or "").strip()
        if "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        if not raw_b64:
            return web.json_response({"ok": False, "error_code": "invalid_image_data"}, status=400)
        import base64

        try:
            raw = base64.b64decode(raw_b64, validate=True)
        except Exception:
            return web.json_response({"ok": False, "error_code": "invalid_image_data"}, status=400)
    else:
        raw = await request.read()
    if not raw or len(raw) > 16 * 1024 * 1024:
        return web.json_response({"ok": False, "error_code": "invalid_image_size"}, status=400)
    try:
        res = _get_service(request).auto_extract_walkable_map(raw)
    except Exception:
        return web.json_response({"ok": False, "error_code": "invalid_image_data"}, status=400)
    return web.json_response(res)


async def api_town_generate_art(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    res = await _get_service(request).generate_art(body)
    if not res.get("ok"):
        code = str(res.get("code") or "imagegen_failed")
        res = {
            **res,
            "error_code": code,
            "error": str(res.get("detail") or code),
        }
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_procedural_preview(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    res = _get_service(request).preview_procedural_map(
        seed=str(body.get("seed") or "SEED-1"),
        theme_id=str(body.get("themeId") or "qingyun"),
        pack_id=str(body.get("assetPackId") or ""),
    )
    return web.json_response(res)


async def api_town_library_list(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response(_get_service(request).list_asset_library())


async def api_town_library_add(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    raw, body = await _read_image_upload(request, 12 * 1024 * 1024)
    if not raw:
        return web.json_response({"ok": False, "error_code": "invalid_image_size"}, status=400)
    res = _get_service(request).add_library_asset(
        category=str(body.get("category") or "prop"),
        name=str(body.get("name") or ""),
        raw_bytes=raw,
        prop_kind=str(body.get("propKind") or ""),
        indoor=bool(body.get("indoor", True)),
        is_night_light=bool(body.get("isNightLight", False)),
        style_tag=str(body.get("styleTag") or ""),
    )
    return web.json_response(res, status=201 if res.get("ok") else 400)


async def api_town_library_delete(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    res = _get_service(request).delete_library_asset(request.match_info["item_id"])
    return web.json_response(res, status=200 if res.get("ok") else 404)


async def api_town_library_get_file(request: web.Request) -> web.StreamResponse:
    path = _get_service(request).get_library_file_path(request.match_info["filename"])
    if path is None:
        return web.json_response({"ok": False, "error_code": "not_found"}, status=404)
    return web.FileResponse(path)


async def api_town_library_import_pack(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    ctype = str(request.headers.get("Content-Type") or "").lower()
    if "application/json" in ctype:
        body = await _read_json_dict(request) or {}
        b64 = str(body.get("zipBase64") or "").strip()
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        import base64

        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception:
            return web.json_response({"ok": False, "error_code": "invalid_zip_archive"}, status=400)
    else:
        raw = await request.read()
    res = _get_service(request).import_asset_pack_zip(raw)
    return web.json_response(res, status=201 if res.get("ok") else 400)


async def api_town_library_export_pack(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    name = str(request.query.get("name") or "My Town Pack").strip()[:48]
    raw_zip = _get_service(request).export_asset_pack_zip(pack_name=name)
    return web.Response(
        body=raw_zip,
        headers={
            "Content-Type": "application/zip",
            "Content-Disposition": 'attachment; filename="diceframe-town-pack.zip"',
        },
    )


async def api_town_map_templates_list(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    return web.json_response({"ok": True, "templates": _get_service(request).list_map_templates()})


async def api_town_map_templates_save(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request)
    if body is None:
        return web.json_response({"ok": False, "error_code": "invalid_json"}, status=400)
    try:
        res = _get_service(request).save_map_template(body)
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=201 if res.get("ok") else 400)


async def api_town_map_templates_delete(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    res = _get_service(request).delete_map_template(request.match_info["template_id"])
    return web.json_response(res, status=200 if res.get("ok") else 400)


async def api_town_apply_map_template(request: web.Request) -> web.Response:
    denied = require_content_owner(request)
    if denied is not None:
        return denied
    body = await _read_json_dict(request) or {}
    template_id = str(body.get("templateId") or "").strip()
    if not template_id:
        return web.json_response({"ok": False, "error_code": "missing_template_id"}, status=400)
    try:
        res = await _get_service(request).apply_map_template(
            request.match_info["town_id"],
            template_id=template_id,
            replace_existing=bool(body.get("replaceExisting", True)),
            apply_seed=bool(body.get("applySeed", False)),
        )
    except ValueError:
        return web.json_response({"ok": False, "error_code": "invalid_town_id"}, status=400)
    return web.json_response(res, status=200 if res.get("ok") else 400)


def register_town(app: web.Application) -> None:
    app.router.add_get("/api/town/themes", api_town_themes)
    app.router.add_get("/api/town/wardrobe", api_town_wardrobe)
    app.router.add_get("/api/town/map-templates", api_town_map_templates_list)
    app.router.add_post("/api/town/map-templates", api_town_map_templates_save)
    app.router.add_delete("/api/town/map-templates/{template_id}", api_town_map_templates_delete)
    app.router.add_get("/api/town/ai-status", api_town_ai_status)
    app.router.add_post("/api/town/ai-status/test", api_town_ai_test)
    app.router.add_post("/api/town/lore/parse", api_town_parse_lore)
    app.router.add_post("/api/town/lore/generate", api_town_generate_lore)
    app.router.add_post("/api/town/scenario/generate", api_town_generate_scenario)
    app.router.add_post("/api/town/npc/generate", api_town_generate_npc)
    app.router.add_post("/api/town/cast/generate", api_town_generate_cast)
    app.router.add_post("/api/town/art/generate", api_town_generate_art)
    app.router.add_post("/api/town/maps/auto-walkable", api_town_auto_walkable)
    app.router.add_post("/api/town/maps/procedural-preview", api_town_procedural_preview)
    app.router.add_get("/api/town/library", api_town_library_list)
    app.router.add_post("/api/town/library/items", api_town_library_add)
    app.router.add_delete("/api/town/library/items/{item_id}", api_town_library_delete)
    app.router.add_get("/api/town/library/files/{filename}", api_town_library_get_file)
    app.router.add_post("/api/town/library/packs/import", api_town_library_import_pack)
    app.router.add_get("/api/town/library/packs/export", api_town_library_export_pack)
    app.router.add_post("/api/town/custom-sprites", api_town_upload_custom_sprite)
    app.router.add_get("/api/town/custom-sprites/{sprite_id}/{filename}", api_town_get_custom_sprite)
    app.router.add_post("/api/town/custom-portraits", api_town_upload_custom_portrait)
    app.router.add_get("/api/town/custom-portraits/{filename}", api_town_get_custom_portrait)
    app.router.add_get("/api/town/custom-assets/{filename}", api_town_get_custom_asset)
    app.router.add_get("/api/town/custom-maps/{map_id}/{filename}", api_town_get_custom_map)
    app.router.add_get("/api/town/saves", api_town_list_saves)
    app.router.add_post("/api/town/saves", api_town_create_save)
    app.router.add_get("/api/town/saves/{town_id}", api_town_get_save)
    app.router.add_post("/api/town/saves/{town_id}/fork", api_town_fork_timeline)
    app.router.add_delete("/api/town/saves/{town_id}", api_town_delete_save)
    app.router.add_post("/api/town/saves/{town_id}/command", api_town_command)
    app.router.add_post("/api/town/saves/{town_id}/dialogue", api_town_dialogue)
    app.router.add_post("/api/town/saves/{town_id}/tick", api_town_tick)
    app.router.add_post("/api/town/saves/{town_id}/sandbox-chat", api_town_sandbox_chat)
    app.router.add_post("/api/town/saves/{town_id}/skill-check", api_town_skill_check)
    app.router.add_post("/api/town/saves/{town_id}/resolve-case", api_town_resolve_case)
    app.router.add_post("/api/town/saves/{town_id}/bulletin", api_town_post_bulletin)
    app.router.add_post("/api/town/saves/{town_id}/storyteller", api_town_set_storyteller)
    app.router.add_post("/api/town/saves/{town_id}/scenario-kind", api_town_set_scenario_kind)
    app.router.add_post("/api/town/saves/{town_id}/confront", api_town_confront)
    app.router.add_post("/api/town/saves/{town_id}/council", api_town_council)
    app.router.add_post("/api/town/saves/{town_id}/relic", api_town_relic)
    app.router.add_post("/api/town/saves/{town_id}/werewolf", api_town_werewolf)
    app.router.add_post("/api/town/saves/{town_id}/battle-royale", api_town_battle_royale)
    app.router.add_post("/api/town/saves/{town_id}/social", api_town_social_link)
    app.router.add_post("/api/town/saves/{town_id}/custom-lore", api_town_save_custom_lore)
    app.router.add_post("/api/town/saves/{town_id}/plots/upgrade", api_town_upgrade_plot)
    app.router.add_post("/api/town/saves/{town_id}/plots/{plot_id}/image", api_town_override_plot_image)
    app.router.add_post("/api/town/saves/{town_id}/plots/{plot_id}/clear-image", api_town_clear_plot_image)
    app.router.add_post("/api/town/saves/{town_id}/decor-props", api_town_decor_props)
    app.router.add_post("/api/town/saves/{town_id}/apply-template", api_town_apply_map_template)
    app.router.add_post("/api/town/saves/{town_id}/zones/save-map", api_town_save_zone_map)
    app.router.add_post("/api/town/saves/{town_id}/zones/switch", api_town_switch_zone)
    app.router.add_post("/api/town/saves/{town_id}/visitors", api_town_invite_visitor)
    app.router.add_post("/api/town/saves/{town_id}/share", api_town_share)
    app.router.add_post("/api/town/saves/{town_id}/ws-ticket", api_town_ws_ticket)
    app.router.add_get("/api/town/df/lorebooks", api_town_df_lorebooks)
    app.router.add_get("/api/town/df/adventures", api_town_df_adventures)
    app.router.add_post("/api/town/saves/{town_id}/lorebooks", api_town_set_lorebooks)
    app.router.add_get("/api/town/df/characters", api_town_df_characters)
    app.router.add_post("/api/town/saves/{town_id}/import-character", api_town_import_character)
    app.router.add_post("/api/town/saves/{town_id}/export-character", api_town_export_character)
    app.router.add_get("/ws/town/{town_id}", ws_town_room)
