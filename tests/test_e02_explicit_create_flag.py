"""E02: server-authoritative explicit_create_enabled flag & keep_draft stale contract."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from src.webui.services.module_selection_creation import ExplicitSelectionCoordinator


def _coordinator(*, gate_on: bool, preview_ok: bool = True, rev: str = "sha256:rev-1"):
    def _preview(_deps: Any, **_kw: Any) -> dict[str, Any]:
        if not preview_ok:
            return {"ok": False, "error_code": "rule_not_found", "error": "missing"}
        return {
            "ok": True,
            "resolved_runtime": {"id": "core:dnd2024", "version": 1},
            "ordered_modules": [{"id": "pack-a", "reason": "requested", "version": "1.0.0"}],
            "blockers": [],
            "warnings": [],
            "adventure": None,
            "selection_revision": rev,
            "viewer_scope": "player",
            "can_continue": True,
        }

    return ExplicitSelectionCoordinator(
        preview_dependencies=SimpleNamespace(revision_store=None),
        preview_fn=_preview,
        entries_for_scope=lambda _ids, _rt: {"pack-a": {"version": "1.0.0", "digest": "sha256:a"}},
        gate=lambda: gate_on,
    )


def test_e02_coordinator_preview_exposes_explicit_create_enabled_flag() -> None:
    """Preview reports explicit_create_enabled faithfully without turning the default gate on."""
    off = _coordinator(gate_on=False)
    pv_off = off.preview({"rule_id": "dnd2024", "module_selection": {"schema_version": 1, "requested": ["pack-a"]}})
    assert pv_off["ok"] is True
    assert pv_off["explicit_create_enabled"] is False

    on = _coordinator(gate_on=True)
    pv_on = on.preview({"rule_id": "dnd2024", "module_selection": {"schema_version": 1, "requested": ["pack-a"]}})
    assert pv_on["ok"] is True
    assert pv_on["explicit_create_enabled"] is True


def test_e02_coordinator_prepare_stale_revision_returns_keep_draft_and_reconfirmation() -> None:
    """When background state changes after preview confirmation, prepare keeps the user's draft."""
    coord = _coordinator(gate_on=True, rev="sha256:rev-live")
    res = coord.prepare(
        rule_id="dnd2024",
        language="en",
        world_id="w1",
        adventure_id="",
        adventure_source_kind="",
        adventure_source_id="",
        module_selection={"schema_version": 1, "requested": ["pack-a"]},
        selection_revision="sha256:rev-old",
    )
    assert res["ok"] is False
    assert res["error_code"] == "MODULE_SELECTION_STALE"
    assert res["keep_draft"] is True
    assert res["requires_reconfirmation"] is True
    assert res["selection_revision"] == "sha256:rev-live"
    assert isinstance(res["diffs"], list) and len(res["diffs"]) > 0


def test_e02_api_open_builder_context_merges_path_rule_id() -> None:
    """URL path rule_id must populate/override payload rule_id when opening builder context."""
    import asyncio
    import json
    from unittest.mock import patch

    from src.webui.routes.rules import api_open_builder_context

    captured: list[dict[str, Any]] = []

    class _FakeApi:
        def open_builder_context(self, payload: dict[str, Any]) -> dict[str, Any]:
            captured.append(dict(payload))
            return {"ok": True, "context_id": "bctx_path", "selection_revision": "sha256:rev-1"}

    class _FakeRequest:
        def __init__(self, rule_id: str, body: dict[str, Any], user_id: str = "gm-1") -> None:
            self.match_info = {"rule_id": rule_id}
            self.content_length = None
            self._body = body
            self._user_id = user_id

        def get(self, key: str, default: Any = None) -> Any:
            return self._user_id if key == "user_id" else default

        async def json(self) -> dict[str, Any]:
            return self._body

    async def _run() -> None:
        with patch("src.webui.routes.rules._get_api", return_value=_FakeApi()):
            # Case 1: body omits rule_id
            req_missing = _FakeRequest(
                "dnd2024_srd",
                {"module_selection": {"schema_version": 1, "requested": []}},
            )
            resp1 = await api_open_builder_context(req_missing)  # type: ignore[arg-type]
            assert resp1.status == 200
            assert json.loads(resp1.text)["context_id"] == "bctx_path"

            # Case 2: body contains a mismatched rule_id -> path wins
            req_mismatch = _FakeRequest(
                "coc7_core",
                {"rule_id": "evil_other_rule", "module_selection": {"schema_version": 1, "requested": []}},
                user_id="player-2",
            )
            resp2 = await api_open_builder_context(req_mismatch)  # type: ignore[arg-type]
            assert resp2.status == 200

    asyncio.run(_run())
    assert captured[0]["rule_id"] == "dnd2024_srd"
    assert captured[0]["owner_uid"] == "gm-1"
    assert captured[1]["rule_id"] == "coc7_core"
    assert captured[1]["owner_uid"] == "player-2"
