"""Private authoring workspace index over extract outputs (rule-neutral).

``Plan`` and the JSON/TXT files in an extract ``run_dir`` remain the readable
source of truth.  This module builds a disposable SQLite + FTS5 index at
``<workspace_root>/private/workspace.db`` (by default ``<run_dir>/private``)
for bounded lexical source search, image metadata listing and verifiable
evidence citations.

Hard guarantees:

* Consumes ``source_index.json``, ``pages/page_*.txt`` and ``media_manifest.json``
  produced by the extractor without mutating or re-parsing any source PDF.
* Never accepts caller SQL or raw FTS5 ``MATCH`` expressions.  All reads and
  writes use fixed parameterized statements behind typed functions; read APIs
  open the database in ``mode=ro``.
* Never reads image pixels or guesses image content.  Image rows come solely
  from ``media_manifest.json`` metadata plus on-disk presence and sha256 checks.
* Build summaries contain only counts, digests and the private database path
  (no excerpts, headings or source filenames), so they carry no source secrets
  into summary/report payloads.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

WORKSPACE_SCHEMA_VERSION = 1
WORKSPACE_DB_RELATIVE = Path("private") / "workspace.db"

_MAX_BLOCK_CHARS = 1200
_MAX_HEADING_CHARS = 120
_MAX_QUERY_CHARS = 500
_MAX_QUERY_TERMS = 12
_MAX_LIMIT = 100
_FTS_MIN_TERM = 3

_EVIDENCE_KEYS = frozenset({
    "source_sha256",
    "page",
    "block_id",
    "char_start",
    "char_end",
    "quote_sha256",
})

_ASCII_HEADING_RE = re.compile(r"^[A-Z][A-Za-z '’-]{2,59}$")
_NUMBERED_HEADING_RE = re.compile(r"^[0-9]{1,2}\.\s+\S.{0,100}$")
_TERM_CLEAN_RE = re.compile(r'["*\x00-\x1f]')

_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS blocks (
        rowid INTEGER PRIMARY KEY,
        block_id TEXT NOT NULL UNIQUE,
        page INTEGER NOT NULL,
        block_index INTEGER NOT NULL,
        char_start INTEGER NOT NULL,
        char_end INTEGER NOT NULL,
        heading TEXT NOT NULL,
        text TEXT NOT NULL,
        text_sha256 TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_blocks_page ON blocks(page)",
    """
    CREATE TABLE IF NOT EXISTS pages (
        page INTEGER PRIMARY KEY,
        text_path TEXT NOT NULL,
        text_chars INTEGER NOT NULL
    )
    """,
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS blocks_fts USING fts5(
        heading, text,
        content='blocks', content_rowid='rowid',
        tokenize='trigram'
    )
    """,
    """
    CREATE TRIGGER IF NOT EXISTS blocks_ai AFTER INSERT ON blocks BEGIN
        INSERT INTO blocks_fts(rowid, heading, text)
        VALUES (new.rowid, new.heading, new.text);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS blocks_ad AFTER DELETE ON blocks BEGIN
        INSERT INTO blocks_fts(blocks_fts, rowid, heading, text)
        VALUES ('delete', old.rowid, old.heading, old.text);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS blocks_au AFTER UPDATE ON blocks BEGIN
        INSERT INTO blocks_fts(blocks_fts, rowid, heading, text)
        VALUES ('delete', old.rowid, old.heading, old.text);
        INSERT INTO blocks_fts(rowid, heading, text)
        VALUES (new.rowid, new.heading, new.text);
    END
    """,
    """
    CREATE TABLE IF NOT EXISTS assets (
        asset_id TEXT PRIMARY KEY,
        file TEXT NOT NULL,
        source_page INTEGER NOT NULL,
        kind TEXT NOT NULL,
        bytes INTEGER,
        width INTEGER,
        height INTEGER,
        sha256 TEXT NOT NULL,
        bbox_json TEXT NOT NULL,
        purpose TEXT NOT NULL,
        annotation TEXT NOT NULL,
        present INTEGER NOT NULL,
        digest_verified INTEGER NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_assets_page ON assets(source_page)",
)

_SCHEMA_FINGERPRINT = hashlib.sha256(
    "\n".join(" ".join(stmt.split()) for stmt in _SCHEMA_STATEMENTS).encode("utf-8"),
).hexdigest()


class WorkspaceError(ValueError):
    """Typed workspace failure carrying a stable snake_case ``code``."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = str(code)
        super().__init__(f"{self.code}: {detail}" if detail else self.code)


