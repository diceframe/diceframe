"""S0-F35c: Pact of the Chain -- Find Familiar, the seven special forms, and
the forgo-attack reaction.

The slice has two halves that must not be confused:

* the invocation teaches *Find Familiar*, casts it for free as a Magic action,
  and widens the stat-block form pool with the seven SRD special forms whose
  stat blocks bring their own creature type;
* when the owner takes the Attack action they may forgo one of their own
  attacks so their familiar makes one attack of its own with its Reaction.

That second half is an ordinary attack paid with the familiar's Reaction --
*never* an Opportunity Attack.  The tests pin the difference in both
directions: ``opportunity_attack_blocked`` stops opportunity attacks but not
this one, and Escape the Horde (an opportunity-only rule) never attaches to it.
"""

from __future__ import annotations

import json
from copy import deepcopy
from functools import lru_cache

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.chain_familiar import (
    chain_familiar_forms,
    familiar_attack_events,
)
from src.rulesets.dnd2024.combat.invocation_effects import spell_slot_route
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.features.feature_summaries import feature_summary
from src.rulesets.dnd2024.features.models import Dnd2024ClassFeatureCatalog
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.casting import spellcasting_projection

from dnd2024_monk_common import (
    SequenceRng,
    addressed_weapon_ref,
    goblin,
    monk_draft,
    start_combat,
)

import test_dnd2024_invocation_core as core
import test_dnd2024_invocation_thirsting as thirsting
import test_dnd2024_summons as summons
from test_dnd2024_defensive_tactics import _hunter
from test_dnd2024_grid_combat import BOARD as GRID_BOARD

RUNTIME = Dnd2024Runtime()
BUNDLE = RUNTIME.load_bundle("en")
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"
CHOICE = "invocations"
CHAIN = "feature:pact_of_the_chain"
PACT = "feature:pact_of_the_blade"
THIRSTING = "feature:thirsting_blade"
CHAIN_FORMS = (
    "imp", "pseudodragon", "quasit", "skeleton",
    "sphinx-of-wonder", "sprite", "venomous-snake",
)
#: form id -> (creature type, name, hp, attack ids)
SPECIAL_FORMS = {
    "imp": ("fiend", "Imp", 21, ["sting-0"]),
    "pseudodragon": ("dragon", "Pseudodragon", 10, ["bite-0"]),
    "quasit": ("fiend", "Quasit", 25, ["rend-0"]),
    "skeleton": ("undead", "Skeleton", 13, ["shortbow-0", "shortsword-0"]),
    "sphinx-of-wonder": ("celestial", "Sphinx of Wonder", 24, ["rend-0"]),
    "sprite": ("fey", "Sprite", 10, ["enchanting-bow-0", "needle-sword-0"]),
    "venomous-snake": ("beast", "Venomous Snake", 5, ["bite-0"]),
}
PLAYER = "player:gm"
ENEMY = "enemy:goblin-1"
FAMILIAR_ID = "find_familiar:gm"
FAMILIAR = f"summon:{FAMILIAR_ID}"
SPELL = "spell:find_familiar"
ABILITIES = {
    "str": 8, "dex": 14, "con": 13, "int": 10, "wis": 12, "cha": 15,
}


# ---------------------------------------------------------------------------
# fixtures


@lru_cache(maxsize=None)
def _sheet_template(picks: tuple[str, ...] | None, level: int) -> dict:
    _runtime, sheet = core._level_one_sheet(picks=None)
    character = sheet["ruleset_character"]
    if level != 1:
        character["build"]["level"] = level
        character["build"]["class_levels"] = [
            {"class_ref": WARLOCK, "level": level},
        ]
    if picks is not None:
        character.setdefault("features", {})["feature_choices"] = [{
            "owner": WARLOCK, "feature_id": POOL, "choice_id": CHOICE,
            "selected_refs": list(picks), "granted_level": level,
        }]
    return sheet


def _sheet(
    picks: tuple[str, ...] | None = (CHAIN,), *, level: int = 1,
) -> dict:
    return deepcopy(_sheet_template(picks, level))


def _wizard_sheet(level: int = 3) -> dict:
    return deepcopy(summons._wizard_sheet(level))


def _paladin_sheet() -> dict:
    return deepcopy(summons._paladin_sheet(5))


def _instance(sheet: dict) -> tuple[Dnd2024CombatEngine, GameInstance]:
    instance = GameInstance(
        game_key=("test", "dnd2024-chain-familiar", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {
        "character_name": "Hero", "character_sheet": deepcopy(sheet),
    }
    assert instance.bind_ruleset_runtime(
        sheet["ruleset_character"]["rule_binding"],
    )
    engine = Dnd2024CombatEngine(
        RUNTIME.load_bundle("en"), EncounterAccess.sandbox(),
    )
    return engine, instance


def _combat(
    sheet: dict, *, enemy_position: int = 10, hp: int = 40,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    engine, instance = _instance(sheet)
    start_combat(engine, instance, position=enemy_position, hp=hp)
    return engine, instance


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _combat_state(instance) -> dict:
    return _state(instance)["combat"]


def _canonical(instance) -> dict:
    return instance.get_character_sheet("gm")["ruleset_character"]


def _summons(instance) -> dict:
    return (_state(instance).get("party") or {}).get("summons") or {}


def _familiar_record(instance) -> dict:
    return next(iter(_summons(instance).values()))


def _fresh_turn(
    engine, instance, actor_id: str = PLAYER,
) -> None:
    combat = _combat_state(instance)
    slots = combat.get("turn_slots") or []
    index = next(
        (i for i, slot in enumerate(slots) if slot.get("actor_id") == actor_id),
        None,
    )
    if index is not None:
        combat["turn_index"] = index
    combat["economy"] = engine._fresh_economy(
        engine._actor_view(instance, combat, actor_id),
    )


def _intent(instance, kind: str, **fields) -> dict:
    version = int(_state(instance)["version"])
    return {
        "intent_id": f"{kind}-{version}", "type": kind,
        "expected_version": version, "submitted_by": "gm", **fields,
    }


def _resolve(engine, instance, intent: dict, rolls=()) -> dict:
    return engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))


def _resolve_ok(engine, instance, intent: dict, rolls=()) -> dict:
    resolved = _resolve(engine, instance, intent, rolls)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved


def _refusal(engine, instance, intent: dict, rolls=()) -> str:
    resolved = _resolve(engine, instance, intent, rolls)
    assert resolved["ok"] is False, resolved
    return str(resolved.get("error") or resolved.get("errors"))


def _cast_familiar(
    engine, instance, *, form: str = "imp", slot: int = 0,
    creature_type: str = "", distance: int = 5, rolls=(11,),
) -> dict:
    payload = {
        "actor_id": PLAYER, "target_ids": [PLAYER],
        "spell_ref": SPELL, "slot_level": slot,
        "form_ref": form, "summon_distance": distance,
    }
    if creature_type:
        payload["summon_creature_type"] = creature_type
    intent = _intent(instance, "cast_spell", **payload)
    resolved = _resolve(engine, instance, intent, rolls)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]
    return resolved


