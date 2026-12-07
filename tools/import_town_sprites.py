"""Batch importer for DiceFrame Worlds 21-frame character spritesheets.

Drop raw generated spritesheets (green-screen or solid backdrop, PNG/JPG/WEBP,
even if the image model accidentally drew 7 columns instead of 6!) into:
    tools/incoming_sprites/<character_id>.<png|jpg|webp>

Supported character IDs:
    Qingyun:   shen_shuang, hua_niang, su_mochen, gu_qing, lu_weng, a_zhu, liu_shan
    Mistbrook: aelin, maeve, orik, clara, bram, finn, raven

Then run:
    python tools/import_town_sprites.py

It automatically:
1. Removes chroma green / corner-matched solid backdrop & suppresses edge spill
2. Extracts the 21 poses cleanly (connected-component row grouping with fallback to 6x5 grid)
3. Aligns all 21 frames into exact 1024x1024 (6 cols x 5 rows, 170x204 cells) preserving subtle 3/4 stride depth
4. Extracts a crisp 160x160 bust portrait from Idle Down (Row 3, Col 0)
5. Writes spritesheet.png & portrait.png to BOTH frontend-v2/public/town-assets and static-v2/town-assets
"""

from __future__ import annotations

import argparse
import sys
from collections import deque
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
INCOMING_DIR = ROOT / "tools" / "incoming_sprites"

CHAR_TO_WORLD: dict[str, str] = {
    "shen_shuang": "qingyun",
    "hua_niang": "qingyun",
    "su_mochen": "qingyun",
    "gu_qing": "qingyun",
    "lu_weng": "qingyun",
    "a_zhu": "qingyun",
    "liu_shan": "qingyun",
    "aelin": "mistbrook",
    "maeve": "mistbrook",
    "orik": "mistbrook",
    "clara": "mistbrook",
    "bram": "mistbrook",
    "finn": "mistbrook",
    "raven": "mistbrook",
    "sv_aelin": "snow_village",
    "sv_raven": "snow_village",
    "sv_maeve": "snow_village",
    "sv_bram": "snow_village",
    "sv_clara": "snow_village",
    "sv_orik": "snow_village",
    "sv_finn": "snow_village",
    "ti_shen": "tropical_island",
    "ti_su": "tropical_island",
    "ti_diver": "tropical_island",
    "ti_hua": "tropical_island",
    "ti_lu": "tropical_island",
    "ti_gu": "tropical_island",
    "ti_liu": "tropical_island",
    "uni_mage": "universal",
    "uni_knight": "universal",
    "uni_pyromancer": "universal",
    "uni_frost_mage": "universal",
    "uni_dark_knight": "universal",
    "uni_detective": "universal",
    "uni_ranger": "universal",
    "uni_corsair": "universal",
}

SHEET_W, SHEET_H = 1024, 1024
COLS, ROWS = 6, 5
CELL_W, CELL_H = SHEET_W // COLS, SHEET_H // ROWS  # 170, 204


def strip_backdrop(im: Image.Image) -> None:
    w, h = im.size
    px = im.load()
    assert px is not None
    c0 = px[min(2, w - 1), min(2, h - 1)]
    is_green = c0[3] >= 16 and c0[1] >= 95 and (c0[1] - c0[0]) >= 24 and (c0[1] - c0[2]) >= 24
    bg_r, bg_g, bg_b = c0[0], c0[1], c0[2]

    def is_bg(r: int, g: int, b: int, a: int) -> bool:
        if a < 16:
            return True
        if is_green:
            return g >= 95 and (g - r) >= 24 and (g - b) >= 24
        return abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b) <= 52

    visited = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            if is_bg(*px[x, y]):
                idx = y * w + x
                if not visited[idx]:
                    visited[idx] = 1
                    q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            if is_bg(*px[x, y]):
                idx = y * w + x
                if not visited[idx]:
                    visited[idx] = 1
                    q.append((x, y))

    while q:
        cx, cy = q.popleft()
        px[cx, cy] = (0, 0, 0, 0)
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if 0 <= nx < w and 0 <= ny < h:
                nidx = ny * w + nx
                if not visited[nidx] and is_bg(*px[nx, ny]):
                    visited[nidx] = 1
                    q.append((nx, ny))

    if is_green:
        for y in range(h):
            for x in range(w):
                r, g, b, a = px[x, y]
                if a >= 16 and g >= 165 and (g - max(r, b)) >= 80:
                    px[x, y] = (0, 0, 0, 0)
        for _ in range(2):
            for y in range(h):
                for x in range(w):
                    r, g, b, a = px[x, y]
                    if a > 0 and g > max(r, b) + 14:
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            nx, ny = x + dx, y + dy
                            if 0 <= nx < w and 0 <= ny < h and px[nx, ny][3] == 0:
                                if g >= 130 and (g - max(r, b)) >= 45:
                                    px[x, y] = (0, 0, 0, 0)
                                else:
                                    avg = (r + b) // 2
                                    px[x, y] = (r, min(g, avg + 6), b, a)
                                break


