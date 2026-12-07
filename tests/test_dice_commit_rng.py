"""承诺式随机流的形状：可复现、不给模偏、state 可跨进程、stream 只由确定性输入构成。

这些用例守的是"玩家的骰从哪来"，所以每条都要能区分"目标回归"与"正确实现"——
反过来注入错误实现时，必须有一条红。写在这里的是判据，不是仪式。
"""

from __future__ import annotations

from typing import Any

import pytest

from src.engine import dice_commit
from src.engine.dice_commit import (
    CommittedRng,
    SERVER_PROVENANCE,
    Provenance,
    intent_rng,
    intent_stream,
    parse_intent_entropy,
    run_seed,
    stamp_dice_provenance,
)

SEED = bytes(range(32))
ENTROPY = bytes.fromhex("9f3a" * 16)
STREAM = "run-7f2:intent-8c1:player:u_1"


def _rng(*, entropy: bytes = ENTROPY, stream: str = STREAM, owner: str = "") -> CommittedRng:
    return CommittedRng(seed=SEED, entropy=entropy, stream=stream, owner=owner)


class _Table:
    """一张桌子：一个 GM、若干席位，席位可被托管给 AI。

    只实现 ``rightful_roller`` 要读的两样东西（``players`` / ``gm_uid``）——多写一个
    字段就多一处与真实实例不一致的假象。
    """

    def __init__(
        self, *, gm: str = "gm", human: tuple[str, ...] = (), ai: tuple[str, ...] = (),
    ) -> None:
        self.gm_uid = gm
        self.players: dict[str, dict[str, Any]] = {
            uid: {"control": {"mode": "human"}} for uid in human
        }
        for uid in ai:
            self.players[uid] = {"control": {"mode": "ai"}}


def test_for_actor_keeps_foreign_rolls_off_the_players_stream() -> None:
    """别人的骰不推进我的流。

    分流不只是标签问题。若哥布林的豁免也消费我的流，我这份熵后面的每一步都会被
    "我打了谁、他掷了几次豁免"挤动——同一份手印，掷出的骰取决于对手做了几次豁免。
    那条流就不再是我的。
    """

    rng = _rng(owner="player:gm")
    assert rng.for_actor("player:gm") is rng
    other = rng.for_actor("enemy:goblin-1")
    assert other is not rng
    assert isinstance(other, CommittedRng), "别人的骰也要可复现，不能退回系统源"

    before = rng.counter
    for _ in range(5):
        other.randint(1, 20)
    assert rng.counter == before, "别人的骰不得消费玩家的流"

    assert rng.randint(1, 20) in range(1, 21)
    assert rng.counter == before + 1


def test_foreign_rolls_do_not_depend_on_the_players_entropy() -> None:
    """别人的骰由种子和 stream 决定，与客户端那份熵无关。

    这是安全性质，不是整洁性质：熵是客户端自己挑的，若别人的豁免也从 ``_key``
    派生，客户端就能挑一份让自己打得中的熵——等于把敌人的运气交回给玩家。
    """

    mine = _rng(entropy=bytes(32), owner="player:gm")
    other = _rng(entropy=bytes.fromhex("11" * 32), owner="player:gm")
    assert [mine.for_actor("enemy:goblin-1").randint(1, 20) for _ in range(8)] == [
        other.for_actor("enemy:goblin-1").randint(1, 20) for _ in range(8)
    ], "换一份熵不该换掉哥布林的豁免"
    # 而主人自己的骰必须跟着熵变——否则熵就是装饰。
    assert [mine.randint(1, 20) for _ in range(8)] != [
        other.randint(1, 20) for _ in range(8)
    ]


def test_for_actor_shares_one_server_stream_per_intent() -> None:
    """同一份提交里，所有别人的骰共用一条服务端流，不是每颗骰新建一条。"""

    rng = _rng(owner="player:gm")
    assert rng.for_actor("enemy:goblin-1") is rng.for_actor("enemy:goblin-2")


