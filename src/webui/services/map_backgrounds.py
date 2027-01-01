"""Validated, content-addressed custom background images for location maps."""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import re
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageOps, UnidentifiedImageError

from src.webui.map_presets import builtin_map_preset_by_asset
from src.localization.messages import t

MAX_MAP_BACKGROUND_BYTES = 8 * 1024 * 1024
MAX_MAP_BACKGROUND_PIXELS = 24_000_000
MAX_MAP_BACKGROUND_EDGE = 2048
ASSET_ID_RE = re.compile(r"^[a-f0-9]{64}$")


def validate_map_background_selection(
    backgrounds_dir: Path,
    generated_image_file: Callable[[str], Path | None],
    selection: Any,
) -> dict[str, str]:
    """Normalize a persisted selection without accepting arbitrary URLs."""
    if not selection:
        return {"kind": "auto"}
    if not isinstance(selection, dict):
        raise ValueError(t("webui.services.map_backgrounds.selection_not_object"))
    kind = str(selection.get("kind") or "").strip()
    if kind in {"auto", "none"}:
        return {"kind": kind}
    if kind == "builtin":
        asset_id = str(selection.get("id") or "").strip()
        if builtin_map_preset_by_asset(asset_id) is None:
            raise ValueError(t("webui.services.map_backgrounds.unknown_builtin"))
        return {"kind": "builtin", "id": asset_id}
    if kind == "upload":
        asset_id = str(selection.get("asset_id") or "").strip()
        if map_background_file(backgrounds_dir, asset_id) is None:
            raise ValueError(t("webui.services.map_backgrounds.uploaded_missing"))
        return {"kind": "upload", "asset_id": asset_id}
    if kind == "generated":
        asset_id = str(selection.get("asset_id") or "").strip()
        if generated_image_file(asset_id) is None:
            raise ValueError(t("webui.services.map_backgrounds.generated_missing"))
        return {"kind": "generated", "asset_id": asset_id}
    if kind == "plugin":
        map_id = str(selection.get("map_id") or "").strip()
        if not map_id or len(map_id) > 256 or not map_id.startswith("plugin:"):
            raise ValueError(t("webui.services.map_backgrounds.content_pack_reference_invalid"))
        return {"kind": "plugin", "map_id": map_id}
    raise ValueError(t("webui.services.map_backgrounds.unsupported_selection"))


