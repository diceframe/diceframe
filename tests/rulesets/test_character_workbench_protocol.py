"""Protocol acceptance tests for the character workbench runtime (CWB1a)."""

from __future__ import annotations

import copy
import re
from types import SimpleNamespace
from typing import Any

import pytest

from src.rulesets.contracts import CharacterWorkbenchRuntime, RulesetCapabilities
from src.rulesets.dnd2024.character.authoring import (
    ABILITY_ROLL_FORMULA,
    AbilityRoll,
    PlanResponse,
    EvaluateResponse,
    SheetResponse,
    WorkbenchError,
    WorkbenchSuccess,
    compute_plan_id,
    contract_schema,
)
from src.rulesets.dnd2024.character.authoring.contracts import (
    CONTRACT_VERSION,
    MAX_ABILITY_ROLL_HISTORY,
)
from src.rulesets.dnd2024.character.authoring.evaluate import (
    canonical_ability_status,
    persona_profile,
)
from src.rulesets.dnd2024.character.authoring.roll import preserve_ability_roll
from src.rulesets.dnd2024.character.authoring.sheet import projection_revision
from src.rulesets.dnd2024.narrative_profile import FIELD_LIMITS
from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

RULE = {"rule_id": "dnd2024_srd"}
ABILITY_IDS = ("str", "dex", "con", "int", "wis", "cha")


def _runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _choices(
    runtime: Dnd2024Runtime,
    *,
    class_ref: str = "class:wizard",
    species_ref: str = "species:human",
    background_ref: str = "background:sage",
    locale: str = "en",
) -> tuple[dict[str, Any], dict[str, Any]]:
    base = {
        "class_ref": class_ref,
        "species_ref": species_ref,
        "background_ref": background_ref,
        "locale": locale,
    }
    return base, runtime.builder_choices(None, base)


