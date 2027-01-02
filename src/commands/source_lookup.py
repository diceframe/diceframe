"""Bounded read-only source lookup before main narrative generation (R3b-2).

Only the structured recipe with an approved ``read_scope`` (the projection's
references whitelist), a read-only ``AdventureSourceReader``, a provider that
declares tool calling + on-demand source reading, and explicit consent may issue
extra paid tool calls. The loop is bounded by the R3a-2 ``TurnWorkProfile``:
``min(max_tool_calls, max(1, max_model_calls - 1))`` model calls and at most
``max_source_reads`` accumulated reads. Every ref must be an exact member of
``read_scope``; reads never write state, advance progress, or reveal anything,
and the fetched full text is only appended to this turn's user context while the
GM-only context trace records the lookup.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any

from src.adventures.source_reading import (
    SOURCE_BLOCK_KIND,
    SOURCE_BLOCK_PREFIX,
    SOURCE_SECTION_KIND,
    SOURCE_SECTION_PREFIX,
    AdventureSourceReader,
    SourceReadingError,
)
from src.engine.modules import table_chronicle
from src.llm.source_lookup import (
    READ_SOURCE_TOOL_NAME,
    format_lookup_injection,
    format_source_block,
    format_source_section_page,
    read_source_tool,
    source_lookup_system_prompt,
)
from src.llm.turn_policy import ProviderCapabilities, TurnWorkProfile

logger = logging.getLogger("trpg")

SOURCE_LOOKUP_CONSENT_ENV = "TRPG_SOURCE_LOOKUP_CONSENT"
DEFAULT_LOOKUP_MAX_TOKENS = 512
MAX_REFS_PER_CALL = 16

LOOKUP_STATUSES = (
    "completed",
    "skipped_no_references",
    "skipped_no_consent",
    "skipped_profile_disallows_lookup",
    "degraded_provider_unsupported",
    "degraded_tool_failure",
    "limit_reached",
)


def source_lookup_consent_enabled() -> bool:
    """Explicit opt-out via ``TRPG_SOURCE_LOOKUP_CONSENT=0``; default allows."""
    raw = os.getenv(SOURCE_LOOKUP_CONSENT_ENV, "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class SourceLookupSpec:
    """Everything one main-narrative turn may look up (no provider client here)."""

    read_scope: tuple[str, ...]
    profile: TurnWorkProfile
    capabilities: ProviderCapabilities
    source_reader: Any
    language: str = "zh-CN"


@dataclass
class SourceLookupResult:
    status: str
    text: str
    trace: dict[str, Any]
    total_tokens: int = 0
    tool_call_count: int = 0


def source_lookup_spec_from_context(instance: Any, meta: Any) -> SourceLookupSpec | None:
    """Build the lookup spec from the structured build meta; legacy gets ``None``."""
    if not isinstance(meta, dict) or meta.get("recipe") != "structured":
        return None
    profile = meta.get("profile")
    capabilities = meta.get("capabilities")
    projection = meta.get("projection")
    if profile is None or capabilities is None or not isinstance(projection, dict):
        return None
    sources = projection.get("sources")
    raw_refs = sources.get("references") if isinstance(sources, dict) else None
    scope = tuple(
        str(entry.get("ref"))
        for entry in (raw_refs if isinstance(raw_refs, list) else [])
        if isinstance(entry, dict) and entry.get("ref")
    )
    return SourceLookupSpec(
        read_scope=scope,
        profile=profile,
        capabilities=capabilities,
        source_reader=meta.get("source_reader"),
        language=str(getattr(instance, "language", "zh-CN") or "zh-CN"),
    )


def _base_trace(spec: SourceLookupSpec, *, consent: bool) -> dict[str, Any]:
    return {
        "status": "",
        "tier": spec.profile.tier,
        "work_type": spec.profile.work_type,
        "read_scope": list(spec.read_scope),
        "calls": [],
        "reads": [],
        "rejected_refs": [],
        "failed_reads": [],
        "max_tool_calls": spec.profile.max_tool_calls,
        "max_source_reads": spec.profile.max_source_reads,
        "consent": consent,
        "paid_extra_calls": 0,
    }


def _finish(
    status: str,
    trace: dict[str, Any],
    *,
    language: str,
    excerpts: list[str],
    total_tokens: int,
    tool_call_count: int,
) -> SourceLookupResult:
    trace["status"] = status
    trace["paid_extra_calls"] = len(trace["calls"])
    return SourceLookupResult(
        status=status,
        text=format_lookup_injection(language, excerpts) if status not in {
            "skipped_no_consent", "skipped_no_references",
            "skipped_profile_disallows_lookup", "degraded_provider_unsupported",
        } else "",
        trace=trace,
        total_tokens=total_tokens,
        tool_call_count=tool_call_count,
    )


def _requested_refs(raw_calls: list[Any]) -> list[str]:
    if len(raw_calls) > MAX_REFS_PER_CALL:
        raise ValueError("too_many_tool_calls")
    refs: list[str] = []
    for call in raw_calls:
        if not isinstance(call, dict):
            raise ValueError("invalid_tool_call")
        if str(call.get("name") or "") != READ_SOURCE_TOOL_NAME:
            raise ValueError("unexpected_tool")
        arguments = call.get("arguments")
        if not isinstance(arguments, dict):
            raise ValueError("invalid_arguments")
        if set(arguments) - {"refs"}:
            raise ValueError("unknown_argument")
        raw_refs = arguments.get("refs")
        if not isinstance(raw_refs, list) or len(raw_refs) > MAX_REFS_PER_CALL:
            raise ValueError("invalid_refs")
        for item in raw_refs:
            if not isinstance(item, str):
                raise ValueError("invalid_refs")
            refs.append(item)
    return refs


def _read_ref(reader: Any, ref: str, language: str) -> tuple[str, str, int]:
    if ref.startswith(SOURCE_BLOCK_PREFIX):
        payload = reader.read_block(ref)
        block = payload.get("block") if isinstance(payload, dict) else None
        if not isinstance(block, dict):
            raise SourceReadingError("source_ref_invalid", "block payload missing")
        text = str(block.get("text") or "")
        return format_source_block(language, str(payload.get("ref") or ref), block), SOURCE_BLOCK_KIND, len(text)
    if ref.startswith(SOURCE_SECTION_PREFIX):
        payload = reader.read_section(ref)
        blocks = payload.get("blocks") if isinstance(payload, dict) else None
        if not isinstance(blocks, list):
            raise SourceReadingError("source_ref_invalid", "section payload missing")
        chars = sum(len(str(block.get("text") or "")) for block in blocks if isinstance(block, dict))
        return format_source_section_page(language, payload), SOURCE_SECTION_KIND, chars
    raise SourceReadingError("source_ref_invalid", "ref is neither a block nor a section")


def _error_code(exc: BaseException) -> str:
    code = getattr(exc, "code", "")
    if isinstance(code, str) and code:
        return code
    return type(exc).__name__


async def run_source_lookup(
    llm_client: Any,
    instance: Any,
    spec: SourceLookupSpec,
    *,
    user_context: str = "",
) -> SourceLookupResult:
    """Run the bounded read-only lookup loop and return the temporary block + trace."""
    del instance  # read-only: no state, progress or reveal is ever written here
    consent = source_lookup_consent_enabled()
    trace = _base_trace(spec, consent=consent)
    language = spec.language or "zh-CN"

    if not consent:
        return _finish(
            "skipped_no_consent", trace, language=language, excerpts=[],
            total_tokens=0, tool_call_count=0,
        )
    if not spec.read_scope:
        return _finish(
            "skipped_no_references", trace, language=language, excerpts=[],
            total_tokens=0, tool_call_count=0,
        )
    if str(spec.profile.work_type) == "ordinary_narration":
        return _finish(
            "skipped_profile_disallows_lookup", trace, language=language, excerpts=[],
            total_tokens=0, tool_call_count=0,
        )
    capabilities = spec.capabilities
    call_tools = getattr(llm_client, "call_tools", None)
    if (
        spec.source_reader is None
        or not bool(getattr(capabilities, "tool_calls", False))
        or not bool(getattr(capabilities, "on_demand_source_reading", False))
        or not callable(call_tools)
    ):
        return _finish(
            "degraded_provider_unsupported", trace, language=language, excerpts=[],
            total_tokens=0, tool_call_count=0,
        )
    if (
        spec.profile.max_tool_calls < 1
        or spec.profile.max_source_reads < 1
        or spec.profile.max_model_calls < 2
    ):
        return _finish(
            "skipped_profile_disallows_lookup", trace, language=language, excerpts=[],
            total_tokens=0, tool_call_count=0,
        )

    calls_limit = min(spec.profile.max_tool_calls, max(1, spec.profile.max_model_calls - 1))
    reads_limit = spec.profile.max_source_reads
    scope_set = set(spec.read_scope)
    system_prompt = source_lookup_system_prompt(language, spec.read_scope)
    tools = [read_source_tool(language)]
    max_tokens = max(
        64, min(DEFAULT_LOOKUP_MAX_TOKENS, int(spec.profile.max_output_tokens or DEFAULT_LOOKUP_MAX_TOKENS)),
    )
    excerpts: list[str] = []
    reads_by_ref: dict[str, str] = {}
    reads_used = 0
    total_tokens = 0
    tool_call_count = 0
    status = "completed"
    stopped = False

    for _call_index in range(calls_limit):
        message = user_context
        if excerpts:
            observed = format_lookup_injection(language, excerpts)
            message = f"{message}\n\n{observed}" if message else observed
        entry: dict[str, Any] = {
            "stage": "lookup", "total_tokens": 0, "tool_calls": 0, "error_type": "",
        }
        trace["calls"].append(entry)
        try:
            response = await call_tools(
                system_prompt,
                message,
                tools=tools,
                max_tokens=max_tokens,
                temperature=0.0,
                force_tool_choice=True,
            )
        except Exception as exc:  # noqa: BLE001 - provider failure degrades, never aborts the round
            entry["error_type"] = _error_code(exc)
            status = "degraded_tool_failure"
            logger.warning("Source lookup: tool call failed, degrading (%s)", entry["error_type"])
            stopped = True
            break
        response_tokens = int(getattr(response, "total_tokens", 0) or 0)
        raw_calls = getattr(response, "tool_calls", None)
        raw_calls = raw_calls if isinstance(raw_calls, list) else []
        total_tokens += response_tokens
        tool_call_count += len(raw_calls)
        entry["total_tokens"] = response_tokens
        entry["tool_calls"] = len(raw_calls)
        try:
            refs = _requested_refs(raw_calls)
        except ValueError as exc:
            entry["error_type"] = str(exc)
            status = "degraded_tool_failure"
            logger.warning("Source lookup: invalid tool call, degrading (%s)", entry["error_type"])
            stopped = True
            break
        if not refs:
            break
        hit_read_limit = False
        for ref in refs:
            if ref in reads_by_ref:
                continue
            if ref not in scope_set:
                trace["rejected_refs"].append({"ref": ref, "reason": "not_in_read_scope"})
                continue
            if reads_used >= reads_limit:
                hit_read_limit = True
                break
            reads_used += 1
            try:
                rendered, kind, chars = _read_ref(spec.source_reader, ref, language)
            except SourceReadingError as exc:
                trace["failed_reads"].append({"ref": ref, "error": _error_code(exc)})
                continue
            except Exception as exc:  # noqa: BLE001 - malformed bundle data degrades one read only
                trace["failed_reads"].append({"ref": ref, "error": _error_code(exc)})
                continue
            trace["reads"].append({"ref": ref, "kind": kind, "chars": chars})
            reads_by_ref[ref] = rendered
            excerpts.append(rendered)
        if hit_read_limit:
            status = "limit_reached"
            stopped = True
            break
    if not stopped:
        status = "completed"

    logger.info(
        "Source lookup: status=%s calls=%d reads=%d rejected=%d failed=%d",
        status, len(trace["calls"]), len(trace["reads"]),
        len(trace["rejected_refs"]), len(trace["failed_reads"]),
    )
    return _finish(
        status, trace, language=language, excerpts=excerpts,
        total_tokens=total_tokens, tool_call_count=tool_call_count,
    )


def record_source_lookup_trace(instance: Any, result: SourceLookupResult) -> None:
    """Merge the lookup trace into the GM-only context trace and execution block."""
    existing = table_chronicle.last_context_trace(instance)
    trace: dict[str, Any] = dict(existing) if isinstance(existing, dict) else {}
    trace["source_lookup"] = result.trace
    execution = trace.get("execution")
    if not isinstance(execution, dict):
        execution = {}
    execution["source_lookup_status"] = result.status
    execution["tool_calls"] = result.tool_call_count
    trace["execution"] = execution
    table_chronicle.record_context_trace(instance, trace)


__all__ = [
    "DEFAULT_LOOKUP_MAX_TOKENS",
    "LOOKUP_STATUSES",
    "MAX_REFS_PER_CALL",
    "SOURCE_LOOKUP_CONSENT_ENV",
    "SourceLookupResult",
    "SourceLookupSpec",
    "record_source_lookup_trace",
    "run_source_lookup",
    "source_lookup_consent_enabled",
    "source_lookup_spec_from_context",
]
