"""RT difficulty rungs through the planner (mini-slice after f630212).

The ladder data (check_mechanic.rt_ladder) existed and resolution accepted
rungs since slice 1 — but the planner choked three times over: CoC-shaped
schema enum, the percentile_difficulty_levels gate, and normalize_difficulty
squashing unknown values. These tests pin the fix: rungs pass through
unwashed for ladder rules, the tool schema swaps vocabulary per rule, and
the CoC path (squash + required-level) stays byte-identical.
"""

from __future__ import annotations

from pathlib import Path

from src.commands.check_planner import normalize_check_specs
from src.engine import checks as checks_engine
from src.engine.dice_rules_rt import rt_ladder
from src.engine.game_instance import GameInstance
from src.llm.tools import DICE_CHECKS_TOOL, build_dice_checks_tool
from src.rules.rule_system import RuleSystem
from src.tool_arguments import validate_arguments

ROOT = Path(__file__).resolve().parents[1]
RT = ROOT / "templates/rules/rogue_trader.json"
COC = ROOT / "templates/rules/freeform_coc.json"
ITEMS_SCHEMA = DICE_CHECKS_TOOL["function"]["parameters"]["properties"]["checks"]["items"]


def rt() -> RuleSystem:
    return RuleSystem.load(RT)


def coc() -> RuleSystem:
    return RuleSystem.load(COC)


def rt_game() -> GameInstance:
    inst = GameInstance(game_key=("web", "rt-d", "bot"), rule_id="rogue_trader")
    inst.players = {
        "p1": {"user_id": "p1", "character_name": "Ymir", "character_sheet": {
            "attributes": {"ws": 40, "bs": 40, "s": 35, "t": 35, "ag": 35,
                           "int": 35, "per": 35, "wp": 35, "fel": 35},
            "skills": [{"name": "Awareness", "value": 35}],
            "fate": 3,
        }},
    }
    inst.action_queue = [{"user_id": "p1", "text": "scan the corridor"}]
    return inst


def coc_game() -> GameInstance:
    inst = GameInstance(game_key=("web", "coc-d", "bot"), rule_id="freeform_coc")
    inst.players = {
        "p1": {"user_id": "p1", "character_name": "阿岚", "character_sheet": {
            "attributes": {"dex": 70, "int": 60},
            "skills": [{"name": "Spot Hidden", "value": 60}],
        }},
    }
    inst.action_queue = [{"user_id": "p1", "text": "look around"}]
    return inst


def resolve(inst: GameInstance, rule: RuleSystem, request: dict, roll: int) -> dict:
    action = {"user_id": "p1", "text": "x"}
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


# ---------- planner: rung passthrough ----------

def test_planner_preserves_rung():
    inst = rt_game()
    planned, errors = normalize_check_specs(
        inst, rt(), [{"player": "p1", "skill": "Awareness", "difficulty": "very_hard"}],
    )
    assert errors == []
    _action, request = planned[0]
    assert request.get("difficulty") == "very_hard"


def test_planner_preserves_rung_case_and_spacing():
    inst = rt_game()
    planned, errors = normalize_check_specs(
        inst, rt(), [{"player": "p1", "skill": "Awareness", "difficulty": "Very Hard"}],
    )
    assert errors == []
    _action, request = planned[0]
    # unwashed but casefolded; resolution's _normalize_rung handles spacing
    assert request.get("difficulty") == "very hard"
    assert rt_ladder(rt())  # sanity: the ladder itself is intact


def test_planner_coc_squash_unchanged():
    inst = coc_game()
    planned, errors = normalize_check_specs(
        inst, coc(), [{"player": "p1", "skill": "Spot Hidden", "difficulty": "extreme"}],
    )
    assert errors == []
    _action, request = planned[0]
    assert request.get("difficulty") == "extreme"
    planned, errors = normalize_check_specs(
        inst, coc(), [{"player": "p1", "skill": "Spot Hidden", "difficulty": "bogus"}],
    )
    assert errors == []
    _action, request = planned[0]
    assert request.get("difficulty") == "regular"


# ---------- resolution: rung folding ----------

def test_resolution_folds_very_hard():
    inst = rt_game()
    # base 35; very_hard -30 -> target 5; roll 10 misses badly (vs base 35 it would be a DoS-2 pass)
    rec = resolve(inst, rt(), rt_request(difficulty="very_hard"), 10)
    assert rec["threshold"] == 5
    assert rec["verdict_code"] == checks_engine.check_verdict.FAILURE


def test_resolution_folds_routine():
    inst = rt_game()
    # base 35; routine +20 -> target 55; roll 50 makes it (vs base 35 it would fail)
    rec = resolve(inst, rt(), rt_request(difficulty="routine"), 50)
    assert rec["threshold"] == 55
    assert rec["verdict_code"] == checks_engine.check_verdict.REGULAR_SUCCESS


def test_resolution_unknown_rung_folds_zero():
    inst = rt_game()
    rec = resolve(inst, rt(), rt_request(difficulty="impossible"), 41)
    assert rec["threshold"] == 35  # unknown rung -> +0 (pre-existing behavior, pinned)
    assert rec["verdict_code"] == checks_engine.check_verdict.FAILURE


# ---------- tool schema: per-rule vocabulary ----------

def test_tool_schema_swaps_enum_for_ladder_rules():
    rungs = ["routine", "ordinary", "challenging", "difficult", "hard", "very_hard"]
    tool = build_dice_checks_tool(dice_system="d100", difficulty_rungs=rungs)
    prop = tool["function"]["parameters"]["properties"]["checks"]["items"]["properties"]["difficulty"]
    assert prop["enum"] == rungs
    # superset enum is the validation union (validate_arguments enforces enums)
    superset_enum = set(ITEMS_SCHEMA["properties"]["difficulty"]["enum"])
    assert {"regular", "hard", "extreme", "routine", "ordinary", "challenging", "difficult", "very_hard"} <= superset_enum
    # no rungs -> the model-facing copy keeps the canonical percentile trio
    plain = build_dice_checks_tool(dice_system="d100")
    assert plain["function"]["parameters"]["properties"]["checks"]["items"]["properties"]["difficulty"]["enum"] == ["regular", "hard", "extreme"]


def test_tool_schema_d20_has_no_difficulty():
    tool = build_dice_checks_tool(dice_system="d20")
    assert "difficulty" not in tool["function"]["parameters"]["properties"]["checks"]["items"]["properties"]


def test_validate_arguments_accepts_rungs():
    # the validator enforces structure, not enums — rungs pass the superset schema
    out = validate_arguments({"player": "p1", "difficulty": "very_hard"}, ITEMS_SCHEMA, "checks[0]")
    assert out["difficulty"] == "very_hard"


# ---------- CoC resolution path unchanged ----------

def test_coc_required_level_path_unchanged():
    inst = coc_game()
    request = {"check_id": "c1", "actor_uid": "p1", "dice_system": "d100",
               "skill": "Spot Hidden", "label": "Spot Hidden", "kind": "check",
               "difficulty": "hard"}
    rec = resolve(inst, coc(), request, 50)
    assert rec["threshold"] == 60
    assert rec["difficulty"] == "hard"
    assert rec["required_threshold"] == 30  # hard = half value
