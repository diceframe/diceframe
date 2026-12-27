"""Pure-Python PEP 503/427 wheel installer for the optional sherpa-onnx TTS runtime.

Allows one-click offline TTS runtime installation in *every* deployment mode —
including Windows portable embedded Python and stripped Docker images that do
not bundle ``pip``.

Security & reliability invariants:
- Downloads only pinned package versions from PEP 503 Simple indices using
  ``src.net.downloads`` timeout/streaming helpers (with mirror fallback).
- Verifies SHA-256 digests whenever advertised by the index (fail closed on
  mismatch) and enforces strict compressed/uncompressed size and entry caps.
- Extracts into an isolated staging directory with full path-traversal and
  symlink rejection; never mutates system or application ``site-packages``.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import io
import os
import platform
import re
import stat
import sys
import urllib.parse
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping, Sequence

import aiohttp

from src.localization.messages import t as _t
from src.net.downloads import read_response_bytes, small_fetch_timeout, tts_weight_timeout

DEFAULT_PYPI_SIMPLE_MIRRORS: tuple[str, ...] = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple",
    "https://pypi.org/simple",
)

MAX_WHEEL_COMPRESSED_BYTES = 250 * 1024 * 1024
MAX_WHEEL_UNCOMPRESSED_BYTES = 600 * 1024 * 1024
MAX_WHEEL_ENTRIES = 8000

_HREF_RE = re.compile(r"""href\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.IGNORECASE)
_WHEEL_NAME_RE = re.compile(
    r"^(?P<dist>[A-Za-z0-9._-]+?)-(?P<ver>[A-Za-z0-9.!+_]+?)(?:-(?P<build>[0-9][A-Za-z0-9_]*))?-"
    r"(?P<py>[A-Za-z0-9._]+)-(?P<abi>[A-Za-z0-9._]+)-(?P<plat>[A-Za-z0-9._]+)\.whl$"
)
_MANYLINUX_RE = re.compile(r"^manylinux(?:_(\d+)_(\d+)|2014|2010|1)_([a-z0-9_]+)$")
_MACOSX_RE = re.compile(r"^macosx_(\d+)_(\d+)_([a-z0-9_]+)$")


@dataclass(frozen=True)
class WheelCandidate:
    filename: str
    url: str
    sha256: str
    priority: int


def _normalize_pkg(name: str) -> str:
    return re.sub(r"[-_.]+", "-", str(name or "")).strip("-").lower()


def _normalize_dist(name: str) -> str:
    return re.sub(r"[-_.]+", "_", str(name or "")).strip("_").lower()


def _glibc_version() -> tuple[int, int] | None:
    try:
        name, release = platform.libc_ver()
    except (OSError, ValueError):
        return None
    if str(name).lower() != "glibc":
        return None
    parts = re.findall(r"\d+", str(release or ""))
    if len(parts) < 2:
        return None
    return (int(parts[0]), int(parts[1]))


def _macos_version() -> tuple[int, int]:
    raw = platform.mac_ver()[0] or "11.0"
    parts = re.findall(r"\d+", raw)
    major = int(parts[0]) if len(parts) >= 1 else 11
    minor = int(parts[1]) if len(parts) >= 2 else 0
    return (major, minor)


def _match_platform_tag(
    tag: str,
    *,
    platform_name: str,
    arch: str,
    glibc: tuple[int, int] | None,
    macos_ver: tuple[int, int],
) -> int | None:
    """Return preference score (higher is better) if ``tag`` runs on this host, else None."""
    clean = tag.lower()
    if clean == "any":
        return 10
    if platform_name == "win32":
        if arch in {"amd64", "x86_64"} and clean == "win_amd64":
            return 100
        if arch == "arm64" and clean == "win_arm64":
            return 100
        if arch in {"x86", "i386"} and clean == "win32":
            return 100
        return None
    if platform_name == "darwin":
        m = _MACOSX_RE.match(clean)
        if not m:
            return None
        ver = (int(m.group(1)), int(m.group(2)))
        w_arch = m.group(3)
        if ver > macos_ver:
            return None
        if arch == "arm64":
            if w_arch == "arm64":
                return 100
            if w_arch == "universal2":
                return 90
        elif arch in {"x86_64", "amd64"}:
            if w_arch == "x86_64":
                return 100
            if w_arch == "universal2":
                return 90
        return None
    if platform_name.startswith("linux"):
        norm_arch = "x86_64" if arch in {"amd64", "x86_64"} else "aarch64" if arch in {"arm64", "aarch64"} else arch
        if clean == f"linux_{norm_arch}":
            return 80
        m = _MANYLINUX_RE.match(clean)
        if not m or glibc is None:
            return None
        w_arch = m.group(3)
        if w_arch != norm_arch:
            return None
        if clean.startswith("manylinux2014_"):
            req = (2, 17)
        elif clean.startswith("manylinux2010_"):
            req = (2, 12)
        elif clean.startswith("manylinux1_"):
            req = (2, 5)
        else:
            req = (int(m.group(1)), int(m.group(2)))
        if req <= glibc:
            return 100 + req[0] * 10 + req[1]
        return None
    return None


