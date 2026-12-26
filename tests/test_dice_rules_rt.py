"""Offline golden test for the RT rule layer — the 12 ffg_d100 samples.

Acceptance: ``rt_verdict_code`` reproduces the compiled universal_test IR tiers
from AiChatTrpg (ruleset 9497d9df, golden 12/12) exactly, mapped onto the
engine's ranked verdict vocabulary. Untrained-basic halving and ladder/fate
modifiers are folded into the target/extra_dos arguments here, mirroring how
the resolver will call it.

Run:  cd DiceFrame && env -u PYTHONPATH .venv/bin/python tests/test_dice_rules_rt.py
(or:  .venv/bin/python -m pytest tests/test_dice_rules_rt.py -q)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.engine.check_verdict import (
    CRITICAL_FAILURE,
    CRITICAL_SUCCESS,
    EXTREME_SUCCESS,
    FAILURE,
    HARD_SUCCESS,
    REGULAR_SUCCESS,
)
from src.engine.dice_rules_rt import (
    rt_difficulty_modifier,
    rt_dof,
    rt_dos,
    rt_label,
    rt_ladder,
    rt_opposed_outcome,
    rt_verdict_code,
)

# (roll, target_after_mods, extra_dos, expected_code, note)
# Targets fold in: untrained-basic halving (79 -> 39), difficulty rungs,
# fate_bonus (+10), assistance (+10). extra_dos folds in assist DoS / fate DoS.
GOLDEN = [
    (12, 50, 0, CRITICAL_SUCCESS, "WS attack -> DoS 3"),
    (15, 35, 0, EXTREME_SUCCESS, "difficulty -20 -> target 35, DoS 2"),
    (45, 50, 0, REGULAR_SUCCESS, "bare pass, DoS 0"),
    (29, 39, 0, HARD_SUCCESS, "untrained basic halved 79->39, DoS 1"),
    (29, 29, 0, REGULAR_SUCCESS, "halved + situational -10 AFTER halving"),
    (48, 45, 0, FAILURE, "miss by 3, DoF 0"),
    (70, 40, 0, CRITICAL_FAILURE, "miss by 30, DoF 3"),
    (70, 30, 0, CRITICAL_FAILURE, "difficulty -10 -> target 30, DoF 4"),
    (35, 40, 1, HARD_SUCCESS, "assist +10 target AND +1 DoS on success"),
    (45, 50, 1, HARD_SUCCESS, "fate_dos +1 after the roll"),
    (55, 60, 0, REGULAR_SUCCESS, "fate_bonus +10 before the roll"),
]
# Sample 12 (trained=0, basic=0 -> "unavailable") is a pre-check gate, not a
# verdict code: the resolver refuses the attempt before rolling.


def test_golden_replay():
    for roll, target, extra_dos, expected, note in GOLDEN:
        got = rt_verdict_code(roll, target, extra_dos)
        assert got == expected, (
            f"{note}: roll {roll} target {target} extra_dos {extra_dos} "
            f"-> {got} != {expected}"
        )


def test_dos_dof_math():
    assert rt_dos(12, 50) == 3
    assert rt_dof(12, 50) == 0
    assert rt_dos(70, 40) == 0
    assert rt_dof(70, 40) == 3
    assert rt_dos(45, 50) == 0  # margin 5 -> no full 10
    assert rt_dof(48, 45) == 0  # miss 3 -> no full 10


def test_fate_flips_a_miss():
    # Missed by 30 (DoF 3) but fate_dos 3: DoS bands precede DoF bands.
    assert rt_verdict_code(70, 40, 3) == CRITICAL_SUCCESS


def test_ladder_is_data():
    class _Rule:
        check_mechanic = {
            "rt_ladder": {
                "routine": 20, "ordinary": 10, "challenging": 0,
                "difficult": -10, "hard": -20, "very_hard": -30,
            },
        }

    assert rt_difficulty_modifier(_Rule(), "Very Hard") == -30
    assert rt_difficulty_modifier(_Rule(), "very hard (-30)") == -30
    assert rt_difficulty_modifier(_Rule(), "Routine") == 20
    assert rt_difficulty_modifier(_Rule(), "challenging") == 0
    assert rt_difficulty_modifier(_Rule(), "nonsense") == 0  # unknown rung -> +0
    assert rt_ladder(None) == {}


def test_labels():
    assert rt_label(CRITICAL_SUCCESS) == "Critical success"
    assert rt_label(EXTREME_SUCCESS) == "Greater success"
    assert rt_label(HARD_SUCCESS) == "Success"
    assert rt_label(REGULAR_SUCCESS) == "Marginal success"
    assert rt_label(CRITICAL_FAILURE) == "Greater failure"
    assert rt_label(FAILURE) == "Failure"
    assert rt_label("") == ""  # unknown renders empty, never echoes


def test_opposed_outcome():
    assert rt_opposed_outcome(2, 1) == "win"
    assert rt_opposed_outcome(1, 2) == "loss"
    assert rt_opposed_outcome(2, 2) == "stalemate"


def main() -> None:
    tests = [fn for name, fn in sorted(globals().items())
             if name.startswith("test_") and callable(fn)]
    for fn in tests:
        fn()
        print(f"  PASS {fn.__name__}")
    print(f"{len(tests)} passed")


if __name__ == "__main__":
    main()
