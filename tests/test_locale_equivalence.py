"""ADR-0015 Validation §1: the same game in five languages is the same game.

The ADR asks for one end-to-end guarantee, not five per-area ones:

    fixed RNG + a fixed scripted round, run under zh-CN / en / ja / de / ru;
    the normalised save — resources, economy, combat state, the codes the core
    derives — must be identical field by field. Only display text may differ.

This module is that harness. It builds the same table, seeds the RNG identically,
plays the same script of checks and state changes through the real settlement
path, and then compares a *normalised* projection of the persisted state:
display-only fields are removed, everything else must match exactly.

Two directions, and the second matters as much as the first:

* mechanics are identical across languages (a locale must never change a result);
* display text is *not* identical everywhere (so the harness cannot pass by
  accidentally comparing two copies of the same Chinese strings).

Nothing here is a mock: `build_check_request`, `roll_check_request`,
`resolve_check_request`, `check_verdict.code_of` and `GameInstance.to_dict` are
the production paths.
"""

from __future__ import annotations

import json
import random
import re
from typing import Any

import pytest

from src.engine import check_verdict
from src.engine.character_utils import normalize_character_sheet
from src.engine.checks import build_check_request, resolve_check_request, roll_check_request
from src.engine.game_instance import GameInstance
from src.rules.rule_system import RuleSystem

LANGUAGES = ("zh-CN", "en", "ja", "de", "ru")
RNG_SEED = 20260101

#: Keys whose value is rendered text (or a rendered-text cache) rather than a
#: mechanic. The ADR allows these to differ; everything else must not.
DISPLAY_ONLY_KEYS = frozenset({
    "label",
    "verdict",
    "advantage_note",
    "error",
    "message",
    "narration",
    "text",
    "summary",
    "detail",
    "reason",
    "title",
    "description",
    "breakdown",
    "modifier_breakdown",
    "attribute",          # the rendered attribute name (key is `attribute_key`)
    "opponent_name",
    "actor_name",
    "note",
    "notes",
    "hint",
})

#: The scripted round: same actions, same order, for every language.
SCRIPT = (
    {"user_id": "a", "text": "我攻击哥布林", "selected_skill": "athletics"},
    {"user_id": "b", "text": "我调查房间", "selected_skill": "investigation"},
    {"user_id": "a", "text": "我试着爬墙", "selected_skill": "athletics"},
    {"user_id": "b", "text": "我安抚他", "selected_skill": "persuasion"},
)


def _rule() -> RuleSystem:
    return RuleSystem.load("templates/rules/dnd5e.json")


def _instance(language: str) -> GameInstance:
    instance = GameInstance(game_key=("web", "locale-equivalence", "bot"))
    instance.language = language
    instance.players = {
        "a": {
            "character_name": "尤落",
            "character_sheet": {
                "deceased": False,
                "hp": 24,
                "max_hp": 24,
                "luck": 40,
                "class": "fighter",
                "level": 3,
                "attributes": {"str": 14, "dex": 15, "con": 13, "int": 11, "wis": 12, "cha": 9},
                "skills": [
                    {"id": "athletics", "name": "运动", "value": 6},
                    {"id": "perception", "name": "察觉", "value": 3},
                ],
                "resources": {},
                "equipment": [
                    {"name": "长剑", "item_key": "longsword", "type": "weapon", "damage": 7, "slot": "main_hand"},
                    {"name": "皮甲", "item_key": "leather_armor", "type": "armor", "slot": "armor"},
                ],
            },
        },
        "b": {
            "character_name": "星墨",
            "character_sheet": {
                "deceased": False,
                "hp": 18,
                "max_hp": 18,
                "luck": 35,
                "class": "rogue",
                "level": 3,
                "attributes": {"str": 9, "dex": 16, "con": 12, "int": 13, "wis": 14, "cha": 15},
                "skills": [
                    {"id": "investigation", "name": "调查", "value": 5},
                    {"id": "persuasion", "name": "说服", "value": 6},
                ],
                "resources": {},
                "equipment": [],
            },
        },
    }
    for player in instance.players.values():
        normalize_character_sheet(player["character_sheet"])
    return instance


