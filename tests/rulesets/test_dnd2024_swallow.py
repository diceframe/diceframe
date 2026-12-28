"""S0-MM19: a swallower holds a creature inside itself (GAP-121).

The SRD swallow clauses are one relationship with several clocks: the target
must already be Grappled by the swallower, Loses Grappled and gains
Blinded/Restrained plus Total Cover, takes declared damage on a turn edge,
may be regurgitated by a single-turn damage threshold, and can crawl out of a
dead swallower's corpse by spending movement.  These tests drive those clauses
through the real engine.
"""

from __future__ import annotations

from dataclasses import dataclass

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.line_of_effect import within_line_of_effect
from src.rulesets.dnd2024.combat.swallows import (
    swallow_blocked_attack,
    swallow_blocks_teleport,
    swallow_boundary,
    swallow_of,
    swallow_total_cover_row,
    swallowed_by,
)
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


class OpenD20Rng:
    """Hit on d20s, roll 4 on damage dice; enough for low-HP test targets."""

    def randint(self, minimum: int, maximum: int) -> int:
        if minimum == 1 and maximum == 20:
            return 20
        return min(maximum, max(minimum, 4))


def _character(runtime: Dnd2024Runtime, preset_id: str, name: str) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
    character = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": name},
    )
    # Soldier grants Savage Attacker; its hit window would hold the damage
    # these tests assert on directly.
    feats = character["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    return character


def _instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-swallow", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _swallow_action(**overrides) -> dict:
    action = {
        "id": "swallow-0", "name": "Swallow", "kind": "swallow",
        "cost": "bonus_action", "ability": "dex", "dc": 18,
        "max_target_size": "large", "swallow_max_size": "large",
        "capacity": 1, "conditions": ["blinded", "restrained"],
        "tick": [{"dice": "6d6", "type": "acid"}],
        "tick_at": "swallower_turn_start",
        "tick_once": False, "disgorge_after_tick": False,
        "damage_threshold": 30,
        "regurgitate_save": {"ability": "con", "dc": 14},
        "regurgitate_distance_ft": 10,
        "corpse_escape_movement_ft": 15,
        "blocks_attack": None, "cant_teleport": False,
    }
    action.update(overrides)
    return action


def _bite_attack(*, rid: str = "bite-0") -> dict:
    return {
        "id": rid, "name": "Bite", "attack_bonus": 30,
        "damage": [{"dice": "1d4", "type": "piercing"}],
        "range": 5, "long_range": 5,
        "riders": [{
            "kind": "grapple", "escape_dc": 16, "max_target_size": "large",
        }],
    }


def _monster(
    *,
    enemy_id: str = "behir-1",
    actions: list[dict] | None = None,
    attacks: list[dict] | None = None,
    hp: int = 100,
    size: str = "large",
    initiative_modifier: int = 10,
) -> dict:
    return {
        "id": enemy_id, "name": enemy_id.title(), "hp": hp, "armor_class": 12,
        "speed": 40, "position": 5,
        "initiative_modifier": initiative_modifier, "size": size,
        "abilities": {"str": 18, "dex": 12, "con": 16, "int": 4, "wis": 10, "cha": 6},
        "saving_throws": {},
        "attacks": attacks if attacks is not None else [_bite_attack()],
        "actions": actions if actions is not None else [_swallow_action()],
    }


def _events(engine, instance, intent: dict, rng) -> list[dict]:
    if isinstance(rng, list):
        rng = SequenceRng(list(rng))
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _version(instance) -> int:
    return int(ruleset_runtime.state(instance)["version"])


def _start(engine, instance, *enemies: dict, rolls: list[int] | None = None) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": "start-1", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": list(enemies) if enemies else [_monster()],
    }, list(rolls if rolls is not None else [1, 20]))


def _end_turn(engine, instance, actor_id: str, rolls: list[int] | None = None) -> list[dict]:
    return _events(engine, instance, {
        "intent_id": f"end-{actor_id}-{_version(instance)}", "type": "end_turn",
        "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": actor_id,
    }, SequenceRng(list(rolls or [])))


