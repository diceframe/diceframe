"""S1：预设遭遇用引用指向目录，而不是复制一份 stat block。

这一层守的是\"同一只怪只有一个定义\"。内联副本不会报错，只会某天和目录分叉——
自带预设里的狼就是这样丢了 traits 与 prone rider，于是它在野外遭遇里会绊倒人、
在教学遭遇里不会。
"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.combat.engine import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.encounters import (
    EncounterRefError,
    monster_records,
    resolve_creature_refs,
)
from src.rulesets.dnd2024.play.contracts import EncounterAccess

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def bundle():
    return RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")


@pytest.fixture(scope="module")
def records(bundle):
    return monster_records(bundle)


@pytest.fixture(scope="module")
def presets(bundle):
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    return {preset["id"]: preset for preset in engine.encounter_presets()}


def test_a_preset_enemy_is_the_catalog_creature(records) -> None:
    """引用解析出的敌人必须带目录的机制，而不是一份手抄的近似值。"""

    enemies = resolve_creature_refs(
        records, [{"id": "wolf-1", "creature": "wolf"}],
    )
    assert len(enemies) == 1
    wolf = enemies[0]
    assert wolf["id"] == "wolf-1"
    assert wolf["hp"] == records["wolf"]["hp"]
    assert wolf["traits"] == records["wolf"]["traits"]
    assert wolf["attacks"] == records["wolf"]["attacks"]


def test_the_shipped_wolf_knocks_prone(presets) -> None:
    """这条是分叉的活证据：内联副本的咬击没有 rider，引用之后才有。"""

    wolf = next(e for e in presets["crypt_pair"]["enemies"] if e["id"] == "wolf-1")
    # 只认 id：目录里的 trait 带着 name / text（stat block 的说明文字），
    # 逐字比较字典会把「文案改了」也算成「机制丢了」。
    assert "pack_tactics" in {trait["id"] for trait in wolf["traits"]}
    riders = wolf["attacks"][0].get("riders") or []
    assert [rider["kind"] for rider in riders] == ["prone"]


def test_the_shipped_goblin_can_disengage_as_a_bonus_action(presets) -> None:
    goblin = presets["goblin_patrol"]["enemies"][0]
    assert [action["id"] for action in goblin["actions"]] == ["convert-0"]
    assert goblin["senses"] == {"darkvision": 60}


def test_every_shipped_enemy_id_is_unchanged(presets) -> None:
    """实例 id 是事件契约的一部分，改引用不能顺手改掉它。"""

    assert [e["id"] for e in presets["goblin_patrol"]["enemies"]] == ["goblin-warrior-1"]
    assert [e["id"] for e in presets["crypt_pair"]["enemies"]] == ["skeleton-1", "wolf-1"]


def test_every_shipped_reference_resolves(records) -> None:
    """预设写了目录里没有的怪，就永远开不了这场遭遇（读原始数据，不看解析结果）。"""

    payload = json.loads(
        (ROOT / "templates" / "rulesets" / "dnd2024_srd" / "presets" / "encounters"
         / "srd_training_encounters.json").read_text(encoding="utf-8")
    )
    missing = [
        (preset["id"], enemy.get("id"), enemy["creature"])
        for preset in payload["presets"]
        for enemy in preset["enemies"]
        if enemy.get("creature") not in records
    ]
    assert missing == []


def test_an_unknown_creature_is_refused_not_substituted(records) -> None:
    with pytest.raises(EncounterRefError, match="unknown creature"):
        resolve_creature_refs(
            records, [{"id": "wolf-1", "creature": "dire-wombat"}],
            label="encounter preset crypt_pair",
        )


def test_an_inline_preset_still_passes_through(presets) -> None:
    """模块与 v1 冒险包用内联档案，不能因为新增引用形态而失效。"""

    inline = {"id": "goblin-1", "name": "Goblin", "hp": 7, "armor_class": 13,
              "attacks": [{"id": "dagger", "attack_bonus": 4, "damage": "1d4+2"}]}
    bundle, catalog = _bundle_with_preset(inline)
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox(), catalog)
    enemies = engine.encounter_presets()[0]["enemies"]
    assert enemies[0]["hp"] == 7
    assert enemies[0]["attacks"][0]["id"] == "dagger"


def test_mixing_ref_and_creature_in_one_preset_is_refused(records) -> None:
    with pytest.raises(EncounterRefError, match="mixes ref and creature"):
        resolve_creature_refs(
            records, [{"ref": {"source": "mod", "kind": "monster", "id": "x"}, "count": 1}],
        )


def test_overrides_change_a_fact_the_creature_has(records) -> None:
    enemies = resolve_creature_refs(
        records, [{"id": "wolf-1", "creature": "wolf", "overrides": {"hp": 6}}],
    )
    assert enemies[0]["hp"] == 6
    assert enemies[0]["armor_class"] == records["wolf"]["armor_class"]
    validate_enemy_profiles(enemies)


def test_overrides_may_not_invent_a_fact(records) -> None:
    """目录里没有的字段说明写作的人在描述另一只怪——那该新建目录条目。"""

    with pytest.raises(EncounterRefError, match="not a fact of this creature"):
        resolve_creature_refs(
            records, [{"creature": "wolf", "overrides": {"legendary_actions": []}}],
        )


def test_overrides_may_not_set_the_instance_id(records) -> None:
    with pytest.raises(EncounterRefError, match="may not set id"):
        resolve_creature_refs(
            records, [{"id": "wolf-1", "creature": "wolf", "overrides": {"id": "other"}}],
        )


def test_position_and_initiative_belong_to_the_encounter(records) -> None:
    enemies = resolve_creature_refs(
        records, [{"id": "wolf-1", "creature": "wolf", "position": 15,
                   "initiative_modifier": 3}],
    )
    assert enemies[0]["position"] == 15
    assert enemies[0]["initiative_modifier"] == 3


def test_the_id_defaults_to_the_creature(records) -> None:
    enemies = resolve_creature_refs(records, [{"creature": "wolf"}])
    assert enemies[0]["id"] == "wolf"


def test_a_resolved_preset_passes_the_authoritative_validation(presets) -> None:
    """解析出来的形状必须就是 combat.start 认的形状，不能是"差不多"。"""

    for preset in presets.values():
        validate_enemy_profiles(preset["enemies"])


def _bundle_with_preset(enemy: dict):
    """A bundle whose encounter catalog holds one inline preset."""

    bundle = RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")
    catalog = deepcopy(bundle.get("encounter_catalog", "srd_training_encounters"))
    catalog["presets"] = [{"id": "inline_only", "difficulty": "low", "enemies": [enemy]}]
    return bundle, catalog


def test_a_broken_creature_ref_drops_only_its_own_preset(bundle) -> None:
    """一个坏掉的引用只该让这一条预设消失。

    `encounter_presets()` 被 `gameplay_view` 对每个观看者调用；让异常穿出去，
    等于一张表里所有人一起看不到战斗面板。fail closed 仍然成立：查找这一条
    得到的是"没有"，所以它的 `combat.start` 会被拒，而不是换一只怪顶上。
    """

    catalog = deepcopy(bundle.get("encounter_catalog", "srd_training_encounters"))
    catalog["presets"] = [
        {"id": "broken", "difficulty": "low",
         "enemies": [{"id": "wolf-1", "creature": "dire-wombat"}]},
        {"id": "healthy", "difficulty": "low", "enemies": [{"id": "wolf-1", "creature": "wolf"}]},
    ]
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox(), catalog)

    assert [preset["id"] for preset in engine.encounter_presets()] == ["healthy"]
    assert engine._preset("broken") is None
    assert engine._preset("healthy") is not None
