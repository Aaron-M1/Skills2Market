"""The only crossing between the engine's threads and the window.

Events arrive on any thread, collect for a moment and reach the window as one batch. Calls into the
engine run on one worker thread in the order they were made, so a slow disk never freezes the window.
"""
from __future__ import annotations

import queue
import threading
import traceback

from PySide6.QtCore import QObject, Qt, QTimer, Signal


class Bridge(QObject):
    events = Signal(list)          # list[store.Event]
    failed = Signal(str)           # an engine call raised
    idle = Signal()                # the queued calls are done
    _wake = Signal()

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.allow = lambda name: True            # Set up holds back searching until there is enough to search with
        self._pending: list = []
        self._lock = threading.Lock()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self.flush)
        self._wake.connect(self._timer.start, Qt.QueuedConnection)
        self._calls: queue.Queue = queue.Queue()
        self._worker = threading.Thread(target=self._work, name="gui-calls", daemon=True)
        self._worker.start()
        engine.hub.subscribe(self._receive)

    def _receive(self, event) -> None:            # any thread
        with self._lock:
            first = not self._pending
            self._pending.append(event)
        if first:
            try:
                self._wake.emit()
            except RuntimeError:                  # the window has already gone
                pass

    def flush(self) -> None:
        with self._lock:
            batch, self._pending = self._pending, []
        if batch:
            self.events.emit(batch)

    def call(self, name: str, *args, on_error=None, **kwargs) -> None:
        """Run engine.<name>(*args) off the window's thread. A failure comes back as `failed`."""
        if self.allow(name):
            self._calls.put((name, args, kwargs, on_error))

    def _work(self) -> None:
        while True:
            item = self._calls.get()
            if item is None:
                self._calls.task_done()
                return
            name, args, kwargs, on_error = item
            try:
                getattr(self.engine, name)(*args, **kwargs)
            except Exception as e:                # shown in the window; the app carries on
                traceback.print_exc()
                try:
                    self.failed.emit(f"Couldn't {name.replace('_', ' ')}: {e}")
                    if on_error:
                        on_error()
                except RuntimeError:
                    pass
            finally:
                self._calls.task_done()
                if self._calls.empty():
                    try:
                        self.idle.emit()
                    except RuntimeError:
                        pass

    def wait(self) -> None:
        """Block until every queued call has run (used when closing, and by tests)."""
        self._calls.join()

    def close(self) -> None:
        self._calls.put(None)
        self._worker.join(timeout=10)
