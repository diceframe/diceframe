"""S0-SP-MB: Eldritch Blast's beams scale with character level, not dice.

No new mode, event or resolution branch: the cantrip declares
``target_count_by_level`` and turns off ``cantrip_damage_scaling``; the existing
repeat-target beam loop resolves each beam as an independent attack.  These
tests pin the loading rules for the two new keys, the single target-limit
formula shared by combat/view/field/exploration, and the Agonizing /
Repelling acceptance on multi-beam casts.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.action_adapter import (
    spell_dice_counts,
    spell_target_limit,
)
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.effect_items import SPELL_CASTING_SECTIONS
from src.rulesets.dnd2024.combat.spell_shapes import SPELL_MODE_SHAPES
from src.rulesets.dnd2024.field.engine import Dnd2024FieldEngine
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

import test_dnd2024_channel_healing as healing
import test_dnd2024_failed_d20_windows as windows
import test_dnd2024_free_casting as fc
from dnd2024_monk_common import SequenceRng, goblin, monk_draft
from test_dnd2024_combat import _instance_with_sheet
from test_dnd2024_survivor import _instance as _game_instance


def _field_instance(bundle, sheet: dict):
    return _game_instance(bundle, sheet)[1]

LOCALE = "en"
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"
CHOICE_ID = "invocations"
CANTRIPS = ("spell:eldritch_blast", "spell:chill_touch", "spell:poison_spray")
PREPARED = (
    "spell:hex", "spell:charm_person", "spell:hellish_rebuke",
    "spell:bane", "spell:expeditious_retreat",
)
ABILITIES = {"str": 8, "dex": 14, "con": 13, "int": 10, "wis": 12, "cha": 15}
AGONIZING = {"ref": "feature:agonizing_blast", "object_ref": "spell:eldritch_blast"}
REPELLING = {"ref": "feature:repelling_blast", "object_ref": "spell:eldritch_blast"}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _catalog_bundle(base, **override):
    class _Bundle:
        def get(self, kind, ident=None):
            if kind == "combat_catalog":
                raw = deepcopy(base.get(kind, ident))
                raw.update(deepcopy(override))
                return raw
            return base.get(kind, ident)

        def list(self, kind):
            return base.list(kind)

    return _Bundle()


def _shipped_effects(bundle) -> dict:
    return deepcopy(bundle.get("combat_catalog", "srd_combat_core")["spell_effects"])


# ---------------------------------------------------------------------------
# D1–D4: the two new keys load, validate, and belong to the attack shape
# ---------------------------------------------------------------------------


def test_eldritch_blast_loads_with_beam_scaling_and_no_dice_scaling(bundle) -> None:
    effect = Dnd2024CombatCatalog.from_bundle(bundle).spell_effects["eldritch_blast"]
    assert effect["target_count"] == 1
    assert effect["target_count_by_level"] == {"5": 2, "11": 3, "17": 4}
    assert effect["repeat_targets"] is True
    assert effect["cantrip_damage_scaling"] is False


@pytest.mark.parametrize(
    "tiers",
    [
        "beams",                        # not an object
        {},                             # empty
        {"1": 2},                       # threshold below 2
        {"21": 2},                      # above the level cap
        {"5x": 2},                      # not a decimal integer
        {"05": 2},                      # not canonical
        {" 5": 2},                      # whitespace is not canonical
        {"abc": 2},                     # not a number
        {"²": 2},                       # non-ASCII digit: catalog error, not ValueError
        {5: 2},                         # key must be a string
        {"5": "2"},                     # count must be an integer
        {"5": True},                    # bool is not an integer count
        {"5": 0},                       # count below 1
        {"5": 11},                      # above the cap
        {"5": 2, "11": 2},              # counts must strictly increase
        {"5": 3, "11": 2},              # counts must strictly increase
        {"5": 1},                       # must exceed the base target_count
    ],
)
def test_catalog_rejects_invalid_target_count_by_level(bundle, tiers) -> None:
    effects = _shipped_effects(bundle)
    entry = {**effects["eldritch_blast"], "target_count_by_level": tiers}
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog.from_bundle(
            _catalog_bundle(bundle, spell_effects={"eldritch_blast": entry}),
        )
    assert "eldritch_blast" in str(caught.value)


def test_catalog_rejects_level_tiers_below_the_base_or_above_it(bundle) -> None:
    effects = _shipped_effects(bundle)
    below = {**effects["eldritch_blast"], "target_count_by_level": {"5": 2}}
    with pytest.raises(CombatCatalogError):
        Dnd2024CombatCatalog.from_bundle(
            _catalog_bundle(bundle, spell_effects={
                "eldritch_blast": {**below, "target_count": 2},
            }),
        )


def test_catalog_rejects_target_count_by_level_on_a_non_cantrip(bundle) -> None:
    effects = _shipped_effects(bundle)
    entry = {
        **effects["scorching_ray"], "target_count_by_level": {"5": 4},
    }
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog.from_bundle(
            _catalog_bundle(bundle, spell_effects={"scorching_ray": entry}),
        )
    assert "scorching_ray" in str(caught.value)


def test_catalog_rejects_mixing_beam_scaling_with_upcast_targets(bundle) -> None:
    effects = _shipped_effects(bundle)
    entry = {**effects["eldritch_blast"], "upcast_target_count": 1}
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog.from_bundle(
            _catalog_bundle(bundle, spell_effects={"eldritch_blast": entry}),
        )
    assert "eldritch_blast" in str(caught.value)


def test_catalog_rejects_a_non_boolean_cantrip_damage_scaling(bundle) -> None:
    effects = _shipped_effects(bundle)
    for bad in ("no", 1):
        entry = {**effects["eldritch_blast"], "cantrip_damage_scaling": bad}
        with pytest.raises(CombatCatalogError) as caught:
            Dnd2024CombatCatalog.from_bundle(
                _catalog_bundle(bundle, spell_effects={"eldritch_blast": entry}),
            )
        assert "eldritch_blast" in str(caught.value)


def test_catalog_rejects_cantrip_damage_scaling_on_a_leveled_spell(bundle) -> None:
    effects = _shipped_effects(bundle)
    entry = {**effects["scorching_ray"], "cantrip_damage_scaling": False}
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog.from_bundle(
            _catalog_bundle(bundle, spell_effects={"scorching_ray": entry}),
        )
    assert "scorching_ray" in str(caught.value)


def test_catalog_rejects_cantrip_damage_scaling_outside_the_attack_shape(bundle) -> None:
    effects = _shipped_effects(bundle)
    entry = {**effects["fireball"], "cantrip_damage_scaling": False}
    with pytest.raises(CombatCatalogError) as caught:
        Dnd2024CombatCatalog.from_bundle(
            _catalog_bundle(bundle, spell_effects={"fireball": entry}),
        )
    assert "fireball" in str(caught.value)


def test_both_scaling_keys_are_in_the_attack_shape_and_scaling_section() -> None:
    keys = SPELL_MODE_SHAPES["spell_attack"].keys
    assert {"target_count_by_level", "cantrip_damage_scaling"} <= keys
    assert SPELL_CASTING_SECTIONS["scaling"] == frozenset({
        "target_count_by_level", "cantrip_damage_scaling",
    })


# ---------------------------------------------------------------------------
# T1–T5: one target-limit formula
# ---------------------------------------------------------------------------


def test_spell_target_limit_upcasts_and_twins_leveled_spells(bundle) -> None:
    effects = Dnd2024CombatCatalog.from_bundle(bundle).spell_effects
    effect, spell = effects["scorching_ray"], {"level": 2}
    assert spell_target_limit(effect, spell, 2) == 3
    assert spell_target_limit(effect, spell, 3) == 4
    assert spell_target_limit(effect, spell, 4) == 5
    assert spell_target_limit(effect, spell, 2, twinned=True) == 4


def test_upcast_target_bonus_means_one_and_twinning_needs_an_upcast_axis(bundle) -> None:
    bonus = {
        "mode": "spell_attack", "target_count": 1, "upcast_target_bonus": True,
    }
    spell = {"level": 1}
    assert spell_target_limit(bonus, spell, 1) == 1
    assert spell_target_limit(bonus, spell, 2) == 2
    assert spell_target_limit(bonus, spell, 1, twinned=True) == 2
    plain = {"mode": "spell_attack", "target_count": 1}
    assert spell_target_limit(plain, spell, 1, twinned=True) == 1
    effects = Dnd2024CombatCatalog.from_bundle(bundle).spell_effects
    blast = effects["eldritch_blast"]
    assert spell_target_limit(blast, {"level": 0}, 0, twinned=True, character_level=5) == 2


@pytest.mark.parametrize(
    ("level", "beams"),
    [(1, 1), (4, 1), (5, 2), (10, 2), (11, 3), (16, 3), (17, 4), (20, 4)],
)
def test_spell_target_limit_reads_each_eldritch_blast_threshold(
    bundle, level, beams,
) -> None:
    effect = Dnd2024CombatCatalog.from_bundle(bundle).spell_effects["eldritch_blast"]
    assert spell_target_limit(
        effect, {"level": 0}, 0, character_level=level,
    ) == beams


def test_zero_level_tiers_ignore_the_slot_level_and_repeat_flag(bundle) -> None:
    effect = Dnd2024CombatCatalog.from_bundle(bundle).spell_effects["eldritch_blast"]
    spell = {"level": 0}
    for slot in (0, 1, 3):
        assert spell_target_limit(effect, spell, slot, character_level=11) == 3
    without_repeat = {key: value for key, value in effect.items()
                      if key != "repeat_targets"}
    assert spell_target_limit(
        without_repeat, spell, 0, character_level=11,
    ) == 3


def test_base_target_count_semantics_are_unchanged(bundle) -> None:
    effects = Dnd2024CombatCatalog.from_bundle(bundle).spell_effects
    assert spell_target_limit(effects["bless"], {"level": 1}, 1) == 3
    # S0-SP-MM turned Magic Missile into three darts; a spell without a
    # `target_count` (Color Spray) still defaults to one target.
    assert spell_target_limit(effects["magic_missile"], {"level": 1}, 1) == 3
    assert spell_target_limit(effects["color_spray"], {"level": 1}, 1) == 1
    assert spell_target_limit(effects["longstrider"], {"level": 1}, 2) == 2


# ---------------------------------------------------------------------------
# helpers for end-to-end combat
# ---------------------------------------------------------------------------


def _warlock_sheet() -> dict:
    runtime = Dnd2024Runtime()
    draft = monk_draft(runtime)
    requirements = Dnd2024SpellSelection(runtime.load_bundle(LOCALE)).requirements(
        WARLOCK, 1,
    )
    draft.update(
        class_ref=WARLOCK,
        class_skill_refs=["skill:arcana", "skill:deception"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:warlock_a",
        base_abilities=dict(ABILITIES),
        name="Warlock",
        class_spell_choices={
            "cantrip_refs": list(CANTRIPS)[: int(requirements["cantrip_count"])],
            "prepared_spell_refs": list(PREPARED)[
                : int(requirements["prepared_spell_count"])
            ],
            "spellbook_refs": [],
        },
    )
    return runtime.finalize_character(None, draft)


def _enemy(enemy_id: str = "goblin-1", *, position: int = 30, hp: int = 100) -> dict:
    profile = goblin(position=position, hp=hp)
    profile["id"] = enemy_id
    return profile


def _start(sheet: dict, enemies: list[dict] | None = None) -> tuple[object, object]:
    engine, instance = _instance_with_sheet(sheet)
    enemy_list = list(enemies) if enemies is not None else [_enemy()]
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemy_list,
    }, SequenceRng([20, *[1 for _ in enemy_list]]))
    assert resolved["ok"], resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]
    state = ruleset_runtime.state(instance)["combat"]
    assert state["initiative"][0] == "player:gm"
    for enemy in enemy_list:
        state["enemies"][enemy["id"]]["size"] = "medium"
    return engine, instance


def _combat(
    *, level: int = 5, invocations: list | None = None, enemies: list[dict] | None = None,
) -> tuple[object, object]:
    sheet = _warlock_sheet()
    character = sheet["ruleset_character"]
    character["build"]["level"] = level
    character["build"]["class_levels"] = [{"class_ref": WARLOCK, "level": level}]
    if invocations is not None:
        character.setdefault("features", {})["feature_choices"] = [{
            "owner": WARLOCK, "feature_id": POOL, "choice_id": CHOICE_ID,
            "selected_refs": list(invocations), "granted_level": level,
        }]
    return _start(sheet, enemies)


_CASTS = {"count": 0}


def _cast(engine, instance, intent: dict, rolls=()):
    _CASTS["count"] += 1
    return engine.resolve_intent(instance, {
        "intent_id": f"mb-{_CASTS['count']}",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": "gm",
        "actor_id": "player:gm",
        **intent,
    }, SequenceRng(list(rolls)))


def _apply(engine, instance, resolved: dict) -> list[dict]:
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return events


def _blast(engine, instance, targets: list[str], *, rolls=(), **extra) -> list[dict]:
    resolved = _cast(engine, instance, {
        "type": "cast_spell", "spell_ref": "spell:eldritch_blast",
        "slot_level": 0, "target_ids": list(targets), **extra,
    }, rolls=rolls)
    return _apply(engine, instance, resolved)


def _validate(engine, instance, targets: list[str], **extra) -> dict:
    state = ruleset_runtime.state(instance)
    return engine.validate_intent(instance, {
        "intent_id": f"validate-mb-{state['version']}",
        "type": "cast_spell", "spell_ref": "spell:eldritch_blast",
        "slot_level": 0, "target_ids": list(targets),
        "expected_version": state["version"],
        "submitted_by": "gm", "actor_id": "player:gm", **extra,
    })


def _events(events: list[dict], event_type: str, **match) -> list[dict]:
    return [
        event for event in events
        if event["type"] == event_type
        and all(event.get(key) == value for key, value in match.items())
    ]


def _checks(events: list[dict]) -> list[dict]:
    return _events(events, "check.resolved", kind="spell_attack")


def _damages(events: list[dict]) -> list[dict]:
    return [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp" and not event.get("healing")
    ]


# ---------------------------------------------------------------------------
# E1–E12: Eldritch Blast beams resolve as independent attacks
# ---------------------------------------------------------------------------


def test_level_five_blast_fires_two_one_die_beams_at_one_target() -> None:
    engine, instance = _combat(level=5)
    events = _blast(engine, instance, ["enemy:goblin-1"] * 2, rolls=[15, 7, 12, 4])

    checks = _checks(events)
    assert [check["natural"] for check in checks] == [15, 12]
    assert [len(check["rolls"]) for check in checks] == [1, 1]
    damages = _damages(events)
    assert [damage["rolls"] for damage in damages] == [[7], [4]]
    assert [damage["amount"] for damage in damages] == [7, 4]
    assert sum(damage["amount"] for damage in damages) == 11


@pytest.mark.parametrize(
    ("level", "beams"),
    [(1, 1), (4, 1), (5, 2), (10, 2), (11, 3), (16, 3), (17, 4), (20, 4)],
)
def test_blast_beams_scale_with_character_level(level, beams) -> None:
    engine, instance = _combat(level=level)
    rolls = [15, 1, 15, 2, 15, 3, 15, 4][: 2 * beams]
    events = _blast(engine, instance, ["enemy:goblin-1"] * beams, rolls=rolls)

    checks = _checks(events)
    assert len(checks) == beams
    assert all(check["success"] for check in checks)
    damages = _damages(events)
    assert [damage["rolls"] for damage in damages] == [[i] for i in range(1, beams + 1)]
    assert [damage["amount"] for damage in damages] == list(range(1, beams + 1))


def test_beams_split_across_two_targets_independently() -> None:
    enemies = [_enemy("goblin-1", position=30), _enemy("goblin-2", position=35)]
    engine, instance = _combat(level=5, enemies=enemies)
    events = _blast(
        engine, instance, ["enemy:goblin-1", "enemy:goblin-2"],
        rolls=[15, 6, 12, 3],
    )

    checks = _checks(events)
    assert [check["target_id"] for check in checks] == [
        "enemy:goblin-1", "enemy:goblin-2",
    ]
    damages = _damages(events)
    assert [(d["target_id"], d["amount"]) for d in damages] == [
        ("enemy:goblin-1", 6), ("enemy:goblin-2", 3),
    ]


def test_too_many_beams_are_refused_without_spending_the_action() -> None:
    engine, instance = _combat(level=5)
    before = deepcopy(ruleset_runtime.state(instance))
    refused = _cast(engine, instance, {
        "type": "cast_spell", "spell_ref": "spell:eldritch_blast",
        "slot_level": 0, "target_ids": ["enemy:goblin-1"] * 3,
    }, rolls=[15, 1, 15, 2, 15, 3])
    assert refused["ok"] is False
    assert refused["error"] == "spell requires 1 to 2 unique targets"
    assert "event_batch" not in refused
    assert ruleset_runtime.state(instance) == before


def test_level_eleven_allows_three_beams_but_refuses_four() -> None:
    engine, instance = _combat(level=11)
    assert _validate(engine, instance, ["enemy:goblin-1"] * 3)["ok"] is True
    refused = _validate(engine, instance, ["enemy:goblin-1"] * 4)
    assert refused["ok"] is False
    assert refused["error"] == "spell requires 1 to 3 unique targets"
    fewer = _validate(engine, instance, ["enemy:goblin-1"])
    assert fewer["ok"] is True


def test_a_single_critical_beam_only_doubles_its_own_dice() -> None:
    engine, instance = _combat(level=5)
    events = _blast(
        engine, instance, ["enemy:goblin-1"] * 2,
        rolls=[20, 3, 4, 10, 5],
    )
    checks = _checks(events)
    assert [check["critical"] for check in checks] == [True, False]
    damages = _damages(events)
    assert [damage["critical"] for damage in damages] == [True, False]
    assert [damage["rolls"] for damage in damages] == [[3, 4], [5]]
    assert [damage["amount"] for damage in damages] == [7, 5]


def test_one_missed_beam_does_not_stop_the_other() -> None:
    engine, instance = _combat(level=5)
    events = _blast(engine, instance, ["enemy:goblin-1"] * 2, rolls=[1, 15, 7])

    checks = _checks(events)
    assert [check["success"] for check in checks] == [False, True]
    damages = _damages(events)
    assert len(damages) == 1
    assert damages[0]["amount"] == 7


def test_resistance_applies_to_each_beam_on_its_own_target() -> None:
    resistant = _enemy("goblin-1", position=30)
    resistant["resist_damage_types"] = ["force"]
    plain = _enemy("goblin-2", position=35)
    engine, instance = _combat(level=5, enemies=[resistant, plain])
    events = _blast(
        engine, instance, ["enemy:goblin-1", "enemy:goblin-2"],
        rolls=[15, 9, 12, 5],
    )
    damages = _damages(events)
    assert [(d["target_id"], d["amount"]) for d in damages] == [
        ("enemy:goblin-1", 4), ("enemy:goblin-2", 5),
    ]
    assert damages[0].get("resisted") is True
    assert "resisted" not in damages[1]


def test_agonizing_blast_adds_charisma_to_every_beam() -> None:
    charisma = (ABILITIES["cha"] - 10) // 2
    engine, instance = _combat(level=5, invocations=[AGONIZING])
    events = _blast(engine, instance, ["enemy:goblin-1"] * 2, rolls=[15, 3, 12, 4])
    damages = _damages(events)
    assert [damage["amount"] for damage in damages] == [3 + charisma, 4 + charisma]

    plain_engine, plain_instance = _combat(level=5)
    plain = _damages(_blast(
        plain_engine, plain_instance, ["enemy:goblin-1"] * 2, rolls=[15, 3, 12, 4],
    ))
    assert [damage["amount"] for damage in plain] == [3, 4]


def test_agonizing_blast_ignores_other_cantrips_and_missed_beams() -> None:
    charisma = (ABILITIES["cha"] - 10) // 2
    other = {"ref": "feature:agonizing_blast", "object_ref": "spell:chill_touch"}
    engine, instance = _combat(level=5, invocations=[other])
    unbound = _damages(_blast(
        engine, instance, ["enemy:goblin-1"] * 2, rolls=[15, 3, 12, 4],
    ))
    assert [damage["amount"] for damage in unbound] == [3, 4]

    engine, instance = _combat(level=5, invocations=[AGONIZING])
    mixed = _damages(_blast(
        engine, instance, ["enemy:goblin-1"] * 2, rolls=[1, 15, 4],
    ))
    assert [damage["amount"] for damage in mixed] == [4 + charisma]


def test_multiple_beams_combine_toward_one_defeat() -> None:
    charisma = (ABILITIES["cha"] - 10) // 2
    engine, instance = _combat(
        level=5, invocations=[AGONIZING], enemies=[_enemy(hp=10)],
    )
    events = _blast(engine, instance, ["enemy:goblin-1"] * 2, rolls=[15, 3, 12, 4])
    damages = _damages(events)
    assert [damage["amount"] for damage in damages] == [3 + charisma, 4 + charisma]
    ended = _events(events, "dnd2024.combat.ended", reason="victory")
    assert len(ended) == 1
    assert ruleset_runtime.state(instance)["combat"]["status"] == "ended"


def test_repelling_blast_pushes_for_each_hit_and_the_reducer_accumulates() -> None:
    engine, instance = _combat(level=5, invocations=[REPELLING])
    events = _blast(
        engine, instance, ["enemy:goblin-1"] * 2,
        rolls=[15, 2, 12, 3], spell_push_ft=10,
    )
    pushes = _events(events, "dnd2024.position.changed", source_rider="repelling_blast")
    assert len(pushes) == 2
    assert [push["distance"] for push in pushes] == [10, 10]
    assert all(push["forced"] is True for push in pushes)
    positions = ruleset_runtime.state(instance)["combat"]["positions"]
    assert positions["enemy:goblin-1"] == 50


def test_repelling_blast_pushes_once_when_one_beam_misses() -> None:
    engine, instance = _combat(level=5, invocations=[REPELLING])
    events = _blast(
        engine, instance, ["enemy:goblin-1"] * 2,
        rolls=[1, 15, 2], spell_push_ft=10,
    )
    pushes = _events(events, "dnd2024.position.changed", source_rider="repelling_blast")
    assert len(pushes) == 1
    assert ruleset_runtime.state(instance)["combat"]["positions"][
        "enemy:goblin-1"
    ] == 40


def test_repelling_blast_does_not_push_a_huge_target_on_any_beam() -> None:
    engine, instance = _combat(level=5, invocations=[REPELLING])
    ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["size"] = "huge"
    events = _blast(
        engine, instance, ["enemy:goblin-1"] * 2,
        rolls=[15, 2, 12, 3], spell_push_ft=10,
    )
    assert not _events(
        events, "dnd2024.position.changed", source_rider="repelling_blast",
    )
    assert len(_damages(events)) == 2


def test_repelling_blast_still_refuses_more_than_ten_feet() -> None:
    engine, instance = _combat(level=5, invocations=[REPELLING])
    refused = _cast(engine, instance, {
        "type": "cast_spell", "spell_ref": "spell:eldritch_blast",
        "slot_level": 0, "target_ids": ["enemy:goblin-1"] * 2,
        "spell_push_ft": 15,
    }, rolls=[15, 2, 12, 3])
    assert refused["ok"] is False
    assert "at most 10 feet" in refused["error"]


def test_duplicate_targets_still_refused_for_a_non_repeat_spell(bundle) -> None:
    sheet = deepcopy(healing._paladin_sheet(bundle, 5))
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    for key in ("prepared_spell_refs", "spellbook_refs"):
        if "spell:bless" not in block[key]:
            block[key].append("spell:bless")
    engine, instance = _start(sheet)
    state = ruleset_runtime.state(instance)
    rejected = engine.validate_intent(instance, {
        "intent_id": "validate-bless", "type": "cast_spell",
        "expected_version": state["version"], "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:bless", "slot_level": 1,
        "target_ids": ["enemy:goblin-1"] * 3,
    })
    assert rejected["ok"] is False
    assert "unique targets" in rejected["error"]


@pytest.mark.parametrize(
    ("spell", "sides"),
    [("fire_bolt", 10), ("ray_of_frost", 8), ("chill_touch", 10), ("sacred_flame", 8)],
)
def test_other_cantrips_still_scale_their_damage_dice(bundle, spell, sides) -> None:
    effect = Dnd2024CombatCatalog.from_bundle(bundle).spell_effects[spell]
    assert "cantrip_damage_scaling" not in effect
    for level, count in ((1, 1), (5, 2), (11, 3), (17, 4)):
        assert spell_dice_counts(
            effect["damage"], effect.get("upcast_damage"), 0, 0,
            {"build": {"level": level}},
        ) == (count, sides, 0)
    assert spell_dice_counts(
        "1d10", None, 0, 0, {"build": {"level": 5}},
        cantrip_damage_scaling=False,
    ) == (1, 10, 0)


def test_advantage_condition_is_spent_by_the_first_beam_only() -> None:
    engine, instance = _combat(level=5)
    ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"]["conditions"][
        "next_attack_advantage"
    ] = {"source": "test"}
    events = _blast(
        engine, instance, ["enemy:goblin-1"] * 2,
        rolls=[10, 10, 1, 15, 2],
    )
    checks = _checks(events)
    assert [check["advantage_mode"] for check in checks] == ["advantage", ""]
    assert [len(check["rolls"]) for check in checks] == [2, 1]
    removed = _events(events, "condition.removed", condition="next_attack_advantage")
    assert len(removed) == 1
    assert "next_attack_advantage" not in ruleset_runtime.state(instance)["combat"][
        "enemies"
    ]["goblin-1"]["conditions"]


def test_bless_adds_a_d4_to_each_beam() -> None:
    engine, instance = _combat(level=5)
    instance.get_character_sheet("gm")["ruleset_character"].setdefault(
        "conditions", {},
    )["blessed"] = {"source": "test"}
    events = _blast(
        engine, instance, ["enemy:goblin-1"] * 2,
        rolls=[10, 3, 1, 10, 4, 2],
    )
    checks = _checks(events)
    assert [check["check_bonus"] for check in checks] == [3, 4]
    assert [check["total"] for check in checks] == [
        check["natural"] + check["modifier"] + check["check_bonus"]
        for check in checks
    ]
    assert _damages(events) and [d["amount"] for d in _damages(events)] == [1, 2]


# ---------------------------------------------------------------------------
# E13–E14: projection, exploration and field share the same formula
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("level", "count"), [(1, 1), (5, 2), (11, 3)])
def test_projection_resolves_blast_targets_by_character_level(level, count) -> None:
    engine, instance = _combat(level=level)
    action = next(
        row for row in engine.available_intents(instance, "gm")
        if row["type"] == "cast_spell"
    )
    row = next(
        item for item in action["spells"] if item["spell_ref"] == "spell:eldritch_blast"
    )
    assert row["target_count"] == count
    assert row["upcast_target_count"] == 0
    assert row["repeat_targets"] is True
    assert row["available_slot_levels"] == [0]


def _exploration_intent(instance, spell_ref: str, slot_level: int = 0, **extra) -> dict:
    state = ruleset_runtime.state(instance)
    return {
        "intent_id": f"exp-{state.get('version', 0)}",
        "type": "exploration.cast_spell",
        "submitted_by": "gm", "actor_id": "player:gm",
        "expected_version": state.get("version", 0),
        "spell_ref": spell_ref, "slot_level": slot_level,
        "target_ids": ["player:gm"], **extra,
    }


def test_exploration_bless_uses_the_shared_target_limit(runtime) -> None:
    draft = windows.monk_draft(runtime)
    draft["feat_choice_answers"]["feat:magic_initiate_cleric"] = {
        "spellcasting_ability": ["wis"],
        "cantrips": ["sacred_flame", "spare_the_dying"],
        "level_1_spell": ["bless"],
    }
    sheet = runtime.finalize_character(None, draft)
    _combat_engine, instance = windows.monk_instance(runtime, sheet)
    engine = runtime._exploration_engine(LOCALE)
    assert engine.validate_intent(
        instance, _exploration_intent(instance, "spell:bless"),
    )["ok"] is True
    refused = engine.validate_intent(
        instance,
        _exploration_intent(instance, "spell:bless", target_ids=["player:gm"] * 4),
    )
    assert refused["ok"] is False
    assert refused["error"] == "spell requires 1 to 3 unique targets"


def test_exploration_longstrider_at_second_slot_allows_two_targets(runtime) -> None:
    sheet = fc._sheet(runtime, "class:wizard", 5)
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    for key in ("prepared_spell_refs", "spellbook_refs"):
        if "spell:longstrider" not in block[key]:
            block[key].append("spell:longstrider")
    _combat_engine, instance = windows.monk_instance(runtime, sheet)
    engine = runtime._exploration_engine(LOCALE)
    refused = engine.validate_intent(
        instance,
        _exploration_intent(
            instance, "spell:longstrider", 2, target_ids=["player:gm"] * 3,
        ),
    )
    assert refused["ok"] is False
    assert refused["error"] == "spell requires 1 to 2 unique targets"


def test_field_longstrider_and_bless_use_the_shared_target_limit(runtime, bundle) -> None:
    sheet = deepcopy(healing._cleric_sheet(bundle, 5))
    block = sheet["ruleset_character"]["spellcasting"]["class"]
    for ref in ("spell:bless", "spell:longstrider"):
        for key in ("prepared_spell_refs", "spellbook_refs"):
            if ref not in block[key]:
                block[key].append(ref)
    instance = _field_instance(runtime.load_bundle(LOCALE), sheet)
    engine = Dnd2024FieldEngine(runtime.load_bundle(LOCALE), EncounterAccess.sandbox())
    for ref, slot, limit, targets in (
        ("spell:bless", 1, 3, 4),
        ("spell:longstrider", 2, 2, 3),
    ):
        state = ruleset_runtime.state(instance)
        refused = engine.validate_intent(instance, {
            "intent_id": f"field-{ref}-{state.get('version', 0)}",
            "type": "cast_spell", "expected_version": state.get("version", 0),
            "submitted_by": "gm", "actor_id": "player:gm",
            "spell_ref": ref, "slot_level": slot,
            "target_ids": ["player:gm"] * targets,
        })
        assert refused["ok"] is False
        assert refused["error"] == f"spell requires 1 to {limit} unique targets"


def test_eldritch_blast_is_still_refused_outside_combat(runtime) -> None:
    sheet = _warlock_sheet()
    _combat_engine, instance = windows.monk_instance(runtime, sheet)
    engine = runtime._exploration_engine(LOCALE)
    refused = engine.validate_intent(
        instance, _exploration_intent(instance, "spell:eldritch_blast"),
    )
    assert refused["ok"] is False
    assert refused["error"] == "this spell has no exploration-safe deterministic effect"
