"""CWB5b: advancement requirement mapping for editable workbench payloads."""

from __future__ import annotations

import re
from typing import Any

import pytest
from webapi_harness import web_api  # noqa: F401

import test_character_workbench_protocol as T
from src.rulesets.dnd2024.character.authoring.contracts import PlanResponse
from src.rulesets.dnd2024.character.authoring.plan import (
    _issue_from_reason,
    advancement_requirements,
)
from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
SNAKE_RE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")


def _plan_result(runtime: Any, canonical: dict[str, Any], target_level: int, draft: dict[str, Any]):
    response = T._advancement_plan(
        runtime, canonical, target_level=target_level, draft=draft, revision=3,
    )
    assert response["ok"] is True, response
    result = PlanResponse.model_validate(response).result
    return result, {requirement.id: requirement for requirement in result.requirements}


def _base_character(
    runtime: Any, class_ref: str, *, locale: str = "en",
) -> dict[str, Any]:
    draft, choices = T._draft(
        runtime, class_ref=class_ref, species_ref="species:human",
        background_ref="background:sage", locale=locale, name="Target",
    )
    try:
        return runtime.finalize_character(None, draft)["ruleset_character"]
    except ValueError as exc:
        match = re.search(r"cantrip_refs must contain exactly (\d+)", str(exc))
        if not match:
            raise
        need = int(match.group(1))
        refs = list((draft.get("class_spell_choices") or {}).get("cantrip_refs") or [])
        for option in (choices.get("class_spells") or {}).get("cantrips") or []:
            if len(refs) >= need:
                break
            ref = option.get("ref") or f"spell:{option['id']}"
            if ref not in refs:
                refs.append(ref)
        draft.setdefault("class_spell_choices", {})["cantrip_refs"] = refs
        return runtime.finalize_character(None, draft)["ruleset_character"]


def _auto_choices(preview: dict[str, Any], canonical: dict[str, Any]) -> dict[str, Any]:
    choices: dict[str, Any] = {"hp_method": "fixed"}
    spellcasting = (canonical.get("spellcasting") or {}).get("class") or {}
    prev_c = list(spellcasting.get("cantrip_refs") or [])
    prev_p = list(spellcasting.get("prepared_spell_refs") or [])
    prev_b = list(spellcasting.get("spellbook_refs") or [])
    for requirement in preview["requirements"]:
        rid, kind = requirement["id"], requirement["kind"]
        if kind == "single" and rid == "subclass_ref":
            choices["subclass_ref"] = requirement["options"][0]["value"]
        elif kind == "spell_selection":
            cantrips = requirement.get("cantrips") or []
            leveled = requirement.get("leveled_spells") or []
            cantrip_count = int(requirement.get("cantrip_count") or 0)
            prepared_count = int(requirement.get("prepared_spell_count") or 0)
            minimum = int(requirement.get("spellbook_minimum") or 0)
            additions = int(requirement.get("spellbook_additions") or 0)
            c_refs = [o["ref"] for o in cantrips if o.get("ref")]
            lv_refs = [o["ref"] for o in leveled if o.get("ref")]
            new_c = list(prev_c)
            for ref in [*c_refs, *prev_c]:
                if len(new_c) >= cantrip_count:
                    break
                if ref not in new_c:
                    new_c.append(ref)
            new_b = list(prev_b)
            target_b = max(minimum, len(prev_b) + additions) if (minimum or additions) else len(prev_b)
            for ref in lv_refs:
                if len(new_b) >= target_b:
                    break
                if ref not in new_b:
                    new_b.append(ref)
            pool = new_b if new_b else lv_refs
            new_p = list(prev_p)
            for ref in [*pool, *lv_refs]:
                if len(new_p) >= prepared_count:
                    break
                if ref not in new_p:
                    new_p.append(ref)
            choices["class_spell_choices"] = {
                "cantrip_refs": new_c,
                "prepared_spell_refs": new_p,
                "spellbook_refs": new_b,
            }
        elif kind == "feature_choice" and requirement.get("count"):
            selected: list[Any] = []
            for option in requirement.get("options") or []:
                if option.get("available") is False:
                    continue
                binds = option.get("bind_options") or []
                if binds:
                    good = next(
                        (b for b in binds if b.get("available") is not False), None,
                    )
                    if good is None:
                        continue
                    selected.append({"ref": option["value"], "object_ref": good["value"]})
                else:
                    selected.append(option["value"])
            picked = selected[: int(requirement["count"])]
            if picked:
                choices.setdefault("feature_choices", []).append({
                    "owner": requirement.get("owner"),
                    "feature_id": requirement.get("feature_id"),
                    "choice_id": requirement.get("choice_id"),
                    "selected_refs": picked,
                })
        elif kind == "metamagic":
            count = int(requirement.get("count") or 0)
            options = [o["value"] for o in requirement.get("options") or []]
            if count and len(options) >= count:
                choices["metamagic_option_ids"] = options[:count]
        elif kind == "known_forms":
            count = int(requirement.get("count") or 0)
            options = [o["value"] for o in requirement.get("options") or []]
            if count and len(options) >= count:
                choices["known_form_refs"] = options[:count]
    return choices


