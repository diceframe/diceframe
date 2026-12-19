"""S0-MV S2: Haste and Slow -- speed multipliers, a restricted extra action,
signed bonuses and the turn budgets they bend.

Two spells, one vocabulary:

* ``haste`` is a buff on one willing creature: Speed doubled, +2 AC, Advantage
  on Dexterity saving throws, and a restricted extra-action pool opened on
  each of the holder's turns (Attack -- one attack only -- Dash, Disengage,
  Hide; the SRD's Utilize has no intent here and is refused at load time
  rather than accepted silently).
* ``slow`` is a 40-ft cube that picks up to six creatures of the caster's
  choice and imposes the reverse: Speed halved, -2 AC, -2 to Dexterity saving
  throws, no Reactions, one of Action / Bonus Action per turn, at most one
  attack per Attack action, and a Wisdom save at the end of each of its turns
  to end the effect.

What is pinned beyond the happy path:

* invalid declarations are refused at load time, not silently ignored: an
  Advantage row on a surface with no Advantage reader, a zero or out-of-range
  flat bonus, an unknown extra-action verb, a duplicate turn-choice entry;
* ``max_targets`` is validated where it is declared, refused before the cast
  spends a slot, and applied in the one helper settlement reads
  (``declared_subjects``), so validation and settlement cannot disagree;
* the extra-action pool is a per-turn economy snapshot (absent when no state
  grants one), pays only the verbs it lists, and never pays for a spell;
* Slow's turn-choice cap is read from the catalog declaration without being
  stamped onto the instance, and its repeat save ends the condition without
  ending the caster's Concentration.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.check_modes import (
    action_pool_available,
    attack_action_limit,
    cap_attack_budget,
    capped_attacks,
    check_mode_sources,
    condition_flags,
    condition_saving_throw_bonus,
    effective_speed,
    extra_action_can_pay,
    extra_action_economy_fields,
)
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class
from src.rulesets.dnd2024.combat.settlement_declarations import declared_subjects
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, addressed_weapon_ref

from test_dnd2024_channel_control import (
    MELEE,
    _apply,
    _attack,
    _conditions,
    _enemy,
    _inject,
    _intent,
    _move,
    _paladin_sheet,
    _setup,
    _start,
)
from test_dnd2024_state_carriers import (
    Rolls,
    _advance_to,
    _cast,
    _combat,
    _end_turn,
)
from test_dnd2024_combat import (
    _companion,
    _goblin,
    _instance as _grid_instance,
    _seed_companion,
    _set_turn,
)
from test_dnd2024_multiattack import (
    _attack as _statblock_attack,
    _enemy as _statblock_enemy,
    _instance as _multiattack_instance,
    _multiattack,
    _save_action_blob,
    _start as _start_multiattack,
)

PLAYER = "player:gm"
MIRA = "companion:mira"
GOBLIN = "enemy:goblin-1"
SAVE_DC = 17
CASTER_CELL = (6, 10)
ORIGIN = {"x": 12.5, "y": 10.5}


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def catalog(bundle):
    return Dnd2024CombatCatalog.from_bundle(bundle)


@pytest.fixture(scope="module")
def sheet(bundle):
    sheet = _paladin_sheet(bundle, 9)
    sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"] = [
        "spell:haste", "spell:blur", "spell:divine_favor",
    ]
    return sheet


def _with_condition(bundle, condition_id: str, entry: dict):
    class _Bundle:
        def get(self, kind, ident=None):
            if kind == "combat_catalog":
                raw = deepcopy(bundle.get(kind, ident))
                raw["condition_effects"][condition_id] = deepcopy(entry)
                return raw
            return bundle.get(kind, ident)

        def list(self, kind):
            return bundle.list(kind)

    return _Bundle()


def _with_settlement_cap(bundle, cap):
    class _Bundle:
        def get(self, kind, ident=None):
            if kind == "combat_catalog":
                raw = deepcopy(bundle.get(kind, ident))
                rule = raw["spell_effects"]["slow"]["settlements"][0]
                raw["spell_effects"]["slow"]["settlements"][0] = {
                    **rule, "max_targets": cap,
                }
                return raw
            return bundle.get(kind, ident)

        def list(self, kind):
            return bundle.list(kind)

    return _Bundle()


def _view(engine, instance, actor_id: str = PLAYER) -> dict:
    return engine._actor_view(instance, _combat(instance), actor_id)


# ---------------------------------------------------------------------------
# declarations and load-time validation
# ---------------------------------------------------------------------------

def test_haste_and_slow_declare_their_mechanics(catalog) -> None:
    haste = catalog.spell_effects["haste"]
    assert haste == {
        "mode": "buff", "range_kind": "feet", "range": 30, "target_count": 1,
        "condition": "hasted", "condition_duration": "concentration",
        "concentration": True,
    }
    hasted = catalog.effects["hasted"]
    assert hasted["kind"] == "effect" and hasted["source_ref"] == "spell:haste"
    assert hasted["speed_doubled"] is True
    assert hasted["armor_class_bonus"] == 2
    assert hasted["check_modes"] == [{
        "surface": "saving_throw", "mode": "advantage", "abilities": ["dex"],
    }]
    assert hasted["extra_action"] == {
        "verbs": ["attack", "dash", "disengage", "hide"], "attacks": 1,
    }

    slow = catalog.spell_effects["slow"]
    assert slow["mode"] == "area" and slow["shape"] == "cube"
    assert slow["size_ft"] == 40
    assert slow["range_kind"] == "feet" and slow["range"] == 120
    assert slow["concentration"] is True and slow["duration_rounds"] == 10
    assert len(slow["settlements"]) == 1
    rule = slow["settlements"][0]
    assert rule["at"] == "on_create" and rule["subject"] == "chosen"
    assert rule["save"] == "wis" and rule["max_targets"] == 6
    assert rule["effect_items"] == [{
        "condition": {"code": "slowed"},
        "lifetime": {"duration": "concentration"},
        "upkeep": {"repeat_save": "wis"},
    }]

    slowed = catalog.effects["slowed"]
    assert slowed["kind"] == "effect" and slowed["source_ref"] == "spell:slow"
    assert slowed["speed_halved"] is True
    assert slowed["armor_class_bonus"] == -2
    assert slowed["saving_throw_bonus"] == [{"bonus": -2, "abilities": ["dex"]}]
    assert slowed["cannot_take_reactions"] is True
    assert slowed["turn_choice_limit"] == ["action", "bonus_action"]
    assert slowed["attack_action_limit"] == 1


@pytest.mark.parametrize(("entry", "match"), [
    # check_modes: Advantage is accepted only where an Advantage reader exists.
    ({"check_modes": [{"surface": "ability_check", "mode": "advantage"}]},
     "check_modes mode is invalid"),
    ({"check_modes": [{"surface": "skill_check", "mode": "advantage"}]},
     "check_modes mode is invalid"),
    ({"check_modes": [{"surface": "saving_throw", "mode": "bonus"}]},
     "check_modes mode is invalid"),
    ({"check_modes": [{"surface": "saving_throw", "mode": "advantage",
                       "abilities": ["luck"]}]},
     "check_modes abilities are invalid"),
    # signed flat saving-throw modifiers
    ({"saving_throw_bonus": []}, "saving_throw_bonus must be a non-empty array"),
    ({"saving_throw_bonus": {"bonus": -2}},
     "saving_throw_bonus must be a non-empty array"),
    ({"saving_throw_bonus": ["dex"]}, "saving_throw_bonus row is invalid"),
    ({"saving_throw_bonus": [{"bonus": -2, "scope": "all"}]},
     "saving_throw_bonus row is invalid"),
    ({"saving_throw_bonus": [{"bonus": 0}]},
     "saving_throw_bonus bonus is invalid"),
    ({"saving_throw_bonus": [{"bonus": -21}]},
     "saving_throw_bonus bonus is invalid"),
    ({"saving_throw_bonus": [{"bonus": True}]},
     "saving_throw_bonus bonus is invalid"),
    ({"saving_throw_bonus": [{"bonus": "-2"}]},
     "saving_throw_bonus bonus is invalid"),
    ({"saving_throw_bonus": [{"bonus": -2, "abilities": []}]},
     "saving_throw_bonus abilities are invalid"),
    ({"saving_throw_bonus": [{"bonus": -2, "abilities": ["dex", "dex"]}]},
     "saving_throw_bonus abilities are invalid"),
    ({"saving_throw_bonus": [{"bonus": -2, "abilities": ["luck"]}]},
     "saving_throw_bonus abilities are invalid"),
    # restricted extra action
    ({"extra_action": []}, "extra_action is invalid"),
    ({"extra_action": "attack"}, "extra_action is invalid"),
    ({"extra_action": {"verbs": ["attack"], "extra": 1}},
     "extra_action is invalid"),
    ({"extra_action": {"verbs": "attack"}}, "extra_action verbs are invalid"),
    ({"extra_action": {"verbs": []}}, "extra_action verbs are invalid"),
    ({"extra_action": {"verbs": ["dodge"]}}, "extra_action verbs are invalid"),
    ({"extra_action": {"verbs": ["utilize"]}}, "extra_action verbs are invalid"),
    ({"extra_action": {"verbs": ["attack", "attack"]}},
     "extra_action verbs are invalid"),
    ({"extra_action": {"verbs": ["attack"], "attacks": 0}},
     "extra_action attacks are invalid"),
    ({"extra_action": {"verbs": ["attack"], "attacks": 11}},
     "extra_action attacks are invalid"),
    ({"extra_action": {"verbs": ["attack"], "attacks": True}},
     "extra_action attacks are invalid"),
    # one-of turn choice
    ({"turn_choice_limit": []}, "turn_choice_limit is invalid"),
    ({"turn_choice_limit": "action"}, "turn_choice_limit is invalid"),
    ({"turn_choice_limit": ["action", "reaction"]},
     "turn_choice_limit is invalid"),
    ({"turn_choice_limit": ["action", "action"]},
     "turn_choice_limit is invalid"),
    # Attack action cap
    ({"attack_action_limit": 0}, "attack_action_limit is invalid"),
    ({"attack_action_limit": 11}, "attack_action_limit is invalid"),
    ({"attack_action_limit": True}, "attack_action_limit is invalid"),
    ({"attack_action_limit": "1"}, "attack_action_limit is invalid"),
    # flags and the signed AC bonus
    ({"cannot_take_reactions": "yes"}, "condition flag must be a boolean"),
    ({"armor_class_bonus": -11}, "armor class bonus is invalid"),
    ({"armor_class_bonus": 0}, "armor class bonus is invalid"),
])
def test_the_new_condition_vocabulary_is_validated_at_load(
    bundle, entry, match,
) -> None:
    payload = {"kind": "effect", "source_ref": "spell:slow", **entry}
    with pytest.raises(CombatCatalogError, match=match):
        Dnd2024CombatCatalog.from_bundle(
            _with_condition(bundle, "probe_state", payload),
        )


def test_the_new_declarations_alone_make_an_effect(bundle) -> None:
    """No ``attack_modes``: every new key must ride the fast path."""

    catalog = Dnd2024CombatCatalog.from_bundle(_with_condition(
        bundle, "probe_state", {
            "kind": "effect", "source_ref": "spell:slow",
            "saving_throw_bonus": [{"bonus": -2, "abilities": ["dex"]}],
            "extra_action": {"verbs": ["attack"], "attacks": 1},
            "turn_choice_limit": ["action", "bonus_action"],
            "attack_action_limit": 1,
            "cannot_take_reactions": True,
            "armor_class_bonus": -2,
            "speed_halved": True,
        },
    ))
    entry = catalog.effects["probe_state"]
    assert entry["attack_action_limit"] == 1
    assert entry["armor_class_bonus"] == -2


@pytest.mark.parametrize("cap", [0, -1, True, "6", 6.5])
def test_area_max_targets_is_validated_at_load(bundle, cap) -> None:
    with pytest.raises(
        CombatCatalogError, match="combat area max_targets is invalid: slow",
    ):
        Dnd2024CombatCatalog.from_bundle(_with_settlement_cap(bundle, cap))


# ---------------------------------------------------------------------------
# the interpreter
# ---------------------------------------------------------------------------

def test_check_mode_sources_scope_by_surface_mode_and_ability(catalog) -> None:
    registry = catalog.conditions
    assert check_mode_sources(
        registry, {"hasted": {}}, surface="saving_throw", mode="advantage",
        ability="dex",
    ) == ["hasted"]
    assert check_mode_sources(
        registry, {"hasted": {}}, surface="saving_throw", mode="advantage",
        ability="wis",
    ) == []
    assert check_mode_sources(
        registry, {"hasted": {}}, surface="saving_throw", mode="disadvantage",
        ability="dex",
    ) == []
    assert check_mode_sources(
        registry, {"hasted": {}}, surface="skill_check", mode="advantage",
        ability="dex",
    ) == []
    assert check_mode_sources(
        registry, {}, surface="saving_throw", mode="advantage", ability="dex",
    ) == []


def test_condition_saving_throw_bonus_is_signed_and_scoped(catalog) -> None:
    registry = catalog.conditions
    assert condition_saving_throw_bonus(
        registry, {"slowed": {}}, "dex",
    ) == [{"condition": "slowed", "bonus": -2}]
    assert condition_saving_throw_bonus(registry, {"slowed": {}}, "wis") == []
    assert condition_saving_throw_bonus(registry, {}, "dex") == []
    # 缺省 abilities 适用于所有豁免；非法行被跳过而不是被算术吞掉。
    probe = {"all_saves": {"saving_throw_bonus": [
        {"bonus": -1}, {"bonus": 2, "abilities": ["str"]},
        {"bonus": True}, {"bonus": 0},
    ]}}
    assert condition_saving_throw_bonus(probe, {"all_saves": {}}, "cha") == [
        {"condition": "all_saves", "bonus": -1},
    ]
    assert condition_saving_throw_bonus(probe, {"all_saves": {}}, "str") == [
        {"condition": "all_saves", "bonus": -1},
        {"condition": "all_saves", "bonus": 2},
    ]


def test_attacks_are_capped_once_per_attack_action(catalog) -> None:
    registry = catalog.conditions
    assert attack_action_limit(registry, {"slowed": {}}) == 1
    assert attack_action_limit(registry, {}) == 0
    assert capped_attacks(registry, {"slowed": {}}, 3) == 1
    assert capped_attacks(registry, {}, 3) == 3
    # 多个限制取最紧的那个，不相加。
    two = {"a": {"attack_action_limit": 2}, "b": {"attack_action_limit": 1}}
    assert attack_action_limit(two, {"a": {}, "b": {}}) == 1
    assert attack_action_limit(two, {"a": {}}) == 2
    assert capped_attacks(two, {"a": {}}, 3) == 2


def test_extra_action_economy_fields_are_empty_without_a_grant(catalog) -> None:
    registry = catalog.conditions
    assert extra_action_economy_fields(registry, {}) == {}
    assert extra_action_economy_fields(registry, {"hasted": {}}) == {
        "extra_action": 1,
        "extra_action_verbs": ["attack", "dash", "disengage", "hide"],
        "extra_action_attacks": 1,
    }
    multi = {
        "a": {"extra_action": {"verbs": ["attack", "dash"], "attacks": 2}},
        "b": {"extra_action": {"verbs": ["hide"], "attacks": 1}},
        "c": {"extra_action": {"verbs": ["attack"]}},
    }
    fields = extra_action_economy_fields(multi, {"a": {}, "b": {}, "c": {}})
    assert fields["extra_action"] == 1
    assert fields["extra_action_verbs"] == ["attack", "dash", "hide"]
    assert fields["extra_action_attacks"] == 1


def test_the_extra_pool_pays_only_its_verbs() -> None:
    hasted = {
        "action": 0, "bonus_action": 1, "surge_action": 0, "extra_action": 1,
        "extra_action_verbs": ["attack", "dash", "disengage", "hide"],
        "extra_action_attacks": 1,
    }
    assert action_pool_available(hasted, "action", "attack") is True
    assert action_pool_available(hasted, "action", "dash") is True
    assert action_pool_available(hasted, "action", "dodge") is False
    assert action_pool_available(hasted, "action", "cast_spell") is False
    assert action_pool_available(hasted, "action", "") is False
    assert action_pool_available(hasted, "bonus_action", "attack") is True
    assert action_pool_available(
        {**hasted, "bonus_action": 0}, "bonus_action", "",
    ) is False
    assert action_pool_available(
        {"action": 0, "surge_action": 1}, "action", "attack",
    ) is True
    assert action_pool_available({"action": 1}, "action", "dodge") is True
    assert extra_action_can_pay(hasted, "attack") is True
    assert extra_action_can_pay(hasted, "dodge") is False
    assert extra_action_can_pay({**hasted, "extra_action": 0}, "attack") is False


def test_cap_attack_budget_clamps_extra_and_slowed_attacks(catalog) -> None:
    registry = catalog.conditions
    assert cap_attack_budget(registry, {}, "action", 2, 1, {}) == (2, 1)
    # Haste's extra Attack is one attack only, even for a character with
    # Extra Attack; the bonded-only share is clamped with the total.
    assert cap_attack_budget(
        registry, {}, "extra_action", 2, 0, {"extra_action_attacks": 1},
    ) == (1, 0)
    assert cap_attack_budget(
        registry, {"slowed": {}}, "action", 2, 1, {},
    ) == (1, 0)
    assert cap_attack_budget(registry, {"slowed": {}}, "action", 1, 0, {}) == (1, 0)
    assert cap_attack_budget(registry, {}, "action", 1, 1, {}) == (1, 1)
    # 两个上限同时在：取更紧的那个。
    assert cap_attack_budget(
        registry, {"slowed": {}}, "extra_action", 2, 0,
        {"extra_action_attacks": 1},
    ) == (1, 0)
    # Slow 只管 Attack action：Multiattack 花的是动作，不是 Attack action。
    assert cap_attack_budget(
        registry, {"slowed": {}}, "action", 2, 1, {}, attack_action=False,
    ) == (2, 1)


def test_declared_subjects_caps_chosen_targets() -> None:
    candidates = [f"enemy:goblin-{index + 1}" for index in range(8)]
    zone = {"caster_id": MIRA}
    capped = declared_subjects(
        zone, candidates, {"subject": "chosen", "max_targets": 6},
        chosen=list(candidates),
    )
    assert capped == candidates[:6]
    assert declared_subjects(
        zone, candidates, {"subject": "chosen"}, chosen=candidates[:2],
    ) == candidates[:2]


# ---------------------------------------------------------------------------
# Haste end to end
# ---------------------------------------------------------------------------

def test_haste_doubles_speed_raises_ac_and_grants_dex_save_advantage(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    before_speed = int(_view(engine, instance)["speed"])
    before_ac = effective_armor_class(
        _view(engine, instance), engine.catalog.conditions,
    )

    _cast(engine, instance, "spell:haste", Rolls(), slot_level=3)

    applied = _conditions(instance)["hasted"]
    assert applied["armor_class_bonus"] == 2
    view = _view(engine, instance)
    assert effective_armor_class(view, engine.catalog.conditions) == before_ac + 2
    assert effective_speed(
        engine.catalog.conditions, _conditions(instance), before_speed,
    ) == before_speed * 2
    # 施法当回合的 economy 是回合开始时的快照，不被回溯修改。
    current = _combat(instance)["economy"]
    assert current["speed"] == before_speed
    assert "extra_action" not in current

    check = engine._saving_throw_check(
        instance, _combat(instance), view, PLAYER, "dex", 15, "enemy:goblin-1",
        [], SequenceRng([5, 16]),
    )
    assert check["advantage_mode"] == "advantage"
    assert {"code": "hasted", "mode": "advantage"} in check["advantage_sources"]
    assert check["rolls"] == [5, 16] and check["natural"] == 16

    # 优势只给敏捷豁免，不是所有豁免。
    wis = engine._saving_throw_check(
        instance, _combat(instance), view, PLAYER, "wis", 15, "enemy:goblin-1",
        [], SequenceRng([5]),
    )
    assert not wis.get("advantage_sources")
    assert wis["rolls"] == [5]


def test_haste_extra_action_is_a_per_turn_pool_with_one_attack(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    before_speed = int(_view(engine, instance)["speed"])
    _cast(engine, instance, "spell:haste", Rolls(), slot_level=3)
    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())

    economy = _combat(instance)["economy"]
    assert economy["actor_id"] == PLAYER
    assert economy["speed"] == before_speed * 2
    assert economy["movement"] == economy["speed"]
    assert economy["extra_action"] == 1
    assert economy["extra_action_verbs"] == ["attack", "dash", "disengage", "hide"]
    assert economy["extra_action_attacks"] == 1

    # 9 级圣武士本来一记 Attack action 打两下；额外动作那一击只打一下。
    assert engine._attacks_per_action(_view(engine, instance)) == 2
    events, _declined = _attack(engine, instance)
    spent = [
        row for row in events if row.get("type") == "dnd2024.attack.spent"
    ]
    assert len(spent) == 1
    assert spent[0]["resource"] == "extra_action"
    assert spent[0]["attacks_per_action"] == 1
    after = _combat(instance)["economy"]
    assert after["extra_action"] == 0
    assert after["action"] == 1
    assert after["attacks_remaining"] == 0

    # 真正的动作还在：第二次攻击打开完整的 Attack action 额度（两击）。
    events, _declined = _attack(engine, instance)
    spent = [
        row for row in events if row.get("type") == "dnd2024.attack.spent"
    ]
    assert spent[0]["resource"] == "action"
    assert spent[0]["attacks_per_action"] == 2
    after = _combat(instance)["economy"]
    assert after["action"] == 0
    assert after["attacks_remaining"] == 1

    events, _declined = _attack(engine, instance)
    assert _combat(instance)["economy"]["attacks_remaining"] == 0

    blocked = engine.resolve_intent(instance, _intent(
        instance, type="attack", target_id="enemy:goblin-1",
        weapon_ref=addressed_weapon_ref(instance, PLAYER, MELEE),
    ), SequenceRng([15, 3, 3, 3, 3]))
    assert blocked["ok"] is False
    assert "the Attack action is no longer available" in blocked["error"]

    # 额外动作是"每个回合"的：下一个自己的回合重新打开。
    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())
    assert _combat(instance)["economy"]["extra_action"] == 1


def test_haste_extra_pool_pays_only_its_own_verbs(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, "spell:haste", Rolls(), slot_level=3)
    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())

    # Dodge 不在词表里：花真正的动作，池子原样留着。
    events = _apply(engine, instance, engine.resolve_intent(
        instance, _intent(instance, type="dodge"), SequenceRng([]),
    ))
    spent = next(
        row for row in events if row.get("type") == "dnd2024.action.spent"
    )
    assert spent["resource"] == "action"
    economy = _combat(instance)["economy"]
    assert economy["action"] == 0 and economy["extra_action"] == 1

    # 池子还在，但法术不在词表里：动作已花，施法被拒，池子不动。
    blocked = engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref="spell:blur",
        target_id=PLAYER, slot_level=2,
    ), SequenceRng([]))
    assert blocked["ok"] is False
    assert "the action has already been spent" in blocked["error"]
    assert _combat(instance)["economy"]["extra_action"] == 1

    # Dash 在词表里：由额外动作支付，真正的动作仍是 0。
    events = _apply(engine, instance, engine.resolve_intent(
        instance, _intent(instance, type="dash"), SequenceRng([]),
    ))
    spent = next(
        row for row in events if row.get("type") == "dnd2024.action.spent"
    )
    assert spent["resource"] == "extra_action"
    economy = _combat(instance)["economy"]
    assert economy["extra_action"] == 0 and economy["action"] == 0

    blocked = engine.resolve_intent(instance, _intent(
        instance, type="hide",
    ), SequenceRng([]))
    assert blocked["ok"] is False
    assert "the action has already been spent" in blocked["error"]


def test_haste_ends_when_concentration_moves_on(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    before_speed = int(_view(engine, instance)["speed"])
    _cast(engine, instance, "spell:haste", Rolls(), slot_level=3)
    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())
    assert _combat(instance)["economy"]["extra_action"] == 1

    _cast(engine, instance, "spell:blur", Rolls(), slot_level=2)

    assert "hasted" not in _conditions(instance)
    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())
    economy = _combat(instance)["economy"]
    assert "extra_action" not in economy
    assert "extra_action_verbs" not in economy
    assert economy["speed"] == before_speed


# ---------------------------------------------------------------------------
# Slow end to end (grid: the cube needs geometry)
# ---------------------------------------------------------------------------

def _slow_combat(goblin_cells: tuple[tuple[int, int], ...]):
    engine, instance = _grid_instance()
    companion = _companion(
        "mira", "Mira", hp=400, slots={3: 2}, prepared=["spell:slow"],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = SAVE_DC
    _seed_companion(instance, companion)
    started = engine.resolve_intent(instance, {
        "intent_id": "start-slow", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**_goblin(), "id": f"goblin-{index + 1}"}
            for index in range(len(goblin_cells))
        ],
    }, SequenceRng([20] + [1] * 80))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:slow", "width": 24, "height": 20, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    positions = {
        MIRA: CASTER_CELL, PLAYER: (0, 0),
        **{
            f"enemy:goblin-{index + 1}": cell
            for index, cell in enumerate(goblin_cells)
        },
    }
    combat["spatial_position"] = {
        actor_id: {"x": cell[0], "y": cell[1], "footprint": {"w": 1, "h": 1}}
        for actor_id, cell in positions.items()
    }
    _set_turn(engine, instance, MIRA)
    return engine, instance


def _cast_slow(engine, instance, target_ids, *, rolls=None) -> dict:
    return engine.resolve_intent(instance, {
        "intent_id": f"cast:slow:{ruleset_runtime.state(instance)['version']}",
        "type": "cast_spell", "submitted_by": "gm", "actor_id": MIRA,
        "spell_ref": "spell:slow", "slot_level": 3,
        "area_origin": dict(ORIGIN), "target_ids": list(target_ids),
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng(list(rolls if rolls is not None else [1] * 400)))


def _saves(events: list[dict]) -> dict[str, bool]:
    return {
        str(event["actor_id"]): bool(event.get("success"))
        for event in events
        if event["type"] == "check.resolved"
        and str(event.get("kind")) == "saving_throw"
    }


def _grid_end_turn(engine, instance, *, rolls=()):
    state = ruleset_runtime.state(instance)
    combat = state["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    result = engine.resolve_intent(instance, {
        "intent_id": f"end:{actor}:{state['version']}", "type": "end_turn",
        "submitted_by": "gm", "actor_id": actor,
        "expected_version": state["version"],
    }, SequenceRng(list(rolls)))
    assert result["ok"], result
    assert engine.apply_batch(instance, result["event_batch"])["applied"]
    return actor, result["event_batch"]["events"]


def _finish_goblin_turn(engine, instance, *, rolls):
    """End turns until the goblin's own turn ends; dice go to that turn only."""

    for _ in range(12):
        combat = ruleset_runtime.state(instance)["combat"]
        current = str(combat["initiative"][int(combat["turn_index"])])
        ended, events = _grid_end_turn(
            engine, instance, rolls=rolls if current == GOBLIN else (),
        )
        if ended == GOBLIN:
            return events
    raise AssertionError("the goblin's turn end never happened")