def _bite(engine, instance, actor_id: str = "enemy:behir-1", target_id: str = "player:gm") -> list[dict]:
    return _events(engine, instance, {
        "intent_id": f"bite-{_version(instance)}", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": actor_id, "target_id": target_id, "attack_id": "bite-0",
    }, [15, 1])


def _swallow(
    engine, instance, *, actor_id: str = "enemy:behir-1",
    target_id: str = "player:gm", action_id: str = "swallow-0",
    rolls: list[int] | None = None,
) -> dict:
    rng = SequenceRng(list(rolls if rolls is not None else [1]))
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"swallow-{_version(instance)}", "type": "swallow",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": actor_id, "target_id": target_id, "action_id": action_id,
    }, rng)
    if not resolved["ok"]:
        return resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _player_conditions(instance) -> dict:
    return instance.players["gm"]["character_sheet"]["ruleset_character"].get("conditions") or {}


def test_behir_swallows_a_grappled_target_and_opens_the_ledger() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _bite(engine, instance)
    assert "player:gm" in _combat(instance).get("grapples", {})

    resolved = _swallow(engine, instance)
    assert resolved["ok"] is True, resolved
    swallow = swallow_of(_combat(instance), "player:gm")
    assert swallow is not None
    assert swallow["by"] == "enemy:behir-1"
    assert swallow["state"] == "active"
    assert swallow["conditions"] == ["blinded", "restrained"]
    assert swallow["tick"] == [{"dice": "6d6", "type": "acid"}]
    assert swallow["damage_threshold"] == 30
    assert swallow["corpse_escape_movement_ft"] == 15
    assert "player:gm" not in _combat(instance).get("grapples", {})
    conditions = _player_conditions(instance)
    assert "grappled" not in conditions
    assert conditions["blinded"]["duration"] == "until_swallow_ends"
    assert conditions["blinded"]["source_actor_id"] == "enemy:behir-1"
    assert conditions["restrained"]["duration"] == "until_swallow_ends"
    types = [event["type"] for event in resolved["event_batch"]["events"]]
    assert "dnd2024.swallowed" in types
    assert "condition.removed" in types


def test_automatic_monster_uses_swallow_after_its_grappling_attack() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _bite(engine, instance)
    action = engine.next_automatic_intent(instance)
    assert action is not None
    assert action["type"] == "swallow"
    assert action["target_id"] == "player:gm"
    assert action["action_id"] == "swallow-0"
    _events(engine, instance, action, [1])
    assert swallow_of(_combat(instance), "player:gm") is not None


def test_swallow_requires_a_grapple_by_this_creature() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    resolved = _swallow(engine, instance)
    assert resolved["ok"] is False
    assert "Grappled by this creature" in str(resolved.get("error"))
    # 目标被擒抱后吞下成功；动作预算/槽位用尽后第二次被拒。
    _bite(engine, instance)
    assert _swallow(engine, instance)["ok"] is True
    again = _swallow(engine, instance)
    assert again["ok"] is False


def test_behir_acid_ticks_at_the_start_of_its_turn() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    _bite(engine, instance)
    assert _swallow(engine, instance)["ok"] is True
    _end_turn(engine, instance, "enemy:behir-1")
    events = _end_turn(engine, instance, "player:gm", [1, 1, 1, 1, 1, 1])
    ticks = [
        event for event in events
        if event.get("type") == "resource.changed"
        and event.get("source_actor_id") == "enemy:behir-1"
        and event.get("target_id") == "player:gm"
    ]
    assert len(ticks) == 1
    assert ticks[0]["damage_type"] == "acid"
    assert ticks[0]["delta"] == -6


def _toad_enemy() -> dict:
    action = _swallow_action(
        cost="action", ability=None, dc=None, max_target_size="medium",
        swallow_max_size="medium", tick=[{"dice": "3d6", "type": "acid"}],
        tick_at="swallower_turn_end", damage_threshold=None,
        regurgitate_save=None, regurgitate_distance_ft=None,
        corpse_escape_movement_ft=5, blocks_attack="bite-0",
    )
    return _monster(enemy_id="toad-1", actions=[action], size="large")