def _draft(
    runtime: Dnd2024Runtime,
    *,
    class_ref: str = "class:wizard",
    species_ref: str = "species:human",
    background_ref: str = "background:sage",
    locale: str = "en",
    name: str = "Arden",
    with_persona: bool = False,
    rolled: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    base, choices = _choices(
        runtime,
        class_ref=class_ref,
        species_ref=species_ref,
        background_ref=background_ref,
        locale=locale,
    )
    if rolled:
        ability_roll = runtime.workbench_roll(None, {})["result"]
        values = list(ability_roll["values"])
        abilities = dict(zip(ABILITY_IDS, values))
        ability_method = "rolled"
    else:
        abilities = dict(zip(ABILITY_IDS, (15, 14, 13, 12, 10, 8)))
        ability_roll = None
        ability_method = "standard_array"
    draft: dict[str, Any] = {
        "name": name,
        "locale": locale,
        "alignment": "neutral_good",
        **{
            key: base[key]
            for key in ("class_ref", "species_ref", "background_ref")
        },
        "ability_method": ability_method,
        "base_abilities": abilities,
        "background_ability_bonuses": {},
        "class_skill_refs": [
            row["ref"]
            for row in choices["class_skills"][: choices["class_skill_count"]]
        ],
        "equipment_package_ref": (
            choices["equipment_packages"][0]["ref"]
            if choices["equipment_packages"]
            else None
        ),
        "background_equipment_package_ref": (
            choices["background_equipment_packages"][0]["ref"]
            if choices["background_equipment_packages"]
            else None
        ),
        "species_size": (
            "medium"
            if "medium" in choices["species_sizes"]
            else (choices["species_sizes"][0] if choices["species_sizes"] else None)
        ),
        "species_choice_answers": {
            spec["id"]: (spec.get("option_ids") or spec.get("option_refs"))[0]
            for spec in (choices.get("species_choices") or [])
        },
        "species_skill_refs": [
            row["ref"]
            for row in choices["species_skills"][: choices["species_skill_count"]]
        ],
        "species_feat_refs": [
            row["ref"]
            for row in choices["species_feats"][: choices["species_feat_count"]]
        ],
        "class_tool_refs": [
            row["ref"]
            for row in choices["class_tools"][: choices["class_tool_count"]]
        ],
        "language_refs": ["language:common"]
        + [
            f"language:{row['id']}"
            for row in runtime.load_bundle(locale).list("language")
            if row.get("rarity") == "standard" and row["id"] != "common"
        ][:2],
    }
    if ability_roll is not None:
        draft["ability_roll"] = ability_roll
    background = runtime.load_bundle(locale).get(
        "background", background_ref.split(":")[-1],
    ) or {}
    ability_refs = [
        str(ref).replace("ability:", "")
        for ref in (background.get("ability_refs") or [])
    ]
    if len(ability_refs) >= 2:
        draft["background_ability_bonuses"] = {
            ability_refs[0]: 2,
            ability_refs[1]: 1,
        }
    choices = runtime.builder_choices(None, {
        **base, "class_skill_refs": draft["class_skill_refs"],
    })
    draft["species_skill_refs"] = [
        row["ref"]
        for row in choices["species_skills"][: choices["species_skill_count"]]
    ]
    draft["species_feat_refs"] = [
        row["ref"]
        for row in choices["species_feats"][: choices["species_feat_count"]]
    ]
    if (
        choices.get("class_spells")
        and choices["class_spells"].get("requirements", {}).get("slot_profile")
    ):
        recommended = choices.get("recommended_class_spells") or {}
        reqs = choices["class_spells"]["requirements"]
        spell_choices: dict[str, Any] = {}
        if reqs.get("cantrip_count", 0):
            spell_choices["cantrip_refs"] = [
                f"spell:{spell_id}"
                for spell_id in recommended.get("cantrip_ids", [])
            ][: reqs["cantrip_count"]]
        if reqs.get("spellbook_minimum", 0):
            spell_choices["spellbook_refs"] = [
                f"spell:{spell_id}"
                for spell_id in recommended.get("spellbook_ids", [])
            ][: reqs["spellbook_minimum"]]
        if reqs.get("prepared_spell_count", 0):
            spell_choices["prepared_spell_refs"] = [
                f"spell:{spell_id}"
                for spell_id in recommended.get("prepared_spell_ids", [])
            ][: reqs["prepared_spell_count"]]
        draft["class_spell_choices"] = spell_choices
    feat_answers: dict[str, Any] = {}
    for entry in choices.get("feat_choices") or []:
        feat_answers[entry["feat_ref"]] = {
            spec["id"]: [option["value"] for option in spec["options"]][
                : spec["count"]
            ]
            for spec in entry["specs"]
        }
    if feat_answers:
        draft["feat_choice_answers"] = feat_answers
    records: list[dict[str, Any]] = []
    for key in (
        "skill_choices",
        "language_choices",
        "feature_option_choices",
        "invocation_choices",
    ):
        for item in choices.get(key) or []:
            count = int(item.get("count") or 0)
            available = [
                option["value"]
                for option in item.get("options") or []
                if option.get("available", True)
            ]
            if count and len(available) >= count:
                records.append({
                    "owner": item["owner"],
                    "feature_id": item["feature_id"],
                    "choice_id": item["choice_id"],
                    "selected_refs": available[:count],
                })
    if records:
        draft["feature_choices"] = records
    if with_persona:
        draft["persona"] = {
            "pronouns": "they/them",
            "personality": "Curious",
            "backstory": "A scholar",
            "appearance": "Tall",
            "occupation": "Ignored extra key",
            "ideals": "Knowledge",
            "bonds": "Mentor",
            "flaws": "Reckless",
            "notes": "Notes stay outside the sheet",
        }
    return draft, choices


def _plan(
    runtime: Dnd2024Runtime,
    draft: dict[str, Any],
    *,
    target_character: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return runtime.workbench_plan(
        RULE, {"mode": "creation", "draft": draft}, target_character=target_character,
    )


def _evaluate(
    runtime: Dnd2024Runtime,
    plan: dict[str, Any],
    draft: dict[str, Any],
):
    response = runtime.workbench_evaluate(
        RULE,
        {
            "plan_id": plan["result"]["plan_id"],
            "draft_revision": 1,
            "draft": draft,
        },
    )
    assert response["ok"] is True, response
    return response["result"]


def _levelled_fighter(runtime: Dnd2024Runtime, level: int) -> dict[str, Any]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"]
        if item["id"] == "stalwart_guardian"
    )
    canonical = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Target"},
    )["ruleset_character"]
    engine = Dnd2024AdvancementEngine(runtime.load_bundle("en"))
    while canonical["build"]["level"] < level:
        requirements = engine.preview_next_level(canonical)["requirements"]
        for requirement in requirements:
            if requirement["id"] == "subclass_ref":
                canonical = engine.apply_next_level(
                    canonical, {"subclass_ref": "subclass:champion"},
                )
                break
        else:
            canonical = engine.apply_next_level(canonical, {})
    return canonical


def _advancement_draft(class_ref: str = "class:fighter") -> dict[str, Any]:
    if class_ref == "class:fighter":
        return {
            "class_ref": "class:fighter",
            "species_ref": "species:human",
            "background_ref": "background:soldier",
            "locale": "en",
            "features": {"subclass_ref": "subclass:champion"},
        }
    return {
        "class_ref": class_ref,
        "species_ref": "species:human",
        "background_ref": "background:sage",
        "locale": "en",
    }


def _advancement_plan(
    runtime: Dnd2024Runtime,
    canonical: dict[str, Any],
    *,
    target_level: int,
    draft: dict[str, Any],
    target: dict[str, Any] | None = None,
    revision: int = 3,
):
    return runtime.workbench_plan(
        RULE,
        {
            "mode": "advancement",
            "target_level": target_level,
            "target": target or {"kind": "card", "card_id": "card:target"},
            "draft": draft,
        },
        target_character={
            "ruleset_character": canonical,
            "ruleset_revision": revision,
        },
    )


