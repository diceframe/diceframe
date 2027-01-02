"""R4-1 workbench tests: descriptor, blank authored creation and batch reference API."""

from __future__ import annotations

import asyncio
import copy
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from src.content_modules.import_profiles import resolve_plan_adapter
from src.content_modules.import_workspace_patch import plan_content_digest
from src.content_modules.source_authoring import source_authoring_descriptor
from src.content_modules.source_ref_batch import BatchRefError, build_batch_ops, preview_source_ref_batch
from src.webui.routes.auth import ACCESS_PASSWORD_CONFIGURED_KEY
from src.webui.routes.importer import register_importer
from src.webui.routes.workbench import register_workbench
from src.webui.services.adventure_workbench import AdventureWorkbenchManager, WorkbenchError

_CONFIRM = {"X-TRPG-Confirm": "true"}


class _FakeApi:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir


def _app(api: _FakeApi, *, owner: bool = True, manager: AdventureWorkbenchManager | None = None) -> web.Application:
    @web.middleware
    async def auth(request, handler):
        request[ACCESS_PASSWORD_CONFIGURED_KEY] = True
        request["owner_authenticated"] = owner
        return await handler(request)

    app = web.Application(middlewares=[auth])
    app["api"] = api
    register_importer(app, data_dir=api.data_dir)
    register_workbench(app, data_dir=api.data_dir, workbench=manager)
    return app


async def _client(api: _FakeApi, *, owner: bool = True, manager: AdventureWorkbenchManager | None = None):
    client = TestClient(TestServer(_app(api, owner=owner, manager=manager)))
    await client.start_server()
    return client


def _rich_plan() -> dict[str, Any]:
    _, adapter = resolve_plan_adapter({"plan_version": 2, "runtime": "core:dnd2024", "profile": "tactical"})
    plan = adapter.blank_authored_template(
        "tactical", 2, payload={"plugin_id": "batch-fixture", "name": "Batch Fixture"},
    )
    lib = plan["source_library"]
    lib["sections"].append({"section_id": "records", "title": "Records", "order": 2})
    lib["blocks"].extend([
        {
            "block_id": "commission_terms", "name": "Commission Terms",
            "section_ref": "source_section:records", "order": 1,
            "text": "Restore the light before the storm.",
            "provenance": {"kind": "authored", "revision": 1},
            "see_also_refs": ["source_block:opening_text"],
        },
        {
            "block_id": "keeper_truth", "name": "Keeper Truth",
            "section_ref": "source_section:records", "order": 2,
            "text": "The keeper sold the delivered lamp oil.",
            "provenance": {"kind": "authored", "revision": 1},
        },
        {
            "block_id": "keeper_speak", "name": "Keeper Lines",
            "section_ref": "source_section:records", "order": 3,
            "text": "The lamp burns well enough.",
            "provenance": {"kind": "authored", "revision": 1},
        },
    ])
    adv = plan["adventure"]
    ending = adv["nodes"][1]
    nodes = []
    for index in range(10):
        nodes.append({
            "id": f"n{index:02d}", "type": "scene", "chapter_id": "ch1",
            "visibility": "public", "optional": False,
            "name": f"Node {index}", "description": f"Scene {index}.",
            "transitions": [{"to": "ending"}],
        })
    nodes.append({
        "id": "branch_new", "type": "scene", "chapter_id": "ch1",
        "visibility": "public", "optional": False,
        "name": "New Branch", "description": "A new side branch.",
        "transitions": [{"to": "ending"}],
    })
    nodes.append(ending)
    adv["nodes"] = [adv["nodes"][0], *nodes]
    adv["objectives"] = [{
        "id": "o_shared", "name": "Shared commission",
        "node_ids": [f"n{index:02d}" for index in range(10)],
    }]
    adv["milestones"] = [{
        "id": "m_start", "name": "Begin", "visibility": "public", "node_ids": ["ending"],
    }]
    adv["npc_entities"] = [{
        "npc_id": "keeper", "name": "Keeper", "description": "The lighthouse keeper.",
        "source_refs": [
            {"ref": "source_block:keeper_truth", "role": "gm_guidance"},
            {"ref": "source_block:keeper_speak", "role": "reference", "usage_hint": "When questioned"},
        ],
    }]
    return plan


