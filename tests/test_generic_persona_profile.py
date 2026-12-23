"""Universal persona profile: shared storage, validation and narrator projection."""

from __future__ import annotations

import json

import pytest

from src.rulesets.legacy_adapter import LegacyRulesetAdapter
from src.engine.legacy_game_projection import project_legacy_character_sheet
from src.engine.persona_profile import (
    merge_persona_profile,
    persona_profile_excerpt,
    profile_excerpt,
    validate_persona_profile,
)
from src.webui.services.character_cards import (
    CharacterCardDependencies,
    save_character_card,
    update_character_card,
)
from webapi_harness import web_api  # noqa: F401


def test_validate_and_merge_persona_profile_roundtrip() -> None:
    assert validate_persona_profile({"personality": "  Curious ", "notes": ""}) == {
        "personality": "Curious",
    }
    assert validate_persona_profile({"personality": "   "}) is None
    with pytest.raises(ValueError):
        validate_persona_profile({"unknown": "x"})
    with pytest.raises(ValueError):
        validate_persona_profile({"personality": "x" * 8001})

    merged = merge_persona_profile(
        {"personality": "Curious", "backstory": "Old", "notes": "private"},
        {"personality": "Steady", "backstory": "", "ideals": "Duty"},
    )
    assert merged == {
        "personality": "Steady",
        "notes": "private",
        "ideals": "Duty",
    }
    assert merge_persona_profile(merged, {"personality": "", "notes": ""}) == {"ideals": "Duty"}


def test_legacy_projection_and_adapter_expose_bounded_generic_persona() -> None:
    sheet = {
        "race": "Human",
        "class": "Detective",
        "background": "A long freeform background",
        "profile": {
            "personality": "Quietly observant; hides warmth behind procedure.",
            "ideals": "Never leave a case half-closed.",
            "pronouns": "she/her",
            "notes": "private notes must not leak",
        },
    }
    projected = project_legacy_character_sheet(sheet)
    assert projected["narrative_profile"] == {
        "pronouns": "she/her",
        "personality": "Quietly observant; hides warmth behind procedure.",
        "ideals": "Never leave a case half-closed.",
    }
    assert "notes" not in projected["narrative_profile"]
    assert LegacyRulesetAdapter().character_narrative_profile(sheet) == projected["narrative_profile"]
    assert profile_excerpt({"personality": "x" * 200})["personality"].endswith("…")
    assert persona_profile_excerpt({"character_sheet": sheet}) == projected["narrative_profile"]


def test_update_character_card_merges_and_clears_generic_profile(tmp_path) -> None:
    cards_path = tmp_path / "cards.json"
    cards_path.write_text(json.dumps([{
        "id": "card-1",
        "character_name": "Aster",
        "profile": {"personality": "Curious", "backstory": "Old story", "notes": "keep"},
    }], ensure_ascii=False), encoding="utf-8")
    deps = CharacterCardDependencies(cards_path=cards_path)

    updated = update_character_card(deps, "card-1", {
        "profile": {"personality": "Steady", "ideals": "Duty", "backstory": ""},
    })
    assert updated["ok"] is True
    assert updated["card"]["profile"] == {
        "personality": "Steady",
        "notes": "keep",
        "ideals": "Duty",
    }

    invalid = update_character_card(deps, "card-1", {"profile": {"bogus": "x"}})
    assert invalid["ok"] is False
    assert invalid["error_code"] == "invalid_persona_profile"


def test_save_character_card_preserves_profile_from_sheet_wrapper(tmp_path) -> None:
    cards_path = tmp_path / "cards.json"
    deps = CharacterCardDependencies(cards_path=cards_path)
    saved = save_character_card(deps, {
        "character_name": "Aster",
        "character_sheet": {
            "race": "Human",
            "class": "Detective",
            "background": "Old story",
            "profile": {"personality": "Curious", "bonds": "Her sister"},
        },
    })
    assert saved["ok"] is True
    assert saved["card"]["profile"] == {
        "personality": "Curious",
        "bonds": "Her sister",
    }


@pytest.mark.asyncio
async def test_create_and_update_character_persist_generic_profile(web_api) -> None:
    api, _lorebook, registry, _fake_llm, _worlds_dir = web_api
    created = await api.create_game(
        "template_world",
        "通用人设测试",
        players=[{
            "character_name": "Aster",
            "attributes": {"str": 10},
            "profile": {"personality": "Curious", "pronouns": "she/her", "backstory": "Old story"},
        }],
        gm_uid="web_session_gm",
    )
    uid = created["players"][0]["user_id"]
    inst = registry.get(api._parse_key(created["game_key"]))
    sheet = inst.get_character_sheet(uid)
    assert sheet["profile"] == {
        "personality": "Curious",
        "pronouns": "she/her",
        "backstory": "Old story",
    }

    updated = await api.update_character(created["game_key"], uid, {
        "profile": {"personality": "Steady", "pronouns": "", "ideals": "Duty"},
    })
    assert updated["ok"] is True
    assert sheet["profile"] == {
        "personality": "Steady",
        "backstory": "Old story",
        "ideals": "Duty",
    }

    invalid = await api.update_character(created["game_key"], uid, {
        "profile": {"personality": 42},
    })
    assert invalid["ok"] is False
    assert invalid["error_code"] == "invalid_persona_profile"
