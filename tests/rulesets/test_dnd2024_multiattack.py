"""S0-MM3b: one Multiattack action, N attacks, one action spent."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.monsters.catalog import MonsterCatalog, cr_value
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

CATALOG = (
    Path(__file__).resolve().parents[2]
    / "templates/rulesets/dnd2024_srd/content/monster_catalogs/srd_monsters.json"
)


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
        game_key=("test", "dnd2024-multiattack", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _attack(attack_id: str, name: str, *, bonus: int = 30, damage: str = "1d6", kind: str = "piercing",
            range_ft: int = 5, long_range: int | None = None, **extra) -> dict:
    return {
        "id": attack_id, "name": name, "attack_bonus": bonus,
        "damage": [{"dice": damage, "type": kind}],
        "range": range_ft, "long_range": long_range or range_ft,
        **extra,
    }


def _enemy(attacks: list[dict], actions: list[dict], *, action_id: str = "multiattack-0",
           reaction: bool = False) -> dict:
    return {
        "id": "beast-1", "name": "Beast", "hp": 60, "armor_class": 12,
        "speed": 40, "position": 5, "initiative_modifier": 10, "size": "large",
        "abilities": {"str": 16, "dex": 12, "con": 14, "int": 3, "wis": 12, "cha": 6},
        "saving_throws": {},
        "attacks": attacks,
        "actions": actions,
        "proficiency_bonus": 2,
        **({"reactions": [{"id": "parry", "kind": "ac_bonus", "bonus": "proficiency"}]}
           if reaction else {}),
    }


def _events(engine, instance, intent: dict, rng) -> list[dict]:
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _start(engine, instance, enemy: dict) -> list[dict]:
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    return _events(engine, instance, intent, SequenceRng([1, 20]))


def _next_turn(engine, instance, actor_id: str) -> None:
    """Close the turn and come back round to ``actor_id``.

    新一轮才恢复动作经济，所以"同一只怪下一轮再试"不能用同一轮里的第二次
    意图来伪造。
    """

    for _ in range(12):
        state = ruleset_runtime.state(instance)
        combat = state["combat"]
        current = str(combat["initiative"][combat["turn_index"]])
        _events(engine, instance, {
            "intent_id": f"end-{state['version']}", "type": "end_turn",
            "expected_version": int(state["version"]), "submitted_by": "gm",
            "actor_id": current,
        }, SequenceRng([1]))
        state = ruleset_runtime.state(instance)
        combat = state["combat"]
        if str(combat["initiative"][combat["turn_index"]]) == actor_id:
            return
    raise AssertionError("the requested actor never got a turn")


def _multiattack(engine, instance, *, rolls: list[int], choice: str | None = None,
                 intent_id: str = "multi-1", target_ids: list[str] | None = None,
                 extra: dict | None = None) -> list[dict]:
    intent: dict = {
        "intent_id": intent_id, "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
    }
    if choice is not None:
        intent["choice"] = choice
    if target_ids is not None:
        intent["target_ids"] = target_ids
    if extra:
        intent.update(extra)
    return _events(engine, instance, intent, SequenceRng(rolls))


def _of_type(events: list[dict], kind: str) -> list[dict]:
    return [event for event in events if event.get("type") == kind]


def _hits(events: list[dict]) -> list[dict]:
    return [
        event for event in _of_type(events, "resource.changed")
        if event.get("resource") == "hp" and event.get("target_id") == "player:gm"
    ]


def _player_hp(instance) -> int:
    sheet = instance.players["gm"]["character_sheet"]["ruleset_character"]
    return int(sheet["resources"]["hp"])


# 1. repeat -----------------------------------------------------------------


def test_repeat_makes_one_intent_into_three_attacks() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "rend-0", "count": 3}}],
    ))
    before = _player_hp(instance)

    events = _multiattack(engine, instance, rolls=[15, 2, 15, 2, 15, 2])

    assert len([row for row in _of_type(events, "check.resolved") if row["kind"] == "attack"]) == 3
    assert len(_hits(events)) == 3
    assert before - _player_hp(instance) == sum(row["amount"] for row in _hits(events))
    # 一次动作：动作位只被扣一次，剩余攻击额度归零。
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 0
    assert economy["attacks_remaining"] == 0


def test_gm_available_intents_exposes_enemy_multiattack() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "rend-0", "count": 2}}],
    ))

    entry = next(
        item for item in engine.available_intents(instance, "gm")
        if item["type"] == "multiattack"
    )

    assert entry["actor_id"] == "enemy:beast-1"
    assert entry["action_id"] == "multiattack-0"
    assert [target["actor_id"] for target in entry["targets"]] == ["player:gm"]


def test_repeat_costs_exactly_one_action() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "rend-0", "count": 2}}],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2, 15, 2])

    spent = _of_type(events, "dnd2024.attack.spent")
    assert [row["resource"] for row in spent] == ["action", "action"]
    # 第二次攻击不是"又花了一个动作"：它从第一次开出的额度里扣。
    assert spent[0]["attacks_per_action"] == 2
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 0


# 2. combo ------------------------------------------------------------------


def test_combo_uses_each_attack_own_profile() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [
            _attack("bite-0", "Bite", bonus=30, damage="1d6", kind="piercing"),
            _attack("claw-0", "Claw", bonus=30, damage="1d8", kind="slashing"),
        ],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [{"attack_id": "bite-0", "count": 1},
                    {"attack_id": "claw-0", "count": 1}]}],
    ))

    events = _multiattack(engine, instance, rolls=[15, 4, 15, 6])

    hits = _hits(events)
    assert [(row["damage_type"], row["amount"]) for row in hits] == [
        ("piercing", 4), ("slashing", 6),
    ]


# 3. choice -----------------------------------------------------------------


def test_choice_resolves_only_the_branch_that_was_named() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw"), _attack("flame-0", "Hurl Flame", kind="fire")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "choice": [
              {"label": "claws", "parts": [{"attack_id": "claw-0", "count": 2}]},
              {"label": "flame", "parts": [{"attack_id": "flame-0", "count": 1}]},
          ]}],
    ))

    events = _multiattack(engine, instance, choice="flame", rolls=[15, 5])

    hits = _hits(events)
    assert len(hits) == 1
    assert hits[0]["damage_type"] == "fire"


def test_choice_without_a_branch_is_refused() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "choice": [
              {"label": "one", "parts": [{"attack_id": "claw-0", "count": 1}]},
              {"label": "two", "parts": [{"attack_id": "claw-0", "count": 2}]},
          ]}],
    ))
    intent = {
        "intent_id": "multi-1", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
        "choice": "three",
    }

    resolved = engine.resolve_intent(instance, intent, SequenceRng([15]))

    assert resolved["ok"] is False


# 4. 引用解析失败 ------------------------------------------------------------


def test_an_unknown_attack_reference_is_refused() -> None:
    engine, instance = _instance()

    # S0-MM5 修复后，引用在**加载期**就核对：一只"招牌动作永远打不出来"的怪
    # 不该进战斗，更不该进目录。
    with pytest.raises(Exception):
        _start(engine, instance, _enemy(
            [_attack("claw-0", "Claw")],
            [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
              "repeat": {"attack_id": "ghost-0", "count": 2}}],
        ))


# 5. 别名限定在生物内 --------------------------------------------------------


def test_an_alias_resolves_inside_the_creature_only() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw", aliases=["Rend"])],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "rend", "count": 2}}],
    ))

    events = _multiattack(engine, instance, rolls=[15, 3, 15, 3])

    assert len(_hits(events)) == 2


def test_a_name_match_is_case_insensitive_but_stays_local() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("bite-0", "Bite"), _attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "claw", "count": 1}}],
    ))

    events = _multiattack(engine, instance, rolls=[15, 3])

    assert [row["damage_type"] for row in _hits(events)] == ["piercing"]


# 6. 原子性 ------------------------------------------------------------------


def test_a_part_out_of_range_rejects_the_whole_intent() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [
            _attack("claw-0", "Claw"),
            _attack("spit-0", "Spit", range_ft=5, long_range=10),
        ],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [{"attack_id": "claw-0", "count": 1},
                    {"attack_id": "spit-0", "count": 1}]}],
    ))
    # 玩家在 0，野兽在 5：Spit 的 10 尺够，把野兽挪远一点让它不够。
    ruleset_runtime.state(instance)["combat"]["positions"]["enemy:beast-1"] = 40
    before = _player_hp(instance)
    intent = {
        "intent_id": "multi-1", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
    }

    resolved = engine.resolve_intent(instance, intent, SequenceRng([15, 3, 15, 3]))

    assert resolved["ok"] is False
    assert "out of range" in str(resolved["error"])
    # 整批没有落地：第一击也没打出来，动作还在。
    assert _player_hp(instance) == before
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1


def test_a_defeated_target_stops_the_remaining_attacks() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("rend-0", "Rend", damage="100")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "rend-0", "count": 3}}],
    ))

    events = _multiattack(engine, instance, rolls=[15, 1])

    truncated = _of_type(events, "dnd2024.multiattack.truncated")
    assert [(row["reason"], row["attacks_made"], row["attacks_left"]) for row in truncated] == [
        ("target_defeated", 1, 2),
    ]


# 契约 -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "action",
    [
        {"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack"},
        {"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
         "repeat": {"attack_id": "claw-0", "count": 2},
         "combo": [{"attack_id": "claw-0", "count": 1}]},
        {"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
         "repeat": {"attack_id": "claw-0", "count": 11}},
        {"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
         "choice": [{"label": "only", "parts": [{"attack_id": "claw-0", "count": 1}]}]},
        {"id": "multiattack-0", "name": "Multiattack", "kind": "save_action"},
        {"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
         "repeat": {"attack_id": "claw-0", "count": 2}, "surprise": 1},
    ],
)
def test_a_malformed_multiattack_action_is_refused(action: dict) -> None:
    engine, instance = _instance()
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [_enemy([_attack("claw-0", "Claw")], [action])],
    }

    resolved = engine.resolve_intent(instance, intent, SequenceRng([1, 20]))

    assert resolved["ok"] is False


def test_the_catalog_multiattacks_all_resolve() -> None:
    catalog = MonsterCatalog(json.loads(CATALOG.read_text(encoding="utf-8")))

    repeats = 0
    combos = 0
    # 同 `test_dnd2024_attack_riders`：这批数字描述 CR 0–1 档，目录已扩到 CR 4。
    for entry in [row for row in catalog.all() if float(cr_value(row["cr"])) <= 1]:
        attack_ids = {attack["id"] for attack in entry["attacks"]}
        for action in entry.get("actions") or []:
            parts = [action["repeat"]] if "repeat" in action else action.get("combo") or []
            for part in parts:
                assert part["attack_id"] in attack_ids, (entry["id"], part)
            repeats += 1 if "repeat" in action else 0
            combos += 1 if "combo" in action else 0
    # 11 条可表达：10 条 repeat + 1 条 combo（Brown Bear）。其余 6 条需要
    # 替换攻击、自由组合或施法，未导入。
    assert (repeats, combos) == (10, 1)


# 截断与额度：剩下的攻击仍可打，但不能再开一次 Multiattack ------------------


def _wizard_instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-multiattack-wizard", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "curious_arcanist", "Mira")
    first["ruleset_character"]["spellcasting"] = {"class": {
        "ability": "int", "slots_current": {"1": 3},
        "prepared_spell_refs": ["spell:shield"], "cantrip_refs": [],
    }}
    instance.players["gm"] = {"character_name": "Mira", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def test_a_truncated_multiattack_keeps_the_rest_of_its_quota() -> None:
    """窗口挡在第二次攻击前：剩下的攻击留在额度里，但不能变成第二次动作。"""

    engine, instance = _wizard_instance()
    _start(engine, instance, _enemy(
        [_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "rend-0", "count": 3}}],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2])

    truncated = _of_type(events, "dnd2024.multiattack.truncated")
    assert [(row["reason"], row["attacks_made"], row["attacks_left"]) for row in truncated] == [
        ("pending_decision", 1, 2),
    ]
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["attacks_remaining"] == 2
    # 决策未答完之前，任何新意图都会被挡（比"动作花光"更靠前的一道闸）。
    blocked = engine.resolve_intent(instance, {
        "intent_id": "multi-2", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
    }, SequenceRng([15, 2]))
    assert blocked["ok"] is False
    assert "reaction spell decision" in str(blocked["error"])

    _decline(engine, instance)
    # 额度只兑现 Attack action 的剩余次数：答完窗口后再提交一次 Multiattack
    # 仍然要被拒，剩下的两击只能用普通 attack 打出去。
    refused = engine.resolve_intent(instance, {
        "intent_id": "multi-3", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
    }, SequenceRng([15, 2]))
    assert refused["ok"] is False
    assert "action has already been spent" in str(refused["error"])

    follow_up = engine.resolve_intent(instance, {
        "intent_id": "attack-leftover", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "attack_id": "rend-0",
    }, SequenceRng([15, 2]))
    assert follow_up["ok"] is True


def _decline(engine, instance) -> list[dict]:
    decision = next(
        row for row in ruleset_runtime.state(instance)["combat"]["pending_decisions"]
        if row.get("kind") == "hit_reaction_spell"
    )
    return _events(engine, instance, {
        "intent_id": "decline-1", "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "decision_id": decision["decision_id"],
        "option": "decline",
    }, SequenceRng([2]))


def test_roll_ids_stay_unique_inside_one_multiattack() -> None:
    """每一击都在自己的 list 里计数，整批里不能出现两个 ``attack:0``。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "rend-0", "count": 3}}],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2, 15, 2, 15, 2])

    roll_ids = [
        row["roll_id"] for row in _of_type(events, "check.resolved")
        if row["kind"] == "attack"
    ]
    assert len(roll_ids) == len(set(roll_ids)) == 3


