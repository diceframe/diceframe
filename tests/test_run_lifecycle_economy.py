from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from src.engine.modules import narrative_notes
from src.engine.economy import (
    blocking_economy_proposals,
    cancel_proposals_for_player,
    filter_unconfirmed_purchase_grants,
    has_blocking_economy_decision,
    is_nonblocking_personal_purchase,
    pending_memory_deliveries,
    pending_memory_reversals,
    pending_proposals,
    purchase_grant_protection_snapshot,
    proposal_transition_allowed,
    queue_effect_group,
    queue_purchase_offer,
    queue_proposal,
    reconcile_rollback_snapshot,
    reverse_round_economy,
    resolve_proposal,
    set_proposal_status,
)
from src.engine.modules import economy_state, media, private_channels, session_stats
from src.commands.economy_effects import (
    guard_unbacked_payment_narration,
    defer_narrative_effects,
    infer_narrative_reward_candidates,
    merge_narrative_reward_candidates,
    pending_decision_notice,
)
from src.commands.round_processor import RoundNotProcessed
from src.commands.state_items import append_key_item
from src.commands.state_update_applier import StateUpdateApplier
from src.engine.game_instance import GameInstance, GameRegistry, restore_players, _snapshot_players
from src.llm.client import LLMResponse
from src.llm.context_builder import build_context
from src.memory.delta import MemoryStore
from src.migrations.instance import CURRENT_INSTANCE_SCHEMA_VERSION, migrate_game_state_payload
from src.webui.services import characters
from src.rules.rule_system import RuleSystem

from webapi_harness import web_api  # noqa: F401
from src.engine.modules import checks as checks_module


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "economy", "bot"), gm_uid="gm")
    instance.players = {
        "gm": {"character_name": "GM", "character_sheet": {"gold": 30, "currency": {"amount": 30}}},
        "p2": {"character_name": "P2", "character_sheet": {"gold": 20, "currency": {"amount": 20}}},
    }
    return instance


def test_narration_staleness_allows_resolutions_only() -> None:
    """生成叙事期间玩家确认既有提案不判过期；回滚类迁移仍判过期。"""
    from src.engine.economy import (
        economy_changes_are_resolutions_only,
        economy_fingerprint,
    )

    def fp(*statuses: str) -> dict[str, str]:
        return {f"eco_{i}": status for i, status in enumerate(statuses)}

    unchanged = fp("pending", "pending", "committed")
    assert economy_changes_are_resolutions_only(unchanged, unchanged)
    # pending -> 任一终态：本轮已诊断的误杀场景（生成期间确认弹窗）。
    assert economy_changes_are_resolutions_only(
        fp("pending", "pending"), fp("committed", "declined"),
    )
    assert economy_changes_are_resolutions_only(
        fp("pending",), fp("rejected",),
    )
    assert economy_changes_are_resolutions_only(
        fp("pending",), fp("cancelled",),
    )
    # 生成期间新增提案必须判过期，即使 queue_proposal 没有 revision。
    assert not economy_changes_are_resolutions_only(
        fp("pending"), {"eco_0": "pending", "eco_new": "pending"},
    )
    # 回滚类迁移必须判过期。
    assert not economy_changes_are_resolutions_only(
        fp("committed"), fp("reversed"),
    )
    assert not economy_changes_are_resolutions_only(
        fp("committed"), fp("superseded"),
    )
    assert not economy_changes_are_resolutions_only(
        fp("committed"), fp("pending"),
    )
    assert not economy_changes_are_resolutions_only(
        fp("pending"), fp("superseded"),
    )
    assert not economy_changes_are_resolutions_only(
        fp("pending"), {},
    )


@pytest.mark.asyncio
async def test_payer_confirmation_during_generation_keeps_round_output(tmp_path) -> None:
    """回归：round_processor 的两个守卫在“结算既有提案”后必须放行。

    用 economy_fingerprint 直接模拟 process_round_impl 的捕获/比较时序：
    捕获后 resolve 一笔 pending（真实案例中玩家在叙事生成 3.7s 内点确认），
    守卫须放行；而回滚产生的 reversed 迁移须丢弃。
    """
    from src.commands.round_processor import (
        economy_changes_are_resolutions_only,
        economy_fingerprint,
    )
    from src.engine.economy import queue_proposal, resolve_proposal

    instance = _instance()
    instance.round_number = 5
    proposal = queue_proposal(
        instance,
        kind="purchase",
        payer_uid="gm",
        recipient_uid="gm",
        amount=2,
        rewards=[{"name": "火把", "category": "misc"}],
        source="gm_manual",
        source_ref="gm_manual:stall-test",
    )
    before = economy_fingerprint(instance)
    resolved = resolve_proposal(instance, proposal["id"], actor_uid="gm", accepted=True)
    assert resolved["ok"] is True
    assert economy_changes_are_resolutions_only(before, economy_fingerprint(instance))

    rollback_proposal = queue_proposal(
        instance,
        kind="purchase",
        payer_uid="gm",
        recipient_uid="gm",
        amount=3,
        rewards=[{"name": "绳索", "category": "misc"}],
        source="gm_manual",
        source_ref="gm_manual:stall-test-2",
    )
    resolve_proposal(instance, rollback_proposal["id"], actor_uid="gm", accepted=True)
    before_rollback = economy_fingerprint(instance)
    reverse_round_economy(instance, instance.round_number)
    assert not economy_changes_are_resolutions_only(
        before_rollback, economy_fingerprint(instance),
    )


def test_unconfirmed_purchase_grants_are_stripped() -> None:
    """验收 #7：有待确认收费时，模型输出同名物品 grant 必须被剥离。"""
    from src.engine.economy import filter_unconfirmed_purchase_grants, queue_purchase_offer

    instance = _instance()
    proposal = queue_purchase_offer(
        instance, payer_uid="gm", amount=50, items=["长剑"],
        source="gm_manual", source_ref="gm_manual:test",
    )
    assert proposal["visibility"] == "party"
    data = {"state_update": {
        "loot": [
            {"player": "gm", "item": "长剑"},
            {"player": "gm", "item": "无关护符"},
            {"player": "p2", "item": "长剑"},
        ],
        "players": {"gm": {"equip_gain": "皮甲", "hp_change": -1}},
    }}
    removed = filter_unconfirmed_purchase_grants(instance, data)
    assert removed == 1
    assert data["state_update"]["loot"] == [
        {"player": "gm", "item": "无关护符"},
        {"player": "p2", "item": "长剑"},
    ]
    # 无 pending 提案时不剥离任何东西。
    assert filter_unconfirmed_purchase_grants(instance, {"state_update": {
        "loot": [{"player": "gm", "item": "另一把长剑"}],
    }}) == 1
    economy_state.state(instance)["proposals"][0]["status"] = "committed"
    assert filter_unconfirmed_purchase_grants(instance, {"state_update": {
        "loot": [{"player": "gm", "item": "长剑"}],
    }}) == 0


@pytest.mark.parametrize("accepted", [False, True])
def test_purchase_items_stay_protected_after_in_flight_decline_or_rejection(accepted: bool) -> None:
    """A narration started before settlement must not grant a failed purchase."""

    instance = _instance()
    amount = 50 if accepted else 5
    proposal = queue_purchase_offer(
        instance,
        payer_uid="gm",
        amount=amount,
        items=["薄如蝉翼的皮下护甲"],
        source="gm_manual",
        source_ref=f"gm_manual:race:{accepted}",
    )
    protected = purchase_grant_protection_snapshot(instance)
    if accepted:
        instance.get_character_sheet("gm")["gold"] = 0
        result = resolve_proposal(instance, proposal["id"], actor_uid="gm", accepted=True)
        assert result["code"] == "INSUFFICIENT_FUNDS"
    else:
        result = resolve_proposal(instance, proposal["id"], actor_uid="gm", accepted=False)
        assert result["ok"] is True

    data = {"state_update": {
        "loot": [{"player": "gm", "item": "薄如蝉翼的皮下护甲"}],
    }}
    assert filter_unconfirmed_purchase_grants(
        instance,
        data,
        protected_purchase_items=protected,
    ) == 1
    assert data["state_update"]["loot"] == []


def test_strict_settlement_effects_require_settlement_receipt(tmp_path) -> None:
    """Deferred effect groups cannot deliver items without a committed receipt."""

    instance = _instance()
    applier = StateUpdateApplier(
        tmp_path,
        None,
        load_world_template=lambda *_: {},
        strict_economy=True,
    )
    update = {
        "loot": [{"player": "gm", "item": "观察中的护甲"}],
        "free_grants": [{"player": "gm", "item": "免费护符"}],
        "players": {
            "gm": {
                "item_gains": [{"name": "试穿背心", "qty": 1}],
                "equip_gain": "未付款装备",
                "weapon_change": "未付款武器",
                "equipment_ops": [{"op": "equip", "name": "不存在的装备", "legacy": True}],
            },
        },
    }

    applier.apply_state_update(instance, update, settlement_effects=True)

    sheet = instance.get_character_sheet("gm")
    assert sheet.get("inventory", []) == []
    assert sheet.get("equipment", []) == []
    assert update["loot"] == []
    assert "free_grants" not in update

    authorized = {
        "loot": [{"player": "gm", "item": "已结算护甲"}],
        "players": {"gm": {"item_gains": [{"name": "已结算药水", "qty": 1}]}},
    }
    economy_state.state(instance)["transactions"].append({
        "id": "tx_test_settlement", "run_id": instance.run_id, "status": "committed",
    })
    applier.apply_state_update(
        instance,
        authorized,
        authorized_receipt_id="tx_test_settlement",
        settlement_effects=True,
    )
    names = {
        str(item.get("name") or "")
        for item in instance.get_character_sheet("gm").get("inventory", [])
        if isinstance(item, dict)
    }
    assert {"已结算护甲", "已结算药水"} <= names


def test_strict_economy_keeps_ordinary_narrative_loot(tmp_path) -> None:
    """A round with no pending economy decision is not a settlement.

    Production enables strict economy; ordinary LOOT / item_gains must still
    reach the inventory, while the ephemeral FREE_GRANT marker never persists.
    """

    instance = _instance()
    applier = StateUpdateApplier(
        tmp_path, None, load_world_template=lambda *_: {}, strict_economy=True,
    )
    update = {
        "loot": [{"player": "gm", "item": "治疗药水"}],
        "free_grants": [{"player": "gm", "item": "治疗药水"}],
        "players": {"gm": {"item_gains": [{"name": "火把", "qty": 1}]}},
    }

    applier.apply_state_update(instance, update)

    names = {
        str(item.get("name") or "")
        for item in instance.get_character_sheet("gm").get("inventory", [])
        if isinstance(item, dict)
    }
    assert {"治疗药水", "火把"} <= names
    assert "free_grants" not in update


