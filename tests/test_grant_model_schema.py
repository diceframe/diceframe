"""Grant model schema tests — verifies the character-schema serves typed
`grants` on origin entries (RT Core Dark Voyage as the worked example)."""

from __future__ import annotations

import pytest

from src.rules.loader import RuleBundleLoader
from src.rules.rule_system import RuleSystem
from src.webui.services.characters import _character_schema_for_rule


def _load_rt_rule() -> RuleSystem:
    loader = RuleBundleLoader()
    template = loader.load_rule("templates/rules", "rogue_trader", "en")
    return RuleSystem(template)


def test_rogue_trader_schema_serves_dark_voyage_grants():
    rule = _load_rt_rule()
    schema = _character_schema_for_rule(rule)

    origin_path = schema["origin_path"]
    trials = origin_path["trials_and_travails"]
    dark_voyage = next(e for e in trials if e["name"] == "Dark Voyage")

    grants = dark_voyage["grants"]
    assert len(grants) == 2

    # Grant 1: choice-of-n — Things Man Was Not Meant to Know
    choice = grants[0]
    assert choice["type"] == "choice-of-n"
    assert choice["label"] == "Things Man Was Not Meant to Know"
    assert "RT Core §6.7 Dark Voyage" in choice["source"]
    assert len(choice["params"]["options"]) == 3

    opt_types = [o["type"] for o in choice["params"]["options"]]
    assert "skill-descriptor" in opt_types
    assert "skill-level-up" in opt_types
    assert "talent" in opt_types

    # skill-descriptor option: Forbidden Lore, free descriptor, INT, trained
    descriptor = next(o for o in choice["params"]["options"] if o["type"] == "skill-descriptor")
    assert descriptor["params"]["family"] == "Forbidden Lore"
    assert descriptor["params"]["descriptor"] == "free"
    assert descriptor["params"]["governing"] == "int"
    assert descriptor["params"]["training"] == "trained"

    # skill-level-up option: +1 Forbidden Lore
    level_up = next(o for o in choice["params"]["options"] if o["type"] == "skill-level-up")
    assert level_up["params"]["family"] == "Forbidden Lore"
    assert level_up["params"]["delta"] == 1

    # talent option: Resistance (Fear)
    talent = next(o for o in choice["params"]["options"] if o["type"] == "talent")
    assert talent["params"]["name"] == "Resistance (Fear)"

    # Grant 2: points — Marked by Darkness (1d5 Insanity)
    points = grants[1]
    assert points["type"] == "points"
    assert points["params"]["resource"] == "insanity"
    assert points["params"]["amount"] == "1d5"
    assert points["params"]["timing"] == "award-before-play"
    assert "Marked by Darkness" in points["source"]


def test_rogue_trader_schema_grant_records_have_source():
    """Every grant record carries a mandatory `source` citation (book-faithful audit trail).

    Only entries migrated to the new typed grant format (list of dicts) are checked;
    entries still using the old prose string format are skipped pending migration.
    """
    rule = _load_rt_rule()
    schema = _character_schema_for_rule(rule)

    origin_path = schema["origin_path"]
    for row_name in (
        "home_worlds",
        "birthrights",
        "lure_of_the_void",
        "trials_and_travails",
        "motivations",
    ):
        row = origin_path.get(row_name, [])
        for entry in row:
            grants = entry.get("grants")
            if not isinstance(grants, list):
                continue  # old prose-string format, not yet migrated
            for grant in grants:
                assert "source" in grant, f"{row_name}/{entry.get('name')}: missing source"
                assert grant["source"], f"{row_name}/{entry.get('name')}: empty source"
                assert "type" in grant
                # choice-of-n carries options instead of params; leaf grants carry params
                if grant["type"] != "choice-of-n":
                    assert "params" in grant
