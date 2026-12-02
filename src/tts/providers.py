"""Built-in HTTP TTS provider adapters.

Providers only translate the stable DiceFrame request into an upstream protocol.
Caching, validation and plugin voice resolution remain in ``SpeechService``.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse, urlunparse

import aiohttp

from src.localization.messages import t as _t
from src.openai_endpoints import openai_endpoint_url

from .contracts import SpeechRequest, VoiceProfile
from .local_models import LocalTtsModelError
from .local_service import LocalKokoroService


MAX_UPSTREAM_AUDIO_BYTES = 20 * 1024 * 1024


class ProviderError(RuntimeError):
    pass


@dataclass(frozen=True)
class ProviderAudio:
    body: bytes
    content_type: str


class SpeechProvider(ABC):
    provider_id: str

    def __init__(self, *, base_url: str, api_key: str, model: str, audio_format: str, timeout_seconds: float, proxy_url: str = "") -> None:
        self.base_url = base_url.strip()
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.audio_format = audio_format.strip()
        self.timeout_seconds = max(5.0, min(float(timeout_seconds), 300.0))
        self.proxy_url = proxy_url.strip() or None

    @abstractmethod
    async def synthesize(self, request: SpeechRequest, voice: VoiceProfile | None) -> ProviderAudio:
        raise NotImplementedError

    async def _post_json(self, url: str, payload: dict[str, Any]) -> ProviderAudio:
        headers = {"Accept": "audio/*, application/octet-stream"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        timeout = aiohttp.ClientTimeout(total=self.timeout_seconds, connect=min(15.0, self.timeout_seconds))
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(url, json=payload, headers=headers, proxy=self.proxy_url) as response:
                    if response.status >= 400:
                        detail = (await response.text())[:1000]
                        raise ProviderError(f"TTS 服务返回 HTTP {response.status}: {detail or response.reason}")
                    body = await _read_limited(response)
                    if not body:
                        raise ProviderError("TTS 服务返回了空音频")
                    content_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                    if not content_type.startswith("audio/"):
                        content_type = _content_type_for_format(self.audio_format)
                    return ProviderAudio(body=body, content_type=content_type)
        except ProviderError:
            raise
        except (aiohttp.ClientError, TimeoutError) as exc:
            raise ProviderError(f"无法连接 TTS 服务：{exc}") from exc


class OpenAICompatibleProvider(SpeechProvider):
    provider_id = "openai-compatible"

    async def synthesize(self, request: SpeechRequest, voice: VoiceProfile | None) -> ProviderAudio:
        voice_id = (voice.voice_id if voice else "") or request.voice or "alloy"
        payload = {
            "model": self.model or "tts-1",
            "input": request.text,
            "voice": voice_id,
            "response_format": self.audio_format,
            "speed": max(0.25, min(float(request.speed), 4.0)),
        }
        return await self._post_json(_openai_speech_url(self.base_url), payload)


class GptSovitsProvider(SpeechProvider):
    provider_id = "gpt-sovits"

    async def synthesize(self, request: SpeechRequest, voice: VoiceProfile | None) -> ProviderAudio:
        if voice is None:
            raise ProviderError("GPT-SoVITS 需要选择个人音色或音色预设")
        reference_path = voice.reference_audio_path or (
            str(voice.reference_audio) if voice.reference_audio is not None else ""
        )
        if not reference_path:
            raise ProviderError("GPT-SoVITS 音色缺少参考音频")
        if voice.reference_audio is not None and not voice.reference_audio.is_file():
            raise ProviderError("音色参考音频不存在")
        media_type = {
            "mp3": "wav",
            "opus": "ogg",
            "flac": "wav",
            "pcm": "raw",
        }.get(self.audio_format, self.audio_format)
        payload = {
            "text": request.text,
            "text_lang": _gpt_language(request.language),
            "ref_audio_path": reference_path,
            "prompt_text": voice.prompt_text,
            "prompt_lang": _gpt_language(voice.prompt_language or voice.language or request.language),
            "text_split_method": "cut5",
            "batch_size": 1,
            "media_type": media_type,
            "streaming_mode": False,
            "speed_factor": max(0.6, min(float(request.speed), 1.65)),
        }
        return await self._post_json(_endpoint_url(self.base_url, "tts"), payload)


class EdgeTtsProvider(SpeechProvider):
    """Microsoft Edge online voices through the free read-aloud endpoint.

    Output is always 24 kHz MP3 regardless of ``audio_format``; no key or
    base URL is required, so ``api_key``/``base_url`` stay empty.
    """

    provider_id = "edge-tts"
    DEFAULT_VOICE = "zh-CN-XiaoxiaoNeural"

    async def synthesize(self, request: SpeechRequest, voice: VoiceProfile | None) -> ProviderAudio:
        try:
            import edge_tts
        except ImportError as exc:
            raise ProviderError("缺少 edge-tts 依赖，请执行 pip install -r requirements.txt 安装后重试") from exc
        voice_id = (voice.voice_id if voice else "") or request.voice or self.DEFAULT_VOICE
        if not voice_id.endswith("Neural"):
            raise ProviderError(
                f"无效的 Edge TTS 音色：{voice_id}。请使用 zh-CN-XiaoxiaoNeural 这类以 Neural 结尾的微软音色"
            )
        speed = max(0.5, min(float(request.speed), 5.0))
        communicate = edge_tts.Communicate(
            request.text,
            voice_id,
            rate=f"{int(round((speed - 1) * 100)):+d}%",
            proxy=self.proxy_url or None,
            connect_timeout=max(1, int(min(15.0, self.timeout_seconds))),
            receive_timeout=max(1, int(self.timeout_seconds)),
        )
        try:
            body = await asyncio.wait_for(_collect_edge_audio(communicate), timeout=self.timeout_seconds)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise ProviderError(f"Edge TTS 合成超时（{self.timeout_seconds:.0f} 秒）") from exc
        except (edge_tts.exceptions.EdgeTTSException, aiohttp.ClientError, OSError) as exc:
            raise ProviderError(_format_edge_tts_error(exc, edge_tts)) from exc
        if not body:
            raise ProviderError("Edge TTS 返回了空音频")
        return ProviderAudio(body=body, content_type="audio/mpeg")


def _format_edge_tts_error(exc: Exception, edge_tts_module: Any) -> str:
    status = getattr(exc, "status", None)
    message = str(exc)
    is_403 = status == 403 or "403," in message or "HTTP 403" in message
    if not is_403:
        return _t("tts.messages.edge_generic_error", message=message)
    version = str(getattr(edge_tts_module, "__version__", "") or "").strip()
    constants = getattr(edge_tts_module, "constants", None)
    gec_version = str(getattr(constants, "SEC_MS_GEC_VERSION", "") or "").strip()
    if gec_version.startswith("1-"):
        ver_note = (
            _t("tts.messages.edge_403_outdated_ver", version=version, gec=gec_version)
            if version else _t("tts.messages.edge_403_outdated_gec", gec=gec_version)
        )
        return _t("tts.messages.edge_403_outdated", note=ver_note)
    ver_note = _t("tts.messages.edge_403_ver_note", version=version) if version else ""
    return _t("tts.messages.edge_403_generic", note=ver_note)


async def _collect_edge_audio(communicate: Any) -> bytes:
    chunks = bytearray()
    async for chunk in communicate.stream():
        if chunk.get("type") != "audio":
            continue
        data = chunk.get("data") or b""
        if len(chunks) + len(data) > MAX_UPSTREAM_AUDIO_BYTES:
            raise ProviderError("TTS 音频超过 20 MB 限制")
        chunks.extend(data)
    return bytes(chunks)


async def _read_limited(response: aiohttp.ClientResponse) -> bytes:
    declared = response.content_length
    if declared is not None and declared > MAX_UPSTREAM_AUDIO_BYTES:
        raise ProviderError("TTS 音频超过 20 MB 限制")
    chunks = bytearray()
    async for chunk in response.content.iter_chunked(64 * 1024):
        if len(chunks) + len(chunk) > MAX_UPSTREAM_AUDIO_BYTES:
            raise ProviderError("TTS 音频超过 20 MB 限制")
        chunks.extend(chunk)
    return bytes(chunks)


def _openai_speech_url(base_url: str) -> str:
    return openai_endpoint_url(base_url, "audio/speech")


def _endpoint_url(base_url: str, endpoint: str) -> str:
    parsed = urlparse(base_url.strip())
    path = parsed.path.rstrip("/")
    if not path.endswith("/" + endpoint):
        path += "/" + endpoint
    return urlunparse(parsed._replace(path=path))


def _gpt_language(value: str) -> str:
    text = str(value or "").strip().lower()
    if text.startswith("en"):
        return "en"
    if text.startswith("ja") or text.startswith("jp"):
        return "ja"
    return "zh"


class LocalKokoroProvider(SpeechProvider):
    """On-demand offline Kokoro-82M-v1.1-zh provider via isolated loopback worker."""

    provider_id = "local-kokoro"
    DEFAULT_VOICE = "kokoro:57"

    def __init__(self, *, local_service: LocalKokoroService, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._local_service = local_service

    async def synthesize(self, request: SpeechRequest, voice: VoiceProfile | None) -> ProviderAudio:
        voice_id = (voice.voice_id if voice else "") or request.voice or self.DEFAULT_VOICE
        try:
            body, content_type = await self._local_service.synthesize(
                request.text,
                voice=voice_id,
                speed=request.speed,
                timeout_seconds=self.timeout_seconds,
            )
        except LocalTtsModelError as exc:
            raise ProviderError(str(exc)) from exc
        return ProviderAudio(body=body, content_type=content_type)


async def fetch_openai_compatible_voices(
    *,
    base_url: str,
    api_key: str = "",
    proxy_url: str = "",
    timeout_seconds: float = 8.0,
) -> list[dict[str, Any]]:
    """Best-effort fetch of dynamic voice lists from OpenAI-compatible TTS providers.

    Probes SiliconFlow's ``/audio/voice/list`` and generic ``/audio/voices``
    endpoints and normalizes returned entries into DiceFrame voice dicts.
    """
    clean_base = str(base_url or "").strip()
    if not clean_base:
        return []
    headers: dict[str, str] = {"Accept": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    endpoints = (
        openai_endpoint_url(clean_base, "audio/voice/list"),
        openai_endpoint_url(clean_base, "audio/voices"),
    )
    timeout = aiohttp.ClientTimeout(total=max(3.0, min(float(timeout_seconds), 20.0)))
    proxy = proxy_url.strip() or None
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for url in endpoints:
                try:
                    async with session.get(url, headers=headers, proxy=proxy) as resp:
                        if resp.status >= 400:
                            continue
                        payload = await resp.json(content_type=None)
                except (aiohttp.ClientError, TimeoutError, ValueError):
                    continue
                parsed = _normalize_remote_voice_payload(payload)
                if parsed:
                    return parsed
    except (aiohttp.ClientError, TimeoutError, OSError):
        return []
    return []


def _normalize_remote_voice_payload(payload: Any) -> list[dict[str, Any]]:
    items: Any = None
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, dict):
        for key in ("result", "voices", "data", "items"):
            if isinstance(payload.get(key), list):
                items = payload[key]
                break
    if not isinstance(items, list):
        return []
    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, str):
            vid = item.strip()
            name = vid
            lang = ""
            desc = ""
        elif isinstance(item, dict):
            vid = str(
                item.get("uri")
                or item.get("voice_id")
                or item.get("id")
                or item.get("voice")
                or item.get("name")
                or ""
            ).strip()
            name = str(
                item.get("customName")
                or item.get("display_name")
                or item.get("name")
                or vid
            ).strip()
            lang = str(item.get("language") or item.get("lang") or "").strip()
            desc = str(item.get("description") or item.get("model") or "").strip()
        else:
            continue
        if not vid or vid in seen:
            continue
        seen.add(vid)
        results.append({
            "id": vid,
            "name": name or vid,
            "engine": "openai-compatible",
            "voice_id": vid,
            "language": lang,
            "description": desc,
            "plugin_id": "",
            "plugin_name": "",
            "preview_url": "",
            "license": "provider",
            "source": "remote",
        })
    return results


def _content_type_for_format(value: str) -> str:
    return {
        "mp3": "audio/mpeg",
        "opus": "audio/ogg",
        "aac": "audio/aac",
        "flac": "audio/flac",
        "wav": "audio/wav",
        "pcm": "audio/L16",
    }.get(value, "application/octet-stream")