def workspace_db_path(workspace_root: str | Path) -> Path:
    """Canonical private database path for ``workspace_root``.

    Resolves parent directories but keeps the leaf name unresolved so a
    symlink planted at ``workspace.db`` stays visible to ``is_symlink`` checks.
    """

    parent = (Path(workspace_root).resolve() / WORKSPACE_DB_RELATIVE.parent).resolve()
    return parent / WORKSPACE_DB_RELATIVE.name


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _canonical_digest(payload: Any) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return _sha256_text(raw)


def _load_json_object(path: Path, *, missing_code: str, invalid_code: str) -> dict[str, Any]:
    if not path.is_file():
        raise WorkspaceError(missing_code, path.name)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkspaceError(invalid_code, path.name) from exc
    if not isinstance(data, dict):
        raise WorkspaceError(invalid_code, f"{path.name} must be a JSON object")
    return data


def _safe_child_path(run_root: Path, relative: Any, *, must_be_file: bool) -> Path:
    if not isinstance(relative, str) or not relative.strip():
        raise WorkspaceError("unsafe_path", "empty relative path")
    rel = Path(relative)
    if rel.is_absolute() or rel.drive or ".." in rel.parts:
        raise WorkspaceError("unsafe_path", relative)
    resolved = (run_root / rel).resolve()
    if not resolved.is_relative_to(run_root):
        raise WorkspaceError("unsafe_path", relative)
    if must_be_file and not resolved.is_file():
        raise WorkspaceError("page_text_missing" if "pages" in rel.parts else "media_file_missing", relative)
    return resolved


def _assert_workspace_root(run_root: Path, workspace_root: Path) -> None:
    forbidden_dirs = (
        (run_root / "build").resolve(),
        (run_root / "pages").resolve(),
        (run_root / "media").resolve(),
        (run_root / "dist").resolve(),
    )
    for base in forbidden_dirs:
        if workspace_root == base or workspace_root.is_relative_to(base):
            raise WorkspaceError("workspace_root_unsafe", str(workspace_root))
    for candidate in (workspace_root, workspace_root / "private"):
        if (candidate / "plugin.json").is_file() or (candidate / "adventure.json").is_file():
            raise WorkspaceError("db_inside_package", str(candidate))


