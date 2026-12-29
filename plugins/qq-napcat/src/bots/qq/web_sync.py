"""Thin QQ presentation sink delegating projection diffing to ``bridge_core``."""

from __future__ import annotations

from typing import Any

from src.bots.bridge_core.language import bridge_is_english
from src.bots.bridge_core.presenters import (
    format_manual_roll_prompt,
    format_table_speech_line,
    luck_prompt_lines,
)
from src.bots.bridge_core.projection_sync import (
    BaseBridgeSyncSink,
    BridgeProjectionSyncer,
    DEFAULT_STALE_BINDING_FAILURE_LIMIT,
    SyncCursorState,
    active_sync_binding_valid,
    sync_stream_key,
)
from src.localization.messages import t

_STALE_BINDING_FAILURE_LIMIT = DEFAULT_STALE_BINDING_FAILURE_LIMIT


class _QQProjectionSink(BaseBridgeSyncSink):
    """Route platform-neutral projection push events into QQ text/card delivery."""

    def __init__(self, adapter: "QQWebSyncMixin") -> None:
        self._adapter = adapter

    async def on_web_action(
        self, stream_id: str, game_key: str, action: dict[str, Any], language: str,
    ) -> None:
        await self._adapter._send_web_action_to_group(stream_id, action)

    async def on_rounds_missed(
        self,
        stream_id: str,
        game_key: str,
        from_round: int,
        to_round: int,
        language: str,
    ) -> None:
        recap_cmd = "@me recap" if bridge_is_english(language) else "@我 前情"
        if from_round >= to_round:
            text = t(
                "bots.bridge_core.projection_sync.rounds_missed_single",
                language,
                from_round=from_round,
                recap_cmd=recap_cmd,
            )
        else:
            text = t(
                "bots.bridge_core.projection_sync.rounds_missed_range",
                language,
                from_round=from_round,
                to_round=to_round,
                recap_cmd=recap_cmd,
            )
        await self._adapter._send_group_text(stream_id, text)

    async def on_round_advanced(
        self,
        stream_id: str,
        game_key: str,
        round_number: int,
        round_entry: dict[str, Any],
        seen_actions: set[str],
        *,
        quick_actions: list[str] | None,
        language: str,
    ) -> None:
        await self._adapter._send_web_round_to_group(
            stream_id, round_entry, round_number, seen_actions, quick_actions=quick_actions,
        )

    async def on_luck_prompt(
        self, stream_id: str, game_key: str, check: dict[str, Any], language: str,
    ) -> None:
        await self._adapter._send_group_text(
            stream_id,
            "\n".join(luck_prompt_lines([check], language, command_prefix="@我")),
        )

    async def on_private_payment_prompt(
        self, platform_user_id: str, game_key: str, payer_uid: str,
    ) -> None:
        await self._adapter._send_private_payment_prompt(platform_user_id, game_key, payer_uid)

    async def on_scene_image_changed(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        scene_image: dict[str, Any],
        language: str,
    ) -> None:
        await self._adapter._send_scene_image_update(stream_id, game_key)

    async def on_manual_roll_prompt(
        self, stream_id: str, game_key: str, request: dict[str, Any], language: str,
    ) -> None:
        roll_cmd = "@me rollcheck" if bridge_is_english(language) else "@我 投检定"
        await self._adapter._send_group_text(
            stream_id,
            format_manual_roll_prompt(request, language, command=roll_cmd),
        )

    async def on_table_speech(
        self, stream_id: str, game_key: str, utterance: dict[str, Any], language: str,
    ) -> None:
        await self._adapter._send_group_text(stream_id, format_table_speech_line(utterance, language))