def test_slow_caps_six_chosen_targets_and_halves_their_legs() -> None:
    cells = (
        (12, 10), (13, 10), (14, 10), (15, 10), (12, 11), (13, 11), (14, 11),
    )
    chosen = [f"enemy:goblin-{index + 1}" for index in range(7)]
    engine, instance = _slow_combat(cells)

    over = _cast_slow(engine, instance, chosen)
    assert over["ok"] is False
    assert "this spell affects at most 6 chosen targets" in over["error"]
    assert not ruleset_runtime.state(instance)["combat"].get("zones")

    resolved = _cast_slow(engine, instance, chosen[:6])
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)

    saved = _saves(events)
    for target_id in chosen[:6]:
        assert saved[target_id] is False
        assert "slowed" in _conditions(instance, target_id)
    assert "slowed" not in _conditions(instance, chosen[6])
    # 条件带上了冻结的重复豁免快照，而不是让结算期去猜 DC 或属性。
    meta = _conditions(instance, chosen[0])["slowed"]
    assert meta["save_repeat"] == {"ability": "wis", "dc": SAVE_DC}


def test_slow_applies_its_penalties_and_blocks_reactions() -> None:
    engine, instance = _slow_combat(((12, 10),))
    resolved = _cast_slow(engine, instance, [GOBLIN])
    events = _apply(engine, instance, resolved)

    applied = next(
        event for event in events
        if event["type"] == "condition.applied"
        and event.get("condition") == "slowed"
        and event.get("target_id") == GOBLIN
    )
    assert applied["save_repeat"] == {"ability": "wis", "dc": SAVE_DC}
    assert applied["source_spell_ref"] == "spell:slow"
    assert applied["concentration_owner"] == MIRA

    combat = ruleset_runtime.state(instance)["combat"]
    conditions = _conditions(instance, GOBLIN)
    assert "slowed" in conditions
    view = engine._actor_view(instance, combat, GOBLIN)
    assert effective_speed(engine.catalog.conditions, conditions, 30) == 15
    assert effective_armor_class(view, engine.catalog.conditions) == 10
    assert condition_flags(
        engine.catalog.conditions, conditions,
    )["cannot_take_reactions"] is True
    assert engine._reaction_eligible(combat, view) is False

    # 敏捷豁免 -2：哥布林敏捷豁免 +2，16 + 2 - 2 = 16。
    dex = engine._saving_throw_check(
        instance, combat, view, GOBLIN, "dex", 15, MIRA, [], SequenceRng([16]),
    )
    assert dex["saving_throw_bonus"] == -2
    assert dex["saving_throw_bonus_sources"] == [
        {"condition": "slowed", "bonus": -2},
    ]
    assert dex["total"] == 16 and dex["success"] is True
    # 惩罚只限敏捷豁免。
    wis = engine._saving_throw_check(
        instance, combat, view, GOBLIN, "wis", 15, MIRA, [], SequenceRng([16]),
    )
    assert "saving_throw_bonus" not in wis
    assert wis["total"] == 15


