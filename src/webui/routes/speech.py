"""HTTP endpoints for server-side text-to-speech."""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from src.tts import SpeechServiceError
from src.tts.local_models import MAX_MODEL_ARCHIVE_BYTES
from src.webui.errors import error_payload
from src.webui.request_language import resolved_language
from src.webui.routes._common import _get_api, _require_confirmed_request
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.localization.messages import t

logger = logging.getLogger("trpg")


def _failure(key: str, exc: BaseException, *, code: str, status: int) -> web.Response:
    logger.warning("speech route rejected %s: %s", key, exc)
    return web.json_response(error_payload(key, code=code), status=status)


def _can_see_personal_voices(request: web.Request) -> bool:
    query = getattr(request, "query", {})
    if query.get("user") or query.get("share"):
        return False
    if request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False) and not request.get("owner_authenticated", False):
        return False
    return True


async def api_speech_voices(request: web.Request) -> web.Response:
    api = _get_api(request)
    include_personal = _can_see_personal_voices(request)
    try:
        payload = api.list_speech_voices(include_personal=include_personal)
    except TypeError:
        payload = api.list_speech_voices()
    return web.json_response(payload)


async def api_game_speech(request: web.Request) -> web.Response:
    return await _synthesize(request, game_key=request.match_info["game_key"])


async def api_test_speech(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is not None:
        return denied
    return await _synthesize(request)


async def api_preview_speech(request: web.Request) -> web.Response:
    """Preview a voice with a fixed server-chosen short sample sentence."""
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.body_must_be_json"), "error_code": "route_speech_body_must_be_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.body_must_be_json_object"), "error_code": "route_speech_body_must_be_json_object"}, status=400)
    voice = str(body.get("voice") or "").strip()[:160]
    raw_language = str(body.get("language") or "").strip()
    language = (raw_language or resolved_language(request))[:16]
    try:
        raw_speed = float(body.get("speed") if body.get("speed") is not None else 1.0)
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.speed_not_number"), "error_code": "route_speech_speed_not_number"}, status=400)
    # 将语速限制并量化到 0.1 精度，防止随机浮点击穿磁盘缓存刷爆云端 TTS 额度。
    speed = round(min(2.0, max(0.5, raw_speed)), 1)
    include_personal = _can_see_personal_voices(request)
    api = _get_api(request)
    try:
        try:
            audio = await api.preview_speech(voice, language, speed, include_personal=include_personal)
        except TypeError:
            audio = await api.preview_speech(voice, language, speed)
    except KeyError as exc:
        return web.json_response({"ok": False, "error": str(exc), "error_code": "speech_profile_not_found"}, status=404)
    except PermissionError as exc:
        return web.json_response({"ok": False, "error": str(exc), "error_code": "speech_forbidden"}, status=403)
    except (SpeechServiceError, ValueError) as exc:
        return web.json_response({"ok": False, "error": str(exc), "error_code": "invalid_speech_request"}, status=400)
    return web.Response(
        body=audio.body,
        content_type=audio.content_type,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-DiceFrame-TTS-Cache": "hit" if audio.cached else "miss",
        },
    )


async def api_assistant_speech(request: web.Request) -> web.Response:
    """Read DF Agent replies aloud with the configured TTS provider.

    The agent is application-wide and owner-only, so this has no game
    timeline to check against; owner authentication is the boundary.
    """
    denied = _require_owner(request)
    if denied is not None:
        return denied
    return await _synthesize(request)


