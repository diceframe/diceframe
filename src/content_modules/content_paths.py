"""Pack-relative content directory validation shared by content contracts."""
from __future__ import annotations

from typing import Any


def _trailing_space_or_dot(name: str) -> bool:
    return name.endswith((".", " ")) or name.startswith(" ")


def normalize_relative_content_directory(raw: Any) -> str | None:
    """Normalize a safe pack-relative directory or return ``None``."""
    if not isinstance(raw, str) or raw != raw.strip() or not raw:
        return None
    text = raw.replace("\\", "/")
    if text.startswith("/"):
        return None
    parts: list[str] = []
    for part in text.split("/"):
        if not part or part in (".", ".."):
            return None
        if _trailing_space_or_dot(part):
            return None
        if any(ord(ch) < 32 for ch in part):
            return None
        if any(ch in '<>:"|?*' for ch in part):
            return None
        parts.append(part)
    return "/".join(parts) if parts else None


__all__ = ["normalize_relative_content_directory"]