def _advancement_evaluate(
    runtime: Dnd2024Runtime,
    plan: dict[str, Any],
    draft: dict[str, Any],
    canonical: dict[str, Any],
    *,
    revision: int = 3,
    target: dict[str, Any] | None = None,
):
    return runtime.workbench_evaluate(
        RULE,
        {
            "plan_id": plan["result"]["plan_id"],
            "draft_revision": 1,
            "draft": draft,
            "target": target or {"kind": "card", "card_id": "card:target"},
        },
        target_character={
            "ruleset_character": canonical,
            "ruleset_revision": revision,
        },
    )


def test_p1_capability_and_protocol_surface() -> None:
    runtime = _runtime()
    assert runtime.capabilities.character_workbench is True
    assert isinstance(runtime, CharacterWorkbenchRuntime)
    defaults = RulesetCapabilities()
    assert defaults.character_workbench is False
    assert defaults.to_dict()["character_workbench"] is False


def test_p2_projection_revision_is_deterministic_over_locale_fields() -> None:
    runtime = _runtime()
    bundle = runtime.load_bundle("en")
    revision = projection_revision(bundle)
    assert re.fullmatch(r"[a-z0-9._-]{1,64}", revision)
    assert projection_revision(bundle) == revision
    entities = {
        kind: {entity_id: dict(entity) for entity_id, entity in rows.items()}
        for kind, rows in bundle.entities.items()
    }
    stub = SimpleNamespace(
        manifest=bundle.manifest, locale="en", entities=entities,
    )
    assert projection_revision(stub) == revision
    entities["species"]["human"]["summary"] = "Changed summary"
    assert projection_revision(stub) != revision
    entities = {
        kind: {entity_id: dict(entity) for entity_id, entity in rows.items()}
        for kind, rows in bundle.entities.items()
    }
    entities["species"]["human"]["automation_level"] = "deterministic"
    stub = SimpleNamespace(
        manifest=bundle.manifest, locale="en", entities=entities,
    )
    assert projection_revision(stub) == revision
    stub.locale = "zh-CN"
    assert projection_revision(stub) != revision
    stub = SimpleNamespace(
        manifest=SimpleNamespace(content_version="srd-test-other"),
        locale="en",
        entities={
            kind: {entity_id: dict(entity) for entity_id, entity in rows.items()}
            for kind, rows in bundle.entities.items()
        },
    )
    assert projection_revision(stub) != revision


def test_p3_creation_plan_for_wizard() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en")
    response = _plan(runtime, draft)
    assert response["ok"] is True
    parsed = PlanResponse.model_validate(response)
    result = parsed.result
    assert result.plan_id == compute_plan_id(
        rule_id="dnd2024_srd",
        mode="creation",
        target=None,
        target_level=1,
        inputs={
            "class_ref": "class:wizard",
            "species_ref": "species:human",
            "background_ref": "background:sage",
            "subclass_ref": None,
        },
        content_version=runtime.load_bundle("en").manifest.content_version,
        projection_revision=projection_revision(runtime.load_bundle("en")),
    )
    ids = [requirement.id for requirement in result.requirements]
    for expected in (
        "abilities",
        "class_skills",
        "cantrips",
        "prepared_spells",
        "spellbook",
        "equipment",
        "background_equipment",
        "persona",
    ):
        assert expected in ids
    abilities = next(
        item for item in result.requirements if item.id == "abilities"
    )
    assert abilities.abilities is not None
    assert [method.id for method in abilities.abilities.methods] == [
        "standard_array",
        "point_buy",
        "rolled",
    ]
    persona = next(
        item for item in result.requirements if item.id == "persona"
    )
    assert persona.persona is not None
    assert [slot.key.value for slot in persona.persona.slots] == [
        key for key, _limit in FIELD_LIMITS
    ]
    assert result.current_level is None
    assert result.target is None
    assert result.target_level == 1


def test_p4_creation_plan_for_non_caster_fighter() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, class_ref="class:fighter", locale="en")
    response = _plan(runtime, draft)
    assert response["ok"] is True
    result = PlanResponse.model_validate(response).result
    ids = {requirement.id for requirement in result.requirements}
    assert not ({"cantrips", "spellbook", "prepared_spells"} & ids)
    class_skills = next(
        item for item in result.requirements if item.id == "class_skills"
    )
    assert class_skills.min_selections == 2
    assert class_skills.max_selections == 2
    equipment = next(
        item for item in result.requirements if item.id == "equipment"
    )
    assert equipment.options
    for option in equipment.options:
        assert option.ref.startswith("equipment_package:")
        assert option.available is True