def _segment_page_blocks(page: int, text: str, candidate_headings: Sequence[Any]) -> list[dict[str, Any]]:
    """Split page text into deterministic blocks with exact page offsets.

    Every emitted block satisfies ``page_text[char_start:char_end] == text`` and
    never exceeds ``_MAX_BLOCK_CHARS`` characters.
    """

    headings_set = {str(h).strip() for h in candidate_headings if str(h or "").strip()}
    spans: list[tuple[int, int]] = []
    pos = 0
    cur_start: int | None = None
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped:
            if cur_start is None:
                cur_start = pos
            cur_end = pos + len(line)
        elif cur_start is not None:
            spans.append((cur_start, cur_end))
            cur_start = None
        pos += len(line)
    if cur_start is not None:
        spans.append((cur_start, pos))

    pieces: list[tuple[int, int]] = []
    for start, end in spans:
        chunk_start = start
        while end - chunk_start > _MAX_BLOCK_CHARS:
            cut = chunk_start + _MAX_BLOCK_CHARS
            # Prefer breaking at the last newline inside the window.
            newline_at = text.rfind("\n", chunk_start + _MAX_BLOCK_CHARS // 2, cut)
            if newline_at > chunk_start:
                cut = newline_at + 1
            pieces.append((chunk_start, cut))
            chunk_start = cut
        if end > chunk_start:
            pieces.append((chunk_start, end))

    blocks: list[dict[str, Any]] = []
    current_heading = ""
    for index, (raw_start, raw_end) in enumerate(pieces, start=1):
        start = raw_start
        end = raw_end
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if start >= end:
            continue
        snippet = text[start:end]
        first_line = snippet.splitlines()[0].strip()
        single_line = "\n" not in snippet and len(snippet) <= _MAX_HEADING_CHARS
        if first_line in headings_set or (single_line and (
            _ASCII_HEADING_RE.fullmatch(first_line) or _NUMBERED_HEADING_RE.fullmatch(first_line)
        )):
            current_heading = first_line[:_MAX_HEADING_CHARS]
        block_id = f"p{page:03d}_b{index:03d}"
        blocks.append({
            "block_id": block_id,
            "page": page,
            "block_index": len(blocks) + 1,
            "char_start": start,
            "char_end": end,
            "heading": current_heading,
            "text": snippet,
            "text_sha256": _sha256_text(snippet),
        })
    return blocks


@contextmanager
def _connect_rw(db_path: Path) -> Iterator[sqlite3.Connection]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn: sqlite3.Connection | None = None
    try:
        try:
            conn = sqlite3.connect(str(db_path), timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = DELETE")
        except sqlite3.DatabaseError as exc:
            raise WorkspaceError("workspace_db_corrupt", str(db_path.name)) from exc
        yield conn
    finally:
        if conn is not None:
            conn.close()


@contextmanager
def _connect_ro(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    path = Path(db_path)
    if path.is_symlink():
        raise WorkspaceError("unsafe_path", "database must not be a symlink")
    resolved = path.resolve()
    if resolved.suffix.lower() != ".db" or not resolved.is_file():
        raise WorkspaceError("workspace_db_missing", str(resolved))
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True, timeout=15.0)
        conn.row_factory = sqlite3.Row
        yield conn
    except sqlite3.DatabaseError as exc:
        raise WorkspaceError("workspace_db_corrupt", str(resolved.name)) from exc
    finally:
        if conn is not None:
            conn.close()


def _create_schema(conn: sqlite3.Connection) -> None:
    for stmt in _SCHEMA_STATEMENTS:
        conn.execute(stmt)


def _read_meta(conn: sqlite3.Connection) -> dict[str, str]:
    try:
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
    except sqlite3.OperationalError:
        return {}
    return {str(row["key"]): str(row["value"]) for row in rows}


def _read_annotations(conn: sqlite3.Connection) -> dict[tuple[str, str], str]:
    try:
        rows = conn.execute("SELECT asset_id, sha256, annotation FROM assets").fetchall()
    except sqlite3.OperationalError:
        return {}
    result: dict[tuple[str, str], str] = {}
    for row in rows:
        annotation = str(row["annotation"] or "")
        if annotation:
            result[(str(row["asset_id"]), str(row["sha256"]))] = annotation
    return result


def _compute_index_digest(conn: sqlite3.Connection) -> str:
    block_rows = conn.execute(
        "SELECT block_id, page, block_index, char_start, char_end, heading, text_sha256 "
        "FROM blocks ORDER BY page, block_index",
    ).fetchall()
    asset_rows = conn.execute(
        "SELECT asset_id, file, source_page, kind, bytes, width, height, sha256, purpose "
        "FROM assets ORDER BY asset_id",
    ).fetchall()
    payload = {
        "blocks": [list(row) for row in block_rows],
        "assets": [list(row) for row in asset_rows],
    }
    return _canonical_digest(payload)


def _read_source_pages(
    run_root: Path, index: Mapping[str, Any],
) -> tuple[str, list[dict[str, Any]], list[tuple[Any, ...]], list[tuple[int, str, int]]]:
    files = index.get("files")
    if not isinstance(files, list) or not files or not isinstance(files[0], dict):
        raise WorkspaceError("source_index_invalid", "missing files[0]")
    source_sha256 = str(files[0].get("sha256") or "").strip()
    if len(source_sha256) != 64:
        raise WorkspaceError("source_index_invalid", "files[0].sha256 invalid")
    raw_pages = index.get("pages")
    if not isinstance(raw_pages, list):
        raise WorkspaceError("source_index_invalid", "pages must be a list")

    page_numbers: set[int] = set()
    pages_meta: list[dict[str, Any]] = []
    block_rows: list[tuple[Any, ...]] = []
    pages_for_db: list[tuple[int, str, int]] = []
    for entry in raw_pages:
        if not isinstance(entry, dict):
            raise WorkspaceError("source_index_invalid", "page entry must be an object")
        page = entry.get("pdf_page")
        if isinstance(page, bool) or not isinstance(page, int) or page < 1 or page in page_numbers:
            raise WorkspaceError("source_index_invalid", "pdf_page must be unique positive int")
        page_numbers.add(page)
        text_path = _safe_child_path(run_root, entry.get("text_path"), must_be_file=True)
        try:
            text = text_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise WorkspaceError("page_text_invalid", str(entry.get("text_path"))) from exc
        rel_posix = text_path.relative_to(run_root).as_posix()
        text_sha = _sha256_text(text)
        headings = entry.get("candidate_headings")
        heading_list = list(headings) if isinstance(headings, list) else []
        pages_meta.append({"page": page, "sha256": text_sha, "headings": heading_list})
        blocks = _segment_page_blocks(page, text, heading_list)
        for blk in blocks:
            block_rows.append((
                blk["block_id"], blk["page"], blk["block_index"],
                blk["char_start"], blk["char_end"], blk["heading"],
                blk["text"], blk["text_sha256"],
            ))
        stripped = text.strip()
        pages_for_db.append((page, rel_posix, len(stripped)))

    pages_meta.sort(key=lambda item: item["page"])
    block_rows.sort(key=lambda row: (int(row[1]), int(row[2])))
    pages_for_db.sort(key=lambda row: row[0])
    return source_sha256, pages_meta, block_rows, pages_for_db


def _read_source_assets(run_root: Path) -> tuple[list[tuple[Any, ...]], list[dict[str, Any]]]:
    manifest_path = run_root / "media_manifest.json"
    if not manifest_path.exists():
        return [], []
    manifest = _load_json_object(
        manifest_path, missing_code="media_manifest_missing", invalid_code="media_manifest_invalid",
    )
    raw_assets = manifest.get("assets")
    if not isinstance(raw_assets, list):
        raise WorkspaceError("media_manifest_invalid", "assets must be a list")

    seen: set[str] = set()
    rows: list[tuple[Any, ...]] = []
    digest_payload: list[dict[str, Any]] = []
    for item in raw_assets:
        if not isinstance(item, dict):
            raise WorkspaceError("media_manifest_invalid", "asset entry must be an object")
        asset_id = str(item.get("asset_id") or "").strip()
        if not asset_id or asset_id in seen:
            raise WorkspaceError("media_manifest_invalid", "asset_id missing or duplicated")
        seen.add(asset_id)
        source_page = item.get("source_page")
        if isinstance(source_page, bool) or not isinstance(source_page, int) or source_page < 1:
            raise WorkspaceError("media_manifest_invalid", f"asset {asset_id} has invalid source_page")
        rel_file = item.get("file")
        file_path = _safe_child_path(run_root, rel_file, must_be_file=False)
        rel_posix = file_path.relative_to(run_root).as_posix()
        present = file_path.is_file()
        expected_sha = str(item.get("sha256") or "")
        actual_sha = _sha256_file(file_path) if present else ""
        declared_digest_ok = len(expected_sha) == 64
        sha_for_row = expected_sha if declared_digest_ok else actual_sha
        digest_verified = bool(present and declared_digest_ok and actual_sha == expected_sha)
        bbox = item.get("bbox")
        bbox_json = json.dumps(bbox, ensure_ascii=False) if isinstance(bbox, list) else ""

        def _opt_int(key: str) -> int | None:
            value = item.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                return None
            return value

        kind = str(item.get("kind") or "unknown")[:64]
        purpose = str(item.get("purpose") or "")[:2000]
        rows.append((
            asset_id, rel_posix, source_page, kind, _opt_int("bytes"),
            _opt_int("width"), _opt_int("height"), sha_for_row, bbox_json,
            purpose, present, digest_verified,
        ))
        digest_payload.append({
            "asset_id": asset_id, "file": rel_posix, "source_page": source_page,
            "kind": kind, "purpose": purpose, "sha256": sha_for_row,
            "bytes": _opt_int("bytes"), "width": _opt_int("width"), "height": _opt_int("height"),
            "bbox": bbox if isinstance(bbox, list) else None,
            "present": present, "actual_sha256": actual_sha,
        })
    rows.sort(key=lambda row: str(row[0]))
    digest_payload.sort(key=lambda item: item["asset_id"])
    return rows, digest_payload


def _summary(db_path: Path, rebuilt: bool, conn: sqlite3.Connection) -> dict[str, Any]:
    counts = {
        name: int(conn.execute(f"SELECT COUNT(*) AS n FROM {name}").fetchone()["n"])
        for name in ("pages", "blocks", "assets")
    }
    meta = _read_meta(conn)
    index_digest = meta.get("index_digest") or _compute_index_digest(conn)
    input_digest = meta.get("input_digest") or ""
    return {
        "ok": True,
        "private": True,
        "rebuilt": rebuilt,
        "db_path": str(db_path),
        "pages": counts["pages"],
        "blocks": counts["blocks"],
        "assets": counts["assets"],
        "input_digest": input_digest,
        "index_digest": index_digest,
    }


@contextmanager
def workspace_writer(db_path: Path) -> Iterator[None]:
    """Serialize writers across processes on a stable sibling of the replaced DB."""
    lock_path = db_path.with_suffix(".lock")
    if lock_path.is_symlink():
        raise WorkspaceError("unsafe_path", lock_path.name)
    with _connect_rw(lock_path) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise WorkspaceError("workspace_busy", db_path.name) from exc
        try:
            yield
        finally:
            conn.rollback()


def build_workspace_index(
    run_dir: str | Path,
    *,
    workspace_root: str | Path | None = None,
) -> dict[str, Any]:
    """Build or incrementally no-op refresh the private index for ``run_dir``.

    Re-runs are idempotent: when the extract inputs' ``input_digest`` and schema
    fingerprint match, nothing is written (``rebuilt=False``).  When inputs
    change, a fresh schema and rows are written to a sibling temporary database
    and atomically swapped into place; prior asset annotations for unchanged
    ``(asset_id, sha256)`` survive and no schema DDL runs outside a fresh file.
    """

    run_root = Path(run_dir).resolve()
    if not run_root.is_dir():
        raise WorkspaceError("run_dir_missing", str(run_root))
    ws_root = Path(workspace_root).resolve() if workspace_root is not None else run_root
    if ws_root == run_root / "build" or ws_root.is_relative_to((run_root / "build").resolve()):
        raise WorkspaceError("workspace_root_unsafe", str(ws_root))
    _assert_workspace_root(run_root, ws_root)

    db_path = workspace_db_path(ws_root)
    if db_path.is_symlink():
        raise WorkspaceError("unsafe_path", "database path must not be a symlink")
    if db_path.suffix.lower() != ".db":
        raise WorkspaceError("db_suffix_invalid", str(db_path))

    with workspace_writer(db_path):
        return _rebuild_locked(run_root, db_path)


def _rebuild_locked(run_root: Path, db_path: Path) -> dict[str, Any]:
    index = _load_json_object(
        run_root / "source_index.json",
        missing_code="source_index_missing",
        invalid_code="source_index_invalid",
    )
    source_sha256, pages_meta, block_rows, page_rows = _read_source_pages(run_root, index)
    asset_rows, asset_digest_payload = _read_source_assets(run_root)
    input_digest = _canonical_digest({
        "schema_version": WORKSPACE_SCHEMA_VERSION,
        "source_sha256": source_sha256,
        "pages": pages_meta,
        "assets": asset_digest_payload,
    })

    with _connect_rw(db_path) as conn:
        meta = _read_meta(conn)
        try:
            fts_count = int(conn.execute("SELECT COUNT(*) AS n FROM blocks_fts").fetchone()["n"])
            block_count = int(conn.execute("SELECT COUNT(*) AS n FROM blocks").fetchone()["n"])
            counts_ok = fts_count == block_count and bool(meta)
        except sqlite3.OperationalError:
            counts_ok = False

        if (
            meta.get("schema_fingerprint") == _SCHEMA_FINGERPRINT
            and meta.get("input_digest") == input_digest
            and "index_digest" in meta
            and counts_ok
        ):
            return _summary(db_path, False, conn)

        annotations = _read_annotations(conn)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".workspace-rebuild-", suffix=".db", dir=db_path.parent)
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        with _connect_rw(tmp_path) as rebuild_conn:
            _create_schema(rebuild_conn)
            with rebuild_conn:
                if asset_rows:
                    rebuild_conn.executemany(
                        "INSERT INTO assets("
                        "asset_id, file, source_page, kind, bytes, width, height, sha256, bbox_json, "
                        "purpose, annotation, present, digest_verified"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        [
                            (
                                row[0], row[1], row[2], row[3], row[4], row[5], row[6],
                                row[7], row[8], row[9],
                                annotations.get((str(row[0]), str(row[7])), str(row[9] or "")),
                                row[10], row[11],
                            )
                            for row in asset_rows
                        ],
                    )
                if page_rows:
                    rebuild_conn.executemany(
                        "INSERT INTO pages(page, text_path, text_chars) VALUES (?, ?, ?)",
                        page_rows,
                    )
                if block_rows:
                    rebuild_conn.executemany(
                        "INSERT INTO blocks("
                        "block_id, page, block_index, char_start, char_end, heading, text, text_sha256"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        block_rows,
                    )
                index_digest = _compute_index_digest(rebuild_conn)
                for key, value in (
                    ("schema_version", str(WORKSPACE_SCHEMA_VERSION)),
                    ("schema_fingerprint", _SCHEMA_FINGERPRINT),
                    ("input_digest", input_digest),
                    ("source_sha256", source_sha256),
                    ("index_digest", index_digest),
                ):
                    rebuild_conn.execute(
                        "INSERT INTO meta(key, value) VALUES(?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                        (key, value),
                    )
            summary = _summary(db_path, True, rebuild_conn)
            summary["index_digest"] = index_digest
        try:
            os.replace(tmp_path, db_path)
        except OSError as exc:
            raise WorkspaceError("workspace_swap_failed", str(db_path.name)) from exc
        return summary
    finally:
        tmp_path.unlink(missing_ok=True)


def workspace_digest(db_path: str | Path) -> str:
    """Logical content digest of blocks and image metadata (no annotations)."""

    with _connect_ro(db_path) as conn:
        return _compute_index_digest(conn)


def _require_int(value: Any, code: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise WorkspaceError(code, str(value))
    return value


def _row_to_evidence(row: Mapping[str, Any], source_sha256: str) -> dict[str, Any]:
    return {
        "source_sha256": source_sha256,
        "page": int(row["page"]),
        "block_id": str(row["block_id"]),
        "char_start": int(row["char_start"]),
        "char_end": int(row["char_end"]),
        "quote_sha256": str(row["text_sha256"]),
    }


def _db_source_sha256(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM meta WHERE key='source_sha256'").fetchone()
    if row is None:
        raise WorkspaceError("workspace_db_missing", "uninitialized meta table")
    return str(row["value"])


def resolve_evidence(db_path: str | Path, evidence: Mapping[str, Any]) -> dict[str, Any]:
    """Resolve a typed evidence reference to its exact source quote (GM-only).

    Fails closed on extra/missing keys, wrong types, source mismatch or stale
    offsets/digests after the source text or index has changed.
    """

    if not isinstance(evidence, Mapping) or set(evidence.keys()) != _EVIDENCE_KEYS:
        raise WorkspaceError("invalid_evidence_ref", "unexpected or missing evidence keys")
    source_sha256 = evidence["source_sha256"]
    block_id = evidence["block_id"]
    quote_sha256 = evidence["quote_sha256"]
    if not all(isinstance(v, str) and v for v in (source_sha256, block_id, quote_sha256)):
        raise WorkspaceError("invalid_evidence_ref", "string fields must be non-empty strings")
    page = _require_int(evidence["page"], "invalid_evidence_ref", minimum=1)
    char_start = _require_int(evidence["char_start"], "invalid_evidence_ref", minimum=0)
    char_end = _require_int(evidence["char_end"], "invalid_evidence_ref", minimum=1)
    if char_end <= char_start:
        raise WorkspaceError("invalid_evidence_ref", "char_end must exceed char_start")

    with _connect_ro(db_path) as conn:
        if _db_source_sha256(conn) != source_sha256:
            raise WorkspaceError("evidence_stale", "source sha256 mismatch")
        row = conn.execute(
            "SELECT block_id, page, char_start, char_end, heading, text, text_sha256 "
            "FROM blocks WHERE block_id = ?",
            (block_id,),
        ).fetchone()
        if row is None:
            raise WorkspaceError("evidence_not_found", str(block_id))
        text = str(row["text"])
        if (
            int(row["page"]) != page
            or int(row["char_start"]) != char_start
            or int(row["char_end"]) != char_end
            or str(row["text_sha256"]) != quote_sha256
            or _sha256_text(text) != quote_sha256
        ):
            raise WorkspaceError("evidence_stale", str(block_id))
        return {
            "ok": True,
            "evidence": dict(evidence),
            "page": page,
            "heading": str(row["heading"]),
            "text": text,
        }


def _clean_query_terms(query: str) -> list[str]:
    if not isinstance(query, str) or not query.strip() or len(query) > _MAX_QUERY_CHARS:
        raise WorkspaceError("query_invalid", "query must be 1..500 characters")
    terms: list[str] = []
    for token in query.split():
        cleaned = _TERM_CLEAN_RE.sub("", token).strip("():")
        if cleaned:
            terms.append(cleaned)
    if not terms or len(terms) > _MAX_QUERY_TERMS:
        raise WorkspaceError("query_invalid", "query must yield 1..12 lexical terms")
    return terms


def _like_pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_blocks(
    db_path: str | Path,
    query: str,
    *,
    page_from: int | None = None,
    page_to: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> dict[str, Any]:
    """Typed bounded lexical search returning blocks plus evidence refs.

    Returned ``text`` is source text for author/GM use only; never copy items
    into ``report.json``.  Terms >=3 chars run through escaped FTS5 trigram
    phrase matching; shorter terms (e.g. 2-char CJK words) use parameterized
    ``LIKE`` so short Chinese queries still match deterministically.
    """

    terms = _clean_query_terms(query)
    limit_val = _require_int(limit, "limit_invalid", minimum=1)
    if limit_val > _MAX_LIMIT:
        raise WorkspaceError("limit_invalid", f"limit must be <= {_MAX_LIMIT}")
    offset_val = _require_int(offset, "offset_invalid", minimum=0)
    pf: int | None = None
    pt: int | None = None
    if page_from is not None:
        pf = _require_int(page_from, "filter_invalid", minimum=1)
    if page_to is not None:
        pt = _require_int(page_to, "filter_invalid", minimum=1)
    if pf is not None and pt is not None and pf > pt:
        raise WorkspaceError("filter_invalid", "page_from exceeds page_to")

    long_terms = [t for t in terms if len(t) >= _FTS_MIN_TERM]
    short_terms = [t for t in terms if len(t) < _FTS_MIN_TERM]

    from_clause = "FROM blocks"
    where: list[str] = []
    params: list[Any] = []
    if long_terms:
        from_clause += " JOIN blocks_fts ON blocks_fts.rowid = blocks.rowid"
        match_expr = " AND ".join(f'"{t}"' for t in long_terms)
        where.append("blocks_fts MATCH ?")
        params.append(match_expr)
    for short in short_terms:
        where.append("blocks.text LIKE ? ESCAPE '\\'")
        params.append(_like_pattern(short))
    if pf is not None:
        where.append("blocks.page >= ?")
        params.append(pf)
    if pt is not None:
        where.append("blocks.page <= ?")
        params.append(pt)
    where_sql = f" WHERE {' AND '.join(where)}" if where else ""
    order_sql = (
        " ORDER BY bm25(blocks_fts, 2.0, 1.0), blocks.page, blocks.block_index"
        if long_terms
        else " ORDER BY blocks.page, blocks.block_index"
    )

    with _connect_ro(db_path) as conn:
        source_sha256 = _db_source_sha256(conn)
        try:
            total = int(conn.execute(
                f"SELECT COUNT(*) AS n {from_clause}{where_sql}", params,
            ).fetchone()["n"])
            rows = conn.execute(
                "SELECT blocks.block_id, blocks.page, blocks.char_start, blocks.char_end, "
                f"blocks.heading, blocks.text, blocks.text_sha256 {from_clause}{where_sql}"
                f"{order_sql} LIMIT ? OFFSET ?",
                [*params, limit_val, offset_val],
            ).fetchall()
        except sqlite3.OperationalError as exc:
            raise WorkspaceError("query_invalid", "query could not be evaluated") from exc
        items = [
            {
                "evidence": _row_to_evidence(row, source_sha256),
                "page": int(row["page"]),
                "heading": str(row["heading"]),
                "text": str(row["text"]),
            }
            for row in rows
        ]
    return {
        "ok": True,
        "total": total,
        "limit": limit_val,
        "offset": offset_val,
        "items": items,
    }


def list_assets(db_path: str | Path, *, source_page: int | None = None) -> dict[str, Any]:
    """List indexed image metadata and annotations without reading pixels."""

    sp: int | None = None
    if source_page is not None:
        sp = _require_int(source_page, "filter_invalid", minimum=1)
    sql = (
        "SELECT asset_id, file, source_page, kind, bytes, width, height, sha256, "
        "bbox_json, purpose, annotation, present, digest_verified FROM assets"
    )
    params: list[Any] = []
    if sp is not None:
        sql += " WHERE source_page = ?"
        params.append(sp)
    sql += " ORDER BY source_page, asset_id"
    with _connect_ro(db_path) as conn:
        try:
            rows = conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError as exc:
            raise WorkspaceError("workspace_db_corrupt", "assets table unreadable") from exc
        assets: list[dict[str, Any]] = []
        for row in rows:
            bbox = None
            if str(row["bbox_json"]):
                try:
                    bbox = json.loads(str(row["bbox_json"]))
                except json.JSONDecodeError:
                    bbox = None
            assets.append({
                "asset_id": str(row["asset_id"]),
                "file": str(row["file"]),
                "source_page": int(row["source_page"]),
                "kind": str(row["kind"]),
                "bytes": row["bytes"],
                "width": row["width"],
                "height": row["height"],
                "sha256": str(row["sha256"]),
                "bbox": bbox,
                "purpose": str(row["purpose"]),
                "annotation": str(row["annotation"]),
                "present": bool(row["present"]),
                "digest_verified": bool(row["digest_verified"]),
            })
    return {"ok": True, "total": len(assets), "assets": assets}


__all__ = [
    "WORKSPACE_DB_RELATIVE",
    "WORKSPACE_SCHEMA_VERSION",
    "WorkspaceError",
    "build_workspace_index",
    "list_assets",
    "resolve_evidence",
    "search_blocks",
    "workspace_db_path",
    "workspace_digest",
]