@pytest.mark.asyncio
async def test_production_round_delivers_plain_loot_and_key_items(web_api, monkeypatch) -> None:
    """The real GameHandler round must not swallow LOOT / KEY_ITEM."""

    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world", "Loot Round",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    await instance.activate()
    await instance.start_round()
    await instance.add_action(uid, "我打开地上的旧宝箱")
    assert await instance.try_advance() is True
    instance.complete_round_check_preparation()
    narration = "你掀开箱盖，里面躺着一瓶治疗药水和一把古老的铜钥匙。"

    async def fake_call(*, system_prompt, user_message, **kwargs):
        return LLMResponse(
            content=f"{narration}\n---\nLOOT:{uid}:治疗药水\nKEY_ITEM:{uid}:古老铜钥匙",
            narration=narration,
            state_update=None, memory_delta=None, info_asymmetry=None, plot_update=None,
            total_tokens=8, is_narration_only=False, provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", fake_call)
    await api._handler.process_round(instance)

    sheet = instance.get_character_sheet(uid)
    names = {str(i.get("name")) for i in sheet.get("inventory", []) if isinstance(i, dict)}
    key_items = {
        str(i.get("name") if isinstance(i, dict) else i) for i in sheet.get("key_items", [])
    }
    assert "治疗药水" in names
    assert "古老铜钥匙" in key_items | names


def test_purchase_deposit_only_charges_due_and_delivers_after_tail() -> None:
    instance = _instance()
    sheet = instance.get_character_sheet("gm")
    sheet["gold"] = 1000
    sheet["currency"]["amount"] = 1000
    offer = queue_purchase_offer(
        instance,
        payer_uid="gm",
        amount=900,
        items=["分期护甲"],
        initial_due=200,
        remaining_due=700,
        source="gm_manual",
        source_ref="gm_manual:installment",
    )

    def grant(target: dict, reward: dict) -> None:
        target.setdefault("inventory", []).append({"name": reward["name"], "qty": 1})

    deposit = resolve_proposal(
        instance, offer["id"], actor_uid="gm", accepted=True, grant_reward=grant,
    )
    assert deposit["ok"] is True
    assert deposit["committed"] is False
    assert deposit["proposal"]["status"] == "pending"
    assert deposit["proposal"]["payment_terms"]["stage"] == "deposit_paid"
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 800
    assert instance.get_character_sheet("gm").get("inventory", []) == []

    tail = resolve_proposal(
        instance, offer["id"], actor_uid="gm", accepted=True, grant_reward=grant,
    )
    assert tail["ok"] is True
    assert tail["committed"] is True
    assert tail["proposal"]["status"] == "committed"
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 100
    assert instance.get_character_sheet("gm")["inventory"] == [{"name": "分期护甲", "qty": 1}]


def _installment_offer(instance: GameInstance) -> dict:
    sheet = instance.get_character_sheet("p2")
    sheet["gold"] = 1000
    sheet["currency"]["amount"] = 1000
    instance.round_number = 4
    return queue_purchase_offer(
        instance, payer_uid="p2", amount=900, items=["分期护甲"],
        initial_due=200, remaining_due=700,
        source="gm_manual", source_ref="gm_manual:installment-rollback",
    )


def _grant_item(target: dict, reward: dict) -> None:
    target.setdefault("inventory", []).append({"name": reward["name"], "qty": 1})


def test_rollback_of_deposit_round_charges_the_deposit_again() -> None:
    instance = GameInstance(game_key=("web", "economy", "bot"), gm_uid="gm")
    instance.players = _instance().players
    offer = _installment_offer(instance)
    instance.round_number = 5
    snapshot = _snapshot_players(instance)
    resolve_proposal(instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item)
    assert instance.get_character_sheet("p2")["currency"]["amount"] == 800

    reverse_round_economy(instance, 5)
    restore_players(instance, snapshot)
    assert instance.get_character_sheet("p2")["currency"]["amount"] == 1000
    assert offer["status"] == "pending"
    assert offer["payment_terms"]["stage"] == "deposit_pending"

    again = resolve_proposal(
        instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item,
    )
    assert again["ok"] is True
    assert again["committed"] is False
    assert again["outcome"]["amount"] == 200
    assert instance.get_character_sheet("p2").get("inventory", []) == []


def test_rollback_across_deposit_and_tail_reopens_at_the_deposit() -> None:
    instance = GameInstance(game_key=("web", "economy", "bot"), gm_uid="gm")
    instance.players = _instance().players
    offer = _installment_offer(instance)
    instance.round_number = 5
    snapshot = _snapshot_players(instance)
    resolve_proposal(instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item)
    instance.round_number = 6
    resolve_proposal(instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item)
    assert offer["status"] == "committed"

    reverse_round_economy(instance, 5)
    restore_players(instance, snapshot)
    assert offer["status"] == "pending"
    assert offer["payment_terms"]["stage"] == "deposit_pending"
    again = resolve_proposal(
        instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item,
    )
    assert again["committed"] is False
    assert instance.get_character_sheet("p2")["currency"]["amount"] == 800


def test_rollback_of_tail_round_keeps_the_surviving_deposit() -> None:
    instance = GameInstance(game_key=("web", "economy", "bot"), gm_uid="gm")
    instance.players = _instance().players
    offer = _installment_offer(instance)
    instance.round_number = 5
    resolve_proposal(instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item)
    instance.round_number = 6
    snapshot = _snapshot_players(instance)
    resolve_proposal(instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item)

    reverse_round_economy(instance, 6)
    restore_players(instance, snapshot)
    assert offer["status"] == "pending"
    assert offer["payment_terms"]["stage"] == "deposit_paid"
    tail = resolve_proposal(
        instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item,
    )
    assert tail["committed"] is True
    assert tail["outcome"]["amount"] == 700
    assert instance.get_character_sheet("p2")["currency"]["amount"] == 100


def test_cancelling_a_deposit_paid_contract_refunds_the_deposit() -> None:
    instance = GameInstance(game_key=("web", "economy", "bot"), gm_uid="gm")
    instance.players = _instance().players
    offer = _installment_offer(instance)
    instance.round_number = 5
    resolve_proposal(instance, offer["id"], actor_uid="p2", accepted=True, grant_reward=_grant_item)
    assert instance.get_character_sheet("p2")["currency"]["amount"] == 800

    cancel_proposals_for_player(instance, "p2")

    assert offer["status"] == "cancelled"
    assert instance.get_character_sheet("p2")["currency"]["amount"] == 1000
    refund = next(
        tx for tx in economy_state.state(instance)["transactions"]
        if tx["id"] == offer["refund_transaction_id"]
    )
    assert refund["kind"] == "refund"
    assert refund["entries"][0]["delta"] == 200


def test_purchase_tail_insufficient_funds_keeps_deposit_contract_retryable() -> None:
    instance = _instance()
    sheet = instance.get_character_sheet("gm")
    sheet["gold"] = 1000
    sheet["currency"]["amount"] = 1000
    offer = queue_purchase_offer(
        instance,
        payer_uid="gm",
        amount=900,
        items=["尾款护甲"],
        initial_due=200,
        remaining_due=700,
        source="gm_manual",
        source_ref="gm_manual:tail-retry",
    )

    def grant(target: dict, reward: dict) -> None:
        target.setdefault("inventory", []).append({"name": reward["name"], "qty": 1})

    deposit = resolve_proposal(
        instance, offer["id"], actor_uid="gm", accepted=True, grant_reward=grant,
    )
    assert deposit["committed"] is False
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 800

    declined = resolve_proposal(
        instance, offer["id"], actor_uid="gm", accepted=False, grant_reward=grant,
    )
    assert declined["ok"] is False
    assert declined["code"] == "INSTALLMENT_ALREADY_STARTED"
    assert declined["proposal"]["status"] == "pending"
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 800

    # The player cannot afford the tail yet.  Keep the contract pending and
    # leave the already committed deposit untouched so a later retry is safe.
    sheet = instance.get_character_sheet("gm")
    sheet["currency"]["amount"] = 500
    sheet["gold"] = 500
    insufficient = resolve_proposal(
        instance, offer["id"], actor_uid="gm", accepted=True, grant_reward=grant,
    )
    assert insufficient["ok"] is False
    assert insufficient["code"] == "INSUFFICIENT_FUNDS"
    assert insufficient["proposal"]["status"] == "pending"
    assert insufficient["proposal"]["payment_terms"]["stage"] == "deposit_paid"
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 500
    assert instance.get_character_sheet("gm").get("inventory", []) == []
    assert len(economy_state.state(instance)["transactions"]) == 1

    sheet = instance.get_character_sheet("gm")
    sheet["currency"]["amount"] = 700
    sheet["gold"] = 700
    tail = resolve_proposal(
        instance, offer["id"], actor_uid="gm", accepted=True, grant_reward=grant,
    )
    assert tail["ok"] is True
    assert tail["committed"] is True
    assert tail["proposal"]["status"] == "committed"
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 0
    assert instance.get_character_sheet("gm")["inventory"] == [{"name": "尾款护甲", "qty": 1}]
    assert len(economy_state.state(instance)["transactions"]) == 2


def test_malformed_installment_terms_fail_closed_without_charging() -> None:
    instance = _instance()
    sheet = instance.get_character_sheet("gm")
    sheet["gold"] = 1000
    sheet["currency"]["amount"] = 1000
    offer = queue_purchase_offer(
        instance,
        payer_uid="gm",
        amount=900,
        items=["非法条款护甲"],
        initial_due=200,
        remaining_due=700,
        source="gm_manual",
        source_ref="gm_manual:invalid-terms",
    )
    offer["payment_terms"]["remaining_due"] = 800
    result = resolve_proposal(instance, offer["id"], actor_uid="gm", accepted=True)
    assert result == {
        "ok": False,
        "code": "INVALID_PAYMENT_TERMS",
        "error": "支付条款总额不一致",
    }
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 1000
    assert economy_state.state(instance)["transactions"] == []


def test_invalid_installment_terms_do_not_leave_orphaned_proposal() -> None:
    instance = _instance()
    with pytest.raises(ValueError, match="purchase installment totals are invalid"):
        queue_purchase_offer(
            instance,
            payer_uid="gm",
            amount=900,
            items=["孤立条款护甲"],
            initial_due=700,
            remaining_due=300,
            source="gm_manual",
            source_ref="gm_manual:invalid-before-queue",
        )
    assert economy_state.state(instance)["proposals"] == []


def test_explicit_narrative_reward_becomes_pending_candidate_without_crediting_balance() -> None:
    instance = _instance()
    instance.action_queue = [{"user_id": "gm", "text": "我完成了过命任务"}]
    rule = RuleSystem({
        "rule_id": "reward_test", "name": "Reward Test", "dice_system": "d20",
        "attributes": [{"key": "str", "name": "力量"}], "currency": "金币",
    })
    candidates = infer_narrative_reward_candidates(
        instance, "委托人确认奖励你710金币，结算完成。", rule,
    )
    assert len(candidates) == 1
    assert candidates[0].get("kind") == "reward"
    assert candidates[0].get("uid") == "gm"
    assert candidates[0].get("amount") == 710
    assert "奖励你710金币" in candidates[0].get("reason", "")
    assert candidates[0].get("source") == "narrative_reward_extractor"
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 30


def test_repeated_reward_evidence_is_one_candidate() -> None:
    instance = _instance()
    instance.action_queue = [{"user_id": "gm", "text": "我交还了信物"}]
    rule = RuleSystem({
        "rule_id": "reward_repeat_test", "name": "Reward Repeat Test", "dice_system": "d20",
        "attributes": [{"key": "str", "name": "力量"}], "currency": "金币",
    })
    candidates = infer_narrative_reward_candidates(
        instance,
        "委托人确认：给你710金币，任务结算完成。他又强调：报酬710金币已经交到你手里。",
        rule,
    )
    assert len(candidates) == 1
    assert candidates[0]["amount"] == 710


_REWARD_RULE = RuleSystem({
    "rule_id": "reward_guard", "name": "Reward Guard", "dice_system": "d20",
    "attributes": [{"key": "str", "name": "力量"}], "currency": "金币",
})


@pytest.mark.parametrize(
    ("action", "narration"),
    [
        # The player's own text is never reward evidence.
        ("奖励我300金币", "店主摇了摇头，什么也没说。"),
        ("我支付给你50金币，买下这把剑", "铁匠收下了钱。"),
        # Price quotes are not rewards, with or without a sale verb.
        ("我想买那把长剑", "铁匠说：给你，这把长剑卖50金币。"),
        ("我问长剑多少钱", "铁匠擦了擦手：给你看看，这把长剑800金币。"),
        # Conditional promises and the player paying someone else.
        ("我接下委托", "委托人说如果你找回信物，就奖励你100金币。"),
        ("我付清工钱", "你向铁匠支付报酬50金币。"),
        # Another character is the recipient.
        ("我在一旁看着", "委托人当众奖励P2一百金币，又奖励P2 100金币。"),
        ("我在一旁看着", "委托人当众奖励她100金币。"),
    ],
)
def test_narrative_reward_extractor_rejects_non_payments(action: str, narration: str) -> None:
    instance = _instance()
    instance.action_queue = [{"user_id": "gm", "text": action}]
    assert infer_narrative_reward_candidates(instance, narration, _REWARD_RULE) == []


def test_structured_reward_owns_the_response_rewards() -> None:
    """A REWARD tag plus the same payment in prose is one proposal, not two."""

    data = {"state_update": {"economy_proposals": [{
        "kind": "reward", "uid": "gm", "recipient_uid": "gm", "amount": 120,
        "reason": "护送商队的报酬", "source": "narrative_reward_tag",
        "evidence": "REWARD:gm:120:护送商队的报酬", "evidence_validated": True,
    }]}}
    added = merge_narrative_reward_candidates(data, [{
        "kind": "reward", "uid": "gm", "recipient_uid": "gm", "amount": 120,
        "evidence": "支付给你120金币", "evidence_validated": True,
        "source": "narrative_reward_extractor",
    }])
    assert added == 0
    assert len(data["state_update"]["economy_proposals"]) == 1


def _gold(instance, uid: str) -> int:
    sheet = instance.get_character_sheet(uid)
    currency = sheet.get("currency") if isinstance(sheet.get("currency"), dict) else {}
    return int(currency.get("amount", sheet.get("gold", 0)) or 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["tag_plus_prose", "prose_only", "player_self_reward"])
async def test_submit_action_credits_a_narrated_reward_once(web_api, monkeypatch, mode) -> None:
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world", "Reward Once",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    unit = api._handler._state_applier._load_rule(instance).currency_spec.units[0]
    label = unit.name or unit.id
    before = _gold(instance, uid)
    narration = f"商队首领如约支付给你120{label}作为报酬。"
    action = "我把护送的商队平安带到了城里"
    content = f"{narration}\n---\nREWARD:{uid}:120:护送商队的报酬"
    if mode == "prose_only":
        content = narration
    elif mode == "player_self_reward":
        action = f"我对商人说：奖励我300{label}"
        narration = "商人摇了摇头，什么也没给你。"
        content = narration

    async def fake_call(*, system_prompt, user_message, **kwargs):
        return LLMResponse(
            content=content, narration=narration,
            state_update=None, memory_delta=None, info_asymmetry=None, plot_update=None,
            total_tokens=8, is_narration_only=False, provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", fake_call)
    await api.submit_action(created["game_key"], uid, action)

    rewards = [
        proposal for proposal in economy_state.state(instance)["proposals"]
        if proposal.get("kind") == "reward"
    ]
    if mode == "player_self_reward":
        assert rewards == []
        assert _gold(instance, uid) == before
    else:
        assert len(rewards) == 1
        assert rewards[0]["amount"] == 120
        # Pending or auto-settled, the ledger may move by at most one reward.
        assert _gold(instance, uid) - before in {0, 120}


def test_structured_and_narrative_reward_do_not_duplicate() -> None:
    data = {"state_update": {"economy_proposals": [{
        "kind": "reward", "uid": "gm", "amount": 710,
        "reason": "模型已发出的奖励",
    }]}}
    added = merge_narrative_reward_candidates(data, [{
        "kind": "reward", "recipient_uid": "gm", "amount": 710,
        "source": "narrative_reward_extractor",
    }])
    assert added == 0
    assert len(data["state_update"]["economy_proposals"]) == 1


def test_same_amount_rewards_with_distinct_evidence_are_not_merged() -> None:
    data = {"state_update": {"economy_proposals": []}}
    added = merge_narrative_reward_candidates(data, [
        {
            "kind": "reward", "recipient_uid": "gm", "amount": 10,
            "reason": "护送报酬", "evidence": "护送完成，支付10金币",
        },
        {
            "kind": "reward", "recipient_uid": "gm", "amount": 10,
            "reason": "归还报酬", "evidence": "归还信物，支付10金币",
        },
    ])
    assert added == 2
    assert len(data["state_update"]["economy_proposals"]) == 2


def test_structured_reward_accepts_recipient_only_and_rejects_bad_amount(tmp_path) -> None:
    applier = StateUpdateApplier(
        tmp_path, None, load_world_template=lambda *_: {}, strict_economy=True,
    )
    instance = _instance()
    update = {
        "economy_proposals": [
            {
                "kind": "reward", "recipient_uid": "p2", "amount": 710,
                "reason": "任务报酬", "source": "narrative_reward_tag",
                "evidence": "REWARD:p2:710:伪造证据",
            },
            {"kind": "reward", "recipient_uid": "gm", "amount": "not-a-number", "reason": "坏数据"},
        ],
    }
    queued = applier.apply_state_update(instance, update)
    assert len(queued) == 1
    assert queued[0]["recipient_uid"] == "p2"
    assert queued[0]["amount"] == 710
    assert queued[0]["source"] == "narrative_structured"
    assert queued[0]["evidence"] == ""
    assert queued[0]["evidence_validated"] is False
    assert economy_state.state(instance)["proposals"] == queued


def test_structured_reward_710_reaches_ledger_only_after_gm_confirmation(tmp_path) -> None:
    from src.commands.tag_parser import parse_tag_state

    applier = StateUpdateApplier(
        tmp_path, None, load_world_template=lambda *_: {}, strict_economy=True,
    )
    instance = _instance()
    parsed = parse_tag_state(
        "任务结束。\n---\nREWARD:gm:710:完成过命任务",
        "hp_based",
    )
    queued = applier.apply_state_update(instance, parsed["state_update"])
    assert len(queued) == 1
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 30
    settled = resolve_proposal(instance, queued[0]["id"], actor_uid="gm", accepted=True)
    assert settled["ok"] is True
    assert settled["committed"] is True
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 740


def test_only_plain_personal_purchase_is_nonblocking() -> None:
    instance = _instance()
    purchase = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid="gm",
        recipient_uid="gm",
        amount=5,
        rewards=[{"name": "药水", "category": "consumable"}],
    )
    assert is_nonblocking_personal_purchase(instance, purchase)
    assert blocking_economy_proposals(instance) == []


def test_conditional_narrative_reward_is_queued_for_policy(tmp_path) -> None:
    """奖励不做“任务完成证据”启发式拦截：照常入提案，由奖励策略/GM 决定。

    旧层会用“叙述里出现如果/以后等词且没有完成证据”丢掉奖励，导致玩家
    应得的报酬无声消失（真实事故：第 5 轮奖励未入账且提示误导）。现在
    叙事奖励一律进入 GM 审批提案；小额纯货币是否自动到账由奖励策略决定。
    """
    applier = StateUpdateApplier(tmp_path, None, load_world_template=lambda *_: {})
    instance = _instance()
    data = {"state_update": {"economy_proposals": [{
        "kind": "reward", "uid": "p2", "amount": 15,
        "reason": "完成药剂师委托后应付的报酬",
    }]}}
    queued = applier.apply_state_update(instance, data["state_update"])

    assert len(queued) == 1
    assert queued[0]["status"] == "pending"
    assert queued[0]["approval_policy"] == "gm"
    assert pending_proposals(instance) == queued


def test_narrated_payment_without_protocol_is_explicitly_not_charged() -> None:
    narration = "你从怀里掏出五枚金币，放在柜台上。"
    guarded = guard_unbacked_payment_narration(narration, {}, "zh-CN")
    assert narration in guarded
    assert "本次未扣款" in guarded


@pytest.mark.parametrize("narration", [
    "你给了定金 700 信用点。",
    "你交了定金 700 信用点。",
])
def test_deposit_narration_without_protocol_is_explicitly_not_charged(
    narration: str,
) -> None:
    """中文“给/交定金”也必须触发未扣款提示，避免把叙事当成结算。"""

    guarded = guard_unbacked_payment_narration(
        narration,
        {},
        "zh-CN",
        currency_labels=("信用点",),
    )
    assert "本次未扣款" in guarded


def test_narrated_payment_with_proposal_keeps_pending_notice_path() -> None:
    narration = "你支付了五枚金币。"
    data = {"state_update": {"economy_proposals": [{"kind": "payment", "uid": "gm", "amount": 5}]}}
    assert guard_unbacked_payment_narration(narration, data, "zh-CN") == narration


def test_proposal_status_transitions_are_whitelisted() -> None:
    instance = _instance()
    assert proposal_transition_allowed("pending", "committed")
    assert proposal_transition_allowed("committed", "reversed")
    assert proposal_transition_allowed("committed", "pending")
    for terminal in ("declined", "cancelled", "rejected", "reversed", "superseded"):
        assert not proposal_transition_allowed(terminal, "committed")
        assert not proposal_transition_allowed(terminal, "pending")
        assert not proposal_transition_allowed(terminal, "cancelled")
    with pytest.raises(ValueError):
        set_proposal_status({"status": "declined"}, "committed")

    proposal = queue_proposal(
        instance, kind="payment", payer_uid="gm", recipient_uid="gm", amount=1, source="gm_manual",
    )
    declined = resolve_proposal(instance, proposal["id"], actor_uid="gm", accepted=False)
    assert declined["ok"] is True
    for accepted in (True, False):
        repeat = resolve_proposal(instance, proposal["id"], actor_uid="gm", accepted=accepted)
        assert repeat["code"] == "ALREADY_RESOLVED"


def test_queue_proposal_rejects_payer_outside_game() -> None:
    instance = _instance()
    with pytest.raises(ValueError):
        queue_proposal(instance, source="gm_manual", kind="purchase", payer_uid="ghost", amount=5)
    # 奖励类提案没有付款人；收款人资格在结算时校验。
    reward = queue_proposal(
        instance, kind="reward", recipient_uid="p2", amount=5, approval_policy="gm",
    )
    assert reward["status"] == "pending"


def test_personal_purchase_with_effect_group_remains_blocking() -> None:
    instance = _instance()
    purchase = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid="gm",
        recipient_uid="gm",
        amount=5,
        rewards=[{"name": "通行证", "category": "key_item"}],
    )
    queue_effect_group(instance, [purchase], {"state_update": {"scene_change": "城门内"}})
    assert not is_nonblocking_personal_purchase(instance, purchase)
    assert has_blocking_economy_decision(instance)


