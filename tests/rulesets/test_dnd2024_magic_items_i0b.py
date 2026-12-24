"""I0-B: packaged guided SRD magic items (C-bucket declarations).

The 97 items landed here are the guided (``automation_level: guided``) entries
from the SRD 5.2.1 magic-item triage that were not already in the bundle.  The
English fallback lives in the item JSON (``guided_choice``) and both packaged
locales carry the localized name and guided note.  Items whose header prints a
class / spellcaster requirement declare it structurally so IT-11's short-rest
binding gate applies to the real data, not only to synthetic items.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.character.attunement import (
    attuned_refs,
    attunement_requirement_text,
    normalise_attunement_requirement,
)
from src.rulesets.dnd2024.items.activation import (
    SRD_SCOPE_RE,
    validate_item_declarations,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

I0B_IDS = (
    "armor_of_invulnerability", "armor_of_vulnerability_bludgeoning",
    "armor_of_vulnerability_piercing", "armor_of_vulnerability_slashing",
    "berserker_axe", "boots_of_levitation", "boots_of_the_winterlands",
    "brooch_of_shielding", "cape_of_the_mountebank", "chime_of_opening",
    "cloak_of_arachnida", "crystal_ball", "crystal_ball_of_mind_reading",
    "crystal_ball_of_telepathy", "crystal_ball_of_true_seeing", "cube_of_force",
    "cubic_gate", "dagger_of_venom", "defender", "demon_armor",
    "dragon_scale_mail_black", "dragon_scale_mail_blue",
    "dragon_scale_mail_brass", "dragon_scale_mail_bronze",
    "dragon_scale_mail_copper", "dragon_scale_mail_gold",
    "dragon_scale_mail_green", "dragon_scale_mail_red",
    "dragon_scale_mail_silver", "dragon_scale_mail_white", "dragon_slayer",
    "dwarven_plate", "elven_chain", "energy_bow", "frost_brand", "giant_slayer",
    "glamoured_studded_leather", "hammer_of_thunderbolts", "hat_of_disguise",
    "helm_of_comprehending_languages", "helm_of_teleportation", "holy_avenger",
    "luck_blade", "mace_of_smiting", "medallion_of_thoughts",
    "nine_lives_stealer", "oil_of_etherealness", "oil_of_slipperiness",
    "periapt_of_health", "plate_armor_of_etherealness",
    "potion_of_animal_friendship", "potion_of_clairvoyance",
    "potion_of_diminution", "potion_of_gaseous_form", "potion_of_growth",
    "potion_of_mind_reading", "potion_of_speed", "quarterstaff_of_the_acrobat",
    "ring_of_animal_influence", "ring_of_jumping", "ring_of_shooting_stars",
    "ring_of_telekinesis", "ring_of_three_wishes", "ring_of_water_walking",
    "robe_of_stars", "robe_of_the_archmagi", "rod_of_alertness",
    "rod_of_lordly_might", "rod_of_resurrection", "scarab_of_protection",
    "scimitar_of_speed", "sending_stones", "shield_of_the_cavalier",
    "staff_of_charming", "staff_of_fire", "staff_of_frost", "staff_of_power",
    "staff_of_striking", "staff_of_swarming_insects", "staff_of_the_woodlands",
    "staff_of_thunder_and_lightning", "stone_of_good_luck", "sun_blade",
    "talisman_of_pure_good", "talisman_of_ultimate_evil",
    "thunderous_greatclub", "trident_of_fish_command", "vorpal_sword",
    "wand_of_fear", "wand_of_fireballs", "wand_of_lightning_bolts",
    "wand_of_magic_detection", "wand_of_polymorph",
    "wand_of_the_war_mage_plus_2", "wand_of_the_war_mage_plus_3",
    "wand_of_web", "wind_fan",
)

#: Items whose printed header is "Requires Attunement by …".
ATTUNEMENT_REQUIREMENTS = {
    "holy_avenger": [{"kind": "class", "id": "paladin"}],
    "robe_of_the_archmagi": [
        {"kind": "class", "id": "sorcerer"},
        {"kind": "class", "id": "warlock"},
        {"kind": "class", "id": "wizard"},
    ],
    "staff_of_charming": [
        {"kind": "class", "id": "bard"},
        {"kind": "class", "id": "cleric"},
        {"kind": "class", "id": "druid"},
        {"kind": "class", "id": "sorcerer"},
        {"kind": "class", "id": "warlock"},
        {"kind": "class", "id": "wizard"},
    ],
    "staff_of_fire": [
        {"kind": "class", "id": "druid"},
        {"kind": "class", "id": "sorcerer"},
        {"kind": "class", "id": "warlock"},
        {"kind": "class", "id": "wizard"},
    ],
    "staff_of_frost": [
        {"kind": "class", "id": "druid"},
        {"kind": "class", "id": "sorcerer"},
        {"kind": "class", "id": "warlock"},
        {"kind": "class", "id": "wizard"},
    ],
    "staff_of_power": [
        {"kind": "class", "id": "sorcerer"},
        {"kind": "class", "id": "warlock"},
        {"kind": "class", "id": "wizard"},
    ],
    "staff_of_swarming_insects": [
        {"kind": "class", "id": "bard"},
        {"kind": "class", "id": "cleric"},
        {"kind": "class", "id": "druid"},
        {"kind": "class", "id": "sorcerer"},
        {"kind": "class", "id": "warlock"},
        {"kind": "class", "id": "wizard"},
    ],
    "staff_of_the_woodlands": [{"kind": "class", "id": "druid"}],
    "talisman_of_pure_good": [
        {"kind": "class", "id": "cleric"},
        {"kind": "class", "id": "paladin"},
    ],
    "wand_of_fireballs": [{"kind": "spellcaster"}],
    "wand_of_lightning_bolts": [{"kind": "spellcaster"}],
    "wand_of_polymorph": [{"kind": "spellcaster"}],
    "wand_of_the_war_mage_plus_2": [{"kind": "spellcaster"}],
    "wand_of_the_war_mage_plus_3": [{"kind": "spellcaster"}],
    "wand_of_web": [{"kind": "spellcaster"}],
}

#: ``source_ref`` (real book source) and ``srd_scope`` (SRD 5.2.1 page/number)
#: for every I0-B item.
_CITATIONS = {
    "armor_of_invulnerability": ("dmg-2024:treasure:armor-of-invulnerability", "srd-5.2.1:p210:magic-item:10"),
    "armor_of_vulnerability_bludgeoning": ("dmg-2024:treasure:armor-of-vulnerability:bludgeoning", "srd-5.2.1:p211:magic-item:12"),
    "armor_of_vulnerability_piercing": ("dmg-2024:treasure:armor-of-vulnerability:piercing", "srd-5.2.1:p211:magic-item:12"),
    "armor_of_vulnerability_slashing": ("dmg-2024:treasure:armor-of-vulnerability:slashing", "srd-5.2.1:p211:magic-item:12"),
    "berserker_axe": ("dmg-2024:treasure:berserker-axe", "srd-5.2.1:p213:magic-item:22"),
    "boots_of_levitation": ("dmg-2024:treasure:boots-of-levitation", "srd-5.2.1:p213:magic-item:24"),
    "boots_of_the_winterlands": ("dmg-2024:treasure:boots-of-the-winterlands", "srd-5.2.1:p214:magic-item:27"),
    "brooch_of_shielding": ("dmg-2024:treasure:brooch-of-shielding", "srd-5.2.1:p214:magic-item:32"),
    "cape_of_the_mountebank": ("dmg-2024:treasure:cape-of-the-mountebank", "srd-5.2.1:p215:magic-item:35"),
    "chime_of_opening": ("dmg-2024:treasure:chime-of-opening", "srd-5.2.1:p215:magic-item:38"),
    "cloak_of_arachnida": ("dmg-2024:treasure:cloak-of-arachnida", "srd-5.2.1:p215:magic-item:40"),
    "crystal_ball": ("dmg-2024:treasure:crystal-ball", "srd-5.2.1:p216:magic-item:47"),
    "crystal_ball_of_mind_reading": ("dmg-2024:treasure:crystal-ball-of-mind-reading", "srd-5.2.1:p216:magic-item:48"),
    "crystal_ball_of_telepathy": ("dmg-2024:treasure:crystal-ball-of-telepathy", "srd-5.2.1:p216:magic-item:49"),
    "crystal_ball_of_true_seeing": ("dmg-2024:treasure:crystal-ball-of-true-seeing", "srd-5.2.1:p216:magic-item:50"),
    "cube_of_force": ("dmg-2024:treasure:cube-of-force", "srd-5.2.1:p216:magic-item:51"),
    "cubic_gate": ("dmg-2024:treasure:cubic-gate", "srd-5.2.1:p216:magic-item:52"),
    "dagger_of_venom": ("dmg-2024:treasure:dagger-of-venom", "srd-5.2.1:p216:magic-item:53"),
    "defender": ("dmg-2024:treasure:defender", "srd-5.2.1:p218:magic-item:57"),
    "demon_armor": ("dmg-2024:treasure:demon-armor", "srd-5.2.1:p218:magic-item:58"),
    "dragon_scale_mail_black": ("dmg-2024:treasure:dragon-scale-mail:black", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_blue": ("dmg-2024:treasure:dragon-scale-mail:blue", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_brass": ("dmg-2024:treasure:dragon-scale-mail:brass", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_bronze": ("dmg-2024:treasure:dragon-scale-mail:bronze", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_copper": ("dmg-2024:treasure:dragon-scale-mail:copper", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_gold": ("dmg-2024:treasure:dragon-scale-mail:gold", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_green": ("dmg-2024:treasure:dragon-scale-mail:green", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_red": ("dmg-2024:treasure:dragon-scale-mail:red", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_silver": ("dmg-2024:treasure:dragon-scale-mail:silver", "srd-5.2.1:p218:magic-item:61"),
    "dragon_scale_mail_white": ("dmg-2024:treasure:dragon-scale-mail:white", "srd-5.2.1:p218:magic-item:61"),
    "dragon_slayer": ("dmg-2024:treasure:dragon-slayer", "srd-5.2.1:p219:magic-item:62"),
    "dwarven_plate": ("dmg-2024:treasure:dwarven-plate", "srd-5.2.1:p219:magic-item:66"),
    "elven_chain": ("dmg-2024:treasure:elven-chain", "srd-5.2.1:p220:magic-item:72"),
    "energy_bow": ("dmg-2024:treasure:energy-bow", "srd-5.2.1:p220:magic-item:73"),
    "frost_brand": ("dmg-2024:treasure:frost-brand", "srd-5.2.1:p223:magic-item:82"),
    "giant_slayer": ("dmg-2024:treasure:giant-slayer", "srd-5.2.1:p223:magic-item:86"),
    "glamoured_studded_leather": ("dmg-2024:treasure:glamoured-studded-leather", "srd-5.2.1:p223:magic-item:87"),
    "hammer_of_thunderbolts": ("dmg-2024:treasure:hammer-of-thunderbolts", "srd-5.2.1:p224:magic-item:92"),
    "hat_of_disguise": ("dmg-2024:treasure:hat-of-disguise", "srd-5.2.1:p224:magic-item:94"),
    "helm_of_comprehending_languages": ("dmg-2024:treasure:helm-of-comprehending-languages", "srd-5.2.1:p226:magic-item:98"),
    "helm_of_teleportation": ("dmg-2024:treasure:helm-of-teleportation", "srd-5.2.1:p226:magic-item:100"),
    "holy_avenger": ("dmg-2024:treasure:holy-avenger", "srd-5.2.1:p226:magic-item:101"),
    "luck_blade": ("dmg-2024:treasure:luck-blade", "srd-5.2.1:p229:magic-item:113"),
    "mace_of_smiting": ("dmg-2024:treasure:mace-of-smiting", "srd-5.2.1:p229:magic-item:115"),
    "medallion_of_thoughts": ("dmg-2024:treasure:medallion-of-thoughts", "srd-5.2.1:p230:magic-item:123"),
    "nine_lives_stealer": ("dmg-2024:treasure:nine-lives-stealer", "srd-5.2.1:p233:magic-item:130"),
    "oil_of_etherealness": ("dmg-2024:treasure:oil-of-etherealness", "srd-5.2.1:p233:magic-item:132"),
    "oil_of_slipperiness": ("dmg-2024:treasure:oil-of-slipperiness", "srd-5.2.1:p233:magic-item:134"),
    "periapt_of_health": ("dmg-2024:treasure:periapt-of-health", "srd-5.2.1:p234:magic-item:136"),
    "plate_armor_of_etherealness": ("dmg-2024:treasure:plate-armor-of-etherealness", "srd-5.2.1:p234:magic-item:142"),
    "potion_of_animal_friendship": ("dmg-2024:treasure:potion-of-animal-friendship", "srd-5.2.1:p235:magic-item:144"),
    "potion_of_clairvoyance": ("dmg-2024:treasure:potion-of-clairvoyance", "srd-5.2.1:p235:magic-item:145"),
    "potion_of_diminution": ("dmg-2024:treasure:potion-of-diminution", "srd-5.2.1:p235:magic-item:147"),
    "potion_of_gaseous_form": ("dmg-2024:treasure:potion-of-gaseous-form", "srd-5.2.1:p235:magic-item:149"),
    "potion_of_growth": ("dmg-2024:treasure:potion-of-growth", "srd-5.2.1:p235:magic-item:151"),
    "potion_of_mind_reading": ("dmg-2024:treasure:potion-of-mind-reading", "srd-5.2.1:p236:magic-item:157"),
    "potion_of_speed": ("dmg-2024:treasure:potion-of-speed", "srd-5.2.1:p236:magic-item:160"),
    "quarterstaff_of_the_acrobat": ("dmg-2024:treasure:quarterstaff-of-the-acrobat", "srd-5.2.1:p237:magic-item:163"),
    "ring_of_animal_influence": ("dmg-2024:treasure:ring-of-animal-influence", "srd-5.2.1:p237:magic-item:164"),
    "ring_of_jumping": ("dmg-2024:treasure:ring-of-jumping", "srd-5.2.1:p238:magic-item:171"),
    "ring_of_shooting_stars": ("dmg-2024:treasure:ring-of-shooting-stars", "srd-5.2.1:p238:magic-item:176"),
    "ring_of_telekinesis": ("dmg-2024:treasure:ring-of-telekinesis", "srd-5.2.1:p239:magic-item:180"),
    "ring_of_three_wishes": ("dmg-2024:treasure:ring-of-three-wishes", "srd-5.2.1:p239:magic-item:182"),
    "ring_of_water_walking": ("dmg-2024:treasure:ring-of-water-walking", "srd-5.2.1:p239:magic-item:184"),
    "robe_of_stars": ("dmg-2024:treasure:robe-of-stars", "srd-5.2.1:p240:magic-item:188"),
    "robe_of_the_archmagi": ("dmg-2024:treasure:robe-of-the-archmagi", "srd-5.2.1:p240:magic-item:189"),
    "rod_of_alertness": ("dmg-2024:treasure:rod-of-alertness", "srd-5.2.1:p241:magic-item:192"),
    "rod_of_lordly_might": ("dmg-2024:treasure:rod-of-lordly-might", "srd-5.2.1:p241:magic-item:193"),
    "rod_of_resurrection": ("dmg-2024:treasure:rod-of-resurrection", "srd-5.2.1:p242:magic-item:194"),
    "scarab_of_protection": ("dmg-2024:treasure:scarab-of-protection", "srd-5.2.1:p243:magic-item:199"),
    "scimitar_of_speed": ("dmg-2024:treasure:scimitar-of-speed", "srd-5.2.1:p243:magic-item:200"),
    "sending_stones": ("dmg-2024:treasure:sending-stones", "srd-5.2.1:p243:magic-item:201"),
    "shield_of_the_cavalier": ("dmg-2024:treasure:shield-of-the-cavalier", "srd-5.2.1:p243:magic-item:205"),
    "staff_of_charming": ("dmg-2024:treasure:staff-of-charming", "srd-5.2.1:p245:magic-item:211"),
    "staff_of_fire": ("dmg-2024:treasure:staff-of-fire", "srd-5.2.1:p245:magic-item:212"),
    "staff_of_frost": ("dmg-2024:treasure:staff-of-frost", "srd-5.2.1:p245:magic-item:213"),
    "staff_of_power": ("dmg-2024:treasure:staff-of-power", "srd-5.2.1:p245:magic-item:215"),
    "staff_of_striking": ("dmg-2024:treasure:staff-of-striking", "srd-5.2.1:p246:magic-item:216"),
    "staff_of_swarming_insects": ("dmg-2024:treasure:staff-of-swarming-insects", "srd-5.2.1:p246:magic-item:217"),
    "staff_of_the_woodlands": ("dmg-2024:treasure:staff-of-the-woodlands", "srd-5.2.1:p247:magic-item:220"),
    "staff_of_thunder_and_lightning": ("dmg-2024:treasure:staff-of-thunder-and-lightning", "srd-5.2.1:p247:magic-item:221"),
    "stone_of_good_luck": ("dmg-2024:treasure:stone-of-good-luck", "srd-5.2.1:p248:magic-item:224"),
    "sun_blade": ("dmg-2024:treasure:sun-blade", "srd-5.2.1:p248:magic-item:225"),
    "talisman_of_pure_good": ("dmg-2024:treasure:talisman-of-pure-good", "srd-5.2.1:p248:magic-item:229"),
    "talisman_of_ultimate_evil": ("dmg-2024:treasure:talisman-of-ultimate-evil", "srd-5.2.1:p249:magic-item:231"),
    "thunderous_greatclub": ("dmg-2024:treasure:thunderous-greatclub", "srd-5.2.1:p249:magic-item:232"),
    "trident_of_fish_command": ("dmg-2024:treasure:trident-of-fish-command", "srd-5.2.1:p250:magic-item:236"),
    "vorpal_sword": ("dmg-2024:treasure:vorpal-sword", "srd-5.2.1:p250:magic-item:239"),
    "wand_of_fear": ("dmg-2024:treasure:wand-of-fear", "srd-5.2.1:p250:magic-item:242"),
    "wand_of_fireballs": ("dmg-2024:treasure:wand-of-fireballs", "srd-5.2.1:p250:magic-item:243"),
    "wand_of_lightning_bolts": ("dmg-2024:treasure:wand-of-lightning-bolts", "srd-5.2.1:p251:magic-item:244"),
    "wand_of_magic_detection": ("dmg-2024:treasure:wand-of-magic-detection", "srd-5.2.1:p251:magic-item:245"),
    "wand_of_polymorph": ("dmg-2024:treasure:wand-of-polymorph", "srd-5.2.1:p251:magic-item:248"),
    "wand_of_the_war_mage_plus_2": ("dmg-2024:treasure:wand-of-the-war-mage-plus-2", "srd-5.2.1:p251:magic-item:250"),
    "wand_of_the_war_mage_plus_3": ("dmg-2024:treasure:wand-of-the-war-mage-plus-3", "srd-5.2.1:p251:magic-item:250"),
    "wand_of_web": ("dmg-2024:treasure:wand-of-web", "srd-5.2.1:p251:magic-item:251"),
    "wind_fan": ("dmg-2024:treasure:wind-fan", "srd-5.2.1:p253:magic-item:256"),
}

_SHEETS: dict[tuple[int, str], dict] = {}


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _sheet(runtime: Dnd2024Runtime, preset_id: str) -> dict:
    key = (id(runtime), preset_id)
    if key not in _SHEETS:
        choices = runtime.builder_choices(None, {"locale": "en"})
        preset = next(
            row for row in choices["quick_presets"] if row["id"] == preset_id
        )
        draft = {**preset["draft"], "locale": "en", "name": "Arden"}
        _SHEETS[key] = runtime.finalize_character(None, draft)
    return deepcopy(_SHEETS[key])


def _hold(sheet: dict, item_ref: str) -> str:
    sheet.setdefault("inventory", []).append({
        "name": item_ref, "item_ref": item_ref, "type": "gear", "qty": 1,
    })
    return item_ref


def _short_rest(runtime: Dnd2024Runtime, sheet: dict, request: dict) -> dict:
    return runtime.complete_rest(None, sheet, "short", {}, attunement=request)


def _attunement_events(result: dict) -> list[dict]:
    return [
        event for event in result["events"]
        if event["type"] in {"attune_item", "unattune_item", "attunement_rejected"}
    ]


# --------------------------------------------------------------------------
# Packaged data + localization
# --------------------------------------------------------------------------

def test_every_i0b_item_is_packaged_guided_and_localized(runtime) -> None:
    assert len(I0B_IDS) == 97
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    validate_item_declarations(en)
    validate_item_declarations(zh)
    guided = [
        item["id"] for item in en.list("item")
        if item.get("automation_level") == "guided"
    ]
    # 4 golden items + the 97 landed here + ring_of_free_action (IT-17)
    assert len(guided) == 102
    assert set(I0B_IDS) <= set(guided)
    for item_id in I0B_IDS:
        item = en.get("item", item_id)
        zh_item = zh.get("item", item_id)
        assert item["automation_level"] == "guided", item_id
        assert item["guided_choice"].startswith("player: "), item_id
        assert str(item["source_ref"]).startswith("dmg-2024:treasure:"), item_id
        assert SRD_SCOPE_RE.fullmatch(str(item["srd_scope"])), item_id
        assert item["name"] and zh_item["name"], item_id
        assert zh_item["name"] != item["name"], item_id
        assert zh_item["guided_choice"].startswith("玩家："), item_id
        assert zh_item["guided_choice"] != item["guided_choice"], item_id


def test_every_i0b_item_cites_its_book_source_and_srd_page(runtime) -> None:
    assert set(_CITATIONS) == set(I0B_IDS)
    bundle = runtime.load_bundle("en")
    for item_id, (source_ref, srd_scope) in _CITATIONS.items():
        item = bundle.get("item", item_id)
        assert item["source_ref"] == source_ref, item_id
        assert item["srd_scope"] == srd_scope, item_id
        assert SRD_SCOPE_RE.fullmatch(srd_scope), item_id


# --------------------------------------------------------------------------
# Attunement requirements on the real items
# --------------------------------------------------------------------------

def test_attunement_requirements_match_the_printed_headers(runtime) -> None:
    bundle = runtime.load_bundle("en")
    declared = {}
    for item_id in I0B_IDS:
        item = bundle.get("item", item_id)
        requirement = normalise_attunement_requirement(item)
        if requirement is not None:
            assert item["requires_attunement"] is True, item_id
            declared[item_id] = requirement["any_of"]
    assert declared == ATTUNEMENT_REQUIREMENTS


def test_requirement_text_localizes_real_items(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    cases = {
        "holy_avenger": (
            "Requires attunement by a Paladin",
            "需由圣武士同调",
        ),
        "talisman_of_pure_good": (
            "Requires attunement by a Cleric or a Paladin",
            "需由牧师或圣武士同调",
        ),
        "robe_of_the_archmagi": (
            "Requires attunement by a Sorcerer, a Warlock, or a Wizard",
            "需由术士、魔契师或法师同调",
        ),
        "wand_of_fireballs": (
            "Requires attunement by a spellcaster",
            "需由施法者同调",
        ),
    }
    for item_id, (en_text, zh_text) in cases.items():
        assert attunement_requirement_text(
            en, normalise_attunement_requirement(en.get("item", item_id)),
        ) == en_text, item_id
        assert attunement_requirement_text(
            zh, normalise_attunement_requirement(zh.get("item", item_id)),
        ) == zh_text, item_id


def test_real_guided_items_gate_short_rest_binding(runtime) -> None:
    fighter = _sheet(runtime, "stalwart_guardian")
    _hold(fighter, "item:robe_of_the_archmagi")
    rejected = _short_rest(runtime, fighter, {"attune": "item:robe_of_the_archmagi"})
    events = _attunement_events(rejected)
    assert [event["type"] for event in events] == ["attunement_rejected"]
    assert "item:robe_of_the_archmagi requires attunement by" in events[0]["reason"]
    assert "a wizard class" in events[0]["reason"]
    assert attuned_refs(rejected["character"]["ruleset_character"]) == frozenset()

    fighter_holy = _sheet(runtime, "stalwart_guardian")
    _hold(fighter_holy, "item:holy_avenger")
    rejected_holy = _short_rest(runtime, fighter_holy, {"attune": "item:holy_avenger"})
    holy_events = _attunement_events(rejected_holy)
    assert [event["type"] for event in holy_events] == ["attunement_rejected"]
    assert "a paladin class" in holy_events[0]["reason"]

    wizard = _sheet(runtime, "curious_arcanist")
    _hold(wizard, "item:robe_of_the_archmagi")
    accepted = _short_rest(runtime, wizard, {"attune": "item:robe_of_the_archmagi"})
    assert [event["type"] for event in _attunement_events(accepted)] == ["attune_item"]
    assert attuned_refs(accepted["character"]["ruleset_character"]) == frozenset({
        "item:robe_of_the_archmagi",
    })


def test_real_spellcaster_wand_rejects_a_rogue_and_accepts_a_wizard(runtime) -> None:
    rogue = _sheet(runtime, "lucky_scout")
    _hold(rogue, "item:wand_of_fireballs")
    rejected = _short_rest(runtime, rogue, {"attune": "item:wand_of_fireballs"})
    events = _attunement_events(rejected)
    assert [event["type"] for event in events] == ["attunement_rejected"]
    assert "a spellcaster" in events[0]["reason"]

    wizard = _sheet(runtime, "curious_arcanist")
    _hold(wizard, "item:wand_of_fireballs")
    accepted = _short_rest(runtime, wizard, {"attune": "item:wand_of_fireballs"})
    assert [event["type"] for event in _attunement_events(accepted)] == ["attune_item"]
