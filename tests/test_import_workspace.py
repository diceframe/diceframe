"""Tests for the rule-neutral private authoring workspace index (T10 PR-1)."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path

import pytest
from PIL import Image

import src.content_modules.import_workspace as ws
from scripts.package_plugin import make_zip
from tools.df_import import cli
from tools.df_import.extract import extract
from tools.df_import.report import scan_report_payload

from df_import_fixture import sample_plan


def _pdf_bytes(pages: list[str]) -> bytes:
    n = len(pages)
    font_id = 3 + 2 * n
    objs: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: f"<< /Type /Pages /Kids [{' '.join(f'{3 + 2 * i} 0 R' for i in range(n))}] /Count {n} >>".encode(),
        font_id: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    for i, txt in enumerate(pages):
        pid, cid = 3 + 2 * i, 4 + 2 * i
        objs[pid] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {cid} 0 R >>"
        ).encode()
        parts = ["BT /F1 12 Tf 72 720 Td"]
        for j, line in enumerate(txt.split("\n")):
            esc = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            if j:
                parts.append("0 -18 Td")
            parts.append(f"({esc}) Tj")
        parts.append("ET")
        stream = " ".join(parts).encode("latin-1")
        objs[cid] = b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"

    max_id = max(objs)
    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for num in sorted(objs):
        offsets[num] = len(buf)
        buf += f"{num} 0 obj\n".encode() + objs[num] + b"\nendobj\n"
    xref_pos = len(buf)
    buf += f"xref\n0 {max_id + 1}\n0000000000 65535 f \n".encode()
    for num in range(1, max_id + 1):
        buf += f"{offsets[num]:010d} 00000 n \n".encode()
    buf += f"trailer\n<< /Size {max_id + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    return bytes(buf)


def _png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (32, 24)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, color).save(out, format="PNG")
    return out.getvalue()


def _extracted_run(tmp_path: Path, *, with_media: bool = True) -> Path:
    pdf_path = tmp_path / "chapter.pdf"
    pdf_path.write_bytes(_pdf_bytes([
        "Chapter 1 Harbor Watch\n\nThe lantern district hides a smuggler pier.",
        "Chapter 2 Sunken Cellar\n\nThe cellar rats hoard silver behind the oak barrel.",
        "",  # deliberately blank page to prove pages count != non-empty pages
    ]))
    run_dir = tmp_path / "run"
    result = extract(pdf_path, run_dir)
    assert result["ok"] is True, result
    if with_media:
        png = _png_bytes((20, 80, 140))
        (run_dir / "media" / "p01_1.png").write_bytes(png)
        manifest = json.loads((run_dir / "media_manifest.json").read_text(encoding="utf-8"))
        manifest["assets"].append({
            "asset_id": "p01_map",
            "file": "media/p01_1.png",
            "source_page": 1,
            "kind": "unknown",
            "bytes": len(png),
            "width": 32,
            "height": 24,
            "original_name": "p01_map.png",
            "sha256": hashlib.sha256(png).hexdigest(),
            "bbox": None,
            "purpose": "harbor battle map",
        })
        (run_dir / "media_manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n",
        )
    return run_dir


def _table_count(run_dir: Path, table: str) -> int:
    db_path = ws.workspace_db_path(run_dir)
    conn = sqlite3.connect(str(db_path))
    try:
        row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
        return int(row[0])
    finally:
        conn.close()


def _expect_code(code: str, fn, *args, **kwargs) -> ws.WorkspaceError:
    with pytest.raises(ws.WorkspaceError) as exc_info:
        fn(*args, **kwargs)
    assert exc_info.value.code == code, f"expected {code}, got {exc_info.value.code}: {exc_info.value}"
    return exc_info.value


def test_extract_then_index_builds_all_rows_and_is_idempotent(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path)
    pages_before = (run_dir / "pages" / "page_001.txt").read_bytes()
    index_before = (run_dir / "source_index.json").read_bytes()

    first = ws.build_workspace_index(run_dir)
    assert first["ok"] is True and first["private"] is True and first["rebuilt"] is True
    assert first["pages"] == 3  # includes blank page 3
    assert first["assets"] == 1 and first["blocks"] == 2
    db_path = Path(first["db_path"])
    assert db_path == ws.workspace_db_path(run_dir)
    assert db_path.is_file()
    assert not db_path.with_suffix(".db-wal").exists()
    assert not db_path.with_suffix(".db-shm").exists()
    assert _table_count(run_dir, "blocks_fts") == first["blocks"]

    mtime_before = db_path.stat().st_mtime_ns
    second = ws.build_workspace_index(run_dir)
    assert second["rebuilt"] is False
    assert second["index_digest"] == first["index_digest"]
    assert second["input_digest"] == first["input_digest"]
    assert ws.workspace_digest(db_path) == first["index_digest"]
    assert db_path.stat().st_mtime_ns == mtime_before
    assert (run_dir / "pages" / "page_001.txt").read_bytes() == pages_before
    assert (run_dir / "source_index.json").read_bytes() == index_before

    assets = ws.list_assets(db_path)
    assert assets["total"] == 1
    entry = assets["assets"][0]
    assert entry["asset_id"] == "p01_map" and entry["present"] and entry["digest_verified"]
    assert entry["width"] == 32 and entry["height"] == 24
    assert entry["annotation"] == "harbor battle map"
    by_page = ws.list_assets(db_path, source_page=1)
    assert by_page["total"] == 1 and ws.list_assets(db_path, source_page=2)["total"] == 0


def test_search_blocks_handles_english_cjk_short_terms_and_filters(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path)
    # Append a Chinese paragraph to page 2 so CJK search is exercised on real index path.
    page2 = run_dir / "pages" / "page_002.txt"
    page2.write_text(
        page2.read_text(encoding="utf-8") + "\n\n地窖老鼠在木桶后面藏匿银币。\n",
        encoding="utf-8",
        newline="\n",
    )
    summary = ws.build_workspace_index(run_dir)
    db_path = Path(summary["db_path"])

    hits = ws.search_blocks(db_path, "silver barrel")
    assert hits["total"] == 1 and hits["items"][0]["page"] == 2
    assert "silver" in hits["items"][0]["text"]
    assert hits["items"][0]["evidence"]["block_id"].startswith("p002_b")

    # Multi-term search is AND across terms regardless of order; all terms must hit.
    assert ws.search_blocks(db_path, "barrel silver")["total"] == 1
    assert ws.search_blocks(db_path, "barrel nonexistenttoken")["total"] == 0
    assert ws.search_blocks(db_path, "silver barrel", page_from=2, page_to=2)["total"] == 1
    assert ws.search_blocks(db_path, "silver barrel", page_from=1, page_to=1)["total"] == 0

    # CJK: 4-char trigram phrase and 2-char short term via LIKE fallback.
    cjk_long = ws.search_blocks(db_path, "木桶后面藏")
    assert cjk_long["total"] == 1 and "地窖老鼠" in cjk_long["items"][0]["text"]
    cjk_short = ws.search_blocks(db_path, "老鼠")
    assert cjk_short["total"] == 1 and "木桶" in cjk_short["items"][0]["text"]

    # Pagination
    page_hits = ws.search_blocks(db_path, "the", limit=1, offset=0)
    assert page_hits["total"] >= 2 and len(page_hits["items"]) == 1

    # Adversarial / raw FTS syntax strings never execute as operators or SQL.
    baseline = ws.search_blocks(db_path, "harbor")["total"]
    for bad_query in (
        '" OR 1=1 --',
        "harbor OR cellar",
        "harbor NEAR/0 pier",
        'unclosed"quote',
        "NOT",
        "AND",
    ):
        result = ws.search_blocks(db_path, bad_query)
        assert result["ok"] is True
        # "harbor OR cellar" searches literal OR (AND semantics) -> fewer/equal than harbor alone
        assert result["total"] <= baseline
    assert ws.search_blocks(db_path, '" OR 1=1 --')["total"] == 0
    _expect_code("query_invalid", ws.search_blocks, db_path, "((()))")

    _expect_code("query_invalid", ws.search_blocks, db_path, "   ")
    _expect_code("query_invalid", ws.search_blocks, db_path, "x" * 501)
    _expect_code("query_invalid", ws.search_blocks, db_path, " ".join(["alpha"] * 13))
    _expect_code("limit_invalid", ws.search_blocks, db_path, "harbor", limit=0)
    _expect_code("limit_invalid", ws.search_blocks, db_path, "harbor", limit=101)
    _expect_code("offset_invalid", ws.search_blocks, db_path, "harbor", offset=-1)
    _expect_code("filter_invalid", ws.search_blocks, db_path, "harbor", page_from=3, page_to=1)


def test_block_offsets_slice_exactly_into_page_files_even_when_split(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path, with_media=False)
    long_para = "smuggler lantern " * 180  # > 2600 chars, must split into multiple blocks
    custom_text = (
        "Harbor Watch\n\n"
        "Short first paragraph.\n\n"
        f"{long_para}\n\n"
        "Last candle by the door."
    )
    (run_dir / "pages" / "page_001.txt").write_text(custom_text, encoding="utf-8", newline="\n")
    summary = ws.build_workspace_index(run_dir)
    db_path = Path(summary["db_path"])
    assert summary["blocks"] > 5

    conn = sqlite3.connect(str(db_path))
    rows = conn.execute(
        "SELECT page, block_id, char_start, char_end, text FROM blocks WHERE page = 1 ORDER BY block_index",
    ).fetchall()
    conn.close()
    raw_pages = {
        p: (run_dir / "pages" / f"page_{p:03d}.txt").read_text(encoding="utf-8")
        for p in (1, 2, 3)
    }
    covered_len = 0
    prev_end = -1
    source_sha = json.loads((run_dir / "source_index.json").read_text(encoding="utf-8"))["files"][0]["sha256"]
    for page, block_id, start, end, text in rows:
        raw_slice = raw_pages[page][start:end]
        assert raw_slice == text
        assert 0 < len(text) <= 1200
        assert start >= prev_end  # half-open [start, end) spans do not overlap
        prev_end = end
        covered_len += len(text)
        resolved = ws.resolve_evidence(db_path, {
            "source_sha256": source_sha,
            "page": page,
            "block_id": block_id,
            "char_start": start,
            "char_end": end,
            "quote_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })
        assert resolved["text"] == text
    assert covered_len > 2000


def test_evidence_refs_resolve_exact_quote_and_fail_closed_on_stale(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path)
    summary = ws.build_workspace_index(run_dir)
    db_path = Path(summary["db_path"])
    hit = ws.search_blocks(db_path, "lantern")["items"][0]
    ref = hit["evidence"]

    resolved = ws.resolve_evidence(db_path, ref)
    assert resolved["ok"] is True and resolved["text"] == hit["text"]
    assert resolved["evidence"] == ref

    tampered_end = dict(ref, char_end=ref["char_end"] + 2)
    _expect_code("evidence_stale", ws.resolve_evidence, db_path, tampered_end)
    _expect_code("evidence_stale", ws.resolve_evidence, db_path, dict(ref, quote_sha256="0" * 64))
    _expect_code("evidence_stale", ws.resolve_evidence, db_path, dict(ref, source_sha256="f" * 64))
    _expect_code("evidence_not_found", ws.resolve_evidence, db_path, dict(ref, block_id="p999_b999"))
    _expect_code("invalid_evidence_ref", ws.resolve_evidence, db_path, {**ref, "sql": "DROP TABLE blocks"})
    missing_key = dict(ref)
    del missing_key["page"]
    _expect_code("invalid_evidence_ref", ws.resolve_evidence, db_path, missing_key)
    _expect_code("invalid_evidence_ref", ws.resolve_evidence, db_path, dict(ref, page=True))

    # Direct DB text tampering (text edited without updating text_sha256) must be caught.
    conn = sqlite3.connect(str(db_path))
    conn.execute("UPDATE blocks SET text = 'forged quote' WHERE block_id = ?", (ref["block_id"],))
    conn.commit()
    conn.close()
    _expect_code("evidence_stale", ws.resolve_evidence, db_path, ref)
    # Restore block text from original page file for subsequent checks.
    raw_text = (run_dir / "pages" / "page_001.txt").read_text(encoding="utf-8")[
        ref["char_start"]:ref["char_end"]
    ]
    conn = sqlite3.connect(str(db_path))
    conn.execute("UPDATE blocks SET text = ? WHERE block_id = ?", (raw_text, ref["block_id"]))
    conn.commit()
    conn.close()
    assert ws.resolve_evidence(db_path, ref)["text"] == raw_text

    # Change source text and rebuild: old evidence must no longer silently resolve.
    page1 = run_dir / "pages" / "page_001.txt"
    original = page1.read_text(encoding="utf-8")
    page1.write_text(original.replace("lantern", "beacon"), encoding="utf-8", newline="\n")
    rebuilt = ws.build_workspace_index(run_dir)
    assert rebuilt["rebuilt"] is True and rebuilt["index_digest"] != summary["index_digest"]
    with pytest.raises(ws.WorkspaceError) as exc_info:
        ws.resolve_evidence(db_path, ref)
    assert exc_info.value.code in {"evidence_stale", "evidence_not_found"}
    assert ws.search_blocks(db_path, "lantern")["total"] == 0
    assert ws.search_blocks(db_path, "beacon")["total"] == 1


def test_rebuild_preserves_asset_annotations_and_removes_stale_fts(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path)
    db_path = ws.workspace_db_path(run_dir)
    ws.build_workspace_index(run_dir)

    conn = sqlite3.connect(str(db_path))
    conn.execute("UPDATE assets SET annotation = 'verified map by GM' WHERE asset_id = 'p01_map'")
    conn.commit()
    conn.close()

    # Change page text so rebuild runs while asset sha256 stays identical.
    page1 = run_dir / "pages" / "page_001.txt"
    page1.write_text(page1.read_text(encoding="utf-8") + "\nExtra smuggler candle.\n", encoding="utf-8")
    summary = ws.build_workspace_index(run_dir)
    assert summary["rebuilt"] is True
    asset = ws.list_assets(db_path)["assets"][0]
    assert asset["annotation"] == "verified map by GM"
    assert ws.search_blocks(db_path, "candle")["total"] == 1

    # Remove asset from manifest: row disappears without leaving stale data.
    manifest_path = run_dir / "media_manifest.json"
    manifest_path.write_text('{"schema_version": 1, "assets": []}\n', encoding="utf-8")
    after = ws.build_workspace_index(run_dir)
    assert after["rebuilt"] is True and after["assets"] == 0
    assert ws.list_assets(db_path)["total"] == 0
    assert _table_count(run_dir, "blocks_fts") == after["blocks"]


def test_rebuild_replaces_legacy_schema_cleanly_without_temp_leftovers(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path)
    db_path = ws.workspace_db_path(run_dir)
    ws.build_workspace_index(run_dir)

    conn = sqlite3.connect(str(db_path))
    conn.execute("CREATE TABLE legacy_leftover (id INTEGER)")
    conn.execute("ALTER TABLE assets ADD COLUMN stale_extra TEXT")
    conn.commit()
    conn.close()

    page1 = run_dir / "pages" / "page_001.txt"
    page1.write_text(page1.read_text(encoding="utf-8") + "\nFresh schema token.\n", encoding="utf-8")
    summary = ws.build_workspace_index(run_dir)
    assert summary["rebuilt"] is True
    assert summary["db_path"] == str(db_path)
    assert ws.search_blocks(db_path, "token")["total"] >= 1

    with sqlite3.connect(str(db_path)) as check:
        names = {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        cols = {row[1] for row in check.execute("PRAGMA table_info(assets)")}
    assert "legacy_leftover" not in names
    assert "stale_extra" not in cols
    assert not list(db_path.parent.glob(".workspace-rebuild-*"))


def test_image_index_records_missing_and_mismatched_files_without_pixels(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path, with_media=False)
    (run_dir / "media" / "broken.png").write_bytes(b"not really a png")
    manifest = {
        "schema_version": 1,
        "assets": [
            {
                "asset_id": "missing_img", "file": "media/absent.png", "source_page": 1,
                "kind": "map", "bytes": 10, "width": 100, "height": 50,
                "sha256": "a" * 64, "bbox": None, "purpose": "",
            },
            {
                "asset_id": "mismatch_img", "file": "media/broken.png", "source_page": 2,
                "kind": "illustration", "bytes": 16, "width": 10, "height": 10,
                "sha256": "b" * 64, "bbox": [0, 0, 10, 10], "purpose": "room sketch",
            },
        ],
    }
    (run_dir / "media_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    summary = ws.build_workspace_index(run_dir)
    rows = {a["asset_id"]: a for a in ws.list_assets(Path(summary["db_path"]))["assets"]}
    assert rows["missing_img"]["present"] is False and rows["missing_img"]["digest_verified"] is False
    assert rows["mismatch_img"]["present"] is True and rows["mismatch_img"]["digest_verified"] is False
    assert rows["mismatch_img"]["bbox"] == [0, 0, 10, 10]

    # No BLOB column: pixels are never stored in the index.
    conn = sqlite3.connect(str(ws.workspace_db_path(run_dir)))
    types = {row[1]: row[2] for row in conn.execute("PRAGMA table_info(assets)").fetchall()}
    conn.close()
    assert "BLOB" not in {t.upper() for t in types.values() if t}


def test_unsafe_paths_and_package_locations_fail_closed(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path, with_media=False)
    index_path = run_dir / "source_index.json"
    original_index = index_path.read_bytes()

    # Traversal in text_path
    data = json.loads(original_index)
    data["pages"][0]["text_path"] = "../outside.txt"
    index_path.write_text(json.dumps(data), encoding="utf-8")
    _expect_code("unsafe_path", ws.build_workspace_index, run_dir)
    assert not ws.workspace_db_path(run_dir).exists()

    # Absolute path in text_path
    data["pages"][0]["text_path"] = str(tmp_path / "chapter.pdf")
    index_path.write_text(json.dumps(data), encoding="utf-8")
    _expect_code("unsafe_path", ws.build_workspace_index, run_dir)

    # Restore and test media traversal
    index_path.write_bytes(original_index)
    (run_dir / "media_manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "assets": [{"asset_id": "x", "file": "../outside.png", "source_page": 1}],
    }), encoding="utf-8")
    _expect_code("unsafe_path", ws.build_workspace_index, run_dir)
    (run_dir / "media_manifest.json").unlink()

    # workspace_root inside build/ or a plugin package directory is refused.
    build_root = run_dir / "build" / "some_plugin"
    _expect_code("workspace_root_unsafe", ws.build_workspace_index, run_dir, workspace_root=build_root)
    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    (pkg_dir / "plugin.json").write_text('{"id": "pkg"}', encoding="utf-8")
    _expect_code("db_inside_package", ws.build_workspace_index, run_dir, workspace_root=pkg_dir)
    assert not (pkg_dir / "private" / "workspace.db").exists()

    # Missing / corrupt source index
    empty_run = tmp_path / "empty_run"
    empty_run.mkdir()
    _expect_code("source_index_missing", ws.build_workspace_index, empty_run)
    (empty_run / "source_index.json").write_text("{broken", encoding="utf-8")
    _expect_code("source_index_invalid", ws.build_workspace_index, empty_run)
    _expect_code("run_dir_missing", ws.build_workspace_index, tmp_path / "nope")


def test_corrupt_db_and_symlink_db_fail_closed(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path, with_media=False)
    db_path = ws.workspace_db_path(run_dir)
    db_path.parent.mkdir(parents=True)
    db_path.write_bytes(b"this is not a sqlite database at all................")
    _expect_code("workspace_db_corrupt", ws.build_workspace_index, run_dir)

    # Symlink DB path is refused (skip cleanly if OS disallows symlink creation).
    other = tmp_path / "other.db"
    other.write_bytes(db_path.read_bytes())
    db_path.unlink()
    try:
        db_path.symlink_to(other)
    except OSError:
        pytest.skip("symlink creation not permitted")
    _expect_code("unsafe_path", ws.build_workspace_index, run_dir)


def test_db_is_excluded_from_plugin_zip_and_no_raw_sql_api(tmp_path: Path) -> None:
    plugin_dir = tmp_path / "demo_plugin"
    plugin_dir.mkdir()
    (plugin_dir / "plugin.json").write_text('{"id": "demo_plugin", "version": "0.1.0"}', encoding="utf-8")
    (plugin_dir / "notes.json").write_text('{"ok": true}', encoding="utf-8")
    # Even a stray .db accidentally dropped into a plugin dir never enters the zip.
    (plugin_dir / "workspace.db").write_bytes(b"private index bytes")
    zip_path = make_zip(plugin_dir, tmp_path / "demo.dfplugin", overwrite=True)
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
    assert not any(name.endswith(".db") for name in names)

    import inspect

    for name in ws.__all__:
        value = getattr(ws, name)
        if callable(value) and not isinstance(value, type):
            params = set(inspect.signature(value).parameters)
            assert not (params & {"sql", "statement", "raw_sql", "query_sql"}), name


def test_build_summary_passes_zero_spoiler_report_scan(tmp_path: Path) -> None:
    run_dir = _extracted_run(tmp_path, with_media=False)
    plan = sample_plan()
    secret_name = str(plan["adventure"]["nodes"][0]["name"])
    page1 = run_dir / "pages" / "page_001.txt"
    page1.write_text(page1.read_text(encoding="utf-8") + f"\n{secret_name}\n", encoding="utf-8")

    summary = ws.build_workspace_index(run_dir)
    assert secret_name not in json.dumps(summary, ensure_ascii=False)
    assert scan_report_payload(summary, plan) == []


def test_cli_workspace_command_builds_and_reports_idempotency(tmp_path: Path, capsys) -> None:
    run_dir = _extracted_run(tmp_path, with_media=False)
    assert cli.main(["workspace", str(run_dir)]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["ok"] is True and first["rebuilt"] is True

    assert cli.main(["workspace", str(run_dir)]) == 0
    second = json.loads(capsys.readouterr().out)
    assert second["rebuilt"] is False and second["index_digest"] == first["index_digest"]

    bad = tmp_path / "bad_run"
    bad.mkdir()
    assert cli.main(["workspace", str(bad)]) == 1
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False and err["error"] == "source_index_missing"


def test_rebuild_reserves_writer_until_database_swap(tmp_path, monkeypatch):
    from contextlib import closing
    import sqlite3

    run = _extracted_run(tmp_path)
    db = ws.workspace_db_path(run)
    replace = ws.os.replace

    def check_writer(src, dst):
        if dst == db:
            with closing(sqlite3.connect(str(db.with_suffix(".lock")), timeout=0)) as probe:
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    probe.execute("BEGIN IMMEDIATE")
        return replace(src, dst)

    monkeypatch.setattr(ws.os, "replace", check_writer)
    ws.build_workspace_index(run)
