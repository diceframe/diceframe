"""Web-to-QQ synchronization helpers (real-time SSE + polling fallback)."""

from __future__ import annotations

import json
from typing import Any

from src.bots.bridge_core.errors import DiceFrameHTTPError
from src.bots.bridge_core.language import bridge_is_english
from src.bots.bridge_core.presenters import (
    format_manual_roll_prompt,
    format_table_speech_line,
    luck_prompt_lines,
)

_STALE_BINDING_FAILURE_LIMIT = 3


class QQWebSyncMixin:
    async def _poll_web_notifications(self) -> None:
        """同步所有绑定群聊的网页端进度：行动、叙事、幸运、支付、场景图、待掷检定与桌边发言。"""
        for group_id in list(self.store.groups.keys()):
            await self._sync_web_group(group_id)

    async def _sync_web_group(self, group_id: str) -> None:
        """同步单个已绑定群聊的最新服务端投影（由 SSE 事件实时唤醒或轮询兜底调用）。"""
        group = self.store.group(group_id)
        if not group:
            return
        game_key = str(group.get("game_key") or "")
        gm_uid = str(group.get("gm_uid") or "")
        if not game_key or not gm_uid:
            return
        try:
            detail = await self.api.game_detail(game_key, gm_uid)
        except DiceFrameHTTPError as exc:
            if not self._web_binding_matches(group_id, game_key, gm_uid):
                return
            stale_binding = (
                exc.code in {"GAME_NOT_FOUND", "BOT_ACTOR_INVALID"}
                or exc.status == 404
                or (exc.status == 403 and str(exc) == "Bot 代表玩家无效")
            )
            if stale_binding:
                failures = self._web_sync_failures.get(group_id, 0) + 1
                self._web_sync_failures[group_id] = failures
                if failures >= _STALE_BINDING_FAILURE_LIMIT:
                    await self._unbind_stale_group(
                        group_id, game_key, code=exc.code or "-", status=exc.status or "-",
                    )
                    return
                self.logger.warning(
                    "Web 同步绑定校验失败（%d/%d）: group=%s game=%s code=%s status=%s",
                    failures, _STALE_BINDING_FAILURE_LIMIT,
                    group_id, game_key, exc.code or "-", exc.status or "-",
                )
                return
            self.logger.warning("Web 同步轮询 game_detail 失败: %s", game_key, exc_info=True)
            return
        except Exception:
            self.logger.warning("Web 同步轮询 game_detail 失败: %s", game_key, exc_info=True)
            return
        if not self._web_binding_matches(group_id, game_key, gm_uid):
            return
        self._web_sync_failures.pop(group_id, None)
        if not isinstance(detail, dict):
            return

        # Every QQ group has an independent delivery cursor. A reset may
        # keep the same game key while returning its round counter to one.
        sync_key = self._web_sync_key(group_id, game_key)
        run_id = str(detail.get("run_id") or "")
        previous_run = self._web_sync_run_ids.get(sync_key)
        if previous_run is not None and previous_run != run_id:
            self._clear_web_sync_cursor(sync_key)
        self._web_sync_run_ids[sync_key] = run_id
        recap = detail.get("recap") or {}
        seen = self._web_sync_seen_actions.setdefault(sync_key, set())

        pending = recap.get("pending_actions") if isinstance(recap.get("pending_actions"), list) else []
        for action in pending:
            if not isinstance(action, dict):
                continue
            sig = str(action.get("signature") or "")
            if not sig or sig in seen:
                continue
            try:
                await self._send_web_action_to_group(group_id, action)
                seen.add(sig)
            except Exception:
                self.logger.warning("Web 同步实时转发行动失败: group=%s sig=%s", group_id, sig, exc_info=True)

        pending_luck = detail.get("pending_luck_decisions") if isinstance(detail.get("pending_luck_decisions"), list) else []
        seen_luck = self._web_sync_seen_luck.setdefault(sync_key, set())
        current_luck_ids = {
            str(check.get("check_id") or "")
            for check in pending_luck
            if isinstance(check, dict) and str(check.get("check_id") or "")
        }
        seen_luck.intersection_update(current_luck_ids)
        if not self._group_action_inflight.get(game_key):
            for check in pending_luck:
                if not isinstance(check, dict):
                    continue
                check_id = str(check.get("check_id") or "")
                if not check_id or check_id in seen_luck:
                    continue
                language = self._group_language(group)
                try:
                    await self._send_group_text(
                        group_id,
                        "\n".join(luck_prompt_lines([check], language, command_prefix="@我")),
                    )
                    seen_luck.add(check_id)
                except Exception:
                    self.logger.warning("Web 同步幸运选择提示失败: group=%s check=%s", group_id, check_id, exc_info=True)

        await self._sync_pending_payments(group_id, game_key, detail)
        await self._sync_scene_image(group_id, game_key, detail)
        await self._sync_manual_roll_requests(group_id, game_key, gm_uid, group)
        await self._sync_table_speech(group_id, game_key, gm_uid, group)

        current_round = int(detail.get("round_number") or 0)
        last = self._web_sync_last_round.get(sync_key)
        if last is None:
            self._web_sync_last_round[sync_key] = current_round
            self.logger.info("Web 同步基线: game=%s round=%d（之后网页推进新轮将转发到群）", game_key, current_round)
            return
        if current_round < last:
            # GM rollback moved round counter backwards; align cursor so next round pushes cleanly.
            self._web_sync_last_round[sync_key] = current_round
            seen.clear()
            self._web_sync_seen_luck.pop(sync_key, None)
            return
        if current_round == last or self._group_action_inflight.get(game_key):
            return
        self.logger.info("Web 同步检测到新轮: game=%s round=%d，转发到群 %s", game_key, current_round, group_id)
        rounds = recap.get("recent_rounds") if isinstance(recap.get("recent_rounds"), list) else []
        if not rounds:
            return
        latest = rounds[-1] if isinstance(rounds[-1], dict) else {}
        try:
            await self._send_web_round_to_group(group_id, latest, current_round, seen, quick_actions=detail.get("quick_actions"))
        except Exception:
            self.logger.warning("Web 同步转发到群失败: group=%s round=%s", group_id, current_round, exc_info=True)
            return
        self._web_sync_last_round[sync_key] = current_round
        seen.clear()
        self._web_sync_seen_luck.pop(sync_key, None)

    async def _handle_sse_revoked(
        self,
        group_id: str,
        game_key: str,
        gm_uid: str,
        payload: dict[str, Any],
    ) -> None:
        if not self._web_binding_matches(group_id, game_key, gm_uid):
            return
        code = str(payload.get("error_code") or payload.get("code") or "")
        if code in {"GAME_NOT_FOUND", "BOT_ACTOR_INVALID"}:
            await self._unbind_stale_group(
                group_id, game_key, code=code, status=payload.get("status") or "-",
            )

    async def _unbind_stale_group(
        self,
        group_id: str,
        game_key: str,
        *,
        code: str = "-",
        status: Any = "-",
    ) -> None:
        await self.store.unbind_group(group_id)
        self._web_sync_failures.pop(group_id, None)
        sync_key = self._web_sync_key(group_id, game_key)
        self._clear_web_sync_cursor(sync_key)
        self._web_sync_run_ids.pop(sync_key, None)
        self.logger.warning(
            "Web 同步绑定已失效并自动解除: group=%s game=%s code=%s status=%s",
            group_id, game_key, code, status,
        )

    def _clear_web_sync_cursor(self, sync_key: str) -> None:
        for attr in (
            "_web_sync_last_round",
            "_web_sync_seen_actions",
            "_web_sync_seen_luck",
            "_web_sync_seen_payments",
            "_web_sync_scene_images",
            "_web_sync_seen_roll_requests",
            "_web_sync_speech_cursors",
            "_web_sync_seen_speech_ids",
        ):
            cache = getattr(self, attr, None)
            if isinstance(cache, dict):
                cache.pop(sync_key, None)

    async def _sync_manual_roll_requests(
        self,
        group_id: str,
        game_key: str,
        gm_uid: str,
        group: dict[str, Any],
    ) -> None:
        list_fn = getattr(self.api, "roll_requests", None)
        if not callable(list_fn):
            return
        seen_map = getattr(self, "_web_sync_seen_roll_requests", None)
        if not isinstance(seen_map, dict):
            return
        try:
            listing = await list_fn(game_key, gm_uid)
        except Exception:
            self.logger.warning("Web 同步手动检定列表失败: group=%s game=%s", group_id, game_key, exc_info=True)
            return
        if not self._web_binding_matches(group_id, game_key, gm_uid):
            return
        requests = listing.get("requests") if isinstance(listing, dict) and isinstance(listing.get("requests"), list) else []
        sync_key = self._web_sync_key(group_id, game_key)
        if sync_key not in seen_map:
            seen_map[sync_key] = {
                str(req.get("id") or "")
                for req in requests
                if isinstance(req, dict) and str(req.get("id") or "")
            }
            return
        seen = seen_map[sync_key]
        language = self._group_language(group)
        english = bridge_is_english(language)
        roll_cmd = "@me rollcheck" if english else "@我 投检定"
        for req in requests:
            if not isinstance(req, dict):
                continue
            req_id = str(req.get("id") or "")
            if not req_id or req_id in seen:
                continue
            if str(req.get("status") or "") != "pending" or str(req.get("source") or "") == "quick":
                seen.add(req_id)
                continue
            if str(req.get("visibility") or "party") == "private":
                seen.add(req_id)
                continue
            try:
                await self._send_group_text(
                    group_id,
                    format_manual_roll_prompt(req, language, command=roll_cmd),
                )
                seen.add(req_id)
            except Exception:
                self.logger.warning("Web 同步手动检定通知失败: group=%s req=%s", group_id, req_id, exc_info=True)

    async def _sync_table_speech(
        self,
        group_id: str,
        game_key: str,
        gm_uid: str,
        group: dict[str, Any],
    ) -> None:
        speech_fn = getattr(self.api, "table_speech", None)
        if not callable(speech_fn):
            return
        cursors = getattr(self, "_web_sync_speech_cursors", None)
        seen_ids_map = getattr(self, "_web_sync_seen_speech_ids", None)
        if not isinstance(cursors, dict) or not isinstance(seen_ids_map, dict):
            return
        sync_key = self._web_sync_key(group_id, game_key)
        prev_cursor = cursors.get(sync_key)
        try:
            data = await speech_fn(game_key, gm_uid, since=prev_cursor or "")
        except Exception:
            self.logger.warning("Web 同步桌边发言失败: group=%s game=%s", group_id, game_key, exc_info=True)
            return
        if not self._web_binding_matches(group_id, game_key, gm_uid):
            return
        if not isinstance(data, dict):
            return
        new_cursor = str(data.get("cursor") or "")
        utterances = data.get("utterances") if isinstance(data.get("utterances"), list) else []
        seen_ids = seen_ids_map.setdefault(sync_key, set())
        if prev_cursor is None:
            for item in utterances:
                if isinstance(item, dict) and str(item.get("id") or ""):
                    seen_ids.add(str(item["id"]))
            cursors[sync_key] = new_cursor
            return
        language = self._group_language(group)
        for item in utterances:
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or "")
            if item_id and item_id in seen_ids:
                continue
            if str(item.get("audience") or "table") != "table":
                if item_id:
                    seen_ids.add(item_id)
                continue
            if not str(item.get("text") or "").strip():
                if item_id:
                    seen_ids.add(item_id)
                continue
            try:
                await self._send_group_text(group_id, format_table_speech_line(item, language))
                if item_id:
                    seen_ids.add(item_id)
            except Exception:
                self.logger.warning("Web 同步桌边发言转发失败: group=%s id=%s", group_id, item_id, exc_info=True)
                return
        if new_cursor:
            cursors[sync_key] = new_cursor

    async def _sync_pending_payments(self, group_id: str, game_key: str, detail: dict) -> None:
        """Prompt only the QQ identity bound to a pending payer proposal.

        ``economy_proposals`` is already the server's viewer-filtered payment
        contract.  The group poll uses the GM actor to observe new proposals,
        but never forwards proposal fields into the group: the payer receives
        a fresh actor-scoped private projection instead.
        """

        proposals = detail.get("economy_proposals")
        if not isinstance(proposals, list):
            return
        seen = self._web_sync_seen_payments.setdefault(self._web_sync_key(group_id, game_key), set())
        current: set[str] = set()
        for proposal in proposals:
            if (
                not isinstance(proposal, dict)
                or str(proposal.get("status") or "") != "pending"
                or str(proposal.get("approval_policy") or "") != "payer"
            ):
                continue
            payer_uid = str(proposal.get("payer_uid") or "")
            proposal_id = str(proposal.get("id") or "")
            if not payer_uid or not proposal_id:
                continue
            for platform_user_id in self._platform_users_for_actor(group_id, game_key, payer_uid):
                signature = f"{proposal_id}:{platform_user_id}"
                current.add(signature)
                if signature in seen:
                    continue
                try:
                    await self._send_private_payment_prompt(platform_user_id, game_key, payer_uid)
                except Exception:
                    self.logger.warning(
                        "Web 同步支付私聊提示失败: group=%s payment=%s user=%s",
                        group_id, proposal_id, platform_user_id, exc_info=True,
                    )
                    continue
                seen.add(signature)
        seen.intersection_update(current)

    def _platform_users_for_actor(self, group_id: str, game_key: str, actor_uid: str) -> list[str]:
        """Return only bindings from this QQ group for the requested actor."""

        prefix = f"{group_id}:"
        players = getattr(self.store, "players", {})
        if not isinstance(players, dict):
            return []
        return [
            key[len(prefix):]
            for key, binding in players.items()
            if key.startswith(prefix)
            and isinstance(binding, dict)
            and str(binding.get("game_key") or "") == game_key
            and str(binding.get("user_id") or "") == actor_uid
            and key[len(prefix):]
        ]

    async def _send_private_payment_prompt(self, platform_user_id: str, game_key: str, actor_uid: str) -> None:
        """Use the payer's own projection so private proposal fields stay private."""

        delivered = await self._send_payment_list_private(platform_user_id, game_key, actor_uid, announce=False)
        if not delivered:
            raise RuntimeError("private payment prompt delivery failed")

    async def _sync_scene_image(self, group_id: str, game_key: str, detail: dict) -> None:
        reference = detail.get("scene_image")
        if not isinstance(reference, dict):
            reference = {}
        signature = json.dumps(reference, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        sync_key = self._web_sync_key(group_id, game_key)
        previous = self._web_sync_scene_images.get(sync_key)
        if previous is None:
            self._web_sync_scene_images[sync_key] = signature
            return
        if previous == signature:
            return
        try:
            await self._send_scene_image_update(group_id, game_key)
        except Exception:
            self.logger.warning("Web 同步场景图提示失败: group=%s", group_id, exc_info=True)
            return
        self._web_sync_scene_images[sync_key] = signature

    @staticmethod
    def _web_sync_key(group_id: str, game_key: str) -> str:
        return f"{group_id}:{game_key}"

    def _web_binding_matches(self, group_id: str, game_key: str, gm_uid: str) -> bool:
        current = self.store.group(group_id) or {}
        return str(current.get("game_key") or "") == game_key and str(current.get("gm_uid") or "") == gm_uid

    async def _send_scene_image_update(self, group_id: str, game_key: str) -> None:
        group = self.store.group(group_id) or {}
        if str(group.get("game_key") or "") != game_key:
            raise ValueError("group binding changed during scene sync")
        gm_uid = str(group.get("gm_uid") or "")
        image = await self.api.download_scene_image(
            game_key, gm_uid, self.card_dir,
        )
        await self._reply_delay()
        if not self._web_binding_matches(group_id, game_key, gm_uid):
            raise ValueError("group binding changed before scene delivery")
        await self.sender.send_group_image(group_id, str(image))

    async def _send_web_action_to_group(self, group_id: str, action: dict) -> None:
        """网页玩家行动实时转发：纯文本「角色名：行动」，像群友发言。"""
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
        actions = round_entry.get("actions") or []
        for action in actions:
            if not isinstance(action, dict):
                continue
            sig = str(action.get("signature") or "")
            if sig and sig not in seen:
                await self._send_web_action_to_group(group_id, action)
                seen.add(sig)
        await self._send_round_summary_card(
            group_id,
            round_number,
            str(round_entry.get("gm_response") or ""),
            round_entry.get("state_changes"),
            quick_actions=quick_actions,
        )
