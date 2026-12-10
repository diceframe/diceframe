"""J6：旅程从「能算」到「能走」。

守五件事：

1. **申请不写世界。** 玩家的提交只留一张待批单；时钟、位置、process、
   `journey` 一个都不动——一次旅行花的是全队的时间，一个座位不能替全队花。
2. **批准是唯一推进时钟的地方。** 玩家路径与 GM 路径的差别只在「要不要等」，
   校验与拒绝码是同一条。
3. **批准时重算。** 段数是跨午夜数 + 1，等待期间时钟会走；用申请时存下的
   数字会让「上午申请、晚上批准」的三天路少掷一段。
4. **一次只有一个待批。** 否则 GM 批准的是哪一程要靠猜。
5. **拒绝留痕但不上锁。** 下一次申请直接覆盖——拒绝是回答，不是禁令。
"""

from __future__ import annotations

import random

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.engine.travel_graph import parse_network
from src.engine.world_legality import actor_location_fact_key, edge_known_fact_key
from src.engine.world_state import apply_world_ops, clock_to_minutes, world_clock
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_travel

RUNTIME = Dnd2024Runtime()


def _network():
    """A line with a spur and one island, so "unreachable" is expressible."""

    return parse_network(
        ["pier", "beacon", "mill", "skerry"],
        [
            {"from_ref": "pier", "to_ref": "beacon", "miles": 3, "surface": "road"},
            {"from_ref": "beacon", "to_ref": "mill", "miles": 12, "surface": "road"},
        ],
        require_connected=False,
    )


def _map(markers=None) -> dict:
    return {"network": _network(), "markers": markers or {}}


def _instance(*uids: str, at: str = "pier", walked: bool = True) -> GameInstance:
    instance = GameInstance(
        game_key=("test", "j6-travel", "bot"),
        world_id="lantern_harbor",
        rule_id="dnd2024_srd",
        gm_uid="gm",
        language="en",
    )
    for uid in uids:
        instance.players[uid] = {
            "character_name": uid,
            "character_sheet": {"ruleset_character": {"build": {"level": 1}}},
        }
    ruleset_runtime.replace_binding(instance, {"id": "core:dnd2024"})
    ops: list[dict] = []
    if at:
        ops.extend(
            {"op": "set_fact", "key": actor_location_fact_key(uid), "value": at}
            for uid in uids
        )
    if walked:
        # 默认这张图已经走过：这些用例问的是"报价对不对"，不是"没走过的路怎么
        # 呈现"。不标已知的话，路由一律退回约数，报价就无从断言了。
        ops.extend(
            {"op": "set_fact", "key": edge_known_fact_key(edge.from_ref, edge.to_ref),
             "value": True}
            for edge in _network().edges
        )
    if ops:
        apply_world_ops(instance, ops)
    return instance


class _Quiet:
    """A road with no encounter, so the whole walk is walked and time is exact.

    ``random`` answers 1.0, above any chance the gate can produce.  A hit would
    now stop the walk where it happened (J9), so a fixture that means "arrived"
    must mean "nothing happened on the way".  ``randint`` answers the last row,
    ``empty_road``: no time, no writes.
    """

    def random(self) -> float:
        return 1.0

    def randint(self, minimum: int, maximum: int) -> int:
        return maximum


def _location(instance: GameInstance, uid: str) -> str:
    fact = (instance.world_state.get("facts") or {}).get(actor_location_fact_key(uid)) or {}
    return str(fact.get("value") or "")


def _clock(instance: GameInstance) -> int:
    return clock_to_minutes(world_clock(instance.world_state))


def _ask(instance, *, uid: str = "u1", is_gm: bool = False, destination: str = "beacon",
         operation_id: str = "op-1", actor: str = "", **extra):
    return ruleset_travel.request_travel(
        instance, RUNTIME,
        {
            "type": "exploration.travel",
            "submitted_by": uid,
            "actor_id": actor or f"player:{uid}",
            "destination": destination,
            **extra,
        },
        _map(), _Quiet(), is_gm=is_gm, operation_id=operation_id,
    )


# ----------------------------------------------------------------------
# options
# ----------------------------------------------------------------------

def test_options_cost_every_reachable_node() -> None:
    instance = _instance("u1")

    result = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())

    assert result["ok"], result
    assert result["origin"] == "pier"
    by_ref = {item["ref"]: item for item in result["destinations"]}
    assert set(by_ref) == {"beacon", "mill"}
    # 3 英里官道 = 1 小时；再 12 英里 = 5 小时。
    assert by_ref["beacon"]["minutes"] == 60
    assert by_ref["mill"]["minutes"] == 300
    assert by_ref["mill"]["route"] == ["pier", "beacon", "mill"]


