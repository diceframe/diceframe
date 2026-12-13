"""Ruleset-agnostic table HUD projections (turn strip + actor summary tiles).

Pure read-only projections derived solely from rule metadata, declared resource
schemas, special stats, and authoritative session state. Never branches on
specific ruleset IDs or hardcodes D&D/CoC terminology.
"""

from __future__ import annotations

from typing import Any

from src.engine.language import DEFAULT_LANGUAGE, normalize_language
from src.webui.character_card_projection import display_level


def _is_zh(language: str) -> bool:
    return normalize_language(language or DEFAULT_LANGUAGE).lower().startswith("zh")


def _label_from_spec(spec: dict[str, Any], *, zh: bool, fallback: str) -> str:
    if zh:
        raw = spec.get("label") or spec.get("name") or spec.get("label_en") or spec.get("name_en")
    else:
        raw = spec.get("label_en") or spec.get("name_en") or spec.get("label") or spec.get("name")
    text = str(raw or fallback).strip()
    return text[:24] if text else fallback


def _numeric_or_none(value: Any) -> int | float | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN
        return None
    return int(num) if num.is_integer() else round(num, 1)


def _read_resource_pair(sheet: dict[str, Any], key: str, default_max: Any = None) -> tuple[int | float | None, int | float | None]:
    resources = sheet.get("resources")
    if isinstance(resources, dict):
        slot = resources.get(key)
        if isinstance(slot, dict):
            cur = _numeric_or_none(slot.get("current"))
            mx = _numeric_or_none(slot.get("max"))
            if cur is not None or mx is not None:
                return cur, mx
    cur = _numeric_or_none(sheet.get(key))
    mx = _numeric_or_none(sheet.get(f"max_{key}"))
    if mx is None:
        mx = _numeric_or_none(default_max)
    return cur, mx


def _extract_level(sheet: dict[str, Any]) -> int | None:
    ruleset_char = sheet.get("ruleset_character")
    if isinstance(ruleset_char, dict):
        progression = ruleset_char.get("progression")
        if isinstance(progression, dict):
            lvl = display_level(progression.get("level"))
            if lvl is not None:
                return lvl
    return display_level(sheet.get("level"))


def _extract_subtitle(sheet: dict[str, Any]) -> str:
    parts: list[str] = []
    for field in ("race", "class"):
        val = str(sheet.get(field) or "").strip()
        if val and val not in parts:
            parts.append(val)
    if not parts:
        identity = sheet.get("identity")
        if isinstance(identity, dict):
            for key, value in identity.items():
                if key == "background":
                    continue
                text = str(value or "").strip()
                if text and text not in parts:
                    parts.append(text)
                if len(parts) >= 2:
                    break
    return " · ".join(parts[:2])


