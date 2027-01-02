"""Shared asset reference, avatar binding and voice validation."""

from __future__ import annotations

import base64
import io
from pathlib import Path
import re
from typing import Any, Callable, Protocol

from PIL import Image, ImageOps, UnidentifiedImageError

from src.localization.messages import t

MIN_WIDTH = 64
MIN_HEIGHT = 128
ASSET_ID_RE = re.compile(r"^[a-f0-9]{64}$")


class CharacterAssetDependencies(Protocol):
    @property
    def standing_portrait_file(self) -> Callable[[str], Path | None] | None: ...

    @property
    def save_avatar_upload(self) -> Callable[[str, str], dict[str, Any]] | None: ...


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


_EXPRESSION_LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
MAX_STANDING_PORTRAIT_EXPRESSIONS = 16
_VOICE_PROFILE_ID_RE = re.compile(r"^personal:[a-f0-9]{32}$")
_PLUGIN_VOICE_PREFIX = "plugin:"
MAX_VOICE_PROFILE_ID_CHARS = 200


def _maybe_bind_avatar_from_standing(
    assets: CharacterAssetDependencies,
    target: dict[str, Any],
    standing_ref: dict[str, str] | None,
    *,
    explicit_portrait_updated: bool = False,
) -> None:
    if (
        explicit_portrait_updated
        or not isinstance(standing_ref, dict)
        or not standing_ref.get("asset_id")
        or assets.standing_portrait_file is None
        or assets.save_avatar_upload is None
    ):
        return

    if has_custom_avatar(target.get("portrait")):
        return
    derived = derive_avatar_from_standing_portrait(
        assets.standing_portrait_file(standing_ref["asset_id"]),
        assets.save_avatar_upload,
    )
    if derived is not None:
        target["portrait"] = derived


def _validated_standing_portrait(
    dependencies: CharacterAssetDependencies, value: Any,
) -> dict[str, str] | None:

    if dependencies.standing_portrait_file is None:
        if value is None or value == {}:
            return None
        raise ValueError(t("webui.services.characters.standing_portrait_service_unconfigured"))
    return validate_standing_portrait_ref(value, dependencies.standing_portrait_file)


def _validated_standing_portrait_expressions(
    dependencies: CharacterAssetDependencies, value: Any,
) -> dict[str, dict[str, str]] | None:
    if value is None or value == {}:
        return None
    if not isinstance(value, dict):
        raise ValueError(t("webui.services.characters.expressions_must_be_object"))
    if len(value) > MAX_STANDING_PORTRAIT_EXPRESSIONS:
        raise ValueError(t("webui.services.characters.too_many_expressions", max_standing_portrait_expressions=MAX_STANDING_PORTRAIT_EXPRESSIONS))
    normalized: dict[str, dict[str, str]] = {}
    for label, reference in value.items():
        if not _EXPRESSION_LABEL_RE.fullmatch(str(label or "")):
            raise ValueError(t("webui.services.characters.expression_label_invalid", label=repr(label)))
        item = _validated_standing_portrait(dependencies, reference)
        if item is None:
            raise ValueError(t("webui.services.characters.expression_missing_portrait", label=repr(label)))
        normalized[str(label)] = item
    return normalized


def _validated_voice_profile(value: Any) -> str | None:
    """Validate a voice id shape (speech vocabulary); existence is checked at use."""

    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(t("webui.services.characters.voice_binding_not_string"))
    text = value.strip()
    if not text or len(text) > MAX_VOICE_PROFILE_ID_CHARS:
        raise ValueError(t("webui.services.characters.voice_binding_invalid"))
    if text.startswith("personal:") and not _VOICE_PROFILE_ID_RE.fullmatch(text):
        raise ValueError(t("webui.services.characters.personal_voice_id_invalid"))
    if text.startswith(_PLUGIN_VOICE_PREFIX) and len(text) <= len(_PLUGIN_VOICE_PREFIX):
        raise ValueError(t("webui.services.characters.plugin_voice_id_invalid"))
    if text.startswith("archetype:"):
        from src.tts.archetypes import ARCHETYPE_REF_MAP

        if text not in ARCHETYPE_REF_MAP:
            raise ValueError(t("webui.services.characters.voice_binding_invalid"))
    return text
