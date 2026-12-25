"""V1 stat-block variants: flat overrides, core SRD source and catalog resolution.

Covers the seven boundary groups of the content-pack variant contract
(monster ability line §3.8.4): base validation, override validation, merged
validity, inheritance chains, core source injection, and the derived override
key set / pure merge helper.
"""

from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

import pytest

from src.content_modules.refs import parse_content_ref
from src.rulesets.dnd2024 import Dnd2024Runtime
from src.rulesets.dnd2024.content.catalog import (
    CatalogLoadError,
    catalog_from_sources,
)
from src.rulesets.dnd2024.content.contracts import (
    CatalogContractError,
    validate_encounter_profile,
    validate_monster_profile,
    validate_npc_statblock,
)
from src.rulesets.dnd2024.content.core_sources import (
    CORE_SRD_LABEL,
    SRD_MONSTER_CATALOG_PATH,
    core_content_sources,
)
from src.rulesets.dnd2024.statblock_schema import (
    ENEMY_KEYS,
    RUNTIME_ONLY_KEYS,
    STATBLOCK_OVERRIDE_KEYS,
    STATBLOCK_PROFILE_KEYS,
    StatblockSchemaError,
    apply_statblock_overrides,
)

ROOT = Path(__file__).resolve().parents[1]
MODULE = "module:test-module"


def _monster(profile_id: str = "test_goblin", **overrides: object) -> dict:
    record: dict[str, object] = {
        "profile_id": profile_id,
        "name": "Test Goblin",
        "source_ref": MODULE,
        "description": "A small test goblin.",
        "creature_type": "humanoid",
        "size": "medium",
        "cr": "1",
        "xp": 50,
        "hp": 7,
        "armor_class": 13,
        "speed": 30,
        "abilities": {"str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8},
        "attacks": [
            {
                "id": "scimitar",
                "name": "Scimitar",
                "damage": "1d6+2",
                "attack_bonus": 4,
                "range": 5,
            },
        ],
    }
    record.update(overrides)
    return record


def _variant(profile_id: str = "goblin_chief", base: object = "monster:test_goblin", **fields: object) -> dict:
    record: dict[str, object] = {"profile_id": profile_id, "base": base}
    record.update(fields)
    return record


def _catalog(monsters: dict[str, dict], *, core: bool = True):
    sources = [(MODULE, {"monster": monsters})]
    if core:
        sources.extend(core_content_sources())
    return catalog_from_sources(sources)


def _resolved(catalog, record_id: str, *, source: str = MODULE) -> dict:
    ref = parse_content_ref(
        {"source": source, "kind": "monster", "id": record_id},
        default_source=source,
    )
    record = catalog.resolve(ref)
    assert record is not None
    return record


# ---- derived constants and the pure merge helper ---------------------------


def test_override_keys_are_derived_from_canonical_profile_keys() -> None:
    assert STATBLOCK_OVERRIDE_KEYS == STATBLOCK_PROFILE_KEYS - {
        "profile_id", "statblock_id", "name", "description", "source_ref",
    }
    assert "hp" in STATBLOCK_OVERRIDE_KEYS and "attacks" in STATBLOCK_OVERRIDE_KEYS
    for forbidden in (
        *RUNTIME_ONLY_KEYS,
        "profile_id", "statblock_id", "name", "description", "source_ref",
        "base", "overrides",
    ):
        assert forbidden not in STATBLOCK_OVERRIDE_KEYS
    # Author fields never leak into the combat/statblock key sets.
    assert "base" not in ENEMY_KEYS and "overrides" not in ENEMY_KEYS
    assert "base" not in STATBLOCK_PROFILE_KEYS
    assert "overrides" not in STATBLOCK_PROFILE_KEYS


def test_override_key_set_has_no_second_field_list() -> None:
    for relative in (
        "src/rulesets/dnd2024/content/contracts.py",
        "src/rulesets/dnd2024/content/encounter.py",
    ):
        tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Set):
                strings = {
                    item.value for item in node.elts
                    if isinstance(item, ast.Constant) and isinstance(item.value, str)
                }
                assert not {"hp", "armor_class", "attacks"} <= strings, (
                    f"second stat-block field whitelist in {relative}"
                )


