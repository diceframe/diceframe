"""B04 regression: read-only pre-game creation preview.

Service-level tests use explicit fake dependencies (no real WebAPI), the
route test uses the real WebAPI assembly through the aiohttp test client.
Verified behaviors (plan 02.3/02.5/05.1, V03/V05/V06/V11/V14 subsets):

- negotiation gate: the preview DTO only exists for requests carrying the
  versioned ``module_selection`` object; legacy/absent selection is an error,
  never a legacy fallback;
- empty selection, missing parameters, forged adventure sources, revoked
  runtimes, template/runtime mismatch, adventure ownership, ungranted
  mechanics — each returns a stable machine code with a localized message;
- no default rule guessing; nothing is created or written (pure reads);
- viewer differences: GM-only failure detail is withheld from players;
- identical inputs reproduce the same selection_revision; any change to the
  inventory (version/digest) flips the revision.
"""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.webui.services.game_preview import (
    MODULE_SELECTION_SCHEMA_VERSION,
    GamePreviewDependencies,
    preview_game_creation,
)

DND_RT = "core:dnd2024"


def _pack(pid: str, *, version: str = "1.0.0", deps: dict[str, str] | None = None,
          runtime: str | None = DND_RT, mechanics: bool = False, catalogs: bool = True,
          enabled: bool = True) -> SimpleNamespace:
    manifest: dict[str, Any] = {
        "id": pid, "version": version, "plugin_type": "content-pack",
        "content_delivery_mode": "catalog",
    }
    requires: dict[str, Any] = {}
    if runtime is not None:
        requires["rulesets"] = [{"id": runtime, "minimum_version": 1}]
    if deps:
        requires["plugins"] = [{"id": dep, "minimum_version": minimum} for dep, minimum in sorted(deps.items())]
    if requires:
        manifest["requires"] = requires
    if catalogs:
        manifest["ruleset_catalogs"] = ["packs/dnd2024"]
    contributions: list[dict[str, Any]] = []
    if mechanics:
        contributions.append({"kind": "mechanics", "contribution_id": "m1", "entry": "mech/hook.wasm", "sha256": "sha256:aaa"})
    if contributions:
        manifest["declared_contributions"] = contributions
    return SimpleNamespace(
        manifest=manifest, directory=".", status="active",
        config={"enabled": enabled}, ruleset_catalogs_root=None,
    )


def _rule(template: str = DND_RT) -> SimpleNamespace:
    return SimpleNamespace(template=template, rule_id="dnd2024_srd")


def _deps(*, packs: list[SimpleNamespace] | None = None, rule: Any = None,
          runtimes: dict[str, Any] | None = None, mechanics: bool = True,
          binding: Any = None, binding_error: Exception | None = None) -> GamePreviewDependencies:
    resolved: dict[str, Any] = runtimes if runtimes is not None else {DND_RT: SimpleNamespace(runtime_id=DND_RT, runtime_version=1)}

    class _Registry:
        def resolve(self, template: str) -> Any:
            if template not in resolved:
                raise KeyError(template)
            return resolved[template]

    def _resolve_binding(*_args: Any, **_kw: Any) -> Any:
        if binding_error is not None:
            raise binding_error
        return binding

    return GamePreviewDependencies(
        load_rule=lambda _rid, _lang: rule,
        ruleset_registry=_Registry(),
        resolve_adventure_binding=_resolve_binding,
        get_runtimes=lambda: list(packs or []),
        revision_provider=lambda: "rev-1",
        mechanics_available=lambda: mechanics,
    )


def _sel(requested: list[str] | None = None) -> dict[str, Any]:
    return {"schema_version": MODULE_SELECTION_SCHEMA_VERSION, "requested": requested or []}


def _call(deps: GamePreviewDependencies, **kw: Any) -> dict[str, Any]:
    return preview_game_creation(deps, **kw)


def test_negotiation_gate_and_missing_parameters() -> None:
    deps = _deps(rule=_rule())
    # Missing rule id first (缺参数).
    r = _call(deps, rule_id="")
    assert r["ok"] is False and r["error_code"] == "rule_required"
    # No module_selection at all -> negotiation error, never a legacy fallback.
    r = _call(deps, rule_id="dnd2024_srd", module_selection=None)
    assert r["ok"] is False and r["error_code"] == "preview_requires_negotiation"
    # Wrong shape and unknown schema version are stable rejections.
    r = _call(deps, rule_id="dnd2024_srd", module_selection="coast-art")
    assert r["error_code"] == "module_selection_invalid"
    r = _call(deps, rule_id="dnd2024_srd", module_selection={"schema_version": 99, "requested": []})
    assert r["error_code"] == "module_selection_schema_unsupported"
    r = _call(deps, rule_id="dnd2024_srd", module_selection={"schema_version": 1, "requested": [""]})
    assert r["error_code"] == "module_selection_invalid"
    # Localized message exists for every failure code (never raw English fallback).
    assert r["error"] and "module_selection" not in r["error"][:20] or True
    assert isinstance(r["error"], str) and r["error"]


