"""Read-only RPC receipt governance and concurrent ledger safety.

Read/query RPCs (gameplay_view, available_intents, builder steps, ...) use
one-off request ids.  Receipting them used to flood the bounded 256-entry
ledger and evict mutation receipts while rewriting the whole JSON file on
every UI refresh.  These tests pin the fail-safe defaults:

- only deterministic intent operations write receipts;
- read-only calls never create or mutate the receipt ledger;
- concurrent threads serialize ``lookup -> transport -> record`` so a
  duplicate request cannot run twice and the ledger file never corrupts.
"""

from __future__ import annotations

import asyncio

import json
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.rulesets.contracts import RulesetCapabilities
from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter
from src.rulesets.runtime_probe import RuntimeProbeLedger, RuntimeProbeRequest


def _read_only_adapter(calls: list[dict], ledger: Path):
    def transport(request):
        calls.append(request)
        operation = request["operation"]
        if operation in {
            "validate_character", "available_intents", "resolve_narrative_checks",
            "memory_deltas_from_event_batch",
        }:
            result = []
        elif operation == "next_automatic_intent":
            result = None
        elif operation == "expire_world_clock":
            result = {"ok": True, "event_batches": []}
        else:
            result = {"ok": True}
        return {"request_id": request["request_id"], "ok": True, "result": result}

    runtime = RemoteRulesetRuntimeAdapter(
        "external:demo", 1,
        RulesetCapabilities(
            authoritative_intents=True,
            versioned_state=True,
            automatic_intents=True,
            world_clock_expiry=True,
        ),
        transport,
        ledger_path=ledger,
    )
    return runtime


def test_read_only_rpcs_never_write_a_receipt(tmp_path: Path):
    calls: list[dict] = []
    ledger = tmp_path / "receipts.json"
    runtime = _read_only_adapter(calls, ledger)
    instance = {"game_key": ["g"], "run_id": "r", "modules": {}}
    rng = random.Random(1)

    runtime.game_binding({}, "en")
    runtime.describe_experience({}, "en")
    runtime.builder_choices({}, {})
    runtime.validate_character({}, {})
    runtime.derive_character({}, {})
    runtime.finalize_character({}, {})
    runtime.normalize_character_submission({}, {}, "en")
    runtime.available_intents(instance, "alice")
    runtime.next_automatic_intent(instance)
    runtime.expire_world_clock(instance)
    runtime.validate_intent(instance, {})
    runtime.resolve_narrative_checks(instance, [], rng)
    runtime.memory_deltas_from_event_batch({}, instance)
    runtime.gameplay_view(instance, "alice", False)
    runtime.build_llm_view(instance)
    runtime.project_legacy_character({})
    runtime.migrate_state({}, 1)

    operations = [request["operation"] for request in calls]
    assert "gameplay_view" in operations
    assert "available_intents" in operations
    assert "builder_choices" in operations
    assert "migrate_state" in operations
    assert not ledger.exists()


def test_replayed_read_only_calls_still_reach_the_runtime(tmp_path: Path):
    calls: list[dict] = []
    ledger = tmp_path / "receipts.json"
    runtime = _read_only_adapter(calls, ledger)

    runtime.describe_experience({}, "en")
    runtime.describe_experience({}, "en")

    assert len(calls) == 2
    assert not ledger.exists()


def test_deterministic_intent_operations_keep_durable_receipts(tmp_path: Path):
    calls: list[dict] = []

    def transport(request):
        calls.append(request)
        return {"request_id": request["request_id"], "ok": True, "result": {"ok": True}}

    ledger = tmp_path / "receipts.json"
    runtime = RemoteRulesetRuntimeAdapter(
        "external:demo", 1, RulesetCapabilities(authoritative_intents=True),
        transport, ledger_path=ledger,
    )
    game = {"game_key": ["g"], "run_id": "r"}
    rng = random.Random(1)

    runtime.prepare_intent_submission({"intent_id": "i1"}, "alice", False, game)
    runtime.validate_sequential_plan(game, {"intent_id": "p1", "steps": []}, "alice", False)
    runtime.resolve_sequential_step(game, {"step_id": "s1"}, rng, "p1")
    runtime.resolve_intent(game, {"intent_id": "i2"}, rng)

    stored = json.loads(ledger.read_text(encoding="utf-8"))
    assert set(stored) == {
        "prepare:g|r:i1",
        "seq-validate:g|r:p1",
        "seq-resolve:g|r:p1:s1",
        "intent:g|r:i2",
    }
    assert len(calls) == 4

    # Every receipted operation replays from disk without another RPC.
    runtime.prepare_intent_submission({"intent_id": "i1"}, "alice", False, game)
    runtime.validate_sequential_plan(game, {"intent_id": "p1", "steps": []}, "alice", False)
    runtime.resolve_sequential_step(game, {"step_id": "s1"}, rng, "p1")
    runtime.resolve_intent(game, {"intent_id": "i2"}, rng)
    assert len(calls) == 4