def test_apply_overrides_replaces_whole_values_without_mutation() -> None:
    base = _monster(
        attacks=[
            {"id": "a", "name": "A", "damage": "1d4", "attack_bonus": 2},
            {"id": "b", "name": "B", "damage": "1d6", "attack_bonus": 3},
        ],
        speeds={"walk": 30, "fly": 60},
    )
    snapshot = copy.deepcopy(base)
    overrides = {
        "attacks": [{"id": "c", "name": "C", "damage": "1d8+1", "attack_bonus": 5}],
        "speeds": {"walk": 20},
    }
    merged = apply_statblock_overrides(base, overrides)

    assert merged["attacks"] == overrides["attacks"]  # array replaced whole, no residue
    assert merged["speeds"] == {"walk": 20}  # object replaced, not deep-merged
    assert base == snapshot  # base never mutated
    merged["attacks"][0]["name"] = "Changed"
    assert overrides["attacks"][0]["name"] == "C"  # override not aliased

    cleared = apply_statblock_overrides(base, {"attacks": [], "senses": {}})
    assert cleared["attacks"] == [] and cleared["senses"] == {}
    assert apply_statblock_overrides(base, None) == base


def test_apply_overrides_rejects_unknown_runtime_identity_and_null() -> None:
    base = _monster()
    for key in ("id", "max_hp", "position", "initiative_modifier", "counterspell_dc",
                "name", "description", "source_ref", "profile_id", "statblock_id",
                "base", "overrides", "not_a_field"):
        with pytest.raises(StatblockSchemaError, match="overridable"):
            apply_statblock_overrides(base, {key: 1})
    with pytest.raises(StatblockSchemaError, match="null"):
        apply_statblock_overrides(base, {"hp": None})
    with pytest.raises(StatblockSchemaError, match="object"):
        apply_statblock_overrides(base, ["hp"])


# ---- raw contract: base / overrides ----------------------------------------


def test_variant_raw_shape_accepts_bare_explicit_and_core_bases() -> None:
    bare = validate_monster_profile(
        _variant(overrides={"hp": 14}, name="Chief", description="Chief text"),
        owner_source=MODULE,
    )
    assert bare["profile_id"] == "goblin_chief"
    assert bare["base"] == "monster:test_goblin"
    assert bare["overrides"] == {"hp": 14}
    assert bare["name"] == "Chief"
    assert bare["description"] == "Chief text"
    assert bare["source_ref"] is None

    object_base = validate_monster_profile(
        _variant(base={"source": MODULE, "kind": "monster", "id": "test_goblin"}),
        owner_source=MODULE,
    )
    assert object_base["base"] == {
        "source": MODULE, "kind": "monster", "id": "test_goblin",
    }
    structured_base = validate_monster_profile(
        _variant(base={
            "source_kind": "module", "source_id": "test-module",
            "kind": "monster", "id": "test_goblin",
        }),
        owner_source=MODULE,
    )
    assert structured_base["base"]["source"] == MODULE
    core_base = validate_monster_profile(
        _variant(base={"source": "core:srd", "kind": "monster", "id": "goblin-warrior"}),
    )
    assert core_base["base"] == {
        "source": "core:srd", "kind": "monster", "id": "goblin-warrior",
    }
    # Variant may omit name/description/overrides entirely (pure inheritance).
    minimal = validate_monster_profile(
        {"profile_id": "clone", "base": "monster:test_goblin"},
        owner_source=MODULE,
    )
    assert "name" not in minimal and "description" not in minimal
    assert minimal["overrides"] == {}


