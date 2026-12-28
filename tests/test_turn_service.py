from __future__ import annotations

from src.engine.modules import game_config

from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.commands.round_processor import CheckModelNotConfigured, RoundNotProcessed
from src.engine.game_instance import GameState
from src.engine.modules import economy_state
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.services.turns import (
    TurnDependencies,
    advance_round,
    resolve_luck_and_continue,
    submit_action,
)
from src.engine.modules import round_presentation


class FakeInstance:
    def __init__(self) -> None:
        self.modules = {}  # Missing session_stats slot has a documented fresh default.
        self.players = {
            "gm": {"user_id": "gm", "character_name": "守密人"},
            "p2": {"user_id": "p2", "character_name": "调查员"},
        }
        self.gm_uid = "gm"
        self.state = GameState.ACTIVE_ACTION
        self.round_number = 1
        self.action_queue: list[dict] = []
        self.run_id = "run-test"
        round_presentation.replace_quick_actions(self, ["观察"])
        round_presentation.replace_last_state_update(self, {"scene": "门厅"})
        game_config.replace_solo_mode(self, False)
        self.dead: set[str] = set()
        self.pending_luck: list[dict] = []
        self.pending_dice = False
        self.try_advance_result = False
        self.advance_result = False
        self.accept_actions = True
        self.should_advance_result = True
        # 默认不翻转状态：旧测试只关心流程分支。翻转语义的测试显式打开，
        # 模拟真实 _do_advance_locked 进入判定阶段的行为。
        self.flip_state_on_advance = False
        self.added: list[tuple[str, str, dict]] = []
        self.aborts = 0

    @property
    def economy(self) -> dict:
        return economy_state.state(self)

    def is_dead(self, uid: str) -> bool:
        return uid in self.dead

    async def start_round(self) -> None:
        self.state = GameState.ACTIVE_ACTION

    async def resume(self) -> None:
        self.state = GameState.ACTIVE_ACTION

    async def add_action(self, uid: str, text: str, *_args, **kwargs) -> None:
        action = {"user_id": uid, "text": text, **kwargs}
        self.action_queue.append(action)
        self.added.append((uid, text, kwargs))

    async def try_advance(self) -> bool:
        if self.try_advance_result and self.flip_state_on_advance:
            self.state = GameState.ACTIVE_JUDGMENT
        return self.try_advance_result

    async def advance_round(self) -> bool:
        if self.advance_result and self.flip_state_on_advance:
            self.state = GameState.ACTIVE_JUDGMENT
        return self.advance_result

    async def abort_round_processing(self) -> bool:
        """镜像 GameInstance.abort_round_processing 的服务层契约。"""
        self.aborts += 1
        if self.state == GameState.ACTIVE_JUDGMENT:
            self.state = GameState.ACTIVE_ACTION
            return True
        return False

    def round_processing_in_flight(self) -> bool:
        """镜像 GameInstance：替身默认没有在飞处理（抢占路径需显式模拟）。"""
        return False

    def pending_luck_checks(self) -> list[dict]:
        return list(self.pending_luck)

    round_checks_prepared = False

    def multiplayer_status(self) -> dict:
        acted = {action.get("user_id") for action in self.action_queue}
        waiting = [player for uid, player in self.players.items() if uid not in acted]
        return {"waiting_players": waiting, "player_count": 2, "max_players": 6}

    def can_accept_actions(self) -> bool:
        return self.accept_actions

    def has_pending_dice(self) -> bool:
        return self.pending_dice

    def should_advance(self) -> bool:
        return self.should_advance_result


class FakeRegistry:
    def __init__(self, instance: FakeInstance | None) -> None:
        self.instance = instance
        self.saved = 0

    def get(self, _key):
        return self.instance

    async def save(self, _instance) -> None:
        self.saved += 1


class FakeHandler:
    def __init__(self, instance: FakeInstance | None) -> None:
        self.instance = instance
        self.processed = 0
        self.luck_after_prepare: list[dict] = []

    def prepare_round_checks(self, instance: FakeInstance) -> None:
        instance.pending_luck = list(self.luck_after_prepare)

    async def process_round(self, _instance, **_kwargs):
        self.processed += 1
        return "叙事完成", None


