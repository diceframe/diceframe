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
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.encounters import (
    EncounterPricing,
    GateResult,
    load_budget,
    monster_records,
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
