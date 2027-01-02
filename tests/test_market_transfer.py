import asyncio
import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from src.net.transfer import archive_progress
from src.webui.routes.market_transfer import register_progress, track_transfer, progress


@pytest.mark.asyncio
async def test_transfer_isolated_and_cleaned():
    app = web.Application()
    register_progress(app)

    def request(key, user="owner"):
        req = make_mocked_request("GET", "/", headers={"X-DiceFrame-Transfer": key * 32}, app=app)
        req["user_id"] = user
        return req

    async def snapshot(req):
        return json.loads((await progress(req)).text)

    async def run(key, done, total):
        req = request(key)
        with pytest.raises(ValueError):
            with track_transfer(req):
                with archive_progress() as report:
                    report(done, total)
                    await asyncio.sleep(0)
                    assert await snapshot(req) == {"stage": "downloading", "done": done, "total": total}
                    assert await snapshot(request(key, "other")) == {}
                assert (await snapshot(req))["stage"] == "installing"
                raise ValueError("failed install")
        assert await snapshot(req) == {}

    await asyncio.gather(run("a", 4, 8), run("b", 7, 0))
    with archive_progress() as report:
        assert report is None


@pytest.mark.asyncio
async def test_install_exposes_only_active_request_progress():
    from src.webui.routes.plugins import register_plugins

    started = asyncio.Event()
    finish = asyncio.Event()

    class API:
        async def install_marketplace_plugin(self, plugin_id, overwrite):
            with archive_progress() as report:
                report(3, 10)
                started.set()
                await finish.wait()
            return {"ok": True}

    app = web.Application()
    app["api"] = API()
    register_plugins(app)
    headers = {"X-TRPG-Confirm": "true", "X-DiceFrame-Transfer": "e" * 32}
    path = "/api/plugins/marketplace"
    async with TestClient(TestServer(app)) as client:
        post = asyncio.ensure_future(client.post(path + "/install", json={"plugin_id": "pack"}, headers=headers))
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            response = await client.get(path + "/progress", headers=headers)
            assert response.headers["Cache-Control"] == "no-store"
            assert await response.json() == {"stage": "downloading", "done": 3, "total": 10}
            assert await (await client.get(path + "/progress")).json() == {}
        finally:
            finish.set()
        assert await (await post).json() == {"ok": True}
        assert await (await client.get(path + "/progress", headers=headers)).json() == {}
