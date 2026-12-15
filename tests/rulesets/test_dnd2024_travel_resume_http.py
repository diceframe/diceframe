"""S10 片 ②：``/travel/resume`` 路由只开给 GM。

续走是唯一能关掉开放场景并结算它耗时的入口，所以 HTTP 这一层必须自己
守住：非 GM 的请求在服务被调用之前就被 ``_gm_only_inst`` 拒掉（403
``gm_only``），GM 的请求带着登记者身份进服务。
"""

from __future__ import annotations

from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine.game_instance import GameInstance
from src.webui.routes.games import register_games


class _ResumeProbeApi:
    def __init__(self, instance: GameInstance | None) -> None:
        self.instance = instance
        self.calls: list[tuple[str, str, dict]] = []

    def get_game_instance(self, game_key: str) -> GameInstance | None:
        del game_key
        return self.instance

    async def ruleset_travel_resume(
        self, game_key: str, uid: str, body: dict,
    ) -> dict:
        self.calls.append((game_key, uid, body))
        return {
            "ok": True,
            "travel": {"minutes": 150, "scene_minutes": 240},
        }


def _instance() -> GameInstance:
    return GameInstance(
        game_key=("web", "resume-http", "web_bot"), world_id="test-world",
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )


def _app(api: _ResumeProbeApi) -> web.Application:
    @web.middleware
    async def identity(request: web.Request, handler):
        request["user_id"] = request.headers.get("X-Test-User", "")
        request["owner_authenticated"] = request.headers.get("X-Test-Owner") == "1"
        return await handler(request)

    app = web.Application(middlewares=[identity])
    app["api"] = api
    app["subsystems"] = SimpleNamespace()
    register_games(app)
    return app


@pytest.mark.asyncio
async def test_only_the_gm_reaches_the_resume_service() -> None:
    api = _ResumeProbeApi(_instance())
    game_key = "web|resume-http|web_bot"
    path = "/api/games/web%7Cresume-http%7Cweb_bot/travel/resume"

    async with TestClient(TestServer(_app(api))) as client:
        refused = await client.post(
            path, headers={"X-Test-User": "u1"},
            json={"destination": "mill"},
        )
        refused_body = await refused.json()

        assert refused.status == 403
        assert refused_body["error_code"] == "gm_only"
        assert api.calls == []

        allowed = await client.post(
            path, headers={"X-Test-User": "gm"},
            json={"destination": "mill"},
        )
        allowed_body = await allowed.json()

    assert allowed.status == 200
    assert allowed_body["ok"] is True
    assert api.calls == [(game_key, "gm", {"destination": "mill"})]
