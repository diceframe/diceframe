"""Compile Creator manuscript sources into an installable adventure package.

The manuscript layer is the authoring surface: ``manuscript/**/*.md`` is the
only place an author or agent writes prose. Adventure JSON is a build artifact
produced here, never stored in the project, so no agent ever has to rewrite a
whole ``adventure.json`` to change a line of story.

The Markdown conventions come from :func:`src.adventures.script_import.parse_script`
(``#`` title, ``##`` chapter, ``###`` scene, ``GM:`` notes, reference markers),
so the compiler adds no second dialect.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Mapping

from src.adventures.compatibility import default_runtime_requirement
from src.adventures.script_import import parse_script

MANUSCRIPT_PREFIX = 'manuscript/'
MANUSCRIPT_SUFFIX = '.md'
ADVENTURE_ROOT = 'adventures/'

_DIRECTORY_ID_RE = re.compile(r'^[a-z0-9][a-z0-9_.-]*$')
_SLUG_STRIP_RE = re.compile(r'[^a-z0-9_.-]+')


@dataclass(frozen=True)
class CompileResult:
    """Outcome of one deterministic manuscript compile.

    ``files`` is the full project file map with ``adventures/**`` merged in and
    is only populated when ``ok`` is true; a failed compile never emits partial
    artifacts. ``compiled`` holds just the generated paths, for previews and
    diffs.
    """

    ok: bool
    files: dict[str, str] = field(default_factory=dict)
    compiled: dict[str, str] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    directories: dict[str, str] = field(default_factory=dict)  # path -> directory id
    references: list[dict] = field(default_factory=list)  # story-bible refs, per source path


def manuscript_paths(files: Mapping[str, str]) -> list[str]:
    """Return sorted manuscript source paths; other project files are ignored."""
    return sorted(
        path for path in files
        if path.startswith(MANUSCRIPT_PREFIX)
        and path.lower().endswith(MANUSCRIPT_SUFFIX)
    )


def is_manuscript_path(path: str) -> bool:
    """True only for ``manuscript/**/*.md``; every writer and reader enforces it."""
    normalized = str(path or '').replace('\\', '/').strip('/')
    return normalized.startswith(MANUSCRIPT_PREFIX) and normalized.lower().endswith(MANUSCRIPT_SUFFIX)


def manuscript_text_allowed(text: str) -> bool:
    """Manuscript text must not carry credential-like secrets."""
    from src.runtime_diagnostics import redact_runtime_log_text

    return redact_runtime_log_text(text) == text


def directory_id_for(path: str) -> str:
    """Derive a stable, canonical adventure directory id from a source path.

    ASCII stems are used verbatim; anything else (for example a Chinese
    chapter name) falls back to a content-independent hash of the path so the
    id stays stable across revisions and runs.
    """
    stem = PurePosixPath(path.replace('\\', '/')).stem.lower()
    slug = _SLUG_STRIP_RE.sub('-', stem.replace(' ', '-')).strip('-')
    if slug and _DIRECTORY_ID_RE.fullmatch(slug):
        return slug
    digest = hashlib.sha256(path.replace('\\', '/').encode('utf-8')).hexdigest()[:10]
    return f'ms-{digest}'


def compile_project(files: Mapping[str, str], *, locale: str = 'zh-CN') -> CompileResult:
    """Compile every manuscript file into ``adventures/<id>/`` package files.

    Pure and deterministic: the same sources always produce byte-identical
    output, which the build receipt's content hash relies on. Any failure
    aborts the whole compile instead of emitting a partially valid package.
    """
    sources = manuscript_paths(files)
    if not sources:
        return CompileResult(ok=True, files=dict(files))

    locale = _normalize_locale(locale)
    plugin = _plugin_metadata(files)
    plugin_id = str(plugin.get('id') or '').strip()
    source_ref = f"plugin:{plugin_id}" if plugin_id else 'creator:manuscript'
    version = str(plugin.get('version') or '1.0.0')

    compiled: dict[str, str] = {}
    errors: list[str] = []
    warnings: list[str] = []
    directories: dict[str, str] = {}
    owners: dict[str, str] = {}
    references: list[dict] = []
    seen_references: set[tuple] = set()

    for path in sources:
        directory = directory_id_for(path)
        if directory in owners:
            errors.append(
                f'{path}: 目录 id "{directory}" 与 {owners[directory]} 冲突，请重命名其中一个稿件')
            continue
        owners[directory] = path
        try:
            parsed = parse_script(
                str(files[path]).encode('utf-8'),
                f'{PurePosixPath(path).stem}.md',
                default_runtime_requirement(),
                locale,
            )
        except ValueError as exc:
            errors.append(f'{path}: {exc}')
            continue
        compiled_files = _retarget(
            parsed['files'], directory, source_ref, version, locale, plugin_id=plugin_id,
        )
        for relative, payload in compiled_files.items():
            compiled[f'{ADVENTURE_ROOT}{directory}/{relative}'] = payload
        directories[path] = directory
        warnings.extend(f'{path}: {warning}' for warning in parsed.get('warnings') or ())
        for reference in parsed.get('references') or ():
            if not isinstance(reference, dict):
                continue
            key = (path, reference.get('kind'), reference.get('id'))
            if key in seen_references:
                continue
            seen_references.add(key)
            references.append({'path': path, **{name: reference.get(name) for name in
                ('kind', 'id', 'source_kind', 'source_id')}})

    if errors:
        return CompileResult(ok=False, errors=errors, warnings=warnings, directories=directories,
                         references=references)

    if compiled and isinstance(files.get('plugin.json'), str):
        declared = _declare_packages(files['plugin.json'], sorted(set(directories.values())))
        if declared is not None:
            compiled['plugin.json'] = declared

    # The compiler owns only the directories it derived from manuscript
    # sources. Any other adventures/** entry is an author resource (an older
    # hand-authored pack, extra locales, custom entities) and must survive a
    # mixed project; stale artifacts under an owned directory are replaced.
    owned = set(directories.values())
    merged = {path: value for path, value in files.items()
              if not _under_compiled_adventure(path, owned)}
    merged.update(compiled)
    return CompileResult(ok=True, files=merged, compiled=compiled,
                         warnings=warnings, directories=directories, references=references)


from src.engine.language import SUPPORTED_LANGUAGES, normalize_language

_SUPPORTED_LOCALES = tuple(sorted(SUPPORTED_LANGUAGES))


def _normalize_locale(value: str) -> str:
    if not str(value or '').strip():
        return 'en'
    normalized = normalize_language(value)
    return normalized if normalized in SUPPORTED_LANGUAGES else 'en'


def _plugin_metadata(files: Mapping[str, str]) -> dict:
    raw = files.get('plugin.json')
    if not isinstance(raw, str) or not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


#: 编译器自己写出的文件名，按目录归属；同目录下的其它文件属于作者。
_GENERATED_IN_DIRECTORY = frozenset({'manifest.json', 'adventure.json'})
_LOCALE_GRAPH = re.compile(r'^locales/[^/]+/adventure\.json$')


def _under_compiled_adventure(path: str, owned: set[str]) -> bool:
    """True when this exact path is one the compiler (re)generates.

    Precise, not directory-wide: a mixed project may keep its own
    ``content/**`` and locale files inside a directory the compiler also owns;
    only the generated graph/manifest/locale-graph files are replaced.
    """
    if not path.startswith(ADVENTURE_ROOT):
        return False
    directory, _, tail = path[len(ADVENTURE_ROOT):].partition('/')
    if directory not in owned:
        return False
    return tail in _GENERATED_IN_DIRECTORY or bool(_LOCALE_GRAPH.match(tail))


def _declare_packages(raw: str, directories: list[str]) -> str | None:
    """Declare compiled adventure directories in the package manifest.

    Installers load declared-only packages; without this field the compiled
    pack validates but its adventure never loads. Returns None for an
    unreadable manifest so the normal validator reports the real error.
    """
    try:
        manifest = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(manifest, dict):
        return None
    declared = manifest.get('adventure_packages')
    kept = ([str(item).strip().rstrip('/') for item in declared
             if isinstance(item, str) and str(item).strip()]
            if isinstance(declared, list) else [])
    # Declarations are additive: the compiler appends its directories and never
    # drops a package the author already declared.
    manifest['adventure_packages'] = list(dict.fromkeys(
        [*kept, *(f'{ADVENTURE_ROOT}{directory}' for directory in directories)]
    ))
    return _dump(manifest)


def adventure_structure(result: CompileResult) -> list[dict]:
    """Chapter/scene/transition summary of each compiled adventure package.

    Derived from the compiled ``adventure.json`` artifacts themselves, so the
    structure a UI renders can never drift from what installs.
    """
    structure: list[dict] = []
    for source_path, directory in sorted(result.directories.items()):
        raw = result.compiled.get(f'{ADVENTURE_ROOT}{directory}/adventure.json')
        if not isinstance(raw, str):
            continue
        try:
            graph = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(graph, dict):
            continue
        chapters: list[dict] = []
        by_id: dict[str, dict] = {}
        for chapter in graph.get('chapters') or []:
            if not isinstance(chapter, dict):
                continue
            entry = {'id': str(chapter.get('id') or ''), 'name': str(chapter.get('name') or ''), 'scenes': []}
            chapters.append(entry)
            by_id.setdefault(entry['id'], entry)
        for node in graph.get('nodes') or []:
            if not isinstance(node, dict):
                continue
            scene = {
                'id': str(node.get('id') or ''),
                'name': str(node.get('name') or ''),
                'type': str(node.get('type') or 'scene'),
                'optional': bool(node.get('optional')),
                'transitions': [
                    {'to': str(transition.get('to'))} | {
                        key: str(transition[key])
                        for key in ('choice_id', 'choice_label') if transition.get(key)}
                    for transition in node.get('transitions') or []
                    if isinstance(transition, dict) and transition.get('to')
                ],
            }
            chapter = by_id.get(str(node.get('chapter_id') or ''))
            if chapter is None:
                # Keep unparented nodes visible instead of silently dropping them.
                chapter = {'id': '', 'name': '', 'scenes': []}
                chapters.append(chapter)
                by_id[''] = chapter
            chapter['scenes'].append(scene)
        structure.append({
            'path': source_path,
            'directory': directory,
            'title': str(graph.get('name') or ''),
            'start_node_ids': [item for item in graph.get('start_node_ids') or [] if isinstance(item, str)],
            'chapters': chapters,
        })
    return structure


def _retarget(files: Mapping[str, dict], directory: str, source_ref: str,
              version: str, locale: str, *, plugin_id: str = '') -> dict[str, str]:
    """Point one parsed adventure at this package's identity and locale."""
    graph = dict(files['adventure.json'])
    graph['id'] = directory
    graph['source_ref'] = source_ref
    manifest = dict(files['manifest.json'])
    plugin_slug = _SLUG_STRIP_RE.sub('-', str(plugin_id or '').strip().lower()).strip('.-_')
    manifest['adventure_id'] = (
        f'plugin:{plugin_slug}:{directory}' if plugin_slug else f'plugin:{directory}'
    )
    manifest['version'] = version
    manifest['default_locale'] = locale
    manifest['supported_locales'] = [locale]
    manifest['required_runtime'] = default_runtime_requirement()
    localized = dict(files[f'locales/{locale}/adventure.json'])
    localized['locale'] = locale
    localized['target'] = {'kind': 'adventure', 'id': directory}
    return {
        'manifest.json': _dump(manifest),
        'adventure.json': _dump(graph),
        f'locales/{locale}/adventure.json': _dump(localized),
    }


def _dump(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)