def save_map_background_upload(
    backgrounds_dir: Path, file_data: str, file_name: str = "",
) -> dict[str, Any]:
    if not file_data:
        return {"ok": False, "error": t("webui.services.map_backgrounds.file_missing"), "error_code": "map_backgrounds_file_missing"}
    if len(file_data) > (MAX_MAP_BACKGROUND_BYTES * 4 // 3) + 32:
        return {"ok": False, "error": t("webui.services.map_backgrounds.file_too_large"), "error_code": "map_backgrounds_file_too_large"}
    try:
        raw = base64.b64decode(file_data, validate=True)
    except (ValueError, binascii.Error):
        return {"ok": False, "error": t("webui.services.map_backgrounds.file_data_invalid"), "error_code": "map_backgrounds_file_data_invalid"}
    if not raw or len(raw) > MAX_MAP_BACKGROUND_BYTES:
        return {"ok": False, "error": t("webui.services.map_backgrounds.file_too_large"), "error_code": "map_backgrounds_file_too_large"}
    try:
        payload = _normalized_map_background(raw)
    except ValueError as exc:
        return {"ok": False, "error": str(exc), "error_code": "map_background_failed"}
    asset_id = hashlib.sha256(payload).hexdigest()
    path = backgrounds_dir / f"{asset_id}.webp"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        temporary = path.with_suffix(".webp.tmp")
        temporary.write_bytes(payload)
        temporary.replace(path)
    return {
        "ok": True,
        "map_background": {"kind": "upload", "asset_id": asset_id},
        "file_name": Path(file_name).name,
    }


def map_background_file(backgrounds_dir: Path, asset_id: str) -> Path | None:
    if not ASSET_ID_RE.fullmatch(str(asset_id or "")):
        return None
    path = backgrounds_dir / f"{asset_id}.webp"
    return path if path.is_file() else None


def resolve_map_background_file(
    backgrounds_dir: Path,
    generated_image_file: Callable[[str], Path | None],
    selection: Any,
) -> Path | None:
    try:
        normalized = validate_map_background_selection(
            backgrounds_dir, generated_image_file, selection,
        )
    except ValueError:
        return None
    if normalized["kind"] == "upload":
        return map_background_file(backgrounds_dir, normalized["asset_id"])
    if normalized["kind"] == "generated":
        return generated_image_file(normalized["asset_id"])
    return None


def _normalized_map_background(raw: bytes) -> bytes:
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in {"PNG", "JPEG", "WEBP"}:
                raise ValueError(t("webui.services.map_backgrounds.unsupported_format"))
            width, height = source.size
            if width < 320 or height < 180:
                raise ValueError(t("webui.services.map_backgrounds.too_small"))
            if width > 8192 or height > 8192 or width * height > MAX_MAP_BACKGROUND_PIXELS:
                raise ValueError(t("webui.services.map_backgrounds.dimensions_too_large"))
            image = ImageOps.exif_transpose(source).convert("RGB")
            if max(image.size) > MAX_MAP_BACKGROUND_EDGE:
                image.thumbnail(
                    (MAX_MAP_BACKGROUND_EDGE, MAX_MAP_BACKGROUND_EDGE),
                    Image.Resampling.LANCZOS,
                )
            output = io.BytesIO()
            image.save(output, format="WEBP", quality=84, method=6)
            return output.getvalue()
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError(t("webui.services.map_backgrounds.unreadable")) from exc


class MapBackgroundService:
    """Validated background storage with one explicit generated-asset boundary."""

    def __init__(
        self,
        backgrounds_dir: Path,
        generated_image_file: Callable[[str], Path | None],
        *,
        resolve_plugin_map_background: Callable[[str], tuple[str, str] | None] | None = None,
        plugin_asset_path: Callable[[str, str], Path] | None = None,
    ) -> None:
        self._backgrounds_dir = backgrounds_dir
        self._generated_image_file = generated_image_file
        self._resolve_plugin_map_background = resolve_plugin_map_background
        self._plugin_asset_path = plugin_asset_path

    def validate(self, selection: Any) -> dict[str, str]:
        return validate_map_background_selection(
            self._backgrounds_dir, self._generated_image_file, selection,
        )

    def save_upload(
        self, file_data: str, file_name: str = "",
    ) -> dict[str, Any]:
        return save_map_background_upload(
            self._backgrounds_dir, file_data, file_name,
        )

    def file(self, asset_id: str) -> Path | None:
        return map_background_file(self._backgrounds_dir, asset_id)

    def resolve_file(self, selection: Any) -> Path | None:
        return resolve_map_background_file(
            self._backgrounds_dir, self._generated_image_file, selection,
        )

    def resolve_scene_asset_ref(
        self,
        selection: Any,
    ) -> tuple[dict[str, str], Path | None] | None:
        """Resolve a stored map background into a scene ``AssetRef`` and local file.

        ``upload``/``generated`` selections point at their stored file. A
        ``plugin`` map selection is materialized into the local ``map-backgrounds``
        store (same webp/content-hash pipeline as uploads), so tactical scene
        backgrounds are served to seats by the existing game-scoped route and
        never embed plugin directory URLs. Any failure returns ``None``.
        """

        try:
            normalized = self.validate(selection)
        except ValueError:
            return None
        kind = normalized["kind"]
        if kind in {"upload", "generated"}:
            asset_id = normalized["asset_id"]
            path = self.file(asset_id) if kind == "upload" else self._generated_image_file(asset_id)
            if path is None:
                return None
            directory = "map-backgrounds" if kind == "upload" else "generated-images"
            return (
                {
                    "asset_id": asset_id,
                    "digest": asset_id,
                    "source_path": f"{directory}/{asset_id}.webp",
                    "mime": "image/webp",
                },
                path,
            )
        if kind != "plugin":
            return None
        if self._resolve_plugin_map_background is None or self._plugin_asset_path is None:
            return None
        pair = self._resolve_plugin_map_background(normalized["map_id"])
        if not pair:
            return None
        plugin_id, relative_path = pair
        try:
            source = self._plugin_asset_path(plugin_id, relative_path)
        except (KeyError, ValueError, OSError):
            return None
        if source is None or not source.is_file():
            return None
        try:
            raw = source.read_bytes()
        except OSError:
            return None
        if not raw or len(raw) > MAX_MAP_BACKGROUND_BYTES:
            return None
        saved = self.save_upload(
            base64.b64encode(raw).decode("ascii"), Path(relative_path).name,
        )
        if not saved.get("ok") or not isinstance(saved.get("map_background"), dict):
            return None
        asset_id = str(saved["map_background"].get("asset_id") or "")
        path = self.file(asset_id) if asset_id else None
        if not asset_id or path is None:
            return None
        return (
            {
                "asset_id": asset_id,
                "digest": asset_id,
                "source_path": f"map-backgrounds/{asset_id}.webp",
                "mime": "image/webp",
            },
            path,
        )
