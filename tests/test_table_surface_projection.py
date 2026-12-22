"""Tests for generic multi-ruleset table_surface projections."""

from __future__ import annotations

from types import SimpleNamespace

from src.webui.table_surface_projection import (
    build_action_deck,
    build_actor_summary,
    build_turn_strip,
    table_surface_projection,
)


def test_actor_summary_projects_special_stats_for_investigation_ruleset():
    rule_template = {
        "resource_schema": [
            {"key": "hp", "label": "生命", "label_en": "HP"},
            {"key": "mp", "label": "魔法", "label_en": "MP"},
        ],
        "rule_special_stats": [
            {"key": "sanity", "name": "理智", "name_en": "Sanity", "max": 99},
            {"key": "luck", "name": "幸运", "name_en": "Luck", "max": 99},
        ],
        "attributes": [
            {"key": "int", "label": "智力", "label_en": "INT"},
            {"key": "pow", "label": "意志", "label_en": "POW"},
        ],
    }
    player = {
        "character_name": "沈砚",
        "character_sheet": {
            "hp": 11,
            "max_hp": 13,
            "mp": 10,
            "max_mp": 12,
            "sanity": 58,
            "max_sanity": 65,
            "luck": 50,
            "attributes": {"int": 70, "pow": 60},
            "identity": {"occupation": "古董修复师", "era": "1920s"},
        },
    }

    summary = build_actor_summary(player, rule_template, language="zh-CN")
    assert summary["primary_vital"] == {"key": "hp", "label": "生命", "current": 11, "max": 13, "tone": "hp"}
    assert [stat["key"] for stat in summary["summary_stats"]] == ["sanity", "luck", "int"]
    assert summary["summary_stats"][0] == {"key": "sanity", "label": "理智", "value": "58/65"}
    assert summary["resource_chips"] == [{"key": "mp", "label": "魔法", "current": 10, "max": 12}]
    assert "古董修复师" in summary["subtitle"]


def test_actor_summary_projects_derived_and_level_for_structured_ruleset():
    rule_template = {
        "resource_schema": [{"key": "hp", "label_en": "HP"}],
        "attributes": [{"key": "str", "label_en": "STR"}],
    }
    player = {
        "character_name": "Brisca",
        "character_sheet": {
            "race": "Human",
            "class": "Ranger",
            "resources": {"hp": {"current": 24, "max": 28}},
            "ruleset_character": {
                "progression": {"level": 3},
                "derived": {"ac": 15, "initiative": 3, "passive_perception": 14},
            },
        },
    }
    summary = build_actor_summary(player, rule_template, language="en")
    assert summary["level"] == 3
    assert summary["subtitle"] == "Human / Ranger"
    assert summary["primary_vital"]["current"] == 24
    assert [s["key"] for s in summary["summary_stats"]] == ["ac", "initiative", "passive_perception"]


def test_turn_strip_supports_narrative_and_scheduler_modes():
    instance = SimpleNamespace(
        language="zh-CN",
        players={
            "u1": {"character_name": "林栖", "character_sheet": {"hp": 20, "max_hp": 20}},
            "u2": {"character_name": "阿莱莎", "character_sheet": {"hp": 17, "max_hp": 17}, "control": {"mode": "ai"}},
            "u3": {"character_name": "石锤", "character_sheet": {"hp": 30, "max_hp": 30}},
        },
    )
    mp = {
        "submitted_actions": [{"user_id": "u1", "dice_pending": False}],
        "away_players": [{"user_id": "u3"}],
    }
    narrative_strip = build_turn_strip(instance, multiplayer=mp, viewer_uid="u1")
    assert [(item["id"], item["state"], item["is_self"]) for item in narrative_strip] == [
        ("u1", "submitted", True),
        ("u2", "ai", False),
        ("u3", "away", False),
    ]

    ext = {
        "scheduler": {"participants": ["u2", "npc_1", "u1"], "ready": ["npc_1"]},
        "entity_names": {"npc_1": "雾蚀壳体"},
    }
    combat_strip = build_turn_strip(instance, combat_extension=ext, multiplayer=mp, viewer_uid="u1")
    assert [(item["id"], item["kind"], item["state"]) for item in combat_strip] == [
        ("u2", "player", "ai"),
        ("npc_1", "npc", "active"),
        ("u1", "player", "submitted"),
    ]