def test_p5_plan_id_tracks_only_plan_affecting_fields() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en")
    base = _plan(runtime, draft)["result"]["plan_id"]

    for field, value in (
        ("class_ref", "class:fighter"),
        ("species_ref", "species:elf"),
        ("background_ref", "background:acolyte"),
    ):
        changed = copy.deepcopy(draft)
        changed[field] = value
        response = runtime.workbench_plan(
            RULE, {"mode": "creation", "draft": changed},
        )
        assert response["ok"] is True
        assert response["result"]["plan_id"] != base, field

    changed = copy.deepcopy(draft)
    changed["features"] = {"subclass_ref": "subclass:evoker"}
    response = runtime.workbench_plan(
        RULE, {"mode": "creation", "draft": changed},
    )
    assert response["ok"] is True
    assert response["result"]["plan_id"] != base

    for mutate in (
        lambda item: item.__setitem__("ability_method", "standard_array"),
        lambda item: item.__setitem__("persona", {"personality": "Quiet"}),
        lambda item: item.__setitem__("class_skill_refs", []),
    ):
        changed = copy.deepcopy(draft)
        mutate(changed)
        response = runtime.workbench_plan(
            RULE, {"mode": "creation", "draft": changed},
        )
        assert response["ok"] is True
        assert response["result"]["plan_id"] == base


def test_p6_advancement_plan_requirements_for_fighter() -> None:
    runtime = _runtime()
    canonical = _levelled_fighter(runtime, 3)
    # An imported level-3 fighter with no recorded subclass still owes that
    # choice, so the preview asks for subclass + ASI + feat together.
    canonical.get("features", {}).pop("subclass_ref", None)
    draft = _advancement_draft()
    response = _advancement_plan(
        runtime, canonical, target_level=4, draft=draft, revision=3,
    )
    assert response["ok"] is True
    result = PlanResponse.model_validate(response).result
    assert result.current_level == 3
    assert result.target_level == 4
    by_id = {requirement.id: requirement for requirement in result.requirements}
    assert by_id["subclass_ref"].kind.value == "subclass"
    assert by_id["ability_score_increases"].kind.value == "asi"
    assert by_id["feat_ref"].kind.value == "feat"
    assert by_id["ability_score_increases"].payload["total"] == 2
    assert by_id["ability_score_increases"].payload["maximum_score"] == 20
    assert by_id["ability_score_increases"].payload["pattern"] == "2_or_1_1"
    assert by_id["feat_ref"].payload
    assert result.plan_id == compute_plan_id(
        rule_id="dnd2024_srd",
        mode="advancement",
        target={"kind": "card", "card_id": "card:target"},
        target_level=4,
        inputs={
            "class_ref": "class:fighter",
            "species_ref": "species:human",
            "background_ref": "background:soldier",
            "subclass_ref": "subclass:champion",
        },
        content_version=runtime.load_bundle("en").manifest.content_version,
        projection_revision=projection_revision(runtime.load_bundle("en")),
    )
    missing = runtime.workbench_plan(
        RULE,
        {
            "mode": "advancement",
            "target_level": 4,
            "target": {"kind": "card", "card_id": "card:target"},
            "draft": draft,
        },
    )
    assert missing == {
        "ok": False,
        "contract_version": CONTRACT_VERSION,
        "error_code": "target_not_found",
        "error": missing["error"],
    }
    wrong_level = _advancement_plan(
        runtime, canonical, target_level=5, draft=draft, revision=3,
    )
    assert wrong_level["ok"] is False
    assert wrong_level["error_code"] == "invalid_request"


def test_p7_advancement_plan_for_wizard_includes_spell_and_feature_choices() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en")
    canonical = runtime.finalize_character(None, draft)["ruleset_character"]
    adv_draft = {
        "class_ref": "class:wizard",
        "species_ref": "species:human",
        "background_ref": "background:sage",
        "locale": "en",
    }
    response = _advancement_plan(
        runtime, canonical, target_level=2, draft=adv_draft, revision=1,
    )
    assert response["ok"] is True
    result = PlanResponse.model_validate(response).result
    by_id = {requirement.id: requirement for requirement in result.requirements}
    spells = by_id["class_spell_choices"]
    assert spells.kind.value == "spell"
    assert spells.options
    assert all(option.ref.startswith("spell:") for option in spells.options)
    for key in (
        "cantrip_count",
        "prepared_spell_count",
        "spellbook_minimum",
    ):
        assert key in spells.payload
    feature_ids = [
        requirement_id for requirement_id in by_id
        if requirement_id.startswith("feature_choice:")
    ]
    assert feature_ids
    assert any(requirement_id.startswith("feat_choice:") for requirement_id in by_id) \
        or feature_ids


