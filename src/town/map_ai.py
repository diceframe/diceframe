"""Smart Map Analysis & Stand-Check Prop Placement for DiceFrame Worlds (/town).

Inspired by WorldX/generators/map and my_ai_town stand_check:
- One-click automatic walkable road/courtyard extraction from any uploaded 2K PNG/JPG map
- Morphological smoothing + connected-component noise cleanup (pure PIL, zero extra deps)
- Suggested indoor/building region boxes inferred from non-walkable dense roof clusters
- Anti-blocking prop placement validation with 5 built-in interactive world prop archetypes
"""

from __future__ import annotations

from collections import deque
import io
import math
from typing import Any

from PIL import Image

PROP_CATALOG: tuple[dict[str, Any], ...] = (
    # --- 12 Buildable 3D HD-2D Buildings ---
    {"kind": "build_cottage", "icon": "home", "isBuilding": True, "isNightLight": True, "radius": 62},
    {"kind": "build_tavern", "icon": "home", "isBuilding": True, "isNightLight": True, "radius": 72},
    {"kind": "build_smithy", "icon": "home", "isBuilding": True, "isNightLight": True, "radius": 68},
    {"kind": "build_archive", "icon": "scroll", "isBuilding": True, "isNightLight": True, "radius": 70},
    {"kind": "build_store", "icon": "market", "isBuilding": True, "isNightLight": True, "radius": 66},
    {"kind": "build_council", "icon": "home", "isBuilding": True, "isNightLight": True, "radius": 76},
    {"kind": "build_watchtower", "icon": "compass", "isBuilding": True, "isNightLight": True, "radius": 58},
    {"kind": "build_apothecary", "icon": "sparkles", "isBuilding": True, "isNightLight": True, "radius": 64},
    {"kind": "build_shrine", "icon": "sparkles", "isBuilding": True, "isNightLight": True, "radius": 68},
    {"kind": "build_dockhouse", "icon": "home", "isBuilding": True, "isNightLight": True, "radius": 66},
    {"kind": "build_hut", "icon": "home", "isBuilding": True, "isNightLight": True, "radius": 56},
    {"kind": "build_gatehouse", "icon": "home", "isBuilding": True, "isNightLight": True, "radius": 72},
    # --- 20 Interactive 3D World Props ---
    {"kind": "campfire", "icon": "sparkles", "isBuilding": False, "isNightLight": True, "radius": 28},
    {"kind": "lantern_post", "icon": "sun", "isBuilding": False, "isNightLight": True, "radius": 22},
    {"kind": "bench", "icon": "home", "isBuilding": False, "isNightLight": False, "radius": 24},
    {"kind": "stall", "icon": "market", "isBuilding": False, "isNightLight": False, "radius": 34},
    {"kind": "noticeboard", "icon": "scroll", "isBuilding": False, "isNightLight": False, "radius": 26},
    {"kind": "stone_well", "icon": "compass", "isBuilding": False, "isNightLight": False, "radius": 32},
    {"kind": "statue", "icon": "sparkles", "isBuilding": False, "isNightLight": False, "radius": 30},
    {"kind": "supply_crate", "icon": "market", "isBuilding": False, "isNightLight": False, "radius": 24},
    {"kind": "barrel_stack", "icon": "market", "isBuilding": False, "isNightLight": False, "radius": 24},
    {"kind": "camp_tent", "icon": "home", "isBuilding": False, "isNightLight": False, "radius": 36},
    {"kind": "signpost", "icon": "compass", "isBuilding": False, "isNightLight": False, "radius": 20},
    {"kind": "flower_bed", "icon": "sparkles", "isBuilding": False, "isNightLight": False, "radius": 26},
    {"kind": "brazier", "icon": "sun", "isBuilding": False, "isNightLight": True, "radius": 24},
    {"kind": "altar", "icon": "sparkles", "isBuilding": False, "isNightLight": True, "radius": 32},
    {"kind": "drying_rack", "icon": "home", "isBuilding": False, "isNightLight": False, "radius": 26},
    {"kind": "wooden_boat", "icon": "compass", "isBuilding": False, "isNightLight": False, "radius": 38},
    {"kind": "haystack", "icon": "home", "isBuilding": False, "isNightLight": False, "radius": 28},
    {"kind": "wood_fence", "icon": "home", "isBuilding": False, "isNightLight": False, "radius": 22},
    {"kind": "wind_lantern", "icon": "sun", "isBuilding": False, "isNightLight": True, "radius": 24},
    {"kind": "stone_table", "icon": "home", "isBuilding": False, "isNightLight": False, "radius": 28},
)
VALID_PROP_KINDS = frozenset(item["kind"] for item in PROP_CATALOG)
BUILDING_PROP_KINDS = frozenset(item["kind"] for item in PROP_CATALOG if item.get("isBuilding"))


