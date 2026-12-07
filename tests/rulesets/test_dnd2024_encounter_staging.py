"""S7：暂存——把"3 只狼"变成三个实例，且只做这一件事。

这一层的诱惑是"顺手把场景也定了"：给个站位、写段描述、补个先攻。每一样都会
变成第二个出处，所以每一样都有用例钉住"没有发生"：

* 没有 `position` —— 表不说站位，地图也说不出哪一格是树；
* 没有 `initiative_modifier` —— S1 已按敏捷派生，这里再写就是第二个答案；
* 没有散文 —— `title` 是阵容的读法，`premise` 是作者写的，叙述另有其人。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.encounters import (
    EncounterStagingError,
    monster_records,
    resolve_creature_refs,
    stage_encounter,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def catalog():
    bundle = RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")
    return monster_records(bundle)


def test_a_count_becomes_that_many_instances(catalog) -> None:
    staged = stage_encounter(
        [{"creature_id": "wolf", "count": 3}], catalog, premise="A carcass in the ferns.",
    )
    assert [enemy["id"] for enemy in staged.enemies] == ["wolf-1", "wolf-2", "wolf-3"]
    assert all(enemy["profile_id"] == "wolf" for enemy in staged.enemies)
    assert staged.premise == "A carcass in the ferns."


def test_each_instance_is_the_catalog_record(catalog) -> None:
    staged = stage_encounter([{"creature_id": "skeleton", "count": 2}], catalog)
    expected = resolve_creature_refs(
        catalog,
        [{"id": "skeleton-1", "creature": "skeleton"}, {"id": "skeleton-2", "creature": "skeleton"}],
    )
    for staged_enemy, expected_enemy in zip(staged.enemies, expected):
        # 逐项相等而不是"包含关键字段"：目录给什么，战场就拿什么。
        assert staged_enemy == expected_enemy
        assert staged_enemy["hp"] == catalog["skeleton"]["hp"]


def test_staging_passes_the_authoritative_profile_boundary(catalog) -> None:
    staged = stage_encounter(
        [{"creature_id": "goblin-warrior", "count": 2}, {"creature_id": "wolf", "count": 1}],
        catalog,
    )
    validate_enemy_profiles([dict(enemy) for enemy in staged.enemies])


def test_staging_invents_no_position_and_no_initiative(catalog) -> None:
    staged = stage_encounter([{"creature_id": "wolf", "count": 1}], catalog)
    assert "position" not in staged.enemies[0]
    assert "initiative_modifier" not in staged.enemies[0]


def test_the_summary_reads_like_the_roster_it_came_from(catalog) -> None:
    staged = stage_encounter(
        [{"creature_id": "wolf", "count": 2}, {"creature_id": "goblin-warrior", "count": 1}],
        catalog,
    )
    assert staged.roster == (
        {"name": "Wolf", "cr": "1/4", "count": 2},
        {"name": "Goblin Warrior", "cr": "1/4", "count": 1},
    )
    assert staged.title == "2 × Wolf, 1 × Goblin Warrior"


def test_the_same_creature_twice_keeps_distinct_ids(catalog) -> None:
    staged = stage_encounter(
        [{"creature_id": "wolf", "count": 1}, {"creature_id": "wolf", "count": 1}],
        catalog,
    )
    assert [enemy["id"] for enemy in staged.enemies] == ["wolf-1", "wolf-2"]


def test_an_unknown_creature_fails_closed(catalog) -> None:
    with pytest.raises(EncounterStagingError):
        stage_encounter([{"creature_id": "village-cat", "count": 1}], catalog)


@pytest.mark.parametrize("count", [0, -1, True, 1.5, "2"])
def test_a_bad_count_is_refused(catalog, count) -> None:
    with pytest.raises(EncounterStagingError):
        stage_encounter([{"creature_id": "wolf", "count": count}], catalog)


def test_an_empty_roster_is_refused(catalog) -> None:
    with pytest.raises(EncounterStagingError):
        stage_encounter([], catalog)