def _play(language: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Play the script in one language; return the persisted state and the checks."""

    rule = _rule()
    instance = _instance(language)
    random.seed(RNG_SEED)
    results: list[dict[str, Any]] = []
    for action in SCRIPT:
        action = dict(action)
        action.setdefault("check_id", f"check-{len(results)}")
        request = build_check_request(instance, action, rule)
        if not request:
            continue
        rolled = roll_check_request(request, rule)
        action["check_request"] = request
        action["dice_value"] = rolled["value"]
        action["dice_rolls"] = rolled["rolls"]
        resolved = resolve_check_request(instance, action, rule)
        if resolved:
            results.append(resolved)
    # A couple of mechanics that also exist outside checks, so the comparison is
    # not only about dice.
    sheet = instance.players["a"]["character_sheet"]
    sheet["hp"] = max(0, int(sheet["hp"]) - 5)
    instance.players["b"]["character_sheet"]["luck"] = 12
    return instance.to_dict(), results


def _normalise(value: Any) -> Any:
    """Strip rendered text, keep every mechanic."""

    if isinstance(value, dict):
        return {
            key: _normalise(item)
            for key, item in value.items()
            if key not in DISPLAY_ONLY_KEYS
        }
    if isinstance(value, list):
        return [_normalise(item) for item in value]
    return value


_RUN_ID = re.compile(r"run_[0-9a-f]{16,}")


def _scrub_ids(value: Any) -> Any:
    """Replace per-run identifiers, which are not mechanics.

    A run id is minted per game instance (`run_<hex>`), and it also appears
    inside `memory_namespace`; comparing it would make the parity test fail
    for a reason that has nothing to do with the language.
    """

    if isinstance(value, dict):
        return {key: _scrub_ids(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub_ids(item) for item in value]
    if isinstance(value, str):
        return _RUN_ID.sub("run_<id>", value)
    return value


def _mechanics(state: dict[str, Any]) -> dict[str, Any]:
    normalised = _scrub_ids(_normalise(state))
    # The language is itself persisted, and it is the one field that *must*
    # differ; replace it (and only it) in the mechanics comparison.
    default_language = normalised.get("language")
    if default_language is not None:
        normalised = {**normalised, "language": "<language>"}
    return normalised


@pytest.fixture(scope="module")
def runs() -> dict[str, tuple[dict[str, Any], list[dict[str, Any]]]]:
    return {language: _play(language) for language in LANGUAGES}


def test_the_same_script_persists_the_same_mechanics_in_every_language(runs) -> None:
    """The core promise: a locale never changes a persisted result."""

    baseline_language = LANGUAGES[0]
    baseline_state, baseline_checks = runs[baseline_language]
    baseline = _mechanics(baseline_state)
    baseline_codes = [check_verdict.code_of(check) for check in baseline_checks]

    for language in LANGUAGES[1:]:
        state, checks = runs[language]
        assert len(checks) == len(baseline_checks), language
        assert _mechanics(state) == baseline, language
        assert [check_verdict.code_of(check) for check in checks] == baseline_codes, language


def test_rerunning_the_same_language_is_deterministic(runs) -> None:
    """The harness is only meaningful if the run itself is reproducible."""

    state, checks = runs[LANGUAGES[0]]
    replay_state, replay_checks = _play(LANGUAGES[0])
    assert _mechanics(replay_state) == _mechanics(state)
    assert [check_verdict.code_of(check) for check in replay_checks] == [
        check_verdict.code_of(check) for check in checks
    ]


def test_display_text_really_does_differ(runs) -> None:
    """Otherwise the comparison above could pass by comparing nothing."""

    rendered = {
        language: json.dumps(
            [check.get("label") for check in checks], ensure_ascii=False,
        )
        for language, (_state, checks) in runs.items()
    }
    assert len(set(rendered.values())) >= 4, rendered


def test_the_script_actually_produced_checks_and_mechanics(runs) -> None:
    """A harness that silently plays nothing would pass every parity test."""

    state, checks = runs[LANGUAGES[0]]
    assert len(checks) == len(SCRIPT)
    assert all(check.get("roll") for check in checks)
    assert all(check_verdict.code_of(check) for check in checks)
    players = state["players"]
    assert players["a"]["character_sheet"]["hp"] == 19  # 24 - 5
    assert players["b"]["character_sheet"]["luck"] == 12