# ---------------------------------------------------------------------------
# S0-MM5：组合池（"in any combination"）
# ---------------------------------------------------------------------------

def _pool_enemy() -> dict:
    return _enemy(
        [_attack("bite-0", "Bite"), _attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "pool": {"attacks": ["bite-0", "claw-0"], "count": 2}}],
    )


def _pool(engine, instance, *, sequence, rolls) -> list[dict]:
    intent = {
        "intent_id": "pool-1", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
        "sequence": list(sequence),
    }
    return _events(engine, instance, intent, SequenceRng(rolls))


def test_a_pool_resolves_in_the_declared_order() -> None:
    engine, instance = _instance()
    _start(engine, instance, _pool_enemy())

    events = _pool(engine, instance, sequence=["claw-0", "bite-0"], rolls=[15, 2, 15, 2])

    hits = _hits(events)
    assert len(hits) == 2, "池声明两次就该掷两次"
    # 顺序即结算顺序：第一次用的是 Claw。
    assert hits[0]["damage_type"] == "piercing"


@pytest.mark.parametrize("sequence", [["bite-0"], ["bite-0", "tail-0"],
                                     ["bite-0", "claw-0", "bite-0"]])
def test_a_pool_refuses_a_sequence_it_cannot_honour(sequence) -> None:
    engine, instance = _instance()
    _start(engine, instance, _pool_enemy())

    with pytest.raises(Exception):
        _pool(engine, instance, sequence=sequence, rolls=[15, 2] * 3)


