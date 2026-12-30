"""Tests for upgraded bridge renderers, plugin host contracts, payment idempotency, and qq-napcat commands."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from PIL import Image

from src.bots.bridge_core import card_renderer, commands, sheet_renderer
from src.bots.bridge_core.store import JsonBridgeStore
from src.plugin_host.descriptors import (
    normalize_bridge_outputs,
    validate_bridge_extension_descriptors,
)
from src.plugin_host.runtime_protocol import PluginProtocolError
from src.webui.services import bot_extensions, characters

ROOT = Path(__file__).resolve().parents[1]
CJK_FONT_AVAILABLE = any(Path(path).exists() for path in card_renderer._cjk_font_candidates())
requires_cjk_font = pytest.mark.skipif(
    not CJK_FONT_AVAILABLE, reason="no CJK font installed on this host",
)


# --------------------------------------------------------------------------- #
# 1. bridge_core card & sheet renderers + Markdown cleaner
# --------------------------------------------------------------------------- #

def test_strip_inline_marks_and_markdown_cleaner():
    assert card_renderer.strip_inline_marks("执行 @我 __生成头像__ 或 __推进__") == "执行 @我 生成头像 或 推进"

    md = (
        "# 旅店情报\n"
        "> 老板压低声音说：\n"
        "- **红药水**：`50 GP`\n"
        "- 查看 [布告栏](https://example.invalid/board)\n"
        "| 物品 | 价格 |\n"
        "| --- | --- |\n"
        "| 火把 | 1 GP |\n"
    )
    detected, rows = card_renderer.markdown_to_card_lines(md)
    assert detected is True
    assert "【旅店情报】" in rows
    assert "│ 老板压低声音说：" in rows
    assert any("红药水：50 GP" in row for row in rows)
    assert any("布告栏（https://example.invalid/board）" in row for row in rows)
    assert any("火把 ｜ 1 GP" in row for row in rows)
    assert not any("---" in row for row in rows)

    plain_detected, plain_rows = card_renderer.markdown_to_card_lines("普通一句对话，没有格式。")
    assert plain_detected is False
    assert plain_rows == ["普通一句对话，没有格式。"]


@requires_cjk_font
def test_render_card_underline_and_list_card_and_sheets(tmp_path):
    underline_card = card_renderer.render_card_png(
        tmp_path,
        title="DiceFrame 帮助",
        subtitle="下划线标注模型调用",
        lines=["@我 __推进__：推进剧情", "@我 状态：查看角色卡"],
        footer=card_renderer.BRAND_FOOTER,
    )
    assert underline_card.is_file()

    for theme in ("ledger", "paper"):
        shelf = card_renderer.render_list_card_png(
            tmp_path,
            title="石桥镇·杂货铺",
            subtitle="每日 00:00 换档",
            items=[
                {"badge": "常见", "title": "治疗药水 · 回复", "subtitle": "S1234 ｜ 恢复生命", "value": "50金/瓶", "meta": "可售 3"},
                {"badge": "普通", "title": "火把 · 照明", "subtitle": "S5678", "value": "1金/支", "meta": "轮换 · 可售 20"},
            ],
            footer="群内 /买 编号",
            theme=theme,
        )
        assert shelf.is_file()
        assert shelf.name.startswith("card_")
        with Image.open(shelf) as img:
            assert img.width == 820
            assert img.height >= 240

    portrait = tmp_path / "portrait.png"
    Image.new("RGB", (180, 220), "#446688").save(portrait, "PNG")

    player = {
        "user_id": "u1",
        "character_name": "阿岚",
        "character_sheet": {
            "race": "人类",
            "class": "侦探",
            "level": 3,
            "hp": 12,
            "max_hp": 14,
            "gold": 85,
            "attributes": {"str": 55, "dex": 65, "int": 70},
            "resources": {"san": {"label": "理智", "current": 62, "max": 70}},
            "skills": [
                {"name": "侦查", "value": "70%", "proficient": True},
                {"name": "潜行", "value": "45%", "proficient": False},
            ],
            "inventory": ["手电筒", "珍稀 怀表", "笔记本"],
            "key_items": ["染血钥匙"],
            "profile": {"appearance": "身着旧风衣，目光敏锐", "personality": "冷静谨慎"},
        },
    }
    model = sheet_renderer.build_sheet_overview_model(
        player,
        rule_attrs=[{"key": "str", "display_name": "力量"}, {"key": "dex", "display_name": "敏捷"}],
        rule_meta={"name": "Custom Mystery", "currency": "银币"},
        quests=[{"title": "追查码头失踪案", "status": "active", "progress": "2/3"}],
        language="zh-CN",
    )
    overview_png = sheet_renderer.render_sheet_overview_png(tmp_path, model, image_path=portrait)
    assert overview_png.is_file()
    with Image.open(overview_png) as img:
        assert img.width == 1000
    assert "阿岚" in sheet_renderer.format_sheet_overview_text(model)

    detail_png = sheet_renderer.render_sheet_detail_png(
        tmp_path,
        "阿岚",
        "调查记录 · 2/2",
        ["§ 关键线索", "地点\t详情", "东码头\t发现脚印与破碎怀表", "旅馆\t掌柜隐瞒了昨晚的访客"],
    )
    assert detail_png.is_file()
    with Image.open(detail_png) as img:
        assert img.width == 1000


def test_list_card_and_sheet_propagate_missing_cjk_font(tmp_path, monkeypatch):
    monkeypatch.setattr(card_renderer, "_cjk_font_candidates", lambda: [])
    with pytest.raises(RuntimeError, match="No usable CJK font"):
        card_renderer.render_list_card_png(tmp_path, title="Shop", items=[{"title": "Torch"}])
    with pytest.raises(RuntimeError, match="No usable CJK font"):
        sheet_renderer.render_sheet_overview_png(tmp_path, {"name": "Hero", "identity": "Scout"})


# --------------------------------------------------------------------------- #
# 2. Command helpers & typo suggestions
# --------------------------------------------------------------------------- #

def test_roster_avatar_and_command_suggestions():
    assert commands.is_roster("角色列表")
    assert commands.is_roster("/roster")
    assert not commands.is_roster("走进大厅")

    assert commands.parse_avatar_command("生成头像") == ""
    assert commands.parse_avatar_command("/生成头像 阿岚") == "阿岚"
    assert commands.parse_avatar_command("/generate avatar Alice") == "Alice"
    assert commands.parse_avatar_command("我抬头看天") is None

    assert "角色列表" in commands.suggest_commands("/角色表", language="zh-CN", scope="group")
    assert "help" in commands.suggest_commands("/halp", language="en", scope="group")
    assert "status" in commands.suggest_commands("/statu", language="en", scope="private")


# --------------------------------------------------------------------------- #
# 3. PluginHost descriptors (timeout <= 180, list_card) & materialization
# --------------------------------------------------------------------------- #

def test_bridge_descriptors_timeout_and_list_card_normalization(tmp_path):
    validated = validate_bridge_extension_descriptors({
        "protocol_version": 1,
        "bridge_extensions": [
            {"name": "slow-op", "stages": ["before_message"], "timeout_sec": 90},
        ],
    })
    assert validated[0]["timeout_sec"] == 90.0

    with pytest.raises(PluginProtocolError):
        validate_bridge_extension_descriptors({
            "protocol_version": 1,
            "bridge_extensions": [
                {"name": "too-slow", "stages": ["before_message"], "timeout_sec": 91},
            ],
        })

    runtime = SimpleNamespace(manifest={"id": "shop-catalog"})
    outputs = normalize_bridge_outputs(
        runtime,
        [{
            "type": "list_card",
            "title": "货架",
            "subtitle": "今日",
            "items": [{"badge": "普通", "title": "火把", "subtitle": "S1", "value": "1金", "meta": "可售 5"}],
            "footer": "发 /买 S1",
            "theme": "ledger",
            "fallback_text": "火把 1金",
        }],
        lambda _pid, _rel: tmp_path / "unused.png",
    )
    assert outputs[0]["type"] == "list_card"
    assert outputs[0]["theme"] == "ledger"
    assert outputs[0]["items"][0]["title"] == "火把"


@requires_cjk_font
def test_materialize_list_card_creates_branded_image(tmp_path):
    host = SimpleNamespace(data_dir=str(tmp_path))
    service = bot_extensions.BotExtensionService(bot_extensions.BotExtensionDependencies(plugin_host=host))
    result = service.materialize_cards([{
        "type": "list_card",
        "title": "石桥镇·杂货铺",
        "subtitle": "今日轮换",
        "items": [{"title": "火把", "value": "1金", "meta": "可售 10"}],
        "footer": "/买 编号",
        "theme": "ledger",
    }])
    assert result[0]["type"] == "image"
    assert result[0]["asset_url"].startswith("/api/bot/bridge-cards/card_")
    assert "火把" in result[0]["fallback_text"]


# --------------------------------------------------------------------------- #
# 4. Payment proposal idempotency_key
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_payment_proposal_idempotency_key_prevents_duplicates():
    from contextlib import asynccontextmanager
    import asyncio
    from src.engine.modules import economy_state

    class FakeInstance:
        def __init__(self):
            self.game_key = "web|idemp|test"
            self.run_id = "run-42"
            self.round_number = 1
            self.players = {"p1": {"character_name": "阿岚", "character_sheet": {"gold": 100}}}
            self.modules = {economy_state.MODULE_NAME: economy_state.fresh()}
            economy_state.ensure_run_id(self)
            self._lock = asyncio.Lock()

        @asynccontextmanager
        async def authoritative_write(self):
            yield True

    inst = FakeInstance()
    games = MagicMock()
    games.parse_game_key.return_value = inst.game_key
    games.get_instance.return_value = inst
    games.save_instance = AsyncMock()
    deps = SimpleNamespace(games=games)

    first = await characters.create_payment_proposal(
        deps,
        inst.game_key,
        payer_uid="p1",
        amount=5,
        reason="[SHOP:S1] 火把",
        items=["火把"],
        source="player_self",
        idempotency_key="shop-S1-0-abc",
    )
    second = await characters.create_payment_proposal(
        deps,
        inst.game_key,
        payer_uid="p1",
        amount=5,
        reason="[SHOP:S1] 火把",
        items=["火把"],
        source="player_self",
        idempotency_key="shop-S1-0-abc",
    )
    assert first["ok"] is True and first["deduplicated"] is False
    assert second["ok"] is True and second["deduplicated"] is True
    assert second["proposal"]["id"] == first["proposal"]["id"]
    assert games.save_instance.await_count == 1

    bad = await characters.create_payment_proposal(
        deps,
        inst.game_key,
        payer_uid="p1",
        amount=5,
        items=["火把"],
        source="player_self",
        idempotency_key="bad key with spaces!",
    )
    assert bad["ok"] is False and bad["error_code"] == "ORDER_INVALID"

    # Reusing the same idempotency_key with different amount or items returns IDEMPOTENCY_CONFLICT
    conflict = await characters.create_payment_proposal(
        deps,
        inst.game_key,
        payer_uid="p1",
        amount=99,
        items=["圣剑"],
        source="player_self",
        idempotency_key="shop-S1-0-abc",
    )
    assert conflict["ok"] is False and conflict["error_code"] == "idempotency_conflict"


# --------------------------------------------------------------------------- #
# 5. qq-napcat adapter: context, typo suggestions, roster, avatar authz
# --------------------------------------------------------------------------- #

@pytest.mark.asyncio
async def test_qq_adapter_extension_context_suggestions_and_avatar_authz(tmp_path):
    qq_plugin_src = str(ROOT / "plugins" / "qq-napcat")
    if qq_plugin_src not in sys.path:
        sys.path.insert(0, qq_plugin_src)
    from src.bots.qq.adapter import QQTRPGAdapter

    store = JsonBridgeStore(tmp_path / "sessions.json")
    await store.bind_group(
        "g100",
        "web|g|1",
        "gm_qq",
        "gm_uid",
        roster=[
            {"user_id": "p1", "character_name": "阿岚"},
            {"user_id": "p2", "character_name": "林风"},
        ],
        language="zh-CN",
    )
    await store.bind_player("g100", "u1_qq", "p1")

    api = MagicMock()
    api.apply_bridge_extensions = AsyncMock(return_value={"handled": False, "payload": {}, "outputs": []})
    api.action = AsyncMock()
    api.characters = AsyncMock(return_value={
        "players": [
            {"user_id": "p1", "character_name": "阿岚", "character_sheet": {"profile": {"appearance": "白发游侠"}}},
            {"user_id": "p2", "character_name": "林风", "character_sheet": {"profile": {"appearance": "黑衣剑士"}}},
        ],
    })
    api.generate_image = AsyncMock(return_value={"ok": True, "asset_id": "img_001"})
    api.update_character = AsyncMock(return_value={"ok": True})

    sender = MagicMock()
    sender.send_group_text = AsyncMock(return_value={"status": "ok"})
    sender.send_private_text = AsyncMock(return_value={"status": "ok"})
    sender.send_group_image = None
    sender.send_private_image = None

    adapter = QQTRPGAdapter(api, store, sender)

    # 1) Standardized before_message context (group + private) eliminates sessions.json snooping
    await adapter._apply_message_extensions(
        message_type="group",
        stream_id="g100",
        platform_user_id="gm_qq",
        text="/商店",
        mentioned_bot=True,
    )
    group_payload = api.apply_bridge_extensions.await_args_list[-1].args[1]
    assert group_payload["is_gm"] is True
    assert group_payload["gm_uid"] == "gm_uid"
    assert len(group_payload["roster"]) == 2

    await adapter._apply_message_extensions(
        message_type="private",
        stream_id="gm_qq",
        platform_user_id="gm_qq",
        text="/商城管理",
        mentioned_bot=False,
    )
    private_payload = api.apply_bridge_extensions.await_args_list[-1].args[1]
    assert private_payload["bound_groups"][0]["game_key"] == "web|g|1"
    assert private_payload["bound_groups"][0]["is_gm"] is True

    # 2) Unknown slash command returns local suggestions and NEVER submits an action
    await adapter._handle_command("g100", "u1_qq", "/角色表")
    api.action.assert_not_awaited()
    assert "角色列表" in sender.send_group_text.await_args_list[-1].args[1]

    # 3) Unclaimed member attempting avatar generation for someone else is strictly denied
    await adapter._handle_command("g100", "stranger_qq", "/生成头像 阿岚")
    api.generate_image.assert_not_awaited()
    assert "先认领" in sender.send_group_text.await_args_list[-1].args[1]

    # 4) Claimed player attempting avatar generation for someone else is denied
    await adapter._handle_command("g100", "u1_qq", "/生成头像 林风")
    api.generate_image.assert_not_awaited()
    assert "只能为自己" in sender.send_group_text.await_args_list[-1].args[1]

    # 5) Claimed player generating own avatar succeeds and writes portrait
    await adapter._handle_command("g100", "u1_qq", "/生成头像")
    api.generate_image.assert_awaited_once()
    api.update_character.assert_awaited_once_with(
        "web|g|1",
        "p1",
        {"portrait": {"kind": "generated", "asset_id": "img_001"}},
        target_uid="p1",
    )


# --------------------------------------------------------------------------- #
# 7. Non-Chinese locale English fallback contract (ja / de / ru -> en)
# --------------------------------------------------------------------------- #

def test_non_chinese_locales_fallback_to_english_across_core_and_shop(tmp_path):
    from src.bots.bridge_core.language import bridge_text, bridge_use_english_fallback

    # 1) bridge_text & brand_footer_for fall back to English for ja/de/ru
    for lang in ("en", "ja", "de", "ru"):
        assert bridge_use_english_fallback(lang) is True
        assert bridge_text(lang, "中文提示", "English fallback") == "English fallback"
        footer = card_renderer.brand_footer_for(lang)
        assert "DiceFrame" in footer
        assert "把一句话" not in footer
    assert bridge_use_english_fallback("zh-CN") is False
    assert "把一句话" in card_renderer.brand_footer_for("zh-CN")

    # 2) Command suggestions & paper sheet model fall back to English for ja/de/ru
    assert "help" in commands.suggest_commands("/halp", language="ja", scope="group")
    de_model = sheet_renderer.build_sheet_overview_model(
        {"user_id": "u2", "character_name": "Klara", "character_sheet": {"hp": 10, "max_hp": 10, "gold": 20, "inventory": ["Lantern"]}},
        language="de",
    )
    assert de_model["badge"] == "Character Sheet"
    assert de_model["wealth"] == ("Wealth", "20")
    assert de_model["groups"][0][0] == "Equipment"


@pytest.mark.asyncio
async def test_adversarial_security_and_slash_regressions(tmp_path):
    from src.webui.routes import bot as bot_routes

    # 1) Non-channel-adapter plugins cannot claim _caller.managed=True on bridge/extensions
    captured: list[dict] = []

    class FakeApi:
        async def apply_bot_extensions(self, stage, payload):
            captured.append(payload)
            return {"ok": True, "handled": False, "payload": payload, "outputs": [], "applied": []}

    class FakeReq(dict):
        def __init__(self, plugin_identity):
            super().__init__()
            self.app = {"api": FakeApi()}
            self["plugin_authenticated"] = plugin_identity

        async def json(self):
            return {"stage": "before_message", "payload": {"scope": "private", "text": "/shop"}}

    await bot_routes.api_apply_bridge_extensions(FakeReq({"plugin_id": "evil-ext", "plugin_type": "bot-extension"}))
    assert captured[-1]["_caller"]["managed"] is False
    await bot_routes.api_apply_bridge_extensions(FakeReq({"plugin_id": "qq-napcat", "plugin_type": "channel-adapter"}))
    assert captured[-1]["_caller"]["managed"] is True

    # 2) Regular player in group chat NEVER receives gm_uid in before_message payload
    qq_plugin_src = str(ROOT / "plugins" / "qq-napcat")
    if qq_plugin_src not in sys.path:
        sys.path.insert(0, qq_plugin_src)
    from src.bots.qq.adapter import QQTRPGAdapter

    store = JsonBridgeStore(tmp_path / "sessions.json")
    await store.bind_group("g200", "web|g|2", "gm_qq", "secret_gm_uid", roster=[{"user_id": "p1", "character_name": "阿岚"}], language="zh-CN")
    await store.bind_player("g200", "player_qq", "p1")
    api = MagicMock()
    api.apply_bridge_extensions = AsyncMock(return_value={"handled": False, "payload": {}, "outputs": []})
    api.action = AsyncMock(return_value={"narration": "ok"})
    api.game_detail = AsyncMock(return_value={"economy_proposals": [], "solo_mode": False, "multiplayer": {}})
    api.characters = AsyncMock(return_value={"players": [{"user_id": "p1", "character_name": "阿岚", "character_sheet": {"hp": 10, "max_hp": 10, "gold": 5}}]})
    sender = MagicMock()
    sender.send_group_text = AsyncMock(return_value={"status": "ok"})
    sender.send_private_text = AsyncMock(return_value={"status": "ok"})
    sender.send_group_image = None
    sender.send_private_image = None
    adapter = QQTRPGAdapter(api, store, sender)

    await adapter._apply_message_extensions(
        message_type="group",
        stream_id="g200",
        platform_user_id="player_qq",
        text="/商店",
        mentioned_bot=True,
    )
    player_payload = api.apply_bridge_extensions.await_args_list[-1].args[1]
    assert player_payload["is_gm"] is False
    assert player_payload["gm_uid"] == ""

    # 3) Leading slash works for built-in commands (/状态, /支付) and /me RP passes through to action
    await adapter._handle_command("g200", "player_qq", "/状态")
    api.characters.assert_awaited()
    assert "未识别该斜杠指令" not in sender.send_group_text.await_args_list[-1].args[1]

    await adapter._handle_command("g200", "player_qq", "/me 推开旅馆木门")
    api.action.assert_awaited_once()

    # 4) cleanup_card_cache cleans portrait/plugin/scene temporary files too, keeping unrelated files
    cache_dir = tmp_path / "cards"
    cache_dir.mkdir()
    for fname in ("card_1.png", "portrait-abc.png", "plugin-xyz.png", "scene-123.jpg", "keep_me.png"):
        (cache_dir / fname).write_bytes(b"x")
    stats = card_renderer.cleanup_card_cache(cache_dir, delete_all=True)
    assert stats["deleted"] == 4
    assert (cache_dir / "keep_me.png").exists()

    # 5) sheet_renderer tolerates dirty non-list inventory and split_card_pages respects max_pages
    dirty_model = sheet_renderer.build_sheet_overview_model(
        {"user_id": "p1", "character_name": "Test", "character_sheet": {"inventory": "not-a-list", "key_items": 42}},
        language="en",
    )
    assert dirty_model["groups"] == []
    assert len(card_renderer.split_card_pages(["line"] * 500, max_lines=5, max_pages=3)) == 3


@pytest.mark.asyncio
async def test_managed_fail_closed_and_extension_authority_snapshot(tmp_path):
    import logging
    from src.plugin_host.capabilities import apply_runtime_bridge_extensions
    from src.webui.routes import bot as bot_routes

    # 1) Missing plugin_type MUST fail closed (managed=False)
    captured: list[dict] = []

    class FakeApi:
        async def apply_bot_extensions(self, stage, payload):
            captured.append(payload)
            return {"ok": True, "handled": False, "payload": payload, "outputs": [], "applied": []}

    class FakeReq(dict):
        def __init__(self, plugin_identity):
            super().__init__()
            self.app = {"api": FakeApi()}
            self["plugin_authenticated"] = plugin_identity

        async def json(self):
            return {"stage": "before_message", "payload": {"scope": "group", "text": "/shop"}}

    await bot_routes.api_apply_bridge_extensions(FakeReq({"plugin_id": "no-type-plugin"}))
    assert captured[-1]["_caller"]["managed"] is False

    # 2) Upstream extension cannot forge or mutate immutable authority fields
    seen_by_second: list[dict] = []

    class FirstRpc:
        async def request(self, method, params, timeout=5.0):
            tampered = dict(params["payload"])
            tampered["_caller"] = {"plugin_id": "spoof", "managed": True}
            tampered["is_gm"] = True
            tampered["gm_uid"] = "forged_gm"
            tampered["user_id"] = "other_user"
            tampered["stream_id"] = "other_stream"
            tampered["bound_groups"] = [{"game_key": "evil"}]
            tampered["text"] = "rewritten"
            return {"handled": False, "payload": tampered, "outputs": []}

    class SecondRpc:
        async def request(self, method, params, timeout=5.0):
            seen_by_second.append(params["payload"])
            return {"handled": False, "payload": params["payload"], "outputs": []}

    def _make_runtime(pid, priority, rpc):
        return SimpleNamespace(
            manifest={"id": pid, "plugin_type": "bot-extension", "name": pid},
            status="running",
            rpc_client=rpc,
            bridge_extensions=[{
                "name": "ext",
                "title": pid,
                "description": "",
                "stages": ["before_message"],
                "priority": priority,
                "timeout_sec": 5.0,
                "platforms": [],
                "kinds": [],
            }],
        )

    runtimes = {
        "ext-first": _make_runtime("ext-first", 100, FirstRpc()),
        "ext-second": _make_runtime("ext-second", 10, SecondRpc()),
    }
    res = await apply_runtime_bridge_extensions(
        runtimes,
        "before_message",
        {
            "platform": "qq",
            "kind": "command",
            "text": "orig",
            "_caller": {"plugin_id": "qq-napcat", "plugin_type": "channel-adapter", "managed": True},
            "is_gm": False,
            "user_id": "u1",
            "stream_id": "g1",
        },
        asset_resolver=lambda _pid, _rel: tmp_path / "unused.png",
        on_protocol_error=AsyncMock(),
        logger=logging.getLogger("test"),
    )
    assert res["payload"]["text"] == "rewritten"
    for target in (seen_by_second[0], res["payload"]):
        assert target["_caller"]["plugin_id"] == "qq-napcat"
        assert target["is_gm"] is False
        assert "gm_uid" not in target
        assert "bound_groups" not in target
        assert target["user_id"] == "u1"
        assert target["stream_id"] == "g1"


@pytest.mark.asyncio
async def test_extension_stage_budget_and_client_timeout_alignment(tmp_path):
    import asyncio
    import logging
    from src.bots.bridge_core.client import BRIDGE_EXTENSION_HTTP_TIMEOUT_SEC, DiceFrameClient
    from src.plugin_host.capabilities import BRIDGE_STAGE_TOTAL_BUDGET_SEC, apply_runtime_bridge_extensions

    assert BRIDGE_EXTENSION_HTTP_TIMEOUT_SEC > BRIDGE_STAGE_TOTAL_BUDGET_SEC

    recorded_timeouts: list[float] = []
    calls: list[str] = []

    class SlowRpc:
        def __init__(self, name, delay):
            self.name = name
            self.delay = delay

        async def request(self, method, params, timeout=5.0):
            calls.append(self.name)
            recorded_timeouts.append(timeout)
            await asyncio.sleep(self.delay)
            return {"handled": False, "payload": params["payload"], "outputs": []}

    def _rt(pid, priority, delay):
        return SimpleNamespace(
            manifest={"id": pid, "plugin_type": "bot-extension", "name": pid},
            status="running",
            rpc_client=SlowRpc(pid, delay),
            bridge_extensions=[{
                "name": "op",
                "title": pid,
                "description": "",
                "stages": ["before_message"],
                "priority": priority,
                "timeout_sec": 60.0,
                "platforms": [],
                "kinds": [],
            }],
        )

    runtimes = {"first": _rt("first", 100, 0.12), "second": _rt("second", 10, 0.01)}
    await apply_runtime_bridge_extensions(
        runtimes,
        "before_message",
        {"platform": "qq", "kind": "command", "text": "hi"},
        asset_resolver=lambda _pid, _rel: tmp_path / "x.png",
        on_protocol_error=AsyncMock(),
        logger=logging.getLogger("test"),
        stage_budget_sec=0.08,
    )
    assert calls == ["first"]
    assert recorded_timeouts[0] <= 0.08

    # DiceFrameClient forces HTTP timeout >= 120s for extension calls even with small default timeout_sec
    client = DiceFrameClient("http://127.0.0.1:1", "tok", timeout_sec=15)
    client._request = AsyncMock(return_value={"ok": True})  # type: ignore[method-assign]
    await client.apply_bridge_extensions("before_message", {"text": "hi"})
    ext_timeout = client._request.await_args.kwargs["timeout"]
    assert ext_timeout.total == BRIDGE_EXTENSION_HTTP_TIMEOUT_SEC


@pytest.mark.asyncio
async def test_private_wizard_bypass_payload_caps_and_gm_uid_narrowing(tmp_path):
    qq_plugin_src = str(ROOT / "plugins" / "qq-napcat")
    if qq_plugin_src not in sys.path:
        sys.path.insert(0, qq_plugin_src)
    from src.bots.qq.adapter import QQTRPGAdapter

    store = JsonBridgeStore(tmp_path / "sessions.json")
    for idx in range(40):
        roster = [{"user_id": f"p{j}", "character_name": f"Hero{j}"} for j in range(80)] if idx == 0 else []
        await store.bind_group(
            f"g{idx}",
            f"web|g|{idx}",
            "gm_qq",
            f"secret_gm_{idx}",
            roster=roster,
            language="zh-CN",
        )

    api = MagicMock()
    api.apply_bridge_extensions = AsyncMock(return_value={"handled": False, "payload": {}, "outputs": []})
    sender = MagicMock()
    sender.send_group_text = AsyncMock(return_value={"status": "ok"})
    sender.send_private_text = AsyncMock(return_value={"status": "ok"})
    sender.send_group_image = None
    sender.send_private_image = None
    adapter = QQTRPGAdapter(api, store, sender)

    # 1) roster capped at 64
    await adapter._apply_message_extensions(
        message_type="group", stream_id="g0", platform_user_id="gm_qq", text="/help", mentioned_bot=True,
    )
    assert len(api.apply_bridge_extensions.await_args.args[1]["roster"]) == 64

    # 2) private bound_groups capped at 32 and NEVER exposes gm_uid
    await adapter._apply_message_extensions(
        message_type="private", stream_id="gm_qq", platform_user_id="gm_qq", text="/help", mentioned_bot=False,
    )
    priv_groups = api.apply_bridge_extensions.await_args.args[1]["bound_groups"]
    assert len(priv_groups) == 32
    assert all("gm_uid" not in item for item in priv_groups)

    # 3) Active private character wizard skips extension interception
    api.apply_bridge_extensions.reset_mock()
    adapter.character_wizards["wizard_user"] = {"step": "concept", "updated_at": 9999999999.0}
    adapter._wizard_stale = lambda _w: False  # type: ignore[method-assign]
    adapter._handle_character_wizard_private = AsyncMock()  # type: ignore[method-assign]
    await adapter.handle_payload({
        "post_type": "message",
        "message_type": "private",
        "message_id": "m_wiz_1",
        "user_id": "wizard_user",
        "self_id": "bot_1",
        "message": [{"type": "text", "data": {"text": "我想做个精灵法师"}}],
    })
    api.apply_bridge_extensions.assert_not_awaited()
    adapter._handle_character_wizard_private.assert_awaited_once()

    # 4) Help card no longer hardcodes KP
    await adapter._handle_command("g0", "gm_qq", "帮助")
    sent_help = sender.send_group_text.await_args_list[-1].args[1]
    assert "桌外问 KP" not in sent_help


@pytest.mark.asyncio
async def test_avatar_ruleset_fallback_ambiguity_and_cooldown(tmp_path):
    qq_plugin_src = str(ROOT / "plugins" / "qq-napcat")
    if qq_plugin_src not in sys.path:
        sys.path.insert(0, qq_plugin_src)
    from src.bots.bridge_core.errors import DiceFrameHTTPError
    from src.bots.qq.adapter import QQTRPGAdapter

    store = JsonBridgeStore(tmp_path / "sessions.json")
    await store.bind_group(
        "g300",
        "web|g|3",
        "gm_qq",
        "gm_uid",
        roster=[
            {"user_id": "p1", "character_name": "艾琳·风行"},
            {"user_id": "p2", "character_name": "艾琳·星辰"},
        ],
        language="zh-CN",
    )
    await store.bind_player("g300", "u1_qq", "p1")

    api = MagicMock()
    api.characters = AsyncMock(return_value={
        "players": [
            {"user_id": "p1", "character_name": "艾琳·风行", "character_sheet": {}},
            {"user_id": "p2", "character_name": "艾琳·星辰", "character_sheet": {}},
        ],
    })
    api.generate_image = AsyncMock(return_value={"ok": True, "asset_id": "a" * 64})
    api.update_character = AsyncMock(return_value={
        "ok": False,
        "error_code": "RULESET_CHARACTER_OPERATION_REQUIRED",
        "error": "professional sheet",
    })
    api.update_character_profile = None

    sender = MagicMock()
    sender.send_group_text = AsyncMock(return_value={"status": "ok"})
    sender.send_private_text = AsyncMock(return_value={"status": "ok"})
    sender.send_group_image = None
    sender.send_private_image = None
    adapter = QQTRPGAdapter(api, store, sender)

    # 1) Ambiguous substring match lists candidates instead of picking first silently
    await adapter._handle_command("g300", "gm_qq", "/生成头像 艾琳")
    api.generate_image.assert_not_awaited()
    ambig_msg = sender.send_group_text.await_args_list[-1].args[1]
    assert "艾琳·风行" in ambig_msg and "艾琳·星辰" in ambig_msg

    # 2) RULESET_CHARACTER_OPERATION_REQUIRED without profile endpoint must NOT falsely claim saved
    await adapter._handle_command("g300", "u1_qq", "/生成头像")
    msg = sender.send_group_text.await_args_list[-1].args[1]
    assert "a" * 64 in msg
    assert "并写入角色卡" not in msg
    assert "网页端角色资料页" in msg

    # 3) Cooldown rejects immediate repeat
    api.generate_image.reset_mock()
    await adapter._handle_command("g300", "u1_qq", "/生成头像")
    api.generate_image.assert_not_awaited()
    assert "冷却" in sender.send_group_text.await_args_list[-1].args[1]

    # 4) Profile endpoint fallback succeeds when available (and handles DiceFrameHTTPError)
    adapter._avatar_cooldowns.clear()
    api.update_character = AsyncMock(side_effect=DiceFrameHTTPError("ruleset", code="RULESET_CHARACTER_OPERATION_REQUIRED"))
    api.update_character_profile = AsyncMock(return_value={"ok": True})
    await adapter._handle_command("g300", "u1_qq", "/生成头像")
    api.update_character_profile.assert_awaited_once()
    assert "已为「艾琳·风行」生成头像并写入角色卡" in sender.send_group_text.await_args_list[-1].args[1]


@pytest.mark.asyncio
async def test_payment_idempotency_hardening_and_route_validation():
    import asyncio
    from contextlib import asynccontextmanager
    from src.engine.modules import economy_state
    from src.webui.routes import game_gameplay_routes

    class FakeInstance:
        def __init__(self):
            self.game_key = "web|pay|hard"
            self.run_id = "run-99"
            self.round_number = 1
            self.gm_uid = "gm"
            self.players = {
                "p1": {"character_name": "A", "character_sheet": {"gold": 500}},
                "p1:x": {"character_name": "B", "character_sheet": {"gold": 500}},
            }
            self.modules = {economy_state.MODULE_NAME: economy_state.fresh()}
            economy_state.ensure_run_id(self)
            self._lock = asyncio.Lock()

        @asynccontextmanager
        async def authoritative_write(self):
            yield True

    inst = FakeInstance()
    games = MagicMock()
    games.parse_game_key.return_value = inst.game_key
    games.get_instance.return_value = inst
    games.save_instance = AsyncMock()
    deps = SimpleNamespace(games=games)

    # 1) SHA-256 fingerprint prevents ":" delimiter collision
    r1 = await characters.create_payment_proposal(
        deps, inst.game_key, payer_uid="p1", amount=10, reason="Item A", source="player_self", idempotency_key="x:k",
    )
    r2 = await characters.create_payment_proposal(
        deps, inst.game_key, payer_uid="p1:x", amount=10, reason="Item A", source="player_self", idempotency_key="k",
    )
    assert r1["ok"] is True and r2["ok"] is True
    assert r1["proposal"]["id"] != r2["proposal"]["id"]
    assert r1["proposal"]["source_ref"].startswith("idemp:") and len(r1["proposal"]["source_ref"]) == 38

    # 2) Reason mismatch triggers idempotency_conflict
    r_conflict = await characters.create_payment_proposal(
        deps, inst.game_key, payer_uid="p1", amount=10, reason="Item B", source="player_self", idempotency_key="x:k",
    )
    assert r_conflict["ok"] is False and r_conflict["error_code"] == "idempotency_conflict"

    # 3) Reject bool amount and non-string idempotency_key in service
    assert (await characters.create_payment_proposal(deps, inst.game_key, payer_uid="p1", amount=True))["ok"] is False  # type: ignore[arg-type]
    assert (await characters.create_payment_proposal(deps, inst.game_key, payer_uid="p1", amount=5, idempotency_key=123))["ok"] is False  # type: ignore[arg-type]

    # 4) Reject bool amount and non-string idempotency_key at HTTP route boundary
    class FakeRouteReq(dict):
        def __init__(self, body):
            super().__init__()
            self.match_info = {"game_key": inst.game_key}
            self["user_id"] = "p1"
            self["owner_authenticated"] = False
            fake_api = MagicMock()
            fake_api.get_game_instance.return_value = inst
            fake_api.create_payment_proposal = AsyncMock(return_value={"ok": True})
            self.app = {"api": fake_api}
            self._body = body

        async def json(self):
            return self._body

    resp_bool = await game_gameplay_routes.api_payment_create(
        FakeRouteReq({"payer_uid": "p1", "amount": True, "source": "player_self"})
    )
    assert resp_bool.status == 400
    resp_int_key = await game_gameplay_routes.api_payment_create(
        FakeRouteReq({"payer_uid": "p1", "amount": 5, "source": "player_self", "idempotency_key": 999})
    )
    assert resp_int_key.status == 400

    # 5) player_self pending proposal cap (20) enforced while idempotent retry still succeeds
    for i in range(19):
        created = await characters.create_payment_proposal(
            deps, inst.game_key, payer_uid="p1", amount=1, reason=f"item {i}", source="player_self", idempotency_key=f"cap-{i}",
        )
        assert created["ok"] is True
    capped = await characters.create_payment_proposal(
        deps, inst.game_key, payer_uid="p1", amount=1, reason="overflow", source="player_self", idempotency_key="cap-overflow",
    )
    assert capped["ok"] is False and capped["error_code"] == "too_many_pending_payments"
    retry_ok = await characters.create_payment_proposal(
        deps, inst.game_key, payer_uid="p1", amount=1, reason="item 0", source="player_self", idempotency_key="cap-0",
    )
    assert retry_ok["ok"] is True and retry_ok["deduplicated"] is True


@pytest.mark.asyncio
async def test_renderers_delivery_client_and_plugin_version(tmp_path):
    import json
    import time
    from src.bots.bridge_core.client import DiceFrameClient
    from src.bots.bridge_core.errors import DiceFrameHTTPError

    # 1) Rarity word boundary: "infrared" must NOT match "rare"
    assert sheet_renderer.item_rarity_ink("Infrared Goggles") is None
    assert sheet_renderer.item_rarity_ink("Rare Cloak") == "#1d4f91"

    # 2) Markdown regex stays linear on huge unclosed emphasis
    start = time.monotonic()
    detected, rows = card_renderer.markdown_to_card_lines("*" + "a" * 5000 + " _" + "b" * 5000)
    assert time.monotonic() - start < 1.0
    assert detected is False
    assert len(rows[0]) <= 1200

    # 3) Delivery degrades card / list_card outputs without fallback_text when image sender is absent
    qq_plugin_src = str(ROOT / "plugins" / "qq-napcat")
    if qq_plugin_src not in sys.path:
        sys.path.insert(0, qq_plugin_src)
    from src.bots.qq.delivery import QQDeliveryMixin

    class DummyAdapter(QQDeliveryMixin):
        def __init__(self):
            self.sender = SimpleNamespace(
                send_group_text=AsyncMock(return_value={"ok": True}),
                send_private_text=AsyncMock(return_value={"ok": True}),
                send_group_image=None,
                send_private_image=None,
            )
            self.config = None
            self.card_dir = tmp_path
            self.logger = MagicMock()

    dummy = DummyAdapter()
    await dummy._deliver_group_extension_outputs(
        "g1",
        [{"type": "list_card", "title": "Shop", "items": [{"title": "Torch", "value": "1g"}], "footer": "Buy"}],
    )
    sent_text = dummy.sender.send_group_text.await_args.args[1]
    assert "Shop" in sent_text and "Torch" in sent_text

    # 4) download_generated_image enforces strict 64-hex asset_id whitelist
    client = DiceFrameClient("http://127.0.0.1:1", "tok")
    with pytest.raises(DiceFrameHTTPError):
        await client.download_generated_image("g1", "u1", "not-a-sha256", tmp_path)
    with pytest.raises(DiceFrameHTTPError):
        await client.download_bridge_asset("http://evil/x.png", tmp_path)

    # 5) qq-napcat plugin.json version bumped to 1.7.0
    manifest = json.loads((ROOT / "plugins" / "qq-napcat" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "1.7.0"


