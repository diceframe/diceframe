"""Tests for standalone startup banner/auto-open and TUN Fake-IP SSRF compatibility."""

from __future__ import annotations

import socket
import threading

import pytest

from src.net import mirrors
from src.webui.startup_presentation import (
    format_ready_banner,
    maybe_open_webui_browser,
    should_auto_open_browser,
)


def test_should_auto_open_browser_respects_launcher_headless_and_opt_outs():
    # Standalone desktop Windows / macOS opens automatically
    assert should_auto_open_browser(env={}, argv=["web_server.py"], platform="win32", dockerenv_exists=False) is True
    assert should_auto_open_browser(env={}, argv=["web_server.py"], platform="darwin", dockerenv_exists=False) is True

    # Installed DiceFrameLauncher manages browser launch itself -> never double-open
    assert should_auto_open_browser(
        env={"TRPG_INSTALL_ROOT": "C:/Program Files/DiceFrame"},
        argv=["web_server.py"],
        platform="win32",
        dockerenv_exists=False,
    ) is False
    assert should_auto_open_browser(
        env={"TRPG_ACTIVE_VERSION_DIR": "C:/DiceFrame/v4"},
        argv=["web_server.py"],
        platform="win32",
        dockerenv_exists=False,
    ) is False

    # Explicit opt-outs & headless/CI/SSH/Docker never open
    assert should_auto_open_browser(env={"TRPG_NO_BROWSER": "1"}, argv=["web_server.py"], platform="win32", dockerenv_exists=False) is False
    assert should_auto_open_browser(env={}, argv=["web_server.py", "--no-browser"], platform="win32", dockerenv_exists=False) is False
    assert should_auto_open_browser(env={"CI": "true"}, argv=["web_server.py"], platform="win32", dockerenv_exists=False) is False
    assert should_auto_open_browser(env={"SSH_CONNECTION": "1.2.3.4 22"}, argv=["web_server.py"], platform="linux", dockerenv_exists=False) is False
    assert should_auto_open_browser(env={}, argv=["web_server.py"], platform="linux", dockerenv_exists=False) is False
    assert should_auto_open_browser(env={"DISPLAY": ":0"}, argv=["web_server.py"], platform="linux", dockerenv_exists=False) is True
    assert should_auto_open_browser(env={"DISPLAY": ":0"}, argv=["web_server.py"], platform="linux", dockerenv_exists=True) is False


def test_ready_banner_and_nonblocking_auto_open():
    opened: list[str] = []
    done = threading.Event()

    def fake_open(url: str) -> bool:
        opened.append(url)
        done.set()
        return True

    did_open = maybe_open_webui_browser(
        ["http://127.0.0.1:18000", "https://127.0.0.1:18443"],
        env={},
        argv=["web_server.py"],
        platform="win32",
        opener=fake_open,
    )
    assert did_open is True
    assert done.wait(timeout=2.0)
    assert opened == ["http://127.0.0.1:18000"]

    banner = format_ready_banner(["http://127.0.0.1:18000"], auto_opened=True)
    assert "http://127.0.0.1:18000" in banner
    assert "TRPG_NO_BROWSER=1" in banner


def test_validate_public_http_url_allows_https_public_domain_via_tun_fake_ip_only(monkeypatch):
    def fake_getaddrinfo_tun(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.0.161", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo_tun)

    # Public HTTPS domain resolving to Clash/Mihomo TUN Fake-IP (198.18.0.0/15) is allowed
    assert (
        mirrors.validate_public_http_url("https://api.github.com/repos/diceframe/diceframe/releases/latest")
        == "https://api.github.com/repos/diceframe/diceframe/releases/latest"
    )

    # Direct IP literal, plain HTTP, or local domain to 198.18.x.x must still be rejected
    with pytest.raises(ValueError):
        mirrors.validate_public_http_url("https://198.18.0.161/manifest.json")
    with pytest.raises(ValueError):
        mirrors.validate_public_http_url("http://api.github.com/repos/diceframe/diceframe/releases/latest")
    with pytest.raises(ValueError):
        mirrors.validate_public_http_url("https://router.local/manifest.json")

    # True RFC 1918 / loopback / link-local addresses remain strictly blocked even over HTTPS
    for private_ip in (
        "127.0.0.1", "10.0.0.1", "172.16.0.5", "192.168.1.1", "169.254.169.254",
        "100.64.0.1", "0.0.0.0", "::", "::ffff:127.0.0.1",
        "2002:7f00:1::", "2001:0000:4136:e378:8000:63bf:3fff:fdd2",
    ):
        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda host, port, type=0, ip=private_ip: [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))],
        )
        with pytest.raises(ValueError):
            mirrors.validate_public_http_url("https://api.github.com/secret")
