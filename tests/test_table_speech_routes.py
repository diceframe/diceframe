"""HTTP boundary of the spoken-line endpoints.

The service is tested next door in ``test_table_speech.py``; what is asserted
here is only what the handler itself owns: which requests it refuses before the
service runs, whether the caller's words reach the service unchanged, and
whether the service's status survives the trip back.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from src.webui.routes.game_gameplay_routes import api_say, api_table_speech


def _reply(response) -> dict:
    return json.loads(response.text)


class _Request:
    """The slice of aiohttp's request these two handlers actually touch."""

    def __init__(self, api, body=None, *, user_id="p1", query=None, **flags) -> None:
        self.match_info = {"game_key": "web|speech|table"}
        self.app = {"api": api}
        self._body = body if body is not None else {}
        self._user_id = user_id
        self.query = query or {}
        self._flags = flags

    def get(self, key, default=None):
        if key == "user_id":
            return self._user_id
        return self._flags.get(key, default)

    async def json(self):
        return self._body


class _API:
    def __init__(self, *, result=None, instance=None) -> None:
        self.result = result or {
            "payload": {"ok": True, "kind": "table_speech"},
            "status": 200,
        }
        self.instance = instance
        self.said: list[tuple] = []
        self.read: list[tuple] = []

    async def say_at_table(self, game_key, actor_uid, text, mode, audience):
        self.said.append((game_key, actor_uid, text, mode, audience))
        return self.result

    async def read_table_speech(
        self, game_key, viewer_uid, *, is_gm=False, since=None,
    ):
        self.read.append((game_key, viewer_uid, is_gm, since))
        return self.result

    def get_game_instance(self, _game_key):
        return self.instance


@pytest.mark.asyncio
async def test_a_spoken_line_reaches_the_service_unchanged() -> None:
    api = _API()
    response = await api_say(_Request(
        api, {"text": "别碰那扇门。", "mode": "out_of_character", "audience": "player:p2"},
    ))

    assert response.status == 200
    assert api.said == [
        ("web|speech|table", "p1", "别碰那扇门。", "out_of_character", "player:p2"),
    ]


@pytest.mark.asyncio
async def test_an_absent_mode_and_audience_default_to_speaking_out_loud_in_character() -> None:
    # The common case must not require the client to spell it out, and the
    # default has to be the safe one: a public in-character line.
    api = _API()
    await api_say(_Request(api, {"text": "我推开门。"}))

    assert api.said[0][3:] == ("in_character", "table")


@pytest.mark.asyncio
async def test_a_read_only_bot_cannot_speak() -> None:
    # A read-only Bot watches the table. Letting it speak would put words in a
    # seat that was deliberately given no write authority.
    api = _API()
    response = await api_say(_Request(api, {"text": "我也说一句。"}, bot_surface="read_only"))

    assert response.status == 403
    assert _reply(response)["error_code"] == "BOT_READ_ONLY"
    assert api.said == []


@pytest.mark.asyncio
async def test_a_host_preview_cannot_speak_for_the_table() -> None:
    api = _API()
    response = await api_say(_Request(api, {"text": "我替他说。"}, player_preview=True))

    assert response.status == 403
    assert _reply(response)["error_code"] == "preview_mode_forbidden"
    assert api.said == []


@pytest.mark.asyncio
async def test_a_delegated_preview_can_speak() -> None:
    api = _API()
    response = await api_say(_Request(
        api, {"text": "我替他说。"}, player_preview=True, player_delegate=True,
    ))

    assert response.status == 200
    assert len(api.said) == 1


@pytest.mark.asyncio
async def test_a_rejected_line_keeps_the_service_status() -> None:
    api = _API(result={
        "payload": {"ok": False, "error_code": "table_speech_player_not_in_game"},
        "status": 403,
    })
    response = await api_say(_Request(api, {"text": "你好。"}))

    assert response.status == 403
    assert _reply(response)["error_code"] == "table_speech_player_not_in_game"


@pytest.mark.asyncio
async def test_the_gm_flag_is_decided_by_the_table_not_by_the_caller() -> None:
    # A viewer must not be able to claim GM sight by sending a flag; the handler
    # derives it from the instance.
    instance = SimpleNamespace(gm_uid="gm", players={"gm": {}, "p1": {}})
    api = _API(instance=instance)

    await api_table_speech(_Request(api, user_id="gm"))
    await api_table_speech(_Request(api, user_id="p1", is_gm=True))

    assert [entry[2] for entry in api.read] == [True, False]


@pytest.mark.asyncio
async def test_the_cursor_reaches_the_service_untouched() -> None:
    # The handler does not decide what a usable cursor is; it hands the token
    # over and lets the service refuse it.
    api = _API()
    await api_table_speech(_Request(api, query={"since": "41"}))

    assert api.read[-1][3] == "41"


@pytest.mark.asyncio
async def test_without_a_cursor_the_whole_window_is_asked_for() -> None:
    api = _API()
    await api_table_speech(_Request(api))

    assert api.read[-1][3] is None


@pytest.mark.asyncio
async def test_a_successful_spoken_line_broadcasts_table_speech_changed() -> None:
    api = _API()
    broadcasts: list[tuple[str, dict]] = []

    class _Pool:
        async def broadcast(self, gk: str, event: dict) -> None:
            broadcasts.append((gk, event))

    req = _Request(api, {"text": "桌边闲聊测试"})
    req.app["connection_pool"] = _Pool()
    response = await api_say(req)

    assert response.status == 200
    assert broadcasts == [("web|speech|table", {"type": "table_speech_changed"})]


@pytest.mark.asyncio
async def test_a_failed_spoken_line_does_not_broadcast() -> None:
    api = _API(result={"payload": {"ok": False, "error_code": "table_speech_empty"}, "status": 400})
    broadcasts: list[tuple[str, dict]] = []

    class _Pool:
        async def broadcast(self, gk: str, event: dict) -> None:
            broadcasts.append((gk, event))

    req = _Request(api, {"text": ""})
    req.app["connection_pool"] = _Pool()
    response = await api_say(req)

    assert response.status == 400
    assert broadcasts == []
