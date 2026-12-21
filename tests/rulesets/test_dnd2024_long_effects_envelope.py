"""Long-effect envelope: permanent entries, visibility and viewer projection."""

from __future__ import annotations

import json

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.field.long_effects_view import project_long_effects
from src.rulesets.dnd2024.features.resources import fly_speed_from, long_effect_active
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import EventBatchError
from test_dnd2024_channel_control import _inject, _setup
from test_dnd2024_long_effects import _sorcerer


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def sorcerer(bundle):
    return _sorcerer(bundle, 14)


def _applied(effect_id: str, effect: dict) -> dict:
    return {
        "type": "dnd2024.long_effect.applied",
        "actor_id": "player:gm",
        "effect_id": effect_id,
        "effect": effect,
    }


def _character(instance) -> dict:
    return instance.get_character_sheet("gm")["ruleset_character"]


def test_a_permanent_effect_has_no_deadline(sorcerer) -> None:
    engine, instance = _setup(sorcerer)
    _inject(engine, instance, [_applied("permanent_fly", {
        "kind": "spell_effect",
        "source": {"type": "spell", "ref": "spell:light"},
        "expires_at": None,
        "duration": "until_dispelled",
        "detail": {"fly_speed": 60},
    })])

    character = _character(instance)
    stored = character["long_effects"]["permanent_fly"]
    assert stored["expires_at"] is None
    assert stored["duration"] == "until_dispelled"
    assert stored["kind"] == "spell_effect"
    assert stored["source"] == {"type": "spell", "ref": "spell:light"}
    assert long_effect_active(character, "permanent_fly", 10**9) is not None
    assert fly_speed_from(character, 10**9) == 60


@pytest.mark.parametrize("duration", [None, "hours"])
def test_a_permanent_effect_requires_a_permanent_duration(
    sorcerer, duration: str | None,
) -> None:
    engine, instance = _setup(sorcerer)
    effect = {"expires_at": None, "detail": {"fly_speed": 60}}
    if duration is not None:
        effect["duration"] = duration

    with pytest.raises(EventBatchError):
        _inject(engine, instance, [_applied("permanent_fly", effect)])

    assert "permanent_fly" not in (_character(instance).get("long_effects") or {})


def test_replaying_an_applied_event_cannot_overwrite_a_permanent_entry(
    sorcerer,
) -> None:
    engine, instance = _setup(sorcerer)
    _inject(engine, instance, [_applied("permanent_fly", {
        "expires_at": None, "duration": "permanent",
        "detail": {"fly_speed": 60},
    })])
    _inject(engine, instance, [_applied("permanent_fly", {
        "expires_at": 999999, "detail": {"fly_speed": 30},
    })])

    stored = _character(instance)["long_effects"]["permanent_fly"]
    assert stored["expires_at"] is None
    assert stored["detail"] == {"fly_speed": 60}


def test_a_timed_effect_cannot_be_extended_by_an_earlier_or_equal_replay(
    sorcerer,
) -> None:
    engine, instance = _setup(sorcerer)
    _inject(engine, instance, [_applied("timed", {
        "expires_at": 100, "detail": {"fly_speed": 30},
    })])
    _inject(engine, instance, [_applied("timed", {
        "expires_at": 100, "detail": {"fly_speed": 99},
    })])
    assert _character(instance)["long_effects"]["timed"]["expires_at"] == 100

    _inject(engine, instance, [_applied("timed", {
        "expires_at": 200, "detail": {"fly_speed": 30},
    })])
    assert _character(instance)["long_effects"]["timed"]["expires_at"] == 200


def test_a_timed_effect_can_be_promoted_to_permanent(sorcerer) -> None:
    engine, instance = _setup(sorcerer)
    _inject(engine, instance, [_applied("timed", {
        "expires_at": 100, "detail": {"fly_speed": 30},
    })])
    _inject(engine, instance, [_applied("timed", {
        "expires_at": None, "duration": "until_dispelled",
        "detail": {"fly_speed": 60},
    })])

    stored = _character(instance)["long_effects"]["timed"]
    assert stored["expires_at"] is None
    assert stored["duration"] == "until_dispelled"


def test_gm_visibility_entries_do_not_leak_into_public_projections(sorcerer) -> None:
    engine, instance = _setup(sorcerer)
    _inject(engine, instance, [
        _applied("public_effect", {
            "expires_at": 1000, "detail": {"fly_speed": 30},
        }),
        _applied("gm_effect", {
            "expires_at": 1000, "visibility": "gm",
            "detail": {"secret": "gm-only-marker"},
        }),
    ])
    character = _character(instance)
    runtime = Dnd2024Runtime()

    assert set(project_long_effects(character, 0, True)) == {
        "public_effect", "gm_effect",
    }
    assert set(project_long_effects(character, 0, False)) == {"public_effect"}

    view = engine._actor_view(instance, ruleset_runtime.state(instance)["combat"], "player:gm")
    assert set(view["long_effects"]) == {"public_effect", "gm_effect"}

    batch = {"events": [
        _applied("public_effect", {"expires_at": 1000, "detail": {"fly_speed": 30}}),
        _applied("gm_effect", {
            "expires_at": 1000, "visibility": "gm",
            "detail": {"secret": "gm-only-marker"},
        }),
    ]}
    public = runtime.project_intent_result(
        instance, {"ok": True, "event_batch": batch}, "gm", False,
    )
    gm = runtime.project_intent_result(
        instance, {"ok": True, "event_batch": batch}, "gm", True,
    )
    public_ids = [event["effect_id"] for event in public["event_batch"]["events"]]
    gm_ids = [event["effect_id"] for event in gm["event_batch"]["events"]]
    assert public_ids == ["public_effect"]
    assert gm_ids == ["public_effect", "gm_effect"]

    for is_gm in (False, True):
        rendered = json.dumps(runtime.gameplay_view(
            instance, viewer_id="gm", viewer_is_gm=is_gm,
        ))
        assert "gm-only-marker" not in rendered
    assert "public_effect" in json.dumps(project_long_effects(character, 0, False))


def test_an_old_event_without_new_keys_keeps_its_shape(sorcerer) -> None:
    engine, instance = _setup(sorcerer)
    payload = {"expires_at": 500, "detail": {"fly_speed": 30}}
    _inject(engine, instance, [_applied("legacy", payload)])

    assert _character(instance)["long_effects"]["legacy"] == payload
