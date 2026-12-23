from __future__ import annotations

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import room_access
from src.webui.services import bot_access


class FakeRegistry:
    def __init__(self, inst: GameInstance) -> None:
        self.inst = inst
        self.saved = 0

    def get(self, key):
        return self.inst if key == self.inst.game_key else None

    async def save(self, inst):
        assert inst is self.inst
        self.saved += 1


def _service(inst: GameInstance) -> bot_access.BotAccessService:
    return bot_access.BotAccessService(
        bot_access.BotAccessDependencies(
            registry=FakeRegistry(inst),
            parse_game_key=lambda game_key: tuple(game_key.split("|")),
        )
    )


@pytest.mark.asyncio
async def test_bind_verification_records_bound_group_metadata():
    inst = GameInstance(game_key=("web", "room", "bot"), gm_uid="gm")
    inst.players = {"gm": {"character_name": "GM"}}
    service = _service(inst)
    token = (await service.get_bind_token("web|room|bot"))["bind_token"]

    bound = await service.verify_bind_game("web|room|bot", token, "123456")

    assert bound["ok"] is True
    assert bound["group_id"] == "123456"
    assert room_access.bot_bind_token(inst) == ""
    assert room_access.bot_bound_group_id(inst) == "123456"
    assert room_access.bot_bound_at(inst)


def test_room_access_ensure_backfills_bound_metadata_on_old_slots():
    inst = GameInstance(game_key=("web", "room", "bot"))
    old = {"schema_version": 3, "max_players": 6, "player_access_open": True, "bot_bind_token": ""}
    inst.modules["room_access"] = old

    assert room_access.bot_bound_group_id(inst) == ""
    assert room_access.bot_bound_at(inst) == ""

    room_access.record_bot_binding(inst, " 987654 ")
    assert inst.modules["room_access"]["bot_bound_group_id"] == "987654"
    assert room_access.bot_bound_at(inst)
