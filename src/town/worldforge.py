"""World Forge, 4-Source Lorebook, Partial Replacement, Multi-Zone & Canonical AI Status for /town.

Strictly obeys DiceFrame architectural contracts:
- Read-only access to DF adventures & lorebooks (never mutates DF saves or packages).
- Strictly uses canonical `ai_providers` catalog + `*_provider_ref` (zero legacy direct URL/key fields).
- Zero runtime CJK string literals in Python.
"""

from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path
from typing import Any

import aiohttp

from src.ai_providers import is_llm_config_ready, provider_secret_key, resolve_provider
from src.openai_endpoints import openai_endpoint_url

from .bridges import call_town_chat_completion
from .chromakey import process_single_prop_greenscreen
from .gameplay import ensure_gameplay_state
from .themes import get_lore_fallback_templates, get_npc_archetypes, get_scenario_template, list_sprite_wardrobe


def parse_imported_lore_text(raw_text: str, *, filename: str = "", source: str = "import") -> list[dict[str, Any]]:
    """Parse uploaded .txt / .md / .json / SillyTavern World Info into normalized lore entries."""
    text = str(raw_text or "").strip()
    if not text:
        return []

    entries: list[dict[str, Any]] = []

    # 1. Attempt JSON (SillyTavern World Info or plain entry array)
    if text.startswith("{") or text.startswith("["):
        try:
            parsed = json.loads(text)
            raw_list: list[Any] = []
            if isinstance(parsed, list):
                raw_list = parsed
            elif isinstance(parsed, dict):
                if isinstance(parsed.get("entries"), dict):
                    raw_list = list(parsed["entries"].values())
                elif isinstance(parsed.get("entries"), list):
                    raw_list = parsed["entries"]
                elif isinstance(parsed.get("lore"), list):
                    raw_list = parsed["lore"]

            for idx, item in enumerate(raw_list[:60]):
                if not isinstance(item, dict):
                    continue
                content = str(item.get("content") or item.get("text") or item.get("body") or "").strip()
                if not content:
                    continue
                title = str(
                    item.get("title")
                    or item.get("comment")
                    or item.get("name")
                    or f"Entry {idx + 1}"
                ).strip()[:80]
                raw_kw = item.get("keywords") or item.get("key") or item.get("keys") or []
                if isinstance(raw_kw, str):
                    kws = [k.strip()[:40] for k in raw_kw.split(",") if k.strip()][:12]
                elif isinstance(raw_kw, list):
                    kws = [str(k).strip()[:40] for k in raw_kw if str(k).strip()][:12]
                else:
                    kws = []
                entries.append(
                    {
                        "id": f"lore-{secrets.token_hex(4)}",
                        "title": title,
                        "keywords": kws,
                        "content": content[:1200],
                        "source": source,
                    }
                )
            if entries:
                return entries
        except Exception:
            pass

    # 2. Markdown headings (# / ## / ###) or double-newline paragraphs
    heading_blocks = re.split(r"(?m)^#{1,3}\s+", text)
    if len(heading_blocks) > 1:
        for idx, block in enumerate(heading_blocks):
            clean = block.strip()
            if not clean:
                continue
            lines = clean.splitlines()
            title = lines[0].strip()[:80]
            body = "\n".join(lines[1:]).strip()
            if not body:
                body = title
                title = f"{Path(filename).stem or 'Note'} #{idx + 1}"[:80]
            entries.append(
                {
                    "id": f"lore-{secrets.token_hex(4)}",
                    "title": title,
                    "keywords": [w for w in re.split(r"[\s,;/]+", title) if len(w) >= 2][:6],
                    "content": body[:1200],
                    "source": source,
                }
            )
    else:
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        base_name = Path(filename).stem if filename else "Lore"
        for idx, para in enumerate(paragraphs[:40]):
            first_line = para.splitlines()[0].strip()[:48]
            entries.append(
                {
                    "id": f"lore-{secrets.token_hex(4)}",
                    "title": first_line or f"{base_name} #{idx + 1}",
                    "keywords": [w for w in re.split(r"[\s,;/]+", first_line) if len(w) >= 2][:5],
                    "content": para[:1200],
                    "source": source,
                }
            )
    return entries[:60]


