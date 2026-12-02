from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from src.webui.player_passports import PlayerPassportStore, PASSPORT_HEADER
from src.webui.routes import character_cards as card_routes
from src.webui.services.character_cards import (
    CharacterCardDependencies,
    delete_character_card,
    list_character_cards,
    save_character_card,
    update_character_card,
)
from src.webui.services.sheet_proposals import (
    create_sheet_proposal,
    list_sheet_proposals,
    resolve_sheet_proposal,
)


def _fake_instance():
    sheets = {
        "p1": {"character_name": "艾琳", "hp": 10, "max_hp": 12, "attributes": {"str": 10}},
        "p2": {"character_name": "巴顿", "hp": 14, "max_hp": 14, "attributes": {"str": 14}},
    }

    def get_sheet(uid: str):
        return sheets.get(uid, {})

    return SimpleNamespace(
        players={"p1": SimpleNamespace(), "p2": SimpleNamespace()},
        get_character_sheet=get_sheet,
        _sheets=sheets,
    )


@pytest.mark.asyncio
async def test_sheet_change_proposal_lifecycle():
    inst = _fake_instance()
    persisted: list[bool] = []

    created = create_sheet_proposal(
        inst,
        user_id="p1",
        updates={"hp": 12, "attributes": {"str": 12}, "disallowed_field": "x"},
        reason="开跑前微调力量和血量",
        persist_callback=lambda _i: persisted.append(True),
    )
    assert created["ok"] is True
    prop_id = created["proposal"]["id"]
    assert created["proposal"]["fields"] == ["attributes", "hp"]
    assert "disallowed_field" not in created["proposal"]["changes"]
    assert len(persisted) == 1

    # p2 看不到 p1 的申请，GM 看得到全部
    assert list_sheet_proposals(inst, viewer_uid="p2", is_gm=False)["proposals"] == []
    assert list_sheet_proposals(inst, viewer_uid="p1", is_gm=False)["pending_count"] == 1
    assert list_sheet_proposals(inst, viewer_uid="gm", is_gm=True)["pending_count"] == 1

    applied_calls = []

    async def apply_update(uid: str, changes: dict):
        applied_calls.append((uid, changes))
        inst._sheets[uid].update(changes)
        return {"ok": True}

    approved = await resolve_sheet_proposal(
        inst,
        proposal_id=prop_id,
        decision="approve",
        reviewer_uid="gm",
        note="同意",
        apply_update=apply_update,
        persist_callback=lambda _i: persisted.append(True),
    )
    assert approved["ok"] is True
    assert approved["proposal"]["status"] == "approved"
    assert applied_calls == [("p1", {"hp": 12, "attributes": {"str": 12}})]
    assert inst._sheets["p1"]["hp"] == 12

    # 重复审批被拒绝
    dup = await resolve_sheet_proposal(
        inst,
        proposal_id=prop_id,
        decision="reject",
        reviewer_uid="gm",
        apply_update=apply_update,
    )
    assert dup["ok"] is False
    assert dup["error_code"] == "proposal_already_resolved"


@pytest.mark.asyncio
async def test_sheet_proposal_reject_leaves_sheet_untouched():
    inst = _fake_instance()
    created = create_sheet_proposal(inst, user_id="p1", updates={"gold": 9999}, reason="我要暴富")
    called = False

    async def apply_update(_uid: str, _changes: dict):
        nonlocal called
        called = True
        return {"ok": True}

    rejected = await resolve_sheet_proposal(
        inst,
        proposal_id=created["proposal"]["id"],
        decision="reject",
        reviewer_uid="gm",
        note="不行",
        apply_update=apply_update,
    )
    assert rejected["ok"] is True
    assert rejected["proposal"]["status"] == "rejected"
    assert called is False


class _CardApiStub:
    def __init__(self, deps: CharacterCardDependencies):
        self._deps = deps
        self._character_cards = deps

    def list_character_cards(self):
        return list_character_cards(self._deps)

    def save_character_card(self, body):
        return save_character_card(self._deps, body)

    def update_character_card(self, card_id, body):
        return update_character_card(self._deps, card_id, body)

    def delete_character_card(self, card_id):
        return delete_character_card(self._deps, card_id)


class _CardRequest:
    def __init__(self, app, *, owner=False, headers=None, body=None, match_info=None):
        self.app = app
        self._owner = owner
        self.headers = {"X-TRPG-Confirm": "true", **(headers or {})}
        self._body = body or {}
        self.match_info = match_info or {}
        self.can_read_body = body is not None

    def get(self, key, default=None):
        if key == "owner_authenticated":
            return self._owner
        if key == "access_password_configured":
            return True
        return default

    async def json(self):
        return self._body


