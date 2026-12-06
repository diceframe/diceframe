"""文案装载的线程安全：懒加载只发生一次，且不会让并发读取拿到半装载目录。

`t()` 会从请求处理器线程之外调用（例如 TTS 状态探测走 `asyncio.to_thread`）。
首次装载原本没有任何互斥：多个线程可以同时进入 `_load_catalogs()`，各自
`clear()` 全局 translations 容器再灌目录，读到的是半装载状态。
"""

from __future__ import annotations

import threading

from i18n import resource_loader as i18n_resource_loader
from i18n import translations as i18n_translations

from src.localization import messages

_KEY = "webui.errors.game_not_found"
_THREADS = 8


def _cold_start() -> None:
    """把文案入口恢复到"进程刚启动、还没装载任何目录"的状态。"""

    with messages._load_lock:
        messages._loaded = False
        messages._reported_missing.clear()
        i18n_translations.container.clear()
        for loader in i18n_resource_loader.loaders.values():
            getattr(loader, "memoization_dict", {}).clear()


def test_concurrent_first_load_happens_exactly_once(monkeypatch) -> None:
    _cold_start()
    loads: list[int] = []
    original = messages._load_catalogs

    def counting_load() -> None:
        loads.append(1)
        # 装载是有代价的（读几十个 yml）；不加锁时这段窗口正是竞态窗口。
        threading.Event().wait(0.01)
        original()

    monkeypatch.setattr(messages, "_load_catalogs", counting_load)

    barrier = threading.Barrier(_THREADS)
    rendered: list[str] = []
    failures: list[BaseException] = []

    def worker() -> None:
        try:
            barrier.wait(timeout=10)
            rendered.append(messages.t(_KEY))
        except BaseException as exc:  # pragma: no cover - 失败时由断言报出
            failures.append(exc)

    try:
        threads = [threading.Thread(target=worker) for _ in range(_THREADS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert not failures, failures
        assert len(rendered) == _THREADS
        assert len(loads) == 1, f"并发首次装载执行了 {len(loads)} 次，应为 1 次"
        # 半装载目录的表现是"回退成 key 本身"或拿到别的语言：这里必须全部命中。
        assert set(rendered) != {_KEY}, "文案未装载，t() 返回了 key"
        assert len(set(rendered)) == 1, f"并发读取拿到不同结果: {set(rendered)}"
    finally:
        monkeypatch.undo()
        messages.reload()


def test_reload_blocks_new_readers_until_catalog_is_rebuilt(monkeypatch) -> None:
    messages.reload()
    expected = messages.t(_KEY)
    assert expected != _KEY

    in_reload = threading.Event()
    release_reload = threading.Event()
    original = messages._load_catalogs

    def paused_load() -> None:
        i18n_translations.container.clear()
        in_reload.set()
        assert release_reload.wait(timeout=10)
        original()

    monkeypatch.setattr(messages, "_load_catalogs", paused_load)

    reader_results: list[str] = []
    failures: list[BaseException] = []

    def reloader() -> None:
        try:
            messages.reload()
        except BaseException as exc:  # pragma: no cover - 失败时由断言报出
            failures.append(exc)

    def reader() -> None:
        try:
            reader_results.append(messages.t(_KEY))
        except BaseException as exc:  # pragma: no cover - 失败时由断言报出
            failures.append(exc)

    try:
        reload_thread = threading.Thread(target=reloader)
        reload_thread.start()
        assert in_reload.wait(timeout=10)

        read_thread = threading.Thread(target=reader)
        read_thread.start()
        # 给读者足够时间撞到 _ensure_loaded()；若未先置 _loaded = False，
        # 它会直接绕过锁读到被清空的容器并返回 _KEY。
        threading.Event().wait(0.05)
        assert read_thread.is_alive(), "reload 期间新读者未等待装载完成"

        release_reload.set()
        reload_thread.join(timeout=10)
        read_thread.join(timeout=10)

        assert not failures, failures
        assert reader_results == [expected]
    finally:
        release_reload.set()
        monkeypatch.undo()
        messages.reload()


def test_reload_keeps_the_catalog_readable() -> None:
    messages.reload()

    assert messages.t(_KEY) != _KEY
    assert messages.has(_KEY)