def test_a_pool_naming_an_attack_it_does_not_have_is_refused() -> None:
    engine, instance = _instance()
    bad = _enemy(
        [_attack("bite-0", "Bite")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "pool": {"attacks": ["bite-0", "tail-0"], "count": 2}}],
    )

    # 引用在加载期核对：池里有不存在的攻击，这只怪不该进战斗。
    with pytest.raises(Exception):
        _start(engine, instance, bad)
    del engine, instance


# ---------------------------------------------------------------------------
# S0-MM6：Parry（怪物反应）
# ---------------------------------------------------------------------------

def test_a_reaction_kind_the_engine_cannot_settle_is_refused() -> None:
    engine, instance = _instance()
    bad = _enemy([_attack("bite-0", "Bite")], [])
    bad["reactions"] = [{"id": "parry", "kind": "reroll", "bonus": "proficiency"}]

    with pytest.raises(Exception):
        _start(engine, instance, bad)


def test_parry_is_offered_for_melee_only_and_reaches_the_view() -> None:
    """两个不变量：条目能到 actor view（否则永远不可达），且只管近战。"""

    engine, instance = _instance()
    enemy = _enemy([_attack("bite-0", "Bite")], [])
    enemy["reactions"] = [{"id": "parry", "kind": "ac_bonus", "bonus": "proficiency"}]
    _start(engine, instance, enemy)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, "enemy:beast-1")

    assert engine._enemy_reaction_choices(combat, view), "reactions 必须在视图里"
    assert engine._enemy_reaction_choices(combat, view, ranged=True) == [], "远程不能 Parry"


