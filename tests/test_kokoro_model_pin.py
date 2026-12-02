import json
from pathlib import Path

from src.tts.local_models import (
    ESPEAK_FILES,
    INSTALL_META,
    MODEL_ID,
    MODEL_REVISION,
    PINNED_FILE_SHA256,
    REQUIRED_FILES,
    LocalKokoroModelManager,
)


def _seed(models_dir: Path, sha_overrides: dict[str, str] | None = None) -> Path:
    directory = models_dir / MODEL_ID
    directory.mkdir(parents=True)
    files: dict[str, dict[str, object]] = {}
    for rel in (*REQUIRED_FILES, *ESPEAK_FILES):
        target = directory / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"")
        sha = (sha_overrides or {}).get(rel) or PINNED_FILE_SHA256.get(rel, "a" * 64)
        files[rel] = {"size": 0, "sha256": sha}
    (directory / INSTALL_META).write_text(json.dumps({"files": files}), encoding="utf-8")
    return directory


def test_pins_cover_every_required_file() -> None:
    for rel in (*REQUIRED_FILES, *ESPEAK_FILES):
        assert len(PINNED_FILE_SHA256[rel]) == 64
    assert len(MODEL_REVISION) == 40
    assert all(char in "0123456789abcdef" for char in MODEL_REVISION)


def test_verify_flags_pinned_hash_mismatch(tmp_path: Path) -> None:
    _seed(tmp_path, {"model.int8.onnx": "0" * 64})
    report = LocalKokoroModelManager(tmp_path).verify_installed()
    assert report["installed"] is False
    assert "model.int8.onnx" in report["hash_mismatch"]


def test_verify_accepts_matching_pins(tmp_path: Path) -> None:
    _seed(tmp_path)
    report = LocalKokoroModelManager(tmp_path).verify_installed()
    assert report["hash_mismatch"] == []
    assert report["installed"] is True