def test_variant_base_rejects_bad_syntax_kinds_and_sources() -> None:
    for bad in (123, None, [], "not_a_ref", "goblin"):
        with pytest.raises(CatalogContractError, match="base"):
            validate_monster_profile(_variant(base=bad), owner_source=MODULE)
    # Object missing source is never attributed to the module implicitly.
    with pytest.raises(CatalogContractError, match="base"):
        validate_monster_profile(
            _variant(base={"kind": "monster", "id": "test_goblin"}),
            owner_source=MODULE,
        )
    # Unknown kind / cross kind / non-monster.
    with pytest.raises(CatalogContractError, match="base"):
        validate_monster_profile(
            _variant(base={"source": "core:srd", "kind": "dragon", "id": "x"}),
            owner_source=MODULE,
        )
    with pytest.raises(CatalogContractError, match="kind"):
        validate_monster_profile(
            _variant(base="npc_statblock:butler"), owner_source=MODULE,
        )
    with pytest.raises(CatalogContractError, match="kind"):
        validate_monster_profile(
            _variant(base={"source": "core:srd", "kind": "item", "id": "sword"}),
            owner_source=MODULE,
        )
    # Other explicit module source = cross-module reference.
    with pytest.raises(CatalogContractError, match="not allowed"):
        validate_monster_profile(
            _variant(base={"source": "module:other", "kind": "monster", "id": "x"}),
            owner_source=MODULE,
        )
    # Own explicit source needs owner context; without it, fail closed.
    with pytest.raises(CatalogContractError, match="not allowed"):
        validate_monster_profile(
            _variant(base={"source": MODULE, "kind": "monster", "id": "test_goblin"}),
        )
    # Core SRD only provides monsters, never npc_statblock.
    with pytest.raises(CatalogContractError, match="not allowed"):
        validate_npc_statblock({
            "statblock_id": "butler",
            "base": {"source": "core:srd", "kind": "npc_statblock", "id": "goblin-warrior"},
        }, owner_source=MODULE)


def test_variant_npc_raw_shape_and_kind_matching() -> None:
    validated = validate_npc_statblock({
        "statblock_id": "butler",
        "base": "npc_statblock:house_butler",
        "overrides": {"hp": 20},
    }, owner_source=MODULE)
    assert validated["statblock_id"] == "butler"
    assert validated["base"] == "npc_statblock:house_butler"
    with pytest.raises(CatalogContractError, match="kind"):
        validate_npc_statblock({
            "statblock_id": "butler", "base": "monster:test_goblin",
        }, owner_source=MODULE)


def test_variant_overrides_reject_unknown_runtime_identity_null_and_nesting() -> None:
    for key in ("id", "max_hp", "position", "initiative_modifier", "counterspell_dc",
                "name", "description", "source_ref", "profile_id", "statblock_id",
                "base", "overrides", "not_a_field"):
        with pytest.raises(CatalogContractError, match=key):
            validate_monster_profile(
                _variant(overrides={key: 1}), owner_source=MODULE,
            )
    with pytest.raises(CatalogContractError, match="null"):
        validate_monster_profile(
            _variant(overrides={"hp": None}), owner_source=MODULE,
        )
    with pytest.raises(CatalogContractError, match="object"):
        validate_monster_profile(
            _variant(overrides=[{"hp": 1}]), owner_source=MODULE,
        )
    # A variant may not carry statblock fields at top level; everything mechanical
    # belongs in overrides.
    with pytest.raises(CatalogContractError, match="unknown field"):
        validate_monster_profile(
            _variant(hp=14), owner_source=MODULE,
        )
    with pytest.raises(CatalogContractError, match="base is required"):
        validate_monster_profile(
            {"profile_id": "orphan", "overrides": {"hp": 1}}, owner_source=MODULE,
        )
    with pytest.raises(CatalogContractError, match="name"):
        validate_monster_profile(
            _variant(name="   "), owner_source=MODULE,
        )
    with pytest.raises(CatalogContractError, match="source_ref"):
        validate_monster_profile(
            _variant(source_ref="not a source"), owner_source=MODULE,
        )