async def api_speech_profiles(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is not None:
        return denied
    return web.json_response(_get_api(request).list_personal_speech_profiles())


async def api_speech_profile_create(request: web.Request) -> web.Response:
    return await _save_profile(request, "")


async def api_speech_profile_update(request: web.Request) -> web.Response:
    return await _save_profile(request, request.match_info["profile_id"])


async def api_speech_profile_delete(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is None:
        denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        result = _get_api(request).delete_personal_speech_profile(request.match_info["profile_id"])
    except KeyError as exc:
        return _failure(
            "webui.routes.speech.speech_profile_not_found", exc,
            code="speech_profile_not_found", status=404,
        )
    return web.json_response(result)


async def _save_profile(request: web.Request, profile_id: str) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is None:
        denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.body_must_be_json"), "error_code": "route_speech_body_must_be_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.profile_not_object"), "error_code": "route_speech_profile_not_object"}, status=400)
    try:
        result = _get_api(request).save_personal_speech_profile(
            profile_id,
            body,
            file_data=str(body.get("file_data") or ""),
            file_name=str(body.get("file_name") or ""),
        )
    except KeyError as exc:
        return _failure(
            "webui.routes.speech.speech_profile_not_found", exc,
            code="speech_profile_not_found", status=404,
        )
    except ValueError as exc:
        return _failure(
            "webui.routes.speech.invalid_speech_request", exc,
            code="invalid_speech_request", status=400,
        )
    return web.json_response(result)


def _require_tts_admin(request: web.Request) -> web.Response | None:
    query = getattr(request, "query", {})
    if query.get("user") or query.get("share"):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.profiles_not_on_share_page"), "error_code": "route_speech_profiles_not_on_share_page"}, status=403)
    if request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False) and not request.get("owner_authenticated", False):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.profiles_admin_only"), "error_code": "route_speech_profiles_admin_only"}, status=403)
    return None


def _require_owner(request: web.Request) -> web.Response | None:
    if not request.get("owner_authenticated", False) or not request.get("user_id"):
        return web.json_response(
            error_payload(
                "webui.routes.speech.owner_authentication_required",
                code="owner_authentication_required",
            ),
            status=401,
        )
    return None


async def _synthesize(request: web.Request, game_key: str = "") -> web.Response:
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.body_must_be_json"), "error_code": "route_speech_body_must_be_json"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.body_must_be_json_object"), "error_code": "route_speech_body_must_be_json_object"}, status=400)
    text = str(body.get("text") or "")
    voice = str(body.get("voice") or "")
    raw_language = str(body.get("language") or "").strip()
    language = raw_language or resolved_language(request)
    try:
        speed = float(body.get("speed") or 1.0)
    except (TypeError, ValueError):
        return web.json_response({"ok": False, "error": t("webui.routes.speech.speed_not_number"), "error_code": "route_speech_speed_not_number"}, status=400)
    api = _get_api(request)
    try:
        if game_key:
            audio = await api.synthesize_speech(
                game_key,
                request.get("user_id", ""),
                text,
                voice,
                language,
                speed,
                owner=bool(request.get("owner_authenticated", False)),
            )
        else:
            audio = await api.test_speech(text, voice, language, speed)
    except KeyError as exc:
        if game_key:
            return _failure(
                "webui.routes.speech.game_not_found", exc,
                code="game_not_found", status=404,
            )
        return _failure(
            "webui.routes.speech.speech_profile_not_found", exc,
            code="speech_profile_not_found", status=404,
        )
    except PermissionError as exc:
        logger.warning("speech request forbidden: %s", exc)
        detail = str(exc).strip()
        return web.json_response(
            {
                "ok": False,
                "error": detail or t("webui.routes.speech.speech_forbidden"),
                "error_code": "speech_forbidden",
            },
            status=403,
        )
    except SpeechServiceError as exc:
        logger.warning("speech synthesis rejected: %s", exc)
        detail = str(exc).strip()
        return web.json_response(
            {
                "ok": False,
                "error": detail or t("webui.routes.speech.invalid_speech_request"),
                "error_code": "invalid_speech_request",
            },
            status=400,
        )
    except ValueError as exc:
        return _failure(
            "webui.routes.speech.invalid_speech_request", exc,
            code="invalid_speech_request", status=400,
        )
    return web.Response(
        body=audio.body,
        content_type=audio.content_type,
        headers={
            "Cache-Control": "private, max-age=86400",
            "X-DiceFrame-TTS-Cache": "hit" if audio.cached else "miss",
        },
    )


