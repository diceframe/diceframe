"""S4：`combat.start` 的预算硬门。

三条事实要分开测，因为它们各自会以不同方式悄悄坏掉：

1. 超预算的 roster 在开战前被拒（而不是打起来才发现）；
2. **能定价**与**便宜**不是一回事——缺 CR 的 roster 没有结论，AI 路径必须拒；
3. 手写 sandbox stat block 缺 CR 时放行，这是刻意留的口子而不是漏掉的分支。
"""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import game_config
from src.engine.modules import ruleset_runtime
from src.commands.round_effects import apply_ruleset_combat_signal
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.encounters import (
    EncounterPricing,
    GateResult,
    load_budget,
    monster_records,
)
from src.rulesets.dnd2024.encounters.temporary import (
    require_statblock_matches_cr,
    temporary_encounter_budget,
    validate_final_temporary_enemies,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

ROOT = Path(__file__).resolve().parents[2]


def _runtime_instance() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "encounter-gate", "bot"),
        world_id="default_fantasy", rule_id="dnd2024_srd",
        gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    for uid, preset_id, name in (
        ("gm", "stalwart_guardian", "Arden"),
        ("ally", "curious_arcanist", "Mira"),
    ):
        preset = next(item for item in choices["quick_presets"] if item["id"] == preset_id)
        character = runtime.finalize_character(
            None, {**preset["draft"], "locale": "en", "name": name},
        )
        instance.players[uid] = {"character_name": name, "character_sheet": character}
    assert instance.bind_ruleset_runtime(
        instance.players["gm"]["character_sheet"]["rule_binding"],
    )
    return runtime, instance


def _enemy(enemy_id: str, *, hp: int, cr: str, attack_bonus: int = 5) -> dict:
    return {
        "id": enemy_id, "name": enemy_id.upper(), "cr": cr,
        "hp": hp, "armor_class": 13, "speed": 30,
        "attacks": [{"id": "bite", "name": "Bite", "attack_bonus": attack_bonus,
                     "damage": "1d6+2", "range": 5, "long_range": 5}],
    }


def _start(runtime, instance, enemies: list[dict], **extra) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    return runtime.resolve_intent(instance, {
        "intent_id": f"gate-{version}", "type": "combat.start",
        "expected_version": version, "submitted_by": "gm",
        "mode": "sandbox", "enemies": enemies, **extra,
    }, random.Random(7))


def _armed(runtime, instance) -> None:
    apply_ruleset_combat_signal(instance, {"combat_command": "start"}, runtime)


# ---- 定价本身 ----


def test_pricing_reports_unpriced_instead_of_undercounting() -> None:
    """一只算不出的怪不能当"免费"——整份 roster 因此没有结论。"""

    runtime, instance = _runtime_instance()
    pricing = EncounterPricing.for_instance(instance, runtime.load_bundle("en"))
    result = pricing.price([
        {"creature_id": "wolf", "count": 2},
        {"name": "unheard-of thing", "hp": 10},
    ])
    assert isinstance(result, GateResult)
    assert result.verdict is None
    assert result.unpriced == ("unheard-of thing",)
    assert result.blocked is False


def test_pricing_uses_the_catalog_not_the_caller() -> None:
    runtime, instance = _runtime_instance()
    pricing = EncounterPricing.for_instance(instance, runtime.load_bundle("en"))
    result = pricing.price([{"creature_id": "ogre", "count": 1}])
    assert result.verdict is not None
    assert result.verdict.xp == 450


def test_the_shipped_budget_is_the_one_we_price_with() -> None:
    runtime, _instance = _runtime_instance()
    budget = load_budget(runtime.load_bundle("en"))
    assert budget.party_budget((1, 1), "high") == 200
    assert len(monster_records(runtime.load_bundle("en"))) > 100


# ---- combat.start 硬门 ----


def test_a_roster_far_past_the_budget_never_starts() -> None:
    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    # 两只食人魔 = 900 XP，两个 1 级角色的 2× 高档预算只有 400。
    enemies = [_enemy("ogre-a", hp=68, cr="2", attack_bonus=6),
               _enemy("ogre-b", hp=68, cr="2", attack_bonus=6)]
    validate_enemy_profiles(enemies)

    resolved = _start(runtime, instance, enemies)

    assert resolved["ok"] is False
    assert "XP" in str(resolved.get("error") or "")
    assert ruleset_runtime.state(instance).get("combat", {}).get("status") != "active"