async def _create_draft(client: TestClient, plan: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(
        "/api/importer/workbench/drafts",
        json={"source": "plan", "plan": plan},
        headers=_CONFIRM,
    )
    assert response.status == 201, await response.text()
    return (await response.json())["draft"]


async def _wait_review(client: TestClient, draft_id: str, timeout: float = 40) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = await client.get(f"/api/importer/workbench/drafts/{draft_id}")
        assert response.status == 200
        draft = (await response.json())["draft"]
        if draft["status"] != "reviewing":
            return draft
        await asyncio.sleep(0.05)
    raise AssertionError("review did not finish")


def _batch_body(
    draft: dict[str, Any], *, target_node_ids: list[str], operation: str = "upsert",
    entry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "base_digest": draft["base_digest"],
        "target_node_ids": target_node_ids,
        "operation": operation,
        "entry": entry or {"ref": "source_block:commission_terms", "role": "reference", "usage_hint": "Read terms"},
    }


def _plan_check_cli(plan_path: Path, root: Path) -> dict[str, Any]:
    env = dict(__import__("os").environ)
    env["PYTHONPATH"] = str(root)
    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "df_import.py"), "plan-check", str(plan_path)],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout)


def test_descriptor_declares_three_provenances_refs_and_actor_view() -> None:
    descriptor = source_authoring_descriptor()
    assert descriptor["provenance"]["kinds"] == ["authored", "extracted", "adapted"]
    assert descriptor["provenance"]["authored_requires_evidence"] is False
    assert descriptor["provenance"]["extracted_requires_evidence"] is True
    assert descriptor["actor_view"]["keys"] == ["knowledge_refs", "dialogue_refs"]
    assert descriptor["actor_view"]["allowed_on"] == ["npc_entities"]
    assert descriptor["references"]["roles"] == ["narration", "gm_guidance", "resolution", "reference"]
    assert descriptor["batch"]["identity"] == ["ref", "role"]
    assert descriptor["batch"]["default_chapter_spread"] is False
    assert descriptor["shared_references"] == {"status": "pending-r1-6", "resolution": "adventure-local-only"}
    assert "core:dnd2024" not in json.dumps(descriptor)
    assert "dnd2024" not in json.dumps(descriptor)


@pytest.mark.asyncio
async def test_descriptor_served_by_profile_schema_route(tmp_path: Path) -> None:
    api = _FakeApi(tmp_path)
    async with await _client(api) as client:
        response = await client.get(
            "/api/importer/profiles/template",
            params={"runtime": "core:dnd2024", "profile": "tactical", "version": "2"},
        )
        assert response.status == 200, await response.text()
        payload = await response.json()
        assert payload["descriptor"]["source_authoring"] == source_authoring_descriptor()


@pytest.mark.asyncio
async def test_blank_authored_draft_cli_plan_check_and_review(tmp_path: Path) -> None:
    api = _FakeApi(tmp_path)
    root = Path(__file__).resolve().parent.parent
    async with await _client(api) as client:
        response = await client.post(
            "/api/importer/workbench/drafts",
            json={
                "source": "blank_authored", "runtime": "core:dnd2024",
                "profile": "tactical", "version": 2,
                "plugin_id": "blank-authored", "name": "Blank Authored",
                "text": "The original opening text.",
            },
            headers=_CONFIRM,
        )
        assert response.status == 201, await response.text()
        draft = (await response.json())["draft"]
        assert draft["status"] == "draft"
        assert not [i for i in draft["issues"] if i["severity"] == "blocker"]
        plan = draft["plan"]
        assert "source" not in plan and "book" not in plan["world"]
        block = plan["source_library"]["blocks"][0]
        assert block["provenance"] == {"kind": "authored", "revision": 1}
        assert "evidence" not in block
        draft_dir = tmp_path / "adventure_workbench" / draft["draft_id"]
        assert _plan_check_cli(draft_dir / "plan.json", root)["ok"] is True
        assert list(draft_dir.rglob("*.db")) == []

        review_resp = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/review",
            json={"base_digest": draft["base_digest"], "run_smoke": False},
            headers=_CONFIRM,
        )
        assert review_resp.status == 202
        ready = await _wait_review(client, draft["draft_id"])
        assert ready["status"] == "ready", ready["review"]
        assert ready["review_plan_digest"] == ready["base_digest"]
        assert "The original opening text." not in json.dumps(ready["report"], ensure_ascii=False)
        package = await client.get(f"/api/importer/workbench/drafts/{draft['draft_id']}/package")
        assert package.status == 200