class QQWebSyncMixin:
    def _sync_cursor_state(self) -> SyncCursorState:
        return SyncCursorState(
            last_round=self._web_sync_last_round,
            seen_actions=self._web_sync_seen_actions,
            seen_luck=self._web_sync_seen_luck,
            seen_payments=self._web_sync_seen_payments,
            scene_images=self._web_sync_scene_images,
            seen_roll_requests=getattr(self, "_web_sync_seen_roll_requests", None),
            speech_cursors=getattr(self, "_web_sync_speech_cursors", None),
            seen_speech_ids=getattr(self, "_web_sync_seen_speech_ids", None),
            run_ids=self._web_sync_run_ids,
            failures=self._web_sync_failures,
        )

    def _projection_syncer(self) -> BridgeProjectionSyncer:
        return BridgeProjectionSyncer(
            self.api,
            self.store,
            _QQProjectionSink(self),
            state=self._sync_cursor_state(),
            is_action_inflight=lambda gk: bool(self._group_action_inflight.get(gk)),
            stale_binding_failure_limit=_STALE_BINDING_FAILURE_LIMIT,
            logger=self.logger,
        )

    async def _poll_web_notifications(self) -> None:
        """同步所有绑定群聊的网页端进度。"""
        await self._projection_syncer().sync_all()

    async def _sync_web_group(self, group_id: str) -> None:
        """同步单个已绑定群聊的最新服务端投影（由 SSE 事件实时唤醒或轮询兜底调用）。"""
        await self._projection_syncer().sync_stream(group_id)

    async def _handle_sse_revoked(
        self,
        group_id: str,
        game_key: str,
        gm_uid: str,
        payload: dict[str, Any],
    ) -> None:
        await self._projection_syncer().handle_revoked(group_id, game_key, gm_uid, payload)

    def _clear_web_sync_cursor(self, sync_key: str) -> None:
        self._sync_cursor_state().clear_stream(sync_key)

    async def _sync_pending_payments(self, group_id: str, game_key: str, detail: dict) -> None:
        await self._projection_syncer().sync_pending_payments(group_id, game_key, detail)

    def _platform_users_for_actor(self, group_id: str, game_key: str, actor_uid: str) -> list[str]:
        return self._projection_syncer().platform_users_for_actor(group_id, game_key, actor_uid)

    async def _send_private_payment_prompt(self, platform_user_id: str, game_key: str, actor_uid: str) -> None:
        """Use the payer's own projection so private proposal fields stay private."""
        if not active_sync_binding_valid():
            return
        delivered = await self._send_payment_list_private(platform_user_id, game_key, actor_uid, announce=False)
        if not active_sync_binding_valid():
            return
        if not delivered:
            raise RuntimeError("private payment prompt delivery failed")

    async def _sync_scene_image(self, group_id: str, game_key: str, detail: dict) -> None:
        await self._projection_syncer().sync_scene_image(
            group_id,
            game_key,
            detail,
            language=self._group_language(self.store.group(group_id)),
        )

    @staticmethod
    def _web_sync_key(group_id: str, game_key: str) -> str:
        return sync_stream_key(group_id, game_key)

    def _web_binding_matches(self, group_id: str, game_key: str, gm_uid: str) -> bool:
        return self._projection_syncer().binding_matches(group_id, game_key, gm_uid)

    async def _send_scene_image_update(self, group_id: str, game_key: str) -> None:
        if not active_sync_binding_valid():
            raise ValueError("group binding changed during scene sync")
        group = self.store.group(group_id) or {}
        if str(group.get("game_key") or "") != game_key:
            raise ValueError("group binding changed during scene sync")
        gm_uid = str(group.get("gm_uid") or "")
        image = await self.api.download_scene_image(
            game_key, gm_uid, self.card_dir,
        )
        await self._reply_delay()
        if not active_sync_binding_valid() or not self._web_binding_matches(group_id, game_key, gm_uid):
            raise ValueError("group binding changed before scene delivery")
        await self.sender.send_group_image(group_id, str(image))

    async def _send_web_action_to_group(self, group_id: str, action: dict) -> None:
        """网页玩家行动实时转发：纯文本「角色名：行动」，像群友发言。"""
        if not active_sync_binding_valid():
            return
        if str(action.get("source") or "") == "group":
            return
        language = self._group_language(self.store.group(group_id))
        english = bridge_is_english(language)
        name = str(action.get("character_name") or ("Adventurer" if english else "冒险者"))
        text = str(action.get("text") or "").strip()
        if not text:
            return
        await self._send_group_text(group_id, f"{name}: {text}" if english else f"{name}：{text}")

    async def _send_web_round_to_group(self, group_id: str, round_entry: dict, round_number: int, seen: set[str], *, quick_actions: list[str] | None = None) -> None:
        """轮次推进时：补发未被实时转发的行动 + 合并卡。"""
        if not active_sync_binding_valid():
            return
        actions = round_entry.get("actions") or []
        for action in actions:
            if not active_sync_binding_valid():
                return
            if not isinstance(action, dict):
                continue
            sig = str(action.get("signature") or "")
            if sig and sig not in seen:
                await self._send_web_action_to_group(group_id, action)
                if not active_sync_binding_valid():
                    return
                seen.add(sig)
        if not active_sync_binding_valid():
            return
        await self._send_round_summary_card(
            group_id,
            round_number,
            str(round_entry.get("gm_response") or ""),
            round_entry.get("state_changes"),
            quick_actions=quick_actions,
        )
