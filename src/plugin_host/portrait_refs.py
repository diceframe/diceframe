"""Pure helpers for materializing declared plugin portrait assets via callbacks.

Lives outside ``webui.services`` so plugin content import and character binding
share one implementation without service-to-service edges. No IO happens beyond
the explicit ``plugin_asset_path`` / ``save_avatar_upload`` callbacks.
"""

from __future__ import annotations

import base64
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any


PLUGIN_PORTRAIT_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
MAX_PLUGIN_PORTRAIT_BYTES = 3 * 1024 * 1024


def materialize_plugin_portrait_asset(
    plugin_id: str,
    relative_path: str,
    *,
    plugin_asset_path: Callable[[str, str], Path],
    save_avatar_upload: Callable[[str, str], dict[str, Any]],
    max_bytes: int = MAX_PLUGIN_PORTRAIT_BYTES,
) -> dict[str, Any] | None:
    """Copy one declared plugin image into the local avatar store as an ``upload`` ref.

    Returns ``None`` (fail closed) when the path is unsafe, the asset is not a
    declared plugin file, or the image cannot be normalized by the avatar store.
    """

    pid = str(plugin_id or "").strip()
    rel = str(relative_path or "").replace("\\", "/").strip("/")
    parts = rel.split("/")
    if (
        not pid
        or "/" in pid
        or "\\" in pid
        or ".." in pid
        or not rel
        or any(part in {"", ".", ".."} for part in parts)
        or Path(rel).suffix.lower() not in PLUGIN_PORTRAIT_SUFFIXES
        or save_avatar_upload is None
    ):
        return None
    try:
        source = plugin_asset_path(pid, rel)
    except (KeyError, ValueError, OSError):
        return None
    if source is None or not isinstance(source, Path):
        return None
    try:
        if source.is_symlink() or not source.is_file() or source.stat().st_size > max_bytes:
            return None
        payload = base64.b64encode(source.read_bytes()).decode("ascii")
    except OSError:
        return None
    try:
        saved = save_avatar_upload(payload, source.name)
    except (ValueError, OSError):
        return None
    portrait = saved.get("portrait") if isinstance(saved, dict) and saved.get("ok") else None
    if isinstance(portrait, dict) and portrait.get("asset_id"):
        return {"kind": "upload", "asset_id": str(portrait["asset_id"])}
    return None


def lorebook_entry_portrait(entry: Mapping[str, Any]) -> Any:
    """Read an entry portrait persisted under ``extensions.diceframe`` (or legacy)."""

    direct = entry.get("portrait")
    if isinstance(direct, dict):
        return direct
    extensions = entry.get("extensions")
    if isinstance(extensions, Mapping):
        dice = extensions.get("diceframe")
        if isinstance(dice, Mapping) and isinstance(dice.get("portrait"), dict):
            return dice["portrait"]
    return None


def validated_plugin_portrait(
    materializer: Callable[[str, str], dict[str, Any] | None] | None,
    portrait: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Normalize a ``plugin`` portrait request via the materializer (None on invalid)."""

    plugin_id = str(portrait.get("plugin_id") or "").strip()
    relative = str(portrait.get("path") or "").replace("\\", "/").strip("/")
    if (
        materializer is None
        or not plugin_id
        or "/" in plugin_id
        or "\\" in plugin_id
        or ".." in plugin_id
        or not relative
    ):
        return None
    return materializer(plugin_id, relative)


def stored_npc_portrait(
    portrait: Any,
    *,
    materializer: Callable[[str, str], dict[str, Any] | None] | None,
    validate: Callable[[Any], dict[str, Any] | None],
) -> dict[str, Any] | None:
    """Normalize a lorebook portrait before persisting it on ``instance.npcs``."""

    if not isinstance(portrait, dict):
        return None
    if str(portrait.get("kind") or "") == "plugin":
        plugin_id = str(portrait.get("plugin_id") or "")
        relative = str(portrait.get("path") or "")
        if materializer is None or not plugin_id or not relative:
            return None
        return materializer(plugin_id, relative)
    try:
        return validate(portrait)
    except ValueError:
        return None
