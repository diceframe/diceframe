"""Compound rider states: Grappled carries its dependent conditions.

SRD stat blocks commonly say "it has the Grappled condition (escape DC N), and it
has the Restrained condition until the grapple ends."  The second condition is
not independent: it must vanish with the grapple (escape success, grappler loses
it, combat ends), and it must never land if the grapple itself was blocked by
immunity.  These tests pin both entry points (attack rider and save_action) and
the lifecycle.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.legendary_displacement import displacement_event
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-grapple-riders", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _enemy(*, attacks: list[dict] | None = None, actions: list[dict] | None = None) -> dict:
    return {
        "id": "croc-1", "name": "Crocodile", "hp": 22, "armor_class": 12,
        "speed": 20, "position": 5, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 3, "wis": 12, "cha": 6},
        "saving_throws": {},
        "attacks": attacks or [],
        "actions": actions or [],
    }


def _grapple_attack() -> dict:
    return {
        "id": "bite-0", "name": "Bite", "attack_bonus": 30,
        "damage": [{"dice": "1d6+2", "type": "piercing"}],
        "range": 5, "long_range": 5,
        "riders": [
            {"kind": "grapple", "escape_dc": 12, "max_target_size": "medium"},
            {
                "kind": "condition", "condition": "restrained",
                "duration": "until_grapple_ends", "max_target_size": "medium",
            },
        ],
    }


def _events(engine, instance, intent: dict, rng: SequenceRng | list[int]) -> list[dict]:
    if isinstance(rng, list):
        rng = SequenceRng(list(rng))
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _start(engine, instance, enemy: dict) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, [1, 20])


def _end_turn(engine, instance, actor_id: str, rolls: list[int] | None = None) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": f"end-{actor_id}-{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": actor_id,
    }, SequenceRng(list(rolls or [])))


def _escape(engine, instance, *, resolve: bool) -> list[dict]:
    """Let the player (whose turn it is) try to escape the grapple."""

    intent = {
        "intent_id": "escape-1", "type": "escape",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "condition": "grappled", "check": "str",
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([18 if resolve else 2]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _conditions(instance) -> dict:
    sheet = instance.players["gm"]["character_sheet"]["ruleset_character"]
    return sheet.get("conditions") or {}


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _bite(engine, instance) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": "bite", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:croc-1",
        "target_id": "player:gm", "attack_id": "bite-0",
    }, [15, 4])


# 1. attack rider path -------------------------------------------------------


def test_attack_grapple_rider_applies_linked_restrained() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))

    events = _bite(engine, instance)

    applied = _of_type(events, "condition.applied")
    assert [row["condition"] for row in applied] == ["grappled", "restrained"]
    assert applied[0]["duration"] == "combat"
    assert applied[1]["duration"] == "until_grapple_ends"
    assert applied[1]["source_actor_id"] == "enemy:croc-1"
    assert set(_conditions(instance)) == {"grappled", "restrained"}


def test_escaping_the_grapple_also_removes_the_linked_restrained() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)
    _end_turn(engine, instance, "enemy:croc-1")

    events = _escape(engine, instance, resolve=True)

    removed = [
        row["condition"] for row in _of_type(events, "condition.removed")
        if row.get("target_id") == "player:gm"
    ]
    assert removed == ["grappled", "restrained"]
    assert not ({"grappled", "restrained"} & set(_conditions(instance)))


def test_failed_escape_keeps_the_linked_state() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)
    _end_turn(engine, instance, "enemy:croc-1")

    events = _escape(engine, instance, resolve=False)

    assert not _of_type(events, "condition.removed")
    assert {"grappled", "restrained"} <= set(_conditions(instance))


def test_linked_state_is_not_expired_by_turn_ends() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)

    _end_turn(engine, instance, "enemy:croc-1")
    _end_turn(engine, instance, "player:gm")
    _end_turn(engine, instance, "enemy:croc-1")

    assert {"grappled", "restrained"} <= set(_conditions(instance))
    assert _conditions(instance)["restrained"]["duration"] == "until_grapple_ends"


def test_combat_end_clears_linked_until_grapple_ends() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)

    _events(engine, instance, {
        "intent_id": "end-combat", "type": "combat.end",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
    }, SequenceRng([]))

    assert not ({"grappled", "restrained"} & set(_conditions(instance)))


def test_reducer_cascade_cleans_linked_when_only_the_grapple_removal_arrives() -> None:
    """旧事件流里只有 ``condition.removed(grappled)`` 时也不能留下无主 Restrained。"""

    from src.rulesets.events import stable_batch_id

    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)
    version = int(ruleset_runtime.state(instance)["version"])
    intent = {
        "intent_id": "raw-grapple-remove", "type": "combat.message",
        "expected_version": version,
    }
    applied = engine.apply_batch(instance, {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": [{
            "type": "condition.removed", "target_id": "player:gm",
            "condition": "grappled",
        }],
    })

    assert applied["applied"] is True, applied
    assert not ({"grappled", "restrained"} & set(_conditions(instance)))


# 2. save_action path (three outcome rows) -----------------------------------


def _constrict_action() -> dict:
    return {
        "id": "save-0", "name": "Constrict", "kind": "save_action",
        "ability": "str", "dc": 11,
        "on_fail": [
            {"damage": [{"dice": "1d6+5", "type": "bludgeoning"}]},
            {"condition": "grappled", "escape_dc": 13, "max_target_size": "medium"},
            {"condition": "restrained", "duration": "until_grapple_ends"},
        ],
    }


def test_save_action_three_outcomes_apply_and_escape_removes_both() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(actions=[_constrict_action()]))

    events = _events(engine, instance, {
        "intent_id": "constrict", "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:croc-1",
        "target_id": "player:gm", "action_id": "save-0",
    }, [1])

    applied = [
        row for row in _of_type(events, "condition.applied")
        if row.get("target_id") == "player:gm"
    ]
    assert [row["condition"] for row in applied] == ["grappled", "restrained"]
    assert applied[1]["duration"] == "until_grapple_ends"
    assert {"grappled", "restrained"} <= set(_conditions(instance))

    _end_turn(engine, instance, "enemy:croc-1")
    escaped = _escape(engine, instance, resolve=True)
    removed = [
        row["condition"] for row in _of_type(escaped, "condition.removed")
        if row.get("target_id") == "player:gm"
    ]
    assert removed == ["grappled", "restrained"]
    assert not ({"grappled", "restrained"} & set(_conditions(instance)))


def test_four_save_action_outcomes_are_refused() -> None:
    engine, instance = _instance()
    action = _constrict_action()
    action["on_fail"].append({"condition": "prone", "duration": "until_stand"})

    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-bad", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_enemy(actions=[action])],
    }, SequenceRng([1, 20]))

    assert resolved["ok"] is False
    assert "1 to 3 outcomes" in resolved["error"]


# 3. immunity gate -----------------------------------------------------------


def test_blocked_grapple_suppresses_the_linked_condition() -> None:
    """If the grapple is immune, "while grappled" never starts at all."""

    engine, instance = _instance()
    events = engine._statblock_immunity_events(
        {"enemies": {"ghost": {"condition_immunities": ["grappled"]}}},
        [
            {"type": "condition.applied", "target_id": "enemy:ghost",
             "condition": "grappled", "duration": "combat",
             "source_actor_id": "player:gm"},
            {"type": "condition.applied", "target_id": "enemy:ghost",
             "condition": "restrained", "duration": "until_grapple_ends",
             "source_actor_id": "player:gm"},
        ],
    )

    assert [row["type"] for row in events] == ["condition.blocked"]
    assert events[0]["condition"] == "grappled"


# 4. Review fixes: source switching, remaining release paths, guards -------


def _inject(engine, instance, events: list[dict]) -> dict:
    from src.rulesets.events import stable_batch_id

    version = int(ruleset_runtime.state(instance)["version"])
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version, "submitted_by": "gm",
    }
    applied = engine.apply_batch(instance, {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": events,
    })
    assert applied["applied"] is True, applied
    return applied


def _inject_ledger_grapple(engine, instance) -> None:
    _inject(engine, instance, [
        {
            "type": "condition.applied", "target_id": "player:gm",
            "condition": "grappled", "duration": "combat",
            "escape_dc": 12, "source_actor_id": "enemy:croc-1",
        },
        {
            "type": "condition.applied", "target_id": "player:gm",
            "condition": "restrained", "duration": "until_grapple_ends",
            "source_actor_id": "enemy:croc-1",
        },
        {
            "type": "dnd2024.grapple.started", "target_id": "player:gm",
            "by": "enemy:croc-1", "dc": 12,
        },
    ])


def test_a_second_grappler_replacing_the_source_drops_the_old_linked_state() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)
    assert {"grappled", "restrained"} <= set(_conditions(instance))

    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "grappled", "duration": "combat",
        "escape_dc": 13, "source_actor_id": "enemy:ogre-1",
    }])

    conditions = _conditions(instance)
    assert conditions["grappled"]["source_actor_id"] == "enemy:ogre-1"
    assert "restrained" not in conditions


def test_losing_the_grapple_clears_linked_state_even_when_sources_differ() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _inject(engine, instance, [
        {
            "type": "condition.applied", "target_id": "player:gm",
            "condition": "grappled", "duration": "combat",
            "escape_dc": 12, "source_actor_id": "enemy:croc-1",
        },
        {
            "type": "condition.applied", "target_id": "player:gm",
            "condition": "restrained", "duration": "until_grapple_ends",
            "source_actor_id": "enemy:other-1",
        },
    ])

    _inject(engine, instance, [{
        "type": "condition.removed", "target_id": "player:gm",
        "condition": "grappled",
    }])

    assert "grappled" not in _conditions(instance)
    assert "restrained" not in _conditions(instance)


def test_walking_out_of_reach_releases_the_grapple_and_linked_state() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _inject_ledger_grapple(engine, instance)
    events = _events(engine, instance, {
        "intent_id": "move-away", "type": "move",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": "gm", "actor_id": "enemy:croc-1", "distance": -20,
    }, [])
    window = next(row for row in events if row.get("kind") == "opportunity_attack")
    assert {"grappled", "restrained"} <= set(_conditions(instance))
    _events(engine, instance, {
        "intent_id": "decline-reaction", "type": "decision.resolve",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": "gm", "decision_id": window["decision_id"], "option": "decline",
    }, [])
    assert not {"grappled", "restrained"}.intersection(_conditions(instance))


def test_a_legendary_move_out_of_reach_releases_the_linked_state() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _inject_ledger_grapple(engine, instance)
    applied = _inject(engine, instance, [displacement_event(
        "enemy:croc-1", {"kind": "move", "grid": False, "distance": 10},
    )])
    removed = [
        row["condition"] for row in applied["event_batch"]["events"]
        if row["type"] == "condition.removed" and row["target_id"] == "player:gm"
    ]
    assert removed == ["grappled", "restrained"]


def test_an_incapacitated_grappler_releases_the_linked_state() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _inject_ledger_grapple(engine, instance)

    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:croc-1",
        "condition": "incapacitated", "duration": "combat",
    }])

    assert "grappled" not in _conditions(instance)
    assert "restrained" not in _conditions(instance)


def test_auto_escape_movement_also_removes_the_linked_state() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _end_turn(engine, instance, "enemy:croc-1")
    _inject_ledger_grapple(engine, instance)
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "player:gm",
        "condition": "freedom_of_movement", "duration": "combat",
    }])
    assert {"grappled", "restrained"} <= set(_conditions(instance))

    events = _escape(engine, instance, resolve=True)

    removed = [
        (row["condition"], row.get("reason"))
        for row in _of_type(events, "condition.removed")
        if row.get("target_id") == "player:gm"
    ]
    assert removed == [("grappled", "auto_escape"), ("restrained", None)]
    assert "grappled" not in _conditions(instance)
    assert "restrained" not in _conditions(instance)


def test_feature_immunity_to_grapple_suppresses_its_linked_condition(monkeypatch) -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    combat = ruleset_runtime.state(instance)["combat"]

    def blocker(self, instance, combat, target, condition):
        if condition == "grappled":
            return {"feature_id": "test_ward", "source_actor_id": "player:gm"}
        return None

    monkeypatch.setattr(type(engine), "_condition_immunity_blocker", blocker)
    events = engine._feature_immunity_events(instance, combat, [
        {
            "type": "condition.applied", "target_id": "player:gm",
            "condition": "grappled", "duration": "combat",
            "source_actor_id": "enemy:croc-1",
        },
        {
            "type": "condition.applied", "target_id": "player:gm",
            "condition": "restrained", "duration": "until_grapple_ends",
            "source_actor_id": "enemy:croc-1",
        },
    ])

    assert [row["type"] for row in events] == ["condition.blocked"]
    assert events[0]["condition"] == "grappled"
    assert events[0]["blocked_by"] == "test_ward"


def test_until_grapple_ends_cannot_be_tied_to_a_grappled_or_push_row() -> None:
    engine, instance = _instance()
    for row in (
        {"condition": "grappled", "duration": "until_grapple_ends"},
        {"push": 10, "condition": "restrained", "duration": "until_grapple_ends"},
    ):
        action = _constrict_action()
        action["on_fail"][2] = row
        resolved = engine.resolve_intent(instance, {
            "intent_id": "start-bad", "type": "combat.start",
            "expected_version": 0, "submitted_by": "gm",
            "enemies": [_enemy(actions=[action])],
        }, SequenceRng([1, 20]))
        assert resolved["ok"] is False
        assert "until_grapple_ends" in resolved["error"]


def test_a_linked_condition_without_an_anchor_is_blocked_at_landing() -> None:
    engine, instance = _instance()
    attack = {
        "id": "bite-0", "name": "Bite", "attack_bonus": 30,
        "damage": [{"dice": "1d6+2", "type": "piercing"}],
        "range": 5, "long_range": 5,
        "riders": [{
            "kind": "condition", "condition": "restrained",
            "duration": "until_grapple_ends",
        }],
    }
    _start(engine, instance, _enemy(attacks=[attack]))

    resolved = engine.resolve_intent(instance, {
        "intent_id": "bite", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:croc-1",
        "target_id": "player:gm", "attack_id": "bite-0",
    }, SequenceRng([15, 4]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])

    events = applied["event_batch"]["events"]
    blocked = [
        row for row in events
        if row.get("type") == "condition.blocked"
        and row.get("reason") == "no_grapple_anchor"
    ]
    assert blocked == [{
        "type": "condition.blocked", "target_id": "player:gm",
        "condition": "restrained", "reason": "no_grapple_anchor",
        "source_actor_id": "enemy:croc-1",
    }]
    assert "restrained" not in _conditions(instance)
