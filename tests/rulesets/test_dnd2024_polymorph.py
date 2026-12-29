"""S0-MV S4: Polymorph — the ``form`` spell mode, its declaration and exits.

One row of data (``srd_combat_core.json::spell_effects.polymorph``) declares the
mode, the save ability, the allowed creature type, the range and the "ends when
the temporary Hit Points run out" flag.  These tests pin both halves of the rule:

* the catalogue only accepts a shape that says everything the mode reads;
* a failed save replaces the target's panel, grants the form's Hit Points as
  temporary Hit Points, and the form ends on death, incapacitation, lost
  concentration, expiry, or zero temporary Hit Points — and each of those ends
  the caster's concentration too, because the form *is* that concentration.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.effect_items import normalize_spell_effect
from src.rulesets.dnd2024.combat.spell_shapes import Resolution, Side, shape_of
from src.rulesets.dnd2024.forms import (
    FormState,
    FormStateError,
    polymorph_state,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
    monk_instance,
)

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
ALLY = "player:ally"
ENEMY = "enemy:goblin-1"
COMPANION = "companion:mira"
CANTRIPS = ["spell:light", "spell:mage_hand", "spell:ray_of_frost", "spell:fire_bolt"]
# Ordered by spell level: every level's spellbook minimum prefix stays inside
# that level's maximum spell level.  polymorph is the 18th entry so it only
# enters the spellbook from level 7 (the first level with 4th-level spells and
# an 18-entry minimum).
BASE_SPELLBOOK = [
    "spell:detect_magic",
    "spell:mage_armor",
    "spell:magic_missile",
    "spell:shield",
    "spell:thunderwave",
    "spell:false_life",
    "spell:charm_person",
    "spell:sleep",
    "spell:burning_hands",
    "spell:misty_step",
    "spell:hold_person",
    "spell:invisibility",
    "spell:blur",
    "spell:fireball",
    "spell:fly",
    "spell:slow",
    "spell:dimension_door",
    "spell:polymorph",
]


# --- fixtures ---------------------------------------------------------------


def _monster(form_ref: str) -> dict:
    for catalog in RUNTIME.load_bundle("en").list("monster_catalog"):
        for entry in catalog.get("entries") or []:
            if str(entry.get("id") or "") == form_ref:
                return dict(entry)
    raise AssertionError(f"the monster catalogue has no {form_ref!r}")


def _wizard_choices(runtime: Dnd2024Runtime, level: int) -> dict:
    requirements = Dnd2024SpellSelection(runtime.load_bundle("en")).requirements(
        "class:wizard", level
    )
    spellbook = BASE_SPELLBOOK[: requirements["spellbook_minimum"]]
    count = requirements["prepared_spell_count"]
    # 升级只能"加"准备法术、不能换掉旧的（replace at most 0）：每一级都在
    # 上一级的基础上 +1 或 +2，到 7 级恰好凑出 11 条含 polymorph 的准备表。
    if level >= 7:
        prepared = [
            *BASE_SPELLBOOK[:7], "spell:misty_step", "spell:invisibility",
            "spell:fly", "spell:polymorph",
        ]
    elif level == 6:
        prepared = [
            *BASE_SPELLBOOK[:7], "spell:misty_step", "spell:invisibility",
            "spell:fly",
        ]
    elif level == 5:
        prepared = [*BASE_SPELLBOOK[:7], "spell:misty_step", "spell:invisibility"]
    else:
        prepared = BASE_SPELLBOOK[:count]
    assert len(prepared) == count
    assert set(prepared).issubset(spellbook)
    return {
        "cantrip_refs": CANTRIPS[: requirements["cantrip_count"]],
        "prepared_spell_refs": prepared,
        "spellbook_refs": spellbook,
    }


def _build_wizard(runtime: Dnd2024Runtime, *, level: int = 7) -> dict:
    draft = monk_draft(runtime)
    draft.update(
        class_ref="class:wizard",
        class_skill_refs=["skill:arcana", "skill:history"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:wizard_a",
        base_abilities={
            "str": 8, "dex": 12, "con": 13, "int": 15, "wis": 14, "cha": 10,
        },
        class_spell_choices=_wizard_choices(runtime, 1),
    )
    sheet = runtime.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < level:
        next_level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = runtime.preview_advancement(None, sheet, {})
        choices = advancement_choices(preview)
        choices["class_spell_choices"] = _wizard_choices(runtime, next_level)
        preview = runtime.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, choices)
    return sheet


@pytest.fixture(scope="module")
def wizard_sheet() -> dict:
    return _build_wizard(RUNTIME, level=7)


def _companion(
    companion_id: str = "mira", name: str = "Mira", *, hp: int = 20,
    levels: list[dict] | None = None,
) -> dict:
    class_levels = (
        list(levels) if levels is not None
        else [{"class_ref": "class:fighter", "level": 5}]
    )
    return {
        "id": companion_id, "name": name, "controller": "ai", "active": True,
        "ruleset_character": {
            "resources": {"hp": hp, "max_hp": hp},
            "conditions": {},
            "abilities": {
                "str": 18, "dex": 12, "con": 14, "int": 10, "wis": 12, "cha": 10,
            },
            "derived": {
                "armor_class": 16, "speed": 30, "initiative": 1,
                "proficiency_bonus": 2, "saving_throws": {"str": 4, "con": 2},
            },
            "proficiencies": {
                "skill_values": {"athletics": 6, "medicine": 4},
                "weapon_category_refs": ["weapon_category:martial"],
            },
            "equipment": {"item_refs": ["item:greatsword"]},
            "spellcasting": {"class": {
                "ability": "wis", "slots_current": {}, "concentration": None,
                "prepared_spell_refs": [], "cantrip_refs": [],
            }},
            "build": {"class_levels": class_levels},
        },
    }


def _seed_companion(instance, companion: dict) -> None:
    party = ruleset_runtime.state(instance).setdefault("party", {"companions": {}})
    party.setdefault("companions", {})[companion["id"]] = companion


def _party_start(sheet, *, positions=None, ally: bool = True, companion=None):
    engine, instance = monk_instance(RUNTIME, deepcopy(sheet))
    if ally:
        instance.players["ally"] = {
            "character_name": "Ally", "character_sheet": deepcopy(sheet),
        }
    if companion is not None:
        _seed_companion(instance, companion)
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [goblin(position=30, hp=100)],
        "player_positions": positions or {"gm": 5, **({"ally": 5} if ally else {})},
    }, SequenceRng([3, 20, 2, 15]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    # 开战后的先攻次序由骰点决定；这些用例统一从法师的回合开始。
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


# --- shared helpers ---------------------------------------------------------


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _view(engine, instance, actor_id: str) -> dict:
    return engine._actor_view(instance, _combat(instance), actor_id)


def _canonical(instance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _cast_intent(engine, instance, *, target=None, targets=None, form="wolf",
                 spell="spell:polymorph", slot=4, actor=PLAYER):
    version = int(ruleset_runtime.state(instance)["version"])
    # 玩家只能替自己的角色提交意图：法师的玩家 uid 是 gm，盟友的是 ally。
    submitter = "gm" if actor == PLAYER else actor.split(":", 1)[1]
    intent = {
        "intent_id": f"cast-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": submitter, "actor_id": actor,
        "spell_ref": spell, "slot_level": slot,
        "target_ids": list(targets if targets is not None else [target]),
    }
    if form is not None:
        intent["form_ref"] = form
    return engine.resolve_intent(instance, intent, SequenceRng([]))


def _cast_ok(engine, instance, **kwargs) -> dict:
    resolved = _cast_intent(engine, instance, **kwargs)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved


def _cast_error(engine, instance, **kwargs) -> str:
    resolved = _cast_intent(engine, instance, **kwargs)
    assert resolved["ok"] is False, resolved
    return str(resolved["error"])


def _events(resolved: dict) -> list[dict]:
    return resolved["event_batch"]["events"]


def _of_type(resolved: dict, kind: str) -> list[dict]:
    return [event for event in _events(resolved) if event["type"] == kind]


def _fresh_turn(engine, instance, actor_id: str = PLAYER, *, refill_slot=None) -> None:
    """Give the actor a fresh action/slot budget without advancing the clock."""

    combat = _combat(instance)
    combat["turn_index"] = combat["initiative"].index(actor_id)
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, actor_id)
    )
    if refill_slot is not None:
        kind, raw_id = actor_id.split(":", 1)
        assert kind == "player"
        slots = _canonical(instance, raw_id)["spellcasting"]["class"].setdefault(
            "slots_current", {},
        )
        slots[str(refill_slot)] = 1


def _inject(engine, instance, events: list[dict]) -> None:
    """Apply raw events through the real reducer (no intent produces them here)."""

    from src.rulesets.events import stable_batch_id

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "srd-5.2.1:p153:polymorph",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True


def _message(engine, instance) -> list[dict]:
    """One no-op intent so the per-intent sweep sees the state left behind."""

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"msg-{version}", "type": "combat.message",
        "expected_version": version, "submitted_by": "gm", "text": "tick",
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return _events(resolved)


# --- declaration ------------------------------------------------------------


def _shipped_form_effect() -> dict:
    bundle = RUNTIME.load_bundle("en")
    return bundle.get("combat_catalog", "srd_combat_core")["spell_effects"]["polymorph"]


def test_polymorph_ships_its_form_declaration() -> None:
    effect = _shipped_form_effect()
    assert effect == {
        "mode": "form",
        "save": "wis",
        "form_creature_type": "beast",
        "form_ends_on_temp_hp": True,
        "range_kind": "feet",
        "range": 60,
        "target_count": 1,
        "concentration": True,
        "condition_duration": "concentration",
    }
    shape = shape_of(effect)
    assert shape.resolution is Resolution.SAVE
    assert shape.side is Side.ANY
    assert shape.form_target is True
    normalized, items = normalize_spell_effect(effect)
    assert normalized["procedure"] == {"mode": "form"}
    assert normalized["targeting"] == {
        "range_kind": "feet", "range": 60, "target_count": 1,
    }
    # 整块 stat block 替换在 v2 里是一条 `form` 载荷（不是空效应）。
    assert items == [{
        "form": {"creature_type": "beast", "ends_on_temp_hp": True},
        "gate": {"save": {"ability": "wis"}},
        "lifetime": {"duration": "concentration"},
        "upkeep": {"concentration": True},
    }]


def _bundle_with_effect(effect: dict):
    base = RUNTIME.load_bundle("en")

    class _Bundle:
        def get(self, kind, ident=None):
            if kind == "combat_catalog":
                raw = deepcopy(base.get(kind, ident))
                raw["spell_effects"]["polymorph"] = deepcopy(effect)
                return raw
            return base.get(kind, ident)

        def list(self, kind):
            return base.list(kind)

    return _Bundle()


def _load_error(mutator) -> str:
    effect = deepcopy(_shipped_form_effect())
    mutator(effect)
    with pytest.raises(CombatCatalogError) as excinfo:
        Dnd2024CombatCatalog.from_bundle(_bundle_with_effect(effect))
    return str(excinfo.value)


def test_the_form_shape_refuses_a_declaration_missing_its_creature_type() -> None:
    def drop(effect: dict) -> None:
        del effect["form_creature_type"]

    assert "polymorph" in _load_error(drop)
    assert "form_creature_type" in _load_error(drop)


def test_the_form_shape_refuses_a_key_from_another_mode() -> None:
    def add_damage(effect: dict) -> None:
        effect["damage"] = "2d6"

    assert "damage" in _load_error(add_damage)


# --- state value ------------------------------------------------------------


def test_polymorph_state_round_trips_through_a_save_payload() -> None:
    wolf = _monster("wolf")
    state = polymorph_state(
        wolf,
        source_actor_id=PLAYER,
        source_spell_ref="spell:polymorph",
        duration_hours=1,
        ends_on_temp_hp=True,
        assumed_at_turn=2,
        assumed_at_minute=90,
    )
    assert state.as_payload() == {
        "effect_id": "polymorph",
        "form_ref": "wolf",
        "form_name": "Wolf",
        "duration_hours": 1,
        "assumed_at_turn": 2,
        "assumed_at_minute": 90,
        "beast_spells": False,
        "equipment_modes": {"*": "merge"},
        "source_actor_id": PLAYER,
        "source_spell_ref": "spell:polymorph",
        "ends_on_temp_hp": True,
    }
    assert FormState.from_payload(state.as_payload()) == state


def test_a_legacy_form_payload_defaults_the_new_fields_off() -> None:
    """Old saves (Wild Shape) have none of the three S4 keys; they must not gain
    a source or the temporary-Hit-Points exit by accident."""

    restored = FormState.from_payload({
        "effect_id": "wild_shape", "form_ref": "wolf", "duration_hours": 1,
    })
    assert restored.source_actor_id == ""
    assert restored.source_spell_ref == ""
    assert restored.ends_on_temp_hp is False
    assert restored.equipment_modes == {"*": "merge"}


def test_polymorph_state_refuses_a_non_beast_a_zero_duration_and_no_caster() -> None:
    wolf = _monster("wolf")
    skeleton = _monster("skeleton")
    with pytest.raises(FormStateError, match="beast"):
        polymorph_state(
            skeleton, source_actor_id=PLAYER,
            source_spell_ref="spell:polymorph", duration_hours=1,
        )
    with pytest.raises(FormStateError, match="positive duration"):
        polymorph_state(
            wolf, source_actor_id=PLAYER,
            source_spell_ref="spell:polymorph", duration_hours=0,
        )
    with pytest.raises(FormStateError, match="caster"):
        polymorph_state(
            wolf, source_actor_id="",
            source_spell_ref="spell:polymorph", duration_hours=1,
        )
    # 缺省的 ends_on_temp_hp 是 False：忘传这个参数不该让每个形态都"临时 HP
    # 归零即结束"。
    state = polymorph_state(
        wolf, source_actor_id=PLAYER, source_spell_ref="", duration_hours=1,
    )
    assert state.ends_on_temp_hp is False


# --- happy path -------------------------------------------------------------


def test_polymorph_on_an_ally_grants_the_beast_form_and_temporary_hit_points(
    wizard_sheet,
) -> None:
    engine, instance = _party_start(wizard_sheet)
    before = _view(engine, instance, ALLY)
    assert before["abilities"]["str"] != 17       # 不是熊的力量
    assert before["size"] != "large"

    resolved = _cast_ok(engine, instance, target=ALLY, form="brown-bear")

    # 同阵营按"自愿"近似：豁免直接失败，不掷骰。
    assert len(_of_type(resolved, "check.resolved")) == 1
    check = _of_type(resolved, "check.resolved")[0]
    assert check["kind"] == "saving_throw"
    assert check["ability"] == "wis"
    assert check["actor_id"] == ALLY
    assert check["source_actor_id"] == PLAYER
    assert check["auto_failed"] is True
    assert check["success"] is False
    assert check["rolls"] == []
    assert check["natural"] == 0
    assert check["total"] == 0
    assert "metamagic" not in check

    # 没有伤害事件，只有形态 HP 那一笔临时 HP。
    assert _of_type(resolved, "resource.changed") == [{
        "type": "resource.changed", "target_id": ALLY,
        "resource": "temp_hp", "amount": 22,
    }]

    assert len(_of_type(resolved, "dnd2024.form.assumed")) == 1
    assumed = _of_type(resolved, "dnd2024.form.assumed")[0]
    assert assumed["actor_id"] == ALLY
    payload = assumed["form"]
    assert payload["effect_id"] == "polymorph"
    assert payload["form_ref"] == "brown-bear"
    assert payload["form_name"] == "Brown Bear"
    assert payload["duration_hours"] == 1
    assert payload["beast_spells"] is False
    assert payload["equipment_modes"] == {"*": "merge"}
    assert payload["source_actor_id"] == PLAYER
    assert payload["source_spell_ref"] == "spell:polymorph"
    assert payload["ends_on_temp_hp"] is True

    # 专注记在施法者身上，目标列表就是被变形的那个。
    concentration = _canonical(instance)["spellcasting"]["class"]["concentration"]
    assert concentration["spell_ref"] == "spell:polymorph"
    assert concentration["target_ids"] == [ALLY]
    # 4 环法术位已付。
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["4"] == 0

    after = _view(engine, instance, ALLY)
    assert after["form_ref"] == "brown-bear"
    assert after["abilities"] == {
        "str": 17, "dex": 12, "con": 15, "int": 2, "wis": 13, "cha": 7,
    }
    assert after["armor_class"] == 11
    assert after["size"] == "large"
    assert [attack["id"] for attack in after["attacks"]] == ["bite-0", "claw-0"]
    # 2024 原文：HP、HP 骰与生物类型保留；形态另给等于形态 HP 的临时 HP。
    assert after["max_hp"] == before["max_hp"]
    assert after["hp"] == before["hp"]
    assert after["temp_hp"] == 22
    assert after["form_sources"]["hp"] == "character"
    assert after["form_sources"]["abilities.wis"] == "form"
    assert after["form_source_actor_id"] == PLAYER
    assert after["form_source_spell_ref"] == "spell:polymorph"
    assert after["form_ends_on_temp_hp"] is True
    assert after["form_duration_hours"] == 1
    # 变形期间不能施法：法术表与法术位都清空，不是只在 UI 里藏起来。
    assert after["spellcasting_allowed"] is False
    assert after["spell_refs"] == []
    assert after["slots"] == {}

    active = _canonical(instance, "ally")["forms"]["active"]
    assert active["form_ref"] == "brown-bear"
    assert active["source_actor_id"] == PLAYER


def test_polymorph_can_target_the_caster_itself(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet)
    before = _view(engine, instance, PLAYER)

    resolved = _cast_ok(engine, instance, target=PLAYER, form="wolf")

    check = _of_type(resolved, "check.resolved")[0]
    assert check["actor_id"] == PLAYER
    assert check["auto_failed"] is True
    assumed = _of_type(resolved, "dnd2024.form.assumed")[0]
    assert assumed["actor_id"] == PLAYER
    assert assumed["form"]["source_actor_id"] == PLAYER

    after = _view(engine, instance, PLAYER)
    assert after["form_ref"] == "wolf"
    assert after["abilities"]["str"] == 14
    assert after["max_hp"] == before["max_hp"]
    assert after["temp_hp"] == 11
    assert after["spellcasting_allowed"] is False
    # 施法者自己的专注实例仍然读得到（"我对自己施法"不是两个不同的人）。
    concentration = _canonical(instance)["spellcasting"]["class"]["concentration"]
    assert concentration["spell_ref"] == "spell:polymorph"
    assert concentration["target_ids"] == [PLAYER]


def test_a_shaped_target_cannot_cast_a_spell(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="wolf")
    _fresh_turn(engine, instance, ALLY)

    error = _cast_error(
        engine, instance,
        target=ENEMY, form=None, spell="spell:ray_of_frost", slot=0, actor=ALLY,
    )
    assert "does not allow spellcasting" in error


def test_a_second_polymorph_reshapes_and_keeps_the_higher_temporary_hit_points(
    wizard_sheet,
) -> None:
    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="brown-bear")
    assert _canonical(instance, "ally")["resources"]["temp_hp"] == 22

    _fresh_turn(engine, instance, PLAYER, refill_slot=4)
    resolved = _cast_ok(engine, instance, target=ALLY, form="wolf")

    reverted = _of_type(resolved, "dnd2024.form.reverted")
    assert reverted == [{
        "type": "dnd2024.form.reverted", "actor_id": ALLY, "reason": "reshaped",
    }]
    events = _events(resolved)

    def index_of(kind: str) -> int:
        return next(
            index for index, event in enumerate(events) if event["type"] == kind
        )

    # 先撤旧形态再给新形态：顺序反了 reducer 会把刚装上的 active 清掉。
    assert index_of("dnd2024.form.reverted") < index_of("dnd2024.form.assumed")
    # 新形态的临时 HP 是 11，但规则是"保留较高者"：旧的 22 不被压低。
    assert _of_type(resolved, "resource.changed") == [{
        "type": "resource.changed", "target_id": ALLY,
        "resource": "temp_hp", "amount": 11,
    }]
    assert _canonical(instance, "ally")["resources"]["temp_hp"] == 22
    # 新的专注顶掉了旧的，但只有一个实例。
    ended = _of_type(resolved, "dnd2024.concentration.ended")
    assert [(event["actor_id"], event["reason"]) for event in ended] == [
        (PLAYER, "new_concentration_spell"),
    ]
    concentration = _canonical(instance)["spellcasting"]["class"]["concentration"]
    assert concentration["spell_ref"] == "spell:polymorph"
    assert concentration["target_ids"] == [ALLY]

    after = _view(engine, instance, ALLY)
    assert after["form_ref"] == "wolf"
    assert after["abilities"]["str"] == 14
    assert _canonical(instance, "ally")["forms"]["active"]["form_ref"] == "wolf"


# --- endings ----------------------------------------------------------------


def test_casting_another_concentration_spell_returns_the_target_to_its_own_panel(
    wizard_sheet,
) -> None:
    engine, instance = _party_start(wizard_sheet)
    before = _view(engine, instance, ALLY)
    _cast_ok(engine, instance, target=ALLY, form="brown-bear")

    _fresh_turn(engine, instance, PLAYER)
    resolved = _cast_ok(
        engine, instance, target=PLAYER, form=None, spell="spell:fly", slot=3,
    )

    ended = _of_type(resolved, "dnd2024.concentration.ended")
    assert ended == [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "new_concentration_spell",
    }]
    assert _of_type(resolved, "dnd2024.form.reverted") == [{
        "type": "dnd2024.form.reverted", "actor_id": ALLY,
        "reason": "concentration_ended",
    }]

    after = _view(engine, instance, ALLY)
    assert after.get("form_ref") is None
    assert after["abilities"] == before["abilities"]
    assert after["max_hp"] == before["max_hp"]
    assert "active" not in (_canonical(instance, "ally").get("forms") or {})
    assert _canonical(instance)["spellcasting"]["class"]["concentration"][
        "spell_ref"
    ] == "spell:fly"


def test_losing_the_last_temporary_hit_points_ends_the_form_and_the_concentration(
    wizard_sheet,
) -> None:
    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="wolf")
    hp_before = _canonical(instance, "ally")["resources"]["hp"]

    # 20 点伤害：先由 11 点临时 HP 吸收，余下 9 点落到本体 HP 上。
    _inject(engine, instance, [{
        "type": "resource.changed", "resource": "hp", "target_id": ALLY,
        "delta": -20, "amount": 20, "source_actor_id": ENEMY,
    }])
    ally = _canonical(instance, "ally")["resources"]
    assert ally["temp_hp"] == 0
    assert ally["hp"] == hp_before - 9
    assert ally["hp"] > 0

    events = _message(engine, instance)
    assert [event for event in events if event["type"] == "dnd2024.form.reverted"] == [{
        "type": "dnd2024.form.reverted", "actor_id": ALLY, "reason": "temp_hp_zero",
    }]
    assert [event for event in events if event["type"] == "dnd2024.concentration.ended"] == [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "form_ended",
    }]
    assert _view(engine, instance, ALLY).get("form_ref") is None
    assert _canonical(instance)["spellcasting"]["class"]["concentration"] is None
    assert "active" not in (_canonical(instance, "ally").get("forms") or {})


def test_the_form_expires_after_its_hour(wizard_sheet, monkeypatch) -> None:
    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="wolf")
    active = _canonical(instance, "ally")["forms"]["active"]
    assumed = int(active["assumed_at_minute"])
    combat = _combat(instance)

    monkeypatch.setattr(
        type(engine), "_logical_minutes", lambda self, _instance: assumed + 59,
    )
    assert engine._shape_exit_events(instance, combat) == []

    monkeypatch.setattr(
        type(engine), "_logical_minutes", lambda self, _instance: assumed + 60,
    )
    exits = engine._shape_exit_events(instance, combat)
    assert exits == [
        {"type": "dnd2024.form.reverted", "actor_id": ALLY, "reason": "expired"},
        {"type": "dnd2024.concentration.ended", "actor_id": PLAYER,
         "reason": "form_ended"},
    ]
    _inject(engine, instance, exits)
    assert _view(engine, instance, ALLY).get("form_ref") is None
    assert "active" not in (_canonical(instance, "ally").get("forms") or {})


def test_the_target_dying_ends_the_form_and_the_concentration(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="wolf")

    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY,
        "condition": "dead", "source_actor_id": ENEMY,
    }])
    events = _message(engine, instance)

    assert [event for event in events if event["type"] == "dnd2024.form.reverted"] == [{
        "type": "dnd2024.form.reverted", "actor_id": ALLY, "reason": "death",
    }]
    assert [event for event in events if event["type"] == "dnd2024.concentration.ended"] == [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "form_ended",
    }]
    assert _view(engine, instance, ALLY).get("form_ref") is None
    assert _canonical(instance)["spellcasting"]["class"]["concentration"] is None
    assert "active" not in (_canonical(instance, "ally").get("forms") or {})


def test_an_incapacitated_target_reverts_the_form_and_the_concentration(
    wizard_sheet,
) -> None:
    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="brown-bear")

    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY,
        "condition": "stunned", "source_actor_id": ENEMY,
    }])
    events = _message(engine, instance)

    assert [event for event in events if event["type"] == "dnd2024.form.reverted"] == [{
        "type": "dnd2024.form.reverted", "actor_id": ALLY,
        "reason": "incapacitated",
    }]
    assert [event for event in events if event["type"] == "dnd2024.concentration.ended"] == [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "form_ended",
    }]
    assert _view(engine, instance, ALLY).get("form_ref") is None


def test_a_pending_concentration_end_breaks_the_casters_hold(wizard_sheet) -> None:
    """The sweep predicts "still concentrating?" against the events in this
    batch, so a failed save in the same batch already counts as lost."""

    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="wolf")
    combat = _combat(instance)

    assert engine._caster_keeps_spell(
        instance, combat, PLAYER, "spell:polymorph", [],
    ) is True
    assert engine._caster_keeps_spell(
        instance, combat, PLAYER, "spell:polymorph",
        [{
            "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
            "reason": "failed_save",
        }],
    ) is False
    # 另一个施法者的专注结束不是这个形态的来源结束。
    assert engine._caster_keeps_spell(
        instance, combat, PLAYER, "spell:polymorph",
        [{
            "type": "dnd2024.concentration.ended", "actor_id": ALLY,
            "reason": "failed_save",
        }],
    ) is True


def test_the_reducer_rolls_the_form_back_when_the_casters_concentration_ends(
    wizard_sheet,
) -> None:
    """The event stream is authoritative: whatever ended the concentration, the
    target's form goes with it — not only when the per-intent sweep noticed."""

    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="wolf")

    _inject(engine, instance, [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "test",
    }])

    assert "active" not in (_canonical(instance, "ally").get("forms") or {})
    assert _canonical(instance)["spellcasting"]["class"]["concentration"] is None
    assert _view(engine, instance, ALLY).get("form_ref") is None


