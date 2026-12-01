"""三轮复审验收（#788 择优部分）：压缩兜底合法性与首条任务结构保留。

计费聚合与失败链上报由 usage ledger（fix/agent-budget-ledger）负责；
本文件只钉住上下文压缩的三个契约。
"""
from __future__ import annotations

import json
import sys

from src.webui.services.assistant_agent_framework import (
    HISTORY_RECENT_MESSAGES,
    HISTORY_TOTAL_CHARS,
    _bound_history,
    _compact_json_text,
)


def test_compact_fallback_always_produces_valid_json_within_limit():
    """review 第三轮 P1-2 复现：密集反斜杠 + 嵌套 JSON 的兜底必须合法且在限内。"""
    nasty = {"ids": [{"id": "a" * 60 + "\\\\" + f"{i}", "note": "\"quoted\" \\ backslash"}
                     for i in range(20)], "payload": "汉" * 4000}
    text = json.dumps(nasty, ensure_ascii=False)
    bounded = _compact_json_text(text, 4000)
    assert len(bounded) <= 4000, len(bounded)
    json.loads(bounded)  # 必须合法


def test_bound_history_keeps_first_task_structure_with_huge_payload():
    """80K 首条 JSON + 6×12K 观察：首条 kind/parts/任务目标保留，总量有界。"""
    payload = json.dumps({
        "goal": "FIRST_TASK_GOAL",
        "conversation": [{"role": "user", "content": "汉" * 8000}] * 12,
        "capability_catalog": {"capabilities": [
            {"name": f"cap_{i:03}", "label": "L" * 300} for i in range(160)],
        },
    }, ensure_ascii=False)
    first = {"kind": "request",
             "parts": [{"part_kind": "user-prompt", "content": payload}]}
    messages = [first] + [
        {"kind": "request",
         "parts": [{"part_kind": "tool-return", "content": json.dumps(
             {"ok": True, "data": "汉" * 12000})}]} for _ in range(6)]
    bounded = _bound_history(messages)
    wire = json.dumps(bounded, ensure_ascii=False)
    assert len(wire) <= HISTORY_TOTAL_CHARS + len(payload) // 2, len(wire)
    assert "FIRST_TASK_GOAL" in wire
    assert all("parts" in message for message in bounded)
    first_bounded = json.dumps(bounded[0], ensure_ascii=False)
    # 首条经结构化压缩而非截断：合法 JSON 且保留目标标记
    assert json.loads(first_bounded)  # 合法
    assert "FIRST_TASK_GOAL" in first_bounded


def test_describe_large_schema_keeps_parameter_contracts():
    """review 第三轮 P2-3：describe 大 schema 压缩保留参数名 / 类型 / required。"""
    sys.path.insert(0, ".")
    from src.webui.services.assistant_agent import _bounded_observation
    props = {f"param_{i}": {"type": "string", "description": "描述" * 300,
             "enum": ["a", "b"]} for i in range(40)}
    result = {"name": "big_action", "label": "Big", "effect": "write",
              "version": 3, "parameters": {"type": "object",
              "required": ["param_0", "param_1"], "properties": props}}
    bounded = json.loads(_bounded_observation(result, limit=4000))
    assert bounded["name"] == "big_action"
    params = bounded["parameters"]
    assert params["schema_truncated"] is True
    assert set(params["required"]) == {"param_0", "param_1"}
    assert len(params["properties"]) == 40
    assert params["properties"]["param_0"]["type"] == "string"
    assert params["properties"]["param_0"]["required"] is True
    assert json.dumps(bounded, ensure_ascii=False) and len(json.dumps(bounded)) <= 6000


def _file_read(index: int, chars: int = 2500) -> dict:
    body = "汉" * chars
    return {"kind": "request", "parts": [
        {"part_kind": "user-prompt", "content": f"读取第 {index} 章"},
        {"part_kind": "tool-call", "tool_name": "creator_project_read_file",
         "args": {"path": f"manuscript/ch{index:02d}.md"}},
        {"part_kind": "tool-return", "tool_name": "creator_project_read_file", "content": {
            "ok": True, "project_id": "p-demo", "revision": 7,
            "path": f"manuscript/ch{index:02d}.md", "file_hash": f"hash{index:02d}",
            "offset": 0, "end_offset": chars, "total_chars": 9999,
            "has_more": True, "content": body}},
    ]}


