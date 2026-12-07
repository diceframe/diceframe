"""Batch Art Generator for DiceFrame Worlds (/town) using Volcengine Doubao-Seedream-5.5.

Reads credentials securely from (in order):
1. Environment / `.env`: ARK_API_KEY (or VOLCES_API_KEY / SEEDREAM_API_KEY)
2. DiceFrame local `data/config.json` + `data/secrets.json` Volcengine provider entry

Outputs clean transparent PNG props, modular buildings, seamless clean terrain textures,
and refreshed 21-frame 4-direction spritesheets directly into:
  frontend-v2/public/town-assets/  AND  static-v2/town-assets/

Usage:
  python tools/generate_town_assets_seedream.py --only props
  python tools/generate_town_assets_seedream.py --only terrain,buildings,foliage
  python tools/generate_town_assets_seedream.py --only sprites --chars shen_shuang,hua_niang
  python tools/generate_town_assets_seedream.py --only all
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
from pathlib import Path
import shutil
import sys

import aiohttp
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.runtime_env import load_project_env
from src.town.chromakey import process_21frame_greenscreen, process_single_prop_greenscreen

PUBLIC_ROOT = ROOT / "frontend-v2" / "public" / "town-assets"
STATIC_ROOT = ROOT / "static-v2" / "town-assets"
DEFAULT_ENDPOINT = "https://ark.cn-beijing.volces.com/api/v3/images/generations"
DEFAULT_MODEL = "doubao-seedream-5-5-261028"

STYLE_BASE = (
    "Clean hand-painted 2D top-down 3/4 view watercolor tabletop RPG game art, "
    "warm sepia ink outlines, low visual noise, crisp readable silhouette, studio Ghibli / Jiangnan watercolor charm, "
    "no text, no watermark, no frame."
)

PROP_JOBS: dict[str, str] = {
    "bench": f"Single isolated wooden park bench with carved timber grain, top-down 3/4 RPG prop, transparent background, no floor patch. {STYLE_BASE}",
    "campfire": f"Single isolated stone-ringed wood campfire with warm glowing orange flames and embers, top-down 3/4 RPG prop, transparent background, no ground slab. {STYLE_BASE}",
    "stall": f"Single isolated cozy market merchant wooden stall with red-and-cream striped cloth awning and baskets, top-down 3/4 RPG prop, transparent background, no ground patch. {STYLE_BASE}",
    "noticeboard": f"Single isolated wooden town square notice board with parchment flyers pinned on it and tiled timber roof cap, top-down 3/4 RPG prop, transparent background. {STYLE_BASE}",
    "lantern_post": f"Single isolated wrought-iron street lantern post holding a warm glowing amber paper lantern, top-down 3/4 RPG prop, transparent background, no ground shadow box. {STYLE_BASE}",
}

FOLIAGE_JOBS: dict[str, str] = {
    "tree_cluster": f"Single isolated lush hand-painted RPG village willow and pine tree cluster canopy, top-down 3/4 view, transparent background, clean silhouette. {STYLE_BASE}",
    "bamboo_clump": f"Single isolated graceful green bamboo grove cluster, top-down 3/4 view Jiangnan RPG scenery, transparent background. {STYLE_BASE}",
    "stone_bridge": f"Single isolated arched wooden and stone footbridge spanning horizontally left-to-right with small warm lantern posts, top-down 3/4 RPG view, transparent background. {STYLE_BASE}",
    "dock_pier": f"Single isolated wooden riverside pier jetty with mooring posts and a small wooden rowboat beside it, top-down 3/4 RPG view, transparent background. {STYLE_BASE}",
}

BUILDING_JOBS: dict[str, str] = {
    "teahouse": f"Single isolated two-story Jiangnan timber teahouse inn with dark slate curved roof, warm glowing paper lanterns under the eaves, open doorway facing south, top-down 3/4 RPG building, completely transparent background, no ground slab. {STYLE_BASE}",
    "smithy": f"Single isolated riverside stone-and-timber swordsmith forge workshop with glowing brick furnace chimney, anvil courtyard and tiled roof, top-down 3/4 RPG building, completely transparent background, no extra terrain. {STYLE_BASE}",
    "store": f"Single isolated charming village general store shop with timber eaves, hanging sign banner and warm lit windows, top-down 3/4 RPG building, completely transparent background. {STYLE_BASE}",
    "cottage": f"Single isolated cozy thatched-roof village wooden cottage house with chimney and small warm window, top-down 3/4 RPG building, completely transparent background. {STYLE_BASE}",
    "archive": f"Single isolated traditional timber scholar pavilion library hall with upturned blue-grey tiled roof and stone steps, top-down 3/4 RPG building, completely transparent background. {STYLE_BASE}",
    "inn": f"Single isolated warm stone-and-timber frontier fantasy tavern inn with glowing windows and pitched shingled roof, top-down 3/4 RPG building, completely transparent background. {STYLE_BASE}",
}

TERRAIN_JOBS: dict[str, str] = {
    "grass": f"Ultra-clean flat top-down orthographic watercolor meadow lawn texture, uniform soft pastel sage-green and warm sunlit olive washes, extremely gentle subtle short grass tufts scattered evenly everywhere, ZERO horizontal stripes, ZERO rows, ZERO furrows, ZERO fences, low visual noise so RPG characters pop clearly, seamlessly tileable. {STYLE_BASE}",
    "stone_road": f"Seamless tileable top-down RPG warm pale limestone cobblestone street pavement texture, very clean soft flat light-beige and cool-grey stones, low visual noise so dark character outlines pop clearly, flat orthographic ground tile. {STYLE_BASE}",
    "water": f"Seamless tileable top-down RPG tranquil jade-teal river water surface texture with subtle gentle painterly ripples, clean low-noise watercolor style, flat orthographic tile, no boats, no banks. {STYLE_BASE}",
}

CHARACTER_REFRESH_SPECS: dict[str, tuple[str, str]] = {
    "shen_shuang": ("qingyun", "Young female Jianghu swordswoman in slate-blue and white Song-dynasty martial tunic, high dark ponytail, jade sash, carrying a sheathed slender sword at her waist"),
    "hua_niang": ("qingyun", "Graceful female Jiangnan teahouse proprietor in warm crimson and cream silk robe, ornate hairpins, holding a small folding fan"),
    "su_mochen": ("qingyun", "Calm male Jiangnan scholar and archivist in deep indigo embroidered robe with ink sash and jade pendant"),
    "gu_qing": ("qingyun", "Gentle young female herbalist physician in soft jade-green Hanfu robe carrying a small woven medicine satchel"),
    "lu_weng": ("qingyun", "Kind elderly boatman with white beard, woven conical bamboo hat slung on back, earthy brown linen vest and rolled trousers"),
    "a_zhu": ("qingyun", "Energetic young ferry runner boy in olive-green short martial vest, headband, wrapped cloth boots, spiky dark brown hair"),
    "liu_shan": ("qingyun", "Sharp-eyed male traveling painter-merchant in plum-brown cloak with brass belt clasp and rolled scroll at waist"),
    "aelin": ("mistbrook", "Young female frontier herbalist adventurer in emerald hooded cloak, leather satchel, braided auburn hair and laced boots"),
    "maeve": ("mistbrook", "Warm female fantasy tavern innkeeper in burgundy bodice, cream apron, chestnut tied hair and wooden mug belt"),
    "orik": ("mistbrook", "Sturdy male village blacksmith with short beard, heavy brown leather smithing apron over charcoal tunic and steel bracers"),
    "clara": ("mistbrook", "Bright young female village scholar in navy waistcoat, cream blouse, round spectacles and leather book strap"),
    "bram": ("mistbrook", "Cheerful male frontier farmer in straw-gold tunic, olive vest, rolled sleeves and sturdy mud boots"),
    "finn": ("mistbrook", "Agile young male scout ranger in forest-green jerkin, hooded scarf, leather quiver and nimble boots"),
    "raven": ("mistbrook", "Mysterious male traveling relic broker in dark charcoal-violet longcoat, silver collar pin and hooded cloak"),
}

OCTOPATH_PIXEL_STYLE = (
    "Authentic 32-bit HD-2D pixel art RPG character spritesheet in Octopath Traveler / Triangle Strategy style, "
    "2.7 head-to-body proportion (slender readable torso and legs, expressive pixel eyes, clear layered costume silhouette), "
    "crisp 1-pixel dark ink outline, clean cel pixel shading with distinct color clusters, ZERO painterly blur, "
    "ZERO anti-aliasing haze, ZERO text, ZERO grid lines, ZERO floor shadows."
)


def pixelize_octopath_sheet(sheet_png: bytes, pixel_scale: int = 4) -> bytes:
    """Snap a 1024x1024 (6x5, 170x204) aligned sheet onto a crisp 32-bit HD-2D pixel grid."""
    im = Image.open(io.BytesIO(sheet_png)).convert("RGBA")
    out = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    cell_w, cell_h = 170, 204
    pix_w = max(24, cell_w // pixel_scale)  # 42px wide sprite grid
    pix_h = max(30, cell_h // pixel_scale)  # 51px tall sprite grid

    for row in range(4):
        cols = 3 if row == 3 else 6
        for col in range(cols):
            x0, y0 = col * cell_w, row * cell_h
            cell = im.crop((x0, y0, x0 + cell_w, y0 + cell_h))
            if cell.getbbox() is None:
                continue
            small = cell.resize((pix_w, pix_h), Image.Resampling.BOX)
            # Crisp alpha cutoff removes fuzzy anti-aliased fringes while preserving 1px outlines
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
            ox = x0 + (cell_w - crisp.width) // 2
            oy = y0 + (cell_h - crisp.height)
            out.alpha_composite(crisp, (ox, oy))

    # Guarantee Row 3 Col 1 (idle-up) is truly a back-facing pose by copying the cleanest neutral frame from Row 2 (walk-up)
    # whenever the model accidentally drew a front-facing duplicate in Row 3 Col 1.
    idle_up = out.crop((1 * cell_w, 3 * cell_h, 2 * cell_w, 4 * cell_h))
    idle_down = out.crop((0, 3 * cell_h, cell_w, 4 * cell_h))
    walk_up_mid = out.crop((1 * cell_w, 2 * cell_h, 2 * cell_w, 3 * cell_h))
    # Compare upper-half similarity to idle-down vs walk-up
    diff_down = 0
    diff_up = 0
    id_px = idle_up.load()
    dn_px = idle_down.load()
    up_px = walk_up_mid.load()
    assert id_px is not None and dn_px is not None and up_px is not None
    for yy in range(16, cell_h // 2, 4):
        for xx in range(24, cell_w - 24, 4):
            r, g, b, a = id_px[xx, yy]
            r1, g1, b1, a1 = dn_px[xx, yy]
            r2, g2, b2, a2 = up_px[xx, yy]
            diff_down += abs(r - r1) + abs(g - g1) + abs(b - b1) + abs(a - a1)
            diff_up += abs(r - r2) + abs(g - g2) + abs(b - b2) + abs(a - a2)
    if diff_down < diff_up and walk_up_mid.getbbox() is not None:
        out.paste((0, 0, 0, 0), (1 * cell_w, 3 * cell_h, 2 * cell_w, 4 * cell_h))
        out.alpha_composite(walk_up_mid, (1 * cell_w, 3 * cell_h))

    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def resolve_ark_key() -> str:
    load_project_env(ROOT / ".env")
    for env_name in ("ARK_API_KEY", "VOLCES_API_KEY", "SEEDREAM_API_KEY"):
        val = str(os.environ.get(env_name) or "").strip()
        if val:
            return val
    cfg_path = ROOT / "data" / "config.json"
    sec_path = ROOT / "data" / "secrets.json"
    if cfg_path.is_file():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        secs = json.loads(sec_path.read_text(encoding="utf-8")) if sec_path.is_file() else {}
        for p in cfg.get("ai_providers") or []:
            if isinstance(p, dict) and (
                "volces.com" in str(p.get("base_url") or "").lower()
                or "seedream" in str(p.get("name") or "").lower()
            ):
                pid = str(p.get("id") or "")
                key = str(secs.get(f"ai_provider_key_{pid}") or cfg.get(f"ai_provider_key_{pid}") or "").strip()
                if key:
                    return key
    return ""


async def call_seedream(
    session: aiohttp.ClientSession,
    *,
    api_key: str,
    model: str,
    prompt: str,
    transparent: bool,
    size: str = "2K",
    reference_bytes: bytes | None = None,
) -> bytes:
    payload: dict[str, object] = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "response_format": "url",
        "output_format": "png",
        "stream": False,
        "watermark": False,
    }
    if transparent:
        payload["background"] = "transparent"
    if reference_bytes:
        b64 = base64.b64encode(reference_bytes).decode("ascii")
        payload["image"] = f"data:image/png;base64,{b64}"

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    async with session.post(DEFAULT_ENDPOINT, json=payload, headers=headers) as resp:
        text = await resp.text()
        if resp.status >= 400:
            raise RuntimeError(f"Seedream HTTP {resp.status}: {text[:400]}")
        data = json.loads(text)
    item = (data.get("data") or [{}])[0]
    if item.get("b64_json"):
        return base64.b64decode(item["b64_json"])
    url = str(item.get("url") or "")
    if not url:
        raise RuntimeError(f"Missing url/b64_json in Seedream response: {text[:300]}")
    async with session.get(url) as img_resp:
        if img_resp.status >= 400:
            raise RuntimeError(f"Image download HTTP {img_resp.status}")
        return await img_resp.read()


def save_both(rel_path: str, raw_png: bytes) -> Path:
    pub_target = PUBLIC_ROOT / rel_path
    pub_target.parent.mkdir(parents=True, exist_ok=True)
    pub_target.write_bytes(raw_png)
    if STATIC_ROOT.parent.exists():
        st_target = STATIC_ROOT / rel_path
        st_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pub_target, st_target)
    return pub_target


async def run_batch(groups: set[str], char_filter: set[str], model: str, force: bool) -> int:
    api_key = resolve_ark_key()
    if not api_key:
        print("[ERROR] No ARK_API_KEY found in .env / environment / data/secrets.json.", file=sys.stderr)
        print("        Add ARK_API_KEY=<your_volcengine_key> to .env and re-run.", file=sys.stderr)
        return 2

    timeout = aiohttp.ClientTimeout(total=180)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        if "all" in groups or "props" in groups:
            for name, prompt in PROP_JOBS.items():
                rel = f"props/{name}.png"
                if not force and (PUBLIC_ROOT / rel).is_file():
                    print(f"[SKIP] {rel} already exists")
                    continue
                print(f"[GEN] {rel} ...")
                raw = await call_seedream(session, api_key=api_key, model=model, prompt=prompt, transparent=True)
                clean = process_single_prop_greenscreen(raw, max_side=512)
                save_both(rel, clean)
                print(f"[OK]  {rel} ({len(clean)//1024}KB)")

        if "all" in groups or "foliage" in groups:
            for name, prompt in FOLIAGE_JOBS.items():
                rel = f"modular/foliage/{name}.png"
                if not force and (PUBLIC_ROOT / rel).is_file():
                    print(f"[SKIP] {rel} already exists")
                    continue
                print(f"[GEN] {rel} ...")
                raw = await call_seedream(session, api_key=api_key, model=model, prompt=prompt, transparent=True)
                clean = process_single_prop_greenscreen(raw, max_side=768)
                save_both(rel, clean)
                print(f"[OK]  {rel} ({len(clean)//1024}KB)")

        if "all" in groups or "buildings" in groups:
            for name, prompt in BUILDING_JOBS.items():
                rel = f"modular/buildings/{name}.png"
                if not force and (PUBLIC_ROOT / rel).is_file():
                    print(f"[SKIP] {rel} already exists")
                    continue
                print(f"[GEN] {rel} ...")
                raw = await call_seedream(session, api_key=api_key, model=model, prompt=prompt, transparent=True)
                clean = process_single_prop_greenscreen(raw, max_side=820)
                save_both(rel, clean)
                print(f"[OK]  {rel} ({len(clean)//1024}KB)")

        if "all" in groups or "terrain" in groups:
            for name, prompt in TERRAIN_JOBS.items():
                rel = f"modular/terrain/{name}.png"
                if not force and (PUBLIC_ROOT / rel).is_file():
                    print(f"[SKIP] {rel} already exists")
                    continue
                print(f"[GEN] {rel} ...")
                raw = await call_seedream(session, api_key=api_key, model=model, prompt=prompt, transparent=False)
                im = Image.open(io.BytesIO(raw)).convert("RGB").resize((512, 512), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                im.save(buf, format="PNG")
                save_both(rel, buf.getvalue())
                print(f"[OK]  {rel} ({len(buf.getvalue())//1024}KB)")

        if "all" in groups or "sprites" in groups:
            pose_ref = (PUBLIC_ROOT / "worlds" / "templates" / "reference-21frame.png").read_bytes()
            sem = asyncio.Semaphore(4)

            async def _gen_one(cid: str, world_id: str, desc: str) -> None:
                rel_sheet = f"worlds/{world_id}/characters/{cid}/spritesheet.png"
                rel_port = f"worlds/{world_id}/characters/{cid}/portrait.png"
                prompt = (
                    "21-frame RPG character spritesheet strictly matching the exact 6x5 pose grid and facing directions "
                    "in the reference image (Row 1: 6 walk-left frames; Row 2: 6 walk-down frames; Row 3: 6 walk-up frames; "
                    "Row 4: 3 standing idle frames facing down, up, left; Row 5: completely empty). "
                    f"Character: {desc}. Keep identical head-to-body ratio (2.7 heads tall), consistent outfit colors and details across all 21 frames. "
                    f"Completely transparent background. {OCTOPATH_PIXEL_STYLE}"
                )
                async with sem:
                    print(f"[GEN] HD-2D Octopath pixel 21-frame sprite {rel_sheet} ...", flush=True)
                    raw = await call_seedream(
                        session,
                        api_key=api_key,
                        model=model,
                        prompt=prompt,
                        transparent=True,
                        reference_bytes=pose_ref,
                    )
                    sheet_png, portrait_png = process_21frame_greenscreen(raw)
                    pixel_sheet_png = pixelize_octopath_sheet(sheet_png, pixel_scale=4)
                    save_both(rel_sheet, pixel_sheet_png)
                    if not (PUBLIC_ROOT / rel_port).is_file():
                        save_both(rel_port, portrait_png)
                    print(f"[OK]  {rel_sheet} ({len(pixel_sheet_png)//1024}KB)", flush=True)

            tasks = [
                _gen_one(cid, world_id, desc)
                for cid, (world_id, desc) in CHARACTER_REFRESH_SPECS.items()
                if not char_filter or cid in char_filter
            ]
            await asyncio.gather(*tasks)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Batch-generate DiceFrame Worlds assets with Seedream 5.5")
    parser.add_argument("--only", default="props,terrain,buildings,foliage", help="Comma list: props,terrain,buildings,foliage,sprites,all")
    parser.add_argument("--chars", default="", help="Optional comma list of character IDs to regenerate")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    groups = {g.strip().lower() for g in args.only.split(",") if g.strip()}
    char_filter = {c.strip() for c in args.chars.split(",") if c.strip()}
    return asyncio.run(run_batch(groups, char_filter, args.model, args.force))


if __name__ == "__main__":
    raise SystemExit(main())