def test_options_report_a_cut_off_node_as_unreachable() -> None:
    instance = _instance("u1")

    result = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())

    # 岛在图上有坐标，但没有路：这是世界的事实，不是数据缺候选。
    assert result["unreachable"] == ["skerry"]


def test_options_never_list_the_party_where_they_stand() -> None:
    instance = _instance("u1")

    result = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())

    assert all(item["ref"] != "pier" for item in result["destinations"])


def test_options_refuse_without_a_position() -> None:
    instance = _instance("u1", at="")

    result = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())

    # 不默认从第一个节点出发：那会让一次没有出发地的旅程静默成立。
    assert result["ok"] is False
    assert result["code"] == "no_known_location"


def test_options_carry_the_arrival_marker() -> None:
    instance = _instance("u1")

    result = ruleset_travel.travel_options(
        instance, "u1", RUNTIME, _map({"beacon": "story"}),
    )

    by_ref = {item["ref"]: item for item in result["destinations"]}
    assert by_ref["beacon"]["marker"] == "story"
    assert by_ref["mill"]["marker"] == ""


def test_options_minutes_match_the_walk_that_actually_happens() -> None:
    """预览与真实只能有一个答案，否则玩家会照着错数字做决定。"""

    instance = _instance("u1")
    options = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())
    preview = next(item for item in options["destinations"] if item["ref"] == "mill")
    before = _clock(instance)

    committed = ruleset_travel.commit_travel(
        instance, RUNTIME,
        {
            "intent_id": "travel-x", "type": "exploration.travel",
            "submitted_by": "u1", "actor_id": "player:u1",
            "expected_version": 0, "destination": "mill",
        },
        _Quiet(), _map(),
    )

    assert committed["ok"], committed
    assert _clock(instance) - before == preview["minutes"]


# ----------------------------------------------------------------------
# 申请
# ----------------------------------------------------------------------

def test_a_player_request_writes_nothing() -> None:
    instance = _instance("u1")
    before_clock = _clock(instance)

    result = _ask(instance)

    assert result["ok"] and result["pending"]
    assert _clock(instance) == before_clock
    assert _location(instance, "u1") == "pier"
    assert not (instance.world_state.get("processes") or {})
    assert "journey" not in ruleset_runtime.state(instance)


def test_a_player_request_is_a_pending_row_with_its_preview() -> None:
    instance = _instance("u1")

    _ask(instance)

    request = ruleset_runtime.state(instance)["travel_request"]
    assert request["status"] == "pending"
    assert request["requested_by"] == "u1"
    assert request["destination"] == "beacon"
    assert request["preview"]["minutes"] == 60
    assert request["preview"]["segments"] == 1


def test_the_same_operation_does_not_queue_twice() -> None:
    instance = _instance("u1")

    _ask(instance, operation_id="op-1")
    second = _ask(instance, operation_id="op-1")

    # 双击「前往」不该产生两条待批；GM 只该看到一个。
    assert second["duplicate"] is True
    assert ruleset_runtime.state(instance)["travel_request"]["operation_id"] == "op-1"


def test_a_second_seat_cannot_queue_behind_the_first() -> None:
    instance = _instance("u1", "u2")

    _ask(instance, uid="u1")
    result = _ask(instance, uid="u2")

    assert result["ok"] is False
    assert result["code"] == "TRAVEL_REQUEST_PENDING"
    assert result["request"]["requested_by"] == "u1"


@pytest.mark.parametrize(
    ("destination", "code"),
    [
        ("", "destination_required"),
        ("pier", "already_there"),
        ("skerry", "no_route"),
        ("atlantis", "unknown_location"),
    ],
)
def test_an_impossible_journey_is_refused_by_name(destination: str, code: str) -> None:
    instance = _instance("u1")

    result = _ask(instance, destination=destination)

    assert result["ok"] is False
    assert result["code"] == code
    assert "travel_request" not in ruleset_runtime.state(instance)


