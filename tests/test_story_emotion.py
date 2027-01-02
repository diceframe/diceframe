"""Story dialogue emotion parsing, sanitization, and prompt contract."""
from __future__ import annotations

import json

import pytest

from src.engine.game_instance import GameInstance
from src.engine.story import (
    CANONICAL_EMOTIONS,
    StoryFormatError,
    parse_story,
    public_story,
    speaker_catalog,
    story_prompt,
)


def _game() -> GameInstance:
    instance = GameInstance(game_key=("web", "emotion", "bot"), world_id="test")
    instance.npcs["wanqing"] = {"name": "林晚晴", "character_name": "林晚晴"}
    return instance


def _wire(*rows: dict) -> str:
    return "\n".join(json.dumps(row, ensure_ascii=False) for row in rows)


def test_canonical_emotions_set() -> None:
    assert CANONICAL_EMOTIONS == frozenset({
        "neutral", "happy", "shy", "angry", "sad", "surprised", "serious", "smug",
    })


@pytest.mark.parametrize("raw, expected", [
    ("happy", "happy"),
    ("  SHY  ", "shy"),
    ("Angry", "angry"),
    ("surprised", "surprised"),
    ("serious", "serious"),
    ("smug", "smug"),
    ("sad", "sad"),
    ("neutral", "neutral"),
    ("ecstatic", "neutral"),
    ("", "neutral"),
    (None, "neutral"),
    (123, "neutral"),
])
def test_parse_and_public_story_normalize_dialogue_emotion(raw, expected) -> None:
    instance = _game()
    ref = next(iter(speaker_catalog(instance)))
    row = {"kind": "dialogue", "speaker": ref, "name": "林晚晴", "text": "你来了。"}
    if raw is not None:
        row["emotion"] = raw
    story = parse_story(instance, _wire(row), strict=True)
    assert story["segments"][0]["emotion"] == expected

    projected = public_story(instance, story)
    assert projected is not None
    assert projected["segments"][0]["emotion"] == expected


def test_missing_or_invalid_emotion_never_raises_story_format_error() -> None:
    instance = _game()
    ref = next(iter(speaker_catalog(instance)))
    raw = _wire(
        {"kind": "narration", "text": "海风吹过堤岸。"},
        {"kind": "dialogue", "speaker": ref, "name": "林晚晴", "text": "没有情绪字段。"},
        {"kind": "dialogue", "speaker": ref, "name": "林晚晴", "text": "未知情绪。", "emotion": "terrified"},
    )
    story = parse_story(instance, raw, strict=True)
    assert "emotion" not in story["segments"][0]
    assert story["segments"][1]["emotion"] == "neutral"
    assert story["segments"][2]["emotion"] == "neutral"


def test_public_story_sanitizes_imported_legacy_and_bad_emotion() -> None:
    instance = _game()
    ref = next(iter(speaker_catalog(instance)))
    legacy = {
        "version": 1,
        "segments": [
            {"id": "beat_0", "kind": "dialogue", "speaker_id": ref, "speaker_name": "林晚晴", "text": "旧存档。"},
            {"id": "beat_1", "kind": "dialogue", "speaker_id": ref, "speaker_name": "林晚晴", "text": "坏情绪。", "emotion": "UNKNOWN"},
            {"id": "beat_2", "kind": "dialogue", "speaker_id": ref, "speaker_name": "林晚晴", "text": "合法。", "emotion": "  Smug "},
        ],
    }
    projected = public_story(instance, legacy)
    assert projected is not None
    assert [seg["emotion"] for seg in projected["segments"]] == ["neutral", "neutral", "smug"]


def test_story_prompt_documents_optional_emotion_codes() -> None:
    prompt = story_prompt(_game())
    assert '"emotion"' in prompt
    for emotion in CANONICAL_EMOTIONS:
        assert emotion in prompt


def test_strict_still_rejects_invalid_speaker() -> None:
    instance = _game()
    with pytest.raises(StoryFormatError):
        parse_story(instance, _wire(
            {"kind": "dialogue", "speaker": "bad-id", "name": "路人", "text": "嗨。", "emotion": "happy"},
        ), strict=True)
