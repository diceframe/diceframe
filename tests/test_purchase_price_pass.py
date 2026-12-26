"""购买意图单次识别与 loot 数量回归。

覆盖三层契约：
1. loot 物品串的 "xN" 数量后缀解析与同名堆叠（x5 x1 脏数据不再产生）；
2. 无价购买意图只在回合内存中存在：同轮 LOOT 拦截，不复活 ADR 0002
   已删除的 purchase_request 持久化实体；叙事后价格复检已按 ADR 0002
   修订（2026-09-05b）移除，GM 口述的价格由下一轮 planner 从
   recent_narration 报价，或由 GM 手动发起购买；
3. 端到端：玩家说"买五瓶回复药水"时，白拿货被拦、口述价格下一轮弹窗、
   付款后数量正确并入原有物品行。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.commands.check_planner import (
    normalize_economy_actions,
    plan_round_checks,
)
from src.engine.modules import economy_state
from src.commands.state_items import (
    append_inventory_item,
    classify_item,
    grant_classified_item,
    split_item_quantity,
    take_from_inventory,
)
from src.commands.tag_parser import parse_tag_state
from src.commands.economy_effects import unpriced_purchase_notice
from src.engine.economy import (
    filter_unconfirmed_purchase_grants,
    has_pending_identical_purchase,
    purchase_grant_ambiguity_snapshot,
    purchase_grant_protection_snapshot,
    queue_purchase_offer,
    resolve_proposal,
)
from src.engine.game_instance import GameInstance
from src.llm.client import LLMResponse

from webapi_harness import web_api  # noqa: F401


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "ablation", "bot"), gm_uid="gm")
    instance.players = {
        "p1": {"character_name": "尤落", "character_sheet": {}},
        "p2": {"character_name": "同伴", "character_sheet": {}},
    }
    return instance


# ---------- 1. 数量后缀解析与同名堆叠 ----------


def test_split_item_quantity_variants() -> None:
    assert split_item_quantity("回复药水x5") == ("回复药水", 5)
    assert split_item_quantity("回复药水×5") == ("回复药水", 5)
    assert split_item_quantity("地图 X2") == ("地图", 2)
    assert split_item_quantity("回复药水") == ("回复药水", 1)
    # 名字本身含 x 但结尾不是数量：不动。
    assert split_item_quantity("X战警手办") == ("X战警手办", 1)
    assert split_item_quantity("石头x") == ("石头x", 1)
    # 数量越界不剥离，保持原文。
    assert split_item_quantity("沙子x999") == ("沙子x999", 1)


def test_loot_tag_parses_qty_and_key_item_strips_suffix() -> None:
    data = parse_tag_state(
        "---\nLOOT:p1:回复药水x5\nKEY_ITEM:p1:下水道地图x1\nLOOT:p1:磨刀石"
    )
    loot = data["state_update"]["loot"]
    assert loot[0] == {"player": "p1", "item": "回复药水", "qty": 5}
    # 关键物品无数量语义，但后缀必须剥掉。
    assert loot[1] == {"player": "p1", "item": "下水道地图", "category": "key_item"}
    assert loot[2] == {"player": "p1", "item": "磨刀石", "qty": 1}


def test_append_inventory_item_never_merges_grants_and_keeps_effect() -> None:
    # S0-ID1：行 = 实例，跨行不再合并（通用层不知道哪类物品带规则状态）。
    # 已有行补号 inst-1，新授予自成一个实例，effect 留在新行上，不覆盖旧行。
    sheet: dict = {"inventory": [{"name": "回复药水", "qty": 2, "effect": "恢复10点HP"}]}
    append_inventory_item(sheet, "回复药水", qty=5)
    assert sheet["inventory"] == [
        {"name": "回复药水", "qty": 2, "effect": "恢复10点HP", "instance_id": "inst-1"},
        {"name": "回复药水", "qty": 5, "effect": "", "quality": "common",
         "instance_id": "inst-2"},
    ]
    # 授予方提供的 effect 写进新行。
    sheet2: dict = {"inventory": [{"name": "符纸", "qty": 1, "effect": ""}]}
    append_inventory_item(sheet2, "符纸", effect="绘制符箓消耗", qty=2)
    assert [row["qty"] for row in sheet2["inventory"]] == [1, 2]
    assert sheet2["inventory"][1]["effect"] == "绘制符箓消耗"
    # 不同品类也不合并。
    sheet3: dict = {"inventory": [{"name": "精钢剑", "qty": 1, "category": "equipment"}]}
    append_inventory_item(sheet3, "精钢剑", qty=1)
    assert len(sheet3["inventory"]) == 2


def test_append_inventory_item_keeps_distinct_instances_per_item_ref() -> None:
    # S0-ID1：无论有无 item_ref、ref 是否相同，每次授予都是新实例而不是并入旧行。
    ref_row = [{"name": "治疗药水", "qty": 1, "item_ref": "item:potion_of_healing"}]
    append_inventory_item({"inventory": ref_row}, "治疗药水", qty=2,
                          item_ref="item:potion_of_healing")
    assert [row["qty"] for row in ref_row] == [1, 2]
    assert [row["instance_id"] for row in ref_row] == ["inst-1", "inst-2"]
    assert all(row["item_ref"] == "item:potion_of_healing" for row in ref_row)
    # 无身份旧行与带身份授予都各自成行，身份不互相覆盖。
    anonymous = [{"name": "治疗药水", "qty": 1}]
    append_inventory_item(
        {"inventory": anonymous}, "治疗药水", qty=1,
        item_ref="item:potion_of_healing",
    )
    assert len(anonymous) == 2
    assert "item_ref" not in anonymous[0]
    assert anonymous[1]["item_ref"] == "item:potion_of_healing"
    # 不同身份同样不合并。
    distinct = [{"name": "治疗药水", "qty": 1, "item_ref": "item:potion_a"}]
    append_inventory_item(
        {"inventory": distinct}, "治疗药水", qty=1, item_ref="item:potion_b",
    )
    assert len(distinct) == 2
    assert {row["item_ref"] for row in distinct} == {"item:potion_a", "item:potion_b"}


def test_take_from_inventory_matches_the_ref_that_counts_see() -> None:
    # inventory_ref_counts 把只带 item_key 的匿名行计成 item:<item_key>；
    # 取件必须认同一个口径，否则校验通过、掷骰通过、apply 阶段才失败。
    sheet: dict = {"inventory": [
        {"name": "Potion of Healing", "item_key": "potion_of_healing", "qty": 1},
    ]}
    entry = take_from_inventory(sheet, "", "item:potion_of_healing")
    assert entry is not None and entry["item_key"] == "potion_of_healing"
    assert sheet["inventory"] == []
    # 显式身份不同的行绝不被匿名回退误取。
    sheet2: dict = {"inventory": [
        {"name": "Potion", "qty": 1, "item_ref": "item:potion_b"},
        {"name": "Potion", "qty": 1, "item_key": "potion_of_healing"},
    ]}
    entry2 = take_from_inventory(sheet2, "", "item:potion_of_healing")
    assert entry2 is not None and entry2.get("item_key") == "potion_of_healing"
    assert len(sheet2["inventory"]) == 1
    assert sheet2["inventory"][0]["item_ref"] == "item:potion_b"


def test_grant_classified_item_qty_creates_own_stack_instance() -> None:
    # S0-ID1：一次授予 qty=5 是一捆的单个实例，不并入已有同名行。
    sheet: dict = {"inventory": [{"name": "回复药水", "qty": 2, "effect": "恢复10点HP"}]}
    grant_classified_item(sheet, "回复药水", classify_item("回复药水", {}), qty=5)
    assert len(sheet["inventory"]) == 2
    existing, granted = sheet["inventory"]
    assert existing["qty"] == 2
    assert granted["name"] == "回复药水" and granted["qty"] == 5
    assert existing["instance_id"] != granted["instance_id"]


# ---------- 2. 无价意图：内存态、复检、拦截 ----------


def test_normalize_economy_actions_keeps_unpriced_intents() -> None:
    instance = _instance()
    offers, unpriced, errors = normalize_economy_actions(instance, [
        {"type": "purchase", "player": "p1", "target": "回复药水",
         "quantity": 5, "price_source": "none"},
        {"type": "purchase", "player": "p1", "target": "长剑"},
        # 与第一条同 payer+target+quantity：去重。
        {"type": "purchase", "player": "尤落", "target": "回复药水",
         "quantity": 5, "price_source": "none"},
        {"type": "purchase", "player": "p2", "target": "口粮",
         "amount": 3, "unit": "unit", "price_source": "player_stated"},
        {"type": "purchase", "player": "p2", "target": "弓", "amount": 5},
    ])
    assert offers == [{
        "payer_uid": "p2", "amount": 3, "quantity": 1,
        "amount_scope": "total", "target": "口粮", "note": "",
    }]
    assert unpriced == [
        {"payer_uid": "p1", "target": "回复药水", "quantity": 5},
        {"payer_uid": "p1", "target": "长剑", "quantity": 1},
        # 有 amount 但 price_source 非法：价格不可结算 → 降级为 unpriced，
        # 购买意图不消失（fail-safe：可拒付，不可免费发货）。
        {"payer_uid": "p2", "target": "弓", "quantity": 1},
    ]
    assert errors == [
        "economy_actions[4] price_source='' 无效；已降级为 unpriced purchase intent",
    ]


def test_normalize_generic_unpriced_target_marks_ambiguous_delivery() -> None:
    instance = _instance()
    _, unpriced, errors = normalize_economy_actions(instance, [{
        "type": "purchase",
        "player": "p1",
        "target": "报纸",
        "price_source": "none",
    }])

    assert errors == []
    assert unpriced == [{
        "payer_uid": "p1",
        "target": "报纸",
        "quantity": 1,
        "ambiguous_target": True,
    }]


@pytest.mark.asyncio
async def test_plan_round_checks_reports_unpriced_intents() -> None:
    instance = _instance()
    instance.action_queue = [{"user_id": "p1", "text": "买五瓶回复药水"}]

    class _Client:
        async def call_tools(self, system_prompt, user_message, **kwargs):
            return SimpleNamespace(
                tool_calls=[{"name": "dice_checks", "arguments": {
                    "checks": [],
                    "economy_actions": [{
                        "type": "purchase", "player": "p1", "target": "回复药水",
                        "quantity": 5, "price_source": "none",
                    }],
                }}],
                total_tokens=1,
                provider_used="fake",
                native_tools=True,
            )

    _, metadata = await plan_round_checks(instance, None, _Client())
    assert metadata["economy_offers"] == []
    assert metadata["unpriced_purchase_intents"] == [
        {"payer_uid": "p1", "target": "回复药水", "quantity": 5},
    ]


def _tool_response(economy_actions: list) -> SimpleNamespace:
    return SimpleNamespace(
        tool_calls=[{"name": "dice_checks", "arguments": {
            "checks": [], "economy_actions": economy_actions,
        }}],
        total_tokens=1,
        provider_used="fake",
        native_tools=True,
    )


def test_filter_strips_unpriced_intent_items_only_with_kwarg() -> None:
    instance = _instance()
    data = {"state_update": {"loot": [
        {"player": "p1", "item": "回复药水", "qty": 5},
        {"player": "p1", "item": "磨刀石", "qty": 1},
        {"player": "p2", "item": "回复药水", "qty": 1},
    ]}}
    intents = [{"payer_uid": "p1", "target": "回复药水", "quantity": 5}]
    # 其他调用方（swipe / rollback）不传意图：行为与旧契约完全一致。
    assert filter_unconfirmed_purchase_grants(instance, data) == 0
    assert len(data["state_update"]["loot"]) == 3
    # 同轮无价意图：只拦付款人本人的同名授予。
    removed = filter_unconfirmed_purchase_grants(
        instance, data, unpriced_purchase_intents=intents,
    )
    assert removed == 1
    assert [entry["item"] for entry in data["state_update"]["loot"]] == ["磨刀石", "回复药水"]


def test_generic_unpriced_intent_blocks_unresolved_item_grants() -> None:
    instance = _instance()
    data = {"state_update": {"loot": [
        {"player": "p1", "item": "当日《新新新闻》", "qty": 1},
        {"player": "p2", "item": "护符", "qty": 1},
    ]}}
    intents = [{
        "payer_uid": "p1",
        "target": "报纸",
        "quantity": 1,
        "ambiguous_target": True,
    }]

    removed = filter_unconfirmed_purchase_grants(
        instance, data, unpriced_purchase_intents=intents,
    )

    assert removed == 1
    assert data["state_update"]["loot"] == [
        {"player": "p2", "item": "护符", "qty": 1},
    ]


def test_specific_unpriced_target_does_not_match_an_ascii_substring() -> None:
    instance = _instance()
    data = {"state_update": {"loot": [
        {"player": "p1", "item": "spring", "qty": 1},
    ]}}
    removed = filter_unconfirmed_purchase_grants(
        instance,
        data,
        unpriced_purchase_intents=[{
            "payer_uid": "p1", "target": "ring", "quantity": 1,
        }],
    )

    assert removed == 0
    assert data["state_update"]["loot"] == [
        {"player": "p1", "item": "spring", "qty": 1},
    ]


def test_specific_target_matches_a_descriptive_item_name_at_a_word_boundary() -> None:
    instance = _instance()
    data = {"state_update": {"loot": [
        {"player": "p1", "item": "today's newspaper", "qty": 1},
    ]}}

    removed = filter_unconfirmed_purchase_grants(
        instance,
        data,
        unpriced_purchase_intents=[{
            "payer_uid": "p1", "target": "newspaper", "quantity": 1,
        }],
    )

    assert removed == 1
    assert data["state_update"]["loot"] == []


@pytest.mark.parametrize(
    ("target", "loot"),
    [
        ("arrow", "20 arrows"),
        ("arrows", "arrow"),
        ("healing potion", "2 healing potions"),
        ("sword", "longsword"),
        ("long sword", "longsword"),
    ],
)
def test_english_plurals_and_compounds_still_name_the_purchased_item(
    target: str, loot: str,
) -> None:
    """English inflection must not turn the unconfirmed-grant gate fail open."""

    instance = _instance()
    data = {"state_update": {"loot": [{"player": "p1", "item": loot, "qty": 1}]}}
    removed = filter_unconfirmed_purchase_grants(
        instance,
        data,
        unpriced_purchase_intents=[{"payer_uid": "p1", "target": target, "quantity": 1}],
    )

    assert removed == 1
    assert data["state_update"]["loot"] == []


def test_pending_charge_still_protects_a_plural_grant() -> None:
    instance = _instance()
    queue_purchase_offer(
        instance, payer_uid="p1", amount=50, items=["healing potion"],
        source="table_offer",
    )
    data = {"state_update": {"loot": [{"player": "p1", "item": "healing potions", "qty": 1}]}}

    # 物品免费到手、扣款仍 pending、玩家再拒付：这是闸门必须关死的那条路。
    assert filter_unconfirmed_purchase_grants(instance, data) == 1
    assert data["state_update"]["loot"] == []


@pytest.mark.parametrize(
    ("target", "loot"),
    [
        ("ring", "spring"),
        ("pier", "rapier"),
        ("cape", "cap"),
        ("healing potion", "healing herbs"),
    ],
)
def test_short_stems_inside_other_words_are_distinct_items(
    target: str, loot: str,
) -> None:
    instance = _instance()
    data = {"state_update": {"loot": [{"player": "p1", "item": loot, "qty": 1}]}}

    removed = filter_unconfirmed_purchase_grants(
        instance,
        data,
        unpriced_purchase_intents=[{"payer_uid": "p1", "target": target, "quantity": 1}],
    )

    assert removed == 0
    assert [entry["item"] for entry in data["state_update"]["loot"]] == [loot]


@pytest.mark.parametrize(
    ("language", "target"),
    [
        ("en", "newspaper"),
        ("en", "a newspaper"),
        ("en", "the local newspaper"),
        ("en", "some item"),
        ("zh-CN", "一份报纸"),
        ("zh-CN", "那个东西"),
        ("ja", "それを"),
    ],
)
def test_generic_target_keeps_its_article_and_modifiers(language: str, target: str) -> None:
    instance = _instance()
    instance.language = language

    _, unpriced, errors = normalize_economy_actions(instance, [{
        "type": "purchase", "player": "p1", "target": target, "price_source": "none",
    }])

    assert errors == []
    assert unpriced[0]["ambiguous_target"] is True


@pytest.mark.parametrize(
    ("language", "target"),
    [
        ("en", "that dagger"),
        ("en", "newspaper stand"),
        ("zh-CN", "报纸架"),
        ("ja", "飲み物"),
    ],
)
def test_modified_specific_target_is_not_ambiguous(language: str, target: str) -> None:
    instance = _instance()
    instance.language = language

    _, unpriced, _ = normalize_economy_actions(instance, [{
        "type": "purchase", "player": "p1", "target": target, "price_source": "none",
    }])

    assert "ambiguous_target" not in unpriced[0]


def test_generic_target_with_an_article_blocks_the_unresolved_grant() -> None:
    instance = _instance()
    instance.language = "en"
    _, unpriced, _ = normalize_economy_actions(instance, [{
        "type": "purchase", "player": "p1", "target": "a newspaper", "price_source": "none",
    }])
    data = {"state_update": {"loot": [{"player": "p1", "item": "today's newspaper", "qty": 1}]}}

    removed = filter_unconfirmed_purchase_grants(
        instance, data, unpriced_purchase_intents=unpriced,
    )

    assert removed == 1
    assert data["state_update"]["loot"] == []


def test_ambiguous_pending_snapshot_stays_fail_closed_after_resolution() -> None:
    instance = _instance()
    proposal = queue_purchase_offer(
        instance,
        payer_uid="p1",
        amount=50,
        items=["商品"],
        source="table_offer",
        ambiguous_target=True,
    )
    protected_items = purchase_grant_protection_snapshot(instance)
    protected_payers = purchase_grant_ambiguity_snapshot(instance)
    assert resolve_proposal(
        instance, proposal["id"], actor_uid="p1", accepted=False,
    )["ok"] is True

    data = {"state_update": {"loot": [
        {"player": "p1", "item": "报纸", "qty": 1},
    ]}}
    removed = filter_unconfirmed_purchase_grants(
        instance,
        data,
        protected_purchase_items=protected_items,
        protected_ambiguous_payers=protected_payers,
    )

    assert removed == 1
    assert data["state_update"]["loot"] == []


def test_unpriced_intents_are_never_persisted() -> None:
    instance = _instance()
    instance.round_unpriced_purchase_intents = [{
        "payer_uid": "p1", "target": "绝密目标物品", "quantity": 5,
    }]
    encoded = json.dumps(instance.to_dict(), ensure_ascii=False, default=str)
    assert "绝密目标物品" not in encoded
    assert "purchase_requests" not in encoded
    recovered = GameInstance.from_dict(instance.to_dict())
    assert recovered.round_unpriced_purchase_intents == []
    assert "purchase_requests" not in economy_state.state(recovered)


def test_reset_round_checks_clears_unpriced_intents() -> None:
    instance = _instance()
    instance.round_unpriced_purchase_intents = [
        {"payer_uid": "p1", "target": "回复药水", "quantity": 5},
    ]
    instance.reset_round_checks()
    assert instance.round_unpriced_purchase_intents == []


# ---------- 3. 端到端：事故复现（web 全链路，仅 LLM 为替身） ----------


class PurchaseFlowLLMStub:
    """在 harness FakeLLMClient 上挂 call_tools 与叙事注入的最小桩。"""

    def __init__(self, base) -> None:
        self._base = base
        # 在外部覆盖 base.call 之前快照原始绑定方法，避免回退路径递归。
        self._base_call = base.call
        self.buyer_uid = ""
        self.planner_economy: list = []
        self.narration = ""

    async def call_tools(self, system_prompt, user_message, **kwargs):
        if "回合检定规划器" in system_prompt:
            return _tool_response(self.planner_economy)
        return _tool_response([])

    async def call(self, system_prompt, user_message, **kwargs):
        if "买五瓶回复药水" in user_message:
            return LLMResponse(
                content=f"{self.narration}\n---\nLOOT:{self.buyer_uid}:回复药水x5",
                narration=self.narration,
                state_update=None,
                memory_delta=None,
                info_asymmetry=None,
                plot_update=None,
                total_tokens=12,
                is_narration_only=False,
                provider_used="fake",
            )
        return await self._base_call(system_prompt, user_message, **kwargs)


def _potion_row(sheet: dict) -> dict | None:
    return next(
        (item for item in sheet["inventory"] if item.get("name") == "回复药水"), None,
    )


@pytest.mark.asyncio
async def test_narrated_price_dialog_next_round_and_blocks_free_loot(web_api) -> None:
    """事故复现（修订后契约）：同轮白拿被拦、不弹窗；GM 口述价格后下一轮弹窗。"""
    api, _lorebook, registry, fake_llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Same-Round Purchase",
        players=[{"character_name": "尤落", "attributes": {"str": 10}, "gold": 5000}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    sheet = instance.get_character_sheet(uid)
    sheet["inventory"] = [{"name": "回复药水", "qty": 2, "effect": "恢复10点HP"}]
    instance.set_character_sheet(uid, sheet)

    stub = PurchaseFlowLLMStub(fake_llm)
    stub.buyer_uid = uid
    stub.planner_economy = [{
        "type": "purchase", "player": uid, "target": "回复药水",
        "quantity": 5, "price_source": "none",
    }]
    stub.narration = "商贩麻利地将五瓶淡红色药水用麻布包好：十金币一瓶，递到你面前。"
    fake_llm.call_tools = stub.call_tools
    fake_llm.call = stub.call

    await instance.activate()
    await instance.start_round()
    await instance.add_action(uid, "买五瓶回复药水")
    assert await instance.try_advance() is True
    narration, _private = await api._handler.process_round(instance)
    assert "五瓶" in narration

    # 同轮不弹窗（价格复检已移除），但 GM 的 LOOT 白拿被拦：无脏行、分文未扣。
    assert economy_state.state(instance)["proposals"] == []
    sheet = instance.get_character_sheet(uid)
    assert sheet["inventory"] == [{"name": "回复药水", "qty": 2, "effect": "恢复10点HP", "instance_id": "inst-2"}]
    assert sheet["gold"] == 5000
    # 意图保持本轮内存状态；下一轮 planner 从 recent_narration 报价。
    assert instance.round_unpriced_purchase_intents == [
        {"payer_uid": uid, "target": "回复药水", "quantity": 5},
    ]

    stub.planner_economy = [{
        "type": "purchase", "player": uid, "target": "回复药水",
        "quantity": 5, "amount": 10, "unit": "unit", "amount_scope": "unit",
        "price_source": "gm_narrated",
    }]
    await instance.add_action(uid, "那就来五瓶")
    assert await instance.try_advance() is True
    await api._handler.process_round(instance)

    # 下一轮弹出支付窗口：50 金（10 金/瓶 ×5）。
    pending = [p for p in economy_state.state(instance)["proposals"] if p["status"] == "pending"]
    assert len(pending) == 1
    assert pending[0]["kind"] == "purchase"
    assert pending[0]["amount"] == 50
    assert pending[0]["payer_uid"] == uid

    settled = await api.resolve_payment(created["game_key"], pending[0]["id"], True, uid)
    assert settled["ok"] is True
    sheet = instance.get_character_sheet(uid)
    assert sheet["gold"] == 4950
    # S0-ID1：购买授予各自成实例，不并入原有 2 瓶行；每件一条唯一 id。
    potion_rows = [row for row in sheet["inventory"] if row.get("name") == "回复药水"]
    assert potion_rows[0]["qty"] == 2
    assert sum(row["qty"] for row in potion_rows[1:]) == 5
    assert len({row["instance_id"] for row in potion_rows}) == len(potion_rows)


@pytest.mark.asyncio
async def test_unpriced_purchase_never_delivers_free_items(web_api) -> None:
    """叙述里没人报过价：不弹窗、不扣款，也绝不允许 LOOT 白拿。"""
    api, _lorebook, registry, fake_llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Priceless Purchase",
        players=[{"character_name": "尤落", "attributes": {"str": 10}, "gold": 5000}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    sheet = instance.get_character_sheet(uid)
    sheet["inventory"] = [{"name": "回复药水", "qty": 2, "effect": "恢复10点HP"}]
    instance.set_character_sheet(uid, sheet)

    stub = PurchaseFlowLLMStub(fake_llm)
    stub.buyer_uid = uid
    stub.planner_economy = [{
        "type": "purchase", "player": uid, "target": "回复药水",
        "quantity": 5, "price_source": "none",
    }]
    stub.narration = "商贩嘿嘿一笑，说好货不愁卖。"
    fake_llm.call_tools = stub.call_tools
    fake_llm.call = stub.call

    await instance.activate()
    await instance.start_round()
    await instance.add_action(uid, "买五瓶回复药水")
    assert await instance.try_advance() is True
    await api._handler.process_round(instance)

    assert economy_state.state(instance)["proposals"] == []
    sheet = instance.get_character_sheet(uid)
    assert sheet["inventory"] == [{"name": "回复药水", "qty": 2, "effect": "恢复10点HP", "instance_id": "inst-2"}]
    assert sheet["gold"] == 5000
    assert unpriced_purchase_notice("zh-CN") in instance.log[-1]["state_changes"]
    # 意图保持待拦截状态（仅本轮内存）：玩家下一轮再确认时 planner 可从
    # recent_narration 拾取口述价格并正常弹窗。
    assert instance.round_unpriced_purchase_intents == [
        {"payer_uid": uid, "target": "回复药水", "quantity": 5},
    ]


def test_queue_purchase_offer_idempotent_for_planner_offers() -> None:
    """规划报价与 GM 手动报价共用同一幂等入口，重放不产生重复提案。"""
    instance = _instance()
    source_ref = "ai:run:3:p1:回复药水:5:unit:50"
    first = queue_purchase_offer(
        instance, payer_uid="p1", amount=50, items=["回复药水"] * 5,
        source="table_offer", source_ref=source_ref,
    )
    second = queue_purchase_offer(
        instance, payer_uid="p1", amount=50, items=["回复药水"] * 5,
        source="table_offer", source_ref=source_ref,
    )
    assert first["id"] == second["id"]
    assert len(economy_state.state(instance)["proposals"]) == 1


# ---------- 4. 成交后不再每回合重复弹窗 ----------


@pytest.mark.asyncio
async def test_planner_context_lists_recent_purchases() -> None:
    """planner 必须能看到已成交/已拒绝的购买，才能避免把追问当新意图。"""
    instance = _instance()
    instance.action_queue = [{"user_id": "p1", "text": "我在大厅坐着休息"}]
    instance.get_character_sheet("p1").update({
        "gold": 5000, "currency": {"amount": 5000, "base_unit": "unit", "label": "金币"},
    })
    proposal = queue_purchase_offer(
        instance, payer_uid="p1", amount=50, items=["治疗药水"] * 5,
        source="gm_manual", source_ref="gm_manual:test",
    )
    resolve_proposal(instance, proposal["id"], actor_uid="p1", accepted=True,
                     grant_reward=lambda sheet, reward: None)
    captured: dict[str, str] = {}

    class _Client:
        async def call_tools(self, system_prompt, user_message, **kwargs):
            captured["user"] = user_message
            return SimpleNamespace(
                tool_calls=[{"name": "dice_checks", "arguments": {"checks": []}}],
                total_tokens=1, provider_used="fake", native_tools=True,
            )

    await plan_round_checks(instance, None, _Client())
    payload = json.loads(captured["user"])
    assert payload["recent_purchases"] == [{
        "round": proposal["round"], "status": "committed", "payer_id": "p1",
        "items": ["治疗药水"], "quantity": 5, "amount": 50,
    }]


def test_has_pending_identical_purchase_scope() -> None:
    instance = _instance()
    queue_purchase_offer(
        instance, payer_uid="p1", amount=50, items=["治疗药水"] * 5,
        source="gm_manual", source_ref="gm_manual:dup",
    )
    # 同付款人同商品（含包含匹配）→ 待确认重复。
    assert has_pending_identical_purchase(instance, "p1", "治疗药水")
    assert has_pending_identical_purchase(instance, "p1", "治疗药水x5")
    # 其他付款人 / 已拒绝 / 已成交不算待确认重复。
    assert not has_pending_identical_purchase(instance, "p2", "治疗药水")
    assert not has_pending_identical_purchase(instance, "p1", "长剑")
    economy_state.state(instance)["proposals"][0]["status"] = "committed"
    assert not has_pending_identical_purchase(instance, "p1", "治疗药水")


@pytest.mark.asyncio
async def test_duplicate_offer_not_queued_while_first_pending(web_api) -> None:
    """同一商品已有待确认提案时，下一轮不再叠第二份报价。"""
    api, _lorebook, registry, fake_llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Duplicate Offer",
        players=[{"character_name": "尤落", "attributes": {"str": 10}, "gold": 500}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    uid = next(iter(instance.players))
    sheet = instance.get_character_sheet(uid)
    sheet["inventory"] = [{"name": "治疗药水", "qty": 1, "effect": "恢复10点HP"}]
    instance.set_character_sheet(uid, sheet)

    stub = PurchaseFlowLLMStub(fake_llm)
    stub.buyer_uid = uid
    stub.planner_economy = [{
        "type": "purchase", "player": uid, "target": "治疗药水",
        "quantity": 5, "amount": 10, "unit": "unit", "amount_scope": "unit",
        "price_source": "gm_narrated",
    }]
    stub.narration = "店主擦着柜台，等你拿主意。"
    fake_llm.call_tools = stub.call_tools
    fake_llm.call = stub.call

    async def play_round(action: str) -> None:
        await instance.add_action(uid, action)
        assert await instance.try_advance() is True
        await api._handler.process_round(instance)

    await instance.activate()
    await instance.start_round()
    await play_round("买5瓶治疗药水")
    pending = [p for p in economy_state.state(instance)["proposals"] if p["status"] == "pending"]
    assert len(pending) == 1
    first_offer = pending[0]

    # 第二轮（process_round 结束时已自动进入下一轮）玩家只是继续话题；
    # planner 仍输出同样的报价意图，但不得叠窗。
    await play_round("再看看货架")
    pending = [p for p in economy_state.state(instance)["proposals"] if p["status"] == "pending"]
    assert len(pending) == 1
    assert pending[0]["id"] == first_offer["id"]


# ---------- 5. 结算文案与奖励自动结算上限 ----------


@pytest.mark.asyncio
async def test_settlement_card_avoids_double_full_stop(web_api) -> None:
    """模型书写的 reason 自带句号时，结算卡不得出现「。。」。"""
    api, _lorebook, registry, _llm, _worlds = web_api
    created = await api.create_game(
        "template_world",
        "Settlement Card Punctuation",
        players=[{"character_name": "尤落", "attributes": {"str": 10}, "gold": 500}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    instance.append_log_entry({
        "round": instance.round_number,
        "actions": [],
        "gm_response": "交易完成。",
        "state_changes": [],
    })
    from src.webui.services import characters

    characters._record_economy_outcome_in_round(instance, {
        "kind": "purchase",
        "status": "committed",
        "effects_status": "committed",
        "amount": 2,
        "reason": "玩家明确要买两根火把，GM叙事中已标明火把1金币。",
        "round": instance.round_number,
        "id": "punct-card",
    })
    card = next(
        item for item in instance.log[-1]["state_changes"] if "结算已确认" in item
    )
    assert "。。" not in card
    assert "已标明火把1金币。关联结果现已生效。" in card


@pytest.mark.asyncio
async def test_auto_reward_default_cap_is_server_fallback(web_api) -> None:
    """全局默认上限 500 只是服务器兜底；本局覆盖优先于全局。"""
    api, _lorebook, registry, _llm, _worlds = web_api
    enabled, cap = api.economy_auto_reward_settings()
    assert enabled is True
    assert cap == 500

    created = await api.create_game(
        "template_world",
        "Reward Policy Game",
        players=[{"character_name": "尤落", "attributes": {"str": 10}, "gold": 100}],
    )
    instance = registry.get(api._parse_key(created["game_key"]))
    # 本局覆盖优先：GM 设置 gm_confirm 后，模板/全局都不再自动发放。
    assert (await api.set_economy_reward_policy(
        created["game_key"], {"mode": "gm_confirm"},
    ))["ok"] is True
    assert api.economy_auto_reward_settings(instance) == (False, 500)
    assert api.game_detail(created["game_key"])["economy_reward_policy"] == {
        "mode": "gm_confirm",
    }
    await api.set_economy_reward_policy(
        created["game_key"], {"mode": "auto_small_cash", "auto_reward_cap": 120},
    )
    assert api.economy_auto_reward_settings(instance) == (True, 120)


# ---------- FREE_GRANT：只绕过 unpriced gate，绝不绕过 pending proposal ----------

def _grant_data(
    *,
    grant_player: str = "p1",
    grant_item: str = "黑麦面包",
    loot_player: str = "p1",
    loot_item: str = "黑麦面包",
) -> dict:
    return {"state_update": {
        "free_grants": [{"player": grant_player, "item": grant_item}],
        "loot": [{"player": loot_player, "item": loot_item, "qty": 1}],
    }}


def test_free_grant_allows_unpriced_intent_delivery() -> None:
    """明确免费（FREE_GRANT）→ unpriced gate 放行，物品保留。"""

    instance = _instance()
    data = _grant_data()
    intents = [{"payer_uid": "p1", "target": "黑麦面包", "quantity": 1}]
    removed = filter_unconfirmed_purchase_grants(
        instance, data, unpriced_purchase_intents=intents,
    )
    assert removed == 0
    assert [entry["item"] for entry in data["state_update"]["loot"]] == ["黑麦面包"]
    # 授权标记被消费，不会持久化。
    assert "free_grants" not in data["state_update"]


def test_free_grant_marker_is_consumed_even_without_intents() -> None:
    """无任何购买语境时标记同样被消费，非购买奖励不受影响。"""

    instance = _instance()
    data = _grant_data(grant_item="任务徽章", loot_item="任务徽章")
    removed = filter_unconfirmed_purchase_grants(instance, data)
    assert removed == 0
    assert data["state_update"]["loot"]
    assert "free_grants" not in data["state_update"]


def test_free_grant_cannot_bypass_pending_proposal() -> None:
    """已有待确认扣款提案：FREE_GRANT 无权绕过（防止免费发货后再扣款）。"""

    instance = _instance()
    queue_purchase_offer(
        instance, payer_uid="p1", amount=250, items=["黑麦面包"],
        reason="黑麦面包", source="table_offer",
    )
    data = _grant_data()
    removed = filter_unconfirmed_purchase_grants(instance, data)
    assert removed == 1
    assert data["state_update"].get("loot") == []
    assert "free_grants" not in data["state_update"]


def test_free_grant_requires_matching_player_and_item() -> None:
    instance = _instance()
    intents = [{"payer_uid": "p1", "target": "黑麦面包", "quantity": 1}]

    # 错玩家：授权标记给 p2，LOOT 仍是 p1 → 标记不匹配 p1 的意图，拦截。
    wrong_player = _grant_data(grant_player="p2")
    assert filter_unconfirmed_purchase_grants(
        instance, wrong_player, unpriced_purchase_intents=intents,
    ) == 1

    # 错物品：授权苹果，LOOT 仍是黑麦面包 → 标记不匹配意图，拦截。
    wrong_item = _grant_data(grant_item="苹果")
    assert filter_unconfirmed_purchase_grants(
        instance, wrong_item, unpriced_purchase_intents=intents,
    ) == 1


def test_free_grant_allows_weapon_item_gains_path() -> None:
    """武器/item_gains 通道沿用同一 gate：FREE_GRANT 放行且标记被消费。"""

    instance = _instance()
    data = {"state_update": {
        "free_grants": [{"player": "p1", "item": "旧猎枪"}],
        "players": {"p1": {"item_gains": [{"name": "旧猎枪", "qty": 1}]}},
    }}
    intents = [{"payer_uid": "p1", "target": "旧猎枪", "quantity": 1}]
    removed = filter_unconfirmed_purchase_grants(
        instance, data, unpriced_purchase_intents=intents,
    )
    assert removed == 0
    assert data["state_update"]["players"]["p1"]["item_gains"]
    assert "free_grants" not in data["state_update"]


def test_planner_prompts_no_longer_promise_second_price_pass() -> None:
    """ADR 已撤销第二轮价格复查：四语言 prompt 不得再承诺。"""

    prompts = Path(__file__).resolve().parents[1] / "prompts"
    stale = ("复查", "re-checks this round's narration", "再確認", "noch einmal auf einen von einem Menschen")
    for name in ("check_planner_zh.md", "check_planner_en.md", "check_planner_ja.md", "check_planner_de.md"):
        text = (prompts / name).read_text(encoding="utf-8")
        for phrase in stale:
            assert phrase not in text, (name, phrase)
