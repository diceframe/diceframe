"""通用插件 HTTP API。"""
from __future__ import annotations

import logging
from typing import Any

from aiohttp import web
from src.plugin_host.package_limits import MAX_PLUGIN_PACKAGE_BYTES
from src.plugin_host.mechanics.diagnostics import MechanicsRuntimeError
from src.plugin_host.runtime_protocol import PluginInvocationError, PluginProtocolError
from src.webui.errors import error_payload
from src.webui.routes._common import _get_api, _require_confirmed_request, content_disposition_attachment
from src.webui.services.modules import ModuleImpactStale, ModuleInUse
from src.webui.services.plugins import SANDBOX_GATE_CODES
from src.localization.messages import t
from src.webui.viewer import viewer_for

logger = logging.getLogger("trpg")


def _failure(key: str, exc: BaseException, *, code: str, status: int) -> web.Response:
    """Declare the error code at the raise site and keep the exception in the log."""

    logger.warning("plugin route rejected %s: %s", key, exc)
    return web.json_response(error_payload(key, code=code), status=status)


def _module_in_use_response(exc: ModuleInUse) -> web.Response:
    return web.json_response(
        {
            "ok": False,
            "error_code": "MODULE_IN_USE",
            "module_id": exc.module_id,
            "action": exc.action,
            "games": exc.games,
        },
        status=409,
    )


def _module_impact_stale_response(exc: ModuleImpactStale) -> web.Response:
    return web.json_response(
        {
            "ok": False,
            "error_code": "MODULE_IMPACT_STALE",
            "module_id": exc.module_id,
            "action": exc.action,
            "expected_impact_fingerprint": exc.expected_fingerprint,
            "actual_impact_fingerprint": exc.actual_fingerprint,
            "games": exc.games,
        },
        status=409,
    )

async def api_plugins(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_plugins())

async def api_plugin_dependencies(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_plugin_dependencies())

async def api_plugin_types(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_plugin_types())

async def api_plugin_ui(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_plugin_ui())

async def api_plugins_rescan(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    result = await _get_api(request).rescan_plugins()
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_detail(request: web.Request) -> web.Response:
    try: return web.json_response(_get_api(request).plugin_detail(request.match_info["plugin_id"]))
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)

async def api_plugin_docs(request: web.Request) -> web.Response:
    try:
        locale = str(request.query.get("locale") or "").strip()
        result = _get_api(request).read_plugin_docs(request.match_info["plugin_id"], locale=locale)
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    return web.json_response(result, status=200 if result.get("ok") else 404)


def _viewer_is_gm(request: web.Request) -> bool:
    # A route may only pass this flag after an owning game service has
    # established it; query parameters never grant GM access.
    return bool(request.get("plugin_viewer_is_gm", False))


async def api_plugin_rulebooks(request: web.Request) -> web.Response:
    api = _get_api(request)
    plugin_id = request.match_info["plugin_id"]
    is_gm = _viewer_is_gm(request)
    if not is_gm:
        gate = getattr(api, "plugin_rulebook_accessible_for_game", None)
        if callable(gate) and not gate(plugin_id, is_legacy=True):
            return web.json_response(
                error_payload("webui.routes.plugins.plugin_not_found", code="plugin_not_found"),
                status=404,
            )
    try:
        result = api.list_plugin_rulebooks(plugin_id, viewer_is_gm=is_gm)
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_plugin_rulebook(request: web.Request) -> web.Response:
    api = _get_api(request)
    plugin_id = request.match_info["plugin_id"]
    is_gm = _viewer_is_gm(request)
    if not is_gm:
        gate = getattr(api, "plugin_rulebook_accessible_for_game", None)
        if callable(gate) and not gate(plugin_id, is_legacy=True):
            return web.json_response(
                error_payload("webui.routes.plugins.plugin_not_found", code="plugin_not_found"),
                status=404,
            )
    try:
        result = api.read_plugin_rulebook(
            plugin_id, request.match_info["book_id"], viewer_is_gm=is_gm,
        )
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    return web.json_response(result, status=200 if result.get("ok") else 404)


