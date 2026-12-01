"""ADR-0015 Validation §1: the same game in five languages is the same game.

The ADR asks for one end-to-end guarantee, not five per-area ones:

    fixed dice + a fixed scripted round, run under zh-CN / en / ja / de / ru;
    the normalised save — resources, economy, combat state, the codes the core
    derives — must be identical field by field. Only display text may differ.

This module is that harness. It builds the same table, plays the same script of
checks and state changes through the real settlement path, and then compares a
*normalised* projection of the persisted state: only the locale-rendered copies
of a check are removed, everything canonical must match exactly.

Two dice systems are covered:

* ``dnd5e`` (d20) exercises the seeded-RNG path
  ``build_check_request`` → ``roll_check_request`` → ``resolve_check_request``;
* ``freeform_coc`` (d100) scripts die values so the whole success ladder,
  the hard/extreme difficulty upgrades and Luck spending are reached
  deterministically.

Both systems then persist every result with ``src.engine.modules.checks.record``
(so ``modules.checks`` is a real part of the compared save), change HP and Luck
through ``apply_resource_delta``, and reload the save with
``GameInstance.from_dict`` to prove the deserialised projection is equivalent
as well.

Each scripted action carries its own natural wording in all five languages;
the same canonical skill is selected explicitly so the settled request does not
depend on the wording. The installed rule lexicons only ship zh-CN / en / ja
intent aliases, which is why the scripts keep the wording neutral and the
canonical intent resolves to ``generic`` in every language — the harness
compares that resolved intent and ``kind`` per action, it does not claim to
cover de/ru text-intent recall (see ADR-0015 Validation §1).

Nothing here is a mock: the functions above, ``check_verdict.code_of``,
``apply_resource_delta``, ``GameInstance.to_dict`` and ``GameInstance.from_dict``
are the production paths.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from src.engine import check_verdict
from src.engine.character_utils import apply_resource_delta, normalize_character_sheet
from src.engine.checks import build_check_request, resolve_check_request, roll_check_request
from src.engine.game_instance import GameInstance
from src.engine.modules import checks as checks_module
from src.rules.rule_system import RuleSystem

LANGUAGES = ("zh-CN", "en", "ja", "de", "ru")
RNG_SEED = 20260101
RULE_IDS = ("dnd5e", "freeform_coc")

#: Rendered-text fields on one check record. These are the only fields a locale
#: is allowed to change; the canonical facts keep their own keys
#: (``attribute_key``, ``verdict_code``, ``modifier``, ``dc``, ...). This is a
#: scoped projection, *not* a recursive "drop this key everywhere" rule: a
#: structured ``reason`` / ``detail`` outside a check, and the canonical
#: ``attribute`` of a CheckRequest, must survive the comparison.
CHECK_DISPLAY_FIELDS = frozenset({
    "label",
    "verdict",
    "advantage_note",
    "modifier_breakdown",
    "attribute",  # rendered attribute name; `attribute_key` is canonical
})
#: Per-run identity, never a mechanic (also rewritten by ``uuid4`` per check).
CHECK_IDENTITY_FIELDS = frozenset({"check_id"})
#: A CheckRequest renders only these per language; ``attribute`` here is the
#: canonical attribute *key*, so it must not be stripped.
REQUEST_DISPLAY_FIELDS = frozenset({"check_id", "label", "advantage_note"})

#: The same four natural actions in every supported language. They deliberately
#: avoid the shipped intent aliases so the resolved canonical intent is the
#: stable ``generic`` code in all five languages (see module docstring).
TEXTS: dict[str, dict[str, str]] = {
    "examine": {
        "zh-CN": "我把账本摊开",
        "en": "I lay the ledger open",
        "ja": "帳簿を広げる",
        "de": "Ich breite das Kontobuch aus",
        "ru": "Я раскрываю гроссбух",
    },
    "wait": {
        "zh-CN": "我放缓呼吸等待动静",
        "en": "I slow my breathing and wait",
        "ja": "呼吸を整えて待つ",
        "de": "Ich atme ruhig und warte",
        "ru": "Я замедляю дыхание и жду",
    },
    "speak": {
        "zh-CN": "我轻声和他说了几句",
        "en": "I speak softly to him",
        "ja": "彼に静かに話しかける",
        "de": "Ich spreche leise mit ihm",
        "ru": "Я тихо говорю с ним",
    },
    "strike": {
        "zh-CN": "我向哥布林挥出长剑",
        "en": "I bring my longsword down on the goblin",
        "ja": "ゴブリンに長剣を振り下ろす",
        "de": "Ich führe mein Langschwert gegen den Goblin",
        "ru": "Я обрушиваю длинный меч на гоблина",
    },
}

#: d20 script. ``roll_check_request`` draws from the seeded RNG in the same
#: order for every language, so the verdicts are reproducible.
D20_SCRIPT = (
    {"text": "strike", "user_id": "a", "selected_skill": "athletics"},
    {"text": "examine", "user_id": "b", "selected_skill": "investigation"},
    {"text": "strike", "user_id": "a", "selected_skill": "athletics"},
    {"text": "speak", "user_id": "b", "selected_skill": "persuasion"},
)

#: d100 script. Die values are scripted so the ladder, required difficulties and
#: Luck cost are covered deterministically:
#:   critical / extreme / hard / regular / failure (+Luck) / critical failure,
#:   a hard-required regular success downgraded to failure, and an
#:   extreme-required hard success downgraded to failure.
D100_SCRIPT = (
    {"text": "examine", "user_id": "a", "selected_skill": "spot_hidden", "dice_value": 1},
    {"text": "examine", "user_id": "a", "selected_skill": "spot_hidden", "dice_value": 12},
    {"text": "examine", "user_id": "a", "selected_skill": "spot_hidden", "dice_value": 30},
    {"text": "wait", "user_id": "a", "selected_skill": "listen", "dice_value": 50},
    {
        "text": "examine", "user_id": "a", "selected_skill": "library_use",
        "dice_value": 35, "difficulty": "hard",
    },
    {"text": "speak", "user_id": "a", "selected_skill": "persuade", "dice_value": 80},
    {"text": "speak", "user_id": "a", "selected_skill": "persuade", "dice_value": 100},
    {
        "text": "wait", "user_id": "a", "selected_skill": "listen",
        "dice_value": 15, "difficulty": "extreme",
    },
)

D20_SKILLS = (
    {"id": "athletics", "name": "athletics", "value": 6},
    {"id": "investigation", "name": "investigation", "value": 5},
    {"id": "persuasion", "name": "persuasion", "value": 6},
)
D100_SKILLS = (
    {"id": "spot_hidden", "name": "spot_hidden", "value": 60},
    {"id": "listen", "name": "listen", "value": 50},
    {"id": "library_use", "name": "library_use", "value": 40},
    {"id": "persuade", "name": "persuade", "value": 70},
)
D20_ATTRIBUTES = {"str": 14, "dex": 15, "con": 13, "int": 11, "wis": 12, "cha": 9}
D100_ATTRIBUTES = {
    "str": 60, "con": 50, "siz": 55, "dex": 65, "app": 50, "int": 70,
    "pow": 60, "edu": 75,
}


@dataclass(frozen=True)
class Playthrough:
    """One language's run: the save, its reload, and the checks it produced."""

    state: dict[str, Any]
    reloaded: dict[str, Any]
    checks: list[dict[str, Any]]
    requests: list[dict[str, Any]]


