"""Loot classification keywords as data (ADR-0015 §2).

`classify_item` decided "is this a key item?" from a Chinese keyword tuple and
treated exactly 「护甲油」 / 「磨刀石」 as misc — display-name matching inside
business logic, and a German or Russian loot name never matched at all.

The keywords live in `item_categories.json`: five languages of data for the two
buckets that are not rule-declared (``misc_items`` and ``key_item_keywords``).
Rule-declared ``*_keywords`` still win where they exist.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

_DATA_PATH = Path(__file__).with_name("item_categories.json")


@lru_cache(maxsize=1)
def _data() -> dict[str, tuple[str, ...]]:
    payload = json.loads(_DATA_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{_DATA_PATH.name} must map buckets to keyword lists")
    table: dict[str, tuple[str, ...]] = {}
    for bucket, keywords in payload.items():
        if not isinstance(keywords, list) or not keywords:
            raise ValueError(f"{_DATA_PATH.name}: {bucket!r} has no keywords")
        table[str(bucket)] = tuple(str(keyword).casefold() for keyword in keywords if str(keyword).strip())
    return table


def misc_items() -> tuple[str, ...]:
    """Item names that are always misc regardless of the rule's categories."""

    return _data().get("misc_items", ())


def key_item_keywords() -> tuple[str, ...]:
    """Substrings that make an undeclared item a key item."""

    return _data().get("key_item_keywords", ())
