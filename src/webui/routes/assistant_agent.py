"""Authenticated DF Agent transport; no private application access."""
from __future__ import annotations

import asyncio
import json
import logging
import re

from aiohttp import web

from src.engine.language import normalize_language
from src.webui.errors import error_payload
from src.webui.routes._assistant_validation import _validated_messages
from src.webui.routes._common import _get_api, _require_confirmed_request, is_owner_or_local_host
from src.webui.services.assistant_agent_application import ROUTES
from src.webui.session import apply_session_cookie
from src.localization.messages import request_language, t

logger = logging.getLogger("trpg")

#: Typed agent failures carry a curated error code; render their message from a
#: catalog instead of echoing exception text to the browser.
_AGENT_ERROR_KEYS = {
    "MODEL_RESPONSE_INVALID": "webui.routes.assistant_agent.model_response_invalid",
    "MODEL_BALANCE_INSUFFICIENT": "webui.services.assistant_agent_framework.provider_insufficient_balance",
    "MODEL_ACCESS_DENIED": "webui.services.assistant_agent_framework.provider_access_denied",
    "MODEL_RATE_LIMITED": "webui.services.assistant_agent_framework.provider_rate_limited",
    "MODEL_UNAVAILABLE": "webui.services.assistant_agent_framework.provider_temporarily_unavailable",
    "AGENT_SESSION_EXPIRED": "webui.routes.assistant_agent.agent_session_expired",
    "AGENT_SESSION_OWNER_MISMATCH": "webui.routes.assistant_agent.agent_session_owner_mismatch",
    "AGENT_SESSION_SCOPE_MISMATCH": "webui.routes.assistant_agent.agent_session_scope_mismatch",
    "AGENT_SESSION_BUSY": "webui.routes.assistant_agent.agent_session_busy",
    "AGENT_PENDING_APPROVAL": "webui.routes.assistant_agent.agent_pending_approval",
    "AGENT_APPROVAL_STALE": "webui.routes.assistant_agent.agent_approval_stale",
    "AGENT_RECOVERY_REQUIRED": "webui.routes.assistant_agent.agent_recovery_required",
    "AGENT_NO_PAUSED_TASK": "webui.routes.assistant_agent.agent_no_paused_task",
    "AGENT_TOO_MANY_SESSIONS": "webui.routes.assistant_agent.agent_too_many_sessions",
    "AGENT_PROJECT_SCOPE_MISMATCH": "webui.routes.assistant_agent.agent_project_scope_mismatch",
    "AGENT_TASK_CONTEXT_CHANGED": "webui.routes.assistant_agent.agent_task_context_changed",
    "AGENT_DRAFT_LIMIT_REACHED": "webui.routes.assistant_agent.agent_draft_limit_reached",
    "AGENT_AUTHORIZATION_EXPIRED": "webui.routes.assistant_agent.agent_authorization_expired",
}

_AGENT_ERROR_HTTP_STATUS = {
    "AGENT_SESSION_EXPIRED": 410,
    "AGENT_SESSION_OWNER_MISMATCH": 403,
    "AGENT_SESSION_SCOPE_MISMATCH": 403,
    "AGENT_PROJECT_SCOPE_MISMATCH": 403,
    "AGENT_AUTHORIZATION_EXPIRED": 403,
    "AGENT_SESSION_BUSY": 409,
    "AGENT_PENDING_APPROVAL": 409,
    "AGENT_APPROVAL_STALE": 409,
    "AGENT_RECOVERY_REQUIRED": 409,
    "AGENT_TOO_MANY_SESSIONS": 429,
}


def _rejection_event(exc: BaseException, language: object | None = None) -> dict:
    code = str(getattr(exc, "code", "") or "AGENT_REJECTED")
    logger.warning("DF Agent rejected (%s): %s", code, exc)
    key = _AGENT_ERROR_KEYS.get(code)
    message = (
        t(key, language) if key
        else t("webui.routes.assistant_agent.agent_rejected", language)
    )
    return {"code": code, "error_code": code, "error": message}


def _json_failure(
    key: str, exc: BaseException, *, code: str, status: int,
) -> web.Response:
    logger.warning("DF Agent route rejected %s: %s", key, exc)
    return web.json_response(error_payload(key, code=code), status=status)


def _json_rejection(
    exc: BaseException,
    default_key: str,
    *,
    default_code: str,
    default_status: int,
) -> web.Response:
    code = str(getattr(exc, "code", "") or "")
    key = _AGENT_ERROR_KEYS.get(code)
    if key:
        status = _AGENT_ERROR_HTTP_STATUS.get(code, default_status)
        logger.warning("DF Agent route rejected (%s): %s", code, exc)
        return web.json_response(error_payload(key, code=code.lower()), status=status)
    return _json_failure(default_key, exc, code=default_code, status=default_status)


