"""Explicit owner actions only. No passive listing, deep link or save can add a store."""
from __future__ import annotations

import logging
from zipfile import BadZipFile

import aiohttp
from aiohttp import web

from src.webui.errors import error_payload
from src.webui.access_control import SEAT_TOKEN_HEADER
from src.plugin_host.store_catalog import StoreError, invalid
from src.webui.services.modules import ModuleImpactStale, ModuleInUse
from src.webui.services.module_validation import ModulePackageError
from src.plugin_host.store_interactions import StoreInteractionError
from ._common import _get_api, _require_confirmed_request, is_owner_or_local_host


async def content_stores(request: web.Request) -> web.Response:
    if (denial := _require_confirmed_request(request)) is not None:
        return denial
    action = request.match_info["action"]
    if (not is_owner_or_local_host(request)
            or request.get("bot_authenticated") or request.headers.get("X-Bot-Token")
            or request.get("seat_token_uid") or request.headers.get(SEAT_TOKEN_HEADER)
            or request.headers.get("X-Player-Passport")
            or request.query.get("user") or request.query.get("share", "").lower() in {"1", "true", "yes"}):
        return web.json_response({"ok": False, "error_code": "OWNER_REQUIRED"}, status=403)
    service = _get_api(request).content_stores
    if service is None:
        return web.json_response(error_payload("webui.api.plugin_host_disabled", code="plugin_host_disabled"), status=503)
    try:
        body = await request.json()
        if not isinstance(body, dict):
            raise TypeError
        store_id = body.get("store_id")
        if action == "list":
            result = {"stores": service.list()}
        elif action == "preview":
            result = await service.preview(body.get("url"))
        elif action == "add":
            result = await service.add(body.get("url"), body.get("digest"))
        elif action == "remove":
            await service.remove(store_id, forget=body.get("forget") is True)
            result = {}
        elif action == "browse":
            result = await service.browse(store_id)
        elif action == "install":
            result = await service.install(store_id, body)
        elif action == "cover":
            result = await service.cover(store_id, body.get("id"), body.get("cover_sha256"))
        elif action == "official-cover":
            result = await service.official_cover(body.get("id"), body.get("cover_sha256"))
        elif action == "cover-cache-info":
            result = await service.covers.info()
        elif action == "cover-cache-clear":
            if body.get("confirmed") is not True:
                raise invalid()
            result = await service.covers.clear()
        elif action.startswith("interaction-"):
            result = await service.interactions.run(action, store_id, body)
        else:
            raise web.HTTPNotFound()
        return web.json_response({"ok": True, **result}, headers={"Cache-Control": "no-store"})
    except ModuleImpactStale as exc:
        return web.json_response({
            "ok": False,
            "error_code": "MODULE_IMPACT_STALE",
            "module_id": exc.module_id,
            "action": exc.action,
            "expected_impact_fingerprint": exc.expected_fingerprint,
            "actual_impact_fingerprint": exc.actual_fingerprint,
            "games": exc.games,
        }, status=409)
    except ModuleInUse as exc:
        return web.json_response({
            **error_payload("plugin_host.store_catalog.in_use", code="MODULE_IN_USE"), "module_id": exc.module_id,
            "action": exc.action, "games": exc.games,
        }, status=409)
    except ModulePackageError as exc:
        return web.json_response({
            **error_payload("plugin_host.store_catalog.unsupported", code="store_unsupported"),
            "blockers": list(exc.blockers),
        }, status=400)
    except StoreInteractionError as exc:
        return web.json_response({
            **error_payload(f"plugin_host.store_catalog.{exc.reason}", code=f"store_{exc.reason}"),
            **exc.details,
        }, status=exc.status, headers={"Cache-Control": "no-store"})
    except StoreError as exc:
        status = 502 if exc.reason == "fetch" else 400
        return web.json_response(error_payload(
            f"plugin_host.store_catalog.{exc.reason}", code=f"store_{exc.reason}",
        ), status=status)
    except (aiohttp.ClientError, OSError, TimeoutError):
        return web.json_response(error_payload("plugin_host.store_catalog.fetch", code="store_fetch"), status=502)
    except (ValueError, TypeError, RecursionError, BadZipFile) as exc:
        logging.getLogger(__name__).info("Content store request rejected (%s)", type(exc).__name__)
        return web.json_response(error_payload("plugin_host.store_catalog.invalid", code="store_invalid"), status=400)


def register(app: web.Application) -> None:
    actions = ("list|preview|add|remove|browse|install|cover|official-cover|cover-cache-info|cover-cache-clear|"
               "interaction-(?:status|connect|disconnect|delete|"
               "pair|like|rating|favorites|favorite)")
    app.router.add_post(f"/api/modules/stores/{{action:{actions}}}", content_stores)