async def api_local_tts_status(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is not None:
        return denied
    # The first status call after a runtime install/restart probes the runtime in
    # a child interpreter; keep that off the event loop.
    status = await asyncio.to_thread(_get_api(request).local_tts_status)
    return web.json_response(status)


async def api_local_tts_install(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is None:
        denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    body: dict[str, object] = {}
    if request.can_read_body:
        try:
            parsed = await request.json()
            if isinstance(parsed, dict):
                body = parsed
        except Exception:
            body = {}
    state = request.app.get("config_state") or {}
    custom_source_url = str(
        body.get("custom_source_url") or state.get("kokoro_custom_mirror_url") or ""
    ).strip()
    try:
        result = await _get_api(request).install_local_tts(custom_source_url=custom_source_url)
    except (SpeechServiceError, ValueError) as exc:
        return web.json_response({"ok": False, "error": str(exc), "error_code": "local_tts_install_failed"}, status=422)
    return web.json_response(result)


async def api_local_tts_install_archive(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is None:
        denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    if request.content_type != "multipart/form-data":
        return web.json_response(
            error_payload("webui.routes.speech.archive_zip_required"), status=400,
        )
    payload = b""
    filename = ""
    try:
        reader = await request.multipart()
        async for part in reader:
            if part.name not in {"file", "archive"}:
                continue
            filename = str(part.filename or "").strip()
            chunks: list[bytes] = []
            size = 0
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_MODEL_ARCHIVE_BYTES:
                    return web.json_response(
                        error_payload("webui.routes.speech.archive_too_large"), status=413,
                    )
                chunks.append(chunk)
            payload = b"".join(chunks)
        if not payload:
            return web.json_response(error_payload("webui.routes.speech.archive_missing"), status=400)
        if not filename.lower().endswith(".zip"):
            return web.json_response(
                error_payload("webui.routes.speech.archive_zip_required"), status=400,
            )
        result = await _get_api(request).install_local_tts_from_zip(payload)
    except (SpeechServiceError, ValueError) as exc:
        return web.json_response(
            {"ok": False, "error": str(exc), "error_code": "local_tts_install_failed"},
            status=422,
        )
    return web.json_response(result)


async def api_local_tts_uninstall(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is None:
        denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        result = _get_api(request).uninstall_local_tts()
    except (SpeechServiceError, ValueError) as exc:
        return web.json_response({"ok": False, "error": str(exc), "error_code": "local_tts_uninstall_failed"}, status=422)
    return web.json_response(result)


async def api_local_tts_runtime_install(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is None:
        denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        result = await _get_api(request).install_local_tts_runtime()
    except (SpeechServiceError, ValueError) as exc:
        return web.json_response({"ok": False, "error": str(exc), "error_code": "local_tts_runtime_install_failed"}, status=422)
    return web.json_response(result)


async def api_refresh_speech_voices(request: web.Request) -> web.Response:
    denied = _require_tts_admin(request)
    if denied is None:
        denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    return web.json_response(await _get_api(request).refresh_speech_voices())


def register_speech(app: web.Application) -> None:
    app.router.add_get("/api/tts/voices", api_speech_voices)
    app.router.add_post("/api/tts/voices/refresh", api_refresh_speech_voices)
    app.router.add_get("/api/tts/local/status", api_local_tts_status)
    app.router.add_post("/api/tts/local/install", api_local_tts_install)
    app.router.add_post("/api/tts/local/install-archive", api_local_tts_install_archive)
    app.router.add_post("/api/tts/local/runtime/install", api_local_tts_runtime_install)
    app.router.add_delete("/api/tts/local/model", api_local_tts_uninstall)
    app.router.add_post("/api/tts/test", api_test_speech)
    app.router.add_post("/api/tts/preview", api_preview_speech)
    app.router.add_post("/api/assistant/speech", api_assistant_speech)
    app.router.add_get("/api/tts/profiles", api_speech_profiles)
    app.router.add_post("/api/tts/profiles", api_speech_profile_create)
    app.router.add_put("/api/tts/profiles/{profile_id}", api_speech_profile_update)
    app.router.add_delete("/api/tts/profiles/{profile_id}", api_speech_profile_delete)
    app.router.add_post("/api/games/{game_key}/speech", api_game_speech)