def _with_familiar(
    sheet: dict | None = None, *, form: str = "imp",
    enemy_position: int = 10, hp: int = 40,
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    engine, instance = _combat(
        sheet or _sheet(), enemy_position=enemy_position, hp=hp,
    )
    _cast_familiar(engine, instance, form=form)
    _fresh_turn(engine, instance, PLAYER)
    return engine, instance


def _familiar_attack_intent(instance, **fields) -> dict:
    payload = {
        "actor_id": PLAYER, "target_id": ENEMY, "attack_id": "sting-0",
    }
    payload.update(fields)
    return _intent(instance, "familiar_attack", **payload)


def _familiar_attack(
    engine, instance, rolls=(15, 4, 3, 3), **fields,
) -> dict:
    return _resolve(
        engine, instance, _familiar_attack_intent(instance, **fields),
        rolls=rolls,
    )


def _familiar_attack_ok(
    engine, instance, rolls=(15, 4, 3, 3), **fields,
) -> list[dict]:
    resolved = _familiar_attack(engine, instance, rolls, **fields)
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]
    return resolved["event_batch"]["events"]


def _spell_row(engine, instance, spell_ref: str, actor_id: str = PLAYER) -> dict:
    combat = _combat_state(instance)
    actor = engine._actor_view(instance, combat, actor_id)
    rows = engine._available_spells(instance, actor, combat["economy"])
    row = next((item for item in rows if item.get("spell_ref") == spell_ref), None)
    assert row is not None, spell_ref
    return row


def _monster(bundle, form_ref: str) -> dict:
    for catalog in bundle.list("monster_catalog"):
        for entry in catalog.get("entries") or []:
            if str(entry.get("id") or "") == form_ref:
                return entry
    raise AssertionError(f"{form_ref} is not in the monster catalog")


# ---------------------------------------------------------------------------
# 1. declaration, whitelist, locale, level-one pool


def test_pact_of_the_chain_is_declared_against_the_warlock_pool() -> None:
    catalog = Dnd2024ClassFeatureCatalog.from_bundle(BUNDLE)
    parent = catalog.features_by_key[(WARLOCK, POOL)]
    assert len(parent.choice.enabled_options) == 25
    options = list(parent.choice.enabled_options)
    assert "feature:pact_of_the_chain" in options
    assert options.index("feature:pact_of_the_chain") == (
        options.index("feature:pact_of_the_blade") + 1
    )
    assert options.index("feature:pact_of_the_tome") == (
        options.index("feature:pact_of_the_chain") + 1
    )

    definition = catalog.features_by_key[(WARLOCK, "pact_of_the_chain")]
    assert definition.owner == WARLOCK
    assert definition.option_of == POOL
    assert definition.minimum_level == 1
    assert definition.source_ref == "srd-5.2.1:p74:pact-of-the-chain"
    assert definition.parameters == {
        "invocation_effect_status": "complete",
        "always_prepared": ["1:spell:find_familiar"],
        "free_cast_slots": [
            "pact_of_the_chain:1:unlimited:0:spell:find_familiar",
        ],
        "chain_familiar_spell": "spell:find_familiar",
        "chain_familiar_forms": list(CHAIN_FORMS),
    }


def test_the_seven_special_forms_exist_in_the_srd_monster_catalog() -> None:
    for form_ref in CHAIN_FORMS:
        entry = _monster(BUNDLE, form_ref)
        expected_type, expected_name, expected_hp, expected_attacks = (
            SPECIAL_FORMS[form_ref]
        )
        assert str(entry["creature_type"]) == expected_type, form_ref
        assert str(entry["name"]) == expected_name, form_ref
        assert int(entry["hp"]) == expected_hp, form_ref
        assert [str(item["id"]) for item in entry["attacks"]] == expected_attacks


def test_the_locale_labels_and_summaries_name_the_invocation() -> None:
    en = BUNDLE.get("class_feature_catalog", "srd_class_features")
    zh_bundle = RUNTIME.load_bundle("zh-CN")
    zh = zh_bundle.get("class_feature_catalog", "srd_class_features")
    assert en["labels"]["pact_of_the_chain"] == "Pact of the Chain"
    assert zh["labels"]["pact_of_the_chain"] == "链之魔契"
    en_summary = feature_summary(BUNDLE, WARLOCK, "pact_of_the_chain")
    zh_summary = feature_summary(zh_bundle, WARLOCK, "pact_of_the_chain")
    assert "Find Familiar" in en_summary
    assert "Imp, Pseudodragon, Quasit, Skeleton" in en_summary
    assert "反应" in zh_summary
    assert "寻获魔宠" in zh_summary


