"""Source library entities and unified narrative references (R1-1, R1-4).

客观事实源文库（主计划 ADVENTURE_MODULE_COMPLETION_PLAN §3/§8.1）：

- ``source_section``：章节树（标题、父子层级与顺序，不复制正文）。
- ``source_block``：逻辑阅读单元（制作期稳定逻辑 ID、跨块/跨页有序多段证据）。
- ``provenance``（R1-4）：块级来源证明，三类 ``authored`` / ``extracted`` /
  ``adapted`` 共用同一逻辑块、实体与运行时投影，不另造 authored_block：
  * ``authored``：必须正整数 ``revision``，禁止物理 evidence（缺失或空数组），
    不要求假页码/假物理块 ID；
  * ``extracted``：``revision`` 可省略（原抽取版），必须有有序非空六字段 evidence；
  * ``adapted``：必须正整数 ``revision`` 与 ``relation``（translation/adaptation），
    原始 evidence 仍须有序非空合法；
  * 带 ``provenance`` 的编译产物必须携带 ``text_sha256``，等于
    :func:`source_block_text_sha256` 对精确 ``text`` 的计算结果（非作者输入）。
  * 旧 R1-1 bundle 无 ``provenance`` 键时仍要求完整合法 evidence（按 extracted
    兼容读取，不写回）；无证据或残缺证据的旧块拒绝，不能洗成原创。
- ``source_refs``：节点与目录资源到源文的引用，四字段闭集
  ``{ref, role, conditions?, usage_hint?}``；``conditions`` 复用既有
  structured gates；``usage_hint`` 是 GM-only 使用提示（``reference`` 必填）。
- role 闭集：``narration`` / ``gm_guidance`` / ``resolution`` / ``reference``。
  四种 role 都不直接向玩家展示源块——玩家可见性由 GM 叙述或 reveal 决定，
  泄露防护在投影层（``project_graph_v2`` 玩家视图剥离 ``source_refs``）。

全部校验 fail closed：未知 role/ref 前缀/字段、悬空引用、章节环、
provenance 非法、证据禁/必填与乱序、摘要不符都拒绝加载。本模块只依赖
generic 契约（gate_syntax、hashlib、stdlib），不得 import 任何 ruleset。

预算分工（§10 已裁决初值）：静态校验只管结构与绝对上限（防滥用），
组合预算（单块 ≤1200 字符内联、单 focus ≤3 块、并行 resolution 每节点
≤1 块）属于运行时（R1-3）与 doctor（R2-2）的职责。
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from src.adventures.gate_syntax import GateError, validate_gates

SOURCE_SECTION_KIND = "source_section"
SOURCE_BLOCK_KIND = "source_block"
SOURCE_BLOCK_PREFIX = "source_block:"
SOURCE_SECTION_PREFIX = "source_section:"

SOURCE_REF_ROLES = ("narration", "gm_guidance", "resolution", "reference")
SOURCE_REF_FIELDS = frozenset({"ref", "role", "conditions", "usage_hint"})
SOURCE_REFS_FIELD = "source_refs"

# R1-4：块级来源证明闭集（§3.1）。三类块共用同一实体、引用与投影。
SOURCE_BLOCK_PROVENANCE_FIELD = "provenance"
SOURCE_BLOCK_PROVENANCE_KINDS = ("authored", "extracted", "adapted")
SOURCE_BLOCK_ADAPTATION_RELATIONS = ("translation", "adaptation")
SOURCE_BLOCK_TEXT_SHA256_FIELD = "text_sha256"

# 源文实体必须声明 automation_level="reference"：源文是 GM 参考资料，
# 不是可自动化资源，防止制作器把它标成 deterministic/guided 而被自动化
# 通道误消费（generic loader 的通用字段校验仍然先行）。
SOURCE_ENTITY_AUTOMATION_LEVEL = "reference"

# 有界校验（与 graph_v2 上界同量级）。
MAX_SOURCE_SECTIONS = 256
MAX_SOURCE_BLOCKS = 512
MAX_EVIDENCE_PER_BLOCK = 16
MAX_SEE_ALSO_PER_BLOCK = 8
MAX_SOURCE_REFS_PER_NODE = 16
MAX_SOURCE_SECTION_DEPTH = 8
MAX_SOURCE_BLOCK_TEXT_CHARS = 16000
MAX_SOURCE_TITLE_CHARS = 200
MAX_SOURCE_NAME_CHARS = 200
MAX_USAGE_HINT_CHARS = 256

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_EVIDENCE_FIELDS = frozenset({
    "source_sha256", "page", "block_id", "char_start", "char_end", "quote_sha256",
})

# generic loader 对每个实体强制要求的通用 envelope 字段（bundle._entities）；
# source 闭集校验只看各自专有字段，通用字段由 loader 与上面的 automation_level
# 检查负责。
_ENTITY_COMMON_FIELDS = frozenset({
    "schema_version", "kind", "id", "source_ref", "automation_level",
})

_SECTION_FIELDS = frozenset({"title", "parent_ref", "order"})
_BLOCK_FIELDS = frozenset({
    "name", "section_ref", "order", "text", "evidence", "see_also_refs",
    SOURCE_BLOCK_PROVENANCE_FIELD, SOURCE_BLOCK_TEXT_SHA256_FIELD,
})
_PROVENANCE_FIELDS = frozenset({"kind", "revision", "relation"})


class SourceBlockError(ValueError):
    """A source library entity or reference is invalid: fail closed."""


def is_source_ref(text: Any) -> bool:
    """True when *text* is a syntactically valid unified source ref."""

    raw = str(text or "")
    kind, _, identity = raw.partition(":")
    if kind not in (SOURCE_BLOCK_KIND, SOURCE_SECTION_KIND):
        return False
    return bool(identity) and bool(_ID_RE.fullmatch(identity))


def _required_source_id(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not _ID_RE.fullmatch(text):
        raise SourceBlockError(f"{label} is invalid: {value!r}")
    return text


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise SourceBlockError(f"{label} must be a positive integer: {value!r}")
    return value


def _bounded_text(value: Any, label: str, maximum: int) -> str:
    text = value if isinstance(value, str) else ""
    if not text.strip():
        raise SourceBlockError(f"{label} must not be empty")
    if len(text) > maximum:
        raise SourceBlockError(f"{label} exceeds {maximum} characters")
    return text


def source_block_text_sha256(text: str) -> str:
    """Exact UTF-8 digest a compiler stores as ``source_block.text_sha256``.

    Computed over the exact block text with no trimming or normalization;
    original/adapted blocks use the same rule as extracted blocks.
    """

    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def validate_source_ref_entry(entry: Any, label: str) -> dict[str, Any]:
    """Validate one ``source_refs`` entry against the frozen four-field closure.

    返回清洗后的引用项：``ref``/``role``/``conditions``（经 gates 词表校验）
    以及可选 ``usage_hint``。任何未知字段、未知 role 或非法 ref fail closed。
    """

    if not isinstance(entry, dict):
        raise SourceBlockError(f"{label} must be an object")
    extra = sorted(set(entry) - SOURCE_REF_FIELDS)
    if extra:
        raise SourceBlockError(f"{label} has unknown field: {extra[0]!r}")
    ref = entry.get("ref")
    if not is_source_ref(ref):
        raise SourceBlockError(f"{label} ref is not a source ref: {ref!r}")
    role = entry.get("role")
    if role not in SOURCE_REF_ROLES:
        raise SourceBlockError(f"{label} role is invalid: {role!r}")
    usage_hint = entry.get("usage_hint")
    cleaned: dict[str, Any] = {"ref": str(ref), "role": str(role), "conditions": []}
    if usage_hint is not None:
        cleaned["usage_hint"] = _bounded_text(
            usage_hint, f"{label} usage_hint", MAX_USAGE_HINT_CHARS,
        )
    if role == "reference" and "usage_hint" not in cleaned:
        raise SourceBlockError(
            f"{label} reference role requires usage_hint (when should the GM read it)"
        )
    try:
        cleaned["conditions"] = validate_gates(entry.get("conditions", []), label=label)
    except GateError as exc:
        raise SourceBlockError(f"{label} {exc}") from exc
    return cleaned


def validate_node_source_refs(raw_node: dict[str, Any], node_id: str) -> list[dict[str, Any]]:
    """Validate one v2 node's optional ``source_refs`` list (closed set + bounds)."""

    raw = raw_node.get(SOURCE_REFS_FIELD)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise SourceBlockError(f"node {node_id} {SOURCE_REFS_FIELD} must be an array")
    if len(raw) > MAX_SOURCE_REFS_PER_NODE:
        raise SourceBlockError(
            f"node {node_id} {SOURCE_REFS_FIELD} exceeds {MAX_SOURCE_REFS_PER_NODE} entries"
        )
    return [
        validate_source_ref_entry(entry, f"node {node_id} {SOURCE_REFS_FIELD}[{index}]")
        for index, entry in enumerate(raw)
    ]


