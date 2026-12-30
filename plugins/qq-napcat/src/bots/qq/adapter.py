"""OneBot 11 群消息到 TRPG HTTP API 的 P0 适配。"""

from __future__ import annotations

import logging
import re
import asyncio
from typing import Any, Protocol

from src.bots.bridge_core.client import DiceFrameClient
from src.bots.bridge_core.commands import (
    advance_force,
    away_target_query,
    hosting_target_query,
    is_advance,
    is_ai_character_create,
    is_attributes_view,
    is_away,
    is_bare_roll,
    is_character_create,
    is_help,
    is_host_ai,
    is_invite,
    is_map,
    is_payment_list,
    is_private_character_creation_request,
    is_private_log,
    is_recap,
    is_return,
    is_roll_request_list,
    is_rollback,
    is_roster,
    is_stop_hosting,
    kp_question,
    luck_decision,
    luck_index,
    parse_attribute_allocate,
    parse_avatar_command,
    parse_gm_command,
    parse_quick_roll,
    parse_roll_resolve,
    parse_table_speech,
    payment_decision,
    payment_index,
    suggest_commands,
)
from src.bots.bridge_core.errors import DiceFrameHTTPError
from src.bots.bridge_core.language import (
    bridge_language,
    bridge_text,
    bridge_use_english_fallback,
    infer_command_language,
)
from src.bots.onebot.codec import parse_inbound_event
from src.bots.bridge_core.presenters import (
    background_lines,
    bind_success_text,
    bound_help_text,
    character_creation_lines,
    character_creation_text,
    character_draft_lines,
    character_draft_text,
    character_public_lines,
    format_action_result,
    format_check_result,
    luck_prompt_lines,
    format_character_attrs,
    format_character_items,
    format_character_skills,
    is_current_location,
    map_lines,
    map_text,
    match_roster_character,
    normalize_summary_line,
    payment_line,
    player_tutorial_lines,
    player_tutorial_text,
    recap_text,
    roster_name_by_uid,
    roster_names,
    text_contains_summary_line,
    unbound_group_text,
    unclaimed_player_text,
)
from src.bots.bridge_core.roll_selection import RollSelectionRegistry
from src.bots.bridge_core.store import JsonBridgeStore
from src.bots.bridge_core.card_renderer import render_card_png
from src.bots.qq.character_flow import QQCharacterFlowMixin
from src.bots.qq.config import QQBotConfig
from src.bots.qq.delivery import QQDeliveryMixin
from src.bots.qq.game_commands import QQGameCommandsMixin
from src.bots.qq.message_utils import invite_target_user_ids, mentions_self, message_text
from src.bots.qq.web_sync import QQWebSyncMixin

TRPGBotAPI = DiceFrameClient
QQSessionStore = JsonBridgeStore
_MAX_BRIDGE_BOUND_GROUPS = 32
_MAX_BRIDGE_ROSTER_ENTRIES = 64


class GroupSender(Protocol):
    async def send_group_text(self, group_id: str, text: str) -> dict[str, Any]: ...
    async def send_private_text(self, user_id: str, text: str) -> dict[str, Any]: ...
    async def send_group_image(self, group_id: str, image_path: str, caption: str = "") -> dict[str, Any]: ...
    async def send_private_image(self, user_id: str, image_path: str, caption: str = "") -> dict[str, Any]: ...