def test_save_migration_assigns_stable_run_and_drops_legacy_pending_payments() -> None:
    legacy = {
        "game_key": ["web", "legacy", "bot"],
        "state": "paused",
        "started_at": "2025-01-01T00:00:00+00:00",
        "pending_payments": [{"id": "pay_old", "uid": "p1", "amount": 3, "status": "pending"}],
    }
    first = migrate_game_state_payload(legacy)
    second = migrate_game_state_payload(first)

    assert first == second
    assert first["instance_schema_version"] == CURRENT_INSTANCE_SCHEMA_VERSION
    assert first["modules"]["economy"]["state"]["external_effects_outbox"] == []
    assert first["run_id"].startswith("run_")
    assert first["memory_namespace"] == "('web', 'legacy', 'bot')"
    # schema 6+ drops legacy pending payments instead of guessing them
    # into the proposal model (attribution was not authoritative).
    assert first["modules"]["economy"]["state"]["proposals"] == []


def test_narrative_reward_requires_gm_and_commits_once() -> None:
    instance = _instance()
    proposal = queue_proposal(
        instance,
        kind="reward",
        recipient_uid="p2",
        amount=5,
        approval_policy="gm",
        source="narrative",
        source_ref="round:1:reward:p2:5",
    )

    forbidden = resolve_proposal(instance, proposal["id"], actor_uid="p2", accepted=True)
    accepted = resolve_proposal(instance, proposal["id"], actor_uid="gm", accepted=True)
    duplicate = resolve_proposal(instance, proposal["id"], actor_uid="gm", accepted=True)

    assert forbidden["code"] == "FORBIDDEN"
    assert accepted["ok"] is True
    assert instance.get_character_sheet("p2")["currency"]["amount"] == 25
    assert len(economy_state.state(instance)["transactions"]) == 1
    assert sum(
        entry["delta"] for entry in accepted["transaction"]["entries"]
    ) == 0
    assert duplicate["code"] == "ALREADY_RESOLVED"


def test_auto_settleable_reward_excludes_item_rewards() -> None:
    """自动结算只放行“单角色纯货币小额奖励”；带物品的一律留给 GM。"""
    from src.engine.economy import is_auto_settleable_reward

    instance = _instance()
    plain = queue_proposal(
        instance,
        kind="reward",
        recipient_uid="p2",
        amount=12,
        approval_policy="gm",
        source="narrative",
        source_ref="round:1:reward:p2:12",
    )
    with_items = queue_proposal(
        instance,
        kind="reward",
        recipient_uid="p2",
        amount=12,
        rewards=[{"name": "治疗药水", "category": "consumable"}],
        approval_policy="gm",
        source="narrative",
        source_ref="round:1:reward:p2:12:items",
    )
    over_cap = queue_proposal(
        instance,
        kind="reward",
        recipient_uid="p2",
        amount=5000,
        approval_policy="gm",
        source="narrative",
        source_ref="round:1:reward:p2:5000",
    )
    assert is_auto_settleable_reward(instance, plain, gold_cap=500) is True
    assert is_auto_settleable_reward(instance, with_items, gold_cap=500) is False
    assert is_auto_settleable_reward(instance, over_cap, gold_cap=500) is False