def test_the_casters_incapacitation_ends_the_concentration_it_holds(
    wizard_sheet,
) -> None:
    engine, instance = _party_start(wizard_sheet)
    _cast_ok(engine, instance, target=ALLY, form="wolf")

    stun = [{
        "type": "condition.applied", "target_id": PLAYER,
        "condition": "stunned", "source_actor_id": ENEMY,
    }]
    cleanup = engine._incapacitation_cleanup_events(instance, _combat(instance), stun)
    # 施法者的专注是 Polymorph 自己开的（挂在角色的专注实例上，不是某个带
    # concentration_owner 的条件）：旧判据只认后者，会漏掉这个专注。
    assert cleanup == [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "incapacitated",
    }]


# --- companions -------------------------------------------------------------


def test_polymorph_on_a_companion_lands_on_the_companions_canonical(
    wizard_sheet,
) -> None:
    engine, instance = _party_start(
        wizard_sheet, ally=False, companion=_companion(),
    )
    resolved = _cast_ok(engine, instance, target=COMPANION, form="brown-bear")

    check = _of_type(resolved, "check.resolved")[0]
    assert check["actor_id"] == COMPANION
    assert check["auto_failed"] is True
    assumed = _of_type(resolved, "dnd2024.form.assumed")[0]
    assert assumed["actor_id"] == COMPANION
    assert assumed["form"]["form_ref"] == "brown-bear"

    mira = ruleset_runtime.state(instance)["party"]["companions"]["mira"][
        "ruleset_character"
    ]
    assert mira["forms"]["active"]["form_ref"] == "brown-bear"
    assert mira["resources"]["temp_hp"] == 22
    assert mira["resources"]["hp"] == 20

    view = _view(engine, instance, COMPANION)
    assert view["kind"] == "companion"
    assert view["actor_id"] == COMPANION
    assert view["form_ref"] == "brown-bear"
    assert view["abilities"]["str"] == 17
    assert view["max_hp"] == 20
    assert view["temp_hp"] == 22
    assert view["size"] == "large"
    assert view["spellcasting_allowed"] is False
    assert view["form_source_actor_id"] == PLAYER

    # 破专注同样把伙伴变回原形。
    _fresh_turn(engine, instance, PLAYER)
    _cast_ok(
        engine, instance, target=PLAYER, form=None, spell="spell:fly", slot=3,
    )
    mira = ruleset_runtime.state(instance)["party"]["companions"]["mira"][
        "ruleset_character"
    ]
    assert "active" not in (mira.get("forms") or {})
    view = _view(engine, instance, COMPANION)
    assert view.get("form_ref") is None
    assert view["abilities"]["str"] == 18