class FakeApi:
    def __init__(self, instance: FakeInstance | None = None) -> None:
        self._reg = FakeRegistry(instance)
        self._handler = FakeHandler(instance)
        self.check_request: dict | None = None
        self.pending_dice_result: dict = {"ok": True, "roll": {"value": 17}}
        self.roll_result: dict = {"ok": True, "value": 13}
        self.luck_result: dict = {"ok": True, "ready_to_resolve": False}
        self.declined_result: dict = {"declined_luck_decisions": []}
        self.auto_reward_settings: tuple[bool, int] = (True, 50)
        self.resolved_rewards: list[tuple[str, str, str]] = []
        self.dependencies = TurnDependencies(
            get_instance=self._reg.get,
            parse_game_key=self._parse_key,
            ruleset_registry=RulesetRuntimeRegistry(),
            load_rule_for_game=lambda _instance: None,
            prepare_round_checks_ai=None,
            prepare_round_checks=self._handler.prepare_round_checks,
            resolve_pending_dice=self.resolve_pending_dice_for_game,
            roll_for_game=self.roll_for_game,
            save_instance=self._reg.save,
            process_round=self._handler.process_round,
            resolve_luck_decision=self.resolve_luck_decision,
            decline_pending_luck=self.decline_pending_luck,
            economy_auto_reward_settings=lambda _instance: self.auto_reward_settings,
            resolve_reward=self.resolve_reward,
        )

    async def resolve_reward(self, game_key: str, payment_id: str, session_uid: str) -> dict:
        self.resolved_rewards.append((game_key, payment_id, session_uid))
        return {"ok": True}

    @staticmethod
    def _parse_key(_key: str):
        return ("web", "room", "bot")

    def check_request_for_action(self, *_args):
        return self.check_request

    async def resolve_pending_dice_for_game(self, *_args, **_kwargs):
        return self.pending_dice_result

    def roll_for_game(self, _game_key: str):
        return self.roll_result

    async def resolve_luck_decision(self, *_args):
        return self.luck_result

    async def decline_pending_luck(self, *_args):
        return self.declined_result


@pytest.mark.asyncio
async def test_submit_action_rejects_invalid_actor_and_busy_round() -> None:
    missing_api = FakeApi(None)
    missing = await submit_action(
        missing_api.dependencies, "game", "gm", "行动",
    )
    assert missing == {
        "payload": {"error": "游戏不存在，请刷新页面重新开始", "error_code": "game_not_found"},
        "status": 404,
    }

    instance = FakeInstance()
    api = FakeApi(instance)
    stranger = await submit_action(api.dependencies, "game", "other", "行动")
    assert stranger["status"] == 403

    instance.dead.add("gm")
    dead = await submit_action(api.dependencies, "game", "gm", "行动")
    assert dead["status"] == 403

    instance.dead.clear()
    instance.state = GameState.ACTIVE_JUDGMENT
    busy = await submit_action(api.dependencies, "game", "gm", "行动")
    assert busy["status"] == 409
    assert busy["payload"]["phase"] == "processing"


@pytest.mark.asyncio
async def test_pending_economy_blocks_next_round_before_recording_action() -> None:
    instance = FakeInstance()
    api = FakeApi(instance)
    proposal = {
        "id": "eco-pending",
        "run_id": instance.run_id,
        "status": "pending",
        "kind": "payment",
        "payer_uid": "gm",
        "visibility": "private",
    }
    economy_state.state(instance)["proposals"].append(proposal)

    blocked = await submit_action(api.dependencies, "game", "gm", "继续赶路")

    assert blocked["status"] == 409
    assert blocked["payload"]["error_code"] == "ECONOMY_DECISION_PENDING"
    assert blocked["payload"]["pending_count"] == 1
    assert instance.added == []

    proposal["status"] = "declined"
    continued = await submit_action(api.dependencies, "game", "gm", "继续赶路")
    assert continued["status"] == 200
    assert instance.added


@pytest.mark.asyncio
async def test_personal_purchase_can_remain_pending_without_blocking_other_player() -> None:
    instance = FakeInstance()
    api = FakeApi(instance)
    purchase = {
        "id": "purchase-pending",
        "run_id": instance.run_id,
        "status": "pending",
        "kind": "purchase",
        "approval_policy": "payer",
        "payer_uid": "gm",
        "recipient_uid": "gm",
        "rewards": [{"name": "药水", "category": "consumable"}],
        "contributors": [],
        "visibility": "private",
    }
    economy_state.state(instance)["proposals"].append(purchase)

    result = await submit_action(api.dependencies, "game", "p2", "调查房门")

    assert result["status"] == 200
    assert instance.added and instance.added[0][0] == "p2"
    assert purchase["status"] == "pending"


