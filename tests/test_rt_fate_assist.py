"""RT fate/assist wiring: resolution-side consumption of fate_bonus/fate_dos/
assistants (ffg_d100 golden semantics — contract-ledger second implementation),
the miss-flip warning, spend clamping + bookkeeping, and planner surfacing.

Semantics under test (mirror of backend/agents/trpg/ffg_d100.py):
    target = base + ladder + situational + assist×10 (max 2 assistants) + fate_bonus
    DoS    = raw_dos + assistants×success_flag + fate_dos
    success_flag = 1 when the roll made it (margin >= 0), else 0
    flip warning when margin < 0 and fate_dos converted the miss into a pass.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.commands.check_planner import normalize_check_specs
from src.commands.check_planner_context import _planner_context
from src.engine import check_verdict
from src.engine import checks as checks_engine
from src.engine.game_instance import GameInstance
from src.rules.rule_system import RuleSystem

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / "templates/rules/rogue_trader.json"
COC = ROOT / "templates/rules/freeform_coc.json"


def rt() -> RuleSystem:
    return RuleSystem.load(RT)


def coc() -> RuleSystem:
    return RuleSystem.load(COC)


def rt_game(fate: int = 3) -> GameInstance:
    inst = GameInstance(game_key=("web", "rt", "bot"), rule_id="rogue_trader")
    inst.players = {
        "p1": {"user_id": "p1", "character_name": "Ymir", "character_sheet": {
            "attributes": {"ws": 40, "bs": 40, "s": 35, "t": 35, "ag": 35,
                           "int": 35, "per": 35, "wp": 35, "fel": 35},
            "skills": [{"name": "Awareness", "value": 35}],
            "fate": fate,
        }},
        "p2": {"user_id": "p2", "character_name": "Bran", "character_sheet": {
            "attributes": {"ws": 40, "bs": 40, "s": 35, "t": 35, "ag": 35,
                           "int": 35, "per": 35, "wp": 35, "fel": 35},
        }},
    }
    inst.action_queue = [{"user_id": "p1", "text": "scan the corridor"}]
    return inst


def resolve(inst: GameInstance, rule: RuleSystem, request: dict, roll: int) -> dict:
    action = {"user_id": "p1", "text": "scan the corridor"}
    result = checks_engine.resolve_check_request(
        inst, dict(action, check_request=request, dice_value=roll, dice_rolls=[roll]), rule,
    )
    assert result is not None
    return result


def rt_request(**extra) -> dict:
    request = {
        "check_id": "c1", "actor_uid": "p1", "actor_ref": "", "actor_name": "Ymir",
        "dice_system": "d100", "skill": "Awareness", "label": "Awareness",
        "kind": "check", "assist": [],
    }
    request.update(extra)
    return request


# ---------- resolution: fate ----------

def test_fate_bonus_folds_into_target_and_decrements():
    inst = rt_game(fate=3)
    # roll 41 vs base 35 = miss (DoF 0 -> Failure); fate_bonus 10 -> target 45 -> Marginal success
    rec = resolve(inst, rt(), rt_request(fate_bonus=10), 41)
    assert rec["threshold"] == 45
    assert rec["verdict_code"] == check_verdict.REGULAR_SUCCESS
    assert rec["fate_spend"] == 1
    assert rec["fate_available_before"] == 3
    assert inst.players["p1"]["character_sheet"]["fate"] == 2


def test_fate_dos_converts_missed_roll_with_warning():
    inst = rt_game(fate=3)
    # roll 41 vs 35: margin -6, DoF 0 -> Failure; fate_dos 1 -> DoS 1 -> Success
    rec = resolve(inst, rt(), rt_request(fate_dos=1), 41)
    assert rec["verdict_code"] == check_verdict.HARD_SUCCESS
    warnings = rec.get("check_warnings") or []
    assert any("converted a missed roll" in w for w in warnings), warnings
    assert rec["fate_spend"] == 1
    assert inst.players["p1"]["character_sheet"]["fate"] == 2


def test_fate_spend_clamps_to_available_points():
    inst = rt_game(fate=3)
    # fate_bonus 20 (2 pts) + fate_dos 2 (2 pts) = 4 pts > 3 available
    rec = resolve(inst, rt(), rt_request(fate_bonus=20, fate_dos=2), 41)
    assert rec["fate_bonus"] == 20   # before-spend kept (2 pts)
    assert rec["fate_dos"] == 1      # after-spend clamped to the remainder
    assert rec["fate_spend"] == 3
    assert any("clamped" in w for w in (rec.get("check_warnings") or []))
    assert inst.players["p1"]["character_sheet"]["fate"] == 0


def test_fate_bonus_and_dos_both_apply():
    inst = rt_game(fate=3)
    # target 35+10=45; roll 33: margin 12 -> raw DoS 1, +1 fate_dos -> DoS 2 -> Greater success
    rec = resolve(inst, rt(), rt_request(fate_bonus=10, fate_dos=1), 33)
    assert rec["threshold"] == 45
    assert rec["verdict_code"] == check_verdict.EXTREME_SUCCESS
    assert rec["fate_spend"] == 2


# ---------- resolution: assistants ----------

def test_assist_bonus_folds_and_raises_dos_on_made_roll():
    inst = rt_game(fate=3)
    # 1 assistant: target 35+10=45; roll 20: margin 25 -> raw DoS 2, +1 assist -> 3 -> Critical
    rec = resolve(inst, rt(), rt_request(assist=["companion:c1"]), 20)
    assert rec["threshold"] == 45
    assert rec["assist_bonus"] == 10
    assert rec["verdict_code"] == check_verdict.CRITICAL_SUCCESS


def test_assist_count_caps_at_two():
    inst = rt_game(fate=3)
    rec = resolve(inst, rt(), rt_request(assist=["companion:c1", "companion:c2", "companion:c3"]), 20)
    assert rec["assist_bonus"] == 20
    assert rec["threshold"] == 55


def test_assist_dos_only_on_made_roll():
    inst = rt_game(fate=3)
    # 1 assistant: target 45; roll 50 -> margin -5, DoF 0 -> Failure (no assist DoS on a miss)
    rec = resolve(inst, rt(), rt_request(assist=["companion:c1"]), 50)
    assert rec["verdict_code"] == check_verdict.FAILURE


def test_assist_does_not_flip_miss():
    inst = rt_game(fate=3)
    # assistants alone convert nothing: roll 46 vs target 45 -> miss stays Failure
    rec = resolve(inst, rt(), rt_request(assist=["companion:c1"]), 46)
    assert rec["verdict_code"] == check_verdict.FAILURE
    assert not (rec.get("check_warnings") or [])


def coc_game() -> GameInstance:
    inst = GameInstance(game_key=("web", "coc-x", "bot"), rule_id="freeform_coc")
    inst.players = {
        "p1": {"user_id": "p1", "character_name": "阿岚", "character_sheet": {
            "attributes": {"dex": 70, "int": 60},
            "skills": [{"name": "Spot Hidden", "value": 60}],
        }},
    }
    inst.action_queue = [{"user_id": "p1", "text": "look around"}]
    return inst


def test_fate_bonus_snaps_to_whole_points():
    inst = rt_game(fate=3)
    # fate_bonus=15 (non-standard input): grants +10 target (one whole point), spend 1
    rec = resolve(inst, rt(), rt_request(fate_bonus=15), 41)
    assert rec["threshold"] == 45
    assert rec["fate_bonus"] == 10
    assert rec["fate_spend"] == 1
    assert inst.players["p1"]["character_sheet"]["fate"] == 2


# ---------- resolution: non-RT untouched ----------

def test_coc_ignores_fate_and_assist_fields():
    inst = coc_game()
    request = {"check_id": "c1", "actor_uid": "p1", "dice_system": "d100",
               "skill": "Spot Hidden", "label": "Spot Hidden", "kind": "check",
               "assist": ["companion:c1"], "fate_bonus": 10, "fate_dos": 1}
    rec = resolve(inst, coc(), request, 50)
    assert "fate_spend" not in rec
    assert "assist_bonus" not in rec
    assert rec["threshold"] == 60  # no folds


# ---------- planner: request passthrough ----------

def test_planner_passes_fate_fields_through():
    inst = rt_game()
    planned, errors = normalize_check_specs(
        inst, rt(),
        [{"player": "p1", "skill": "Awareness", "fate_bonus": 10, "fate_dos": 1}],
    )
    assert errors == []
    _action, request = planned[0]
    assert request.get("fate_bonus") == 10
    assert request.get("fate_dos") == 1


def test_planner_bounds_fate_fields():
    inst = rt_game()
    planned, errors = normalize_check_specs(
        inst, rt(),
        [{"player": "p1", "skill": "Awareness", "fate_bonus": 500, "fate_dos": 99}],
    )
    assert errors == []
    _action, request = planned[0]
    assert request.get("fate_bonus") == 100
    assert request.get("fate_dos") == 10


def test_planner_omits_absent_fate_fields():
    inst = rt_game()
    planned, errors = normalize_check_specs(inst, rt(), [{"player": "p1", "skill": "Awareness"}])
    assert errors == []
    _action, request = planned[0]
    assert "fate_bonus" not in request
    assert "fate_dos" not in request


# ---------- planner: context surfacing ----------

def test_context_surfaces_fate_points_and_semantics():
    inst = rt_game(fate=3)
    payload = json.loads(_planner_context(inst, rt()))
    assert "fate" in payload["ruleset"]
    assert payload["players"][0]["fate_points"] == 3
    assert "assist_policy" in payload["ruleset"]


def test_context_omits_fate_for_coc():
    inst = coc_game()
    payload = json.loads(_planner_context(inst, coc()))
    assert "fate" not in payload["ruleset"]
    assert "fate_points" not in payload["players"][0]
