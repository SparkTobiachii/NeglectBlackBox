"""vrcn_host.ui.settings_dialog - the Settings dialog: a sidebar-styled list on the left (`QListWidget#settingsnav`), one page per
`ctx.settings_pages` entry the rights allow (lazy factories), plus the host's own "General" page (hotkey, start hidden, theme mode + base theme, a button to
the package's Appearance page when it is registered), and since host 1.2.0 "Sidebar" (hover timing + the sidebar editor). `ctx.settings.save()` when the dialog closes (the contract's promise)."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from vrcn_host.contracts import AppContext
from vrcn_host.theme import MODES, Theme
from vrcn_host.ui.shell import ErrorPage
from vrcn_host.ui.widgets import button, label

log = logging.getLogger("vrcn.settings_dialog")
MODE_LABELS = (("dark", "Dark"), ("light", "Light"), ("system", "Like Windows"))
APPEARANCE_KEY = "tools.appearance"


class GeneralPage(QWidget):
    def __init__(self, ctx: AppContext, open_key=None):
        super().__init__()
        self.ctx = ctx
        self.open_key = open_key
        form = QFormLayout(self)
        form.setContentsMargins(20, 16, 20, 16)
        form.setSpacing(10)
        form.addRow(label("General", "h2"))
        self.hotkey = QLineEdit(str(ctx.settings.get("host.hotkey", "ctrl+shift+n") or ""))
        self.hotkey.setPlaceholderText("ctrl+shift+n")
        self.hotkey.editingFinished.connect(lambda: ctx.settings.set("host.hotkey", self.hotkey.text().strip() or "ctrl+shift+n"))
        form.addRow("Show / hide hotkey", self.hotkey)
        self.start_hidden = QCheckBox("Start in the tray (no window at Windows login)")
        self.start_hidden.setChecked(bool(ctx.settings.get("host.start_hidden", True)))
        self.start_hidden.toggled.connect(lambda v: ctx.settings.set("host.start_hidden", bool(v)))
        form.addRow("", self.start_hidden)
        form.addRow(label("Appearance", "section"))
        theme = ctx.theme if isinstance(ctx.theme, Theme) else None
        self.mode = QComboBox()
        for key, text in MODE_LABELS:
            self.mode.addItem(text, key)
        self.mode.setCurrentIndex(max(0, [m for m, _ in MODE_LABELS].index(theme.mode if theme and theme.mode in MODES else "dark")))
        self.mode.currentIndexChanged.connect(lambda _i: self._mode_changed())
        form.addRow("Mode", self.mode)
        self.theme_box = QComboBox()
        self.themes = theme.available_themes(ctx.paths) if theme else {}
        current = ""
        for key, doc in self.themes.items():
            self.theme_box.addItem(str(doc.get("name") or key.title()), key)
            if theme and doc.get("base") == theme.base and not doc.get("overrides") and not current:
                current = key
        if current:
            self.theme_box.setCurrentIndex(self.theme_box.findData(current))
        self.theme_box.currentIndexChanged.connect(lambda _i: self._theme_changed())
        form.addRow("Theme", self.theme_box)
        self.btn_appearance = button("Open Appearance…", "secondary", self._open_appearance)
        self.btn_appearance.setVisible(any(p.key == APPEARANCE_KEY for p in ctx.settings_pages))
        form.addRow("", self.btn_appearance)
        note = label("Data: %APPDATA%\\VRCN - program and package: %LOCALAPPDATA%\\VRCN. A change of the hotkey applies at once; themes apply live and are "
                     "remembered. Colours, fonts, radius, density, wallpaper and custom QSS live on the Appearance page.", "muted")
        note.setWordWrap(True)
        form.addRow(note)

    def _theme(self) -> Theme | None:
        t = self.ctx.theme
        return t if isinstance(t, Theme) else None

    def _apply(self) -> None:
        from PySide6.QtWidgets import QApplication

        theme = self._theme()
        if theme is None:
            return
        theme.save(self.ctx.settings)
        theme.apply(QApplication.instance(), self.ctx.bus)

    def _mode_changed(self) -> None:
        theme = self._theme()
        if theme is not None:
            theme.set_mode(str(self.mode.currentData()))
            self._apply()

    def _theme_changed(self) -> None:
        theme = self._theme()
        key = str(self.theme_box.currentData() or "")
        doc = self.themes.get(key)
        if theme is None or doc is None:
            return
        theme.import_({k: v for k, v in doc.items() if k in ("format", "base", "overrides", "custom_qss")}, keep_overrides=False)
        self.mode.blockSignals(True)
        self.mode.setCurrentIndex(max(0, [m for m, _ in MODE_LABELS].index(theme.mode)))
        self.mode.blockSignals(False)
        self._apply()

    def _open_appearance(self) -> None:
        if self.open_key is not None:
            self.open_key(APPEARANCE_KEY)


class SettingsDialog(QDialog):
    def __init__(self, ctx: AppContext, parent: QWidget | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("VRCN settings")
        self.setMinimumSize(820, 560)
        self.pages: dict[str, QWidget] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.setSpacing(0)
        lay.addLayout(row, 1)
        self.list = QListWidget(self)
        self.list.setObjectName("settingsnav")
        self.list.setFixedWidth(200)
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.stack = QStackedWidget(self)
        body = QWidget(self)
        body.setObjectName("settingsBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self.stack)
        row.addWidget(self.list)
        row.addWidget(body, 1)
        self.keys: list[str] = []
        self.list.currentRowChanged.connect(self._show)
        self.rebuild()

    def visible_pages(self) -> list:
        return sorted((p for p in self.ctx.settings_pages if self.ctx.has(*p.needs)), key=lambda p: (p.order, p.key))

    def rebuild(self) -> None:
        self.list.clear()
        self.keys = ["general", "sidebar", *(p.key for p in self.visible_pages())]
        self.list.addItem("General")
        self.list.addItem("Sidebar")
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
                page = GeneralPage(self.ctx, self.open_key)
            elif key == "sidebar":
                from vrcn_host.ui.sidebar_editor import SidebarPage

                rebuild = getattr(self.parent(), "apply_nav_layout", None)
                set_mode = getattr(self.parent(), "set_nav_mode", None)
                page = SidebarPage(self.ctx, rebuild if callable(rebuild) else None, set_mode if callable(set_mode) else None)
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


__all__ = ["APPEARANCE_KEY", "MODE_LABELS", "GeneralPage", "SettingsDialog"]
