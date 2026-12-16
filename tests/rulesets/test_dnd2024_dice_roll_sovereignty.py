"""R1 承担的端到端口径：玩家的熵真的走上了骰子，自动段真的没沾到。

这一层的断言必须落在**事件流**上，不落在视图字段：视图给的是基础值，改错了也照样绿。
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from src.engine import dice_commit
from src.engine.dice_rng import server_rng
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services.ruleset_gameplay import _automatic_segment
from src.webui.services.ruleset_transactions import execute_intent_transaction

from test_dnd2024_combat import _character, _goblin, _instance, _start

ENTROPY_HEX = "9f3a" * 16

#: 故意**不** import ``dice_commit._DICE_EVENT_KEYS``：用被测实现的常量去筛选被测
#: 实现写下的字段，等于让"漏掉某个事件形态"在两侧同时静默。先攻骰
#: （``dnd2024.combat.started`` 的 ``initiative_rolls``）就是这么被漏掉的。
DICE_EVENT_KEYS = ("roll_id", "rolls", "roll", "initiative_rolls")


def _dice_events(batch: Any) -> list[dict[str, Any]]:
    assert isinstance(batch, dict), batch
    return [
        event for event in batch.get("events") or []
        if isinstance(event, dict)
        and any(key in event for key in DICE_EVENT_KEYS)
    ]


def _active(instance: Any) -> bool:
    combat = ruleset_runtime.read_state(instance).get("combat") or {}
    return str(combat.get("status") or "") == "active"


async def _no_preflight() -> None:
    return None


async def _no_save(instance: Any) -> None:
    return None


async def _submit(
    instance: Any,
    runtime: Any,
    intent: dict[str, Any],
    *,
    rng_factory: Any,
    ladder: bool = True,
    requester: str = "gm",
    requester_is_gm: bool = True,
) -> Any:
    return await execute_intent_transaction(
        instance,
        runtime,
        intent,
        effective_requester=requester,
        requester_is_gm=requester_is_gm,
        preflight=_no_preflight,
        bind_grid_start=lambda *_args, **_kwargs: None,
        project_public_batch=lambda *_args, **_kwargs: None,
        automatic_segment=_automatic_segment if ladder else (
            lambda *_args, **_kwargs: ([], [])
        ),
        save_instance=_no_save,
        rng_factory=rng_factory,
        is_combat_active=_active,
    )


def _combat_ready(
    *, gm_uid: str = "gm", enemy_hp: int = 200,
) -> tuple[Any, Any]:
    """An active encounter where the player acts first (``_start`` rolls 20 vs 1).

    ``gm_uid`` 默认指向 ``gm`` 这个席位本身（单人测试局的旧形态）。传一个**不是席位**
    的 uid 就得到"人类玩家 + 不带卡的人类 GM"这种真实桌形：GM 在桌边，但没有角色。

    ``enemy_hp`` 默认把开局那个 goblin 垫厚。它只有 18 点血，而本文件的玩家拿巨剑：
    一次暴击（4d6+3）就能把它打空，战斗当场"胜利结束"，后面每一步 intent 都变成
    ``combat is not active``。扔的是 ``SystemRandom``（真随机，见 ``server_rng``），
    所以这不是偶发的环境问题，而是用例本身有约百分之几的几率因为**打死了靶子**而红。
    这几条用例测的是骰流归属与事务语义，不测关卡难度；靶子留着一口气才测得到。
    """

    engine, instance = _instance()
    _start(engine, instance)
    # 同上：这几条用例要的是"玩家回合还开着"，不是"这一击能不能致命"。
    goblin = ruleset_runtime.state(instance)["combat"]["enemies"].get("goblin-1")
    if isinstance(goblin, dict):
        goblin["hp"] = enemy_hp
        goblin["max_hp"] = enemy_hp
    # 开局那一下（``combat.start``）要求 ``submitted_by == gm_uid``，所以身份在开局后
    # 才改。这里换的是"谁是 GM"，不是"谁在打"。
    instance.gm_uid = gm_uid
    return instance, Dnd2024Runtime()


def _attack(intent_id: str, *, entropy: str | None = ENTROPY_HEX) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": intent_id, "type": "attack", "expected_version": 0,
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:goblin-1", "weapon_ref": "item:greatsword",
    }
    if entropy is not None:
        intent["entropy"] = entropy
        intent["entropy_source"] = "gesture"
    return intent


def _version(instance: Any) -> int:
    return int(ruleset_runtime.read_state(instance).get("version", 0) or 0)


@pytest.mark.asyncio
async def test_player_attack_carries_its_entropy_into_the_events() -> None:
    """R-05 带手势熵的攻击：每一颗骰都标 gesture，摘要等于提交的熵的 sha256。"""

    instance, runtime = _combat_ready()
    intent = _attack("attack-1")
    intent["expected_version"] = _version(instance)

    outcome = await _submit(instance, runtime, intent, rng_factory=server_rng)
    assert outcome.ok, outcome.error

    batch = outcome.result["resolved_event_batches"][0]
    dice = _dice_events(batch)
    assert dice, batch
    digest = hashlib.sha256(bytes.fromhex(ENTROPY_HEX)).hexdigest()
    assert {event["entropy_source"] for event in dice} == {"gesture"}
    assert {event["entropy_digest"] for event in dice} == {digest}
    assert any(event.get("type") == "check.resolved" for event in dice)


@pytest.mark.asyncio
async def test_same_intent_id_replays_the_same_dice() -> None:
    """R-06 同 intent_id 重试（换了一份熵）必须重放，不能重掷。

    重试指的是客户端没收到响应、把**同一个请求**再发一次：``expected_version``
    不变，但手势熵会重新采样。批次身份若含熵，这里就会变成 ``INTENT_ID_CONFLICT``，
    而不是按设计重放。
    """

    instance, runtime = _combat_ready()
    expected = _version(instance)
    first_intent = _attack("attack-1")
    first_intent["expected_version"] = expected
    first = await _submit(instance, runtime, first_intent, rng_factory=server_rng)
    assert first.ok, first.error

    second_intent = _attack("attack-1", entropy="cd" * 32)
    second_intent["expected_version"] = expected
    second = await _submit(instance, runtime, second_intent, rng_factory=server_rng)

    assert second.ok, second.error
    assert second.replayed is True
    assert second.applied is False
    assert second.result["resolved_event_batches"] == first.result["resolved_event_batches"]


@pytest.mark.asyncio
async def test_rejected_intent_never_persists_a_seed() -> None:
    """R-07 被拒的 intent 不会把种子带进存档。

    口径要说准：``intent_rng`` 在 ``resolve_intent`` **之前**调用，所以这一掷的种子
    已经在事务的 staged 副本里生成过。它没落盘，是因为这次事务根本没 publish——
    不是"校验发生在造流之前"。这条用例钉的是结果（存档里没有 ``dice``），
    不是那个容易写错的假设。
    """

    instance, runtime = _combat_ready()
    intent = _attack("attack-bad")
    intent["expected_version"] = _version(instance)
    intent.pop("target_id")

    outcome = await _submit(instance, runtime, intent, rng_factory=server_rng)

    assert outcome.ok is False
    assert "dice" not in ruleset_runtime.read_state(instance)


@pytest.mark.asyncio
async def test_automatic_segment_never_uses_the_player_stream() -> None:
    """R-08 自动段的骰恒为 server，且阶梯拿到的绝不是玩家那条流。

    玩家攻击之后回合还没结束（还剩附赠动作），所以要先 ``end_turn`` 才轮到哥布林。
    两种来源必须在**同一次调用**里同时出现，否则"没有串流"只是没比较过。
    """

    instance, runtime = _combat_ready()
    # Pin the run seed: the player's entropy is fixed, but the stream also keys
    # on a fresh random run seed. A lucky critical could drop the 18 hp goblin
    # and end the fight before its turn, leaving nothing for the ladder to run.
    ruleset_runtime.state(instance).setdefault("dice", {})["seed"] = "0" * 64
    handed_out: list[Any] = []

    def factory() -> Any:
        rng = server_rng()
        handed_out.append(rng)
        return rng

    attack = _attack("attack-1")
    attack["expected_version"] = _version(instance)
    first = await _submit(instance, runtime, attack, rng_factory=factory)
    assert first.ok, first.error
    player_dice = _dice_events(first.result["resolved_event_batches"][0])
    assert {event["entropy_source"] for event in player_dice} == {"gesture"}

    handed_out.clear()
    end_turn = {
        "intent_id": "end-1", "type": "end_turn",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "entropy": "cd" * 32, "entropy_source": "gesture",
    }
    second = await _submit(instance, runtime, end_turn, rng_factory=factory)
    assert second.ok, second.error

    automatic = second.result.get("automatic_event_batches") or []
    assert automatic, "哥布林这一回合应该由阶梯走完"
    assert handed_out, "阶梯必须新起一个服务端源"
    assert not any(isinstance(rng, dice_commit.CommittedRng) for rng in handed_out)
    for batch in automatic:
        for event in _dice_events(batch):
            # 自动段没有客户端的熵：可能是 ``server``（没人该掷），也可能是
            # ``deferred``（这一骰本该由某个人的手掷，但那个人没有被问）。
            # 都不带手印——这才是这条用例要守的东西。
            assert event["entropy_source"] in {"server", "deferred"}, event
            assert event["entropy_digest"] is None, event


@pytest.mark.asyncio
async def test_other_actors_dice_never_ride_the_players_stream() -> None:
    """敌人的豁免是他的骰，不是你的。

    你放雷鸣波，哥布林掷豁免——那一掷在规则里是 DM 的。R1 的承诺是"玩家的骰属于
    玩家"，不是"玩家参与的每一步都属于玩家"；同一条流掷两边，等于把敌人的运气记在
    玩家账上。而且玩家换一份手势熵就换一条流，那条流不该连带决定敌人的豁免。

    上一版这条用例断言的是 ``{"gesture"}``，把缺口写成了正确行为。反向注入（把
    ``dice_for`` 改成恒返回自己）会让它红。
    """

    engine, instance = _instance(wizard=True)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"].append(
        "spell:thunderwave",
    )
    _start(engine, instance)
    # 人类玩家 ``gm`` + 不带卡的人类 GM ``narrator``：桌子上的第二种真实形态。
    # 开局要求 ``submitted_by == gm_uid``，所以身份在开局之后才换。
    instance.gm_uid = "narrator"
    runtime = Dnd2024Runtime()

    intent = {
        "intent_id": "cast-1", "type": "cast_spell",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:thunderwave",
        "slot_level": 1, "targets": ["enemy:goblin-1"],
        "entropy": ENTROPY_HEX, "entropy_source": "gesture",
    }
    outcome = await _submit(
        instance, runtime, intent, rng_factory=server_rng,
        requester="gm", requester_is_gm=False,
    )
    assert outcome.ok, outcome.error

    dice = _dice_events(outcome.result["resolved_event_batches"][0])
    saves = [
        event for event in dice
        if event.get("kind") == "saving_throw"
        and str(event.get("actor_id") or "").startswith("enemy:")
    ]
    assert saves, dice
    for event in saves:
        # 哥布林由 GM 代掷，于是这颗 d20 欠的是 GM 的手——不是"没有来源"。
        assert event["entropy_source"] == "deferred", event
        assert event["entropy_owner"] == "player:narrator", event
        assert event["entropy_digest"] is None, event

    # 同一条不变量，换个说法：带 ``gesture`` / ``timing`` 的骰事件，``actor_id`` 只能是
    # 提交 intent 的那个人；带 ``deferred`` 的必须指名另一个人的手。
    # 伤害事件（``resource.changed``）没有 ``actor_id``，它的 ``target_id`` 是挨打的
    # 人而不是掷骰的人，不能拿来做判据。
    for event in dice:
        source = event.get("entropy_source")
        actor_id = event.get("actor_id")
        if source in {"gesture", "timing"} and isinstance(actor_id, str) and actor_id:
            assert actor_id == intent["actor_id"], event
        if source == "deferred":
            assert event["entropy_owner"] == "player:narrator", event


@pytest.mark.asyncio
async def test_dice_outside_the_blasts_owner_go_to_the_person_who_runs_them() -> None:
    """被波及的第三方，骰子归管它的那个人，不归施法者。

    只按 ``enemy:`` 前缀排除是不够的：同伴、召唤物、中立 NPC 都会在玩家的施法里
    掷骰。判据是"这个 actor 由谁掷"，不是"他站在哪一边"。
    """

    engine, instance = _instance(wizard=True)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"].append(
        "spell:thunderwave",
    )
    _start(engine, instance)
    instance.gm_uid = "narrator"
    runtime = Dnd2024Runtime()

    intent = {
        "intent_id": "cast-2", "type": "cast_spell",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:thunderwave",
        "slot_level": 1, "targets": [],
        "entropy": ENTROPY_HEX, "entropy_source": "gesture",
    }
    outcome = await _submit(
        instance, runtime, intent, rng_factory=server_rng,
        requester="gm", requester_is_gm=False,
    )
    assert outcome.ok, outcome.error

    dice = _dice_events(outcome.result["resolved_event_batches"][0])
    foreign = [
        event for event in dice
        if event.get("kind") == "saving_throw"
        and event.get("actor_id") != intent["actor_id"]
    ]
    assert foreign, dice
    for event in foreign:
        assert (event["entropy_source"], event["entropy_owner"]) == (
            "deferred", "player:narrator",
        ), event

    # 没有人类 GM 的桌：同样的骰没有可指名的人，只能是 server。
    engine, solo = _instance(wizard=True)
    solo.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"][
        "prepared_spell_refs"
    ].append("spell:thunderwave")
    _start(engine, solo)
    solo.gm_uid = ""
    solo_intent = dict(intent, expected_version=_version(solo))
    solo_outcome = await _submit(
        solo, Dnd2024Runtime(), solo_intent, rng_factory=server_rng,
        requester="gm", requester_is_gm=False,
    )
    assert solo_outcome.ok, solo_outcome.error
    solo_dice = _dice_events(solo_outcome.result["resolved_event_batches"][0])
    assert {
        event["entropy_source"] for event in solo_dice
        if event.get("kind") == "saving_throw" and event.get("actor_id") != "player:gm"
    } == {"server"}


@pytest.mark.asyncio
async def test_initiative_dice_carry_their_source() -> None:
    """先攻是整个战役里掷得最多的一颗骰，而 ``dnd2024.combat.started`` 只带
    ``initiative_rolls``——没有 ``roll_id``/``rolls``/``roll``。

    第一版的事件判据漏了这个形态，于是"每一颗骰都能回答它从哪来"在开局那一刻
    就是假的。这条用例存在的意义是：判据再被收窄回去，它会红。
    """

    engine, instance = _instance()
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_goblin()],
        "entropy": ENTROPY_HEX, "entropy_source": "gesture",
    }

    outcome = await _submit(instance, Dnd2024Runtime(), intent, rng_factory=server_rng)
    assert outcome.ok, outcome.error

    events = outcome.result["resolved_event_batches"][0]["events"]
    started = [event for event in events if event.get("type") == "dnd2024.combat.started"]
    assert started, events
    assert started[0]["initiative_rolls"], started[0]
    assert started[0]["entropy_source"] == "gesture"
    assert started[0]["entropy_digest"] == hashlib.sha256(
        bytes.fromhex(ENTROPY_HEX),
    ).hexdigest()


@pytest.mark.asyncio
async def test_stamping_asks_the_ledger_not_the_runtime_marker() -> None:
    """已落账的批次不能再盖章——判据是账本，不是 runtime 的 ``replayed`` 标记。

    远程 ruleset runtime 命中 probe 收据后只回子进程算出的原始批次：那时既没有
    ``replayed`` 键，也没有来源字段。若据此重新盖章，``apply_event_batch`` 会发现
    同一个 ``batch_id`` 的内容变了，一次正常的网络重试变成 ``INTENT_REJECTED``。
    """

    instance, runtime = _combat_ready()
    intent = _attack("attack-1")
    intent["expected_version"] = _version(instance)
    outcome = await _submit(instance, runtime, intent, rng_factory=server_rng)
    assert outcome.ok, outcome.error

    committed = outcome.result["resolved_event_batches"][0]
    assert dice_commit.is_batch_recorded(instance, committed) is True
    assert dice_commit.is_batch_recorded(
        instance, {**committed, "batch_id": "batch_not_committed_yet"},
    ) is False


@pytest.mark.asyncio
async def test_seed_never_reaches_the_view() -> None:
    """R-09 种子只服务地存在：视图与意图结果里都不能出现它。"""

    instance, runtime = _combat_ready()
    intent = _attack("attack-1")
    intent["expected_version"] = _version(instance)
    outcome = await _submit(instance, runtime, intent, rng_factory=server_rng)
    assert outcome.ok, outcome.error

    seed = ruleset_runtime.read_state(instance)["dice"]["seed"]
    assert len(seed) == 64
    view = runtime.gameplay_view(instance, "gm", True)
    assert seed not in repr(view)
    assert "dice" not in view


@pytest.mark.asyncio
async def test_a_human_joining_midfight_is_owed_their_initiative_die() -> None:
    """中途加入的人类：那颗先攻骰是服务端替他掷的，欠的是他的手。

    ``on_player_join`` 绕开四个 apply 边界（引擎自己 apply），所以它的标签只能写在
    事件构造处。这里走的是真实入口，确认那条路径用的是同一套判据而不是写死的
    ``server``——多人类桌上"没有提交过 intent"不等于"没有人该掷"。
    """

    engine, instance = _instance()
    _start(engine, instance)
    sheet = _character(Dnd2024Runtime(), "stalwart_guardian", "Bob")
    instance.players["bob"] = {"character_name": "Bob", "character_sheet": sheet}

    joined = engine.add_player_to_active_combat(instance, "bob")
    assert joined["ok"] is True and joined["changed"] is True

    event = next(
        event
        for batch in ruleset_runtime.event_ledger(instance)
        for event in batch.get("events") or []
        if event.get("type") == "dnd2024.combat.player_joined"
    )
    assert event["entropy_source"] == "deferred", event
    assert event["entropy_owner"] == "player:bob", event
    assert event["entropy_digest"] is None

    # 同一个席位移交给 AI 之后，这颗骰就没有可指名的手了。
    engine2, second = _instance()
    _start(engine2, second)
    second.players["carol"] = {
        "character_name": "Carol",
        "character_sheet": _character(Dnd2024Runtime(), "stalwart_guardian", "Carol"),
        "control": {"mode": "ai"},
    }
    assert engine2.add_player_to_active_combat(second, "carol")["changed"] is True
    hosted = next(
        event
        for batch in ruleset_runtime.event_ledger(second)
        for event in batch.get("events") or []
        if event.get("type") == "dnd2024.combat.player_joined"
    )
    assert hosted["entropy_source"] == "server", hosted
    assert "entropy_owner" not in hosted