def test_stamp_defers_another_humans_die_to_that_human() -> None:
    """标签层与骰层用同一份判据：``rightful_roller``，不按 actor 字符串硬比。

    三类骰必须分开：我的（``gesture``）、另一个人的（``deferred`` + 欠谁）、
    没人该掷的（``server``）。
    """

    table = _Table(gm="gm", human=("alice", "bob"))
    rng = _rng(owner="player:alice")
    provenance = dice_commit.Provenance("gesture", rng.entropy_digest, "player:alice")
    batch = {"events": [
        {"type": "check.resolved", "actor_id": "player:alice", "rolls": [12]},
        {"type": "check.resolved", "actor_id": "player:bob", "rolls": [7]},
        {"type": "check.resolved", "actor_id": "enemy:goblin-1", "rolls": [3]},
        {"type": "resource.changed", "resource": "hp", "target_id": "enemy:goblin-1", "rolls": [8]},
    ]}
    dice_commit.stamp_dice_provenance(batch, provenance, instance=table)

    mine, teammate, enemy, damage = batch["events"]
    assert (mine["entropy_source"], mine["entropy_digest"]) == ("gesture", rng.entropy_digest)
    # 队友的豁免欠的是他自己的手——不是"没有来源"。
    assert (teammate["entropy_source"], teammate["entropy_owner"]) == ("deferred", "player:bob")
    assert teammate["entropy_digest"] is None
    # 敌人由人类 GM 代掷，欠的是 GM 的手。
    assert (enemy["entropy_source"], enemy["entropy_owner"]) == ("deferred", "player:gm")
    # 伤害事件没有 ``actor_id``：那是玩家为自己的动作掷的伤害骰，仍算他的。
    assert damage["entropy_source"] == "gesture"


def test_stamp_marks_seats_nobody_plays_as_server() -> None:
    """AI 托管的席位没有人的手，也不能推给 GM——那不是 GM 的骰。"""

    rng = _rng(owner="player:alice")
    provenance = dice_commit.Provenance("gesture", rng.entropy_digest, "player:alice")
    batch = {"events": [
        {"type": "check.resolved", "actor_id": "player:bob", "rolls": [7]},
        {"type": "check.resolved", "actor_id": "enemy:goblin-1", "rolls": [3]},
    ]}
    # 没有人类 GM 的桌：敌人和 AI 托管的席位都没有可指名的手。
    dice_commit.stamp_dice_provenance(
        batch, provenance, instance=_Table(gm="", human=("alice",), ai=("bob",)),
    )
    assert [event["entropy_source"] for event in batch["events"]] == ["server", "server"]
    assert all("entropy_owner" not in event for event in batch["events"])

    # GM 席位自己也被托管给 AI 时，敌人同样没有可指名的手。
    dice_commit.stamp_dice_provenance(
        batch, provenance, instance=_Table(gm="gm", human=("alice",), ai=("gm", "bob")),
    )
    assert [event["entropy_source"] for event in batch["events"]] == ["server", "server"]


def test_same_seed_entropy_stream_replays_identical_rolls() -> None:
    """R-01 同一份提交重放，逐位相同——这是审计的全部价值。"""

    a = _rng()
    b = _rng()
    first = [a.randint(1, 20) for _ in range(200)]
    assert [b.randint(1, 20) for _ in range(200)] == first
    assert all(value in range(1, 21) for value in first)


def test_different_entropy_yields_different_streams() -> None:
    """R-02 换一手势就换一条流；否则熵只是装饰。"""

    seen: set[tuple[int, ...]] = set()
    for index in range(2000):
        entropy = index.to_bytes(32, "big")
        rng = _rng(entropy=entropy)
        seen.add(tuple(rng.randint(1, 20) for _ in range(8)))
    # 前 8 个值的空间是 2.56e10，2000 个样本碰撞概率极低；真碰撞说明派生退化了。
    assert len(seen) == 2000


def test_stream_isolation_keeps_two_intents_apart() -> None:
    """同熵不同 stream 必须是两条流：同一玩家连按两次不能复现同一批骰。"""

    one = [CommittedRng(seed=SEED, entropy=ENTROPY, stream="run:1:player:u").randint(1, 20) for _ in range(1)]
    other = [CommittedRng(seed=SEED, entropy=ENTROPY, stream="run:2:player:u").randint(1, 20) for _ in range(1)]
    assert one != other


def test_d6_faces_are_uniform_enough() -> None:
    """R-03a 基本面均匀性（卡方 df=5, p=0.001 ⇒ 20.515）。

    注意这条**抓不住取模实现**：块宽 256 位时 2^256 mod 6 的偏差在 10^-77 量级，
    任何样本量都测不出来。真正的取模指纹在下一条（块消费次数）。
    """

    rng = _rng()
    counts = [0] * 6
    for _ in range(60_000):
        counts[rng.randint(1, 6) - 1] += 1
    expected = 60_000 / 6
    statistic = sum((count - expected) ** 2 / expected for count in counts)
    assert statistic < 20.515, counts


