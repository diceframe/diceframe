"""PR-1: every dnd2024 dice roll takes its entropy from one place.

These tests pin the *source* of the dice, not the dice themselves.  The default
must be :func:`server_rng`, and an injected source must win over it.  Getting
this wrong is silent: a roll still happens, it just no longer belongs to
whoever believed they were rolling it.

That silence is why every injection test also asserts a *call count*.  A face
alone can match by chance -- 1 in 20 for a d20, 1 in 4 for a d4 -- so an
assertion on the value only would stay green after the injection was dropped.
"""

from __future__ import annotations

import random
from copy import deepcopy

import pytest

from src.engine import dice_rng
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024 import runtime as runtime_module
from src.rulesets.dnd2024.combat import engine as engine_module
from src.rulesets.dnd2024.items import charges as charges_module
from src.rulesets.dnd2024.items.charges import recharge_for_rest
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng
from test_dnd2024_survivor import _goblin, _instance, _sheet


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def sheet(runtime: Dnd2024Runtime) -> dict:
    return _sheet(runtime, 3, "stalwart_guardian")


class _SpyRng:
    """A deterministic source that records how often it was asked."""

    def __init__(self, value: int = 17) -> None:
        self.value = value
        self.calls = 0

    def randint(self, minimum: int, maximum: int) -> int:
        assert minimum <= self.value <= maximum
        self.calls += 1
        return self.value


class _FalsyRng(_SpyRng):
    """An entropy source that is falsy; ``x or default`` would silently drop it."""

    def __bool__(self) -> bool:
        return False


def _forbid_server_rng(monkeypatch: pytest.MonkeyPatch, module) -> None:
    """Fail the moment the default source is reached."""

    def _boom():
        raise AssertionError("server_rng() was used although an rng was injected")

    monkeypatch.setattr(module, "server_rng", _boom)