def build_actor_summary(
    player: dict[str, Any],
    rule_template: dict[str, Any] | None,
    *,
    language: str = DEFAULT_LANGUAGE,
) -> dict[str, Any]:
    """Build a compact ruleset-agnostic summary card payload for one actor."""
    zh = _is_zh(language)
    sheet = player.get("character_sheet")
    sheet_dict = sheet if isinstance(sheet, dict) else {}
    template = rule_template if isinstance(rule_template, dict) else {}

    resource_schema = [
        item for item in (template.get("resource_schema") or [])
        if isinstance(item, dict) and str(item.get("key") or "").strip()
    ]
    special_stats = [
        item for item in (template.get("rule_special_stats") or [])
        if isinstance(item, dict) and str(item.get("key") or "").strip()
    ]
    attr_defs = [
        item for item in (template.get("attributes_schema") or template.get("attributes") or [])
        if isinstance(item, dict) and str(item.get("key") or "").strip()
    ]

    # 1. Primary vital bar: HP if present, else first declared resource with values.
    primary_vital: dict[str, Any] | None = None
    hp_cur, hp_max = _read_resource_pair(sheet_dict, "hp")
    if hp_cur is not None or hp_max is not None:
        hp_spec = next((s for s in resource_schema if str(s.get("key")) == "hp"), None)
        primary_vital = {
            "key": "hp",
            "label": _label_from_spec(hp_spec or {}, zh=zh, fallback="HP"),
            "current": hp_cur if hp_cur is not None else 0,
            "max": hp_max if hp_max is not None else 0,
            "tone": "hp",
        }
    else:
        for spec in resource_schema:
            key = str(spec["key"])
            cur, mx = _read_resource_pair(sheet_dict, key, spec.get("max"))
            if cur is not None or mx is not None:
                primary_vital = {
                    "key": key,
                    "label": _label_from_spec(spec, zh=zh, fallback=key.upper()),
                    "current": cur if cur is not None else 0,
                    "max": mx if mx is not None else 0,
                    "tone": "resource",
                }
                break

    used_keys: set[str] = {primary_vital["key"]} if primary_vital else set()

    # 2. Up to 3 recessed summary stat tiles (special stats -> declared derived -> top attributes).
    summary_stats: list[dict[str, Any]] = []

    for spec in special_stats:
        if len(summary_stats) >= 3:
            break
        key = str(spec["key"])
        if key in used_keys:
            continue
        cur, mx = _read_resource_pair(sheet_dict, key, spec.get("max"))
        if cur is None:
            continue
        val_text = f"{cur}/{mx}" if mx and mx > 0 else str(cur)
        summary_stats.append({
            "key": key,
            "label": _label_from_spec(spec, zh=zh, fallback=key),
            "value": val_text,
        })
        used_keys.add(key)

    # Check structured derived stats if a ruleset runtime already projected them on the sheet.
    ruleset_char = sheet_dict.get("ruleset_character")
    if len(summary_stats) < 3 and isinstance(ruleset_char, dict):
        derived = ruleset_char.get("derived")
        if isinstance(derived, dict):
            for key, raw_val in derived.items():
                if len(summary_stats) >= 3:
                    break
                if key in used_keys or key in {"hp", "max_hp", "hit_points"}:
                    continue
                num = _numeric_or_none(raw_val)
                if num is None:
                    continue
                summary_stats.append({
                    "key": str(key),
                    "label": str(key).replace("_", " ").upper()[:14],
                    "value": str(num),
                })
                used_keys.add(str(key))

    attributes = sheet_dict.get("attributes")
    if len(summary_stats) < 3 and isinstance(attributes, dict):
        attr_lookup = {str(d["key"]): d for d in attr_defs}
        ordered_keys = [str(d["key"]) for d in attr_defs if str(d["key"]) in attributes]
        for k in attributes:
            sk = str(k)
            if sk not in ordered_keys:
                ordered_keys.append(sk)
        for key in ordered_keys:
            if len(summary_stats) >= 3:
                break
            if key in used_keys:
                continue
            num = _numeric_or_none(attributes.get(key))
            if num is None:
                continue
            spec = attr_lookup.get(key) or {}
            summary_stats.append({
                "key": key,
                "label": _label_from_spec(spec, zh=zh, fallback=key.upper()),
                "value": str(num),
            })
            used_keys.add(key)

    # 3. Remaining non-primary resource chips (up to 4).
    resource_chips: list[dict[str, Any]] = []
    for spec in resource_schema:
        if len(resource_chips) >= 4:
            break
        key = str(spec["key"])
        if key in used_keys:
            continue
        cur, mx = _read_resource_pair(sheet_dict, key, spec.get("max"))
        if cur is None and mx is None:
            continue
        if (cur or 0) <= 0 and (mx or 0) <= 0:
            continue
        resource_chips.append({
            "key": key,
            "label": _label_from_spec(spec, zh=zh, fallback=key),
            "current": cur if cur is not None else 0,
            "max": mx if mx is not None else 0,
        })

    result: dict[str, Any] = {
        "subtitle": _extract_subtitle(sheet_dict),
        "primary_vital": primary_vital,
        "summary_stats": summary_stats,
        "resource_chips": resource_chips,
    }
    level = _extract_level(sheet_dict)
    if level is not None:
        result["level"] = level
    return result


