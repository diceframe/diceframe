"""Matrix contract guardrails for D&D 2024 builder entity switches & fighting style catalog.

Mirrors the exact reset patches in
``frontend-v3/src/features/rulesets/dnd2024/builder/builderTypes.ts``
(``classSwitchPatch``, ``speciesSwitchPatch``, ``backgroundSwitchPatch``,
``presetDraftPatch``) and validates every built-in preset switched across every
class, species, background, and preset against the real ``Dnd2024Runtime``
validator and derivation pipeline.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

from src.rulesets.dnd2024.character.builder import Dnd2024CharacterBuilder
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

REPO_ROOT = Path(__file__).resolve().parents[2]
BUILDER_TYPES_TS = (
    REPO_ROOT
    / "frontend-v3"
    / "src"
    / "features"
    / "rulesets"
    / "dnd2024"
    / "builder"
    / "builderTypes.ts"
)
PRESETS_DIR = (
    REPO_ROOT
    / "templates"
    / "rulesets"
    / "dnd2024_srd"
    / "presets"
    / "characters"
)

# Error substrings that indicate unfixable stale residue left behind from a
# previous class, species, background, or preset.
FORBIDDEN_RESIDUAL_ERROR_SUBSTRINGS = (
    "class_feature_feat_choices is not available",
    "fighting style feat choice is not an available fighting style",
    "unknown choice",
    "contains a feat that the character does not have",
    "is not allowed by the selected species",
    "is not a declared option",
    "choices are not available",
    "references a slot this character does not have",
    "is not allowed by the class",
    "contains an option that is not allowed",
    "already owned via",
    "is not a skill proficiency of this character",
)


def _apply_patch(draft: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Mirror frontend ``wb.patchDraft`` semantics: ``None`` deletes the key."""

    updated = deepcopy(draft)
    for key, value in patch.items():
        if value is None:
            updated.pop(key, None)
        else:
            updated[key] = deepcopy(value)
    return updated


def _class_switch_patch(ref_id: str) -> dict[str, Any]:
    return {
        "class_ref": ref_id,
        "class_skill_refs": [],
        "class_tool_refs": [],
        "equipment_package_ref": "",
        "class_spell_choices": {},
        "class_feature_feat_choices": None,
        "feature_choices": None,
        "known_form_refs": None,
        "feat_choice_answers": {},
    }


def _species_switch_patch(ref_id: str) -> dict[str, Any]:
    return {
        "species_ref": ref_id,
        "species_size": None,
        "species_choice_answers": {},
        "species_skill_refs": [],
        "species_feat_refs": [],
        "feat_choice_answers": {},
        "feature_choices": None,
    }


def _background_switch_patch(ref_id: str) -> dict[str, Any]:
    return {
        "background_ref": ref_id,
        "background_ability_bonuses": {},
        "class_skill_refs": [],
        "class_tool_refs": [],
        "species_skill_refs": [],
        "species_feat_refs": [],
        "background_equipment_package_ref": "",
        "background_feat_ref": None,
        "feat_choice_answers": {},
        "feature_choices": None,
    }


def _preset_draft_patch(
    current: dict[str, Any],
    preset_draft: dict[str, Any],
    preset_name: str,
    locale: str = "en",
) -> dict[str, Any]:
    current_name = str(current.get("name") or "").strip()
    return {
        "class_feature_feat_choices": None,
        "class_spell_choices": {},
        "class_skill_refs": [],
        "class_tool_refs": [],
        "feature_choices": None,
        "known_form_refs": None,
        "species_choice_answers": {},
        "species_skill_refs": [],
        "species_feat_refs": [],
        "species_size": None,
        "background_feat_ref": None,
        "background_ability_bonuses": {},
        "feat_choice_answers": {},
        "equipment_package_ref": "",
        "background_equipment_package_ref": "",
        "language_refs": ["language:common"],
        **deepcopy(preset_draft),
        "locale": locale,
        "name": current_name or str(preset_draft.get("name") or preset_name),
    }