def test_auto_settleable_model_reward_requires_evidence() -> None:
    from src.engine.economy import is_auto_settleable_reward

    instance = _instance()
    without_evidence = queue_proposal(
        instance,
        kind="reward",
        recipient_uid="p2",
        amount=12,
        approval_policy="gm",
        source="narrative_structured",
        source_ref="round:1:reward:p2:12:no-evidence",
    )
    with_evidence = queue_proposal(
        instance,
        kind="reward",
        recipient_uid="p2",
        amount=12,
        approval_policy="gm",
        source="narrative_reward_tag",
        evidence="REWARD:p2:12:完成任务",
        evidence_validated=True,
        source_ref="round:1:reward:p2:12:evidence",
    )
    assert is_auto_settleable_reward(instance, without_evidence, gold_cap=500) is False
    assert is_auto_settleable_reward(instance, with_evidence, gold_cap=500) is True


def test_resolve_auto_reward_policy_precedence() -> None:
    """本局覆盖 > 规则模板 economy_defaults > 服务器全局配置。"""
    from src.engine.economy import resolve_auto_reward_policy

    # 无任何配置：全局兜底。
    assert resolve_auto_reward_policy() == (True, 500)
    # 全局关闭 → gm_confirm。
    assert resolve_auto_reward_policy(global_enabled=False) == (False, 500)
    # 规则模板默认（D&D 金币与 COC 美元量级不同，由模板给默认）。
    assert resolve_auto_reward_policy(
        rule_template={"economy_defaults": {"reward_policy": "auto_small_cash", "auto_reward_cap": 50}},
        global_enabled=False,
        global_cap=500,
    ) == (True, 50)
    # 本局覆盖优先于模板与全局；mode 与 cap 沿链独立解析。
    assert resolve_auto_reward_policy(
        game_policy={"mode": "gm_confirm"},
        rule_template={"economy_defaults": {"reward_policy": "auto_small_cash", "auto_reward_cap": 50}},
    ) == (False, 50)
    assert resolve_auto_reward_policy(
        game_policy={"mode": "auto_small_cash", "auto_reward_cap": 300},
        rule_template={"economy_defaults": {"auto_reward_cap": 50}},
        global_cap=500,
    ) == (True, 300)
    # 非法载荷不猜测：mode 非法回退默认链，cap 越界回退全局。
    assert resolve_auto_reward_policy(
        game_policy={"mode": "nonsense"}, global_cap=200,
    ) == (True, 200)
    assert resolve_auto_reward_policy(
        game_policy={"mode": "auto_small_cash", "auto_reward_cap": 99_999_999},
        global_cap=200,
    ) == (True, 200)


def test_configure_session_reward_policy_normalization() -> None:
    """本局奖励策略可设置、可清空、非法整体拒绝。"""
    instance = _instance()
    instance.configure_session(
        economy_reward_policy={"mode": "auto_small_cash", "auto_reward_cap": 120},
    )
    assert economy_state.reward_policy(instance) == {
        "mode": "auto_small_cash", "auto_reward_cap": 120,
    }
    # 空模式=显式清空，回退规则/全局默认。
    instance.configure_session(economy_reward_policy={"mode": ""})
    assert economy_state.reward_policy(instance) == {}
    # 重开拷贝语义：空 dict 幂等。
    instance.configure_session(economy_reward_policy=dict(economy_state.reward_policy(instance) or {}))
    assert economy_state.reward_policy(instance) == {}
    instance.configure_session(economy_reward_policy={"mode": "gm_confirm"})
    assert economy_state.reward_policy(instance) == {"mode": "gm_confirm"}
    with pytest.raises(ValueError):
        instance.configure_session(economy_reward_policy={"mode": "auto_small_cash", "auto_reward_cap": -1})
    with pytest.raises(ValueError):
        instance.configure_session(economy_reward_policy={"mode": "nonsense"})
    with pytest.raises(ValueError):
        instance.configure_session(economy_reward_policy="auto_small_cash")


def _grant_inventory_reward(sheet: dict, reward: dict) -> None:
    inventory = sheet.setdefault("inventory", [])
    inventory.append({"name": str(reward.get("name") or ""), "qty": 1})


def _grant_key_item_reward(sheet: dict, reward: dict) -> None:
    append_key_item(sheet, str(reward.get("name") or ""))


def test_late_personal_purchase_reopens_when_settlement_round_is_rolled_back() -> None:
    instance = _instance()
    instance.round_number = 5
    purchase = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid="gm",
        recipient_uid="gm",
        amount=5,
        rewards=[{"name": "通行证", "category": "key_item"}],
    )
    assert purchase["round"] == 5
    instance.round_number = 7
    before = deepcopy(instance.get_character_sheet("gm"))
    committed = resolve_proposal(
        instance,
        purchase["id"],
        actor_uid="gm",
        accepted=True,
        grant_reward=_grant_inventory_reward,
    )
    assert committed["transaction"]["round"] == 7
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 25
    assert instance.get_character_sheet("gm")["inventory"]
    assert purchase["status"] == "committed"

    # The real round-start snapshot may be captured after a late settlement.
    post_settlement_snapshot = _snapshot_players(instance)

    reverse_round_economy(instance, 7)
    # The offer originated in R5, so a R7 settlement rollback reopens it.
    assert purchase["status"] == "pending"
    assert purchase in pending_proposals(instance)
    assert not has_blocking_economy_decision(instance)
    assert all(tx["status"] == "reversed" for tx in economy_state.state(instance)["transactions"])
    assert not any(
        outcome.get("status") == "committed"
        and outcome.get("proposal_id") == purchase["id"]
        for outcome in economy_state.state(instance)["outcomes"]
    )

    # Reconcile the post-settlement snapshot before restoring it, as the real
    # GM rollback and swipe paths do.
    restore_players(instance, reconcile_rollback_snapshot(instance, post_settlement_snapshot, 7))
    assert instance.get_character_sheet("gm")["currency"]["amount"] == before["currency"]["amount"]
    assert instance.get_character_sheet("gm")["inventory"] == before.get("inventory", [])

    # Verify the reopened proposal can settle exactly once after restoration.
    retry = resolve_proposal(
        instance,
        purchase["id"],
        actor_uid="gm",
        accepted=True,
        grant_reward=_grant_inventory_reward,
    )
    assert retry["ok"] is True
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 25
    assert len(economy_state.state(instance)["transactions"]) == 2
    assert sum(tx["status"] == "committed" for tx in economy_state.state(instance)["transactions"]) == 1


def test_whole_round_rollback_withdraws_later_round_settlements() -> None:
    """ADR 0003：回滚到第 N 轮会撤销第 N 轮及之后的一切结算。"""
    instance = _instance()
    early_offer = queue_proposal(
        instance,
        kind="purchase",
        source="gm_manual",
        payer_uid="p2",
        recipient_uid="p2",
        amount=5,
        reason="早于回滚点的报价",
    )
    # 回滚点（第 5 轮）开始前的玩家状态快照；8/9 轮的结算不会进入它。
    instance.round_number = 5
    era_snapshot = _snapshot_players(instance)
    instance.round_number = 8
    settled_late = resolve_proposal(
        instance, early_offer["id"], actor_uid="p2", accepted=True,
    )
    assert settled_late["ok"] is True
    late_origin = queue_proposal(
        instance,
        kind="purchase",
        source="gm_manual",
        payer_uid="p2",
        recipient_uid="p2",
        amount=7,
        reason="回滚点之后创建并结算的购买",
    )
    assert resolve_proposal(
        instance, late_origin["id"], actor_uid="p2", accepted=True,
    )["ok"] is True

    reverse_round_economy(instance, 5)
    restore_players(instance, era_snapshot)

    transactions = {
        item["id"]: item for item in economy_state.state(instance)["transactions"]
    }
    assert all(item["status"] == "reversed" for item in transactions.values())
    # 早于回滚点创建的报价：结算被撤、提案重新待付款人决定。
    assert early_offer["status"] == "pending"
    assert instance.get_character_sheet("p2")["currency"]["amount"] == 20
    # 回滚点之后创建的提案：随它的叙事时代一起作废。
    assert late_origin["status"] == "reversed"
    assert pending_proposals(instance) == [early_offer]


def test_origin_round_rollback_invalidates_purchase_paid_in_later_round() -> None:
    instance = _instance()
    instance.round_number = 5
    purchase = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid="gm",
        recipient_uid="gm",
        amount=5,
        rewards=[{"name": "通行证", "category": "key_item"}],
    )
    instance.round_number = 7
    resolve_proposal(
        instance,
        purchase["id"],
        actor_uid="gm",
        accepted=True,
        grant_reward=_grant_inventory_reward,
    )

    reverse_round_economy(instance, 5)
    assert purchase["status"] == "reversed"
    assert all(tx["status"] == "reversed" for tx in economy_state.state(instance)["transactions"])
    assert purchase not in pending_proposals(instance)
    assert not any(
        outcome.get("proposal_id") == purchase["id"]
        and outcome.get("status") == "committed"
        for outcome in economy_state.state(instance)["outcomes"]
    )


@pytest.mark.asyncio


async def test_gm_rollback_restores_late_purchase_character_and_ledger_consistently(tmp_path) -> None:
    """Exercise the real GameInstance rollback path after a late settlement."""
    instance = _instance()
    instance.round_number = 5
    purchase = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid="gm",
        recipient_uid="gm",
        amount=5,
        rewards=[{"name": "通行证", "category": "key_item"}],
    )
    instance.round_number = 7
    pre_payment = deepcopy(instance.get_character_sheet("gm"))
    settled = resolve_proposal(
        instance,
        purchase["id"],
        actor_uid="gm",
        accepted=True,
        grant_reward=_grant_inventory_reward,
    )
    assert settled["transaction"]["round"] == 7
    # This deliberately captures the edge-case snapshot after payment.
    instance.log.append({
        "round": 7,
        "actions": [],
        "gm_response": "late purchase",
        "round_start_snapshot": _snapshot_players(instance),
    })
    instance.round_number = 8

    assert await instance.rollback_last_round() == 7
    assert purchase["status"] == "pending"
    assert instance.get_character_sheet("gm")["currency"]["amount"] == pre_payment["currency"]["amount"]
    assert instance.get_character_sheet("gm")["inventory"] == pre_payment.get("inventory", [])
    assert all(tx["status"] == "reversed" for tx in economy_state.state(instance)["transactions"])
    assert purchase in pending_proposals(instance)

    registry = GameRegistry(tmp_path / "saves")
    registry.register(instance)
    await registry.save(instance)
    registry._instances.clear()
    recovered = await registry.load(instance.game_key)
    assert recovered is not None
    assert recovered.get_character_sheet("gm")["currency"]["amount"] == pre_payment["currency"]["amount"]
    assert recovered.get_character_sheet("gm")["inventory"] == pre_payment.get("inventory", [])
    assert pending_proposals(recovered)[0]["status"] == "pending"


@pytest.mark.asyncio