def test_an_on_tier_roster_still_starts() -> None:
    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("goblin-a", hp=10, cr="1/4", attack_bonus=4),
               _enemy("goblin-b", hp=10, cr="1/4", attack_bonus=4)]
    validate_enemy_profiles(enemies)

    resolved = _start(runtime, instance, enemies)
    assert resolved["ok"] is True, resolved
    runtime.apply_event_batch(instance, resolved["event_batch"])

    assert ruleset_runtime.state(instance).get("combat", {}).get("status") == "active"


def test_an_ai_encounter_without_a_cr_is_refused() -> None:
    """临时遭遇必须能定价：没有 CR 的草稿不许被当成"便宜"放进来。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("thing", hp=10, cr="1/4", attack_bonus=4)]
    enemies[0].pop("cr")
    validate_enemy_profiles(enemies)

    resolved = _start(runtime, instance, enemies, temporary_encounter=True)

    assert resolved["ok"] is False
    assert "challenge rating" in str(resolved.get("error") or "")


def test_a_hand_written_statblock_without_a_cr_is_allowed() -> None:
    """手写自由遭遇由 GM 定价；这里没有 CR 就不表态，而不是拦下整张桌子。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("thing", hp=10, cr="1/4", attack_bonus=4)]
    enemies[0].pop("cr")
    validate_enemy_profiles(enemies)

    resolved = _start(runtime, instance, enemies)
    assert resolved["ok"] is True, resolved
    runtime.apply_event_batch(instance, resolved["event_batch"])

    assert ruleset_runtime.state(instance).get("combat", {}).get("status") == "active"


def test_a_declared_xp_cannot_price_a_roster_cheaper_than_its_cr() -> None:
    """内联档案自带 ``xp`` 时按 CR 定价：否则写个 ``xp: 1`` 就能绕过整道门。

    12 只 CR 1/4 是 600 XP，对两个 1 级角色超过 2× 高档预算（200）。给每只
    补一个 ``"xp": 1`` 曾经让同一份 roster 以 12 XP 通过——预算门于是变成了
    "谁写 xp 谁说了算"。
    """

    runtime, instance = _runtime_instance()
    honest = [_enemy(f"goblin-{i}", hp=7, cr="1/4") for i in range(12)]
    refused = _start(runtime, instance, honest)
    assert refused["ok"] is False
    assert "2x the high budget" in refused["error"]

    runtime, instance = _runtime_instance()
    relabelled = [
        {**_enemy(f"goblin-{i}", hp=7, cr="1/4"), "xp": 1} for i in range(12)
    ]
    also_refused = _start(runtime, instance, relabelled)
    assert also_refused["ok"] is False
    assert "2x the high budget" in also_refused["error"]


def test_an_empty_party_is_a_refusal_not_an_exception() -> None:
    """没有角色时定价层无法给结论——那是"不能开"，不是引擎崩了。

    从前 ``verdict_of`` 抛的 ``EncounterBudgetError`` 不经过 intent 校验的
    错误类型，于是裸异常穿出 ``resolve_intent``，上层看到的是 500 而不是
    一句可读的拒绝。
    """

    runtime, instance = _runtime_instance()
    instance.players.clear()
    result = _start(runtime, instance, [_enemy("ogre", hp=59, cr="2")])
    assert result["ok"] is False
    assert "no characters" in result["error"]


# ---- 审核修订：一致性校验 fail closed ----


def _draft(damage: object, *, cr: str = "1/4", hp: int = 9, armor_class: int = 14,
           attack_bonus: int = 4) -> dict:
    """One AI-shaped stat block; the shape layer accepts every variant used below."""

    return {
        "id": "probe", "name": "Probe", "cr": cr, "hp": hp, "armor_class": armor_class,
        "speed": 30, "position": 30,
        "attacks": [{"id": "bite", "name": "Bite", "attack_bonus": attack_bonus,
                     "damage": damage, "range": 5, "long_range": 5}],
    }


def _party(levels: tuple[int, ...] = (3, 3, 3, 3)) -> EncounterPricing:
    runtime, instance = _runtime_instance()
    shipped = EncounterPricing.for_instance(instance, runtime.load_bundle("en"))
    return EncounterPricing(budget=shipped.budget, levels=levels, catalog=shipped.catalog)


@pytest.mark.parametrize("damage", [
    "1000",                                   # flat damage the engine accepts
    "100d1000", "1d6+200",                    # dice outside the old reader's regex
    [{"dice": "12d12+12", "type": "fire"},    # typed parts, flattened to str() before
     {"dice": "12d12+12", "type": "fire"}],
])
def test_damage_the_check_could_not_read_is_now_priced(damage: object) -> None:
    """形状层放行的每一种伤害写法，一致性校验都必须读得出、比得过。

    旧读法对不是 `NdM±K`（两位骰数、一位加值）的记法返回 0.0：这些全部按
    "平均伤害为 0"通过，而 CR 1/4 的样本上限其实是 11。
    """

    enemy = _draft(damage)
    validate_enemy_profiles([enemy])

    with pytest.raises(ValueError, match="不符"):
        validate_final_temporary_enemies(_party(), [enemy])