def test_p8_roll_returns_valid_unique_records() -> None:
    runtime = _runtime()
    first = runtime.workbench_roll(RULE, {})
    second = runtime.workbench_roll(RULE, {})
    assert first["ok"] is True and second["ok"] is True
    validated = WorkbenchSuccess[AbilityRoll].model_validate(first)
    roll = validated.result
    assert roll.mode == "rolled"
    assert roll.formula == ABILITY_ROLL_FORMULA
    assert re.fullmatch(r"[A-Za-z0-9_-]{8,64}", roll.roll_id)
    assert roll.roll_id != second["result"]["roll_id"]
    assert len(roll.rolls) == 6
    totals: list[int] = []
    for group in roll.rolls:
        assert len(group.dice) == 4
        assert group.dropped == min(group.dice)
        assert group.total == sum(group.dice) - group.dropped
        totals.append(group.total)
    assert list(roll.values) == sorted(totals, reverse=True)


def test_p9_creation_evaluate_ready_wizard() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en", with_persona=True)
    plan = _plan(runtime, draft)
    result = _evaluate(runtime, plan, draft)
    parsed = EvaluateResponse.model_validate({
        "ok": True,
        "contract_version": CONTRACT_VERSION,
        "result": result,
    })
    evaluation = parsed.result
    assert evaluation.issues == []
    assert evaluation.readiness.value == "ready"
    assert evaluation.expected_revision is None
    assert evaluation.diff is None
    assert evaluation.ability_status.value == "verified"
    sections = evaluation.sheet.sections
    assert [section.id for section in sections] == [
        "identity",
        "abilities",
        "skills",
        "features",
        "spells",
        "equipment",
        "persona",
    ]
    canonical = runtime.finalize_character(None, draft)["ruleset_character"]
    abilities = sections[1]
    assert [entry.id for entry in abilities.entries] == [
        f"ability:{ability_id}" for ability_id in ABILITY_IDS
    ]
    assert [entry.value for entry in abilities.entries] == [
        str(canonical["abilities"][ability_id]) for ability_id in ABILITY_IDS
    ]
    skills = sections[2]
    assert skills.entries
    assert {entry.id for entry in skills.entries} <= {
        f"skill:{str(ref).split(':', 1)[-1]}"
        for ref in canonical["proficiencies"]["skill_refs"]
    }
    for entry in skills.entries:
        assert re.fullmatch(r"[+-]\d+", entry.value)
    persona = sections[6]
    assert len(persona.entries) == 7
    assert persona.empty_slots == []
    assert persona.counts.filled == 7


def test_p10_creation_evaluate_non_caster_without_persona() -> None:
    runtime = _runtime()
    draft, _choices = _draft(
        runtime, class_ref="class:fighter", locale="en", with_persona=False,
        rolled=False,
    )
    plan = _plan(runtime, draft)
    result = _evaluate(runtime, plan, draft)
    assert result["readiness"] == "ready"
    assert result["ability_status"] == "not_applicable"
    assert result["issues"] == []
    sections = {section["id"]: section for section in result["sheet"]["sections"]}
    assert "spells" not in sections
    persona = sections["persona"]
    assert persona["counts"] == {"filled": 0, "empty": 7}
    assert len(persona["empty_slots"]) == 7
    for slot in persona["empty_slots"]:
        assert slot["requirement_id"] == "persona"
        assert slot["reason"].strip()
        assert slot["label"].strip()
    for section in result["sheet"]["sections"]:
        assert section["counts"]["filled"] == len(section["entries"])
        assert section["counts"]["empty"] == len(section["empty_slots"])


def test_p11_creation_evaluate_partial_sheet_for_empty_draft() -> None:
    runtime = _runtime()
    draft = {"locale": "en", "name": "Partial"}
    plan = _plan(runtime, draft)
    assert plan["ok"] is True
    result = _evaluate(runtime, plan, draft)
    assert result["readiness"] == "incomplete"
    codes = [issue["code"] for issue in result["issues"]]
    assert "draft_invalid" in codes
    assert all(issue["message"].strip() for issue in result["issues"])
    sections = [section["id"] for section in result["sheet"]["sections"]]
    assert sections == ["identity", "abilities", "persona"]


