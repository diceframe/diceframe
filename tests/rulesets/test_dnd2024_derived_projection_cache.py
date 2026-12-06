"""Bundle 级派生投影缓存：读路径不再每次请求重拷整份规则内容。

`/check-modes`、`/available-actions` 这类轮询会为每个请求重建战斗/探索引擎。
引擎的三个目录（combat catalog / spell catalog / feature resolver）只从内容快照
派生、构造后只读，所以按 bundle 复用；这些测试锁住"复用"与"复用不会把调用方
的改动带进缓存"两条性质。
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from src.rulesets.bundle import LoadedRulesetBundle, RulesetBundleLoader
from src.rulesets.dnd2024.combat.engine import Dnd2024CombatEngine
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection


BUNDLES_DIR = Path(__file__).resolve().parents[2] / "templates" / "rulesets"


def _bundle() -> LoadedRulesetBundle:
    return RulesetBundleLoader(BUNDLES_DIR).load("dnd2024_srd", "")


def _combat(bundle: LoadedRulesetBundle, *, validated: bool = True) -> Dnd2024CombatEngine:
    return Dnd2024CombatEngine(bundle, bundle_validated=validated)


def _exploration(
    bundle: LoadedRulesetBundle, *, validated: bool = True,
) -> Dnd2024ExplorationEngine:
    return Dnd2024ExplorationEngine(bundle, bundle_validated=validated)


# ------------------------------------------------------------------ 复用

def test_derived_value_is_computed_once_per_key() -> None:
    bundle = _bundle()
    calls: list[str] = []

    def factory() -> object:
        calls.append("built")
        return object()

    first = bundle.derived("probe", factory)
    second = bundle.derived("probe", factory)

    assert first is second
    assert calls == ["built"]
    assert bundle.derived("other", lambda: None) is None
    assert bundle.derived("other", lambda: object()) is None


def test_rebuilding_the_combat_engine_reuses_bundle_catalogs() -> None:
    bundle = _bundle()
    first = _combat(bundle)
    second = _combat(bundle)

    assert first.catalog is second.catalog
    assert first.spells is second.spells
    assert first.features is second.features


def test_exploration_and_combat_engines_share_one_projection() -> None:
    bundle = _bundle()
    combat = _combat(bundle)
    exploration = _exploration(bundle)

    assert exploration.catalog is combat.catalog
    assert exploration.spells is combat.spells
    assert exploration.features is combat.features
    assert _exploration(bundle).treasure is exploration.treasure


def test_item_validation_variant_keeps_its_own_catalog() -> None:
    """``validate_items`` 是装载边界的差异，不能共享同一个结果对象。"""

    bundle = _bundle()
    validated = _combat(bundle, validated=True)
    unvalidated = _combat(bundle, validated=False)

    assert validated.catalog is not unvalidated.catalog


def test_each_locale_bundle_keeps_its_own_projection() -> None:
    runtime = Dnd2024Runtime()
    chinese = runtime.load_bundle("")
    english = runtime.load_bundle("en")

    assert chinese is not english
    assert _combat(chinese).catalog is not _combat(english).catalog
    assert _combat(chinese).spells.labels != _combat(english).spells.labels


def test_engine_rebuild_is_cheap_after_the_first_projection() -> None:
    """回归：轮询路径曾为每次请求重拷整份实体图（约 20ms/次）。"""

    import time

    bundle = _bundle()
    _combat(bundle)
    started = time.perf_counter()
    for _ in range(50):
        _combat(bundle)
    elapsed = time.perf_counter() - started
    # 复用后每次只是 dataclass 包装；阈值宽松到不会在慢机器上抖动，但仍能
    # 拦住"退回每次重拷目录"的回归。
    assert elapsed < 0.5, f"50 次引擎重建耗时 {elapsed:.2f}s"


# ------------------------------------------------------- 缓存不被调用方污染

def test_spell_rows_handed_out_are_copies() -> None:
    bundle = _bundle()
    engine = _combat(bundle)
    spell_ref = sorted(engine.spells.spells)[0]

    row = engine.spells.get(f"spell:{spell_ref}")
    assert row is not None
    row["level"] = 99

    again = _combat(bundle).spells.get(f"spell:{spell_ref}")
    assert again is not None
    assert again["level"] != 99


def test_condition_definitions_handed_out_are_copies() -> None:
    bundle = _bundle()
    engine = _combat(bundle)
    condition_id = sorted(engine.catalog.gm_appliable_conditions())[0]

    definition = engine.catalog.condition_definition(condition_id)
    assert definition is not None
    definition["effects"]["poisoned_by_test"] = True

    again = _combat(bundle).catalog.condition_definition(condition_id)
    assert again is not None
    assert "poisoned_by_test" not in again["effects"]


def test_gm_appliable_conditions_handed_out_are_copies() -> None:
    bundle = _bundle()
    engine = _combat(bundle)
    conditions = engine.catalog.gm_appliable_conditions()
    condition_id = sorted(conditions)[0]

    conditions[condition_id]["mutated_by_test"] = True

    again = _combat(bundle).catalog.gm_appliable_conditions()
    assert "mutated_by_test" not in again[condition_id]


def test_spell_selection_reuses_bundle_projections() -> None:
    bundle = _bundle()
    combat = _combat(bundle)
    first = Dnd2024SpellSelection(bundle)
    second = Dnd2024SpellSelection(bundle)

    assert first.catalog is combat.spells
    assert first.features is combat.features
    assert first.progression is second.progression


def test_replace_bundle_starts_with_an_empty_derived_cache() -> None:
    bundle = _bundle()
    first = _combat(bundle)
    cloned = replace(bundle, entities=deepcopy(bundle.entities))

    second = _combat(cloned)

    assert second.catalog is not first.catalog
    assert second.spells is not first.spells
    assert second.features is not first.features


def test_reused_projection_still_matches_a_fresh_load() -> None:
    """复用不改变数据：同一 locale 的第二个快照算出同一份投影内容。"""

    first_bundle = _bundle()
    second_bundle = _bundle()
    reused = _combat(first_bundle)
    fresh = _combat(second_bundle)

    assert set(reused.spells.spells) == set(fresh.spells.spells)
    assert reused.spells.labels == fresh.spells.labels
    assert reused.catalog.weapons == fresh.catalog.weapons
    assert deepcopy(reused.catalog.labels) == deepcopy(fresh.catalog.labels)