def test_parry_uses_the_number_the_stat_block_prints() -> None:
    """S0-MM8h：加值照原文的固定数值，不从熟练加值推算。

    SRD 里七只 Parry 印刷值恰好都等于 PB（CR 2 → +2、CR 5 → +3、CR 12 → +4、
    CR 16 → +5），但那是巧合。把它的 PB 改成一个不一样的数，落地值必须不变。
    """

    engine, instance = _instance()
    enemy = _enemy([_attack("bite-0", "Bite")], [])
    enemy["reactions"] = [{"id": "parry", "kind": "ac_bonus", "bonus": 3}]
    enemy["proficiency_bonus"] = 2  # 与印刷值不同，验证我们读的是哪一个
    _start(engine, instance, enemy)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, "enemy:beast-1")

    choices = engine._enemy_reaction_choices(combat, view)
    assert [choice["bonus"] for choice in choices] == [3]


def test_a_parry_entry_that_declares_proficiency_still_reads_it() -> None:
    """``proficiency`` 那条路保留：玩家侧的 Shield 之类仍按 PB 走。"""

    engine, instance = _instance()
    enemy = _enemy([_attack("bite-0", "Bite")], [])
    enemy["reactions"] = [{"id": "parry", "kind": "ac_bonus", "bonus": "proficiency"}]
    enemy["proficiency_bonus"] = 4
    _start(engine, instance, enemy)
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, "enemy:beast-1")

    assert [c["bonus"] for c in engine._enemy_reaction_choices(combat, view)] == [4]


# S0-MM8f：动作型 part --------------------------------------------------------
# ---------------------------------------------------------------------------

def _save_action_blob(action_id: str = "save-0", *, name: str = "Roar",
                      dc: int = 15, per_day: int | None = None,
                      recharge: int | None = None,
                      damage: str = "2d6") -> dict:
    action: dict = {
        "id": action_id, "name": name, "kind": "save_action",
        "ability": "wis", "dc": dc,
        "on_fail": [{"damage": [{"dice": damage, "type": "psychic"}]}],
    }
    if per_day is not None:
        action["usage_limits"] = {"per_day": per_day}
    if recharge is not None:
        action["usage_limits"] = {"recharge": {"from": recharge, "to": 6}}
    return action


def test_a_multiattack_runs_its_save_action_part() -> None:
    """A 类：动作固定在连击里，不占攻击位，攻击数不变。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"attack_id": "claw-0", "count": 2},
              {"action_id": "save-0", "count": 1},
          ]},
         _save_action_blob()],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2, 15, 2, 1, 1])

    assert len([r for r in _of_type(events, "check.resolved") if r["kind"] == "attack"]) == 2
    saves = [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]
    assert [r["source_action"] for r in saves] == ["save-0"]
    # 动作型 part 不占攻击额度：这次 Multiattack 买的还是 2 击的额度。
    spent = _of_type(events, "dnd2024.attack.spent")
    assert spent and spent[0]["attacks_per_action"] == 2, spent


def test_a_second_multiattack_exhausts_the_action_by_actually_using_it() -> None:
    """真实记账路径：打两次就把 1/日 的动作用完，第三次才被跳过。

    手改 ``usage`` 的用例只能证明"读到 False 就跳过"，证明不了 ``action.used``
    真的把账扣了。
    """

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"attack_id": "claw-0", "count": 1},
              {"action_id": "save-0", "count": 1},
          ]},
         _save_action_blob(per_day=2)],
    ))

    _multiattack(engine, instance, rolls=[15, 2, 1, 1], intent_id="m1")
    usage = ruleset_runtime.state(instance)["combat"]["enemies"]["beast-1"]["usage"]
    assert usage["save-0"] == {"used": 1, "available": True}

    _next_turn(engine, instance, "enemy:beast-1")
    _multiattack(engine, instance, rolls=[15, 2, 1, 1], intent_id="m2")
    usage = ruleset_runtime.state(instance)["combat"]["enemies"]["beast-1"]["usage"]
    assert usage["save-0"] == {"used": 2, "available": False}

    _next_turn(engine, instance, "enemy:beast-1")
    third = _multiattack(engine, instance, rolls=[15, 2], intent_id="m3")
    skipped = _of_type(third, "dnd2024.multiattack.part_skipped")
    assert skipped and skipped[0]["reason"] == "usage_exhausted"
    assert not [r for r in _of_type(third, "check.resolved") if r["kind"] == "saving_throw"]


def test_a_twice_part_does_not_use_a_per_day_action_twice() -> None:
    """``count=2`` 不能绕过日限：1/日 的动作在一次连击里也只能做一次。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"attack_id": "claw-0", "count": 1},
              {"action_id": "save-0", "count": 2},
          ]},
         _save_action_blob(per_day=1)],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2, 1, 1])

    saves = [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]
    assert len(saves) == 1
    assert _of_type(events, "dnd2024.multiattack.part_skipped")