async def generate_lore_via_llm(
    config_state: dict[str, Any],
    *,
    topic: str,
    style_hint: str = "",
    language: str = "zh-CN",
) -> dict[str, Any]:
    """Generate 5 structured worldbook entries via canonical LLM provider (with offline fallback)."""
    clean_topic = str(topic or "").strip()[:160]
    if not clean_topic:
        return {"ok": False, "code": "missing_topic", "entries": []}

    lang_hint = "Simplified Chinese" if str(language).startswith("zh") else "English"
    system_prompt = (
        f"You are a tabletop RPG worldbuilder. Reply STRICTLY in {lang_hint} as a JSON array of 5 objects:\n"
        '[{"title":"...","keywords":["k1","k2"],"content":"2-3 crisp sentences"}]\n'
        "Cover: Geography/Landmark, Local Faction, Taboo/Rule, Rumor/Secret, Iconic Relic/Specialty. "
        "No markdown fences, pure JSON array only."
    )
    user_prompt = f"World concept: {clean_topic}\nVisual & tone style: {style_hint or 'Handcrafted RPG town'}"

    llm_out = await call_town_chat_completion(
        config_state=config_state,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=720,
    )
    if llm_out is not None:
        raw, model_name, _tokens = llm_out
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                parsed = parsed.get("entries") or []
            entries = parse_imported_lore_text(json.dumps(parsed, ensure_ascii=False), source="ai")
            if entries:
                return {"ok": True, "mode": "llm", "model": model_name, "entries": entries[:8]}
        except Exception:
            pass

    # Clean localized offline fallback when LLM is not yet configured
    raw_templates = get_lore_fallback_templates(language)
    fallback_entries: list[dict[str, Any]] = []
    for row in raw_templates:
        if not isinstance(row, list) or len(row) < 3:
            continue
        tag = str(row[0])
        base_kws = [str(k) for k in (row[1] if isinstance(row[1], list) else []) if str(k).strip()]
        body = str(row[2]).replace("{topic}", clean_topic)
        fallback_entries.append(
            {
                "id": f"lore-{secrets.token_hex(4)}",
                "title": f"{clean_topic[:24]} · {tag}",
                "keywords": [*base_kws, clean_topic[:16]],
                "content": body,
                "source": "offline_template",
            }
        )
    return {"ok": True, "mode": "offline_template", "model": "", "entries": fallback_entries}


async def generate_scenario_via_llm(
    config_state: dict[str, Any],
    *,
    prompt: str,
    theme_id: str = "mistbrook",
    language: str = "zh-CN",
) -> dict[str, Any]:
    """Generate a playable 3-phase TRPG town scenario from a 1-sentence user prompt."""
    clean_prompt = str(prompt or "").strip()[:240]
    if not clean_prompt:
        return {"ok": False, "code": "missing_prompt"}

    lang_hint = "Simplified Chinese" if str(language).startswith("zh") else "English"
    system_prompt = (
        f"You are a TRPG scenario designer. Reply STRICTLY in {lang_hint} as one JSON object:\n"
        '{"title":"short title <=24 chars","hook":"2-sentence mystery/drama hook <=140 chars",'
        '"phases":["Phase 1","Phase 2","Phase 3"]}\n'
        "No markdown fences, JSON only."
    )
    user_prompt = f"Theme preset: {theme_id}\nPremise: {clean_prompt}"

    llm_out = await call_town_chat_completion(
        config_state=config_state,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=360,
    )
    if llm_out is not None:
        raw, model_name, _tokens = llm_out
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict) and str(parsed.get("title") or "").strip():
                phases = [str(p).strip()[:80] for p in (parsed.get("phases") or []) if str(p).strip()][:4]
                return {
                    "ok": True,
                    "mode": "llm",
                    "model": model_name,
                    "scenario": {
                        "title": str(parsed.get("title") or "")[:72],
                        "hook": str(parsed.get("hook") or clean_prompt)[:240],
                        "phases": phases or ["Act I", "Act II", "Act III"],
                        "source": "ai",
                    },
                }
        except Exception:
            pass

    fallback_phases = (
        list(get_scenario_template("mystery").get("phases") or [])
        if str(language).strip().lower().startswith("zh")
        else ["Gathering Whispers", "Crossroads of Doubt", "Final Reckoning"]
    )
    return {
        "ok": True,
        "mode": "offline_template",
        "model": "",
        "scenario": {
            "title": clean_prompt[:36],
            "hook": clean_prompt[:220],
            "phases": fallback_phases or ["Act I", "Act II", "Act III"],
            "source": "custom",
        },
    }


