"""Explicit, sandbox-gated tool invocation for Creator projects.

Testing one tool runs the author's own plugin entrypoint, so the call is
untrusted code: it always runs through the bounded worker runner with
``source_trust="untrusted"``. Without an injected isolation backend the worker
refuses to run it, and this module never constructs Docker itself.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

from src.creator.worker import WorkerPolicy, run_worker
from src.localization.messages import t

PROBE_FILENAME = "_diceframe_tool_probe.py"
PROBE_SOURCE = Path(__file__).with_name("tool_probe.py")
TOOL_RPC_TIMEOUT_SECONDS = 20.0
MAX_TOOL_NAME_CHARS = 200
MAX_TOOL_ARGUMENT_BYTES = 4096
_TOOL_TEST_OUTPUT_BYTES = 128 * 1024


def _m(key: str, **params: object) -> str:
    return t(f"creator.tool_test.{key}", **params)


def _manifest(files: dict[str, str]) -> dict:
    raw = files.get("plugin.json")
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def _validated_call(project: dict, tool: Any, arguments: Any, rpc_timeout: float):
    files = project.get("files") or {}
    if (not isinstance(tool, str) or not tool.strip() or len(tool) > MAX_TOOL_NAME_CHARS
            or any(ord(char) < 32 for char in tool)):
        raise ValueError(_m("invalid_tool"))
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ValueError(_m("invalid_arguments"))
    encoded = json.dumps(arguments, ensure_ascii=False)
    if len(encoded.encode("utf-8")) > MAX_TOOL_ARGUMENT_BYTES:
        raise ValueError(_m("arguments_too_large"))
    if not 0 < float(rpc_timeout) <= 60:
        raise ValueError(_m("timeout_out_of_range"))
    manifest = _manifest(files)
    if manifest.get("plugin_type") != "tool":
        raise ValueError(_m("not_tool_plugin"))
    entrypoint = manifest.get("entrypoint")
    if (not isinstance(entrypoint, list) or not entrypoint
            or not all(isinstance(item, str) and item for item in entrypoint)):
        raise ValueError(_m("missing_entrypoint"))
    if any(str(path).replace("\\", "/").split("/", 1)[0] == PROBE_FILENAME for path in files):
        raise ValueError(_m("probe_collision"))
    return files, tool.strip(), encoded


def _probe_result(stdout: Any) -> dict | None:
    if not isinstance(stdout, str):
        return None
    for line in reversed(stdout.splitlines()):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, dict) else None
    return None


def _require_revision(project: dict, expected_revision: Any) -> int:
    if type(expected_revision) is not int or expected_revision < 0:
        raise ValueError(_m("invalid_revision"))
    revision = project.get("revision")
    if revision != expected_revision:
        raise ValueError(_m("stale_revision"))
    return int(revision)


async def run_project_tool_test(
    store: Any,
    owner_id: str,
    project_id: str,
    *,
    expected_revision: Any,
    tool: Any,
    arguments: Any,
    sandbox_backend: Callable | None,
    base_dir: Path,
) -> dict[str, Any]:
    """Revision-pinned entry point used by the HTTP route."""
    project = store.read(owner_id, project_id)["project"]
    _require_revision(project, expected_revision)
    return await run_tool_test(
        project, project_id=project_id, tool=tool, arguments=arguments,
        sandbox_backend=sandbox_backend, base_dir=base_dir,
    )


async def run_tool_test(
    project: dict,
    *,
    project_id: str,
    tool: Any,
    arguments: Any,
    sandbox_backend: Callable | None,
    base_dir: Path,
    rpc_timeout: float = TOOL_RPC_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run one JSON-RPC ``tool.call`` against the project's own tool plugin."""

    revision = project.get("revision", 0)
    files, tool_name, encoded = _validated_call(project, tool, arguments, rpc_timeout)
    policy = WorkerPolicy(timeout_seconds=min(float(rpc_timeout) + 10.0, 300.0),
                          output_bytes=_TOOL_TEST_OUTPUT_BYTES)
    with tempfile.TemporaryDirectory(
        prefix=f"creator-tool-test-{project_id}-", dir=str(base_dir),
    ) as workspace_name:
        workspace = Path(workspace_name).resolve()
        for relative, content in files.items():
            target = (workspace / str(relative).replace("\\", "/")).resolve()
            if workspace not in target.parents:
                raise ValueError(_m("path_escape"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(content), encoding="utf-8")
        (workspace / PROBE_FILENAME).write_text(
            PROBE_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
        result = await run_worker(
            [sys.executable, PROBE_FILENAME, "--tool", tool_name,
             "--arguments", encoded, "--timeout", format(float(rpc_timeout), "g")],
            project_root=workspace,
            cwd=".",
            policy=policy,
            source_trust="untrusted",
            sandbox_backend=sandbox_backend,
        )
    parsed = _probe_result(result.get("stdout"))
    if not result.get("ok"):
        error = (parsed or {}).get("error") or str(result.get("stderr") or "").strip()[:2000]
        if not error:
            error = _m("timed_out") if result.get("status") == "timeout" else _m("execution_failed")
        return {"ok": False, "project_id": project_id, "revision": revision,
                "tool": tool_name, "status": str(result.get("status") or "failed"),
                "error": str(error)[:2000], "sandbox": bool(result.get("sandbox"))}
    if not isinstance(parsed, dict) or parsed.get("ok") is not True:
        return {"ok": False, "project_id": project_id, "revision": revision,
                "tool": tool_name, "status": "invalid_response",
                "error": _m("invalid_result"), "sandbox": bool(result.get("sandbox"))}
    return {"ok": True, "project_id": project_id, "revision": revision, "tool": tool_name,
            "result": parsed.get("result"), "sandbox": True,
            "elapsed_ms": result.get("elapsed_ms")}