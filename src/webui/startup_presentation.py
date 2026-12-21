"""Portable/CLI startup banner and safe desktop browser auto-open helper."""

from __future__ import annotations

import logging
import os
import sys
import threading
import webbrowser
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Callable

logger = logging.getLogger("trpg")

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def _is_truthy(value: str | None) -> bool:
    return str(value or "").strip().lower() in _TRUTHY


def should_auto_open_browser(
    *,
    env: Mapping[str, str] | None = None,
    argv: Sequence[str] | None = None,
    platform: str | None = None,
    dockerenv_exists: bool | None = None,
) -> bool:
    """Return True only for standalone local desktop launches.

    Skips installed launcher-managed runs (DiceFrameLauncher opens the browser
    itself), explicit opt-outs, CI/test runs, SSH sessions, containers, and
    headless Linux hosts.
    """
    environ = os.environ if env is None else env
    args = sys.argv if argv is None else argv
    plat = sys.platform if platform is None else platform

    if "--no-browser" in args or _is_truthy(environ.get("TRPG_NO_BROWSER")):
        return False

    # DiceFrameLauncher sets TRPG_INSTALL_ROOT / TRPG_ACTIVE_VERSION_DIR and
    # launches the user's browser itself once readiness succeeds.
    if environ.get("TRPG_INSTALL_ROOT") or environ.get("TRPG_ACTIVE_VERSION_DIR"):
        return False

    if (
        _is_truthy(environ.get("CI"))
        or _is_truthy(environ.get("GITHUB_ACTIONS"))
        or bool(environ.get("PYTEST_CURRENT_TEST"))
        or bool(environ.get("SSH_CONNECTION"))
        or bool(environ.get("SSH_TTY"))
    ):
        return False

    in_container = Path("/.dockerenv").exists() if dockerenv_exists is None else dockerenv_exists
    if in_container:
        return False

    if plat.startswith("linux") and not (environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY")):
        return False

    return plat in {"win32", "darwin"} or plat.startswith("linux")


def format_ready_banner(urls: Sequence[str], *, auto_opened: bool = False) -> str:
    """Format a clear bottom-of-console banner so the access URL is never buried."""
    clean_urls = [str(u).strip() for u in urls if str(u).strip()]
    if not clean_urls:
        return ""
    lines = [
        "",
        "=" * 60,
        "  DiceFrame is ready!",
    ]
    for idx, url in enumerate(clean_urls):
        prefix = "  Open in browser: " if idx == 0 else "  Also listening:  "
        lines.append(f"{prefix}{url}")
    if auto_opened:
        lines.append("  (Your default browser is opening automatically; set TRPG_NO_BROWSER=1 to disable.)")
    lines.append("=" * 60)
    lines.append("")
    return "\n".join(lines)


def maybe_open_webui_browser(
    urls: Sequence[str],
    *,
    env: Mapping[str, str] | None = None,
    argv: Sequence[str] | None = None,
    platform: str | None = None,
    opener: Callable[[str], bool] | None = None,
) -> bool:
    """Open the primary WebUI URL in a daemon thread when running standalone on desktop."""
    clean_urls = [str(u).strip() for u in urls if str(u).strip()]
    if not clean_urls:
        return False
    if not should_auto_open_browser(env=env, argv=argv, platform=platform):
        return False

    target_url = clean_urls[0]
    open_fn = webbrowser.open if opener is None else opener

    def _launch() -> None:
        try:
            open_fn(target_url)
        except Exception as exc:  # noqa: BLE001 - browser launch is best-effort
            logger.debug("Auto-open browser skipped for %s: %s", target_url, exc)

    threading.Thread(target=_launch, name="diceframe-open-browser", daemon=True).start()
    return True
