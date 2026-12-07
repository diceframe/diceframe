"""Green-screen / solid-backdrop chromakey & 21-frame spritesheet normalizer for DiceFrame Worlds.

Processes any 6x5 21-frame spritesheet (1024x1024, 170x204 cells):
- Row 0 (cols 0..5): Walk Left (6 frames; Walk Right mirrors horizontally at runtime)
- Row 1 (cols 0..5): Walk Down (6 frames)
- Row 2 (cols 0..5): Walk Up (6 frames)
- Row 3 (cols 0..2): Idle Down, Idle Up, Idle Left (3 frames)
- Automatically removes chroma green (or corner-matched solid backdrop), suppresses edge spill,
  normalizes per-cell sprite scale & anchors every frame's feet to a consistent baseline so
  4-direction walk cycles animate without jitter, and extracts a 160x160 bust portrait.
"""

from __future__ import annotations

import io
from collections import deque

from PIL import Image

_SHEET_W = 1024
_SHEET_H = 1024
_COLS = 6
_ROWS = 5
_CELL_W = _SHEET_W // _COLS  # 170
_CELL_H = _SHEET_H // _ROWS  # 204
_ACTIVE_CELLS: tuple[tuple[int, int], ...] = (
    *((0, c) for c in range(6)),
    *((1, c) for c in range(6)),
    *((2, c) for c in range(6)),
    (3, 0),
    (3, 1),
    (3, 2),
)


def _strip_background(im: Image.Image) -> None:
    """In-place flood-fill removal of chroma green or corner-matched solid backdrop."""
    w, h = im.size
    px = im.load()
    assert px is not None

    # Sample corners to detect chroma green vs magenta vs white/solid backdrop
    c0 = px[2, 2]
    is_chroma_green = c0[3] >= 16 and c0[1] >= 95 and (c0[1] - c0[0]) >= 24 and (c0[1] - c0[2]) >= 24
    is_chroma_magenta = c0[3] >= 16 and c0[0] >= 140 and c0[2] >= 140 and (min(c0[0], c0[2]) - c0[1]) >= 45
    bg_r, bg_g, bg_b = c0[0], c0[1], c0[2]

    def is_bg(r: int, g: int, b: int, a: int) -> bool:
        if a < 16:
            return True
        if is_chroma_green:
            return g >= 95 and (g - r) >= 24 and (g - b) >= 24
        if is_chroma_magenta:
            return r >= 120 and b >= 120 and (min(r, b) - g) >= 35
        # Corner-matched solid color (e.g. pure white/grey/neutral studio backdrop)
        return abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b) <= 58

    visited = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()

    def seed(sx: int, sy: int) -> None:
        r, g, b, a = px[sx, sy]
        if is_bg(r, g, b, a):
            idx = sy * w + sx
            if not visited[idx]:
                visited[idx] = 1
                q.append((sx, sy))

    for x in range(w):
        seed(x, 0)
        seed(x, h - 1)
    for y in range(h):
        seed(0, y)
        seed(w - 1, y)

    # Seed from every cell's inner corners so enclosed backdrops between legs/arms clear too
    cw, ch = w // _COLS, h // _ROWS
    for row in range(_ROWS):
        for col in range(_COLS):
            for sx, sy in (
                (col * cw + 2, row * ch + 2),
                (min(w - 1, (col + 1) * cw - 2), row * ch + 2),
                (col * cw + 2, min(h - 1, (row + 1) * ch - 2)),
                (min(w - 1, (col + 1) * cw - 2), min(h - 1, (row + 1) * ch - 2)),
            ):
                seed(sx, sy)

    while q:
        cx, cy = q.popleft()
        px[cx, cy] = (0, 0, 0, 0)
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if 0 <= nx < w and 0 <= ny < h:
                nidx = ny * w + nx
                if not visited[nidx]:
                    r, g, b, a = px[nx, ny]
                    if is_bg(r, g, b, a):
                        visited[nidx] = 1
                        q.append((nx, ny))

    # Second pass for enclosed interior chroma-green pockets (e.g. between hair/shoulders or arms/legs)
    # Uses strict neon-green threshold so natural olive/forest/emerald outfits are NEVER touched!
    if is_chroma_green:
        for y in range(h):
            for x in range(w):
                idx = y * w + x
                if not visited[idx]:
                    r, g, b, a = px[x, y]
                    if a >= 16 and g >= 165 and (g - max(r, b)) >= 80:
                        visited[idx] = 1
                        q.append((x, y))
        while q:
            cx, cy = q.popleft()
            px[cx, cy] = (0, 0, 0, 0)
            for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                if 0 <= nx < w and 0 <= ny < h:
                    nidx = ny * w + nx
                    if not visited[nidx]:
                        r, g, b, a = px[nx, ny]
                        if a >= 16 and g >= 105 and (g - r) >= 32 and (g - b) >= 32:
                            visited[nidx] = 1
                            q.append((nx, ny))

    # Edge spill suppression along transparent silhouette boundaries
    if is_chroma_green:
        for _pass in range(2):
            for y in range(h):
                for x in range(w):
                    r, g, b, a = px[x, y]
                    if a > 0 and g > max(r, b) + 14:
                        has_trans = False
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            nx, ny = x + dx, y + dy
                            if 0 <= nx < w and 0 <= ny < h and px[nx, ny][3] == 0:
                                has_trans = True
                                break
                        if has_trans:
                            if g >= 135 and (g - max(r, b)) >= 48:
                                px[x, y] = (0, 0, 0, 0)
                            else:
                                avg = (r + b) // 2
                                px[x, y] = (r, min(g, avg + 8), b, a)

    # Despeckle isolated 1px opaque noise islands (inspired by pixel-snapped sprite cleanup)
    stray: list[tuple[int, int]] = []
    for y in range(1, h - 1):
        for x in range(1, w - 1):
            if px[x, y][3] > 0:
                opaque_neighbors = 0
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    if px[x + dx, y + dy][3] > 16:
                        opaque_neighbors += 1
                if opaque_neighbors == 0:
                    stray.append((x, y))
    for sx, sy in stray:
        px[sx, sy] = (0, 0, 0, 0)


