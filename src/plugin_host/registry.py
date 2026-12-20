"""Plugin contribution registry for static DiceFrame plugin resources."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
import re
from collections.abc import Mapping
from typing import Any

from src.content.contracts import ResourceRef, asset_local_id, canonical_id

from .contracts import PluginContributionView, PluginManifest
from .map_validation import (
    MAP_IMAGE_KINDS,
    MAP_KINDS,
    validate_map_definition,
    validate_map_image,
    validate_map_references,
)
from .policy import effective_plugin_permissions
from .support import plugin_type_descriptor
from .theme_assets import theme_stylesheet_references, validate_theme_svg
from .theme_contract import validate_theme_extensions
from src.localization.messages import t

_IMAGE_KINDS = frozenset({"portrait_asset", "scene_image_asset", "standing_portrait"}) | MAP_IMAGE_KINDS
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_AUDIO_SUFFIXES = frozenset({".wav", ".mp3", ".ogg", ".opus", ".flac", ".m4a", ".aac"})
_THEME_ASSET_SUFFIXES = frozenset({
    ".css", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".avif",
    ".woff", ".woff2", ".ttf", ".otf",
})
_MAX_THEME_ASSET_BYTES = 2 * 1024 * 1024
_MAX_THEME_TOTAL_ASSET_BYTES = 16 * 1024 * 1024
_MAX_THEME_STYLE_BYTES = 1024 * 1024
_MAX_THEME_STYLES = 8
_THEME_STYLE_PERMISSION = "theme.style"
_VOICE_ENGINES = frozenset({"openai-compatible", "gpt-sovits", "edge-tts"})
_NAMESPACED_KINDS = MAP_KINDS | frozenset({"voice_profile", "voice_asset"})
_V2_CANONICAL_KINDS = frozenset({
    "character_template", "npc", "item", "spell", "class", "rule", "world_template",
    "world", "lorebook", "adventure",
})


@dataclass(frozen=True)
class PluginContribution:
    plugin_id: str
    plugin_name: str
    plugin_type: str
    kind: str
    key: str
    path: Path
    relative_path: str
    title: str = ""
    description: str = ""
    content_schema_version: int = 1
    default_locale: str = ""

    @property
    def ref(self) -> ResourceRef:
        # Asset paths are legacy local keys; retain the original key while
        # exposing a canonical identity for the V2 registry. Asset file names
        # are free-form author input (assets are referenced by path, not by
        # id), so their identity is auto-normalized instead of enforced.
        if self.kind.endswith("_asset"):
            local_id = asset_local_id(self.key)
        elif self.content_schema_version >= 2 and self.kind in _V2_CANONICAL_KINDS:
            local_id = canonical_id(self.key)
        else:
            local_id = re.sub(r"[^a-zA-Z0-9_-]", "_", self.key).lower().strip("_") or "asset"
        return ResourceRef(f"plugin:{self.plugin_id}", self.kind, local_id)

    def to_dict(self) -> PluginContributionView:
        return {
            "plugin_id": self.plugin_id,
            "plugin_name": self.plugin_name,
            "plugin_type": self.plugin_type,
            "kind": self.kind,
            "key": self.key,
            "path": self.relative_path,
            "title": self.title,
            "description": self.description,
        }


def _validate_theme_declaration(
    data: Mapping[str, Any],
    manifest: Mapping[str, Any],
    plugin_dir: Path,
    theme_path: Path,
) -> None:
    """v3/v4 themes may ship full stylesheets, but only with an explicit permission."""
    raw_target_ui = data.get("target_ui")
    if raw_target_ui is not None:
        normalized_target = str(raw_target_ui).strip().lower() if isinstance(raw_target_ui, str) else ""
        if normalized_target not in {"v2", "v3"}:
            raise ValueError(t(
                "plugin_host.registry.theme_extension_invalid",
                path=theme_path.relative_to(plugin_dir),
                detail="target_ui must be 'v2' or 'v3'",
            ))
    if data.get("schema_version") not in {3, 4}:
        return
    if "theme.style" not in effective_plugin_permissions(dict(manifest)):
        raise ValueError(t(
            "plugin_host.registry.theme_style_permission_required",
            path=theme_path.relative_to(plugin_dir),
        ))
    styles = data.get("styles", [])
    if not isinstance(styles, list) or len(styles) > _MAX_THEME_STYLES:
        raise ValueError(t("plugin_host.registry.theme_styles_invalid", path=theme_path.relative_to(plugin_dir)))
    for value in styles:
        if not isinstance(value, str):
            raise ValueError(t("plugin_host.registry.theme_styles_invalid", path=theme_path.relative_to(plugin_dir)))
        normalized = value.replace("\\", "/").strip().strip("/")
        candidate = PurePosixPath(normalized)
        if (
            not normalized
            or len(normalized) > 200
            or not normalized.lower().endswith(".css")
            or candidate.is_absolute()
            or any(part in {"", ".", ".."} for part in candidate.parts)
        ):
            raise ValueError(t("plugin_host.registry.theme_style_invalid", path=value))
        target = (plugin_dir / normalized).resolve()
        _ensure_inside(plugin_dir, target)
        if target.is_symlink() or not target.is_file():
            raise ValueError(t("plugin_host.registry.theme_style_missing", path=normalized))
        if target.stat().st_size > _MAX_THEME_STYLE_BYTES:
            raise ValueError(t("plugin_host.registry.theme_style_too_large", path=normalized))
    extension_error = validate_theme_extensions(data)
    if extension_error:
        raise ValueError(t(
            "plugin_host.registry.theme_extension_invalid",
            path=theme_path.relative_to(plugin_dir),
            detail=extension_error,
        ))


def _validate_theme_assets_declared(
    registered: list[PluginContribution],
) -> None:
    """Every v3 stylesheet must be a declared theme asset and reference only declared assets."""
    assets: dict[str, dict[str, PluginContribution]] = {}
    for item in registered:
        if item.kind == "theme_asset":
            assets.setdefault(item.plugin_id, {})[item.relative_path] = item
    for plugin_id, declared_assets in assets.items():
        total_bytes = sum(item.path.stat().st_size for item in declared_assets.values())
        if total_bytes > _MAX_THEME_TOTAL_ASSET_BYTES:
            raise ValueError(t(
                "plugin_host.registry.theme_assets_too_large",
                plugin_id=plugin_id,
                limit=_MAX_THEME_TOTAL_ASSET_BYTES // (1024 * 1024),
            ))
    for item in registered:
        if item.kind != "theme":
            continue
        try:
            data = json.loads(item.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict) or data.get("schema_version") not in {3, 4}:
            continue
        styles = data.get("styles")
        if not isinstance(styles, list):
            continue
        available = assets.get(item.plugin_id, {})
        for value in styles:
            normalized = str(value or "").replace("\\", "/").strip().strip("/")
            if normalized and normalized not in available:
                raise ValueError(t(
                    "plugin_host.registry.theme_style_not_declared",
                    path=normalized,
                ))
            style_item = available.get(normalized)
            if style_item is None:
                continue
            try:
                css = style_item.path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                raise ValueError(t(
                    "plugin_host.registry.theme_style_reference_invalid",
                    path=normalized,
                    detail=str(exc),
                )) from exc
            references, error = theme_stylesheet_references(css, normalized)
            if error:
                raise ValueError(t(
                    "plugin_host.registry.theme_style_reference_invalid",
                    path=normalized,
                    detail=error,
                ))
            for reference in references:
                if reference not in available:
                    raise ValueError(t(
                        "plugin_host.registry.theme_style_reference_undeclared",
                        path=normalized,
                        reference=reference,
                    ))


class ContributionRegistry:
    def __init__(self) -> None:
        self._items: list[PluginContribution] = []
        self._by_kind_key: dict[tuple[str, str], PluginContribution] = {}
        self._by_ref: dict[ResourceRef, PluginContribution] = {}
        self._ambiguous: set[tuple[str, str]] = set()

    def clear(self) -> None:
        self._items.clear()
        self._by_kind_key.clear()
        self._by_ref.clear()
        self._ambiguous.clear()

    def clear_plugin(self, plugin_id: str) -> None:
        kept = [item for item in self._items if item.plugin_id != plugin_id]
        self._items = []
        self._by_kind_key = {}
        self._by_ref = {}
        self._ambiguous = set()
        for item in kept:
            self._add(item)

    def register_static_plugin(self, manifest: Mapping[str, Any], plugin_dir: Path) -> list[PluginContribution]:
        plugin_type = str(manifest.get("plugin_type") or "")
        mapping = plugin_type_descriptor(plugin_type).get("contributes")
        if not mapping:
            return []
        contributes = manifest.get("contributes")
        if contributes is None:
            return []
        if not isinstance(contributes, dict):
            raise ValueError(t("plugin_host.registry.contributes_not_object"))

        plugin_id = str(manifest.get("id") or "")
        self.clear_plugin(plugin_id)
        registered: list[PluginContribution] = []
        try:
            for field, value in contributes.items():
                kind = mapping.get(str(field))
                if not kind:
                    raise ValueError(t("plugin_host.registry.contribution_unsupported", plugin_type=plugin_type, field=field))
                for path in _expand_contribution_paths(plugin_dir, value):
                    item = _contribution_from_path(manifest, plugin_dir, kind, path)
                    self._add(item)
                    registered.append(item)
            if any(item.kind in MAP_KINDS for item in registered):
                validate_map_references(registered, plugin_dir)
            if any(item.kind == "voice_profile" for item in registered):
                _validate_voice_references(registered, plugin_dir)
            if any(item.kind == "theme" for item in registered):
                _validate_theme_assets_declared(registered)
        except Exception:
            self.clear_plugin(plugin_id)
            raise
        return registered

    def list(self, kind: str = "") -> list[PluginContribution]:
        if not kind:
            return list(self._items)
        return [item for item in self._items if item.kind == kind]

    def validate_static_plugin(
        self, manifest: PluginManifest, plugin_dir: Path, *, replacing_plugin_id: str = "",
    ) -> None:
        """Preflight one package against the complete installed registry.

        Installation must reject cross-plugin conflicts before touching the
        live directory.  The clone keeps the real registry unchanged.
        """

        clone = ContributionRegistry()
        for item in self._items:
            clone._add(item)
        if replacing_plugin_id:
            clone.clear_plugin(str(replacing_plugin_id))
        clone.register_static_plugin(manifest, plugin_dir)

    def find(self, kind: str, key: str, *, plugin_id: str = "") -> PluginContribution | None:
        if plugin_id:
            return self._by_ref.get(ResourceRef(f"plugin:{plugin_id}", kind, key))
        if kind not in _NAMESPACED_KINDS:
            if (kind, key) in self._ambiguous:
                return None
            return self._by_kind_key.get((kind, key))
        matches = [item for item in self._items if item.kind == kind and item.key == key]
        return matches[0] if len(matches) == 1 else None

    def _add(self, item: PluginContribution) -> None:
        ref = item.ref
        if ref in self._by_ref:
            raise ValueError(t("plugin_host.registry.resource_ref_duplicate", ref=ref))
        self._by_ref[ref] = item
        lookup_key = f"{item.plugin_id}:{item.key}" if item.kind in _NAMESPACED_KINDS else item.key
        existing = self._by_kind_key.get((item.kind, lookup_key))
        if existing:
            if item.kind in {"rule", "world_template"} and existing.plugin_id != item.plugin_id:
                raise ValueError(t("plugin_host.registry.plain_id_conflict", kind=item.kind, resource_id=item.key))
            if item.kind in _NAMESPACED_KINDS:
                raise ValueError(t("plugin_host.registry.resource_id_duplicate_in_plugin", kind=item.kind, resource_id=item.key))
            if existing.plugin_id != item.plugin_id and item.content_schema_version < 2:
                raise ValueError(
                    t("plugin_host.registry.resource_conflict", kind=item.kind, resource_id=item.key, plugin_id=existing.plugin_id)
                )
            if existing.plugin_id != item.plugin_id:
                self._ambiguous.add((item.kind, item.key))
        self._items.append(item)
        self._by_kind_key[(item.kind, lookup_key)] = item


def validate_contributes(manifest: PluginManifest, plugin_dir: Path) -> None:
    registry = ContributionRegistry()
    registry.register_static_plugin(manifest, plugin_dir)


def _expand_contribution_paths(plugin_dir: Path, value: Any) -> list[Path]:
    patterns = value if isinstance(value, list) else [value]
    if not all(isinstance(pattern, str) and pattern.strip() for pattern in patterns):
        raise ValueError(t("plugin_host.registry.contributes_path_type"))
    paths: list[Path] = []
    for pattern in patterns:
        normalized = pattern.strip().replace("\\", "/")
        _validate_pattern(normalized)
        matches = sorted(plugin_dir.glob(normalized))
        for match in matches:
            resolved = match.resolve()
            _ensure_inside(plugin_dir, resolved)
            if resolved.is_file() and not resolved.is_symlink():
                paths.append(resolved)
    return paths


def _validate_pattern(pattern: str) -> None:
    candidate = Path(pattern)
    if candidate.is_absolute() or any(part in ("..", "") for part in candidate.parts):
        raise ValueError(t("plugin_host.registry.contributes_path_unsafe"))


def _contribution_from_path(
    manifest: Mapping[str, Any],
    plugin_dir: Path,
    kind: str,
    path: Path,
) -> PluginContribution:
    if kind in _IMAGE_KINDS and path.suffix.lower() not in _IMAGE_SUFFIXES:
        labels = {
            "portrait_asset": t("plugin_host.registry.label_portrait_asset"),
            "scene_image_asset": t("plugin_host.registry.label_scene_image_asset"),
            "standing_portrait": t("plugin_host.registry.label_standing_portrait"),
            "map_icon": t("plugin_host.registry.label_map_icon"),
            "map_scene": t("plugin_host.registry.label_map_scene"),
        }
        raise ValueError(t("plugin_host.registry.image_format_unsupported", label=labels[kind], path=path.relative_to(plugin_dir)))
    if kind == "voice_asset" and path.suffix.lower() not in _AUDIO_SUFFIXES:
        raise ValueError(t("plugin_host.registry.voice_asset_format_unsupported", path=path.relative_to(plugin_dir)))
    if kind == "theme_asset":
        if path.suffix.lower() not in _THEME_ASSET_SUFFIXES:
            raise ValueError(t("plugin_host.registry.theme_asset_format_unsupported", path=path.relative_to(plugin_dir)))
        if path.stat().st_size > _MAX_THEME_ASSET_BYTES:
            raise ValueError(t("plugin_host.registry.theme_asset_too_large", path=path.relative_to(plugin_dir)))
        if _THEME_STYLE_PERMISSION not in effective_plugin_permissions(dict(manifest)):
            raise ValueError(t(
                "plugin_host.registry.theme_asset_permission_required",
                path=path.relative_to(plugin_dir),
            ))
        if path.suffix.lower() == ".svg":
            svg_error = validate_theme_svg(path)
            if svg_error:
                raise ValueError(t(
                    "plugin_host.registry.theme_asset_svg_unsafe",
                    path=path.relative_to(plugin_dir),
                    detail=svg_error,
                ))
    if kind in {"map_icon", "map_scene"}:
        validate_map_image(kind, path, path.relative_to(plugin_dir))
    key = path.stem
    if kind in {"voice_asset", "theme_asset"}:
        key = path.relative_to(plugin_dir).as_posix()
    title = path.stem
    description = ""
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(t("plugin_host.registry.resource_json_invalid", path=path.relative_to(plugin_dir))) from exc
        if not isinstance(data, dict):
            raise ValueError(t("plugin_host.registry.resource_not_object", path=path.relative_to(plugin_dir)))
        if kind == "rule":
            key = str(data.get("rule_id") or path.stem)
            title = str(data.get("rule_name") or key)
        elif kind == "world_template":
            key = str(data.get("world_id") or path.stem)
            title = str(data.get("world_name") or key)
        elif kind == "theme":
            key = str(data.get("id") or manifest.get("id") or path.stem)
            title = str(data.get("name") or manifest.get("name") or key)
            _validate_theme_declaration(data, manifest, plugin_dir, path)
        elif kind == "character_template":
            key = str(data.get("id") or data.get("card_id") or path.stem)
            title = str(data.get("character_name") or data.get("name") or key)
        else:
            key = str(data.get("id") or path.stem)
            title = str(data.get("name") or key)
        if kind == "map_definition":
            validate_map_definition(data, path.relative_to(plugin_dir))
        elif kind == "voice_profile":
            _validate_voice_profile(data, path.relative_to(plugin_dir))
        description = str(data.get("description") or "")
    if not key.strip():
        raise ValueError(t("plugin_host.registry.resource_id_empty", path=path.relative_to(plugin_dir)))
    content_schema_version = int(manifest.get("content_schema_version", 1) or 1)
    normalized_key = key.strip()
    if content_schema_version >= 2 and kind in _V2_CANONICAL_KINDS:
        try:
            canonical = canonical_id(normalized_key)
        except ValueError as exc:
            raise ValueError(
                t("plugin_host.registry.resource_id_invalid", normalized_key=repr(normalized_key), path=path.relative_to(plugin_dir))
            ) from exc
        if canonical != normalized_key:
            raise ValueError(
                t("plugin_host.registry.resource_id_not_canonical", canonical=repr(canonical), normalized_key=repr(normalized_key))
            )
    return PluginContribution(
        plugin_id=str(manifest.get("id") or ""),
        plugin_name=str(manifest.get("name") or manifest.get("id") or ""),
        plugin_type=str(manifest.get("plugin_type") or ""),
        kind=kind,
        key=normalized_key,
        path=path,
        relative_path=path.relative_to(plugin_dir).as_posix(),
        title=title.strip(),
        description=description.strip(),
        content_schema_version=content_schema_version,
        default_locale=str(manifest.get("default_locale") or ""),
    )


def _ensure_inside(root: Path, target: Path) -> None:
    root = root.resolve()
    target = target.resolve()
    if target != root and root not in target.parents:
        raise ValueError(t("plugin_host.registry.contributes_path_outside"))


def _validate_voice_profile(data: dict[str, Any], relative_path: Path) -> None:
    if data.get("schema_version") != 1:
        raise ValueError(t("plugin_host.registry.voice_schema_version_invalid", relative_path=relative_path))
    voice_id = str(data.get("id") or "").strip()
    if not voice_id or len(voice_id) > 96:
        raise ValueError(t("plugin_host.registry.voice_id_invalid", relative_path=relative_path))
    if not str(data.get("name") or "").strip():
        raise ValueError(t("plugin_host.registry.voice_name_empty", relative_path=relative_path))
    engine = str(data.get("engine") or "").strip()
    if engine not in _VOICE_ENGINES:
        raise ValueError(t("plugin_host.registry.voice_engine_unsupported", relative_path=relative_path))
    if not str(data.get("license") or "").strip():
        raise ValueError(t("plugin_host.registry.voice_license_required", relative_path=relative_path))
    if data.get("consent") is not True:
        raise ValueError(t("plugin_host.registry.voice_consent_required", relative_path=relative_path))
    if engine in {"openai-compatible", "edge-tts"} and not str(data.get("voice_id") or "").strip():
        raise ValueError(t("plugin_host.registry.voice_voice_id_required", relative_path=relative_path))
    if engine == "gpt-sovits":
        if not str(data.get("reference_audio") or "").strip():
            raise ValueError(t("plugin_host.registry.voice_reference_audio_required", relative_path=relative_path))
        if not str(data.get("prompt_text") or "").strip():
            raise ValueError(t("plugin_host.registry.voice_transcript_required", relative_path=relative_path))


def _validate_voice_references(items: list[PluginContribution], plugin_dir: Path) -> None:
    declared_assets = {
        (item.plugin_id, item.relative_path): item
        for item in items
        if item.kind == "voice_asset"
    }
    for item in items:
        if item.kind != "voice_profile":
            continue
        data = json.loads(item.path.read_text(encoding="utf-8"))
        for field in ("reference_audio", "preview_audio"):
            raw = str(data.get(field) or "").replace("\\", "/").strip("/")
            if not raw:
                continue
            _validate_pattern(raw)
            target = (plugin_dir / raw).resolve()
            _ensure_inside(plugin_dir, target)
            asset = declared_assets.get((item.plugin_id, raw))
            if asset is None or asset.path != target:
                raise ValueError(t("plugin_host.registry.voice_reference_undeclared", field=field, raw=raw))
            if field == "reference_audio" and target.suffix.lower() != ".wav":
                raise ValueError(t("plugin_host.registry.reference_audio_not_wav", raw=raw))