def _assert_no_residual_errors(errors: list[str], context: str) -> None:
    offenders = [
        err
        for err in errors
        if any(token in err.lower() for token in FORBIDDEN_RESIDUAL_ERROR_SUBSTRINGS)
    ]
    assert not offenders, f"{context} produced residual errors: {offenders} (all={errors})"


def _autofill_required_choices(
    runtime: Dnd2024Runtime, draft: dict[str, Any],
) -> dict[str, Any]:
    """Fill newly required choices strictly from authoritative ``builder_choices``."""

    filled = deepcopy(draft)
    choices = runtime.builder_choices(None, filled)

    # Background ability bonuses (+2/+1 on top two allowed abilities)
    bonuses = filled.get("background_ability_bonuses") or {}
    if sum(int(v or 0) for v in bonuses.values()) != 3:
        base = filled.get("base_abilities") or {}
        allowed = [
            ref.split(":", 1)[-1].lower()
            for ref in (choices.get("background_bonus_ability_refs") or [])
        ]
        allowed.sort(key=lambda key: int(base.get(key, 0) or 0), reverse=True)
        filled["background_ability_bonuses"] = {allowed[0]: 2, allowed[1]: 1}

    # Species feat (must avoid duplicating background's default origin feat)
    species_feat_count = int(choices.get("species_feat_count") or 0)
    if species_feat_count > 0 and not filled.get("species_feat_refs"):
        bg_feat = str(
            filled.get("background_feat_ref")
            or choices.get("default_background_feat_ref")
            or ""
        )
        candidates = [
            opt["ref"]
            for opt in (choices.get("species_feats") or [])
            if opt["ref"] != bg_feat
        ]
        filled["species_feat_refs"] = candidates[:species_feat_count]
        choices = runtime.builder_choices(None, filled)

    # Species size and species choices
    sizes = choices.get("species_sizes") or []
    if sizes and not filled.get("species_size"):
        filled["species_size"] = sizes[0]
    sp_answers = dict(filled.get("species_choice_answers") or {})
    for spec in choices.get("species_choices") or []:
        if not sp_answers.get(spec["id"]):
            opts = spec.get("option_ids") or spec.get("option_refs") or []
            if opts:
                sp_answers[spec["id"]] = opts[0]
    filled["species_choice_answers"] = sp_answers

    # Skills & tools (avoid class/species overlap)
    sp_skill_count = int(choices.get("species_skill_count") or 0)
    sp_skills = list(filled.get("species_skill_refs") or [])
    if sp_skill_count > 0 and len(sp_skills) != sp_skill_count:
        sp_skills = [opt["ref"] for opt in (choices.get("species_skills") or [])[:sp_skill_count]]
        filled["species_skill_refs"] = sp_skills
    cls_skill_count = int(choices.get("class_skill_count") or 0)
    if cls_skill_count > 0 and len(filled.get("class_skill_refs") or []) != cls_skill_count:
        cls_skills = [
            opt["ref"]
            for opt in (choices.get("class_skills") or [])
            if opt["ref"] not in sp_skills
        ][:cls_skill_count]
        filled["class_skill_refs"] = cls_skills
    tool_count = int(choices.get("class_tool_count") or 0)
    if tool_count > 0 and len(filled.get("class_tool_refs") or []) != tool_count:
        filled["class_tool_refs"] = [
            opt["ref"] for opt in (choices.get("class_tools") or [])[:tool_count]
        ]

    # Equipment packages
    if not filled.get("equipment_package_ref") and choices.get("equipment_packages"):
        filled["equipment_package_ref"] = choices["equipment_packages"][0]["ref"]
    if (
        not filled.get("background_equipment_package_ref")
        and choices.get("background_equipment_packages")
    ):
        filled["background_equipment_package_ref"] = choices["background_equipment_packages"][0]["ref"]

    # Languages
    if len(filled.get("language_refs") or []) != 3 and choices.get("languages"):
        refs = [opt["ref"] for opt in choices["languages"]]
        ordered = (["language:common"] if "language:common" in refs else []) + [
            r for r in refs if r != "language:common"
        ]
        filled["language_refs"] = ordered[:3]

    # Spells (from recommended_class_spells)
    class_spells = choices.get("class_spells") or {}
    rec_spells = choices.get("recommended_class_spells") or {}
    if class_spells and rec_spells:
        spell_patch: dict[str, Any] = {}
        if isinstance(rec_spells.get("cantrip_ids"), list):
            spell_patch["cantrip_refs"] = [
                sid if str(sid).startswith("spell:") else f"spell:{sid}"
                for sid in rec_spells["cantrip_ids"]
            ]
        if isinstance(rec_spells.get("spellbook_ids"), list):
            spell_patch["spellbook_refs"] = [
                sid if str(sid).startswith("spell:") else f"spell:{sid}"
                for sid in rec_spells["spellbook_ids"]
            ]
        if isinstance(rec_spells.get("prepared_spell_ids"), list):
            spell_patch["prepared_spell_refs"] = [
                sid if str(sid).startswith("spell:") else f"spell:{sid}"
                for sid in rec_spells["prepared_spell_ids"]
            ]
        if spell_patch:
            filled["class_spell_choices"] = spell_patch

    # Re-fetch choices after skills/tools/spells so feat & invocation pools reflect occupancy
    choices = runtime.builder_choices(None, filled)

    feat_answers = dict(filled.get("feat_choice_answers") or {})
    for entry in choices.get("feat_choices") or []:
        bag = dict(feat_answers.get(entry["feat_ref"]) or {})
        for spec in entry.get("specs") or []:
            need = int(spec.get("count") or 0)
            if len(bag.get(spec["id"]) or []) != need:
                bag[spec["id"]] = [
                    opt["value"]
                    for opt in (spec.get("options") or [])
                    if opt.get("available") is not False
                ][:need]
        feat_answers[entry["feat_ref"]] = bag
    filled["feat_choice_answers"] = feat_answers

    # Feature choice slots: invocations, class branches (Divine Order), expertise
    # and language slots share one record list. Mirror mergeRecommendedFeatureChoices:
    # keep still-valid stored records, fill missing slots from available options.
    existing_records = [
        record for record in (filled.get("feature_choices") or [])
        if isinstance(record, dict) and isinstance(record.get("selected_refs"), list)
    ]
    by_slot = {
        (str(r.get("owner")), str(r.get("feature_id")), str(r.get("choice_id"))): r
        for r in existing_records
    }
    used_refs = {str(ref) for ref in (filled.get("language_refs") or [])}
    merged_records: list[dict[str, Any]] = []
    slot_groups = (
        list(choices.get("invocation_choices") or []),
        list(choices.get("feature_option_choices") or []),
        list(choices.get("skill_choices") or []),
        list(choices.get("language_choices") or []),
    )
    for slots in slot_groups:
        for slot in slots:
            key = (slot["owner"], slot["feature_id"], slot["choice_id"])
            option_values = {opt["value"] for opt in (slot.get("options") or [])}
            count = int(slot.get("count") or 0)
            prior = by_slot.get(key)
            selected: list[Any] = []
            if prior is not None and len(prior["selected_refs"]) == count:
                refs = [
                    item if isinstance(item, str) else str(item.get("ref"))
                    for item in prior["selected_refs"]
                ]
                if all(ref in option_values for ref in refs):
                    selected = deepcopy(prior["selected_refs"])
            if not selected:
                picks: list[Any] = []
                for opt in slot.get("options") or []:
                    if opt.get("available") is False or opt["value"] in used_refs:
                        continue
                    bind_opts = opt.get("bind_options") or []
                    if bind_opts:
                        avail_bind = next(
                            (b["value"] for b in bind_opts if b.get("available") is not False),
                            None,
                        )
                        if not avail_bind:
                            continue
                        picks.append({"ref": opt["value"], "object_ref": avail_bind})
                    else:
                        picks.append(opt["value"])
                    if len(picks) >= count:
                        break
                if len(picks) == count:
                    selected = picks
            for item in selected:
                used_refs.add(item if isinstance(item, str) else str(item.get("ref")))
            if selected:
                merged_records.append({
                    "owner": key[0],
                    "feature_id": key[1],
                    "choice_id": key[2],
                    "selected_refs": selected,
                })
    merged_records.sort(key=lambda r: (
        r["owner"], r["feature_id"], r["choice_id"],
    ), reverse=False)
    if merged_records:
        filled["feature_choices"] = merged_records
    else:
        filled.pop("feature_choices", None)

    # Selecting Thaumaturge / Magician raises the required cantrip count while
    # the class recommendation stays at the base count; top up like the builder.
    if merged_records:
        refreshed = runtime.builder_choices(None, filled)
        spell_options = refreshed.get("class_spells") or {}
        requirements = spell_options.get("requirements") or {}
        need = int(requirements.get("cantrip_count") or 0)
        spell_patch = dict(filled.get("class_spell_choices") or {})
        cantrips = [str(ref) for ref in (spell_patch.get("cantrip_refs") or [])]
        for opt in spell_options.get("cantrips") or []:
            if len(cantrips) >= need:
                break
            if opt["ref"] not in cantrips:
                cantrips.append(opt["ref"])
        if need:
            spell_patch["cantrip_refs"] = cantrips
            filled["class_spell_choices"] = spell_patch

    return filled


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def disk_presets() -> list[dict[str, Any]]:
    files = sorted(PRESETS_DIR.glob("*.json"))
    assert len(files) >= 6, f"expected built-in presets in {PRESETS_DIR}"
    return [json.loads(path.read_text(encoding="utf-8")) for path in files]