@pytest.mark.asyncio
async def test_player_passport_isolates_owner_and_other_players_cards(tmp_path):
    store = PlayerPassportStore(tmp_path / "player_passports.json")
    deps = CharacterCardDependencies(cards_path=tmp_path / "cards.json")
    api = _CardApiStub(deps)
    app = {"api": api, "player_passport_store": store}

    # 房主保存一张私卡与一张公共卡
    owner_card = save_character_card(deps, {"character_name": "房主私卡", "race": "人类"})["card"]
    shared_card = save_character_card(deps, {"character_name": "公共预设", "owner_scope": "shared"})["card"]

    # 签发玩家 A 与玩家 B 的通行码，验证磁盘不落明文 token
    p_a = store.issue("Player A")
    p_b = store.issue("Player B")
    raw_disk = (tmp_path / "player_passports.json").read_text(encoding="utf-8")
    assert p_a["token"] not in raw_disk
    assert store.resolve(p_a["token"])["scope"] == p_a["scope"]
    assert store.resolve("dfp_invalid_token_value") is None

    # 玩家 A 保存自己的卡
    create_resp = await card_routes.api_character_card_save(
        _CardRequest(
            app,
            headers={PASSPORT_HEADER: p_a["token"]},
            body={"character_name": "玩家A的游侠", "owner_scope": "owner"},  # 企图伪造 owner_scope 会被覆盖
        ),
    )
    assert create_resp.status == 200
    a_card = json.loads(create_resp.text)["card"]
    assert a_card["owner_scope"] == p_a["scope"]

    # 玩家 A 只能看见 公共预设 + 玩家A的游侠，看不见 房主私卡
    list_a = json.loads((await card_routes.api_character_cards(
        _CardRequest(app, headers={PASSPORT_HEADER: p_a["token"]}),
    )).text)
    names_a = {c["character_name"] for c in list_a["cards"]}
    assert names_a == {"公共预设", "玩家A的游侠"}

    # 玩家 B 看不见玩家 A 的卡，也不能改删玩家 A 或房主的卡
    list_b = json.loads((await card_routes.api_character_cards(
        _CardRequest(app, headers={PASSPORT_HEADER: p_b["token"]}),
    )).text)
    assert {c["character_name"] for c in list_b["cards"]} == {"公共预设"}

    forbid_edit = await card_routes.api_character_card_update(
        _CardRequest(
            app,
            headers={PASSPORT_HEADER: p_b["token"]},
            body={"character_name": "篡改"},
            match_info={"card_id": a_card["id"]},
        ),
    )
    assert forbid_edit.status == 403

    forbid_del = await card_routes.api_character_card_delete(
        _CardRequest(
            app,
            headers={PASSPORT_HEADER: p_a["token"]},
            match_info={"card_id": owner_card["id"]},
        ),
    )
    assert forbid_del.status == 403

    # 玩家 A 可以编辑并删除自己的卡
    ok_edit = await card_routes.api_character_card_update(
        _CardRequest(
            app,
            headers={PASSPORT_HEADER: p_a["token"]},
            body={"character_name": "玩家A的进阶游侠"},
            match_info={"card_id": a_card["id"]},
        ),
    )
    assert ok_edit.status == 200
    assert json.loads(ok_edit.text)["card"]["character_name"] == "玩家A的进阶游侠"

    ok_del = await card_routes.api_character_card_delete(
        _CardRequest(
            app,
            headers={PASSPORT_HEADER: p_a["token"]},
            match_info={"card_id": a_card["id"]},
        ),
    )
    assert ok_del.status == 200
    assert shared_card["id"]

    # 安全回归：玩家 A 提交与房主私卡同名同规则签名的卡，绝不能通过 dedupe_cards 覆写房主私卡，
    # 且企图伪造 source_plugin / source="plugin" 污染全服卡库时必须被剥离。
    attack_resp = await card_routes.api_character_card_save(
        _CardRequest(
            app,
            headers={PASSPORT_HEADER: p_a["token"]},
            body={
                "id": owner_card["id"],
                "character_name": "房主私卡",
                "race": "人类",
                "source": "plugin",
                "source_plugin": "fake-plugin",
            },
        ),
    )
    assert attack_resp.status == 200
    attack_card = json.loads(attack_resp.text)["card"]
    assert attack_card["id"] != owner_card["id"]
    assert attack_card["owner_scope"] == p_a["scope"]
    assert not attack_card.get("source_plugin")
    assert attack_card.get("source") != "plugin"

    all_cards = api.list_character_cards()["cards"]
    assert any(c["id"] == owner_card["id"] and not c.get("owner_scope") for c in all_cards)
    # 玩家 B 仍然看不到玩家 A 伪造的“插件卡”
    list_b_after = json.loads((await card_routes.api_character_cards(
        _CardRequest(app, headers={PASSPORT_HEADER: p_b["token"]}),
    )).text)
    assert {c["character_name"] for c in list_b_after["cards"]} == {"公共预设"}


@pytest.mark.asyncio
async def test_sheet_proposal_concurrent_resolve_and_module_slot_persistence():
    import asyncio
    from src.engine.modules import sheet_proposals as sheet_proposals_mod

    inst = _fake_instance()
    inst.modules = {}
    created = create_sheet_proposal(inst, user_id="p1", updates={"hp": 11}, reason="调整")
    assert created["ok"] is True
    assert len(inst.modules[sheet_proposals_mod.MODULE_NAME]["proposals"]) == 1

    calls = 0

    async def slow_apply(uid: str, changes: dict):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.02)
        inst._sheets[uid].update(changes)
        return {"ok": True}

    persisted_async = 0

    async def async_persist(_inst):
        nonlocal persisted_async
        persisted_async += 1

    r1, r2 = await asyncio.gather(
        resolve_sheet_proposal(
            inst,
            proposal_id=created["proposal"]["id"],
            decision="approve",
            reviewer_uid="gm",
            apply_update=slow_apply,
            persist_callback=async_persist,
        ),
        resolve_sheet_proposal(
            inst,
            proposal_id=created["proposal"]["id"],
            decision="approve",
            reviewer_uid="gm",
            apply_update=slow_apply,
            persist_callback=async_persist,
        ),
    )
    ok_results = [r for r in (r1, r2) if r.get("ok")]
    err_results = [r for r in (r1, r2) if not r.get("ok")]
    assert len(ok_results) == 1
    assert len(err_results) == 1
    assert err_results[0]["error_code"] == "proposal_already_resolved"
    assert calls == 1
    assert persisted_async == 1
