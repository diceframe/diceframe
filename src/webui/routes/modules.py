"""Content-module catalogue HTTP routes (API-00)."""

from __future__ import annotations

import logging

from aiohttp import web

from src.plugin_host.package_limits import MAX_PLUGIN_PACKAGE_BYTES
from src.webui.access_control import SEAT_TOKEN_HEADER
from src.webui.errors import error_payload
from src.webui.routes._common import _get_api, _require_confirmed_request, is_owner_or_local_host
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.services.modules import ModuleImpactStale, ModuleInUse
from src.localization.messages import t

logger = logging.getLogger("trpg")


def _failure(key: str, exc: BaseException, *, code: str, status: int) -> web.Response:
    logger.warning("module route rejected %s: %s", key, exc)
    return web.json_response(error_payload(key, code=code), status=status)


def _viewer_is_gm(request: web.Request) -> bool:
    """包内容浏览的视角判定（issue #708）。

    - 有访问密码：非房主请求在中间件已被拒（401），这里按房主凭据判定，
      作为纵深防御——就算未来有旁路到达本路由，玩家视角也 fail-closed；
    - 无访问密码：没有可验证的身份边界。主机直开（无 share 标记）按 GM
      视角，保住创作工坊的正常使用；带 share 身份（``?user=`` / 席位令牌）
      的请求一律按玩家视角过滤。
    """

    if bool(request.get("owner_authenticated")):
        return True
    if bool(request.get(ACCESS_PASSWORD_CONFIGURED_KEY)):
        return False
    share_marked = bool(
        request.query.get("user")
        or request.headers.get(SEAT_TOKEN_HEADER)
        or request.get("seat_token_uid")
    )
    return not share_marked


def _viewer_role(request: web.Request) -> str:
    """Viewer role for declarative view projection (owner preview / gm / player)."""

    if is_owner_or_local_host(request):
        return "owner"
    return "gm" if _viewer_is_gm(request) else "player"


async def api_modules(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_modules())


async def api_module_marketplace(request: web.Request) -> web.Response:
    """Online content-module catalogue (FIX-06 §8: ModulesView 的在线区块)."""

    result = await _get_api(request).list_module_marketplace(
        request.query.get("keyword", ""),
        request.query.get("ruleset", ""),
    )
    return web.json_response(result, status=200 if result.get("ok") else 502)


async def api_module_detail(request: web.Request) -> web.Response:
    result = _get_api(request).module_detail(
        request.match_info["module_id"], viewer_is_gm=_viewer_is_gm(request),
    )
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_module_adventures(request: web.Request) -> web.Response:
    result = _get_api(request).module_adventures(request.match_info["module_id"])
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_module_lorebooks(request: web.Request) -> web.Response:
    result = _get_api(request).module_lorebooks(
        request.match_info["module_id"], viewer_is_gm=_viewer_is_gm(request),
    )
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_module_cover(request: web.Request) -> web.StreamResponse:
    """已安装内容包的封面：只从包目录读文件，绝不代抓第三方地址。"""

    try:
        path = _get_api(request).module_cover_file(request.match_info["module_id"])
    except KeyError as exc:
        logger.warning("module cover not found: %s", exc)
        raise web.HTTPNotFound(text=t("webui.routes.modules.cover_not_found")) from exc
    # URL 带版本号，版本不变图就不变，所以可以让浏览器长期缓存。
    return web.FileResponse(path, headers={"Cache-Control": "public, max-age=31536000, immutable"})