def _combat(runtime: Dnd2024Runtime, sheet: dict) -> tuple[object, object]:
    engine, instance = _instance(runtime.load_bundle("en"), deepcopy(sheet))
    intent = {
        "intent_id": "start-1",
        "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "submitted_by": "gm",
        "enemies": [_goblin()],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([15, 12]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    assert ruleset_runtime.state(instance)["combat"]["status"] == "active"
    return engine, instance


def _enroll(runtime: Dnd2024Runtime, sheet: dict, rng=None, *, joining: dict | None = None):
    engine, instance = _combat(runtime, sheet)
    instance.players["late"] = {
        "character_name": "Latecomer",
        "character_sheet": deepcopy(joining) if joining is not None else _sheet(runtime, 1, "stalwart_guardian"),
    }
    result = engine.add_player_to_active_combat(instance, "late", rng=rng)
    assert result["ok"] is True, result
    return next(
        item for item in result["combat"]["initiative_rolls"]
        if item["actor_id"] == "player:late"
    )


# ---------------------------------------------------------------------------
# The default entry point
# ---------------------------------------------------------------------------

def test_server_rng_returns_the_system_source() -> None:
    source = dice_rng.server_rng()

    # ``random.Random`` would pass an isinstance check too, so pin the concrete
    # type that does not carry a seedable state of its own.
    assert isinstance(source, random.SystemRandom)
    assert all(1 <= source.randint(1, 20) <= 20 for _ in range(200))


# ---------------------------------------------------------------------------
# Late join: the Initiative roll of a player who joins mid-fight
# ---------------------------------------------------------------------------

def test_late_join_initiative_uses_the_injected_source(
    runtime: Dnd2024Runtime, sheet: dict, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_server_rng(monkeypatch, engine_module)
    source = _SpyRng(20)

    row = _enroll(runtime, sheet, source)

    assert source.calls == 1
    assert row["roll"] == 20
    assert row["joined_late"] is True


def test_late_join_preserves_disadvantage_dice_and_revive_penalty(runtime, sheet) -> None:
    joining = _sheet(runtime, 1, "stalwart_guardian")
    conditions = joining["ruleset_character"].setdefault("conditions", {})
    conditions["resurrection_tax"] = {"duration": "until_long_rest"}
    joining["ruleset_character"]["revive_penalty"] = 4
    dice = SequenceRng([17, 8])
    row = _enroll(runtime, sheet, dice, joining=joining)
    assert dice.values == []
    assert row["rolls"] == [17, 8]
    assert row["advantage_mode"] == "disadvantage"
    assert row["roll"] == 8
    assert row["total"] == 8 + row["modifier"] - 4
    assert row["revive_penalty"] == 4


def test_late_join_does_not_drop_a_falsy_source(
    runtime: Dnd2024Runtime, sheet: dict, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # ``rng or server_rng()`` passes every other test in this file and fails
    # only here: the injected value is real but falsy.
    _forbid_server_rng(monkeypatch, engine_module)
    source = _FalsyRng(19)

    row = _enroll(runtime, sheet, source)

    assert source.calls == 1
    assert row["roll"] == 19


def test_late_join_falls_back_to_server_rng(
    runtime: Dnd2024Runtime, sheet: dict, monkeypatch: pytest.MonkeyPatch,
) -> None:
    spy = _SpyRng(17)
    monkeypatch.setattr(engine_module, "server_rng", lambda: spy)

    row = _enroll(runtime, sheet, None)

    assert spy.calls == 1
    assert row["roll"] == 17


# ---------------------------------------------------------------------------
# Ability checks settled outside combat (GAP-4 GM requests)
# ---------------------------------------------------------------------------

def test_ability_check_uses_the_injected_source(
    runtime: Dnd2024Runtime, sheet: dict, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_server_rng(monkeypatch, runtime_module)
    _, instance = _instance(runtime.load_bundle("en"), deepcopy(sheet))
    source = _SpyRng(11)

    settled = runtime.resolve_ability_check(
        instance, "gm", {"ability": "dex", "dc": 5}, rng=source,
    )

    assert source.calls == 1
    assert settled["rolls"] == [11]


def test_ability_check_does_not_drop_a_falsy_source(
    runtime: Dnd2024Runtime, sheet: dict, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_server_rng(monkeypatch, runtime_module)
    _, instance = _instance(runtime.load_bundle("en"), deepcopy(sheet))
    source = _FalsyRng(14)

    settled = runtime.resolve_ability_check(
        instance, "gm", {"ability": "dex", "dc": 5}, rng=source,
    )

    assert source.calls == 1
    assert settled["rolls"] == [14]


def test_ability_check_falls_back_to_server_rng(
    runtime: Dnd2024Runtime, sheet: dict, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # This used to reach the process-wide ``random.randint`` while the rest of
    # the ruleset went through an injected source: one dice path outside the
    # entry point that every later PR would have missed.
    spy = _SpyRng(13)
    monkeypatch.setattr(runtime_module, "server_rng", lambda: spy)
    _, instance = _instance(runtime.load_bundle("en"), deepcopy(sheet))

    settled = runtime.resolve_ability_check(
        instance, "gm", {"ability": "dex", "dc": 5},
    )

    assert spy.calls == 1
    assert settled["rolls"] == [13]


# ---------------------------------------------------------------------------
# Dice-shaped recharge amounts
# ---------------------------------------------------------------------------

def _recharge_case(item_id: str = "pr1_wand", amount: str = "1d4"):
    from test_dnd2024_item_review_remediation import (
        _carry, _install_item, _reconcile, _runtime_sheet, _wand,
    )

    recharge_runtime, item_sheet = _runtime_sheet()
    ref = _install_item(
        recharge_runtime,
        _wand(recharge={"on": "dawn", "amount": amount}, item_id=item_id),
    )
    _carry(item_sheet, {ref: 1})
    _reconcile(recharge_runtime, item_sheet)
    canonical = item_sheet["ruleset_character"]
    key = next(
        row["instance_id"] for row in item_sheet["inventory"]
        if row.get("item_ref") == ref
    )
    canonical["equipment"]["item_state"][key]["charges"]["current"] = 0
    return canonical, recharge_runtime.load_bundle("en"), ref, key


def test_recharge_uses_the_injected_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_server_rng(monkeypatch, charges_module)
    canonical, bundle, ref, key = _recharge_case()
    source = _SpyRng(2)

    events = recharge_for_rest(canonical, bundle, {key: ref}, "long", rng=source)

    assert source.calls == 1
    assert events[0]["rolls"] == [2]
    assert events[0]["after"] == 2
    assert events[0]["instance_id"] == key
    assert canonical["equipment"]["item_state"][key]["charges"]["current"] == 2


def test_recharge_does_not_drop_a_falsy_source(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_server_rng(monkeypatch, charges_module)
    canonical, bundle, ref, key = _recharge_case()
    source = _FalsyRng(3)

    events = recharge_for_rest(canonical, bundle, {key: ref}, "long", rng=source)

    assert source.calls == 1
    assert events[0]["rolls"] == [3]


def test_recharge_falls_back_to_server_rng(monkeypatch: pytest.MonkeyPatch) -> None:
    spy = _SpyRng(3)
    monkeypatch.setattr(charges_module, "server_rng", lambda: spy)
    canonical, bundle, ref, key = _recharge_case()

    events = recharge_for_rest(canonical, bundle, {key: ref}, "long")

    assert spy.calls == 1
    assert events[0]["rolls"] == [3]


def test_recharge_resolves_one_source_for_the_whole_rest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two charged items in one rest must resolve server_rng() once and consume
    # one stream across both items: a per-item server_rng() call inside the loop
    # would pass every single-item test and injected-rng test, failing only here.
    from test_dnd2024_item_review_remediation import (
        _carry, _install_item, _reconcile, _runtime_sheet, _wand,
    )

    recharge_runtime, item_sheet = _runtime_sheet()
    first = _install_item(
        recharge_runtime,
        _wand(recharge={"on": "dawn", "amount": "1d4"}, item_id="pr1_wand_a"),
    )
    second = _install_item(
        recharge_runtime,
        _wand(recharge={"on": "dawn", "amount": "1d4"}, item_id="pr1_wand_b"),
    )
    _carry(item_sheet, {first: 1, second: 1})
    _reconcile(recharge_runtime, item_sheet)
    canonical = item_sheet["ruleset_character"]
    keys = {
        row["item_ref"]: row["instance_id"]
        for row in item_sheet["inventory"]
        if row.get("item_ref") in (first, second)
    }
    for ref in (first, second):
        canonical["equipment"]["item_state"][keys[ref]]["charges"]["current"] = 0

    factory_calls = 0
    spy = _SpyRng(2)

    def _one_source():
        nonlocal factory_calls
        factory_calls += 1
        return spy

    monkeypatch.setattr(charges_module, "server_rng", _one_source)
    events = recharge_for_rest(
        canonical, recharge_runtime.load_bundle("en"),
        {keys[first]: first, keys[second]: second}, "long",
    )

    assert factory_calls == 1
    assert spy.calls == 2
    assert [event["rolls"] for event in events] == [[2], [2]]