def _advance_to(runtime: Any, canonical: dict[str, Any], level: int) -> dict[str, Any]:
    engine = Dnd2024AdvancementEngine(runtime.load_bundle("en"))
    while int(canonical["build"]["level"]) < level:
        preview = engine.preview_next_level(canonical, {})
        choices = _auto_choices(preview, canonical)
        checked = engine.preview_next_level(canonical, choices)
        assert not checked["errors"], checked["errors"]
        canonical = engine.apply_next_level(canonical, choices)
    return canonical


def test_b1_fighter_advancement_payloads_carry_draft_keys_and_feat_profiles() -> None:
    runtime = T._runtime()
    canonical = T._levelled_fighter(runtime, 3)
    canonical.get("features", {}).pop("subclass_ref", None)
    draft = T._advancement_draft()
    _result, by_id = _plan_result(runtime, canonical, 4, draft)

    assert by_id["subclass_ref"].payload["draft_key"] == "choices.subclass_ref"
    feat = by_id["feat_ref"]
    assert feat.payload["draft_key"] == "choices.feat_ref"
    boolean_profiles = []
    for option in feat.options:
        assert isinstance(option.facts, dict)
        assert "ability_increase" in option.facts
        boolean_profiles.append(option.facts["ability_increase"])
    asi_option = next(
        option for option in feat.options
        if option.ref == "feat:ability_score_improvement"
    )
    assert asi_option.facts["ability_increase"] == {
        "points": 2,
        "allowed": "any",
        "maximum": 20,
        "pattern": "2_or_1_1",
        "auto": None,
    }
    assert any(profile is None for profile in boolean_profiles)

    asi = by_id["ability_score_increases"]
    assert asi.payload["draft_key"] == "choices.ability_score_increases"
    assert asi.payload["total"] == 2
    assert asi.payload["maximum_score"] == 20
    assert asi.payload["pattern"] == "2_or_1_1"
    assert asi.payload["allowed"] == "any"
    assert "auto" in asi.payload


def test_b2_wizard_advancement_exposes_spell_baseline_and_feature_slots() -> None:
    runtime = T._runtime()
    draft, _choices = T._draft(runtime, locale="en")
    canonical = runtime.finalize_character(None, draft)["ruleset_character"]
    adv_draft = {
        "class_ref": "class:wizard",
        "species_ref": "species:human",
        "background_ref": "background:sage",
        "locale": "en",
    }
    _result, by_id = _plan_result(runtime, canonical, 2, adv_draft)

    spells = by_id["class_spell_choices"]
    assert spells.payload["draft_key"] == "choices.class_spell_choices"
    previous = spells.payload["previous_lists"]
    current = canonical["spellcasting"]["class"]
    assert previous == {
        "cantrip_refs": list(current["cantrip_refs"]),
        "prepared_spell_refs": list(current["prepared_spell_refs"]),
        "spellbook_refs": list(current["spellbook_refs"]),
    }

    feature_rows = [
        requirement for rid, requirement in by_id.items()
        if rid.startswith("feature_choice:")
    ]
    assert feature_rows
    for requirement in feature_rows:
        payload = requirement.payload
        assert payload["draft_key"] == "choices.feature_choices"
        assert "choice_id" not in payload
        slot = payload["slot"]
        assert set(slot) == {"owner", "feature_id", "choice_id"}
        assert requirement.id == (
            f"feature_choice:{slot['owner']}:{slot['feature_id']}:{slot['choice_id']}"
        )


