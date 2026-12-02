"""验证 /api/config 公开视图携带服务器版本元数据。

移动端客户端在登录前只能匿名探测 /api/config，靠其中的 server_version 与
min_client_version 做“App 过旧 / 服务器过旧”双向兼容判定，而两个结论在移动端
都是连接入口（登录 / 切换服务器 / 分享链接加入）的硬阻断，不只是提示：
- 只缺 min_client_version → 跳过“App 过旧”检查，兼容没声明下限的旧服务器；
- server_version 缺失或解析不出 → 按“服务器过旧”阻断，而不是放行。

因此这里只保证字段存在且取自 src.version；下限数值的发布节奏约束见 src/version.py。
"""

from __future__ import annotations

import web_server
from src.version import MIN_CLIENT_VERSION, __version__


def test_public_config_exposes_server_version_metadata():
    public = web_server._public_config()

    assert public["server_version"] == __version__
    assert public["min_client_version"] == MIN_CLIENT_VERSION


def test_min_client_version_is_semver_like():
    # 客户端按点分数字段比较（对齐 version_below 语义），非空且可解析才有效
    assert MIN_CLIENT_VERSION == "0.6.0"
    parts = str(MIN_CLIENT_VERSION).strip().lstrip("vV").split(".")
    assert len(parts) >= 2
    for chunk in parts:
        assert chunk.split("-")[0].isdigit()