def test_slow_repeat_save_ends_the_condition_not_concentration() -> None:
    engine, instance = _slow_combat(((12, 10),))
    resolved = _cast_slow(engine, instance, [GOBLIN])
    assert resolved["ok"] is True, resolved
    _apply(engine, instance, resolved)
    assert "slowed" in _conditions(instance, GOBLIN)

    failed = _finish_goblin_turn(engine, instance, rolls=[1])
    check = next(
        event for event in failed
        if event["type"] == "check.resolved"
        and event.get("kind") == "saving_throw"
        and event.get("actor_id") == GOBLIN
    )
    assert check["success"] is False
    assert check["ability"] == "wis" and check["target"] == SAVE_DC
    assert "slowed" in _conditions(instance, GOBLIN)

    passed = _finish_goblin_turn(engine, instance, rolls=[20])
    check = next(
        event for event in passed
        if event["type"] == "check.resolved"
        and event.get("kind") == "saving_throw"
        and event.get("actor_id") == GOBLIN
    )
    assert check["success"] is True
    removed = [
        event for event in passed
        if event["type"] == "condition.removed"
        and event.get("condition") == "slowed"
        and event.get("target_id") == GOBLIN
    ]
    assert removed and removed[0]["reason"] == "save_repeat"
    assert "slowed" not in _conditions(instance, GOBLIN)
    # 重复豁免成功只结束这一个目标身上的状态，不拔掉施法者的专注。
    assert not [
        event for event in passed
        if event["type"] == "dnd2024.concentration.ended"
    ]
    assert ruleset_runtime.state(instance)["combat"].get("zones")


