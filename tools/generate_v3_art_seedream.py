"""Batch Art Generator for DiceFrame V3 background presets using Volcengine Doubao-Seedream-5.5.

Reads credentials securely from (in order):
1. Environment / `.env`: ARK_API_KEY (or VOLCES_API_KEY / SEEDREAM_API_KEY)
2. DiceFrame local `data/config.json` + `data/secrets.json` Volcengine provider entry

Outputs 16:9 WebP presets + thumbnails into `static-shared/ui/presets/seedream/`.

Usage:
  python tools/generate_v3_art_seedream.py
  python tools/generate_v3_art_seedream.py --only login,scene-dnd5e --force
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
from pathlib import Path
import sys

import aiohttp
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.runtime_env import load_project_env

OUT_ROOT = ROOT / "static-shared" / "ui" / "presets" / "seedream"
THUMB_ROOT = OUT_ROOT / "thumbs"
DEFAULT_ENDPOINT = "https://ark.cn-beijing.volces.com/api/v3/images/generations"
DEFAULT_MODEL = "doubao-seedream-5-5-261028"

STYLE_BASE = (
    "Cinematic painterly digital illustration, rich atmospheric lighting, refined color harmony, "
    "high detail, wide 16:9 landscape composition, clean focal depth suitable as an application backdrop, "
    "no text, no logos, no watermark, no user interface, no frame, no modern objects."
)

# Two Seedream variants per V3 background slot. Kept deliberately distinct in
# mood from one another and from the shipped classic art.
ART_JOBS: dict[str, dict[str, str]] = {
    "login": {
        "mist-gate": (
            "Ancient mountain citadel gate at blue-hour dawn, warm lanterns along a stone bridge, "
            "soft mist drifting between pine peaks, inviting sense of beginning a journey. "
        ),
        "star-harbor": (
            "Quiet cliffside observatory town beneath a star-filled sky, moonlit ocean bay, "
            "warm windows and winding lantern-lit stairs, serene sense of wonder. "
        ),
    },
    "atmosphere": {
        "candle-library": (
            "Vast dim arcane library with floating dust motes, candlelit wooden galleries, "
            "deep violet shadows and warm amber pools of light, mysterious calm mood. "
        ),
        "moon-forest": (
            "Moonlit ancient forest clearing with silver mist, mossy stones, faint blue fireflies, "
            "deep teal and indigo night palette, quiet mysterious atmosphere. "
        ),
    },
    "scene-dnd5e": {
        "dragon-spire": (
            "High fantasy fortress hall carved into a volcanic mountain, towering stone arches, "
            "distant dragon silhouette circling storm clouds, dramatic ember-gold and slate palette. "
        ),
        "sunken-crypt": (
            "Torch-lit ancient royal crypt beneath a ruined castle, worn stone pillars with carved reliefs, "
            "shafts of pale moonlight from a broken vault, heroic dark-fantasy adventure mood. "
        ),
    },
    "scene-freeform-fantasy": {
        "floating-isles": (
            "Enchanted valley with floating islands linked by rope bridges, glowing waterfalls, "
            "ancient giant trees and soft golden morning haze, whimsical high-fantasy scenery. "
        ),
        "fae-wood": (
            "Magical twilight forest path through enormous roots, luminous mushrooms and drifting spores, "
            "emerald and amber bioluminescence, mysterious storybook atmosphere. "
        ),
    },
    "scene-freeform-coc": {
        "fog-pier": (
            "1920s misty industrial harbor at night, solitary gas lamp on a wet wooden pier, "
            "ghostly steamship silhouette in fog, muted sepia and cold teal palette, cosmic horror intrigue. "
        ),
        "old-archive": (
            "Cramped 1920s antiquarian archive and occult study, towering bookshelves, brass desk lamp, "
            "rain streaked tall windows, scattered maps and strange artifacts, moody detective horror. "
        ),
    },
    "scene-freeform-cyberpunk": {
        "neon-alley": (
            "Rain-soaked futuristic megacity alley at night, layered holographic signage, "
            "steam vents and wet reflective pavement, electric cyan and magenta glow, gritty cyberpunk mood. "
        ),
        "sky-bridge": (
            "Vast elevated transit bridge between futuristic skyscrapers under storm clouds, "
            "neon traffic trails, towering holo-billboards, cinematic blue and orange contrast. "
        ),
    },
    "scene-freeform-wuxia": {
        "cloud-pavilion": (
            "Elegant Jiangnan mountain pavilion above a sea of clouds, ink-wash cliffs, "
            "pine branches and distant waterfalls, pale jade and warm paper-lantern tones, wuxia poetry. "
        ),
        "river-swordsman": (
            "Misty river crossing at dusk with a small wooden ferry, willow-lined stone town, "
            "distant blue mountain layers and paper lanterns, classical Chinese ink painting atmosphere. "
        ),
    },
    "scene-tavern-free": {
        "hearth-inn": (
            "Cozy medieval fantasy tavern interior with a great stone hearth, heavy timber beams, "
            "warm candlelight, wooden tables and hanging banners, welcoming adventurer gathering place. "
        ),
        "harbor-taproom": (
            "Lively wooden harbor-side taproom at dusk, open shutters showing tall ships and sunset sea, "
            "lanterns, barrels and a long polished bar, warm amber and ocean blue palette. "
        ),
    },
    "ruins": {
        "moon-temple": (
            "Moonlit ruined temple overgrown with vines on a silent cliff, broken columns and reflective pool, "
            "cold silver light with faint golden inscriptions, ancient mystery and melancholy. "
        ),
        "drowned-citadel": (
            "Half-sunken ancient stone citadel emerging from a still turquoise lake at dawn, "
            "crumbling bridges, moss and drifting fog, epic quiet solitude. "
        ),
    },
}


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
    size: str = "2K",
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


def process_background(raw: bytes) -> tuple[bytes, bytes]:
    with Image.open(io.BytesIO(raw)) as source:
        im = ImageOps.exif_transpose(source).convert("RGB")
        im = ImageOps.fit(im, (1920, 1080), Image.Resampling.LANCZOS)
        full_buf = io.BytesIO()
        im.save(full_buf, format="WEBP", quality=84, method=6)
        thumb = ImageOps.fit(im, (480, 270), Image.Resampling.LANCZOS)
        thumb_buf = io.BytesIO()
        thumb.save(thumb_buf, format="WEBP", quality=78, method=6)
        return full_buf.getvalue(), thumb_buf.getvalue()


async def generate_one(
    session: aiohttp.ClientSession,
    *,
    api_key: str,
    model: str,
    slot: str,
    variant: str,
    body: str,
    force: bool,
) -> None:
    rel = f"{slot}-{variant}.webp"
    target = OUT_ROOT / rel
    thumb_target = THUMB_ROOT / rel
    if not force and target.is_file() and thumb_target.is_file():
        print(f"[SKIP] {rel}", flush=True)
        return
    prompt = f"{body} {STYLE_BASE}"
    print(f"[GEN]  {rel} ...", flush=True)
    raw = await call_seedream(session, api_key=api_key, model=model, prompt=prompt)
    full, thumb = process_background(raw)
    target.parent.mkdir(parents=True, exist_ok=True)
    thumb_target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(full)
    thumb_target.write_bytes(thumb)
    print(f"[OK]   {rel} ({len(full) // 1024}KB / thumb {len(thumb) // 1024}KB)", flush=True)


async def run_batch(selected: set[str], model: str, force: bool, concurrency: int) -> int:
    api_key = resolve_ark_key()
    if not api_key:
        print("[ERROR] No ARK_API_KEY found in .env / environment / data/secrets.json.", file=sys.stderr)
        return 2
    jobs = [
        (slot, variant, body)
        for slot, variants in ART_JOBS.items()
        if not selected or slot in selected
        for variant, body in variants.items()
    ]
    sem = asyncio.Semaphore(max(1, min(concurrency, 4)))
    timeout = aiohttp.ClientTimeout(total=240)

    async def guarded(session: aiohttp.ClientSession, slot: str, variant: str, body: str) -> None:
        async with sem:
            last_error: Exception | None = None
            for attempt in range(1, 3):
                try:
                    await generate_one(
                        session, api_key=api_key, model=model,
                        slot=slot, variant=variant, body=body, force=force,
                    )
                    return
                except Exception as exc:  # noqa: BLE001 - CLI retries and reports
                    last_error = exc
                    print(f"[WARN] {slot}-{variant} attempt {attempt} failed: {str(exc)[:160]}", flush=True)
                    await asyncio.sleep(2 * attempt)
            if last_error is not None:
                raise last_error

    async with aiohttp.ClientSession(timeout=timeout) as session:
        results = await asyncio.gather(
            *(guarded(session, slot, variant, body) for slot, variant, body in jobs),
            return_exceptions=True,
        )
    failures = [r for r in results if isinstance(r, Exception)]
    if failures:
        for failure in failures:
            print(f"[ERROR] {failure}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Batch-generate DiceFrame V3 background presets with Seedream 5.5")
    parser.add_argument("--only", default="", help="Optional comma list of background slot IDs")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--concurrency", type=int, default=3)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    selected = {s.strip() for s in args.only.split(",") if s.strip()}
    unknown = selected - set(ART_JOBS)
    if unknown:
        print(f"[ERROR] Unknown slot(s): {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    return asyncio.run(run_batch(selected, args.model, args.force, args.concurrency))


if __name__ == "__main__":
    raise SystemExit(main())
