"""地形从掷表走到遭遇请求，一路不丢。

遇战编排要用地形决定摆哪张图、哪几格是泥。地形在掷表那一刻是已知的，但它
到请求之间要穿过四处：

    roll_leg → halt.scene.terrain
    open_scene / plan_wilderness_turn → proposal.terrain
    request_enemies → request.terrain
    apply_narrative_combat_signal → state.encounter_request.terrain

任何一处漏掉，结果都不是报错，而是**静默退回剧院图**——图上仍是平的，只是
森林墙和泥地不见了。所以四条用例都从上游起步，断言终点，而不是各自测一段
自己造的数据。
"""

from __future__ import annotations

import pathlib

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.director.wilderness_turn import request_enemies
from src.rulesets.dnd2024.encounters import (
    EncounterPricing,
    EncounterTable,
    monster_records,
)
from src.rulesets.dnd2024.encounters.rhythm import EncounterTrace, PartyPulse
from src.rulesets.dnd2024.exploration.halted import validate_halt
from src.rulesets.dnd2024.exploration.journey import roll_leg
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from tests.rulesets.test_dnd2024_journey_travel import _instance as _journey_instance
from tests.rulesets.test_dnd2024_wilderness_turn import (
    _halt,
    _state,
    plan_wilderness_turn,
)

ROOT = pathlib.Path(__file__).resolve().parents[2]


class _Landing:
    """A gate that always fires on the first segment, then the event roll."""

    def __init__(self) -> None:
        self._values = [0.0, 0.6]

    def random(self) -> float:
        return self._values.pop(0)

    def randint(self, low: int, high: int) -> int:
        return low

    def choice(self, seq):  # noqa: ANN001, ANN201
        return seq[0]


def _table() -> EncounterTable:
    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "terrain_scenes",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": [
            {
                "roll": [1, 100],
                "id": "wolves_in_the_trees",
                "premise": "Eyes between the trunks.",
                "present": [{"creature": "wolf", "dice": "1"}],
            },
        ]}},
    })


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


def test_the_rolled_row_is_stamped_with_the_environment_it_came_from() -> None:
    """第一处：掷表那一刻把地形记进场景，而不是等下游去猜。"""

    result = roll_leg(
        PartyPulse(size=1, hp_ratio=1.0, downed=0, levels=(1,)),
        EncounterTrace(),
        _Landing(),
        segments=1,
        table=_table(),
        environment="forest",
    )

    assert result.halt is not None, result
    assert result.halt["scene"]["terrain"] == "forest"


@pytest.mark.asyncio
async def test_the_proposal_carries_the_scene_terrain(bundle) -> None:
    """第二处：提案是遇战编排唯一能读到的出口，地形必须跟着它走。"""

    instance = _journey_instance("u1")
    pricing = EncounterPricing.for_instance(instance, bundle)

    proposal = await plan_wilderness_turn(
        instance, pricing, state=_state(_halt(terrain="forest")),
    )

    assert proposal is not None
    assert proposal["terrain"] == "forest"


@pytest.mark.asyncio
async def test_a_scene_without_a_terrain_answers_empty_not_missing(bundle) -> None:
    """旧存档里的场景没有这个键。空串与缺失必须是同一个答案。"""

    instance = _journey_instance("u1")
    pricing = EncounterPricing.for_instance(instance, bundle)
    halt = _halt()
    halt["scene"].pop("terrain", None)

    proposal = await plan_wilderness_turn(instance, pricing, state=_state(halt))

    assert proposal is not None
    assert proposal["terrain"] == ""


def test_terrain_leaves_through_the_same_door_as_the_roster(bundle) -> None:
    """第三处：地形与阵容同出一个门，所以"有敌人但没有地"不存在。

    ``request_enemies`` 有三个提前返回（preset / 无阵容 / 阵容被拒）。若地形
    只在"有阵容"那条路上写，另外两条就会缺键——而读的人拿到缺键不会报错，
    只会退回剧院图。这条用例钉的是"每一路都带地形"。
    """

    wolf = dict(monster_records(bundle)["wolf"])
    wolf["id"] = "wolf-1"
    wolf["profile_id"] = "wolf"
    proposal = {"enemies": [wolf], "terrain": "forest"}

    with_roster = request_enemies(proposal, "")
    preset = request_enemies(proposal, "goblin_patrol")
    rejected = request_enemies({"enemies": [{"id": "no-profile"}], "terrain": "forest"}, "")
    absent = request_enemies({"enemies": [wolf]}, "")

    # 三条"没有阵容"的路都由同一个出口写地形。
    assert preset["terrain"] == "forest"
    assert rejected["terrain"] == "forest"
    assert "enemies" not in preset and "enemies" not in rejected
    # 有阵容那条也一样；空串是"这份提案没说地形"，不是缺键。
    assert with_roster["terrain"] == "forest"
    assert absent["terrain"] == ""