def _rule(rule_id: str) -> RuleSystem:
    return RuleSystem.load(Path("templates/rules") / f"{rule_id}.json")


def _script(rule_id: str) -> tuple[dict[str, Any], ...]:
    return D100_SCRIPT if rule_id == "freeform_coc" else D20_SCRIPT


def _player_sheet(rule_id: str, hp: int, max_hp: int, luck: int) -> dict[str, Any]:
    d100 = rule_id == "freeform_coc"
    return {
        "deceased": False,
        "hp": hp,
        "max_hp": max_hp,
        "luck": luck,
        "class": "fighter" if not d100 else "private_detective",
        "level": 3,
        "attributes": dict(D100_ATTRIBUTES if d100 else D20_ATTRIBUTES),
        "skills": [dict(row) for row in (D100_SKILLS if d100 else D20_SKILLS)],
        "resources": {},
        "equipment": [],
    }


def _instance(language: str, rule_id: str) -> GameInstance:
    instance = GameInstance(game_key=("web", "locale-equivalence", "bot"))
    instance.language = language
    instance.players = {
        "a": {
            "character_name": "Yuluo",
            "character_sheet": _player_sheet(rule_id, 24, 24, 40),
        },
        "b": {
            "character_name": "Xingmo",
            "character_sheet": _player_sheet(rule_id, 18, 18, 40),
        },
    }
    for player in instance.players.values():
        normalize_character_sheet(player["character_sheet"])
    return instance


