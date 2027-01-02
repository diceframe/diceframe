"""Creator Studio project routes (C01)."""

from __future__ import annotations

import asyncio
import logging

from aiohttp import web

from src.webui.errors import error_payload
from src.webui.routes._common import _get_api, _require_confirmed_request, content_disposition_attachment
from src.webui.services import creator_playtest

logger = logging.getLogger("trpg")


_STALE_REVISION_MARKER = "版本已变化"


def _is_stale_revision_error(exc: BaseException) -> bool:
    return _STALE_REVISION_MARKER in str(exc)


def _failure(key: str, exc: BaseException, *, code: str, status: int) -> web.Response:
    logger.warning("Creator route rejected %s: %s", key, exc)
    return web.json_response(
        error_payload(f"webui.routes.creator.{key}", code=code), status=status,
    )


def _owner_id(request: web.Request) -> str:
    if not request.get("owner_authenticated") or not request.get("user_id"):
        raise web.HTTPUnauthorized(text="Creator 工程需要已认证作者")
    return str(request.get("user_id"))


async def api_creator_projects(request: web.Request) -> web.Response:
    return web.json_response(_get_api(request).list_creator_projects(_owner_id(request)))


async def api_creator_project_worker_jobs(request: web.Request) -> web.Response:
    try:
        result = _get_api(request).list_creator_worker_jobs(
            _owner_id(request), request.match_info["project_id"],
        )
    except (KeyError, ValueError) as exc:
        return _failure("project_not_found", exc, code="creator_project_not_found", status=404)
    return web.json_response(result)