def _owner(request):
    if not is_owner_or_local_host(request) or not request.get("user_id"):
        raise web.HTTPUnauthorized(
            text=json.dumps({
                "ok": False,
                "error": t("webui.routes.assistant_agent.owner_authentication_required"),
                "error_code": "owner_authentication_required",
            }),
            content_type="application/json",
        )
    return request["user_id"]


def _body(value, allowed):
    if not isinstance(value, dict) or set(value) - set(allowed):
        raise ValueError("Invalid agent request fields")
    return value


def _id(value, optional=False):
    if optional and value == "":
        return value
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{32}", value):
        raise ValueError("Invalid agent identity")
    return value


def _context(value):
    if not isinstance(value, dict) or set(value) - {"route", "game_key", "world_id", "adventure_id", "book_id", "project_id", "task_action", "creator_task"}:
        raise ValueError("Invalid page context")
    if any(not isinstance(v, str) or len(v) > 500 for v in value.values()):
        raise ValueError("Invalid page context value")
    if "creator_task" in value and (
        value.get("route") != "creator" or not value.get("project_id")
        or value["creator_task"] not in {"edit", "fill_manifest", "validate_fix"}
        or "task_action" in value
    ):
        raise ValueError("Invalid creator task")
    if "task_action" in value and value["task_action"] != "continue":
        raise ValueError("Invalid task action")
    if value.get("route") and value["route"] not in ROUTES:
        raise ValueError("Unknown page context")
    if value.get("project_id") and not re.fullmatch(r"project-[A-Za-z0-9_-]{1,60}", value["project_id"]):
        raise ValueError("Invalid page context project")
    return value


async def api_agent_run(request):
    owner = _owner(request)
    try:
        body = _body(await request.json(), ("messages", "language", "context", "session_id"))
        messages, _ = _validated_messages(body)
        raw_lang = body.get("language")
        language = normalize_language(raw_lang if raw_lang is not None else (request_language() or None))
        context = _context(body.get("context", {}))
        sid = _id(body.get("session_id", ""), optional=True)
    except (ValueError, TypeError) as exc:
        logger.warning("Invalid DF Agent run request: %s", exc)
        return web.json_response(
            error_payload("webui.routes.assistant_agent.invalid_agent_request", code="invalid_agent_request"),
            status=400,
        )
    response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no"})
    apply_session_cookie(request, response)
    await response.prepare(request)

    async def emit(event, payload):
        wire_event = "message" if event == "delta" else event
        await response.write(f"event: {wire_event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode())
    try:
        await _get_api(request).assistant_agent_run(owner, messages, language, context, sid, emit)
        await response.write(b"event: done\ndata: complete\n\n")
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
        raise
    except (ValueError, PermissionError) as exc:
        await emit("error", _rejection_event(exc, language))
    except Exception:
        logger.exception("DF Agent run failed")
        await emit("error", {"code": "AGENT_FAILED", "error_code": "AGENT_FAILED", "error": t("webui.routes.assistant_agent.agent_run_failed", language)})
    return response


async def api_agent_confirm(request):
    owner = _owner(request)
    try:
        body = _body(await request.json(), ("session_id", "approval_id", "plan_digest", "approved", "continue_task", "language"))
        sid, aid = _id(body.get("session_id")), _id(body.get("approval_id"))
        digest = body.get("plan_digest")
        continue_task = body.get("continue_task", False)
        raw_lang = body.get("language")
        language = normalize_language(raw_lang) if isinstance(raw_lang, str) and raw_lang.strip() else None
        if (not isinstance(digest, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)
                or not isinstance(body.get("approved"), bool) or not isinstance(continue_task, bool)):
            raise ValueError("Invalid confirmation")
    except (ValueError, TypeError) as exc:
        logger.warning("Invalid DF Agent confirmation request: %s", exc)
        return web.json_response(
            error_payload("webui.routes.assistant_agent.invalid_agent_request", code="invalid_agent_request"),
            status=400,
        )

    response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no"})
    apply_session_cookie(request, response)
    await response.prepare(request)

    async def emit(event, payload):
        wire_event = "message" if event == "delta" else event
        await response.write(f"event: {wire_event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode())

    try:
        result = await _get_api(request).assistant_agent_confirm(
            owner, sid, aid, digest, body["approved"], emit=emit, continue_task=continue_task,
        )
        # Send the JSON result as a special event so the client can update state
        await response.write(f"event: confirm_result\ndata: {json.dumps(result, ensure_ascii=False)}\n\n".encode())
        await response.write(b"event: done\ndata: complete\n\n")
    except (PermissionError, ValueError, TypeError) as exc:
        await emit("error", _rejection_event(exc, language))
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
        raise
    except Exception:
        logger.exception("DF Agent confirmed operation failed")
        await emit("error", {"code": "AGENT_FAILED",
            "error_code": "AGENT_FAILED",
            "error": t("webui.routes.assistant_agent.agent_run_interrupted", language)})
    return response


async def api_agent_review(request):
    owner = _owner(request)
    try:
        body = _body(await request.json(), ("session_id", "draft_id", "draft"))
        return web.json_response(await _get_api(request).assistant_agent_review(owner, _id(body.get("session_id")),
            _id(body.get("draft_id")), body.get("draft")))
    except PermissionError as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.agent_forbidden",
            default_code="agent_forbidden", default_status=403,
        )
    except (ValueError, TypeError) as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.invalid_agent_request",
            default_code="invalid_agent_request", default_status=400,
        )


