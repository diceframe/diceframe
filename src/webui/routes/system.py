"""System metadata routes."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aiohttp import web

from src.content.prompt_overrides import (
    list_prompt_templates,
    reset_prompt_override,
    save_prompt_override,
)
from src.web_transport.local_addresses import reachable_host_candidates
from src.webui.errors import error_payload
from src.webui.routes._common import _get_api, content_disposition_attachment, _require_confirmed_request
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.ui_preferences_store import read_ui_preferences, write_ui_preferences
from src.localization.messages import t

logger = logging.getLogger("trpg")


async def api_update_check(request: web.Request) -> web.Response:
    raw = request.query.get("prerelease")
    override = raw.strip().lower() in {"1", "true", "yes"} if raw is not None else None
    force = str(request.query.get("force") or "").strip().lower() in {"1", "true", "yes"}
    headers = {"Cache-Control": "no-store"} if force else None
    return web.json_response(await _get_api(request).check_updates(override), headers=headers)


async def api_runtime_log_status(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).runtime_log_status())


async def api_clear_runtime_logs(request: web.Request) -> web.Response:
    if denied := _require_confirmed_request(request):
        return denied
    return web.json_response(_get_api(request).clear_runtime_logs())


async def api_export_runtime_logs(request: web.Request) -> web.Response:
    try:
        payload, _file_count = _get_api(request).export_runtime_logs()
    except FileNotFoundError as exc:
        logger.warning("runtime log export resource missing: %s", exc)
        return web.json_response(
            error_payload(
                "webui.routes.system.system_resource_not_found",
                code="system_resource_not_found",
            ),
            status=404,
        )
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"DiceFrame-runtime-logs-{timestamp}.zip"
    return web.Response(
        body=payload,
        content_type="application/zip",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": content_disposition_attachment(filename, fallback="DiceFrame-runtime-logs.zip"),
        },
    )



async def api_network_addresses(request: web.Request) -> web.Response:
    """本机对外可达的候选服务器地址。

    浏览器只知道自己访问用的那个 origin——GM 在本机打开的通常是 localhost，
    对手机毫无意义。二维码里该编哪个地址，只有服务端答得上来。

    仅对 owner 会话开放：它暴露的是内网拓扑，不属于匿名可探测的信息。
    """
    owner_allowed = not request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False) or bool(
        request.get("owner_authenticated", False)
    )
    if not owner_allowed:
        return web.json_response({"ok": False, "error": t("webui.routes.system.admin_session_required"), "error_code": "route_system_admin_session_required"}, status=403)
    transport = request.app.get("web_transport")
    endpoint = getattr(transport, "endpoint", None)
    if endpoint is None:
        return web.json_response(
            {"ok": False, "error": t("webui.routes.system.transport_not_ready"), "error_code": "route_system_transport_not_ready"},
            status=503,
        )
    addresses = [
        {"host": host, "url": endpoint.url(host)}
        for host in reachable_host_candidates()
    ]
    return web.json_response(
        {
            "ok": True,
            "scheme": endpoint.scheme,
            "port": endpoint.port,
            "addresses": addresses,
        },
        headers={"Cache-Control": "no-store"},
    )


async def api_ui_preferences_get(request: web.Request) -> web.Response:
    api = _get_api(request)
    prefs = read_ui_preferences(api.data_dir)
    return web.json_response({"ok": True, "preferences": prefs}, headers={"Cache-Control": "no-store"})


async def api_ui_preferences_update(request: web.Request) -> web.Response:
    owner_allowed = not request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False) or bool(
        request.get("owner_authenticated", False)
    )
    if not owner_allowed:
        return web.json_response(
            {
                "ok": False,
                "error": t("webui.routes.system.admin_session_required"),
                "error_code": "route_system_admin_session_required",
            },
            status=403,
        )
    try:
        body = await request.json()
    except (ValueError, TypeError):
        body = None
    payload = body.get("preferences") if isinstance(body, dict) and "preferences" in body else body
    try:
        updated = write_ui_preferences(_get_api(request).data_dir, payload)
    except ValueError as exc:
        return web.json_response(
            {"ok": False, "error": str(exc), "error_code": "invalid_ui_preferences"},
            status=400,
        )
    return web.json_response({"ok": True, "preferences": updated}, headers={"Cache-Control": "no-store"})


def _prompts_dir(api: Any = None) -> Path:
    configured = getattr(api, "prompts_dir", None)
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[3] / "prompts"


def _owner_required_error(request: web.Request) -> web.Response | None:
    owner_allowed = not request.get(ACCESS_PASSWORD_CONFIGURED_KEY, False) or bool(
        request.get("owner_authenticated", False)
    )
    if owner_allowed:
        return None
    return web.json_response(
        {
            "ok": False,
            "error": t("webui.routes.system.admin_session_required"),
            "error_code": "route_system_admin_session_required",
        },
        status=403,
    )


async def api_system_prompts_list(request: web.Request) -> web.Response:
    if denied := _owner_required_error(request):
        return denied
    api = _get_api(request)
    templates = list_prompt_templates(_prompts_dir(api), api.data_dir)
    return web.json_response({"ok": True, "templates": templates}, headers={"Cache-Control": "no-store"})


async def api_system_prompt_save(request: web.Request) -> web.Response:
    if denied := _owner_required_error(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    filename = request.match_info["filename"]
    try:
        body = await request.json()
    except (ValueError, TypeError):
        body = None
    content = body.get("content") if isinstance(body, dict) else None
    if not isinstance(content, str):
        return web.json_response(
            {
                "ok": False,
                "error": t("webui.routes.system.prompt_override_invalid"),
                "error_code": "invalid_prompt_override",
            },
            status=400,
        )
    try:
        result = save_prompt_override(_get_api(request).data_dir, filename, content)
    except ValueError:
        return web.json_response(
            {
                "ok": False,
                "error": t("webui.routes.system.prompt_override_invalid"),
                "error_code": "invalid_prompt_override",
            },
            status=400,
        )
    return web.json_response(result, headers={"Cache-Control": "no-store"})


async def api_system_prompt_reset(request: web.Request) -> web.Response:
    if denied := _owner_required_error(request):
        return denied
    if denied := _require_confirmed_request(request):
        return denied
    filename = request.match_info["filename"]
    try:
        result = reset_prompt_override(_get_api(request).data_dir, filename)
    except ValueError:
        return web.json_response(
            {
                "ok": False,
                "error": t("webui.routes.system.prompt_override_invalid"),
                "error_code": "invalid_prompt_override",
            },
            status=400,
        )
    return web.json_response(result, headers={"Cache-Control": "no-store"})


def register_system(app: web.Application) -> None:
    app.router.add_get("/api/system/network", api_network_addresses)
    app.router.add_get("/api/system/update-check", api_update_check)
    app.router.add_get("/api/system/runtime-logs", api_runtime_log_status)
    app.router.add_get("/api/system/runtime-logs/export", api_export_runtime_logs)
    app.router.add_post("/api/system/runtime-logs/clear", api_clear_runtime_logs)
    app.router.add_get("/api/system/ui-preferences", api_ui_preferences_get)
    app.router.add_post("/api/system/ui-preferences", api_ui_preferences_update)
    app.router.add_get("/api/system/prompts", api_system_prompts_list)
    app.router.add_put("/api/system/prompts/{filename}", api_system_prompt_save)
    app.router.add_delete("/api/system/prompts/{filename}", api_system_prompt_reset)