class QQTRPGAdapter(QQDeliveryMixin, QQWebSyncMixin, QQCharacterFlowMixin, QQGameCommandsMixin):
    _mentions_self = staticmethod(mentions_self)
    _text = staticmethod(message_text)
    _invite_target_user_ids = staticmethod(invite_target_user_ids)

    _is_help = staticmethod(is_help)
    _is_roster = staticmethod(is_roster)
    _parse_avatar_command = staticmethod(parse_avatar_command)
    _suggest_commands = staticmethod(suggest_commands)
    _is_character_create = staticmethod(is_character_create)
    _is_ai_character_create = staticmethod(is_ai_character_create)
    _is_invite = staticmethod(is_invite)
    _is_private_character_creation_request = staticmethod(is_private_character_creation_request)
    _is_private_log = staticmethod(is_private_log)
    _is_recap = staticmethod(is_recap)
    _is_map = staticmethod(is_map)
    _is_away = staticmethod(is_away)
    _is_return = staticmethod(is_return)
    _is_host_ai = staticmethod(is_host_ai)
    _is_stop_hosting = staticmethod(is_stop_hosting)
    _hosting_target_query = staticmethod(hosting_target_query)
    _is_bare_roll = staticmethod(is_bare_roll)
    _parse_quick_roll = staticmethod(parse_quick_roll)
    _is_roll_request_list = staticmethod(is_roll_request_list)
    _parse_roll_resolve = staticmethod(parse_roll_resolve)
    _parse_table_speech = staticmethod(parse_table_speech)
    _is_attributes_view = staticmethod(is_attributes_view)
    _parse_attribute_allocate = staticmethod(parse_attribute_allocate)
    _parse_gm_command = staticmethod(parse_gm_command)
    _is_rollback = staticmethod(is_rollback)
    _kp_question = staticmethod(kp_question)
    _away_target_query = staticmethod(away_target_query)
    _is_advance = staticmethod(is_advance)
    _advance_force = staticmethod(advance_force)
    _is_payment_list = staticmethod(is_payment_list)
    _payment_decision = staticmethod(payment_decision)
    _payment_index = staticmethod(payment_index)
    _luck_decision = staticmethod(luck_decision)
    _luck_index = staticmethod(luck_index)

    _format_action_result = staticmethod(format_action_result)
    _recap_text = staticmethod(recap_text)
    _map_lines = staticmethod(map_lines)
    _is_current_location = staticmethod(is_current_location)
    _map_text = staticmethod(map_text)
    _normalize_summary_line = staticmethod(normalize_summary_line)
    _text_contains_summary_line = staticmethod(text_contains_summary_line)
    _payment_line = staticmethod(payment_line)
    _roster_names = staticmethod(roster_names)
    _roster_name_by_uid = staticmethod(roster_name_by_uid)
    _match_roster_character = staticmethod(match_roster_character)
    _bind_success_text = staticmethod(bind_success_text)
    _unbound_group_text = staticmethod(unbound_group_text)
    _unclaimed_player_text = staticmethod(unclaimed_player_text)
    _bound_help_text = staticmethod(bound_help_text)
    _character_creation_lines = staticmethod(character_creation_lines)
    _character_creation_text = staticmethod(character_creation_text)
    _character_draft_lines = staticmethod(character_draft_lines)
    _background_lines = staticmethod(background_lines)
    _character_public_lines = staticmethod(character_public_lines)
    _character_draft_text = staticmethod(character_draft_text)
    _format_character_attrs = staticmethod(format_character_attrs)
    _format_character_skills = staticmethod(format_character_skills)
    _format_character_items = staticmethod(format_character_items)
    _player_tutorial_lines = staticmethod(player_tutorial_lines)
    _player_tutorial_text = staticmethod(player_tutorial_text)

    @staticmethod
    def _render_card_png(*args, **kwargs):
        return render_card_png(*args, **kwargs)

    def __init__(self, api: TRPGBotAPI, store: QQSessionStore, sender: GroupSender,
                 config: QQBotConfig | None = None) -> None:
        self.api = api
        self.store = store
        self.sender = sender
        self.self_id = ""
        self.logger = logging.getLogger("trpg.qq.adapter")
        self.config = config
        config_data_path = getattr(config, "data_path", None)
        self.card_dir = ((config_data_path.parent if config_data_path else store.path.parent) / "cards")
        self.character_wizards: dict[str, dict[str, Any]] = {}
        self._web_sync_last_round: dict[str, int] = {}
        self._web_sync_seen_actions: dict[str, set[str]] = {}
        self._web_sync_seen_luck: dict[str, set[str]] = {}
        self._web_sync_seen_payments: dict[str, set[str]] = {}
        self._web_sync_scene_images: dict[str, str] = {}
        self._web_sync_seen_roll_requests: dict[str, set[str]] = {}
        self._web_sync_speech_cursors: dict[str, str] = {}
        self._web_sync_seen_speech_ids: dict[str, set[str]] = {}
        self._web_sync_run_ids: dict[str, str] = {}
        self._web_sync_failures: dict[str, int] = {}
        self._group_action_inflight: dict[str, bool] = {}
        self._sync_coordinator: Any = None
        self._roll_selections = RollSelectionRegistry()

    async def handle_payload(self, payload: dict[str, Any]) -> None:
        event = parse_inbound_event(payload, fallback_self_id=self.self_id)
        if event.self_id:
            self.self_id = event.self_id
        if event.kind == "meta":
            return
        message_type = event.detail_type
        if event.kind != "message" or message_type not in {"group", "private"}:
            return
        if event.user_id and event.user_id == (event.self_id or self.self_id):
            return
        if not await self.store.remember_message(event.message_id):
            return
        segments = list(event.segments)
        self_id = event.self_id or self.self_id
        if message_type == "group" and not (event.mentioned_self or self._mentions_self(segments, self_id)):
            return
        group_id = event.group_id
        platform_user_id = event.user_id
        if not await self._message_allowed(group_id, platform_user_id, message_type == "private"):
            return
        text = event.text.strip()
        skip_extensions = False
        if message_type == "private" and platform_user_id:
            wizard = self.character_wizards.get(platform_user_id)
            if wizard is not None:
                if self._wizard_stale(wizard):
                    self.character_wizards.pop(platform_user_id, None)
                else:
                    skip_extensions = True
        if skip_extensions:
            extension = {"handled": False, "payload": {"text": text}, "outputs": []}
        else:
            extension = await self._apply_message_extensions(
                message_type=message_type,
                stream_id=platform_user_id if message_type == "private" else group_id,
                platform_user_id=platform_user_id,
                text=text,
                mentioned_bot=message_type == "group",
            )
        if extension.get("handled"):
            outputs = extension.get("outputs") if isinstance(extension.get("outputs"), list) else []
            if message_type == "private":
                await self._deliver_private_extension_outputs(platform_user_id, outputs)
            else:
                await self._deliver_group_extension_outputs(group_id, outputs)
            return
        extension_payload = extension.get("payload")
        if isinstance(extension_payload, dict):
            text = str(extension_payload.get("text") or text).strip()
        if not await self._remember_command_signature(message_type, group_id, platform_user_id, text):
            self.logger.info("QQ 重复命令已忽略: type=%s group=%s user=%s text=%s",
                             message_type, group_id, platform_user_id, text[:40])
            return
        # 私聊一律走 _handle_private：群临时会话的 private 消息也带 group_id，
        # 用 group_id 判断会让车卡描述漏进 _handle_command 被当成对局行动。
        if message_type == "private":
            if platform_user_id:
                try:
                    await self._handle_private(platform_user_id, text)
                except Exception as exc:
                    self.logger.exception("QQ 私聊指令处理失败")
                    if getattr(self.sender, "send_private_text", None):
                        language = self._private_language(platform_user_id)
                        if not self.store.bindings_for_platform(platform_user_id):
                            language = infer_command_language(text)
                        await self._send_private_text(
                            platform_user_id,
                            bridge_text(language, "服务暂时不可用：{error}", "The service is temporarily unavailable: {error}", error=exc),
                        )
            return
        if not group_id or not platform_user_id:
            return
        try:
            await self._handle_command(group_id, platform_user_id, text, segments)
        except Exception as exc:
            self.logger.exception("QQ 指令处理失败")
            language = self._group_language(self.store.group(group_id)) if self.store.group(group_id) else infer_command_language(text)
            await self._send_group_text(
                group_id,
                bridge_text(language, "服务暂时不可用：{error}", "The service is temporarily unavailable: {error}", error=exc),
            )

    async def _apply_message_extensions(
        self,
        *,
        message_type: str,
        stream_id: str,
        platform_user_id: str,
        text: str,
        mentioned_bot: bool,
    ) -> dict[str, Any]:
        apply_extensions = getattr(self.api, "apply_bridge_extensions", None)
        payload: dict[str, Any] = {
            "platform": "qq",
            "kind": "command",
            "scope": message_type,
            "stream_id": stream_id,
            "user_id": platform_user_id,
            "text": text,
            "mentioned_bot": mentioned_bot,
        }
        if not callable(apply_extensions):
            return {"handled": False, "payload": payload, "outputs": []}
        group = self.store.group(stream_id) if message_type == "group" else None
        if group:
            is_gm = bool(
                platform_user_id and platform_user_id == str(group.get("gm_platform_id") or "")
            )
            payload["game_key"] = str(group.get("game_key") or "")
            player = self.store.player(stream_id, platform_user_id)
            payload["actor"] = str((player or {}).get("user_id") or "")
            payload["language"] = self._group_language(group)
            payload["is_gm"] = is_gm
            payload["gm_uid"] = str(group.get("gm_uid") or "") if is_gm else ""
            payload["roster"] = [
                {
                    "name": entry["name"],
                    "user_id": entry["user_id"],
                    "claimed": bool(entry["platform_id"]),
                }
                for entry in self._group_roster_entries(stream_id, group)[:_MAX_BRIDGE_ROSTER_ENTRIES]
            ]
        elif message_type == "private":
            bound_groups: list[dict[str, Any]] = []
            for gid, ginfo in sorted(getattr(self.store, "groups", {}).items()):
                if len(bound_groups) >= _MAX_BRIDGE_BOUND_GROUPS:
                    break
                if not isinstance(ginfo, dict) or not ginfo.get("game_key"):
                    continue
                is_gm = bool(platform_user_id and str(ginfo.get("gm_platform_id") or "") == platform_user_id)
                player = self.store.player(gid, platform_user_id)
                has_seat = bool(player and player.get("game_key") == ginfo.get("game_key"))
                if not (is_gm or has_seat):
                    continue
                bound_groups.append({
                    "stream_id": str(gid),
                    "game_key": str(ginfo.get("game_key") or ""),
                    "actor": str((player or {}).get("user_id") or ""),
                    "is_gm": is_gm,
                    "language": self._group_language(ginfo),
                })
            payload["bound_groups"] = bound_groups
        try:
            return await apply_extensions("before_message", payload)
        except Exception:
            self.logger.warning("Bot Bridge 消息扩展调用失败，继续使用内置逻辑", exc_info=True)
            return {"handled": False, "payload": payload, "outputs": []}

    async def _message_allowed(self, group_id: str, user_id: str, private: bool = False) -> bool:
        config = self.config
        if not config:
            return True
        if user_id in config.blocked_users:
            self.logger.warning("全局屏蔽用户 %s 的消息已丢弃", user_id)
            return False
        if config.block_official_bots and group_id:
            checker = getattr(self.sender, "is_official_bot", None)
            if checker and await checker(group_id, user_id):
                self.logger.warning("QQ 官方机器人消息已丢弃")
                return False
        configured = config.private_list if private else config.group_list
        mode = config.private_list_mode if private else config.group_list_mode
        target = user_id if private else group_id
        # 名单为空时不设限（白名单空 = 全部放行，黑名单空 = 无可屏蔽项）。
        # 填了名单即生效，不再要求额外打开开关。
        if not configured:
            return True
        allowed = target in configured
        if mode == "blacklist":
            allowed = not allowed
        if not allowed and config.show_dropped_logs:
            self.logger.warning("%s %s 未通过聊天名单过滤", "私聊" if private else "群聊", target)
        return allowed

    async def _handle_private(self, platform_user_id: str, text: str) -> None:
        sender = getattr(self.sender, "send_private_text", None)
        if not sender:
            return
        wizard = self.character_wizards.get(platform_user_id)
        if wizard is not None:
            if self._wizard_stale(wizard):
                self.character_wizards.pop(platform_user_id, None)
            else:
                await self._handle_character_wizard_private(platform_user_id, text)
                return
        bindings = self.store.bindings_for_platform(platform_user_id)
        if not bindings:
            language = infer_command_language(text)
            await self._send_private_text(platform_user_id, bridge_text(language, "尚未在任何已绑定群中认领角色。", "You have not claimed a character in any bound chat."))
            return
        if len(bindings) > 1:
            language = infer_command_language(text)
            await self._send_private_text(platform_user_id, bridge_text(language, "你在多个群中拥有角色，请在对应群内 @Bot 操作。", "You have characters in multiple chats. Please use @Bot in the relevant chat."))
            return
        group_id, player = bindings[0]
        language = self._group_language(self.store.group(group_id))
        game_key, actor = player["game_key"], player["user_id"]
        cmd = text.lstrip("/\uff0f").strip()
        payment_decision = self._payment_decision(cmd)
        if payment_decision is not None:
            await self._resolve_payment_private(platform_user_id, game_key, actor, payment_decision, cmd)
            return
        if self._is_payment_list(cmd):
            await self._send_payment_list_private(platform_user_id, game_key, actor)
            return
        if self._is_private_log(cmd):
            await self._send_private_log_private(platform_user_id, game_key, actor)
            return
        if self._is_recap(cmd):
            await self._send_recap_private(platform_user_id, game_key, actor)
            return
        if cmd.lower() in {"状态", "我的状态", "status", "my status"}:
            data = await self.api.characters(game_key, actor)
            found = next((item for item in data.get("players", []) if item.get("user_id") == actor), None)
            if not found:
                await self._send_private_text(platform_user_id, bridge_text(language, "未找到当前角色。", "Current character not found."))
                return
            if hasattr(self, "_send_private_sheet") and getattr(self.sender, "send_private_image", None):
                from src.bots.bridge_core.sheet_renderer import build_sheet_overview_model

                model = build_sheet_overview_model(
                    found,
                    rule_attrs=data.get("rule_attrs") if isinstance(data.get("rule_attrs"), list) else (),
                    rule_meta=data.get("rule_meta") if isinstance(data.get("rule_meta"), dict) else None,
                    language=language,
                )
                if await self._send_private_sheet(platform_user_id, model):
                    return
            sheet = found.get("character_sheet", {})
            english = bridge_use_english_fallback(language)
            await self._send_private_card(
                platform_user_id,
                title=str(found.get("character_name") or actor),
                subtitle="Character status" if english else "角色状态",
                lines=[
                    (
                        f"HP {sheet.get('hp',0)}/{sheet.get('max_hp',0)}  Gold {sheet.get('gold',0)}"
                        if english else
                        f"HP {sheet.get('hp',0)}/{sheet.get('max_hp',0)}  金币 {sheet.get('gold',0)}"
                    ),
                ],
                fallback=(
                    f"{found.get('character_name') or actor}  HP {sheet.get('hp',0)}/{sheet.get('max_hp',0)}  Gold {sheet.get('gold',0)}"
                    if english else
                    f"{found.get('character_name') or actor}  HP {sheet.get('hp',0)}/{sheet.get('max_hp',0)}  金币 {sheet.get('gold',0)}"
                ),
            )
            return
        if self._is_roll_request_list(cmd):
            await self._send_roll_requests_private(platform_user_id, game_key, actor)
            return
        resolve_idx = self._parse_roll_resolve(cmd)
        if resolve_idx is not None:
            await self._resolve_roll_request_private(platform_user_id, game_key, actor, resolve_idx)
            return
        quick_roll = self._parse_quick_roll(text) or self._parse_quick_roll(cmd)
        if quick_roll is not None:
            await self._quick_roll_private(platform_user_id, game_key, actor, quick_roll[0], quick_roll[1])
            return
        if self._is_bare_roll(text) or self._is_bare_roll(cmd):
            await self._bare_roll_private(platform_user_id, game_key, actor)
            return
        luck = self._luck_decision(cmd)
        if luck is not None:
            await self._resolve_luck_private(platform_user_id, game_key, actor, cmd, spend=luck)
            return
        if not cmd or self._is_help(cmd):
            if bridge_use_english_fallback(language):
                await self._send_private_card(
                    platform_user_id,
                    title="DiceFrame private-message help",
                    subtitle="Utility commands only; actions are not submitted here",
                    lines=[
                        "Private messages do not enter the campaign",
                        "status — view your character",
                        "recap — view the public recap",
                        "checks are adjudicated and rolled automatically",
                        "sense — view private character information",
                        "pay — handle pending payments",
                        "Create characters in the group with @me create character / @me AI character",
                    ],
                    fallback="Private commands: status, recap, sense, and pay. Checks are automatic; submit campaign actions in the group.",
                )
                return
            await self._send_private_card(
                platform_user_id,
                title="DiceFrame 私聊帮助",
                subtitle="功能入口，不提交正式行动",
                lines=["私聊不会进入正式对局", "发送“状态”查看角色", "发送“前情”查看公开提要", "检定由系统自动判断并掷骰", "发送“感知”查看私密信息", "发送“支付”处理待付款", "车卡请回群聊发 @我 车卡 / @我 AI车卡"],
                fallback="私聊不会进入正式对局。可发送“状态”“前情”“感知”“支付”；检定自动处理。车卡请回群聊发 @我 车卡 / @我 AI车卡。",
            )
            return
        if self._is_private_character_creation_request(text):
            if bridge_use_english_fallback(language):
                await self._send_private_text(
                    platform_user_id,
                    "Do not start character creation in an ordinary private message.\n"
                    "Return to the group and send: @me create character.\n"
                    "For an AI draft, send @me AI character in the group; I will then guide you privately.",
                )
                return
            await self._send_private_text(
                platform_user_id,
                "车卡不要在普通私聊里直接说，避免误进剧情。\n"
                "请回群聊发送：@我 车卡 / @我 新建角色。\n"
                "如果想用 AI 辅助车卡，请在群聊发送：@我 AI车卡；之后我会私聊引导你。",
            )
            return
        if bridge_use_english_fallback(language):
            await self._send_private_text(
                platform_user_id,
                "Private messages are for utility commands and are not submitted as campaign actions.\n"
                "Available: status / recap / sense / pay. Checks are automatic.\n"
                "Create characters in the group with @me create character or @me AI character.\n"
                "Submit actions in the group with @Bot, or use the web play page.",
            )
            return
        await self._send_private_text(
            platform_user_id,
            "我在。私聊 Bot 只做功能操作，不会把对话送进正式对局。\n"
            "可用：状态 / 前情 / 感知 / 支付；检定由系统自动处理。\n"
            "车卡请回群聊发：@我 车卡；AI 辅助车卡发：@我 AI车卡。\n"
            "正式行动请在群聊 @Bot 发送，或到网页游玩界面提交。",
        )

    async def _handle_command(
        self,
        group_id: str,
        platform_user_id: str,
        text: str,
        segments: list[dict[str, Any]] | None = None,
    ) -> None:
        cmd = text.lstrip("/\uff0f").strip()
        bind_match = re.match(r"^(?:绑定|bind)\s+(\S+)\s+(\S+)\s*$", cmd, re.IGNORECASE)
        if bind_match:
            result = await self.api.bind_game(bind_match.group(1), bind_match.group(2), group_id=group_id)
            language = bridge_language(result.get("language"))
            await self.store.bind_group(
                group_id,
                result["game_key"],
                platform_user_id,
                result["gm_uid"],
                result.get("players", []),
                language,
            )
            self._roll_selections.clear_scope(f"group:{group_id}")
            if self._sync_coordinator is not None:
                self._sync_coordinator.notify_bindings_changed()
            link = await self._join_link(result["game_key"])
            if bridge_use_english_fallback(language):
                await self._send_group_card(
                    group_id,
                    title="DiceFrame connected",
                    subtitle=str(result.get("world_name") or result["game_key"]),
                    lines=[
                        "GM identity confirmed.",
                        "Next: players send “@me join Character Name”.",
                        f"Available: {self._roster_names({'roster': result.get('players', [])}, language)}",
                        "Start playing: @me I inspect the area.",
                        "Common: @me ask <question> / status / recap / map / help",
                    ],
                    fallback=self._bind_success_text(result, language=language),
                    link_text=self._link_text("Web page", link, language),
                )
                return
            await self._send_group_card(
                group_id,
                title="DiceFrame 已绑定",
                subtitle=str(result.get("world_name") or result["game_key"]),
                lines=[
                    "GM 身份已确认。",
                    "下一步：玩家发送“@我 加入 角色名”。",
                    f"可认领：{self._roster_names({'roster': result.get('players', [])})}",
                    "开始玩：@我 我调查四周。",
                    "常用：@我 询问 <问题> / @我 状态 / @我 前情 / @我 地图 / @我 帮助",
                ],
                fallback=self._bind_success_text(result),
                link_text=self._link_text("网页入口", link),
            )
            return

        group = self.store.group(group_id)
        if not group:
            language = infer_command_language(text)
            await self._send_group_text(group_id, self._unbound_group_text(language=language))
            return
        language = self._group_language(group)
        player = self.store.player(group_id, platform_user_id)
        if self._is_ai_character_create(cmd):
            await self._send_character_creation_guide(
                group_id, platform_user_id, group, start_private_ai=True
            )
            return
        if self._is_character_create(cmd):
            await self._send_character_creation_guide(group_id, platform_user_id, group)
            return
        if self._is_invite(cmd):
            target_user_ids = self._invite_target_user_ids(segments or [], self.self_id, platform_user_id, cmd)
            await self._send_invite_link(group_id, group, target_user_ids=target_user_ids)
            return
        if self._is_recap(cmd):
            await self._send_recap_group(group_id, group)
            return
        if self._is_map(cmd):
            await self._send_map_group(group_id, group)
            return
        if self._is_advance(cmd):
            await self._advance_group(group_id, platform_user_id, group, cmd)
            return
        gm_directive = self._parse_gm_command(cmd)
        if gm_directive is not None:
            await self._gm_command_group(group_id, platform_user_id, group, gm_directive)
            return
        if self._is_rollback(cmd):
            await self._rollback_group(group_id, platform_user_id, group)
            return
        if self._is_stop_hosting(cmd):
            await self._set_hosting_group(group_id, platform_user_id, group, cmd, host=False)
            return
        if self._is_host_ai(cmd):
            await self._set_hosting_group(group_id, platform_user_id, group, cmd, host=True)
            return
        if self._is_away(cmd) or self._is_return(cmd):
            await self._set_away_group(group_id, platform_user_id, group, cmd, away=self._is_away(cmd))
            return
        if self._is_roll_request_list(cmd):
            actor_or_gm = str((player or {}).get("user_id") or group.get("gm_uid") or "")
            await self._send_roll_requests_group(group_id, group["game_key"], actor_or_gm)
            return
        if self._is_roster(cmd):
            await self._send_roster_group(group_id, group)
            return
        avatar_target = self._parse_avatar_command(cmd)
        if avatar_target is not None:
            await self._generate_avatar_group(group_id, platform_user_id, group, avatar_target)
            return
        if self._is_help(cmd):
            roster_entries = self._group_roster_entries(group_id, group)
            if bridge_use_english_fallback(language):
                binding_summary = ", ".join(
                    f"{e['name']} ({'QQ ' + e['platform_id'] if e['platform_id'] else 'unbound'})"
                    for e in roster_entries
                ) or self._roster_names(group, language)
                await self._send_group_card(
                    group_id,
                    title="DiceFrame chat quick start",
                    subtitle="Underlined commands may use AI quota",
                    lines=[
                        f"Party roster: {binding_summary}",
                        "",
                        "1. Claim: @me join Character Name | @me roster",
                        "Need one? @me create character; AI draft: @me __AI character__",
                        "Portrait: @me __generate avatar__ [name] | Invite: @me invite",
                        "Catch up: @me recap | Map: @me map",
                        "2. Act: @me __I inspect the area__",
                        "Table talk without acting: @me __ask__ <question>",
                        "3. Checks are adjudicated and rolled automatically after everyone acts",
                        "GM: @me __advance__ / rollback / gm <directive>",
                        "AI hosting: @me __host__ Name / @me unhost Name",
                        "Free roll & checks: @me .r 1d20+2 / @me checks / @me rollcheck",
                        "Table speech (no action): @me say ... / @me ooc ...",
                        "Step away: @me away; return: @me back",
                        "Status & sheet: @me status | Spend points: @me attributes / add",
                    ],
                    fallback=self._bound_help_text(group, language=language),
                )
                return
            binding_summary = "、".join(
                f"{e['name']}（{'QQ ' + e['platform_id'] if e['platform_id'] else '未绑定'}）"
                for e in roster_entries
            ) or self._roster_names(group)
            await self._send_group_card(
                group_id,
                title="DiceFrame 群聊新手指南",
                subtitle="下划线指令可能消耗模型额度",
                lines=[
                    f"本团角色：{binding_summary}",
                    "",
                    "1. 认领角色：@我 加入 角色名｜@我 角色列表",
                    "没有角色：@我 新建角色 / 车卡；AI 辅助：@我 __AI车卡__",
                    "角色头像：@我 __生成头像__ [角色名]｜邀请：@我 邀请",
                    "补前情：@我 前情｜看地图：@我 地图",
                    "2. 描述行动：@我 __我观察四周__",
                    "桌外询问主持人（不耗行动）：@我 __询问__ <问题>",
                    "桌边发言（不耗行动）：@我 说 <台词> / @我 场外 <内容>",
                    "自由掷骰 / 待掷检定：@我 .r 1d20+2 / @我 待掷骰 / @我 投检定",
                    "3. 全员行动齐后，系统自动判断检定并掷骰",
                    "GM：@我 __推进__ / @我 回滚 / @我 gm <指令> / @我 __托管__ 角色名",
                    "临时离开：@我 暂离；回来：@我 回来",
                    "随时查看：@我 状态（纸质角色卡）",
                    "加点：@我 加点 查看；@我 加 属性名 数值 消耗点数",
                ],
                fallback=self._bound_help_text(group),
            )
            return
        join_match = re.match(r"^(?:加入\s*|join\s+)(.+)$", cmd, re.IGNORECASE)
        if join_match:
            await self._join_character(group_id, platform_user_id, join_match.group(1).strip(), group)
            return
        if not player:
            await self._send_group_text(group_id, self._unclaimed_player_text(group, language=language))
            return
        actor = player["user_id"]
        game_key = group["game_key"]
        question = self._kp_question(cmd)
        if question is not None:
            await self._ask_kp_group(group_id, game_key, actor, question)
            return
        speech = self._parse_table_speech(cmd)
        if speech is not None:
            await self._say_group(group_id, game_key, actor, speech[1], mode=speech[0])
            return
        resolve_idx = self._parse_roll_resolve(cmd)
        if resolve_idx is not None:
            await self._resolve_roll_request_group(group_id, game_key, actor, resolve_idx)
            return
        quick_roll = self._parse_quick_roll(text) or self._parse_quick_roll(cmd)
        if quick_roll is not None:
            await self._quick_roll_group(group_id, game_key, actor, quick_roll[0], quick_roll[1])
            return
        payment_decision = self._payment_decision(cmd)

        if self._is_attributes_view(cmd):
            await self._send_attributes_card(group_id, game_key, actor)
            return
        allocation = self._parse_attribute_allocate(cmd)
        if allocation is not None:
            await self._allocate_attribute(group_id, game_key, actor, allocation[0], allocation[1])
            return
        if payment_decision is not None:
            await self._resolve_payment_group(group_id, platform_user_id, game_key, actor, payment_decision, cmd)
            return
        if self._is_payment_list(cmd):
            await self._send_payment_list_group(group_id, platform_user_id, game_key, actor)
            return
        if self._is_private_log(cmd):
            await self._send_private_log_group(group_id, platform_user_id, game_key, actor)
            return
        if self._is_recap(cmd):
            await self._send_recap_group(group_id, group)
            return
        if self._is_map(cmd):
            await self._send_map_group(group_id, group)
            return
        if self._is_away(cmd) or self._is_return(cmd):
            await self._set_away_group(group_id, platform_user_id, group, cmd, away=self._is_away(cmd), actor_uid=actor)
            return
        if cmd.lower() in {"状态", "我的状态", "status", "my status"}:
            await self._send_status(group_id, platform_user_id, game_key, actor)
            return
        luck = self._luck_decision(cmd)
        if luck is not None:
            await self._resolve_luck_group(group_id, game_key, actor, cmd, spend=luck)
            return
        if self._is_bare_roll(text) or self._is_bare_roll(cmd):
            await self._bare_roll_group(group_id, game_key, actor)
            return
        if not text:
            await self._send_group_text(group_id, bridge_text(language, "请在 @我 后描述行动，或发送“帮助”。", "Describe an action after mentioning me, or send “help”."))
            return
        if text.startswith(("/", "\uff0f")) and not re.match(r"^[/\uff0f]me(?:\s+|$)", text, re.IGNORECASE):
            suggestions = self._suggest_commands(text, language=language, scope="group")
            if suggestions:
                hint = (" / ".join(f"/{item}" for item in suggestions))
                await self._send_group_text(
                    group_id,
                    bridge_text(
                        language,
                        f"未识别该斜杠指令（未提交行动）。你是想发：{hint}？",
                        f"Unknown slash command (no action submitted). Did you mean: {hint}?",
                    ),
                )
            else:
                await self._send_group_text(
                    group_id,
                    bridge_text(
                        language,
                        "未识别该斜杠指令（未提交行动）。发送“@我 帮助”查看可用指令。",
                        "Unknown slash command (no action submitted). Send “@me help” for available commands.",
                    ),
                )
            return

        self._group_action_inflight[game_key] = True
        try:
            result = await self._action_with_group_thinking(group_id, game_key, actor, text)
            await self._send_action_result(group_id, game_key, actor, result)
        finally:
            self._group_action_inflight[game_key] = False

    async def _ask_kp_group(
        self,
        group_id: str,
        game_key: str,
        actor: str,
        question: str,
    ) -> None:
        language = self._group_language(self.store.group(group_id))
        if not question:
            await self._send_group_text(group_id, bridge_text(
                language,
                "请发送：@我 询问 <问题>。这不会消耗行动或推进剧情。",
                "Send: @me ask <question>. This does not consume an action or advance the story.",
            ))
            return
        await self._send_group_text(group_id, bridge_text(
            language,
            "KP 正在查看当前记录…",
            "The GM is checking the current record…",
        ))
        result = await self.api.ask_kp(game_key, actor, question)
        answer = str(result.get("answer") or "").strip()
        await self._send_group_text(
            group_id,
            bridge_text(language, "KP：{answer}", "GM: {answer}", answer=answer),
        )

    async def _action_with_group_thinking(self, group_id: str, game_key: str, actor: str,
                                          text: str, *, confirm: bool = False) -> dict[str, Any]:
        show_thinking = not confirm and await self._will_trigger_gm_thinking(game_key, actor)
        task = asyncio.create_task(self.api.action(game_key, actor, text, confirm=confirm, source="group"))
        if confirm:
            language = self._group_language(self.store.group(group_id))
            await self._send_group_text(group_id, bridge_text(language, "正在结算检定；若可使用幸运，会先等待你的选择。", "Resolving the check. If Luck can be spent, you will be asked before the story continues."))
        elif show_thinking:
            await self._send_group_thinking(group_id)
        return await task

    async def _action_with_private_thinking(self, platform_user_id: str, game_key: str, actor: str,
                                            text: str, *, confirm: bool = False) -> dict[str, Any]:
        show_thinking = not confirm and await self._will_trigger_gm_thinking(game_key, actor)
        task = asyncio.create_task(self.api.action(game_key, actor, text, confirm=confirm, source="group"))
        if confirm:
            language = self._private_language(platform_user_id)
            await self._send_private_text(platform_user_id, bridge_text(language, "正在结算检定；若可使用幸运，会先等待你的选择。", "Resolving the check. If Luck can be spent, you will be asked before the story continues."))
        elif show_thinking:
            await self._send_private_thinking(platform_user_id)
        return await task

    async def _will_trigger_gm_thinking(self, game_key: str, actor: str) -> bool:
        try:
            detail = await self.api.game_detail(game_key, actor)
        except Exception:
            self.logger.warning("获取行动前多人状态失败，跳过 QQ 思考提示", exc_info=True)
            return False
        multiplayer = detail.get("multiplayer") if isinstance(detail.get("multiplayer"), dict) else {}
        if detail.get("solo_mode") or multiplayer.get("solo_mode"):
            return True
        waiting = multiplayer.get("waiting_players") if isinstance(multiplayer.get("waiting_players"), list) else []
        waiting_ids = {
            str(item.get("user_id") or "")
            for item in waiting
            if isinstance(item, dict) and str(item.get("user_id") or "")
        }
        return waiting_ids == {actor}

    async def _send_group_thinking(self, group_id: str) -> None:
        language = self._group_language(self.store.group(group_id))
        await self._send_group_text(group_id, bridge_text(
            language,
            "GM 正在思考中，生成下一段剧情…",
            "The GM is thinking and preparing the next part of the story…",
        ))

    async def _send_private_thinking(self, platform_user_id: str) -> None:
        language = self._private_language(platform_user_id)
        await self._send_private_text(platform_user_id, bridge_text(
            language,
            "GM 正在思考中，生成下一段剧情…",
            "The GM is thinking and preparing the next part of the story…",
        ))

    async def _join_character(self, group_id: str, platform_user_id: str, name: str,
                              group: dict[str, Any]) -> None:
        language = self._group_language(group)
        if not name:
            await self._send_group_text(group_id, bridge_text(language, "请发送：@我 加入 <角色名>", "Please send: @me join <Character Name>"))
            return
        group = await self._refresh_group_roster(group_id, group)
        matches = self._match_roster_character(group.get("roster", []), name)
        if len(matches) != 1:
            await self._send_group_text(group_id, bridge_text(language, "没有找到唯一匹配的角色，请输入完整角色名。", "Could not find one unique character. Please enter the full character name."))
            return
        user_id = str(matches[0].get("user_id") or "")
        control = matches[0].get("control")
        mode = str(control.get("mode") or "") if isinstance(control, dict) else ""
        if mode in {"ai", "unclaimed"} and callable(getattr(self.api, "set_player_control", None)):
            game_key = str(group.get("game_key") or "")
            gm_uid = str(group.get("gm_uid") or "")
            try:
                await self.api.set_player_control(game_key, gm_uid, user_id, mode="human")
            except DiceFrameHTTPError as exc:
                if getattr(exc, "status", 0) == 409:
                    await self._send_group_text(
                        group_id,
                        bridge_text(
                            language,
                            "正在推进剧情，请等本轮结束后再认领角色。",
                            "The round is being processed; claim the character after it finishes.",
                        ),
                    )
                    return
                raise
        if not await self.store.bind_player(group_id, platform_user_id, user_id):
            await self._send_group_text(group_id, bridge_text(language, "该角色已被其他群成员认领。", "That character has already been claimed by another member."))
            return
        await self._send_group_text(group_id, bridge_text(language, "已认领角色：{name}", "Character claimed: {name}", name=matches[0].get("character_name") or name))

    async def _refresh_group_roster(self, group_id: str, group: dict[str, Any]) -> dict[str, Any]:
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        if not game_key or not gm_uid:
            return group
        try:
            data = await self.api.characters(game_key, gm_uid)
        except Exception:
            self.logger.warning("刷新群聊角色名单失败", exc_info=True)
            return group
        players = data.get("players") if isinstance(data.get("players"), list) else None
        if players is None:
            return group
        roster_by_key: dict[str, dict[str, Any]] = {}
        for item in group.get("roster", []):
            if isinstance(item, dict):
                key = str(item.get("user_id") or item.get("character_name") or "")
                if key:
                    roster_by_key[key] = item
        for item in players:
            if isinstance(item, dict):
                key = str(item.get("user_id") or item.get("character_name") or "")
                if key:
                    roster_by_key[key] = item
        roster = list(roster_by_key.values())
        await self.store.update_group_roster(group_id, roster)
        fresh = dict(group)
        fresh["roster"] = roster
        return fresh

    async def _pending_luck_for_actor(self, game_key: str, actor: str) -> tuple[list[dict], list[dict]]:
        detail = await self.api.game_detail(game_key, actor)
        all_pending = [
            check for check in (detail.get("pending_luck_decisions") or [])
            if isinstance(check, dict)
        ]
        own_pending = [
            check for check in all_pending
            if str(check.get("actor_uid") or "") == actor
        ]
        return own_pending, all_pending

    async def _resolve_luck_group(
        self,
        group_id: str,
        game_key: str,
        actor: str,
        text: str,
        *,
        spend: bool,
    ) -> None:
        language = self._group_language(self.store.group(group_id))
        own_pending, all_pending = await self._pending_luck_for_actor(game_key, actor)
        if not own_pending:
            await self._send_group_text(group_id, bridge_text(language, "当前没有等待你处理的幸运选择。", "There is no Luck decision waiting for you."))
            return
        index = self._luck_index(text)
        if index > len(own_pending):
            await self._send_group_text(group_id, bridge_text(language, "没有第 {index} 个幸运选择。", "There is no Luck decision #{index}.", index=index))
            return
        check = own_pending[index - 1]
        self._group_action_inflight[game_key] = True
        try:
            if len(all_pending) == 1:
                await self._send_group_thinking(group_id)
            result = await self.api.resolve_luck(
                game_key,
                actor,
                str(check.get("check_id") or ""),
                spend=spend,
            )
            if result.get("advanced"):
                await self._send_action_result(group_id, game_key, actor, result)
                return
            cost = int(check.get("luck_cost", 0) or 0)
            message = (
                f"Spent {cost} Luck; the check is now a regular success."
                if spend else "Luck was not spent; the failure is kept."
            ) if bridge_use_english_fallback(language) else (
                f"已消耗 {cost} 点幸运，本次检定改为普通成功。"
                if spend else "未使用幸运，本次检定保留失败。"
            )
            if result.get("pending_luck_decisions"):
                message += " Waiting for other Luck decisions." if bridge_use_english_fallback(language) else " 仍在等待其他角色选择幸运。"
            await self._send_group_text(group_id, message)
        finally:
            self._group_action_inflight[game_key] = False

    async def _resolve_luck_private(
        self,
        platform_user_id: str,
        game_key: str,
        actor: str,
        text: str,
        *,
        spend: bool,
    ) -> None:
        language = self._private_language(platform_user_id)
        own_pending, all_pending = await self._pending_luck_for_actor(game_key, actor)
        if not own_pending:
            await self._send_private_text(platform_user_id, bridge_text(language, "当前没有等待你处理的幸运选择。", "There is no Luck decision waiting for you."))
            return
        index = self._luck_index(text)
        if index > len(own_pending):
            await self._send_private_text(platform_user_id, bridge_text(language, "没有第 {index} 个幸运选择。", "There is no Luck decision #{index}.", index=index))
            return
        check = own_pending[index - 1]
        if len(all_pending) == 1:
            await self._send_private_thinking(platform_user_id)
        result = await self.api.resolve_luck(
            game_key,
            actor,
            str(check.get("check_id") or ""),
            spend=spend,
        )
        cost = int(check.get("luck_cost", 0) or 0)
        lines = [(
            f"Spent {cost} Luck; the check is now a regular success."
            if spend else "Luck was not spent; the failure is kept."
        ) if bridge_use_english_fallback(language) else (
            f"已消耗 {cost} 点幸运，本次检定改为普通成功。"
            if spend else "未使用幸运，本次检定保留失败。"
        )]
        narration = str(result.get("narration") or "").strip()
        if narration:
            lines.extend(narration.splitlines())
        elif result.get("pending_luck_decisions"):
            lines.append("Waiting for other Luck decisions." if bridge_use_english_fallback(language) else "仍在等待其他角色选择幸运。")
        await self._send_private_card(
            platform_user_id,
            title="Luck decision" if bridge_use_english_fallback(language) else "幸运选择",
            subtitle="Resolved" if bridge_use_english_fallback(language) else "已处理",
            lines=lines,
            fallback="\n".join(lines),
        )

    async def _send_action_result(self, group_id: str, game_key: str, actor: str,
                                  result: dict[str, Any]) -> None:
        language = self._group_language(self.store.group(group_id))
        roll = result.get("roll") or {}
        advanced = bool(result.get("advanced"))
        narration = str(result.get("narration") or "").strip()
        quick_actions = result.get("quick_actions") if isinstance(result.get("quick_actions"), list) else []
        raw_pending = result.get("economy_proposals") if isinstance(result.get("economy_proposals"), list) else result.get("pending_payments")
        pending = raw_pending if isinstance(raw_pending, list) else []
        checks = result.get("check_results") if isinstance(result.get("check_results"), list) else []

        if advanced:
            # 群行动触发推进：拉 game_detail 拿真实 recap（result.recap 是 last_state_update，无轮次字段，
            # 直接读会让 round_number=0、去重失效，_poll 又发第二张）。发合并卡后标记该轮已群发。
            round_number = 0
            state_changes: list = []
            try:
                detail = await self.api.game_detail(game_key, actor)
                round_number = int(detail.get("round_number") or 0)
                recap = detail.get("recap") or {}
                recent = recap.get("recent_rounds") if isinstance(recap.get("recent_rounds"), list) else []
                if recent and isinstance(recent[-1], dict):
                    latest = recent[-1]
                    gm = str(latest.get("gm_response") or "").strip()
                    if gm:
                        narration = gm
                    sc = latest.get("state_changes")
                    if isinstance(sc, list):
                        state_changes = sc
                qa = detail.get("quick_actions")
                if isinstance(qa, list):
                    quick_actions = qa
            except Exception:
                self.logger.warning("群聊行动推进后拉取回合详情失败", exc_info=True)
            await self._send_round_summary_card(
                group_id,
                round_number,
                narration,
                state_changes,
                roll=roll,
                check_results=checks,
                pending_payments=pending,
                quick_actions=quick_actions,
            )
            if game_key and round_number:
                sync_key = self._web_sync_key(group_id, game_key)
                self._web_sync_last_round[sync_key] = round_number
                self._web_sync_seen_actions.setdefault(sync_key, set()).clear()
            return

        # 未推进：行动结果简短卡（roll + 等待提示 + pending）
        text = self._format_action_result(result, language)
        lines: list = []
        if roll and roll.get("value") is not None:
            lines.append(f"🎲 {str(roll.get('dice_system', '')).upper()} = {roll.get('value')}")
        lines.extend(format_check_result(check, language) for check in checks if isinstance(check, dict))
        if narration:
            lines.extend(narration.splitlines()[:8])
        pending_luck = result.get("pending_luck_decisions") if isinstance(result.get("pending_luck_decisions"), list) else []
        if pending_luck:
            lines.extend(luck_prompt_lines(pending_luck, language, command_prefix="@我"))
            seen_luck = self._web_sync_seen_luck.setdefault(self._web_sync_key(group_id, game_key), set())
            seen_luck.update(str(check.get("check_id") or "") for check in pending_luck if isinstance(check, dict))
        if pending:
            lines.append("")
            lines.append("-- Pending payments --" if bridge_use_english_fallback(language) else "-- 待确认支付 --")
            for p in pending:
                if not isinstance(p, dict):
                    continue
                amount = int(p.get("amount", 0) or 0)
                reason = str(p.get("reason") or ("GM-requested payment" if bridge_use_english_fallback(language) else "GM 建议支付")).strip()
                lines.append(f"{reason}: {amount} gold" if bridge_use_english_fallback(language) else f"{reason}：{amount} 金币")
            lines.append("Send @me pay to review and confirm/reject." if bridge_use_english_fallback(language) else "发 @我 支付 查看并确认/拒绝")
        await self._send_group_card(
            group_id,
            title="Action result" if bridge_use_english_fallback(language) else "行动结果",
            subtitle=str(result.get("phase") or "done"),
            lines=lines or [text],
            fallback=text,
        )

    async def _send_round_summary_card(
        self,
        group_id: str,
        round_number: int,
        gm_response: str,
        state_changes,
        *,
        roll: dict | None = None,
        check_results: list[dict[str, Any]] | None = None,
        pending_payments=None,
        quick_actions: list[str] | None = None,
    ) -> None:
        """推进后合并卡：GM 叙事正文 + 状态变动 + 可选行动（一张图，不分发多张）。"""
        language = self._group_language(self.store.group(group_id))
        lines: list[str] = []
        if roll and roll.get("value") is not None:
            ds = str(roll.get("dice_system") or "").upper()
            lines.append(f"🎲 {ds} = {roll.get('value')}")
        if check_results:
            lines.extend(format_check_result(check, language) for check in check_results if isinstance(check, dict))
        gm_response = str(gm_response or "").strip()
        if gm_response:
            paras = [p.strip() for p in re.split(r"\n\s*\n", gm_response) if p.strip()]
            if not paras:
                paras = [p.strip() for p in gm_response.splitlines() if p.strip()]
            for i, p in enumerate(paras):
                if lines:
                    lines.append("")
                lines.append(p)
        if isinstance(state_changes, list) and state_changes:
            new_state_lines = [
                str(s) for s in state_changes
                if not self._text_contains_summary_line(gm_response, str(s))
            ]
            if new_state_lines:
                if lines:
                    lines.append("")
                lines.extend(new_state_lines)
        if pending_payments:
            if lines:
                lines.append("")
            lines.append("-- Pending payments --" if bridge_use_english_fallback(language) else "-- 待确认支付 --")
            for p in pending_payments:
                if not isinstance(p, dict):
                    continue
                amount = int(p.get("amount", 0) or 0)
                reason = str(p.get("reason") or ("GM-requested payment" if bridge_use_english_fallback(language) else "GM 建议支付")).strip()
                lines.append(f"{reason}: {amount} gold" if bridge_use_english_fallback(language) else f"{reason}：{amount} 金币")
            lines.append("Send @me pay to review and confirm/reject." if bridge_use_english_fallback(language) else "发 @我 支付 查看并确认/拒绝")
        # 可选行动两列（最下面，footer 前）：一行两个选项
        hint_pairs: list[tuple[str, str]] = []
        if isinstance(quick_actions, list) and quick_actions:
            items = [str(qa).strip() for qa in quick_actions[:4] if str(qa).strip()]
            for i in range(0, len(items), 2):
                left = items[i]
                right = items[i + 1] if i + 1 < len(items) else ""
                hint_pairs.append((left, right))
        if not lines and not hint_pairs:
            return
        subtitle = (f"Round {round_number}" if bridge_use_english_fallback(language) else f"第 {round_number} 轮") if round_number else ""
        fallback_lines = [ln if isinstance(ln, str) else ln[0] for ln in lines if ln]
        fallback_lines.extend(f"{l}　{r}".strip() for l, r in hint_pairs if (l or r))
        await self._send_group_card(
            group_id,
            title="GM narration" if bridge_use_english_fallback(language) else "GM 叙事",
            subtitle=subtitle,
            lines=lines,
            fallback="\n".join(fallback_lines),
            hint=hint_pairs or None,
        )

    async def _join_link(self, game_key: str, user: str = "") -> str:
        builder = getattr(self.api, "build_join_link", None)
        if not builder:
            return ""
        try:
            return await builder(game_key, user)
        except Exception:
            self.logger.warning("生成网页入口失败", exc_info=True)
            return ""

    def _link_reminders_enabled(self) -> bool:
        return bool(getattr(self.config, "link_reminder_enabled", True))

    def _ai_character_creation_enabled(self) -> bool:
        return bool(getattr(self.config, "ai_character_creation_enabled", True))

    def _link_text(self, label: str, link: str, language: str = "zh-CN") -> str:
        if not self._link_reminders_enabled() or not link:
            return ""
        return f"{label}: {link}" if bridge_use_english_fallback(language) else f"{label}：{link}"

    def _link_suffix(self, label: str, link: str, language: str = "zh-CN") -> str:
        text = self._link_text(label, link, language)
        return f"\n{text}" if text else ""

    @staticmethod
    def _group_language(group: dict[str, Any] | None) -> str:
        return bridge_language((group or {}).get("language"))

    def _private_language(self, platform_user_id: str) -> str:
        bindings = self.store.bindings_for_platform(platform_user_id)
        if len(bindings) == 1:
            return self._group_language(self.store.group(bindings[0][0]))
        return "zh-CN"

    async def _remember_command_signature(self, message_type: str, group_id: str,
                                          platform_user_id: str, text: str) -> bool:
        window = float(getattr(self.config, "command_dedup_window_sec", 0) or 0) if self.config else 0
        normalized_text = re.sub(r"\s+", " ", text or "").strip()
        scope = group_id if message_type == "group" else f"private:{platform_user_id}"
        signature = f"{message_type}:{scope}:{platform_user_id}:{normalized_text}"
        return await self.store.remember_command(signature, window)