def _game_allows_plugin(api: Any, instance: Any, plugin_id: str) -> bool:
    """Enforce per-game selection, active state, and global allowlist for rulebook reads."""
    from src.webui.content_scope import allowed_plugin_ids_for_instance

    pid = str(plugin_id or "")
    if not pid:
        return False
    allowed = allowed_plugin_ids_for_instance(instance)
    if allowed is not None and pid not in allowed:
        return False
    is_legacy = allowed is None
    gate = getattr(api, "plugin_rulebook_accessible_for_game", None)
    if callable(gate):
        return bool(gate(pid, is_legacy=is_legacy))
    if is_legacy:
        checker = getattr(api, "legacy_game_allows_plugin", None)
        if callable(checker):
            return bool(checker(pid))
    return True


async def api_game_plugin_rulebooks(request: web.Request) -> web.Response:
    """Game-scoped rulebook projection with server-derived GM authority."""

    api = _get_api(request)
    instance = api.get_game_instance(request.match_info["game_key"])
    viewer = viewer_for(request, instance)
    if instance is None:
        return web.json_response(
            error_payload("webui.routes.plugins.game_not_found", code="game_not_found"), status=404
        )
    if not viewer.is_member:
        return web.json_response(
            error_payload("webui.routes.plugins.game_member_required", code="game_member_required"),
            status=403,
        )
    plugin_id = request.match_info["plugin_id"]
    if not _game_allows_plugin(api, instance, plugin_id):
        return web.json_response(
            error_payload("webui.routes.plugins.plugin_not_found", code="plugin_not_found"),
            status=404,
        )
    try:
        result = api.list_plugin_rulebooks(plugin_id, viewer_is_gm=viewer.is_gm)
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_game_plugin_rulebook(request: web.Request) -> web.Response:
    api = _get_api(request)
    instance = api.get_game_instance(request.match_info["game_key"])
    viewer = viewer_for(request, instance)
    if instance is None:
        return web.json_response(
            error_payload("webui.routes.plugins.game_not_found", code="game_not_found"), status=404
        )
    if not viewer.is_member:
        return web.json_response(
            error_payload("webui.routes.plugins.game_member_required", code="game_member_required"),
            status=403,
        )
    plugin_id = request.match_info["plugin_id"]
    if not _game_allows_plugin(api, instance, plugin_id):
        return web.json_response(
            error_payload("webui.routes.plugins.plugin_not_found", code="plugin_not_found"),
            status=404,
        )
    try:
        result = api.read_plugin_rulebook(
            plugin_id, request.match_info["book_id"],
            viewer_is_gm=viewer.is_gm,
        )
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    return web.json_response(result, status=200 if result.get("ok") else 404)

def _gate_status(code: str) -> int:
    return 503 if code == "mechanics_host_unavailable" else 400


def _plugin_mutation_response(result: Any) -> web.Response:
    """Service results with ``ok: False`` must leave the success status range."""

    status = 200
    if isinstance(result, dict) and result.get("ok") is False:
        status = _gate_status(str(result.get("error_code") or result.get("code") or ""))
    return web.json_response(result, status=status)


def _mechanics_gate_response(exc: MechanicsRuntimeError) -> web.Response:
    logger.warning("plugin mechanics gate rejected request: %s", exc.code)
    return web.json_response(
        error_payload(f"webui.services.plugins.{exc.code}", code=exc.code),
        status=_gate_status(exc.code),
    )


