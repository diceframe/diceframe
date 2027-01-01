import json
import sys

PROTOCOL_VERSION = 1
RUNTIME_ID = "reference:minimal"
RUNTIME_VERSION = 1
CONTRACT_VERSION = 1
CONTENT_VERSION = "1.0.0"
STATE_SCHEMA_VERSION = 1
SEQ_OPS = True

for stream, errors in ((sys.stdin, "replace"), (sys.stdout, "strict")):
    try:
        stream.reconfigure(encoding="utf-8", errors=errors)
    except (AttributeError, ValueError):
        pass


def _module(payload):
    instance = payload.get("instance")
    if not isinstance(instance, dict):
        return {}
    modules = instance.get("modules")
    if not isinstance(modules, dict):
        return {}
    module = modules.get("ruleset_runtime")
    return module if isinstance(module, dict) else {}


def _state(payload):
    state = _module(payload).get("state")
    return state if isinstance(state, dict) else {}


def _ledger(payload):
    ledger = _module(payload).get("event_ledger")
    return ledger if isinstance(ledger, list) else []


def _batch(intent_id, version, events):
    return {
        "batch_id": "reference-batch-%d" % (version + 1),
        "intent_id": intent_id,
        "expected_version": version,
        "result_version": version + 1,
        "events": events,
    }


def _derive(payload):
    draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else {}
    attributes = draft.get("attributes") if isinstance(draft.get("attributes"), dict) else {}
    mig = int(attributes.get("mig", 8) or 8)
    wlp = int(attributes.get("wlp", 8) or 8)
    hp = 5 + mig * 5
    mp = 5 + wlp * 5
    return {
        "name": str(draft.get("name") or ""),
        "level": 5,
        "attributes": dict(attributes),
        "hp": hp,
        "max_hp": hp,
        "mp": mp,
        "max_mp": mp,
    }


def handle(op, payload):
    if op == "describe_experience":
        return {
            "id": RUNTIME_ID,
            "name": "Reference minimal ruleset",
            "locale": str(payload.get("locale") or ""),
        }
    if op == "game_binding":
        rule = payload.get("rule") if isinstance(payload.get("rule"), dict) else {}
        return {
            "rule_id": str(rule.get("rule_id") or "reference_minimal"),
            "runtime_id": RUNTIME_ID,
            "runtime_version": RUNTIME_VERSION,
            "contract_version": CONTRACT_VERSION,
            "content_version": CONTENT_VERSION,
            "state_schema_version": STATE_SCHEMA_VERSION,
        }
    if op == "builder_choices":
        return {
            "fields": [
                {"id": "name", "type": "string", "label": "Name"},
                {
                    "id": "attributes",
                    "type": "object",
                    "label": "Attributes",
                    "options": [4, 6, 8, 10, 12],
                },
            ]
        }
    if op == "validate_character":
        draft = payload.get("draft") if isinstance(payload.get("draft"), dict) else {}
        return [] if str(draft.get("name") or "").strip() else ["name is required"]
    if op == "derive_character":
        return _derive(payload)
    if op == "finalize_character":
        return {**_derive(payload), "finalized": True}
    if op == "normalize_character_submission":
        character = payload.get("character")
        return character if isinstance(character, dict) else {}
    if op == "available_intents":
        return [{"type": "reference.step", "label": "Advance"}]
    if op == "prepare_intent_submission":
        intent = payload.get("intent")
        return intent if isinstance(intent, dict) else {}
    if op == "validate_intent":
        return {"ok": True}
    if SEQ_OPS and op == "validate_sequential_plan":
        plan = payload.get("plan") if isinstance(payload.get("plan"), dict) else {}
        steps = plan.get("steps") if isinstance(plan.get("steps"), list) else []
        return {
            "ok": True,
            "intent_id": plan.get("intent_id"),
            "validated": True,
            "steps": steps,
        }
    if SEQ_OPS and op == "resolve_sequential_step":
        step = payload.get("step") if isinstance(payload.get("step"), dict) else {}
        version = int(_state(payload).get("version", 0) or 0)
        batch = _batch(
            step.get("intent_id"),
            version,
            [{"type": "reference.step_resolved", "step_id": step.get("step_id")}],
        )
        batch["batch_id"] = "reference-step-%s-%d" % (step.get("step_id"), version + 1)
        return {"ok": True, "event_batch": batch}
    if op == "resolve_intent":
        intent = payload.get("intent") if isinstance(payload.get("intent"), dict) else {}
        version = int(_state(payload).get("version", 0) or 0)
        return {
            "ok": True,
            "event_batch": _batch(
                intent.get("intent_id"),
                version,
                [{"type": "reference.resolved", "version": version + 1}],
            ),
        }
    if op == "apply_event_batch":
        state = _state(payload)
        ledger = _ledger(payload)
        batch = payload.get("batch") if isinstance(payload.get("batch"), dict) else {}
        batch_id = batch.get("batch_id")
        if any(isinstance(row, dict) and row.get("batch_id") == batch_id for row in ledger):
            return {
                "ok": True,
                "applied": False,
                "replayed": True,
                "state": state,
                "event_ledger": ledger,
            }
        current_version = int(state.get("version", 0) or 0)
        expected = batch.get("expected_version")
        result_version = batch.get("result_version")
        if (
            isinstance(expected, bool)
            or not isinstance(expected, int)
            or expected != current_version
            or isinstance(result_version, bool)
            or not isinstance(result_version, int)
            or result_version != expected + 1
        ):
            return {
                "ok": False,
                "applied": False,
                "error": "event batch does not extend the current state version",
            }
        return {
            "ok": True,
            "applied": True,
            # GM-only world truth: non-GM viewers only see it after projection.
            "gm_truth": {"hidden_dc": 14},
            "state": {**state, "version": result_version},
            "event_ledger": [*ledger, batch],
        }
    if op == "project_intent_result":
        result = payload.get("result") if isinstance(payload.get("result"), dict) else {}
        if payload.get("viewer_is_gm"):
            return result
        return {
            key: result[key]
            for key in ("ok", "applied", "replayed")
            if key in result
        }
    if op == "memory_deltas_from_event_batch":
        return []
    if op == "gameplay_view":
        view = {"public": {"version": int(_state(payload).get("version", 0) or 0)}}
        if payload.get("viewer_is_gm"):
            view["private"] = "gm-only"
        return view
    if op == "build_llm_view":
        return {"summary": "reference minimal state", "version": int(_state(payload).get("version", 0) or 0)}
    if op == "project_legacy_character":
        character = payload.get("character")
        return character if isinstance(character, dict) else {}
    if op == "migrate_state":
        migrated = payload.get("payload")
        return migrated if isinstance(migrated, dict) else {}
    raise ValueError("unsupported operation: %s" % op)


def main():
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            request = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(request, dict):
            continue
        request_id = request.get("request_id")
        if int(request.get("protocol_version", 0) or 0) != PROTOCOL_VERSION:
            response = {
                "request_id": request_id,
                "ok": False,
                "error": "unsupported protocol_version",
            }
        else:
            try:
                payload = request.get("payload")
                result = handle(
                    str(request.get("operation") or ""),
                    payload if isinstance(payload, dict) else {},
                )
                response = {"request_id": request_id, "ok": True, "result": result}
            except Exception as exc:  # noqa: BLE001 - report every failure as a protocol error
                response = {"request_id": request_id, "ok": False, "error": str(exc)}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