def test_every_preset_switched_across_all_classes_has_no_residual_errors(
    runtime: Dnd2024Runtime, disk_presets: list[dict[str, Any]],
) -> None:
    bundle = runtime.load_bundle("en")
    builder = Dnd2024CharacterBuilder(bundle)
    class_refs = [f"class:{item['id']}" for item in bundle.list("class")]
    assert len(class_refs) == 12

    for preset in disk_presets:
        base = {**deepcopy(preset["draft"]), "locale": "en", "name": "Matrix Hero"}
        assert runtime.validate_character(None, base) == [], preset["id"]
        for class_ref in class_refs:
            switched = _apply_patch(base, _class_switch_patch(class_ref))
            immediate_errors = builder.validate(switched)
            _assert_no_residual_errors(
                immediate_errors, f"{preset['id']} -> {class_ref}",
            )
            completed = _autofill_required_choices(runtime, switched)
            assert runtime.validate_character(None, completed) == [], (
                f"{preset['id']} -> {class_ref} failed after autofill"
            )
            derived = runtime.derive_character(None, completed)
            assert derived["sources"]["class_ref"] == class_ref


def test_every_preset_switched_across_all_species_has_no_residual_errors(
    runtime: Dnd2024Runtime, disk_presets: list[dict[str, Any]],
) -> None:
    bundle = runtime.load_bundle("en")
    builder = Dnd2024CharacterBuilder(bundle)
    species_refs = [f"species:{item['id']}" for item in bundle.list("species")]
    assert len(species_refs) >= 9

    for preset in disk_presets:
        base = {**deepcopy(preset["draft"]), "locale": "en", "name": "Matrix Hero"}
        for species_ref in species_refs:
            switched = _apply_patch(base, _species_switch_patch(species_ref))
            immediate_errors = builder.validate(switched)
            _assert_no_residual_errors(
                immediate_errors, f"{preset['id']} -> {species_ref}",
            )
            completed = _autofill_required_choices(runtime, switched)
            assert runtime.validate_character(None, completed) == [], (
                f"{preset['id']} -> {species_ref} failed after autofill"
            )
            derived = runtime.derive_character(None, completed)
            assert derived["sources"]["species_ref"] == species_ref