def test_b3_warlock_pool_exposes_slot_replacements_and_bind_options() -> None:
    runtime = T._runtime()
    canonical = _base_character(runtime, "class:warlock")
    draft = {
        "class_ref": "class:warlock",
        "species_ref": "species:human",
        "background_ref": "background:sage",
        "locale": "en",
    }
    _result, by_id = _plan_result(runtime, canonical, 2, draft)
    requirement = by_id["feature_choice:class:warlock:eldritch_invocations:invocations"]
    payload = requirement.payload
    assert payload["draft_key"] == "choices.feature_choices"
    assert payload["slot"] == {
        "owner": "class:warlock",
        "feature_id": "eldritch_invocations",
        "choice_id": "invocations",
    }
    assert isinstance(payload["total"], int)
    assert isinstance(payload["owned"], int)
    assert isinstance(payload["shortfall"], int)

    replace = payload["replace"]
    assert replace["count"] >= 1
    assert replace["drop_options"] and replace["add_options"]
    for row in [*replace["drop_options"], *replace["add_options"]]:
        assert row["ref"]
        assert "object_ref" in row
        assert row["name"] and row["name"] != row["ref"]
        assert not row["name"].startswith("feature:")
        assert "_" not in row["name"]

    bound = [
        option for option in requirement.options
        if (option.facts or {}).get("bind_options")
    ]
    assert bound
    assert all(
        set(bind) == {"value", "name", "available", "unavailable_reasons"}
        and bind["name"] and bind["name"] != bind["value"]
        and not bind["name"].startswith("spell:")
        for option in bound
        for bind in option.facts["bind_options"]
    )
    unavailable = [
        issue
        for option in bound
        for bind in option.facts["bind_options"]
        if bind["available"] is False
        for issue in bind["unavailable_reasons"]
    ]
    assert unavailable
    for issue in unavailable:
        assert SNAKE_RE.fullmatch(issue["code"])
        assert issue["message"] and issue["message"] != issue["code"]


def test_b4_sorcerer_metamagic_payloads_carry_draft_keys_and_localized_known() -> None:
    runtime = T._runtime()
    canonical = _base_character(runtime, "class:sorcerer", locale="zh-CN")
    draft = {
        "class_ref": "class:sorcerer",
        "species_ref": "species:human",
        "background_ref": "background:sage",
        "locale": "zh-CN",
    }
    _first, by_id_one = _plan_result(runtime, canonical, 2, draft)
    metamagic = by_id_one["metamagic_option_ids"]
    assert metamagic.payload["draft_key"] == "choices.metamagic_option_ids"
    assert metamagic.options
    for option in metamagic.options:
        assert option.name != option.ref
        assert "_" not in option.name
        assert CJK_RE.search(option.name)

    level_two = _advance_to(runtime, canonical, 2)
    _second, by_id_three = _plan_result(runtime, level_two, 3, draft)
    replacement = by_id_three["metamagic_replace"]
    assert replacement.payload["draft_key"] == "choices.metamagic_replace"
    assert replacement.payload["known"]
    known_options = replacement.payload["known_options"]
    assert [row["value"] for row in known_options] == replacement.payload["known"]
    for row in known_options:
        assert row["name"] != row["value"]
        assert "_" not in row["name"]
        assert CJK_RE.search(row["name"])
    for option in replacement.options:
        assert option.name != option.ref
        assert "_" not in option.name
        assert CJK_RE.search(option.name)


def test_b5_druid_known_forms_payload_and_option_cr() -> None:
    runtime = T._runtime()
    canonical = _base_character(runtime, "class:druid")
    draft = {
        "class_ref": "class:druid",
        "species_ref": "species:human",
        "background_ref": "background:sage",
        "locale": "en",
    }
    _result, by_id = _plan_result(runtime, canonical, 2, draft)
    requirement = by_id["known_form_refs"]
    assert requirement.payload["draft_key"] == "choices.known_form_refs"
    assert requirement.options
    assert all("cr" in option.facts for option in requirement.options)
    assert requirement.max_selections == requirement.payload["count"]