def _play(rule_id: str, language: str) -> Playthrough:
    """Play the script in one language through the production settlement path."""

    rule = _rule(rule_id)
    instance = _instance(language, rule_id)
    random.seed(RNG_SEED)
    results: list[dict[str, Any]] = []
    requests: list[dict[str, Any]] = []

    for position, action in enumerate(_script(rule_id)):
        entry: dict[str, Any] = {
            "user_id": action["user_id"],
            "text": TEXTS[action["text"]][language],
        }
        if action.get("selected_skill"):
            entry["selected_skill"] = action["selected_skill"]
        request = build_check_request(instance, entry, rule)
        if not request:
            continue
        requests.append(request)

        if "dice_value" in action:
            # Scripted die: the settlement still goes through the real resolver.
            value = int(action["dice_value"])
            rolls = [value]
        else:
            rolled = roll_check_request(request, rule)
            value = int(rolled["value"])
            rolls = list(rolled["rolls"])
        entry["check_request"] = request
        entry["dice_value"] = value
        entry["dice_rolls"] = rolls
        if action.get("difficulty"):
            # The planner declares difficulty on the request; mirror that here.
            request["difficulty"] = action["difficulty"]

        resolved = resolve_check_request(instance, entry, rule)
        if not resolved:
            continue
        # Persist through the module owner; `modules.checks` becomes part of the
        # compared save instead of the harness keeping results only in memory.
        checks_module.record(instance, resolved)
        results.append(resolved)

    # Mechanics that also exist outside checks, through the production resource
    # path (never by assigning `sheet["hp"]` / `sheet["luck"]` in the test).
    apply_resource_delta(instance.players["a"]["character_sheet"], "hp", -5, rule)
    apply_resource_delta(instance.players["b"]["character_sheet"], "luck", -28, rule)

    state = instance.to_dict()
    # Reload the exact save projection; the harness must hold for deserialised
    # state too, not just the live aggregate.
    reloaded = GameInstance.from_dict(state).to_dict()
    return Playthrough(state=state, reloaded=reloaded, checks=results, requests=requests)


@pytest.fixture(scope="module", params=RULE_IDS)
def runs(request: pytest.FixtureRequest) -> tuple[str, dict[str, Playthrough]]:
    rule_id = str(request.param)
    return rule_id, {language: _play(rule_id, language) for language in LANGUAGES}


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


def _canonical_check(check: Any) -> Any:
    """Drop only a check's rendered-text and per-run fields."""

    if not isinstance(check, dict):
        return check
    return {
        key: value
        for key, value in check.items()
        if key not in CHECK_DISPLAY_FIELDS and key not in CHECK_IDENTITY_FIELDS
    }


def _check_projection(check: dict[str, Any]) -> dict[str, Any]:
    """The complete canonical check record, compared field by field."""

    return _scrub_ids(_canonical_check(check))


def _request_projection(request: dict[str, Any]) -> dict[str, Any]:
    """The canonical CheckRequest: canonical attribute, intent, kind and skill."""

    return _scrub_ids({
        key: value
        for key, value in request.items()
        if key not in REQUEST_DISPLAY_FIELDS
    })


def _mechanics(state: dict[str, Any]) -> dict[str, Any]:
    """Canonical projection of a save.

    Rendered text is stripped only from the ``checks`` module slot and the
    language identity is replaced; every other key — including a structured
    ``reason`` / ``detail`` or a canonical ``attribute`` outside a check — is
    kept and compared.
    """

    data = _scrub_ids(state)
    modules = data.get("modules")
    if isinstance(modules, dict) and isinstance(modules.get("checks"), dict):
        slot = dict(modules["checks"])
        slot["last_check"] = _canonical_check(slot.get("last_check"))
        slot["last_checks"] = [
            _canonical_check(check) for check in (slot.get("last_checks") or [])
        ]
        data = {**data, "modules": {**modules, "checks": slot}}
    if "language" in data:
        # The language is itself persisted, and it is the one field that *must*
        # differ; replace it (and only it) in the mechanics comparison.
        data = {**data, "language": "<language>"}
    return data


