"""On-demand local Kokoro TTS model catalog, verification, download and removal.

Weights (~175 MB) and the optional ``sherpa-onnx`` runtime are NEVER bundled
into the repository, portable packages or base Docker images. They are
downloaded into the runtime data directory only when an administrator opts in.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp

from src.localization.messages import t as _t


MODEL_ID = "kokoro-int8-multi-lang-v1_1"
MODEL_LICENSE = "Apache-2.0"
MODEL_REPO = "csukuangfj/kokoro-int8-multi-lang-v1_1"
# Pinned Hugging Face commit: the hashes below belong to THIS revision. Requests
# to every source use it, so an upstream `main` change can never silently break
# an install that already has a fixed hash list.
MODEL_REVISION = "1355334be009ccce397060ee639a874137a128fa"
MODEL_SOURCES = (
    "https://huggingface.co",
    "https://hf-mirror.com",
)
MODEL_APPROX_BYTES = 183_000_000
MAX_SINGLE_FILE_BYTES = 260 * 1024 * 1024
MAX_TOTAL_DOWNLOAD_BYTES = 320 * 1024 * 1024
_MANAGER_LOCKS_GUARD = threading.Lock()
_MANAGER_LOCKS: dict[str, threading.RLock] = {}
SAMPLE_RATE = 24000
SPEAKER_COUNT = 103

REQUIRED_FILES = (
    "model.int8.onnx",
    "voices.bin",
    "tokens.txt",
    "lexicon-us-en.txt",
    "lexicon-zh.txt",
)

# Pinned official SHA-256 of the required files. HuggingFace serves this repo
# through Xet storage, where the CDN ``ETag`` is a xet/xorb hash rather than the
# file's SHA-256, so trusting ETag produced a permanent "hash mismatch". Pin the
# real digests the same way the embedding catalog does and stop trusting ETag.
PINNED_FILE_SHA256 = {
    "model.int8.onnx": "05d793700b0b507f760c183c0e39bdd6a97b43d32fdc7bf7b54a5179f1b11222",
    "voices.bin": "e64a5a581d8c2a350d848f51c3121657cd83aa07ed6109172177345874a7244c",
    "tokens.txt": "931ab2df2400cd65d580a22402024c2347ced8ae9ea300e545144b1aacc48e14",
    "lexicon-us-en.txt": "7daaab53a181be9885b853a8582bf1838186317e5dadacbcef9c426d6fa0da14",
    "lexicon-zh.txt": "fea060803db3e59193987f1a3436f56917bda09f3b3595b6588e46ae60cebf93",
    "espeak-ng-data/phondata": "4e0288957874029a8c3c9f41a8f517ad4bf18127046decbdd4b9d1d6807ce3a3",
    "espeak-ng-data/phondata-manifest": "7b387af0702c7cf0b61f0bead68feded0bd8e1620729b0b252e76acbc30d3813",
    "espeak-ng-data/phonindex": "3ca7b8fa3b42624e4b0f152707e7a39245fce569aa99ea47c055d9e622fcf0c4",
    "espeak-ng-data/phontab": "886f3fa402cb0ba73d483aa8ad000af47a6b7cc06293c75a97913fba68a530f6",
    "espeak-ng-data/intonations": "3f8af65fd3eda9759a10f021d61361c120871f463515229c925995c7f90918cc",
    "espeak-ng-data/en_dict": "71bd330ba8a2e3e8076e631508208ef49449d6147c17b7bd2b4b1e1468292e35",
    "espeak-ng-data/cmn_dict": "109aaa7708d3727382acb3ae41d8e2094a7e2bb9f651a81835be22a6f08071fe",
    "espeak-ng-data/lang/gmw/en": "4605d5330801de3641c6e366d15f129ea1f5ffbce8722642aba01ace07ab9c83",
    "espeak-ng-data/lang/gmw/en-US": "41534c2a22df5dd4f1052ff9e1a33a3ea7bff5a26b5c02bdad5ba8ddb7524704",
    "espeak-ng-data/lang/sit/cmn": "a130a38e3b622735c2401cb37f6719f46995e84a133729185cef9a543ec0b072",
    "espeak-ng-data/lang/sit/cmn-Latn-pinyin": "14c2fc097db280416b688c2bf97de2e5da532c279754020fde7bf6cd624cdd10",
}

ESPEAK_FILES = (
    "espeak-ng-data/phondata",
    "espeak-ng-data/phondata-manifest",
    "espeak-ng-data/phonindex",
    "espeak-ng-data/phontab",
    "espeak-ng-data/intonations",
    "espeak-ng-data/en_dict",
    "espeak-ng-data/cmn_dict",
    "espeak-ng-data/lang/gmw/en",
    "espeak-ng-data/lang/gmw/en-US",
    "espeak-ng-data/lang/sit/cmn",
    "espeak-ng-data/lang/sit/cmn-Latn-pinyin",
)

INSTALL_META = "INSTALL.json"
#: Chunk size for streaming file hashes; keeps memory flat for the ~175 MB weight file.
HASH_CHUNK_BYTES = 1024 * 1024

CURATED_KOKORO_VOICES: tuple[tuple[int, str, str], ...] = (
    (57, "zh-CN", "female"),
    (38, "zh-CN", "female"),
    (19, "zh-CN", "female"),
    (24, "zh-CN", "female"),
    (46, "zh-CN", "female"),
    (52, "zh-CN", "female"),
    (7, "zh-CN", "female"),
    (12, "zh-CN", "female"),
    (28, "zh-CN", "female"),
    (33, "zh-CN", "female"),
    (41, "zh-CN", "female"),
    (89, "zh-CN", "male"),
    (76, "zh-CN", "male"),
    (82, "zh-CN", "male"),
    (62, "zh-CN", "male"),
    (68, "zh-CN", "male"),
    (73, "zh-CN", "male"),
    (95, "zh-CN", "male"),
    (102, "zh-CN", "male"),
    (0, "en-US", "female"),
    (1, "en-US", "female"),
    (2, "en-GB", "female"),
)


class LocalTtsModelError(RuntimeError):
    """Raised when local TTS model installation or verification fails."""


@dataclass(frozen=True)
class LocalTtsRuntimeInfo:
    available: bool
    detail: str
    install_hint: str = "pip install sherpa-onnx"


def check_local_tts_runtime() -> LocalTtsRuntimeInfo:
    """Check whether optional ``sherpa_onnx`` runtime is installed without importing it."""
    if importlib.util.find_spec("sherpa_onnx") is not None:
        return LocalTtsRuntimeInfo(available=True, detail=_t("tts.service.local_runtime_ready"))
    return LocalTtsRuntimeInfo(
        available=False,
        detail=_t("tts.service.local_runtime_missing"),
    )


_RUNTIME_PACKAGE = "sherpa-onnx"
_runtime_install_lock = threading.Lock()
_runtime_installing = False


def _runtime_install_target() -> Path | None:
    """Docker managed runtimes keep deps in a vendored site-packages on PYTHONPATH."""
    if str(os.environ.get("TRPG_INSTALL_MODE") or "").strip() != "docker-managed":
        return None
    first = str(os.environ.get("PYTHONPATH") or "").split(os.pathsep)[0].strip()
    return Path(first) if first else None


def install_local_tts_runtime(*, timeout: int = 900) -> dict[str, Any]:
    """Install the optional sherpa-onnx runtime into the active Python environment.

    For docker-managed installs this targets the vendored site-packages already on
    PYTHONPATH, so both the API process and the spawned TTS worker can import it.
    """
    global _runtime_installing
    with _runtime_install_lock:
        if _runtime_installing:
            raise LocalTtsModelError(_t("tts.service.local_runtime_installing"))
        _runtime_installing = True
    try:
        command = [sys.executable, "-m", "pip", "install", "--no-input", _RUNTIME_PACKAGE]
        target = _runtime_install_target()
        if target is not None:
            command += ["--target", str(target)]
        try:
            proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise LocalTtsModelError(_t("tts.service.local_runtime_install_timeout")) from exc
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise LocalTtsModelError(_t("tts.service.local_runtime_install_failed", detail=detail))
        runtime = check_local_tts_runtime()
        if not runtime.available:
            raise LocalTtsModelError(_t("tts.service.local_runtime_install_failed", detail="not importable"))
        return {"ok": True, "runtime_available": True, "runtime_detail": runtime.detail}
    finally:
        with _runtime_install_lock:
            _runtime_installing = False


def parse_kokoro_speaker_id(raw_voice: str) -> int:
    """Parse ``kokoro:<sid>`` or numeric string into a valid speaker id (0..102)."""
    text = str(raw_voice or "").strip()
    if text.startswith("kokoro:"):
        text = text.split(":", 1)[1].strip()
    if not text:
        return 57
    try:
        sid = int(text)
    except ValueError as exc:
        raise LocalTtsModelError(_t("tts.service.local_invalid_speaker", voice=raw_voice)) from exc
    if not 0 <= sid < SPEAKER_COUNT:
        raise LocalTtsModelError(_t("tts.service.local_speaker_range", max=SPEAKER_COUNT - 1))
    return sid


def kokoro_voice_catalog() -> list[dict[str, Any]]:
    """Return curated voice entries for UI voice pickers."""
    return [
        {
            "id": f"kokoro:{sid}",
            "name": _t(f"tts.service.kokoro_{sid}"),
            "engine": "local-kokoro",
            "voice_id": f"kokoro:{sid}",
            "language": lang,
            "description": f"Kokoro Speaker #{sid} ({gender})",
            "plugin_id": "",
            "plugin_name": "",
            "preview_url": "",
            "license": MODEL_LICENSE,
            "source": "builtin",
        }
        for sid, lang, gender in CURATED_KOKORO_VOICES
    ]


class LocalKokoroModelManager:
    """Manage on-demand download, verification and deletion of Kokoro weights."""

    def __init__(self, models_dir: Path, *, proxy_url: str = "") -> None:
        self.models_dir = Path(models_dir).resolve()
        self.proxy_url = str(proxy_url or "").strip() or None
        self._installing = False
        self._phase = ""
        self._progress = 0.0
        self._error = ""
        # Deep SHA-256 verification is expensive (~175 MB), so remember the
        # last result keyed by the directory's metadata + per-file size/mtime
        # signature. Polling reuses the result until a file actually changes;
        # any touch/rewrite invalidates it and forces a re-hash.
        self._verified_cache: dict[str, tuple[tuple[Any, ...], bool, tuple[str, ...]]] = {}

    def model_dir(self, model_id: str = MODEL_ID) -> Path:
        clean = str(model_id or MODEL_ID).strip()
        if clean != MODEL_ID:
            raise LocalTtsModelError(_t("tts.service.local_unsupported_model", model=clean))
        return (self.models_dir / clean).resolve()

    def _read_meta(self, directory: Path) -> dict[str, Any]:
        meta_path = directory / INSTALL_META
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _file_sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(HASH_CHUNK_BYTES)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    @staticmethod
    def _signature(directory: Path, wanted: tuple[str, ...]) -> tuple[Any, ...]:
        """Small identity tuple for one installed tree.

        Metadata mtime plus every file's size/mtime is enough to notice a
        touch, rewrite or replacement without reading the file bytes.
        """

        meta_path = directory / INSTALL_META
        try:
            meta_mtime = meta_path.stat().st_mtime_ns
        except OSError:
            meta_mtime = -1
        entries: list[tuple[str, int, int]] = []
        for rel in wanted:
            try:
                stat = (directory / rel).stat()
                entries.append((rel, stat.st_size, stat.st_mtime_ns))
            except OSError:
                entries.append((rel, -1, -1))
        return (str(directory), meta_mtime, tuple(entries), tuple(sorted(PINNED_FILE_SHA256.items())))

    def _verify_file_bytes(
        self,
        directory: Path,
        wanted: tuple[str, ...],
        signature: tuple[Any, ...],
    ) -> tuple[bool, list[str]]:
        """Compare real file bytes against the pinned digests (with cache)."""

        cached = self._verified_cache.get(str(directory))
        if cached is not None and cached[0] == signature:
            return cached[1], list(cached[2])
        mismatched: list[str] = []
        for rel in wanted:
            pinned = PINNED_FILE_SHA256.get(rel, "")
            if not pinned:
                mismatched.append(rel)
                continue
            try:
                actual = self._file_sha256(directory / rel)
            except OSError:
                mismatched.append(rel)
                continue
            if actual != pinned:
                mismatched.append(rel)
        ok = not mismatched
        self._verified_cache[str(directory)] = (signature, ok, tuple(mismatched))
        return ok, mismatched

    def _remember_verified(self, directory: Path) -> None:
        """Seed the cache after the download path hashed every byte itself."""

        wanted = (*REQUIRED_FILES, *ESPEAK_FILES)
        self._verified_cache[str(directory)] = (self._signature(directory, wanted), True, ())

    def verify_installed(self, model_id: str = MODEL_ID) -> dict[str, Any]:
        directory = self.model_dir(model_id)
        wanted = (*REQUIRED_FILES, *ESPEAK_FILES)
        meta = self._read_meta(directory)
        missing: list[str] = []
        empty: list[str] = []
        sizes: dict[str, int] = {}
        for rel in wanted:
            target = directory / rel
            try:
                if not target.is_file():
                    missing.append(rel)
                    continue
                size = target.stat().st_size
            except OSError:
                missing.append(rel)
                continue
            sizes[rel] = size
            if size <= 0:
                empty.append(rel)

        recorded_files = meta.get("files") if isinstance(meta.get("files"), dict) else {}
        metadata_complete = bool(recorded_files)
        size_mismatch: list[str] = []
        hash_mismatch: list[str] = []
        for rel in (*REQUIRED_FILES, *ESPEAK_FILES):
            recorded = recorded_files.get(rel) if isinstance(recorded_files, dict) else None
            if isinstance(recorded, dict):
                raw_size = recorded.get("size")
                recorded_sha = str(recorded.get("sha256") or "").strip().lower()
            else:
                # Legacy INSTALL.json recorded a bare size (or nothing) and no digest.
                raw_size = recorded
                recorded_sha = ""
            try:
                expected_size = int(raw_size or 0)
            except (TypeError, ValueError):
                expected_size = 0
            if not recorded_sha:
                metadata_complete = False
            pinned = PINNED_FILE_SHA256.get(rel, "")
            if recorded_sha and recorded_sha != pinned:
                hash_mismatch.append(rel)
            actual_size = sizes.get(rel)
            if actual_size is not None and expected_size > 0 and actual_size != expected_size:
                size_mismatch.append(rel)

        # Metadata consistency (sizes + recorded digests) is only a cheap
        # pre-check. It can never prove the bytes are intact: an empty or
        # same-length corrupt file passes it. Actual SHA-256 verification runs
        # whenever the cheap checks pass and is cached by the signature above.
        verified = False
        if not (missing or empty or size_mismatch or hash_mismatch):
            signature = self._signature(directory, wanted)
            verified, mismatched = self._verify_file_bytes(directory, wanted, signature)
            if not verified:
                hash_mismatch.extend(item for item in mismatched if item not in hash_mismatch)

        metadata_state = "missing" if not meta else ("ok" if metadata_complete else "legacy")
        installed = (
            not missing
            and not empty
            and not size_mismatch
            and not hash_mismatch
            and verified
        )
        runtime = check_local_tts_runtime()
        installed_bytes = int(meta.get("total_bytes") or 0) if installed else 0
        if installed and installed_bytes <= 0:
            installed_bytes = sum(sizes.values())
        return {
            "model_id": MODEL_ID,
            "label": _t("tts.service.local_label"),
            "license": MODEL_LICENSE,
            "installed": installed,
            "ready": installed and runtime.available,
            "runtime_available": runtime.available,
            "runtime_detail": runtime.detail,
            "runtime_install_hint": runtime.install_hint,
            "approx_bytes": MODEL_APPROX_BYTES,
            "installed_bytes": installed_bytes,
            "installed_at": str(meta.get("installed_at") or "") if installed else "",
            "source": str(meta.get("source") or f"https://huggingface.co/{MODEL_REPO}"),
            "verified": installed,
            "metadata_state": metadata_state,
            "needs_repair": installed and metadata_state != "ok",
            "missing": missing,
            "empty": empty,
            "size_mismatch": size_mismatch,
            "hash_mismatch": hash_mismatch,
            "speakers": SPEAKER_COUNT,
            "sample_rate": SAMPLE_RATE,
            "installing": self._installing,
            "phase": self._phase,
            "progress": round(self._progress, 3),
            "error": self._error,
        }

    def _dir_lock(self) -> threading.RLock:
        key = str(self.models_dir)
        with _MANAGER_LOCKS_GUARD:
            lock = _MANAGER_LOCKS.get(key)
            if lock is None:
                lock = _MANAGER_LOCKS[key] = threading.RLock()
            return lock

    async def install(self, *, sources: tuple[str, ...] = MODEL_SOURCES) -> dict[str, Any]:
        with self._dir_lock():
            if self._installing:
                raise LocalTtsModelError(_t("tts.service.local_installing"))
            self._installing = True
        self._phase = "downloading"
        self._progress = 0.0
        self._error = ""
        target_dir = self.model_dir(MODEL_ID)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        try:
            free_bytes = shutil.disk_usage(self.models_dir).free
            required_bytes = MODEL_APPROX_BYTES * 2
            if free_bytes < required_bytes:
                raise LocalTtsModelError(
                    _t("tts.service.local_disk_space_low", required_mb=int(required_bytes // (1024 * 1024)))
                )
        except OSError:
            pass
        staging = self.models_dir / f".staging-{MODEL_ID}-{uuid.uuid4().hex[:8]}"
        last_error: Exception | None = None
        wanted = (*REQUIRED_FILES, *ESPEAK_FILES)
        try:
            for base_url in sources:
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
                staging.mkdir(parents=True, exist_ok=True)
                try:
                    files_meta = await self._download_from_source(base_url, wanted, staging)
                    total_bytes = sum(int(item["size"]) for item in files_meta.values())
                    meta = {
                        "model_id": MODEL_ID,
                        "repo": MODEL_REPO,
                        "revision": MODEL_REVISION,
                        "license": MODEL_LICENSE,
                        "source": f"{base_url.rstrip('/')}/{MODEL_REPO}",
                        "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "total_bytes": total_bytes,
                        "files": files_meta,
                    }
                    (staging / INSTALL_META).write_text(
                        json.dumps(meta, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    self._phase = "verifying"
                    with self._dir_lock():
                        self._atomic_replace(staging, target_dir)
                        # _download_from_source hashed every byte against the
                        # pinned digests, so the freshly published tree needs
                        # no second full hash pass.
                        self._remember_verified(target_dir)
                    self._progress = 1.0
                    self._phase = "installed"
                    return self.verify_installed(MODEL_ID)
                except Exception as exc:
                    last_error = exc
                    continue
            raise LocalTtsModelError(_t("tts.service.local_download_failed", detail=str(last_error)))
        except Exception as exc:
            self._error = str(exc)
            self._phase = "failed"
            raise
        finally:
            with self._dir_lock():
                self._installing = False
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    async def _download_from_source(
        self,
        base_url: str,
        files: tuple[str, ...],
        staging: Path,
    ) -> dict[str, dict[str, Any]]:
        timeout = aiohttp.ClientTimeout(total=600, connect=20)
        recorded: dict[str, dict[str, Any]] = {}
        total_files = max(1, len(files))
        total_written = 0
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for idx, rel in enumerate(files):
                encoded_rel = "/".join(quote(part, safe="") for part in rel.split("/"))
                url = f"{base_url.rstrip('/')}/{MODEL_REPO}/resolve/{MODEL_REVISION}/{encoded_rel}"
                dest = staging / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                sha256 = hashlib.sha256()
                written = 0
                async with session.get(url, proxy=self.proxy_url, allow_redirects=True) as resp:
                    if resp.status >= 400:
                        raise LocalTtsModelError(
                            _t("tts.service.local_download_http", status=resp.status, file=rel, source=base_url)
                        )
                    # Only the pinned digest is authoritative. Mirror/CDN ETags
                    # (e.g. HuggingFace Xet xorb hashes) are not the file SHA-256,
                    # so an ETag-based check fails permanently on those sources.
                    pinned_sha = PINNED_FILE_SHA256.get(rel, "")
                    with dest.open("wb") as handle:
                        async for chunk in resp.content.iter_chunked(128 * 1024):
                            if not chunk:
                                continue
                            written += len(chunk)
                            total_written += len(chunk)
                            if written > MAX_SINGLE_FILE_BYTES or total_written > MAX_TOTAL_DOWNLOAD_BYTES:
                                raise LocalTtsModelError(_t("tts.service.local_file_too_large", file=rel))
                            handle.write(chunk)
                            sha256.update(chunk)
                if written <= 0:
                    raise LocalTtsModelError(_t("tts.service.local_download_empty", file=rel))
                actual_sha = sha256.hexdigest()
                if pinned_sha and actual_sha != pinned_sha:
                    raise LocalTtsModelError(_t("tts.service.local_hash_mismatch", file=rel))
                recorded[rel] = {"size": written, "sha256": actual_sha}
                self._progress = (idx + 1) / total_files
        return recorded

    def _atomic_replace(self, staging: Path, target_dir: Path) -> None:
        backup: Path | None = None
        if target_dir.exists():
            backup = self.models_dir / f".backup-{MODEL_ID}-{uuid.uuid4().hex[:8]}"
            target_dir.rename(backup)
        try:
            staging.rename(target_dir)
        except Exception:
            if backup is not None and backup.exists() and not target_dir.exists():
                backup.rename(target_dir)
            raise
        else:
            if backup is not None and backup.exists():
                shutil.rmtree(backup, ignore_errors=True)

    def uninstall(self, *, active_provider: str = "") -> dict[str, Any]:
        with self._dir_lock():
            if self._installing:
                raise LocalTtsModelError(_t("tts.service.local_uninstall_while_installing"))
            if active_provider == "local-kokoro":
                raise LocalTtsModelError(_t("tts.service.local_uninstall_active"))
            target_dir = self.model_dir(MODEL_ID)
            if target_dir.exists():
                shutil.rmtree(target_dir)
            self._verified_cache.pop(str(target_dir), None)
            self._error = ""
            self._phase = ""
            self._progress = 0.0
            return self.verify_installed(MODEL_ID)
