"""Platform-neutral BridgeProjectionSyncer + TextBridgeSyncSink tests.

Proves a non-QQ chat adapter (e.g. Discord or Telegram) can plug directly into
``src.bots.bridge_core`` with zero QQ/OneBot dependency and get real-time SSE
sync for rounds, manual roll checks, table speech, private payment prompts,
and custom interactive UI hooks (Embeds / Inline Keyboards).
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any

import pytest

from src.bots.bridge_core import (
    BaseBridgeSyncSink,
    BridgeInput,
    BridgeProjectionSyncer,
    BridgeServiceConfig,
    BridgeSyncCoordinator,
    DiceFrameBridgeService,
    DiceFrameClient,
    JsonBridgeStore,
    SseSyncConfig,
    TextBridgeSyncSink,
)
from tests.test_bot_chat_core_e2e_offline import FakeDiceFrameServer
from tests.test_onebot_transport_and_codec import _wait_until


@pytest.mark.asyncio
async def test_minimal_discord_or_telegram_adapter_works_with_text_sink_and_live_sse(
    tmp_path: Path,
) -> None:
    """A Discord/Telegram adapter only supplies send_stream_text / send_private_text."""
    server = FakeDiceFrameServer(language="en")
    await server.start()
    client = DiceFrameClient(server.base_url, server.bot_token)
    store = JsonBridgeStore(tmp_path / "discord_sessions.json")
    service = DiceFrameBridgeService(
        client,
        store,
        config=BridgeServiceConfig(command_prefix="/df", command_dedup_window_sec=0),
    )

    channel_messages: list[tuple[str, str]] = []
    dm_messages: list[tuple[str, str]] = []

    async def send_channel(stream_id: str, text: str) -> None:
        channel_messages.append((stream_id, text))

    async def send_dm(user_id: str, text: str) -> None:
        dm_messages.append((user_id, text))

    sink = TextBridgeSyncSink(
        send_stream_text=send_channel,
        send_private_text=send_dm,
        api=client,
        command_prefix="/df",
        local_action_sources=("discord",),
    )
    syncer = BridgeProjectionSyncer(client, store, sink)
    coord = BridgeSyncCoordinator(
        client,
        store,
        sync_stream=syncer.sync_stream,
        on_revoked=syncer.handle_revoked,
        config=SseSyncConfig(
            mode="auto",
            poll_interval_sec=60.0,
            sse_safety_poll_interval_sec=60.0,
            reconnect_base_sec=0.05,
            reconcile_interval_sec=0.05,
        ),
    )
    coord_task = asyncio.create_task(coord.run())

    try:
        # 1) Discord GM binds channel & player claims character
        bound = await service.handle(
            BridgeInput("discord-chan-42", "discord-gm", "/df bind game-dc bind-ok", platform="discord")
        )
        assert "Bound to DiceFrame game" in bound.replies[0]
        coord.notify_bindings_changed()
        await _wait_until(
            lambda: "discord-chan-42" in coord.connected_streams()
            and "discord-chan-42:game-dc" in syncer.state.last_round
        )

        joined = await service.handle(
            BridgeInput("discord-chan-42", "discord-player-1", "/df join 艾琳", platform="discord")
        )
        assert "Character claimed" in joined.replies[0]

        # 2) Pending payer economy proposal pushes via DM only (never into public channel!)
        server.push_sse("message", {"type": "refresh"}, event_id="r1.p0.a0.s2")
        await _wait_until(lambda: len(dm_messages) == 1)
        assert dm_messages[0][0] == "discord-player-1"
        assert "#7" in dm_messages[0][1]
        assert "/df confirm pay 7" in dm_messages[0][1]
        assert not any("渡船费" in msg for _, msg in channel_messages)

        # 3) WebUI GM creates a manual roll check -> pushed live into Discord channel
        server.roll_requests_list.append({
            "id": "mr-dc-1",
            "run_id": server.run_id,
            "source": "gm",
            "purpose": "check",
            "label": "Perception Check",
            "formula": "1d20",
            "target": 15,
            "comparison": "at_least",
            "visibility": "party",
            "target_uids": ["p-1"],
            "target_names": {"p-1": "艾琳"},
            "status": "pending",
            "results": {},
        })
        server.push_sse("message", {"type": "manual_roll_requests_changed"}, event_id="r1.p0.a0.s3")
        await _wait_until(
            lambda: any("Perception Check" in msg and "/df rollcheck" in msg for _, msg in channel_messages)
        )

        # 4) WebUI player speaks -> pushed live; private whisper is filtered out
        server.speech_utterances.extend([
            {
                "id": "utt-dc-priv",
                "actor_uid": "gm-1",
                "actor_name": "GM",
                "text": "Secret GM whisper",
                "mode": "in_character",
                "audience": "p-1",
                "round": 1,
            },
            {
                "id": "utt-dc-pub",
                "actor_uid": "gm-1",
                "actor_name": "GM",
                "text": "The lighthouse bell tolls twice.",
                "mode": "in_character",
                "audience": "table",
                "round": 1,
            },
        ])
        server.push_sse("message", {"type": "table_speech_changed"}, event_id="r1.p0.a0.s4")
        await _wait_until(
            lambda: any("The lighthouse bell tolls twice." in msg for _, msg in channel_messages)
        )
        assert not any("Secret GM whisper" in msg for _, msg in channel_messages)

        # 5) Local speech marked via syncer.mark_local_speech is not echoed back
        syncer.mark_local_speech("discord-chan-42", "game-dc", "utt-local-1")
        server.speech_utterances.append({
            "id": "utt-local-1",
            "actor_uid": "p-1",
            "actor_name": "艾琳",
            "text": "I spoke from Discord",
            "mode": "in_character",
            "audience": "table",
            "round": 1,
        })
        server.push_sse("message", {"type": "table_speech_changed"}, event_id="r1.p0.a0.s5")
        await asyncio.sleep(0.15)
        assert not any("I spoke from Discord" in msg for _, msg in channel_messages)
    finally:
        await coord.stop()
        coord_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await coord_task
        await client.close()
        await server.stop()


@pytest.mark.asyncio
async def test_custom_interactive_sink_receives_structured_payloads(tmp_path: Path) -> None:
    """Discord Embeds / Telegram Inline Keyboards receive raw structured events via BridgeSyncSink."""

    class InteractiveSink(BaseBridgeSyncSink):
        def __init__(self) -> None:
            self.roll_buttons: list[dict[str, Any]] = []
            self.round_embeds: list[tuple[int, str, list[str] | None]] = []

        async def on_manual_roll_prompt(
            self, stream_id: str, game_key: str, request: dict[str, Any], language: str,
        ) -> None:
            self.roll_buttons.append({
                "stream_id": stream_id,
                "request_id": request["id"],
                "dc": request.get("target"),
                "language": language,
            })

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
            self.round_embeds.append((round_number, str(round_entry.get("gm_response") or ""), quick_actions))

    store = JsonBridgeStore(tmp_path / "tg_sessions.json")
    await store.bind_group("tg-chat-9", "game-tg", "tg-gm", "gm-1", language="zh-CN")

    round_state = {"round": 1, "rolls": [], "recent": []}

    class FakeApi:
        async def game_detail(self, _gk: str, _actor: str) -> dict[str, Any]:
            return {
                "run_id": "run-tg",
                "round_number": round_state["round"],
                "recap": {"pending_actions": [], "recent_rounds": round_state["recent"]},
                "pending_luck_decisions": [],
                "economy_proposals": [],
                "scene_image": {},
                "quick_actions": ["推开铁门", "观察水渍"],
            }

        async def roll_requests(self, _gk: str, _actor: str) -> dict[str, Any]:
            return {"ok": True, "run_id": "run-tg", "requests": round_state["rolls"]}

    sink = InteractiveSink()
    syncer = BridgeProjectionSyncer(FakeApi(), store, sink)

    # First sync establishes baseline
    await syncer.sync_stream("tg-chat-9")
    assert sink.roll_buttons == []
    assert sink.round_embeds == []

    # Second sync pushes structured roll request + round embed payloads
    round_state["round"] = 2
    round_state["recent"] = [{"gm_response": "渡口的钟声在雾里响起。"}]
    round_state["rolls"] = [{
        "id": "mr-tg-1",
        "status": "pending",
        "source": "gm",
        "visibility": "party",
        "label": "聆听",
        "formula": "1d100",
        "target": 55,
        "target_uids": ["p-1"],
    }]
    await syncer.sync_stream("tg-chat-9")

    assert sink.roll_buttons == [{"stream_id": "tg-chat-9", "request_id": "mr-tg-1", "dc": 55, "language": "zh-CN"}]
    assert sink.round_embeds == [(2, "渡口的钟声在雾里响起。", ["推开铁门", "观察水渍"])]