def _validate_section(entity: dict[str, Any], entity_id: str) -> None:
    extra = sorted(set(entity) - _SECTION_FIELDS - _ENTITY_COMMON_FIELDS)
    if extra:
        raise SourceBlockError(
            f"source_section {entity_id} has unknown field: {extra[0]!r}"
        )
    _bounded_text(entity.get("title"), f"source_section {entity_id} title", MAX_SOURCE_TITLE_CHARS)
    parent_ref = entity.get("parent_ref")
    if parent_ref is not None:
        raw = str(parent_ref)
        if not raw.startswith(SOURCE_SECTION_PREFIX) or not is_source_ref(raw):
            raise SourceBlockError(
                f"source_section {entity_id} parent_ref must be a {SOURCE_SECTION_PREFIX} ref: {raw!r}"
            )
    _positive_int(entity.get("order"), f"source_section {entity_id} order")


def _validate_evidence(evidence: Any, block_id: str) -> None:
    if not isinstance(evidence, list) or not evidence:
        raise SourceBlockError(f"source_block {block_id} evidence must be a non-empty array")
    if len(evidence) > MAX_EVIDENCE_PER_BLOCK:
        raise SourceBlockError(
            f"source_block {block_id} evidence exceeds {MAX_EVIDENCE_PER_BLOCK} entries"
        )
    previous: tuple[int, int] | None = None
    for index, item in enumerate(evidence):
        label = f"source_block {block_id} evidence[{index}]"
        if not isinstance(item, dict):
            raise SourceBlockError(f"{label} must be an object")
        extra = sorted(set(item) - _EVIDENCE_FIELDS)
        if extra:
            raise SourceBlockError(f"{label} has unknown field: {extra[0]!r}")
        for field in ("source_sha256", "quote_sha256"):
            digest = str(item.get(field) or "")
            if not _SHA256_RE.fullmatch(digest):
                raise SourceBlockError(f"{label} {field} must be a hex sha256 digest")
        _required_source_id(item.get("block_id"), f"{label} block_id")
        page = _positive_int(item.get("page"), f"{label} page")
        char_start = item.get("char_start")
        char_end = item.get("char_end")
        if (
            isinstance(char_start, bool) or isinstance(char_end, bool)
            or not isinstance(char_start, int) or not isinstance(char_end, int)
            or char_start < 0 or char_end <= char_start
        ):
            raise SourceBlockError(f"{label} requires 0 <= char_start < char_end")
        current = (page, char_start)
        if previous is not None and current < previous:
            raise SourceBlockError(
                f"{label} evidence is out of order (must be sorted by page, char_start)"
            )
        previous = current