def _match_py_abi(py_tag: str, abi_tag: str, *, major: int, minor: int) -> int | None:
    py_parts = set(py_tag.lower().split("."))
    abi_parts = set(abi_tag.lower().split("."))
    cp_tag = f"cp{major}{minor}"
    py_ver = f"py{major}{minor}"
    py_maj = f"py{major}"

    if cp_tag in py_parts and cp_tag in abi_parts:
        return 300
    if "abi3" in abi_parts:
        for p in py_parts:
            if p.startswith("cp") and p[2:].isdigit():
                p_maj = int(p[2])
                p_min = int(p[3:]) if len(p) > 3 else 0
                if p_maj == major and p_min <= minor:
                    return 250
    if "none" in abi_parts:
        if cp_tag in py_parts or py_ver in py_parts:
            return 200
        if py_maj in py_parts:
            return 150
    return None


def select_best_wheel(
    index_html: str,
    base_url: str,
    *,
    package: str,
    version: str,
    platform_name: str | None = None,
    machine: str | None = None,
    python_version: tuple[int, int] | None = None,
    glibc: tuple[int, int] | None = None,
    macos_ver: tuple[int, int] | None = None,
) -> WheelCandidate | None:
    """Select the highest-priority compatible wheel for ``package==version`` from PEP 503 HTML."""
    want_dist = _normalize_dist(package)
    p_name = (platform_name or sys.platform).lower()
    arch = (machine or platform.machine() or "").lower()
    py_ver = python_version or (sys.version_info[0], sys.version_info[1])
    host_glibc = glibc if glibc is not None else (_glibc_version() if p_name.startswith("linux") else None)
    host_macos = macos_ver if macos_ver is not None else (_macos_version() if p_name == "darwin" else (11, 0))

    best: WheelCandidate | None = None
    for match in _HREF_RE.finditer(index_html):
        raw_href = html.unescape(match.group(1) or match.group(2) or "").strip()
        if not raw_href:
            continue
        resolved = urllib.parse.urljoin(base_url, raw_href)
        parsed = urllib.parse.urlsplit(resolved)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
            continue
        filename = urllib.parse.unquote(Path(parsed.path).name)
        if not filename.endswith(".whl"):
            continue
        wm = _WHEEL_NAME_RE.match(filename)
        if not wm:
            continue
        if _normalize_dist(wm.group("dist")) != want_dist or wm.group("ver") != version:
            continue
        py_score = _match_py_abi(wm.group("py"), wm.group("abi"), major=py_ver[0], minor=py_ver[1])
        if py_score is None:
            continue
        plat_scores = [
            s
            for pt in wm.group("plat").split(".")
            if (s := _match_platform_tag(pt, platform_name=p_name, arch=arch, glibc=host_glibc, macos_ver=host_macos))
            is not None
        ]
        if not plat_scores:
            continue

        sha256 = ""
        if parsed.fragment:
            for seg in parsed.fragment.split("&"):
                if seg.lower().startswith("sha256="):
                    candidate_hex = seg.split("=", 1)[1].strip().lower()
                    if re.fullmatch(r"[0-9a-f]{64}", candidate_hex):
                        sha256 = candidate_hex
                    break
        clean_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, parsed.query, ""))
        score = py_score + max(plat_scores)
        cand = WheelCandidate(filename=filename, url=clean_url, sha256=sha256, priority=score)
        if best is None or cand.priority > best.priority:
            best = cand
    return best


def candidate_index_urls(environ: Mapping[str, str] | None = None) -> list[str]:
    """Ordered PEP 503 Simple index roots honoring PIP_INDEX_URL / PIP_EXTRA_INDEX_URL."""
    env = environ if environ is not None else os.environ
    urls: list[str] = []
    for key in ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL"):
        raw = str(env.get(key) or "").strip()
        if raw:
            for item in raw.split():
                clean = item.rstrip("/")
                if clean.startswith(("http://", "https://")) and clean not in urls:
                    urls.append(clean)
    for mirror in DEFAULT_PYPI_SIMPLE_MIRRORS:
        clean = mirror.rstrip("/")
        if clean not in urls:
            urls.append(clean)
    return urls