def test_every_preset_switched_across_all_backgrounds_has_no_residual_errors(
    runtime: Dnd2024Runtime, disk_presets: list[dict[str, Any]],
) -> None:
    bundle = runtime.load_bundle("en")
    builder = Dnd2024CharacterBuilder(bundle)
    background_refs = [f"background:{item['id']}" for item in bundle.list("background")]
    assert len(background_refs) >= 4

    for preset in disk_presets:
        base = {**deepcopy(preset["draft"]), "locale": "en", "name": "Matrix Hero"}
        for background_ref in background_refs:
            switched = _apply_patch(base, _background_switch_patch(background_ref))
            immediate_errors = builder.validate(switched)
            _assert_no_residual_errors(
                immediate_errors, f"{preset['id']} -> {background_ref}",
            )
            completed = _autofill_required_choices(runtime, switched)
            assert runtime.validate_character(None, completed) == [], (
                f"{preset['id']} -> {background_ref} failed after autofill"
            )
            derived = runtime.derive_character(None, completed)
            assert derived["sources"]["background_ref"] == background_ref


def test_every_preset_to_preset_switch_produces_zero_errors(
    runtime: Dnd2024Runtime, disk_presets: list[dict[str, Any]],
) -> None:
    for source in disk_presets:
        current = {
            **deepcopy(source["draft"]),
            "locale": "en",
            "name": "Matrix Hero",
            # Inject extra class-scoped fields that a real user might have set
            "feature_choices": [{
                "owner": "class:warlock",
                "feature_id": "eldritch_invocations",
                "choice_id": "invocation",
                "selected_refs": ["feature:pact_of_the_blade"],
            }],
            "known_form_refs": ["monster:wolf"],
        }
        for target in disk_presets:
            patched = _apply_patch(
                current,
                _preset_draft_patch(current, target["draft"], target["id"], "en"),
            )
            errors = runtime.validate_character(None, patched)
            assert errors == [], f"{source['id']} -> {target['id']}: {errors}"