def is_building_prop_kind(kind: str) -> bool:
    return str(kind or "").strip().lower() in BUILDING_PROP_KINDS


def extract_walkable_from_image(
    raw_bytes: bytes,
    *,
    grid_w: int = 80,
    grid_h: int = 45,
) -> dict[str, Any]:
    """Automatically extract a clean 0/1 walkable road mask & suggested building boxes from any map image."""
    gw = max(20, min(120, int(grid_w)))
    gh = max(12, min(80, int(grid_h)))

    im = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    orig_w, orig_h = im.size
    small = im.resize((gw, gh), Image.Resampling.BILINEAR)
    px = small.load()
    assert px is not None

    # Step 1: Pixel-feature classification (paths/plazas/bridges vs deep water / dense foliage / dark roofs)
    raw = [0] * (gw * gh)
    for y in range(gh):
        for x in range(gw):
            # Keep a thin 1-tile perimeter non-walkable so agents never clip off-map
            if x == 0 or y == 0 or x == gw - 1 or y == gh - 1:
                continue
            r, g, b = px[x, y]
            mx = max(r, g, b)
            mn = min(r, g, b)
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            sat = (mx - mn) / max(1.0, float(mx))

            # Reject deep water (blue/cyan dominant)
            is_water = (b > r + 18 and b > g + 6) or (b > r + 24 and g > r + 14 and lum < 165)
            # Reject dense foliage / deep forest canopies (high green dominance)
            is_dense_tree = g > r + 18 and g > b + 16 and sat > 0.28 and lum < 155
            # Reject very dark walls / slate roofs / deep shadows
            is_dark_roof = lum < 72
            # Accept stone paths, dirt lanes, wood bridges, bright plazas & warm ground
            is_road_tone = (not is_water) and (not is_dense_tree) and (not is_dark_roof) and (
                (sat < 0.34 and 78 <= lum <= 228)
                or (r >= g >= b - 10 and 82 <= lum <= 225 and sat < 0.52)
            )
            if is_road_tone:
                raw[y * gw + x] = 1

    # Step 2: 3x3 majority smoothing (2 passes) to close small texture cracks & remove stray specks
    grid = list(raw)
    for _ in range(2):
        nxt = [0] * (gw * gh)
        for y in range(1, gh - 1):
            for x in range(1, gw - 1):
                cnt = 0
                for dy in (-1, 0, 1):
                    row = (y + dy) * gw
                    for dx in (-1, 0, 1):
                        cnt += grid[row + x + dx]
                nxt[y * gw + x] = 1 if cnt >= 5 else 0
        grid = nxt

    # Step 3: Connected-component cleanup (discard tiny isolated walkable pockets < 14 cells)
    visited = bytearray(gw * gh)
    components: list[list[int]] = []
    for i in range(gw * gh):
        if grid[i] == 1 and not visited[i]:
            comp: list[int] = []
            q: deque[int] = deque([i])
            visited[i] = 1
            while q:
                cur = q.popleft()
                comp.append(cur)
                cx, cy = cur % gw, cur // gw
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < gw and 0 <= ny < gh:
                        nidx = ny * gw + nx
                        if grid[nidx] == 1 and not visited[nidx]:
                            visited[nidx] = 1
                            q.append(nidx)
            components.append(comp)

    cleaned = [0] * (gw * gh)
    for comp in components:
        if len(comp) >= 14:
            for idx in comp:
                cleaned[idx] = 1

    # Fallback: if an abstract/dark illustration yielded < 8% walkable, carve a clean central crossroad plaza
    walk_count = sum(cleaned)
    if walk_count < int(gw * gh * 0.08):
        for y in range(int(gh * 0.36), int(gh * 0.66)):
            for x in range(int(gw * 0.12), int(gw * 0.88)):
                cleaned[y * gw + x] = 1
        for y in range(int(gh * 0.18), int(gh * 0.82)):
            for x in range(int(gw * 0.42), int(gw * 0.58)):
                cleaned[y * gw + x] = 1
        walk_count = sum(cleaned)

    # Step 4: Infer up to 4 candidate building/indoor zones from dense non-walkable interior blocks
    blocked_vis = bytearray(gw * gh)
    suggested_regions: list[dict[str, Any]] = []
    for y in range(2, gh - 2):
        for x in range(2, gw - 2):
            idx = y * gw + x
            if cleaned[idx] == 0 and not blocked_vis[idx]:
                q = deque([idx])
                blocked_vis[idx] = 1
                min_x = max_x = x
                min_y = max_y = y
                area = 0
                while q:
                    cur = q.popleft()
                    area += 1
                    cx, cy = cur % gw, cur // gw
                    min_x = min(min_x, cx)
                    max_x = max(max_x, cx)
                    min_y = min(min_y, cy)
                    max_y = max(max_y, cy)
                    for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                        if 2 <= nx < gw - 2 and 2 <= ny < gh - 2:
                            nidx = ny * gw + nx
                            if cleaned[nidx] == 0 and not blocked_vis[nidx]:
                                blocked_vis[nidx] = 1
                                q.append(nidx)
                bw = max_x - min_x + 1
                bh = max_y - min_y + 1
                if 24 <= area <= 420 and bw >= 4 and bh >= 4:
                    suggested_regions.append(
                        {
                            "id": f"zone-{len(suggested_regions) + 1}",
                            "name": f"Hall #{len(suggested_regions) + 1}",
                            "indoor": True,
                            "gx": min_x,
                            "gy": min_y,
                            "gw": bw,
                            "gh": bh,
                        }
                    )
                    if len(suggested_regions) >= 4:
                        break
        if len(suggested_regions) >= 4:
            break

    return {
        "ok": True,
        "gridWidth": gw,
        "gridHeight": gh,
        "imageWidth": orig_w,
        "imageHeight": orig_h,
        "walkableRatio": round(walk_count / max(1, gw * gh), 3),
        "walkGrid": cleaned,
        "suggestedRegions": suggested_regions,
    }