def test_the_level_one_builder_offers_pact_of_the_chain() -> None:
    runtime = Dnd2024Runtime()
    draft = monk_draft(runtime)
    draft.update(
        class_ref=WARLOCK,
        class_skill_refs=["skill:arcana", "skill:deception"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:warlock_a",
        base_abilities=dict(ABILITIES),
        name="Warlock",
        class_spell_choices={
            "cantrip_refs": ["spell:eldritch_blast", "spell:chill_touch"],
            "prepared_spell_refs": ["spell:hex", "spell:charm_person"],
            "spellbook_refs": [],
        },
    )
    slots = runtime.builder_choices(None, draft)["invocation_choices"]
    assert len(slots) == 1
    slot = slots[0]
    assert (slot["owner"], slot["feature_id"], slot["choice_id"]) == (
        WARLOCK, POOL, CHOICE,
    )
    assert slot["count"] == 1
    available = {row["value"] for row in slot["options"] if row["available"]}
    assert "feature:pact_of_the_chain" in available
    assert available == {
        "feature:eldritch_mind", "feature:armor_of_shadows",
        "feature:pact_of_the_blade", "feature:pact_of_the_chain",
        "feature:pact_of_the_tome",
    }


# ---------------------------------------------------------------------------
# 2. learnt always-prepared + unlimited free cast (Magic action)


def test_chain_grants_find_familiar_and_an_unlimited_free_cast_row() -> None:
    resolver = Dnd2024ClassFeatureResolver(BUNDLE)
    chain = _sheet((CHAIN,))
    plain = _sheet(None)
    chain_proj = spellcasting_projection(chain["ruleset_character"], resolver)
    plain_proj = spellcasting_projection(plain["ruleset_character"], resolver)

    assert any(
        row.get("spell_ref") == SPELL for row in chain_proj["spell_grants"]
    )
    assert SPELL in chain_proj["spell_refs"]
    assert any(
        row.get("spell_ref") == SPELL
        and row.get("recharge") == "unlimited"
        and int(row.get("spell_level", 0)) == 1
        for row in chain_proj["free_cast_slots"]
    )
    assert spell_slot_route(chain_proj, SPELL) is True
    # 同样形状的普通魔契师：没有授予、没有免槽行、没有槽路线。
    assert not any(
        row.get("spell_ref") == SPELL for row in plain_proj["spell_grants"]
    )
    assert SPELL not in plain_proj["spell_refs"]
    assert plain_proj["free_cast_slots"] == []
    assert spell_slot_route(plain_proj, SPELL) is False


def test_free_cast_uses_the_magic_action_without_spending_a_slot() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    before = deepcopy(_canonical(instance)["spellcasting"]["class"]["slots_current"])
    resolved = _cast_familiar(engine, instance, form="imp", slot=0)
    events = resolved["event_batch"]["events"]
    types = [event["type"] for event in events]
    assert "dnd2024.attack.spent" not in types
    assert not any(
        event["type"] == "dnd2024.spell.slot_spent" for event in events
    )
    action = next(
        event for event in events if event["type"] == "dnd2024.action.spent"
    )
    assert action["resource"] == "action"
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"] == before
    assert _combat_state(instance)["economy"]["action"] == 0
    record = _familiar_record(instance)
    assert record["source_spell_ref"] == SPELL
    assert record["owner_actor_id"] == PLAYER
    assert record["form_ref"] == "imp"
    assert _combat_state(instance)["reactions"][FAMILIAR] == 1


def test_a_paid_cast_still_spends_the_pact_magic_slot() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    resolved = _cast_familiar(engine, instance, form="imp", slot=1)
    events = resolved["event_batch"]["events"]
    slot_event = next(
        event for event in events
        if event["type"] == "dnd2024.spell.slot_spent"
    )
    assert slot_event["slot_level"] == 1
    assert slot_event["amount"] == 1
    assert _canonical(instance)["spellcasting"]["class"]["slots_current"] == {
        "1": 0,
    }
    assert _familiar_record(instance)["form_ref"] == "imp"


def test_the_panel_offers_the_free_cast_and_the_slot_when_available() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    row = _spell_row(engine, instance, SPELL)
    assert row["summon_kind"] == "statblock"
    assert row["available_slot_levels"] == [0, 1]
    _canonical(instance)["spellcasting"]["class"]["slots_current"]["1"] = 0
    row = _spell_row(engine, instance, SPELL)
    assert row["available_slot_levels"] == [0]


# ---------------------------------------------------------------------------
# 3. special forms: seven whitelisted stat blocks, ordinary pool untouched


@pytest.mark.parametrize("form_ref", CHAIN_FORMS)
def test_each_special_form_summons_its_statblock_with_its_own_type(
    form_ref: str,
) -> None:
    expected_type, expected_name, expected_hp, expected_attacks = (
        SPECIAL_FORMS[form_ref]
    )
    engine, instance = _combat(_sheet((CHAIN,)))
    _cast_familiar(engine, instance, form=form_ref, slot=0)
    record = _familiar_record(instance)
    assert record["form_ref"] == form_ref
    assert record["creature_type"] == expected_type
    assert record["derived"]["name"] == expected_name
    assert record["hp"] == expected_hp
    assert record["max_hp"] == expected_hp
    assert [attack["id"] for attack in record["derived"]["attacks"]] == (
        expected_attacks
    )
    view = engine._actor_view(instance, _combat_state(instance), FAMILIAR)
    assert view["creature_type"] == expected_type
    assert view["name"] == expected_name
    assert view["kind"] == "summon"
    assert view["side"] == "party"
    assert view["attacks"] == record["derived"]["attacks"]


def test_a_caster_without_the_invocation_cannot_pick_a_special_form() -> None:
    engine, instance = _combat(_wizard_sheet())
    intent = _intent(
        instance, "cast_spell", actor_id=PLAYER, target_ids=[PLAYER],
        spell_ref=SPELL, slot_level=1, form_ref="imp",
        summon_creature_type="fey", summon_distance=5,
    )
    resolved = _resolve(engine, instance, intent, rolls=[11])
    assert resolved["ok"] is False
    assert str(resolved.get("error")) == (
        "the chosen form is not in this summon's form pool"
    )


def test_ordinary_forms_still_need_one_of_the_three_creature_types() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    missing = _intent(
        instance, "cast_spell", actor_id=PLAYER, target_ids=[PLAYER],
        spell_ref=SPELL, slot_level=0, form_ref="bat", summon_distance=5,
    )
    resolved = _resolve(engine, instance, missing, rolls=[11])
    assert resolved["ok"] is False
    assert str(resolved.get("error")) == (
        "a summon creature type must be chosen from the spell's list"
    )

    chosen = _cast_familiar(
        engine, instance, form="bat", slot=0, creature_type="fey",
    )
    assert chosen["ok"] is True
    record = _familiar_record(instance)
    assert record["form_ref"] == "bat"
    assert record["creature_type"] == "fey"


def test_a_special_form_keeps_its_own_type_when_the_panel_sends_a_type() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    # The spell panel writes `summon_creature_type` with every statblock cast;
    # a special form still takes the type carried by its catalogue entry.
    _cast_familiar(engine, instance, form="imp", slot=0, creature_type="celestial")
    record = _familiar_record(instance)
    assert record["form_ref"] == "imp"
    assert record["creature_type"] == "fiend"


def test_an_unknown_form_is_refused_even_for_chain() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    intent = _intent(
        instance, "cast_spell", actor_id=PLAYER, target_ids=[PLAYER],
        spell_ref=SPELL, slot_level=0, form_ref="nope",
        summon_creature_type="fey", summon_distance=5,
    )
    resolved = _resolve(engine, instance, intent, rolls=[11])
    assert resolved["ok"] is False
    assert "unknown form reference: 'nope'" in str(resolved.get("error"))


def test_the_form_whitelist_is_read_from_the_declaration() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    actor = engine._actor_view(instance, _combat_state(instance), PLAYER)
    assert chain_familiar_forms(
        engine.features, engine._feature_character(actor),
    ) == CHAIN_FORMS
    plain_engine, plain_instance = _combat(_sheet(None))
    plain = plain_engine._actor_view(
        plain_instance, _combat_state(plain_instance), PLAYER,
    )
    assert chain_familiar_forms(
        engine.features, engine._feature_character(plain),
    ) == ()


def test_extra_forms_are_scoped_to_the_declared_spell() -> None:
    from src.rulesets.dnd2024.combat.primitives import CombatIntentError
    from src.rulesets.dnd2024.combat.summoning import summon_cast_plan

    engine, instance = _combat(_sheet((CHAIN,)))
    combat = _combat_state(instance)
    actor = engine._actor_view(instance, combat, PLAYER)
    effect = deepcopy(engine.catalog.spell_effects["find_familiar"])
    payload = {
        "form_ref": "imp",
        "summon_creature_type": "fey",
        "summon_distance": 5,
    }
    allowed = summon_cast_plan(
        engine, combat, actor, effect, payload,
        spell_ref=SPELL, slot_level=0, range_ft=10, origin_space_id="",
    )
    assert allowed["record"]["creature_type"] == "fiend"
    with pytest.raises(CombatIntentError, match="form pool"):
        summon_cast_plan(
            engine, combat, actor, effect, payload,
            spell_ref="spell:other_summon", slot_level=0,
            range_ft=10, origin_space_id="",
        )
    # Projection has the same scope: only Find Familiar gains special forms.
    ordinary = engine._statblock_summon_forms(
        effect, actor, "spell:other_summon",
    )
    assert all("creature_type" not in form for form in ordinary)
    assert "imp" not in {form["id"] for form in ordinary}
    familiar_forms = engine._statblock_summon_forms(effect, actor, SPELL)
    assert "imp" in {form["id"] for form in familiar_forms}


# ---------------------------------------------------------------------------
# 4. forgo-attack success path


def test_the_familiar_attack_row_filters_out_of_range_targets() -> None:
    engine, instance = _instance(_sheet((CHAIN,)))
    near = goblin(position=10)
    far = goblin(position=30)
    far["id"] = "goblin-2"
    far["name"] = "Far Goblin"
    _resolve_ok(engine, instance, {
        "intent_id": "start-two-enemies", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [near, far], "player_positions": {"gm": 0},
    }, rolls=[20, 1, 10])
    _cast_familiar(engine, instance, form="imp", distance=5)
    _fresh_turn(engine, instance, PLAYER)
    row = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "familiar_attack"
    )
    assert [target["actor_id"] for target in row["targets"]] == [
        "enemy:goblin-1",
    ]
    assert row["targets"][0]["distance_ft"] == 5


