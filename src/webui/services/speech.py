"""WebUI speech domain: access checks, voice catalog and synthesis delegation."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Any, Callable

from src.tts import (
    SpeechRequest,
    VoiceProfile,
    kokoro_voice_catalog,
    list_archetypes,
    preview_sample_text,
)
from src.llm.parser import sanitize_narration
from src.localization.messages import t

_OPENAI_BUILTIN_VOICES = (
    "alloy", "ash", "ballad", "coral", "echo", "fable",
    "nova", "onyx", "sage", "shimmer", "verse",
)

# 常见 OpenAI 兼容国产语音服务商的推荐音色目录（用于拉取远端列表前的即选即用）
_CLOUD_PRESET_VOICES: tuple[tuple[str, tuple[tuple[str, str, str], ...]], ...] = (
    ("siliconflow", (
        ("FunAudioLLM/CosyVoice2-0.5B:alex", "Alex · Male Steady (SiliconFlow)", "zh-CN"),
        ("FunAudioLLM/CosyVoice2-0.5B:anna", "Anna · Female Steady (SiliconFlow)", "zh-CN"),
        ("FunAudioLLM/CosyVoice2-0.5B:bella", "Bella · Young Girl (SiliconFlow)", "zh-CN"),
        ("FunAudioLLM/CosyVoice2-0.5B:benjamin", "Benjamin · Deep Male (SiliconFlow)", "zh-CN"),
        ("FunAudioLLM/CosyVoice2-0.5B:charles", "Charles · Warm Male (SiliconFlow)", "zh-CN"),
        ("FunAudioLLM/CosyVoice2-0.5B:claire", "Claire · Gentle Female (SiliconFlow)", "zh-CN"),
        ("FunAudioLLM/CosyVoice2-0.5B:david", "David · Bright Male (SiliconFlow)", "zh-CN"),
        ("FunAudioLLM/CosyVoice2-0.5B:diana", "Diana · Bright Female (SiliconFlow)", "zh-CN"),
    )),
    ("dashscope", (
        ("Cherry", "Cherry · Female Bright (Qwen-TTS)", "zh-CN"),
        ("Ethan", "Ethan · Male Steady (Qwen-TTS)", "zh-CN"),
        ("Chelsie", "Chelsie · Female Warm (Qwen-TTS)", "zh-CN"),
        ("Serena", "Serena · Female Poised (Qwen-TTS)", "zh-CN"),
    )),
)

_EDGE_TTS_BUILTIN_VOICES = (
    ("zh-CN-XiaoxiaoNeural", "晓晓（女声·温柔）"),
    ("zh-CN-XiaoyiNeural", "晓伊（女声·活泼）"),
    ("zh-CN-YunjianNeural", "云健（男声·浑厚）"),
    ("zh-CN-YunxiNeural", "云希（男声·阳光）"),
    ("zh-CN-YunxiaNeural", "云夏（男声·少年）"),
    ("zh-CN-YunyangNeural", "云扬（男声·播音）"),
    ("zh-CN-liaoning-XiaobeiNeural", "Xiaobei (zh-CN · Liaoning)"),
    ("zh-CN-shaanxi-XiaoniNeural", "Xiaoni (zh-CN · Shaanxi)"),
    ("zh-HK-HiuMaanNeural", "HiuMaan (zh-HK · Female)"),
    ("zh-HK-WanLungNeural", "WanLung (zh-HK · Male)"),
    ("zh-TW-HsiaoChenNeural", "HsiaoChen (zh-TW · Female)"),
    ("zh-TW-YunJheNeural", "YunJhe (zh-TW · Male)"),
    ("ja-JP-NanamiNeural", "七海（日语·女声）"),
    ("ja-JP-KeitaNeural", "圭太（日语·男声）"),
    ("en-US-AriaNeural", "Aria（英语·女声）"),
    ("en-US-JennyNeural", "Jenny (en-US · Female)"),
    ("en-US-AnaNeural", "Ana (en-US · Young Girl)"),
    ("en-US-EmmaMultilingualNeural", "Emma (Multilingual · Female)"),
    ("en-US-GuyNeural", "Guy（英语·男声）"),
    ("en-US-AndrewNeural", "Andrew (en-US · Narrator)"),
    ("en-US-BrianNeural", "Brian (en-US · Deep Male)"),
    ("en-US-ChristopherNeural", "Christopher (en-US · Male)"),
    ("en-GB-SoniaNeural", "Sonia (en-GB · Female)"),
    ("en-GB-RyanNeural", "Ryan (en-GB · Male)"),
)


GameKey = tuple[str, ...]


@dataclass(frozen=True)
class SpeechDependencies:
    backend: Any
    plugin_host: Any | None
    get_instance: Callable[[GameKey], Any | None]
    parse_game_key: Callable[[str], GameKey]


def _plugin_voice_profiles(
    dependencies: SpeechDependencies,
) -> list[dict[str, Any]]:
    host = dependencies.plugin_host
    if not host or not hasattr(host, "list_voice_profiles"):
        return []
    return list(host.list_voice_profiles())


def _voice_profiles(
    dependencies: SpeechDependencies,
    *,
    include_personal: bool = True,
) -> list[dict[str, Any]]:
    personal = list(dependencies.backend.personal_voice_profiles()) if include_personal else []
    return [
        *personal,
        *_plugin_voice_profiles(dependencies),
    ]


def list_voices(
    dependencies: SpeechDependencies,
    *,
    include_personal: bool = True,
) -> dict[str, Any]:
    service = dependencies.backend
    profiles = _voice_profiles(dependencies, include_personal=include_personal)
    voices = [VoiceProfile.from_mapping(item).public_dict() for item in profiles]
    known = {voice["id"] for voice in voices}
    if service.provider_id == "openai-compatible":
        for remote in (service.cached_remote_voices() if hasattr(service, "cached_remote_voices") else []):
            vid = str(remote.get("id") or "")
            if vid and vid not in known:
                known.add(vid)
                voices.append(remote)
        endpoint_hint = f"{getattr(service, 'base_url', '')} {getattr(service, 'model', '')}".lower()
        for keyword, presets in _CLOUD_PRESET_VOICES:
            if keyword in endpoint_hint:
                for voice_id, name, lang in presets:
                    if voice_id not in known:
                        known.add(voice_id)
                        voices.append({
                            "id": voice_id,
                            "name": name,
                            "engine": "openai-compatible",
                            "voice_id": voice_id,
                            "language": lang,
                            "description": "",
                            "plugin_id": "",
                            "plugin_name": "",
                            "preview_url": "",
                            "license": "provider",
                            "source": "preset",
                        })
        for voice_id in _OPENAI_BUILTIN_VOICES:
            if voice_id not in known:
                voices.append({
                    "id": voice_id,
                    "name": voice_id.title(),
                    "engine": "openai-compatible",
                    "voice_id": voice_id,
                    "language": "",
                    "description": "",
                    "plugin_id": "",
                    "plugin_name": "",
                    "preview_url": "",
                    "license": "provider",
                })
    elif service.provider_id == "local-kokoro":
        for item in kokoro_voice_catalog():
            if item["id"] not in known:
                known.add(item["id"])
                voices.append(item)
    elif service.provider_id == "edge-tts":
        for voice_id, name in _EDGE_TTS_BUILTIN_VOICES:
            if voice_id not in known:
                voices.append({
                    "id": voice_id,
                    "name": name,
                    "engine": "edge-tts",
                    "voice_id": voice_id,
                    "language": voice_id.rsplit("-", 1)[0],
                    "description": "",
                    "plugin_id": "",
                    "plugin_name": "",
                    "preview_url": "",
                    "license": "provider",
                })
    return {
        "ok": True,
        **service.public_config(),
        "voices": voices,
        "archetypes": list_archetypes(),
    }


def list_personal_profiles(dependencies: SpeechDependencies) -> dict[str, Any]:
    profiles = dependencies.backend.editable_voice_profiles()
    return {"ok": True, "profiles": profiles, "total": len(profiles)}


def save_personal_profile(
    dependencies: SpeechDependencies,
    profile_id: str,
    values: dict[str, Any],
    *,
    file_data: str = "",
    file_name: str = "",
) -> dict[str, Any]:
    profile = dependencies.backend.save_voice_profile(
        profile_id,
        values,
        file_data=file_data,
        file_name=file_name,
    )
    return {"ok": True, "profile": profile}


def delete_personal_profile(
    dependencies: SpeechDependencies, profile_id: str,
) -> dict[str, Any]:
    dependencies.backend.delete_voice_profile(profile_id)
    return {"ok": True}


async def synthesize(
    dependencies: SpeechDependencies,
    game_key: str,
    user_id: str,
    text: str,
    voice: str = "",
    language: str = "zh-CN",
    speed: float = 1.0,
    owner: bool = False,
):
    inst = dependencies.get_instance(dependencies.parse_game_key(game_key))
    if inst is None:
        raise KeyError("游戏不存在")
    if not user_id or not (owner or user_id == inst.gm_uid or user_id in inst.players):
        raise PermissionError(t("webui.services.speech.identity_not_in_game"))
    if not _is_public_game_text(inst, text):
        raise PermissionError(t("webui.services.speech.public_timeline_only"))
    return await dependencies.backend.synthesize(
        SpeechRequest(text=text, voice=voice, language=language, speed=speed),
        _voice_profiles(dependencies),
    )


def _is_public_game_text(inst: Any, requested: str) -> bool:
    needle = _speech_signature(requested)
    if not needle:
        return False
    for entry in getattr(inst, "log", []) or []:
        if not isinstance(entry, dict):
            continue
        narration = sanitize_narration(str(entry.get("gm_response") or ""))
        if needle in _speech_signature(narration):
            return True
        actions = entry.get("player_actions") or entry.get("actions") or []
        if isinstance(actions, dict):
            action_texts = actions.values()
        elif isinstance(actions, list):
            action_texts = (
                action.get("text") or action.get("action") or ""
                if isinstance(action, dict) else action
                for action in actions
                if not isinstance(action, dict) or action.get("user_id") != "system"
            )
        else:
            action_texts = []
        if any(needle in _speech_signature(str(value or "")) for value in action_texts):
            return True
    return False


def _speech_signature(value: str) -> str:
    """Compare rendered chunks with source logs while ignoring markup and spacing."""
    plain = html.unescape(re.sub(r"<[^>]+>", "", str(value or "")))
    return "".join(char.casefold() for char in plain if char.isalnum())


async def test_synthesis(
    dependencies: SpeechDependencies,
    text: str,
    voice: str = "",
    language: str = "zh-CN",
    speed: float = 1.0,
):
    return await dependencies.backend.synthesize(
        SpeechRequest(text=text, voice=voice, language=language, speed=speed),
        _voice_profiles(dependencies),
    )


_ALLOWED_PREVIEW_LANGUAGES = frozenset({"zh-CN", "zh", "en", "en-US", "ja", "ja-JP", "de", "de-DE", "ru", "ru-RU"})


async def preview_voice(
    dependencies: SpeechDependencies,
    voice: str = "",
    language: str = "zh-CN",
    speed: float = 1.0,
    *,
    include_personal: bool = True,
):
    """Synthesize a fixed server-owned short sample sentence for voice picking."""
    clean_lang = str(language or "zh-CN").strip()
    if clean_lang not in _ALLOWED_PREVIEW_LANGUAGES:
        clean_lang = "zh-CN"
    clean_speed = round(min(2.0, max(0.5, float(speed or 1.0))), 1)
    clean_voice = str(voice or "").strip()
    if clean_voice:
        if clean_voice.startswith("personal:") and not include_personal:
            raise PermissionError(t("webui.routes.speech.profiles_admin_only"))
        catalog = list_voices(dependencies, include_personal=include_personal)
        allowed_ids = {
            str(item.get("id") or "")
            for item in catalog.get("voices") or []
            if isinstance(item, dict)
        } | {
            str(item.get("id") or "")
            for item in catalog.get("archetypes") or []
            if isinstance(item, dict)
        }
        if clean_voice not in allowed_ids:
            raise ValueError(t("tts.service.unknown_voice", voice=clean_voice))
    sample = preview_sample_text(clean_lang)
    return await dependencies.backend.synthesize(
        SpeechRequest(text=sample, voice=clean_voice, language=clean_lang, speed=clean_speed),
        _voice_profiles(dependencies, include_personal=include_personal),
    )


class WebSpeechService:
    """Voice catalogs and game-scoped synthesis over explicit dependencies."""

    def __init__(self, dependencies: SpeechDependencies) -> None:
        self._dependencies = dependencies

    def list_voices(self, *, include_personal: bool = True) -> dict[str, Any]:
        return list_voices(self._dependencies, include_personal=include_personal)

    def list_personal_profiles(self) -> dict[str, Any]:
        return list_personal_profiles(self._dependencies)

    def save_personal_profile(
        self,
        profile_id: str,
        values: dict[str, Any],
        *,
        file_data: str = "",
        file_name: str = "",
    ) -> dict[str, Any]:
        return save_personal_profile(
            self._dependencies,
            profile_id,
            values,
            file_data=file_data,
            file_name=file_name,
        )

    def delete_personal_profile(self, profile_id: str) -> dict[str, Any]:
        return delete_personal_profile(self._dependencies, profile_id)

    async def synthesize(
        self,
        game_key: str,
        user_id: str,
        text: str,
        voice: str = "",
        language: str = "zh-CN",
        speed: float = 1.0,
        owner: bool = False,
    ):
        return await synthesize(
            self._dependencies,
            game_key,
            user_id,
            text,
            voice,
            language,
            speed,
            owner,
        )

    async def test_synthesis(
        self,
        text: str,
        voice: str = "",
        language: str = "zh-CN",
        speed: float = 1.0,
    ):
        return await test_synthesis(
            self._dependencies, text, voice, language, speed,
        )

    async def preview_voice(
        self,
        voice: str = "",
        language: str = "zh-CN",
        speed: float = 1.0,
        *,
        include_personal: bool = True,
    ):
        return await preview_voice(
            self._dependencies,
            voice,
            language,
            speed,
            include_personal=include_personal,
        )

    def local_tts_status(self) -> dict[str, Any]:
        return {"ok": True, "model": self._dependencies.backend.local_tts_status()}

    async def install_local_tts(self, *, custom_source_url: str = "") -> dict[str, Any]:
        status = await self._dependencies.backend.install_local_tts(custom_source_url=custom_source_url)
        return {"ok": True, "model": status}

    async def install_local_tts_from_zip(self, payload: bytes) -> dict[str, Any]:
        status = await self._dependencies.backend.install_local_tts_from_zip(payload)
        return {"ok": True, "model": status}

    def uninstall_local_tts(self) -> dict[str, Any]:
        status = self._dependencies.backend.uninstall_local_tts()
        return {"ok": True, "model": status}

    async def install_local_tts_runtime(self) -> dict[str, Any]:
        result = await self._dependencies.backend.install_local_tts_runtime()
        return {"ok": True, **result, "model": self._dependencies.backend.local_tts_status()}

    async def refresh_remote_voices(self) -> dict[str, Any]:
        remote = await self._dependencies.backend.refresh_remote_voices()
        catalog = list_voices(self._dependencies)
        catalog["fetched_count"] = len(remote)
        return catalog