def _normalize_cells(im: Image.Image) -> Image.Image:
    """Align every active cell to a uniform height while preserving subtle 3/4 depth stride offset."""
    raw_crops: dict[tuple[int, int], tuple[Image.Image, int]] = {}
    heights: list[int] = []
    row_bottoms: dict[int, list[int]] = {}

    for row, col in _ACTIVE_CELLS:
        x0, y0 = col * _CELL_W, row * _CELL_H
        cell = im.crop((x0, y0, x0 + _CELL_W, y0 + _CELL_H))
        # Clear 2px margin inside cell in case a faint guide border remained
        cpx = cell.load()
        assert cpx is not None
        for mx in range(_CELL_W):
            for my in (0, 1, _CELL_H - 2, _CELL_H - 1):
                cpx[mx, my] = (0, 0, 0, 0)
        for my in range(_CELL_H):
            for mx in (0, 1, _CELL_W - 2, _CELL_W - 1):
                cpx[mx, my] = (0, 0, 0, 0)

        bbox = cell.getbbox()
        if bbox:
            l, t, r, b = bbox
            bw, bh = r - l, b - t
            if bw >= 8 and bh >= 12:
                crop = cell.crop(bbox)
                raw_crops[(row, col)] = (crop, b)
                heights.append(bh)
                row_bottoms.setdefault(row, []).append(b)

    out = Image.new("RGBA", (_SHEET_W, _SHEET_H), (0, 0, 0, 0))
    if not raw_crops:
        return out

    # Target sprite height ~158px inside 170x204 cell, preserving natural bounce & depth stride
    heights_sorted = sorted(heights)
    median_h = heights_sorted[len(heights_sorted) // 2]
    target_h = 158
    base_scale = target_h / max(median_h, 1)
    max_w = _CELL_W - 16
    max_h = _CELL_H - 20
    base_foot_y = _CELL_H - 14
    row_median_b = {
        r: sorted(bs)[len(bs) // 2]
        for r, bs in row_bottoms.items()
        if bs
    }

    for (row, col), (crop, raw_b) in raw_crops.items():
        # Clamp per-frame height deviation gently so no single frame suddenly shrinks/balloons
        scaled_h = crop.height * base_scale
        if scaled_h < target_h * 0.88:
            scale = (target_h * 0.92) / max(crop.height, 1)
        elif scaled_h > target_h * 1.12:
            scale = (target_h * 1.06) / max(crop.height, 1)
        else:
            scale = base_scale

        nw = max(1, int(round(crop.width * scale)))
        nh = max(1, int(round(crop.height * scale)))
        if nw > max_w or nh > max_h:
            fit = min(max_w / nw, max_h / nh)
            nw = max(1, int(round(nw * fit)))
            nh = max(1, int(round(nh * fit)))

        resized = crop.resize((nw, nh), Image.Resampling.LANCZOS)
        # Lock horizontal center-of-mass (head+torso band) to cell midpoint to prevent sideways walk jitter!
        rpx = resized.load()
        assert rpx is not None
        band_h = max(1, int(nh * 0.72))
        sum_x = 0
        cnt_x = 0
        for yy in range(band_h):
            for xx in range(nw):
                if rpx[xx, yy][3] >= 48:
                    sum_x += xx
                    cnt_x += 1
        com_x = (sum_x / cnt_x) if cnt_x > 0 else (nw / 2.0)
        offset_x = int(round((_CELL_W / 2.0) - com_x))
        offset_x = max(4, min(_CELL_W - nw - 4, offset_x))

        # Preserve subtle vertical stride/bob depth (+/-2px) relative to row median foot line
        med_b = row_median_b.get(row, raw_b)
        stride_dy = int(round((raw_b - med_b) * scale * 0.3))
        stride_dy = max(-2, min(2, stride_dy))
        foot_y = min(_CELL_H - 6, max(nh + 4, base_foot_y + stride_dy))

        dx = col * _CELL_W + offset_x
        dy = row * _CELL_H + max(4, foot_y - nh)
        out.paste(resized, (dx, dy), resized)

    return out


def process_single_prop_greenscreen(raw_bytes: bytes, *, max_side: int = 768) -> bytes:
    """Strip green-screen or corner solid backdrop from a single building/decor prop PNG."""
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    if max(im.size) > max_side:
        im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)

    w, h = im.size
    px = im.load()
    assert px is not None
    c0 = px[min(2, w - 1), min(2, h - 1)]
    # Only run backdrop stripping when the image is opaque at corners (i.e. not already transparent PNG)
    if c0[3] >= 200:
        is_green = c0[1] >= 95 and (c0[1] - c0[0]) >= 24 and (c0[1] - c0[2]) >= 24
        is_magenta = c0[0] >= 140 and c0[2] >= 140 and (min(c0[0], c0[2]) - c0[1]) >= 45
        bg_r, bg_g, bg_b = c0[0], c0[1], c0[2]

        def is_bg(r: int, g: int, b: int, a: int) -> bool:
            if a < 16:
                return True
            if is_green:
                return g >= 95 and (g - r) >= 24 and (g - b) >= 24
            if is_magenta:
                return r >= 120 and b >= 120 and (min(r, b) - g) >= 35
            return abs(r - bg_r) + abs(g - bg_g) + abs(b - bg_b) <= 46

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
                    if a > 0 and g > max(r, b) + 14:
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            nx, ny = x + dx, y + dy
                            if 0 <= nx < w and 0 <= ny < h and px[nx, ny][3] == 0:
                                avg = (r + b) // 2
                                px[x, y] = (r, min(g, avg + 8), b, a)
                                break

    bbox = im.getbbox()
    if bbox:
        im = im.crop(bbox)
    out_buf = io.BytesIO()
    im.save(out_buf, format="PNG")
    return out_buf.getvalue()


def process_square_portrait(raw_bytes: bytes, *, size: int = 256) -> bytes:
    """Center-crop and resize any uploaded PNG/JPG/WEBP into a crisp square avatar portrait."""
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    w, h = im.size
    side = min(w, h)
    left = (w - side) // 2
    top = max(0, (h - side) // 3)
    cropped = im.crop((left, top, left + side, top + side))
    cropped = cropped.resize((size, size), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    return buf.getvalue()


def process_21frame_greenscreen(raw_bytes: bytes) -> tuple[bytes, bytes]:
    """Strip chroma backdrop, align all 21 frames to a shared foot baseline, and return (sheet_png, portrait_png)."""
    im = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
    if im.size != (_SHEET_W, _SHEET_H):
        im = im.resize((_SHEET_W, _SHEET_H), Image.Resampling.LANCZOS)

    _strip_background(im)
    aligned = _normalize_cells(im)

    sheet_buf = io.BytesIO()
    aligned.save(sheet_buf, format="PNG")

    # Crop crisp 160x160 bust portrait from idle-down Frame 18 (row=3, col=0)
    frame = aligned.crop((0, _CELL_H * 3, _CELL_W, _CELL_H * 4))
    bbox = frame.getbbox()
    if bbox:
        l, t, r_b, b_b = bbox
        bw, bh = r_b - l, b_b - t
        cx_p = (l + r_b) // 2
        side = int(max(bw * 1.15, bh * 0.68))
        y0 = max(0, t - int(side * 0.08))
        x0 = max(0, cx_p - side // 2)
        crop = frame.crop((x0, y0, min(_CELL_W, x0 + side), min(_CELL_H, y0 + side)))
    else:
        crop = frame

    canvas = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
    crop.thumbnail((148, 148), Image.Resampling.LANCZOS)
    canvas.paste(crop, ((160 - crop.width) // 2, (160 - crop.height) // 2), crop)
    port_buf = io.BytesIO()
    canvas.save(port_buf, format="PNG")

    return sheet_buf.getvalue(), port_buf.getvalue()


def snap_octopath_pixel_sheet(sheet_png: bytes, *, pixel_scale: int = 4) -> bytes:
    """Snap a 1024x1024 (6x5, 170x204) aligned sheet onto a crisp 32-bit HD-2D pixel grid."""
    im = Image.open(io.BytesIO(sheet_png)).convert("RGBA")
    out = Image.new("RGBA", (_SHEET_W, _SHEET_H), (0, 0, 0, 0))
    pix_w = max(24, _CELL_W // pixel_scale)  # 42px wide sprite grid
    pix_h = max(30, _CELL_H // pixel_scale)  # 51px tall sprite grid

    for row in range(4):
        cols = 3 if row == 3 else 6
        for col in range(cols):
            x0, y0 = col * _CELL_W, row * _CELL_H
            cell = im.crop((x0, y0, x0 + _CELL_W, y0 + _CELL_H))
            if cell.getbbox() is None:
                continue
            small = cell.resize((pix_w, pix_h), Image.Resampling.BOX)
            spx = small.load()
            assert spx is not None
            for yy in range(pix_h):
                for xx in range(pix_w):
                    r, g, b, a = spx[xx, yy]
                    if a < 115:
                        spx[xx, yy] = (0, 0, 0, 0)
                    else:
                        spx[xx, yy] = (r, g, b, 255)
            crisp = small.resize((pix_w * pixel_scale, pix_h * pixel_scale), Image.Resampling.NEAREST)
            ox = x0 + (_CELL_W - crisp.width) // 2
            oy = y0 + (_CELL_H - crisp.height) // 2
            out.alpha_composite(crisp, (ox, oy))

    # Guarantee Row 3 Col 1 (idle-up) is truly back-facing when a model draws a front duplicate
    idle_up = out.crop((1 * _CELL_W, 3 * _CELL_H, 2 * _CELL_W, 4 * _CELL_H))
    idle_down = out.crop((0, 3 * _CELL_H, _CELL_W, 4 * _CELL_H))
    walk_up_mid = out.crop((1 * _CELL_W, 2 * _CELL_H, 2 * _CELL_W, 3 * _CELL_H))
    id_px = idle_up.load()
    dn_px = idle_down.load()
    up_px = walk_up_mid.load()
    assert id_px is not None and dn_px is not None and up_px is not None
    diff_down = 0
    diff_up = 0
    for yy in range(16, _CELL_H // 2, 4):
        for xx in range(24, _CELL_W - 24, 4):
            r, g, b, a = id_px[xx, yy]
            r1, g1, b1, a1 = dn_px[xx, yy]
            r2, g2, b2, a2 = up_px[xx, yy]
            diff_down += abs(r - r1) + abs(g - g1) + abs(b - b1) + abs(a - a1)
            diff_up += abs(r - r2) + abs(g - g2) + abs(b - b2) + abs(a - a2)
    if diff_down < diff_up and walk_up_mid.getbbox() is not None:
        out.paste((0, 0, 0, 0), (1 * _CELL_W, 3 * _CELL_H, 2 * _CELL_W, 4 * _CELL_H))
        out.alpha_composite(walk_up_mid, (1 * _CELL_W, 3 * _CELL_H))

    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