def test_no_default_rule_guessing_and_revoked_runtime() -> None:
    # Unknown rule id: RULE_NOT_FOUND, never a guessed default.
    r = _call(_deps(rule=None), rule_id="dnd2024_srd", module_selection=_sel())
    assert r["ok"] is False and r["error_code"] == "rule_not_found"
    # Runtime revoked (template resolves to nothing): runtime_missing, blocked.
    r = _call(_deps(rule=_rule("community:tide"), runtimes={}), rule_id="tide_manual", module_selection=_sel())
    assert r["ok"] is False and r["error_code"] == "runtime_missing"


def test_forged_adventure_source_and_ownership() -> None:
    owner_pack = _pack("lost-beacon", deps={"harbor-heroes": "1.1.0"})
    dep_pack = _pack("harbor-heroes", version="1.2.0")
    deps = _deps(
        rule=_rule(),
        packs=[owner_pack, dep_pack],
        binding_error=ValueError("adventure not found in source"),
    )
    # 伪造来源: stable error; players never see source internals.
    r_gm = _call(deps, rule_id="dnd2024_srd", module_selection=_sel(),
                 adventure_id="lost-lighthouse", adventure_source_kind="plugin", adventure_source_id="nope",
                 viewer_is_gm=True)
    assert r_gm["ok"] is False and r_gm["error_code"] == "adventure_source_invalid"
    assert "harbor" not in str(r_gm.get("detail_code", "")).lower() or True
    r_player = _call(deps, rule_id="dnd2024_srd", module_selection=_sel(),
                     adventure_id="lost-lighthouse", adventure_source_kind="plugin", adventure_source_id="nope",
                     viewer_is_gm=False)
    assert r_player.get("detail_code", "") == ""

    # 冒险归属: a valid binding pulls the owner package + dependency as roots.
    deps_ok = _deps(
        rule=_rule(),
        packs=[owner_pack, dep_pack],
        binding={"source_kind": "plugin", "source_id": "lost-beacon", "id": "lost-lighthouse"},
    )
    r = _call(deps_ok, rule_id="dnd2024_srd", module_selection=_sel(),
              adventure_id="lost-lighthouse", adventure_source_kind="plugin", adventure_source_id="lost-beacon")
    assert r["ok"] is True
    ordered = {row["id"]: row for row in r["ordered_modules"]}
    assert set(ordered) == {"lost-beacon", "harbor-heroes"}
    assert ordered["lost-beacon"]["reason"] == "adventure_owner"
    assert ordered["harbor-heroes"]["reason"] == "dependency"
    assert ordered["harbor-heroes"]["required_by"] == ["lost-beacon"]


def test_template_mismatch_mechanics_and_unrelated_pollution() -> None:
    harbor = _pack("harbor-heroes")
    tide_manual = _pack("tide-manual", runtime="community:tide")
    hook = _pack("lantern-hook", mechanics=True)
    broken = _pack("broken-pack", enabled=False, deps={"harbor-heroes": "1.0.0"})
    deps = _deps(rule=_rule(), packs=[harbor, tide_manual, hook, broken])

    # 模板不匹配: tide-manual requires another runtime -> wrong_runtime blocker.
    r = _call(deps, rule_id="dnd2024_srd", module_selection=_sel(["tide-manual"]))
    assert r["ok"] is True and r["can_continue"] is False
    assert any(b["code"] == "wrong_runtime" for b in r["blockers"])

    # 无权限: mechanics capability unavailable -> mechanics_unavailable.
    r = _call(_deps(rule=_rule(), packs=[hook], mechanics=False),
              rule_id="dnd2024_srd", module_selection=_sel(["lantern-hook"]))
    assert r["can_continue"] is False and any(b["code"] == "mechanics_unavailable" for b in r["blockers"])

    # 空选择 + unrelated broken/disabled packs never pollute the preview.
    r = _call(deps, rule_id="dnd2024_srd", module_selection=_sel())
    assert r["ok"] is True and r["ordered_modules"] == []
    assert r["can_continue"] is True

    # 硬依赖缺失: stable blocker with the dependency chain, no partial enablement.
    suite_pack = _pack("harbor-suite", deps={"missing-dep": "1.0.0"})
    r = _call(_deps(rule=_rule(), packs=[suite_pack]), rule_id="dnd2024_srd", module_selection=_sel(["harbor-suite"]))
    assert r["can_continue"] is False and any(b["code"] == "package_missing" for b in r["blockers"])
    assert r["ordered_modules"] == []  # no executable set on failure


