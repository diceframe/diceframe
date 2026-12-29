"""LA-S0/S1: legendary action pool, window, attack settlement and projection."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@dataclass
class Rng:
    values: list[int]
    default_max: bool = True

    def randint(self, minimum: int, maximum: int) -> int:
        if self.values:
            value = self.values.pop(0)
        elif self.default_max:
            value = maximum
        else:
            value = minimum
        assert minimum <= value <= maximum, (minimum, value, maximum)
        return value


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    character = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )
    feats = character["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    return character


def _instance(
    *, extra_players: tuple[tuple[str, str, str], ...] = (),
) -> tuple[Dnd2024CombatEngine, GameInstance, Dnd2024Runtime]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-legendary", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    for uid, preset, name in extra_players:
        sheet = _character(runtime, preset, name)
        instance.players[uid] = {"character_name": name, "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return (
        Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()),
        instance,
        runtime,
    )


def _enemy(
    *, enemy_id: str = "dragon-1", name: str = "Test Dragon",
    hp: int = 80, position: int = 5, options: list[dict] | None = None,
    uses: int = 3, attacks: list[dict] | None = None,
    initiative_modifier: int = -10,
) -> dict:
    return {
        "id": enemy_id, "name": name, "hp": hp, "max_hp": hp,
        "armor_class": 15, "speed": 30, "position": position,
        "initiative_modifier": initiative_modifier, "size": "large", "cr": "1/4",
        "abilities": {"str": 18, "dex": 10, "con": 16, "int": 10, "wis": 12, "cha": 14},
        "saving_throws": {},
        "attacks": attacks if attacks is not None else [{
            "id": "rend-0", "name": "Rend", "attack_bonus": 4,
            "damage": [{"dice": "1d4", "type": "slashing"}], "range": 5,
        }],
        "actions": [],
        **(
            {"legendary_action_uses": uses, "legendary_actions": options}
            if options is not None else {}
        ),
    }


def _pounce(*, option_id: str = "pounce", provokes: bool = True) -> dict:
    return {
        "id": option_id, "name": "Pounce", "cost": 1,
        "description": "The dragon moves up to half its Speed, and it makes one Rend attack.",
        "effect": {
            "kind": "attack", "attack_ids": ["rend-0"],
            "displacement": {"kind": "move", "fraction": "half", "provokes": provokes},
        },
    }


def _lash(*, option_id: str = "lash", name: str = "Lash",
          attack_ids: list[str] | None = None, limit: str | None = None) -> dict:
    row: dict[str, Any] = {
        "id": option_id, "name": name, "cost": 1,
        "description": "The dragon makes one Rend attack.",
        "effect": {"kind": "attack", "attack_ids": attack_ids or ["rend-0"]},
    }
    if limit is not None:
        row["option_limit"] = limit
    return row


def _not_automated(option_id: str = "shield") -> dict:
    return {
        "id": option_id, "name": "Shield", "cost": 1,
        "description": "The dragon raises a shimmering shield.",
        "effect": {"kind": "not_automated"},
    }


def _state(instance: GameInstance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _events(
    engine: Dnd2024CombatEngine, instance: GameInstance, intent: dict,
    rng: Rng | None = None,
) -> list[dict]:
    resolved = engine.resolve_intent(instance, intent, rng or Rng([]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _of(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _start(
    engine: Dnd2024CombatEngine, instance: GameInstance,
    enemies: list[dict], *, positions: dict[str, int] | None = None,
    rng_values: list[int] | None = None,
) -> list[dict]:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemies,
    }
    if positions is not None:
        intent["player_positions"] = positions
    if rng_values is None:
        values = [
            20 if uid == "gm" else 1 for uid in sorted(instance.players)
        ] + [1] * len(enemies)
    else:
        values = list(rng_values)
    return _events(engine, instance, intent, Rng(values))


def _end_current(engine: Dnd2024CombatEngine, instance: GameInstance) -> list[dict]:
    state = ruleset_runtime.state(instance)
    current = _state(instance)["initiative"][_state(instance)["turn_index"]]
    submitter = (
        current.removeprefix("player:") if current.startswith("player:") else "gm"
    )
    return _events(engine, instance, {
        "intent_id": f"end-{state['version']}", "type": "end_turn",
        "expected_version": int(state["version"]), "submitted_by": submitter,
        "actor_id": current,
    })


def _la_intent(
    instance: GameInstance, *, option_id: str = "lash",
    actor_id: str = "enemy:dragon-1", target_id: str | None = "player:gm",
    attack_id: str | None = None, extra: dict | None = None,
    submitted_by: str = "gm", intent_id: str = "la-1",
    window_id: str | None = None, version: int | None = None,
) -> dict:
    state = ruleset_runtime.state(instance)
    window = _state(instance)["legendary_window"]
    intent: dict[str, Any] = {
        "intent_id": intent_id, "type": "legendary_action",
        "expected_version": int(version if version is not None else state["version"]),
        "submitted_by": submitted_by,
        "window_id": window["window_id"] if window_id is None else window_id,
        "actor_id": actor_id, "option_id": option_id,
    }
    if target_id is not None:
        intent["target_id"] = target_id
    if attack_id is not None:
        intent["attack_id"] = attack_id
    if extra:
        intent.update(extra)
    return intent


def _skip_intent(
    instance: GameInstance, *, window_id: str | None = None,
    submitted_by: str = "gm",
) -> dict:
    state = ruleset_runtime.state(instance)
    window = _state(instance)["legendary_window"]
    return {
        "intent_id": f"skip-{state['version']}", "type": "legendary_action.skip",
        "expected_version": int(state["version"]), "submitted_by": submitted_by,
        "window_id": window["window_id"] if window_id is None else window_id,
    }


def _open_window(
    engine: Dnd2024CombatEngine, instance: GameInstance,
) -> list[dict]:
    events = _end_current(engine, instance)
    assert _of(events, "dnd2024.legendary_window.opened"), events
    assert not _of(events, "dnd2024.turn.advanced")
    return events


def test_end_turn_opens_window_without_advancing_and_gm_sees_options_and_skip() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[_lash()], uses=2)])
    events = _open_window(engine, instance)
    combat = _state(instance)
    assert combat["turn_index"] == 0
    window = combat["legendary_window"]
    assert window["window_id"] == "legendary-window:player:gm:0:1"
    assert window["after_actor_id"] == "player:gm"
    assert window["phase"] == "choosing"
    assert window["acted_actor_ids"] == []
    assert combat["legendary_actions"]["enemy:dragon-1"] == {
        "uses_left": 2, "options_used": [],
    }
    assert not _of(events, "dnd2024.turn.advanced")

    rows = engine.available_intents(instance, "gm")
    la_rows = [row for row in rows if row.get("type") == "legendary_action"]
    assert len(la_rows) == 1
    row = la_rows[0]
    assert row["window_id"] == window["window_id"]
    assert row["actor_id"] == "enemy:dragon-1"
    assert row["actor_name"] == "Test Dragon"
    assert row["option_id"] == "lash"
    assert row["label"] == "Lash"
    assert row["cost"] == 1 and row["uses_left"] == 2
    assert row["available"] is True and row["blocked_reason"] == ""
    assert row["effect_kind"] == "attack" and row["attack_ids"] == ["rend-0"]
    assert [target["actor_id"] for target in row["targets"]] == [
        "player:gm", "player:ally",
    ]
    skip_rows = [row for row in rows if row.get("type") == "legendary_action.skip"]
    assert len(skip_rows) == 1
    assert skip_rows[0]["window_id"] == window["window_id"]
    assert skip_rows[0]["label_key"] == "combatLegendarySkip"
    assert "label" not in skip_rows[0]
    assert "attack" not in {item["type"] for item in rows}

    # A non-GM player sees only the communication option, never the window verbs.
    other = engine.available_intents(instance, "ally")
    assert [item["type"] for item in other] == ["combat.message"]


def test_skip_closes_window_and_advances_exactly_one_turn() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])])
    _open_window(engine, instance)
    events = _events(engine, instance, _skip_intent(instance))
    assert _of(events, "dnd2024.legendary_window.closed")
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    combat = _state(instance)
    assert combat["legendary_window"] is None
    assert combat["initiative"][combat["turn_index"]] == "enemy:dragon-1"
    # The owner's own turn start refills the pool; ending its own turn never
    # opens a window for itself.
    assert combat["legendary_actions"]["enemy:dragon-1"] == {
        "uses_left": 3, "options_used": [],
    }
    own_events = _end_current(engine, instance)
    assert not _of(own_events, "dnd2024.legendary_window.opened")
    assert len(_of(own_events, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["initiative"][_state(instance)["turn_index"]] == "player:gm"


def test_creatures_without_usable_options_never_open_a_window() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [
        _enemy(enemy_id="plain-1", options=None),
        _enemy(enemy_id="dragon-1", options=[_not_automated()], uses=3),
    ])
    events = _end_current(engine, instance)
    assert not _of(events, "dnd2024.legendary_window.opened")
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    assert _state(instance).get("legendary_window") is None


def test_dead_or_incapacitated_legendary_enemy_does_not_open_window() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])])
    combat = _state(instance)
    combat["enemies"]["dragon-1"]["conditions"] = {
        "incapacitated": {"source": "test"},
    }
    events = _end_current(engine, instance)
    assert not _of(events, "dnd2024.legendary_window.opened")
    assert len(_of(events, "dnd2024.turn.advanced")) == 1


def test_option_lock_blocks_repeat_until_owners_next_turn_start() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[
        _lash(option_id="locked-lash", limit="until_owner_turn_start"),
        _lash(option_id="plain-lash"),
    ])])
    _open_window(engine, instance)
    used = _events(engine, instance, _la_intent(instance, option_id="locked-lash"))
    assert _of(used, "dnd2024.legendary_action.used")
    # Next slot is the ally (still not the owner), so the pool/lock persists.
    combat = _state(instance)
    assert combat["initiative"][combat["turn_index"]] == "player:ally"
    assert combat["legendary_actions"]["enemy:dragon-1"] == {
        "uses_left": 2, "options_used": ["locked-lash"],
    }
    assert combat["legendary_window"] is None

    _open_window(engine, instance)
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    by_option = {row["option_id"]: row for row in rows}
    assert by_option["locked-lash"]["available"] is False
    assert by_option["locked-lash"]["blocked_reason"] == "option_spent"
    assert by_option["plain-lash"]["available"] is True

    locked_intent = _la_intent(instance, option_id="locked-lash")
    rejected = engine.validate_intent(instance, locked_intent)
    assert rejected["ok"] is False and "already spent" in rejected["error"]

    # Skip advances to the owner's own turn, which clears the lock and refills.
    skip = _events(engine, instance, _skip_intent(instance))
    assert len(_of(skip, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"] == {
        "uses_left": 3, "options_used": [],
    }
    _end_current(engine, instance)  # owner's own turn ends -> no window
    _open_window(engine, instance)  # gm ends turn -> owner eligible again
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    assert {row["option_id"]: row["available"] for row in rows} == {
        "locked-lash": True, "plain-lash": True,
    }


def test_uses_are_spent_and_exhaustion_skips_window_until_owner_turn_resets() -> None:
    engine, instance, _ = _instance(extra_players=(
        ("p2", "stalwart_guardian", "Bran"),
        ("p3", "stalwart_guardian", "Cora"),
    ))
    _start(engine, instance, [_enemy(options=[_lash()], uses=2)])
    _open_window(engine, instance)
    _events(engine, instance, _la_intent(instance))
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 1
    assert _state(instance)["legendary_window"] is None

    _open_window(engine, instance)
    _events(engine, instance, _la_intent(instance, intent_id="la-2"))
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 0

    events = _end_current(engine, instance)  # p3 ends: nothing left to use
    assert not _of(events, "dnd2024.legendary_window.opened")
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    combat = _state(instance)
    assert combat["initiative"][combat["turn_index"]] == "enemy:dragon-1"
    assert combat["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2


def test_cost_two_option_requires_two_uses_and_is_blocked_when_one_remains() -> None:
    engine, instance, _ = _instance(extra_players=(
        ("p2", "stalwart_guardian", "Bran"),
        ("p3", "stalwart_guardian", "Cora"),
    ))
    heavy = _lash(option_id="heavy-claw", name="Heavy Claw")
    heavy["cost"] = 2
    _start(engine, instance, [_enemy(options=[heavy], uses=3)])
    _open_window(engine, instance)
    _events(engine, instance, _la_intent(instance, option_id="heavy-claw"))
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 1
    # p2 ends: the only option costs 2 > 1 remaining, so no window opens.
    events = _end_current(engine, instance)
    assert not _of(events, "dnd2024.legendary_window.opened")
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 1
    # p3 ends: still unusable; the advance lands on the owner and refills.
    events = _end_current(engine, instance)
    assert not _of(events, "dnd2024.legendary_window.opened")
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 3


def test_pounce_moves_attacks_and_never_spends_action_economy() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_pounce()], position=5)])
    _open_window(engine, instance)
    combat_before = copy.deepcopy(_state(instance))
    hp_before = combat_before["enemies"]["dragon-1"]["hp"]
    target_hp_before = engine._actor_view(
        instance, _state(instance), "player:gm",
    )["hp"]

    events = _events(engine, instance, _la_intent(
        instance, option_id="pounce", extra={"distance": -5},
    ), Rng([15, 3, 2]))  # hit (15 + 4 >= AC), damage dice 3 + 2? (1d4)
    used = _of(events, "dnd2024.legendary_action.used")
    assert len(used) == 1 and used[0]["cost"] == 1
    assert not _of(events, "dnd2024.action.spent")
    assert not _of(events, "dnd2024.reaction.spent")
    moves = _of(events, "dnd2024.position.changed")
    assert len(moves) == 1 and moves[0]["actor_id"] == "enemy:dragon-1"
    assert moves[0]["distance"] == -5 and moves[0]["movement_cost"] == 0
    checks = [e for e in _of(events, "check.resolved") if e.get("kind") == "attack"]
    assert len(checks) == 1 and checks[0]["actor_id"] == "enemy:dragon-1"
    assert _of(events, "dnd2024.combat.ended") == []
    assert _state(instance)["legendary_window"] is None
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["positions"]["enemy:dragon-1"] == 0
    assert _state(instance)["enemies"]["dragon-1"]["hp"] == hp_before
    target_hp_after = engine._actor_view(
        instance, _state(instance), "player:gm",
    )["hp"]
    assert target_hp_after <= target_hp_before
    # Economy is untouched by the legendary action itself (only the newly
    # advanced turn's fresh economy exists after the batch).
    combat_after = _state(instance)
    assert combat_after["economy"]["movement"] == engine._actor_view(
        instance, combat_after,
        combat_after["initiative"][combat_after["turn_index"]],
    )["speed"]


def test_lash_is_a_plain_attack_without_displacement() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])])
    _open_window(engine, instance)
    intent = _la_intent(instance)
    assert engine.validate_intent(instance, intent)["ok"] is True
    events = _events(engine, instance, intent, Rng([20, 1]))
    assert not _of(events, "dnd2024.position.changed")
    assert len(_of(events, "dnd2024.legendary_action.used")) == 1
    assert len(_of(events, "dnd2024.turn.advanced")) == 1


def test_attack_choice_requires_matching_attack_id() -> None:
    engine, instance, _ = _instance()
    attacks = [
        {"id": "rend-0", "name": "Rend", "attack_bonus": 4,
         "damage": [{"dice": "1d4", "type": "slashing"}], "range": 5},
        {"id": "bite-0", "name": "Bite", "attack_bonus": 6,
         "damage": [{"dice": "1d6", "type": "piercing"}], "range": 5},
    ]
    _start(engine, instance, [_enemy(attacks=attacks, options=[
        _lash(option_id="swipe", attack_ids=["rend-0", "bite-0"]),
    ])])
    _open_window(engine, instance)
    missing = engine.validate_intent(instance, _la_intent(instance, option_id="swipe"))
    assert missing["ok"] is False and "needs attack_id" in missing["error"]
    bogus = engine.validate_intent(instance, _la_intent(
        instance, option_id="swipe", attack_id="claw-0",
    ))
    assert bogus["ok"] is False and "not offered" in bogus["error"]
    good = _la_intent(instance, option_id="swipe", attack_id="bite-0")
    assert engine.validate_intent(instance, good)["ok"] is True
    events = _events(engine, instance, good, Rng([20, 1]))
    assert len([e for e in _of(events, "check.resolved") if e["kind"] == "attack"]) == 1


def test_displacement_payload_is_validated_and_wrong_fields_rejected() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_pounce()], position=5)])
    _open_window(engine, instance)
    no_payload = _la_intent(instance, option_id="pounce")
    rejected = engine.validate_intent(instance, no_payload)
    assert rejected["ok"] is False
    too_far = _la_intent(instance, option_id="pounce", extra={"distance": -20})
    rejected = engine.validate_intent(instance, too_far)
    assert rejected["ok"] is False and "half its Speed" in rejected["error"]
    grid_field = _la_intent(
        instance, option_id="pounce", extra={"target_cell": {"x": 0, "y": 0}},
    )
    rejected = engine.validate_intent(instance, grid_field)
    assert rejected["ok"] is False and "unknown field" in rejected["error"]
    out_of_range = _la_intent(
        instance, option_id="pounce", extra={"distance": 5},
        target_id="player:gm",
    )
    # Moving away 5 feet leaves the target 10 feet away (>5 range).
    rejected = engine.validate_intent(instance, out_of_range)
    assert rejected["ok"] is False and "out of range" in rejected["error"]


def test_attack_validation_rejects_bad_targets_and_fields() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[_lash()])])
    _open_window(engine, instance)
    # Target is on the actor's own side.
    rejected = engine.validate_intent(instance, _la_intent(
        instance, target_id="enemy:dragon-1",
    ))
    assert rejected["ok"] is False and "hostile" in rejected["error"]
    missing_target = engine.validate_intent(instance, _la_intent(
        instance, target_id=None,
    ))
    assert missing_target["ok"] is False
    unknown = engine.validate_intent(instance, _la_intent(
        instance, extra={"spell_ref": "spell:fear"},
    ))
    assert unknown["ok"] is False and "unknown field" in unknown["error"]


def test_non_gm_or_stale_or_missing_window_requests_are_rejected() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[_lash()])])
    # No window yet.
    no_window = engine.validate_intent(instance, {
        "intent_id": "x", "type": "legendary_action.skip", "expected_version": 1,
        "submitted_by": "gm", "window_id": "legendary-window:player:gm:0:1",
    })
    assert no_window["ok"] is False and "no legendary action window" in no_window["error"]
    _open_window(engine, instance)
    non_gm = engine.validate_intent(instance, _la_intent(
        instance, submitted_by="ally",
    ))
    assert non_gm["ok"] is False and "only the GM" in non_gm["error"]
    stale = engine.validate_intent(instance, _la_intent(
        instance, window_id="legendary-window:bogus", intent_id="stale",
    ))
    assert stale["ok"] is False and "stale" in stale["error"]
    skip_non_gm = engine.validate_intent(instance, _skip_intent(
        instance, submitted_by="ally",
    ))
    assert skip_non_gm["ok"] is False and "only the GM" in skip_non_gm["error"]
    skip_with_option = _skip_intent(instance)
    skip_with_option["option_id"] = "lash"
    rejected = engine.validate_intent(instance, skip_with_option)
    assert rejected["ok"] is False and "unknown field" in rejected["error"]


def test_window_blocks_ordinary_actions_and_end_turn_until_skipped() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[_lash()])])
    _open_window(engine, instance)
    state = ruleset_runtime.state(instance)
    version = int(state["version"])
    for intent in (
        {"intent_id": "atk", "type": "attack", "expected_version": version,
         "submitted_by": "gm", "actor_id": "player:gm",
         "target_id": "enemy:dragon-1", "weapon_ref": "item:greatsword"},
        {"intent_id": "end", "type": "end_turn", "expected_version": version,
         "submitted_by": "gm", "actor_id": "player:gm"},
        {"intent_id": "mv", "type": "move", "expected_version": version,
         "submitted_by": "gm", "actor_id": "player:gm", "distance": 5},
    ):
        rejected = engine.validate_intent(instance, intent)
        assert rejected["ok"] is False
        assert "resolve the legendary action window first" in rejected["error"]
    _events(engine, instance, _skip_intent(instance))
    assert _state(instance)["legendary_window"] is None


def test_multiple_legendary_creatures_each_act_once_in_the_same_window() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [
        _enemy(enemy_id="drake-a", name="Drake A", options=[_lash()], position=5),
        _enemy(enemy_id="drake-b", name="Drake B", options=[_lash()], position=4),
    ])
    _open_window(engine, instance)
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    assert {row["actor_id"] for row in rows} == {
        "enemy:drake-a", "enemy:drake-b",
    }
    first = _events(engine, instance, _la_intent(
        instance, actor_id="enemy:drake-a", intent_id="la-a",
    ))
    assert not _of(first, "dnd2024.legendary_window.closed")
    assert not _of(first, "dnd2024.turn.advanced")
    window = _state(instance)["legendary_window"]
    assert window is not None and window["acted_actor_ids"] == ["enemy:drake-a"]
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    assert {row["actor_id"] for row in rows} == {"enemy:drake-b"}
    repeated = engine.validate_intent(instance, _la_intent(
        instance, actor_id="enemy:drake-a", intent_id="la-a2",
    ))
    assert repeated["ok"] is False and "already used" in repeated["error"]
    second = _events(engine, instance, _la_intent(
        instance, actor_id="enemy:drake-b", intent_id="la-b",
    ))
    assert _of(second, "dnd2024.legendary_window.closed")
    assert len(_of(second, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["legendary_window"] is None
    # The batch advances to drake-a's own turn, which resets drake-a; drake-b
    # keeps the use it spent in the window.
    assert _state(instance)["legendary_actions"]["enemy:drake-a"]["uses_left"] == 3
    assert _state(instance)["legendary_actions"]["enemy:drake-b"]["uses_left"] == 2


def test_opportunity_attack_from_pounce_pauses_and_resumes_attack_then_advances() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _enemy_a = _enemy(options=[_pounce()], position=5, hp=80)
    _start(engine, instance, [_enemy_a], positions={"gm": 0, "ally": 10})
    assert _state(instance)["initiative"][:2] == ["player:gm", "player:ally"]
    _open_window(engine, instance)
    ally_hp_before = engine._actor_view(
        instance, _state(instance), "player:ally",
    )["hp"]
    paused = _events(engine, instance, _la_intent(
        instance, option_id="pounce", target_id="player:ally",
        extra={"distance": 5},
    ))
    pending = _of(paused, "dnd2024.decision.pending")
    assert len(pending) == 1 and pending[0]["kind"] == "opportunity_attack"
    assert pending[0]["threat_actor_ids"] == ["player:gm"]
    assert _of(paused, "dnd2024.legendary_action.used")
    assert not _of(paused, "dnd2024.position.changed")
    assert not _of(paused, "dnd2024.turn.advanced")
    window = _state(instance)["legendary_window"]
    assert window is not None and window["phase"] == "settling"
    assert _state(instance)["positions"]["enemy:dragon-1"] == 5
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2

    decision = pending[0]
    resolved = _events(engine, instance, {
        "intent_id": "resolve-oa", "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "decision_id": decision["decision_id"],
        "option": "resolve",
    })
    assert _of(resolved, "dnd2024.decision.cleared")
    moves = [
        event for event in _of(resolved, "dnd2024.position.changed")
        if event.get("actor_id") == "enemy:dragon-1"
    ]
    assert len(moves) == 1 and moves[0]["distance"] == 5
    attack_checks = [
        event for event in _of(resolved, "check.resolved")
        if event.get("kind") == "attack"
    ]
    assert [event["actor_id"] for event in attack_checks] == [
        "player:gm", "enemy:dragon-1",
    ]
    assert len(_of(resolved, "dnd2024.turn.advanced")) == 1
    combat = _state(instance)
    assert combat["legendary_window"] is None
    assert combat["positions"]["enemy:dragon-1"] == 10
    assert combat["initiative"][combat["turn_index"]] == "player:ally"
    ally_hp_after = engine._actor_view(instance, combat, "player:ally")["hp"]
    assert ally_hp_after <= ally_hp_before


def test_incapacitated_attacker_after_decline_still_advances() -> None:
    engine, instance, _ = _instance(
        extra_players=(("ally", "stalwart_guardian", "Mira"),),
    )
    _start(engine, instance, [_enemy(options=[_pounce()], position=5, hp=80)],
           positions={"gm": 0, "ally": 10})
    _open_window(engine, instance)
    paused = _events(engine, instance, _la_intent(
        instance, option_id="pounce", target_id="player:ally",
        extra={"distance": 5},
    ))
    pending = _of(paused, "dnd2024.decision.pending")
    assert len(pending) == 1 and pending[0]["kind"] == "opportunity_attack"
    assert _of(paused, "dnd2024.legendary_action.used")
    # The attacker becomes incapacitated while the opportunity decision is open.
    combat = _state(instance)
    combat["enemies"]["dragon-1"]["conditions"]["incapacitated"] = {
        "source": "test",
    }
    ally_before = engine._actor_view(instance, combat, "player:ally")["hp"]
    decision = pending[0]
    resolved = _events(engine, instance, {
        "intent_id": "decline-oa", "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "decision_id": decision["decision_id"],
        "option": "decline",
    })
    attack_checks = [
        event for event in _of(resolved, "check.resolved")
        if event.get("kind") == "attack"
    ]
    assert not [
        event for event in attack_checks
        if event.get("actor_id") == "enemy:dragon-1"
    ]
    combat = _state(instance)
    assert combat["legendary_window"] is None
    assert len(_of(resolved, "dnd2024.turn.advanced")) == 1
    assert engine._actor_view(
        instance, combat, "player:ally",
    )["hp"] == ally_before


def test_move_entry_damage_that_kills_the_attacker_skips_the_attack() -> None:
    engine, instance, _ = _instance()
    _start_grid(
        engine, instance, [_enemy(hp=1, options=[_pounce()])],
        {"player:gm": {"x": 5, "y": 4}, "enemy:dragon-1": {"x": 9, "y": 4}},
    )
    combat = _state(instance)
    combat["zones"] = {"zone:plague": {
        "kind": "sphere", "shape": "sphere", "size_ft": 20,
        "level": "lightly", "origin": 0, "radius_ft": 0,
        "magical": False, "darkness": False,
        "spell_ref": "spell:insect_plague", "caster_id": "player:gm",
        "concentration": True, "ward_type": "", "owner_id": "player:gm",
        "beneficiaries": "all", "half_cover": False, "difficult_terrain": False,
        "anchor": "fixed", "self_driven_ft": 0, "once_per_turn": True,
        "speed_halved": False, "unaffected": [], "resistance_from_owner": False,
        "expires_at_minute": 10, "expires_at_round": 101,
        "ends_on_owner_incapacitated": False, "feature_id": "",
        "projection": "grid_2d",
        "settlements": [{
            "at": "enter", "subject": "all", "save": "con",
            "effect_items": [{"damage": {
                "dice": "4d10", "type": "piercing",
                "half_on_success": True, "shared_roll": True,
            }}],
        }],
        "save_dc": 17, "slot_level": 5, "spell_level": 5,
        "origin_point": {"x": 4.5, "y": 4.5},
        "length_ft": 0, "width_ft": 0, "origin_mode": "center",
        "settled": {}, "settled_boundaries": {},
    }}
    _open_window(engine, instance)
    intent = _la_intent(
        instance, option_id="pounce", target_id="player:gm",
        extra={"target_cell": {"x": 6, "y": 4}},
    )
    assert engine.validate_intent(instance, intent)["ok"] is True
    events = _events(engine, instance, intent)
    entry_damage = [
        event for event in _of(events, "resource.changed")
        if event.get("resource") == "hp"
        and event.get("target_id") == "enemy:dragon-1"
    ]
    assert entry_damage and int(entry_damage[0]["delta"]) < 0
    assert not [
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "attack"
    ]
    player_damage = [
        event for event in _of(events, "resource.changed")
        if event.get("resource") == "hp"
        and event.get("target_id") == "player:gm"
    ]
    assert player_damage == []
    combat = _state(instance)
    assert int(combat["enemies"]["dragon-1"]["hp"]) <= 0
    assert combat["status"] == "ended"
    assert not _of(events, "dnd2024.turn.advanced")


def test_out_of_range_option_never_opens_a_window() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])],
           positions={"gm": 60})
    events = _end_current(engine, instance)
    assert not _of(events, "dnd2024.legendary_window.opened")
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    assert _state(instance).get("legendary_window") is None


def test_projection_marks_out_of_range_option_unavailable() -> None:
    engine, instance, _ = _instance()
    enemy = _enemy(
        attacks=[
            {"id": "rend-0", "name": "Rend", "attack_bonus": 4,
             "damage": [{"dice": "1d4", "type": "slashing"}], "range": 5},
            {"id": "spit-0", "name": "Spit", "attack_bonus": 4,
             "damage": [{"dice": "1d4", "type": "piercing"}], "range": 60},
        ],
        options=[
            _lash(option_id="lash", name="Lash"),
            _lash(option_id="spit", name="Spit", attack_ids=["spit-0"]),
        ],
    )
    _start(engine, instance, [enemy], positions={"gm": 30})
    _open_window(engine, instance)
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    by_option = {row["option_id"]: row for row in rows}
    assert by_option["lash"]["available"] is False
    assert by_option["lash"]["blocked_reason"] == "no_legal_target"
    assert by_option["spit"]["available"] is True
    assert by_option["spit"]["blocked_reason"] == ""
    rejected = engine.validate_intent(
        instance, _la_intent(instance, option_id="lash"),
    )
    assert rejected["ok"] is False and "out of range" in rejected["error"]


def test_missed_legendary_attack_still_spends_costs_and_lock() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[_lash(
        option_id="locked-lash", limit="until_owner_turn_start",
    )])])
    _open_window(engine, instance)
    events = _events(engine, instance, _la_intent(instance, option_id="locked-lash"),
                     Rng([1]))  # natural 1 always misses
    checks = [e for e in _of(events, "check.resolved") if e["kind"] == "attack"]
    assert checks and checks[0]["success"] is False
    combat = _state(instance)
    # Next actor is ally, so the lock persists and proves the miss still paid.
    assert combat["initiative"][combat["turn_index"]] == "player:ally"
    assert combat["legendary_actions"]["enemy:dragon-1"] == {
        "uses_left": 2, "options_used": ["locked-lash"],
    }


def test_automatic_intent_returns_legal_legendary_action_and_does_not_wedge() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])])
    _open_window(engine, instance)
    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None
    assert automatic["type"] == "legendary_action"
    assert automatic["actor_id"] == "enemy:dragon-1"
    assert automatic["option_id"] == "lash"
    assert automatic["target_id"] == "player:gm"
    assert automatic["window_id"] == _state(instance)["legendary_window"]["window_id"]
    assert engine.validate_intent(instance, automatic)["ok"] is True
    events = _events(engine, instance, automatic, Rng([20, 1]))
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["legendary_window"] is None


def test_automatic_intent_skips_when_no_attack_can_be_validated() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])])
    _open_window(engine, instance)
    # The open window is left behind by a board change that makes every
    # remaining attack illegal; automatic play must skip rather than wedge.
    _state(instance)["positions"]["player:gm"] = 25
    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None and automatic["type"] == "legendary_action.skip"
    assert engine.validate_intent(instance, automatic)["ok"] is True
    events = _events(engine, instance, automatic)
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["legendary_window"] is None


def test_statblock_view_projects_legendary_definition_and_live_state() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[_lash()], uses=2)])
    view = engine._actor_view(instance, _state(instance), "enemy:dragon-1")
    assert view["legendary_action_uses"] == 2
    assert [row["id"] for row in view["legendary_actions"]] == ["lash"]
    assert view["legendary_action_state"] == {"uses_left": 2, "options_used": []}
    _open_window(engine, instance)
    _events(engine, instance, _la_intent(instance))
    view = engine._actor_view(instance, _state(instance), "enemy:dragon-1")
    assert view["legendary_action_state"] == {"uses_left": 1, "options_used": []}
    plain = engine._actor_view(instance, _state(instance), "player:gm")
    assert "legendary_actions" not in plain
    assert "legendary_action_state" not in plain


def _start_grid(
    engine: Dnd2024CombatEngine, instance: GameInstance, enemies: list[dict],
    positions: dict[str, dict[str, int]],
) -> list[dict]:
    board = {
        "id": "scene:test-hall", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    return _events(engine, instance, {
        "intent_id": "start-grid", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm", "enemies": enemies,
        "player_positions": {"gm": 0}, "board": board,
        "spatial_positions": positions,
    }, Rng([20, 1]))


def test_grid_pounce_uses_target_cell_and_half_speed_budget() -> None:
    engine, instance, _ = _instance()
    _start_grid(
        engine, instance, [_enemy(options=[_pounce()])],
        {"player:gm": {"x": 1, "y": 1}, "enemy:dragon-1": {"x": 3, "y": 1}},
    )
    _open_window(engine, instance)
    too_far = _la_intent(
        instance, option_id="pounce",
        extra={"target_cell": {"x": 7, "y": 1}},
    )
    rejected = engine.validate_intent(instance, too_far)
    assert rejected["ok"] is False
    # 3 cells = 15 ft (half of Speed 30) is the budget; also out of attack range.
    assert "only 15 remain" in rejected["error"] or "out of range" in rejected["error"]
    occupied = _la_intent(
        instance, option_id="pounce",
        extra={"target_cell": {"x": 1, "y": 1}},
    )
    assert engine.validate_intent(instance, occupied)["ok"] is False
    good = _la_intent(
        instance, option_id="pounce",
        extra={"target_cell": {"x": 2, "y": 1}},
    )
    assert engine.validate_intent(instance, good)["ok"] is True
    events = _events(engine, instance, good, Rng([20, 1]))
    moves = _of(events, "dnd2024.position.changed")
    assert len(moves) == 1
    assert moves[0]["target_cell"] == {"x": 2, "y": 1}
    assert _state(instance)["spatial_position"]["enemy:dragon-1"]["x"] == 2
    assert _state(instance)["spatial_position"]["enemy:dragon-1"]["y"] == 1


def test_grid_teleport_displacement_lands_on_a_free_cell_in_range() -> None:
    engine, instance, _ = _instance()
    blink = {
        "id": "blink-strike", "name": "Blink Strike", "cost": 1,
        "description": "The dragon teleports and makes one Rend attack.",
        "effect": {
            "kind": "attack", "attack_ids": ["rend-0"],
            "displacement": {"kind": "teleport", "up_to_ft": 30},
        },
    }
    _start_grid(
        engine, instance, [_enemy(options=[blink])],
        {"player:gm": {"x": 1, "y": 1}, "enemy:dragon-1": {"x": 6, "y": 5}},
    )
    _open_window(engine, instance)
    # Out of range without teleporting.
    assert engine.validate_intent(instance, _la_intent(
        instance, option_id="blink-strike",
        extra={"target_cell": {"x": 6, "y": 5}},
    ))["ok"] is False
    # Occupied target cell is refused by teleport_target_cell.
    rejected = engine.validate_intent(instance, _la_intent(
        instance, option_id="blink-strike",
        extra={"target_cell": {"x": 1, "y": 1}},
    ))
    assert rejected["ok"] is False and "occupies" in rejected["error"]
    good = _la_intent(
        instance, option_id="blink-strike",
        extra={"target_cell": {"x": 2, "y": 1}},
    )
    assert engine.validate_intent(instance, good)["ok"] is True
    events = _events(engine, instance, good, Rng([20, 1]))
    moves = _of(events, "dnd2024.position.changed")
    assert len(moves) == 1 and moves[0]["forced"] is True
    assert moves[0]["target_cell"] == {"x": 2, "y": 1}
    assert _state(instance)["spatial_position"]["enemy:dragon-1"]["x"] == 2


def test_victory_is_checked_before_a_window_would_open() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])])
    combat = _state(instance)
    combat["enemies"]["dragon-1"]["hp"] = 0
    _end_current(engine, instance)
    # end_turn returns combat.ended(victory) from its existing first check.
    state = ruleset_runtime.state(instance)
    assert state["combat"]["status"] == "ended"
    assert state["combat"].get("legendary_window") is None


def _seed_companion(instance: GameInstance, companion_id: str = "mira") -> None:
    party = ruleset_runtime.state(instance).setdefault("party", {})
    party.setdefault("companions", {})[companion_id] = {
        "id": companion_id, "name": "Mira", "controller": "ai", "active": True,
        "ruleset_character": {
            "resources": {"hp": 20, "max_hp": 20},
            "conditions": {},
            "abilities": {
                "str": 14, "dex": 12, "con": 14,
                "int": 10, "wis": 12, "cha": 10,
            },
            "derived": {
                "armor_class": 16, "speed": 30, "initiative": 1,
                "proficiency_bonus": 2, "saving_throws": {},
            },
            "proficiencies": {"skill_values": {}, "weapon_category_refs": []},
            "equipment": {"item_refs": []},
            "build": {"class_levels": [{"class_ref": "class:fighter", "level": 5}]},
        },
    }


def test_event_projection_updates_players_companions_and_conditions() -> None:
    from src.rulesets.dnd2024.combat.legendary_actions import (
        project_combat_after_events,
    )

    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])])
    _seed_companion(instance)
    combat = _state(instance)
    projected = project_combat_after_events(engine, instance, combat, [
        {"type": "resource.changed", "resource": "hp",
         "target_id": "player:gm", "delta": -999},
        {"type": "condition.applied", "target_id": "player:gm",
         "condition": "prone"},
        {"type": "resource.changed", "resource": "hp",
         "target_id": "companion:mira", "delta": -5},
        {"type": "condition.applied", "target_id": "companion:mira",
         "condition": "prone"},
    ])
    player = engine._actor_view(instance, projected, "player:gm")
    assert player["hp"] == 0 and "prone" in player["conditions"]
    companion = engine._actor_view(instance, projected, "companion:mira")
    assert companion["hp"] == 15 and "prone" in companion["conditions"]


def test_legendary_candidates_see_projected_player_death() -> None:
    from src.rulesets.dnd2024.combat.legendary_actions import legendary_candidates

    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_lash()])])
    _open_window(engine, instance)
    combat = _state(instance)
    window = combat["legendary_window"]
    alive = legendary_candidates(
        engine, instance, combat, "player:gm",
        window_id=window["window_id"],
    )
    assert alive == ["enemy:dragon-1"]
    # The killing blow only exists as an event in this batch: the candidate
    # probe must read the projected player HP, not the pre-batch snapshot.
    dead = legendary_candidates(
        engine, instance, combat, "player:gm",
        window_id=window["window_id"],
        events=[{
            "type": "resource.changed", "resource": "hp",
            "target_id": "player:gm", "delta": -999,
        }],
    )
    assert dead == []


def test_pounce_allows_zero_distance_and_opens_with_zero_speed_budget() -> None:
    engine, instance, _ = _instance()
    enemy = _enemy(options=[_pounce()], position=5)
    enemy["speed"] = 0
    _start(engine, instance, [enemy])
    _open_window(engine, instance)
    intent = _la_intent(instance, option_id="pounce", extra={"distance": 0})
    assert engine.validate_intent(instance, intent)["ok"] is True
    events = _events(engine, instance, intent, Rng([20, 1]))
    moves = _of(events, "dnd2024.position.changed")
    assert len(moves) == 1 and moves[0]["distance"] == 0
    assert [
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "attack"
    ]
    assert _state(instance)["legendary_window"] is None


def test_grid_pounce_charges_difficult_terrain() -> None:
    engine, instance, _ = _instance()
    enemy = _enemy(
        attacks=[{
            "id": "rend-0", "name": "Rend", "attack_bonus": 4,
            "damage": [{"dice": "1d4", "type": "slashing"}], "range": 20,
        }],
        options=[_pounce()],
    )
    _start_grid(
        engine, instance, [enemy],
        {"player:gm": {"x": 1, "y": 1}, "enemy:dragon-1": {"x": 5, "y": 1}},
    )
    _state(instance)["board"]["terrain"] = {"difficult": [[4, 1], [3, 1], [2, 1]]}
    _open_window(engine, instance)
    intent = _la_intent(
        instance, option_id="pounce", extra={"target_cell": {"x": 2, "y": 1}},
    )
    rejected = engine.validate_intent(instance, intent)
    assert rejected["ok"] is False and "only 15 remain" in rejected["error"]


def test_frightened_legendary_move_cannot_approach_its_fear_source() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_pounce()], position=5)])
    _state(instance)["enemies"]["dragon-1"]["conditions"] = {
        "frightened": {"source_actor_id": "player:gm"},
    }
    _open_window(engine, instance)
    # Staying put is legal, so the zero-distance fallback keeps the window open.
    assert engine.validate_intent(
        instance, _la_intent(instance, option_id="pounce", extra={"distance": 0}),
    )["ok"] is True
    rejected = engine.validate_intent(
        instance, _la_intent(instance, option_id="pounce", extra={"distance": -5}),
    )
    assert rejected["ok"] is False and "frightened" in rejected["error"]


def test_legendary_move_releases_grapple_after_leaving_five_feet() -> None:
    engine, instance, _ = _instance(
        extra_players=(("ally", "stalwart_guardian", "Mira"),),
    )
    _start(
        engine, instance, [_enemy(options=[_pounce(provokes=False)], position=5)],
        positions={"gm": 0, "ally": 15},
    )
    _open_window(engine, instance)
    _state(instance)["grapples"] = {
        "player:gm": {"by": "enemy:dragon-1", "dc": 12, "round": 1, "turn_index": 0},
    }
    intent = _la_intent(
        instance, option_id="pounce", target_id="player:ally",
        extra={"distance": 10},
    )
    assert engine.validate_intent(instance, intent)["ok"] is True
    sheet = instance.get_character_sheet("gm")["ruleset_character"]
    sheet.setdefault("conditions", {})["grappled"] = {"source_actor_id": "enemy:dragon-1"}
    resolved = engine.resolve_intent(instance, intent, Rng([20, 1]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    events = applied["event_batch"]["events"]
    released = [
        event for event in _of(events, "condition.removed")
        if event.get("condition") == "grappled"
        and event.get("target_id") == "player:gm"
    ]
    assert len(released) == 1


def test_entry_pending_decision_pauses_the_attack_until_resolved(monkeypatch) -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_pounce()], position=5)])
    _open_window(engine, instance)
    pending = {
        "type": "dnd2024.decision.pending",
        "decision_id": "decision:entry",
        "kind": "opportunity_attack",
        "assigned_to": "gm",
        "options": ["resolve", "decline"],
        "threat_actor_ids": ["player:gm"],
        "movement": {
            "actor_id": "enemy:dragon-1", "distance": -5, "movement_cost": 0,
        },
    }

    def fake_entry(self, instance, combat, event, rng):
        return [dict(pending)]

    monkeypatch.setattr(
        Dnd2024CombatEngine, "_legendary_move_entry_events", fake_entry,
    )
    resolved = engine.resolve_intent(
        instance,
        _la_intent(instance, option_id="pounce", extra={"distance": -5}),
        Rng([20, 1]),
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert not [
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "attack"
    ]
    assert [
        event for event in _of(events, "dnd2024.decision.pending")
        if event.get("decision_id") == "decision:entry"
    ]
    updated = _of(events, "dnd2024.legendary_window.updated")
    assert updated and updated[-1]["phase"] == "settling"
    assert updated[-1]["resume"]["kind"] == "attack_after_move"


# ---------------------------------------------------------------- LA-S2: save_action / spellcasting


def _save_option(
    *, option_id: str = "thunder", name: str = "Thunderclap",
    area: bool = True, dc: int = 14,
) -> dict:
    effect: dict[str, Any] = {
        "kind": "save_action", "ability": "con", "dc": dc,
        "on_fail": [{"damage": [{"dice": "2d6", "type": "thunder"}]}],
        "on_success": [{"damage": [{"dice": "1d6", "type": "thunder"}]}],
    }
    if area:
        effect["area"] = {"shape": "sphere", "size_ft": 10}
    return {
        "id": option_id, "name": name, "cost": 1,
        "description": "Each creature in the area makes a Constitution saving throw.",
        "effect": effect,
    }


def _spell_option(
    *, option_id: str = "cast", name: str = "Spellcasting",
    spell: str = "hold_monster", ability: str = "int",
    save_dc: int | None = 15, attack_bonus: int | None = None,
    slot_level: int | None = None,
) -> dict:
    effect: dict[str, Any] = {
        "kind": "spellcasting", "spell": spell, "ability": ability,
        "requires_components": False,
    }
    if save_dc is not None:
        effect["save_dc"] = save_dc
    if attack_bonus is not None:
        effect["attack_bonus"] = attack_bonus
    if slot_level is not None:
        effect["slot_level"] = slot_level
    return {
        "id": option_id, "name": name, "cost": 1,
        "description": "The dragon casts a spell.",
        "effect": effect,
    }


def test_legendary_save_action_reuses_save_pipeline_without_spending_action() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[_save_option()])])
    _open_window(engine, instance)
    intent = _la_intent(
        instance, option_id="thunder", target_id=None,
        extra={"target_ids": ["player:gm", "player:ally"]},
    )
    assert engine.validate_intent(instance, intent)["ok"] is True
    events = _events(engine, instance, intent, Rng([2, 3, 4, 20, 5]))

    assert len(_of(events, "dnd2024.legendary_action.used")) == 1
    assert not _of(events, "dnd2024.action.spent")
    assert not _of(events, "dnd2024.action.used")
    checks = [
        event for event in _of(events, "check.resolved")
        if event.get("kind") == "saving_throw"
    ]
    assert len(checks) == 2
    assert [check["target"] for check in checks] == [14, 14]
    assert all(check["source_action"] == "thunder" for check in checks)
    assert [check["success"] for check in checks] == [False, True]
    damage = [
        event for event in _of(events, "resource.changed")
        if event.get("resource") == "hp"
    ]
    by_target = {event["target_id"]: event["delta"] for event in damage}
    assert by_target["player:gm"] == -7
    assert by_target["player:ally"] == -5
    combat = _state(instance)
    assert combat["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2
    assert combat["legendary_window"] is None
    assert len(_of(events, "dnd2024.turn.advanced")) == 1


def test_legendary_save_action_validates_targets_and_fields() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [_enemy(options=[_save_option()])])
    _open_window(engine, instance)
    cases = [
        ({"target_ids": ["player:gm"], "spell_ref": "spell:fear"}, "unknown field"),
        ({"target_ids": ["enemy:dragon-1"]}, "living hostile"),
        ({"target_ids": ["player:gm", "player:gm"]}, "duplicated"),
    ]
    for extra, needle in cases:
        rejected = engine.validate_intent(instance, _la_intent(
            instance, option_id="thunder", target_id=None, extra=extra,
        ))
        assert rejected["ok"] is False and needle in rejected["error"], rejected
    both = engine.validate_intent(instance, _la_intent(
        instance, option_id="thunder", target_id="player:gm",
        extra={"target_ids": ["player:ally"]},
    ))
    assert both["ok"] is False and "not both" in both["error"]
    # A single-target save option cannot name two targets.
    engine2, instance2, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine2, instance2, [_enemy(options=[_save_option(area=False)])])
    _open_window(engine2, instance2)
    rejected = engine2.validate_intent(instance2, _la_intent(
        instance2, option_id="thunder", target_id=None,
        extra={"target_ids": ["player:gm", "player:ally"]},
    ))
    assert rejected["ok"] is False and "declares no area" in rejected["error"]


def test_legendary_spellcasting_uses_printed_dc_concentration_and_no_counterspell() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    dragon = _enemy(options=[_spell_option(spell="hold_monster", save_dc=17)])
    mage = _enemy(enemy_id="mage-1", name="Mage", options=None,
                  initiative_modifier=-20)
    mage["counterspell_dc"] = 15
    _start(engine, instance, [dragon, mage])
    _open_window(engine, instance)
    intent = _la_intent(
        instance, option_id="cast", target_id=None,
        extra={"target_ids": ["player:gm"]},
    )
    assert engine.validate_intent(instance, intent)["ok"] is True
    events = _events(engine, instance, intent, Rng([1]))

    check = next(
        row for row in _of(events, "check.resolved")
        if row.get("kind") == "saving_throw"
    )
    assert check["target"] == 17
    assert check["dc_source"] == "statblock"
    assert check["source_actor_id"] == "enemy:dragon-1"
    assert check["success"] is False
    assert not _of(events, "dnd2024.action.spent")
    assert not _of(events, "dnd2024.action.used")
    assert not _of(events, "dnd2024.decision.pending")
    applied = [
        row for row in _of(events, "condition.applied")
        if row.get("condition") == "paralyzed"
        and row.get("target_id") == "player:gm"
    ]
    assert applied
    combat = _state(instance)
    assert combat["enemies"]["dragon-1"]["concentration"]["spell_ref"] == (
        "spell:hold_monster"
    )
    assert combat["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2
    assert combat["legendary_window"] is None
    assert len(_of(events, "dnd2024.turn.advanced")) == 1


def test_legendary_spellcasting_attack_uses_printed_attack_bonus() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_spell_option(
        spell="guiding_bolt", ability="wis", save_dc=None, attack_bonus=7,
    )])])
    _open_window(engine, instance)
    intent = _la_intent(
        instance, option_id="cast", target_id=None,
        extra={"target_ids": ["player:gm"]},
    )
    assert engine.validate_intent(instance, intent)["ok"] is True
    events = _events(engine, instance, intent, Rng([15, 1, 1, 1]))

    attacks = [
        row for row in _of(events, "check.resolved")
        if row.get("kind") == "spell_attack"
    ]
    assert attacks and attacks[0]["modifier_source"] == "statblock"
    assert not _of(events, "dnd2024.action.spent")
    assert not _of(events, "dnd2024.action.used")
    assert _state(instance)["legendary_window"] is None
    assert len(_of(events, "dnd2024.turn.advanced")) == 1


def test_legendary_window_projects_save_and_spell_metadata_and_blockers() -> None:
    from src.rulesets.dnd2024.combat.primitives import SAVE_ACTION_MAX_TARGETS

    engine, instance, _ = _instance()
    enemy = _enemy(options=[
        _save_option(),
        _spell_option(option_id="hold", spell="hold_monster", save_dc=15),
        _spell_option(option_id="no-dc", spell="hold_monster", save_dc=None),
        _spell_option(option_id="no-hit", spell="guiding_bolt", save_dc=None,
                      attack_bonus=None),
        _spell_option(option_id="fear", spell="fear", save_dc=15),
    ])
    _start(engine, instance, [enemy])
    _open_window(engine, instance)
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    by_option = {row["option_id"]: row for row in rows}
    save_row = by_option["thunder"]
    assert save_row["effect_kind"] == "save_action"
    assert save_row["available"] is True and save_row["blocked_reason"] == ""
    assert save_row["targets"]
    assert save_row["area"] == {"shape": "sphere", "size_ft": 10}
    assert save_row["max_targets"] == SAVE_ACTION_MAX_TARGETS

    spell_row = by_option["hold"]
    assert spell_row["effect_kind"] == "spellcasting"
    assert spell_row["available"] is True and spell_row["blocked_reason"] == ""
    assert spell_row["spell"] == "hold_monster"
    assert spell_row["spell_ref"] == "spell:hold_monster"
    assert spell_row["targets"]
    assert spell_row["mode"] == "saving_throw"
    assert "target_side" in spell_row and "target_count" in spell_row
    assert by_option["no-dc"]["blocked_reason"] == "missing_save_dc"
    assert by_option["no-hit"]["blocked_reason"] == "missing_attack_bonus"
    assert by_option["fear"]["blocked_reason"] == "not_automated"

    for option_id, needle in (
        ("no-dc", "no spell save DC"),
        ("no-hit", "no spell attack bonus"),
        ("fear", "not automated"),
    ):
        rejected = engine.validate_intent(instance, _la_intent(
            instance, option_id=option_id, target_id=None,
            extra={"target_ids": ["player:gm"]},
        ))
        assert rejected["ok"] is False and needle in rejected["error"], rejected


def test_a_legendary_caster_without_usable_spell_option_never_opens_a_window() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[
        _spell_option(option_id="no-dc", spell="hold_monster", save_dc=None),
        _spell_option(option_id="fear", spell="fear", save_dc=15),
    ])])
    events = _end_current(engine, instance)
    assert not _of(events, "dnd2024.legendary_window.opened")
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    assert _state(instance).get("legendary_window") is None


def test_automatic_intent_chooses_save_action_and_spellcasting() -> None:
    for option, expected_key in (
        (_save_option(), "target_ids"),
        (_spell_option(spell="hold_monster"), "target_ids"),
    ):
        engine, instance, _ = _instance()
        _start(engine, instance, [_enemy(options=[option])])
        _open_window(engine, instance)
        automatic = engine.next_automatic_intent(instance)
        assert automatic is not None
        assert automatic["type"] == "legendary_action"
        assert automatic["option_id"] == option["id"]
        assert automatic[expected_key] == ["player:gm"]
        assert engine.validate_intent(instance, automatic)["ok"] is True
        events = _events(engine, instance, automatic, Rng([1]))
        assert not _of(events, "dnd2024.decision.pending")
        assert len(_of(events, "dnd2024.turn.advanced")) == 1
        assert _state(instance)["legendary_window"] is None


def test_automatic_legendary_area_spell_uses_a_safe_grid_placement() -> None:
    engine, instance, _ = _instance()
    board = {
        "id": "scene:test-hall", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    _events(engine, instance, {
        "intent_id": "start-grid", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [_enemy(options=[_spell_option(
            option_id="blast", spell="fireball", save_dc=15,
        )])],
        "player_positions": {"gm": 0},
        "board": board,
        "spatial_positions": {
            "player:gm": {"x": 6, "y": 1},
            "enemy:dragon-1": {"x": 1, "y": 1},
        },
    }, Rng([20, 1]))
    _open_window(engine, instance)
    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None
    assert automatic["type"] == "legendary_action"
    assert automatic["option_id"] == "blast"
    assert "area_origin" in automatic
    assert engine.validate_intent(instance, automatic)["ok"] is True
    events = _events(engine, instance, automatic, Rng([2] + [2] * 8))
    damaged = {
        event["target_id"] for event in _of(events, "resource.changed")
        if event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    }
    assert "player:gm" in damaged


def test_automatic_legendary_area_spell_skips_instead_of_hitting_an_ally() -> None:
    engine, instance, _ = _instance()
    board = {
        "id": "scene:test-hall", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    _events(engine, instance, {
        "intent_id": "start-grid", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [
            _enemy(options=[_spell_option(
                option_id="blast", spell="fireball", save_dc=15,
            )]),
            _enemy(enemy_id="ogre-1", name="Ogre", options=None),
        ],
        "player_positions": {"gm": 0},
        "board": board,
        "spatial_positions": {
            "player:gm": {"x": 6, "y": 1},
            "enemy:dragon-1": {"x": 1, "y": 1},
            "enemy:ogre-1": {"x": 5, "y": 1},
        },
    }, Rng([20, 1, 1]))
    _open_window(engine, instance)
    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None and automatic["type"] == "legendary_action.skip"
    assert engine.validate_intent(instance, automatic)["ok"] is True
    events = _events(engine, instance, automatic)
    damaged = {
        event["target_id"] for event in _of(events, "resource.changed")
        if event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    }
    assert "enemy:ogre-1" not in damaged
    assert _state(instance)["legendary_window"] is None
    assert len(_of(events, "dnd2024.turn.advanced")) == 1


def test_theater_area_spell_option_is_legal_and_available_for_gm() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_spell_option(
        option_id="blast", spell="fireball", save_dc=15,
    )])])
    _open_window(engine, instance)
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    row = next(row for row in rows if row["option_id"] == "blast")
    assert row["available"] is True and row["blocked_reason"] == ""
    intent = _la_intent(
        instance, option_id="blast", target_id=None,
        extra={"target_ids": ["player:gm"]},
    )
    assert engine.validate_intent(instance, intent)["ok"] is True


def test_legendary_ally_buff_is_offered_to_gm_and_projects_all_sides() -> None:
    engine, instance, _ = _instance(extra_players=(("ally", "stalwart_guardian", "Mira"),))
    _start(engine, instance, [
        _enemy(options=[_spell_option(option_id="bless", spell="bless", save_dc=None)]),
        _enemy(enemy_id="ogre-1", name="Ogre", options=None, initiative_modifier=-20),
    ])
    _open_window(engine, instance)
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    row = next(row for row in rows if row["option_id"] == "bless")
    assert row["available"] is True and row["blocked_reason"] == ""
    assert row["target_side"] == "ally"
    target_ids = {target["actor_id"] for target in row["targets"]}
    assert {"enemy:ogre-1", "player:gm"} <= target_ids
    intent = _la_intent(
        instance, option_id="bless", target_id=None,
        extra={"target_ids": ["enemy:dragon-1"]},
    )
    assert engine.validate_intent(instance, intent)["ok"] is True


def test_legendary_save_action_heroic_window_holds_advance_until_resolved() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_save_option()])])
    _open_window(engine, instance)
    sheet = instance.get_character_sheet("gm")
    sheet["ruleset_character"]["heroic_inspiration"] = {
        "granted": True, "source": "test",
    }
    instance.set_character_sheet("gm", sheet)
    intent = _la_intent(
        instance, option_id="thunder", target_id=None,
        extra={"target_ids": ["player:gm"]},
    )
    resolved = engine.resolve_intent(instance, intent, Rng([5]))
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    pending = _of(events, "dnd2024.decision.pending")
    assert pending and pending[0]["surface"] == "save_action"
    assert not _of(events, "dnd2024.turn.advanced")
    updated = _of(events, "dnd2024.legendary_window.updated")
    assert updated and updated[-1]["phase"] == "settling"
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    assert _state(instance)["legendary_window"]["phase"] == "settling"
    version = int(ruleset_runtime.state(instance)["version"])
    decided = engine.resolve_intent(instance, {
        "intent_id": "decline-1", "type": "decision.resolve",
        "expected_version": version, "submitted_by": "gm",
        "decision_id": pending[0]["decision_id"], "option": "decline",
    }, Rng([6]))
    assert decided["ok"] is True, decided
    applied = engine.apply_batch(instance, decided["event_batch"])
    assert applied["applied"] is True, applied
    decision_events = decided["event_batch"]["events"]
    assert len(_of(decision_events, "dnd2024.turn.advanced")) == 1
    assert _of(decision_events, "dnd2024.legendary_window.closed")
    assert _state(instance)["legendary_window"] is None
    assert not _state(instance).get("pending_decisions")


def _grant_heroic_inspiration(
    instance: GameInstance, uid: str, *, source: str = "heroic_warrior",
) -> None:
    sheet = copy.deepcopy(instance.get_character_sheet(uid))
    sheet["ruleset_character"]["heroic_inspiration"] = {
        "granted": True,
        "source": source,
    }
    instance.set_character_sheet(uid, sheet)


def _poison_rend(*, dc: int = 18, extra_riders: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "id": "rend-0",
        "name": "Venomous Rend",
        "attack_bonus": 10,
        "damage": [{"dice": "1d4", "type": "slashing"}],
        "range": 5,
        "riders": [
            {
                "kind": "condition",
                "condition": "poisoned",
                "save": {"ability": "con", "dc": dc},
                "duration": "target_turn_end",
            },
            *(extra_riders or []),
        ],
    }


@pytest.mark.parametrize("option", ["decline", "spend"])
def test_legendary_attack_d20_defer_hides_window_and_completes_on_decision(
    option: str,
) -> None:
    engine, instance, _ = _instance(
        extra_players=(("ally", "stalwart_guardian", "Mira"),),
    )
    _start(
        engine, instance,
        [_enemy(attacks=[_poison_rend(dc=16)], options=[_lash()], uses=3)],
        positions={"gm": 0, "ally": 5},
    )
    _grant_heroic_inspiration(instance, "ally")
    _open_window(engine, instance)
    hp_before = engine._actor_view(instance, _state(instance), "player:ally")["hp"]

    # Attack roll 18 hits, damage roll 3, CON save roll 2 fails -> opens deferred check_window.
    paused = _events(
        engine, instance,
        _la_intent(instance, target_id="player:ally"),
        Rng([18, 3, 2]),
    )
    pending = _of(paused, "dnd2024.decision.pending")
    assert len(pending) == 1
    decision = pending[0]
    assert decision["kind"] == "check_window"
    assert decision["surface"] == "saving_throw"
    assert decision["assigned_to"] == "ally"
    assert _state(instance)["legendary_window"]["phase"] == "choosing"
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 3

    # While a blocking check_window is pending, GM must not see legendary options or skip.
    gm_rows = engine.available_intents(instance, "gm")
    assert not [
        row for row in gm_rows
        if row.get("type") in {"legendary_action", "legendary_action.skip"}
    ]
    ally_rows = engine.available_intents(instance, "ally")
    assert any(
        row.get("type") == "decision.resolve"
        and any(
            item.get("decision_id") == decision["decision_id"]
            for item in (row.get("decisions") or [])
        )
        for row in ally_rows
    )

    version = int(ruleset_runtime.state(instance)["version"])
    resolved = _events(
        engine, instance,
        {
            "intent_id": f"resolve-hi-{option}",
            "type": "decision.resolve",
            "expected_version": version,
            "submitted_by": "ally",
            "decision_id": decision["decision_id"],
            "option": option,
        },
        Rng([20] if option == "spend" else []),
    )
    assert len(_of(resolved, "dnd2024.legendary_action.used")) == 1
    assert len(_of(resolved, "dnd2024.legendary_window.closed")) == 1
    assert len(_of(resolved, "dnd2024.turn.advanced")) == 1
    assert not _of(resolved, "dnd2024.legendary_window.updated")
    combat = _state(instance)
    assert combat.get("legendary_window") is None
    assert combat.get("pending_decisions") == []
    assert combat["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2
    ally_after = engine._actor_view(instance, combat, "player:ally")
    assert ally_after["hp"] == hp_before - 3
    hi_flag = instance.get_character_sheet("ally")["ruleset_character"]["heroic_inspiration"]
    if option == "decline":
        assert "poisoned" in ally_after["conditions"]
        assert hi_flag["granted"] is True
    else:
        save_check = next(
            event for event in _of(resolved, "check.resolved")
            if event.get("kind") == "saving_throw"
        )
        assert save_check["natural"] == 20 and save_check["success"] is True
        assert "poisoned" not in ally_after["conditions"]
        assert hi_flag["granted"] is False


def test_legendary_pounce_double_d20_defer_replays_cleanly_without_double_spend() -> None:
    engine, instance, _ = _instance(
        extra_players=(("ally", "stalwart_guardian", "Mira"),),
    )
    attack = _poison_rend(
        dc=16,
        extra_riders=[{
            "kind": "condition",
            "condition": "frightened",
            "save": {"ability": "wis", "dc": 16},
            "duration": "target_turn_end",
        }],
    )
    _start(
        engine, instance,
        [_enemy(
            position=15,
            attacks=[attack],
            options=[_pounce(provokes=False)],
            uses=3,
        )],
        positions={"gm": 0, "ally": 5},
    )
    _grant_heroic_inspiration(instance, "ally")
    _open_window(engine, instance)

    # Pounce moves -10ft into reach, attack hits (18, dmg 4), 1st save fails (2) -> defer #1.
    first_pause = _events(
        engine, instance,
        _la_intent(
            instance, option_id="pounce", target_id="player:ally",
            extra={"distance": -10},
        ),
        Rng([18, 4, 2]),
    )
    first_decision = _of(first_pause, "dnd2024.decision.pending")[0]
    assert first_decision["kind"] == "check_window"
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 3

    # Declining save #1 replays the pounce (must not stall after move), hits save #2 (3) -> defer #2.
    version = int(ruleset_runtime.state(instance)["version"])
    second_pause = _events(
        engine, instance,
        {
            "intent_id": "resolve-hi-1",
            "type": "decision.resolve",
            "expected_version": version,
            "submitted_by": "ally",
            "decision_id": first_decision["decision_id"],
            "option": "decline",
        },
        Rng([3]),
    )
    second_decision = _of(second_pause, "dnd2024.decision.pending")[0]
    assert second_decision["kind"] == "check_window"
    assert not _of(second_pause, "dnd2024.legendary_action.used")
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 3
    assert _state(instance)["legendary_window"]["phase"] == "choosing"

    # Spending Heroic Inspiration on save #2 rerolls 20 -> completes once without double spend.
    version = int(ruleset_runtime.state(instance)["version"])
    finished = _events(
        engine, instance,
        {
            "intent_id": "resolve-hi-2",
            "type": "decision.resolve",
            "expected_version": version,
            "submitted_by": "ally",
            "decision_id": second_decision["decision_id"],
            "option": "spend",
        },
        Rng([20]),
    )
    assert len(_of(finished, "dnd2024.legendary_action.used")) == 1
    assert len(_of(finished, "dnd2024.legendary_window.closed")) == 1
    assert len(_of(finished, "dnd2024.turn.advanced")) == 1
    combat = _state(instance)
    assert combat.get("legendary_window") is None
    assert combat.get("pending_decisions") == []
    assert combat["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2
    assert combat["positions"]["enemy:dragon-1"] == 5
    ally_after = engine._actor_view(instance, combat, "player:ally")
    assert "poisoned" in ally_after["conditions"]
    assert "frightened" not in ally_after["conditions"]


def test_heroic_transfer_decision_does_not_block_or_stall_legendary_action() -> None:
    from src.rulesets.dnd2024.combat.heroic_windows import HEROIC_TRANSFER_DECISION

    engine, instance, _ = _instance(
        extra_players=(("ally", "stalwart_guardian", "Mira"),),
    )
    _start(
        engine, instance,
        [_enemy(options=[_lash(), _pounce(provokes=True)], uses=3)],
        positions={"gm": 0, "ally": 5},
    )
    transfer_decision = {
        "decision_id": "heroic-transfer:test-1",
        "kind": HEROIC_TRANSFER_DECISION,
        "owner_id": "ally",
        "assigned_to": "ally",
        "eligible_target_ids": ["gm"],
        "options": ["gm", "decline"],
        "source": "species:human:resourceful",
    }
    _state(instance)["pending_decisions"].append(dict(transfer_decision))
    _open_window(engine, instance)

    # Non-blocking transfer must not hide legendary window actions from GM.
    gm_rows = engine.available_intents(instance, "gm")
    assert any(row.get("type") == "legendary_action" for row in gm_rows)
    assert any(row.get("type") == "legendary_action.skip" for row in gm_rows)

    events = _events(
        engine, instance,
        _la_intent(instance, option_id="lash", target_id="player:ally"),
        Rng([18, 2]),
    )
    assert not _of(events, "dnd2024.legendary_window.updated")
    assert len(_of(events, "dnd2024.legendary_window.closed")) == 1
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    combat = _state(instance)
    assert combat.get("legendary_window") is None
    assert [
        item["decision_id"] for item in combat.get("pending_decisions", [])
    ] == ["heroic-transfer:test-1"]


def test_heroic_transfer_decision_does_not_stall_oa_settling_resume() -> None:
    from src.rulesets.dnd2024.combat.heroic_windows import HEROIC_TRANSFER_DECISION

    engine, instance, _ = _instance(
        extra_players=(("ally", "stalwart_guardian", "Mira"),),
    )
    _start(
        engine, instance,
        [_enemy(position=5, options=[_pounce(provokes=True)], uses=3)],
        positions={"gm": 0, "ally": 15},
    )
    _state(instance)["pending_decisions"].append({
        "decision_id": "heroic-transfer:test-2",
        "kind": HEROIC_TRANSFER_DECISION,
        "owner_id": "ally",
        "assigned_to": "ally",
        "eligible_target_ids": ["gm"],
        "options": ["gm", "decline"],
        "source": "species:human:resourceful",
    })
    _open_window(engine, instance)

    # Moving away from player:gm toward player:ally triggers an OA while transfer is pending.
    paused = _events(
        engine, instance,
        _la_intent(
            instance, option_id="pounce", target_id="player:ally",
            extra={"distance": 10},
        ),
        Rng([18, 2]),
    )
    oa = _of(paused, "dnd2024.decision.pending")[0]
    assert oa["kind"] == "opportunity_attack"
    assert _state(instance)["legendary_window"]["phase"] == "settling"

    version = int(ruleset_runtime.state(instance)["version"])
    resumed = _events(
        engine, instance,
        {
            "intent_id": "resolve-oa-with-transfer",
            "type": "decision.resolve",
            "expected_version": version,
            "submitted_by": "gm",
            "decision_id": oa["decision_id"],
            "option": "decline",
        },
        Rng([18, 3]),
    )
    assert len(_of(resumed, "dnd2024.legendary_window.closed")) == 1
    assert len(_of(resumed, "dnd2024.turn.advanced")) == 1
    combat = _state(instance)
    assert combat.get("legendary_window") is None
    assert [
        item["decision_id"] for item in combat.get("pending_decisions", [])
    ] == ["heroic-transfer:test-2"]


@pytest.mark.parametrize("option", ["decline", "spend"])
def test_legendary_spellcasting_fireball_d20_defer_hides_window_and_completes(
    option: str,
) -> None:
    engine, instance, _ = _instance(
        extra_players=(("ally", "stalwart_guardian", "Mira"),),
    )
    _start(
        engine, instance,
        [_enemy(position=0, options=[_spell_option(
            option_id="blast", spell="fireball", save_dc=16,
        )], uses=3)],
        positions={"gm": 0, "ally": 60},
    )
    _grant_heroic_inspiration(instance, "ally")
    _open_window(engine, instance)
    hp_before = engine._actor_view(instance, _state(instance), "player:ally")["hp"]

    # Shared 8d6 damage rolls eight 1s (= 8 fire damage); ally DEX save rolls 2 -> fails -> d20_defer.
    paused = _events(
        engine, instance,
        _la_intent(
            instance, option_id="blast", target_id=None,
            extra={"target_ids": ["player:ally"]},
        ),
        Rng([1] * 8 + [2]),
    )
    pending = _of(paused, "dnd2024.decision.pending")
    assert len(pending) == 1
    decision = pending[0]
    assert decision["kind"] == "check_window"
    assert decision["surface"] == "saving_throw"
    assert decision["assigned_to"] == "ally"
    assert _state(instance)["legendary_window"]["phase"] == "choosing"
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 3

    gm_rows = engine.available_intents(instance, "gm")
    assert not [
        row for row in gm_rows
        if row.get("type") in {"legendary_action", "legendary_action.skip"}
    ]

    version = int(ruleset_runtime.state(instance)["version"])
    resolved = _events(
        engine, instance,
        {
            "intent_id": f"resolve-fireball-{option}",
            "type": "decision.resolve",
            "expected_version": version,
            "submitted_by": "ally",
            "decision_id": decision["decision_id"],
            "option": option,
        },
        Rng([20] if option == "spend" else []),
    )
    assert len(_of(resolved, "dnd2024.legendary_action.used")) == 1
    assert len(_of(resolved, "dnd2024.legendary_window.closed")) == 1
    assert len(_of(resolved, "dnd2024.turn.advanced")) == 1
    combat = _state(instance)
    assert combat.get("legendary_window") is None
    assert combat.get("pending_decisions") == []
    assert combat["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2
    ally_after = engine._actor_view(instance, combat, "player:ally")
    expected_damage = 8 if option == "decline" else 4
    assert ally_after["hp"] == hp_before - expected_damage
    hi_flag = instance.get_character_sheet("ally")["ruleset_character"]["heroic_inspiration"]
    assert hi_flag["granted"] is (option == "decline")


@pytest.mark.parametrize("option", ["decline", "spend"])
def test_legendary_spellcasting_fire_bolt_concentration_window_completes(
    option: str,
) -> None:
    engine, instance, _ = _instance(
        extra_players=(("ally", "kindly_bulwark", "Mira"),),
    )
    _start(
        engine, instance,
        [_enemy(position=60, options=[_spell_option(
            option_id="bolt", spell="fire_bolt", ability="int",
            save_dc=None, attack_bonus=10,
        )], uses=3)],
        positions={"gm": 0, "ally": 30},
        rng_values=[20, 10, 1],
    )
    # sorted(instance.players) is ["ally", "gm"], so ally (rolled 20) acts first.
    assert _state(instance)["initiative"][_state(instance)["turn_index"]] == "player:ally"
    version = int(ruleset_runtime.state(instance)["version"])
    _events(
        engine, instance,
        {
            "intent_id": "ally-bless",
            "type": "cast_spell",
            "expected_version": version,
            "submitted_by": "ally",
            "actor_id": "player:ally",
            "spell_ref": "spell:bless",
            "slot_level": 1,
            "target_ids": ["player:ally"],
        },
        Rng([]),
    )
    assert instance.get_character_sheet("ally")["ruleset_character"]["spellcasting"]["class"]["concentration"] is not None
    _grant_heroic_inspiration(instance, "ally")
    _open_window(engine, instance)
    hp_before = engine._actor_view(instance, _state(instance), "player:ally")["hp"]

    # Fire Bolt hits (18), deals 4 fire damage, ally concentration CON save rolls 1 (+1 bless die) -> fails -> check_window.
    paused = _events(
        engine, instance,
        _la_intent(
            instance, option_id="bolt", target_id=None,
            extra={"target_ids": ["player:ally"]},
        ),
        Rng([18, 4, 1, 1]),
    )
    pending = _of(paused, "dnd2024.decision.pending")
    assert len(pending) == 1
    decision = pending[0]
    assert decision["kind"] == "check_window"
    assert decision["surface"] == "concentration"
    assert decision["assigned_to"] == "ally"
    assert _state(instance)["legendary_window"]["phase"] == "settling"
    assert _state(instance)["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2

    gm_rows = engine.available_intents(instance, "gm")
    assert not [
        row for row in gm_rows
        if row.get("type") in {"legendary_action", "legendary_action.skip"}
    ]

    version = int(ruleset_runtime.state(instance)["version"])
    resolved = _events(
        engine, instance,
        {
            "intent_id": f"resolve-firebolt-{option}",
            "type": "decision.resolve",
            "expected_version": version,
            "submitted_by": "ally",
            "decision_id": decision["decision_id"],
            "option": option,
        },
        Rng([20] if option == "spend" else []),
    )
    assert len(_of(resolved, "dnd2024.legendary_window.closed")) == 1
    assert len(_of(resolved, "dnd2024.turn.advanced")) == 1
    combat = _state(instance)
    assert combat.get("legendary_window") is None
    assert combat.get("pending_decisions") == []
    assert combat["legendary_actions"]["enemy:dragon-1"]["uses_left"] == 2
    ally_after = engine._actor_view(instance, combat, "player:ally")
    assert ally_after["hp"] == hp_before - 4
    conc = instance.get_character_sheet("ally")["ruleset_character"]["spellcasting"]["class"]["concentration"]
    if option == "decline":
        assert conc is None
    else:
        assert conc is not None
    hi_flag = instance.get_character_sheet("ally")["ruleset_character"]["heroic_inspiration"]
    assert hi_flag["granted"] is (option == "decline")


def test_theater_face_origin_settled_area_spell_probe_is_available_and_valid() -> None:
    engine, instance, _ = _instance()
    _start(engine, instance, [_enemy(options=[_spell_option(
        option_id="wave", spell="thunderwave", save_dc=15,
    )])])
    _open_window(engine, instance)
    rows = [
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "legendary_action"
    ]
    row = next(row for row in rows if row["option_id"] == "wave")
    assert row["available"] is True and row["blocked_reason"] == ""
    automatic = engine.next_automatic_intent(instance)
    assert automatic is not None
    assert automatic["type"] == "legendary_action"
    assert automatic["option_id"] == "wave"
    assert "target_ids" not in automatic
    assert engine.validate_intent(instance, automatic)["ok"] is True
    events = _events(engine, instance, automatic, Rng([2, 2, 1]))
    assert len(_of(events, "dnd2024.legendary_action.used")) == 1
    assert len(_of(events, "dnd2024.turn.advanced")) == 1
    assert _state(instance)["legendary_window"] is None
