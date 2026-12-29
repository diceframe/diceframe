"""S0-MM17: an attached creature latches onto a host (Stirge Proboscis).

The SRD fixes exactly what "attached" means for the stirge: the hit attaches it,
the attached creature cannot use the attack that attached it, the host takes
2d4 Necrotic at the start of each of the stirge's turns, the stirge can detach
itself by spending 5 feet of movement on its own turn, and the host (or a
creature within 5 feet of it) can detach it as an action.  These tests drive
every clause through the real engine.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.events import stable_batch_id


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
        game_key=("test", "dnd2024-attachments", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _attach_rider() -> dict:
    return {
        "kind": "attach",
        "tick": [{"dice": "2d4", "type": "necrotic"}],
        "tick_at": "attacker_turn_start",
        "detach_movement_ft": 5,
        "detach_action": True,
    }


def _stirge() -> dict:
    return {
        "id": "stirge-1", "name": "Stirge", "hp": 5, "armor_class": 13,
        "speed": 10, "position": 5, "initiative_modifier": 10, "size": "small",
        "abilities": {"str": 4, "dex": 16, "con": 11, "int": 2, "wis": 8, "cha": 6},
        "saving_throws": {},
        "attacks": [{
            "id": "proboscis-0", "name": "Proboscis", "attack_bonus": 30,
            "damage": [{"dice": "1d6+3", "type": "piercing"}],
            "range": 5, "long_range": 5,
            "riders": [_attach_rider()],
        }],
        "actions": [],
    }


def _events(engine, instance, intent: dict, rng: SequenceRng | list[int]) -> list[dict]:
    if isinstance(rng, list):
        rng = SequenceRng(list(rng))
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _start(engine, instance) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_stirge()],
    }, [1, 20])


def _end_turn(engine, instance, actor_id: str, rolls: list[int] | None = None) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": f"end-{actor_id}-{ruleset_runtime.state(instance)['version']}",
        "type": "end_turn",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": actor_id,
    }, SequenceRng(list(rolls or [])))


def _attack(engine, instance, rolls: list[int] | None = None) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": f"bite-{ruleset_runtime.state(instance)['version']}",
        "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:stirge-1",
        "target_id": "player:gm", "attack_id": "proboscis-0",
    }, rolls or [15, 1])


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _attachments(instance) -> dict:
    return _combat(instance).get("attachments") or {}


def _player_hp(instance) -> int:
    return int(instance.players["gm"]["character_sheet"]["ruleset_character"]["resources"]["hp"])


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def test_a_hit_attaches_the_stirge_and_records_the_relationship() -> None:
    engine, instance = _instance()
    _start(engine, instance)

    events = _attack(engine, instance)

    attached = _of_type(events, "dnd2024.attached")
    assert attached == [{
        "type": "dnd2024.attached",
        "actor_id": "enemy:stirge-1",
        "target_id": "player:gm",
        "tick": [{"dice": "2d4", "type": "necrotic"}],
        "tick_at": "attacker_turn_start",
        "detach_movement_ft": 5,
        "detach_action": True,
    }]
    assert _attachments(instance) == {
        "enemy:stirge-1": {
            "target_id": "player:gm",
            "tick": [{"dice": "2d4", "type": "necrotic"}],
            "tick_at": "attacker_turn_start",
            "detach_movement_ft": 5,
            "detach_action": True,
        },
    }


def test_an_attached_creature_cannot_use_the_attack_that_attached_it() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _attack(engine, instance)
    _end_turn(engine, instance, "enemy:stirge-1")
    _end_turn(engine, instance, "player:gm", rolls=[1, 1])

    resolved = engine.resolve_intent(instance, {
        "intent_id": "bite-again",
        "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:stirge-1",
        "target_id": "player:gm", "attack_id": "proboscis-0",
    }, SequenceRng([]))

    assert resolved["ok"] is False
    assert "attached creature cannot use the attack" in resolved["error"]


def test_an_automatic_attached_monster_does_not_retry_its_blocked_attack() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _attack(engine, instance)
    _end_turn(engine, instance, "enemy:stirge-1")
    _end_turn(engine, instance, "player:gm", rolls=[1, 1])

    intent = engine.next_automatic_intent(instance)
    assert intent is not None
    assert intent["type"] not in {"attack", "move"}
    assert engine.validate_intent(instance, intent)["ok"] is True


def test_attachment_ticks_necrotic_damage_at_the_stirge_turn_start() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _attack(engine, instance, rolls=[15, 1])
    hp_after_hit = _player_hp(instance)

    _end_turn(engine, instance, "enemy:stirge-1")
    events = _end_turn(engine, instance, "player:gm", rolls=[2, 3, 99])

    tick = [
        event for event in _of_type(events, "resource.changed")
        if event.get("target_id") == "player:gm" and event.get("source_actor_id") == "enemy:stirge-1"
    ]
    assert len(tick) == 1
    assert tick[0]["damage_type"] == "necrotic"
    assert tick[0]["amount"] == 5
    assert tick[0]["rolls"] == [2, 3]
    assert _player_hp(instance) == hp_after_hit - 5


def test_the_attached_creature_detaches_itself_with_five_feet_of_movement() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _attack(engine, instance, rolls=[15, 1])
    _end_turn(engine, instance, "enemy:stirge-1")
    _end_turn(engine, instance, "player:gm", rolls=[1, 1])

    events = _events(engine, instance, {
        "intent_id": "detach-self", "type": "detach",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:stirge-1",
        "target_id": "enemy:stirge-1",
    }, SequenceRng([]))

    moved = _of_type(events, "dnd2024.position.changed")
    assert moved and moved[0]["movement_cost"] == 5 and moved[0]["reason"] == "detach"
    assert _of_type(events, "dnd2024.detached") == [{
        "type": "dnd2024.detached", "actor_id": "enemy:stirge-1",
        "target_id": "player:gm", "reason": "movement",
    }]
    assert _attachments(instance) == {}
    assert int(_combat(instance)["economy"]["movement"]) == 5

    # Once detached, the next stirge turn pays no tick and the attack works again.
    hp = _player_hp(instance)
    _end_turn(engine, instance, "enemy:stirge-1")
    _end_turn(engine, instance, "player:gm", rolls=[1, 1])
    assert _player_hp(instance) == hp
    reattach = _attack(engine, instance, rolls=[15, 1])
    assert _of_type(reattach, "dnd2024.attached")


def test_the_host_can_detach_an_attached_creature_as_an_action() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _attack(engine, instance, rolls=[15, 1])
    _end_turn(engine, instance, "enemy:stirge-1")

    actions = engine.available_intents(instance, "gm")
    detach_rows = [row for row in actions if row.get("type") == "detach"]
    assert detach_rows and detach_rows[0]["target_id"] == "enemy:stirge-1"
    assert detach_rows[0]["cost"] == "action"
    assert detach_rows[0]["available"] is True

    events = _events(engine, instance, {
        "intent_id": "detach-host", "type": "detach",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:stirge-1",
    }, SequenceRng([]))

    assert _of_type(events, "dnd2024.action.spent") == [{
        "type": "dnd2024.action.spent", "actor_id": "player:gm",
        "resource": "action", "amount": 1,
    }]
    assert _of_type(events, "dnd2024.detached") == [{
        "type": "dnd2024.detached", "actor_id": "enemy:stirge-1",
        "target_id": "player:gm", "reason": "action", "detached_by": "player:gm",
    }]
    assert _attachments(instance) == {}


def test_attachment_ends_when_the_attached_creature_is_defeated() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _attack(engine, instance, rolls=[15, 1])
    assert "enemy:stirge-1" in _attachments(instance)

    version = int(ruleset_runtime.state(instance)["version"])
    intent = {
        "intent_id": "raw-kill", "type": "combat.message",
        "expected_version": version,
    }
    applied = engine.apply_batch(instance, {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": [{
            "type": "resource.changed", "resource": "hp", "target_id": "enemy:stirge-1",
            "delta": -10, "amount": 10, "damage_type": "piercing",
            "critical": False, "rolls": [10], "source_actor_id": "player:gm",
        }],
    })

    assert applied["applied"] is True, applied
    assert _attachments(instance) == {}
