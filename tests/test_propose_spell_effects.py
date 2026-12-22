"""The proposal generator may only propose what the prose literally states.

Every rule pinned here was paid for by a wrong answer the tool actually gave:

* `command` proposed ``condition: prone`` because its text lists four commands
  and one of them (Grovel) has the Prone condition. A menu is not an effect.
* `dimension_door` proposed 4d6 Force damage because arriving in an occupied
  space hurts the *caster*. That is a risk clause, not the spell's damage.
* `find_steed` proposed ``save: wis`` and 2d8 healing from the Otherworldly
  Steed stat block printed inside its description.

每一条断言都对着"这条规则去掉之后工具会说什么"，而不是对着当前数据的快照：
把 condition 的窗口改回整段散文，`command` 立刻多出一个 prone；把 `you`
守卫去掉，`dimension_door` 立刻多出 4d6 Force。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.propose_spell_effects as proposals


def _propose(spell_id: str) -> dict | None:
    return proposals.propose(
        proposals._descriptions()[spell_id],
        proposals._spell_levels()[spell_id],
    )


def test_a_saving_throw_spell_proposes_what_the_prose_states() -> None:
    proposal = _propose("fireball")

    assert proposal is not None
    assert proposal["fields"] == {
        "damage": "8d6",
        "damage_type": "fire",
        "save": "dex",
        "half_on_success": True,
        # 升环说明印在独立的 `higher_level` 段里，不读它就永远提不出这一格。
        "upcast_damage": "1d6",
    }
    assert proposal["resolution"] == "save"
    # `area` 不是候选：它的伤害写在 `settlements` 里，装不下顶层 `damage`。
    # 这一格是"人审从哪几个 mode 里挑"，所以它必须真的能装下这些键。
    assert proposal["modes"] == ["saving_throw"]


def test_a_healing_spell_never_proposes_damage() -> None:
    proposal = _propose("cure_wounds")

    assert proposal is not None
    assert proposal["fields"] == {
        "healing": "2d8",
        "upcast_healing": "2d8",
        "add_spell_ability": True,
    }
    assert "damage" not in proposal["fields"]
    assert proposal["resolution"] == "automatic"
    assert proposal["modes"] == ["healing"]


def test_a_menu_of_commands_is_not_a_condition() -> None:
    """`command` 的四个选项里只有 Grovel 给 Prone，那不是这条法术的效果。"""

    proposal = _propose("command")

    assert proposal is not None
    assert proposal["fields"] == {"save": "wis"}


def test_damage_the_caster_risks_is_not_damage_the_spell_deals() -> None:
    """`dimension_door` 的 4d6 Force 是"落点被占"时施法者自己吃的。"""

    proposal = _propose("dimension_door")

    assert proposal is None or "damage" not in proposal["fields"]


def test_a_summoned_stat_block_is_not_spell_mechanics() -> None:
    """`find_steed` 把整张 Otherworldly Steed 表印在 desc 里。"""

    assert _propose("find_steed") is None


def test_paired_damage_is_not_squeezed_into_one_field() -> None:
    """`ice_storm` 同句 2d10 钝击 + 4d6 冰；一条 `damage` 装不下两条，宁缺勿错。"""

    proposal = _propose("ice_storm")

    assert proposal is not None
    assert "damage" not in proposal["fields"]
    assert "damage_type" not in proposal["fields"]
    assert proposal["fields"]["upcast_damage"] == "1d10"


def test_a_second_halving_wording_on_a_plain_spell_needs_a_save() -> None:
    """`web` 的 "take 2d4 Fire damage" 是烧网分支，不是豁免半伤。"""

    proposal = _propose("web")

    assert proposal is None or "damage" not in proposal["fields"]


def test_a_target_count_must_come_after_the_save() -> None:
    """`ice_knife` 的 "one creature" 在豁免之前，是落点不是目标数；它是攻击法术。"""

    proposal = _propose("ice_knife")

    assert proposal is not None
    assert proposal["resolution"] == "attack"
    assert "save" not in proposal["fields"]
    assert "target_count" not in proposal["fields"]


def test_a_single_attack_target_is_not_a_target_count() -> None:
    """攻击型法术的 "one creature" 是落点：`spiritual_weapon` 提不出可提字段。"""

    assert _propose("spiritual_weapon") is None


def test_the_second_half_saving_throw_wording_is_recognised() -> None:
    """`sunbeam` 写 "On a successful save, it takes half as much damage only"。"""

    proposal = _propose("sunbeam")

    assert proposal is not None
    assert proposal["fields"].get("half_on_success") is True

def test_multi_damage_type_tables_do_not_pick_the_first_row() -> None:
    for spell_id in ("prismatic_spray", "prismatic_wall"):
        proposal = _propose(spell_id)
        assert proposal is not None
        assert "damage" not in proposal["fields"]
        assert "damage_type" not in proposal["fields"]
        assert proposal["fields"].get("half_on_success") is True


def test_the_table_half_saving_throw_wording_is_recognised() -> None:
    """`prismatic_spray` 的彩表写 "Successful Save: Half as much damage."。"""

    proposal = _propose("prismatic_spray")

    assert proposal is not None
    assert proposal["fields"].get("half_on_success") is True


def test_a_conjured_creature_is_not_a_spell_effect() -> None:
    """`conjure_celestial` 的伤害是 spirit 打的，`conjure_*` 不该出提案。"""

    assert _propose("conjure_celestial") is None
    assert _propose("conjure_fey") is None


def test_a_sit_gone_rule_is_not_a_target_count() -> None:
    """`animate_dead` 的 "up to four creatures you have animated" 是旧对象。"""

    assert _propose("animate_dead") is None
    assert _propose("create_undead") is None


def test_a_settled_spell_is_never_proposed() -> None:
    settled = proposals._settled_effects()
    assert "fire_bolt" in settled

    assert "fire_bolt" not in proposals.build_proposals()


def test_the_shipped_file_matches_what_the_prose_says_now(capsys) -> None:
    """CI 的棘轮：散文改了而提案没跟上，`--check` 必须红。"""

    assert proposals.main(["--check"]) == 0
    assert "current" in capsys.readouterr().out