def test_a_level_five_companion_may_take_a_cr_five_beast(wizard_sheet) -> None:
    engine, instance = _party_start(
        wizard_sheet, ally=False, companion=_companion(),
    )
    # giant-crocodile 在 S0-MM16 因未建模尾句退 skipped；CR5 huge 野兽
    # 改用它仍在目录里的 triceratops。
    _cast_ok(engine, instance, target=COMPANION, form="triceratops")

    mira = ruleset_runtime.state(instance)["party"]["companions"]["mira"][
        "ruleset_character"
    ]
    assert mira["resources"]["temp_hp"] == 114
    view = _view(engine, instance, COMPANION)
    assert view["form_ref"] == "triceratops"
    assert view["size"] == "huge"


def test_a_target_below_a_forms_challenge_rating_is_refused(wizard_sheet) -> None:
    engine, instance = _party_start(
        wizard_sheet, ally=False, companion=_companion(levels=[]),
    )
    error = _cast_error(engine, instance, target=COMPANION, form="brown-bear")
    assert error == "a level 0 target cannot take a CR 1 form"
    mira = ruleset_runtime.state(instance)["party"]["companions"]["mira"][
        "ruleset_character"
    ]
    assert "active" not in (mira.get("forms") or {})
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["4"] == 1


# --- refusals ---------------------------------------------------------------