def test_reject_sampling_consumes_extra_blocks() -> None:
    """R-03b **取模实现的直接指纹**：区间宽度接近 2^255 时，接受率约 1/2，
    拒绝采样每个可接受值平均消费 ~2 块；取模实现永远恰好 1 块。

    这是本文件里唯一能真正区分两种实现的断言——上一轮的卡方做不到。
    """

    span = (1 << 255) + 3
    rng = CommittedRng(seed=SEED, entropy=ENTROPY, stream=STREAM)
    values = [rng.randint(0, span - 1) for _ in range(200)]
    assert all(0 <= value < span for value in values)
    assert rng.counter > 250, rng.counter
    assert len(set(values)) > 190


def test_state_round_trip_continues_the_same_stream() -> None:
    """R-04b ``getstate``/``setstate`` 必须能续跑：远程子进程靠它。"""

    straight = _rng()
    expected = [straight.randint(1, 20) for _ in range(10)]

    interrupted = _rng()
    head = [interrupted.randint(1, 20) for _ in range(4)]
    state = interrupted.getstate()
    resumed = _rng()
    resumed.setstate(state)
    tail = [resumed.randint(1, 20) for _ in range(6)]
    assert head + tail == expected


def test_state_is_json_compatible_and_versioned() -> None:
    state = _rng().getstate()
    assert state["v"] == 1
    assert isinstance(state["key"], str)
    assert isinstance(state["counter"], int)
    import json

    assert json.loads(json.dumps(state)) == state
    with pytest.raises(ValueError):
        _rng().setstate({"v": 99})
    with pytest.raises(ValueError):
        _rng().setstate({"v": 1, "key": "zz", "counter": 0})
    with pytest.raises(ValueError):
        _rng().setstate({"v": 1, "key": "00", "counter": -1})


