"""Scene facts: GM write intents, reducer, expiry and viewer projection."""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.engine.world_state import clock_from_minutes
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_gameplay
from test_dnd2024_failed_d20_windows import _fighter


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def sheet(runtime: Dnd2024Runtime) -> dict:
    return _fighter(runtime, 2)


def _instance(sheet: dict) -> GameInstance:
    instance = GameInstance(
        game_key=("test", "dnd2024-scene-facts", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Hero", "character_sheet": deepcopy(sheet),
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    return instance


def _submit(
    runtime: Dnd2024Runtime, instance: GameInstance, body: dict,
    *, intent_id: str | None = None,
) -> tuple[dict, list[dict]]:
    state = ruleset_runtime.read_state(instance)
    intent = {
        "intent_id": intent_id or f"scene-{state.get('version', 0)}",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": "gm",
        **body,
    }
    resolved = runtime.resolve_intent(instance, intent, None)
    if not resolved.get("ok"):
        return resolved, []
    applied = runtime.apply_event_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved, resolved["event_batch"]["events"]


def _events(events: list[dict], event_type: str) -> list[dict]:
    return [event for event in events if event.get("type") == event_type]


def _facts(instance: GameInstance, scene_id: str = "current") -> dict:
    scenes = ruleset_runtime.state(instance).get("scenes") or {}
    return ((scenes.get(scene_id) or {}).get("facts") or {})


def test_gm_sets_ambient_light_and_the_view_shows_it(runtime, sheet) -> None:
    instance = _instance(sheet)
    resolved, events = _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "ambient_light", "level": "dark"},
    })

    assert resolved["ok"] is True
    fact_set = _events(events, "dnd2024.scene.fact_set")
    assert len(fact_set) == 1
    assert fact_set[0]["scene_id"] == "current"
    assert fact_set[0]["fact_kind"] == "ambient_light"
    assert fact_set[0]["visibility"] == "public"
    assert fact_set[0]["value"] == {"level": "dark", "visibility": "public"}
    assert _facts(instance)["ambient_light"]["level"] == "dark"
    ledger = ruleset_runtime.event_ledger(instance)
    assert ledger[-1]["events"] == events

    view = runtime.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    assert view["scene_facts"] == {
        "scene_id": "current", "label": "",
        "facts": {"ambient_light": {"level": "dark", "visibility": "public"}},
    }


@pytest.mark.parametrize("body", [
    {"type": "scene.fact.set", "fact": {"kind": "ambient_light", "level": "dark"}},
    {"type": "scene.fact.clear", "fact_kind": "ambient_light"},
])
def test_non_gm_scene_writes_are_refused(runtime, sheet, body: dict) -> None:
    instance = _instance(sheet)
    state = ruleset_runtime.state(instance)
    state.setdefault("version", 0)
    before = deepcopy(ruleset_runtime.event_ledger(instance))
    intent = {
        "intent_id": "forged", "expected_version": 0,
        "submitted_by": "player-2", **body,
    }
    resolved = runtime.resolve_intent(instance, intent, None)

    assert resolved["ok"] is False
    assert resolved["code"] == "INVALID_INTENT"
    assert "only the GM" in resolved["error"]
    assert ruleset_runtime.event_ledger(instance) == before


@pytest.mark.parametrize("body", [
    {"type": "scene.fact.set", "fact": {"kind": "ambient_light", "level": "dark"}},
    {"type": "scene.fact.clear", "fact_kind": "ambient_light"},
])
def test_scene_writes_are_refused_while_combat_is_active(runtime, sheet, body: dict) -> None:
    instance = _instance(sheet)
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "ambient_light", "level": "dark"},
    })
    state = ruleset_runtime.state(instance)
    state["combat"] = {"status": "active", "round": 1}
    before = deepcopy(state)
    state_version = int(state.get("version", 0) or 0)
    intent = {
        "intent_id": "while-fighting", "expected_version": state_version,
        "submitted_by": "gm", **body,
    }
    resolved = runtime.resolve_intent(instance, intent, None)

    assert resolved["ok"] is False
    assert resolved["code"] == "INVALID_INTENT"
    assert "combat is active" in resolved["error"]
    assert ruleset_runtime.state(instance) == before