@pytest.mark.asyncio
async def test_extracted_evidence_missing_blocks_and_order_matters(tmp_path: Path) -> None:
    api = _FakeApi(tmp_path)
    async with await _client(api) as client:
        draft = await _create_draft(client, _rich_plan())
        block_index = 0
        base = draft["base_digest"]
        sha = "a" * 64
        missing = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={"base_digest": base, "ops": [
                {"op": "set", "path": ["source"], "value": {
                    "files": [{"path": "source.pdf", "sha256": sha}],
                    "sections": [{"section_id": "records", "pages": [1, 3]}],
                }},
                {"op": "set", "path": ["source_library", "blocks", block_index, "provenance"],
                 "value": {"kind": "extracted"}},
                {"op": "set", "path": ["source_library", "blocks", block_index, "evidence"], "value": []},
            ]},
            headers=_CONFIRM,
        )
        assert missing.status == 200
        assert any(i["severity"] == "blocker" for i in (await missing.json())["draft"]["issues"])
        digest = (await missing.json())["draft"]["base_digest"]

        unordered = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={"base_digest": digest, "ops": [
                {"op": "set", "path": ["source_library", "blocks", block_index, "evidence"], "value": [
                    {"source_sha256": sha, "page": 3, "block_id": "b2", "char_start": 10, "char_end": 40, "quote_sha256": sha},
                    {"source_sha256": sha, "page": 2, "block_id": "b1", "char_start": 0, "char_end": 20, "quote_sha256": sha},
                ]},
            ]},
            headers=_CONFIRM,
        )
        assert unordered.status == 200
        codes = {i["code"] for i in (await unordered.json())["draft"]["issues"] if i["severity"] == "blocker"}
        assert "plan_field_invalid" in codes
        ordered = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={"base_digest": (await unordered.json())["draft"]["base_digest"], "ops": [
                {"op": "set", "path": ["source_library", "blocks", block_index, "evidence"], "value": [
                    {"source_sha256": sha, "page": 2, "block_id": "b1", "char_start": 0, "char_end": 20, "quote_sha256": sha},
                    {"source_sha256": sha, "page": 3, "block_id": "b2", "char_start": 10, "char_end": 40, "quote_sha256": sha},
                ]},
            ]},
            headers=_CONFIRM,
        )
        assert ordered.status == 200
        assert not [i for i in (await ordered.json())["draft"]["issues"] if i["severity"] == "blocker"]


@pytest.mark.asyncio
async def test_actor_view_whitelist_maintained_independently_and_single_text_copy(tmp_path: Path) -> None:
    api = _FakeApi(tmp_path)
    async with await _client(api) as client:
        draft = await _create_draft(client, _rich_plan())
        body = {
            "base_digest": draft["base_digest"],
            "npc_id": "keeper",
            "knowledge_refs": ["source_block:keeper_truth"],
            "dialogue_refs": ["source_block:keeper_speak"],
        }
        response = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/actor-view",
            json=body, headers=_CONFIRM,
        )
        assert response.status == 200, await response.text()
        updated = (await response.json())["draft"]
        npc = updated["plan"]["adventure"]["npc_entities"][0]
        assert npc["actor_view"] == {
            "knowledge_refs": ["source_block:keeper_truth"],
            "dialogue_refs": ["source_block:keeper_speak"],
        }
        assert updated["review_plan_digest"] == ""
        assert updated["package"] is None
        # The same block can serve both whitelists with exactly one stored text.
        same_block = {
            "base_digest": updated["base_digest"], "npc_id": "keeper",
            "knowledge_refs": ["source_block:keeper_speak"],
            "dialogue_refs": ["source_block:keeper_speak"],
        }
        ok = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/actor-view",
            json=same_block, headers=_CONFIRM,
        )
        assert ok.status == 200
        blocks = [b for b in (await ok.json())["draft"]["plan"]["source_library"]["blocks"]
                  if b["block_id"] == "keeper_speak"]
        assert len(blocks) == 1
        digest = (await ok.json())["draft"]["base_digest"]

        for bad in (
            {"knowledge_refs": ["source_block:missing"], "dialogue_refs": []},
            {"knowledge_refs": ["source_block:opening_text"], "dialogue_refs": []},
            {"knowledge_refs": [], "dialogue_refs": [], "is_lie": True},
        ):
            bad_body = {**body, "base_digest": digest, **bad}
            rejected = await client.post(
                f"/api/importer/workbench/drafts/{draft['draft_id']}/actor-view",
                json=bad_body, headers=_CONFIRM,
            )
            assert rejected.status == 400, (bad, await rejected.text())