def test_a_request_carries_the_marker_it_will_arrive_with() -> None:
    instance = _instance("u1")

    ruleset_travel.request_travel(
        instance, RUNTIME,
        {
            "type": "exploration.travel", "submitted_by": "u1",
            "actor_id": "player:u1", "destination": "beacon",
        },
        _map({"beacon": "safe"}), _Quiet(), is_gm=False,
    )

    assert ruleset_runtime.state(instance)["travel_request"]["preview"]["marker"] == "safe"


# ----------------------------------------------------------------------
# GM
# ----------------------------------------------------------------------

def test_the_gm_request_executes_immediately() -> None:
    instance = _instance("u1")
    before = _clock(instance)

    result = _ask(instance, uid="gm", is_gm=True, actor="player:u1")

    assert result["ok"], result
    assert _clock(instance) == before + 60
    assert _location(instance, "u1") == "beacon"
    assert ruleset_runtime.state(instance).get("journey", {}).get("segments") == 1
    # GM 是批准者，不该给自己留一张待批单。
    assert "travel_request" not in ruleset_runtime.state(instance)


def test_approval_executes_and_clears_the_request() -> None:
    instance = _instance("u1")
    _ask(instance)
    request_id = ruleset_runtime.state(instance)["travel_request"]["request_id"]
    before = _clock(instance)

    result = ruleset_travel.decide_travel(
        instance, RUNTIME, _map(), request_id, True, "", _Quiet(),
    )

    assert result["ok"] and result["approved"], result
    assert _clock(instance) == before + 60
    assert _location(instance, "u1") == "beacon"
    assert "travel_request" not in ruleset_runtime.state(instance)


def test_rejection_leaves_the_world_alone() -> None:
    instance = _instance("u1")
    _ask(instance)
    request_id = ruleset_runtime.state(instance)["travel_request"]["request_id"]
    before = _clock(instance)

    result = ruleset_travel.decide_travel(
        instance, RUNTIME, _map(), request_id, False, "the road is watched", _Quiet(),
    )

    assert result["ok"] and result["approved"] is False
    assert _clock(instance) == before
    assert _location(instance, "u1") == "pier"
    request = ruleset_runtime.state(instance)["travel_request"]
    assert request["status"] == "rejected"
    assert request["reason"] == "the road is watched"


def test_a_rejection_is_visible_only_to_who_asked() -> None:
    instance = _instance("u1", "u2")
    _ask(instance)
    request_id = ruleset_runtime.state(instance)["travel_request"]["request_id"]
    ruleset_travel.decide_travel(
        instance, RUNTIME, _map(), request_id, False, "no", _Quiet(),
    )

    mine = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())
    theirs = ruleset_travel.travel_options(instance, "u2", RUNTIME, _map())
    gm = ruleset_travel.travel_options(instance, "gm", RUNTIME, _map(), is_gm=True)

    assert mine["request"]["status"] == "rejected"
    # 别人被拒不是公开信息：队伍只需要知道「现在没有待批」。
    assert theirs["request"] is None
    assert gm["request"]["status"] == "rejected"


def test_a_pending_request_is_public() -> None:
    instance = _instance("u1", "u2")
    _ask(instance)

    theirs = ruleset_travel.travel_options(instance, "u2", RUNTIME, _map())

    # 待批是公开的：全队围着同一个时钟，得知道有人在申请。
    assert theirs["request"]["requested_by"] == "u1"


def test_a_rejected_request_can_be_replaced() -> None:
    instance = _instance("u1")
    _ask(instance)
    request_id = ruleset_runtime.state(instance)["travel_request"]["request_id"]
    ruleset_travel.decide_travel(
        instance, RUNTIME, _map(), request_id, False, "no", _Quiet(),
    )

    result = _ask(instance, operation_id="op-2")

    # 拒绝是回答，不是锁。
    assert result["ok"] and result["pending"]
    assert ruleset_runtime.state(instance)["travel_request"]["status"] == "pending"


def test_deciding_without_a_request_is_refused() -> None:
    instance = _instance("u1")

    result = ruleset_travel.decide_travel(
        instance, RUNTIME, _map(), "", True, "", _Quiet(),
    )

    assert result["ok"] is False
    assert result["code"] == "NO_TRAVEL_REQUEST"


def test_a_stale_request_id_is_refused() -> None:
    instance = _instance("u1")
    _ask(instance)

    result = ruleset_travel.decide_travel(
        instance, RUNTIME, _map(), "some-old-id", True, "", _Quiet(),
    )

    # 两个 GM 同时裁决时，旧裁决不能落到新申请上。
    assert result["ok"] is False
    assert result["code"] == "STALE_TRAVEL_REQUEST"