def _validate_provenance(provenance: Any, block_id: str) -> str:
    """Validate one block-level provenance object; returns the kind."""

    label = f"source_block {block_id} provenance"
    if not isinstance(provenance, dict):
        raise SourceBlockError(f"{label} must be an object")
    extra = sorted(set(provenance) - _PROVENANCE_FIELDS)
    if extra:
        raise SourceBlockError(f"{label} has unknown field: {extra[0]!r}")
    kind = provenance.get("kind")
    if kind not in SOURCE_BLOCK_PROVENANCE_KINDS:
        raise SourceBlockError(f"{label} kind is invalid: {kind!r}")
    if "revision" in provenance:
        _positive_int(provenance.get("revision"), f"{label} revision")
    elif kind in ("authored", "adapted"):
        raise SourceBlockError(f"{label} revision is required for kind {kind!r}")
    relation = provenance.get("relation")
    if kind == "adapted":
        if relation not in SOURCE_BLOCK_ADAPTATION_RELATIONS:
            raise SourceBlockError(f"{label} relation is invalid: {relation!r}")
    elif "relation" in provenance:
        raise SourceBlockError(f"{label} relation is only allowed for adapted blocks")
    return str(kind)


def _validate_text_sha256(
    entity: dict[str, Any], text: str, block_id: str, *, required: bool,
) -> None:
    """Compiler digest: must match the exact text; required for provenance blocks."""

    if SOURCE_BLOCK_TEXT_SHA256_FIELD not in entity:
        if required:
            raise SourceBlockError(
                f"source_block {block_id} text_sha256 is required for provenance blocks"
            )
        return
    digest = str(entity.get(SOURCE_BLOCK_TEXT_SHA256_FIELD) or "")
    if not _SHA256_RE.fullmatch(digest):
        raise SourceBlockError(
            f"source_block {block_id} text_sha256 must be a hex sha256 digest"
        )
    if digest != source_block_text_sha256(text):
        raise SourceBlockError(
            f"source_block {block_id} text_sha256 does not match text"
        )


