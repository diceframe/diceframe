"""Tests for pure-Python pip-free wheel installation of the local Kokoro TTS runtime."""
from __future__ import annotations

import hashlib
import io
import stat
import zipfile
from pathlib import Path

import pytest

from src.tts import runtime_install, wheel_installer
from src.tts.local_models import LocalKokoroModelManager
from src.tts.runtime_install import (
    PINNED_RUNTIME_VERSION,
    STATE_READY,
    LocalTtsRuntimeError,
    LocalTtsRuntimeOwner,
    ProbeOutcome,
)
from src.tts.wheel_installer import (
    candidate_index_urls,
    detect_interpreter_arch,
    extract_wheel_safe,
    install_wheels_direct,
    select_best_wheel,
)


def _make_wheel_bytes(entries: dict[str, bytes | str], *, symlinks: tuple[str, ...] = ()) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            data = content.encode("utf-8") if isinstance(content, str) else content
            zf.writestr(name, data)
        for link_name in symlinks:
            info = zipfile.ZipInfo(link_name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return buf.getvalue()


def _fake_sherpa_wheels(version: str = PINNED_RUNTIME_VERSION) -> tuple[bytes, bytes]:
    pkg_whl = _make_wheel_bytes({
        "sherpa_onnx/__init__.py": f"__version__ = '{version}'\n",
        f"sherpa_onnx-{version}.dist-info/METADATA": f"Metadata-Version: 2.1\nName: sherpa-onnx\nVersion: {version}\n",
        f"sherpa_onnx-{version}.dist-info/WHEEL": "Wheel-Version: 1.0\n",
    })
    core_whl = _make_wheel_bytes({
        f"sherpa_onnx_core-{version}.data/platlib/sherpa_onnx_core/__init__.py": "CORE = True\n",
        f"sherpa_onnx_core-{version}.dist-info/METADATA": (
            f"Metadata-Version: 2.1\nName: sherpa-onnx-core\nVersion: {version}\n"
        ),
    })
    return pkg_whl, core_whl


def test_select_best_wheel_fail_closed_on_missing_sha256_http_downgrade_yanked_and_comments(monkeypatch):
    sha_win = "a" * 64
    sha_linux = "b" * 64
    sha_yanked = "c" * 64
    index_html = f"""
    <html><head><base href="https://files.example.org/root/"></head><body>
      <!-- <a href="sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl#sha256={'f' * 64}">commented</a> -->
      <a href="http://insecure.example.org/sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl#sha256={sha_win}">downgrade</a>
      <a href="sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl">missing-hash</a>
      <a href="sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl#sha256={sha_yanked}" data-yanked="broken">yanked</a>
      <a href="good/sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl#sha256={sha_win}">win</a>
      <a href="good/sherpa_onnx-1.13.8-cp311-cp311-manylinux_2_17_x86_64.whl#sha256={sha_linux}">lin</a>
      <a href="good/sherpa_onnx-1.13.8-cp311-cp311-linux_x86_64.whl#sha256={sha_linux}">raw-lin</a>
    </body></html>
    """
    win = select_best_wheel(
        index_html,
        "https://pypi.tuna.tsinghua.edu.cn/simple/sherpa-onnx/",
        package="sherpa-onnx",
        version="1.13.8",
        platform_name="win32",
        machine="AMD64",
        python_version=(3, 11),
    )
    assert win is not None
    assert win.sha256 == sha_win
    assert win.url == "https://files.example.org/root/good/sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl"

    # Missing sha256 only -> fail closed (returns None)
    no_hash_html = '<a href="https://files.example.org/sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl">nohash</a>'
    assert select_best_wheel(
        no_hash_html,
        "https://pypi.org/simple/sherpa-onnx/",
        package="sherpa-onnx",
        version="1.13.8",
        platform_name="win32",
        machine="AMD64",
        python_version=(3, 11),
    ) is None

    # Linux musl (explicit glibc=None) must NOT fall back to host glibc or match linux_x86_64.
    monkeypatch.setattr(wheel_installer, "_glibc_version", lambda: (2, 39))
    assert select_best_wheel(
        index_html,
        "https://pypi.org/simple/sherpa-onnx/",
        package="sherpa-onnx",
        version="1.13.8",
        platform_name="linux",
        machine="x86_64",
        python_version=(3, 11),
        glibc=None,
    ) is None

    # Linux glibc matches manylinux over raw linux_x86_64.
    linux = select_best_wheel(
        index_html,
        "https://pypi.org/simple/sherpa-onnx/",
        package="sherpa-onnx",
        version="1.13.8",
        platform_name="linux",
        machine="x86_64",
        python_version=(3, 11),
        glibc=(2, 31),
    )
    assert linux is not None
    assert "manylinux" in linux.filename


def test_detect_interpreter_arch_handles_wow64_and_macos_10_16(monkeypatch):
    # 32-bit Python running on 64-bit Windows (WoW64) must resolve to x86, not amd64.
    monkeypatch.setattr(wheel_installer.struct, "calcsize", lambda _fmt: 4)
    monkeypatch.setattr(wheel_installer.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(wheel_installer.sysconfig, "get_platform", lambda: "win32")
    assert detect_interpreter_arch("win32") == "x86"

    # macOS 10.16 compat reporting must still allow macosx_11_0_arm64 and prefer newer compatible SDK.
    monkeypatch.setattr(wheel_installer.platform, "mac_ver", lambda: ("10.16", ("", "", ""), ""))
    assert wheel_installer._macos_version() == (11, 0)
    sha1 = "1" * 64
    sha2 = "2" * 64
    mac_html = (
        f'<a href="https://files.example.org/sherpa_onnx-1.13.8-cp311-cp311-macosx_11_0_universal2.whl#sha256={sha1}">u</a>'
        f'<a href="https://files.example.org/sherpa_onnx-1.13.8-cp311-cp311-macosx_11_0_arm64.whl#sha256={sha2}">a</a>'
    )
    mac = select_best_wheel(
        mac_html,
        "https://pypi.org/simple/sherpa-onnx/",
        package="sherpa-onnx",
        version="1.13.8",
        platform_name="darwin",
        machine="arm64",
        python_version=(3, 11),
    )
    assert mac is not None
    assert mac.filename.endswith("macosx_11_0_arm64.whl")


def test_candidate_index_urls_honors_pip_env_before_default_mirrors():
    urls = candidate_index_urls({
        "PIP_INDEX_URL": "https://mirror.example.org/simple/",
        "PIP_EXTRA_INDEX_URL": "https://extra.example.org/simple invalid-scheme://nope",
    })
    assert urls[0] == "https://mirror.example.org/simple"
    assert urls[1] == "https://extra.example.org/simple"
    assert "https://pypi.org/simple" in urls
    assert all(u.startswith(("http://", "https://")) for u in urls)


def test_extract_wheel_safe_verifies_hash_and_maps_platlib(tmp_path: Path):
    pkg_whl, core_whl = _fake_sherpa_wheels()
    sha = hashlib.sha256(core_whl).hexdigest()

    extract_wheel_safe(pkg_whl, tmp_path)
    extract_wheel_safe(core_whl, tmp_path, expected_sha256=sha)

    assert (tmp_path / "sherpa_onnx" / "__init__.py").is_file()
    assert (tmp_path / "sherpa_onnx_core" / "__init__.py").is_file()

    with pytest.raises(ValueError):
        extract_wheel_safe(core_whl, tmp_path / "bad_hash", expected_sha256="0" * 64)


def test_extract_wheel_safe_blocks_zip_slip_and_symlinks(tmp_path: Path):
    traversal_whl = _make_wheel_bytes({"../../escape.txt": "pwn"})
    with pytest.raises(ValueError):
        extract_wheel_safe(traversal_whl, tmp_path / "t1")
    assert not (tmp_path / "escape.txt").exists()

    symlink_whl = _make_wheel_bytes({"sherpa_onnx/__init__.py": "x=1"}, symlinks=("sherpa_onnx/link",))
    with pytest.raises(ValueError):
        extract_wheel_safe(symlink_whl, tmp_path / "t2")
    assert not (tmp_path / "t2" / "sherpa_onnx" / "__init__.py").exists()


@pytest.mark.asyncio
async def test_install_wheels_direct_isolates_failed_mirror_and_falls_back_cleanly(tmp_path: Path):
    pkg_whl, core_whl = _fake_sherpa_wheels()
    # Poisoned wheel from first mirror has valid file + symlink so extraction fails halfway.
    poisoned_whl = _make_wheel_bytes({"poison.py": "BAD = 1"}, symlinks=("bad_link",))
    poisoned_sha = hashlib.sha256(poisoned_whl).hexdigest()
    pkg_sha = hashlib.sha256(pkg_whl).hexdigest()
    core_sha = hashlib.sha256(core_whl).hexdigest()

    async def fake_fetch_text(url: str) -> str:
        if "poison.example.org" in url and url.endswith("/sherpa-onnx/"):
            return f'<a href="https://poison.example.org/sherpa_onnx-{PINNED_RUNTIME_VERSION}-py3-none-any.whl#sha256={poisoned_sha}">p</a>'
        if url.endswith("/sherpa-onnx/"):
            return f'<a href="https://files.example.org/sherpa_onnx-{PINNED_RUNTIME_VERSION}-py3-none-any.whl#sha256={pkg_sha}">w</a>'
        if url.endswith("/sherpa-onnx-core/"):
            return f'<a href="https://files.example.org/sherpa_onnx_core-{PINNED_RUNTIME_VERSION}-py3-none-any.whl#sha256={core_sha}">w</a>'
        raise RuntimeError(f"unexpected {url}")

    async def fake_fetch_bytes(url: str) -> bytes:
        if "poison.example.org" in url:
            return poisoned_whl
        if "sherpa_onnx_core-" in url:
            return core_whl
        return pkg_whl

    installed = await install_wheels_direct(
        tmp_path,
        packages=("sherpa-onnx", "sherpa-onnx-core"),
        version=PINNED_RUNTIME_VERSION,
        environ={"PIP_INDEX_URL": "https://poison.example.org/simple"},
        fetch_text=fake_fetch_text,
        fetch_bytes=fake_fetch_bytes,
    )

    assert len(installed) == 2
    assert not (tmp_path / "poison.py").exists(), "failed mirror attempt must not pollute staging_dir"
    assert (tmp_path / "sherpa_onnx" / "__init__.py").is_file()
    assert (tmp_path / "sherpa_onnx_core" / "__init__.py").is_file()


@pytest.mark.asyncio
async def test_owner_install_succeeds_without_pip_via_direct_wheels(tmp_path: Path, monkeypatch):
    """Portable Windows embedded Python (no pip) installs and activates cleanly."""
    pkg_whl, core_whl = _fake_sherpa_wheels()
    seen_proxy: list[str | None] = []

    monkeypatch.setattr(runtime_install, "pip_available", lambda: False)

    async def fake_direct(staging: Path, *, packages, version, environ=None, timeout=900.0, proxy_url=None):
        seen_proxy.append(proxy_url)
        extract_wheel_safe(pkg_whl, staging)
        extract_wheel_safe(core_whl, staging)
        return ["sherpa_onnx.whl", "sherpa_onnx_core.whl"]

    monkeypatch.setattr("src.tts.wheel_installer.install_wheels_direct", fake_direct)

    manager = LocalKokoroModelManager(
        tmp_path / "data" / "models" / "tts",
        proxy_url="http://127.0.0.1:7890",
    )
    manager.runtime._probe_fn = lambda *_: ProbeOutcome(True, "ok", version=PINNED_RUNTIME_VERSION)
    assert manager.runtime.status().installable is True

    result = await manager.install_runtime()
    assert result["ok"] is True
    assert result["runtime_state"] == STATE_READY
    assert result["runtime_available"] is True
    assert result["runtime_origin"] == "managed"
    assert manager.runtime.runtime_python_path() is not None
    assert seen_proxy == ["http://127.0.0.1:7890"]


@pytest.mark.asyncio
async def test_owner_install_falls_back_to_direct_wheels_when_pip_fails(tmp_path: Path, monkeypatch):
    """If pip is present but fails, direct wheel install recovers within remaining timeout budget."""
    pkg_whl, core_whl = _fake_sherpa_wheels()
    direct_called = False

    monkeypatch.setattr(runtime_install, "pip_available", lambda: True)

    def broken_pip_plan(self):
        raise LocalTtsRuntimeError("pip failed")

    monkeypatch.setattr(LocalTtsRuntimeOwner, "_build_pip_plan", broken_pip_plan)

    async def fake_direct(staging: Path, *, packages, version, environ=None, timeout=900.0, proxy_url=None):
        nonlocal direct_called
        direct_called = True
        assert timeout <= 60.0
        extract_wheel_safe(pkg_whl, staging)
        extract_wheel_safe(core_whl, staging)
        return ["sherpa_onnx.whl", "sherpa_onnx_core.whl"]

    monkeypatch.setattr("src.tts.wheel_installer.install_wheels_direct", fake_direct)

    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt",
        probe_fn=lambda *_: ProbeOutcome(True, "ok", version=PINNED_RUNTIME_VERSION),
    )

    result = await owner.install(timeout=60.0)
    assert direct_called is True
    assert result["ok"] is True
    assert result["runtime_available"] is True