def test_forgo_attack_pays_the_owner_attack_and_the_familiar_reaction() -> None:
    engine, instance = _with_familiar()
    rng = SequenceRng([15, 4, 3, 3, 99])
    intent = _familiar_attack_intent(instance)
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert rng.values == [99]  # exactly the server-side d20 + damage dice
    assert [event["type"] for event in events] == [
        "intent.submitted",
        "dnd2024.attack.spent",
        "dnd2024.reaction.spent",
        "check.resolved",
        "resource.changed",
        "resource.changed",
    ]
    owner_cost, familiar_cost = events[1], events[2]
    assert owner_cost["actor_id"] == PLAYER
    assert owner_cost["resource"] == "action"
    assert owner_cost["attacks_per_action"] == 1
    assert familiar_cost == {
        "type": "dnd2024.reaction.spent",
        "actor_id": FAMILIAR,
        "reason": "pact_of_the_chain",
    }
    check = events[3]
    assert check["kind"] == "attack"
    assert check["actor_id"] == FAMILIAR
    assert check["target_id"] == ENEMY
    assert check["modifier"] == 5
    assert check["rolls"] == [15]
    assert check["success"] is True
    assert check["advantage_mode"] == ""
    assert "opportunity" not in json.dumps(events)
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]
    assert _combat_state(instance)["enemies"]["goblin-1"]["hp"] == 27
    assert _combat_state(instance)["economy"]["action"] == 0
    assert _combat_state(instance)["economy"]["attacks_remaining"] == 0
    assert _combat_state(instance)["reactions"][FAMILIAR] == 0
    assert _combat_state(instance)["reactions"][PLAYER] == 1