def test_stream_uses_no_nondeterministic_input(monkeypatch: pytest.MonkeyPatch) -> None:
    """R-04 stream 里不许有时间戳 / uuid / id()。

    直接打桩成"调了就炸"，比读代码可靠：以后有人往 ``intent_stream`` 里加
    ``time.time()`` 或 ``uuid4()``，这条会立刻红，而不是等到审计时发现重放不一致。
    """

    import time
    import uuid

    def _explode(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("stream 身份只能由确定性输入构成")

    monkeypatch.setattr(time, "time", _explode)
    monkeypatch.setattr(time, "monotonic", _explode)
    monkeypatch.setattr(uuid, "uuid4", _explode)

    instance = _Instance(run_id="run-7f2")
    intent = {"intent_id": "intent-8c1", "actor_id": "player:u_1"}
    assert intent_stream(instance, intent) == STREAM
    assert intent_stream(instance, intent) == intent_stream(instance, intent)


def test_stream_requires_identity() -> None:
    instance = _Instance(run_id="run-7f2")
    assert intent_stream(instance, {"actor_id": "player:u_1"}) == ""
    assert intent_stream(instance, {"intent_id": "i", "actor_id": ""}) == "run-7f2:i:"
    assert intent_stream(_Instance(run_id=""), {"intent_id": "i"}) == ""
    assert intent_stream(instance, "not-a-dict") == ""


@pytest.mark.parametrize(
    "intent",
    [
        {},
        {"entropy": None},
        {"entropy": 12},
        {"entropy": "zz" * 32, "entropy_source": "gesture"},
        {"entropy": "ab" * 8, "entropy_source": "gesture"},
        {"entropy": "ab" * 70, "entropy_source": "gesture"},
        {"entropy": "abc", "entropy_source": "gesture"},
        {"entropy": "ab" * 32, "entropy_source": "manual_attested"},
        {"entropy": "ab" * 32, "entropy_source": 7},
    ],
)
def test_unusable_entropy_degrades_to_server_without_raising(intent: dict) -> None:
    """R-04c 熵坏了不能拒掉整次行动：能救的救，救不了的记 server。"""

    assert parse_intent_entropy(intent) == (None, "server")


def test_usable_entropy_parses_and_defaults_its_source() -> None:
    assert parse_intent_entropy({"entropy": "AB" * 32}) == (bytes.fromhex("ab" * 32), "gesture")
    assert parse_intent_entropy(
        {"entropy": "ab" * 32, "entropy_source": "timing"},
    ) == (bytes.fromhex("ab" * 32), "timing")


def test_stamp_only_touches_dice_events() -> None:
    batch = {
        "events": [
            {"type": "check.resolved", "rolls": [4, 11], "roll_id": "attack:goblin-1:1"},
            {"type": "resource.changed", "rolls": [6]},
            {"type": "dnd2024.combat.player_joined", "roll": 13},
            {"type": "intent.submitted"},
            {"type": "combat.started", "initiative": ["player:gm"]},
        ],
    }
    stamp_dice_provenance(
        batch, Provenance("gesture", "d" * 64, "player:gm"),
        instance=_Table(gm="gm", human=("gm",)),
    )
    sources = [event.get("entropy_source") for event in batch["events"]]
    # 三种"带骰"的既有写法都要覆盖：rolls / roll / roll_id。
    assert sources == ["gesture", "gesture", "gesture", None, None]
    assert batch["events"][0]["entropy_digest"] == "d" * 64
    assert batch["events"][3] == {"type": "intent.submitted"}


def test_stamp_is_idempotent_and_overwrites() -> None:
    batch = {"events": [{"type": "check.resolved", "rolls": [3]}]}
    stamp_dice_provenance(batch, Provenance("gesture", "a" * 64))
    stamp_dice_provenance(batch, SERVER_PROVENANCE)
    assert list(batch["events"][0])[-2:] == ["entropy_source", "entropy_digest"]
    assert batch["events"][0]["entropy_source"] == "server"
    assert batch["events"][0]["entropy_digest"] is None


def test_run_seed_is_stable_and_persisted() -> None:
    instance = _Instance(run_id="run-7f2")
    first = run_seed(instance)
    assert len(first) == 32
    assert run_seed(instance) == first
    state = instance.modules["ruleset_runtime"]["state"]
    assert state["dice"]["seed"] == first.hex()


def test_run_seed_replaces_a_corrupt_value() -> None:
    instance = _Instance(run_id="run-7f2")
    instance.modules["ruleset_runtime"]["state"]["dice"] = {"seed": "not-a-seed"}
    seed = run_seed(instance)
    assert len(seed) == 32
    assert instance.modules["ruleset_runtime"]["state"]["dice"]["seed"] == seed.hex()


def test_intent_rng_falls_back_and_labels_the_fallback() -> None:
    instance = _Instance(run_id="run-7f2")
    calls: list[int] = []

    def factory() -> Any:
        calls.append(1)
        return "server-rng"

    intent = {"intent_id": "intent-8c1", "actor_id": "player:u_1"}
    rng, provenance = intent_rng(instance, intent, factory)
    assert rng == "server-rng"
    assert (provenance.source, provenance.digest) == ("server", None)
    # 手没参与，但身份仍在：提交者自己的骰是 server，别人的骰是 deferred。
    assert provenance.owner == "player:u_1"
    assert calls == [1]
    # 没有熵时不能顺手把种子写进存档：那一轮根本没有用到它。
    assert "dice" not in instance.modules["ruleset_runtime"]["state"]


def test_intent_rng_builds_a_committed_stream() -> None:
    instance = _Instance(run_id="run-7f2")
    intent = {"intent_id": "intent-8c1", "actor_id": "player:u_1", "entropy": "ab" * 32}

    def factory() -> Any:
        raise AssertionError("有熵的时候不该碰服务端源")

    rng, provenance = intent_rng(instance, intent, factory)
    assert isinstance(rng, CommittedRng)
    assert provenance.source == "gesture"
    assert provenance.digest == rng.entropy_digest
    assert rng.randint(1, 6) in range(1, 7)


def test_constructor_rejects_empty_parts() -> None:
    with pytest.raises(ValueError):
        CommittedRng(seed=b"", entropy=ENTROPY, stream=STREAM)
    with pytest.raises(ValueError):
        CommittedRng(seed=SEED, entropy=b"", stream=STREAM)
    with pytest.raises(ValueError):
        CommittedRng(seed=SEED, entropy=ENTROPY, stream="")
    with pytest.raises(ValueError):
        _rng().randint(5, 4)


class _Instance:
    """最小实例：``intent_stream``/``run_seed`` 只读 ``run_id`` 与 ruleset 槽。"""

    def __init__(self, *, run_id: str) -> None:
        from src.engine.modules import ruleset_runtime

        self.run_id = run_id
        slot = ruleset_runtime.fresh()
        slot["binding"] = {"id": "core:dnd2024"}
        self.modules: dict[str, Any] = {ruleset_runtime.MODULE_NAME: slot}


def test_module_declares_its_dice_sources() -> None:
    assert dice_commit.DICE_SOURCE_SERVER == "server"
    assert dice_commit.CLIENT_DICE_SOURCES == {"gesture", "timing"}
