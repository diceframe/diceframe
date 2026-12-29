"""G16：GM 用一条裁定原语施加 / 移除规则书里的状态。

状态不是"一个数字"，它是规则书里的一个条目：GM 必须先知道它是什么，才能
在桌上裁它。所以这里钉两件事——只有规则书状态能被手工施加（来源绑定效应
不行），以及施加/移除走的事件与法术施加条件完全一致。
"""

from __future__ import annotations

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.check_modes import condition_flags
from src.rulesets.dnd2024.combat.primitives import INTENT_TYPES

from dnd2024_monk_common import SequenceRng
from test_dnd2024_combat import _instance, _start


def _state(instance):
    return ruleset_runtime.state(instance)


def _combat():
    engine, instance = _instance()
    _start(engine, instance)
    return engine, instance


def _apply(engine, instance, resolved: dict) -> list[dict]:
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _declare(
    engine, instance, *, condition: str, action: str = "apply",
    target_id: str = "enemy:goblin-1", submitted_by: str = "gm",
    duration: object = None,
) -> dict:
    state = _state(instance)
    return engine.resolve_intent(instance, {
        "intent_id": f"gm-cond-{condition}-{action}-{state['version']}-{target_id}",
        "type": "gm_condition",
        "expected_version": int(state.get("version", 0) or 0),
        **({"duration": duration} if duration is not None else {}),
        "submitted_by": submitted_by,
        "target_id": target_id,
        "condition": condition,
        "action": action,
    }, SequenceRng([]))


def _actor_conditions(instance, actor_id: str) -> dict:
    """直接读权威状态，不读视图——视图只反映基础值，会让"没生效"假绿。"""

    combat = _state(instance)["combat"]
    if actor_id.startswith("enemy:"):
        enemy = (combat.get("enemies") or {}).get(actor_id.removeprefix("enemy:")) or {}
        return enemy.get("conditions") or {}
    raw = actor_id.removeprefix("player:")
    sheet = instance.players[raw].get("character_sheet") or {}
    canonical = sheet.get("ruleset_character") or sheet
    return canonical.get("conditions") or {}


def _flags(engine, instance, actor_id: str) -> dict:
    return condition_flags(engine.catalog.conditions, _actor_conditions(instance, actor_id))


def test_the_catalog_separates_states_from_source_bound_effects():
    engine, _instance_ = _combat()
    appliable = engine.catalog.gm_appliable_conditions()

    # 14 个无等级 SRD 状态（Exhaustion 后置）加 S0-F17 的 dazed 载体。
    assert set(appliable) == {
        "blinded", "charmed", "dazed", "deafened", "enfeebled", "frightened",
        "grappled",
        "incapacitated", "invisible", "paralyzed", "petrified", "poisoned",
        "prone", "restrained", "stunned", "unconscious",
    }
    # 来源绑定效应仍在运行时注册表里（解释器要读它们的 flag），但不可手工施加。
    assert "blessed" in engine.catalog.conditions
    assert engine.catalog.conditions["blessed"]["kind"] == "effect"
    assert "blessed" not in appliable


def test_apply_a_state_and_the_ledger_shows_the_gm_as_its_source():
    engine, instance = _combat()
    events = _apply(engine, instance, _declare(engine, instance, condition="poisoned"))

    applied = [event for event in events if event["type"] == "condition.applied"]
    assert applied and applied[0]["source"] == "gm"
    assert applied[0]["condition"] == "poisoned"
    assert _actor_conditions(instance, "enemy:goblin-1")["poisoned"]["source"] == "gm"


def test_grappled_and_restrained_become_speed_zero():
    for condition in ("grappled", "restrained"):
        engine, instance = _combat()
        _apply(engine, instance, _declare(engine, instance, condition=condition))
        assert _flags(engine, instance, "enemy:goblin-1")["speed_zero"] is True


def test_petrified_implies_incapacitation_and_auto_failed_str_dex_saves():
    engine, instance = _combat()
    _apply(engine, instance, _declare(engine, instance, condition="petrified"))

    flags = _flags(engine, instance, "enemy:goblin-1")
    assert flags["incapacitated"] is True
    assert flags["auto_fail_saves"] == {"str", "dex"}


def test_a_player_target_works_too():
    engine, instance = _combat()
    _apply(engine, instance, _declare(
        engine, instance, condition="frightened", target_id="player:gm",
    ))

    assert "frightened" in _actor_conditions(instance, "player:gm")


def test_only_the_gm_can_declare_a_condition():
    engine, instance = _combat()
    result = _declare(engine, instance, condition="poisoned", submitted_by="p1")

    assert result["ok"] is False
    assert "only the GM" in result["error"]


