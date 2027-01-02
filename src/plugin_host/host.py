"""Manifest-driven child-process plugin host facade.

``PluginHost`` is the single public orchestration entry point for plugin
discovery, lifecycle, installation, content projection, and capability
dispatch. Internal responsibilities are delegated to narrow collaborators:

- ``PluginStorage`` (manifest/runtime loading, config/receipt/metadata I/O)
- ``PluginInstaller`` (group planning, transactional install/uninstall, marketplace)
- ``PluginProcessSupervisor`` (subprocess lifecycle, env/generation, backoff restart)
- ``PluginApiAuth`` (HTTP API token issuance, auth, stream revocation)
- ``PluginContentCatalog`` / ``ContributionRegistry`` / ``capabilities`` / ``requirements``
- ``PluginHostInstallJournalMixin`` (on-disk install journal persistence & crash recovery)
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from src.localization.messages import t
from src.net.mirrors import MirrorManager
from src.plugin_host.availability_scope import (
    AVAILABILITY_GLOBAL,
    AvailabilityScopeStore,
)
from src.version import needs_core_update

from . import manifest_validation, package_io
from .auth import PluginApiAuth
from .capabilities import (
    _BRIDGE_IMAGE_SUFFIXES,
    _MAX_BRIDGE_IMAGE_BYTES,
    apply_runtime_bridge_extensions,
    call_runtime_provider,
    call_runtime_tool,
    find_provider_plugin,
    list_runtime_bridge_extensions,
    list_runtime_tools,
    resolve_bridge_asset_path,
)
from .content import PluginContentCatalog
from .contracts import (
    AIProviderResolver,
    ListedBridgeExtensionDescriptor,
    ListedToolDescriptor,
    PluginContributionView,
    PluginPublicDetail,
    PluginStoppedCallback,
)
from .store_catalog import StoreSelection
from .install_journal import PluginHostInstallJournalMixin
from .installer import PluginInstaller
from .marketplace import PluginMarketplace
from .models import PluginRuntime
from .package_limits import MAX_PLUGIN_PACKAGE_BYTES
from .contributions import validate_manifest_contributions
from .policy import (
    PERMISSION_DETAILS,
    PERMISSION_MESSAGE_KEYS,
    effective_plugin_permissions,
    plugin_risk_level,
    sandbox_confirm_given,
    sandbox_enable_confirmation_required,
    sandbox_runtime_available,
    strip_sandbox_confirmation,
)
from .registry import ContributionRegistry
from .requirements import (
    build_dependency_plan,
    compare_plugin_versions,
    dependents_requiring,
    validate_discovered_dependencies,
    validate_manifest_requirements,
    validate_plugin_replacement,
)
from .storage import PluginStorage
from .supervisor import (
    _RESTART_BASE_DELAY,
    _RESTART_MAX_DELAY,
    _RESTART_STABLE_SECONDS,
    _SAFE_PARENT_ENV,
    PluginProcessSupervisor,
)
from .support import (
    PLUGIN_TYPE_SUPPORT,
    RPC_PLUGIN_TYPES as _RPC_PLUGIN_TYPES,
    plugin_type_support,
)

# 插件自动更新总开关。默认关闭：商店只提醒有新版，用户手动点更新。
# 保留自动更新的实现骨架，将来要恢复时把此值改为 True 即可。
_PLUGIN_AUTO_UPDATE_ENABLED = False

# FIX-01 §3.3/§3.4：安装事务内的包校验钩子。签名 ``(plugin_dir, manifest) -> None``，
# 有 blocker 时抛 ValueError；宿主在**任何 mutation 之前**调用它（依赖倒置）。
PackageValidator = Callable[[Path, dict[str, Any]], None]
# FIX-01 §3.5：破坏性 package 操作 guard。签名 ``(plugin_id, action) -> None``，
# 被绑定的存档引用时抛 ValueError（实现方决定哪些 plugin_type 受保护）。
ContentModuleGuard = Callable[[str, str], None]
_PLUGIN_TYPES = set(PLUGIN_TYPE_SUPPORT)

__all__ = [
    "ContentModuleGuard",
    "PackageValidator",
    "PluginHost",
    "_BRIDGE_IMAGE_SUFFIXES",
    "_MAX_BRIDGE_IMAGE_BYTES",
    "_PLUGIN_AUTO_UPDATE_ENABLED",
    "_PLUGIN_TYPES",
    "_RESTART_BASE_DELAY",
    "_RESTART_MAX_DELAY",
    "_RESTART_STABLE_SECONDS",
    "_RPC_PLUGIN_TYPES",
    "_SAFE_PARENT_ENV",
    "_rename_dir_with_retry",
]


async def _rename_dir_with_retry(src: Path, dst: Path, *, attempts: int = 3, delay: float = 0.3) -> None:
    """重命名目录；Windows 下杀毒软件实时扫描可能短暂锁定目录，失败时小间隔重试。"""
    for attempt in range(1, attempts + 1):
        try:
            src.rename(dst)
            return
        except OSError:
            if attempt >= attempts:
                raise
            await asyncio.sleep(delay)


class PluginHost(
    PluginHostInstallJournalMixin,
):
    def __init__(
        self,
        plugins_dir: Path,
        data_dir: Path,
        *,
        builtin_dir: Path | None = None,
        base_env: dict[str, str] | None = None,
        on_plugin_stopped: PluginStoppedCallback | None = None,
        hub_client: Any | None = None,
        ai_provider_resolver: AIProviderResolver | None = None,
        package_validator: PackageValidator | None = None,
        content_module_guard: ContentModuleGuard | None = None,
        proxy_url: str | Callable[[], str] = "",
    ) -> None:
        self.builtin_dir = builtin_dir
        self.plugins_dir = plugins_dir
        self.data_dir = data_dir
        self.base_env = base_env or {}
        # 接线层注入：插件被真正停止/卸载时（keep_enabled=False）回调，用于释放隧道发布。
        self._on_plugin_stopped = on_plugin_stopped
        # 接线层注入（FIX-01 §3.3/§3.5）：安装事务内的包校验与破坏性操作 guard。
        # 宿主只按契约调用，不认识 game/module 语义（依赖倒置，不是第二 authority）。
        self._package_validator = package_validator
        self._content_module_guard = content_module_guard
        self.plugins: dict[str, PluginRuntime] = {}
        self.logger = logging.getLogger("trpg.plugins")
        self.mirrors = MirrorManager(
            self.data_dir / "_marketplace" / "mirrors.json",
            proxy_url=proxy_url,
        )
        self.hub_client = hub_client
        self._ai_provider_resolver = ai_provider_resolver
        self.marketplace = PluginMarketplace(
            self.mirrors,
            hub_client=hub_client,
            cache_path=self.data_dir / "_marketplace" / "catalog-cache.json",
        )
        self.contributions = ContributionRegistry()
        self.content = PluginContentCatalog(self.contributions, self.logger)
        # B05: host-owned availability scopes (default global for every package).
        self._availability_scopes = AvailabilityScopeStore(
            self.data_dir / "availability_scopes.json",
        )
        self._api_tokens: dict[str, str] = {}
        self._install_locks: dict[str, asyncio.Lock] = {}
        # Every package publisher shares one group recovery journal. Serialize
        # group and single-package publication, including awaits in stop/start.
        self._package_publish_lock = asyncio.Lock()
        self._auto_update_task: asyncio.Task[Any] | None = None
        # 宿主世代标识：每个主进程实例一个随机值。spawn 插件前写入插件 runtime 目录，
        # 插件进程启动时捕获并轮询；主进程被重启（含 os.execv 保 PID 重启）后重新生成，
        # 旧插件进程读到世代变化/缺失即退出，避免孤儿进程残留导致开关状态与真实进程不一致。
        self._host_generation = secrets.token_hex(8)
        # Bumped whenever the mechanics catalog inputs change (discovery or
        # config), so the hook service can cache the parsed catalog.
        self._mechanics_revision = 0

        self._auth = PluginApiAuth(
            self.data_dir,
            lambda: self.plugins,
            lambda: self._api_tokens,
        )
        self._storage = PluginStorage(
            self.data_dir,
            lambda: self.plugins,
            extract_zip=lambda payload, target_dir: self._extract_zip(payload, target_dir),
            find_install_root=lambda temp_dir: self._find_install_root(temp_dir),
            atomic_json=lambda path, value: self._atomic_json(path, value),
            save_install_receipt=lambda plugin_id, manifest, artifact_hash="", source="zip": self._save_install_receipt(
                plugin_id, manifest, artifact_hash=artifact_hash, source=source,
            ),
        )
        self._supervisor = PluginProcessSupervisor(
            data_dir=self.data_dir,
            plugins=lambda: self.plugins,
            storage=self._storage,
            auth=self._auth,
            contributions=self.contributions,
            logger=self.logger,
            host_generation=self._host_generation,
            get_base_env=lambda: self.base_env,
            get_ai_provider_resolver=lambda: self._ai_provider_resolver,
            get_on_plugin_stopped=lambda: self._on_plugin_stopped,
            require_plugin=self._require,
            register_contributions=self._register_contributions,
            status_for_enabled=self._status_for_enabled,
            anotify_ruleset_runtime_changed=lambda: self._anotify_ruleset_runtime_changed(),
            get_restart_delays=lambda: (_RESTART_BASE_DELAY, _RESTART_MAX_DELAY, _RESTART_STABLE_SECONDS),
            start_plugin=lambda plugin_id, reset_backoff=True, require_enabled=True: self.start(
                plugin_id, reset_backoff=reset_backoff, require_enabled=require_enabled,
            ),
            restart_plugin=lambda plugin_id, require_enabled=True: self.restart(
                plugin_id, require_enabled=require_enabled,
            ),
        )
        self._installer = PluginInstaller(
            plugins_dir=self.plugins_dir,
            data_dir=self.data_dir,
            builtin_dir=self.builtin_dir,
            plugins=lambda: self.plugins,
            contributions=self.contributions,
            marketplace=lambda: self.marketplace,
            storage=self._storage,
            auth=self._auth,
            logger=self.logger,
            publish_lock=self._package_publish_lock,
            install_locks=self._install_locks,
            get_hub_client=lambda: self.hub_client,
            extract_zip=lambda payload, target_dir: self._extract_zip(payload, target_dir),
            find_install_root=lambda temp_dir: self._find_install_root(temp_dir),
            rename_dir=lambda src, dst: _rename_dir_with_retry(src, dst),
            recover_install_state=lambda: self._recover_install_state(),
            recover_group_install_journal=lambda: self._recover_group_install_journal(),
            write_install_journal=lambda record, append=False: self._write_install_journal(record, append=append),
            remove_install_journal=lambda plugin_id: self._remove_install_journal(plugin_id),
            write_group_install_journal=lambda record: self._write_group_install_journal(record),
            get_group_install_journal_path=lambda: self._group_install_journal_path,
            validate_package_before_install=lambda plugin_dir, manifest, expected: self._validate_package_before_install(
                plugin_dir, manifest, expected,
            ),
            guard_package_mutation=lambda plugin_id, action, **kw: self._guard_package_mutation(
                plugin_id, action, **kw,
            ),
            discover=lambda: self.discover(),
            restore_builtin_plugin=lambda plugin_id: self.restore_builtin_plugin(plugin_id),
            public_detail=lambda plugin_id: self.public_detail(plugin_id),
            require_plugin=self._require,
            start_plugin=lambda plugin_id: self.start(plugin_id),
            stop_plugin=lambda plugin_id, keep_enabled=False: self.stop(plugin_id, keep_enabled=keep_enabled),
            anotify_ruleset_runtime_changed=lambda: self._anotify_ruleset_runtime_changed(),
            get_max_package_bytes=lambda: MAX_PLUGIN_PACKAGE_BYTES,
            save_install_receipt=lambda plugin_id, manifest, artifact_hash="", source="zip": self._save_install_receipt(
                plugin_id, manifest, artifact_hash=artifact_hash, source=source,
            ),
            install_from_zip_fn=lambda *args, **kwargs: self.install_from_zip(*args, **kwargs),
            install_from_marketplace_fn=lambda *args, **kwargs: self.install_from_marketplace(*args, **kwargs),
        )
        # 启动装配期无并发，收敛上次进程崩溃遗留的安装 journal；运行期恢复只在发布锁内。
        self._recover_install_state()

    def _recover_install_state(self) -> None:
        """收敛遗留的单包与组安装 journal。

        只允许在启动装配（__init__）与 `_package_publish_lock` 保护段内调用：
        journal 是在途安装事务的回滚凭据，无锁恢复会把并发安装的 live journal
        当场回滚，最坏情况删掉已还原的旧版本目录。
        """
        self._recover_group_install_journal()
        self._recover_install_journal()

    @staticmethod
    def _should_user_override_builtin(
        existing: PluginRuntime,
        candidate: PluginRuntime,
    ) -> bool:
        """Decide whether a user-installed plugin package should shadow a built-in copy.

        Policy (built-in fallback + store hot-update):
        - If the built-in copy failed to load while user copy is healthy, user wins.
        - Core compatibility is evaluated before version ordering:
          - An incompatible user copy never shadows a compatible built-in copy.
          - A compatible user copy can override an incompatible built-in copy.
        - If the user version does not parse cleanly (or versions cannot be compared), built-in wins (fail closed).
        - If user version <= built-in version, built-in wins (even if the stale user
          copy is corrupted/tampered) so app upgrades never stay pinned to an older
          user override.
        - If user version > built-in version and user failed integrity verification,
          keep the failed user runtime (fail closed instead of silently masking).
        - Otherwise only a strictly newer, core-compatible user version overrides built-in.
        """
        if existing.status == "failed" and candidate.status != "failed":
            return True
        builtin_min_app = str(existing.manifest.get("min_app_version") or "").strip()
        user_min_app = str(candidate.manifest.get("min_app_version") or "").strip()
        builtin_needs_core = needs_core_update(builtin_min_app)
        user_needs_core = needs_core_update(user_min_app)
        if user_needs_core and not builtin_needs_core:
            return False
        if builtin_needs_core and not user_needs_core:
            return True
        builtin_ver = str(existing.manifest.get("version") or "").strip()
        user_ver = str(candidate.manifest.get("version") or "").strip()
        if compare_plugin_versions(user_ver, user_ver) is None:
            return False
        cmp = compare_plugin_versions(user_ver, builtin_ver)
        if cmp is None:
            return False
        if cmp in (0, -1):
            return False
        if candidate.status == "failed":
            return True
        return cmp == 1

    def restore_builtin_plugin(self, plugin_id: str) -> bool:
        """Reload only a single built-in plugin without disturbing other live plugins."""
        if self.builtin_dir is None or not self.builtin_dir.exists():
            return False
        candidate = (self.builtin_dir / plugin_id).resolve()
        try:
            manifest_validation.ensure_inside(self.builtin_dir, candidate)
        except ValueError:
            return False
        if not (candidate / "plugin.json").is_file():
            return False
        try:
            loaded_id, runtime = self._load_runtime(candidate)
            runtime.config, runtime.secrets = self._load_config(
                loaded_id,
                runtime.schema,
                sandbox=plugin_risk_level(dict(runtime.manifest)) == "sandbox",
            )
            runtime.source = "builtin"
            runtime.has_builtin = True
            runtime.builtin_version = str(runtime.manifest.get("version") or "").strip()
            runtime.status = self._status_for_enabled(runtime)
            self.plugins[loaded_id] = runtime
        except Exception as exc:
            self.logger.exception("Failed to restore built-in plugin: %s", candidate)
            self.plugins[plugin_id] = PluginRuntime(
                {"id": plugin_id, "name": plugin_id, "version": "?", "description": "Invalid plugin manifest"},
                {"type": "object", "properties": {}},
                candidate,
                status="failed",
                error=str(exc),
                source="builtin",
                has_builtin=True,
            )
        self._validate_discovered_plugin_dependencies()
        self.contributions.clear_plugin(plugin_id)
        for pid, live_runtime in self.plugins.items():
            if live_runtime.status == "failed":
                self.contributions.clear_plugin(pid)
        restored = self.plugins.get(plugin_id)
        if restored is not None and restored.status == "active":
            self._register_contributions(plugin_id, restored)
        self._mechanics_revision += 1
        self._notify_ruleset_runtime_changed()
        return (
            restored is not None
            and restored.source == "builtin"
            and restored.status != "failed"
        )

    def discover(self) -> list[PluginPublicDetail]:
        self.plugins.clear()
        # 先内置再用户目录；同 ID 时仅当用户版本严格高于内置（且兼容当前核心）
        # 才覆盖内置，防止主程序升级后仍被旧版用户覆盖包钉死。
        for source, base_dir in (("builtin", self.builtin_dir), ("user", self.plugins_dir)):
            if base_dir is None or not base_dir.exists():
                continue
            for manifest_path in sorted(base_dir.glob("*/plugin.json")):
                try:
                    plugin_id, runtime = self._load_runtime(manifest_path.parent)
                    runtime.config, runtime.secrets = self._load_config(
                        plugin_id,
                        runtime.schema,
                        sandbox=plugin_risk_level(dict(runtime.manifest)) == "sandbox",
                    )
                    runtime.source = source
                    runtime.status = self._status_for_enabled(runtime)
                    if source == "builtin":
                        runtime.has_builtin = True
                        runtime.builtin_version = str(runtime.manifest.get("version") or "").strip()
                    else:
                        # install.json 仅属于用户目录安装的包；绝不能拿旧用户安装
                        # receipt 的摘要去校验内置插件清单。
                        receipt = self._load_install_receipt(plugin_id)
                        expected_digest = str(receipt.get("manifest_digest") or "").strip().lower()
                        if expected_digest and expected_digest != self._manifest_digest(runtime.manifest):
                            runtime.status = "failed"
                            runtime.error = "installed manifest digest mismatch"
                    existing = self.plugins.get(plugin_id)
                    if source == "user" and existing is not None and existing.source == "builtin":
                        builtin_ver = str(existing.manifest.get("version") or "").strip()
                        if self._should_user_override_builtin(existing, runtime):
                            runtime.has_builtin = True
                            runtime.builtin_version = builtin_ver
                            self.plugins[plugin_id] = runtime
                        else:
                            existing.user_override_superseded = True
                            self.logger.info(
                                "Built-in plugin %s (v%s) takes precedence over user package (v%s)",
                                plugin_id,
                                builtin_ver or "?",
                                str(runtime.manifest.get("version") or "?"),
                            )
                    else:
                        self.plugins[plugin_id] = runtime
                except Exception as exc:
                    self.logger.exception("插件加载失败: %s", manifest_path)
                    fallback_id = manifest_path.parent.name
                    existing_fallback = self.plugins.get(fallback_id)
                    if existing_fallback is None:
                        self.plugins[fallback_id] = PluginRuntime(
                            {"id": fallback_id, "name": fallback_id, "version": "?", "description": "插件清单无效"},
                            {"type": "object", "properties": {}}, manifest_path.parent,
                            status="failed", error=str(exc), source=source,
                            has_builtin=(source == "builtin"),
                        )
                    elif source == "user" and existing_fallback.source == "builtin":
                        # 若新版用户覆盖包的 plugin.json 被篡改破坏导致解析异常，
                        # 依据 install.json 记录的版本 fail-closed，避免静默降级回内置。
                        receipt = self._load_install_receipt(fallback_id)
                        receipt_ver = str(receipt.get("version") or "").strip()
                        builtin_ver = str(existing_fallback.manifest.get("version") or "").strip()
                        if compare_plugin_versions(receipt_ver, builtin_ver) == 1:
                            self.plugins[fallback_id] = PluginRuntime(
                                {"id": fallback_id, "name": fallback_id, "version": receipt_ver or "?", "description": "Invalid plugin manifest"},
                                {"type": "object", "properties": {}}, manifest_path.parent,
                                status="failed", error=str(exc), source="user",
                                has_builtin=True, builtin_version=builtin_ver,
                            )
        self._validate_discovered_plugin_dependencies()
        # Dependency failures are checked before contributions are exposed.
        self.contributions.clear()
        for plugin_id, runtime in self.plugins.items():
            if runtime.status == "active":
                self._register_contributions(plugin_id, runtime)
        # 插件集合已重建（含安装/覆盖/恢复路径），外部规则 runtime 可用性可能
        # 变化：通知组合根重同步注册表（幂等，fail closed，见同步桥）。
        self._mechanics_revision += 1
        self._notify_ruleset_runtime_changed()
        return self.list_public()

    def _validate_discovered_plugin_dependencies(self) -> None:
        validate_discovered_dependencies(self.plugins)

    def _validate_plugin_requirements_for_manifest(self, manifest: Mapping[str, Any]) -> None:
        validate_manifest_requirements(manifest, self.plugins)

    def _dependents_requiring(self, plugin_id: str) -> list[dict[str, Any]]:
        return dependents_requiring(plugin_id, self.plugins)

    def _validate_plugin_replacement(self, plugin_id: str, manifest: Mapping[str, Any]) -> None:
        validate_plugin_replacement(plugin_id, manifest, self.plugins)

    def dependency_plan(self) -> list[dict[str, Any]]:
        """Expose the installed package DAG and exact unsatisfied blockers."""
        return build_dependency_plan(self.plugins)

    def plan_install_group(
        self, payloads: list[bytes], *, overwrite: bool = False,
    ) -> dict[str, Any]:
        return self._installer.plan_install_group(payloads, overwrite=overwrite)

    def list_public(self) -> list[PluginPublicDetail]:
        return [self.public_detail(plugin_id) for plugin_id in self.plugins]

    def plugin_type_of(self, plugin_id: str) -> str:
        """返回插件类型（卸载清理等按类型 descriptor 派发用）；未知插件返回空串。"""
        runtime = self.plugins.get(plugin_id)
        return manifest_validation.plugin_type(runtime.manifest) if runtime else ""

    def _is_live(self, runtime: Any) -> bool:
        """插件此刻是否活着——前端启停开关绑的就是这个字段。"""
        if runtime.process and runtime.process.returncode is None:
            return True
        if manifest_validation.plugin_type(runtime.manifest) != "ruleset-runtime":
            return False
        return runtime.status in {"active", "running"}

    def public_detail(self, plugin_id: str) -> PluginPublicDetail:
        runtime = self._require(plugin_id)
        if runtime.process and runtime.process.returncode is not None and runtime.status == "running":
            runtime.status = "failed"
            runtime.error = f"插件进程已退出，code={runtime.process.returncode}"
        public_config = dict(runtime.config)
        for key, field_schema in runtime.schema.get("properties", {}).items():
            if manifest_validation.sensitive(field_schema):
                value = runtime.secrets.get(key, "")
                public_config[key] = {"configured": bool(value), "masked": f"***{value[-4:]}" if value else ""}
        min_app_version = str(runtime.manifest.get("min_app_version") or "").strip()
        dependency_projection: dict[str, Any] = next(
            (row for row in self.dependency_plan() if row["id"] == plugin_id),
            {"dependencies": [], "dependents": []},
        )
        contribution_validation = validate_manifest_contributions(runtime.manifest)
        declared_contributions = [
            item.to_dict() for item in contribution_validation.contributions if item.source == "explicit"
        ]
        return {
            "id": plugin_id,
            "name": runtime.manifest.get("name", plugin_id),
            "version": runtime.manifest.get("version", ""),
            "description": runtime.manifest.get("description", ""),
            "plugin_type": manifest_validation.plugin_type(runtime.manifest),
            "support": plugin_type_support(manifest_validation.plugin_type(runtime.manifest)),
            "has_entrypoint": manifest_validation.has_entrypoint(runtime.manifest),
            "enabled": bool(runtime.config.get("enabled")),
            "running": self._is_live(runtime),
            "status": runtime.status,
            "error": runtime.error,
            "schema": runtime.schema,
            "config": public_config,
            "capabilities": runtime.manifest.get("capabilities", []),
            "permissions": self._plugin_permissions(runtime),
            "permission_details": self._plugin_permission_details(runtime),
            "min_app_version": min_app_version,
            "needs_core_update": needs_core_update(min_app_version),
            "source": runtime.source,
            "has_builtin": bool(runtime.has_builtin or runtime.source == "builtin"),
            "builtin_version": runtime.builtin_version or (
                str(runtime.manifest.get("version") or "") if runtime.source == "builtin" else ""
            ),
            "tool_ui": str(runtime.manifest.get("tool_ui") or "").strip(),
            "tools": [dict(tool) for tool in runtime.tools],
            "bridge_extensions": [dict(extension) for extension in runtime.bridge_extensions],
            "contributions": [item.to_dict() for item in self.contributions.list() if item.plugin_id == plugin_id],
            "declared_contributions": declared_contributions,
            "trust_tier": contribution_validation.trust_tier,
            "risk_level": plugin_risk_level(dict(runtime.manifest)),
            "docs": runtime.manifest.get("docs", ""),
            "dependencies": dependency_projection["dependencies"],
            "dependents": dependency_projection["dependents"],
        }

    def list_contributions(self, kind: str = "") -> list[PluginContributionView]:
        return [item.to_dict() for item in self.contributions.list(kind)]

    @property
    def mechanics_revision(self) -> int:
        """Monotonic counter of catalog-affecting host state changes (L3c)."""

        return self._mechanics_revision

    def mechanics_sources(self, *, include_explicit_only: bool = False) -> tuple[Any, ...]:
        """Public read-only source view for the mechanics catalog (L3c/D04).

        Returns neutral ``MechanicsSource`` descriptors.  By default only
        ``global``-scope packages are included so legacy/unscoped callers never
        see ``explicit_games_only`` candidates; explicit per-game resolvers opt
        in with ``include_explicit_only=True`` and slice to the game's closure.
        """

        from .mechanics.catalog import MechanicsSource

        rows = []
        for plugin_id, runtime in sorted(self.plugins.items()):
            scope = self._availability_scopes.scope_of(plugin_id)
            if not include_explicit_only and scope != AVAILABILITY_GLOBAL:
                continue
            rows.append(
                MechanicsSource(
                    plugin_id=plugin_id,
                    directory=runtime.directory,
                    manifest=dict(runtime.manifest),
                    enabled=runtime.config.get("enabled") is True,
                    availability_scope=scope,
                )
            )
        return tuple(rows)

    def list_tools(self) -> list[ListedToolDescriptor]:
        return list_runtime_tools(self.plugins)

    async def call_tool(
        self,
        plugin_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        runtime = self._require(plugin_id)
        return await call_runtime_tool(
            runtime,
            tool_name,
            arguments,
            context=context,
            on_protocol_error=self._fail_rpc_runtime,
        )

    def find_provider(self, capability: str) -> str | None:
        """返回当前运行中、声明了指定 capability 的 provider 插件 id。"""
        return find_provider_plugin(self.plugins, capability)

    async def call_provider(
        self,
        plugin_id: str,
        capability: str,
        method_alias: str,
        arguments: dict[str, Any],
        *,
        timeout: float = 120.0,
    ) -> dict[str, Any]:
        runtime = self._require(plugin_id)
        return await call_runtime_provider(
            plugin_id,
            runtime,
            capability,
            method_alias,
            arguments,
            timeout=timeout,
            on_protocol_error=self._fail_rpc_runtime,
        )

    def list_bridge_extensions(self) -> list[ListedBridgeExtensionDescriptor]:
        return list_runtime_bridge_extensions(self.plugins)

    async def apply_bridge_extensions(self, stage: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await apply_runtime_bridge_extensions(
            self.plugins,
            stage,
            payload,
            asset_resolver=self.bridge_asset_path,
            on_protocol_error=self._fail_rpc_runtime,
            logger=self.logger,
        )

    def bridge_asset_path(self, plugin_id: str, relative_path: str) -> Path:
        runtime = self._require(plugin_id)
        return resolve_bridge_asset_path(self.data_dir, plugin_id, runtime, relative_path)

    def contribution_path(self, kind: str, key: str) -> Path | None:
        return self.content.contribution_path(kind, key)

    def load_world_template(self, world_id: str, language: str = "") -> dict[str, Any] | None:
        return self.content.load_world_template(world_id, language)

    def load_rule_template(self, rule_id: str, language: str = "", *, plugin_id: str = "") -> dict[str, Any] | None:
        return self.content.load_rule_template(rule_id, language, plugin_id=plugin_id)

    def expose_scene_image(self, data: dict[str, Any], plugin_id: str) -> dict[str, Any]:
        return self.content.expose_scene_image(data, plugin_id)

    def list_themes(self) -> list[dict[str, Any]]:
        return self.content.list_themes()

    def list_map_assets(self, world_id: str = "") -> dict[str, list[dict[str, Any]]]:
        return self.content.list_map_assets(world_id)

    def list_voice_profiles(self) -> list[dict[str, Any]]:
        return self.content.list_voice_profiles()

    def list_content_resources(
        self,
        kind: str = "",
        *,
        world_id: str = "",
        rule_id: str = "",
        language: str = "",
    ) -> dict[str, list[dict[str, Any]]]:
        return self.content.list_content_resources(kind, world_id=world_id, rule_id=rule_id, language=language)

    def get_content_resource(self, kind: str, key: str, *, plugin_id: str = "", language: str = "") -> dict[str, Any] | None:
        return self.content.get_content_resource(kind, key, plugin_id=plugin_id, language=language)

    def public_asset_path(self, plugin_id: str, relative_path: str) -> Path:
        runtime = self._require(plugin_id)
        return self.content.public_asset_path(plugin_id, relative_path, runtime.directory)

    def prebuilt_ui_asset_path(self, plugin_id: str, relative_path: str) -> Path:
        return self.content.prebuilt_ui_asset_path(self._require(plugin_id), relative_path)

    def prebuilt_ui_descriptor(self, plugin_id: str) -> dict[str, Any]:
        return self.content.prebuilt_ui_descriptor(plugin_id, self._require(plugin_id))

    def read_docs(self, plugin_id: str, *, locale: str = "") -> dict[str, Any]:
        return self.content.read_docs(self._require(plugin_id), locale=locale)

    def list_rulebooks(self, plugin_id: str, *, viewer_is_gm: bool = False) -> dict[str, Any]:
        return self.content.list_rulebooks(plugin_id, self._require(plugin_id), viewer_is_gm=viewer_is_gm)

    def read_rulebook(
        self, plugin_id: str, book_id: str, *, viewer_is_gm: bool = False,
    ) -> dict[str, Any]:
        return self.content.read_rulebook(plugin_id, self._require(plugin_id), book_id, viewer_is_gm=viewer_is_gm)

    def sync_lorebooks(self, lorebook_store: Any) -> int:
        return self.content.sync_lorebooks(self.plugins, lorebook_store)

    def set_package_hooks(
        self,
        *,
        package_validator: PackageValidator | None = None,
        content_module_guard: ContentModuleGuard | None = None,
    ) -> None:
        """Attach the composition root's install-transaction hooks (FIX-01 §3.3/§3.5)."""
        self._package_validator = package_validator
        self._content_module_guard = content_module_guard

    def set_ruleset_runtime_listener(self, listener: Callable[[], None] | None) -> None:
        """T3 组合根接线点：影响外部规则 runtime 可用性的插件变更后通知重同步。"""
        self._ruleset_runtime_listener = listener

    def _notify_ruleset_runtime_changed(self) -> None:
        listener = getattr(self, "_ruleset_runtime_listener", None)
        if listener is None:
            return
        try:
            listener()
        except Exception:
            self.logger.exception("外部规则 runtime 注册表重同步失败")

    async def _anotify_ruleset_runtime_changed(self) -> None:
        """异步路径的注册表重同步：探活 RPC 卸到工作线程（P1-04）。"""
        # Plugin lifecycle transitions (uninstall, stop, crash) may remove or
        # invalidate mechanics packages; always bump the catalog revision.
        self._mechanics_revision += 1
        listener = getattr(self, "_ruleset_runtime_listener", None)
        if listener is None:
            return
        try:
            await asyncio.to_thread(listener)
        except Exception:
            self.logger.exception("外部规则 runtime 注册表重同步失败")

    def _guard_package_mutation(
        self,
        plugin_id: str,
        action: str,
        *,
        emergency_revoke: bool = False,
        expected_impact_fingerprint: str = "",
    ) -> None:
        """Ask the injected guard before changing/removing installed package bytes."""
        guard = self._content_module_guard
        if guard is None:
            return
        import inspect

        needs_extended = bool(emergency_revoke or expected_impact_fingerprint)
        try:
            params = inspect.signature(guard).parameters
        except (TypeError, ValueError):
            params = {}
        has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        supports_revoke = has_varkw or "emergency_revoke" in params
        supports_fp = has_varkw or "expected_impact_fingerprint" in params
        if emergency_revoke and not supports_revoke:
            raise RuntimeError("configured module guard does not support emergency_revoke")
        if expected_impact_fingerprint and not supports_fp:
            raise RuntimeError("configured module guard does not support expected_impact_fingerprint")
        if needs_extended or (supports_revoke and supports_fp):
            guard(
                str(plugin_id or ""),
                str(action),
                emergency_revoke=emergency_revoke,
                expected_impact_fingerprint=expected_impact_fingerprint,
            )
            return
        guard(str(plugin_id or ""), str(action))

    def _validate_package_before_install(
        self, plugin_dir: Path, manifest: dict[str, Any], expected_plugin_type: str,
    ) -> None:
        """Run the injected package validator inside the install transaction."""
        plugin_type = str(manifest.get("plugin_type") or "")
        if expected_plugin_type and plugin_type != expected_plugin_type:
            raise ValueError(
                t("plugin_host.host.package_type_mismatch", expected_plugin_type=expected_plugin_type, actual=plugin_type or "missing")
            )
        validator = self._package_validator
        if validator is None:
            return
        validator(plugin_dir, dict(manifest))

    async def install_from_zip(
        self,
        payload: bytes,
        *,
        overwrite: bool = False,
        allow_any_root: bool = False,
        expected_plugin_type: str = "",
        expected_impact_fingerprint: str = "",
    ) -> PluginPublicDetail:
        return await self._installer.install_from_zip(
            payload,
            overwrite=overwrite,
            allow_any_root=allow_any_root,
            expected_plugin_type=expected_plugin_type,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    async def _install_from_zip_locked(
        self, payload: bytes, *, overwrite: bool, allow_any_root: bool,
        expected_plugin_type: str,
        expected_impact_fingerprint: str = "",
    ) -> PluginPublicDetail:
        return await self._installer.install_from_zip_locked(
            payload,
            overwrite=overwrite,
            allow_any_root=allow_any_root,
            expected_plugin_type=expected_plugin_type,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    async def install_group_from_zips(
        self, payloads: list[bytes], *, overwrite: bool = False,
        expected_impact_fingerprint: str = "",
        expected_impact_fingerprints: Mapping[str, str] | None = None,
    ) -> list[PluginPublicDetail]:
        return await self._installer.install_group_from_zips(
            payloads, overwrite=overwrite,
            expected_impact_fingerprint=expected_impact_fingerprint,
            expected_impact_fingerprints=expected_impact_fingerprints,
        )

    async def _install_group_from_zips_locked(
        self, payloads: list[bytes], *, overwrite: bool,
        expected_impact_fingerprint: str = "",
        expected_impact_fingerprints: Mapping[str, str] | None = None,
    ) -> list[PluginPublicDetail]:
        return await self._installer.install_group_from_zips_locked(
            payloads, overwrite=overwrite,
            expected_impact_fingerprint=expected_impact_fingerprint,
            expected_impact_fingerprints=expected_impact_fingerprints,
        )

    def force_disable_plugin(self, plugin_id: str) -> None:
        """Persist ``enabled=False`` overriding any schema default (BL-4 high-trust guard)."""

        runtime = self.plugins.get(str(plugin_id or ""))
        if runtime is None:
            return
        runtime.config["enabled"] = False
        self._storage.save_config(str(plugin_id), runtime)

    def store_state(self, selection: StoreSelection) -> str:
        return self._installer.store_state(selection)

    async def install_store_pack(
        self,
        selection: StoreSelection,
        payload: bytes,
        *,
        expected_impact_fingerprint: str = "",
    ) -> PluginPublicDetail:
        return await self._installer.install_store_pack(
            selection, payload, expected_impact_fingerprint=expected_impact_fingerprint,
        )

    async def marketplace_plugins(self) -> dict[str, Any]:
        listing = await self._installer.marketplace_plugins()
        if _PLUGIN_AUTO_UPDATE_ENABLED and (self._auto_update_task is None or self._auto_update_task.done()):
            self._auto_update_task = asyncio.create_task(self._auto_update_in_background())
        return listing

    def _install_lock(self, plugin_id: str) -> asyncio.Lock:
        return self._installer._install_lock(plugin_id)

    async def install_from_marketplace(
        self,
        plugin_id: str,
        *,
        overwrite: bool = False,
        expected_plugin_type: str = "",
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        return await self._installer.install_from_marketplace(
            plugin_id,
            overwrite=overwrite,
            expected_plugin_type=expected_plugin_type,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    async def update_from_marketplace(
        self,
        plugin_id: str,
        *,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        return await self._installer.update_from_marketplace(
            plugin_id, expected_impact_fingerprint=expected_impact_fingerprint,
        )

    async def auto_update_safe_plugins(self) -> list[dict[str, Any]]:
        return await self._installer.auto_update_safe_plugins()

    def list_mirrors(self) -> dict[str, Any]:
        return {"mirrors": self.mirrors.list()}

    def add_mirror(self, data: dict[str, Any]) -> dict[str, Any]:
        return self.mirrors.add(data)

    def update_mirror(self, mirror_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        return self.mirrors.update(mirror_id, patch)

    def delete_mirror(self, mirror_id: str) -> dict[str, Any]:
        return self.mirrors.delete(mirror_id)

    async def test_mirror(self, mirror_id: str = "") -> dict[str, Any]:
        return await self.mirrors.test(mirror_id)

    async def uninstall(
        self,
        plugin_id: str,
        *,
        delete_data: bool = False,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        detail = await self._installer.uninstall(
            plugin_id,
            delete_data=delete_data,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )
        # B05: a removed package's scope record is dropped (re-install starts
        # from the global default unless explicitly scoped again).
        self._availability_scopes.forget(plugin_id)
        return detail

    # ---- 可用范围（B05：仅供显式局可用的候选） ----

    def availability_scope(self, plugin_id: str) -> str:
        """The package's availability scope; every package defaults to global."""

        return self._availability_scopes.scope_of(plugin_id)

    def set_availability_scope(self, plugin_id: str, scope: str) -> str:
        """Opt a package into/out of explicit-games-only candidacy.

        Non-isolatable package shapes are rejected with a concrete
        explanation before the scope can affect any environment.  Callers
        must refresh content sources afterwards (the global catalog chain
        changes for explicit-only packages).
        """

        runtime = self._require(plugin_id)
        self._availability_scopes.set_scope(
            plugin_id, scope, manifest=dict(runtime.manifest),
        )
        # B1 (D04): bump catalog revision so mechanics/view caches invalidate immediately.
        self._mechanics_revision += 1
        return self.availability_scope(plugin_id)

    def global_scope_plugins(self) -> list[Any]:
        """Runtimes that still participate in the legacy global environment."""

        return [
            runtime for plugin_id, runtime in self.plugins.items()
            if self._availability_scopes.scope_of(plugin_id) == AVAILABILITY_GLOBAL
        ]

    async def _uninstall_locked(
        self,
        plugin_id: str,
        *,
        delete_data: bool = False,
        expected_impact_fingerprint: str = "",
    ) -> dict[str, Any]:
        return await self._installer.uninstall_locked(
            plugin_id,
            delete_data=delete_data,
            expected_impact_fingerprint=expected_impact_fingerprint,
        )

    async def start_enabled(self) -> None:
        for plugin_id, runtime in self.plugins.items():
            if not runtime.config.get("enabled") or runtime.status == "failed":
                continue
            if plugin_risk_level(dict(runtime.manifest)) == "sandbox" and not sandbox_runtime_available():
                runtime.status = "failed"
                runtime.error = t("plugin_host.host.mechanics_host_unavailable")
                continue
            await self.start(plugin_id)

    async def _auto_update_in_background(self) -> None:
        try:
            results = await self.auto_update_safe_plugins()
            updated = [item for item in results if item.get("updated")]
            self.logger.info(
                "插件商店自动更新完成：%d 个已更新，%d 个已最新",
                len(updated),
                len(results) - len(updated),
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            self.logger.exception("插件商店自动更新失败")

    async def update_config(
        self,
        plugin_id: str,
        changes: dict[str, Any],
        *,
        emergency_revoke: bool = False,
        expected_impact_fingerprint: str = "",
        enforce_guard: bool = False,
    ) -> PluginPublicDetail:
        async with self._package_publish_lock:
            if enforce_guard and changes.get("enabled") is False:
                self._guard_package_mutation(
                    plugin_id,
                    "disable",
                    emergency_revoke=emergency_revoke,
                    expected_impact_fingerprint=expected_impact_fingerprint,
                )
            runtime = self._require(plugin_id)
            if "enabled" in changes and not isinstance(changes["enabled"], bool):
                raise ValueError(t("plugin_host.host.enabled_must_be_boolean"))
            currently_enabled = runtime.config.get("enabled") is True
            if sandbox_enable_confirmation_required(
                runtime.manifest, changes, currently_enabled=currently_enabled,
            ):
                from .mechanics.diagnostics import MechanicsRuntimeError

                if not sandbox_confirm_given(changes):
                    raise MechanicsRuntimeError(
                        "mechanics_enable_confirmation_required",
                        "enabling a sandbox mechanics plugin requires explicit confirmation",
                    )
                if not sandbox_runtime_available():
                    raise MechanicsRuntimeError(
                        "mechanics_host_unavailable",
                        "the optional wasmtime runtime is not installed",
                    )
            changes = strip_sandbox_confirmation(changes)
            self._storage.apply_config_changes(plugin_id, runtime, changes)
            self._mechanics_revision += 1
            await self.restart(plugin_id)
            return self.public_detail(plugin_id)

    def _require_sandbox_runtime(
        self, runtime: PluginRuntime, *, require_enabled: bool = True,
    ) -> None:
        """Require the sandbox runtime and an explicitly enabled configuration."""

        if plugin_risk_level(dict(runtime.manifest)) != "sandbox":
            return
        if require_enabled and runtime.config.get("enabled") is not True:
            return
        from .mechanics.diagnostics import MechanicsRuntimeError

        if not sandbox_runtime_available():
            raise MechanicsRuntimeError(
                "mechanics_host_unavailable",
                "the optional wasmtime runtime is not installed",
            )
        if runtime.config.get("enabled") is not True:
            raise MechanicsRuntimeError(
                "mechanics_enable_confirmation_required",
                "enabling a sandbox mechanics plugin requires explicit confirmation",
            )

    async def start(self, plugin_id: str, *, reset_backoff: bool = True, require_enabled: bool = True) -> None:
        self._require_sandbox_runtime(
            self._require(plugin_id), require_enabled=require_enabled,
        )
        await self._supervisor.start(plugin_id, reset_backoff=reset_backoff, require_enabled=require_enabled)

    def _build_process_env(self, plugin_id: str, runtime: PluginRuntime) -> dict[str, str]:
        return self._supervisor.build_process_env(plugin_id, runtime)

    def _inject_ai_provider_env(
        self,
        runtime: PluginRuntime,
        env: dict[str, str],
        permissions: set[str],
    ) -> None:
        self._supervisor.inject_ai_provider_env(runtime, env, permissions)

    async def restart_ai_provider_consumers(self) -> None:
        await self._supervisor.restart_ai_provider_consumers()

    async def restart_api_consumers(self) -> int:
        return await self._supervisor.restart_api_consumers()

    def _host_generation_path(self, plugin_id: str) -> Path:
        return self._supervisor.host_generation_path(plugin_id)

    def _write_host_generation(self, plugin_id: str) -> None:
        self._supervisor.write_host_generation(plugin_id)

    def authenticate_api_token(self, token: str) -> dict[str, Any] | None:
        return self._auth.authenticate_api_token(token)

    def api_token_active(self, plugin_id: str, token_digest: str) -> bool:
        return self._auth.api_token_active(plugin_id, token_digest)

    async def stop(
        self,
        plugin_id: str,
        *,
        keep_enabled: bool = False,
        emergency_revoke: bool = False,
        expected_impact_fingerprint: str = "",
        enforce_guard: bool = False,
    ) -> None:
        if enforce_guard:
            async with self._package_publish_lock:
                self._guard_package_mutation(
                    plugin_id,
                    "stop",
                    emergency_revoke=emergency_revoke,
                    expected_impact_fingerprint=expected_impact_fingerprint,
                )
                await self._supervisor.stop(plugin_id, keep_enabled=keep_enabled)
            return
        await self._supervisor.stop(plugin_id, keep_enabled=keep_enabled)

    async def _fail_rpc_runtime(self, runtime: PluginRuntime, error: str) -> None:
        await self._supervisor.fail_rpc_runtime(runtime, error)

    async def restart(self, plugin_id: str, *, require_enabled: bool = True) -> None:
        self._require_sandbox_runtime(
            self._require(plugin_id), require_enabled=require_enabled,
        )
        await self._supervisor.restart(plugin_id, require_enabled=require_enabled)

    async def cleanup(self) -> None:
        if self._auto_update_task and not self._auto_update_task.done():
            self._auto_update_task.cancel()
        await self._supervisor.cleanup()

    async def rescan(self) -> list[PluginPublicDetail]:
        # 重新扫描会重放 discover 全量替换插件表；与安装/恢复共用发布锁，
        # 防止并发安装事务的中途（stop/sleep 让出事件循环）被扫描覆盖。
        async with self._package_publish_lock:
            await self.cleanup()
            discovered = self.discover()
            await self.start_enabled()
            return discovered

    async def _monitor_process(self, plugin_id: str, process: asyncio.subprocess.Process) -> None:
        await self._supervisor.monitor_process(plugin_id, process)

    def migrate_config(self, plugin_id: str, legacy: dict[str, Any]) -> None:
        self._storage.migrate_config(plugin_id, self._require(plugin_id), legacy)
        self._mechanics_revision += 1

    def _load_config(
        self, plugin_id: str, schema: dict[str, Any], *, sandbox: bool = False,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        return self._storage.load_config(plugin_id, schema, sandbox=sandbox)

    def _save_config(self, plugin_id: str, runtime: PluginRuntime) -> None:
        self._storage.save_config(plugin_id, runtime)

    def _load_marketplace_metadata(self, plugin_id: str) -> dict[str, Any]:
        return self._storage.load_marketplace_metadata(plugin_id)

    def _save_marketplace_metadata(self, plugin_id: str, metadata: dict[str, Any]) -> None:
        self._storage.save_marketplace_metadata(plugin_id, metadata)

    @staticmethod
    def _manifest_digest(manifest: Mapping[str, Any]) -> str:
        return PluginStorage.manifest_digest(manifest)

    def _load_install_receipt(self, plugin_id: str) -> dict[str, Any]:
        return self._storage.load_install_receipt(plugin_id)

    def _backfill_install_receipt(
        self,
        plugin_id: str,
        receipt: dict[str, Any] | None,
        target: Path,
    ) -> None:
        self._storage.backfill_install_receipt(plugin_id, receipt, target)

    def _save_install_receipt(
        self,
        plugin_id: str,
        manifest: Mapping[str, Any],
        *,
        artifact_hash: str = "",
        source: str = "zip",
    ) -> None:
        self._storage.save_install_receipt(plugin_id, manifest, artifact_hash=artifact_hash, source=source)

    def _plugin_api_token(self, plugin_id: str) -> str:
        return self._auth.token_for(plugin_id)

    def _load_runtime(self, plugin_dir: Path, *, require_directory_match: bool = True) -> tuple[str, PluginRuntime]:
        return self._storage.load_runtime(plugin_dir, require_directory_match=require_directory_match)

    def _expand_entrypoint(self, plugin_id: str, runtime: PluginRuntime, command: list[str]) -> list[str]:
        return self._supervisor.expand_entrypoint(plugin_id, runtime, command)

    def inspect_package_manifest(self, payload: bytes) -> tuple[str, dict[str, Any]]:
        """Validate a package archive and return its declared plugin identity."""
        return self._storage.inspect_zip_manifest(payload)

    def validate_package(
        self,
        payload: bytes,
        validate: Callable[[Path, dict[str, Any]], Any],
        *,
        tolerate_contribution_errors: bool = False,
    ) -> Any:
        """Extract a package and run ``validate(directory, manifest)`` inside it."""
        return self._storage.validate_package(
            payload, validate,
            tolerate_contribution_errors=tolerate_contribution_errors,
        )

    def _inspect_zip_manifest(self, payload: bytes) -> tuple[str, dict[str, Any]]:
        return self._storage.inspect_zip_manifest(payload)

    # Retain the host entry points while package_io owns the file operations.
    _extract_zip = staticmethod(package_io._extract_zip)
    package_files = staticmethod(package_io.package_files)
    _find_install_root = staticmethod(package_io._find_install_root)
    _ensure_inside = staticmethod(manifest_validation.ensure_inside)
    _atomic_json = staticmethod(package_io._atomic_json)

    def _status_for_enabled(self, runtime: PluginRuntime) -> str:
        if not runtime.config.get("enabled"):
            return "disabled"
        return "stopped" if manifest_validation.has_entrypoint(runtime.manifest) else "active"

    def _plugin_permissions(self, runtime: PluginRuntime) -> list[str]:
        return effective_plugin_permissions(runtime.manifest, runtime.schema)

    def _plugin_permission_details(self, runtime: PluginRuntime) -> list[dict[str, str]]:
        details = []
        for permission in self._plugin_permissions(runtime):
            message_key = PERMISSION_MESSAGE_KEYS.get(permission)
            description = t(message_key) if message_key else PERMISSION_DETAILS.get(permission, permission)
            details.append({"id": permission, "description": description})
        return details

    def _require(self, plugin_id: str) -> PluginRuntime:
        if plugin_id not in self.plugins:
            raise KeyError(t("plugin_host.host.plugin_missing", plugin_id=plugin_id))
        return self.plugins[plugin_id]

    def _register_contributions(self, plugin_id: str, runtime: PluginRuntime) -> None:
        self.contributions.clear_plugin(plugin_id)
        self.contributions.register_static_plugin(runtime.manifest, runtime.directory)
