#!/usr/bin/env python3
"""Standalone conformance runner for external ruleset runtimes (contract v1 draft).

This file is intentionally stdlib-only: a runtime pack author can run it
without installing the DiceFrame host or importing ``src``.  It launches the
runtime process with the documented RuntimeProbe JSON-lines stdio protocol
(``protocol_version: 1``) and asserts the protocol-level invariants of the
ruleset runtime contract that do not depend on ruleset-specific rules data:

- handshake and unsupported-operation handling;
- capability declaration vs. provisioned operations;
- statelessness across calls and across process restarts;
- versioned state binding identity;
- intent -> event batch -> apply -> replay lifecycle (when declared);
- projections and state migration shapes.

It does not validate rule correctness or content data.  See
``docs/rulesets/CONTRACT_LEDGER.md`` for the contract draft this suite tracks.

Usage:
    python tools/ruleset_conformance/runner.py --manifest path/to/plugin.json
    python tools/ruleset_conformance/runner.py --command "python runtime/server.py" \
        --manifest path/to/plugin.json --rule path/to/rule.json [--json]

Exit codes: 0 all checks passed (skips allowed), 1 check failed, 2 setup error.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import glob
import json
from pathlib import Path
import queue
import shlex
import subprocess
import sys
import threading
from typing import Any, Callable

PROTOCOL_VERSION = 1
DEFAULT_TIMEOUT_SECONDS = 10.0
_STDERR_TAIL_LINES = 20


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    status: str  # "passed" | "failed" | "skipped"
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"id": self.check_id, "status": self.status, "detail": self.detail}


@dataclass
class ConformanceReport:
    runtime_id: str
    results: list[CheckResult] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for item in self.results if item.status == "passed")

    @property
    def skipped(self) -> int:
        return sum(1 for item in self.results if item.status == "skipped")

    @property
    def failed(self) -> int:
        return sum(1 for item in self.results if item.status == "failed")

    @property
    def ok(self) -> bool:
        return self.failed == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "runtime_id": self.runtime_id,
            "passed": self.passed,
            "skipped": self.skipped,
            "failed": self.failed,
            "checks": [item.to_dict() for item in self.results],
        }


class ConformanceError(RuntimeError):
    """A runtime violated the wire protocol or a contract invariant."""


class ConformanceSetupError(RuntimeError):
    """The runner could not start a runtime process or load its inputs."""


class RuntimeProcess:
    """Line-delimited JSON client for one runtime process."""

    def __init__(
        self,
        command: list[str],
        *,
        cwd: Path | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.command = list(command)
        self.timeout = timeout
        self._counter = 0
        self._lines: "queue.Queue[str | None]" = queue.Queue()
        self._stderr: list[str] = []
        self._stderr_lock = threading.Lock()
        try:
            self._proc = subprocess.Popen(
                self.command,
                cwd=str(cwd) if cwd is not None else None,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except OSError as exc:
            raise ConformanceSetupError(f"cannot start runtime process: {exc}") from exc
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        stream = self._proc.stdout
        try:
            if stream is not None:
                for line in stream:
                    self._lines.put(line.rstrip("\r\n"))
        finally:
            self._lines.put(None)

    def _read_stderr(self) -> None:
        stream = self._proc.stderr
        if stream is None:
            return
        try:
            for line in stream:
                with self._stderr_lock:
                    self._stderr.append(line.rstrip("\r\n"))
                    del self._stderr[:-_STDERR_TAIL_LINES]
        except (OSError, ValueError):
            return

    def stderr_tail(self) -> str:
        with self._stderr_lock:
            return " | ".join(self._stderr[-5:])

    def call(self, operation: str, payload: dict[str, Any], *, request_id: str | None = None) -> dict[str, Any]:
        self._counter += 1
        rid = request_id or f"conformance-{self._counter}"
        envelope = {
            "protocol_version": PROTOCOL_VERSION,
            "runtime_id": "conformance:runner",
            "runtime_version": 1,
            "request_id": rid,
            "operation": operation,
            "payload": payload,
        }
        if self._proc.stdin is None:
            raise ConformanceError("runtime stdin is closed")
        try:
            self._proc.stdin.write(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")) + "\n")
            self._proc.stdin.flush()
        except (OSError, ValueError) as exc:
            raise ConformanceError(f"runtime stdin failed: {exc}") from exc
        try:
            line = self._lines.get(timeout=self.timeout)
        except queue.Empty as exc:
            raise ConformanceError(
                f"runtime did not answer '{operation}' within {self.timeout:g}s"
            ) from exc
        if line is None:
            tail = self.stderr_tail()
            raise ConformanceError(
                f"runtime exited before answering '{operation}'"
                + (f" (stderr: {tail})" if tail else "")
            )
        try:
            response = json.loads(line)
        except ValueError as exc:
            raise ConformanceError(f"runtime returned non-JSON line for '{operation}'") from exc
        if not isinstance(response, dict):
            raise ConformanceError(f"runtime response for '{operation}' is not an object")
        if response.get("request_id") != rid:
            raise ConformanceError(f"runtime response for '{operation}' echoed a different request_id")
        if not isinstance(response.get("ok"), bool):
            raise ConformanceError(f"runtime response for '{operation}' has no boolean 'ok'")
        return response

    def close(self) -> None:
        proc = getattr(self, "_proc", None)
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass


def _expand_entrypoint(entrypoint: list[Any], plugin_dir: Path) -> list[str]:
    expanded: list[str] = []
    for index, raw in enumerate(entrypoint):
        value = str(raw).replace("{plugin_dir}", str(plugin_dir))
        if index == 0 and value == "{python}":
            value = sys.executable
        elif not Path(value).is_absolute() and Path(value).suffix in {
            ".py", ".exe", ".cmd", ".bat", ".ps1",
        }:
            value = str(plugin_dir / value)
        expanded.append(value)
    return expanded


def _expand_command(command: str, plugin_dir: Path | None) -> list[str]:
    parts = shlex.split(command)
    expanded: list[str] = []
    for index, raw in enumerate(parts):
        value = raw.replace("{plugin_dir}", str(plugin_dir)) if plugin_dir is not None else raw
        if index == 0 and value == "{python}":
            value = sys.executable
        expanded.append(value)
    return expanded


def _load_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConformanceSetupError(f"cannot read {label} {path}: {exc}") from exc
    except ValueError as exc:
        raise ConformanceSetupError(f"{label} {path} is not valid JSON: {exc}") from exc


class ConformanceSuite:
    """Contract v1 draft checks; no rule names or rule numbers appear here."""

    def __init__(
        self,
        command: list[str],
        *,
        cwd: Path | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        manifest: dict[str, Any] | None = None,
        manifest_dir: Path | None = None,
        rule: dict[str, Any] | None = None,
        draft: dict[str, Any] | None = None,
        intent: dict[str, Any] | None = None,
    ) -> None:
        self._command = list(command)
        self._cwd = cwd
        self._timeout = float(timeout)
        self._manifest = manifest if isinstance(manifest, dict) else {}
        self._manifest_dir = manifest_dir
        declared_block = self._manifest.get("ruleset_runtime")
        self._runtime_block: dict[str, Any] = declared_block if isinstance(declared_block, dict) else {}
        self._manifest_runtime_id = str(self._runtime_block.get("runtime_id") or "")
        self._manifest_runtime_version = self._runtime_block.get("runtime_version")
        raw_contract = self._runtime_block.get("contract_version", 1)
        self._manifest_contract_version = raw_contract if isinstance(raw_contract, int) and not isinstance(raw_contract, bool) else 1
        raw_caps = self._runtime_block.get("capabilities")
        self._capabilities: dict[str, Any] | None = raw_caps if isinstance(raw_caps, dict) else None
        self._rule = rule if isinstance(rule, dict) else {}
        self._draft = draft if isinstance(draft, dict) else {"name": "Conformance Hero"}
        self._intent = intent if isinstance(intent, dict) else None
        self._client = RuntimeProcess(self._command, cwd=cwd, timeout=timeout)
        self._describe_baseline: Any = None
        self._binding_baseline: Any = None

    # ------------------------------------------------------------ lifecycle

    def close(self) -> None:
        self._client.close()

    def _start_fresh(self) -> None:
        self._client = RuntimeProcess(self._command, cwd=self._cwd, timeout=self._timeout)

    def _restart(self) -> None:
        self.close()
        self._start_fresh()

    # ------------------------------------------------------------ helpers

    @staticmethod
    def _expect_ok(response: dict[str, Any], operation: str) -> Any:
        if response.get("ok") is not True:
            raise ConformanceError(
                f"{operation} returned ok=false: {response.get('error') or 'no error message'}"
            )
        if "result" not in response:
            raise ConformanceError(f"{operation} response has no 'result'")
        return response["result"]

    def _declared(self, capability: str) -> bool:
        if self._capabilities is None:
            return True  # no manifest: assume the complete core contract
        return bool(self._capabilities.get(capability))

    def _initial_instance(self) -> dict[str, Any]:
        binding: dict[str, Any] = {}
        if isinstance(self._binding_baseline, dict):
            binding = {
                "id": str(self._binding_baseline.get("runtime_id") or self._manifest_runtime_id or "conformance:runtime"),
                "version": int(self._binding_baseline.get("runtime_version") or 1),
                "contract_version": self._manifest_contract_version,
                "content_version": str(self._binding_baseline.get("content_version") or "conformance"),
                "state_schema_version": int(self._binding_baseline.get("state_schema_version") or 1),
            }
        elif self._manifest_runtime_id:
            binding = {
                "id": self._manifest_runtime_id,
                "version": int(self._manifest_runtime_version or 1),
                "contract_version": self._manifest_contract_version,
                "content_version": "conformance",
                "state_schema_version": 1,
            }
        return {
            "game_key": ["conformance", "room", "tester"],
            "run_id": "conformance-run",
            "modules": {
                "ruleset_runtime": {
                    "schema_version": 1,
                    "binding": binding,
                    "state": {"version": 0},
                    "event_ledger": [],
                }
            },
        }

    # ------------------------------------------------------------ checks

    def check_describe_experience(self) -> None:
        result = self._expect_ok(
            self._client.call("describe_experience", {"rule": self._rule, "locale": "en"}),
            "describe_experience",
        )
        if not isinstance(result, dict):
            raise ConformanceError("describe_experience result must be an object")
        self._describe_baseline = result

    def check_unknown_operation(self) -> None:
        response = self._client.call("conformance.unknown_operation", {})
        if response.get("ok") is not False:
            raise ConformanceError("unknown operation must be answered with ok=false, not a result")
        if not str(response.get("error") or "").strip():
            raise ConformanceError("rejected unknown operation must include an error message")
        # The process must stay usable after rejecting the request.
        self._expect_ok(
            self._client.call("describe_experience", {"rule": self._rule, "locale": "en"}),
            "describe_experience after rejection",
        )

    def check_game_binding(self) -> None:
        if not self._declared("versioned_state"):
            raise SkipCheck("versioned_state capability is not declared")
        result = self._expect_ok(
            self._client.call("game_binding", {"rule": self._rule, "locale": "en"}),
            "game_binding",
        )
        if not isinstance(result, dict):
            raise ConformanceError("game_binding result must be an object")
        required = ("rule_id", "runtime_id", "runtime_version", "content_version", "state_schema_version")
        for key in required:
            if key not in result:
                raise ConformanceError(f"game_binding result is missing {key!r}")
        if not str(result.get("rule_id") or "").strip():
            raise ConformanceError("game_binding.rule_id must be a non-empty string")
        if not str(result.get("runtime_id") or "").strip():
            raise ConformanceError("game_binding.runtime_id must be a non-empty string")
        if not str(result.get("content_version") or "").strip():
            raise ConformanceError("game_binding.content_version must be a non-empty string")
        if isinstance(result.get("runtime_version"), bool) or not isinstance(result.get("runtime_version"), int) or result["runtime_version"] < 1:
            raise ConformanceError("game_binding.runtime_version must be a positive integer")
        if isinstance(result.get("state_schema_version"), bool) or not isinstance(result.get("state_schema_version"), int) or result["state_schema_version"] < 1:
            raise ConformanceError("game_binding.state_schema_version must be a positive integer")
        if self._manifest_runtime_id and result["runtime_id"] != self._manifest_runtime_id:
            raise ConformanceError(
                f"game_binding.runtime_id {result['runtime_id']!r} does not match manifest {self._manifest_runtime_id!r}"
            )
        if self._manifest_runtime_version is not None and result["runtime_version"] != self._manifest_runtime_version:
            raise ConformanceError(
                f"game_binding.runtime_version {result['runtime_version']!r} does not match manifest "
                f"{self._manifest_runtime_version!r}"
            )
        if "contract_version" in result:
            reported = result["contract_version"]
            if isinstance(reported, bool) or not isinstance(reported, int) or reported != self._manifest_contract_version:
                raise ConformanceError(
                    f"game_binding.contract_version {reported!r} does not match manifest "
                    f"{self._manifest_contract_version}"
                )
        self._binding_baseline = result

    def check_gameplay_view(self) -> None:
        instance = self._initial_instance()
        result = self._expect_ok(
            self._client.call(
                "gameplay_view",
                {"instance": instance, "viewer_id": "conformance", "viewer_is_gm": False},
            ),
            "gameplay_view",
        )
        if not isinstance(result, dict):
            raise ConformanceError("gameplay_view result must be an object")

    def check_build_llm_view(self) -> None:
        instance = self._initial_instance()
        result = self._expect_ok(
            self._client.call("build_llm_view", {"instance": instance}),
            "build_llm_view",
        )
        if not isinstance(result, dict):
            raise ConformanceError("build_llm_view result must be an object")

    def check_same_process_determinism(self) -> None:
        if self._describe_baseline is None:
            raise ConformanceError("describe_experience baseline unavailable")
        again = self._expect_ok(
            self._client.call("describe_experience", {"rule": self._rule, "locale": "en"}),
            "describe_experience",
        )
        if again != self._describe_baseline:
            raise ConformanceError("describe_experience is not stable across identical calls")
        if self._binding_baseline is not None:
            repeated = self._expect_ok(
                self._client.call("game_binding", {"rule": self._rule, "locale": "en"}),
                "game_binding",
            )
            if repeated != self._binding_baseline:
                raise ConformanceError("game_binding is not stable across identical calls")

    def check_restart_determinism(self) -> None:
        if self._describe_baseline is None:
            raise ConformanceError("describe_experience baseline unavailable")
        self._restart()
        restarted = self._expect_ok(
            self._client.call("describe_experience", {"rule": self._rule, "locale": "en"}),
            "describe_experience after restart",
        )
        if restarted != self._describe_baseline:
            raise ConformanceError("describe_experience changed after a process restart")
        if self._binding_baseline is not None:
            rebound = self._expect_ok(
                self._client.call("game_binding", {"rule": self._rule, "locale": "en"}),
                "game_binding after restart",
            )
            if rebound != self._binding_baseline:
                raise ConformanceError("game_binding changed after a process restart")

    def check_sequential_capability(self) -> None:
        if self._capabilities is not None and not (
            self._capabilities.get("sequential_checks") or self._capabilities.get("composite_action")
        ):
            raise SkipCheck("sequential_checks/composite_action capability is not declared")
        instance = self._initial_instance()
        result = self._expect_ok(
            self._client.call(
                "validate_sequential_plan",
                {
                    "instance": instance,
                    "plan": {"intent_id": "conformance-plan", "steps": []},
                    "requester_id": "conformance",
                    "requester_is_gm": True,
                },
            ),
            "validate_sequential_plan",
        )
        if not isinstance(result, dict):
            raise ConformanceError(
                "declared sequential_checks/composite_action but validate_sequential_plan did not return an object"
            )

    def check_narrative_checks_capability(self) -> None:
        if not self._declared("narrative_checks"):
            raise SkipCheck("narrative_checks capability is not declared")
        instance = self._initial_instance()
        result = self._expect_ok(
            self._client.call(
                "resolve_narrative_checks",
                {"instance": instance, "requests": [], "rng": {"state": ["conformance", 1]}},
            ),
            "resolve_narrative_checks",
        )
        if not isinstance(result, list):
            raise ConformanceError("resolve_narrative_checks must return a list")

    def check_intent_result_projection_capability(self) -> None:
        if not self._declared("intent_result_projection"):
            raise SkipCheck("intent_result_projection capability is not declared")
        instance = self._initial_instance()
        raw = {
            "ok": True,
            "applied": True,
            "automatic_event_batches": [{"batch_id": "conformance-batch"}],
            "gm_only_probe": "secret",
        }
        public = self._expect_ok(
            self._client.call(
                "project_intent_result",
                {
                    "instance": instance,
                    "result": raw,
                    "viewer_id": "conformance",
                    "viewer_is_gm": False,
                },
            ),
            "project_intent_result",
        )
        if not isinstance(public, dict):
            raise ConformanceError("project_intent_result must return an object")
        if "gm_only_probe" in public:
            raise ConformanceError(
                "project_intent_result leaked a GM-only field to a non-GM viewer"
            )
        privileged = self._expect_ok(
            self._client.call(
                "project_intent_result",
                {
                    "instance": instance,
                    "result": raw,
                    "viewer_id": "conformance",
                    "viewer_is_gm": True,
                },
            ),
            "project_intent_result (GM)",
        )
        if not isinstance(privileged, dict):
            raise ConformanceError("project_intent_result must return an object for the GM")

    def check_automatic_intents_capability(self) -> None:
        if not self._declared("automatic_intents"):
            raise SkipCheck("automatic_intents capability is not declared")
        instance = self._initial_instance()
        result = self._expect_ok(
            self._client.call("next_automatic_intent", {"instance": instance}),
            "next_automatic_intent",
        )
        if result is not None and not isinstance(result, dict):
            raise ConformanceError("next_automatic_intent must return an object or null")

    def check_intent_lifecycle(self) -> None:
        if not self._declared("authoritative_intents"):
            raise SkipCheck("authoritative_intents capability is not declared")
        instance = self._initial_instance()
        available = self._expect_ok(
            self._client.call("available_intents", {"instance": instance, "actor_id": "conformance"}),
            "available_intents",
        )
        if not isinstance(available, list):
            raise ConformanceError("available_intents must return a list")
        intent = self._intent or {"intent_id": "conformance-intent-1", "type": "reference.step"}
        resolved = self._expect_ok(
            self._client.call(
                "resolve_intent",
                {"instance": instance, "intent": intent, "rng": {"state": ["conformance", 1]}},
            ),
            "resolve_intent",
        )
        if not isinstance(resolved, dict):
            raise ConformanceError("resolve_intent result must be an object")
        batch = resolved.get("event_batch")
        if not isinstance(batch, dict):
            raise ConformanceError("resolve_intent result must carry an event_batch object")
        batch_id = batch.get("batch_id")
        if not isinstance(batch_id, str) or not batch_id:
            raise ConformanceError("event_batch.batch_id must be a non-empty string")
        expected = batch.get("expected_version")
        result_version = batch.get("result_version")
        if isinstance(expected, bool) or not isinstance(expected, int) or expected != 0:
            raise ConformanceError(
                f"event_batch.expected_version must equal the initial state version 0, got {expected!r}"
            )
        if isinstance(result_version, bool) or not isinstance(result_version, int) or result_version != expected + 1:
            raise ConformanceError("event_batch.result_version must be expected_version + 1")
        if not isinstance(batch.get("events"), list):
            raise ConformanceError("event_batch.events must be a list")

        applied = self._expect_ok(
            self._client.call("apply_event_batch", {"instance": instance, "batch": batch}),
            "apply_event_batch",
        )
        if not isinstance(applied, dict) or applied.get("applied") is not True:
            raise ConformanceError("first apply_event_batch must report applied=true")

        next_instance = json.loads(json.dumps(instance))
        state = applied.get("state")
        if isinstance(state, dict):
            next_instance["modules"]["ruleset_runtime"]["state"] = state
        elif self._declared("versioned_state"):
            raise ConformanceError("versioned runtime must return a state bridge from apply_event_batch")
        ledger = applied.get("event_ledger")
        if isinstance(ledger, list):
            next_instance["modules"]["ruleset_runtime"]["event_ledger"] = ledger

        replayed = self._expect_ok(
            self._client.call("apply_event_batch", {"instance": next_instance, "batch": batch}),
            "apply_event_batch replay",
        )
        if not isinstance(replayed, dict):
            raise ConformanceError("replayed apply_event_batch result must be an object")
        if replayed.get("applied") is not False or replayed.get("replayed") is not True:
            raise ConformanceError(
                "replaying an applied batch must return applied=false and replayed=true"
            )

        view = self._expect_ok(
            self._client.call(
                "gameplay_view",
                {"instance": next_instance, "viewer_id": "conformance", "viewer_is_gm": False},
            ),
            "gameplay_view after apply",
        )
        if not isinstance(view, dict):
            raise ConformanceError("gameplay_view result must be an object")

    def check_migrate_state(self) -> None:
        payload = {"version": 1, "conformance": True}
        result = self._expect_ok(
            self._client.call("migrate_state", {"payload": payload, "from_version": 1}),
            "migrate_state",
        )
        if not isinstance(result, dict):
            raise ConformanceError("migrate_state result must be an object")

    # ------------------------------------------------------------ driver

    def _checks(self) -> list[tuple[str, Callable[[], None]]]:
        return [
            ("protocol.describe_experience", self.check_describe_experience),
            ("protocol.rejects_unknown_operation", self.check_unknown_operation),
            ("identity.game_binding", self.check_game_binding),
            ("projection.gameplay_view", self.check_gameplay_view),
            ("projection.build_llm_view", self.check_build_llm_view),
            ("determinism.same_process", self.check_same_process_determinism),
            ("determinism.restart", self.check_restart_determinism),
            ("capabilities.sequential", self.check_sequential_capability),
            ("capabilities.narrative_checks", self.check_narrative_checks_capability),
            ("capabilities.intent_result_projection", self.check_intent_result_projection_capability),
            ("capabilities.automatic_intents", self.check_automatic_intents_capability),
            ("intent.event_batch_lifecycle", self.check_intent_lifecycle),
            ("state.migrate_state", self.check_migrate_state),
        ]

    def run(self) -> ConformanceReport:
        report = ConformanceReport(runtime_id=self._manifest_runtime_id or "unknown")
        for check_id, check in self._checks():
            try:
                check()
            except SkipCheck as exc:
                report.results.append(CheckResult(check_id, "skipped", str(exc)))
            except ConformanceError as exc:
                report.results.append(CheckResult(check_id, "failed", str(exc)))
            except Exception as exc:  # noqa: BLE001 - unexpected runtime behaviour is a failure
                report.results.append(CheckResult(check_id, "failed", f"{type(exc).__name__}: {exc}"))
            else:
                report.results.append(CheckResult(check_id, "passed"))
        return report


class SkipCheck(Exception):
    """Raised by a check that does not apply to the declared capabilities."""


def _resolve_rule(manifest: dict[str, Any], manifest_dir: Path | None) -> dict[str, Any] | None:
    if manifest_dir is None:
        return None
    contributes = manifest.get("contributes")
    patterns = contributes.get("rules") if isinstance(contributes, dict) else None
    if not isinstance(patterns, list):
        return None
    for pattern in patterns:
        if not isinstance(pattern, str):
            continue
        for candidate in sorted(glob.glob(str(manifest_dir / pattern))):
            loaded = _load_json(Path(candidate), "rule template")
            if isinstance(loaded, dict):
                return loaded
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run ruleset runtime contract conformance checks against a runtime process.",
    )
    parser.add_argument("--command", help='runtime command line, e.g. "python runtime/server.py"')
    parser.add_argument(
        "--manifest",
        help="plugin.json containing ruleset_runtime; provides the default command, rule and identity",
    )
    parser.add_argument("--cwd", help="working directory for the runtime process (default: manifest directory)")
    parser.add_argument("--rule", help="rule template JSON passed to rule-aware operations")
    parser.add_argument("--draft", help="character draft JSON for builder operations")
    parser.add_argument("--intent", help="intent JSON for the event-batch lifecycle check")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--json", action="store_true", help="print a machine-readable report")
    return parser


def _load_inputs(args: argparse.Namespace) -> dict[str, Any]:
    manifest: dict[str, Any] = {}
    manifest_dir: Path | None = None
    if args.manifest:
        manifest_path = Path(args.manifest).resolve()
        loaded = _load_json(manifest_path, "manifest")
        if not isinstance(loaded, dict):
            raise ConformanceSetupError("manifest must be a JSON object")
        manifest = loaded
        manifest_dir = manifest_path.parent
    cwd = Path(args.cwd).resolve() if args.cwd else manifest_dir
    if args.command:
        command = _expand_command(args.command, manifest_dir)
    else:
        block = manifest.get("ruleset_runtime")
        entrypoint = manifest.get("entrypoint")
        if not isinstance(block, dict) or not isinstance(entrypoint, list):
            raise ConformanceSetupError(
                "provide --command, or --manifest with a ruleset_runtime block and entrypoint"
            )
        if manifest_dir is None:
            raise ConformanceSetupError("manifest directory is required to resolve entrypoint")
        command = _expand_entrypoint(entrypoint, manifest_dir)
    if not command:
        raise ConformanceSetupError("runtime command is empty")
    rule = None
    if args.rule:
        loaded_rule = _load_json(Path(args.rule).resolve(), "rule template")
        if not isinstance(loaded_rule, dict):
            raise ConformanceSetupError("rule template must be a JSON object")
        rule = loaded_rule
    else:
        rule = _resolve_rule(manifest, manifest_dir)
    draft = None
    if args.draft:
        loaded_draft = _load_json(Path(args.draft).resolve(), "draft")
        if not isinstance(loaded_draft, dict):
            raise ConformanceSetupError("draft must be a JSON object")
        draft = loaded_draft
    intent = None
    if args.intent:
        loaded_intent = _load_json(Path(args.intent).resolve(), "intent")
        if not isinstance(loaded_intent, dict):
            raise ConformanceSetupError("intent must be a JSON object")
        intent = loaded_intent
    return {
        "command": command,
        "cwd": cwd,
        "manifest": manifest,
        "manifest_dir": manifest_dir,
        "rule": rule,
        "draft": draft,
        "intent": intent,
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        inputs = _load_inputs(args)
        suite = ConformanceSuite(
            inputs["command"],
            cwd=inputs["cwd"],
            timeout=args.timeout,
            manifest=inputs["manifest"],
            manifest_dir=inputs["manifest_dir"],
            rule=inputs["rule"],
            draft=inputs["draft"],
            intent=inputs["intent"],
        )
    except ConformanceSetupError as exc:
        print(f"conformance setup error: {exc}", file=sys.stderr)
        return 2
    try:
        report = suite.run()
    finally:
        suite.close()
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        for result in report.results:
            suffix = f": {result.detail}" if result.detail else ""
            print(f"[{result.status.upper():4}] {result.check_id}{suffix}")
        total = len(report.results)
        print(
            f"{total} checks: {report.passed} passed, {report.skipped} skipped, "
            f"{report.failed} failed (runtime: {report.runtime_id})"
        )
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