@pytest.mark.parametrize(("fact", "code"), [
    ({"kind": "weather"}, "scene_fact_unknown_kind"),
    ({"kind": "ambient_light", "level": "dim "}, "scene_fact_invalid"),
    ({"kind": "ambient_light", "level": "dark", "extra": 1}, "scene_fact_invalid"),
    ({"kind": "ambient_light", "level": "dark", "visibility": "party"}, "scene_fact_invalid"),
    ({"kind": "light_sources", "id": "torch1", "level": "bright"}, "scene_fact_invalid"),
    ({"kind": "light_sources", "id": "torch1", "level": "dark",
      "radius_ft": 20}, "scene_fact_invalid"),
    ({"kind": "discovery_dc", "dc": 101, "reason": "hidden"}, "scene_fact_invalid"),
    ({"kind": "discovery_dc", "dc": 10, "reason": " "}, "scene_fact_invalid"),
    ({"kind": "special_senses", "actor_id": "player:nobody", "code": "darkvision",
      "range_ft": 60}, "scene_fact_invalid"),
])
def test_malformed_scene_facts_are_refused(runtime, sheet, fact: dict, code: str) -> None:
    instance = _instance(sheet)
    resolved, events = _submit(runtime, instance, {
        "type": "scene.fact.set", "fact": fact,
    })

    assert resolved["ok"] is False
    assert resolved["code"] == code
    assert events == []
    assert "scenes" not in ruleset_runtime.state(instance)


def test_clear_handles_single_dict_and_whole_class(runtime, sheet) -> None:
    instance = _instance(sheet)
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "ambient_light", "level": "dark"},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "light_sources", "id": "torch-1", "radius_ft": 20,
                 "level": "bright"},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "light_sources", "id": "torch-2", "radius_ft": 20,
                 "level": "dim"},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "special_senses", "actor_id": "player:gm",
                 "code": "darkvision", "range_ft": 60},
    })

    _, events = _submit(runtime, instance, {
        "type": "scene.fact.clear", "fact_kind": "ambient_light", "reason": "daylight",
    })
    cleared = _events(events, "dnd2024.scene.fact_cleared")
    assert cleared == [{
        "type": "dnd2024.scene.fact_cleared", "scene_id": "current",
        "fact_kind": "ambient_light", "fact_id": "", "reason": "daylight",
    }]
    assert "ambient_light" not in _facts(instance)

    _submit(runtime, instance, {
        "type": "scene.fact.clear", "fact_kind": "light_sources", "fact_id": "torch-1",
    })
    assert set(_facts(instance)["light_sources"]) == {"torch-2"}

    _, events = _submit(runtime, instance, {
        "type": "scene.fact.clear", "fact_kind": "special_senses",
    })
    assert _events(events, "dnd2024.scene.fact_cleared")[0]["reason"] == "gm"
    assert "special_senses" not in _facts(instance)

    _submit(runtime, instance, {
        "type": "scene.fact.clear", "fact_kind": "light_sources",
    })
    facts = _facts(instance)
    assert "light_sources" not in facts
    assert ruleset_runtime.state(instance)["scenes"]["current"]["id"] == "current"


def test_timed_light_source_expires_with_the_world_clock(runtime, sheet) -> None:
    instance = _instance(sheet)
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "ambient_light", "level": "dark"},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "light_sources", "id": "torch-1", "radius_ft": 20,
                 "level": "bright", "expires_at_minute": 30},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "light_sources", "id": "torch-2", "radius_ft": 20,
                 "level": "dim", "expires_at_minute": 300},
    })
    instance.world_state["clock"] = clock_from_minutes(31)

    result = runtime.expire_world_clock(instance)

    assert result["ok"] is True and result["applied"] is True
    events = result["event_batches"][0]["events"]
    cleared = _events(events, "dnd2024.scene.fact_cleared")
    assert cleared == [{
        "type": "dnd2024.scene.fact_cleared", "scene_id": "current",
        "fact_kind": "light_sources", "fact_id": "torch-1", "reason": "expired",
    }]
    facts = _facts(instance)
    assert facts["ambient_light"]["level"] == "dark"
    assert set(facts["light_sources"]) == {"torch-2"}


def test_scenes_are_independent_and_writes_default_to_the_active_scene(
    runtime, sheet,
) -> None:
    instance = _instance(sheet)
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "ambient_light", "level": "dark"},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set", "scene_id": "cave_mouth", "label": "Dark cave",
        "fact": {"kind": "ambient_light", "level": "dim"},
    })

    scenes = ruleset_runtime.state(instance)["scenes"]
    assert set(scenes) == {"current", "cave_mouth"}
    assert scenes["current"]["facts"]["ambient_light"]["level"] == "dark"
    assert scenes["cave_mouth"]["facts"]["ambient_light"]["level"] == "dim"
    assert scenes["cave_mouth"]["label"] == "Dark cave"
    assert scenes["cave_mouth"]["active"] is True
    assert scenes["current"]["active"] is False

    view = runtime.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    assert view["scene_facts"]["scene_id"] == "cave_mouth"
    assert view["scene_facts"]["label"] == "Dark cave"

    # An omitted scene_id targets the active scene, not the "current" fallback.
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "discovery_dc", "dc": 15, "reason": "tripwire"},
    })
    scenes = ruleset_runtime.state(instance)["scenes"]
    assert scenes["cave_mouth"]["active"] is True
    assert scenes["current"]["active"] is False
    assert scenes["cave_mouth"]["facts"]["discovery_dc"]["dc"] == 15
    assert "discovery_dc" not in scenes["current"]["facts"]
    assert scenes["cave_mouth"]["label"] == "Dark cave"
    view = runtime.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    assert view["scene_facts"]["scene_id"] == "cave_mouth"
    assert view["scene_facts"]["facts"]["discovery_dc"]["dc"] == 15

    # Clearing without scene_id clears the active scene, leaving the other alone.
    _, events = _submit(runtime, instance, {
        "type": "scene.fact.clear", "fact_kind": "ambient_light",
    })
    assert _events(events, "dnd2024.scene.fact_cleared")[0]["scene_id"] == "cave_mouth"
    scenes = ruleset_runtime.state(instance)["scenes"]
    assert "ambient_light" not in scenes["cave_mouth"]["facts"]
    assert scenes["current"]["facts"]["ambient_light"]["level"] == "dark"