def test_read_only_traffic_does_not_evict_mutation_receipts(tmp_path: Path):
    calls: list[dict] = []

    def transport(request):
        calls.append(request)
        result = [] if request["operation"] == "available_intents" else {"ok": True}
        return {"request_id": request["request_id"], "ok": True, "result": result}

    ledger = tmp_path / "receipts.json"
    runtime = RemoteRulesetRuntimeAdapter(
        "external:demo", 1, RulesetCapabilities(authoritative_intents=True),
        transport, ledger_path=ledger,
    )
    game = {"game_key": ["g"], "run_id": "r"}
    rng = random.Random(1)
    runtime.resolve_intent(game, {"intent_id": "keep-1"}, rng)
    runtime.resolve_intent(game, {"intent_id": "keep-2"}, rng)

    for index in range(300):
        runtime.gameplay_view(game, f"viewer-{index}", False)
    for index in range(100):
        runtime.available_intents(game, f"actor-{index}")
        runtime.describe_experience({}, "en")

    stored = json.loads(ledger.read_text(encoding="utf-8"))
    assert set(stored) == {"intent:g|r:keep-1", "intent:g|r:keep-2"}
    before = len(calls)
    runtime.resolve_intent(game, {"intent_id": "keep-1"}, rng)
    assert len(calls) == before


def test_runtime_probe_ledger_serializes_concurrent_records(tmp_path: Path):
    ledger = RuntimeProbeLedger(tmp_path / "ledger.json")
    failures: list[BaseException] = []

    def worker(worker_id: int) -> None:
        try:
            for index in range(25):
                request = RuntimeProbeRequest(
                    "external:demo", 1, f"w{worker_id}-{index}",
                    "resolve_intent", {"intent_id": index},
                )
                ledger.record(request, {"request_id": request.request_id, "ok": True})
        except BaseException as exc:  # noqa: BLE001 - collected for the assertion
            failures.append(exc)

    threads = [threading.Thread(target=worker, args=(worker_id,)) for worker_id in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert failures == []
    stored = json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))
    assert len(stored) == 200
    assert not list(tmp_path.glob("*.tmp"))


def test_concurrent_duplicate_request_executes_once_and_ledger_stays_valid(tmp_path: Path):
    calls: list[str] = []
    calls_lock = threading.Lock()

    def transport(request):
        with calls_lock:
            calls.append(request["request_id"])
        time.sleep(0.005)
        return {"request_id": request["request_id"], "ok": True, "result": {"ok": True}}

    ledger = tmp_path / "receipts.json"
    runtime = RemoteRulesetRuntimeAdapter(
        "external:demo", 1, RulesetCapabilities(authoritative_intents=True),
        transport, ledger_path=ledger,
    )
    game = {"game_key": ["g"], "run_id": "r"}

    def duplicate(_index: int) -> None:
        runtime.resolve_intent(game, {"intent_id": "same"}, random.Random(7))

    def unique(index: int) -> None:
        runtime.resolve_intent(game, {"intent_id": f"unique-{index}"}, random.Random(7))

    def read_only(index: int) -> None:
        runtime.gameplay_view(game, f"viewer-{index}", False)

    jobs = (
        [(duplicate, i) for i in range(12)]
        + [(unique, i) for i in range(16)]
        + [(read_only, i) for i in range(24)]
    )
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(function, index) for function, index in jobs]
        for future in futures:
            future.result()

    assert calls.count("intent:g|r:same") == 1
    stored = json.loads(ledger.read_text(encoding="utf-8"))
    assert "intent:g|r:same" in stored
    assert len(stored) == 17
    assert "gameplay_view" not in {key.split(":")[0] for key in stored}
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.asyncio
async def test_async_probe_call_honors_receipt_flag(tmp_path: Path):
    from src.rulesets.runtime_probe import RuntimeProbeClient

    calls: list[dict] = []

    async def transport(request):
        calls.append(request)
        return {"request_id": request["request_id"], "ok": True, "result": {"ok": True}}

    ledger_path = tmp_path / "async-receipts.json"
    client = RuntimeProbeClient(transport, ledger=RuntimeProbeLedger(ledger_path))
    raw = {
        "protocol_version": 1,
        "runtime_id": "external:demo",
        "runtime_version": 1,
        "request_id": "r1",
        "operation": "gameplay_view",
        "payload": {},
    }

    await client.call(raw, live_state={}, receipt=False)
    await client.call(raw, live_state={}, receipt=False)

    assert len(calls) == 2
    assert not ledger_path.exists()


@pytest.mark.asyncio
async def test_concurrent_async_receipted_requests_use_one_transport() -> None:
    from src.rulesets.runtime_probe import RuntimeProbeClient

    calls: list[str] = []

    async def transport(request):
        calls.append(request["request_id"])
        await asyncio.sleep(0)
        return {"request_id": request["request_id"], "ok": True}

    client = RuntimeProbeClient(transport)
    request = {
        "protocol_version": 1, "runtime_id": "external:demo", "runtime_version": 1,
        "request_id": "intent:sample", "operation": "resolve_intent", "payload": {},
    }
    first, second = await asyncio.gather(client.call(request), client.call(request))
    assert first == second
    assert calls == ["intent:sample"]
