"""Pack-private mechanics state tests (L3b ABI v1 §6.2)."""

from __future__ import annotations

import hashlib

import pytest

from src.engine.game_instance import GameInstance
from src.plugin_host.mechanics import (
    MechanicsRuntimeError,
    apply_state_updates,
    load_pack_state,
    pack_state_digest,
    parse_state_scope,
    write_pack_state,
)
from src.plugin_host.mechanics.limits import MAX_STATE_SCOPE_BYTES
from src.plugin_host.mechanics.payload import canonical_json
from src.plugin_host.mechanics.state import (
    contribution_slot,
    normalize_pack_scopes,
)

PLUGIN = "example.pack"
CONTRIB = "core-mechanics"


def _error_code(callable_, *args, **kwargs) -> str:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value.code


def _instance() -> GameInstance:
    return GameInstance(game_key=("web", "target", "account"), run_id="run_state")


# ---- scopes ---------------------------------------------------------------


@pytest.mark.parametrize("raw", ["game", "actor:hero-1", "actor:hero_1", "actor:a"])
def test_parse_state_scope_accepts_closed_forms(raw: str) -> None:
    assert parse_state_scope(raw) == raw


@pytest.mark.parametrize(
    "raw",
    ["", "scene", "actor:", "actor: Hero", "actor:Hero", "actor:hero ", "GAME", None, 1],
)
def test_parse_state_scope_rejects_everything_else(raw: object) -> None:
    assert _error_code(parse_state_scope, raw) == "mechanics_payload_invalid"


def test_normalize_scopes_copies_values_and_is_order_independent() -> None:
    original = {"game": {"counter": 1}, "actor:hero-1": {"marked": True}}
    normalised = normalize_pack_scopes(original)
    assert normalised == original
    assert normalised is not original
    normalised["game"]["counter"] = 99
    assert original["game"]["counter"] == 1
    assert normalize_pack_scopes(None) == {}
    assert _error_code(normalize_pack_scopes, []) == "mechanics_payload_invalid"


def test_digest_matches_canonical_bytes_and_tracks_changes() -> None:
    scopes = {"game": {"counter": 1}, "actor:hero-1": {"marked": True}}
    ordered = {scope: scopes[scope] for scope in sorted(scopes)}
    expected = "sha256:" + hashlib.sha256(canonical_json(ordered)).hexdigest()
    assert pack_state_digest(scopes) == expected
    assert pack_state_digest({"actor:hero-1": {"marked": True}, "game": {"counter": 1}}) == expected
    assert pack_state_digest({"game": {"counter": 2}}) != expected
    assert pack_state_digest({}) == "sha256:" + hashlib.sha256(b"{}").hexdigest()


def test_state_updates_replace_whole_values_and_clear_with_null() -> None:
    current = {"game": {"counter": 1}, "actor:hero-1": {"marked": True}}
    updated = apply_state_updates(
        current,
        [
            {"scope": "game", "value": {"counter": 2, "extra": [1, 2]}},
            {"scope": "actor:hero-1", "value": None},
            {"scope": "actor:ally-2", "value": {"tag": "x"}},
        ],
    )
    assert updated == {"game": {"counter": 2, "extra": [1, 2]}, "actor:ally-2": {"tag": "x"}}
    assert current == {"game": {"counter": 1}, "actor:hero-1": {"marked": True}}


def test_state_updates_none_and_empty_are_noops() -> None:
    current = {"game": {"counter": 1}}
    assert apply_state_updates(current, None) == current
    assert apply_state_updates(current, []) == current


@pytest.mark.parametrize(
    "updates",
    [
        "game",
        {"scope": "game", "value": 1},
        [1],
        [{"scope": "game"}],
        [{"scope": "game", "value": 1, "extra": 2}],
        [{"scope": "bogus", "value": 1}],
        [{"scope": "actor:hero-1"}],
        [{"scope": None, "value": 1}],
    ],
)
def test_state_update_shape_rejections(updates: object) -> None:
    assert _error_code(apply_state_updates, {}, updates) == "mechanics_payload_invalid"


def test_duplicate_scope_in_one_batch_is_rejected() -> None:
    updates = [
        {"scope": "game", "value": {"a": 1}},
        {"scope": "game", "value": {"a": 2}},
    ]
    assert _error_code(apply_state_updates, {}, updates) == "mechanics_payload_invalid"