def test_p12_ability_roll_cases() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en", with_persona=True)
    plan = _plan(runtime, draft)

    missing = copy.deepcopy(draft)
    missing.pop("ability_roll")
    result = _evaluate(runtime, plan, missing)
    assert [issue["code"] for issue in result["issues"]] == [
        "ability_roll_required",
    ]
    assert result["ability_status"] == "unverified"

    legacy = copy.deepcopy(draft)
    legacy["ability_roll"] = {"mode": "unverified", "source": "legacy"}
    result = _evaluate(runtime, plan, legacy)
    assert result["issues"] == []
    assert result["ability_status"] == "unverified"
    assert result["readiness"] == "ready"

    mismatch = copy.deepcopy(draft)
    mismatch["base_abilities"] = dict(zip(ABILITY_IDS, (18, 17, 16, 15, 14, 13)))
    result = _evaluate(runtime, plan, mismatch)
    assert [issue["code"] for issue in result["issues"]] == [
        "ability_roll_mismatch",
    ]
    assert result["issues"][0]["field"] == "base_abilities"

    duplicate = copy.deepcopy(draft)
    duplicate["ability_roll"] = AbilityRoll.model_validate({
        "mode": "rolled",
        "roll_id": "roll_duplicate_1",
        "formula": ABILITY_ROLL_FORMULA,
        "rolls": [
            {"dice": [6, 6, 4, 1], "dropped": 1, "total": 16},
            {"dice": [6, 6, 4, 2], "dropped": 2, "total": 16},
            {"dice": [6, 5, 3, 1], "dropped": 1, "total": 14},
            {"dice": [5, 4, 3, 1], "dropped": 1, "total": 12},
            {"dice": [5, 3, 2, 1], "dropped": 1, "total": 10},
            {"dice": [4, 2, 2, 1], "dropped": 1, "total": 8},
        ],
        "values": [16, 16, 14, 12, 10, 8],
    }).model_dump(mode="json")
    duplicate["base_abilities"] = dict(zip(ABILITY_IDS, (16, 14, 14, 12, 10, 8)))
    result = _evaluate(runtime, plan, duplicate)
    assert [issue["code"] for issue in result["issues"]] == [
        "ability_roll_mismatch",
    ]

    bad_rolled = copy.deepcopy(draft)
    bad_rolled["ability_roll"]["rolls"] = bad_rolled["ability_roll"]["rolls"][:5]
    result = _evaluate(runtime, plan, bad_rolled)
    assert [issue["code"] for issue in result["issues"]] == [
        "ability_roll_invalid",
    ]
    assert result["issues"][0]["field"] == "ability_roll"

    bad_manual = copy.deepcopy(draft)
    bad_manual["ability_roll"] = {
        "mode": "manual",
        "roll_id": None,
        "formula": None,
        "rolls": draft["ability_roll"]["rolls"],
        "values": draft["ability_roll"]["values"],
    }
    result = _evaluate(runtime, plan, bad_manual)
    assert [issue["code"] for issue in result["issues"]] == [
        "ability_roll_invalid",
    ]

    long_history = copy.deepcopy(draft)
    long_history["ability_roll_history"] = [
        draft["ability_roll"]
    ] * (MAX_ABILITY_ROLL_HISTORY + 1)
    result = _evaluate(runtime, plan, long_history)
    over = [issue for issue in result["issues"]
            if issue["code"] == "draft_limit_exceeded"]
    assert len(over) == 1
    assert over[0]["field"] == "ability_roll_history"
    assert over[0]["params"] == {
        "limit": MAX_ABILITY_ROLL_HISTORY,
        "actual": MAX_ABILITY_ROLL_HISTORY + 1,
    }

    bad_history = copy.deepcopy(draft)
    bad_history["ability_roll_history"] = [{"mode": "nope"}]
    result = _evaluate(runtime, plan, bad_history)
    invalid = [issue for issue in result["issues"]
               if issue["code"] == "ability_roll_invalid"]
    assert len(invalid) == 1
    assert invalid[0]["field"] == "ability_roll_history[0]"

    not_list = copy.deepcopy(draft)
    not_list["ability_roll_history"] = {"bad": True}
    result = _evaluate(runtime, plan, not_list)
    assert any(
        issue["code"] == "draft_invalid"
        and issue["field"] == "ability_roll_history"
        for issue in result["issues"]
    )


def test_p13_persona_warning_behavior() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en", with_persona=True)
    plan = _plan(runtime, draft)
    persona = copy.deepcopy(draft["persona"])
    persona["personality"] = "x" * (120 + 1)
    persona["flaws"] = 5
    persona["ideals"] = ""
    draft = copy.deepcopy(draft)
    draft["persona"] = persona
    result = _evaluate(runtime, plan, draft)
    assert result["readiness"] == "ready"
    assert all(issue["severity"] != "error" for issue in result["issues"])
    codes = {(issue["code"], issue["field"]) for issue in result["issues"]}
    assert ("persona_over_limit", "persona.personality") in codes
    assert ("persona_invalid", "persona.flaws") in codes
    sheet_persona = next(
        section for section in result["sheet"]["sections"]
        if section["id"] == "persona"
    )
    assert any(entry["id"] == "persona:personality" for entry in sheet_persona["entries"])
    assert any(slot["id"] == "persona:ideals" for slot in sheet_persona["empty_slots"])
    assert any(slot["id"] == "persona:flaws" for slot in sheet_persona["empty_slots"])
    assert draft["persona"]["notes"] == "Notes stay outside the sheet"
    profile = persona_profile(persona)
    assert "personality" not in profile
    assert "flaws" not in profile
    assert "ideals" not in profile
    assert profile["pronouns"] == "they/them"