@pytest.mark.asyncio
async def test_submit_action_records_natural_language_without_player_dice_gate() -> None:
    instance = FakeInstance()
    api = FakeApi(instance)
    api.check_request = {"label": "潜行检定", "dice_system": "d100"}  # 旧启发式不再参与提交主链

    pending = await submit_action(
        api.dependencies, "game", "gm", "悄悄前进",
    )
    assert pending["payload"]["phase"] == "done"
    assert pending["payload"]["advanced"] is False
    assert "dice_pending" not in instance.action_queue[0]
    assert "调查员" in pending["payload"]["narration"]


@pytest.mark.asyncio
async def test_submit_action_pauses_for_luck_or_processes_round() -> None:
    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    api._handler.luck_after_prepare = [{"check_id": "luck-1"}]

    pending = await submit_action(api.dependencies, "game", "gm", "调查石门")
    assert pending["payload"]["phase"] == "luck"
    assert api._reg.saved == 1
    assert api._handler.processed == 0

    api._handler.luck_after_prepare = []
    completed = await submit_action(api.dependencies, "game", "p2", "观察门缝")
    assert completed["payload"]["advanced"] is True
    assert completed["payload"]["narration"] == "叙事完成"
    assert completed["payload"]["recap"] == {"scene": "门厅"}


@pytest.mark.asyncio
async def test_luck_decision_maps_errors_and_continues_when_ready() -> None:
    instance = FakeInstance()
    api = FakeApi(instance)
    api.luck_result = {"ok": False, "code": "LUCK_ALREADY_RESOLVED", "error": "done"}
    conflict = await resolve_luck_and_continue(
        api.dependencies, "game", "check", "gm", True,
    )
    assert conflict["status"] == 409

    api.luck_result = {"ok": True, "round_already_resolved": True}
    already = await resolve_luck_and_continue(
        api.dependencies, "game", "check", "gm", True,
    )
    assert already["payload"]["advanced"] is True

    api.luck_result = {"ok": True, "ready_to_resolve": True, "check_result": {"verdict": "成功"}}
    completed = await resolve_luck_and_continue(
        api.dependencies, "game", "check", "gm", True,
    )
    assert completed["payload"]["phase"] == "done"
    assert completed["payload"]["narration"] == "叙事完成"
    assert api._handler.processed == 1


@pytest.mark.asyncio
async def test_advance_round_enforces_gm_and_pending_dice() -> None:
    instance = FakeInstance()
    api = FakeApi(instance)
    denied = await advance_round(api.dependencies, "game", "p2")
    assert denied["status"] == 403

    instance.pending_dice = True
    blocked = await advance_round(api.dependencies, "game", "gm")
    assert blocked["payload"]["ok"] is False
    assert "等待掷骰" in blocked["payload"]["narration"]

    api.pending_dice_result = {"ok": True, "resolved": [{"user_id": "gm", "value": 17}]}
    instance.advance_result = True
    forced = await advance_round(api.dependencies, "game", "gm", force=True)
    assert forced["payload"]["ok"] is True
    assert forced["payload"]["auto_rolls"] == [{"user_id": "gm", "value": 17}]


@pytest.mark.asyncio
async def test_force_advance_recovers_judgment_and_declines_luck() -> None:
    instance = FakeInstance()
    instance.state = GameState.ACTIVE_JUDGMENT
    instance.action_queue = [{"user_id": "gm", "text": "行动"}]
    api = FakeApi(instance)
    api._handler.luck_after_prepare = [{"check_id": "luck-1"}]
    api.declined_result = {"declined_luck_decisions": [{"check_id": "luck-1"}]}

    blocked = await advance_round(api.dependencies, "game", "gm")
    assert blocked["status"] == 409
    recovered = await advance_round(api.dependencies, "game", "gm", force=True)
    assert recovered["payload"]["narration"] == "叙事完成"
    assert recovered["payload"]["declined_luck_decisions"] == [{"check_id": "luck-1"}]