def test_b6_hp_requirement_reads_class_hit_die_and_localizes_names() -> None:
    runtime = T._runtime()
    en_bundle = runtime.load_bundle("en")
    zh_bundle = runtime.load_bundle("zh-CN")

    seen: dict[str, tuple[int, int]] = {}
    for class_id in ("fighter", "rogue", "wizard"):
        entity = en_bundle.get("class", class_id)
        hit_die = int(entity["hit_die"])
        fixed = int(entity["fixed_hp_per_level"])
        seen[class_id] = (hit_die, fixed)
        requirements = advancement_requirements(
            [], en_bundle, class_ref=f"class:{class_id}",
        )
        assert [requirement.id for requirement in requirements] == ["hp_method"]
        hp = requirements[0]
        assert hp.kind.value == "choice"
        assert hp.required is True
        assert hp.payload == {
            "draft_key": "choices.hp_method",
            "roll_draft_key": "choices.hp_roll",
            "hit_die": hit_die,
            "fixed_hp_per_level": fixed,
            "min_roll": 1,
            "default_ref": "fixed",
        }
        assert [option.ref for option in hp.options] == ["fixed", "rolled"]
        assert all(not CJK_RE.search(option.name) for option in hp.options)

        zh_requirements = advancement_requirements(
            [], zh_bundle, class_ref=f"class:{class_id}",
        )
        zh_hp = zh_requirements[0]
        assert all(CJK_RE.search(option.name) for option in zh_hp.options)
        assert [option.name for option in zh_hp.options] != [
            option.name for option in hp.options
        ]

    assert seen["fighter"] != seen["wizard"]
    assert advancement_requirements([], en_bundle) == []
    # Single-argument backward compatibility stays intact.
    assert all(requirement.id != "hp_method" for requirement in advancement_requirements([], en_bundle))


def test_b7_reason_codes_localize_known_codes_and_keep_unknown_text() -> None:
    zh_issue = _issue_from_reason("not_proficient", "zh-CN")
    assert zh_issue.code == "not_proficient"
    assert zh_issue.severity.value == "warning"
    assert CJK_RE.search(zh_issue.message or "")
    en_issue = _issue_from_reason("not_proficient", "en")
    assert en_issue.code == "not_proficient"
    assert en_issue.message and not CJK_RE.search(en_issue.message)
    assert en_issue.message != "not_proficient"

    unknown = _issue_from_reason("some_future_reason", "zh-CN")
    assert unknown.code == "some_future_reason"
    assert unknown.message == "some_future_reason"

    text = _issue_from_reason("Not a code", "en")
    assert text.code == "option_unavailable"
    assert text.message == "Not a code"

    empty = _issue_from_reason("", "en")
    assert empty.code == "option_unavailable"
    assert empty.message and empty.message != "option_unavailable"


def test_b8_advancement_evaluate_accepts_valid_choices_and_rejects_hp_roll_with_fixed() -> None:
    runtime = T._runtime()
    canonical = T._levelled_fighter(runtime, 3)
    draft = T._advancement_draft()
    plan = T._advancement_plan(
        runtime, canonical, target_level=4, draft=draft, revision=3,
    )
    assert plan["ok"] is True
    base_choices = T._default_level_four_choices()
    rolled = {**draft, "choices": {**base_choices, "hp_method": "rolled", "hp_roll": 7}}
    response = T._advancement_evaluate(
        runtime, plan, rolled, canonical, revision=3,
    )
    assert response["ok"] is True
    result = response["result"]
    assert result["readiness"] == "ready"
    assert result["expected_revision"] == 3
    assert result["diff"]["entries"]
    fixed_response = T._advancement_evaluate(
        runtime, plan, {**draft, "choices": base_choices}, canonical, revision=3,
    )
    assert fixed_response["result"]["readiness"] == "ready"

    invalid = {**draft, "choices": {**base_choices, "hp_method": "fixed", "hp_roll": 7}}
    bad = T._advancement_evaluate(runtime, plan, invalid, canonical, revision=3)
    assert bad["ok"] is True
    bad_result = bad["result"]
    assert bad_result["readiness"] == "incomplete"
    assert any(
        issue["code"] == "draft_invalid"
        and "hp_roll is only valid when hp_method is rolled" in issue["message"]
        for issue in bad_result["issues"]
    )
    assert bad_result["diff"]["entries"] == []
