"""Seed-Driven 2K Modular Hand-Painted Procedural Map Synthesizer for DiceFrame Worlds (/town).

Generates a crisp, uncluttered 1920x1080 (80x45 @ 24px grid) bespoke overworld map PNG
AND a 100% pixel-accurate Tiled `map.tmj` (walkable roads, bridge crossings, labeled
indoor building shelters, and zero-clipping collision masks) deterministically from any seed!

Asset-First Architecture:
- Automatically composes real transparent PNG textures from:
  1. Active Asset Pack (`data/towns/asset_library/packs/<pack_id>/`)
  2. Built-in modular folder (`static-shared/town-assets/modular/` or legacy `static-v2/town-assets/modular/`)
  3. Cross-save User Asset Library (`data/towns/asset_library/items/`)
- Gracefully synthesizes clean low-noise painterly terrain & crisp architectural silhouettes
  whenever transparent modular PNGs have not yet been generated, so seeded random maps work
  out-of-the-box with zero API keys AND instantly upgrade to Seedream 5.5 hand-painted PNGs
  the moment modular assets are generated or imported!

Zero runtime CJK literals: all labels resolve cleanly via frontend copy.ts.
"""

from __future__ import annotations

import hashlib
import io
import math
from pathlib import Path
import random
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

GRID_W = 80
GRID_H = 45
TILE_PX = 24
MAP_W = GRID_W * TILE_PX   # 1920
MAP_H = GRID_H * TILE_PX   # 1080

_PALETTES: dict[str, dict[str, tuple[int, int, int]]] = {
    "qingyun": {
        "grass_a": (122, 162, 114),
        "grass_b": (106, 146, 102),
        "road_a": (196, 198, 186),
        "road_b": (176, 180, 168),
        "road_edge": (132, 138, 126),
        "water_a": (66, 142, 138),
        "water_b": (52, 122, 122),
        "bank": (152, 144, 122),
        "roof": (56, 70, 88),
        "wall": (228, 214, 188),
        "wood": (118, 76, 44),
        "tree": (64, 112, 72),
    },
    "mistbrook": {
        "grass_a": (136, 174, 104),
        "grass_b": (118, 156, 90),
        "road_a": (212, 196, 164),
        "road_b": (194, 176, 142),
        "road_edge": (148, 132, 104),
        "water_a": (72, 146, 178),
        "water_b": (56, 126, 158),
        "bank": (166, 148, 116),
        "roof": (136, 68, 52),
        "wall": (236, 224, 198),
        "wood": (126, 82, 46),
        "tree": (72, 122, 66),
    },
}

_BUILDING_SLOTS_BY_THEME: dict[str, tuple[tuple[str, str, int, int], ...]] = {
    "qingyun": (
        ("teahouse", "Riverside Teahouse", 10, 7),
        ("archive", "Archive Pavilion", 9, 6),
        ("smithy", "Iron Forge", 9, 6),
        ("teahouse", "Lantern Courtyard", 9, 6),
        ("archive", "Scholar Hall", 9, 6),
    ),
    "mistbrook": (
        ("inn", "Traveler Inn", 10, 7),
        ("store", "Market Hall", 9, 6),
        ("cottage", "Timber Cottage", 8, 6),
        ("store", "Bakery & Goods", 9, 6),
        ("cottage", "Hearth Cottage", 8, 6),
    ),
}


def _det_rng(seed_text: str) -> random.Random:
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _find_modular_roots(data_dir: Path, pack_id: str = "") -> list[Path]:
    project_root = Path(__file__).resolve().parents[2]
    roots: list[Path] = []
    if pack_id:
        clean_pid = "".join(ch for ch in pack_id if ch.isalnum() or ch in {"-", "_"})
        if clean_pid:
            pdir = Path(data_dir) / "towns" / "asset_library" / "packs" / clean_pid
            if pdir.is_dir():
                roots.append(pdir)
    for cand in (
        project_root / "static-shared" / "town-assets" / "modular",
        project_root / "frontend-v2" / "public" / "town-assets" / "modular",
        project_root / "static-v2" / "town-assets" / "modular",
    ):
        if cand.is_dir():
            roots.append(cand)
    return roots


def _load_modular_asset(roots: list[Path], category: str, name: str) -> Image.Image | None:
    for r in roots:
        for ext in (".webp", ".png"):
            p = r / category / f"{name}{ext}"
            if p.is_file():
                try:
                    return Image.open(p).convert("RGBA")
                except Exception:
                    continue
    return None


