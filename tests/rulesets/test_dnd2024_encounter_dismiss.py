"""GM 撤销一次待确认的遭遇请求（``encounter.dismiss``）。

请求只在等 GM 点头。在点头之前，后来的请求进不来、结局也结算不了；在这条
意图之前，唯一的出口是把那场战斗真的打起来。这里钉住四件事：

1. 只有 GM 能撤销，并且请求被清掉——与 ``combat.start`` 落地之后同形；
2. 清掉之后，被它堵住的路重新放行：叙事信号、野外闸门、结局 preflight；
3. 没有请求可撤、或者战斗已经在进行时，是拒绝而不是悄悄成功；
4. 入口与请求同生同灭：GM 的可用意图里有它，玩家没有。
"""

from __future__ import annotations

import random
from copy import deepcopy
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024 import finale
from src.rulesets.dnd2024.director.wilderness_turn import plan_wilderness_turn
from src.rulesets.dnd2024.encounters import EncounterPricing
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


ROOT = Path(__file__).resolve().parents[2]
STORY_PROPOSAL = {
    "kind": "combat", "mode": "assist", "confidence": 0.92,
    "encounter_preset_id": "goblin_patrol",
}


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _instance(*, adventure: bool = False) -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "encounter-dismiss", "bot"),
        world_id="greymoor" if adventure else "default_fantasy",
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    gm = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": gm}
    ally = _character(runtime, "curious_arcanist", "Mira")
    instance.players["ally"] = {"character_name": "Mira", "character_sheet": ally}
    assert instance.bind_ruleset_runtime(gm["rule_binding"])
    if adventure:
        package = runtime._adventure_loader.resolve("core:lanterns_of_greymoor", "en")
        assert instance.bind_adventure(package.binding("greymoor"))
    return runtime, instance


def _intent(
    runtime: Dnd2024Runtime, instance: GameInstance, intent_type: str,
    submitted_by: str = "gm", **fields,
) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    return {
        "intent_id": f"intent-{intent_type}-{version}",
        "type": intent_type,
        "expected_version": version,
        "submitted_by": submitted_by,
        **fields,
    }


def _submit(
    runtime: Dnd2024Runtime, instance: GameInstance, intent_type: str,
    submitted_by: str = "gm", **fields,
) -> dict:
    resolved = runtime.resolve_intent(
        instance, _intent(runtime, instance, intent_type, submitted_by, **fields),
        random.Random(7),
    )
    assert resolved["ok"] is True, resolved
    applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved


def _request(runtime: Dnd2024Runtime, instance: GameInstance, proposal=None) -> None:
    assert runtime.apply_narrative_combat_signal(instance, "start", proposal) is True


def _action_types(runtime: Dnd2024Runtime, instance: GameInstance, uid: str) -> set[str]:
    return {item["type"] for item in runtime.available_intents(instance, uid)}


def _encounter_problems(instance: GameInstance) -> list[str]:
    return [
        problem for problem in finale.preflight(instance)
        if problem.startswith("encounter")
    ]


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


def test_the_gm_can_dismiss_a_requested_encounter() -> None:
    runtime, instance = _instance()
    _request(runtime, instance, STORY_PROPOSAL)
    _submit(runtime, instance, "encounter.ready", "ally")
    assert (
        runtime.gameplay_view(instance, "gm", True)["encounter_request"]["readiness"][
            "ready_count"
        ] == 1
    )

    resolved = _submit(runtime, instance, "encounter.dismiss")

    event = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.encounter.request.dismissed"
    )
    assert event == {"type": "dnd2024.encounter.request.dismissed", "dismissed_by": "gm"}
    # 与 combat.start 落地之后同形：请求没了，随它记账的就绪名单也没了。
    assert "encounter_request" not in ruleset_runtime.state(instance)
    assert runtime.gameplay_view(instance, "gm", True)["encounter_request"] is None
    assert runtime.gameplay_view(instance, "ally", False)["encounter_request"] is None


def test_a_replayed_dismissal_changes_nothing() -> None:
    runtime, instance = _instance()
    _request(runtime, instance)
    intent = _intent(runtime, instance, "encounter.dismiss")
    resolved = runtime.resolve_intent(instance, intent, random.Random(7))
    assert runtime.apply_event_batch(
        instance, deepcopy(resolved["event_batch"]),
    )["applied"] is True
    version = ruleset_runtime.state(instance)["version"]

    again = runtime.resolve_intent(instance, intent, random.Random(7))

    assert again["ok"] is True and again["replayed"] is True
    assert runtime.apply_event_batch(
        instance, deepcopy(again["event_batch"]),
    )["applied"] is False
    assert ruleset_runtime.state(instance)["version"] == version


def test_dismissing_reopens_the_roads_a_pending_request_blocks() -> None:
    runtime, instance = _instance()
    _request(runtime, instance)
    assert _encounter_problems(instance) == [
        "encounter: resolve or cancel the requested encounter",
    ]
    # 请求在等 GM：后来的叙事信号进不来。
    assert runtime.apply_narrative_combat_signal(
        instance, "start", STORY_PROPOSAL,
    ) is False

    _submit(runtime, instance, "encounter.dismiss")

    assert _encounter_problems(instance) == []
    assert runtime.apply_narrative_combat_signal(
        instance, "start", STORY_PROPOSAL,
    ) is True
    request = runtime.gameplay_view(instance, "gm", True)["encounter_request"]
    assert request["encounter_preset_id"] == "goblin_patrol"


