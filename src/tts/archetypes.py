"""Cross-engine voice archetypes and deterministic NPC auto-casting.

Character cards and NPCs can bind ``archetype:<id>`` instead of a
provider-specific voice ID so switching between ``edge-tts``, ``local-kokoro``,
``openai-compatible`` and ``browser`` never breaks saved voice assignments.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from src.localization.messages import t as _t

ARCHETYPE_PREFIX = "archetype:"


@dataclass(frozen=True)
class VoiceArchetype:
    id: str
    gender: str  # "male" | "female" | "neutral"
    age_group: str  # "teen" | "youth" | "mature" | "elder" | "adult"
    browser_pitch: float
    browser_rate: float
    browser_tokens: tuple[str, ...]
    edge_zh: str
    edge_en: str
    edge_ja: str
    openai_voice: str
    kokoro_sid: int

    @property
    def ref(self) -> str:
        return f"{ARCHETYPE_PREFIX}{self.id}"

    def public_dict(self) -> dict[str, Any]:
        return {
            "id": self.ref,
            "archetype_id": self.id,
            "gender": self.gender,
            "age_group": self.age_group,
            "browser_pitch": self.browser_pitch,
            "browser_rate": self.browser_rate,
            "browser_tokens": list(self.browser_tokens),
        }


VOICE_ARCHETYPES: tuple[VoiceArchetype, ...] = (
    VoiceArchetype(
        id="narrator",
        gender="neutral",
        age_group="adult",
        browser_pitch=0.95,
        browser_rate=0.96,
        browser_tokens=("Yunyang", "Xiaoxiao", "zh-CN", "Chinese"),
        edge_zh="zh-CN-YunyangNeural",
        edge_en="en-US-AndrewNeural",
        edge_ja="ja-JP-KeitaNeural",
        openai_voice="sage",
        kokoro_sid=57,
    ),
    VoiceArchetype(
        id="female_teen",
        gender="female",
        age_group="teen",
        browser_pitch=1.35,
        browser_rate=1.06,
        browser_tokens=("Xiaoyi", "Xiaoxiao", "Female", "zh-CN"),
        edge_zh="zh-CN-XiaoyiNeural",
        edge_en="en-US-AnaNeural",
        edge_ja="ja-JP-NanamiNeural",
        openai_voice="shimmer",
        kokoro_sid=38,
    ),
    VoiceArchetype(
        id="female_youth",
        gender="female",
        age_group="youth",
        browser_pitch=1.18,
        browser_rate=1.0,
        browser_tokens=("Xiaoxiao", "Xiaoyi", "Female", "zh-CN"),
        edge_zh="zh-CN-XiaoxiaoNeural",
        edge_en="en-US-AriaNeural",
        edge_ja="ja-JP-NanamiNeural",
        openai_voice="nova",
        kokoro_sid=19,
    ),
    VoiceArchetype(
        id="female_mature",
        gender="female",
        age_group="mature",
        browser_pitch=1.02,
        browser_rate=0.95,
        browser_tokens=("Huihui", "HsiaoChen", "Female", "zh-CN"),
        edge_zh="zh-TW-HsiaoChenNeural",
        edge_en="en-US-JennyNeural",
        edge_ja="ja-JP-NanamiNeural",
        openai_voice="coral",
        kokoro_sid=24,
    ),
    VoiceArchetype(
        id="female_elder",
        gender="female",
        age_group="elder",
        browser_pitch=0.88,
        browser_rate=0.88,
        browser_tokens=("Huihui", "Xiaoni", "Female", "zh-CN"),
        edge_zh="zh-CN-shaanxi-XiaoniNeural",
        edge_en="en-GB-SoniaNeural",
        edge_ja="ja-JP-NanamiNeural",
        openai_voice="ballad",
        kokoro_sid=46,
    ),
    VoiceArchetype(
        id="male_teen",
        gender="male",
        age_group="teen",
        browser_pitch=1.22,
        browser_rate=1.05,
        browser_tokens=("Yunxia", "Yunxi", "Male", "zh-CN"),
        edge_zh="zh-CN-YunxiaNeural",
        edge_en="en-US-ChristopherNeural",
        edge_ja="ja-JP-KeitaNeural",
        openai_voice="echo",
        kokoro_sid=89,
    ),
    VoiceArchetype(
        id="male_youth",
        gender="male",
        age_group="youth",
        browser_pitch=1.04,
        browser_rate=1.0,
        browser_tokens=("Yunxi", "Kangkang", "Male", "zh-CN"),
        edge_zh="zh-CN-YunxiNeural",
        edge_en="en-US-GuyNeural",
        edge_ja="ja-JP-KeitaNeural",
        openai_voice="alloy",
        kokoro_sid=76,
    ),
    VoiceArchetype(
        id="male_mature",
        gender="male",
        age_group="mature",
        browser_pitch=0.85,
        browser_rate=0.95,
        browser_tokens=("Yunjian", "Kangkang", "Male", "zh-CN"),
        edge_zh="zh-CN-YunjianNeural",
        edge_en="en-US-BrianNeural",
        edge_ja="ja-JP-KeitaNeural",
        openai_voice="onyx",
        kokoro_sid=82,
    ),
    VoiceArchetype(
        id="male_elder",
        gender="male",
        age_group="elder",
        browser_pitch=0.72,
        browser_rate=0.86,
        browser_tokens=("Yunyang", "Yunjian", "Male", "zh-CN"),
        edge_zh="zh-TW-YunJheNeural",
        edge_en="en-GB-RyanNeural",
        edge_ja="ja-JP-KeitaNeural",
        openai_voice="ash",
        kokoro_sid=62,
    ),
    VoiceArchetype(
        id="mysterious",
        gender="neutral",
        age_group="adult",
        browser_pitch=0.82,
        browser_rate=0.90,
        browser_tokens=("HiuMaan", "Xiaoxiao", "Yunxi", "zh-CN"),
        edge_zh="zh-HK-HiuMaanNeural",
        edge_en="en-US-EmmaMultilingualNeural",
        edge_ja="ja-JP-NanamiNeural",
        openai_voice="verse",
        kokoro_sid=52,
    ),
)

ARCHETYPE_MAP: dict[str, VoiceArchetype] = {item.id: item for item in VOICE_ARCHETYPES}
ARCHETYPE_REF_MAP: dict[str, VoiceArchetype] = {item.ref: item for item in VOICE_ARCHETYPES}
CHARACTER_ARCHETYPES: tuple[VoiceArchetype, ...] = tuple(
    item for item in VOICE_ARCHETYPES if item.id != "narrator"
)

_BRACKET_COMMENT = re.compile(r"[\uff08(][^\uff09)]*[\uff09)]")
_SPACES = re.compile(r"\s+")


def _hint_tokens(key: str) -> tuple[str, ...]:
    zh_raw = _t(f"tts.messages.{key}", "zh-CN")
    en_raw = _t(f"tts.messages.{key}", "en")
    return tuple(
        token.strip().lower()
        for raw in (zh_raw, en_raw)
        for token in raw.split(",")
        if token.strip()
    )


def _has_hint(text_lower: str, key: str) -> bool:
    return any(token in text_lower for token in _hint_tokens(key))


def is_archetype_ref(value: str) -> bool:
    return str(value or "").strip().startswith(ARCHETYPE_PREFIX)


def get_archetype(value: str) -> VoiceArchetype | None:
    raw = str(value or "").strip()
    if raw.startswith(ARCHETYPE_PREFIX):
        return ARCHETYPE_MAP.get(raw[len(ARCHETYPE_PREFIX):])
    return ARCHETYPE_MAP.get(raw)


def list_archetypes() -> list[dict[str, Any]]:
    return [item.public_dict() for item in VOICE_ARCHETYPES]


def preview_sample_text(language: str = "zh-CN") -> str:
    return _t("tts.messages.preview_sample", language or "zh-CN")


def resolve_archetype_voice(
    provider_id: str,
    voice_ref: str,
    *,
    language: str = "zh-CN",
) -> str | None:
    """Resolve ``archetype:<id>`` to a concrete provider voice ID.

    Returns ``None`` if ``voice_ref`` is not a valid archetype reference or if
    the provider has no built-in mapping for it.
    """
    archetype = ARCHETYPE_REF_MAP.get(str(voice_ref or "").strip())
    if archetype is None:
        return None
    lang = str(language or "zh-CN").strip().lower()
    if provider_id == "edge-tts":
        if lang.startswith("en"):
            return archetype.edge_en
        if lang.startswith("ja"):
            return archetype.edge_ja
        return archetype.edge_zh
    if provider_id == "openai-compatible":
        return archetype.openai_voice
    if provider_id == "local-kokoro":
        return f"kokoro:{archetype.kokoro_sid}"
    return None


def _normalize_speaker_name(name: Any) -> str:
    cleaned = _BRACKET_COMMENT.sub("", str(name or ""))
    return _SPACES.sub("", cleaned).strip().lower()


def _stable_rank(name: str, count: int) -> int:
    digest = hashlib.sha1(_normalize_speaker_name(name).encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % max(1, count)


def auto_cast_archetype(
    name: str,
    metadata: Mapping[str, Any] | None = None,
    *,
    used_refs: Iterable[str] = (),
) -> VoiceArchetype:
    """Deterministically pick a voice archetype for an uncast NPC/character.

    Matches gender/age/vibe hints first, then picks deterministically from the
    matching pool while preferring archetypes not already used in the scene.
    """
    data = metadata if isinstance(metadata, Mapping) else {}
    parts = [str(name or "")]
    for key in ("name", "character_name", "title", "gender", "sex", "age", "description", "persona", "role", "race"):
        val = data.get(key)
        if val:
            parts.append(str(val))
    text = " ".join(parts)
    lowered = text.lower()

    if _has_hint(lowered, "hints_mystery"):
        return ARCHETYPE_MAP["mysterious"]

    gender: str | None = None
    if _has_hint(lowered, "hints_female"):
        gender = "female"
    elif _has_hint(lowered, "hints_male"):
        gender = "male"

    age_group: str | None = None
    if _has_hint(lowered, "hints_elder"):
        age_group = "elder"
    elif _has_hint(lowered, "hints_mature"):
        age_group = "mature"
    elif _has_hint(lowered, "hints_teen"):
        age_group = "teen"

    pool = list(CHARACTER_ARCHETYPES)
    if gender is not None:
        pool = [item for item in pool if item.gender == gender]
    if age_group is not None:
        aged = [item for item in pool if item.age_group == age_group]
        if aged:
            pool = aged

    used = {str(ref or "").strip() for ref in used_refs if ref}
    unused = [item for item in pool if item.ref not in used]
    candidates = unused or pool
    return candidates[_stable_rank(name, len(candidates))]