@pytest.mark.asyncio
async def test_submit_action_failure_rolls_back_round_and_reports_error() -> None:
    """叙事生成失败必须退回行动阶段，而不是把对局留在"生成中"。"""
    instance = FakeInstance()
    instance.try_advance_result = True
    instance.flip_state_on_advance = True
    instance.action_queue = [{"user_id": "p2", "text": "观察门缝"}]
    api = FakeApi(instance)
    resets: list[bool] = []

    async def on_reset() -> None:
        resets.append(True)

    async def failing_process_round(_instance, **_kwargs):
        raise RuntimeError("所有模型供应商均调用失败: 404 model_not_found")

    dependencies = replace(api.dependencies, process_round=failing_process_round)
    result = await submit_action(dependencies, "game", "gm", "调查石门", on_reset=on_reset)

    assert result["status"] == 502
    assert result["payload"]["error_code"] == "ROUND_PROCESSING_FAILED"
    assert result["payload"]["phase"] == "error"
    assert "剧情生成失败" in result["payload"]["error"]
    assert instance.state == GameState.ACTIVE_ACTION
    # 队列保留：p2 的行动 + 本次提交的行动，重新推进无需重新提交。
    assert [action["user_id"] for action in instance.action_queue] == ["p2", "gm"]
    assert instance.aborts == 1
    assert api._reg.saved == 1  # 回滚结果已落盘
    assert resets == [True]  # 广播 narration_reset 清掉半截流式输出


@pytest.mark.asyncio
async def test_advance_round_stuck_recovery_failure_rolls_back() -> None:
    """GM 推进触发的卡死恢复自身失败时，同样回滚并返回结构化错误。"""
    instance = FakeInstance()
    instance.state = GameState.ACTIVE_JUDGMENT
    instance.action_queue = [{"user_id": "gm", "text": "行动"}]
    api = FakeApi(instance)

    async def failing_process_round(_instance, **_kwargs):
        raise RuntimeError("模型未返回最终正文 (finish_reason=length)")

    dependencies = replace(api.dependencies, process_round=failing_process_round)
    result = await advance_round(dependencies, "game", "gm")

    assert result["status"] == 502
    assert result["payload"]["error_code"] == "ROUND_PROCESSING_FAILED"
    assert instance.state == GameState.ACTIVE_ACTION
    assert instance.action_queue == [{"user_id": "gm", "text": "行动"}]
    assert instance.aborts == 1


@pytest.mark.asyncio
async def test_luck_pending_round_does_not_rollback() -> None:
    """幸运检定等待是正常暂停（'', None 之外的正常返回），不得触发回滚。"""
    instance = FakeInstance()
    instance.try_advance_result = True
    instance.flip_state_on_advance = True
    api = FakeApi(instance)
    api._handler.luck_after_prepare = [{"check_id": "luck-1"}]

    result = await submit_action(api.dependencies, "game", "gm", "调查石门")

    assert result["status"] == 200
    assert result["payload"]["phase"] == "luck"
    assert instance.aborts == 0
    assert instance.state == GameState.ACTIVE_JUDGMENT


@pytest.mark.asyncio
async def test_busy_round_returns_409_without_rollback() -> None:
    """本轮仍在生成中：409 ROUND_PROCESSING_BUSY，不回滚、不广播重置。"""
    instance = FakeInstance()
    instance.try_advance_result = True
    instance.flip_state_on_advance = True
    api = FakeApi(instance)
    resets: list[bool] = []

    async def on_reset() -> None:
        resets.append(True)

    async def busy_process_round(_instance, **_kwargs):
        raise RoundNotProcessed("busy")

    dependencies = replace(api.dependencies, process_round=busy_process_round)
    result = await submit_action(dependencies, "game", "gm", "调查石门", on_reset=on_reset)

    assert result["status"] == 409
    assert result["payload"]["error_code"] == "ROUND_PROCESSING_BUSY"
    assert result["payload"]["phase"] == "processing"
    assert instance.aborts == 0
    assert resets == []
    assert instance.state == GameState.ACTIVE_JUDGMENT


@pytest.mark.asyncio
async def test_round_not_processed_reports_reason() -> None:
    """响应过期/实例被替换：409 ROUND_NOT_PROCESSED 并带上 reason。"""
    instance = FakeInstance()
    instance.try_advance_result = True
    instance.flip_state_on_advance = True
    api = FakeApi(instance)

    async def stale_process_round(_instance, **_kwargs):
        raise RoundNotProcessed("stale")

    dependencies = replace(api.dependencies, process_round=stale_process_round)
    result = await submit_action(dependencies, "game", "gm", "调查石门")

    assert result["status"] == 409
    assert result["payload"]["error_code"] == "ROUND_NOT_PROCESSED"
    assert result["payload"]["reason"] == "stale"
    assert instance.aborts == 0