def test_encounter_profile_accepts_and_validates_entry_overrides() -> None:
    validated = validate_encounter_profile({
        "encounter_id": "gate",
        "name": "Gate",
        "source_ref": MODULE,
        "difficulty": "standard",
        "enemies": [
            {"ref": "monster:test_goblin", "count": 2, "overrides": {"hp": 5}},
            {"ref": "monster:test_goblin"},
        ],
    })
    assert validated["enemies"][0]["overrides"] == {"hp": 5}
    assert "overrides" not in validated["enemies"][1]
    for key in ("id", "max_hp", "position", "name", "description", "source_ref",
                "profile_id", "statblock_id", "base", "overrides", "unknown"):
        with pytest.raises(CatalogContractError, match=key):
            validate_encounter_profile({
                "encounter_id": "gate", "name": "Gate", "source_ref": MODULE,
                "difficulty": "standard",
                "enemies": [{"ref": "monster:test_goblin", "overrides": {key: 1}}],
            })
    with pytest.raises(CatalogContractError, match=r"enemies\[0\]\.overrides\.hp"):
        validate_encounter_profile({
            "encounter_id": "gate", "name": "Gate", "source_ref": MODULE,
            "difficulty": "standard",
            "enemies": [{"ref": "monster:test_goblin", "overrides": {"hp": None}}],
        })
    with pytest.raises(CatalogContractError, match="object"):
        validate_encounter_profile({
            "encounter_id": "gate", "name": "Gate", "source_ref": MODULE,
            "difficulty": "standard",
            "enemies": [{"ref": "monster:test_goblin", "overrides": ["hp"]}],
        })


# ---- catalog resolution: inheritance, base isolation, npc ------------------


def test_catalog_resolves_variant_and_preserves_variant_identity() -> None:
    base = _monster()
    variant = _variant(
        overrides={"hp": 14, "armor_class": 16},
        description="Chief text",
    )
    # Raw shape validation keeps base complete-looking fields untouched.
    raw_variant = validate_monster_profile(copy.deepcopy(variant), owner_source=MODULE)
    catalog = _catalog({"test_goblin": base, "goblin_chief": raw_variant})

    resolved = _resolved(catalog, "goblin_chief")
    assert resolved["profile_id"] == "goblin_chief"
    assert resolved["hp"] == 14 and resolved["armor_class"] == 16
    assert resolved["attacks"] == validate_monster_profile(_monster())["attacks"]
    assert resolved["name"] == "Test Goblin"  # name omitted: inherit base
    assert resolved["description"] == "Chief text"  # provided: replace
    # Variant provenance never inherits base's source_ref.
    assert resolved["source_ref"] is None
    assert "base" not in resolved and "overrides" not in resolved

    # Base record stays intact and independently addressable.
    still_base = _resolved(catalog, "test_goblin")
    assert still_base["hp"] == 7 and still_base["armor_class"] == 13
    assert still_base["profile_id"] == "test_goblin"
    # Nested copy isolation: mutating one resolved record cannot touch the other.
    still_base["attacks"][0]["name"] = "Mutated"
    assert _resolved(catalog, "goblin_chief")["attacks"][0]["name"] == "Scimitar"


def test_resolved_variant_is_a_snapshot_ready_complete_statblock() -> None:
    """D17 (V1 side): resolved records drop variant author fields and survive
    a JSON snapshot round-trip as an ordinary complete stat block."""

    variant = validate_monster_profile(
        _variant(overrides={"hp": 14, "armor_class": 16}),
        owner_source=MODULE,
    )
    catalog = _catalog({"test_goblin": _monster(), "goblin_chief": variant})
    resolved = _resolved(catalog, "goblin_chief")
    assert "base" not in resolved and "overrides" not in resolved
    snapshot = json.loads(json.dumps(resolved))
    assert snapshot == resolved
    # A frozen snapshot passes the ordinary full stat-block contract: an old
    # save carrying this snapshot does not depend on re-resolving base later.
    revalidated = validate_monster_profile(snapshot)
    assert revalidated["profile_id"] == "goblin_chief"
    assert revalidated["hp"] == 14 and revalidated["armor_class"] == 16


