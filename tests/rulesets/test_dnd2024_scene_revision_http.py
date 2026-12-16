"""S10 片 ③：``/scene/revoke`` 与 ``/scene/replace`` 只开给人类 GM。

撤销/替换是桌面的最终权威，也是不是意图类型的专用事务：HTTP 这一层必须
自己守住——非 GM 在服务被调用之前就被 ``_gm_only_inst`` 拒掉（403
``gm_only``），GM 的请求带着登记者身份进服务（operator 取认证的 user_id，
不读请求体）。
"""

from __future__ import annotations

from types import SimpleNamespace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from src.engine.game_instance import GameInstance
from src.webui.routes.games import register_games


class _SceneProbeApi:
    def __init__(self, instance: GameInstance | None) -> None:
        self.instance = instance
        self.calls: list[tuple[str, str, str, dict]] = []

    def get_game_instance(self, game_key: str) -> GameInstance | None:
        del game_key
        return self.instance

    async def ruleset_scene_revoke(
        self, game_key: str, uid: str, body: dict,
    ) -> dict:
        self.calls.append(("revoke", game_key, uid, body))
        return {"ok": True, "state_version": 2}

    async def ruleset_scene_replace(
        self, game_key: str, uid: str, body: dict,
    ) -> dict:
        self.calls.append(("replace", game_key, uid, body))
        return {"ok": True, "state_version": 2}


def _instance() -> GameInstance:
    return GameInstance(
        game_key=("web", "scene-http", "web_bot"), world_id="test-world",
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )


def _app(api: _SceneProbeApi) -> web.Application:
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
async def test_only_the_gm_reaches_the_scene_revision_services() -> None:
    api = _SceneProbeApi(_instance())
    game_key = "web|scene-http|web_bot"
    base = "/api/games/web%7Cscene-http%7Cweb_bot/scene"

    async with TestClient(TestServer(_app(api))) as client:
        for action in ("revoke", "replace"):
            refused = await client.post(
                f"{base}/{action}", headers={"X-Test-User": "u1"},
                json={"occurrence_id": "random:150:replace:1:roadside_shrine",
                      "operator": "gm"},
            )
            refused_body = await refused.json()
            assert refused.status == 403
            assert refused_body["error_code"] == "gm_only"
        assert api.calls == []

        for action in ("revoke", "replace"):
            allowed = await client.post(
                f"{base}/{action}", headers={"X-Test-User": "gm"},
                json={"occurrence_id": "random:150:replace:1:roadside_shrine",
                      "reason": "cleared at the table"},
            )
            allowed_body = await allowed.json()
            assert allowed.status == 200
            assert allowed_body["ok"] is True

    assert api.calls == [
        ("revoke", game_key, "gm",
         {"occurrence_id": "random:150:replace:1:roadside_shrine",
          "reason": "cleared at the table"}),
        ("replace", game_key, "gm",
         {"occurrence_id": "random:150:replace:1:roadside_shrine",
          "reason": "cleared at the table"}),
    ]
