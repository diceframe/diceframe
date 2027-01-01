"""Optional local Windows diagnostics and user-initiated DFQR2 firewall setup."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from pathlib import Path


def available() -> bool:
    return sys.platform == "win32" and os.environ.get("TRPG_INSTALL_MODE") != "docker-managed"


def _run(script: str, timeout: int) -> str:
    system = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system))
    if not 0 < size < len(system):
        raise OSError
    exe = Path(system.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    result = subprocess.run(
        [str(exe), "-NoProfile", "-NonInteractive", "-Command", script],
        cwd=exe.parent, capture_output=True, timeout=timeout, check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return result.stdout.decode("ascii", errors="ignore").strip()


def filter_addresses(addresses: list[str]) -> list[str]:
    """Prefer non-virtual adapters, retaining a fallback for VM-only hosts."""
    try:
        virtual = _run(
            "Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | "
            "Where-Object { $_.InterfaceAlias -match '^(vEthernet|VMware|VirtualBox|Docker|WSL)' } | "
            "Select-Object -ExpandProperty IPAddress", 4,
        ).splitlines()
    except (OSError, subprocess.SubprocessError):
        return addresses
    return [ip for ip in addresses if ip not in virtual] or addresses


def command(port: int) -> str:
    """Only server-owned numeric values enter the elevated script."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError
    return (
        "$ErrorActionPreference = 'Stop'; "
        "Import-Module (Join-Path $PSHOME 'Modules/NetSecurity/NetSecurity.psd1'); "
        f"$program = (Get-Process -Id {os.getpid()}).Path; "
        "if (!$program) { throw 'Process unavailable' }; "
        f"$name = 'DiceFrame-Handoff-TCP-{port}'; "
        "$rule = Get-NetFirewallRule -Name $name -PolicyStore PersistentStore -ErrorAction SilentlyContinue; "
        "if ($rule -and ($rule.Group -ne 'DiceFrame Handoff' -or $rule.Action -ne 'Allow')) "
        "{ throw 'Rule conflict' }; "
        "$params = @{Name=$name; PolicyStore='PersistentStore'}; "
        "if ($rule) { $op = 'Set-NetFirewallRule' } else { "
        "$op = 'New-NetFirewallRule'; $params.Group = 'DiceFrame Handoff'; $params.DisplayName = $name }; "
        f"& $op @params -Direction Inbound -Action Allow -Protocol TCP -LocalPort {port} "
        "-Profile Private -RemoteAddress LocalSubnet -Program $program -Enabled True"
    )


def repair(port: int) -> bool:
    if not available():
        return False
    inner = command(port).replace("'", "''")
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$exe = Join-Path $PSHOME 'powershell.exe'; "
        f"$argsLine = '-NoProfile -NonInteractive -Command \"{inner}\"'; "
        "$child = Start-Process -FilePath $exe -Verb RunAs -WindowStyle Hidden "
        "-ArgumentList $argsLine -Wait -PassThru; exit $child.ExitCode"
    )
    try:
        _run(script, 90)
    except (OSError, subprocess.SubprocessError):
        return False
    return True