def test_polymorph_refuses_an_enemy_target(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet)
    error = _cast_error(engine, instance, target=ENEMY, form="wolf")
    assert error == "polymorph cannot target an enemy actor yet"
    # 校验失败发生在付费之前：法术位与专注都还留在原处。
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"]["4"] == 1
    assert _canonical(instance)["spellcasting"]["class"]["concentration"] is None


def test_polymorph_refuses_a_dead_target(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet)
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": ALLY,
        "condition": "dead", "source_actor_id": ENEMY,
    }])
    error = _cast_error(engine, instance, target=ALLY, form="wolf")
    assert error == "a dead creature cannot shape-shift"


def test_polymorph_requires_a_form_reference(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet)
    error = _cast_error(engine, instance, target=ALLY, form=None)
    assert error == "polymorph requires a form_ref"


def test_polymorph_refuses_an_unknown_form(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet)
    error = _cast_error(engine, instance, target=ALLY, form="no-such-beast")
    assert error == "unknown form reference: 'no-such-beast'"


def test_polymorph_refuses_a_non_beast_form(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet)
    error = _cast_error(engine, instance, target=ALLY, form="skeleton")
    assert error == "the chosen form is not a beast"


def test_polymorph_refuses_a_target_out_of_range(wizard_sheet) -> None:
    engine, instance = _party_start(wizard_sheet, positions={"gm": 0, "ally": 100})
    error = _cast_error(engine, instance, target=ALLY, form="wolf")
    assert error == "target is out of range (100 > 60 feet)"


