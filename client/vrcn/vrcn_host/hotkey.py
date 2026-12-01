"""vrcn_host.hotkey - the global show / hide hotkey (`host.hotkey`, default ctrl+shift+n like the reader).

Windows: `RegisterHotKey` on the UI thread and a `QAbstractNativeEventFilter` that sees WM_HOTKEY in Qt's message loop. Elsewhere `start()` returns
False and nothing happens (the tray and the Start menu entry open the window). `parse_hotkey` / `hotkey_label` are the reader's."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication

log = logging.getLogger("vrcn.hotkey")

MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
HOTKEY_ID = 0x5643  # "VC"
DEFAULT_HOTKEY = "ctrl+shift+n"


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """`ctrl+shift+n` -> (modifier flags, virtual key). One letter or digit plus at least one of ctrl / shift / alt / win."""
    mods, key = 0, ""
    for part in str(text or "").lower().replace(" ", "").split("+"):
        if part in ("ctrl", "control", "strg"):
            mods |= MOD_CONTROL
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part == "alt":
            mods |= MOD_ALT
        elif part in ("win", "windows"):
            mods |= MOD_WIN
        elif len(part) == 1 and part.isalnum():
            key = part
        else:
            return None
    if not mods or not key:
        return None
    return mods, ord(key.upper())


def hotkey_label(text: str) -> str:
    names = {"ctrl": "Ctrl", "control": "Ctrl", "strg": "Ctrl", "shift": "Shift", "alt": "Alt", "win": "Win", "windows": "Win"}
    parts = [p for p in str(text or "").lower().replace(" ", "").split("+") if p]
    return "+".join(names.get(p, p.upper()) for p in parts)


class GlobalHotkey(QAbstractNativeEventFilter):
    """`start()` registers the key and installs the filter; `stop()` undoes both. `active` says whether the key is registered right now."""

    def __init__(self, text: str, callback: Callable[[], None], hotkey_id: int = HOTKEY_ID):
        super().__init__()
        self.text, self.callback = text or DEFAULT_HOTKEY, callback
        self.hotkey_id = int(hotkey_id)  # host 1.3.0: more than one global key (the package's session panel uses its own id)
        self.active = False
        self._installed = False

    def start(self) -> bool:
        if sys.platform != "win32":
            return False
        parsed = parse_hotkey(self.text)
        if not parsed:
            log.info("hotkey %r is not valid", self.text)
            return False
        import ctypes

        user32 = getattr(ctypes, "windll").user32  # noqa: B009
        if not user32.RegisterHotKey(None, self.hotkey_id, parsed[0] | MOD_NOREPEAT, parsed[1]):
            log.info("hotkey %s could not be registered (used by another program?)", self.text)
            return False
        app = QCoreApplication.instance()
        if app is not None and not self._installed:
            app.installNativeEventFilter(self)
            self._installed = True
        self.active = True
        return True

    def stop(self) -> None:
        if sys.platform == "win32" and self.active:
            import ctypes

            getattr(ctypes, "windll").user32.UnregisterHotKey(None, self.hotkey_id)  # noqa: B009
        app = QCoreApplication.instance()
        if app is not None and self._installed:
            app.removeNativeEventFilter(self)
            self._installed = False
        self.active = False

    def restart(self, text: str) -> bool:
        self.stop()
        self.text = text or DEFAULT_HOTKEY
        return self.start()

    def nativeEventFilter(self, event_type, message):
        if sys.platform == "win32" and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            import ctypes
            from ctypes import wintypes

            try:
                msg = wintypes.MSG.from_address(int(message))
            except (TypeError, ValueError):
                return False, 0
            if msg.message == WM_HOTKEY and msg.wParam == self.hotkey_id:
                try:
                    self.callback()
                except Exception:
                    log.warning("hotkey callback failed", exc_info=True)
                return True, 0
            del ctypes
        return False, 0


__all__ = ["DEFAULT_HOTKEY", "GlobalHotkey", "hotkey_label", "parse_hotkey"]
