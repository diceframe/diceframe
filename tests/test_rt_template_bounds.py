"""RT template bounds: attribute_points is a RAW-SUM cap, not an above-base budget.

The book's roll method (2d10+25 per characteristic, re-roll one) tops out at
9 x 45 = 405; the allocation method (25 base + 100 spend, +20 per characteristic)
tops out at 325. The engine validates the raw attribute SUM against
attribute_points (405 — the roll cap, the only value that passes both methods)
and each attribute against [min, max] = [25, 45]. The frontend rollers honor the
per-attribute roll formulas instead of splitting the budget (characterSchemaHelper).
"""

from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem

RT_KEYS = ["ws", "bs", "s", "t", "ag", "int", "per", "wp", "fel"]


def rt_rule() -> RuleSystem:
    return RuleSystem(RuleBundleLoader().load_rule("templates/rules", "rogue_trader", "en"))


def sheet(attrs: dict) -> dict:
    return {"attributes": dict(attrs), "skills": [], "class": "", "equipment": []}


def test_template_encodes_roll_cap_as_raw_sum() -> None:
    rule = rt_rule()
    assert rule.attribute_points == 405
    for a in rule.attributes:
        assert a.get("min") == 25, a["key"]
        assert a.get("max") == 45, a["key"]
        assert a.get("roll") == "2d10+25", a["key"]


def test_baseline_sheet_passes() -> None:
    rule = rt_rule()
    errs = rule.validate_character(sheet({k: 25 for k in RT_KEYS}))
    assert errs == []


def test_rolled_sheet_at_cap_passes() -> None:
    rule = rt_rule()
    errs = rule.validate_character(sheet({k: 45 for k in RT_KEYS}))
    assert errs == []


def test_allocation_budget_sheet_passes() -> None:
    # 25 base x9 = 225, plus the book's 100-point spend (+20 on five) = 325 <= 405
    rule = rt_rule()
    attrs = {k: 25 for k in RT_KEYS}
    for k in RT_KEYS[:5]:
        attrs[k] = 45
    errs = rule.validate_character(sheet(attrs))
    assert errs == []


def test_over_raw_sum_cap_fails() -> None:
    rule = rt_rule()
    errs = rule.validate_character(sheet({k: 46 for k in RT_KEYS}))
    assert errs


def test_per_attribute_cap_fails() -> None:
    rule = rt_rule()
    attrs = {k: 25 for k in RT_KEYS}
    attrs["ws"] = 46
    errs = rule.validate_character(sheet(attrs))
    assert any("46" in e for e in errs)
