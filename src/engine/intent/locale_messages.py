"""Locale-backed non-mechanical messages used by the intent/economy boundary."""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
from typing import Any

from src.engine.intent.lexicon import intent_languages

_RESOURCE_DIR = Path(__file__).parent / "locales"


@lru_cache(maxsize=None)
def _load_messages(language: str) -> dict[str, str]:
    path = _RESOURCE_DIR / language / "messages.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8")) or {}
    return {
        str(key): str(value)
        for key, value in data.items()
        if isinstance(value, str) and value
    } if isinstance(data, dict) else {}


def locale_message(language: str, key: str, fallback: str = "", /, **params: Any) -> str:
    """One locale-backed message, formatted with ``params`` when given.

    Lookup follows the intent union (language, then en, then zh-CN), so a
    language that ships no catalog still renders the English or Chinese text
    instead of an empty string.
    """

    value = fallback
    for candidate in intent_languages(language):
        found = _load_messages(candidate).get(str(key))
        if found:
            value = found
            break
    if not params:
        return value
    try:
        return value.format(**params)
    except (KeyError, IndexError, ValueError):
        # A template that does not match its params must not break settlement;
        # render it verbatim so the mismatch is visible in the log instead.
        return value