def extract_21_crops_smart(im: Image.Image) -> dict[tuple[int, int], tuple[Image.Image, int]]:
    """Extract 21 poses via connected-component row grouping; falls back to 6x5 grid."""
    w, h = im.size
    px = im.load()
    assert px is not None
    seen = bytearray(w * h)
    blobs: list[tuple[int, int, int, int]] = []
    min_area = max(350, int((w * h) * 0.0008))

    for y in range(h):
        for x in range(w):
            idx = y * w + x
            if seen[idx] or px[x, y][3] == 0:
                continue
            bq: deque[tuple[int, int]] = deque([(x, y)])
            seen[idx] = 1
            minx = maxx = x
            miny = maxy = y
            area = 0
            while bq:
                cx, cy = bq.popleft()
                area += 1
                if cx < minx:
                    minx = cx
                if cx > maxx:
                    maxx = cx
                if cy < miny:
                    miny = cy
                if cy > maxy:
                    maxy = cy
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < w and 0 <= ny < h:
                        nidx = ny * w + nx
                        if not seen[nidx] and px[nx, ny][3] > 0:
                            seen[nidx] = 1
                            bq.append((nx, ny))
            if area >= min_area and (maxx - minx) >= w // 28 and (maxy - miny) >= h // 16:
                blobs.append((minx, miny, maxx + 1, maxy + 1))

    blobs.sort(key=lambda b: (b[1] + b[3]) * 0.5)
    rows: list[list[tuple[int, int, int, int]]] = []
    row_centers: list[float] = []
    row_tol = h * 0.09
    for b in blobs:
        cy = (b[1] + b[3]) * 0.5
        if not rows or abs(cy - row_centers[-1]) > row_tol:
            rows.append([b])
            row_centers.append(cy)
        else:
            rows[-1].append(b)
    for r in rows:
        r.sort(key=lambda b: b[0])

    if len(rows) >= 4 and len(rows[0]) >= 6 and len(rows[1]) >= 6 and len(rows[2]) >= 6 and len(rows[3]) >= 3:
        crops: dict[tuple[int, int], tuple[Image.Image, int]] = {}
        for r_idx in range(3):
            for c_idx in range(6):
                b = rows[r_idx][c_idx]
                crops[(r_idx, c_idx)] = (im.crop(b), b[3])
        for c_idx in range(3):
            b = rows[3][c_idx]
            crops[(3, c_idx)] = (im.crop(b), b[3])
        return crops

    # Fallback: strict 6x5 grid slicing
    resized = im.resize((SHEET_W, SHEET_H), Image.Resampling.LANCZOS) if im.size != (SHEET_W, SHEET_H) else im
    crops = {}
    active = (*((0, c) for c in range(6)), *((1, c) for c in range(6)), *((2, c) for c in range(6)), (3, 0), (3, 1), (3, 2))
    for r_idx, c_idx in active:
        cell = resized.crop((c_idx * CELL_W, r_idx * CELL_H, (c_idx + 1) * CELL_W, (r_idx + 1) * CELL_H))
        bbox = cell.getbbox()
        if bbox:
            crops[(r_idx, c_idx)] = (cell.crop(bbox), bbox[3])
    return crops


