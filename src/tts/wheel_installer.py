"""Pure-Python PEP 503/427 wheel installer for the optional sherpa-onnx TTS runtime.

Allows one-click offline TTS runtime installation in *every* deployment mode —
including Windows portable embedded Python and stripped Docker images that do
not bundle ``pip``.

Security & reliability invariants:
- Downloads only pinned package versions from PEP 503 Simple indices using
  ``src.net.downloads`` timeout/streaming helpers and ``src.net.mirrors`` URL
  validation (with mirror fallback).
- Streams wheels directly to a temporary file while hashing SHA-256 (avoiding
  2x memory spikes for large native wheels) and fails closed when an index
  omits or mismatches ``#sha256=``.
- Rejects HTTPS->HTTP downgrades and yanked wheels (PEP 592 ``data-yanked``).
- Extracts each wheel into an isolated per-attempt directory with full
  path-traversal, symlink, and uncompressed-size-bomb rejection before merging
  into ``staging_dir``; restores Unix execute bits on shared libraries.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import platform
import re
import shutil
import stat
import struct
import sys
import sysconfig
import urllib.parse
import uuid
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Awaitable, Callable, Mapping, Sequence

import aiohttp

from src.localization.messages import t as _t
from src.net.downloads import small_fetch_timeout, tts_weight_timeout
from src.net.mirrors import validate_public_http_url

DEFAULT_PYPI_SIMPLE_MIRRORS: tuple[str, ...] = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple",
    "https://pypi.org/simple",
)

MAX_WHEEL_COMPRESSED_BYTES = 250 * 1024 * 1024
MAX_WHEEL_UNCOMPRESSED_BYTES = 600 * 1024 * 1024
MAX_WHEEL_ENTRIES = 8000
_CHUNK_BYTES = 64 * 1024
_UNSET = object()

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


def detect_interpreter_arch(
    platform_name: str | None = None,
    machine: str | None = None,
) -> str:
    """Return the architecture of the *running Python ABI* (not just host kernel).

    Handles WoW64 (32-bit Python on 64-bit Windows), Rosetta x86_64 Python on
    Apple Silicon, and 32-bit userland Python on 64-bit Linux kernels.
    """
    if machine is not None:
        return str(machine).strip().lower()

    p_name = (platform_name or sys.platform).lower()
    sys_plat = (sysconfig.get_platform() or "").lower()
    ptr_bits = struct.calcsize("P") * 8
    raw_machine = (platform.machine() or "").lower()

    if p_name == "win32":
        if ptr_bits == 32 or sys_plat == "win32":
            return "x86"
        if "arm64" in sys_plat:
            return "arm64"
        if "amd64" in sys_plat:
            return "amd64"
        return raw_machine

    if p_name == "darwin":
        if sys_plat.endswith("-arm64"):
            return "arm64"
        if sys_plat.endswith("-x86_64"):
            return "x86_64"
        return raw_machine

    if p_name.startswith("linux"):
        if ptr_bits == 32:
            if raw_machine in {"aarch64", "arm64", "armv8l"}:
                return "armv7l"
            if raw_machine in {"x86_64", "amd64"}:
                return "i686"
        return raw_machine

    return raw_machine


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
    # Legacy Python builds under SYSTEM_VERSION_COMPAT report 10.16 on macOS 11+.
    if (major, minor) == (10, 16):
        return (11, 0)
    return (major, minor)


class _SimpleIndexParser(HTMLParser):
    """PEP 503 HTML link extractor that respects <base> and skips data-yanked."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.base_href: str = ""
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.lower()
        attr_map = {k.lower(): v for k, v in attrs}
        if name == "base" and not self.base_href:
            href = (attr_map.get("href") or "").strip()
            if href:
                self.base_href = href
        elif name == "a":
            if "data-yanked" in attr_map:
                return
            href = (attr_map.get("href") or "").strip()
            if href:
                self.links.append(href)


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
        if arch in {"x86", "i386", "i686"} and clean == "win32":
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
        ver_bonus = ver[0] * 10 + ver[1]
        if arch == "arm64":
            if w_arch == "arm64":
                return 200 + ver_bonus
            if w_arch == "universal2":
                return 100 + ver_bonus
        elif arch in {"x86_64", "amd64"}:
            if w_arch == "x86_64":
                return 200 + ver_bonus
            if w_arch == "universal2":
                return 100 + ver_bonus
        return None
    if platform_name.startswith("linux"):
        if glibc is None:
            return None
        norm_arch = "x86_64" if arch in {"amd64", "x86_64"} else "aarch64" if arch in {"arm64", "aarch64"} else arch
        if clean == f"linux_{norm_arch}":
            return 80
        m = _MANYLINUX_RE.match(clean)
        if not m:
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
        return 3000
    if "abi3" in abi_parts:
        for p in py_parts:
            if p.startswith("cp") and p[2:].isdigit():
                p_maj = int(p[2])
                p_min = int(p[3:]) if len(p) > 3 else 0
                if p_maj == major and p_min <= minor:
                    return 2500
    if "none" in abi_parts:
        if cp_tag in py_parts or py_ver in py_parts:
            return 2000
        if py_maj in py_parts:
            return 1500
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
    glibc: tuple[int, int] | None | object = _UNSET,
    macos_ver: tuple[int, int] | None = None,
    require_sha256: bool = True,
) -> WheelCandidate | None:
    """Select the highest-priority compatible wheel for ``package==version`` from PEP 503 HTML."""
    want_dist = _normalize_dist(package)
    p_name = (platform_name or sys.platform).lower()
    arch = detect_interpreter_arch(p_name, machine)
    py_ver = python_version or (sys.version_info[0], sys.version_info[1])
    if glibc is _UNSET:
        host_glibc = _glibc_version() if p_name.startswith("linux") else None
    else:
        host_glibc = glibc  # type: ignore[assignment]
    host_macos = macos_ver if macos_ver is not None else (_macos_version() if p_name == "darwin" else (11, 0))

    base_parsed = urllib.parse.urlsplit(base_url)
    base_is_https = base_parsed.scheme.lower() == "https"

    parser = _SimpleIndexParser()
    parser.feed(index_html)
    effective_base = urllib.parse.urljoin(base_url, parser.base_href) if parser.base_href else base_url

    best: WheelCandidate | None = None
    for raw_href in parser.links:
        resolved = urllib.parse.urljoin(effective_base, raw_href)
        parsed = urllib.parse.urlsplit(resolved)
        scheme = parsed.scheme.lower()
        if scheme not in {"http", "https"} or not parsed.netloc:
            continue
        # Never allow an HTTPS Simple index to downgrade a native binary wheel to plain HTTP.
        if base_is_https and scheme != "https":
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
        if require_sha256 and not sha256:
            continue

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
                parsed = urllib.parse.urlsplit(clean)
                if parsed.scheme.lower() in {"http", "https"} and parsed.netloc and clean not in urls:
                    urls.append(clean)
    for mirror in DEFAULT_PYPI_SIMPLE_MIRRORS:
        clean = mirror.rstrip("/")
        if clean not in urls:
            urls.append(clean)
    return urls