def test_the_same_script_persists_the_same_mechanics_in_every_language(runs) -> None:
    """The core promise: a locale never changes a persisted result."""

    _rule_id, by_language = runs
    baseline_language = LANGUAGES[0]
    baseline = by_language[baseline_language]
    baseline_state = _mechanics(baseline.state)
    baseline_reloaded = _mechanics(baseline.reloaded)
    baseline_checks = [_check_projection(check) for check in baseline.checks]
    baseline_requests = [_request_projection(request) for request in baseline.requests]

    assert baseline_checks, "the script produced no checks"
    assert _mechanics(GameInstance.from_dict(baseline.reloaded).to_dict()) == baseline_reloaded, (
        "second reload changed canonical state"
    )
    assert baseline_reloaded["modules"]["checks"] == baseline_state["modules"]["checks"]
    for uid in baseline_state["players"]:
        assert (
            baseline_reloaded["players"][uid]["character_sheet"]
            == baseline_state["players"][uid]["character_sheet"]
        )
    # Canonical identifiers really are present, so the comparison is not empty.
    assert all(
        {"verdict_code", "attribute_key", "skill", "kind", "dice"} <= set(check)
        for check in baseline_checks
    )
    assert all(request.get("intent") for request in baseline_requests)
    assert all(
        request.get("kind") in {"check", "attack", "save"}
        for request in baseline_requests
    )

    for language in LANGUAGES[1:]:
        play = by_language[language]
        assert _mechanics(play.state) == baseline_state, language
        assert _mechanics(play.reloaded) == baseline_reloaded, language
        assert [_check_projection(check) for check in play.checks] == baseline_checks, language
        assert (
            [_request_projection(request) for request in play.requests]
            == baseline_requests
        ), language
        assert [check_verdict.code_of(check) for check in play.checks] == [
            check_verdict.code_of(check) for check in baseline.checks
        ], language


def test_rerunning_the_same_language_is_deterministic(runs) -> None:
    """The harness is only meaningful if the run itself is reproducible."""

    rule_id, by_language = runs
    first = by_language[LANGUAGES[0]]
    replay = _play(rule_id, LANGUAGES[0])
    assert _mechanics(replay.state) == _mechanics(first.state)
    assert [_check_projection(check) for check in replay.checks] == [
        _check_projection(check) for check in first.checks
    ]
    assert [_request_projection(request) for request in replay.requests] == [
        _request_projection(request) for request in first.requests
    ]


def test_display_text_really_does_differ(runs) -> None:
    """Otherwise the comparison above could pass by comparing nothing."""

    _rule_id, by_language = runs
    labels = {
        language: tuple(check.get("label") for check in play.checks)
        for language, play in by_language.items()
    }
    verdicts = {
        language: tuple(check.get("verdict") for check in play.checks)
        for language, play in by_language.items()
    }
    rendered = {
        language: (labels[language], verdicts[language])
        for language in LANGUAGES
    }

    # The label suffix is a locale resource in all five languages.
    assert len(set(labels.values())) == len(LANGUAGES), labels
    # The combined rendered text is pairwise different in all five languages.
    assert len(set(rendered.values())) == len(LANGUAGES), rendered
    # `check_verdict` ships zh-CN and en catalogs; ja/de/ru intentionally fall
    # back to English until their catalogs exist, so the *verdict* axis has two
    # renderings while the label axis carries the five-way distinction.
    assert verdicts["zh-CN"] != verdicts["en"], verdicts
    assert verdicts["ja"] == verdicts["de"] == verdicts["ru"] == verdicts["en"], verdicts
    assert all(all(value for value in column) for column in verdicts.values())


