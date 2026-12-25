"""S0-F35a：书之魔契 Pact of the Tome —— 影之书状态、休息咒唤与常备投影。

用例只走真实入口：休息提交走 `complete_rest` / 休息引擎（先校验后落账），
常备走 `prepared_view` / `spellcasting_projection`，战斗与探索读既有施法视图。
书契不另开升级账本，也不新增法术效果：11 个 1 环仪式没有 `spell_effects`，
它们能被选中、常备，但在战斗施法与探索投影里按既有路径处理（见 D-D）。
"""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest

from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024 import Dnd2024Runtime
from src.rulesets.dnd2024.character.book_of_shadows import (
    BOOK_OF_SHADOWS_FIELD,
    book_of_shadows,
    clear_book_of_shadows,
    conjure_book_of_shadows,
)
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.features.errors import ClassFeatureError
from src.rulesets.dnd2024.features.models import Dnd2024ClassFeatureCatalog
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine, RestError
from src.rulesets.dnd2024.spells.casting import spellcasting_projection
from src.rulesets.dnd2024.spells.feat_spells import feat_spell_grants
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from src.webui.services import ruleset_rest
from src.webui.services.ruleset_rest import LiveRulesetRestDependencies

import test_dnd2024_failed_d20_windows as f
import test_dnd2024_invocation_core as core

LOCALE = "en"
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"
TOME = "feature:pact_of_the_tome"
TOME_ID = "pact_of_the_tome"
FIELD = BOOK_OF_SHADOWS_FIELD

#: 书契的固定 5 个法术：3 个已实现伤害戏法 + 2 个无效果的 1 环仪式。
BOOK = {
    "cantrips": ["spell:fire_bolt", "spell:ray_of_frost", "spell:sacred_flame"],
    "rituals": ["spell:detect_magic", "spell:identify"],
}
OTHER_BOOK = {
    "cantrips": ["spell:acid_splash", "spell:dancing_lights", "spell:druidcraft"],
    "rituals": ["spell:alarm", "spell:comprehend_languages"],
}
#: 默认夹具（魔契师 1 级 + 智识学徒 cleric）已会/被授予的 4 个戏法。
EXCLUDED_CANTRIPS = {
    "spell:eldritch_blast", "spell:chill_touch",  # 魔契师已知戏法
    "spell:guidance", "spell:light",  # Magic Initiate 戏法
}
#: 默认夹具没有 1 环仪式在已准备或专长授予里，所以 11 个全在。
RITUAL_CANDIDATES = [
    "spell:alarm", "spell:comprehend_languages", "spell:detect_magic",
    "spell:detect_poison_and_disease", "spell:find_familiar",
    "spell:floating_disk", "spell:identify", "spell:illusory_script",
    "spell:purify_food_and_drink", "spell:speak_with_animals",
    "spell:unseen_servant",
]
CANTRIP_CANDIDATES = [
    "spell:acid_splash", "spell:dancing_lights", "spell:druidcraft",
    "spell:elementalism", "spell:fire_bolt", "spell:mage_hand", "spell:mending",
    "spell:message", "spell:minor_illusion", "spell:poison_spray",
    "spell:prestidigitation", "spell:produce_flame", "spell:ray_of_frost",
    "spell:resistance", "spell:sacred_flame", "spell:shillelagh",
    "spell:shocking_grasp", "spell:sorcerous_burst", "spell:spare_the_dying",
    "spell:starry_wisp", "spell:thaumaturgy", "spell:true_strike",
    "spell:vicious_mockery",
]
TOME_GRANT_SOURCE = {
    "kind": "class_feature",
    "owner": WARLOCK,
    "feature_id": TOME_ID,
    "granted_level": 1,
    "terrain": "",
    "choice_id": TOME_ID,
    "spell_ability": "cha",
}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def resolver(runtime: Dnd2024Runtime) -> Dnd2024ClassFeatureResolver:
    return Dnd2024ClassFeatureResolver(runtime.load_bundle(LOCALE))


@pytest.fixture(scope="module")
def engine(runtime: Dnd2024Runtime) -> Dnd2024RestEngine:
    return Dnd2024RestEngine(runtime.load_bundle(LOCALE))


def _sheet(picks: list[str] | None = None) -> dict:
    """A level-1 Warlock built by the real creator; Tome taken when asked."""

    return core._level_one_sheet(picks)[1]


def _conjured_sheet(runtime: Dnd2024Runtime, book: dict | None = None) -> dict:
    sheet = _sheet([TOME])
    result = runtime.complete_rest(
        None, sheet, "short", book_of_shadows=deepcopy(book or BOOK),
    )
    return result["character"]


def _conjured_events(result: dict) -> list[dict]:
    return [
        event for event in result["events"]
        if event["type"] == "book_of_shadows_conjured"
    ]