def test_state_updates_reject_floats() -> None:
    assert _error_code(
        apply_state_updates, {}, [{"scope": "game", "value": {"ratio": 1.5}}],
    ) == "mechanics_payload_float_forbidden"


def test_per_scope_size_limit_is_enforced() -> None:
    big = {"blob": "x" * (MAX_STATE_SCOPE_BYTES + 1)}
    assert _error_code(
        apply_state_updates, {}, [{"scope": "game", "value": big}],
    ) == "mechanics_state_too_large"
    just_under = {"blob": "x" * (MAX_STATE_SCOPE_BYTES - 64)}
    assert apply_state_updates({}, [{"scope": "game", "value": just_under}]) == {
        "game": just_under,
    }


def test_total_size_limit_is_enforced_across_scopes() -> None:
    chunk = "y" * 60_000
    updates = [
        {"scope": f"actor:unit-{index}", "value": {"blob": chunk}} for index in range(5)
    ]
    assert _error_code(apply_state_updates, {}, updates) == "mechanics_state_too_large"


# ---- slot storage ---------------------------------------------------------


def test_missing_slot_reads_as_empty_state() -> None:
    instance = _instance()
    state = load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1)
    assert state.scopes == {}
    assert state.digest == pack_state_digest({})
    assert state.state_schema_version == 1
    assert contribution_slot(instance, PLUGIN, CONTRIB) is None


def test_write_and_reload_pack_state() -> None:
    instance = _instance()
    written = write_pack_state(
        instance,
        PLUGIN,
        CONTRIB,
        state_schema_version=1,
        scopes={"game": {"counter": 1}, "actor:hero-1": {"marked": True}},
    )
    assert written.digest == pack_state_digest(written.scopes)
    loaded = load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1)
    assert loaded.scopes == written.scopes
    assert loaded.digest == written.digest
    stored = contribution_slot(instance, PLUGIN, CONTRIB)
    assert stored is not None
    assert stored["schema_version"] == 1
    assert stored["state_schema_version"] == 1
    assert stored["digest"] == written.digest


def test_write_pack_state_preserves_sibling_slot_fields() -> None:
    instance = _instance()
    slot = contribution_slot(instance, PLUGIN, CONTRIB, create=True)
    assert slot is not None
    slot["actions"] = {"act-1": {"kept": True}}
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"a": 1}})
    assert contribution_slot(instance, PLUGIN, CONTRIB)["actions"] == {"act-1": {"kept": True}}


def test_state_schema_version_mismatch_fails_closed() -> None:
    instance = _instance()
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=2, scopes={"game": {"a": 1}})
    assert _error_code(
        load_pack_state, instance, PLUGIN, CONTRIB, state_schema_version=1,
    ) == "mechanics_state_version_mismatch"


def test_tampered_digest_or_slot_shape_fails_closed() -> None:
    instance = _instance()
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"a": 1}})
    slot = contribution_slot(instance, PLUGIN, CONTRIB)
    assert slot is not None
    slot["digest"] = "sha256:" + "0" * 64
    assert _error_code(
        load_pack_state, instance, PLUGIN, CONTRIB, state_schema_version=1,
    ) == "mechanics_payload_invalid"

    slot["digest"] = pack_state_digest({"game": {"a": 1}})
    slot["schema_version"] = 2
    assert _error_code(
        load_pack_state, instance, PLUGIN, CONTRIB, state_schema_version=1,
    ) == "mechanics_payload_invalid"

    slot["schema_version"] = True
    assert _error_code(
        load_pack_state, instance, PLUGIN, CONTRIB, state_schema_version=1,
    ) == "mechanics_payload_invalid"

    slot["schema_version"] = 1
    slot["scopes"] = []
    assert _error_code(
        load_pack_state, instance, PLUGIN, CONTRIB, state_schema_version=1,
    ) == "mechanics_payload_invalid"


def test_corrupt_modules_container_fails_closed() -> None:
    instance = _instance()
    instance.modules["mechanics"] = []
    assert _error_code(contribution_slot, instance, PLUGIN, CONTRIB) == "mechanics_payload_invalid"
    instance.modules["mechanics"] = {PLUGIN: "not-a-dict"}
    assert _error_code(contribution_slot, instance, PLUGIN, CONTRIB) == "mechanics_payload_invalid"


