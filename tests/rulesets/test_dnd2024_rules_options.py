"""Rules options (table rules): the write path, the guard, and the projections.

The read side and the flanking predicate live in ``test_dnd2024_flanking.py``.
This file is about the envelope: what a write accepts, what it refuses with
which stable code, what a repeated write does, and what the table can see.

Writes go through the real intent surface (``runtime.resolve_intent`` ->
``apply_event_batch``) rather than poking the slot, because the error codes and
the event are the contract the web layer and the front end match on.
"""

from __future__ import annotations

import random

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.options import (
    CATALOG,
    GM_ONLY,
    INVALID_VALUE,
    LOCKED_IN_COMBAT,
    UNKNOWN_KEY,
    UNSUPPORTED_VALUE,
    degraded_options,
    option_value,
    rules_options_view,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

MODE = "dnd2024.combat.flanking.mode"
PAYOFF = "dnd2024.combat.flanking.payoff"
DIE = "dnd2024.combat.flanking.die"
DIAGONAL = "dnd2024.combat.movement.diagonal"


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _instance() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-rules-options", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    gm = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": gm}
    assert instance.bind_ruleset_runtime(gm["rule_binding"])
    return runtime, instance


def _set(runtime: Dnd2024Runtime, instance: GameInstance, **fields) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"option-{fields.get('option_key')}-{version}",
        "type": "rules.option.set",
        "expected_version": version,
        "submitted_by": fields.pop("submitted_by", "gm"),
        **fields,
    }
    resolved = runtime.resolve_intent(instance, intent, random.Random(7))
    assert resolved["ok"] is True, resolved
    applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True
    return resolved


def _refused(runtime: Dnd2024Runtime, instance: GameInstance, **fields) -> str:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"option-{version}",
        "type": "rules.option.set",
        "expected_version": version,
        "submitted_by": fields.pop("submitted_by", "gm"),
        **fields,
    }
    resolved = runtime.resolve_intent(instance, intent, random.Random(7))
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _events(resolved: dict) -> list[dict]:
    return list(resolved["event_batch"]["events"])


def _option_events(resolved: dict) -> list[dict]:
    return [
        event for event in _events(resolved)
        if event["type"] == "dnd2024.rules.option_changed"
    ]


def _stored(instance: GameInstance) -> dict:
    return (ruleset_runtime.state(instance).get("options") or {}).get("values") or {}


def test_write_stores_the_value_and_emits_one_event() -> None:
    runtime, instance = _instance()
    resolved = _set(runtime, instance, option_key=MODE, value="adjacent_ally")

    events = _option_events(resolved)
    assert len(events) == 1
    assert _stored(instance) == {MODE: "adjacent_ally"}
    assert option_value(instance, MODE) == "adjacent_ally"


def test_change_event_key_order_is_frozen() -> None:
    """Key order is part of the event contract; dict equality cannot catch it."""

    runtime, instance = _instance()
    resolved = _set(runtime, instance, option_key=MODE, value="adjacent_ally")
    event = _option_events(resolved)[0]
    assert list(event) == ["type", "option_key", "from", "to", "by", "revision"]
    assert (event["from"], event["to"], event["by"]) == ("off", "adjacent_ally", "gm")


@pytest.mark.parametrize(
    ("option_key", "value", "code"),
    [
        (MODE, "opposite_sides", UNSUPPORTED_VALUE),
        (PAYOFF, "sneaky", UNSUPPORTED_VALUE),
        (DIE, 5, UNSUPPORTED_VALUE),
        (DIE, 4.0, INVALID_VALUE),
        (DIE, "d4", INVALID_VALUE),
        ("dnd2024.combat.nope", "on", UNKNOWN_KEY),
    ],
)
def test_rejected_writes_leave_no_state(
    option_key: str, value: object, code: str,
) -> None:
    runtime, instance = _instance()
    error = _refused(runtime, instance, option_key=option_key, value=value)
    assert error.startswith(f"{code}:")
    assert _stored(instance) == {}


def test_bonus_die_faces_are_writable() -> None:
    runtime, instance = _instance()
    for die in (4, 6, 8):
        _set(runtime, instance, option_key=DIE, value=die)
        assert option_value(instance, DIE) == die


def test_change_is_locked_while_combat_is_active() -> None:
    """Reopening a rule mid-fight makes "why did last turn not have it" a
    question with no good answer at the table."""

    runtime, instance = _instance()
    state = ruleset_runtime.state(instance)
    state["combat"] = {"status": "active"}
    error = _refused(runtime, instance, option_key=MODE, value="adjacent_ally")
    assert error.startswith(f"{LOCKED_IN_COMBAT}:")