def _apply_events(instance: object, engine: object, events: list[dict]) -> None:
    version = ruleset_runtime.state(instance)["version"]
    batch = {
        "batch_id": f"batch_{version + 1}",
        "intent_id": f"intent_{version + 1}",
        "expected_version": version,
        "result_version": version + 1,
        "events": events,
    }
    applied = engine.apply_batch(instance, batch)
    assert applied["applied"] is True, applied


def _tome_grants(canonical: dict) -> list[dict]:
    return [
        row for row in Dnd2024ClassFeatureResolver(
            Dnd2024Runtime().load_bundle(LOCALE),
        ).spell_grant_rows(canonical)
        if row.get("feature_id") == TOME_ID
    ]


# ---------------------------------------------------------------------------
# D1-D2: declaration and availability
# ---------------------------------------------------------------------------


def test_the_tome_declaration_is_complete_and_whitelisted() -> None:
    bundle = Dnd2024Runtime().load_bundle(LOCALE)
    catalog = Dnd2024ClassFeatureCatalog.from_bundle(bundle)
    parent = catalog.features_by_key[(WARLOCK, POOL)]
    assert TOME in parent.choice.enabled_options
    # S0-F42 added gaze_of_two_minds (23 → 24); S0-F35c added pact_of_the_chain (24 → 25).
    assert len(parent.choice.enabled_options) == 25
    definition = catalog.features_by_key[(WARLOCK, TOME_ID)]
    assert definition.minimum_level == 1
    assert definition.option_of == POOL
    assert definition.parameters["invocation_effect_status"] == "complete"
    assert definition.parameters["book_of_shadows_cantrip_count"] == 3
    assert definition.parameters["book_of_shadows_ritual_count"] == 2
    assert definition.parameters["book_of_shadows_ritual_level"] == 1


def test_removing_the_tome_from_the_whitelist_fails_to_load() -> None:
    bundle = Dnd2024Runtime().load_bundle(LOCALE)
    entities = deepcopy(bundle.entities)
    raw = entities["class_feature_catalog"]["srd_class_features"]
    parent = next(
        item for item in raw["classes"]["warlock"]["features"]
        if item["id"] == POOL
    )
    parent["choice"]["enabled_options"] = [
        ref for ref in parent["choice"]["enabled_options"] if ref != TOME
    ]
    with pytest.raises(
        ClassFeatureError, match="does not list declared option pact_of_the_tome",
    ):
        Dnd2024ClassFeatureCatalog.from_bundle(replace(bundle, entities=entities))
    with pytest.raises(
        ClassFeatureError, match="does not list declared option pact_of_the_tome",
    ):
        Dnd2024ClassFeatureResolver(replace(bundle, entities=entities))


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (
            lambda p: p.__setitem__("book_of_shadows_protectors", 1),
            "has an unknown invocation key: book_of_shadows_protectors",
        ),
        (
            lambda p: p.__setitem__("book_of_shadows_cantrip_count", "3"),
            "book_of_shadows_cantrip_count must be int",
        ),
        (
            lambda p: p.__setitem__("book_of_shadows_ritual_count", -1),
            "book_of_shadows_ritual_count must be >= 0",
        ),
    ],
)
def test_a_tampered_tome_parameter_is_rejected_at_load(mutation, message) -> None:
    bundle = Dnd2024Runtime().load_bundle(LOCALE)
    entities = deepcopy(bundle.entities)
    raw = entities["class_feature_catalog"]["srd_class_features"]
    feature = next(
        item for item in raw["classes"]["warlock"]["features"]
        if item["id"] == TOME_ID
    )
    mutation(feature["parameters"])
    with pytest.raises(ClassFeatureError, match=message):
        Dnd2024ClassFeatureCatalog.from_bundle(replace(bundle, entities=entities))


def test_the_tome_is_offered_at_level_one_without_disturbing_others() -> None:
    plain_runtime, plain = core._level_one_sheet()
    main_runtime, tome = core._level_one_sheet([TOME])
    plain_req = core._pool_requirement(core._plan(plain_runtime, plain, picks=[])[0])
    tome_req = core._pool_requirement(core._plan(main_runtime, tome, picks=[])[0])
    plain_rows = {row["value"]: row for row in plain_req["options"]}
    tome_rows = {row["value"]: row for row in tome_req["options"]}
    assert plain_rows[TOME]["available"] is True
    for ref, row in plain_rows.items():
        if ref == TOME:
            continue
        assert tome_rows[ref]["available"] is row["available"], ref
        assert tome_rows[ref].get("unavailable_reasons") == row.get(
            "unavailable_reasons"
        ), ref


# ---------------------------------------------------------------------------
# T1: the rest projection
# ---------------------------------------------------------------------------


def test_a_non_tome_character_gets_no_book_row(engine: Dnd2024RestEngine) -> None:
    assert engine.rest_options(_sheet()["ruleset_character"])["book_of_shadows"] is None


