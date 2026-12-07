"""S1：预设遭遇用引用指向目录，而不是复制一份 stat block。

这一层守的是\"同一只怪只有一个定义\"。内联副本不会报错，只会某天和目录分叉——
自带预设里的狼就是这样丢了 traits 与 prone rider，于是它在野外遭遇里会绊倒人、
在教学遭遇里不会。
"""

from __future__ import annotations

import json
import random
from copy import deepcopy
from pathlib import Path

import pytest

from src.rulesets.bundle import RulesetBundleLoader
from src.rulesets.dnd2024.combat.engine import Dnd2024CombatEngine
from src.rulesets.dnd2024.combat.statblock import movement_budget
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.encounters import (
    EncounterRefError,
    monster_records,
    resolve_creature_refs,
)
from src.rulesets.dnd2024.play.contracts import EncounterAccess
from src.engine.modules import ruleset_runtime
from tests.rulesets.test_dnd2024_encounter_gate import _runtime_instance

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


def _start_preset(runtime, instance, preset_id: str) -> dict:
    """开一场预设遭遇，返回 ``dnd2024.combat.started`` 事件里的敌人快照。"""

    intent = {
        "intent_id": f"preset-{preset_id}", "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "submitted_by": "gm", "encounter_preset_id": preset_id, "enemies": [],
    }
    resolved = runtime.resolve_intent(instance, intent, random.Random(7))
    assert resolved["ok"] is True, resolved.get("error")
    for event in resolved["event_batch"]["events"]:
        if event["type"] == "dnd2024.combat.started":
            return event
    raise AssertionError("combat.start emitted no started event")


def test_a_resolved_preset_keeps_the_catalog_walking_speed() -> None:
    """引用不能把速度换成缺省 30：狼在目录里是 40，开战后还得是 40。

    目录只给 ``speeds``，不给旧标量 ``speed``；结算层从前读
    ``raw.get("speed", 30)``，于是 40 被 30 顶掉——同一只狼在野外 40、在
    教学遭遇 30。``speed`` 是步行速度这一个事实，不能有第二个来源。
    """

    runtime, instance = _runtime_instance()
    started = _start_preset(runtime, instance, "crypt_pair")
    assert started["enemies"]["wolf-1"]["speed"] == 40
    assert started["enemies"]["wolf-1"]["speeds"]["walk"] == 40
    assert started["enemies"]["skeleton-1"]["speed"] == 30


def _start_sandbox(runtime, instance, enemy: dict, tag: str) -> dict:
    """以 sandbox 模式开一场单人遭遇，返回 started 事件里的敌人快照。"""

    resolved = runtime.resolve_intent(instance, {
        "intent_id": f"{tag}-start", "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "submitted_by": "gm", "mode": "sandbox", "enemies": [enemy],
    }, random.Random(11))
    assert resolved["ok"] is True, resolved.get("error")
    started = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.combat.started"
    )
    return started["enemies"][enemy["id"]]


def test_flight_is_another_kind_of_walking() -> None:
    """飞行速度生效，只是表现为"另一种步行"：飞得快的单位移动力更高。

    地图没有竖轴，飞行不产生第三种移动，但它确实让这只怪更快——所以预算
    取 ``max(walk, fly)``。蝙蝠因此拿 30 尺，而不再是把它按在地上当作 5 尺的
    爬虫（那是把它变慢，不是把飞行变成步行）。
    """

    runtime, instance = _runtime_instance()
    bat = {
        "id": "bat-1", "name": "Bat", "hp": 1, "armor_class": 12,
        "speeds": {"walk": 5, "fly": 30},
        "attacks": [{"id": "bite", "attack_bonus": 0, "damage": "1"}],
    }
    enemy = _start_sandbox(runtime, instance, bat, "bat")
    assert enemy["speed"] == 30
    # 原始速度表照旧完整投影，GM 仍看得见它只能飞。
    assert enemy["speeds"] == {"walk": 5, "fly": 30}


def test_a_flight_speed_slower_than_walking_does_not_lower_the_budget() -> None:
    """飞得比走得慢时按走的算：预算是上限，不是平均数。"""

    runtime, instance = _runtime_instance()
    awkward = {
        "id": "awkward-1", "name": "Awkward", "hp": 5, "armor_class": 12,
        "speeds": {"walk": 30, "fly": 10},
        "attacks": [{"id": "slam", "attack_bonus": 0, "damage": "1"}],
    }
    assert _start_sandbox(runtime, instance, awkward, "awkward")["speed"] == 30


