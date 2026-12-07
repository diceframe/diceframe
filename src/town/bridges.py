"""Read-only bridges to DiceFrame AI providers, lorebooks, and character cards.

Strictly adheres to the new ai_providers reference contract and never mutates
TRPG saves, lorebooks, or character card files.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

import aiohttp

from src.ai_providers import resolve_provider
from src.openai_endpoints import openai_endpoint_url

logger = logging.getLogger("trpg.town")

_AVATAR_PALETTES: tuple[tuple[str, str, str, str], ...] = (
    ("#e07a5f", "#3d2b1f", "#355070", "#fae1cf"),
    ("#63b3ed", "#1d3557", "#2d6a4f", "#f7d6bf"),
    ("#f2cc8f", "#582f0e", "#6d597a", "#fde6d4"),
    ("#81b29a", "#2b2d42", "#9b2226", "#f4d7c0"),
    ("#d4a373", "#4a3222", "#3d405b", "#f8dcc6"),
)


def list_df_lorebooks(data_dir: Path) -> list[dict[str, Any]]:
    """Read-only listing of available DiceFrame lorebook worlds."""
    db_path = Path(data_dir) / "lorebook.db"
    if not db_path.is_file():
        return []
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
    try:
        rows = conn.execute(
            """
            SELECT w.id, w.name, w.description, COUNT(e.id)
            FROM worlds w
            LEFT JOIN lorebook_entries e ON e.world_id = w.id
            GROUP BY w.id
            ORDER BY w.updated_at DESC
            LIMIT 60
            """
        ).fetchall()
        return [
            {
                "id": str(r[0]),
                "name": str(r[1] or r[0]),
                "description": str(r[2] or "")[:160],
                "entryCount": int(r[3] or 0),
            }
            for r in rows
        ]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def retrieve_lore_snippets(
    data_dir: Path,
    world_ids: list[str],
    query_text: str,
    *,
    custom_entries: list[dict[str, Any]] | None = None,
    max_entries: int = 3,
    max_chars: int = 650,
) -> list[dict[str, str]]:
    """Read-only keyword + core-tier lookup from town custom lore + optional DiceFrame lorebooks."""
    q_lower = str(query_text or "").lower()
    scored: list[tuple[int, str, str]] = []

    # 1. Local independent 4-source worldbook entries (hand-written, AI-generated, imported)
    for entry in custom_entries or []:
        if not isinstance(entry, dict):
            continue
        entry_name = str(entry.get("title") or entry.get("name") or "").strip()
        entry_body = str(entry.get("content") or "").strip()
        if not entry_body:
            continue
        score = 3
        if entry_name and entry_name.lower() in q_lower:
            score += 6
        for kw in entry.get("keywords") or []:
            token = str(kw or "").strip().lower()
            if token and token in q_lower:
                score += 4
        scored.append((score, entry_name or "Lore", entry_body))

    # 2. Optional DiceFrame lorebook.db bindings (strictly read-only)
    clean_ids = [str(w).strip() for w in (world_ids or []) if str(w).strip()][:8]
    db_path = Path(data_dir) / "lorebook.db"
    if clean_ids and db_path.is_file():
        placeholders = ",".join("?" for _ in clean_ids)
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
        try:
            rows = conn.execute(
                f"""
                SELECT name, keywords, content, tier
                FROM lorebook_entries
                WHERE world_id IN ({placeholders})
                  AND tier IN ('core', 'background')
                LIMIT 250
                """,
                clean_ids,
            ).fetchall()
            for name, kw_json, content, tier in rows:
                entry_name = str(name or "").strip()
                entry_body = str(content or "").strip()
                if not entry_body:
                    continue
                score = 2 if tier == "core" else 0
                try:
                    keywords = json.loads(kw_json) if kw_json else []
                except Exception:
                    keywords = []
                if entry_name and entry_name.lower() in q_lower:
                    score += 5
                for kw in keywords if isinstance(keywords, list) else []:
                    token = str(kw or "").strip().lower()
                    if token and token in q_lower:
                        score += 4
                if score > 0:
                    scored.append((score, entry_name, entry_body))
        except sqlite3.Error:
            pass
        finally:
            conn.close()

    if not scored:
        return []

    scored.sort(key=lambda item: item[0], reverse=True)
    snippets: list[dict[str, str]] = []
    used_chars = 0
    for _score, title, body in scored[:max_entries]:
        budget = max_chars - used_chars
        if budget < 40:
            break
        trimmed = body[:budget]
        snippets.append({"name": title, "content": trimmed})
        used_chars += len(trimmed)
    return snippets


def _load_cards_raw(data_dir: Path) -> list[dict[str, Any]]:
    candidates = [
        Path(data_dir) / "character_cards.json",
        Path(data_dir) / "characters" / "cards.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(raw, list):
            return [c for c in raw if isinstance(c, dict)]
        if isinstance(raw, dict):
            cards = raw.get("cards")
            if isinstance(cards, list):
                return [c for c in cards if isinstance(c, dict)]
            return [v for v in raw.values() if isinstance(v, dict)]
    return []


def _extract_df_card_fields(card: dict[str, Any], idx: int) -> dict[str, Any]:
    """Extract normalized character fields from either DiceFrame or SillyTavern card dicts."""
    card_id = str(card.get("id") or card.get("card_id") or f"card-{idx}").strip()
    data_env = card.get("data") if isinstance(card.get("data"), dict) else {}
    identity = card.get("identity") if isinstance(card.get("identity"), dict) else {}

    name = str(
        card.get("character_name")
        or card.get("name")
        or data_env.get("name")
        or card_id
    ).strip()

    archetype = str(identity.get("archetype") or card.get("class") or card.get("role") or "").strip()
    origin = str(identity.get("origin") or card.get("race") or "").strip()
    if origin and archetype and origin != archetype:
        role_title = f"{origin} · {archetype}"
    else:
        role_title = archetype or origin

    background = str(card.get("background") or identity.get("background") or "").strip()
    persona = str(
        card.get("personality")
        or card.get("description")
        or data_env.get("personality")
        or data_env.get("description")
        or background
        or ""
    ).strip()
    greeting = str(card.get("first_mes") or data_env.get("first_mes") or "").strip()
    avatar = str(card.get("avatar_url") or card.get("portrait_url") or "").strip()
    raw_portrait = card.get("portrait")
    portrait = raw_portrait if isinstance(raw_portrait, dict) and raw_portrait.get("kind") else None

    return {
        "id": card_id,
        "name": name[:32],
        "roleTitle": role_title[:28],
        "summary": persona[:160],
        "personality": persona[:280],
        "greeting": greeting[:180],
        "avatarUrl": avatar,
        "portrait": portrait,
    }


def list_df_character_cards(data_dir: Path) -> list[dict[str, Any]]:
    """Read-only preview list of DiceFrame character cards ready to move into a town."""
    results: list[dict[str, Any]] = []
    for idx, card in enumerate(_load_cards_raw(data_dir)[:120]):
        results.append(_extract_df_card_fields(card, idx))
    return results


def instantiate_npc_from_df_card(
    data_dir: Path,
    card_id: str,
    existing_npcs: list[dict[str, Any]],
    *,
    sprite_sheet_url: str = "",
    custom_portrait_url: str = "",
) -> dict[str, Any] | None:
    """Create a standalone town NPC snapshot from a DF character card (never mutates card)."""
    from .themes import list_sprite_wardrobe

    target: dict[str, Any] | None = None
    target_idx = 0
    for idx, card in enumerate(_load_cards_raw(data_dir)):
        cid = str(card.get("id") or card.get("card_id") or f"card-{idx}").strip()
        if cid == card_id:
            target = card
            target_idx = idx
            break
    if target is None:
        return None

    fields = _extract_df_card_fields(target, target_idx)
    name = fields["name"][:24]
    persona = fields["personality"]
    first_mes = fields["greeting"]
    role_title = fields["roleTitle"] or "DF Resident"
    avatar_url = str(custom_portrait_url or fields["avatarUrl"] or "").strip()

    digest = hashlib.sha256(f"{card_id}:{name}".encode("utf-8")).digest()
    accent, hair, outfit, skin = _AVATAR_PALETTES[digest[0] % len(_AVATAR_PALETTES)]
    wardrobe = list_sprite_wardrobe()
    picked_skin = wardrobe[digest[1] % len(wardrobe)] if wardrobe else None
    resolved_sheet = str(sprite_sheet_url or (picked_skin["spriteSheetUrl"] if picked_skin else "")).strip()
    if not avatar_url and picked_skin:
        avatar_url = str(picked_skin.get("portraitUrl") or "")

    slot_offset = len(existing_npcs) % 6
    spawn_x = 21 + (slot_offset % 3) * 2
    spawn_y = 10 + (slot_offset // 3) * 2

    return {
        "id": f"npc-df-{digest.hex()[:8]}",
        "sourceCardId": card_id,
        "name": name,
        "roleKey": "guest",
        "roleTitle": role_title,
        "accentColor": accent,
        "hairColor": hair,
        "outfitColor": outfit,
        "skinColor": skin,
        "avatarUrl": avatar_url,
        "spriteSheetUrl": resolved_sheet,
        "pixelX": 1220 + (slot_offset % 3) * 140,
        "pixelY": 840 + (slot_offset // 3) * 90,
        "locationId": "main_area",
        "tx": spawn_x,
        "ty": spawn_y,
        "homeTx": spawn_x,
        "homeTy": spawn_y,
        "workTx": spawn_x,
        "workTy": spawn_y,
        "gold": 480,
        "trust": 55,
        "mood": "happy",
        "statusText": "Exploring the town",
        "innerThought": "",
        "needs": {"energy": 85, "social": 70, "curiosity": 88, "peace": 72},
        "relations": {},
        "personalityKey": "custom",
        "personality": persona or "A traveler who recently moved in from DiceFrame.",
        "motivation": persona[:120] if persona else "Explore the town and meet its residents.",
        "greetingKey": "custom",
        "greeting": first_mes or f"Hello! I just arrived in town as {name}.",
        "memories": [f"Moved into town from DiceFrame card ({name})."],
        "wantsItemId": "ale",
        "sellsItemId": "wheat",
        "aiTier": "deep",
    }


def _resolve_town_llm(config_state: dict[str, Any]) -> dict[str, str] | None:
    """Resolve an active chat provider using strictly the new ai_providers reference contract."""
    for ref_key, model_key in (
        ("check_provider_ref", "check_model"),
        ("llm_provider_ref", "model"),
        ("fallback1_provider_ref", "fallback1_model"),
    ):
        provider = resolve_provider(config_state, str(config_state.get(ref_key) or ""))
        model_name = str(config_state.get(model_key) or "").strip()
        if provider and provider.get("base_url") and model_name:
            return {
                "base_url": provider["base_url"],
                "api_key": provider.get("api_key", ""),
                "api_format": provider.get("api_format", "openai"),
                "model": model_name,
            }
    return None


async def call_town_chat_completion(
    *,
    config_state: dict[str, Any],
    messages: list[dict[str, str]],
    max_tokens: int = 1536,
) -> tuple[str, str, int] | None:
    """Call the resolved DF AI provider and return (raw_text, model_name, tokens) or None."""
    route = _resolve_town_llm(config_state)
    if route is None:
        return None

    # Reasoning-enabled chat models (e.g. deepseek-v4-flash) consume reasoning_tokens inside
    # completion_tokens; enforce a generous ceiling so JSON outputs are never truncated mid-object
    # (non-reasoning tokens stop naturally at finish_reason='stop' without extra cost).
    effective_max_tokens = max(2400, int(max_tokens or 0))

    headers: dict[str, str] = {"Content-Type": "application/json"}
    timeout = aiohttp.ClientTimeout(total=35)
    raw_text = ""
    tokens = 0
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for attempt in range(2):
                if route["api_format"] == "anthropic":
                    url = route["base_url"].rstrip("/")
                    if not url.endswith("/messages"):
                        url = f"{url}/v1/messages" if not url.endswith("/v1") else f"{url}/messages"
                    if route["api_key"]:
                        headers["x-api-key"] = route["api_key"]
                    headers["anthropic-version"] = "2023-06-01"
                    sys_parts = [m["content"] for m in messages if m.get("role") == "system"]
                    chat_msgs = [
                        {"role": "assistant" if m.get("role") == "assistant" else "user", "content": m["content"]}
                        for m in messages
                        if m.get("role") != "system"
                    ]
                    payload: dict[str, Any] = {
                        "model": route["model"],
                        "max_tokens": effective_max_tokens,
                        "system": "\n\n".join(sys_parts),
                        "messages": chat_msgs or [{"role": "user", "content": "Continue."}],
                    }
                    async with session.post(url, json=payload, headers=headers) as resp:
                        if resp.status >= 400:
                            logger.warning("town LLM anthropic HTTP %s", resp.status)
                            return None
                        data = await resp.json()
                    blocks = data.get("content") or []
                    raw_text = "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict))
                    tokens = int((data.get("usage") or {}).get("input_tokens", 0)) + int(
                        (data.get("usage") or {}).get("output_tokens", 0)
                    )
                else:
                    url = openai_endpoint_url(route["base_url"], "chat/completions")
                    if route["api_key"]:
                        headers["Authorization"] = f"Bearer {route['api_key']}"
                    payload = {
                        "model": route["model"],
                        "temperature": 0.85,
                        "max_tokens": effective_max_tokens,
                        "messages": messages,
                    }
                    async with session.post(url, json=payload, headers=headers) as resp:
                        if resp.status >= 400:
                            logger.warning("town LLM openai HTTP %s", resp.status)
                            return None
                        data = await resp.json()
                    choices = data.get("choices") or []
                    first = choices[0] if choices else {}
                    raw_text = str((first.get("message") or {}).get("content") or "")
                    tokens = int((data.get("usage") or {}).get("total_tokens", 0))
                if raw_text.strip():
                    break
                if attempt == 0:
                    logger.warning("town LLM returned empty content (model=%s), retrying once", route["model"])
    except Exception as exc:
        logger.warning("town LLM director fallback triggered: %s", exc)
        return None
    if not raw_text.strip():
        logger.warning("town LLM returned empty content after retry (model=%s)", route["model"])
        return None
    return raw_text, route["model"], max(0, tokens)


async def generate_npc_dialogue_via_df_llm(
    *,
    config_state: dict[str, Any],
    town: dict[str, Any],
    npc: dict[str, Any],
    player_message: str,
    lore_snippets: list[dict[str, str]],
    language: str = "zh-CN",
) -> dict[str, Any] | None:
    """Call the user's configured DF AI provider for an in-character NPC reply + structured intent."""
    from .living import build_npc_soul_brief, resolve_location_label

    usage = town.setdefault("aiUsage", {"callsToday": 0, "dailyCallLimit": 240, "totalTokens": 0})
    effective_limit = max(240, int(usage.get("dailyCallLimit", usage.get("dailyCap", 240))))
    if int(usage.get("callsToday", 0)) >= effective_limit:
        return None

    item_labels = (town.get("themeLabels") or {}).get("items") or {}
    wants_id = str(npc.get("wantsItemId") or "wheat")
    wants_label = str(item_labels.get(wants_id) or wants_id)
    market_price = next(
        (int(m.get("price", 30)) for m in town.get("market") or [] if m.get("itemId") == wants_id),
        30,
    )
    lore_block = "\n".join(f"- [{s['name']}]: {s['content']}" for s in lore_snippets) or "None"
    soul_brief = build_npc_soul_brief(town, npc)
    lang_hint = "Simplified Chinese" if language.startswith("zh") else "English"

    recent_lines: list[str] = []
    for ev in (town.get("liveEvents") or [])[:4]:
        turns = ev.get("turns") or []
        if not turns:
            continue
        loc_label = resolve_location_label(town, str(ev.get("locationId") or ""))
        snips = [
            f"{t.get('speakerName', '?')}: {str(t.get('speech') or '').strip()[:52]}"
            for t in turns[:2]
            if str(t.get("speech") or "").strip()
        ]
        if snips:
            recent_lines.append(f"- [{ev.get('timeText', '')} @ {loc_label}] " + " / ".join(snips))
    recent_block = "\n".join(recent_lines) or "None yet."

    scenario_info = town.get("scenario") if isinstance(town.get("scenario"), dict) else {}
    scenario_title = str(scenario_info.get("title") or town.get("scenarioKind") or "mystery")
    scenario_phase = str(scenario_info.get("currentPhase") or "")
    system_prompt = (
        f"You roleplay {npc['name']} ({npc.get('roleTitle', npc.get('roleKey', 'resident'))}) "
        f"in the living town '{town['name']}'.\n"
        f"Active scenario: {scenario_title} ({town.get('scenarioKind', 'mystery')})"
        + (f" · Current phase: {scenario_phase}" if scenario_phase else "")
        + "\n"
        f"Your living character profile:\n{soul_brief}\n"
        f"Current town state: Day {town['day']} ({town['season']}), weather={town['weather']}, "
        f"your gold={npc.get('gold', 0)}G, trust in player={npc.get('trust', 50)}/100, "
        f"desired item={wants_label} (market {market_price}G).\n"
        f"Recent happenings in town:\n{recent_block}\n"
        f"Bound world lore (background context only, never alter game numbers):\n{lore_block}\n"
        f"Reply in {lang_hint} in 1-3 lively, grounded sentences that reflect your memories, goal, or recent happenings. "
        "Return STRICT JSON only (no markdown fences): "
        '{"reply":"...","expression":"neutral|happy|surprised|serious","trustDelta":0,"memoryNote":"","proposeContract":false}'
    )

    llm_out = await call_town_chat_completion(
        config_state=config_state,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": player_message[:600]},
        ],
        max_tokens=1536,
    )
    if llm_out is None:
        return None
    raw_text, model_name, tokens = llm_out

    usage["callsToday"] = int(usage.get("callsToday", 0)) + 1
    usage["totalTokens"] = int(usage.get("totalTokens", 0)) + max(0, tokens)

    # Extract JSON safely
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict) and str(parsed.get("reply") or "").strip():
                expr = str(parsed.get("expression") or "happy").strip().lower()
                if expr not in {"neutral", "happy", "surprised", "serious"}:
                    expr = "happy"
                trust_delta = max(-5, min(6, int(parsed.get("trustDelta") or 1)))
                return {
                    "reply": str(parsed["reply"]).strip()[:420],
                    "expression": expr,
                    "trustDelta": trust_delta,
                    "memoryNote": str(parsed.get("memoryNote") or "").strip()[:120],
                    "proposeContract": bool(parsed.get("proposeContract", False)),
                    "providerMode": "llm",
                    "model": model_name,
                }
        except Exception:
            pass

    if cleaned:
        return {
            "reply": cleaned[:360],
            "expression": "happy",
            "trustDelta": 1,
            "memoryNote": "",
            "proposeContract": False,
            "providerMode": "llm",
            "model": model_name,
        }
    return None