@pytest.mark.asyncio
async def test_failure_after_commit_does_not_broadcast_reset() -> None:
    """提交点之后失败：不回滚、不清前端已提交的流式文本，错误码单独区分。"""
    instance = FakeInstance()
    instance.try_advance_result = True
    # flip_state_on_advance 保持 False：abort 视作空操作（回合已提交）。
    api = FakeApi(instance)
    resets: list[bool] = []

    async def on_reset() -> None:
        resets.append(True)

    async def failing_process_round(_instance, **_kwargs):
        raise RuntimeError("收尾步骤失败")

    dependencies = replace(api.dependencies, process_round=failing_process_round)
    result = await submit_action(dependencies, "game", "gm", "调查石门", on_reset=on_reset)

    assert result["status"] == 502
    assert result["payload"]["error_code"] == "ROUND_POST_COMMIT_FAILED"
    assert result["payload"]["rolled_back"] is False
    assert instance.aborts == 1
    assert resets == []


def _reward_proposal(instance, *, proposal_id: str, amount: int, uid: str = "gm") -> dict:
    proposal = {
        "id": proposal_id,
        "run_id": instance.run_id,
        "status": "pending",
        "kind": "reward",
        "approval_policy": "gm",
        "payer_uid": "",
        "recipient_uid": uid,
        "amount": amount,
        "contributors": [],
        "visibility": "private",
    }
    economy_state.state(instance)["proposals"].append(proposal)
    return proposal


@pytest.mark.asyncio
async def test_qualifying_reward_auto_settles_after_round() -> None:
    """普通小额奖励在回合完成后自动结算，不需要 GM 点击。"""

    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    _reward_proposal(instance, proposal_id="reward-small", amount=12)

    result = await submit_action(api.dependencies, "game", "gm", "继续前进")

    assert result["status"] == 200
    assert api.resolved_rewards == [("game", "reward-small", "gm")]


@pytest.mark.asyncio
async def test_reward_over_cap_stays_pending_for_gm() -> None:
    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    _reward_proposal(instance, proposal_id="reward-big", amount=500)

    result = await submit_action(api.dependencies, "game", "gm", "继续前进")

    # 超上限的奖励仍是叙事屏障：行动被拦下，等 GM 处理。
    assert result["status"] == 409
    assert result["payload"]["error_code"] == "ECONOMY_DECISION_PENDING"
    assert api.resolved_rewards == []


@pytest.mark.asyncio
async def test_auto_reward_switch_off_keeps_gm_confirmation() -> None:
    """GM 总开关关闭后回到全部确认模式。"""

    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    api.auto_reward_settings = (False, 50)
    _reward_proposal(instance, proposal_id="reward-off", amount=12)

    result = await submit_action(api.dependencies, "game", "gm", "继续前进")

    # 总开关关闭：回到全部确认模式，行动被 pending 奖励拦下。
    assert result["status"] == 409
    assert result["payload"]["error_code"] == "ECONOMY_DECISION_PENDING"
    assert api.resolved_rewards == []


@pytest.mark.asyncio
async def test_auto_settle_skips_purchases_and_team_rewards() -> None:
    """购买与团队分摊不进自动结算，付款人/GM 确认语义保持不变。"""

    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    economy_state.state(instance)["proposals"].append({
        "id": "purchase-1", "run_id": instance.run_id, "status": "pending",
        "kind": "purchase", "approval_policy": "payer", "payer_uid": "gm",
        "recipient_uid": "gm", "amount": 30, "contributors": [],
        "rewards": [{"name": "药水", "category": "consumable"}],
    })
    _reward_proposal(instance, proposal_id="team-reward", amount=10)
    economy_state.state(instance)["proposals"][-1]["contributors"] = [
        {"uid": "gm", "amount": 5}, {"uid": "p2", "amount": 5},
    ]

    result = await submit_action(api.dependencies, "game", "gm", "继续前进")

    # 团队分摊奖励是 blocker；个人购买保持非阻塞，二者都不进自动结算。
    assert result["status"] == 409
    assert result["payload"]["error_code"] == "ECONOMY_DECISION_PENDING"
    assert api.resolved_rewards == []


@pytest.mark.asyncio
async def test_auto_reward_duplicate_settlement_is_idempotent() -> None:
    """已结算提案不会被再次自动结算；重复推进不重复入账。"""

    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    _reward_proposal(instance, proposal_id="reward-once", amount=30)

    first = await submit_action(api.dependencies, "game", "gm", "继续前进")
    assert first["status"] == 200
    assert api.resolved_rewards == [("game", "reward-once", "gm")]

    # 真实服务结算后提案变 committed；再次推进不得重复结算。
    economy_state.state(instance)["proposals"][0]["status"] = "committed"
    second = await submit_action(api.dependencies, "game", "gm", "继续前进")
    assert second["status"] == 200
    assert api.resolved_rewards == [("game", "reward-once", "gm")]


