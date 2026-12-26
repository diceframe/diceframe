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


# ---------------------------- PR #1450 Review Regressions (R3 & R4)


@pytest.mark.asyncio
async def test_r3_rebind_and_unbind_mid_sync_blocks_old_deliveries_and_cancels_tasks(
    tmp_path: Path,
) -> None:
    """R3: rebinding or unbinding mid-sync aborts old deliveries, cursors, and coordinator tasks."""
    store = JsonBridgeStore(tmp_path / "r3_sessions.json")
    await store.bind_group("stream-r3", "game-old", "gm-plat", "gm-old", language="zh-CN")
    await store.bind_player("stream-r3", "p-plat", "p-old")

    delivered_rounds: list[tuple[str, int, str]] = []
    delivered_speech: list[tuple[str, str]] = []
    delivered_dm: list[tuple[str, str]] = []
    delivered_images: list[tuple[str, str]] = []
    rebind_triggered = {"done": False}

    class RecordingSink(BaseBridgeSyncSink):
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
            delivered_rounds.append((game_key, round_number, str(round_entry.get("gm_response") or "")))

        async def on_table_speech(
            self, stream_id: str, game_key: str, utterance: dict[str, Any], language: str,
        ) -> None:
            delivered_speech.append((game_key, str(utterance.get("text") or "")))

        async def on_private_payment_prompt(
            self, platform_user_id: str, game_key: str, payer_uid: str,
        ) -> None:
            delivered_dm.append((game_key, platform_user_id))

        async def on_scene_image_changed(
            self,
            stream_id: str,
            game_key: str,
            gm_uid: str,
            scene_image: dict[str, Any],
            language: str,
        ) -> None:
            delivered_images.append((game_key, str(scene_image.get("url") or "")))

    state = {"round": 1, "scene": {"url": "v1"}, "speech": [], "payments": [], "recent": []}

    class RebindMidSyncApi:
        async def game_detail(self, game_key: str, _actor: str) -> dict[str, Any]:
            return {
                "run_id": "run-old",
                "round_number": state["round"],
                "recap": {"pending_actions": [], "recent_rounds": list(state["recent"])},
                "pending_luck_decisions": [],
                "economy_proposals": list(state["payments"]),
                "scene_image": dict(state["scene"]),
                "quick_actions": [],
            }

        async def roll_requests(self, _gk: str, _actor: str) -> dict[str, Any]:
            return {"ok": True, "run_id": "run-old", "requests": []}

        async def table_speech(self, game_key: str, _actor: str, *, since: str = "") -> dict[str, Any]:
            # Exact reviewer repro: group rebinds from game-old -> game-new DURING an async await
            # inside sync_stream right before round delivery!
            if state["round"] == 3 and not rebind_triggered["done"]:
                rebind_triggered["done"] = True
                await store.bind_group("stream-r3", "game-new", "gm-plat", "gm-new", language="zh-CN")
            return {"ok": True, "utterances": list(state["speech"]), "cursor": "1"}

    syncer = BridgeProjectionSyncer(RebindMidSyncApi(), store, RecordingSink())

    # Baseline on game-old at round 1
    await syncer.sync_stream("stream-r3")
    assert syncer.state.last_round["stream-r3:game-old"] == 1

    # Advance game-old to round 3; mid-sync table_speech rebinds stream-r3 -> game-new
    state["round"] = 3
    state["recent"] = [
        {"round": 2, "gm_response": "old round 2"},
        {"round": 3, "gm_response": "old round 3"},
    ]
    state["speech"] = [{"id": "s1", "audience": "table", "text": "old speech"}]
    await syncer.sync_stream("stream-r3")

    assert store.group("stream-r3")["game_key"] == "game-new"
    assert delivered_rounds == []
    assert delivered_speech == []
    # Cursor for game-old MUST NOT have been advanced after rebind
    assert syncer.state.last_round["stream-r3:game-old"] == 1

    # Sub-case B: rebinding to the SAME game_key (new binding_version) mid-sync ALSO aborts delivery
    await store.bind_group("stream-r3", "game-same", "gm-plat", "gm-same", language="zh-CN")
    same_rebind = {"done": False}
    same_rounds: list[int] = []

    class SameKeyApi:
        def __init__(self) -> None:
            self.round_no = 1

        async def game_detail(self, _gk: str, _actor: str) -> dict[str, Any]:
            return {
                "run_id": "run-same",
                "round_number": self.round_no,
                "recap": {
                    "pending_actions": [],
                    "recent_rounds": [{"round": 2, "gm_response": "stale same-key round"}],
                },
                "pending_luck_decisions": [],
                "economy_proposals": [],
                "scene_image": {},
            }

        async def roll_requests(self, _gk: str, _actor: str) -> dict[str, Any]:
            if self.round_no == 2 and not same_rebind["done"]:
                same_rebind["done"] = True
                # Rebind to exact same game_key & gm_uid -> binding_version changes!
                await store.bind_group("stream-r3", "game-same", "gm-plat", "gm-same", language="zh-CN")
            return {"ok": True, "run_id": "run-same", "requests": []}

    class SameSink(BaseBridgeSyncSink):
        async def on_round_advanced(
            self, stream_id, game_key, round_number, round_entry, seen_actions, *, quick_actions, language,
        ) -> None:
            same_rounds.append(round_number)

    same_api = SameKeyApi()
    same_syncer = BridgeProjectionSyncer(same_api, store, SameSink())
    await same_syncer.sync_stream("stream-r3")
    same_api.round_no = 2
    await same_syncer.sync_stream("stream-r3")
    assert same_rounds == []
    assert same_syncer.state.last_round["stream-r3:game-same"] == 1

    # Sub-case C: active_sync_binding_valid guard stops TextBridgeSyncSink DM/image/text after await
    await store.bind_group("stream-r3", "game-dm", "gm-plat", "gm-dm", language="en")
    await store.bind_player("stream-r3", "p-dm", "payer-1")
    dm_sent: list[tuple[str, str]] = []
    stream_sent: list[tuple[str, str]] = []

    class SlowDmApi:
        async def detail(self, _gk: str, _actor: str) -> dict[str, Any]:
            # Unbind while fetching payer detail for DM prompt!
            await store.unbind_group("stream-r3")
            return {
                "language": "en",
                "economy_proposals": [
                    {"id": "pay-1", "sequence": 1, "status": "pending", "payer_uid": "payer-1", "amount": 5, "reason": "Inn"},
                ],
            }

        async def game_detail(self, _gk: str, _actor: str) -> dict[str, Any]:
            return {
                "run_id": "run-dm",
                "round_number": 1,
                "recap": {"pending_actions": [], "recent_rounds": []},
                "pending_luck_decisions": [],
                "economy_proposals": [
                    {"id": "pay-1", "sequence": 1, "status": "pending", "approval_policy": "payer", "payer_uid": "payer-1"},
                ],
                "scene_image": {},
            }

    slow_api = SlowDmApi()
    text_sink = TextBridgeSyncSink(
        send_stream_text=lambda s, txt: _append_async(stream_sent, (s, txt)),
        send_private_text=lambda u, txt: _append_async(dm_sent, (u, txt)),
        api=slow_api,
    )
    dm_syncer = BridgeProjectionSyncer(slow_api, store, text_sink)
    await dm_syncer.sync_stream("stream-r3")
    assert dm_sent == []
    assert stream_sent == []

    # Sub-case D: BridgeSyncCoordinator immediately cancels in-flight sync task on rebind/unbind
    await store.bind_group("stream-coord", "game-a", "gm-plat", "gm-a", language="zh-CN")
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def slow_sync(_stream_id: str) -> None:
        started.set()
        try:
            await asyncio.sleep(30.0)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    coord = BridgeSyncCoordinator(
        object(),
        store,
        sync_stream=slow_sync,
        config=SseSyncConfig(mode="poll", poll_interval_sec=60.0),
    )
    try:
        coord.request_sync("stream-coord")
        await asyncio.wait_for(started.wait(), timeout=2.0)
        # Rebind triggers store binding listener -> coord cancels old in-flight sync immediately
        await store.bind_group("stream-coord", "game-b", "gm-plat", "gm-b", language="zh-CN")
        await asyncio.wait_for(cancelled.wait(), timeout=2.0)
    finally:
        await coord.stop()