def validate_prop_placement(
    town: dict[str, Any],
    *,
    x: int,
    y: int,
    prop_kind: str = "bench",
    ignore_prop_id: str = "",
) -> dict[str, Any]:
    """Stand-check inspired clearance validator: prevents tight stacking or doorway blocking."""
    clean_kind = str(prop_kind or "bench").strip().lower()
    if clean_kind not in VALID_PROP_KINDS:
        clean_kind = "bench"
    meta = next(item for item in PROP_CATALOG if item["kind"] == clean_kind)

    w = int(town.get("worldWidth", 2752))
    h = int(town.get("worldHeight", 1536))
    px = max(48, min(w - 48, int(x)))
    py = max(48, min(h - 48, int(y)))

    min_gap = 52 if meta.get("isBuilding") else 26
    active_zone = str(town.get("activeZoneId") or "main")
    for existing in town.get("decorProps") or []:
        if ignore_prop_id and str(existing.get("id") or "") == ignore_prop_id:
            continue
        if str(existing.get("zoneId") or "main") != active_zone:
            continue
        ex = int(existing.get("x", 0))
        ey = int(existing.get("y", 0))
        if math.hypot(px - ex, py - ey) < min_gap:
            return {"ok": False, "code": "prop_too_close"}

    return {
        "ok": True,
        "x": px,
        "y": py,
        "kind": clean_kind,
        "isBuilding": bool(meta.get("isBuilding", False)),
        "isNightLight": bool(meta["isNightLight"]),
    }