def test_the_persisted_request_reaches_the_state_with_its_terrain() -> None:
    """第四处：落盘之后读回来的请求里，地形还在（投影原样 deepcopy）。"""

    runtime = Dnd2024Runtime()
    instance = _journey_instance("u1")
    proposal = {
        "kind": "narrative", "mode": "assist", "confidence": 1.0,
        "requires_gm_confirmation": True,
        "terrain": "forest",
        "encounter_instance_id": "wilderness:random:0:0:wolves_in_the_trees",
    }

    assert runtime.apply_narrative_combat_signal(instance, "start", proposal) is True

    request = ruleset_runtime.read_state(instance)["encounter_request"]
    assert request["terrain"] == "forest"


def test_a_preset_request_still_reports_an_empty_terrain() -> None:
    """preset 请求没有阵容，但"没有地形"仍要以空串回答，而不是缺键。"""

    runtime = Dnd2024Runtime()
    instance = _journey_instance("u1")

    assert runtime.apply_narrative_combat_signal(
        instance, "start", {"encounter_preset_id": "goblin_patrol"},
    ) is True

    request = ruleset_runtime.read_state(instance)["encounter_request"]
    assert request["terrain"] == ""


@pytest.mark.parametrize(
    ("node", "expected"),
    [
        # 地形写在节点外层：节点描述"停在哪"，地形属于停点。
        ({"id": "ambush", "terrain": "forest", "scene": {"id": "ambush_scene"}}, "forest"),
        # 写在 scene 里也算数：作者两种都会写。
        ({"id": "ambush", "scene": {"id": "ambush_scene", "terrain": "mountain"}}, "mountain"),
        # 都没写就是空串，不是缺键。
        ({"id": "ambush", "scene": {"id": "ambush_scene"}}, ""),
    ],
)
def test_a_scheduled_node_may_name_its_own_terrain(node, expected) -> None:
    """冒险节点自带地形时，写在节点上或写在 scene 里都算数。

    从 ``roll_leg`` 起步而不是直接调 ``_scheduled_scene``：后者是这条路的
    内部一步，只测它在编排层回归时全绿。
    """

    result = roll_leg(
        PartyPulse(size=1, hp_ratio=1.0, downed=0, levels=(1,)),
        EncounterTrace(),
        _Landing(),
        segments=1,
        scheduled=[{"segment": 0, "at": 0, **node}],
    )

    assert result.halt is not None
    assert result.halt["scene"]["terrain"] == expected


def test_a_scene_with_terrain_survives_the_replay_gate() -> None:
    """带地形的事件必须能重放。

    这条钉的是 ``halted.py`` 的白名单。漏掉 ``terrain`` 的表现不是"地形丢了"
    而是 ``HaltedError``——整段旅程重放失败，读档直接打不开。所以它比
    "字段少了"严重，必须正面测一次。
    """

    halt = validate_halt(
        {
            "at": 150, "at_ref": "beacon", "walked_minutes": 150,
            "remaining_minutes": 150, "destination": "mill",
            "scene": {
                "occurrence_id": "random:0:0:wolf_carcass",
                "source": "random:wolf_carcass",
                "id": "wolf_carcass",
                "premise": "A carcass has dragged them out of the treeline.",
                "present": [{"creature_id": "wolf", "count": 2}],
                "terrain": "forest",
                "status": "open",
            },
        },
        limit=150,
        route=["pier", "beacon", "mill"],
    )

    assert halt is not None
    assert halt["scene"]["terrain"] == "forest"


def test_an_old_event_replays_into_an_empty_terrain_not_an_error() -> None:
    """旧存档的场景里没有这个键，重放必须给出空串。

    ``validate_halt`` 是 reducer 走的路径，不是只在校验新事件。所以这条
    用例钉的是迁移语义：旧事件读回来变的是"多一个空串"，而不是"拒绝重放"
    或"键缺席"。三种答案里只有空串能让下游一致地退回剧院图。
    """

    legacy = {
        "at": 150, "at_ref": "beacon", "walked_minutes": 150,
        "remaining_minutes": 150, "destination": "mill",
        "scene": {
            "occurrence_id": "random:0:0:wolf_carcass",
            "source": "random:wolf_carcass",
            "id": "wolf_carcass",
            "premise": "A carcass has dragged them out of the treeline.",
            "present": [{"creature_id": "wolf", "count": 2}],
            "status": "open",
        },
    }

    halt = validate_halt(legacy, limit=150, route=["pier", "beacon", "mill"])

    assert halt is not None
    assert halt["scene"]["terrain"] == ""
    assert "terrain" in halt["scene"]
