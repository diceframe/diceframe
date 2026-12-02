"""Tests for read-only UI visual projection helpers (game summaries, card previews, combat hints)."""

from __future__ import annotations

import math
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


def test_card_preview_uses_the_same_level_bound_as_the_lobby() -> None:
    assert project_card_preview({"level": 100})["level"] == 100
    assert project_card_preview({"level": 101})["level"] is None
    assert project_card_preview({"level": 10**9})["level"] is None
    assert project_card_preview({"level": 2.5})["level"] is None
    assert project_card_preview({"level": 0})["level"] is None


def _query_dependencies(instances: list[Any]) -> GameQueryDependencies:
    rule_stub = SimpleNamespace(
        template={"rule_name": "雾港规则", "rule_name_en": "Harbor Rule", "gm_title": "KP"}
    )
    return GameQueryDependencies(
        list_instances=lambda: list(instances),
        get_instance=lambda _key: None,
        parse_game_key=lambda key: tuple(key.split(":")),
        load_world_template=lambda _wid: None,
        load_rule_for_game=lambda _inst: rule_stub,
        ruleset_registry=SimpleNamespace(),  # type: ignore[arg-type]
    )


# Values a save can hold where a level must never reach the lobby as-is.
_UNUSABLE_LEVELS: tuple[tuple[str, Any], ...] = (
    ("nan", float("nan")),
    ("pos-inf", float("inf")),
    ("neg-inf", float("-inf")),
    ("bool-true", True),
    ("bool-false", False),
    ("huge", 10**9),
    ("over-bound", 101),
    ("fraction", 2.5),
    ("text", "7"),
    ("zero", 0),
    ("negative", -3),
    ("null", None),
)


def test_party_preview_drops_unusable_nested_and_root_levels_and_keeps_valid_ones() -> None:
    import json

    instances: list[Any] = []
    bad_games: dict[str, Any] = {}
    for slug, value in _UNUSABLE_LEVELS:
        bad_games[slug] = GameInstance(
            game_key=("web", slug, "bot"),
            world_id=f"w-{slug}",
            world_name=slug,
            players={
                f"{slug}-nested": {
                    "character_name": "Nested",
                    "character_sheet": {"ruleset_character": {"progression": {"level": value}}},
                },
                f"{slug}-root": {
                    "character_name": "Root",
                    "character_sheet": {"level": value},
                },
            },
        )
        instances.append(bad_games[slug])
    instances.append(GameInstance(
        game_key=("web", "missing", "bot"),
        world_id="w-missing",
        world_name="missing",
        players={
            "no-sheet": {"character_name": "NoSheet"},
            "empty-prog": {
                "character_name": "EmptyProg",
                "character_sheet": {"ruleset_character": {"progression": {}}, "level": None},
            },
        },
    ))
    valid = GameInstance(
        game_key=("web", "valid", "bot"),
        world_id="w-valid",
        world_name="valid",
        players={
            "nested": {
                "character_name": "Aerin",
                "character_sheet": {
                    "ruleset_character": {"progression": {"level": 5}},
                    "portrait": {"kind": "builtin", "id": "freeform_fantasy:0"},
                },
            },
            "root": {"character_name": "Bran", "character_sheet": {"level": 7}},
            "bound": {"character_name": "Cyan", "character_sheet": {"level": 100}},
            "integral-float": {"character_name": "Dain", "character_sheet": {"level": 3.0}},
        },
    )
    instances.append(valid)

    payload = list_games(_query_dependencies(instances))

    # Strict JSON: no NaN/Infinity survives the projection.
    json.dumps(payload, allow_nan=False)
    rows = {game["game_key"]: game for game in payload["games"]}
    assert payload["total"] == len(instances)

    for slug, _value in _UNUSABLE_LEVELS:
        for member in rows[f"web|{slug}|bot"]["party_preview"]:
            assert "level" not in member, (slug, member)
            assert member["character_name"] in {"Nested", "Root"}
    for member in rows["web|missing|bot"]["party_preview"]:
        assert "level" not in member

    valid_preview = rows["web|valid|bot"]["party_preview"]
    assert [member.get("level") for member in valid_preview] == [5, 7, 100, 3]
    assert valid_preview[0]["character_name"] == "Aerin"
    assert valid_preview[0]["portrait"] == {"kind": "builtin", "id": "freeform_fantasy:0"}

    # Projection is read-only: the corrupt values are still exactly as saved.
    nan_players = bad_games["nan"].players
    assert math.isnan(nan_players["nan-nested"]["character_sheet"]["ruleset_character"]["progression"]["level"])
    assert math.isnan(nan_players["nan-root"]["character_sheet"]["level"])
    bool_players = bad_games["bool-true"].players
    assert bool_players["bool-true-nested"]["character_sheet"]["ruleset_character"]["progression"]["level"] is True
    assert bool_players["bool-true-root"]["character_sheet"]["level"] is True
    huge_players = bad_games["huge"].players
    assert huge_players["huge-nested"]["character_sheet"]["ruleset_character"]["progression"]["level"] == 10**9
    assert huge_players["huge-root"]["character_sheet"]["level"] == 10**9
    assert valid.players["nested"]["character_sheet"]["ruleset_character"]["progression"]["level"] == 5