def test_an_action_part_does_not_fire_at_a_target_that_already_fell() -> None:
    """前面那几击把人打倒之后，动作不该再对着尸体掷豁免、还白烧一次日限。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw", damage="30d6")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"attack_id": "claw-0", "count": 1},
              {"action_id": "save-0", "count": 1},
          ]},
         _save_action_blob(per_day=1)],
    ))

    events = _multiattack(engine, instance, rolls=[20, 6, 6, 6, 1, 1])

    assert not [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]
    assert not _of_type(events, "dnd2024.action.used")
    assert _of_type(events, "dnd2024.multiattack.truncated")


def test_an_action_part_that_ran_out_is_skipped_not_fatal() -> None:
    """SRD 只印 "uses Roar."，而 Roar 是 3/日——第 4 次按字面无法执行。

    处理口径（S0-MM8f）：跳过该 part、照常打攻击，并留一条可审计的
    ``part_skipped``。整批拒绝会让这只怪彻底无法行动。
    """

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"attack_id": "claw-0", "count": 2},
              {"action_id": "save-0", "count": 1},
          ]},
         _save_action_blob(per_day=1)],
    ))
    state = ruleset_runtime.state(instance)["combat"]
    state["enemies"]["beast-1"]["usage"] = {"save-0": {"used": 1, "available": False}}

    events = _multiattack(engine, instance, rolls=[15, 2, 15, 2])

    skipped = _of_type(events, "dnd2024.multiattack.part_skipped")
    assert skipped and skipped[0]["reason"] == "usage_exhausted"
    assert len([r for r in _of_type(events, "check.resolved") if r["kind"] == "attack"]) == 2
    assert not [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]


def test_a_choice_branch_may_carry_the_action_part() -> None:
    """B 类：替换分支 = 少一次攻击 + 一个动作 part。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("spear-0", "Spear")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "choice": [
              {"label": "attacks_only", "parts": [{"attack_id": "spear-0", "count": 3}]},
              {"label": "replace_with_action", "parts": [
                  {"attack_id": "spear-0", "count": 2},
                  {"action_id": "save-0", "count": 1},
              ]},
          ]},
         _save_action_blob()],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2, 15, 2, 1, 1],
                          choice="replace_with_action")

    assert len([r for r in _of_type(events, "check.resolved") if r["kind"] == "attack"]) == 2
    saves = [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]
    assert len(saves) == 1


def test_an_exhausted_action_hides_the_branch_a_client_would_pick() -> None:
    """界面靠这条投影知道"替换分支现在选不了"，而不是让玩家选了才发现被跳过。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("spear-0", "Spear")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "choice": [
              {"label": "attacks_only", "parts": [{"attack_id": "spear-0", "count": 3}]},
              {"label": "replace_with_action", "parts": [
                  {"attack_id": "spear-0", "count": 2},
                  {"action_id": "save-0", "count": 1},
              ]},
          ]},
         _save_action_blob(per_day=1)],
    ))
    ruleset_runtime.state(instance)["combat"]["enemies"]["beast-1"]["usage"] = {
        "save-0": {"used": 1, "available": False},
    }

    options = engine.available_intents(instance, "gm")
    multi = next(
        row for row in options
        if row.get("type") == "multiattack" and row.get("action_id") == "multiattack-0"
    )

    assert multi["choice_ids"] == ["attacks_only", "replace_with_action"]
    assert multi["unavailable_choice_ids"] == ["replace_with_action"]


def test_a_multiattack_with_no_attack_part_is_refused() -> None:
    """纯动作形状不是 Multiattack：动作的经济由第一击买断，否则那次动作免费。"""

    engine, instance = _instance()
    enemy = _enemy(
        [_attack("spear-0", "Spear")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [{"action_id": "save-0", "count": 1}]},
         _save_action_blob()],
    )

    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([1, 20]))

    assert resolved["ok"] is False
    assert "at least one attack part" in resolved["error"]


def test_a_thrown_weapon_is_not_at_long_range_while_still_close() -> None:
    """有近战档的攻击，超过触及就是在用远程档：10 尺投矛不该算长射程劣势。"""

    profile = {"range": 5, "long_range": 60, "ranged": {"range": 20, "long_range": 60}}

    assert Dnd2024CombatEngine.attack_range_disadvantage(profile, 5) is False
    assert Dnd2024CombatEngine.attack_range_disadvantage(profile, 10) is False
    assert Dnd2024CombatEngine.attack_range_disadvantage(profile, 20) is False
    assert Dnd2024CombatEngine.attack_range_disadvantage(profile, 21) is True
    assert Dnd2024CombatEngine.attack_range_disadvantage(profile, 60) is True
    assert Dnd2024CombatEngine.attack_range_disadvantage(profile, 61) is False


def test_an_attack_after_a_condition_part_is_refused() -> None:
    """动作施加条件后又打攻击：后续攻击读不到那个条件，所以拒绝这种顺序。"""

    engine, instance = _instance()
    roar = _save_action_blob("save-0", name="Roar")
    roar["on_fail"] = [
        {"damage": [{"dice": "2d6", "type": "psychic"}]},
        {"condition": "frightened", "duration": "target_turn_end"},
    ]
    enemy = _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [{"action_id": "save-0", "count": 1},
                    {"attack_id": "claw-0", "count": 1}]},
         roar],
    )

    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([1, 20]))

    assert resolved["ok"] is False
    assert "action that changes the target" in resolved["error"]


def test_a_condition_part_after_the_attacks_is_accepted() -> None:
    """动作放在最后是 SRD 的常见写法（先打后吼），这种顺序没问题。"""

    engine, instance = _instance()
    roar = _save_action_blob("save-0", name="Roar")
    roar["on_fail"] = [
        {"damage": [{"dice": "2d6", "type": "psychic"}]},
        {"condition": "frightened", "duration": "target_turn_end"},
    ]
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [{"attack_id": "claw-0", "count": 2},
                    {"action_id": "save-0", "count": 1}]},
         roar],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2, 15, 2, 1, 1])

    assert [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]


def test_an_action_first_part_pays_the_action_before_it_defeats_the_target() -> None:
    """动作型 part 排在第一位时，动作不能等第一击来买。

    "uses Roar, then makes two Claw attacks"：Roar 一嗓子把人打倒（或挂起窗口）
    后批次提前收尾，若动作还等着第一击的 ``attack.spent``，这一次动作就白嫖了。
    """

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"action_id": "save-0", "count": 1},
              {"attack_id": "claw-0", "count": 1},
          ]},
         _save_action_blob(damage="100d6")],
    ))

    events = _multiattack(engine, instance, rolls=[1, *([6] * 100)])

    # 恰好 1 次动作：由前置的 action part 买断，第一击不再重复支付。
    assert len(_of_type(events, "dnd2024.attack.spent")) == 1
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 0
    assert len([r for r in _of_type(events, "check.resolved") if r["kind"] == "attack"]) == 0
    truncated = _of_type(events, "dnd2024.multiattack.truncated")
    assert [(row["reason"], row["attacks_made"]) for row in truncated] == [
        ("target_defeated", 0),
    ]


def test_a_twice_action_part_stops_once_the_first_use_defeats_the_target() -> None:
    """``count=2`` 的第一段已经打倒目标：第二段不掷豁免、也不再烧日限。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"attack_id": "claw-0", "count": 1},
              {"action_id": "save-0", "count": 2},
          ]},
         _save_action_blob(damage="100d6")],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2, 1, *([6] * 100)])

    saves = [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]
    assert len(saves) == 1
    assert len(_of_type(events, "dnd2024.action.used")) == 1
    skipped = _of_type(events, "dnd2024.multiattack.part_skipped")
    assert [row["reason"] for row in skipped] == ["target_defeated"]
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 0


