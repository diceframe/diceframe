"""DF Agent adapters over explicit application services, never a WebAPI locator."""
from __future__ import annotations

from src.engine import module_hooks

import inspect
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable

from src.creator.projects import PROJECT_RANGE_CHARS
from src.engine.difficulty import EASY, HARD, STANDARD
from src.engine.language import DEFAULT_LANGUAGE, SUPPORTED_LANGUAGES
from src.engine.modules import progression_state, session_stats
from src.localization.messages import request_language
from src.runtime_diagnostics import redact_runtime_log_text
from src.webui.services._common import is_game_gm
from src.webui.services.assistant_agent_contracts import AgentTool, _digest, obj, safe_data, string

ROUTES = ("overview", "create", "play", "characters", "library", "creator", "map", "tactical-scene", "lorebook",
          "worlds", "adventures", "modules", "memory", "logs", "rules", "settings", "plugins")
_MANUSCRIPT_PATH_HINT = "稿件必须写在工作区 manuscript/ 下的 .md 文件"


@dataclass(frozen=True)
class AgentApplicationDependencies:
    catalogs: dict[str, Callable]
    get_game: Callable
    read_game: Callable
    create_game: Callable
    content: Any
    set_player_control: Callable
    submit_action: Callable
    generate_rule: Callable
    generate_image: Callable
    invoke_plugin_tool: Callable
    update_plugin: Callable
    runtime_logs: Callable
    creator_projects: Any | None = None
    build_creator_project: Callable | None = None
    worker_jobs: Any | None = None
    run_creator_worker: Callable | None = None


async def _call(callback, *args, **kwargs):
    value = callback(*args, **kwargs)
    return await value if inspect.isawaitable(value) else value