def test_p14_advancement_evaluate_ready_with_sheet_diff() -> None:
    runtime = _runtime()
    canonical = _levelled_fighter(runtime, 3)
    draft = _advancement_draft()
    plan = _advancement_plan(
        runtime, canonical, target_level=4, draft=draft, revision=7,
    )
    assert plan["ok"] is True
    evaluation_draft = {
        **draft,
        "choices": {
            "subclass_ref": "subclass:champion",
            "ability_score_increases": {"str": 1, "con": 1},
            "feat_ref": "feat:ability_score_improvement",
        },
    }
    response = _advancement_evaluate(
        runtime, plan, evaluation_draft, canonical, revision=7,
    )
    assert response["ok"] is True
    result = EvaluateResponse.model_validate(response).result
    assert result.readiness.value == "ready"
    assert result.expected_revision == 7
    assert result.ability_status.value == canonical_ability_status(canonical)
    changes = {
        (entry.change.value, entry.entry_id): entry
        for entry in result.diff.entries
    }
    before_str = str(canonical["abilities"]["str"])
    before_con = str(canonical["abilities"]["con"])
    assert ("changed", "ability:str") in changes
    assert changes[("changed", "ability:str")].before == before_str
    assert changes[("changed", "ability:str")].after == str(int(before_str) + 1)
    assert ("changed", "ability:con") in changes
    assert changes[("changed", "ability:con")].before == before_con
    assert changes[("changed", "ability:con")].after == str(int(before_con) + 1)
    added_features = [
        entry for entry in result.diff.entries
        if entry.change.value == "added" and entry.entry_id.startswith("feature:")
    ]
    assert added_features


def test_p15_advancement_evaluate_negative_cases() -> None:
    runtime = _runtime()
    level3 = _levelled_fighter(runtime, 3)
    draft = _advancement_draft()

    missing_feat = _advancement_plan(
        runtime, level3, target_level=4, draft=draft, revision=3,
    )
    response = _advancement_evaluate(
        runtime, missing_feat, {**draft, "choices": {}}, level3, revision=3,
    )
    assert response["ok"] is True
    result = response["result"]
    assert result["readiness"] == "incomplete"
    assert any(
        issue["code"] == "draft_invalid" and issue["message"].strip()
        for issue in result["issues"]
    )
    assert result["diff"]["entries"] == []
    assert [section["id"] for section in result["sheet"]["sections"]][:1] == ["identity"]

    level2 = _levelled_fighter(runtime, 2)
    no_subclass_draft = {
        key: value for key, value in draft.items() if key != "features"
    }
    missing_subclass = _advancement_plan(
        runtime, level2, target_level=3, draft=no_subclass_draft, revision=2,
    )
    response = _advancement_evaluate(
        runtime, missing_subclass,
        {**no_subclass_draft, "choices": {}},
        level2, revision=2,
    )
    assert response["ok"] is True
    result = response["result"]
    assert result["readiness"] == "incomplete"
    assert any(
        issue["code"] == "draft_invalid" and issue["message"].strip()
        for issue in result["issues"]
    )
    assert result["diff"]["entries"] == []

    stale_target = _advancement_evaluate(
        runtime, missing_feat, {**draft, "choices": {}}, level3, revision=3,
        target={"kind": "card", "card_id": "card:other"},
    )
    assert stale_target["ok"] is False
    assert stale_target["error_code"] == "plan_stale"

    level1 = _levelled_fighter(runtime, 1)
    stale_level = _advancement_evaluate(
        runtime, missing_feat, {**draft, "choices": {}}, level1, revision=1,
    )
    assert stale_level["ok"] is False
    assert stale_level["error_code"] == "plan_stale"

    old_binding = copy.deepcopy(level3)
    old_binding["rule_binding"] = {
        **old_binding["rule_binding"], "content_version": "old-version",
    }
    mismatch = _advancement_evaluate(
        runtime, missing_feat, {**draft, "choices": {}}, old_binding, revision=3,
    )
    assert mismatch["ok"] is False
    assert mismatch["error_code"] == "content_version_mismatch"


