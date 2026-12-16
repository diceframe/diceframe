"""Shared fixtures for the D&D 2024 class feature runtime v1 tests.

Kept next to the tests (rather than in ``src``) because every helper here is
test scaffolding: a deterministic RNG, a level-1 Monk draft, the real
advancement path to higher levels, and a minimal combat instance.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from src.engine.game_instance import GameInstance
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.engine.modules import ruleset_runtime


@dataclass
class SequenceRng:
    """Deterministic ``randint`` source for authoritative resolution."""

    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum, (minimum, value, maximum)
        return value


def monk_draft(runtime: Dnd2024Runtime, locale: str = "en") -> dict[str, Any]:
    """A level 1 Monk draft whose guided choices follow the bundle."""

    draft: dict[str, Any] = {
        "locale": locale,
        "name": "Monk",
        "level": 1,
        "ability_method": "standard_array",
        "base_abilities": {
            "str": 12, "dex": 14, "con": 13, "int": 8, "wis": 15, "cha": 10,
        },
        "class_ref": "class:monk",
        "species_ref": "species:human",
        "background_ref": "background:acolyte",
        "class_skill_refs": ["skill:acrobatics", "skill:stealth"],
        "equipment_package_ref": "equipment_package:monk_b",
        "background_equipment_package_ref": "equipment_package:acolyte_b",
        "alignment": "neutral",
    }
    choices = runtime.builder_choices(None, draft)
    ability_refs = choices["background_ability_refs"]
    draft["background_ability_bonuses"] = {
        ability_refs[0].split(":", 1)[1]: 2,
        ability_refs[1].split(":", 1)[1]: 1,
    }
    draft["species_size"] = (choices["species_sizes"] or [""])[0]
    draft["species_skill_refs"] = [
        item["ref"] for item in choices["species_skills"]
    ][: choices["species_skill_count"]]
    draft["species_feat_refs"] = [
        item["ref"] for item in choices["species_feats"]
    ][: choices["species_feat_count"]]
    draft["class_tool_refs"] = [
        item["ref"] for item in choices["class_tools"]
    ][: choices["class_tool_count"]]
    draft["language_refs"] = ["language:common", "language:dwarvish", "language:elvish"]
    draft["feat_choice_answers"] = {
        feat["feat_ref"]: {
            spec["id"]: [option["value"] for option in spec["options"]][: int(spec["count"])]
            for spec in feat["specs"]
        }
        for feat in choices["feat_choices"]
    }
    errors = runtime.validate_character(None, draft)
    assert errors == [], errors
    return draft


def advancement_choices(preview: dict[str, Any]) -> dict[str, Any]:
    """Pick the first legal answer for every requirement of one level-up."""

    choices: dict[str, Any] = {}
    for requirement in preview.get("requirements") or []:
        requirement_id = str(requirement["id"])
        if requirement_id == "subclass_ref":
            choices["subclass_ref"] = str(requirement["options"][0]["value"])
        elif requirement_id in {"feat_ref", "epic_boon_ref"}:
            available = [
                option for option in requirement["options"] if option.get("available")
            ]
            choices[requirement_id] = str(available[0]["value"])
        elif requirement.get("kind") == "feature_choice":
            # 特性选项槽是必答的：不回答就无法构造任何一个经过该等级的
            # 角色。这里只挑前几个 available 的具体选项，具体选中什么由
            # 调用方自己的 preview 决定。槽可以要求多选（Expertise 一次两
            # 项），所以按 ``count`` 取，而不是固定取一个。
            #
            # 可重复选项的每次选择还要绑定一个对象（祈唤绑定戏法）：不带
            # 绑定的提交会被服务端拒成"must be bound"，所以这里顺手取第一个
            # 可用的绑定对象，并且不重复用同一个对象。
            #
            # ``count`` 可以显式是 0（池子这一级不给新名额）：`or 1` 会把它
            # 变成"还要选一个"，于是每一级都多提交一次。
            raw_count = requirement.get("count", 1)
            count = 1 if raw_count is None else int(raw_count)
            picked: list[Any] = []
            used: set[tuple[str, str]] = set()
            for option in requirement["options"]:
                if len(picked) >= count:
                    break
                if not option.get("available"):
                    continue
                ref = str(option["value"])
                bind = [
                    row for row in option.get("bind_options") or []
                    if row.get("available")
                ]
                if bind:
                    bound = str(bind[0]["value"])
                    if (ref, bound) in used:
                        continue
                    used.add((ref, bound))
                    picked.append({"ref": ref, "object_ref": bound})
                elif ref not in {str(item.get("ref") if isinstance(item, dict) else item) for item in picked}:
                    picked.append(ref)
            choices.setdefault("feature_choices", []).append({
                "owner": str(requirement["owner"]),
                "feature_id": str(requirement["feature_id"]),
                "choice_id": str(requirement["choice_id"]),
                "selected_refs": picked,
            })
        elif requirement_id == "metamagic_option_ids" or requirement.get("kind") == "metamagic":
            count = int(requirement.get("count", 1) or 1)
            options = [str(row["value"]) for row in requirement.get("options") or []]
            choices["metamagic_option_ids"] = options[:count]
        elif requirement_id == "known_form_refs" or requirement.get("kind") == "known_forms":
            count = int(requirement.get("count", 1) or 1)
            options = [str(row["value"]) for row in requirement.get("options") or []]
            choices["known_form_refs"] = options[:count]
        elif requirement_id == "ability_score_increases":
            allowed = requirement.get("allowed", "any")
            ability = "str" if allowed == "any" else str(allowed[0])
            choices["ability_score_increases"] = {ability: int(requirement.get("total", 2))}
    return choices


def advance(runtime: Dnd2024Runtime, sheet: dict[str, Any], target_level: int) -> dict[str, Any]:
    """Advance a professional character to ``target_level`` through the real path."""

    while int(sheet["ruleset_character"]["build"]["level"]) < target_level:
        preview = runtime.preview_advancement(None, sheet, {})
        choices = advancement_choices(preview)
        if choices:
            preview = runtime.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, preview["errors"]
        sheet = runtime.apply_advancement(None, sheet, choices)
    return sheet


def monk_sheet(
    runtime: Dnd2024Runtime, *, level: int = 1, locale: str = "en",
) -> dict[str, Any]:
    sheet = runtime.finalize_character(None, monk_draft(runtime, locale))
    if level > 1:
        sheet = advance(runtime, sheet, level)
    return sheet


def with_equipment(
    runtime: Dnd2024Runtime, sheet: dict[str, Any], *item_refs: str, locale: str = "en",
) -> dict[str, Any]:
    """Return the sheet wearing/wielding exactly ``item_refs``.

    The live equipment rows are the authority and ``ruleset_character`` is
    reconciled from them (S0-ID1: canonical ``equipment.items`` is the
    per-instance projection of those rows).  Rewriting only the derived
    ``item_refs`` view would leave stale/stacked instances behind.  The
    user-visible projection fields are refreshed through the same boundary the
    runtime's reconcile uses, so a test never hand-rolls a projection.
    """

    from src.commands.item_instances import ensure_item_instance_ids
    from src.rulesets.dnd2024.character.reconciliation import (
        Dnd2024CharacterStateReconciler,
    )

    bundle = runtime.load_bundle(locale)
    updated = deepcopy(sheet)
    previous = updated.get("equipment")
    previous_rows = [
        row for row in previous if isinstance(row, dict)
    ] if isinstance(previous, list) else []
    rows: list[dict[str, Any]] = []
    for raw in item_refs:
        ref = str(raw).split("@", 1)[0]
        item_id = ref.removeprefix("item:")
        item = bundle.get("item", item_id) or {}
        source = next(
            (
                row for row in previous_rows
                if str(row.get("item_ref") or "").split("@", 1)[0] == ref
            ),
            None,
        )
        if source is not None:
            row = deepcopy(source)
            row["item_ref"] = ref
            row["qty"] = 1
            row.pop("instance_id", None)
        else:
            row = {
                "name": str(item.get("name") or item_id),
                "item_ref": ref,
                "type": str(item.get("item_type") or ""),
                "qty": 1,
            }
        rows.append(row)
    updated["equipment"] = rows
    ensure_item_instance_ids(updated)
    Dnd2024CharacterStateReconciler(bundle).reconcile(updated)
    canonical = updated["ruleset_character"]
    updated.update(
        Dnd2024ClassFeatureResolver(bundle).projection_fields(canonical)
    )
    return updated


def addressed_weapon_ref(instance: Any, actor_id: str, weapon: str) -> str:
    """Turn a bare ``item:<id>`` attack ref into one concrete instance target.

    S0-ID1: a bare ref is rejected when the actor has several equipped copies
    of the same weapon (e.g. class packages that grant two daggers).  Tests
    that mean "attack with a dagger" pick the first equipped copy explicitly.
    """

    if not weapon or not weapon.startswith("item:") or "@" in weapon:
        return weapon
    uid = actor_id.removeprefix("player:") if actor_id.startswith("player:") else actor_id
    try:
        sheet = instance.get_character_sheet(uid)
    except Exception:
        return weapon
    for field in ("equipment", "inventory"):
        for row in sheet.get(field) or []:
            if (
                isinstance(row, dict)
                and row.get("item_ref") == weapon
                and row.get("instance_id")
            ):
                return f"{weapon}@{row['instance_id']}"
    return weapon


def goblin(*, position: int = 5, hp: int = 40) -> dict[str, Any]:
    return {
        "id": "goblin-1", "name": "Goblin", "hp": hp, "armor_class": 12,
        "speed": 30, "position": position, "initiative_modifier": 2,
        "creature_type": "humanoid",
        # 体型是 Grapple 选项的准入条件（至多大你一个体型）；夹具不给就会
        # 被 fail closed 拒绝。
        "size": "small",
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "saving_throws": {"dex": 2, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }


def monk_instance(
    runtime: Dnd2024Runtime, sheet: dict[str, Any], *, locale: str = "en",
    uid: str = "gm",
) -> tuple[Dnd2024CombatEngine, GameInstance]:
    instance = GameInstance(
        game_key=("test", "dnd2024-monk", "bot"),
        rule_id="dnd2024_srd", gm_uid=uid, language=locale,
    )
    instance.players[uid] = {
        "character_name": str(sheet.get("character_name") or "Hero"),
        "character_sheet": sheet,
    }
    assert instance.bind_ruleset_runtime(sheet["ruleset_character"]["rule_binding"])
    return Dnd2024CombatEngine(runtime.load_bundle(locale), EncounterAccess.sandbox()), instance


def start_combat(
    engine: Dnd2024CombatEngine, instance: GameInstance, *, position: int = 5,
    hp: int = 40, uid: str = "gm",
) -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": uid, "enemies": [goblin(position=position, hp=hp)],
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert ruleset_runtime.state(instance)["combat"]["initiative"][0] == f"player:{uid}"


def capability_actions(
    engine: Dnd2024CombatEngine, instance: GameInstance, uid: str = "gm",
) -> list[dict[str, Any]]:
    return [
        item for item in engine.available_intents(instance, uid)
        if item["type"] == "class_capability"
    ]


def capability_action(
    engine: Dnd2024CombatEngine, instance: GameInstance, capability_id: str,
    uid: str = "gm",
) -> dict[str, Any] | None:
    return next(
        (
            item for item in capability_actions(engine, instance, uid)
            if item["capability_id"] == capability_id
        ),
        None,
    )


def capability_intent(
    engine: Dnd2024CombatEngine, instance: GameInstance, capability_id: str,
    *, intent_id: str, uid: str = "gm", target_id: str = "enemy:goblin-1",
    **extra: Any,
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": intent_id,
        "type": "class_capability",
        "expected_version": ruleset_runtime.state(instance)["version"],
        "submitted_by": uid,
        "actor_id": f"player:{uid}",
        "capability_id": capability_id,
    }
    if target_id:
        intent["target_id"] = target_id
    intent.update(extra)
    return intent


def focus_state(instance: GameInstance, uid: str = "gm") -> dict[str, Any]:
    canonical = instance.get_character_sheet(uid)["ruleset_character"]
    return dict(canonical.get("resources", {}).get("class", {}).get("focus_points") or {})


def grant_hide_footing(
    engine: Any, instance: Any, actor_id: str = "player:gm",
    level: str = "heavily",
) -> None:
    """Give the actor a legal place to hide, through the real GM declaration.

    S0-F10B made Hide default-deny, so every fixture that exercises the Hidden
    state has to say *where* it hides.  Declaring obscurement (rather than
    writing the fact straight into state) keeps the tests honest: the same
    validation a table goes through runs here.
    """

    resolved = engine.resolve_intent(instance, {
        "intent_id": f"hide-footing-{level}",
        "type": "combat.set_obscurement",
        "expected_version": int(
            ruleset_runtime.state(instance).get("version", 0) or 0
        ),
        "submitted_by": "gm", "target_id": actor_id, "level": level,
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
