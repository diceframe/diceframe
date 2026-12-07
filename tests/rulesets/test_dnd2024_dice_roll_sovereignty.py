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

from test_dnd2024_combat import _instance, _start

ENTROPY_HEX = "9f3a" * 16


def _dice_events(batch: Any) -> list[dict[str, Any]]:
    assert isinstance(batch, dict), batch
    return [
        event for event in batch.get("events") or []
        if isinstance(event, dict)
        and any(key in event for key in dice_commit._DICE_EVENT_KEYS)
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
) -> Any:
    return await execute_intent_transaction(
        instance,
        runtime,
        intent,
        effective_requester="gm",
        requester_is_gm=True,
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


def _combat_ready() -> tuple[Any, Any]:
    """An active encounter where the player acts first (``_start`` rolls 20 vs 1)."""

    engine, instance = _instance()
    _start(engine, instance)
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
async def test_rejected_intent_never_touches_the_seed() -> None:
    """R-07 校验失败发生在造流之前：不写种子、不产生摘要。"""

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
            assert event["entropy_source"] == "server"
            assert event["entropy_digest"] is None


@pytest.mark.asyncio
async def test_other_actors_dice_inside_a_player_action_share_its_stream() -> None:
    """R-08b 记录一处已知缺口：玩家动作触发的敌方豁免仍来自玩家那条流。

    ``entropy_source`` 回答的是"这条流从哪来"，不是"谁掷的"。按 actor 分流需要引擎级
    actor→rng 接缝（46 处 ``rng.randint`` 都没有 actor 上下文），不在本 PR 范围。
    这条用例存在的意义是：**后人若真的实现了按 actor 分流，它会红**，从而必须回来
    改文档，而不是让"敌方骰恒为 server"这句话永远停留在任务书里。
    """

    engine, instance = _instance(wizard=True)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"].append(
        "spell:thunderwave",
    )
    _start(engine, instance)
    runtime = Dnd2024Runtime()

    intent = {
        "intent_id": "cast-1", "type": "cast_spell",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:thunderwave",
        "slot_level": 1, "targets": ["enemy:goblin-1"],
        "entropy": ENTROPY_HEX, "entropy_source": "gesture",
    }
    outcome = await _submit(instance, runtime, intent, rng_factory=server_rng)
    assert outcome.ok, outcome.error

    dice = _dice_events(outcome.result["resolved_event_batches"][0])
    saves = [
        event for event in dice
        if event.get("kind") == "saving_throw"
        and str(event.get("actor_id") or "").startswith("enemy:")
    ]
    assert saves, dice
    assert {event["entropy_source"] for event in saves} == {"gesture"}
    assert {event["entropy_digest"] for event in saves} == {
        hashlib.sha256(bytes.fromhex(ENTROPY_HEX)).hexdigest()
    }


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
