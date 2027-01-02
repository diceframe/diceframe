"""Safe loader for versioned, locale-separated ruleset content bundles."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from src.engine.effect_vocab import EFFECT_OPS as ALLOWED_EFFECT_OPS
from src.engine.language import content_locale_candidates


_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
#: `derived()` 的缺失哨兵：派生值本身可能是 None，不能拿 None 当未命中。
_MISSING = object()
_BUNDLE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]*$")
_LANGUAGE_RARITIES = frozenset({"standard", "rare", "secret"})

_AUTOMATION_LEVELS = frozenset({"deterministic", "guided", "reference"})
_FORBIDDEN_EXECUTION_KEYS = frozenset({
    "python", "javascript", "script", "code", "eval", "module", "callable",
})
# 有些字段名不带 `_ref(s)` 后缀但语义就是引用表：怪物 stat block 的
# `languages` 是其一（`language:common`），既有的命名不能被改，
# 又必须受同一条"引用必须存在"的校验约束。
_REF_ALIASES = {"languages": "language"}

#: 语言覆盖层可以注入的字段（全是文本，没有机制）。装载器自己按这份集合
#: 拒绝"用 locale 改机制"，规则集的实体校验器也要把它并进自己的闭合字段集
#: ——否则一份合法实体在合并 locale 之后会被判成"未知字段"。
LOCALE_FIELDS = frozenset({
    "name", "description", "descriptions", "summary", "summaries", "hint",
    "recommendation_reason", "tutorial", "labels", "text", "guided_choice",
    "persona_suggestions",
})
#: Effect ops come from the ruleset-neutral vocabulary (``src.engine.effect_vocab``);
#: the local name stays ``ALLOWED_EFFECT_OPS`` for bundle validation callers.


class RulesetBundleError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class RulesetBundleManifest:
    schema_version: int
    bundle_id: str
    runtime_id: str
    ruleset_version: str
    content_version: str
    default_locale: str
    supported_locales: tuple[str, ...]
    license_id: str
    attribution_path: str
    # 这个 bundle 里允许出现的"内容包"标识。``primary`` 是缺省：一个实体
    # 不声明 ``content_pack`` 就属于它。其余的值让同一份 bundle 能装下
    # 非主来源的内容（例如 PHB 独有的专长），而不必假装它们是 SRD。
    primary_content_pack: str = ""
    content_packs: tuple[str, ...] = ()
    #: 这些子树由内容包自己的专属校验器负责（字段闭集比通用黑名单更严），
    #: 通用层的"可执行键"检查不再进入它们内部。声明在 manifest 里而不是由
    #: 调用方传入：同一个 bundle 从任何入口加载，边界都该一致。
    delegated_subtrees: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class LoadedRulesetBundle:
    root: Path
    manifest: RulesetBundleManifest
    locale: str
    entities: dict[str, dict[str, dict[str, Any]]]
    # 装载完成的内容快照在 `load()` 返回后不再变化，所以由它派生出来的只读视图
    # （规则自己的 catalog / resolver）可以按 key 复用。没有这层复用，每一次读
    # 请求都要把整份实体图重新深拷贝一遍：`/check-modes`、`/available-actions`
    # 这类 2 秒轮询会稳定重建三套 catalog，既是主要 CPU 热点，也是进程异常退出
    # 时反复落点的那条深拷贝链。
    _derived: dict[str, Any] = field(
        init=False, compare=False, repr=False, default_factory=dict,
    )

    def get(self, kind: str, entity_id: str) -> dict[str, Any] | None:
        entity = self.entities.get(kind, {}).get(entity_id)
        return deepcopy(entity) if entity is not None else None

    def list(self, kind: str) -> list[dict[str, Any]]:
        return [deepcopy(item) for item in self.entities.get(kind, {}).values()]

    def derived(self, key: str, factory: Callable[[], Any]) -> Any:
        """Memoize one read-only projection of this content snapshot.

        The projection must be immutable after construction: every caller gets
        the same object, so mutating it in place would leak across requests.
        Accessors that hand rows to callers must therefore keep copying them
        (``Dnd2024SpellCatalog.get`` / ``condition_definition`` already do).
        Callers must also not mutate ``self.entities`` in place after caching;
        use ``dataclasses.replace(bundle, entities=...)`` for modified copies.
        """

        cached = self._derived.get(key, _MISSING)
        if cached is _MISSING:
            cached = factory()
            self._derived[key] = cached
        return cached


def _validate_language(entity: dict[str, Any], path: Path) -> None:
    """A language must declare how it may be acquired.

    Character creation only offers Standard languages, so this field decides
    what the builder shows.  Letting a typo through here would either hide a
    Standard language or offer a rare one as a creation pick.
    """

    rarity = entity.get("rarity")
    if rarity not in _LANGUAGE_RARITIES:
        raise RulesetBundleError(f"invalid language rarity {rarity!r}: {path}")


def _read_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RulesetBundleError(f"invalid JSON file {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise RulesetBundleError(f"JSON root must be an object: {path}")
    return value


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise RulesetBundleError(f"{field} must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise RulesetBundleError(f"{field} must be a positive integer") from exc
    if parsed < 1:
        raise RulesetBundleError(f"{field} must be a positive integer")
    return parsed


def _required_text(value: Any, field: str, pattern: re.Pattern[str] | None = None) -> str:
    parsed = str(value or "").strip()
    if not parsed:
        raise RulesetBundleError(f"{field} must not be empty")
    if pattern is not None and not pattern.fullmatch(parsed):
        raise RulesetBundleError(f"{field} has an invalid format: {parsed}")
    return parsed


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _validate_no_executable_content(
    entity: dict[str, Any], path: Path, delegated: frozenset[str],
) -> None:
    """Reject executable-looking keys, except inside delegated subtrees.

    ``delegated`` names subtrees whose values are checked by a stricter
    owner-specific validator (a closed field set that rejects unknown keys).
    Inside those, the blacklist would only misfire: a condition's ``code`` is a
    data identifier, and a closed set already makes it impossible to smuggle a
    ``script`` in.  The loader itself never learns the ruleset's field names —
    the runtime declares them.
    """

    def check(node: Any) -> None:
        if isinstance(node, dict):
            forbidden = _FORBIDDEN_EXECUTION_KEYS.intersection(
                str(key).lower() for key in node
            )
            if forbidden:
                raise RulesetBundleError(
                    f"executable content key is forbidden in {path}: {sorted(forbidden)[0]}"
                )
            for key, value in node.items():
                if delegated and key in delegated:
                    # 该子树交给专属校验器（闭合字段集 + 语义校验），不再往里
                    # 走：只是跳过这一个值，同层其它键仍然受黑名单约束。
                    continue
                check(value)
        elif isinstance(node, list):
            for value in node:
                check(value)

    check(entity)


def _validate_effects(
    entity: dict[str, Any], path: Path, delegated: frozenset[str] = frozenset(),
) -> None:
    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if "effects" in value:
                effects = value["effects"]
                if not isinstance(effects, list):
                    raise RulesetBundleError(f"effects must be an array: {path}")
                for effect in effects:
                    if not isinstance(effect, dict):
                        raise RulesetBundleError(f"effect must be an object: {path}")
                    op = str(effect.get("op") or "")
                    if op not in ALLOWED_EFFECT_OPS:
                        raise RulesetBundleError(
                            f"unknown effect operation {op!r}: {path}"
                        )
            for key, child in value.items():
                if delegated and key in delegated:
                    continue
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(entity)


class RulesetBundleLoader:
    def __init__(self, bundles_dir: str | Path):
        self.bundles_dir = Path(bundles_dir)

    def load(self, directory_id: str, locale: str = "") -> LoadedRulesetBundle:
        directory_id = _required_text(directory_id, "directory_id", _ID_RE)
        base = self.bundles_dir.resolve()
        root = (base / directory_id).resolve()
        if not root.is_relative_to(base) or not root.is_dir():
            raise RulesetBundleError(f"ruleset bundle does not exist: {directory_id}")

        manifest = self._load_manifest(root)
        entities = self._load_entities(root, manifest)
        self._validate_references(entities)
        active_locale = self._select_locale(manifest, locale)
        materialized = deepcopy(entities)
        for overlay_locale in dict.fromkeys((manifest.default_locale, active_locale)):
            self._apply_locale(root, overlay_locale, materialized)
        return LoadedRulesetBundle(root, manifest, active_locale, materialized)

    def _load_manifest(self, root: Path) -> RulesetBundleManifest:
        raw = _read_object(root / "manifest.json")
        schema_version = _positive_int(raw.get("schema_version"), "schema_version")
        if schema_version != 1:
            raise RulesetBundleError(f"unsupported ruleset bundle schema: {schema_version}")
        bundle_id = _required_text(raw.get("bundle_id"), "bundle_id", _BUNDLE_ID_RE)
        runtime_id = _required_text(raw.get("runtime_id"), "runtime_id", _BUNDLE_ID_RE)
        ruleset_version = _required_text(raw.get("ruleset_version"), "ruleset_version")
        content_version = _required_text(raw.get("content_version"), "content_version")
        default_locale = _required_text(raw.get("default_locale"), "default_locale")
        locales = raw.get("supported_locales")
        if not isinstance(locales, list) or not locales:
            raise RulesetBundleError("supported_locales must be a non-empty array")
        supported_locales = tuple(_required_text(item, "supported_locale") for item in locales)
        if len(set(supported_locales)) != len(supported_locales):
            raise RulesetBundleError("supported_locales must not contain duplicates")
        if default_locale not in supported_locales:
            raise RulesetBundleError("default_locale must be listed in supported_locales")
        delegated = raw.get("delegated_subtrees") or []
        if not isinstance(delegated, list) or not all(
            isinstance(item, str) and item for item in delegated
        ):
            raise RulesetBundleError("delegated_subtrees must be an array of names")
        license_block = raw.get("license")
        if not isinstance(license_block, dict):
            raise RulesetBundleError("license must be an object")
        license_id = _required_text(license_block.get("id"), "license.id")
        attribution_path = _required_text(
            license_block.get("attribution"), "license.attribution"
        )
        attribution = (root / attribution_path).resolve()
        if not attribution.is_relative_to(root) or not attribution.is_file():
            raise RulesetBundleError("license.attribution must reference a file inside the bundle")
        primary_pack = ''
        packs: tuple[str, ...] = ()
        raw_packs = raw.get("content_packs")
        if raw_packs is not None:
            if not isinstance(raw_packs, dict):
                raise RulesetBundleError("content_packs must be an object")
            primary_pack = _required_text(
                raw_packs.get("primary"), "content_packs.primary",
            )
            declared = raw_packs.get("declared")
            if not isinstance(declared, list) or not declared:
                raise RulesetBundleError("content_packs.declared must be a non-empty array")
            packs = tuple(
                _required_text(item, "content_packs.declared[]") for item in declared
            )
            if len(set(packs)) != len(packs):
                raise RulesetBundleError("content_packs.declared must not contain duplicates")
            if primary_pack not in packs:
                raise RulesetBundleError(
                    "content_packs.primary must be listed in content_packs.declared"
                )
        return RulesetBundleManifest(
            schema_version=schema_version,
            bundle_id=bundle_id,
            runtime_id=runtime_id,
            ruleset_version=ruleset_version,
            content_version=content_version,
            default_locale=default_locale,
            supported_locales=supported_locales,
            license_id=license_id,
            attribution_path=attribution_path,
            primary_content_pack=primary_pack,
            content_packs=packs,
            delegated_subtrees=frozenset(delegated),
        )

    def _load_entities(
        self, root: Path, manifest: RulesetBundleManifest,
    ) -> dict[str, dict[str, dict[str, Any]]]:
        content_root = root / "content"
        if not content_root.is_dir():
            raise RulesetBundleError("ruleset bundle content directory is missing")
        entities: dict[str, dict[str, dict[str, Any]]] = {}
        entity_roots = [content_root]
        presets_root = root / "presets"
        if presets_root.is_dir():
            entity_roots.append(presets_root)
        for entity_root in entity_roots:
            resolved_root = entity_root.resolve()
            for path in sorted(entity_root.rglob("*.json")):
                if not path.resolve().is_relative_to(resolved_root):
                    raise RulesetBundleError(f"entity path escapes bundle: {path}")
                entity = _read_object(path)
                if _positive_int(entity.get("schema_version"), "entity.schema_version") != 1:
                    raise RulesetBundleError(f"unsupported entity schema: {path}")
                kind = _required_text(entity.get("kind"), "entity.kind", _ID_RE)
                entity_id = _required_text(entity.get("id"), "entity.id", _ID_RE)
                _required_text(entity.get("source_ref"), "entity.source_ref")
                automation = _required_text(
                    entity.get("automation_level"), "entity.automation_level"
                )
                if automation not in _AUTOMATION_LEVELS:
                    raise RulesetBundleError(
                        f"invalid automation_level {automation!r}: {path}"
                    )
                if kind == "language":
                    _validate_language(entity, path)
                _validate_no_executable_content(
                    entity, path, manifest.delegated_subtrees,
                )
                _validate_effects(entity, path, manifest.delegated_subtrees)
                # 来源写在实体上而不是靠目录布局：同一条目录（feats/）里可以
                # 同时装 SRD 与 PHB 的内容，只靠"文件放在哪"是分不出来的。
                # 缺省归属主包，所以只有非主来源的内容需要显式声明。
                raw_pack = entity.get("content_pack")
                if raw_pack is not None and not isinstance(raw_pack, str):
                    raise RulesetBundleError(
                        f"entity {kind}:{entity_id} content_pack must be a string"
                    )
                pack = raw_pack or ""
                if not pack:
                    pack = manifest.primary_content_pack
                    entity["content_pack"] = pack
                elif pack not in manifest.content_packs:
                    raise RulesetBundleError(
                        f"entity {kind}:{entity_id} declares an undeclared "
                        f"content_pack: {pack!r}"
                    )
                by_kind = entities.setdefault(kind, {})
                if entity_id in by_kind:
                    raise RulesetBundleError(f"duplicate entity {kind}:{entity_id}")
                by_kind[entity_id] = entity
        if not entities:
            raise RulesetBundleError("ruleset bundle must contain at least one entity")
        return entities

    @staticmethod
    def _validate_references(entities: dict[str, dict[str, dict[str, Any]]]) -> None:
        # Spells live inside spell_catalog entities rather than as standalone
        # entities, so a ``spell:<id>`` reference resolves against the catalog
        # rows instead of the entity map.
        spell_ids: set[str] = set()
        for catalog in entities.get("spell_catalog", {}).values():
            rows = catalog.get("spells") if isinstance(catalog, dict) else None
            if isinstance(rows, list):
                spell_ids.update(
                    str(row.get("id")) for row in rows
                    if isinstance(row, dict) and row.get("id")
                )
        # Class features are declared inside class_feature_catalog rows (not as
        # standalone entities), so ``feature:<id>`` references -- for example a
        # quick preset's committed Divine Order branch -- resolve against those
        # declarations just like ``spell:<id>`` resolves against its catalog.
        feature_ids: set[str] = set()
        for catalog in entities.get("class_feature_catalog", {}).values():
            owners = catalog.get("classes") if isinstance(catalog, dict) else None
            if not isinstance(owners, dict):
                continue
            for row in owners.values():
                features = row.get("features") if isinstance(row, dict) else None
                if not isinstance(features, list):
                    continue
                feature_ids.update(
                    str(feature.get("id")) for feature in features
                    if isinstance(feature, dict) and feature.get("id")
                )
        for source_kind, by_id in entities.items():
            for source_id, entity in by_id.items():
                for node in _walk(entity):
                    for key, raw in node.items():
                        if key == "source_ref":
                            continue
                        refs: list[Any] = []
                        if key.endswith("_ref"):
                            # 显式 null 表示"没有这个引用"（如派生武器档案用
                            # null 删除继承字段）；只校验实际写出的引用值。
                            refs = [] if raw is None else [raw]
                        elif key.endswith("_refs"):
                            if not isinstance(raw, list):
                                raise RulesetBundleError(
                                    f"{source_kind}:{source_id} field {key} must be an array"
                                )
                            refs = raw
                        elif key in _REF_ALIASES:
                            if not isinstance(raw, list):
                                raise RulesetBundleError(
                                    f"{source_kind}:{source_id} field {key} must be an array"
                                )
                            refs = raw
                        for ref in refs:
                            value = str(ref or "")
                            if value.count(":") != 1:
                                raise RulesetBundleError(
                                    f"invalid internal reference {value!r} in {source_kind}:{source_id}"
                                )
                            target_kind, target_id = value.split(":", 1)
                            expected_kind = _REF_ALIASES.get(key)
                            if expected_kind and target_kind != expected_kind:
                                raise RulesetBundleError(
                                    f"invalid reference kind {value!r} for {key} in {source_kind}:{source_id}"
                                )
                            if target_kind == "spell" and target_id in spell_ids:
                                continue
                            if target_kind == "feature" and target_id in feature_ids:
                                continue
                            if target_id not in entities.get(target_kind, {}):
                                raise RulesetBundleError(
                                    f"unresolved reference {value!r} in {source_kind}:{source_id}"
                                )

    @staticmethod
    def _select_locale(manifest: RulesetBundleManifest, requested: str) -> str:
        if not str(requested or "").strip():
            return manifest.default_locale
        for candidate in content_locale_candidates(requested):
            if candidate in manifest.supported_locales:
                return candidate
            language = candidate.split("-", 1)[0].lower()
            for supported in manifest.supported_locales:
                if supported.split("-", 1)[0].lower() == language:
                    return supported
        return manifest.default_locale

    @staticmethod
    def _apply_locale(
        root: Path,
        locale: str,
        entities: dict[str, dict[str, dict[str, Any]]],
    ) -> None:
        locale_root = root / "locales" / locale
        if not locale_root.exists():
            return
        for path in sorted(locale_root.rglob("*.json")):
            overlay = _read_object(path)
            if _positive_int(
                overlay.get("locale_schema_version"), "locale_schema_version"
            ) != 1:
                raise RulesetBundleError(f"unsupported locale schema: {path}")
            if str(overlay.get("locale") or "") != locale:
                raise RulesetBundleError(f"locale overlay identity mismatch: {path}")
            target = overlay.get("target")
            if not isinstance(target, dict):
                raise RulesetBundleError(f"locale target must be an object: {path}")
            kind = _required_text(target.get("kind"), "locale.target.kind", _ID_RE)
            entity_id = _required_text(target.get("id"), "locale.target.id", _ID_RE)
            entity = entities.get(kind, {}).get(entity_id)
            if entity is None:
                raise RulesetBundleError(
                    f"locale overlay target does not exist: {kind}:{entity_id}"
                )
            fields = overlay.get("fields")
            if not isinstance(fields, dict):
                raise RulesetBundleError(f"locale fields must be an object: {path}")
            forbidden = set(fields).difference(LOCALE_FIELDS)
            if forbidden:
                raise RulesetBundleError(
                    f"locale cannot override mechanics field {sorted(forbidden)[0]!r}: {path}"
                )
            entity.update(deepcopy(fields))