async def api_module_content(request: web.Request) -> web.Response:
    result = _get_api(request).module_content(
        request.match_info["module_id"],
        request.match_info["kind"],
        request.match_info["key"],
        request.query.get("language", ""),
        viewer_is_gm=_viewer_is_gm(request),
    )
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_module_views(request: web.Request) -> web.Response:
    result = _get_api(request).module_views(
        request.match_info["module_id"],
        surface=request.query.get("surface", ""),
        target_kind=request.query.get("target_kind", ""),
        target_id=request.query.get("target_id", ""),
        language=request.query.get("language", ""),
        viewer_role=_viewer_role(request),
    )
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_module_compatibility(request: web.Request) -> web.Response:
    result = _get_api(request).module_compatibility(request.match_info["module_id"])
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_module_usages(request: web.Request) -> web.Response:
    result = _get_api(request).module_usages(request.match_info["module_id"])
    return web.json_response(result, status=200 if result.get("ok") else 404)


async def api_module_impact(request: web.Request) -> web.Response:
    action = str(request.query.get("action") or "update").strip() or "update"
    result = _get_api(request).module_impact_preview(request.match_info["module_id"], action=action)
    return web.json_response(result, status=200 if result.get("ok") else 404)


def _require_owner_request(request: web.Request) -> web.Response | None:
    if (
        not is_owner_or_local_host(request)
        or request.get("bot_authenticated")
        or request.headers.get("X-Bot-Token")
        or request.get("seat_token_uid")
        or request.headers.get(SEAT_TOKEN_HEADER)
        or request.headers.get("X-Player-Passport")
        or request.query.get("user")
        or request.query.get("share", "").lower() in {"1", "true", "yes"}
    ):
        return web.json_response({"ok": False, "error_code": "OWNER_REQUIRED"}, status=403)
    return None


async def api_module_acquisition_plan(request: web.Request) -> web.Response:
    """Read-only explainable acquisition plan (F02); owner/local host only."""

    if (denied := _require_owner_request(request)) is not None:
        return denied
    try:
        body = await request.json()
    except ValueError as exc:
        return _failure(
            "webui.routes.modules.body_must_be_json_object", exc,
            code="invalid_module_request", status=400,
        )
    if not isinstance(body, dict):
        return web.json_response(
            error_payload("webui.routes.modules.body_must_be_json_object", code="invalid_module_request"),
            status=400,
        )
    from src.webui.services.acquisition_plan import validate_acquisition_plan_body

    validated, err = validate_acquisition_plan_body(body)
    if validated is None:
        return web.json_response(
            {"ok": False, "error_code": err, "read_only": True},
            status=400,
        )
    result = await _get_api(request).plan_module_acquisition(body)
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_module_acquisition_execute(request: web.Request) -> web.Response:
    """Confirmed grouped acquisition (F03); requires owner + X-TRPG-Confirm."""

    if (denied := _require_confirmed_request(request)) is not None:
        return denied
    if (denied := _require_owner_request(request)) is not None:
        return denied
    try:
        body = await request.json()
    except ValueError as exc:
        return _failure(
            "webui.routes.modules.body_must_be_json_object", exc,
            code="invalid_module_request", status=400,
        )
    if not isinstance(body, dict):
        return web.json_response(
            error_payload("webui.routes.modules.body_must_be_json_object", code="invalid_module_request"),
            status=400,
        )
    from src.webui.services.acquisition_execute import validate_acquisition_execute_body

    validated, err = validate_acquisition_execute_body(body)
    if validated is None:
        return web.json_response({"ok": False, "error_code": err}, status=400)
    try:
        result = await _get_api(request).execute_module_acquisition(body)
    except ModuleImpactStale as exc:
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
    except ModuleInUse as exc:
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
    code = str(result.get("error_code") or "")
    if result.get("ok"):
        status = 200
    elif code in {"acquisition_request_id_conflict", "acquisition_in_progress", "impact_fingerprint_mismatch", "plan_digest_mismatch"}:
        status = 409
    else:
        status = 400
    return web.json_response(result, status=status)