def test_the_tome_character_sees_both_pools_without_a_book_yet(
    engine: Dnd2024RestEngine,
) -> None:
    canonical = _sheet([TOME])["ruleset_character"]
    before = deepcopy(canonical)
    options = engine.rest_options(canonical)["book_of_shadows"]
    assert (options["owner"], options["feature_id"]) == (WARLOCK, TOME_ID)
    assert (
        options["cantrip_count"], options["ritual_count"],
        options["ritual_level"],
    ) == (3, 2, 1)
    assert options["current"] is None
    cantrips = [row["ref"] for row in options["options"]["cantrips"]]
    rituals = [row["ref"] for row in options["options"]["rituals"]]
    assert cantrips == CANTRIP_CANDIDATES
    assert len(cantrips) == 23
    assert not EXCLUDED_CANTRIPS & set(cantrips)
    assert rituals == RITUAL_CANDIDATES
    assert all(row["level"] == 1 and row["ritual"] is True
               for row in options["options"]["rituals"])
    assert all(row["level"] == 0 and row["ritual"] is False
               for row in options["options"]["cantrips"])
    assert options["options"]["cantrips"][:3] == [
        {"ref": "spell:acid_splash", "name": "Acid Splash", "level": 0,
         "school": "evocation", "ritual": False},
        {"ref": "spell:dancing_lights", "name": "Dancing Lights", "level": 0,
         "school": "illusion", "ritual": False},
        {"ref": "spell:druidcraft", "name": "Druidcraft", "level": 0,
         "school": "transmutation", "ritual": False},
    ]
    # 投影是只读的：读选项不写角色卡，也不生成书。
    assert canonical == before


# ---------------------------------------------------------------------------
# T2-T4: conjuring on short/long rest, or not at all
# ---------------------------------------------------------------------------


def test_a_short_rest_conjures_the_book(runtime: Dnd2024Runtime) -> None:
    sheet = _sheet([TOME])
    result = runtime.complete_rest(
        None, sheet, "short", book_of_shadows=deepcopy(BOOK),
    )
    assert _conjured_events(result) == [{
        "type": "book_of_shadows_conjured",
        "owner": WARLOCK,
        "feature_id": TOME_ID,
        "cantrips": BOOK["cantrips"],
        "rituals": BOOK["rituals"],
        "replaced": False,
    }]
    canonical = result["character"]["ruleset_character"]
    assert canonical[FIELD] == BOOK
    options = Dnd2024RestEngine(runtime.load_bundle(LOCALE)).rest_options(
        canonical,
    )["book_of_shadows"]
    assert options["current"] == BOOK


def test_a_long_rest_replaces_the_old_book(runtime: Dnd2024Runtime) -> None:
    first = runtime.complete_rest(
        None, _sheet([TOME]), "short", book_of_shadows=deepcopy(BOOK),
    )
    result = runtime.complete_rest(
        None, first["character"], "long", book_of_shadows=deepcopy(OTHER_BOOK),
    )
    assert _conjured_events(result) == [{
        "type": "book_of_shadows_conjured",
        "owner": WARLOCK,
        "feature_id": TOME_ID,
        "cantrips": OTHER_BOOK["cantrips"],
        "rituals": OTHER_BOOK["rituals"],
        "replaced": True,
    }]
    canonical = result["character"]["ruleset_character"]
    assert canonical[FIELD] == OTHER_BOOK
    selection = Dnd2024SpellSelection(runtime.load_bundle(LOCALE))
    view = selection.prepared_view(canonical)
    cantrips = {row["spell_ref"] for row in view["cantrips"]}
    prepared = {row["spell_ref"] for row in view["prepared"]}
    assert set(OTHER_BOOK["cantrips"]) <= cantrips
    assert set(OTHER_BOOK["rituals"]) <= prepared
    assert not set(BOOK["cantrips"]) & cantrips
    assert not set(BOOK["rituals"]) & prepared
    refs = spellcasting_projection(
        canonical, Dnd2024ClassFeatureResolver(runtime.load_bundle(LOCALE)),
    )["spell_refs"]
    assert not set(BOOK["cantrips"] + BOOK["rituals"]) & set(refs)
    assert set(OTHER_BOOK["cantrips"] + OTHER_BOOK["rituals"]) <= set(refs)


@pytest.mark.parametrize("rest", ["short", "long"])
def test_not_submitting_leaves_the_book_alone(
    runtime: Dnd2024Runtime, rest: str,
) -> None:
    first = runtime.complete_rest(
        None, _sheet([TOME]), "short", book_of_shadows=deepcopy(BOOK),
    )
    kept = runtime.complete_rest(None, first["character"], rest)
    assert _conjured_events(kept) == []
    assert kept["character"]["ruleset_character"][FIELD] == BOOK

    bare_sheet = _sheet([TOME])
    bare = runtime.complete_rest(None, bare_sheet, rest)
    assert _conjured_events(bare) == []
    assert FIELD not in bare["character"]["ruleset_character"]