def test_a_source_bound_effect_cannot_be_handed_out():
    engine, instance = _combat()
    result = _declare(engine, instance, condition="blessed")

    assert result["ok"] is False
    assert "not a condition the GM can apply" in result["error"]


def test_unknown_condition_is_refused():
    engine, instance = _combat()
    result = _declare(engine, instance, condition="not_a_condition")

    assert result["ok"] is False


def test_remove_can_clear_a_source_bound_effect():
    engine, instance = _combat()
    # 模拟法术产物：效应由来源写入，不是 GM 施加的。
    combat = _state(instance)["combat"]
    combat["enemies"]["goblin-1"]["conditions"]["blurred"] = {"source": "spell"}

    _apply(engine, instance, _declare(
        engine, instance, condition="blurred", action="remove",
    ))

    assert "blurred" not in _actor_conditions(instance, "enemy:goblin-1")


def test_repeat_apply_refreshes_instead_of_stacking():
    engine, instance = _combat()
    _apply(engine, instance, _declare(engine, instance, condition="poisoned"))
    _apply(engine, instance, _declare(engine, instance, condition="poisoned"))

    conditions = _actor_conditions(instance, "enemy:goblin-1")
    assert list(conditions).count("poisoned") == 1
    assert conditions["poisoned"]["source"] == "gm"


def test_bad_action_missing_target_and_non_actor_are_refused():
    engine, instance = _combat()

    bad_action = _declare(engine, instance, condition="poisoned", action="grant")
    assert bad_action["ok"] is False and "apply or remove" in bad_action["error"]

    assert _declare(engine, instance, condition="poisoned", target_id="enemy:nobody")["ok"] is False
    assert _declare(engine, instance, condition="poisoned", target_id="table")["ok"] is False


def test_the_intent_is_part_of_the_combat_contract():
    assert "gm_condition" in INTENT_TYPES


def test_every_gm_state_carries_a_name_and_a_rules_summary():
    engine, _instance_ = _combat()
    catalog = engine.catalog.condition_catalog()

    assert len(catalog) == 16
    for row in catalog:
        assert row["name"] and row["name"] != row["id"], row["id"]
        assert len(row["summary"]) > 10, row["id"]
        assert row["effects"], row["id"]


def test_the_definition_carries_the_flags_the_engine_will_use():
    engine, _instance_ = _combat()
    definition = engine.catalog.condition_definition("restrained")

    assert definition is not None
    assert definition["effects"]["speed_zero"] is True
    # 效应不是规则书状态，没有定义可读。
    assert engine.catalog.condition_definition("blessed") is None


def test_only_the_gm_view_carries_the_catalog():
    engine, instance = _combat()

    gm_view = engine.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    player_view = engine.gameplay_view(instance, viewer_id="p1", viewer_is_gm=False)

    assert len(gm_view["combat"]["condition_catalog"]) == 16
    assert player_view["combat"]["condition_catalog"] == []


def test_both_locales_localise_every_state():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "templates/rulesets/dnd2024_srd/locales"
    for locale in ("en", "zh-CN"):
        labels = json.loads(
            (root / locale / "combat_catalogs/srd_combat_core.json").read_text(
                encoding="utf-8"
            )
        )["fields"]["labels"]
        for condition_id in (
            "blinded", "charmed", "deafened", "frightened", "grappled",
            "incapacitated", "invisible", "paralyzed", "petrified", "poisoned",
            "prone", "restrained", "stunned", "unconscious",
        ):
            assert labels.get(f"condition.{condition_id}"), (locale, condition_id)
            assert labels.get(f"condition.{condition_id}.summary"), (locale, condition_id)


def test_the_effects_live_in_their_own_section_with_a_named_source():
    engine, _instance_ = _combat()
    catalog = engine.catalog

    # 15 条法术/特性/精通产物 + Steady Aim 的速度归零（#829 引入）
    # + S0-SP5 的三条（mage_armored / barkskinned / acid_arrow_acid）
    # + S0-SP8 的一条（searing_smite_burning，回合开始的 tick）。
    # + S0-SP9 的一条（shining_smite_shining：五尺明亮光、对它的攻击有
    #   优势、不能受益于隐形）。
    # + S0-SP10 的三条（long_strider 的速度 +10、divine_favored 的命中附伤、
    #   expeditious_retreat_active 授予的附赠动作 Dash）。
    # + S0-SP-ACC3 的一条（phantasmal_killer_nightmare：回合末再付 4d10 的 tick
    #   + 攻击劣势 + 能力检定劣势）。
    # + heroism 的一条：它一直是悬空引用（`spell_effects.heroism` 指向一条不存在
    #   的状态，施放零效果），补成 `condition_effects` 条目后 25 → 26。
    # + S0-MV S1 的两条：fly（速度授予）与 shield_of_faith（AC 平加值，从状态名
    #   硬编码搬进声明）→ 28。
    # + S0-MV S2 的两条：hasted / slowed → 30；S0-SUMMON S2 的
    #   web_bolt_slowed（速度归零）→ 32；物种霜之寒触（goliath_frost_chill）→ 33。
    # + S0-MM14 的 slowing_breath（龙息条件效果）→ 34。
    # + S0-MM14 C3 的六条龙类传奇动作条件效果（scorching_sands / freezing_burst /
    #   cloud_of_insects / giggling_magic_d6 / giggling_magic_d8 / noxious_miasma）
    #   → 40。
    # + S0-MM14B 的 weakening_breath_d4/d6/d10（金龙龙息 Str 劣势 + 伤害掷骰减值）→ 43。
    # + R2 resurrection_tax gives disadvantage and forbids spellcasting until a Long Rest.
    assert len(catalog.effects) == 44
    for effect_id, entry in catalog.effects.items():
        assert entry["kind"] == "effect"
        assert str(entry.get("source_ref") or ""), effect_id
    # 合并视图仍包含它们：解释器按 flag 取值，行为不变。
    assert "blessed" in catalog.conditions and "blurred" in catalog.conditions