def test_two_action_part_executions_get_unique_roll_ids() -> None:
    """``count=2`` 两段都执行时，豁免检定不能各拿一个 ``:0``。"""

    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"attack_id": "claw-0", "count": 1},
              {"action_id": "save-0", "count": 2},
          ]},
         _save_action_blob()],
    ))

    events = _multiattack(engine, instance, rolls=[15, 2, 1, 1, 1, 1, 1, 1])

    saves = [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]
    assert len(saves) == 2
    roll_ids = [row["roll_id"] for row in saves]
    assert len(roll_ids) == len(set(roll_ids)) == 2
    assert len(_of_type(events, "dnd2024.action.used")) == 2


def test_multiattack_save_part_enforces_the_declared_range() -> None:
    engine, instance = _instance()
    constrict = _save_action_blob()
    constrict["range_ft"] = 5
    _start(engine, instance, _enemy(
        [_attack("bite-0", "Bite", range_ft=100, long_range=100)],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [{"attack_id": "bite-0", "count": 1},
                    {"action_id": "save-0", "count": 1}]},
         constrict],
    ))
    ruleset_runtime.state(instance)["combat"]["positions"]["enemy:beast-1"] = 20

    resolved = engine.resolve_intent(instance, {
        "intent_id": "multi-range", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
    }, SequenceRng([]))

    assert resolved["ok"] is False
    assert "out of range" in resolved["error"]


def test_multiattack_save_part_enforces_the_declared_sight_gate() -> None:
    engine, instance = _instance()
    constrict = _save_action_blob()
    constrict["requires_sight"] = True
    _start(engine, instance, _enemy(
        [_attack("bite-0", "Bite", range_ft=100, long_range=100)],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [{"attack_id": "bite-0", "count": 1},
                    {"action_id": "save-0", "count": 1}]},
         constrict],
    ))
    instance.get_character_sheet("gm")["ruleset_character"]["conditions"] = {"invisible": {"source": "test"}}

    resolved = engine.resolve_intent(instance, {
        "intent_id": "multi-sight", "type": "multiattack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
    }, SequenceRng([]))

    assert resolved["ok"] is False
    assert "not visible" in resolved["error"]



# S0-MM14 C2：替换 part 的目标/几何与施法结算 --------------------------------


def _two_player_instance() -> tuple[Dnd2024CombatEngine, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-multiattack-two", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    first = _character(runtime, "stalwart_guardian", "Arden")
    second = _character(runtime, "stalwart_guardian", "Bria")
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    instance.players["p2"] = {"character_name": "Bria", "character_sheet": second}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox()), instance


def _resolve_multiattack(
    engine, instance, *, choice: str | None = None,
    target_ids: list[str] | None = None, extra: dict | None = None,
) -> dict:
    version = int(ruleset_runtime.state(instance)["version"])
    intent: dict = {
        "intent_id": f"multi-{version}", "type": "multiattack",
        "expected_version": version,
        "submitted_by": "gm", "actor_id": "enemy:beast-1",
        "target_id": "player:gm", "action_id": "multiattack-0",
    }
    if choice is not None:
        intent["choice"] = choice
    if target_ids is not None:
        intent["target_ids"] = target_ids
    if extra:
        intent.update(extra)
    return engine.resolve_intent(instance, intent, SequenceRng([]))


def _area_breath_blob() -> dict:
    breath = _save_action_blob("save-0", name="Breath", dc=5)
    breath["area"] = {"shape": "cone", "size_ft": 15}
    breath["on_success"] = [
        {"damage": [{"dice": "2d6", "type": "psychic", "half": True}]},
    ]
    return breath


def _breath_multiattack_enemy(breath: dict) -> dict:
    enemy = _enemy(
        [_attack("rend-0", "Rend", range_ft=100, long_range=100)],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "choice": [
              {"label": "attacks_only", "parts": [{"attack_id": "rend-0", "count": 3}]},
              {"label": "replace_with_action", "parts": [
                  {"attack_id": "rend-0", "count": 2},
                  {"action_id": "save-0", "count": 1},
              ]},
          ]},
         breath],
    )
    enemy["initiative_modifier"] = 30
    return enemy


