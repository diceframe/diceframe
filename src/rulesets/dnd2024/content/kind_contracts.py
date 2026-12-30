"""D&D 2024 kind-contract descriptors (C0).

Supported native catalog kinds describe their top-level authoring
surface from the same constants and validators the content contracts use; the
remaining D&D catalog kinds are ``declared_only`` placeholders (no schema, no
validator) so authors can tell "listed in the vocabulary" from "consumed by
the engine".  ``base`` / ``overrides`` are the V1 variant author fields: they
are part of the monster/npc top-level record keys (never part of
``STATBLOCK_PROFILE_KEYS``) and those kinds carry an explicit
``VariantSchema`` describing the alternate minimal variant shape, so a schema
description never claims variant records must be complete stat blocks.

Importing this module registers the descriptors in the neutral default registry
(``src.content_modules.kind_contracts``); it never changes validation or
routing behaviour.
"""

from __future__ import annotations

from typing import Any

from src.content_modules.kind_contracts import (
    CompositionPolicy,
    DEFAULT_REGISTRY,
    KindContract,
    KindContractRegistry,
    VariantSchema,
)
from src.rulesets.dnd2024.content.contracts import (
    BACKGROUND_PROTOTYPE_KEYS,
    BACKGROUND_PROTOTYPE_REQUIRED,
    CLASS_FEATURE_PROTOTYPE_KEYS,
    CLASS_FEATURE_PROTOTYPE_REQUIRED,
    CLASS_PROTOTYPE_KEYS,
    CLASS_PROTOTYPE_REQUIRED,
    FEAT_PROTOTYPE_KEYS,
    FEAT_PROTOTYPE_REQUIRED,
    SPECIES_PROTOTYPE_KEYS,
    SPECIES_PROTOTYPE_REQUIRED,
    SPELL_RECORD_KEYS,
    SPELL_REQUIRED_KEYS,
    SPELL_SCHOOLS,
    SUBCLASS_PROTOTYPE_KEYS,
    SUBCLASS_PROTOTYPE_REQUIRED,
    validate_background_prototype,
    validate_class_feature_prototype,
    validate_class_prototype,
    validate_feat_prototype,
    validate_species_prototype,
    validate_subclass_prototype,
    validate_spell_record,
    ENCOUNTER_DIFFICULTIES,
    ENCOUNTER_PROFILE_KEYS,
    EVENT_TABLE_RECORD_KEYS,
    ITEM_CATEGORIES,
    build_variant_statblock,
    ITEM_RECORD_KEYS,
    validate_encounter_profile,
    validate_event_table,
    validate_item_record,
    validate_monster_profile,
    validate_npc_statblock,
)
from src.rulesets.dnd2024.statblock_schema import (
    CREATURE_TYPES,
    STATBLOCK_OVERRIDE_KEYS,
    STATBLOCK_PROFILE_KEYS,
    VARIANT_AUTHOR_KEYS,
)

DND2024_OWNER_RUNTIME = "core:dnd2024"

# Vocabulary kinds with no record contract yet: listed so authors see them, but
# they carry no keys, no validator and no schema.
_DECLARED_ONLY_KINDS = (
    "class_extension",
    "feature",
    "hazard",
    "reward",
    "trap",
)

_MONSTER_KEYS = tuple(sorted(set(STATBLOCK_PROFILE_KEYS) | set(VARIANT_AUTHOR_KEYS)))
_NPC_KEYS = tuple(
    sorted(
        (set(STATBLOCK_PROFILE_KEYS) - {"profile_id"})
        | {"statblock_id"}
        | set(VARIANT_AUTHOR_KEYS)
    )
)
# Variant records are minimal: identity + optional name/description/source_ref
# plus the author fields.  Mechanical fields only appear under ``overrides``.
_MONSTER_VARIANT_KEYS = tuple(
    sorted({
        "profile_id", "name", "description", "source_ref",
        *VARIANT_AUTHOR_KEYS,
    })
)
_NPC_VARIANT_KEYS = tuple(
    sorted({
        "statblock_id", "name", "description", "source_ref",
        *VARIANT_AUTHOR_KEYS,
    })
)
_OVERRIDE_KEYS = tuple(sorted(STATBLOCK_OVERRIDE_KEYS))
_CREATURE_TYPE_ENUM = tuple(sorted(CREATURE_TYPES))
_ITEM_CATEGORY_ENUM = tuple(sorted(ITEM_CATEGORIES))
_ENCOUNTER_DIFFICULTY_ENUM = tuple(sorted(ENCOUNTER_DIFFICULTIES))