def test_writing_the_same_value_is_a_noop() -> None:
    runtime, instance = _instance()
    _set(runtime, instance, option_key=MODE, value="adjacent_ally")
    revision = ruleset_runtime.state(instance)["options"]["revision"]

    second = _set(runtime, instance, option_key=MODE, value="adjacent_ally")
    assert _option_events(second) == []
    assert ruleset_runtime.state(instance)["options"]["revision"] == revision
    assert _stored(instance) == {MODE: "adjacent_ally"}


def test_old_save_without_options_reads_defaults_and_stays_writable() -> None:
    runtime, instance = _instance()
    assert "options" not in ruleset_runtime.state(instance)
    assert option_value(instance, MODE) == "off"

    _set(runtime, instance, option_key=MODE, value="adjacent_ally")
    assert option_value(instance, MODE) == "adjacent_ally"


def test_unknown_stored_option_degrades_and_is_reported() -> None:
    """A save written by a newer build must still open; the table must be told
    the rule is no longer in force instead of silently losing it."""

    runtime, instance = _instance()
    state = ruleset_runtime.state(instance)
    state["options"] = {
        "schema_version": 1, "revision": 3,
        "values": {"dnd2024.combat.removed_rule": "on", MODE: "opposite_sides"},
    }
    assert option_value(instance, MODE) == "off"
    assert degraded_options(instance) == [MODE, "dnd2024.combat.removed_rule"]
    view = {row["key"]: row for row in rules_options_view(instance)}
    assert view[MODE]["degraded"] is True
    # The view lists the catalog, not the store: a key this build has never
    # heard of cannot be described, so it is reported by name instead.
    assert "dnd2024.combat.removed_rule" not in view


def test_only_the_gm_may_change_a_rule() -> None:
    runtime, instance = _instance()
    instance.players["ally"] = {
        "character_name": "Mira", "character_sheet": _character(runtime, "curious_arcanist", "Mira"),
    }
    error = _refused(
        runtime, instance, option_key=MODE, value="adjacent_ally", submitted_by="ally",
    )
    # 稳定码，不是文案：前端按 RULES_OPTION_* 前缀区分“没有权限”和“值不合法”，
    # 跟其它 GM 操作共用一句通用错误串就分不清了。
    assert error.startswith(f"{GM_ONLY}:")
    assert "only the GM" in error


def test_writing_the_default_clears_an_override_this_build_cannot_apply() -> None:
    """A save may hold a value a newer build wrote (``opposite_sides``), whose
    effective value is already the default.  An idempotence check on the
    effective value alone would refuse to record anything, leaving the table
    stuck on "fell back to the default" with no way to dismiss it."""

    runtime, instance = _instance()
    state = ruleset_runtime.state(instance)
    state["options"] = {
        "schema_version": 1, "revision": 3, "values": {MODE: "opposite_sides"},
    }
    assert option_value(instance, MODE) == "off"
    assert degraded_options(instance) == [MODE]

    resolved = _set(runtime, instance, option_key=MODE, value="off")
    assert len(_option_events(resolved)) == 1
    # 写回默认值删掉覆盖，而不是存一份等于默认值的副本。
    assert _stored(instance) == {}
    assert degraded_options(instance) == []
    assert option_value(instance, MODE) == "off"


def test_catalog_declares_no_external_source() -> None:
    """The rule text we ship is our own implementation; nothing may claim an
    outside authority, because we do not hold one."""

    for entry in CATALOG:
        assert entry["origin"] == "own"
        assert "source_ref" not in entry
        assert entry["default"] in entry["supported"]


def test_gameplay_view_exposes_the_rule_set() -> None:
    runtime, instance = _instance()
    view = runtime.gameplay_view(instance, "gm", True)["campaign"]["rules_options"]
    keys = [row["key"] for row in view]
    assert keys == [MODE, PAYOFF, DIE, DIAGONAL]
    assert all(row["value"] == row["default"] for row in view)


def test_gameplay_view_shows_the_change_to_every_player() -> None:
    runtime, instance = _instance()
    _set(runtime, instance, option_key=MODE, value="adjacent_ally")
    view = runtime.gameplay_view(instance, "ally", False)["campaign"]["rules_options"]
    mode = next(row for row in view if row["key"] == MODE)
    assert mode["value"] == "adjacent_ally"
    assert mode["degraded"] is False
