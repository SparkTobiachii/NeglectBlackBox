"""vrcn_host.worker - the ONE asyncio loop of the program on its own QThread, and the way back to the UI thread.

  AsyncWorker   `start()` runs an asyncio loop until `stop()`; `submit(coro)` -> concurrent.futures.Future (thread-safe, from any thread; this is
                `AppContext.run`), `call_soon(fn, *args)` runs a plain function on the loop thread. Coroutines never touch widgets: they emit
                Bus signals (Qt queues them to the UI thread) or use `call_ui`.
  UiInvoker     a QObject living on the UI thread; `call_ui(fn)` emits a signal carrying `fn`, Qt delivers it queued on the UI thread and runs it."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from typing import Any

from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot

log = logging.getLogger("vrcn.worker")


class AsyncWorker(QThread):
    """A QThread whose body is `loop.run_forever()`. `start_and_wait()` returns once the loop runs."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self.loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self.setObjectName("vrcn-worker")

    def run(self) -> None:  # the thread body (QThread API), not the contract's `run(coro)` - that is `submit`
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.loop = loop
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            try:
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
            except Exception:
                log.debug("worker shutdown", exc_info=True)
            finally:
                asyncio.set_event_loop(None)
                loop.close()
                self.loop = None

    def start_and_wait(self, timeout: float = 5.0) -> bool:
        if not self.isRunning():
            self._ready.clear()
            self.start()
        return self._ready.wait(timeout)

    @property
    def running(self) -> bool:
        return self.loop is not None and self.loop.is_running()

    def submit(self, coro: Awaitable[Any]) -> Future:
        """Schedule a coroutine on the loop; the Future carries the result or the exception (never raises here)."""
        if self.loop is None or not self.loop.is_running():
            fut: Future = Future()
            if asyncio.iscoroutine(coro):
                coro.close()
            fut.set_exception(RuntimeError("the worker loop is not running"))
            return fut
        if not asyncio.iscoroutine(coro):
            async def _wrap():
                return await coro
            return asyncio.run_coroutine_threadsafe(_wrap(), self.loop)
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def call_soon(self, fn: Callable[..., Any], *args: Any) -> None:
        if self.loop is not None and self.loop.is_running():
            self.loop.call_soon_threadsafe(fn, *args)

    def stop(self, timeout_ms: int = 5000) -> None:
        if self.loop is not None and self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
        if self.isRunning():
            self.wait(timeout_ms)


class UiInvoker(QObject):
    """`call_ui(fn)`: run `fn()` on the thread this object lives on (the UI thread). Exceptions are logged, never propagated to the caller."""

    _invoke = Signal(object)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._invoke.connect(self._run, Qt.ConnectionType.QueuedConnection)
        self.errors = 0

    def call_ui(self, fn: Callable[[], Any]) -> None:
        self._invoke.emit(fn)

    @Slot(object)
    def _run(self, fn) -> None:
        try:
            fn()
        except Exception:
            self.errors += 1
            log.warning("call_ui function failed", exc_info=True)


__all__ = ["AsyncWorker", "UiInvoker"]