def test_variant_top_level_name_description_and_source_ref_replace_not_merge() -> None:
    base = _monster(
        profile_id="base", name="Base Name", description="Base desc",
        source_ref="core:srd",
    )
    raw = validate_monster_profile(
        _variant(
            profile_id="renamed", base="monster:base",
            name="Variant Name", description="", source_ref=MODULE,
        ),
        owner_source=MODULE,
    )
    catalog = _catalog({"base": base, "renamed": raw}, core=False)
    resolved = _resolved(catalog, "renamed")
    assert resolved["name"] == "Variant Name"
    assert resolved["description"] == ""
    assert resolved["source_ref"] == MODULE
    assert resolved["profile_id"] == "renamed"


def test_variant_chain_layers_overrides_and_inherits_name_description() -> None:
    core_base = _monster(
        profile_id="core_goblin", name="Core Goblin", description="Core desc",
        source_ref="core:srd",
        attacks=[
            {"id": "a", "name": "A", "damage": "1d4", "attack_bonus": 2},
            {"id": "b", "name": "B", "damage": "1d6", "attack_bonus": 3},
        ],
        speeds={"walk": 30, "fly": 60},
    )
    first = validate_monster_profile(
        _variant(
            profile_id="first",
            base={"source": "core:srd", "kind": "monster", "id": "core_goblin"},
            overrides={
                "hp": 9,
                "attacks": [{"id": "c", "name": "C", "damage": "1d8+1", "attack_bonus": 5}],
                "speeds": {"walk": 20},
            },
        ),
        owner_source=MODULE,
    )
    second = validate_monster_profile(
        _variant(
            profile_id="second", base="monster:first",
            overrides={"hp": 11, "senses": {"darkvision": 60}},
        ),
        owner_source=MODULE,
    )
    catalog = catalog_from_sources([
        (MODULE, {"monster": {"first": first, "second": second}}),
        ("core:srd", {"monster": {"core_goblin": core_base}}),
    ])
    resolved = _resolved(catalog, "second")
    assert resolved["profile_id"] == "second"
    assert resolved["hp"] == 11  # upper variant overrides lower
    assert resolved["name"] == "Core Goblin"  # inherited through the chain
    assert resolved["description"] == "Core desc"
    assert resolved["source_ref"] is None  # neither variant inherits core source_ref
    # Upper array/object replacements fully replace lower values (no residual "b"/"fly").
    assert [attack["id"] for attack in resolved["attacks"]] == ["c"]
    assert resolved["speeds"] == {"walk": 20}
    # Key absent from base may be added by a variant (new profile, not preset edit).
    assert resolved["senses"] == {"darkvision": 60}
    assert "senses" not in _resolved(catalog, "first")
    assert _resolved(catalog, "first")["hp"] == 9
    assert _resolved(catalog, "core_goblin", source="core:srd")["hp"] == 7


def test_npc_variant_resolves_with_statblock_identity() -> None:
    npc_base = _monster()
    npc_base.pop("profile_id")
    npc_base["statblock_id"] = "house_butler"
    raw_variant = validate_npc_statblock({
        "statblock_id": "butler_chief",
        "base": "npc_statblock:house_butler",
        "overrides": {"hp": 20},
    }, owner_source=MODULE)
    catalog = catalog_from_sources([
        (MODULE, {"npc_statblock": {
            "house_butler": validate_npc_statblock(npc_base, owner_source=MODULE),
            "butler_chief": raw_variant,
        }}),
    ])
    resolved = catalog.resolve(parse_content_ref(
        {"source": MODULE, "kind": "npc_statblock", "id": "butler_chief"},
        default_source=MODULE,
    ))
    assert resolved is not None
    assert resolved["statblock_id"] == "butler_chief"
    assert resolved["hp"] == 20
    assert "profile_id" not in resolved
    assert resolved["name"] == "Test Goblin"


