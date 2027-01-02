"""Short-lived, viewer-bound progress for an existing install POST."""
import re
from contextlib import contextmanager
from dataclasses import asdict

from aiohttp import web

from src.net.transfer import Transfer, current_transfer

_ACTIVE = web.AppKey("market_transfers", dict)


def _key(request: web.Request):
    token = getattr(request, "headers", {}).get("X-DiceFrame-Transfer", "")
    if not re.fullmatch("[a-f0-9]{32}", token):
        return None
    return (token, request.get("user_id"), request.get("owner_authenticated", False),
            request.get("player_preview", False))


@contextmanager
def track_transfer(request: web.Request):
    key = _key(request)
    if key is None or _ACTIVE not in request.app or key in request.app[_ACTIVE]:
        yield
        return
    transfer = Transfer()
    request.app[_ACTIVE][key] = transfer
    handle = current_transfer.set(transfer)
    try:
        yield
    finally:
        current_transfer.reset(handle)
        request.app[_ACTIVE].pop(key, None)


async def progress(request: web.Request) -> web.Response:
    transfer = request.app[_ACTIVE].get(_key(request))
    return web.json_response(asdict(transfer) if transfer else {}, headers={"Cache-Control": "no-store"})


def register_progress(app: web.Application) -> None:
    app[_ACTIVE] = {}
    app.router.add_get("/api/plugins/marketplace/progress", progress)