def build_turn_strip(
    instance: Any,
    *,
    combat_extension: dict[str, Any] | None = None,
    multiplayer: dict[str, Any] | None = None,
    viewer_uid: str = "",
) -> list[dict[str, Any]]:
    """Build an ordered participant portrait strip that works in every ruleset."""
    players = getattr(instance, "players", None)
    players_dict = players if isinstance(players, dict) else {}
    mp = multiplayer if isinstance(multiplayer, dict) else {}
    submitted_map = {
        str(item.get("user_id") or ""): item
        for item in (mp.get("submitted_actions") or [])
        if isinstance(item, dict) and item.get("user_id")
    }
    away_set = {
        str(item.get("user_id") or "")
        for item in (mp.get("away_players") or [])
        if isinstance(item, dict) and item.get("user_id")
    }

    def player_entry(uid: str, *, active_override: bool = False) -> dict[str, Any]:
        raw = players_dict.get(uid)
        player = raw if isinstance(raw, dict) else {}
        sheet = player.get("character_sheet")
        sheet_dict = sheet if isinstance(sheet, dict) else {}
        portrait = sheet_dict.get("portrait")
        control = player.get("control")
        control_mode = str(control.get("mode") or "human") if isinstance(control, dict) else "human"
        if active_override:
            state = "active"
        elif uid in away_set:
            state = "away"
        elif control_mode == "ai":
            state = "ai"
        elif control_mode == "unclaimed":
            state = "unclaimed"
        elif uid in submitted_map:
            state = "needs_roll" if submitted_map[uid].get("dice_pending") else "submitted"
        else:
            state = "waiting"
        return {
            "id": uid,
            "name": str(player.get("character_name") or sheet_dict.get("character_name") or uid).strip() or uid,
            "portrait": dict(portrait) if isinstance(portrait, dict) and portrait else None,
            "kind": "player",
            "state": state,
            "is_self": bool(viewer_uid) and uid == viewer_uid,
        }

    # Priority 1: generic combat_extension scheduler if active.
    if isinstance(combat_extension, dict):
        scheduler = combat_extension.get("scheduler")
        if isinstance(scheduler, dict):
            participants = [str(p) for p in (scheduler.get("participants") or []) if str(p)]
            ready_set = {str(r) for r in (scheduler.get("ready") or []) if str(r)}
            entity_names = combat_extension.get("entity_names") or {}
            if participants:
                strip: list[dict[str, Any]] = []
                for pid in participants[:10]:
                    if pid in players_dict:
                        strip.append(player_entry(pid, active_override=pid in ready_set))
                    else:
                        strip.append({
                            "id": pid,
                            "name": str(entity_names.get(pid) or pid),
                            "portrait": None,
                            "kind": "npc",
                            "state": "active" if pid in ready_set else "waiting",
                            "is_self": False,
                        })
                return strip

    # Priority 2: party roster order for narrative / CoC / freeform / solo turns.
    return [player_entry(str(uid)) for uid in list(players_dict.keys())[:10]]


def table_surface_projection(
    instance: Any,
    rule_template: dict[str, Any] | None,
    *,
    combat_extension: dict[str, Any] | None = None,
    multiplayer: dict[str, Any] | None = None,
    viewer_uid: str = "",
) -> dict[str, Any]:
    """Combined read-only projection consumed by PlayTopHud and ActorSummaryCard."""
    language = normalize_language(getattr(instance, "language", DEFAULT_LANGUAGE))
    players = getattr(instance, "players", None)
    players_dict = players if isinstance(players, dict) else {}
    summaries = {
        str(uid): build_actor_summary(
            raw if isinstance(raw, dict) else {},
            rule_template,
            language=language,
        )
        for uid, raw in players_dict.items()
    }
    return {
        "turn_strip": build_turn_strip(
            instance,
            combat_extension=combat_extension,
            multiplayer=multiplayer,
            viewer_uid=viewer_uid,
        ),
        "actor_summaries": summaries,
    }