def test_builder_choices_projects_fighting_styles_only_for_level_1_classes(
    runtime: Dnd2024Runtime,
) -> None:
    bundle_en = runtime.load_bundle("en")
    all_classes = [f"class:{item['id']}" for item in bundle_en.list("class")]

    fighter_en = runtime.builder_choices(None, {"locale": "en", "class_ref": "class:fighter"})
    fighter_zh = runtime.builder_choices(None, {"locale": "zh-CN", "class_ref": "class:fighter"})
    expected_refs = {
        "feat:archery",
        "feat:defense",
        "feat:great_weapon_fighting",
        "feat:two_weapon_fighting",
    }
    assert {opt["ref"] for opt in fighter_en["fighting_styles"]} == expected_refs
    assert {opt["ref"] for opt in fighter_zh["fighting_styles"]} == expected_refs
    assert all(opt.get("available") is True for opt in fighter_en["fighting_styles"])
    # Localized names must come from the ruleset bundle, not raw English ids
    zh_names = {opt["ref"]: opt["name"] for opt in fighter_zh["fighting_styles"]}
    assert zh_names["feat:defense"] != "Defense"

    # Non-level-1 fighting style classes (including Paladin & Ranger, which get it at Lv.2)
    for class_ref in all_classes:
        if class_ref == "class:fighter":
            continue
        choices = runtime.builder_choices(None, {"locale": "en", "class_ref": class_ref})
        assert choices["fighting_styles"] == [], class_ref

    # Empty draft (no class chosen yet) must also return []
    empty_choices = runtime.builder_choices(None, {"locale": "en"})
    assert empty_choices["fighting_styles"] == []


