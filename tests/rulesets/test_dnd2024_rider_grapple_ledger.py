"""S0-MM18 (GAP-122): rider grapples write the grapple ledger.

A monster's attack rider (Crocodile Bite, Giant Octopus Tentacles) and a
save-action Constrict apply ``grappled`` the same way an unarmed strike does,
so they must open the same relationship record in ``combat["grapples"]``.
Without it the release cascades -- walking out of reach, the grappler going
down, being separated by forced movement -- only worked for player grapples;
a dead crocodile kept holding the player and the linked Restrained stayed
until combat ended.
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
        game_key=("test", "dnd2024-rider-grapple-ledger", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _enemy(
    *, attacks: list[dict] | None = None, actions: list[dict] | None = None,
    position: int = 5,
) -> dict:
    return {
        "id": "croc-1", "name": "Crocodile", "hp": 22, "armor_class": 12,
        "speed": 20, "position": position, "initiative_modifier": 10, "size": "medium",
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 3, "wis": 12, "cha": 6},
        "saving_throws": {},
        "attacks": attacks or [],
        "actions": actions or [],
    }


def _grapple_attack(*, range_ft: int = 5, max_size: str = "medium") -> dict:
    return {
        "id": "bite-0", "name": "Bite", "attack_bonus": 30,
        "damage": [{"dice": "1d6+2", "type": "piercing"}],
        "range": range_ft, "long_range": range_ft,
        "riders": [
            {"kind": "grapple", "escape_dc": 12, "max_target_size": max_size},
            {
                "kind": "condition", "condition": "restrained",
                "duration": "until_grapple_ends", "max_target_size": max_size,
            },
        ],
    }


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


def _bite(engine, instance) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": f"bite-{ruleset_runtime.state(instance)['version']}",
        "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:croc-1",
        "target_id": "player:gm", "attack_id": "bite-0",
    }, [15, 4])


def _escape(engine, instance) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": "escape-1", "type": "escape",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "condition": "grappled", "check": "str",
    }, SequenceRng([18]))


def _inject(engine, instance, events: list[dict]) -> dict:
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


def _conditions(instance) -> dict:
    sheet = instance.players["gm"]["character_sheet"]["ruleset_character"]
    return sheet.get("conditions") or {}


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _ledger(instance) -> dict:
    return _combat(instance).get("grapples") or {}


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


# 1. the ledger opens on rider and save-action grapples ----------------------


def test_a_rider_grapple_opens_the_ledger_with_escape_dc_and_reach() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))

    events = _bite(engine, instance)

    assert _of_type(events, "dnd2024.grapple.started") == [{
        "type": "dnd2024.grapple.started", "target_id": "player:gm",
        "by": "enemy:croc-1", "dc": 12, "range_ft": 5,
    }]
    assert _ledger(instance)["player:gm"]["by"] == "enemy:croc-1"
    assert _ledger(instance)["player:gm"]["dc"] == 12
    assert _ledger(instance)["player:gm"]["range_ft"] == 5


def test_a_save_action_grapple_opens_the_ledger_with_its_escape_dc() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(actions=[_constrict_action()]))

    events = _events(engine, instance, {
        "intent_id": "constrict", "type": "save_action",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:croc-1",
        "target_id": "player:gm", "action_id": "save-0",
    }, [1])

    started = _of_type(events, "dnd2024.grapple.started")
    assert started == [{
        "type": "dnd2024.grapple.started", "target_id": "player:gm",
        "by": "enemy:croc-1", "dc": 13, "range_ft": 5,
    }]
    assert _ledger(instance)["player:gm"]["dc"] == 13


def test_escaping_a_rider_grapple_clears_the_ledger() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)
    _end_turn(engine, instance, "enemy:croc-1")

    _escape(engine, instance)

    assert "player:gm" not in _ledger(instance)
    assert not ({"grappled", "restrained"} & set(_conditions(instance)))


# 2. release paths now reach real monster grapples --------------------------


def test_defeating_the_grappler_ends_the_grapple_and_linked_state() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)
    assert {"grappled", "restrained"} <= set(_conditions(instance))

    _inject(engine, instance, [{
        "type": "resource.changed", "target_id": "enemy:croc-1",
        "resource": "hp", "delta": -30, "amount": 30,
        "source_actor_id": "player:gm",
    }])

    assert "defeated" in _combat(instance)["enemies"]["croc-1"]["conditions"]
    assert not ({"grappled", "restrained"} & set(_conditions(instance)))
    assert _ledger(instance) == {}


def test_incapacitating_the_grappler_through_stun_ends_the_grapple() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)

    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:croc-1",
        "condition": "stunned", "duration": "combat",
    }])

    assert not ({"grappled", "restrained"} & set(_conditions(instance)))
    assert _ledger(instance) == {}


def test_moving_out_of_reach_ends_a_real_rider_grapple() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)
    assert "player:gm" in _ledger(instance)

    resolved = engine.resolve_intent(instance, {
        "intent_id": "croc-move", "type": "move",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:croc-1", "distance": -20,
    }, SequenceRng([1, 1]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied

    decision = resolved["pending_decision"]
    assert decision["kind"] == "opportunity_attack"
    assert "player:gm" in _ledger(instance)
    assert _of_type(applied["event_batch"]["events"], "condition.removed") == []
    follow_up = engine.resolve_intent(instance, {
        "intent_id": "decline-opportunity", "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "decision_id": decision["decision_id"],
        "option": "decline",
    }, SequenceRng([]))
    assert follow_up["ok"] is True, follow_up
    applied = engine.apply_batch(instance, follow_up["event_batch"])
    assert applied["applied"] is True, applied

    removed = [
        row["condition"] for row in _of_type(applied["event_batch"]["events"], "condition.removed")
        if row.get("target_id") == "player:gm"
    ]
    assert removed == ["grappled", "restrained"]
    assert not ({"grappled", "restrained"} & set(_conditions(instance)))
    assert _ledger(instance) == {}


def test_a_forced_push_beyond_reach_ends_the_grapple() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)

    applied = _inject(engine, instance, [{
        "type": "dnd2024.position.changed", "actor_id": "enemy:croc-1",
        "distance": -15, "forced": True,
    }])

    removed = [
        row["condition"]
        for row in _of_type(applied["event_batch"]["events"], "condition.removed")
        if row.get("target_id") == "player:gm"
    ]
    assert removed == ["grappled", "restrained"]
    assert not ({"grappled", "restrained"} & set(_conditions(instance)))
    assert _ledger(instance) == {}


def test_a_ten_foot_reach_grapple_survives_inside_its_range() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        attacks=[_grapple_attack(range_ft=10)], position=10,
    ))

    _bite(engine, instance)
    assert _ledger(instance)["player:gm"]["range_ft"] == 10

    # 10 尺触及：被推近到 5 尺仍在射程内，擒抱不该被提前松开。
    _inject(engine, instance, [{
        "type": "dnd2024.position.changed", "actor_id": "enemy:croc-1",
        "distance": -5, "forced": True,
    }])
    assert {"grappled", "restrained"} <= set(_conditions(instance))
    assert "player:gm" in _ledger(instance)

    applied = _inject(engine, instance, [{
        "type": "dnd2024.position.changed", "actor_id": "enemy:croc-1",
        "distance": 15, "forced": True,
    }])
    removed = [
        row["condition"]
        for row in _of_type(applied["event_batch"]["events"], "condition.removed")
        if row.get("target_id") == "player:gm"
    ]
    assert removed == ["grappled", "restrained"]
    assert _ledger(instance) == {}


def test_dragging_the_grappled_target_keeps_the_grapple() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))
    _bite(engine, instance)

    resolved = engine.resolve_intent(instance, {
        "intent_id": "croc-drag", "type": "move",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:croc-1", "distance": -5,
        "drag_target_id": "player:gm",
    }, SequenceRng([1, 1]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied

    assert "player:gm" in _ledger(instance)
    assert {"grappled", "restrained"} <= set(_conditions(instance))


# 3. gates: nothing opens when the grapple never lands -----------------------


def test_size_gate_keeps_the_ledger_closed() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        attacks=[_grapple_attack(max_size="tiny")],
    ))

    events = _bite(engine, instance)

    assert _of_type(events, "dnd2024.rider.skipped")
    assert not _of_type(events, "dnd2024.grapple.started")
    assert _ledger(instance) == {}
    assert "grappled" not in _conditions(instance)


def test_an_immune_target_gets_a_block_receipt_and_no_ledger_entry(monkeypatch) -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(attacks=[_grapple_attack()]))

    def blocker(self, instance, combat, target, condition):
        if condition == "grappled":
            return {"feature_id": "test_ward", "source_actor_id": "player:gm"}
        return None

    monkeypatch.setattr(type(engine), "_condition_immunity_blocker", blocker)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "bite-immune", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:croc-1",
        "target_id": "player:gm", "attack_id": "bite-0",
    }, SequenceRng([15, 4]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    events = applied["event_batch"]["events"]

    assert [
        row["condition"] for row in _of_type(events, "condition.blocked")
    ] == ["grappled"]
    assert not _of_type(events, "dnd2024.grapple.started")
    assert "grappled" not in _conditions(instance)
    assert _ledger(instance) == {}


def test_dismissing_a_summon_releases_its_held_and_hosted_grapples() -> None:
    from src.rulesets.dnd2024.combat.reducer_summons import dismiss_summon

    conditions = {
        "grappled": {"source_actor_id": "summon:servant"},
        "restrained": {"duration": "until_grapple_ends", "source_actor_id": "summon:servant"},
    }
    combat = {
        "status": "active",
        "grapples": {"player:gm": {"by": "summon:servant"}, "summon:servant": {"by": "enemy:orc"}},
    }
    snapshot = {
        "ruleset_state": {"combat": combat, "party": {"summons": {"servant": {"actor_id": "summon:servant"}}}},
        "characters": {"gm": {"conditions": conditions}},
    }

    dismiss_summon(snapshot, combat, "servant")

    assert combat["grapples"] == {}
    assert conditions == {}