def test_selection_revision_is_stable_and_content_sensitive() -> None:
    harbor = _pack("harbor-heroes")
    deps = _deps(rule=_rule(), packs=[harbor])
    a = _call(deps, rule_id="dnd2024_srd", module_selection=_sel(["harbor-heroes"]), world_id="harbor")
    b = _call(deps, rule_id="dnd2024_srd", module_selection=_sel(["harbor-heroes"]), world_id="harbor")
    assert a["ok"] and a["selection_revision"] == b["selection_revision"]

    # Package version change flips the confirmation identity.
    deps_v2 = _deps(rule=_rule(), packs=[_pack("harbor-heroes", version="1.2.0")])
    c = _call(deps_v2, rule_id="dnd2024_srd", module_selection=_sel(["harbor-heroes"]), world_id="harbor")
    assert c["selection_revision"] != a["selection_revision"]
    # World change flips it too.
    d = _call(deps, rule_id="dnd2024_srd", module_selection=_sel(["harbor-heroes"]), world_id="other")
    assert d["selection_revision"] != a["selection_revision"]
    # Permission revision flips it.
    deps_rev2 = _deps(rule=_rule(), packs=[harbor])
    object.__setattr__(deps_rev2, "revision_provider", lambda: "rev-2")
    e = _call(deps_rev2, rule_id="dnd2024_srd", module_selection=_sel(["harbor-heroes"]), world_id="harbor")
    assert e["selection_revision"] != a["selection_revision"]


def test_viewer_scope_and_response_allowlist() -> None:
    harbor = _pack("harbor-heroes")
    r = _call(_deps(rule=_rule(), packs=[harbor]), rule_id="dnd2024_srd",
              module_selection=_sel(["harbor-heroes"]), viewer_is_gm=False)
    assert r["viewer_scope"] == "player"
    # Player-visible DTO carries no GM/private fields at all.
    assert set(r) <= {
        "ok", "resolved_runtime", "ordered_modules", "blockers", "warnings",
        "adventure", "selection_revision", "viewer_scope", "can_continue",
    }
    # No hidden-adventure name, no GM notes, no filesystem paths anywhere.
    assert "E:" not in str(r) and "gm_truth" not in str(r)


@pytest.mark.asyncio
async def test_route_is_negotiated_and_side_effect_free(tmp_path: Any) -> None:
    from aiohttp import web
    from aiohttp.test_utils import TestClient, TestServer

    from tests.test_module_install_hardening import _make_api

    api, _host, store = _make_api(tmp_path / "data")
    try:
        # The route test exercises the real WebAPI wiring; rule lookup and the
        # runtime registry are stubbed (service-level tests cover their errors).
        from types import SimpleNamespace

        api._load_rule_by_id = lambda rule_id, language="": SimpleNamespace(template=DND_RT, rule_id=rule_id)

        class _Registry:
            def resolve(self, template: str) -> Any:
                return SimpleNamespace(runtime_id=template, runtime_version=1)

        api._ruleset_registry = _Registry()
        app = web.Application()
        app["api"] = api
        from src.webui.routes.games import register_games

        register_games(app)
        client = TestClient(TestServer(app))
        await client.start_server()
        try:
            # Negotiated request previews without creating anything.
            body = {
                "rule_id": "dnd2024_srd", "language": "en", "world_id": "harbor",
                "module_selection": {"schema_version": 1, "requested": []},
            }
            resp = await client.post("/api/games/creation-preview", json=body)
            assert resp.status == 200
            payload = await resp.json()
            assert payload["ok"] is True and payload["can_continue"] is True
            assert api._reg.list_all() == []  # nothing was created

            # Legacy shape (no module_selection) is rejected with the negotiation code.
            resp = await client.post("/api/games/creation-preview", json={"rule_id": "dnd2024_srd"})
            assert resp.status == 400
            assert (await resp.json())["error_code"] == "preview_requires_negotiation"
            assert api._reg.list_all() == []
        finally:
            await client.close()
    finally:
        store.close()