@pytest.mark.asyncio
async def test_multiple_rewards_settle_independently() -> None:
    """同轮多个奖励逐条独立结算：单个失败保持 pending，不中断其余。"""

    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    _reward_proposal(instance, proposal_id="reward-a", amount=10)
    _reward_proposal(instance, proposal_id="reward-b", amount=20)

    async def flaky_resolve(game_key: str, payment_id: str, session_uid: str) -> dict:
        api.resolved_rewards.append((game_key, payment_id, session_uid))
        if payment_id == "reward-b":
            return {"ok": False, "code": "FORBIDDEN"}
        return {"ok": True}

    dependencies = replace(api.dependencies, resolve_reward=flaky_resolve)
    result = await submit_action(dependencies, "game", "gm", "继续前进")

    assert result["status"] == 200
    assert [r[1] for r in api.resolved_rewards] == ["reward-a", "reward-b"]
    by_id = {p["id"]: p for p in economy_state.state(instance)["proposals"]}
    assert by_id["reward-b"]["status"] == "pending"


def _unconfigured_check_prepare():
    async def prepare(_instance):
        raise CheckModelNotConfigured(
            "独立检定模型未配置，请在设置中选择有效服务商和模型，或关闭独立检定模型"
        )
    return prepare


@pytest.mark.asyncio
async def test_check_model_not_configured_rolls_back_and_returns_409() -> None:
    """独立检定模型未配置：推进入口必须回滚并返回 409 + 稳定错误码，而非裸 500。"""
    instance = FakeInstance()
    instance.try_advance_result = True
    instance.flip_state_on_advance = True
    instance.action_queue = [{"user_id": "p2", "text": "观察门缝"}]
    api = FakeApi(instance)
    dependencies = replace(api.dependencies, prepare_round_checks_ai=_unconfigured_check_prepare())

    result = await submit_action(dependencies, "game", "gm", "调查石门")

    assert result["status"] == 409
    assert result["payload"]["error_code"] == "CHECK_MODEL_NOT_CONFIGURED"
    assert result["payload"]["advanced"] is False
    assert result["payload"]["phase"] == "error"
    assert "独立检定模型" in result["payload"]["error"]
    # 完整回滚：退回行动阶段并落盘，队列原样保留，修复配置后可直接重试。
    assert instance.state == GameState.ACTIVE_ACTION
    assert instance.aborts == 1
    assert api._reg.saved == 1
    assert [action["user_id"] for action in instance.action_queue] == ["p2", "gm"]
    assert api._handler.processed == 0


@pytest.mark.asyncio
async def test_check_model_fixed_same_instance_resumes_without_duplicates() -> None:
    """配置修复后，同一对局原行动可继续推进，不重复处理或重复叙事。"""
    instance = FakeInstance()
    instance.try_advance_result = True
    instance.flip_state_on_advance = True
    api = FakeApi(instance)

    async def unconfigured(_instance):
        raise CheckModelNotConfigured("独立检定模型未配置")

    async def configured(_instance):
        return []

    broken = replace(api.dependencies, prepare_round_checks_ai=unconfigured)
    failed = await submit_action(broken, "game", "gm", "调查石门")
    assert failed["status"] == 409
    assert instance.state == GameState.ACTIVE_ACTION

    fixed = replace(api.dependencies, prepare_round_checks_ai=configured)
    resumed = await submit_action(fixed, "game", "gm", "继续前进")

    assert resumed["status"] == 200
    assert resumed["payload"]["advanced"] is True
    assert api._handler.processed == 1  # 只生成过一次叙事
    assert instance.state == GameState.ACTIVE_JUDGMENT or instance.action_queue


@pytest.mark.asyncio
async def test_force_advance_with_unconfigured_check_model_returns_409_and_rolls_back() -> None:
    """强制推进遇到检定模型未配置：同样回滚并返回业务错误，不冒泡 500。"""
    instance = FakeInstance()
    instance.advance_result = True
    instance.flip_state_on_advance = True
    instance.action_queue = [{"user_id": "p2", "text": "行动"}]
    api = FakeApi(instance)
    dependencies = replace(api.dependencies, prepare_round_checks_ai=_unconfigured_check_prepare())

    result = await advance_round(dependencies, "game", "gm", force=True)

    assert result["status"] == 409
    assert result["payload"]["error_code"] == "CHECK_MODEL_NOT_CONFIGURED"
    assert instance.state == GameState.ACTIVE_ACTION
    assert instance.aborts == 1
    assert instance.action_queue == [{"user_id": "p2", "text": "行动"}]
    assert api._handler.processed == 0