def _validate_block(entity: dict[str, Any], entity_id: str) -> None:
    extra = sorted(set(entity) - _BLOCK_FIELDS - _ENTITY_COMMON_FIELDS)
    if extra:
        raise SourceBlockError(f"source_block {entity_id} has unknown field: {extra[0]!r}")
    _bounded_text(entity.get("name"), f"source_block {entity_id} name", MAX_SOURCE_NAME_CHARS)
    section_ref = str(entity.get("section_ref") or "")
    if not section_ref.startswith(SOURCE_SECTION_PREFIX) or not is_source_ref(section_ref):
        raise SourceBlockError(
            f"source_block {entity_id} section_ref must be a {SOURCE_SECTION_PREFIX} ref: {section_ref!r}"
        )
    _positive_int(entity.get("order"), f"source_block {entity_id} order")
    text = _bounded_text(
        entity.get("text"), f"source_block {entity_id} text", MAX_SOURCE_BLOCK_TEXT_CHARS,
    )
    if SOURCE_BLOCK_PROVENANCE_FIELD not in entity:
        # R1-1 旧 bundle 有限兼容：无 provenance 键时必须仍有完整合法 evidence，
        # 按 extracted 语义读取（不写回、不伪造 provenance）；无证据/残缺证据拒绝，
        # 不能据此洗成原创。
        _validate_evidence(entity.get("evidence"), entity_id)
        _validate_text_sha256(entity, text, entity_id, required=False)
    else:
        kind = _validate_provenance(entity.get(SOURCE_BLOCK_PROVENANCE_FIELD), entity_id)
        if kind == "authored":
            evidence = entity.get("evidence", [])
            if not isinstance(evidence, list) or evidence:
                raise SourceBlockError(
                    f"source_block {entity_id} authored block must not carry physical evidence"
                )
        else:
            _validate_evidence(entity.get("evidence"), entity_id)
        _validate_text_sha256(entity, text, entity_id, required=True)
    see_also = entity.get("see_also_refs")
    if see_also is not None:
        if not isinstance(see_also, list):
            raise SourceBlockError(f"source_block {entity_id} see_also_refs must be an array")
        if len(see_also) > MAX_SEE_ALSO_PER_BLOCK:
            raise SourceBlockError(
                f"source_block {entity_id} see_also_refs exceeds {MAX_SEE_ALSO_PER_BLOCK} entries"
            )
        for index, ref in enumerate(see_also):
            if not is_source_ref(ref):
                raise SourceBlockError(
                    f"source_block {entity_id} see_also_refs[{index}] is not a source ref: {ref!r}"
                )


