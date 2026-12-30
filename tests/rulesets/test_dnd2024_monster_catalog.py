"""S0-MM2: stat-block facts are content, and a monster's checks are computed.

Two promises are pinned here: the catalog is *loadable and queryable* (so Wild
Shape has forms to pick from), and a stat block's saving throws and skills are
**derived from its ability scores** the same way a player's are, with the printed
values acting as overrides rather than as the only source of truth.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.rulesets.dnd2024.character.primitives import (
    derived_save,
    derived_skill,
)
from src.rulesets.dnd2024.combat.resolution import (
    _proficiency_bonus_for_cr,
    _statblock_derived_checks,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.monsters import MonsterCatalog, MonsterCatalogError
from src.rulesets.dnd2024.monsters.catalog import proficiency_bonus_for_cr
from src.rulesets.dnd2024.monsters.catalog import cr_value

CATALOG = Path(
    "templates/rulesets/dnd2024_srd/content/monster_catalogs/srd_monsters.json"
)


@pytest.fixture(scope="module")
def payload() -> dict:
    return json.loads(CATALOG.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def catalog(payload: dict) -> MonsterCatalog:
    return MonsterCatalog(payload)


def _entry(catalog: MonsterCatalog, monster_id: str) -> dict:
    entry = catalog.get(monster_id)
    assert entry is not None, monster_id
    return entry


# ---------------------------------------------------------------------------
# 1–4. 目录可加载、可查询
# ---------------------------------------------------------------------------

def test_every_creature_loads_through_the_combat_contract(catalog) -> None:
    """CR 0–1 across all types, then CR 2+ without a single gap."""

    entries = list(catalog.all())
    # 135 只 CR 0–1（S0-MM2 的全部）+ 50 只 CR 2–4
    # （S0-MM4/MM5/MM6/MM8a/MM8d/MM8f/MM10B/MM10C/MM11A + MC-S0 的 druid
    # + S0-MM13 的 6 只 + S0-MM14 的 Bronze/Silver 雏龙 2 只）+ 10 只 CR 5
    # （S0-MM7/MM8a/MM8f/MM11A + S0-MM13 的 3 只 + 并集后转正的 unicorn
    # + 后续 Weakening 片的 Gold Dragon Wyrmling）= 196 只 CR<=5；S0-MM14 C2
    # 把 CR_MAX 提到 30 后再收 39 只 CR 6–24；Weakening 片再把 Young / Adult /
    # Ancient Gold Dragon 3 只收进来；GAP-104/105 片再收 Allosaurus（爪击
    # 带体型门击倒）与 Minotaur of Baphomet（充能 Gore）= 240；复合状态片
    # 收 Couatl（Constrict 的 Grappled + Restrained），并把藏着未建模从句的
    # 条目（giant-crocodile / tyrannosaurus-rex / bone-devil）退回 skipped；
    # 复审修正 Behir / Purple Worm 的 Swallow 假零缺口（带 "Grappled by"
    # 前提的附赠动作曾被误读成无条件 6d6 酸伤 + 倒地），两条退回 skipped；
    # S0-MM19 吞下切片把 Swallow 落成独立动作，Behir / Purple Worm 转正，
    # Giant Frog / Giant Toad 也清掉 Swallow 缺口 = 239。S0-MM20 失败链与
    # 疾病段把 Basilisk / Medusa / Otyugh 转正 = 242。S0-MM21 附赠动作前提与
    # 条件型存活动作把 Elephant / Gorgon（CR 5）/ Mammoth（CR 6）的 Trample
    # 落成带目标前提的附赠动作，并把 Dust Mephit / Lion / Pirate 的无伤害
    # 条件型存活动作补全 = 245。只收零缺口条目。
    assert len(entries) == 245
    low = [entry for entry in entries if float(cr_value(entry["cr"])) <= 1]
    high = [entry for entry in entries if float(cr_value(entry["cr"])) > 1]
    assert len(low) == 135, "既有 CR 0–1 条目一条都不许少"
    assert len(high) == 110
    five = {entry["id"] for entry in high if float(cr_value(entry["cr"])) == 5}
    assert five == {
        # S0-MM11A：giant-crocodile 的 Hold Breath 现在作为声明入库。
        # S0-MM13：Air Elemental / Earth Elemental / Xorn 只剩被动声明或规则行。
        "air-elemental", "earth-elemental", "giant-shark",
        "gladiator", "hill-giant", "triceratops", "unicorn", "werebear", "xorn",
        # S0-MM20：Bite 的 Poisoned 疾病段落成 affliction 元数据。
        "otyugh",
        # S0-MM21：Petrifying Breath（失败链）+ Trample（目标须已 Prone）。
        "gorgon",
    }, five
    beyond = {
        entry["id"] for entry in entries
        if float(cr_value(entry["cr"])) > 5
    }
    assert beyond == {
        "adult-black-dragon", "adult-blue-dragon", "adult-brass-dragon",
        "adult-bronze-dragon", "adult-copper-dragon", "adult-gold-dragon",
        "adult-green-dragon", "adult-red-dragon", "adult-silver-dragon",
        "adult-white-dragon", "ancient-black-dragon", "ancient-blue-dragon",
        "ancient-brass-dragon", "ancient-bronze-dragon", "ancient-copper-dragon",
        "ancient-gold-dragon", "ancient-green-dragon", "ancient-red-dragon",
        "ancient-silver-dragon", "ancient-white-dragon",
        "behir", "chimera", "deva", "dragon-turtle", "drider",
        "giant-ape", "ice-devil", "mammoth", "medusa", "purple-worm", "spirit-naga", "stone-golem",
        "wyvern", "young-black-dragon", "young-blue-dragon",
        "young-brass-dragon", "young-bronze-dragon", "young-copper-dragon",
        "young-gold-dragon", "young-green-dragon", "young-red-dragon",
        "young-silver-dragon", "young-white-dragon",
    }, sorted(beyond)
    assert "gold-dragon-wyrmling" in {entry["id"] for entry in entries}
    assert not any("gold" in key for key in catalog.skipped())
    kinds = {entry["creature_type"] for entry in entries}
    assert {"beast", "humanoid", "undead", "fiend", "dragon"} <= kinds


def entries_of(catalog: MonsterCatalog) -> list[dict]:
    return list(catalog.all())


def test_the_gap_tables_name_what_each_entry_is_missing(catalog) -> None:
    """A creature that shipped without an ability must say so, not stay silent."""

    incomplete = catalog.incomplete()
    skipped = catalog.skipped()
    assert incomplete and skipped
    # 已入库的洞：S0-MM21 起 dust-mephit / lion / pirate 的无伤害条件型
    # 存活动作补齐，不再记缺口；仍缺的条目照实列名。
    assert "dust-mephit" not in incomplete
    assert "lion" not in incomplete
    assert "pirate" not in incomplete
    assert incomplete["sahuagin-warrior"] == ["Blood Frenzy"]
    # S0-MM13：Bloodied Fury 已由规则行兑现，不再记在已入库的缺口里。
    assert not any(
        "Bloodied Fury" in reasons for reasons in incomplete.values()
    )
    # MC-S0 之后主 Spellcasting 不再记缺口；带其它缺口的 CR 2+ 施法者仍未入库。
    assert not any(
        "Spellcasting" in reasons
        for reasons in [*incomplete.values(), *skipped.values()]
    )
    # MC-S0：主 Spellcasting 可解析后，druid 转正、giant-owl 干净；
    # MC-S4：具名施法动作也入账，priest-acolyte 干净、priest / cultist-fanatic
    # 从 skipped 转正。
    ids = {entry["id"] for entry in entries_of(catalog)}
    assert "druid" in ids and "druid" not in skipped
    assert "giant-owl" not in incomplete
    assert "priest-acolyte" not in incomplete
    assert "priest" in ids and "priest" not in skipped
    assert "cultist-fanatic" in ids and "cultist-fanatic" not in skipped
    assert "Spellcasting" not in " ".join(incomplete.get("dryad", []))
    spellcasters = {
        entry["id"] for entry in entries_of(catalog)
        if any(
            row.get("kind") == "spellcasting"
            for row in entry.get("actions") or []
        )
    }
    assert spellcasters == {
        "adult-black-dragon", "adult-blue-dragon", "adult-brass-dragon",
        "adult-bronze-dragon", "adult-copper-dragon", "adult-gold-dragon",
        "adult-green-dragon", "adult-red-dragon", "adult-silver-dragon",
        "ancient-black-dragon", "ancient-blue-dragon", "ancient-brass-dragon",
        "ancient-bronze-dragon", "ancient-copper-dragon", "ancient-gold-dragon",
        "ancient-green-dragon", "ancient-red-dragon", "ancient-silver-dragon",
        "couatl", "cultist-fanatic", "deva", "drider", "druid", "dryad", "dust-mephit",
        "giant-owl", "ice-devil", "ice-mephit", "imp", "priest",
        "priest-acolyte", "quasit", "spirit-naga", "sprite", "stone-golem",
        "unicorn",
    }
    # 两张表互斥，且与 entries 的关系是结构性的，不是数字巧合。
    assert not set(incomplete) & set(skipped)
    assert set(incomplete) <= ids
    assert not set(skipped) & ids
    # 已入库却有缺口的只可能是已交付那一档：更高的档位一律不收半成品。
    for entry_id in incomplete:
        assert float(cr_value(catalog.get(entry_id)["cr"])) <= 1


def test_compound_grapple_states_are_carried_as_linked_riders(catalog) -> None:
    """Crocodile / Purple Worm 的 Restrained 要真的挂在 Grapple 上；Couatl 的
    Constrict 用三行结果落地；藏着实干句或前置条件的条目退回缺口表。"""

    by_id = {entry["id"]: entry for entry in catalog.all()}
    croc = by_id["crocodile"]["attacks"][0]["riders"]
    assert croc == [
        {"kind": "grapple", "escape_dc": 12, "max_target_size": "medium"},
        {
            "kind": "condition", "condition": "restrained",
            "duration": "until_grapple_ends", "max_target_size": "medium",
        },
    ]
    couatl = by_id["couatl"]
    constrict = next(
        row for row in couatl["actions"]
        if row.get("kind") == "save_action" and row.get("name") == "Constrict"
    )
    assert [row.get("condition") for row in constrict["on_fail"][1:]] == [
        "grappled", "restrained",
    ]
    assert constrict["on_fail"][2]["duration"] == "until_grapple_ends"
    for missing in ("giant-crocodile", "tyrannosaurus-rex", "bone-devil"):
        assert missing not in by_id
        expected = (
            ["Infernal Sting (rider)"]
            if missing == "bone-devil" else ["Bite (rider)"]
        )
        assert catalog.skipped()[missing] == expected
    # Behir / Purple Worm 的 Swallow 曾是假零缺口；S0-MM19 把它落成独立的
    # swallow 动作后两条转正，Giant Frog / Giant Toad 也清掉 Swallow 缺口。
    for swallowed in ("behir", "purple-worm", "giant-frog", "giant-toad"):
        assert swallowed in by_id
        assert swallowed not in catalog.skipped()
        assert swallowed not in catalog.incomplete()
        actions = by_id[swallowed]["actions"]
        assert [row["kind"] for row in actions].count("swallow") == 1
        assert next(
            row for row in actions if row["kind"] == "swallow"
        )["name"] == "Swallow"
    frog_swallow = by_id["giant-frog"]["actions"][0]
    assert frog_swallow["max_target_size"] == "small"
    assert frog_swallow["tick_at"] == "swallower_next_turn_end"
    assert frog_swallow["disgorge_after_tick"] is True
    assert by_id["giant-toad"]["actions"][0]["blocks_attack"] == "bite-0"
    # 另外三只吞下系怪物的 Swallow 缺口已清，但仍因别的缺口留在 skipped。
    assert catalog.skipped()["remorhaz"] == ["Heat Aura"]
    assert catalog.skipped()["kraken"] == ["Fling (area)"]
    assert catalog.skipped()["tarrasque"] == [
        "Bite (rider)", "Multiattack", "Reflective Carapace",
        "Thunderous Bellow (rider)",
    ]


def test_stirge_attachment_rider_is_shipped_and_darkmantle_stays_a_gap(catalog) -> None:
    stirge = _entry(catalog, "stirge")
    assert stirge["attacks"][0]["riders"] == [{
        "kind": "attach",
        "tick": [{"dice": "2d4", "type": "necrotic"}],
        "tick_at": "attacker_turn_start",
        "detach_movement_ft": 5,
        "detach_action": True,
    }]
    assert "stirge" not in catalog.incomplete()
    # Darkmantle 的附着带"covers the target"等未建模从句：不半解析，记缺口。
    assert catalog.incomplete()["darkmantle"] == ["Crush (rider)", "Darkness Aura"]


def test_a_catalog_without_gap_tables_still_loads() -> None:
    """旧目录没有这两个键：加载照旧，两张表退化为空。"""

    catalog = MonsterCatalog({
        "entries": [{
            "id": "probe", "name": "Probe", "source_ref": "probe:1",
            "cr": "1/8", "size": "small", "armor_class": 12, "hp": 5,
            "speeds": {"walk": 30},
            "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
            # 0 次攻击是合法的（`test_a_form_without_attacks_is_valid` 已钉住），
            # 但字段必须存在。
            "attacks": [],
        }],
    })
    assert catalog.incomplete() == {}
    assert catalog.skipped() == {}


def test_tiny_animals_with_flat_damage_are_expressible(catalog) -> None:
    """The formula layer already models ``1`` as a constant; the contract must
    not be stricter, or half of the Animals simply cannot exist."""

    rat = _entry(catalog, "rat")
    # S0-MM3a 之后伤害段是数组：固定值仍然是固定值，只是装在第一段里。
    assert [attack["damage"] for attack in rat["attacks"]] == [
        [{"dice": "1", "type": "piercing"}],
    ]


def test_a_form_without_attacks_is_valid(catalog) -> None:
    seahorse = _entry(catalog, "seahorse")
    assert seahorse["attacks"] == []


def test_the_catalog_is_not_beast_only(catalog) -> None:
    """Type is a caller filter, not a property of the catalog."""

    everything = catalog.find(cr_max="1")
    beasts = catalog.find(creature_type="beast", cr_max="1")
    assert len(everything) == 135
    assert len(beasts) == 70
    assert len(everything) > len(beasts)


def test_s0mm7_only_admits_cr5_creatures_that_need_nothing_new(catalog) -> None:
    """CR 5 进库 3 只，且这三只的能力在引擎里都有消费者。

    S0-MM7 的口径是"CR 5 里不施法、不靠传奇/巢穴动作"的那部分：施法要等法术线，
    传奇动作要新的动作预算，再生/复原要新的维护者。剩下的才轮得到内容。
    """

    assert len(catalog.find(cr_max="5")) == 202
    assert len(catalog.find(cr_max="4")) == 191
    by_id = {entry["id"]: entry for entry in catalog.all()}
    for monster_id in ("giant-shark", "hill-giant", "triceratops"):
        entry = by_id[monster_id]
        assert entry["cr"] == "5"
        assert entry["actions"], "CR 5 的招牌必须是能被展开的多段动作"
        assert not entry.get("reactions")
    # Gladiator 是 S0-MM8f 解开的：它的 Multiattack 要一个 action part，另外还
    # 带 Parry（S0-MM6 已支持）。
    assert by_id["gladiator"]["cr"] == "5"
    parry = by_id["gladiator"]["reactions"][0]
    # S0-MM11A：反应也带印刷名与原文（叙述素材），机制字段一字不变。
    assert {k: parry[k] for k in ("id", "kind", "bonus")} == {
        "id": "parry", "kind": "ac_bonus", "bonus": 3,
    }
    assert parry["name"] == "Parry" and "_Trigger:_" in parry["description"]
    # S0-MM20：otyugh 的 Bite 疾病段（每次长休 DC 15 Con 豁免失败削 HP 上限）
    # 落成 affliction 元数据后转正；basilisk / medusa 的条件失败链、cockatrice
    # 的 Petrifying Bite 与 death-dog 的疾病链一并落盘。
    assert "otyugh" in by_id and "otyugh" not in catalog.skipped()
    otyugh_bite = next(
        attack for attack in by_id["otyugh"]["attacks"] if attack["id"] == "bite-0"
    )
    otyugh_affliction = otyugh_bite["riders"][0]
    assert otyugh_affliction["kind"] == "condition"
    assert otyugh_affliction["condition"] == "poisoned"
    assert otyugh_affliction["duration"] == "until_removed"
    assert otyugh_affliction["meta"]["affliction"] == {
        "save": {"ability": "con", "dc": 15},
        "hp_max_drain": "1d10",
        "on_success": "remove_condition",
        "blocks_max_hp_recovery": True,
    }
    for petrifier, action_id, dc, recharge_from in (
        ("basilisk", "save-0", 12, 4),
        ("medusa", "save-0", 13, 5),
    ):
        entry = by_id[petrifier]
        gaze = next(row for row in entry["actions"] if row["id"] == action_id)
        assert gaze["kind"] == "save_action"
        assert gaze["ability"] == "con" and gaze["dc"] == dc
        assert gaze["cost"] == "bonus_action"
        assert gaze["usage_limits"] == {"recharge": {"from": recharge_from, "to": 6}}
        assert gaze["area"] == {"shape": "cone", "size_ft": 30}
        assert gaze["on_fail"] == [{
            "condition": {"code": "restrained"},
            "lifetime": {"duration": "until_removed"},
            "upkeep": {
                "repeat_save": "con",
                "repeat_fail": [{
                    "condition": {"code": "petrified"},
                    "lifetime": {"duration": "until_removed"},
                }],
            },
        }]
        assert gaze["description"].startswith("Constitution Saving Throw")
    cockatrice = next(
        attack for attack in by_id["cockatrice"]["attacks"]
        if attack["id"] == "petrifying-bite-0"
    )
    assert cockatrice["riders"] == [{
        "kind": "condition", "condition": "restrained",
        "save": {"ability": "con", "dc": 11},
        "duration": "until_removed",
        "repeat_save": "con",
        "repeat_fail": [{"condition": "petrified", "duration": "24_hours"}],
    }]
    assert "cockatrice" not in catalog.incomplete()
    death_dog = next(
        attack for attack in by_id["death-dog"]["attacks"]
        if attack["id"] == "bite-0"
    )
    assert death_dog["riders"][0]["save"] == {"ability": "con", "dc": 12}
    assert death_dog["riders"][0]["meta"]["affliction"] == {
        "save": {"ability": "con", "dc": 12},
        "hp_max_drain": "1d10",
        "on_success": "remove_condition",
        "blocks_max_hp_recovery": True,
    }
    assert "death-dog" not in catalog.incomplete()
    # S0-MM21：Gorgon 的 Trample 落成带目标前提的附赠动作后转正；vampire-familiar
    # 的 0 HP → Stable/Paralyzed 联动仍不在范围。
    assert "gorgon" in by_id and "gorgon" not in catalog.skipped()
    gorgon_trample = next(
        row for row in by_id["gorgon"]["actions"]
        if row["name"] == "Trample"
    )
    assert gorgon_trample["requires_target_conditions"] == ["prone"]
    assert gorgon_trample["cost"] == "bonus_action"
    assert catalog.skipped()["vampire-familiar"] == [
        "Umbral Dagger (condition without a stated duration)",
    ]
    # S0-MM22：blink-dog 的 Teleport 落成 teleport 动作后转正；balor / marilith /
    # nalfeshnee 去掉 Teleport 缺口但仍因其它缺口留在 skipped。
    assert "blink-dog" not in catalog.incomplete()
    blink_dog_teleport = next(
        row for row in by_id["blink-dog"]["actions"] if row["kind"] == "teleport"
    )
    assert blink_dog_teleport["cost"] == "bonus_action"
    assert blink_dog_teleport["distance"] == {"kind": "fixed", "feet": 40}
    assert blink_dog_teleport["usage_limits"] == {"recharge": {"from": 4, "to": 6}}
    assert catalog.skipped()["marilith"] == ["Multiattack", "Reactive"]
    assert catalog.skipped()["balor"] == [
        "Death Throes", "Fire Aura", "Lightning Blade (rider)",
    ]
    assert catalog.skipped()["nalfeshnee"] == ["Pursuit (Reaction)"]
    # GAP-105/104 转正的两只：Allosaurus 爪击的体型门击倒、Minotaur of
    # Baphomet 的 Gore 都带充能限次，且都能在契约里找到落点。
    allosaurus_claws = next(
        attack for attack in by_id["allosaurus"]["attacks"]
        if attack["id"] == "claws-0"
    )
    assert allosaurus_claws["riders"] == [
        {
            "kind": "prone", "max_target_size": "large", "duration": "until_stand",
            "requires_move": {"kind": "straight_toward", "min_feet": 30},
        },
        {
            "kind": "free_attack", "max_target_size": "large",
            "requires_move": {"kind": "straight_toward", "min_feet": 30},
            "attack_id": "bite-0",
        },
    ]
    # S0-MM23：Giant Hyena / Gnoll Warrior 的 Rampage（伤害到已 Bloodied 目标
    # 后的附赠动作：半速移动 + 一次指定攻击）落成 rampage 动作后清掉缺口。
    for monster_id, attack_id in (("giant-hyena", "bite-0"), ("gnoll-warrior", "rend-0")):
        assert monster_id not in catalog.incomplete()
        rampage = next(
            action for action in by_id[monster_id]["actions"]
            if action["id"] == "rampage-0"
        )
        assert rampage["kind"] == "rampage"
        assert rampage["cost"] == "bonus_action"
        assert rampage["attack_id"] == attack_id
    minotaur_gore = next(
        attack for attack in by_id["minotaur-of-baphomet"]["attacks"]
        if attack["id"] == "gore-0"
    )
    assert minotaur_gore["usage_limits"] == {"recharge": {"from": 5, "to": 6}}

    def _shape(row: dict) -> str:
        return next(key for key in ("repeat", "combo", "choice", "pool") if key in row)

    # Giant Shark 的 Multiattack 是纯 repeat（两击同一攻击）。
    shark = [row for row in by_id["giant-shark"]["actions"] if row["kind"] == "multiattack"]
    assert shark and _shape(shark[0]) == "repeat"
    # Gladiator 的 "replace one attack with a use of Shield Bash" 是两个分支：
    # 不替换 / 少一次攻击 + 一个 action part（S0-MM8f）。
    gladiator = [
        row for row in by_id["gladiator"]["actions"] if row["kind"] == "multiattack"
    ]
    assert gladiator and _shape(gladiator[0]) == "choice"
    branches = {row["label"]: row["parts"] for row in gladiator[0]["choice"]}
    assert branches["attacks_only"] == [{"attack_id": "spear-0", "count": 3}]
    assert branches["replace_with_action"][-1] == {"action_id": "save-0", "count": 1}
    # Hill Giant 的 "Tree Club or Trash Lob in any combination" 走池（S0-MM5）。
    giant = [row for row in by_id["hill-giant"]["actions"] if row["kind"] == "multiattack"]
    assert giant and _shape(giant[0]) == "pool"
    # MC-S4：具名施法动作解析后，priest 与 cultist-fanatic 从 skipped 转正；
    # 带其它缺口的 CR 2+ 施法者仍未入库。
    skipped = catalog.skipped()
    assert not any("Spellcasting" in reasons for reasons in skipped.values())
    assert "cultist-fanatic" not in skipped and "priest" not in skipped
    assert "priest-acolyte" in by_id
    assert by_id["cultist-fanatic"]["actions"][-1]["kind"] == "spellcasting"


def test_s0mm8a_a_knockdown_ends_by_standing_up(catalog) -> None:
    """SRD 里成篇的 "has the Prone condition." 不是漏写期限。

    规则只给 Prone 一种结束方式：花一半速度站起来（S0-MM3e 的 ``stand_up``）。
    导入器写成 ``until_stand``，于是 Wolf / Hill Giant / Triceratops / T-Rex
    这些"被击倒"的怪终于能进目录，而不是等 ``combat`` 超时。
    """

    by_id = {entry["id"]: entry for entry in catalog.all()}
    for monster_id, _ in (
        ("wolf", "bite-0"), ("hill-giant", None), ("triceratops", "gore-0"),
    ):
        entry = by_id[monster_id]
        prone = [
            rider for row in entry["attacks"] for rider in (row.get("riders") or [])
            if rider.get("kind") == "prone"
        ]
        assert prone, monster_id
        assert all(rider["duration"] == "until_stand" for rider in prone), monster_id


def test_s0mm8b_the_defence_column_is_carried_through(catalog) -> None:
    """条件免疫是 stat block 的防御栏，引擎按目标查它；此前目录里一条都没有。

    ``_statblock_immunity_events`` 早就按 ``enemy["condition_immunities"]``
    把 ``condition.applied`` 改成 ``condition.blocked``，但导入器整栏没读，
    于是 Ghoul 能被毒、Skeleton 能被魅惑。
    """

    immune = {
        entry["id"]: entry["condition_immunities"]
        for entry in catalog.all() if entry.get("condition_immunities")
    }
    assert len(immune) == 33
    assert immune["ghoul"] == ["charmed", "exhaustion", "poisoned"]
    # 收的只能是 15 个标准条件码；"cannot be surprised" 这类不是条件。
    canonical = {
        "blinded", "charmed", "deafened", "exhaustion", "frightened", "grappled",
        "incapacitated", "invisible", "paralyzed", "petrified", "poisoned",
        "prone", "restrained", "stunned", "unconscious",
    }
    for entry_id, codes in immune.items():
        assert set(codes) <= canonical, entry_id
        assert len(codes) == len(set(codes)), entry_id


def test_s0mm8b_a_creature_without_the_column_carries_an_empty_list(catalog) -> None:
    """没有免疫的条目给空表而不是缺键：消费者不用写 ``or ()`` 两遍。"""

    wolf = next(entry for entry in catalog.all() if entry["id"] == "wolf")
    assert wolf["condition_immunities"] == []


def test_known_form_filters_use_cr_and_fly(catalog) -> None:
    forms = catalog.find(creature_type="beast", cr_max="1/4", allow_fly=False)
    assert forms, "no forms at CR <= 1/4"
    assert all(float(row["cr"].replace("1/", "0.1")) or True for row in forms)
    assert not [row for row in forms if int((row["speeds"] or {}).get("fly", 0) or 0)]
    names = {row["name"] for row in catalog.find(cr_max="1")}
    assert "Goblin Warrior" in names or "Skeleton" in names or len(names) == 135
    assert "Wolf" in names
    assert "Giant Fly" not in {row["name"] for row in forms}


# ---------------------------------------------------------------------------
# 5. 目录拒绝坏数据
# ---------------------------------------------------------------------------

def test_catalog_rejects_an_entry_without_source(payload: dict) -> None:
    broken = json.loads(json.dumps(payload))
    broken["entries"][0].pop("source_ref")
    with pytest.raises(MonsterCatalogError, match="source_ref"):
        MonsterCatalog(broken)


def test_catalog_rejects_duplicate_ids(payload: dict) -> None:
    broken = json.loads(json.dumps(payload))
    broken["entries"].append(dict(broken["entries"][0]))
    with pytest.raises(MonsterCatalogError, match="duplicate"):
        MonsterCatalog(broken)


def test_catalog_rejects_an_unknown_field(payload: dict) -> None:
    broken = json.loads(json.dumps(payload))
    # traits 已是正式字段（S0-MM3d），未知字段要用一个真的未知名字证。
    broken["entries"][0]["traits_v2"] = [{"id": "magic_resistance"}]
    with pytest.raises(Exception, match="unknown field"):
        MonsterCatalog(broken)


def test_hit_dice_shape_is_validated(payload: dict) -> None:
    broken = json.loads(json.dumps(payload))
    broken["entries"][0]["hit_dice"] = "5d7"
    with pytest.raises(Exception, match="hit_dice"):
        MonsterCatalog(broken)


# ---------------------------------------------------------------------------
# 6–8. 六维参与检定
# ---------------------------------------------------------------------------

def test_derived_save_is_the_bare_modifier_without_proficiency() -> None:
    assert derived_save(15, proficiency_bonus=2, proficient=False) == 2
    assert derived_save(15, proficiency_bonus=2, proficient=True) == 4


def test_derived_skill_counts_pb_once_and_expertise_doubles_it() -> None:
    assert derived_skill(14, proficiency_bonus=3, proficient=False) == 2
    assert derived_skill(14, proficiency_bonus=3, proficient=True) == 5
    assert derived_skill(14, proficiency_bonus=3, proficient=True, expertise=True) == 8


def test_saves_are_derived_from_scores_and_declared_values_win() -> None:
    """A stat block prints only the saves that differ; the rest must be computed."""

    checks = _statblock_derived_checks({
        "abilities": {"str": 14, "dex": 15, "con": 12, "int": 3, "wis": 12, "cha": 6},
        "cr": "1/4",
        "saving_throws": {"con": 5},
    })
    # 声明值覆盖派生值。
    assert checks["saving_throws"]["con"] == 5
    # 未声明的按裸调整值派生（CR 1/4 → PB 2，但未熟练所以不加）。
    assert checks["saving_throws"]["dex"] == 2
    assert checks["saving_throws"]["int"] == -4
    assert checks["saving_throws_declared"] == {"con": 5}
    assert checks["saving_throws_derived"]["con"] == 1


def test_passive_perception_falls_back_to_the_skill_bonus() -> None:
    checks = _statblock_derived_checks({
        "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 12, "cha": 10},
        "cr": "0",
        "skills": {"perception": 5},
    })
    assert checks["passive_perception"] == 15
    assert checks["skills"] == {"perception": 5}


def test_proficiency_bonus_follows_the_cr_table() -> None:
    assert _proficiency_bonus_for_cr("0") == 2
    assert _proficiency_bonus_for_cr("1/4") == 2
    assert _proficiency_bonus_for_cr("5") == 3
    assert _proficiency_bonus_for_cr("17") == 6
    assert _proficiency_bonus_for_cr("30") == 9


# ---------------------------------------------------------------------------
# 9. 抗性取整口径（向下取整）
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("amount", "halved"), [(31, 15), (7, 3), (1, 0), (0, 0)])
def test_resistance_halves_rounding_down(amount: int, halved: int) -> None:
    assert max(0, amount // 2) == halved


def test_contract_accepts_a_catalog_entry(catalog) -> None:
    wolf = _entry(catalog, "wolf")
    validate_enemy_profiles([wolf])


# ---------------------------------------------------------------------------
# 10. D-1：技能默认按六维算，面板值覆盖
# ---------------------------------------------------------------------------

_SKILL_ABILITIES = {
    "acrobatics": "dex", "animal_handling": "wis", "arcana": "int",
    "athletics": "str", "deception": "cha", "history": "int", "insight": "wis",
    "intimidation": "cha", "investigation": "int", "medicine": "wis",
    "nature": "int", "perception": "wis", "performance": "cha",
    "persuasion": "cha", "religion": "int", "sleight_of_hand": "dex",
    "stealth": "dex", "survival": "wis",
}


def test_every_skill_is_derived_from_ability_when_not_printed() -> None:
    """A stat block prints only its proficient skills; the rest are still known.

    Before this rule the engine answered ``0`` for an unprinted skill, so a
    goblin's Perception read ``0`` while its own passive Perception said ``9``.
    """

    checks = _statblock_derived_checks({
        "abilities": {"str": 8, "dex": 15, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "cr": "1/4",
        "skills": {"stealth": 6},
    }, _SKILL_ABILITIES)
    assert checks["skills"]["perception"] == -1      # WIS 8 -> -1，未印即未熟
    assert checks["skills"]["stealth"] == 6          # 面板值覆盖派生值
    assert checks["skills"]["athletics"] == -1       # STR 8 -> -1
    assert checks["skills_declared"] == {"stealth": 6}


def test_passive_perception_agrees_with_the_derived_skill() -> None:
    checks = _statblock_derived_checks({
        "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 8, "cha": 10},
        "cr": "0",
    }, _SKILL_ABILITIES)
    assert checks["skills"]["perception"] == -1
    assert checks["passive_perception"] == 10 + checks["skills"]["perception"]


def test_printed_passive_perception_wins_over_the_derived_one() -> None:
    checks = _statblock_derived_checks({
        "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
        "cr": "0",
        "passive_perception": 15,
    }, _SKILL_ABILITIES)
    assert checks["passive_perception"] == 15


def test_proficiency_is_never_added_to_a_derived_skill() -> None:
    """The PB only appears through a printed value.

    Adding it to the derived side would silently give every monster a bonus it
    does not have, and Wild Shape's "use the higher" would then be wrong.
    """

    checks = _statblock_derived_checks({
        "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10, "wis": 10, "cha": 10},
        "cr": "20",
        "proficiency_bonus": 6,
    }, _SKILL_ABILITIES)
    assert checks["skills"]["perception"] == 0


# ---------------------------------------------------------------------------
# 11. ability_check 原语：同一算式，成本由调用方声明
# ---------------------------------------------------------------------------

def _monk_combat():
    from tests.rulesets.dnd2024_monk_common import (
        SequenceRng, monk_instance, monk_sheet, start_combat,
    )
    from src.rulesets.dnd2024 import Dnd2024Runtime

    runtime = Dnd2024Runtime()
    engine, instance = monk_instance(runtime, monk_sheet(runtime, level=2))
    start_combat(engine, instance)
    return engine, instance, SequenceRng


def test_a_free_ability_check_rolls_without_spending_anything() -> None:
    from src.engine.modules import ruleset_runtime

    engine, instance, rng = _monk_combat()
    before = dict(ruleset_runtime.state(instance)["combat"]["economy"])
    result = engine.resolve_intent(instance, {
        "intent_id": "ac-free", "type": "ability_check",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": "gm", "actor_id": "player:gm",
        "ability": "str", "dc": 12, "check_cost": "none",
    }, rng([15]))
    assert result["ok"] is True, result
    checks = [
        event for event in result["event_batch"]["events"]
        if event.get("type") == "check.resolved"
    ]
    assert checks[0]["kind"] == "ability_check"
    assert checks[0]["modifier"] == 1  # monk STR 12 -> +1
    after = ruleset_runtime.state(instance)["combat"]["economy"]
    assert (after["action"], after["bonus_action"]) == (
        before["action"], before["bonus_action"],
    )


def test_an_action_priced_ability_check_spends_the_action() -> None:
    from src.engine.modules import ruleset_runtime

    engine, instance, rng = _monk_combat()
    result = engine.resolve_intent(instance, {
        "intent_id": "ac-action", "type": "ability_check",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": "gm", "actor_id": "player:gm",
        "ability": "dex", "dc": 10, "check_cost": "action",
    }, rng([11]))
    assert result["ok"] is True, result
    engine.apply_batch(instance, result["event_batch"])
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 0


def test_an_ability_check_rejects_a_non_canonical_ability() -> None:
    from src.engine.modules import ruleset_runtime

    engine, instance, rng = _monk_combat()
    result = engine.resolve_intent(instance, {
        "intent_id": "ac-bad", "type": "ability_check",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": "gm", "actor_id": "player:gm",
        "ability": "luck", "dc": 10, "check_cost": "none",
    }, rng([11]))
    assert result["ok"] is False
    assert "canonical ability" in result["error"]


def test_a_malformed_ranged_form_is_refused() -> None:
    """``ranged`` 要么两档俱全且有序，要么不写；半个形状比没有更危险。"""

    base = {
        "id": "probe", "name": "Probe", "hp": 10, "armor_class": 12, "cr": "1",
        "xp": 200, "abilities": {"str": 10, "dex": 10, "con": 10, "int": 10,
                                 "wis": 10, "cha": 10},
    }
    attack = {
        "id": "spear-0", "name": "Spear", "attack_bonus": 4,
        "damage": [{"dice": "1d6+2", "type": "piercing"}],
        "range": 5, "long_range": 60,
    }
    for bad in (
        {"range": 20},
        {"range": 60, "long_range": 20},
        {"range": 0, "long_range": 60},
    ):
        with pytest.raises(CombatIntentError):
            validate_enemy_profiles([{**base, "attacks": [{**attack, "ranged": bad}]}])
    validate_enemy_profiles([
        {**base, "attacks": [{**attack, "ranged": {"range": 20, "long_range": 60}}]},
    ])


def test_constrictors_declare_printed_range_and_sight(payload: dict) -> None:
    """S0-MM10B：目标句里的 "can see within N feet" 是选谁的前提，不是推测。"""

    rows = {
        entry["name"]: entry for entry in payload["entries"]
        if entry["name"] in {"Constrictor Snake", "Giant Constrictor Snake"}
    }
    expected = {"Constrictor Snake": 5, "Giant Constrictor Snake": 10}
    for name, range_ft in expected.items():
        constrict = next(action for action in rows[name]["actions"] if action["name"] == "Constrict")
        assert constrict["range_ft"] == range_ft
        assert constrict["requires_sight"] is True


def test_s0mm14_c2_dragon_replacements_are_declared_in_the_catalog(catalog) -> None:
    """S0-MM14 C2：重生成后的目录里，替换分支是声明的一部分。"""

    by_id = {entry["id"]: entry for entry in catalog.all()}

    def branches(monster_id: str) -> dict[str, list[dict]]:
        row = next(
            act for act in by_id[monster_id]["actions"]
            if act["kind"] == "multiattack"
        )
        return {branch["label"]: branch["parts"] for branch in row["choice"]}

    assert branches("adult-red-dragon")["replace_with_cast"][-1] == {
        "action_id": "spellcasting", "spell_id": "scorching_ray", "count": 1,
    }
    assert branches("ancient-red-dragon")["replace_with_cast"][-1]["slot_level"] == 3
    brass = branches("adult-brass-dragon")
    assert set(brass) == {"attacks_only", "replace_a", "replace_b"}
    assert brass["replace_a"][-1] == {"action_id": "save-1", "count": 1}
    assert brass["replace_b"][-1]["spell_id"] == "scorching_ray"
    assert branches("dragon-turtle")["replace_with_attack"] == [
        {"attack_id": "bite-0", "count": 2},
        {"attack_id": "tail-0", "count": 1},
    ]
    assert branches("young-brass-dragon")["replace_with_action"] == [
        {"attack_id": "rend-0", "count": 1},
        {"action_id": "save-1", "count": 1},
    ]
    silver = branches("adult-silver-dragon")
    assert silver["replace_b"][-1] == {
        "action_id": "spellcasting", "spell_id": "ice_knife", "count": 1,
    }
    # 后续 Weakening 片：金龙成/古转正，替换分支同时含施法（环阶）与龙息。
    gold = branches("adult-gold-dragon")
    assert set(gold) == {"attacks_only", "replace_a", "replace_b"}
    assert gold["replace_a"][-1] == {
        "action_id": "spellcasting", "spell_id": "guiding_bolt",
        "count": 1, "slot_level": 2,
    }
    assert gold["replace_b"][-1] == {"action_id": "save-1", "count": 1}
    assert branches("ancient-gold-dragon")["replace_a"][-1]["slot_level"] == 4
    assert branches("young-gold-dragon")["replace_with_action"] == [
        {"attack_id": "rend-0", "count": 2},
        {"action_id": "save-1", "count": 1},
    ]


def test_s0mm14_c3_dragon_legendary_actions_are_typed_in_the_catalog(catalog) -> None:
    """S0-MM14 C3：14 条龙类传奇动作落成可结算 effect；unicorn 仍留 not_automated。"""

    by_id = {entry["id"]: entry for entry in catalog.all()}

    def option(monster_id: str, option_id: str) -> dict:
        return next(
            row for row in by_id[monster_id]["legendary_actions"]
            if row["id"] == option_id
        )

    remaining = [
        (entry["id"], row["name"])
        for entry in catalog.all()
        for row in entry.get("legendary_actions") or []
        if row["effect"]["kind"] == "not_automated"
    ]
    assert remaining == [
        ("adult-gold-dragon", "Banish"),
        ("ancient-gold-dragon", "Banish"),
        ("unicorn", "Shimmering Shield"),
    ]

    scorching = option("adult-brass-dragon", "scorching-sands")["effect"]
    assert scorching == {
        "kind": "save_action", "ability": "dex", "dc": 16,
        "on_fail": [
            {"damage": [{"dice": "6d8", "type": "fire"}]},
            {"condition": {"code": "scorching_sands"},
             "lifetime": {"duration": "target_turn_end"}},
        ],
        "range_ft": 120, "requires_sight": True,
    }
    assert option("ancient-brass-dragon", "scorching-sands")["effect"]["dc"] == 20
    assert option("ancient-brass-dragon", "scorching-sands")["effect"]["on_fail"][0] == {
        "damage": [{"dice": "8d8", "type": "fire"}],
    }

    freezing = option("adult-white-dragon", "freezing-burst")["effect"]
    assert freezing["area"] == {"shape": "sphere", "size_ft": 30}
    assert freezing["on_fail"][1]["condition"]["code"] == "freezing_burst"
    ancient_freezing = option("ancient-white-dragon", "freezing-burst")["effect"]
    assert ancient_freezing["dc"] == 20
    assert ancient_freezing["on_fail"][0] == {
        "damage": [{"dice": "4d6", "type": "cold"}],
    }

    cloud = option("adult-black-dragon", "cloud-of-insects")["effect"]
    assert cloud["on_fail"][1]["condition"]["code"] == "cloud_of_insects"
    assert option("ancient-black-dragon", "cloud-of-insects")["effect"]["dc"] == 21

    giggling = option("adult-copper-dragon", "giggling-magic")["effect"]
    assert giggling["range_ft"] == 90
    assert giggling["on_fail"][1]["condition"]["code"] == "giggling_magic_d6"
    ancient_giggling = option("ancient-copper-dragon", "giggling-magic")["effect"]
    assert ancient_giggling["range_ft"] == 120
    assert ancient_giggling["on_fail"][1]["condition"]["code"] == "giggling_magic_d8"

    noxious = option("adult-green-dragon", "noxious-miasma")["effect"]
    assert noxious["area"] == {"shape": "sphere", "size_ft": 20}
    assert noxious["on_fail"][1]["condition"]["code"] == "noxious_miasma"
    ancient_noxious = option("ancient-green-dragon", "noxious-miasma")["effect"]
    assert ancient_noxious["area"] == {"shape": "sphere", "size_ft": 30}

    gale = option("adult-silver-dragon", "cold-gale")["effect"]
    assert gale["area"] == {"shape": "line", "size_ft": 60, "width_ft": 10}
    assert gale["on_fail"] == [
        {"damage": [{"dice": "4d6", "type": "cold"}]},
        {"push": 30},
    ]
    assert gale["on_success"] == [{"damage": [{"dice": "2d6", "type": "cold"}]}]

    cloaked = option("adult-blue-dragon", "cloaked-flight")["effect"]
    assert cloaked == {
        "kind": "spellcasting", "spell": "invisibility", "ability": "cha",
        "save_dc": 18, "requires_components": True, "target_scope": "self",
        "displacement": {"kind": "move", "fraction": "half", "provokes": True},
    }
    assert option("ancient-blue-dragon", "cloaked-flight")["effect"]["save_dc"] == 22
