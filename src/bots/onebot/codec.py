"""OneBot v11 and OneBot v12 (NapCat / SnowCatQQ / SnowLuma / Lagrange) codec."""

from __future__ import annotations

import re
from typing import Any

from src.bots.onebot.models import BotIdentity, InboundEvent

_CQ_SEGMENT_RE = re.compile(r"\[CQ:([a-zA-Z0-9_-]+)((?:,[^,\]]+=[^\]]*)*)\]")
_OB12_EVENT_TYPES = frozenset({"meta", "message", "notice", "request"})
_OB11_POST_TYPES = frozenset({"meta_event", "message", "notice", "request"})


def _unescape_cq(value: str) -> str:
    return (
        value.replace("&#91;", "[")
        .replace("&#93;", "]")
        .replace("&#44;", ",")
        .replace("&amp;", "&")
    )


def parse_cq_string(raw: str) -> list[dict[str, Any]]:
    """Parse OneBot v11 string/CQ-code message payloads into array segments."""
    text = str(raw or "")
    if not text:
        return []
    segments: list[dict[str, Any]] = []
    pos = 0
    for match in _CQ_SEGMENT_RE.finditer(text):
        if match.start() > pos:
            chunk = _unescape_cq(text[pos:match.start()])
            if chunk:
                segments.append({"type": "text", "data": {"text": chunk}})
        seg_type = match.group(1)
        params_raw = match.group(2) or ""
        data: dict[str, Any] = {}
        for part in params_raw.split(","):
            if not part or "=" not in part:
                continue
            key, val = part.split("=", 1)
            data[key.strip()] = _unescape_cq(val)
        segments.append({"type": seg_type, "data": data})
        pos = match.end()
    if pos < len(text):
        tail = _unescape_cq(text[pos:])
        if tail:
            segments.append({"type": "text", "data": {"text": tail}})
    return segments


def detect_protocol(payload: dict[str, Any]) -> str | None:
    """Detect whether an inbound JSON payload uses OneBot v12 or OneBot v11."""
    if not isinstance(payload, dict):
        return None
    version = payload.get("version")
    if isinstance(version, dict) and str(version.get("onebot_version") or "").startswith("12"):
        return "onebot12"
    if isinstance(payload.get("self"), dict) and "user_id" in payload["self"]:
        return "onebot12"
    if payload.get("type") in _OB12_EVENT_TYPES and "detail_type" in payload:
        return "onebot12"
    if payload.get("post_type") in _OB11_POST_TYPES or "message_type" in payload:
        return "onebot11"
    return None


def extract_bot_identity(payload: dict[str, Any]) -> BotIdentity | None:
    """Extract bot platform and user_id from a v11 or v12 event payload."""
    if not isinstance(payload, dict):
        return None
    self_obj = payload.get("self")
    if isinstance(self_obj, dict) and str(self_obj.get("user_id") or "").strip():
        return BotIdentity(
            platform=str(self_obj.get("platform") or "qq").strip() or "qq",
            user_id=str(self_obj["user_id"]).strip(),
        )
    status = payload.get("status")
    if isinstance(status, dict) and isinstance(status.get("bots"), list):
        for bot in status["bots"]:
            if not isinstance(bot, dict):
                continue
            bot_self = bot.get("self")
            if isinstance(bot_self, dict) and str(bot_self.get("user_id") or "").strip():
                return BotIdentity(
                    platform=str(bot_self.get("platform") or "qq").strip() or "qq",
                    user_id=str(bot_self["user_id"]).strip(),
                )
    raw_self_id = str(payload.get("self_id") or "").strip()
    if raw_self_id:
        return BotIdentity(platform="qq", user_id=raw_self_id)
    return None


def _normalize_segments(
    raw_segments: Any,
    *,
    protocol: str,
    self_id: str,
    fallback_text: str = "",
) -> tuple[tuple[dict[str, Any], ...], str, bool, tuple[str, ...]]:
    items: list[dict[str, Any]] = []
    if isinstance(raw_segments, list):
        items = [seg for seg in raw_segments if isinstance(seg, dict)]
    elif isinstance(raw_segments, str):
        items = parse_cq_string(raw_segments) if protocol == "onebot11" else [{"type": "text", "data": {"text": raw_segments}}]
    elif fallback_text:
        items = parse_cq_string(fallback_text) if protocol == "onebot11" else [{"type": "text", "data": {"text": fallback_text}}]

    normalized: list[dict[str, Any]] = []
    text_parts: list[str] = []
    mentioned_self = False
    mentioned_others: list[str] = []

    for seg in items:
        seg_type = str(seg.get("type") or "").strip()
        data = seg.get("data") if isinstance(seg.get("data"), dict) else {}
        if seg_type == "text":
            chunk = str(data.get("text") or "")
            text_parts.append(chunk)
            normalized.append({"type": "text", "data": {"text": chunk}})
        elif seg_type in {"at", "mention"}:
            uid = str(data.get("qq") if seg_type == "at" else data.get("user_id") or data.get("qq") or "").strip()
            if uid and uid.lower() != "all":
                if self_id and uid == self_id:
                    mentioned_self = True
                elif uid not in mentioned_others:
                    mentioned_others.append(uid)
                normalized.append({"type": "at", "data": {"qq": uid}})
            else:
                normalized.append({"type": seg_type, "data": dict(data)})
        else:
            normalized.append({"type": seg_type, "data": dict(data)})

    return tuple(normalized), "".join(text_parts), mentioned_self, tuple(mentioned_others)