def test_gm_only_facts_are_hidden_from_non_gm_viewers(runtime, sheet) -> None:
    instance = _instance(sheet)
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "ambient_light", "level": "dark"},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "discovery_dc", "dc": 17, "reason": "secret door"},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "light_sources", "id": "public-torch", "radius_ft": 20,
                 "level": "bright"},
    })
    _submit(runtime, instance, {
        "type": "scene.fact.set",
        "fact": {"kind": "light_sources", "id": "gm-torch", "radius_ft": 20,
                 "level": "dim", "visibility": "gm"},
    })

    gm_view = runtime.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    assert set(gm_view["scene_facts"]["facts"]) == {
        "ambient_light", "discovery_dc", "light_sources",
    }
    assert set(gm_view["scene_facts"]["facts"]["light_sources"]) == {
        "public-torch", "gm-torch",
    }
    player_view = runtime.gameplay_view(instance, viewer_id="gm", viewer_is_gm=False)
    facts = player_view["scene_facts"]["facts"]
    assert "discovery_dc" not in facts
    assert set(facts["light_sources"]) == {"public-torch"}
    assert facts["ambient_light"]["level"] == "dark"


@pytest.mark.parametrize("body", [
    {"type": "scene.fact.set", "fact": {"kind": "ambient_light", "level": "dark"}},
    {"type": "scene.fact.clear", "fact_kind": "ambient_light"},
])
def test_scene_writes_are_refused_without_a_gm_identity(
    runtime, sheet, body: dict,
) -> None:
    instance = _instance(sheet)
    instance.gm_uid = ""
    resolved = runtime.resolve_intent(instance, {
        "intent_id": "no-gm", "expected_version": 0,
        "submitted_by": "", **body,
    }, None)
    assert resolved["ok"] is False
    assert resolved["code"] == "INVALID_INTENT"
    assert "only the GM" in resolved["error"]
    assert "scenes" not in ruleset_runtime.state(instance)


class _Rule:
    template = "dnd2024_srd"
    rule_id = "dnd2024_srd"


class _Description:
    def to_dict(self) -> dict:
        return {}


class _Registry:
    def __init__(self, runtime: Dnd2024Runtime) -> None:
        self._runtime = runtime

    def resolve(self, template: str) -> Dnd2024Runtime:
        return self._runtime

    def describe(self, template: str) -> _Description:
        return _Description()


def _gameplay_dependencies(runtime: Dnd2024Runtime, instance: GameInstance):
    async def save(_instance) -> None:
        return None

    return ruleset_gameplay.RulesetGameplayDependencies(
        get_instance=lambda _key: instance,
        parse_game_key=lambda game_key: ("test", game_key, "bot"),
        load_rule_for_game=lambda _instance: _Rule(),
        ruleset_registry=_Registry(runtime),
        resolve_adventure_binding=lambda *args, **kwargs: {},
        save_instance=save,
        apply_memory_delta=None,
    )


@pytest.mark.asyncio
async def test_submit_intent_strips_entropy_before_closed_scene_validation(
    runtime, sheet,
) -> None:
    instance = _instance(sheet)
    dependencies = _gameplay_dependencies(runtime, instance)
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    result = await ruleset_gameplay.submit_intent(
        dependencies, "|".join(instance.game_key), "gm", True,
        {
            "intent_id": "entropy-scene-fact",
            "type": "scene.fact.set",
            "expected_version": version,
            "fact": {"kind": "ambient_light", "level": "dark"},
            "entropy": "ab" * 16,
            "entropy_source": "gesture",
        },
    )
    assert result["ok"] is True, result
    assert _facts(instance)["ambient_light"]["level"] == "dark"
