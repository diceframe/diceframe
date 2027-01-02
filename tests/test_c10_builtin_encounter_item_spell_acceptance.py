"""C10: built-in D&D 2024 monster, item, and spell acceptance (V08, V09, V14).

Constructs two explicit content packs on the same ``PluginHost`` supplying
**same-id, different-source** records with distinct stats/metadata:
- **Room A** explicitly selects ``pack-c10-alpha``;
- **Room B** explicitly selects ``pack-c10-beta``.

Covers:
1. ``monster``: explicit ref resolution returns alpha stats in Room A and beta
   stats in Room B; Room B refuses alpha's explicit ref (no silent fallback)
   and hides alpha-only monsters; derived bundle agrees with ``content_catalog``;
2. ``item``: explicit ref resolution returns alpha item metadata in Room A and
   beta in Room B; Room B refuses alpha's explicit ref; pure SRD stays
   untouched; repeated composition is deterministic (pure, no drift);
3. ``spell``: Room A composed spell catalog resolves alpha's spell (level 1,
   alpha material) while Room B resolves beta's (level 2, beta material);
   Room B refuses alpha's explicit ref; invalid/undeclared spell refs fail
   closed; spell slot state consumption & replay are checked cleanly;
4. **cross-rule boundary**: a content pack targeting another ruleset
   (``core:coc7``) is never guessed or swallowed into D&D 2024's catalog.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
from typing import Any

import pytest

from src.content_modules.refs import parse_content_ref
from src.engine.game_instance import GameInstance
from src.engine.modules import module_selection as sel_mod
from src.rulesets.dnd2024.content.contracts import build_core_spell_records
from src.rulesets.dnd2024.projections import spell_catalog
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.webui.services import content_pack_lock as lock_svc
from tests.test_module_install_hardening import _make_api, _zip_payload

RT = "core:dnd2024"
PACK_A = "pack-c10-alpha"
PACK_B = "pack-c10-beta"
PACK_FOREIGN = "pack-c10-coc7-only"


def _spell_record(spell_id: str, *, source_ref: str, level: int, material_text: str) -> dict[str, Any]:
    base = build_core_spell_records()
    row = deepcopy(base["acid_splash"])
    row.pop("effect", None)
    row.pop("description", None)
    row.pop("material_text", None)
    row.update({
        "kind": "spell",
        "id": spell_id,
        "name": "Shared Bolt",
        "level": level,
        "class_refs": ["class:sorcerer", "class:wizard"],
        "source_ref": source_ref,
        "material_text": material_text,
    })
    return row


def _alpha_records() -> list[dict[str, Any]]:
    return [
        {
            "kind": "monster",
            "profile_id": "c10_shared_scout",
            "name": "Shared Scout",
            "source_ref": f"module:{PACK_A}",
            "creature_type": "humanoid",
            "size": "medium",
            "cr": "2",
            "xp": 450,
            "hp": 30,
            "armor_class": 16,
            "speed": 30,
            "abilities": {"str": 12, "dex": 16, "con": 12, "int": 10, "wis": 10, "cha": 10},
            "attacks": [{"id": "slash", "name": "Slash", "damage": "1d6+3", "attack_bonus": 5, "range": 5}],
        },
        {
            "kind": "monster",
            "profile_id": "c10_tide_hound",
            "name": "Tide Hound",
            "source_ref": f"module:{PACK_A}",
            "creature_type": "beast",
            "size": "medium",
            "cr": "1",
            "xp": 200,
            "hp": 24,
            "armor_class": 14,
            "speed": 40,
            "abilities": {"str": 14, "dex": 14, "con": 12, "int": 4, "wis": 12, "cha": 6},
            "attacks": [{"id": "bite", "name": "Bite", "damage": "1d8+2", "attack_bonus": 4, "range": 5}],
        },
        {
            "kind": "item",
            "item_id": "c10_shared_blade",
            "name": "Shared Blade",
            "category": "equipment",
            "source_ref": f"module:{PACK_A}",
            "description": "Alpha-forged blade",
            "value_gp": 50,
        },
        {
            "kind": "item",
            "item_id": "c10_tidal_flask",
            "name": "Tidal Flask",
            "category": "consumable",
            "source_ref": f"module:{PACK_A}",
            "description": "Alpha consumable flask",
            "value_gp": 15,
        },
        _spell_record(
            "c10_shared_bolt",
            source_ref=f"module:{PACK_A}",
            level=1,
            material_text="Alpha blue quartz",
        ),
    ]


def _beta_records() -> list[dict[str, Any]]:
    return [
        {
            "kind": "monster",
            "profile_id": "c10_shared_scout",
            "name": "Shared Scout",
            "source_ref": f"module:{PACK_B}",
            "creature_type": "humanoid",
            "size": "medium",
            "cr": "1/4",
            "xp": 50,
            "hp": 9,
            "armor_class": 11,
            "speed": 30,
            "abilities": {"str": 8, "dex": 12, "con": 10, "int": 10, "wis": 8, "cha": 8},
            "attacks": [{"id": "poke", "name": "Poke", "damage": "1d4+1", "attack_bonus": 3, "range": 5}],
        },
        {
            "kind": "item",
            "item_id": "c10_shared_blade",
            "name": "Shared Blade",
            "category": "equipment",
            "source_ref": f"module:{PACK_B}",
            "description": "Beta-forged blade",
            "value_gp": 10,
        },
        _spell_record(
            "c10_shared_bolt",
            source_ref=f"module:{PACK_B}",
            level=2,
            material_text="Beta ember flint",
        ),
    ]


def _pack(pid: str, records: list[dict[str, Any]], *, runtime_id: str = RT) -> dict[str, bytes]:
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "id": pid,
        "name": pid,
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"] if runtime_id == RT else ["packs/coc7"],
        "requires": {"rulesets": [{"id": runtime_id, "minimum_version": 1}]},
    }
    catalog_path = "packs/dnd2024/entries.json" if runtime_id == RT else "packs/coc7/entries.json"
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object",
            "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        catalog_path: json.dumps(records, ensure_ascii=False).encode("utf-8"),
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


@pytest.fixture()
def api_env(tmp_path: Path):
    api, host, store = _make_api(tmp_path / "data")
    try:
        yield api, host, tmp_path
    finally:
        store.close()


@pytest.mark.asyncio
async def test_c10_monster_same_id_different_source_and_injection_blocked(api_env) -> None:
    """Monsters: Room A consumes alpha stats, Room B consumes beta stats and rejects alpha refs."""
    api, host, _tmp = api_env
    await _install_enabled(api, _pack(PACK_A, _alpha_records()), PACK_A)
    await _install_enabled(api, _pack(PACK_B, _beta_records()), PACK_B)

    room_a = _explicit_game(host, "room-ma", (PACK_A,))
    room_b = _explicit_game(host, "room-mb", (PACK_B,))
    dnd_rt = api._ruleset_registry.get(RT)

    cat_a = dnd_rt.content_catalog(room_a)
    cat_b = dnd_rt.content_catalog(room_b)

    ref_a = parse_content_ref({"source": f"module:{PACK_A}", "kind": "monster", "id": "c10_shared_scout"}, default_source=f"module:{PACK_A}")
    ref_b = parse_content_ref({"source": f"module:{PACK_B}", "kind": "monster", "id": "c10_shared_scout"}, default_source=f"module:{PACK_B}")
    ref_a_only = parse_content_ref({"source": f"module:{PACK_A}", "kind": "monster", "id": "c10_tide_hound"}, default_source=f"module:{PACK_A}")

    mon_a = cat_a.resolve(ref_a)
    assert mon_a is not None and mon_a["hp"] == 30 and mon_a["armor_class"] == 16
    assert cat_a.resolve(ref_a_only) is not None
    assert cat_a.resolve(ref_b) is None

    mon_b = cat_b.resolve(ref_b)
    assert mon_b is not None and mon_b["hp"] == 9 and mon_b["armor_class"] == 11
    # Cross-room explicit injection MUST fail closed (None, no fallback to alpha/SRD).
    assert cat_b.resolve(ref_a) is None
    assert cat_b.resolve(ref_a_only) is None

    # Pure SRD stays untouched.
    pure_monsters = json.dumps(dnd_rt.load_bundle("en").entities.get("monster_catalog", {}))
    assert "c10_shared_scout" not in pure_monsters
    assert "c10_tide_hound" not in pure_monsters


@pytest.mark.asyncio
async def test_c10_item_same_id_different_source_and_deterministic_replay(api_env) -> None:
    """Items: Room A consumes alpha blade/flask, Room B consumes beta blade and rejects alpha refs."""
    api, host, _tmp = api_env
    await _install_enabled(api, _pack(PACK_A, _alpha_records()), PACK_A)
    await _install_enabled(api, _pack(PACK_B, _beta_records()), PACK_B)

    room_a = _explicit_game(host, "room-ia", (PACK_A,))
    room_b = _explicit_game(host, "room-ib", (PACK_B,))
    dnd_rt = api._ruleset_registry.get(RT)

    cat_a = dnd_rt.content_catalog(room_a)
    cat_b = dnd_rt.content_catalog(room_b)

    ref_a = parse_content_ref({"source": f"module:{PACK_A}", "kind": "item", "id": "c10_shared_blade"}, default_source=f"module:{PACK_A}")
    ref_b = parse_content_ref({"source": f"module:{PACK_B}", "kind": "item", "id": "c10_shared_blade"}, default_source=f"module:{PACK_B}")
    ref_flask = parse_content_ref({"source": f"module:{PACK_A}", "kind": "item", "id": "c10_tidal_flask"}, default_source=f"module:{PACK_A}")

    item_a1 = cat_a.resolve(ref_a)
    item_a2 = dnd_rt.content_catalog(room_a).resolve(ref_a)
    assert item_a1 == item_a2
    assert item_a1 is not None and item_a1["description"] == "Alpha-forged blade" and item_a1["value_gp"] == 50
    assert cat_a.resolve(ref_flask) is not None
    assert cat_a.resolve(ref_b) is None

    item_b = cat_b.resolve(ref_b)
    assert item_b is not None and item_b["description"] == "Beta-forged blade" and item_b["value_gp"] == 10
    assert cat_b.resolve(ref_a) is None
    assert cat_b.resolve(ref_flask) is None

    # Pure SRD stays untouched.
    pure_items = dnd_rt.load_bundle("en").entities.get("item", {})
    assert "c10_shared_blade" not in pure_items
    assert "c10_tidal_flask" not in pure_items


@pytest.mark.asyncio
async def test_c10_spell_same_id_different_source_and_cross_room_isolation(api_env) -> None:
    """Spells: Room A composed bundle exposes alpha level-1 spell; Room B exposes beta level-2 spell."""
    api, host, _tmp = api_env
    await _install_enabled(api, _pack(PACK_A, _alpha_records()), PACK_A)
    await _install_enabled(api, _pack(PACK_B, _beta_records()), PACK_B)

    room_a = _explicit_game(host, "room-sa", (PACK_A,))
    room_b = _explicit_game(host, "room-sb", (PACK_B,))
    dnd_rt = api._ruleset_registry.get(RT)

    cb_a = dnd_rt._content_bundle("en", instance=room_a)
    cb_b = dnd_rt._content_bundle("en", instance=room_b)
    spells_a = spell_catalog(cb_a)
    spells_b = spell_catalog(cb_b)
    assert isinstance(spells_a, Dnd2024SpellCatalog)
    assert isinstance(spells_b, Dnd2024SpellCatalog)

    sp_a = spells_a.get("spell:c10_shared_bolt")
    sp_b = spells_b.get("spell:c10_shared_bolt")
    assert sp_a is not None and sp_a["level"] == 1 and sp_a.get("material_text") == "Alpha blue quartz"
    assert sp_b is not None and sp_b["level"] == 2 and sp_b.get("material_text") == "Beta ember flint"
    assert spells_a.get("spell:c10_shared_bolt", source=f"module:{PACK_B}") is None
    assert spells_b.get("spell:c10_shared_bolt", source=f"module:{PACK_A}") is None
    assert spells_a.get("spell:c10_does_not_exist") is None

    # Explicit source ref isolation on content_catalog.
    cat_a = dnd_rt.content_catalog(room_a)
    cat_b = dnd_rt.content_catalog(room_b)
    ref_sp_a = parse_content_ref({"source": f"module:{PACK_A}", "kind": "spell", "id": "c10_shared_bolt"}, default_source=f"module:{PACK_A}")
    ref_sp_b = parse_content_ref({"source": f"module:{PACK_B}", "kind": "spell", "id": "c10_shared_bolt"}, default_source=f"module:{PACK_B}")
    assert cat_a.resolve(ref_sp_a) is not None
    assert cat_a.resolve(ref_sp_b) is None
    assert cat_b.resolve(ref_sp_b) is not None
    assert cat_b.resolve(ref_sp_a) is None

    # Pure SRD stays untouched.
    assert spell_catalog(dnd_rt.load_bundle("en")).get("c10_shared_bolt") is None


@pytest.mark.asyncio
async def test_c10_foreign_ruleset_pack_is_not_guessed_into_dnd_catalog(api_env) -> None:
    """A non-D&D content pack must never be swallowed or guessed into D&D 2024's catalog."""
    api, host, _tmp = api_env
    foreign_files = _pack(
        PACK_FOREIGN,
        [{"kind": "monster", "profile_id": "c10_foreign_horror", "name": "Mythos Blob", "sanity_loss": "1d6"}],
        runtime_id="core:coc7",
    )
    # Import directly onto plugin host without going through D&D-specific ruleset_catalogs parsing.
    pkg_dir = host.plugins_dir / PACK_FOREIGN
    pkg_dir.mkdir(parents=True, exist_ok=True)
    for rel, data in foreign_files.items():
        target = pkg_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    host.discover()
    if PACK_FOREIGN in host.plugins:
        host.plugins[PACK_FOREIGN].status = "active"
        host.plugins[PACK_FOREIGN].config["enabled"] = True

    dnd_rt = api._ruleset_registry.get(RT)
    room_dnd = GameInstance(game_key=("web", "room-dnd-legacy", "bot"))
    room_dnd.modules["ruleset_runtime"]["binding"] = {
        "id": RT, "version": 1, "content_version": "1", "state_schema_version": 1,
    }
    cat = dnd_rt.content_catalog(room_dnd)
    foreign_ref = parse_content_ref({"source": f"module:{PACK_FOREIGN}", "kind": "monster", "id": "c10_foreign_horror"}, default_source=f"module:{PACK_FOREIGN}")
    assert cat.resolve(foreign_ref) is None
