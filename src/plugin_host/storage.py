"""Plugin manifest loading, package inspection, config/receipt/metadata persistence."""

from __future__ import annotations

import hashlib
import json
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from src.localization.messages import t

from . import manifest_validation, package_io
from .contributions import ContributionDeclarationError, validate_manifest_contributions
from .models import PluginRuntime
from .policy import contribution_permission_blockers, plugin_risk_level
from .package_limits import MAX_PLUGIN_PACKAGE_BYTES
from .registry import validate_contributes
from .kind_schema_versions import parse_kind_schema_versions
from .requirements import (
    parse_plugin_requirements,
    parse_ruleset_requirements,
    parse_ruleset_runtime_declaration,
)
from .support import PLUGIN_TYPE_SUPPORT, validate_content_module_profile

_PLUGIN_TYPES = set(PLUGIN_TYPE_SUPPORT)


class PluginStorage:
    """Own on-disk plugin config, secrets, install receipts, metadata, and manifest loading."""

    def __init__(
        self,
        data_dir: Path,
        plugins: Mapping[str, PluginRuntime] | Callable[[], Mapping[str, PluginRuntime]],
        *,
        extract_zip: Callable[[bytes, Path], None] = package_io._extract_zip,
        find_install_root: Callable[[Path], Path] = package_io._find_install_root,
        atomic_json: Callable[[Path, object], None] = package_io._atomic_json,
        save_install_receipt: Callable[..., None] | None = None,
    ) -> None:
        self._data_dir = data_dir
        self._plugins_source = plugins
        self._extract_zip = extract_zip
        self._find_install_root = find_install_root
        self._atomic_json = atomic_json
        self._save_install_receipt_fn = save_install_receipt

    @property
    def _plugins(self) -> Mapping[str, PluginRuntime]:
        return self._plugins_source() if callable(self._plugins_source) else self._plugins_source

    @staticmethod
    def manifest_digest(manifest: Mapping[str, Any]) -> str:
        encoded = json.dumps(
            manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def load_config(
        self, plugin_id: str, schema: dict[str, Any], *, sandbox: bool = False,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        folder = self._data_dir / plugin_id
        config = {
            key: field.get("default")
            for key, field in schema.get("properties", {}).items()
            if "default" in field and not manifest_validation.sensitive(field)
        }
        secrets_data: dict[str, str] = {}
        persisted_enabled: bool | None = None
        for filename, target in (("config.json", config), ("secrets.json", secrets_data)):
            path = folder / filename
            if path.exists():
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    target.update(loaded)
                    if filename == "config.json":
                        persisted_enabled = loaded.get("enabled") is True
        if sandbox:
            # No persisted enable authorisation means disabled, regardless of
            # whatever default the package declares.
            config["enabled"] = persisted_enabled is True
        return config, secrets_data

    def save_config(self, plugin_id: str, runtime: PluginRuntime) -> None:
        folder = self._data_dir / plugin_id
        folder.mkdir(parents=True, exist_ok=True)
        self._atomic_json(folder / "config.json", runtime.config)
        self._atomic_json(folder / "secrets.json", runtime.secrets)

    def apply_config_changes(
        self,
        plugin_id: str,
        runtime: PluginRuntime,
        changes: dict[str, Any],
    ) -> None:
        properties = runtime.schema.get("properties", {})
        new_config = dict(runtime.config)
        new_secrets = dict(runtime.secrets)
        for key, value in changes.items():
            if key not in properties:
                continue
            if manifest_validation.sensitive(properties[key]):
                if isinstance(value, dict):
                    # Public plugin details expose secrets as
                    # {"configured": true, "masked": "***xxxx"}.  If the UI
                    # saves an unchanged form, do not persist that mask object
                    # as the real secret.
                    continue
                normalized = manifest_validation.normalize_value(properties[key], value)
                if normalized:
                    new_secrets[key] = normalized
            else:
                normalized = manifest_validation.normalize_value(properties[key], value)
                new_config[key] = normalized
        manifest_validation.validate_required(runtime.schema, new_config, new_secrets)
        runtime.config, runtime.secrets = new_config, new_secrets
        self.save_config(plugin_id, runtime)

    def migrate_config(self, plugin_id: str, runtime: PluginRuntime, legacy: dict[str, Any]) -> None:
        marker = self._data_dir / plugin_id / ".migrated-v1"
        if marker.exists():
            return
        for key, value in legacy.items():
            field_schema = runtime.schema.get("properties", {}).get(key)
            if not field_schema or value in (None, ""):
                continue
            if manifest_validation.sensitive(field_schema):
                runtime.secrets[key] = str(value)
            else:
                runtime.config[key] = manifest_validation.normalize_value(field_schema, value)
        self.save_config(plugin_id, runtime)
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("1\n", encoding="ascii")

    def load_marketplace_metadata(self, plugin_id: str) -> dict[str, Any]:
        path = self._data_dir / plugin_id / "marketplace.json"
        if not path.exists():
            return {}
        loaded = json.loads(path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}

    def save_marketplace_metadata(self, plugin_id: str, metadata: dict[str, Any]) -> None:
        folder = self._data_dir / plugin_id
        folder.mkdir(parents=True, exist_ok=True)
        self._atomic_json(folder / "marketplace.json", metadata)

    def load_install_receipt(self, plugin_id: str) -> dict[str, Any]:
        path = self._data_dir / plugin_id / "install.json"
        if not path.exists():
            return {}
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return loaded if isinstance(loaded, dict) else {}

    def backfill_install_receipt(
        self,
        plugin_id: str,
        receipt: dict[str, Any] | None,
        target: Path,
    ) -> None:
        """Reconcile even an old receipt, but only for the journal's exact target.

        Failure preserves the journal for retry; never bless a changed manifest
        merely because a directory or an earlier version's receipt exists.
        """
        if not plugin_id or receipt is None:
            return
        manifest = receipt.get("manifest")
        if not isinstance(manifest, dict):
            raise ValueError("install journal manifest is invalid")
        installed = json.loads((target / "plugin.json").read_text(encoding="utf-8"))
        if (
            manifest.get("id") != plugin_id
            or not isinstance(installed, dict)
            or self.manifest_digest(installed) != self.manifest_digest(manifest)
        ):
            raise ValueError("install journal target manifest mismatch")
        expected = {
            "plugin_id": plugin_id,
            "version": str(manifest.get("version") or ""),
            "manifest_digest": self.manifest_digest(manifest),
            "artifact_hash": str(receipt.get("artifact_hash") or ""),
            "source": str(receipt.get("source") or "group-zip"),
        }
        current = self.load_install_receipt(plugin_id)
        if all(current.get(key) == value for key, value in expected.items()):
            return
        saver = self._save_install_receipt_fn or self.save_install_receipt
        saver(
            plugin_id,
            manifest,
            artifact_hash=str(receipt.get("artifact_hash") or ""),
            source=str(receipt.get("source") or "group-zip"),
        )

    def save_install_receipt(
        self,
        plugin_id: str,
        manifest: Mapping[str, Any],
        *,
        artifact_hash: str = "",
        source: str = "zip",
    ) -> None:
        folder = self._data_dir / plugin_id
        folder.mkdir(parents=True, exist_ok=True)
        resolved_dependencies: list[dict[str, str]] = []
        try:
            for requirement in parse_plugin_requirements(manifest):
                dependency = self._plugins.get(requirement["id"])
                if dependency is not None:
                    resolved_dependencies.append({
                        "id": requirement["id"],
                        "minimum_version": requirement["minimum_version"],
                        "version": str(dependency.manifest.get("version") or ""),
                    })
        except ValueError:
            # The manifest was already validated before install.  Keep receipt
            # writing fail closed if a future schema reaches this boundary.
            resolved_dependencies = []
        self._atomic_json(folder / "install.json", {
            "schema_version": 1,
            "plugin_id": plugin_id,
            "version": str(manifest.get("version") or ""),
            "manifest_digest": self.manifest_digest(manifest),
            "artifact_hash": str(artifact_hash or ""),
            "source": source,
            "resolved_dependencies": resolved_dependencies,
        })

    def load_runtime(
        self,
        plugin_dir: Path,
        *,
        require_directory_match: bool = True,
    ) -> tuple[str, PluginRuntime]:
        plugin_dir = plugin_dir.resolve()
        manifest_path = plugin_dir / "plugin.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        plugin_id = str(manifest.get("id") or "")
        if not manifest_validation.valid_plugin_id(plugin_id):
            raise ValueError(t("plugin_host.host.plugin_id_invalid"))
        if require_directory_match and plugin_dir.name != plugin_id:
            raise ValueError(t("plugin_host.host.plugin_id_dir_mismatch"))
        if int(manifest.get("schema_version", 0)) != 1:
            raise ValueError(t("plugin_host.host.manifest_schema_version_unsupported"))
        supported_versions = {
            "content_schema_version": {1, 2},
            "locale_schema_version": {1},
        }
        for field in ("content_schema_version", "locale_schema_version"):
            if field in manifest:
                try:
                    version = int(manifest[field])
                except (TypeError, ValueError) as exc:
                    raise ValueError(t("plugin_host.host.field_positive_integer", field=field)) from exc
                if version not in supported_versions[field]:
                    raise ValueError(t("plugin_host.host.field_version_unsupported", field=field, version=version))
        if "default_locale" in manifest and not str(manifest["default_locale"] or "").strip():
            raise ValueError(t("plugin_host.host.default_locale_empty"))
        plugin_type = manifest_validation.plugin_type(manifest)
        if plugin_type not in _PLUGIN_TYPES:
            raise ValueError(t("plugin_host.host.plugin_type_unsupported", plugin_type=plugin_type))
        rel_schema = str(manifest.get("config_schema") or "").replace("\\", "/").strip() or "config.schema.json"
        schema_path = (plugin_dir / rel_schema).resolve()
        manifest_validation.ensure_inside(plugin_dir, schema_path)
        if not schema_path.is_file():
            raise ValueError(t("plugin_host.host.config_schema_missing", path=rel_schema))
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(t("plugin_host.host.config_schema_invalid_json", path=rel_schema)) from exc
        manifest_validation.validate_schema(schema)
        if plugin_risk_level(manifest) == "sandbox":
            manifest_validation.validate_sandbox_config_schema(schema)
        validate_content_module_profile(manifest)
        # M01: validate the established hard runtime requirement shape before
        # any plugin config or contribution is exposed.  Resolution remains
        # with the ruleset binding owner; the host does not guess or download.
        parse_ruleset_requirements(manifest)
        parse_kind_schema_versions(manifest)
        if plugin_type == "ruleset-runtime":
            # T3：外部规则运行时声明在安装时校验一次（fail closed）；注册期
            # 同步桥会重新解析，两处语义一致。
            parse_ruleset_runtime_declaration(manifest)
        manifest_validation.validate_manifest_permissions(manifest)
        manifest_validation.validate_runtime_permissions(manifest, schema)
        contribution_validation = validate_manifest_contributions(manifest, directory=plugin_dir)
        permission_blockers = contribution_permission_blockers(manifest)
        manifest_blockers = (
            *contribution_validation.blockers, *permission_blockers,
        )
        if manifest_blockers:
            raise ContributionDeclarationError(
                t("plugin_host.host.contributions_invalid", detail=", ".join(manifest_blockers)),
                manifest_blockers,
            )
        manifest_validation.validate_entrypoint(manifest, plugin_type)
        validate_contributes(manifest, plugin_dir)
        adventure_packages = manifest_validation.validate_adventure_packages(manifest, plugin_dir)
        adventure_root, adventure_dirs = (
            adventure_packages if adventure_packages is not None else (None, ())
        )
        ruleset_catalogs = manifest_validation.validate_ruleset_catalogs(manifest, plugin_dir)
        catalog_root, catalog_dirs = (
            ruleset_catalogs if ruleset_catalogs is not None else (None, ())
        )
        rulebooks = manifest_validation.validate_rulebooks(manifest, plugin_dir)
        prebuilt_ui = manifest_validation.validate_prebuilt_ui(manifest, plugin_dir)
        return plugin_id, PluginRuntime(
            manifest,
            schema,
            plugin_dir,
            adventure_packages_root=adventure_root,
            adventure_package_directories=adventure_dirs,
            ruleset_catalogs_root=catalog_root,
            ruleset_catalog_directories=catalog_dirs,
            rulebooks=rulebooks,
            prebuilt_ui=prebuilt_ui,
        )

    def validate_package(
        self,
        payload: bytes,
        validate: Callable[[Path, dict[str, Any]], Any],
        *,
        tolerate_contribution_errors: bool = False,
    ) -> Any:
        """Extract a package and run ``validate(directory, manifest)`` inside it.

        ``tolerate_contribution_errors`` lets diagnostic tools still inspect a
        package whose contribution declarations fail the install gate: the
        raw manifest is handed to ``validate`` instead of aborting.
        """

        if not payload:
            raise ValueError(t("plugin_host.host.package_empty"))
        if len(payload) > MAX_PLUGIN_PACKAGE_BYTES:
            raise ValueError(t("plugin_host.host.package_over_20mb"))
        self._data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="plugin-validate-", dir=str(self._data_dir)) as temp_name:
            temp_dir = Path(temp_name)
            self._extract_zip(payload, temp_dir)
            source_dir = self._find_install_root(temp_dir)
            try:
                _plugin_id, runtime = self.load_runtime(source_dir, require_directory_match=False)
            except ContributionDeclarationError:
                if not tolerate_contribution_errors:
                    raise
                manifest = json.loads((source_dir / "plugin.json").read_text(encoding="utf-8"))
                return validate(source_dir, dict(manifest))
            return validate(source_dir, dict(runtime.manifest))

    def inspect_zip_manifest(self, payload: bytes) -> tuple[str, dict[str, Any]]:
        if not payload:
            raise ValueError(t("plugin_host.host.package_empty"))
        if len(payload) > MAX_PLUGIN_PACKAGE_BYTES:
            raise ValueError(t("plugin_host.host.package_over_20mb"))
        self._data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="plugin-inspect-", dir=str(self._data_dir)) as temp_name:
            temp_dir = Path(temp_name)
            self._extract_zip(payload, temp_dir)
            source_dir = self._find_install_root(temp_dir)
            plugin_id, runtime = self.load_runtime(source_dir, require_directory_match=False)
            return plugin_id, dict(runtime.manifest)