def test_an_attack_whose_damage_nobody_can_read_is_refused() -> None:
    """读不出平均伤害不是"伤害为 0"：`None` 在核对 stat block 时就是拒绝。"""

    enemy = {"cr": "1/4", "hp": 9, "armor_class": 14,
             "attacks": [{"attack_bonus": 4, "damage": "造成大量伤害"}]}
    with pytest.raises(ValueError, match="无法核对"):
        require_statblock_matches_cr(_party(), enemy)


def test_a_cr_with_no_catalog_peer_is_refused_and_the_ceiling_says_so() -> None:
    """没有同 CR 的样本就没有可比的上界；这条路上的 stat block 是模型写的。

    `max_cr` 原来只是提示词里的一句话（等级 +5），服务端从不强制：一支 3 级队伍
    能收到自称 CR 6 的 500 血怪，而检查对它完全缺席。
    """

    pricing = _party()
    limits = temporary_encounter_budget(pricing)
    # 队伍上限是 3+5；S0-MM14 C2 把目录扫到 CR 24（Ancient Red Dragon），
    # 所以上限现在由队伍决定是 8，而不是被目录截在 5。
    assert limits["max_cr"] == 8

    veteran = {
        "cr": "25", "hp": 500, "armor_class": 25,
        "attacks": [{"attack_bonus": 15, "damage": "4d12+40"}],
    }
    with pytest.raises(ValueError, match="没有样本"):
        require_statblock_matches_cr(pricing, veteran)


def test_a_creature_the_catalog_can_vouch_for_still_passes() -> None:
    result = validate_final_temporary_enemies(_party(), [_draft("1d6+2", cr="1/4")])
    assert result.verdict is not None and result.verdict.blocked is False


@pytest.mark.parametrize("formula", [
    "1", "1000", "1d4", "2d6+3", "1d8-1", "100d1000", "0d6", "1d1", "101d6",
    "1d1001", "0", "1001", "1d6+200", "make up lots", "2d6 + 3", "",
    " 1d6", "1d6 ", "1 d6", "100d1000+999",
])
def test_the_damage_reading_is_the_engine_s(formula: str) -> None:
    """`encounters` 不能 import `combat`，所以记法在这里重述了一遍。

    这条用例把两份读法钉在一起：引擎的校验层接受的，这里读得出且均值相同；
    引擎拒绝的，这里读不出。两边一旦漂移，先红的是这条。
    """

    from src.rulesets.dnd2024.combat.action_adapter import (
        average_damage,
        validate_damage_formula,
    )
    from src.rulesets.dnd2024.encounters.tables import mean_damage

    try:
        validate_damage_formula(formula)
        accepted = True
    except CombatIntentError:
        accepted = False
    mean = mean_damage(formula)
    assert (mean is not None) is accepted, formula
    if accepted:
        assert mean == average_damage(formula), formula


def test_an_attack_with_typed_parts_sums_its_parts() -> None:
    from src.rulesets.dnd2024.encounters.tables import attack_mean_damage

    parts = [{"dice": "1d6+2", "type": "slashing"}, {"dice": "1d4", "type": "fire"}]
    assert attack_mean_damage(parts) == 5.5 + 2.5
    assert attack_mean_damage("1d6+2") == 5.5
    assert attack_mean_damage([{"dice": "1d6", "type": "fire"}, "lots"]) is None


def test_the_temporary_encounter_messages_follow_the_request_language() -> None:
    """同一条拒绝，请求语言是英文时就是英文；提示词则跟对局语言走。"""

    from src.localization.messages import reset_request_language, set_request_language
    from src.rulesets.dnd2024.director.temporary_encounter import _temporary_prompt

    assert _temporary_prompt("zh-CN").startswith("你是")
    assert _temporary_prompt("en").startswith("You are")
    assert _temporary_prompt("ja").startswith("You are"), "社区语言缺文案时回落英文"

    pricing = _party()
    # CR 6 现在有目录样本（Chimera / Wyvern / Young Brass）；改由 HP 与所报 CR
    # 不符触发拒绝，同样能验证提示语言跟随请求语言。
    veteran = _draft("4d12+40", cr="6", hp=500)
    with pytest.raises(ValueError, match="生命值"):
        validate_final_temporary_enemies(pricing, [veteran])
    token = set_request_language("en")
    try:
        with pytest.raises(ValueError, match="hit points"):
            validate_final_temporary_enemies(pricing, [veteran])
    finally:
        reset_request_language(token)