async def api_creator_project_worker_run(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        result = await _get_api(request).run_creator_worker(
            _owner_id(request), request.match_info["project_id"],
            expected_revision=body.get("expected_revision"),
            command=body.get("command"),
            cwd=body.get("cwd", "."),
            source_trust=body.get("source_trust", "trusted"),
            idempotency_key=body.get("idempotency_key"),
        )
    except (KeyError, ValueError, PermissionError, TypeError) as exc:
        return _failure("project_conflict", exc, code="creator_project_conflict", status=409)
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_creator_project_tool_test(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("expected a JSON object")
        result = await _get_api(request).test_creator_tool(
            _owner_id(request),
            request.match_info["project_id"],
            expected_revision=body.get("expected_revision"),
            tool=body.get("tool"),
            arguments=body.get("arguments"),
        )
    except KeyError as exc:
        logger.warning("Creator project not found: %s", exc)
        return web.json_response(
            error_payload('webui.routes.creator.project_not_found'),
            status=404,
        )
    except (ValueError, PermissionError, TypeError) as exc:
        logger.warning("Creator tool test rejected: %s", exc)
        return web.json_response(
            error_payload('webui.routes.creator.tool_test_rejected'),
            status=409,
        )
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_creator_project_create(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        result = _get_api(request).create_creator_project(
            _owner_id(request),
            body.get("name", ""),
            body.get("source"),
        )
    except (TypeError, ValueError, PermissionError) as exc:
        return _failure("request_rejected", exc, code="creator_request_rejected", status=400)
    return web.json_response(result, status=201)


async def api_creator_project(request: web.Request) -> web.Response:
    try:
        result = _get_api(request).read_creator_project(
            _owner_id(request), request.match_info["project_id"],
        )
    except (KeyError, ValueError) as exc:
        return _failure("project_not_found", exc, code="creator_project_not_found", status=404)
    return web.json_response(result)


async def api_creator_project_update(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        result = _get_api(request).update_creator_project(
            _owner_id(request),
            request.match_info["project_id"],
            expected_revision=body.get("expected_revision"),
            files=body.get("files"),
            remove=body.get("remove"),
            name=body.get("name"),
        )
    except KeyError as exc:
        return _failure("project_not_found", exc, code="creator_project_not_found", status=404)
    except (TypeError, ValueError, PermissionError) as exc:
        stale = _is_stale_revision_error(exc)
        return _failure(
            "version_stale" if stale else "request_rejected", exc,
            code="creator_version_stale" if stale else "creator_request_rejected",
            status=409 if stale else 400,
        )
    return web.json_response(result)


async def api_creator_project_undo(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        result = _get_api(request).undo_creator_project(
            _owner_id(request),
            request.match_info["project_id"],
            expected_revision=body.get("expected_revision"),
            to_revision=body.get("to_revision"),
        )
    except KeyError as exc:
        return _failure("project_not_found", exc, code="creator_project_not_found", status=404)
    except (TypeError, ValueError, PermissionError) as exc:
        stale = _is_stale_revision_error(exc)
        return _failure(
            "version_stale" if stale else "request_rejected", exc,
            code="creator_version_stale" if stale else "creator_request_rejected",
            status=409 if stale else 400,
        )
    return web.json_response(result)


async def api_creator_project_compile(request: web.Request) -> web.Response:
    try:
        result = _get_api(request).compile_creator_project(
            _owner_id(request), request.match_info["project_id"],
        )
    except (KeyError, ValueError) as exc:
        logger.warning("Creator compile failed: %s", exc)
        return web.json_response(
            error_payload('webui.routes.creator.project_not_found'),
            status=404,
        )
    return web.json_response(result)


async def api_creator_project_validate(request: web.Request) -> web.Response:
    try:
        result = _get_api(request).validate_creator_project(
            _owner_id(request), request.match_info["project_id"],
        )
    except (KeyError, ValueError) as exc:
        return _failure("project_not_found", exc, code="creator_project_not_found", status=404)
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_creator_project_preview(request: web.Request) -> web.Response:
    try:
        result = _get_api(request).preview_creator_project(
            _owner_id(request), request.match_info["project_id"],
        )
    except (KeyError, ValueError) as exc:
        return _failure("project_not_found", exc, code="creator_project_not_found", status=404)
    return web.json_response(result, status=200 if result.get("ok") else 422)


def _parse_optional_revision(raw: str) -> int | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if not (text.isascii() and text.isdigit()):
        raise ValueError("expected_revision must be a non-negative integer")
    return int(text)


async def api_creator_project_views(request: web.Request) -> web.Response:
    owner_id = _owner_id(request)
    try:
        expected_revision = _parse_optional_revision(request.query.get("expected_revision", ""))
        raw_role = str(request.query.get("viewer_role") or "owner").strip()
        if raw_role not in {"owner", "gm", "player"}:
            raise ValueError("viewer_role is invalid")
        result = await asyncio.to_thread(
            _get_api(request).creator_project_views,
            owner_id,
            request.match_info["project_id"],
            expected_revision=expected_revision,
            surface=request.query.get("surface", ""),
            target_kind=request.query.get("target_kind", ""),
            target_id=request.query.get("target_id", ""),
            language=request.query.get("language", ""),
            viewer_role=raw_role,
        )
    except KeyError as exc:
        return _failure("project_not_found", exc, code="creator_project_not_found", status=404)
    except (TypeError, ValueError, PermissionError) as exc:
        stale = _is_stale_revision_error(exc)
        return _failure(
            "version_stale" if stale else "request_rejected",
            exc,
            code="creator_version_stale" if stale else "creator_request_rejected",
            status=409 if stale else 400,
        )
    return web.json_response(result)


async def api_creator_project_build(request: web.Request) -> web.StreamResponse:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        result = _get_api(request).build_creator_project(
            _owner_id(request),
            request.match_info["project_id"],
            expected_revision=body.get("expected_revision"),
        )
    except (KeyError, ValueError, PermissionError) as exc:
        return _failure("project_conflict", exc, code="creator_project_conflict", status=409)
    if not result.get("ok"):
        return web.json_response(result, status=422)
    return web.Response(
        body=result["payload"],
        content_type="application/zip",
        headers={"Content-Disposition": content_disposition_attachment(str(result.get("filename") or "creator-pack.dfplugin"), fallback="creator-pack.dfplugin")},
    )


async def api_creator_project_install(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        result = await _get_api(request).install_creator_project(
            _owner_id(request), request.match_info["project_id"],
            expected_revision=body.get("expected_revision"),
        )
    except (KeyError, ValueError, PermissionError) as exc:
        return _failure("project_conflict", exc, code="creator_project_conflict", status=409)
    except (TypeError,) as exc:
        return _failure("request_rejected", exc, code="creator_request_rejected", status=400)
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_creator_project_playtest(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("expected a JSON object")
    except (TypeError, ValueError) as exc:
        return _failure("request_rejected", exc, code="creator_request_rejected", status=400)
    expected_revision = body.get("expected_revision")
    if type(expected_revision) is not int or expected_revision < 0:
        return _failure(
            "request_rejected",
            ValueError("expected_revision must be a non-negative integer"),
            code="creator_request_rejected",
            status=400,
        )
    try:
        result = await creator_playtest.playtest(
            _get_api(request), _owner_id(request), request.match_info["project_id"],
            expected_revision=expected_revision,
            rule_id=str(body.get("rule_id") or ""),
            language=str(body.get("language") or ""),
            adventure_id=str(body.get("adventure_id") or ""),
        )
    except (KeyError, ValueError, PermissionError) as exc:
        if _is_stale_revision_error(exc):
            return _failure("version_stale", exc, code="creator_version_stale", status=409)
        logger.warning("Creator playtest rejected: %s", exc)
        return web.json_response(
            error_payload('webui.routes.creator.playtest_rejected'),
            status=409,
        )
    except TypeError as exc:
        logger.warning("Creator playtest invalid: %s", exc)
        return web.json_response(
            error_payload('webui.routes.creator.playtest_invalid'),
            status=400,
        )
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_creator_project_submission(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise ValueError("请求体必须是 JSON 对象")
        result = _get_api(request).prepare_creator_submission(
            _owner_id(request), request.match_info["project_id"],
            expected_revision=body.get("expected_revision"),
        )
    except (KeyError, ValueError, PermissionError) as exc:
        return _failure("project_conflict", exc, code="creator_project_conflict", status=409)
    return web.json_response(result, status=200 if result.get("ok") else 422)


async def api_creator_project_delete(request: web.Request) -> web.Response:
    denied = _require_confirmed_request(request)
    if denied is not None:
        return denied
    try:
        result = _get_api(request).delete_creator_project(
            _owner_id(request), request.match_info["project_id"],
        )
    except (KeyError, ValueError, PermissionError) as exc:
        return _failure("project_not_found", exc, code="creator_project_not_found", status=404)
    return web.json_response(result)


def register_creator(app: web.Application) -> None:
    app.router.add_get("/api/creator/projects", api_creator_projects)
    app.router.add_post("/api/creator/projects", api_creator_project_create)
    app.router.add_get("/api/creator/projects/{project_id}", api_creator_project)
    app.router.add_get("/api/creator/projects/{project_id}/worker-jobs", api_creator_project_worker_jobs)
    app.router.add_post("/api/creator/projects/{project_id}/worker-run", api_creator_project_worker_run)
    app.router.add_post("/api/creator/projects/{project_id}/tool-test", api_creator_project_tool_test)
    app.router.add_patch("/api/creator/projects/{project_id}", api_creator_project_update)
    app.router.add_post("/api/creator/projects/{project_id}/undo", api_creator_project_undo)
    app.router.add_post("/api/creator/projects/{project_id}/compile", api_creator_project_compile)
    app.router.add_post("/api/creator/projects/{project_id}/validate", api_creator_project_validate)
    app.router.add_post("/api/creator/projects/{project_id}/preview", api_creator_project_preview)
    app.router.add_get("/api/creator/projects/{project_id}/views", api_creator_project_views)
    app.router.add_post("/api/creator/projects/{project_id}/build", api_creator_project_build)
    app.router.add_post("/api/creator/projects/{project_id}/install", api_creator_project_install)
    app.router.add_post("/api/creator/projects/{project_id}/playtest", api_creator_project_playtest)
    app.router.add_post("/api/creator/projects/{project_id}/submission", api_creator_project_submission)
    app.router.add_delete("/api/creator/projects/{project_id}", api_creator_project_delete)