async def test_real_swipe_reconciles_purchase_settled_after_target_round(
    web_api, monkeypatch,
) -> None:
    """Swipe must undo a purchase settled after the target round snapshot."""
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Swipe late settlement",
        gm_uid="gm",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    assert created["ok"] is True
    instance = registry.get(api._parse_key(created["game_key"]))
    assert instance is not None
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    # The offer predates the target round; only its later settlement belongs
    # to the round that will be rewritten, so rollback should reopen it.
    instance.round_number = 0
    before = _snapshot_players(instance)
    proposal = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=5,
        rewards=[{"name": "通行证", "category": "key_item"}],
        reason="购买通行证",
    )

    # Enter the target round and capture its pre-settlement state, then settle
    # while the round is in progress (the late-payment boundary).
    instance.round_number = 1
    target_snapshot = _snapshot_players(instance)
    settled = await api.resolve_payment(created["game_key"], proposal["id"], True, uid)
    assert settled["ok"] is True
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 15
    assert any(item.get("name") == "通行证" for item in instance.get_character_sheet(uid)["key_items"])

    # This mirrors the historical edge case: the persisted target entry carries
    # a post-settlement snapshot even though its proposal originated in round 1.
    instance.log.append({
        "round": 1,
        "actions": [],
        "gm_response": "旧分支",
        "pre_state_snapshot": target_snapshot,
        "swipes": ["旧分支"],
        "current_swipe": 0,
    })

    async def replacement_swipe(*, system_prompt, user_message, **kwargs):
        del system_prompt, user_message, kwargs
        return LLMResponse(
            content="新的侧路分支。\n---\nNONE",
            narration="新的侧路分支。",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=6,
            is_narration_only=True,
            provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", replacement_swipe)
    swipe_text = await api._handler.generate_swipe(instance, 1)

    assert swipe_text == "新的侧路分支。"
    assert instance.get_character_sheet(uid)["currency"]["amount"] == before[uid]["currency"]["amount"]
    assert instance.get_character_sheet(uid)["key_items"] == before[uid]["key_items"]
    assert proposal["status"] == "pending"
    assert any(tx["status"] == "reversed" for tx in economy_state.state(instance)["transactions"])
    assert instance.log[-1]["current_swipe"] == 1

    registry._instances.clear()
    recovered = await registry.load(instance.game_key)
    assert recovered is not None
    assert recovered.get_character_sheet(uid)["currency"]["amount"] == before[uid]["currency"]["amount"]
    assert recovered.get_character_sheet(uid)["key_items"] == before[uid]["key_items"]
    assert pending_proposals(recovered)[0]["status"] == "pending"


@pytest.mark.asyncio
async def test_swipe_branch_cuts_later_rounds_and_withdraws_their_economy(
    web_api, monkeypatch,
) -> None:
    """ADR 0003：中间轮 swipe 截断后续日志分支，并撤销其全部结算。"""
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Swipe branch cut",
        gm_uid="gm",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid

    # 提案创建于第 0 轮（早于回滚目标轮）；第 1 轮开始前的快照
    # 之后才发生 round 2 的结算。
    instance.round_number = 0
    offer_round2 = queue_proposal(
        instance,
        kind="purchase",
        source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=4,
        reason="第二轮的购买",
    )
    instance.round_number = 1
    round1_snapshot = _snapshot_players(instance)
    instance.round_number = 2
    settled = await api.resolve_payment(
        created["game_key"], offer_round2["id"], True, uid,
    )
    assert settled["ok"] is True
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 16
    instance.log.append({
        "round": 1, "actions": [], "gm_response": "旧分支一",
        "pre_state_snapshot": round1_snapshot,
        "swipes": ["旧分支一"], "current_swipe": 0,
    })
    instance.log.append({
        "round": 2, "actions": [], "gm_response": "第二轮",
        "pre_state_snapshot": {},
    })

    async def replacement_swipe(*, system_prompt, user_message, **kwargs):
        del system_prompt, user_message, kwargs
        return LLMResponse(
            content="重写的第一轮。\n---\nNONE",
            narration="重写的第一轮。",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=6,
            is_narration_only=True,
            provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", replacement_swipe)
    swipe_text = await api._handler.generate_swipe(instance, 1)

    assert swipe_text == "重写的第一轮。"
    # 分支截断：round 2 的日志与其经济一起被撤，早于目标轮的条目保留，游戏从第 1 轮重放。
    assert [entry.get("round") for entry in instance.log] == [0, 1]
    assert instance.round_number == 1
    assert economy_state.state(instance)["transactions"]
    assert all(tx["status"] == "reversed" for tx in economy_state.state(instance)["transactions"])
    # 该购买提案创建于回滚目标轮之前：结算被撤后恢复为待付款人决定。
    live_offer = next(
        item for item in economy_state.state(instance)["proposals"]
        if item["id"] == offer_round2["id"]
    )
    assert live_offer["status"] == "pending"
    assert pending_proposals(instance) == [live_offer]
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 20


@pytest.mark.asyncio
async def test_settling_removes_stale_pending_notice(web_api) -> None:
    """结算落定后，回合里过期的「结算待确认」提示必须被清掉。"""
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Stale notice",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    proposal = queue_purchase_offer(
        instance, payer_uid=uid, amount=5, items=["磨刀石"],
        source="gm_manual", source_ref="gm_manual:stale",
    )
    queue_effect_group(
        instance, [proposal], {"state_update": {"scene_change": "铁匠铺"}},
    )
    instance.log.append({
        "round": instance.round_number, "actions": [], "gm_response": "交易",
        "state_changes": [pending_decision_notice("zh-CN")],
    })

    result = await api.resolve_payment(created["game_key"], proposal["id"], True, uid)

    assert result["ok"] is True
    entry = next(
        item for item in instance.log
        if int(item.get("round", -1) or -1) == int(instance.round_number)
    )
    assert pending_decision_notice("zh-CN") not in entry["state_changes"]
    assert any("结算已确认" in item for item in entry["state_changes"])


@pytest.mark.asyncio
async def test_solo_private_settlement_is_promoted_to_round_log(web_api) -> None:
    """单人局没有信息不对称：私密结算消息进公开时间线，且不留过期提示。"""
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Solo settle",
        solo=True,
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    proposal = queue_proposal(
        instance, kind="payment", source="gm_manual",
        payer_uid=uid, recipient_uid=uid, amount=5,
        reason="卖掉旧短剑",
    )
    instance.log.append({
        "round": instance.round_number, "actions": [], "gm_response": "交易",
        "state_changes": [pending_decision_notice("zh-CN")],
    })

    result = await api.resolve_payment(created["game_key"], proposal["id"], True, uid)

    assert result["ok"] is True
    entry = next(
        item for item in instance.log
        if int(item.get("round", -1) or -1) == int(instance.round_number)
    )
    assert any("结算已确认" in item for item in entry["state_changes"])
    assert pending_decision_notice("zh-CN") not in entry["state_changes"]



@pytest.mark.asyncio


async def test_origin_round_swipe_does_not_project_later_settlement_before_state(
    web_api, monkeypatch,
) -> None:
    """Origin-round Swipe restores its own snapshot, not a later tx.before."""
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Origin round snapshot",
        gm_uid="gm",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 30}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    assert instance is not None
    uid = next(iter(instance.players))
    instance.gm_uid = uid

    # R5 snapshot starts at 30 and contains the offer.
    instance.round_number = 5
    proposal = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=5,
        rewards=[{"name": "通行证", "category": "key_item"}],
        reason="购买通行证",
    )
    target_snapshot = _snapshot_players(instance)

    # An unrelated later-round change raises the balance to 40 before the old
    # R5 offer is settled in R7.  Its transaction.before is therefore 40.
    instance.round_number = 6
    sheet = instance.get_character_sheet(uid)
    sheet["gold"] = 40
    sheet["currency"]["amount"] = 40
    instance.set_character_sheet(uid, sheet)
    instance.round_number = 7
    settled = await api.resolve_payment(created["game_key"], proposal["id"], True, uid)
    assert settled["transaction"]["round"] == 7
    assert settled["transaction"]["entries"][0]["before"] == 40

    instance.log.append({
        "round": 5,
        "actions": [],
        "gm_response": "旧 R5 分支",
        "pre_state_snapshot": target_snapshot,
        "swipes": ["旧 R5 分支"],
        "current_swipe": 0,
    })

    async def replacement_swipe(*, system_prompt, user_message, **kwargs):
        del system_prompt, user_message, kwargs
        return LLMResponse(
            content="新的 R5 分支。\n---\nNONE",
            narration="新的 R5 分支。",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=6,
            is_narration_only=True,
            provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", replacement_swipe)
    assert await api._handler.generate_swipe(instance, 5) == "新的 R5 分支。"

    assert instance.get_character_sheet(uid)["currency"]["amount"] == 30
    assert instance.get_character_sheet(uid)["gold"] == 30
    assert instance.get_character_sheet(uid)["key_items"] == []
    current_proposal = next(
        item for item in economy_state.state(instance)["proposals"] if item["id"] == proposal["id"]
    )
    assert current_proposal["status"] == "reversed"
    assert all(item["id"] != proposal["id"] for item in pending_proposals(instance))
    assert economy_state.state(instance)["transactions"][0]["status"] == "reversed"
    assert not any(
        outcome.get("proposal_id") == proposal["id"]
        and outcome.get("status") == "committed"
        for outcome in economy_state.state(instance)["outcomes"]
    )


def test_retired_economy_kinds_and_policies_are_rejected() -> None:
    """transfer/fee/all_contributors 已随 schema 8 退役：创建路径一律拒绝。"""
    instance = _instance()
    with pytest.raises(ValueError):
        queue_proposal(
            instance,
            kind="transfer",
            source="gm_manual",
            payer_uid="gm",
            recipient_uid="p2",
            amount=7,
        )
    with pytest.raises(ValueError):
        queue_proposal(
            instance,
            kind="fee",
            source="gm_manual",
            payer_uid="gm",
            amount=7,
        )
    with pytest.raises(ValueError):
        queue_proposal(
            instance,
            kind="payment",
            source="gm_manual",
            payer_uid="gm",
            amount=7,
            approval_policy="all_contributors",
        )
    assert economy_state.state(instance)["proposals"] == []


def test_migrate_v7_to_v8_supersedes_retired_proposals() -> None:
    """史前残留的 pending 分摊/转账提案被退役；无关提案与流水不受影响。"""
    from src.migrations.instance import _migrate_v7_to_v8

    payload = {
        "instance_schema_version": 7,
        "economy": {
            "proposals": [
                {
                    "id": "eco-team",
                    "status": "pending",
                    "kind": "fee",
                    "approval_policy": "all_contributors",
                },
                {"id": "eco-transfer", "status": "pending", "kind": "transfer"},
                {"id": "eco-purchase", "status": "pending", "kind": "purchase"},
                {"id": "eco-old-fee", "status": "committed", "kind": "fee"},
            ],
            "effect_groups": [
                {
                    "id": "effect-team",
                    "status": "pending",
                    "proposal_ids": ["eco-team", "eco-transfer"],
                    "effects": {"state_update": {"scene_change": "x"}},
                },
                {
                    "id": "effect-mixed",
                    "status": "pending",
                    "proposal_ids": ["eco-team", "eco-purchase"],
                    "effects": {"state_update": {"scene_change": "y"}},
                },
            ],
            "transactions": [{"id": "tx-1", "status": "committed", "kind": "fee"}],
        },
    }

    migrated = _migrate_v7_to_v8(payload)

    assert migrated["instance_schema_version"] == 8
    proposals = {item["id"]: item for item in migrated["economy"]["proposals"]}
    assert proposals["eco-team"]["status"] == "superseded"
    assert proposals["eco-team"]["resolution_code"] == "RETIRED_LEGACY_PROPOSAL"
    assert proposals["eco-transfer"]["status"] == "superseded"
    # 无关的 pending purchase 与已成交 fee 历史保持原样。
    assert proposals["eco-purchase"]["status"] == "pending"
    assert proposals["eco-old-fee"]["status"] == "committed"
    assert migrated["economy"]["transactions"] == [{"id": "tx-1", "status": "committed", "kind": "fee"}]
    # 含退役成员的 pending 效果组不可能再达成 all-committed：一并丢弃。
    groups = {item["id"]: item for item in migrated["economy"]["effect_groups"]}
    assert groups["effect-team"]["status"] == "discarded"
    assert "effects" not in groups["effect-team"]
    assert groups["effect-mixed"]["status"] == "discarded"


@pytest.mark.asyncio


async def test_rollback_reconciles_multiple_late_settlements_in_reverse_commit_order(tmp_path) -> None:
    """Two purchases by one player restore the earliest balance and inventory."""
    instance = _instance()
    uid = "gm"
    instance.round_number = 6
    first = queue_proposal(
        instance, kind="purchase", payer_uid=uid, recipient_uid=uid, amount=5, source="gm_manual",
        rewards=[{"name": "药水", "category": "consumable"}],
    )
    second = queue_proposal(
        instance, kind="purchase", payer_uid=uid, recipient_uid=uid, amount=5, source="gm_manual",
        rewards=[{"name": "绳索", "category": "misc"}],
    )
    instance.round_number = 7
    resolve_proposal(instance, first["id"], actor_uid=uid, accepted=True, grant_reward=_grant_inventory_reward)
    resolve_proposal(instance, second["id"], actor_uid=uid, accepted=True, grant_reward=_grant_inventory_reward)
    late_snapshot = _snapshot_players(instance)
    assert late_snapshot[uid]["currency"]["amount"] == 20

    # Exercise the aggregate's real rollback path, not only the reconciliation
    # helper.  The persisted snapshot intentionally contains post-settlement
    # state, matching the late-payment edge case.
    instance.log.append({
        "round": 7,
        "actions": [],
        "gm_response": "late settlements",
        "round_start_snapshot": late_snapshot,
    })
    instance.round_number = 8
    assert await instance.rollback_last_round() == 7

    assert instance.get_character_sheet(uid)["currency"]["amount"] == 30
    assert instance.get_character_sheet(uid)["gold"] == 30
    assert instance.get_character_sheet(uid)["inventory"] == []
    assert first["status"] == second["status"] == "pending"
    assert {item["id"] for item in pending_proposals(instance)} == {first["id"], second["id"]}
    assert all(tx["status"] == "reversed" for tx in economy_state.state(instance)["transactions"])

    registry = GameRegistry(tmp_path / "saves")
    registry.register(instance)
    await registry.save(instance)
    registry._instances.clear()
    recovered = await registry.load(instance.game_key)
    assert recovered is not None
    assert recovered.get_character_sheet(uid)["currency"]["amount"] == 30
    assert recovered.get_character_sheet(uid)["inventory"] == []
    assert {item["id"] for item in pending_proposals(recovered)} == {first["id"], second["id"]}

    # Retrying both reopened proposals charges and grants exactly once.
    resolve_proposal(recovered, first["id"], actor_uid=uid, accepted=True, grant_reward=_grant_inventory_reward)
    resolve_proposal(recovered, second["id"], actor_uid=uid, accepted=True, grant_reward=_grant_inventory_reward)
    assert recovered.get_character_sheet(uid)["currency"]["amount"] == 20
    assert [item["name"] for item in recovered.get_character_sheet(uid)["inventory"]] == ["药水", "绳索"]
    assert sum(tx["status"] == "committed" for tx in economy_state.state(recovered)["transactions"]) == 2


def test_removing_party_member_cancels_their_unresolved_proposal() -> None:
    instance = _instance()
    proposal = queue_proposal(
        instance,
        kind="payment",
        source="gm_manual",
        payer_uid="p2",
        recipient_uid="gm",
        amount=10,
    )
    effect_group = queue_effect_group(
        instance,
        [proposal],
        {"state_update": {"scene_change": "付费区域"}},
    )

    cancel_proposals_for_player(instance, "p2")

    assert proposal["status"] == "cancelled"
    assert proposal["resolution_code"] == "PLAYER_REMOVED"
    assert proposal not in pending_proposals(instance)
    assert effect_group is not None
    assert effect_group["status"] == "discarded"
    assert "effects" not in effect_group
    assert economy_state.state(instance)["outcomes"][-1]["status"] == "cancelled"


def test_declining_payment_discards_deferred_narrative_effects() -> None:
    instance = _instance()
    proposal = queue_proposal(
        instance,
        kind="payment",
        source="gm_manual",
        payer_uid="gm",
        recipient_uid="gm",
        amount=10,
        reason="购买通行许可",
    )
    effect_group = queue_effect_group(
        instance,
        [proposal],
        {
            "state_update": {
                "scene_change": "城门内",
                "loot": [{"player": "gm", "item": "通行许可"}],
            },
            "confirmed": ["已经进入城内"],
        },
    )

    result = resolve_proposal(
        instance,
        proposal["id"],
        actor_uid="gm",
        accepted=False,
    )

    assert result["ok"] is True
    assert result["outcome"]["status"] == "declined"
    assert result["outcome"]["effects_status"] == "discarded"
    assert instance.get_character_sheet("gm")["currency"]["amount"] == 30
    assert effect_group is not None
    assert effect_group["status"] == "discarded"
    assert "effects" not in effect_group


def test_multiple_proposals_form_one_all_or_nothing_effect_barrier() -> None:
    instance = _instance()
    first = queue_proposal(
        instance,
        kind="payment",
        source="gm_manual",
        payer_uid="gm",
        recipient_uid="gm",
        amount=3,
    )
    second = queue_proposal(
        instance,
        kind="payment",
        source="gm_manual",
        payer_uid="p2",
        recipient_uid="p2",
        amount=4,
    )
    group = queue_effect_group(
        instance,
        [first, second],
        {"state_update": {"scene_change": "队伍共同进入的区域"}},
    )

    first_result = resolve_proposal(
        instance, first["id"], actor_uid="gm", accepted=True,
    )
    second_result = resolve_proposal(
        instance, second["id"], actor_uid="p2", accepted=True,
    )

    assert group is not None
    assert first_result.get("effect_group") is None
    assert first_result["outcome"]["effects_status"] == "pending"
    assert second_result["effect_group"]["id"] == group["id"]
    assert group["status"] == "ready"


@pytest.mark.asyncio


@pytest.mark.asyncio


async def test_private_payment_outcome_does_not_leak_into_party_log(web_api) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Private Economy",
        players=[
            {"character_name": "One", "attributes": {"str": 10}, "gold": 20},
            {"character_name": "Two", "attributes": {"str": 10}, "gold": 20},
        ],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    payer_uid, other_uid = list(instance.players)
    instance.gm_uid = payer_uid
    instance.append_log_entry({
        "round": instance.round_number,
        "actions": [],
        "gm_response": "一次私下报价。",
        "state_changes": [],
    })
    proposal = queue_proposal(
        instance,
        kind="payment",
        source="gm_manual",
        payer_uid=payer_uid,
        recipient_uid=payer_uid,
        amount=2,
        reason="不应公开的私下报价",
        visibility="private",
    )

    result = await api.resolve_payment(
        created["game_key"], proposal["id"], False, payer_uid,
    )

    assert result["ok"] is True
    assert "economy_resolutions" not in instance.log[-1]
    assert not any("私下报价" in item for item in instance.log[-1]["state_changes"])
    assert private_channels.private_log(instance)[payer_uid][-1]["kind"] == "economy_resolution"
    assert other_uid not in private_channels.private_log(instance)


@pytest.mark.asyncio
async def test_purchase_settlement_is_party_visible_even_for_legacy_private_outcome(web_api) -> None:
    """购买结算不能落入角色感知；旧的 private 标记也要升级为公开事件。"""
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Public Purchase Settlement",
        players=[{"character_name": "Buyer", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    instance.append_log_entry({
        "round": instance.round_number,
        "actions": [],
        "gm_response": "商人提出交易。",
        "state_changes": [],
    })

    characters._record_economy_outcome_in_round(instance, {
        "kind": "purchase",
        "visibility": "private",
        "status": "committed",
        "effects_status": "committed",
        "amount": 5,
        "reason": "购买通行证",
        "round": instance.round_number,
        "id": "legacy-purchase-outcome",
    })

    assert any("购买通行证" in item for item in instance.log[-1]["state_changes"])
    assert not private_channels.private_log(instance)


@pytest.mark.asyncio


async def test_payment_decision_commits_or_discards_linked_effects(web_api) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Decision Barrier",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    instance.append_log_entry({
        "round": instance.round_number,
        "actions": [],
        "gm_response": "商人提出交易。",
        "state_changes": [],
    })
    accepted = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=5,
        reason="购买城门通行证",
        visibility="party",
    )
    accepted_group = queue_effect_group(
        instance,
        [accepted],
        {
            "state_update": {
                "scene_change": "城门内",
                "loot": [{"player": uid, "item": "城门通行证"}],
            },
            "confirmed": ["已经取得城门通行证"],
            "xp_rewards": {uid: 7},
        },
    )

    committed = await api.resolve_payment(
        created["game_key"], accepted["id"], True, uid,
    )

    assert committed["effects_committed"] is True
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 15
    assert narrative_notes.scene(instance) == "城门内"
    sheet = instance.get_character_sheet(uid)
    owned_items = [
        item
        for field in ("inventory", "key_items", "equipment")
        for item in sheet.get(field, [])
        if isinstance(item, dict)
    ]
    assert any(item.get("name") == "城门通行证" for item in owned_items)
    assert "已经取得城门通行证" in narrative_notes.confirmed_items(instance)
    assert instance.get_character_sheet(uid)["xp"] == 7
    assert accepted_group is not None
    assert next(
        item for item in economy_state.state(instance)["effect_groups"]
        if item["id"] == accepted_group["id"]
    )["status"] == "committed"
    assert instance.log[-1]["economy_resolutions"][-1]["status"] == "committed"

    declined = queue_proposal(
        instance,
        kind="payment",
        source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=4,
        reason="乘坐马车",
        visibility="party",
    )
    declined_group = queue_effect_group(
        instance,
        [declined],
        {"state_update": {"scene_change": "远方驿站"}},
    )

    rejected = await api.resolve_payment(
        created["game_key"], declined["id"], False, uid,
    )

    assert rejected["accepted"] is False
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 15
    assert narrative_notes.scene(instance) == "城门内"
    assert declined_group is not None
    discarded_group = next(
        item for item in economy_state.state(instance)["effect_groups"]
        if item["id"] == declined_group["id"]
    )
    assert discarded_group["status"] == "discarded"
    assert "effects" not in discarded_group
    assert instance.log[-1]["economy_resolutions"][-1]["status"] == "declined"


