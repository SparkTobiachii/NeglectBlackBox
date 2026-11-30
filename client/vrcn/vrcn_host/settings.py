"""vrcn_host.settings - settings.json: flat dotted keys (`"overlay.corner"`), JSON values, atomic writes, change callbacks (the `Settings` protocol).

`set()` only marks the file dirty; `save()` writes it (tmp file + os.replace). The host saves on exit and after every settings dialog; a module that
wants a value on disk right away calls `save()` itself. `on_change(prefix, fn)` calls `fn(key, value)` for every changed key that starts with `prefix`
("" = every key), on the thread that called `set()`."""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger("vrcn.settings")


class JsonSettings:
    def __init__(self, path: Path, defaults: dict[str, Any] | None = None):
        self.path = Path(path)
        self.defaults: dict[str, Any] = dict(defaults or {})
        self.values: dict[str, Any] = {}
        self.dirty = False
        self._lock = threading.RLock()
        self._listeners: list[tuple[str, Callable[[str, Any], None]]] = []
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}
        except (OSError, ValueError):
            log.warning("settings.json unreadable, starting empty", exc_info=True)
            data = {}
        with self._lock:
            self.values = {str(k): v for k, v in data.items()} if isinstance(data, dict) else {}
            self.dirty = False

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            if key in self.values:
                return self.values[key]
        return self.defaults.get(key, default) if default is None else default

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            if key in self.values and self.values[key] == value:
                return
            self.values[key] = value
            self.dirty = True
            listeners = [fn for prefix, fn in self._listeners if key.startswith(prefix)]
        for fn in listeners:
            try:
                fn(key, value)
            except Exception:
                log.warning("settings listener failed for %s", key, exc_info=True)

    def remove(self, key: str) -> None:
        with self._lock:
            if key in self.values:
                del self.values[key]
                self.dirty = True

    def all(self) -> dict[str, Any]:
        with self._lock:
            return {**self.defaults, **self.values}

    def on_change(self, prefix: str, fn: Callable[[str, Any], None]) -> None:
        with self._lock:
            self._listeners.append((prefix, fn))

    def save(self) -> bool:
        """Write the file atomically. False when nothing changed or the write failed (logged)."""
        with self._lock:
            if not self.dirty and self.path.exists():
                return False
            text = json.dumps(self.values, indent=2, sort_keys=True, ensure_ascii=False)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(self.path.suffix + ".tmp")
                tmp.write_text(text, "utf-8")
                os.replace(tmp, self.path)
            except OSError:
                log.warning("settings not saved", exc_info=True)
                return False
            self.dirty = False
            return True


__all__ = ["JsonSettings"]
