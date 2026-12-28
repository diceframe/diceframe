"""On-demand local Kokoro TTS model catalog, verification, download and removal.

Weights (~175 MB) and the optional ``sherpa-onnx`` runtime are NEVER bundled
into the repository, portable packages or base Docker images. They are
downloaded into the runtime data directory only when an administrator opts in.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import stat
import zipfile
import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from src.localization.messages import t as _t
from src.net.downloads import tts_manifest_timeout, tts_weight_timeout
from .runtime_install import (
    LocalTtsRuntimeError,
    LocalTtsRuntimeOwner,
    RuntimeStatus,
    install_hint,
    runtime_root,
)


MODEL_ID = "kokoro-int8-multi-lang-v1_1"
MODEL_LICENSE = "Apache-2.0"
MODEL_REPO = "csukuangfj/kokoro-int8-multi-lang-v1_1"
# Pinned Hugging Face commit: the hashes below belong to THIS revision. Requests
# to every source use it, so an upstream `main` change can never silently break
# an install that already has a fixed hash list.
MODEL_REVISION = "1355334be009ccce397060ee639a874137a128fa"
#: Bootstrap sources bundled with the client. The live list is published in
#: ``diceframe-models`` and fetched at install time; this file only keeps an
#: install working when the catalog repository is unreachable.
_DEFAULT_SOURCES_PATH = Path(__file__).with_name("default_kokoro_sources.json")
DEFAULT_MODEL_SOURCES = tuple(
    str(item).strip().rstrip("/")
    for item in (
        json.loads(_DEFAULT_SOURCES_PATH.read_text(encoding="utf-8")).get("sources") or []
    )
    if isinstance(item, str) and item.strip()
)
TTS_SOURCE_MANIFEST_URL = (
    "https://raw.githubusercontent.com/diceframe/diceframe-models/main/"
    "tts/kokoro-int8-multi-lang-v1_1.json"
)
MAX_SOURCE_MANIFEST_BYTES = 64 * 1024
MAX_MODEL_SOURCES = 8
# Backwards-compatible name used by install() and tests.
MODEL_SOURCES = DEFAULT_MODEL_SOURCES


def _trusted_model_source(hostname: str) -> bool:
    host = str(hostname or "").lower().strip()
    return bool(host) and (
        host in {
            "huggingface.co",
            "hf-mirror.com",
            "diceframe.com",
            "github.com",
            "raw.githubusercontent.com",
            "objects.githubusercontent.com",
            "release-assets.githubusercontent.com",
        }
        or host.endswith(".huggingface.co")
        or host.endswith(".hf-mirror.com")
        or host.endswith(".hf.co")
        or host.endswith(".diceframe.com")
        or host.endswith(".githubusercontent.com")
    )


def validate_custom_kokoro_source(raw: str) -> str:
    url = str(raw or "").strip().rstrip("/")
    parsed = urlsplit(url)
    host = str(parsed.hostname or "").lower()
    if parsed.scheme not in {"https", "http"} or not host:
        raise LocalTtsModelError(_t("tts.service.local_download_failed", detail="custom mirror url must be http(s)"))
    if parsed.scheme == "http" and host not in {"localhost", "127.0.0.1", "::1"} and not host.startswith(("10.", "192.168.", "172.")):
        raise LocalTtsModelError(_t("tts.service.local_download_failed", detail="custom mirror url must use https unless local/LAN"))
    return url


def _validated_sources(raw: Any) -> tuple[str, ...]:
    """A manifest may only point at HTTPS model mirrors we trust."""

    if (
        not isinstance(raw, dict)
        or raw.get("schema_version") != 1
        or str(raw.get("model_id") or "") != MODEL_ID
    ):
        return ()
    entries = raw.get("sources")
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_MODEL_SOURCES:
        return ()
    result: list[str] = []
    for item in entries:
        url = str(item or "").strip().rstrip("/")
        parsed = urlsplit(url)
        if parsed.scheme != "https" or not parsed.hostname:
            return ()
        if not _trusted_model_source(parsed.hostname):
            return ()
        if url and url not in result:
            result.append(url)
    return tuple(result)
MODEL_APPROX_BYTES = 183_000_000
MAX_SINGLE_FILE_BYTES = 260 * 1024 * 1024
MAX_TOTAL_DOWNLOAD_BYTES = 320 * 1024 * 1024
MAX_MODEL_ARCHIVE_BYTES = 320 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 512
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
    """Availability of the optional runtime, with the state that produced it."""

    available: bool
    detail: str
    install_hint: str = ""
    state: str = ""
    version: str = ""
    origin: str = ""
    installable: bool = False
    error: str = ""


def _runtime_info(status: RuntimeStatus) -> LocalTtsRuntimeInfo:
    return LocalTtsRuntimeInfo(
        available=status.available,
        detail=status.detail,
        install_hint=status.install_hint or install_hint(),
        state=status.state,
        version=status.version,
        origin=status.origin,
        installable=status.installable,
        error=status.error,
    )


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


class _DownloadHTTPError(LocalTtsModelError):
    """One source answered with an HTTP error; callers decide whether to retry."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = int(status)


