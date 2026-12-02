"""Text-to-speech provider abstraction used by DiceFrame's WebUI and plugins."""

from .archetypes import (
    ARCHETYPE_MAP,
    ARCHETYPE_PREFIX,
    ARCHETYPE_REF_MAP,
    VOICE_ARCHETYPES,
    VoiceArchetype,
    auto_cast_archetype,
    get_archetype,
    is_archetype_ref,
    list_archetypes,
    preview_sample_text,
    resolve_archetype_voice,
)
from .contracts import SpeechAudio, SpeechRequest, VoiceProfile
from .local_models import LocalTtsModelError, kokoro_voice_catalog
from .service import SpeechService, SpeechServiceError
from .profile_store import VoiceProfileStore

__all__ = [
    "ARCHETYPE_MAP",
    "ARCHETYPE_PREFIX",
    "ARCHETYPE_REF_MAP",
    "VOICE_ARCHETYPES",
    "VoiceArchetype",
    "auto_cast_archetype",
    "get_archetype",
    "is_archetype_ref",
    "list_archetypes",
    "preview_sample_text",
    "resolve_archetype_voice",
    "LocalTtsModelError",
    "kokoro_voice_catalog",
    "SpeechAudio",
    "SpeechRequest",
    "SpeechService",
    "SpeechServiceError",
    "VoiceProfileStore",
    "VoiceProfile",
]
