"""Structured ContentRef (MOD-05, 母方案 §9/§10).

大型模组的跨包引用不能只靠 v1 的 ``kind:id`` 裸字符串（无法表达"内容来自
哪个模组"，也无法支撑跨来源同名内容）。v2 引入结构化三元组：

```json
{
  "source_kind": "module", "source_id": "example-castle-module",
  "kind": "monster", "id": "ash_vampire", "digest": "sha256:..."
}
```

The older ``{"source": "module:...", ...}`` spelling remains an adapter for
existing content and saves.  ``digest`` is an opaque package-provided value;
this layer does not invent an algorithm or recalculate it.

硬规则（母方案 §9）：

- **集中解析**：各模块禁止自行 ``split(":")`` / ``startswith(...)`` 猜引用；
  一切解析走本模块。
- **v1 兼容**：裸 ``kind:id`` 字符串被解释为 *当前 Adventure 本地来源* 的
  引用（由调用方传入 ``default_source``，通常是
  ``adventure:<adventure_id>``）；本模块不猜上下文。
- source 语法沿用 world contracts 的 ``<source_kind>:<source_id>``，保证
  world entity 的 ``source_ref`` / ContentRef / 模组归属三者同源。
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
import re
from typing import Any, Literal

from src.engine.world.contracts import canonical_id, validate_source_ref

# Portable Tactical Scene definition (workplan §6.17 m3-03): the payload is a
# scene-adapter produced TacticalSceneDocument, never a second scene schema.
PORTABLE_SCENE_SCHEMA = "tactical-scene-v1"

# 跨域内容 kind 首版词表：generic adventure 实体 + D&D 内容库类型（§29）。
# 词表允许按需扩展，但必须经过本常量（防自由字符串漂移）。
CONTENT_KINDS = (
    # generic adventure entities（v1 bundle kinds）
    "scene", "npc", "map_location", "encounter_catalog",
    # canonical Content Package resources
    "world", "lorebook", "adventure", "character_template", "rule", "class",
    # D&D ruleset catalog（§29）
    "monster", "npc_statblock", "item", "spell", "class_extension",
    "feature", "hazard", "trap", "encounter_profile", "reward", "event_table",
    # D&D native growth ruleset_catalog kinds (C5): authority="ruleset", not lore-entry
    "subclass", "class_feature", "feat", "species", "background",
    "portrait_asset", "scene_image_asset", "standing_portrait",
)

# Author-defined content kinds (L2): a pack-scoped kind name is lowercase
# snake-ish, never colliding with the built-in vocabulary or the reserved
# variant author keys.  The closed ``CONTENT_KINDS`` vocabulary stays unchanged.
CUSTOM_KIND_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,47}$")
RESERVED_CUSTOM_KIND_NAMES = frozenset({"base", "overrides"})
PACK_KIND_OWNER_PREFIX = "pack:"


def is_custom_kind_name(value: Any) -> bool:
    """True when ``value`` matches the author-defined content kind syntax."""

    return isinstance(value, str) and CUSTOM_KIND_NAME_PATTERN.fullmatch(value) is not None


def validate_content_record_id(value: Any) -> str:
    """Validate one custom-kind record id with the shared canonical id syntax."""

    try:
        return canonical_id(value, field="content record id")
    except ValueError as exc:
        raise ContentRefError(str(exc)) from exc


def _extra_kind_set(extra_kinds: Iterable[str]) -> frozenset[str]:
    items = tuple(extra_kinds)
    if len(set(items)) != len(items):
        raise ContentRefError("content ref extra kinds contain duplicates")
    for item in items:
        if not is_custom_kind_name(item):
            raise ContentRefError(f"content ref extra kind is invalid: {item!r}")
        if CONTENT_KIND_REGISTRY.supports(item) or item in RESERVED_CUSTOM_KIND_NAMES:
            raise ContentRefError(
                f"content ref extra kind collides with a builtin kind: {item!r}"
            )
    return frozenset(items)


class ContentRefError(ValueError):
    """A content reference is malformed or unresolvable: fail closed."""


@dataclass(frozen=True, slots=True)
class ContentKindSpec:
    """Routing metadata shared by catalog and explicit import callers."""

    authority: str
    portable_schema: str
    import_target: str
    runtime_projection: str
    editable: bool = False
    cloneable: bool = False


_CONTENT_KIND_SPECS: dict[str, ContentKindSpec] = {
    "world": ContentKindSpec("world", "world-v3", "catalog", "world", cloneable=True),
    "lorebook": ContentKindSpec("book", "lorebook-v3", "catalog", "lorebook", cloneable=True),
    "adventure": ContentKindSpec("adventure", "adventure-v2", "catalog", "adventure", cloneable=True),
    "character_template": ContentKindSpec("character", "character-card", "character_card", "character"),
    "npc": ContentKindSpec("content_package", "lore-entry", "lorebook_entry", "lorebook"),
    # 每局场景是 Tactical Scene 槽位（§12.2）：可移植定义只描述场景，写入发生在
    # 一场对局内，由 GM 显式导入经 tactical_scene_create 完成。
    "scene": ContentKindSpec(
        "content_package", PORTABLE_SCENE_SCHEMA, "tactical_scene_create", "tactical_scene",
    ),
    "item": ContentKindSpec("content_package", "lore-entry", "lorebook_entry", "lorebook"),
    "spell": ContentKindSpec("content_package", "lore-entry", "lorebook_entry", "lorebook"),
    "class": ContentKindSpec("content_package", "lore-entry", "lorebook_entry", "lorebook"),
    "class_extension": ContentKindSpec("ruleset", "class-extension", "catalog", "ruleset"),
    "subclass": ContentKindSpec("ruleset", "class-subclass", "catalog", "ruleset"),
    "class_feature": ContentKindSpec("ruleset", "class-feature", "catalog", "ruleset"),
    "feat": ContentKindSpec("ruleset", "feat-v1", "catalog", "ruleset"),
    "species": ContentKindSpec("ruleset", "species-v1", "catalog", "ruleset"),
    "background": ContentKindSpec("ruleset", "background-v1", "catalog", "ruleset"),
    "rule": ContentKindSpec("ruleset", "rule-v2", "catalog", "ruleset"),
    "portrait_asset": ContentKindSpec("portrait", "avatar-ref", "avatar_upload", "portrait", cloneable=True),
    "scene_image_asset": ContentKindSpec("scene_image", "scene-image-ref", "scene_image_upload", "scene_image", cloneable=True),
    # GAL P8（ADR-0010 §7）：全身透明立绘。与头像同属 portrait authority 域，
    # 但 portable schema 与投影面独立；表情差分集随角色绑定走，不进 kind 词表。
    "standing_portrait": ContentKindSpec(
        "portrait", "standing-portrait-ref", "standing_portrait_upload",
        "standing_portrait", cloneable=True,
    ),
}


@dataclass(frozen=True, slots=True)
class ContentKindRegistry:
    """Closed vocabulary for portable content references.

    The registry intentionally carries only canonical kind identities in PR A.
    Per-kind portable schemas belong here once each kind has a real owner and
    caller; inventing those schemas now would make the registry a second
    authority.
    """

    _kinds: frozenset[str]

    def __init__(self, kinds: Sequence[str] = CONTENT_KINDS) -> None:
        normalized = tuple(str(kind) for kind in kinds)
        if len(set(normalized)) != len(normalized):
            raise ValueError("content kind registry contains duplicates")
        object.__setattr__(self, "_kinds", frozenset(normalized))

    @property
    def kinds(self) -> tuple[str, ...]:
        """Stable sorted view for clients and diagnostics."""

        return tuple(sorted(self._kinds))

    def supports(self, kind: str) -> bool:
        return str(kind) in self._kinds

    def spec(self, kind: str) -> ContentKindSpec:
        validated = self.validate(kind)
        return _CONTENT_KIND_SPECS.get(
            validated,
            ContentKindSpec("content_package", "opaque", "catalog", "content"),
        )

    def validate(self, value: Any) -> str:
        try:
            validated = canonical_id(value, field="content kind")
        except ValueError as exc:
            raise ContentRefError(str(exc)) from exc
        if not self.supports(validated):
            raise ContentRefError(f"content kind is not supported: {validated!r}")
        return validated


CONTENT_KIND_REGISTRY = ContentKindRegistry()


@dataclass(frozen=True, slots=True, init=False)
class ContentRef:
    """One validated cross-package content reference.

    ``explicit`` 标记来源是引用自带的（v2 结构化）还是解析时归属默认来源的
    （v1 裸 ``kind:id``）：前者解析时**直接定位**该来源（不回溯，禁止
    silent shadow 的镜像语义），后者才允许按链回溯。
    """

    source: str
    kind: str
    id: str
    explicit: bool = False
    digest: str = ""

    def __init__(
        self,
        source: str | None = None,
        kind: str = "",
        id: str = "",
        explicit: bool = False,
        digest: str = "",
        *,
        source_kind: str | None = None,
        source_id: str | None = None,
    ) -> None:
        """Construct a ref using the legacy or source-aware spelling.

        ``source=...`` remains the compatibility constructor used by existing
        ruleset callers.  New callers may pass ``source_kind`` and
        ``source_id``; supplying both spellings with different values fails
        closed instead of guessing which identity wins.
        """

        has_parts = source_kind is not None or source_id is not None
        if has_parts:
            if source_kind is None or source_id is None:
                raise ValueError("source_kind and source_id must be provided together")
            split_source = f"{source_kind}:{source_id}"
            if source is not None and str(source) != split_source:
                raise ValueError("source and source_kind/source_id disagree")
            source = split_source
        if source is None:
            raise ValueError("content ref source is required")
        object.__setattr__(self, "source", str(source))
        object.__setattr__(self, "kind", str(kind))
        object.__setattr__(self, "id", str(id))
        object.__setattr__(self, "explicit", bool(explicit))
        object.__setattr__(self, "digest", str(digest or ""))

    @property
    def source_kind(self) -> str:
        """The source registry kind (the first component of ``source``)."""

        return self.source.partition(":")[0]

    @property
    def source_id(self) -> str:
        """The source identity (everything after the first colon)."""

        return self.source.partition(":")[2]

    def canonical(self) -> str:
        """Deterministic string key (diagnostics / dedupe / logging)."""

        return f"{self.source}|{self.kind}|{self.id}"

    def to_portable_dict(self) -> dict[str, str]:
        """Return the client-readable source-aware reference shape.

        ``explicit`` is a resolver detail rather than portable identity.  A
        serialized ref is therefore always source-bound and unambiguous.
        ``digest`` remains opaque here; its producer/algorithm is owned by the
        package or bundle that supplied the content.
        """

        return {
            "source_kind": self.source_kind,
            "source_id": self.source_id,
            "kind": self.kind,
            "id": self.id,
            "digest": self.digest,
        }

    # Aliases for callers that use common mapping terminology.
    as_dict = to_portable_dict
    to_dict = to_portable_dict


def parse_content_ref(
    raw: Any,
    *,
    default_source: str,
    extra_kinds: Iterable[str] = (),
) -> ContentRef:
    """Parse a v2 dict ref or a legacy v1 ``kind:id`` string.

    - v2 dict：``{"source", "kind", "id"}``；``source`` 缺省时必须提供
      ``default_source``（否则无从归属——不猜）。
    - v1 string：``kind:id``（首个冒号分隔）→ 归属 ``default_source``。
    - ``extra_kinds``：只扩充本次调用允许的 kind 集（包自定义 kind）；它不能
      与内置 ``CONTENT_KINDS`` 冲突，也不改动全局闭集词表。
    """

    extras = _extra_kind_set(extra_kinds)
    source = str(default_source or "").strip()
    explicit = False
    if isinstance(raw, dict):
        declared_source = str(raw.get("source") or "").strip()
        declared_kind = raw.get("source_kind")
        declared_id = raw.get("source_id")
        if declared_kind is not None or declared_id is not None:
            if not isinstance(declared_kind, str) or not isinstance(declared_id, str):
                raise ContentRefError(f"content ref source_kind/source_id are invalid: {raw!r}")
            split_source = f"{declared_kind.strip()}:{declared_id.strip()}"
            if declared_source and declared_source != split_source:
                raise ContentRefError(f"content ref source fields disagree: {raw!r}")
            declared_source = split_source
        explicit = bool(declared_source)
        source = declared_source or source
        kind = raw.get("kind")
        ref_id = raw.get("id")
        digest = raw.get("digest", "")
        if not isinstance(digest, str):
            raise ContentRefError(f"content ref digest is invalid: {raw!r}")
        digest = digest.strip()
    elif isinstance(raw, str):
        text = raw.strip()
        if ":" not in text:
            raise ContentRefError(f"content ref must be kind:id or a structured object: {raw!r}")
        kind, _, ref_id = text.partition(":")
        digest = ""
    else:
        raise ContentRefError(f"content ref must be an object or string: {raw!r}")

    if not source:
        raise ContentRefError(f"content ref has no source: {raw!r}")
    try:
        validated_source = validate_source_ref(source)
        validated_kind = canonical_id(kind, field="content kind")
        if not CONTENT_KIND_REGISTRY.supports(validated_kind) and validated_kind not in extras:
            raise ContentRefError(f"content kind is not supported: {validated_kind!r}")
        validated_id = canonical_id(ref_id, field="content id")
    except ValueError as exc:
        raise ContentRefError(str(exc)) from exc
    return ContentRef(
        source=validated_source, kind=validated_kind, id=validated_id,
        explicit=explicit, digest=digest,
    )


@dataclass(frozen=True, slots=True)
class ContentDraft:
    """Portable preview representation produced by external-content adapters.

    Drafts are deliberately side-effect free.  The owner of ``kind`` decides
    how ``payload`` is validated and committed; this contract only fixes
    provenance, identity and references shared by every import surface.
    """

    kind: str
    source_kind: str
    source_id: str
    external_id: str
    payload: dict[str, Any]
    references: tuple[ContentRef, ...] = ()
    provenance: dict[str, Any] | None = None
    digest: str = ""

    def __post_init__(self) -> None:
        try:
            normalized_kind = CONTENT_KIND_REGISTRY.validate(self.kind)
            source = validate_source_ref(f"{self.source_kind}:{self.source_id}")
            normalized_source_id = source.partition(":")[2]
            normalized_external = canonical_id(
                self.external_id or normalized_source_id,
                field="external id",
            )
        except ValueError as exc:
            raise ContentRefError(str(exc)) from exc
        if not isinstance(self.payload, dict):
            raise TypeError("content draft payload must be an object")
        if not all(isinstance(ref, ContentRef) for ref in self.references):
            raise TypeError("content draft references must be ContentRef values")
        object.__setattr__(self, "kind", normalized_kind)
        object.__setattr__(self, "source_kind", source.partition(":")[0])
        object.__setattr__(self, "source_id", normalized_source_id)
        object.__setattr__(self, "external_id", normalized_external)
        object.__setattr__(self, "payload", dict(self.payload))
        object.__setattr__(self, "provenance", dict(self.provenance or {}))
        object.__setattr__(self, "digest", str(self.digest or ""))

    @property
    def ref(self) -> ContentRef:
        return ContentRef(
            source_kind=self.source_kind,
            source_id=self.source_id,
            kind=self.kind,
            id=self.external_id,
            explicit=True,
            digest=self.digest,
        )

    def to_portable_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref.to_portable_dict(),
            "external_id": self.external_id,
            "payload": dict(self.payload),
            "references": [ref.to_portable_dict() for ref in self.references],
            "provenance": dict(self.provenance or {}),
        }


@dataclass(frozen=True, slots=True)
class CommitOperation:
    """One deterministic create/update/skip operation in a commit plan."""

    action: Literal["create", "update", "skip"]
    draft_ref: ContentRef
    existing_ref: ContentRef | None = None
    reason: str = ""


@dataclass(frozen=True, slots=True)
class CommitPlan:
    """User-visible import preview; not itself permission to mutate storage."""

    drafts: tuple[ContentDraft, ...]
    operations: tuple[CommitOperation, ...]
    unresolved_references: tuple[ContentRef, ...] = ()
    duplicate_policy: Literal["update", "duplicate", "skip"] = "update"

    @property
    def conflicts(self) -> tuple[CommitOperation, ...]:
        return tuple(op for op in self.operations if op.existing_ref is not None)

    def to_portable_dict(self) -> dict[str, Any]:
        return {
            "drafts": [draft.to_portable_dict() for draft in self.drafts],
            "operations": [
                {
                    "action": operation.action,
                    "draft_ref": operation.draft_ref.to_portable_dict(),
                    "existing_ref": (
                        operation.existing_ref.to_portable_dict()
                        if operation.existing_ref is not None else None
                    ),
                    "reason": operation.reason,
                }
                for operation in self.operations
            ],
            "unresolved_references": [
                ref.to_portable_dict() for ref in self.unresolved_references
            ],
            "duplicate_policy": self.duplicate_policy,
        }


def commit_plan_digest(plan: CommitPlan) -> str:
    """Stable token used to revalidate a preview before commit."""

    payload = json.dumps(
        plan.to_portable_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"),
    )
    return f"sha256:{hashlib.sha256(payload.encode('utf-8')).hexdigest()}"


def build_commit_plan(
    drafts: Iterable[ContentDraft],
    *,
    existing: Iterable[ContentRef] = (),
    available: Iterable[ContentRef] = (),
    duplicate_policy: Literal["update", "duplicate", "skip"] = "update",
) -> CommitPlan:
    """Build a stable plan with the explicit duplicate choice."""

    if duplicate_policy not in {"update", "duplicate", "skip"}:
        raise ValueError("duplicate_policy must be update, duplicate, or skip")
    draft_rows = tuple(drafts)
    existing_by_key = {ref.canonical(): ref for ref in existing}
    known_refs = {ref.canonical() for ref in available}
    known_refs.update(draft.ref.canonical() for draft in draft_rows)
    unresolved = tuple(
        ref for draft in draft_rows for ref in draft.references
        if ref.canonical() not in known_refs
    )
    operations: list[CommitOperation] = []
    for draft in draft_rows:
        old = existing_by_key.get(draft.ref.canonical())
        if old is None:
            operations.append(CommitOperation("create", draft.ref))
        elif duplicate_policy == "update":
            operations.append(CommitOperation("update", draft.ref, old, "same source and external_id"))
        elif duplicate_policy == "skip":
            operations.append(CommitOperation("skip", draft.ref, old, "same source and external_id"))
        else:
            operations.append(CommitOperation("create", draft.ref, old, "duplicate requested"))
    return CommitPlan(
        drafts=draft_rows,
        operations=tuple(operations),
        unresolved_references=tuple(dict.fromkeys(unresolved)),
        duplicate_policy=duplicate_policy,
    )


def collect_content_refs(value: Any, *, default_source: str) -> tuple[ContentRef, ...]:
    """Collect only explicitly marked refs recursively; prose is never guessed."""

    found: list[ContentRef] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            if str(key) in {"refs", "references", "content_refs"}:
                rows = child if isinstance(child, list) else [child]
                for raw in rows:
                    found.append(parse_content_ref(raw, default_source=default_source))
            else:
                found.extend(collect_content_refs(child, default_source=default_source))
    elif isinstance(value, list):
        for child in value:
            found.extend(collect_content_refs(child, default_source=default_source))
    return tuple(dict.fromkeys(found))


# ---- 解析链（母方案 §10：显式来源优先，v1 引用按链回溯）--------------------

Lookup = Callable[[str, str], Any]


@dataclass(frozen=True, slots=True)
class ContentResolution:
    """One successful lookup with its provenance."""

    ref: ContentRef
    source_label: str
    value: Any


class ContentRefChain:
    """Ordered source chain: adventure-local → module → dependencies → core.

    每个 entry 是 ``(source_label, lookup)``；``lookup(kind, id)`` 返回内容或
    ``None``。显式来源（v2 ref）直接定位到对应来源，**不做链回溯**（同一
    canonical ref 的覆盖必须显式，禁止 silent shadow，§10）；v1 引用（归属
    adventure-local）按链序查找，首个命中胜出，tried 清单用于诊断。
    """

    def __init__(self, chain: Sequence[tuple[str, Lookup]]) -> None:
        self._chain: list[tuple[str, Lookup]] = list(chain)

    def resolve(self, ref: ContentRef) -> ContentResolution:
        tried: list[str] = []
        for source_label, lookup in self._chain:
            if ref.explicit and source_label != ref.source:
                continue
            tried.append(source_label)
            value = lookup(ref.kind, ref.id)
            if value is not None:
                return ContentResolution(ref=ref, source_label=source_label, value=value)
            if ref.explicit:
                break
        raise ContentRefError(
            f"content ref unresolved: {ref.canonical()} (tried: {', '.join(tried) or 'none'})"
        )


__all__ = [
    "CONTENT_KINDS",
    "CONTENT_KIND_REGISTRY",
    "CUSTOM_KIND_NAME_PATTERN",
    "PACK_KIND_OWNER_PREFIX",
    "PORTABLE_SCENE_SCHEMA",
    "RESERVED_CUSTOM_KIND_NAMES",
    "ContentKindRegistry",
    "ContentKindSpec",
    "is_custom_kind_name",
    "validate_content_record_id",
    "ContentDraft",
    "CommitOperation",
    "CommitPlan",
    "commit_plan_digest",
    "ContentRef",
    "ContentRefChain",
    "ContentRefError",
    "ContentResolution",
    "build_commit_plan",
    "collect_content_refs",
    "parse_content_ref",
]