def test_slow_limits_the_attack_action_to_one_attack(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER, "condition": "slowed",
    }])

    view = _view(engine, instance)
    assert engine.features.attacks_per_action(view) == 2
    assert engine._attacks_per_action(view) == 1

    events, _declined = _attack(engine, instance)
    spent = next(
        row for row in events if row.get("type") == "dnd2024.attack.spent"
    )
    assert spent["resource"] == "action"
    assert spent["attacks_per_action"] == 1
    assert _combat(instance)["economy"]["attacks_remaining"] == 0

    blocked = engine.resolve_intent(instance, _intent(
        instance, type="attack", target_id="enemy:goblin-1",
        weapon_ref=addressed_weapon_ref(instance, PLAYER, MELEE),
    ), SequenceRng([15, 3, 3, 3, 3]))
    assert blocked["ok"] is False
    assert "the Attack action is no longer available" in blocked["error"]


def test_slow_allows_only_one_of_action_or_bonus_action(sheet) -> None:
    # 先花 Action：Bonus Action 法术被把住。
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[_enemy(position=30)])
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER, "condition": "slowed",
    }])
    _cast(engine, instance, "spell:haste", Rolls(), slot_level=3)
    blocked = engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref="spell:divine_favor",
        target_id=PLAYER, slot_level=1,
    ), SequenceRng([]))
    assert blocked["ok"] is False
    assert "your turn allows only one action or one Bonus Action" in blocked["error"]
    assert "you already chose to take an action" in blocked["error"]

    # 先花 Bonus Action：Action 法术被把住，但移动不在这两个选项里，仍可做。
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[_enemy(position=30)])
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER, "condition": "slowed",
    }])
    _cast(engine, instance, "spell:divine_favor", Rolls(), slot_level=1)
    moved = _move(engine, instance, 5)
    assert moved["ok"] is True
    blocked = engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref="spell:haste",
        target_id=PLAYER, slot_level=3,
    ), SequenceRng([3]))
    assert blocked["ok"] is False
    assert "your turn allows only one action or one Bonus Action" in blocked["error"]
    assert "you already chose to take a Bonus Action" in blocked["error"]


