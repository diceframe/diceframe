"""Character workbench route skeleton (CWB0): transport checks only.

The four endpoints exist so authentication, rate limiting and the error
envelope can be wired and tested before the runtime owns the protocol.  Every
valid JSON object currently receives 501 ``workbench_not_implemented``; the
next slice replaces the stub with runtime calls.  This module deliberately does
not import the authoritative ruleset package.
"""

from __future__ import annotations

import json
from typing import Any

from aiohttp import web

from src.localization.messages import t
from src.webui.ruleset_draft_validation import MAX_BUILDER_DRAFT_BYTES

WORKBENCH_CONTRACT_VERSION = 1


def _error_response(error_code: str, message_key: str, *, status: int) -> web.Response:
    return web.json_response(
        {
            "ok": False,
            "contract_version": WORKBENCH_CONTRACT_VERSION,
            "error_code": error_code,
            "error": t(message_key),
        },
        status=status,
    )


async def _workbench_body(request: web.Request) -> dict[str, Any] | web.Response:
    if request.content_length and request.content_length > MAX_BUILDER_DRAFT_BYTES:
        return _error_response(
            "request_too_large",
            "webui.routes.ruleset_workbench.request_too_large",
            status=413,
        )
    try:
        body = await request.json()
    except (ValueError, json.JSONDecodeError):
        return _error_response(
            "invalid_json",
            "webui.routes.ruleset_workbench.invalid_json",
            status=400,
        )
    if not isinstance(body, dict):
        return _error_response(
            "invalid_request",
            "webui.routes.ruleset_workbench.invalid_request",
            status=400,
        )
    return body


async def _workbench_stub(request: web.Request) -> web.Response:
    body = await _workbench_body(request)
    if isinstance(body, web.Response):
        return body
    return _error_response(
        "workbench_not_implemented",
        "webui.routes.ruleset_workbench.not_implemented",
        status=501,
    )


async def api_character_workbench_plan(request: web.Request) -> web.Response:
    return await _workbench_stub(request)


async def api_character_workbench_evaluate(request: web.Request) -> web.Response:
    return await _workbench_stub(request)


async def api_character_workbench_commit(request: web.Request) -> web.Response:
    return await _workbench_stub(request)


async def api_character_workbench_sheet(request: web.Request) -> web.Response:
    return await _workbench_stub(request)


def register_ruleset_workbench(app: web.Application) -> None:
    app.router.add_post("/api/rules/{rule_id}/workbench/plan", api_character_workbench_plan)
    app.router.add_post("/api/rules/{rule_id}/workbench/evaluate", api_character_workbench_evaluate)
    app.router.add_post("/api/rules/{rule_id}/workbench/commit", api_character_workbench_commit)
    app.router.add_post("/api/rules/{rule_id}/workbench/sheet", api_character_workbench_sheet)
