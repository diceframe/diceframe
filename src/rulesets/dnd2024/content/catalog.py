"""D&D module content catalog loader (DNDMOD-01, 母方案 §10/§29/§111).

把多个来源的 D&D catalog 数据装载为一个 **source-aware** 的内容目录：

```text
core SRD bundle          （templates/rulesets/dnd2024_srd 之类）
module ruleset catalogs  （content-pack 声明的 packs/dnd2024/*）
adventure local catalog  （Adventure Bundle 自带内容）
```

硬规则（母方案 §10）：

- **source-aware**：每条记录归属其来源；同一 canonical ref
  （source|kind|id）在装载期重复 = 校验错误（不静默覆盖）；
- **跨来源同名允许**：引用带 source，天然不歧义；
- 解析经 MOD-05 的 ``ContentRefChain``：adventure-local → module → core
  优先序由调用方按序给出，显式引用直接定位；
- 所有记录经 DNDMOD-00 契约校验（fail closed），坏记录让整个来源装载失败。
"""

from __future__ import annotations

import copy
from functools import lru_cache
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from src.content_modules.refs import ContentRef, ContentRefChain, parse_content_ref
from src.rulesets.bundle import LoadedRulesetBundle, RulesetBundleLoader
from src.rulesets.dnd2024.character.species import validate_species_declarations
from src.rulesets.dnd2024.features.feat_models import load_feat_definitions
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.progression.catalog import Dnd2024ProgressionCatalog
from src.rulesets.dnd2024.content.growth_compose import (
    build_growth_entities,
    core_growth_records,
    growth_grouped_from_sources,
)
from src.rulesets.dnd2024.content.contracts import (
    CATALOG_KINDS,
    GROWTH_KINDS,
    CatalogContractError,
    apply_encounter_overrides,
    build_core_spell_records,
    build_variant_statblock,
    validate_background_prototype,
    validate_class_feature_prototype,
    validate_class_prototype,
    validate_encounter_profile,
    validate_event_table,
    validate_feat_prototype,
    validate_item_record,
    validate_monster_profile,
    validate_npc_statblock,
    validate_species_prototype,
    validate_spell_record,
    validate_subclass_prototype,
)

logger = logging.getLogger(__name__)

VARIANT_KINDS = ("monster", "npc_statblock")
_SOURCE_AWARE_KINDS = frozenset({"spell", *GROWTH_KINDS})
MAX_VARIANT_CHAIN_DEPTH = 8
_SRD_RULESETS_DIR = Path(__file__).resolve().parents[4] / "templates" / "rulesets"

_VALIDATORS = {
    "monster": validate_monster_profile,
    "npc_statblock": validate_npc_statblock,
    "item": validate_item_record,
    "encounter_profile": validate_encounter_profile,
    "event_table": validate_event_table,
    "spell": validate_spell_record,
    "class": validate_class_prototype,
    "subclass": validate_subclass_prototype,
    "class_feature": validate_class_feature_prototype,
    "feat": validate_feat_prototype,
    "species": validate_species_prototype,
    "background": validate_background_prototype,
}

_RECORD_ID_FIELDS = {
    "monster": "profile_id",
    "npc_statblock": "statblock_id",
    "item": "item_id",
    "encounter_profile": "encounter_id",
    "event_table": "event_id",
    "spell": "id",
    "class": "id",
    "subclass": "subclass_id",
    "class_feature": "prototype_id",
    "feat": "id",
    "species": "id",
    "background": "id",
}


