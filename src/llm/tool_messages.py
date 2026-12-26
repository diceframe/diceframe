"""Provider-agnostic multi-turn tool-calling message conversion & SSE stream parsers.

Keeps ``src/llm/client.py`` focused on transport orchestration while providing
native multi-turn ``messages[]`` serialization (OpenAI Chat Completions,
Anthropic Messages with prompt-cache breakpoints, and OpenAI Responses input)
plus streaming SSE accumulators for tool-calling turns.
"""
from __future__ import annotations

import codecs
import json
from collections.abc import Awaitable, Callable
from typing import Any


def _json_str(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def to_openai_messages(
    system_prompt: str,
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert normalized multi-turn tool messages into OpenAI Chat Completions format."""
    result: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    for item in messages:
        role = str(item.get("role") or "")
        if role == "user":
            content = str(item.get("content") or "")
            if content:
                result.append({"role": "user", "content": content})
        elif role == "assistant":
            entry: dict[str, Any] = {"role": "assistant"}
            text = str(item.get("content") or "")
            raw_calls = item.get("tool_calls") or []
            if text or not raw_calls:
                entry["content"] = text
            else:
                entry["content"] = None
            if raw_calls:
                entry["tool_calls"] = [
                    {
                        "id": str(call.get("id") or f"call_{idx}"),
                        "type": "function",
                        "function": {
                            "name": str(call.get("name") or ""),
                            "arguments": _json_str(call.get("arguments") or {}),
                        },
                    }
                    for idx, call in enumerate(raw_calls)
                ]
            result.append(entry)
        elif role == "tool":
            result.append({
                "role": "tool",
                "tool_call_id": str(item.get("tool_call_id") or ""),
                "content": _json_str(item.get("content") if item.get("content") is not None else ""),
            })
    return result


def to_anthropic_messages(
    messages: list[dict[str, Any]],
    *,
    cache_min_chars: int = 1024,
) -> list[dict[str, Any]]:
    """Convert normalized multi-turn tool messages into Anthropic Messages format.

    Merges consecutive same-role messages (required by Anthropic API) and places
    an ephemeral prompt-cache breakpoint on the latest stable user/tool-result
    turn when the conversation prefix is large enough to benefit from caching.
    """
    converted: list[dict[str, Any]] = []

    def append_block(role: str, block: dict[str, Any]) -> None:
        if converted and converted[-1]["role"] == role:
            converted[-1]["content"].append(block)
        else:
            converted.append({"role": role, "content": [block]})

    for item in messages:
        role = str(item.get("role") or "")
        if role == "user":
            text = str(item.get("content") or "")
            if text:
                append_block("user", {"type": "text", "text": text})
        elif role == "assistant":
            text = str(item.get("content") or "")
            if text:
                append_block("assistant", {"type": "text", "text": text})
            for idx, call in enumerate(item.get("tool_calls") or []):
                args = call.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except (ValueError, TypeError):
                        args = {}
                if not isinstance(args, dict):
                    args = {}
                append_block("assistant", {
                    "type": "tool_use",
                    "id": str(call.get("id") or f"toolu_{idx}"),
                    "name": str(call.get("name") or ""),
                    "input": args,
                })
        elif role == "tool":
            append_block("user", {
                "type": "tool_result",
                "tool_use_id": str(item.get("tool_call_id") or ""),
                "content": _json_str(item.get("content") if item.get("content") is not None else ""),
            })

    # Place one ephemeral cache breakpoint on the latest user/tool-result block
    # when prefix size is substantial so subsequent tool turns hit KV cache.
    if len(converted) >= 2 and len(json.dumps(converted, ensure_ascii=False)) >= cache_min_chars:
        for entry in reversed(converted):
            if entry["role"] == "user" and entry["content"]:
                entry["content"][-1] = {
                    **entry["content"][-1],
                    "cache_control": {"type": "ephemeral"},
                }
                break
    return converted


def to_responses_input(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert normalized multi-turn tool messages into OpenAI Responses API input items."""
    items: list[dict[str, Any]] = []
    for item in messages:
        role = str(item.get("role") or "")
        if role == "user":
            text = str(item.get("content") or "")
            if text:
                items.append({"role": "user", "content": text})
        elif role == "assistant":
            text = str(item.get("content") or "")
            if text:
                items.append({"role": "assistant", "content": text})
            for idx, call in enumerate(item.get("tool_calls") or []):
                items.append({
                    "type": "function_call",
                    "call_id": str(call.get("id") or f"call_{idx}"),
                    "name": str(call.get("name") or ""),
                    "arguments": _json_str(call.get("arguments") or {}),
                })
        elif role == "tool":
            items.append({
                "type": "function_call_output",
                "call_id": str(item.get("tool_call_id") or ""),
                "output": _json_str(item.get("content") if item.get("content") is not None else ""),
            })
    return items


async def consume_openai_tool_stream(
    resp: Any,
    *,
    on_text_delta: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[str, list[dict[str, Any]], str | None, dict[str, Any] | None]:
    """Consume an OpenAI-compatible SSE stream carrying text and/or tool_calls.

    Returns ``(content, raw_tool_calls, finish_reason, usage)``.
    Buffers ``<think>...</think>`` tags so reasoning tokens never leak to text deltas.
    """
    content_parts: list[str] = []
    tool_builders: dict[int, dict[str, Any]] = {}
    finish_reason: str | None = None
    usage: dict[str, Any] | None = None
    in_think = False
    pending_text = ""

    async def emit_safe_text(chunk: str) -> None:
        nonlocal in_think, pending_text
        if not chunk:
            return
        content_parts.append(chunk)
        if on_text_delta is None or tool_builders:
            return
        buf = pending_text + chunk
        pending_text = ""
        while buf:
            if in_think:
                end_idx = buf.find("</think>")
                if end_idx < 0:
                    # Keep tail in case closing tag splits across chunks
                    pending_text = buf[-8:]
                    return
                buf = buf[end_idx + len("</think>"):]
                in_think = False
                continue
            start_idx = buf.find("<think>")
            if start_idx >= 0:
                before = buf[:start_idx]
                if before:
                    await on_text_delta(before)
                buf = buf[start_idx + len("<think>"):]
                in_think = True
                continue
            # Guard partial "<think>" prefix at chunk boundary
            tail_hold = 0
            for k in range(min(6, len(buf)), 0, -1):
                if "<think>".startswith(buf[-k:]):
                    tail_hold = k
                    break
            emit_part = buf[:-tail_hold] if tail_hold else buf
            pending_text = buf[-tail_hold:] if tail_hold else ""
            if emit_part:
                await on_text_delta(emit_part)
            return

    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    buffer = ""
    async for raw_bytes in resp.content.iter_any():
        buffer += decoder.decode(raw_bytes)
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if payload == "[DONE]":
                continue
            try:
                chunk = json.loads(payload)
            except ValueError:
                continue
            if isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
            choices = chunk.get("choices") or []
            if not choices or not isinstance(choices[0], dict):
                continue
            choice = choices[0]
            if choice.get("finish_reason"):
                finish_reason = str(choice["finish_reason"])
            delta = choice.get("delta") or {}
            if not isinstance(delta, dict):
                continue
            raw_calls = delta.get("tool_calls")
            if isinstance(raw_calls, list):
                for item in raw_calls:
                    if not isinstance(item, dict):
                        continue
                    idx = int(item.get("index", 0) or 0)
                    slot = tool_builders.setdefault(idx, {
                        "id": "",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    })
                    if item.get("id"):
                        slot["id"] = str(item["id"])
                    fn = item.get("function")
                    if isinstance(fn, dict):
                        if fn.get("name"):
                            slot["function"]["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            slot["function"]["arguments"] += str(fn["arguments"])
            text = delta.get("content")
            if isinstance(text, str) and text:
                await emit_safe_text(text)

    tail = decoder.decode(b"", final=True)
    if tail:
        buffer += tail
    if pending_text and not in_think and on_text_delta is not None and not tool_builders:
        await on_text_delta(pending_text)

    ordered_calls = [tool_builders[idx] for idx in sorted(tool_builders)]
    return "".join(content_parts).strip(), ordered_calls, finish_reason, usage


async def consume_anthropic_tool_stream(
    resp: Any,
    *,
    on_text_delta: Callable[[str], Awaitable[None]] | None = None,
) -> tuple[str, list[dict[str, Any]], str | None, dict[str, int]]:
    """Consume an Anthropic Messages SSE stream carrying text and/or tool_use blocks.

    Returns ``(content, calls, stop_reason, usage_dict)``.
    """
    content_parts: list[str] = []
    blocks: dict[int, dict[str, Any]] = {}
    stop_reason: str | None = None
    usage_dict: dict[str, int] = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }

    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    buffer = ""
    async for raw_bytes in resp.content.iter_any():
        buffer += decoder.decode(raw_bytes)
        while "\n" in buffer:
            line, buffer = buffer.split("\n", 1)
            line = line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            try:
                chunk = json.loads(payload)
            except ValueError:
                continue
            etype = chunk.get("type")
            if etype == "message_start":
                msg_usage = (chunk.get("message") or {}).get("usage") or {}
                for key in usage_dict:
                    if key in msg_usage:
                        usage_dict[key] = int(msg_usage.get(key) or 0)
            elif etype == "content_block_start":
                idx = int(chunk.get("index", 0) or 0)
                block = chunk.get("content_block") or {}
                btype = block.get("type")
                if btype == "tool_use":
                    blocks[idx] = {
                        "type": "tool_use",
                        "id": str(block.get("id") or ""),
                        "name": str(block.get("name") or ""),
                        "input_json": "",
                        "input": block.get("input") if isinstance(block.get("input"), dict) else None,
                    }
                elif btype == "text":
                    blocks[idx] = {"type": "text"}
            elif etype == "content_block_delta":
                idx = int(chunk.get("index", 0) or 0)
                delta = chunk.get("delta") or {}
                dtype = delta.get("type")
                if dtype == "text_delta":
                    text = str(delta.get("text") or "")
                    if text:
                        content_parts.append(text)
                        if on_text_delta is not None and not any(
                            b.get("type") == "tool_use" for b in blocks.values()
                        ):
                            await on_text_delta(text)
                elif dtype == "input_json_delta":
                    slot = blocks.get(idx)
                    if slot and slot.get("type") == "tool_use":
                        slot["input_json"] += str(delta.get("partial_json") or "")
            elif etype == "message_delta":
                delta = chunk.get("delta") or {}
                if delta.get("stop_reason"):
                    stop_reason = str(delta["stop_reason"])
                msg_usage = chunk.get("usage") or {}
                if "output_tokens" in msg_usage:
                    usage_dict["output_tokens"] = int(msg_usage.get("output_tokens") or 0)

    calls: list[dict[str, Any]] = []
    for idx in sorted(blocks):
        slot = blocks[idx]
        if slot.get("type") != "tool_use":
            continue
        raw_json = str(slot.get("input_json") or "").strip()
        if raw_json:
            parsed = json.loads(raw_json)
            if not isinstance(parsed, dict):
                raise ValueError("Anthropic tool_use input must be an object")
            args = parsed
        elif isinstance(slot.get("input"), dict):
            args = slot["input"]
        else:
            args = {}
        calls.append({"name": slot["name"], "arguments": args})

    return "".join(content_parts).strip(), calls, stop_reason, usage_dict
