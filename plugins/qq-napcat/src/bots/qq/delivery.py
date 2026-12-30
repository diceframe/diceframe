"""Message delivery helpers for QQ bot adapters."""

from __future__ import annotations

import asyncio
import random
from typing import Any

from src.bots.bridge_core.card_renderer import (
    brand_footer_for,
    cleanup_card_cache,
    render_card_png,
    render_list_card_png,
    strip_inline_marks,
)
from src.bots.bridge_core.sheet_renderer import render_sheet_overview_png
from src.bots.bridge_core.projection_sync import active_sync_binding_valid


def _extension_output_fallback_text(output: dict[str, Any]) -> str:
    """Build plain-text fallback when an extension output has no explicit fallback_text."""
    fallback = str(output.get("fallback_text") or "").strip()
    if fallback:
        return fallback
    output_type = str(output.get("type") or "").strip().lower()
    if output_type == "card":
        title = str(output.get("title") or "").strip()
        subtitle = str(output.get("subtitle") or "").strip()
        lines = output.get("lines") if isinstance(output.get("lines"), list) else []
        return "\n".join(
            part for part in (title, subtitle, *(strip_inline_marks(str(ln)) for ln in lines)) if part
        ).strip()
    if output_type == "list_card":
        title = str(output.get("title") or "").strip()
        subtitle = str(output.get("subtitle") or "").strip()
        items = output.get("items") if isinstance(output.get("items"), list) else []
        rows = [
            " · ".join(
                part for part in (
                    str(item.get("title") or item.get("name") or "").strip(),
                    str(item.get("value") or "").strip(),
                    str(item.get("meta") or "").strip(),
                ) if part
            )
            for item in items
            if isinstance(item, dict)
        ]
        footer = str(output.get("footer") or "").strip()
        return "\n".join(part for part in (title, subtitle, *rows, footer) if part).strip()
    if output_type == "image":
        return str(output.get("caption") or output.get("alt") or "").strip()
    return ""


