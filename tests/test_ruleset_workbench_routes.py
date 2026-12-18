"""Route skeleton tests for the character workbench endpoints (CWB0)."""

from __future__ import annotations

import json

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from src.localization.messages import t
from src.rulesets.contracts import RulesetCapabilities
from src.rulesets.dnd2024.character.authoring.contracts import CONTRACT_VERSION
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.access_control import WebAccessControl
from src.webui.routes.ruleset_workbench import (
    WORKBENCH_CONTRACT_VERSION,
    register_ruleset_workbench,
)
from src.webui.ruleset_draft_validation import MAX_BUILDER_DRAFT_BYTES

RULE_ID = "dnd2024_srd"
WORKBENCH_ACTIONS = ("plan", "evaluate", "commit", "sheet")


def _workbench_app() -> web.Application:
    app = web.Application()
    register_ruleset_workbench(app)
    return app


def _path(action: str) -> str:
    return f"/api/rules/{RULE_ID}/workbench/{action}"


@pytest.mark.asyncio
@pytest.mark.parametrize("action", WORKBENCH_ACTIONS)
async def test_b1_each_workbench_path_returns_not_implemented_envelope(action: str) -> None:
    async with TestClient(TestServer(_workbench_app())) as client:
        response = await client.post(_path(action), json={})
        body = await response.json()
    assert response.status == 501
    assert set(body) == {"ok", "contract_version", "error_code", "error"}
    assert body["ok"] is False
    assert body["contract_version"] == 1
    assert body["error_code"] == "workbench_not_implemented"
    assert isinstance(body["error"], str) and body["error"].strip()


@pytest.mark.asyncio
async def test_b2_body_size_limit_and_exact_boundary() -> None:
    limit = MAX_BUILDER_DRAFT_BYTES
    prefix, suffix = b'{"x":"', b'"}'
    padding = limit - len(prefix) - len(suffix)
    exact = prefix + b"a" * padding + suffix
    oversized = prefix + b"a" * (padding + 1) + suffix
    assert len(exact) == limit and len(oversized) == limit + 1
    async with TestClient(TestServer(_workbench_app())) as client:
        within = await client.post(
            _path("plan"), data=exact, headers={"Content-Type": "application/json"}
        )
        within_body = await within.json()
        too_big = await client.post(
            _path("evaluate"), data=oversized, headers={"Content-Type": "application/json"}
        )
        too_big_body = await too_big.json()
    assert within.status == 501
    assert within_body["error_code"] == "workbench_not_implemented"
    assert too_big.status == 413
    assert set(too_big_body) == {"ok", "contract_version", "error_code", "error"}
    assert too_big_body["ok"] is False
    assert too_big_body["contract_version"] == 1
    assert too_big_body["error_code"] == "request_too_large"
    assert too_big_body["error"]


@pytest.mark.asyncio
async def test_b3_invalid_json_returns_400_envelope() -> None:
    headers = {"Content-Type": "application/json"}
    async with TestClient(TestServer(_workbench_app())) as client:
        truncated = await client.post(_path("plan"), data=b"{", headers=headers)
        truncated_body = await truncated.json()
        empty = await client.post(_path("commit"), data=b"", headers=headers)
        empty_body = await empty.json()
    for response, body in ((truncated, truncated_body), (empty, empty_body)):
        assert response.status == 400
        assert set(body) == {"ok", "contract_version", "error_code", "error"}
        assert body["ok"] is False
        assert body["contract_version"] == 1
        assert body["error_code"] == "invalid_json"
        assert body["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", ([], "text", None))
async def test_b4_non_object_json_returns_invalid_request(payload: object) -> None:
    async with TestClient(TestServer(_workbench_app())) as client:
        response = await client.post(
            _path("evaluate"),
            data=json.dumps(payload),
            headers={"Content-Type": "application/json"},
        )
        body = await response.json()
    assert response.status == 400
    assert set(body) == {"ok", "contract_version", "error_code", "error"}
    assert body["ok"] is False
    assert body["contract_version"] == 1
    assert body["error_code"] == "invalid_request"
    assert body["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("action", WORKBENCH_ACTIONS)
async def test_b5_get_is_method_not_allowed(action: str) -> None:
    async with TestClient(TestServer(_workbench_app())) as client:
        response = await client.get(_path(action))
        text = await response.text()
    assert response.status == 405
    assert "workbench_not_implemented" not in text


def test_b6_public_builder_whitelist_includes_only_workbench_posts() -> None:
    for action in WORKBENCH_ACTIONS:
        assert WebAccessControl.is_public_ruleset_builder_request(
            make_mocked_request("POST", _path(action))
        ) is True
    assert WebAccessControl.is_public_ruleset_builder_request(
        make_mocked_request("POST", _path("unknown"))
    ) is False
    for action in WORKBENCH_ACTIONS:
        assert WebAccessControl.is_public_ruleset_builder_request(
            make_mocked_request("GET", _path(action))
        ) is False
    for action in ("choices", "validate", "derive", "finalize", "roll-abilities"):
        assert WebAccessControl.is_public_ruleset_builder_request(
            make_mocked_request("POST", f"/api/rules/{RULE_ID}/builder/{action}")
        ) is True
    for action in ("preview", "apply"):
        assert WebAccessControl.is_public_ruleset_builder_request(
            make_mocked_request("POST", f"/api/rules/{RULE_ID}/advancement/{action}")
        ) is True
    assert WebAccessControl.is_public_ruleset_builder_request(
        make_mocked_request("POST", f"/api/rules/{RULE_ID}/rest/resolve")
    ) is True
    assert WebAccessControl.is_public_ruleset_builder_request(
        make_mocked_request("GET", f"/api/rules/{RULE_ID}/experience")
    ) is True


def test_b7_character_workbench_capability_defaults_to_false() -> None:
    capabilities = RulesetCapabilities()
    assert capabilities.character_workbench is False
    serialized = capabilities.to_dict()
    assert serialized["character_workbench"] is False
    assert Dnd2024Runtime.capabilities.character_workbench is False


def test_b8_route_contract_version_matches_the_contract() -> None:
    assert WORKBENCH_CONTRACT_VERSION == CONTRACT_VERSION


def test_b9_workbench_transport_messages_are_localized() -> None:
    english = t("webui.routes.ruleset_workbench.not_implemented", "en")
    chinese = t("webui.routes.ruleset_workbench.not_implemented", "zh-CN")
    assert english.strip() and chinese.strip()
    assert english != chinese
    assert any("\u4e00" <= char <= "\u9fff" for char in chinese)
    for key in ("request_too_large", "invalid_json", "invalid_request"):
        for language in ("en", "zh-CN"):
            assert t(f"webui.routes.ruleset_workbench.{key}", language).strip()
