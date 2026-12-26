"""Platform-neutral game projection diffing and standardized push sinks.

Any chat platform adapter (QQ, Discord, Telegram, Slack, Matrix, etc.) can pair
``BridgeProjectionSyncer`` with ``BridgeSyncCoordinator`` (SSE + poll fallback)
and a ``BridgeSyncSink`` implementation:

* ``BridgeProjectionSyncer`` owns all authoritative state-diffing invariants:
  per-stream cursors, ``run_id`` reset detection, TOCTOU rebind guards,
  delivery-failure retry semantics, stale-binding eviction, SSE revocation
  handling, and privacy-scoped filtering (payer-only payments, public-only
  table speech, party-only manual roll checks).
* ``BridgeSyncSink`` owns only platform-specific presentation & delivery
  (e.g. QQ PNG cards, Discord Embeds + Buttons, Telegram Markdown + Inline
  Keyboards). ``TextBridgeSyncSink`` provides a ready-to-use default sink so
  minimal adapters only need ``send_stream_text`` / ``send_private_text``.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from src.bots.bridge_core.errors import DiceFrameHTTPError
from src.bots.bridge_core.language import bridge_language
from src.bots.bridge_core.presenters import (
    command_example,
    format_manual_roll_prompt,
    format_table_speech_line,
    luck_prompt_lines,
    payment_line,
    text_contains_summary_line,
)
from src.bots.bridge_core.roll_selection import is_roll_visible_in_channel
from src.localization.messages import t

DEFAULT_STALE_BINDING_FAILURE_LIMIT = 3

_active_sync_guard: ContextVar[Callable[[], bool] | None] = ContextVar(
    "diceframe_active_sync_guard",
    default=None,
)


def active_sync_binding_valid() -> bool:
    """Return False if the currently executing projection sync was invalidated by rebind/unbind."""
    guard = _active_sync_guard.get()
    return True if guard is None else bool(guard())


def sync_stream_key(stream_id: str, game_key: str) -> str:
    return f"{stream_id}:{game_key}"


@dataclass
class SyncCursorState:
    """Mutable per-stream delivery cursors shared across SSE and poll ticks."""

    last_round: dict[str, int] = field(default_factory=dict)
    seen_actions: dict[str, set[str]] = field(default_factory=dict)
    seen_luck: dict[str, set[str]] = field(default_factory=dict)
    seen_payments: dict[str, set[str]] = field(default_factory=dict)
    scene_images: dict[str, str] = field(default_factory=dict)
    seen_roll_requests: dict[str, set[str]] | None = field(default_factory=dict)
    speech_cursors: dict[str, str] | None = field(default_factory=dict)
    seen_speech_ids: dict[str, set[str]] | None = field(default_factory=dict)
    run_ids: dict[str, str] = field(default_factory=dict)
    failures: dict[str, int] = field(default_factory=dict)

    def clear_stream(self, sync_key: str) -> None:
        for cache in (
            self.last_round,
            self.seen_actions,
            self.seen_luck,
            self.seen_payments,
            self.scene_images,
            self.seen_roll_requests,
            self.speech_cursors,
            self.seen_speech_ids,
        ):
            if isinstance(cache, dict):
                cache.pop(sync_key, None)


@runtime_checkable
class BridgeSyncSink(Protocol):
    """Platform-specific renderer and delivery callbacks for pushed game events."""

    async def on_web_action(
        self, stream_id: str, game_key: str, action: dict[str, Any], language: str,
    ) -> None: ...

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
    ) -> None: ...

    async def on_rounds_missed(
        self,
        stream_id: str,
        game_key: str,
        from_round: int,
        to_round: int,
        language: str,
    ) -> None: ...

    async def on_luck_prompt(
        self, stream_id: str, game_key: str, check: dict[str, Any], language: str,
    ) -> None: ...

    async def on_private_payment_prompt(
        self, platform_user_id: str, game_key: str, payer_uid: str,
    ) -> None: ...

    async def on_scene_image_changed(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        scene_image: dict[str, Any],
        language: str,
    ) -> None: ...

    async def on_manual_roll_prompt(
        self, stream_id: str, game_key: str, request: dict[str, Any], language: str,
    ) -> None: ...

    async def on_table_speech(
        self, stream_id: str, game_key: str, utterance: dict[str, Any], language: str,
    ) -> None: ...


class BaseBridgeSyncSink:
    """No-op base sink allowing adapters to override only the events they care about."""

    async def on_web_action(
        self, stream_id: str, game_key: str, action: dict[str, Any], language: str,
    ) -> None:
        return None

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
        return None

    async def on_rounds_missed(
        self,
        stream_id: str,
        game_key: str,
        from_round: int,
        to_round: int,
        language: str,
    ) -> None:
        return None

    async def on_luck_prompt(
        self, stream_id: str, game_key: str, check: dict[str, Any], language: str,
    ) -> None:
        return None

    async def on_private_payment_prompt(
        self, platform_user_id: str, game_key: str, payer_uid: str,
    ) -> None:
        return None

    async def on_scene_image_changed(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        scene_image: dict[str, Any],
        language: str,
    ) -> None:
        return None

    async def on_manual_roll_prompt(
        self, stream_id: str, game_key: str, request: dict[str, Any], language: str,
    ) -> None:
        return None

    async def on_table_speech(
        self, stream_id: str, game_key: str, utterance: dict[str, Any], language: str,
    ) -> None:
        return None


class TextBridgeSyncSink(BaseBridgeSyncSink):
    """Ready-to-use text/image sink for Discord, Telegram, Slack, or CLI adapters.

    Adapters can use this directly for instant text + image sync, or subclass it
    and override individual methods (such as ``on_manual_roll_prompt`` or
    ``on_round_advanced``) to render native embeds or interactive buttons.
    """

    def __init__(
        self,
        *,
        send_stream_text: Callable[[str, str], Awaitable[Any]],
        send_private_text: Callable[[str, str], Awaitable[Any]] | None = None,
        send_stream_image: Callable[[str, str, str], Awaitable[Any]] | None = None,
        api: Any = None,
        asset_dir: Path | None = None,
        command_prefix: str = "/df",
        local_action_sources: Iterable[str] = ("bridge",),
        binding_matches: Callable[[str, str, str], bool] | None = None,
    ) -> None:
        self._send_stream_text = send_stream_text
        self._send_private_text = send_private_text
        self._send_stream_image = send_stream_image
        self._api = api
        self._asset_dir = asset_dir
        self._command_prefix = str(command_prefix or "/df").strip() or "/df"
        self._local_action_sources = frozenset(str(s) for s in local_action_sources if str(s))
        self._binding_matches = binding_matches

    async def on_web_action(
        self, stream_id: str, game_key: str, action: dict[str, Any], language: str,
    ) -> None:
        if not active_sync_binding_valid():
            return
        if str(action.get("source") or "") in self._local_action_sources:
            return
        text = str(action.get("text") or "").strip()
        if not text:
            return
        name = str(
            action.get("character_name")
            or t("bots.bridge_core.projection_sync.default_adventurer", language)
        )
        await self._send_stream_text(
            stream_id,
            t("bots.bridge_core.projection_sync.web_action_line", language, name=name, text=text),
        )

    async def on_rounds_missed(
        self,
        stream_id: str,
        game_key: str,
        from_round: int,
        to_round: int,
        language: str,
    ) -> None:
        if not active_sync_binding_valid():
            return
        recap_cmd = command_example("recap", command_prefix=self._command_prefix)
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
        await self._send_stream_text(stream_id, text)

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
        if not active_sync_binding_valid():
            return
        actions = round_entry.get("actions") if isinstance(round_entry.get("actions"), list) else []
        for action in actions:
            if not active_sync_binding_valid():
                return
            if not isinstance(action, dict):
                continue
            sig = str(action.get("signature") or "")
            if sig and sig not in seen_actions:
                await self.on_web_action(stream_id, game_key, action, language)
                if not active_sync_binding_valid():
                    return
                seen_actions.add(sig)

        narration = str(round_entry.get("gm_response") or "").strip()
        lines: list[str] = []
        if round_number:
            lines.append(t("bots.bridge_core.projection_sync.round_header", language, round=round_number))
        if narration:
            lines.append(narration)
        changes = round_entry.get("state_changes") if isinstance(round_entry.get("state_changes"), list) else []
        for change in changes:
            text = str(change or "").strip()
            if text and not text_contains_summary_line(narration, text):
                lines.append(text)
        if isinstance(quick_actions, list):
            items = [str(item).strip() for item in quick_actions[:4] if str(item).strip()]
            if items:
                lines.append(
                    t(
                        "bots.bridge_core.projection_sync.quick_actions_line",
                        language,
                        actions=" / ".join(items),
                    )
                )
        if lines and active_sync_binding_valid():
            await self._send_stream_text(stream_id, "\n".join(lines))

    async def on_luck_prompt(
        self, stream_id: str, game_key: str, check: dict[str, Any], language: str,
    ) -> None:
        if not active_sync_binding_valid():
            return
        text = "\n".join(luck_prompt_lines([check], language, command_prefix=self._command_prefix))
        await self._send_stream_text(stream_id, text)

    async def on_private_payment_prompt(
        self, platform_user_id: str, game_key: str, payer_uid: str,
    ) -> None:
        if self._send_private_text is None or self._api is None or not active_sync_binding_valid():
            return
        detail_fn = getattr(self._api, "detail", None) or getattr(self._api, "game_detail", None)
        if not callable(detail_fn):
            return
        detail = await detail_fn(game_key, payer_uid)
        if not active_sync_binding_valid():
            return
        language = bridge_language((detail or {}).get("language"))
        raw = (detail or {}).get("economy_proposals")
        proposals = [
            item for item in (raw if isinstance(raw, list) else [])
            if isinstance(item, dict)
            and str(item.get("status", "pending")) == "pending"
            and str(item.get("payer_uid") or item.get("uid") or "") == payer_uid
        ]
        if not proposals:
            return
        lines = [t("bots.bridge_core.projection_sync.payment_dm_header", language)]
        for idx, item in enumerate(proposals, 1):
            lines.append(payment_line(item, idx, language))
        first_ref = int(proposals[0].get("sequence", 1) or 1)
        lines.append(
            t(
                "bots.bridge_core.projection_sync.payment_dm_footer",
                language,
                confirm_cmd=command_example(f"confirm pay {first_ref}", command_prefix=self._command_prefix),
                reject_cmd=command_example(f"reject pay {first_ref}", command_prefix=self._command_prefix),
            )
        )
        if not active_sync_binding_valid():
            return
        await self._send_private_text(platform_user_id, "\n".join(lines))

    async def on_scene_image_changed(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        scene_image: dict[str, Any],
        language: str,
    ) -> None:
        if self._send_stream_image is None or self._api is None or self._asset_dir is None:
            return
        if not active_sync_binding_valid():
            raise ValueError("stream binding changed before scene fetch")
        download_fn = getattr(self._api, "download_scene_image", None)
        if not callable(download_fn):
            return
        image_path = await download_fn(game_key, gm_uid, self._asset_dir)
        if not active_sync_binding_valid() or (
            self._binding_matches is not None and not self._binding_matches(stream_id, game_key, gm_uid)
        ):
            raise ValueError("stream binding changed before scene delivery")
        await self._send_stream_image(stream_id, str(image_path), "")

    async def on_manual_roll_prompt(
        self, stream_id: str, game_key: str, request: dict[str, Any], language: str,
    ) -> None:
        if not active_sync_binding_valid():
            return
        cmd = command_example("rollcheck", command_prefix=self._command_prefix)
        await self._send_stream_text(
            stream_id,
            format_manual_roll_prompt(request, language, command=cmd),
        )

    async def on_table_speech(
        self, stream_id: str, game_key: str, utterance: dict[str, Any], language: str,
    ) -> None:
        if not active_sync_binding_valid():
            return
        await self._send_stream_text(stream_id, format_table_speech_line(utterance, language))


class BridgeProjectionSyncer:
    """Authoritative game-to-chat projection differ reusable across all chat platforms."""

    def __init__(
        self,
        api: Any,
        store: Any,
        sink: BridgeSyncSink,
        *,
        state: SyncCursorState | None = None,
        is_action_inflight: Callable[[str], bool] | None = None,
        stale_binding_failure_limit: int = DEFAULT_STALE_BINDING_FAILURE_LIMIT,
        logger: logging.Logger | None = None,
    ) -> None:
        self.api = api
        self.store = store
        self.sink = sink
        self.state = state or SyncCursorState()
        self._is_action_inflight = is_action_inflight or (lambda _game_key: False)
        self.stale_binding_failure_limit = max(1, int(stale_binding_failure_limit))
        self.logger = logger or logging.getLogger("trpg.bridge.projection_sync")

    async def sync_all(self) -> None:
        groups = getattr(self.store, "groups", None)
        if not isinstance(groups, dict):
            return
        for stream_id in list(groups.keys()):
            await self.sync_stream(str(stream_id))

    async def sync_stream(self, stream_id: str) -> None:
        """Diff and deliver all unseen updates for one bound stream."""
        token = self.binding_token(stream_id)
        if token is None:
            return
        group = self.store.group(stream_id) or {}
        game_key, gm_uid, _ = token
        detail_fn = getattr(self.api, "game_detail", None) or getattr(self.api, "detail", None)
        if not callable(detail_fn):
            return
        guard_token = _active_sync_guard.set(lambda: self.binding_token(stream_id) == token)
        try:
            await self._sync_stream_locked(stream_id, token, group, detail_fn)
        finally:
            _active_sync_guard.reset(guard_token)

    async def _sync_stream_locked(
        self,
        stream_id: str,
        token: tuple[str, str, str],
        group: dict[str, Any],
        detail_fn: Callable[[str, str], Awaitable[Any]],
    ) -> None:
        game_key, gm_uid, _ = token
        try:
            detail = await detail_fn(game_key, gm_uid)
        except DiceFrameHTTPError as exc:
            if not self._token_valid(stream_id, token):
                return
            legacy_invalid_actor = t("webui.access_control.bot_actor_invalid", "zh-CN")
            stale_binding = (
                exc.code in {"GAME_NOT_FOUND", "BOT_ACTOR_INVALID"}
                or exc.status == 404
                or (exc.status == 403 and str(exc) == legacy_invalid_actor)
            )
            if stale_binding:
                failures = self.state.failures.get(stream_id, 0) + 1
                self.state.failures[stream_id] = failures
                if failures >= self.stale_binding_failure_limit:
                    await self._unbind_stale_stream(
                        stream_id, game_key, code=exc.code or "-", status=exc.status or "-",
                    )
                    return
                self.logger.warning(
                    "Projection sync binding check failed (%d/%d): stream=%s game=%s code=%s status=%s",
                    failures,
                    self.stale_binding_failure_limit,
                    stream_id,
                    game_key,
                    exc.code or "-",
                    exc.status or "-",
                )
                return
            self.logger.warning("Projection sync detail fetch failed: %s", game_key, exc_info=True)
            return
        except Exception:
            self.logger.warning("Projection sync detail fetch failed: %s", game_key, exc_info=True)
            return

        if not self._token_valid(stream_id, token):
            return
        self.state.failures.pop(stream_id, None)
        if not isinstance(detail, dict):
            return

        sync_key = sync_stream_key(stream_id, game_key)
        run_id = str(detail.get("run_id") or "")
        previous_run = self.state.run_ids.get(sync_key)
        if previous_run is not None and previous_run != run_id:
            self.state.clear_stream(sync_key)
        self.state.run_ids[sync_key] = run_id

        language = bridge_language(group.get("language"))
        recap = detail.get("recap") if isinstance(detail.get("recap"), dict) else {}
        seen = self.state.seen_actions.setdefault(sync_key, set())

        pending = recap.get("pending_actions") if isinstance(recap.get("pending_actions"), list) else []
        for action in pending:
            if not self._token_valid(stream_id, token):
                return
            if not isinstance(action, dict):
                continue
            sig = str(action.get("signature") or "")
            if not sig or sig in seen:
                continue
            try:
                await self.sink.on_web_action(stream_id, game_key, action, language)
            except Exception:
                self.logger.warning(
                    "Projection sync web action delivery failed: stream=%s sig=%s",
                    stream_id, sig, exc_info=True,
                )
                continue
            if not self._token_valid(stream_id, token):
                return
            seen.add(sig)

        if not self._token_valid(stream_id, token):
            return
        pending_luck = (
            detail.get("pending_luck_decisions")
            if isinstance(detail.get("pending_luck_decisions"), list) else []
        )
        seen_luck = self.state.seen_luck.setdefault(sync_key, set())
        current_luck_ids = {
            str(check.get("check_id") or "")
            for check in pending_luck
            if isinstance(check, dict) and str(check.get("check_id") or "")
        }
        seen_luck.intersection_update(current_luck_ids)
        if not self._is_action_inflight(game_key):
            for check in pending_luck:
                if not self._token_valid(stream_id, token):
                    return
                if not isinstance(check, dict):
                    continue
                check_id = str(check.get("check_id") or "")
                if not check_id or check_id in seen_luck:
                    continue
                try:
                    await self.sink.on_luck_prompt(stream_id, game_key, check, language)
                except Exception:
                    self.logger.warning(
                        "Projection sync luck prompt failed: stream=%s check=%s",
                        stream_id, check_id, exc_info=True,
                    )
                    continue
                if not self._token_valid(stream_id, token):
                    return
                seen_luck.add(check_id)

        if not self._token_valid(stream_id, token):
            return
        await self.sync_pending_payments(stream_id, game_key, detail, expected_token=token)
        if not self._token_valid(stream_id, token):
            return
        await self.sync_scene_image(stream_id, game_key, detail, gm_uid=gm_uid, language=language, expected_token=token)
        if not self._token_valid(stream_id, token):
            return
        await self.sync_manual_roll_requests(stream_id, game_key, gm_uid, language=language, expected_token=token)
        if not self._token_valid(stream_id, token):
            return
        await self.sync_table_speech(stream_id, game_key, gm_uid, language=language, expected_token=token)
        if not self._token_valid(stream_id, token):
            return

        current_round = int(detail.get("round_number") or 0)
        last = self.state.last_round.get(sync_key)
        if last is None:
            self.state.last_round[sync_key] = current_round
            self.logger.info(
                "Projection sync baseline established: stream=%s game=%s round=%d",
                stream_id, game_key, current_round,
            )
            return
        if current_round < last:
            self.state.last_round[sync_key] = current_round
            seen.clear()
            self.state.seen_luck.pop(sync_key, None)
            return
        if current_round == last or self._is_action_inflight(game_key):
            return

        rounds = recap.get("recent_rounds") if isinstance(recap.get("recent_rounds"), list) else []
        pending_rounds, round_offset = self._extract_pending_rounds(
            rounds, last=last, current_round=current_round,
        )
        if not pending_rounds:
            return

        target_completed = current_round - round_offset
        expected_next = (last - round_offset) + 1
        missed_fn = getattr(self.sink, "on_rounds_missed", None)
        for idx, (round_no, entry) in enumerate(pending_rounds):
            if not self._token_valid(stream_id, token):
                return
            if round_no > expected_next:
                if callable(missed_fn):
                    try:
                        await missed_fn(stream_id, game_key, expected_next, round_no - 1, language)
                    except Exception:
                        self.logger.warning(
                            "Projection sync missed-rounds notice failed: stream=%s range=%s..%s",
                            stream_id, expected_next, round_no - 1, exc_info=True,
                        )
                        return
                if not self._token_valid(stream_id, token):
                    return
                self.state.last_round[sync_key] = (round_no - 1) + round_offset
                expected_next = round_no

            is_latest_delivered = idx == len(pending_rounds) - 1 and round_no == target_completed
            try:
                await self.sink.on_round_advanced(
                    stream_id,
                    game_key,
                    round_no,
                    entry,
                    seen,
                    quick_actions=detail.get("quick_actions") if is_latest_delivered else None,
                    language=language,
                )
            except Exception:
                self.logger.warning(
                    "Projection sync round delivery failed: stream=%s round=%s",
                    stream_id, round_no, exc_info=True,
                )
                return
            if not self._token_valid(stream_id, token):
                return
            self.state.last_round[sync_key] = round_no + round_offset
            seen.clear()
            expected_next = round_no + 1

        if self._token_valid(stream_id, token):
            self.state.seen_luck.pop(sync_key, None)

    @staticmethod
    def _extract_pending_rounds(
        rounds: list[Any],
        *,
        last: int,
        current_round: int,
    ) -> tuple[list[tuple[int, dict[str, Any]]], int]:
        """Extract unsynced completed rounds in ascending order.

        In live ``GameInstance`` runs, ``finish_judgment`` records log entry
        ``round = N`` and immediately opens the next round ``round_number = N + 1``,
        so completed log rounds trail ``detail["round_number"]`` by 1
        (``round_offset = 1``). Legacy/synthetic projections where the latest
        entry carries ``round == current_round`` use ``round_offset = 0``.
        """
        if not rounds:
            return [], 0
        parsed: dict[int, dict[str, Any]] = {}
        for item in rounds:
            if not isinstance(item, dict):
                continue
            raw_round = item.get("round")
            if isinstance(raw_round, bool) or raw_round is None:
                continue
            try:
                round_no = int(raw_round)
            except (TypeError, ValueError):
                continue
            parsed[round_no] = item
        if parsed:
            max_entry_round = max(parsed)
            round_offset = 1 if max_entry_round == current_round - 1 else 0
            last_completed = last - round_offset
            target_completed = current_round - round_offset
            pending = [
                (round_no, entry)
                for round_no, entry in sorted(parsed.items(), key=lambda pair: pair[0])
                if last_completed < round_no <= target_completed
            ]
            return pending, round_offset
        latest = rounds[-1] if isinstance(rounds[-1], dict) else None
        return ([(current_round, latest)], 0) if latest is not None else ([], 0)

    async def handle_revoked(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        payload: dict[str, Any],
        *,
        expected_version: str | None = None,
    ) -> None:
        if not self.binding_matches(stream_id, game_key, gm_uid, expected_version=expected_version):
            return
        code = str(payload.get("error_code") or payload.get("code") or "")
        if code in {"GAME_NOT_FOUND", "BOT_ACTOR_INVALID"}:
            await self._unbind_stale_stream(
                stream_id, game_key, code=code, status=payload.get("status") or "-",
            )

    async def sync_pending_payments(
        self,
        stream_id: str,
        game_key: str,
        detail: dict[str, Any],
        *,
        expected_token: tuple[str, str, str] | None = None,
    ) -> None:
        """Notify only platform identities bound in ``stream_id`` for payer-approved proposals."""
        proposals = detail.get("economy_proposals")
        if not isinstance(proposals, list):
            return
        token = expected_token if expected_token is not None else self._token_for_game(stream_id, game_key)
        seen = self.state.seen_payments.setdefault(sync_stream_key(stream_id, game_key), set())
        current: set[str] = set()
        for proposal in proposals:
            if not self._token_valid(stream_id, token):
                return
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
            for platform_user_id in self.platform_users_for_actor(stream_id, game_key, payer_uid):
                if not self._token_valid(stream_id, token):
                    return
                signature = f"{proposal_id}:{platform_user_id}"
                current.add(signature)
                if signature in seen:
                    continue
                try:
                    await self.sink.on_private_payment_prompt(platform_user_id, game_key, payer_uid)
                except Exception:
                    self.logger.warning(
                        "Projection sync private payment prompt failed: stream=%s payment=%s user=%s",
                        stream_id, proposal_id, platform_user_id, exc_info=True,
                    )
                    continue
                if not self._token_valid(stream_id, token):
                    return
                seen.add(signature)
        if self._token_valid(stream_id, token):
            seen.intersection_update(current)

    async def sync_scene_image(
        self,
        stream_id: str,
        game_key: str,
        detail: dict[str, Any],
        *,
        gm_uid: str = "",
        language: str = "zh-CN",
        expected_token: tuple[str, str, str] | None = None,
    ) -> None:
        token = expected_token if expected_token is not None else self._token_for_game(stream_id, game_key)
        if not self._token_valid(stream_id, token):
            return
        reference = detail.get("scene_image")
        if not isinstance(reference, dict):
            reference = {}
        signature = json.dumps(
            reference, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str,
        )
        sync_key = sync_stream_key(stream_id, game_key)
        previous = self.state.scene_images.get(sync_key)
        if previous is None:
            self.state.scene_images[sync_key] = signature
            return
        if previous == signature:
            return
        resolved_gm = gm_uid or str((self.store.group(stream_id) or {}).get("gm_uid") or "")
        try:
            await self.sink.on_scene_image_changed(
                stream_id, game_key, resolved_gm, reference, language,
            )
        except Exception:
            self.logger.warning("Projection sync scene image failed: stream=%s", stream_id, exc_info=True)
            return
        if not self._token_valid(stream_id, token):
            return
        self.state.scene_images[sync_key] = signature

    async def sync_manual_roll_requests(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        *,
        language: str = "zh-CN",
        expected_token: tuple[str, str, str] | None = None,
    ) -> None:
        list_fn = getattr(self.api, "roll_requests", None)
        if not callable(list_fn) or not isinstance(self.state.seen_roll_requests, dict):
            return
        token = expected_token if expected_token is not None else self._token_for_game(stream_id, game_key)
        if not self._token_valid(stream_id, token):
            return
        try:
            listing = await list_fn(game_key, gm_uid)
        except Exception:
            self.logger.warning(
                "Projection sync manual roll list failed: stream=%s game=%s",
                stream_id, game_key, exc_info=True,
            )
            return
        if not self._token_valid(stream_id, token) or not self.binding_matches(stream_id, game_key, gm_uid):
            return
        requests = (
            listing.get("requests")
            if isinstance(listing, dict) and isinstance(listing.get("requests"), list) else []
        )
        sync_key = sync_stream_key(stream_id, game_key)
        if sync_key not in self.state.seen_roll_requests:
            self.state.seen_roll_requests[sync_key] = {
                str(req.get("id") or "")
                for req in requests
                if isinstance(req, dict) and str(req.get("id") or "")
            }
            return
        seen = self.state.seen_roll_requests[sync_key]
        for req in requests:
            if not self._token_valid(stream_id, token):
                return
            if not isinstance(req, dict):
                continue
            req_id = str(req.get("id") or "")
            if not req_id or req_id in seen:
                continue
            if (
                str(req.get("status") or "") != "pending"
                or str(req.get("source") or "") == "quick"
                or not is_roll_visible_in_channel(req, is_private_channel=False)
            ):
                seen.add(req_id)
                continue
            try:
                await self.sink.on_manual_roll_prompt(stream_id, game_key, req, language)
            except Exception:
                self.logger.warning(
                    "Projection sync manual roll prompt failed: stream=%s req=%s",
                    stream_id, req_id, exc_info=True,
                )
                continue
            if not self._token_valid(stream_id, token):
                return
            seen.add(req_id)

    async def sync_table_speech(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        *,
        language: str = "zh-CN",
        expected_token: tuple[str, str, str] | None = None,
    ) -> None:
        speech_fn = getattr(self.api, "table_speech", None)
        if (
            not callable(speech_fn)
            or not isinstance(self.state.speech_cursors, dict)
            or not isinstance(self.state.seen_speech_ids, dict)
        ):
            return
        token = expected_token if expected_token is not None else self._token_for_game(stream_id, game_key)
        if not self._token_valid(stream_id, token):
            return
        sync_key = sync_stream_key(stream_id, game_key)
        prev_cursor = self.state.speech_cursors.get(sync_key)
        try:
            data = await speech_fn(game_key, gm_uid, since=prev_cursor or "")
        except Exception:
            self.logger.warning(
                "Projection sync table speech fetch failed: stream=%s game=%s",
                stream_id, game_key, exc_info=True,
            )
            return
        if (
            not self._token_valid(stream_id, token)
            or not self.binding_matches(stream_id, game_key, gm_uid)
            or not isinstance(data, dict)
        ):
            return
        new_cursor = str(data.get("cursor") or "")
        utterances = data.get("utterances") if isinstance(data.get("utterances"), list) else []
        seen_ids = self.state.seen_speech_ids.setdefault(sync_key, set())
        if prev_cursor is None:
            for item in utterances:
                if isinstance(item, dict) and str(item.get("id") or ""):
                    seen_ids.add(str(item["id"]))
            self.state.speech_cursors[sync_key] = new_cursor
            return
        for item in utterances:
            if not self._token_valid(stream_id, token):
                return
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or "")
            if item_id and item_id in seen_ids:
                continue
            if str(item.get("audience") or "table") != "table" or not str(item.get("text") or "").strip():
                if item_id:
                    seen_ids.add(item_id)
                continue
            try:
                await self.sink.on_table_speech(stream_id, game_key, item, language)
            except Exception:
                self.logger.warning(
                    "Projection sync table speech delivery failed: stream=%s id=%s",
                    stream_id, item_id, exc_info=True,
                )
                return
            if not self._token_valid(stream_id, token):
                return
            if item_id:
                seen_ids.add(item_id)
        if new_cursor and self._token_valid(stream_id, token):
            self.state.speech_cursors[sync_key] = new_cursor

    def mark_round_delivered(self, stream_id: str, game_key: str, round_number: int) -> None:
        sync_key = sync_stream_key(stream_id, game_key)
        self.state.last_round[sync_key] = int(round_number)
        self.state.seen_actions.setdefault(sync_key, set()).clear()

    def mark_luck_seen(self, stream_id: str, game_key: str, check_ids: Iterable[str]) -> None:
        sync_key = sync_stream_key(stream_id, game_key)
        self.state.seen_luck.setdefault(sync_key, set()).update(
            str(cid) for cid in check_ids if str(cid)
        )

    def mark_local_speech(self, stream_id: str, game_key: str, utterance_id: str) -> None:
        if not utterance_id or not isinstance(self.state.seen_speech_ids, dict):
            return
        sync_key = sync_stream_key(stream_id, game_key)
        self.state.seen_speech_ids.setdefault(sync_key, set()).add(str(utterance_id))

    def clear_cursor(self, stream_id: str, game_key: str) -> None:
        self.state.clear_stream(sync_stream_key(stream_id, game_key))

    def binding_token(self, stream_id: str) -> tuple[str, str, str] | None:
        current = self.store.group(stream_id)
        if not isinstance(current, dict):
            return None
        game_key = str(current.get("game_key") or "").strip()
        gm_uid = str(current.get("gm_uid") or "").strip()
        if not game_key or not gm_uid:
            return None
        version = str(current.get("binding_version") or "").strip()
        return (game_key, gm_uid, version)

    def _token_for_game(self, stream_id: str, game_key: str) -> tuple[str, str, str] | None:
        token = self.binding_token(stream_id)
        if token is not None and token[0] == game_key:
            return token
        return None

    def _token_valid(self, stream_id: str, expected_token: tuple[str, str, str] | None) -> bool:
        if expected_token is None:
            return True
        return self.binding_token(stream_id) == expected_token

    def binding_matches(
        self,
        stream_id: str,
        game_key: str,
        gm_uid: str,
        *,
        expected_version: str | None = None,
    ) -> bool:
        current = self.store.group(stream_id) or {}
        if str(current.get("game_key") or "") != game_key or str(current.get("gm_uid") or "") != gm_uid:
            return False
        if expected_version is not None and str(current.get("binding_version") or "") != expected_version:
            return False
        return True

    def platform_users_for_actor(self, stream_id: str, game_key: str, actor_uid: str) -> list[str]:
        prefix = f"{stream_id}:"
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

    async def _unbind_stale_stream(
        self,
        stream_id: str,
        game_key: str,
        *,
        code: str = "-",
        status: Any = "-",
    ) -> None:
        await self.store.unbind_group(stream_id)
        self.state.failures.pop(stream_id, None)
        sync_key = sync_stream_key(stream_id, game_key)
        self.state.clear_stream(sync_key)
        self.state.run_ids.pop(sync_key, None)
        self.logger.warning(
            "Projection sync unbound stale stream: stream=%s game=%s code=%s status=%s",
            stream_id, game_key, code, status,
        )
