"""Slow work off the window's thread: reading files, running a check, asking the builder for an estimate."""

from __future__ import annotations

import logging
from typing import Any, Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

log = logging.getLogger(__name__)


def gone(exc: BaseException) -> bool:
    """Whether this only says that a part of the window was taken away before something wanted to change it."""
    return isinstance(exc, RuntimeError) and "already deleted" in str(exc)


class _Signals(QObject):
    done = Signal(str, object, object)          # key, result, error


class _Job(QRunnable):
    def __init__(self, key: str, make: Callable[[], Any], signals: _Signals):
        super().__init__()
        self.key, self.make, self.signals = key, make, signals

    @Slot()
    def run(self) -> None:
        result, error = None, None
        try:
            result = self.make()
        except Exception as exc:  # noqa: BLE001 - shown in the window, in words
            log.exception("background job %s failed", self.key)
            error = exc
        try:
            self.signals.done.emit(self.key, result, error)
        except RuntimeError:
            pass                                 # the window closed while this was running


class Worker(QObject):
    """run(key, make, done, failed): one job per key at a time; asking again while it runs is ignored."""

    late = Signal(str)                           # an answer came for a page that was drawn anew meanwhile, so nobody shows it

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.signals = _Signals()
        self.signals.done.connect(self._done)
        self.waiting: dict[str, tuple[Callable, Callable | None]] = {}

    def run(self, key: str, make: Callable[[], Any], done: Callable[[Any], None], failed: Callable[[Exception], None] | None = None) -> bool:
        if key in self.waiting:
            return False
        self.waiting[key] = (done, failed)
        self.pool.start(_Job(key, make, self.signals))
        return True

    @Slot(str, object, object)
    def _done(self, key: str, result: Any, error: Exception | None) -> None:
        done, failed = self.waiting.pop(key, (None, None))
        try:
            if error is not None:
                if failed:
                    failed(error)
            elif done:
                done(result)
        except RuntimeError as exc:              # 4.73.0: the colours or the size of the words were changed while it was read
            if not gone(exc):
                raise
            log.info("%s came for a page that is not there any more", key)
            self.late.emit(key)

    def close(self) -> None:
        self.waiting.clear()
        self.pool.clear()
        self.pool.waitForDone(3000)