def _conversation_turn(index: int) -> dict:
    return {"kind": "response", "parts": [
        {"part_kind": "text", "content": f"CHATTURN{index} " + "说明" * 200}]}


def _bound_score(messages: list) -> tuple[int, list]:
    bounded = _bound_history(messages)
    return len(json.dumps(bounded, ensure_ascii=False)), bounded


def test_re_readable_source_is_evicted_before_conversation():
    """可重读的工程正文先降级为定位器；对话轮次在它用尽前不被丢弃。"""
    history = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "任务目标"}]}]
    for index in range(24):
        history.append(_file_read(index))
        history.append(_conversation_turn(index))

    total, bounded = _bound_score(history)
    assert total <= HISTORY_TOTAL_CHARS + 4_000, total
    wire = json.dumps(bounded, ensure_ascii=False)

    # 每一轮对话都还在：淘汰顺序先吃可重读的正文，而不是先吃对话。
    assert all(f"CHATTURN{index}" in wire for index in range(24))
    # 确实用到了定位器降级，而不是整条丢弃。
    omitted = [part for message in bounded for part in message.get("parts", [])
               if part.get("part_kind") == "tool-return"
               and isinstance(part.get("content"), dict) and part["content"].get("content_omitted")]
    assert omitted, "应至少有一条观察被降级为定位器"


def test_evicted_source_keeps_every_recovery_anchor():
    """降级只丢正文：path / revision / offset / file_hash 必须原样留着。"""
    history = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "任务"}]}]
    for index in range(20):
        history.append(_file_read(index))
        history.append(_conversation_turn(index))

    _, bounded = _bound_score(history)
    locators = [part["content"] for message in bounded for part in message.get("parts", [])
                if part.get("part_kind") == "tool-return"
                and isinstance(part.get("content"), dict) and part["content"].get("content_omitted")]
    assert locators
    for content in locators:
        assert "content" not in content
        assert content["path"].startswith("manuscript/")
        assert content["revision"] == 7
        assert content["file_hash"].startswith("hash")
        assert content["end_offset"] == 2500
        assert content["total_chars"] == 9999


def test_structural_keys_survive_observation_compaction():
    """非可重读的工具返回做结构化压缩时，身份与状态键不得被截断。"""
    long_id = "draft-" + "a" * 400
    history = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "任务"}]}]
    for index in range(18):
        history.append({"kind": "request", "parts": [
            {"part_kind": "tool-return", "tool_name": "read_catalog", "content": {
                "ok": True, "id": long_id, "revision": 12345,
                "draft_id": long_id, "rows": [{"name": f"row{i}", "body": "汉" * 900}
                                               for i in range(12)]}}]})
        history.append(_conversation_turn(index))

    _, bounded = _bound_score(history)
    wire = json.dumps(bounded, ensure_ascii=False)
    assert json.loads(wire)  # 合法 JSON
    for message in bounded:
        for part in message.get("parts", []):
            content = part.get("content")
            if part.get("part_kind") == "tool-return" and isinstance(content, dict):
                assert content["id"] == long_id
                assert content["draft_id"] == long_id
                assert content["revision"] == 12345


def test_recent_window_keeps_exact_ranges_untouched():
    """最近窗口里的工程读取必须保留精确正文：它带着 file_hash，是补丁的依据。"""
    history = [{"kind": "request", "parts": [{"part_kind": "user-prompt", "content": "任务"}]}]
    for index in range(10):
        history.append(_file_read(index))

    bounded = _bound_history(history)
    tail = [part for message in bounded[-HISTORY_RECENT_MESSAGES:]
            for part in message.get("parts", []) if part.get("part_kind") == "tool-return"]
    assert not any(isinstance(part.get("content"), dict)
                   and part["content"].get("content_omitted") for part in tail)