def test_the_familiar_attacks_with_its_statblock_damage_and_parts() -> None:
    engine, instance = _with_familiar()
    events = _familiar_attack_ok(engine, instance)
    damage = [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
    ]
    assert [(row["amount"], row["damage_type"]) for row in damage] == [
        (7, "piercing"), (6, "poison"),
    ]
    assert all(row["source_actor_id"] == FAMILIAR for row in damage)


# ---------------------------------------------------------------------------
# 5. attack-budget semantics


def test_level_one_forgo_spends_the_whole_attack_action() -> None:
    engine, instance = _with_familiar()
    _familiar_attack_ok(engine, instance)
    assert _combat_state(instance)["economy"]["action"] == 0
    assert _combat_state(instance)["economy"]["attacks_remaining"] == 0

    # 反应已经花掉，下一次首先被反应门拦下。
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == "the familiar cannot take a reaction"
    # 即便把反应补回来（例如另一个来源给了反应），动作也已经没了。
    _combat_state(instance)["reactions"][FAMILIAR] = 1
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "the Attack action is no longer available"
    )


def test_thirsting_blade_leaves_the_pact_attack_after_forgoing_one() -> None:
    sheet = _sheet((PACT, THIRSTING, CHAIN), level=5)
    engine, instance = _combat(sheet, enemy_position=5, hp=100)
    thirsting._carry(instance, RUNTIME, "item:longsword")
    bound = _resolve_ok(engine, instance, _intent(
        instance, "class_capability",
        actor_id=PLAYER, capability_id="pact_weapon_bind",
        item_ref="item:longsword",
    ))
    assert bound["ok"] is True
    _cast_familiar(engine, instance, form="imp", slot=0, distance=10)
    _fresh_turn(engine, instance, PLAYER)

    events = _familiar_attack_ok(engine, instance)
    owner_cost = events[1]
    assert owner_cost["attacks_per_action"] == 2
    assert owner_cost["pact_attacks_per_action"] == 1
    assert owner_cost["pact_weapon"] is True
    economy = _combat_state(instance)["economy"]
    assert economy["action"] == 0
    assert economy["attacks_remaining"] == 1
    assert economy["pact_attacks_remaining"] == 1

    sword_ref = addressed_weapon_ref(instance, PLAYER, "item:longsword")
    _resolve_ok(engine, instance, _intent(
        instance, "attack", actor_id=PLAYER, target_id=ENEMY,
        weapon_ref=sword_ref,
    ), rolls=[15, 4])
    economy = _combat_state(instance)["economy"]
    assert economy["attacks_remaining"] == 0
    assert economy["pact_attacks_remaining"] == 0
    refused = _resolve(engine, instance, _intent(
        instance, "attack", actor_id=PLAYER, target_id=ENEMY,
        weapon_ref=sword_ref,
    ), rolls=[15, 4])
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "the Attack action is no longer available"
    )


def test_the_attack_gate_refuses_a_forgo_when_no_attack_is_left() -> None:
    engine, instance = _with_familiar()
    economy = _combat_state(instance)["economy"]
    economy["action"] = 0
    economy["attacks_remaining"] = 0
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "the Attack action is no longer available"
    )


# ---------------------------------------------------------------------------
# 6. refusal matrix


def test_a_caster_without_the_invocation_cannot_command_a_familiar() -> None:
    # 法师确实有寻获魔宠的魔宠（蝙蝠），但没有祈唤就不是链之魔契的魔宠。
    engine, instance = _combat(_wizard_sheet())
    _cast_familiar(
        engine, instance, form="bat", slot=1, creature_type="fey",
    )
    _fresh_turn(engine, instance, PLAYER)
    refused = _familiar_attack(engine, instance, attack_id="bite-0")
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "this actor cannot command a chained familiar"
    )
    # 普通魔契师同样没有指挥权，哪怕没有魔宠也先说"不能指挥"。
    plain_engine, plain_instance = _combat(_sheet(None))
    refused = _familiar_attack(plain_engine, plain_instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "this actor cannot command a chained familiar"
    )


def test_chain_without_a_familiar_has_nothing_to_command() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    _fresh_turn(engine, instance, PLAYER)
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == "you have no familiar to command"


def test_a_familiar_not_in_the_combat_order_is_refused() -> None:
    engine, instance = _with_familiar()
    combat = _combat_state(instance)
    combat["initiative"].remove(FAMILIAR)
    combat["turn_slots"] = [
        slot for slot in combat["turn_slots"]
        if slot.get("actor_id") != FAMILIAR
    ]
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "your familiar is not in this combat"
    )


