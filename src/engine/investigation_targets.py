"""Bind a check to an investigation object named in the player's submitted action."""
from __future__ import annotations

from collections.abc import Mapping
import re
import unicodedata
from typing import Any

from src.engine.module_state import read_module_state
from src.engine.modules import investigation


def _normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _mentions(text: str, name: object) -> bool:
    if not isinstance(name, str):
        return False
    alias = _normalize(name)
    if not 2 <= len(alias) <= 160:
        return False
    # Continuous East Asian scripts do not put spaces around object names.
    if any(unicodedata.name(ch, "").startswith(("CJK ", "HIRAGANA ", "KATAKANA ", "HANGUL ")) for ch in alias):
        return alias in text
    return bool(re.search(r"(?<![^\W_])" + re.escape(alias) + r"(?![^\W_])", text))


def bind_check_target(instance: Any, action: Mapping[str, Any]) -> str:
    """Resolve explicitly supplied targets, then uniquely named catalogue objects.

    Only the action and the authored catalogue are inputs. In particular the
    planner cannot bind an ungrounded check to a clue by supplying a target ID.
    """
    explicit = str(action.get("target_ref") or action.get("target_text") or "").strip()
    if explicit:
        return explicit[:160]
    if investigation.MODULE_NAME not in getattr(instance, "modules", {}):
        return ""
    catalog = read_module_state(instance, investigation.MODULE_NAME).get("catalog", {})
    raw_text = action.get("text")
    if not catalog or not isinstance(raw_text, str) or not raw_text.strip():
        return ""
    text = _normalize(raw_text)
    candidates: dict[str, set[str]] = {}
    for item_id, item in catalog.items():
        item_target = item.get("target_ref")
        if any(_mentions(text, alias) for alias in (item_id, item_target, item.get("title"))):
            candidates[item_id] = set()
        for facet in item.get("facets", {}).values():
            facet_target = facet.get("target_ref")
            if isinstance(facet_target, str) and _mentions(text, facet_target):
                candidates.setdefault(item_id, set()).add(facet_target)
    if len(candidates) != 1:
        return ""
    item_id, facets = next(iter(candidates.items()))
    if len(facets) > 1:
        return ""
    if facets:
        return next(iter(facets))
    item_target = catalog[item_id].get("target_ref")
    return item_target if isinstance(item_target, str) and item_target else item_id