def _trim_alpha(img: Image.Image) -> Image.Image:
    rgba = img.convert("RGBA")
    bbox = rgba.getbbox()
    return rgba.crop(bbox) if bbox else rgba


def _tile_texture(tex: Image.Image, w: int, h: int, tile_size: int = 320) -> Image.Image:
    """Mathematically seamless 2D raised-cosine offset tiling: zero grid lines & zero mirror artifacts."""
    sq = tex.convert("RGB").resize((tile_size, tile_size), Image.Resampling.LANCZOS)
    half = tile_size // 2
    shifted = Image.new("RGB", (tile_size, tile_size))
    shifted.paste(sq.crop((half, half, tile_size, tile_size)), (0, 0))
    shifted.paste(sq.crop((0, half, half, tile_size)), (half, 0))
    shifted.paste(sq.crop((half, 0, tile_size, half)), (0, half))
    shifted.paste(sq.crop((0, 0, half, half)), (half, half))

    # 2D sin(pi*u)*sin(pi*v) window: exactly 0 at outer border (so outer edge is 100% seamless `shifted`)
    # and exactly 1 at center (so inner seam of `shifted` is 100% hidden by `sq`)!
    sin_lut = [math.sin(math.pi * i / max(1, tile_size - 1)) for i in range(tile_size)]
    mask_bytes = bytearray(tile_size * tile_size)
    idx = 0
    for y in range(tile_size):
        sy = sin_lut[y]
        for x in range(tile_size):
            # Smoothstep power curve keeps texture detail sharp while keeping borders zero-seam
            v = sy * sin_lut[x]
            v = v * v * (3.0 - 2.0 * v)
            mask_bytes[idx] = max(0, min(255, int(round(v * 255.0))))
            idx += 1
    mask = Image.frombytes("L", (tile_size, tile_size), bytes(mask_bytes))
    seamless = Image.composite(sq, shifted, mask)

    canvas = Image.new("RGB", (w, h))
    for y in range(0, h, tile_size):
        for x in range(0, w, tile_size):
            canvas.paste(seamless, (x, y))
    return canvas