def test_a_creature_that_only_flies_still_moves() -> None:
    """没有步行速度的怪物不能变成 0：它的飞行就是它的移动。"""

    runtime, instance = _runtime_instance()
    hovering = {
        "id": "hover-1", "name": "Hovering", "hp": 5, "armor_class": 12,
        "speeds": {"fly": 40},
        "attacks": [{"id": "sting", "attack_bonus": 0, "damage": "1"}],
    }
    assert _start_sandbox(runtime, instance, hovering, "hover")["speed"] == 40


def test_climb_and_swim_speeds_do_not_raise_the_budget() -> None:
    """攀爬与游泳暂不表达——否则墙行术会让一只蛇在平地上跑 30 尺。

    它们说的是"这类地形便宜"，而地图还不知道哪一格是墙、是水。把它们算进
    预算不是补偿，是凭空造出一个规则上不存在的速度。
    """

    runtime, instance = _runtime_instance()
    snake = {
        "id": "snake-1", "name": "Snake", "hp": 5, "armor_class": 12,
        "speeds": {"walk": 5, "climb": 30, "swim": 30},
        "attacks": [{"id": "bite", "attack_bonus": 0, "damage": "1"}],
    }
    enemy = _start_sandbox(runtime, instance, snake, "snake")
    assert enemy["speed"] == 5
    assert enemy["speeds"] == {"walk": 5, "climb": 30, "swim": 30}


def test_every_catalog_creature_is_priced_by_walking_or_flying_only() -> None:
    """目录 176 只怪逐条核：预算 = max(walk, fly)，且从不偏高。

    这条钉的是"以后别改成 ``max(speeds)``"。用真实目录而不是构造样本，因为
    坑在数据里：39 只飞得比走得快，34 只走得比 15 尺慢，还有只给飞行速度的。
    """

    from src.rulesets.bundle import RulesetBundleLoader

    bundle = RulesetBundleLoader(ROOT / "templates" / "rulesets").load("dnd2024_srd", "en")
    records = monster_records(bundle)
    assert len(records) > 150
    faster_by_air = 0
    #: 有怪物的攀爬 / 游泳 / 掘穴超过它的步行与飞行——这些正是会被
    #: ``max(speeds)`` 误抬的样本。为零就说明这条用例在空转。
    tempted = 0
    for creature_id, record in records.items():
        speeds = record.get("speeds") or {}
        walk = int(speeds.get("walk", 0) or 0)
        fly = int(speeds.get("fly", 0) or 0)
        expected = max(walk, fly)
        assert movement_budget(speeds) == expected, creature_id
        if fly > walk:
            faster_by_air += 1
        if any(int(speeds.get(mode, 0) or 0) > expected for mode in ("climb", "swim", "burrow")):
            tempted += 1
    assert faster_by_air > 10, "目录里飞行更快的怪变少了，这条用例可能已失去意义"
    assert tempted > 0, "没有一只怪的攀爬/游泳超过步行，这条规则没被数据考到"


def test_a_resolved_preset_keeps_the_initiative_modifier_from_dex() -> None:
    """先攻修正按敏捷派生：骷髅 +3、狼 +2，与旧内联副本逐字相同。

    目录不带 ``initiative_modifier``，从前缺省 0，三只怪的先攻一起掉成 +0。
    旧值本来就不是手填的，是敏捷的函数——所以派生，而不是要求内容补字段。
    """

    runtime, instance = _runtime_instance()
    started = _start_preset(runtime, instance, "crypt_pair")
    modifiers = {
        row["actor_id"]: row["modifier"] for row in started["initiative_rolls"]
        if row.get("kind") == "enemy"
    }
    assert modifiers == {"enemy:skeleton-1": 3, "enemy:wolf-1": 2}


def test_a_resolved_preset_keeps_its_localized_names() -> None:
    """名字与攻击名都要留在中文里：引用解析不能把 locale 一起丢掉。

    解析后的记录只有战场 id（``wolf-1``），文案却是按目录 id 索引的；不带
    ``profile_id`` 就查不到，界面上的狼会变回 "Wolf"。攻击同理：目录按实例
    给 id 加后缀（``bite-0``），文案按基名（``bite``）索引。
    """

    bundle = RulesetBundleLoader(ROOT / "templates" / "rulesets").load(
        "dnd2024_srd", "zh-CN",
    )
    engine = Dnd2024CombatEngine(bundle, EncounterAccess.sandbox())
    enemies = {e["id"]: e for p in engine.encounter_presets() for e in p["enemies"]}
    assert enemies["wolf-1"]["name"] == "狼"
    assert enemies["skeleton-1"]["name"] == "骷髅"
    assert enemies["goblin-warrior-1"]["name"] == "哥布林战士"
    assert [a["name"] for a in enemies["goblin-warrior-1"]["attacks"]] == ["弯刀", "短弓"]
    assert enemies["wolf-1"]["attacks"][0]["name"] == "啃咬"


# ---- 审核修订 ----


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