def test_pack_state_survives_save_roundtrip_without_schema_bump() -> None:
    instance = _instance()
    write_pack_state(
        instance, PLUGIN, CONTRIB, state_schema_version=1,
        scopes={"game": {"counter": 3}, "actor:hero-1": {"marked": True}},
    )
    payload = instance.to_dict()
    assert payload["modules"]["mechanics"][PLUGIN][CONTRIB]["scopes"] == {
        "actor:hero-1": {"marked": True},
        "game": {"counter": 3},
    }
    loaded = GameInstance.from_dict(payload)
    state = load_pack_state(loaded, PLUGIN, CONTRIB, state_schema_version=1)
    assert state.scopes == {"game": {"counter": 3}, "actor:hero-1": {"marked": True}}


def test_legacy_save_without_mechanics_slot_loads_empty() -> None:
    payload = _instance().to_dict()
    assert "mechanics" not in payload["modules"]
    loaded = GameInstance.from_dict(payload)
    assert load_pack_state(loaded, PLUGIN, CONTRIB, state_schema_version=1).scopes == {}

# ---- lifecycle hooks (module_hooks) ---------------------------------------


def test_instance_reset_clears_mechanics_slot() -> None:
    from src.engine import module_hooks

    instance = _instance()
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"x": 1}})
    module_hooks.run(module_hooks.INSTANCE_RESET, instance)
    assert "mechanics" not in instance.modules


def test_round_commit_carries_before_image_and_rewind_restores_it() -> None:
    from src.engine import module_hooks
    from src.plugin_host.mechanics.state import LOG_FIELD

    instance = _instance()
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"n": 1}})
    module_hooks.run(module_hooks.ROUND_PROCESSING_BEGIN, instance)
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"n": 2}})
    entry: dict = {}
    module_hooks.run(module_hooks.ROUND_COMMIT, instance, entry, None)
    assert entry[LOG_FIELD]["example.pack"]["core-mechanics"]["scopes"] == {"game": {"n": 1}}
    assert "__round_before__" not in instance.modules["mechanics"]
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"n": 9}})
    module_hooks.run(
        module_hooks.ROUND_REWIND_RESTORE, instance, entry, 1,
        module_hooks.REWIND_SOURCE_ROLLBACK,
    )
    assert load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1).scopes == {
        "game": {"n": 1},
    }


def test_round_abort_restores_processing_begin_state() -> None:
    from src.engine import module_hooks

    instance = _instance()
    module_hooks.run(module_hooks.ROUND_PROCESSING_BEGIN, instance)
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"n": 1}})
    assert module_hooks.run_any(module_hooks.ROUND_ABORT, instance) is True
    assert "mechanics" not in instance.modules

    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"n": 1}})
    module_hooks.run(module_hooks.ROUND_PROCESSING_BEGIN, instance)
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"n": 3}})
    assert module_hooks.run_any(module_hooks.ROUND_ABORT, instance) is True
    assert load_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1).scopes == {
        "game": {"n": 1},
    }


def test_rewind_without_entry_before_image_removes_slot() -> None:
    from src.engine import module_hooks

    instance = _instance()
    write_pack_state(instance, PLUGIN, CONTRIB, state_schema_version=1, scopes={"game": {"n": 1}})
    module_hooks.run(
        module_hooks.ROUND_REWIND_RESTORE, instance, {}, 1,
        module_hooks.REWIND_SOURCE_ROLLBACK,
    )
    assert "mechanics" not in instance.modules


def test_mechanics_lifecycle_hooks_register_with_engine_modules() -> None:
    import subprocess
    import sys

    script = (
        "import src.engine.modules; "
        "from src.engine import module_hooks; "
        "points = ["
        "module_hooks.ROUND_PROCESSING_BEGIN, "
        "module_hooks.ROUND_COMMIT, "
        "module_hooks.ROUND_ABORT, "
        "module_hooks.ROUND_REWIND_RESTORE, "
        "module_hooks.INSTANCE_RESET"
        "]; "
        "assert all('mechanics' in [name for name, _ in module_hooks._HANDLERS[p]] for p in points); "
        "assert 'src.plugin_host.mechanics.state' not in __import__('sys').modules"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
