"""Reset/restart keep the live advancement policy chosen when the game was created."""

from __future__ import annotations

from unittest.mock import Mock

import pytest

from src.engine.game_instance import GameInstance
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from tests.test_ruleset_creation_binding import professional_game  # noqa: F401
from tests.test_webui_create_flow import web_api  # noqa: F401


def _policy(instance: GameInstance) -> tuple[str, str]:
    policy = Dnd2024Runtime().live_advancement_policy(instance)
    return policy["mode"], policy["authority"]


@pytest.mark.parametrize("action", ["reset_game", "restart_game"])
@pytest.mark.asyncio
async def test_advancement_policy_survives_reset_and_restart(professional_game, action):
    api, registry, character, _worlds_dir = professional_game
    created = await api.create_game(
        "template_world",
        rule_id="dnd2024_srd",
        players=[character],
        language="en",
        advancement_mode="xp",
        advancement_authority="gm",
    )
    assert created["ok"], created
    game_key = created["game_key"]
    assert _policy(registry.get(api._parse_key(game_key))) == ("xp", "gm")

    result = await getattr(api, action)(game_key)
    assert result["ok"], result

    assert _policy(registry.get(api._parse_key(game_key))) == ("xp", "gm")


@pytest.mark.asyncio
async def test_default_policy_is_unchanged_by_restart(professional_game):
    api, registry, character, _worlds_dir = professional_game
    created = await api.create_game(
        "template_world", rule_id="dnd2024_srd", players=[character], language="en",
    )
    assert created["ok"], created
    before = _policy(registry.get(api._parse_key(created["game_key"])))

    assert (await api.restart_game(created["game_key"]))["ok"]

    assert _policy(registry.get(api._parse_key(created["game_key"]))) == before


@pytest.mark.asyncio
async def test_failed_policy_restore_keeps_previous_run(professional_game, monkeypatch):
    api, registry, character, _worlds_dir = professional_game
    created = await api.create_game(
        "template_world",
        rule_id="dnd2024_srd",
        players=[character],
        language="en",
        advancement_mode="xp",
        advancement_authority="gm",
    )
    assert created["ok"], created
    game_key = created["game_key"]
    previous = registry.get(api._parse_key(game_key))

    monkeypatch.setattr(
        Dnd2024Runtime, "configure_live_advancement",
        Mock(side_effect=ValueError("policy rejected")),
    )
    result = await api.restart_game(game_key)

    assert result["ok"] is False
    assert result["error_code"] == "RULESET_RUNTIME_INIT_FAILED"
    assert registry.get(api._parse_key(game_key)) is previous
    assert _policy(previous) == ("xp", "gm")


@pytest.mark.asyncio
async def test_advancement_policy_survives_carry_from_archive(professional_game):
    from types import SimpleNamespace
    from src.engine.modules import run_finale
    from src.engine.run_carry import candidate_from_archive

    api, registry, character, _worlds_dir = professional_game
    created = await api.create_game(
        "template_world",
        rule_id="dnd2024_srd",
        players=[character],
        language="en",
        advancement_mode="xp",
        advancement_authority="gm",
    )
    assert created["ok"], created
    source = registry.get(api._parse_key(created["game_key"]))
    actor_uid = next(iter(source.players))
    runtime = Dnd2024Runtime()
    job = run_finale.prepare(source, runtime=runtime)
    body = {
        "run_id": source.run_id,
        "job_id": job["id"],
        "job_revision": 0,
        "epilogue": "Arc complete",
        "recap": "Public recap",
    }
    run_finale.materials(source, body)
    run_finale.commit(
        source,
        {**body, "job_revision": 1, "confirmed": True},
        SimpleNamespace(growth_system="xp_level", template={}),
        runtime=runtime,
    )
    carried = candidate_from_archive(source, [actor_uid], runtime)
    assert _policy(carried) == ("xp", "gm")
