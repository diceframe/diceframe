"""Integrity tests for the on-demand Kokoro model catalog (F05/F06/F07).

Small real byte fixtures are used everywhere; the official pin table is
monkeypatched to their digests so nothing downloads the real 175 MB model.
"""

import hashlib
import io
import json
import os
import stat
import zipfile
from pathlib import Path

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from src.tts import local_models, runtime_install
from src.tts.local_models import (
    ESPEAK_FILES,
    INSTALL_META,
    MODEL_ID,
    MODEL_REPO,
    MODEL_REVISION,
    REQUIRED_FILES,
    LocalKokoroModelManager,
    LocalTtsModelError,
)
from src.tts.local_service import LocalKokoroService

ALL_FILES = (*REQUIRED_FILES, *ESPEAK_FILES)
FIXTURE_CONTENTS = {
    rel: (f"kokoro-fixture::{rel}\n".encode("utf-8") * 3) for rel in ALL_FILES
}


@pytest.fixture
def pins(monkeypatch):
    """Replace the official digests with real hashes of the small fixtures."""

    fixture_pins = {
        rel: hashlib.sha256(data).hexdigest() for rel, data in FIXTURE_CONTENTS.items()
    }
    monkeypatch.setattr(local_models, "PINNED_FILE_SHA256", fixture_pins)
    # Keep the install-time free-space guard small so tests never depend on
    # the CI disk holding ~366 MB.
    monkeypatch.setattr(local_models, "MODEL_APPROX_BYTES", 1024)
    return fixture_pins


def _corrupt(data: bytes) -> bytes:
    """Flip one byte without changing the length (the classic F07 blind spot)."""

    return bytes([data[0] ^ 0xFF]) + data[1:]


def _seed(
    models_dir: Path,
    fixture_pins: dict[str, str],
    *,
    contents: dict[str, bytes] | None = None,
    metadata: str = "complete",
) -> Path:
    contents = dict(FIXTURE_CONTENTS if contents is None else contents)
    directory = models_dir / MODEL_ID
    for rel, data in contents.items():
        target = directory / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    if metadata == "missing":
        return directory
    if metadata == "legacy":
        # Pre-F05 INSTALL.json stored a bare size and no digest at all.
        files: dict[str, object] = {
            rel: len(contents[rel]) for rel in ALL_FILES if rel in contents
        }
    elif metadata == "empty_sha":
        files = {
            rel: {"size": len(contents[rel]), "sha256": ""}
            for rel in ALL_FILES
            if rel in contents
        }
    else:
        files = {
            rel: {"size": len(data), "sha256": fixture_pins[rel]}
            for rel, data in contents.items()
        }
    (directory / INSTALL_META).write_text(json.dumps({"files": files}), encoding="utf-8")
    return directory


def _serve_app(
    contents: dict[str, bytes],
    *,
    corrupt: frozenset[str] = frozenset(),
    status: int = 200,
) -> web.Application:
    """Serve model files under the real HF-style resolve path.

    ``ETag`` is deliberately a Xet upload hash, not a content SHA-256.
    """

    marker = f"/resolve/{MODEL_REVISION}/"

    async def handler(request: web.Request) -> web.Response:
        if status != 200:
            return web.Response(status=status, text="upstream failure")
        tail = request.match_info["tail"]
        if marker not in tail:
            return web.Response(status=404)
        rel = tail.split(marker, 1)[1]
        data = contents.get(rel)
        if data is None:
            return web.Response(status=404)
        if rel in corrupt:
            data = _corrupt(data)
        return web.Response(
            body=data,
            headers={"ETag": '"xet-upload-7f3c-not-a-sha256"'},
        )

    app = web.Application()
    app.router.add_get("/{tail:.*}", handler)
    return app


def _base_url(server: TestServer) -> str:
    return str(server.make_url("")).rstrip("/")


def test_pins_cover_every_required_file() -> None:
    for rel in (*REQUIRED_FILES, *ESPEAK_FILES):
        assert len(local_models.PINNED_FILE_SHA256[rel]) == 64
    assert len(MODEL_REVISION) == 40
    assert all(char in "0123456789abcdef" for char in MODEL_REVISION)


