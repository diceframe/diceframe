"""插件静态贡献目录：主题、地图、内容包与公开资源。"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

from src.content.locale import apply_locale_overlay, resolve_locale
from src.content.rule_locale import materialize_rule
from src.content.worlds import materialize_world
from src.rules.rule_system import RuleSystem

from .document_reader import DocumentReadError, read_document
from .manifest_validation import ensure_inside
from .registry import ContributionRegistry
from .theme_contract import sanitize_theme_copy, sanitize_theme_layout
from src.localization.messages import t


LATEST_THEME_SCHEMA_VERSION = 4
SUPPORTED_THEME_SCHEMA_VERSIONS = frozenset({2, 3, LATEST_THEME_SCHEMA_VERSION})
MAX_THEME_STYLES = 8
MAX_THEME_ASSETS = 64
THEME_V3_TOKEN_NAME_PATTERN = re.compile(r"^--[a-zA-Z0-9][\w-]*$")
THEME_TOKEN_NAMES = frozenset({
    "--df-font-title",
    "--df-font-body",
    "--df-font-mono",
    "--df-canvas",
    "--df-canvas-glow",
    "--df-surface-1",
    "--df-surface-2",
    "--df-surface-3",
    "--df-surface-raised",
    "--df-control-bg",
    "--df-border",
    "--df-border-soft",
    "--df-focus",
    "--df-accent",
    "--df-accent-strong",
    "--df-interactive",
    "--df-interactive-strong",
    "--df-success",
    "--df-success-strong",
    "--df-warning",
    "--df-danger",
    "--df-danger-strong",
    "--df-info",
    "--df-text",
    "--df-text-secondary",
    "--df-text-muted",
    "--df-on-accent",
    "--df-hover",
    "--df-shadow",
    "--df-shadow-strong",
    "--df-radius-sm",
    "--df-radius-md",
    "--df-radius-lg",
})
THEME_VALUE_PATTERN = re.compile(r"^[\w\s#.,()%/+\-'\"]+$", re.UNICODE)
THEME_HEX_COLOR_PATTERN = re.compile(r"^#[0-9a-fA-F]{3,8}$")
THEME_COLOR_FUNCTION_PATTERN = re.compile(
    r"^(?:rgb|rgba|hsl|hsla|hwb|lab|lch|oklab|oklch)\([0-9a-zA-Z\s.,%/+*\-]+\)$",
)
THEME_RADIUS_PATTERN = re.compile(r"^(?:0|\d+(?:\.\d+)?(?:px|rem|em|%))$")
THEME_COLOR_TOKENS = frozenset({
    name for name in THEME_TOKEN_NAMES
    if name not in {
        "--df-font-title",
        "--df-font-body",
        "--df-font-mono",
        "--df-shadow",
        "--df-shadow-strong",
        "--df-radius-sm",
        "--df-radius-md",
        "--df-radius-lg",
    }
})
THEME_RADIUS_TOKENS = frozenset({"--df-radius-sm", "--df-radius-md", "--df-radius-lg"})


def safe_id_part(value: Any) -> str:
    """归一化 id 片段：小写，非字母数字/下划线/连字符/中文替换为 _，截断 48 字符。

    sync 灌入的条目 id 与卸载清理的标记匹配必须用同一实现，故集中在 content 层。
    """
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_\-一-鿿]+", "_", text)
    return text.strip("_")[:48] or "content"


class PluginContentCatalog:
    """读取已注册静态贡献；不参与插件进程生命周期。"""

    CONTENT_KINDS = frozenset({
        "character_template", "npc", "item", "spell", "class", "rule",
        "world", "lorebook", "adventure",
    })

    def __init__(
        self,
        registry: ContributionRegistry,
        logger: logging.Logger,
    ) -> None:
        self.registry = registry
        self.logger = logger

    def contribution_path(self, kind: str, key: str) -> Path | None:
        item = self.registry.find(kind, key)
        return item.path if item else None

    def load_world_template(self, world_id: str, language: str = "") -> dict[str, Any] | None:
        path = self.contribution_path("world_template", world_id)
        if not path or not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(t("plugin_host.content.world_template_not_object", path=path))
        item = self.registry.find("world_template", world_id)
        if item:
            data = self.expose_scene_image(data, item.plugin_id)
            data = self._materialize_locale(item, "world_template", data, language)
        rule_id = str(data.get("default_rule") or "")
        rule_item = self.registry.find("rule", rule_id) if rule_id else None
        if rule_item:
            data = dict(data)
            data["_diceframe_rule_path"] = str(rule_item.path)
            localized_rule = self.load_rule_template(
                rule_id,
                language,
                plugin_id=rule_item.plugin_id,
            )
            if localized_rule:
                data["_diceframe_rule_data"] = localized_rule
        return data

    def load_rule_template(
        self, rule_id: str, language: str = "", *, plugin_id: str = "",
    ) -> dict[str, Any] | None:
        item = self.registry.find("rule", rule_id, plugin_id=plugin_id)
        if not item or not item.path.exists():
            return None
        resolved = RuleSystem.load(item.path).template
        if item.content_schema_version < 2:
            return resolved
        return self._materialize_locale(item, "rule", dict(resolved), language)

    def expose_scene_image(self, data: dict[str, Any], plugin_id: str) -> dict[str, Any]:
        """Convert a packaged scene image into a browser-safe plugin reference."""
        result = dict(data)
        declared_paths = {
            item.relative_path
            for item in self.registry.list("scene_image_asset")
            if item.plugin_id == plugin_id
        }

        def expose(reference: Any) -> dict[str, Any] | None:
            if not isinstance(reference, dict):
                return None
            kind = str(reference.get("kind") or "")
            if kind == "builtin":
                return dict(reference)
            if kind != "asset":
                return None
            relative_path = str(reference.get("path") or "").replace("\\", "/").strip("/")
            if relative_path not in declared_paths:
                return None
            return {"kind": "plugin", "plugin_id": plugin_id, "path": relative_path}

        raw_pool = result.get("scene_images")
        exposed_pool = [item for raw in raw_pool or [] if (item := expose(raw))] if isinstance(raw_pool, list) else []
        if isinstance(raw_pool, list):
            if exposed_pool:
                result["scene_images"] = exposed_pool
            else:
                result.pop("scene_images", None)
        elif "scene_images" in result:
            result.pop("scene_images", None)

        reference = expose(result.get("scene_image"))
        if reference is not None:
            result["scene_image"] = reference
        elif exposed_pool:
            # Keep the old singular field populated for clients that have not
            # learned the scene_images pool yet.
            result["scene_image"] = exposed_pool[0]
        elif "scene_image" in result:
            result.pop("scene_image", None)
        return result

    def list_themes(self) -> list[dict[str, Any]]:
        themes = []
        seen_ids: set[str] = set()
        for item in self.registry.list("theme"):
            try:
                data = json.loads(item.path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    raise ValueError(t("plugin_host.content.content_resource_not_object", path=item.path))
                schema_version = data.get("schema_version")
                if schema_version not in SUPPORTED_THEME_SCHEMA_VERSIONS:
                    self.logger.warning(
                        "Ignoring unsupported plugin theme schema version: %s",
                        item.path,
                    )
                    continue
                theme_id = str(data.get("id") or item.key).strip()
                if theme_id in seen_ids:
                    # Selection is stored by local id; a cross-plugin duplicate would mix packages.
                    self.logger.warning("Ignoring duplicate plugin theme id: %s (%s)", theme_id, item.path)
                    continue
                seen_ids.add(theme_id)
                raw_target_ui = str(data.get("target_ui") or "").strip().lower()
                if raw_target_ui in {"v2", "v3"}:
                    target_ui = raw_target_ui
                elif schema_version >= 4:
                    target_ui = "v3"
                else:
                    target_ui = "v2"
                theme = {
                    "id": theme_id,
                    "name": str(data.get("name") or item.title or theme_id),
                    "description": str(data.get("description") or item.description or ""),
                    "schema_version": schema_version,
                    "target_ui": target_ui,
                    "plugin_id": item.plugin_id,
                    "plugin_name": item.plugin_name,
                    "tokens": self._sanitize_theme_tokens(data, schema_version),
                    "styles": self._theme_style_urls(item, data) if schema_version >= 3 else [],
                    "copy": sanitize_theme_copy(data) if schema_version >= 3 else {},
                    "layout": sanitize_theme_layout(data) if schema_version >= 3 else [],
                }
                if schema_version >= 3:
                    theme["assets"] = self._theme_asset_urls(item)
                    theme["revision"] = self._theme_revision(item, theme)
                themes.append(theme)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                self.logger.warning("插件主题读取失败: %s", item.path, exc_info=True)
        return themes

    def list_map_assets(self, world_id: str = "") -> dict[str, list[dict[str, Any]]]:
        return {
            "maps": self._map_json_items("map_definition", world_id),
            "locations": self._map_json_items("map_location", world_id),
            "icons": [self._asset_item(item) for item in self.registry.list("map_icon")],
            "scenes": [self._asset_item(item) for item in self.registry.list("map_scene")],
        }

    def list_voice_profiles(self) -> list[dict[str, Any]]:
        profiles: list[dict[str, Any]] = []
        assets = {
            (item.plugin_id, item.relative_path): item
            for item in self.registry.list("voice_asset")
        }
        for item in self.registry.list("voice_profile"):
            try:
                data = json.loads(item.path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or data.get("schema_version") != 1:
                    continue
                local_id = str(data.get("id") or item.key)
                profile = {
                    "id": f"plugin:{item.plugin_id}:voice:{local_id}",
                    "local_id": local_id,
                    "name": str(data.get("name") or item.title or item.key),
                    "engine": str(data.get("engine") or ""),
                    "voice_id": str(data.get("voice_id") or ""),
                    "language": str(data.get("language") or ""),
                    "description": str(data.get("description") or item.description or ""),
                    "prompt_text": str(data.get("prompt_text") or ""),
                    "prompt_language": str(data.get("prompt_language") or data.get("language") or ""),
                    "license": str(data.get("license") or ""),
                    "plugin_id": item.plugin_id,
                    "plugin_name": item.plugin_name,
                    "source": "plugin",
                }
                reference = str(data.get("reference_audio") or "").replace("\\", "/").strip("/")
                preview = str(data.get("preview_audio") or reference).replace("\\", "/").strip("/")
                reference_item = assets.get((item.plugin_id, reference)) if reference else None
                preview_item = assets.get((item.plugin_id, preview)) if preview else None
                if reference_item:
                    profile["_reference_audio_path"] = str(reference_item.path)
                if preview_item:
                    profile["preview_url"] = (
                        f"/api/plugins/assets/{quote(item.plugin_id)}/"
                        f"{quote(preview_item.relative_path, safe='/')}"
                    )
                profiles.append(profile)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                self.logger.warning("插件语音资源读取失败: %s", item.path, exc_info=True)
        return profiles

    def list_content_resources(
        self,
        kind: str = "",
        *,
        world_id: str = "",
        rule_id: str = "",
        language: str = "",
    ) -> dict[str, list[dict[str, Any]]]:
        kinds = [kind] if kind in self.CONTENT_KINDS else sorted(self.CONTENT_KINDS)
        return {
            name: self._content_json_items(name, world_id=world_id, rule_id=rule_id, language=language)
            for name in kinds
        }

    def get_content_resource(
        self,
        kind: str,
        key: str,
        *,
        plugin_id: str = "",
        language: str = "",
    ) -> dict[str, Any] | None:
        kind = (kind or "").strip()
        key = (key or "").strip()
        plugin_id = (plugin_id or "").strip()
        if kind not in self.CONTENT_KINDS or not key:
            return None
        item = self.registry.find(kind, key, plugin_id=plugin_id)
        if not item or (plugin_id and item.plugin_id != plugin_id):
            return None
        return next(
            (
                resource
                for resource in self._content_json_items(kind, language=language)
                if str(resource.get("id") or "") == key
                and (not plugin_id or str(resource.get("plugin_id") or "") == plugin_id)
            ),
            None,
        )

    def read_declared_resource(self, kind: str, key: str, *, plugin_id: str, language: str = "") -> dict[str, Any]:
        """Read one JSON contribution from its explicit package, including legacy/map kinds."""
        item = next((row for row in self.registry.list(kind)
                     if row.plugin_id == plugin_id and row.key == key), None)
        if item is None or item.path.is_symlink() or item.path.suffix.lower() != ".json":
            raise ValueError("declared JSON resource not found")
        if item.path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("declared JSON resource is too large")
        data = json.loads(item.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("declared JSON resource must be an object")
        return self._materialize_locale(item, kind, data, language)

    def public_asset_path(self, plugin_id: str, relative_path: str, plugin_directory: Path) -> Path:
        normalized = relative_path.replace("\\", "/").strip("/")
        root = plugin_directory.resolve()
        target = (root / normalized).resolve()
        self._ensure_inside(root, target)
        if not target.exists() or not target.is_file() or target.is_symlink():
            raise KeyError(t("plugin_host.content.asset_missing"))
        for item in self.registry.list():
            if item.plugin_id == plugin_id and item.path == target:
                return target
        raise KeyError(t("plugin_host.content.asset_not_public"))

    @staticmethod
    def _sanitize_theme_tokens(
        data: dict[str, Any], schema_version: int = 2,
    ) -> dict[str, dict[str, str]]:
        raw = data.get("tokens")
        if not isinstance(raw, dict):
            raw = {}
        result: dict[str, dict[str, str]] = {"base": {}, "dark": {}, "light": {}}
        for mode in result:
            values = raw.get(mode)
            if not isinstance(values, dict):
                continue
            for key, value in values.items():
                name = str(key).strip()
                text = str(value).strip()
                if schema_version >= 3:
                    if PluginContentCatalog._is_theme_v3_token_valid(name, text):
                        result[mode][name] = text
                    continue
                lowered = text.lower()
                if name not in THEME_TOKEN_NAMES:
                    continue
                if (
                    not text
                    or len(text) > 160
                    or not THEME_VALUE_PATTERN.fullmatch(text)
                    or "url(" in lowered
                    or "expression(" in lowered
                    or "javascript" in lowered
                    or not PluginContentCatalog._is_theme_value_valid(name, text)
                ):
                    continue
                result[mode][name] = text
        return result

    @staticmethod
    def _is_theme_v3_token_valid(name: str, value: str) -> bool:
        """Full-permission theme tokens: any custom property, still not a style injection vector."""
        if not THEME_V3_TOKEN_NAME_PATTERN.fullmatch(name):
            return False
        if not value or len(value) > 300:
            return False
        lowered = value.lower()
        # Tokens are inline values, not a resource channel; asset URLs belong to
        # the validated stylesheet contract.
        if any(token in lowered for token in ("expression(", "javascript:", "</style", "@import", "url(", "image-set(", "\\")):
            return False
        return True

    def _theme_style_urls(self, item: Any, data: dict[str, Any]) -> list[str]:
        """Serve v3 theme stylesheets only when the package declared them as theme assets."""
        declared = data.get("styles")
        if not isinstance(declared, list):
            return []
        available = {
            row.relative_path
            for row in self.registry.list("theme_asset")
            if row.plugin_id == item.plugin_id
        }
        urls: list[str] = []
        for value in declared[:MAX_THEME_STYLES]:
            if not isinstance(value, str):
                continue
            normalized = value.replace("\\", "/").strip().strip("/")
            if not normalized or len(normalized) > 200 or not normalized.lower().endswith(".css"):
                continue
            if any(part in {"", ".", ".."} for part in normalized.split("/")):
                continue
            if normalized not in available:
                continue
            urls.append(f"/plugins/assets/{quote(item.plugin_id, safe='')}/{quote(normalized, safe='/')}")
        return urls

    def _theme_asset_urls(self, item: Any) -> list[str]:
        """Expose the theme's own declared assets; the frontend may not fetch others."""
        urls = [
            f"/plugins/assets/{quote(item.plugin_id, safe='')}/{quote(row.relative_path, safe='/')}"
            for row in self.registry.list("theme_asset")
            if row.plugin_id == item.plugin_id
        ]
        return sorted(urls)[:MAX_THEME_ASSETS]

    def _theme_revision(self, item: Any, theme: dict[str, Any]) -> str:
        """Cheap identity for cache busting: sanitized theme payload and asset metadata."""
        digest = hashlib.sha256()
        digest.update(json.dumps(theme, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        for row in sorted(
            (row for row in self.registry.list("theme_asset") if row.plugin_id == item.plugin_id),
            key=lambda row: row.relative_path,
        ):
            try:
                stat = row.path.stat()
            except OSError:
                continue
            digest.update(row.relative_path.encode("utf-8"))
            digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode("ascii"))
        return digest.hexdigest()

    @staticmethod
    def _is_theme_value_valid(name: str, value: str) -> bool:
        if name in THEME_COLOR_TOKENS:
            return (
                value in {"transparent", "currentColor"}
                or bool(THEME_HEX_COLOR_PATTERN.fullmatch(value))
                or bool(THEME_COLOR_FUNCTION_PATTERN.fullmatch(value))
            )
        if name in THEME_RADIUS_TOKENS:
            return bool(THEME_RADIUS_PATTERN.fullmatch(value))
        return True

    def _map_json_items(self, kind: str, world_id: str) -> list[dict[str, Any]]:
        result = []
        for item in self.registry.list(kind):
            try:
                data = json.loads(item.path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not self._matches_world(data, world_id):
                    continue
                data = dict(data)
                data.setdefault("id", item.key)
                data.setdefault("name", item.title or item.key)
                data.update({
                    "plugin_id": item.plugin_id,
                    "plugin_name": item.plugin_name,
                    "source": "plugin",
                })
                result.append(data)
            except (OSError, ValueError, TypeError, json.JSONDecodeError):
                self.logger.warning("插件地图资源读取失败: %s", item.path, exc_info=True)
        return result

    def _content_json_items(
        self,
        kind: str,
        *,
        world_id: str = "",
        rule_id: str = "",
        language: str = "",
    ) -> list[dict[str, Any]]:
        result = []
        for item in self.registry.list(kind):
            try:
                data = json.loads(item.path.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    continue
                if not self._matches_world(data, world_id) or not self._matches_rule(data, rule_id):
                    continue
                data = dict(data)
                data.setdefault("id", item.key)
                if kind == "character_template":
                    data.setdefault("character_name", item.title or item.key)
                else:
                    data.setdefault("name", item.title or item.key)
                if kind == "rule" and item.content_schema_version >= 2:
                    data = self.load_rule_template(item.key, language, plugin_id=item.plugin_id) or data
                else:
                    data = self._materialize_locale(item, kind, data, language)
                data.setdefault("id", item.key)
                data.update({
                    "plugin_id": item.plugin_id,
                    "plugin_name": item.plugin_name,
                    "source": "plugin",
                    "readonly": True,
                    "ref": str(item.ref),
                })
                self._expose_packaged_portrait(data, item.plugin_id)
                if kind == "lorebook" and isinstance(data.get("entries"), list):
                    for entry in data["entries"]:
                        if isinstance(entry, dict):
                            self._expose_packaged_portrait(entry, item.plugin_id)
                result.append(data)
            except (OSError, TypeError, json.JSONDecodeError) as exc:
                raise ValueError(t("plugin_host.content.content_resource_read_failed", path=item.path, exc=exc)) from exc
        return result

    def _materialize_locale(
        self,
        item,
        kind: str,
        data: dict[str, Any],
        language: str,
    ) -> dict[str, Any]:
        """Apply a validated plugin locale overlay without changing mechanics."""
        if item.content_schema_version < 2:
            return data
        relative = Path(item.relative_path)
        if len(relative.parts) < 3 or relative.parts[0] != "content":
            raise ValueError(t("plugin_host.content.content_v2_location"))
        plugin_root = item.path.parents[2]
        locale_root = plugin_root / "locales"
        if not locale_root.exists():
            return data
        locales: dict[str, dict[str, Any]] = {}
        for candidate in locale_root.iterdir():
            overlay_path = candidate.joinpath(*relative.parts[1:])
            if overlay_path.exists() and overlay_path.is_file():
                try:
                    loaded = json.loads(overlay_path.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError) as exc:
                    raise ValueError(t("plugin_host.content.locale_read_failed", overlay_path=overlay_path, exc=exc)) from exc
                if not isinstance(loaded, dict):
                    raise ValueError(t("plugin_host.content.locale_not_object", overlay_path=overlay_path))
                locales[candidate.name] = loaded
        if not locales:
            return data
        overlay = resolve_locale(locales, language, item.default_locale or "zh-CN")
        if not overlay:
            return data
        allowed_top = {"locale_schema_version", "locale", "target", "fields"}
        if kind == "rule":
            allowed_top |= {"rule", "attributes", "classes", "items", "skills", "special_stats"}
        elif kind == "world_template":
            allowed_top.add("starter_lorebook")
        unknown = set(overlay) - allowed_top
        if unknown:
            raise ValueError(t("plugin_host.content.locale_unknown_fields", fields=sorted(unknown)))
        if overlay.get("locale_schema_version") != 1:
            raise ValueError(t("plugin_host.content.locale_schema_version"))
        if not str(overlay.get("locale") or "").strip():
            raise ValueError(t("plugin_host.content.locale_empty"))
        target = overlay.get("target")
        target_kind = str(target.get("kind") or "") if isinstance(target, dict) else ""
        valid_target_kinds = {kind}
        if kind == "world_template":
            valid_target_kinds.add("world")
        if target_kind not in valid_target_kinds or str(target.get("id") or "") != str(data.get("id") or item.key):
            raise ValueError(t("plugin_host.content.locale_target_mismatch"))
        if kind == "rule":
            return materialize_rule(data, overlay)
        fields = overlay.get("fields")
        if not isinstance(fields, dict):
            raise ValueError(t("plugin_host.content.locale_fields_not_object"))
        if kind == "world_template":
            return materialize_world(data, overlay)
        else:
            result = apply_locale_overlay(data, fields)
        result["active_locale"] = overlay.get("locale", language)
        return result

    def _expose_packaged_portrait(self, data: dict[str, Any], plugin_id: str) -> None:
        """Convert the portable package contract into a browser-safe runtime reference."""
        portrait = data.get("portrait")
        if not isinstance(portrait, dict) or portrait.get("kind") != "asset":
            return
        relative_path = str(portrait.get("path") or "").replace("\\", "/").strip("/")
        declared = any(
            item.plugin_id == plugin_id
            and item.kind == "portrait_asset"
            and item.relative_path == relative_path
            for item in self.registry.list("portrait_asset")
        )
        if declared:
            data["portrait"] = {
                "kind": "plugin",
                "plugin_id": plugin_id,
                "path": relative_path,
            }
        else:
            data.pop("portrait", None)

    @staticmethod
    def _matches_world(data: dict[str, Any], world_id: str) -> bool:
        target = str(world_id or "")
        if not target:
            return True
        declared = data.get("world_id")
        worlds = data.get("worlds")
        if declared:
            return str(declared) == target
        if isinstance(worlds, list) and worlds:
            return target in {str(item) for item in worlds}
        return True

    @staticmethod
    def _matches_rule(data: dict[str, Any], rule_id: str) -> bool:
        target = str(rule_id or "")
        if not target:
            return True
        declared = data.get("rule_id")
        rules = data.get("rules")
        if declared:
            return str(declared) == target
        if isinstance(rules, list) and rules:
            return target in {str(item) for item in rules}
        return True

    @staticmethod
    def _asset_item(item) -> dict[str, Any]:
        relative_path = item.relative_path
        asset_kind = {
            "map_icon": "icon",
            "map_scene": "scene",
        }.get(item.kind, item.kind)
        return {
            "id": item.key,
            "ref": f"plugin:{item.plugin_id}:{asset_kind}:{item.key}",
            "name": item.title or item.key,
            "description": item.description,
            "plugin_id": item.plugin_id,
            "plugin_name": item.plugin_name,
            "path": relative_path,
            "url": f"/api/plugins/assets/{quote(item.plugin_id)}/{quote(relative_path, safe='/')}",
        }

    @staticmethod
    def _ensure_inside(root: Path, target: Path) -> None:
        root = root.resolve()
        target = target.resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise ValueError(t("plugin_host.content.asset_path_outside")) from exc

    def prebuilt_ui_asset_path(self, runtime: Any, relative_path: str) -> Path:
        """Resolve only an active plugin's explicitly declared U02 UI files."""

        if runtime.status not in {"active", "running"} or not runtime.prebuilt_ui:
            raise KeyError("插件未提供可用的预构建 UI")
        normalized = str(relative_path or "").replace("\\", "/").strip("/")
        allowed = {
            runtime.prebuilt_ui["entrypoint"],
            *runtime.prebuilt_ui.get("assets", []),
        }
        if normalized not in allowed:
            raise ValueError("UI 资源未在 prebuilt_ui 中声明")
        target = (runtime.directory / normalized).resolve()
        ensure_inside(runtime.directory, target)
        if target.is_symlink() or not target.is_file():
            raise KeyError("UI 资源不存在")
        return target

    def prebuilt_ui_descriptor(self, plugin_id: str, runtime: Any) -> dict[str, Any]:
        if runtime.status not in {"active", "running"} or not runtime.prebuilt_ui:
            raise KeyError("插件未提供可用的预构建 UI")
        return {
            "plugin_id": plugin_id,
            "entrypoint": runtime.prebuilt_ui["entrypoint"],
            "assets": list(runtime.prebuilt_ui.get("assets", [])),
        }

    def read_docs(self, runtime: Any, *, locale: str = "") -> dict[str, Any]:
        """读取插件 README/说明文档内容（manifest docs 指向的 .md/.pdf 文件）。

        只允许读取插件目录内的文件，拒绝路径越界。若调用方传入 locale，
        在同目录存在对应语言变体（如 README_CN.md <-> README_EN.md）时优先读取。
        """
        docs_rel = str(runtime.manifest.get("docs") or "").strip()
        if not docs_rel:
            return {"ok": False, "error": t("plugin_host.host.docs_not_provided"), "found": False}
        loc = str(locale or "").strip().lower()
        selected_rel = docs_rel
        if loc and docs_rel.lower().endswith(".md"):
            is_zh = loc.startswith("zh")
            alt_rel = ""
            if not is_zh and docs_rel.endswith("_CN.md"):
                alt_rel = f"{docs_rel[:-6]}_EN.md"
            elif is_zh and docs_rel.endswith("_EN.md"):
                alt_rel = f"{docs_rel[:-6]}_CN.md"
            if alt_rel:
                try:
                    read_document(runtime.directory, alt_rel, kind="markdown")
                    selected_rel = alt_rel
                except DocumentReadError:
                    selected_rel = docs_rel
        kind = "pdf" if selected_rel.lower().endswith(".pdf") else "markdown"
        try:
            content = read_document(runtime.directory, selected_rel, kind=kind)
        except DocumentReadError as exc:
            return {"ok": False, "error": str(exc), "found": False}
        if isinstance(content, bytes):
            return {
                "ok": True, "found": True, "name": selected_rel,
                "kind": kind, "encoding": "base64",
                "content": base64.b64encode(content).decode("ascii"),
            }
        return {"ok": True, "found": True, "name": selected_rel, "kind": kind, "content": content}

    def list_rulebooks(self, plugin_id: str, runtime: Any, *, viewer_is_gm: bool = False) -> dict[str, Any]:
        """Project declared rulebook metadata without exposing GM entries."""

        books = []
        for entry in runtime.rulebooks:
            if entry["audience"] == "gm" and not viewer_is_gm:
                continue
            books.append({key: value for key, value in entry.items() if key != "path"})
        return {"ok": True, "plugin_id": plugin_id, "rulebooks": books}

    def read_rulebook(
        self, plugin_id: str, runtime: Any, book_id: str, *, viewer_is_gm: bool = False,
    ) -> dict[str, Any]:
        """Read one declared Markdown/PDF rulebook through D01 bounds."""

        entry = next((item for item in runtime.rulebooks if item["id"] == str(book_id or "")), None)
        if entry is None:
            return {"ok": False, "error": t("plugin_host.content.rulebook_missing"), "found": False}
        if entry["audience"] == "gm" and not viewer_is_gm:
            return {"ok": False, "error": t("plugin_host.content.rulebook_gm_only"), "found": False}
        if entry.get("kind") == "external":
            return {
                "ok": True,
                "found": True,
                "external": True,
                "plugin_id": plugin_id,
                "book": {key: value for key, value in entry.items() if key != "path"},
                "url": entry["url"],
                "encoding": "external",
                "content": None,
                "offline_hint": "该规则书由外部地址提供，离线时不可读取",
            }
        try:
            content = read_document(runtime.directory, entry["path"], kind=entry["kind"])
        except DocumentReadError as exc:
            return {"ok": False, "error": str(exc), "found": False}
        if isinstance(content, bytes):
            content_value: str = base64.b64encode(content).decode("ascii")
            encoding = "base64"
        else:
            content_value = content
            encoding = "utf-8"
        return {
            "ok": True,
            "found": True,
            "plugin_id": plugin_id,
            "book": {key: value for key, value in entry.items() if key != "path"},
            "encoding": encoding,
            "content": content_value,
        }

    def sync_lorebooks(self, plugins: Mapping[str, Any], lorebook_store: Any) -> int:
        """把已启用插件的世界模板 starter_lorebook 同步到世界书库（幂等）。

        插件启用后或建插件世界游戏前调用，使世界书无需先开一把游戏即可出现。
        条目 id 用 ``{world}_plugin_{plugin_id}_{entry_id}`` 标记，便于卸载时
        精确清理；已存在的条目跳过，可安全反复调用。
        """
        if not lorebook_store:
            return 0
        total = 0
        for item in self.registry.list("world_template"):
            plugin_id = str(item.plugin_id or "")
            runtime = plugins.get(plugin_id)
            if not runtime or not runtime.config.get("enabled"):
                continue
            try:
                data = json.loads(item.path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError) as exc:
                raise ValueError(t("plugin_host.host.world_template_read_failed", path=item.path, exc=exc)) from exc
            if not isinstance(data, dict) or not data.get("world_id"):
                raise ValueError(t("plugin_host.host.world_template_missing_world_id", path=item.path))
            world_id = str(data["world_id"])
            if not lorebook_store.get_world(world_id):
                lorebook_store.create_world(
                    world_id,
                    data.get("world_name", world_id),
                    description=data.get("description", ""),
                    language=data.get("language", "zh-CN"),
                )
            for raw in data.get("starter_lorebook", []):
                if not isinstance(raw, dict) or not raw.get("id"):
                    continue
                entry_id = f"{safe_id_part(world_id)}_plugin_{safe_id_part(plugin_id)}_{safe_id_part(str(raw['id']))}"
                if lorebook_store.get_entry(entry_id):
                    continue
                entry = dict(raw)
                self._expose_packaged_portrait(entry, plugin_id)
                # Lorebook rows persist ``extensions`` only, not top-level ``portrait``.
                portrait = entry.pop("portrait", None)
                if isinstance(portrait, dict):
                    raw_ext = entry.get("extensions")
                    extensions = dict(raw_ext) if isinstance(raw_ext, dict) else {}
                    raw_dice = extensions.get("diceframe")
                    dice = dict(raw_dice) if isinstance(raw_dice, dict) else {}
                    dice["portrait"] = portrait
                    extensions["diceframe"] = dice
                    entry["extensions"] = extensions
                entry["id"] = entry_id
                entry["world_id"] = world_id
                entry["source_plugin"] = plugin_id
                lorebook_store.add_entry(entry)
                total += 1
        return total