def _validate_wheel_download_url(url: str, *, allow_non_public: bool) -> None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"unsupported wheel URL: {url}")
    if not allow_non_public:
        validate_public_http_url(url, resolve=False)


def _extract_zip_safe(zf: zipfile.ZipFile, target_dir: Path) -> None:
    resolved_root = target_dir.resolve()
    resolved_root.mkdir(parents=True, exist_ok=True)
    infos = zf.infolist()
    if not infos:
        raise ValueError(_t("tts.service.local_archive_empty"))
    if len(infos) > MAX_WHEEL_ENTRIES:
        raise ValueError(_t("tts.service.local_archive_too_many"))

    validated: list[tuple[zipfile.ZipInfo, Path]] = []
    declared_total = 0
    for info in infos:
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

    total_uncompressed = 0
    for info, dest in validated:
        if info.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zf.open(info, "r") as src, open(dest, "wb") as dst:
            while True:
                chunk = src.read(_CHUNK_BYTES)
                if not chunk:
                    break
                total_uncompressed += len(chunk)
                if total_uncompressed > MAX_WHEEL_UNCOMPRESSED_BYTES:
                    raise ValueError(
                        _t("tts.service.local_archive_too_large", max_mb=MAX_WHEEL_UNCOMPRESSED_BYTES // (1024 * 1024))
                    )
                dst.write(chunk)
        if os.name != "nt":
            unix_mode = (info.external_attr >> 16) & 0o777
            if unix_mode & 0o111:
                os.chmod(dest, (unix_mode & 0o755) | 0o500)


def extract_wheel_safe(wheel_source: bytes | Path, target_dir: Path, *, expected_sha256: str = "") -> None:
    """Verify SHA-256 (when provided) and safely extract a PEP 427 wheel into ``target_dir``."""
    if isinstance(wheel_source, Path):
        if expected_sha256:
            hasher = hashlib.sha256()
            with wheel_source.open("rb") as handle:
                while chunk := handle.read(_CHUNK_BYTES):
                    hasher.update(chunk)
            if hasher.hexdigest().lower() != expected_sha256.lower():
                raise ValueError(_t("tts.service.local_hash_mismatch", file=wheel_source.name))
        try:
            with zipfile.ZipFile(wheel_source, "r") as zf:
                _extract_zip_safe(zf, target_dir)
        except zipfile.BadZipFile as exc:
            raise ValueError(_t("tts.service.local_archive_invalid")) from exc
        return

    if expected_sha256:
        actual = hashlib.sha256(wheel_source).hexdigest().lower()
        if actual != expected_sha256.lower():
            raise ValueError(_t("tts.service.local_hash_mismatch", file="wheel"))
    import io

    try:
        with zipfile.ZipFile(io.BytesIO(wheel_source), "r") as zf:
            _extract_zip_safe(zf, target_dir)
    except zipfile.BadZipFile as exc:
        raise ValueError(_t("tts.service.local_archive_invalid")) from exc


def _merge_tree(src_dir: Path, dst_dir: Path) -> None:
    for root, dirs, files in os.walk(src_dir):
        rel = Path(root).relative_to(src_dir)
        target_root = dst_dir / rel
        target_root.mkdir(parents=True, exist_ok=True)
        for d in dirs:
            (target_root / d).mkdir(parents=True, exist_ok=True)
        for f in files:
            shutil.move(str(Path(root) / f), str(target_root / f))


async def _default_fetch_text(session: aiohttp.ClientSession, url: str, *, proxy_url: str | None) -> str:
    kwargs = {"proxy": proxy_url} if proxy_url else {}
    async with session.get(
        url,
        headers={"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
        timeout=small_fetch_timeout(),
        **kwargs,
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        return await resp.text(errors="replace")


async def _stream_download_to_file(
    session: aiohttp.ClientSession,
    url: str,
    dest: Path,
    *,
    expected_sha256: str,
    proxy_url: str | None,
) -> None:
    kwargs = {"proxy": proxy_url} if proxy_url else {}
    async with session.get(url, timeout=tts_weight_timeout(), **kwargs) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        hasher = hashlib.sha256()
        total = 0
        with dest.open("wb") as handle:
            async for chunk in resp.content.iter_chunked(_CHUNK_BYTES):
                if not chunk:
                    continue
                total += len(chunk)
                if total > MAX_WHEEL_COMPRESSED_BYTES:
                    raise ValueError(_t("tts.service.local_file_too_large", file=dest.name))
                hasher.update(chunk)
                handle.write(chunk)
        if expected_sha256 and hasher.hexdigest().lower() != expected_sha256.lower():
            raise ValueError(_t("tts.service.local_hash_mismatch", file=dest.name))


async def install_wheels_direct(
    staging_dir: Path,
    *,
    packages: Sequence[str],
    version: str,
    environ: Mapping[str, str] | None = None,
    timeout: float = 900.0,
    proxy_url: str | None = None,
    fetch_text: Callable[[str], Awaitable[str]] | None = None,
    fetch_bytes: Callable[[str], Awaitable[bytes]] | None = None,
) -> list[str]:
    """Download and extract all pinned wheels into ``staging_dir`` without ``pip``."""
    env = environ if environ is not None else os.environ
    explicit_indices = set()
    for key in ("PIP_INDEX_URL", "PIP_EXTRA_INDEX_URL"):
        for item in str(env.get(key) or "").strip().split():
            if item:
                explicit_indices.add(item.rstrip("/"))
    indices = candidate_index_urls(env)
    clean_proxy = str(proxy_url or "").strip() or None
    installed_files: list[str] = []

    async def _run() -> list[str]:
        async with aiohttp.ClientSession(trust_env=True) as session:
            async def _get_text(url: str) -> str:
                if fetch_text is not None:
                    return await fetch_text(url)
                return await _default_fetch_text(session, url, proxy_url=clean_proxy)

            for pkg in packages:
                norm_pkg = _normalize_pkg(pkg)
                last_err: Exception | None = None
                installed = False
                for base in indices:
                    allow_non_public = base in explicit_indices
                    index_url = f"{base}/{norm_pkg}/"
                    attempt_id = uuid.uuid4().hex[:8]
                    temp_wheel = staging_dir / f".dl-{attempt_id}.whl"
                    temp_extract = staging_dir / f".extract-{attempt_id}"
                    try:
                        _validate_wheel_download_url(index_url, allow_non_public=allow_non_public)
                        index_html = await _get_text(index_url)
                        cand = select_best_wheel(index_html, index_url, package=pkg, version=version)
                        if cand is None:
                            last_err = RuntimeError(f"no compatible verified wheel for {pkg}=={version} at {base}")
                            continue
                        _validate_wheel_download_url(cand.url, allow_non_public=allow_non_public)
                        if fetch_bytes is not None:
                            raw_wheel = await fetch_bytes(cand.url)
                            await asyncio.to_thread(
                                extract_wheel_safe, raw_wheel, temp_extract, expected_sha256=cand.sha256
                            )
                        else:
                            await _stream_download_to_file(
                                session, cand.url, temp_wheel, expected_sha256=cand.sha256, proxy_url=clean_proxy,
                            )
                            await asyncio.to_thread(extract_wheel_safe, temp_wheel, temp_extract)
                        await asyncio.to_thread(_merge_tree, temp_extract, staging_dir)
                        installed_files.append(cand.filename)
                        installed = True
                        break
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001 - try next mirror cleanly
                        last_err = exc
                        continue
                    finally:
                        temp_wheel.unlink(missing_ok=True)
                        shutil.rmtree(temp_extract, ignore_errors=True)
                if not installed:
                    raise RuntimeError(
                        f"failed to install {pkg}=={version} from mirrors: {last_err}"
                    ) from last_err
        return installed_files

    return await asyncio.wait_for(_run(), timeout=max(5.0, float(timeout)))