@pytest.mark.asyncio
async def test_batch_ten_choose_nine_exclusion_role_identity_and_preview_equals_apply(tmp_path: Path) -> None:
    api = _FakeApi(tmp_path)
    async with await _client(api) as client:
        draft = await _create_draft(client, _rich_plan())
        ids = [f"n{index:02d}" for index in range(10)]
        selected = ids[:9]
        body = _batch_body(draft, target_node_ids=selected)
        prev_resp = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/preview",
            json=body,
        )
        assert prev_resp.status == 200, await prev_resp.text()
        preview = (await prev_resp.json())["preview"]
        assert preview["ok"] and preview["has_changes"] and preview["changed_node_count"] == 9
        assert preview["reference"]["section_path"] == "Records"
        assert {item["node_id"] for item in preview["diff"]} == set(selected)
        excluded = {item["node_id"]: item for item in preview["excluded_targets"]}
        assert "n09" in excluded and excluded["n09"]["has_entry"] is False
        assert "branch_new" not in excluded  # not in the shared objective
        assert preview["affected_chapters"] == ["ch1"]

        apply_resp = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/apply",
            json=body, headers=_CONFIRM,
        )
        assert apply_resp.status == 200, await apply_resp.text()
        applied = (await apply_resp.json())["draft"]
        assert applied["batch"]["candidate_digest"] == preview["candidate_digest"]
        assert applied["batch"]["diff"] == preview["diff"]
        nodes = {row["id"]: row for row in applied["plan"]["adventure"]["nodes"]}
        for node_id in selected:
            assert {"ref": "source_block:commission_terms", "role": "reference", "usage_hint": "Read terms"} in nodes[node_id]["source_refs"]
        assert nodes["n09"].get("source_refs", []) == []
        assert nodes["branch_new"].get("source_refs", []) == []

        # Same ref with another role must survive removal of the reference role.
        patch = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={"base_digest": applied["base_digest"], "ops": [
                {"op": "set", "path": ["adventure", "nodes", 1, "source_refs"],
                 "value": [{"ref": "source_block:commission_terms", "role": "reference", "usage_hint": "Read terms"},
                           {"ref": "source_block:commission_terms", "role": "gm_guidance"}]},
            ]},
            headers=_CONFIRM,
        )
        assert patch.status == 200
        patched = (await patch.json())["draft"]
        remove_body = _batch_body(
            patched, target_node_ids=selected, operation="remove",
            entry={"ref": "source_block:commission_terms", "role": "reference"},
        )
        remove_apply = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/apply",
            json=remove_body, headers=_CONFIRM,
        )
        assert remove_apply.status == 200, await remove_apply.text()
        after_nodes = {row["id"]: row for row in (await remove_apply.json())["draft"]["plan"]["adventure"]["nodes"]}
        assert after_nodes["n00"]["source_refs"] == [{"ref": "source_block:commission_terms", "role": "gm_guidance"}]
        assert after_nodes["n01"].get("source_refs", []) == []
        # Repeating the removal is idempotent with no changes.
        repeat_resp = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/preview",
            json=_batch_body(
                (await remove_apply.json())["draft"], target_node_ids=selected,
                operation="remove", entry={"ref": "source_block:commission_terms", "role": "reference"},
            ),
        )
        assert repeat_resp.status == 200
        repeat = (await repeat_resp.json())["preview"]
        assert repeat["ok"] and repeat["has_changes"] is False and repeat["changed_node_count"] == 0


@pytest.mark.asyncio
async def test_batch_stale_digest_409_and_relocate_by_current_node_id(tmp_path: Path) -> None:
    api = _FakeApi(tmp_path)
    async with await _client(api) as client:
        draft = await _create_draft(client, _rich_plan())
        body = _batch_body(draft, target_node_ids=["n00", "n01"])
        preview_resp = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/preview",
            json=body,
        )
        stale_preview = (await preview_resp.json())["preview"]
        assert stale_preview["ok"]
        # Insert a node before n00 -> array indices shift, digest changes.
        patched = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/patch",
            json={"base_digest": draft["base_digest"], "ops": [
                {"op": "append", "path": ["adventure", "nodes"], "value": {
                    "id": "front", "type": "scene", "chapter_id": "ch1",
                    "visibility": "public", "optional": False,
                    "name": "Front", "description": "Front.",
                    "transitions": [{"to": "ending"}],
                }},
            ]},
            headers=_CONFIRM,
        )
        assert patched.status == 200
        current = (await patched.json())["draft"]
        stale = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/apply",
            json=body, headers=_CONFIRM,
        )
        assert stale.status == 409
        assert (await stale.json())["error_code"] == "base_digest_mismatch"
        dirty_preview = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/preview",
            json=body,
        )
        assert (await dirty_preview.json())["preview"]["ok"] is False
        assert any(i["code"] == "batch_base_digest_mismatch" for i in (await dirty_preview.json())["preview"]["issues"])
        fresh = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/apply",
            json=_batch_body(current, target_node_ids=["n00", "n01"]), headers=_CONFIRM,
        )
        assert fresh.status == 200, await fresh.text()
        nodes = {row["id"]: row for row in (await fresh.json())["draft"]["plan"]["adventure"]["nodes"]}
        assert len(nodes["n00"]["source_refs"]) == 1
        assert len(nodes["n01"]["source_refs"]) == 1
        assert nodes["front"].get("source_refs", []) == []


