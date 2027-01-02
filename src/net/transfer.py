"""Optional, task-local progress for package archives only."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass


@dataclass
class Transfer:
    stage: str = "preparing"
    done: int = 0
    total: int = 0

    def report(self, done: int, total: int) -> None:
        self.done = done
        self.total = total if total >= done else 0


current_transfer: ContextVar[Transfer | None] = ContextVar("current_transfer", default=None)


@contextmanager
def archive_progress(enabled: bool = True):
    transfer = current_transfer.get() if enabled else None
    if transfer is None:
        yield None
        return
    transfer.stage = "downloading"
    transfer.report(0, 0)
    yield transfer.report
    transfer.stage = "installing"
