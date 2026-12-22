"""Tests for lightweight owner UI preference persistence."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.system import register_system
from src.webui.ui_preferences_store import (
    DEFAULT_UI_PREFERENCES,
    read_ui_preferences,
    write_ui_preferences,
)


def test_ui_preferences_store_roundtrip_and_validation(tmp_path: Path):
    assert read_ui_preferences(tmp_path) == DEFAULT_UI_PREFERENCES

    updated = write_ui_preferences(
        tmp_path,
        {
            "dock_side": "right",
            "dock_width": 420,
            "ornaments_enabled": False,
            "motion_level": "low",
            "completed_tours": ["overview", "play", "overview"],
            "setup_wizard_done_at": "2026-12-13T15:00:00Z",
        },
    )
    assert updated["dock_side"] == "right"
    assert updated["dock_width"] == 420
    assert updated["ornaments_enabled"] is False
    assert updated["motion_level"] == "low"
    assert updated["completed_tours"] == ["overview", "play"]
    assert read_ui_preferences(tmp_path) == updated

    with pytest.raises(ValueError):
        write_ui_preferences(tmp_path, {"dock_side": "top"})
    with pytest.raises(ValueError):
        write_ui_preferences(tmp_path, {"dock_width": 120})
    with pytest.raises(ValueError):
        write_ui_preferences(tmp_path, {"dock_width": True})
    with pytest.raises(ValueError):
        write_ui_preferences(tmp_path, {"unknown_key": True})
    with pytest.raises(ValueError):
        write_ui_preferences(tmp_path, {"badge_style": "illustrated"})


@pytest.mark.asyncio
async def test_ui_preferences_routes_enforce_owner_access(tmp_path: Path):
    @web.middleware
    async def auth_stub(request: web.Request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = True
        request["owner_authenticated"] = request.headers.get("X-Owner") == "1"
        return await handler(request)

    app = web.Application(middlewares=[auth_stub])
    app["api"] = SimpleNamespace(data_dir=tmp_path)
    register_system(app)

    async with TestClient(TestServer(app)) as client:
        res_get = await client.get("/api/system/ui-preferences")
        assert res_get.status == 200
        data = await res_get.json()
        assert data["ok"] is True
        assert data["preferences"]["dock_side"] == "left"

        denied = await client.post("/api/system/ui-preferences", json={"dock_side": "right"})
        assert denied.status == 403

        ok = await client.post(
            "/api/system/ui-preferences",
            headers={"X-Owner": "1"},
            json={"dock_side": "right", "ornaments_enabled": False},
        )
        assert ok.status == 200
        body = await ok.json()
        assert body["preferences"]["dock_side"] == "right"
        assert body["preferences"]["ornaments_enabled"] is False

        bad = await client.post(
            "/api/system/ui-preferences",
            headers={"X-Owner": "1"},
            json={"motion_level": "turbo"},
        )
        assert bad.status == 400
