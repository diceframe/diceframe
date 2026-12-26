"""HTTP contract for read-only `/travel/options`: unavailable/halted states return 200."""

from __future__ import annotations

from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine.game_instance import GameInstance
from src.webui.routes.games import register_games


class _OptionsProbeApi:
    def __init__(self, instance: GameInstance | None, result: dict) -> None:
        self.instance = instance
        self.result = result

    def get_game_instance(self, game_key: str) -> GameInstance | None:
        del game_key
        return self.instance

    async def ruleset_travel_options(
        self, game_key: str, uid: str, is_gm: bool, *, transport: str = "foot", pace: str = "normal",
    ) -> dict:
        del game_key, uid, is_gm, transport, pace
        return dict(self.result)


def _instance() -> GameInstance:
    return GameInstance(
        game_key=("web", "options-http", "web_bot"), world_id="test-world",
        rule_id="dnd2024_srd", gm_uid="gm", language="zh-CN",
    )


def _app(api: _OptionsProbeApi) -> web.Application:
    @web.middleware
    async def identity(request: web.Request, handler):
        request["user_id"] = request.headers.get("X-Test-User", "gm")
        request["owner_authenticated"] = True
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app["api"] = api
    app["subsystems"] = SimpleNamespace()
    register_games(app)
    return app


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["travel_unavailable", "no_known_location", "journey_halted"])
async def test_travel_options_unavailable_returns_200(code: str) -> None:
    api = _OptionsProbeApi(
        _instance(),
        {"ok": False, "code": code, "error_code": code, "destinations": [], "unreachable": [], "request": None},
    )
    path = "/api/games/web%7Coptions-http%7Cweb_bot/travel/options"
    async with TestClient(TestServer(_app(api))) as client:
        res = await client.get(path)
        body = await res.json()
    assert res.status == 200
    assert body["ok"] is False
    assert body["code"] == code
