"""vrcn_host.vrchat - is VRChat.exe running? `tasklist` on Windows (no psutil: the host stays pure Python), False elsewhere. `VrChatWatch` asks every
few seconds on the worker loop and emits `Bus.vrchat_running` when the answer changes."""

from __future__ import annotations

import asyncio
import logging
import subprocess
import sys

log = logging.getLogger("vrcn.vrchat")
PROCESS = "VRChat.exe"


def is_running() -> bool:
    if sys.platform != "win32":
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {PROCESS}", "/NH"], capture_output=True, text=True, timeout=10, creationflags=0x08000000)
        return PROCESS.lower() in out.stdout.lower()
    except Exception:
        return False


class VrChatWatch:
    """`await watch.run()` on the worker loop: polls `is_running` (default every 5 s) and emits on change; `stop()` ends it."""

    def __init__(self, bus, interval: float = 5.0, probe=is_running):
        self.bus, self.interval, self.probe = bus, interval, probe
        self.running: bool | None = None
        self._stop: asyncio.Event | None = None  # created on the loop in run()

    async def run(self) -> None:
        self._stop = asyncio.Event()
        while not self._stop.is_set():
            await self.poll()
            try:
                await asyncio.wait_for(self._stop.wait(), self.interval)
            except TimeoutError:
                pass

    async def poll(self) -> bool:
        loop = asyncio.get_running_loop()
        try:
            now = await loop.run_in_executor(None, self.probe)
        except Exception:
            now = False
        if now != self.running:
            self.running = now
            self.bus.vrchat_running.emit(bool(now))
        return bool(now)

    def stop(self) -> None:
        if self._stop is not None:
            self._stop.set()


__all__ = ["PROCESS", "VrChatWatch", "is_running"]
