"""IT-12: worn Advantage scopes (skills, initiative, saves against spells).

Four B-bucket rows whose only gap was ``worn_advantage`` are landed with a new
``worn`` mode:

* Boots of Elvenkind  -> Dexterity (Stealth) checks;
* Eyes of the Eagle   -> Wisdom (Perception) checks that rely on sight;
* Mantle of Spell Resistance (attuned) -> saving throws against spells;
* Sentinel Shield     -> Initiative and Wisdom (Perception) checks (AC +2).

The tests pin the load boundary, the single aggregation entry point, the
projection, and the three consuming authorities (Hide/skill check, saving
throw, initiative roll).  Every end-to-end assertion reads the emitted event
or the recorded initiative roll, never a recomputed value.
"""

from __future__ import annotations

import copy
import json

import pytest

from dnd2024_monk_common import (
    SequenceRng,
    goblin,
    grant_hide_footing,
    monk_instance,
)
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_item_declarations,
    validate_worn_declaration,
)
from src.rulesets.dnd2024.items.worn import (
    WORN_MODE_KEYS,
    worn_advantage_sources,
    worn_effects,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

BOOTS = "item:boots_of_elvenkind"
EYES = "item:eyes_of_the_eagle"
MANTLE = "item:mantle_of_spell_resistance"
SHIELD = "item:sentinel_shield"

#: bundle id -> (English name, zh-CN name, rarity, attunement, item_type,
#:               page, SRD number, worn rows)
IT12_ITEMS = {
    "boots_of_elvenkind": (
        "Boots of Elvenkind", "精灵靴", "uncommon", False, "wondrous",
        213, 23, [{"mode": "advantage", "scope": "skill:stealth"}],
    ),
    "eyes_of_the_eagle": (
        "Eyes of the Eagle", "鹰之眼", "uncommon", False, "wondrous",
        221, 77, [{"mode": "advantage", "scope": "skill:perception:sight"}],
    ),
    "mantle_of_spell_resistance": (
        "Mantle of Spell Resistance", "法术抗性披风", "rare", True, "wondrous",
        229, 117, [{"mode": "advantage", "scope": "spell_save"}],
    ),
    "sentinel_shield": (
        "Sentinel Shield", "哨兵盾牌", "uncommon", False, "shield",
        243, 202, [
            {"mode": "advantage", "scope": "initiative"},
            {"mode": "advantage", "scope": "skill:perception"},
        ],
    ),
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


class _ItemPatchedBundle:
    """Patch one item row while keeping the real catalogs (skills included)."""

    def __init__(self, bundle, item_id: str, item: dict) -> None:
        self._bundle = bundle
        self._item_id = item_id
        self._item = item

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item" and entity_id == self._item_id:
            return copy.deepcopy(self._item)
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        rows = self._bundle.list(kind)
        if kind != "item":
            return rows
        return [
            copy.deepcopy(self._item)
            if str(row.get("id") or "") == self._item_id else row
            for row in rows
        ]

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _patched_item(bundle, item_id: str, mutate):
    item = copy.deepcopy(bundle.get("item", item_id))
    mutate(item)
    return _ItemPatchedBundle(bundle, item_id, item)


def _sheet(runtime, preset_id: str, *, equipment=(), attuned=()):
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == preset_id
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Advantage Hero"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    sheet["equipment"] = [
        {"name": ref.removeprefix("item:"), "item_ref": ref} for ref in equipment
    ]
    sheet["inventory"] = []
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        sheet, frozenset({"equipment"}),
    )
    return sheet


def _combat(runtime, sheet, rolls: list[int]):
    engine, instance = monk_instance(runtime, sheet)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin()],
    }, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _view(engine, instance) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._actor_view(instance, combat, "player:gm")


def _hide(engine, instance, rolls: list[int]) -> dict:
    grant_hide_footing(engine, instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "hide-1", "type": "hide", "submitted_by": "gm",
        "actor_id": "player:gm",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "check.resolved" and event.get("kind") == "hide"
    )


# --------------------------------------------------------------------------
# 1. Data + declaration validation
# --------------------------------------------------------------------------