def extract_wheel_safe(wheel_bytes: bytes, target_dir: Path, *, expected_sha256: str = "") -> None:
    """Verify SHA-256 (when provided) and safely extract a PEP 427 wheel into ``target_dir``."""
    if expected_sha256:
        actual = hashlib.sha256(wheel_bytes).hexdigest().lower()
        if actual != expected_sha256.lower():
            raise ValueError(_t("tts.service.local_hash_mismatch", file="wheel"))

    resolved_root = target_dir.resolve()
    resolved_root.mkdir(parents=True, exist_ok=True)
    total_uncompressed = 0

    try:
        zf = zipfile.ZipFile(io.BytesIO(wheel_bytes), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError(_t("tts.service.local_archive_invalid")) from exc

    with zf:
        infos = zf.infolist()
        if not infos:
            raise ValueError(_t("tts.service.local_archive_empty"))
        if len(infos) > MAX_WHEEL_ENTRIES:
            raise ValueError(_t("tts.service.local_archive_too_many"))

        validated: list[tuple[zipfile.ZipInfo, Path]] = []
        declared_total = 0
        for info in infos:
            # Reject symlinks inside wheels.
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                raise ValueError(_t("tts.service.local_archive_unsafe", file=info.filename))

            raw_name = info.filename.replace("\\", "/")
            if raw_name.startswith("/") or re.match(r"^[A-Za-z]:", raw_name):
                raise ValueError(_t("tts.service.local_archive_unsafe", file=info.filename))
            parts = [p for p in raw_name.split("/") if p not in ("", ".")]
            if not parts or any(p == ".." for p in parts):
                raise ValueError(_t("tts.service.local_archive_unsafe", file=info.filename))

            # Map PEP 427 *.data/(purelib|platlib)/* directly into target_dir.
            if parts[0].endswith(".data"):
                if len(parts) >= 3 and parts[1] in {"purelib", "platlib"}:
                    rel_parts = parts[2:]
                else:
                    # Skip non-library wheel data (headers/scripts/etc.) cleanly.
                    continue
            else:
                rel_parts = parts

            if not rel_parts:
                continue
            dest = (resolved_root.joinpath(*rel_parts)).resolve()
            try:
                dest.relative_to(resolved_root)
            except ValueError as exc:
                raise ValueError(_t("tts.service.local_archive_unsafe", file=info.filename)) from exc
            if not info.is_dir():
                declared_total += max(0, int(info.file_size))
                if declared_total > MAX_WHEEL_UNCOMPRESSED_BYTES:
                    raise ValueError(
                        _t("tts.service.local_archive_too_large", max_mb=MAX_WHEEL_UNCOMPRESSED_BYTES // (1024 * 1024))
                    )
            validated.append((info, dest))

        for info, dest in validated:
            if info.is_dir():
                dest.mkdir(parents=True, exist_ok=True)
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(dest, "wb") as dst:
                while True:
                    chunk = src.read(64 * 1024)
                    if not chunk:
                        break
                    total_uncompressed += len(chunk)
                    if total_uncompressed > MAX_WHEEL_UNCOMPRESSED_BYTES:
                        raise ValueError(
                            _t("tts.service.local_archive_too_large", max_mb=MAX_WHEEL_UNCOMPRESSED_BYTES // (1024 * 1024))
                        )
                    dst.write(chunk)


async def _default_fetch_text(session: aiohttp.ClientSession, url: str) -> str:
    async with session.get(
        url,
        headers={"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
        timeout=small_fetch_timeout(),
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        return await resp.text(errors="replace")


async def _default_fetch_bytes(session: aiohttp.ClientSession, url: str) -> bytes:
    async with session.get(url, timeout=tts_weight_timeout()) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        return await read_response_bytes(resp, max_bytes=MAX_WHEEL_COMPRESSED_BYTES)


async def install_wheels_direct(
    staging_dir: Path,
    *,
    packages: Sequence[str],
    version: str,
    environ: Mapping[str, str] | None = None,
    timeout: float = 900.0,
    fetch_text: Callable[[str], Awaitable[str]] | None = None,
    fetch_bytes: Callable[[str], Awaitable[bytes]] | None = None,
) -> list[str]:
    """Download and extract all pinned wheels into ``staging_dir`` without ``pip``."""
    indices = candidate_index_urls(environ)
    installed_files: list[str] = []

    async def _run() -> list[str]:
        async with aiohttp.ClientSession(trust_env=True) as session:
            async def _get_text(url: str) -> str:
                if fetch_text is not None:
                    return await fetch_text(url)
                return await _default_fetch_text(session, url)

            async def _get_bytes(url: str) -> bytes:
                if fetch_bytes is not None:
                    return await fetch_bytes(url)
                return await _default_fetch_bytes(session, url)

            for pkg in packages:
                norm_pkg = _normalize_pkg(pkg)
                last_err: Exception | None = None
                installed = False
                for base in indices:
                    index_url = f"{base}/{norm_pkg}/"
                    try:
                        index_html = await _get_text(index_url)
                        cand = select_best_wheel(index_html, index_url, package=pkg, version=version)
                        if cand is None:
                            last_err = RuntimeError(f"no compatible wheel for {pkg}=={version} at {base}")
                            continue
                        raw_wheel = await _get_bytes(cand.url)
                        await asyncio.to_thread(
                            extract_wheel_safe, raw_wheel, staging_dir, expected_sha256=cand.sha256
                        )
                        installed_files.append(cand.filename)
                        installed = True
                        break
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001 - try next mirror
                        last_err = exc
                        continue
                if not installed:
                    raise RuntimeError(
                        f"failed to install {pkg}=={version} from mirrors: {last_err}"
                    ) from last_err
        return installed_files

    return await asyncio.wait_for(_run(), timeout=max(5.0, float(timeout)))
