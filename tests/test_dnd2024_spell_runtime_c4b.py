"""C4b: native composed spells reach builder, selection, combat and locale_loader.

Verifies the derived bundle snapshot (dataclasses.replace + _derived prefill)
serves projections.spell_catalog and spell_effects while load_bundle itself keeps
every strict SRD check (339 rows, srd-5.2.1:p source_ref, exact labels/descriptions).
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.engine.game_instance import GameInstance, GameRegistry
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024 import projections
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.rulesets.dnd2024.spells.descriptions import spell_descriptions
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from tests.test_module_install_hardening import _make_api, _zip_payload

RT = "core:dnd2024"


def _ember_bolt(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": "ember_bolt", "name": "Ember Bolt", "level": 1,
        "school": "evocation", "casting_time": "1 action", "range": "60 feet",
        "duration": "Instantaneous", "ritual": False, "concentration": False,
        "components": ["V", "S"], "class_refs": ["class:wizard", "class:sorcerer"],
        "material_consumed": False, "material_cost_specified": False,
        "material_text": "A tiny ember crystal",
        "effect": {
            "mode": "saving_throw", "save": "dex", "damage": "2d6",
            "damage_type": "fire", "range_kind": "feet", "range": 60,
        },
    }
    row.update(overrides)
    return row


def _spell_pack(pid: str = "pack-c4-spell", *, with_l5b: bool = True) -> dict[str, bytes]:
    spell = _ember_bolt()
    spell["source_ref"] = f"module:{pid}"
    contributions: list[dict[str, Any]] = []
    if with_l5b:
        from src.rulesets.dnd2024.content.contracts import build_core_spell_records
        patched = deepcopy(build_core_spell_records()["acid_splash"]["effect"])
        patched["damage"] = "3d6"
        patched["range"] = 90
        contributions.append({
            "kind": "definition_patch", "contribution_id": "acid_tune",
            "target": {"scope": "ruleset", "runtime_id": RT, "minimum_runtime_version": 1},
            "patches": [{
                "patch_id": "acid_range_dmg",
                "target_ref": {"source_kind": "core", "source_id": "srd", "kind": "spell", "id": "acid_splash"},
                "operations": [{"op": "set", "field": "effect", "value": patched}],
                "expected": {"schema_version": 1},
            }],
        })
    manifest: dict[str, Any] = {
        "schema_version": 1, "id": pid, "name": pid, "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT, "minimum_version": 1}]},
    }
    if contributions:
        manifest["declared_contributions"] = contributions
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        "packs/dnd2024/spells.json": json.dumps(
            [{"kind": "spell", **spell}], ensure_ascii=False,
        ).encode("utf-8"),
    }


async def _install_enabled(api: Any, files: dict[str, bytes], pid: str) -> None:
    pv = api.preview_module_import(_zip_payload(files, pid))
    assert pv["blockers"] == [], pv["blockers"]
    await api.import_module(_zip_payload(files, pid))
    res = await api.update_plugin_config(pid, {"enabled": True})
    assert res.get("ok") is True, res


def _inst(owning: str = "pack-c4-spell") -> SimpleNamespace:
    return SimpleNamespace(language="en", adventure_binding={"source_kind": "plugin", "source_id": owning})


@pytest.mark.asyncio
async def test_pure_load_bundle_srd_checks_never_relaxed(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        dnd_rt = api._ruleset_registry.get(RT)
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        # Pure load_bundle is untouched: still 339 strict SRD spells and descriptions.
        b = dnd_rt.load_bundle("en")
        assert len(b.get("spell_catalog", "srd_spells")["spells"]) == 339
        strict_cat = Dnd2024SpellCatalog.from_bundle(b)
        assert len(strict_cat.spells) == 339 and len(strict_cat.descriptions) == 339
        assert len(spell_descriptions(b)) == 339
        assert strict_cat.spells["acid_splash"]["range"] != 90
        assert "ember_bolt" not in strict_cat.spells
        # Standalone runtime without wired provider also returns pure base bundle.
        from src.rulesets.dnd2024.runtime import Dnd2024Runtime
        standalone = Dnd2024Runtime()
        assert len(projections.spell_catalog(standalone._content_bundle("en")).spells) == 339
    finally:
        store.close()


@pytest.mark.asyncio
async def test_composed_bundle_serves_projections_selection_and_combat_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        cb = dnd_rt._content_bundle("en")

        # projections.spell_catalog must hit the prefilled _derived entry (not strict from_bundle).
        cat = projections.spell_catalog(cb)
        assert cat is projections.spell_catalog(cb)
        assert "ember_bolt" in cat.spells
        got = cat.get("spell:ember_bolt")
        assert got is not None and got["name"] == "Ember Bolt"
        assert got["material_text"] == "A tiny ember crystal"
        assert got["description"] is None  # third-party spell without description is allowed
        assert len(cat.spells) == 340

        # Combat catalog and selection see composed spell_effects from the same snapshot.
        cc = Dnd2024CombatCatalog.from_bundle(cb, validate_items=False)
        assert cc.spell_effects["acid_splash"]["damage"] == "3d6"
        assert cc.spell_effects["acid_splash"]["range"] == 90
        assert cc.spell_effects["ember_bolt"]["damage"] == "2d6"
        sel = Dnd2024SpellSelection(cb)
        assert sel.automation_status("spell:ember_bolt") == "automated"
        assert sel.automation_status("spell:acid_splash") == "automated"
        opts = sel.options("class:wizard", 1)
        ids = [s["id"] for s in opts["leveled_spells"]]
        assert "ember_bolt" in ids

        # Real runtime entry: builder_choices exposes the third-party spell on wizard list.
        choices = dnd_rt.builder_choices(None, {"locale": "en", "class_ref": "class:wizard"})
        wizard_spells = [s["id"] for s in choices["class_spells"]["leveled_spells"]]
        assert "ember_bolt" in wizard_spells

        # Real runtime combat engine via _combat_engine: spells, catalog and locale_loader.
        monkeypatch.setattr(dnd_rt, "load_adventure", lambda *a, **k: None)
        engine = dnd_rt._combat_engine(_inst(), access=None, locale="en")
        assert engine.spells.spells.get("ember_bolt") is not None
        assert engine.catalog.spell_effects["acid_splash"]["damage"] == "3d6"
        zh_loaded = engine.locale_loader("zh-CN")
        assert "ember_bolt" in projections.spell_catalog(zh_loaded).spells
        assert zh_loaded.get("combat_catalog", "srd_combat_core")["spell_effects"]["acid_splash"]["damage"] == "3d6"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_pure_ruleset_catalog_spell_without_l5b_fields_enters_view(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack("pack-plain-spell", with_l5b=False), "pack-plain-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert "ember_bolt" in cat.spells and len(cat.spells) == 340
    finally:
        store.close()


@pytest.mark.asyncio
async def test_disable_restores_pure_srd_view(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        assert "ember_bolt" in projections.spell_catalog(dnd_rt._content_bundle("en")).spells
        await api.update_plugin_config("pack-c4-spell", {"enabled": False})
        disabled_cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert "ember_bolt" not in disabled_cat.spells and len(disabled_cat.spells) == 339
    finally:
        store.close()


@pytest.mark.asyncio
async def test_tampered_spell_pack_falls_back_to_pure_srd_with_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.rulesets.dnd2024.spells import composed_bundle as cb_mod

    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        assert "ember_bolt" in projections.spell_catalog(dnd_rt._content_bundle("en")).spells

        # Direct second-tier gate: derived bundle build/validation raises -> warning + pure SRD.
        real_build = cb_mod.build_composed_spell_bundle

        def _boom(*a: Any, **k: Any) -> Any:
            raise ValueError("synthetic derived bundle cross-check failure")

        monkeypatch.setattr(cb_mod, "build_composed_spell_bundle", _boom)
        with caplog.at_level(logging.WARNING):
            cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert len(cat.spells) == 339 and "ember_bolt" not in cat.spells
        assert any("composed spell bundle" in r.getMessage() for r in caplog.records)
        monkeypatch.setattr(cb_mod, "build_composed_spell_bundle", real_build)

        # Disk tamper: strict composition or derived bundle validation rejects and falls back.
        target = Path(host.plugins["pack-c4-spell"].directory) / "packs/dnd2024/spells.json"
        payload = json.loads(target.read_text(encoding="utf-8"))
        payload[0]["unknown_bad_field"] = True
        target.write_text(json.dumps(payload), encoding="utf-8")
        with caplog.at_level(logging.WARNING):
            cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert len(cat.spells) == 339 and "ember_bolt" not in cat.spells
    finally:
        store.close()


@pytest.mark.asyncio
async def test_zh_cn_locale_loader_and_reconcile_use_composed_view(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.rulesets.dnd2024.character.reconciliation import Dnd2024CharacterStateReconciler

    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        dnd_rt = api._ruleset_registry.get(RT)
        monkeypatch.setattr(dnd_rt, "load_adventure", lambda *a, **k: None)
        inst = _inst()
        inst.language = "zh-CN"

        # 1) Combat engine locale_loader("zh-CN") sees composed labels + patched spell_effects.
        engine = dnd_rt._combat_engine(inst, access=None, locale="zh-CN")
        zh_bundle = engine.locale_loader("zh-CN")
        zh_cat = projections.spell_catalog(zh_bundle)
        assert "ember_bolt" in zh_cat.spells and len(zh_cat.spells) == 340
        assert zh_cat.labels.get("acid_splash")
        assert zh_bundle.get("combat_catalog", "srd_combat_core")["spell_effects"]["acid_splash"]["damage"] == "3d6"

        # 2) apply_narrative_hp_delta passes self._content_bundle as locale_loader to Dnd2024CombatEngine.
        seen_loader_bundles: list[Any] = []
        import src.rulesets.dnd2024.runtime as rt_mod
        from src.rulesets.dnd2024 import narrative_health

        def _fake_combat_engine(bundle: Any, **kw: Any) -> Any:
            return SimpleNamespace(locale_loader=kw["locale_loader"])

        def _fake_settle(engine_arg: Any, instance: Any, user_id: str, delta: int) -> int:
            seen_loader_bundles.append(engine_arg.locale_loader("zh-CN"))
            return delta

        monkeypatch.setattr(rt_mod, "Dnd2024CombatEngine", _fake_combat_engine)
        monkeypatch.setattr(narrative_health, "settle_narrative_hp", _fake_settle)
        assert dnd_rt.apply_narrative_hp_delta(inst, "u1", -3) == -3
        assert seen_loader_bundles and "ember_bolt" in projections.spell_catalog(seen_loader_bundles[0]).spells

        # 3) reconcile_character_state builds reconciler + locale_bundles from composed view in zh-CN.
        seen_reconcile_bundles: list[list[Any]] = []
        real_reconciler_cls = Dnd2024CharacterStateReconciler

        def _spy_reconciler(bundle: Any, *, locale_bundles: Any = ()) -> Any:
            seen_reconcile_bundles.append(list(locale_bundles))
            rec = real_reconciler_cls(bundle, locale_bundles=locale_bundles)
            return SimpleNamespace(reconcile=lambda *a, **k: None)

        monkeypatch.setattr(rt_mod, "Dnd2024CharacterStateReconciler", _spy_reconciler)
        sheet = {"ruleset_character": {"locale": "zh-CN"}}
        inst.get_character_sheet = lambda uid: sheet
        inst.set_character_sheet = lambda uid, s: None
        dnd_rt.reconcile_character_state(inst, "u1", frozenset({"equipment"}))
        assert seen_reconcile_bundles and seen_reconcile_bundles[0]
        for lb in seen_reconcile_bundles[0]:
            assert "ember_bolt" in projections.spell_catalog(lb).spells
            assert lb.get("combat_catalog", "srd_combat_core")["spell_effects"]["acid_splash"]["damage"] == "3d6"
    finally:
        store.close()



@pytest.mark.asyncio
async def test_invalid_spell_material_flags_block_preview(tmp_path: Path) -> None:
    api, _, store = _make_api(tmp_path / "data")
    try:
        files = _spell_pack(with_l5b=False)
        path = "packs/dnd2024/spells.json"
        rows = json.loads(files[path])
        rows[0]["material_consumed"] = "false"
        files[path] = json.dumps(rows).encode()
        result = api.preview_module_import(_zip_payload(files, "pack-c4-spell"))
        assert any("material_consumed" in item for item in result["blockers"]), result
    finally:
        store.close()


@pytest.mark.asyncio
async def test_composition_failure_falls_back_even_with_another_valid_spell_pack(tmp_path: Path) -> None:
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(api, _spell_pack(), "pack-c4-spell")
        await _install_enabled(api, _spell_pack("pack-c4-other", with_l5b=False), "pack-c4-other")
        runtime = api._ruleset_registry.get(RT)

        target = Path(host.plugins["pack-c4-spell"].directory) / "packs/dnd2024/spells.json"
        rows = json.loads(target.read_text(encoding="utf-8"))
        rows[0]["unknown_field"] = True
        target.write_text(json.dumps(rows), encoding="utf-8")
        assert "ember_bolt" not in projections.spell_catalog(runtime._content_bundle("en")).spells
    finally:
        store.close()


# ---- N06: full-chain creation, preparation, casting, slot spend, reload & dual-pack source binding ----


@dataclass
class _SeqRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        val = self.values.pop(0) if self.values else minimum
        assert minimum <= val <= maximum
        return val


def _custom_spell_pack(
    pid: str,
    *,
    level: int = 1,
    damage: str = "2d6",
    name: str = "Ember Bolt",
    class_refs: list[str] | None = None,
) -> dict[str, bytes]:
    spell = _ember_bolt(
        name=name,
        level=level,
        class_refs=class_refs or ["class:wizard", "class:sorcerer", "class:cleric"],
        source_ref=f"module:{pid}",
        effect={
            "mode": "saving_throw", "save": "dex", "damage": damage,
            "damage_type": "fire", "range_kind": "feet", "range": 60,
        },
    )
    manifest: dict[str, Any] = {
        "schema_version": 1, "id": pid, "name": pid, "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT, "minimum_version": 1}]},
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        "packs/dnd2024/spells.json": json.dumps(
            [{"kind": "spell", **spell}], ensure_ascii=False,
        ).encode("utf-8"),
    }


def _wizard_sheet_with_spell(
    dnd_rt: Any, *, include_spell: str = "spell:ember_bolt", name: str = "Aria",
) -> dict[str, Any]:
    choices = dnd_rt.builder_choices(None, {"locale": "en", "class_ref": "class:wizard"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "curious_arcanist")
    draft = deepcopy(preset["draft"])
    draft["locale"] = "en"
    draft["name"] = name
    recommended = choices["recommended_class_spells"]
    book = [f"spell:{s}" for s in recommended["spellbook_ids"]]
    prepared = [f"spell:{s}" for s in recommended["prepared_spell_ids"]]
    if include_spell:
        if include_spell not in book:
            book[-1] = include_spell
        if include_spell not in prepared:
            prepared[-1] = include_spell
    draft["class_spell_choices"] = {
        "cantrip_refs": [f"spell:{s}" for s in recommended["cantrip_ids"]],
        "prepared_spell_refs": prepared,
        "spellbook_refs": book,
    }
    return dnd_rt.finalize_character(None, draft)


def _cleric_sheet_srd(dnd_rt: Any, *, name: str = "Bram") -> dict[str, Any]:
    bundle = dnd_rt._content_bundle("en")
    choices = dnd_rt.builder_choices(None, {"locale": "en", "class_ref": "class:cleric"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "curious_arcanist")
    base = deepcopy(preset["draft"])
    background = bundle.get(
        "background", str(base["background_ref"]).removeprefix("background:"),
    )
    bg_skills = set(background.get("skill_refs") or [])
    entity = bundle.get("class", "cleric") or {}
    skill_choice = entity.get("skill_choice") or {}
    recommended = entity.get("recommended_spell_choices") or {}
    draft = {
        **base,
        "locale": "en",
        "name": name,
        "class_ref": "class:cleric",
        "class_skill_refs": [
            ref for ref in skill_choice.get("allowed_refs") or [] if ref not in bg_skills
        ][: int(skill_choice.get("count") or 0)],
        "equipment_package_ref": (entity.get("equipment_package_refs") or [""])[0],
        "class_spell_choices": {
            "cantrip_ids": list(recommended.get("cantrip_ids") or []),
            "prepared_spell_ids": list(recommended.get("prepared_spell_ids") or []),
        },
    }
    draft.pop("class_tool_refs", None)
    return dnd_rt.finalize_character(None, draft)


def _advance_to_level(dnd_rt: Any, sheet: dict[str, Any], target_level: int) -> dict[str, Any]:
    current = deepcopy(sheet)
    while int(current["ruleset_character"]["build"]["level"]) < target_level:
        preview = dnd_rt.preview_advancement(None, current, {})
        choices: dict[str, Any] = {}
        for req in preview["requirements"]:
            req_id = req["id"]
            if req_id == "subclass_ref":
                choices["subclass_ref"] = req["options"][0]["value"]
            elif req_id == "class_spell_choices":
                block = current["ruleset_character"]["spellcasting"]["class"]
                cantrips = list(block.get("cantrip_refs") or [])
                prepared = list(block.get("prepared_spell_refs") or [])
                book = list(block.get("spellbook_refs") or [])
                need_cantrips = int(req.get("cantrip_count", len(cantrips)) or len(cantrips))
                for opt in req.get("cantrips") or []:
                    if len(cantrips) >= need_cantrips:
                        break
                    if opt["ref"] not in cantrips:
                        cantrips.append(opt["ref"])
                # Add required spellbook entries first (for wizards)
                add_book = int(req.get("spellbook_additions", 0) or 0)
                if book or add_book:
                    added = 0
                    for opt in req.get("leveled_spells") or []:
                        if added >= add_book:
                            break
                        if opt["ref"] not in book and opt["ref"] != "spell:ember_bolt":
                            book.append(opt["ref"])
                            added += 1
                need_prep = int(req.get("prepared_spell_count", len(prepared)) or len(prepared))
                pool = book if book else [opt["ref"] for opt in req.get("leveled_spells") or []]
                for ref in pool:
                    if len(prepared) >= need_prep:
                        break
                    if ref not in prepared and ref != "spell:ember_bolt":
                        prepared.append(ref)
                payload: dict[str, Any] = {
                    "cantrip_refs": cantrips,
                    "prepared_spell_refs": prepared,
                }
                if book:
                    payload["spellbook_refs"] = book
                # Fill subclass grant slots if any (e.g., Evocation Savant at Wizard 3)
                grants: dict[str, list[str]] = {}
                for slot in req.get("grant_slots") or []:
                    chosen_g: list[str] = []
                    for opt in slot.get("options") or []:
                        if len(chosen_g) >= int(slot["count"]):
                            break
                        if opt["ref"] not in book and opt["ref"] not in chosen_g:
                            chosen_g.append(opt["ref"])
                            if slot.get("target") == "spellbook":
                                book.append(opt["ref"])
                    if chosen_g:
                        grants[slot["feature_id"]] = chosen_g
                if grants:
                    payload["spell_grants"] = grants
                choices["class_spell_choices"] = payload
            elif req.get("kind") in {"feature_choice", "skill_proficiency", "feature_option"}:
                avail = [o["value"] for o in req.get("options") or [] if o.get("available", True)]
                if avail and req.get("owner") and req.get("feature_id") and req.get("choice_id"):
                    choices.setdefault("feature_choices", []).append({
                        "owner": req["owner"],
                        "feature_id": req["feature_id"],
                        "choice_id": req["choice_id"],
                        "selected_refs": avail[: int(req.get("count", 1) or 1)],
                    })
        current = dnd_rt.apply_advancement(None, current, choices)
    return current


def _goblin_target(hp: int = 100) -> dict[str, Any]:
    return {
        "id": "goblin-1", "name": "Goblin", "hp": hp, "max_hp": hp, "armor_class": 12,
        "speed": 30, "position": 5, "initiative_modifier": 0,
        "abilities": {"str": 8, "dex": 10, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "saving_throws": {"dex": 0, "wis": -1, "con": 0},
        "attacks": [{
            "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
            "damage": "1d6+2", "damage_type": "slashing", "range": 5,
        }],
    }


def _make_game_instance(
    sheet: dict[str, Any], *, game_id: str, owning_module_id: str = "",
) -> GameInstance:
    inst = GameInstance(
        game_key=("web", game_id, "main"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    inst.players["gm"] = {
        "character_name": sheet["character_name"],
        "character_sheet": deepcopy(sheet),
    }
    assert inst.bind_ruleset_runtime(sheet["rule_binding"])
    if owning_module_id:
        inst.adventure_binding = {
            "source_kind": "plugin",
            "source_id": owning_module_id,
        }
    return inst


def _start_combat_player_first(dnd_rt: Any, inst: GameInstance, *, enemy_hp: int = 100) -> int:
    resolved = dnd_rt.resolve_intent(
        inst,
        {
            "intent_id": f"start-{inst.game_key[1]}",
            "type": "combat.start",
            "expected_version": int(ruleset_runtime.read_state(inst).get("version", 0) or 0),
            "submitted_by": "gm",
            "enemies": [_goblin_target(enemy_hp)],
        },
        _SeqRng([20, 1]),
    )
    assert resolved["ok"] is True, resolved
    applied = dnd_rt.apply_event_batch(inst, resolved["event_batch"])
    assert applied["applied"] is True, applied
    assert ruleset_runtime.read_state(inst)["combat"]["initiative"][0] == "player:gm"
    return int(ruleset_runtime.read_state(inst)["version"])


@pytest.mark.asyncio
async def test_single_pack_custom_spell_full_chain_create_prepare_cast_spend_persist_reload(
    tmp_path: Path,
) -> None:
    """N06-1: single character end-to-end builder -> prepare -> cast -> spend slot -> save -> reload."""
    data_dir = tmp_path / "data"
    api, host, store = _make_api(data_dir)
    try:
        await _install_enabled(api, _custom_spell_pack("pack-c4-single", level=1, damage="2d6"), "pack-c4-single")
        dnd_rt = api._ruleset_registry.get(RT)

        sheet = _wizard_sheet_with_spell(dnd_rt, include_spell="spell:ember_bolt", name="Lyra")
        canonical = sheet["ruleset_character"]
        assert canonical["spellcasting"]["class"]["spell_sources"] == {
            "spell:ember_bolt": "module:pack-c4-single",
        }
        assert canonical["build"]["class_spell_choices"]["spell_sources"] == {
            "spell:ember_bolt": "module:pack-c4-single",
        }

        normalized = dnd_rt.normalize_character_submission(None, sheet, "en")
        assert normalized["ruleset_character"]["spellcasting"]["class"]["spell_sources"] == {
            "spell:ember_bolt": "module:pack-c4-single",
        }

        inst = _make_game_instance(normalized, game_id="n06-single")
        saves_reg = GameRegistry(data_dir / "saves")
        saves_reg.register(inst)
        version = _start_combat_player_first(dnd_rt, inst, enemy_hp=100)

        # Cast ember_bolt (enemy fails DEX save with natural 1; 2d6 rolls [5, 4] = 9 fire).
        cast = dnd_rt.resolve_intent(
            inst,
            {
                "intent_id": "cast-single-1",
                "type": "cast_spell",
                "expected_version": version,
                "submitted_by": "gm",
                "actor_id": "player:gm",
                "spell_ref": "spell:ember_bolt",
                "target_ids": ["enemy:goblin-1"],
            },
            _SeqRng([1, 5, 4]),
        )
        assert cast["ok"] is True, cast
        batch = cast["event_batch"]
        cast_ev = next(e for e in batch["events"] if e.get("type") == "dnd2024.spell.cast")
        slot_ev = next(e for e in batch["events"] if e.get("type") == "dnd2024.spell.slot_spent")
        dmg_ev = next(e for e in batch["events"] if e.get("type") == "resource.changed" and e.get("resource") == "hp")
        assert cast_ev["spell_ref"] == "spell:ember_bolt" and cast_ev["slot_level"] == 1
        assert slot_ev["slot_level"] == 1
        assert dmg_ev["rolls"] == [5, 4] and dmg_ev["amount"] == 9 and dmg_ev["damage_type"] == "fire"

        applied = dnd_rt.apply_event_batch(inst, batch)
        assert applied["applied"] is True
        assert inst.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]["slots_current"]["1"] == 1
        assert ruleset_runtime.read_state(inst)["combat"]["enemies"]["goblin-1"]["hp"] == 91

        # Persist to disk and reload in a fresh GameRegistry.
        await saves_reg.save(inst)
        reloaded_reg = GameRegistry(data_dir / "saves")
        reloaded = await reloaded_reg.load(inst.game_key)
        assert reloaded is not None
        reloaded_magic = reloaded.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]
        assert "spell:ember_bolt" in reloaded_magic["prepared_spell_refs"]
        assert reloaded_magic["spell_sources"] == {"spell:ember_bolt": "module:pack-c4-single"}
        assert reloaded_magic["slots_current"]["1"] == 1
        assert ruleset_runtime.read_state(reloaded)["combat"]["enemies"]["goblin-1"]["hp"] == 91

        # Long rest restores the slot and preserves the spellbook provenance.
        rested = dnd_rt.complete_rest(None, reloaded.get_character_sheet("gm"), "long", instance=reloaded)
        rested_magic = rested["character"]["ruleset_character"]["spellcasting"]["class"]
        assert rested_magic["slots_current"]["1"] == 2
        assert rested_magic["spell_sources"] == {"spell:ember_bolt": "module:pack-c4-single"}
    finally:
        store.close()


@pytest.mark.asyncio
async def test_dual_pack_same_bare_id_no_instance_character_in_bound_game_never_spends_wrong_slot(
    tmp_path: Path,
) -> None:
    """N06-2: aa-custom (lv1, 2d6) vs bb-custom (lv2, 4d6) — character built without instance
    stays pinned to aa-custom inside a bb-custom-bound game and never spends a level-2 slot."""
    data_dir = tmp_path / "data"
    api, host, store = _make_api(data_dir)
    try:
        await _install_enabled(
            api, _custom_spell_pack("aa-custom", level=1, damage="2d6", name="Ember Bolt (AA)"), "aa-custom",
        )
        await _install_enabled(
            api, _custom_spell_pack("bb-custom", level=2, damage="4d6", name="Ember Bolt (BB)"), "bb-custom",
        )
        dnd_rt = api._ruleset_registry.get(RT)

        # Confirm global vs bound-game catalog priority policy.
        global_cat = projections.spell_catalog(dnd_rt._content_bundle("en", None))
        bb_probe = SimpleNamespace(language="en", adventure_binding={"source_kind": "plugin", "source_id": "bb-custom"})
        bound_cat = projections.spell_catalog(dnd_rt._content_bundle("en", bb_probe))
        assert global_cat.get("spell:ember_bolt")["level"] == 1
        assert global_cat.provider_source("spell:ember_bolt") == "module:aa-custom"
        assert bound_cat.get("spell:ember_bolt")["level"] == 2
        assert bound_cat.provider_source("spell:ember_bolt") == "module:bb-custom"

        # 2A: Level-1 Wizard created in no-instance builder -> enters bb-custom bound game.
        lv1_sheet = _wizard_sheet_with_spell(dnd_rt, include_spell="spell:ember_bolt", name="Mira")
        assert lv1_sheet["ruleset_character"]["spellcasting"]["class"]["spell_sources"] == {
            "spell:ember_bolt": "module:aa-custom",
        }
        inst1 = _make_game_instance(lv1_sheet, game_id="n06-dual-lv1", owning_module_id="bb-custom")
        saves_reg = GameRegistry(data_dir / "saves")
        saves_reg.register(inst1)

        # Preparation options & rest validation inside bb-custom game still see Mira's pinned lv1 spell.
        prep_opts = dnd_rt.prepared_spell_options(None, inst1.get_character_sheet("gm"), instance=inst1)
        ember_opt = next((s for s in prep_opts["leveled_spells"] if s["ref"] == "spell:ember_bolt"), None)
        assert ember_opt is not None and ember_opt["level"] == 1 and ember_opt["name"] == "Ember Bolt (AA)"

        # Swap one OTHER prepared spell while keeping ember_bolt -> must pass rest validation in bb-custom game!
        book = list(prep_opts["spellbook_refs"])
        cur_prep = list(prep_opts["prepared_spell_refs"])
        unprepared_alt = next(r for r in book if r not in cur_prep)
        swapped_prep = [r for r in cur_prep if r != cur_prep[0] or r == "spell:ember_bolt"]
        if len(swapped_prep) == len(cur_prep):
            drop_idx = next(i for i, r in enumerate(swapped_prep) if r != "spell:ember_bolt")
            swapped_prep.pop(drop_idx)
        swapped_prep.append(unprepared_alt)
        dnd_rt.validate_rest_options(
            inst1, "player:gm", "long", {"prepared_spells": {"prepared_spell_refs": swapped_prep}},
        )

        # Cast ember_bolt in bb-custom bound game: must spend lv1 slot and roll 2d6 (NOT lv2 / 4d6).
        v1 = _start_combat_player_first(dnd_rt, inst1, enemy_hp=100)
        cast1 = dnd_rt.resolve_intent(
            inst1,
            {
                "intent_id": "cast-dual-lv1",
                "type": "cast_spell",
                "expected_version": v1,
                "submitted_by": "gm",
                "actor_id": "player:gm",
                "spell_ref": "spell:ember_bolt",
                "target_ids": ["enemy:goblin-1"],
            },
            _SeqRng([1, 3, 4]),
        )
        assert cast1["ok"] is True, cast1
        assert dnd_rt.apply_event_batch(inst1, cast1["event_batch"])["applied"] is True
        dmg1 = next(e for e in cast1["event_batch"]["events"] if e.get("type") == "resource.changed" and e.get("resource") == "hp")
        assert dmg1["rolls"] == [3, 4] and dmg1["amount"] == 7
        assert inst1.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]["slots_current"]["1"] == 1

        # Persist & reload from disk.
        await saves_reg.save(inst1)
        reg1 = GameRegistry(data_dir / "saves")
        reloaded1 = await reg1.load(inst1.game_key)
        assert reloaded1 is not None
        rm1 = reloaded1.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]
        assert rm1["slots_current"]["1"] == 1
        assert rm1["spell_sources"] == {"spell:ember_bolt": "module:aa-custom"}

        # 2B: Level-3 Wizard (has BOTH level-1 AND level-2 slots!) built without instance -> bb-custom bound game.
        lv3_sheet = _advance_to_level(dnd_rt, lv1_sheet, 3)
        lv3_rebuilt = dnd_rt.normalize_character_submission(None, lv3_sheet, "en")
        lv3_magic = lv3_rebuilt["ruleset_character"]["spellcasting"]["class"]
        assert lv3_magic["slots_current"] == {"1": 4, "2": 2}
        assert lv3_magic["spell_sources"] == {"spell:ember_bolt": "module:aa-custom"}

        inst3 = _make_game_instance(lv3_rebuilt, game_id="n06-dual-lv3", owning_module_id="bb-custom")
        v3 = _start_combat_player_first(dnd_rt, inst3, enemy_hp=100)
        cast3 = dnd_rt.resolve_intent(
            inst3,
            {
                "intent_id": "cast-dual-lv3",
                "type": "cast_spell",
                "expected_version": v3,
                "submitted_by": "gm",
                "actor_id": "player:gm",
                "spell_ref": "spell:ember_bolt",
                "target_ids": ["enemy:goblin-1"],
            },
            _SeqRng([1, 6, 2]),
        )
        assert cast3["ok"] is True, cast3
        assert dnd_rt.apply_event_batch(inst3, cast3["event_batch"])["applied"] is True
        slot3 = next(e for e in cast3["event_batch"]["events"] if e.get("type") == "dnd2024.spell.slot_spent")
        dmg3 = next(e for e in cast3["event_batch"]["events"] if e.get("type") == "resource.changed" and e.get("resource") == "hp")
        assert slot3["slot_level"] == 1
        assert dmg3["rolls"] == [6, 2] and dmg3["amount"] == 8
        slots_after = inst3.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]["slots_current"]
        assert slots_after == {"1": 3, "2": 2}  # Level-2 slot untouched!
    finally:
        store.close()


@pytest.mark.asyncio
async def test_dual_pack_bound_game_preparation_binds_owning_module_and_survives_reload(
    tmp_path: Path,
) -> None:
    """N06-3: preparing ember_bolt anew inside a bb-custom-bound game pins module:bb-custom (lv2, 4d6)
    and keeps that binding across reload and no-instance reads."""
    data_dir = tmp_path / "data"
    api, host, store = _make_api(data_dir)
    try:
        await _install_enabled(
            api, _custom_spell_pack("aa-custom", level=1, damage="2d6", name="Ember Bolt (AA)"), "aa-custom",
        )
        await _install_enabled(
            api, _custom_spell_pack("bb-custom", level=2, damage="4d6", name="Ember Bolt (BB)"), "bb-custom",
        )
        dnd_rt = api._ruleset_registry.get(RT)

        # Pure SRD Cleric has no spell_sources key at all (backwards-compatible shape).
        cleric_lv1 = _cleric_sheet_srd(dnd_rt, name="Bram")
        assert "spell_sources" not in cleric_lv1["ruleset_character"]["spellcasting"]["class"]
        assert "spell_sources" not in cleric_lv1["ruleset_character"]["build"]["class_spell_choices"]
        cleric_lv3 = _advance_to_level(dnd_rt, cleric_lv1, 3)

        inst = _make_game_instance(cleric_lv3, game_id="n06-bound-prep", owning_module_id="bb-custom")
        saves_reg = GameRegistry(data_dir / "saves")
        saves_reg.register(inst)

        # Inside bb-custom game, preparation options offer bb-custom's level-2 ember_bolt.
        opts = dnd_rt.prepared_spell_options(None, inst.get_character_sheet("gm"), instance=inst)
        bb_opt = next(s for s in opts["leveled_spells"] if s["ref"] == "spell:ember_bolt")
        assert bb_opt["level"] == 2 and bb_opt["name"] == "Ember Bolt (BB)"

        new_prepared = list(opts["prepared_spell_refs"])
        new_prepared[-1] = "spell:ember_bolt"
        rested = dnd_rt.complete_rest(
            None,
            inst.get_character_sheet("gm"),
            "long",
            prepared_spells={"prepared_spell_refs": new_prepared},
            instance=inst,
        )
        inst.set_character_sheet("gm", rested["character"])
        assert rested["character"]["ruleset_character"]["spellcasting"]["class"]["spell_sources"] == {
            "spell:ember_bolt": "module:bb-custom",
        }

        # Persist & reload from disk.
        await saves_reg.save(inst)
        fresh_reg = GameRegistry(data_dir / "saves")
        reloaded = await fresh_reg.load(inst.game_key)
        assert reloaded is not None

        # Even no-instance prepared_spell_options keeps this character's pinned bb-custom (level 2)!
        no_inst_opts = dnd_rt.prepared_spell_options(None, reloaded.get_character_sheet("gm"))
        pinned_opt = next(s for s in no_inst_opts["leveled_spells"] if s["ref"] == "spell:ember_bolt")
        assert pinned_opt["level"] == 2 and pinned_opt["name"] == "Ember Bolt (BB)"

        # Casting inside combat spends a level-2 slot and rolls 4d6 (bb-custom).
        version = _start_combat_player_first(dnd_rt, reloaded, enemy_hp=100)
        cast = dnd_rt.resolve_intent(
            reloaded,
            {
                "intent_id": "cast-bb-lv2",
                "type": "cast_spell",
                "expected_version": version,
                "submitted_by": "gm",
                "actor_id": "player:gm",
                "spell_ref": "spell:ember_bolt",
                "target_ids": ["enemy:goblin-1"],
            },
            _SeqRng([1, 4, 5, 3, 6]),
        )
        assert cast["ok"] is True, cast
        assert dnd_rt.apply_event_batch(reloaded, cast["event_batch"])["applied"] is True
        slot_ev = next(e for e in cast["event_batch"]["events"] if e.get("type") == "dnd2024.spell.slot_spent")
        dmg_ev = next(e for e in cast["event_batch"]["events"] if e.get("type") == "resource.changed" and e.get("resource") == "hp")
        assert slot_ev["slot_level"] == 2
        assert dmg_ev["rolls"] == [4, 5, 3, 6] and dmg_ev["amount"] == 18
        slots = reloaded.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]["slots_current"]
        assert slots == {"1": 4, "2": 1}  # Level-1 slots untouched; level-2 slot spent!
    finally:
        store.close()


@pytest.mark.asyncio
async def test_disable_pinned_pack_fails_closed_even_when_same_id_peer_remains_enabled(
    tmp_path: Path,
) -> None:
    """N06-4: disabling the character's pinned pack fails closed (never silently falls back
    to another enabled pack's same-ID spell) and recovers upon re-enabling."""
    api, host, store = _make_api(tmp_path / "data")
    try:
        await _install_enabled(
            api, _custom_spell_pack("aa-custom", level=1, damage="2d6", name="Ember Bolt (AA)"), "aa-custom",
        )
        await _install_enabled(
            api, _custom_spell_pack("bb-custom", level=2, damage="4d6", name="Ember Bolt (BB)"), "bb-custom",
        )
        dnd_rt = api._ruleset_registry.get(RT)

        lv3_sheet = _advance_to_level(
            dnd_rt,
            _wizard_sheet_with_spell(dnd_rt, include_spell="spell:ember_bolt", name="Talia"),
            3,
        )
        inst = _make_game_instance(lv3_sheet, game_id="n06-disable-failclosed")
        version = _start_combat_player_first(dnd_rt, inst, enemy_hp=100)

        # Disable aa-custom while bb-custom stays enabled!
        res = await api.update_plugin_config("aa-custom", {"enabled": False})
        assert res.get("ok") is True, res
        # Bare global catalog now serves bb-custom (level 2)...
        active_cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert active_cat.get("spell:ember_bolt")["level"] == 2
        assert active_cat.provider_source("spell:ember_bolt") == "module:bb-custom"

        # ...yet Talia's pinned aa-custom spell MUST fail closed instead of silently casting bb-custom lv2!
        rejected = dnd_rt.resolve_intent(
            inst,
            {
                "intent_id": "cast-while-aa-disabled",
                "type": "cast_spell",
                "expected_version": version,
                "submitted_by": "gm",
                "actor_id": "player:gm",
                "spell_ref": "spell:ember_bolt",
                "target_ids": ["enemy:goblin-1"],
            },
            _SeqRng([1, 5, 5, 5, 5]),
        )
        assert rejected["ok"] is False
        assert "module:aa-custom" in str(rejected.get("error") or "")
        assert inst.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]["slots_current"] == {
            "1": 4, "2": 2,
        }

        # Available intents omit ember_bolt, and gameplay_view spell_statuses flags spell_source_unavailable.
        intents = dnd_rt.available_intents(inst, "player:gm")
        cast_intent = next((row for row in intents if row.get("type") == "cast_spell"), None)
        if cast_intent is not None:
            assert all(s["spell_ref"] != "spell:ember_bolt" for s in cast_intent.get("spells") or [])
        view = dnd_rt.gameplay_view(inst, viewer_id="gm", viewer_is_gm=True)
        actor_view = next(a for a in view["combat"]["actors"] if a["actor_id"] == "player:gm")
        status_row = next(
            (s for s in actor_view.get("spells") or [] if s["spell_ref"] == "spell:ember_bolt"),
            None,
        )
        assert status_row is not None and status_row["blocked_reason"] == "spell_source_unavailable"

        # Normalization / rebuild also fails closed instead of mutating Talia to bb-custom lv2.
        with pytest.raises(ValueError, match="module:aa-custom"):
            dnd_rt.normalize_character_submission(None, lv3_sheet, "en")

        # Re-enabling aa-custom immediately restores casting at level 1 (2d6).
        re_enabled = await api.update_plugin_config("aa-custom", {"enabled": True})
        assert re_enabled.get("ok") is True, re_enabled
        restored_cast = dnd_rt.resolve_intent(
            inst,
            {
                "intent_id": "cast-after-aa-reenabled",
                "type": "cast_spell",
                "expected_version": version,
                "submitted_by": "gm",
                "actor_id": "player:gm",
                "spell_ref": "spell:ember_bolt",
                "target_ids": ["enemy:goblin-1"],
            },
            _SeqRng([1, 4, 3]),
        )
        assert restored_cast["ok"] is True, restored_cast
        assert dnd_rt.apply_event_batch(inst, restored_cast["event_batch"])["applied"] is True
        assert inst.get_character_sheet("gm")["ruleset_character"]["spellcasting"]["class"]["slots_current"] == {
            "1": 3, "2": 2,
        }

        # Disabling BOTH packs restores pure SRD (339 spells) and still fails closed cleanly.
        await api.update_plugin_config("aa-custom", {"enabled": False})
        await api.update_plugin_config("bb-custom", {"enabled": False})
        srd_cat = projections.spell_catalog(dnd_rt._content_bundle("en"))
        assert len(srd_cat.spells) == 339 and "ember_bolt" not in srd_cat.spells
        rejected_both = dnd_rt.validate_intent(
            inst,
            {
                "intent_id": "cast-while-both-disabled",
                "type": "cast_spell",
                "expected_version": int(ruleset_runtime.read_state(inst)["version"]),
                "submitted_by": "gm",
                "actor_id": "player:gm",
                "spell_ref": "spell:ember_bolt",
                "target_ids": ["enemy:goblin-1"],
            },
        )
        assert rejected_both["ok"] is False
        assert "module:aa-custom" in str(rejected_both.get("error") or "")
    finally:
        store.close()
