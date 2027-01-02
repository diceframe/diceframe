"""C09: built-in D&D 2024 growth content acceptance by category (V08, V09).

Exercises real ``WebAPI`` + ``PluginHost`` + ``Dnd2024Runtime`` with two
explicit games on the same host (never mutating SRD on-disk files):
- **Room A**: explicitly selects ``pack-c09-growth`` (subclass, class_feature,
  origin feat, general feat);
- **Room B**: explicitly selects only unrelated ``pack-c09-other``.

Covers:
1. ``subclass``: positive (level 2 -> 3 matching fighter chooses
   ``c09_tideblade``), negative (wrong parent class / level too low / unknown
   class_ref rejected), and Room B isolation (hidden & direct submit rejected);
2. ``class_feature`` vs ``declared_only`` (``class_extension`` / ``feature``):
   verifies consumed ``class_feature`` attaches at minimum_level (3) and stays
   absent in Room B and below level 3; verifies ``class_extension`` and
   ``feature`` remain ``declared_only`` (no schema, no validator, cannot be
   falsely auto-settled via catalog loading);
3. ``feat``: positive (origin feat visible & selectable in Room A builder;
   level 3 -> 4 general feat path selectable if offered / feat definitions
   present in Room A bundle), negative (invalid/unknown feat_ref rejected),
   and Room B isolation (hidden & direct submit rejected).
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import pytest

import src.rulesets.dnd2024  # noqa: F401 - register kind contracts
from src.content_modules.kind_contracts import kind_contract
from src.engine.game_instance import GameInstance
from src.engine.modules import module_selection as sel_mod
from src.rulesets.dnd2024.content.catalog import CatalogLoadError, load_catalog_dir
from src.rulesets.dnd2024.features.feat_models import load_feat_definitions
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
from src.rulesets.dnd2024.progression.catalog import Dnd2024ProgressionCatalog, ProgressionCatalogError
from src.webui.services import content_pack_lock as lock_svc
from tests.test_module_install_hardening import _make_api, _zip_payload

RT = "core:dnd2024"
PACK_A = "pack-c09-growth"
PACK_B = "pack-c09-other"
FIGHTER_REF = {"source": "core:srd", "kind": "class", "id": "fighter"}
ROGUE_REF = {"source": "core:srd", "kind": "class", "id": "rogue"}


def _pack(pid: str, records: list[dict[str, Any]], *, filename: str = "growth.json") -> dict[str, bytes]:
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": pid,
        "name": pid,
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT, "minimum_version": 1}]},
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object",
            "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        f"packs/dnd2024/{filename}": json.dumps(records, ensure_ascii=False).encode("utf-8"),
    }


async def _install_enabled(api: Any, files: dict[str, bytes], pid: str) -> None:
    pv = api.preview_module_import(_zip_payload(files, pid))
    assert pv["blockers"] == [], pv["blockers"]
    await api.import_module(_zip_payload(files, pid))
    res = await api.update_plugin_config(pid, {"enabled": True})
    assert res.get("ok") is True, res


def _explicit_game(host: Any, room_id: str, selected: tuple[str, ...]) -> GameInstance:
    inst = GameInstance(game_key=("web", room_id, "bot"))
    inst.run_id = f"run-{room_id}"
    inst.gm_uid = "gm"
    inst.language = "en"
    inst.modules["ruleset_runtime"]["binding"] = {
        "id": RT, "version": 1, "content_version": "1", "state_schema_version": 1,
    }
    packages = {
        pid: {
            "version": str(host.plugins[pid].manifest["version"]),
            "digest": lock_svc.package_semantic_digest(host.plugins[pid]),
        }
        for pid in sorted(selected)
    }
    pair = sel_mod.build_explicit_slots(
        runtime_id=RT,
        requested=list(selected),
        closure=[{"id": pid, "reason": "requested"} for pid in sorted(selected)],
        packages=packages,
    )
    sel_mod.install_explicit_slots(inst, deepcopy(pair))
    return inst


def _growth_pack_records() -> list[dict[str, Any]]:
    return [
        {
            "kind": "subclass",
            "subclass_id": "c09_tideblade",
            "class_ref": FIGHTER_REF,
            "name": "Tideblade",
            "description": "Synthetic C09 fighter subclass.",
            "feature_ids_by_level": {"3": ["c09_tide_strike"], "6": ["c09_tide_ward"]},
        },
        {
            "kind": "class_feature",
            "prototype_id": "c09_tb_strike_proto",
            "local_id": "c09_tide_strike",
            "class_ref": FIGHTER_REF,
            "name": "Tide Strike",
            "minimum_level": 3,
            "summary": "Synthetic C09 level 3 subclass feature.",
            "parameters": {"initiative_advantage": True},
        },
        {
            "kind": "class_feature",
            "prototype_id": "c09_tb_ward_proto",
            "local_id": "c09_tide_ward",
            "class_ref": FIGHTER_REF,
            "name": "Tide Ward",
            "minimum_level": 6,
            "summary": "Synthetic C09 level 6 subclass feature.",
        },
        {
            "kind": "feat",
            "id": "c09_origin_tide",
            "name": "Tideborne Resolve",
            "category": "origin",
            "summary": "Synthetic C09 origin feat.",
            "ability_increase": {"allowed": ["str"], "points": 1, "maximum": 20},
        },
        {
            "kind": "feat",
            "id": "c09_general_surge",
            "name": "Surging Tide",
            "category": "general",
            "summary": "Synthetic C09 general feat.",
            "ability_increase": {"allowed": ["str"], "points": 1, "maximum": 20},
        },
        {
            "kind": "background",
            "id": "c09_harbor_watch",
            "name": "Harbor Watch",
            "ability_refs": ["ability:str", "ability:con", "ability:wis"],
            "skill_refs": ["skill:athletics", "skill:perception"],
            "feat_ref": "feat:c09_origin_tide",
            "equipment_package_refs": ["equipment_package:acolyte_a"],
        },
    ]


@pytest.fixture()
def api_env(tmp_path: Path):
    api, host, store = _make_api(tmp_path / "data")
    try:
        yield api, host, tmp_path
    finally:
        store.close()


def _make_fighter_card(dnd_rt: Any, target_level: int) -> dict[str, Any]:
    pure = dnd_rt.load_bundle("en")
    engine0 = Dnd2024AdvancementEngine(pure)
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian")
    card = dnd_rt.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "C09 Tester"},
    )["ruleset_character"]
    while int(card["build"]["level"]) < target_level:
        card = engine0.apply_next_level(card, {})
    return card


def _make_rogue_card(dnd_rt: Any, target_level: int) -> dict[str, Any]:
    pure = dnd_rt.load_bundle("en")
    engine0 = Dnd2024AdvancementEngine(pure)
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if "rogue" in json.dumps(item).lower())
    card = dnd_rt.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "C09 Rogue"},
    )["ruleset_character"]
    while int(card["build"]["level"]) < target_level:
        card = engine0.apply_next_level(card, {})
    return card


@pytest.mark.asyncio
async def test_c09_subclass_and_class_feature_positive_negative_and_control_room(api_env) -> None:
    """Subclass & class_feature work in Room A, reject invalid level/class/ref, stay absent in Room B."""
    api, host, _tmp = api_env
    await _install_enabled(api, _pack(PACK_A, _growth_pack_records()), PACK_A)
    await _install_enabled(api, _pack(PACK_B, [{
        "kind": "feat", "id": "c09_other_feat", "name": "Other Feat", "category": "origin",
        "summary": "Unrelated room B pack.",
    }]), PACK_B)

    room_a = _explicit_game(host, "room-a", (PACK_A,))
    room_b = _explicit_game(host, "room-b", (PACK_B,))
    dnd_rt = api._ruleset_registry.get(RT)

    # Pure SRD bundle stays untouched.
    pure = dnd_rt.load_bundle("en")
    assert pure.get("feat", "c09_origin_tide") is None
    assert "c09_tideblade" not in [
        r["id"] for r in Dnd2024ProgressionCatalog.from_bundle(pure).subclasses_for_class("class:fighter")
    ]

    # Positive (Room A, Fighter level 2 -> 3): subclass offered & applied, level-3 feature attached, level-6 NOT yet.
    fighter_l2 = _make_fighter_card(dnd_rt, 2)
    pv_a = dnd_rt.preview_advancement(None, fighter_l2, {}, instance=room_a)
    sub_req_a = next(row for row in pv_a["requirements"] if row["id"] == "subclass_ref")
    assert [opt["value"] for opt in sub_req_a["options"]] == ["subclass:champion", "subclass:c09_tideblade"]
    assert dnd_rt.preview_advancement(None, fighter_l2, {"subclass_ref": "subclass:c09_tideblade"}, instance=room_a)["ok"] is True

    advanced = dnd_rt.apply_advancement(None, fighter_l2, {"subclass_ref": "subclass:c09_tideblade"}, instance=room_a)
    char_a = advanced.get("ruleset_character", advanced)
    assert char_a["features"]["subclass_ref"] == "subclass:c09_tideblade"
    cb_a = dnd_rt._content_bundle("en", instance=room_a)
    resolver_a = Dnd2024ClassFeatureResolver(cb_a)
    assert resolver_a.has_feature(char_a, "c09_tide_strike", owner="subclass:c09_tideblade")
    assert not resolver_a.has_feature(char_a, "c09_tide_ward", owner="subclass:c09_tideblade")

    # Negative 1: fighter level 1 -> 2 cannot pick subclass yet (explicitly rejected).
    fighter_l1 = _make_fighter_card(dnd_rt, 1)
    pv_l1 = dnd_rt.preview_advancement(None, fighter_l1, {"subclass_ref": "subclass:c09_tideblade"}, instance=room_a)
    assert not any(row["id"] == "subclass_ref" for row in pv_l1["requirements"])
    assert pv_l1["ok"] is False
    with pytest.raises((ProgressionCatalogError, ValueError)):
        dnd_rt.apply_advancement(None, fighter_l1, {"subclass_ref": "subclass:c09_tideblade"}, instance=room_a)

    # Negative 2: wrong parent class (Rogue level 2 -> 3) cannot pick Fighter subclass.
    rogue_l2 = _make_rogue_card(dnd_rt, 2)
    pv_rogue = dnd_rt.preview_advancement(None, rogue_l2, {"subclass_ref": "subclass:c09_tideblade"}, instance=room_a)
    assert pv_rogue["ok"] is False
    rogue_sub_req = next(row for row in pv_rogue["requirements"] if row["id"] == "subclass_ref")
    assert "subclass:c09_tideblade" not in [opt["value"] for opt in rogue_sub_req["options"]]

    # Control Room B: subclass is completely absent and direct submission is rejected.
    pv_b = dnd_rt.preview_advancement(None, fighter_l2, {"subclass_ref": "subclass:c09_tideblade"}, instance=room_b)
    assert pv_b["ok"] is False
    sub_req_b = next(row for row in pv_b["requirements"] if row["id"] == "subclass_ref")
    assert [opt["value"] for opt in sub_req_b["options"]] == ["subclass:champion"]
    with pytest.raises(ValueError):
        dnd_rt.apply_advancement(None, fighter_l2, {"subclass_ref": "subclass:c09_tideblade"}, instance=room_b)

    cb_b = dnd_rt._content_bundle("en", instance=room_b)
    assert not any(
        r["id"] == "c09_tideblade"
        for r in Dnd2024ProgressionCatalog.from_bundle(cb_b).subclasses_for_class("class:fighter")
    )


def test_c09_declared_only_class_extension_and_feature_cannot_auto_settle(tmp_path: Path) -> None:
    """class_extension and feature remain declared_only placeholders and fail catalog loading."""
    for kind in ("class_extension", "feature"):
        contract = kind_contract(kind, owner_runtime=RT)
        assert contract.support_level == "declared_only"
        assert contract.validator is None
        pkg_dir = tmp_path / kind
        pkg_dir.mkdir(parents=True, exist_ok=True)
        (pkg_dir / "entry.json").write_text(
            json.dumps({"kind": kind, "id": f"c09_{kind}_probe", "name": "Probe"}),
            encoding="utf-8",
        )
        with pytest.raises(CatalogLoadError) as exc_info:
            load_catalog_dir(pkg_dir, source_label="module:c09-declared-only")
        assert exc_info.value.code == "catalog_entry_kind_invalid"


@pytest.mark.asyncio
async def test_c09_feat_positive_negative_and_control_room(api_env) -> None:
    """Origin and general feats work in Room A, reject invalid refs, and stay absent in Room B."""
    api, host, _tmp = api_env
    await _install_enabled(api, _pack(PACK_A, _growth_pack_records()), PACK_A)
    await _install_enabled(api, _pack(PACK_B, [{
        "kind": "feat", "id": "c09_other_feat", "name": "Other Feat", "category": "origin",
        "summary": "Unrelated room B pack.",
    }]), PACK_B)

    room_a = _explicit_game(host, "room-fa", (PACK_A,))
    room_b = _explicit_game(host, "room-fb", (PACK_B,))
    dnd_rt = api._ruleset_registry.get(RT)

    # Positive (Room A): origin feat & background visible in builder_choices, feat definitions loaded.
    choices_a = dnd_rt.builder_choices(None, {"locale": "en"}, instance=room_a)
    assert "c09_origin_tide" in json.dumps(choices_a["origin_feats"])
    assert "c09_harbor_watch" in json.dumps(choices_a["backgrounds"])
    cb_a = dnd_rt._content_bundle("en", instance=room_a)
    feats_a = load_feat_definitions(cb_a)
    assert "c09_origin_tide" in feats_a
    assert "c09_general_surge" in feats_a

    # Positive (Room A): valid draft referencing c09_harbor_watch passes validation & gains c09_origin_tide.
    preset = next(item for item in choices_a["quick_presets"] if item["id"] == "stalwart_guardian")
    good_draft = deepcopy(preset["draft"])
    good_draft["name"] = "Tide Hero"
    good_draft["background_ref"] = "background:c09_harbor_watch"
    good_draft["ability_increases"] = {"str": 2, "con": 1}
    good_draft["background_equipment_package_ref"] = "equipment_package:acolyte_a"
    good_draft["class_skill_refs"] = ["skill:acrobatics", "skill:history"]
    good_draft["species_skill_refs"] = ["skill:stealth"]
    good_val = dnd_rt.validate_character(None, {**good_draft, "locale": "en"}, instance=room_a)
    assert good_val == [], good_val
    fin_a = dnd_rt.finalize_character(None, {**good_draft, "locale": "en"}, instance=room_a)
    rc_a = fin_a["ruleset_character"]
    assert rc_a["identity"]["background_ref"] == "background:c09_harbor_watch"
    assert "feat:c09_origin_tide" in (rc_a.get("features", {}).get("feat_refs") or [])

    # Negative (Room A): forging an undeclared feat ref in species_feat_refs is rejected.
    bad_draft = deepcopy(good_draft)
    bad_draft["species_feat_refs"] = ["feat:does_not_exist"]
    bad_val = dnd_rt.validate_character(None, {**bad_draft, "locale": "en"}, instance=room_a)
    assert isinstance(bad_val, list) and len(bad_val) > 0

    # Control Room B: PACK_A feats & background are completely hidden and rejected on direct submit.
    choices_b = dnd_rt.builder_choices(None, {"locale": "en"}, instance=room_b)
    assert "c09_origin_tide" not in json.dumps(choices_b["origin_feats"])
    assert "c09_harbor_watch" not in json.dumps(choices_b["backgrounds"])
    assert "c09_other_feat" in json.dumps(choices_b["origin_feats"])
    cb_b = dnd_rt._content_bundle("en", instance=room_b)
    feats_b = load_feat_definitions(cb_b)
    assert "c09_origin_tide" not in feats_b
    assert "c09_general_surge" not in feats_b

    cross_draft = deepcopy(good_draft)
    cross_val = dnd_rt.validate_character(None, {**cross_draft, "locale": "en"}, instance=room_b)
    assert isinstance(cross_val, list) and len(cross_val) > 0