class LocalKokoroModelManager:
    """Manage on-demand download, verification and deletion of Kokoro weights."""

    def __init__(
        self,
        models_dir: Path,
        *,
        proxy_url: str = "",
        runtime: LocalTtsRuntimeOwner | None = None,
    ) -> None:
        self.models_dir = Path(models_dir).resolve()
        self.proxy_url = str(proxy_url or "").strip() or None
        # The runtime lives in its own directory under the data directory; the
        # model directory only owns the downloaded weights.
        self.runtime = runtime or LocalTtsRuntimeOwner(
            runtime_root(self.models_dir),
            proxy_url=self.proxy_url,
        )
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

    def verify_installed(
        self,
        model_id: str = MODEL_ID,
        *,
        worker_generation: str = "",
    ) -> dict[str, Any]:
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
        runtime = _runtime_info(
            self.runtime.status(model_dir=directory, worker_generation=worker_generation)
        )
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
            "runtime_state": runtime.state,
            "runtime_version": runtime.version,
            "runtime_origin": runtime.origin,
            "runtime_installable": runtime.installable,
            "runtime_error": runtime.error,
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

    def runtime_generation(self) -> str:
        """Identity of the published runtime, used to detect stale workers."""

        return self.runtime.generation()

    async def install_runtime(self) -> dict[str, Any]:
        """Install the pinned optional runtime into its dedicated directory.

        The inference probe only runs when the weights themselves are present and
        verified, otherwise it would report a runtime failure for a missing model.
        """

        model_dir: Path | None = None
        try:
            if self.verify_installed(MODEL_ID)["installed"]:
                model_dir = self.model_dir(MODEL_ID)
        except LocalTtsModelError:
            model_dir = None
        try:
            result = await self.runtime.install(model_dir=model_dir)
        except LocalTtsRuntimeError as exc:
            raise LocalTtsModelError(str(exc)) from exc
        return result

    def close(self) -> None:
        self.runtime.cancel_install_sync()

    async def install(
        self,
        *,
        sources: tuple[str, ...] | None = None,
        custom_source_url: str = "",
    ) -> dict[str, Any]:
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
        base_sources = tuple(sources) if sources else await self._resolve_sources()
        custom = validate_custom_kokoro_source(custom_source_url) if str(custom_source_url or "").strip() else ""
        chosen = tuple(dict.fromkeys(([custom] if custom else []) + list(base_sources)))
        if not chosen:
            raise LocalTtsModelError(_t("tts.service.local_download_failed", detail="no model source"))
        staging = self.models_dir / f".staging-{MODEL_ID}-{uuid.uuid4().hex[:8]}"
        wanted = (*REQUIRED_FILES, *ESPEAK_FILES)
        try:
            staging.mkdir(parents=True, exist_ok=True)
            files_meta, used = await self._download_files(chosen, wanted, staging)
            total_bytes = sum(int(item["size"]) for item in files_meta.values())
            meta = {
                "model_id": MODEL_ID,
                "repo": MODEL_REPO,
                "revision": MODEL_REVISION,
                "license": MODEL_LICENSE,
                "source": f"{used[0].rstrip('/')}/{MODEL_REPO}",
                "sources": list(chosen),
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
                # _download_files hashed every byte against the pinned
                # digests, so the freshly published tree needs no second pass.
                self._remember_verified(target_dir)
            self._progress = 1.0
            self._phase = "installed"
            return self.verify_installed(MODEL_ID)
        except Exception as exc:
            self._error = str(exc)
            self._phase = "failed"
            raise
        finally:
            with self._dir_lock():
                self._installing = False
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    async def _fetch_source_manifest(self) -> dict[str, Any] | None:
        """Read the live source list from diceframe-models; failure is silent."""

        timeout = tts_manifest_timeout()
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(
                    TTS_SOURCE_MANIFEST_URL,
                    proxy=self.proxy_url,
                    allow_redirects=True,
                ) as response:
                    if response.status != 200:
                        return None
                    payload = await response.content.read(MAX_SOURCE_MANIFEST_BYTES + 1)
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            return None
        if len(payload) > MAX_SOURCE_MANIFEST_BYTES:
            return None
        try:
            data = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    async def _resolve_sources(self) -> tuple[str, ...]:
        """Prefer the repository's list, then append the bundled bootstrap."""

        from_manifest = _validated_sources(await self._fetch_source_manifest())
        if not from_manifest:
            return DEFAULT_MODEL_SOURCES
        merged = list(from_manifest)
        for default in DEFAULT_MODEL_SOURCES:
            if default not in merged:
                merged.append(default)
        return tuple(merged)

    async def _download_files(
        self,
        sources: tuple[str, ...],
        files: tuple[str, ...],
        staging: Path,
    ) -> tuple[dict[str, dict[str, Any]], list[str]]:
        """Download file by file, so one bad source never re-fetches the rest."""

        timeout = tts_weight_timeout()
        recorded: dict[str, dict[str, Any]] = {}
        order = list(dict.fromkeys(str(item).rstrip("/") for item in sources if str(item).strip()))
        last_error: Exception | None = None
        total_files = max(1, len(files))
        async with aiohttp.ClientSession(timeout=timeout) as session:
            for idx, rel in enumerate(files):
                dest = staging / rel
                for base_url in list(order):
                    completed = False
                    for attempt in range(2):
                        try:
                            recorded[rel] = await self._download_file(session, base_url, rel, dest)
                            completed = True
                            break
                        except _DownloadHTTPError as exc:
                            last_error = exc
                            retry = attempt == 0 and (exc.status == 429 or exc.status >= 500)
                        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                            last_error = exc
                            retry = attempt == 0
                        except Exception as exc:  # hash/size/policy failures: try another source
                            last_error = exc
                            retry = False
                        if not retry:
                            break
                        await asyncio.sleep(0.4)
                    if completed:
                        total_written = sum(int(item["size"]) for item in recorded.values())
                        if total_written > MAX_TOTAL_DOWNLOAD_BYTES:
                            raise LocalTtsModelError(
                                _t("tts.service.local_file_too_large", file=rel)
                            )
                        if order and order[0] != base_url:
                            order.remove(base_url)
                            order.insert(0, base_url)
                        break
                    try:
                        dest.unlink()
                    except OSError:
                        pass
                else:
                    raise LocalTtsModelError(
                        _t("tts.service.local_download_failed", detail=str(last_error))
                    ) from last_error
                self._progress = (idx + 1) / total_files
        return recorded, order

    def install_from_zip(self, payload: bytes) -> dict[str, Any]:
        """Install the official file set from a user-supplied ZIP archive.

        The archive may contain the files at its root or under one package
        folder. Only the required files are extracted, and every byte is
        checked against the pinned SHA-256 before the staging tree is
        published atomically.
        """

        with self._dir_lock():
            if self._installing:
                raise LocalTtsModelError(_t("tts.service.local_installing"))
            self._installing = True
        self._phase = "installing"
        self._progress = 0.0
        self._error = ""
        target_dir = self.model_dir(MODEL_ID)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        staging = self.models_dir / f".staging-{MODEL_ID}-{uuid.uuid4().hex[:8]}"
        wanted = (*REQUIRED_FILES, *ESPEAK_FILES)
        try:
            if not payload:
                raise LocalTtsModelError(_t("tts.service.local_archive_empty"))
            if len(payload) > MAX_MODEL_ARCHIVE_BYTES:
                raise LocalTtsModelError(
                    _t("tts.service.local_archive_too_large", max_mb=MAX_MODEL_ARCHIVE_BYTES // (1024 * 1024))
                )
            try:
                archive = zipfile.ZipFile(io.BytesIO(payload))
            except zipfile.BadZipFile as exc:
                raise LocalTtsModelError(_t("tts.service.local_archive_invalid")) from exc
            with archive:
                infos = [info for info in archive.infolist() if not info.is_dir()]
                if len(infos) > MAX_ARCHIVE_ENTRIES:
                    raise LocalTtsModelError(_t("tts.service.local_archive_too_many"))
                total_size = 0
                names: dict[str, zipfile.ZipInfo] = {}
                for info in infos:
                    name = str(info.filename or "").replace("\\", "/").strip("/")
                    parts = name.split("/")
                    if (
                        not name
                        or name.startswith("/")
                        or any(part in {"", ".", ".."} for part in parts)
                        or info.flag_bits & 0x1
                        or stat.S_ISLNK(info.external_attr >> 16)
                    ):
                        raise LocalTtsModelError(_t("tts.service.local_archive_unsafe", file=info.filename))
                    total_size += int(info.file_size or 0)
                    if total_size > MAX_TOTAL_DOWNLOAD_BYTES:
                        raise LocalTtsModelError(_t("tts.service.local_archive_too_large", max_mb=MAX_TOTAL_DOWNLOAD_BYTES // (1024 * 1024)))
                    names[name] = info
                resolved: dict[str, tuple[str, zipfile.ZipInfo]] = {}
                for rel in wanted:
                    candidates = [
                        (name, info) for name, info in names.items()
                        if name == rel or name.endswith("/" + rel)
                    ]
                    if not candidates:
                        raise LocalTtsModelError(_t("tts.service.local_archive_missing", file=rel))
                    candidates.sort(key=lambda item: len(item[0]))
                    if len(candidates) > 1 and len(candidates[0][0]) == len(candidates[1][0]):
                        raise LocalTtsModelError(_t("tts.service.local_archive_ambiguous", file=rel))
                    resolved[rel] = candidates[0]
                staging.mkdir(parents=True, exist_ok=True)
                recorded: dict[str, dict[str, Any]] = {}
                for index, rel in enumerate(wanted):
                    name, info = resolved[rel]
                    dest = staging / rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    digest = hashlib.sha256()
                    written = 0
                    with archive.open(info) as source, dest.open("wb") as handle:
                        while True:
                            chunk = source.read(128 * 1024)
                            if not chunk:
                                break
                            written += len(chunk)
                            if written > MAX_SINGLE_FILE_BYTES:
                                raise LocalTtsModelError(_t("tts.service.local_file_too_large", file=rel))
                            handle.write(chunk)
                            digest.update(chunk)
                    if written <= 0:
                        raise LocalTtsModelError(_t("tts.service.local_download_empty", file=rel))
                    actual_sha = digest.hexdigest()
                    pinned_sha = PINNED_FILE_SHA256.get(rel, "")
                    if pinned_sha and actual_sha != pinned_sha:
                        raise LocalTtsModelError(_t("tts.service.local_hash_mismatch", file=rel))
                    recorded[rel] = {"size": written, "sha256": actual_sha}
                    self._progress = (index + 1) / max(1, len(wanted))
            meta = {
                "model_id": MODEL_ID,
                "repo": MODEL_REPO,
                "revision": MODEL_REVISION,
                "license": MODEL_LICENSE,
                "source": "local-archive",
                "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "total_bytes": sum(int(item["size"]) for item in recorded.values()),
                "files": recorded,
            }
            (staging / INSTALL_META).write_text(
                json.dumps(meta, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            self._phase = "verifying"
            with self._dir_lock():
                self._atomic_replace(staging, target_dir)
                self._remember_verified(target_dir)
            self._progress = 1.0
            self._phase = "installed"
            return self.verify_installed(MODEL_ID)
        except Exception as exc:
            self._error = str(exc)
            self._phase = "failed"
            raise
        finally:
            with self._dir_lock():
                self._installing = False
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    async def _download_file(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        rel: str,
        dest: Path,
    ) -> dict[str, Any]:
        encoded_rel = "/".join(quote(part, safe="") for part in rel.split("/"))
        clean_base = base_url.rstrip("/")
        hf_url = f"{clean_base}/{MODEL_REPO}/resolve/{MODEL_REVISION}/{encoded_rel}"
        flat_url = f"{clean_base}/{encoded_rel}"
        # GitHub Release / custom flat mirror bases use `<base>/<rel>` directly; HF mirrors use `<base>/<repo>/resolve/<rev>/<rel>`.
        candidate_urls = [flat_url] if "/releases/download/" in clean_base else [hf_url, flat_url]
        dest.parent.mkdir(parents=True, exist_ok=True)
        last_http_error: _DownloadHTTPError | None = None
        for idx, url in enumerate(candidate_urls):
            sha256 = hashlib.sha256()
            written = 0
            async with session.get(url, proxy=self.proxy_url, allow_redirects=True) as resp:
                if resp.status >= 400:
                    last_http_error = _DownloadHTTPError(
                        resp.status,
                        _t("tts.service.local_download_http", status=resp.status, file=rel, source=base_url),
                    )
                    if resp.status == 404 and idx + 1 < len(candidate_urls):
                        continue
                    raise last_http_error
                # Only the pinned digest is authoritative. Mirror/CDN ETags
                # (e.g. HuggingFace Xet xorb hashes) are not the file SHA-256.
                pinned_sha = PINNED_FILE_SHA256.get(rel, "")
                with dest.open("wb") as handle:
                    async for chunk in resp.content.iter_chunked(128 * 1024):
                        if not chunk:
                            continue
                        written += len(chunk)
                        if written > MAX_SINGLE_FILE_BYTES:
                            raise LocalTtsModelError(_t("tts.service.local_file_too_large", file=rel))
                        handle.write(chunk)
                        sha256.update(chunk)
            if written <= 0:
                raise LocalTtsModelError(_t("tts.service.local_download_empty", file=rel))
            actual_sha = sha256.hexdigest()
            if pinned_sha and actual_sha != pinned_sha:
                raise LocalTtsModelError(_t("tts.service.local_hash_mismatch", file=rel))
            return {"size": written, "sha256": actual_sha}
        assert last_http_error is not None
        raise last_http_error

    async def _download_from_source(
        self,
        base_url: str,
        files: tuple[str, ...],
        staging: Path,
    ) -> dict[str, dict[str, Any]]:
        recorded, _ = await self._download_files((base_url,), files, staging)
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
