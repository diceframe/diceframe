"""Runtime capability initialization and lookup for managed plugins."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
import copy
import logging
from pathlib import Path
import time
from typing import Any, cast

from src.plugin_sdk.contracts import ProviderCapabilityDescriptor

from . import manifest_validation
from .contracts import ListedBridgeExtensionDescriptor, ListedToolDescriptor
from .descriptors import (
    BRIDGE_EXTENSION_STAGES,
    normalize_bridge_outputs,
    validate_bridge_extension_descriptors,
    validate_provider_capabilities,
    validate_tool_descriptors,
)
from .models import PluginRuntime
from .runtime_protocol import (
    DEFAULT_RPC_TIMEOUT,
    PluginInvocationError,
    PluginProtocolError,
    validate_tool_arguments,
)
from src.localization.messages import t

_BRIDGE_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
_MAX_BRIDGE_IMAGE_BYTES = 10 * 1024 * 1024
BRIDGE_STAGE_TOTAL_BUDGET_SEC = 90.0
_IMMUTABLE_BRIDGE_AUTHORITY_FIELDS = (
    "_caller",
    "is_gm",
    "gm_uid",
    "bound_groups",
    "user_id",
    "stream_id",
)

RpcProtocolErrorHandler = Callable[[PluginRuntime, str], Awaitable[None]]


RuntimeCapabilityInitializer = Callable[[PluginRuntime, object], None]


def _initialize_tool_runtime(runtime: PluginRuntime, initialized: object) -> None:
    runtime.tools = validate_tool_descriptors(initialized)


def _initialize_provider_runtime(runtime: PluginRuntime, initialized: object) -> None:
    runtime.provider_capabilities = validate_provider_capabilities(initialized)


def _initialize_bridge_runtime(runtime: PluginRuntime, initialized: object) -> None:
    runtime.bridge_extensions = validate_bridge_extension_descriptors(initialized)


RUNTIME_CAPABILITY_INITIALIZERS: dict[str, RuntimeCapabilityInitializer] = {
    "tool": _initialize_tool_runtime,
    "provider": _initialize_provider_runtime,
    "bot-extension": _initialize_bridge_runtime,
}


def runtime_capability_initializer_types() -> frozenset[str]:
    return frozenset(RUNTIME_CAPABILITY_INITIALIZERS)


def initialize_runtime_capabilities(
    plugin_type: str,
    runtime: PluginRuntime,
    initialized: object,
) -> None:
    initializer = RUNTIME_CAPABILITY_INITIALIZERS.get(plugin_type)
    if initializer is None:
        raise PluginProtocolError(t("plugin_host.capabilities.no_capability_initializer", plugin_type=plugin_type))
    initializer(runtime, initialized)


def clear_runtime_capabilities(runtime: PluginRuntime) -> None:
    runtime.tools = []
    runtime.bridge_extensions = []
    runtime.provider_capabilities = []


def list_runtime_tools(
    runtimes: Mapping[str, PluginRuntime],
) -> list[ListedToolDescriptor]:
    tools: list[ListedToolDescriptor] = []
    for plugin_id, runtime in runtimes.items():
        if _plugin_type(runtime) != "tool" or runtime.status != "running":
            continue
        for descriptor in runtime.tools:
            item = cast(ListedToolDescriptor, {
                "name": descriptor["name"],
                "title": descriptor["title"],
                "description": descriptor["description"],
                "input_schema": descriptor["input_schema"],
                "plugin_id": plugin_id,
                "plugin_name": str(runtime.manifest.get("name") or plugin_id),
                "tool_ui": str(runtime.manifest.get("tool_ui") or "").strip(),
            })
            tools.append(item)
            if 'agent_effect' in descriptor:
                item['agent_effect'] = descriptor['agent_effect']
    return tools


def find_provider_plugin(
    runtimes: Mapping[str, PluginRuntime],
    capability: str,
) -> str | None:
    capability = str(capability or "").strip()
    if not capability:
        return None
    matches: list[str] = []
    for plugin_id, runtime in runtimes.items():
        if _plugin_type(runtime) != "provider" or runtime.status != "running":
            continue
        if provider_capability(runtime, capability) is not None:
            matches.append(plugin_id)
    # Provider selection is an authority boundary.  A capability collision
    # must not silently depend on dictionary order or plugin discovery order.
    return matches[0] if len(matches) == 1 else None


def provider_capability(
    runtime: PluginRuntime,
    capability: str,
) -> ProviderCapabilityDescriptor | None:
    return next(
        (item for item in runtime.provider_capabilities if item["kind"] == capability),
        None,
    )


def list_runtime_bridge_extensions(
    runtimes: Mapping[str, PluginRuntime],
) -> list[ListedBridgeExtensionDescriptor]:
    extensions: list[ListedBridgeExtensionDescriptor] = []
    for plugin_id, runtime in runtimes.items():
        if _plugin_type(runtime) != "bot-extension" or runtime.status != "running":
            continue
        for descriptor in runtime.bridge_extensions:
            item = cast(ListedBridgeExtensionDescriptor, {
                "name": descriptor["name"],
                "title": descriptor["title"],
                "description": descriptor["description"],
                "stages": descriptor["stages"],
                "priority": descriptor["priority"],
                "timeout_sec": descriptor["timeout_sec"],
                "platforms": descriptor["platforms"],
                "kinds": descriptor["kinds"],
                "plugin_id": plugin_id,
                "plugin_name": str(runtime.manifest.get("name") or plugin_id),
            })
            extensions.append(item)
    return sorted(
        extensions,
        key=lambda item: (-item["priority"], item["plugin_id"], item["name"]),
    )


def _plugin_type(runtime: PluginRuntime) -> str:
    return str(runtime.manifest.get("plugin_type") or "").strip()


async def call_runtime_tool(
    runtime: PluginRuntime,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    context: dict[str, Any] | None = None,
    on_protocol_error: RpcProtocolErrorHandler,
) -> dict[str, Any]:
    if manifest_validation.plugin_type(runtime.manifest) != "tool":
        raise ValueError(t("plugin_host.host.not_tool_plugin"))
    if runtime.status != "running" or not runtime.rpc_client:
        raise ValueError(t("plugin_host.host.tool_plugin_not_running"))
    if not isinstance(arguments, dict):
        raise ValueError(t("plugin_host.host.tool_arguments_not_object"))
    if context is not None and not isinstance(context, dict):
        raise ValueError(t("plugin_host.host.tool_context_not_object"))
    descriptor = next((item for item in runtime.tools if item.get("name") == tool_name), None)
    if not descriptor:
        raise KeyError(t("plugin_host.host.tool_missing", tool_name=tool_name))
    validate_tool_arguments(descriptor["input_schema"], arguments)
    try:
        result = await runtime.rpc_client.request(
            "tool.call",
            {"name": tool_name, "arguments": arguments, "context": context or {}},
            timeout=DEFAULT_RPC_TIMEOUT,
        )
        if not isinstance(result, dict):
            raise PluginProtocolError(t("plugin_host.host.tool_result_not_object"))
    except PluginProtocolError as exc:
        await on_protocol_error(runtime, str(exc))
        raise
    return result


async def call_runtime_provider(
    plugin_id: str,
    runtime: PluginRuntime,
    capability: str,
    method_alias: str,
    arguments: dict[str, Any],
    *,
    timeout: float = 120.0,
    on_protocol_error: RpcProtocolErrorHandler,
) -> dict[str, Any]:
    """按 capability 别名调用 provider 插件；默认超时长于普通 RPC。"""
    if manifest_validation.plugin_type(runtime.manifest) != "provider":
        raise ValueError(t("plugin_host.host.not_provider_plugin"))
    if runtime.status != "running" or not runtime.rpc_client:
        raise ValueError(t("plugin_host.host.provider_not_running"))
    descriptor = provider_capability(runtime, capability)
    if not descriptor:
        raise KeyError(t("plugin_host.host.capability_not_declared", plugin_id=plugin_id, capability=capability))
    method_name = str(descriptor.get("methods", {}).get(method_alias) or "")
    if not method_name:
        raise KeyError(t("plugin_host.host.capability_alias_unsupported", capability=capability, method_alias=method_alias))
    if not isinstance(arguments, dict):
        raise ValueError(t("plugin_host.host.provider_arguments_not_object"))
    try:
        result = await runtime.rpc_client.request(
            "provider.request",
            {"capability": capability, "method": method_alias, "arguments": arguments},
            timeout=max(float(timeout), DEFAULT_RPC_TIMEOUT),
        )
        if not isinstance(result, dict):
            raise PluginProtocolError(t("plugin_host.host.provider_result_not_object"))
    except PluginProtocolError as exc:
        await on_protocol_error(runtime, str(exc))
        raise
    return result


def resolve_bridge_asset_path(
    data_dir: Path,
    plugin_id: str,
    runtime: PluginRuntime,
    relative_path: str,
) -> Path:
    if manifest_validation.plugin_type(runtime.manifest) != "bot-extension" or runtime.status != "running":
        raise KeyError(t("plugin_host.host.bridge_extension_not_running"))
    root = (data_dir / plugin_id / "runtime").resolve()
    target = (root / str(relative_path or "")).resolve()
    manifest_validation.ensure_inside(root, target)
    if not target.is_file() or target.suffix.lower() not in _BRIDGE_IMAGE_SUFFIXES:
        raise KeyError(t("plugin_host.host.bridge_image_missing_or_unsupported"))
    if target.stat().st_size > _MAX_BRIDGE_IMAGE_BYTES:
        raise ValueError(t("plugin_host.host.bridge_image_too_large"))
    return target


async def apply_runtime_bridge_extensions(
    runtimes: Mapping[str, PluginRuntime],
    stage: str,
    payload: dict[str, Any],
    *,
    asset_resolver: Callable[[str, str], Path],
    on_protocol_error: RpcProtocolErrorHandler,
    logger: logging.Logger,
    stage_budget_sec: float = BRIDGE_STAGE_TOTAL_BUDGET_SEC,
) -> dict[str, Any]:
    stage = str(stage or "").strip()
    if stage not in BRIDGE_EXTENSION_STAGES:
        raise ValueError(t("plugin_host.host.bridge_stage_unsupported", stage=stage))
    if not isinstance(payload, dict):
        raise ValueError(t("plugin_host.host.bridge_payload_not_object"))
    current = dict(payload)
    authority_snapshot: dict[str, tuple[bool, Any]] = {
        field: (field in current, copy.deepcopy(current[field]) if field in current else None)
        for field in _IMMUTABLE_BRIDGE_AUTHORITY_FIELDS
    }

    def _restore_authority(target: dict[str, Any]) -> None:
        for field, (present, value) in authority_snapshot.items():
            if present:
                target[field] = copy.deepcopy(value)
            else:
                target.pop(field, None)

    outputs: list[dict[str, Any]] = []
    applied: list[dict[str, str]] = []
    handled = False
    platform = str(current.get("platform") or "").strip().lower()
    kind = str(current.get("kind") or "").strip().lower()
    budget = max(0.05, min(BRIDGE_STAGE_TOTAL_BUDGET_SEC, float(stage_budget_sec)))
    deadline = time.monotonic() + budget

    for descriptor in list_runtime_bridge_extensions(runtimes):
        if stage not in descriptor.get("stages", []):
            continue
        platforms = descriptor.get("platforms", [])
        kinds = descriptor.get("kinds", [])
        if platforms and platform not in platforms:
            continue
        if kinds and kind not in kinds:
            continue
        plugin_id = str(descriptor["plugin_id"])
        runtime = runtimes.get(plugin_id)
        if runtime is None or not runtime.rpc_client:
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0.0:
            logger.warning(
                "Bot Bridge 扩展阶段总预算耗尽，跳过后续扩展: stage=%s plugin=%s extension=%s",
                stage,
                plugin_id,
                descriptor["name"],
            )
            break
        requested_timeout = max(1.0, min(BRIDGE_STAGE_TOTAL_BUDGET_SEC, float(descriptor.get("timeout_sec", 5))))
        step_timeout = min(budget, remaining, requested_timeout)
        try:
            result = await runtime.rpc_client.request(
                "bridge.apply",
                {
                    "name": descriptor["name"],
                    "stage": stage,
                    "payload": copy.deepcopy(current),
                },
                timeout=step_timeout,
            )
            if not isinstance(result, dict):
                raise PluginProtocolError(t("plugin_host.host.bridge_result_not_object"))
            next_payload = result.get("payload")
            if next_payload is not None:
                if not isinstance(next_payload, dict):
                    raise PluginProtocolError(t("plugin_host.host.bridge_returned_payload_not_object"))
                current = next_payload
                _restore_authority(current)
            normalized_outputs = normalize_bridge_outputs(
                runtime,
                result.get("outputs"),
                asset_resolver,
            )
            applied.append({"plugin_id": plugin_id, "name": str(descriptor["name"])})
            if bool(result.get("handled")):
                handled = True
                outputs = normalized_outputs
                break
            if stage != "render" and normalized_outputs:
                outputs.extend(normalized_outputs)
        except PluginInvocationError as exc:
            logger.warning(
                "Bot Bridge 扩展调用失败，已跳过: plugin=%s extension=%s stage=%s error=%s",
                plugin_id,
                descriptor["name"],
                stage,
                exc,
            )
        except PluginProtocolError as exc:
            logger.error(
                "Bot Bridge 扩展协议错误，已停止插件: plugin=%s extension=%s error=%s",
                plugin_id,
                descriptor["name"],
                exc,
            )
            await on_protocol_error(runtime, str(exc))

    return {
        "handled": handled,
        "payload": current,
        "outputs": outputs[:16],
        "applied": applied,
    }