def test_table_surface_projection_combines_strip_and_summaries():
    instance = SimpleNamespace(
        language="en",
        players={"u1": {"character_name": "Sera", "character_sheet": {"hp": 12, "max_hp": 15}}},
    )
    payload = table_surface_projection(instance, None, quick_actions=["Look around"], viewer_uid="u1")
    assert len(payload["turn_strip"]) == 1
    assert "u1" in payload["actor_summaries"]
    assert payload["actor_summaries"]["u1"]["primary_vital"]["current"] == 12
    assert len(payload["action_deck"]) == 1
    assert payload["action_deck"][0]["source"] == "scene_suggestion"


def test_action_deck_combines_combat_extension_top_skills_and_suggestions():
    rule_template = {
        "skills": [
            {"key": "spot_hidden", "label": "侦查", "label_en": "Spot Hidden"},
            {"key": "library_use", "label": "图书馆使用", "label_en": "Library Use"},
            {"key": "stealth", "label": "潜行", "label_en": "Stealth"},
        ],
    }
    instance = SimpleNamespace(
        language="zh-CN",
        players={
            "u1": {
                "character_name": "沈砚",
                "character_sheet": {
                    "skills": {"spot_hidden": 75, "library_use": 60, "stealth": 40},
                },
            }
        },
    )
    combat_ext = {
        "actions": [{"id": "parry", "label": "招架反击", "cost_label": "反应", "formula_hint": "1d20+4"}],
    }
    deck = build_action_deck(
        instance,
        rule_template,
        combat_extension=combat_ext,
        quick_actions=["检查书桌暗格", "询问老板娘"],
        viewer_uid="u1",
        language="zh-CN",
    )
    assert deck[0]["source"] == "combat_extension"
    assert deck[0]["title"] == "招架反击"
    skill_cards = [card for card in deck if card["source"] == "character_skill"]
    assert [card["title"] for card in skill_cards] == ["侦查", "图书馆使用", "潜行"]
    assert skill_cards[0]["formula_hint"] == "75"
    assert skill_cards[0]["composer_prefill"]["skill_key"] == "spot_hidden"
    suggestion_cards = [card for card in deck if card["source"] == "scene_suggestion"]
    assert [card["title"] for card in suggestion_cards] == ["检查书桌暗格", "询问老板娘"]


def test_actor_summary_reads_rule_bundle_special_stats_without_expanded_schema():
    """RuleSystem templates declare ``special_stats`` and no ``resource_schema``.

    Every ruleset must keep its localized special-stat labels instead of
    falling back to raw English keys such as ``qi`` or ``humanity``.
    """

    rule_template = {
        "special_stats": [
            {"key": "humanity", "name": "人性", "max": 100},
            {"key": "heat", "name": "热度", "max": 10},
        ],
        "attributes": [{"key": "str", "name": "力量"}],
    }
    player = {
        "character_name": "K",
        "character_sheet": {
            "hp": 9,
            "max_hp": 10,
            "resources": {
                "humanity": {"current": 70, "max": 100},
                "heat": {"current": 2, "max": 10},
            },
        },
    }

    summary = build_actor_summary(player, rule_template, language="zh-CN")
    assert summary["primary_vital"] == {"key": "hp", "label": "生命", "current": 9, "max": 10, "tone": "hp"}
    assert summary["summary_stats"] == [
        {"key": "humanity", "label": "人性", "value": "70/100"},
        {"key": "heat", "label": "热度", "value": "2/10"},
    ]