# ---------------------------------------------------------------------------
# T5: every illegal conjuring is refused before anything is committed
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (
            {"cantrips": BOOK["cantrips"][:2], "rituals": BOOK["rituals"]},
            "book of shadows cantrips must contain exactly 3 spells",
        ),
        (
            {"cantrips": BOOK["cantrips"] + ["spell:mage_hand"],
             "rituals": BOOK["rituals"]},
            "book of shadows cantrips must contain exactly 3 spells",
        ),
        (
            {"cantrips": BOOK["cantrips"], "rituals": BOOK["rituals"][:1]},
            "book of shadows rituals must contain exactly 2 spells",
        ),
        (
            {"cantrips": BOOK["cantrips"],
             "rituals": BOOK["rituals"] + ["spell:alarm"]},
            "book of shadows rituals must contain exactly 2 spells",
        ),
        (
            {"cantrips": ["spell:fire_bolt", "spell:fire_bolt",
                          "spell:ray_of_frost"],
             "rituals": BOOK["rituals"]},
            "book of shadows cantrips must not contain duplicate spells",
        ),
        (
            {"cantrips": BOOK["cantrips"],
             "rituals": ["spell:detect_magic", "spell:detect_magic"]},
            "book of shadows rituals must not contain duplicate spells",
        ),
        (
            {"cantrips": ["spell:detect_magic", "spell:ray_of_frost",
                          "spell:sacred_flame"],
             "rituals": BOOK["rituals"]},
            "spell:detect_magic is not a cantrip",
        ),
        (
            {"cantrips": BOOK["cantrips"],
             "rituals": ["spell:fire_bolt", "spell:identify"]},
            "spell:fire_bolt is not a level 1 ritual spell",
        ),
        (
            {"cantrips": BOOK["cantrips"],
             "rituals": ["spell:hex", "spell:identify"]},
            "spell:hex is not a level 1 ritual spell",
        ),
        (
            {"cantrips": ["spell:nope", "spell:ray_of_frost",
                          "spell:sacred_flame"],
             "rituals": BOOK["rituals"]},
            "book of shadows contains unknown spell spell:nope",
        ),
        (
            {"cantrips": ["spell:eldritch_blast", "spell:ray_of_frost",
                          "spell:sacred_flame"],
             "rituals": BOOK["rituals"]},
            "spell:eldritch_blast is already known as a cantrip"
            " and cannot be chosen for the Book of Shadows",
        ),
        (
            {"cantrips": ["spell:light", "spell:ray_of_frost",
                          "spell:sacred_flame"],
             "rituals": BOOK["rituals"]},
            "spell:light is already known as a cantrip"
            " and cannot be chosen for the Book of Shadows",
        ),
        (
            "nope",
            "book_of_shadows must be an object keyed by cantrips and rituals",
        ),
        (
            {**BOOK, "protectors": []},
            "book_of_shadows must be an object keyed by cantrips and rituals",
        ),
        (
            {"cantrips": BOOK["cantrips"]},
            "book_of_shadows must be an object keyed by cantrips and rituals",
        ),
        (
            {"cantrips": "spell:fire_bolt", "rituals": BOOK["rituals"]},
            "book of shadows cantrips must be an array of spell refs",
        ),
        (
            {"cantrips": [1, 2, 3], "rituals": BOOK["rituals"]},
            "book of shadows cantrips must be an array of spell refs",
        ),
    ],
)
def test_an_illegal_book_is_refused(engine: Dnd2024RestEngine, body, message) -> None:
    canonical = _sheet([TOME])["ruleset_character"]
    before = deepcopy(canonical)
    with pytest.raises(RestError, match=message):
        engine.validate_book_of_shadows(canonical, body)
    assert canonical == before


def test_a_prepared_ritual_cannot_enter_the_book(engine: Dnd2024RestEngine) -> None:
    canonical = _sheet([TOME])["ruleset_character"]
    canonical["spellcasting"]["class"]["prepared_spell_refs"].append(
        "spell:detect_magic",
    )
    with pytest.raises(
        RestError,
        match="spell:detect_magic is already prepared and cannot be chosen"
              " for the Book of Shadows",
    ):
        engine.validate_book_of_shadows(canonical, deepcopy(BOOK))


def test_a_feat_granted_ritual_cannot_enter_the_book(
    engine: Dnd2024RestEngine, runtime: Dnd2024Runtime,
) -> None:
    canonical = _sheet([TOME])["ruleset_character"]
    entry = canonical["spellcasting"]["magic_initiate"][0]
    entry["level_1_spell_id"] = "detect_magic"
    assert "spell:detect_magic" in {
        row["spell_ref"] for row in feat_spell_grants(canonical)
    }
    with pytest.raises(
        RestError,
        match="spell:detect_magic is already prepared and cannot be chosen"
              " for the Book of Shadows",
    ):
        engine.validate_book_of_shadows(canonical, deepcopy(BOOK))
    options = engine.rest_options(canonical)["book_of_shadows"]
    assert "spell:detect_magic" not in {
        row["ref"] for row in options["options"]["rituals"]
    }


