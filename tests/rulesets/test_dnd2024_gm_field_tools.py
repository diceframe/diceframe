"""GM-ARB: Agent GM out-of-combat field tools (facts, adjudication replies, override)."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from typing import Any

import test_dnd2024_combat as combat_tests
import test_dnd2024_field_actions as field
import test_dnd2024_spell_adjudications as s1
from dnd2024_monk_common import SequenceRng
from src.engine.participant_view import resolve_viewer
from src.rulesets.dnd2024.field.facts_schema import FACT_KINDS
from src.rulesets.dnd2024.field.override import OVERRIDE_EVENT
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services.assistant_ruleset_tools import (
    SCENE_FACT_KINDS,
    RulesetToolDependencies,
    dnd2024_tools,
)

GAME_KEY = "test|dnd2024-field|bot"


def _runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _setup():
    runtime = _runtime()
    bundle = runtime.load_bundle("en")
    sheet = s1._wizard_sheet(runtime)
    instance = field._instance(
        sheet, uid="gm", others={"hero": deepcopy(sheet)},
    )
    engine = field.Dnd2024FieldEngine(bundle, field.EncounterAccess.sandbox())
    return engine, instance


def _tools(engine: Any, instance: Any, calls: list[dict[str, Any]]) -> dict[str, Any]:
    async def submit(game_key, uid, is_gm, intent):
        calls.append({"game_key": game_key, "uid": uid, "is_gm": is_gm, "intent": intent})
        effective = str(instance.gm_uid) if is_gm else uid
        resolved = engine.resolve_intent(
            instance, {**intent, "submitted_by": effective}, SequenceRng([]),
        )
        if not resolved.get("ok"):
            return resolved
        applied = engine.apply_batch(instance, resolved["event_batch"])
        assert applied["applied"] is True
        return {"ok": True, "events": resolved["event_batch"]["events"]}

    deps = RulesetToolDependencies(
        get_game=lambda _key: instance,
        viewer_for=lambda inst, owner: resolve_viewer(
            inst, user_id=owner, owner_authenticated=True, player_preview=False),
        submit_ruleset_intent=submit,
    )
    return {tool.name: tool for tool in dnd2024_tools(deps, "core:dnd2024")}


def _call(tools: dict[str, Any], name: str, owner: str = "gm", **args: Any):
    return asyncio.run(tools[name].handler({
        "game_key": GAME_KEY, "run_id": args.pop("run_id"),
        **args,
    }, owner))


def _start_combat(engine: Any, instance: Any) -> None:
    intent = {
        "intent_id": "start-tools", "type": "combat.start",
        "expected_version": field._version(instance),
        "submitted_by": "gm", "enemies": [combat_tests._goblin()],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied


def test_scene_fact_kinds_mirror_the_ruleset() -> None:
    assert set(SCENE_FACT_KINDS) == set(FACT_KINDS)


def test_set_and_clear_scene_fact_land_in_the_active_scene() -> None:
    engine, instance = _setup()
    calls: list[dict[str, Any]] = []
    tools = _tools(engine, instance, calls)
    assert {"set_scene_fact", "clear_scene_fact", "resolve_spell_adjudication", "override_spell_cast"} <= set(tools)

    result = _call(
        tools, "set_scene_fact", run_id=instance.run_id,
        fact={"kind": "ambient_light", "level": "dark"},
    )
    assert result["ok"] is True, result
    assert calls[-1]["intent"]["type"] == "scene.fact.set"
    assert calls[-1]["is_gm"] is True
    assert calls[-1]["intent"]["fact"] == {"kind": "ambient_light", "level": "dark"}
    assert calls[-1]["intent"]["expected_version"] == 0
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert facts["ambient_light"]["level"] == "dark"

    light = _call(
        tools, "set_scene_fact", run_id=instance.run_id,
        fact={
            "kind": "light_sources", "id": "torch-1", "label": "Torch",
            "radius_ft": 20, "level": "bright",
        },
    )
    assert light["ok"] is True, light
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert facts["light_sources"]["torch-1"]["radius_ft"] == 20

    cleared = _call(
        tools, "clear_scene_fact", run_id=instance.run_id,
        fact_kind="light_sources", fact_id="torch-1",
    )
    assert cleared["ok"] is True, cleared
    assert calls[-1]["intent"]["type"] == "scene.fact.clear"
    assert calls[-1]["intent"]["fact_kind"] == "light_sources"
    assert calls[-1]["intent"]["fact_id"] == "torch-1"
    facts = field._state(instance)["scenes"]["current"]["facts"]
    assert "light_sources" not in facts
    assert facts["ambient_light"]["level"] == "dark"


def test_scene_fact_tools_refuse_non_gm_combat_and_unknown_kinds() -> None:
    engine, instance = _setup()
    calls: list[dict[str, Any]] = []
    tools = _tools(engine, instance, calls)

    forbidden = _call(
        tools, "set_scene_fact", owner="hero", run_id=instance.run_id,
        fact={"kind": "ambient_light", "level": "dim"},
    )
    assert forbidden["ok"] is False
    assert forbidden["error_code"] == "FORBIDDEN"
    assert calls == []

    unknown = _call(
        tools, "set_scene_fact", run_id=instance.run_id,
        fact={"kind": "weather", "level": "rain"},
    )
    assert unknown["ok"] is False
    assert unknown["error_code"] == "unknown_fact_kind"
    assert set(unknown["fact_kinds"]) == set(SCENE_FACT_KINDS)
    assert calls == []

    bad_clear = _call(
        tools, "clear_scene_fact", run_id=instance.run_id, fact_kind="weather",
    )
    assert bad_clear["ok"] is False
    assert bad_clear["error_code"] == "unknown_fact_kind"
    assert calls == []

    _start_combat(engine, instance)
    active = _call(
        tools, "set_scene_fact", run_id=instance.run_id,
        fact={"kind": "ambient_light", "level": "dim"},
    )
    assert active["ok"] is False
    assert active["error_code"] == "combat_active"
    active_clear = _call(
        tools, "clear_scene_fact", run_id=instance.run_id, fact_kind="ambient_light",
    )
    assert active_clear["ok"] is False
    assert active_clear["error_code"] == "combat_active"
    assert calls == []


def _pending_adjudication(engine: Any, instance: Any) -> str:
    cast = field._resolve(engine, instance, {
        "intent_id": "pending-identify", "type": "cast_spell",
        "expected_version": field._version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:identify", "slot_level": 1,
        "declarations": [{"kind": "object", "label": "locket"}],
    })
    assert cast["ok"] is True, cast
    field._apply(engine, instance, cast)
    records = field._state(instance)["adjudications"]
    return next(
        key for key, record in records.items() if record["status"] == "pending"
    )


def test_resolve_spell_adjudication_tool_answers_and_lists_pending() -> None:
    engine, instance = _setup()
    calls: list[dict[str, Any]] = []
    tools = _tools(engine, instance, calls)
    adjudication_id = _pending_adjudication(engine, instance)

    missing = _call(
        tools, "resolve_spell_adjudication", run_id=instance.run_id,
        adjudication_id="sa_missing",
    )
    assert missing["ok"] is False
    assert missing["error_code"] == "adjudication_missing"
    assert [row["adjudication_id"] for row in missing["pending"]] == [adjudication_id]

    forbidden = _call(
        tools, "resolve_spell_adjudication", owner="hero", run_id=instance.run_id,
        adjudication_id=adjudication_id, text="A locket.",
    )
    assert forbidden["ok"] is False
    assert forbidden["error_code"] == "FORBIDDEN"

    answered = _call(
        tools, "resolve_spell_adjudication", run_id=instance.run_id,
        adjudication_id=adjudication_id, text="A silver locket.",
    )
    assert answered["ok"] is True, answered
    assert calls[-1]["intent"]["type"] == "spell.adjudication.resolve"
    assert calls[-1]["intent"]["adjudication_id"] == adjudication_id
    assert calls[-1]["intent"]["text"] == "A silver locket."
    record = field._state(instance)["adjudications"][adjudication_id]
    assert record["status"] == "resolved"
    assert record["text"] == "A silver locket."

    again = _call(
        tools, "resolve_spell_adjudication", run_id=instance.run_id,
        adjudication_id=adjudication_id, text="Again.",
    )
    assert again["ok"] is False
    assert again["error_code"] == "adjudication_not_pending"
    assert again["pending"] == []


def test_resolve_spell_adjudication_tool_works_during_combat() -> None:
    engine, instance = _setup()
    calls: list[dict[str, Any]] = []
    tools = _tools(engine, instance, calls)
    adjudication_id = _pending_adjudication(engine, instance)
    _start_combat(engine, instance)
    answered = _call(
        tools, "resolve_spell_adjudication", run_id=instance.run_id,
        adjudication_id=adjudication_id, text="A locket in the dark.",
    )
    assert answered["ok"] is True, answered
    assert field._state(instance)["adjudications"][adjudication_id]["status"] == "resolved"


def test_override_spell_cast_tool_submits_and_guards() -> None:
    engine, instance = _setup()
    calls: list[dict[str, Any]] = []
    tools = _tools(engine, instance, calls)

    forbidden = _call(
        tools, "override_spell_cast", owner="hero", run_id=instance.run_id,
        actor_id="player:hero", spell_ref="spell:zone_of_truth",
        slot_level=2, reason="not gm",
    )
    assert forbidden["ok"] is False
    assert forbidden["error_code"] == "FORBIDDEN"
    assert calls == []

    unknown = _call(
        tools, "override_spell_cast", run_id=instance.run_id,
        actor_id="player:nobody", spell_ref="spell:zone_of_truth",
        slot_level=2, reason="table ruling",
    )
    assert unknown["ok"] is False
    assert unknown["error_code"] == "unknown_actor"
    assert {row["actor_id"] for row in unknown["actors"]} == {"player:gm", "player:hero"}
    assert calls == []

    before = int(field._canonical(instance)["spellcasting"]["class"]["slots_current"]["2"])
    ok = _call(
        tools, "override_spell_cast", run_id=instance.run_id,
        actor_id="player:gm", spell_ref="spell:zone_of_truth",
        slot_level=2, reason="table ruling",
    )
    assert ok["ok"] is True, ok
    assert calls[-1]["intent"] == {
        "type": "cast_spell", "intent_id": calls[-1]["intent"]["intent_id"],
        "expected_version": calls[-1]["intent"]["expected_version"],
        "actor_id": "player:gm", "spell_ref": "spell:zone_of_truth",
        "gm_override": True, "reason": "table ruling", "slot_level": 2,
    }
    assert any(event["type"] == OVERRIDE_EVENT for event in ok["events"])
    after = int(field._canonical(instance)["spellcasting"]["class"]["slots_current"]["2"])
    assert after == before - 1

    combat_engine, combat_instance = _setup()
    calls.clear()
    combat_tools = _tools(combat_engine, combat_instance, calls)
    _start_combat(combat_engine, combat_instance)
    active = _call(
        combat_tools, "override_spell_cast", run_id=combat_instance.run_id,
        actor_id="player:gm", spell_ref="spell:zone_of_truth",
        slot_level=2, reason="table ruling",
    )
    assert active["ok"] is False
    assert active["error_code"] == "combat_active"
    assert calls == []


def test_scene_fact_tools_default_to_the_active_scene() -> None:
    engine, instance = _setup()
    calls: list[dict[str, Any]] = []
    tools = _tools(engine, instance, calls)

    first = _call(
        tools, "set_scene_fact", run_id=instance.run_id, scene_id="crypt_hall",
        fact={"kind": "ambient_light", "level": "dim"},
    )
    assert first["ok"] is True, first
    scenes = field._state(instance)["scenes"]
    assert set(scenes) == {"crypt_hall"}
    assert scenes["crypt_hall"]["active"] is True

    # Omitting scene_id lets the ruleset resolve the active scene; it must
    # not fall back to the "current" scene id.
    second = _call(
        tools, "set_scene_fact", run_id=instance.run_id,
        fact={"kind": "discovery_dc", "dc": 15, "reason": "glyph"},
    )
    assert second["ok"] is True, second
    assert "scene_id" not in calls[-1]["intent"]
    scenes = field._state(instance)["scenes"]
    assert set(scenes) == {"crypt_hall"}
    assert scenes["crypt_hall"]["facts"]["discovery_dc"]["dc"] == 15

    cleared = _call(
        tools, "clear_scene_fact", run_id=instance.run_id, fact_kind="ambient_light",
    )
    assert cleared["ok"] is True, cleared
    assert "scene_id" not in calls[-1]["intent"]
    scenes = field._state(instance)["scenes"]
    assert "ambient_light" not in scenes["crypt_hall"]["facts"]
    assert scenes["crypt_hall"]["facts"]["discovery_dc"]["dc"] == 15
