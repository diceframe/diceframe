"""Documentation hygiene and anti-rot guardrails for the main repository."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from src.webui import assistant_knowledge

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
LEGACY_SITE_DOC_RE = re.compile(r"diceframe\.com/(?:en/)?docs\?doc=")
INTERNAL_LINK_RE = re.compile(r"(?:\]\([^)]*|https?://\S*)docs/internal/(?!README\.md)")

ALLOWED_ROOT_DOC_FILES = {
    "ARCHITECTURE_CN.md",
    "ARCHITECTURE_EN.md",
    "ENGINEERING_RULES.md",
    "FRONTEND_V3_COLLABORATION_SPEC.md",
    "LOREBOOK_ADAPTER_GUIDE.md",
    "LOREBOOK_MIGRATION.md",
    "README.md",
    "RULESET_REMOTE_EVENT_BRIDGE.md",
    "release.md",
}


def test_bilingual_user_guides_are_paired_and_indexed():
    zh_files = {p.name for p in (DOCS / "zh").glob("*.md")}
    en_files = {p.name for p in (DOCS / "en").glob("*.md")}
    assert zh_files == en_files, (
        f"docs/zh and docs/en must stay 1:1 paired: "
        f"only_zh={sorted(zh_files - en_files)}, only_en={sorted(en_files - zh_files)}"
    )
    assert zh_files, "expected bilingual user guides under docs/zh and docs/en"

    docs_readme = (DOCS / "README.md").read_text(encoding="utf-8")
    for filename in sorted(zh_files):
        assert f"zh/{filename}" in docs_readme, f"docs/README.md missing zh/{filename}"
        assert f"en/{filename}" in docs_readme, f"docs/README.md missing en/{filename}"


def test_no_legacy_user_or_archive_doc_directories_or_stray_root_guides():
    assert not (DOCS / "user").exists(), "docs/user/ is retired; place user guides under docs/{zh,en}/"
    assert not (DOCS / "archive").exists(), "docs/archive/ is retired; do not commit historical plans under docs/"
    root_mds = {p.name for p in DOCS.glob("*.md")}
    unexpected = sorted(root_mds - ALLOWED_ROOT_DOC_FILES)
    assert not unexpected, (
        f"unexpected root markdown files under docs/: {unexpected}. "
        "Place user guides under docs/{{zh,en}}/<kebab-case>.md or domain contracts in their owning subdirectory."
    )


def test_assistant_knowledge_documents_match_bilingual_user_guides():
    zh_guides = {f"docs/zh/{p.name}" for p in (DOCS / "zh").glob("*.md")}
    en_guides = {f"docs/en/{p.name}" for p in (DOCS / "en").glob("*.md")}

    assert set(assistant_knowledge._DOCUMENTS["zh"]) == {"README_zh-CN.md", *zh_guides}
    assert set(assistant_knowledge._DOCUMENTS["en"]) == {"README.md", *en_guides}
    assert set(assistant_knowledge._CONTENT_DOC_PATHS["zh"]) == set(
        assistant_knowledge._CONTENT_DOC_PATHS["en"]
    )
    for lang in ("zh", "en"):
        for rel in assistant_knowledge._DOCUMENTS[lang]:
            assert (ROOT / rel).is_file(), f"assistant_knowledge references missing file: {rel}"

    # Optional cross-repo sync check when explicitly enabled in maintainer CI/local runs.
    if os.getenv("DICEFRAME_CHECK_SIBLING_CONTENT") == "1":
        sibling_manifest = ROOT.parent / "diceframe-content" / "docs" / "manifest.json"
        if sibling_manifest.is_file():
            manifest = json.loads(sibling_manifest.read_text(encoding="utf-8"))
            expected_content = {
                entry["file"]
                for entry in manifest.get("documents", [])
                if entry.get("assistant_index", True)
            }
            assert set(assistant_knowledge._CONTENT_DOC_PATHS["zh"]) == expected_content
            assert set(assistant_knowledge._CONTENT_DOC_PATHS["en"]) == expected_content


def test_public_docs_have_no_broken_relative_links_or_forbidden_urls():
    md_files = [
        ROOT / "README.md",
        ROOT / "README_zh-CN.md",
        DOCS / "README.md",
        *(DOCS / "zh").glob("*.md"),
        *(DOCS / "en").glob("*.md"),
    ]
    errors: list[str] = []
    for md_path in md_files:
        text = md_path.read_text(encoding="utf-8")
        rel = md_path.relative_to(ROOT).as_posix()
        if LEGACY_SITE_DOC_RE.search(text):
            errors.append(f"{rel}: contains legacy ?doc= website link")
        if INTERNAL_LINK_RE.search(text):
            errors.append(f"{rel}: links to private docs/internal/")
        for match in LINK_RE.finditer(text):
            href = match.group(1).strip().split()[0]
            if href.startswith(("#", "http://", "https://", "mailto:")):
                continue
            target_part = href.split("#", 1)[0].split("?", 1)[0]
            if not target_part:
                continue
            resolved = (md_path.parent / target_part).resolve()
            if not resolved.exists():
                errors.append(f"{rel}: broken relative link -> {href}")
    assert not errors, "\n".join(errors)


def test_frontend_v3_has_no_legacy_site_doc_query_links():
    v3_src = ROOT / "frontend-v3" / "src"
    offenders: list[str] = []
    for path in v3_src.rglob("*"):
        if path.suffix not in {".vue", ".ts", ".tsx"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if LEGACY_SITE_DOC_RE.search(text):
            offenders.append(path.relative_to(ROOT).as_posix())
    assert not offenders, f"frontend-v3 contains legacy ?doc= links: {offenders}"
