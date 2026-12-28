"""Application version metadata."""

from __future__ import annotations

APP_NAME = "DiceFrame"
__version__ = "5.1.0-beta.1"
DEFAULT_UPDATE_REPOSITORY = "diceframe/diceframe"
# 服务器仍能正确服务的最低客户端（移动端 App）版本；出现不兼容契约变更时上调。
# 经 /api/config 的 min_client_version 下发，客户端据此提示升级 App。
MIN_CLIENT_VERSION = "0.7.0"


def version_below(minimum: str, current: str) -> bool:
    """语义化比较：current 是否低于 minimum（如 "1.9.12" 低于 "1.9.13"）。

    仅用于展示级提示（插件最低版本），不构成任何加载/安装门控。
    beta/rc 后缀按主版本号比较：current "1.9.12-beta.1" 视为满足 minimum "1.9.12"。
    """
    def parts(value: str) -> tuple[int, ...]:
        out = []
        for chunk in str(value).strip().lstrip("vV").split("."):
            try:
                out.append(int(chunk.split("-")[0] or 0))
            except ValueError:
                out.append(0)
        return tuple(out)

    return parts(minimum) > parts(current)


def _semver_key(value: str) -> tuple[tuple[int, int, int, int], int, tuple[tuple[int, int, str], ...]]:
    text = str(value or "").strip().lstrip("vV")
    core, _, prerelease = text.partition("+")[0].partition("-")
    numbers = []
    for chunk in core.split("."):
        try:
            numbers.append(int(chunk or 0))
        except ValueError:
            numbers.append(0)
    while len(numbers) < 4:
        numbers.append(0)
    identifiers = []
    if prerelease:
        for part in prerelease.split("."):
            if part.isdigit():
                identifiers.append((0, int(part), ""))
            else:
                identifiers.append((1, 0, part))
    # A release ranks above any prerelease with the same core version.
    return ((numbers[0], numbers[1], numbers[2], numbers[3]), 0 if identifiers else 1, tuple(identifiers))


def semver_below(minimum: str, current: str) -> bool:
    """Prerelease-aware precedence for host version gates (SemVer ordering).

    Unlike :func:`version_below` (display-only), prerelease identifiers are
    compared with their real precedence: ``5.0.5-beta.1`` is below ``5.0.5``,
    and ``5.0.5`` satisfies a minimum of ``5.0.5-beta.1``.
    """

    return _semver_key(minimum) > _semver_key(current)


def needs_core_update(min_app_version: str) -> bool:
    """展示级判断：插件声明的 min_app_version 是否高于当前核心版本。

    集中定义，供 PluginHost.public_detail 与市场索引共用；只做提示，不阻断加载/安装。
    """
    minimum = str(min_app_version or "").strip()
    return bool(minimum) and version_below(minimum, __version__)