def test_correct_install_is_actually_verified(tmp_path: Path, pins) -> None:
    _seed(tmp_path, pins)
    report = LocalKokoroModelManager(tmp_path).verify_installed()
    assert report["installed"] is True
    assert report["verified"] is True
    assert report["metadata_state"] == "ok"
    assert report["needs_repair"] is False
    assert report["missing"] == []
    assert report["empty"] == []
    assert report["size_mismatch"] == []
    assert report["hash_mismatch"] == []
    assert report["installed_bytes"] == sum(len(data) for data in FIXTURE_CONTENTS.values())


def test_same_length_corruption_is_rejected(tmp_path: Path, pins) -> None:
    contents = dict(FIXTURE_CONTENTS)
    contents["model.int8.onnx"] = _corrupt(contents["model.int8.onnx"])
    # Metadata is internally consistent (pinned digest + correct size): only
    # reading the bytes can catch this.
    _seed(tmp_path, pins, contents=contents)
    report = LocalKokoroModelManager(tmp_path).verify_installed()
    assert report["installed"] is False
    assert report["verified"] is False
    assert "model.int8.onnx" in report["hash_mismatch"]


def test_empty_file_is_rejected(tmp_path: Path, pins) -> None:
    contents = dict(FIXTURE_CONTENTS)
    contents["voices.bin"] = b""
    _seed(tmp_path, pins, contents=contents)
    report = LocalKokoroModelManager(tmp_path).verify_installed()
    assert report["installed"] is False
    assert report["verified"] is False
    assert "voices.bin" in report["empty"]


def test_empty_sha_metadata_is_never_trusted(tmp_path: Path, pins) -> None:
    good_dir = tmp_path / "good"
    _seed(good_dir, pins, metadata="empty_sha")
    good = LocalKokoroModelManager(good_dir).verify_installed()
    # Empty recorded sha forces real hashing; matching bytes are then accepted
    # but flagged for metadata repair.
    assert good["installed"] is True
    assert good["verified"] is True
    assert good["metadata_state"] == "legacy"
    assert good["needs_repair"] is True

    bad_dir = tmp_path / "bad"
    contents = dict(FIXTURE_CONTENTS)
    contents["model.int8.onnx"] = _corrupt(contents["model.int8.onnx"])
    _seed(bad_dir, pins, contents=contents, metadata="empty_sha")
    bad = LocalKokoroModelManager(bad_dir).verify_installed()
    assert bad["installed"] is False
    assert bad["verified"] is False
    assert "model.int8.onnx" in bad["hash_mismatch"]


def test_legacy_install_metadata_triggers_verification(tmp_path: Path, pins) -> None:
    legacy_dir = tmp_path / "legacy"
    _seed(legacy_dir, pins, metadata="legacy")
    legacy = LocalKokoroModelManager(legacy_dir).verify_installed()
    assert legacy["installed"] is True
    assert legacy["metadata_state"] == "legacy"
    assert legacy["needs_repair"] is True

    corrupt_dir = tmp_path / "legacy-corrupt"
    contents = dict(FIXTURE_CONTENTS)
    contents["espeak-ng-data/phontab"] = _corrupt(contents["espeak-ng-data/phontab"])
    _seed(corrupt_dir, pins, contents=contents, metadata="legacy")
    corrupt = LocalKokoroModelManager(corrupt_dir).verify_installed()
    assert corrupt["installed"] is False
    assert "espeak-ng-data/phontab" in corrupt["hash_mismatch"]


def test_missing_install_metadata_verifies_actual_bytes(tmp_path: Path, pins) -> None:
    valid_dir = tmp_path / "valid"
    _seed(valid_dir, pins, metadata="missing")
    valid = LocalKokoroModelManager(valid_dir).verify_installed()
    assert valid["installed"] is True
    assert valid["verified"] is True
    assert valid["metadata_state"] == "missing"
    assert valid["needs_repair"] is True
    assert valid["source"].endswith(f"huggingface.co/{MODEL_REPO}")

    corrupt_dir = tmp_path / "corrupt"
    contents = dict(FIXTURE_CONTENTS)
    contents["tokens.txt"] = _corrupt(contents["tokens.txt"])
    _seed(corrupt_dir, pins, contents=contents, metadata="missing")
    corrupt = LocalKokoroModelManager(corrupt_dir).verify_installed()
    assert corrupt["installed"] is False
    assert "tokens.txt" in corrupt["hash_mismatch"]