async def generate_npc_via_llm(
    config_state: dict[str, Any],
    *,
    prompt: str = "",
    theme_id: str = "mistbrook",
    language: str = "zh-CN",
) -> dict[str, Any]:
    """Generate one custom resident profile via canonical LLM provider (with offline fallback)."""
    clean_prompt = str(prompt or "").strip()[:200]
    wardrobe = list_sprite_wardrobe()
    picked = wardrobe[secrets.randbelow(len(wardrobe))] if wardrobe else {}
    lang_hint = "Simplified Chinese" if str(language).startswith("zh") else "English"

    system_prompt = (
        f"You design memorable tabletop RPG town residents. Reply STRICTLY in {lang_hint} as one JSON object:\n"
        '{"name":"2-4 char name","roleTitle":"short title","personality":"2 crisp sentences with a subtle secret","greeting":"1 short opening line"}\n'
        "No markdown fences, JSON only."
    )
    user_prompt = f"Theme: {theme_id}\nIdea: {clean_prompt or 'An intriguing resident with a hidden past'}"
    llm_out = await call_town_chat_completion(
        config_state=config_state,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=240,
    )
    if llm_out is not None:
        raw, model_name, _tokens = llm_out
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict) and str(parsed.get("name") or "").strip():
                return {
                    "ok": True,
                    "mode": "llm",
                    "model": model_name,
                    "npc": {
                        "id": f"npc-ai-{secrets.token_hex(4)}",
                        "name": str(parsed.get("name") or "")[:24],
                        "roleTitle": str(parsed.get("roleTitle") or "Traveler")[:28],
                        "personality": str(parsed.get("personality") or "")[:240],
                        "greeting": str(parsed.get("greeting") or "")[:140],
                        "avatarUrl": str(picked.get("portraitUrl") or ""),
                        "spriteSheetUrl": str(picked.get("spriteSheetUrl") or ""),
                        "accentColor": "#d4a656",
                    },
                }
        except Exception:
            pass

    archetypes = get_npc_archetypes(language)
    if not archetypes:
        archetypes = [
            ["Lin Mo", "Clockmaker", "Collects stopped pocket watches and remembers every midnight visitor.", "Time rarely stands still here."],
            ["Rowan", "Cartographer", "Maps forgotten shortcuts and trades rumors for rare tea leaves.", "Every alley hides a second door."],
        ]
    picked_arch = archetypes[secrets.randbelow(len(archetypes))]
    n_name, n_role, n_pers, n_greet = (
        str(picked_arch[0]),
        str(picked_arch[1]),
        str(picked_arch[2]),
        str(picked_arch[3]),
    )
    return {
        "ok": True,
        "mode": "offline_template",
        "model": "",
        "npc": {
            "id": f"npc-gen-{secrets.token_hex(4)}",
            "name": clean_prompt[:16] if clean_prompt and len(clean_prompt) <= 12 else n_name,
            "roleTitle": n_role,
            "personality": clean_prompt or n_pers,
            "greeting": n_greet,
            "avatarUrl": str(picked.get("portraitUrl") or ""),
            "spriteSheetUrl": str(picked.get("spriteSheetUrl") or ""),
            "accentColor": "#d4a656",
        },
    }


