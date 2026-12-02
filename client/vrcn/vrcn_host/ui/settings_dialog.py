"""vrcn_host.ui.settings_dialog - the Settings (since host 1.3.1 a view INSIDE the main window, Discord style - `SettingsView`; before, a dialog): a sidebar-styled list on the left (`QListWidget#settingsnav`), one page per
`ctx.settings_pages` entry the rights allow (lazy factories), plus the host's own "General" page (hotkey, start hidden, theme mode + base theme, a button to
the package's Appearance page when it is registered), and since host 1.2.0 "Sidebar" (hover timing + the sidebar editor). `ctx.settings.save()` when the settings are left (the contract's promise)."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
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
        note = label("Data: %APPDATA%\\Nebula - program and package: %LOCALAPPDATA%\\Nebula. A change of the hotkey applies at once; themes apply live and are "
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


class SettingsView(QWidget):
    """Host 1.3.1 (owner: "like Discord"): the settings INSIDE the main window instead of an own dialog. The shell swaps its whole middle (sidebar,
    page, right column) for this view: a floating glass column on the left with the categories, the chosen page on the right, a round close button
    with "ESC" under it at the top right (Esc closes too). `closed` fires once the view is left; `ctx.settings.save()` runs then (the contract's
    promise, as the dialog did on close). API kept from the dialog: `keys`, `pages`, `list`, `stack`, `rebuild()`, `open_key(key)`, `reject()`."""

    closed = Signal()

    def __init__(self, ctx: AppContext, parent: QWidget | None = None, shell: QWidget | None = None):
        super().__init__(parent)
        from vrcn_host.ui.frame import GlassFrame
        from vrcn_host.ui.widgets import IconButton

        self.ctx = ctx
        self.shell = shell  # the MainWindow (sidebar editor hooks); the dialog used parent() for it
        self.setObjectName("settingsView")
        self.pages: dict[str, QWidget] = {}
        theme = ctx.theme if isinstance(ctx.theme, Theme) else None
        row = QHBoxLayout(self)
        row.setContentsMargins(6, 6, 6, 6)
        row.setSpacing(12)
        self.side = GlassFrame(self, radius=float(theme.metric("radius_lg", 14)) if theme else 14.0, theme=theme)
        self.side.setObjectName("glass")
        self.side.setFixedWidth(236)
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(10, 18, 10, 10)
        sl.setSpacing(6)
        head = label("SETTINGS", "section")
        head.setContentsMargins(12, 0, 0, 4)
        sl.addWidget(head)
        self.list = QListWidget(self.side)
        self.list.setObjectName("settingsnav")
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        sl.addWidget(self.list, 1)
        self.back = button("Back to Nebula", "ghost", self.reject)
        sl.addWidget(self.back)
        row.addWidget(self.side)
        body = QWidget(self)
        body.setObjectName("settingsBody")
        bl = QHBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        self.stack = QStackedWidget(body)
        bl.addWidget(self.stack, 1)
        close_col = QVBoxLayout()
        close_col.setContentsMargins(0, 14, 10, 0)
        close_col.setSpacing(6)
        self.close_btn = IconButton("close", "Close settings (Esc)", body, theme, "text2")
        self.close_btn.setObjectName("settingsClose")
        self.close_btn.setFixedSize(36, 36)
        self.close_btn.clicked.connect(lambda _=False: self.reject())
        close_col.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignHCenter)
        esc = label("ESC", "small")
        esc.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        close_col.addWidget(esc, 0, Qt.AlignmentFlag.AlignHCenter)
        close_col.addStretch(1)
        bl.addLayout(close_col)
        row.addWidget(body, 1)
        self.keys: list[str] = []
        self.list.currentRowChanged.connect(self._show)
        self.rebuild()

    def _host(self) -> QWidget | None:
        return self.shell if self.shell is not None else self.parent()  # type: ignore[return-value]

    def visible_pages(self) -> list:
        return sorted((p for p in self.ctx.settings_pages if self.ctx.has(*p.needs)), key=lambda p: (p.order, p.key))

    def rebuild(self) -> None:
        current = self.current_key()
        self.list.blockSignals(True)
        self.list.clear()
        self.keys = ["general", "sidebar", *(p.key for p in self.visible_pages())]
        self.list.addItem("General")
        self.list.addItem("Sidebar")
        for p in self.visible_pages():
            self.list.addItem(p.label)
        self.list.blockSignals(False)
        if self.keys:
            self.list.setCurrentRow(self.keys.index(current) if current in self.keys else 0)
            self._show(self.list.currentRow())

    def current_key(self) -> str:
        row = self.list.currentRow()
        return self.keys[row] if 0 <= row < len(self.keys) else ""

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

                host = self._host()
                rebuild = getattr(host, "apply_nav_layout", None)
                set_mode = getattr(host, "set_nav_mode", None)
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

    def save(self) -> None:
        try:
            self.ctx.settings.save()
        except Exception:
            log.warning("settings not saved", exc_info=True)

    def reject(self) -> None:
        """Leave the settings (the close button, Esc, "Back to Nebula"): save, then `closed` (the shell shows the app again)."""
        self.save()
        self.closed.emit()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(e)


SettingsDialog = SettingsView  # the name of host <= 1.3.0 (the settings were a dialog then)


__all__ = ["APPEARANCE_KEY", "MODE_LABELS", "GeneralPage", "SettingsDialog", "SettingsView"]