async def _append_async(target: list[Any], value: Any) -> None:
    target.append(value)


@pytest.mark.asyncio
async def test_r4_reconnect_delivers_all_intermediate_rounds_in_order_and_reports_window_gap(
    tmp_path: Path,
) -> None:
    """R4: reconnect delivers all unsynced rounds sequentially, commits per round, reports window gaps."""
    store = JsonBridgeStore(tmp_path / "r4_sessions.json")
    await store.bind_group("stream-r4", "game-r4", "gm-plat", "gm-1", language="zh-CN")

    api_state: dict[str, Any] = {
        "round": 1,
        "recent": [{"round": 1, "gm_response": "第 1 轮历史"}],
        "quick_actions": ["行动 A"],
    }

    class MultiRoundApi:
        async def game_detail(self, _gk: str, _actor: str) -> dict[str, Any]:
            return {
                "run_id": "run-r4",
                "round_number": api_state["round"],
                "recap": {
                    "pending_actions": [],
                    "recent_rounds": list(api_state["recent"]),
                },
                "pending_luck_decisions": [],
                "economy_proposals": [],
                "scene_image": {},
                "quick_actions": list(api_state["quick_actions"]),
            }

    events: list[tuple[str, Any]] = []
    fail_on_round: set[int] = set()

    class OrderedSink(BaseBridgeSyncSink):
        async def on_rounds_missed(
            self, stream_id: str, game_key: str, from_round: int, to_round: int, language: str,
        ) -> None:
            events.append(("missed", (from_round, to_round)))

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
            if round_number in fail_on_round:
                raise RuntimeError(f"simulated delivery error on round {round_number}")
            events.append(("round", (round_number, round_entry.get("gm_response"), quick_actions)))

    syncer = BridgeProjectionSyncer(MultiRoundApi(), store, OrderedSink())

    # 1) First bind establishes baseline at round 1 WITHOUT flooding history
    await syncer.sync_stream("stream-r4")
    assert events == []
    assert syncer.state.last_round["stream-r4:game-r4"] == 1

    # 2) Exact reviewer repro: disconnect at round 1, reconnect at round 3 with [r1, r2, r3]
    api_state["round"] = 3
    api_state["recent"] = [
        {"round": 1, "gm_response": "第 1 轮历史"},
        {"round": 2, "gm_response": "第 2 轮雾中钟声"},
        {"round": 3, "gm_response": "第 3 轮船夫现身"},
    ]
    api_state["quick_actions"] = ["登船", "询问船夫"]
    # Simulate failure on round 3 first to verify per-round cursor commit!
    fail_on_round.add(3)
    await syncer.sync_stream("stream-r4")
    assert events == [("round", (2, "第 2 轮雾中钟声", None))]
    assert syncer.state.last_round["stream-r4:game-r4"] == 2

    # Retry succeeds on round 3 without duplicating round 2, and passes quick_actions on latest round
    fail_on_round.clear()
    await syncer.sync_stream("stream-r4")
    assert events == [
        ("round", (2, "第 2 轮雾中钟声", None)),
        ("round", (3, "第 3 轮船夫现身", ["登船", "询问船夫"])),
    ]
    assert syncer.state.last_round["stream-r4:game-r4"] == 3

    # 3) Window overflow: last=3, game jumps to round 8, server only retained last 3 rounds [6, 7, 8]
    events.clear()
    api_state["round"] = 8
    api_state["recent"] = [
        {"round": 6, "gm_response": "第 6 轮"},
        {"round": 7, "gm_response": "第 7 轮"},
        {"round": 8, "gm_response": "第 8 轮"},
    ]
    await syncer.sync_stream("stream-r4")
    assert events == [
        ("missed", (4, 5)),
        ("round", (6, "第 6 轮", None)),
        ("round", (7, "第 7 轮", None)),
        ("round", (8, "第 8 轮", ["登船", "询问船夫"])),
    ]
    assert syncer.state.last_round["stream-r4:game-r4"] == 8

    # 4) TextBridgeSyncSink renders localized missed-rounds notice (range & single) + rounds in order
    sent_texts: list[str] = []
    text_sink = TextBridgeSyncSink(
        send_stream_text=lambda _s, txt: _append_async(sent_texts, txt),
        command_prefix="/df",
    )
    text_syncer = BridgeProjectionSyncer(MultiRoundApi(), store, text_sink)
    api_state["round"] = 1
    api_state["recent"] = [{"round": 1, "gm_response": "r1"}]
    await text_syncer.sync_stream("stream-r4")
    assert sent_texts == []

    # Single missed round (round 2 outside window, round 3 available)
    api_state["round"] = 3
    api_state["recent"] = [{"round": 3, "gm_response": "第三轮正文"}]
    await text_syncer.sync_stream("stream-r4")
    assert len(sent_texts) == 2
    assert "第 2 轮" in sent_texts[0] and "/df recap" in sent_texts[0]
    assert "第三轮正文" in sent_texts[1]

    # Range missed rounds (rounds 4-5 outside window, rounds 6-7 available)
    sent_texts.clear()
    api_state["round"] = 7
    api_state["recent"] = [
        {"round": 6, "gm_response": "第六轮正文"},
        {"round": 7, "gm_response": "第七轮正文"},
    ]
    await text_syncer.sync_stream("stream-r4")
    assert len(sent_texts) == 3
    assert "4～5" in sent_texts[0] and "/df recap" in sent_texts[0]
    assert "第六轮正文" in sent_texts[1]
    assert "第七轮正文" in sent_texts[2]