def test_only_the_gm_is_offered_and_allowed_to_dismiss() -> None:
    runtime, instance = _instance()
    _request(runtime, instance, STORY_PROPOSAL)

    assert "encounter.dismiss" in _action_types(runtime, instance, "gm")
    assert "encounter.dismiss" not in _action_types(runtime, instance, "ally")
    # 玩家自己的入口不受影响。
    assert "encounter.ready" in _action_types(runtime, instance, "ally")

    for uid in ("ally", "stranger"):
        refused = runtime.validate_intent(
            instance, _intent(runtime, instance, "encounter.dismiss", uid),
        )
        assert refused["ok"] is False, refused
        assert "only the GM" in refused["error"]
    assert ruleset_runtime.state(instance)["encounter_request"]["status"] == "pending"


def test_the_dismiss_entry_comes_and_goes_with_the_request() -> None:
    runtime, instance = _instance()
    assert "encounter.dismiss" not in _action_types(runtime, instance, "gm")

    _request(runtime, instance)
    assert "encounter.dismiss" in _action_types(runtime, instance, "gm")

    _submit(runtime, instance, "encounter.dismiss")
    assert "encounter.dismiss" not in _action_types(runtime, instance, "gm")


def test_no_request_or_an_active_fight_leaves_nothing_to_dismiss() -> None:
    runtime, instance = _instance()
    idle = runtime.validate_intent(
        instance, _intent(runtime, instance, "encounter.dismiss"),
    )
    assert idle["ok"] is False and "no requested encounter" in idle["error"]

    _request(runtime, instance)
    preset = runtime.gameplay_view(instance, "gm", True)["encounter_presets"][0]
    _submit(
        runtime, instance, "combat.start",
        encounter_preset_id=preset["id"], enemies=preset["enemies"],
    )

    fighting = runtime.validate_intent(
        instance, _intent(runtime, instance, "encounter.dismiss"),
    )
    assert fighting["ok"] is False and "already active" in fighting["error"]


def test_a_request_can_be_dismissed_even_where_no_encounter_may_start() -> None:
    runtime, instance = _instance(adventure=True)
    defaults = runtime.gameplay_view(instance, "gm", True)["campaign"][
        "session_zero_defaults"
    ]
    _submit(runtime, instance, "session_zero.propose", agreement=defaults)
    for uid in instance.players:
        _submit(runtime, instance, "session_zero.respond", uid, response="accept")
    _submit(runtime, instance, "session_zero.lock")
    _submit(runtime, instance, "tutorial.start", adventure_id="lanterns_of_greymoor")
    _request(runtime, instance)
    types = _action_types(runtime, instance, "gm")
    # 剧情此刻不许开打；一个撤不掉的请求却会一直堵在这里。
    assert "combat.start" not in types, types
    assert "encounter.dismiss" in types

    _submit(runtime, instance, "encounter.dismiss")

    assert runtime.gameplay_view(instance, "gm", True)["encounter_request"] is None


def test_the_dismiss_payload_carries_no_actor() -> None:
    runtime, instance = _instance()

    prepared = runtime.prepare_intent_submission(
        {"type": "encounter.dismiss", "actor_id": "player:gm"}, "gm", True, instance,
    )

    assert "actor_id" not in prepared


@pytest.mark.asyncio
async def test_a_scene_can_be_declined_without_closing_it(bundle) -> None:
    """撤销的是"这一仗"，不是"这个地方"：停点仍开着，场景还在那里。"""

    runtime, instance = _instance()
    pricing = EncounterPricing.for_instance(instance, bundle)
    on_road = {
        "journey": {
            "segments": 1, "rolled": 1, "triggered": 1,
            "halt": {
                "at": 150, "at_ref": "pier", "walked_minutes": 150,
                "remaining_minutes": 150, "destination": "beacon",
                "scene": {
                    "occurrence_id": "random:0:0:wolf_carcass",
                    "source": "random:wolf_carcass",
                    "id": "wolf_carcass",
                    "premise": "A carcass has dragged them out of the treeline.",
                    "present": [{"creature_id": "wolf", "count": 2}],
                    "status": "open",
                },
            },
        },
    }

    # 停点是世界状态的一部分，不是调用方的局部变量：写进去才谈得上"回撤不改世界"。
    ruleset_runtime.state(instance)["journey"] = deepcopy(on_road["journey"])

    async def beat(state: dict):
        return await plan_wilderness_turn(instance, pricing, state=state)

    proposal = await beat(on_road)
    assert proposal is not None and proposal["enemies"]
    _request(runtime, instance, proposal)
    pending = deepcopy(ruleset_runtime.read_state(instance))
    assert pending["encounter_request"]["enemies"]
    # 一条 pending 就是一次问 GM；同一场景不该被问第二次。
    assert runtime.apply_narrative_combat_signal(instance, "start", proposal) is False

    _submit(runtime, instance, "encounter.dismiss")

    assert runtime.gameplay_view(instance, "gm", True)["encounter_request"] is None
    # 被撤销的这一场没有发生，所以不进战斗史。
    cleared = deepcopy(ruleset_runtime.read_state(instance))
    assert not cleared.get("combat_history")
    # 场景没有因此关闭：回撤不得改写世界，续走仍是显式的 ``travel.resume``。
    assert cleared["journey"]["halt"]["scene"]["status"] == "open"
    again = await beat(cleared)
    assert again is not None and again["scene_id"] == proposal["scene_id"]
    # 撤销之后 GM 可以重新被问一次。
    assert runtime.apply_narrative_combat_signal(instance, "start", again) is True