def test_turn_choice_limits_intersect_across_sources(sheet) -> None:
    engine, _instance = _setup(sheet)
    abjure = {"turn_choice_limit": ["move", "action", "bonus_action"]}
    slowed = {"turn_choice_limit": ["action", "bonus_action"]}

    # 两个来源的先后顺序（条件施加顺序）不改变结论：更严格的那组留下。
    assert engine._turn_choice_limit({"frightened": abjure, "slowed": {}}) == [
        "action", "bonus_action",
    ]
    assert engine._turn_choice_limit({"slowed": {}, "frightened": abjure}) == [
        "action", "bonus_action",
    ]
    assert engine._turn_choice_limit({"frightened": abjure}) == [
        "move", "action", "bonus_action",
    ]
    assert engine._turn_choice_limit({}) == []


def test_slow_does_not_cap_a_stat_block_multiattack() -> None:
    engine, instance = _multiattack_instance()
    _start_multiattack(engine, instance, _statblock_enemy(
        [_statblock_attack("rend-0", "Rend")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "repeat": {"attack_id": "rend-0", "count": 2}}],
    ))
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:beast-1",
        "condition": "slowed",
    }])

    events = _multiattack(engine, instance, rolls=[15, 2, 15, 2])

    attacks = [
        row for row in events
        if row.get("type") == "check.resolved" and row.get("kind") == "attack"
    ]
    assert len(attacks) == 2
    spent = [
        row for row in events if row.get("type") == "dnd2024.attack.spent"
    ]
    assert spent[0]["attacks_per_action"] == 2
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 0 and economy["attacks_remaining"] == 0


def test_slow_does_not_cap_a_multiattack_that_opens_with_a_save_action() -> None:
    engine, instance = _multiattack_instance()
    _start_multiattack(engine, instance, _statblock_enemy(
        [_statblock_attack("claw-0", "Claw")],
        [{"id": "multiattack-0", "name": "Multiattack", "kind": "multiattack",
          "combo": [
              {"action_id": "save-0", "count": 1},
              {"attack_id": "claw-0", "count": 2},
          ]},
         _save_action_blob()],
    ))
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:beast-1",
        "condition": "slowed",
    }])

    events = _multiattack(engine, instance, rolls=[1, 1, 1, 15, 2, 15, 2])

    attacks = [
        row for row in events
        if row.get("type") == "check.resolved" and row.get("kind") == "attack"
    ]
    assert len(attacks) == 2
    spent = [
        row for row in events if row.get("type") == "dnd2024.attack.spent"
    ]
    assert spent[0]["attacks_per_action"] == 2
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 0 and economy["attacks_remaining"] == 0
