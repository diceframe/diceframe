"""Tests for standing portrait matting, imagegen purpose, and generation service."""

from __future__ import annotations

import base64
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image, ImageDraw

from src.imagegen.contracts import IMAGE_PURPOSES, ImageGenerationRequest, ImageReference
from src.imagegen.providers import ProviderImage
from src.imagegen.service import ImageGenerationError, ImageGenerationService
from src.webui.routes.avatars import register_avatars
from src.webui.services.portrait_matting import (
    has_meaningful_transparency,
    mat_portrait_bytes,
    remove_connected_edge_background,
)
from src.webui.services.standing_portraits import StandingPortraitService


def _encode_image(image: Image.Image, fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    image.save(buf, format=fmt)
    return buf.getvalue()


def _subject_on_bg(bg_rgb: tuple[int, int, int], size: tuple[int, int] = (200, 300)) -> Image.Image:
    """Opaque character block with an isolated interior white patch."""
    img = Image.new("RGB", size, bg_rgb)
    draw = ImageDraw.Draw(img)
    draw.rectangle((60, 50, 140, 260), fill=(40, 60, 130))
    # Interior white patch disconnected from edges (e.g. collar/shirt) must remain opaque.
    draw.rectangle((85, 110, 115, 150), fill=(255, 255, 255))
    return img


def test_native_transparent_image_passes_through_untouched():
    img = Image.new("RGBA", (180, 260), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle((50, 40, 130, 220), fill=(200, 100, 80, 255))
    assert has_meaningful_transparency(img) is True

    raw = _encode_image(img, "PNG")
    out_bytes, matted = mat_portrait_bytes(raw, tolerance=42, feather=2, output_format="WEBP")
    assert matted is False
    with Image.open(io.BytesIO(out_bytes)) as result:
        assert result.mode == "RGBA"
        assert result.getpixel((5, 5))[3] == 0
        assert result.getpixel((90, 120))[3] > 240


def test_white_background_connected_edge_removal_and_feather():
    src = _subject_on_bg((255, 255, 255))
    assert has_meaningful_transparency(src) is False
    raw = _encode_image(src, "PNG")

    out_bytes, matted = mat_portrait_bytes(raw, tolerance=42, feather=2, output_format="PNG")
    assert matted is True
    with Image.open(io.BytesIO(out_bytes)) as result:
        assert result.mode == "RGBA"
        # Corners and exterior edges must be fully transparent.
        assert result.getpixel((0, 0))[3] == 0
        assert result.getpixel((10, 150))[3] == 0
        # Interior subject and disconnected white collar must stay opaque.
        assert result.getpixel((100, 80))[3] == 255
        assert result.getpixel((100, 130))[3] == 255

    # Also verify standalone helper returns WebP bytes with alpha.
    webp_bytes = remove_connected_edge_background(raw, tolerance=42, feather=2)
    with Image.open(io.BytesIO(webp_bytes)) as result:
        assert result.format == "WEBP"
        assert result.mode == "RGBA"
        assert result.getpixel((2, 2))[3] == 0
        assert result.getpixel((100, 130))[3] == 255


def test_green_screen_background_removal():
    src = _subject_on_bg((0, 255, 0))
    raw = _encode_image(src, "PNG")
    # Add a thin feathered transition strip along the edge to confirm partial alpha.
    out_bytes = remove_connected_edge_background(raw, tolerance=42, feather=2, output_format="PNG")
    with Image.open(io.BytesIO(out_bytes)) as result:
        assert result.mode == "RGBA"
        assert result.getpixel((0, 0))[3] == 0
        assert result.getpixel((199, 299))[3] == 0
        assert result.getpixel((100, 80))[3] == 255
        assert result.getpixel((100, 130))[3] == 255


def test_standing_portrait_purpose_is_registered():
    assert "standing_portrait" in IMAGE_PURPOSES


@pytest.mark.asyncio
async def test_imagegen_service_standing_portrait_size_transparent_and_reference(tmp_path: Path, monkeypatch):
    calls: list[dict] = []

    class FakeProvider:
        provider_id = "openai-compatible"
        supports_reference_images = True
        prompt_char_limit = 12_000

        async def generate(self, prompt: str, *, size: str, quality: str = "", reference_images=(), transparent: bool = False):
            calls.append({
                "prompt": prompt,
                "size": size,
                "quality": quality,
                "refs": len(reference_images),
                "transparent": transparent,
            })
            img = Image.new("RGBA", (200, 300), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rectangle((60, 40, 140, 260), fill=(90, 120, 200, 255))
            return ProviderImage(body=_encode_image(img, "PNG"), content_type="image/png", revised_prompt="ok")

    svc = ImageGenerationService(
        {
            "imagegen_enabled": True,
            "imagegen_provider": "openai-compatible",
            "imagegen_base_url": "https://example.invalid/v1",
            "imagegen_api_key": "k",
            "imagegen_model": "gpt-image-1",
            "imagegen_portrait_size": "1024x1536",
        },
        tmp_path / "assets",
    )
    monkeypatch.setattr(svc, "_provider", lambda: FakeProvider())

    ref = ImageReference(character_id="subject", content=_encode_image(_subject_on_bg((255, 255, 255)), "PNG"), content_type="image/png", file_name="ref.png")
    res = await svc.generate(
        ImageGenerationRequest(
            prompt="Silver-haired librarian smiling softly",
            purpose="standing_portrait",
            reference_images=(ref,),
        )
    )
    assert res.purpose == "standing_portrait"
    assert calls[0]["size"] == "1024x1536"
    assert calls[0]["transparent"] is True
    assert calls[0]["refs"] == 1
    assert "solid uniform background" in calls[0]["prompt"]

    stored = svc.assets.file(res.asset_id)
    assert stored is not None
    with Image.open(stored) as out:
        assert out.mode == "RGBA"
        assert out.getpixel((5, 5))[3] == 0
        assert out.getpixel((100, 120))[3] > 240

    # Existing restriction for non-scene, non-portrait purposes must remain intact.
    with pytest.raises(ImageGenerationError):
        await svc.generate(
            ImageGenerationRequest(
                prompt="A dungeon map",
                purpose="map",
                reference_images=(ref,),
            )
        )


@pytest.mark.asyncio
async def test_standing_portrait_service_generate_and_preview(tmp_path: Path, monkeypatch):
    captured_refs: list[int] = []

    class FakeProvider:
        provider_id = "openai-compatible"
        supports_reference_images = True
        prompt_char_limit = 12_000

        async def generate(self, prompt: str, *, size: str, quality: str = "", reference_images=(), transparent: bool = False):
            captured_refs.append(len(reference_images))
            # Return an opaque white-backdrop image so matting executes.
            return ProviderImage(body=_encode_image(_subject_on_bg((255, 255, 255)), "PNG"), content_type="image/png")

    imagegen = ImageGenerationService(
        {
            "imagegen_enabled": True,
            "imagegen_provider": "openai-compatible",
            "imagegen_base_url": "https://example.invalid/v1",
            "imagegen_api_key": "k",
            "imagegen_model": "gpt-image-1",
        },
        tmp_path / "img_assets",
    )
    monkeypatch.setattr(imagegen, "_provider", lambda: FakeProvider())

    portraits_dir = tmp_path / "portraits"
    service = StandingPortraitService(portraits_dir, imagegen=imagegen)

    # First generate and persist base portrait.
    base = await service.generate(prompt="Heroine in summer sailor dress", tolerance=42, feather=2)
    assert base["ok"] is True
    assert base["matted"] is True
    base_id = base["standing_portrait"]["asset_id"]
    stored = service.file(base_id)
    assert stored is not None
    with Image.open(stored) as out:
        assert out.mode == "RGBA"
        assert out.getpixel((0, 0))[3] == 0
        assert out.getpixel((100, 130))[3] == 255

    # Then generate an expression variant referencing the base portrait in preview_only mode.
    preview = await service.generate(
        prompt="Same heroine blushing",
        reference_asset_id=base_id,
        emotion="shy",
        preview_only=True,
    )
    assert preview["ok"] is True
    assert preview["matted"] is True
    assert preview["preview_data_url"].startswith("data:image/webp;base64,")
    assert captured_refs == [0, 1]
    raw_b64 = preview["preview_data_url"].split(",", 1)[1]
    assert len(base64.b64decode(raw_b64)) > 0


@pytest.mark.asyncio
async def test_standing_portrait_generate_route_unwired_and_wired():
    app_unwired = web.Application()
    app_unwired["api"] = SimpleNamespace()
    register_avatars(app_unwired)

    async with TestClient(TestServer(app_unwired)) as client:
        resp = await client.post("/api/standing-portraits/generate", json={"prompt": "test"})
        assert resp.status == 503

    called: list[dict] = []

    async def fake_generate(**kwargs):
        called.append(kwargs)
        return {"ok": True, "standing_portrait": {"kind": "upload", "asset_id": "a" * 64}, "matted": True}

    app_wired = web.Application()
    app_wired["api"] = SimpleNamespace(generate_standing_portrait=fake_generate)
    register_avatars(app_wired)

    async with TestClient(TestServer(app_wired)) as client:
        resp = await client.post(
            "/api/standing-portraits/generate",
            json={"prompt": "Smiling mage", "emotion": "happy", "tolerance": 30, "feather": 1},
        )
        assert resp.status == 200
        body = await resp.json()
        assert body["ok"] is True
        assert called[0]["prompt"] == "Smiling mage"
        assert called[0]["emotion"] == "happy"
        assert called[0]["tolerance"] == 30
        assert called[0]["feather"] == 1