async def api_agent_resume(request):
    owner = _owner(request)
    try:
        body = _body(await request.json(), ('session_id', 'approval_id', 'plan_digest', 'language'))
        sid, aid = _id(body.get('session_id')), _id(body.get('approval_id'))
        digest = body.get('plan_digest')
        raw_lang = body.get('language')
        language = normalize_language(raw_lang) if isinstance(raw_lang, str) and raw_lang.strip() else None
        if not isinstance(digest, str) or not re.fullmatch(r'sha256:[a-f0-9]{64}', digest):
            raise ValueError('Invalid execution digest')
    except (ValueError, TypeError) as exc:
        return _json_failure(
            "webui.routes.assistant_agent.invalid_agent_request", exc,
            code="invalid_agent_request", status=400,
        )

    response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no"})
    apply_session_cookie(request, response)
    await response.prepare(request)

    async def emit(event, payload):
        wire_event = "message" if event == "delta" else event
        await response.write(f"event: {wire_event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode())

    try:
        result = await _get_api(request).assistant_agent_resume(owner, sid, aid, digest, emit=emit)
        await response.write(f"event: confirm_result\ndata: {json.dumps(result, ensure_ascii=False)}\n\n".encode())
        await response.write(b"event: done\ndata: complete\n\n")
    except (PermissionError, ValueError, TypeError) as exc:
        await emit("error", _rejection_event(exc, language))
    except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
        raise
    except Exception:
        logger.exception("DF Agent resume failed")
        await emit("error", {"code": "AGENT_FAILED",
            "error_code": "AGENT_FAILED",
            "error": t("webui.routes.assistant_agent.agent_run_interrupted", language)})
    return response


async def api_agent_session(request):
    owner = _owner(request)
    try:
        return web.json_response(_get_api(request).assistant_agent_session(owner, _id(request.match_info["session_id"])))
    except PermissionError as exc:
        return _json_failure(
            "webui.routes.assistant_agent.agent_forbidden", exc,
            code="agent_forbidden", status=403,
        )
    except (ValueError, TypeError) as exc:
        return _json_failure(
            "webui.routes.assistant_agent.agent_session_not_found", exc,
            code="agent_session_not_found", status=404,
        )


async def api_agent_plan(request):
    owner = _owner(request)
    try:
        body = _body(await request.json(), ('tool', 'arguments', 'session_id'))
        sid = _id(body.get('session_id', ''), optional=True)
        return web.json_response(await _get_api(request).assistant_agent_plan(owner, body.get('tool'), body.get('arguments'), sid))
    except PermissionError as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.agent_forbidden",
            default_code="agent_forbidden", default_status=403,
        )
    except (ValueError, TypeError) as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.invalid_agent_request",
            default_code="invalid_agent_request", default_status=400,
        )


async def api_agent_content_operations(request):
    owner = _owner(request)
    return web.json_response(_get_api(request).assistant_content_operations(owner))


async def api_agent_capabilities(request):
    owner = _owner(request)
    try:
        return web.json_response(_get_api(request).assistant_agent_capabilities(
            owner, request.query.get('q', ''), request.query.get('domain', ''),
            int(request.query.get('offset', '0')),
            game_key=request.query.get('game_key', '')))
    except (ValueError, TypeError) as exc:
        return _json_failure(
            "webui.routes.assistant_agent.invalid_agent_request", exc,
            code="invalid_agent_request", status=400,
        )


