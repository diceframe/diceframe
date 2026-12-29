"""Protocol-neutral OneBot v11 & v12 codec and Forward/Reverse WebSocket transport."""

from __future__ import annotations

from src.bots.onebot.codec import (
    build_action_request,
    detect_protocol,
    extract_bot_identity,
    is_action_failure,
    parse_cq_string,
    parse_inbound_event,
)
from src.bots.onebot.models import BotIdentity, InboundEvent, OneBotTransportConfig
from src.bots.onebot.transport import OneBotTransport

__all__ = [
    "BotIdentity",
    "InboundEvent",
    "OneBotTransport",
    "OneBotTransportConfig",
    "build_action_request",
    "detect_protocol",
    "extract_bot_identity",
    "is_action_failure",
    "parse_cq_string",
    "parse_inbound_event",
]