def test_form_ref_is_refused_on_a_spell_that_does_not_change_shape(
    wizard_sheet,
) -> None:
    engine, instance = _party_start(wizard_sheet)
    error = _cast_error(
        engine, instance,
        target=ENEMY, form="wolf", spell="spell:ray_of_frost", slot=0,
    )
    assert error == "this spell does not change shape"


# --- Wild Shape regression --------------------------------------------------


def test_a_legacy_wild_shape_payload_is_not_ended_by_empty_temporary_hit_points(
    wizard_sheet,
) -> None:
    """Wild Shape has neither a source caster nor the temporary-Hit-Points exit."""

    engine, instance = _party_start(wizard_sheet)
    now = engine._logical_minutes(instance)
    character = _canonical(instance)
    character.setdefault("forms", {})["active"] = {
        "effect_id": "wild_shape", "form_ref": "wolf",
        "duration_hours": 1, "assumed_at_minute": now,
    }
    character["resources"]["temp_hp"] = 0

    view = _view(engine, instance, PLAYER)
    assert view["form_ref"] == "wolf"
    assert view["form_ends_on_temp_hp"] is False
    assert view["form_source_actor_id"] == ""
    assert view["form_source_spell_ref"] == ""

    # 旧存档形状没有施法者、也没有"临时 HP 归零即结束"：临时 HP 是 0 仍不退出。
    assert engine._shape_exit_events(instance, _combat(instance)) == []
