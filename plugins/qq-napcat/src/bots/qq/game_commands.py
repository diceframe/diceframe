"""Game command executors for QQ bot adapters."""

from __future__ import annotations

from typing import Any

from src.bots.bridge_core.errors import DiceFrameHTTPError
from src.bots.bridge_core.language import bridge_is_english, bridge_text
from src.bots.bridge_core.presenters import (
    format_manual_roll_resolution,
    format_quick_roll_result,
    format_table_speech_line,
)
from src.bots.bridge_core.roll_selection import RollSelectionRegistry, actionable_visible_rolls
from src.localization.messages import t


class QQGameCommandsMixin:
    async def _send_status(self, group_id: str, platform_user_id: str, game_key: str, actor: str) -> None:
        language = self._group_language(self.store.group(group_id))
        english = bridge_is_english(language)
        data = await self.api.characters(game_key, actor)
        player = next((item for item in data.get("players", []) if item.get("user_id") == actor), None)
        if not player:
            await self._send_group_text(group_id, bridge_text(language, "未找到当前角色。", "Current character not found."))
            return
        sheet = player.get("character_sheet", {})
        items = [item.get("name", "") if isinstance(item, dict) else str(item) for item in sheet.get("inventory", [])]
        key_items = [item.get("name", "") if isinstance(item, dict) else str(item) for item in sheet.get("key_items", [])]
        resources = sheet.get("resources", {}) if isinstance(sheet.get("resources"), dict) else {}
        resource_lines: list[str] = []
        for key, value in resources.items():
            if isinstance(value, dict):
                resource_lines.append(f"{value.get('label') or key} {value.get('current', 0)}/{value.get('max', 0)}")
        # 属性（带规则 display_name）
        attrs = sheet.get("attributes", {}) if isinstance(sheet.get("attributes"), dict) else {}
        rule_attrs = data.get("rule_attrs") if isinstance(data.get("rule_attrs"), list) else []
        attr_lines: list[str] = []
        seen: set[str] = set()
        for attr in rule_attrs:
            if not isinstance(attr, dict):
                continue
            key = str(attr.get("key") or "")
            if not key:
                continue
            seen.add(key)
            name = str(attr.get("display_name") or attr.get("name") or key)
            attr_lines.append(f"{name} {attrs.get(key, 0)}")
        for key, value in attrs.items():
            if key in seen:
                continue
            attr_lines.append(f"{key} {value}")
        # 技能
        skills = sheet.get("skills", []) if isinstance(sheet.get("skills"), list) else []
        skill_lines: list[str] = []
        for s in skills:
            if isinstance(s, dict):
                name = str(s.get("name") or "").strip()
                if not name:
                    continue
                skill_lines.append(f"{name} {s.get('value', '')}")
            elif isinstance(s, str) and s.strip():
                skill_lines.append(s.strip())
        # 任务（game 级，需额外调 game_detail 拿 plot_tracker）
        quest_lines: list[str] = []
        try:
            detail = await self.api.game_detail(game_key, actor)
            quests = (detail.get("plot_tracker") or {}).get("quests") or {}
            if isinstance(quests, dict):
                active = [q for q in quests.values() if isinstance(q, dict) and q.get("status") == "active"]
                completed = sorted(
                    [q for q in quests.values() if isinstance(q, dict) and q.get("status") == "completed"],
                    key=lambda q: q.get("round_updated", 0), reverse=True,
                )[:5]
                for q in active:
                    title = str(q.get("title") or "").strip()
                    if not title:
                        continue
                    progress = str(q.get("progress") or "").strip()
                    quest_lines.append(
                        (f"[Active] {title}" + (f" ({progress})" if progress else ""))
                        if english else
                        (f"[进行] {title}" + (f"（{progress}）" if progress else ""))
                    )
                for q in completed:
                    title = str(q.get("title") or "").strip()
                    if title:
                        quest_lines.append(f"[Done] {title}" if english else f"[完成] {title}")
        except Exception:
            self.logger.warning("状态卡拉取任务列表失败", exc_info=True)
        lines: list[str] = [
            (
                f"HP {sheet.get('hp', 0)}/{sheet.get('max_hp', 0)}  Gold {sheet.get('gold', 0)}"
                if english else
                f"HP {sheet.get('hp', 0)}/{sheet.get('max_hp', 0)}  金币 {sheet.get('gold', 0)}"
            ),
        ]
        lines.extend(resource_lines[:4])
        if attr_lines:
            lines.append("")
            lines.append("-- Attributes --" if english else "-- 属性 --")
            lines.extend(attr_lines)
        if skill_lines:
            lines.append("")
            lines.append("-- Skills --" if english else "-- 技能 --")
            lines.extend(skill_lines[:12])
        if quest_lines:
            lines.append("")
            lines.append("-- Quests --" if english else "-- 任务 --")
            lines.extend(quest_lines[:12])
        lines.append("")
        separator = ", " if english else "、"
        lines.append(f"Inventory: {separator.join(items[:8]) or 'None'}" if english else f"背包：{separator.join(items[:8]) or '无'}")
        lines.append(f"Key items: {separator.join(key_items[:6]) or 'None'}" if english else f"关键物品：{separator.join(key_items[:6]) or '无'}")
        await self._send_group_card(
            group_id,
            title=str(player.get("character_name") or actor),
            subtitle="Character status" if english else "角色状态",
            lines=lines,
            fallback=(
                f"{player.get('character_name') or actor}  HP {sheet.get('hp', 0)}/{sheet.get('max_hp', 0)}  "
                + (
                    f"Gold {sheet.get('gold', 0)}  Inventory: {', '.join(items) or 'None'}"
                    if english else
                    f"金币 {sheet.get('gold', 0)}  背包：{'、'.join(items) or '无'}"
                )
            ),
        )

    async def _send_attributes_card(self, group_id: str, game_key: str, actor: str) -> None:
        language = self._group_language(self.store.group(group_id))
        english = bridge_is_english(language)
        data = await self.api.characters(game_key, actor)
        player = next((item for item in data.get("players", []) if item.get("user_id") == actor), None)
        if not player:
            await self._send_group_text(group_id, bridge_text(language, "未找到当前角色。", "Current character not found."))
            return
        sheet = player.get("character_sheet", {})
        attrs = sheet.get("attributes", {}) if isinstance(sheet.get("attributes"), dict) else {}
        pool = int(sheet.get("level_up_points", 0) or 0)
        rule_attrs = data.get("rule_attrs") if isinstance(data.get("rule_attrs"), list) else []
        lines: list[str] = []
        seen: set[str] = set()
        for attr in rule_attrs:
            if not isinstance(attr, dict):
                continue
            key = str(attr.get("key") or "")
            if not key:
                continue
            seen.add(key)
            name = str(attr.get("display_name") or attr.get("name") or key)
            lines.append(f"{name} {attrs.get(key, 0)}")
        for key, value in attrs.items():
            if key in seen:
                continue
            lines.append(f"{key} {value}")
        lines.append("")
        lines.append(f"Points available: {pool}" if english else f"可分配点数：{pool}")
        if pool > 0:
            lines.append("Send: @me add Attribute Amount" if english else "发送：@我 加 属性名 数值")
        else:
            lines.append("No points available (gain them by leveling up)" if english else "暂无可分配点数（升级获得）")
        await self._send_group_card(
            group_id,
            title=str(player.get("character_name") or actor),
            subtitle="Attributes · Spend points" if english else "属性 · 加点",
            lines=lines,
            fallback=("  ".join(ln for ln in lines if ln) or f"{player.get('character_name') or actor} 属性"),
        )

    async def _allocate_attribute(self, group_id: str, game_key: str, actor: str, attr_name: str, delta: int) -> None:
        language = self._group_language(self.store.group(group_id))
        english = bridge_is_english(language)
        data = await self.api.characters(game_key, actor)
        player = next((item for item in data.get("players", []) if item.get("user_id") == actor), None)
        if not player:
            await self._send_group_text(group_id, bridge_text(language, "未找到当前角色。", "Current character not found."))
            return
        sheet = player.get("character_sheet", {})
        attrs = sheet.get("attributes", {}) if isinstance(sheet.get("attributes"), dict) else {}
        pool = int(sheet.get("level_up_points", 0) or 0)
        rule_attrs = data.get("rule_attrs") if isinstance(data.get("rule_attrs"), list) else []
        target_key = ""
        target_name = ""
        for attr in rule_attrs:
            if not isinstance(attr, dict):
                continue
            key = str(attr.get("key") or "")
            display = str(attr.get("display_name") or "")
            name = str(attr.get("name") or "")
            if attr_name == key or attr_name == display or attr_name == name or (display and display.startswith(attr_name)):
                target_key = key
                target_name = display or name or key
                break
        if not target_key and attr_name in attrs:
            target_key = attr_name
            target_name = attr_name
        if not target_key:
            await self._send_group_text(group_id, f'Attribute “{attr_name}” not found. Send @me attributes to view choices.' if english else f"未找到属性“{attr_name}”，发送 @我 加点 查看可加属性。")
            return
        if delta <= 0:
            await self._send_group_text(group_id, "The amount must be greater than 0." if english else "加点数值必须大于 0。")
            return
        if delta > pool:
            await self._send_group_text(group_id, f"Not enough points: {pool} remaining, requested {delta}." if english else f"点数不足：剩余 {pool} 点，尝试加 {delta} 点。")
            return
        old_val = int(attrs.get(target_key, 0) or 0)
        new_val = old_val + delta
        result = await self.api.update_character(game_key, actor, {"attributes": {target_key: new_val}})
        if not result.get("ok"):
            await self._send_group_text(group_id, f"Could not spend points: {result.get('error') or 'Unknown error'}" if english else f"加点失败：{result.get('error') or '未知错误'}")
            return
        remaining = pool - delta
        await self._send_group_card(
            group_id,
            title=str(player.get("character_name") or actor),
            subtitle="Points applied" if english else "加点成功",
            lines=[
                f"{target_name} {old_val} -> {new_val}",
                f"Remaining: {remaining}" if english else f"剩余可分配：{remaining}",
            ],
            fallback=(f"{target_name} {old_val}->{new_val}, {remaining} remaining" if english else f"{target_name} {old_val}->{new_val}，剩余 {remaining} 点"),
        )

    async def _send_recap_group(self, group_id: str, group: dict[str, Any]) -> None:
        language = self._group_language(group)
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        if not game_key or not gm_uid:
            await self._send_group_text(group_id, bridge_text(language, "当前群还没有可读取的前情。", "This chat has no recap available yet."))
            return
        detail = await self.api.game_detail(game_key, gm_uid)
        await self._send_group_text(group_id, self._recap_text(detail, language))

    async def _send_recap_private(self, platform_user_id: str, game_key: str, actor: str) -> None:
        language = self._private_language(platform_user_id)
        detail = await self.api.game_detail(game_key, actor)
        await self._send_private_text(platform_user_id, self._recap_text(detail, language))

    async def _send_map_group(self, group_id: str, group: dict[str, Any]) -> None:
        language = self._group_language(group)
        english = bridge_is_english(language)
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        if not game_key:
            await self._send_group_text(group_id, bridge_text(language, "当前群还没有绑定游戏，暂时没有地图。", "This chat is not bound to a game, so no map is available."))
            return
        data = await self.api.map(game_key, gm_uid)
        lines = self._map_lines(data, language)
        await self._send_group_card(
            group_id,
            title="Scene map" if english else "场景地图",
            subtitle=str(data.get("current_scene") or ("Location overview" if english else "地点概览")),
            lines=lines,
            fallback=self._map_text(lines, language),
        )

    async def _set_away_group(self, group_id: str, platform_user_id: str, group: dict[str, Any],
                              text: str, *, away: bool, actor_uid: str = "") -> None:
        language = self._group_language(group)
        english = bridge_is_english(language)
        game_key = str(group.get("game_key") or "")
        if not game_key:
            await self._send_group_text(group_id, bridge_text(language, "当前群聊还没有绑定游戏。", "This chat is not bound to a game."))
            return
        player = self.store.player(group_id, platform_user_id)
        actor_uid = actor_uid or str((player or {}).get("user_id") or "")
        target_uid, target_name = await self._away_target(group_id, group, text, actor_uid)
        if not target_uid:
            await self._send_group_text(group_id, "Could not find that character. Use @me away for yourself; the GM can use @me away Character Name." if english else "没有找到要切换状态的角色。自己暂离可发 @我 暂离；GM 可发 @我 暂离 角色名。")
            return
        if target_uid != actor_uid and not self._can_advance(platform_user_id, group):
            await self._send_group_text(group_id, f"@{platform_user_id} you can only change your own away status; the GM or an authorized user can name another character." if english else f"@{platform_user_id} 只能切换自己的暂离状态；GM 或授权账号可指定角色。")
            return
        api_actor = actor_uid if target_uid == actor_uid else str(group.get("gm_uid") or actor_uid)
        result = await self.api.set_player_away(game_key, api_actor, target_uid, away=away)
        if not result.get("ok"):
            await self._send_group_text(group_id, str(result.get("error") or ("Could not change away status." if english else "暂离状态切换失败。")))
            return
        name = str(result.get("character_name") or target_name or target_uid)
        if away:
            await self._send_group_text(group_id, f"{name} is away: they will not block the round and will follow the party without making major decisions." if english else f"{name} 已暂离：暂时不阻塞回合，剧情中默认跟随队伍，不主动做重大决定。")
        else:
            await self._send_group_text(group_id, f"{name} is back and will participate in upcoming rounds." if english else f"{name} 已回来：之后会重新参与待行动列表。")

    async def _away_target(self, group_id: str, group: dict[str, Any], text: str, actor_uid: str) -> tuple[str, str]:
        query = self._away_target_query(text)
        if not query:
            if actor_uid:
                name = self._roster_name_by_uid(group, actor_uid)
                return actor_uid, name
            return "", ""
        matches = self._match_roster_character(group.get("roster", []), query)
        if len(matches) != 1:
            group = await self._refresh_group_roster(group_id, group)
            matches = self._match_roster_character(group.get("roster", []), query)
        if len(matches) == 1:
            return str(matches[0].get("user_id") or ""), str(matches[0].get("character_name") or "")
        return "", ""

    async def _advance_group(self, group_id: str, platform_user_id: str, group: dict[str, Any], text: str) -> None:
        language = self._group_language(group)
        english = bridge_is_english(language)
        if not self._can_advance(platform_user_id, group):
            await self._send_group_text(group_id, f"@{platform_user_id} only the GM or an authorized user can advance the game." if english else f"@{platform_user_id} 只有本局 GM 或设置里授权的账号可以推进。")
            return
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        if not game_key or not gm_uid:
            await self._send_group_text(group_id, bridge_text(language, "当前群聊还没有绑定可推进的游戏。", "This chat has no bound game to advance."))
            return
        await self._send_group_text(group_id, bridge_text(language, "收到推进指令，GM 正在思考中，生成下一段剧情…", "Advance received. The GM is preparing the next part of the story…"))
        result = await self.api.advance(game_key, gm_uid, force=self._advance_force(text))
        gm_response = str(result.get("narration") or "")
        state_changes: list = []
        round_number = 0
        quick_actions: list[str] | None = None
        try:
            detail = await self.api.game_detail(game_key, gm_uid)
            round_number = int(detail.get("round_number") or 0)
            quick_actions = detail.get("quick_actions")
            recap = detail.get("recap") or {}
            rounds = recap.get("recent_rounds") or []
            if rounds and isinstance(rounds[-1], dict):
                latest = rounds[-1]
                gm_response = str(latest.get("gm_response") or gm_response).strip()
                sc = latest.get("state_changes")
                if isinstance(sc, list):
                    state_changes = sc
            if round_number:
                sync_key = self._web_sync_key(group_id, game_key)
                self._web_sync_last_round[sync_key] = round_number
                self._web_sync_seen_actions.setdefault(sync_key, set()).clear()
        except Exception:
            self.logger.warning("推进后拉取回合详情失败，回退用 advance 返回", exc_info=True)
        await self._send_round_summary_card(
            group_id,
            round_number,
            gm_response,
            state_changes,
            roll=result.get("roll"),
            pending_payments=result.get("economy_proposals") if isinstance(result.get("economy_proposals"), list) else result.get("pending_payments"),
            quick_actions=quick_actions,
        )

    def _can_advance(self, platform_user_id: str, group: dict[str, Any]) -> bool:
        user = str(platform_user_id or "").strip()
        if user and user == str(group.get("gm_platform_id") or "").strip():
            return True
        configured = getattr(self.config, "advance_allowed_users", ()) if self.config else ()
        return user in {str(item).strip() for item in configured if str(item).strip()}

    async def _send_private_log_group(self, group_id: str, platform_user_id: str, game_key: str, actor: str) -> None:
        language = self._group_language(self.store.group(group_id))
        try:
            sent = await self._send_private_log_private(platform_user_id, game_key, actor, announce=False)
        except Exception:
            self.logger.warning("QQ 私聊角色感知失败", exc_info=True)
            sent = False
        await self._send_group_text(
            group_id,
            (
                "I sent your latest private character information by direct message."
                if sent else
                "I could not send a direct message. Please check your privacy settings."
            ) if bridge_is_english(language) else (
                "已私聊你最近的角色感知。" if sent else "暂时无法私聊你，请检查是否允许接收临时会话。"
            ),
        )

    async def _send_private_log_private(self, platform_user_id: str, game_key: str, actor: str,
                                        announce: bool = True) -> bool:
        language = self._private_language(platform_user_id)
        english = bridge_is_english(language)
        data = await self.api.private_log(game_key, actor)
        messages = data.get("messages") if isinstance(data.get("messages"), list) else []
        recent = messages[-6:]
        if recent:
            lines = [
                (f"R{item.get('round', '?')}: " if english else f"R{item.get('round', '?')}：") + str(item.get("text") or "").strip()
                for item in recent
                if str(item.get("text") or "").strip()
            ]
        else:
            lines = ["No private character information yet." if english else "暂无专属于你的角色感知。"]
        await self._send_private_card(
            platform_user_id,
            title="Private character information" if english else "角色感知",
            subtitle="Visible only to you" if english else "仅你可见",
            lines=lines,
            fallback=("Private character information:\n" + "\n".join("  " + line for line in lines)) if english else ("角色感知：\n" + "\n".join("　　" + line for line in lines)),
        )
        return True

    async def _send_payment_list_group(self, group_id: str, platform_user_id: str, game_key: str, actor: str) -> None:
        language = self._group_language(self.store.group(group_id))
        try:
            sent = await self._send_payment_list_private(platform_user_id, game_key, actor, announce=False)
        except Exception:
            self.logger.warning("QQ 私聊支付列表失败", exc_info=True)
            sent = False
        await self._send_group_text(
            group_id,
            (
                "I sent your pending payments by direct message."
                if sent else
                "I could not send a direct message. Please check your privacy settings."
            ) if bridge_is_english(language) else (
                "已私聊你待处理的支付请求。" if sent else "暂时无法私聊你，请检查是否允许接收临时会话。"
            ),
        )

    async def _send_payment_list_private(self, platform_user_id: str, game_key: str, actor: str,
                                         announce: bool = True) -> bool:
        language = self._private_language(platform_user_id)
        english = bridge_is_english(language)
        payments = await self._pending_payments(game_key, actor)
        if not payments:
            await self._send_private_text(platform_user_id, "You have no pending payment requests." if english else "当前没有待你确认的支付请求。")
            return True
        lines = [self._payment_line(item, idx, language) for idx, item in enumerate(payments, 1)]
        lines.append("Confirm: confirm pay or confirm pay 2" if english else "确认：确认支付 或 确认支付 2")
        lines.append("Reject: reject pay or reject pay 2" if english else "拒绝：拒绝支付 或 拒绝支付 2")
        await self._send_private_card(
            platform_user_id,
            title="Pending payments" if english else "待确认支付",
            subtitle="Only your character" if english else "仅处理你的角色",
            lines=lines,
            fallback=("Pending payments:\n" + "\n".join("  " + line for line in lines)) if english else ("待确认支付：\n" + "\n".join("　　" + line for line in lines)),
        )
        return True

    async def _resolve_payment_group(self, group_id: str, platform_user_id: str, game_key: str,
                                     actor: str, accepted: bool, text: str) -> None:
        language = self._group_language(self.store.group(group_id))
        message = await self._resolve_payment(game_key, actor, accepted, text, language)
        await self._send_group_text(group_id, f"@{platform_user_id} {message}")

    async def _resolve_payment_private(self, platform_user_id: str, game_key: str,
                                       actor: str, accepted: bool, text: str) -> None:
        language = self._private_language(platform_user_id)
        message = await self._resolve_payment(game_key, actor, accepted, text, language)
        await self._send_private_text(platform_user_id, message)

    async def _resolve_payment(self, game_key: str, actor: str, accepted: bool, text: str, language: str = "zh-CN") -> str:
        english = bridge_is_english(language)
        payments = await self._pending_payments(game_key, actor)
        if not payments:
            return "You have no pending payment requests." if english else "当前没有待你确认的支付请求。"
        reference = self._payment_index(text)
        payment = next(
            (item for item in payments if int(item.get("sequence", 0) or 0) == reference),
            None,
        )
        if payment is None and 1 <= reference <= len(payments):
            payment = payments[reference - 1]
        if payment is None:
            return f"There is no pending payment #{reference}; send “pay” to view the list." if english else f"没有编号 #{reference} 的待支付；发送“支付”查看列表。"
        result = await self.api.resolve_payment(game_key, actor, str(payment.get("id") or ""), accepted)
        if result.get("ok") is False:
            return str(result.get("error") or ("Payment failed" if english else "支付处理失败"))
        amount = int(payment.get("amount", 0) or 0)
        is_reward = str(payment.get("kind") or "") == "reward"
        if english:
            return f"{'Reward' if is_reward else 'Payment'} of {amount} gold {'confirmed' if accepted else 'rejected'}."
        return f"已{'确认' if accepted else '拒绝'}{'奖励' if is_reward else '支付'} {amount} 金币。"

    async def _pending_payments(self, game_key: str, actor: str) -> list[dict[str, Any]]:
        detail = await self.api.game_detail(game_key, actor)
        canonical = detail.get("economy_proposals")
        if isinstance(canonical, list):
            payments = canonical
        else:
            legacy = detail.get("pending_payments")
            payments = legacy if isinstance(legacy, list) else []
        gm_uid = str(detail.get("gm_uid") or "")
        return [
            item for item in payments
            if isinstance(item, dict)
            and str(item.get("status", "pending")) == "pending"
            and (
                (gm_uid and actor == gm_uid)
                or str(item.get("payer_uid") or item.get("uid") or "") == actor
                or str(item.get("recipient_uid") or "") == actor
            )
        ]

    async def _set_hosting_group(
        self,
        group_id: str,
        platform_user_id: str,
        group: dict[str, Any],
        text: str,
        *,
        host: bool,
    ) -> None:
        language = self._group_language(group)
        query = self._hosting_target_query(text)
        if not query:
            await self._send_group_text(
                group_id,
                bridge_text(language, "请在指令后写上角色名，例如「@我 托管 阿岚」。", "Add the character name, for example “@me host Erin”."),
            )
            return
        if not self._can_advance(platform_user_id, group):
            await self._send_group_text(group_id, t("bots.bridge_core.service.gm_only", language))
            return
        group = await self._refresh_group_roster(group_id, group)
        matches = self._match_roster_character(group.get("roster", []), query)
        if len(matches) != 1:
            await self._send_group_text(
                group_id,
                bridge_text(
                    language,
                    "没有唯一匹配到「{query}」的角色。可用：{names}",
                    "No single character matched “{query}”. Available: {names}",
                    query=query,
                    names=self._roster_names(group, language),
                ),
            )
            return
        target_uid = str(matches[0].get("user_id") or "")
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        try:
            result = await self.api.set_player_control(
                game_key, gm_uid, target_uid, mode="ai" if host else "human",
            )
        except DiceFrameHTTPError as exc:
            if getattr(exc, "status", 0) == 409:
                await self._send_group_text(group_id, t("bots.bridge_core.service.hosting_busy", language))
                return
            raise
        name = str(result.get("character_name") or matches[0].get("character_name") or target_uid)
        await self._send_group_text(
            group_id,
            bridge_text(
                language,
                "{name} 现在{state}。",
                "{name} is now {state}.",
                name=name,
                state=(
                    ("hosted by the AI" if host else "played by its player again")
                    if bridge_is_english(language)
                    else ("由 AI 托管" if host else "已交回真人")
                ),
            ),
        )

    def _roll_selection_registry(self) -> RollSelectionRegistry:
        registry = getattr(self, "_roll_selections", None)
        if not isinstance(registry, RollSelectionRegistry):
            registry = RollSelectionRegistry()
            self._roll_selections = registry
        return registry

    def _private_viewer_is_gm(self, platform_user_id: str, game_key: str, actor: str) -> bool:
        if not actor:
            return False
        for group_id, binding in self.store.bindings_for_platform(platform_user_id):
            if str(binding.get("game_key") or "") != game_key:
                continue
            group = self.store.group(group_id) or {}
            if str(group.get("gm_uid") or "") == actor:
                return True
        return False

    async def _bare_roll_group(self, group_id: str, game_key: str, actor: str) -> None:
        group = self.store.group(group_id) or {}
        language = self._group_language(group)
        if callable(getattr(self.api, "roll_requests", None)):
            listing = await self.api.roll_requests(game_key, actor)
            if actionable_visible_rolls(listing, actor, is_private_channel=False):
                await self._resolve_roll_request_group(group_id, game_key, actor, 0, prefetched=listing)
                return
        english = bridge_is_english(language)
        notice = bridge_text(
            language,
            "不需要手动确认掷骰：请直接描述行动。全员提交后，或 GM 手动推进时，系统会判断检定并只掷一次。",
            "Manual roll confirmation is not required. Describe your action; after every active player submits, or when the GM advances, the server adjudicates and rolls once.",
        )
        hint = t(
            "bots.bridge_core.service.quick_roll_hint",
            language,
            example="@me .r 1d20" if english else "@我 .r 1d20",
            checks_cmd="@me checks" if english else "@我 待掷骰",
        )
        await self._send_group_text(group_id, f"{notice}\n{hint}")

    async def _bare_roll_private(self, platform_user_id: str, game_key: str, actor: str) -> None:
        language = self._private_language(platform_user_id)
        if callable(getattr(self.api, "roll_requests", None)):
            listing = await self.api.roll_requests(game_key, actor)
            if actionable_visible_rolls(
                listing,
                actor,
                is_private_channel=True,
                viewer_is_gm=self._private_viewer_is_gm(platform_user_id, game_key, actor),
            ):
                await self._resolve_roll_request_private(platform_user_id, game_key, actor, 0, prefetched=listing)
                return
        english = bridge_is_english(language)
        notice = bridge_text(
            language,
            "不需要手动确认掷骰。请在群里直接描述行动；全员提交后，或 GM 手动推进时，系统会判断检定并只掷一次。",
            "Manual roll confirmation is not required. Describe the action in the group; after every active player submits, or when the GM advances, the server adjudicates and rolls once.",
        )
        hint = t(
            "bots.bridge_core.service.quick_roll_hint",
            language,
            example=".r 1d20",
            checks_cmd="checks" if english else "待掷骰",
        )
        await self._send_private_text(platform_user_id, f"{notice}\n{hint}")

    async def _quick_roll_group(self, group_id: str, game_key: str, actor: str, formula: str, label: str) -> None:
        group = self.store.group(group_id) or {}
        language = self._group_language(group)
        quick_fn = getattr(self.api, "quick_roll", None)
        if not callable(quick_fn):
            await self._send_group_text(group_id, t("bots.bridge_core.service.quick_roll_unsupported", language))
            return
        try:
            payload = await quick_fn(game_key, actor, formula, label=label)
        except DiceFrameHTTPError as exc:
            if exc.status == 400:
                example = "@me .r 1d20+2" if bridge_is_english(language) else "@我 .r 1d20+2"
                await self._send_group_text(
                    group_id,
                    t("bots.bridge_core.service.quick_roll_invalid", language, formula=formula, example=example),
                )
                return
            raise
        actor_name = self._roster_name_by_uid(group, actor)
        await self._send_group_text(group_id, format_quick_roll_result(payload, language, actor_name=actor_name))

    async def _quick_roll_private(self, platform_user_id: str, game_key: str, actor: str, formula: str, label: str) -> None:
        language = self._private_language(platform_user_id)
        quick_fn = getattr(self.api, "quick_roll", None)
        if not callable(quick_fn):
            await self._send_private_text(platform_user_id, t("bots.bridge_core.service.quick_roll_unsupported", language))
            return
        try:
            payload = await quick_fn(game_key, actor, formula, label=label, visibility="private")
        except DiceFrameHTTPError as exc:
            if exc.status == 400:
                await self._send_private_text(
                    platform_user_id,
                    t("bots.bridge_core.service.quick_roll_invalid", language, formula=formula, example=".r 1d20+2"),
                )
                return
            raise
        await self._send_private_text(platform_user_id, format_quick_roll_result(payload, language))

    async def _send_roll_requests_group(self, group_id: str, game_key: str, actor: str) -> None:
        language = self._group_language(self.store.group(group_id))
        list_fn = getattr(self.api, "roll_requests", None)
        if not callable(list_fn):
            await self._send_group_text(group_id, t("bots.bridge_core.service.roll_resolve_unsupported", language))
            return
        listing = await list_fn(game_key, actor)
        english = bridge_is_english(language)
        text = self._roll_selection_registry().format_list(
            scope_key=f"group:{group_id}",
            game_key=game_key,
            actor_uid=actor,
            listing=listing,
            is_private_channel=False,
            language=language,
            rollcheck_cmd="@me rollcheck" if english else "@我 投检定",
        )
        await self._send_group_text(group_id, text)

    async def _send_roll_requests_private(self, platform_user_id: str, game_key: str, actor: str) -> None:
        language = self._private_language(platform_user_id)
        list_fn = getattr(self.api, "roll_requests", None)
        if not callable(list_fn):
            await self._send_private_text(platform_user_id, t("bots.bridge_core.service.roll_resolve_unsupported", language))
            return
        listing = await list_fn(game_key, actor)
        english = bridge_is_english(language)
        text = self._roll_selection_registry().format_list(
            scope_key=f"private:{platform_user_id}",
            game_key=game_key,
            actor_uid=actor,
            listing=listing,
            is_private_channel=True,
            viewer_is_gm=self._private_viewer_is_gm(platform_user_id, game_key, actor),
            language=language,
            rollcheck_cmd="rollcheck" if english else "投检定",
        )
        await self._send_private_text(platform_user_id, text)

    async def _resolve_roll_request_group(
        self,
        group_id: str,
        game_key: str,
        actor: str,
        index: int,
        *,
        prefetched: dict[str, Any] | None = None,
    ) -> None:
        group = self.store.group(group_id) or {}
        language = self._group_language(group)
        english = bridge_is_english(language)
        message = await self._resolve_roll_request_text(
            game_key,
            actor,
            index,
            scope_key=f"group:{group_id}",
            is_private_channel=False,
            viewer_is_gm=False,
            language=language,
            actor_name=self._roster_name_by_uid(group, actor),
            list_cmd="@me checks" if english else "@我 待掷骰",
            rollcheck_cmd="@me rollcheck" if english else "@我 投检定",
            prefetched=prefetched,
        )
        await self._send_group_text(group_id, message)

    async def _resolve_roll_request_private(
        self,
        platform_user_id: str,
        game_key: str,
        actor: str,
        index: int,
        *,
        prefetched: dict[str, Any] | None = None,
    ) -> None:
        language = self._private_language(platform_user_id)
        english = bridge_is_english(language)
        message = await self._resolve_roll_request_text(
            game_key,
            actor,
            index,
            scope_key=f"private:{platform_user_id}",
            is_private_channel=True,
            viewer_is_gm=self._private_viewer_is_gm(platform_user_id, game_key, actor),
            language=language,
            actor_name="",
            list_cmd="checks" if english else "待掷骰",
            rollcheck_cmd="rollcheck" if english else "投检定",
            prefetched=prefetched,
        )
        await self._send_private_text(platform_user_id, message)

    async def _resolve_roll_request_text(
        self,
        game_key: str,
        actor: str,
        index: int,
        *,
        scope_key: str,
        is_private_channel: bool,
        viewer_is_gm: bool,
        language: str,
        actor_name: str,
        list_cmd: str,
        rollcheck_cmd: str,
        prefetched: dict[str, Any] | None = None,
    ) -> str:
        list_fn = getattr(self.api, "roll_requests", None)
        resolve_fn = getattr(self.api, "resolve_roll_request", None)
        if not callable(list_fn) or not callable(resolve_fn):
            return t("bots.bridge_core.service.roll_resolve_unsupported", language)
        listing = prefetched if isinstance(prefetched, dict) else await list_fn(game_key, actor)
        outcome = self._roll_selection_registry().select_for_resolve(
            scope_key=scope_key,
            game_key=game_key,
            actor_uid=actor,
            listing=listing,
            index=index,
            is_private_channel=is_private_channel,
            viewer_is_gm=viewer_is_gm,
            language=language,
            list_cmd=list_cmd,
            rollcheck_cmd=rollcheck_cmd,
        )
        if outcome.request is None:
            return outcome.error_message
        target_req = outcome.request
        run_id = str(target_req.get("run_id") or listing.get("run_id") or "")
        resolved = await resolve_fn(
            game_key,
            actor,
            str(target_req.get("id") or ""),
            run_id=run_id,
            target_uid=actor,
        )
        req_out = resolved.get("request") if isinstance(resolved.get("request"), dict) else target_req
        result_out = resolved.get("result") if isinstance(resolved.get("result"), dict) else {}
        return format_manual_roll_resolution(req_out, result_out, language, actor_name=actor_name)

    async def _say_group(self, group_id: str, game_key: str, actor: str, spoken_text: str, *, mode: str) -> None:
        group = self.store.group(group_id) or {}
        language = self._group_language(group)
        english = bridge_is_english(language)
        if not spoken_text:
            if mode == "out_of_character":
                await self._send_group_text(
                    group_id,
                    t("bots.bridge_core.service.speech_empty_ooc", language, example="@me ooc ..." if english else "@我 场外 等我两分钟"),
                )
            else:
                await self._send_group_text(
                    group_id,
                    t("bots.bridge_core.service.speech_empty_ic", language, example="@me say ..." if english else "@我 说 大家小心"),
                )
            return
        say_fn = getattr(self.api, "say", None)
        if not callable(say_fn):
            await self._send_group_text(group_id, t("bots.bridge_core.service.speech_unsupported", language))
            return
        result = await say_fn(game_key, actor, spoken_text, mode=mode, audience="table")
        utterance = result.get("utterance") if isinstance(result.get("utterance"), dict) else {
            "actor_name": self._roster_name_by_uid(group, actor),
            "text": spoken_text,
            "mode": mode,
        }
        utterance_id = str(utterance.get("id") or "")
        if utterance_id:
            seen_map = getattr(self, "_web_sync_seen_speech_ids", None)
            if isinstance(seen_map, dict):
                seen_map.setdefault(self._web_sync_key(group_id, game_key), set()).add(utterance_id)
        await self._send_group_text(group_id, format_table_speech_line(utterance, language))

    async def _gm_command_group(
        self,
        group_id: str,
        platform_user_id: str,
        group: dict[str, Any],
        directive: str,
    ) -> None:
        language = self._group_language(group)
        if not self._can_advance(platform_user_id, group):
            await self._send_group_text(group_id, t("bots.bridge_core.service.gm_only", language))
            return
        if not directive:
            example = "@me gm give 5 hp to Erin" if bridge_is_english(language) else "@我 gm 给阿岚加HP5"
            await self._send_group_text(group_id, t("bots.bridge_core.service.gm_command_empty", language, example=example))
            return
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        result = await self.api.gm_command(game_key, gm_uid, directive)
        msg = str(result.get("message") or "").strip() or t("bots.bridge_core.service.gm_command_default_ok", language)
        await self._send_group_text(group_id, t("bots.bridge_core.service.gm_command_done", language, message=msg))

    async def _rollback_group(self, group_id: str, platform_user_id: str, group: dict[str, Any]) -> None:
        language = self._group_language(group)
        if not self._can_advance(platform_user_id, group):
            await self._send_group_text(group_id, t("bots.bridge_core.service.gm_only", language))
            return
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        result = await self.api.rollback_round(game_key, gm_uid)
        msg = str(result.get("message") or "").strip() or t("bots.bridge_core.service.rollback_default_ok", language)
        await self._send_group_text(group_id, t("bots.bridge_core.service.rollback_done", language, message=msg))