@pytest.mark.asyncio
async def test_batch_limits_sensitive_roles_and_no_partial_write(tmp_path: Path) -> None:
    api = _FakeApi(tmp_path)
    manager = AdventureWorkbenchManager(tmp_path)
    plan = _rich_plan()
    # 101 changed nodes in one batch -> must be rejected before any write.
    for index in range(100, 201):
        plan["adventure"]["nodes"].append({
            "id": f"extra_{index}", "type": "scene", "chapter_id": "ch1",
            "visibility": "public", "optional": False,
            "name": f"Extra {index}", "description": "Extra.",
            "transitions": [{"to": "ending"}],
        })
    draft = manager.create_from_plan(plan)
    plan_path = tmp_path / "adventure_workbench" / draft["draft_id"] / "plan.json"
    before_bytes = plan_path.read_bytes()
    targets = [f"extra_{index}" for index in range(100, 201)]
    big = _batch_body(draft, target_node_ids=targets)
    preview = manager.preview_source_ref_batch(draft["draft_id"], big)
    assert any(i["code"] == "batch_too_large" for i in preview["issues"])
    with pytest.raises(WorkbenchError) as exc:
        manager.apply_source_ref_batch(draft["draft_id"], big)
    assert exc.value.code == "batch_too_large"
    assert plan_path.read_bytes() == before_bytes

    # Per-node 16-ref cap rejects the whole batch.
    plan2 = _rich_plan()
    plan2["adventure"]["nodes"][1]["source_refs"] = [
        {"ref": "source_block:keeper_speak", "role": "reference", "usage_hint": f"Hint {i}"}
        for i in range(16)
    ]
    draft2 = manager.create_from_plan(plan2)
    cap_body = _batch_body(
        draft2, target_node_ids=["n00", "n01"],
        entry={"ref": "source_block:commission_terms", "role": "reference", "usage_hint": "Read"},
    )
    cap_preview = manager.preview_source_ref_batch(draft2["draft_id"], cap_body)
    assert any(i["code"] == "batch_ref_limit_exceeded" for i in cap_preview["issues"])
    with pytest.raises(WorkbenchError) as exc2:
        manager.apply_source_ref_batch(draft2["draft_id"], cap_body)
    assert exc2.value.code == "batch_ref_limit_exceeded"

    # Sensitive roles never spread to unselected chapter siblings.
    small = manager.create_from_plan(_rich_plan())
    sensitive = _batch_body(
        small, target_node_ids=["n00"],
        entry={"ref": "source_block:keeper_truth", "role": "narration"},
    )
    sens_preview = manager.preview_source_ref_batch(small["draft_id"], sensitive)
    assert sens_preview["ok"] and sens_preview["changed_node_count"] == 1
    assert len(sens_preview["excluded_targets"]) == 9
    applied = manager.apply_source_ref_batch(small["draft_id"], sensitive)
    nodes = {row["id"]: row for row in applied["plan"]["adventure"]["nodes"]}
    assert len(nodes["n00"]["source_refs"]) == 1
    assert all(not nodes[f"n{i:02d}"].get("source_refs") for i in range(1, 10))


