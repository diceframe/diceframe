"""Tests for declarative ruleset gm_title projection (DM / KP / GM)."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.services.game_queries import GameQueryDependencies, projected_gm_title


TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "rules"


def _deps(template: dict | None) -> GameQueryDependencies:
    rule_obj = SimpleNamespace(template=template) if template is not None else None
    return GameQueryDependencies(
        list_instances=lambda: [],
        get_instance=lambda _k: None,
        parse_game_key=lambda key: tuple(key.split("|")),
        load_world_template=None,
        load_rule_for_game=lambda _inst: rule_obj,
        ruleset_registry=RulesetRuntimeRegistry(),
    )


def test_builtin_rule_templates_declare_expected_gm_titles() -> None:
    dnd2024 = json.loads((TEMPLATES_DIR / "dnd2024_srd.json").read_text(encoding="utf-8"))
    dnd5e = json.loads((TEMPLATES_DIR / "dnd5e.json").read_text(encoding="utf-8"))
    coc = json.loads((TEMPLATES_DIR / "freeform_coc.json").read_text(encoding="utf-8"))

    assert dnd2024.get("gm_title") == "DM"
    assert dnd5e.get("gm_title") == "DM"
    assert coc.get("gm_title") == "KP"


def test_projected_gm_title_uses_declared_metadata_and_falls_back_to_gm() -> None:
    inst = SimpleNamespace(rule_id="custom")

    assert projected_gm_title(_deps({"gm_title": "DM"}), inst) == "DM"
    assert projected_gm_title(_deps({"gm_title": "KP"}), inst) == "KP"
    assert projected_gm_title(_deps({"gm_title": "  Referee  "}), inst) == "Referee"
    assert projected_gm_title(_deps({}), inst) == "GM"
    assert projected_gm_title(_deps({"gm_title": "   "}), inst) == "GM"
    assert projected_gm_title(_deps(None), inst) == "GM"


def test_projected_gm_title_truncates_excessive_length_and_handles_loader_error() -> None:
    inst = SimpleNamespace(rule_id="broken")
    assert len(projected_gm_title(_deps({"gm_title": "X" * 60}), inst)) == 24

    def _raise(_inst):
        raise RuntimeError("rule missing")

    deps = GameQueryDependencies(
        list_instances=lambda: [],
        get_instance=lambda _k: None,
        parse_game_key=lambda key: tuple(key.split("|")),
        load_world_template=None,
        load_rule_for_game=_raise,
        ruleset_registry=RulesetRuntimeRegistry(),
    )
    assert projected_gm_title(deps, inst) == "GM"
