#!/usr/bin/env python3
"""Offline AI Art Pack Forge for DiceFrame Worlds (/town).

Generates, cleans (chroma-key / white-bg cutout + foot-baseline anchor alignment +
optional pixel grid snapping), and packs theme art packs into:
    frontend-v2/public/town-assets/<theme_id>/manifest.json

Players never need an image generation API key: maintainers or creators run this
offline once per theme pack, and the client hot-loads any present PNG slots while
falling back cleanly to built-in procedural textures.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
THEMES_DIR = ROOT / "src" / "town" / "themes"
DEFAULT_OUT_ROOT = ROOT / "frontend-v2" / "public" / "town-assets"

STYLE_PRESETS: dict[str, str] = {
    "handpainted": (
        "cozy warm hand-painted 2.5D top-down indie farming RPG game asset, "
        "3/4 orthographic perspective, consistent top-left warm sunlight, soft painterly brushwork, "
        "clean readable silhouette, no text, no UI"
    ),
    "pixel": (
        "crisp 32-bit top-down indie farming RPG pixel art game asset, "
        "3/4 perspective, clean single-pixel outlines, restrained cozy Stardew-like palette, "
        "no anti-aliasing blur, no text, no UI"
    ),
}

THEME_FLAVOR: dict[str, str] = {
    "mistbrook": "European frontier fantasy village, timber-frame cottages, cobblestone, warm lanterns",
    "qingyun": "Classical Chinese wuxia mountain village, blue-grey curved tile roofs, bamboo groves, red lanterns, ink-wash warmth",
}


def build_slot_prompts(theme_id: str, style: str = "handpainted") -> list[dict[str, Any]]:
    theme_path = THEMES_DIR / f"{theme_id}.json"
    if not theme_path.is_file():
        raise FileNotFoundError(f"Theme not found: {theme_path}")
    theme = json.loads(theme_path.read_text(encoding="utf-8"))
    style_desc = STYLE_PRESETS.get(style, STYLE_PRESETS["handpainted"])
    flavor = THEME_FLAVOR.get(theme_id, theme.get("subtitle_en") or theme.get("name_en") or theme_id)
    landmarks = theme.get("landmark_labels") or {}

    slots: list[dict[str, Any]] = [
        {
            "key": "tile:grass",
            "file": "tile_grass.png",
            "size": [48, 48],
            "cutout": False,
            "prompt": f"seamless flat top-down meadow grass ground tile, low contrast, {flavor}, {style_desc}",
        },
        {
            "key": "tile:dirt_path",
            "file": "tile_dirt_path.png",
            "size": [48, 48],
            "cutout": False,
            "prompt": f"seamless top-down warm compacted dirt road tile, soft pebbles, {flavor}, {style_desc}",
        },
        {
            "key": "tile:stone_path",
            "file": "tile_stone_path.png",
            "size": [48, 48],
            "cutout": False,
            "prompt": f"seamless top-down village square cobblestone tile, {flavor}, {style_desc}",
        },
        {
            "key": "struct:farmhouse",
            "file": "struct_farmhouse.png",
            "size": [144, 120],
            "cutout": True,
            "prompt": f"single isolated cozy homestead cottage ({landmarks.get('farmhouse', 'farmhouse')}), centered on pure solid chroma green #00FF00 background, {flavor}, {style_desc}",
        },
        {
            "key": "struct:tavern",
            "file": "struct_tavern.png",
            "size": [144, 120],
            "cutout": True,
            "prompt": f"single isolated lively village tavern/inn ({landmarks.get('tavern', 'tavern')}) with glowing warm windows, centered on pure solid chroma green #00FF00 background, {flavor}, {style_desc}",
        },
        {
            "key": "struct:smithy",
            "file": "struct_smithy.png",
            "size": [144, 120],
            "cutout": True,
            "prompt": f"single isolated blacksmith forge workshop ({landmarks.get('smithy', 'smithy')}) with warm furnace glow, centered on pure solid chroma green #00FF00 background, {flavor}, {style_desc}",
        },
        {
            "key": "struct:general_store",
            "file": "struct_general_store.png",
            "size": [144, 120],
            "cutout": True,
            "prompt": f"single isolated village general market shop ({landmarks.get('general_store', 'market')}) with awning, centered on pure solid chroma green #00FF00 background, {flavor}, {style_desc}",
        },
        {
            "key": "struct:tree",
            "file": "struct_tree.png",
            "size": [68, 86],
            "cutout": True,
            "prompt": f"single lush village tree, centered on pure solid chroma green #00FF00 background, {flavor}, {style_desc}",
        },
        {
            "key": "struct:lamp",
            "file": "struct_lamp.png",
            "size": [48, 68],
            "cutout": True,
            "prompt": f"single glowing village street lantern post, centered on pure solid chroma green #00FF00 background, {flavor}, {style_desc}",
        },
    ]

    for npc in theme.get("npcs") or []:
        nid = npc["id"]
        role = npc.get("roleTitle") or npc.get("roleKey") or "villager"
        slots.append(
            {
                "key": f"portrait:{nid}",
                "file": f"portrait_{nid}.png",
                "size": [384, 448],
                "cutout": False,
                "prompt": f"expressive anime-style indie game bust portrait of {npc['name']} ({role}), warm smiling expression, {flavor}, crisp cel shading, no text",
            }
        )
        slots.append(
            {
                "key": f"char:{nid}",
                "file": f"char_{nid}.png",
                "size": [44, 56],
                "cutout": True,
                "prompt": f"single chibi top-down game character sprite facing forward for {npc['name']} ({role}), centered on pure solid chroma green #00FF00 background, {flavor}, {style_desc}",
            }
        )

    return slots


def calibrate_image(
    src_path: Path,
    dst_path: Path,
    *,
    target_size: tuple[int, int],
    cutout: bool,
    pixel_snap: bool = False,
    crop_box: tuple[int, int, int, int] | None = None,
) -> None:
    """Flood-fill chroma cutout (preserves green foliage/tunics), green-shadow neutralization,
    despill, foreground crop, foot-baseline anchor lock & crisp resize."""
    from collections import deque

    try:
        from PIL import Image
    except ImportError as exc:
        raise RuntimeError("Pillow is required for image calibration: pip install pillow") from exc

    img = Image.open(src_path).convert("RGBA")
    if crop_box is not None:
        img = img.crop(crop_box)

    if cutout:
        px = img.load()
        w, h = img.size
        r0, g0, b0, _ = px[0, 0]
        is_green_bg = g0 > 130 and g0 > r0 + 35 and g0 > b0 + 35
        is_white_bg = r0 > 225 and g0 > 225 and b0 > 225

        if is_green_bg:
            # 1. Edge-seeded flood fill for neon chroma green background (protects olive/emerald foliage & clothes)
            visited = bytearray(w * h)
            q: deque[tuple[int, int]] = deque()

            def is_neon_bg(r: int, g: int, b: int) -> bool:
                mx = r if r > b else b
                if g >= 120 and (g - mx) >= 55 and r <= 135 and b <= 135:
                    return True
                # Also dissolve neon-chartreuse lantern glow halos bleeding onto #00FF00 (keeps warm amber glass where r >= g)
                if g >= 185 and (g - b) >= 125 and g > r + 22 and b <= 105:
                    return True
                return False

            def is_green_shadow(r: int, g: int, b: int) -> bool:
                mx = r if r > b else b
                return g >= 95 and (g - mx) >= 48 and r < 95 and b < 95

            for x in range(w):
                for y in (0, h - 1):
                    r, g, b, _ = px[x, y]
                    if is_neon_bg(r, g, b):
                        visited[y * w + x] = 1
                        q.append((x, y))
            for y in range(h):
                for x in (0, w - 1):
                    if visited[y * w + x]:
                        continue
                    r, g, b, _ = px[x, y]
                    if is_neon_bg(r, g, b):
                        visited[y * w + x] = 1
                        q.append((x, y))

            while q:
                cx, cy = q.popleft()
                px[cx, cy] = (0, 0, 0, 0)
                for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
                    if 0 <= nx < w and 0 <= ny < h:
                        idx = ny * w + nx
                        if not visited[idx]:
                            r, g, b, _ = px[nx, ny]
                            if is_neon_bg(r, g, b):
                                visited[idx] = 1
                                q.append((nx, ny))

            # 2. Clear enclosed pure-neon chroma pockets (e.g. between legs, under stall tables, tree branches)
            for y in range(h):
                for x in range(w):
                    r, g, b, a = px[x, y]
                    if a == 0:
                        continue
                    mx = r if r > b else b
                    if g >= 195 and (g - mx) >= 115 and r <= 95 and b <= 95:
                        px[x, y] = (0, 0, 0, 0)
                        visited[y * w + x] = 1

            # 3. Clean outer fringe: neutralize green cast shadows & despill boundary pixels adjacent to transparency
            for y in range(h):
                for x in range(w):
                    r, g, b, a = px[x, y]
                    if a == 0:
                        continue
                    # Check if touching transparent pixel (within 2px)
                    near_bg = False
                    for dy in (-2, -1, 0, 1, 2):
                        for dx in (-2, -1, 0, 1, 2):
                            nx, ny = x + dx, y + dy
                            if 0 <= nx < w and 0 <= ny < h and px[nx, ny][3] == 0:
                                near_bg = True
                                break
                        if near_bg:
                            break
                    if near_bg:
                        mx = r if r > b else b
                        if is_green_shadow(r, g, b) and g > 140 and r < 70 and b < 70:
                            px[x, y] = (0, 0, 0, 0)
                        elif g > mx + 24:
                            # Soft despill green halo on silhouette edges
                            px[x, y] = (r, mx + 12, b, a)
        elif is_white_bg:
            for y in range(h):
                for x in range(w):
                    r, g, b, _ = px[x, y]
                    if r > 232 and g > 232 and b > 232:
                        px[x, y] = (0, 0, 0, 0)

        bbox = img.getbbox()
        if bbox:
            img = img.crop(bbox)

        # Fit into target canvas with locked bottom foot baseline (prevents in-game drift)
        tw, th = target_size
        resample = Image.Resampling.NEAREST if pixel_snap else Image.Resampling.LANCZOS
        scale = min((tw - 4) / max(1, img.width), (th - 4) / max(1, img.height))
        nw = max(1, int(round(img.width * scale)))
        nh = max(1, int(round(img.height * scale)))
        resized = img.resize((nw, nh), resample=resample)
        canvas = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        paste_x = (tw - nw) // 2
        paste_y = th - nh - 2
        canvas.paste(resized, (paste_x, paste_y), resized)
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(dst_path, "PNG")
        return

    resample = Image.Resampling.NEAREST if pixel_snap else Image.Resampling.LANCZOS
    resized = img.resize(target_size, resample=resample)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    resized.save(dst_path, "PNG")


def call_openai_image_api(
    *,
    api_base: str,
    api_key: str,
    model: str,
    prompt: str,
    size: str = "1024x1024",
) -> bytes:
    url = api_base.rstrip("/")
    if not url.endswith("/images/generations"):
        url = f"{url}/images/generations"
    payload = json.dumps(
        {"model": model, "prompt": prompt, "n": 1, "size": size, "response_format": "b64_json"}
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {api_key}"} if api_key else {}),
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    item = (data.get("data") or [{}])[0]
    if item.get("b64_json"):
        return base64.b64decode(item["b64_json"])
    if item.get("url"):
        with urllib.request.urlopen(item["url"], timeout=60) as dl:
            return dl.read()
    raise RuntimeError("Image API returned neither b64_json nor url")


def write_manifest(out_dir: Path, theme_id: str, style: str, slots: list[dict[str, Any]]) -> Path:
    present: dict[str, str] = {}
    for slot in slots:
        target = out_dir / slot["file"]
        if target.is_file():
            present[slot["key"]] = f"/v2-assets/town-assets/{theme_id}/{slot['file']}"
    manifest = {
        "packId": f"{theme_id}-{style}",
        "themeId": theme_id,
        "style": style,
        "slots": present,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest_path


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Offline AI Asset Forge for DiceFrame Worlds")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_plan = sub.add_parser("plan", help="Export prompt sheet for a theme")
    p_plan.add_argument("--theme", default="mistbrook")
    p_plan.add_argument("--style", choices=("handpainted", "pixel"), default="handpainted")
    p_plan.add_argument("--out", default="")

    p_cal = sub.add_parser("calibrate", help="Calibrate raw PNGs in a folder into a game-ready art pack")
    p_cal.add_argument("--theme", default="mistbrook")
    p_cal.add_argument("--style", choices=("handpainted", "pixel"), default="handpainted")
    p_cal.add_argument("--input", required=True, help="Folder containing raw <file> images")
    p_cal.add_argument("--out-dir", default="")

    p_gen = sub.add_parser("generate", help="Generate & calibrate all slots via an OpenAI-compatible image API")
    p_gen.add_argument("--theme", default="mistbrook")
    p_gen.add_argument("--style", choices=("handpainted", "pixel"), default="handpainted")
    p_gen.add_argument("--api-base", default=os.environ.get("ASSET_FORGE_BASE_URL", ""))
    p_gen.add_argument("--api-key", default=os.environ.get("ASSET_FORGE_API_KEY", ""))
    p_gen.add_argument("--model", default=os.environ.get("ASSET_FORGE_MODEL", "gpt-image-1"))
    p_gen.add_argument("--out-dir", default="")

    args = parser.parse_args(argv)
    slots = build_slot_prompts(args.theme, args.style)

    if args.cmd == "plan":
        payload = json.dumps({"theme": args.theme, "style": args.style, "slots": slots}, indent=2, ensure_ascii=False)
        if args.out:
            Path(args.out).write_text(payload + "\n", encoding="utf-8")
            print(f"Wrote {len(slots)} slot prompts -> {args.out}")
        else:
            print(payload)
        return 0

    out_dir = Path(args.out_dir) if args.out_dir else (DEFAULT_OUT_ROOT / args.theme)
    out_dir.mkdir(parents=True, exist_ok=True)
    pixel_snap = args.style == "pixel"

    if args.cmd == "calibrate":
        raw_dir = Path(args.input)
        count = 0
        for slot in slots:
            src = raw_dir / slot["file"]
            if not src.is_file():
                continue
            calibrate_image(
                src,
                out_dir / slot["file"],
                target_size=(slot["size"][0], slot["size"][1]),
                cutout=bool(slot["cutout"]),
                pixel_snap=pixel_snap,
            )
            count += 1
        manifest_path = write_manifest(out_dir, args.theme, args.style, slots)
        print(f"Calibrated {count} assets -> {manifest_path}")
        return 0

    if args.cmd == "generate":
        if not args.api_base:
            print("Missing --api-base (or ASSET_FORGE_BASE_URL)", file=sys.stderr)
            return 2
        raw_dir = out_dir / "_raw"
        raw_dir.mkdir(parents=True, exist_ok=True)
        for slot in slots:
            print(f"Generating {slot['key']} ({slot['file']})...")
            raw_bytes = call_openai_image_api(
                api_base=args.api_base,
                api_key=args.api_key,
                model=args.model,
                prompt=slot["prompt"],
            )
            raw_file = raw_dir / slot["file"]
            raw_file.write_bytes(raw_bytes)
            calibrate_image(
                raw_file,
                out_dir / slot["file"],
                target_size=(slot["size"][0], slot["size"][1]),
                cutout=bool(slot["cutout"]),
                pixel_snap=pixel_snap,
            )
        manifest_path = write_manifest(out_dir, args.theme, args.style, slots)
        print(f"Generated & calibrated {len(slots)} slots -> {manifest_path}")
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