def test_four_items_declare_worn_advantage_and_are_localized(runtime) -> None:
    for locale, name_index in (("en", 0), ("zh-CN", 1)):
        bundle = runtime.load_bundle(locale)
        for item_id, expected in IT12_ITEMS.items():
            item = bundle.get("item", item_id)
            assert item["automation_level"] == "deterministic", item_id
            assert item["item_type"] == expected[4], item_id
            assert item["rarity"] == expected[2], item_id
            assert item["requires_attunement"] == expected[3], item_id
            assert item["worn"] == expected[7], item_id
            assert item["source_ref"] == (
                "dmg-2024:treasure:" + item_id.replace("_", "-")
            ), item_id
            assert item["srd_scope"] == (
                f"srd-5.2.1:p{expected[5]}:magic-item:{expected[6]}"
            ), item_id
            assert item["name"] == expected[name_index], (locale, item_id)


def test_advantage_mode_requires_scope_and_has_no_extra_keys() -> None:
    assert WORN_MODE_KEYS["advantage"] == frozenset({"mode", "scope"})


@pytest.mark.parametrize(
    ("rows", "needle"),
    [
        ([{"mode": "advantage"}], "worn.scope"),
        ([{"mode": "advantage", "scope": 3}], "worn.scope"),
        ([{"mode": "advantage", "scope": "skills:stealth"}], "worn.scope"),
        ([{"mode": "advantage", "scope": "skill:"}], "worn.scope"),
        ([{"mode": "advantage", "scope": "skill:Stealth"}], "worn.scope"),
        ([{"mode": "advantage", "scope": "skill:perception:"}], "worn.scope"),
        ([{"mode": "advantage", "scope": "skill:perception:smell"}], "worn.scope"),
        ([{"mode": "advantage", "scope": "skill:perception:sight:extra"}],
         "worn.scope"),
        ([{"mode": "advantage", "scope": "save:spell"}], "worn.scope"),
        ([{"mode": "advantage", "scope": "initiative", "value": 1}],
         "unknown worn field"),
        ([{"mode": "advantage", "scope": "initiative"},
          {"mode": "advantage", "scope": "initiative"}], "duplicate worn mode"),
    ],
)
def test_malformed_advantage_declarations_are_rejected(rows, needle) -> None:
    with pytest.raises(ItemActivationError, match=needle):
        validate_worn_declaration({"item_type": "wondrous", "worn": rows})


def test_skill_scope_must_name_a_skill_in_the_pack_catalog(runtime, bundle) -> None:
    bad = _patched_item(bundle, "boots_of_elvenkind", lambda item: item.__setitem__(
        "worn", [{"mode": "advantage", "scope": "skill:dance"}],
    ))
    with pytest.raises(ItemActivationError, match="unknown skill: 'dance'"):
        validate_item_declarations(bad)

    qualified_bad = _patched_item(bundle, "eyes_of_the_eagle", lambda item: item.__setitem__(
        "worn", [{"mode": "advantage", "scope": "skill:dance:sight"}],
    ))
    with pytest.raises(ItemActivationError, match="unknown skill: 'dance'"):
        validate_item_declarations(qualified_bad)

    # 没有技能目录的替身包（skill_ids=None）不在这条轴上否决；
    # 形状合法即可通过，与条件白名单的 ``None`` 语义一致。
    validate_worn_declaration({
        "item_type": "wondrous",
        "worn": [{"mode": "advantage", "scope": "skill:dance"}],
    })
    validate_worn_declaration({
        "item_type": "wondrous",
        "worn": [{"mode": "advantage", "scope": "skill:perception:sight"}],
    })
    # 带限定词的合法作用域在真实内容包里通过加载边界（鹰之眼）。
    validate_item_declarations(bundle)


def test_one_item_may_declare_two_distinct_scopes(runtime, bundle) -> None:
    item = copy.deepcopy(bundle.get("item", "boots_of_elvenkind"))
    item["worn"] = [
        {"mode": "advantage", "scope": "skill:stealth"},
        {"mode": "advantage", "scope": "skill:perception"},
    ]
    validate_item_declarations(_ItemPatchedBundle(bundle, "boots_of_elvenkind", item))


# --------------------------------------------------------------------------
# 2. Aggregation + projection
# --------------------------------------------------------------------------

