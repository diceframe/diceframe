"""D&D companion roster projection for encounter scene setup."""

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.companions import project_party_companions
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


def _instance() -> GameInstance:
    instance = GameInstance(
        game_key=("test", "companions", "gm"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    ruleset_runtime.state(instance)["party"] = {
        "companions": {
            "mira": {
                "name": "Mira",
                "active": True,
                "ruleset_character": {"identity": {"name": "Mira Starcaller"}},
            },
            "retired": {
                "name": "Retired Ally",
                "active": False,
            },
        },
    }
    return instance


def test_game_detail_projection_exposes_only_active_companions() -> None:
    instance = _instance()
    projected = Dnd2024Runtime().game_detail_projection(instance)

    assert projected["companions"] == [{"id": "mira", "name": "Mira"}]
    assert project_party_companions(instance) == [{"id": "mira", "name": "Mira"}]


def test_companion_projection_does_not_materialize_missing_ruleset_slot() -> None:
    instance = GameInstance(
        game_key=("test", "companions-empty", "gm"),
        world_id="default_fantasy",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    instance.modules.pop("ruleset_runtime", None)

    assert project_party_companions(instance) == []
    assert "ruleset_runtime" not in instance.modules