def test_a_non_tome_character_cannot_conjure(engine: Dnd2024RestEngine) -> None:
    canonical = _sheet()["ruleset_character"]
    with pytest.raises(
        RestError, match="this character has no Book of Shadows to conjure",
    ):
        engine.validate_book_of_shadows(canonical, deepcopy(BOOK))


# ---------------------------------------------------------------------------
# T6: re-picking the same spells is legal and counts as a replacement
# ---------------------------------------------------------------------------


def test_the_same_spells_may_be_chosen_again(runtime: Dnd2024Runtime) -> None:
    first = runtime.complete_rest(
        None, _sheet([TOME]), "short", book_of_shadows=deepcopy(BOOK),
    )
    again = runtime.complete_rest(
        None, first["character"], "long", book_of_shadows=deepcopy(BOOK),
    )
    events = _conjured_events(again)
    assert len(events) == 1 and events[0]["replaced"] is True
    assert again["character"]["ruleset_character"][FIELD] == BOOK


# ---------------------------------------------------------------------------
# T7: the five spells are always prepared (and only while the book exists)
# ---------------------------------------------------------------------------


def test_the_book_grants_three_cantrips_and_two_rituals(runtime: Dnd2024Runtime) -> None:
    canonical = _conjured_sheet(runtime)["ruleset_character"]
    selection = Dnd2024SpellSelection(runtime.load_bundle(LOCALE))
    view = selection.prepared_view(canonical)
    cantrip_rows = {row["spell_ref"]: row for row in view["cantrips"]}
    prepared_rows = {row["spell_ref"]: row for row in view["prepared"]}
    for ref in BOOK["cantrips"]:
        assert cantrip_rows[ref]["sources"] == [TOME_GRANT_SOURCE]
        assert cantrip_rows[ref]["automation_status"] == "automated"
    for ref in BOOK["rituals"]:
        assert prepared_rows[ref]["sources"] == [TOME_GRANT_SOURCE]
        assert prepared_rows[ref]["automation_status"] == "not_automated"
    capacity = view["capacity"]
    assert capacity["granted"] == 5
    assert capacity["cantrip_used"] == 2
    assert capacity["prepared_used"] == 2

    resolver = Dnd2024ClassFeatureResolver(runtime.load_bundle(LOCALE))
    projected = spellcasting_projection(canonical, resolver)
    expected = BOOK["cantrips"] + BOOK["rituals"]
    assert [row["spell_ref"] for row in _tome_grants(canonical)] == expected
    for row in _tome_grants(canonical):
        assert row == {
            "owner": WARLOCK,
            "feature_id": TOME_ID,
            "spell_ref": row["spell_ref"],
            "granted_level": 1,
            "terrain": "",
            "choice_id": TOME_ID,
            "source": "class_feature",
            "spell_ability": "cha",
        }
    assert set(expected) <= set(projected["spell_refs"])
    assert [row["spell_ref"] for row in projected["spell_grants"]
            if row.get("feature_id") == TOME_ID] == expected


def test_an_unknown_spell_in_a_valid_block_grants_nothing_for_it(
    runtime: Dnd2024Runtime,
) -> None:
    canonical = _sheet([TOME])["ruleset_character"]
    conjure_book_of_shadows(
        canonical,
        ["spell:fire_bolt", "spell:ray_of_frost", "spell:nope"],
        BOOK["rituals"],
    )
    assert [row["spell_ref"] for row in _tome_grants(canonical)] == [
        "spell:fire_bolt", "spell:ray_of_frost",
        "spell:detect_magic", "spell:identify",
    ]


@pytest.mark.parametrize(
    "block",
    [
        "nope",
        {"cantrips": BOOK["cantrips"][:2], "rituals": BOOK["rituals"]},
        {**BOOK, "protectors": []},
        {"cantrips": ["spell:fire_bolt", "spell:fire_bolt",
                      "spell:ray_of_frost"], "rituals": BOOK["rituals"]},
        {"cantrips": ["fire_bolt", "spell:ray_of_frost", "spell:sacred_flame"],
         "rituals": BOOK["rituals"]},
    ],
)
def test_a_malformed_book_reads_as_no_book(
    runtime: Dnd2024Runtime, engine: Dnd2024RestEngine, block,
) -> None:
    canonical = _sheet([TOME])["ruleset_character"]
    canonical[FIELD] = block
    assert book_of_shadows(canonical) is None
    assert _tome_grants(canonical) == []
    options = engine.rest_options(canonical)["book_of_shadows"]
    assert options["current"] is None
    selection = Dnd2024SpellSelection(runtime.load_bundle(LOCALE))
    assert not any(
        row["spell_ref"] in BOOK["cantrips"]
        for row in selection.prepared_view(canonical)["cantrips"]
    )


# ---------------------------------------------------------------------------
# T8: combat view and casting
# ---------------------------------------------------------------------------