def test_projection_carries_both_scopes_of_one_item(runtime, bundle) -> None:
    effects = worn_effects({"equipment_refs": [SHIELD]}, bundle)
    assert effects.advantage == {
        "initiative": SHIELD,
        "skill:perception": SHIELD,
    }
    payload = effects.as_payload()
    assert payload["advantage"] == {
        "initiative": SHIELD,
        "skill:perception": SHIELD,
    }
    assert isinstance(json.dumps(payload), str)


def test_attunement_and_runtime_malformed_rows_fail_closed(bundle) -> None:
    assert worn_effects({"equipment_refs": [MANTLE]}, bundle).advantage == {}
    assert worn_effects(
        {"equipment_refs": [MANTLE], "attuned_refs": [MANTLE]}, bundle,
    ).advantage == {"spell_save": MANTLE}
    # 无需同调的物品，未列入 attuned_refs 也生效；重复装备行只算一件。
    assert worn_effects(
        {"equipment_refs": [BOOTS, BOOTS]}, bundle,
    ).advantage == {"skill:stealth": BOOTS}
    malformed = _patched_item(bundle, "boots_of_elvenkind", lambda item: item.__setitem__(
        "worn", [{"mode": "advantage", "scope": "skill:NotValid"}],
    ))
    assert worn_effects({"equipment_refs": [BOOTS]}, malformed).advantage == {}
    assert worn_advantage_sources(None, "initiative") == []
    assert worn_advantage_sources({"advantage": "bad"}, "initiative") == []
    assert worn_advantage_sources({"advantage": {"initiative": 3}}, "initiative") == []


def test_sight_qualifier_is_preserved_as_its_own_scope(bundle) -> None:
    effects = worn_effects({"equipment_refs": [EYES]}, bundle)
    assert effects.advantage == {"skill:perception:sight": EYES}
    # 限定轴不会被当成无条件轴写进别的键：一次普通感知检定读不到它。
    assert worn_advantage_sources(
        effects.as_payload(), "skill:perception",
    ) == []
    assert worn_advantage_sources(
        effects.as_payload(), "skill:perception:sight",
    ) == [{"code": EYES, "mode": "advantage"}]


def test_same_scope_keeps_the_first_equipped_source(bundle) -> None:
    patched = _patched_item(bundle, "eyes_of_the_eagle", lambda item: item.__setitem__(
        "worn", [{"mode": "advantage", "scope": "skill:stealth"}],
    ))
    boots_first = worn_effects({"equipment_refs": [BOOTS, EYES]}, patched)
    eyes_first = worn_effects({"equipment_refs": [EYES, BOOTS]}, patched)
    assert boots_first.advantage == {"skill:stealth": BOOTS}
    assert eyes_first.advantage == {"skill:stealth": EYES}


# --------------------------------------------------------------------------
# 3. Skill checks: Hide (Stealth) and the shared skill authority (Perception)
# --------------------------------------------------------------------------

def test_hide_rolls_two_dice_with_boots_of_elvenkind(runtime) -> None:
    sheet = _sheet(runtime, "lucky_scout", equipment=(BOOTS,))
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])

    check = _hide(engine, instance, rolls=[3, 18])

    assert check["advantage_mode"] == "advantage"
    assert check["rolls"] == [3, 18]
    assert check["natural"] == 18
    assert {"code": BOOTS, "mode": "advantage"} in check["advantage_sources"]


def test_hide_rolls_one_die_without_the_boots(runtime) -> None:
    sheet = _sheet(runtime, "lucky_scout")
    engine, instance = _combat(runtime, sheet, rolls=[20])

    check = _hide(engine, instance, rolls=[3])

    assert "advantage_mode" not in check
    assert check["rolls"] == [3]
    assert check["natural"] == 3


def test_stealth_disadvantage_cancels_worn_advantage(runtime) -> None:
    sheet = _sheet(runtime, "lucky_scout", equipment=(BOOTS,))
    sheet["ruleset_character"]["derived"]["armor_training"]["stealth_disadvantage"] = True
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])

    check = _hide(engine, instance, rolls=[7])

    assert "advantage_mode" not in check
    assert check["rolls"] == [7]
    assert check["natural"] == 7


