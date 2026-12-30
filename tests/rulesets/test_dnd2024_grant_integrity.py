"""Grants that name nothing: the reverse direction of class feature integrity.

``validate_owner_grant`` walks declaration -> grant.  Nothing owned grant ->
declaration, and the resolver cannot notice on its own: ``_key_for_grant``
returns ``None`` for an id no catalog declares and the caller drops it, so a
character reaching that level gains nothing while the sheet still lists the
feature.  No error, no log, no failing test -- six subclass grants were in
exactly that state until the catalog declared them (``supreme_sneak``,
``elemental_affinity``, ``dragon_companion``, ``potent_cantrip``,
``sculpt_spells``, ``empowered_evocation``).

Three things are pinned here.  The check raises on an unresolvable grant; the
class-owner shape that predates owner scoping stays legal (``fleet_step`` is
declared as ``class:monk`` and granted by a monk subclass); and the resolver
actually calls the check.  The last one matters most: a unit test on the check
alone stays green if the call site is deleted, which is how a gate turns into
decoration.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from src.rulesets.dnd2024.features.errors import ClassFeatureError
from src.rulesets.dnd2024.features.grant_integrity import (
    validate_subclass_grants_resolve,
)
from src.rulesets.dnd2024.features.models import Dnd2024ClassFeatureCatalog
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.progression.catalog import Dnd2024ProgressionCatalog
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

# SRD 5.2 / 5.2.1 has one subclass per class: 12 subclasses, 58 feature grants.
SUBCLASS_GRANTS = 58


def _progression(rows: Any) -> Any:
    """A progression catalog shaped like ``Dnd2024ProgressionCatalog``."""

    return SimpleNamespace(subclasses=rows)


def test_a_grant_with_no_declaration_fails_closed() -> None:
    declarations = [SimpleNamespace(id="fast_hands", owner="subclass:thief")]
    progression = _progression({
        "thief": {
            "id": "thief",
            "class_ref": "class:rogue",
            "feature_ids_by_level": {"3": ["fast_hands"], "9": ["supreme_sneak"]},
        },
    })

    with pytest.raises(ClassFeatureError) as excinfo:
        validate_subclass_grants_resolve(declarations, progression)

    message = str(excinfo.value)
    # 三样都要能定位：谁授予、第几级、缺的是哪个 id。
    assert "supreme_sneak" in message
    assert "level 9" in message
    assert "thief" in message
    assert "not declared at all" in message


def test_a_declaration_under_a_foreign_owner_names_that_owner() -> None:
    declarations = [SimpleNamespace(id="fast_hands", owner="subclass:assassin")]
    progression = _progression({
        "thief": {
            "id": "thief",
            "class_ref": "class:rogue",
            "feature_ids_by_level": {"3": ["fast_hands"]},
        },
    })

    with pytest.raises(ClassFeatureError) as excinfo:
        validate_subclass_grants_resolve(declarations, progression)

    assert "declared only by ['subclass:assassin']" in str(excinfo.value)


def test_a_declaration_under_the_class_owner_still_resolves() -> None:
    # fleet_step 是 owner 作用域出现之前的形状：声明在 class:monk 下，由武僧
    # 子职在第 11 级授予。只认 subclass: owner 会把它误判成悬空引用。
    declarations = [SimpleNamespace(id="fleet_step", owner="class:monk")]
    progression = _progression({
        "warrior_of_the_open_hand": {
            "id": "warrior_of_the_open_hand",
            "class_ref": "class:monk",
            "feature_ids_by_level": {"11": ["fleet_step"]},
        },
    })

    assert validate_subclass_grants_resolve(declarations, progression) == 1


def test_the_real_catalog_covers_every_subclass_grant() -> None:
    bundle = Dnd2024Runtime().load_bundle("en")
    catalog = Dnd2024ClassFeatureCatalog.from_bundle(bundle)
    progression = Dnd2024ProgressionCatalog.from_bundle(bundle)
    expected = sum(
        len(feature_ids)
        for subclass in progression.subclasses.values()
        for feature_ids in subclass["feature_ids_by_level"].values()
    )

    checked = validate_subclass_grants_resolve(
        catalog.features_by_key.values(), progression,
    )

    # 计数相等才能排除"走了一半表"：只看"没抛异常"的话，遍历空表也算通过。
    assert checked == expected == SUBCLASS_GRANTS


def test_the_resolver_rejects_an_undeclared_subclass_grant() -> None:
    bundle = Dnd2024Runtime().load_bundle("en")
    entities = deepcopy(bundle.entities)
    subclasses = entities["subclass_catalog"]["srd_subclasses"]["subclasses"]
    by_level = subclasses["rogue"]["feature_ids_by_level"]
    level_key = next(
        key for key, feature_ids in by_level.items() if "supreme_sneak" in feature_ids
    )
    # 保留原有那条授予：删掉它的报错来自正向检查（"has no grant"），验不到这条。
    by_level[level_key] = [*by_level[level_key], "ghost_feature"]

    # 不改缓存内的 bundle：复制实体图再 replace，派生缓存也是新的一份。
    patched = replace(bundle, entities=entities)
    with pytest.raises(ClassFeatureError, match="ghost_feature"):
        Dnd2024ClassFeatureResolver(patched)
