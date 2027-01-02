"""Protocol acceptance tests for the character workbench runtime (CWB1a/CWB1b)."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import threading
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from webapi_harness import web_api  # noqa: F401

from src.rulesets.contracts import CharacterWorkbenchRuntime, RulesetCapabilities
from src.rulesets.dnd2024.character.authoring import (
    ABILITY_ROLL_FORMULA,
    AbilityRoll,
    CommitResponse,
    PlanResponse,
    EvaluateResponse,
    SheetResponse,
    WorkbenchError,
    WorkbenchSuccess,
    compute_plan_id,
    contract_schema,
)
from src.rulesets.dnd2024.character.builder import Dnd2024CharacterBuilder
from src.rulesets.dnd2024.character.authoring.contracts import (
    CONTRACT_VERSION,
    MAX_ABILITY_ROLL_HISTORY,
)
from src.rulesets.dnd2024.character.authoring.evaluate import (
    canonical_ability_status,
    persona_profile,
)
from src.rulesets.dnd2024.character.authoring.roll import preserve_ability_roll
from src.rulesets.dnd2024.character.authoring.sheet import projection_revision, project_sheet
from src.rulesets.dnd2024.narrative_profile import (
    FIELD_LIMITS,
    narrative_profile_excerpt,
)
from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import character_cards, ruleset_advancement
from src.webui.services import ruleset_workbench as workbench_service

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


def test_p3_creation_plan_exposes_optional_background_feat_override() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en")
    response = _plan(runtime, draft)
    assert response["ok"] is True
    foreground = next(
        item for item in response["result"]["requirements"]
        if item["id"] == "background_feat"
    )
    assert foreground["required"] is False
    assert foreground["min_selections"] == 0
    assert foreground["max_selections"] == 1
    assert foreground["recommended_refs"] == ["feat:magic_initiate_wizard"]
    assert {"feat:alert", "feat:lucky"}.issubset(
        {option["ref"] for option in foreground["options"]}
    )

    changed = copy.deepcopy(draft)
    changed["background_feat_ref"] = "feat:lucky"
    changed.pop("feat_choice_answers", None)
    plan = _plan(runtime, changed)
    result = _evaluate(runtime, plan, changed)
    assert result["issues"] == []
    assert result["readiness"] == "ready"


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
        "proficiencies",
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
    persona = sections[7]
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
        "identity", "abilities", "skills", "proficiencies", "features",
        "equipment", "persona",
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


# ---------------------------------------------------------------------------
# CWB1b: commit protocol and service transactions (C group)
# ---------------------------------------------------------------------------


def _creation_commit_request(
    runtime: Dnd2024Runtime,
    draft: dict[str, Any],
    *,
    operation_id: str = "op-create-1",
    **extra: Any,
) -> dict[str, Any]:
    plan = _plan(runtime, draft)
    assert plan["ok"] is True, plan
    return {
        "plan_id": plan["result"]["plan_id"],
        "operation_id": operation_id,
        "draft_revision": 1,
        "draft": draft,
        **extra,
    }


def _advancement_draft_for(choices: dict[str, Any]) -> dict[str, Any]:
    return {
        "class_ref": "class:fighter",
        "species_ref": "species:human",
        "background_ref": "background:soldier",
        "locale": "en",
        "features": {"subclass_ref": "subclass:champion"},
        "choices": choices,
    }


def _default_level_four_choices() -> dict[str, Any]:
    return {
        "subclass_ref": "subclass:champion",
        "ability_score_increases": {"str": 1, "con": 1},
        "feat_ref": "feat:ability_score_improvement",
    }


def _advancement_commit_request(
    runtime: Dnd2024Runtime,
    target_character: dict[str, Any],
    draft: dict[str, Any],
    *,
    target: dict[str, Any],
    expected_revision: int,
    operation_id: str,
) -> dict[str, Any]:
    current_level = int(target_character["ruleset_character"]["build"]["level"])
    plan = runtime.workbench_plan(
        RULE,
        {
            "mode": "advancement",
            "target_level": current_level + 1,
            "target": target,
            "draft": draft,
        },
        target_character={
            "ruleset_character": target_character["ruleset_character"],
            "ruleset_revision": target_character["ruleset_revision"],
        },
    )
    assert plan["ok"] is True, plan
    return {
        "plan_id": plan["result"]["plan_id"],
        "operation_id": operation_id,
        "expected_revision": expected_revision,
        "draft_revision": 1,
        "target": target,
        "draft": draft,
    }


def _advancement_card(
    runtime: Dnd2024Runtime,
    *,
    revision: int = 3,
    card_id: str = "card:target",
    level: int = 3,
) -> dict[str, Any]:
    return {
        "id": card_id,
        "rule_id": "dnd2024_srd",
        "schema_version": 2,
        "character_name": "Target",
        "language": "en",
        "gold": 77,
        "currency": {"gp": 12},
        "key_items": ["item:key"],
        "ruleset_revision": revision,
        "ruleset_operation_log": [{"operation_id": f"legacy-{card_id}"}],
        "ruleset_character": _levelled_fighter(runtime, level),
    }


def _card_library(
    directory: Path, cards: list[dict[str, Any]],
) -> character_cards.CharacterCardDependencies:
    directory.mkdir(parents=True, exist_ok=True)
    deps = character_cards.CharacterCardDependencies(
        cards_path=directory / "character_cards.json",
    )
    character_cards.write_library(deps, cards)
    return deps


def _workbench_dependencies(
    runtime: Dnd2024Runtime,
    cards_deps: character_cards.CharacterCardDependencies,
    **overrides: Any,
) -> workbench_service.RulesetWorkbenchDependencies:
    async def _save(_instance: Any) -> None:
        return None

    values: dict[str, Any] = {
        "rule_id": "dnd2024_srd",
        "rule_template": RULE,
        "runtime": runtime,
        "cards": cards_deps,
        "get_game_instance": lambda _key: None,
        "save_game_instance": _save,
        "card_library_allowed": True,
        "session_uid": "",
        "owner_authenticated": True,
        "can_modify": lambda session, target, gm, owner: bool(session) and (
            session == target or session == gm or owner
        ),
        "read_cards": lambda: character_cards.read_library(cards_deps),
        "write_cards": lambda cards: character_cards.write_library(cards_deps, cards),
        "cards_lock": lambda: character_cards.library_lock(cards_deps),
        "language": "en",
    }
    values.update(overrides)
    return workbench_service.RulesetWorkbenchDependencies(**values)


class _SeatInstance:
    def __init__(
        self,
        players: dict[str, Any],
        *,
        entered: bool = True,
        binding_id: str = "core:dnd2024",
        entitlements: dict[str, Any] | None = None,
        gm_uid: str = "gm",
    ) -> None:
        self.players = players
        self.gm_uid = gm_uid
        self.language = "en"
        self.entered = entered
        self.modules = {
            "ruleset_runtime": {
                "schema_version": 1,
                "binding": {"id": binding_id},
                "state": {
                    "advancement": {
                        "schema_version": 1,
                        "mode": "milestone",
                        "authority": "gm",
                        "xp": {},
                        "entitlements": (
                            copy.deepcopy(entitlements)
                            if entitlements is not None
                            else {"p1": {"target_level": 4, "source": "gm"}}
                        ),
                        "history": [],
                    },
                },
                "event_ledger": [],
            },
        }

    @asynccontextmanager
    async def authoritative_write(self):
        yield self.entered

    def get_character_sheet(self, user_id: str) -> dict[str, Any]:
        player = self.players.get(user_id)
        sheet = player.get("character_sheet") if isinstance(player, dict) else None
        return sheet if isinstance(sheet, dict) else {}

    def set_character_sheet(self, user_id: str, sheet: dict[str, Any]) -> None:
        self.players[user_id]["character_sheet"] = copy.deepcopy(sheet)

    def put_player(self, user_id: str, player: dict[str, Any]) -> None:
        self.players[user_id] = copy.deepcopy(player)


def _seat_sheet(runtime: Dnd2024Runtime) -> dict[str, Any]:
    card = _advancement_card(runtime, card_id="card:seat")
    card.pop("id", None)
    card.pop("rule_id", None)
    card.pop("schema_version", None)
    return card


def test_c1_creation_commit_persists_roll_persona_and_sheet() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en", with_persona=True)
    request = _creation_commit_request(runtime, draft)
    response = runtime.workbench_commit(RULE, request)
    assert response["ok"] is True, response
    parsed = CommitResponse.model_validate(response)
    result = parsed.result
    assert result.mode.value == "creation"
    assert result.revision is None
    assert result.replayed is False
    assert result.plan_id == request["plan_id"]
    assert result.operation_id == "op-create-1"
    character = result.character
    canonical = character["ruleset_character"]
    assert canonical["ability_roll"] == draft["ability_roll"]
    assert canonical["profile"] == {
        "pronouns": "they/them",
        "personality": "Curious",
        "backstory": "A scholar",
        "appearance": "Tall",
        "ideals": "Knowledge",
        "bonds": "Mentor",
        "flaws": "Reckless",
    }
    assert "notes" not in canonical["profile"]
    assert "occupation" not in canonical["profile"]
    assert character["rule_binding"] == canonical["rule_binding"]
    sections = {section.id: section for section in result.sheet.sections}
    assert list(sections) == [
        "identity",
        "abilities",
        "skills",
        "proficiencies",
        "features",
        "spells",
        "equipment",
        "persona",
    ]
    persona = sections["persona"]
    assert len(persona.entries) == 7
    assert persona.counts.filled == 7
    assert persona.empty_slots == []
    entries = {entry.id: entry.value for entry in persona.entries}
    assert entries["persona:personality"] == "Curious"
    assert entries["persona:bonds"] == "Mentor"
    assert "persona:notes" not in entries
    assert "Notes stay outside" not in json.dumps(
        result.sheet.model_dump(mode="json"),
    )
    excerpt = narrative_profile_excerpt(character)
    assert excerpt
    text = " ".join(excerpt.values())
    assert "Curious" in text
    assert "Mentor" in text


def test_c2_creation_commit_rejects_revision_invalid_draft_and_overlimit() -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en", with_persona=True)
    request = _creation_commit_request(runtime, draft, expected_revision=0)
    response = runtime.workbench_commit(RULE, request)
    assert response["ok"] is False
    assert response["error_code"] == "invalid_request"
    WorkbenchError.model_validate(response)

    invalid_draft = {"locale": "en", "name": "Partial"}
    invalid_plan = _plan(runtime, invalid_draft)
    invalid_request = {
        "plan_id": invalid_plan["result"]["plan_id"],
        "operation_id": "op-invalid",
        "draft_revision": 1,
        "draft": invalid_draft,
    }
    invalid_response = runtime.workbench_commit(RULE, invalid_request)
    assert invalid_response["ok"] is False
    assert invalid_response["error_code"] == "draft_not_ready"
    assert invalid_response["issues"]
    assert all(issue["message"].strip() for issue in invalid_response["issues"])
    assert any(
        issue["code"] == "draft_invalid" for issue in invalid_response["issues"]
    )
    WorkbenchError.model_validate(invalid_response)

    limits = dict(FIELD_LIMITS)
    over_draft = copy.deepcopy(draft)
    over_draft["persona"]["personality"] = "x" * (limits["personality"] + 1)
    over_response = runtime.workbench_commit(
        RULE, _creation_commit_request(runtime, over_draft, operation_id="op-over"),
    )
    assert over_response["ok"] is True, over_response
    committed = over_response["result"]["character"]["ruleset_character"]
    assert "personality" not in committed["profile"]
    assert set(committed["profile"]) == {
        "pronouns", "backstory", "appearance", "ideals", "bonds", "flaws",
    }
    sheet = over_response["result"]["sheet"]
    persona_section = next(
        section for section in sheet["sections"] if section["id"] == "persona"
    )
    assert any(
        entry["id"] == "persona:personality"
        for entry in persona_section["entries"]
    )


@pytest.mark.asyncio
async def test_c3_card_commit_updates_card_and_preserves_log(
    tmp_path: Path,
) -> None:
    runtime = _runtime()
    card = _advancement_card(runtime)
    other = {
        "id": "card:other",
        "rule_id": "dnd2024_srd",
        "ruleset_revision": 1,
        "ruleset_character": _levelled_fighter(runtime, 1),
    }
    cards_deps = _card_library(tmp_path, [card, other])
    deps = _workbench_dependencies(runtime, cards_deps)
    target = {"kind": "card", "card_id": card["id"]}
    draft = _advancement_draft_for(_default_level_four_choices())
    request = _advancement_commit_request(
        runtime, card, draft,
        target=target, expected_revision=3, operation_id="op-card-1",
    )
    before_abilities = dict(card["ruleset_character"]["abilities"])
    envelope = await workbench_service.commit(deps, request)
    assert envelope["ok"] is True, envelope
    parsed = CommitResponse.model_validate(envelope)
    result = parsed.result
    assert result.mode.value == "advancement"
    assert result.revision == 4
    assert result.replayed is False
    assert result.operation_id == "op-card-1"
    written = character_cards.read_library(cards_deps)
    assert len(written) == 2
    updated = written[0]
    assert written[1] == other
    assert updated["ruleset_revision"] == 4
    canonical = updated["ruleset_character"]
    assert canonical["build"]["level"] == 4
    assert canonical["abilities"]["str"] == before_abilities["str"] + 1
    assert canonical["abilities"]["con"] == before_abilities["con"] + 1
    ops = updated["ruleset_workbench_operations"]
    assert len(ops) == 1
    assert ops[0]["operation_id"] == "op-card-1"
    assert ops[0]["plan_id"] == request["plan_id"]
    assert re.fullmatch(r"[0-9a-f]{64}", ops[0]["request_digest"])
    assert ops[0]["revision"] == 4
    assert ops[0]["result"]["revision"] == 4
    assert ops[0]["result"]["mode"] == "advancement"
    assert ops[0]["result"]["character"]["ruleset_character"]["build"]["level"] == 4
    assert updated["ruleset_operation_log"] == [
        {"operation_id": "legacy-card:target"},
    ]
    assert updated["gold"] == 77
    assert updated["currency"] == {"gp": 12}
    assert updated["key_items"] == ["item:key"]


@pytest.mark.asyncio
async def test_c4_commit_idempotency_replay_and_operation_cap(
    tmp_path: Path,
) -> None:
    runtime = _runtime()
    card = _advancement_card(runtime)
    cards_deps = _card_library(tmp_path, [card])
    deps = _workbench_dependencies(runtime, cards_deps)
    target = {"kind": "card", "card_id": card["id"]}
    request = _advancement_commit_request(
        runtime, card, _advancement_draft_for(_default_level_four_choices()),
        target=target, expected_revision=3, operation_id="op-cap-1",
    )
    first = await workbench_service.commit(deps, request)
    assert first["ok"] is True, first
    path = cards_deps.cards_path
    before_text = path.read_text(encoding="utf-8")
    before_mtime = path.stat().st_mtime_ns
    replay = await workbench_service.commit(deps, request)
    assert replay["ok"] is True, replay
    assert replay["result"]["replayed"] is True
    assert replay["result"] == {**first["result"], "replayed": True}
    assert path.read_text(encoding="utf-8") == before_text
    assert path.stat().st_mtime_ns == before_mtime
    assert len(
        character_cards.read_library(cards_deps)[0]["ruleset_workbench_operations"],
    ) == 1

    reused_request = copy.deepcopy(request)
    reused_request["draft"]["features"]["subclass_ref"] = "subclass:champion"
    reused_request["draft"]["class_ref"] = "class:fighter"
    reused_request["draft"]["choices"]["feat_ref"] = "feat:grappler"
    reused = await workbench_service.commit(deps, reused_request)
    assert reused["ok"] is False
    assert reused["error_code"] == "operation_id_reused"

    engine = Dnd2024AdvancementEngine(runtime.load_bundle("en"))
    for operation_id in ("op-cap-2", "op-cap-3", "op-cap-4", "op-cap-5"):
        current_card = character_cards.read_library(cards_deps)[0]
        current_level = int(
            current_card["ruleset_character"]["build"]["level"],
        )
        next_level = current_level + 1
        gained = engine.catalog.snapshot(
            "class:fighter", next_level,
        )["gained_feature_ids"]
        choices: dict[str, Any] = {}
        if "ability_score_improvement" in gained:
            choices.update({
                "feat_ref": "feat:ability_score_improvement",
                "ability_score_increases": {"str": 1, "con": 1},
            })
        if next_level == 7:
            choices["feature_choices"] = [{
                "owner": "subclass:champion",
                "feature_id": "additional_fighting_style",
                "choice_id": "fighting_style_feat",
                "selected_refs": ["feat:archery"],
            }]
        step_draft = _advancement_draft_for(choices)
        step_request = _advancement_commit_request(
            runtime, current_card, step_draft,
            target=target,
            expected_revision=int(current_card["ruleset_revision"]),
            operation_id=operation_id,
        )
        step_envelope = await workbench_service.commit(deps, step_request)
        assert step_envelope["ok"] is True, step_envelope
    final = character_cards.read_library(cards_deps)[0]
    assert final["ruleset_character"]["build"]["level"] == 8
    assert final["ruleset_revision"] == 8
    final_ops = final["ruleset_workbench_operations"]
    assert len(final_ops) == 4
    assert [entry["operation_id"] for entry in final_ops] == [
        "op-cap-2", "op-cap-3", "op-cap-4", "op-cap-5",
    ]
    assert all(entry["revision"] == index + 5 for index, entry in enumerate(
        final_ops,
    ))


@pytest.mark.asyncio
async def test_c5_card_commit_cas_and_plan_staleness(tmp_path: Path) -> None:
    runtime = _runtime()
    card = _advancement_card(runtime)
    draft = _advancement_draft_for(_default_level_four_choices())
    target = {"kind": "card", "card_id": card["id"]}

    cas_deps = _card_library(tmp_path / "cas", [card])
    cas_workbench = _workbench_dependencies(runtime, cas_deps)
    stale_request = _advancement_commit_request(
        runtime, card, draft,
        target=target, expected_revision=2, operation_id="op-stale-1",
    )
    stale = await workbench_service.commit(cas_workbench, stale_request)
    assert stale["ok"] is False
    assert stale["error_code"] == "stale_revision"
    assert character_cards.read_library(cas_deps)[0] == card

    bumped = copy.deepcopy(card)
    bumped["ruleset_revision"] = 4
    character_cards.write_library(cas_deps, [bumped])
    stale_again_request = _advancement_commit_request(
        runtime, card, draft,
        target=target, expected_revision=3, operation_id="op-stale-2",
    )
    stale_again = await workbench_service.commit(
        cas_workbench, stale_again_request,
    )
    assert stale_again["ok"] is False
    assert stale_again["error_code"] == "stale_revision"
    written = character_cards.read_library(cas_deps)[0]
    assert written["ruleset_revision"] == 4
    assert "ruleset_workbench_operations" not in written

    other = _advancement_card(runtime, card_id="card:other")
    moved_deps = _card_library(tmp_path / "target", [card, other])
    moved_workbench = _workbench_dependencies(runtime, moved_deps)
    moved_target = {"kind": "card", "card_id": "card:other"}
    moved_request = _advancement_commit_request(
        runtime, card, draft,
        target=moved_target, expected_revision=3, operation_id="op-moved",
    )
    moved_request["plan_id"] = _advancement_commit_request(
        runtime, card, draft,
        target=target, expected_revision=3, operation_id="op-moved",
    )["plan_id"]
    moved = await workbench_service.commit(moved_workbench, moved_request)
    assert moved["ok"] is False
    assert moved["error_code"] == "plan_stale"
    assert character_cards.read_library(moved_deps) == [card, other]

    input_deps = _card_library(tmp_path / "input", [card])
    input_workbench = _workbench_dependencies(runtime, input_deps)
    input_request = _advancement_commit_request(
        runtime, card, draft,
        target=target, expected_revision=3, operation_id="op-input",
    )
    input_request["draft"]["background_ref"] = "background:acolyte"
    input_stale = await workbench_service.commit(input_workbench, input_request)
    assert input_stale["ok"] is False
    assert input_stale["error_code"] == "plan_stale"
    assert character_cards.read_library(input_deps)[0] == card

    engine = Dnd2024AdvancementEngine(runtime.load_bundle("en"))
    level_four_canonical = engine.apply_next_level(
        _levelled_fighter(runtime, 3), _default_level_four_choices(),
    )
    level_four = _advancement_card(runtime)
    level_four["ruleset_character"] = level_four_canonical
    level_four["ruleset_revision"] = 4
    level_deps = _card_library(tmp_path / "level", [level_four])
    level_workbench = _workbench_dependencies(runtime, level_deps)
    level_request = _advancement_commit_request(
        runtime, card, draft,
        target=target, expected_revision=3, operation_id="op-level",
    )
    level_stale = await workbench_service.commit(level_workbench, level_request)
    assert level_stale["ok"] is False
    assert level_stale["error_code"] == "plan_stale"
    assert character_cards.read_library(level_deps)[0] == level_four


@pytest.mark.asyncio
async def test_c6_card_commit_runs_under_library_lock(tmp_path: Path) -> None:
    runtime = _runtime()
    draft = _advancement_draft_for(_default_level_four_choices())
    card = _advancement_card(runtime, card_id="card:reentrant")
    reentrant_deps = _card_library(tmp_path / "reentrant", [card])
    reentrant = _workbench_dependencies(runtime, reentrant_deps)
    target = {"kind": "card", "card_id": card["id"]}
    request = _advancement_commit_request(
        runtime, card, draft,
        target=target, expected_revision=3, operation_id="op-lock-1",
    )
    with character_cards.library_lock(reentrant_deps):
        envelope = await workbench_service.commit(reentrant, request)
    assert envelope["ok"] is True, envelope

    blocking_card = _advancement_card(runtime, card_id="card:blocking")
    blocking_deps = _card_library(tmp_path / "blocking", [blocking_card])
    entered = threading.Event()
    release = threading.Event()

    def slow_read() -> list[dict[str, Any]]:
        entered.set()
        assert release.wait(5)
        return character_cards.read_library(blocking_deps)

    blocking = _workbench_dependencies(
        runtime, blocking_deps, read_cards=slow_read,
    )
    blocking_request = _advancement_commit_request(
        runtime, blocking_card, draft,
        target={"kind": "card", "card_id": blocking_card["id"]},
        expected_revision=3, operation_id="op-lock-2",
    )
    outcome: dict[str, Any] = {}

    def run_commit() -> None:
        outcome["envelope"] = asyncio.run(
            workbench_service.commit(blocking, blocking_request),
        )

    worker = threading.Thread(target=run_commit)
    worker.start()
    assert entered.wait(5)
    acquired = threading.Event()

    def acquire() -> None:
        with character_cards.library_lock(blocking_deps):
            acquired.set()

    contender = threading.Thread(target=acquire)
    contender.start()
    contender.join(0.2)
    assert not acquired.is_set()
    assert contender.is_alive()
    release.set()
    worker.join(5)
    contender.join(5)
    assert acquired.is_set()
    assert outcome["envelope"]["ok"] is True


def test_c7_card_advancement_lock_is_called_and_shared(tmp_path: Path) -> None:
    entered: list[str] = []

    @contextmanager
    def fake_lock():
        entered.append("lock")
        yield

    deps = ruleset_advancement.CardAdvancementDependencies(
        read_cards=lambda: [],
        write_cards=lambda _cards: None,
        load_rule_by_id=lambda _rule_id, _language="": None,
        runtime_for_card=lambda _card: None,
        lock=fake_lock,
    )
    applied = ruleset_advancement.apply_card(deps, "missing-card", {})
    assert applied.get("ok") is False
    completed = ruleset_advancement.complete_card_choices(
        deps, "missing-card", {},
    )
    assert completed.get("ok") is False
    assert entered == ["lock", "lock"]

    from src.engine.game_instance import GameRegistry
    from src.lorebook.store import LorebookStore
    from src.webui.composition import (
        ContentCreatorDomainDependencies,
        assemble_content_creator_domain,
    )

    data_dir = tmp_path / "data"
    data_dir.mkdir()
    registry = GameRegistry(data_dir / "saves")
    lorebook = LorebookStore(data_dir / "lorebook.db")
    rules_dir = tmp_path / "rules"
    worlds_dir = tmp_path / "worlds"
    rules_dir.mkdir()
    worlds_dir.mkdir()
    try:
        bundle = assemble_content_creator_domain(
            ContentCreatorDomainDependencies(
                data_dir=data_dir,
                registry=registry,
                lorebook=lorebook,
                rules_dir=rules_dir,
                worlds_dir=worlds_dir,
            )
        )
        lock = bundle.card_advancement_dependencies.lock()
        assert lock is character_cards.library_lock(
            bundle.character_card_dependencies,
        )
    finally:
        lorebook.close()


@pytest.mark.asyncio
async def test_c8_seat_commit_success_preserves_live_and_consumes_entitlement(
    tmp_path: Path,
) -> None:
    runtime = _runtime()
    sheet = _seat_sheet(runtime)
    instance = _SeatInstance({
        "p1": {"character_name": "Target", "character_sheet": copy.deepcopy(sheet)},
    })
    saved: list[Any] = []

    async def save(target: Any) -> None:
        saved.append(target)

    deps = _workbench_dependencies(
        runtime,
        character_cards.CharacterCardDependencies(
            cards_path=tmp_path / "unused.json",
        ),
        get_game_instance=lambda _key: instance,
        save_game_instance=save,
        session_uid="p1",
    )
    draft = _advancement_draft_for(_default_level_four_choices())
    target = {"kind": "seat", "game_key": "web|game|bot", "user_id": "p1"}
    request = _advancement_commit_request(
        runtime, sheet, draft,
        target=target, expected_revision=3, operation_id="op-seat-1",
    )
    envelope = await workbench_service.commit(deps, request)
    assert envelope["ok"] is True, envelope
    parsed = CommitResponse.model_validate(envelope)
    assert parsed.result.revision == 4
    assert parsed.result.replayed is False
    assert len(saved) == 1
    assert saved[0] is instance
    written = instance.players["p1"]["character_sheet"]
    assert written["ruleset_revision"] == 4
    assert written["ruleset_character"]["build"]["level"] == 4
    assert written["ruleset_operation_log"] == [
        {"operation_id": "legacy-card:seat"},
    ]
    assert len(written["ruleset_workbench_operations"]) == 1
    assert written["ruleset_workbench_operations"][0]["operation_id"] == "op-seat-1"
    assert written["gold"] == 77
    assert written["currency"] == {"gp": 12}
    assert written["key_items"] == ["item:key"]
    advancement = instance.modules["ruleset_runtime"]["state"]["advancement"]
    assert advancement["entitlements"] == {}
    assert len(advancement["history"]) == 1
    assert advancement["history"][0]["type"] == "consumed"


@pytest.mark.asyncio
async def test_c8_seat_commit_failure_branches(tmp_path: Path) -> None:
    runtime = _runtime()
    sheet = _seat_sheet(runtime)
    draft = _advancement_draft_for(_default_level_four_choices())
    target = {"kind": "seat", "game_key": "web|game|bot", "user_id": "p1"}
    request = _advancement_commit_request(
        runtime, sheet, draft,
        target=target, expected_revision=3, operation_id="op-seat-fail",
    )
    cards_deps = character_cards.CharacterCardDependencies(
        cards_path=tmp_path / "unused.json",
    )

    async def save(_target: Any) -> None:
        return None

    def player_state() -> dict[str, Any]:
        return {
            "p1": {"character_name": "Target", "character_sheet": copy.deepcopy(sheet)},
        }

    not_entered = _SeatInstance(player_state(), entered=False)
    not_entered_deps = _workbench_dependencies(
        runtime, cards_deps,
        get_game_instance=lambda _key: not_entered,
        save_game_instance=save,
        session_uid="p1",
    )
    rejected = await workbench_service.commit(not_entered_deps, request)
    assert rejected["ok"] is False
    assert rejected["error_code"] == "stale_revision"
    assert not_entered.players == player_state()

    first = _SeatInstance(player_state())
    second = _SeatInstance(player_state())
    lookups = {"count": 0}

    def changing_instance(_key: str) -> Any:
        lookups["count"] += 1
        return first if lookups["count"] == 1 else second

    moved_deps = _workbench_dependencies(
        runtime, cards_deps,
        get_game_instance=changing_instance,
        save_game_instance=save,
        session_uid="p1",
    )
    moved = await workbench_service.commit(moved_deps, request)
    assert moved["ok"] is False
    assert moved["error_code"] == "stale_revision"
    assert first.players == player_state()

    no_entitlement = _SeatInstance(player_state(), entitlements={})
    no_entitlement_deps = _workbench_dependencies(
        runtime, cards_deps,
        get_game_instance=lambda _key: no_entitlement,
        save_game_instance=save,
        session_uid="p1",
    )
    unavailable = await workbench_service.commit(
        no_entitlement_deps, request,
    )
    assert unavailable["ok"] is False
    assert unavailable["error_code"] == "ruleset_workbench_unavailable"
    assert no_entitlement.players == player_state()
    assert (
        no_entitlement.modules["ruleset_runtime"]["state"]["advancement"][
            "entitlements"
        ]
        == {}
    )

    rollback_instance = _SeatInstance(player_state())

    async def failing_save(_target: Any) -> None:
        raise RuntimeError("disk full")

    restored: list[Any] = []
    original_restore = runtime.restore_live_advancement

    def spy_restore(target: Any, snapshot: Any) -> None:
        restored.append(snapshot)
        original_restore(target, snapshot)

    runtime.restore_live_advancement = spy_restore
    try:
        rollback_deps = _workbench_dependencies(
            runtime, cards_deps,
            get_game_instance=lambda _key: rollback_instance,
            save_game_instance=failing_save,
            session_uid="p1",
        )
        before_player = copy.deepcopy(rollback_instance.players["p1"])
        before_advancement = copy.deepcopy(
            rollback_instance.modules["ruleset_runtime"]["state"]["advancement"],
        )
        with pytest.raises(RuntimeError, match="disk full"):
            await workbench_service.commit(rollback_deps, request)
        assert rollback_instance.players["p1"] == before_player
        assert (
            rollback_instance.modules["ruleset_runtime"]["state"]["advancement"]
            == before_advancement
        )
        assert len(restored) == 1
    finally:
        runtime.restore_live_advancement = original_restore


@pytest.mark.asyncio
async def test_c9_commit_target_authorization_and_missing_targets(
    tmp_path: Path,
) -> None:
    runtime = _runtime()
    card = _advancement_card(runtime)
    draft = _advancement_draft_for(_default_level_four_choices())
    target = {"kind": "card", "card_id": card["id"]}

    denied_deps = _card_library(tmp_path / "denied", [card])
    denied = await workbench_service.commit(
        _workbench_dependencies(
            runtime, denied_deps, card_library_allowed=False,
        ),
        _advancement_commit_request(
            runtime, card, draft,
            target=target, expected_revision=3, operation_id="op-deny-card",
        ),
    )
    assert denied["ok"] is False
    assert denied["error_code"] == "target_not_found"
    assert character_cards.read_library(denied_deps)[0] == card

    sheet = _seat_sheet(runtime)
    seat_target = {"kind": "seat", "game_key": "web|game|bot", "user_id": "p1"}
    sheet_request = _advancement_commit_request(
        runtime, sheet, draft,
        target=seat_target, expected_revision=3, operation_id="op-deny-seat",
    )
    cards_deps = character_cards.CharacterCardDependencies(
        cards_path=tmp_path / "unused.json",
    )

    async def save(_target: Any) -> None:
        return None

    forbidden_instance = _SeatInstance({
        "p1": {"character_name": "Target", "character_sheet": copy.deepcopy(sheet)},
    })
    forbidden = await workbench_service.commit(
        _workbench_dependencies(
            runtime, cards_deps,
            get_game_instance=lambda _key: forbidden_instance,
            save_game_instance=save,
            session_uid="stranger",
            can_modify=lambda *_args: False,
        ),
        sheet_request,
    )
    assert forbidden["ok"] is False
    assert forbidden["error_code"] == "target_not_found"
    assert forbidden_instance.players["p1"]["character_sheet"] == sheet

    gm_instance = _SeatInstance({
        "p1": {"character_name": "Target", "character_sheet": copy.deepcopy(sheet)},
    })
    allowed = await workbench_service.commit(
        _workbench_dependencies(
            runtime, cards_deps,
            get_game_instance=lambda _key: gm_instance,
            save_game_instance=save,
            session_uid="gm",
            can_modify=lambda session, target_uid, gm_uid, owner: (
                session == target_uid or session == gm_uid or owner
            ),
        ),
        sheet_request,
    )
    assert allowed["ok"] is True, allowed
    assert gm_instance.players["p1"]["character_sheet"]["ruleset_revision"] == 4

    missing_card_deps = _card_library(tmp_path / "missing", [card])
    missing_target = {"kind": "card", "card_id": "card:missing"}
    missing_request = _advancement_commit_request(
        runtime, card, draft,
        target=missing_target, expected_revision=3, operation_id="op-missing-card",
    )
    missing = await workbench_service.commit(
        _workbench_dependencies(runtime, missing_card_deps), missing_request,
    )
    assert missing["ok"] is False
    assert missing["error_code"] == "target_not_found"

    missing_seat = await workbench_service.commit(
        _workbench_dependencies(
            runtime, cards_deps,
            get_game_instance=lambda _key: None,
            save_game_instance=save,
            session_uid="p1",
        ),
        sheet_request,
    )
    assert missing_seat["ok"] is False
    assert missing_seat["error_code"] == "target_not_found"

    wrong_rule = copy.deepcopy(card)
    wrong_rule["id"] = "card:wrong-rule"
    wrong_rule["rule_id"] = "another_rule"
    wrong_rule_deps = _card_library(tmp_path / "wrong-rule", [wrong_rule])
    wrong_rule_envelope = await workbench_service.commit(
        _workbench_dependencies(runtime, wrong_rule_deps),
        _advancement_commit_request(
            runtime, wrong_rule, draft,
            target={"kind": "card", "card_id": wrong_rule["id"]},
            expected_revision=3, operation_id="op-wrong-rule",
        ),
    )
    assert wrong_rule_envelope["ok"] is False
    assert wrong_rule_envelope["error_code"] == "target_not_found"

    plain_card = {
        "id": "card:plain",
        "rule_id": "dnd2024_srd",
        "ruleset_revision": 3,
        "character_name": "Plain",
    }
    plain_deps = _card_library(tmp_path / "plain", [plain_card])
    plain_request = _advancement_commit_request(
        runtime, card, draft,
        target={"kind": "card", "card_id": plain_card["id"]},
        expected_revision=3, operation_id="op-plain-card",
    )
    plain = await workbench_service.commit(
        _workbench_dependencies(runtime, plain_deps), plain_request,
    )
    assert plain["ok"] is False
    assert plain["error_code"] == "ruleset_workbench_unavailable"

    plain_seat_instance = _SeatInstance({
        "p1": {"character_name": "Plain", "character_sheet": {}},
    })
    plain_seat = await workbench_service.commit(
        _workbench_dependencies(
            runtime, cards_deps,
            get_game_instance=lambda _key: plain_seat_instance,
            save_game_instance=save,
            session_uid="p1",
        ),
        sheet_request,
    )
    assert plain_seat["ok"] is False
    assert plain_seat["error_code"] == "ruleset_workbench_unavailable"


def test_c10_workbench_not_implemented_is_removed_from_contract() -> None:
    import src.rulesets.dnd2024.character.authoring as authoring
    from src.rulesets.dnd2024.character.authoring.error_codes import (
        WORKBENCH_HTTP_ERROR_CODES,
        WORKBENCH_HTTP_STATUS,
    )

    assert "workbench_not_implemented" not in WORKBENCH_HTTP_ERROR_CODES
    assert "workbench_not_implemented" not in WORKBENCH_HTTP_STATUS
    assert set(WORKBENCH_HTTP_ERROR_CODES) == set(WORKBENCH_HTTP_STATUS)
    assert set(WORKBENCH_HTTP_STATUS.values()) <= {400, 404, 409, 413, 422, 501}
    schema_text = json.dumps(authoring.contract_schema())
    assert "workbench_not_implemented" not in schema_text


_RULE_ID = "dnd2024_srd"


def _prepare_web_rule(api: Any) -> None:
    (api._rules_dir / f"{_RULE_ID}.json").write_text(
        json.dumps({
            "rule_id": _RULE_ID,
            "runtime": {"id": "core:dnd2024", "minimum_version": 1},
            "dice_system": "d20",
        }),
        encoding="utf-8",
    )


def _rolled_hero(runtime: Dnd2024Runtime) -> tuple[dict[str, Any], dict[str, Any]]:
    draft, _choices = _draft(runtime, locale="en")
    finalized = runtime.finalize_character(None, draft)
    finalized["ruleset_character"]["ability_roll"] = copy.deepcopy(
        draft["ability_roll"],
    )
    return finalized, copy.deepcopy(draft["ability_roll"])


def _instance_roll(instance: Any, user_id: str) -> dict[str, Any] | None:
    sheet = instance.get_character_sheet(user_id)
    if not isinstance(sheet, dict):
        return None
    canonical = sheet.get("ruleset_character")
    if not isinstance(canonical, dict):
        return None
    raw = canonical.get("ability_roll")
    return raw if isinstance(raw, dict) else None


@pytest.mark.asyncio
async def test_c11_create_path_preserves_ability_roll(web_api: Any) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    _prepare_web_rule(api)
    runtime = _runtime()
    character, roll = _rolled_hero(runtime)
    created = await api.create_game(
        "template_world", rule_id=_RULE_ID, players=[character], language="en",
    )
    assert created["ok"] is True, created
    instance = registry.get(api._parse_key(created["game_key"]))
    assert instance.players
    assert any(
        _instance_roll(instance, user_id) == roll for user_id in instance.players
    )


@pytest.mark.asyncio
async def test_c11_join_path_preserves_ability_roll(web_api: Any) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    _prepare_web_rule(api)
    runtime = _runtime()
    character, _roll = _rolled_hero(runtime)
    created = await api.create_game(
        "template_world", rule_id=_RULE_ID, players=[character], language="en",
    )
    assert created["ok"] is True, created
    instance = registry.get(api._parse_key(created["game_key"]))
    second, second_roll = _rolled_hero(runtime)
    joined = await api.create_player(
        created["game_key"], second, assign_new_id=True,
    )
    assert joined["ok"] is True, joined
    assert _instance_roll(instance, joined["user_id"]) == second_roll


@pytest.mark.asyncio
async def test_c11_seed_path_preserves_ability_roll(web_api: Any) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    _prepare_web_rule(api)
    runtime = _runtime()
    character, _roll = _rolled_hero(runtime)
    created = await api.create_game(
        "template_world", rule_id=_RULE_ID, players=[character], language="en",
    )
    assert created["ok"] is True, created
    seeded_character, seeded_roll = _rolled_hero(runtime)
    seeded = await api.create_from_seed(
        created["seed_code"], players=[seeded_character], language="en",
    )
    assert seeded["ok"] is True, seeded
    seeded_instance = registry.get(api._parse_key(seeded["game_key"]))
    assert any(
        _instance_roll(seeded_instance, user_id) == seeded_roll
        for user_id in seeded_instance.players
    )


@pytest.mark.asyncio
async def test_c11_adopt_path_preserves_ability_roll(web_api: Any) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    _prepare_web_rule(api)
    runtime = _runtime()
    character, _roll = _rolled_hero(runtime)
    created = await api.create_game(
        "template_world", rule_id=_RULE_ID, players=[character], language="en",
    )
    assert created["ok"] is True, created
    instance = registry.get(api._parse_key(created["game_key"]))
    user_id = next(iter(instance.players))
    card_character, card_roll = _rolled_hero(runtime)
    saved = api.save_character_card(card_character)
    assert saved.get("ok") is True, saved
    card = saved["card"]
    assert card["ruleset_character"]["ability_roll"] == card_roll
    adopted = await api.adopt_ruleset_character_card(
        created["game_key"], user_id, card["id"], gm_authority=True,
    )
    assert adopted.get("ok") is True, adopted
    assert _instance_roll(instance, user_id) == card_roll


@pytest.mark.asyncio
async def test_c11_legacy_broken_and_missing_rolls_rebuild_without_record(
    web_api: Any,
) -> None:
    api, _lorebook, registry, _llm, _worlds = web_api
    _prepare_web_rule(api)
    runtime = _runtime()
    hero, _roll = _rolled_hero(runtime)
    created = await api.create_game(
        "template_world", rule_id=_RULE_ID, players=[hero], language="en",
    )
    assert created["ok"] is True, created
    instance = registry.get(api._parse_key(created["game_key"]))

    legacy_character = copy.deepcopy(hero)
    legacy_character["ruleset_character"]["ability_roll"] = {
        "mode": "unverified",
        "source": "legacy",
    }
    joined_legacy = await api.create_player(
        created["game_key"], legacy_character,
    )
    assert joined_legacy["ok"] is True, joined_legacy
    legacy_sheet = instance.get_character_sheet(joined_legacy["user_id"])
    assert "ability_roll" not in legacy_sheet["ruleset_character"]

    broken_character = copy.deepcopy(hero)
    broken_character["ruleset_character"]["ability_roll"] = {"mode": "rolled"}
    joined_broken = await api.create_player(
        created["game_key"], broken_character,
    )
    assert joined_broken["ok"] is True, joined_broken
    broken_sheet = instance.get_character_sheet(joined_broken["user_id"])
    assert "ability_roll" not in broken_sheet["ruleset_character"]

    old_character = copy.deepcopy(hero)
    old_character["ruleset_character"].pop("ability_roll", None)
    joined_old = await api.create_player(created["game_key"], old_character)
    assert joined_old["ok"] is True, joined_old
    old_sheet = instance.get_character_sheet(joined_old["user_id"])
    assert "ability_roll" not in old_sheet["ruleset_character"]
    sheet_response = runtime.workbench_sheet(
        {"rule_id": _RULE_ID}, {"character": old_sheet},
    )
    assert sheet_response["ok"] is True, sheet_response
    assert sheet_response["result"]["ability_status"] == "unverified"


def test_c12_single_validation_in_evaluate_and_legacy_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runtime = _runtime()
    draft, _choices = _draft(runtime, locale="en")
    plan = _plan(runtime, draft)
    calls: list[dict[str, Any]] = []
    original_validate = Dnd2024CharacterBuilder.validate

    def spy_validate(
        self: Dnd2024CharacterBuilder, value: dict[str, Any],
    ) -> list[str]:
        calls.append(value)
        return original_validate(self, value)

    monkeypatch.setattr(Dnd2024CharacterBuilder, "validate", spy_validate)
    result = _evaluate(runtime, plan, draft)
    assert result["readiness"] == "ready"
    assert len(calls) == 1

    calls.clear()
    character = runtime.derive_character(None, draft)
    assert character["build"]["level"] == 1
    assert len(calls) == 2

    calls.clear()
    invalid = {"locale": "en", "name": "Partial"}
    with pytest.raises(ValueError):
        runtime.derive_character(None, invalid)
    assert len(calls) == 1


def test_sheet_projection_lists_non_skill_proficiencies_in_both_locales() -> None:
    runtime = _runtime()
    preset = next(
        row for row in runtime.builder_choices(None, {"locale": "en"})["quick_presets"]
        if row["id"] == "lucky_scout"
    )
    canonical = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Scout"},
    )["ruleset_character"]

    english_sections = {
        section.id: section
        for section in project_sheet(canonical, runtime.load_bundle("en")).sections
    }
    english = english_sections["proficiencies"]
    assert english.kind.value == "proficiencies"
    entries = {entry.id: (entry.label, entry.value) for entry in english.entries}
    assert entries["save"] == ("Saving throw proficiencies", "Dexterity, Intelligence")
    assert entries["armor"] == ("Armor training", "Light armor")
    assert entries["weapon"] == (
        "Weapon training",
        "Simple weapons, Martial weapons with Finesse or Light",
    )
    assert entries["tool"] == ("Tool proficiencies", "Thieves' Tools")
    assert entries["language"] == (
        "Languages",
        "Common, Halfling, Goblin, Elvish, Thieves' Cant",
    )

    chinese_sections = {
        section.id: section
        for section in project_sheet(canonical, runtime.load_bundle("zh-CN")).sections
    }
    chinese = chinese_sections["proficiencies"]
    zh_entries = {entry.id: (entry.label, entry.value) for entry in chinese.entries}
    assert zh_entries["save"] == ("豁免熟练", "敏捷、智力")
    assert zh_entries["armor"] == ("护甲熟练", "轻甲")
    assert zh_entries["weapon"] == ("武器熟练", "简易武器、具有灵巧或轻型属性的军用武器")
    assert zh_entries["tool"] == ("工具熟练", "盗贼工具")
    assert zh_entries["language"] == (
        "语言",
        "通用语、半身人语、地精语、精灵语、盗贼黑话",
    )