def _scan_adventure_dirs(data_dir: Path) -> list[tuple[str, Path]]:
    roots: list[tuple[str, Path]] = []
    project_templates = Path(__file__).resolve().parents[2] / "templates" / "adventures"
    if project_templates.is_dir():
        roots.append(("builtin", project_templates))
    user_adv = Path(data_dir) / "adventures"
    if user_adv.is_dir() and user_adv.resolve() != project_templates.resolve():
        roots.append(("user", user_adv))
    return roots


def list_df_adventures(data_dir: Path) -> list[dict[str, Any]]:
    """Read-only listing of available DiceFrame adventure packages."""
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source_kind, root in _scan_adventure_dirs(data_dir):
        for folder in sorted(root.iterdir()):
            if not folder.is_dir():
                continue
            manifest_path = folder / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(manifest, dict):
                continue
            adv_id = str(manifest.get("id") or folder.name).strip()
            if not adv_id or adv_id in seen:
                continue
            seen.add(adv_id)
            title = str(manifest.get("name") or manifest.get("title") or adv_id).strip()[:80]
            summary = str(manifest.get("description") or manifest.get("summary") or "").strip()[:220]
            rule_id = str(manifest.get("rule_id") or manifest.get("ruleset") or "").strip()[:40]
            items.append(
                {
                    "id": adv_id,
                    "title": title,
                    "summary": summary,
                    "ruleId": rule_id,
                    "source": source_kind,
                }
            )
    return items[:60]


def compile_adventure_to_scenario(data_dir: Path, adventure_id: str) -> dict[str, Any] | None:
    """Compile a DiceFrame adventure package manifest (read-only) into a town scenario."""
    target_id = str(adventure_id or "").strip()
    if not target_id:
        return None
    for _source_kind, root in _scan_adventure_dirs(data_dir):
        for folder in sorted(root.iterdir()):
            manifest_path = folder / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(manifest, dict):
                continue
            adv_id = str(manifest.get("id") or folder.name).strip()
            if adv_id != target_id:
                continue
            title = str(manifest.get("name") or manifest.get("title") or adv_id).strip()[:72]
            hook = str(manifest.get("description") or manifest.get("summary") or title).strip()[:240]
            raw_acts = manifest.get("acts") or manifest.get("chapters") or []
            phases: list[str] = []
            if isinstance(raw_acts, list):
                for act in raw_acts[:4]:
                    if isinstance(act, dict) and act.get("title"):
                        phases.append(str(act["title"]).strip()[:80])
                    elif isinstance(act, str) and act.strip():
                        phases.append(act.strip()[:80])
            return {
                "title": title,
                "hook": hook,
                "phases": phases or ["Arrival", "Investigation", "Climax"],
                "source": "df_adventure",
                "adventureId": adv_id,
            }
    return None


