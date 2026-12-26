"""Platform-neutral DiceFrame bot bridge core SDK.

Any chat platform adapter (QQ, Discord, Telegram, Slack, Matrix, etc.) can build
on this package:

* ``DiceFrameClient`` — bot-authenticated HTTP & SSE client.
* ``DiceFrameBridgeService`` — command parsing, gameplay dispatch, and i18n.
* ``BridgeProjectionSyncer`` + ``BridgeSyncSink`` / ``TextBridgeSyncSink`` —
  authoritative game-to-chat projection diffing & push delivery hooks.
* ``BridgeSyncCoordinator`` — per-stream live SSE subscription with automatic
  cursor resume, revocation cleanup, and polling fallback.
"""

from __future__ import annotations

from src.bots.bridge_core.client import DiceFrameClient, build_join_link, request_language
from src.bots.bridge_core.errors import DiceFrameHTTPError
from src.bots.bridge_core.models import BridgeInput, BridgeResult, SseEvent
from src.bots.bridge_core.projection_sync import (
    BaseBridgeSyncSink,
    BridgeProjectionSyncer,
    BridgeSyncSink,
    SyncCursorState,
    TextBridgeSyncSink,
    sync_stream_key,
)
from src.bots.bridge_core.service import BridgeServiceConfig, DiceFrameBridgeService
from src.bots.bridge_core.sse_sync import BridgeSyncCoordinator, SseSyncConfig
from src.bots.bridge_core.store import JsonBridgeStore
from src.bots.bridge_core.triggers import TriggerConfig

__all__ = [
    "BaseBridgeSyncSink",
    "BridgeInput",
    "BridgeProjectionSyncer",
    "BridgeResult",
    "BridgeServiceConfig",
    "BridgeSyncCoordinator",
    "BridgeSyncSink",
    "DiceFrameBridgeService",
    "DiceFrameClient",
    "DiceFrameHTTPError",
    "JsonBridgeStore",
    "SseEvent",
    "SseSyncConfig",
    "SyncCursorState",
    "TextBridgeSyncSink",
    "TriggerConfig",
    "build_join_link",
    "request_language",
    "sync_stream_key",
]