@pytest.mark.asyncio
async def test_projection_sync_handles_live_game_instance_round_offset(tmp_path: Path) -> None:
    """Live GameInstance advances round_number to N+1 after committing log entry round=N."""
    store = JsonBridgeStore(tmp_path / "offset_sessions.json")
    await store.bind_group("stream-live", "game-live", "gm-plat", "gm-1", language="zh-CN")

    api_state: dict[str, Any] = {
        "round": 2,
        "recent": [{"round": 0, "gm_response": "开场"}, {"round": 1, "gm_response": "第 1 轮"}],
        "quick_actions": ["前进"],
    }

    class LiveShapeApi:
        async def game_detail(self, _gk: str, _actor: str) -> dict[str, Any]:
            return {
                "run_id": "run-live",
                "round_number": api_state["round"],
                "recap": {"pending_actions": [], "recent_rounds": list(api_state["recent"])},
                "pending_luck_decisions": [],
                "economy_proposals": [],
                "scene_image": {},
                "quick_actions": list(api_state["quick_actions"]),
            }

    events: list[tuple[str, Any]] = []

    class Sink(BaseBridgeSyncSink):
        async def on_rounds_missed(self, _s, _gk, from_round, to_round, _lang) -> None:
            events.append(("missed", (from_round, to_round)))

        async def on_round_advanced(
            self, _s, _gk, round_number, round_entry, _seen, *, quick_actions, language,
        ) -> None:
            events.append(("round", (round_number, round_entry.get("gm_response"), quick_actions)))

    syncer = BridgeProjectionSyncer(LiveShapeApi(), store, Sink())
    # Baseline when round_number=2 (round 1 finished): no history spam
    await syncer.sync_stream("stream-live")
    assert events == []
    assert syncer.state.last_round["stream-live:game-live"] == 2

    # Round 2 finishes -> round_number becomes 3, recent_rounds ends at round=2
    api_state["round"] = 3
    api_state["recent"] = [
        {"round": 1, "gm_response": "第 1 轮"},
        {"round": 2, "gm_response": "第 2 轮剑光一闪"},
    ]
    await syncer.sync_stream("stream-live")
    assert events == [("round", (2, "第 2 轮剑光一闪", ["前进"]))]
    assert syncer.state.last_round["stream-live:game-live"] == 3

    # Re-polling at same round_number=3 does not duplicate round 2
    events.clear()
    await syncer.sync_stream("stream-live")
    assert events == []

    # Disconnect through rounds 3..7 -> round_number=8, window holds [5, 6, 7]
    api_state["round"] = 8
    api_state["recent"] = [
        {"round": 5, "gm_response": "第 5 轮"},
        {"round": 6, "gm_response": "第 6 轮"},
        {"round": 7, "gm_response": "第 7 轮"},
    ]
    await syncer.sync_stream("stream-live")
    assert events == [
        ("missed", (3, 4)),
        ("round", (5, "第 5 轮", None)),
        ("round", (6, "第 6 轮", None)),
        ("round", (7, "第 7 轮", ["前进"])),
    ]
    assert syncer.state.last_round["stream-live:game-live"] == 8