def test_eyes_advantage_only_on_perception_checks_that_rely_on_sight(runtime) -> None:
    sheet = _sheet(runtime, "lucky_scout", equipment=(EYES,))
    engine, instance = _combat(runtime, sheet, rolls=[20])
    combat = ruleset_runtime.state(instance)["combat"]
    view = _view(engine, instance)

    # 未声明依赖视觉的感知检定（靠听觉/触觉）：一颗骰，不读鹰之眼。
    _, blindfolded = engine._skill_check_events(
        instance, combat, view, SequenceRng([4]), skill="perception", dc=15,
        kind="perception", events=[],
    )
    assert blindfolded is not None
    assert "advantage_mode" not in blindfolded
    assert blindfolded["rolls"] == [4]
    assert blindfolded["natural"] == 4

    # 调用方声明本次检定依赖视觉：才吃限定轴，掷两颗取高。
    _, sighted = engine._skill_check_events(
        instance, combat, view, SequenceRng([4, 17]), skill="perception", dc=15,
        kind="perception", events=[], rely_on_sight=True,
    )
    assert sighted is not None
    assert sighted["advantage_mode"] == "advantage"
    assert sighted["rolls"] == [4, 17]
    assert sighted["natural"] == 17
    assert {"code": EYES, "mode": "advantage"} in sighted["advantage_sources"]

    # 同一个人做别的技能检定：作用域不匹配，即使声明依赖视觉也仍然一颗骰。
    _, athletics = engine._skill_check_events(
        instance, combat, view, SequenceRng([4]), skill="athletics", dc=15,
        kind="athletics", events=[], rely_on_sight=True,
    )
    assert athletics is not None
    assert "advantage_mode" not in athletics
    assert athletics["rolls"] == [4]


def test_sentinel_shield_perception_advantage_is_unconditional(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", equipment=(SHIELD,))
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])
    combat = ruleset_runtime.state(instance)["combat"]
    view = _view(engine, instance)

    # 哨兵盾牌原文就是全部感知检定（无视觉限定），所以默认就生效。
    _, perception = engine._skill_check_events(
        instance, combat, view, SequenceRng([4, 17]), skill="perception", dc=15,
        kind="perception", events=[],
    )
    assert perception is not None
    assert perception["advantage_mode"] == "advantage"
    assert perception["rolls"] == [4, 17]
    assert {"code": SHIELD, "mode": "advantage"} in perception["advantage_sources"]


# --------------------------------------------------------------------------
# 4. Initiative roll
# --------------------------------------------------------------------------

def test_sentinel_shield_grants_initiative_advantage(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", equipment=(SHIELD,))
    engine, instance = _combat(runtime, sheet, rolls=[4, 17, 1])

    combat = ruleset_runtime.state(instance)["combat"]
    player = next(
        row for row in combat["initiative_rolls"]
        if row["actor_id"] == "player:gm"
    )
    assert player["advantage_mode"] == "advantage"
    assert player["rolls"] == [4, 17]
    assert player["roll"] == 17
    assert {"code": SHIELD, "mode": "advantage"} in player["advantage_sources"]

    plain_sheet = _sheet(runtime, "stalwart_guardian")
    _, plain_instance = _combat(runtime, plain_sheet, rolls=[4])
    plain_combat = ruleset_runtime.state(plain_instance)["combat"]
    plain = next(
        row for row in plain_combat["initiative_rolls"]
        if row["actor_id"] == "player:gm"
    )
    assert "advantage_mode" not in plain
    assert "rolls" not in plain
    assert plain["roll"] == 4


# --------------------------------------------------------------------------
# 5. Saving throws against spells
# --------------------------------------------------------------------------

def _spell_save(engine, instance, *, against_spell: bool, rolls: list[int]) -> dict:
    combat = ruleset_runtime.state(instance)["combat"]
    return engine._saving_throw_check(
        instance, combat, _view(engine, instance), "player:gm", "dex", 15,
        "enemy:goblin-1", [], SequenceRng(list(rolls)),
        against_spell=against_spell,
    )


def test_mantle_grants_advantage_only_against_spells(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", equipment=(MANTLE,), attuned=(MANTLE,))
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])

    spell_save = _spell_save(engine, instance, against_spell=True, rolls=[3, 18])
    assert spell_save["advantage_mode"] == "advantage"
    assert spell_save["rolls"] == [3, 18]
    assert spell_save["natural"] == 18
    assert {"code": MANTLE, "mode": "advantage"} in spell_save["advantage_sources"]

    plain_save = _spell_save(engine, instance, against_spell=False, rolls=[3])
    assert plain_save.get("advantage_mode") is None
    assert plain_save["rolls"] == [3]
    assert plain_save["natural"] == 3


