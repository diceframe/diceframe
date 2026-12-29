"""Pure request validation helpers shared by assistant chat and DF Agent routes.

Kept as a leaf module so ``routes.assistant`` and ``routes.assistant_agent``
never form an import cycle.
"""

from __future__ import annotations

from src.engine.language import normalize_language
from src.localization.messages import request_language, t

_MAX_MESSAGES = 20
_MAX_MESSAGE_CHARS = 8000
_MAX_TOTAL_CHARS = 24_000


def _validated_messages(body: object) -> tuple[list[dict[str, str]], str]:
    if not isinstance(body, dict):
        raise ValueError(t("webui.routes.assistant.body_must_be_json_object"))
    raw_messages = body.get("messages")
    if not isinstance(raw_messages, list) or not 1 <= len(raw_messages) <= _MAX_MESSAGES:
        raise ValueError(t("webui.routes.assistant.messages_count"))
    messages: list[dict[str, str]] = []
    total = 0
    for item in raw_messages:
        if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
            raise ValueError(t("webui.routes.assistant.message_role_invalid"))
        content = item.get("content")
        if not isinstance(content, str) or len(content) > _MAX_MESSAGE_CHARS:
            raise ValueError(t("webui.routes.assistant.message_content_invalid"))
        # Older frontends could append an empty assistant placeholder to the
        # request. Ignore empty history entries so a stale browser cache does
        # not make the assistant unusable after the client-side fix ships.
        if not content.strip():
            continue
        total += len(content)
        messages.append({"role": str(item["role"]), "content": content})
    if total > _MAX_TOTAL_CHARS:
        raise ValueError(t("webui.routes.assistant.history_too_long"))
    if not messages or messages[-1]["role"] != "user":
        raise ValueError(t("webui.routes.assistant.last_message_must_be_user"))
    raw_lang = body.get("language")
    language = normalize_language(raw_lang if str(raw_lang or "").strip() else (request_language() or None))
    return messages, language


__all__ = [
    "_MAX_MESSAGES",
    "_MAX_MESSAGE_CHARS",
    "_MAX_TOTAL_CHARS",
    "_validated_messages",
]
