"""Child-process lifecycle supervision, environment building, and host generation."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import secrets
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

from . import manifest_validation
from .auth import PluginApiAuth
from .capabilities import clear_runtime_capabilities, initialize_runtime_capabilities
from .contracts import AIProviderResolver, PluginStoppedCallback
from .models import PluginRuntime
from .policy import effective_plugin_permissions
from .registry import ContributionRegistry
from .runtime_protocol import (
    MAX_RPC_MESSAGE_BYTES,
    PLUGIN_PROTOCOL_VERSION,
    JsonRpcStdioClient,
)
from .storage import PluginStorage
from .support import RPC_PLUGIN_TYPES as _RPC_PLUGIN_TYPES

_RESTART_BASE_DELAY = 3.0
_RESTART_MAX_DELAY = 300.0
_RESTART_STABLE_SECONDS = 10.0

_SAFE_PARENT_ENV = {
    "COMSPEC",
    "LANG",
    "LC_ALL",
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_ARCHITEW6432",
    "TZ",
    "WINDIR",
}


class PluginProcessSupervisor:
    """Supervise non-ruleset-runtime plugin child processes and their environments.

    ``ruleset-runtime`` processes remain exclusively owned by
    ``PluginRulesetRuntimeSource`` / ``StdioRuntimeTransport``; this supervisor
    only activates their declarative state and triggers the resync listener.
    """

    def __init__(
        self,
        *,
        data_dir: Path,
        plugins: Mapping[str, PluginRuntime] | Callable[[], Mapping[str, PluginRuntime]],
        storage: PluginStorage,
        auth: PluginApiAuth,
        contributions: ContributionRegistry,
        logger: logging.Logger,
        host_generation: str,
        get_base_env: Callable[[], dict[str, str]],
        get_ai_provider_resolver: Callable[[], AIProviderResolver | None],
        get_on_plugin_stopped: Callable[[], PluginStoppedCallback | None],
        require_plugin: Callable[[str], PluginRuntime],
        register_contributions: Callable[[str, PluginRuntime], None],
        status_for_enabled: Callable[[PluginRuntime], str],
        anotify_ruleset_runtime_changed: Callable[[], Awaitable[None]],
        get_restart_delays: Callable[[], tuple[float, float, float]] | None = None,
        start_plugin: Callable[..., Awaitable[None]] | None = None,
        restart_plugin: Callable[..., Awaitable[None]] | None = None,
    ) -> None:
        self._data_dir = data_dir
        self._plugins_source = plugins
        self._storage = storage
        self._auth = auth
        self._contributions = contributions
        self._logger = logger
        self._host_generation = host_generation
        self._get_base_env = get_base_env
        self._get_ai_provider_resolver = get_ai_provider_resolver
        self._get_on_plugin_stopped = get_on_plugin_stopped
        self._require = require_plugin
        self._register_contributions = register_contributions
        self._status_for_enabled = status_for_enabled
        self._anotify_ruleset_runtime_changed = anotify_ruleset_runtime_changed
        self._get_restart_delays = get_restart_delays or (
            lambda: (_RESTART_BASE_DELAY, _RESTART_MAX_DELAY, _RESTART_STABLE_SECONDS)
        )
        self._start_plugin = start_plugin
        self._restart_plugin = restart_plugin

    @property
    def _plugins(self) -> Mapping[str, PluginRuntime]:
        return self._plugins_source() if callable(self._plugins_source) else self._plugins_source

    async def start_enabled(self) -> None:
        for plugin_id, runtime in self._plugins.items():
            if runtime.config.get("enabled") and runtime.status != "failed":
                await self.start(plugin_id)

    async def start(
        self,
        plugin_id: str,
        *,
        reset_backoff: bool = True,
        require_enabled: bool = True,
    ) -> None:
        runtime = self._require(plugin_id)
        base_delay, _max_delay, _stable_seconds = self._get_restart_delays()
        if reset_backoff:
            runtime.restart_delay_sec = base_delay
        # 启动时只拉起 enabled 的插件；前端开关用 require_enabled=False 强制启动进程。
        if require_enabled and not runtime.config.get("enabled"):
            runtime.status = "disabled"
            await self._anotify_ruleset_runtime_changed()
            return
        if runtime.process and runtime.process.returncode is None:
            runtime.status = "running"
            return
        generated = False
        for key, field_schema in runtime.schema.get("properties", {}).items():
            if (
                manifest_validation.sensitive(field_schema)
                and (field_schema.get("ui") or {}).get("generate")
                and not runtime.secrets.get(key)
            ):
                runtime.secrets[key] = secrets.token_urlsafe(24)
                generated = True
        if generated:
            self._storage.save_config(plugin_id, runtime)
        if (
            not manifest_validation.has_entrypoint(runtime.manifest)
            or manifest_validation.plugin_type(runtime.manifest) == "ruleset-runtime"
        ):
            self._register_contributions(plugin_id, runtime)
            runtime.status, runtime.error = "active", ""
            # 声明型插件没有宿主进程，"启动"就是"启用"：必须持久化，否则主程序重启后
            # 又回到 disabled，内容包/模块每次开机都要用户重新点一次启用。
            # ruleset-runtime 的进程由组合根注册表的 transport 持有（同步桥注册时
            # 拉起并探活），宿主不走 subprocess/RPC 启动路径。
            if not runtime.config.get("enabled"):
                runtime.config["enabled"] = True
                self._storage.save_config(plugin_id, runtime)
            await self._anotify_ruleset_runtime_changed()
            return
        runtime.status, runtime.error = "starting", ""
        env = self.build_process_env(plugin_id, runtime)
        self.write_host_generation(plugin_id)
        command = runtime.manifest.get("entrypoint")
        if not isinstance(command, list) or not command or not all(isinstance(item, str) for item in command):
            runtime.status, runtime.error = "failed", "entrypoint 必须是非空字符串数组"
            return
        expanded = self.expand_entrypoint(plugin_id, runtime, command)
        executable = sys.executable if expanded[0] == "{python}" else expanded[0]
        args = expanded[1:]
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        uses_rpc = manifest_validation.plugin_type(runtime.manifest) in _RPC_PLUGIN_TYPES
        if uses_rpc:
            kwargs.update({
                "stdin": asyncio.subprocess.PIPE,
                "stdout": asyncio.subprocess.PIPE,
                "limit": MAX_RPC_MESSAGE_BYTES,
            })
        try:
            runtime.process = await asyncio.create_subprocess_exec(
                executable,
                *args,
                cwd=str(runtime.directory.parent.parent),
                env=env,
                **kwargs,
            )
            if uses_rpc:
                runtime.rpc_client = JsonRpcStdioClient(runtime.process)
                initialized = await runtime.rpc_client.request(
                    "initialize",
                    {
                        "protocol_version": PLUGIN_PROTOCOL_VERSION,
                        "plugin_id": plugin_id,
                        "plugin_type": manifest_validation.plugin_type(runtime.manifest),
                    },
                    timeout=5,
                )
                initialize_runtime_capabilities(
                    manifest_validation.plugin_type(runtime.manifest),
                    runtime,
                    initialized,
                )
            runtime.started_at = time.monotonic()
            runtime.status = "running"
            self._logger.info("插件 %s 已启动，PID=%s", plugin_id, runtime.process.pid)
            runtime.monitor_task = asyncio.create_task(self.monitor_process(plugin_id, runtime.process))
            # 启动成功 = 用户要开；持久化 enabled，重启后保持开启状态。
            if not runtime.config.get("enabled"):
                runtime.config["enabled"] = True
                self._storage.save_config(plugin_id, runtime)
        except Exception as exc:
            process = runtime.process
            if process and process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=2)
                except asyncio.TimeoutError:
                    process.kill()
                    await process.wait()
            runtime.process = None
            runtime.rpc_client = None
            clear_runtime_capabilities(runtime)
            runtime.status, runtime.error = "failed", str(exc)
            self._logger.exception("插件 %s 启动失败", plugin_id)

    async def stop(self, plugin_id: str, *, keep_enabled: bool = False) -> None:
        runtime = self._require(plugin_id)
        # 用户主动关闭插件时，把 enabled 置 false 并保存，重启后不再自动拉起。
        # restart 用 keep_enabled=True 保留用户"开着"的意图，仅重启进程。
        if not keep_enabled and runtime.config.get("enabled"):
            runtime.config["enabled"] = False
            self._storage.save_config(plugin_id, runtime)
        monitor = runtime.monitor_task
        runtime.monitor_task = None
        if monitor and not monitor.done():
            monitor.cancel()
        process = runtime.process
        if process and process.returncode is None:
            runtime.status = "stopping"
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
        runtime.process = None
        runtime.rpc_client = None
        clear_runtime_capabilities(runtime)
        runtime.status = self._status_for_enabled(runtime)
        if runtime.status != "active":
            self._contributions.clear_plugin(plugin_id)
        # 用户主动停止/卸载（keep_enabled=False）时通知接线层；
        # restart/cleanup/更新走 keep_enabled=True 不触发，插件会重新拉起并重新发布。
        on_plugin_stopped = self._get_on_plugin_stopped()
        if not keep_enabled and on_plugin_stopped is not None:
            try:
                await on_plugin_stopped(plugin_id)
            except Exception:
                self._logger.exception("插件停止回调失败: %s", plugin_id)
        await self._anotify_ruleset_runtime_changed()

    async def fail_rpc_runtime(self, runtime: PluginRuntime, error: str) -> None:
        monitor = runtime.monitor_task
        runtime.monitor_task = None
        if monitor and not monitor.done():
            monitor.cancel()
        process = runtime.process
        if process and process.returncode is None:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=2)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
        runtime.process = None
        runtime.rpc_client = None
        clear_runtime_capabilities(runtime)
        runtime.status = "failed"
        runtime.error = error

    async def restart(self, plugin_id: str, *, require_enabled: bool = True) -> None:
        await self.stop(plugin_id, keep_enabled=True)
        await self.start(plugin_id, require_enabled=require_enabled)

    async def cleanup(self) -> None:
        # 宿主关闭不改变插件 enabled 状态，重启后按用户意图恢复。
        for plugin_id in list(self._plugins):
            await self.stop(plugin_id, keep_enabled=True)
        # 删除世代文件：若某插件 stop 失败残留，也能感知宿主换代立即退出并释放锁。
        for plugin_id in list(self._plugins):
            with contextlib.suppress(OSError):
                self.host_generation_path(plugin_id).unlink()

    async def restart_ai_provider_consumers(self) -> None:
        restart_fn = self._restart_plugin or self.restart
        for plugin_id, runtime in self._plugins.items():
            permissions = set(effective_plugin_permissions(runtime.manifest, runtime.schema))
            uses_ai_provider = any(
                (field_schema.get("ui") or {}).get("options_source") == "ai_providers"
                for field_schema in runtime.schema.get("properties", {}).values()
            )
            process_running = bool(runtime.process and runtime.process.returncode is None)
            if "ai.providers" in permissions and uses_ai_provider and process_running:
                await restart_fn(plugin_id, require_enabled=False)

    async def restart_api_consumers(self) -> int:
        """重启正在运行且依赖 diceframe.http 的插件，返回重启数量。"""
        restart_fn = self._restart_plugin or self.restart
        restarted = 0
        for plugin_id, runtime in self._plugins.items():
            permissions = set(effective_plugin_permissions(runtime.manifest, runtime.schema))
            process_running = bool(runtime.process and runtime.process.returncode is None)
            if "diceframe.http" in permissions and process_running:
                await restart_fn(plugin_id, require_enabled=False)
                restarted += 1
        return restarted

    def build_process_env(self, plugin_id: str, runtime: PluginRuntime) -> dict[str, str]:
        env = {key: value for key, value in os.environ.items() if key.upper() in _SAFE_PARENT_ENV}
        permissions = set(effective_plugin_permissions(runtime.manifest, runtime.schema))
        if "diceframe.http" in permissions:
            api_base = self._get_base_env().get("TRPG_API_BASE")
            if api_base:
                env["TRPG_API_BASE"] = api_base
            env["TRPG_BOT_TOKEN"] = self._auth.token_for(plugin_id)
        plugin_data_dir = (self._data_dir / plugin_id / "runtime").resolve()
        manifest_validation.ensure_inside(self._data_dir, plugin_data_dir)
        plugin_data_dir.mkdir(parents=True, exist_ok=True)
        host_root = Path(__file__).resolve().parents[2]
        env.update({
            "DICEFRAME_PLUGIN_ID": plugin_id,
            "DICEFRAME_PLUGIN_DIR": str(runtime.directory.resolve()),
            "DICEFRAME_APP_ROOT": str(host_root),
            "DICEFRAME_PLUGIN_DATA_DIR": str(plugin_data_dir),
            "TRPG_PARENT_PID": str(os.getpid()),
            "DICEFRAME_PLUGIN_PROTOCOL": str(PLUGIN_PROTOCOL_VERSION),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        })
        if manifest_validation.plugin_type(runtime.manifest) in _RPC_PLUGIN_TYPES:
            env["PYTHONPATH"] = os.pathsep.join((
                str(host_root),
                str(runtime.directory.parent.parent.resolve()),
            ))
        else:
            # 非 RPC 插件（如 channel-adapter）通过 python -m 运行，cwd 是主程序根，
            # 能 import 主程序的 src/。拆离成独立仓库后，插件代码在 plugins/<id>/src/，
            # 需要把插件目录加进 PYTHONPATH 才能被入口找到；保留主程序根以访问 bridge_core。
            env["PYTHONPATH"] = os.pathsep.join((
                str(host_root),
                str(runtime.directory.resolve()),
            ))
        for key, field_schema in runtime.schema.get("properties", {}).items():
            env_name = str((field_schema.get("ui") or {}).get("env") or "")
            if not env_name:
                continue
            value = (
                runtime.secrets.get(key, "")
                if manifest_validation.sensitive(field_schema)
                else runtime.config.get(key, field_schema.get("default"))
            )
            env[env_name] = (
                json.dumps(value, ensure_ascii=False)
                if isinstance(value, list)
                else str(value).lower()
                if isinstance(value, bool)
                else str(value or "")
            )
        self.inject_ai_provider_env(runtime, env, permissions)
        return env

    def inject_ai_provider_env(
        self,
        runtime: PluginRuntime,
        env: dict[str, str],
        permissions: set[str],
    ) -> None:
        resolver = self._get_ai_provider_resolver()
        if "ai.providers" not in permissions or resolver is None:
            return
        for key, field_schema in runtime.schema.get("properties", {}).items():
            ui = field_schema.get("ui") or {}
            if ui.get("options_source") != "ai_providers":
                continue
            provider_ref = str(runtime.config.get(key) or "").strip()
            if not provider_ref:
                continue
            try:
                provider = resolver(provider_ref)
            except Exception:
                self._logger.exception("解析插件 AI 服务商失败: %s", provider_ref)
                continue
            if not isinstance(provider, dict):
                continue
            required_format = str(ui.get("api_format") or "").strip().lower()
            provider_format = str(provider.get("api_format") or "openai").strip().lower()
            if required_format and provider_format != required_format:
                continue
            for ui_key, provider_key in (
                ("provider_base_url_env", "base_url"),
                ("provider_api_key_env", "api_key"),
                ("provider_api_format_env", "api_format"),
            ):
                env_name = str(ui.get(ui_key) or "").strip()
                if env_name:
                    env[env_name] = str(provider.get(provider_key) or "")

    def expand_entrypoint(self, plugin_id: str, runtime: PluginRuntime, command: list[str]) -> list[str]:
        data_dir = (self._data_dir / plugin_id / "runtime").resolve()
        replacements = {
            "{plugin_dir}": str(runtime.directory.resolve()),
            "{data_dir}": str(data_dir),
        }
        expanded: list[str] = []
        for item in command:
            value = item
            for marker, replacement in replacements.items():
                value = value.replace(marker, replacement)
            expanded.append(value)
        return expanded

    def host_generation_path(self, plugin_id: str) -> Path:
        return (self._data_dir / plugin_id / "runtime" / ".host-generation").resolve()

    def write_host_generation(self, plugin_id: str) -> None:
        """把本宿主进程的世代标识原子写入插件 runtime 目录。"""
        path = self.host_generation_path(plugin_id)
        manifest_validation.ensure_inside(self._data_dir, path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".host-generation.{os.getpid()}.tmp")
        tmp.write_text(self._host_generation + "\n", encoding="ascii")
        os.replace(tmp, path)

    async def monitor_process(self, plugin_id: str, process: asyncio.subprocess.Process) -> None:
        try:
            code = await process.wait()
        except asyncio.CancelledError:
            raise
        except Exception:
            self._logger.exception("插件 %s 进程监控失败", plugin_id)
            return
        runtime = self._plugins.get(plugin_id)
        if not runtime or runtime.process is not process:
            return
        alive_sec = time.monotonic() - runtime.started_at if runtime.started_at else 0.0
        if runtime.status == "stopping" or not runtime.config.get("enabled"):
            return
        runtime.status = "failed"
        runtime.error = f"插件进程已退出，code={code}"
        runtime.process = None
        runtime.rpc_client = None
        clear_runtime_capabilities(runtime)
        base_delay, max_delay, stable_seconds = self._get_restart_delays()
        if alive_sec >= stable_seconds:
            runtime.restart_delay_sec = base_delay
        delay = runtime.restart_delay_sec
        if alive_sec < stable_seconds:
            runtime.restart_delay_sec = min(runtime.restart_delay_sec * 2, max_delay)
        self._logger.warning("插件 %s 意外退出，%.0f 秒后尝试自动重启，code=%s", plugin_id, delay, code)
        await asyncio.sleep(delay)
        if (
            runtime is not None
            and self._plugins.get(plugin_id) is runtime
            and runtime.config.get("enabled")
            and runtime.status == "failed"
        ):
            start_fn = self._start_plugin or self.start
            await start_fn(plugin_id, reset_backoff=False)