def test_approval_recosts_the_leg_at_the_current_clock() -> None:
    """上午申请、晚上批准：段数必须按批准时的时钟算。"""

    instance = _instance("u1")
    _ask(instance, destination="mill")
    request_id = ruleset_runtime.state(instance)["travel_request"]["request_id"]
    assert ruleset_runtime.state(instance)["travel_request"]["preview"]["segments"] == 1
    # 22:00 出发，5 小时的路会跨过午夜。
    apply_world_ops(instance, [{"op": "advance_time", "minutes": 22 * 60}])

    result = ruleset_travel.decide_travel(
        instance, RUNTIME, _map(), request_id, True, "", _Quiet(),
    )

    assert result["ok"], result
    assert ruleset_runtime.state(instance)["journey"]["segments"] == 2


# ----------------------------------------------------------------------
# live 入口：从内容到 options 的那条链
# ----------------------------------------------------------------------

class _Rule:
    template = "dnd2024_srd"


class _Registry:
    def __init__(self, runtime: Dnd2024Runtime) -> None:
        self._runtime = runtime

    def resolve(self, template: str) -> Dnd2024Runtime:
        return self._runtime


class _MapDeps:
    """A map dependency set that serves one authored definition."""

    def __init__(self, instance: GameInstance | None, definition: dict | None = None) -> None:
        self._instance = instance
        self._definition = definition

    def get_instance(self, _key) -> GameInstance | None:
        return self._instance

    def parse_game_key(self, game_key: str):
        return ("test", game_key, "bot")

    def list_map_assets(self, _world_id: str) -> dict:
        return {"maps": [self._definition] if self._definition else []}

    def validate_background_selection(self, _value):
        return {"kind": "auto"}

    def load_world_template(self, _world_id: str) -> dict:
        return {"default_map": "harbor-route"}


def _deps(instance, definition=None):
    saved: list[GameInstance] = []

    async def save(target) -> None:
        saved.append(target)

    deps = ruleset_travel.TravelDependencies(
        map_dependencies=_MapDeps(instance, definition),
        load_rule_for_game=lambda _instance: _Rule(),
        ruleset_registry=_Registry(RUNTIME),
        save_instance=save,
    )
    return deps, saved


_HARBOR = {
    "id": "harbor-route",
    "name": "Harbor route",
    "default": True,
    "nodes": [
        {"location_ref": "pier", "x": -15, "y": 0},
        {"location_ref": "beacon", "x": 15, "y": 0, "journey_marker": "story"},
    ],
    "edges": [{"from_ref": "pier", "to_ref": "beacon", "miles": 3, "surface": "road"}],
}


@pytest.mark.asyncio
async def test_live_options_report_a_missing_game() -> None:
    deps, _ = _deps(None)

    result = await ruleset_travel.options_live(deps, "nope", "u1", False)

    assert result["ok"] is False
    assert result["code"] == "GAME_NOT_FOUND"


@pytest.mark.asyncio
async def test_live_options_read_the_map_the_panel_draws() -> None:
    """这条链是 J6 的全部价值：内容里的 edges → 玩家看到的时长。"""

    instance = _instance("u1")
    deps, _ = _deps(instance, _HARBOR)

    result = await ruleset_travel.options_live(deps, "g1", "u1", False)

    assert result["ok"], result
    assert result["map_name"] == "Harbor route"
    assert [item["ref"] for item in result["destinations"]] == ["beacon"]
    assert result["destinations"][0]["minutes"] == 60
    assert result["destinations"][0]["marker"] == "story"


@pytest.mark.asyncio
async def test_live_options_are_the_same_for_a_seat_and_the_gm() -> None:
    """观看者剪枝只作用于「给人看」的投影，不作用于拓扑。

    地图面板会给非 GM 剪掉碰到不可见地点的边。如果哪天有人把 ``is_gm``
    接进目的地计算，玩家会因为「看不见」而被锁在原地——而且不报错。
    队伍走的是地理，不是某个人知道的地理。
    """

    instance = _instance("u1")
    deps, _ = _deps(instance, _HARBOR)

    # 同一个座位、同一个 uid，只翻 is_gm：这样测到的差异只可能来自那个标志。
    seat = await ruleset_travel.options_live(deps, "g1", "u1", False)
    gm = await ruleset_travel.options_live(deps, "g1", "u1", True)

    assert seat["destinations"] == gm["destinations"]
    assert seat["unreachable"] == gm["unreachable"]