def application_tools(deps: AgentApplicationDependencies) -> tuple[AgentTool, ...]:
    def game(key, owner):
        instance = deps.get_game(key)
        if not instance:
            raise ValueError("Game does not exist")
        if not is_game_gm(instance, owner, owner_authenticated=True):
            raise PermissionError("GM access required")
        return instance

    def game_guard(args, owner):
        instance = game(args["game_key"], owner)
        state = getattr(instance, "state", "")
        return _digest({
            "state": str(getattr(state, "value", state)),
            "run_id": instance.run_id,
            "round_number": progression_state.peek_round_value(instance),
            "last_activity": session_stats.last_activity(instance),
            "players": deepcopy(instance.players),
            "scene": deepcopy(module_hooks.narrative_view(instance)["scene"]),
        })

    def catalog_guard(args, owner):
        # Capture the selected canonical resources, not an entire unrelated
        # catalogue. A source edit/removal invalidates the approval.
        selected = resources(args)
        return _digest(selected)

    def game_creation_preview(args, owner):
        selected = resources(args)
        world = selected["world"]
        return {"target_name": args.get("game_name") or world.get("world_name") or world.get("name") or args["world_id"],
            "world_name": world.get("world_name") or world.get("name") or args["world_id"],
            "characters": [card["character_name"] for card in selected["cards"]]}

    def rows(kind):
        value = deps.catalogs[kind]()
        if not isinstance(value, dict):
            raise ValueError("Invalid catalogue result")
        return next((items for key, items in value.items() if isinstance(items, list)), [])

    def resources(args):
        # One catalogue snapshot per resolution: per-ID loops must not refetch
        # the same catalogue, and a preview and its execution see the same rows.
        snapshot: dict[str, list] = {}

        def catalog_rows(kind):
            items = snapshot.get(kind)
            if items is None:
                items = snapshot[kind] = rows(kind)
            return items

        world = next((w for w in catalog_rows("world_templates") if str(w.get("world_id") or w.get("id")) == args["world_id"]), None)
        if world is None:
            raise ValueError("World is unavailable; read world_templates first")
        rule_id = args.get("rule_id") or world.get("default_rule") or ""
        rule = None
        if rule_id:
            rule = next((r for r in catalog_rows("rules") if (r.get("id") or r.get("rule_id")) == rule_id), None)
            if rule is None:
                raise ValueError("Rule is unavailable; read rules first")
        adventure = None
        if args.get("adventure_id"):
            adventure = next((r for r in catalog_rows("adventures") if r.get("adventure_id") == args["adventure_id"]
                and str(r.get("source_kind") or "") == str(args.get("adventure_source_kind") or "")
                and str(r.get("source_id") or "") == str(args.get("adventure_source_id") or "")), None)
            if adventure is None:
                raise ValueError("Adventure source is unavailable; read adventures first")
        cards = []
        for card_id in args.get("character_card_ids", []):
            card = next((r for r in catalog_rows("characters") if r.get("id") == card_id), None)
            if card is None:
                raise ValueError("Character card is unavailable")
            cards.append(card)
        books = []
        for book_id in args.get("lorebook_ids", []):
            book = next((r for r in catalog_rows("lorebooks") if r.get("id") == book_id), None)
            if not book or not isinstance(book.get("ref"), dict):
                raise ValueError("Lorebook source is unavailable; read lorebooks first")
            books.append(book)
        if not cards:
            raise ValueError("Select at least one existing character card, or draft and save one first")
        return {"world": world, "rule": rule, "adventure": adventure, "cards": cards, "books": books}

    async def read_catalog(args, owner):
        return deps.catalogs[args["kind"]]()

    async def read_game(args, owner):
        game(args["game_key"], owner)
        return deps.read_game(args["game_key"], viewer_uid=owner, viewer_is_gm=True)

    async def navigate(args, owner):
        query = {key: args[key] for key in ("game", "section", "world", "book") if args.get(key)}
        return {"ok": True, "navigation": {"route": args["route"], **({"query": query} if query else {})}}

    async def create_game(args, owner):
        selected = resources(args)
        request = {key: value for key, value in args.items() if key not in {"character_card_ids", "lorebook_ids"}}
        request.update(gm_uid=owner, solo=args.get("solo", True), room_password=None)
        request["players"] = deepcopy(selected["cards"])
        request["play_mode"] = "adventure" if selected["adventure"] else "free"
        request["book_bindings"] = [{"ref": deepcopy(book["ref"]), "role": "runtime", "order": 110 + index}
                                    for index, book in enumerate(selected["books"])]
        # Existing game creation validates ruleset compatibility, source refs
        # and bindings, then rolls back the complete transaction on failure.
        result = await _call(deps.create_game, **request)
        if result.get("ok") and result.get("game_key"):
            result = {**result, "navigation": {"route": "play", "query": {"game": result["game_key"]}}}
        return result

    async def player_control(args, owner):
        instance = game(args["game_key"], owner)
        if args["user_id"] not in instance.players:
            raise ValueError("Player does not exist in this game")
        return await _call(deps.set_player_control, args["game_key"], args["user_id"], args["mode"])

    async def submit_action(args, owner):
        instance = game(args["game_key"], owner)
        if owner not in instance.players:
            raise PermissionError("Select your own actor in Play before submitting an action")
        result = await _call(
            deps.submit_action, args["game_key"], owner, args["text"],
            server_roll=True, expected_run_id=instance.run_id,
        )
        return {"ok": result["status"] < 400, **result["payload"]}

    async def create_rule(args, owner):
        if args.get("source_rule_id") and not any((r.get("id") or r.get("rule_id")) == args["source_rule_id"] for r in rows("rules")):
            raise ValueError("Source rule unavailable")
        lang = args.get("language") or request_language() or DEFAULT_LANGUAGE
        return await _call(deps.generate_rule, args["prompt"], args.get("source_rule_id", ""), lang)

    async def generate_image(args, owner):
        # Owner is bound by the server, not chosen in model arguments.
        return await _call(deps.generate_image, prompt=args["prompt"], purpose="scene", owner_type="agent",
                           owner_id=owner, aspect_ratio=args.get("aspect_ratio", ""), style=args.get("style", ""))

    async def invoke_plugin(args, owner):
        plugin_descriptor(args, owner)
        result = await _call(deps.invoke_plugin_tool, args["plugin_id"], args["tool_name"], args["arguments"])
        payload = result.get("result")
        if isinstance(payload, dict) and payload.get("ok") is False:
            return {
            **result,
            "ok": False,
            "error": str(payload.get("error") or "Plugin tool reported failure"),
            "error_code": str(payload.get("error_code") or "plugin_tool_failed"),
        }
        return result

    def plugin_descriptor(args, owner):
        from src.webui.services.assistant_plugin_policy import require_agent_read_only_tool
        return require_agent_read_only_tool(rows('plugin_tools') if 'plugin_tools' in deps.catalogs else [],
                                           args['plugin_id'], args['tool_name'])

    async def update_plugin(args, owner):
        return await _call(deps.update_plugin, args["plugin_id"], {"enabled": args["enabled"]})

    async def diagnose(args, owner):
        text, count = deps.runtime_logs()
        return {"ok": True, "files": count, "redacted_logs": text}

    gk = {"game_key": string(500, minimum=1)}
    language = string(16, tuple(sorted(SUPPORTED_LANGUAGES)))
    tools = [
        AgentTool("read_catalog", "Read available application content", obj({"kind": string(40, deps.catalogs)}, ("kind",)), read_catalog),
        AgentTool("read_game", "Read the selected game", obj(gk, ("game_key",)), read_game),
        AgentTool("navigate", "Open a DiceFrame workspace", obj({"route": string(40, ROUTES), "game": string(500),
            "section": string(60), "world": string(), "book": string()}, ("route",)), navigate),
        AgentTool("create_game", "Create and start a game", obj({"world_id": string(minimum=1), "game_name": string(),
            "rule_id": string(), "solo": {"type": "boolean"}, "difficulty": string(20, (EASY, STANDARD, HARD, "轻松", "标准", "硬核")),
            "language": language, "adventure_id": string(), "adventure_source_kind": string(30), "adventure_source_id": string(),
            "character_card_ids": {"type": "array", "items": string(), "minItems": 1, "maxItems": 6},
            "lorebook_ids": {"type": "array", "items": string(), "maxItems": 16}}, ("world_id", "character_card_ids")), create_game,
            mutation=True, guard=catalog_guard, preview=game_creation_preview),
        AgentTool("set_player_control", "Change a player's human / AI control", obj({**gk, "user_id": string(minimum=1),
            "mode": string(20, ("human", "ai"))}, ("game_key", "user_id", "mode")), player_control, mutation=True, guard=game_guard),
        AgentTool("submit_action", "Submit an action as your own actor using server dice", obj({**gk, "text": string(4000, minimum=1)},
            ("game_key", "text")), submit_action, mutation=True, guard=game_guard),
        AgentTool("create_rule", "Generate a new validated custom rule", obj({"prompt": string(8000, minimum=1),
            "source_rule_id": string(), "language": language}, ("prompt",)), create_rule, mutation=True),
        AgentTool("generate_image", "Generate a scene image", obj({"prompt": string(12000, minimum=1),
            "style": string(500), "aspect_ratio": string(20)}, ("prompt",)), generate_image, mutation=True, effect='external'),
        AgentTool("invoke_plugin_tool", "Run an installed plugin tool through its host", obj({"plugin_id": string(minimum=1),
            "tool_name": string(minimum=1), "arguments": {"type": "object"}}, ("plugin_id", "tool_name", "arguments")), invoke_plugin, mutation=True,
            effect='external', guard=lambda args, owner: _digest(plugin_descriptor(args, owner)),
            preview=lambda args, owner: {'target_name': plugin_descriptor(args, owner)['title'], 'effect': 'read_only'}),
        AgentTool("set_plugin_enabled", "Enable or disable an installed plugin", obj({"plugin_id": string(minimum=1),
            "enabled": {"type": "boolean"}}, ("plugin_id", "enabled")), update_plugin, mutation=True, effect='external'),
        AgentTool("diagnose_runtime", "Read recent redacted runtime logs for diagnosis", obj(), diagnose),
    ]
    if deps.content:
        async def draft(args, owner):
            lang = args.get("language") or request_language() or DEFAULT_LANGUAGE
            return await deps.content.draft(args["kind"], args["prompt"], lang)

        async def save(checked, owner):
            result = deps.content.commit(checked)
            if result.get("ok"):
                targets = {r["target"] for r in result.get("results", [])}
                kind = next(iter(targets)) if len(targets) == 1 else "mixed"
                route = {"world": "worlds", "lorebook": "lorebook", "adventure": "adventures", "character_template": "characters"}.get(kind, "creator")
                result = {**result, "navigation": {"route": route}}
            return result

        tools.extend([
            AgentTool("draft_content", "Write a reviewable world, lorebook, adventure, character or other text", obj({
                "kind": string(30, ("world", "lorebook", "adventure", "character_template", "text")),
                "prompt": string(8192, minimum=1), "language": language}, ("kind", "prompt")), draft, creates_draft=True),
            AgentTool("save_content", "Save the reviewed content draft", obj({"draft_id": string(32, minimum=32)}, ("draft_id",)),
                      save, mutation=True, uses_draft=True),
        ])
    if deps.creator_projects is not None:
        def _project_snapshot_for_guard(project_id: str, owner: str) -> dict[str, Any]:
            try:
                loaded = deps.creator_projects.read(owner, project_id)
            except KeyError as exc:
                raise ValueError("Creator project does not exist") from exc
            proj = loaded.get("project") if isinstance(loaded, dict) else None
            if not isinstance(proj, dict):
                raise ValueError("Creator project does not exist")
            return proj

        def target_project_guard(args, owner):
            project_id = str(args.get("project_id") or "").strip()
            if not project_id:
                return _digest(deps.creator_projects.list(owner))
            proj = _project_snapshot_for_guard(project_id, owner)
            files = proj.get("files") if isinstance(proj.get("files"), dict) else {}
            touched_paths = sorted({
                *[str(p).replace("\\", "/").strip("/") for p in (args.get("files") or {})],
                *[str(p).replace("\\", "/").strip("/") for p in (args.get("remove") or [])],
                *([str(args["path"]).replace("\\", "/").strip("/")] if args.get("path") else []),
            })
            touched_digests = {
                path: (_digest(files[path]) if path in files else None)
                for path in touched_paths
            }
            return _digest({
                "owner": owner,
                "project_id": project_id,
                "name": proj.get("name"),
                "revision": proj.get("revision"),
                "digest": proj.get("digest"),
                "touched": touched_digests,
            })

        def _build_creator_diff_preview(
            owner: str,
            project_id: str,
            revision: int,
            *,
            file_changes: list[dict[str, Any]],
            target_label: str,
        ) -> dict[str, Any]:
            proj = _project_snapshot_for_guard(project_id, owner)
            project_name = str(proj.get("name") or project_id)
            parts: list[str] = []
            for item in file_changes[:5]:
                action = item["action"]
                path = item["path"]
                delta = item.get("delta_chars", 0)
                sign = f"+{delta}" if delta >= 0 else str(delta)
                parts.append(f"{action} {path} ({sign} chars)")
            diff_summary = "; ".join(parts) if parts else f"update {project_name}"
            return safe_data({
                "project_id": project_id,
                "project_name": project_name,
                "target_name": target_label,
                "revision": revision,
                "files": file_changes[:16],
                "diff_summary": diff_summary[:400],
            })

        async def creator_project_list(args, owner):
            return deps.creator_projects.list(owner)

        async def creator_project_create(args, owner):
            return deps.creator_projects.create(
                owner, args["name"], source=args.get("source"),
            )

        def safe_source(text):
            return redact_runtime_log_text(text) == text

        def safe_source_path(path):
            # Preserve the previous Agent redaction of credential-like file
            # keys even though paths now travel as values in the index.
            return safe_data({path: path}).get(path) == path

        async def creator_project_inspect(args, owner):
            try:
                return deps.creator_projects.inspect(owner, args["project_id"], offset=args.get("offset", 0),
                    expected_revision=args.get("expected_revision"), allow_path=safe_source_path)
            except KeyError as exc:
                raise ValueError("Creator 工程不存在") from exc

        async def creator_project_read_file(args, owner):
            try:
                return deps.creator_projects.read_file(owner, args["project_id"], expected_revision=args["expected_revision"],
                    path=args["path"], offset=args.get("offset", 0), max_chars=args.get("max_chars", PROJECT_RANGE_CHARS),
                    allow_path=safe_source_path, allow_text=safe_source)
            except KeyError as exc:
                raise ValueError("Creator 工程或文件不存在") from exc

        def attach_auto_validation(owner: str, project_id: str, result: Any, *, is_manuscript: bool = False) -> Any:
            if not isinstance(result, dict) or result.get("ok") is False:
                return result
            projects = deps.creator_projects
            if projects is None:
                return result
            errors: list[str] = []
            warnings: list[str] = []
            valid_ok = True
            revision = (result.get("project") or {}).get("revision")
            try:
                if is_manuscript and hasattr(projects, "compile"):
                    comp = projects.compile(owner, project_id)
                    if isinstance(comp, dict):
                        if comp.get("revision") != revision:
                            return result
                        if comp.get("ok") is False:
                            valid_ok = False
                        errors.extend(str(e) for e in (comp.get("errors") or [])[:4])
                        warnings.extend(str(w) for w in (comp.get("warnings") or [])[:4])
                if not hasattr(projects, "validate"):
                    return result
                val = projects.validate(owner, project_id)
                if not isinstance(val, dict) or val.get("revision") != revision:
                    return result
                if val.get("ok") is not True:
                    valid_ok = False
                for err in (val.get("errors") or [])[:4]:
                    s = str(err)
                    if s not in errors:
                        errors.append(s)
            except Exception:
                return result
            return {
                **result,
                "auto_validation": {
                    "ok": bool(valid_ok and not errors),
                    "error_count": len(errors),
                    "warning_count": len(warnings),
                    "errors": errors[:6],
                    "warnings": warnings[:4],
                },
            }

        async def creator_manuscript_create(args, owner):
            projects = deps.creator_projects
            if projects is None:
                raise ValueError("Creator 工程存储尚未就绪")
            path = str(args["path"]).replace("\\", "/").strip("/")
            if not path.startswith("manuscript/") or not path.lower().endswith(".md"):
                raise ValueError(_MANUSCRIPT_PATH_HINT)
            res = projects.create_file(
                owner, args["project_id"], expected_revision=args["expected_revision"],
                path=path, content=args["content"],
                allow_path=safe_source_path, allow_text=safe_source)
            return attach_auto_validation(owner, args["project_id"], res, is_manuscript=True)

        async def creator_manuscript_patch(args, owner):
            projects = deps.creator_projects
            if projects is None:
                raise ValueError("Creator 工程存储尚未就绪")
            path = str(args["path"]).replace("\\", "/").strip("/")
            if not path.startswith("manuscript/") or not path.lower().endswith(".md"):
                raise ValueError(_MANUSCRIPT_PATH_HINT)
            try:
                res = projects.patch_file(
                    owner, args["project_id"], expected_revision=args["expected_revision"],
                    path=path, file_hash=args["file_hash"], edits=args["edits"],
                    allow_path=safe_source_path, allow_text=safe_source, manuscript_only=True)
            except KeyError as exc:
                raise ValueError("Creator 工程或稿件不存在") from exc
            return attach_auto_validation(owner, args["project_id"], res, is_manuscript=True)

        def apply_project_patch(args, owner, *, check_only=False):
            projects = deps.creator_projects
            if projects is None:
                raise ValueError("Creator project store not ready")
            path = str(args["path"]).replace("\\", "/").strip("/")
            if path.startswith("manuscript/"):
                raise ValueError("Use creator_manuscript_patch for manuscript/ files")
            if check_only and all(
                str(r.get("old_text") or "") == str(r.get("new_text") or "")
                for r in (args.get("replacements") or [])
            ):
                raise ValueError("No changes detected: patch replacements are identical to existing text")
            try:
                res = projects.patch_file_by_search(
                    owner, args["project_id"], expected_revision=args["expected_revision"],
                    path=path, file_hash=args["file_hash"], replacements=args["replacements"], check_only=check_only,
                    allow_path=safe_source_path, allow_text=safe_source)
            except KeyError as exc:
                raise ValueError("Creator project or file does not exist") from exc
            return res

        def preview_manuscript_create(args, owner):
            project_id = str(args["project_id"])
            proj = _project_snapshot_for_guard(project_id, owner)
            path = str(args["path"]).replace("\\", "/").strip("/")
            content = str(args.get("content") or "")
            return _build_creator_diff_preview(
                owner, project_id, int(proj.get("revision", args.get("expected_revision", 0))),
                file_changes=[{"path": path, "action": "create", "chars_before": 0, "chars_after": len(content), "delta_chars": len(content)}],
                target_label=path,
            )

        def preview_manuscript_patch(args, owner):
            project_id = str(args["project_id"])
            proj = _project_snapshot_for_guard(project_id, owner)
            path = str(args["path"]).replace("\\", "/").strip("/")
            before_text = str((proj.get("files") or {}).get(path, ""))
            delta = sum(len(str(e.get("replacement") or "")) - max(0, int(e.get("end", 0)) - int(e.get("start", 0))) for e in (args.get("edits") or []))
            return _build_creator_diff_preview(
                owner, project_id, int(proj.get("revision", args.get("expected_revision", 0))),
                file_changes=[{"path": path, "action": "patch", "chars_before": len(before_text), "chars_after": max(0, len(before_text) + delta), "delta_chars": delta}],
                target_label=path,
            )

        def preview_patch(args, owner):
            checked = apply_project_patch(args, owner, check_only=True)
            project_id = str(args["project_id"])
            proj = _project_snapshot_for_guard(project_id, owner)
            path = checked["path"]
            before_text = str((proj.get("files") or {}).get(path, ""))
            delta = sum(len(str(r.get("new_text") or "")) - len(str(r.get("old_text") or "")) for r in (args.get("replacements") or []))
            return _build_creator_diff_preview(
                owner, project_id, checked["revision"],
                file_changes=[{"path": path, "action": "patch", "chars_before": len(before_text), "chars_after": max(0, len(before_text) + delta), "delta_chars": delta}],
                target_label=path,
            )

        async def creator_project_patch_file(args, owner):
            res = apply_project_patch(args, owner)
            return attach_auto_validation(owner, args["project_id"], res, is_manuscript=False)

        async def creator_manuscript_plan(args, owner):
            projects = deps.creator_projects
            if projects is None:
                raise ValueError("Creator 工程存储尚未就绪")
            projects.read(owner, args["project_id"])  # ownership check; writes nothing
            intent = str(args.get("intent") or "").strip()[:500]
            if not intent:
                raise ValueError("计划需要一句说明")
            raw_steps = args.get("steps")
            if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= 16:
                raise ValueError("计划需要 1–16 个步骤")
            steps = []
            for step in raw_steps:
                if not isinstance(step, dict):
                    raise ValueError("每个计划步骤必须是对象")
                action = str(step.get("action") or "").strip()
                path = str(step.get("path") or "").strip()[:240]
                if action not in {"create", "patch", "delete"}:
                    raise ValueError("计划步骤动作必须是 create/patch/delete")
                if not path:
                    raise ValueError("计划步骤缺少文件路径")
                steps.append({"path": path, "action": action,
                              "summary": str(step.get("summary") or "").strip()[:200]})
            return {"ok": True, "plan": {"intent": intent, "steps": steps}}

        async def creator_project_validate(args, owner):
            return deps.creator_projects.validate(owner, args["project_id"])

        async def creator_project_compile(args, owner):
            projects = deps.creator_projects
            if projects is None:
                raise ValueError("Creator 工程存储尚未就绪")
            return projects.compile(owner, args["project_id"])

        async def creator_project_preview(args, owner):
            preview = getattr(deps.creator_projects, "preview", None)
            if not callable(preview):
                raise ValueError("Creator 工程预览器尚未就绪")
            return preview(owner, args["project_id"])

        async def creator_project_execution_capabilities(args, owner):
            # Report the deployment boundary explicitly so the agent cannot
            # infer that a bounded local worker is an upload sandbox.
            deps.creator_projects.read(owner, args["project_id"])
            return {
                "ok": True,
                "project_id": args["project_id"],
                "worker_available": deps.run_creator_worker is not None,
                "sandbox_available": False,
                "receipt_recovery_available": deps.worker_jobs is not None,
                "accepted_source_trust": ["trusted"],
                "reason": "untrusted source requires an isolated deployment backend",
            }

        async def creator_project_build(args, owner):
            if deps.build_creator_project is None:
                raise ValueError("Creator 工程构建器尚未就绪")
            result = await _call(
                deps.build_creator_project,
                owner,
                args["project_id"],
                expected_revision=args["expected_revision"],
            )
            if isinstance(result, dict) and "payload" in result:
                result = {key: value for key, value in result.items() if key != "payload"}
            return result

        async def creator_project_submission(args, owner):
            if deps.build_creator_project is None:
                raise ValueError("Creator 工程构建器尚未就绪")
            result = await _call(
                deps.build_creator_project,
                owner,
                args["project_id"],
                expected_revision=args["expected_revision"],
            )
            if not isinstance(result, dict):
                raise ValueError("Creator 工程构建回执无效")
            if not result.get("ok"):
                return result
            manifest = result.get("manifest") if isinstance(result.get("manifest"), dict) else {}
            version = str(manifest.get("version") or "0.0.0")
            return {
                key: value for key, value in result.items() if key != "payload"
            } | {
                "submission": {
                    "filename": result.get("filename", ""),
                    "release_tag": f"v{version}",
                    "artifact_sha256": result.get("artifact_sha256", ""),
                    "revision": result.get("revision"),
                    "requires_manual_upload": True,
                    "requires_user_review": True,
                },
            }

        def apply_project_update(args, owner, *, check_only=False):
            if any(not isinstance(content, str) for content in (args.get("files") or {}).values()):
                raise ValueError("files must map paths to UTF-8 text. Serialize JSON file contents as strings.")
            manuscript = sorted(
                path for path in (args.get("files") or {})
                if str(path).replace("\\", "/").strip("/").startswith("manuscript/"))
            if manuscript:
                raise ValueError("稿件必须用 creator_manuscript_patch 或 creator_manuscript_create 修改："
                                 + ", ".join(manuscript[:3]))
            if check_only:
                proj = _project_snapshot_for_guard(str(args["project_id"]), owner)
                existing_files = proj.get("files") if isinstance(proj.get("files"), dict) else {}
                new_files = args.get("files") or {}
                remove_list = [str(p).replace("\\", "/").strip("/") for p in (args.get("remove") or [])]
                has_name_change = bool(str(args.get("name") or "").strip()) and str(args.get("name")).strip() != str(proj.get("name") or "").strip()
                has_remove = any(p in existing_files for p in remove_list)
                has_file_change = any(
                    existing_files.get(str(p).replace("\\", "/").strip("/")) != content
                    for p, content in new_files.items()
                )
                if not has_name_change and not has_remove and not has_file_change:
                    raise ValueError("No changes detected: submitted files are identical to the current project revision")

            try:
                return deps.creator_projects.update(
                    owner, args["project_id"], expected_revision=args["expected_revision"],
                    files=args.get("files"), remove=args.get("remove"), name=args.get("name"),
                    check_only=check_only,
                )
            except KeyError as exc:
                raise ValueError("Creator project does not exist") from exc

        def preview_update(args, owner):
            checked = apply_project_update(args, owner, check_only=True)
            project_id = str(checked["project_id"])
            proj = _project_snapshot_for_guard(project_id, owner)
            existing_files = proj.get("files") if isinstance(proj.get("files"), dict) else {}
            file_changes: list[dict[str, Any]] = []
            for raw_path, new_text in (args.get("files") or {}).items():
                path = str(raw_path).replace("\\", "/").strip("/")
                before_exists = path in existing_files
                before_len = len(str(existing_files.get(path, ""))) if before_exists else 0
                after_len = len(str(new_text))
                file_changes.append({
                    "path": path,
                    "action": "update" if before_exists else "create",
                    "chars_before": before_len,
                    "chars_after": after_len,
                    "delta_chars": after_len - before_len,
                })
            for raw_path in (args.get("remove") or []):
                path = str(raw_path).replace("\\", "/").strip("/")
                before_len = len(str(existing_files.get(path, "")))
                file_changes.append({
                    "path": path,
                    "action": "remove",
                    "chars_before": before_len,
                    "chars_after": 0,
                    "delta_chars": -before_len,
                })
            paths = [item["path"] for item in file_changes]
            target = ", ".join(paths[:5]) or str(args.get("name") or checked["project_id"])
            return _build_creator_diff_preview(
                owner, project_id, checked["revision"],
                file_changes=file_changes,
                target_label=target,
            )

        def preview_delete(args, owner):
            project_id = str(args["project_id"])
            proj = _project_snapshot_for_guard(project_id, owner)
            return _build_creator_diff_preview(
                owner, project_id, int(proj.get("revision", 0)),
                file_changes=[],
                target_label=str(proj.get("name") or project_id),
            )

        async def creator_project_update(args, owner):
            res = apply_project_update(args, owner)
            return attach_auto_validation(owner, args["project_id"], res, is_manuscript=False)

        async def creator_project_delete(args, owner):
            return deps.creator_projects.delete(owner, args["project_id"])

        tools.extend([
            AgentTool(
                "creator_project_list",
                "List the author's Creator Studio projects",
                obj(),
                creator_project_list,
                domain="creator",
            ),
            AgentTool(
                "creator_project_create",
                "Create a scoped Creator Studio project",
                obj({
                    "name": string(160, minimum=1),
                    "source": {"type": "object"},
                }, ("name",)),
                creator_project_create,
                mutation=True,
                domain="creator",
            ),
            AgentTool(
                "creator_project_read",
                "Legacy alias for the first source-free Creator project index page",
                obj({"project_id": string(64, minimum=1)}, ("project_id",)),
                creator_project_inspect,
                domain="creator",
                version=2,
                instructions="Use creator_project_inspect for pagination or creator_project_read_file for exact source.",
            ),
            AgentTool(
                "creator_project_inspect",
                "Inspect one Creator Studio project revision and its paginated file index (no source text)",
                obj({"project_id": string(64, minimum=1),
                     "offset": {"type": "integer", "minimum": 0, "maximum": 2048},
                     "expected_revision": {"type": "integer", "minimum": 0}}, ("project_id",)),
                creator_project_inspect,
                domain="creator",
                instructions="Use next_offset with the returned revision to continue the index. Reuse the same revision for file reads.",
            ),
            AgentTool(
                "creator_project_read_file",
                "Read an exact text range in one file of an owned Creator Studio project revision",
                obj({"project_id": string(64, minimum=1), "path": string(240, minimum=1),
                     "expected_revision": {"type": "integer", "minimum": 0},
                     "offset": {"type": "integer", "minimum": 0, "maximum": 262144},
                     "max_chars": {"type": "integer", "minimum": 1, "maximum": PROJECT_RANGE_CHARS}},
                    ("project_id", "path", "expected_revision")),
                creator_project_read_file,
                domain="creator",
                instructions="Offsets count Unicode code points (not bytes). Follow next_offset while has_more is true. "
                             "A range is not a complete replacement file; preserve all untouched text.",
            ),
            AgentTool(
                "creator_manuscript_patch",
                "Apply exact Unicode range edits to one project file the caller has just read",
                obj({"project_id": string(64, minimum=1), "path": string(240, minimum=1),
                     "expected_revision": {"type": "integer", "minimum": 0},
                     "file_hash": string(80, minimum=1),
                     "edits": {"type": "array", "minItems": 1, "maxItems": 32, "items": {
                         "type": "object",
                         "properties": {"start": {"type": "integer", "minimum": 0},
                                        "end": {"type": "integer", "minimum": 0},
                                        "replacement": {"type": "string", "maxLength": 20000}},
                         "required": ["start", "end", "replacement"], "additionalProperties": False}}},
                    ("project_id", "path", "expected_revision", "file_hash", "edits")),
                creator_manuscript_patch,
                domain="creator",
                mutation=True,
                guard=target_project_guard,
                preview=preview_manuscript_patch,
                instructions="Offsets are Unicode code points into the file you just read; file_hash must be "
                             "the one that read returned. Edits must be sorted-free but never overlap. "
                             "Prefer this over replacing the whole file.",
            ),
            AgentTool(
                "creator_manuscript_create",
                "Create a new manuscript Markdown file in the selected project",
                obj({"project_id": string(64, minimum=1), "path": string(240, minimum=1),
                     "expected_revision": {"type": "integer", "minimum": 0},
                     "content": {"type": "string", "maxLength": 200000}},
                    ("project_id", "path", "expected_revision", "content")),
                creator_manuscript_create,
                domain="creator",
                mutation=True,
                guard=target_project_guard,
                preview=preview_manuscript_create,
                instructions="Only manuscript/*.md. Existing files must be changed with creator_manuscript_patch.",
            ),
            AgentTool(
                "creator_manuscript_plan",
                "Show the author what this run intends to change before writing",
                obj({"project_id": string(64, minimum=1),
                     "intent": string(500, minimum=1),
                     "steps": {"type": "array", "minItems": 1, "maxItems": 16, "items": {
                         "type": "object",
                         "properties": {"path": string(240, minimum=1),
                                        "action": {"type": "string", "enum": ["create", "patch", "delete"]},
                                        "summary": string(200)},
                         "required": ["path", "action"], "additionalProperties": False}}},
                    ("project_id", "intent", "steps")),
                creator_manuscript_plan,
                domain="creator",
                instructions="Call once before changing more than one manuscript file. It writes nothing; "
                             "it shows the author the intent and the exact files you will touch.",
            ),
            AgentTool(
                "creator_project_validate",
                "Validate the selected Creator Studio project revision",
                obj({"project_id": string(64, minimum=1)}, ("project_id",)),
                creator_project_validate,
                domain="creator",
            ),
            AgentTool(
                "creator_project_compile",
                "Compile the project's manuscript/ Markdown into adventure package artifacts and report problems",
                obj({"project_id": string(64, minimum=1)}, ("project_id",)),
                creator_project_compile,
                domain="creator",
                instructions="Run it after manuscript edits and before build or preview. "
                             "It reports artifact paths, sizes, errors and warnings, never generated JSON content.",
            ),
            AgentTool(
                "creator_project_preview",
                "Preview public Creator Studio project metadata and resource counts",
                obj({"project_id": string(64, minimum=1)}, ("project_id",)),
                creator_project_preview,
                domain="creator",
            ),
            AgentTool(
                "creator_project_execution_capabilities",
                "Report whether this deployment can safely execute Creator source",
                obj({"project_id": string(64, minimum=1)}, ("project_id",)),
                creator_project_execution_capabilities,
                domain="creator",
            ),
            AgentTool(
                "creator_project_patch_file",
                "Apply exact search-and-replace hunks to an existing non-manuscript Creator project file",
                obj({
                    "project_id": string(64, minimum=1),
                    "path": string(240, minimum=1),
                    "expected_revision": {"type": "integer", "minimum": 0},
                    "file_hash": string(80, minimum=1),
                    "replacements": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 32,
                        "items": {
                            "type": "object",
                            "properties": {
                                "old_text": {"type": "string", "minLength": 1, "maxLength": 20000},
                                "new_text": {"type": "string", "maxLength": 20000},
                            },
                            "required": ["old_text", "new_text"],
                            "additionalProperties": False,
                        },
                    },
                }, ("project_id", "path", "expected_revision", "file_hash", "replacements")),
                creator_project_patch_file,
                mutation=True,
                guard=target_project_guard,
                preview=preview_patch,
                domain="creator",
                instructions="Prefer this over creator_project_update when editing existing JSON/YAML/Markdown assets (NPCs, lorebooks, worlds, rules, manifests). Each old_text must match uniquely.",
            ),
            AgentTool(
                "creator_project_update",
                "Apply a revision-checked Creator Studio project edit",
                obj({
                    "project_id": string(64, minimum=1),
                    "expected_revision": {"type": "integer", "minimum": 0},
                    "files": {"type": "object"},
                    "remove": {"type": "array", "items": string(240), "maxItems": 256},
                    "name": string(160),
                }, ("project_id", "expected_revision")),
                creator_project_update,
                mutation=True,
                guard=target_project_guard,
                preview=preview_update,
                instructions="files maps each path to its full UTF-8 text. Serialize JSON files to strings.",
                domain="creator",
            ),
            AgentTool(
                "creator_project_delete",
                "Delete the selected Creator Studio project after explicit approval",
                obj({"project_id": string(64, minimum=1)}, ("project_id",)),
                creator_project_delete,
                mutation=True,
                effect="destructive",
                guard=target_project_guard,
                preview=preview_delete,
                domain="creator",
            ),
        ])
        if deps.worker_jobs is not None:
            async def creator_project_worker_jobs(args, owner):
                deps.creator_projects.read(owner, args["project_id"])
                return deps.worker_jobs.list(owner, args["project_id"])

            tools.append(AgentTool(
                "creator_project_worker_jobs",
                "Read durable Creator worker job receipts and interrupted work",
                obj({"project_id": string(64, minimum=1)}, ("project_id",)),
                creator_project_worker_jobs,
                domain="creator",
            ))
        if deps.run_creator_worker is not None:
            async def creator_project_worker_run(args, owner):
                return await _call(
                    deps.run_creator_worker,
                    owner,
                    args["project_id"],
                    expected_revision=args["expected_revision"],
                    command=args["command"],
                    cwd=args.get("cwd", "."),
                    source_trust=args.get("source_trust", "trusted"),
                    idempotency_key=args.get("idempotency_key") or None,
                )

            tools.append(AgentTool(
                "creator_project_worker_run",
                "Run one bounded command for the selected Creator project revision",
                obj({
                    "project_id": string(64, minimum=1),
                    "expected_revision": {"type": "integer", "minimum": 0},
                    "command": {"type": "array", "items": string(4096), "maxItems": 64, "minItems": 1},
                    "cwd": string(240),
                    "source_trust": string(16, choices=("trusted", "untrusted")),
                    "idempotency_key": string(160),
                }, ("project_id", "expected_revision", "command")),
                creator_project_worker_run,
                mutation=True,
                guard=target_project_guard,
                domain="creator",
            ))
        if deps.build_creator_project is not None:
            tools.append(AgentTool(
                "creator_project_build",
                "Build and validate a fixed Creator Studio project revision",
                obj({
                    "project_id": string(64, minimum=1),
                    "expected_revision": {"type": "integer", "minimum": 0},
                }, ("project_id", "expected_revision")),
                creator_project_build,
                mutation=True,
                guard=target_project_guard,
                domain="creator",
            ))
            tools.append(AgentTool(
                "creator_project_submission",
                "Prepare a reviewed Creator Studio release receipt without publishing",
                obj({
                    "project_id": string(64, minimum=1),
                    "expected_revision": {"type": "integer", "minimum": 0},
                }, ("project_id", "expected_revision")),
                creator_project_submission,
                mutation=True,
                guard=target_project_guard,
                domain="creator",
            ))
    return tuple(tools)