def _patch_policy(
    kind: str,
    fields: tuple[str, ...],
    author_validator: Any = None,
) -> CompositionPolicy:
    def _variant_builder(base: dict, variant: dict, _kind: str = kind) -> dict:
        return build_variant_statblock(base, variant, kind=_kind)

    is_statblock = kind in {"monster", "npc_statblock"}
    return CompositionPolicy(
        patch_fields=tuple(sorted(set(fields))),
        patch_operations=("set", "unset"),
        variant_builder=_variant_builder if is_statblock else None,
        variant_author_validator=author_validator if is_statblock else None,
    )


_STATBLOCK_PATCH_FIELDS = tuple(sorted(set(STATBLOCK_OVERRIDE_KEYS) | {"name", "description"}))


def _proto_patch_policy(keys: tuple[str, ...], id_field: str) -> CompositionPolicy:
    immutable = {id_field, "source_ref", "class_ref"}
    return CompositionPolicy(
        patch_fields=tuple(key for key in sorted(keys) if key not in immutable),
        patch_operations=("set", "unset"),
        allow_tombstone=False,
    )

_SUPPORTED_CONTRACTS: tuple[KindContract, ...] = (
    KindContract(
        kind="monster",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="profile_id",
        keys=_MONSTER_KEYS,
        required_keys=("profile_id", "name", "abilities"),
        enums=(("creature_type", _CREATURE_TYPE_ENUM),),
        base_allowed=True,
        variant=VariantSchema(
            allowed_keys=_MONSTER_VARIANT_KEYS,
            required_keys=("profile_id", "base"),
            override_keys=_OVERRIDE_KEYS,
        ),
        validator=validate_monster_profile,
        composition=_patch_policy("monster", _STATBLOCK_PATCH_FIELDS, validate_monster_profile),
    ),
    KindContract(
        kind="npc_statblock",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="statblock_id",
        keys=_NPC_KEYS,
        required_keys=("statblock_id", "name", "abilities"),
        enums=(("creature_type", _CREATURE_TYPE_ENUM),),
        base_allowed=True,
        variant=VariantSchema(
            allowed_keys=_NPC_VARIANT_KEYS,
            required_keys=("statblock_id", "base"),
            override_keys=_OVERRIDE_KEYS,
        ),
        validator=validate_npc_statblock,
        composition=_patch_policy("npc_statblock", _STATBLOCK_PATCH_FIELDS, validate_npc_statblock),
    ),
    KindContract(
        kind="item",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="item_id",
        keys=tuple(sorted(ITEM_RECORD_KEYS)),
        required_keys=("item_id", "name", "category"),
        enums=(("category", _ITEM_CATEGORY_ENUM),),
        validator=validate_item_record,
        composition=_patch_policy(
            "item", tuple(key for key in ITEM_RECORD_KEYS if key not in {"item_id", "source_ref"}),
        ),
    ),
    KindContract(
        kind="encounter_profile",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="encounter_id",
        keys=tuple(sorted(ENCOUNTER_PROFILE_KEYS)),
        required_keys=("encounter_id", "name", "difficulty", "enemies"),
        enums=(("difficulty", _ENCOUNTER_DIFFICULTY_ENUM),),
        validator=validate_encounter_profile,
        composition=_patch_policy(
            "encounter_profile",
            tuple(key for key in ENCOUNTER_PROFILE_KEYS if key not in {"encounter_id", "source_ref"}),
        ),
    ),
    KindContract(
        kind="event_table",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="event_id",
        keys=tuple(sorted(EVENT_TABLE_RECORD_KEYS)),
        required_keys=("event_id", "environments"),
        validator=validate_event_table,
        composition=_patch_policy(
            "event_table",
            tuple(key for key in EVENT_TABLE_RECORD_KEYS if key not in {"event_id", "source_ref"}),
        ),
    ),
    KindContract(
        kind="spell",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="id",
        keys=SPELL_RECORD_KEYS,
        required_keys=SPELL_REQUIRED_KEYS,
        enums=(("school", SPELL_SCHOOLS),),
        validator=validate_spell_record,
        composition=CompositionPolicy(
            patch_fields=tuple(key for key in SPELL_RECORD_KEYS if key not in {"id", "source_ref"}),
            patch_operations=("set", "unset"),
        ),
    ),
    KindContract(
        kind="class",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="id",
        keys=CLASS_PROTOTYPE_KEYS,
        required_keys=CLASS_PROTOTYPE_REQUIRED,
        validator=validate_class_prototype,
        composition=_proto_patch_policy(CLASS_PROTOTYPE_KEYS, "id"),
    ),
    KindContract(
        kind="subclass",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="subclass_id",
        keys=SUBCLASS_PROTOTYPE_KEYS,
        required_keys=SUBCLASS_PROTOTYPE_REQUIRED,
        validator=validate_subclass_prototype,
        ref_fields=("class_ref",),
        composition=_proto_patch_policy(SUBCLASS_PROTOTYPE_KEYS, "subclass_id"),
    ),
    KindContract(
        kind="class_feature",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="prototype_id",
        keys=CLASS_FEATURE_PROTOTYPE_KEYS,
        required_keys=CLASS_FEATURE_PROTOTYPE_REQUIRED,
        validator=validate_class_feature_prototype,
        ref_fields=("class_ref",),
        composition=_proto_patch_policy(CLASS_FEATURE_PROTOTYPE_KEYS, "prototype_id"),
    ),
    KindContract(
        kind="feat",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="id",
        keys=FEAT_PROTOTYPE_KEYS,
        required_keys=FEAT_PROTOTYPE_REQUIRED,
        validator=validate_feat_prototype,
        composition=_proto_patch_policy(FEAT_PROTOTYPE_KEYS, "id"),
    ),
    KindContract(
        kind="species",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="id",
        keys=SPECIES_PROTOTYPE_KEYS,
        required_keys=SPECIES_PROTOTYPE_REQUIRED,
        validator=validate_species_prototype,
        composition=_proto_patch_policy(SPECIES_PROTOTYPE_KEYS, "id"),
    ),
    KindContract(
        kind="background",
        owner_runtime=DND2024_OWNER_RUNTIME,
        record_id_field="id",
        keys=BACKGROUND_PROTOTYPE_KEYS,
        required_keys=BACKGROUND_PROTOTYPE_REQUIRED,
        validator=validate_background_prototype,
        composition=_proto_patch_policy(BACKGROUND_PROTOTYPE_KEYS, "id"),
    ),
)

DND2024_KIND_CONTRACTS: tuple[KindContract, ...] = tuple(
    sorted(
        [
            *_SUPPORTED_CONTRACTS,
            *(
                KindContract(
                    kind=kind,
                    owner_runtime=DND2024_OWNER_RUNTIME,
                    support_level="declared_only",
                )
                for kind in _DECLARED_ONLY_KINDS
            ),
        ],
        key=lambda contract: contract.kind,
    )
)


def register(registry: KindContractRegistry | None = None) -> tuple[KindContract, ...]:
    """Register the D&D 2024 descriptors (idempotent for an identical table)."""

    target = DEFAULT_REGISTRY if registry is None else registry
    registered: list[KindContract] = []
    for contract in DND2024_KIND_CONTRACTS:
        try:
            existing = target.lookup(contract.kind, owner_runtime=contract.owner_runtime)
        except KeyError:
            target.register(contract)
            registered.append(contract)
            continue
        if existing != contract:
            raise ValueError(
                "conflicting kind contract already registered: "
                f"{contract.owner_runtime}:{contract.kind}"
            )
        registered.append(existing)
    return tuple(registered)


register()

__all__ = [
    "DND2024_KIND_CONTRACTS",
    "DND2024_OWNER_RUNTIME",
    "register",
]