async def api_module_import_preview(request: web.Request) -> web.Response:
    if request.content_type != "multipart/form-data":
        return web.json_response(
            {"ok": False, "error": t("webui.routes.modules.preview_multipart_required"), "error_code": "route_modules_preview_multipart_required"}, status=400,
        )
    if request.content_length and request.content_length > MAX_PLUGIN_PACKAGE_BYTES + 1024 * 1024:
        return web.json_response({"ok": False, "error": t("webui.routes.modules.package_too_large"), "error_code": "route_modules_package_too_large"}, status=413)
    try:
        reader = await request.multipart()
        payload = b""
        filename = ""
        async for part in reader:
            if part.name not in {"file", "package"}:
                continue
            filename = str(part.filename or "").strip()
            chunks: list[bytes] = []
            size = 0
            while chunk := await part.read_chunk():
                size += len(chunk)
                if size > MAX_PLUGIN_PACKAGE_BYTES:
                    return web.json_response({"ok": False, "error": t("webui.routes.modules.package_too_large"), "error_code": "route_modules_package_too_large"}, status=413)
                chunks.append(chunk)
            payload = b"".join(chunks)
        if not payload:
            return web.json_response({"ok": False, "error": t("webui.routes.modules.dfplugin_file_missing"), "error_code": "route_modules_dfplugin_file_missing"}, status=400)
        if not filename.lower().endswith(".dfplugin"):
            return web.json_response({"ok": False, "error": t("webui.routes.modules.preview_dfplugin_only"), "error_code": "route_modules_preview_dfplugin_only"}, status=400)
        result = _get_api(request).preview_module_import(payload)
    except ValueError as exc:
        return _failure(
            "webui.routes.modules.invalid_module_request", exc,
            code="invalid_module_request", status=400,
        )
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_module_import(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    if request.content_type != "multipart/form-data":
        return web.json_response(
            {"ok": False, "error": t("webui.routes.modules.install_multipart_required"), "error_code": "route_modules_install_multipart_required"}, status=400,
        )
    if request.content_length and request.content_length > MAX_PLUGIN_PACKAGE_BYTES + 1024 * 1024:
        return web.json_response({"ok": False, "error": t("webui.routes.modules.package_too_large"), "error_code": "route_modules_package_too_large"}, status=413)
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
            while chunk := await part.read_chunk():
                size += len(chunk)
                if size > MAX_PLUGIN_PACKAGE_BYTES:
                    return web.json_response({"ok": False, "error": t("webui.routes.modules.package_too_large"), "error_code": "route_modules_package_too_large"}, status=413)
                chunks.append(chunk)
            payload = b"".join(chunks)
        if not payload:
            return web.json_response({"ok": False, "error": t("webui.routes.modules.dfplugin_file_missing"), "error_code": "route_modules_dfplugin_file_missing"}, status=400)
        if not filename.lower().endswith(".dfplugin"):
            return web.json_response({"ok": False, "error": t("webui.routes.modules.install_dfplugin_only"), "error_code": "route_modules_install_dfplugin_only"}, status=400)
        result = await _get_api(request).import_module(
            payload, overwrite, **({"expected_impact_fingerprint": expected_fp} if expected_fp else {}),
        )
    except ModuleImpactStale as exc:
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
    except ModuleInUse as exc:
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
    except ValueError as exc:
        logger.warning("module import rejected: %s", exc)
        detail = str(exc).strip()
        return web.json_response(
            {
                "ok": False,
                "error": detail or t("webui.routes.modules.invalid_module_request"),
                "error_code": "invalid_module_request",
            },
            status=400,
        )
    return web.json_response(result, status=200 if result.get("ok") else 400)


async def api_external_module_preview(request: web.Request) -> web.Response:
    """Preview Foundry/Fantasy Grounds metadata without installing or executing it."""

    if request.content_type != "multipart/form-data":
        return web.json_response(
            {"ok": False, "error": t("webui.routes.modules.external_preview_multipart_required"), "error_code": "route_modules_external_preview_multipart_required"}, status=400,
        )
    if request.content_length and request.content_length > MAX_PLUGIN_PACKAGE_BYTES:
        return web.json_response({"ok": False, "error": t("webui.routes.modules.external_module_too_large"), "error_code": "route_modules_external_module_too_large"}, status=413)
    try:
        reader = await request.multipart()
        payload = b""
        filename = ""
        async for part in reader:
            if part.name not in {"file", "package"}:
                continue
            filename = str(part.filename or "").strip()
            chunks: list[bytes] = []
            size = 0
            while chunk := await part.read_chunk():
                size += len(chunk)
                if size > MAX_PLUGIN_PACKAGE_BYTES:
                    return web.json_response({"ok": False, "error": t("webui.routes.modules.external_module_too_large"), "error_code": "route_modules_external_module_too_large"}, status=413)
                chunks.append(chunk)
            payload = b"".join(chunks)
        if not payload:
            return web.json_response({"ok": False, "error": t("webui.routes.modules.external_metadata_missing"), "error_code": "route_modules_external_metadata_missing"}, status=400)
        result = _get_api(request).preview_external_module_import(payload, filename)
    except ValueError as exc:
        return _failure(
            "webui.routes.modules.invalid_module_request", exc,
            code="invalid_module_request", status=400,
        )
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_module_marketplace_install(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
    except ValueError as exc:
        return _failure(
            "webui.routes.modules.body_must_be_json_object", exc,
            code="invalid_module_request", status=400,
        )
    if not isinstance(body, dict):
        return web.json_response(
            error_payload("webui.routes.modules.body_must_be_json_object", code="invalid_module_request"),
            status=400,
        )
    try:
        expected_fp = str(body.get("expected_impact_fingerprint") or "").strip()
        result = await _get_api(request).install_marketplace_module(
            request.match_info["module_id"],
            bool(body.get("overwrite")),
            **({"expected_impact_fingerprint": expected_fp} if expected_fp else {}),
        )
    except ModuleImpactStale as exc:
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
    except ModuleInUse as exc:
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
    except ValueError as exc:
        logger.warning("module marketplace install rejected: %s", exc)
        detail = str(exc).strip()
        return web.json_response(
            {
                "ok": False,
                "error": detail or t("webui.routes.modules.invalid_module_request"),
                "error_code": "invalid_module_request",
            },
            status=400,
        )
    return web.json_response(result, status=200 if result.get("ok") else 400)


def register_modules(app: web.Application) -> None:
    from src.webui.routes.content_stores import register as register_stores
    from src.webui.routes.module_resources import register
    register_stores(app)
    register(app)
    app.router.add_get("/api/modules", api_modules)
    # 先注册静态段：``/api/modules/{module_id}`` 会吞掉 ``marketplace``。
    app.router.add_get("/api/modules/marketplace", api_module_marketplace)
    app.router.add_post("/api/modules/acquisition-plan", api_module_acquisition_plan)
    app.router.add_post("/api/modules/acquisition-execute", api_module_acquisition_execute)
    app.router.add_post("/api/modules/import", api_module_import)
    app.router.add_post("/api/modules/external/preview", api_external_module_preview)
    app.router.add_post("/api/modules/{module_id}/install", api_module_marketplace_install)
    app.router.add_get("/api/modules/{module_id}/adventures", api_module_adventures)
    app.router.add_get("/api/modules/{module_id}/lorebooks", api_module_lorebooks)
    app.router.add_get("/api/modules/{module_id}/cover", api_module_cover)
    app.router.add_get("/api/modules/{module_id}/content/{kind}/{key}", api_module_content)
    app.router.add_get("/api/modules/{module_id}/views", api_module_views)
    app.router.add_get("/api/modules/{module_id}/compatibility", api_module_compatibility)
    app.router.add_get("/api/modules/{module_id}/usages", api_module_usages)
    app.router.add_get("/api/modules/{module_id}/impact", api_module_impact)
    app.router.add_post("/api/modules/import/preview", api_module_import_preview)
    app.router.add_get("/api/modules/{module_id}", api_module_detail)
