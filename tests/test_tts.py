from __future__ import annotations

import base64
import io
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.tts import SpeechRequest, SpeechService, SpeechServiceError, VoiceProfile
from src.tts.providers import (
    EdgeTtsProvider,
    ProviderAudio,
    ProviderError,
    _openai_speech_url,
)
from src.webui.config_update import prepare_config_update
from src.webui.services.speech import (
    SpeechDependencies,
    WebSpeechService,
    _is_public_game_text,
)


def _config(**changes):
    value = {
        "tts_provider": "openai-compatible",
        "tts_base_url": "http://127.0.0.1:8880/v1",
        "tts_api_key": "",
        "tts_model": "kokoro",
        "tts_audio_format": "mp3",
        "tts_default_voice": "alloy",
        "tts_timeout_seconds": 30,
        "tts_cache_mb": 16,
    }
    value.update(changes)
    return value


class _FakeProvider:
    def __init__(self):
        self.calls = 0
        self.voices = []
        self.requests = []

    async def synthesize(self, request, voice):
        self.calls += 1
        self.voices.append(voice)
        self.requests.append(request)
        return ProviderAudio(body=f"audio:{request.text}".encode(), content_type="audio/mpeg")


def _wav_payload(seconds: float = 1.0) -> str:
    output = io.BytesIO()
    with wave.open(output, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x00\x00" * int(16000 * seconds))
    return base64.b64encode(output.getvalue()).decode("ascii")


@pytest.mark.asyncio
async def test_speech_service_caches_identical_requests(tmp_path, monkeypatch):
    service = SpeechService(_config(), tmp_path / "cache")
    provider = _FakeProvider()
    monkeypatch.setattr(service, "_provider", lambda: provider)
    request = SpeechRequest(text="篝火亮了", voice="alloy", language="zh-CN", speed=1.0)

    first = await service.synthesize(request)
    second = await service.synthesize(request)

    assert first.body == "audio:篝火亮了".encode()
    assert first.cached is False
    assert second.cached is True
    assert provider.calls == 1


@pytest.mark.asyncio
async def test_gpt_sovits_requires_personal_voice_or_optional_preset(tmp_path):
    service = SpeechService(
        _config(tts_provider="gpt-sovits", tts_base_url="http://127.0.0.1:9880"),
        tmp_path / "cache",
    )

    with pytest.raises(SpeechServiceError, match="个人音色或已安装的音色预设"):
        await service.synthesize(SpeechRequest(text="测试", voice="missing"), [])


@pytest.mark.asyncio
async def test_personal_gpt_sovits_reference_works_without_plugin_pack(tmp_path, monkeypatch):
    service = SpeechService(
        _config(tts_provider="gpt-sovits", tts_base_url="http://127.0.0.1:9880"),
        tmp_path / "cache",
    )
    saved = service.save_voice_profile(
        "",
        {
            "name": "个人旁白",
            "engine": "gpt-sovits",
            "prompt_text": "篝火已经点亮。",
            "prompt_language": "zh-CN",
        },
        file_data=_wav_payload(),
        file_name="narrator.wav",
    )
    provider = _FakeProvider()
    monkeypatch.setattr(service, "_provider", lambda: provider)

    result = await service.synthesize(
        SpeechRequest(text="新的冒险开始了。", voice=saved["id"]),
        service.personal_voice_profiles(),
    )

    assert result.body.startswith(b"audio:")
    assert provider.voices[0].source == "personal"
    assert provider.voices[0].reference_audio.is_file()
    assert service.editable_voice_profiles()[0]["has_reference_audio"] is True
    assert "_reference_audio_path" not in service.editable_voice_profiles()[0]


def test_personal_openai_voice_id_and_server_reference_are_provider_native(tmp_path):
    service = SpeechService(_config(), tmp_path / "cache")
    openai_voice = service.save_voice_profile(
        "",
        {"name": "AllTalk Alice", "engine": "openai-compatible", "voice_id": "alice.wav"},
    )
    gpt_voice = service.save_voice_profile(
        "",
        {
            "name": "容器旁白",
            "engine": "gpt-sovits",
            "prompt_text": "测试文本",
            "server_reference_path": "/reference/narrator.wav",
        },
    )

    runtime = {profile["id"]: profile for profile in service.personal_voice_profiles()}
    assert runtime[openai_voice["id"]]["voice_id"] == "alice.wav"
    assert runtime[gpt_voice["id"]]["reference_audio_path"] == "/reference/narrator.wav"


def test_deleting_personal_voice_removes_unused_reference(tmp_path):
    service = SpeechService(_config(), tmp_path / "cache")
    saved = service.save_voice_profile(
        "",
        {
            "name": "临时音色",
            "engine": "gpt-sovits",
            "prompt_text": "测试文本",
        },
        file_data=_wav_payload(),
        file_name="voice.wav",
    )
    reference = Path(service.personal_voice_profiles()[0]["_reference_audio_path"])

    service.delete_voice_profile(saved["id"])

    assert service.editable_voice_profiles() == []
    assert not reference.exists()


@pytest.mark.asyncio
async def test_removed_plugin_voice_does_not_leak_runtime_id_upstream(tmp_path):
    service = SpeechService(_config(), tmp_path / "cache")

    with pytest.raises(SpeechServiceError, match="未安装或未启用"):
        await service.synthesize(
            SpeechRequest(text="测试", voice="plugin:gone:voice:narrator"),
            [],
        )


def test_browser_provider_needs_no_server_url(tmp_path):
    service = SpeechService(_config(tts_provider="browser", tts_base_url=""), tmp_path / "cache")

    assert service.backend_enabled is False
    assert service.public_config()["provider"] == "browser"


def test_local_tts_endpoint_bypasses_global_proxy(tmp_path):
    service = SpeechService(
        _config(tts_base_url="http://192.168.1.12:8880/v1"),
        tmp_path / "cache",
        proxy_url="http://proxy.example:8080",
    )

    assert service.proxy_url == ""


def test_game_speech_accepts_rendered_public_chunks_only():
    instance = SimpleNamespace(log=[{
        "gm_response": "**火焰**升起。\n---\nSTATE:heat:+1",
        "actions": [{"user_id": "p1", "text": "我检查门锁 [d20=12]"}],
    }])

    assert _is_public_game_text(instance, "火焰升起") is True
    assert _is_public_game_text(instance, "我检查门锁") is True
    assert _is_public_game_text(instance, "请替我朗读任意付费文本") is False


def test_openai_speech_url_accepts_root_v1_and_full_endpoint():
    assert _openai_speech_url("https://example.test") == "https://example.test/v1/audio/speech"
    assert _openai_speech_url("https://example.test/v1") == "https://example.test/v1/audio/speech"
    assert _openai_speech_url("https://example.test/v1/audio/speech") == "https://example.test/v1/audio/speech"


def _edge_provider() -> EdgeTtsProvider:
    return EdgeTtsProvider(
        base_url="", api_key="", model="", audio_format="mp3", timeout_seconds=30,
    )


class _RecordingCommunicate:
    def __init__(self, text: str, voice: str, *, rate: str, proxy: str | None, **_: Any) -> None:
        self.kwargs = {"text": text, "voice": voice, "rate": rate, "proxy": proxy}

    async def stream(self):
        yield {"type": "WordBoundary", "text": "测"}
        yield {"type": "audio", "data": b"mp3-a"}
        yield {"type": "audio", "data": b"mp3-b"}


@pytest.mark.asyncio
async def test_edge_tts_provider_maps_request_to_communicate(monkeypatch):
    import edge_tts

    instances: list[_RecordingCommunicate] = []

    def factory(*args, **kwargs):
        instance = _RecordingCommunicate(*args, **kwargs)
        instances.append(instance)
        return instance

    monkeypatch.setattr(edge_tts, "Communicate", factory)
    provider = _edge_provider()

    audio = await provider.synthesize(SpeechRequest(text="你好", voice="", speed=1.5), None)

    assert audio.body == b"mp3-amp3-b"
    assert audio.content_type == "audio/mpeg"
    assert instances[0].kwargs == {
        "text": "你好",
        "voice": "zh-CN-XiaoxiaoNeural",
        "rate": "+50%",
        "proxy": None,
    }


@pytest.mark.asyncio
async def test_edge_tts_provider_prefers_profile_voice_id(monkeypatch):
    import edge_tts

    instances: list[_RecordingCommunicate] = []

    def factory(*args, **kwargs):
        instance = _RecordingCommunicate(*args, **kwargs)
        instances.append(instance)
        return instance

    monkeypatch.setattr(edge_tts, "Communicate", factory)
    profile = VoiceProfile(id="personal:edge", name="七海", engine="edge-tts", voice_id="ja-JP-NanamiNeural")

    await _edge_provider().synthesize(SpeechRequest(text="テスト", voice="zh-CN-YunxiNeural"), profile)

    assert instances[0].kwargs["voice"] == "ja-JP-NanamiNeural"


@pytest.mark.asyncio
async def test_edge_tts_provider_rejects_non_neural_voice():
    with pytest.raises(ProviderError, match="Neural"):
        await _edge_provider().synthesize(SpeechRequest(text="测试", voice="alloy"), None)


@pytest.mark.asyncio
async def test_edge_tts_provider_rejects_empty_audio(monkeypatch):
    import edge_tts

    class _SilentCommunicate:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def stream(self):
            yield {"type": "WordBoundary", "text": "静"}

    monkeypatch.setattr(edge_tts, "Communicate", _SilentCommunicate)

    with pytest.raises(ProviderError, match="空音频"):
        await _edge_provider().synthesize(SpeechRequest(text="测试"), None)


@pytest.mark.asyncio
async def test_edge_tts_provider_wraps_upstream_errors(monkeypatch):
    from edge_tts.exceptions import EdgeTTSException

    class _BrokenCommunicate:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def stream(self):
            raise EdgeTTSException("websocket closed")
            yield {"type": "audio", "data": b""}  # pragma: no cover

    import edge_tts

    monkeypatch.setattr(edge_tts, "Communicate", _BrokenCommunicate)

    with pytest.raises(ProviderError, match="Edge TTS 合成失败"):
        await _edge_provider().synthesize(SpeechRequest(text="测试"), None)


@pytest.mark.asyncio
async def test_edge_tts_provider_explains_outdated_protocol_403(monkeypatch):
    import aiohttp
    import edge_tts

    class _ForbiddenCommunicate:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def stream(self):
            raise aiohttp.ClientError("403, message='Invalid response status', Sec-MS-GEC-Version=1-143.0.3650.75")
            yield {"type": "audio", "data": b""}  # pragma: no cover

    monkeypatch.setattr(edge_tts, "Communicate", _ForbiddenCommunicate)
    monkeypatch.setattr(edge_tts, "__version__", "7.2.8", raising=False)
    monkeypatch.setattr(edge_tts.constants, "SEC_MS_GEC_VERSION", "1-143.0.3650.75", raising=False)

    with pytest.raises(ProviderError, match="7.2.8.*已过期.*pip install --upgrade"):
        await _edge_provider().synthesize(SpeechRequest(text="测试"), None)


@pytest.mark.asyncio
async def test_edge_tts_provider_explains_current_protocol_403(monkeypatch):
    import aiohttp
    import edge_tts

    class _ForbiddenCommunicate:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def stream(self):
            raise aiohttp.ClientError("403, message='Invalid response status'")
            yield {"type": "audio", "data": b""}  # pragma: no cover

    monkeypatch.setattr(edge_tts, "Communicate", _ForbiddenCommunicate)
    monkeypatch.setattr(edge_tts, "__version__", "7.4.2", raising=False)
    monkeypatch.setattr(edge_tts.constants, "SEC_MS_GEC_VERSION", "2-143.0.3650.75", raising=False)

    with pytest.raises(ProviderError, match="系统时间偏差"):
        await _edge_provider().synthesize(SpeechRequest(text="测试"), None)


def test_edge_tts_needs_no_base_url_or_api_key(tmp_path):
    service = SpeechService(
        _config(tts_provider="edge-tts", tts_base_url="", tts_api_key=""),
        tmp_path / "cache",
    )

    assert service.backend_enabled is True
    assert isinstance(service._provider(), EdgeTtsProvider)


def test_edge_tts_provider_passes_runtime_config_update():
    result = prepare_config_update({"tts_provider": "browser"}, {"tts_provider": "edge-tts"})

    assert result.error == ""
    assert result.state["tts_provider"] == "edge-tts"


def test_edge_tts_builtin_voice_catalog(tmp_path):
    service = SpeechService(_config(tts_provider="edge-tts", tts_base_url=""), tmp_path / "cache")
    web_speech = WebSpeechService(SpeechDependencies(
        backend=service,
        plugin_host=None,
        get_instance=lambda _key: None,
        parse_game_key=lambda raw: (raw,),
    ))

    catalog = web_speech.list_voices()
    voices = {voice["id"]: voice for voice in catalog["voices"]}

    assert catalog["provider"] == "edge-tts"
    assert voices["zh-CN-XiaoxiaoNeural"]["engine"] == "edge-tts"
    assert voices["zh-CN-XiaoxiaoNeural"]["name"].startswith("晓晓")
    assert voices["zh-CN-XiaoxiaoNeural"]["language"] == "zh-CN"
    assert voices["ja-JP-NanamiNeural"]["language"] == "ja-JP"


@pytest.mark.asyncio
async def test_edge_tts_personal_voice_alias_synthesizes(tmp_path, monkeypatch):
    service = SpeechService(_config(tts_provider="edge-tts", tts_base_url=""), tmp_path / "cache")
    saved = service.save_voice_profile(
        "",
        {"name": "韩语女声", "engine": "edge-tts", "voice_id": "ko-KR-SunHiNeural"},
    )
    provider = _FakeProvider()
    monkeypatch.setattr(service, "_provider", lambda: provider)

    result = await service.synthesize(
        SpeechRequest(text="测试", voice=saved["id"]),
        service.personal_voice_profiles(),
    )

    assert result.body.startswith(b"audio:")
    assert provider.voices[0].voice_id == "ko-KR-SunHiNeural"
    assert provider.voices[0].source == "personal"


def test_edge_tts_personal_voice_requires_voice_id(tmp_path):
    service = SpeechService(_config(tts_provider="edge-tts", tts_base_url=""), tmp_path / "cache")

    with pytest.raises(ValueError, match="voice ID"):
        service.save_voice_profile("", {"name": "缺 ID", "engine": "edge-tts"})


@pytest.mark.asyncio
async def test_speech_service_resolves_cross_engine_archetypes(tmp_path, monkeypatch):
    from src.tts.archetypes import auto_cast_archetype, list_archetypes

    edge_service = SpeechService(_config(tts_provider="edge-tts", tts_base_url=""), tmp_path / "cache-edge")
    edge_provider = _FakeProvider()
    monkeypatch.setattr(edge_service, "_provider", lambda: edge_provider)
    await edge_service.synthesize(SpeechRequest(text="你好", voice="archetype:female_teen", language="zh-CN"))
    assert edge_provider.requests[0].voice == "zh-CN-XiaoyiNeural"

    openai_service = SpeechService(_config(tts_provider="openai-compatible"), tmp_path / "cache-oa")
    oa_provider = _FakeProvider()
    monkeypatch.setattr(openai_service, "_provider", lambda: oa_provider)
    await openai_service.synthesize(SpeechRequest(text="Hello", voice="archetype:male_mature", language="en-US"))
    assert oa_provider.requests[0].voice == "onyx"

    with pytest.raises(SpeechServiceError, match="未知"):
        await edge_service.synthesize(SpeechRequest(text="测试", voice="archetype:does_not_exist"))

    assert len(list_archetypes()) == 10
    first = auto_cast_archetype("酒馆老板")
    second = auto_cast_archetype("酒馆老板")
    assert first.ref == second.ref
    assert first.ref.startswith("archetype:")
    avoided = auto_cast_archetype("酒馆老板", used_refs={first.ref})
    assert avoided.ref != first.ref


@pytest.mark.asyncio
async def test_web_speech_preview_uses_fixed_sample_text(tmp_path, monkeypatch):
    service = SpeechService(_config(tts_provider="edge-tts", tts_base_url=""), tmp_path / "cache")
    captured: list[SpeechRequest] = []

    class _CaptureProvider:
        async def synthesize(self, request, voice):
            captured.append(request)
            return ProviderAudio(body=b"sample-mp3", content_type="audio/mpeg")

    monkeypatch.setattr(service, "_provider", lambda: _CaptureProvider())
    web_speech = WebSpeechService(SpeechDependencies(
        backend=service,
        plugin_host=None,
        get_instance=lambda _key: None,
        parse_game_key=lambda raw: (raw,),
    ))

    audio = await web_speech.preview_voice("archetype:female_youth", language="zh-CN", speed=1.0)
    assert audio.body == b"sample-mp3"
    assert captured and "你好" in captured[0].text
    assert web_speech.list_voices()["archetypes"]


@pytest.mark.asyncio
async def test_local_kokoro_config_catalog_and_archetype_resolution(tmp_path, monkeypatch):
    import hashlib

    from src.tts import local_models
    from src.tts.local_models import ESPEAK_FILES, INSTALL_META, MODEL_ID, REQUIRED_FILES
    from src.tts.providers import _normalize_remote_voice_payload

    # 真实校验会读取文件字节，用小体积 fixture 对应的真实哈希替换官方 pin。
    fixture = b"kokoro"
    fixture_sha = hashlib.sha256(fixture).hexdigest()
    fixture_pins = {rel: fixture_sha for rel in (*REQUIRED_FILES, *ESPEAK_FILES)}
    monkeypatch.setattr(local_models, "PINNED_FILE_SHA256", fixture_pins)

    update = prepare_config_update({"tts_provider": "browser"}, {"tts_provider": "local-kokoro"})
    assert update.error == ""
    assert update.state["tts_provider"] == "local-kokoro"

    service = SpeechService(
        _config(tts_provider="local-kokoro", tts_base_url="", tts_api_key=""),
        tmp_path / "cache",
        models_dir=tmp_path / "tts-models",
    )
    assert service.backend_enabled is True
    status = service.local_tts_status()
    assert status["installed"] is False
    assert status["speakers"] == 103

    # 模拟已落盘完整模型文件后校验通过，且启用中不允许卸载（fail closed）
    model_dir = tmp_path / "tts-models" / MODEL_ID
    files_meta = {}
    for rel in (*REQUIRED_FILES, *ESPEAK_FILES):
        target = model_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(fixture)
        files_meta[rel] = {"size": len(fixture), "sha256": fixture_pins[rel]}
    (model_dir / INSTALL_META).write_text(
        __import__("json").dumps({"total_bytes": len(fixture) * len(files_meta), "files": files_meta}),
        encoding="utf-8",
    )
    assert service.local_tts_status()["installed"] is True
    with pytest.raises(SpeechServiceError, match="先切换"):
        service.uninstall_local_tts()

    provider = _FakeProvider()
    monkeypatch.setattr(service, "_provider", lambda: provider)
    await service.synthesize(SpeechRequest(text="测试离线语音", voice="archetype:female_teen", language="zh-CN"))
    assert provider.requests[0].voice == "kokoro:38"

    web_speech = WebSpeechService(SpeechDependencies(
        backend=service,
        plugin_host=None,
        get_instance=lambda _key: None,
        parse_game_key=lambda raw: (raw,),
    ))
    catalog = web_speech.list_voices()
    assert any(item["id"] == "kokoro:57" for item in catalog["voices"])

    # SiliconFlow 预设目录与动态音色解析
    sf_service = SpeechService(
        _config(tts_provider="openai-compatible", tts_base_url="https://api.siliconflow.cn/v1"),
        tmp_path / "cache-sf",
    )
    sf_catalog = WebSpeechService(SpeechDependencies(
        backend=sf_service,
        plugin_host=None,
        get_instance=lambda _key: None,
        parse_game_key=lambda raw: (raw,),
    )).list_voices()
    assert any("CosyVoice2" in item["id"] for item in sf_catalog["voices"])

    parsed = _normalize_remote_voice_payload({"result": [{"uri": "speech:demo:1", "customName": "测试音色"}]})
    assert parsed == [{
        "id": "speech:demo:1",
        "name": "测试音色",
        "engine": "openai-compatible",
        "voice_id": "speech:demo:1",
        "language": "",
        "description": "",
        "plugin_id": "",
        "plugin_name": "",
        "preview_url": "",
        "license": "provider",
        "source": "remote",
    }]