@pytest.mark.asyncio
async def test_live_request_saves_the_waiting_row() -> None:
    instance = _instance("u1")
    deps, saved = _deps(instance, _HARBOR)

    result = await ruleset_travel.request_live(
        deps, "g1", "u1", False, {"destination": "beacon", "operation_id": "op-1"},
    )

    assert result["ok"] and result["pending"], result
    # 申请只写 ruleset 会话，不写世界：时钟一秒都没走。
    assert saved == [instance]
    assert _clock(instance) == 0
    assert _location(instance, "u1") == "pier"
    assert ruleset_runtime.state(instance)["travel_request"]["status"] == "pending"


@pytest.mark.asyncio
async def test_live_request_refuses_a_broken_ruleset_slot() -> None:
    instance = _instance("u1")
    instance.modules["ruleset_runtime"]["schema_version"] = 99
    deps, saved = _deps(instance, _HARBOR)

    result = await ruleset_travel.request_live(
        deps, "g1", "u1", False, {"destination": "beacon"},
    )

    # 存档的规则集槽位读不懂时，写申请要变成一个码，不是从状态写入深处抛的 500。
    assert result["ok"] is False
    assert result["code"] == "RULESET_STATE_UNWRITABLE"
    assert saved == []


# ---- 没走过的路只给约数 -------------------------------------------------------
#
# 母计划 §7 已决：措辞是约数，不是「未知」——玩家看得见路在那儿，只是没走过。
# 守四件事：没走过的不给数字、走过一次正反都算、一条路线取最短的那段、
# 长路按天说。


def _walk(instance: GameInstance, destination: str) -> dict:
    """Send the party there directly, the way the GM's own request does."""

    return ruleset_travel.commit_travel(
        instance, RUNTIME,
        {
            "intent_id": f"travel-{destination}",
            "type": "exploration.travel",
            "submitted_by": "u1", "actor_id": "player:u1",
            "expected_version": int(ruleset_runtime.state(instance).get("version") or 0),
            "destination": destination,
        },
        _Quiet(), _map(),
    )


def test_an_unwalked_route_gets_an_estimate_not_a_number() -> None:
    instance = _instance("u1", walked=False)

    result = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())

    by_ref = {item["ref"]: item for item in result["destinations"]}
    assert by_ref["beacon"]["minutes"] is None
    assert by_ref["beacon"]["miles"] is None
    # 3 英里官道 = 1 小时。约数按整小时说，不报 60 分钟。
    assert by_ref["beacon"]["estimate"] == {"unit": "hour", "value": 1}
    assert by_ref["mill"]["estimate"] == {"unit": "hour", "value": 5}


def test_walking_a_road_teaches_it_both_ways() -> None:
    instance = _instance("u1", walked=False)
    assert _walk(instance, "beacon")["ok"]
    assert _walk(instance, "pier")["ok"]

    result = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())

    by_ref = {item["ref"]: item for item in result["destinations"]}
    assert by_ref["beacon"]["minutes"] == 60
    assert by_ref["beacon"]["miles"] == 3.0
    assert by_ref["beacon"]["estimate"] is None


def test_one_unwalked_leg_makes_the_whole_route_an_estimate() -> None:
    instance = _instance("u1", walked=False)
    assert _walk(instance, "beacon")["ok"]

    result = ruleset_travel.travel_options(instance, "u1", RUNTIME, _map())

    by_ref = {item["ref"]: item for item in result["destinations"]}
    # 半程走过不是「走过一半」：这条路还差 12 英里没人见过，所以整条仍是约数。
    assert by_ref["mill"]["minutes"] is None
    assert by_ref["mill"]["estimate"] == {"unit": "hour", "value": 4}


def test_a_multi_day_unwalked_road_is_measured_in_days() -> None:
    network = parse_network(
        ["a", "b"],
        [{"from_ref": "a", "to_ref": "b", "miles": 200, "surface": "road"}],
    )
    instance = _instance("u1", at="a", walked=False)

    result = ruleset_travel.travel_options(
        instance, "u1", RUNTIME, {"network": network, "markers": {}},
    )

    # 200 英里官道 = 4000 分钟行军 = 8 个行军日 + 8 次营地 = 11680 分钟旅程，
    # 约 8.1 天；约数说「约 8 天」，不说「11680 分钟」。
    assert result["destinations"][0]["estimate"] == {"unit": "day", "value": 8}