def parse_inbound_event(
    payload: dict[str, Any],
    *,
    fallback_self_id: str = "",
    protocol_hint: str = "auto",
) -> InboundEvent:
    """Parse an inbound OneBot v11 or OneBot v12 event into a normalized record."""
    detected = detect_protocol(payload)
    protocol = detected or (protocol_hint if protocol_hint in {"onebot11", "onebot12"} else "onebot11")
    identity = extract_bot_identity(payload)
    self_id = (identity.user_id if identity else "") or str(fallback_self_id or "").strip()
    platform = (identity.platform if identity else "") or "qq"

    if protocol == "onebot12":
        event_type = str(payload.get("type") or "unknown").strip()
        detail_type = str(payload.get("detail_type") or "").strip()
        version = payload.get("version") if isinstance(payload.get("version"), dict) else {}
        impl = str(version.get("impl") or payload.get("impl") or "").strip()
        if event_type == "meta":
            return InboundEvent(
                protocol="onebot12",
                kind="meta",
                detail_type=detail_type,
                self_id=self_id,
                platform=platform,
                impl=impl,
                raw=payload,
            )
        if event_type == "message":
            normalized_detail = "group" if detail_type in {"group", "channel"} else detail_type
            group_id = str(payload.get("group_id") or payload.get("channel_id") or "").strip()
            user_id = str(payload.get("user_id") or "").strip()
            message_id = str(payload.get("message_id") or payload.get("id") or "").strip()
            segments, text, mentioned_self, mentioned_others = _normalize_segments(
                payload.get("message"),
                protocol="onebot12",
                self_id=self_id,
                fallback_text=str(payload.get("alt_message") or ""),
            )
            return InboundEvent(
                protocol="onebot12",
                kind="message",
                detail_type=normalized_detail,
                self_id=self_id,
                platform=platform,
                user_id=user_id,
                group_id=group_id,
                message_id=message_id,
                text=text,
                mentioned_self=mentioned_self,
                mentioned_user_ids=mentioned_others,
                segments=segments,
                impl=impl,
                raw=payload,
            )
        return InboundEvent(
            protocol="onebot12",
            kind=event_type or "unknown",
            detail_type=detail_type,
            self_id=self_id,
            platform=platform,
            impl=impl,
            raw=payload,
        )

    post_type = str(payload.get("post_type") or "unknown").strip()
    if post_type == "meta_event":
        return InboundEvent(
            protocol="onebot11",
            kind="meta",
            detail_type=str(payload.get("meta_event_type") or "").strip(),
            self_id=self_id,
            platform="qq",
            raw=payload,
        )
    if post_type == "message":
        message_type = str(payload.get("message_type") or "").strip()
        group_id = str(payload.get("group_id") or "").strip()
        user_id = str(payload.get("user_id") or "").strip()
        message_id = str(payload.get("message_id") or "").strip()
        segments, text, mentioned_self, mentioned_others = _normalize_segments(
            payload.get("message"),
            protocol="onebot11",
            self_id=self_id,
            fallback_text=str(payload.get("raw_message") or ""),
        )
        return InboundEvent(
            protocol="onebot11",
            kind="message",
            detail_type=message_type,
            self_id=self_id,
            platform="qq",
            user_id=user_id,
            group_id=group_id,
            message_id=message_id,
            text=text,
            mentioned_self=mentioned_self,
            mentioned_user_ids=mentioned_others,
            segments=segments,
            raw=payload,
        )
    return InboundEvent(
        protocol="onebot11",
        kind=post_type or "unknown",
        detail_type=str(payload.get("notice_type") or payload.get("request_type") or "").strip(),
        self_id=self_id,
        platform="qq",
        raw=payload,
    )


def build_action_request(
    protocol: str,
    action: str,
    params: dict[str, Any],
    *,
    echo: str,
    bot_self: BotIdentity | None = None,
) -> dict[str, Any]:
    """Serialize an outbound OneBot v11 or OneBot v12 action frame."""
    frame: dict[str, Any] = {
        "action": action,
        "params": params,
        "echo": echo,
    }
    if protocol == "onebot12" and bot_self and bot_self.user_id:
        frame["self"] = {
            "platform": bot_self.platform or "qq",
            "user_id": bot_self.user_id,
        }
    return frame


def is_action_failure(payload: dict[str, Any]) -> tuple[bool, str]:
    """Check whether a OneBot v11/v12 action response indicates failure."""
    if not isinstance(payload, dict):
        return False, ""
    status = str(payload.get("status") or "").strip().lower()
    retcode = payload.get("retcode")
    failed = status in {"failed", "fail", "error"} or (retcode not in (None, 0, "0"))
    if not failed:
        return False, ""
    message = (
        payload.get("message")
        or payload.get("wording")
        or payload.get("msg")
        or payload.get("errMsg")
        or payload.get("error")
        or ""
    )
    data = payload.get("data")
    if not message and isinstance(data, dict):
        message = data.get("message") or data.get("wording") or data.get("errMsg") or ""
    return True, str(message or payload)