def test_giant_toad_ticks_at_turn_end_and_blocks_bite_while_swallowing() -> None:
    engine, instance = _instance()
    _start(engine, instance, _toad_enemy())
    _bite(engine, instance, actor_id="enemy:toad-1")
    _end_turn(engine, instance, "enemy:toad-1")
    _end_turn(engine, instance, "player:gm")
    swallowed = _swallow(engine, instance, actor_id="enemy:toad-1", rolls=[])
    assert swallowed["ok"] is True, swallowed
    end = _end_turn(engine, instance, "enemy:toad-1", [1, 1, 1])
    ticks = [
        event for event in end
        if event.get("type") == "resource.changed"
        and event.get("source_actor_id") == "enemy:toad-1"
    ]
    assert len(ticks) == 1
    assert ticks[0]["delta"] == -3
    _end_turn(engine, instance, "player:gm")
    rows = engine.available_intents(instance, "enemy:toad-1")
    weapons = [
        weapon.get("id")
        for row in rows
        if row.get("type") == "attack" and row.get("actor_id") == "enemy:toad-1"
        for weapon in row.get("weapons") or []
    ]
    assert "bite-0" not in weapons
    blocked = engine.resolve_intent(instance, {
        "intent_id": "bite-after-swallow", "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "enemy:toad-1", "target_id": "player:gm",
        "attack_id": "bite-0",
    }, SequenceRng([15]))
    assert blocked["ok"] is False
    assert "swallowing" in str(blocked.get("error"))


def test_giant_frog_single_tick_then_disgorges() -> None:
    engine, instance = _instance()
    # 原表 Small or smaller；预设角色是 Medium，这里只改体型门验证
    # “下个回合末单次 tick + 未杀即吐出”的机制，体型门由目录断言覆盖。
    frog_action = _swallow_action(
        cost="action", ability=None, dc=None, max_target_size="medium",
        swallow_max_size="medium", tick=[{"dice": "2d4", "type": "acid"}],
        tick_at="swallower_next_turn_end", tick_once=True,
        disgorge_after_tick=True, damage_threshold=None,
        regurgitate_save=None, regurgitate_distance_ft=None,
        corpse_escape_movement_ft=5, blocks_attack="bite-0",
    )
    frog = _monster(enemy_id="frog-1", actions=[frog_action], size="medium")
    _start(engine, instance, frog)
    _bite(engine, instance, actor_id="enemy:frog-1")
    _end_turn(engine, instance, "enemy:frog-1")
    _end_turn(engine, instance, "player:gm")
    assert _swallow(engine, instance, actor_id="enemy:frog-1", rolls=[])["ok"] is True
    # 同一次吞下的当回合末不触发“frog 的下个回合末”。
    same_turn = _end_turn(engine, instance, "enemy:frog-1")
    assert not any(
        event.get("type") == "resource.changed" and event.get("target_id") == "player:gm"
        for event in same_turn
    )
    _end_turn(engine, instance, "player:gm")
    next_frog = _end_turn(engine, instance, "enemy:frog-1", [1, 1])
    assert any(
        event.get("type") == "resource.changed" and event.get("delta") == -2
        for event in next_frog
    )
    assert swallow_of(_combat(instance), "player:gm") is None
    conditions = _player_conditions(instance)
    assert "blinded" not in conditions and "restrained" not in conditions
    assert "prone" in conditions


def _player_strike(engine, instance, target_id: str, intent_id: str) -> list[dict]:
    player = engine._actor_view(instance, _combat(instance), "player:gm")
    weapon = engine._available_attacks(player)[0]
    return _events(engine, instance, {
        "intent_id": intent_id, "type": "attack",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm", "target_id": target_id,
        "weapon_ref": str(weapon.get("weapon_ref") or weapon.get("id") or ""),
    }, OpenD20Rng())


