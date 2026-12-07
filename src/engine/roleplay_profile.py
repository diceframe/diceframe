"""Bounded roleplay & speaking-style profile shared by character cards and AI seats.

Pure presentation / roleplay metadata: never alters rules, checks, DCs, or permissions.
Lives on ``character_sheet["roleplay_profile"]`` (and library cards) alongside
``voice_profile`` so every ruleset can carry how a character speaks and acts when
role-played or hosted by an AI seat.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

ROLEPLAY_PROFILE_FIELDS = frozenset({
    "speech_styles",
    "catchphrase",
    "social_tendency",
    "sample_lines",
})

PRESET_SPEECH_STYLES = (
    "calm_terse",
    "sharp_witted",
    "warm_polite",
    "lively_talkative",
    "archaic_poetic",
    "analytical_cool",
    "blunt_impulsive",
    "cryptic_mysterious",
)

_PRESET_STYLE_DESCRIPTIONS: dict[str, str] = {
    "calm_terse": "calm, measured, and economical with words",
    "sharp_witted": "sharp-tongued, dry-witted, and playfully sarcastic",
    "warm_polite": "warm, considerate, and courteous in tone",
    "lively_talkative": "energetic, expressive, and conversational",
    "archaic_poetic": "formal, refined, and slightly literary or classic in phrasing",
    "analytical_cool": "detached, logical, and observant",
    "blunt_impulsive": "direct, candid, and quick to speak their mind",
    "cryptic_mysterious": "subtle, understated, and fond of hints or metaphor",
}

MAX_SPEECH_STYLES = 4
MAX_STYLE_TAG_CHARS = 32
MAX_CATCHPHRASE_CHARS = 120
MAX_SOCIAL_TENDENCY_CHARS = 180
MAX_SAMPLE_LINES_CHARS = 240


def _clean_text(value: Any, *, max_chars: int, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    text = value.strip()
    if len(text) > max_chars:
        raise ValueError(f"{field} exceeds {max_chars} characters")
    return text


def validate_roleplay_profile(raw: Any) -> dict[str, Any] | None:
    """Validate and normalize a roleplay_profile patch; returns None when empty."""

    if raw is None or raw == {}:
        return None
    if not isinstance(raw, Mapping):
        raise ValueError("roleplay_profile must be an object")
    unknown = set(raw.keys()) - ROLEPLAY_PROFILE_FIELDS
    if unknown:
        raise ValueError(f"unsupported roleplay_profile fields: {sorted(unknown)}")

    styles_raw = raw.get("speech_styles")
    styles: list[str] = []
    if styles_raw is not None:
        if not isinstance(styles_raw, list):
            raise ValueError("speech_styles must be a list")
        seen: set[str] = set()
        for item in styles_raw:
            if not isinstance(item, str):
                raise ValueError("speech_styles entries must be strings")
            clean = item.strip()
            if not clean:
                continue
            if len(clean) > MAX_STYLE_TAG_CHARS:
                raise ValueError(f"speech style tag exceeds {MAX_STYLE_TAG_CHARS} characters")
            if clean not in seen:
                seen.add(clean)
                styles.append(clean)
        if len(styles) > MAX_SPEECH_STYLES:
            raise ValueError(f"at most {MAX_SPEECH_STYLES} speech_styles allowed")

    catchphrase = _clean_text(
        raw.get("catchphrase"), max_chars=MAX_CATCHPHRASE_CHARS, field="catchphrase",
    )
    social_tendency = _clean_text(
        raw.get("social_tendency"), max_chars=MAX_SOCIAL_TENDENCY_CHARS, field="social_tendency",
    )
    sample_lines = _clean_text(
        raw.get("sample_lines"), max_chars=MAX_SAMPLE_LINES_CHARS, field="sample_lines",
    )

    if not (styles or catchphrase or social_tendency or sample_lines):
        return None
    return {
        "speech_styles": styles,
        "catchphrase": catchphrase,
        "social_tendency": social_tendency,
        "sample_lines": sample_lines,
    }


def normalize_roleplay_profile(raw: Any) -> dict[str, Any]:
    """Conservative read-path normalizer for persisted sheets and cards."""

    if not isinstance(raw, Mapping):
        return {}
    styles: list[str] = []
    raw_styles = raw.get("speech_styles")
    if isinstance(raw_styles, list):
        seen: set[str] = set()
        for item in raw_styles:
            if not isinstance(item, str):
                continue
            clean = item.strip()[:MAX_STYLE_TAG_CHARS]
            if clean and clean not in seen and len(styles) < MAX_SPEECH_STYLES:
                seen.add(clean)
                styles.append(clean)
    catchphrase = str(raw.get("catchphrase") or "").strip()[:MAX_CATCHPHRASE_CHARS]
    social_tendency = str(raw.get("social_tendency") or "").strip()[:MAX_SOCIAL_TENDENCY_CHARS]
    sample_lines = str(raw.get("sample_lines") or "").strip()[:MAX_SAMPLE_LINES_CHARS]
    if not (styles or catchphrase or social_tendency or sample_lines):
        return {}
    return {
        "speech_styles": styles,
        "catchphrase": catchphrase,
        "social_tendency": social_tendency,
        "sample_lines": sample_lines,
    }


def format_roleplay_profile_prompt(raw: Any) -> str:
    """Format a validated/normalized roleplay_profile into a concise LLM guidance block."""

    profile = normalize_roleplay_profile(raw)
    if not profile:
        return ""
    lines: list[str] = []
    if profile["speech_styles"]:
        rendered = [
            _PRESET_STYLE_DESCRIPTIONS.get(tag, tag) for tag in profile["speech_styles"]
        ]
        lines.append("- Speaking tone & voice: " + "; ".join(rendered))
    if profile["catchphrase"]:
        lines.append(f"- Verbal habit / mannerism: {profile['catchphrase']}")
    if profile["social_tendency"]:
        lines.append(f"- Action & social habit: {profile['social_tendency']}")
    if profile["sample_lines"]:
        lines.append(
            f"- Example in-character lines (match this voice & rhythm, do not repeat verbatim): "
            f"{profile['sample_lines']}"
        )
    return "\n".join(lines)
