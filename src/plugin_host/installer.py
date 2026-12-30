"""Transactional plugin package installation, group planning, uninstall, and marketplace updates."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import secrets
import shutil
import tempfile
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any, cast

from src.localization.messages import t

from . import manifest_validation
from .auth import PluginApiAuth
from .contracts import PluginManifest, PluginPublicDetail
from .contributions import explicit_contribution_permissions
from .marketplace import PluginMarketplace
from .models import PluginRuntime
from .package_limits import MAX_PLUGIN_PACKAGE_BYTES
from .policy import effective_plugin_permissions
from .registry import ContributionRegistry
from .requirements import (
    dependents_requiring,
    find_dependency_cycles,
    parse_plugin_requirements,
    plugin_version_satisfies,
    topological_order,
    validate_manifest_requirements,
    validate_plugin_replacement,
)
from .storage import PluginStorage
from .store_catalog import STORE_PREFIX, StoreSelection, invalid, validate_static_pack


class PluginInstaller:
    """Orchestrate package planning, transactional publish, rollback, uninstall, and marketplace installs."""

    def __init__(
        self,
        *,
        plugins_dir: Path,
        data_dir: Path,
        plugins: dict[str, PluginRuntime] | Callable[[], dict[str, PluginRuntime]],
        contributions: ContributionRegistry,
        marketplace: PluginMarketplace | Callable[[], PluginMarketplace],
        storage: PluginStorage,
        auth: PluginApiAuth,
        logger: logging.Logger,
        publish_lock: asyncio.Lock,
        install_locks: dict[str, asyncio.Lock],
        get_hub_client: Callable[[], Any | None],
        extract_zip: Callable[[bytes, Path], None],
        find_install_root: Callable[[Path], Path],
        rename_dir: Callable[[Path, Path], Awaitable[None]],
        recover_install_state: Callable[[], None],
        recover_group_install_journal: Callable[[], None],
        write_install_journal: Callable[..., None],
        remove_install_journal: Callable[[str], None],
        write_group_install_journal: Callable[[dict[str, Any]], None],
        get_group_install_journal_path: Callable[[], Path],
        validate_package_before_install: Callable[[Path, dict[str, Any], str], None],
        guard_package_mutation: Callable[[str, str], None],
        discover: Callable[[], list[PluginPublicDetail]],
        public_detail: Callable[[str], PluginPublicDetail],
        require_plugin: Callable[[str], PluginRuntime],
        start_plugin: Callable[[str], Awaitable[None]],
        stop_plugin: Callable[..., Awaitable[None]],
        anotify_ruleset_runtime_changed: Callable[[], Awaitable[None]],
        get_max_package_bytes: Callable[[], int] | None = None,
        save_install_receipt: Callable[..., None] | None = None,
        install_from_zip_fn: Callable[..., Awaitable[PluginPublicDetail]] | None = None,
        install_from_marketplace_fn: Callable[..., Awaitable[dict[str, Any]]] | None = None,
    ) -> None:
        self._plugins_dir = plugins_dir
        self._data_dir = data_dir
        self._plugins_source = plugins
        self._contributions = contributions
        self._marketplace_source = marketplace
        self._storage = storage
        self._auth = auth
        self._logger = logger
        self._publish_lock = publish_lock
        self._install_locks = install_locks
        self._get_hub_client = get_hub_client
        self._extract_zip = extract_zip
        self._find_install_root = find_install_root
        self._rename_dir = rename_dir
        self._recover_install_state = recover_install_state
        self._recover_group_install_journal = recover_group_install_journal
        self._write_install_journal = write_install_journal
        self._remove_install_journal = remove_install_journal
        self._write_group_install_journal = write_group_install_journal
        self._get_group_install_journal_path = get_group_install_journal_path
        self._validate_package_before_install = validate_package_before_install
        self._guard_package_mutation = guard_package_mutation
        self._discover = discover
        self._public_detail = public_detail
        self._require = require_plugin
        self._start = start_plugin
        self._stop = stop_plugin
        self._anotify_ruleset_runtime_changed = anotify_ruleset_runtime_changed
        self._get_max_package_bytes = get_max_package_bytes or (lambda: MAX_PLUGIN_PACKAGE_BYTES)
        self._save_install_receipt_fn = save_install_receipt
        self._install_from_zip_fn = install_from_zip_fn
        self._install_from_marketplace_fn = install_from_marketplace_fn

    @property
    def _plugins(self) -> dict[str, PluginRuntime]:
        return self._plugins_source() if callable(self._plugins_source) else self._plugins_source

    @property
    def _marketplace(self) -> PluginMarketplace:
        return self._marketplace_source() if callable(self._marketplace_source) else self._marketplace_source

    def plan_install_group(
        self, payloads: list[bytes], *, overwrite: bool = False,
    ) -> dict[str, Any]:
        """Validate a bounded package group without touching live state."""

        if not isinstance(payloads, list) or not payloads or len(payloads) > 32:
            raise ValueError("插件组必须是 1 到 32 个安装包")
        candidate: dict[str, tuple[PluginManifest, Path]] = {}
        temp = tempfile.TemporaryDirectory(
            prefix="plugin-group-plan-",
            dir=str(self._data_dir) if self._data_dir.exists() else None,
        )
        try:
            root = Path(temp.name)
            for index, payload in enumerate(payloads):
                if not isinstance(payload, (bytes, bytearray)) or not payload:
                    raise ValueError(f"插件组第 {index + 1} 个包为空")
                package_dir = root / str(index)
                package_dir.mkdir()
                self._extract_zip(bytes(payload), package_dir)
                source_dir = self._find_install_root(package_dir)
                plugin_id, runtime = self._storage.load_runtime(source_dir, require_directory_match=False)
                if source_dir != package_dir and source_dir.name != plugin_id:
                    raise ValueError("插件包顶层目录名必须与插件 ID 一致")
                if plugin_id in candidate:
                    raise ValueError(f"插件组包含重复 ID：{plugin_id}")
                self._validate_package_before_install(
                    source_dir, dict(runtime.manifest), "",
                )
                candidate[plugin_id] = (cast(PluginManifest, dict(runtime.manifest)), source_dir)

            manifests: dict[str, Mapping[str, Any]] = {
                plugin_id: runtime.manifest
                for plugin_id, runtime in self._plugins.items()
            }
            if not overwrite:
                duplicates = sorted(plugin_id for plugin_id in candidate if plugin_id in manifests)
                if duplicates:
                    raise ValueError(
                        "插件已存在；如需更新请启用覆盖安装：" + ", ".join(duplicates)
                    )
            manifests.update({plugin_id: manifest for plugin_id, (manifest, _path) in candidate.items()})
            graph: dict[str, list[str]] = {}
            blockers: list[dict[str, str]] = []
            candidate_registry = ContributionRegistry()
            for item in self._contributions.list():
                candidate_registry._add(item)
            for plugin_id, (_manifest, source_dir) in candidate.items():
                candidate_registry.clear_plugin(plugin_id)
                try:
                    candidate_registry.register_static_plugin(_manifest, source_dir)
                except ValueError as exc:
                    blockers.append({"plugin_id": plugin_id, "reason": str(exc)})
            for plugin_id, manifest in manifests.items():
                try:
                    requirements = parse_plugin_requirements(manifest)
                except ValueError as exc:
                    blockers.append({"plugin_id": plugin_id, "reason": str(exc)})
                    graph[plugin_id] = []
                    continue
                graph[plugin_id] = [item["id"] for item in requirements]
                for requirement in requirements:
                    dependency_id = requirement["id"]
                    dependency = manifests.get(dependency_id)
                    if dependency is None:
                        blockers.append({
                            "plugin_id": plugin_id,
                            "reason": f"missing plugin dependency: {dependency_id}",
                        })
                    elif not plugin_version_satisfies(
                        requirement["minimum_version"],
                        str(dependency.get("version") or ""),
                    ):
                        blockers.append({
                            "plugin_id": plugin_id,
                            "reason": f"plugin dependency version mismatch: {dependency_id}",
                        })
            for plugin_id in sorted(find_dependency_cycles(graph)):
                blockers.append({"plugin_id": plugin_id, "reason": "plugin dependency cycle detected"})

            for plugin_id, (manifest, _path) in candidate.items():
                if overwrite and plugin_id in self._plugins:
                    try:
                        validate_plugin_replacement(plugin_id, manifest, self._plugins)
                    except ValueError as exc:
                        blockers.append({"plugin_id": plugin_id, "reason": str(exc)})

            order = topological_order(graph)
            return {
                "ok": not blockers,
                "atomic_commit": False,
                "plugins": [
                    {
                        "id": plugin_id,
                        "version": str(manifest.get("version") or ""),
                        "candidate": plugin_id in candidate,
                    }
                    for plugin_id, manifest in sorted(manifests.items())
                ],
                "order": order,
                "blockers": blockers,
            }
        finally:
            temp.cleanup()

    def store_state(self, selection: StoreSelection) -> str:
        runtime = self._plugins.get(selection.package_id)
        receipt = self._storage.load_install_receipt(selection.package_id) if runtime is not None else {}
        return selection.state(runtime, receipt)

    def _external(self, plugin_id: str) -> bool:
        runtime = self._plugins.get(plugin_id)
        if runtime is None or runtime.source != "user":
            return False
        return str(self._storage.load_install_receipt(plugin_id).get("source", "")).startswith(STORE_PREFIX)

    async def install_store_pack(self, selection: StoreSelection, payload: bytes) -> PluginPublicDetail:
        async with self._install_lock(selection.package_id), self._publish_lock:
            self._recover_install_state()
            state = self.store_state(selection)
            if (state not in ("install", "update") or state != selection.expected_state
                    or hashlib.sha256(payload).hexdigest() != selection.sha256):
                raise invalid("changed")
            return await self.install_from_zip_locked(
                payload, overwrite=state == "update", allow_any_root=False,
                expected_plugin_type="content-pack", selection=selection,
            )

    async def install_from_zip(
        self,
        payload: bytes,
        *,
        overwrite: bool = False,
        allow_any_root: bool = False,
        expected_plugin_type: str = "",
    ) -> PluginPublicDetail:
        async with self._publish_lock:
            # 新安装前先收敛遗留 journal（与启动期相同的语义），锁内无在途事务。
            self._recover_install_state()
            return await self.install_from_zip_locked(
                payload,
                overwrite=overwrite,
                allow_any_root=allow_any_root,
                expected_plugin_type=expected_plugin_type,
            )

    async def install_from_zip_locked(
        self,
        payload: bytes,
        *,
        overwrite: bool,
        allow_any_root: bool,
        expected_plugin_type: str,
        selection: StoreSelection | None = None,
    ) -> PluginPublicDetail:
        if not payload:
            raise ValueError(t("plugin_host.host.package_empty"))
        max_bytes = self._get_max_package_bytes()
        if len(payload) > max_bytes:
            limit_mb = (max_bytes + 1024 * 1024 - 1) // (1024 * 1024)
            raise ValueError(t("plugin_host.host.package_too_large", limit_mb=limit_mb))
        self._plugins_dir.mkdir(parents=True, exist_ok=True)
        self._data_dir.mkdir(parents=True, exist_ok=True)
        was_running = False
        reset_disabled_config = False
        with tempfile.TemporaryDirectory(prefix="plugin-install-", dir=str(self._data_dir)) as temp_name:
            temp_dir = Path(temp_name)
            self._extract_zip(payload, temp_dir)
            source_dir = self._find_install_root(temp_dir)
            plugin_id, runtime = self._storage.load_runtime(source_dir, require_directory_match=False)
            if selection is not None:
                if (selection.package_id != plugin_id or selection.version != runtime.manifest.get("version")
                        or runtime.prebuilt_ui):
                    raise invalid("changed")
                validate_static_pack(dict(runtime.manifest), runtime.schema, source_dir)
                if not overwrite:
                    prev_config, prev_secrets = self._storage.load_config(plugin_id, runtime.schema)
                    if prev_config.get("enabled"):
                        runtime.config = {**prev_config, "enabled": False}
                        runtime.secrets = dict(prev_secrets)
                        reset_disabled_config = True
                if overwrite:
                    previous = self._plugins[plugin_id]
                    new_perms = (
                        set(effective_plugin_permissions(runtime.manifest, runtime.schema))
                        | set(explicit_contribution_permissions(runtime.manifest))
                    )
                    old_perms = (
                        set(effective_plugin_permissions(previous.manifest, previous.schema))
                        | set(explicit_contribution_permissions(previous.manifest))
                    )
                    if new_perms - old_perms:
                        raise invalid("changed")
            if not allow_any_root and source_dir != temp_dir and source_dir.name != plugin_id:
                raise ValueError(t("plugin_host.host.package_root_name_mismatch"))
            target_dir = (self._plugins_dir / plugin_id).resolve()
            manifest_validation.ensure_inside(self._plugins_dir, target_dir)
            if target_dir.exists() and not overwrite:
                raise ValueError(t("plugin_host.host.plugin_exists", plugin_id=plugin_id))

            # FIX-01 §3.4/§3.5：包校验与 bound-save guard 必须在任何 mutation
            # （staging/rename/元数据写入）之前完成。
            self._validate_package_before_install(
                source_dir, dict(runtime.manifest), expected_plugin_type,
            )
            validate_manifest_requirements(dict(runtime.manifest), self._plugins)
            if target_dir.exists():
                validate_plugin_replacement(plugin_id, runtime.manifest, self._plugins)
            self._contributions.validate_static_plugin(
                runtime.manifest,
                source_dir,
                replacing_plugin_id=plugin_id if target_dir.exists() else "",
            )
            if target_dir.exists():
                self._guard_package_mutation(plugin_id, "overwrite")

            staging_dir = (self._plugins_dir / f".{plugin_id}.installing-{secrets.token_hex(6)}").resolve()
            backup_dir = (self._plugins_dir / f".{plugin_id}.backup-{secrets.token_hex(6)}").resolve()
            manifest_validation.ensure_inside(self._plugins_dir, staging_dir)
            manifest_validation.ensure_inside(self._plugins_dir, backup_dir)
            journal = {
                "plugin_id": plugin_id,
                "target": str(target_dir),
                "staging": str(staging_dir),
                "backup": str(backup_dir),
                "phase": "prepared",
                "was_running": was_running,
                # receipt 重建数据：commit 后中断时恢复逻辑据此补写 install.json。
                "manifest": dict(runtime.manifest),
                "artifact_hash": hashlib.sha256(payload).hexdigest(),
                "source": selection.source if selection else "zip",
            }
            self._write_install_journal(journal, append=True)
            shutil.copytree(source_dir, staging_dir)
            try:
                journal["phase"] = "staged"
                self._write_install_journal(journal)
                if target_dir.exists():
                    if plugin_id in self._plugins:
                        current = self._plugins[plugin_id]
                        was_running = bool(current.process and current.process.returncode is None)
                        await self._stop(plugin_id, keep_enabled=True)
                    await self._rename_dir(target_dir, backup_dir)
                    journal["phase"] = "backup_moved"
                    self._write_install_journal(journal)
                await self._rename_dir(staging_dir, target_dir)
                journal["phase"] = "published"
                self._write_install_journal(journal)
                if reset_disabled_config:
                    self._storage.save_config(plugin_id, runtime)
                if backup_dir.exists():
                    shutil.rmtree(backup_dir)
                # journal 在 receipt 持久化之后才删除（见下方 with 块外），
                # 避免 commit 后中断留下 published-but-no-receipt 状态。
            except Exception:
                if target_dir.exists() and not (target_dir / "plugin.json").exists():
                    shutil.rmtree(target_dir, ignore_errors=True)
                if backup_dir.exists() and not target_dir.exists():
                    await self._rename_dir(backup_dir, target_dir)
                if staging_dir.exists():
                    shutil.rmtree(staging_dir, ignore_errors=True)
                self._discover()
                self._remove_install_journal(plugin_id)
                if was_running and plugin_id in self._plugins:
                    await self._start(plugin_id)
                raise

        self._discover()
        saver = self._save_install_receipt_fn or self._storage.save_install_receipt
        saver(
            plugin_id,
            self._plugins[plugin_id].manifest,
            artifact_hash=hashlib.sha256(payload).hexdigest(),
            source=journal["source"],
        )
        # receipt 已持久化，事务 journal 才能安全移除；恢复路径
        # (_recover_install_journal) 会在 commit 后中断时补写缺失 receipt。
        self._remove_install_journal(plugin_id)
        # A replacement can legitimately have a different manifest digest.
        # The first discover happens before the new receipt is persisted, so
        # it conservatively marks the live runtime failed.  Re-discover after
        # the receipt write to clear that transient mismatch and re-register
        # the new contributions before returning to callers.
        self._discover()
        if was_running:
            await self._start(plugin_id)
        return self._public_detail(plugin_id)

    async def install_group_from_zips(
        self, payloads: list[bytes], *, overwrite: bool = False,
    ) -> list[PluginPublicDetail]:
        """Publish a preflighted package group as one recoverable transaction."""

        async with self._publish_lock:
            # 新安装前先收敛遗留 journal（与启动期相同的语义），锁内无在途事务。
            self._recover_install_state()
            return await self.install_group_from_zips_locked(payloads, overwrite=overwrite)

    async def install_group_from_zips_locked(
        self, payloads: list[bytes], *, overwrite: bool,
    ) -> list[PluginPublicDetail]:
        plan = self.plan_install_group(payloads, overwrite=overwrite)
        if not plan.get("ok"):
            reasons = "; ".join(
                f"{item.get('plugin_id')}: {item.get('reason')}"
                for item in plan.get("blockers", [])
            )
            raise ValueError(f"插件组安装计划被拒绝：{reasons or '未知阻塞'}")
        self._plugins_dir.mkdir(parents=True, exist_ok=True)
        self._data_dir.mkdir(parents=True, exist_ok=True)
        group_id = secrets.token_hex(8)
        entries: list[dict[str, Any]] = []
        was_running: dict[str, bool] = {}
        staged_sources: list[tuple[str, Path, dict[str, Any], bytes]] = []
        try:
            with tempfile.TemporaryDirectory(prefix="plugin-group-install-", dir=str(self._data_dir)) as temp_name:
                temp_root = Path(temp_name)
                for index, payload in enumerate(payloads):
                    package_dir = temp_root / str(index)
                    package_dir.mkdir()
                    self._extract_zip(bytes(payload), package_dir)
                    source_dir = self._find_install_root(package_dir)
                    plugin_id, runtime = self._storage.load_runtime(source_dir, require_directory_match=False)
                    staged_sources.append((plugin_id, source_dir, dict(runtime.manifest), bytes(payload)))

                for plugin_id, source_dir, manifest, _payload in staged_sources:
                    staging = (self._plugins_dir / f".{plugin_id}.group-{group_id}.installing").resolve()
                    backup = (self._plugins_dir / f".{plugin_id}.group-{group_id}.backup").resolve()
                    target = (self._plugins_dir / plugin_id).resolve()
                    manifest_validation.ensure_inside(self._plugins_dir, staging)
                    manifest_validation.ensure_inside(self._plugins_dir, backup)
                    manifest_validation.ensure_inside(self._plugins_dir, target)
                    if target.exists() and not overwrite:
                        raise ValueError(f"插件 {plugin_id} 已存在；如需更新请启用覆盖安装")
                    if staging.exists() or backup.exists():
                        raise ValueError(f"插件 {plugin_id} 存在未清理的组安装现场")
                    if target.exists():
                        self._guard_package_mutation(plugin_id, "overwrite")
                    shutil.copytree(source_dir, staging)
                    installed = self._plugins.get(plugin_id)
                    process = installed.process if installed else None
                    was_running[plugin_id] = bool(process and process.returncode is None)
                    entries.append({
                        "plugin_id": plugin_id,
                        "target": str(target),
                        "staging": str(staging),
                        "backup": str(backup),
                    })
                receipt_records: list[dict[str, Any]] = [
                    {
                        "plugin_id": plugin_id,
                        "manifest": manifest,
                        "artifact_hash": hashlib.sha256(payload).hexdigest(),
                        "source": "group-zip",
                    }
                    for plugin_id, _source_dir, manifest, payload in staged_sources
                ]
                journal_record: dict[str, Any] = {
                    "schema_version": 1,
                    "group_id": group_id,
                    "entries": entries,
                    "published": [],
                    "receipts": receipt_records,
                }
                # journal 携带 receipt 重建数据：commit 后中断时恢复逻辑可补写。
                self._write_group_install_journal({**journal_record, "phase": "staged"})
                for entry in entries:
                    plugin_id = str(entry["plugin_id"])
                    target = Path(entry["target"])
                    backup = Path(entry["backup"])
                    if target.exists():
                        if was_running.get(plugin_id):
                            await self._stop(plugin_id, keep_enabled=True)
                        await self._rename_dir(target, backup)
                self._write_group_install_journal({**journal_record, "phase": "backup_moved"})
                published: list[str] = []
                for entry in entries:
                    # Write-ahead publish intent: a crash after rename must not
                    # leave a new target invisible to group rollback. All old
                    # targets have already moved to backup at this point.
                    published.append(str(entry["plugin_id"]))
                    self._write_group_install_journal({
                        **journal_record, "phase": "publishing", "published": published,
                    })
                    await self._rename_dir(Path(entry["staging"]), Path(entry["target"]))
                self._write_group_install_journal({
                    **journal_record, "phase": "published", "published": published,
                })
                for entry in entries:
                    backup = Path(entry["backup"])
                    if backup.exists():
                        shutil.rmtree(backup, ignore_errors=True)
                # receipt 必须在事务 journal 删除前持久化；进程在 commit 后
                # 中断时，_recover_group_install_journal 会按 journal 补写缺失
                # 的 receipt，避免出现 published-but-no-receipt 的不可自愈状态。
                self._discover()
                saver = self._save_install_receipt_fn or self._storage.save_install_receipt
                for record in receipt_records:
                    saver(
                        str(record["plugin_id"]),
                        record["manifest"],
                        artifact_hash=str(record["artifact_hash"]),
                        source=str(record["source"]),
                    )
                self._get_group_install_journal_path().unlink(missing_ok=True)
        except Exception:
            # Leave the journal for the next publish-lock recovery pass
            # (startup or the next locked install) after a process
            # interruption.  Do an immediate best effort recovery as well so
            # the current caller sees old packages.
            self._recover_group_install_journal()
            self._discover()
            raise

        self._discover()
        for plugin_id, running in was_running.items():
            if running:
                await self._start(plugin_id)
        return [self._public_detail(plugin_id) for plugin_id, *_ in staged_sources]

    def _install_lock(self, plugin_id: str) -> asyncio.Lock:
        lock = self._install_locks.get(plugin_id)
        if lock is None:
            lock = self._install_locks[plugin_id] = asyncio.Lock()
        return lock

    async def marketplace_plugins(self) -> dict[str, Any]:
        listing = await self._marketplace.list_plugins()
        if listing.get("ok"):
            installed = set(self._plugins)
            for item in listing.get("plugins", []):
                item["installed"] = item.get("id") in installed
                if item["installed"]:
                    current = self._plugins[item["id"]].manifest
                    item["installed_version"] = current.get("version", "")
                    metadata = self._storage.load_marketplace_metadata(item["id"])
                    item["installed_commit_sha"] = metadata.get("commit_sha", "")
                    item["installed_update_policy"] = metadata.get("update_policy", "")
                    receipt = self._storage.load_install_receipt(item["id"])
                    if self._external(item["id"]):
                        item.update(installable=False, source_conflict=True, verification_error=str(invalid("changed")))
                    item["installed_manifest_digest"] = str(receipt.get("manifest_digest") or "")
        return listing

    async def install_from_marketplace(
        self,
        plugin_id: str,
        *,
        overwrite: bool = False,
        expected_plugin_type: str = "",
    ) -> dict[str, Any]:
        async with self._install_lock(plugin_id):
            return await self._install_from_marketplace_unlocked(
                plugin_id,
                overwrite=overwrite,
                expected_plugin_type=expected_plugin_type,
            )

    async def _install_from_marketplace_unlocked(
        self,
        plugin_id: str,
        *,
        overwrite: bool = False,
        expected_plugin_type: str = "",
    ) -> dict[str, Any]:
        if self._external(plugin_id):
            raise invalid("changed")
        package = await self._marketplace.package_for_plugin(plugin_id)
        if not package.get("ok"):
            raise ValueError(str(package.get("error") or "插件市场安装失败"))
        package_plugin_id, package_manifest = self._storage.inspect_zip_manifest(package["payload"])
        market_item = package.get("plugin") if isinstance(package.get("plugin"), dict) else {}
        expected_version = str(market_item.get("version") or "")
        package_version = str(package_manifest.get("version") or "")
        if package_plugin_id != plugin_id:
            raise ValueError(t("plugin_host.host.package_id_index_mismatch"))
        if not expected_version or package_version != expected_version:
            raise ValueError(t("plugin_host.host.package_version_index_mismatch"))
        existing_metadata = self._storage.load_marketplace_metadata(plugin_id)
        commit_sha = str(market_item.get("commit_sha") or "")
        if overwrite and commit_sha and existing_metadata.get("commit_sha") == commit_sha:
            return {
                "source": package.get("source", {}),
                "marketplace": market_item,
                "up_to_date": True,
                **self._public_detail(plugin_id),
            }
        install_zip = self._install_from_zip_fn or self.install_from_zip
        detail = await install_zip(
            package["payload"],
            overwrite=overwrite,
            allow_any_root=True,
            expected_plugin_type=expected_plugin_type,
        )
        self._storage.save_marketplace_metadata(plugin_id, {
            "repository_url": market_item.get("repository_url", ""),
            "release_tag": market_item.get("release_tag", ""),
            "commit_sha": commit_sha,
            "risk_level": market_item.get("risk_level", ""),
            "update_policy": market_item.get("update_policy", "notify"),
            "approved_permissions": market_item.get("approved_permissions", []),
            "approved_release_tag": market_item.get("approved_release_tag", ""),
            "approved_commit": market_item.get("approved_commit", ""),
            "approved_artifact_sha256": market_item.get("approved_artifact_sha256", ""),
            "artifact_hash": package.get("artifact_hash", ""),
            "installed_version": package_version,
        })
        hub_client = self._get_hub_client()
        if hub_client is not None:
            hub_client.queue_download_event(
                plugin_id,
                event_id=str(package.get("hub_event_id") or secrets.token_urlsafe(18)),
                kind="install_succeeded",
                plugin_version=package_version,
                artifact_hash=str(package.get("artifact_hash") or ""),
            )
        return {"source": package.get("source", {}), "marketplace": package.get("plugin", {}), **detail}

    async def update_from_marketplace(self, plugin_id: str) -> dict[str, Any]:
        if plugin_id not in self._plugins:
            raise KeyError(t("plugin_host.host.plugin_missing", plugin_id=plugin_id))
        install_market = self._install_from_marketplace_fn or self.install_from_marketplace
        return await install_market(plugin_id, overwrite=True)

    async def auto_update_safe_plugins(self) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        install_market = self._install_from_marketplace_fn or self.install_from_marketplace
        for plugin_id in list(self._plugins):
            metadata = self._storage.load_marketplace_metadata(plugin_id)
            if self._external(plugin_id) or metadata.get("update_policy") != "automatic":
                continue
            try:
                detail = await install_market(plugin_id, overwrite=True)
                results.append({
                    "id": plugin_id,
                    "ok": True,
                    "updated": not bool(detail.get("up_to_date")),
                    "version": detail.get("version", ""),
                })
            except Exception as exc:
                self._logger.warning("声明型插件自动更新失败：%s: %s", plugin_id, exc)
                results.append({"id": plugin_id, "ok": False, "error": str(exc)})
        return results

    async def uninstall(self, plugin_id: str, *, delete_data: bool = False) -> dict[str, Any]:
        # 卸载也是 package publisher：与安装/恢复共用发布锁，避免无锁恢复
        # 把在途安装事务的 live journal 当场回滚。
        async with self._publish_lock:
            return await self.uninstall_locked(plugin_id, delete_data=delete_data)

    async def uninstall_locked(self, plugin_id: str, *, delete_data: bool = False) -> dict[str, Any]:
        runtime = self._require(plugin_id)
        if runtime.source == "builtin":
            raise ValueError(t("plugin_host.host.builtin_not_uninstallable"))
        dependents = dependents_requiring(plugin_id, self._plugins)
        if dependents:
            names = ", ".join(str(item["id"]) for item in dependents)
            raise ValueError(
                f"cannot uninstall plugin {plugin_id}; required by installed plugin(s): {names}"
            )
        # FIX-01 §3.5：删除 package bytes 前必须过 bound-save guard（与覆盖安装
        # 同一条 choke point，任何入口都绕不过）。
        self._guard_package_mutation(plugin_id, "uninstall")
        await self._stop(plugin_id)
        plugin_dir = runtime.directory.resolve()
        manifest_validation.ensure_inside(self._plugins_dir, plugin_dir)
        if plugin_dir.exists():
            shutil.rmtree(plugin_dir)
        self._contributions.clear_plugin(plugin_id)
        if delete_data:
            data_dir = (self._data_dir / plugin_id).resolve()
            manifest_validation.ensure_inside(self._data_dir, data_dir)
            if data_dir.exists():
                shutil.rmtree(data_dir)
        self._plugins.pop(plugin_id, None)
        self._auth.revoke(plugin_id)
        await self._anotify_ruleset_runtime_changed()
        return {"id": plugin_id, "uninstalled": True, "data_deleted": bool(delete_data)}
