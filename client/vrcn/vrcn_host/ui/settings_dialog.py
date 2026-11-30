"""vrcn_host.ui.settings_dialog - the Settings dialog: one tab per `ctx.settings_pages` entry the rights allow (lazy factories), plus the host's own
"General" page (hotkey, start hidden). `ctx.settings.save()` when the dialog closes (the contract's promise)."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QLineEdit,
    QListWidget,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from vrcn_host.contracts import AppContext
from vrcn_host.ui.shell import ErrorPage
from vrcn_host.ui.widgets import label

log = logging.getLogger("vrcn.settings_dialog")


class GeneralPage(QWidget):
    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        form = QFormLayout(self)
        form.setContentsMargins(16, 16, 16, 16)
        self.hotkey = QLineEdit(str(ctx.settings.get("host.hotkey", "ctrl+shift+n") or ""))
        self.hotkey.setPlaceholderText("ctrl+shift+n")
        self.hotkey.editingFinished.connect(lambda: ctx.settings.set("host.hotkey", self.hotkey.text().strip() or "ctrl+shift+n"))
        form.addRow("Show / hide hotkey", self.hotkey)
        self.start_hidden = QCheckBox("Start in the tray (no window at Windows login)")
        self.start_hidden.setChecked(bool(ctx.settings.get("host.start_hidden", True)))
        self.start_hidden.toggled.connect(lambda v: ctx.settings.set("host.start_hidden", bool(v)))
        form.addRow("", self.start_hidden)
        note = label("Data: %APPDATA%\\VRCN - program and package: %LOCALAPPDATA%\\VRCN. A change of the hotkey applies at once.", "muted")
        note.setWordWrap(True)
        form.addRow(note)


class SettingsDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("VRCN settings")
        self.setMinimumSize(760, 520)
        self.pages: dict[str, QWidget] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        from PySide6.QtWidgets import QHBoxLayout

        row = QHBoxLayout()
        lay.addLayout(row, 1)
        self.list = QListWidget(self)
        self.list.setFixedWidth(180)
        self.stack = QStackedWidget(self)
        row.addWidget(self.list)
        row.addWidget(self.stack, 1)
        self.keys: list[str] = []
        self.list.currentRowChanged.connect(self._show)
        self.rebuild()

    def visible_pages(self) -> list:
        return sorted((p for p in self.ctx.settings_pages if self.ctx.has(*p.needs)), key=lambda p: (p.order, p.key))

    def rebuild(self) -> None:
        self.list.clear()
        self.keys = ["general", *(p.key for p in self.visible_pages())]
        self.list.addItem("General")
        for p in self.visible_pages():
            self.list.addItem(p.label)
        if self.keys:
            self.list.setCurrentRow(0)

    def _show(self, row: int) -> None:
        if row < 0 or row >= len(self.keys):
            return
        key = self.keys[row]
        page = self.pages.get(key)
        if page is None:
            if key == "general":
                page = GeneralPage(self.ctx)
            else:
                entry = next(p for p in self.visible_pages() if p.key == key)
                try:
                    page = entry.factory(self.ctx)
                    if not isinstance(page, QWidget):
                        raise TypeError(f"factory returned {type(page).__name__}")
                except Exception as e:
                    log.warning("settings page %s failed", key, exc_info=True)
                    page = ErrorPage(entry.label, f"{type(e).__name__}: {e}")
            self.pages[key] = page
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)

    def open_key(self, key: str) -> bool:
        if key in self.keys:
            self.list.setCurrentRow(self.keys.index(key))
            return True
        return False

    def done(self, result: int) -> None:
        try:
            self.ctx.settings.save()
        except Exception:
            log.warning("settings not saved", exc_info=True)
        super().done(result)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(e)


__all__ = ["GeneralPage", "SettingsDialog"]
