"""Shared plugin permission and runtime-risk policy."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .contributions import (
    declared_trust_tier,
    explicit_contribution_permissions,
    validate_manifest_contributions,
)
from .support import MAP_CONTRIBUTION_FIELDS, STATIC_PLUGIN_TYPES, plugin_type_descriptor

PERMISSION_DETAILS = {
    "process.spawn": "启动独立插件进程",
    "network.client": "由插件进程访问外部网络",
    "diceframe.http": "调用 DiceFrame HTTP API",
    "plugin.config": "读取插件普通配置",
    "plugin.secrets": "读取插件敏感配置",
    "ai.providers": "读取模型设置中的 AI 服务商连接信息",
    "plugin.data": "读写插件专属数据目录",
    "content.read": "注册和读取内容包资源",
    "content.import": "由用户主动导入内容到角色卡库或世界书",
    "theme.tokens": "注册主题 CSS 变量",
    "map.assets": "注册地图地点和素材资源",
    "voice.assets": "注册可选音色预设、试听和参考音频",
    "tool.execute": "注册并执行结构化工具调用",
    "ruleset.execute": "运行外部规则运行时进程，参与权威结算与状态桥",
    "bot.extend": "扩展 Bot Bridge 命令、消息处理和展示",
    "tunnel.publish": "向核心上报外网公开访问地址",
}


# Permission ids whose user-facing description lives in locales/plugin_host/host.<language>.yml.
PERMISSION_MESSAGE_KEYS = {
    "mechanics.execute": "plugin_host.host.permission_mechanics_execute",
    "theme.style": "plugin_host.host.permission_theme_style",
}
ALL_PERMISSIONS = frozenset(PERMISSION_DETAILS) | frozenset(PERMISSION_MESSAGE_KEYS)


SANDBOX_RISK_LEVEL = "sandbox"
CONFIRM_SANDBOX_FIELD = "confirm_sandbox"


def has_entrypoint(manifest: dict[str, Any]) -> bool:
    command = manifest.get("entrypoint")
    return isinstance(command, list) and bool(command)


def plugin_risk_level(manifest: dict[str, Any]) -> str:
    if has_entrypoint(manifest):
        return "unrestricted-process"
    if declared_trust_tier(manifest) == SANDBOX_RISK_LEVEL:
        return SANDBOX_RISK_LEVEL
    if str(manifest.get("plugin_type") or "") in STATIC_PLUGIN_TYPES:
        return "declarative"
    return "unsupported-runtime"


def sandbox_enable_confirmation_required(
    manifest: dict[str, Any], changes: Any, *, currently_enabled: bool = False,
) -> bool:
    """Enabling a sandbox-risk plugin (mechanics pack) needs explicit consent.

    Only the disabled -> enabled transition is gated: an already-enabled pack
    keeps its prior consent, so saving other config fields needs no second
    confirmation.
    """

    return (
        isinstance(changes, Mapping)
        and changes.get("enabled") is True
        and not currently_enabled
        and plugin_risk_level(manifest) == SANDBOX_RISK_LEVEL
    )


def sandbox_confirm_given(changes: Any) -> bool:
    """Only the literal boolean ``true`` confirms; anything else is unconfirmed."""

    return isinstance(changes, Mapping) and changes.get(CONFIRM_SANDBOX_FIELD) is True


def strip_sandbox_confirmation(changes: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in changes.items() if key != CONFIRM_SANDBOX_FIELD}


def sandbox_runtime_available() -> bool:
    """Lazy check of the optional wasmtime runtime; never imports at module load."""

    from .mechanics.runtime import wasmtime_available

    return wasmtime_available()


def plugin_uses_full_styles(manifest: dict[str, Any]) -> bool:
    """V3 themes gain arbitrary CSS, assets, copy and layout: review-sensitive."""
    return "theme.style" in effective_plugin_permissions(manifest)


def plugin_update_policy(manifest: dict[str, Any]) -> str:
    """Static V2 token themes may auto-update; full-style themes must notify.

    Any non-``static`` declared trust tier (today: an explicit ``mechanics``
    contribution, risk level ``sandbox``) never auto-updates, so a sandboxed
    payload cannot be swapped silently.
    """

    if plugin_risk_level(manifest) != "declarative":
        return "notify"
    if declared_trust_tier(manifest) != "static":
        return "notify"
    return "notify" if plugin_uses_full_styles(manifest) else "automatic"


def effective_plugin_permissions(manifest: dict[str, Any], schema: dict[str, Any] | None = None) -> list[str]:
    declared = manifest.get("permissions")
    if isinstance(declared, list) and declared:
        return sorted(dict.fromkeys(str(item).strip() for item in declared if str(item).strip()))
    inferred = {"plugin.config"}
    properties = schema.get("properties", {}) if isinstance(schema, dict) else {}
    if any(_sensitive(field) for field in properties.values() if isinstance(field, dict)):
        inferred.add("plugin.secrets")
    plugin_type = str(manifest.get("plugin_type") or "")
    if has_entrypoint(manifest):
        inferred.update({"process.spawn", "plugin.data"})
    inferred.update(plugin_type_descriptor(plugin_type).get("inferred_permissions") or [])
    inferred.update(explicit_contribution_permissions(manifest))
    contributes = manifest.get("contributes")
    if (
        plugin_type == "content-pack"
        and isinstance(contributes, dict)
        and MAP_CONTRIBUTION_FIELDS.intersection(contributes)
    ):
        inferred.add("map.assets")
    return sorted(inferred)


def contribution_permission_blockers(manifest: dict[str, Any]) -> tuple[str, ...]:
    """Valid explicit ``mechanics`` contributions need ``mechanics.execute``.

    Invalid declarations are already rejected by ``validate_manifest_contributions``
    and must not also trigger a permission blocker.
    """

    validation = validate_manifest_contributions(manifest)
    if not any(
        item.source == "explicit" and item.kind == "mechanics"
        for item in validation.contributions
    ):
        return ()
    if "mechanics.execute" in effective_plugin_permissions(manifest):
        return ()
    return ("mechanics_permission_required",)


def _sensitive(field_schema: dict[str, Any]) -> bool:
    ui = field_schema.get("ui") or {}
    return bool(ui.get("sensitive") or ui.get("control") == "secret")
