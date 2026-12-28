"""Owner-only catalogue for deterministic game-source selection."""
import logging

from aiohttp import web
from src.webui.errors import error_payload
from src.webui.routes._common import _get_api, is_owner_or_local_host
from src.localization.messages import t

logger = logging.getLogger("trpg")


def _failure(key: str, exc: BaseException, *, code: str, status: int) -> web.Response:
    logger.warning("game lorebook route rejected %s: %s", key, exc)
    return web.json_response(error_payload(key, code=code), status=status)


async def api_game_lorebooks(request):
    if not is_owner_or_local_host(request) or not request.get('user_id'):
        return web.json_response({'ok': False, 'error': t("webui.routes.game_lorebooks.host_only"), "error_code": "route_game_lorebooks_host_only"}, status=403)
    try:
        return web.json_response(_get_api(request).game_lorebook_selection(request['user_id'], request.match_info['game_key']))
    except PermissionError as exc:
        return _failure(
            'webui.routes.game_lorebooks.game_lorebooks_forbidden', exc,
            code='game_lorebooks_forbidden', status=403,
        )
    except ValueError as exc:
        return _failure(
            'webui.routes.game_lorebooks.invalid_game_lorebook_request', exc,
            code='invalid_game_lorebook_request', status=400,
        )
