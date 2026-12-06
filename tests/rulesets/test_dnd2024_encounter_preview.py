"""S5：`combat.start` 的试算（dry-run）。

三件事各自会以不同方式坏掉，所以分开测：

1. **同一个门**：试算说"能开"，真正提交时就不能被拒——否则它只是个更贵的
   猜测。这里用真实校验器跑分叉出来的副本，所以两边不可能漂移；
2. **两个答案**：能不能开、要花多少钱，是两件事。非 GM 会被拒但仍然能看到
   价格；预设不设门但仍然会被定价；
3. **不留痕**：试算不写账本、不动 revision，连校验器顺手初始化状态都落在
   副本上。
"""

from __future__ import annotations

import random
from copy import deepcopy

import pytest

from src.commands.round_effects import apply_ruleset_combat_signal
from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles
from src.rulesets.dnd2024.encounters import load_budget
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


def _runtime_instance() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "encounter-preview", "bot"),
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


def _armed(runtime, instance) -> None:
    apply_ruleset_combat_signal(instance, {"combat_command": "start"}, runtime)


def _intent(enemies: list[dict] | None = None, **extra) -> dict:
    payload = {
        "intent_id": "preview", "type": "combat.start", "expected_version": 0,
        "mode": "sandbox", **extra,
    }
    if enemies is not None:
        payload["enemies"] = enemies
    return payload


def _ledger(instance) -> list:
    return list(ruleset_runtime.event_ledger(instance))


# ---- 同一个门 ----


def test_a_doomed_roster_is_reported_without_starting_combat() -> None:
    """两只食人魔 = 900 XP；两个 1 级角色的 2× 高档预算只有 400。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("ogre-a", hp=68, cr="2", attack_bonus=6),
               _enemy("ogre-b", hp=68, cr="2", attack_bonus=6)]
    validate_enemy_profiles(enemies)

    result = runtime.preview_encounter_start(instance, _intent(enemies), "gm", True)

    assert result["would_start"] is False
    assert "more than" in result["error"]
    assert result["preview"]["blocked"] is True
    assert result["preview"]["xp"] == 900


def test_the_preview_agrees_with_the_door_it_predicts() -> None:
    """试算说能开 → 真提交必须能开；反过来也一样。这是同一份校验器。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("goblin-a", hp=10, cr="1/4", attack_bonus=4),
               _enemy("goblin-b", hp=10, cr="1/4", attack_bonus=4)]
    validate_enemy_profiles(enemies)

    predicted = runtime.preview_encounter_start(instance, _intent(enemies), "gm", True)
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    resolved = runtime.resolve_intent(instance, {
        "intent_id": "door", "type": "combat.start", "expected_version": version,
        "submitted_by": "gm", "mode": "sandbox", "enemies": enemies,
    }, random.Random(11))

    assert predicted["would_start"] is True
    assert resolved["ok"] is True
    assert resolved["ok"] is predicted["would_start"]


# ---- 两个答案 ----


def test_an_on_tier_roster_previews_its_price() -> None:
    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("goblin-a", hp=10, cr="1/4", attack_bonus=4),
               _enemy("goblin-b", hp=10, cr="1/4", attack_bonus=4)]
    validate_enemy_profiles(enemies)

    result = runtime.preview_encounter_start(instance, _intent(enemies), "gm", True)
    preview = result["preview"]

    assert result["would_start"] is True
    assert preview["source"] == "roster"
    assert preview["xp"] == 100
    assert preview["difficulty"] == "low"
    # 预算阈值随行带回来：面板不需要再去问一次预算表。
    assert preview["thresholds"] == load_budget(runtime.load_bundle("en")).thresholds((1, 1))
    assert preview["blocked"] is False
    assert preview["declared_difficulty"] == ""


def test_a_refused_start_still_reports_its_price() -> None:
    """能不能开与要花多少钱是两件事：非 GM 被拒，价格照样算得出来。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("goblin-a", hp=10, cr="1/4", attack_bonus=4)]
    validate_enemy_profiles(enemies)

    result = runtime.preview_encounter_start(instance, _intent(enemies), "ally", False)

    assert result["would_start"] is False
    assert "only the GM" in result["error"]
    assert result["preview"]["xp"] == 50
    assert result["preview"]["difficulty"] == "low"


def test_an_unpriced_roster_is_not_a_cheap_one() -> None:
    """没有 CR 的手写 stat block 能开（GM 自己定价），但价格一栏必须说"算不出"。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("thing", hp=10, cr="1/4", attack_bonus=4)]
    enemies[0].pop("cr")
    validate_enemy_profiles(enemies)

    result = runtime.preview_encounter_start(instance, _intent(enemies), "gm", True)
    preview = result["preview"]

    assert result["would_start"] is True
    assert preview["unpriced"] == ["thing"]
    assert preview["difficulty"] == ""
    assert preview["xp"] == 0
    assert preview["blocked"] is False