_ATTACHMENT_EXTENSIONS = {'.txt', '.md', '.markdown', '.json', '.csv', '.log'}
_ATTACHMENT_MAX_BYTES = 2 * 1024 * 1024


async def api_agent_attachments(request):
    """上传一个文本文档进当前 agent 会话（规则书 / 剧本 / 设定资料）。

    内容保存在会话文件里；模型通过 read_attachment 分页读取，
    全文不进上下文（上下文预算保护）。
    """
    owner = _owner(request)
    if (denied := _require_confirmed_request(request)) is not None:
        return denied
    try:
        if request.content_type != 'multipart/form-data':
            raise ValueError('attachments require multipart/form-data')
        reader = await request.multipart()
        sid = ''
        name = ''
        payload = bytearray()
        files = 0
        async for part in reader:
            if part.name == 'session_id':
                sid = _id((await part.text()).strip(), optional=True)
            elif part.name == 'file':
                files += 1
                if files > 1 or not part.filename:
                    raise ValueError('attachments accept exactly one file')
                name = str(part.filename or '')
                while chunk := await part.read_chunk():
                    if len(payload) + len(chunk) > _ATTACHMENT_MAX_BYTES:
                        raise ValueError('attachment is too large (2MB limit)')
                    payload.extend(chunk)
        if not name:
            raise ValueError('attachment file is missing')
        if not name.lower().endswith(tuple(_ATTACHMENT_EXTENSIONS)):
            raise ValueError('attachment must be a text file: ' + ', '.join(sorted(_ATTACHMENT_EXTENSIONS)))
        result = _get_api(request).assistant_agent_attach(
            owner, sid, name, bytes(payload).decode('utf-8', errors='replace'))
    except (ValueError, TypeError, UnicodeError) as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.invalid_agent_request",
            default_code="invalid_agent_request", default_status=400,
        )
    except PermissionError as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.agent_forbidden",
            default_code="agent_forbidden", default_status=403,
        )
    return web.json_response(result)


async def api_agent_authorization(request):
    owner = _owner(request)
    try:
        body = _body(await request.json(), ('session_id', 'mode', 'scope', 'domains', 'max_steps'))
        sid = _id(body.get('session_id', ''), optional=True)
        return web.json_response(_get_api(request).assistant_agent_authorize(owner, sid,
            body.get('mode'), body.get('scope', {}), body.get('domains', []), body.get('max_steps', 32)))
    except PermissionError as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.agent_forbidden",
            default_code="agent_forbidden", default_status=403,
        )
    except (ValueError, TypeError) as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.invalid_agent_request",
            default_code="invalid_agent_request", default_status=400,
        )


async def api_agent_cancel(request):
    owner = _owner(request)
    try:
        body = _body(await request.json(), ('session_id',))
        return web.json_response(_get_api(request).assistant_agent_cancel(owner, _id(body.get('session_id'))))
    except PermissionError as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.agent_forbidden",
            default_code="agent_forbidden", default_status=403,
        )
    except (ValueError, TypeError) as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.invalid_agent_request",
            default_code="invalid_agent_request", default_status=400,
        )


async def api_agent_steer(request):
    owner = _owner(request)
    try:
        body = _body(await request.json(), ('session_id', 'text'))
        return web.json_response(
            _get_api(request).assistant_agent_steer(
                owner, _id(body.get('session_id')), str(body.get('text') or ''),
            )
        )
    except PermissionError as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.agent_forbidden",
            default_code="agent_forbidden", default_status=403,
        )
    except (ValueError, TypeError) as exc:
        return _json_rejection(
            exc, "webui.routes.assistant_agent.invalid_agent_request",
            default_code="invalid_agent_request", default_status=400,
        )


def register_agent(app):
    app.router.add_get('/api/assistant/agent/capabilities', api_agent_capabilities)
    app.router.add_post('/api/assistant/agent/steer', api_agent_steer)
    app.router.add_post('/api/assistant/agent/attachments', api_agent_attachments)
    app.router.add_post('/api/assistant/agent/authorization', api_agent_authorization)
    app.router.add_post('/api/assistant/agent/cancel', api_agent_cancel)
    app.router.add_post('/api/assistant/agent/plan', api_agent_plan)
    app.router.add_get('/api/assistant/agent/content-operations', api_agent_content_operations)
    app.router.add_post("/api/assistant/agent/run", api_agent_run)
    app.router.add_post("/api/assistant/agent/confirm", api_agent_confirm)
    app.router.add_post('/api/assistant/agent/resume', api_agent_resume)
    app.router.add_post("/api/assistant/agent/review", api_agent_review)
    app.router.add_get("/api/assistant/agent/session/{session_id}", api_agent_session)