def test_polling_reuses_verified_cache_and_rehashes_on_change(tmp_path: Path, pins, monkeypatch) -> None:
    directory = _seed(tmp_path, pins)
    manager = LocalKokoroModelManager(tmp_path)
    hashed: list[Path] = []
    original = manager._file_sha256

    def counting_hash(path: Path) -> str:
        hashed.append(path)
        return original(path)

    monkeypatch.setattr(manager, "_file_sha256", counting_hash)

    first = manager.verify_installed()
    assert first["installed"] is True
    assert len(hashed) == len(ALL_FILES)

    second = manager.verify_installed()
    assert second["installed"] is True
    # Same metadata + size/mtime signature: no rehash on a status poll.
    assert len(hashed) == len(ALL_FILES)

    target = directory / "model.int8.onnx"
    target.write_bytes(_corrupt(target.read_bytes()))
    stat = target.stat()
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))

    third = manager.verify_installed()
    assert third["installed"] is False
    assert "model.int8.onnx" in third["hash_mismatch"]
    assert len(hashed) == len(ALL_FILES) * 2


@pytest.mark.asyncio
async def test_corrupt_model_blocks_worker_start(tmp_path: Path, pins) -> None:
    contents = dict(FIXTURE_CONTENTS)
    contents["model.int8.onnx"] = _corrupt(contents["model.int8.onnx"])
    _seed(tmp_path, pins, contents=contents)
    service = LocalKokoroService(LocalKokoroModelManager(tmp_path))

    with pytest.raises(LocalTtsModelError, match="model.int8.onnx"):
        await service.ensure_running(timeout_seconds=0.1)

    # Integrity failed before any worker subprocess was spawned.
    assert service._proc is None


def test_missing_optional_runtime_is_not_model_corruption(tmp_path: Path, pins, monkeypatch) -> None:
    _seed(tmp_path, pins)
    monkeypatch.setattr(runtime_install, "environment_runtime_present", lambda: False)
    report = LocalKokoroModelManager(tmp_path).verify_installed()
    assert report["runtime_available"] is False
    assert report["runtime_state"] == "missing"
    assert report["ready"] is False
    assert report["installed"] is True
    assert report["verified"] is True
    assert report["hash_mismatch"] == []
    assert report["error"] == ""


@pytest.mark.asyncio
async def test_download_accepts_body_hash_when_xet_etag_disagrees(
    tmp_path: Path, pins
) -> None:
    server = TestServer(_serve_app(FIXTURE_CONTENTS))
    await server.start_server()
    try:
        staging = tmp_path / "staging"
        staging.mkdir()
        manager = LocalKokoroModelManager(tmp_path / "models")
        recorded = await manager._download_from_source(_base_url(server), ALL_FILES, staging)
    finally:
        await server.close()

    assert recorded == {
        rel: {"size": len(data), "sha256": pins[rel]}
        for rel, data in FIXTURE_CONTENTS.items()
    }
    assert (staging / "espeak-ng-data/phondata").read_bytes() == (
        FIXTURE_CONTENTS["espeak-ng-data/phondata"]
    )


@pytest.mark.asyncio
async def test_download_rejects_corrupted_auxiliary_file(tmp_path: Path, pins) -> None:
    rel = "espeak-ng-data/phondata"
    server = TestServer(_serve_app(FIXTURE_CONTENTS, corrupt=frozenset({rel})))
    await server.start_server()
    try:
        staging = tmp_path / "staging"
        staging.mkdir()
        manager = LocalKokoroModelManager(tmp_path / "models")
        with pytest.raises(LocalTtsModelError) as excinfo:
            await manager._download_from_source(_base_url(server), (rel,), staging)
    finally:
        await server.close()
    assert rel in str(excinfo.value)


@pytest.mark.asyncio
async def test_install_falls_back_to_mirror_and_discards_failed_staging(
    tmp_path: Path, pins
) -> None:
    good = TestServer(_serve_app(FIXTURE_CONTENTS))
    bad = TestServer(_serve_app(FIXTURE_CONTENTS, status=500))
    await good.start_server()
    await bad.start_server()
    good_url = _base_url(good)
    models_dir = tmp_path / "models"
    try:
        manager = LocalKokoroModelManager(models_dir)
        report = await manager.install(sources=(_base_url(bad), good_url))
    finally:
        await bad.close()
        await good.close()

    assert report["installed"] is True
    assert report["metadata_state"] == "ok"
    assert report["source"].startswith(good_url)
    assert not list(models_dir.glob(".staging-*"))
    assert (models_dir / MODEL_ID / INSTALL_META).is_file()


