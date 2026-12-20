"""Portable save-package and offline-save access operations."""

from __future__ import annotations

import base64
import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

from src.engine.module_state import ModuleStateError
from src.engine.modules import media, room_access, run_finale
from src.localization.messages import t
from src.webui.errors import error_payload

logger = logging.getLogger("trpg")

_NS = "webui.services.game_packages"

GameKey = tuple[str, str, str]
AssetImporter = Callable[[bytes], dict[str, Any]]


class GamePackageInstance(Protocol):
    gm_uid: Any
    world_name: str


class SaveZipImporter(Protocol):
    def __call__(
        self,
        payload: bytes,
        *,
        scene_image_importer: AssetImporter,
        map_background_importer: AssetImporter,
        avatar_importer: AssetImporter | None = None,
    ) -> Awaitable[dict[str, Any]]: ...


_UPLOAD_ASSET_ID_RE = re.compile(r"^[a-f0-9]{64}$")


def _collect_uploaded_portrait_ids(node: Any, found: set[str]) -> None:
    if isinstance(node, dict):
        if node.get("kind") == "upload":
            asset_id = str(node.get("asset_id") or "")
            if _UPLOAD_ASSET_ID_RE.fullmatch(asset_id):
                found.add(asset_id)
        for value in node.values():
            _collect_uploaded_portrait_ids(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_uploaded_portrait_ids(item, found)


@dataclass(frozen=True)
class GamePackageDependencies:
    parse_game_key: Callable[[str], GameKey]
    get_instance: Callable[[GameKey], GamePackageInstance | None]
    state_path_for: Callable[[GameKey], Path]
    import_save_zip: SaveZipImporter
    resolve_scene_image_file: Callable[[Any], Path | None]
    resolve_map_background_file: Callable[[Any], Path | None]
    save_scene_image_upload: Callable[[str], dict[str, Any]]
    save_map_background_upload: Callable[[str], dict[str, Any]]
    resolve_avatar_file: Callable[[str], Path | None] | None = None
    save_avatar_upload: Callable[[str, str], dict[str, Any]] | None = None


class GamePackageService:
    """Portable save operations with an explicit, independently fakeable context."""

    def __init__(self, dependencies: GamePackageDependencies) -> None:
        self._dependencies = dependencies

    def _save_path(self, game_key: str) -> tuple[GameKey, Path]:
        parsed = self._dependencies.parse_game_key(game_key)
        return parsed, self._dependencies.state_path_for(parsed)

    def saved_game_access(self, game_key: str) -> dict[str, Any]:
        """Return only the metadata needed for route-level delete authorization."""

        parsed, save_path = self._save_path(game_key)
        instance = self._dependencies.get_instance(parsed)
        exists = instance is not None or save_path.parent.exists()
        if instance is not None:
            return {"exists": True, "gm_uid": str(instance.gm_uid or "")}
        if not exists:
            return {"exists": False, "gm_uid": ""}
        for path in (save_path, save_path.with_name("state.backup.json")):
            if not path.exists():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
                return {"exists": True, "gm_uid": str(data.get("gm_uid") or "")}
            except (OSError, ValueError, json.JSONDecodeError):
                logger.warning("读取存档 GM 身份失败: %s", path, exc_info=True)
        return {"exists": True, "gm_uid": ""}

    def export_game_package(self, game_key: str) -> dict[str, Any]:
        """Build a portable ZIP after the transport layer has authorized the GM."""

        parsed, save_path = self._save_path(game_key)
        instance = self._dependencies.get_instance(parsed)
        if instance is None:
            return {**error_payload(f"{_NS}.game_not_found", code="game_not_found"), "status": 404}
        state_path = save_path if save_path.exists() else save_path.with_name("state.backup.json")
        if not state_path.exists():
            return {**error_payload(f"{_NS}.save_package_missing", code="save_package_missing"), "status": 404}

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            try:
                state_data = json.loads(state_path.read_text(encoding="utf-8-sig"))
                # Access credentials stay on this host; never export them
                # (room password hash, room/seat tokens, bot bind token).
                room_access.scrub_access_credentials(state_data)
                container = media.payload_container(state_data)
                reference = container.get("scene_image")
                image_path = self._dependencies.resolve_scene_image_file(reference)
                if image_path is not None and isinstance(reference, dict) and reference.get("kind") != "builtin":
                    archive.writestr("scene-image.asset", image_path.read_bytes())
                    container["scene_image"] = {"kind": "save_asset", "path": "scene-image.asset"}
                map_reference = container.get("map_background")
                map_image_path = self._dependencies.resolve_map_background_file(map_reference)
                if map_image_path is not None:
                    archive.writestr("map-background.asset", map_image_path.read_bytes())
                    container["map_background"] = {"kind": "save_asset", "path": "map-background.asset"}
                archive.writestr("state.json", json.dumps(state_data, ensure_ascii=False, indent=2))
                if self._dependencies.resolve_avatar_file is not None:
                    portrait_ids: set[str] = set()
                    _collect_uploaded_portrait_ids(state_data, portrait_ids)
                    for asset_id in sorted(portrait_ids)[:64]:
                        avatar_path = self._dependencies.resolve_avatar_file(asset_id)
                        if avatar_path is not None and avatar_path.is_file():
                            archive.writestr(f"portraits/{asset_id}.webp", avatar_path.read_bytes())
                for name, content in run_finale.package_files(state_data).items():
                    archive.writestr(name, content)
                run_id = str(state_data.get("run_id") or "")
                from src.engine import persistence
                chatlog = persistence.resolve_chatlog_path(
                    save_path, run_id, recovered_from_backup=(state_path != save_path)
                )
                if chatlog.exists():
                    archive.writestr("chatlog.jsonl", chatlog.read_bytes())
            except ModuleStateError as exc:
                return {"ok": False, "error_code": "UNSUPPORTED_MEDIA_SCHEMA", "error": str(exc), "status": 400}
            except Exception:
                logger.exception("读取存档失败: %s", state_path)
                return {
            "ok": False,
            "error": t("webui.services.game_packages.read_failed_see_logs"),
            "error_code": "save_package_read_failed",
            "status": 500,
        }

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_name = re.sub(r"[^\w一-鿿-]+", "_", instance.world_name or "save").strip("_") or "save"
        filename = f"save_{safe_name}_{timestamp}.zip"
        ascii_filename = re.sub(r"[^\x21-\x7e]", "_", filename) or f"save_{timestamp}.zip"
        return {
            "ok": True,
            "filename": filename,
            "ascii_filename": ascii_filename,
            "payload": buffer.getvalue(),
        }

    async def import_game_package(self, payload: bytes) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "scene_image_importer": lambda raw: self._dependencies.save_scene_image_upload(
                base64.b64encode(raw).decode("ascii"),
            ),
            "map_background_importer": lambda raw: self._dependencies.save_map_background_upload(
                base64.b64encode(raw).decode("ascii"),
            ),
        }
        if self._dependencies.save_avatar_upload is not None:
            save_avatar = self._dependencies.save_avatar_upload
            kwargs["avatar_importer"] = lambda raw: save_avatar(
                base64.b64encode(raw).decode("ascii"),
                "portrait.webp",
            )
        result = await self._dependencies.import_save_zip(payload, **kwargs)
        if result.get("ok") and result.get("game_key"):
            result["game_key"] = "|".join(str(part) for part in result["game_key"])
        return result
