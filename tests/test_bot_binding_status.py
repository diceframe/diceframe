from __future__ import annotations

import pytest

from tests.webapi_harness import web_api  # noqa: F401


@pytest.mark.asyncio
async def test_bot_binding_status_moves_from_unbound_to_pending_to_bound(web_api):
    api, _lorebook, registry, _fake_llm, _worlds_dir = web_api
    created = await api.create_game(
        "template_world",
        "Bot Binding",
        solo=True,
        gm_uid="gm-owner",
        players=[{"character_name": "GM"}],
    )
    assert created["ok"] is True, created
    key = created["game_key"]

    initial = api.bot_binding_status(key)
    assert initial["ok"] is True
    assert initial["state"] == "unbound"
    assert initial["group_id"] == ""
    assert initial["adapter"]["ready"] is False

    token = (await api.get_bot_bind_token(key))["bind_token"]
    assert token
    pending = api.bot_binding_status(key)
    assert pending["state"] == "pending"

    bound = await api.verify_bot_bind_game(key, token, "424242")
    assert bound["ok"] is True
    assert bound["group_id"] == "424242"

    after = api.bot_binding_status(key)
    assert after["state"] == "bound"
    assert after["group_id"] == "424242"
    assert after["bound_at"]
    inst = registry.get(api._parse_key(key))
    assert inst is not None
    assert inst.modules["room_access"]["bot_bind_token"] == ""