@pytest.mark.asyncio
async def test_failed_mirrors_do_not_publish_staging(tmp_path: Path, pins) -> None:
    models_dir = tmp_path / "models"
    existing = models_dir / MODEL_ID
    existing.mkdir(parents=True)
    sentinel = existing / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    bad_one = TestServer(_serve_app(FIXTURE_CONTENTS, status=500))
    bad_two = TestServer(_serve_app(FIXTURE_CONTENTS, status=502))
    await bad_one.start_server()
    await bad_two.start_server()
    try:
        manager = LocalKokoroModelManager(models_dir)
        with pytest.raises(LocalTtsModelError):
            await manager.install(sources=(_base_url(bad_one), _base_url(bad_two)))
    finally:
        await bad_two.close()
        await bad_one.close()

    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert not (existing / INSTALL_META).exists()
    assert not list(models_dir.glob(".staging-*"))
    assert not list(models_dir.glob(".backup-*"))

def test_manifest_only_accepts_trusted_https_sources() -> None:
    base = {"schema_version": 1, "model_id": MODEL_ID}
    accepted = local_models._validated_sources({
        **base,
        "sources": [
            "https://models.diceframe.com/kokoro",
            "https://hf-mirror.com/",
        ],
    })
    assert accepted[0] == "https://models.diceframe.com/kokoro"
    assert accepted[1] == "https://hf-mirror.com"
    assert local_models._validated_sources({**base, "sources": ["http://hf-mirror.com"]}) == ()
    assert local_models._validated_sources({**base, "sources": ["https://evil.example"]}) == ()
    assert local_models._validated_sources({**base, "sources": []}) == ()
    assert local_models._validated_sources({
        **base, "model_id": "another-model", "sources": ["https://huggingface.co"],
    }) == ()


@pytest.mark.asyncio
async def test_resolved_sources_use_repository_manifest_then_bootstrap(
    tmp_path: Path, monkeypatch
) -> None:
    manager = LocalKokoroModelManager(tmp_path / "models")

    async def manifest() -> dict:
        return {
            "schema_version": 1,
            "model_id": MODEL_ID,
            "sources": ["https://models.diceframe.com/kokoro"],
        }

    monkeypatch.setattr(manager, "_fetch_source_manifest", manifest)
    sources = await manager._resolve_sources()
    assert sources[0] == "https://models.diceframe.com/kokoro"
    assert "https://huggingface.co" in sources
    assert "https://hf-mirror.com" in sources

    async def unavailable() -> None:
        return None

    monkeypatch.setattr(manager, "_fetch_source_manifest", unavailable)
    assert await manager._resolve_sources() == local_models.DEFAULT_MODEL_SOURCES


@pytest.mark.asyncio
async def test_a_file_that_fails_on_one_source_is_fetched_from_the_next(
    tmp_path: Path, pins
) -> None:
    fenced = "espeak-ng-data/phondata"
    marker = f"/resolve/{MODEL_REVISION}/"

    async def flaky(request: web.Request) -> web.Response:
        rel = request.match_info["tail"].split(marker, 1)[-1]
        if rel == fenced:
            return web.Response(status=503, text="temporarily unavailable")
        return web.Response(body=FIXTURE_CONTENTS[rel])

    app = web.Application()
    app.router.add_get("/{tail:.*}", flaky)
    flaky_server = TestServer(app)
    good = TestServer(_serve_app(FIXTURE_CONTENTS))
    await flaky_server.start_server()
    await good.start_server()
    try:
        manager = LocalKokoroModelManager(tmp_path / "models")
        report = await manager.install(sources=(_base_url(flaky_server), _base_url(good)))
    finally:
        await good.close()
        await flaky_server.close()

    assert report["installed"] is True
    assert (tmp_path / "models" / MODEL_ID / fenced).read_bytes() == FIXTURE_CONTENTS[fenced]


def _archive(files: dict[str, bytes], *, prefix: str = "") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for rel, data in files.items():
            archive.writestr(f"{prefix}{rel}", data)
    return buffer.getvalue()


