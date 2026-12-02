"""AI 助手路由:SSE 流式,owner only。"""

from __future__ import annotations

import logging

from aiohttp import web

from src.localization.messages import t
from src.webui.errors import error_payload
from src.webui.routes._assistant_validation import (
    _MAX_MESSAGE_CHARS,
    _MAX_MESSAGES,
    _MAX_TOTAL_CHARS,
    _validated_messages,
)
from src.webui.routes._common import _get_api

logger = logging.getLogger("trpg")


async def api_assistant_chat(request: web.Request) -> web.StreamResponse:
    if not request.get("owner_authenticated"):
        return web.json_response({"error": t("webui.routes.assistant.unauthorized"), "error_code": "route_assistant_unauthorized"}, status=401)
    try:
        body = await request.json()
        messages, language = _validated_messages(body)
    except (ValueError, TypeError) as exc:
        logger.warning("assistant chat request rejected: %s", exc)
        return web.json_response(
            error_payload("webui.routes.assistant.invalid_assistant_request", code="invalid_assistant_request"),
            status=400,
        )
    response = web.StreamResponse(headers={
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    })
    await response.prepare(request)
    await _get_api(request).assistant_chat(response, messages, language)
    return response


def register_assistant(app: web.Application) -> None:
    app.router.add_post("/api/assistant/chat", api_assistant_chat)
    from src.webui.routes.assistant_agent import register_agent
    register_agent(app)
