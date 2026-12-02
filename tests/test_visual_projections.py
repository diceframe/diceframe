"""Tests for read-only UI visual projection helpers (game summaries, card previews, combat hints)."""

from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from src.engine.combat_config import CombatActionDecl, CombatExtensionConfig, CombatResourceDecl
from src.engine.combat_contracts import EffectSpec, ResourceCost
from src.engine.game_instance import GameInstance, GameState
from src.webui.character_card_projection import project_card_preview
from src.webui.services.combat_extension import _project_action_visual_hints
from src.webui.services.game_queries import GameQueryDependencies, list_games


def test_project_card_preview_extracts_level_subtitle_highlights_and_tagline() -> None:
    card = {
        "character_name": "Elara",
        "race": "Elf",
        "class": "Wizard",
        "level": 3,
        "attributes": {"str": 8, "dex": 14, "int": 18, "wis": 13},
        "background": "Former tower archivist\nseeking lost star charts across the frost border.",
        "ruleset_character": {
            "progression": {"level": 5},
            "derived": {"armor_class": 15},
        },
    }
    preview = project_card_preview(card)
    assert preview["level"] == 5
    assert preview["subtitle"] == "Elf · Wizard"
    assert preview["highlights"][0] == {"key": "ac", "value": 15}
    assert preview["highlights"][1] == {"key": "int", "value": 18}
    assert preview["highlights"][2] == {"key": "dex", "value": 14}
    assert "Former tower archivist seeking lost star charts" in preview["tagline"]


def test_project_card_preview_handles_generic_identity_without_ruleset_character() -> None:
    card = {
        "character_name": "Shen",
        "identity": {"occupation": "Archivist", "origin": "Harbor", "background": "Quiet observer."},
        "attributes": {"edu": 80, "int": 75, "pow": 70, "str": 45},
    }
    preview = project_card_preview(card)
    assert preview["level"] is None
    assert preview["subtitle"] == "Archivist · Harbor"
    assert [row["key"] for row in preview["highlights"]] == ["edu", "int", "pow"]
    assert preview["tagline"] == "Quiet observer."


def test_combat_action_visual_hints_derive_from_canonical_effects() -> None:
    attack_decl = CombatActionDecl(
        action_id="slash",
        kind="attack",
        name="Slash",
        costs=(),
        effects=(EffectSpec(kind="damage", amount={"op": "constant", "value": 6}),),
    )
    shield_decl = CombatActionDecl(
        action_id="ward",
        kind="ability",
        name="Ward",
        costs=(),
        effects=(EffectSpec(kind="barrier", amount={"op": "constant", "value": 8}, target_policy="self"),),
    )
    heal_decl = CombatActionDecl(
        action_id="mend",
        kind="consumable",
        name="Mend",
        costs=(ResourceCost(resource="mp", amount={"op": "constant", "value": 2}),),
        effects=(EffectSpec(kind="resource_change", resource="hp", amount={"op": "constant", "value": 5}, target_policy="ally"),),
    )
    assert _project_action_visual_hints(attack_decl) == ("attack", "any")
    enemy_attack_decl = CombatActionDecl(
        action_id="hex",
        kind="attack",
        name="Hex",
        costs=(),
        effects=(EffectSpec(kind="damage", amount={"op": "constant", "value": 4}, target_policy="enemy"),),
    )
    assert _project_action_visual_hints(enemy_attack_decl) == ("attack", "enemy")
    assert _project_action_visual_hints(shield_decl) == ("shield", "self")
    # resource_change does not prove "heal"; the declared kind is reported as-is.
    assert _project_action_visual_hints(heal_decl) == ("consumable", "ally")

    drain_decl = CombatActionDecl(
        action_id="drain",
        kind="ability",
        name="Drain",
        costs=(),
        effects=(EffectSpec(kind="resource_change", resource="hp", amount={"op": "constant", "value": -5}),),
    )
    mixed_decl = CombatActionDecl(
        action_id="aura",
        kind="ability",
        name="Aura",
        costs=(),
        effects=(
            EffectSpec(kind="resource_change", resource="hp", amount={"op": "constant", "value": 3}, target_policy="ally"),
            EffectSpec(kind="resource_change", resource="hp", amount={"op": "constant", "value": -3}, target_policy="enemy"),
        ),
    )
    assert _project_action_visual_hints(drain_decl) == ("ability", "any")
    assert _project_action_visual_hints(mixed_decl) == ("ability", "any")


def test_list_games_projects_rule_name_party_preview_and_last_recap() -> None:
    inst = GameInstance(
        game_key=("web", "g1"),
        world_id="w1",
        world_name="Moonlit Harbor",
        rule_id="demo_rule",
        state=GameState.ACTIVE_ACTION,
        language="zh-CN",
        gm_uid="gm1",
        players={
            "u1": {
                "character_name": "Aerin",
                "character_sheet": {
                    "level": 4,
                    "portrait": {"kind": "builtin", "id": "freeform_fantasy:0"},
                },
            },
            "u2": {
                "character_name": "Bran",
                "character_sheet": {
                    "ruleset_character": {"progression": {"level": 6}},
                },
            },
        },
        log=[
            {"round": 1, "gm_response": "The harbor bell tolls softly in the mist."},
        ],
    )
    rule_stub = SimpleNamespace(template={"rule_name": "雾港规则", "rule_name_en": "Harbor Rule", "gm_title": "KP"})
    deps = GameQueryDependencies(
        list_instances=lambda: [inst],
        get_instance=lambda _key: inst,
        parse_game_key=lambda key: tuple(key.split(":")),
        load_world_template=lambda _wid: None,
        load_rule_for_game=lambda _inst: rule_stub,
        ruleset_registry=SimpleNamespace(),  # type: ignore[arg-type]
    )

    payload = list_games(deps)
    assert payload["total"] == 1
    row = payload["games"][0]
    assert row["rule_name"] == "雾港规则"
    assert row["gm_title"] == "KP"
    assert row["last_recap"] == "The harbor bell tolls softly in the mist."
    assert len(row["party_preview"]) == 2
    assert row["party_preview"][0]["character_name"] == "Aerin"
    assert row["party_preview"][0]["level"] == 4
    assert row["party_preview"][1]["level"] == 6


def test_card_preview_tolerates_bad_numbers_and_shapes() -> None:
    import json

    card = {
        "level": True,
        "identity": "not-a-dict",
        "attributes": {"str": True, "nan": float("nan"), "inf": float("inf"), "huge": 1e30, "ok": 12},
        "ruleset_character": {
            "progression": {"level": float("nan")},
            "derived": {"armor_class": 1e30},
        },
    }
    preview = project_card_preview(card)
    assert preview["level"] is None
    assert [row["key"] for row in preview["highlights"]] == ["ok"]
    assert preview["subtitle"] == ""
    json.dumps(preview, allow_nan=False)

    # Wrong container shapes degrade quietly instead of raising.
    project_card_preview({"identity": "oops", "attributes": [1, 2], "ruleset_character": []})