def test_an_area_action_part_settles_every_listed_target_once() -> None:
    """替换分支里的区域龙息：一个动作只付一次，两个目标各掷自己的豁免。"""

    engine, instance = _two_player_instance()
    _start(engine, instance, _breath_multiattack_enemy(_area_breath_blob()))

    events = _multiattack(
        engine, instance, choice="replace_with_action",
        target_ids=["player:gm", "player:p2"],
        rolls=[1, 1, 1, 1, 20, 1, 1, 1, 1, 1],
    )

    attacks = [r for r in _of_type(events, "check.resolved") if r["kind"] == "attack"]
    assert len(attacks) == 2
    saves = [r for r in _of_type(events, "check.resolved") if r["kind"] == "saving_throw"]
    assert [r["actor_id"] for r in saves] == ["player:gm", "player:p2"]
    assert [r["success"] for r in saves] == [True, False]
    used = [e for e in _of_type(events, "dnd2024.action.used") if e["action_id"] == "save-0"]
    assert len(used) == 1
    spent = _of_type(events, "dnd2024.attack.spent")
    assert spent and spent[0]["attacks_per_action"] == 2
    lost: dict[str, int] = {}
    for actor in ("player:gm", "player:p2"):
        lost[actor] = sum(
            -int(row["delta"]) for row in _of_type(events, "resource.changed")
            if row.get("target_id") == actor and row.get("resource") == "hp"
        )
    assert lost["player:p2"] > lost["player:gm"] > 0, lost


def test_a_single_target_action_part_refuses_a_second_target() -> None:
    engine, instance = _two_player_instance()
    _start(engine, instance, _breath_multiattack_enemy(
        _save_action_blob("save-0", name="Breath", dc=5),
    ))

    resolved = _resolve_multiattack(
        engine, instance, choice="replace_with_action",
        target_ids=["player:gm", "player:p2"],
    )

    assert resolved["ok"] is False
    assert "declares no area" in resolved["error"]


def test_extra_targets_on_an_attack_only_branch_are_refused() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "choice": [
              {"label": "attacks_only", "parts": [{"attack_id": "rend-0", "count": 3}]},
              {"label": "replace_with_action", "parts": [
                  {"attack_id": "rend-0", "count": 2},
                  {"action_id": "save-0", "count": 1},
              ]},
          ]},
         _area_breath_blob()],
    ))

    resolved = _resolve_multiattack(
        engine, instance, choice="attacks_only", target_ids=["player:gm"],
    )

    assert resolved["ok"] is False
    assert "unknown field" in resolved["error"]


def test_cast_geometry_on_an_action_only_branch_is_refused() -> None:
    engine, instance = _instance()
    _start(engine, instance, _enemy(
        [_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "choice": [
              {"label": "attacks_only", "parts": [{"attack_id": "rend-0", "count": 3}]},
              {"label": "replace_with_action", "parts": [
                  {"attack_id": "rend-0", "count": 2},
                  {"action_id": "save-0", "count": 1},
              ]},
          ]},
         _area_breath_blob()],
    ))

    resolved = _resolve_multiattack(
        engine, instance, choice="replace_with_action",
        target_ids=["player:gm"], extra={"direction_deg": 0},
    )

    assert resolved["ok"] is False
    assert "unknown field" in resolved["error"]


def _spellcasting_blob(spells: list[dict]) -> dict:
    return {
        "id": "spellcasting", "name": "Spellcasting", "kind": "spellcasting",
        "cost": "action", "ability": "cha", "save_dc": 15, "attack_bonus": 7,
        "requires_components": False, "spells": spells,
        "description": "The caster uses Spellcasting.",
    }


def _cast_multiattack_enemy(spells: list[dict], *, spell_id: str = "guiding_bolt") -> dict:
    return _enemy(
        [_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "choice": [
              {"label": "attacks_only", "parts": [{"attack_id": "rend-0", "count": 3}]},
              {"label": "replace_with_cast", "parts": [
                  {"attack_id": "rend-0", "count": 2},
                  {"action_id": "spellcasting", "spell_id": spell_id, "count": 1},
              ]},
          ]},
         _spellcasting_blob(spells)],
    )


def test_a_cast_part_uses_the_printed_bonus_and_charges_the_cast() -> None:
    """替换分支的施法：两击之后用 Spellcasting 的印刷加值结算法术，不再扣动作。"""

    engine, instance = _instance()
    _start(engine, instance, _cast_multiattack_enemy([{"spell": "guiding_bolt"}]))

    events = _multiattack(
        engine, instance, choice="replace_with_cast",
        rolls=[15, 1, 15, 1, 15, 1, 1, 1, 1],
    )

    attacks = [r for r in _of_type(events, "check.resolved") if r["kind"] == "attack"]
    assert len(attacks) == 2
    spell_attacks = [
        r for r in _of_type(events, "check.resolved") if r["kind"] == "spell_attack"
    ]
    assert len(spell_attacks) == 1
    assert spell_attacks[0]["modifier_source"] == "statblock"
    used = _of_type(events, "dnd2024.action.used")
    assert [row["action_id"] for row in used] == ["spellcasting"]
    assert not _of_type(events, "dnd2024.action.spent")
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 0
    spent = _of_type(events, "dnd2024.attack.spent")
    assert spent and spent[0]["attacks_per_action"] == 2


def test_a_cast_part_for_an_unautomated_spell_is_refused() -> None:
    engine, instance = _instance()
    _start(engine, instance, _cast_multiattack_enemy(
        [{"spell": "ice_knife"}], spell_id="ice_knife",
    ))

    resolved = _resolve_multiattack(engine, instance, choice="replace_with_cast")

    assert resolved["ok"] is False
    assert "not deterministically automated" in resolved["error"]