def test_an_ambiguous_find_familiar_record_fails_closed() -> None:
    engine, instance = _with_familiar()
    summons_state = _summons(instance)
    key = next(iter(summons_state))
    summons_state["find_familiar:dup"] = dict(
        summons_state[key], summon_id="find_familiar:dup",
    )
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == "your familiar is ambiguous"


@pytest.mark.parametrize(
    "mutation",
    [
        pytest.param("zero_hp", id="zero-hp"),
        pytest.param("dead", id="dead"),
        pytest.param("no_reaction", id="no-reaction"),
        pytest.param("incapacitated", id="incapacitated"),
        pytest.param("stunned", id="stunned"),
        pytest.param("slowed", id="cannot-take-reactions"),
        pytest.param("reaction_blocked", id="reaction-blocked"),
    ],
)
def test_the_familiar_needs_hp_and_a_usable_reaction(
    mutation: str,
) -> None:
    engine, instance = _with_familiar()
    record = _familiar_record(instance)
    if mutation == "zero_hp":
        record["hp"] = 0
    elif mutation == "dead":
        record["conditions"]["dead"] = {"duration": "permanent"}
    elif mutation == "no_reaction":
        _combat_state(instance)["reactions"][FAMILIAR] = 0
    else:
        record["conditions"][mutation] = {"duration": "turn_end"}
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "the familiar cannot take a reaction"
    )


def test_an_incapacitated_owner_cannot_forgo_an_attack() -> None:
    engine, instance = _with_familiar()
    _canonical(instance).setdefault("conditions", {})["incapacitated"] = {
        "duration": "turn_end",
    }
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "an incapacitated actor cannot take actions"
    )


def test_the_target_must_be_a_living_hostile_actor() -> None:
    engine, instance = _with_familiar()
    refused = _familiar_attack(engine, instance, target_id=PLAYER)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "attack target must be a living hostile actor"
    )
    engine, instance = _with_familiar()
    _combat_state(instance)["enemies"]["goblin-1"]["hp"] = 0
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "attack target must be a living hostile actor"
    )


def test_a_wall_between_the_familiar_and_target_blocks_the_attack() -> None:
    wall = {
        "id": "w-solid", "x0": 3.0, "y0": 0.0, "x1": 3.0, "y1": 9.0,
        "blocks_movement": True, "blocks_sight": True,
        "door": False, "door_state": "closed",
    }
    engine, instance = _instance(_sheet((CHAIN,)))
    resolved = _resolve_ok(engine, instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=5, hp=40)],
        "player_positions": {"gm": 0},
        "board": {**deepcopy(GRID_BOARD), "walls": [deepcopy(wall)]},
        "spatial_positions": {
            PLAYER: {"x": 1, "y": 1}, ENEMY: {"x": 5, "y": 1},
        },
    }, rolls=[20, 1])
    assert resolved["ok"] is True
    _cast_familiar_grid = _resolve_ok(engine, instance, _intent(
        instance, "cast_spell", actor_id=PLAYER, target_ids=[PLAYER],
        spell_ref=SPELL, slot_level=0, form_ref="imp",
        target_cell={"x": 2, "y": 1},
    ), rolls=[11])
    assert _cast_familiar_grid["ok"] is True
    _fresh_turn(engine, instance, PLAYER)
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "a wall blocks the line to that target"
    )


def test_an_out_of_range_or_unknown_attack_is_refused() -> None:
    engine, instance = _with_familiar(enemy_position=30)
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "target is out of range (25 > 5 feet)"
    )
    engine, instance = _with_familiar()
    refused = _familiar_attack(engine, instance, attack_id="bite-0")
    assert refused["ok"] is False
    assert str(refused.get("error")) == "the familiar has no such attack"


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param({"foo": 1}, id="unknown-field"),
        pytest.param({"rolls": [20]}, id="client-rng"),
    ],
)
def test_the_intent_is_a_closed_shape(extra: dict) -> None:
    engine, instance = _with_familiar()
    resolved = _resolve(
        engine, instance, _familiar_attack_intent(instance, **extra),
    )
    assert resolved["ok"] is False
    assert str(resolved.get("error")) == (
        "familiar_attack intent has unknown field(s)"
    )


def test_a_non_current_actor_is_refused_by_the_generic_turn_gate() -> None:
    engine, instance = _with_familiar()
    combat = _combat_state(instance)
    combat["turn_index"] = combat["initiative"].index(ENEMY)
    refused = _familiar_attack(engine, instance)
    assert refused["ok"] is False
    assert str(refused.get("error")) == "it is not this actor's turn"


# ---------------------------------------------------------------------------
# 7. not an Opportunity Attack


def test_opportunity_attack_blocked_stops_opportunity_attacks_not_a_forgo() -> None:
    engine, instance = _with_familiar()
    record = _familiar_record(instance)
    record["conditions"]["opportunity_attack_blocked"] = {
        "duration": "turn_end",
    }
    combat = _combat_state(instance)
    familiar = engine._actor_view(instance, combat, FAMILIAR)
    assert engine._reaction_eligible(
        combat, familiar, opportunity=True,
    ) is False
    assert engine._reaction_eligible(
        combat, familiar, opportunity=False,
    ) is True

    events = _familiar_attack_ok(engine, instance)
    assert any(
        event["type"] == "dnd2024.reaction.spent"
        and event.get("reason") == "pact_of_the_chain"
        for event in events
    )
    check = next(
        event for event in events if event["type"] == "check.resolved"
    )
    assert check["success"] is True
    assert check["advantage_mode"] == ""
    assert _combat_state(instance)["reactions"][PLAYER] == 1
    assert _combat_state(instance)["reactions"][FAMILIAR] == 0


