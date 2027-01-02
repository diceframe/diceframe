"""角色卡路由 handler：列表 / 保存 / 更新 / 删除 / 导入。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from aiohttp import web

from src.localization.messages import t as _t
from src.webui.routes._common import _get_api, _require_confirmed_request, content_disposition_attachment
from src.webui.access_control import PAIRED_DEVICE_ID_KEY
from src.webui.player_passports import PASSPORT_HEADER, PlayerPassportStore, is_passport_scope
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.character_card_projection import is_plugin_card
from src.webui.errors import declared_error_code
from src.localization.messages import t


_UNTRUSTED_PASSPORT_CARD_FIELDS = (
    "source_plugin",
    "plugin_id",
    "plugin_content_id",
    "raw_sillytavern",
    "provenance",
    "source",
)


def _passport_store(request: web.Request) -> PlayerPassportStore:
    store = request.app.get("player_passport_store")
    if isinstance(store, PlayerPassportStore):
        return store
    api = _get_api(request)
    base_dir = Path(getattr(api, "data_dir", None) or "data")
    store = PlayerPassportStore(base_dir / "player_passports.json")
    request.app["player_passport_store"] = store
    return store


def _resolve_passport(request: web.Request) -> dict[str, Any] | None:
    token = request.headers.get(PASSPORT_HEADER, "")
    if not token:
        return None
    return _passport_store(request).resolve(token)


def _card_visible_to_passport(card: dict[str, Any], scope: str) -> bool:
    card_scope = str(card.get("owner_scope") or "").strip()
    if card_scope == scope:
        return True
    if card_scope == "shared":
        return True
    # 插件/公共预设卡对持通行码玩家只读可见；房主私卡不可见，且不信任可伪造的 source 字段。
    return is_plugin_card(card) or bool(card.get("plugin_id"))


async def api_player_passport_create(request: web.Request) -> web.Response:
    label = ""
    if request.can_read_body:
        try:
            body = await request.json()
            if isinstance(body, dict):
                label = str(body.get("label") or "")
        except (ValueError, TypeError):
            label = ""
    issued = _passport_store(request).issue(label)
    return web.json_response({"ok": True, "passport": issued})


async def api_player_passport_me(request: web.Request) -> web.Response:
    record = _resolve_passport(request)
    if record is None:
        return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.invalid_passport"), "error_code": "invalid_passport"}, status=401)
    return web.json_response({"ok": True, "passport": record})


def sees_full_card_library(request: web.Request) -> bool:
    """The server-wide card library belongs to the owner.

    - The owner sees it all.
    - Bot and plugin API tokens act for a seated actor at one table, so they
      are table participants: plugin cards only (explicit decision; the
      library is server-wide, not part of any one game).
    - Without an access password there is no authentication boundary, so the
      library stays as it was there.
    - Fail closed: if it is unknown whether a password is configured, the
      caller is treated as a table participant.
    """
    if request.get("owner_authenticated", False):
        return True
    if request.get("bot_authenticated", False):
        return False
    configured = request.get(ACCESS_PASSWORD_CONFIGURED_KEY)
    if configured is None:
        return False
    return not configured


async def api_character_cards(request: web.Request) -> web.Response:
    api = _get_api(request)
    if sees_full_card_library(request):
        return web.json_response(api.list_character_cards())
    passport = _resolve_passport(request)
    if passport is None:
        return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.unauthorized_cards"), "error_code": "unauthorized"}, status=401)
    scope = str(passport["scope"])
    full = api.list_character_cards()
    filtered = [card for card in full.get("cards", []) if isinstance(card, dict) and _card_visible_to_passport(card, scope)]
    return web.json_response({"ok": True, "cards": filtered, "owner_scope": scope})


async def api_game_character_cards(request: web.Request) -> web.Response:
    api = _get_api(request)
    if not api.game_detail(request.match_info["game_key"]):
        return web.json_response({"error": t("webui.errors.game_not_found"), "error_code": "game_not_found"}, status=404)
    share_scoped = (
        request.query.get("share", "") in {"1", "true", "yes"}
        or bool(request.get("player_delegate", False))
    )
    if sees_full_card_library(request) and not share_scoped:
        return web.json_response(api.list_character_cards())
    passport = _resolve_passport(request)
    if passport is not None:
        scope = str(passport["scope"])
        full = api.list_character_cards()
        filtered = [card for card in full.get("cards", []) if isinstance(card, dict) and _card_visible_to_passport(card, scope)]
        return web.json_response({"ok": True, "cards": filtered, "owner_scope": scope})
    # Players and visitors only get cards meant for any table (plugin
    # content); characters saved from other games stay with the owner.
    return web.json_response(api.list_shareable_character_cards())


async def api_character_card_save(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.invalid_json"), "error_code": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.invalid_json"), "error_code": "invalid_json"}, status=400)
    if not sees_full_card_library(request):
        passport = _resolve_passport(request)
        if passport is None:
            return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.unauthorized_cards"), "error_code": "unauthorized"}, status=401)
        clean_body = {k: v for k, v in body.items() if k not in _UNTRUSTED_PASSPORT_CARD_FIELDS}
        body = {**clean_body, "owner_scope": str(passport["scope"])}
    result = _get_api(request).save_character_card(body)
    return web.json_response(result, status=200 if result.get("ok") else 422)


def _card_update_status(result: dict[str, Any]) -> int:
    """HTTP status for a card PUT: 200 only on success, 4xx on business failure.

    Service failures keep their existing payloads (``ok: False`` + code); the
    status must reflect them so generic HTTP clients do not report a rejected
    edit as applied.
    """
    if result.get("ok"):
        return 200
    code = declared_error_code(result)
    if code in {"character_cards_card_missing_with_id", "CHARACTER_NOT_FOUND"}:
        return 404
    if code == "card_payload_too_large":
        return 413
    return 422


async def api_character_card_update(request: web.Request) -> web.Response:
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.invalid_json"), "error_code": "invalid_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.invalid_json"), "error_code": "invalid_json"}, status=400)
    card_id = request.match_info["card_id"]
    api = _get_api(request)
    expected_scope: str | None = None
    if not sees_full_card_library(request):
        passport = _resolve_passport(request)
        if passport is None:
            return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.unauthorized_cards"), "error_code": "unauthorized"}, status=401)
        scope = str(passport["scope"])
        target = next(
            (
                c for c in api.list_character_cards().get("cards", [])
                if isinstance(c, dict) and c.get("id") == card_id and str(c.get("owner_scope") or "") == scope
            ),
            None,
        )
        if target is None:
            return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.forbidden_card_edit"), "error_code": "forbidden_card_scope"}, status=403)
        clean_body = {k: v for k, v in body.items() if k not in _UNTRUSTED_PASSPORT_CARD_FIELDS}
        body = {**clean_body, "owner_scope": scope}
        expected_scope = scope
    try:
        result = api.update_character_card(card_id, body, expected_owner_scope=expected_scope)
    except TypeError:
        result = api.update_character_card(card_id, body)
    return web.json_response(result, status=_card_update_status(result))


async def api_character_card_profile_update(request: web.Request) -> web.Response:
    body = await request.json()
    result = _get_api(request).update_ruleset_character_card_profile(
        request.match_info["card_id"], body,
    )
    if result.get("ok"):
        return web.json_response(result)
    code = str(result.get("error_code") or "")
    status = 404 if code == "CHARACTER_NOT_FOUND" else 422
    return web.json_response(result, status=status)


async def _api_character_card_advancement(request: web.Request, action: str) -> web.Response:
    body = await request.json()
    try:
        api = _get_api(request)
        result = (
            api.apply_character_card_advancement(
                request.match_info["card_id"], body,
            )
            if action == "apply"
            else api.preview_character_card_advancement(
                request.match_info["card_id"], body,
            )
        )
    except ValueError as exc:
        result = {"ok": False, "code": "INVALID_ADVANCEMENT", "error_code": "INVALID_ADVANCEMENT", "error": str(exc)}
    if result.get("ok"):
        status = 200
    elif declared_error_code(result) == "CHARACTER_NOT_FOUND":
        status = 404
    elif declared_error_code(result) == "STALE_CHARACTER_REVISION":
        status = 409
    else:
        status = 422
    return web.json_response(result, status=status)


async def api_character_card_advancement_preview(request: web.Request) -> web.Response:
    return await _api_character_card_advancement(request, "preview")


async def api_character_card_advancement_apply(request: web.Request) -> web.Response:
    return await _api_character_card_advancement(request, "apply")


def _choice_status(result: dict[str, Any]) -> int:
    if result.get("ok"):
        return 200
    code = declared_error_code(result)
    if code == "CHARACTER_NOT_FOUND":
        return 404
    if code == "STALE_CHARACTER_REVISION":
        return 409
    return 422


async def api_character_card_choices_pending(request: web.Request) -> web.Response:
    try:
        result = _get_api(request).pending_character_card_choices(
            request.match_info["card_id"],
        )
    except ValueError as exc:
        result = {"ok": False, "code": "INVALID_CHOICE_REPAIR", "error_code": "INVALID_CHOICE_REPAIR", "error": str(exc)}
    return web.json_response(result, status=_choice_status(result))


async def api_character_card_choices_complete(request: web.Request) -> web.Response:
    body = await request.json()
    try:
        result = _get_api(request).complete_character_card_choices(
            request.match_info["card_id"], body,
        )
    except ValueError as exc:
        result = {"ok": False, "code": "INVALID_CHOICE_REPAIR", "error_code": "INVALID_CHOICE_REPAIR", "error": str(exc)}
    return web.json_response(result, status=_choice_status(result))


async def api_character_card_delete(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    card_id = request.match_info["card_id"]
    api = _get_api(request)
    expected_scope: str | None = None
    if not sees_full_card_library(request):
        passport = _resolve_passport(request)
        if passport is None:
            return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.unauthorized_cards"), "error_code": "unauthorized"}, status=401)
        scope = str(passport["scope"])
        target = next(
            (
                c for c in api.list_character_cards().get("cards", [])
                if isinstance(c, dict) and c.get("id") == card_id and str(c.get("owner_scope") or "") == scope
            ),
            None,
        )
        if target is None:
            return web.json_response({"ok": False, "error": _t("webui.services.sheet_proposals.forbidden_card_delete"), "error_code": "forbidden_card_scope"}, status=403)
        expected_scope = scope
    try:
        result = api.delete_character_card(card_id, expected_owner_scope=expected_scope)
    except TypeError:
        result = api.delete_character_card(card_id)
    return web.json_response(result)


def _as_bool(value: object, default: bool = True) -> bool:
    """Accept a real boolean or the string forms a form-encoded upload sends."""

    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"", "0", "false", "no", "off"}


_PLAN_CONFLICT_CODES = frozenset({
    "PLAN_STALE", "CARD_IDENTITY_CONFLICT", "LOREBOOK_IDENTITY_CONFLICT",
})


async def api_character_card_import_preview(request: web.Request) -> web.Response:
    body = await request.json()
    if not isinstance(body, dict):
        return web.json_response(
            {
                "ok": False,
                "error": t("webui.routes.character_cards.request_not_an_object"),
                "error_code": "request_not_an_object",
            },
            status=400,
        )
    result = _get_api(request).preview_character_card_import(body)
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def _api_character_card_plan_commit(request: web.Request, body: dict) -> web.Response:
    result = _get_api(request).commit_character_card_plan(
        body, pushed_by_device=str(request.get(PAIRED_DEVICE_ID_KEY, "") or ""),
    )
    if result.get("ok"):
        return web.json_response(result)
    status = 409 if result.get("error_code") in _PLAN_CONFLICT_CODES else 400
    return web.json_response(result, status=status)


async def api_character_card_import(request: web.Request) -> web.Response:
    body = await request.json()
    if isinstance(body, dict) and "plan_digest" in body:
        return await _api_character_card_plan_commit(request, body)
    result = await _get_api(request).import_character_card(
        file_data=body.get("file_data", ""),
        file_name=body.get("file_name", "card.json"),
        target=str(body.get("target") or "character_card"),
        world_id=str(body.get("world_id") or ""),
        include_character_book=_as_bool(body.get("include_character_book"), True),
        character_uid=str(body.get("character_uid") or ""),
    )
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_character_card_export(request: web.Request) -> web.Response:
    body = await request.json()
    result = _get_api(request).export_character_cards(body.get("card_ids") or [])
    if not result.get("ok"):
        return web.json_response(result, status=400)
    filename = str(result.get("filename") or "characters.json")
    return web.Response(
        body=result["payload"],
        content_type=result.get("content_type", "application/json"),
        headers={"Content-Disposition": content_disposition_attachment(filename, fallback="characters.json")},
    )


def register_character_cards(app: web.Application) -> None:
    app.router.add_post("/api/player-passports", api_player_passport_create)
    app.router.add_get("/api/player-passports/me", api_player_passport_me)
    app.router.add_get("/api/character-cards", api_character_cards)
    app.router.add_get("/api/games/{game_key}/character-cards", api_game_character_cards)
    app.router.add_post("/api/character-cards", api_character_card_save)
    app.router.add_route("PUT", "/api/character-cards/{card_id}", api_character_card_update)
    app.router.add_patch(
        "/api/character-cards/{card_id}/profile", api_character_card_profile_update,
    )
    app.router.add_post(
        "/api/character-cards/{card_id}/advancement/preview",
        api_character_card_advancement_preview,
    )
    app.router.add_post(
        "/api/character-cards/{card_id}/advancement/apply",
        api_character_card_advancement_apply,
    )
    app.router.add_get(
        "/api/character-cards/{card_id}/choices/pending",
        api_character_card_choices_pending,
    )
    app.router.add_post(
        "/api/character-cards/{card_id}/choices/complete",
        api_character_card_choices_complete,
    )
    app.router.add_route("DELETE", "/api/character-cards/{card_id}", api_character_card_delete)
    app.router.add_post("/api/character-cards/import", api_character_card_import)
    app.router.add_post("/api/character-cards/import/preview", api_character_card_import_preview)
    app.router.add_post("/api/character-cards/export", api_character_card_export)
