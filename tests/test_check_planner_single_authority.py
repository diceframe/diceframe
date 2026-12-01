"""Single-authority regression for the check planner modules."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from src.commands import check_planner, check_planner_context


def test_stale_check_planner_checks_module_removed() -> None:
    assert importlib.util.find_spec("src.commands.check_planner_checks") is None
    assert not (Path(check_planner.__file__).parent / "check_planner_checks.py").exists()


def test_match_helpers_have_single_definition() -> None:
    assert check_planner._match_player is check_planner_context._match_player
    assert check_planner._match_opponent is check_planner_context._match_opponent
    source = Path(check_planner.__file__).read_text(encoding="utf-8")
    assert "def _match_player(" not in source
    assert "def _match_opponent(" not in source