def test_escape_the_horde_only_applies_when_the_roll_is_an_opportunity_attack() -> None:
    sheet = _sheet((CHAIN,))
    engine, instance = _instance(sheet)
    hunter = _hunter(7, "escape_the_horde")
    instance.players["ally"] = {
        "character_name": "Ally", "character_sheet": deepcopy(hunter),
    }
    started = _resolve(engine, instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=10, hp=40)],
        "player_positions": {"gm": 0, "ally": 0},
    }, rolls=[20, 1, 10])
    assert started["ok"] is True, started
    engine.apply_batch(instance, started["event_batch"])
    _fresh_turn(engine, instance, PLAYER)
    _cast_familiar(engine, instance, form="imp")
    combat = _combat_state(instance)
    familiar = engine._actor_view(instance, combat, FAMILIAR)
    hunter_view = engine._actor_view(instance, combat, "player:ally")
    assert engine._defensive_tactics_option(hunter_view) == "escape_the_horde"
    ordinary = engine._attack_check_mode(
        instance, combat, familiar, hunter_view, False,
        ability="", declared_reckless=False, opportunity=False,
    )
    opportunity = engine._attack_check_mode(
        instance, combat, familiar, hunter_view, False,
        ability="", declared_reckless=False, opportunity=True,
    )
    assert "escape_the_horde" not in {
        source["code"] for source in ordinary["sources"]
    }
    assert "escape_the_horde" in {
        source["code"] for source in opportunity["sources"]
    }
    _fresh_turn(engine, instance, PLAYER)
    events = _familiar_attack_ok(engine, instance)
    check = next(
        event for event in events if event["type"] == "check.resolved"
    )
    assert "escape_the_horde" not in {
        source["code"] for source in check["advantage_sources"]
    }
    assert check["advantage_mode"] != "disadvantage"


def test_the_forgo_roll_never_applies_escape_the_horde() -> None:
    """The familiar's attack is settled with ``opportunity=False``.

    The intent gate refuses an allied target, so this calls the settlement
    entry directly against the hunter to prove the *roll* itself carries no
    Opportunity-Attack-only modifier (the same target as an opportunity
    attack still gets disadvantage).
    """

    sheet = _sheet((CHAIN,))
    engine, instance = _instance(sheet)
    hunter = _hunter(7, "escape_the_horde")
    instance.players["ally"] = {
        "character_name": "Ally", "character_sheet": deepcopy(hunter),
    }
    started = _resolve(engine, instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=10, hp=40)],
        "player_positions": {"gm": 0, "ally": 0},
    }, rolls=[20, 1, 10])
    assert started["ok"] is True, started
    engine.apply_batch(instance, started["event_batch"])
    _fresh_turn(engine, instance, PLAYER)
    _cast_familiar(engine, instance, form="imp")
    combat = _combat_state(instance)
    events = familiar_attack_events(
        engine, instance, combat,
        {
            "intent_id": "forgo-hunter", "actor_id": PLAYER,
            "target_id": "player:ally", "attack_id": "sting-0",
        },
        SequenceRng([15, 4, 3, 3]),
    )
    check = next(
        event for event in events if event["type"] == "check.resolved"
    )
    assert "escape_the_horde" not in {
        source["code"] for source in check.get("advantage_sources") or []
    }
    assert check["advantage_mode"] != "disadvantage"

    opportunity = engine._attack_events(
        instance, combat,
        {
            "intent_id": "opportunity-hunter", "actor_id": FAMILIAR,
            "target_id": "player:ally", "attack_id": "sting-0",
        },
        SequenceRng([15, 4, 3, 3]),
        actor_view=engine._actor_view(instance, combat, FAMILIAR),
        opportunity=True, from_attack_action=False, spend_attack_action=True,
    )
    opp_check = next(
        event for event in opportunity
        if event["type"] == "check.resolved"
    )
    assert "escape_the_horde" in {
        source["code"] for source in opp_check.get("advantage_sources") or []
    }
    assert opp_check["advantage_mode"] == "disadvantage"


# ---------------------------------------------------------------------------
# 8. spell-panel projection


def test_the_spell_panel_projects_ordinary_plus_special_forms() -> None:
    engine, instance = _combat(_sheet((CHAIN,)))
    row = _spell_row(engine, instance, SPELL)
    assert row["summon_kind"] == "statblock"
    assert row["summon_creature_types"] == ["celestial", "fey", "fiend"]
    forms = row["summon_forms"]
    assert len(forms) == 32
    ordinary = forms[:25]
    assert all("creature_type" not in form for form in ordinary)
    assert [form["id"] for form in ordinary] == [
        "baboon", "badger", "bat", "cat", "crab", "deer", "eagle", "frog",
        "giant-fire-beetle", "giant-fly", "goat", "hawk", "hyena", "jackal",
        "lizard", "octopus", "owl", "piranha", "rat", "raven", "scorpion",
        "seahorse", "spider", "vulture", "weasel",
    ]
    special = forms[25:]
    assert [form["id"] for form in special] == list(CHAIN_FORMS)
    assert [form["creature_type"] for form in special] == [
        SPECIAL_FORMS[form][0] for form in CHAIN_FORMS
    ]


def test_a_non_chain_caster_keeps_only_the_ordinary_statblock_pool() -> None:
    engine, instance = _combat(_wizard_sheet())
    row = _spell_row(engine, instance, SPELL)
    assert row["summon_creature_types"] == ["celestial", "fey", "fiend"]
    forms = row["summon_forms"]
    assert len(forms) == 25
    assert all("creature_type" not in form for form in forms)
    assert "imp" not in {form["id"] for form in forms}