def upgrade_building_plot(town: dict[str, Any], plot_id: str) -> dict[str, Any]:
    """Upgrade a Layer-1 building plot (Lv.1 -> Lv.3) to boost town prosperity."""
    ensure_gameplay_state(town)
    plots = town.get("buildingPlots") or []
    plot = next((p for p in plots if p.get("id") == plot_id), None)
    if plot is None:
        return {"ok": False, "code": "plot_not_found"}
    level = int(plot.get("level", 1))
    max_level = int(plot.get("maxLevel", 3))
    if level >= max_level:
        return {"ok": False, "code": "plot_max_level"}

    sandbox = bool(town.get("sandboxEnabled") or town.get("playMode") == "sandbox")
    cost_gold = int(plot.get("upgradeCostGold", 140)) * level
    cost_wood = int(plot.get("upgradeCostWood", 6)) * level

    if not sandbox:
        if int(town.get("gold", 0)) < cost_gold:
            return {"ok": False, "code": "not_enough_gold", "required": cost_gold}
        wood_item = next((i for i in (town.get("inventory") or []) if i.get("id") == "wood"), None)
        if wood_item is None or int(wood_item.get("quantity", 0)) < cost_wood:
            return {"ok": False, "code": "not_enough_wood", "required": cost_wood}
        town["gold"] = int(town.get("gold", 0)) - cost_gold
        wood_item["quantity"] = int(wood_item.get("quantity", 0)) - cost_wood

    plot["level"] = level + 1
    town["decorScore"] = int(town.get("decorScore", 65)) + 15
    town["reputation"] = min(100, int(town.get("reputation", 50)) + 5)
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "plot": plot}


def apply_plot_custom_image(
    data_dir: Path,
    town: dict[str, Any],
    plot_id: str,
    raw_bytes: bytes,
    *,
    style_tag: str = "",
) -> dict[str, Any]:
    """Persist a green-screen/transparent PNG override for a single building plot (partial replacement)."""
    ensure_gameplay_state(town)
    plots = town.get("buildingPlots") or []
    plot = next((p for p in plots if p.get("id") == plot_id), None)
    if plot is None:
        return {"ok": False, "code": "plot_not_found"}

    clean_png = process_single_prop_greenscreen(raw_bytes, max_side=768)
    asset_id = f"plot-{secrets.token_hex(6)}"
    out_dir = Path(data_dir) / "towns" / "custom_assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{asset_id}.png").write_bytes(clean_png)

    url = f"/api/town/custom-assets/{asset_id}.png"
    plot["customImageUrl"] = url
    if style_tag:
        plot["styleTag"] = str(style_tag).strip()[:40]
    town["decorScore"] = int(town.get("decorScore", 65)) + 10
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "plot": plot, "assetUrl": url}


def clear_plot_custom_image(town: dict[str, Any], plot_id: str) -> dict[str, Any]:
    """Revert a building plot back to the base map artwork."""
    ensure_gameplay_state(town)
    plots = town.get("buildingPlots") or []
    plot = next((p for p in plots if p.get("id") == plot_id), None)
    if plot is None:
        return {"ok": False, "code": "plot_not_found"}
    plot["customImageUrl"] = ""
    plot["styleTag"] = ""
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "plot": plot}


