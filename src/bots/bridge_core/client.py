"""Platform-neutral async client for DiceFrame bot-facing HTTP routes."""

from __future__ import annotations

import json
import re
import secrets
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlparse, urlunparse

import aiohttp

from src.bots.bridge_core.errors import DiceFrameHTTPError
from src.bots.bridge_core.models import SseEvent
from src.localization.messages import t

_request_language: ContextVar[str] = ContextVar("diceframe_bridge_request_language", default="")
BRIDGE_EXTENSION_HTTP_TIMEOUT_SEC = 120.0
_GENERATED_ASSET_ID_RE = re.compile(r"^[a-f0-9]{64}$")


@contextmanager
def request_language(language: object) -> Iterator[None]:
    """Ask DiceFrame to answer the requests made inside this block in ``language``.

    The bridge knows which language a conversation uses; sending it as the standard
    ``Accept-Language`` header lets the server return its own messages (errors that end up
    in the bot's reply) in that language instead of the default Chinese.
    """

    token = _request_language.set(str(language or "").strip())
    try:
        yield
    finally:
        _request_language.reset(token)


class DiceFrameClient:
    def __init__(self, base_url: str, bot_token: str, timeout_sec: float = 120) -> None:
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.bot_token = str(bot_token or "").strip()
        self.timeout_sec = max(1.0, float(timeout_sec or 120))
        self._session: aiohttp.ClientSession | None = None

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def bind_game(self, game_key: str, bind_token: str, *, group_id: str = "") -> dict[str, Any]:
        payload: dict[str, Any] = {"game_key": game_key, "bind_token": bind_token}
        if group_id:
            payload["group_id"] = str(group_id)
        return await self._request("POST", "/api/bot/bind-game", json=payload)

    async def list_games(self) -> dict[str, Any]:
        return await self._request("GET", "/api/games")

    async def ping(self) -> dict[str, Any]:
        return await self._request("GET", "/api/bot/ping")

    async def apply_bridge_extensions(self, stage: str, payload: dict[str, Any]) -> dict[str, Any]:
        # Keep the client HTTP timeout strictly above the server stage budget (90s)
        # so the client does not fall back to built-in logic while extensions still run.
        ext_timeout = aiohttp.ClientTimeout(total=max(self.timeout_sec, BRIDGE_EXTENSION_HTTP_TIMEOUT_SEC))
        return await self._request(
            "POST",
            "/api/bot/bridge/extensions",
            json={"stage": stage, "payload": payload},
            timeout=ext_timeout,
        )

    async def download_bridge_asset(self, asset_url: str, target_dir: Path) -> Path:
        lang = _request_language.get() or None
        asset_url = str(asset_url or "").strip()
        if (
            not asset_url.startswith(("/api/bot/plugin-assets/", "/api/bot/bridge-cards/"))
            or ".." in asset_url
            or "%2e" in asset_url.lower()
            or "\\" in asset_url
        ):
            raise DiceFrameHTTPError(t("bots.bridge_core.card_renderer.err_bridge_asset_url_invalid", lang))
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.timeout_sec)
            self._session = aiohttp.ClientSession(timeout=timeout)
        target_dir.mkdir(parents=True, exist_ok=True)
        suffix = Path(asset_url.split("?", 1)[0]).suffix.lower()
        if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            raise DiceFrameHTTPError(t("bots.bridge_core.card_renderer.err_bridge_asset_format_unsupported", lang))
        target = target_dir / f"plugin-{secrets.token_hex(8)}{suffix}"
        headers = {"X-Bot-Token": self.bot_token}
        async with self._session.get(self.base_url + asset_url, headers=headers, allow_redirects=False) as response:
            if response.status >= 400 or response.status in {301, 302, 303, 307, 308}:
                raise DiceFrameHTTPError(
                    t("bots.bridge_core.card_renderer.err_bridge_asset_download_failed", lang, status=response.status),
                    status=response.status,
                )
            data = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                data.extend(chunk)
                if len(data) > 10 * 1024 * 1024:
                    raise DiceFrameHTTPError(t("bots.bridge_core.card_renderer.err_bridge_asset_size_invalid", lang))
        if not data:
            raise DiceFrameHTTPError(t("bots.bridge_core.card_renderer.err_bridge_asset_size_invalid", lang))
        target.write_bytes(data)
        return target

    async def detail(self, game_key: str, actor: str = "") -> dict[str, Any]:
        return await self._request("GET", f"/api/games/{quote(game_key, safe='')}", actor=actor)

    async def download_scene_image(self, game_key: str, actor: str, target_dir: Path) -> Path:
        """Download only the table's currently published image, with actor authority.

        No URL or arbitrary asset ID is accepted: private gallery images and
        other rooms cannot be selected by a channel adapter.
        """
        if not actor or not game_key:
            raise DiceFrameHTTPError("场景图下载需要游戏与玩家身份")
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout_sec))
        url = f"{self.base_url}/api/games/{quote(game_key, safe='')}/scene-image"
        headers = {"X-Bot-Token": self.bot_token, "X-Bot-Actor": actor}
        async with self._session.get(url, headers=headers, allow_redirects=False) as response:
            if response.status != 200:
                raise DiceFrameHTTPError(f"场景图下载失败：HTTP {response.status}", status=response.status)
            content_type = response.content_type
            suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}.get(content_type)
            if not suffix:
                raise DiceFrameHTTPError("场景图格式不受支持")
            data = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                data.extend(chunk)
                if len(data) > 10 * 1024 * 1024:
                    raise DiceFrameHTTPError("场景图超过 10 MB")
        if not data:
            raise DiceFrameHTTPError("场景图为空")
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"scene-{secrets.token_hex(8)}{suffix}"
        target.write_bytes(data)
        return target

    async def game_detail(self, game_key: str, actor: str = "") -> dict[str, Any]:
        return await self.detail(game_key, actor)

    async def characters(self, game_key: str, actor: str = "") -> dict[str, Any]:
        return await self._request("GET", f"/api/games/{quote(game_key, safe='')}/characters", actor=actor)

    async def action(
        self,
        game_key: str,
        actor: str,
        text: str,
        *,
        confirm: bool = False,
        source: str = "",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"text": text, "confirm": confirm}
        if confirm:
            body["server_roll"] = True
        if source:
            body["source"] = source
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/action",
            actor=actor,
            json=body,
        )

    async def ask_kp(self, game_key: str, actor: str, question: str) -> dict[str, Any]:
        """Ask the GM a read-only table-talk question."""
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/kp-question",
            actor=actor,
            # Bot questions are asked in a group channel, so the answer must be
            # generated from party-safe context and recorded for every player.
            json={"question": question, "visibility": "party"},
        )

    async def advance(self, game_key: str, actor: str, *, force: bool = True) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/advance",
            actor=actor,
            json={"force": bool(force)},
        )

    async def resolve_luck(
        self,
        game_key: str,
        actor: str,
        check_id: str,
        *,
        spend: bool,
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/checks/{quote(check_id, safe='')}/luck",
            actor=actor,
            json={"spend": bool(spend)},
        )

    async def update_character(
        self,
        game_key: str,
        actor: str,
        updates: dict[str, Any],
        *,
        target_uid: str = "",
    ) -> dict[str, Any]:
        uid = str(target_uid or actor)
        return await self._request(
            "PUT",
            f"/api/games/{quote(game_key, safe='')}/character/{quote(uid, safe='')}",
            actor=actor,
            json=updates,
        )

    async def update_character_profile(
        self,
        game_key: str,
        actor: str,
        updates: dict[str, Any],
        *,
        target_uid: str = "",
    ) -> dict[str, Any]:
        uid = str(target_uid or actor)
        return await self._request(
            "PATCH",
            f"/api/games/{quote(game_key, safe='')}/character/{quote(uid, safe='')}/profile",
            actor=actor,
            json=updates,
        )

    async def generate_image(
        self,
        game_key: str,
        actor: str,
        prompt: str,
        *,
        purpose: str = "avatar",
        aspect_ratio: str = "1:1",
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/generated-images",
            actor=actor,
            json={
                "purpose": str(purpose or "avatar"),
                "prompt": str(prompt or ""),
                "aspect_ratio": str(aspect_ratio or "1:1"),
            },
        )

    async def download_generated_image(
        self,
        game_key: str,
        actor: str,
        asset_id: str,
        target_dir: Path,
    ) -> Path:
        lang = _request_language.get() or None
        clean_id = str(asset_id or "").strip()
        if not _GENERATED_ASSET_ID_RE.fullmatch(clean_id):
            raise DiceFrameHTTPError(t("bots.bridge_core.sheet_renderer.err_image_id_invalid", lang))
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=self.timeout_sec))
        url = f"{self.base_url}/api/games/{quote(game_key, safe='')}/generated-images/{quote(clean_id, safe='')}"
        headers = {"X-Bot-Token": self.bot_token, "X-Bot-Actor": str(actor or "")}
        async with self._session.get(url, headers=headers, allow_redirects=False) as response:
            if response.status != 200:
                raise DiceFrameHTTPError(
                    t("bots.bridge_core.sheet_renderer.err_image_download_failed", lang, status=response.status),
                    status=response.status,
                )
            suffix = {
                "image/png": ".png",
                "image/jpeg": ".jpg",
                "image/webp": ".webp",
                "image/gif": ".gif",
            }.get(response.content_type)
            if not suffix:
                raise DiceFrameHTTPError(t("bots.bridge_core.sheet_renderer.err_image_format_unsupported", lang))
            data = bytearray()
            async for chunk in response.content.iter_chunked(64 * 1024):
                data.extend(chunk)
                if len(data) > 10 * 1024 * 1024:
                    raise DiceFrameHTTPError(t("bots.bridge_core.sheet_renderer.err_image_too_large", lang))
        if not data:
            raise DiceFrameHTTPError(t("bots.bridge_core.sheet_renderer.err_image_empty", lang))
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"portrait-{secrets.token_hex(8)}{suffix}"
        target.write_bytes(data)
        return target

    async def create_payment_proposal(
        self,
        game_key: str,
        actor: str,
        *,
        payer_uid: str,
        amount: int,
        reason: str = "",
        recipient_uid: str = "",
        items: list[str] | None = None,
        source: str = "player_self",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "payer_uid": str(payer_uid),
            "recipient_uid": str(recipient_uid or payer_uid),
            "amount": int(amount),
            "reason": str(reason or ""),
            "source": str(source or "player_self"),
            "items": list(items or []),
        }
        if idempotency_key:
            body["idempotency_key"] = str(idempotency_key)
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/payments",
            actor=actor,
            json=body,
        )

    async def generate_character(self, prompt: str, *, game_key: str = "", rule_id: str = "") -> dict[str, Any]:
        return await self._request(
            "POST",
            "/api/generate-character",
            json={"prompt": prompt, "game_key": game_key, "rule_id": rule_id},
        )

    async def private_log(self, game_key: str, actor: str) -> dict[str, Any]:
        return await self._request("GET", f"/api/games/{quote(game_key, safe='')}/private-log", actor=actor)

    async def resolve_payment(self, game_key: str, actor: str, payment_id: str, accepted: bool) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/payments/{quote(payment_id, safe='')}",
            actor=actor,
            json={"accepted": bool(accepted)},
        )

    async def set_player_away(self, game_key: str, actor: str, user_id: str, *, away: bool) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/players/{quote(user_id, safe='')}/away",
            actor=actor,
            json={"away": bool(away)},
        )

    async def set_away(self, game_key: str, actor: str, user_id: str, away: bool) -> dict[str, Any]:
        return await self.set_player_away(game_key, actor, user_id, away=away)

    async def set_player_control(
        self, game_key: str, actor: str, user_id: str, *, mode: str,
    ) -> dict[str, Any]:
        """GM 托管控件：把席位交给服务器 AI（``ai``）或交回真人（``human``）。"""

        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/players/{quote(user_id, safe='')}/control",
            actor=actor,
            json={"mode": str(mode)},
        )

    async def map(self, game_key: str, actor: str = "") -> dict[str, Any]:
        return await self._request("GET", f"/api/games/{quote(game_key, safe='')}/map", actor=actor)

    async def quick_roll(
        self,
        game_key: str,
        actor: str,
        formula: str,
        *,
        label: str = "",
        run_id: str = "",
        visibility: str = "party",
        include_in_ai_context: bool = True,
        operation_id: str = "",
    ) -> dict[str, Any]:
        resolved_run_id = str(run_id or "").strip()
        if not resolved_run_id:
            detail = await self.detail(game_key, actor)
            resolved_run_id = str(detail.get("run_id") or "")
        body: dict[str, Any] = {
            "operation_id": str(operation_id or f"bot-{uuid.uuid4().hex}"),
            "run_id": resolved_run_id,
            "formula": str(formula or "").strip(),
            "label": str(label or "").strip()[:200],
            "visibility": "private" if visibility == "private" else "party",
            "include_in_ai_context": bool(include_in_ai_context),
        }
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/roll-requests/quick",
            actor=actor,
            json=body,
        )

    async def roll_requests(self, game_key: str, actor: str) -> dict[str, Any]:
        return await self._request(
            "GET",
            f"/api/games/{quote(game_key, safe='')}/roll-requests",
            actor=actor,
        )

    async def resolve_roll_request(
        self,
        game_key: str,
        actor: str,
        request_id: str,
        *,
        run_id: str = "",
        target_uid: str = "",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"run_id": str(run_id or "")}
        if target_uid:
            body["target_uid"] = str(target_uid)
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/roll-requests/{quote(request_id, safe='')}/roll",
            actor=actor,
            json=body,
        )

    async def say(
        self,
        game_key: str,
        actor: str,
        text: str,
        *,
        mode: str = "in_character",
        audience: str = "table",
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/say",
            actor=actor,
            json={
                "text": str(text or ""),
                "mode": "out_of_character" if mode == "out_of_character" else "in_character",
                "audience": str(audience or "table"),
            },
        )

    async def table_speech(self, game_key: str, actor: str, *, since: str = "") -> dict[str, Any]:
        path = f"/api/games/{quote(game_key, safe='')}/speech"
        if since:
            path += "?" + urlencode({"since": str(since)})
        return await self._request("GET", path, actor=actor)

    async def gm_command(
        self,
        game_key: str,
        actor: str,
        command: str,
        *,
        mode: str = "note",
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/gm-command",
            actor=actor,
            json={"command": str(command or ""), "mode": str(mode or "note")},
        )

    async def rollback_round(self, game_key: str, actor: str) -> dict[str, Any]:
        return await self._request(
            "POST",
            f"/api/games/{quote(game_key, safe='')}/rollback",
            actor=actor,
            json={},
        )

    async def iter_game_sse(
        self,
        game_key: str,
        actor: str,
        *,
        cursor: str = "",
        connect_timeout: float = 10.0,
    ) -> AsyncIterator[SseEvent]:
        """Subscribe to a game's live SSE event stream using bot authentication."""
        if not self.base_url:
            raise DiceFrameHTTPError("DiceFrame base URL is not configured")
        if not self.bot_token:
            raise DiceFrameHTTPError("DiceFrame Bot API token is not configured")
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.timeout_sec)
            self._session = aiohttp.ClientSession(timeout=timeout)
        headers: dict[str, str] = {
            "X-Bot-Token": self.bot_token,
            "X-Bot-Actor": str(actor or ""),
            "Accept": "text/event-stream",
            "Cache-Control": "no-cache",
        }
        if cursor:
            headers["Last-Event-ID"] = str(cursor)
        language = _request_language.get()
        if language:
            headers["Accept-Language"] = language
        url = f"{self.base_url}/api/games/{quote(game_key, safe='')}/sse"
        sse_timeout = aiohttp.ClientTimeout(
            total=None,
            sock_connect=max(1.0, float(connect_timeout or 10.0)),
            sock_read=None,
        )
        async with self._session.get(url, headers=headers, timeout=sse_timeout) as response:
            if response.status >= 400:
                try:
                    data = await response.json(content_type=None)
                except Exception:
                    text = await response.text()
                    raise DiceFrameHTTPError(
                        f"SSE request failed: HTTP {response.status} {text[:120]}",
                        status=response.status,
                    ) from None
                error = (
                    (data.get("error") or data.get("message"))
                    if isinstance(data, dict) else ""
                ) or f"HTTP {response.status}"
                code = str(data.get("error_code") or data.get("code") or "") if isinstance(data, dict) else ""
                raise DiceFrameHTTPError(str(error), status=response.status, code=code)

            event_name = ""
            event_id = ""
            data_lines: list[str] = []
            while True:
                raw_line = await response.content.readline()
                if not raw_line:
                    if data_lines:
                        yield _build_sse_event(event_name, event_id, data_lines)
                    break
                line = raw_line.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    if data_lines:
                        yield _build_sse_event(event_name, event_id, data_lines)
                        event_name = ""
                        event_id = ""
                        data_lines = []
                    continue
                if line.startswith(":"):
                    continue
                field, _sep, value = line.partition(":")
                if value.startswith(" "):
                    value = value[1:]
                if field == "event":
                    event_name = value
                elif field == "id":
                    event_id = value
                elif field == "data":
                    data_lines.append(value)

    async def public_config(self) -> dict[str, Any]:
        return await self._request("GET", "/api/config", auth=False)

    async def build_join_link(self, game_key: str, user: str = "") -> str:
        try:
            config = await self.public_config()
            base = str(config.get("public_base_url") or "").strip() or self.base_url
        except Exception:
            base = self.base_url
        return build_join_link(base, game_key, user)

    async def _request(self, method: str, path: str, *, actor: str = "", auth: bool = True, **kwargs: Any) -> dict[str, Any]:
        if not self.base_url:
            raise DiceFrameHTTPError("未配置 DiceFrame 服务地址")
        if auth and not self.bot_token:
            raise DiceFrameHTTPError("未配置 DiceFrame Bot API Token；请到 DiceFrame 设置 → Bot API 复制")
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.timeout_sec)
            self._session = aiohttp.ClientSession(timeout=timeout)

        headers = dict(kwargs.pop("headers", {}) or {})
        if auth:
            headers["X-Bot-Token"] = self.bot_token
        if actor:
            headers["X-Bot-Actor"] = actor
        language = _request_language.get()
        if language and "Accept-Language" not in headers:
            headers["Accept-Language"] = language

        async with self._session.request(method, self.base_url + path, headers=headers, **kwargs) as response:
            try:
                data = await response.json(content_type=None)
            except Exception as exc:
                text = await response.text()
                raise DiceFrameHTTPError(
                    f"DiceFrame 返回了非 JSON 响应：HTTP {response.status} {text[:120]}",
                    status=response.status,
                ) from exc
            if response.status >= 400:
                error = data.get("error") or data.get("message") or f"HTTP {response.status}"
                raise DiceFrameHTTPError(
                    str(error),
                    status=response.status,
                    code=str(data.get("error_code") or data.get("code") or ""),
                )
            if isinstance(data, dict) and data.get("ok") is False:
                raise DiceFrameHTTPError(
                    str(data.get("error") or data.get("narration") or "DiceFrame 请求失败"),
                    code=str(data.get("error_code") or data.get("code") or ""),
                )
            return data if isinstance(data, dict) else {"data": data}


def _build_sse_event(event_name: str, event_id: str, data_lines: list[str]) -> SseEvent:
    raw_data = "\n".join(data_lines)
    parsed: dict[str, Any] | str = raw_data
    try:
        loaded = json.loads(raw_data)
        if isinstance(loaded, dict):
            parsed = loaded
    except (ValueError, TypeError):
        pass
    return SseEvent(
        event=event_name or "message",
        event_id=event_id,
        data=parsed,
        raw_data=raw_data,
    )


def build_join_link(base_url: str, game_key: str, user: str = "") -> str:
    parsed = urlparse(str(base_url or "").strip())
    if not parsed.scheme:
        parsed = urlparse("http://" + str(base_url or "").strip())
    path = (parsed.path or "").rstrip("/") + "/"
    query = urlencode({"game": game_key, "share": "1", **({"user": user} if user else {})})
    return urlunparse((parsed.scheme, parsed.netloc, path, "", "", f"/join?{query}"))