@pytest.mark.asyncio
async def test_advance_stuck_recovery_with_unprepared_check_model_rolls_back() -> None:
    """卡死恢复分支若尚未完成检定准备：返回 409 并清掉半完成的推进状态。"""
    instance = FakeInstance()
    instance.state = GameState.ACTIVE_JUDGMENT
    instance.action_queue = [{"user_id": "gm", "text": "行动"}]
    api = FakeApi(instance)
    dependencies = replace(api.dependencies, prepare_round_checks_ai=_unconfigured_check_prepare())

    result = await advance_round(dependencies, "game", "gm")

    assert result["status"] == 409
    assert result["payload"]["error_code"] == "CHECK_MODEL_NOT_CONFIGURED"
    assert instance.state == GameState.ACTIVE_ACTION
    assert instance.aborts == 1
    assert instance.action_queue == [{"user_id": "gm", "text": "行动"}]


@pytest.mark.asyncio
async def test_pausing_for_check_choices_arms_their_timeouts() -> None:
    """#714：服务层暂停等检定选择时不经过 process_round，必须显式挂超时。"""
    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    api._handler.luck_after_prepare = [{"check_id": "luck-1"}]
    armed: list[object] = []
    dependencies = replace(api.dependencies, schedule_decision_timeouts=armed.append)

    pending = await submit_action(dependencies, "game", "gm", "调查石门")
    assert pending["payload"]["phase"] == "luck"
    assert armed == [instance]

    # 一次选择（例如 Push 申请）之后仍有待决：重新计时，而不是留着已取消的计时器。
    api.luck_result = {"ok": True, "ready_to_resolve": False}
    waiting = await resolve_luck_and_continue(dependencies, "game", "luck-1", "gm", False)
    assert waiting["payload"]["advanced"] is False
    assert armed == [instance, instance]

    instance.state = GameState.ACTIVE_JUDGMENT
    instance.action_queue = [{"user_id": "gm", "text": "行动"}]
    blocked = await advance_round(dependencies, "game", "gm")
    assert blocked["status"] == 409
    assert armed == [instance, instance, instance]


@pytest.mark.asyncio
async def test_timeout_scheduling_failure_does_not_fail_the_pause() -> None:
    instance = FakeInstance()
    instance.try_advance_result = True
    api = FakeApi(instance)
    api._handler.luck_after_prepare = [{"check_id": "luck-1"}]

    def broken(_instance) -> None:
        raise RuntimeError("timer backend unavailable")

    dependencies = replace(api.dependencies, schedule_decision_timeouts=broken)
    pending = await submit_action(dependencies, "game", "gm", "调查石门")
    assert pending["status"] == 200
    assert pending["payload"]["phase"] == "luck"


@pytest.mark.asyncio
async def test_only_current_gm_roll_can_unblock_a_waiting_round():
    from src.engine.game_instance import GameInstance
    from src.engine.modules import checks

    instance = GameInstance(("web", "roll-test", "bot"))
    instance.gm_uid = "gm"
    instance.state = GameState.ACTIVE_JUDGMENT
    checks.stage_player_roll(instance, [{"id": "check"}], runtime=False)
    api = FakeApi(instance)
    events = []

    async def prepare(target, *, roll_token):
        assert target is instance
        assert roll_token == checks.player_roll(instance)["token"]
        events.append("roll")
        checks.mark_prepared(instance)

    async def save(target):
        assert checks.round_checks_prepared(target)
        events.append("save")

    async def narrate(target, **kwargs):
        assert target is instance
        events.append("narrate")
        return "It opens.", None

    deps = replace(api.dependencies, prepare_round_checks_ai=prepare, process_round=narrate, save_instance=save)
    token = checks.player_roll(instance)["token"]
    assert (await advance_round(deps, "game", "guest", roll_token=token))["status"] == 403
    assert (await advance_round(deps, "game", "gm", roll_token="old"))["status"] == 409
    assert (await advance_round(deps, "game", "gm", force=True))["payload"]["phase"] == "awaiting_player_roll"
    assert not events
    class Stream:
        async def checks_changed(self):
            events.append("notify")

    result = await advance_round(deps, "game", "gm", roll_token=token, on_delta=Stream())
    assert result["payload"]["phase"] == "done"
    assert events == ["roll", "save", "notify", "narrate"]
    # Consumed token cannot be replayed after persistence.
    assert checks.player_roll(instance) is None
    assert (await advance_round(deps, "game", "gm", roll_token=token))["status"] == 409


