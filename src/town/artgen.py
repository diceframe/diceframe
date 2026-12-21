"""Canonical ImageGen bridge for DiceFrame Worlds (/town).

Strictly resolves image generation credentials through DiceFrame's canonical
ai_providers + imagegen_provider_ref + ai_provider_key_<id> contract (zero legacy fallbacks).

Supports transparent PNG generation (ideal for Doubao-Seedream-5.5 and gpt-image-1):
- portrait: 256x256 cropped RPG avatar portrait (zero-friction Token Sprite ready)
- sprite21: 6x5 21-frame 4-direction character sheet guided by reference-21frame.png
- prop: isolated transparent PNG hand-painted world prop (campfire, bench, stall, noticeboard, lantern_post)
- building: isolated transparent PNG top-down RPG building overlay
- map: 2K hand-painted top-down town map ready for Auto-Walkable road extraction

Zero runtime CJK literals: all UI copy lives in frontend copy.ts.
"""

from __future__ import annotations

import io
from pathlib import Path
import secrets
from typing import Any

from PIL import Image

from src.ai_providers import provider_secret_key, resolve_provider
from src.imagegen.contracts import ImageReference
from src.imagegen.providers import ImageProviderError, create_image_provider
from .chromakey import process_21frame_greenscreen, process_square_portrait, snap_octopath_pixel_sheet

VALID_ART_KINDS = frozenset({"portrait", "sprite21", "prop", "building", "map"})

OCTOPATH_PIXEL_STYLE = (
    "Authentic 32-bit HD-2D pixel art RPG character spritesheet in Octopath Traveler / Triangle Strategy style, "
    "2.7 head-to-body proportion (slender readable torso and legs, expressive pixel eyes, clear layered costume silhouette), "
    "crisp 1-pixel dark ink outline, clean cel pixel shading with distinct color clusters, ZERO painterly blur, "
    "ZERO anti-aliasing haze, ZERO text, ZERO grid lines, ZERO floor shadows."
)

_PROP_PROMPTS: dict[str, str] = {
    "bench": "Hand-painted 2D top-down RPG wooden park bench with carved timber grain, warm ink outlines, cozy indie game prop, centered, completely transparent background, no ground patch, no text.",
    "campfire": "Hand-painted 2D top-down RPG stone-ringed wood campfire with warm glowing orange flames and embers, warm ink outlines, cozy indie game prop, centered, completely transparent background, no floor slab, no text.",
    "stall": "Hand-painted 2D top-down RPG wooden market merchant stall with striped crimson and cream cloth awning and baskets, warm ink outlines, centered, completely transparent background, no floor tile, no text.",
    "noticeboard": "Hand-painted 2D top-down RPG wooden town square notice board with parchment flyers pinned on it and timber roof cap, warm ink outlines, centered, completely transparent background, no ground patch, no text.",
    "lantern_post": "Hand-painted 2D top-down RPG wrought-iron street lantern post with warm glowing amber paper lantern, warm ink outlines, centered, completely transparent background, no floor shadow box, no text.",
}


def _find_pose_reference() -> bytes | None:
    root = Path(__file__).resolve().parents[2]
    for candidate in (
        root / "static-shared" / "town-assets" / "worlds" / "templates" / "reference-21frame.png",
        root / "frontend-v2" / "public" / "town-assets" / "worlds" / "templates" / "reference-21frame.png",
        root / "static-v2" / "town-assets" / "worlds" / "templates" / "reference-21frame.png",
    ):
        if candidate.is_file():
            return candidate.read_bytes()
    return None


def _ensure_png_bytes(raw: bytes) -> bytes:
    im = Image.open(io.BytesIO(raw)).convert("RGBA")
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def resolve_town_image_provider(config_state: dict[str, Any]) -> tuple[Any | None, str]:
    """Resolve canonical imagegen provider strictly via ai_providers + imagegen_provider_ref."""
    img_ref = str(config_state.get("imagegen_provider_ref") or "").strip()
    img_model = str(config_state.get("imagegen_model") or "").strip()
    if not img_ref or not img_model:
        return None, "imagegen_not_configured"
    if not bool(config_state.get("imagegen_enabled", False)):
        return None, "imagegen_disabled"
    provider_cfg = resolve_provider(config_state, img_ref)
    if not provider_cfg or not str(provider_cfg.get("base_url") or "").strip():
        return None, "imagegen_provider_missing"
    api_key = str(config_state.get(provider_secret_key(img_ref)) or "").strip()
    base_url = str(provider_cfg.get("base_url") or "").strip()
    proxy_url = str(config_state.get("proxy_url") or "").strip() if config_state.get("proxy_enabled") else ""
    provider = create_image_provider(
        base_url=base_url,
        api_key=api_key,
        model=img_model,
        timeout_seconds=120.0,
        proxy_url=proxy_url,
        provider_id="minimax" if "minimax" in base_url.lower() else "openai-compatible",
    )
    return provider, img_model


