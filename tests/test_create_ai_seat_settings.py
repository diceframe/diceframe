from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.webapi_harness import web_api  # noqa: F401


class _SeatRuntime:
    def __init__(self) -> None:
        self.checked: list[tuple[str, dict]] = []

    def validate_selection(self, instance, raw, uid) -> None:
        assert uid in instance.players
        if isinstance(raw, dict) and raw.get("model") == "missing":
            raise ValueError("model_missing")
        self.checked.append((uid, dict(raw)))


@pytest.mark.asyncio
async def test_create_game_applies_ai_seat_settings_before_opening(web_api, tmp_path: Path):
    api, _lorebook, registry, _fake_llm, _worlds_dir = web_api
    runtime = _SeatRuntime()
    api._game_lifecycle._dependencies = api._game_lifecycle._dependencies.__class__(
        **{**api._game_lifecycle._dependencies.__dict__, "ai_seat_runtime": runtime},
    )
    provider = {"id": "p1", "name": "Provider", "base_url": "https://example.invalid/v1",
                "api_format": "openai", "models": ["chat-a"],
                "model_capabilities": {"chat-a": "chat"}}
    api._config_state.update({"ai_providers": [provider], "llm_provider_ref": "p1", "model": "chat-a"})

    result = await api.create_game(
        "template_world",
        "AI seats",
        solo=True,
        players=[
            {"character_name": "GM", "control": "ai"},
            {"character_name": "Ally", "control": "ai", "ai_seat": {
                "provider_ref": "p1", "model": "chat-a", "style": "bold",
                "speech_mode": "action_only", "custom_note": "Protect the gate",
            }},
            {"character_name": "Human", "control": "human", "ai_seat": {"style": "bold"}},
        ],
    )

    assert result["ok"] is True, result
    inst = registry.get(api._parse_key(result["game_key"]))
    assert inst is not None
    seats = inst.modules["ai_seats"]["seats"]
    ally_uid = result["players"][1]["user_id"]
    assert seats[ally_uid]["provider_ref"] == "p1"
    assert seats[ally_uid]["model"] == "chat-a"
    assert seats[ally_uid]["style"] == "bold"
    assert seats[ally_uid]["speech_mode"] == "action_only"
    assert seats[ally_uid]["custom_note"] == "Protect the gate"
    assert result["players"][0]["user_id"] not in seats or not seats[result["players"][0]["user_id"]]
    assert result["players"][2]["user_id"] not in seats
    assert [checked[0] for checked in runtime.checked] == [ally_uid]


@pytest.mark.asyncio
async def test_create_game_rejects_invalid_ai_seat_settings_and_rolls_back(web_api):
    api, _lorebook, registry, _fake_llm, _worlds_dir = web_api
    runtime = _SeatRuntime()
    api._game_lifecycle._dependencies = api._game_lifecycle._dependencies.__class__(
        **{**api._game_lifecycle._dependencies.__dict__, "ai_seat_runtime": runtime},
    )

    result = await api.create_game(
        "template_world",
        "Bad AI seats",
        solo=True,
        players=[{"character_name": "Ally", "control": "ai",
                  "ai_seat": {"model": "missing"}}],
    )

    assert result["ok"] is False
    assert result["error_code"] == "invalid_ai_seat_settings"
    assert not any(
        entry["world_name"] == "Bad AI seats"
        for entry in api.list_games().get("games", [])
    )


def test_carry_seat_creation_fields_preserves_control_and_ai_seat() -> None:
    from src.webui.services.ruleset_characters import carry_seat_creation_fields

    normalized = carry_seat_creation_fields(
        {"character_name": "Ally", "control": "ai", "ai_seat": {"provider_ref": "p1", "model": "m"}},
        {"character_name": "Ally", "ruleset_character": {}},
    )
    assert normalized["control"] == "ai"
    assert normalized["ai_seat"] == {"provider_ref": "p1", "model": "m"}