@pytest.mark.asyncio


async def test_effect_failure_rolls_back_the_whole_economy_decision(
    web_api,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Atomic Economy",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    proposal = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=5,
        reason="购买通行证",
        visibility="party",
    )
    group = queue_effect_group(
        instance,
        [proposal],
        {"state_update": {"scene_change": "收费区内"}},
    )
    original_apply = api._character_dependencies.apply_economy_effects

    async def fail_after_partial_mutation(staged, effects):
        staged.set_scene("不应提交的半成品场景")
        raise RuntimeError("fault injection after partial effect")

    api._character_dependencies = replace(
        api._character_dependencies,
        apply_economy_effects=fail_after_partial_mutation,
    )
    failed = await api.resolve_payment(
        created["game_key"], proposal["id"], True, uid,
    )

    assert failed["error_code"] == "EFFECT_COMMIT_FAILED"
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 20
    assert narrative_notes.scene(instance) != "不应提交的半成品场景"
    assert proposal["status"] == "pending"
    assert economy_state.state(instance)["transactions"] == []
    assert economy_state.state(instance)["outcomes"] == []
    assert group is not None and group["status"] == "pending"

    api._character_dependencies = replace(
        api._character_dependencies,
        apply_economy_effects=original_apply,
    )
    retried = await api.resolve_payment(
        created["game_key"], proposal["id"], True, uid,
    )

    assert retried["ok"] is True
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 15
    assert narrative_notes.scene(instance) == "收费区内"
    assert len(economy_state.state(instance)["transactions"]) == 1
    assert next(
        item for item in economy_state.state(instance)["effect_groups"]
        if item["id"] == group["id"]
    )["status"] == "committed"


@pytest.mark.asyncio