def _draw_fallback_building(
    canvas: Image.Image,
    *,
    x: int,
    y: int,
    w: int,
    h: int,
    pal: dict[str, tuple[int, int, int]],
    variant: int,
) -> None:
    """Clean, low-noise hand-painted style architectural silhouette fallback when PNG not yet generated."""
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    # Soft drop shadow
    d.rounded_rectangle([x + 8, y + 12, x + w + 10, y + h + 10], radius=14, fill=(28, 22, 16, 74))
    # Courtyard timber deck base
    wall_h = int(h * 0.44)
    roof_h = h - wall_h + 12
    d.rounded_rectangle([x + 6, y + h - wall_h, x + w - 6, y + h], radius=6, fill=(*pal["wall"], 255), outline=(64, 46, 30, 255), width=3)
    # Warm glowing doorway & windows
    door_w = max(22, w // 6)
    door_x = x + (w - door_w) // 2
    d.rounded_rectangle([door_x, y + h - wall_h + 10, door_x + door_w, y + h - 2], radius=4, fill=(*pal["wood"], 255), outline=(46, 30, 18, 255), width=2)
    for wx in (x + 22, x + w - 46):
        if wx + 24 < door_x or wx > door_x + door_w:
            d.rounded_rectangle([wx, y + h - wall_h + 14, wx + 24, y + h - 14], radius=3, fill=(252, 214, 128, 255), outline=(74, 52, 32, 255), width=2)
    # Crisp pitched tiled roof
    roof_col = pal["roof"] if variant % 2 == 0 else (
        max(36, pal["roof"][0] + 18),
        max(36, pal["roof"][1] - 6),
        max(36, pal["roof"][2] - 8),
    )
    d.rounded_rectangle([x, y, x + w, y + roof_h], radius=12, fill=(*roof_col, 255), outline=(34, 28, 24, 255), width=3)
    # Roof ridge highlight
    d.line([(x + 16, y + roof_h // 2), (x + w - 16, y + roof_h // 2)], fill=(238, 218, 178, 170), width=3)
    # Subtle horizontal tile ribs
    for ry in range(y + 14, y + roof_h - 8, 14):
        d.line([(x + 8, ry), (x + w - 8, ry)], fill=(255, 255, 255, 28), width=1)
    canvas.alpha_composite(overlay)


def generate_procedural_map(
    *,
    seed: str,
    theme_id: str = "qingyun",
    data_dir: Path,
    pack_id: str = "",
    extra_building_paths: list[tuple[str, Path]] | None = None,
) -> dict[str, Any]:
    """Synthesize a bespoke seeded 2K overworld map PNG + exact pixel-matched Tiled `map.tmj`."""
    clean_theme = "qingyun" if theme_id in {"qingyun", "bianjing"} else "mistbrook"
    pal = _PALETTES[clean_theme]
    rng = _det_rng(f"procmap:{clean_theme}:{seed}:{pack_id}")
    roots = _find_modular_roots(data_dir, pack_id=pack_id)

    # Grid cell classification: 0=grass, 1=water, 2=road/plaza, 3=bridge, 4=building
    grid = [[0] * GRID_W for _ in range(GRID_H)]
    water_style = ("vertical_river", "horizontal_river", "curved_river", "lake_bay")[rng.randrange(4)]

    # 1. Carve seeded water topology
    river_axis: list[tuple[int, int]] = []
    if water_style == "vertical_river":
        cx = rng.randint(24, 54)
        rw = rng.randint(4, 6)
        for y in range(GRID_H):
            wobble = int(round(math.sin(y * 0.17 + rng.random() * 0.01) * 3.0))
            rx = max(14, min(GRID_W - 14 - rw, cx + wobble))
            river_axis.append((rx + rw // 2, y))
            for dx in range(rw):
                grid[y][rx + dx] = 1
    elif water_style == "horizontal_river":
        cy = rng.randint(15, 29)
        rh = rng.randint(4, 5)
        for x in range(GRID_W):
            wobble = int(round(math.sin(x * 0.11) * 2.5))
            ry = max(8, min(GRID_H - 8 - rh, cy + wobble))
            river_axis.append((x, ry + rh // 2))
            for dy in range(rh):
                grid[ry + dy][x] = 1
    elif water_style == "curved_river":
        start_x = rng.randint(18, 36)
        end_x = rng.randint(44, 62)
        rw = 5
        for y in range(GRID_H):
            t = y / max(1, GRID_H - 1)
            rx = int(round(start_x + (end_x - start_x) * t + math.sin(t * math.pi * 2) * 5))
            rx = max(10, min(GRID_W - 12 - rw, rx))
            river_axis.append((rx + rw // 2, y))
            for dx in range(rw):
                grid[y][rx + dx] = 1
    else:  # lake_bay
        lx = rng.randint(16, 28) if rng.random() < 0.5 else rng.randint(52, 64)
        ly = rng.randint(16, 28)
        for y in range(GRID_H):
            for x in range(GRID_W):
                if ((x - lx) / 11.5) ** 2 + ((y - ly) / 8.5) ** 2 <= 1.0:
                    grid[y][x] = 1

    # 2. Carve main cobbled streets, crossroad plaza & bridges over water
    plaza_x = rng.randint(32, 48)
    plaza_y = rng.randint(17, 27)
    # Shift plaza away from water if centered inside water
    for _ in range(12):
        if grid[plaza_y][plaza_x] != 1:
            break
        plaza_x = (plaza_x + 11) % (GRID_W - 24) + 12

    road_y = plaza_y
    road_x = plaza_x
    # Main east-west boulevard (3 tiles wide)
    for x in range(4, GRID_W - 4):
        for dy in (-1, 0, 1):
            yy = max(2, min(GRID_H - 3, road_y + dy))
            grid[yy][x] = 3 if grid[yy][x] == 1 else 2
    # Main north-south avenue (3 tiles wide)
    for y in range(4, GRID_H - 4):
        for dx in (-1, 0, 1):
            xx = max(2, min(GRID_W - 3, road_x + dx))
            grid[y][xx] = 3 if grid[y][xx] == 1 else 2
    # Central open town square (10x7)
    for y in range(max(4, plaza_y - 3), min(GRID_H - 4, plaza_y + 4)):
        for x in range(max(4, plaza_x - 5), min(GRID_W - 4, plaza_x + 5)):
            if grid[y][x] != 1:
                grid[y][x] = 2

    # 3. Place 5 non-overlapping theme-consistent buildings facing roads/plaza
    placed_buildings: list[dict[str, Any]] = []
    specs = list(_BUILDING_SLOTS_BY_THEME[clean_theme])
    rng.shuffle(specs)
    extra_pool = list(extra_building_paths or [])

    for b_idx, (b_kind, b_label, bw, bh) in enumerate(specs[:5]):
        placed = False
        for _attempt in range(90):
            bx = rng.randint(5, GRID_W - bw - 5)
            by = rng.randint(4, GRID_H - bh - 6)
            # Ensure footprint + 1-tile apron is strictly grass (no road/water/building collision!)
            ok = True
            for yy in range(by - 1, by + bh + 2):
                for xx in range(bx - 1, bx + bw + 1):
                    if grid[yy][xx] != 0:
                        ok = False
                        break
                if not ok:
                    break
            if not ok:
                continue
            # Stamp building footprint as blocked (4) and carve clean entrance footpath to nearest road!
            for yy in range(by, by + bh):
                for xx in range(bx, bx + bw):
                    grid[yy][xx] = 4
            door_x = bx + bw // 2
            door_y = by + bh - 1
            # Connect doorway with a cozy 2-tile-wide cobbled footpath to main avenue
            cur_x, cur_y = door_x, door_y
            for _step in range(42):
                hit_road = False
                for ox in (0, -1):
                    px_g = cur_x + ox
                    if 2 <= cur_y < GRID_H - 2 and 2 <= px_g < GRID_W - 2:
                        if grid[cur_y][px_g] in {2, 3}:
                            hit_road = True
                        elif grid[cur_y][px_g] == 0:
                            grid[cur_y][px_g] = 2
                        elif grid[cur_y][px_g] == 1:
                            grid[cur_y][px_g] = 3
                if hit_road and cur_y != door_y:
                    break
                if cur_y != road_y:
                    cur_y += 1 if road_y > cur_y else -1
                elif cur_x != road_x:
                    cur_x += 1 if road_x > cur_x else -1
                else:
                    break

            extra_img_path = None
            if extra_pool and b_idx < len(extra_pool):
                b_label, extra_img_path = extra_pool[b_idx]

            placed_buildings.append(
                {
                    "id": f"loc-{b_kind}-{b_idx + 1}",
                    "kind": b_kind,
                    "name": b_label,
                    "indoor": True,
                    "gx": bx,
                    "gy": by,
                    "gw": bw,
                    "gh": bh,
                    "extraPath": extra_img_path,
                }
            )
            placed = True
            break
        if not placed:
            continue

    # 4. Render crisp, uncluttered 1920x1080 painterly map PNG
    grass_tex = _load_modular_asset(roots, "terrain", "grass")
    if grass_tex is not None:
        base_rgb = _tile_texture(grass_tex, MAP_W, MAP_H, tile_size=340)
    else:
        base_rgb = Image.new("RGB", (MAP_W, MAP_H), pal["grass_a"])
        gd = ImageDraw.Draw(base_rgb)
        # Gentle broad painterly meadow patches (low noise, never busy!)
        for _ in range(36):
            rx = rng.randint(0, MAP_W)
            ry = rng.randint(0, MAP_H)
            rad_x = rng.randint(90, 220)
            rad_y = rng.randint(60, 150)
            gd.ellipse([rx - rad_x, ry - rad_y, rx + rad_x, ry + rad_y], fill=pal["grass_b"])
        base_rgb = base_rgb.filter(ImageFilter.GaussianBlur(radius=18))

    canvas = base_rgb.convert("RGBA")
    water_tex = _load_modular_asset(roots, "terrain", "water")
    road_tex = _load_modular_asset(roots, "terrain", "stone_road")
    water_layer = _tile_texture(water_tex, MAP_W, MAP_H, 340).convert("RGBA") if water_tex else None
    road_layer = _tile_texture(road_tex, MAP_W, MAP_H, 200).convert("RGBA") if road_tex else None

    # Build silky-smooth organically feathered masks for water & stone roads
    water_mask = Image.new("L", (MAP_W, MAP_H), 0)
    wm = ImageDraw.Draw(water_mask)
    bank_mask = Image.new("L", (MAP_W, MAP_H), 0)
    bm = ImageDraw.Draw(bank_mask)
    road_mask = Image.new("L", (MAP_W, MAP_H), 0)
    rm = ImageDraw.Draw(road_mask)
    road_edge_mask = Image.new("L", (MAP_W, MAP_H), 0)
    rem = ImageDraw.Draw(road_edge_mask)

    for y in range(GRID_H):
        for x in range(GRID_W):
            px0, py0 = x * TILE_PX, y * TILE_PX
            px1, py1 = px0 + TILE_PX, py0 + TILE_PX
            if grid[y][x] in {1, 3}:
                bm.ellipse([px0 - 12, py0 - 12, px1 + 12, py1 + 12], fill=235)
                wm.ellipse([px0 - 5, py0 - 5, px1 + 5, py1 + 5], fill=255)
            if grid[y][x] == 2:
                rem.rounded_rectangle([px0 - 4, py0 - 4, px1 + 4, py1 + 4], radius=9, fill=190)
                rm.rounded_rectangle([px0 - 1, py0 - 1, px1 + 1, py1 + 1], radius=8, fill=255)

    bank_mask = bank_mask.filter(ImageFilter.GaussianBlur(radius=7))
    water_mask = water_mask.filter(ImageFilter.GaussianBlur(radius=5))
    road_edge_mask = road_edge_mask.filter(ImageFilter.GaussianBlur(radius=4))
    road_mask = road_mask.filter(ImageFilter.GaussianBlur(radius=2))

    bank_fill = Image.new("RGBA", (MAP_W, MAP_H), (*pal["bank"], 255))
    canvas.paste(bank_fill, (0, 0), bank_mask)
    if water_layer is not None:
        canvas.paste(water_layer, (0, 0), water_mask)
    else:
        wfill = Image.new("RGBA", (MAP_W, MAP_H), (*pal["water_a"], 255))
        wd = ImageDraw.Draw(wfill)
        for _ in range(90):
            wx = rng.randint(0, MAP_W)
            wy = rng.randint(0, MAP_H)
            wd.line([(wx, wy), (wx + rng.randint(24, 58), wy)], fill=(255, 255, 255, 42), width=2)
        canvas.paste(wfill, (0, 0), water_mask)

    road_edge_fill = Image.new("RGBA", (MAP_W, MAP_H), (*pal["road_edge"], 255))
    canvas.paste(road_edge_fill, (0, 0), road_edge_mask)
    if road_layer is not None:
        canvas.paste(road_layer, (0, 0), road_mask)
    else:
        rfill = Image.new("RGBA", (MAP_W, MAP_H), (*pal["road_a"], 255))
        rd = ImageDraw.Draw(rfill)
        for sy in range(0, MAP_H, 24):
            for sx in range(0, MAP_W, 36):
                off = 18 if (sy // 24) % 2 else 0
                rd.rectangle([sx + off + 1, sy + 1, sx + off + 34, sy + 22], outline=(*pal["road_b"], 170), width=1)
        canvas.paste(rfill, (0, 0), road_mask)

    # Render wooden/stone bridges wherever grid == 3 (prefer real stone_bridge.png on horizontal crossings!)
    bridge_png_raw = _load_modular_asset(roots, "foliage", "stone_bridge")
    bridge_png = _trim_alpha(bridge_png_raw) if bridge_png_raw is not None else None
    bridge_overlay = Image.new("RGBA", (MAP_W, MAP_H), (0, 0, 0, 0))
    brd = ImageDraw.Draw(bridge_overlay)
    visited_bridge: set[tuple[int, int]] = set()
    for y in range(GRID_H):
        for x in range(GRID_W):
            if grid[y][x] != 3 or (x, y) in visited_bridge:
                continue
            # Flood-fill connected bridge cluster
            stack = [(x, y)]
            cluster: list[tuple[int, int]] = []
            while stack:
                cx, cy = stack.pop()
                if (cx, cy) in visited_bridge:
                    continue
                if not (0 <= cx < GRID_W and 0 <= cy < GRID_H) or grid[cy][cx] != 3:
                    continue
                visited_bridge.add((cx, cy))
                cluster.append((cx, cy))
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    stack.append((cx + dx, cy + dy))
            xs = [c[0] for c in cluster]
            ys = [c[1] for c in cluster]
            x0, x1 = min(xs) * TILE_PX, (max(xs) + 1) * TILE_PX
            y0, y1 = min(ys) * TILE_PX, (max(ys) + 1) * TILE_PX
            bw_b, bh_b = x1 - x0, y1 - y0
            if bridge_png is not None and bw_b >= bh_b:
                # Composite hand-painted stone & timber arch bridge cleanly over horizontal river crossing
                pad_x = 26
                pad_y = 22
                fitted_br = bridge_png.resize((bw_b + pad_x * 2, bh_b + pad_y * 2), Image.Resampling.LANCZOS)
                canvas.alpha_composite(fitted_br, (max(0, x0 - pad_x), max(0, y0 - pad_y)))
            else:
                # Warm timber plank deck with stone side rails for vertical crossings
                brd.rounded_rectangle([x0 - 3, y0 - 2, x1 + 3, y1 + 2], radius=6, fill=(144, 134, 114, 255), outline=(76, 62, 46, 235), width=2)
                brd.rounded_rectangle([x0 + 3, y0, x1 - 3, y1], radius=4, fill=(178, 128, 78, 255), outline=(98, 64, 34, 220), width=1)
                for py in range(y0 + 6, y1 - 3, 10):
                    brd.line([(x0 + 5, py), (x1 - 5, py)], fill=(116, 76, 40, 175), width=2)
    canvas.alpha_composite(bridge_overlay)

    # Optional scenic wooden dock pier along water edge if dock_pier.png exists
    dock_raw = _load_modular_asset(roots, "foliage", "dock_pier")
    if dock_raw is not None:
        dock_img = _trim_alpha(dock_raw)
        for _attempt in range(60):
            dx_g = rng.randint(6, GRID_W - 10)
            dy_g = rng.randint(6, GRID_H - 10)
            if grid[dy_g][dx_g] == 1 and grid[dy_g][dx_g - 1] == 0 and grid[dy_g - 1][dx_g - 1] == 0:
                d_fit = dock_img.copy()
                d_fit.thumbnail((148, 132), Image.Resampling.LANCZOS)
                px_d = max(0, (dx_g - 2) * TILE_PX)
                py_d = max(0, (dy_g - 2) * TILE_PX)
                canvas.alpha_composite(d_fit, (px_d, py_d))
                break

    # 5. Composite transparent building PNGs (trimmed cleanly to alpha bbox!) sorted top-to-bottom
    for idx, b in enumerate(sorted(placed_buildings, key=lambda item: item["gy"])):
        bx_px = b["gx"] * TILE_PX
        by_px = b["gy"] * TILE_PX
        bw_px = b["gw"] * TILE_PX
        bh_px = b["gh"] * TILE_PX
        b_img = None
        if b.get("extraPath") and Path(b["extraPath"]).is_file():
            try:
                b_img = Image.open(b["extraPath"]).convert("RGBA")
            except Exception:
                b_img = None
        if b_img is None:
            b_img = _load_modular_asset(roots, "buildings", b["kind"])
        if b_img is not None:
            b_trim = _trim_alpha(b_img)
            # Soft contact shadow underneath transparent building PNG
            sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            ImageDraw.Draw(sh).ellipse(
                [bx_px - 10, by_px + bh_px - 38, bx_px + bw_px + 10, by_px + bh_px + 14],
                fill=(26, 20, 14, 58),
            )
            sh = sh.filter(ImageFilter.GaussianBlur(radius=7))
            canvas.alpha_composite(sh)
            # Scale primarily by footprint width so tall roofs/chimney smoke extend cleanly upward!
            target_w = bw_px + 68
            scale_ratio = min(target_w / max(1, b_trim.width), (bh_px + 150) / max(1, b_trim.height))
            new_w = max(48, int(round(b_trim.width * scale_ratio)))
            new_h = max(48, int(round(b_trim.height * scale_ratio)))
            fitted = b_trim.resize((new_w, new_h), Image.Resampling.LANCZOS)
            paste_x = bx_px + (bw_px - fitted.width) // 2
            paste_y = by_px + bh_px - fitted.height + 12
            canvas.alpha_composite(fitted, (max(0, min(MAP_W - fitted.width, paste_x)), max(0, min(MAP_H - fitted.height, paste_y))))
        else:
            _draw_fallback_building(canvas, x=bx_px, y=by_px, w=bw_px, h=bh_px, pal=pal, variant=idx)

    # 6. Scatter crisp pure hand-painted foliage clumps only on outer grass margins (never vector blobs!)
    # Note: bamboo_clump.png is verified 100% pure isolated foliage; never scatter multi-building scenes!
    bamboo_raw = _load_modular_asset(roots, "foliage", "bamboo_clump")
    bamboo_img = _trim_alpha(bamboo_raw) if bamboo_raw is not None else None
    foliage_overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(foliage_overlay)
    placed_foliage: list[tuple[int, int]] = []
    for _ in range(38):
        tx = rng.randint(2, GRID_W - 4)
        ty = rng.randint(2, GRID_H - 4)
        # Ensure generous 3x3 grass-only clearance so foliage never overlaps buildings or roads
        if any(
            grid[ty + dy][tx + dx] != 0
            for dy in (-1, 0, 1)
            for dx in (-1, 0, 1)
        ):
            continue
        px_c = tx * TILE_PX + 12
        py_c = ty * TILE_PX + 12
        if any(math.hypot(px_c - ox, py_c - oy) < 92 for ox, oy in placed_foliage):
            continue
        placed_foliage.append((px_c, py_c))
        if bamboo_img is not None:
            tr = bamboo_img.copy()
            if rng.random() < 0.5:
                tr = tr.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            sz = rng.randint(86, 134)
            tr.thumbnail((sz, sz), Image.Resampling.LANCZOS)
            canvas.alpha_composite(
                tr,
                (
                    max(0, min(MAP_W - tr.width, px_c - tr.width // 2)),
                    max(0, min(MAP_H - tr.height, py_c - tr.height // 2)),
                ),
            )
        else:
            rad = rng.randint(20, 28)
            fd.ellipse([px_c - rad, py_c - rad // 2, px_c + rad, py_c + rad - 2], fill=(24, 34, 22, 58))
            fd.ellipse([px_c - rad, py_c - rad, px_c + rad, py_c + rad // 2], fill=(*pal["tree"], 235), outline=(42, 74, 44, 220), width=2)
            fd.ellipse([px_c - rad // 2, py_c - rad + 4, px_c + rad // 2, py_c - 2], fill=(min(255, pal["tree"][0] + 28), min(255, pal["tree"][1] + 28), pal["tree"][2], 195))
    canvas.alpha_composite(foliage_overlay)

    # 7. Export PNG bytes & 100% pixel-accurate Tiled `map.tmj`
    walk_data = [
        1 if grid[y][x] in {2, 3} else 0
        for y in range(GRID_H)
        for x in range(GRID_W)
    ]
    tmj_objects: list[dict[str, Any]] = [
        {
            "id": 1,
            "name": "plaza",
            "type": "location",
            "indoor": False,
            "x": max(0, (plaza_x - 5) * TILE_PX),
            "y": max(0, (plaza_y - 3) * TILE_PX),
            "width": 10 * TILE_PX,
            "height": 7 * TILE_PX,
            "properties": [{"name": "indoor", "type": "bool", "value": False}],
        }
    ]
    for idx, b in enumerate(placed_buildings):
        tmj_objects.append(
            {
                "id": idx + 2,
                "name": b["name"],
                "type": "location",
                "indoor": True,
                "x": b["gx"] * TILE_PX,
                "y": b["gy"] * TILE_PX,
                "width": b["gw"] * TILE_PX,
                "height": (b["gh"] + 2) * TILE_PX,
                "properties": [{"name": "indoor", "type": "bool", "value": True}],
            }
        )

    tmj = {
        "compressionlevel": -1,
        "width": GRID_W,
        "height": GRID_H,
        "tilewidth": TILE_PX,
        "tileheight": TILE_PX,
        "orientation": "orthogonal",
        "renderorder": "right-down",
        "type": "map",
        "version": "1.10",
        "layers": [
            {
                "id": 1,
                "name": "walkable",
                "type": "tilelayer",
                "width": GRID_W,
                "height": GRID_H,
                "data": walk_data,
                "visible": True,
                "opacity": 1,
                "x": 0,
                "y": 0,
            },
            {
                "id": 2,
                "name": "locations",
                "type": "objectgroup",
                "objects": tmj_objects,
                "visible": True,
                "opacity": 1,
                "x": 0,
                "y": 0,
            },
        ],
    }

    out_buf = io.BytesIO()
    canvas.convert("RGB").save(out_buf, format="PNG", optimize=True)
    return {
        "ok": True,
        "waterStyle": water_style,
        "buildingCount": len(placed_buildings),
        "worldWidth": MAP_W,
        "worldHeight": MAP_H,
        "imageBytes": out_buf.getvalue(),
        "tmj": tmj,
    }