def build_town_art_prompt(
    *,
    kind: str,
    prompt: str = "",
    style_hint: str = "",
    prop_kind: str = "",
    extra_instructions: str = "",
) -> str:
    """Compose the exact image-generation prompt for a given town asset kind."""
    clean_kind = str(kind or "portrait").strip().lower()
    user_desc = str(prompt or "").strip()[:500]
    extra = str(extra_instructions or "").strip()[:320]
    subject_parts = [p for p in (user_desc, extra) if p]
    combined_subject = "; ".join(subject_parts)
    style = str(style_hint or "hand-painted watercolor tabletop RPG illustration, warm ink lineart").strip()[:220]

    if clean_kind == "portrait":
        return (
            f"Square RPG character bust portrait, {style}. Subject: {combined_subject or 'friendly fantasy town traveler'}. "
            "Centered face and shoulders, rich painterly lighting, clean warm parchment backdrop, no text or frames."
        )
    if clean_kind == "sprite21":
        extra_clause = f" Additional appearance requirements: {extra}." if extra else ""
        return (
            "21-frame RPG character spritesheet strictly matching the exact 6x5 pose grid and facing directions "
            "in the reference image (Row 1: 6 walk-left frames; Row 2: 6 walk-down frames; Row 3: 6 walk-up frames; "
            "Row 4: 3 standing idle frames facing down, up, left; Row 5: completely empty). "
            f"Character: {user_desc or 'adventurer in traveler cloak'}.{extra_clause} "
            "Keep identical head-to-body ratio (2.7 heads tall), consistent outfit colors and details across all 21 frames. "
            f"Completely transparent background. {OCTOPATH_PIXEL_STYLE}"
        )
    if clean_kind == "prop":
        base_prop = _PROP_PROMPTS.get(str(prop_kind or "").strip().lower(), "")
        return (
            f"{base_prop} {combined_subject}. Style: {style}. "
            "Isolated single 2D game prop on completely transparent background, no text, no watermark."
        ).strip()
    if clean_kind == "building":
        return (
            f"Isolated single hand-painted 2D top-down 3/4 view RPG village building: {combined_subject or 'cozy timber tavern with warm lanterns'}. "
            f"Style: {style}. Completely transparent background, clean roof and doorway silhouette, no surrounding terrain slab, no text."
        )
    return (
        f"Full-bleed 2D top-down 3/4 view hand-painted RPG village overworld map (16:9 widescreen): "
        f"{combined_subject or 'riverside fantasy town with stone arched bridge, central plaza, teahouse, smithy, cottages and clear walkable cobbled streets'}. "
        f"Style: {style}. Crisp readable paths, zero UI overlays, zero characters, zero text labels."
    )


async def generate_town_art(
    config_state: dict[str, Any],
    data_dir: Path,
    *,
    kind: str,
    prompt: str = "",
    style_hint: str = "",
    prop_kind: str = "",
    extra_instructions: str = "",
) -> dict[str, Any]:
    """Generate transparent props, portraits, 21-frame sheets, buildings, or 2K maps via configured ImageGen."""
    clean_kind = str(kind or "portrait").strip().lower()
    if clean_kind not in VALID_ART_KINDS:
        return {"ok": False, "code": "invalid_art_kind"}

    provider, model_or_err = resolve_town_image_provider(config_state)
    if provider is None:
        return {"ok": False, "code": model_or_err}

    refs: list[ImageReference] = []
    transparent = clean_kind in {"sprite21", "prop", "building"}
    full_prompt = build_town_art_prompt(
        kind=clean_kind,
        prompt=prompt,
        style_hint=style_hint,
        prop_kind=prop_kind,
        extra_instructions=extra_instructions,
    )
    is_seedream = "seedream" in model_or_err.lower()
    if clean_kind == "sprite21":
        ref_bytes = _find_pose_reference()
        if ref_bytes:
            refs.append(ImageReference(content=ref_bytes, content_type="image/png", file_name="reference-21frame.png"))
        size = "2K" if is_seedream else "1024x1024"
    elif clean_kind == "map":
        size = "2K" if is_seedream else "1536x1024"
    else:
        size = "2K" if is_seedream else "1024x1024"

    try:
        img = await provider.generate(
            full_prompt,
            size=size,
            reference_images=refs,
            transparent=transparent,
        )
    except ImageProviderError as exc:
        return {"ok": False, "code": "imagegen_failed", "detail": str(exc)[:240]}
    except Exception as exc:
        return {"ok": False, "code": "imagegen_failed", "detail": str(exc)[:240]}

    raw = img.body
    if clean_kind == "portrait":
        portrait_png = process_square_portrait(raw, size=256)
        pid = f"cp-{secrets.token_hex(6)}"
        out_dir = Path(data_dir) / "towns" / "custom_portraits"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{pid}.png").write_bytes(portrait_png)
        return {
            "ok": True,
            "kind": clean_kind,
            "model": model_or_err,
            "portraitUrl": f"/api/town/custom-portraits/{pid}.png",
            "assetUrl": f"/api/town/custom-portraits/{pid}.png",
        }

    if clean_kind == "sprite21":
        sheet_png, portrait_png = process_21frame_greenscreen(raw)
        pixel_sheet_png = snap_octopath_pixel_sheet(sheet_png, pixel_scale=4)
        sprite_id = f"cs-{secrets.token_hex(6)}"
        out_dir = Path(data_dir) / "towns" / "custom_sprites" / sprite_id
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "spritesheet.png").write_bytes(pixel_sheet_png)
        (out_dir / "portrait.png").write_bytes(portrait_png)
        return {
            "ok": True,
            "kind": clean_kind,
            "model": model_or_err,
            "spriteId": sprite_id,
            "spriteSheetUrl": f"/api/town/custom-sprites/{sprite_id}/spritesheet.png",
            "portraitUrl": f"/api/town/custom-sprites/{sprite_id}/portrait.png",
        }

    png_bytes = _ensure_png_bytes(raw)
    asset_id = f"{clean_kind}-{secrets.token_hex(6)}"
    out_dir = Path(data_dir) / "towns" / "custom_assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{asset_id}.png").write_bytes(png_bytes)
    url = f"/api/town/custom-assets/{asset_id}.png"
    return {
        "ok": True,
        "kind": clean_kind,
        "model": model_or_err,
        "assetUrl": url,
    }
