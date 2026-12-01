"""One-shot JSON-RPC tool probe executed inside a Creator worker workspace.

The orchestration side copies this file into the bounded workspace and runs it
there, so it may only use the standard library and the project's own manifest.
It performs ``initialize`` plus one ``tool.call`` and prints exactly one JSON
line, which the orchestrator parses as the test receipt.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

PROTOCOL_VERSION = 1
MAX_MESSAGE_BYTES = 64 * 1024


def _options(argv: list[str]) -> dict[str, str]:
    values = {"tool": "", "arguments": "{}", "timeout": "20"}
    index = 0
    while index < len(argv):
        flag = argv[index]
        key = flag[2:] if flag.startswith("--") else ""
        if key not in values or index + 1 >= len(argv):
            raise ValueError("invalid tool probe arguments")
        values[key] = argv[index + 1]
        index += 2
    return values


def _entrypoint() -> list[str]:
    manifest = json.loads(Path("plugin.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("plugin_type") != "tool":
        raise ValueError("project is not a tool plugin")
    command = manifest.get("entrypoint")
    if (not isinstance(command, list) or not command
            or not all(isinstance(item, str) and item for item in command)):
        raise ValueError("tool plugin has no executable entrypoint")
    if any(item.startswith(placeholder) for item in command
           for placeholder in ("{app_root}", "{data_dir}", "{plugin_dir}")):
        raise ValueError("tool test does not support this entrypoint placeholder")
    return [sys.executable if item == "{python}" else item for item in command]


def _error_text(error: object) -> str:
    if isinstance(error, dict):
        return str(error.get("message") or "tool returned an error")
    return str(error or "tool returned an error")


def _call(process: subprocess.Popen, payload: dict, timeout: float) -> dict:
    killer = threading.Timer(timeout, process.kill)
    killer.start()
    try:
        process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        process.stdin.flush()
        line = process.stdout.readline()
    finally:
        killer.cancel()
    if not line:
        detail = ""
        if process.poll() is not None:
            try:
                detail = (process.stderr.read() or "").strip()[:2000]
            except (OSError, ValueError):
                detail = ""
        raise TimeoutError("tool process timed out before responding" + (f"：{detail}" if detail else ""))
    if len(line.encode("utf-8")) > MAX_MESSAGE_BYTES:
        raise ValueError("tool process response exceeds the limit")
    response = json.loads(line)
    if not isinstance(response, dict) or response.get("jsonrpc") != "2.0":
        raise ValueError("tool process returned an invalid JSON-RPC response")
    if response.get("id") != payload["id"]:
        raise ValueError("tool process returned a mismatched response id")
    if "error" in response:
        raise ValueError(_error_text(response["error"]))
    return response


def main(argv: list[str]) -> int:
    process = None
    try:
        options = _options(argv)
        tool = options["tool"].strip()
        if not tool:
            raise ValueError("tool name must not be empty")
        timeout = float(options["timeout"])
        if not 0 < timeout <= 60:
            raise ValueError("tool call timeout is out of range")
        arguments = json.loads(options["arguments"])
        if not isinstance(arguments, dict):
            raise ValueError("tool arguments must be a JSON object")
        env = {key: value for key, value in os.environ.items()
               if key.upper() not in {"PYTHONPATH", "PYTHONHOME", "NODE_PATH"}}
        process = subprocess.Popen(
            _entrypoint(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            cwd=".", env=env)
        initialized = _call(process, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                      "params": {"protocol_version": PROTOCOL_VERSION}},
                            timeout=min(timeout, 5))
        if not isinstance(initialized.get("result"), dict):
            raise ValueError("tool process returned no handshake result")
        called = _call(process, {"jsonrpc": "2.0", "id": 2, "method": "tool.call",
                                 "params": {"name": tool, "arguments": arguments,
                                            "context": {"source": "creator_tool_test"}}},
                       timeout=timeout)
        encoded = json.dumps({"ok": True, "tool": tool, "result": called.get("result")})
        if len(encoded.encode("utf-8")) > MAX_MESSAGE_BYTES:
            raise ValueError("tool result exceeds the return limit")
        print(encoded, flush=True)
        return 0
    except Exception as exc:  # noqa: BLE001 - every probe failure is reported as data
        print(json.dumps({"ok": False, "error": str(exc) or type(exc).__name__}), flush=True)
        return 1
    finally:
        if process is not None:
            try:
                process.kill()
            except OSError:
                pass
            try:
                process.wait(timeout=2)
            except (subprocess.TimeoutExpired, OSError):
                pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))