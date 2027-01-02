"""R3b-2: bounded read-only source lookup before main narrative generation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.adventures.bundle import AdventureBundleLoader
from src.adventures.graph_v2 import validate_graph_v2
from src.adventures.progress import new_progress, set_scene_anchor
from src.adventures.scene_context import AdventureSceneContext
from src.adventures.source_reading import AdventureSourceReader
from src.commands.prompt_composer import PromptComposer
from src.commands.round_llm import call_llm_with_tag_retry
from src.commands.source_lookup import (
    SourceLookupSpec,
    record_source_lookup_trace,
    run_source_lookup,
    source_lookup_spec_from_context,
)
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state, table_chronicle
from src.llm.client import LLMResponse, LLMToolResponse
from src.llm.turn_policy import ProviderCapabilities, work_profile_for


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _noop_delta(_delta: str) -> None:
    return None


RITUAL_TEXT = (    "RITUAL_PROBE_SENTINEL 祭祀欧吕尔：每逢霜月，港镇居民在灯塔下点燃三盏灯，"
    "向冬之女神欧吕尔祈求风暴绕港而过。"
    + "潮声与祷词交织，灯油由书记员亲自封存。" * 32
    + " RITUAL_TAIL_SENTINEL"
)
SECRET_TEXT = "SECRET_PROBE_SENTINEL 守塔人把灯油卖给了私贩。"


def _write_lookup_bundle(tmp_path: Path) -> Path:
    package = tmp_path / "adventures" / "lookup_pkg"
    _write_json(package / "manifest.json", {
        "schema_version": 1,
        "adventure_id": "user:lookup_pkg",
        "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2",
        "world_policy": "portable",
        "recommended_world_id": "",
        "required_runtime": {"id": "test:lookup", "minimum_version": 1},
        "default_locale": "zh-CN",
        "supported_locales": ["zh-CN"],
        "reference_policy": "adventure-local",
        "context_recipe": "structured",
    })
    _write_json(package / "adventure.json", {
        "schema_version": 2,
        "kind": "adventure",
        "id": "lookup_pkg",
        "source_ref": "test:lookup_pkg",
        "automation_level": "guided",
        "format": "diceframe:adventure-graph-v2",
        "name": "Lookup Probe",
        "chapters": [{"id": "ch1", "name": "Ch1"}],
        "nodes": [{
            "id": "start_node",
            "type": "scene",
            "chapter_id": "ch1",
            "name": "港镇酒馆",
            "description": "酒馆里人们低声谈着祭祀欧吕尔与灯油。",
            "scene_ref": "scene:tavern",
            "npc_refs": ["npc:clerk"],
            "transitions": [],
            "source_refs": [
                {"ref": "source_block:terms", "role": "narration"},
                {"ref": "source_block:ritual_probe", "role": "reference",
                 "usage_hint": "玩家追问祭祀欧吕尔时查阅。"},
                {"ref": "source_section:notes", "role": "reference",
                 "usage_hint": "需要附录章节原文时查阅。"},
            ],
        }],
        "objectives": [{"id": "o1", "name": "接受委托", "node_ids": ["start_node"]}],
        "milestones": [],
        "start_node_ids": ["start_node"],
    })
    _write_json(package / "locales/zh-CN/adventure.json", {
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": "adventure", "id": "lookup_pkg"},
        "fields": {"name": "查阅测试"},
    })
    for section_id, title, order in (
        ("notes", "附录", 1),
        ("archive", "密档", 2),
    ):
        _write_json(package / f"content/source_sections/{section_id}.json", {
            "schema_version": 1,
            "kind": "source_section",
            "id": section_id,
            "source_ref": "test:lookup_pkg",
            "automation_level": "reference",
            "title": title,
            "order": order,
        })
    blocks: list[tuple[str, str, str, int, str]] = [
        ("terms", "委托条款", "notes", 1, "TERMS_SENTINEL 委托条款：预付十金币。"),
        ("ritual_probe", "祭祀欧吕尔", "notes", 2, RITUAL_TEXT),
        ("extra_a", "附录第一页甲", "notes", 3, "EXTRA_A_SENTINEL 第一页甲。"),
        ("extra_b", "附录第一页乙", "notes", 4, "EXTRA_B_SENTINEL 第一页乙。"),
        ("extra_c", "附录第二页丙", "notes", 5, "EXTRA_C_SENTINEL 第二页丙。"),
        ("secret_probe", "密档内容", "archive", 1, SECRET_TEXT),
    ]
    for block_id, name, section, order, text in blocks:
        block: dict[str, Any] = {
            "schema_version": 1,
            "kind": "source_block",
            "id": block_id,
            "source_ref": "test:lookup_pkg",
            "automation_level": "reference",
            "name": name,
            "section_ref": f"source_section:{section}",
            "order": order,
            "text": text,
            "provenance": {"kind": "authored", "revision": 1},
            "text_sha256": _sha(text),
        }
        _write_json(package / f"content/source_blocks/{block_id}.json", block)
    _write_json(package / "content/scenes/tavern.json", {
        "schema_version": 1,
        "kind": "scene",
        "id": "tavern",
        "source_ref": "test:lookup_pkg",
        "automation_level": "guided",
        "name": "港镇酒馆",
        "description": "潮气弥漫的酒馆。",
        "source_refs": [{"ref": "source_block:terms", "role": "narration"}],
    })
    _write_json(package / "content/npcs/clerk.json", {
        "schema_version": 1,
        "kind": "npc",
        "id": "clerk",
        "source_ref": "test:lookup_pkg",
        "automation_level": "guided",
        "name": "书记员",
        "description": "发愁的港务书记员。",
    })
    return package


def _bound(tmp_path: Path) -> tuple[GameInstance, AdventureSceneContext, PromptComposer, AdventureSourceReader]:
    package = _write_lookup_bundle(tmp_path)
    bundle = AdventureBundleLoader(package.parent).load("lookup_pkg")
    resolution = SimpleNamespace(bundle=bundle, binding=bundle.binding)
    context = AdventureSceneContext(lambda _inst: resolution)
    instance = GameInstance(
        game_key=("test", "source-lookup", "bot"),
        world_id="sl_world",
        rule_id="test_rule",
        language="zh-CN",
    )
    assert instance.bind_adventure(bundle.binding("sl_world")) is True
    progress = new_progress(validate_graph_v2(bundle.adventure))
    set_scene_anchor(progress, "scene:tavern")
    adventure_runtime_state.replace_progress(instance, progress)
    composer = PromptComposer(Path("prompts"), Path("templates/rules"))
    composer.set_turn_context_provider(context.turn_context_view)
    return instance, context, composer, AdventureSourceReader(bundle)


def _tool_response(refs: list[str] | None, *, tokens: int = 10, name: str = "read_adventure_source") -> LLMToolResponse:
    calls = [] if refs is None else [{"name": name, "arguments": {"refs": refs}}]
    return LLMToolResponse(tool_calls=calls, total_tokens=tokens, provider_used="fake")


class _FakeNarrativeClient:
    """Fake provider with declared read-tool capability over the real client seam."""

    capabilities = ["tool_calls", "on_demand_source_reading"]

    def __init__(
        self,
        tool_responses: list[Any] | None = None,
        *,
        narration: str = "雾里传来钟声。",
        fail_tools: bool = False,
    ) -> None:
        self.tool_responses = list(tool_responses or [])
        self.narration = narration
        self.fail_tools = fail_tools
        self.tool_calls: list[dict[str, Any]] = []
        self.stream_messages: list[str] = []
        self.deltas: list[str] = []

    async def call_tools(self, system_prompt: str, user_message: str, **kwargs: Any) -> LLMToolResponse:
        self.tool_calls.append({
            "system": system_prompt, "user": user_message,
            "tools": kwargs.get("tools"), "kwargs": kwargs,
        })
        if self.fail_tools:
            raise RuntimeError("provider_timeout")
        if not self.tool_responses:
            return _tool_response([], tokens=1)
        item = self.tool_responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def call_stream(self, *, system_prompt: str, user_message: str, temperature: float,
                          max_tokens: int, on_delta: Any) -> LLMResponse:
        del system_prompt, temperature, max_tokens
        self.stream_messages.append(user_message)
        await on_delta(self.narration)
        return LLMResponse(
            content=f"{self.narration}\n---\nNONE",
            narration=self.narration,
            state_update=None,
            memory_delta=None,
            info_asymmetry=None,
            plot_update=None,
            total_tokens=50,
            is_narration_only=False,
            provider_used="fake",
        )


async def _build_context_with_meta(
    composer: PromptComposer,
    instance: GameInstance,
    client: Any,
    message: str,
) -> tuple[str, dict[str, Any]]:
    from src.llm.turn_policy import discover_provider_capabilities

    meta: dict[str, Any] = {}
    context = await composer.build_user_context(
        instance, "SYS", [], message, provider_name="fake",
        provider_capabilities=discover_provider_capabilities(client),
        meta=meta,
    )
    return context, meta


# ---- real main-narrative path ----------------------------------------------


@pytest.mark.asyncio
async def test_followup_reads_exact_ref_and_continues_streaming_in_same_round(tmp_path) -> None:
    instance, _context, composer, _reader = _bound(tmp_path)
    client = _FakeNarrativeClient([_tool_response(["source_block:ritual_probe"], tokens=40), _tool_response([], tokens=25)])
    context, meta = await _build_context_with_meta(composer, instance, client, "再讲讲祭祀欧吕尔的来历。")

    assert isinstance(meta.get("source_reader"), AdventureSourceReader)
    spec = source_lookup_spec_from_context(instance, meta)
    assert spec is not None
    assert "source_block:ritual_probe" in spec.read_scope
    assert "source_section:notes" in spec.read_scope
    assert "source_block:secret_probe" not in spec.read_scope
    assert spec.profile.work_type != "ordinary_narration"

    before_state = instance.to_dict()
    progress_before = adventure_runtime_state.progress_snapshot(instance)
    deltas: list[str] = []

    async def _collect_delta(delta: str) -> None:
        deltas.append(delta)

    response, _data = await call_llm_with_tag_retry(
        client, instance, "SYS", context, "hp_based", [], 512,
        on_delta=_collect_delta,
        source_lookup=spec,
    )

    assert response.narration == "雾里传来钟声。"
    assert deltas and "雾里传来钟声" in "".join(deltas)
    # The same round continues streaming with the fetched full text injected.
    streamed = client.stream_messages[0]
    assert "RITUAL_PROBE_SENTINEL" in streamed and "RITUAL_TAIL_SENTINEL" in streamed
    assert len(RITUAL_TEXT) > 600 and RITUAL_TEXT in streamed
    assert "本轮查阅的设定原文" in streamed
    # Tool schema exposes one read-only function listing the approved scope.
    tool_call = client.tool_calls[0]
    assert [tool["function"]["name"] for tool in tool_call["tools"]] == ["read_adventure_source"]
    assert "source_block:ritual_probe" in tool_call["system"]
    assert "SECRET_PROBE_SENTINEL" not in streamed
    assert "source_block:secret_probe" not in tool_call["system"]

    trace = table_chronicle.last_context_trace(instance)
    lookup = trace["source_lookup"]
    assert lookup["status"] == "completed"
    assert lookup["tier"] == "standard"
    assert lookup["work_type"] == spec.profile.work_type
    assert lookup["read_scope"] == list(spec.read_scope)
    assert lookup["reads"] == [
        {"ref": "source_block:ritual_probe", "kind": "source_block", "chars": len(RITUAL_TEXT)},
    ]
    assert lookup["rejected_refs"] == [] and lookup["failed_reads"] == []
    assert [call["total_tokens"] for call in lookup["calls"]] == [40, 25]
    assert lookup["calls"][0]["tool_calls"] == 1 and lookup["calls"][0]["stage"] == "lookup"
    assert lookup["calls"][1]["tool_calls"] == 1 and lookup["calls"][1]["error_type"] == ""
    assert lookup["consent"] is True
    assert lookup["paid_extra_calls"] == 2
    assert lookup["max_tool_calls"] == spec.profile.max_tool_calls
    assert lookup["max_source_reads"] == spec.profile.max_source_reads
    assert trace["execution"]["source_lookup_status"] == "completed"
    assert trace["execution"]["tool_calls"] == 2
    assert response.source_lookup_tokens == 65

    # The lookup never mutates persisted game state, progress or reveals.
    assert instance.to_dict() == before_state
    assert adventure_runtime_state.progress_snapshot(instance) == progress_before

    # Fetched excerpts are temporary: a fresh turn without lookup has no full text.
    fresh, _meta = await _build_context_with_meta(composer, instance, client, "今天天气如何？")
    assert "RITUAL_PROBE_SENTINEL" not in fresh and "RITUAL_TAIL_SENTINEL" not in fresh


@pytest.mark.asyncio
async def test_section_page_is_injected_whole_blocks_with_next_cursor(tmp_path) -> None:
    instance, _context, composer, _reader = _bound(tmp_path)
    client = _FakeNarrativeClient([_tool_response(["source_section:notes"], tokens=12), _tool_response([], tokens=8)])
    context, meta = await _build_context_with_meta(composer, instance, client, "把附录原文念给我听。")
    spec = source_lookup_spec_from_context(instance, meta)
    assert spec is not None

    await call_llm_with_tag_retry(
        client, instance, "SYS", context, "hp_based", [], 512,
        on_delta=_noop_delta, source_lookup=spec,
    )

    streamed = client.stream_messages[0]
    for block_id in ("terms", "ritual_probe", "extra_a", "extra_b"):
        assert block_id in streamed
    assert RITUAL_TEXT in streamed
    assert "EXTRA_C_SENTINEL" not in streamed
    assert "source_block:extra_b" in streamed  # next cursor names the continuation boundary
    trace = table_chronicle.last_context_trace(instance)
    lookup = trace["source_lookup"]
    assert lookup["status"] == "completed"
    assert lookup["reads"] == [{
        "ref": "source_section:notes", "kind": "source_section",
        "chars": len("TERMS_SENTINEL 委托条款：预付十金币。") + len(RITUAL_TEXT)
        + len("EXTRA_A_SENTINEL 第一页甲。") + len("EXTRA_B_SENTINEL 第一页乙。"),
    }]


def test_built_lost_lighthouse_cross_page_block_is_read_in_full(tmp_path) -> None:
    from df_import_lighthouse_fixture import lighthouse_plan, write_lighthouse_media, write_lighthouse_source
    from src.adventures.scene_projection import project_scene_sources
    from src.content_modules.import_workspace import build_workspace_index
    from tools.df_import.v2_build import build_v2

    run_dir = tmp_path / "run"
    write_lighthouse_source(run_dir)
    write_lighthouse_media(run_dir)
    assert build_workspace_index(run_dir)["ok"] is True
    build_dir = tmp_path / "build"
    assert build_v2(lighthouse_plan(), build_dir, source_root=run_dir)["ok"] is True
    bundle = AdventureBundleLoader(build_dir / "adventures").load("lost_lighthouse")
    graph = validate_graph_v2(bundle.adventure)
    progress = new_progress(graph)
    progress["active_nodes"] = ["dock_quay"]
    progress["focused_node_id"] = "dock_quay"
    set_scene_anchor(progress, "scene:dock")
    projection = project_scene_sources(graph, progress, bundle.entities)
    refs = [entry["ref"] for entry in projection["sources"]["references"]]
    assert "source_block:lighthouse_log_delivery" in refs

    reader = AdventureSourceReader(bundle)
    full = reader.read_block("source_block:lighthouse_log_delivery")["block"]
    assert len(full["evidence"]) == 2 and full["evidence"][0]["page"] == 1 and full["evidence"][1]["page"] == 2
    assert "Entry 12" in full["text"] and "Entry 13" in full["text"]

    spec = SourceLookupSpec(
        read_scope=tuple(refs),
        profile=work_profile_for("economy", "source_reference",
                                 capabilities=ProviderCapabilities(tool_calls=True, on_demand_source_reading=True)),
        capabilities=ProviderCapabilities(provider_name="fake", tool_calls=True,
                                          on_demand_source_reading=True, limitation_codes=()),
        source_reader=reader,
        language="zh-CN",
    )
    client = _FakeNarrativeClient([_tool_response(["source_block:lighthouse_log_delivery"], tokens=30)])
    import asyncio

    result = asyncio.run(run_source_lookup(client, None, spec, user_context="把维护记录原文给我。"))
    assert result.status == "completed"
    assert result.text.count("Entry 12") == 1 and result.text.count("Entry 13") == 1
    assert full["text"] in result.text
    assert result.trace["reads"] == [{
        "ref": "source_block:lighthouse_log_delivery", "kind": "source_block", "chars": len(full["text"]),
    }]
    # Economy tier keeps its bounded exception: one call and one read.
    assert result.trace["tier"] == "economy" and result.trace["paid_extra_calls"] == 1
    assert result.trace["max_tool_calls"] == 1 and result.trace["max_source_reads"] == 1


# ---- degradation and bounds ------------------------------------------------


@pytest.mark.asyncio
async def test_out_of_scope_ref_is_rejected_and_never_read(tmp_path) -> None:
    instance, _context, composer, _reader = _bound(tmp_path)
    client = _FakeNarrativeClient([
        _tool_response(["source_block:secret_probe", "source_block:ritual_probe"], tokens=15),
        _tool_response([], tokens=5),
    ])
    context, meta = await _build_context_with_meta(composer, instance, client, "密档里写了什么？")
    spec = source_lookup_spec_from_context(instance, meta)
    assert spec is not None
    before = instance.to_dict()

    await call_llm_with_tag_retry(
        client, instance, "SYS", context, "hp_based", [], 512,
        on_delta=_noop_delta, source_lookup=spec,
    )

    trace = table_chronicle.last_context_trace(instance)
    lookup = trace["source_lookup"]
    assert lookup["status"] == "completed"
    assert lookup["rejected_refs"] == [{"ref": "source_block:secret_probe", "reason": "not_in_read_scope"}]
    assert [read["ref"] for read in lookup["reads"]] == ["source_block:ritual_probe"]
    assert "SECRET_PROBE_SENTINEL" not in client.stream_messages[0]
    assert "RITUAL_PROBE_SENTINEL" in client.stream_messages[0]
    assert instance.to_dict() == before


@pytest.mark.asyncio
async def test_read_failures_and_tool_errors_degrade_explicitly(tmp_path) -> None:
    _instance, _context, _composer, reader = _bound(tmp_path)
    capabilities = ProviderCapabilities(provider_name="fake", tool_calls=True,
                                        on_demand_source_reading=True, limitation_codes=())
    profile = work_profile_for("standard", "source_reference", capabilities=capabilities)

    # Missing in-scope block -> failed_reads; a later valid read still succeeds.
    scope = ("source_block:missing", "source_block:ritual_probe")
    spec = SourceLookupSpec(scope, profile, capabilities, reader, "zh-CN")
    client = _FakeNarrativeClient([
        _tool_response(["source_block:missing"], tokens=9),
        _tool_response(["source_block:ritual_probe"], tokens=9),
        _tool_response([], tokens=4),
    ])
    result = await run_source_lookup(client, None, spec, user_context="查一下。")
    assert result.status == "completed"
    assert result.trace["failed_reads"] == [{"ref": "source_block:missing", "error": "source_ref_unknown"}]
    assert [read["ref"] for read in result.trace["reads"]] == ["source_block:ritual_probe"]
    assert "RITUAL_PROBE_SENTINEL" in result.text

    # call_tools raises -> degraded_tool_failure, no exception escapes the round.
    failing = _FakeNarrativeClient(fail_tools=True)
    degraded = await run_source_lookup(failing, None, spec, user_context="查一下。")
    assert degraded.status == "degraded_tool_failure" and degraded.text == ""
    assert degraded.trace["calls"][0]["error_type"] == "RuntimeError"
    assert degraded.trace["paid_extra_calls"] == 1 and degraded.trace["reads"] == []

    # Malformed/unauthorized tool call -> degraded_tool_failure with typed error.
    wrong_name = _FakeNarrativeClient([_tool_response(["source_block:ritual_probe"], name="write_world")])
    bad = await run_source_lookup(wrong_name, None, spec, user_context="查一下。")
    assert bad.status == "degraded_tool_failure" and bad.text == ""
    assert bad.trace["calls"][0]["error_type"] == "unexpected_tool"

    invalid = _FakeNarrativeClient([LLMToolResponse(
        tool_calls=[{"name": "read_adventure_source", "arguments": {"refs": "not-a-list"}}],
        total_tokens=3, provider_used="fake",
    )])
    malformed = await run_source_lookup(invalid, None, spec, user_context="查一下。")
    assert malformed.status == "degraded_tool_failure"
    assert malformed.trace["calls"][0]["error_type"] == "invalid_refs"


@pytest.mark.asyncio
async def test_provider_without_read_tool_support_and_no_consent_skip_without_paid_calls(tmp_path, monkeypatch) -> None:
    instance, _context, composer, reader = _bound(tmp_path)
    context, meta = await _build_context_with_meta(composer, instance, _FakeNarrativeClient(), "继续。")
    spec = source_lookup_spec_from_context(instance, meta)
    assert spec is not None

    class _PlainClient:
        async def call(self, **kwargs: Any) -> LLMResponse:
            return LLMResponse("x", "x", None, None, None, None, 1, False, "fake")

    # No call_tools at all -> unsupported provider, no model call attempted.
    unsupported = SourceLookupSpec(spec.read_scope, spec.profile,
                                   ProviderCapabilities(provider_name="plain", tool_calls=False),
                                   reader, "zh-CN")
    result = await run_source_lookup(_PlainClient(), instance, unsupported, user_context=context)
    assert result.status == "degraded_provider_unsupported"
    assert result.trace["consent"] is True and result.trace["paid_extra_calls"] == 0
    assert result.trace["calls"] == [] and result.text == ""

    # Declared tool_calls but no on-demand reading declaration -> still unsupported.
    partial = SourceLookupSpec(
        spec.read_scope, spec.profile,
        ProviderCapabilities(provider_name="partial", tool_calls=True, on_demand_source_reading=False),
        reader, "zh-CN",
    )
    client = _FakeNarrativeClient([_tool_response(["source_block:ritual_probe"])])
    partial_result = await run_source_lookup(client, instance, partial, user_context=context)
    assert partial_result.status == "degraded_provider_unsupported"
    assert client.tool_calls == []

    # Explicit opt-out: no paid extra call, status and trace record consent=False.
    monkeypatch.setenv("TRPG_SOURCE_LOOKUP_CONSENT", "0")
    client2 = _FakeNarrativeClient([_tool_response(["source_block:ritual_probe"])])
    opted_out = await run_source_lookup(client2, instance, spec, user_context=context)
    assert opted_out.status == "skipped_no_consent"
    assert opted_out.trace["consent"] is False and opted_out.trace["paid_extra_calls"] == 0
    assert client2.tool_calls == []
    record_source_lookup_trace(instance, opted_out)
    trace = table_chronicle.last_context_trace(instance)
    assert trace["source_lookup"]["status"] == "skipped_no_consent"
    assert trace["execution"]["source_lookup_status"] == "skipped_no_consent"
    assert trace["execution"]["tool_calls"] == 0


@pytest.mark.asyncio
async def test_skipped_statuses_for_empty_scope_and_profile(tmp_path) -> None:
    _instance, _context, _composer, reader = _bound(tmp_path)
    capabilities = ProviderCapabilities(provider_name="fake", tool_calls=True,
                                        on_demand_source_reading=True, limitation_codes=())
    client = _FakeNarrativeClient([_tool_response(["source_block:ritual_probe"])])

    empty_scope = SourceLookupSpec((), work_profile_for("standard", "source_reference", capabilities=capabilities),
                                   capabilities, reader, "zh-CN")
    no_refs = await run_source_lookup(client, None, empty_scope, user_context="继续。")
    assert no_refs.status == "skipped_no_references" and no_refs.text == ""
    assert client.tool_calls == []

    narration_profile = work_profile_for("standard", "ordinary_narration", capabilities=capabilities)
    narration_spec = SourceLookupSpec(("source_block:ritual_probe",), narration_profile, capabilities, reader, "zh-CN")
    disallowed = await run_source_lookup(client, None, narration_spec, user_context="继续。")
    assert disallowed.status == "skipped_profile_disallows_lookup"
    assert client.tool_calls == []

    from dataclasses import replace

    zero_calls = replace(
        work_profile_for("standard", "source_reference", capabilities=capabilities),
        max_tool_calls=0,
    )
    zero_spec = SourceLookupSpec(("source_block:ritual_probe",), zero_calls, capabilities, reader, "zh-CN")
    zero = await run_source_lookup(client, None, zero_spec, user_context="继续。")
    assert zero.status == "skipped_profile_disallows_lookup"
    assert client.tool_calls == []

    # Legacy/absent meta never builds a lookup spec.
    assert source_lookup_spec_from_context(None, {}) is None
    assert source_lookup_spec_from_context(None, {"recipe": "legacy"}) is None


@pytest.mark.asyncio
async def test_tiers_share_scope_reader_and_secret_boundary_with_different_budgets(tmp_path) -> None:
    _instance, _context, _composer, reader = _bound(tmp_path)
    capabilities = ProviderCapabilities(provider_name="fake", tool_calls=True,
                                        on_demand_source_reading=True, limitation_codes=())
    scope = ("source_block:ritual_probe", "source_block:extra_a", "source_section:notes")
    traces: dict[str, dict[str, Any]] = {}
    for tier in ("economy", "standard", "enhanced"):
        profile = work_profile_for(tier, "source_reference", capabilities=capabilities)
        spec = SourceLookupSpec(scope, profile, capabilities, reader, "zh-CN")
        # Ask for an out-of-scope secret plus in-scope refs, then stop.
        client = _FakeNarrativeClient([
            _tool_response(["source_block:secret_probe", "source_block:ritual_probe", "source_block:extra_a"], tokens=11),
            _tool_response(["source_block:secret_probe", "source_section:notes"], tokens=7),
            _tool_response([], tokens=3),
        ])
        result = await run_source_lookup(client, None, spec, user_context="告诉我原文。")
        traces[tier] = result.trace
        assert result.trace["tier"] == tier
        assert result.trace["read_scope"] == list(scope)
        assert all(entry["ref"] != "source_block:secret_probe" for entry in result.trace["reads"])
        assert all("SECRET_PROBE_SENTINEL" not in msg["system"] for msg in client.tool_calls)
        assert "SECRET_PROBE_SENTINEL" not in result.text
        assert result.trace["rejected_refs"], tier
        assert len(result.trace["reads"]) <= profile.max_source_reads
        assert len(result.trace["calls"]) <= profile.max_tool_calls
        assert len(result.trace["calls"]) <= max(1, profile.max_model_calls - 1)
        # Every tier reads the exact same full block text through the same reader.
        if result.trace["reads"]:
            assert "RITUAL_PROBE_SENTINEL" in result.text
            assert RITUAL_TEXT in result.text

    assert traces["economy"]["status"] == "limit_reached"
    assert len(traces["economy"]["reads"]) == 1
    assert [read["ref"] for read in traces["economy"]["reads"]] == ["source_block:ritual_probe"]
    assert traces["standard"]["status"] == "completed"
    assert len(traces["standard"]["reads"]) == 3
    assert len(traces["standard"]["calls"]) == 2
    assert traces["enhanced"]["status"] == "completed"
    assert len(traces["enhanced"]["reads"]) == 3
    assert len(traces["enhanced"]["calls"]) == 3
    assert sum(call["total_tokens"] for call in traces["economy"]["calls"]) < sum(
        call["total_tokens"] for call in traces["standard"]["calls"]
    ) < sum(call["total_tokens"] for call in traces["enhanced"]["calls"])
    assert traces["economy"]["max_tool_calls"] <= traces["standard"]["max_tool_calls"] <= traces["enhanced"]["max_tool_calls"]
    assert traces["economy"]["max_source_reads"] <= traces["standard"]["max_source_reads"] <= traces["enhanced"]["max_source_reads"]
