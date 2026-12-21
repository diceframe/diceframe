"""Source PDF extraction into a repository-external run directory.

``df-import extract`` writes the author agent's reading input:

* ``pages/page_NNN.txt`` – per-page plain text (text layer only)
* ``source_index.json`` – sha256, page count, text length and candidate headings
* ``media/`` + ``media_manifest.json`` – embedded images kept OUTSIDE the plugin

It never uploads the source anywhere, never calls a model, and never uses the
legacy built-in adventure importer.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from pypdf import PdfReader

_HEADING_RE = re.compile(
    r"^(第[一二三四五六七八九十0-9]+[章节部篇]|[A-Z][0-9]{1,2}\b|[0-9]{1,2}[.、]\s*\S|[A-Z][A-Za-z '’-]{3,40}$)",
)
_MAX_HEADING_CHARS = 60


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract(pdf_path: str | Path, out_dir: str | Path) -> dict[str, Any]:
    """Extract one PDF into ``out_dir`` and return the summary payload."""

    source = Path(pdf_path)
    target = Path(out_dir)
    if not source.is_file():
        raise FileNotFoundError(f"source PDF not found: {source}")
    try:
        reader = PdfReader(str(source), strict=False)
    except Exception as exc:  # noqa: BLE001 - report unreadable file as a stop point
        return {"ok": False, "error": "source_unreadable", "message": str(exc), "out_dir": str(target)}

    pages_dir = target / "pages"
    media_dir = target / "media"
    pages_dir.mkdir(parents=True, exist_ok=True)
    media_dir.mkdir(parents=True, exist_ok=True)

    pages: list[dict[str, Any]] = []
    media_assets: list[dict[str, Any]] = []
    text_pages = 0
    for page_number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - one bad page must not abort extraction
            text = ""
        text_path = pages_dir / f"page_{page_number:03d}.txt"
        text_path.write_text(text, encoding="utf-8", newline="\n")
        stripped = text.strip()
        if stripped:
            text_pages += 1
        headings = _candidate_headings(text)
        page_media: list[str] = []
        try:
            images = list(page.images)
        except Exception:  # noqa: BLE001 - image extraction is best effort
            images = []
        for image_index, image in enumerate(images, start=1):
            original_name = str(getattr(image, "name", "") or f"image{image_index}")
            suffix = Path(original_name).suffix.lower() or ".bin"
            if not re.fullmatch(r"\.[a-z0-9]{1,5}", suffix):
                suffix = ".bin"
            asset_id = f"p{page_number:02d}_{image_index}"
            data = bytes(getattr(image, "data", b"") or b"")
            file_name = f"{asset_id}{suffix}"
            (media_dir / file_name).write_bytes(data)
            width = height = None
            try:
                pil_image = image.image
                width, height = int(pil_image.width), int(pil_image.height)
            except Exception:  # noqa: BLE001 - dimensions are optional metadata
                width = height = None
            media_assets.append({
                "asset_id": asset_id,
                "file": f"media/{file_name}",
                "source_page": page_number,
                "kind": "unknown",
                "bytes": len(data),
                "width": width,
                "height": height,
                "original_name": original_name,
                "sha256": hashlib.sha256(data).hexdigest(),
                "bbox": None,
                "purpose": "",
            })
            page_media.append(asset_id)
        pages.append({
            "pdf_page": page_number,
            "file_index": page_number,
            "text_chars": len(stripped),
            "has_text": bool(stripped),
            "text_path": f"pages/page_{page_number:03d}.txt",
            "candidate_headings": headings,
            "media": page_media,
        })

    digest = sha256_file(source)
    index = {
        "schema_version": 1,
        "generated_by": "df-import extract",
        "files": [{
            "path": source.name,
            "sha256": digest,
            "pages_total": len(pages),
            "text_pages": text_pages,
        }],
        "pages": pages,
    }
    manifest = {
        "schema_version": 1,
        "assets": media_assets,
    }
    (target / "pages").mkdir(parents=True, exist_ok=True)
    (target / "media").mkdir(parents=True, exist_ok=True)
    (target / "source_index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
    )
    (target / "media_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
    )
    result: dict[str, Any] = {
        "ok": text_pages > 0,
        "out_dir": str(target),
        "source": source.name,
        "sha256": digest,
        "pages_total": len(pages),
        "text_pages": text_pages,
        "media_assets": len(media_assets),
        "source_index": str(target / "source_index.json"),
        "media_manifest": str(target / "media_manifest.json"),
    }
    if text_pages == 0:
        result["error"] = "no_text_layer"
        result["message"] = "no page exposes a text layer; refuse scanned PDFs without OCR"
    return result


def _candidate_headings(text: str) -> list[str]:
    headings: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or len(line) > _MAX_HEADING_CHARS:
            continue
        if _HEADING_RE.match(line):
            headings.append(line)
    return headings[:24]


__all__ = ["extract", "sha256_file"]
