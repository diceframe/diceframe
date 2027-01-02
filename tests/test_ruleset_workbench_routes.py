"""HTTP contract tests for the character workbench routes (CWB1a)."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer, make_mocked_request

from src.localization.messages import t
from src.rulesets.contracts import RulesetCapabilities
from src.rulesets.dnd2024.character.authoring import (
    CommitResponse,
    EvaluateResponse,
    PlanResponse,
    SheetResponse,
)
from src.rulesets.dnd2024.character.authoring.contracts import CONTRACT_VERSION
from src.rulesets.dnd2024.character.authoring.error_codes import (
    WORKBENCH_HTTP_ERROR_CODES,
    WORKBENCH_HTTP_STATUS,
)
from src.rulesets.dnd2024.progression.advancement import Dnd2024AdvancementEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.legacy_adapter import LegacyRulesetAdapter
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.access_control import WebAccessControl
from src.webui.routes.rules import register_rules
from src.webui.routes.ruleset_workbench import (
    WORKBENCH_CONTRACT_VERSION,
    _STATUS_BY_CODE,
    register_ruleset_workbench,
)
from src.webui.ruleset_draft_validation import (
    MAX_BUILDER_DRAFT_BYTES,
    MAX_BUILDER_DRAFT_DEPTH,
    MAX_BUILDER_DRAFT_NODES,
)

RULE_ID = "dnd2024_srd"
WORKBENCH_ACTIONS = ("plan", "evaluate", "commit", "sheet")
ROLL_PATH = f"/api/rules/{RULE_ID}/builder/roll-abilities"


def _template(runtime_id: str = "core:dnd2024") -> dict:
    return {
        "rule_id": RULE_ID,
        "runtime": {"id": runtime_id, "minimum_version": 1},
    }


class _FakeApi:
    """Minimal WebAPI shim with no ``rule_detail`` attribute."""

    def __init__(
        self,
        data_dir: Path,
        templates: dict[str, dict] | None = None,
    ) -> None:
        self.data_dir = str(data_dir)
        self._templates = (
            dict(templates) if templates is not None else {RULE_ID: _template()}
        )
        self.get_game_instance = lambda _key: None

        async def _save(_instance) -> None:
            return None

        self.save_game_instance = _save

    def get_rule_template(self, rule_id: str, language: str = "") -> dict:
        del language
        template = self._templates.get(rule_id)
        if template is None:
            return {
                "ok": False,
                "error_code": "RULE_NOT_FOUND",
                "error": "rule not found",
            }
        return {"ok": True, "rule": template}


class _NoWorkbenchRuntime:
    runtime_id = "test:no-workbench"
    runtime_version = 1
    capabilities = SimpleNamespace(
        character_workbench=False, character_builder="legacy",
    )


def _registry(runtime: Dnd2024Runtime | None = None) -> RulesetRuntimeRegistry:
    return RulesetRuntimeRegistry([
        runtime or Dnd2024Runtime(),
        LegacyRulesetAdapter(),
        _NoWorkbenchRuntime(),
    ])


def _workbench_app(
    tmp_path: Path,
    *,
    api: _FakeApi | None = None,
    with_api: bool = True,
    with_subsystems: bool = True,
    runtime: Dnd2024Runtime | None = None,
) -> web.Application:
    @web.middleware
    async def identity(request: web.Request, handler):
        request["user_id"] = request.headers.get("X-Test-User", "")
        request["owner_authenticated"] = request.headers.get("X-Test-Owner") == "1"
        return await handler(request)

    app = web.Application(middlewares=[identity])
    if with_api:
        app["api"] = api if api is not None else _FakeApi(tmp_path)
    if with_subsystems:
        app["subsystems"] = SimpleNamespace(
            ruleset_registry=_registry(runtime),
        )
    register_ruleset_workbench(app)
    return app


def _path(action: str, rule_id: str = RULE_ID) -> str:
    return f"/api/rules/{rule_id}/workbench/{action}"


def _quick_character(runtime: Dnd2024Runtime) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"]
        if item["id"] == "stalwart_guardian"
    )
    return runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Route Target"},
    )["ruleset_character"]


@pytest.mark.asyncio
async def test_b1_workbench_routes_return_model_valid_results(tmp_path: Path) -> None:
    runtime = Dnd2024Runtime()
    app = _workbench_app(tmp_path, runtime=runtime)
    draft = {"locale": "en", "name": "Route Tester"}
    canonical = _quick_character(runtime)
    plan_id = runtime.workbench_plan(
        _template(), {"mode": "creation", "draft": draft},
    )["result"]["plan_id"]
    async with TestClient(TestServer(app)) as client:
        plan_response = await client.post(
            _path("plan"), json={"mode": "creation", "draft": draft},
        )
        plan_body = await plan_response.json()
        evaluate_response = await client.post(
            _path("evaluate"),
            json={
                "plan_id": plan_id,
                "draft_revision": 1,
                "draft": draft,
            },
        )
        evaluate_body = await evaluate_response.json()
        sheet_response = await client.post(
            _path("sheet"),
            json={
                "character": {
                    "ruleset_character": canonical,
                    "language": "en",
                },
            },
        )
        sheet_body = await sheet_response.json()
    for response, body, model in (
        (plan_response, plan_body, PlanResponse),
        (evaluate_response, evaluate_body, EvaluateResponse),
        (sheet_response, sheet_body, SheetResponse),
    ):
        assert response.status == 200
        assert set(body) == {"ok", "contract_version", "result"}
        assert body["ok"] is True
        assert body["contract_version"] == CONTRACT_VERSION
        model.model_validate(body)


def _wizard_draft(runtime: Dnd2024Runtime) -> dict:
    presets = runtime.builder_choices(None, {"locale": "en"})["quick_presets"]
    preset = next(item for item in presets if item["id"] == "curious_arcanist")
    return {**preset["draft"], "locale": "en", "name": "Route Student"}


def _levelled_fighter(runtime: Dnd2024Runtime, level: int) -> dict:
    presets = runtime.builder_choices(None, {"locale": "en"})["quick_presets"]
    preset = next(item for item in presets if item["id"] == "stalwart_guardian")
    canonical = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Route Target"},
    )["ruleset_character"]
    engine = Dnd2024AdvancementEngine(runtime.load_bundle("en"))
    while canonical["build"]["level"] < level:
        requirements = engine.preview_next_level(canonical)["requirements"]
        if any(row["id"] == "subclass_ref" for row in requirements):
            canonical = engine.apply_next_level(
                canonical, {"subclass_ref": "subclass:champion"},
            )
        else:
            canonical = engine.apply_next_level(canonical, {})
    return canonical


def _advancement_route_fixture(
    runtime: Dnd2024Runtime,
) -> tuple[dict, dict, dict]:
    card = {
        "id": "card:route-target",
        "rule_id": RULE_ID,
        "schema_version": 2,
        "character_name": "Route Target",
        "language": "en",
        "gold": 42,
        "equipment": [],
        "ruleset_revision": 3,
        "ruleset_operation_log": [{"operation_id": "legacy-route"}],
        "ruleset_character": _levelled_fighter(runtime, 3),
    }
    draft = {
        "class_ref": "class:fighter",
        "species_ref": "species:human",
        "background_ref": "background:soldier",
        "locale": "en",
        "features": {"subclass_ref": "subclass:champion"},
        "choices": {
            "subclass_ref": "subclass:champion",
            "ability_score_increases": {"str": 1, "con": 1},
            "feat_ref": "feat:ability_score_improvement",
        },
    }
    target = {"kind": "card", "card_id": card["id"]}
    plan = runtime.workbench_plan(
        _template(),
        {"mode": "advancement", "target_level": 4, "target": target, "draft": draft},
        target_character={
            "ruleset_character": card["ruleset_character"],
            "ruleset_revision": 3,
        },
    )
    assert plan["ok"] is True, plan
    request = {
        "plan_id": plan["result"]["plan_id"],
        "operation_id": "route-card-op-1",
        "expected_revision": 3,
        "draft_revision": 1,
        "target": target,
        "draft": draft,
    }
    return card, request, plan["result"]


@pytest.mark.asyncio
async def test_b2_commit_creation_route_returns_model_valid_result(
    tmp_path: Path,
) -> None:
    runtime = Dnd2024Runtime()
    draft = _wizard_draft(runtime)
    plan = runtime.workbench_plan(
        _template(), {"mode": "creation", "draft": draft},
    )
    request = {
        "plan_id": plan["result"]["plan_id"],
        "operation_id": "route-create-1",
        "draft_revision": 1,
        "draft": draft,
    }
    app = _workbench_app(tmp_path, runtime=runtime)
    async with TestClient(TestServer(app)) as client:
        response = await client.post(_path("commit"), json=request)
        body = await response.json()
    assert response.status == 200
    assert set(body) == {"ok", "contract_version", "result"}
    assert body["ok"] is True
    assert body["contract_version"] == CONTRACT_VERSION
    parsed = CommitResponse.model_validate(body)
    assert parsed.result.mode.value == "creation"
    assert parsed.result.revision is None
    assert parsed.result.replayed is False
    assert parsed.result.plan_id == request["plan_id"]
    assert parsed.result.operation_id == request["operation_id"]


@pytest.mark.asyncio
async def test_b2_commit_card_route_updates_library_and_checks_owner(
    tmp_path: Path,
) -> None:
    runtime = Dnd2024Runtime()
    card, request, _plan = _advancement_route_fixture(runtime)
    cards_path = tmp_path / "character_cards.json"
    cards_path.write_text(json.dumps([card]), encoding="utf-8")
    initial_text = cards_path.read_text(encoding="utf-8")
    app = _workbench_app(tmp_path, runtime=runtime)
    async with TestClient(TestServer(app)) as client:
        denied_response = await client.post(_path("commit"), json=request)
        denied_body = await denied_response.json()
        assert cards_path.read_text(encoding="utf-8") == initial_text
        allowed_response = await client.post(
            _path("commit"), json=request, headers={"X-Test-Owner": "1"},
        )
        allowed_body = await allowed_response.json()
        replay_response = await client.post(
            _path("commit"), json=request, headers={"X-Test-Owner": "1"},
        )
        replay_body = await replay_response.json()
    assert denied_response.status == 404
    assert denied_body["error_code"] == "target_not_found"
    assert allowed_response.status == 200
    parsed = CommitResponse.model_validate(allowed_body)
    assert parsed.result.revision == 4
    assert parsed.result.replayed is False
    stored = json.loads(cards_path.read_text(encoding="utf-8"))
    assert stored[0]["ruleset_revision"] == 4
    assert len(stored[0]["ruleset_workbench_operations"]) == 1
    assert stored[0]["ruleset_operation_log"] == [{"operation_id": "legacy-route"}]
    assert replay_response.status == 200
    replayed = CommitResponse.model_validate(replay_body)
    assert replayed.result.replayed is True
    assert replayed.result.revision == 4
    assert json.loads(cards_path.read_text(encoding="utf-8")) == stored


@pytest.mark.asyncio
async def test_c10_removed_stub_and_empty_commit_is_invalid_request(
    tmp_path: Path,
) -> None:
    import src.rulesets.dnd2024.character.authoring as authoring

    assert "workbench_not_implemented" not in WORKBENCH_HTTP_ERROR_CODES
    assert "workbench_not_implemented" not in WORKBENCH_HTTP_STATUS
    assert "workbench_not_implemented" not in _STATUS_BY_CODE
    assert set(WORKBENCH_HTTP_ERROR_CODES) == set(WORKBENCH_HTTP_STATUS)
    assert set(WORKBENCH_HTTP_STATUS.values()) <= {400, 404, 409, 413, 422, 501}
    schema_path = (
        Path(__file__).parent
        / "fixtures"
        / "character_workbench"
        / "contract.schema.json"
    )
    assert "workbench_not_implemented" not in schema_path.read_text(encoding="utf-8")
    assert "workbench_not_implemented" not in json.dumps(
        authoring.contract_schema(),
    )
    async with TestClient(TestServer(_workbench_app(tmp_path))) as client:
        for action in WORKBENCH_ACTIONS:
            response = await client.post(_path(action), json={})
            body = await response.json()
            assert response.status == 400
            assert body["ok"] is False
            assert body["error_code"] == "invalid_request"
            assert body["error"].strip()


@pytest.mark.asyncio
async def test_b3_body_validation_shapes_across_all_workbench_paths(
    tmp_path: Path,
) -> None:
    limit = MAX_BUILDER_DRAFT_BYTES
    prefix, suffix = b'{"x":"', b'"}'
    padding = limit - len(prefix) - len(suffix)
    oversized = prefix + b"a" * (padding + 1) + suffix

    deep: object = "leaf"
    for _ in range(MAX_BUILDER_DRAFT_DEPTH + 2):
        deep = {"a": deep}
    many_nodes = {"items": list(range(MAX_BUILDER_DRAFT_NODES + 1))}
    json_headers = {"Content-Type": "application/json"}
    async with TestClient(TestServer(_workbench_app(tmp_path))) as client:
        for action in WORKBENCH_ACTIONS:
            path = _path(action)
            bad_json = await client.post(path, data=b"{", headers=json_headers)
            bad_json_body = await bad_json.json()
            assert bad_json.status == 400
            assert bad_json_body["error_code"] == "invalid_json"
            assert set(bad_json_body) == {
                "ok", "contract_version", "error_code", "error",
            }
            for payload in ([], "text", None):
                response = await client.post(
                    path,
                    data=json.dumps(payload),
                    headers=json_headers,
                )
                body = await response.json()
                assert response.status == 400
                assert body["error_code"] == "invalid_request"
                assert set(body) == {"ok", "contract_version", "error_code", "error"}
            too_big = await client.post(
                path, data=oversized, headers=json_headers,
            )
            too_big_body = await too_big.json()
            assert too_big.status == 413
            assert too_big_body["error_code"] == "request_too_large"
            for bad_shape in (deep, many_nodes):
                response = await client.post(path, json=bad_shape)
                body = await response.json()
                assert response.status == 400
                assert body["error_code"] == "invalid_request"
                assert set(body) == {
                    "ok", "contract_version", "error_code", "error",
                }


@pytest.mark.asyncio
async def test_b4_model_validation_failures_return_invalid_request(
    tmp_path: Path,
) -> None:
    async with TestClient(TestServer(_workbench_app(tmp_path))) as client:
        plan_response = await client.post(
            _path("plan"),
            json={
                "mode": "creation",
                "target": {"kind": "card", "card_id": "c1"},
                "draft": {"locale": "en"},
            },
        )
        plan_body = await plan_response.json()
        evaluate_response = await client.post(
            _path("evaluate"),
            json={
                "plan_id": "not-a-plan",
                "draft_revision": 1,
                "draft": {"locale": "en"},
            },
        )
        evaluate_body = await evaluate_response.json()
    for response, body in (
        (plan_response, plan_body),
        (evaluate_response, evaluate_body),
    ):
        assert response.status == 400
        assert set(body) == {"ok", "contract_version", "error_code", "error"}
        assert body["ok"] is False
        assert body["contract_version"] == WORKBENCH_CONTRACT_VERSION
        assert body["error_code"] == "invalid_request"
        assert body["error"].strip()


@pytest.mark.asyncio
async def test_b5_unknown_rule_unsupported_runtime_and_missing_subsystems(
    tmp_path: Path,
) -> None:
    draft = {"locale": "en"}
    async with TestClient(TestServer(_workbench_app(tmp_path))) as client:
        missing_rule = await client.post(
            _path("plan", "missing_rule"),
            json={"mode": "creation", "draft": draft},
        )
        missing_rule_body = await missing_rule.json()
    assert missing_rule.status == 404
    assert missing_rule_body["error_code"] == "rule_not_found"
    assert set(missing_rule_body) == {
        "ok", "contract_version", "error_code", "error",
    }

    unknown_runtime_template = {
        RULE_ID: {"rule_id": RULE_ID, "runtime": {"id": "test:none"}},
    }
    unsupported_templates = {
        RULE_ID: {"rule_id": RULE_ID, "runtime": {"id": "test:no-workbench"}},
    }
    for api, status in (
        (_FakeApi(tmp_path, unknown_runtime_template), 422),
        (_FakeApi(tmp_path, unsupported_templates), 422),
    ):
        app = _workbench_app(tmp_path, api=api, runtime=Dnd2024Runtime())
        async with TestClient(TestServer(app)) as client:
            response = await client.post(
                _path("plan"), json={"mode": "creation", "draft": draft},
            )
            body = await response.json()
        assert response.status == status
        assert body["ok"] is False
        assert body["error_code"] == "ruleset_workbench_unavailable"
        assert body["error"].strip()

    draft_body = {"mode": "creation", "draft": draft}
    for kwargs in ({"with_api": False}, {"with_subsystems": False}):
        app = _workbench_app(tmp_path, **kwargs)
        async with TestClient(TestServer(app)) as client:
            response = await client.post(_path("plan"), json=draft_body)
            body = await response.json()
        assert response.status == 422
        assert body["error_code"] == "ruleset_workbench_unavailable"
        assert set(body) == {"ok", "contract_version", "error_code", "error"}


@pytest.mark.asyncio
@pytest.mark.parametrize("action", WORKBENCH_ACTIONS)
async def test_b6_get_is_method_not_allowed(action: str, tmp_path: Path) -> None:
    async with TestClient(TestServer(_workbench_app(tmp_path))) as client:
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


def test_b7_character_workbench_capability_flag() -> None:
    capabilities = RulesetCapabilities()
    assert capabilities.character_workbench is False
    serialized = capabilities.to_dict()
    assert serialized["character_workbench"] is False
    assert Dnd2024Runtime.capabilities.character_workbench is True


def test_b8_route_status_table_matches_authoring_error_codes() -> None:
    assert _STATUS_BY_CODE == WORKBENCH_HTTP_STATUS
    assert set(_STATUS_BY_CODE) == set(WORKBENCH_HTTP_ERROR_CODES)


def test_b9_workbench_messages_are_localized() -> None:
    assert WORKBENCH_CONTRACT_VERSION == CONTRACT_VERSION
    keys = set(WORKBENCH_HTTP_ERROR_CODES)
    for key in keys:
        english = t(f"webui.routes.ruleset_workbench.{key}", "en")
        chinese = t(f"webui.routes.ruleset_workbench.{key}", "zh-CN")
        assert english.strip() and chinese.strip()
        assert english != chinese
        assert any("\u4e00" <= char <= "\u9fff" for char in chinese)
    for section in (
        "identity", "abilities", "skills", "proficiencies", "features",
        "spells", "equipment", "persona",
    ):
        english = t(
            f"rulesets.dnd2024.character.authoring.section.{section}", "en",
        )
        chinese = t(
            f"rulesets.dnd2024.character.authoring.section.{section}", "zh-CN",
        )
        assert english.strip() and chinese.strip()
        assert english != chinese
        assert any("\u4e00" <= char <= "\u9fff" for char in chinese)


def _rules_app(
    tmp_path: Path,
    *,
    templates: dict[str, dict] | None = None,
    runtime: Dnd2024Runtime | None = None,
) -> tuple[web.Application, _FakeApi]:
    app = web.Application()
    api = _FakeApi(tmp_path, templates)
    app["api"] = api
    app["subsystems"] = SimpleNamespace(
        ruleset_registry=_registry(runtime),
    )
    register_rules(app)
    return app, api


@pytest.mark.asyncio
async def test_b10_roll_route_ability_roll_and_plan_id(tmp_path: Path) -> None:
    runtime = Dnd2024Runtime()
    app, _api = _rules_app(tmp_path, runtime=runtime)
    plan_id = "a" * 64
    async with TestClient(TestServer(app)) as client:
        empty_response = await client.post(ROLL_PATH)
        empty_body = await empty_response.json()
        plan_response = await client.post(ROLL_PATH, json={"plan_id": plan_id})
        plan_body = await plan_response.json()
        invalid_response = await client.post(
            ROLL_PATH, json={"plan_id": "not-a-plan"},
        )
        invalid_body = await invalid_response.json()
    assert empty_response.status == 200
    assert empty_body["ok"] is True
    assert empty_body["rule_id"] == RULE_ID
    assert empty_body["formula"] == "4d6kh3"
    assert len(empty_body["rolls"]) == 6
    values = empty_body["values"]
    assert len(values) == 6
    totals = [group["total"] for group in empty_body["rolls"]]
    assert sorted(totals, reverse=True) == values
    assert empty_body["total_sum"] == sum(values)
    ability_roll = empty_body["ability_roll"]
    assert ability_roll["rolls"] == empty_body["rolls"]
    assert ability_roll["values"] == values
    assert ability_roll["formula"] == empty_body["formula"]
    assert plan_response.status == 200
    assert plan_body["plan_id"] == plan_id
    assert plan_body["ability_roll"]["rolls"] == plan_body["rolls"]
    assert invalid_response.status == 400
    assert set(invalid_body) == {"ok", "code", "error_code", "error"}
    assert invalid_body["ok"] is False
    assert invalid_body["code"] == "invalid_request"
    assert invalid_body["error_code"] == "invalid_request"
    assert invalid_body["error"].strip()


@pytest.mark.asyncio
async def test_b10_roll_route_unknown_rule_and_undeclared_capability(
    tmp_path: Path,
) -> None:
    app, _api = _rules_app(tmp_path)
    async with TestClient(TestServer(app)) as client:
        missing_response = await client.post(
            f"/api/rules/unknown_rule/builder/roll-abilities",
        )
        missing_body = await missing_response.json()

        unsupported_templates = {
            RULE_ID: {"rule_id": RULE_ID, "runtime": {"id": "test:no-workbench"}},
        }
        unsupported_app, _ = _rules_app(tmp_path, templates=unsupported_templates)
    assert missing_response.status == 404
    assert set(missing_body) == {"ok", "code", "error_code", "error"}
    assert missing_body["ok"] is False
    assert missing_body["code"] == "RULE_NOT_FOUND"
    assert missing_body["error_code"] == "RULE_NOT_FOUND"
    localized = t(
        "webui.routes.rules.roll_rule_not_found", "zh-CN",
        rule_id="unknown_rule",
    )
    assert missing_body["error"] == localized
    assert any("\u4e00" <= char <= "\u9fff" for char in localized)
    async with TestClient(TestServer(unsupported_app)) as client:
        unsupported_response = await client.post(ROLL_PATH)
        unsupported_body = await unsupported_response.json()
    assert unsupported_response.status == 422
    assert set(unsupported_body) == {"ok", "code", "error_code", "error"}
    assert unsupported_body["ok"] is False
    assert unsupported_body["code"] == "ability_roll_unsupported"
    assert unsupported_body["error_code"] == "ability_roll_unsupported"
    assert unsupported_body["error"].strip()


@pytest.mark.asyncio
async def test_b11_roll_route_ignores_rule_detail_and_rejects_legacy(
    tmp_path: Path,
) -> None:
    legacy_templates = {
        RULE_ID: {"rule_id": RULE_ID, "runtime": {"id": "core:legacy"}},
    }
    app, api = _rules_app(tmp_path, runtime=Dnd2024Runtime())
    assert not hasattr(api, "rule_detail")
    async with TestClient(TestServer(app)) as client:
        ok_response = await client.post(ROLL_PATH)
        ok_body = await ok_response.json()
    assert ok_response.status == 200
    assert ok_body["ok"] is True

    legacy_app, _legacy_api = _rules_app(tmp_path, templates=legacy_templates)
    async with TestClient(TestServer(legacy_app)) as client:
        legacy_response = await client.post(ROLL_PATH)
        legacy_body = await legacy_response.json()
    assert legacy_response.status == 422
    assert legacy_body["ok"] is False
    assert legacy_body["code"] == "ability_roll_unsupported"
    assert legacy_body["error_code"] == "ability_roll_unsupported"
    assert legacy_body["error"].strip()