def test_effects_are_found_from_their_source_without_a_stored_back_pointer():
    engine, _instance_ = _combat()
    catalog = engine.catalog

    assert catalog.effects_for_source("feature:brutal_strike") == ["hamstrung"]
    assert catalog.effects_for_source("feature:stunning_strike") == [
        "staggered", "staggered_opening",
    ]
    assert catalog.effects_for_source("mastery:vex") == ["next_attack_advantage"]
    assert catalog.effects_for_source("nobody:none") == []


def test_a_condition_cannot_be_declared_as_both_a_state_and_an_effect():
    """合并视图里效应会盖掉同名的规则书状态；那必须是一次加载失败，而不是静默覆盖。"""
    from copy import deepcopy

    import pytest

    from src.rulesets.dnd2024 import Dnd2024Runtime
    from src.rulesets.dnd2024.combat.catalog import CombatCatalogError, Dnd2024CombatCatalog

    base = Dnd2024Runtime().load_bundle("en")
    effects = deepcopy(base.get("combat_catalog", "srd_combat_core")["condition_effects"])

    class _Bundle:
        def get(self, kind, ident=None):
            if kind == "combat_catalog":
                raw = deepcopy(base.get(kind, ident))
                raw["condition_effects"] = deepcopy(effects)
                return raw
            return base.get(kind, ident)

        def list(self, kind):
            return base.list(kind)

    # 原样加载不变。
    Dnd2024CombatCatalog.from_bundle(_Bundle())

    effects["prone"] = {"kind": "effect", "source_ref": "spell:fake", "speed_zero": True}
    with pytest.raises(CombatCatalogError, match="both sections"):
        Dnd2024CombatCatalog.from_bundle(_Bundle())


def test_a_condition_duration_must_be_a_marker_the_engine_can_honour():
    engine, instance = _combat()

    # 认不出的时长既不会到期、也不随战斗结束清除，状态会一直留在角色卡上。
    # 带来源的标记对 GM 施加的状态同样永远不会到期（它没有来源生物）。
    for bad in ("3 rounds", "1 hour", "caster_turn_end", 10):
        resolved = _declare(engine, instance, condition="poisoned", duration=bad)
        assert resolved["ok"] is False, bad
        assert "condition duration must be one of" in resolved["error"], bad

    events = _apply(
        engine, instance, _declare(engine, instance, condition="poisoned", duration="combat"),
    )
    applied = [event for event in events if event["type"] == "condition.applied"]
    assert applied[0]["duration"] == "combat"
    stored = _actor_conditions(instance, "enemy:goblin-1")["poisoned"]
    assert stored["duration"] == "combat"


def test_turn_end_applied_on_the_actors_own_turn_gets_one_more_boundary():
    engine, instance = _combat()
    actor = str((_state(instance)["combat"].get("economy") or {}).get("actor_id") or "")
    assert actor == "player:gm"
    events = _apply(engine, instance, _declare(
        engine, instance, condition="stunned", target_id=actor, duration="target_turn_end"))
    applied = [event for event in events if event.get("type") == "condition.applied"]
    # 在目标自己的回合里挂"到其下个回合结束"：多撑一个回合边界（GAP-45）。
    assert applied and applied[-1].get("expires_after") == 2


def test_turn_end_applied_on_someone_elses_turn_keeps_one_boundary():
    engine, instance = _combat()
    events = _apply(engine, instance, _declare(
        engine, instance, condition="stunned", duration="target_turn_end"))
    applied = [event for event in events if event.get("type") == "condition.applied"]
    assert applied and "expires_after" not in applied[-1]
