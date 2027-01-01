"""Runs slow work outside the window's thread, so the window never freezes."""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)


class Background(QObject):
    _finished = Signal(object, object)

    def __init__(self):
        super().__init__()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="window")
        self._finished.connect(lambda then, result: then(result))  # runs in the window's thread

    def run(
        self,
        work: Callable[[], object],
        then: Callable[[object], None] = lambda result: None,
        failed: Callable[[object], None] = lambda error: None,
    ) -> None:
        """then gets the result, failed gets the exception, both in the window's thread."""

        def job() -> None:
            try:
                result = work()
            except ValueError as error:  # a reason meant for the user
                self._finished.emit(failed, error)
            except Exception as error:
                log.exception("Something in the window failed")
                self._finished.emit(failed, error)
            else:
                self._finished.emit(then, result)

        self._pool.submit(job)

    def stop(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