# ---- catalog resolution failures -------------------------------------------


def test_bare_base_never_backtracks_to_core_but_explicit_core_does() -> None:
    core = _monster(profile_id="srd_goblin", name="SRD Goblin", source_ref="core:srd")
    bare_variant = validate_monster_profile(
        _variant(profile_id="bare", base="monster:srd_goblin", overrides={"hp": 5}),
        owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError, match="monster bare base"):
        catalog_from_sources([
            (MODULE, {"monster": {"bare": bare_variant}}),
            ("core:srd", {"monster": {"srd_goblin": core}}),
        ])
    explicit_variant = validate_monster_profile(
        _variant(
            profile_id="explicit",
            base={"source": "core:srd", "kind": "monster", "id": "srd_goblin"},
            overrides={"hp": 5},
        ),
        owner_source=MODULE,
    )
    catalog = catalog_from_sources([
        (MODULE, {"monster": {"explicit": explicit_variant}}),
        ("core:srd", {"monster": {"srd_goblin": core}}),
    ])
    assert _resolved(catalog, "explicit")["name"] == "SRD Goblin"
    assert _resolved(catalog, "explicit")["source_ref"] is None


def test_local_profile_wins_flat_view_while_explicit_core_resolves_core() -> None:
    module_goblin = _monster(profile_id="goblin", name="Module Goblin", source_ref=MODULE)
    core_goblin = _monster(profile_id="goblin", name="Core Goblin", source_ref="core:srd")
    catalog = catalog_from_sources([
        (MODULE, {"monster": {"goblin": module_goblin}}),
        ("core:srd", {"monster": {"goblin": core_goblin}}),
    ])
    assert catalog.records_for("monster")["goblin"]["name"] == "Module Goblin"
    explicit_core = parse_content_ref(
        {"source": "core:srd", "kind": "monster", "id": "goblin"},
        default_source=MODULE,
    )
    assert catalog.resolve(explicit_core)["name"] == "Core Goblin"