def test_unattuned_mantle_grants_no_spell_save_advantage(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", equipment=(MANTLE,))
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])

    check = _spell_save(engine, instance, against_spell=True, rolls=[3])

    assert check.get("advantage_mode") is None
    assert check["rolls"] == [3]
    assert check["natural"] == 3


# --------------------------------------------------------------------------
# 6. Attunement and shape filtering of worn Advantage
# --------------------------------------------------------------------------

def test_shape_that_drops_equipment_clears_worn_advantage(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", equipment=(MANTLE,), attuned=(MANTLE,),
    )
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])
    assert _view(engine, instance)["worn"]["advantage"] == {"spell_save": MANTLE}

    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical["forms"] = {
        "active": {
            "effect_id": "wild_shape", "form_ref": "wolf",
            "equipment_modes": {"*": "drop"},
        },
    }
    shaped = _view(engine, instance)

    assert shaped.get("form_ref") == "wolf"
    assert shaped["equipment_refs"] == []
    assert shaped["worn"]["advantage"] == {}
    combat = ruleset_runtime.state(instance)["combat"]
    check = engine._saving_throw_check(
        instance, combat, shaped, "player:gm", "dex", 15,
        "enemy:goblin-1", [], SequenceRng([3]), against_spell=True,
    )
    assert check.get("advantage_mode") is None
    assert check["rolls"] == [3]


def test_losing_attunement_clears_the_worn_advantage_projection(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", equipment=(MANTLE,), attuned=(MANTLE,),
    )
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])
    assert _view(engine, instance)["worn"]["advantage"] == {"spell_save": MANTLE}

    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical["attunement"] = {"refs": []}
    view = _view(engine, instance)

    assert view["worn"]["advantage"] == {}
    combat = ruleset_runtime.state(instance)["combat"]
    check = engine._saving_throw_check(
        instance, combat, view, "player:gm", "dex", 15,
        "enemy:goblin-1", [], SequenceRng([3]), against_spell=True,
    )
    assert check.get("advantage_mode") is None


# --------------------------------------------------------------------------
# 7. Repeated saves against a spell keep the worn Advantage
# --------------------------------------------------------------------------

def test_repeat_save_against_a_spell_keeps_mantle_advantage(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", equipment=(MANTLE,), attuned=(MANTLE,),
    )
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical.setdefault("conditions", {})["blinded"] = {
        "duration": "concentration",
        "source_actor_id": "enemy:goblin-1",
        "source_spell_ref": "spell:blindness_deafness",
        "save_repeat": {"ability": "con", "dc": 15},
    }
    combat = ruleset_runtime.state(instance)["combat"]

    events = engine._save_repeat_events(
        instance, combat, "player:gm", SequenceRng([3, 18]),
    )

    check = next(event for event in events if event["type"] == "check.resolved")
    assert check["repeat_save"] is True
    assert check["advantage_mode"] == "advantage"
    assert check["rolls"] == [3, 18]
    assert check["natural"] == 18
    assert {"code": MANTLE, "mode": "advantage"} in check["advantage_sources"]


def test_repeat_save_without_a_spell_source_stays_a_plain_roll(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", equipment=(MANTLE,), attuned=(MANTLE,),
    )
    engine, instance = _combat(runtime, sheet, rolls=[20, 1])
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical.setdefault("conditions", {})["poisoned"] = {
        "duration": "combat",
        "source_actor_id": "enemy:goblin-1",
        "save_repeat": {"ability": "dex", "dc": 15},
    }
    combat = ruleset_runtime.state(instance)["combat"]

    events = engine._save_repeat_events(
        instance, combat, "player:gm", SequenceRng([3]),
    )

    check = next(event for event in events if event["type"] == "check.resolved")
    assert check["repeat_save"] is True
    assert "advantage_mode" not in check
    assert check["rolls"] == [3]
    assert check["natural"] == 3