async def test_economy_scene_image_starts_only_after_authoritative_save(
    web_api,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Atomic Economy Scene Image",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    media.replace_scene_image(instance, {"kind": "upload", "asset_id": "old-scene"})
    proposal = queue_proposal(
        instance,
        kind="purchase",
                source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=4,
        reason="进入雾港",
    )
    queue_effect_group(instance, [proposal], {
        "state_update": {"scene_change": "雾港码头"},
        "scene_image_prompt": "misty harbor at dusk",
    })
    schedule_calls: list[dict] = []

    def schedule_scene(_instance, payload):
        schedule_calls.append(dict(payload))
        return object()

    original = api._character_dependencies

    async def fail_authoritative_save(_instance):
        raise OSError("fault before scene image scheduling")

    api._character_dependencies = replace(
        original,
        schedule_economy_scene_image=schedule_scene,
        games=replace(original.games, save_instance=fail_authoritative_save),
    )
    with pytest.raises(OSError, match="before scene image"):
        await api.resolve_payment(created["game_key"], proposal["id"], True, uid)

    assert schedule_calls == []
    assert media.scene_image(instance) == {"kind": "upload", "asset_id": "old-scene"}
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 20

    api._character_dependencies = replace(
        original,
        schedule_economy_scene_image=schedule_scene,
    )
    committed = await api.resolve_payment(
        created["game_key"], proposal["id"], True, uid,
    )
    duplicate = await api.resolve_payment(
        created["game_key"], proposal["id"], True, uid,
    )

    assert committed["ok"] is True
    assert committed["scene_image_scheduled"] is True
    assert duplicate["code"] == "ALREADY_RESOLVED"
    assert schedule_calls == [{
        "scene_image_prompt": "misty harbor at dusk",
        "state_update": {"scene_change": "雾港码头"},
    }]


@pytest.mark.asyncio


async def test_economy_memory_outbox_closes_save_crash_window(
    web_api,
    tmp_path,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    memory = MemoryStore(tmp_path / "economy-memory.db")
    memory.open()
    try:
        created = await api.create_game(
            "template_world",
            "Economy Memory Outbox",
            players=[{
                "character_name": "Hero",
                "attributes": {"str": 10},
                "gold": 20,
            }],
        )
        instance = registry.get(api._parse_key(created["game_key"]))
        uid = next(iter(instance.players))
        instance.gm_uid = uid
        original_dependencies = api._character_dependencies
        memory_dependencies = replace(
            original_dependencies,
            apply_economy_memory=memory.apply_economy_delta,
            reverse_economy_memory=memory.reverse_economy_delta,
        )
        api._character_dependencies = memory_dependencies

        proposal = queue_proposal(
            instance,
            kind="payment",
            source="gm_manual",
            payer_uid=uid,
            recipient_uid=uid,
            amount=3,
            reason="读取密函",
        )
        group = queue_effect_group(instance, [proposal], {
            "memory_delta": {
                "add": [{
                    "entity": "密函",
                    "relation": "内容",
                    "value": "北门午夜开启",
                    "confidence": 1.0,
                }],
                "update": [],
                "forget": [],
            },
        })
        assert group is not None

        async def fail_authoritative_save(_instance):
            raise OSError("fault before authoritative game save")

        api._character_dependencies = replace(
            memory_dependencies,
            games=replace(
                memory_dependencies.games,
                save_instance=fail_authoritative_save,
            ),
        )
        with pytest.raises(OSError, match="authoritative game save"):
            await api.resolve_payment(
                created["game_key"], proposal["id"], True, uid,
            )

        live_proposal = next(
            item for item in economy_state.state(instance)["proposals"]
            if item["id"] == proposal["id"]
        )
        assert live_proposal["status"] == "pending"
        assert instance.get_character_sheet(uid)["currency"]["amount"] == 20
        assert memory.list_entries(instance.memory_namespace, viewer_is_gm=True) == []

        api._character_dependencies = memory_dependencies
        committed = await api.resolve_payment(
            created["game_key"], proposal["id"], True, uid,
        )
        assert committed["external_effects_committed"] is True
        assert len(memory.list_entries(instance.memory_namespace, viewer_is_gm=True)) == 1
        assert pending_memory_deliveries(instance) == []

        second = queue_proposal(
            instance,
            kind="payment",
            source="gm_manual",
            payer_uid=uid,
            recipient_uid=uid,
            amount=2,
            reason="读取第二封密函",
        )
        second_group = queue_effect_group(instance, [second], {
            "memory_delta": {
                "add": [{
                    "entity": "第二封密函",
                    "relation": "内容",
                    "value": "钟响后撤离",
                    "confidence": 1.0,
                }],
                "update": [],
                "forget": [],
            },
        })
        assert second_group is not None
        save_calls = 0

        async def fail_delivery_receipt_save(target):
            nonlocal save_calls
            save_calls += 1
            if save_calls == 1:
                await registry.save(target)
                return
            raise OSError("fault after external memory delivery")

        api._character_dependencies = replace(
            memory_dependencies,
            games=replace(
                memory_dependencies.games,
                save_instance=fail_delivery_receipt_save,
            ),
        )
        with pytest.raises(OSError, match="after external memory delivery"):
            await api.resolve_payment(
                created["game_key"], second["id"], True, uid,
            )
        assert len(memory.list_entries(instance.memory_namespace, viewer_is_gm=True)) == 2

        recovered_registry = GameRegistry(registry.save_dir)
        recovered = await recovered_registry.load(instance.game_key)
        assert recovered is not None
        assert len(pending_memory_deliveries(recovered)) == 1
        recovery_dependencies = replace(
            memory_dependencies,
            games=replace(
                memory_dependencies.games,
                get_instance=recovered_registry.get,
                save_instance=recovered_registry.save,
            ),
        )
        assert await characters.drain_economy_outbox(
            recovery_dependencies, recovered,
        ) is True
        assert pending_memory_deliveries(recovered) == []
        assert len(memory.list_entries(recovered.memory_namespace, viewer_is_gm=True)) == 2
    finally:
        memory.close()


@pytest.mark.asyncio


async def test_delivered_economy_memory_is_reversed_with_round(
    web_api,
    tmp_path,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    memory = MemoryStore(tmp_path / "economy-memory-reversal.db")
    memory.open()
    try:
        created = await api.create_game(
            "template_world",
            "Economy Memory Reversal",
            players=[{
                "character_name": "Hero",
                "attributes": {"str": 10},
                "gold": 20,
            }],
        )
        instance = registry.get(api._parse_key(created["game_key"]))
        uid = next(iter(instance.players))
        instance.gm_uid = uid
        await memory.apply_delta(instance.memory_namespace, {
            "add": [{
                "entity": "通行证",
                "relation": "持有状态",
                "value": "尚未取得",
                "confidence": 1.0,
            }],
            "update": [],
            "forget": [],
        }, 0)
        dependencies = replace(
            api._character_dependencies,
            apply_economy_memory=memory.apply_economy_delta,
            reverse_economy_memory=memory.reverse_economy_delta,
        )
        api._character_dependencies = dependencies
        proposal = queue_proposal(
            instance,
            kind="purchase",
                        source="gm_manual",
            payer_uid=uid,
            recipient_uid=uid,
            amount=3,
            reason="购买通行证",
        )
        queue_effect_group(instance, [proposal], {
            "memory_delta": {
                "add": [],
                "update": [{
                    "entity": "通行证",
                    "relation": "持有状态",
                    "value": "已经取得",
                    "confidence": 1.0,
                }],
                "forget": [],
            },
        })
        committed = await api.resolve_payment(
            created["game_key"], proposal["id"], True, uid,
        )

        assert committed["external_effects_committed"] is True
        assert memory.list_entries(instance.memory_namespace, viewer_is_gm=True)[0]["value"] == "已经取得"
        delivery = economy_state.state(instance)["external_effects_outbox"][0]
        assert delivery["status"] == "delivered"

        async def fail_reversal_receipt_save(_instance):
            raise OSError("fault after external memory reversal")

        failing_dependencies = replace(
            dependencies,
            games=replace(
                dependencies.games,
                save_instance=fail_reversal_receipt_save,
            ),
        )
        api._character_dependencies = failing_dependencies
        instance.log.append({"round": instance.round_number})
        with pytest.raises(OSError, match="after external memory reversal"):
            await api.rollback_round(created["game_key"])

        restored = memory.list_entries(instance.memory_namespace, viewer_is_gm=True)
        assert len(restored) == 1
        assert restored[0]["value"] == "尚未取得"

        recovered_registry = GameRegistry(registry.save_dir)
        recovered = await recovered_registry.load(instance.game_key)
        assert recovered is not None
        assert len(pending_memory_reversals(recovered)) == 1
        recovery_dependencies = replace(
            dependencies,
            games=replace(
                dependencies.games,
                get_instance=recovered_registry.get,
                save_instance=recovered_registry.save,
            ),
        )
        assert await characters.drain_economy_outbox(
            recovery_dependencies, recovered,
        ) is True
        recovered_delivery = economy_state.state(recovered)["external_effects_outbox"][0]
        assert recovered_delivery["status"] == "reversed"
        assert pending_memory_deliveries(recovered) == []
        assert pending_memory_reversals(recovered) == []
        assert await characters.drain_economy_outbox(
            recovery_dependencies, recovered,
        ) is True
    finally:
        memory.close()


@pytest.mark.asyncio


async def test_private_reward_and_payment_stay_out_of_public_gm_context(
    web_api,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Private Economy Projection",
        players=[
            {"character_name": "GM", "attributes": {"str": 10}, "gold": 20},
            {"character_name": "Agent", "attributes": {"str": 10}, "gold": 20},
        ],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    gm_uid, agent_uid = list(instance.players)
    instance.gm_uid = gm_uid
    reward = queue_proposal(
        instance,
        kind="reward",
        recipient_uid=agent_uid,
        amount=3,
        approval_policy="gm",
        reason="秘密线人奖励-不可公开",
        visibility="private",
    )
    payment = queue_proposal(
        instance,
        kind="payment",
        source="gm_manual",
        payer_uid=gm_uid,
        recipient_uid=agent_uid,
        amount=2,
        reason="秘密转账-不可公开",
        visibility="private",
    )

    assert (await api.resolve_payment(
        created["game_key"], reward["id"], True, gm_uid,
    ))["ok"] is True
    assert (await api.resolve_payment(
        created["game_key"], payment["id"], True, gm_uid,
    ))["ok"] is True
    context = await build_context(instance, "SYSTEM", [], "继续")

    assert "秘密线人奖励-不可公开" not in context
    assert "秘密转账-不可公开" not in context
    assert any(
        "秘密线人奖励" in item.get("text", "")
        for item in private_channels.private_log(instance)[agent_uid]
    )
    assert any(
        "秘密转账" in item.get("text", "")
        for item in private_channels.private_log(instance)[agent_uid]
    )


@pytest.mark.asyncio


async def test_in_flight_narration_keeps_output_when_pending_proposal_resolves(
    web_api,
    monkeypatch,
) -> None:
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Decision Race",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    await instance.activate()
    await instance.start_round()
    await instance.add_action(uid, "我等待商人的答复")
    assert await instance.try_advance() is True
    instance.complete_round_check_preparation()
    proposal = queue_purchase_offer(
        instance,
        payer_uid=uid,
        amount=3,
        items=["商人的旧报价"],
        source="gm_manual",
    )
    entered = asyncio.Event()
    release = asyncio.Event()

    async def delayed_call(*, system_prompt, user_message, **kwargs):
        entered.set()
        await release.wait()
        return LLMResponse(
            content="这条叙事已经过期。\n---\nSCENE:错误场景\nLOOT:%s:商人的旧报价" % uid,
            narration="这条叙事已经过期。",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=8,
            is_narration_only=False,
            provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", delayed_call)
    processing = asyncio.create_task(api._handler.process_round(instance))
    await asyncio.wait_for(entered.wait(), timeout=10)
    declined = await api.resolve_payment(
        created["game_key"], proposal["id"], False, uid,
    )
    assert declined["ok"] is True
    release.set()

    narration, private = await processing

    # 结算既有提案（玩家在生成期间确认/拒绝自己的弹窗）不使叙事过期。
    assert narration == "这条叙事已经过期。"
    assert private == {}
    assert any(entry.get("gm_response") == "这条叙事已经过期。" for entry in instance.log)
    assert not any(
        item.get("name") == "商人的旧报价"
        for item in instance.get_character_sheet(uid).get("inventory", [])
    )


@pytest.mark.asyncio
async def test_in_flight_narration_is_discarded_after_rollback(
    web_api,
    monkeypatch,
) -> None:
    """回滚类迁移（结算回滚 reopen / reverse）仍必须在生成后丢弃叙事。"""
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Rollback Race",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    await instance.activate()
    await instance.start_round()
    await instance.add_action(uid, "我等待商人的答复")
    assert await instance.try_advance() is True
    instance.complete_round_check_preparation()
    settled = queue_proposal(
        instance,
        kind="payment",
        source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=3,
        reason="已结算的旧付款",
    )
    committed = await api.resolve_payment(created["game_key"], settled["id"], True, uid)
    assert committed["ok"] is True

    entered = asyncio.Event()
    release = asyncio.Event()

    async def delayed_call(*, system_prompt, user_message, **kwargs):
        entered.set()
        await release.wait()
        return LLMResponse(
            content="这条叙事已经过期。\n---\nSCENE:错误场景",
            narration="这条叙事已经过期。",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=8,
            is_narration_only=False,
            provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", delayed_call)
    processing = asyncio.create_task(api._handler.process_round(instance))
    await asyncio.wait_for(entered.wait(), timeout=10)
    # 生成期间回滚本轮：committed -> pending（结算回滚 reopen），必须判过期。
    reverse_round_economy(instance, instance.round_number)
    release.set()

    # 过期叙事按"本轮未处理"上报，不再返回一个空正文的成功回合。
    with pytest.raises(RoundNotProcessed) as rejected:
        await processing

    assert rejected.value.reason == "stale"
    assert narrative_notes.scene(instance) != "错误场景"
    assert not any(entry.get("gm_response") == "这条叙事已经过期。" for entry in instance.log)


@pytest.mark.asyncio


async def test_in_flight_check_plan_is_discarded_after_economy_decision(
    web_api,
    monkeypatch,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Planner Decision Race",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    instance.gm_uid = uid
    await instance.activate()
    await instance.start_round()
    await instance.add_action(uid, "我用力量推开石门", selected_attribute="str")
    assert await instance.try_advance() is True
    proposal = queue_purchase_offer(
        instance,
        payer_uid=uid,
        amount=1,
        items=["旧报价"],
        source="gm_manual",
    )
    entered = asyncio.Event()
    release = asyncio.Event()
    calls_before = session_stats.total_llm_calls(instance)

    async def delayed_plan(target, rule, client, *, narrative_checks=False, scene_view=None, projection=None):
        entered.set()
        await release.wait()
        return [(
            target.action_queue[0],
            {
                "check_id": "stale-check",
                "required": True,
                "actor_uid": uid,
                "dice_system": "d20",
                "attribute": "str",
                "target": 10,
            },
        )], {"available": True, "skipped": False, "total_tokens": 7}

    monkeypatch.setattr("src.commands.round_checks.plan_round_checks", delayed_plan)
    planning = asyncio.create_task(api._handler.prepare_round_checks_ai(instance))
    await asyncio.wait_for(entered.wait(), timeout=10)
    declined = await api.resolve_payment(
        created["game_key"], proposal["id"], False, uid,
    )
    assert declined["ok"] is True
    release.set()

    checks = await planning

    # 结算既有提案不使规划过期：检定计划与经济提案（economy_offers）都保留。
    assert len(checks) == 1
    assert checks_module.round_checks_prepared(instance) is True
    assert "check_request" in instance.action_queue[0]
    assert session_stats.total_llm_calls(instance) > calls_before


@pytest.mark.asyncio


async def test_restart_rejects_old_payment_waiting_during_candidate_generation(
    web_api,
    monkeypatch,
) -> None:
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Restart Payment Race",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 20}],
    )
    old_instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(old_instance.players))
    old_instance.gm_uid = uid
    proposal = queue_proposal(
        old_instance,
        kind="payment",
        source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=5,
        reason="重开期间支付",
    )
    entered = asyncio.Event()
    release = asyncio.Event()

    async def delayed_opening(*, system_prompt, user_message, **kwargs):
        entered.set()
        await release.wait()
        return LLMResponse(
            content="新开场。",
            narration="新开场。",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=5,
            is_narration_only=True,
            provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", delayed_opening)
    restarting = asyncio.create_task(api.restart_game(created["game_key"]))
    await asyncio.wait_for(entered.wait(), timeout=10)
    payment = asyncio.create_task(
        api.resolve_payment(created["game_key"], proposal["id"], True, uid)
    )
    await asyncio.sleep(0)
    assert payment.done() is False
    release.set()
    assert (await restarting)["ok"] is True
    paid = await payment
    assert paid["ok"] is False
    assert paid["error_code"] == "STALE_RUN"

    restarted = registry.get(api._parse_key(created["game_key"]))
    assert restarted is not old_instance
    assert restarted.get_character_sheet(uid)["currency"]["amount"] == 20
    with pytest.raises(RuntimeError, match="stale game instance"):
        await registry.save(old_instance)
    recovered = await GameRegistry(registry.save_dir).load(restarted.game_key)
    assert recovered is not None
    assert recovered.run_id == restarted.run_id
    assert recovered.get_character_sheet(uid)["currency"]["amount"] == 20


@pytest.mark.asyncio


async def test_restart_opening_character_effect_survives(web_api, monkeypatch) -> None:
    api, _lorebook, registry, llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Restart Opening Effect",
        players=[{
            "character_name": "Hero",
            "attributes": {"str": 10},
            "gold": 20,
            "mana": 12,
            "max_mana": 12,
        }],
    )
    old_instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(old_instance.players))
    old_instance.get_character_sheet(uid).update({"mana": 12, "max_mana": 12})

    async def opening_with_character_effects(*, system_prompt, user_message, **kwargs):
        return LLMResponse(
            content=(
                "Hero 在风暴中醒来。\n---\n"
                f"HP:{uid}:-3\n"
                f"MANA:{uid}:-2\n"
                "SCENE:风暴海岸"
            ),
            narration="Hero 在风暴中醒来。",
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=8,
            is_narration_only=False,
            provider_used="fake",
        )

    monkeypatch.setattr(llm, "call", opening_with_character_effects)
    result = await api.restart_game(created["game_key"])
    restarted = registry.get(api._parse_key(created["game_key"]))
    sheet = restarted.get_character_sheet(uid)

    assert result["ok"] is True
    assert sheet["hp"] == sheet["max_hp"] - 3
    assert sheet["mana"] == 10
    assert narrative_notes.scene(restarted) == "风暴海岸"


@pytest.mark.asyncio


async def test_restart_rotates_run_and_memory_but_preserves_character_assets(web_api) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Lifecycle",
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": 23}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    sheet = instance.get_character_sheet(uid)
    sheet.update({"hp": 0, "deceased": True, "status": "downed", "death_saves": {"failure": 2}})
    old_run = instance.run_id
    old_namespace = instance.memory_namespace
    pending = queue_proposal(
        instance, kind="payment", payer_uid=uid, recipient_uid=uid, amount=2, source="gm_manual",
    )
    queue_effect_group(
        instance,
        [pending],
        {"state_update": {"scene_change": "不应进入的场景"}},
    )
    declined = queue_proposal(
        instance, kind="payment", payer_uid=uid, recipient_uid=uid, amount=1, source="gm_manual",
    )
    resolve_proposal(
        instance, declined["id"], actor_uid=uid, accepted=False,
    )
    instance.append_log_entry({
        "round": 99,
        "actions": [],
        "gm_response": "previous-run-only",
    })
    await registry.save(instance)

    result = await api.restart_game(created["game_key"])
    restarted = registry.get(api._parse_key(created["game_key"]))

    assert result["ok"] is True
    assert restarted.run_id != old_run
    assert restarted.memory_namespace != old_namespace
    assert restarted.get_character_sheet(uid)["currency"]["amount"] == 23
    assert restarted.get_character_sheet(uid)["hp"] == restarted.get_character_sheet(uid)["max_hp"]
    assert restarted.get_character_sheet(uid).get("deceased") is False
    assert "death_saves" not in restarted.get_character_sheet(uid)
    assert pending_proposals(restarted) == []
    assert economy_state.state(restarted)["transactions"] == []
    assert economy_state.state(restarted)["effect_groups"] == []
    assert economy_state.state(restarted)["outcomes"] == []
    recovered = await GameRegistry(registry.save_dir).load(restarted.game_key)
    assert recovered is not None
    assert recovered.run_id == restarted.run_id
    assert all(
        entry.get("gm_response") != "previous-run-only"
        for entry in recovered.log
    )

    reset_pending = queue_proposal(
        restarted,
        kind="payment",
        source="gm_manual",
        payer_uid=uid,
        recipient_uid=uid,
        amount=2,
    )
    queue_effect_group(
        restarted,
        [reset_pending],
        {"state_update": {"scene_change": "重置后不应出现"}},
    )
    reset_run = restarted.run_id
    reset_result = await api.reset_game(created["game_key"])
    reset_instance = registry.get(api._parse_key(created["game_key"]))

    assert reset_result["ok"] is True
    assert reset_instance.run_id != reset_run
    assert reset_instance.players == {}
    assert pending_proposals(reset_instance) == []
    assert economy_state.state(reset_instance)["proposals"] == []
    assert economy_state.state(reset_instance)["transactions"] == []
    assert economy_state.state(reset_instance)["effect_groups"] == []
    assert economy_state.state(reset_instance)["outcomes"] == []


async def _hold_historical_rewrite(instance, entered, release) -> None:
    async with instance.historical_rewrite() as acquired:
        assert acquired is True
        async with instance._process_lock:
            entered.set()
            await release.wait()


async def _gated_game(web_api, name: str, *, gold: int = 20):
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world", name,
        players=[{"character_name": "Hero", "attributes": {"str": 10}, "gold": gold}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    return api, registry, created, instance, next(iter(instance.players))


@pytest.mark.asyncio


async def test_payment_cannot_interleave_with_swipe_rewrite(web_api) -> None:
    api, _registry, created, instance, uid = await _gated_game(web_api, "Payment Gate")
    proposal = queue_proposal(instance, source="gm_manual", kind="payment", payer_uid=uid, recipient_uid=uid, amount=5)
    before = deepcopy(economy_state.state(instance))
    entered, release = asyncio.Event(), asyncio.Event()
    rewrite = asyncio.create_task(_hold_historical_rewrite(instance, entered, release))
    await asyncio.wait_for(entered.wait(), timeout=10)
    result = await asyncio.wait_for(api.resolve_payment(created["game_key"], proposal["id"], True, uid), 1)
    assert result["error_code"] == "REWRITE_IN_PROGRESS"
    assert economy_state.state(instance) == before
    assert instance.get_character_sheet(uid)["currency"]["amount"] == 20
    release.set()
    await asyncio.wait_for(rewrite, 1)


@pytest.mark.asyncio


async def test_pending_dice_confirmation_is_rejected_during_swipe(web_api) -> None:
    api, _registry, created, instance, uid = await _gated_game(web_api, "Dice Gate")
    await instance.activate()
    await instance.start_round()
    await instance.add_action(uid, "尝试开锁", dice_pending=True, dice_system="d20", check_request={"dice_system": "d20", "dc": 10})
    before_action, before_ready = deepcopy(instance.action_queue[0]), set(instance.ready_players)
    entered, release = asyncio.Event(), asyncio.Event()
    rewrite = asyncio.create_task(_hold_historical_rewrite(instance, entered, release))
    await asyncio.wait_for(entered.wait(), timeout=10)
    result = await asyncio.wait_for(api.resolve_pending_dice_for_game(created["game_key"], uid, "player"), 1)
    assert result["code"] == "REWRITE_IN_PROGRESS"
    assert instance.action_queue[0] == before_action
    assert instance.ready_players == before_ready
    release.set()
    await asyncio.wait_for(rewrite, 1)


@pytest.mark.asyncio


async def test_gm_resource_change_is_rejected_during_swipe(web_api) -> None:
    api, _registry, created, instance, _uid = await _gated_game(web_api, "GM Gate")
    before = deepcopy(instance.players)
    entered, release = asyncio.Event(), asyncio.Event()
    rewrite = asyncio.create_task(_hold_historical_rewrite(instance, entered, release))
    await asyncio.wait_for(entered.wait(), timeout=10)
    result = await asyncio.wait_for(api.gm_command(created["game_key"], "给Hero加金币5"), 1)
    assert result["code"] == "REWRITE_IN_PROGRESS"
    assert instance.players == before
    release.set()
    await asyncio.wait_for(rewrite, 1)


@pytest.mark.asyncio


async def test_character_update_is_rejected_during_swipe(web_api) -> None:
    api, _registry, created, instance, uid = await _gated_game(web_api, "Character Gate")
    before = deepcopy(instance.players[uid])
    entered, release = asyncio.Event(), asyncio.Event()
    rewrite = asyncio.create_task(_hold_historical_rewrite(instance, entered, release))
    await asyncio.wait_for(entered.wait(), timeout=10)
    result = await asyncio.wait_for(api.update_character(created["game_key"], uid, {"background": "changed"}), 1)
    assert result["error_code"] == "REWRITE_IN_PROGRESS"
    assert instance.players[uid] == before
    release.set()
    await asyncio.wait_for(rewrite, 1)