def mutate_decor_prop(
    town: dict[str, Any],
    *,
    action: str,
    prop_id: str = "",
    prop_kind: str = "bench",
    label: str = "",
    image_url: str = "",
    x: int = 800,
    y: int = 600,
    scale: float = 1.0,
    rot_y: float = 0.0,
) -> dict[str, Any]:
    """Add, move, update, or remove movable 3D buildings & decor props, syncing AI locations."""
    from .map_ai import validate_prop_placement
    from .map_templates import sync_custom_building_locations

    ensure_gameplay_state(town)
    props: list[dict[str, Any]] = town.setdefault("decorProps", [])
    act = str(action or "add").strip().lower()
    if act == "clear_all":
        active_zone = str(town.get("activeZoneId") or "main")
        town["decorProps"] = [p for p in props if str(p.get("zoneId") or "main") != active_zone]
        sync_custom_building_locations(town)
        town["updatedAt"] = int(time.time() * 1000)
        return {"ok": True, "decorProps": town["decorProps"]}
    if act == "remove":
        before = len(props)
        town["decorProps"] = [p for p in props if p.get("id") != prop_id]
        if len(town["decorProps"]) < before:
            sync_custom_building_locations(town)
            town["updatedAt"] = int(time.time() * 1000)
            return {"ok": True, "decorProps": town["decorProps"]}
        return {"ok": False, "code": "prop_not_found", "decorProps": town["decorProps"]}
    if act in {"move", "update", "rename"}:
        found = next((p for p in props if p.get("id") == prop_id), None)
        if found is None:
            return {"ok": False, "code": "prop_not_found"}
        if act == "move" or (x > 0 and y > 0 and act == "update"):
            found["x"] = max(32, min(4096, int(x)))
            found["y"] = max(32, min(4096, int(y)))
        if label and str(label).strip():
            found["label"] = str(label).strip()[:40]
        if scale:
            found["scale"] = max(0.3, min(3.0, float(scale)))
        found["rotY"] = float(rot_y if act != "rename" else found.get("rotY", 0.0)) % 360.0
        sync_custom_building_locations(town)
        town["updatedAt"] = int(time.time() * 1000)
        return {"ok": True, "prop": found, "decorProps": props}
    if len(props) >= 120:
        return {"ok": False, "code": "prop_limit_reached"}
    check = validate_prop_placement(town, x=int(x), y=int(y), prop_kind=prop_kind)
    if not check.get("ok"):
        return check
    new_prop = {
        "id": prop_id or f"prop-{secrets.token_hex(4)}",
        "kind": str(check["kind"]),
        "isNightLight": bool(check["isNightLight"]),
        "label": str(label or check["kind"]).strip()[:40],
        "imageUrl": str(image_url or "").strip()[:240],
        "x": int(check["x"]),
        "y": int(check["y"]),
        "scale": max(0.3, min(3.0, float(scale))),
        "rotY": float(rot_y or 0.0) % 360.0,
        "zoneId": str(town.get("activeZoneId") or "main"),
    }
    props.append(new_prop)
    sync_custom_building_locations(town)
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "prop": new_prop, "decorProps": props}