@pytest.mark.asyncio
async def test_player_roll_replay_does_not_reset_luck_timeout_and_economy_returns_200():
    from src.engine.game_instance import GameInstance
    from src.engine.modules import checks, economy_state

    instance = GameInstance(("web", "roll-luck", "bot"))
    instance.gm_uid = "gm"
    instance.state = GameState.ACTIVE_JUDGMENT
    checks.stage_player_roll(instance, [{"id": "check"}], runtime=False)
    api = FakeApi(instance)
    armed: list[object] = []

    async def prepare_with_luck(target, *, roll_token):
        checks.record(target, {"check_id": "c1", "luck_spend_available": True, "luck_decision": "pending"})
        checks.mark_prepared(target)

    async def save(_target):
        return None

    deps = replace(
        api.dependencies,
        prepare_round_checks_ai=prepare_with_luck,
        save_instance=save,
        schedule_decision_timeouts=armed.append,
    )
    token = checks.player_roll(instance)["token"]
    first = await advance_round(deps, "game", "gm", roll_token=token)
    assert first["status"] == 200
    assert first["payload"]["phase"] == "luck"
    assert len(armed) == 1
    # Replaying the same token must fail with 409 and NOT re-arm luck timers.
    replay = await advance_round(deps, "game", "gm", roll_token=token)
    assert replay["status"] == 409
    assert replay["payload"]["error_code"] == "player_roll_stale"
    assert len(armed) == 1

    # Blocking economy proposal right after settling player roll returns clean 200 phase="economy".
    inst_eco = GameInstance(("web", "roll-eco", "bot"))
    inst_eco.gm_uid = "gm"
    inst_eco.state = GameState.ACTIVE_JUDGMENT
    checks.stage_player_roll(inst_eco, [{"id": "check"}], runtime=False)
    economy_state.state(inst_eco)["proposals"].append({
        "id": "prop-1",
        "run_id": inst_eco.run_id,
        "status": "pending",
        "kind": "payment",
        "approval_policy": "gm",
        "payer_uid": "gm",
        "recipient_uid": "gm",
        "rewards": [{"name": "Rope", "category": "gear"}],
        "contributors": [],
        "visibility": "public",
    })
    api_eco = FakeApi(inst_eco)

    async def prepare_plain(target, *, roll_token):
        checks.record(target, {"check_id": "c2", "verdict": "success"})
        checks.mark_prepared(target)

    deps_eco = replace(api_eco.dependencies, prepare_round_checks_ai=prepare_plain, save_instance=save)
    eco_token = checks.player_roll(inst_eco)["token"]
    eco_res = await advance_round(deps_eco, "game", "gm", roll_token=eco_token)
    assert eco_res["status"] == 200
    assert eco_res["payload"]["ok"] is True
    assert eco_res["payload"]["phase"] == "economy"
    assert eco_res["payload"]["advanced"] is False
    assert len(eco_res["payload"]["economy_proposals"]) == 1


@pytest.mark.asyncio
async def test_force_advance_escapes_unresolvable_pending_player_roll():
    from src.engine.game_instance import GameInstance
    from src.engine.modules import checks

    instance = GameInstance(("web", "roll-escape", "bot"))
    instance.gm_uid = "gm"
    instance.state = GameState.ACTIVE_JUDGMENT
    instance.action_queue = [{"user_id": "gm", "text": "open door"}]
    checks.stage_player_roll(instance, [{"id": "check"}], runtime=True)
    api = FakeApi(instance)
    saved: list[bool] = []

    async def save(_target):
        saved.append(True)

    # load_rule_for_game returns None -> runtime=True roll cannot be resolved.
    deps = replace(api.dependencies, save_instance=save)
    # Without force, still waits cleanly.
    waiting = await advance_round(deps, "game", "gm", force=False)
    assert waiting["payload"]["phase"] == "awaiting_player_roll"
    assert instance.state == GameState.ACTIVE_JUDGMENT
    # With force=True, rolls back to action phase and clears the deadlocked roll.
    escaped = await advance_round(deps, "game", "gm", force=True)
    assert escaped["status"] == 200
    assert escaped["payload"]["ok"] is True
    assert escaped["payload"]["phase"] == "action"
    assert escaped["payload"]["rolled_back"] is True
    assert instance.state == GameState.ACTIVE_ACTION
    assert checks.player_roll(instance) is None
    assert saved == [True]