def validate_source_entities(entities: dict[str, dict[str, dict[str, Any]]]) -> None:
    """Validate all ``source_section`` / ``source_block`` entities of one bundle.

    旧 bundle 没有 source kind 时是空集，直接通过（行为完全不变）。
    校验范围：字段闭集、automation_level、章节树（悬空父节/环/深度/同父
    order 重复）、块的 section_ref 与 see_also_refs 目标存在性、证据缺失
    与顺序。组合预算不在本函数职责内（R1-3 运行时 / R2-2 doctor）。
    """

    sections = entities.get(SOURCE_SECTION_KIND, {})
    blocks = entities.get(SOURCE_BLOCK_KIND, {})
    if not sections and not blocks:
        return
    if len(sections) > MAX_SOURCE_SECTIONS:
        raise SourceBlockError(f"source_section count exceeds {MAX_SOURCE_SECTIONS}")
    if len(blocks) > MAX_SOURCE_BLOCKS:
        raise SourceBlockError(f"source_block count exceeds {MAX_SOURCE_BLOCKS}")
    for entity_id, entity in sections.items():
        if str(entity.get("automation_level") or "") != SOURCE_ENTITY_AUTOMATION_LEVEL:
            raise SourceBlockError(
                f"source_section {entity_id} automation_level must be "
                f"{SOURCE_ENTITY_AUTOMATION_LEVEL!r}"
            )
        _validate_section(entity, entity_id)
    _validate_section_tree(sections)
    for entity_id, entity in blocks.items():
        if str(entity.get("automation_level") or "") != SOURCE_ENTITY_AUTOMATION_LEVEL:
            raise SourceBlockError(
                f"source_block {entity_id} automation_level must be "
                f"{SOURCE_ENTITY_AUTOMATION_LEVEL!r}"
            )
        _validate_block(entity, entity_id)
        if str(entity.get("section_ref") or "").partition(":")[2] not in sections:
            raise SourceBlockError(
                f"source_block {entity_id} section_ref is missing: {entity.get('section_ref')!r}"
            )
        for ref in entity.get("see_also_refs") or []:
            target_kind, _, identity = str(ref).partition(":")
            if identity not in entities.get(target_kind, {}):
                raise SourceBlockError(
                    f"source_block {entity_id} see_also_ref is missing: {ref!r}"
                )


def _validate_section_tree(sections: dict[str, dict[str, dict[str, Any]]]) -> None:
    """Chapter tree: no dangling parents, no cycles, bounded depth, unique sibling order."""

    for entity_id, entity in sections.items():
        seen: set[str] = {entity_id}
        current = entity
        depth = 0
        while current.get("parent_ref") is not None:
            parent_id = str(current["parent_ref"]).partition(":")[2]
            parent_entity = sections.get(parent_id)
            if parent_entity is None:
                raise SourceBlockError(
                    f"source_section {entity_id} parent_ref is missing: {current['parent_ref']!r}"
                )
            if parent_id in seen:
                raise SourceBlockError(f"source_section {entity_id} parent chain has a cycle")
            seen.add(parent_id)
            current = parent_entity
            depth += 1
            if depth > MAX_SOURCE_SECTION_DEPTH:
                raise SourceBlockError(
                    f"source_section {entity_id} exceeds {MAX_SOURCE_SECTION_DEPTH} nesting levels"
                )
    sibling_orders: dict[str, set[int]] = {}
    for entity_id, entity in sections.items():
        parent = str(entity.get("parent_ref") or "")
        order = _positive_int(entity["order"], f"source_section {entity_id} order")
        used = sibling_orders.setdefault(parent, set())
        if order in used:
            raise SourceBlockError(
                f"source_section {entity_id} duplicates sibling order {order} under {parent or 'root'!r}"
            )
        used.add(order)


def resolve_source_target(ref: str, entities: dict[str, dict[str, dict[str, Any]]]) -> bool:
    """True when *ref* points at an entity present in the loaded bundle."""

    if not is_source_ref(ref):
        return False
    kind, _, identity = str(ref).partition(":")
    return identity in entities.get(kind, {})


def validate_bundle_source_refs(
    adventure: dict[str, Any],
    entities: dict[str, dict[str, dict[str, Any]]],
) -> None:
    """Bundle-level check: every node ``source_refs`` target must exist.

    结构闭集已由 ``validate_graph_v2``（经 ``validate_node_source_refs``）
    fail closed；本函数补齐 graph 层看不到 bundle entities 的目标存在性
    校验（悬空 source ref 不能 ready）。
    """

    if not any(
        node.get(SOURCE_REFS_FIELD) for node in adventure.get("nodes", [])
    ):
        return
    for node in adventure.get("nodes", []):
        node_id = str(node.get("id") or "")
        for index, entry in enumerate(node.get(SOURCE_REFS_FIELD) or []):
            label = f"node {node_id} {SOURCE_REFS_FIELD}[{index}]"
            if not isinstance(entry, dict) or not resolve_source_target(
                str(entry.get("ref") or ""), entities,
            ):
                raise SourceBlockError(f"{label} ref is missing in bundle: {entry!r}")