def save_custom_zone_map(
    data_dir: Path,
    town: dict[str, Any],
    *,
    zone_id: str,
    zone_name: str,
    kind: str,
    image_bytes: bytes | None,
    tmj_dict: dict[str, Any],
    world_width: int,
    world_height: int,
) -> dict[str, Any]:
    """Persist a World Forge custom background PNG + painted map.tmj and attach it to a Zone."""
    ensure_gameplay_state(town)
    if not isinstance(tmj_dict, dict) or not isinstance(tmj_dict.get("layers"), list):
        return {"ok": False, "code": "invalid_tmj"}

    map_id = f"map-{secrets.token_hex(6)}"
    out_dir = Path(data_dir) / "towns" / "custom_maps" / map_id
    out_dir.mkdir(parents=True, exist_ok=True)

    clean_zone_id = "".join(ch for ch in str(zone_id or "custom") if ch.isalnum() or ch in {"-", "_"})[:32] or "custom"
    existing = next((z for z in (town.get("zones") or []) if z.get("id") == clean_zone_id), None)

    map_url = str((existing or {}).get("mapUrl") or town.get("mapUrl") or "")
    if image_bytes:
        try:
            from PIL import Image
            import io as _io

            im = Image.open(_io.BytesIO(image_bytes)).convert("RGBA")
            im.thumbnail((4096, 4096), Image.Resampling.LANCZOS)
            buf = _io.BytesIO()
            im.save(buf, format="PNG")
            (out_dir / "background.png").write_bytes(buf.getvalue())
            map_url = f"/api/town/custom-maps/{map_id}/background.png"
        except Exception:
            return {"ok": False, "code": "invalid_image_data"}

    (out_dir / "map.tmj").write_text(json.dumps(tmj_dict, ensure_ascii=False), encoding="utf-8")
    tmj_url = f"/api/town/custom-maps/{map_id}/map.tmj"

    w_px = max(640, min(4096, int(world_width or 2048)))
    h_px = max(480, min(4096, int(world_height or 1152)))

    zone_obj = {
        "id": clean_zone_id,
        "kind": "interior" if kind == "interior" else "overworld",
        "nameKey": "zoneCustom",
        "customName": str(zone_name or clean_zone_id).strip()[:48],
        "mapUrl": map_url,
        "tmjUrl": tmj_url,
        "worldWidth": w_px,
        "worldHeight": h_px,
        "isCustom": True,
    }
    zones: list[dict[str, Any]] = town.setdefault("zones", [])
    if existing is not None:
        existing.update(zone_obj)
    else:
        zones.append(zone_obj)

    town["activeZoneId"] = clean_zone_id
    town["mapUrl"] = map_url
    town["tmjUrl"] = tmj_url
    town["worldWidth"] = w_px
    town["worldHeight"] = h_px

    # Sync custom drag-boxed named rooms / indoor shelter zones from TMJ into town locations
    loc_layer = next(
        (l for l in (tmj_dict.get("layers") or []) if isinstance(l, dict) and l.get("type") == "objectgroup" and l.get("name") == "locations"),
        None,
    )
    if loc_layer and isinstance(loc_layer.get("objects"), list) and len(loc_layer["objects"]) > 0:
        synced_locs: list[dict[str, Any]] = []
        for idx, obj in enumerate(loc_layer["objects"][:16]):
            if not isinstance(obj, dict):
                continue
            raw_name = str(obj.get("name") or f"area_{idx + 1}").strip()[:48]
            loc_id = "".join(ch for ch in raw_name.lower() if ch.isalnum() or ch in {"_", "-"})[:28] or f"zone_{idx + 1}"
            props = obj.get("properties") or []
            indoor = any(
                isinstance(p, dict) and p.get("name") == "indoor" and bool(p.get("value"))
                for p in props
            ) or bool(obj.get("indoor"))
            synced_locs.append(
                {
                    "id": loc_id,
                    "name": raw_name,
                    "indoor": indoor,
                    "x": int(obj.get("x", 0)),
                    "y": int(obj.get("y", 0)),
                    "w": max(48, int(obj.get("width", 160))),
                    "h": max(48, int(obj.get("height", 120))),
                }
            )
        if synced_locs:
            town["locations"] = synced_locs

    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "zone": zone_obj}


def switch_active_zone(town: dict[str, Any], zone_id: str) -> dict[str, Any]:
    """Switch active map zone seamlessly across the Multi-Zone Atlas."""
    ensure_gameplay_state(town)
    zones = town.get("zones") or []
    target = next((z for z in zones if z.get("id") == zone_id), None)
    if target is None:
        return {"ok": False, "code": "zone_not_found"}
    town["activeZoneId"] = str(target["id"])
    town["mapUrl"] = str(target.get("mapUrl") or town.get("mapUrl") or "")
    town["tmjUrl"] = str(target.get("tmjUrl") or town.get("tmjUrl") or "")
    town["worldWidth"] = int(target.get("worldWidth", town.get("worldWidth", 2752)))
    town["worldHeight"] = int(target.get("worldHeight", town.get("worldHeight", 1536)))
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "zone": target}