class CatalogLoadError(ValueError):
    """A catalog source is invalid: fail closed (whole source rejected)."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class CatalogSource:
    """One loaded catalog source: label + records keyed (kind, id)."""

    label: str
    records: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)

    def lookup(self, kind: str, record_id: str) -> dict[str, Any] | None:
        return self.records.get((kind, record_id))


def _run_validator(
    kind: str, record: Any, *, owner_source: str = "",
) -> dict[str, Any]:
    """Validate one raw record; stat-block validators receive the owning label."""

    validator = _VALIDATORS[kind]
    if kind in VARIANT_KINDS or kind in _SOURCE_AWARE_KINDS:
        return validator(record, owner_source=owner_source)
    return validator(record)


def load_catalog_dir(path: Path, *, source_label: str) -> CatalogSource:
    """Load one catalog directory (``*.json``, each record self-describing)."""

    root = Path(path)
    records: dict[tuple[str, str], dict[str, Any]] = {}
    if not root.is_dir():
        raise CatalogLoadError(
            f"catalog source is not a directory: {source_label}",
            code="catalog_source_not_directory",
        )
    for json_path in sorted(root.rglob("*.json")):
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CatalogLoadError(
                f"catalog JSON invalid: {json_path.name}: {exc}",
                code="catalog_json_invalid",
            ) from exc
        entries = payload if isinstance(payload, list) else [payload]
        for entry in entries:
            if not isinstance(entry, dict):
                raise CatalogLoadError(
                    f"catalog entry must be an object: {json_path.name}",
                    code="catalog_entry_not_object",
                )
            entry = dict(entry)
            kind = str(entry.pop("kind", "") or "")
            if kind not in _VALIDATORS:
                raise CatalogLoadError(
                    f"catalog entry kind is invalid: {kind!r} ({json_path.name})",
                    code="catalog_entry_kind_invalid",
                )
            try:
                validated = _run_validator(kind, entry, owner_source=source_label)
            except CatalogContractError as exc:
                raise CatalogLoadError(
                    f"catalog record invalid ({json_path.name}): {exc}",
                    code=exc.code,
                ) from exc
            record_id = str(validated[_RECORD_ID_FIELDS[kind]])
            key = (kind, record_id)
            if key in records:
                # 母方案 §10：same source+kind+id duplicate → validation error。
                raise CatalogLoadError(
                    f"catalog duplicate ref in {source_label}: {kind}:{record_id}",
                    code="catalog_duplicate_ref",
                )
            records[key] = validated
    return CatalogSource(label=source_label, records=records)


def validate_catalog_record(
    kind: str, record: Any, *, owner_source: str = "",
) -> dict[str, Any]:
    """Validate one in-memory catalog record of ``kind`` (fail closed).

    FIX-03 §5.1：adventure-local 内容要作为链首来源时，必须过与模块目录同一套
    契约校验；不合契约的实体（v1 bundle 信封形状）由调用方跳过。
    """

    validator = _VALIDATORS.get(kind)
    if validator is None:
        raise CatalogLoadError(
            f"unknown catalog kind: {kind!r}",
            code="catalog_entry_kind_invalid",
        )
    if not isinstance(record, Mapping):
        raise CatalogLoadError(
            f"catalog entry must be an object: {kind}",
            code="catalog_entry_not_object",
        )
    payload = {key: value for key, value in record.items() if key != "kind"}
    return _run_validator(kind, payload, owner_source=owner_source)


def _is_variant_record(record: Any) -> bool:
    return isinstance(record, dict) and (
        "base" in record or "overrides" in record
    )


def _group_sources(
    sources: Sequence[CatalogSource],
) -> dict[str, list[CatalogSource]]:
    by_label: dict[str, list[CatalogSource]] = {}
    for source in sources:
        by_label.setdefault(source.label, []).append(source)
    return by_label


def _resolve_one_source(
    source: CatalogSource,
    *,
    by_label: Mapping[str, Sequence[CatalogSource]],
) -> CatalogSource:
    """Resolve every stat-block variant inside one catalog source."""

    available_labels = set(by_label)

    def lookup_raw(source_label: str, kind: str, record_id: str) -> dict[str, Any] | None:
        for candidate in by_label.get(source_label, ()):
            record = candidate.records.get((kind, record_id))
            if record is not None:
                return record
        return None

    def resolve_variant(
        source_label: str,
        kind: str,
        record_id: str,
        *,
        stack: tuple[tuple[str, str, str], ...],
        depth: int,
    ) -> dict[str, Any]:
        key = (source_label, kind, record_id)
        if depth > MAX_VARIANT_CHAIN_DEPTH:
            raise CatalogLoadError(
                f"{kind} {record_id} base: variant chain exceeds depth "
                f"{MAX_VARIANT_CHAIN_DEPTH}",
                code="variant_chain_too_deep",
            )
        if key in stack:
            chain = " -> ".join(f"{item[1]}:{item[2]}" for item in (*stack, key))
            raise CatalogLoadError(
                f"{kind} {record_id} base: variant cycle: {chain}",
                code="variant_cycle",
            )
        # 缓存只用于同一根链内已算出的结果；链深不能因缓存命中而绕过检查，
        # 因此缓存不短路递归——每次解析按当前根重新数 base 跳数。
        raw = lookup_raw(source_label, kind, record_id)
        if raw is None:  # pragma: no cover - callers always pass a loaded key
            raise CatalogLoadError(
                f"{kind} {record_id}: catalog record disappeared",
                code="catalog_record_missing",
            )
        base = raw.get("base") if isinstance(raw, dict) else None
        if isinstance(base, str):
            base_kind, _, base_id = base.partition(":")
            base_source = source_label
        else:
            base_ref = base if isinstance(base, dict) else {}
            base_kind = str(base_ref.get("kind") or kind)
            base_id = str(base_ref.get("id") or "")
            base_source = str(base_ref.get("source") or source_label)
        if base_source == source_label and base_kind == kind and base_id == record_id:
            raise CatalogLoadError(
                f"{kind} {record_id} base: self reference",
                code="variant_self_reference",
            )
        if base_source not in available_labels:
            raise CatalogLoadError(
                f"{kind} {record_id} base: source {base_source!r} is not available",
                code="variant_base_source_missing",
            )
        base_raw = lookup_raw(base_source, base_kind, base_id)
        if base_raw is None:
            raise CatalogLoadError(
                f"{kind} {record_id} base: unresolved {base_kind}:{base_id} "
                f"in source {base_source!r}",
                code="variant_base_unresolved",
            )
        if _is_variant_record(base_raw):
            base_resolved = resolve_variant(
                base_source, base_kind, base_id,
                stack=(*stack, key), depth=depth + 1,
            )
        else:
            base_resolved = base_raw
        try:
            return build_variant_statblock(base_resolved, raw, kind=kind)
        except CatalogContractError as exc:
            raise CatalogLoadError(str(exc), code=exc.code) from exc

    records: dict[tuple[str, str], dict[str, Any]] = {}
    for (kind, record_id), record in source.records.items():
        if kind in VARIANT_KINDS and _is_variant_record(record):
            records[(kind, record_id)] = resolve_variant(
                source.label, kind, record_id, stack=(), depth=0,
            )
        else:
            records[(kind, record_id)] = record
    return CatalogSource(label=source.label, records=records)


def _resolve_catalog_sources(
    sources: Sequence[CatalogSource],
    *,
    isolate_invalid: bool = False,
) -> list[CatalogSource]:
    """Resolve every stat-block variant after sources are merged.

    Resolution is deterministic DFS by ``base`` ref: an explicit source is
    looked up only in that source; a bare ref only in the record's own source
    (never chained back to core).  Self references, cycles, depth > 8, missing
    targets/sources and merged-invalid records all fail closed.

    With ``isolate_invalid`` a source whose variants cannot be resolved is
    skipped (logged) instead of rejecting the whole catalog; runtime callers
    use this boundary while offline validation stays strict.
    """

    if not isolate_invalid:
        by_label = _group_sources(sources)
        return [
            _resolve_one_source(source, by_label=by_label) for source in sources
        ]

    remaining = list(sources)
    while remaining:
        by_label = _group_sources(remaining)
        failed: set[int] = set()
        resolved: dict[int, CatalogSource] = {}
        for index, source in enumerate(remaining):
            try:
                resolved[index] = _resolve_one_source(
                    source, by_label=by_label,
                )
            except CatalogLoadError as exc:
                failed.add(index)
                logger.warning(
                    "catalog source %r skipped at runtime: %s",
                    source.label, exc,
                )
        if not failed:
            return [resolved[index] for index in range(len(remaining))]
        # Re-resolve all survivors: a surviving source may have based a variant
        # on the source that was just dropped and now has to be dropped too.
        remaining = [
            source for index, source in enumerate(remaining)
            if index not in failed
        ]
    return []


def _validate_encounter_overrides(
    catalog: "DndContentCatalog", source: CatalogSource,
) -> None:
    for (kind, record_id), record in source.records.items():
        if kind != "encounter_profile" or not isinstance(record, dict):
            continue
        enemies = record.get("enemies")
        if not isinstance(enemies, list):
            continue
        default_source = str(record.get("source_ref") or "")
        for index, entry in enumerate(enemies):
            if not isinstance(entry, dict) or "overrides" not in entry:
                continue
            try:
                ref = parse_content_ref(entry.get("ref"), default_source=default_source)
            except ValueError:
                continue  # raw contract already reported the ref syntax
            if ref.kind != "monster":
                continue
            profile = catalog.resolve(ref)
            if profile is None:
                # Unresolved cross-source refs are left to runtime chain lookup.
                continue
            location = f"encounter {record_id} enemies[{index}].overrides"
            try:
                apply_encounter_overrides(profile, entry.get("overrides"), location=location)
            except CatalogContractError as exc:
                raise CatalogLoadError(str(exc), code=exc.code) from exc


def _merged_validation_sources(
    sources: Sequence[CatalogSource],
) -> list[CatalogSource]:
    """Merge every loaded directory sharing a label into one validation source.

    Runtime merges all declared directories of a module under one ``module:<id>``
    label, so offline validation must resolve variants across those directories
    the same way; a duplicate canonical ref inside one label fails closed.
    """

    merged: dict[str, CatalogSource] = {}
    for source in sources:
        if not isinstance(source, CatalogSource):
            raise CatalogLoadError(
                "catalog validation requires loaded CatalogSource objects",
                code="catalog_validation_input_invalid",
            )
        current = merged.get(source.label)
        if current is None:
            merged[source.label] = CatalogSource(
                label=source.label, records=dict(source.records),
            )
            continue
        for key, record in source.records.items():
            if key in current.records:
                raise CatalogLoadError(
                    f"catalog duplicate ref in {source.label}: {key[0]}:{key[1]}",
                    code="catalog_duplicate_ref",
                )
            current.records[key] = record
    return list(merged.values())


def validate_catalog_source(
    source: CatalogSource | Sequence[CatalogSource],
) -> None:
    """Offline validation of declared module catalog(s) (with core SRD injected).

    Accepts one loaded source or all declared directories of the module; merged
    labels resolve variants across directories exactly like the runtime chain
    does.  Resolves variants against the same ``core:srd`` source the runtime
    uses and rejects encounter entries whose overrides merge into an invalid
    stat block.  Offline validation is a hard gate: any failure raises.
    """

    sources = [source] if isinstance(source, CatalogSource) else list(source)
    if not sources:
        raise CatalogLoadError(
            "catalog validation requires at least one source",
            code="catalog_validation_input_invalid",
        )
    merged = _merged_validation_sources(sources)
    catalog = DndContentCatalog([*merged, *core_catalog_sources()])
    for item in merged:
        _validate_encounter_overrides(catalog, item)
    validate_growth_projection(
        _core_growth_base_bundle(), growth_grouped_from_sources(sources),
    )


def validate_composed_catalog_records(
    sources: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> None:
    """Run DND post-composition cross-record checks on composed plain sources."""
    catalog_sources = [
        CatalogSource(
            label=label,
            records={
                (kind, record_id): dict(record)
                for kind, records in records_by_kind.items()
                for record_id, record in records.items()
            },
        )
        for label, records_by_kind in sorted(sources.items())
    ]
    catalog = DndContentCatalog(catalog_sources)
    for source in catalog_sources:
        _validate_encounter_overrides(catalog, source)
    validate_growth_projection(_core_growth_base_bundle(), sources)


@lru_cache(maxsize=1)
def _core_growth_base_bundle() -> LoadedRulesetBundle:
    """Lazy, cached pure SRD English bundle used only for read-only projection checks."""

    return RulesetBundleLoader(_SRD_RULESETS_DIR).load("dnd2024_srd", "en")


@lru_cache(maxsize=1)
def _core_growth_source_records() -> dict[tuple[str, str], dict[str, Any]]:
    base_bundle = _core_growth_base_bundle()
    protos = core_growth_records(base_bundle.entities)
    return {
        (kind, record_id): record
        for kind, bucket in protos.items()
        for record_id, record in bucket.items()
    }


def validate_growth_projection(
    base_bundle: LoadedRulesetBundle,
    grouped: Mapping[str, Mapping[str, Mapping[str, Mapping[str, Any]]]],
) -> None:
    """Validate the assembled growth projection on a derived bundle (fail closed).

    Uses the exact same ``build_growth_entities`` as the runtime bundle projection,
    then runs native catalog/character parsers against the resulting entities.
    """

    try:
        growth_entities = build_growth_entities(base_bundle.entities, grouped)
        candidate = replace(
            base_bundle,
            entities={**base_bundle.entities, **growth_entities},
        )
        Dnd2024ProgressionCatalog.from_bundle(candidate)
        Dnd2024ClassFeatureResolver(candidate)
        feats = load_feat_definitions(candidate)
        validate_species_declarations(candidate)
        for bg in candidate.list("background"):
            feat_ref = str(bg.get("feat_ref") or "")
            if feat_ref and feat_ref.removeprefix("feat:") not in feats:
                raise ValueError(
                    f"background {bg.get('id')} references unknown feat {feat_ref}"
                )
    except Exception as exc:
        raise CatalogLoadError(
            f"growth projection validation failed: {exc}",
            code="catalog_contract_invalid",
        ) from exc


def _source_from_prevalidated(
    label: str, records: Mapping[str, Mapping[str, Any]],
) -> CatalogSource:
    """Wrap already validated ``{kind: {id: record}}`` records as a source.

    Used for the cached first-party core source: records were validated once at
    load time and are deep-copied here so one catalog can never mutate another.
    """

    normalized: dict[tuple[str, str], dict[str, Any]] = {}
    for kind, by_id in records.items():
        if kind not in _VALIDATORS:
            raise CatalogLoadError(
                f"catalog entry kind is invalid: {kind!r}",
                code="catalog_entry_kind_invalid",
            )
        for record_id, record in by_id.items():
            key = (kind, str(record_id))
            if key in normalized:
                raise CatalogLoadError(
                    f"catalog duplicate ref in {label}: {kind}:{record_id}",
                    code="catalog_duplicate_ref",
                )
            normalized[key] = copy.deepcopy(record)
    return CatalogSource(label=label, records=normalized)


def core_spell_catalog_source() -> CatalogSource:
    """The ``core:srd`` source view carrying native ``spell`` base records."""


    return CatalogSource(
        label="core:srd",
        records={("spell", sid): rec for sid, rec in build_core_spell_records().items()},
    )


def core_catalog_sources() -> list[CatalogSource]:
    """First-party ``core:srd`` sources: pure monster source plus growth prototypes.

    Both share label ``core:srd`` (same pattern as ``core_spell_catalog_source``)
    so L5b base-source builders merge records by ``(kind, record_id)`` without
    altering the 239-row monster source contract or its non-aliasing cache test.
    """

    from src.rulesets.dnd2024.content.core_sources import core_source_records

    sources = [
        _source_from_prevalidated(label, records)
        for label, records in core_source_records()
    ]
    sources.append(CatalogSource(
        label="core:srd",
        records={
            key: copy.deepcopy(value)
            for key, value in _core_growth_source_records().items()
        },
    ))
    return sources


class DndContentCatalog:
    """Aggregated, source-aware view over loaded catalog sources."""

    def __init__(
        self,
        sources: Sequence[CatalogSource],
        *,
        isolate_invalid: bool = False,
    ) -> None:
        self._sources: list[CatalogSource] = _resolve_catalog_sources(
            sources, isolate_invalid=isolate_invalid,
        )
        self._validate_cross_source_duplicates()

    @staticmethod
    def _validate_cross_source_duplicates() -> None:
        return None  # 跨来源同名合法（引用带 source）；同源重复在装载期已拒绝。

    def sources(self) -> tuple[CatalogSource, ...]:
        return tuple(self._sources)

    def resolve(self, ref: ContentRef) -> dict[str, Any] | None:
        """Direct source-aware lookup for one validated ref.

        v1 裸 ``kind:id``（非 explicit）由调用方归属**它自己声明的默认来源**
        （母方案 §9：跨来源引用必须显式，不猜、不静默替换）；因此这里只做
        label 精确匹配，链序回溯留给显式声明来源的调用方自行决定。
        """

        for source in self._sources:
            if source.label == ref.source:
                return source.lookup(ref.kind, ref.id)
        return None

    def lookup_chain(self, *, local_label: str) -> ContentRefChain:
        """Build a MOD-05 resolution chain: adventure-local → module → core.

        ``local_label`` 是 adventure 本地目录的来源标签（链首）；其余按调用方
        给出的装载顺序（module 优先于 core）。
        """

        ordered = sorted(
            self._sources,
            key=lambda source: 0 if source.label == local_label else 1,
        )

        def _lookup_for(source: CatalogSource):
            def lookup(kind: str, record_id: str) -> dict[str, Any] | None:
                return source.lookup(kind, record_id)
            return lookup

        return ContentRefChain([
            (source.label, _lookup_for(source)) for source in ordered
        ])

    def resolve_ref(
        self, raw: Any, *, default_source: str,
    ) -> dict[str, Any] | None:
        """Convenience: parse + resolve one raw ref against the whole catalog."""

        ref = parse_content_ref(raw, default_source=default_source)
        return self.resolve(ref)

    def count(self, kind: str) -> int:
        if kind not in CATALOG_KINDS:
            raise CatalogLoadError(
                f"unknown catalog kind: {kind!r}",
                code="catalog_entry_kind_invalid",
            )
        return sum(1 for source in self._sources for key in source.records if key[0] == kind)

    def records_for(self, kind: str) -> dict[str, dict[str, Any]]:
        """Flat ``{record_id: record}`` view of one kind, in chain order.

        FIX-03 §5.3：运行时需要按 kind 枚举目录内容（例如把模组的
        ``encounter_profile`` 投影成战斗遭遇预设）。同名跨来源时**链序在前者胜出**，
        与 v1 裸 ``kind:id`` 引用的解析语义一致（显式来源引用仍走 resolve）。
        """

        if kind not in CATALOG_KINDS:
            raise CatalogLoadError(
                f"unknown catalog kind: {kind!r}",
                code="catalog_entry_kind_invalid",
            )
        flat: dict[str, dict[str, Any]] = {}
        for source in self._sources:
            for (record_kind, record_id), record in source.records.items():
                if record_kind == kind and record_id not in flat:
                    flat[record_id] = record
        return flat


def _source_from_mapping(label: str, records: Mapping[str, Mapping[str, Any]]) -> CatalogSource:
    """Build one source from an in-memory {kind: {id: record}} mapping (tests/轻量路径)。

    记录同样过契约校验，保证链上没有未验证数据。
    """

    normalized: dict[tuple[str, str], dict[str, Any]] = {}
    for kind, by_id in records.items():
        if kind not in _VALIDATORS:
            raise CatalogLoadError(
                f"catalog entry kind is invalid: {kind!r}",
                code="catalog_entry_kind_invalid",
            )
        for record_id, record in by_id.items():
            # 与文件装载一致：record 可以自带 ``kind``（文件里的自描述条目），
            # 契约本身不接受该字段。
            payload = (
                {key: value for key, value in record.items() if key != "kind"}
                if isinstance(record, Mapping) else record
            )
            validated = _run_validator(kind, payload, owner_source=label)
            key = (kind, str(record_id))
            if key in normalized:
                raise CatalogLoadError(
                    f"catalog duplicate ref in {label}: {key[0]}:{key[1]}",
                    code="catalog_duplicate_ref",
                )
            normalized[key] = validated
    return CatalogSource(label=label, records=normalized)


def _load_catalog_source_item(item: Any) -> tuple[str, CatalogSource]:
    if isinstance(item, CatalogSource):
        return item.label, item
    label, records = item
    return str(label), _source_from_mapping(str(label), records)


def catalog_from_sources(
    sources: Sequence[Any],
) -> DndContentCatalog:
    """Build a catalog from ordered in-memory sources (first = adventure local).

    Entries are ``(label, records)`` tuples or already validated
    :class:`CatalogSource` objects.  The same ``(label, kind, id)`` appearing
    twice is a load error (母方案 §10); cross-source same names are legal.
    This strict path is the offline hard gate.
    """

    seen: set[tuple[str, str, str]] = set()
    loaded: list[CatalogSource] = []
    for item in sources:
        label, source = _load_catalog_source_item(item)
        for (kind, record_id) in source.records:
            identity = (label, kind, record_id)
            if identity in seen:
                raise CatalogLoadError(
                    f"catalog duplicate ref in {label}: {kind}:{record_id}",
                    code="catalog_duplicate_ref",
                )
            seen.add(identity)
        loaded.append(source)
    return DndContentCatalog(loaded)


def catalog_from_runtime_sources(
    sources: Sequence[Any],
) -> DndContentCatalog:
    """Build a runtime catalog while isolating broken sources (skip + log).

    A single broken module or adventure source (invalid record, duplicate ref,
    unresolvable variant) must not crash gameplay, preset listing or combat
    start; the broken source is skipped and every healthy source stays usable.
    Offline validation keeps using the strict hard gate above.
    """

    loaded: list[CatalogSource] = []
    seen: set[tuple[str, str, str]] = set()
    for item in sources or []:
        try:
            label, source = _load_catalog_source_item(item)
        except Exception as exc:  # noqa: BLE001 - isolate one broken source
            item_label = getattr(item, "label", None)
            if item_label is None and isinstance(item, (tuple, list)) and item:
                item_label = item[0]
            logger.warning(
                "catalog source %r skipped at runtime: %s", item_label, exc,
            )
            continue
        identities = {
            (label, kind, record_id)
            for (kind, record_id) in source.records
        }
        duplicate = identities & seen
        if duplicate:
            sample = sorted(duplicate)[0]
            logger.warning(
                "catalog source %r skipped at runtime: duplicate ref %s:%s",
                label, sample[1], sample[2],
            )
            continue
        seen.update(identities)
        loaded.append(source)
    return DndContentCatalog(loaded, isolate_invalid=True)


__all__ = [
    "CatalogLoadError",
    "CatalogSource",
    "DndContentCatalog",
    "catalog_from_runtime_sources",
    "catalog_from_sources",
    "core_catalog_sources",
    "load_catalog_dir",
    "validate_catalog_record",
    "validate_catalog_source",
    "validate_composed_catalog_records",
    "validate_growth_projection",
]
