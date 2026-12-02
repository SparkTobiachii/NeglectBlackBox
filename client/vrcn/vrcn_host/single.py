"""vrcn_host.single - one Nebula per user: a named mutex + a named event on Windows (the second copy asks the first to show its window, like the reader);
a file lock in the data folder plus a flag file elsewhere (development on Linux)."""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("vrcn.single")

MUTEX_NAME = "Local\\Nebula-single-instance"  # VRCN-single-instance up to host 1.3.4 (the installer ends a running VRCN.exe)
SHOW_EVENT_NAME = "Local\\Nebula-show-window"


class SingleInstance:
    def __init__(self, folder: Path, name: str = MUTEX_NAME):
        self.folder, self.name = Path(folder), name
        self._handle = None
        self._lock_file = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- acquire
    def acquire(self) -> bool:
        """True when this is the only copy. Keeps the mutex / lock for the life of the process."""
        if sys.platform == "win32":
            import ctypes

            k32 = getattr(ctypes, "windll").kernel32  # noqa: B009
            self._handle = k32.CreateMutexW(None, False, self.name)
            return k32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
        import fcntl

        self.folder.mkdir(parents=True, exist_ok=True)
        self._lock_file = open(self.folder / "nebula.lock", "w")  # noqa: SIM115 - held for the life of the process
        try:
            fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self._lock_file.close()
            self._lock_file = None
            return False
        return True

    def release(self) -> None:
        self._stop.set()
        if sys.platform == "win32" and self._handle:
            import ctypes

            getattr(ctypes, "windll").kernel32.CloseHandle(self._handle)  # noqa: B009
            self._handle = None
        if self._lock_file is not None:
            try:
                self._lock_file.close()
            except OSError:
                pass
            self._lock_file = None

    # -- the "show" request between the two copies
    def ask_running_copy_to_show(self) -> None:
        if sys.platform == "win32":
            import ctypes

            k32 = getattr(ctypes, "windll").kernel32  # noqa: B009
            handle = k32.OpenEventW(0x0002, False, SHOW_EVENT_NAME)  # EVENT_MODIFY_STATE
            if handle:
                k32.SetEvent(handle)
                k32.CloseHandle(handle)
            return
        try:
            (self.folder / "show.flag").write_text(str(time.time()))
        except OSError:
            pass

    def listen_for_show(self, callback: Callable[[], None]) -> None:
        """A daemon thread that calls `callback()` (from that thread: the caller wraps it in `call_ui`) whenever another copy asks."""
        self._thread = threading.Thread(target=self._listen, args=(callback,), daemon=True, name="vrcn-show")
        self._thread.start()

    def _listen(self, callback: Callable[[], None]) -> None:
        if sys.platform == "win32":
            import ctypes

            k32 = getattr(ctypes, "windll").kernel32  # noqa: B009
            handle = k32.CreateEventW(None, False, False, SHOW_EVENT_NAME)
            while not self._stop.is_set():
                if k32.WaitForSingleObject(handle, 500) == 0:
                    callback()
            k32.CloseHandle(handle)
            return
        flag = self.folder / "show.flag"
        while not self._stop.is_set():
            if flag.exists():
                try:
                    flag.unlink()
                except OSError:
                    pass
                callback()
            self._stop.wait(0.5)


__all__ = ["MUTEX_NAME", "SHOW_EVENT_NAME", "SingleInstance"]
