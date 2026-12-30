"""Bounded, content-addressed JPEG thumbnails for third-party stores."""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path

from PIL import Image, ImageOps

MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_SOURCE_EDGE = 8192
MAX_SOURCE_PIXELS = 24_000_000
MAX_THUMBNAIL_BYTES = 256 * 1024
THUMBNAIL_SIZE = (640, 360)
COVER_KINDS = frozenset(("adventure", "rules", "world", "characters", "lorebook", "map", "materials"))
_SHA256 = re.compile(r"[a-f0-9]{64}")
_FORMAT_BY_SUFFIX = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP"}
_MATERIALS = {
    "content.world": "world",
    "content.character-template": "characters",
    "content.lorebook": "lorebook",
    "content.map": "map",
}


def cover_kind(profile, capabilities) -> str:
    """Choose a placeholder from declared content metadata."""
    caps = {
        capability.strip() for capability in capabilities if isinstance(capability, str)
    } if isinstance(capabilities, (list, tuple, set, frozenset)) else set()
    if ((isinstance(profile, str) and profile.strip() == "adventure-module")
            or caps & {"adventure", "content.adventure"}):
        return "adventure"
    if caps & {"rules", "content.rule"}:
        return "rules"
    materials = [_MATERIALS[capability] for capability in _MATERIALS if capability in caps]
    return materials[0] if len(materials) == 1 else "materials"


def cover_digest(value) -> bool:
    return isinstance(value, str) and _SHA256.fullmatch(value) is not None


def cover_path(digest: str) -> str:
    if not cover_digest(digest):
        raise ValueError("Invalid thumbnail digest")
    return f"covers/{digest}.jpg"


def package_cover_thumbnail(directory: Path, relative) -> bytes | None:
    """Read a manifest's optional cover from an already validated package directory."""
    if not isinstance(relative, str) or not relative or len(relative) > 240:
        return None
    parts = relative.strip().replace("\\", "/").split("/")
    if (parts[0] != "assets" or len(parts) < 2 or any(part in ("", ".", "..") for part in parts)
            or any(":" in part or any(ord(char) < 32 for char in part) for part in parts)):
        return None
    expected = _FORMAT_BY_SUFFIX.get(Path(parts[-1]).suffix.lower())
    if expected is None:
        return None
    try:
        root = directory.resolve()
        assets = root / "assets"
        target = root.joinpath(*parts).resolve(strict=True)
        if not target.is_relative_to(assets) or not target.is_file():
            return None
        with target.open("rb") as source:
            data = source.read(MAX_SOURCE_BYTES + 1)
    except (OSError, ValueError, RuntimeError):
        return None
    if not data or len(data) > MAX_SOURCE_BYTES:
        return None
    return _thumbnail(data, expected, published=False)


def validate_store_thumbnail(data: bytes, digest: str) -> bytes | None:
    """Validate remote bytes against the index, then render a metadata-free copy."""
    if (not data or len(data) > MAX_THUMBNAIL_BYTES
            or hashlib.sha256(data).hexdigest() != digest):
        return None
    return _thumbnail(data, "JPEG", published=True)


def _thumbnail(data: bytes, expected: str, *, published: bool) -> bytes | None:
    try:
        with Image.open(io.BytesIO(data), formats=[expected]) as source:
            width, height = source.size
            if (not 0 < width <= MAX_SOURCE_EDGE or not 0 < height <= MAX_SOURCE_EDGE
                    or width * height > MAX_SOURCE_PIXELS or getattr(source, "n_frames", 1) != 1
                    or (published and (width > THUMBNAIL_SIZE[0] or height > THUMBNAIL_SIZE[1]))):
                return None
            source.load()
            oriented = ImageOps.exif_transpose(source)
            oriented.thumbnail(THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
            resized = oriented.convert("RGBA")
            clean = Image.new("RGB", resized.size, "white")
            clean.paste(resized, mask=resized.getchannel("A"))
            buffer = io.BytesIO()
            clean.save(buffer, format="JPEG", quality=82, optimize=True)
            payload = buffer.getvalue()
    except (OSError, SyntaxError, ValueError, OverflowError, Image.DecompressionBombError):
        return None
    return payload if len(payload) <= MAX_THUMBNAIL_BYTES else None

