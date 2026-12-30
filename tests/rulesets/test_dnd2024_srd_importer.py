"""The SRD beast importer: the four places where prose turns into numbers.

Every case here is a defect the review found in the generated catalog, pinned
so the next regeneration cannot bring it back.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/rulesets/import_srd_beasts.py"


def _importer():
    spec = importlib.util.spec_from_file_location("import_srd_beasts_under_test", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


IMP = _importer()


def test_a_flat_primary_damage_is_not_replaced_by_the_second_part() -> None:
    """"1 Piercing damage plus 3 (1d6) Poison damage" is 1, not 1d6."""

    action = {
        "name": "Sting",
        "desc": "Melee Attack Roll: +2, reach 5 ft. 1 Piercing damage plus "
                "3 (1d6) Poison damage.",
        "attacks": [],
    }

    profile = IMP.parse_prose_attack(action, 0)

    assert profile is not None
    assert profile["damage"] == [
        {"dice": "1", "type": "piercing"},
        {"dice": "1d6", "type": "poison"},
    ]


def test_a_ranged_prose_line_keeps_its_long_range() -> None:
    action = {
        "name": "Enchanting Bow",
        "desc": "Ranged Attack Roll: +6, range 40/160 ft. 1 Piercing damage.",
        "attacks": [],
    }

    profile = IMP.parse_prose_attack(action, 0)

    assert profile is not None
    assert (profile["range"], profile["long_range"]) == (40, 160)


def test_a_thrown_weapon_keeps_its_reach_next_to_its_ranged_form() -> None:
    """S0-MM8j：以前是"远程档盖掉触及"，于是这只怪贴身时也算远程。"""

    action = {
        "name": "Light Hammer",
        "desc": "Melee or Ranged Attack Roll: +4, reach 10 ft. or range 20/60 ft. "
                "9 (3d4 + 2) Bludgeoning damage.",
        "attacks": [],
    }

    profile = IMP.parse_prose_attack(action, 0)

    assert profile is not None
    assert (profile["range"], profile["long_range"]) == (10, 60)
    assert profile["ranged"] == {"range": 20, "long_range": 60}


def test_a_conditional_second_part_is_not_imported() -> None:
    desc = ("Melee Attack Roll: +4, reach 5 ft. 5 (1d6 + 2) Slashing damage, plus "
            "2 (1d4) Slashing damage if the attack roll had Advantage.")

    assert IMP.second_damage_part(desc) is None


def test_usage_limits_come_from_the_structured_field() -> None:
    action = {
        "name": "Fire Breath",
        "desc": "Dexterity Saving Throw: DC 11. Failure: 14 (4d6) Fire damage. "
                "Success: Half damage.",
        "usage_limits": {"type": "RECHARGE_ON_ROLL", "param": 5},
    }

    parsed = IMP.parse_save_action(action)

    assert parsed is not None
    assert parsed["usage_limits"] == {"recharge": {"from": 5, "to": 6}}


def test_a_per_day_action_reads_its_count() -> None:
    action = {
        "name": "Legendary Thing",
        "desc": "Dexterity Saving Throw: DC 13. Failure: 9 (2d8) Fire damage.",
        "usage_limits": {"type": "PER_DAY", "param": 3},
    }

    parsed = IMP.parse_save_action(action)

    assert parsed is not None
    assert parsed["usage_limits"] == {"per_day": 3}


# ---------------------------------------------------------------------------
# 缺口账本：`unmapped` 必须与真实映射同构
# ---------------------------------------------------------------------------

def _record(**overrides) -> dict:
    record = {
        "key": "probe", "name": "Probe", "challenge_rating": 2,
        "actions": [], "traits": [],
    }
    record.update(overrides)
    return record


def test_a_bonus_action_of_an_unmapped_shape_is_a_gap_with_a_reason() -> None:
    """能解析成存档动作的附赠动作已经落地（S0-MM9A）；其余形状要写明是哪一类，
    账本才看得出下一片该做哪件事。"""

    record = _record(actions=[{
        "name": "Ignited Illumination", "action_type": "BONUS_ACTION",
        "desc": "The magmin sets itself ablaze or extinguishes its flames. While "
                "ablaze, the magmin sheds Bright Light in a 10-foot radius and Dim "
                "Light for an additional 10 feet.",
    }])

    assert IMP.unmapped(record) == ["Ignited Illumination (Bonus Action: other)"]


def test_a_recharge_attack_keeps_its_limit_on_the_attack_profile() -> None:
    """GAP-104：攻击检定动作的 Recharge 不再丢——限次落到攻击档案上。"""

    record = _record(actions=[{
        "name": "Rock", "action_type": "ACTION",
        "desc": "Ranged Attack Roll: +9, range 25/50 ft. Hit: 13 (2d6 + 6) Bludgeoning damage.",
        "usage_limits": {"type": "RECHARGE_ON_ROLL", "param": 6},
    }])

    assert IMP.unmapped(record) == []
    attack = IMP.map_attacks(record["actions"])[0]
    assert attack["usage_limits"] == {"recharge": {"from": 6, "to": 6}}


def test_a_plain_attack_is_not_a_gap() -> None:
    record = _record(actions=[{
        "name": "Claw", "action_type": "ACTION",
        "desc": "Melee Attack Roll: +5, reach 5 ft. Hit: 7 (1d8 + 3) Slashing damage.",
    }])

    assert IMP.unmapped(record) == []


def test_an_unparsable_multiattack_is_a_gap() -> None:
    """"... in any combination" 没有表达力：整条不解析，算缺口。"""

    record = _record(actions=[
        {"name": "Bite", "action_type": "ACTION",
         "desc": "Melee Attack Roll: +5, reach 5 ft. Hit: 7 (1d8 + 3) Piercing damage."},
        {"name": "Multiattack", "action_type": "ACTION",
         "desc": "The probe makes two Bite attacks in any combination."},
    ])

    assert "Multiattack" in IMP.unmapped(record)


def test_s0mm7_lets_a_clean_bite_pair_through_at_cr5() -> None:
    """CR 5 的纯 repeat：两只同一攻击，形状 S0-MM5 早就会展开。"""

    record = _record(
        challenge_rating=5,
        actions=[
            {"name": "Bite", "action_type": "ACTION",
             "desc": "Melee Attack Roll: +9, reach 5 ft. Hit: 22 (3d10 + 6) Piercing damage."},
            {"name": "Multiattack", "action_type": "ACTION",
             "desc": "The probe makes two Bite attacks."},
        ],
    )

    assert IMP.unmapped(record) == []
    entry = IMP.map_record(record)
    assert entry["cr"] == "5"
    assert entry["actions"][0]["repeat"] == {"attack_id": "bite-0", "count": 2}


def test_s0mm7_keeps_a_cr5_caster_out_of_the_catalog() -> None:
    """施法动作还没有消费者：整条记缺口，这个 CR 档就整只不进库。"""

    record = _record(
        challenge_rating=5,
        actions=[
            {"name": "Claw", "action_type": "ACTION",
             "desc": "Melee Attack Roll: +5, reach 5 ft. Hit: 7 (1d8 + 3) Slashing damage."},
            {"name": "Spellcasting", "action_type": "ACTION",
             "desc": "The probe casts one of the following spells, requiring no "
                     "material components and using Intelligence as the spellcasting "
                     "ability (spell save DC 14): At will: mage hand, prestidigitation."},
        ],
    )

    assert IMP.unmapped(record) == ["Spellcasting"]


# ---------------------------------------------------------------------------
# S0-MM7：缺口判定改成"读回已落地的 profile"，这一组钉住它挡下的四类误判。
# ---------------------------------------------------------------------------

def test_a_disease_paragraph_does_not_pass_for_the_riders_duration() -> None:
    """Otyugh 的 Bite：`Poisoned` 后面没有期限，紧跟着的是一次长休豁免。

    GAP-105：没有期限词的条件现在明确成 ``until_removed``；长休疾病段仍然
    不是期限，也不能被这条 rider 吞掉（它另记一条 disease effect 缺口）。
    """

    desc = (
        "Melee Attack Roll: +6, reach 5 ft. 12 (2d8 + 3) Piercing damage, and the "
        "target has the Poisoned condition. Whenever the Poisoned target finishes a "
        "Long Rest, it is subjected to the following effect. Constitution Saving "
        "Throw: DC 15. Failure: The target's Hit Point maximum decreases by 5."
    )

    riders = IMP.parse_riders(desc)

    assert riders == [
        {"kind": "condition", "condition": "poisoned", "duration": "until_removed"},
    ]


def test_a_knockdown_with_no_deadline_ends_by_standing_up() -> None:
    """S0-MM8a：``prone`` 没写期限不是缺口，规则只给它一种结束方式——站起来。

    SRD 里 30 条攻击都写成 "it has the Prone condition."，那不是漏写，而是
    "直到站起来"。写成 ``until_stand`` 之后这条攻击就不再是缺口。
    """

    record = _record(actions=[
        {"name": "Tree Club", "action_type": "ACTION",
         "desc": "Melee Attack Roll: +8, reach 10 ft. 18 (3d8 + 5) Bludgeoning damage. "
                 "If the target is a Large or smaller creature, it has the Prone condition."},
    ])

    assert IMP.unmapped(record) == []
    attack = IMP.map_attacks(record["actions"])[0]
    assert attack["riders"] == [
        {"kind": "prone", "max_target_size": "large", "duration": "until_stand"},
    ]


def test_a_non_prone_condition_with_no_stated_duration_is_until_removed() -> None:
    """GAP-105：没有期限词的非倒地条件不是缺口，而是"直到被移除"。"""

    record = _record(actions=[
        {"name": "Tentacle Slam", "action_type": "ACTION",
         "desc": "Constitution Saving Throw: DC 14. Failure: 16 (3d8 + 3) Bludgeoning "
                 "damage, and the target has the Stunned condition."},
    ])

    assert IMP.unmapped(record) == []
    action = IMP.map_actions(record["actions"], [])[0]
    assert action["on_fail"][1] == {
        "condition": "stunned", "duration": "until_removed",
    }


def test_a_pronoun_subject_gated_prone_is_mapped() -> None:
    """GAP-105：``..., the target has the Prone condition.`` 与 ``it has`` 同义。"""

    record = _record(actions=[
        {"name": "Gore", "action_type": "ACTION",
         "desc": "Melee Attack Roll: +8, reach 5 ft. 15 (2d8 + 6) Piercing damage. "
                 "If the target is a Huge or smaller creature and the elephant moved "
                 "20+ feet straight toward it immediately before the hit, the target "
                 "has the Prone condition."},
    ])

    assert IMP.unmapped(record) == []
    attack = IMP.map_attacks(record["actions"])[0]
    assert attack["riders"] == [
        {
            "kind": "prone", "max_target_size": "huge", "duration": "until_stand",
            "requires_move": {"kind": "straight_toward", "min_feet": 20},
        },
    ]


def test_an_untimed_plain_condition_becomes_until_removed() -> None:
    record = _record(actions=[
        {"name": "Bite", "action_type": "ACTION",
         "desc": "Melee Attack Roll: +5, reach 5 ft. 4 (1d4 + 2) Piercing damage, "
                 "and the target has the Poisoned condition."},
    ])

    assert IMP.unmapped(record) == []
    attack = IMP.map_attacks(record["actions"])[0]
    assert attack["riders"] == [
        {"kind": "condition", "condition": "poisoned", "duration": "until_removed"},
    ]


def test_a_while_grappled_clause_becomes_a_linked_restrained_rider() -> None:
    """Crocodile: Grappled 的 rider 还要带出直到擒抱结束的 Restrained。"""

    action = {
        "name": "Bite", "action_type": "ACTION", "attacks": [],
        "desc": "Melee Attack Roll: +4, reach 5 ft. 6 (1d8 + 2) Piercing damage. "
                "If the target is a Medium or smaller creature, it has the Grappled "
                "condition (escape DC 12). While Grappled, the target has the "
                "Restrained condition.",
    }

    profile = IMP.parse_prose_attack(action, 0)

    assert profile is not None
    assert profile["riders"] == [
        {"kind": "grapple", "escape_dc": 12, "max_target_size": "medium"},
        {
            "kind": "condition", "condition": "restrained",
            "duration": "until_grapple_ends", "max_target_size": "medium",
        },
    ]


def test_a_save_action_can_carry_damage_and_two_linked_conditions() -> None:
    """Couatl 的 Constrict：伤害 + Grappled + Restrained 三行结果。"""

    action = {
        "name": "Constrict", "action_type": "ACTION",
        "desc": "Strength Saving Throw: DC 15, one Medium or smaller creature the "
                "couatl can see within 5 feet. Failure: 8 (1d6 + 5) Bludgeoning "
                "damage. The target has the Grappled condition (escape DC 13), and "
                "it has the Restrained condition until the grapple ends.",
    }

    parsed = IMP.parse_save_action(action)

    assert parsed is not None
    assert parsed["on_fail"] == [
        {"damage": [{"dice": "1d6+5", "type": "bludgeoning"}]},
        {"condition": "grappled", "escape_dc": 13},
        {"condition": "restrained", "duration": "until_grapple_ends"},
    ]
    assert IMP.unmapped(_record(actions=[action])) == []


def test_an_unmodelled_tail_after_the_grapple_keeps_its_gap() -> None:
    """做成一半比不做更糟：Restrained 后面还有 "can't be targeted by Tail"
    或 "can't teleport" 时，整条依附从句不落地，账本照样记缺口。"""

    giant_crocodile = (
        "Melee Attack Roll: +8, reach 5 ft. 21 (3d10 + 5) Piercing damage. "
        "If the target is a Large or smaller creature, it has the Grappled "
        "condition (escape DC 15). While Grappled, the target has the Restrained "
        "condition and can't be targeted by the crocodile's Tail."
    )
    tarrasque = (
        "Melee Attack Roll: +19, reach 15 ft. 36 (4d12 + 10) Piercing damage, "
        "and the target has the Grappled condition (escape DC 20). Until the "
        "grapple ends, the target has the Restrained condition and can't teleport."
    )

    for desc in (giant_crocodile, tarrasque):
        assert IMP.parse_riders(desc) == [
            {"kind": "grapple", "escape_dc": 15 if "Tail" in desc else 20,
             **({"max_target_size": "large"} if "Tail" in desc else {})},
        ]
        action = {
            "name": "Bite", "action_type": "ACTION", "attacks": [],
            "desc": desc,
        }
        assert IMP.unmapped(_record(actions=[action])) == ["Bite (rider)"]


def test_a_while_poisoned_modifier_is_not_counted_as_mapped() -> None:
    """Bone Devil 的 "While Poisoned, the target can't regain Hit Points." 还
    没有消费者：Poisoned 本身已落地，也不能因此把整条 rider 算成已兑现。"""

    action = {
        "name": "Infernal Sting", "action_type": "ACTION", "attacks": [],
        "desc": "Melee Attack Roll: +8, reach 10 ft. 15 (2d10 + 4) Piercing damage "
                "plus 18 (4d8) Poison damage, and the target has the Poisoned "
                "condition until the start of the devil's next turn. While Poisoned, "
                "the target can't regain Hit Points.",
    }

    assert IMP.parse_riders(action["desc"]) == [
        {
            "kind": "condition", "condition": "poisoned",
            "duration": "attacker_next_turn_start",
        },
    ]
    assert IMP.unmapped(_record(actions=[action])) == ["Infernal Sting (rider)"]


def test_a_stated_duration_still_counts_as_mapped() -> None:
    record = _record(actions=[
        {"name": "Trash Lob", "action_type": "ACTION",
         "desc": "Ranged Attack Roll: +8, range 60/240 ft. 16 (2d10 + 5) Bludgeoning "
                 "damage, and the target has the Poisoned condition until the end of "
                 "its next turn."},
    ])

    assert IMP.unmapped(record) == []


def test_a_save_action_that_also_stuns_is_no_longer_a_gap() -> None:
    """S0-MM7 抓到的那个洞，S0-MM8a 补上了：条件现在真的进结果行。

    判定仍然独立于产物——`unmapped` 读的是落地的行，不是"再解析一遍"，所以
    这里能同时断言"没有缺口"和"行里确实有 Stunned"。
    """

    action = {
        "name": "Tentacle Slam", "action_type": "ACTION",
        "desc": "Constitution Saving Throw: DC 14. Failure: 16 (3d8 + 3) Bludgeoning "
                "damage, and the target has the Stunned condition until the start of "
                "the otyugh's next turn. Success: Half damage only.",
    }
    record = _record(actions=[action])

    assert IMP.unmapped(record) == []
    mapped = IMP.map_actions(record["actions"], [])
    assert mapped[0]["on_fail"][1] == {
        "condition": "stunned", "duration": "attacker_next_turn_start",
    }


def test_a_conditional_disease_clause_is_not_the_saves_rider() -> None:
    """Otyugh 的 Bite：疾病段在 "Whenever ..." 之后，不该被算到攻击骑乘项上。"""

    action = {
        "name": "Bite", "action_type": "ACTION",
        "desc": "Melee Attack Roll: +6, reach 5 ft. 12 (2d8 + 3) Piercing damage, and "
                "the target has the Poisoned condition. Whenever the Poisoned target "
                "finishes a Long Rest, it is subjected to the following effect. "
                "Constitution Saving Throw: DC 15. Failure: The target's Hit Point "
                "maximum decreases by 5.",
    }

    assert IMP.unmapped(_record(actions=[action])) == [
        "Bite (disease effect)",
    ]


def test_a_legacy_parry_still_maps() -> None:
    """S0-MM6 收的 Parry 是"只加固定值"的那一句。"""

    record = _record(actions=[{
        "name": "Parry", "action_type": "REACTION",
        "desc": "The knight adds 2 to its AC against one melee attack that would hit it.",
    }])

    assert IMP.unmapped(record) == []


def test_legendary_resistance_reads_base_and_lair_uses() -> None:
    """"3/Day, or 4/Day in Lair"：基础次数与巢穴次数都是印刷事实。"""

    record = _record(traits=[{
        "name": "Legendary Resistance", "desc": "Legendary Resistance (3/Day, or 4/Day in Lair).",
    }])

    assert IMP.unmapped(record) == []
    traits = IMP.map_traits(record["traits"])
    assert traits == [{
        "id": "legendary_resistance",
        "name": "Legendary Resistance",
        "text": "Legendary Resistance (3/Day, or 4/Day in Lair).",
        "params": {"per_day": 3, "lair_per_day": 4},
    }]


def test_printed_legendary_resistance_name_with_uses_is_mapped() -> None:
    """真实 feed 把次数写在名字里：``Legendary Resistance (3/Day)``。"""

    record = _record(traits=[{
        "name": "Legendary Resistance (4/Day, or 5/Day in Lair)",
        "desc": "If the creature fails a saving throw, it can choose to succeed instead.",
    }])

    assert IMP.unmapped(record) == []
    mapped = IMP.map_traits(record["traits"])
    assert mapped[0]["params"] == {"per_day": 4, "lair_per_day": 5}


def test_named_spellcasting_copies_numbers_from_the_primary_action() -> None:
    primary = {
        "name": "Spellcasting", "action_type": "ACTION",
        "desc": "The priest casts one of the following spells, using Wisdom as the "
                "spellcasting ability (spell save DC 13, +5 to hit with spell attacks).\n"
                "- **At Will:** Light\n- **1/Day Each:** Bless",
    }
    action = {
        "name": "Divine Aid", "action_type": "BONUS_ACTION",
        "desc": "The priest casts Bless, Dispel Magic, Healing Word, or Lesser "
                "Restoration, requiring no spell components and using the same "
                "spellcasting ability as Spellcasting.",
        "usage_limits": {"type": "PER_DAY", "param": 3},
    }
    record = _record(actions=[primary, action])

    assert IMP.unmapped(record) == []
    parsed = IMP.parse_named_spellcasting_action(action, IMP.parse_spellcasting_action(primary))
    assert parsed == {
        "id": "divine-aid", "kind": "spellcasting", "cost": "bonus_action",
        "ability": "wis", "save_dc": 13, "attack_bonus": 5,
        "requires_components": False, "usage_limits": {"per_day": 3},
        "spells": [
            {"spell": "bless"}, {"spell": "dispel_magic"},
            {"spell": "healing_word"}, {"spell": "lesser_restoration"},
        ],
    }


def test_named_spellcasting_reads_inline_dc_self_target_and_level_version() -> None:
    invisibility = {
        "name": "Invisibility", "action_type": "ACTION",
        "desc": "The imp casts Invisibility on itself, requiring no spell components "
                "and using Charisma as the spellcasting ability.",
    }
    parsed = IMP.parse_named_spellcasting_action(invisibility, None)
    assert parsed is not None
    assert parsed["cost"] == "action"
    assert parsed["ability"] == "cha"
    assert "save_dc" not in parsed
    assert parsed["spells"] == [{"spell": "invisibility", "target_scope": "self"}]

    solar = {
        "name": "Divine Aid", "action_type": "BONUS_ACTION",
        "desc": "The solar casts Cure Wounds (level 2 version), Lesser Restoration, "
                "or Remove Curse, using the same spellcasting ability as Spellcasting.",
    }
    primary = {
        "name": "Spellcasting", "action_type": "ACTION",
        "desc": "The solar casts one of the following spells, using Charisma as the "
                "spellcasting ability (spell save DC 22).\n- **At Will:** Light",
    }
    copied = IMP.parse_named_spellcasting_action(solar, IMP.parse_spellcasting_action(primary))
    assert copied is not None
    assert copied["spells"][0] == {"spell": "cure_wounds", "slot_level": 2}
    assert copied["save_dc"] == 22


def test_named_spellcasting_fails_closed_without_primary_or_unknown_spell() -> None:
    no_primary = {
        "name": "Divine Aid", "action_type": "BONUS_ACTION",
        "desc": "The priest casts Bless, using the same spellcasting ability as Spellcasting.",
    }
    assert IMP.parse_named_spellcasting_action(no_primary, None) is None

    unknown = {
        "name": "Mystery Cast", "action_type": "ACTION",
        "desc": "The creature casts Not A Real Spell, using Charisma as the "
                "spellcasting ability.",
    }
    assert IMP.parse_named_spellcasting_action(unknown, None) is None
    assert IMP.unmapped(_record(actions=[unknown])) == ["Mystery Cast"]


def test_named_spellcasting_keeps_recharge_and_bonus_action_cost() -> None:
    action = {
        "name": "Slow", "action_type": "BONUS_ACTION",
        "desc": "The golem casts the Slow spell, requiring no spell components and "
                "using Constitution as the spellcasting ability (spell save DC 17).",
        "usage_limits": {"type": "RECHARGE", "param": 5},
    }
    parsed = IMP.parse_named_spellcasting_action(action, None)
    assert parsed is not None
    assert parsed["cost"] == "bonus_action"
    assert parsed["ability"] == "con"
    assert parsed["save_dc"] == 17
    assert parsed["usage_limits"] == {"recharge": {"from": 5, "to": 6}}
    assert parsed["spells"] == [{"spell": "slow"}]


def test_named_spellcasting_rejects_extra_prefix_and_suffix_text() -> None:
    prefix = {
        "name": "Divine Aid", "action_type": "ACTION",
        "desc": "While on the Ethereal Plane, the hag casts Dream, using "
                "Charisma as the spellcasting ability.",
    }
    assert IMP.parse_named_spellcasting_action(prefix, None) is None
    suffix = {
        "name": "Divine Aid", "action_type": "ACTION",
        "desc": "The lich casts Fear, using the same spellcasting ability as "
                "Spellcasting. The lich can't take this action again until the "
                "start of its next turn.",
    }
    assert IMP.parse_named_spellcasting_action(suffix, None) is None
    inline_suffix = {
        "name": "Invisibility", "action_type": "ACTION",
        "desc": "The imp casts Invisibility on itself, requiring no spell "
                "components and using Charisma as the spellcasting ability "
                "(spell save DC 12). The spell ends early in bright light.",
    }
    assert IMP.parse_named_spellcasting_action(inline_suffix, None) is None


def test_legendary_lair_uses_are_case_insensitive_and_bounded() -> None:
    record = _record(traits=[{
        "name": "Legendary Resistance (4/Day, or 5/Day in lair)",
        "desc": "If the creature fails a saving throw, it can choose to succeed instead.",
    }])
    mapped = IMP.map_traits(record["traits"])
    assert mapped[0]["params"] == {"per_day": 4, "lair_per_day": 5}
    too_high = _record(traits=[{
        "name": "Legendary Resistance (7/Day)",
        "desc": "If the creature fails a saving throw, it can choose to succeed instead.",
    }])
    assert IMP.map_traits(too_high["traits"]) == []
    lower_lair = _record(traits=[{
        "name": "Legendary Resistance (4/Day, or 3/Day in Lair)",
        "desc": "If the creature fails a saving throw, it can choose to succeed instead.",
    }])
    assert IMP.map_traits(lower_lair["traits"]) == []


def test_rider_durations_match_the_engine() -> None:
    """导入器不 import 引擎，所以闭集在这里复述了一次；分叉就会失配。"""

    from src.rulesets.dnd2024.combat.primitives import RIDER_DURATIONS

    assert IMP.RIDER_DURATIONS == RIDER_DURATIONS


def test_unsettled_passive_traits_match_the_engine() -> None:
    """导入器与引擎两处 UNSETTLED_PASSIVE_TRAITS 闭集必须保持一致。"""

    from src.rulesets.dnd2024.combat.primitives import UNSETTLED_PASSIVE_TRAITS

    assert IMP.UNSETTLED_PASSIVE_TRAITS == UNSETTLED_PASSIVE_TRAITS
    assert IMP.UNSETTLED_PASSIVE_TRAITS <= IMP.PASSIVE_TRAITS


def test_s0mm8b_condition_immunities_keep_only_canonical_codes() -> None:
    """防御栏原样进目录，但只收 15 个条件码。"""

    defenses = {"condition_immunities": [
        {"name": "Poisoned", "key": "poisoned"},
        {"name": "Charmed", "key": "charmed"},
        {"name": "Poisoned", "key": "poisoned"},
        {"name": "Cannot Be Surprised", "key": "surprised"},
    ]}

    assert IMP.condition_immunities(defenses) == ["poisoned", "charmed"]


def test_s0mm8b_a_missing_defence_column_is_an_empty_list() -> None:
    assert IMP.condition_immunities({}) == []


# ---------------------------------------------------------------------------
# S0-MM8h：Parry 的加值照原文读
# ---------------------------------------------------------------------------

def test_a_parry_is_imported_with_the_number_it_prints() -> None:
    """"adds 2 to its AC against that attack" → ``bonus: 2``，不是 ``proficiency``。

    七只 Parry 的印刷值恰好都等于 PB，按 PB 落地在今天的 SRD 上看不出差别；
    差别在下一版 SRD 或自制怪物上——那时候推算的会错。
    """

    record = _record(actions=[{
        "name": "Parry", "action_type": "REACTION",
        "desc": "_Trigger:_ The knight is hit by a melee attack roll while holding a "
                "weapon. _Response:_ The knight adds 2 to its AC against that attack.",
    }])

    produced = IMP.map_reactions(record["actions"])
    assert [{k: row[k] for k in ("id", "kind", "bonus")} for row in produced] == [
        {"id": "parry", "kind": "ac_bonus", "bonus": 2},
    ]
    # S0-MM11A：反应行也带印刷名与原文。
    assert produced[0]["name"] == "Parry"
    assert "adds 2 to its AC" in produced[0]["description"]
    assert IMP.unmapped(record) == []


def test_a_reaction_named_parry_without_a_number_is_not_that_reaction() -> None:
    """Black Pudding 的 "Parry" 其实是分裂：名字撞了，内容不是这条反应。"""

    record = _record(actions=[{
        "name": "Parry", "action_type": "REACTION",
        "desc": "_Trigger:_ While the pudding is Large or Medium and has 10+ Hit Points, "
                "it becomes Bloodied. _Response:_ The pudding splits into two new "
                "Black Puddings.",
    }])

    assert IMP.map_reactions(record["actions"]) == []
    assert IMP.unmapped(record) == ["Parry (Reaction)"]


def test_a_condition_in_the_failure_sentence_reaches_the_outcome_row() -> None:
    """S0-MM8a：条件必须真的写进 ``on_fail``，不是只在账本上"算已解析"。

    审核抓到的那类静默丢失，根因就是"账本说解析了、产物里没有"。
    """

    action = {
        "name": "Tentacle Slam", "action_type": "ACTION",
        "desc": "Constitution Saving Throw: DC 14. Failure: 16 (3d8 + 3) Bludgeoning "
                "damage, and the target has the Stunned condition until the start of "
                "the otyugh's next turn. Success: Half damage only.",
    }

    parsed = IMP.parse_save_action(action)

    assert parsed is not None
    assert parsed["on_fail"] == [
        {"damage": [{"dice": "3d8+3", "type": "bludgeoning"}]},
        {"condition": "stunned", "duration": "attacker_next_turn_start"},
    ]


def test_a_size_gated_condition_in_the_failure_sentence_keeps_the_gate() -> None:
    action = {
        "name": "Shield Bash", "action_type": "ACTION",
        "desc": "Strength Saving Throw: DC 15, one creature within 5 feet. Failure: "
                "9 (2d4 + 4) Bludgeoning damage. If the target is a Medium or smaller "
                "creature, it has the Prone condition.",
    }

    parsed = IMP.parse_save_action(action)

    assert parsed is not None
    assert parsed["on_fail"][1] == {
        "condition": "prone", "duration": "until_stand", "max_target_size": "medium",
    }


def test_every_canonical_condition_is_parsable() -> None:
    """手写清单一定会漏：上一版漏了 Stunned，Otyugh 的招牌因此永远解析不出来。"""

    for code in IMP.CONDITION_CODES_PATTERN:
        desc = f"Melee Attack Roll: +5, reach 5 ft. 5 (1d6 + 2) Piercing damage, and the target has the {code.capitalize()} condition."
        assert IMP.parse_riders(desc), code


# ---------------------------------------------------------------------------
# S0-MM8d：三段连击与逗号名单
# ---------------------------------------------------------------------------

def test_a_three_part_combo_is_imported_in_order() -> None:
    """"two Claw attacks and one Sting attack" —— 三段，不是两段。"""

    record = _record(actions=[
        {"name": "Claw", "action_type": "ACTION",
         "desc": "Melee Attack Roll: +4, reach 5 ft. 5 (1d6 + 2) Piercing damage."},
        {"name": "Sting", "action_type": "ACTION",
         "desc": "Melee Attack Roll: +4, reach 5 ft. 5 (1d4 + 2) Piercing damage."},
        {"name": "Multiattack", "action_type": "ACTION",
         "desc": "The probe makes two Claw attacks and one Sting attack."},
    ])
    attacks = IMP.map_attacks(record["actions"])

    parsed = IMP.parse_multiattack(record["actions"][2], attacks)

    assert parsed is not None
    assert parsed["combo"] == [
        {"attack_id": "claw-0", "count": 2},
        {"attack_id": "sting-0", "count": 1},
    ]
    assert IMP.unmapped(record) == []


def test_a_comma_separated_pool_keeps_every_option() -> None:
    """"using Bite, Claw, or Harpoon in any combination" —— 名字之间是逗号。"""

    record = _record(actions=[
        {"name": n, "action_type": "ACTION",
         "desc": f"Melee Attack Roll: +4, reach 5 ft. 5 (1d6 + 2) Piercing damage."}
        for n in ("Bite", "Claw", "Harpoon")
    ] + [{"name": "Multiattack", "action_type": "ACTION",
          "desc": "The probe makes two attacks, using Bite, Claw, or Harpoon in any "
                  "combination."}])
    attacks = IMP.map_attacks(record["actions"])

    parsed = IMP.parse_multiattack(record["actions"][-1], attacks)

    assert parsed is not None
    assert parsed["pool"]["attacks"] == ["bite-0", "claw-0", "harpoon-0"]
    assert IMP.unmapped(record) == []


# ---------------------------------------------------------------------------
# S0-MM8e：区域声明
# ---------------------------------------------------------------------------

def test_a_printed_area_is_carried_as_fact() -> None:
    """区域是原文印的事实；几何判定不在这一层（GAP-40 的剩余项）。"""

    assert IMP.parse_save_area(
        "Dexterity Saving Throw: DC 11, each creature in a 15-foot-long, "
        "5-foot-wide Line. Failure: 22 (4d6) Acid damage."
    ) == {"shape": "line", "size_ft": 15, "width_ft": 5}
    assert IMP.parse_save_area(
        "Dexterity Saving Throw: DC 13, each creature in a 15-foot Cone."
    ) == {"shape": "cone", "size_ft": 15}
    assert IMP.parse_save_area(
        "Dexterity Saving Throw: DC 10, each creature in a 10-foot-radius Sphere "
        "centered on that point."
    ) == {"shape": "sphere", "size_ft": 10}
    # 单体动作没有区域，不能凭空补一个。
    assert IMP.parse_save_area(
        "Dexterity Saving Throw: DC 12, one creature within 5 feet."
    ) is None


def test_a_single_target_save_action_gets_no_area_field() -> None:
    action = {
        "name": "Shield Bash", "action_type": "ACTION",
        "desc": "Strength Saving Throw: DC 15, one creature within 5 feet. Failure: "
                "9 (2d4 + 4) Bludgeoning damage.",
    }

    parsed = IMP.parse_save_action(action)

    assert parsed is not None
    assert "area" not in parsed


# ---------------------------------------------------------------------------
# S0-MM8f：Multiattack 的动作型 part（A / B / C / D）
# ---------------------------------------------------------------------------

def _multiattack_record(desc: str, attacks: list[str], *, action: str = "") -> dict:
    rows = [
        {"name": name, "action_type": "ACTION",
         "desc": "Melee Attack Roll: +5, reach 5 ft. 5 (1d6 + 2) Piercing damage."}
        for name in attacks
    ]
    if action:
        rows.append({
            "name": action, "action_type": "ACTION",
            "desc": "Strength Saving Throw: DC 15, one creature within 5 feet. Failure: "
                    "9 (2d4 + 4) Bludgeoning damage.",
        })
    rows.append({"name": "Multiattack", "action_type": "ACTION", "desc": desc})
    return _record(actions=rows)


def test_a_combo_can_carry_a_save_action_part() -> None:
    """A 类："makes two Pincer attacks and uses Paralyzing Tentacles"。"""

    record = _multiattack_record(
        "The probe makes two Pincer attacks and uses Shield Bash.",
        ["Pincer"], action="Shield Bash",
    )
    attacks = IMP.map_attacks(record["actions"])
    actions = IMP.map_actions(record["actions"], attacks)

    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["combo"] == [
        {"attack_id": "pincer-0", "count": 2},
        {"action_id": "save-0", "count": 1},
    ]
    assert IMP.unmapped(record) == []


def test_a_replace_becomes_a_two_branch_choice() -> None:
    """B 类："It can replace one attack with a use of Shield Bash"。"""

    record = _multiattack_record(
        "The probe makes three Spear attacks. It can replace one attack with a use "
        "of Shield Bash.",
        ["Spear"], action="Shield Bash",
    )
    attacks = IMP.map_attacks(record["actions"])
    actions = IMP.map_actions(record["actions"], attacks)
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert [row["label"] for row in multi["choice"]] == [
        "attacks_only", "replace_with_action",
    ]
    assert multi["choice"][1]["parts"] == [
        {"attack_id": "spear-0", "count": 2},
        {"action_id": "save-0", "count": 1},
    ]


def test_a_replace_that_names_the_attacked_part_drops_that_part() -> None:
    """"replace **the Claw** attack" 换掉的是指名的那一击，不是最后一击。"""

    record = _multiattack_record(
        "The probe makes one Ram attack, one Bite attack, and one Claw attack. "
        "It can replace the Claw attack with a use of Shield Bash.",
        ["Ram", "Bite", "Claw"], action="Shield Bash",
    )
    attacks = IMP.map_attacks(record["actions"])
    actions = IMP.map_actions(record["actions"], attacks)
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["choice"][1]["parts"] == [
        {"attack_id": "ram-0", "count": 1},
        {"attack_id": "bite-0", "count": 1},
        {"action_id": "save-0", "count": 1},
    ]


def test_a_pool_can_express_replace_one_attack_with_another_attack() -> None:
    """C 类：狼人那种"换成一记 Bite 攻击"，用 ``at_most`` 表达，不需要新契约。"""

    record = _multiattack_record(
        "The probe makes two attacks, using Scratch or Longbow in any combination. "
        "It can replace one attack with a Bite attack.",
        ["Scratch", "Longbow", "Bite"],
    )
    attacks = IMP.map_attacks(record["actions"])
    actions = IMP.map_actions(record["actions"], attacks)
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["pool"] == {
        "attacks": ["scratch-0", "longbow-0", "bite-0"],
        "count": 2,
        "at_most": [{"attack_id": "bite-0", "count": 1}],
    }


def test_a_whole_group_or_with_different_counts_is_two_branches() -> None:
    """D 类："one Claws and one Tail, or it makes two Hurl Flame"。"""

    record = _multiattack_record(
        "The probe makes one Claws attack and one Tail attack, or it makes two "
        "Hurl Flame attacks.",
        ["Claws", "Tail", "Hurl Flame"],
    )
    attacks = IMP.map_attacks(record["actions"])
    actions = IMP.map_actions(record["actions"], attacks)
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert [row["parts"] for row in multi["choice"]] == [
        [{"attack_id": "claws-0", "count": 1}, {"attack_id": "tail-0", "count": 1}],
        [{"attack_id": "hurl-flame-0", "count": 2}],
    ]


def test_an_action_part_that_does_not_resolve_is_left_a_gap() -> None:
    """引用一个没落地的动作时整条不解析：不能宣称引擎执行不了的动作。"""

    record = _multiattack_record(
        "The probe makes two Pincer attacks and uses Spellcasting.", ["Pincer"],
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))

    assert not [row for row in actions if row["kind"] == "multiattack"]
    assert IMP.unmapped(record) == ["Multiattack"]


# ---------------------------------------------------------------------------
# S0-MM8i：熟练加值按挑战等级给，不再一律 +2
# ---------------------------------------------------------------------------

def test_the_cr_table_matches_the_engine() -> None:
    """导入器不 import 引擎，所以表复述了一次；分叉就会失配。"""

    from src.rulesets.dnd2024.monsters.catalog import (
        PROFICIENCY_BONUS_BY_CR,
        proficiency_bonus_for_cr as engine_bonus,
    )

    assert IMP.PROFICIENCY_BONUS_BY_CR == PROFICIENCY_BONUS_BY_CR
    for label in ("0", "1/8", "1", "4", "5", "8", "9", "12", "13", "16", "17", "20", "30"):
        assert IMP.proficiency_bonus_for_cr({"challenge_rating": label}) == (
            engine_bonus(label)
        ), label


def test_a_cr5_creature_gets_three() -> None:
    """feed 把 proficiency_bonus 全给成 null，早先的 ``or 2`` 让 CR 5 也拿 +2。"""

    assert IMP.proficiency_bonus_for_cr({"challenge_rating": 5}) == 3
    assert IMP.proficiency_bonus_for_cr({"challenge_rating": 4}) == 2
    assert IMP.proficiency_bonus_for_cr({"challenge_rating": 17}) == 6


def test_a_printed_bonus_wins_over_the_table() -> None:
    """原文若印了加值，就以原文为准——自制怪物可以偏离默认。"""

    assert IMP.proficiency_bonus_for_cr(
        {"challenge_rating": 5, "proficiency_bonus": 5},
    ) == 5


# ---------------------------------------------------------------------------
# S0-MM8j：近战 / 远程两档射程
# ---------------------------------------------------------------------------

def test_a_thrown_weapon_keeps_both_its_reach_and_its_ranged_form() -> None:
    """"reach 5 ft. or range 20/60 ft." 是两档，只留一档就会丢另一档。"""

    record = _record(actions=[{
        "name": "Spear", "action_type": "ACTION",
        "desc": "Melee or Ranged Attack Roll: +7, reach 5 ft. or range 20/60 ft. "
                "11 (2d6 + 4) Piercing damage.",
    }])

    attack = IMP.map_attacks(record["actions"])[0]

    assert attack["range"] == 5, "range 记贴身触及"
    assert attack["long_range"] == 60, "long_range 记最远可达"
    assert attack["ranged"] == {"range": 20, "long_range": 60}


def test_a_structured_thrown_weapon_keeps_all_three_numbers() -> None:
    """feed 对投掷武器给三个数：reach 10 / range 20 / long 60。"""

    record = _record(actions=[{
        "name": "Light Hammer", "action_type": "ACTION",
        "desc": "Melee or Ranged Attack Roll: +4, reach 10 ft. or range 20/60 ft. "
                "9 (3d4 + 2) Bludgeoning damage.",
        "attacks": [{
            "name": "Light Hammer attack", "to_hit_mod": 4,
            "reach": 10, "range": 20, "long_range": 60,
            "damage_die_count": 3, "damage_die_type": "D4", "damage_bonus": 2,
            "damage_type": {"key": "bludgeoning"},
        }],
    }])

    attack = IMP.map_attacks(record["actions"])[0]

    assert (attack["range"], attack["long_range"]) == (10, 60)
    assert attack["ranged"] == {"range": 20, "long_range": 60}


def test_a_purely_ranged_attack_has_no_ranged_form() -> None:
    """只有一档时不写 ``ranged``：那会把"唯一射程"说成"第二形态"。"""

    record = _record(actions=[{
        "name": "Longbow", "action_type": "ACTION",
        "desc": "Ranged Attack Roll: +4, range 150/600 ft. 5 (1d8 + 2) Piercing damage.",
    }])

    attack = IMP.map_attacks(record["actions"])[0]

    assert "ranged" not in attack
    assert (attack["range"], attack["long_range"]) == (150, 600)


# ---------------------------------------------------------------------------
# S0-MM8k：A5–A8 的四条边角
# ---------------------------------------------------------------------------

def test_two_branches_that_share_a_first_word_still_get_distinct_labels() -> None:
    """``hurl-flame`` 与 ``hurl-rock`` 的首词都是 hurl：以前撞名就整条丢弃。"""

    record = _multiattack_record(
        "The probe makes two Hurl Flame attacks, or it makes two Hurl Rock attacks.",
        ["Hurl Flame", "Hurl Rock"],
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    labels = [row["label"] for row in multi["choice"]]
    assert len(set(labels)) == 2, labels
    assert all(len(label) <= 32 for label in labels)


def test_an_area_action_can_be_a_combo_part_settled_on_the_last_step() -> None:
    """S0-MM14 C2：区域动作可以当 part——目标列表由意图的 `target_ids` 带入。"""

    record = _multiattack_record(
        "The probe makes two Claw attacks and uses Breath.",
        ["Claw"], action="Breath",
    )
    record["actions"][-2]["desc"] = (
        "Dexterity Saving Throw: DC 15, each creature in a 15-foot Cone. "
        "Failure: 7 (2d6) Fire damage."
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["combo"] == [
        {"attack_id": "claw-0", "count": 2},
        {"action_id": "save-0", "count": 1},
    ]
    assert IMP.unmapped(record) == []


def test_an_action_that_changes_the_target_before_attacks_is_left_a_gap() -> None:
    """动作施加条件之后再打攻击：后续攻击看不到那个条件，所以不导入。"""

    record = _multiattack_record(
        "The probe makes one Claw attack and uses Roar. It then makes one Claw attack.",
        ["Claw"], action="Roar",
    )
    record["actions"][-2]["desc"] = (
        "Wisdom Saving Throw: DC 13, one creature within 30 feet. Failure: "
        "9 (2d4 + 4) Psychic damage, and the target has the Frightened condition "
        "until the end of its next turn."
    )

    assert IMP.unmapped(record) == ["Multiattack (effect ordering)"]


def test_an_action_that_changes_the_target_last_is_still_imported() -> None:
    """动作放在最后就没有"后续攻击看不到条件"的问题。"""

    record = _multiattack_record(
        "The probe makes two Claw attacks and uses Roar.",
        ["Claw"], action="Roar",
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["combo"][-1] == {"action_id": "save-0", "count": 1}
    assert IMP.unmapped(record) == []


def _area_action_record(desc: str, attacks: list[str]) -> dict:
    rows = [
        {"name": name, "action_type": "ACTION",
         "desc": "Melee Attack Roll: +5, reach 5 ft. 5 (1d6 + 2) Piercing damage."}
        for name in attacks
    ]
    rows.append({
        "name": "Breath", "action_type": "ACTION",
        "desc": "Dexterity Saving Throw: DC 13, each creature in a 15-foot Cone. "
                "Failure: 7 (2d6) Fire damage.",
    })
    rows.append({"name": "Multiattack", "action_type": "ACTION", "desc": desc})
    return _record(actions=rows)


def test_a_replace_with_an_area_action_keeps_the_replacement_branch() -> None:
    """S0-MM14 C2：替换成区域动作不再整条丢；分支里是带区域声明的动作 part。"""

    record = _area_action_record(
        "The probe makes three Spear attacks. It can replace one attack with "
        "a use of Breath.",
        ["Spear"],
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert [row["label"] for row in multi["choice"]] == [
        "attacks_only", "replace_with_action",
    ]
    assert multi["choice"][1]["parts"] == [
        {"attack_id": "spear-0", "count": 2},
        {"action_id": "save-0", "count": 1},
    ]
    assert IMP.unmapped(record) == []


def test_replacing_a_named_attack_with_an_area_action_drops_that_attack() -> None:
    """"replace the Claw attack with a use of Fire Breath if available."（Chimera）"""

    record = _area_action_record(
        "The probe makes one Ram attack, one Bite attack, and one Claw attack. "
        "It can replace the Claw attack with a use of Breath if available.",
        ["Ram", "Bite", "Claw"],
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["choice"][1]["parts"] == [
        {"attack_id": "ram-0", "count": 1},
        {"attack_id": "bite-0", "count": 1},
        {"action_id": "save-0", "count": 1},
    ]
    assert IMP.unmapped(record) == []


def _dragon_multiattack_record(desc: str, *, spells: list[str] | None = None) -> dict:
    rows = [
        {"name": name, "action_type": "ACTION",
         "desc": "Melee Attack Roll: +5, reach 5 ft. 5 (1d6 + 2) Piercing damage."}
        for name in ("Rend", "Tail")
    ]
    rows.append({
        "name": "Fire Breath", "action_type": "ACTION",
        "desc": "Dexterity Saving Throw: DC 15, each creature in a 30-foot Cone. "
                "Failure: 10 (3d6) Fire damage. Success: Half damage.",
    })
    if spells is not None:
        rows.append({
            "name": "Spellcasting", "action_type": "ACTION",
            "desc": _spellcasting_desc(
                "The dragon casts one of the following spells, using Charisma as "
                "the spellcasting ability (spell save DC 15, +7 to hit with spell "
                "attacks):",
                "- **At Will:** " + ", ".join(spells),
            ),
        })
    rows.append({"name": "Multiattack", "action_type": "ACTION", "desc": desc})
    return _record(actions=rows)


def test_a_replace_with_another_attack_becomes_a_choice_branch() -> None:
    """Dragon Turtle："replace one attack with a Tail attack"。"""

    record = _dragon_multiattack_record(
        "The dragon makes three Rend attacks. It can replace one attack with a "
        "Tail attack.",
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert [row["label"] for row in multi["choice"]] == [
        "attacks_only", "replace_with_attack",
    ]
    assert multi["choice"][1]["parts"] == [
        {"attack_id": "rend-0", "count": 2},
        {"attack_id": "tail-0", "count": 1},
    ]
    assert IMP.unmapped(record) == []


def test_replacing_two_attacks_with_a_breath_drops_two_attacks_once() -> None:
    record = _dragon_multiattack_record(
        "The dragon makes three Rend attacks. It can replace two attacks with a "
        "use of Fire Breath.",
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["choice"][1]["parts"] == [
        {"attack_id": "rend-0", "count": 1},
        {"action_id": "save-0", "count": 1},
    ]
    assert IMP.unmapped(record) == []


def test_a_two_option_replacement_offers_one_branch_per_option() -> None:
    record = _dragon_multiattack_record(
        "The dragon makes three Rend attacks. It can replace one attack with a "
        "use of (A) Fire Breath or (B) Spellcasting to cast Scorching Ray.",
        spells=["Scorching Ray"],
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert [row["label"] for row in multi["choice"]] == [
        "attacks_only", "replace_a", "replace_b",
    ]
    assert multi["choice"][1]["parts"] == [
        {"attack_id": "rend-0", "count": 2},
        {"action_id": "save-0", "count": 1},
    ]
    assert multi["choice"][2]["parts"] == [
        {"attack_id": "rend-0", "count": 2},
        {"action_id": "spellcasting", "spell_id": "scorching_ray", "count": 1},
    ]
    assert IMP.unmapped(record) == []


def test_each_option_strips_its_own_use_of_prefix() -> None:
    record = _dragon_multiattack_record(
        "The dragon makes three Rend attacks. It can replace one attack with "
        "(A) a use of Fire Breath or (B) a use of Spellcasting to cast Scorching Ray.",
        spells=["Scorching Ray"],
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["choice"][1]["parts"][-1] == {"action_id": "save-0", "count": 1}
    assert multi["choice"][2]["parts"][-1] == {
        "action_id": "spellcasting", "spell_id": "scorching_ray", "count": 1,
    }
    assert IMP.unmapped(record) == []


def test_a_cast_replacement_keeps_the_slot_level_it_prints() -> None:
    record = _dragon_multiattack_record(
        "The dragon makes three Rend attacks. It can replace one attack with a "
        "use of Spellcasting to cast Acid Arrow (level 3 version).",
        spells=["Acid Arrow"],
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))
    multi = next(row for row in actions if row["kind"] == "multiattack")

    assert multi["choice"][1]["parts"][-1] == {
        "action_id": "spellcasting", "spell_id": "acid_arrow",
        "slot_level": 3, "count": 1,
    }
    assert multi["choice"][1]["label"] == "replace_with_cast"
    assert IMP.unmapped(record) == []


def test_a_replacement_whose_alternative_cannot_be_parsed_is_left_a_gap() -> None:
    for desc, spells in (
        (
            "The dragon makes three Rend attacks. It can replace one attack "
            "with a use of (A) Fire Breath or (B) Weakening Breath.",
            ["Scorching Ray"],
        ),
        (
            "The dragon makes three Rend attacks. It can replace one attack "
            "with a use of Spellcasting to cast Acid Arrow.",
            ["Scorching Ray"],
        ),
        (
            "The dragon makes three Rend attacks. It can replace one attack "
            "with a use of Spellcasting.",
            ["Scorching Ray"],
        ),
        (
            "The dragon makes three Rend attacks. It can replace one attack "
            "with a use of Spellcasting to cast Scorching Ray (level 0 version).",
            ["Scorching Ray"],
        ),
    ):
        record = _dragon_multiattack_record(desc, spells=spells)
        actions = IMP.map_actions(
            record["actions"], IMP.map_attacks(record["actions"]),
        )

        assert not [row for row in actions if row["kind"] == "multiattack"], desc
        assert IMP.unmapped(record) == ["Multiattack"], desc


def test_replace_any_attacks_with_an_action_is_left_unmapped() -> None:
    """"replace any attacks" 没有可安全表达的次数，不能被静默当成两次。"""

    record = _multiattack_record(
        "The probe makes three Spear attacks. It can replace any attacks with a "
        "use of Shield Bash.",
        ["Spear"], action="Shield Bash",
    )
    actions = IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"]))

    assert not [row for row in actions if row["kind"] == "multiattack"]
    assert IMP.unmapped(record) == ["Multiattack"]


def test_a_pool_substitute_that_replaces_any_attacks_is_left_unmapped() -> None:
    """池里的 "replace any attacks" 同样无法精确表达，整条不解析。"""

    record = _record(actions=[
        {"name": name, "action_type": "ACTION",
         "desc": "Melee Attack Roll: +4, reach 5 ft. 5 (1d6 + 2) Piercing damage."}
        for name in ("Scratch", "Longbow", "Bite")
    ] + [{
        "name": "Multiattack", "action_type": "ACTION",
        "desc": "The probe makes two attacks, using Scratch or Longbow in any "
                "combination. It can replace any attacks with a Bite attack.",
    }])
    attacks = IMP.map_attacks(record["actions"])

    assert IMP.parse_multiattack(record["actions"][-1], attacks) is None


@pytest.mark.parametrize("label", ["1/8", "1/4", "1/2"])
def test_fractional_challenge_ratings_are_parsed_explicitly(label: str) -> None:
    """``float("1/8")`` 会抛异常；分数 CR 必须显式解析，而不是靠异常兜底。"""

    assert IMP.proficiency_bonus_for_cr({"challenge_rating": label}) == 2

# ---------------------------------------------------------------------------
# S0-MM9A：附赠动作的成本是声明，不是猜测
# ---------------------------------------------------------------------------

def test_a_plain_bonus_action_save_carries_its_cost() -> None:
    """同一份豁免形状、花另一个池：成本写进声明，不另立 kind。"""

    record = _record(actions=[{
        "name": "Petrifying Gaze", "action_type": "BONUS_ACTION",
        "desc": "Constitution Saving Throw: DC 12, one creature within 30 feet. "
                "Failure: 7 (2d6) Poison damage.",
    }])

    action = IMP.map_actions(record["actions"], [])[0]

    assert action["kind"] == "save_action"
    assert action["cost"] == "bonus_action"


def test_a_bonus_action_that_also_moves_is_left_a_gap() -> None:
    """Trampling Charge 一半是位移、目标集合是"路上进过谁"：只取后半段等于吞掉一半原文。"""

    record = _record(actions=[
        {"name": "Pike", "action_type": "ACTION",
         "desc": "Melee Attack Roll: +6, reach 10 ft. 9 (1d10 + 4) Piercing damage."},
        {"name": "Trampling Charge", "action_type": "BONUS_ACTION",
         "desc": "The centaur moves up to its Speed without provoking Opportunity "
                 "Attacks. Each creature whose space the centaur enters is targeted "
                 "once by the following effect. Strength Saving Throw: DC 14. "
                 "Failure: 7 (1d6 + 4) Bludgeoning damage."},
    ])

    assert IMP.map_actions(record["actions"], IMP.map_attacks(record["actions"])) == []
    assert IMP.unmapped(record) == ["Trampling Charge (Bonus Action: movement)"]


def test_the_bonus_action_verdict_is_shared_by_mapping_and_the_ledger() -> None:
    """两处各判一遍必然分叉：第一版就是这样让半人马带着半条原文进了库。"""

    moving = {"name": "Charge", "action_type": "BONUS_ACTION",
              "desc": "The troll moves up to half its Speed straight toward an enemy. "
                      "Strength Saving Throw: DC 13. Failure: 5 (1d6 + 2) damage."}
    plain = {"name": "Gaze", "action_type": "BONUS_ACTION",
             "desc": "Wisdom Saving Throw: DC 12, one creature within 30 feet. "
                     "Failure: 7 (2d6) Psychic damage."}

    assert IMP.bonus_action_maps_to_save(moving) is False
    assert IMP.bonus_action_maps_to_save(plain) is True


# ---------------------------------------------------------------------------
# S0-MM9B：Shape-Shift 是一个 form_change 动作
# ---------------------------------------------------------------------------

def test_a_shape_shift_becomes_a_form_change_with_its_sizes() -> None:
    """"a Large wolf-humanoid hybrid or a Medium wolf" 是两个形态、两个尺寸。"""

    parsed = IMP.parse_shape_shift({
        "name": "Shape-Shift",
        "desc": "The werewolf shape-shifts into a Large wolf-humanoid hybrid or a "
                "Medium wolf, or it returns to its true humanoid form. Its game "
                "statistics, other than its size, are the same in each form.",
    }, "medium")

    assert parsed["kind"] == "form_change"
    assert parsed["cost"] == "bonus_action"
    assert [(form["id"], form["size"]) for form in parsed["forms"]] == [
        ("wolf-humanoid-hybrid", "large"),
        ("wolf", "medium"),
    ]


def test_a_shape_shift_that_names_speeds_carries_them() -> None:
    """Imp 的三种形态各自写了速度：那是数据事实，必须带进声明。"""

    parsed = IMP.parse_shape_shift({
        "name": "Shape-Shift",
        "desc": "The imp shape-shifts to resemble a rat (Speed 20 ft.), a raven "
                "(20 ft., Fly 60 ft.), or a spider (20 ft., Climb 20 ft.), or it "
                "returns to its true form.",
    }, "small")

    assert parsed["forms"][1]["speeds"] == {"walk": 20, "fly": 60}
    assert parsed["forms"][2]["speeds"] == {"walk": 20, "climb": 20}


def test_a_shape_shift_between_two_sizes_of_one_form_is_a_gap() -> None:
    """Succubus 的 "a Medium or Small Humanoid" 是"任选尺寸的人形"，不是两个形态。"""

    assert IMP.parse_shape_shift({
        "name": "Shape-Shift",
        "desc": "The succubus shape-shifts to resemble a Medium or Small Humanoid "
                "or back into its true form.",
    }, "medium") is None


def test_a_parsed_shape_shift_leaves_the_ledger() -> None:
    record = _record(actions=[{
        "name": "Shape-Shift", "action_type": "BONUS_ACTION",
        "desc": "The probe shape-shifts into a Large bear-humanoid hybrid or a Large "
                "bear, or it returns to its true humanoid form.",
    }])

    actions = IMP.map_actions(record["actions"], [], "medium")

    assert [row["kind"] for row in actions] == ["form_change"]
    assert IMP.unmapped(record) == []


# ---------------------------------------------------------------------------
# S0-MM9C：花一个池买来的位移
# ---------------------------------------------------------------------------

def test_a_pure_move_becomes_a_grant_with_its_form_precondition() -> None:
    """Prowl 只在 Tiger / Hybrid 形态下可用：形态简称要对上档案声明的 id。"""

    record = _record(actions=[
        {"name": "Shape-Shift", "action_type": "BONUS_ACTION",
         "desc": "The weretiger shape-shifts into a Large tiger-humanoid hybrid or "
                 "a Large tiger, or it returns to its true humanoid form."},
        {"name": "Prowl (Tiger or Hybrid Form Only)", "action_type": "BONUS_ACTION",
         "desc": "The weretiger moves up to its Speed without provoking "
                 "Opportunity Attacks."},
    ])

    actions = IMP.map_actions(record["actions"], [], "large")
    prowl = next(row for row in actions if row["kind"] == "grant_move")

    assert prowl["distance"] == {"kind": "speed", "multiplier": 1}
    assert prowl["provokes"] is False
    # 顺序不重要（集合语义），但两个 id 都必须对上声明的形态。
    assert set(prowl["only_in_forms"]) == {"tiger-humanoid-hybrid", "tiger"}


def test_a_leap_keeps_both_its_reach_and_its_price() -> None:
    parsed = IMP.parse_move_grant({
        "name": "Leap",
        "desc": "The bulette jumps up to 30 feet by spending 10 feet of movement.",
    })

    assert parsed["distance"] == {"kind": "fixed", "feet": 30}
    assert parsed["cost_feet"] == 10


def test_a_move_that_also_resolves_stays_a_gap() -> None:
    """Trampling Charge 一半是位移、一半是"路过谁就结算谁"：目标集合由路径决定。"""

    assert IMP.parse_move_grant({
        "name": "Trampling Charge",
        "desc": "The centaur moves up to its Speed without provoking Opportunity "
                "Attacks and can move through the spaces of Medium or smaller "
                "creatures. Each creature whose space the centaur enters is "
                "targeted once by the following effect. Strength Saving Throw: DC 14.",
    }) is None


def test_a_triggered_move_is_not_a_purchased_move() -> None:
    """Rampage 是"造成伤害之后"的钩子，不是花附赠动作买来的位移。"""

    assert IMP.parse_move_grant({
        "name": "Rampage",
        "desc": "Immediately after dealing damage to a creature that was already "
                "Bloodied, the gnoll moves up to half its Speed, and it can make "
                "one Bite attack.",
    }) is None


def test_an_environment_limited_move_is_not_parsed() -> None:
    assert IMP.parse_move_grant({
        "name": "Bubble Dash",
        "desc": "While underwater, the seahorse moves up to half its Swim Speed "
                "without provoking Opportunity Attacks.",
    }) is None


def test_unresolved_only_in_forms_is_removed_without_blocking_later_actions() -> None:
    actions = [
        {"kind": "form_change", "forms": [{"id": "tiger-humanoid-hybrid", "size": "large"}]},
        {"kind": "grant_move", "id": "move-0", "only_in_forms": ["unknown"]},
        {"kind": "grant_move", "id": "move-1", "only_in_forms": ["hybrid"]},
    ]
    IMP.resolve_only_in_forms(actions)
    assert "only_in_forms" not in actions[1]
    assert actions[2]["only_in_forms"] == ["tiger-humanoid-hybrid"]


# ---------------------------------------------------------------------------
# S0-MM10A：附赠动作换标准动作
# ---------------------------------------------------------------------------

def test_a_take_the_action_bonus_is_a_cost_declaration() -> None:
    parsed = IMP.parse_convert_action({
        "name": "Nimble Escape",
        "desc": "The goblin takes the Disengage or Hide action.",
    })

    assert parsed["kind"] == "convert_action"
    assert parsed["cost"] == "bonus_action"
    assert parsed["grants"] == ["disengage", "hide"]


def test_a_three_way_conversion_keeps_every_verb() -> None:
    parsed = IMP.parse_convert_action({
        "name": "Cunning Action",
        "desc": "The spy takes the Dash, Disengage, or Hide action.",
    })

    assert parsed["grants"] == ["dash", "disengage", "hide"]


def test_a_conversion_with_a_light_precondition_keeps_the_clause() -> None:
    """S0-MM24：Shadow Stealth 的整句前缀落成 requires_light，而不是丢掉。"""

    parsed = IMP.parse_convert_action({
        "name": "Shadow Stealth",
        "desc": "While in Dim Light or darkness, the shadow takes the Hide action.",
    })

    assert parsed["kind"] == "convert_action"
    assert parsed["cost"] == "bonus_action"
    assert parsed["grants"] == ["hide"]
    assert parsed["requires_light"] == "dim_or_dark"


def test_a_light_conversion_with_another_clause_is_left_alone() -> None:
    assert IMP.parse_convert_action({
        "name": "Shadow Stealth",
        "desc": "While in Dim Light or darkness, the shadow takes the Hide action "
                "and gains 5 Temporary Hit Points.",
    }) is None


def test_a_conversion_with_a_trailing_bonus_is_left_alone() -> None:
    """"takes the Dash action, it gains +5 AC" —— 后半句是效果，不是成本声明。"""

    assert IMP.parse_convert_action({
        "name": "Ghostly Dash",
        "desc": "When the wraith takes the Dash action, it gains +5 AC until the "
                "end of its next turn.",
    }) is None


def test_two_take_action_sentences_are_not_merged() -> None:
    """两句分开的转换不能被读成一句——那会把两个能力的成本混成一个。"""

    assert IMP.parse_convert_action({
        "name": "Double Trick",
        "desc": "The rogue takes the Disengage action. It can also take the Hide action.",
    }) is None


def test_a_conversion_that_also_resolves_is_left_alone() -> None:
    assert IMP.parse_convert_action({
        "name": "Fancy Footwork",
        "desc": "The duelist takes the Disengage action, and each creature within "
                "5 feet takes 3 (1d6) Slashing damage.",
    }) is None
# S0-MM10C：Swarm 特质
# ---------------------------------------------------------------------------

def test_a_swarm_trait_maps_by_name_only() -> None:
    """特质的形状是名字映射：正文不参与解析，所以也不产生参数。"""

    produced = IMP.map_traits([{
        "name": "Swarm",
        "desc": "The swarm can occupy another creature's space and vice versa, and "
                "the swarm can move through any opening large enough for a Tiny bat. "
                "The swarm can't regain Hit Points or gain Temporary Hit Points.",
    }])

    # S0-MM11A：行里还带印刷名与原文——它们是叙述素材。
    assert {k: produced[0][k] for k in ("id", "name", "text")} == {
        "id": "swarm", "name": "Swarm", "text": (
            "The swarm can occupy another creature's space and vice versa, and the "
            "swarm can move through any opening large enough for a Tiny bat. The "
            "swarm can't regain Hit Points or gain Temporary Hit Points."
        ),
    }
    assert "settles" not in produced[0]


def test_a_swarm_trait_does_not_swallow_an_unknown_trait_beside_it() -> None:
    produced = IMP.map_traits([
        {"name": "Swarm", "desc": "..."},
        # Death Burst 有机制但没有原语：仍然不映射，且不该影响邻居。
        {"name": "Death Burst", "desc": "When it dies, it explodes."},
    ])

    assert [row["id"] for row in produced] == ["swarm"]


# ---------------------------------------------------------------------------
# S0-MM10B：存档动作的结果行携带条件
# ---------------------------------------------------------------------------

CONSTRICT = (
    "Strength Saving Throw: DC 12, one Medium or smaller creature the snake can "
    "see within 5 feet. Failure: 7 (3d4) Bludgeoning damage, and the target has "
    "the Grappled condition (escape DC 12)."
)


def test_a_failed_save_that_grapples_keeps_both_rows() -> None:
    """伤害与条件是两行，不是二选一；挣脱难度也要带过去。"""

    parsed = IMP.parse_save_action({"name": "Constrict", "desc": CONSTRICT})

    assert parsed["on_fail"] == [
        {"damage": [{"dice": "3d4", "type": "bludgeoning"}]},
        {"condition": "grappled", "escape_dc": 12},
    ]
    # 目标体型门在动作级："one Medium or smaller creature"。
    assert parsed["max_target_size"] == "medium"
    # 选谁的空间前提同样印在目标句里："can see within 5 feet"。
    assert parsed["range_ft"] == 5
    assert parsed["requires_sight"] is True


def test_a_plain_save_action_gets_no_size_gate() -> None:
    parsed = IMP.parse_save_action({
        "name": "Fire Breath",
        "desc": "Dexterity Saving Throw: DC 13, each creature in a 15-foot Cone. "
                "Failure: 7 (2d6) Fire damage.",
    })

    assert "max_target_size" not in parsed
    assert "range_ft" not in parsed
    assert "requires_sight" not in parsed
    assert len(parsed["on_fail"]) == 1


def test_a_tiered_failure_is_left_alone() -> None:
    """Cockatrice：First Failure / Second Failure 是两阶段，压成一段就是丢规则。"""

    assert IMP.parse_save_action({
        "name": "Petrifying Bite",
        "desc": "Melee Attack Roll: +3, reach 5 ft. 3 (1d4 + 1) Piercing damage. "
                "If the target is a creature, it is subjected to the following effect. "
                "Constitution Saving Throw: DC 11. First Failure The target has the "
                "Restrained condition. The target repeats the save at the end of its "
                "next turn if it is still Restrained. Second Failure The target has "
                "the Petrified condition, instead of the Restrained condition, for 24 hours.",
    }) is None


def test_a_target_type_predicate_is_left_alone() -> None:
    """Ghoul：只对"非亡灵或精灵"生效——没有类型谓词，整条不解析。"""

    assert IMP._save_action_condition_rows(
        "Failure: 4 (1d4 + 2) Slashing damage. If the target is a creature that "
        "isn't an Undead or elf, it is subjected to the following effect. "
        "Constitution Saving Throw: DC 10. Failure: The target has the Paralyzed "
        "condition until the end of its next turn."
    ) == []


def test_an_escapable_condition_set_matches_the_shipped_registry() -> None:
    """`ESCAPABLE_CONDITIONS` 是账本判定的一部分：它必须和目录里声明的 escape 一致。"""

    import json
    from pathlib import Path

    path = Path("templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    declared = {
        name for name, row in (catalog.get("conditions") or {}).items()
        if isinstance(row, dict) and isinstance(row.get("escape"), dict)
    }

    assert declared == set(IMP.ESCAPABLE_CONDITIONS)


def test_a_repeated_save_is_left_alone() -> None:
    assert IMP.parse_save_action({
        "name": "Binding Strike",
        "desc": "Strength Saving Throw: DC 13, one creature. Failure: 9 (2d8) "
                "Bludgeoning damage, and the target has the Restrained condition. "
                "The target repeats the save at the end of each of its turns.",
    }) is None


def test_an_attach_effect_is_left_alone() -> None:
    """Stirge：附着是独立原语，不是条件——不能被读成一条 rider。"""

    assert IMP.parse_riders(
        "Melee Attack Roll: +5, reach 5 ft. 6 (1d6 + 3) Piercing damage, and the "
        "stirge attaches to the target. While attached, the stirge can't make "
        "Proboscis attacks."
    ) == []


def test_a_complete_attach_clause_becomes_an_attach_rider() -> None:
    """S0-MM17：Stirge 的附着四句都完整时，落成一条 attach rider。"""

    desc = (
        "Melee Attack Roll: +5, reach 5 ft. 6 (1d6 + 3) Piercing damage, and the "
        "stirge attaches to the target. While attached, the stirge can't make "
        "Proboscis attacks, and the target takes 5 (2d4) Necrotic damage at the "
        "start of each of the stirge's turns. The stirge can detach itself by "
        "spending 5 feet of its movement. The target or a creature within 5 feet "
        "of it can detach the stirge as an action."
    )
    rider = {
        "kind": "attach",
        "tick": [{"dice": "2d4", "type": "necrotic"}],
        "tick_at": "attacker_turn_start",
        "detach_movement_ft": 5,
        "detach_action": True,
    }

    assert IMP.parse_riders(desc) == [rider]
    record = _record(actions=[{
        "name": "Proboscis", "action_type": "ACTION", "desc": desc,
        "attacks": [{
            "name": "Proboscis attack", "to_hit_mod": 5, "reach": 5,
            "damage_die_count": 1, "damage_die_type": "D6", "damage_bonus": 3,
            "damage_type": {"key": "piercing"},
        }],
    }])
    assert IMP.unmapped(record) == []
    assert IMP.map_attacks(record["actions"])[0]["riders"] == [rider]


def test_an_attach_with_unmodelled_extra_clauses_is_a_gap() -> None:
    """Darkmantle 的附着还带覆盖/窒息等从句：整条不半解析，记缺口。"""

    desc = (
        "Melee Attack Roll: +5, reach 5 ft. 6 (1d6 + 3) Bludgeoning damage, and the "
        "darkmantle attaches to the target. If the target is a Medium or smaller "
        "creature and the darkmantle had Advantage on the attack roll, it covers "
        "the target, which has the Blinded condition and is suffocating while the "
        "darkmantle is attached in this way."
    )

    assert IMP.parse_riders(desc) == []
    record = _record(actions=[{
        "name": "Crush", "action_type": "ACTION", "desc": desc,
        "attacks": [{
            "name": "Crush attack", "to_hit_mod": 5, "reach": 5,
            "damage_die_count": 1, "damage_die_type": "D6", "damage_bonus": 3,
            "damage_type": {"key": "bludgeoning"},
        }],
    }])
    assert IMP.unmapped(record) == ["Crush (rider)"]


def test_a_save_action_with_a_grappled_precondition_is_left_alone() -> None:
    """Behir 的 Swallow：目标必须已被擒抱，不能当成无条件豁免（此前被误读）。"""

    action = {
        "name": "Swallow", "action_type": "BONUS_ACTION",
        "desc": (
            "Dexterity Saving Throw: DC 18, one Large or smaller creature Grappled "
            "by the behir (the behir can have only one creature swallowed at a "
            "time). Failure: The behir swallows the target, which is no longer "
            "Grappled. While swallowed, a creature has the Blinded and Restrained "
            "conditions, and takes 21 (6d6) Acid damage at the start of each of the "
            "behir's turns."
        ),
    }

    assert IMP.parse_save_action(action) is None
    assert IMP.unmapped(_record(actions=[action])) == [
        "Swallow (Bonus Action: save)",
    ]


def test_complete_swallow_actions_parse_without_a_gap() -> None:
    """S0-MM19：完整的 Swallow 整段解析；缺句版本仍留给缺口账本。"""

    behir = {
        "name": "Swallow", "action_type": "BONUS_ACTION",
        "desc": (
            "Dexterity Saving Throw: DC 18, one Large or smaller creature Grappled "
            "by the behir (the behir can have only one creature swallowed at a "
            "time). Failure: The behir swallows the target, which is no longer "
            "Grappled. While swallowed, a creature has the Blinded and Restrained "
            "conditions, has Cover|XPHB|Total Cover against attacks and other "
            "effects outside the behir, and takes 21 (6d6) Acid damage at the "
            "start of each of the behir's turns. If the behir takes 30 damage or "
            "more on a single turn from the swallowed creature, the behir must "
            "succeed on a DC 14 Constitution saving throw at the end of that turn "
            "or regurgitate the creature, which falls in a space within 10 feet "
            "of the behir and has the Prone condition. If the behir dies, a "
            "swallowed creature is no longer Restrained and can escape from the "
            "corpse by using 15 feet of movement, exiting Prone."
        ),
    }
    parsed = IMP.parse_swallow_action(behir)
    assert parsed is not None
    assert parsed["kind"] == "swallow"
    assert parsed["ability"] == "dex" and parsed["dc"] == 18
    assert parsed["capacity"] == 1
    assert parsed["tick"] == [{"dice": "6d6", "type": "acid"}]
    assert parsed["tick_at"] == "swallower_turn_start"
    assert parsed["damage_threshold"] == 30
    assert parsed["regurgitate_save"] == {"ability": "con", "dc": 14}
    assert parsed["regurgitate_distance_ft"] == 10
    assert parsed["corpse_escape_movement_ft"] == 15
    assert IMP.unmapped(_record(actions=[behir])) == []

    frog = {
        "name": "Swallow", "action_type": "ACTION",
        "desc": (
            "The frog swallows a Small or smaller target it is grappling. While "
            "swallowed, the target isn't Grappled but has the Blinded and "
            "Restrained conditions, and it has Cover|XPHB|Total Cover against "
            "attacks and other effects outside the frog. While swallowing the "
            "target, the frog can't use Bite, and if the frog dies, the swallowed "
            "target is no longer Restrained and can escape from the corpse using "
            "5 feet of movement, exiting with the Prone condition. At the end of "
            "the frog's next turn, the swallowed target takes 5 (2d4) Acid "
            "damage. If that damage doesn't kill it, the frog disgorges it, "
            "causing it to exit Prone."
        ),
    }
    parsed_frog = IMP.parse_swallow_action(frog, [{"id": "bite-0", "name": "Bite"}])
    assert parsed_frog is not None
    assert parsed_frog["max_target_size"] == "small"
    assert parsed_frog["tick_at"] == "swallower_next_turn_end"
    assert parsed_frog["tick_once"] is True
    assert parsed_frog["disgorge_after_tick"] is True
    assert parsed_frog["blocks_attack"] == "bite-0"
    # 少一句就不是同一份规则：整条不解析，不能半吞。
    broken = {**frog, "desc": frog["desc"].split(" If that damage")[0]}
    assert IMP.parse_swallow_action(
        broken, [{"id": "bite-0", "name": "Bite"}],
    ) is None


def test_a_bonus_action_save_still_reports_its_unmodelled_rider_gap() -> None:
    """附赠动作解析成 save action 后也要走 `_claimed_rider_gap`，不能混成零缺口。"""

    action = {
        "name": "Crush", "action_type": "BONUS_ACTION",
        "desc": (
            "Strength Saving Throw: DC 13, one Medium or smaller creature. "
            "Failure: 7 (2d6) Bludgeoning damage, and the target has the "
            "Grappled condition (escape DC 12). While Grappled, the target "
            "can't regain Hit Points."
        ),
    }

    assert IMP.parse_save_action(action) is not None
    assert IMP.unmapped(_record(actions=[action])) == ["Crush (rider)"]


def test_a_grappled_rider_with_escape_is_a_grapple_not_a_plain_condition() -> None:
    """带挣脱难度的 grappled 必须写成 kind:"grapple"，否则 rider 契约会整批拒绝。"""

    riders = IMP.parse_riders(
        "Melee Attack Roll: +6, reach 10 ft. 12 (2d8 + 3) Piercing damage, and the "
        "target has the Grappled condition (escape DC 13)."
    )

    assert riders and riders[0]["kind"] == "grapple"
    assert riders[0]["escape_dc"] == 13


def _spellcasting_desc(header: str, *buckets: str) -> str:
    return "\n".join([header, *buckets])


def test_a_spellcasting_action_parses_header_buckets_and_limits() -> None:
    row = IMP.parse_spellcasting_action({
        "action_type": "ACTION", "name": "Spellcasting",
        "desc": _spellcasting_desc(
            "The priest casts one of the following spells, requiring no Material "
            "components and using Wisdom as the spellcasting ability "
            "(spell save DC 13, +5 to hit with spell attacks):",
            "- **At Will:** Light, Thaumaturgy",
            "- **1/Day Each:** Spirit Guardians",
            "- **2/Day Each:** Bless",
            "- **1/Day:** Command",
        ),
    })
    assert row is not None
    assert row["id"] == "spellcasting" and row["kind"] == "spellcasting"
    assert row["cost"] == "action" and row["requires_components"] is True
    assert row["ability"] == "wis"
    assert row["save_dc"] == 13 and row["attack_bonus"] == 5
    assert row["spells"] == [
        {"spell": "light"},
        {"spell": "thaumaturgy"},
        {"spell": "spirit_guardians", "usage_limits": {"per_day": 1}},
        {"spell": "bless", "usage_limits": {"per_day": 2}},
        {"spell": "command", "usage_limits": {"per_day": 1}},
    ]


def test_spellcasting_without_dc_and_without_components_keeps_them_absent() -> None:
    row = IMP.parse_spellcasting_action({
        "action_type": "ACTION", "name": "Spellcasting",
        "desc": _spellcasting_desc(
            "The owl casts one of the following spells, requiring no spell components "
            "and using Wisdom as the spellcasting ability:",
            "- **At Will:** Detect Magic",
        ),
    })
    assert row is not None
    assert row["requires_components"] is False
    assert "save_dc" not in row and "attack_bonus" not in row
    assert row["spells"] == [{"spell": "detect_magic"}]


def test_spellcasting_accepts_an_empty_at_will_bucket_and_omitted_the() -> None:
    header = (
        "The planetar casts one of the following spells, requiring no Material "
        "components and using Charisma as spellcasting ability (spell save DC 20):"
    )
    row = IMP.parse_spellcasting_action({
        "action_type": "ACTION", "name": "Spellcasting",
        "desc": _spellcasting_desc(
            header, "- **At Will:**", "- **1/Day Each:** Commune, Raise Dead",
        ),
    })
    assert row is not None
    assert row["ability"] == "cha" and row["save_dc"] == 20
    assert [entry["spell"] for entry in row["spells"]] == ["commune", "raise_dead"]


@pytest.mark.parametrize("desc", [
    _spellcasting_desc(
        "The x casts one of the following spells and using Wisdom as the spellcasting ability:",
        "- **At Will:** Light",
    ),
    _spellcasting_desc(
        "The x casts one of the following spells, using Wisdom as the spellcasting ability:",
        "- **At Will:** Wishful Thinking",
    ),
    _spellcasting_desc(
        "The x casts one of the following spells, using Wisdom as the spellcasting ability:",
        "- **3/Turn:** Light",
    ),
    _spellcasting_desc(
        "The x casts one of the following spells, using Luck as the spellcasting ability:",
        "- **At Will:** Light",
    ),
    _spellcasting_desc(
        "The x casts one of the following spells, using Wisdom as the spellcasting ability:",
        "Spell lists: Light",
    ),
])
def test_spellcasting_fails_closed_on_unknown_shapes_or_spells(desc: str) -> None:
    assert IMP.parse_spellcasting_action({
        "action_type": "ACTION", "name": "Spellcasting", "desc": desc,
    }) is None


def test_spellcasting_rejects_a_shared_non_each_bucket_with_several_spells() -> None:
    desc = _spellcasting_desc(
        "The x casts one of the following spells, using Wisdom as the "
        "spellcasting ability:",
        "- **1/Day:** Command, Bless",
    )
    action = {"action_type": "ACTION", "name": "Spellcasting", "desc": desc}

    assert IMP.parse_spellcasting_action(action) is None
    # 读不懂的桶整条记缺口，而不是把共享池拆成每法术各 1 次。
    assert IMP.unmapped({"name": "X", "size": "Medium", "actions": [action]}) == [
        "Spellcasting",
    ]


def test_spellcasting_is_mapped_for_gaps_and_other_named_casts_stay_gaps() -> None:
    casting = {
        "action_type": "ACTION", "name": "Spellcasting",
        "desc": _spellcasting_desc(
            "The druid casts one of the following spells, using Wisdom as the "
            "spellcasting ability:",
            "- **At Will:** Druidcraft, Entangle",
        ),
    }
    assert IMP.unmapped({"name": "Druid", "size": "Medium", "actions": [casting]}) == []
    hellfire = {
        "action_type": "ACTION", "name": "Hellfire Spellcasting",
        "desc": "The pit fiend casts Fireball twice.",
    }
    assert IMP.unmapped({"name": "Fiend", "size": "Large", "actions": [hellfire]}) == [
        "Hellfire Spellcasting",
    ]
    assert IMP.DEFAULT_CR_MAX == 30.0
    assert IMP.CR_MAX == 30.0

# ---------------------------------------------------------------------------
# S0-MM13: CR<=5 traits — passive closed set and generated ability_rules
# ---------------------------------------------------------------------------

_PASSIVE_TRAIT_NAMES = {
    "tunneler": "Tunneler",
    "standing_leap": "Standing Leap",
    "running_leap": "Running Leap",
    "jumper": "Jumper",
    "beast_of_burden": "Beast of Burden",
    "earth_glide": "Earth Glide",
    "air_form": "Air Form",
    "fire_form": "Fire Form",
    "compression": "Compression",
    "ice_walk": "Ice Walk",
    "limited_amphibiousness": "Limited Amphibiousness",
    "siege_monster": "Siege Monster",
    "water_susceptibility": "Water Susceptibility",
    "speak_with_beasts_and_plants": "Speak with Beasts and Plants",
    "sense_magic": "Sense Magic",
    "training": "Training",
    "shielded_mind": "Shielded Mind",
    "telepathic_bond": "Telepathic Bond",
    "treasure_sense": "Treasure Sense",
    "iron_scent": "Iron Scent",
    "draconic_origin": "Draconic Origin",
    "confer_fire_resistance": "Confer Fire Resistance",
    "ethereal_sight": "Ethereal Sight",
    "shark_telepathy": "Shark Telepathy",
    "vampiric_connection": "Vampiric Connection",
    "mimicry": "Mimicry",
    "soul_bag": "Soul Bag",
    "vampire_weakness": "Vampire Weakness",
    "troll_spawn": "Troll Spawn",
    "immutable_form": "Immutable Form",
    "diabolical_restoration": "Diabolical Restoration",
    "demonic_restoration": "Demonic Restoration",
    "eldritch_restoration": "Eldritch Restoration",
    "exalted_restoration": "Exalted Restoration",
    "elemental_restoration": "Elemental Restoration",
    "fiendish_restoration": "Fiendish Restoration",
    "hellish_restoration": "Hellish Restoration",
}


@pytest.mark.parametrize(("trait_id", "printed"), sorted(_PASSIVE_TRAIT_NAMES.items()))
def test_the_passive_trait_set_is_recognized_by_printed_name(
    trait_id: str, printed: str,
) -> None:
    assert IMP._TRAIT_IDS[printed.lower()] == trait_id
    assert trait_id in IMP.PASSIVE_TRAITS
    assert IMP.map_traits([{"name": printed}]) == [{
        "id": trait_id, "name": printed, "settles": False,
    }]


def _trait(name: str, desc: str) -> dict:
    return {"name": name, "desc": desc}


def test_agile_maps_singular_and_plural_wording_and_fails_closed() -> None:
    for text in (
        "The deer doesn't provoke an Opportunity Attack when it moves out of "
        "an enemy's reach.",
        "The rat doesn't provoke Opportunity Attacks when it moves out of an "
        "enemy's reach.",
    ):
        assert IMP.parse_trait_ability_rules(_trait("Agile", text)) == [{
            "id": "agile", "name": "Agile", "text": text, "trigger": "passive",
            "effects": [{"modifier": {"opportunity_attacks": "none"}}],
        }]
    broken = "The deer doesn't provoke Opportunity Attacks."
    assert IMP.parse_trait_ability_rules(_trait("Agile", broken)) == []
    assert IMP.unmapped(_record(traits=[_trait("Agile", broken)])) == ["Agile"]


_DEATH_BURST_TEXT = (
    "The mephit explodes when it dies. {ability} Saving Throw: DC {dc}, each "
    "creature in a {radius}-foot Emanation originating from the mephit. "
    "Failure: {average} ({dice}) {damage_type} damage. Success: Half damage."
)


@pytest.mark.parametrize(
    ("ability", "dc", "radius", "average", "dice", "damage_type", "expected"),
    [
        ("Dexterity", 10, 5, 5, "2d4", "Bludgeoning", ("dex", 10, 5, "2d4", "bludgeoning")),
        ("Constitution", 10, 5, 5, "2d4", "Cold", ("con", 10, 5, "2d4", "cold")),
        ("Dexterity", 11, 5, 7, "2d6", "Fire", ("dex", 11, 5, "2d6", "fire")),
        ("Dexterity", 10, 5, 5, "2d4", "Fire", ("dex", 10, 5, "2d4", "fire")),
        ("Dexterity", 11, 10, 7, "2d6", "Fire", ("dex", 11, 10, "2d6", "fire")),
    ],
)
def test_death_burst_reads_every_printed_field(
    ability: str, dc: int, radius: int, average: int, dice: str,
    damage_type: str, expected: tuple,
) -> None:
    text = _DEATH_BURST_TEXT.format(
        ability=ability, dc=dc, radius=radius, average=average, dice=dice,
        damage_type=damage_type,
    )
    save_ability, expected_dc, expected_radius, expected_dice, expected_type = expected
    assert IMP.parse_trait_ability_rules(_trait("Death Burst", text)) == [{
        "id": "death_burst", "name": "Death Burst", "text": text,
        "trigger": "on_death", "targets": {"within_ft": expected_radius},
        "effects": [{
            "gate": {"save": {"ability": save_ability, "dc": expected_dc}},
            "damage": {
                "dice": expected_dice, "type": expected_type,
                "half_on_success": True,
            },
        }],
    }]


@pytest.mark.parametrize("text", [
    # Missing the Success half: not the closed Death Burst shape.
    "The mephit explodes when it dies. Dexterity Saving Throw: DC 10, each "
    "creature in a 5-foot Emanation originating from the mephit. Failure: "
    "5 (2d4) Bludgeoning damage.",
    # Unknown ability.
    "The mephit explodes when it dies. Luck Saving Throw: DC 10, each "
    "creature in a 5-foot Emanation originating from the mephit. Failure: "
    "5 (2d4) Bludgeoning damage. Success: Half damage.",
    # Radius outside the ability_rules contract.
    "The mephit explodes when it dies. Dexterity Saving Throw: DC 10, each "
    "creature in a 2-foot Emanation originating from the mephit. Failure: "
    "5 (2d4) Bludgeoning damage. Success: Half damage.",
    # Unknown damage type.
    "The mephit explodes when it dies. Dexterity Saving Throw: DC 10, each "
    "creature in a 5-foot Emanation originating from the mephit. Failure: "
    "5 (2d4) Sonic damage. Success: Half damage.",
])
def test_death_burst_leaves_a_gap_when_any_field_is_unreadable(text: str) -> None:
    assert IMP.parse_trait_ability_rules(_trait("Death Burst", text)) == []
    assert IMP.unmapped(
        _record(traits=[_trait("Death Burst", text)]),
    ) == ["Death Burst"]


def test_undead_fortitude_reads_the_dynamic_dc_and_exclusions() -> None:
    text = (
        "If damage reduces the zombie to 0 Hit Points, it makes a Constitution "
        "saving throw (DC 5 plus the damage taken) unless the damage is Radiant "
        "or from a Critical Hit. On a successful save, the zombie drops to 1 "
        "Hit Point instead."
    )
    assert IMP.parse_trait_ability_rules(_trait("Undead Fortitude", text)) == [{
        "id": "undead_fortitude", "name": "Undead Fortitude", "text": text,
        "trigger": "on_reduced_to_0",
        "when": {"damage_type_not": ["radiant"], "not_from_critical": True},
        "effects": [{
            "gate": {"save": {
                "ability": "con",
                "dc": {"base": 5, "plus_damage_taken": True},
            }},
            "revive": {},
        }],
    }]
    broken = text.replace("unless the damage is Radiant or from a Critical Hit. ", "")
    assert IMP.parse_trait_ability_rules(_trait("Undead Fortitude", broken)) == []
    assert IMP.unmapped(_record(traits=[_trait("Undead Fortitude", broken)])) == [
        "Undead Fortitude",
    ]


def test_bloodied_fury_reads_both_wordings_and_fails_closed() -> None:
    cases = (
        (
            "While Bloodied, the boar has Advantage on attack rolls.",
            {"roll": "attack", "requires": ["bloodied"]},
        ),
        (
            "The boar has Advantage on melee attack rolls while it is Bloodied.",
            {"roll": "attack", "attack_kind": "melee", "requires": ["bloodied"]},
        ),
        (
            "While Bloodied, the archer has Advantage on ranged attack rolls.",
            {"roll": "attack", "attack_kind": "ranged", "requires": ["bloodied"]},
        ),
    )
    for text, when in cases:
        assert IMP.parse_trait_ability_rules(_trait("Bloodied Fury", text)) == [{
            "id": "bloodied_fury", "name": "Bloodied Fury", "text": text,
            "trigger": "passive",
            "when": when,
            "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
        }]
    # Frenzy wording grants saves too and must not be read as Fury.
    frenzy_text = (
        "While Bloodied, the berserker has Advantage on attack rolls and "
        "saving throws."
    )
    assert IMP.parse_trait_ability_rules(_trait("Bloodied Fury", frenzy_text)) == []


def test_bloodied_frenzy_expands_to_attack_and_save_passives() -> None:
    text = (
        "While Bloodied, the berserker has Advantage on attack rolls and "
        "saving throws."
    )
    rules = IMP.parse_trait_ability_rules(_trait("Bloodied Frenzy", text))
    assert [rule["id"] for rule in rules] == [
        "bloodied_frenzy_attack", "bloodied_frenzy_save",
    ]
    assert [rule["when"] for rule in rules] == [
        {"roll": "attack", "requires": ["bloodied"]},
        {"roll": "save", "requires": ["bloodied"]},
    ]
    for rule in rules:
        assert rule["name"] == "Bloodied Frenzy"
        assert rule["text"] == text
        assert rule["trigger"] == "passive"
        assert rule["effects"] == [
            {"modifier": {"roll": {"mode": "advantage"}}},
        ]
    assert IMP.parse_trait_ability_rules(
        _trait("Bloodied Frenzy", "While Bloodied, the berserker is angry."),
    ) == []


def test_generated_trait_rules_are_written_to_ability_rules_not_traits() -> None:
    record = _record(traits=[
        _trait("Agile", "The deer doesn't provoke an Attack of Opportunity."),
        _trait("Bloodied Fury", "While Bloodied, the boar has Advantage on attack rolls."),
        _trait("Jumper", "The cat's jump distance uses Dexterity."),
    ])
    assert IMP.unmapped(record) == ["Agile"]
    entry = IMP.map_record(record)
    assert [row["id"] for row in entry["traits"]] == ["jumper"]
    assert [rule["id"] for rule in entry["ability_rules"]] == ["bloodied_fury"]
    assert "ability_rules" not in IMP.map_record(_record())


def test_generated_trait_rules_pass_the_ability_rule_contract() -> None:
    from src.rulesets.dnd2024.abilities.schema import validate_ability_rules
    from src.rulesets.dnd2024.character.primitives import DAMAGE_TYPES
    from src.rulesets.dnd2024.combat.effect_items import validate_effect_item
    from src.rulesets.dnd2024.combat.primitives import validate_statblock_text

    traits = [
        _trait("Agile", "The deer doesn't provoke an Opportunity Attack when "
                       "it moves out of an enemy's reach."),
        _trait("Death Burst", _DEATH_BURST_TEXT.format(
            ability="Dexterity", dc=10, radius=5, average=5, dice="2d4",
            damage_type="Bludgeoning",
        )),
        _trait("Undead Fortitude", (
            "If damage reduces the zombie to 0 Hit Points, it makes a "
            "Constitution saving throw (DC 5 plus the damage taken) unless "
            "the damage is Radiant or from a Critical Hit. On a successful "
            "save, the zombie drops to 1 Hit Point instead."
        )),
        _trait("Bloodied Fury", "While Bloodied, the boar has Advantage on attack rolls."),
        _trait("Bloodied Frenzy", (
            "While Bloodied, the berserker has Advantage on attack rolls and "
            "saving throws."
        )),
    ]
    entry = IMP.map_record(_record(traits=traits))
    assert [rule["id"] for rule in entry["ability_rules"]] == [
        "agile", "death_burst", "undead_fortitude", "bloodied_fury",
        "bloodied_frenzy_attack", "bloodied_frenzy_save",
    ]
    validate_ability_rules(
        entry, validate_effect=validate_effect_item,
        validate_text=validate_statblock_text, damage_types=DAMAGE_TYPES,
        label="probe",
    )

# ---------------------------------------------------------------------------
# 传奇动作（LA-S0）：30 只/82 条/41 锁元数据与闭集 effect
# ---------------------------------------------------------------------------

def _la_action(name: str, desc: str, *, cost: int | None = 1, **extra) -> dict:
    row: dict = {"name": name, "desc": desc, "action_type": "LEGENDARY_ACTION"}
    if cost is not None:
        row["legendary_action_cost"] = cost
    row.update(extra)
    return row


def test_legendary_uses_table_is_explicit_30_entries_of_three() -> None:
    assert len(IMP.LEGENDARY_ACTION_USES) == 30
    assert set(IMP.LEGENDARY_ACTION_USES.values()) == {3}
    assert IMP.LEGENDARY_ACTION_USES["srd-2024_unicorn"] == 3
    assert IMP.LEGENDARY_ACTION_USES["srd-2024_adult-red-dragon"] == 3


def test_legendary_actions_map_attack_shapes_locks_and_uses() -> None:
    record = _record(
        key="srd-2024_unicorn",
        actions=[
            {"name": "Horn", "action_type": "ACTION",
             "desc": "Melee Attack Roll: +5, reach 5 ft. Hit: 7 (1d8 + 3) Piercing damage."},
            _la_action(
                "Charging Horn",
                "The unicorn moves up to half its Speed without provoking Opportunity "
                "Attacks, and it makes one Horn attack.",
            ),
            _la_action(
                "Long Lash",
                "The unicorn makes one Horn attack. The unicorn can't take this action "
                "again until the start of its next turn.",
            ),
        ],
    )
    assert IMP.unmapped(record) == []
    entry = IMP.map_record(record)
    assert entry["legendary_action_uses"] == 3
    rows = entry["legendary_actions"]
    assert [row["id"] for row in rows] == ["charging-horn", "long-lash"]
    assert rows[0]["effect"] == {
        "kind": "attack", "attack_ids": ["horn-0"],
        "displacement": {"kind": "move", "fraction": "half", "provokes": False},
    }
    assert "option_limit" not in rows[0]
    assert rows[1]["effect"] == {"kind": "attack", "attack_ids": ["horn-0"]}
    assert rows[1]["option_limit"] == "until_owner_turn_start"
    # Description keeps the printed lock sentence.
    assert rows[1]["description"].endswith("start of its next turn.")


def test_legendary_lock_with_failure_or_success_prefix_is_stripped() -> None:
    work = "The tentacle makes one Tentacle attack."
    lock = "Failure or Success: The kraken can't take this action again until the start of its next turn."
    rows = IMP.parse_legendary_actions(
        _record(actions=[_la_action("Tentacle Lash", f"{work} {lock}")]),
        [{"id": "tentacle-0", "name": "Tentacle"}],
    )
    assert len(rows) == 1
    assert rows[0]["option_limit"] == "until_owner_turn_start"
    assert rows[0]["description"] == f"{work} {lock}"
    assert rows[0]["effect"] == {"kind": "attack", "attack_ids": ["tentacle-0"]}


def test_legendary_attack_displacement_and_choice_shapes() -> None:
    attacks = [
        {"id": "rend-0", "name": "Rend"},
        {"id": "claw-0", "name": "Claw"},
        {"id": "tail-0", "name": "Tail"},
        {"id": "fist-0", "name": "Rotting Fist"},
        {"id": "energy-0", "name": "Channel Negative Energy"},
        {"id": "claw-2", "name": "Claw"},
    ]
    record = _record()
    pounce = IMP.parse_legendary_effect(
        "The dragon moves up to half its Speed, and it makes one Rend attack.",
        record, attacks,
    )
    assert pounce == {
        "kind": "attack", "attack_ids": ["rend-0"],
        "displacement": {"kind": "move", "fraction": "half", "provokes": True},
    }
    prowl = IMP.parse_legendary_effect(
        "The sphinx can teleport up to 30 feet to an unoccupied space it can see, "
        "and it makes one Claw attack.",
        record, attacks,
    )
    assert prowl == {
        "kind": "attack", "attack_ids": ["claw-0"],
        "displacement": {"kind": "teleport", "up_to_ft": 30},
    }
    lash = IMP.parse_legendary_effect(
        "The aboleth makes one Rend attack.", record, attacks,
    )
    assert lash == {"kind": "attack", "attack_ids": ["rend-0"]}
    choice = IMP.parse_legendary_effect(
        "The mummy makes one Rotting Fist or Channel Negative Energy attack.",
        record, attacks,
    )
    assert choice == {
        "kind": "attack", "attack_ids": ["fist-0", "energy-0"],
    }
    missing_choice = IMP.parse_legendary_effect(
        "The mummy makes one Rotting Fist or Ghost attack.", record, attacks,
    )
    assert missing_choice == {"kind": "not_automated"}
    assert IMP.parse_legendary_effect(
        "The dragon moves up to half its Speed, and it makes one Ghost attack.",
        record, attacks,
    ) == {"kind": "not_automated"}


def test_legendary_spellcasting_copies_printed_numbers_and_rejects_composites() -> None:
    record = _record(actions=[{
        "name": "Spellcasting", "action_type": "ACTION",
        "desc": _spellcasting_desc(
            "The dragon casts one of the following spells, requiring no Material "
            "components and using Charisma as the spellcasting ability "
            "(spell save DC 17, +9 to hit with spell attacks):",
            "- **At Will:** Fear, Command, Scorching Ray",
        ),
    }])
    copied = IMP.parse_legendary_effect(
        "The dragon uses Spellcasting to cast Command (level 2 version).",
        record, [],
    )
    assert copied == {
        "kind": "spellcasting", "spell": "command", "ability": "cha",
        "save_dc": 17, "attack_bonus": 9, "requires_components": True,
        "slot_level": 2,
    }
    inline_white = IMP.parse_legendary_effect(
        "The dragon casts Fear, requiring no Material components and using Charisma "
        "as the spellcasting ability (spell save DC 14).",
        _record(), [],
    )
    assert inline_white == {
        "kind": "spellcasting", "spell": "fear", "ability": "cha",
        "save_dc": 14, "requires_components": True,
    }
    inline_vampire = IMP.parse_legendary_effect(
        "The vampire casts Command, requiring no spell components and using "
        "Charisma as the spellcasting ability (spell save DC 17).",
        _record(), [],
    )
    assert inline_vampire == {
        "kind": "spellcasting", "spell": "command", "ability": "cha",
        "save_dc": 17, "requires_components": False,
    }
    same = IMP.parse_legendary_effect(
        "The lich casts Fear, using the same spellcasting ability as Spellcasting.",
        _record(actions=[{
            "name": "Spellcasting", "action_type": "ACTION",
            "desc": _spellcasting_desc(
                "The lich casts one of the following spells, using Intelligence "
                "as the spellcasting ability (spell save DC 20):",
                "- **At Will:** Fear",
            ),
        }]),
        [],
    )
    assert same == {
        "kind": "spellcasting", "spell": "fear", "ability": "int", "save_dc": 20,
        "requires_components": True,
    }
    composite = IMP.parse_legendary_effect(
        "The dragon uses Spellcasting to cast Invisibility on itself, and it can "
        "fly up to half its Fly Speed.",
        record, [],
    )
    assert composite == {
        "kind": "spellcasting", "spell": "invisibility", "ability": "cha",
        "save_dc": 17, "attack_bonus": 9, "requires_components": True,
        "target_scope": "self",
        "displacement": {"kind": "move", "fraction": "half", "provokes": True},
    }
    unknown = IMP.parse_legendary_effect(
        "The dragon uses Spellcasting to cast Wishful Thinking.", record, [],
    )
    assert unknown == {"kind": "not_automated"}


def test_legendary_save_effect_requires_full_consumption() -> None:
    work = (
        "Constitution Saving Throw: DC 17, each creature in a 20-foot-radius "
        "Sphere [Area of Effect]|XPHB|Sphere centered on a point the dragon can "
        "see within 90 feet. Failure: 10 (3d6) Thunder damage, and the target "
        "has the Deafened condition until the end of its next turn."
    )
    effect = IMP.parse_legendary_effect(work, _record(), [])
    assert effect == {
        "kind": "save_action", "ability": "con", "dc": 17,
        "on_fail": [
            {"damage": [{"dice": "3d6", "type": "thunder"}]},
            {"condition": "deafened", "duration": "target_turn_end"},
        ],
        "area": {"shape": "sphere", "size_ft": 20},
        "range_ft": 90, "requires_sight": True,
    }
    # C3：Cold Gale 的"伤害 + 推离 + 半伤"有完整表达，落成带区域/推离的结果行。
    complex_work = (
        "Dexterity Saving Throw: DC 19, each creature in a 60-foot-long, "
        "10-foot-wide Line. Failure: 14 (4d6) Cold damage, and the target is "
        "pushed up to 30 feet straight away from the dragon. Success: Half "
        "damage only."
    )
    assert IMP.parse_legendary_effect(complex_work, _record(), []) == {
        "kind": "save_action", "ability": "dex", "dc": 19,
        "on_fail": [
            {"damage": [{"dice": "4d6", "type": "cold"}]},
            {"push": 30},
        ],
        "on_success": [{"damage": [{"dice": "2d6", "type": "cold"}]}],
        "area": {"shape": "line", "size_ft": 60, "width_ft": 10},
    }
    # A rider no condition-effect entry can express is still not half-imported.
    unknown_rider = (
        "Dexterity Saving Throw: DC 19, one creature the dragon can see within "
        "60 feet. Failure: 10 (3d6) Fire damage, and the target is turned inside out."
    )
    assert IMP.parse_legendary_effect(unknown_rider, _record(), []) == {
        "kind": "not_automated",
    }


def test_legendary_metadata_gap_keeps_malformed_row_as_gap() -> None:
    record = _record(actions=[_la_action("Bad Row", "The probe makes one attack.", cost=None)])
    assert IMP.unmapped(record) == ["Bad Row (Legendary Action)"]
    # Unknown creature key with legendary actions fails loud rather than
    # defaulting uses to 3.
    without_uses = _record(actions=[_la_action("Lash", "The probe makes one attack.")])
    with pytest.raises(ValueError) as caught:
        IMP.map_record(without_uses)
    assert "legendary action uses" in str(caught.value)


# ---------------------------------------------------------------------------
# S0-MM14：四种龙息（两阶段失败 / 条件效果 / 推倒）
# ---------------------------------------------------------------------------

_SLEEP_BREATH_DESC = (
    "Constitution Saving Throw: DC 15, each creature in a 30-foot Cone. "
    "Failure: The target has the Incapacitated condition until the end of its next turn, "
    "at which point it repeats the save. Second Failure The target has the Unconscious "
    "condition for 10 minutes. This effect ends for the target if it takes damage or a "
    "creature within 5 feet of it takes an action to wake it."
)
_PARALYZING_BREATH_DESC = (
    "Constitution Saving Throw: DC 15, each creature in a 30-foot Cone. "
    "First Failure The target has the Incapacitated condition until the end of its next turn, "
    "when it repeats the save. Second Failure The target has the Paralyzed condition, and it "
    "repeats the save at the end of each of its turns, ending the effect on itself on a "
    "success. After 1 minute, it succeeds automatically."
)
_SLOWING_BREATH_DESC = (
    "Constitution Saving Throw: DC 15, each creature in a 30-foot Cone. "
    "Failure: The target can't take Reactions; its Speed is halved; and it can take either an "
    "action or a Bonus Action on its turn, not both. This effect lasts until the end of its "
    "next turn."
)
_REPULSION_BREATH_DESC = (
    "Strength Saving Throw: DC 15, each creature in a 30-foot Cone. "
    "Failure: The target is pushed up to 40 feet straight away from the dragon and has the "
    "Prone condition."
)
_WEAKENING_BREATH_DESC = (
    "Strength Saving Throw: DC 17, each creature that isn't currently affected by this breath "
    "in a 30-foot Cone. Failure: The target has Disadvantage on Strength-based D20 Test and "
    "subtracts 3 (1d6) from its damage rolls. It repeats the save at the end of each of its "
    "turns, ending the effect on itself on a success. After 1 minute, it succeeds automatically."
)


def _breath_action(name: str, desc: str) -> dict:
    return {"name": name, "action_type": "ACTION", "desc": desc}


def test_sleep_breath_parses_into_a_two_stage_save_action() -> None:
    action = _breath_action("Sleep Breath", _SLEEP_BREATH_DESC)
    record = _record(actions=[action])

    assert IMP.unmapped(record) == []
    parsed = IMP.parse_save_action(action)
    assert parsed is not None
    assert (parsed["kind"], parsed["ability"], parsed["dc"]) == ("save_action", "con", 15)
    assert parsed["area"] == {"shape": "cone", "size_ft": 30}
    assert parsed["on_fail"] == [{
        "condition": {"code": "incapacitated"},
        "lifetime": {"duration": "target_turn_end", "ends_on_damage": True},
        "upkeep": {
            "repeat_save": "con",
            "repeat_fail": [{
                "condition": {"code": "unconscious"},
                "lifetime": {"duration": "10_minute", "ends_on_damage": True},
            }],
        },
    }]


def test_sleep_breath_keeps_a_one_minute_upgrade_short_spelling() -> None:
    action = _breath_action(
        "Sleep Breath", _SLEEP_BREATH_DESC.replace("10 minutes", "1 minute"),
    )
    parsed = IMP.parse_save_action(action)
    assert parsed is not None
    upgrade = parsed["on_fail"][0]["upkeep"]["repeat_fail"][0]
    assert upgrade["lifetime"]["duration"] == "1_minute"


def test_paralyzing_breath_parses_the_upgrade_with_its_own_repeat_save() -> None:
    action = _breath_action("Paralyzing Breath", _PARALYZING_BREATH_DESC)
    assert IMP.unmapped(_record(actions=[action])) == []
    parsed = IMP.parse_save_action(action)
    assert parsed is not None
    assert parsed["on_fail"] == [{
        "condition": {"code": "incapacitated"},
        "lifetime": {"duration": "target_turn_end"},
        "upkeep": {
            "repeat_save": "con",
            "repeat_fail": [{
                "condition": {"code": "paralyzed"},
                "lifetime": {"duration": "1_minute"},
                "upkeep": {"repeat_save": "con"},
            }],
        },
    }]


def test_slowing_breath_parses_the_source_bound_condition_effect() -> None:
    action = _breath_action("Slowing Breath", _SLOWING_BREATH_DESC)
    assert IMP.unmapped(_record(actions=[action])) == []
    parsed = IMP.parse_save_action(action)
    assert parsed is not None
    assert parsed["on_fail"] == [{
        "condition": {"code": "slowing_breath"},
        "lifetime": {"duration": "target_turn_end"},
    }]


def test_repulsion_breath_parses_push_and_prone() -> None:
    action = _breath_action("Repulsion Breath", _REPULSION_BREATH_DESC)
    assert IMP.unmapped(_record(actions=[action])) == []
    parsed = IMP.parse_save_action(action)
    assert parsed is not None
    assert parsed["ability"] == "str" and parsed["dc"] == 15
    assert parsed["on_fail"] == [
        {"push": 40},
        {"condition": "prone", "duration": "until_stand"},
    ]


def test_weakening_breath_parses_condition_and_target_exclusion() -> None:
    action = _breath_action("Weakening Breath", _WEAKENING_BREATH_DESC)
    assert IMP.unmapped(_record(actions=[action])) == []
    parsed = IMP.parse_save_action(action)
    assert parsed is not None
    assert parsed["ability"] == "str" and parsed["dc"] == 17
    assert parsed["area"] == {"shape": "cone", "size_ft": 30}
    assert parsed["exclude_conditions"] == [
        "weakening_breath_d4", "weakening_breath_d6", "weakening_breath_d10",
    ]
    assert parsed["on_fail"] == [{
        "condition": {"code": "weakening_breath_d6"},
        "lifetime": {"duration": "1_minute"},
        "upkeep": {"repeat_save": "str"},
    }]


@pytest.mark.parametrize(("sides", "flat", "code"), [
    (4, 2, "weakening_breath_d4"),
    (6, 3, "weakening_breath_d6"),
    (10, 5, "weakening_breath_d10"),
])
def test_weakening_breath_maps_age_dice_to_its_condition(
    sides: int, flat: int, code: str,
) -> None:
    text = _WEAKENING_BREATH_DESC.replace("3 (1d6)", f"{flat} (1d{sides})")
    parsed = IMP.parse_save_action(_breath_action("Weakening Breath", text))
    assert parsed is not None
    assert parsed["on_fail"][0]["condition"]["code"] == code


def test_weakening_breath_rejects_averages_other_dice_and_truncated_text() -> None:
    wrong_average = _WEAKENING_BREATH_DESC.replace("3 (1d6)", "4 (1d6)")
    assert IMP.parse_save_action(_breath_action("Weakening Breath", wrong_average)) is None
    wrong_die = _WEAKENING_BREATH_DESC.replace("3 (1d6)", "4 (1d8)")
    assert IMP.parse_save_action(_breath_action("Weakening Breath", wrong_die)) is None
    truncated = _WEAKENING_BREATH_DESC.replace(
        " After 1 minute, it succeeds automatically.", "",
    )
    assert IMP.parse_save_action(_breath_action("Weakening Breath", truncated)) is None


def test_a_partially_readable_breath_is_left_as_a_gap_not_half_imported() -> None:
    truncated = _SLEEP_BREATH_DESC.replace(
        " This effect ends for the target if it takes damage or a creature within 5 feet of "
        "it takes an action to wake it.", "",
    )
    action = _breath_action("Sleep Breath", truncated)
    assert IMP.parse_save_action(action) is None
    assert IMP.unmapped(_record(actions=[action])) == ["Sleep Breath"]


def test_a_malformed_breath_body_with_matching_head_is_refused() -> None:
    wrong_ability = _SLOWING_BREATH_DESC.replace(
        "Constitution Saving Throw", "Strength Saving Throw",
    )
    assert IMP.parse_save_action(_breath_action("Slowing Breath", wrong_ability)) is None
    wrong_upgrade = _SLEEP_BREATH_DESC.replace("Unconscious", "Paralyzed")
    assert IMP.parse_save_action(_breath_action("Sleep Breath", wrong_upgrade)) is None


def test_a_breath_with_a_usage_limit_is_left_as_a_gap() -> None:
    action = _breath_action("Sleep Breath", _SLEEP_BREATH_DESC)
    action["usage_limits"] = {"type": "RECHARGE_ON_ROLL", "param": 5}
    assert IMP.parse_save_action(action) is None
    assert IMP.unmapped(_record(actions=[action])) == ["Sleep Breath"]

    named = _breath_action("Slowing Breath (Recharge 5-6)", _SLOWING_BREATH_DESC)
    assert IMP.parse_save_action(named) is None


def test_mapped_breaths_keep_their_printed_name_and_text() -> None:
    action = _breath_action("Slowing Breath", _SLOWING_BREATH_DESC)
    mapped = IMP.map_actions([action], [])
    assert [row["id"] for row in mapped] == ["save-0"]
    assert mapped[0]["name"] == "Slowing Breath"
    assert mapped[0]["description"] == _SLOWING_BREATH_DESC


def test_dragon_rider_legendary_actions_parse_and_fail_closed() -> None:
    scorching = (
        "Dexterity Saving Throw: DC 16, one creature the dragon can see within 120 feet. "
        "Failure: 27 (6d8) Fire damage, and the target's Speed is halved until the end of "
        "its next turn."
    )
    parsed = IMP.parse_legendary_effect(scorching, _record(), [])
    assert parsed["kind"] == "save_action"
    assert parsed["on_fail"][1]["condition"]["code"] == "scorching_sands"
    wrong_ability = scorching.replace("Dexterity", "Constitution")
    assert IMP.parse_legendary_effect(wrong_ability, _record(), []) == {
        "kind": "not_automated",
    }
    truncated = scorching.replace(" until the end of its next turn", "")
    assert IMP.parse_legendary_effect(truncated, _record(), []) == {
        "kind": "not_automated",
    }
    cold_gale = (
        "Dexterity Saving Throw: DC 19, each creature in a 60-foot-long, 10-foot-wide Line. "
        "Failure: 14 (4d6) Cold damage, and the target is pushed up to 30 feet straight away "
        "from the dragon. Success: Half damage only."
    )
    assert IMP.parse_legendary_effect(cold_gale, _record(), [])["on_fail"] == [
        {"damage": [{"dice": "4d6", "type": "cold"}]},
        {"push": 30},
    ]
    missing_success = cold_gale.replace(" Success: Half damage only.", "")
    assert IMP.parse_legendary_effect(missing_success, _record(), []) == {
        "kind": "not_automated",
    }
    giggling = (
        "Charisma Saving Throw: DC 21, one creature the dragon can see within 120 feet. "
        "Failure: 31 (9d6) Psychic damage. Until the end of its next turn, the target "
        "rolls 1d8 whenever it makes an ability check or attack roll and subtracts the "
        "number rolled from the D20 Test."
    )
    assert IMP.parse_legendary_effect(giggling, _record(), [])["on_fail"][1] == {
        "condition": {"code": "giggling_magic_d8"},
        "lifetime": {"duration": "target_turn_end"},
    }
    wrong_die = giggling.replace("1d8", "1d10")
    assert IMP.parse_legendary_effect(wrong_die, _record(), []) == {
        "kind": "not_automated",
    }
    # Cloaked Flight needs the creature's Spellcasting action to copy its numbers.
    cloaked = (
        "The dragon uses Spellcasting to cast Invisibility on itself, and it can fly up "
        "to half its Fly Speed."
    )
    assert IMP.parse_legendary_effect(cloaked, _record(), []) == {
        "kind": "not_automated",
    }