def test_skilled_feat_tool_overlap_cleared_on_class_switch(
    runtime: Dnd2024Runtime,
) -> None:
    """Switching into Rogue/Druid with Skilled picking thieves_tools/herbalism_kit must not deadlock."""

    bundle = runtime.load_bundle("en")
    builder = Dnd2024CharacterBuilder(bundle)
    skilled_picks = ["tool:thieves_tools", "tool:herbalism_kit", "skill:arcana"]

    human_species_skilled = _autofill_required_choices(
        runtime,
        {
            "locale": "en",
            "name": "Skilled Human",
            "class_ref": "class:fighter",
            "species_ref": "species:human",
            "background_ref": "background:soldier",
            "ability_method": "standard_array",
            "base_abilities": {"str": 15, "dex": 14, "con": 13, "int": 12, "wis": 10, "cha": 8},
            "species_feat_refs": ["feat:skilled"],
            "feat_choice_answers": {"feat:skilled": {"proficiencies": list(skilled_picks)}},
        },
    )
    assert runtime.validate_character(None, human_species_skilled) == []

    background_override_skilled = _autofill_required_choices(
        runtime,
        {
            "locale": "en",
            "name": "Skilled Background Override",
            "class_ref": "class:fighter",
            "species_ref": "species:elf",
            "background_ref": "background:soldier",
            "ability_method": "standard_array",
            "base_abilities": {"str": 15, "dex": 14, "con": 13, "int": 12, "wis": 10, "cha": 8},
            "background_feat_ref": "feat:skilled",
            "feat_choice_answers": {"feat:skilled": {"proficiencies": list(skilled_picks)}},
        },
    )
    assert runtime.validate_character(None, background_override_skilled) == []

    for label, base_draft in (
        ("human+species_skilled", human_species_skilled),
        ("background_override_skilled", background_override_skilled),
    ):
        for target_class in ("class:rogue", "class:druid"):
            switched = _apply_patch(base_draft, _class_switch_patch(target_class))
            immediate_errors = builder.validate(switched)
            _assert_no_residual_errors(immediate_errors, f"{label} -> {target_class}")
            completed = _autofill_required_choices(runtime, switched)
            assert runtime.validate_character(None, completed) == [], (
                f"{label} -> {target_class} failed after autofill"
            )
            derived = runtime.derive_character(None, completed)
            assert derived["sources"]["class_ref"] == target_class


def _extract_ts_return_object_keys(source: str, func_name: str) -> set[str]:
    match = re.search(
        rf"export function {re.escape(func_name)}\b[\s\S]*?return\s*\{{([\s\S]*?)\n\s*\}}",
        source,
    )
    assert match is not None, f"could not locate return object for {func_name} in {BUILDER_TYPES_TS}"
    body = match.group(1)
    keys: set[str] = set()
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("//") or stripped.startswith("..."):
            continue
        key_match = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)\s*:", stripped)
        if key_match:
            keys.add(key_match.group(1))
    return keys


def test_switch_patch_keys_match_frontend_builder_types() -> None:
    """Prevent drift between Python matrix helpers and TypeScript switch patches."""

    ts_source = BUILDER_TYPES_TS.read_text(encoding="utf-8")
    expected_pairs = [
        ("classSwitchPatch", set(_class_switch_patch("class:fighter").keys())),
        ("speciesSwitchPatch", set(_species_switch_patch("species:human").keys())),
        ("backgroundSwitchPatch", set(_background_switch_patch("background:soldier").keys())),
        ("presetDraftPatch", set(_preset_draft_patch({}, {}, "preset", "en").keys())),
    ]
    for ts_func, py_keys in expected_pairs:
        ts_keys = _extract_ts_return_object_keys(ts_source, ts_func)
        assert ts_keys == py_keys, (
            f"{ts_func} keys drifted from Python matrix test: "
            f"ts_only={sorted(ts_keys - py_keys)}, py_only={sorted(py_keys - ts_keys)}"
        )
