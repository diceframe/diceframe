"""S0-MM11A：stat block 原文入库，以及"只声明"的特质。

GM Agent 叙述一只怪在做什么，素材只能是原文。此前目录里一句都没有：特质只存
`{id}`，动作只有结构化字段。这一片把原文带进来，并给四个需要环境模型的特质一个
明确的位置——记下来，但不假装生效。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.rulesets.dnd2024.combat import primitives
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.monsters.catalog import MonsterCatalog

CATALOG = Path(
    "templates/rulesets/dnd2024_srd/content/monster_catalogs/srd_monsters.json"
)


def _catalog() -> MonsterCatalog:
    return MonsterCatalog(json.loads(CATALOG.read_text(encoding="utf-8")))


def test_every_row_carries_the_printed_text() -> None:
    """全目录不变量：攻击、动作、特质、反应，每一行都能被读出来。"""

    catalog = _catalog()
    missing: list[tuple[str, str]] = []
    for entry in catalog.all():
        for section in ("attacks", "actions", "traits", "reactions"):
            for row in entry.get(section) or []:
                text = row.get("description") or row.get("text") or ""
                if not text.strip() or not str(row.get("name") or "").strip():
                    missing.append((entry["id"], section))

    assert missing == []


def test_the_passive_traits_are_recorded_and_marked() -> None:
    catalog = _catalog()
    entries = list(catalog.all())
    declared = set(primitives.passive_traits())
    recorded = {
        trait["id"]
        for entry in entries
        for trait in entry.get("traits") or []
        if trait.get("settles") is False
    }
    present = {
        trait["id"]
        for entry in entries
        for trait in entry.get("traits") or []
        if trait.get("id") in declared
    }

    # 标了 settles:false 的只能来自闭集；闭集里出现在目录的每条都标了。
    assert recorded <= declared
    assert present == recorded
    # 目录只收 CR≤5；只在 CR6+ 出现的被动 id（如五种复原说明）此时还未入库。
    assert "demonic_restoration" not in recorded


def test_the_trait_closed_sets_agree() -> None:
    assert set(primitives.PASSIVE_TRAITS) <= set(primitives.TRAIT_IDS)
    assert set(primitives.TRAIT_PARAMS) == set(primitives.TRAIT_IDS)
    for trait_id in primitives.PASSIVE_TRAITS - {"hold_breath"}:
        assert primitives.TRAIT_PARAMS[trait_id] == frozenset()


def test_the_importer_and_the_engine_agree_on_the_passive_list() -> None:
    """导入器是独立脚本、不 import 规则集代码，名单只能各写一份——用测试铐住。"""

    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "srd_import_probe", "scripts/rulesets/import_srd_beasts.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert set(module.PASSIVE_TRAITS) == set(primitives.PASSIVE_TRAITS)
    assert set(module.UNSETTLED_PASSIVE_TRAITS) == set(primitives.UNSETTLED_PASSIVE_TRAITS)


def test_hold_breath_keeps_its_stated_duration() -> None:
    """"for 1 hour" 与 "for 15 minutes" 是两个数，不是同一件事。"""

    catalog = _catalog()
    crocodile = next(row for row in catalog.all() if row["id"] == "crocodile")
    trait = next(t for t in crocodile["traits"] if t["id"] == "hold_breath")

    assert trait["params"] == {"minutes": 60}
    assert "1 hour" in trait["text"]


def test_a_settles_flag_that_disagrees_with_the_closed_set_is_refused() -> None:
    """`settles` 不能自由填写：被动特质写 true、主动特质写 false 都拒绝。"""

    from src.rulesets.dnd2024.combat.validation_traits import validate_trait_rows

    with pytest.raises(CombatIntentError, match="settles"):
        validate_trait_rows([{"id": "illumination", "settles": True}], "probe")
    with pytest.raises(CombatIntentError, match="settles"):
        validate_trait_rows([{"id": "flyby", "settles": False}], "probe")

    # 正确的写法两边都通过。
    validate_trait_rows([{"id": "illumination", "settles": False}], "probe")
    validate_trait_rows([{"id": "flyby"}], "probe")
    # 文本字段只接受字符串。
    with pytest.raises(CombatIntentError, match="must be a string"):
        validate_trait_rows([{"id": "flyby", "text": 1}], "probe")


def _attack_stream(with_passive_trait: bool) -> list[tuple]:
    """同一只怪打同一击，带/不带被动特质，事件流应当逐字相同。"""

    from dataclasses import dataclass

    from src.engine.game_instance import GameInstance
    from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
    from src.rulesets.dnd2024.play import EncounterAccess
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime
    from src.rulesets.dnd2024.combat import primitives as combat_primitives

    assert combat_primitives  # 保持导入名清晰

    @dataclass
    class SequenceRng:
        values: list[int]

        def randint(self, minimum: int, maximum: int) -> int:
            value = self.values.pop(0) if self.values else minimum
            assert minimum <= value <= maximum
            return value

    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", f"dnd2024-passive-{with_passive_trait}", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    first = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())

    traits = [{"id": "illumination", "settles": False, "name": "Illumination",
               "text": "The beetle sheds bright light."}] if with_passive_trait else []
    enemy = {
        "id": "beetle-1", "name": "Beetle", "hp": 30, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 10, "size": "small",
        "abilities": {"str": 8, "dex": 12, "con": 10, "int": 1, "wis": 8, "cha": 3},
        "saving_throws": {}, "actions": [], "traits": traits,
        "attacks": [{
            "id": "bite-0", "name": "Bite", "attack_bonus": 3,
            "damage": [{"dice": "1d6+1", "type": "piercing"}], "range": 5,
            "description": "Melee Attack Roll: +3, reach 5 ft. 4 (1d6 + 1) Piercing damage.",
        }],
    }
    started = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }, SequenceRng([20, 1]))
    assert started["ok"] is True, started
    assert engine.apply_batch(instance, started["event_batch"])["applied"] is True

    from src.engine.modules import ruleset_runtime

    combat = ruleset_runtime.state(instance)["combat"]
    combat["turn_index"] = list(combat["initiative"]).index("enemy:beetle-1")
    economy = combat["economy"]
    economy.update({"actor_id": "enemy:beetle-1", "action": 1, "bonus_action": 1})
    resolved = engine.resolve_intent(instance, {
        "intent_id": "bite", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:beetle-1",
        "target_id": "player:gm", "attack_id": "bite-0",
    }, SequenceRng([15, 4]))
    assert resolved["ok"] is True, resolved
    return [(event.get("type"), str(event.get("condition") or "")) for event in resolved["event_batch"]["events"]]


def test_a_passive_trait_never_changes_the_event_stream() -> None:
    """"只声明不结算"要用行为证明：带与不带它，同一击的事件流逐字相同。"""

    assert _attack_stream(False) == _attack_stream(True)


def test_the_gameplay_view_carries_the_text() -> None:
    """数据可读还不够：投影里要真的带着，GM 与前端才拿得到。"""

    from dataclasses import dataclass

    from src.engine.game_instance import GameInstance
    from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
    from src.rulesets.dnd2024.play import EncounterAccess
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime

    @dataclass
    class SequenceRng:
        values: list[int]

        def randint(self, minimum: int, maximum: int) -> int:
            value = self.values.pop(0) if self.values else minimum
            assert minimum <= value <= maximum
            return value

    runtime = Dnd2024Runtime()
    instance = GameInstance(
        game_key=("test", "dnd2024-statblock-text", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    first = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": first}
    assert instance.bind_ruleset_runtime(first["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())

    enemy = {
        "id": "specter-1", "name": "Specter", "hp": 22, "armor_class": 12,
        "speed": 30, "position": 30, "initiative_modifier": 5, "size": "medium",
        "abilities": {"str": 1, "dex": 14, "con": 11, "int": 10, "wis": 10, "cha": 11},
        "saving_throws": {},
        "attacks": [{
            "id": "life-drain-0", "name": "Life Drain", "attack_bonus": 4,
            "damage": [{"dice": "1d8+2", "type": "necrotic"}], "range": 5,
            "description": "Melee Attack Roll: +4, reach 5 ft. 5 (1d8 + 2) Necrotic damage.",
        }],
        "actions": [],
        "traits": [{
            "id": "sunlight_sensitivity", "name": "Sunlight Sensitivity",
            "text": "While in sunlight, the specter has Disadvantage on ability checks.",
            "settles": False,
        }],
    }
    intent = {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [enemy],
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    gm_view = engine.gameplay_view(instance, "gm", True)
    block = gm_view["combat"]["stat_blocks"]["enemy:specter-1"]
    trait = next(t for t in block["traits"] if t["id"] == "sunlight_sensitivity")
    assert trait["text"].startswith("While in sunlight")
    assert trait["settles"] is False
    assert block["attacks"][0]["description"].startswith("Melee Attack Roll")

    # 名单本身不带 stat block：那是所有人都能看的东西，不是 GM 的档案。
    roster = next(
        actor for actor in gm_view["combat"]["actors"]
        if actor["actor_id"] == "enemy:specter-1"
    )
    assert "attacks" not in roster and "traits" not in roster

    # 玩家视角：这条键根本不出现（留个空 dict 也等于告诉玩家这里本该有档案）。
    player_view = engine.gameplay_view(instance, "gm", False)
    assert "stat_blocks" not in player_view["combat"]


def _enemy_with_attack(**attack_changes) -> dict:
    attack = {
        "id": "bite-0", "name": "Bite", "attack_bonus": 3,
        "damage": [{"dice": "1d6", "type": "piercing"}], "range": 5,
    }
    attack.update(attack_changes)
    return {
        "id": "probe-1", "name": "Probe", "hp": 10, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 0, "size": "medium",
        "abilities": {}, "saving_throws": {}, "attacks": [attack], "actions": [],
    }


def test_attack_text_obeys_the_same_cap() -> None:
    from src.rulesets.dnd2024.combat.validation import validate_enemy_profiles

    for description in ("x" * 2001, ""):
        with pytest.raises(CombatIntentError, match="description"):
            validate_enemy_profiles([_enemy_with_attack(description=description)])
    with pytest.raises(CombatIntentError, match="name"):
        validate_enemy_profiles([_enemy_with_attack(name=7)])


def test_every_action_kind_obeys_the_same_cap() -> None:
    from src.rulesets.dnd2024.combat.validation_conversion import validate_convert_action
    from src.rulesets.dnd2024.combat.validation_forms_enemy import validate_form_change
    from src.rulesets.dnd2024.combat.validation_move_grant import validate_grant_move

    cases = [
        (validate_convert_action, {
            "id": "convert-0", "name": "Nimble", "kind": "convert_action",
            "grants": ["dash"],
        }),
        (validate_form_change, {
            "id": "form-0", "name": "Shape", "kind": "form_change",
            "forms": [{"id": "a", "size": "medium"}, {"id": "b", "size": "large"}],
        }),
        (validate_grant_move, {
            "id": "move-0", "name": "Skitter", "kind": "grant_move",
            "distance": {"kind": "fixed", "feet": 10},
        }),
    ]
    for validate, payload in cases:
        validate(payload, "probe")
        for description in ("x" * 2001, ""):
            with pytest.raises(CombatIntentError, match="description"):
                validate({**payload, "description": description}, "probe")


def test_importer_omits_absent_text_and_drops_breath_without_duration() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "srd_import_text_probe", "scripts/rulesets/import_srd_beasts.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    row: dict = {}
    module._put_text(row, "description", "   ")
    assert "description" not in row
    module._put_text(row, "description", " printed ")
    assert row["description"] == "printed"

    assert module.map_traits([{
        "name": "Hold Breath", "desc": "The whale can hold its breath.",
    }]) == []
    kept = module.map_traits([{
        "name": "Hold Breath", "desc": "The whale can hold its breath for 15 minutes.",
    }])
    assert kept[0]["params"] == {"minutes": 15}


def test_catalog_text_never_exceeds_the_cap() -> None:
    catalog = _catalog()
    oversized = [
        (entry["id"], section, len(text))
        for entry in catalog.all()
        for section in ("attacks", "actions", "traits", "reactions")
        for row in entry.get(section) or []
        for text in (row.get("description"), row.get("text"), row.get("name"))
        if isinstance(text, str) and len(text) > primitives.MAX_STATBLOCK_TEXT
    ]

    assert oversized == []


def test_regenerated_catalog_keeps_the_printed_range_gates() -> None:
    catalog = _catalog()
    satyr = next(row for row in catalog.all() if row["id"] == "satyr")
    gladiator = next(row for row in catalog.all() if row["id"] == "gladiator")
    satyr_save = next(a for a in satyr["actions"] if a["kind"] == "save_action")
    gladiator_save = next(a for a in gladiator["actions"] if a["kind"] == "save_action")

    assert (satyr_save["range_ft"], satyr_save["requires_sight"]) == (90, True)
    assert (gladiator_save["range_ft"], gladiator_save["requires_sight"]) == (5, True)
