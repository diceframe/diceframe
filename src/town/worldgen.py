"""Deterministic seeded town map & initial state generator (theme-agnostic)."""

from __future__ import annotations

import copy
import hashlib
import random
import time
from typing import Any

from .gameplay import initialize_gameplay_state
from .living import hydrate_living_state
from .themes import get_theme

DEFAULT_WIDTH = 34
DEFAULT_HEIGHT = 24
VALID_BIOMES = frozenset({"valley", "lakeside", "forest"})


def tile_index(tx: int, ty: int, width: int) -> int:
    return ty * width + tx


def _seed_int(seed: str, biome: str) -> int:
    digest = hashlib.sha256(f"{seed}:{biome}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def generate_town_state(
    *,
    town_id: str,
    name: str,
    seed: str,
    biome: str,
    theme_id: str = "mistbrook",
    lorebook_world_ids: list[str] | None = None,
    player_profile: dict[str, Any] | None = None,
    play_style: str = "cozy",
    play_mode: str = "trpg",
    rule_system: str = "d20",
    doom_ticks: int | None = None,
    avatar_stats: dict[str, Any] | None = None,
    art_style: dict[str, Any] | None = None,
    custom_scenario: dict[str, Any] | None = None,
    custom_lore_entries: list[dict[str, Any]] | None = None,
    custom_npcs: list[dict[str, Any]] | None = None,
    initial_npcs: list[dict[str, Any]] | None = None,
    start_weather: str = "",
    start_minutes: int | None = None,
    storyteller: str = "dramatic",
    scenario_kind: str = "mystery",
) -> dict[str, Any]:
    theme = get_theme(theme_id)
    clean_biome = biome if biome in VALID_BIOMES else str(theme.get("default_biome") or "valley")
    clean_seed = str(seed or theme.get("default_seed") or "MIST-2026").strip()[:40]
    clean_name = str(name or theme.get("name") or "Mistbrook").strip()[:48]
    rng = random.Random(_seed_int(clean_seed, clean_biome))

    width = DEFAULT_WIDTH
    height = DEFAULT_HEIGHT
    tiles: list[str] = ["grass"] * (width * height)

    def set_tile(tx: int, ty: int, kind: str) -> None:
        if 0 <= tx < width and 0 <= ty < height:
            tiles[tile_index(tx, ty, width)] = kind

    def get_tile(tx: int, ty: int) -> str:
        if 0 <= tx < width and 0 <= ty < height:
            return tiles[tile_index(tx, ty, width)]
        return "water"

    # 1. Meadow wildflowers
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if rng.random() < 0.11:
                set_tile(x, y, "grass_flower")

    # 2. River or lakeside water geometry
    if clean_biome == "lakeside":
        cx = 24 + rng.randint(0, 2)
        cy = 17 + rng.randint(0, 1)
        for y in range(13, height - 1):
            for x in range(19, width - 1):
                dx = (x - cx) / 5.2
                dy = (y - cy) / 3.4
                if dx * dx + dy * dy <= 1.05 + (rng.random() - 0.5) * 0.16:
                    set_tile(x, y, "water")
    else:
        rx = 14 + rng.randint(0, 2)
        for y in range(height):
            if (y < 9 or y > 14) and y % 4 == 0 and rng.random() < 0.55:
                rx = max(12, min(18, rx + (-1 if rng.random() < 0.5 else 1)))
            set_tile(rx, y, "water")
            set_tile(rx + 1, y, "water")

    # 3. Town plaza & roads + bridge
    plaza_x, plaza_y = 21, 9
    for y in range(plaza_y, plaza_y + 5):
        for x in range(plaza_x, plaza_x + 7):
            set_tile(x, y, "stone_path")

    for x in range(4, 29):
        for dy in (0, 1):
            y = 11 + dy
            if get_tile(x, y) == "water":
                set_tile(x, y, "bridge")
            elif x >= plaza_x:
                set_tile(x, y, "stone_path")
            else:
                set_tile(x, y, "dirt_path")

    for y in range(6, 18):
        if get_tile(7, y) != "water":
            set_tile(7, y, "dirt_path")
    for y in range(6, 17):
        if get_tile(24, y) != "water":
            set_tile(24, y, "stone_path")

    # 4. Landmarks (labels driven purely by theme config)
    structures: list[dict[str, Any]] = [
        {"id": "b-farmhouse", "kind": "farmhouse", "tx": 4, "ty": 4, "width": 3, "height": 2, "labelKey": "farmhouse", "emitsLight": True},
        {"id": "b-tavern", "kind": "tavern", "tx": 19, "ty": 4, "width": 3, "height": 2, "labelKey": "tavern", "emitsLight": True},
        {"id": "b-smithy", "kind": "smithy", "tx": 26, "ty": 4, "width": 3, "height": 2, "labelKey": "smithy", "emitsLight": True},
        {"id": "b-store", "kind": "general_store", "tx": 26, "ty": 14, "width": 3, "height": 2, "labelKey": "general_store", "emitsLight": True},
        {"id": "b-mine", "kind": "mine_entrance", "tx": 30, "ty": 6, "width": 2, "height": 2, "labelKey": "mine_entrance", "emitsLight": True},
        {"id": "b-board", "kind": "notice_board", "tx": 23, "ty": 9, "width": 1, "height": 1, "labelKey": "notice_board"},
        {"id": "lamp-1", "kind": "lamp", "tx": 8, "ty": 10, "width": 1, "height": 1, "emitsLight": True},
        {"id": "lamp-2", "kind": "lamp", "tx": 20, "ty": 10, "width": 1, "height": 1, "emitsLight": True},
        {"id": "lamp-3", "kind": "lamp", "tx": 27, "ty": 10, "width": 1, "height": 1, "emitsLight": True},
        {"id": "lamp-4", "kind": "lamp", "tx": 23, "ty": 14, "width": 1, "height": 1, "emitsLight": True},
        {"id": "barrel-starter", "kind": "brew_barrel", "tx": 8, "ty": 6, "width": 1, "height": 1},
        {"id": "pot-starter", "kind": "flower_pot", "tx": 3, "ty": 6, "width": 1, "height": 1},
    ]

    # 5. Starter farm plots (3 mature wheat ready for immediate first-minute harvest)
    crops: dict[str, dict[str, Any]] = {}
    for y in range(14, 17):
        for x in range(4, 7):
            set_tile(x, y, "soil_wet" if y == 14 else "soil_dry")
            if y == 14:
                crops[f"{x},{y}"] = {"cropId": "wheat", "stage": 3, "wateredToday": True, "daysGrown": 3}
            elif y == 15:
                crops[f"{x},{y}"] = {"cropId": "berry", "stage": 2, "wateredToday": False, "daysGrown": 2}

    # 6. Perimeter trees & ore rocks without blocking doors/roads/farm
    occupied: set[tuple[int, int]] = set()
    for s in structures:
        for dy in range(-1, s["height"] + 1):
            for dx in range(-1, s["width"] + 1):
                occupied.add((s["tx"] + dx, s["ty"] + dy))

    tree_density = 0.22 if clean_biome == "forest" else 0.11
    deco_seq = 1
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if (x, y) in occupied:
                continue
            if 3 <= x <= 10 and 13 <= y <= 18:
                continue
            kind = get_tile(x, y)
            if kind not in {"grass", "grass_flower"}:
                continue
            is_edge = x <= 2 or x >= width - 3 or y <= 2 or y >= height - 3
            roll = rng.random()
            if (is_edge and roll < tree_density * 2.1) or (not is_edge and roll < tree_density * 0.45):
                structures.append({"id": f"tree-{deco_seq}", "kind": "tree", "tx": x, "ty": y, "width": 1, "height": 1})
                deco_seq += 1
                occupied.add((x, y))
            elif x >= 28 and roll > 0.93:
                structures.append({"id": f"rock-{deco_seq}", "kind": "rock", "tx": x, "ty": y, "width": 1, "height": 1})
                deco_seq += 1
                occupied.add((x, y))

    profile_in = player_profile if isinstance(player_profile, dict) else {}
    origin = str(profile_in.get("origin") or "farmer")
    if origin not in {"farmer", "merchant", "miner"}:
        origin = "farmer"
    clean_style = play_style if play_style in {"cozy", "rival", "sandbox"} else "cozy"
    clean_profile = {
        "name": str(profile_in.get("name") or "Player").strip()[:24] or "Player",
        "hairColor": str(profile_in.get("hairColor") or "#4a3525"),
        "outfitColor": str(profile_in.get("outfitColor") or "#2a7f62"),
        "skinColor": str(profile_in.get("skinColor") or "#fce0c8"),
        "accentColor": str(profile_in.get("accentColor") or "#f4a261"),
        "origin": origin,
        "avatarUrl": str(profile_in.get("avatarUrl") or "").strip()[:260],
        "spriteSheetUrl": str(profile_in.get("spriteSheetUrl") or "").strip()[:260],
    }

    inventory = [
        {"id": "seed_wheat", "nameKey": "seed_wheat", "category": "seed", "quantity": 12 if origin == "farmer" else 8, "basePrice": 12, "icon": "🌾"},
        {"id": "seed_berry", "nameKey": "seed_berry", "category": "seed", "quantity": 7 if origin == "farmer" else 5, "basePrice": 20, "icon": "🫐"},
        {"id": "wheat", "nameKey": "wheat", "category": "crop", "quantity": 4, "basePrice": 28, "icon": "🌿"},
        {"id": "berry", "nameKey": "berry", "category": "crop", "quantity": 3, "basePrice": 44, "icon": "🍓"},
        {"id": "bread", "nameKey": "bread", "category": "product", "quantity": 2, "basePrice": 58, "icon": "🍞"},
        {"id": "ale", "nameKey": "ale", "category": "product", "quantity": 1, "basePrice": 105, "icon": "🍺"},
        {"id": "grilled_fish", "nameKey": "grilled_fish", "category": "product", "quantity": 0, "basePrice": 74, "icon": "🍢"},
        {"id": "carp_feast", "nameKey": "carp_feast", "category": "product", "quantity": 0, "basePrice": 168, "icon": "🍲"},
        {"id": "wood", "nameKey": "wood", "category": "material", "quantity": 14, "basePrice": 15, "icon": "🪵"},
        {"id": "iron_ore", "nameKey": "iron_ore", "category": "material", "quantity": 8 if origin == "miner" else 3, "basePrice": 32, "icon": "⛏️"},
        {"id": "silver_ore", "nameKey": "silver_ore", "category": "material", "quantity": 0, "basePrice": 64, "icon": "🥈"},
        {"id": "crystal", "nameKey": "crystal", "category": "material", "quantity": 0, "basePrice": 135, "icon": "💎"},
        {"id": "steel_ingot", "nameKey": "steel_ingot", "category": "product", "quantity": 0, "basePrice": 88, "icon": "🧱"},
        {"id": "river_fish", "nameKey": "river_fish", "category": "crop", "quantity": 0, "basePrice": 38, "icon": "🐟"},
        {"id": "golden_carp", "nameKey": "golden_carp", "category": "crop", "quantity": 0, "basePrice": 92, "icon": "🐠"},
        {"id": "fence", "nameKey": "fence", "category": "structure", "quantity": 6, "basePrice": 18, "icon": "🚧"},
        {"id": "brew_barrel", "nameKey": "brew_barrel", "category": "structure", "quantity": 2, "basePrice": 75, "icon": "🛢️"},
        {"id": "lamp", "nameKey": "lamp", "category": "structure", "quantity": 3, "basePrice": 60, "icon": "🏮"},
        {"id": "flower_pot", "nameKey": "flower_pot", "category": "structure", "quantity": 3, "basePrice": 34, "icon": "🪴"},
        {"id": "shop_stall", "nameKey": "shop_stall", "category": "structure", "quantity": 1, "basePrice": 90, "icon": "🏪"},
    ]

    market = [
        {"itemId": "seed_wheat", "price": 12, "trend": "flat", "stock": 30},
        {"itemId": "seed_berry", "price": 20, "trend": "flat", "stock": 24},
        {"itemId": "wheat", "price": 30, "trend": "up", "stock": 12},
        {"itemId": "berry", "price": 46, "trend": "up", "stock": 8},
        {"itemId": "bread", "price": 60, "trend": "flat", "stock": 8},
        {"itemId": "ale", "price": 110, "trend": "up", "stock": 4},
        {"itemId": "grilled_fish", "price": 76, "trend": "flat", "stock": 5},
        {"itemId": "carp_feast", "price": 172, "trend": "up", "stock": 2},
        {"itemId": "wood", "price": 15, "trend": "flat", "stock": 40},
        {"itemId": "iron_ore", "price": 32, "trend": "up", "stock": 10},
        {"itemId": "silver_ore", "price": 66, "trend": "up", "stock": 5},
        {"itemId": "crystal", "price": 140, "trend": "up", "stock": 2},
        {"itemId": "steel_ingot", "price": 90, "trend": "flat", "stock": 4},
        {"itemId": "river_fish", "price": 38, "trend": "flat", "stock": 6},
        {"itemId": "golden_carp", "price": 96, "trend": "up", "stock": 2},
        {"itemId": "fence", "price": 18, "trend": "flat", "stock": 20},
        {"itemId": "lamp", "price": 60, "trend": "flat", "stock": 10},
        {"itemId": "flower_pot", "price": 34, "trend": "flat", "stock": 12},
    ]

    fest_cfg = copy.deepcopy(theme.get("festival") or {})
    festival_state = {
        "name": fest_cfg.get("name", "Harvest Festival"),
        "nextDay": int(fest_cfg.get("interval_days", 7)),
        "intervalDays": int(fest_cfg.get("interval_days", 7)),
        "prizeGold": int(fest_cfg.get("prize_gold", 380)),
        "active": False,
        "trophies": 0,
        "lastResult": None,
    }

    quests = [
        {**copy.deepcopy(q), "progress": 0, "completed": False, "claimed": False}
        for q in theme.get("quests", [])
    ]

    caravan_cfg = copy.deepcopy(theme.get("caravan") or {})
    caravan_state = {
        "name": caravan_cfg.get("name", "Caravan"),
        "nextArrivalDay": int(caravan_cfg.get("interval_days", 3)),
        "intervalDays": int(caravan_cfg.get("interval_days", 3)),
        "targetItemId": caravan_cfg.get("target_item_id", "ale"),
        "targetQty": int(caravan_cfg.get("target_qty", 2)),
        "baseBidCap": int(caravan_cfg.get("base_bid_cap", 150)),
        "rivalNpcId": caravan_cfg.get("rival_npc_id", "npc-raven"),
        "active": False,
        "lastResult": None,
    }

    proj_cfg = copy.deepcopy(theme.get("project") or {})
    project_state = {
        "id": proj_cfg.get("id", "proj-bridge"),
        "title": proj_cfg.get("title", "Bridge Restoration"),
        "requiredWood": int(proj_cfg.get("required_wood", 12)),
        "requiredGold": int(proj_cfg.get("required_gold", 120)),
        "rewardGold": int(proj_cfg.get("reward_gold", 260)),
        "contributedWood": 0,
        "contributedGold": 0,
        "completed": False,
        "customName": proj_cfg.get("default_name", ""),
    }

    theme_npcs = copy.deepcopy(theme.get("npcs") or [])
    theme_npc_by_id = {str(n.get("id") or ""): n for n in theme_npcs if isinstance(n, dict)}
    if isinstance(initial_npcs, list):
        raw_npcs: list[dict[str, Any]] = []
        for idx, item in enumerate(initial_npcs[:16]):
            if not isinstance(item, dict):
                continue
            cname = str(item.get("name") or "").strip()[:28]
            if not cname:
                continue
            cid = str(item.get("id") or f"npc-cast-{idx + 1}").strip()[:48]
            base = copy.deepcopy(theme_npc_by_id.get(cid) or {})
            slot = idx % 7
            base.update(
                {
                    "id": cid,
                    "name": cname,
                    "roleKey": str(base.get("roleKey") or "custom"),
                    "roleTitle": str(item.get("roleTitle") or base.get("roleTitle") or "Resident").strip()[:32],
                    "accentColor": str(item.get("accentColor") or base.get("accentColor") or "#d4a656"),
                    "hairColor": str(base.get("hairColor") or "#3b2416"),
                    "outfitColor": str(base.get("outfitColor") or "#2a7f62"),
                    "skinColor": str(base.get("skinColor") or "#fce0c8"),
                    "avatarUrl": str(item.get("avatarUrl") if item.get("avatarUrl") is not None else base.get("avatarUrl") or "")[:260],
                    "spriteSheetUrl": str(item.get("spriteSheetUrl") if item.get("spriteSheetUrl") is not None else base.get("spriteSheetUrl") or "")[:260],
                    "pixelX": int(base.get("pixelX", 920 + (slot % 4) * 210)),
                    "pixelY": int(base.get("pixelY", 680 + (slot // 4) * 180)),
                    "locationId": str(base.get("locationId") or "main_area"),
                    "tx": int(base.get("tx", 18 + (slot % 4) * 2)),
                    "ty": int(base.get("ty", 10 + (slot // 4) * 2)),
                    "homeTx": int(base.get("homeTx", 18)),
                    "homeTy": int(base.get("homeTy", 10)),
                    "workTx": int(base.get("workTx", 20)),
                    "workTy": int(base.get("workTy", 10)),
                    "gold": int(base.get("gold", 420)),
                    "trust": int(base.get("trust", 55)),
                    "mood": str(base.get("mood") or "neutral"),
                    "statusText": str(item.get("roleTitle") or base.get("statusText") or "Resident"),
                    "innerThought": str(base.get("innerThought") or ""),
                    "needs": base.get("needs") or {"energy": 82, "social": 70, "curiosity": 75, "peace": 72},
                    "relations": base.get("relations") or {},
                    "personalityKey": str(base.get("personalityKey") or "custom"),
                    "personality": str(item.get("personality") or base.get("personality") or base.get("persona") or "A resident of this town.").strip()[:280],
                    "greeting": str(item.get("greeting") or base.get("greeting") or base.get("catchphrase") or "Good day, traveler.").strip()[:160],
                    "memories": list(base.get("memories") or []),
                    "pendingWhisper": "",
                }
            )
            raw_npcs.append(base)
    else:
        raw_npcs = theme_npcs
    name_map = {str(n.get("id") or ""): str(n.get("name") or "") for n in raw_npcs}
    for n in raw_npcs:
        rels = n.get("relations")
        if isinstance(rels, dict):
            normalized_rels: dict[str, Any] = {}
            for target_id, val in rels.items():
                if isinstance(val, dict):
                    normalized_rels[target_id] = val
                elif isinstance(val, (int, float)):
                    score = max(0, min(100, int(50 + val)))
                    lbl = "ally" if score >= 75 else ("tense" if score <= 42 else "familiar")
                    normalized_rels[target_id] = {
                        "score": score,
                        "label": lbl,
                        "targetName": name_map.get(target_id, target_id),
                    }
            n["relations"] = normalized_rels
        if not n.get("personality") and n.get("persona"):
            n["personality"] = n["persona"]
        if not n.get("greeting") and n.get("catchphrase"):
            n["greeting"] = n["catchphrase"]

    for c_idx, c_npc in enumerate(custom_npcs or []):
        if not isinstance(c_npc, dict):
            continue
        c_name = str(c_npc.get("name") or "").strip()[:24]
        if not c_name:
            continue
        slot = (len(raw_npcs) + c_idx) % 6
        raw_npcs.append(
            {
                "id": str(c_npc.get("id") or f"npc-custom-{c_idx + 1}"),
                "name": c_name,
                "roleKey": "custom",
                "roleTitle": str(c_npc.get("roleTitle") or "Resident").strip()[:28],
                "accentColor": str(c_npc.get("accentColor") or "#c99738"),
                "hairColor": str(c_npc.get("hairColor") or "#3b2416"),
                "outfitColor": str(c_npc.get("outfitColor") or "#2a7f62"),
                "skinColor": "#fce0c8",
                "avatarUrl": str(c_npc.get("avatarUrl") or ""),
                "spriteSheetUrl": str(c_npc.get("spriteSheetUrl") or ""),
                "pixelX": int(c_npc.get("pixelX", 1180 + (slot % 3) * 140)),
                "pixelY": int(c_npc.get("pixelY", 780 + (slot // 3) * 90)),
                "locationId": str(c_npc.get("locationId") or "main_area"),
                "tx": 20 + (slot % 3) * 2,
                "ty": 10 + (slot // 3) * 2,
                "homeTx": 20,
                "homeTy": 10,
                "workTx": 22,
                "workTy": 10,
                "gold": 420,
                "trust": 55,
                "mood": "neutral",
                "statusText": str(c_npc.get("roleTitle") or "Resident"),
                "innerThought": "",
                "needs": {"energy": 85, "social": 70, "curiosity": 78, "peace": 74},
                "relations": {},
                "personalityKey": "custom",
                "personality": str(c_npc.get("personality") or "A custom resident of this town.").strip()[:280],
                "greeting": str(c_npc.get("greeting") or "Good day, traveler.").strip()[:160],
                "memories": [],
                "pendingWhisper": "",
            }
        )

    now_ms = int(time.time() * 1000)
    state = {
        "id": town_id,
        "name": clean_name,
        "themeId": theme["id"],
        "engineMode": str(theme.get("engineMode") or "legacy"),
        "worldPackId": str(theme.get("worldPackId") or theme["id"]),
        "worldWidth": int(theme.get("worldWidth", 1376)),
        "worldHeight": int(theme.get("worldHeight", 768)),
        "mapUrl": str(theme.get("mapUrl") or ""),
        "tmjUrl": str(theme.get("tmjUrl") or ""),
        "thumbnailUrl": str(theme.get("thumbnailUrl") or ""),
        "timeFormat": str(theme.get("timeFormat") or "standard"),
        "locations": copy.deepcopy(theme.get("locations") or []),
        "interactiveObjects": copy.deepcopy(theme.get("interactiveObjects") or []),
        "themeLabels": {
            "landmarks": copy.deepcopy(theme.get("landmark_labels") or {}),
            "items": copy.deepcopy(theme.get("item_labels") or {}),
            "craftRecipe": copy.deepcopy(theme.get("craft_recipe") or {}),
            "recipes": copy.deepcopy(theme.get("recipes") or []),
        },
        "playerProfile": clean_profile,
        "playStyle": clean_style,
        "reputation": 60 if origin == "merchant" else 50,
        "decorScore": 65,
        "mineDepth": 1,
        "shopShelf": [],
        "festival": festival_state,
        "welcomeBanner": {
            "npcId": theme.get("welcome_npc_id", "npc-maeve"),
            "text": theme.get("welcome_line", ""),
            "dismissed": False,
        },
        "seed": clean_seed,
        "biome": clean_biome,
        "createdAt": now_ms,
        "updatedAt": now_ms,
        "width": width,
        "height": height,
        "day": 1,
        "season": "spring",
        "minutesOfDay": max(0, min(1439, int(start_minutes))) if start_minutes is not None else int(theme.get("startMinutes", 450)),
        "weather": "rainy" if start_weather == "rainy" else "sunny",
        "gold": 600 if origin == "merchant" else 360,
        "stamina": 120 if origin == "farmer" else 100,
        "maxStamina": 120 if origin == "farmer" else 100,
        "recentFoods": [],
        "playerTx": 7,
        "playerTy": 11,
        "tiles": tiles,
        "crops": crops,
        "structures": structures,
        "inventory": inventory,
        "npcs": raw_npcs,
        "contracts": [],
        "market": market,
        "gazette": [
            {"id": f"init-{idx}", "day": 1, "tag": "market" if idx == 1 else "social", "text": text}
            for idx, text in enumerate(theme.get("initial_gazette") or [])
        ],
        "quests": quests,
        "stats": {
            "harvest_count": 0,
            "water_count": 0,
            "explore_count": 0,
            "sell_count": 0,
            "contract_count": 0,
        },
        "caravan": caravan_state,
        "project": project_state,
        "toolLevel": 2 if origin == "miner" else 1,
        "mailbox": [],
        "shareCode": "",
        "lorebookWorldIds": list(lorebook_world_ids or []),
        "aiUsage": {"callsToday": 0, "dailyCallLimit": 240, "totalTokens": 0},
        "sandboxEnabled": clean_style == "sandbox" or play_mode == "sandbox",
        "scenario": copy.deepcopy(theme.get("scenario") or {}),
        "tickSeq": 0,
        "liveEvents": [],
        "timelineHistory": [],
        "activeSpotlight": None,
    }
    resolved_scenario_kind = str(scenario_kind or theme.get("defaultScenarioKind") or "mystery").strip().lower()
    state["scenarioKind"] = resolved_scenario_kind
    state = initialize_gameplay_state(
        state,
        play_mode=play_mode,
        rule_system=rule_system,
        doom_ticks=doom_ticks,
        avatar_stats=avatar_stats,
        art_style=art_style,
        custom_scenario=custom_scenario,
        custom_lore_entries=custom_lore_entries,
    )
    from .scenarios import ensure_scenario_engines, sync_scenario_narrative

    state = hydrate_living_state(state, storyteller=storyteller)
    default_topo = str(theme.get("defaultTopology") or "").strip()
    if default_topo and not state.get("hd2dTopology"):
        state["hd2dTopology"] = default_topo
    ensure_scenario_engines(state)
    if not custom_scenario:
        sync_scenario_narrative(state, force=True)
    return state
