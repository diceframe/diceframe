"""M6b：掷出场景那一刻的天色，跟着停点走，不跟着"现在几点"走。

``journey.py`` 开头那句「a second walk at a different clock would disagree」是
这一片的全部理由：昼夜是掷骰那一刻的输入（遭遇表按它选行），所以它是一个**结论**，
必须和停点一起记下来。开战时再按游戏内钟点算一遍，等于用另一个时刻的天气替换当时
的那一次掷——同一个 ``occurrence_id`` 重放会得到不同的画面。

四处接力，任何一处漏掉都不报错，只是画面停在白天：

    roll_leg → halt.scene.night
    validate_halt → 读回来还是那个值（缺键是"没记录"，不是白昼）
    plan_wilderness_turn / request_enemies → proposal.night / request.night
    compile_scene → environment.darkness

M6b 本片只把天色写进场景；规则侧对它的消费由 S0-GEO12 接在
``board.ambient`` → ``query_obscurement_row`` 上，这里没有一条用例声称改了规则。
"""

from __future__ import annotations

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.director.wilderness_turn import request_enemies
from src.rulesets.dnd2024.encounters import EncounterPricing, EncounterTable
from src.rulesets.dnd2024.encounters.rhythm import EncounterTrace, PartyPulse
from src.rulesets.dnd2024.exploration.halted import HaltedError, validate_halt
from src.rulesets.dnd2024.exploration.journey import roll_leg

from tests.rulesets.test_dnd2024_journey_travel import _instance as _journey_instance
from tests.rulesets.test_dnd2024_wilderness_turn import _halt, _state, plan_wilderness_turn

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]

#: 09:00 出发，一小时的路：这一段全在白天。
DAY_START = 9 * 60
#: 21:00 出发：同一张表、同一行，但天色是夜。
NIGHT_START = 21 * 60
ROUTE = ("pier", "beacon", "mill")
NODE_MINUTES = (0, 30, 60)


class _Scripted:
    """A die that always fires the gate and always takes the first row."""

    def __init__(self, *values: float) -> None:
        self._values = list(values)

    def random(self) -> float:
        return self._values.pop(0) if self._values else 0.0

    def randint(self, low: int, high: int) -> int:
        return low

    def choice(self, seq):  # noqa: ANN001, ANN201
        return seq[0]


def _table() -> EncounterTable:
    return EncounterTable.from_entity({
        "kind": "event_table",
        "id": "night_scenes",
        "tiers": [{"id": "1-4", "levels": [1, 4]}],
        "environments": {"forest": {"1-4": [
            {
                "roll": [1, 100],
                "id": "wolves_between_the_trunks",
                "premise": "Eyes between the trunks.",
                "present": [{"creature": "wolf", "dice": "1"}],
            },
        ]}},
    })


def _walk(*, start_minutes: int, total_minutes: int = 60):
    return roll_leg(
        PartyPulse(size=1, hp_ratio=1.0, downed=0, levels=(1,)),
        EncounterTrace(),
        _Scripted(0.0),
        segments=1,
        table=_table(),
        environment="forest",
        start_minutes=start_minutes,
        total_minutes=total_minutes,
        nodes=ROUTE,
        node_minutes=NODE_MINUTES,
    )


def test_the_stop_records_the_hour_it_was_rolled_at() -> None:
    """第一处：同一张表、同一行，两个钟点掷出来的天色必须不同。

    ``occurrence_id`` 里含掷点的分钟数，所以两个钟点本来就是两个不同的停点；
    这里钉的是"那一次掷的天色被记进了它自己的停点"，而不是事后能不能算出来。
    """

    day = _walk(start_minutes=DAY_START)
    night = _walk(start_minutes=NIGHT_START)

    assert day.halt is not None and night.halt is not None
    assert day.halt["scene"]["id"] == night.halt["scene"]["id"]
    assert day.halt["scene"]["night"] is False
    assert night.halt["scene"]["night"] is True


def test_a_walk_with_no_clock_records_no_night() -> None:
    """整程 0 分钟就没有钟点区间，这一天色是"不知道"，不是"白天"。

    补成 ``False`` 会让"没人算过"和"算出来是白天"变成同一个答案，而下游
    一旦据此画亮，就再也分不出这张图本来该不该暗。
    """

    walked = _walk(start_minutes=DAY_START, total_minutes=0)

    assert walked.halt is not None
    assert "night" in walked.halt["scene"]
    assert walked.halt["scene"]["night"] is None


def test_reading_the_stop_back_keeps_the_night_it_was_rolled_at() -> None:
    """第二处：读档不重算。同一个停点在白昼的存档里读回来仍是夜。"""

    halt = _walk(start_minutes=NIGHT_START).halt
    assert halt is not None

    replay = validate_halt(halt, limit=halt["walked_minutes"], route=ROUTE)

    assert replay is not None
    assert replay["scene"]["night"] is True


def test_a_stop_from_before_this_slice_reads_back_without_a_night() -> None:
    """旧存档没有这个键：它能读开，并且读回来是"没记录"。"""

    halt = _walk(start_minutes=DAY_START).halt
    assert halt is not None
    halt["scene"].pop("night")

    replay = validate_halt(halt, limit=halt["walked_minutes"], route=ROUTE)

    assert replay is not None
    assert replay["scene"]["night"] is None


def test_a_night_that_is_not_a_boolean_is_refused() -> None:
    """存档里的天色只有两种答案；``0``/``"night"`` 这类真值游戏会让画错画面。"""

    halt = _walk(start_minutes=NIGHT_START).halt
    assert halt is not None
    halt["scene"]["night"] = 1

    with pytest.raises(HaltedError):
        validate_halt(halt, limit=halt["walked_minutes"], route=ROUTE)


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.mark.asyncio
async def test_the_proposal_carries_the_night_it_read(bundle) -> None:
    """第三处：提案是遇战编排唯一的出口，天色必须跟着它走。"""

    instance = _journey_instance("u1")
    pricing = EncounterPricing.for_instance(instance, bundle)

    proposal = await plan_wilderness_turn(
        instance, pricing, state=_state(_halt(terrain="forest", night=True)),
    )

    assert proposal is not None
    assert proposal["night"] is True


@pytest.mark.asyncio
async def test_a_proposal_without_a_recorded_night_says_nothing(bundle) -> None:
    """旧存档的停点没有这个键：提案说"没记录"，不是"白天"。"""

    instance = _journey_instance("u1")
    pricing = EncounterPricing.for_instance(instance, bundle)
    halt = _halt(terrain="forest")
    halt["scene"].pop("night", None)

    proposal = await plan_wilderness_turn(instance, pricing, state=_state(halt))

    assert proposal is not None
    assert proposal["night"] is None


def test_the_request_carries_the_night_only_when_it_was_recorded() -> None:
    """第四处：有记录就带，没记录就不写这个键。

    与 ``terrain`` 的空串不同：空串是这张表主动说"这里没有地形"，而"没记过天色"
    是账本没有话说——写一个 ``None`` 进去，读的人还得再分辨一次是不是真的没有。
    """

    assert request_enemies({"night": True}, "")["night"] is True
    assert request_enemies({"night": False}, "")["night"] is False
    assert "night" not in request_enemies({}, "")
    assert "night" not in request_enemies({"night": None}, "")
