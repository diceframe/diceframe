"""Declaration references and the read-only scene-fact helpers."""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.field.facts import check_suggestions, merged_light_sources
from src.rulesets.dnd2024.field.refs import (
    DeclarationRefError,
    normalize_declaration_ref,
    validate_declaration_refs,
)


def test_a_valid_declaration_ref_normalizes_with_defaults() -> None:
    normalized = normalize_declaration_ref({
        "kind": "object", "label": "洞穴入口的巨岩", "scene": "cave_mouth",
        "anchor": "入口北侧",
    })

    assert normalized == {
        "kind": "object",
        "label": "洞穴入口的巨岩",
        "scene": "cave_mouth",
        "anchor": "入口北侧",
        "gm_confirmed": False,
    }
    assert normalize_declaration_ref({
        "kind": "place", "label": "营地",
    }) == {
        "kind": "place", "label": "营地", "scene": "current", "gm_confirmed": False,
    }


@pytest.mark.parametrize("raw", [
    "not-an-object",
    {"kind": "monster", "label": "哥布林"},
    {"kind": "object", "label": "  "},
    {"kind": "object", "label": "x" * 81},
    {"kind": "object", "label": "石头", "extra": 1},
    {"kind": "object", "label": "石头", "scene": "Cave"},
    {"kind": "object", "label": "石头", "anchor": " "},
    {"kind": "object", "label": "石头", "gm_confirmed": "yes"},
])
def test_an_invalid_declaration_ref_is_refused(raw) -> None:
    with pytest.raises(DeclarationRefError) as excinfo:
        normalize_declaration_ref(raw)

    assert excinfo.value.code == "declaration_ref_invalid"


def test_declaration_ref_lists_are_limited_and_deduplicated() -> None:
    refs = validate_declaration_refs([
        {"kind": "object", "label": "巨岩"},
        {"kind": "object", "label": "巨岩"},
        {"kind": "creature", "label": "狼", "gm_confirmed": True},
    ])
    assert refs == [
        {"kind": "object", "label": "巨岩", "scene": "current", "gm_confirmed": False},
        {"kind": "creature", "label": "狼", "scene": "current", "gm_confirmed": True},
    ]
    with pytest.raises(DeclarationRefError):
        validate_declaration_refs([
            {"kind": "object", "label": f"rock-{index}"} for index in range(9)
        ])


def test_check_suggestions_reports_darkness_without_darkvision() -> None:
    facts = {"ambient_light": {"level": "dark", "visibility": "public"}}

    assert check_suggestions(facts, observers=["player:gm"]) == [{
        "label": "darkness (no light source)", "mode": "disadvantage",
    }]


def test_check_suggestions_ignores_observers_with_darkvision() -> None:
    facts = {
        "ambient_light": {"level": "dark", "visibility": "public"},
        "special_senses": {
            "player:gm:darkvision": {
                "actor_id": "player:gm", "code": "darkvision",
                "range_ft": 60, "visibility": "public",
            },
        },
    }

    assert check_suggestions(facts, observers=["player:gm"]) == []
    assert check_suggestions(facts, observers=["player:gm", "player:other"]) == [{
        "label": "darkness (no light source)", "mode": "disadvantage",
    }]


def test_check_suggestions_ignores_gm_only_facts() -> None:
    gm_light = {"ambient_light": {"level": "dark", "visibility": "gm"}}
    gm_vision = {
        "ambient_light": {"level": "dark", "visibility": "public"},
        "special_senses": {
            "player:gm:darkvision": {
                "actor_id": "player:gm", "code": "darkvision",
                "range_ft": 60, "visibility": "gm",
            },
        },
    }

    assert check_suggestions(gm_light, observers=["player:gm"]) == []
    assert check_suggestions(gm_vision, observers=["player:gm"]) == [{
        "label": "darkness (no light source)", "mode": "disadvantage",
    }]


def test_check_suggestions_dim_light_and_bright_sources() -> None:
    dim = {"ambient_light": {"level": "dim", "visibility": "public"}}
    assert check_suggestions(dim, observers=["player:gm"]) == [{
        "label": "dim light", "mode": "disadvantage",
    }]

    lit = {
        "ambient_light": {"level": "dark", "visibility": "public"},
        "light_sources": {
            "torch": {"id": "torch", "radius_ft": 20, "level": "bright",
                      "visibility": "public"},
        },
    }
    assert check_suggestions(lit, observers=["player:gm"]) == []

    gm_lit = {
        "ambient_light": {"level": "dark", "visibility": "public"},
        "light_sources": {
            "torch": {"id": "torch", "radius_ft": 20, "level": "bright",
                      "visibility": "gm"},
        },
    }
    assert check_suggestions(gm_lit, observers=["player:gm"]) == [{
        "label": "darkness (no light source)", "mode": "disadvantage",
    }]
    assert check_suggestions(None, observers=["player:gm"]) == []


def test_check_suggestions_does_not_mutate_its_input() -> None:
    facts = {
        "ambient_light": {"level": "dark", "visibility": "public"},
        "light_sources": {
            "torch": {"id": "torch", "radius_ft": 20, "level": "dim",
                      "visibility": "public"},
        },
    }
    before = deepcopy(facts)

    check_suggestions(facts, observers=["player:gm"])

    assert facts == before


def test_merged_light_sources_prefers_scene_facts_over_the_board() -> None:
    board = {
        "lights": [
            {"id": "torch", "x": 1, "y": 2, "bright_radius": 20, "dim_radius": 40},
            {"id": "lamp", "x": 3, "y": 4, "bright_radius": 10, "dim_radius": 20},
        ],
    }
    scene = {
        "id": "current",
        "facts": {
            "light_sources": {
                "torch": {"id": "torch", "radius_ft": 30, "level": "bright",
                          "visibility": "public"},
            },
        },
    }
    before_board = deepcopy(board)
    before_scene = deepcopy(scene)

    merged = merged_light_sources(scene, board)

    assert set(merged) == {"torch", "lamp"}
    assert merged["torch"] == {
        "id": "torch", "radius_ft": 30, "level": "bright", "visibility": "public",
    }
    assert merged["lamp"]["x"] == 3
    assert board == before_board
    assert scene == before_scene


def test_merged_light_sources_accepts_missing_sides_and_fact_mappings() -> None:
    facts = {
        "light_sources": {
            "candle": {"id": "candle", "radius_ft": 5, "level": "dim",
                       "visibility": "public"},
        },
    }
    board = {"lights": [{"id": "torch", "x": 0, "y": 0}]}

    assert set(merged_light_sources(facts, None)) == {"candle"}
    assert set(merged_light_sources(None, board)) == {"torch"}
    assert merged_light_sources(None, None) == {}