def test_swallower_death_opens_corpse_escape_and_removes_restrained() -> None:
    engine, instance = _instance()
    dummy = _monster(
        enemy_id="dummy-1", hp=5, attacks=[], actions=[], initiative_modifier=-10,
    )
    _start(engine, instance, _monster(hp=1), dummy, rolls=[1, 20, 1])
    _bite(engine, instance)
    assert _swallow(engine, instance)["ok"] is True
    _end_turn(engine, instance, "enemy:behir-1")
    # 吞人者还活着时不能从尸体里爬出。
    alive_escape = engine.resolve_intent(instance, {
        "intent_id": "escape-while-alive", "type": "swallow_escape",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm",
    }, SequenceRng([]))
    assert alive_escape["ok"] is False
    assert swallow_of(_combat(instance), "player:gm")["state"] == "active"
    _player_strike(engine, instance, "enemy:behir-1", "strike-swallower")
    record = swallow_of(_combat(instance), "player:gm")
    assert record is not None and record["state"] == "corpse"
    conditions = _player_conditions(instance)
    assert "restrained" not in conditions
    assert "blinded" in conditions
    # 吞人者未死时不能爬出；死亡后进入 corpse 态。玩家这一回合开始于
    # Restrained 生效时，速度已被记成 0；下个自己的回合恢复移动后爬出，
    # 花 15 尺移动离开并倒地。
    _end_turn(engine, instance, "player:gm")
    _end_turn(engine, instance, "enemy:dummy-1")
    escaped = _events(engine, instance, {
        "intent_id": "corpse-escape", "type": "swallow_escape",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": "player:gm",
    }, SequenceRng([]))
    assert any(
        event.get("type") == "dnd2024.position.changed"
        and event.get("movement_cost") == 15
        for event in escaped
    )
    assert swallow_of(_combat(instance), "player:gm") is None
    assert "blinded" not in _player_conditions(instance)
    assert "prone" in _player_conditions(instance)


def test_damage_threshold_regurgitates_all_swallowed() -> None:
    engine, instance = _instance()
    action = _swallow_action(
        damage_threshold=1,
        regurgitate_save={"ability": "con", "dc": 30},
    )
    _start(engine, instance, _monster(hp=100, actions=[action]))
    _bite(engine, instance)
    assert _swallow(engine, instance)["ok"] is True
    _end_turn(engine, instance, "enemy:behir-1")
    _player_strike(engine, instance, "enemy:behir-1", "stab-swallower")
    record = swallow_of(_combat(instance), "player:gm")
    assert record is not None and record["turn_damage"] >= 1
    ended = _end_turn(engine, instance, "player:gm", [1])
    assert any(
        event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
        and event.get("actor_id") == "enemy:behir-1"
        and event.get("success") is False
        for event in ended
    )
    assert swallow_of(_combat(instance), "player:gm") is None
    conditions = _player_conditions(instance)
    assert "blinded" not in conditions and "restrained" not in conditions
    assert "prone" in conditions


def test_swallow_total_cover_is_a_closed_boundary_for_direct_and_area() -> None:
    combat = {"swallows": {"player:gm": {"by": "enemy:behir-1", "state": "active"}}}
    assert swallowed_by(combat, "player:gm") == "enemy:behir-1"
    assert swallow_boundary(combat, "player:gm", "player:other") == "enemy:behir-1"
    assert swallow_boundary(combat, "player:other", "player:gm") == "enemy:behir-1"
    # The swallower and co-swallowed creatures are not outside the boundary.
    assert swallow_boundary(combat, "player:gm", "enemy:behir-1") == ""
    assert swallow_total_cover_row(
        combat, "player:other", "player:gm",
    )["level"] == "total"
    zone = {
        "caster_id": "player:other",
        "origin_point": {"x": 0.0, "y": 0.0},
    }
    assert within_line_of_effect(
        combat, zone, ["player:gm", "player:other"],
    ) == ["player:other"]
    combat["swallows"]["player:gm"]["cant_teleport"] = True
    assert swallow_blocks_teleport(combat, "player:gm") is True
    assert swallow_blocks_teleport(combat, "player:other") is False
    assert swallow_blocked_attack(
        combat, "enemy:behir-1", {"id": "bite-0"},
    ) is False
