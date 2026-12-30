"""S0-MM23: triggered free attacks (Allosaurus GAP-123 and Rampage).

The importer reads the trailing free-attack clause and the Rampage sentence;
the engine arms Rampage when a hit damages a creature that was already
Bloodied, grants one free attack with a named profile, and pays it without an
action pool.
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.triggered_attacks import (
    TRIGGER_AFTER_DAMAGE_BLOODIED,
    free_attack_rider_events,
    trigger_armed,
    validate_granted_attack,
)
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.combat.validation_rampage import validate_rampage_action
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_srd_importer import IMP


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


ALLOSAURUS_BITE = "Melee Attack Roll: +6, reach 5 ft. 15 (2d10 + 4) Piercing damage."
ALLOSAURUS_CLAWS = (
    "Melee Attack Roll: +6, reach 5 ft. 8 (1d8 + 4) Slashing damage. If the "
    "target is a Large or smaller creature and the allosaurus moved 30+ feet "
    "straight toward it immediately before the hit, the target has the Prone "
    "condition, and the allosaurus can make one Bite attack against it."
)
HYENA_BITE = "Melee Attack Roll: +5, reach 5 ft. 10 (2d6 + 3) Piercing damage."
HYENA_RAMPAGE = (
    "Immediately after dealing damage to a creature that was already Bloodied, "
    "the hyena can move up to half its Speed, and it makes one Bite attack."
)
GNOLL_RAMPAGE = (
    "Immediately after dealing damage to a creature that is already Bloodied, "
    "the gnoll moves up to half its Speed, and it makes one Rend attack."
)


def _attacks(*rows: tuple[str, str]) -> list[dict]:
    attacks = IMP.map_attacks([
        {"name": name, "action_type": "ACTION", "desc": desc}
        for name, desc in rows
    ])
    for attack in attacks:
        attack["attack_bonus"] = 20
    return attacks


def _bonus(attacks: list[dict], name: str, desc: str) -> dict:
    rows = IMP.map_actions(
        [{"name": name, "action_type": "BONUS_ACTION", "desc": desc}], attacks,
    )
    assert len(rows) == 1, rows
    return rows[0]


def _character(runtime: Dnd2024Runtime, preset_id: str = "stalwart_guardian") -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )


def _instance(
    *, player_hp: int = 20, player_max_hp: int = 40,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-triggered-attacks", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime)
    resources = first["ruleset_character"]["resources"]
    resources["max_hp"] = player_max_hp
    resources["hp"] = player_hp
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return (
        Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()),
        instance,
    )


def _enemy(
    enemy_id: str, *, attacks: list[dict], actions: list[dict] | None = None,
    speed: int = 30, position: int = 5, size: str = "medium",
) -> dict:
    return {
        "id": enemy_id, "name": enemy_id.title(), "hp": 60, "armor_class": 16,
        "speed": speed, "position": position, "initiative_modifier": 30,
        "size": size,
        "abilities": {"str": 15, "dex": 10, "con": 13, "int": 10, "wis": 11, "cha": 13},
        "saving_throws": {},
        "attacks": attacks,
        "actions": list(actions or []),
    }


def _start(engine, instance, enemy: dict) -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([1, 20]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]


def _resolve(engine, instance, intent: dict, rolls: list[int] | None = None) -> dict:
    resolved = engine.resolve_intent(instance, {
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", **intent,
    }, SequenceRng(list(rolls or [])))
    if resolved.get("ok"):
        applied = engine.apply_batch(instance, resolved["event_batch"])
        assert applied["applied"] is True, applied
    return resolved


def _events(resolved: dict) -> list[dict]:
    return list(resolved["event_batch"]["events"])


def _of_type(events: list[dict], event_type: str) -> list[dict]:
    return [event for event in events if event.get("type") == event_type]


def _attack_events(engine, instance, enemy_id: str, attack_id: str, rolls: list[int],
                   **extra) -> dict:
    return _resolve(engine, instance, {
        "intent_id": f"attack-{attack_id}-{ruleset_runtime.state(instance)['version']}",
        "type": "attack", "actor_id": f"enemy:{enemy_id}",
        "target_id": "player:gm", "attack_id": attack_id, **extra,
    }, rolls)


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


# ---------------------------------------------------------------------------
# Importer shapes
# ---------------------------------------------------------------------------


def test_importer_resolves_allosaurus_free_bite_rider() -> None:
    attacks = _attacks(("Bite", ALLOSAURUS_BITE), ("Claws", ALLOSAURUS_CLAWS))
    claws = next(attack for attack in attacks if attack["id"] == "claws-0")
    assert claws["riders"] == [
        {
            "kind": "prone", "max_target_size": "large", "duration": "until_stand",
            "requires_move": {"kind": "straight_toward", "min_feet": 30},
        },
        {
            "kind": "free_attack", "max_target_size": "large",
            "requires_move": {"kind": "straight_toward", "min_feet": 30},
            "attack_id": "bite-0",
        },
    ]
    assert IMP.unmapped({
        "name": "Allosaurus", "size": "Large",
        "actions": [
            {"name": "Bite", "action_type": "ACTION", "desc": ALLOSAURUS_BITE},
            {"name": "Claws", "action_type": "ACTION", "desc": ALLOSAURUS_CLAWS},
        ],
    }) == []


def test_importer_parses_rampage_for_hyena_and_gnoll() -> None:
    hyena = _bonus(_attacks(("Bite", HYENA_BITE)), "Rampage", HYENA_RAMPAGE)
    assert hyena == {
        "id": "rampage-0", "name": "Rampage", "kind": "rampage",
        "cost": "bonus_action", "attack_id": "bite-0",
        "description": HYENA_RAMPAGE,
    }
    gnoll_attacks = _attacks(
        ("Rend", "Melee Attack Roll: +4, reach 5 ft. 5 (1d6 + 2) Piercing damage."),
        ("Bone Bow", "Ranged Attack Roll: +3, range 150/600 ft. 6 (1d10 + 1) Piercing damage."),
    )
    gnoll = _bonus(gnoll_attacks, "Rampage", GNOLL_RAMPAGE)
    assert gnoll["attack_id"] == "rend-0"
    assert IMP.unmapped({
        "name": "Giant Hyena", "size": "Large",
        "actions": [
            {"name": "Bite", "action_type": "ACTION", "desc": HYENA_BITE},
            {"name": "Rampage", "action_type": "BONUS_ACTION", "desc": HYENA_RAMPAGE},
        ],
    }) == []
    assert IMP.unmapped({
        "name": "Gnoll Warrior", "size": "Medium",
        "actions": [
            {"name": "Rend", "action_type": "ACTION",
             "desc": "Melee Attack Roll: +4, reach 5 ft. 5 (1d6 + 2) Piercing damage."},
            {"name": "Rampage", "action_type": "BONUS_ACTION", "desc": GNOLL_RAMPAGE},
        ],
    }) == []


def test_importer_rejects_rampage_without_its_attack_profile() -> None:
    assert IMP.parse_rampage_action({
        "name": "Rampage", "action_type": "BONUS_ACTION", "desc": HYENA_RAMPAGE,
    }, []) is None
    assert IMP.parse_rampage_action({
        "name": "Rampage", "action_type": "ACTION", "desc": HYENA_RAMPAGE,
    }, _attacks(("Bite", HYENA_BITE))) is None


def test_an_unresolved_free_attack_claim_stays_a_gap() -> None:
    record = {
        "name": "Allosaurus", "size": "Large",
        "actions": [{"name": "Claws", "action_type": "ACTION", "desc": ALLOSAURUS_CLAWS}],
    }
    assert any("rider" in gap for gap in IMP.unmapped(record))


def test_statblock_validation_rejects_bad_rampage_and_free_attack() -> None:
    valid = {
        "id": "rampage-0", "name": "Rampage", "kind": "rampage",
        "cost": "bonus_action", "attack_id": "bite-0",
    }
    validate_rampage_action(valid, "Rampage", {"bite-0"})
    with pytest.raises(CombatIntentError):
        validate_rampage_action({**valid, "attack_id": "bite-9"}, "Rampage", {"bite-0"})
    with pytest.raises(CombatIntentError):
        validate_rampage_action({**valid, "cost": "action"}, "Rampage", {"bite-0"})
    with pytest.raises(CombatIntentError):
        validate_rampage_action({**valid, "speed_feet": 25}, "Rampage", {"bite-0"})

    enemy = {
        "id": "brewer", "name": "Brewer", "cr": "1", "hp": 20,
        "armor_class": 13, "speed": 30,
        "attacks": [{
            "id": "bite-0", "name": "Bite", "attack_bonus": 5,
            "damage": "1d6+2", "range": 5, "long_range": 5,
            "riders": [{"kind": "free_attack", "attack_id": "bite-9"}],
        }],
    }
    with pytest.raises(CombatIntentError, match="free_attack"):
        validate_enemy_profiles([enemy])

    def rider_attack(attack_id: str, target_id: str) -> dict:
        return {
            "id": attack_id, "name": attack_id.title(), "attack_bonus": 5,
            "damage": "1d6+2", "range": 5, "long_range": 5,
            "riders": [{"kind": "free_attack", "attack_id": target_id}],
        }

    with pytest.raises(CombatIntentError, match="free_attack"):
        validate_enemy_profiles([{
            **enemy, "attacks": [rider_attack("bite-0", "bite-0")],
        }])
    with pytest.raises(CombatIntentError, match="free_attack"):
        validate_enemy_profiles([{
            **enemy, "attacks": [
                rider_attack("bite-0", "claw-0"),
                rider_attack("claw-0", "bite-0"),
            ],
        }])
    # 无环链合法（A -> B）：只拒环，不拒正常的授予关系。
    validate_enemy_profiles([{
        **enemy, "attacks": [
            rider_attack("bite-0", "claw-0"),
            {
                "id": "claw-0", "name": "Claw", "attack_bonus": 5,
                "damage": "1d6+2", "range": 5, "long_range": 5,
            },
        ],
    }])


def test_free_attack_rider_respects_the_size_gate() -> None:
    combat = {"economy": {"actor_id": "enemy:allosaurus"}}
    events = free_attack_rider_events(
        "enemy:allosaurus", {"actor_id": "player:gm", "size": "huge"},
        {"kind": "free_attack", "attack_id": "bite-0", "max_target_size": "large"},
        combat=combat,
    )
    assert events == [{
        "type": "dnd2024.rider.skipped", "target_id": "player:gm",
        "source_actor_id": "enemy:allosaurus", "kind": "rider", "reason": "size_gate",
    }]
    rider = {"kind": "free_attack", "attack_id": "bite-0"}
    target = {"actor_id": "player:gm", "size": "medium"}
    # 非本回合行动者（借机攻击等）不写按当前回合盖戳的授予账本。
    assert free_attack_rider_events(
        "enemy:allosaurus", target, rider,
        combat={"economy": {"actor_id": "player:gm"}},
    ) == []
    # 免费攻击本身命中不再继续发放（单层兜底）。
    assert free_attack_rider_events(
        "enemy:allosaurus", target, rider, combat=combat, granted=True,
    ) == []
    assert trigger_armed(
        {"armed_triggers": {"enemy:x": {TRIGGER_AFTER_DAMAGE_BLOODIED: {
            "round": 1, "turn_index": 0,
        }}}, "round": 2, "turn_index": 0},
        "enemy:x", TRIGGER_AFTER_DAMAGE_BLOODIED,
    ) is False


# ---------------------------------------------------------------------------
# Engine: Allosaurus free Bite
# ---------------------------------------------------------------------------


def test_allosaurus_claws_hit_grants_one_free_bite() -> None:
    engine, instance = _instance(player_hp=40, player_max_hp=40)
    _start(engine, instance, _enemy(
        "allosaurus",
        attacks=_attacks(("Bite", ALLOSAURUS_BITE), ("Claws", ALLOSAURUS_CLAWS)),
        size="large", position=35, speed=30,
    ))
    # S0-MM25：Claws 的两条 rider 都带「命中前直线移动 30 尺」前提，先跑再打。
    charge = _resolve(engine, instance, {
        "intent_id": "charge", "type": "move",
        "actor_id": "enemy:allosaurus", "distance": -30,
    })
    assert charge["ok"] is True, charge

    hit = _attack_events(engine, instance, "allosaurus", "claws-0", [10, 4])
    assert hit["ok"] is True, hit
    events = _events(hit)
    assert _of_type(events, "dnd2024.attack.granted") == [{
        "type": "dnd2024.attack.granted", "actor_id": "enemy:allosaurus",
        "attack_id": "bite-0", "target_id": "player:gm", "source": "statblock_rider",
    }]
    assert any(
        event.get("condition") == "prone"
        for event in _of_type(events, "condition.applied")
    )
    assert _combat(instance)["granted_attacks"]["enemy:allosaurus"]["free"] == [{
        "attack_id": "bite-0", "source": "statblock_rider", "target_id": "player:gm",
    }]
    assert _combat(instance)["economy"]["action"] == 0

    row = next(
        entry for entry in engine.available_intents(instance, "gm")
        if entry.get("type") == "granted_attack"
    )
    assert row["attack_id"] == "bite-0" and row["label"] == "Bite"
    assert row["granted_attack"] is True and row["cost"] == ""
    assert [target["actor_id"] for target in row["targets"]] == ["player:gm"]

    wrong = _attack_events(
        engine, instance, "allosaurus", "claws-0", [10, 4], granted_attack=True,
    )
    assert wrong["ok"] is False
    assert "granted free attack" in str(wrong.get("error") or "")

    hp_before = engine._actor_view(
        instance, _combat(instance), "player:gm",
    )["hp"]
    bite = _attack_events(
        engine, instance, "allosaurus", "bite-0", [10, 1, 1], granted_attack=True,
    )
    assert bite["ok"] is True, bite
    bite_events = _events(bite)
    assert _of_type(bite_events, "dnd2024.attack.spent")[0]["free"] is True
    assert _of_type(bite_events, "dnd2024.attack.grant_used") == [{
        "type": "dnd2024.attack.grant_used", "actor_id": "enemy:allosaurus",
        "attack_id": "bite-0", "target_id": "player:gm",
    }]
    assert "free" not in _combat(instance)["granted_attacks"]["enemy:allosaurus"]
    assert _combat(instance)["economy"]["action"] == 0
    assert _combat(instance)["economy"]["bonus_action"] == 1
    assert engine._actor_view(
        instance, _combat(instance), "player:gm",
    )["hp"] < hp_before

    again = _attack_events(
        engine, instance, "allosaurus", "bite-0", [10, 1, 1], granted_attack=True,
    )
    assert again["ok"] is False


# ---------------------------------------------------------------------------
# Engine: Rampage
# ---------------------------------------------------------------------------


def test_rampage_arms_after_damaging_an_already_bloodied_creature() -> None:
    engine, instance = _instance(player_hp=20, player_max_hp=40)
    attacks = _attacks(("Bite", HYENA_BITE))
    rampage = _bonus(attacks, "Rampage", HYENA_RAMPAGE)
    _start(engine, instance, _enemy(
        "hyena", attacks=attacks, actions=[rampage], speed=50,
    ))
    assert all(
        entry.get("type") != "rampage"
        for entry in engine.available_intents(instance, "gm")
    )

    early = _resolve(engine, instance, {
        "intent_id": "rampage-early", "type": "rampage",
        "actor_id": "enemy:hyena", "action_id": "rampage-0",
    })
    assert early["ok"] is False

    hit = _attack_events(engine, instance, "hyena", "bite-0", [10, 1, 1])
    assert hit["ok"] is True, hit
    assert _of_type(_events(hit), "dnd2024.trigger.armed") == [{
        "type": "dnd2024.trigger.armed", "actor_id": "enemy:hyena",
        "trigger": TRIGGER_AFTER_DAMAGE_BLOODIED,
    }]
    assert _combat(instance)["armed_triggers"]["enemy:hyena"][
        TRIGGER_AFTER_DAMAGE_BLOODIED
    ]["round"] == 1
    row = next(
        entry for entry in engine.available_intents(instance, "gm")
        if entry.get("type") == "rampage"
    )
    assert row["action_id"] == "rampage-0" and row["cost"] == "bonus_action"
    assert row["attack_id"] == "bite-0" and row["move_distance_ft"] == 25
    assert row["targets"] == []

    spent = _resolve(engine, instance, {
        "intent_id": "rampage-1", "type": "rampage",
        "actor_id": "enemy:hyena", "action_id": "rampage-0",
    })
    assert spent["ok"] is True, spent
    events = _events(spent)
    assert _of_type(events, "dnd2024.action.spent")[0]["resource"] == "bonus_action"
    assert _of_type(events, "dnd2024.movement.granted") == [{
        "type": "dnd2024.movement.granted", "actor_id": "enemy:hyena",
        "amount": 25, "reason": "rampage",
    }]
    assert _of_type(events, "dnd2024.attack.granted") == [{
        "type": "dnd2024.attack.granted", "actor_id": "enemy:hyena",
        "attack_id": "bite-0", "source": "rampage",
    }]
    combat = _combat(instance)
    assert combat["economy"]["bonus_action"] == 0
    assert combat["economy"]["movement"] == 75
    assert "enemy:hyena" not in combat.get("armed_triggers", {})
    assert combat["granted_attacks"]["enemy:hyena"]["free"] == [{
        "attack_id": "bite-0", "source": "rampage",
    }]
    rows = engine.available_intents(instance, "gm")
    assert all(entry.get("type") != "rampage" for entry in rows)
    assert any(entry.get("type") == "granted_attack" for entry in rows)

    free = _attack_events(engine, instance, "hyena", "bite-0", [10, 1, 1],
                          granted_attack=True)
    assert free["ok"] is True, free
    assert _of_type(_events(free), "dnd2024.attack.spent")[0]["free"] is True
    after = _combat(instance)
    assert after["economy"]["action"] == 0
    assert after["economy"]["bonus_action"] == 0
    assert "free" not in after["granted_attacks"]["enemy:hyena"]

    again = _attack_events(engine, instance, "hyena", "bite-0", [10, 1, 1],
                           granted_attack=True)
    assert again["ok"] is False


def test_rampage_does_not_arm_when_the_target_was_not_already_bloodied() -> None:
    engine, instance = _instance(player_hp=21, player_max_hp=40)
    attacks = _attacks(("Bite", HYENA_BITE))
    _start(engine, instance, _enemy(
        "hyena", attacks=attacks, actions=[_bonus(attacks, "Rampage", HYENA_RAMPAGE)],
        speed=50,
    ))

    hit = _attack_events(engine, instance, "hyena", "bite-0", [10, 1, 1])
    assert hit["ok"] is True, hit
    assert _of_type(_events(hit), "dnd2024.trigger.armed") == []
    assert "enemy:hyena" not in _combat(instance).get("armed_triggers", {})
    assert all(
        entry.get("type") != "rampage"
        for entry in engine.available_intents(instance, "gm")
    )
    assert engine._actor_view(
        instance, _combat(instance), "player:gm",
    )["hp"] == 16


def test_a_monster_without_rampage_never_arms_the_trigger() -> None:
    engine, instance = _instance(player_hp=20, player_max_hp=40)
    _start(engine, instance, _enemy(
        "wolf", attacks=_attacks(("Bite", HYENA_BITE)),
    ))
    hit = _attack_events(engine, instance, "wolf", "bite-0", [10, 1, 1])
    assert hit["ok"] is True, hit
    assert _of_type(_events(hit), "dnd2024.trigger.armed") == []
    assert "armed_triggers" not in _combat(instance)

def test_granted_free_attack_hit_does_not_grant_another_one() -> None:
    engine, instance = _instance(player_hp=40, player_max_hp=40)

    def attacks() -> list[dict]:
        def profile(attack_id: str, target_id: str | None) -> dict:
            row = {
                "id": attack_id, "name": attack_id.title(), "attack_bonus": 20,
                "damage": "1d6+2", "range": 5, "long_range": 5,
            }
            if target_id is not None:
                row["riders"] = [{"kind": "free_attack", "attack_id": target_id}]
            return row

        return [
            profile("a-0", "b-0"), profile("b-0", "c-0"), profile("c-0", None),
        ]

    _start(engine, instance, _enemy("ranger", attacks=attacks()))

    first = _attack_events(engine, instance, "ranger", "a-0", [10, 4])
    assert first["ok"] is True, first
    assert [event["attack_id"] for event in _of_type(
        _events(first), "dnd2024.attack.granted",
    )] == ["b-0"]

    granted = _attack_events(
        engine, instance, "ranger", "b-0", [10, 4], granted_attack=True,
    )
    assert granted["ok"] is True, granted
    assert _of_type(_events(granted), "dnd2024.attack.granted") == []
    assert "free" not in _combat(instance)["granted_attacks"]["enemy:ranger"]


def test_granted_attack_rejects_other_free_attack_fields() -> None:
    combat = {
        "round": 1, "turn_index": 0,
        "granted_attacks": {
            "enemy:ranger": {
                "round": 1, "turn_index": 0,
                "free": [{"attack_id": "bite-0"}, {"attack_id": "bite-0"},
                         {"attack_id": "bite-0"}, {"attack_id": "bite-0"}],
            },
        },
    }
    actor = {"actor_id": "enemy:ranger"}
    weapon = {"id": "bite-0"}
    validate_granted_attack(combat, actor, {"granted_attack": True}, weapon)
    for extra in (
        {"cleave_from": "player:gm"},
        {"second_target_of": "player:gm"},
        {"light_extra_attack": True},
        {"attack_declarations": ["light_extra_attack"]},
    ):
        with pytest.raises(CombatIntentError, match="granted_attack"):
            validate_granted_attack(
                combat, actor, {"granted_attack": True, **extra}, weapon,
            )