def test_local_zip_install_publishes_verified_model(tmp_path: Path, pins) -> None:
    models_dir = tmp_path / "models"
    report = LocalKokoroModelManager(models_dir).install_from_zip(_archive(FIXTURE_CONTENTS))

    assert report["installed"] is True
    meta = json.loads((models_dir / MODEL_ID / INSTALL_META).read_text(encoding="utf-8"))
    assert meta["source"] == "local-archive"
    for rel, data in FIXTURE_CONTENTS.items():
        assert (models_dir / MODEL_ID / rel).read_bytes() == data
    assert not list(models_dir.glob(".staging-*"))


def test_local_zip_install_accepts_a_single_package_folder(tmp_path: Path, pins) -> None:
    report = LocalKokoroModelManager(tmp_path / "models").install_from_zip(
        _archive(FIXTURE_CONTENTS, prefix="kokoro-int8-multi-lang-v1_1/")
    )
    assert report["installed"] is True


def test_local_zip_rejects_hash_mismatch_and_keeps_previous_install(
    tmp_path: Path, pins
) -> None:
    models_dir = tmp_path / "models"
    manager = LocalKokoroModelManager(models_dir)
    _seed(models_dir, pins)
    assert manager.verify_installed()["installed"] is True

    corrupt = dict(FIXTURE_CONTENTS)
    corrupt["model.int8.onnx"] = _corrupt(corrupt["model.int8.onnx"])
    with pytest.raises(LocalTtsModelError):
        manager.install_from_zip(_archive(corrupt))

    assert manager.verify_installed()["installed"] is True
    assert (models_dir / MODEL_ID / "model.int8.onnx").read_bytes() == FIXTURE_CONTENTS["model.int8.onnx"]
    assert not list(models_dir.glob(".staging-*"))


def test_local_zip_requires_every_pinned_file(tmp_path: Path, pins) -> None:
    missing = dict(FIXTURE_CONTENTS)
    missing.pop(ALL_FILES[-1])
    with pytest.raises(LocalTtsModelError):
        LocalKokoroModelManager(tmp_path / "models").install_from_zip(_archive(missing))


def test_local_zip_rejects_path_traversal(tmp_path: Path, pins) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for rel, data in FIXTURE_CONTENTS.items():
            archive.writestr(rel, data)
        archive.writestr("../escape.txt", b"nope")
    with pytest.raises(LocalTtsModelError):
        LocalKokoroModelManager(tmp_path / "models").install_from_zip(buffer.getvalue())


def test_local_zip_rejects_symlink_entries(tmp_path: Path, pins) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for rel, data in FIXTURE_CONTENTS.items():
            archive.writestr(rel, data)
        link = zipfile.ZipInfo("link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "target")
    with pytest.raises(LocalTtsModelError):
        LocalKokoroModelManager(tmp_path / "models").install_from_zip(buffer.getvalue())


def test_local_zip_rejects_ambiguous_nested_copies(tmp_path: Path, pins) -> None:
    buffer = io.BytesIO()
    duplicate = ALL_FILES[0]
    with zipfile.ZipFile(buffer, "w") as archive:
        for rel, data in FIXTURE_CONTENTS.items():
            if rel != duplicate:
                archive.writestr(rel, data)
        archive.writestr(f"a/{duplicate}", FIXTURE_CONTENTS[duplicate])
        archive.writestr(f"b/{duplicate}", FIXTURE_CONTENTS[duplicate])
    with pytest.raises(LocalTtsModelError):
        LocalKokoroModelManager(tmp_path / "models").install_from_zip(buffer.getvalue())


def test_local_zip_enforces_entry_and_size_limits(tmp_path: Path, pins, monkeypatch) -> None:
    manager = LocalKokoroModelManager(tmp_path / "models")
    monkeypatch.setattr(local_models, "MAX_ARCHIVE_ENTRIES", 2)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for index in range(3):
            archive.writestr(f"junk-{index}.txt", b"x")
    with pytest.raises(LocalTtsModelError):
        manager.install_from_zip(buffer.getvalue())

    monkeypatch.setattr(local_models, "MAX_ARCHIVE_ENTRIES", 512)
    monkeypatch.setattr(local_models, "MAX_MODEL_ARCHIVE_BYTES", 8)
    with pytest.raises(LocalTtsModelError):
        manager.install_from_zip(_archive(FIXTURE_CONTENTS))


def test_local_zip_rejects_invalid_archive(tmp_path: Path, pins) -> None:
    with pytest.raises(LocalTtsModelError):
        LocalKokoroModelManager(tmp_path / "models").install_from_zip(b"not a zip")