def test_p16_sheet_projection_and_ability_status() -> None:
    runtime = _runtime()
    draft, _choices = _draft(
        runtime, class_ref="class:fighter", locale="en", with_persona=True,
    )
    canonical = runtime.finalize_character(None, draft)["ruleset_character"]
    canonical["ability_roll"] = copy.deepcopy(draft["ability_roll"])
    response = runtime.workbench_sheet(
        RULE,
        {"character": {"ruleset_character": canonical, "language": "en"}},
    )
    assert response["ok"] is True
    result = SheetResponse.model_validate(response).result
    assert [section.id for section in result.sheet.sections] == [
        "identity", "abilities", "skills", "features", "equipment", "persona",
    ]
    assert result.ability_status.value == "verified"

    missing = copy.deepcopy(canonical)
    missing.pop("ability_roll")
    response = runtime.workbench_sheet(
        RULE, {"character": {"ruleset_character": missing, "language": "en"}},
    )
    assert response["ok"] is True
    assert response["result"]["ability_status"] == "unverified"

    manual = copy.deepcopy(canonical)
    manual["ability_roll"] = {
        "mode": "manual",
        "roll_id": None,
        "formula": None,
        "rolls": [],
        "values": [16, 15, 14, 13, 12, 11],
    }
    response = runtime.workbench_sheet(
        RULE, {"character": {"ruleset_character": manual, "language": "en"}},
    )
    assert response["ok"] is True
    assert response["result"]["ability_status"] == "manual"

    invalid_request = runtime.workbench_sheet(RULE, {"character": {}})
    assert invalid_request["ok"] is False
    assert invalid_request["error_code"] == "invalid_request"
    WorkbenchError.model_validate(invalid_request)

    old_binding = copy.deepcopy(canonical)
    old_binding["rule_binding"] = {
        **old_binding["rule_binding"], "content_version": "old-version",
    }
    mismatch = runtime.workbench_sheet(
        RULE,
        {"character": {"ruleset_character": old_binding, "language": "en"}},
    )
    assert mismatch["ok"] is False
    assert mismatch["error_code"] == "content_version_mismatch"


def test_p17_contract_boundaries_and_closed_error_codes() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en", with_persona=True)
    plan = _plan(runtime, draft)
    PlanResponse.model_validate(plan)
    evaluation = runtime.workbench_evaluate(
        RULE,
        {"plan_id": plan["result"]["plan_id"], "draft_revision": 1, "draft": draft},
    )
    EvaluateResponse.model_validate(evaluation)
    canonical = runtime.finalize_character(None, draft)["ruleset_character"]
    sheet = runtime.workbench_sheet(
        RULE, {"character": {"ruleset_character": canonical, "language": "en"}},
    )
    SheetResponse.model_validate(sheet)
    roll = runtime.workbench_roll(RULE, {})
    WorkbenchSuccess[AbilityRoll].model_validate(roll)
    error = runtime.workbench_plan(RULE, {"mode": "creation", "draft": [], "bad": 1})
    WorkbenchError.model_validate(error)
    assert "issues" not in error
    parsed = WorkbenchError.model_validate(error)
    assert parsed.error_code == "invalid_request"
    schema = contract_schema()
    assert schema["contract_version"] == CONTRACT_VERSION
    assert schema["models"]
    for payload in (error,):
        assert set(payload) == {"ok", "contract_version", "error_code", "error"}
    for response in (plan, evaluation, sheet, roll):
        assert set(response) == {"ok", "contract_version", "result"}


def test_ability_roll_survival_contract_both_normalize_branches() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en")
    finalized = runtime.finalize_character(None, draft)
    canonical = finalized["ruleset_character"]
    canonical["ability_roll"] = copy.deepcopy(draft["ability_roll"])
    character = {
        **finalized,
        "ruleset_character": canonical,
    }
    reattached = runtime.normalize_character_submission(None, copy.deepcopy(character))
    assert reattached["ruleset_character"]["ability_roll"] == draft["ability_roll"]

    legacy = copy.deepcopy(character)
    legacy["ruleset_character"]["ability_roll"] = {
        "mode": "unverified",
        "source": "legacy",
    }
    rebuilt = runtime.normalize_character_submission(None, copy.deepcopy(legacy))
    assert "ability_roll" not in rebuilt["ruleset_character"]

    broken = copy.deepcopy(character)
    broken["ruleset_character"]["ability_roll"] = {"mode": "rolled"}
    rebuilt = runtime.normalize_character_submission(None, copy.deepcopy(broken))
    assert "ability_roll" not in rebuilt["ruleset_character"]

    fighter_draft, _fighter_choices = _draft(
        runtime, class_ref="class:fighter", locale="en",
    )
    fighter_finalized = runtime.finalize_character(None, fighter_draft)
    fighter_canonical = fighter_finalized["ruleset_character"]
    fighter_canonical["ability_roll"] = copy.deepcopy(
        fighter_draft["ability_roll"]
    )
    engine = Dnd2024AdvancementEngine(runtime.load_bundle("en"))
    levelled = engine.apply_next_level(fighter_canonical, {})
    levelled_character = {
        **fighter_finalized,
        "ruleset_character": levelled,
    }
    levelled_character["ruleset_character"]["ability_roll"] = copy.deepcopy(
        fighter_draft["ability_roll"]
    )
    rebuilt = runtime.normalize_character_submission(
        None, copy.deepcopy(levelled_character),
    )
    assert rebuilt["ruleset_character"]["ability_roll"] == fighter_draft["ability_roll"]
    assert rebuilt["ruleset_character"]["build"]["level"] == 2
    assert preserve_ability_roll(draft["ability_roll"]) == draft["ability_roll"]