def _tome_combat(runtime: Dnd2024Runtime):
    engine, instance = core._combat([TOME], level=2)
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    conjure_book_of_shadows(canonical, BOOK["cantrips"], BOOK["rituals"])
    return engine, instance


def test_the_combat_view_shows_all_five_grants(runtime: Dnd2024Runtime) -> None:
    engine, instance = _tome_combat(runtime)
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    view = engine._player_view("gm", canonical)
    grants = {
        row["spell_ref"]: row for row in view["spell_grants"]
        if row.get("feature_id") == TOME_ID
    }
    assert list(grants) == BOOK["cantrips"] + BOOK["rituals"]
    for ref in BOOK["cantrips"]:
        assert grants[ref]["automation_status"] == "automated"
    for ref in BOOK["rituals"]:
        assert grants[ref]["automation_status"] == "not_automated"
    assert all(row["spell_ability"] == "cha" for row in grants.values())
    assert set(BOOK["cantrips"] + BOOK["rituals"]) <= set(view["spell_refs"])


def test_an_automated_book_cantrip_casts_with_charisma(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _tome_combat(runtime)
    resolved = core._cast(engine, instance, {
        "type": "cast_spell", "spell_ref": "spell:fire_bolt",
        "slot_level": 0, "target_id": "enemy:goblin-1",
    }, rolls=[18, 8])
    assert resolved["ok"] is True, resolved
    check = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "check.resolved"
    )
    # 魅力 15（+2）加熟练 +2；智力 10 只有 +0。差别正好落在修正值上。
    assert check["modifier"] == 4


