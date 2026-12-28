"""路由 handler 共享 helper。

_get_api / _require_confirmed_request 从 web_server 拆出，供各域 handler 复用。
"""

from __future__ import annotations

import re
from pathlib import PurePath
from urllib.parse import quote

from aiohttp import web

from src.webui.api import WebAPI
from src.webui.services._common import (
    MAX_ACTION_CHARS,
    MAX_ACTIONS_PER_TURN,
    MAX_LOREBOOK_CHARS,
    MAX_SEED_CHARS,
)
from src.localization.messages import t


def _get_api(request: web.Request) -> WebAPI:
    return request.app["api"]


def is_owner_or_local_host(request: web.Request) -> bool:
    """Allow authenticated owners, or local non-share requests when no access password is set."""
    from src.webui.access_control import SEAT_TOKEN_HEADER
    from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY

    if request.get("player_preview"):
        return False
    if request.get("owner_authenticated"):
        return True
    return (
        request.get(ACCESS_PASSWORD_CONFIGURED_KEY) is False
        and not request.get("bot_authenticated")
        and not request.headers.get("X-Bot-Token")
        and not request.headers.get(SEAT_TOKEN_HEADER)
        and not request.get("seat_token_uid")
        and not request.query.get("user")
        and request.query.get("share", "") not in {"1", "true", "yes"}
    )


def require_content_owner(request: web.Request) -> web.Response | None:
    """Owner-only private content, with the existing open local-server mode."""
    from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
    if request.get("owner_authenticated"):
        return None
    if request.get(ACCESS_PASSWORD_CONFIGURED_KEY) or request.query.get("user") or request.headers.get("X-Bot-Token"):
        return web.json_response({"ok": False, "error_code": "OWNER_REQUIRED"}, status=403)
    return None


def _require_confirmed_request(request: web.Request) -> web.Response | None:
    if str(request.headers.get("X-TRPG-Confirm", "")).lower() in {"true", "yes", "1"}:
        return None
    return web.json_response({"ok": False, "error": t("webui.routes._common.confirm_header_missing"), "error_code": "route_common_confirm_header_missing"}, status=403)


_ASCII_SAFE_RE = re.compile(r"[^A-Za-z0-9._-]+")
_HEADER_UNSAFE_RE = re.compile(r'[\x00-\x1f\x7f"\\/]+')


def content_disposition_attachment(filename: str, *, fallback: str = "download") -> str:
    """Build an RFC 5987 Content-Disposition header with safe ASCII fallback and UTF-8 filename*."""
    raw_name = PurePath(str(filename or "")).name
    clean_name = _HEADER_UNSAFE_RE.sub("_", raw_name).strip(" .") or fallback
    suffix = "".join(PurePath(clean_name).suffixes)
    safe_suffix = _ASCII_SAFE_RE.sub("", suffix)
    stem = clean_name[: len(clean_name) - len(suffix)] if suffix else clean_name
    ascii_stem = _ASCII_SAFE_RE.sub("_", stem).strip("._-")
    if not ascii_stem:
        fallback_stem = _ASCII_SAFE_RE.sub("_", PurePath(fallback).stem).strip("._-") or "download"
        ascii_stem = fallback_stem
    ascii_name = f"{ascii_stem}{safe_suffix}" if safe_suffix else ascii_stem
    return f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(clean_name)}'
