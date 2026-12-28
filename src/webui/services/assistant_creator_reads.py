"""Model-facing Creator source observations and per-run progress tracking."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

INDEX_TOOLS = frozenset({'creator_project_read', 'creator_project_inspect'})
FILE_TOOL = 'creator_project_read_file'
READ_TOOLS = INDEX_TOOLS | {FILE_TOOL}
# Writes that return the whole updated project; only the receipt fields may
# reach model context.
CREATOR_WRITE_TOOLS = frozenset({
    'creator_project_create', 'creator_project_update', 'creator_project_patch_file',
    'creator_manuscript_create', 'creator_manuscript_patch'})

STALL_AFTER_REPEATS = 5
# Cycling through these calls must not reset the repeated file/index counter.
CREATOR_LOOKUPS = frozenset({
    "creator_project_list", "search_capabilities", "describe_capability",
    "creator_project_compile", "creator_project_validate", "read_attachment",
})

REPEAT_HINT = (
    'You already read this exact content earlier in this run and nothing changed. '
    'Do not read it again. The project card already lists the files and counts, and '
    'creator_project_compile reports the compiled structure. Make progress now: write '
    'with creator_project_patch_file, creator_manuscript_patch, creator_manuscript_create, '
    'or creator_project_update, or answer the user. If the project is empty or nearly empty, '
    'create the requested content directly.'
)

CREATOR_GUIDANCE = (
    ' Creator Studio workflow is active. For conversational messages, answer without tools. '
    'When the project card has an id and revision, use those directly. Creator tools are already loaded. '
    'Do not list projects or discover tools you already have. For manifest edits, read plugin.json once '
    'and patch only the requested fields. If missing, create it with creator_project_update. '
    'When a write includes auto_validation, use it for that revision instead of rechecking. '
    'You may call multiple read-only tools in parallel in one turn (for example reading several files at once) '
    'to reduce round-trips. '
    'For project work, when creating new content for an empty or nearly-empty project, write directly with '
    'creator_project_update or creator_manuscript_create without repeatedly inspecting — one inspect to get the revision is enough. '
    'For projects with existing content, inspect the selected project with creator_project_inspect when you need its current '
    'revision or file index. Read only relevant source via creator_project_read_file using the index revision '
    'and exact path. Follow next_offset for missing ranges, not a full project read. Reuse source already '
    'present in the transcript; if content_omitted is set, fetch that exact range only when needed. A '
    'revision mismatch requires a fresh index and current source. '
    'For existing non-manuscript project files (NPCs, lorebooks, worlds, rules, manifests), prefer '
    'creator_project_patch_file for targeted search-and-replace edits using the file_hash returned by read; '
    'use creator_project_update for creating new non-manuscript files or deliberate whole-file replacements. '
    'Never submit a clipped, redacted, or reconstructed partial file to creator_project_update. '
    'Manuscript projects are prose-first: manuscript/**/*.md is the only authoring surface and adventure JSON is '
    'compiled at build time. Add a chapter with creator_manuscript_create, and change one with '
    'creator_manuscript_patch using the file_hash the read returned; do not send a whole chapter back as a '
    'replacement. creator_project_update refuses manuscript paths. '
    'Project writes automatically attach a local auto_validation summary (compile/validate issues); '
    'if auto_validation reports errors, inspect and fix them before finishing. '
    'Before changing more than one file or executing a multi-step authoring task, call update_task_plan '
    '(or creator_manuscript_plan for manuscript chapters) so the author sees the plan and step progress. '
    'When a character, location or encounter first appears, add a standalone line `@npc <id>`, '
    '`@location <id>` or `@encounter <id>` in that scene; the story bible, counts and build references '
    'come from those markers, not from bold names in prose. '
    'Summarize the exact files and intent before the approval boundary, and summarize approved changes '
    'in natural language before waiting for further input. Let the client refresh the project and show the diff. '
    'Use build or submission tools only when the user requests that step. '
    'Do not claim a gameplay design is executable unless a registered capability confirms it.'
)


def source_range_key(value: dict) -> tuple:
    return tuple(value.get(key) for key in ('project_id', 'revision', 'path', 'file_hash', 'offset', 'end_offset'))


@dataclass
class CreatorReadProgress:
    seen: set[tuple] = field(default_factory=set)
    omitted_ranges: set[tuple] = field(default_factory=set)
    coverage: dict[tuple, tuple[int, set[tuple[int, int]]]] = field(default_factory=dict)
    repeated: int = 0

    def mark_omitted(self, ranges: set[tuple]) -> None:
        """Record source ranges whose content was stripped during history compaction."""
        if ranges:
            self.omitted_ranges.update(ranges)

    def require_complete_replacement_source(self, args: dict) -> None:
        """Reject a whole-file replacement if this run only read part of its source."""
        files = args.get('files')
        if not isinstance(files, dict):
            return
        for path in files:
            normalized = path.replace('\\', '/').strip('/')
            tracked = self.coverage.get((args['project_id'].strip(), args['expected_revision'], normalized))
            if tracked is None:
                continue  # New files and intentionally supplied complete replacements keep the existing API.
            total, ranges = tracked
            end = 0
            for start, stop in sorted(ranges):
                if start > end:
                    break
                end = max(end, stop)
            if end < total:
                raise ValueError('Only part of the source was read. Read the missing ranges before replacing the whole file, or stop without overwriting it.')

    def record(self, tool: str, result: dict, *, lookup_digest: str = "") -> int:
        """Return how many consecutive reads produced nothing new.

        Zero means progress (a new range, page, revision, a legitimate re-fetch
        of a compaction-evicted range, or a non-read action). Failures do not
        count as progress and do not escalate repeated-read stall counts.
        """
        if lookup_digest:
            key = ('lookup', tool, lookup_digest)
        elif not result.get('ok'):
            return 0
        elif tool in INDEX_TOOLS:
            project = result.get('project', {})
            key = ('index', *(project.get(name) for name in ('id', 'revision', 'digest', 'offset')))
        elif tool == FILE_TOOL:
            ref = source_range_key(result)
            key = ('range', *ref)
            _, ranges = self.coverage.setdefault(ref[:3], (result['total_chars'], set()))
            ranges.add((result['offset'], result['end_offset']))
            if ref in self.omitted_ranges:
                # Re-fetching a range whose text was stripped by history compaction
                # is legitimate recovery, not a spin loop.
                self.omitted_ranges.discard(ref)
                self.seen.add(key)
                self.repeated = 0
                return 0
        else:
            self.repeated = 0
            return 0
        if key not in self.seen:
            self.seen.add(key)
            self.repeated = 0
            return 0
        self.repeated += 1
        return self.repeated

    @staticmethod
    def repeat_hint_for(tool: str, result: dict[str, Any], repeats: int) -> str:
        """Build an actionable anti-spin hint with exact revision/hash anchors."""
        anchors: list[str] = []
        if tool in INDEX_TOOLS:
            proj = result.get('project') if isinstance(result.get('project'), dict) else {}
            if proj.get('id'):
                anchors.append(f"project_id={proj['id']}")
            if proj.get('revision') is not None:
                anchors.append(f"expected_revision={proj['revision']}")
        elif tool == FILE_TOOL:
            if result.get('project_id'):
                anchors.append(f"project_id={result['project_id']}")
            if result.get('revision') is not None:
                anchors.append(f"expected_revision={result['revision']}")
            if result.get('path'):
                anchors.append(f"path={result['path']}")
            if result.get('file_hash'):
                anchors.append(f"file_hash={result['file_hash']}")
        if anchors and repeats >= 2:
            return (
                f"{REPEAT_HINT} Reuse these exact anchors directly without inspecting again: "
                f"{', '.join(anchors)}."
            )
        return REPEAT_HINT


def preserve_source_observations(
    message: dict,
    seen_ranges: set[tuple],
    *,
    omit_source: bool = False,
    omitted_collector: set[tuple] | None = None,
) -> dict:
    """Never shorten source text while still labelling it as an exact range."""
    parts = []
    for part in reversed(message.get('parts', [])):
        value = part.get('content')
        if (part.get('part_kind') == 'tool-return' and part.get('tool_name') == FILE_TOOL
                and isinstance(value, dict) and isinstance(value.get('content'), str)):
            key = source_range_key(value)
            if omit_source or key in seen_ranges:
                if omitted_collector is not None:
                    omitted_collector.add(key)
                value = {**{name: field for name, field in value.items() if name != 'content'},
                         'content_omitted': True}
                part = {**part, 'content': value}
            else:
                seen_ranges.add(key)
        parts.append(part)
    return {**message, 'parts': list(reversed(parts))}


def creator_write_observation(result: dict) -> dict:
    """Keep the UI receipt intact, without feeding the edited project back whole."""
    project = result.get('project')
    if not isinstance(project, dict) or 'files' not in project:
        return result
    return {**{key: value for key, value in result.items() if key != 'project'}, 'project': {
        key: project[key] for key in ('id', 'name', 'revision', 'digest') if key in project}}


def creator_receipt_observation(receipt: dict) -> dict:
    """Project the two existing copies of a receipt only for model context."""
    projected = dict(receipt)
    if isinstance(projected.get('result'), dict):
        projected['result'] = creator_write_observation(projected['result'])
    if isinstance(projected.get('response'), dict):
        projected['response'] = creator_receipt_observation(projected['response'])
    return projected