def invite_visitor_card(
    town: dict[str, Any],
    *,
    name: str,
    origin_town: str = "",
    note: str = "",
    sprite_sheet_url: str = "",
    portrait_url: str = "",
) -> dict[str, Any]:
    """Host an async visiting traveler from another town or friend share."""
    ensure_gameplay_state(town)
    clean_name = str(name or "").strip()[:28]
    if not clean_name:
        return {"ok": False, "code": "missing_visitor_name"}
    wardrobe = list_sprite_wardrobe()
    picked = wardrobe[len(town.get("visitors") or []) % len(wardrobe)] if wardrobe else {}
    visitor = {
        "id": f"vis-{secrets.token_hex(4)}",
        "name": clean_name,
        "originTown": str(origin_town or "Faraway Harbor").strip()[:48],
        "note": str(note or "Passing through with tales from beyond the ridge.").strip()[:180],
        "daysRemaining": 3,
        "arrivedDay": int(town.get("day", 1)),
        "spriteSheetUrl": str(sprite_sheet_url or picked.get("spriteSheetUrl") or ""),
        "portraitUrl": str(portrait_url or picked.get("portraitUrl") or ""),
    }
    visitors: list[dict[str, Any]] = town.setdefault("visitors", [])
    visitors.insert(0, visitor)
    del visitors[12:]

    gazette = town.setdefault("gazette", [])
    gazette.insert(
        0,
        {
            "id": f"vis-ev-{int(time.time() * 1000)}",
            "day": int(town.get("day", 1)),
            "tag": "social",
            "text": f"[Visitor] {clean_name} ({visitor['originTown']}): {visitor['note']}",
        },
    )
    del gazette[24:]
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "visitor": visitor}


def get_town_ai_status(config_state: dict[str, Any]) -> dict[str, Any]:
    """Read-only probe of canonical ai_providers, LLM readiness, and ImageGen readiness."""
    llm_ref = str(config_state.get("llm_provider_ref") or "").strip()
    llm_model = str(config_state.get("model") or "").strip()
    llm_ready = is_llm_config_ready(config_state)

    img_enabled = bool(config_state.get("imagegen_enabled", False))
    img_ref = str(config_state.get("imagegen_provider_ref") or "").strip()
    img_model = str(config_state.get("imagegen_model") or "").strip()
    img_provider = resolve_provider(config_state, img_ref) if img_ref else None
    img_ready = bool(img_enabled and img_provider and img_provider.get("base_url") and img_model)

    providers_public: list[dict[str, Any]] = []
    for entry in config_state.get("ai_providers") or []:
        if not isinstance(entry, dict):
            continue
        pid = str(entry.get("id") or "").strip()
        if not pid:
            continue
        providers_public.append(
            {
                "id": pid,
                "name": str(entry.get("name") or pid),
                "baseUrl": str(entry.get("base_url") or ""),
                "apiFormat": str(entry.get("api_format") or "openai"),
                "hasKey": bool(str(config_state.get(provider_secret_key(pid)) or "").strip()),
                "models": list(entry.get("models") or [])[:40],
            }
        )

    return {
        "ok": True,
        "llm": {
            "ready": llm_ready,
            "providerRef": llm_ref,
            "model": llm_model,
        },
        "imagegen": {
            "enabled": img_enabled,
            "ready": img_ready,
            "providerRef": img_ref,
            "model": img_model,
        },
        "providers": providers_public,
    }


async def test_canonical_provider(config_state: dict[str, Any], *, provider_ref: str) -> dict[str, Any]:
    """Lightweight connectivity probe against a canonical ai_providers entry."""
    provider = resolve_provider(config_state, provider_ref)
    if provider is None or not provider.get("base_url"):
        return {"ok": False, "code": "provider_not_found"}

    base_url = provider["base_url"].rstrip("/")
    api_key = provider["api_key"]
    api_format = provider["api_format"]
    timeout = aiohttp.ClientTimeout(total=8)

    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            if api_format == "anthropic":
                headers = {"anthropic-version": "2023-06-01"}
                if api_key:
                    headers["x-api-key"] = api_key
                models_url = f"{base_url}/models" if base_url.endswith("/v1") else f"{base_url}/v1/models"
                async with session.get(models_url, headers=headers) as resp:
                    return {"ok": resp.status < 500, "status": resp.status, "code": "reachable" if resp.status < 400 else "auth_or_path_warning"}
            else:
                headers = {}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
                url = openai_endpoint_url(base_url, "models")
                async with session.get(url, headers=headers) as resp:
                    return {"ok": resp.status < 400, "status": resp.status, "code": "reachable" if resp.status < 400 else "http_error"}
    except Exception:
        return {"ok": False, "code": "network_unreachable"}