def test_the_script_actually_produced_checks_and_mechanics(runs) -> None:
    """A harness that silently plays nothing would pass every parity test."""

    rule_id, by_language = runs
    play = by_language[LANGUAGES[0]]
    script = _script(rule_id)

    assert len(play.checks) == len(script)
    assert all(check.get("roll") for check in play.checks)
    assert all(check_verdict.code_of(check) for check in play.checks)

    # The checks really were written to the owned module slot, not just kept in
    # the local result list.
    slot = play.state["modules"]["checks"]
    assert len(slot["last_checks"]) == len(script)
    assert slot["last_check"] == play.checks[-1]

    players = play.state["players"]
    assert players["a"]["character_sheet"]["hp"] == 19  # 24 - 5, via resource path
    assert players["a"]["character_sheet"]["resources"]["hp"]["current"] == 19
    assert players["b"]["character_sheet"]["luck"] == 12  # 40 - 28, via resource path

    if rule_id != "freeform_coc":
        return

    # d100: every shipped success level and the difficulty / Luck branches.
    codes = [check["verdict_code"] for check in play.checks]
    assert codes == [
        check_verdict.CRITICAL_SUCCESS,
        check_verdict.EXTREME_SUCCESS,
        check_verdict.HARD_SUCCESS,
        check_verdict.REGULAR_SUCCESS,
        check_verdict.FAILURE,
        check_verdict.FAILURE,
        check_verdict.CRITICAL_FAILURE,
        check_verdict.FAILURE,
    ]

    critical, extreme, hard, regular, hard_required, plain_failure, fumble, extreme_required = (
        play.checks
    )
    assert critical["threshold"] == 60
    assert critical["hard_threshold"] == 30
    assert critical["extreme_threshold"] == 12
    assert extreme["threshold"] == 60
    assert hard["threshold"] == 60
    assert regular["threshold"] == 50

    assert hard_required["difficulty"] == "hard"
    assert hard_required["required_threshold"] == 20
    assert hard_required["achieved_verdict"] == check_verdict.REGULAR_SUCCESS
    assert hard_required["luck_cost"] == 15  # 35 - 20
    assert hard_required["luck_spend_available"] is True

    assert plain_failure["luck_cost"] == 10  # 80 - 70
    assert plain_failure["luck_spend_available"] is True
    assert fumble["luck_cost"] is None
    assert fumble["is_fumble"] is True

    assert extreme_required["difficulty"] == "extreme"
    assert extreme_required["required_threshold"] == 10
    assert extreme_required["achieved_verdict"] == check_verdict.HARD_SUCCESS
    assert extreme_required["luck_cost"] == 5  # 15 - 10


def test_display_only_stripping_is_scoped() -> None:
    """Only rendered check fields are dropped; canonical keys survive."""

    check = {
        "check_id": "check-1",
        "label": "运动检定",
        "verdict": "成功",
        "attribute": "力量",
        "attribute_key": "str",
        "verdict_code": check_verdict.SUCCESS,
        "reason": "structured reason kept",
        "detail": {"attribute": "kept"},
    }
    state = {
        "language": "de",
        "modules": {
            "checks": {
                "schema_version": 1,
                "last_check": dict(check),
                "last_checks": [dict(check)],
            }
        },
        "world_state": {"reason": "r", "detail": {"attribute": "a"}},
    }

    mechanics = _mechanics(state)
    persisted = mechanics["modules"]["checks"]["last_check"]
    assert "label" not in persisted
    assert "verdict" not in persisted
    assert "attribute" not in persisted
    assert persisted["attribute_key"] == "str"
    assert persisted["verdict_code"] == check_verdict.SUCCESS
    assert persisted["reason"] == "structured reason kept"
    assert persisted["detail"] == {"attribute": "kept"}
    # Structured data outside a check is untouched.
    assert mechanics["world_state"] == {"reason": "r", "detail": {"attribute": "a"}}
    assert mechanics["language"] == "<language>"

    # A CheckRequest's `attribute` is canonical, not rendered text.
    assert _request_projection({
        "check_id": "check-1",
        "label": "运动检定",
        "advantage_note": None,
        "attribute": "str",
        "intent": "generic",
        "kind": "check",
        "skill": "athletics",
    }) == {
        "attribute": "str",
        "intent": "generic",
        "kind": "check",
        "skill": "athletics",
    }