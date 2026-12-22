"""Regression tests for Wave 1 & Wave 2 V3 contract, permission, and rule experience fixes."""

from __future__ import annotations

from pathlib import Path

import pytest
from aiohttp.test_utils import make_mocked_request

from src.rules.rule_system import list_available_rules
from src.town.service import TownService
from src.webui.access_control import WebAccessControl


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("GET", "/api/games/g1/tactical-scenes", "seat"),
        ("PATCH", "/api/games/g1/tactical-scenes/sc1/placeables/tokens/tok1", "seat"),
        ("GET", "/api/games/g1/tactical-scenes/sc1", "seat"),
        ("GET", "/api/games/g1/tactical-scene", "seat"),
        ("GET", "/api/games/g1/travel/options", "seat"),
        ("POST", "/api/games/g1/travel/request", "seat"),
        ("POST", "/api/games/g1/combat/action", "seat"),
        ("POST", "/api/games/g1/kp-negotiate", "seat"),
        ("POST", "/api/games/g1/kp-negotiate/adopt", "seat"),
        ("GET", "/api/games/g1/character/u1/spells", "seat"),
        ("GET", "/api/games/g1/character/u1/rest/options", "seat"),
        ("GET", "/api/games/g1/character/u1/ritual/options", "seat"),
        ("POST", "/api/games/g1/speech", "seat"),
        # GM-only endpoints must remain closed to share links
        ("POST", "/api/games/g1/tactical-scenes", ""),
        ("PATCH", "/api/games/g1/tactical-scenes/sc1/placeables/walls/w1", ""),
        ("DELETE", "/api/games/g1/tactical-scenes/sc1", ""),
        ("POST", "/api/games/g1/travel/decide", ""),
        ("POST", "/api/games/g1/travel/resume", ""),
        ("POST", "/api/games/g1/private-message", ""),
    ],
)
def test_share_endpoint_kind_wave1_allowlist(method: str, path: str, expected: str) -> None:
    req = make_mocked_request(method, path)
    assert WebAccessControl.share_endpoint_kind(req) == expected


def test_town_ws_ticket_is_single_use_and_town_scoped(tmp_path: Path) -> None:
    service = TownService(tmp_path, {})
    ticket = service.issue_ws_ticket("town_alpha")
    assert ticket
    assert service.consume_ws_ticket("town_other", ticket) is False
    # Failed consume still pops or keeps? Either way re-minting for correct town works once:
    ticket2 = service.issue_ws_ticket("town_alpha")
    assert service.consume_ws_ticket("town_alpha", ticket2) is True
    assert service.consume_ws_ticket("town_alpha", ticket2) is False


def test_builtin_rules_declare_experience_metadata() -> None:
    rules_dir = Path(__file__).resolve().parent.parent / "templates" / "rules"
    summaries = {r["rule_id"]: r for r in list_available_rules(rules_dir)}
    expected_tiers = {
        "dnd2024_srd": ("tactical", "combat"),
        "dnd5e": ("classic", "combat"),
        "freeform_coc": ("classic", "investigation"),
        "freeform_cyberpunk": ("classic", "combat"),
        "freeform_fantasy": ("classic", "combat"),
        "freeform_wuxia": ("classic", "combat"),
        "gal_narrative": ("story", "story"),
        "tavern_free": ("story", "story"),
    }
    for rule_id, (tier, playstyle) in expected_tiers.items():
        exp = summaries[rule_id].get("experience")
        assert isinstance(exp, dict), f"{rule_id} missing experience metadata"
        assert exp.get("tier") == tier
        assert exp.get("playstyle") == playstyle
