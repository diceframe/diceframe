"""Tests for pure-Python pip-free wheel installation of the local Kokoro TTS runtime."""
from __future__ import annotations

import hashlib
import io
import stat
import sys
import zipfile
from pathlib import Path

import pytest

from src.tts import runtime_install
from src.tts.runtime_install import (
    PINNED_RUNTIME_VERSION,
    STATE_READY,
    LocalTtsRuntimeError,
    LocalTtsRuntimeOwner,
    ProbeOutcome,
)
from src.tts.wheel_installer import (
    candidate_index_urls,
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


def test_select_best_wheel_matches_windows_and_linux_and_ignores_bad_schemes():
    sha_win = "a" * 64
    sha_linux = "b" * 64
    index_html = f"""
    <html><body>
      <a href="javascript:alert(1)/sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl">bad</a>
      <a href="file:///tmp/sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl">bad2</a>
      <a href="../../packages/sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl#sha256={sha_win}">win</a>
      <a href="../../packages/sherpa_onnx-1.13.8-cp311-cp311-manylinux_2_17_x86_64.manylinux2014_x86_64.whl#sha256={sha_linux}">lin</a>
      <a href="../../packages/sherpa_onnx-1.13.8-py3-none-any.whl">any</a>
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
    assert win.filename == "sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl"
    assert win.sha256 == sha_win
    assert win.url == "https://pypi.tuna.tsinghua.edu.cn/packages/sherpa_onnx-1.13.8-cp311-cp311-win_amd64.whl"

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
    assert linux.sha256 == sha_linux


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
async def test_install_wheels_direct_falls_back_across_mirrors(tmp_path: Path):
    pkg_whl, core_whl = _fake_sherpa_wheels()
    pkg_sha = hashlib.sha256(pkg_whl).hexdigest()
    core_sha = hashlib.sha256(core_whl).hexdigest()

    calls: list[str] = []

    async def fake_fetch_text(url: str) -> str:
        calls.append(url)
        if "broken.example" in url:
            raise RuntimeError("503 down")
        if url.endswith("/sherpa-onnx/"):
            return f'<a href="https://files.example/sherpa_onnx-{PINNED_RUNTIME_VERSION}-py3-none-any.whl#sha256={pkg_sha}">w</a>'
        if url.endswith("/sherpa-onnx-core/"):
            return f'<a href="https://files.example/sherpa_onnx_core-{PINNED_RUNTIME_VERSION}-py3-none-any.whl#sha256={core_sha}">w</a>'
        raise RuntimeError(f"unexpected {url}")

    async def fake_fetch_bytes(url: str) -> bytes:
        if "sherpa_onnx_core-" in url:
            return core_whl
        return pkg_whl

    installed = await install_wheels_direct(
        tmp_path,
        packages=("sherpa-onnx", "sherpa-onnx-core"),
        version=PINNED_RUNTIME_VERSION,
        environ={"PIP_INDEX_URL": "https://broken.example/simple"},
        fetch_text=fake_fetch_text,
        fetch_bytes=fake_fetch_bytes,
    )

    assert len(installed) == 2
    assert any("broken.example" in c for c in calls)
    assert (tmp_path / "sherpa_onnx" / "__init__.py").is_file()
    assert (tmp_path / "sherpa_onnx_core" / "__init__.py").is_file()


@pytest.mark.asyncio
async def test_owner_install_succeeds_without_pip_via_direct_wheels(tmp_path: Path, monkeypatch):
    """Portable Windows embedded Python (no pip) installs and activates cleanly."""
    pkg_whl, core_whl = _fake_sherpa_wheels()

    monkeypatch.setattr(runtime_install, "pip_available", lambda: False)

    async def fake_direct(staging: Path, *, packages, version, environ=None, timeout=900.0):
        extract_wheel_safe(pkg_whl, staging)
        extract_wheel_safe(core_whl, staging)
        return ["sherpa_onnx.whl", "sherpa_onnx_core.whl"]

    monkeypatch.setattr("src.tts.wheel_installer.install_wheels_direct", fake_direct)

    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt",
        probe_fn=lambda *_: ProbeOutcome(True, "ok", version=PINNED_RUNTIME_VERSION),
    )
    assert owner.status().installable is True

    result = await owner.install()
    assert result["ok"] is True
    assert result["runtime_state"] == STATE_READY
    assert result["runtime_available"] is True
    assert result["runtime_origin"] == "managed"
    assert owner.runtime_python_path() is not None


@pytest.mark.asyncio
async def test_owner_install_falls_back_to_direct_wheels_when_pip_fails(tmp_path: Path, monkeypatch):
    """If pip is present but fails (e.g. broken pip or blocked default PyPI), direct wheel install recovers."""
    pkg_whl, core_whl = _fake_sherpa_wheels()
    direct_called = False

    monkeypatch.setattr(runtime_install, "pip_available", lambda: True)

    def broken_pip_plan(self):
        raise LocalTtsRuntimeError("pip failed")

    monkeypatch.setattr(LocalTtsRuntimeOwner, "_build_pip_plan", broken_pip_plan)

    async def fake_direct(staging: Path, *, packages, version, environ=None, timeout=900.0):
        nonlocal direct_called
        direct_called = True
        extract_wheel_safe(pkg_whl, staging)
        extract_wheel_safe(core_whl, staging)
        return ["sherpa_onnx.whl", "sherpa_onnx_core.whl"]

    monkeypatch.setattr("src.tts.wheel_installer.install_wheels_direct", fake_direct)

    owner = LocalTtsRuntimeOwner(
        tmp_path / "rt",
        probe_fn=lambda *_: ProbeOutcome(True, "ok", version=PINNED_RUNTIME_VERSION),
    )

    result = await owner.install()
    assert direct_called is True
    assert result["ok"] is True
    assert result["runtime_available"] is True