class QQDeliveryMixin:
    async def _send_group_card(self, group_id: str, *, title: str, subtitle: str = "",
                               lines: list[str] | None = None, fallback: str = "",
                               link_text: str = "",
                               hint: list[tuple[str, str]] | None = None) -> None:
        if not active_sync_binding_valid():
            return
        payload = {
            "platform": "qq",
            "kind": "card",
            "scope": "group",
            "stream_id": group_id,
            "title": title,
            "subtitle": subtitle,
            "lines": list(lines or []),
            "fallback_text": fallback,
        }
        handled, payload, outputs = await self._apply_output_extensions(payload)
        if not active_sync_binding_valid():
            return
        if handled:
            await self._deliver_group_extension_outputs(group_id, outputs)
            if link_text:
                await self._send_group_text_raw(group_id, link_text)
            return
        title = str(payload.get("title") or title)
        subtitle = str(payload.get("subtitle") or subtitle)
        lines = payload.get("lines") if isinstance(payload.get("lines"), list) else list(lines or [])
        fallback = str(payload.get("fallback_text") or fallback)
        sender = getattr(self.sender, "send_group_image", None)
        if sender:
            try:
                lang = self._group_language(self.store.group(group_id)) if hasattr(self, "store") else "zh-CN"
                image = await asyncio.to_thread(
                    self._render_card_png,
                    self.card_dir,
                    title=title,
                    subtitle=subtitle,
                    lines=lines or [],
                    footer=brand_footer_for(lang),
                    hint=hint,
                    language=lang,
                )
                await self._cleanup_card_cache()
                await self._reply_delay()
                if not active_sync_binding_valid():
                    return
                await sender(group_id, str(image))
                if link_text and active_sync_binding_valid():
                    await self._send_group_text(group_id, link_text)
                return
            except Exception:
                self.logger.warning("群聊卡片发送失败，降级为文本", exc_info=True)
        await self._send_group_text(
            group_id,
            strip_inline_marks(fallback or "\n".join([title, subtitle, *(lines or [])]).strip()),
        )

    async def _send_group_sheet(
        self,
        group_id: str,
        model: dict[str, Any],
        *,
        portrait_path: Any = None,
        footer: str = "",
    ) -> bool:
        """Render and send a paper-style character sheet PNG; return False when falling back."""
        if not active_sync_binding_valid():
            return False
        sender = getattr(self.sender, "send_group_image", None)
        if not sender:
            return False
        try:
            lang = str(model.get("language") or "zh-CN")
            image = await asyncio.to_thread(
                render_sheet_overview_png,
                self.card_dir,
                model,
                image_path=portrait_path,
                footer=footer,
                brand_footer=brand_footer_for(lang),
            )
            await self._cleanup_card_cache()
            await self._reply_delay()
            if not active_sync_binding_valid():
                return False
            await sender(group_id, str(image))
            return True
        except Exception:
            self.logger.warning("群聊纸质角色卡渲染失败，回退标准卡片", exc_info=True)
            return False

    async def _send_private_sheet(
        self,
        user_id: str,
        model: dict[str, Any],
        *,
        portrait_path: Any = None,
        footer: str = "",
    ) -> bool:
        """Render and send a private paper-style character sheet PNG; return False when falling back."""
        if not active_sync_binding_valid():
            return False
        sender = getattr(self.sender, "send_private_image", None)
        if not sender:
            return False
        try:
            lang = str(model.get("language") or "zh-CN")
            image = await asyncio.to_thread(
                render_sheet_overview_png,
                self.card_dir,
                model,
                image_path=portrait_path,
                footer=footer,
                brand_footer=brand_footer_for(lang),
            )
            await self._cleanup_card_cache()
            await self._reply_delay()
            if not active_sync_binding_valid():
                return False
            await sender(user_id, str(image))
            return True
        except Exception:
            self.logger.warning("私聊纸质角色卡渲染失败，回退标准卡片", exc_info=True)
            return False

    async def _send_group_list_card(
        self,
        group_id: str,
        *,
        title: str,
        subtitle: str = "",
        items: list[dict[str, Any]],
        footer: str = "",
        theme: str = "paper",
        fallback: str = "",
    ) -> None:
        if not active_sync_binding_valid():
            return
        sender = getattr(self.sender, "send_group_image", None)
        if sender:
            try:
                lang = self._group_language(self.store.group(group_id)) if hasattr(self, "store") else "zh-CN"
                image = await asyncio.to_thread(
                    render_list_card_png,
                    self.card_dir,
                    title=title,
                    subtitle=subtitle,
                    items=items,
                    footer=footer,
                    theme=theme,
                    brand_footer=brand_footer_for(lang),
                    language=lang,
                )
                await self._cleanup_card_cache()
                await self._reply_delay()
                if not active_sync_binding_valid():
                    return
                await sender(group_id, str(image))
                return
            except Exception:
                self.logger.warning("群聊列表卡片发送失败，降级为文本", exc_info=True)
        await self._send_group_text(group_id, fallback or title)

    async def _send_private_card(self, user_id: str, *, title: str, subtitle: str = "",
                                 lines: list[str] | None = None, fallback: str = "",
                                 link_text: str = "") -> None:
        if not active_sync_binding_valid():
            return
        payload = {
            "platform": "qq",
            "kind": "card",
            "scope": "private",
            "stream_id": user_id,
            "title": title,
            "subtitle": subtitle,
            "lines": list(lines or []),
            "fallback_text": fallback,
        }
        handled, payload, outputs = await self._apply_output_extensions(payload)
        if not active_sync_binding_valid():
            return
        if handled:
            await self._deliver_private_extension_outputs(user_id, outputs)
            if link_text:
                await self._send_private_text_raw(user_id, link_text)
            return
        title = str(payload.get("title") or title)
        subtitle = str(payload.get("subtitle") or subtitle)
        lines = payload.get("lines") if isinstance(payload.get("lines"), list) else list(lines or [])
        fallback = str(payload.get("fallback_text") or fallback)
        sender = getattr(self.sender, "send_private_image", None)
        if sender:
            try:
                lang = self._private_language(user_id) if hasattr(self, "_private_language") else "zh-CN"
                image = await asyncio.to_thread(
                    self._render_card_png,
                    self.card_dir,
                    title=title,
                    subtitle=subtitle,
                    lines=lines or [],
                    footer=brand_footer_for(lang),
                    language=lang,
                )
                await self._cleanup_card_cache()
                await self._reply_delay()
                if not active_sync_binding_valid():
                    return
                await sender(user_id, str(image))
                if link_text and active_sync_binding_valid():
                    await self.sender.send_private_text(user_id, link_text)
                return
            except Exception:
                self.logger.warning("QQ 私聊卡片发送失败，降级为文本", exc_info=True)
        await self._send_private_text(user_id, fallback or "\n".join([title, subtitle, *(lines or [])]).strip())

    async def _send_group_text(self, group_id: str, text: str) -> dict:
        if not active_sync_binding_valid():
            return {}
        payload = {
            "platform": "qq",
            "kind": "text",
            "scope": "group",
            "stream_id": group_id,
            "text": str(text or ""),
        }
        handled, payload, outputs = await self._apply_output_extensions(payload)
        if not active_sync_binding_valid():
            return {}
        if handled:
            return await self._deliver_group_extension_outputs(group_id, outputs)
        return await self._send_group_text_raw(group_id, str(payload.get("text") or text))

    async def _send_private_text(self, user_id: str, text: str) -> dict:
        if not active_sync_binding_valid():
            return {}
        payload = {
            "platform": "qq",
            "kind": "text",
            "scope": "private",
            "stream_id": user_id,
            "text": str(text or ""),
        }
        handled, payload, outputs = await self._apply_output_extensions(payload)
        if not active_sync_binding_valid():
            return {}
        if handled:
            return await self._deliver_private_extension_outputs(user_id, outputs)
        return await self._send_private_text_raw(user_id, str(payload.get("text") or text))

    async def _send_group_text_raw(self, group_id: str, text: str) -> dict:
        await self._reply_delay()
        if not active_sync_binding_valid():
            return {}
        return await self.sender.send_group_text(group_id, text)

    async def _send_private_text_raw(self, user_id: str, text: str) -> dict:
        await self._reply_delay()
        if not active_sync_binding_valid():
            return {}
        return await self.sender.send_private_text(user_id, text)

    async def _apply_output_extensions(
        self,
        payload: dict[str, Any],
    ) -> tuple[bool, dict[str, Any], list[dict[str, Any]]]:
        apply_extensions = getattr(self.api, "apply_bridge_extensions", None)
        if not callable(apply_extensions):
            return False, payload, []
        try:
            after = await apply_extensions("after_result", payload)
            current = after.get("payload") if isinstance(after.get("payload"), dict) else payload
            if after.get("handled"):
                outputs = after.get("outputs") if isinstance(after.get("outputs"), list) else []
                return True, current, outputs
            rendered = await apply_extensions("render", current)
            current = rendered.get("payload") if isinstance(rendered.get("payload"), dict) else current
            outputs = rendered.get("outputs") if isinstance(rendered.get("outputs"), list) else []
            return bool(rendered.get("handled")), current, outputs
        except Exception:
            self.logger.warning("Bot Bridge 展示扩展调用失败，使用内置展示", exc_info=True)
            return False, payload, []

    async def _deliver_group_extension_outputs(
        self,
        group_id: str,
        outputs: list[dict[str, Any]],
    ) -> dict:
        result: dict = {}
        for output in outputs[:16]:
            if not active_sync_binding_valid():
                return result
            try:
                result = await self._deliver_group_extension_output(group_id, output)
            except Exception:
                self.logger.warning("Bot Bridge 群聊扩展输出发送失败", exc_info=True)
                fallback = _extension_output_fallback_text(output)
                if fallback:
                    result = await self._send_group_text_raw(group_id, fallback)
        return result

    async def _deliver_private_extension_outputs(
        self,
        user_id: str,
        outputs: list[dict[str, Any]],
    ) -> dict:
        result: dict = {}
        for output in outputs[:16]:
            if not active_sync_binding_valid():
                return result
            try:
                result = await self._deliver_private_extension_output(user_id, output)
            except Exception:
                self.logger.warning("Bot Bridge 私聊扩展输出发送失败", exc_info=True)
                fallback = _extension_output_fallback_text(output)
                if fallback:
                    result = await self._send_private_text_raw(user_id, fallback)
        return result

    async def _deliver_group_extension_output(self, group_id: str, output: dict[str, Any]) -> dict:
        output_type = str(output.get("type") or "")
        if output_type == "text":
            return await self._send_group_text_raw(group_id, str(output.get("text") or ""))
        if output_type in {"image", "card", "list_card"}:
            sender = getattr(self.sender, "send_group_image", None)
            if not callable(sender):
                fallback = _extension_output_fallback_text(output)
                return await self._send_group_text_raw(group_id, fallback) if fallback else {}
            if output_type == "image":
                image = await self.api.download_bridge_asset(str(output.get("asset_url") or ""), self.card_dir)
                await self._cleanup_card_cache()
                await self._reply_delay()
                if not active_sync_binding_valid():
                    return {}
                return await sender(group_id, str(image), str(output.get("caption") or ""))
            if output_type == "card":
                lang = str(output.get("language") or (self._group_language(self.store.group(group_id)) if hasattr(self, "store") else "zh-CN"))
                image = await asyncio.to_thread(
                    self._render_card_png,
                    self.card_dir,
                    title=str(output.get("title") or ""),
                    subtitle=str(output.get("subtitle") or ""),
                    lines=output.get("lines") if isinstance(output.get("lines"), list) else [],
                    footer=brand_footer_for(lang),
                    language=lang,
                )
                await self._cleanup_card_cache()
                await self._reply_delay()
                if not active_sync_binding_valid():
                    return {}
                return await sender(group_id, str(image))
            lang = str(output.get("language") or (self._group_language(self.store.group(group_id)) if hasattr(self, "store") else "zh-CN"))
            image = await asyncio.to_thread(
                render_list_card_png,
                self.card_dir,
                title=str(output.get("title") or ""),
                subtitle=str(output.get("subtitle") or ""),
                items=output.get("items") if isinstance(output.get("items"), list) else [],
                footer=str(output.get("footer") or ""),
                theme=str(output.get("theme") or "ledger"),
                brand_footer=brand_footer_for(lang),
                language=lang,
            )
            await self._cleanup_card_cache()
            await self._reply_delay()
            if not active_sync_binding_valid():
                return {}
            return await sender(group_id, str(image))
        raise ValueError(f"不支持的群聊扩展输出：{output_type}")

    async def _deliver_private_extension_output(self, user_id: str, output: dict[str, Any]) -> dict:
        output_type = str(output.get("type") or "")
        if output_type == "text":
            return await self._send_private_text_raw(user_id, str(output.get("text") or ""))
        if output_type in {"image", "card", "list_card"}:
            sender = getattr(self.sender, "send_private_image", None)
            if not callable(sender):
                fallback = _extension_output_fallback_text(output)
                return await self._send_private_text_raw(user_id, fallback) if fallback else {}
            if output_type == "image":
                image = await self.api.download_bridge_asset(str(output.get("asset_url") or ""), self.card_dir)
                await self._cleanup_card_cache()
                await self._reply_delay()
                if not active_sync_binding_valid():
                    return {}
                return await sender(user_id, str(image), str(output.get("caption") or ""))
            if output_type == "card":
                lang = str(output.get("language") or (self._private_language(user_id) if hasattr(self, "_private_language") else "zh-CN"))
                image = await asyncio.to_thread(
                    self._render_card_png,
                    self.card_dir,
                    title=str(output.get("title") or ""),
                    subtitle=str(output.get("subtitle") or ""),
                    lines=output.get("lines") if isinstance(output.get("lines"), list) else [],
                    footer=brand_footer_for(lang),
                    language=lang,
                )
                await self._cleanup_card_cache()
                await self._reply_delay()
                if not active_sync_binding_valid():
                    return {}
                return await sender(user_id, str(image))
            lang = str(output.get("language") or (self._private_language(user_id) if hasattr(self, "_private_language") else "zh-CN"))
            image = await asyncio.to_thread(
                render_list_card_png,
                self.card_dir,
                title=str(output.get("title") or ""),
                subtitle=str(output.get("subtitle") or ""),
                items=output.get("items") if isinstance(output.get("items"), list) else [],
                footer=str(output.get("footer") or ""),
                theme=str(output.get("theme") or "ledger"),
                brand_footer=brand_footer_for(lang),
                language=lang,
            )
            await self._cleanup_card_cache()
            await self._reply_delay()
            if not active_sync_binding_valid():
                return {}
            return await sender(user_id, str(image))
        raise ValueError(f"不支持的私聊扩展输出：{output_type}")

    async def _reply_delay(self) -> None:
        config = self.config
        if not config:
            return
        min_sec = max(0.0, float(getattr(config, "reply_delay_min_sec", 0) or 0))
        max_sec = max(0.0, float(getattr(config, "reply_delay_max_sec", min_sec) or 0))
        if max_sec < min_sec:
            max_sec = min_sec
        if max_sec <= 0:
            return
        await asyncio.sleep(random.uniform(min_sec, max_sec))

    async def _cleanup_card_cache(self) -> None:
        config = self.config
        if not config:
            return
        try:
            result = cleanup_card_cache(
                self.card_dir,
                max_age_hours=float(getattr(config, "card_cache_max_age_hours", 24) or 0),
                max_files=int(getattr(config, "card_cache_max_files", 200) or 0),
            )
            if result["deleted"]:
                self.logger.info("QQ 卡片缓存已清理: %s", result)
        except Exception:
            self.logger.warning("QQ 卡片缓存清理失败", exc_info=True)

    def _render_card_png(self, *args, **kwargs):
        return render_card_png(*args, **kwargs)