def test_a_preset_is_priced_from_the_expanded_catalog_roster() -> None:
    """预设不设门，但仍然可以被定价——S4 从不给预设报价，S5 只是把数字摆出来。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)

    result = runtime.preview_encounter_start(
        instance, _intent(encounter_preset_id="crypt_pair"), "gm", True,
    )
    preview = result["preview"]

    assert result["would_start"] is True, result
    assert preview["source"] == "preset"
    # 数据标签原样带回，且**不与**算出来的档位做映射（两套词汇表不通译）。
    # 标签是内容契约的词（story），档位是预算算出来的词（low）：这里恰好
    # 一个 story / 一个 low，正说明两者没有被互相翻译。
    assert preview["declared_difficulty"] == "story"
    assert preview["difficulty"] == "low"
    # 骷髅 + 狼经目录解析后各是 cr 1/4（50 XP），共 100。
    assert preview["xp"] == 100
    assert [item["count"] for item in preview["roster"]] == [1, 1]


def test_a_non_gm_cannot_price_a_preset_at_all() -> None:
    """预设目录是 GM 投影：非 GM 拿不到它，所以这里连价格都没有——投影在做事。"""

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)

    result = runtime.preview_encounter_start(
        instance, _intent(encounter_preset_id="crypt_pair"), "ally", False,
    )

    assert result["would_start"] is False
    assert result["preview"] is None


# ---- 不留痕 ----


def test_previewing_writes_nothing() -> None:
    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemies = [_enemy("goblin-a", hp=10, cr="1/4", attack_bonus=4)]
    validate_enemy_profiles(enemies)
    # ``state()`` 交回的是活字典。不复制的话下面比较的是它自己，永远相等——
    # 真正写没写进去，只有拿一份快照对才有答案。
    before_state = deepcopy(ruleset_runtime.state(instance))
    before_version = int(before_state.get("version", 0) or 0)
    before_log = _ledger(instance)

    runtime.preview_encounter_start(instance, _intent(enemies), "gm", True)

    after_state = ruleset_runtime.state(instance)
    assert after_state == before_state
    assert int(after_state.get("version", 0) or 0) == before_version
    assert _ledger(instance) == before_log
    assert after_state.get("combat", {}).get("status") != "active"


def test_only_combat_start_is_previewable() -> None:
    """这不是通用的"我这个动作能不能成"预言机；传别的意图直接拒绝。"""

    runtime, instance = _runtime_instance()

    with pytest.raises(ValueError, match="only combat.start"):
        runtime.preview_encounter_start(
            instance, {"type": "combat.end"}, "gm", True,
        )


def test_a_roster_the_pricer_cannot_read_is_reported_not_raised() -> None:
    """`count: 0` 过不了门；试算该带回的是"算不出价"，而不是一个 500。

    roster 是客户端数据。校验层已经拒了这次 start，定价层读不了同一份 roster
    时只该把原因如实带回——"是拒绝还是异常"正是这一片要分清的事。
    """

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)
    enemy = _enemy("thing", hp=10, cr="1/4")
    enemy["count"] = 0

    result = runtime.preview_encounter_start(instance, _intent([enemy]), "gm", True)

    assert result["would_start"] is False
    assert result["preview"] is None
    assert "count" in result["pricing_error"]


def test_the_gm_flag_is_not_the_callers_to_assert() -> None:
    """门口只认 `submitted_by == gm_uid`：顶着别人的 id 自称 GM，读作非 GM。

    预设的阵容与价格只给 GM；一个自报的 `True` 不能成为发它们的理由。
    """

    runtime, instance = _runtime_instance()
    _armed(runtime, instance)

    forged = runtime.preview_encounter_start(
        instance, _intent(encounter_preset_id="goblin_patrol"), "ally", True,
    )
    assert forged["would_start"] is False
    assert forged["preview"] is None

    real = runtime.preview_encounter_start(
        instance, _intent(encounter_preset_id="goblin_patrol"), "gm", True,
    )
    assert real["preview"] is not None
    assert real["preview"]["source"] == "preset"
