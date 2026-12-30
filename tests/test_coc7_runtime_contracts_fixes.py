"""Regression tests for PR 3: CoC7 & D&D 2024 runtime contracts, composition & LLM views."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any


from src.engine import module_hooks
from src.engine.checks import resolve_check_request
from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.rules.rule_system import RuleSystem
from src.rulesets.coc7.creation import diff_and_import_legacy_character
from src.rulesets.coc7.rolls import _find_skill
from src.rulesets.coc7.runtime import COC7_RUNTIME_ID, Coc7AdvancedRuntime
from src.rulesets.coc7.sanity import apply_coc7_sanity_loss


def _coc7_instance() -> GameInstance:
    inst = GameInstance(
        game_key=("test", "coc7-fixes", "bot"),
        world_id="w1",
        rule_id="coc7_advanced",
        gm_uid="gm-1",
        language="en",
    )
    inst.state = GameState.ACTIVE_JUDGMENT
    inst.players["p1"] = {
        "character_name": "Ada",
        "character_sheet": {
            "attributes": {
                "str": 45, "con": 55, "siz": 50, "dex": 70,
                "app": 60, "int": 80, "pow": 65, "edu": 75,
            },
            "hp": 10, "max_hp": 10, "mp": 13, "max_mp": 13,
            "sanity": 65, "max_sanity": 99, "luck": 50,
            "skills": [
                {"key": "spot_hidden", "name": "Spot Hidden", "value": 60},
                {"key": "credit_rating", "name": "Credit Rating", "value": 40},
            ],
        },
    }
    inst.players["p2"] = {
        "character_name": "Bob",
        "character_sheet": {
            "attributes": {
                "STR": 60, "CON": 60, "SIZ": 60, "DEX": 50,
                "APP": 50, "INT": 82, "POW": 50, "EDU": 70,
            },
            "hp": 12, "max_hp": 12, "mp": 10, "max_mp": 10,
            "sanity": 50, "max_sanity": 99, "luck": 45,
            "skills": [],
        },
    }
    Coc7AdvancedRuntime().bind_game(inst, SimpleNamespace(rule_id="coc7_advanced"), "en")
    return inst


# ---------- 1. N-A3: CoC7 attribute case-insensitivity ----------


def test_na3_coc7_sanity_rolls_import_and_checks_handle_mixed_attribute_case() -> None:
    inst = _coc7_instance()
    coc_state: dict[str, Any] = {}

    # Lowercase "int": 80 must be used instead of default 50.
    res = apply_coc7_sanity_loss(
        inst, coc_state, actor_uid="p1", raw_loss=5, int_roll=70, phobia="darkness",
    )
    assert res["event"]["int_check"] is not None
    assert res["event"]["int_check"]["threshold"] == 80
    assert res["event"]["int_check"]["passed"] is True
    assert res["event"]["triggered"] == "temporary_insanity"

    # Combined rolls skill lookup reads lowercase "edu" and "dex".
    p1_sheet = inst.get_character_sheet("p1")
    own_lang = _find_skill(p1_sheet, "own_language")
    dodge = _find_skill(p1_sheet, "dodge")
    assert own_lang["threshold"] == 75
    assert dodge["threshold"] == 35

    # Legacy import preserves lowercase attributes instead of resetting to 50.
    imported = diff_and_import_legacy_character(p1_sheet)
    assert imported["imported_sheet"]["attributes"]["INT"] == 80
    assert imported["imported_sheet"]["attributes"]["EDU"] == 75
    assert imported["imported_sheet"]["attributes"]["DEX"] == 70
    assert "attributes.INT" not in imported["unknown_fields"]
    assert "attributes.EDU" not in imported["unknown_fields"]

    # Generic d100 attribute check requesting lowercase "int" against uppercase "INT": 82.
    root = Path(__file__).resolve().parents[1]
    rule = RuleSystem(json.loads((root / "templates" / "rules" / "freeform_coc.json").read_text(encoding="utf-8")))
    action = {
        "user_id": "p2",
        "text": "INT check",
        "dice_value": 75,
        "dice_rolls": [75],
        "dice_system": "d100",
        "dice_roll_source": "system",
        "check_request": {
            "check_id": "chk-int-case",
            "required": True,
            "actor_uid": "p2",
            "actor_name": "Bob",
            "dice_system": "d100",
            "label": "Idea",
            "attribute": "int",
            "kind": "check",
            "planner_source": "ai",
        },
    }
    resolved = resolve_check_request(inst, action, rule)
    assert resolved is not None
    assert resolved["threshold"] == 82


# ---------- 2. T1-H4: Coc7AdvancedRuntime gameplay_view & build_llm_view ----------


def test_t1h4_coc7_gameplay_and_llm_view_project_advanced_state() -> None:
    runtime = Coc7AdvancedRuntime()
    inst = _coc7_instance()
    p1_sheet = inst.get_character_sheet("p1")
    p1_sheet["occupation_id"] = "investigator"
    inst.set_character_sheet("p1", p1_sheet)

    runtime.apply_sanity_loss(
        inst, actor_uid="p1", raw_loss=5, int_roll=20, phobia="claustrophobia", mania="kleptomania",
    )
    runtime.evaluate_and_record_contact(
        inst, actor_uid="p1", domain="police", tier="routine", check_succeeded=True, contact_name="Sgt. Cole",
    )
    runtime.study_tome(
        inst, actor_uid="p1", tome_id="necronomicon", stage="full",
        san_loss=2, mythos_gain=3, unlocked_spells=["summon_test"], int_roll=95,
    )
    runtime.start_combat(inst, [
        {"actor_id": "p1", "name": "Ada", "side": "player", "dex": 70, "con": 55, "hp": 10, "max_hp": 10},
        {"actor_id": "cultist-1", "name": "Cultist", "side": "enemy", "dex": 50, "con": 50, "hp": 8, "max_hp": 8},
    ])

    gm_view = runtime.gameplay_view(inst, "gm-1", viewer_is_gm=True)
    assert "mythos" in gm_view and "contacts" in gm_view
    assert "p1" in gm_view["mythos"]["known_spells"]
    assert gm_view["mythos"]["known_spells"]["p1"] == ["summon_test"]
    assert len(gm_view["contacts"]) == 1

    # Seat scoping: p2 cannot see p1's mythos or contacts.
    p2_view = runtime.gameplay_view(inst, "p2", viewer_is_gm=False)
    assert p2_view["mythos"]["known_spells"] == {}
    assert p2_view["contacts"] == []

    # LLM view keeps legacy context AND attaches bounded ruleset_authority.
    llm = runtime.build_llm_view(inst)
    assert "players" in llm
    auth = llm["ruleset_authority"]
    assert auth["runtime_id"] == COC7_RUNTIME_ID
    assert auth["sanity"]["p1"]["madness_state"] == "temporary_insanity"
    assert "claustrophobia" in auth["sanity"]["p1"]["phobias"]
    assert "kleptomania" in auth["sanity"]["p1"]["manias"]
    assert auth["sanity"]["p1"]["daily_loss"] >= 5
    assert auth["sanity"]["p1"]["bout"]["active"] is True
    assert auth["combat"]["active"] is True
    assert "cultist-1" in auth["combat"]["participants"]
    assert auth["mythos"]["known_spells"]["p1"] == ["summon_test"]
    assert len(auth["contacts"]) == 1
    assert "_round_snapshots" not in auth


def test_coc7_projects_active_combat_roster() -> None:
    coc_inst = _coc7_instance()
    Coc7AdvancedRuntime().start_combat(coc_inst, [
        {"actor_id": "p1", "name": "Ada", "side": "player", "dex": 70, "con": 55, "hp": 10, "max_hp": 10},
        {"actor_id": "ghoul-1", "name": "Ghoul", "side": "enemy", "dex": 60, "con": 50, "hp": 9, "max_hp": 9},
        {"actor_id": "ghoul-dead", "name": "Dead Ghoul", "side": "enemy", "dex": 40, "con": 50, "hp": 0, "max_hp": 9, "dead": True},
    ])
    coc_roster = module_hooks.combat_roster(coc_inst)
    assert [r["id"] for r in coc_roster] == ["ghoul-1"]
