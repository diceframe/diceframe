"""Standing portrait upload storage and validation (GAL track P8, ADR-0010 §7).

Full-body transparent portraits for characters. Unlike avatars (which are
force-fitted to an opaque 256×256 square), standing portraits keep the
original aspect ratio and **preserve the alpha channel** — transparency is
the core property of the asset. Storage is content-addressed, mirroring
avatars/scene images.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import re
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageOps, UnidentifiedImageError
from src.imagegen.contracts import ImageGenerationRequest, ImageReference
from src.localization.messages import t
from src.webui.errors import error_payload
from src.webui.services.portrait_matting import mat_portrait_bytes

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 24_000_000
MAX_WIDTH = 2048
MAX_HEIGHT = 4096
MIN_WIDTH = 64
MIN_HEIGHT = 128
ASSET_ID_RE = re.compile(r"^[a-f0-9]{64}$")


def _normalized_standing_portrait(raw: bytes) -> bytes:
    """Validate and re-encode one upload, preserving the alpha channel."""

    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in {"PNG", "WEBP"}:
                raise ValueError(t("webui.services.standing_portraits.unsupported_format"))
            width, height = source.size
            if width < MIN_WIDTH or height < MIN_HEIGHT:
                raise ValueError(t("webui.services.standing_portraits.too_small", min_width=MIN_WIDTH, min_height=MIN_HEIGHT))
            if width > MAX_WIDTH or height > MAX_HEIGHT or width * height > MAX_IMAGE_PIXELS:
                raise ValueError(t("webui.services.standing_portraits.dimensions_too_large"))
            image = ImageOps.exif_transpose(source)
            # 透明是立绘的核心属性：保留 alpha（RGBA），不做方形裁切或缩放。
            image = image.convert("RGBA")
            output = io.BytesIO()
            image.save(output, format="WEBP", quality=90, method=6)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(t("webui.services.standing_portraits.unreadable")) from exc
    payload = output.getvalue()
    if len(payload) > MAX_UPLOAD_BYTES:
        raise ValueError(t("webui.services.standing_portraits.encoded_too_large"))
    return payload


def save_standing_portrait_upload(
    portraits_dir: Path | None, file_data: str, file_name: str = "",
) -> dict[str, Any]:
    if not isinstance(file_data, str) or not isinstance(file_name, str):
        return {"ok": False, "error": t("webui.services.standing_portraits.file_data_invalid"), "error_code": "standing_portraits_file_data_invalid"}
    if not file_data:
        return {"ok": False, "error": t("webui.services.standing_portraits.file_missing"), "error_code": "standing_portraits_file_missing"}
    if len(file_data) > (MAX_UPLOAD_BYTES * 4 // 3) + 32:
        return {"ok": False, "error": t("webui.services.standing_portraits.file_too_large"), "error_code": "standing_portraits_file_too_large"}
    try:
        raw = base64.b64decode(file_data, validate=True)
    except (TypeError, ValueError, binascii.Error):
        return {"ok": False, "error": t("webui.services.standing_portraits.file_data_invalid"), "error_code": "standing_portraits_file_data_invalid"}
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        return {"ok": False, "error": t("webui.services.standing_portraits.file_too_large"), "error_code": "standing_portraits_file_too_large"}
    try:
        payload = _normalized_standing_portrait(raw)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "error_code": "standing_portrait_failed"}

    asset_id = hashlib.sha256(payload).hexdigest()
    if portraits_dir is not None:
        path = portraits_dir / f"{asset_id}.webp"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            tmp_path = path.with_suffix(".webp.tmp")
            tmp_path.write_bytes(payload)
            tmp_path.replace(path)
    return {
        "ok": True,
        "standing_portrait": {"kind": "upload", "asset_id": asset_id},
        "file_name": Path(file_name).name,
    }


def standing_portrait_file(portraits_dir: Path, asset_id: str) -> Path | None:
    if not ASSET_ID_RE.fullmatch(str(asset_id or "")):
        return None
    path = portraits_dir / f"{asset_id}.webp"
    return path if path.is_file() else None


def validate_standing_portrait_ref(
    reference: Any, file_lookup: Callable[[str], Path | None],
) -> dict[str, str] | None:
    """Validate a ``{"kind": "upload", "asset_id"}`` reference, fail closed.

    ``file_lookup(asset_id)`` must return the stored file (avatars use the
    same boundary check); a missing asset rejects the reference.
    """

    if reference is None or reference == {}:
        return None
    if not isinstance(reference, dict):
        raise ValueError(t("webui.services.standing_portraits.data_invalid"))
    kind = str(reference.get("kind") or "")
    if kind != "upload":
        raise ValueError(t("webui.services.standing_portraits.type_invalid"))
    asset_id = str(reference.get("asset_id") or "")
    if not asset_id or file_lookup(asset_id) is None:
        raise ValueError(t("webui.services.standing_portraits.uploaded_missing"))
    return {"kind": "upload", "asset_id": asset_id}


def has_custom_avatar(portrait: Any) -> bool:
    """Return True only when portrait is an explicit non-builtin avatar asset."""
    if not isinstance(portrait, dict):
        return False
    kind = str(portrait.get("kind") or "").strip().lower()
    if kind in {"upload", "generated"}:
        return bool(str(portrait.get("asset_id") or "").strip())
    if kind == "plugin":
        return bool(str(portrait.get("plugin_id") or "").strip() and str(portrait.get("path") or "").strip())
    return False


def derive_avatar_from_standing_portrait(
    standing_path: Path | None,
    save_avatar_upload: Callable[[str, str], dict[str, Any]] | None,
) -> dict[str, str] | None:
    """Crop a clean head-and-shoulders square avatar from a transparent standing portrait.

    Composites onto a soft dark studio backdrop so dialogue bubbles and sidebars
    display a crisp character headshot without replacing any user-uploaded avatar.
    """
    if standing_path is None or save_avatar_upload is None or not standing_path.is_file():
        return None
    try:
        with Image.open(standing_path) as source:
            rgba = ImageOps.exif_transpose(source).convert("RGBA")
            w, h = rgba.size
            if w < MIN_WIDTH or h < MIN_HEIGHT:
                return None
            bbox = rgba.getbbox()
            if bbox is None:
                left, top, right, bottom = 0, 0, w, h
            else:
                left, top, right, bottom = bbox
            bw = max(right - left, 1)
            bh = max(bottom - top, 1)
            # Frame the head/upper-bust region squarely based on character proportions.
            aspect = bh / bw
            crop_ratio = 0.40 if aspect >= 1.3 else 0.72
            side = int(round(min(max(bh * crop_ratio, 128), max(bw, 128), w, h)))
            side = max(64, min(side, w, h))
            cx = (left + right) / 2.0
            crop_left = int(round(cx - side / 2.0))
            crop_left = max(0, min(crop_left, w - side))
            headroom = int(round(side * 0.06))
            crop_top = max(0, min(top - headroom, h - side))
            head = rgba.crop((crop_left, crop_top, crop_left + side, crop_top + side))
            backdrop = Image.new("RGBA", head.size, (30, 37, 54, 255))
            composited = Image.alpha_composite(backdrop, head).convert("RGB")
            buf = io.BytesIO()
            composited.save(buf, format="PNG")
            encoded = base64.b64encode(buf.getvalue()).decode("ascii")
        saved = save_avatar_upload(encoded, "standing_headshot.png")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        return None
    portrait = saved.get("portrait") if isinstance(saved, dict) and saved.get("ok") else None
    if isinstance(portrait, dict) and portrait.get("asset_id"):
        return {"kind": "upload", "asset_id": str(portrait["asset_id"])}
    return None


def _store_portrait_payload(portraits_dir: Path, payload: bytes) -> str:
    asset_id = hashlib.sha256(payload).hexdigest()
    path = portraits_dir / f"{asset_id}.webp"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        tmp_path = path.with_suffix(".webp.tmp")
        tmp_path.write_bytes(payload)
        tmp_path.replace(path)
    return asset_id


def _load_reference_portrait(
    portraits_dir: Path,
    asset_id: str,
    extra_reference_lookups: tuple[Callable[[str], Path | None], ...] = (),
) -> ImageReference | None:
    path = standing_portrait_file(portraits_dir, asset_id)
    if path is None:
        for lookup in extra_reference_lookups:
            try:
                candidate = lookup(asset_id)
            except Exception:
                candidate = None
            if candidate is not None and candidate.is_file():
                path = candidate
                break
    if path is None:
        return None
    try:
        content = path.read_bytes()
    except OSError:
        return None
    if not content:
        return None
    suffix = path.suffix.lower()
    if suffix == ".png":
        content_type = "image/png"
        file_name = "reference.png"
    elif suffix in {".jpg", ".jpeg"}:
        content_type = "image/jpeg"
        file_name = "reference.jpg"
    else:
        content_type = "image/webp"
        file_name = "base_portrait.webp"
    return ImageReference(
        character_id="subject",
        content=content,
        content_type=content_type,
        file_name=file_name,
    )


async def generate_standing_portrait(
    portraits_dir: Path,
    imagegen: Any | None,
    *,
    prompt: str,
    owner_id: str = "",
    style: str = "",
    reference_asset_id: str = "",
    emotion: str = "",
    tolerance: int = 42,
    feather: int = 2,
    remove_bg: bool = True,
    preview_only: bool = False,
    extra_reference_lookups: tuple[Callable[[str], Path | None], ...] = (),
) -> dict[str, Any]:
    """Generate a standing portrait via imagegen, optionally with reference locking & matting."""
    if imagegen is None or not getattr(imagegen, "available", False):
        return error_payload("webui.services.standing_portraits.imagegen_unavailable")
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        return error_payload("webui.services.standing_portraits.prompt_empty")

    try:
        clamped_tolerance = max(0, min(100, int(tolerance)))
    except (TypeError, ValueError):
        clamped_tolerance = 42
    try:
        clamped_feather = max(0, min(4, int(feather)))
    except (TypeError, ValueError):
        clamped_feather = 2

    references: tuple[ImageReference, ...] = ()
    clean_ref_id = str(reference_asset_id or "").strip()
    if clean_ref_id:
        ref = _load_reference_portrait(
            portraits_dir,
            clean_ref_id,
            extra_reference_lookups=extra_reference_lookups,
        )
        if ref is None:
            return error_payload("webui.services.standing_portraits.reference_missing")
        references = (ref,)

    clean_emotion = str(emotion or "").strip().lower()
    effective_prompt = clean_prompt
    context: dict[str, Any] = {"manual": True}
    if clean_emotion:
        context["emotion"] = clean_emotion
        effective_prompt = f"{clean_prompt}\nExpression/emotion: {clean_emotion}."
    if references:
        context["avatar_reference_names"] = {"subject": "character"}
        effective_prompt = (
            f"{effective_prompt}\nKeep exact hair, face, outfit, and art style from the reference portrait."
        )

    request = ImageGenerationRequest(
        prompt=effective_prompt,
        purpose="standing_portrait",
        owner_type="standing_portrait",
        owner_id=str(owner_id or "")[:300],
        style=str(style or "").strip(),
        context=context,
        reference_images=references,
    )
    try:
        gen_result = await imagegen.generate(request)
    except Exception as exc:
        return error_payload(
            "webui.services.standing_portraits.generation_failed",
            reason=str(exc),
        )

    generated_path = imagegen.assets.file(gen_result.asset_id)
    if generated_path is None:
        return error_payload("webui.services.standing_portraits.generated_missing")
    try:
        raw_bytes = generated_path.read_bytes()
    except OSError:
        return error_payload("webui.services.standing_portraits.generated_missing")

    try:
        if remove_bg:
            payload, matted = mat_portrait_bytes(
                raw_bytes,
                tolerance=clamped_tolerance,
                feather=clamped_feather,
                output_format="WEBP",
            )
        else:
            payload = _normalized_standing_portrait(raw_bytes)
            matted = False
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        return error_payload(
            "webui.services.standing_portraits.generation_failed",
            reason=str(exc),
        )

    if len(payload) > MAX_UPLOAD_BYTES:
        return error_payload("webui.services.standing_portraits.encoded_too_large")

    if preview_only:
        encoded = base64.b64encode(payload).decode("ascii")
        return {
            "ok": True,
            "preview_data_url": f"data:image/webp;base64,{encoded}",
            "generation_id": gen_result.generation_id,
            "raw_asset_id": gen_result.asset_id,
            "matted": matted,
        }

    asset_id = _store_portrait_payload(portraits_dir, payload)
    return {
        "ok": True,
        "standing_portrait": {"kind": "upload", "asset_id": asset_id},
        "generation_id": gen_result.generation_id,
        "matted": matted,
    }


class StandingPortraitService:
    """Content-addressed standing-portrait storage rooted at one directory."""

    def __init__(
        self,
        portraits_dir: Path,
        is_referenced: Callable[[str], bool] | None = None,
        imagegen: Any | None = None,
    ) -> None:
        self._portraits_dir = portraits_dir
        self._is_referenced = is_referenced
        self._imagegen = imagegen

    async def generate(
        self,
        *,
        prompt: str,
        imagegen: Any | None = None,
        owner_id: str = "",
        style: str = "",
        reference_asset_id: str = "",
        emotion: str = "",
        tolerance: int = 42,
        feather: int = 2,
        remove_bg: bool = True,
        preview_only: bool = False,
        extra_reference_lookups: tuple[Callable[[str], Path | None], ...] = (),
    ) -> dict[str, Any]:
        return await generate_standing_portrait(
            self._portraits_dir,
            imagegen if imagegen is not None else self._imagegen,
            prompt=prompt,
            owner_id=owner_id,
            style=style,
            reference_asset_id=reference_asset_id,
            emotion=emotion,
            tolerance=tolerance,
            feather=feather,
            remove_bg=remove_bg,
            preview_only=preview_only,
            extra_reference_lookups=extra_reference_lookups,
        )

    def save_upload(self, file_data: str, file_name: str = "") -> dict[str, Any]:
        return save_standing_portrait_upload(self._portraits_dir, file_data, file_name)

    def preview_upload(self, file_data: str, file_name: str = "") -> dict[str, Any]:
        """Validate and predict the content identity without persisting."""
        return save_standing_portrait_upload(None, file_data, file_name)

    def file(self, asset_id: str) -> Path | None:
        return standing_portrait_file(self._portraits_dir, asset_id)

    def delete(self, asset_id: str) -> dict[str, Any]:
        if not ASSET_ID_RE.fullmatch(str(asset_id or "")):
            return {"ok": False, "error": t("webui.services.standing_portraits.id_invalid"), "error_code": "standing_portraits_id_invalid"}
        path = self._portraits_dir / f"{asset_id}.webp"
        if not path.is_file():
            return {"ok": False, "error": t("webui.services.standing_portraits.missing"), "error_code": "standing_portraits_missing"}
        if self._is_referenced is not None and self._is_referenced(asset_id):
            return {"ok": False, "error": t("webui.services.standing_portraits.still_referenced"), "error_code": "standing_portraits_still_referenced"}
        try:
            path.unlink()
        except OSError:
            return {"ok": False, "error": t("webui.services.standing_portraits.delete_failed"), "error_code": "standing_portraits_delete_failed"}
        return {"ok": True}
