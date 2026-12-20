"""Strict local loopback first-run password onboarding service."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import ipaddress
import os
from pathlib import Path
from typing import Any

from aiohttp import web

from src.webui.access_password import (
    hash_access_password,
    normalize_access_password,
    verify_access_password,
)

PROXY_HEADERS = (
    "X-Forwarded-For",
    "X-Real-IP",
    "Forwarded",
    "CF-Connecting-IP",
    "True-Client-IP",
    "X-Forwarded-Host",
    "X-Forwarded-Proto",
)

LOOPBACK_HOSTNAMES = frozenset({"localhost", "127.0.0.1", "::1"})


def _extract_host_without_port(raw_host: str) -> str:
    host = str(raw_host or "").strip().lower()
    if not host:
        return ""
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end > 1 else ""
    if ":" in host:
        return host.split(":", 1)[0]
    return host


def is_strict_loopback_request(request: web.Request) -> bool:
    """Allow only direct local loopback requests without any proxy/forwarding headers."""

    remote = str(request.remote or "").strip()
    if not remote:
        return False
    try:
        ip = ipaddress.ip_address(remote)
    except ValueError:
        return False
    if not ip.is_loopback:
        return False
    for header in PROXY_HEADERS:
        if request.headers.get(header):
            return False
    host_header = request.headers.get("Host") or request.host or ""
    hostname = _extract_host_without_port(host_header)
    return hostname in LOOPBACK_HOSTNAMES


class FirstRunSetupService:
    """Allows a fresh local instance to set its own password from the browser once."""

    def __init__(
        self,
        *,
        config_state: dict[str, Any],
        save_config: Callable[[], None],
        data_dir: Path,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self._state = config_state
        self._save_config = save_config
        self._data_dir = Path(data_dir)
        self._environ = environ if environ is not None else os.environ

    @property
    def access_token_file(self) -> Path:
        return self._data_dir / "access_token.txt"

    def _has_env_password(self) -> bool:
        return bool(normalize_access_password(self._environ.get("TRPG_ACCESS_TOKEN")))

    def _initial_token_file_matches_stored(self) -> bool:
        stored = normalize_access_password(self._state.get("access_token"))
        if not stored or not self.access_token_file.is_file():
            return False
        try:
            raw = normalize_access_password(self.access_token_file.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError):
            return False
        return bool(raw) and verify_access_password(raw, stored)

    def is_eligible(self, request: web.Request) -> bool:
        if not is_strict_loopback_request(request):
            return False
        if self._has_env_password():
            return False
        if bool(self._state.get("first_run_setup_completed")):
            return False
        if self._state.get("ai_providers"):
            return False
        return self._initial_token_file_matches_stored()

    def complete_setup(self, request: web.Request, raw_password: str) -> tuple[bool, str]:
        if not self.is_eligible(request):
            return False, "first_run_setup_unavailable"
        password = normalize_access_password(raw_password)
        if len(password) < 6:
            return False, "password_too_short"
        self._state["access_token"] = hash_access_password(password)
        self._state["first_run_setup_completed"] = True
        self._save_config()
        try:
            self.access_token_file.unlink(missing_ok=True)
        except OSError:
            pass
        return True, ""


FIRST_RUN_SETUP_KEY = web.AppKey("first_run_setup", FirstRunSetupService)
