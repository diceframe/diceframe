"""Bot Bridge extension protocol backed by managed process plugins."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.bots.bridge_core.card_renderer import (
    brand_footer_for,
    cleanup_card_cache,
    render_card_png,
    render_list_card_png,
    strip_inline_marks,
)
from src.engine.language import DEFAULT_LANGUAGE
from src.localization.messages import t

logger = logging.getLogger("trpg")

BRIDGE_EXTENSION_PROTOCOL_VERSION = 1
BRIDGE_EXTENSION_STAGES = ("before_message", "after_result", "render")
MAX_BRIDGE_PAYLOAD_BYTES = 192 * 1024
_BRIDGE_CARD_NAME_RE = re.compile(r"^card_[0-9a-f]{8,64}\.png$")


@dataclass(frozen=True)
class BotExtensionDependencies:
    plugin_host: Any | None


def capabilities(dependencies: BotExtensionDependencies) -> dict[str, Any]:
    host = dependencies.plugin_host
    extensions = host.list_bridge_extensions() if host else []
    return {
        "protocol_version": BRIDGE_EXTENSION_PROTOCOL_VERSION,
        "stages": list(BRIDGE_EXTENSION_STAGES),
        "extensions": len(extensions),
    }


async def apply(
    dependencies: BotExtensionDependencies,
    stage: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    stage = str(stage or "").strip()
    if stage not in BRIDGE_EXTENSION_STAGES:
        return {"ok": False, "error": t("webui.services.bot_extensions.unsupported_stage", stage=stage), "error_code": "bot_extensions_unsupported_stage"}
    if not isinstance(payload, dict):
        return {"ok": False, "error": t("webui.services.bot_extensions.payload_not_object"), "error_code": "bot_extensions_payload_not_object"}
    try:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError):
        return {"ok": False, "error": t("webui.services.bot_extensions.payload_not_json"), "error_code": "bot_extensions_payload_not_json"}
    if len(encoded) > MAX_BRIDGE_PAYLOAD_BYTES:
        return {"ok": False, "error": t("webui.services.bot_extensions.payload_too_large"), "error_code": "bot_extensions_payload_too_large"}
    host = dependencies.plugin_host
    if not host:
        return {
            "ok": True,
            "handled": False,
            "payload": payload,
            "outputs": [],
            "applied": [],
        }
    result = await host.apply_bridge_extensions(stage, payload)
    outputs = result.get("outputs") if isinstance(result.get("outputs"), list) else []
    if outputs:
        result["outputs"] = await asyncio.to_thread(
            _materialize_cards,
            dependencies,
            outputs,
            language=str(payload.get("language") or DEFAULT_LANGUAGE),
        )
    return {"ok": True, **result}


def bridge_card_dir(dependencies: BotExtensionDependencies) -> Path:
    """卡片渲染输出目录（<plugin_host.data_dir>/bot/cards），与清缓存按钮一致。"""
    if dependencies.plugin_host is None:
        raise KeyError("插件宿主未启用")
    data_dir = Path(dependencies.plugin_host.data_dir).resolve()
    return (data_dir / "bot" / "cards").resolve()


def _materialize_cards(
    dependencies: BotExtensionDependencies,
    outputs: list[dict[str, Any]],
    *,
    language: str = DEFAULT_LANGUAGE,
) -> list[dict[str, Any]]:
    """把服务端收到的 card / list_card 输出渲染成带 DiceFrame 品牌页脚的 PNG。

    渲染失败（如 PIL 缺失或无 CJK 字体）时保留原输出并记 warning，让渠道走降级路径。
    """
    materialized: list[dict[str, Any]] = []
    rendered_any = False
    for output in outputs:
        if not isinstance(output, dict):
            materialized.append(output)
            continue
        output_type = output.get("type")
        lang = str(output.get("language") or language or DEFAULT_LANGUAGE)
        if output_type == "card":
            title = str(output.get("title") or "").strip()
            subtitle = str(output.get("subtitle") or "").strip()
            raw_lines = output.get("lines")
            lines: list[Any] = raw_lines if isinstance(raw_lines, list) else []
            try:
                png = render_card_png(
                    bridge_card_dir(dependencies),
                    title=title,
                    subtitle=subtitle,
                    lines=lines,
                    footer=brand_footer_for(lang),
                    language=lang,
                )
            except Exception as exc:
                logger.warning("Bot Bridge 卡片渲染失败，保留原 card 输出: %s", exc)
                materialized.append(output)
                continue
            fallback = str(output.get("fallback_text") or "").strip()
            if not fallback:
                fallback = "\n".join(
                    [title, subtitle, *[strip_inline_marks(str(x)) for x in lines]]
                ).strip()
            materialized.append({
                "type": "image",
                "asset_url": f"/api/bot/bridge-cards/{png.name}",
                "alt": title,
                "fallback_text": fallback,
            })
            rendered_any = True
            continue
        if output_type == "list_card":
            title = str(output.get("title") or "").strip()
            subtitle = str(output.get("subtitle") or "").strip()
            raw_items = output.get("items")
            items: list[Any] = raw_items if isinstance(raw_items, list) else []
            footer = str(output.get("footer") or "").strip()
            theme = str(output.get("theme") or "ledger").strip()
            try:
                png = render_list_card_png(
                    bridge_card_dir(dependencies),
                    title=title,
                    subtitle=subtitle,
                    items=items,
                    footer=footer,
                    theme=theme,
                    brand_footer=brand_footer_for(lang),
                    language=lang,
                )
            except Exception as exc:
                logger.warning("Bot Bridge 列表卡片渲染失败，保留原 list_card 输出: %s", exc)
                materialized.append(output)
                continue
            fallback = str(output.get("fallback_text") or "").strip()
            if not fallback:
                rows = [
                    " · ".join(
                        part for part in (
                            str(item.get("title") or "").strip(),
                            str(item.get("value") or "").strip(),
                            str(item.get("meta") or "").strip(),
                        ) if part
                    )
                    for item in items
                    if isinstance(item, dict)
                ]
                fallback = "\n".join([p for p in (title, subtitle, *rows, footer) if p]).strip()
            materialized.append({
                "type": "image",
                "asset_url": f"/api/bot/bridge-cards/{png.name}",
                "alt": title,
                "fallback_text": fallback,
            })
            rendered_any = True
            continue
        materialized.append(output)
    if rendered_any:
        try:
            cleanup_card_cache(bridge_card_dir(dependencies), max_age_hours=24, max_files=200)
        except Exception:
            pass
    return materialized


def bridge_card_path(dependencies: BotExtensionDependencies, name: str) -> Path:
    """解析卡片渲染输出文件路径；非法或不存在时抛异常。"""
    if not _BRIDGE_CARD_NAME_RE.match(str(name or "")):
        raise ValueError(t("webui.services.bot_extensions.card_file_name_invalid"))
    root = bridge_card_dir(dependencies)
    target = (root / str(name)).resolve()
    if root not in target.parents:
        raise ValueError(t("webui.services.bot_extensions.card_file_path_invalid"))
    if not target.is_file():
        raise KeyError(t("webui.services.bot_extensions.card_file_missing"))
    return target


def asset_path(
    dependencies: BotExtensionDependencies,
    plugin_id: str,
    relative_path: str,
) -> Path:
    if not dependencies.plugin_host:
        raise KeyError("插件宿主未启用")
    return dependencies.plugin_host.bridge_asset_path(plugin_id, relative_path)


class BotExtensionService:
    """Managed Bot Bridge extensions and their generated asset boundary."""

    def __init__(self, dependencies: BotExtensionDependencies) -> None:
        self._dependencies = dependencies

    def capabilities(self) -> dict[str, Any]:
        return capabilities(self._dependencies)

    async def apply(
        self, stage: str, payload: dict[str, Any],
    ) -> dict[str, Any]:
        return await apply(self._dependencies, stage, payload)

    def asset_path(self, plugin_id: str, relative_path: str) -> Path:
        return asset_path(self._dependencies, plugin_id, relative_path)

    def bridge_card_path(self, name: str) -> Path:
        return bridge_card_path(self._dependencies, name)

    def materialize_cards(
        self,
        outputs: list[dict[str, Any]],
        *,
        language: str = DEFAULT_LANGUAGE,
    ) -> list[dict[str, Any]]:
        return _materialize_cards(self._dependencies, outputs, language=language)