def test_variant_base_missing_target_or_missing_core_source_fails_closed() -> None:
    missing = validate_monster_profile(
        _variant(profile_id="missing", base="monster:does_not_exist"),
        owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError, match="monster missing base"):
        _catalog({"missing": missing}, core=False)

    core_variant = validate_monster_profile(
        _variant(
            profile_id="needs_core",
            base={"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
        ),
        owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError, match=r"source 'core:srd' is not available"):
        _catalog({"needs_core": core_variant}, core=False)


def test_variant_self_reference_and_cycle_are_rejected() -> None:
    self_ref = validate_monster_profile(
        _variant(profile_id="selfish", base="monster:selfish"),
        owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError, match="monster selfish base: self reference"):
        _catalog({"selfish": self_ref}, core=False)

    a = validate_monster_profile(
        _variant(profile_id="a", base="monster:b"), owner_source=MODULE,
    )
    b = validate_monster_profile(
        _variant(profile_id="b", base="monster:a"), owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError, match="monster a base: variant cycle"):
        _catalog({"a": a, "b": b}, core=False)


def test_variant_chain_depth_limit_is_eight() -> None:
    monsters: dict[str, dict] = {"base": _monster(profile_id="base")}
    previous = "base"
    for depth in range(1, 10):
        record_id = f"v{depth}"
        monsters[record_id] = validate_monster_profile(
            _variant(profile_id=record_id, base=f"monster:{previous}"),
            owner_source=MODULE,
        )
        previous = record_id
    # 9 variants → 8 hops: allowed.
    catalog = _catalog(monsters, core=False)
    assert _resolved(catalog, "v9")["profile_id"] == "v9"

    monsters["v10"] = validate_monster_profile(
        _variant(profile_id="v10", base="monster:v9"), owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError, match="monster v1 base: variant chain exceeds depth 8"):
        _catalog(monsters, core=False)


def test_merged_invalid_variant_reports_variant_override_location() -> None:
    base = _monster()
    hp_variant = validate_monster_profile(
        _variant(profile_id="frail", overrides={"hp": 0}), owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError) as excinfo:
        _catalog({"test_goblin": base, "frail": hp_variant}, core=False)
    message = str(excinfo.value)
    assert "monster frail overrides.hp" in message and "hp" in message

    bad_attacks = validate_monster_profile(
        _variant(
            profile_id="clumsy",
            overrides={"attacks": [
                {"id": "x", "name": "X", "damage": "99d99", "attack_bonus": 50},
            ]},
        ),
        owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError) as excinfo:
        _catalog({"test_goblin": base, "clumsy": bad_attacks}, core=False)
    message = str(excinfo.value)
    assert "monster clumsy overrides.attacks" in message

    bad_abilities = validate_monster_profile(
        _variant(profile_id="weak", overrides={"abilities": {"str": 10}}),
        owner_source=MODULE,
    )
    with pytest.raises(CatalogLoadError, match="monster weak overrides.abilities"):
        _catalog({"test_goblin": base, "weak": bad_abilities}, core=False)


# ---- core SRD monster source -----------------------------------------------


def test_core_srd_source_maps_every_catalog_entry_with_fixed_label() -> None:
    sources = core_content_sources()
    assert [label for label, _ in sources] == [CORE_SRD_LABEL]
    monsters = sources[0][1]["monster"]
    assert len(monsters) == 234
    payload = json.loads(SRD_MONSTER_CATALOG_PATH.read_text(encoding="utf-8"))
    assert set(monsters) == {entry["id"] for entry in payload["entries"]}
    sample = monsters["goblin-warrior"]
    assert sample["profile_id"] == "goblin-warrior"
    assert sample["source_ref"] == "core:srd"
    assert "id" not in sample
    for record in monsters.values():
        assert record["source_ref"] == CORE_SRD_LABEL
        assert record["profile_id"] == record["profile_id"].strip()


def test_runtime_content_catalog_exposes_core_srd_monsters() -> None:
    runtime = Dnd2024Runtime()
    from src.engine.game_instance import GameInstance

    instance = GameInstance(
        game_key=("test", "core-srd-catalog", "gm"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    catalog = runtime.content_catalog(instance)
    assert CORE_SRD_LABEL in [source.label for source in catalog.sources()]
    ref = parse_content_ref(
        {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
        default_source="",
    )
    resolved = catalog.resolve(ref)
    assert resolved is not None and resolved["profile_id"] == "goblin-warrior"
    assert resolved["source_ref"] == "core:srd"
    assert "goblin-warrior" in catalog.records_for("monster")


def test_module_variant_can_base_on_core_srd_in_catalog() -> None:
    variant = validate_monster_profile(
        _variant(
            profile_id="goblin_chief",
            base={"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
            overrides={"hp": 20, "armor_class": 16},
        ),
        owner_source=MODULE,
    )
    catalog = catalog_from_sources([
        (MODULE, {"monster": {"goblin_chief": variant}}),
        *core_content_sources(),
    ])
    resolved = _resolved(catalog, "goblin_chief")
    assert resolved["profile_id"] == "goblin_chief"
    assert resolved["hp"] == 20 and resolved["armor_class"] == 16
    assert resolved["name"] == "Goblin Warrior"
    assert resolved["attacks"]  # inherited from core SRD
    assert resolved["source_ref"] is None
    assert _resolved(catalog, "goblin-warrior", source="core:srd")["hp"] != 20


# ---- runtime isolation of broken sources -----------------------------------


def test_runtime_catalog_skips_broken_variant_source_and_keeps_healthy_ones() -> None:
    from src.rulesets.dnd2024.content.provider import DndContentCatalogProvider

    good_monster = validate_monster_profile(
        _monster(profile_id="good_goblin", source_ref="module:good"),
        owner_source="module:good",
    )
    a = validate_monster_profile(
        _variant(profile_id="a", base="monster:b"), owner_source="module:broken",
    )
    b = validate_monster_profile(
        _variant(profile_id="b", base="monster:a"), owner_source="module:broken",
    )
    provider = DndContentCatalogProvider(
        module_sources=lambda _instance: [
            ("module:broken", {"monster": {"a": a, "b": b}}),
            ("module:good", {"monster": {"good_goblin": good_monster}}),
        ],
    )

    catalog = provider.catalog_for(None)

    labels = [source.label for source in catalog.sources()]
    assert "module:good" in labels
    assert "module:broken" not in labels
    assert catalog.records_for("monster")["good_goblin"]["profile_id"] == "good_goblin"


def test_runtime_catalog_skips_source_with_invalid_raw_record(caplog) -> None:
    from src.rulesets.dnd2024.content.provider import DndContentCatalogProvider

    good_monster = validate_monster_profile(
        _monster(profile_id="good_goblin", source_ref="module:good"),
        owner_source="module:good",
    )
    provider = DndContentCatalogProvider(
        module_sources=lambda _instance: [
            ("module:bad", {"monster": {"broken": {"profile_id": "broken"}}}),
            ("module:good", {"monster": {"good_goblin": good_monster}}),
        ],
    )

    with caplog.at_level("WARNING"):
        catalog = provider.catalog_for(None)

    assert "module:good" in [source.label for source in catalog.sources()]
    assert "module:bad" not in [source.label for source in catalog.sources()]
    assert any("module:bad" in record.message for record in caplog.records)


def test_webui_module_catalog_isolates_invalid_source_multi_dir() -> None:
    from src.rulesets.dnd2024.content.catalog import CatalogSource
    from src.webui import content_sources

    good_monster = validate_monster_profile(
        _monster(profile_id="good_goblin", source_ref=MODULE),
        owner_source=MODULE,
    )
    # Same module label, two directories, but a duplicate canonical ref: the
    # runtime builder skips the offending source instead of crashing.
    first = CatalogSource(
        label=MODULE,
        records={
            ("monster", "good_goblin"): good_monster,
        },
    )
    duplicate = CatalogSource(
        label=MODULE,
        records={
            ("monster", "good_goblin"): copy.deepcopy(good_monster),
            ("monster", "extra"): validate_monster_profile(
                _monster(profile_id="extra"), owner_source=MODULE,
            ),
        },
    )

    catalog = content_sources.module_catalog([first, duplicate])

    assert CORE_SRD_LABEL in [source.label for source in catalog.sources()]
    assert catalog.records_for("monster")["good_goblin"]["profile_id"] == "good_goblin"


# ---- core source cache isolation -------------------------------------------


def test_core_content_sources_returns_isolated_copies() -> None:
    first = core_content_sources()
    first[0][1]["monster"]["goblin-warrior"]["hp"] = 9999
    second = core_content_sources()
    assert second[0][1]["monster"]["goblin-warrior"]["hp"] != 9999


def test_core_catalog_source_reuses_validated_cache_without_aliasing() -> None:
    from src.rulesets.dnd2024.content.catalog import core_catalog_sources

    first = core_catalog_sources()
    first[0].records[("monster", "goblin-warrior")]["hp"] = 9999
    second = core_catalog_sources()
    assert second[0].records[("monster", "goblin-warrior")]["hp"] != 9999
    assert len(second[0].records) == 234
