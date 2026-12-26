"""Bounded continuation metadata. Never a source of authority or replayable calls."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from .assistant_agent_contracts import safe_data


def begin_task(data: dict, context: dict, continuing: bool, goal: str) -> tuple[dict, dict | None]:
    previous = data.get("task_checkpoint")
    if not continuing:
        data.pop("task_checkpoint", None)
        data.pop("task_plan", None)
        return {"goal": safe_data(goal[:8000]), "context": context, "reads": {}, "writes": [], "recent_tools": []}, None

    # Older sessions have conversation memory but no saved reading cursor.
    if not previous:
        previous = {"goal": safe_data(goal[:8000]), "context": context,
                    "reads": {}, "writes": [], "recent_tools": []}
    if previous["context"] != context:
        raise ValueError("Task context changed")
    data.pop("task_checkpoint", None)
    available = {a["id"] for a in data.get("attachments", [])}
    for aid, read in previous["reads"].items():
        if aid not in available:
            read.pop("excerpt", None)
            read["unavailable"] = True
    return previous, deepcopy(previous)


def record_read(task: dict, attachment: dict, start: int, chunk: str) -> None:
    if not chunk:
        return
    entry = task["reads"].setdefault(attachment["id"], {
        "name": attachment["name"], "chars": attachment["chars"], "ranges": [],
    })
    # Parallel requests can finish out of order. Never skip an unread gap.
    ranges: list[list[int]] = []
    end = start + len(chunk)
    for left, right in sorted([*entry["ranges"], [start, end]]):
        if ranges and left <= ranges[-1][1]:
            ranges[-1][1] = max(ranges[-1][1], right)
        else:
            ranges.append([left, right])
    entry["ranges"] = ranges[:32]
    cursor = ranges[0][1] if ranges[0][0] == 0 else 0
    entry.update(next_offset=cursor, has_more=cursor < attachment["chars"],
                 last_range=[start, end], excerpt=safe_data(chunk[-800:]))


def record_write(task: dict, name: str, args: dict, result: dict[str, Any]) -> None:
    # Only successful mutations arrive here. Keep references, never full tool
    # arguments, file bodies, approval credentials or executable instructions.
    item = {"tool": name}
    for source in (args, result, result.get("result")):
        if isinstance(source, dict):
            for key in ("project_id", "path", "revision", "draft_id"):
                if isinstance(source.get(key), (str, int)):
                    item[key] = str(source[key])[:240]
    task["writes"].append(safe_data(item))
    del task["writes"][:-32]