def test_list_games_degrades_one_corrupt_save_and_keeps_the_rest(caplog) -> None:
    import json
    import logging

    healthy = GameInstance(
        game_key=("web", "healthy", "bot"),
        world_id="w-healthy",
        world_name="Moonlit Harbor",
        state=GameState.ACTIVE_ACTION,
        gm_uid="gm1",
        players={
            "u1": {
                "character_name": "Aerin",
                "character_sheet": {
                    "level": 4,
                    "portrait": {"kind": "builtin", "id": "freeform_fantasy:0"},
                },
            },
        },
        log=[{"round": 1, "gm_response": "The harbor bell tolls softly in the mist."}],
    )
    # A legacy/corrupt save whose round state never decoded back into an enum.
    broken = GameInstance(
        game_key=("web", "broken", "bot"),
        world_id="w-broken",
        world_name="Broken Harbor",
        players={"u9": {"character_name": "Secret Keeper", "character_sheet": {"level": 2}}},
    )
    broken.state = "active_action"  # type: ignore[assignment]

    with caplog.at_level(logging.WARNING, logger="trpg"):
        payload = list_games(_query_dependencies([healthy, broken]))

    json.dumps(payload, allow_nan=False)
    assert payload["total"] == 2
    rows = {game["game_key"]: game for game in payload["games"]}
    assert set(rows) == {"web|healthy|bot", "web|broken|bot"}

    healthy_row = rows["web|healthy|bot"]
    assert healthy_row["world_name"] == "Moonlit Harbor"
    assert healthy_row["rule_name"] == "雾港规则"
    assert healthy_row["party_preview"][0]["character_name"] == "Aerin"
    assert healthy_row["party_preview"][0]["portrait"] == {
        "kind": "builtin", "id": "freeform_fantasy:0",
    }
    assert healthy_row["party_preview"][0]["level"] == 4
    assert healthy_row["last_recap"] == "The harbor bell tolls softly in the mist."

    broken_row = rows["web|broken|bot"]
    assert broken_row["world_name"] == "Broken Harbor"
    assert broken_row["world_id"] == "w-broken"
    assert broken_row["player_count"] == 1
    # Nothing is invented for the fields that could not be projected.
    assert "party_preview" not in broken_row

    # Low-noise log: one warning, no roster/private content.
    assert "对局列表投影失败" in caplog.text
    assert "Aerin" not in caplog.text
    assert "Secret Keeper" not in caplog.text

    # The corrupt save itself is never rewritten.
    assert broken.state == "active_action"
    assert broken.players["u9"]["character_sheet"]["level"] == 2