async def api_plugin_config(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("config body must be an object")
        emergency_revoke = body.get("emergency_revoke") is True
        expected_fp = str(body.get("expected_impact_fingerprint") or "").strip()
        changes = {
            k: v for k, v in body.items()
            if k not in {"emergency_revoke", "expected_impact_fingerprint"}
        }
        kwargs: dict[str, Any] = {}
        if emergency_revoke:
            kwargs["emergency_revoke"] = True
        if expected_fp:
            kwargs["expected_impact_fingerprint"] = expected_fp
        result = await _get_api(request).update_plugin_config(
            request.match_info["plugin_id"], changes, **kwargs,
        )
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    except ModuleImpactStale as exc: return _module_impact_stale_response(exc)
    except ModuleInUse as exc: return _module_in_use_response(exc)
    except MechanicsRuntimeError as exc:
        if exc.code not in SANDBOX_GATE_CODES:
            raise
        return _mechanics_gate_response(exc)
    except ValueError as exc:
        return _failure(
            "webui.routes.plugins.plugin_request_rejected", exc,
            code="plugin_request_rejected", status=400,
        )
    return _plugin_mutation_response(result)

async def api_plugin_control(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    body: dict[str, Any] = {}
    if request.can_read_body:
        try:
            raw = await request.json()
            if isinstance(raw, dict):
                body = raw
        except Exception:
            body = {}
    kwargs: dict[str, Any] = {}
    if body.get("emergency_revoke") is True:
        kwargs["emergency_revoke"] = True
    expected_fp = str(body.get("expected_impact_fingerprint") or "").strip()
    if expected_fp:
        kwargs["expected_impact_fingerprint"] = expected_fp
    try:
        result = await _get_api(request).control_plugin(
            request.match_info["plugin_id"], request.match_info["action"], **kwargs,
        )
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    except ModuleImpactStale as exc: return _module_impact_stale_response(exc)
    except ModuleInUse as exc: return _module_in_use_response(exc)
    except MechanicsRuntimeError as exc:
        if exc.code not in SANDBOX_GATE_CODES:
            raise
        return _mechanics_gate_response(exc)
    return _plugin_mutation_response(result)

async def api_plugin_install(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    if request.content_type != "multipart/form-data":
        return web.json_response({"ok":False,"error":t("webui.routes.plugins.install_multipart_required"), "error_code": "route_plugins_install_multipart_required"},status=400)
    if request.content_length and request.content_length > MAX_PLUGIN_PACKAGE_BYTES + 1024 * 1024:
        return web.json_response({"ok":False,"error":t("webui.routes.plugins.package_too_large"), "error_code": "route_plugins_package_too_large"},status=413)
    try:
        reader = await request.multipart()
        payload = b""
        filename = ""
        overwrite = False
        expected_fp = ""
        async for part in reader:
            if part.name in {"overwrite", "replace"}:
                overwrite = (await part.text()).strip().lower() in {"1", "true", "yes", "on"}
                continue
            if part.name == "expected_impact_fingerprint":
                expected_fp = (await part.text()).strip()
                continue
            if part.name not in {"file", "package"}:
                continue
            filename = str(part.filename or "").strip()
            chunks: list[bytes] = []
            size = 0
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_PLUGIN_PACKAGE_BYTES:
                    return web.json_response({"ok":False,"error":t("webui.routes.plugins.package_too_large"), "error_code": "route_plugins_package_too_large"},status=413)
                chunks.append(chunk)
            payload = b"".join(chunks)
        if not payload:
            return web.json_response({"ok":False,"error":t("webui.routes.plugins.dfplugin_file_missing"), "error_code": "route_plugins_dfplugin_file_missing"},status=400)
        if not filename.lower().endswith(".dfplugin"):
            return web.json_response({"ok":False,"error":t("webui.routes.plugins.install_dfplugin_only"), "error_code": "route_plugins_install_dfplugin_only"},status=400)
        result = await _get_api(request).install_plugin(
            payload, overwrite, **({"expected_impact_fingerprint": expected_fp} if expected_fp else {}),
        )
    except ModuleImpactStale as exc:
        return _module_impact_stale_response(exc)
    except ModuleInUse as exc:
        return _module_in_use_response(exc)
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)


async def api_plugin_group_install(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    if request.content_type != "multipart/form-data":
        return web.json_response(
            error_payload("webui.routes.plugins.group_install_multipart_required"), status=400
        )
    try:
        reader = await request.multipart()
        payloads: list[bytes] = []
        overwrite = False
        expected_fp = ""
        total = 0
        async for part in reader:
            if part.name in {"overwrite", "replace"}:
                overwrite = (await part.text()).strip().lower() in {"1", "true", "yes", "on"}
                continue
            if part.name == "expected_impact_fingerprint":
                expected_fp = (await part.text()).strip()
                continue
            if part.name not in {"file", "package", "files", "packages"}:
                continue
            chunks: list[bytes] = []
            size = 0
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                size += len(chunk)
                total += len(chunk)
                if size > MAX_PLUGIN_PACKAGE_BYTES or total > MAX_PLUGIN_PACKAGE_BYTES * 32:
                    return web.json_response(
                        error_payload("webui.routes.plugins.group_package_too_large"), status=413
                    )
                chunks.append(chunk)
            if chunks:
                payloads.append(b"".join(chunks))
        if not payloads or len(payloads) > 32:
            return web.json_response(
                error_payload("webui.routes.plugins.group_file_count_invalid"), status=400
            )
        result = await _get_api(request).install_plugin_group(
            payloads, overwrite, **({"expected_impact_fingerprint": expected_fp} if expected_fp else {}),
        )
    except ModuleImpactStale as exc:
        return _module_impact_stale_response(exc)
    except ModuleInUse as exc:
        return _module_in_use_response(exc)
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result, status=200 if result.get("ok") else 400)

async def api_plugin_marketplace(request: web.Request) -> web.Response:
    result = await _get_api(request).list_plugin_marketplace()
    return web.json_response(result,status=200 if result.get("ok") else 502)

async def api_plugin_contributions(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_plugin_contributions(request.query.get("kind", "")))

async def api_plugin_themes(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_plugin_themes())

async def api_plugin_tools(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_plugin_tools())

async def api_plugin_tool_invoke(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok":False,"error":t("webui.routes.plugins.body_must_be_json_object"), "error_code": "route_plugins_body_must_be_json_object"},status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok":False,"error":t("webui.routes.plugins.body_must_be_json_object"), "error_code": "route_plugins_body_must_be_json_object"},status=400)
    arguments = body.get("arguments", {})
    context = body.get("context", {})
    if not isinstance(arguments, dict) or not isinstance(context, dict):
        return web.json_response({"ok":False,"error":t("webui.routes.plugins.arguments_context_not_object"), "error_code": "route_plugins_arguments_context_not_object"},status=400)
    try:
        result = await _get_api(request).invoke_plugin_tool(
            request.match_info["plugin_id"],
            request.match_info["tool_name"],
            arguments,
            context,
        )
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    except ModuleInUse as exc:
        return _module_in_use_response(exc)
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    except PluginInvocationError as exc:
        return _failure("webui.routes.plugins.plugin_invocation_failed", exc, code="plugin_invocation_failed", status=422)
    except PluginProtocolError as exc:
        return _failure("webui.routes.plugins.plugin_protocol_error", exc, code="plugin_protocol_error", status=502)
    return web.json_response(result)

async def api_plugin_content(request: web.Request) -> web.Response:
    try:
        result = _get_api(request).list_plugin_content(
            request.query.get("kind", ""),
            request.query.get("world_id", ""),
            request.query.get("rule_id", ""),
            request.query.get("language", ""),
        )
        return web.json_response(result)
    except ValueError as exc:
        logger.warning("plugin content validation failed: %s", exc)
        detail = str(exc).strip()
        return web.json_response(
            {
                "ok": False,
                "code": "CONTENT_VALIDATION_FAILED",
                "error_code": "CONTENT_VALIDATION_FAILED",
                "error": detail or t("webui.routes.plugins.content_validation_failed"),
            },
            status=422,
        )

async def api_plugin_content_import(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        body = await request.json()
        result = _get_api(request).import_plugin_content(
            body.get("kind", ""),
            body.get("id", body.get("resource_id", "")),
            body.get("plugin_id", ""),
            body.get("target_world_id", body.get("world_id", "")),
            bool(body.get("overwrite")),
            body.get("target_book_id", body.get("book_id", "")),
        )
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_content_import_all(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        body = await request.json()
        result = _get_api(request).import_all_plugin_content(
            body.get("plugin_id", ""),
            body.get("target_world_id", body.get("world_id", "")),
            body.get("target_book_id", body.get("book_id", "")),
        )
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_export(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        body = await request.json()
    except Exception:
        return web.json_response({"ok":False,"error":t("webui.routes.plugins.body_must_be_json_object"), "error_code": "route_plugins_body_must_be_json_object"},status=400)
    if not isinstance(body, dict):
        return web.json_response({"ok":False,"error":t("webui.routes.plugins.body_must_be_json_object"), "error_code": "route_plugins_body_must_be_json_object"},status=400)
    try:
        result = _get_api(request).export_content_pack(
            body.get("plugin_id", ""),
            body.get("name", ""),
            body.get("version", "0.1.0"),
            body.get("description", ""),
            body.get("world_id", ""),
            body.get("card_ids") or [],
              body.get("rule_id", ""),
              bool(body.get("flat")),
              bool(body.get("include_portraits", True)),
              bool(body.get("include_scene_images", True)),
              body.get("world_scene_image"),
              body.get("rule_scene_image"),
              bool(body.get("include_map", True)),
              body.get("map_background"),
              body.get("map_icons") or [],
              body.get("language", ""),
              body.get("adventure_ids") or [],
              body.get("lorebook_ids") or [],
              body.get("adventure_refs") or [],
              cover_data=body.get("cover_data") or "",
              cover_filename=body.get("cover_filename") or "",
              supported_locales=body.get("supported_locales") or [],
              license=body.get("license") or "",
              license_text=body.get("license_text") or "",
          )
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    if not result.get("ok"):
        return web.json_response(result, status=400)
    filename = str(result.get("filename") or "content-pack.dfplugin")
    return web.Response(
        body=result["payload"],
        content_type="application/zip",
        headers={"Content-Disposition": content_disposition_attachment(filename, fallback="content-pack.dfplugin")},
    )

_PLUGIN_ASSET_CONTENT_TYPES = {
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}
# A theme asset opened directly is a same-origin document. Sandbox it and block
# every network/active-content capability even if sanitization ever regresses.
_PLUGIN_ASSET_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; sandbox"


async def api_plugin_asset(request: web.Request) -> web.StreamResponse:
    try:
        path = _get_api(request).plugin_asset_path(request.match_info["plugin_id"], request.match_info["path"])
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    headers = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"}
    content_type = _PLUGIN_ASSET_CONTENT_TYPES.get(path.suffix.lower())
    if content_type:
        headers["Content-Type"] = content_type
    if path.suffix.lower() == ".svg":
        headers["Content-Security-Policy"] = _PLUGIN_ASSET_CSP
        headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return web.FileResponse(path, headers=headers)


# prebuilt UI 生产路由已撤下：第三方插件 HTML 从应用自身 origin 下发会把 CSP
# `script-src 'self'` 等于整个 DiceFrame origin；须待独立 origin/nonce 隔离方案
# 后再暴露（PR #754 审查阻塞 5）。host 侧 prebuilt_plugin_ui_descriptor /
# prebuilt_ui_asset_path 与 src/webui/ui_isolation.py 模块保留待复用。

async def api_plugin_marketplace_install(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        body = await request.json()
        plugin_id = str(body.get("plugin_id") or "").strip()
        overwrite = bool(body.get("overwrite"))
        expected_fp = str(body.get("expected_impact_fingerprint") or "").strip()
        if not plugin_id:
            return web.json_response({"ok":False,"error":t("webui.routes.plugins.plugin_id_missing"), "error_code": "route_plugins_plugin_id_missing"},status=400)
        result = await _get_api(request).install_marketplace_plugin(
            plugin_id, overwrite, **({"expected_impact_fingerprint": expected_fp} if expected_fp else {}),
        )
    except ModuleImpactStale as exc:
        return _module_impact_stale_response(exc)
    except ModuleInUse as exc:
        return _module_in_use_response(exc)
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_marketplace_update(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    body: dict[str, Any] = {}
    if request.can_read_body:
        try:
            raw = await request.json()
            if isinstance(raw, dict):
                body = raw
        except Exception:
            body = {}
    expected_fp = str(body.get("expected_impact_fingerprint") or "").strip()
    kwargs: dict[str, Any] = {"expected_impact_fingerprint": expected_fp} if expected_fp else {}
    try:
        result = await _get_api(request).update_marketplace_plugin(request.match_info["plugin_id"], **kwargs)
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    except ModuleImpactStale as exc:
        return _module_impact_stale_response(exc)
    except ModuleInUse as exc:
        return _module_in_use_response(exc)
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_mirrors(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_plugin_mirrors())

async def api_plugin_mirror_add(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        result = _get_api(request).add_plugin_mirror(await request.json())
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_mirror_update(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        result = _get_api(request).update_plugin_mirror(request.match_info["mirror_id"], await request.json())
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_mirror_delete(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        result = _get_api(request).delete_plugin_mirror(request.match_info["mirror_id"])
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_mirror_test(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        body = await request.json()
    except Exception:
        body = {}
    try:
        result = await _get_api(request).test_plugin_mirror(str(body.get("mirror_id") or ""))
    except (KeyError, ValueError) as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_uninstall(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    expected_fp = str(body.get("expected_impact_fingerprint") or "").strip()
    kwargs: dict[str, Any] = {"expected_impact_fingerprint": expected_fp} if expected_fp else {}
    try:
        result = await _get_api(request).uninstall_plugin(request.match_info["plugin_id"], bool(body.get("delete_data")), **kwargs)
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    except ModuleImpactStale as exc:
        return _module_impact_stale_response(exc)
    except ModuleInUse as exc:
        return _module_in_use_response(exc)
    except ValueError as exc:
        return _failure("webui.routes.plugins.plugin_request_rejected", exc, code="plugin_request_rejected", status=400)
    return web.json_response(result,status=200 if result.get("ok") else 400)

async def api_plugin_clear_card_cache(request: web.Request) -> web.Response:
    denied=_require_confirmed_request(request)
    if denied is not None: return denied
    try:
        result = _get_api(request).clear_plugin_card_cache(request.match_info["plugin_id"])
    except KeyError as exc:
        return _failure("webui.routes.plugins.plugin_not_found", exc, code="plugin_not_found", status=404)
    status = 200 if result.get("ok") else 400
    return web.json_response(result,status=status)

def register_plugins(app: web.Application) -> None:
    app.router.add_get("/api/plugins",api_plugins)
    app.router.add_get("/api/plugins/dependencies", api_plugin_dependencies)
    app.router.add_get("/api/plugins/types",api_plugin_types)
    app.router.add_get("/api/plugins/ui", api_plugin_ui)
    app.router.add_post("/api/plugins/rescan",api_plugins_rescan)
    app.router.add_post("/api/plugins/install",api_plugin_install)
    app.router.add_post("/api/plugins/install-group", api_plugin_group_install)
    app.router.add_get("/api/plugins/marketplace",api_plugin_marketplace)
    app.router.add_get("/api/plugins/contributions",api_plugin_contributions)
    app.router.add_get("/api/plugins/themes",api_plugin_themes)
    app.router.add_get("/api/plugins/tools",api_plugin_tools)
    app.router.add_post("/api/plugins/tools/{plugin_id}/{tool_name}",api_plugin_tool_invoke)
    app.router.add_get("/api/plugins/content",api_plugin_content)
    app.router.add_post("/api/plugins/content/import",api_plugin_content_import)
    app.router.add_post("/api/plugins/content/import-all",api_plugin_content_import_all)
    app.router.add_post("/api/plugins/export",api_plugin_export)
    app.router.add_get("/api/plugins/assets/{plugin_id}/{path:.*}",api_plugin_asset)
    app.router.add_post("/api/plugins/marketplace/install",api_plugin_marketplace_install)
    app.router.add_get("/api/plugins/mirrors",api_plugin_mirrors)
    app.router.add_post("/api/plugins/mirrors",api_plugin_mirror_add)
    app.router.add_post("/api/plugins/mirrors/test",api_plugin_mirror_test)
    app.router.add_put("/api/plugins/mirrors/{mirror_id}",api_plugin_mirror_update)
    app.router.add_delete("/api/plugins/mirrors/{mirror_id}",api_plugin_mirror_delete)
    app.router.add_get("/api/plugins/{plugin_id}",api_plugin_detail)
    app.router.add_get("/api/plugins/{plugin_id}/docs",api_plugin_docs)
    app.router.add_get("/api/plugins/{plugin_id}/rulebooks", api_plugin_rulebooks)
    app.router.add_get("/api/plugins/{plugin_id}/rulebooks/{book_id}", api_plugin_rulebook)
    app.router.add_put("/api/plugins/{plugin_id}/config",api_plugin_config)
    app.router.add_delete("/api/plugins/{plugin_id}",api_plugin_uninstall)
    app.router.add_post("/api/plugins/{plugin_id}/update",api_plugin_marketplace_update)
    app.router.add_post("/api/plugins/{plugin_id}/card-cache/clear",api_plugin_clear_card_cache)
    app.router.add_get("/api/games/{game_key}/plugins/{plugin_id}/rulebooks", api_game_plugin_rulebooks)
    app.router.add_get("/api/games/{game_key}/plugins/{plugin_id}/rulebooks/{book_id}", api_game_plugin_rulebook)
    app.router.add_post(r"/api/plugins/{plugin_id}/{action:start|stop|restart}",api_plugin_control)