@pytest.mark.asyncio
async def test_batch_negative_inputs_owner_confirm_and_public_report(tmp_path: Path) -> None:
    api = _FakeApi(tmp_path)
    async with await _client(api) as client:
        draft = await _create_draft(client, _rich_plan())
        did = draft["draft_id"]
        bad_cases = [
            _batch_body(draft, target_node_ids=["missing_node"]),
            _batch_body(draft, target_node_ids=["n00"], entry={"ref": "source_block:ghost", "role": "reference", "usage_hint": "x"}),
            _batch_body(draft, target_node_ids=["n00"], entry={"ref": "source_block:opening_text", "role": "secret"}),
            _batch_body(draft, target_node_ids=["n00"], entry={"ref": "source_block:opening_text", "role": "reference"}),
            _batch_body(draft, target_node_ids=["n00"], entry={"ref": "source_block:opening_text", "role": "reference", "usage_hint": "x", "bogus": 1}),
        ]
        for body in bad_cases:
            resp = await client.post(f"/api/importer/workbench/drafts/{did}/source-refs/apply", json=body, headers=_CONFIRM)
            assert resp.status == 400, (body, await resp.text())

        # Missing confirm is rejected.
        no_confirm = await client.post(
            f"/api/importer/workbench/drafts/{did}/source-refs/apply",
            json=_batch_body(draft, target_node_ids=["n00"]),
        )
        assert no_confirm.status == 403
        no_confirm_actor = await client.post(
            f"/api/importer/workbench/drafts/{did}/actor-view",
            json={"base_digest": draft["base_digest"], "npc_id": "keeper", "knowledge_refs": [], "dialogue_refs": []},
        )
        assert no_confirm_actor.status == 403
        no_confirm_blank = await client.post(
            "/api/importer/workbench/drafts",
            json={"source": "blank_authored", "runtime": "core:dnd2024"},
        )
        assert no_confirm_blank.status == 403

    owner_client = await _client(api)
    await owner_client.start_server()
    draft = await _create_draft(owner_client, _rich_plan())
    await owner_client.close()
    async with await _client(api, owner=False) as client:
        denied = await client.post(
            f"/api/importer/workbench/drafts/{draft['draft_id']}/source-refs/preview",
            json=_batch_body(draft, target_node_ids=["n00"]),
        )
        assert denied.status in (401, 403)

    # Public report copy strips artifact paths and never carries block text.
    from src.webui.services.adventure_workbench import _public_report_copy
    public = _public_report_copy({
        "artifacts": [{"path": "private/report.json", "kind": "doctor_report"}],
        "summary": "review ok",
    })
    assert public["artifacts"] == [{"kind": "doctor_report"}]
    assert "private/report.json" not in json.dumps(public)
    manager = AdventureWorkbenchManager(tmp_path / "report")
    draft = await asyncio.to_thread(manager.create_from_plan, _rich_plan())
    summary = await asyncio.to_thread(manager.get, draft["draft_id"])
    assert summary["report"] is None


@pytest.mark.asyncio
async def test_draft_restart_recovery_preserves_batch_and_actor_view(tmp_path: Path) -> None:
    manager = AdventureWorkbenchManager(tmp_path)
    draft = manager.create_from_plan(_rich_plan())
    batch = manager.apply_source_ref_batch(
        draft["draft_id"], _batch_body(draft, target_node_ids=["n00", "n01"]),
    )
    view = manager.update_actor_view(draft["draft_id"], {
        "base_digest": batch["base_digest"], "npc_id": "keeper",
        "knowledge_refs": ["source_block:keeper_truth"],
        "dialogue_refs": ["source_block:keeper_speak"],
    })
    recovered = AdventureWorkbenchManager(tmp_path).get(draft["draft_id"])
    assert recovered is not None
    assert recovered["base_digest"] == view["base_digest"]
    assert recovered["plan"]["adventure"]["npc_entities"][0]["actor_view"]["dialogue_refs"] == ["source_block:keeper_speak"]
    assert recovered["plan"]["adventure"]["nodes"][1]["source_refs"][0]["ref"] == "source_block:commission_terms"


def test_pure_batch_helpers_do_not_mutate_input_plan() -> None:
    plan = _rich_plan()
    snapshot = copy.deepcopy(plan)
    digest = plan_content_digest(plan)
    preview = preview_source_ref_batch(
        plan, target_node_ids=["n00"], operation="upsert",
        entry={"ref": "source_block:commission_terms", "role": "narration"},
        base_digest=digest,
    )
    assert preview["ok"] and preview["changed_node_count"] == 1
    ops = build_batch_ops(
        plan, target_node_ids=["n00"], operation="upsert",
        entry={"ref": "source_block:commission_terms", "role": "narration"},
        base_digest=digest,
    )
    assert ops["candidate_digest"] == preview["candidate_digest"]
    assert ops["ops"][0]["path"] == ["adventure", "nodes", 1, "source_refs"]
    assert plan == snapshot
