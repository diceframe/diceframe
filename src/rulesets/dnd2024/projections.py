"""D&D 2024 内容快照的共享只读投影。

战斗 / 探索引擎是**按请求重建**的（`check_mode_policy`、`available_intents`、
`gameplay_view` 都会新建一次），重建成本几乎全在这三个目录的深拷贝与校验上。
它们只依赖已装载的内容快照、构造后只读，所以放在
:meth:`LoadedRulesetBundle.derived` 上按快照复用：同一个 locale 的 bundle 只算一次。

放在这里而不是各自 `__post_init__` 里，是为了让两个引擎用同一把缓存 key——
分类目录（combat catalog）被战斗和探索共用，重复的 key 字面量迟早会漂移成
两份互不相干的缓存。

约定：这些对象送出去之后不得就地修改；也不要对已缓存投影的 bundle 原地改写
`entities`（测试需要改内容时用 `dataclasses.replace(bundle, ...)` 构造新快照）。
把行数据交给调用方的访问器必须继续返回拷贝（`Dnd2024SpellCatalog.get` /
`condition_definition` / `gm_appliable_conditions` 已如此）。
"""

from __future__ import annotations

from src.rulesets.bundle import LoadedRulesetBundle
from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.progression.catalog import Dnd2024ProgressionCatalog
from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
from src.rulesets.dnd2024.treasure import Dnd2024TreasureCatalog


_COMBAT_CATALOG = "dnd2024.combat_catalog"
_COMBAT_CATALOG_VALIDATED = "dnd2024.combat_catalog.validated"
_SPELL_CATALOG = "dnd2024.spell_catalog"
_PROGRESSION_CATALOG = "dnd2024.progression_catalog"
_CLASS_FEATURES = "dnd2024.class_features"
_TREASURE_CATALOG = "dnd2024.treasure_catalog"


def combat_catalog(
    bundle: LoadedRulesetBundle, *, validated: bool,
) -> Dnd2024CombatCatalog:
    """物品/武器/法术效果目录；``validated`` 是装载边界的校验差异，需分表缓存。"""

    return bundle.derived(
        _COMBAT_CATALOG_VALIDATED if validated else _COMBAT_CATALOG,
        lambda: Dnd2024CombatCatalog.from_bundle(
            bundle, validate_items=not validated,
        ),
    )


def spell_catalog(bundle: LoadedRulesetBundle) -> Dnd2024SpellCatalog:
    return bundle.derived(
        _SPELL_CATALOG, lambda: Dnd2024SpellCatalog.from_bundle(bundle),
    )


def progression_catalog(bundle: LoadedRulesetBundle) -> Dnd2024ProgressionCatalog:
    return bundle.derived(
        _PROGRESSION_CATALOG, lambda: Dnd2024ProgressionCatalog.from_bundle(bundle),
    )


def class_features(bundle: LoadedRulesetBundle) -> Dnd2024ClassFeatureResolver:
    return bundle.derived(
        _CLASS_FEATURES, lambda: Dnd2024ClassFeatureResolver(bundle),
    )


def treasure_catalog(bundle: LoadedRulesetBundle) -> Dnd2024TreasureCatalog:
    return bundle.derived(
        _TREASURE_CATALOG, lambda: Dnd2024TreasureCatalog.from_bundle(bundle),
    )


__all__ = [
    "class_features",
    "combat_catalog",
    "progression_catalog",
    "spell_catalog",
    "treasure_catalog",
]