"""Data-driven world themes & 21-frame sprite wardrobe loader for DiceFrame Worlds (/town)."""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_THEMES_DIR = Path(__file__).resolve().parent / "themes"
DEFAULT_THEME_ID = "qingyun"
_FEATURED_ORDER = ("qingyun", "mistbrook", "snow_village", "tropical_island")


@lru_cache(maxsize=16)
def _load_theme_cached(theme_id: str) -> dict[str, Any]:
    safe_id = "".join(ch for ch in str(theme_id or "") if ch.isalnum() or ch in {"_", "-"})
    path = _THEMES_DIR / f"{safe_id}.json"
    if not path.is_file():
        path = _THEMES_DIR / f"{DEFAULT_THEME_ID}.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _load_scenario_templates_cached() -> dict[str, Any]:
    path = _THEMES_DIR / "_scenarios.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def get_scenario_template(scenario_kind: str) -> dict[str, Any]:
    """Return a deep copy of the rule-specific narrative template & beats for a scenarioKind."""
    all_tpls = _load_scenario_templates_cached()
    key = str(scenario_kind or "mystery").strip().lower()
    tpl = all_tpls.get(key) or all_tpls.get("mystery") or {}
    return copy.deepcopy(tpl)


def get_npc_archetypes(language: str = "zh-CN") -> list[list[str]]:
    """Return localized offline fallback NPC archetypes from data-driven templates."""
    all_tpls = _load_scenario_templates_cached()
    is_zh = str(language or "zh-CN").strip().lower().startswith("zh")
    key = "_npc_archetypes_zh" if is_zh else "_npc_archetypes_en"
    rows = all_tpls.get(key) or all_tpls.get("_npc_archetypes_en") or []
    return copy.deepcopy(rows) if isinstance(rows, list) else []


def get_lore_fallback_templates(language: str = "zh-CN") -> list[list[Any]]:
    """Return localized offline worldbook entry templates from data-driven JSON."""
    all_tpls = _load_scenario_templates_cached()
    is_zh = str(language or "zh-CN").strip().lower().startswith("zh")
    key = "_lore_fallback_zh" if is_zh else "_lore_fallback_en"
    rows = all_tpls.get(key) or all_tpls.get("_lore_fallback_en") or []
    return copy.deepcopy(rows) if isinstance(rows, list) else []


def get_theme(theme_id: str | None) -> dict[str, Any]:
    """Return a deep copy of the declared theme configuration."""
    return copy.deepcopy(_load_theme_cached(str(theme_id or DEFAULT_THEME_ID)))


def list_themes() -> list[dict[str, Any]]:
    """List available world themes ordered with flagship 21-frame worlds first."""
    items: list[dict[str, Any]] = []
    if not _THEMES_DIR.is_dir():
        return items
    for path in sorted(_THEMES_DIR.glob("*.json")):
        if path.stem.startswith("_"):
            continue
        data = _load_theme_cached(path.stem)
        scenario = data.get("scenario") or {}
        items.append(
            {
                "id": data["id"],
                "featured": bool(data.get("featured", False)),
                "engineMode": str(data.get("engineMode") or "legacy"),
                "worldPackId": str(data.get("worldPackId") or data["id"]),
                "name": data.get("name", path.stem),
                "name_en": data.get("name_en", data.get("name", path.stem)),
                "subtitle": data.get("subtitle", ""),
                "subtitle_en": data.get("subtitle_en", ""),
                "default_biome": data.get("default_biome", "valley"),
                "default_seed": data.get("default_seed", "BIANJING-1096"),
                "defaultTopology": str(data.get("defaultTopology") or ""),
                "defaultScenarioKind": str(data.get("defaultScenarioKind") or "mystery"),
                "thumbnailUrl": str(data.get("thumbnailUrl") or ""),
                "characterCount": len(data.get("npcs") or []),
                "defaultCast": [
                    {
                        "id": str(n.get("id") or ""),
                        "name": str(n.get("name") or ""),
                        "roleTitle": str(n.get("roleTitle") or ""),
                        "personality": str(n.get("personality") or n.get("persona") or ""),
                        "greeting": str(n.get("greeting") or n.get("catchphrase") or ""),
                        "avatarUrl": str(n.get("avatarUrl") or ""),
                        "spriteSheetUrl": str(n.get("spriteSheetUrl") or ""),
                        "accentColor": str(n.get("accentColor") or "#d4a656"),
                    }
                    for n in (data.get("npcs") or [])
                    if isinstance(n, dict)
                ],
                "scenarioTitle": str(scenario.get("title") or ""),
                "scenarioHook": str(scenario.get("hook") or ""),
                "palette": data.get("palette", {}),
            }
        )

    def sort_key(entry: dict[str, Any]) -> tuple[int, str]:
        tid = str(entry["id"])
        rank = _FEATURED_ORDER.index(tid) if tid in _FEATURED_ORDER else 99
        return (rank, tid)

    items.sort(key=sort_key)
    return items


@lru_cache(maxsize=1)
def _load_universal_cast_cached() -> list[dict[str, Any]]:
    path = _THEMES_DIR / "_universal_cast.json"
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("characters") if isinstance(data, dict) else []
    return list(rows) if isinstance(rows, list) else []


def list_sprite_wardrobe() -> list[dict[str, Any]]:
    """Return built-in original 21-frame 4-direction animated character templates (deduplicated by sprite sheet)."""
    wardrobe: list[dict[str, Any]] = []
    seen_sheets: set[str] = set()
    for wid in ("qingyun", "mistbrook", "snow_village", "tropical_island"):
        theme = _load_theme_cached(wid)
        for npc in theme.get("npcs") or []:
            sheet = str(npc.get("spriteSheetUrl") or "").strip()
            if not sheet or sheet in seen_sheets:
                continue
            seen_sheets.add(sheet)
            wardrobe.append(
                {
                    "id": f"{wid}:{npc['id']}",
                    "worldId": wid,
                    "label": str(npc.get("name") or npc["id"]),
                    "roleTitle": str(npc.get("roleTitle") or ""),
                    "personality": str(npc.get("personality") or npc.get("persona") or ""),
                    "greeting": str(npc.get("greeting") or npc.get("catchphrase") or ""),
                    "accentColor": str(npc.get("accentColor") or "#d4a656"),
                    "spriteSheetUrl": sheet,
                    "portraitUrl": str(npc.get("avatarUrl") or ""),
                }
            )
    for item in _load_universal_cast_cached():
        sheet = str(item.get("spriteSheetUrl") or "").strip()
        if not sheet or sheet in seen_sheets:
            continue
        seen_sheets.add(sheet)
        wardrobe.append(
            {
                "id": f"universal:{item['id']}",
                "worldId": "universal",
                "label": str(item.get("name") or item["id"]),
                "labelEn": str(item.get("name_en") or item.get("name") or item["id"]),
                "roleTitle": str(item.get("roleTitle") or ""),
                "roleTitleEn": str(item.get("roleTitle_en") or item.get("roleTitle") or ""),
                "personality": str(item.get("personality") or ""),
                "personalityEn": str(item.get("personality_en") or item.get("personality") or ""),
                "greeting": str(item.get("greeting") or ""),
                "greetingEn": str(item.get("greeting_en") or item.get("greeting") or ""),
                "accentColor": str(item.get("accentColor") or "#d4a656"),
                "spriteSheetUrl": sheet,
                "portraitUrl": str(item.get("avatarUrl") or ""),
            }
        )
    return wardrobe