# R1-2：可声明 source_refs 的目录资源 kind 白名单——这些资源有真实投影
# 消费者（SceneProjection 把焦点场景/在场 NPC/遭遇的资源引用组合进 sources）。
# 其余 kind 声明 source_refs 一律拒绝（引用不能只进 schema，§3.2）。
RESOURCE_SOURCE_REF_KINDS = ("scene", "npc", "encounter_catalog")


def validate_resource_source_refs(
    entities: dict[str, dict[str, dict[str, Any]]],
) -> None:
    """Validate ``source_refs`` declared on catalog resources (closed set + targets).

    白名单 kind（scene / npc / encounter_catalog）的顶层 ``source_refs`` 走
    与节点相同的四字段闭集校验，且目标必须在包内；非白名单 kind（handout、
    map_location、adventure 等）声明该字段 fail closed——没有真实消费者的
    引用不能进入 schema。source 实体自身的闭集由 ``validate_source_entities``
    负责，此处跳过。
    """

    for kind, bucket in entities.items():
        if kind in (SOURCE_SECTION_KIND, SOURCE_BLOCK_KIND):
            continue
        if kind not in RESOURCE_SOURCE_REF_KINDS:
            offenders = sorted(
                entity_id for entity_id, entity in bucket.items()
                if SOURCE_REFS_FIELD in entity
            )
            if offenders:
                raise SourceBlockError(
                    f"{kind} {offenders[0]!r} declares {SOURCE_REFS_FIELD} but has no "
                    "projection consumer (allowed kinds: "
                    f"{', '.join(RESOURCE_SOURCE_REF_KINDS)})"
                )
            continue
        for entity_id, entity in bucket.items():
            raw = entity.get(SOURCE_REFS_FIELD)
            if raw is None:
                continue
            label = f"{kind} {entity_id} {SOURCE_REFS_FIELD}"
            cleaned = [
                validate_source_ref_entry(entry, f"{label}[{index}]")
                for index, entry in enumerate(_bounded_refs(raw, label))
            ]
            for index, entry in enumerate(cleaned):
                if not resolve_source_target(entry["ref"], entities):
                    raise SourceBlockError(f"{label}[{index}] ref is missing: {entry['ref']!r}")


def _bounded_refs(raw: Any, label: str) -> list[Any]:
    if not isinstance(raw, list):
        raise SourceBlockError(f"{label} must be an array")
    if len(raw) > MAX_SOURCE_REFS_PER_NODE:
        raise SourceBlockError(f"{label} exceeds {MAX_SOURCE_REFS_PER_NODE} entries")
    return raw


__all__ = [
    "MAX_SOURCE_BLOCKS",
    "MAX_SOURCE_REFS_PER_NODE",
    "MAX_SOURCE_SECTION_DEPTH",
    "MAX_SOURCE_SECTIONS",
    "RESOURCE_SOURCE_REF_KINDS",
    "SOURCE_BLOCK_ADAPTATION_RELATIONS",
    "SOURCE_BLOCK_KIND",
    "SOURCE_BLOCK_PREFIX",
    "SOURCE_BLOCK_PROVENANCE_FIELD",
    "SOURCE_BLOCK_PROVENANCE_KINDS",
    "SOURCE_BLOCK_TEXT_SHA256_FIELD",
    "SOURCE_REF_ROLES",
    "SOURCE_SECTION_KIND",
    "SOURCE_SECTION_PREFIX",
    "SourceBlockError",
    "is_source_ref",
    "resolve_source_target",
    "source_block_text_sha256",
    "validate_bundle_source_refs",
    "validate_node_source_refs",
    "validate_resource_source_refs",
    "validate_source_entities",
    "validate_source_ref_entry",
]