def test_a_book_ritual_casts_as_adjudication_in_combat(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _tome_combat(runtime)
    resolved = core._cast(engine, instance, {
        "type": "cast_spell", "spell_ref": "spell:detect_magic",
        "slot_level": 1, "target_id": "player:gm",
    })
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    cast = next(event for event in events if event["type"] == "dnd2024.spell.cast")
    assert cast["adjudication_id"].startswith("sa_")
    assert any(
        event["type"] == "dnd2024.spell.adjudication.requested"
        for event in events
    )


def test_the_combat_offer_lists_the_book_cantrips_but_not_its_slow_rituals(
    runtime: Dnd2024Runtime,
) -> None:
    engine, instance = _tome_combat(runtime)
    offers = engine.available_intents(instance, "gm")
    cast = next(row for row in offers if row["type"] == "cast_spell")
    offered = {row["spell_ref"] for row in cast["spells"]}
    assert set(BOOK["cantrips"]) <= offered
    # detect_magic is Action-or-Ritual and self-targeted, so it is offered as
    # an adjudication row; identify's 1-minute cast keeps it out of combat.
    assert "spell:detect_magic" in offered
    assert "spell:identify" not in offered


# ---------------------------------------------------------------------------
# T9: exploration consumes the same projection
# ---------------------------------------------------------------------------


def test_exploration_sees_the_book_spells_only_while_it_exists(
    runtime: Dnd2024Runtime,
) -> None:
    conjured = _conjured_sheet(runtime)
    _, instance = f.monk_instance(runtime, conjured)
    explore = runtime._exploration_engine(LOCALE)
    canonical = f._canonical(instance)
    expected = BOOK["cantrips"] + BOOK["rituals"]
    assert set(expected) <= set(explore._spell_refs(canonical))
    action = next(
        row for row in explore.available_intents(instance, "gm")
        if row["type"] == "exploration.cast_spell"
    )
    offered = {row["spell_ref"] for row in action["spells"]}
    # 既有探索过滤器对无 spell_effects 的条目放行（exploration_spell_available
    # 对 None 返回 True），所以 5 个都出现在投影里；M9 明令不改可用意图集合，
    # 这里锚定现状而不是悄悄改写它。
    assert set(expected) <= offered

    _, bare_instance = f.monk_instance(runtime, _sheet([TOME]))
    bare_canonical = f._canonical(bare_instance)
    assert not set(expected) & set(explore._spell_refs(bare_canonical))
    bare_action = next(
        row for row in explore.available_intents(bare_instance, "gm")
        if row["type"] == "exploration.cast_spell"
    )
    bare_offered = {row["spell_ref"] for row in bare_action["spells"]}
    assert not set(expected) & bare_offered


# ---------------------------------------------------------------------------
# T10: death clears the book and revival does not bring it back
# ---------------------------------------------------------------------------


def test_failing_death_saves_clears_the_book(runtime: Dnd2024Runtime) -> None:
    engine, instance = _tome_combat(runtime)
    before = instance.get_character_sheet("gm")["ruleset_character"]
    assert book_of_shadows(before) == BOOK
    _apply_events(instance, engine, [{
        "type": "dnd2024.death_save.resolved", "actor_id": "player:gm",
        "successes": 0, "failures": 3, "dead": True,
    }])
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert "dead" in (canonical.get("conditions") or {})
    assert book_of_shadows(canonical) is None
    assert FIELD not in canonical
    view = Dnd2024SpellSelection(runtime.load_bundle(LOCALE)).prepared_view(
        canonical,
    )
    refs = {row["spell_ref"] for row in view["cantrips"] + view["prepared"]}
    assert not set(BOOK["cantrips"] + BOOK["rituals"]) & refs

    _apply_events(instance, engine, [{
        "type": "dnd2024.character.revived", "actor_id": "player:gm", "hp": 12,
    }])
    revived = instance.get_character_sheet("gm")["ruleset_character"]
    assert book_of_shadows(revived) is None


def test_damage_at_zero_hp_also_clears_the_book(runtime: Dnd2024Runtime) -> None:
    engine, instance = _tome_combat(runtime)
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical["resources"]["hp"] = 0
    canonical["conditions"] = {
        "death_saves": {"successes": 0, "failures": 2},
    }
    _apply_events(instance, engine, [{
        "type": "resource.changed", "resource": "hp", "target_id": "player:gm",
        "delta": -4, "amount": 4,
    }])
    fresh = instance.get_character_sheet("gm")["ruleset_character"]
    assert fresh["conditions"]["dead"]["source"] == "damage_at_zero_hp"
    assert book_of_shadows(fresh) is None


def test_clearing_a_missing_book_is_idempotent() -> None:
    canonical = _sheet([TOME])["ruleset_character"]
    assert clear_book_of_shadows(canonical) is None
    assert clear_book_of_shadows(canonical) is None
    conjure_book_of_shadows(canonical, BOOK["cantrips"], BOOK["rituals"])
    assert clear_book_of_shadows(canonical) == BOOK
    assert book_of_shadows(canonical) is None
    assert clear_book_of_shadows("not a mapping") is None


# ---------------------------------------------------------------------------
# T11: advancement and re-projection keep the book
# ---------------------------------------------------------------------------


def test_advancing_a_level_keeps_the_book_and_its_grants(
    runtime: Dnd2024Runtime,
) -> None:
    sheet = _conjured_sheet(runtime)
    picks = [
        "feature:eldritch_mind",
        {"ref": "feature:agonizing_blast", "object_ref": "spell:eldritch_blast"},
    ]
    preview, choices = core._plan(runtime, sheet, picks=picks)
    assert preview["ok"] is True, preview["errors"]
    advanced = runtime.apply_advancement(None, sheet, choices)
    canonical = advanced["ruleset_character"]
    assert canonical[FIELD] == BOOK
    view = Dnd2024SpellSelection(runtime.load_bundle(LOCALE)).prepared_view(
        canonical,
    )
    assert view["capacity"]["granted"] == 5
    assert [row["spell_ref"] for row in _tome_grants(canonical)] == (
        BOOK["cantrips"] + BOOK["rituals"]
    )
    engine = Dnd2024RestEngine(runtime.load_bundle(LOCALE))
    synced = engine.sync_resources(advanced)
    assert synced[FIELD] == BOOK
    assert [row["spell_ref"] for row in _tome_grants(synced)] == (
        BOOK["cantrips"] + BOOK["rituals"]
    )


def test_reprojection_and_a_round_trip_keep_the_book(
    runtime: Dnd2024Runtime,
) -> None:
    sheet = _conjured_sheet(runtime)
    bundle = runtime.load_bundle(LOCALE)
    reprojected = runtime._live_projection(sheet, sheet["ruleset_character"], bundle)
    assert reprojected["ruleset_character"][FIELD] == BOOK
    loaded = json.loads(json.dumps(reprojected))
    assert loaded["ruleset_character"][FIELD] == BOOK


# ---------------------------------------------------------------------------
# T13: runtime and service transport
# ---------------------------------------------------------------------------


def test_the_runtime_declares_the_book_option() -> None:
    assert "book_of_shadows" in Dnd2024Runtime.rest_option_names


@pytest.mark.parametrize("rest", ["short", "long"])
def test_complete_rest_forwards_the_book_on_both_rest_kinds(
    runtime: Dnd2024Runtime, rest: str,
) -> None:
    result = runtime.complete_rest(
        None, _sheet([TOME]), rest, book_of_shadows=deepcopy(BOOK),
    )
    assert result["character"]["ruleset_character"][FIELD] == BOOK
    assert len(_conjured_events(result)) == 1


def test_the_engine_also_reads_the_request_from_its_payload(
    engine: Dnd2024RestEngine,
) -> None:
    sheet = _sheet([TOME])
    payload = {
        **sheet,
        "ruleset_character": deepcopy(sheet["ruleset_character"]),
        "book_of_shadows": deepcopy(BOOK),
    }
    result = engine.complete_short_rest(payload)
    assert result["character"][FIELD] == BOOK
    assert len(_conjured_events(result)) == 1


@pytest.mark.parametrize("rest", ["short", "long"])
def test_a_bare_canonical_payload_keeps_its_stored_book_unrequested(
    engine: Dnd2024RestEngine, runtime: Dnd2024Runtime, rest: str,
) -> None:
    # 引擎直调也收裸 canonical；那里自己的 book_of_shadows 是状态不是请求。
    canonical = _conjured_sheet(runtime)["ruleset_character"]
    complete = (
        engine.complete_short_rest if rest == "short"
        else engine.complete_long_rest
    )
    result = complete(deepcopy(canonical))
    assert _conjured_events(result) == []
    assert result["character"][FIELD] == BOOK


def test_an_illegal_book_fails_before_the_rest_changes_anything(
    runtime: Dnd2024Runtime,
) -> None:
    sheet = _sheet([TOME])
    before = deepcopy(sheet)
    bad = {
        "cantrips": BOOK["cantrips"][:1],
        "rituals": deepcopy(BOOK["rituals"]),
    }
    with pytest.raises(ValueError, match="must contain exactly 3 spells"):
        runtime.complete_rest(None, sheet, "short", book_of_shadows=bad)
    assert sheet == before
    with pytest.raises(ValueError, match="book_of_shadows must be an object"):
        runtime.complete_rest(None, sheet, "short", book_of_shadows=["bad"])
    assert sheet == before


def test_validate_rest_options_rejects_an_illegal_book_early(
    runtime: Dnd2024Runtime,
) -> None:
    sheet = _conjured_sheet(runtime)
    _, instance = f.monk_instance(runtime, sheet)
    before = deepcopy(instance.get_character_sheet("gm"))
    with pytest.raises(ValueError, match="must contain exactly 3 spells"):
        runtime.validate_rest_options(
            instance, "gm", "long",
            {"book_of_shadows": {"cantrips": ["spell:fire_bolt"],
                                 "rituals": deepcopy(BOOK["rituals"])}},
        )
    assert instance.get_character_sheet("gm") == before


class _Registry:
    def __init__(self, runtime: Dnd2024Runtime) -> None:
        self._runtime = runtime

    def resolve(self, template: str) -> Dnd2024Runtime:
        return self._runtime


async def _never_saved(instance: object) -> None:  # pragma: no cover - must not run
    raise AssertionError("a refused rest must not persist anything")


def _live_game(sheet: dict) -> GameInstance:
    instance = GameInstance(("web", "tome", "bot"))
    instance.state = GameState.ACTIVE_ACTION
    instance.players["gm"] = {"character_name": "Hero", "character_sheet": sheet}
    return instance


def _deps(runtime: Dnd2024Runtime, instance: GameInstance, save=_never_saved):
    return LiveRulesetRestDependencies(
        get_instance=lambda key: instance,
        parse_game_key=lambda gk: instance.game_key,
        save_instance=save,
        load_rule_for_game=lambda inst: SimpleNamespace(
            rule_id="dnd2024_srd", template={},
        ),
        ruleset_registry=_Registry(runtime),
    )


def test_the_read_service_projects_the_book_options(
    runtime: Dnd2024Runtime,
) -> None:
    sheet = _sheet([TOME])
    instance = _live_game(sheet)
    result = ruleset_rest.read_options(_deps(runtime, instance), "tome", "gm")
    assert result["ok"] is True
    row = result["rest_options"]["book_of_shadows"]
    assert row["cantrip_count"] == 3 and row["ritual_count"] == 2
    assert row["current"] is None
    assert len(row["options"]["cantrips"]) == 23
    assert len(row["options"]["rituals"]) == 11
    assert instance.players["gm"]["character_sheet"] is sheet


@pytest.mark.asyncio
async def test_the_live_rest_service_forwards_and_persists_the_book(
    runtime: Dnd2024Runtime,
) -> None:
    sheet = _conjured_sheet(runtime, OTHER_BOOK)
    _, instance = f.monk_instance(runtime, sheet)
    saved: list[dict] = []

    async def save(current: GameInstance) -> None:
        saved.append(deepcopy(current.get_character_sheet("gm")))

    body = {
        "rest": "long",
        "confirm_elapsed_time": True,
        "operation_id": "tome-conjure",
        "expected_revision": instance.get_character_sheet("gm").get(
            "ruleset_revision", 0,
        ),
        "book_of_shadows": deepcopy(BOOK),
    }
    result = await ruleset_rest.resolve_live(
        _deps(runtime, instance, save), "tome", "gm", body,
    )
    assert result["ok"] is True, result
    assert _conjured_events(result)[0]["replaced"] is True
    stored = instance.get_character_sheet("gm")["ruleset_character"]
    assert stored[FIELD] == BOOK
    assert len(saved) == 1

    bad = {**body, "operation_id": "tome-bad",
           "book_of_shadows": {"cantrips": ["spell:fire_bolt"],
                               "rituals": deepcopy(BOOK["rituals"])}}
    refused = await ruleset_rest.resolve_live(
        _deps(runtime, instance, save), "tome", "gm", bad,
    )
    assert refused["ok"] is False
    assert instance.get_character_sheet("gm")["ruleset_character"][FIELD] == BOOK
    assert len(saved) == 1