def test_cast_part_geometry_reaches_the_spell_gate() -> None:
    """施法几何字段转发到法术校验：非区域法术收到 placement 字段必须被拒。"""

    engine, instance = _instance()
    _start(engine, instance, _cast_multiattack_enemy([{"spell": "guiding_bolt"}]))

    resolved = _resolve_multiattack(
        engine, instance, choice="replace_with_cast",
        target_ids=["player:gm"], extra={"direction_deg": 0},
    )

    assert resolved["ok"] is False
    assert "only area spells take a placement" in resolved["error"]


def test_an_exhausted_cast_allowance_skips_the_part_and_hides_the_branch() -> None:
    engine, instance = _instance()
    _start(engine, instance, _cast_multiattack_enemy([
        {"spell": "guiding_bolt", "usage_limits": {"per_day": 1}},
    ]))

    _multiattack(
        engine, instance, choice="replace_with_cast",
        rolls=[15, 1, 15, 1, 15, 1, 1, 1, 1],
    )
    usage = ruleset_runtime.state(instance)["combat"]["enemies"]["beast-1"]["usage"]
    assert usage["spellcasting:guiding_bolt"] == {"used": 1, "available": False}

    _next_turn(engine, instance, "enemy:beast-1")
    options = engine.available_intents(instance, "gm")
    multi = next(
        row for row in options
        if row.get("type") == "multiattack" and row.get("action_id") == "multiattack-0"
    )
    assert multi["choice_ids"] == ["attacks_only", "replace_with_cast"]
    assert multi["unavailable_choice_ids"] == ["replace_with_cast"]

    events = _multiattack(
        engine, instance, choice="replace_with_cast", intent_id="multi-2",
        rolls=[15, 1, 15, 1],
    )
    skipped = _of_type(events, "dnd2024.multiattack.part_skipped")
    assert skipped and skipped[0]["reason"] == "usage_exhausted"
    assert not [r for r in _of_type(events, "check.resolved") if r["kind"] == "spell_attack"]
    assert len([r for r in _of_type(events, "check.resolved") if r["kind"] == "attack"]) == 2


def test_a_self_scoped_cast_part_is_not_truncated_for_its_empty_target_list() -> None:
    engine, instance = _instance()
    _start(engine, instance, _cast_multiattack_enemy(
        [{"spell": "false_life", "target_scope": "self"}], spell_id="false_life",
    ))

    events = _multiattack(
        engine, instance, choice="replace_with_cast",
        rolls=[15, 1, 15, 1, 1, 1, 1, 1, 1],
    )

    assert not _of_type(events, "dnd2024.multiattack.truncated")
    assert [row["action_id"] for row in _of_type(events, "dnd2024.action.used")] == [
        "spellcasting",
    ]
    temp_hp = [
        row for row in _of_type(events, "resource.changed")
        if row.get("resource") == "temp_hp" and row.get("target_id") == "enemy:beast-1"
    ]
    assert temp_hp, "false life should land on the caster"


def test_a_placed_area_cast_part_does_not_need_target_ids() -> None:
    engine, instance = _instance()
    _start(engine, instance, _cast_multiattack_enemy(
        [{"spell": "shatter"}], spell_id="shatter",
    ))
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:test", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    combat["spatial_position"] = {
        "player:gm": {"x": 7, "y": 6, "footprint": {"w": 1, "h": 1}},
        "enemy:beast-1": {"x": 8, "y": 6, "footprint": {"w": 2, "h": 2}},
    }

    events = _multiattack(
        engine, instance, choice="replace_with_cast",
        rolls=[15, 1, 15, 1, 1, 1, 1, 1, 1],
        extra={"area_origin": {"x": 7, "y": 6}},
    )

    assert not _of_type(events, "dnd2024.multiattack.truncated")
    saves = [
        row for row in _of_type(events, "check.resolved")
        if row.get("kind") == "saving_throw" and row.get("actor_id") == "player:gm"
    ]
    assert saves, "shatter should settle the creature inside the placed sphere"


def test_cast_part_declarations_fail_closed() -> None:
    from src.rulesets.dnd2024.combat.primitives import CombatIntentError
    from src.rulesets.dnd2024.combat.validation_multiattack import validate_multiattack_action

    spellcaster = {
        "id": "spellcasting", "kind": "spellcasting",
        "spells": [{"spell": "guiding_bolt"}],
    }

    def declaration(part: dict) -> dict:
        return {
            "id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
            "choice": [
                {"label": "attacks_only", "parts": [{"attack_id": "rend-0", "count": 3}]},
                {"label": "replace_with_cast", "parts": [
                    {"attack_id": "rend-0", "count": 2}, part,
                ]},
            ],
        }

    validate_multiattack_action(
        declaration({
            "action_id": "spellcasting", "spell_id": "guiding_bolt",
            "slot_level": 2, "count": 1,
        }),
        "enemy", {"rend-0"}, {},
        spellcasters={"spellcasting": spellcaster},
    )
    for bad in (
        {"action_id": "spellcasting", "spell_id": "guiding_bolt", "count": 2},
        {"action_id": "spellcasting", "spell_id": "guiding_bolt", "count": 1, "slot_level": 0},
        {"action_id": "spellcasting", "spell_id": "guiding_bolt", "count": 1, "slot_level": True},
        {"action_id": "spellcasting", "spell_id": "acid_arrow", "count": 1},
        {"action_id": "other", "spell_id": "guiding_bolt", "count": 1},
        {"action_id": "spellcasting", "count": 1},
        {"action_id": "save-0", "slot_level": 2, "count": 1},
        {"attack_id": "rend-0", "spell_id": "guiding_bolt", "count": 1},
    ):
        with pytest.raises(CombatIntentError):
            validate_multiattack_action(
                declaration(bad), "enemy", {"rend-0"},
                {"save-0": {"id": "save-0", "kind": "save_action"}},
                spellcasters={"spellcasting": spellcaster},
            )
