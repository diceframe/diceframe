"""Shared text-command business dispatcher for DiceFrame bridge adapters."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field, replace
from typing import Any

from src.bots.bridge_core.client import DiceFrameClient, build_join_link, request_language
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
    is_private_log,
    is_recap,
    is_return,
    is_roll_request_list,
    is_rollback,
    is_stop_hosting,
    kp_question,
    luck_decision,
    luck_index,
    parse_attribute_allocate,
    parse_gm_command,
    parse_quick_roll,
    parse_roll_resolve,
    parse_table_speech,
    payment_decision,
    payment_index,
)
from src.bots.bridge_core.errors import DiceFrameHTTPError
from src.bots.bridge_core.language import bridge_language, bridge_text, infer_command_language
from src.bots.bridge_core.models import BridgeInput, BridgeResult
from src.bots.bridge_core.presenters import (
    bound_help_text,
    character_creation_lines,
    character_creation_text,
    extra_gameplay_help_line,
    format_action_result,
    format_manual_roll_resolution,
    format_quick_roll_result,
    format_table_speech_line,
    map_lines,
    map_text,
    match_roster_character,
    payment_line,
    recap_text,
    roster_name_by_uid,
    roster_names,
)
from src.bots.bridge_core.roll_selection import RollSelectionRegistry, actionable_visible_rolls
from src.bots.bridge_core.store import JsonBridgeStore
from src.bots.bridge_core.triggers import TriggerConfig, should_trigger, strip_prefix
from src.engine.language import localized_text
from src.localization.messages import t


@dataclass
class BridgeServiceConfig:
    trigger: TriggerConfig = field(default_factory=TriggerConfig)
    command_dedup_window_sec: float = 3
    max_reply_chars: int = 1800
    public_base_url: str = ""
    action_source: str = "bridge"
    command_prefix: str = "跑团"
    advance_allowed_users: set[str] = field(default_factory=set)
    default_language: str = "zh-CN"


class DiceFrameBridgeService:
    def __init__(self, client: DiceFrameClient, store: JsonBridgeStore, config: BridgeServiceConfig | None = None) -> None:
        self.client = client
        self.store = store
        self.config = config or BridgeServiceConfig()
        self._roll_selections = RollSelectionRegistry()

    async def handle(self, message: BridgeInput) -> BridgeResult:
        before = await self._apply_extensions("before_message", {
            "platform": message.platform or "bridge",
            "kind": "command",
            "scope": "stream",
            "stream_id": message.stream_id,
            "user_id": message.platform_user_id,
            "text": message.text,
            "mentioned_bot": message.mentioned_bot,
            "language": message.language,
        })
        if before.get("handled"):
            outputs = before.get("outputs") if isinstance(before.get("outputs"), list) else []
            return BridgeResult(
                handled=True,
                intercept=True,
                replies=self._output_fallback_text(outputs),
                outputs=outputs,
                metadata={"extensions": before.get("applied", [])},
            )
        before_payload = before.get("payload")
        if isinstance(before_payload, dict):
            message = replace(
                message,
                text=str(before_payload.get("text") or message.text),
                language=str(before_payload.get("language") or message.language),
            )
        if not should_trigger(message.text, mentioned_bot=message.mentioned_bot, config=self.config.trigger):
            return BridgeResult(handled=False, intercept=False)

        command_text = strip_prefix(message.text, self.config.trigger.prefixes).strip()
        language = self._language(message, command_text)
        normalized = re.sub(r"\s+", " ", command_text)
        signature = f"{message.stream_id}:{message.platform_user_id}:{normalized}"
        if not await self.store.remember_command(signature, self.config.command_dedup_window_sec):
            return BridgeResult(handled=True, intercept=True)

        try:
            # 这条消息期间发给 DiceFrame 的请求都带上会话语言，服务端的提示随之本地化。
            with request_language(language):
                reply = await self._dispatch(command_text, message)
        except DiceFrameHTTPError as exc:
            reply = bridge_text(language, "DiceFrame 请求失败：{error}", "DiceFrame request failed: {error}", de="DiceFrame-Anfrage fehlgeschlagen: {error}", error=exc)
        except Exception as exc:
            reply = bridge_text(language, "DiceFrame Bridge 处理失败：{error}", "DiceFrame Bridge failed: {error}", de="DiceFrame-Bridge-Verarbeitung fehlgeschlagen: {error}", error=exc)
        payload = {
            "platform": message.platform or "bridge",
            "kind": "text",
            "scope": "stream",
            "stream_id": message.stream_id,
            "user_id": message.platform_user_id,
            "text": reply,
            "language": language,
        }
        after = await self._apply_extensions("after_result", payload)
        payload = after.get("payload") if isinstance(after.get("payload"), dict) else payload
        if after.get("handled"):
            outputs = after.get("outputs") if isinstance(after.get("outputs"), list) else []
            return BridgeResult(
                handled=True,
                intercept=True,
                replies=self._output_fallback_text(outputs),
                outputs=outputs,
                metadata={"extensions": after.get("applied", [])},
            )
        rendered = await self._apply_extensions("render", payload)
        payload = rendered.get("payload") if isinstance(rendered.get("payload"), dict) else payload
        outputs = rendered.get("outputs") if isinstance(rendered.get("outputs"), list) else []
        if rendered.get("handled"):
            return BridgeResult(
                handled=True,
                intercept=True,
                replies=self._output_fallback_text(outputs),
                outputs=outputs,
                metadata={"extensions": rendered.get("applied", [])},
            )
        return BridgeResult(
            handled=True,
            intercept=True,
            replies=self._split_reply(str(payload.get("text") or reply), language),
            metadata={"extensions": [*after.get("applied", []), *rendered.get("applied", [])]},
        )

    async def _apply_extensions(self, stage: str, payload: dict[str, Any]) -> dict[str, Any]:
        apply_extensions = getattr(self.client, "apply_bridge_extensions", None)
        if not callable(apply_extensions):
            return {"handled": False, "payload": payload, "outputs": [], "applied": []}
        try:
            return await apply_extensions(stage, payload)
        except Exception:
            logging.getLogger("trpg.bridge").warning(
                "Bot Bridge 扩展阶段调用失败，使用内置逻辑: stage=%s",
                stage,
                exc_info=True,
            )
            return {"handled": False, "payload": payload, "outputs": [], "applied": []}

    @staticmethod
    def _output_fallback_text(outputs: list[dict[str, Any]]) -> list[str]:
        replies: list[str] = []
        for output in outputs:
            if not isinstance(output, dict):
                continue
            if output.get("type") == "text" and str(output.get("text") or "").strip():
                replies.append(str(output["text"]))
                continue
            fallback = str(output.get("fallback_text") or "").strip()
            if fallback:
                replies.append(fallback)
        return replies

    async def _dispatch(self, text: str, message: BridgeInput) -> str:
        language = self._language(message, text)
        if not text or is_help(text):
            group = self.store.group(message.stream_id)
            return self._bound_help_text(group, language) if group else self._unbound_text(language)

        bind_match = re.match(r"^(?:绑定|bind)\s+(\S+)\s+(\S+)\s*$", text, re.IGNORECASE)
        if bind_match:
            return await self._bind(message, bind_match.group(1), bind_match.group(2))

        question = kp_question(text)
        if question is not None:
            return await self._ask_kp(message, question)

        gm_directive = parse_gm_command(text)
        if gm_directive is not None:
            return await self._gm_command(message, gm_directive)
        if is_rollback(text):
            return await self._rollback(message)

        speech = parse_table_speech(text)
        if speech is not None:
            return await self._say(message, speech[1], mode=speech[0])

        if is_roll_request_list(text):
            return await self._roll_requests_list(message)
        resolve_index = parse_roll_resolve(text)
        if resolve_index is not None:
            return await self._resolve_roll_request(message, resolve_index)
        quick_roll = parse_quick_roll(text)
        if quick_roll is not None:
            return await self._quick_roll(message, quick_roll[0], quick_roll[1])

        verb, rest = self._verb_and_rest(text)
        aliases = {
            "unbind": "解绑",
            "join": "加入",
            "status": "状态",
            "recap": "前情",
            "summary": "前情",
            "map": "地图",
            "roll": "掷骰",
            "advance": "推进",
            "next": "推进",
            "下一轮": "推进",
            "pay": "支付",
            "确认支付": "支付",
            "rejectpay": "拒绝支付",
            "log": "感知",
            "sense": "感知",
            "invite": "邀请",
            "away": "暂离",
            "return": "回来",
            "back": "回来",
            "ping": "连接测试",
            "character": "新建角色",
            "create": "新建角色",
            "payment": "支付",
            "payments": "支付",
            "perception": "感知",
            "luck": "幸运",
            "spendluck": "幸运",
            "noluck": "不用幸运",
            "declineluck": "不用幸运",
            "keepfailure": "不用幸运",
        }
        verb = aliases.get(verb.lower(), verb)

        if verb == "连接测试":
            data = await self.client.ping()
            return bridge_text(
                language,
                "DiceFrame 连接正常。当前服务中共有 {total} 个对局。",
                "DiceFrame is connected. The service currently has {total} games.",
                de="DiceFrame ist verbunden. Der Dienst hat aktuell {total} Spiele.",
                total=data.get("total", 0),
            )
        if verb == "解绑":
            await self.store.unbind_group(message.stream_id)
            self._roll_selections.clear_scope(self._roll_scope_key(message))
            return bridge_text(language, "当前聊天流已解除 DiceFrame 绑定。", "This chat is no longer bound to DiceFrame.", de="Dieser Chat ist nicht mehr mit DiceFrame verbunden.")
        if verb == "邀请" or is_invite(text):
            return await self._invite(message)
        if verb in {"新建角色", "车卡", "AI车卡", "ai车卡"} or is_character_create(text) or is_ai_character_create(text):
            return await self._character_guide(message, ai=(verb.lower() == "ai车卡" or is_ai_character_create(text)))
        if verb == "加入":
            return await self._join(message, rest)
        if is_attributes_view(text):
            return await self._attributes(message)
        allocation = parse_attribute_allocate(text)
        if allocation is not None:
            return await self._allocate_attribute(message, allocation[0], allocation[1])
        if verb == "状态":
            return await self._status(message)
        if verb == "前情" or is_recap(text):
            return await self._recap(message)
        if verb == "地图" or is_map(text):
            return await self._map(message)
        if verb == "感知" or is_private_log(text):
            return await self._private_log(message)
        if verb == "掷骰" or is_bare_roll(text):
            return await self._bare_roll(message, language)
        luck = luck_decision(text)
        if verb in {"幸运", "不用幸运"} or luck is not None:
            return await self._luck(message, text, spend=(verb == "幸运") if luck is None else luck)
        if verb == "推进" or is_advance(text):
            return await self._advance(message, text)
        if verb == "暂离" or is_away(text):
            return await self._away(message, text, away=True)
        if verb == "回来" or is_return(text):
            return await self._away(message, text, away=False)
        # 取消托管必须先判：它的关键词包含「托管」。
        if verb in {"取消托管", "停止托管"} or is_stop_hosting(text):
            return await self._set_hosting(message, text, host=False)
        if verb == "托管" or is_host_ai(text):
            return await self._set_hosting(message, text, host=True)
        decision = payment_decision(text)
        if verb == "支付":
            return await self._payment(message, text, accepted=True if rest else None)
        if is_payment_list(text) or decision is not None:
            return await self._payment(message, text, accepted=decision)
        if verb in {"行动", "做"}:
            return await self._action(message, rest)
        return await self._action(message, text)

    @staticmethod
    def _roll_scope_key(message: BridgeInput) -> str:
        if message.is_private:
            return f"private:{message.stream_id}:{message.platform_user_id}"
        return f"stream:{message.stream_id}"

    async def _bare_roll(self, message: BridgeInput, language: str) -> str:
        group = self.store.group(message.stream_id)
        player = self.store.player(message.stream_id, message.platform_user_id) if group else None
        if group and player and callable(getattr(self.client, "roll_requests", None)):
            game_key = str(group.get("game_key") or "")
            actor = str(player.get("user_id") or "")
            gm_uid = str(group.get("gm_uid") or "")
            if game_key and actor:
                listing = await self.client.roll_requests(game_key, actor)
                own_pending = actionable_visible_rolls(
                    listing,
                    actor,
                    is_private_channel=message.is_private,
                    viewer_is_gm=bool(gm_uid and actor == gm_uid),
                )
                if own_pending:
                    return await self._resolve_roll_request(message, 0, prefetched=listing)
        effective_lang = self._group_language(group) if group else language
        notice = bridge_text(
            effective_lang,
            "现在不需要手动确认掷骰：请直接描述行动。全员提交后，或 GM 手动推进时，系统会统一判断检定并只掷一次。",
            "Manual roll confirmation is no longer required. Describe your action; after everyone submits, or when the GM advances, the server adjudicates and rolls once.",
            de="Eine manuelle Wurfbestätigung ist nicht mehr nötig: Beschreibe einfach deine Aktion. Sobald alle abgeschickt haben oder der GM manuell voranbringt, entscheidet der Server einheitlich über Proben und würfelt nur einmal.",
        )
        hint = t(
            "bots.bridge_core.service.quick_roll_hint",
            effective_lang,
            example=self._cmd(".r 1d20"),
            checks_cmd=self._cmd("checks"),
        )
        return f"{notice}\n{hint}"

    async def _quick_roll(self, message: BridgeInput, formula: str, label: str) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        quick_roll_fn = getattr(self.client, "quick_roll", None)
        if not callable(quick_roll_fn):
            return t("bots.bridge_core.service.quick_roll_unsupported", language)
        try:
            payload = await quick_roll_fn(
                game_key,
                actor,
                formula,
                label=label,
                visibility="private" if message.is_private else "party",
            )
        except DiceFrameHTTPError as exc:
            if exc.status == 400:
                return t(
                    "bots.bridge_core.service.quick_roll_invalid",
                    language,
                    formula=formula,
                    example=self._cmd(".r 1d20+2"),
                )
            raise
        actor_name = roster_name_by_uid(group, actor)
        return format_quick_roll_result(payload, language, actor_name=actor_name)

    async def _roll_requests_list(self, message: BridgeInput) -> str:
        group, game_key, actor = self._require_actor_or_group_gm(message)
        language = self._group_language(group)
        list_fn = getattr(self.client, "roll_requests", None)
        if not callable(list_fn):
            return t("bots.bridge_core.service.roll_resolve_unsupported", language)
        listing = await list_fn(game_key, actor)
        gm_uid = str(group.get("gm_uid") or "")
        return self._roll_selections.format_list(
            scope_key=self._roll_scope_key(message),
            game_key=game_key,
            actor_uid=actor,
            listing=listing,
            is_private_channel=message.is_private,
            viewer_is_gm=bool(gm_uid and actor == gm_uid),
            language=language,
            rollcheck_cmd=self._cmd("rollcheck"),
        )

    async def _resolve_roll_request(
        self,
        message: BridgeInput,
        index: int,
        *,
        prefetched: dict[str, Any] | None = None,
    ) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        list_fn = getattr(self.client, "roll_requests", None)
        resolve_fn = getattr(self.client, "resolve_roll_request", None)
        if not callable(list_fn) or not callable(resolve_fn):
            return t("bots.bridge_core.service.roll_resolve_unsupported", language)
        listing = prefetched if isinstance(prefetched, dict) else await list_fn(game_key, actor)
        gm_uid = str(group.get("gm_uid") or "")
        outcome = self._roll_selections.select_for_resolve(
            scope_key=self._roll_scope_key(message),
            game_key=game_key,
            actor_uid=actor,
            listing=listing,
            index=index,
            is_private_channel=message.is_private,
            viewer_is_gm=bool(gm_uid and actor == gm_uid),
            language=language,
            list_cmd=self._cmd("checks"),
            rollcheck_cmd=self._cmd("rollcheck"),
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
        return format_manual_roll_resolution(
            req_out,
            result_out,
            language,
            actor_name=roster_name_by_uid(group, actor),
        )

    async def _say(self, message: BridgeInput, spoken_text: str, *, mode: str) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        if not spoken_text:
            if mode == "out_of_character":
                return t("bots.bridge_core.service.speech_empty_ooc", language, example=self._cmd("ooc ..."))
            return t("bots.bridge_core.service.speech_empty_ic", language, example=self._cmd("say ..."))
        say_fn = getattr(self.client, "say", None)
        if not callable(say_fn):
            return t("bots.bridge_core.service.speech_unsupported", language)
        result = await say_fn(game_key, actor, spoken_text, mode=mode, audience="table")
        utterance = result.get("utterance") if isinstance(result.get("utterance"), dict) else {
            "actor_name": roster_name_by_uid(group, actor),
            "text": spoken_text,
            "mode": mode,
        }
        return format_table_speech_line(utterance, language)

    async def _attributes(self, message: BridgeInput) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        data = await self.client.characters(game_key, actor)
        player = next(
            (item for item in (data.get("players") or []) if isinstance(item, dict) and str(item.get("user_id") or "") == actor),
            None,
        )
        if not player:
            return t("bots.bridge_core.service.attrs_empty", language)
        sheet = player.get("character_sheet") if isinstance(player.get("character_sheet"), dict) else {}
        attrs = sheet.get("attributes") if isinstance(sheet.get("attributes"), dict) else {}
        pool = int(sheet.get("level_up_points", 0) or 0)
        rule_attrs = data.get("rule_attrs") if isinstance(data.get("rule_attrs"), list) else []
        lines = [t("bots.bridge_core.service.attrs_title", language, name=str(player.get("character_name") or actor))]
        seen: set[str] = set()
        for attr in rule_attrs:
            if not isinstance(attr, dict):
                continue
            key = str(attr.get("key") or "")
            if not key:
                continue
            seen.add(key)
            display = str(attr.get("display_name") or attr.get("name") or key)
            lines.append(f"{display}: {attrs.get(key, 0)}")
        for key, value in attrs.items():
            if key not in seen:
                lines.append(f"{key}: {value}")
        lines.append(t("bots.bridge_core.service.attrs_pool", language, pool=pool))
        if pool > 0:
            lines.append(t("bots.bridge_core.service.attrs_spend_hint", language, example=self._cmd("add STR 1")))
        else:
            lines.append(t("bots.bridge_core.service.attrs_none_available", language))
        return "\n".join(lines)

    async def _allocate_attribute(self, message: BridgeInput, attr_name: str, delta: int) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        data = await self.client.characters(game_key, actor)
        player = next(
            (item for item in (data.get("players") or []) if isinstance(item, dict) and str(item.get("user_id") or "") == actor),
            None,
        )
        if not player:
            return t("bots.bridge_core.service.attrs_empty", language)
        sheet = player.get("character_sheet") if isinstance(player.get("character_sheet"), dict) else {}
        attrs = sheet.get("attributes") if isinstance(sheet.get("attributes"), dict) else {}
        pool = int(sheet.get("level_up_points", 0) or 0)
        rule_attrs = data.get("rule_attrs") if isinstance(data.get("rule_attrs"), list) else []
        target_key = ""
        target_label = ""
        needle = attr_name.strip().lower()
        for attr in rule_attrs:
            if not isinstance(attr, dict):
                continue
            key = str(attr.get("key") or "")
            display = str(attr.get("display_name") or "")
            name = str(attr.get("name") or "")
            if needle in {key.lower(), display.lower(), name.lower()} or (display and display.lower().startswith(needle)):
                target_key = key
                target_label = display or name or key
                break
        if not target_key:
            for key in attrs:
                if key.lower() == needle:
                    target_key = key
                    target_label = key
                    break
        if not target_key:
            return t(
                "bots.bridge_core.service.alloc_attr_missing",
                language,
                attr=attr_name,
                list_cmd=self._cmd("attributes"),
            )
        if delta <= 0:
            return t("bots.bridge_core.service.alloc_delta_invalid", language)
        if delta > pool:
            return t("bots.bridge_core.service.alloc_points_short", language, pool=pool, delta=delta)
        old_val = int(attrs.get(target_key, 0) or 0)
        new_val = old_val + delta
        result = await self.client.update_character(game_key, actor, {"attributes": {target_key: new_val}})
        if result.get("ok") is False:
            return t("bots.bridge_core.service.alloc_failed", language, error=str(result.get("error") or "unknown"))
        return t(
            "bots.bridge_core.service.alloc_success",
            language,
            name=str(player.get("character_name") or actor),
            attr=target_label,
            old=old_val,
            new=new_val,
            remaining=pool - delta,
        )

    async def _gm_command(self, message: BridgeInput, directive: str) -> str:
        group, game_key, gm_uid = self._require_group(message.stream_id, self._language(message))
        language = self._group_language(group)
        if not self._can_advance(group, message.platform_user_id):
            return t("bots.bridge_core.service.gm_only", language)
        if not directive:
            return t("bots.bridge_core.service.gm_command_empty", language, example=self._cmd("gm <directive>"))
        result = await self.client.gm_command(game_key, gm_uid, directive)
        msg = str(result.get("message") or "").strip() or t("bots.bridge_core.service.gm_command_default_ok", language)
        return t("bots.bridge_core.service.gm_command_done", language, message=msg)

    async def _rollback(self, message: BridgeInput) -> str:
        group, game_key, gm_uid = self._require_group(message.stream_id, self._language(message))
        language = self._group_language(group)
        if not self._can_advance(group, message.platform_user_id):
            return t("bots.bridge_core.service.gm_only", language)
        result = await self.client.rollback_round(game_key, gm_uid)
        msg = str(result.get("message") or "").strip() or t("bots.bridge_core.service.rollback_default_ok", language)
        return t("bots.bridge_core.service.rollback_done", language, message=msg)

    async def _set_hosting(self, message: BridgeInput, text: str, *, host: bool) -> str:
        """GM 在群里把某个角色交给服务器 AI，或把 AI 托管停掉交回真人。

        只调一次服务端的控制权 API：托管不是「再建一个 AI 角色」，而是改变
        席位由谁负责，所以这里没有任何本地状态，也不复制角色。
        """

        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        query = hosting_target_query(text)
        if not query:
            return bridge_text(
                language,
                "请在指令后写上角色名，例如「托管 阿岚」。",
                "Add the character name, for example \"host Erin\".",
                de="Bitte gib den Charakternamen an, z. B. \"host Erin\".",
            )
        if not self._can_advance(group, message.platform_user_id):
            return bridge_text(
                language,
                "只有 GM 或授权账号可以切换角色的托管状态。",
                "Only the GM or an authorized user can change a character's hosting.",
                de="Nur der GM oder ein autorisiertes Konto kann die KI-Führung eines Charakters ändern.",
            )
        matches = match_roster_character(group.get("roster", []), query)
        if len(matches) != 1:
            return bridge_text(
                language,
                "没有唯一匹配到「{query}」的角色。可用：{names}",
                "No single character matched \"{query}\". Available: {names}",
                de="Kein eindeutiger Charakter für \"{query}\". Verfügbar: {names}",
                query=query,
                names=roster_names(group, language),
            )
        target_uid = str(matches[0].get("user_id") or "")
        if not target_uid:
            return bridge_text(
                language,
                "匹配到的角色缺少 user_id，无法托管。",
                "The matched character has no user ID and cannot be hosted.",
                de="Dem gefundenen Charakter fehlt eine user_id, er kann nicht geführt werden.",
            )
        # 托管别人的角色属于 GM 权限，因此以 GM 身份提交；托管自己则用自己。
        api_actor = actor if target_uid == actor else str(group.get("gm_uid") or actor)
        try:
            result = await self.client.set_player_control(
                game_key, api_actor, target_uid, mode="ai" if host else "human",
            )
        except DiceFrameHTTPError as exc:
            if getattr(exc, "status", 0) == 409:
                return bridge_text(
                    language,
                    "正在推进剧情，请等本轮结束后再切换托管状态。",
                    "The round is being processed; change hosting after it finishes.",
                    de="Die Runde wird gerade verarbeitet; ändere die Führung danach.",
                )
            raise
        name = str(result.get("character_name") or matches[0].get("character_name") or target_uid)
        return localized_text(language, {
            "en": f"{name} is now {'hosted by the AI' if host else 'played by its player again'}.",
            "zh-CN": f"{name} 现在{'由 AI 托管' if host else '已交回真人'}。",
            "ja": f"{name} は{'AI 托管になりました' if host else 'プレイヤーに戻りました'}。",
            "de": f"{name} wird jetzt {'von der KI geführt' if host else 'wieder von der Person gespielt'}.",
        })

    async def _bind(self, message: BridgeInput, game_key: str, bind_token: str) -> str:
        result = await self.client.bind_game(game_key, bind_token)
        language = bridge_language(result.get("language") or self._language(message))
        players = result.get("players") if isinstance(result.get("players"), list) else []
        await self.store.bind_group(
            message.stream_id,
            str(result.get("game_key") or game_key),
            message.platform_user_id,
            str(result.get("gm_uid") or ""),
            players,
            language,
            str(result.get("bot_surface") or "none"),
        )
        self._roll_selections.clear_scope(self._roll_scope_key(message))
        world = str(result.get("world_name") or result.get("game_key") or game_key)
        return localized_text(
            language,
            {
                "en": (
                    f"Bound to DiceFrame game “{world}”.\n"
                    "The current user is mapped as GM.\n"
                    f"Available characters: {roster_names({'roster': players}, language)}\n"
                    f"Next, players use {self._cmd('join Character Name')}, then submit actions such as "
                    f"{self._cmd('I inspect the area')}."
                ),
                "zh-CN": (
                    f"已绑定 DiceFrame 对局《{world}》。\n"
                    "GM 已映射为当前用户。\n"
                    f"可认领角色：{roster_names({'roster': players})}\n"
                    f"下一步：玩家发送 {self._cmd('加入 角色名')}，然后用 {self._cmd('我调查四周')} 提交行动。"
                ),
                "ja": (
                    f"DiceFrame 対局《{world}》にバインドしました。\n"
                    "現在のユーザーは GM として登録されています。\n"
                    f"認領可能なキャラクター：{roster_names({'roster': players}, language)}\n"
                    f"次に、プレイヤーは {self._cmd('join キャラクター名')} を送信し、"
                    f"{self._cmd('部屋の中を調べる')} のような行動を送信してください。"
                ),
                "de": (
                    f"An DiceFrame-Spiel „{world}“ gebunden.\n"
                    "Der aktuelle Nutzer ist als GM zugeordnet.\n"
                    f"Verfügbare Charaktere: {roster_names({'roster': players}, language)}\n"
                    f"Als Nächstes: Spieler nutzen {self._cmd('join Character Name')}, dann Aktionen senden wie "
                    f"{self._cmd('I inspect the area')}."
                ),
            },
        )

    async def _invite(self, message: BridgeInput) -> str:
        group, game_key, actor = self._require_actor_or_group_gm(message)
        language = self._group_language(group)
        detail = await self.client.detail(game_key, actor)
        world = str(detail.get("world_name") or game_key)
        link = await self._join_link(game_key)
        return localized_text(
            language,
            {
                "en": f"Player link for DiceFrame “{world}”: {link}" if link else f"DiceFrame “{world}” is bound.",
                "zh-CN": f"DiceFrame《{world}》玩家入口：{link}" if link else f"DiceFrame《{world}》已绑定。",
                "ja": f"DiceFrame《{world}》のプレイヤー入口：{link}" if link else f"DiceFrame《{world}》はバインド済みです。",
                "de": f"Spieler-Link für DiceFrame „{world}“: {link}" if link else f"DiceFrame „{world}“ ist gebunden.",
            },
        )

    async def _character_guide(self, message: BridgeInput, *, ai: bool) -> str:
        group, game_key, actor = self._require_actor_or_group_gm(message)
        language = self._group_language(group)
        data = await self.client.characters(game_key, actor)
        link = await self._join_link(game_key)
        lines = character_creation_lines(data, command_prefix=self.config.command_prefix, language=language)
        if ai:
            lines.insert(0, bridge_text(
                language,
                "AI 辅助车卡请在网页入口选择 AI 生成，或按群聊适配器的私聊向导继续。",
                "Use AI generation in the web character creator, or continue through the adapter’s private-message guide.",
                de="Für die KI-gestützte Charaktererstellung wähle im Web-Charaktereditor die KI-Generierung, oder folge dem privaten Nachrichten-Assistenten des Adapters.",
            ))
        return character_creation_text(lines, link, language)

    async def _join(self, message: BridgeInput, name: str) -> str:
        language = self._language(message)
        if not name:
            return bridge_text(
                language,
                "请发送：{cmd}",
                "Please send: {cmd}",
                de="Bitte sende: {cmd}",
                cmd=self._cmd(localized_text(language, {
                    "en": "join <Character Name>",
                    "zh-CN": "加入 <角色名>",
                    "ja": "join キャラクター名",
                    "de": "join <Charaktername>",
                })),
            )
        group, game_key, gm_uid = self._require_group(message.stream_id, language)
        language = self._group_language(group)
        roster = await self._refresh_roster(message.stream_id, group, gm_uid)
        matches = match_roster_character(roster, name)
        if len(matches) != 1:
            return bridge_text(language, "没有找到唯一匹配的角色，请输入完整角色名。", "Could not find one unique character. Please enter the full character name.", de="Es wurde kein eindeutiger Charakter gefunden. Bitte gib den vollständigen Charakternamen ein.")
        user_id = str(matches[0].get("user_id") or "")
        if not user_id:
            return bridge_text(language, "匹配到的角色缺少 user_id，无法认领。", "The matched character has no user ID and cannot be claimed.", de="Dem gefundenen Charakter fehlt eine user_id, er kann nicht beansprucht werden.")
        # Bot-side binding used to update only the bridge's local mapping.  A
        # seat created as ``unclaimed`` therefore stayed blocked at the server
        # action gate even though the bridge had just told the player it was
        # claimed.  The roster is read as the GM above, so hand the same seat
        # back to the server's single control authority before writing the local
        # mapping or acknowledging it.
        control = matches[0].get("control")
        mode = str(control.get("mode") or "") if isinstance(control, dict) else ""
        if mode in {"ai", "unclaimed"}:
            try:
                await self.client.set_player_control(
                    game_key,
                    str(group.get("gm_uid") or gm_uid),
                    user_id,
                    mode="human",
                )
            except DiceFrameHTTPError as exc:
                if getattr(exc, "status", 0) == 409:
                    return bridge_text(
                        language,
                        "正在推进剧情，请等本轮结束后再认领角色。",
                        "The round is being processed; claim the character after it finishes.",
                        de="Die Runde wird gerade verarbeitet; beanspruche den Charakter danach.",
                    )
                raise
        ok = await self.store.bind_player(message.stream_id, message.platform_user_id, user_id)
        if not ok:
            return bridge_text(language, "该角色已被其他成员认领。", "That character has already been claimed by another member.", de="Dieser Charakter wurde bereits von einem anderen Mitglied beansprucht.")
        return bridge_text(language, "已认领角色：{name}", "Character claimed: {name}", de="Charakter beansprucht: {name}", name=matches[0].get("character_name") or name)

    async def _status(self, message: BridgeInput) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        data = await self.client.characters(game_key, actor)
        player = next((item for item in data.get("players", []) if isinstance(item, dict) and str(item.get("user_id") or "") == actor), None)
        if not player:
            return bridge_text(language, "未找到当前角色。", "Current character not found.", de="Aktueller Charakter nicht gefunden.")
        return await self._format_status(player, group, language)

    async def _recap(self, message: BridgeInput) -> str:
        group, game_key, actor = self._require_actor_or_group_gm(message)
        detail = await self.client.detail(game_key, actor)
        return recap_text(detail, self._group_language(group))

    async def _map(self, message: BridgeInput) -> str:
        group, game_key, actor = self._require_actor_or_group_gm(message)
        data = await self.client.map(game_key, actor)
        language = self._group_language(group)
        return map_text(map_lines(data, language), language)

    async def _private_log(self, message: BridgeInput) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        data = await self.client.private_log(game_key, actor)
        messages = data.get("messages") if isinstance(data.get("messages"), list) else []
        lines = [
            localized_text(language, {
                "en": f"R{item.get('round', '?')}: {str(item.get('text') or '').strip()}",
                "zh-CN": f"R{item.get('round', '?')}：{str(item.get('text') or '').strip()}",
                "ja": f"R{item.get('round', '?')}：{str(item.get('text') or '').strip()}",
                "de": f"R{item.get('round', '?')}: {str(item.get('text') or '').strip()}",
            })
            for item in messages[-6:]
            if isinstance(item, dict) and str(item.get("text") or "").strip()
        ]
        if lines:
            return localized_text(language, {
                "en": "Private character information:\n",
                "zh-CN": "角色感知：\n",
                "ja": "キャラクター専用情報：\n",
                "de": "Private Charakterinformationen:\n",
            }) + "\n".join(lines)
        return bridge_text(language, "暂无专属于你的角色感知。", "There is no private information for your character yet.", de="Für deinen Charakter liegen noch keine privaten Informationen vor.")

    async def _action(self, message: BridgeInput, text: str, *, confirm: bool = False) -> str:
        language = self._language(message)
        if not text and not confirm:
            return bridge_text(language, "请描述你的行动。", "Please describe your action.", de="Bitte beschreibe deine Aktion.")
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        result = await self.client.action(game_key, actor, text, confirm=confirm, source=self.config.action_source)
        return format_action_result(result, language)

    async def _ask_kp(self, message: BridgeInput, question: str) -> str:
        language = self._language(message)
        if not question:
            return bridge_text(
                language,
                f"请发送：{self._cmd('询问 <问题>')}。这不会消耗行动或推进剧情。",
                f"Send: {self._cmd('ask kp <question>')} or {self._cmd('ask: <question>')}. This does not consume an action or advance the story.",
                de=f"Sende: {self._cmd('ask kp <question>')} oder {self._cmd('ask: <question>')}. Das verbraucht keine Aktion und bringt die Geschichte nicht voran.",
            )
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        result = await self.client.ask_kp(game_key, actor, question)
        answer = str(result.get("answer") or "").strip()
        return bridge_text(language, "KP：{answer}", "GM: {answer}", de="SL: {answer}", answer=answer)

    async def _advance(self, message: BridgeInput, text: str) -> str:
        group, game_key, gm_uid = self._require_group(message.stream_id, self._language(message))
        language = self._group_language(group)
        if not self._can_advance(group, message.platform_user_id):
            return bridge_text(language, "只有绑定本局的 GM 或配置中的授权用户可以推进。", "Only the bound GM or an authorized user can advance the game.", de="Nur der gebundene GM oder ein autorisierter Nutzer kann das Spiel voranbringen.")
        result = await self.client.advance(game_key, gm_uid, force=advance_force(text))
        return self._format_advance_response(result, language)

    async def _luck(self, message: BridgeInput, text: str, *, spend: bool) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        detail = await self.client.detail(game_key, actor)
        pending = [
            check for check in (detail.get("pending_luck_decisions") or [])
            if isinstance(check, dict) and str(check.get("actor_uid") or "") == actor
        ]
        if not pending:
            return bridge_text(language, "当前没有等待你处理的幸运选择。", "There is no Luck decision waiting for you.", de="Es liegt keine Glücksentscheidung vor, die auf dich wartet.")
        index = luck_index(text)
        if index > len(pending):
            return bridge_text(language, "没有第 {index} 个幸运选择。", "There is no Luck decision #{index}.", de="Es gibt keine Glücksentscheidung Nr. {index}.", index=index)
        check = pending[index - 1]
        result = await self.client.resolve_luck(
            game_key,
            actor,
            str(check.get("check_id") or ""),
            spend=spend,
        )
        cost = int(check.get("luck_cost", 0) or 0)
        prefix = localized_text(
            language,
            {
                "en": (
                    f"Spent {cost} Luck; the check is now a regular success."
                    if spend else "Luck was not spent; the failure is kept."
                ),
                "zh-CN": (
                    f"已消耗 {cost} 点幸运，本次检定改为普通成功。"
                    if spend else "未使用幸运，本次检定保留失败。"
                ),
                "ja": (
                    f"幸運を{cost}点消費し、判定は通常成功になりました。"
                    if spend else "幸運は使用されず、判定は失敗のままです。"
                ),
                "de": (
                    f"{cost} Glückspunkte eingesetzt; die Probe ist nun ein normaler Erfolg."
                    if spend else "Glück wurde nicht eingesetzt; der Fehlschlag bleibt bestehen."
                ),
            },
        )
        narration = str(result.get("narration") or "").strip()
        if narration:
            return prefix + "\n" + narration
        remaining = result.get("pending_luck_decisions") if isinstance(result.get("pending_luck_decisions"), list) else []
        if remaining:
            suffix = localized_text(language, {
                "en": " Waiting for other Luck decisions.",
                "zh-CN": " 仍在等待其他角色选择幸运。",
                "ja": " 他のキャラクターの幸運判定を待っています。",
                "de": " Warte auf weitere Glücks-Entscheidungen.",
            })
            return prefix + suffix
        return prefix

    async def _away(self, message: BridgeInput, text: str, *, away: bool) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        target_uid = actor
        query = away_target_query(text)
        if query:
            if not self._can_advance(group, message.platform_user_id):
                return bridge_text(language, "只有 GM 或授权账号可以切换其他角色的暂离状态。", "Only the GM or an authorized user can change another character’s away status.", de="Nur der GM oder ein autorisiertes Konto kann den Abwesenheitsstatus eines anderen Charakters ändern.")
            matches = match_roster_character(group.get("roster", []), query)
            if len(matches) == 1:
                target_uid = str(matches[0].get("user_id") or actor)
        api_actor = actor if target_uid == actor else str(group.get("gm_uid") or actor)
        result = await self.client.set_player_away(game_key, api_actor, target_uid, away=away)
        name = str(result.get("character_name") or target_uid)
        return localized_text(language, {
            "en": f"{name} is now {'away' if away else 'back'}.",
            "zh-CN": f"{name} 已{'暂离' if away else '回来'}。",
            "ja": f"{name} は{'一時離席中' if away else '戻りました'}。",
            "de": f"{name} ist jetzt {'abwesend' if away else 'zurück'}.",
        })

    async def _payment(self, message: BridgeInput, text: str, accepted: bool | None) -> str:
        group, game_key, actor = self._require_actor(message)
        language = self._group_language(group)
        payments = await self._pending_economy_proposals(game_key, actor)
        if accepted is None:
            if not payments:
                return bridge_text(language, "当前没有待处理的经济提案。", "There are no pending economy proposals.", de="Es liegen keine ausstehenden Wirtschaftsvorschläge vor.")
            lines = [localized_text(language, {"en": "Pending economy proposals:", "zh-CN": "待处理经济提案：", "ja": "保留中の経済提案：", "de": "Ausstehende Wirtschaftsvorschläge:"})]
            for index, payment in enumerate(payments, 1):
                lines.append(payment_line(payment, index, language))
            first_reference = int(payments[0].get("sequence", 1) or 1)
            lines.append(localized_text(language, {
                "en": f"Confirm: {self._cmd(f'confirm pay {first_reference}')}; reject: {self._cmd(f'reject pay {first_reference}')}",
                "zh-CN": f"确认：{self._cmd(f'确认支付 {first_reference}')}；拒绝：{self._cmd(f'拒绝支付 {first_reference}')}",
                "ja": f"承認：{self._cmd(f'confirm pay {first_reference}')}；却下：{self._cmd(f'reject pay {first_reference}')}",
                "de": f"Bestätigen: {self._cmd(f'confirm pay {first_reference}')}; ablehnen: {self._cmd(f'reject pay {first_reference}')}",
            }))
            return "\n".join(lines)
        if not payments:
            return bridge_text(language, "当前没有待处理的经济提案。", "There are no pending economy proposals.", de="Es liegen keine ausstehenden Wirtschaftsvorschläge vor.")
        reference = payment_index(text)
        payment = next(
            (
                item for item in payments
                if int(item.get("sequence", 0) or 0) == reference
            ),
            None,
        )
        # Compatibility for old servers/proposals that did not expose a stable
        # sequence: retain the historical one-based list position.
        if payment is None and 1 <= reference <= len(payments):
            payment = payments[reference - 1]
        if payment is None:
            return localized_text(language, {
                "en": f"There is no pending proposal #{reference}; use “{self._cmd('pay')}” to view the list.",
                "zh-CN": f"没有编号 #{reference} 的待处理提案；发送“{self._cmd('支付')}”查看列表。",
                "ja": f"保留中の提案 #{reference} はありません；“{self._cmd('pay')}”で一覧を確認してください。",
                "de": f"Es gibt keinen ausstehenden Vorschlag #{reference}; nutze „{self._cmd('pay')}“, um die Liste zu sehen.",
            })
        result = await self.client.resolve_payment(game_key, actor, str(payment.get("id") or ""), accepted)
        if result.get("ok") is False:
            return str(result.get("error") or localized_text(language, {
                "en": "Payment failed",
                "zh-CN": "支付处理失败",
                "ja": "支払い処理に失敗しました",
                "de": "Zahlung fehlgeschlagen",
            }))
        amount = int(payment.get("amount", 0) or 0)
        is_reward = str(payment.get("kind") or "") == "reward"
        return localized_text(language, {
            "en": f"{'Reward' if is_reward else 'Payment'} of {amount} gold {'confirmed' if accepted else 'rejected'}.",
            "zh-CN": f"已{'确认' if accepted else '拒绝'}{'奖励' if is_reward else '支付'} {amount} 金币。",
            "ja": f"{amount} ゴールドの{'報酬' if is_reward else '支払い'}を{'承認' if accepted else '却下'}しました。",
            "de": f"{'Belohnung' if is_reward else 'Zahlung'} von {amount} Gold {'bestätigt' if accepted else 'abgelehnt'}.",
        })

    def _require_group(self, stream_id: str, language: str = "") -> tuple[dict[str, Any], str, str]:
        group = self.store.group(stream_id)
        if not group:
            raise DiceFrameHTTPError(self._unbound_text(language or self.config.default_language))
        language = self._group_language(group)
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        if not game_key or not gm_uid:
            raise DiceFrameHTTPError(bridge_text(language, "当前绑定信息不完整，请重新绑定。", "The binding is incomplete. Please bind this chat again.", de="Die Bindung ist unvollständig. Bitte binde diesen Chat erneut."))
        return group, game_key, gm_uid

    def _require_actor(self, message: BridgeInput) -> tuple[dict[str, Any], str, str]:
        group, game_key, _gm_uid = self._require_group(message.stream_id, self._language(message))
        language = self._group_language(group)
        player = self.store.player(message.stream_id, message.platform_user_id)
        if not player:
            command = self._cmd(localized_text(language, {
                "en": "join Character Name",
                "zh-CN": "加入 角色名",
                "ja": "join キャラクター名",
                "de": "join Charaktername",
            }))
            raise DiceFrameHTTPError(bridge_text(language, "你还没有认领角色。请先发送 {cmd}。", "You have not claimed a character yet. First send {cmd}.", de="Du hast noch keinen Charakter beansprucht. Sende zuerst {cmd}.", cmd=command))
        actor = str(player.get("user_id") or "")
        if not actor:
            raise DiceFrameHTTPError(bridge_text(language, "你的角色映射不完整，请重新加入角色。", "Your character mapping is incomplete. Please claim the character again.", de="Deine Charakterzuordnung ist unvollständig. Bitte beanspruche den Charakter erneut."))
        return group, game_key, actor

    def _require_actor_or_group_gm(self, message: BridgeInput) -> tuple[dict[str, Any], str, str]:
        group, game_key, gm_uid = self._require_group(message.stream_id, self._language(message))
        player = self.store.player(message.stream_id, message.platform_user_id)
        actor = str((player or {}).get("user_id") or gm_uid)
        return group, game_key, actor

    async def _refresh_roster(self, stream_id: str, group: dict[str, Any], actor: str) -> list[dict[str, Any]]:
        game_key = str(group.get("game_key") or "")
        data = await self.client.characters(game_key, actor)
        players = data.get("players") if isinstance(data.get("players"), list) else []
        roster = [item for item in players if isinstance(item, dict)]
        await self.store.update_roster(stream_id, roster)
        group["roster"] = roster
        return roster

    async def _pending_economy_proposals(self, game_key: str, actor: str) -> list[dict[str, Any]]:
        detail = await self.client.detail(game_key, actor)
        canonical = detail.get("economy_proposals")
        payments = canonical if isinstance(canonical, list) else []
        gm_uid = str(detail.get("gm_uid") or "")
        return [
            item for item in payments
            if isinstance(item, dict)
            and item.get("status", "pending") == "pending"
            and (
                actor == gm_uid
                or str(item.get("payer_uid") or item.get("uid") or "") == actor
                or str(item.get("recipient_uid") or "") == actor
            )
        ]

    async def _format_status(self, player: dict[str, Any], group: dict[str, Any], language: str) -> str:
        name = str(player.get("character_name") or player.get("user_id") or localized_text(
            language, {"en": "Character", "zh-CN": "角色", "ja": "キャラクター", "de": "Charakter"}
        ))
        sheet = player.get("character_sheet") if isinstance(player.get("character_sheet"), dict) else {}
        lines = [localized_text(language, {
            "en": f"{name} status",
            "zh-CN": f"{name} 状态",
            "ja": f"{name} のステータス",
            "de": f"{name} Status",
        })]
        hp = sheet.get("hp")
        max_hp = sheet.get("max_hp")
        if hp is not None or max_hp is not None:
            lines.append(localized_text(language, {
                "en": f"HP: {hp}/{max_hp}",
                "zh-CN": f"HP：{hp}/{max_hp}",
                "ja": f"HP：{hp}/{max_hp}",
                "de": f"TP: {hp}/{max_hp}",
            }))
        if sheet.get("gold") is not None:
            lines.append(localized_text(language, {
                "en": f"Gold: {sheet.get('gold')}",
                "zh-CN": f"金币：{sheet.get('gold')}",
                "ja": f"ゴールド：{sheet.get('gold')}",
                "de": f"Gold: {sheet.get('gold')}",
            }))
        attrs = sheet.get("attributes_display") or self._format_attrs(sheet.get("attributes"), language)
        if attrs:
            lines.append(localized_text(language, {
                "en": f"Attributes: {attrs}",
                "zh-CN": f"属性：{attrs}",
                "ja": f"属性：{attrs}",
                "de": f"Attribute: {attrs}",
            }))
        skills = self._format_skills(sheet.get("skills"), language)
        if skills:
            lines.append(localized_text(language, {
                "en": f"Skills: {skills}",
                "zh-CN": f"技能：{skills}",
                "ja": f"スキル：{skills}",
                "de": f"Fertigkeiten: {skills}",
            }))
        status = sheet.get("status")
        if status:
            lines.append(localized_text(language, {
                "en": f"Condition: {status}",
                "zh-CN": f"状态：{status}",
                "ja": f"状態：{status}",
                "de": f"Zustand: {status}",
            }))
        link = await self._join_link(str(group.get("game_key") or ""), str(player.get("user_id") or ""))
        if link:
            lines.append(localized_text(language, {
                "en": f"Web page: {link}",
                "zh-CN": f"网页入口：{link}",
                "ja": f"ウェブページ：{link}",
                "de": f"Webseite: {link}",
            }))
        return "\n".join(lines)

    def _format_advance_response(self, result: dict[str, Any], language: str) -> str:
        lines: list[str] = []
        if str(result.get("error_code") or "") == "ECONOMY_DECISION_PENDING":
            if result.get("economy_proposals"):
                return localized_text(language, {
                    "en": "An economy proposal is waiting for your decision. Send “pay” to review it.",
                    "zh-CN": "当前有经济提案待确认，请发送“支付”查看。",
                    "ja": "経済提案の確認待ちです。「支払い」で確認してください。",
                    "de": "Ein Wirtschaftsvorschlag wartet auf deine Entscheidung. Sende „pay“, um ihn zu prüfen.",
                })
            return localized_text(language, {
                "en": "The game is waiting for the GM or another contributor to resolve an economy proposal.",
                "zh-CN": "当前正在等待 GM 或其他参与者处理经济提案。",
                "ja": "GM またはほかの参加者による経済提案の処理を待っています。",
                "de": "Das Spiel wartet darauf, dass der GM oder ein anderer Teilnehmer einen Wirtschaftsvorschlag bearbeitet.",
            })
        narration = str(result.get("narration") or result.get("message") or "").strip()
        if narration:
            lines.append(narration)
        forced = result.get("forced_waiting") if isinstance(result.get("forced_waiting"), list) else []
        if forced:
            lines.append(localized_text(language, {
                "en": "Default actions added for: " + ", ".join(str(item) for item in forced),
                "zh-CN": "已为未行动角色补默认行动：" + "、".join(str(item) for item in forced),
                "ja": "未行動のキャラクターにデフォルト行動を追加しました：" + "、".join(str(item) for item in forced),
                "de": "Standardaktionen hinzugefügt für: " + ", ".join(str(item) for item in forced),
            }))
        auto_rolls = result.get("auto_rolls") if isinstance(result.get("auto_rolls"), list) else []
        if auto_rolls:
            roll_text = localized_text(language, {"en": ", ", "zh-CN": "、", "ja": "、", "de": ", "}).join(f"{item.get('user_id')}={item.get('value')}" for item in auto_rolls if isinstance(item, dict))
            lines.append(localized_text(language, {
                "en": "Pending rolls resolved: ",
                "zh-CN": "已自动处理待掷骰：",
                "ja": "未処理のロールを自動処理しました：",
                "de": "Ausstehende Würfe automatisch aufgelöst: ",
            }) + roll_text)
        pending = result.get("economy_proposals") if isinstance(result.get("economy_proposals"), list) else []
        if pending:
            lines.append(localized_text(language, {
                "en": f"Pending payments are available; send {self._cmd('pay')} to review them.",
                "zh-CN": f"有待处理支付，发送 {self._cmd('支付')} 查看。",
                "ja": f"支払い待ちがあります。{self._cmd('pay')} で確認してください。",
                "de": f"Es gibt ausstehende Zahlungen; sende {self._cmd('pay')}, um sie zu prüfen.",
            }))
        quick_actions = result.get("quick_actions") if isinstance(result.get("quick_actions"), list) else []
        if quick_actions:
            lines.append(localized_text(language, {
                "en": "Suggested actions: " + "; ".join(str(item) for item in quick_actions[:4]),
                "zh-CN": "可选行动：" + "；".join(str(item) for item in quick_actions[:4]),
                "ja": "おすすめの行動：" + "；".join(str(item) for item in quick_actions[:4]),
                "de": "Vorgeschlagene Aktionen: " + "; ".join(str(item) for item in quick_actions[:4]),
            }))
        return "\n".join(lines).strip() or localized_text(language, {
            "en": "Game advanced.",
            "zh-CN": "推进完成。",
            "ja": "ゲームを進行しました。",
            "de": "Spiel fortgeschritten.",
        })

    def _bound_help_text(self, group: dict[str, Any] | None, language: str = "") -> str:
        if not group:
            return self._unbound_text(language)
        language = self._group_language(group)
        base = bound_help_text(group, command_prefix=self.config.command_prefix, language=language)
        extra = extra_gameplay_help_line(command_prefix=self.config.command_prefix, language=language)
        return f"{base}\n{extra}"

    def _unbound_text(self, language: str = "") -> str:
        language = bridge_language(language or self.config.default_language)
        return localized_text(language, {
            "en": (
                "This chat is not bound to a DiceFrame game yet.\n"
                "The GM should generate a one-time Bot binding token in DiceFrame, then send:\n"
                f"{self._cmd('bind <game_key> <one-time-token>')}"
            ),
            "zh-CN": (
                "当前聊天流尚未绑定 DiceFrame 对局。\n"
                "GM 请在 DiceFrame 网页生成一次性 Bot 绑定凭证，然后发送：\n"
                f"{self._cmd('绑定 <game_key> <一次性凭证>')}"
            ),
            "ja": (
                "このチャットはまだ DiceFrame 対局にバインドされていません。\n"
                "GM は DiceFrame のウェブページで使い捨ての Bot バインドトークンを発行し、次を送信してください：\n"
                f"{self._cmd('bind <game_key> <one-time-token>')}"
            ),
            "de": (
                "Dieser Chat ist noch mit keinem DiceFrame-Spiel verbunden.\n"
                "Der GM sollte in DiceFrame ein einmaliges Bot-Bindungstoken erzeugen und dann senden:\n"
                f"{self._cmd('bind <game_key> <one-time-token>')}"
            ),
        })

    def _cmd(self, command: str) -> str:
        prefix = str(self.config.command_prefix or "").strip()
        command = str(command or "").strip()
        if prefix == "跑团" and command and not re.search(r"[\u3400-\u9fff]", command):
            prefix = "/df"
        return f"{prefix} {command}".strip() if command else prefix

    def _can_advance(self, group: dict[str, Any], platform_user_id: str) -> bool:
        user = str(platform_user_id or "").strip()
        if user and user == str(group.get("gm_platform_id") or "").strip():
            return True
        allowed = {item.strip().lower() for item in self.config.advance_allowed_users if item.strip()}
        return user.lower() in allowed

    async def _join_link(self, game_key: str, user: str = "") -> str:
        if not game_key:
            return ""
        override = str(self.config.public_base_url or "").strip()
        if override:
            return build_join_link(override, game_key, user)
        return await self.client.build_join_link(game_key, user)

    def _split_reply(self, reply: str, language: str = "") -> list[str]:
        max_chars = max(200, int(self.config.max_reply_chars or 1800))
        text = str(reply or "").strip() or bridge_text(
            language or self.config.default_language,
            "DiceFrame Bridge 没有返回内容。",
            "DiceFrame Bridge returned no content.",
            de="DiceFrame Bridge hat keinen Inhalt zurückgegeben.",
        )
        return [text[index:index + max_chars] for index in range(0, len(text), max_chars)][:4]

    @staticmethod
    def _verb_and_rest(text: str) -> tuple[str, str]:
        parts = str(text or "").strip().split(maxsplit=1)
        return (parts[0], parts[1].strip()) if len(parts) > 1 else (parts[0] if parts else "", "")

    @staticmethod
    def _format_attrs(attrs: Any, language: str = "zh-CN") -> str:
        if not isinstance(attrs, dict) or not attrs:
            return ""
        return localized_text(language, {"en": ", ", "zh-CN": "、", "ja": "、", "de": ", "}).join(f"{key}:{value}" for key, value in list(attrs.items())[:8])

    @staticmethod
    def _format_skills(skills: Any, language: str = "zh-CN") -> str:
        if not isinstance(skills, list) or not skills:
            return ""
        names: list[str] = []
        for item in skills[:8]:
            if isinstance(item, dict):
                name = str(item.get("name") or "").strip()
                value = item.get("value")
                if name:
                    names.append(f"{name}{f' {value}' if value not in (None, '') else ''}")
            else:
                value = str(item).strip()
                if value:
                    names.append(value)
        return localized_text(language, {"en": ", ", "zh-CN": "、", "ja": "、", "de": ", "}).join(names)

    def _language(self, message: BridgeInput, text: str = "") -> str:
        group = self.store.group(message.stream_id)
        if group:
            return self._group_language(group)
        if message.language:
            return bridge_language(message.language)
        return infer_command_language(text or message.text, self.config.default_language)

    def _group_language(self, group: dict[str, Any] | None) -> str:
        return bridge_language((group or {}).get("language") or self.config.default_language)