def compose_standard_sheet_and_portrait(src_path: Path) -> tuple[Image.Image, Image.Image]:
    im = Image.open(src_path).convert("RGBA")
    strip_backdrop(im)
    crops = extract_21_crops_smart(im)
    if not crops:
        raise ValueError(f"No opaque character sprites detected in {src_path}")

    heights = sorted(c.height for c, _b in crops.values())
    med_h = heights[len(heights) // 2]
    target_h = 160
    base_scale = target_h / max(1, med_h)
    max_w, max_h = CELL_W - 14, CELL_H - 18
    base_foot_y = CELL_H - 14

    row_bottoms: dict[int, list[int]] = {}
    for (r_idx, _c_idx), (_crop, raw_b) in crops.items():
        row_bottoms.setdefault(r_idx, []).append(raw_b)
    row_med_b = {r: sorted(bs)[len(bs) // 2] for r, bs in row_bottoms.items()}

    out = Image.new("RGBA", (SHEET_W, SHEET_H), (0, 0, 0, 0))
    for (r_idx, c_idx), (crop, raw_b) in crops.items():
        scaled_h = crop.height * base_scale
        if scaled_h < target_h * 0.88:
            scale = (target_h * 0.92) / max(1, crop.height)
        elif scaled_h > target_h * 1.12:
            scale = (target_h * 1.06) / max(1, crop.height)
        else:
            scale = base_scale
        nw = max(1, int(round(crop.width * scale)))
        nh = max(1, int(round(crop.height * scale)))
        if nw > max_w or nh > max_h:
            fit = min(max_w / nw, max_h / nh)
            nw = max(1, int(round(nw * fit)))
            nh = max(1, int(round(nh * fit)))
        resized = crop.resize((nw, nh), Image.Resampling.LANCZOS)
        stride_dy = max(-5, min(5, int(round((raw_b - row_med_b.get(r_idx, raw_b)) * scale * 0.45))))
        foot_y = min(CELL_H - 6, max(nh + 4, base_foot_y + stride_dy))
        dx = c_idx * CELL_W + (CELL_W - nw) // 2
        dy = r_idx * CELL_H + max(4, foot_y - nh)
        out.paste(resized, (dx, dy), resized)

    # Extract bust portrait from Idle Down (Row 3, Col 0)
    idle_cell = out.crop((0, CELL_H * 3, CELL_W, CELL_H * 4))
    bbox = idle_cell.getbbox()
    if bbox:
        l, t, r_b, b_b = bbox
        bw, bh = r_b - l, b_b - t
        cx = (l + r_b) // 2
        side = int(max(bw * 1.15, bh * 0.68))
        y0 = max(0, t - int(side * 0.08))
        x0 = max(0, cx - side // 2)
        pcrop = idle_cell.crop((x0, y0, min(CELL_W, x0 + side), min(CELL_H, y0 + side)))
    else:
        pcrop = idle_cell
    portrait = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    pcrop.thumbnail((148, 148), Image.Resampling.LANCZOS)
    portrait.paste(pcrop, ((160 - pcrop.width) // 2, (160 - pcrop.height) // 2), pcrop)
    return out, portrait


def main() -> int:
    parser = argparse.ArgumentParser(description="Batch import 21-frame character sprites into DiceFrame Worlds.")
    parser.add_argument("--src-dir", type=Path, default=INCOMING_DIR, help="Folder containing <char_id>.png/.jpg/.webp")
    parser.add_argument("--overwrite-portraits", action="store_true", help="Also overwrite existing hand-drawn bust portraits")
    args = parser.parse_args()

    src_dir: Path = args.src_dir
    src_dir.mkdir(parents=True, exist_ok=True)
    files = [p for p in sorted(src_dir.iterdir()) if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}]
    if not files:
        print(f"No sprite files found in {src_dir}. Expected filenames like: shen_shuang.png, aelin.png")
        return 0

    imported = 0
    for f in files:
        char_id = f.stem.strip().lower()
        world_id = CHAR_TO_WORLD.get(char_id)
        if not world_id:
            print(f"[SKIP] Unknown character id '{char_id}' ({f.name})")
            continue
        sheet, portrait = compose_standard_sheet_and_portrait(f)
        for base in (ROOT / "frontend-v2" / "public" / "town-assets", ROOT / "static-v2" / "town-assets"):
            out_dir = base / "worlds" / world_id / "characters" / char_id
            out_dir.mkdir(parents=True, exist_ok=True)
            sheet.save(out_dir / "spritesheet.png", format="PNG")
            if args.overwrite_portraits or not (out_dir / "portrait.png").is_file():
                portrait.save(out_dir / "portrait.png", format="PNG")
        print(f"[OK] {world_id}/{char_id} <- {f.name}")
        imported += 1

    print(f"Done! Imported {imported} character spritesheet(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