def test_template_summons_keep_their_projection_and_gain_the_type_list() -> None:
    engine, instance = _combat(_paladin_sheet())
    steed = _spell_row(engine, instance, "spell:find_steed")
    assert steed["mode"] == "summon"
    assert steed["summon_kind"] == "template"
    assert steed["summon_creature_types"] == ["celestial", "fey", "fiend"]
    assert "summon_forms" not in steed

    wizard_sheet = _wizard_sheet(9)
    class_block = wizard_sheet["ruleset_character"]["spellcasting"]["class"]
    class_block["prepared_spell_refs"].append("spell:giant_insect")
    class_block["spellbook_refs"].append("spell:giant_insect")
    wizard_engine, wizard_instance = _combat(wizard_sheet)
    insect = _spell_row(wizard_engine, wizard_instance, "spell:giant_insect")
    assert insect["summon_kind"] == "template"
    assert insect["summon_creature_types"] == ["beast"]
    assert insect["summon_forms"] == [
        {"id": "centipede", "name": "Giant Centipede"},
        {"id": "spider", "name": "Giant Spider"},
        {"id": "wasp", "name": "Giant Wasp"},
    ]


# ---------------------------------------------------------------------------
# 9. available_intents row


def test_the_panel_offers_one_familiar_attack_row_with_its_statblock() -> None:
    engine, instance = _with_familiar()
    actions = engine.available_intents(instance, "gm")
    row = next(
        (action for action in actions if action["type"] == "familiar_attack"),
        None,
    )
    assert row is not None
    assert row["actor_id"] == PLAYER
    assert row["expected_version"] == _state(instance)["version"]
    assert row["familiar"] == {
        "actor_id": FAMILIAR, "name": "Imp", "hp": 21, "max_hp": 21,
    }
    assert row["attacks"] == [{
        "id": "sting-0", "name": "Sting", "attack_bonus": 5,
        "damage": [
            {"dice": "1d6+3", "type": "piercing"},
            {"dice": "2d6", "type": "poison"},
        ],
        "range": 5, "long_range": 5,
    }]
    assert [target["actor_id"] for target in row["targets"]] == [ENEMY]
    assert row["targets"][0]["hp"] == 40
    assert row["targets"][0]["side"] == "enemy"

    # The projected row's shape is directly resubmittable.
    payload = {
        "intent_id": "from-row", "type": row["type"],
        "expected_version": row["expected_version"], "submitted_by": "gm",
        "actor_id": row["actor_id"],
        "target_id": row["targets"][0]["actor_id"],
        "attack_id": row["attacks"][0]["id"],
    }
    resolved = _resolve_ok(engine, instance, payload, rolls=[15, 4, 3, 3])
    assert resolved["ok"] is True


def test_the_familiar_attack_row_disappears_when_unavailable() -> None:
    # 没有祈唤
    engine, instance = _combat(_sheet(None))
    assert not any(
        action["type"] == "familiar_attack"
        for action in engine.available_intents(instance, "gm")
    )
    # 有祈唤但还没施放寻获魔宠
    engine, instance = _combat(_sheet((CHAIN,)))
    _fresh_turn(engine, instance, PLAYER)
    assert not any(
        action["type"] == "familiar_attack"
        for action in engine.available_intents(instance, "gm")
    )
    # 反应已经花掉
    engine, instance = _with_familiar()
    _combat_state(instance)["reactions"][FAMILIAR] = 0
    assert not any(
        action["type"] == "familiar_attack"
        for action in engine.available_intents(instance, "gm")
    )
    # 魔宠失能
    engine, instance = _with_familiar()
    _familiar_record(instance)["conditions"]["incapacitated"] = {
        "duration": "turn_end",
    }
    assert not any(
        action["type"] == "familiar_attack"
        for action in engine.available_intents(instance, "gm")
    )
    # 没有活着的敌对目标
    engine, instance = _with_familiar()
    _combat_state(instance)["enemies"]["goblin-1"]["hp"] = 0
    assert not any(
        action["type"] == "familiar_attack"
        for action in engine.available_intents(instance, "gm")
    )
    # 持有者没有攻击可让渡
    engine, instance = _with_familiar()
    economy = _combat_state(instance)["economy"]
    economy["action"] = 0
    economy["attacks_remaining"] = 0
    assert not any(
        action["type"] == "familiar_attack"
        for action in engine.available_intents(instance, "gm")
    )


# ---------------------------------------------------------------------------
# 10. apply / replay / save-load


def test_replay_and_save_load_keep_the_forgo_payment_once() -> None:
    engine, instance = _with_familiar()
    rng = SequenceRng([15, 4, 3, 3])
    resolved = engine.resolve_intent(
        instance, _familiar_attack_intent(instance), rng,
    )
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"]
    state_after = deepcopy(_state(instance))
    assert state_after["combat"]["enemies"]["goblin-1"]["hp"] == 27
    assert state_after["combat"]["economy"]["action"] == 0
    assert state_after["combat"]["reactions"][FAMILIAR] == 0

    replayed = engine.apply_batch(instance, resolved["event_batch"])
    assert replayed["duplicate"] is True
    assert _state(instance) == state_after

    loaded = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
    loaded_state = _state(loaded)
    assert loaded_state["combat"]["enemies"]["goblin-1"]["hp"] == 27
    assert loaded_state["combat"]["economy"]["action"] == 0
    assert loaded_state["combat"]["economy"]["attacks_remaining"] == 0
    assert loaded_state["combat"]["reactions"][FAMILIAR] == 0
    assert loaded_state["combat"]["reactions"][PLAYER] == 1
    record = next(iter(loaded_state["party"]["summons"].values()))
    assert record["form_ref"] == "imp"
    assert record["creature_type"] == "fiend"
    assert record["hp"] == 21
    assert not any(
        action["type"] == "familiar_attack"
        for action in engine.available_intents(loaded, "gm")
    )
    refused = _familiar_attack(engine, loaded)
    assert refused["ok"] is False
    assert str(refused.get("error")) == (
        "the familiar cannot take a reaction"
    )
