"""HTTP routes for decoupled frontend UI bundle hot-updates (ADR-0018)."""

from __future__ import annotations

from aiohttp import web

from src.webui.routes._common import _require_confirmed_request, require_content_owner
from src.webui.services.ui_bundles import MAX_UI_BUNDLE_BYTES, UiBundleError, UiBundleManager, UiBundleRemoteUpdater

UI_BUNDLE_MANAGER_KEY: web.AppKey[UiBundleManager] = web.AppKey("ui_bundle_manager", UiBundleManager)
UI_BUNDLE_REMOTE_KEY: web.AppKey[UiBundleRemoteUpdater] = web.AppKey("ui_bundle_remote", UiBundleRemoteUpdater)


def _manager(request: web.Request) -> UiBundleManager:
    return request.app[UI_BUNDLE_MANAGER_KEY]


def _remote(request: web.Request) -> UiBundleRemoteUpdater | None:
    return request.app.get(UI_BUNDLE_REMOTE_KEY)


def _error_response(exc: UiBundleError) -> web.Response:
    return web.json_response(
        {
            "ok": False,
            "error_code": exc.code,
            "error": str(exc),
            **exc.details,
        },
        status=exc.status,
    )


async def api_ui_bundle_status(request: web.Request) -> web.Response:
    if (denied := require_content_owner(request)) is not None:
        return denied
    payload = _manager(request).status()
    remote = _remote(request)
    if remote is not None:
        payload["remote_download"] = remote.download_status()
    return web.json_response(payload)


async def api_ui_bundle_check(request: web.Request) -> web.Response:
    if (denied := require_content_owner(request)) is not None:
        return denied
    remote = _remote(request)
    if remote is None:
        return web.json_response(
            {"ok": False, "error_code": "ui_remote_unavailable", "error": "Remote UI updater is not configured"},
            status=503,
        )
    raw_pre = request.query.get("prerelease")
    override = None
    if raw_pre is not None:
        override = raw_pre.strip().lower() in {"1", "true", "yes"}
    return web.json_response(await remote.check_update(include_prerelease=override))


async def api_ui_bundle_download(request: web.Request) -> web.Response:
    if (denied := require_content_owner(request)) is not None:
        return denied
    if (denied := _require_confirmed_request(request)) is not None:
        return denied
    remote = _remote(request)
    if remote is None:
        return web.json_response(
            {"ok": False, "error_code": "ui_remote_unavailable", "error": "Remote UI updater is not configured"},
            status=503,
        )
    on_conflict = "prompt"
    silent = False
    if request.can_read_body:
        try:
            body = await request.json()
            if isinstance(body, dict):
                if body.get("on_conflict"):
                    on_conflict = str(body["on_conflict"])
                if "silent" in body:
                    silent = bool(body["silent"])
        except (ValueError, TypeError):
            pass
    try:
        result = await remote.start_download(on_conflict=on_conflict, silent=silent)
    except UiBundleError as exc:
        return _error_response(exc)
    return web.json_response(result)


async def api_ui_bundle_apply_staged(request: web.Request) -> web.Response:
    if (denied := require_content_owner(request)) is not None:
        return denied
    if (denied := _require_confirmed_request(request)) is not None:
        return denied
    remote = _remote(request)
    if remote is None:
        return web.json_response(
            {"ok": False, "error_code": "ui_remote_unavailable", "error": "Remote UI updater is not configured"},
            status=503,
        )
    on_conflict = "backup_and_replace"
    if request.can_read_body:
        try:
            body = await request.json()
            if isinstance(body, dict) and body.get("on_conflict"):
                on_conflict = str(body["on_conflict"])
        except (ValueError, TypeError):
            pass
    try:
        result = remote.apply_staged(on_conflict=on_conflict)
    except UiBundleError as exc:
        return _error_response(exc)
    return web.json_response(result)


async def api_ui_bundle_install(request: web.Request) -> web.Response:
    if (denied := require_content_owner(request)) is not None:
        return denied
    if (denied := _require_confirmed_request(request)) is not None:
        return denied
    if request.content_type != "multipart/form-data":
        return web.json_response(
            {"ok": False, "error_code": "multipart_required", "error": "multipart/form-data required"},
            status=400,
        )
    if request.content_length and request.content_length > MAX_UI_BUNDLE_BYTES + 1024 * 1024:
        return web.json_response(
            {"ok": False, "error_code": "bundle_size_invalid", "error": "UI bundle archive too large"},
            status=413,
        )
    reader = await request.multipart()
    payload = bytearray()
    on_conflict = "prompt"
    async for part in reader:
        if part.name == "on_conflict":
            on_conflict = (await part.text()).strip() or "prompt"
            continue
        if part.name not in {"file", "bundle"}:
            continue
        while chunk := await part.read_chunk():
            if len(payload) + len(chunk) > MAX_UI_BUNDLE_BYTES:
                return web.json_response(
                    {"ok": False, "error_code": "bundle_size_invalid", "error": "UI bundle archive too large"},
                    status=413,
                )
            payload.extend(chunk)
    try:
        result = _manager(request).install_zip(bytes(payload), on_conflict=on_conflict)
    except UiBundleError as exc:
        return _error_response(exc)
    return web.json_response(result)


async def api_ui_bundle_activate(request: web.Request) -> web.Response:
    if (denied := require_content_owner(request)) is not None:
        return denied
    if (denied := _require_confirmed_request(request)) is not None:
        return denied
    try:
        body = await request.json()
    except (ValueError, TypeError):
        return web.json_response(
            {"ok": False, "error_code": "invalid_json", "error": "JSON object required"},
            status=400,
        )
    if not isinstance(body, dict):
        return web.json_response(
            {"ok": False, "error_code": "invalid_json", "error": "JSON object required"},
            status=400,
        )
    try:
        result = _manager(request).activate(
            str(body.get("bundle_id") or ""),
            on_conflict=str(body.get("on_conflict") or "prompt"),
        )
    except UiBundleError as exc:
        return _error_response(exc)
    return web.json_response(result)


async def api_ui_bundle_rollback(request: web.Request) -> web.Response:
    if (denied := require_content_owner(request)) is not None:
        return denied
    if (denied := _require_confirmed_request(request)) is not None:
        return denied
    try:
        result = _manager(request).rollback()
    except UiBundleError as exc:
        return _error_response(exc)
    return web.json_response(result)


def register_ui_bundles(app: web.Application) -> None:
    app.router.add_get("/api/system/ui-bundle/status", api_ui_bundle_status)
    app.router.add_get("/api/system/ui-bundle/check", api_ui_bundle_check)
    app.router.add_post("/api/system/ui-bundle/download", api_ui_bundle_download)
    app.router.add_post("/api/system/ui-bundle/apply-staged", api_ui_bundle_apply_staged)
    app.router.add_post("/api/system/ui-bundle/install", api_ui_bundle_install)
    app.router.add_post("/api/system/ui-bundle/activate", api_ui_bundle_activate)
    app.router.add_post("/api/system/ui-bundle/rollback", api_ui_bundle_rollback)
